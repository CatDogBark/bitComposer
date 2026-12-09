"""The packs on this machine, for the player's LIBRARY screen: imported from a
game's SPC files (the translator's thin pack, docs/TRANSLATOR.md), or added
from a pack folder or an exported pack. Each is a folder of its own in the
user's data folder, named as the pack: pack.json, its WAVs and, for an
imported one, translator.json (why each sample is where it is).

Importing a game again starts fresh: the pack is made anew, and changes
made to the old one go with it (decided 2026-10-20). To keep them, export
the pack first, one zip file of its folder, and add it back.

An import also keeps its songs' readings (translate/store.py), which "your
library" is counted over. Deleting a pack keeps them by default (decided
2026-12-07); DELETE's YES, AND ITS SONGS forgets those that are the pack's
own, and FORGET those a pack deleted earlier left (delete, kept,
forget_game).

A pack is data only (packfile.py); a pack added from a zip is checked like
any pack file, and the zip itself may hold nothing but plain files, no
paths out of it."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
import zlib
from pathlib import Path

from .packfile import KIT, POOLS, TABLES, PackError, check_name, check_voices, parse, stays_inside, unload, _NAME

PACK = "pack.json"
WHY = "translator.json"              # translate.pack.WHY, kept beside an imported pack
SONG_IDS = "song_ids"                # translate.pack.SONG_IDS, in WHY: the songs an import made the pack from (2.3.0)
PARTS = ("lead", "alt_lead", "harmony", "counter", "arp", "bass")   # as the panel shows them
BASS = ("bass_heavy", "bass_medium", "bass_light")                   # one part, three pools
OUT = "out"                          # in the pack, in no part
STAGE = ".import-"                   # a pack being imported, beside the others until it is done
MAX_UNZIPPED = 256 * 1024 * 1024     # bytes an exported pack may unpack to
MAX_FILES = 600
IN_USE = "close what has a file of it open"   # Windows refuses to move a folder while a file in it is open
# The names Windows keeps for its devices. A pack is a folder of its name, and a folder of one of these cannot be made
# there (Path("nul").exists() is even true, so RENAME to nul said a pack of that name was here already). Refused on
# every platform, so that a pack made on one can be added on any (decided 2026-12-06).
DEVICES = frozenset({"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))})


class Exists(PackError):
    """A pack of that name is here already (add it again with replace)."""

    def __init__(self, name: str):
        super().__init__(f"a pack named {name} is here already")
        self.name = name


def check_folder_name(name: str, source: str = "pack") -> str:
    """A name a pack's folder is to take (RENAME, ADD, IMPORT): check_name's rule, and none of Windows' device names.
    Loading a pack file asks only check_name: a pack already here keeps working."""
    check_name(name, source=source)
    if name in DEVICES:
        raise PackError(f"{name} is a name Windows keeps for itself: choose another")
    return name


def data_dir() -> Path:
    """The user's data folder for bitComposer (BITCOMPOSER_DATA_DIR overrides it)."""
    env = os.environ.get("BITCOMPOSER_DATA_DIR")
    if env:
        return Path(env).expanduser()
    if sys.platform.startswith("win"):
        return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "bitComposer"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "bitcomposer"


def cache_dir() -> Path:
    """The folder for what bitComposer can make again and keeps only to save the making (BITCOMPOSER_CACHE_DIR overrides
    it; where only BITCOMPOSER_DATA_DIR is set it is a folder inside that one, so whoever moves the data moves the
    cache with it). Nothing in it is the user's: it may be emptied at any time."""
    env = os.environ.get("BITCOMPOSER_CACHE_DIR")
    if env:
        return Path(env).expanduser()
    if os.environ.get("BITCOMPOSER_DATA_DIR"):
        return data_dir() / "cache"
    if sys.platform.startswith("win"):
        return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "bitComposer" / "cache"
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "bitcomposer"


def packs_dir() -> Path:
    return data_dir() / "packs"


def pack_file(name: str) -> Path:
    return packs_dir() / name / PACK


def _load(name: str) -> dict:
    path = pack_file(name)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise PackError(f"{name}: cannot read its pack file ({e})") from None


def _check(name: str, data: dict) -> None:
    """Pack file data for the pack in the folder `name`, checked as it would be written there: nothing is written."""
    pack, own = parse(data, packs_dir() / name, source=name)
    check_voices(pack["name"], own, source=name)            # RENAME gives the voices new registered names


def _write(name: str, data: dict) -> None:
    folder = packs_dir() / name
    tmp = folder / (PACK + ".tmp")
    tmp.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, folder / PACK)
    unload(name)


