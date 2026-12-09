"""The vocabularies a song may be written from (docs/IDIOM.md, phase 6): a
game's tables, fitted on its songs' readings, the statistics of how its music
is put together and none of its samples.

Three kinds, one namespace (`names()`):
- shipped: one gzipped JSON file beside this module, the `tables` of a format
  2 pack file (`packs/packfile.py`); `default` is what GENERATE writes from
  (its `source` says what it was fitted on: Final Fantasy VI's 68 songs, as
  far as the writing has gone; the window and a song's message call it
  bitComposer's own, the README says where it was learned);
- `library`: fitted over every song the user has imported, all games
  together, kept as `vocabularies/library.json` in the data folder and
  counted again after each import, and after songs are forgotten (LIBRARY's
  DELETE with its songs, FORGET);
- `pack:<name>`: an imported pack's own tables (a format 2 pack), the game's
  vocabulary beside its samples.

A vocabulary is `ready()` with MIN_SONGS songs behind it (measured 2026-10-30:
fitted on fewer than 40 of FFVI's songs the written drums are not the game's);
a shipped one always is. One that is not ready is small, not withheld: the
window offers it behind a warning the listener accepts, and the command line
takes any."""
from __future__ import annotations

import gzip
import json
import os
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT = "default"                   # the shipped vocabulary GENERATE writes from without a choice
LIBRARY = "library"                   # the vocabulary over everything imported
PACK_PREFIX = "pack:"                 # an imported pack's own tables
MIN_SONGS = 40                        # songs under which a library or pack vocabulary is small: the window offers it behind a warning
_shipped: dict[str, dict] = {}


def shipped() -> list[str]:
    return sorted(f[:-len(".json.gz")] for f in os.listdir(HERE) if f.endswith(".json.gz"))


def library_dir() -> Path:
    from ..packs.library import data_dir
    return data_dir() / "vocabularies"


def library_path() -> Path:
    return library_dir() / f"{LIBRARY}.json"


def pack_name(name: str) -> str | None:
    """The pack an imported-pack vocabulary belongs to, else None."""
    return name[len(PACK_PREFIX):] if name.startswith(PACK_PREFIX) else None


def _tabled_packs(faults: list | None = None) -> dict[str, dict]:
    """{pack name: its pack file's data} for the packs in the library that carry tables, each pack file read once (a
    pack whose pack file is broken is left out, and said in `faults`: library.read_packs)."""
    from ..packs import library, packfile
    out = {}
    try:
        for folder, data in library.read_packs(faults):
            if isinstance(data.get(packfile.TABLES), dict) and data[packfile.TABLES].get("tables"):
                out[folder.name] = data
    except OSError:
        pass
    return out


def names(faults: list | None = None, tabled: dict | None = None) -> list[str]:
    """Every vocabulary on this machine: the shipped ones, the library's where it exists, each tabled pack's.
    `faults`: a line for each library pack left out as broken. `tabled`, here and below: the library's tabled packs
    as _tabled_packs read them, for a caller asking several things at once (otherwise every pack file is read
    again, megabytes of tables each for an imported game)."""
    out = shipped()
    if library_current():
        out.append(LIBRARY)
    out += [PACK_PREFIX + n for n in sorted(_tabled_packs(faults) if tabled is None else tabled)]
    return out


def library_current() -> bool:
    """Whether the library's vocabulary is there and was counted on this reader's readings (its source says which
    reader's: `reader`, translate/store.py's VERSION at the count). One an older release counted is over songs that
    are not counted any more (store.outdated), and it is not offered: after an upgrade LIBRARY had shown "your
    library, 41 songs, VOCABULARY READY" above the list of those same 41 songs as read by an older version and left
    out. The file stays; the next count (an import, a delete, FORGET) writes it again or removes it."""
    from ..translate import store
    if not library_path().is_file():
        return False
    try:
        source = json.loads(library_path().read_text(encoding="utf-8")).get("source") or {}
    except (OSError, ValueError, AttributeError):
        return False
    return source.get("reader") == store.VERSION


def path(name: str) -> str:
    """A shipped vocabulary's file."""
    p = os.path.join(HERE, f"{name}.json.gz")
    if not os.path.exists(p):
        raise KeyError(f"no shipped vocabulary {name!r} (have {', '.join(shipped())})")
    return p