def _save(name: str, data: dict) -> None:
    """Write a pack's pack.json in place, once it checks."""
    _check(name, data)
    _write(name, data)


def parts(data: dict) -> tuple[dict, dict, list]:
    """A pack's voices as the panel shows them: {part: [voice, ...]} (each
    once, most drawn first; the three bass pools as one), {piece: voice},
    and the pack's own samples in neither."""
    voices = data.get("voices") or {}
    out = {}
    for part in PARTS:
        drawn = {}
        for pool in BASS if part == "bass" else (part,):
            for v in voices.get(pool) or []:
                drawn[v] = drawn.get(v, 0) + 1
        if drawn:
            out[part] = sorted(drawn, key=lambda v: -drawn[v])
    kit = dict(voices.get("drums") or {})
    used = {v for vs in out.values() for v in vs} | set(kit.values())
    return out, kit, [v for v in data.get("samples") or {} if v not in used]


def is_drum(spec: dict) -> bool:
    return bool(spec.get("percussion")) or ("note" not in spec and "hz" not in spec)


def _broken(data) -> str | None:
    """What keeps a pack file's data from being listed, as "where: problem", or None: the fields the panel and the
    vocabularies read (the label, the voices by part, the samples, the tables), in the shapes they read them.
    packfile.parse checks the rest when the pack is used."""
    if not isinstance(data, dict):
        return "file: a pack file is one JSON object"
    if not isinstance(data.get("label", ""), str):
        return "label: a short name to show for the pack"
    voices = data.get("voices", {})
    if not isinstance(voices, dict):
        return "voices: an object of roles"
    for pool in POOLS:
        if pool in voices and (not isinstance(voices[pool], list) or not all(isinstance(v, str) for v in voices[pool])):
            return f"voices.{pool}: a list of voice names"
    drums = voices.get("drums", {})
    if not isinstance(drums, dict) or not all(isinstance(v, str) for v in drums.values()):
        return "voices.drums: an object of kit pieces, each a voice name"
    samples = data.get("samples", {})
    if not isinstance(samples, dict) or not all(isinstance(s, dict) for s in samples.values()):
        return "samples: an object of the pack's own voices, by name, each an object"
    tables = data.get(TABLES)
    if tables is not None and (not isinstance(tables, dict) or not isinstance(tables.get("source"), dict)
                               or not isinstance(tables.get("tables"), dict)):
        return f"{TABLES}: an object with \"source\" (the game, its songs) and \"tables\" (the tables by name)"
    return None


def read_packs(faults: list | None = None) -> list[tuple[Path, dict]]:
    """The packs here, by name, each pack file read once: [(its folder, its pack file's data)]. A pack whose pack
    file cannot be read, or is not in the shape of one, is left out, so that one broken pack costs only itself; it
    had stopped every run of the command line and every song the player wrote. Where `faults` is given, a line is
    added to it for each pack left out: its folder and what was wrong."""
    root = packs_dir()
    out = []
    for folder in sorted(root.iterdir()) if root.is_dir() else []:
        if folder.name.startswith(".") or not (folder / PACK).is_file():
            continue
        try:
            data = json.loads((folder / PACK).read_text(encoding="utf-8"))
        except RecursionError:                              # said in words of our own: the interpreter's say how much stack was
            why = f"{PACK}: cannot be read (nested deeper than a pack file is)"   # used, which differs from one run to the next
        except (OSError, ValueError) as e:
            why = f"{PACK}: cannot be read ({e})"
        else:
            why = _broken(data)
        if why:
            if faults is not None:
                faults.append(f"{folder}: {why}")
            continue
        out.append((folder, data))
    return out