def raw(name: str, tabled: dict | None = None) -> dict:
    """The vocabulary as written: {"source": {...}, "tables": {name: entry}}."""
    if name in shipped():
        if name not in _shipped:
            with gzip.open(path(name), "rt", encoding="utf-8") as f:
                _shipped[name] = json.load(f)
        return _shipped[name]
    if name == LIBRARY:
        if not library_current():
            raise KeyError("no library vocabulary yet: import a game first" if not library_path().is_file() else
                           "the library vocabulary was counted by an older version: import your games again")
        return json.loads(library_path().read_text(encoding="utf-8"))
    pn = pack_name(name)
    if pn:
        from ..packs import packfile
        packs = _tabled_packs() if tabled is None else tabled
        if pn not in packs:
            raise KeyError(f"no imported pack {pn!r} with tables")
        return packs[pn][packfile.TABLES]
    raise KeyError(f"no vocabulary {name!r} (have {', '.join(names(tabled=tabled))})")


def source(name: str, tabled: dict | None = None) -> dict:
    return dict(raw(name, tabled).get("source") or {})


def songs(name: str, tabled: dict | None = None) -> int:
    """How many songs the vocabulary was fitted on."""
    return int(source(name, tabled).get("songs") or 0)


def label(name: str, tabled: dict | None = None) -> str:
    """What the vocabulary is called in a song's message and the window."""
    if name == LIBRARY:
        return "your library"
    pn = pack_name(name)
    if pn:
        data = (_tabled_packs() if tabled is None else tabled).get(pn) or {}
        return data.get("label") or pn
    s = source(name, tabled)
    return s.get("label") or s.get("game") or name


def ready(name: str, tabled: dict | None = None) -> bool:
    """Whether the window offers it without a warning: a shipped vocabulary always, a fitted one with MIN_SONGS songs
    behind it. One that is not ready is offered as small, to be accepted before it is written from."""
    return name in shipped() or songs(name, tabled) >= MIN_SONGS


def load(name: str) -> dict:
    """The vocabulary's tables as the writer draws from them (packtables.read)."""
    from ..translate import packtables
    return packtables.read(raw(name))


def listing() -> list[dict]:
    """[{name, label, songs, ready, kind}] for the window and the command line, each library pack read once for the
    whole list (it had been read again for each name and for each of its facts)."""
    tabled = _tabled_packs()
    out = []
    for n in names(tabled=tabled):
        kind = "shipped" if n in shipped() else "library" if n == LIBRARY else "pack"
        try:
            out.append({"name": n, "label": label(n, tabled), "songs": songs(n, tabled), "ready": ready(n, tabled), "kind": kind})
        except (KeyError, OSError, TypeError, ValueError):                # TypeError: a song count that is no number
            continue
    return out


def refit_library(db=None, say=lambda *a: None, also=()) -> Path | None:
    """The library vocabulary counted again over every song in the readings, all games together, with every imported
    pack's samples' loudness known to the count, and the pack folders' in `also` (an import's new pack, still in its
    stage folder, which library.listing() skips); written to library_path(). None where the readings hold no song, and
    the file an earlier count wrote is removed then: songs forgotten (LIBRARY's DELETE with its songs, FORGET) can leave
    none, and the file left in place went on offering a library of songs no longer kept."""
    from ..packs import library
    from ..translate import packtables, rhythm, store
    db = db or store.connect()
    loud, strikes = {}, {}
    for folder in [Path(p["path"]).parent for p in library.listing()] + [Path(f) for f in also]:
        try:
            t = rhythm.load_loudness(folder)
            loud.update(t)
            strikes.update(getattr(t, "strikes", {}) or {})
        except (OSError, ValueError):
            continue
    rhythm.set_loudness(loud, strikes)
    data = packtables.build(db, None, say=say)
    n = int(data.get("source", {}).get("songs") or 0)
    if not n:
        library_path().unlink(missing_ok=True)
        return None
    games = sorted({r[0] for r in db.execute(f"SELECT DISTINCT game FROM songs WHERE {store.CURRENT}", (store.VERSION,))})   # the games counted
    data["source"].update({"game": LIBRARY, "label": "My library", "songs": n, "games": games})
    library_dir().mkdir(parents=True, exist_ok=True)
    library_path().write_text(json.dumps(data, separators=(",", ":")) + "\n", encoding="utf-8")
    say(f"{library_path()}: the library vocabulary over {n} songs of {len(games)} games")
    return library_path()