def _why(folder: Path) -> dict:
    """A pack's WHY file (an imported pack's: the songs read, their game, why each sample is where it is), or {} where
    it has none or it cannot be read."""
    try:
        why = json.loads((folder / WHY).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return why if isinstance(why, dict) else {}


def listing(faults: list | None = None) -> list[dict]:
    """The packs here, by name: what the panel shows of each (read_packs leaves a broken one out, and says why in
    `faults`)."""
    out = []
    for folder, data in read_packs(faults):
        why = _why(folder)
        tonal, kit, left = parts(data)
        samples = data.get("samples") or {}
        out.append({"name": folder.name, "label": data.get("label", folder.name), "path": str(folder / PACK),
                    "songs": why.get("songs"), "moved": why.get("lead_moved"), "samples": len(samples), "parts": tonal, "kit": kit, "out": left,
                    "drums": [v for v, s in samples.items() if is_drum(s)], "why": why.get("why", {})})
    return out


def move(name: str, voice: str, to: str) -> None:
    """Put one of a pack's samples in another part (a pitched sample), kit
    piece (a drum) or OUT. A kit piece holds one drum: the one it held goes
    out. A sample keeps how often its part drew it."""
    data = _load(name)
    samples = data.get("samples") or {}
    if voice not in samples:
        raise PackError(f"{name}: {voice} is not one of the pack's samples")
    drum = is_drum(samples[voice])
    allowed = (KIT if drum else PARTS) + (OUT,)
    if to not in allowed:
        raise PackError(f"{voice} is {'a drum' if drum else 'a pitched sample'}: it goes to {', '.join(allowed)}")
    voices = data.setdefault("voices", {})
    weight = 1
    for pool in POOLS:
        if voice in (voices.get(pool) or []):
            weight = max(weight, voices[pool].count(voice))
            voices[pool] = [v for v in voices[pool] if v != voice]
            if not voices[pool]:
                del voices[pool]
    kit = voices.get("drums") or {}
    for piece in [p for p, v in kit.items() if v == voice]:
        del kit[piece]
    if to in KIT:
        kit[to] = voice
    elif to != OUT:
        for pool in BASS if to == "bass" else (to,):
            voices.setdefault(pool, []).extend([voice] * weight)
    if kit:
        voices["drums"] = kit
    else:
        voices.pop("drums", None)
    _save(name, data)


def rename(name: str, new: str) -> None:
    if not _NAME.match(new or ""):
        raise PackError("a pack's name is lower-case letters, digits and _, starting with a letter, at most 24")
    check_folder_name(new, source=new)
    if (packs_dir() / new).exists():
        raise Exists(new)
    data = _load(name)
    data["name"] = new
    _check(name, data)
    # The folder moves first and the new name is written after it. Windows refuses the move while a file of the pack
    # is open, and the pack is then left as it was; written first, pack.json said the new name in the old folder.
    try:
        os.replace(packs_dir() / name, packs_dir() / new)
    except PermissionError:
        raise PackError(f"the pack is in use: {IN_USE}, then rename it again") from None
    try:
        _write(new, data)
    except OSError:
        os.replace(packs_dir() / new, packs_dir() / name)    # back as it was
        raise
    unload(name)


def delete(name: str, songs: bool = False, recount: bool = True) -> tuple[int, str]:
    """Remove a pack. Its songs' readings stay, and "your library" goes on counting them (the default, decided
    2026-12-07); with `songs`, the songs that are its own (own_songs) are forgotten as well, and the library is counted
    again (count_library; recount=False leaves the count to the caller: the player runs it in a process of its
    own). Returns (how many songs were forgotten, why none were tried or ""): a pack whose own songs cannot be told is
    removed all the same, and every song kept."""
    folder = packs_dir() / name
    if not (folder / PACK).is_file() or folder.parent != packs_dir():
        raise PackError(f"no pack named {name}")
    ids, why = own_songs(name) if songs else ([], "")
    unload(name)
    shutil.rmtree(folder)
    gone = _forget(ids) if ids else 0
    if gone and recount:
        count_library()
    return gone, why


def _records(skip: str | None = None) -> list[tuple[str, list | None, str]]:
    """What each pack here (but `skip`) says of the songs it was made from: [(its name, the reading ids it records or
    None, its game or "")]. Every folder with a pack file, a broken one too: it still stands for its songs."""
    root = packs_dir()
    out = []
    for folder in sorted(root.iterdir()) if root.is_dir() else []:
        if folder.name.startswith(".") or folder.name == skip or not (folder / PACK).is_file():
            continue
        why = _why(folder)
        ids = why.get(SONG_IDS)
        game = why.get("game")
        out.append((folder.name, [i for i in ids if isinstance(i, str)] if isinstance(ids, list) else None,
                    game if isinstance(game, str) else ""))
    return out


def _readings(write: bool = False):
    """The readings (translate/store.py) as a connection, or None where none are kept here. Read only unless `write`:
    store.connect writes as it opens (the schema's mark), and the window asks what is kept while an import's worker may
    be writing."""
    import sqlite3
    from ..translate import store
    path = store.default_path()
    if not path.is_file():
        return None
    return store.connect(path) if write else sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def own_songs(name: str) -> tuple[list[str], str]:
    """The songs in the readings that are a pack's own, by reading id, and why none can be told, or "". A pack imported
    since 2.3.0 records the songs it was made from (SONG_IDS); one imported before has no record and falls back to its
    game's name, which two packs can share, so only where no other pack has that game. Its own are those no other pack
    stands for: a song another pack records, or of a game another pack imported before 2.3.0 has, stays."""
    why = _why(packs_dir() / name)
    others = _records(skip=name)
    ids = why.get(SONG_IDS)
    game = why.get("game") if isinstance(why.get("game"), str) else ""
    if not isinstance(ids, list):
        if not game:
            return [], "it does not say which songs it was made from (it was not imported here, or was imported before 2.3.0)"
        shared = [n for n, _, g in others if g == game]
        if shared:
            return [], (f"it was imported before 2.3.0, which kept no record of its songs, and {shared[0]} has its game "
                        f"({game}) too, so which songs are its own cannot be told")
    db = _readings()
    if db is None:
        return [], ""
    try:
        games = dict(db.execute("SELECT id, game FROM songs"))
    finally:
        db.close()
    mine = ([i for i in dict.fromkeys(x for x in ids if isinstance(x, str)) if i in games] if isinstance(ids, list)
            else [i for i, g in games.items() if g == game])
    claimed, old_games = _claims(others)
    return [i for i in mine if i not in claimed and (games[i] or "") not in old_games], ""


def _claims(records) -> tuple[set, set]:
    """What packs stand for, from their _records: the song ids they record, and the games of those that record none
    (imported before 2.3.0), each standing for every song of its game."""
    return ({i for _, ids, _ in records for i in ids or ()},
            {g for _, ids, g in records if ids is None and g})


def pack_of_song(song_id: str | None) -> Path | None:
    """The pack file of the pack here that stands for a song of the readings (_claims: one that records the song among
    those it was made from, else one imported before 2.3.0, with no record, whose game is the song's); None where no
    pack here does: the song's game was deleted with its songs kept, or the readings do not hold it. For a song written
    from the library's vocabulary, which takes its band from one song of one game and names that game's samples."""
    if not song_id:
        return None
    records = _records()
    for name, ids, _ in records:
        if ids and song_id in ids and pack_file(name).is_file():
            return pack_file(name)
    older = [(name, game) for name, ids, game in records if ids is None and game and pack_file(name).is_file()]
    if not older:
        return None
    db = _readings()
    if db is None:
        return None
    try:
        row = db.execute("SELECT game FROM songs WHERE id = ?", (song_id,)).fetchone()
    finally:
        db.close()
    return next((pack_file(name) for name, game in older if row and game == row[0]), None)


def kept() -> list[dict]:
    """The songs in the readings that no pack here stands for (_claims), by game: [{"game", "songs"}], by the game's
    name. These are the songs a DELETE kept (its default), which "your library" goes on counting; forget_game takes a
    game's out."""
    db = _readings()
    if db is None:
        return []
    claimed, old_games = _claims(_records())
    counts = {}
    try:
        for sid, game in db.execute("SELECT id, game FROM songs"):
            if sid not in claimed and (game or "") not in old_games:
                counts[game or ""] = counts.get(game or "", 0) + 1
    finally:
        db.close()
    return [{"game": g, "songs": n} for g, n in sorted(counts.items())]


def outdated() -> list[dict]:
    """The songs in the readings that an older version read, by game: [{"game", "songs"}], by the game's name
    (store.outdated). They are left out of every count until the game is imported again, which reads them as this
    version does; LIBRARY says so."""
    from ..translate import store
    db = _readings()
    if db is None:
        return []
    try:
        return [{"game": g, "songs": n} for g, n in sorted(store.outdated(db).items())]
    finally:
        db.close()


def forget_game(game: str, recount: bool = True) -> int:
    """Forget the songs of a game that no pack here stands for (kept's), and count the library again (recount as for
    delete). Returns how many were forgotten."""
    db = _readings()
    if db is None:
        return 0
    claimed, old_games = _claims(_records())
    try:
        ids = [i for (i,) in db.execute("SELECT id FROM songs WHERE coalesce(game, '') = ?", (game or "",))
               if i not in claimed and (game or "") not in old_games]
    finally:
        db.close()
    gone = _forget(ids) if ids else 0
    if gone and recount:
        count_library()
    return gone


def _forget(ids: list[str]) -> int:
    from ..translate import store
    db = _readings(write=True)
    if db is None:
        return 0
    try:
        return store.forget(db, ids)
    finally:
        db.close()


def count_library(say=lambda *a: None):
    """The library's vocabulary counted again in this process (vocabularies.refit_library; the file removed where no
    song is left): its path, or None."""
    from .. import vocabularies
    return vocabularies.refit_library(say=say)


def count_library_apart(on_done) -> None:
    """The library's vocabulary counted again in a process of its own (the import's worker, run for its last stage
    alone: `--count-library`), and on_done(error) called from the following thread when it has ended: None, or why it
    was not counted. A process, not a thread of the player's: the count sets the samples' loudness the readings are
    counted with (rhythm.set_loudness), a global the writer sets and reads as it writes a song, and the player writes
    songs in a thread of its own, so either could have changed the other; and it is seconds of Python (about ten for
    one game's 68 songs) the window and the sound would have shared."""
    def run():
        try:
            done = subprocess.run(worker_command(["--count-library"]), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.PIPE, env=_worker_env(),
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError) as e:
            on_done(_said(e))
            return
        if done.returncode:
            err = done.stderr.decode("utf-8", errors="replace").strip().splitlines()
            on_done((err[-1] if err else f"the count stopped (exit {done.returncode})").removeprefix("bitcomposer.spc: "))
        else:
            on_done(None)
    threading.Thread(target=run, daemon=True).start()


def _files(base: Path, data: dict) -> list[str]:
    """The files a pack is: its pack file, its samples' WAVs and why they are where they are."""
    names = [PACK] + ([WHY] if (base / WHY).is_file() else [])
    for key, spec in (data.get("samples") or {}).items():
        f = spec.get("file") if isinstance(spec, dict) else None
        if not isinstance(f, str) or not stays_inside(f) or "\\" in f:
            raise PackError(f"samples.{key}.file: a file beside the pack file, in it or a folder under it")
        names.append(f)
    return list(dict.fromkeys(names))


def export(name: str, dest) -> Path:
    """The pack as one zip file of its folder's files, for ADD to bring back."""
    folder = packs_dir() / name
    dest = Path(dest)
    if dest.suffix.lower() != ".zip":
        dest = dest.with_name(dest.name + ".zip")
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for f in _files(folder, _load(name)):
            z.write(folder / f, f)
    return dest


def _unzip(src: Path, into: Path) -> Path:
    """An exported pack's files (plain names, nothing outside the zip), and
    the folder its pack file is in (the zip's top, or one folder down). A
    file that is no zip, or a zip with a member that cannot be unpacked (cut
    short, locked, packed a way zipfile has not), is a PackError as any other
    pack that cannot be read: the errors zipfile raises for them are not ones
    ADD's callers expect, and the player showed nothing."""
    try:
        with zipfile.ZipFile(src) as z:
            members = [m for m in z.infolist() if not m.is_dir()]
            if len(members) > MAX_FILES or sum(m.file_size for m in members) > MAX_UNZIPPED:
                raise PackError(f"{src.name}: too big for a pack")
            for m in members:
                parts_ = Path(m.filename).parts
                if not stays_inside(m.filename) or "\\" in m.filename:   # a drive-relative name (a:b.wav) joins outside on Windows
                    raise PackError(f"{src.name}: {m.filename}: not a file a pack holds")
                target = into.joinpath(*parts_)
                target.parent.mkdir(parents=True, exist_ok=True)
                try:
                    with z.open(m) as fin, open(target, "wb") as fout:
                        shutil.copyfileobj(fin, fout)
                except (RuntimeError, NotImplementedError, EOFError, zipfile.BadZipFile, zlib.error) as e:
                    raise PackError(f"{src.name}: cannot unpack {m.filename} ({e})") from None
    except zipfile.BadZipFile as e:
        raise PackError(f"{src.name}: not a zip file ({e})") from None
    if (into / PACK).is_file():
        return into
    found = [p.parent for p in into.glob(f"*/{PACK}")]
    if len(found) == 1:
        return found[0]
    raise PackError(f"{src.name}: no {PACK} in it")


def add(src, replace: bool = False) -> str:
    """Bring a pack in: an exported pack (a zip), a pack's folder, or its
    pack file. Checked whole before anything is copied; returns its name."""
    src = Path(src).expanduser()
    root = packs_dir()
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root, prefix=".add-") as tmp:
        tmp = Path(tmp)
        if src.is_dir():
            base, file = src, src / PACK
        elif src.suffix.lower() == ".zip":
            base = _unzip(src, tmp / "in")
            file = base / PACK
        else:
            base, file = src.parent, src
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise PackError(f"{src}: not a pack ({e})") from None
        pack, own = parse(data, base, source=str(src))
        name = check_folder_name(pack["name"], source=str(src))
        check_voices(name, own, source=str(src))
        target = root / name
        if target.exists() and not replace:
            raise Exists(name)
        stage = tmp / "pack"
        for f in _files(base, data):
            (stage / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(base / (f if f != PACK else file.name), stage / f)
        if target.exists():
            shutil.rmtree(target)
        os.replace(stage, target)
    unload(name)
    return name


def can_import() -> bool:
    """Whether this machine has the SNES emulator an import runs on."""
    from ..spc import emulate
    return emulate.available()


# The worker: an import runs `python -m bitcomposer.spc --pack ...` in a
# process of its own. The Windows build has no Python to give -m to:
# sys.executable is bitComposer.exe itself, so it is started with WORKER
# first and runs the same command instead of opening the window
# (tools/windows/launch_player.py). Its pool's helpers start that exe
# again too, which multiprocessing.freeze_support() there tells apart.
WORKER = "--bitcomposer-worker"
POLL = 0.2                           # seconds between looks at the worker's progress file


def worker_command(args: list[str]) -> list[str]:
    """How to run `python -m bitcomposer.spc ARGS` from this program."""
    if getattr(sys, "frozen", False):
        return [sys.executable, WORKER, *args]
    return [sys.executable, "-m", "bitcomposer.spc", *args]


def _worker_env() -> dict:
    """The environment for the worker: this one, with the folder holding this bitcomposer first on its path, so that the
    child runs the same code as the player that started it."""
    package = Path(__file__).resolve().parents[2]
    return dict(os.environ, PYTHONPATH=os.pathsep.join(
        [str(package)] + ([os.environ["PYTHONPATH"]] if os.environ.get("PYTHONPATH") else [])))


def run_worker(args: list[str]) -> int:
    """The worker mode: `python -m bitcomposer.spc ARGS` inside this program.
    A windowed executable may start with no sys.stdout or sys.stderr; where
    it was handed a file or a pipe for them, they are taken up again, so a
    traceback still reaches whoever started it."""
    for fd, name in ((1, "stdout"), (2, "stderr")):
        if getattr(sys, name) is None:
            try:
                setattr(sys, name, open(fd, "w", encoding="utf-8", errors="replace", closefd=False))
            except OSError:
                pass
    from ..spc.__main__ import main
    return main(args)


class Import:
    """A game's SPC files (a folder of them, a zip, an .rsn, .rar or .7z)
    made into a pack in a process of its own (it is the emulator's work,
    minutes for a whole soundtrack), the pack made anew in its place when
    it is done.

    The worker says how far it is, and why it stopped, in a file beside the
    pack being made (its --progress), not on its stdout: the Windows build
    is a windowed program, which may have none. on_stage(words) as each
    stage begins, on_progress(done, total) after each song of the stage (a
    stage counts its own songs: `done` and `total` start again with it, and
    `songs` keeps how many the first one read) and on_done(name, error) are
    called from the following thread. `notes` keeps what the worker says did
    not run (the lead pass, the vocabulary's count) without stopping."""

    def __init__(self, source, name: str | None = None, on_progress=None, on_done=None, on_stage=None):
        from ..translate.archives import is_archive
        from ..translate.pack import name_for
        self.source = Path(source)
        self.name = name or name_for(self.source.stem if is_archive(self.source) else self.source.name)
        check_folder_name(self.name)
        self.stage = packs_dir() / (STAGE + self.name)
        self.progress = packs_dir() / f"{STAGE}{self.name}.progress"
        self.errors = packs_dir() / f"{STAGE}{self.name}.errors"
        # The worker's temporary folder, where it unpacks an archive (pack.make) and renders the songs it hears (the
        # lead pass): its own, beside the packs, and removed at the import's end whatever the end. In the system's it
        # was removed only by the worker's own cleanup, which a STOP (the worker ended by force) never ran: every
        # stopped import left its unpacked SPC files there. A quit before the end leaves it to clear_leftovers.
        self.temp = packs_dir() / f"{STAGE}{self.name}.temp"
        self.on_progress = on_progress or (lambda done, total: None)
        self.on_done = on_done or (lambda name, error: None)
        self.on_stage = on_stage or (lambda words: None)
        self.done = self.total = 0                          # the songs of the stage the worker is at
        self.songs = 0                                      # the songs read: the first stage's that counted any
        self.doing = ""                                     # the stage the worker says it is at
        self.notes = []                                     # the steps it says did not run, in its words
        self._reading = None                                # that first stage
        self.proc = None
        self._cancelled = False

    def start(self) -> None:
        from ..translate import archives
        if not can_import():
            from ..spc.emulate import INSTALL
            raise PackError(f"importing needs the SNES emulator, bitcomposer-emu: {INSTALL}")
        if self.source.suffix.lower() in archives.BY_PROGRAM and not archives.program():
            raise PackError(f"{self.source.name}: unpacking it needs an archive program, {archives.INSTALL}")
        packs_dir().mkdir(parents=True, exist_ok=True)
        shutil.rmtree(self.stage, ignore_errors=True)
        shutil.rmtree(self.temp, ignore_errors=True)
        self.temp.mkdir()
        self.progress.write_text("", encoding="utf-8")
        env = _worker_env()
        env.update({name: str(self.temp) for name in ("TMPDIR", "TEMP", "TMP")})   # Python's tempfile reads them in turn
        quiet = getattr(subprocess, "CREATE_NO_WINDOW", 0)   # Windows: a console python.exe opens no console
        with open(self.errors, "w", encoding="utf-8") as errors:
            self.proc = subprocess.Popen(self.command(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                         stderr=errors, env=env, creationflags=quiet)
        threading.Thread(target=self._follow, daemon=True).start()

    def command(self) -> list[str]:
        return worker_command(["--pack", str(self.stage), "--name", self.name,
                               "--progress", str(self.progress), str(self.source)])

    def _read_progress(self, seen: int) -> tuple[int, str]:
        """Lines added to the progress file since `seen` characters: the
        stages and their songs are passed on, the notes kept; the last error
        line, if any, is returned."""
        try:
            text = self.progress.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return seen, ""
        error = ""
        end = text.rfind("\n") + 1                      # whole lines only
        for line in text[seen:end].splitlines():
            words = line.split()
            if len(words) == 3 and words[0] == "progress" and words[1].isdigit() and words[2].isdigit():
                self.done, self.total = int(words[1]), int(words[2])
                if self._reading in (None, self.doing):
                    self._reading, self.songs = self.doing, self.done
                self.on_progress(self.done, self.total)
            elif line.startswith("stage "):
                self.doing = line[6:]
                self.done = self.total = 0
                self.on_stage(self.doing)
            elif line.startswith("note "):
                self.notes.append(line[5:])
            elif line.startswith("error "):
                error = line[6:]
        return max(seen, end), error

    def _follow(self) -> None:
        seen, error = 0, ""
        while self.proc.poll() is None:
            seen, e = self._read_progress(seen)
            error = e or error
            time.sleep(POLL)
        seen, e = self._read_progress(seen)
        error = e or error
        code = self.proc.wait()
        # Whatever goes wrong from here on is said to on_done: raised in this thread, it was said nowhere, and the
        # window showed the last stage for ever.
        try:
            name, why = self._finish(code, error)
        except Exception as e:
            shutil.rmtree(self.stage, ignore_errors=True)
            name, why = None, f"the import could not be finished ({_said(e)})"
        _remove_tree(self.temp)
        self.on_done(name, why)

    def _finish(self, code: int, error: str) -> tuple[str | None, str | None]:
        """The import's end, once its worker has stopped: (its pack's name, None), the pack made anew in its place;
        or (None, why), the stage removed and the pack here before left as it was."""
        try:
            err = self.errors.read_text(encoding="utf-8", errors="replace").strip().splitlines()
        except OSError:
            err = []
        for f in (self.progress, self.errors):
            f.unlink(missing_ok=True)
        if self._cancelled:
            shutil.rmtree(self.stage, ignore_errors=True)
            return None, "cancelled"
        if code != 0 or not (self.stage / PACK).is_file():
            shutil.rmtree(self.stage, ignore_errors=True)
            why = error or (err[-1] if err else f"the import stopped (exit {code})")
            return None, why.removeprefix("bitcomposer.spc: ")
        target = packs_dir() / self.name
        old = packs_dir() / f"{STAGE}{self.name}.old"
        unload(self.name)
        shutil.rmtree(old, ignore_errors=True)
        aside = target.exists()
        if aside:
            # The pack here is moved aside, not removed in place: on Windows a file of it held open survived the
            # removal, the move in was refused, and the old pack was left gutted. Refused here, nothing has changed.
            try:
                os.replace(target, old)
            except PermissionError:
                shutil.rmtree(self.stage, ignore_errors=True)
                return None, f"the pack {self.name} is in use: {IN_USE}, then import again"
        try:
            os.replace(self.stage, target)
        except OSError:
            if aside:
                os.replace(old, target)                     # the old pack back in its place
            raise
        shutil.rmtree(old, ignore_errors=True)              # what is left of it goes at the next start (clear_leftovers)
        return self.name, None

    def cancel(self) -> None:
        if self.proc and self.proc.poll() is None:
            self._cancelled = True
            if sys.platform.startswith("win") and _end_tree(self.proc.pid):
                return
            self.proc.kill()


def _end_tree(pid: int) -> bool:
    """End a process and every process it started (Windows): the import's worker with its pool's helpers, which it
    starts as processes of their own. Killed alone, the worker left them running, each until its broken pipe had been
    said. Returns whether taskkill ended them."""
    taskkill = os.path.join(os.environ.get("SystemRoot") or r"C:\Windows", "System32", "taskkill.exe")
    try:
        done = subprocess.run([taskkill, "/T", "/F", "/PID", str(pid)], stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def _remove_tree(path: Path, tries: int = 10, wait: float = 0.2) -> None:
    """Remove a folder, trying again for about 2 s while some of it is left: on Windows a process ended by force lets
    go of its files a moment after taskkill returns. What is still left then goes at the next start (clear_leftovers)."""
    for i in range(tries):
        shutil.rmtree(path, ignore_errors=True)
        if not path.exists() or i == tries - 1:
            return
        time.sleep(wait)


def _said(e: Exception) -> str:
    """An error in words: an OSError's own and the file it names, without the quotes and doubled backslashes of its
    str() (a path's repr)."""
    if isinstance(e, OSError) and e.strerror:
        return f"{e.strerror}: {e.filename}" if e.filename else e.strerror
    return f"{type(e).__name__}: {e}"


def clear_leftovers() -> None:
    """Take away what imports stopped before their end left beside the packs: a stage folder, its progress and errors
    files and its worker's temporary folder (each named .import-...). A quit while an import runs, or a crash, leaves them. An old pack moved aside
    (.import-<name>.old) is put back where no pack <name> is, since it is then the only copy (the player stopped before
    the new pack got in, or putting it back failed); it is removed only where the new pack is in. Called as the player
    starts, before any import of its runs."""
    root = packs_dir()
    if not root.is_dir():
        return

    def only_copy(p: Path) -> str | None:
        """The pack's name, where p is an old pack moved aside and no pack of its name is here."""
        name = p.name[len(STAGE):-len(".old")]
        if p.name.endswith(".old") and p.is_dir() and not p.is_symlink() and not (root / name).exists():
            return name
        return None
    for p in sorted(root.glob(STAGE + "*.old")):            # first, before anything is removed
        name = only_copy(p)
        if name and _NAME.match(name):
            try:
                os.replace(p, root / name)
            except OSError:
                pass                                        # left as it is, for a later start
    for p in root.glob(STAGE + "*"):
        if only_copy(p) is not None:
            continue                                        # an old pack that could not be put back is never removed
        try:
            if p.is_dir() and not p.is_symlink():
                shutil.rmtree(p)
            else:
                p.unlink()
        except OSError:
            pass                                            # one held open goes at a later start


def preview(name: str, voice: str, part: str, path) -> Path:
    """A short phrase of one of a pack's voices as an IT module, in the
    register of the part it is in: a run up and a held note (a held chord
    for harmony, a quick arpeggio for an arp, a bass figure low), four hits
    for a drum."""
    from ..instruments import _make_sample
    from ..it_format import ITNote, ITPattern, NOTE_OFF, write_it_file
    from .packfile import load_pack_file
    data = _load(name)
    load_pack_file(pack_file(name))
    own = voice in (data.get("samples") or {})
    sample = _make_sample(f"{name}_{voice}" if own else voice)
    pat = ITPattern(rows=32, channels=4)

    def put(row, ch, note):
        pat.data[row][ch] = ITNote(note=note, instrument=1 if note < 120 else 0, volume=64 if note < 120 else 255)

    if part in KIT or (own and is_drum(data["samples"][voice])):
        for row in (0, 4, 8, 12):
            put(row, 0, 60)
    elif part == "harmony":
        for ch, n in enumerate((60, 64, 67)):
            put(0, ch, n)
            put(16, ch, NOTE_OFF)
    elif part == "arp":
        for row in range(16):
            put(row, 0, (72, 76, 79, 84)[row % 4])
        put(16, 0, NOTE_OFF)
    else:
        low = part == "bass"
        run = (36, 43, 48, 43) if low else (72, 76, 79, 84)
        for i, n in enumerate(run):
            put(2 * i, 0, n)
        put(8, 0, run[0] if low else 84)
        put(20, 0, NOTE_OFF)
    write_it_file(str(path), f"{name} {voice}", [sample], [pat], [0], tempo=125, speed=6, num_channels=4)
    return Path(path)
