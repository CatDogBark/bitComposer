"""The player engine: a folder of modules, playback through libopenmpt, the
live mixer, auto-generate with prune and KEEP, and the state that survives
a restart. No toolkit and no D-Bus in here: the window (window.py) and the
tray are faces over it.

Lifted from the Plasma widget's D-Bus daemon (2026-10-18; the widget and
the daemon were removed in 1.0.0rc3, the player doing what they did).
Differences from that daemon: generation runs in-process (compose_and_save
in a thread) rather than through the bitcomposer command, since the player
ships with the generator; events reach the face through a scheduler it
provides (a queued Qt signal in the window) instead of GLib directly.
"""
import collections
import ctypes
import json
import math
import os
import random
import re
import shlex
import struct
import sys
import tempfile
import threading
import time
from pathlib import Path

from . import level as leveling, said
from .openmpt import Module, SAMPLE_RATE, LibraryMissing
from .audio import make_output, OutputUnavailable, Pacer, CHANNELS

EXTENSIONS = {".mod", ".xm", ".it", ".s3m", ".mptm"}
FRAMES_PER_BUFFER = 2048
VOLUME_MAX = 3.0
MEASURE_JOIN = 2.0                 # seconds a shutdown waits for the song being measured in the background
DECODE_JOIN = 0.5                  # seconds a stop waits for the decode thread, before closing its output and again after
_LIMIT_KNEE = 20000.0
_LIMIT_SPAN = 32767.0 - _LIMIT_KNEE

# Auto-generated tracks are "(auto) <Title>.it": the mark in front, so a file
# browser sorts them together. It marks them for pruning and KEEP strips it.
# Earlier ones were "<Title> (auto).it" and, before that,
# "bitcomposer_auto_<time>.it"; both still count, so they rotate out.
AUTOGEN_PREFIX = "(auto) "
AUTOGEN_LEGACY_SUFFIX = " (auto)"
AUTOGEN_LEGACY_PREFIX = "bitcomposer_auto_"
AUTOGEN_MAX = 10

LEGACY_LAYOUT = ["melody", "harmony", "harmony", "harmony", "bass", "arp",
                 "kick", "snare", "hihat", "tom", "crash", "openhat", "echo.melody", "echo.melody"]


def default_music_dir() -> Path:
    env = os.environ.get("BITCOMPOSER_MUSIC_DIR")
    if env:
        return Path(env).expanduser()
    music = _xdg_music_dir() or _windows_music_dir() or Path.home() / "Music"
    return (music if music.is_dir() else Path.home()) / "bitComposer"


FOLDERID_MUSIC = "4BD8D571-6D19-48D3-BE97-422220080E43"


def _windows_music_dir() -> Path | None:
    """Windows' own Music folder (the Music known folder), wherever the user put it: moved to another drive, or into
    OneDrive, which the home folder's Music missed. None anywhere else, or where Windows does not say."""
    if not sys.platform.startswith("win"):
        return None
    try:
        import uuid
        guid = (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(FOLDERID_MUSIC).bytes_le)   # a GUID as Windows lays it out
        found = ctypes.c_void_p()
        rc = ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(found))
        try:
            return Path(ctypes.wstring_at(found.value)) if rc == 0 and found.value else None
        finally:
            ctypes.windll.ole32.CoTaskMemFree(found)      # the caller frees the string, whether the call succeeded or not
    except (AttributeError, OSError, ValueError):
        return None


def _xdg_music_dir() -> Path | None:
    """The desktop's own Music folder (XDG user dirs: GNOME, Plasma and the
    rest keep it in user-dirs.dirs, translated or moved as the user set it)."""
    if not sys.platform.startswith("linux"):
        return None
    conf = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "user-dirs.dirs"
    try:
        for line in conf.read_text().splitlines():
            if line.startswith("XDG_MUSIC_DIR="):
                value = line.split("=", 1)[1].strip().strip('"').replace("$HOME", str(Path.home()))
                path = Path(value)
                return path if path != Path.home() else None      # unset means $HOME: no Music folder
    except OSError:
        pass
    return None


def state_file() -> Path:
    # An empty variable is an unset one (the XDG spec says so of XDG_CONFIG_HOME): read as a path, it put the settings,
    # the levels, the window's settings and the single-instance socket's name under whatever folder the player started in.
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("APPDATA") or Path.home())
        return base / "bitComposer" / "player.json"
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "bitcomposer" / "player.json"


def levels_file() -> Path:
    """The levels measured so far (level.Levels), beside the settings."""
    return state_file().with_name("levels.json")


def _soft_limit(y: float) -> int:
    a = abs(y)
    if a <= _LIMIT_KNEE:
        return int(y)
    lim = _LIMIT_KNEE + _LIMIT_SPAN * math.tanh((a - _LIMIT_KNEE) / _LIMIT_SPAN)
    return int(lim) if y > 0 else -int(lim)


def _heard_now(kept: collections.deque, now: float, lag: float, levels: list) -> list:
    """The levels that are sounding now: the ones rendered `lag` seconds ago. `levels`, just rendered, are kept with
    their time (`now`); the newest kept that are `lag` old or more are returned, the older dropped; until any is that
    old (a song's first quarter second) every channel is at 0."""
    kept.append((now, levels))
    while len(kept) > 1 and kept[1][0] <= now - lag:
        kept.popleft()
    return kept[0][1] if kept[0][0] <= now - lag else [0.0] * len(levels)


def _apply_gain(raw: bytes, n: int, gain: float) -> bytes:
    samples = struct.unpack(f"<{n}h", raw)
    scaled = [s * gain for s in samples]
    if gain > 1.0 and max(map(abs, scaled)) > _LIMIT_KNEE:
        out = [_soft_limit(y) for y in scaled]
    else:
        out = [max(-32768, min(32767, int(y))) for y in scaled]
    return struct.pack(f"<{n}h", *out)


def parse_message(message: str) -> dict:
    """The machine-readable lines bitcomposer writes into the song message:
    layout (every channel's role), voices (role=name), drew (what the song
    drew), echo; and a converted or written module's echo channels (each
    repeat channel's voice, both counted from 0 here) and master channel.
    Older files without a layout line get the 14-channel one."""
    out = {"layout": None, "voices": {}, "drew": {}, "echo": "", "echo_of": {}, "master": None, "lines": []}
    for line in message.replace("\r", "\n").split("\n"):
        line = line.strip()
        if not line:
            continue
        if line.startswith("layout:"):
            out["layout"] = [p.strip() for p in line[7:].split(",") if p.strip()]
        elif line.startswith("voices:"):
            out["voices"] = dict(p.split("=", 1) for p in line[7:].split(",") if "=" in p)
        elif line.startswith("drew:"):
            out["drew"] = dict(p.split("=", 1) for p in line[5:].split(",") if "=" in p)
        elif line.startswith("echo:"):
            out["echo"] = line[5:].strip()
        elif line.startswith("echo channels:"):                  # "1=8-16, 4=17-25": the voice, its repeats' channels, from 1
            for voice, first, last in re.findall(r"(\d+)=(\d+)-(\d+)", line):
                for ch in range(int(first), int(last) + 1):
                    out["echo_of"][ch - 1] = int(voice) - 1
        elif line.startswith("master channel:") and line[15:].strip().isdigit():
            out["master"] = int(line[15:]) - 1
        else:
            out["lines"].append(line)
    return out


_TEMPO = re.compile(r"^\d+ BPM$")
_SAID_OF_EVERY_SONG = (": the band, the figures, the tune and its",
                       "balance drawn from a vocabulary of counted habits, none of any song's notes.")
DETAIL_LINES = 6                       # a module's message can run to pages: this many of its lines at most


def song_card(lines: list[str], title: str, drew: dict) -> tuple[list[str], list[str]]:
    """What the window says of a song, from its message's lines (parse_message's "lines"): (the facts beside the
    title, the details kept behind MORE). The facts are a bitComposer song's key, tempo and form, or a converted
    song's game and composer; any other module has none. The details are the message's other lines, less what a
    written song's message says of every written song alike."""
    if not lines:
        return [], []
    head = [p.strip() for p in lines[0].split(" - ")]
    rest = lines[1:]
    tempo = next((i for i, p in enumerate(head) if _TEMPO.match(p)), 0)
    if tempo:                                              # written: "Title - C# major - 120 BPM - form A B C B D"
        facts = head[tempo - 1:]
    elif len(head) > 1 and title.strip() and head[0][:25].strip() == title.strip()[:25].strip():
        facts = head[1:]                                   # converted: "Title - Game - Composer" (a module's name holds 25 letters)
    elif rest and any(_TEMPO.match(p.strip()) for p in rest[0].split(" - ")):
        facts = [p.strip() for p in rest[0].split(" - ")]  # Classic: the title alone, then "G harmonic minor - 106 BPM"
        if drew.get("form"):
            facts.append(f"{drew['form']} form")
        rest = rest[1:]
    else:
        facts = []
        rest = lines if len(head) == 1 and lines[0].strip() != title.strip() else rest
    details = []
    for line in rest:
        if line == _SAID_OF_EVERY_SONG[1]:
            continue
        if line.endswith(_SAID_OF_EVERY_SONG[0]):
            line = line[:-len(_SAID_OF_EVERY_SONG[0])]
        if line.startswith("performance: "):
            line = line[len("performance: "):]
        details.append(line)
    return facts, details[:DETAIL_LINES]


def band_parts(layout: list[str], channels: int, echo_of: dict[int, int], master: int | None) -> list[int]:
    """The channels THE BAND's M and S act on: the named ones that are a part's, not an echo's nor the master volume's."""
    return [c for c, role in enumerate(layout[:channels]) if not role.startswith("echo.") and c not in echo_of and c != master]


def silenced(layout: list[str], channels: int, muted: set[int], soloed: set[int],
             echo_of: dict[int, int], master: int | None) -> tuple[set[int], bool]:
    """The channels to silence for THE BAND's M and S. A part's channel is heard if it is soloed, where any is, and
    otherwise if it is not muted. An echo goes with what it echoes and is never muted or soloed of its own: Classic's
    returns ("echo.<role>") once none of the role's channels is heard, a written or converted song's repeats with their
    voice (`echo_of`). Channels past the layout that no voice is named for (a written song from before the echo
    channels line) are all silenced while any part is, since whose echo is whose cannot be told. The master channel is
    never silenced: muted, its volume moves and the fade would not be played. Returns (the channels, whether an echo
    nobody is named for went with them)."""
    named = layout[:channels]
    rows = band_parts(layout, channels, echo_of, master)
    solo = soloed & set(rows)
    heard = (lambda c: c in solo) if solo else (lambda c: c not in muted)
    silent = {c for c in rows if not heard(c)}
    for c, role in enumerate(named):
        if role.startswith("echo."):
            voices = [v for v in rows if named[v] == role[5:]]
            if voices and not any(heard(v) for v in voices):
                silent.add(c)
    silent.update(c for c, v in echo_of.items() if v in rows and not heard(v) and 0 <= c < channels)
    unnamed = [c for c in range(len(named), channels) if c not in echo_of and c != master]
    echo_off = bool(unnamed) and any(not heard(c) for c in rows)
    if echo_off:
        silent.update(unnamed)
    silent.discard(master)
    return silent, echo_off


def write_channel_volumes(path: str, volumes: list[int]) -> None:
    """Patch an .it file's channel volumes (header bytes 0x80+ch) in place.
    The file keeps its modification time: the playlist is newest first by
    it, and a remix is not a new song."""
    vals = bytes(max(0, min(64, int(v))) for v in volumes[:64])
    st = os.stat(path)
    with open(path, "r+b") as f:
        if f.read(4) != b"IMPM":
            raise ValueError("not an IT module")
        f.seek(0x80)
        f.write(vals)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))


class Player:
    """Playlist, transport, mixer, auto-generate. Thread-safe where the
    decode thread meets the face; the face calls everything else from its
    own thread and gives `schedule` so the engine can call back into it."""

    def __init__(self, music_dir: Path | None = None, schedule=None, output_kind: str | None = None):
        self.music_dir = Path(music_dir or default_music_dir())
        self.schedule = schedule or (lambda fn: fn())
        self.output_kind = output_kind
        self.playlist: list[str] = []
        self.shuffle_order: list[int] = []
        self.current_index = -1
        self.shuffle = False
        self.module: Module | None = None
        self.status = "Stopped"
        self.volume = 1.0
        self.width = 1.0               # the stereo width heard: 1.0 the pans as written, less pulled toward centre (WIDTH)
        self.level_on = True           # every song played at one common level (LEVEL; level.py)
        self._level_gain = 1.0         # the loaded song's trim to that level, a gain beside the volume
        self._level_db = None          # and the level it was measured at (None: not measured, or silent)
        self._levels_lock = threading.Lock()
        self._measure_thread = None
        self._measure_stop = threading.Event()
        self._closed = False           # shut down: nothing is written after it
        self.auto_generate = False
        self.auto_generate_settings = ""
        self._generating = False
        self._title_cache: dict[str, tuple[float, str]] = {}
        self._live_mix: dict[int, int] = {}
        self._muted: set[int] = set()        # THE BAND's M and S, for the loaded song only
        self._soloed: set[int] = set()
        self._silent: set[int] = set()       # the channels they silence in the module
        self._echo_off = False
        self._master: int | None | bool = False   # the loaded module's master volume channel; False until looked for
        self._lock = threading.Lock()
        self._out = None                   # the playing decoder's output, once its thread has opened it
        self.opening = False               # the playing decoder is still opening its output: "Playing", no sound yet
        self._when_open = []               # what waits for that open to be over (_after_open)
        self._decode_thread = None
        self._stop_event = threading.Event()
        self._pause_position = 0.0
        self._pacer = None                 # the playing decoder's (audio.Pacer): how far its position is ahead of the sound
        self._heard = collections.deque()  # the meters' levels as rendered, each with its time, until the sound reaches it
        self._buf = (ctypes.c_int16 * (FRAMES_PER_BUFFER * CHANNELS))()
        self.on_change = None          # face callback: anything the face shows changed
        self._preview_stop = threading.Event()
        self._preview_resume = False   # a song paused for a preview, to go on after it
        self.on_log = print
        self.last_error = ""
        saved = self._load_state()
        try:
            self.volume = max(0.0, min(VOLUME_MAX, float(saved.get("volume", 1.0))))
        except (TypeError, ValueError):
            pass
        try:
            self.width = max(0.0, min(1.0, float(saved.get("width", 1.0))))
        except (TypeError, ValueError):
            pass
        self.level_on = bool(saved.get("level", True))
        self._levels = leveling.Levels(levels_file())
        self.shuffle = bool(saved.get("shuffle", False))
        self.auto_generate = bool(saved.get("auto_generate", False))
        self.auto_generate_settings = str(saved.get("auto_generate_settings", ""))
        # The one thing the player sends over the network on its own: asking
        # GitHub's releases list for a newer version at start. Off = never.
        self.check_updates = bool(saved.get("check_updates", True))
        # Release candidates offered to a release player too (a tester's
        # choice, off by default); a candidate player always sees them.
        self.prereleases = bool(saved.get("prereleases", False))
        # A close to the tray says what the player is doing there (SET > TRAY NOTE; the face says it).
        self.tray_note = bool(saved.get("tray_note", True))
        if saved.get("music_dir") and music_dir is None and not os.environ.get("BITCOMPOSER_MUSIC_DIR"):
            self.music_dir = Path(saved["music_dir"])
        self.chosen_dir = self.music_dir   # the folder asked for, and saved; music_dir is the one in use (_find_music_dir)
        self._spare_dir = None             # a temporary folder made to stand in for it, once one was needed

    # ── state ──
    def _load_state(self) -> dict:
        try:
            with open(state_file()) as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}

    def persist(self) -> None:
        try:
            p = state_file()
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = str(p) + ".tmp"
            with open(tmp, "w") as fh:
                json.dump({"volume": round(self.volume, 3), "width": round(self.width, 3), "level": self.level_on,
                           "shuffle": self.shuffle,
                           "auto_generate": self.auto_generate,
                           "auto_generate_settings": self.auto_generate_settings,
                           "check_updates": self.check_updates,
                           "prereleases": self.prereleases,
                           "tray_note": self.tray_note,
                           "music_dir": str(self.chosen_dir)}, fh)
            os.replace(tmp, p)
        except OSError as e:
            self.on_log(f"[STATE] could not save: {e}")

    def _changed(self) -> None:
        if self.on_change:
            self.schedule(self.on_change)

    # ── playlist ──
    def _find_music_dir(self) -> None:
        """The folder in use: the one chosen, made where it is not there yet. One that could not be made (a drive not
        plugged in, a share that is gone, a drive letter that is not there) stopped the player from starting, with
        nothing on screen. Another folder stands in for it now, the default one or failing that a temporary one, and the
        window says so; the chosen folder stays the saved one, and the first scan that can make it goes back to it."""
        try:
            self.chosen_dir.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            if self.music_dir == self.chosen_dir or not self.music_dir.is_dir():
                self.music_dir = self._stand_in()
                self.on_log(f"[FOLDER] cannot reach {self.chosen_dir} ({e.strerror or e}): using {self.music_dir} until it is back")
            return
        if self.music_dir != self.chosen_dir:
            self.music_dir = self.chosen_dir
            self.on_log(f"[FOLDER] {self.chosen_dir} is back")

    def _stand_in(self) -> Path:
        default = default_music_dir()
        if default != self.chosen_dir:
            try:
                default.mkdir(parents=True, exist_ok=True)
                return default
            except OSError:
                pass
        if self._spare_dir is None or not self._spare_dir.is_dir():
            self._spare_dir = Path(tempfile.mkdtemp(prefix="bitcomposer-songs-"))
        return self._spare_dir

    def scan(self) -> None:
        self._find_music_dir()
        # Newest first, so a song just composed is at the top (by name, a new
        # song landed wherever its title fell, mid-list once the prune ran).
        found = [f for f in self.music_dir.rglob("*") if f.suffix.lower() in EXTENSIONS and f.is_file()]
        found.sort(key=lambda f: (-f.stat().st_mtime, str(f)))
        files = [str(f) for f in found]
        self.playlist = files
        self._rebuild_shuffle()
        # The playing song's mark stays on its file, or on none where the file is not listed any more (deleted, its
        # folder gone): kept as a number, it fell on whichever song now stood at that place in the list.
        if self.module is not None:
            self.current_index = files.index(self.module.filepath) if self.module.filepath in files else -1
        elif self.current_index >= len(files):
            self.current_index = -1
        self._prune_autogen()
        self._measure_ahead()
        self._changed()

    def set_music_dir(self, path: Path) -> None:
        self.stop()
        self._halt_measuring()
        with self._lock:
            if self.module:
                self.module.destroy()
                self.module = None
        self.current_index = -1
        self.music_dir = self.chosen_dir = Path(path)
        self.persist()
        self.scan()

    def _rebuild_shuffle(self) -> None:
        self.shuffle_order = list(range(len(self.playlist)))
        random.shuffle(self.shuffle_order)

    def _step_index(self, direction: int) -> int:
        n = len(self.playlist)
        if n == 0:
            return -1
        if not self.shuffle:
            return (self.current_index + direction) % n
        if len(self.shuffle_order) != n:
            self._rebuild_shuffle()
        try:
            pos = self.shuffle_order.index(self.current_index)
        except ValueError:
            pos = -1 if direction > 0 else 0
        return self.shuffle_order[(pos + direction) % n]

    def track_title(self, path: str) -> str:
        try:
            mtime = os.stat(path).st_mtime
        except OSError:
            return Path(path).stem
        hit = self._title_cache.get(path)
        if hit and hit[0] == mtime:
            return hit[1]
        try:
            mod = Module(path)
            title = mod.title
            mod.destroy()
        except (RuntimeError, LibraryMissing, OSError):      # OSError: the file went between the stat and the read
            title = Path(path).stem
        self._title_cache[path] = (mtime, title)
        return title

    def is_autogen(self, path: str) -> bool:
        stem = Path(path).stem
        return (stem.startswith(AUTOGEN_PREFIX) or stem.endswith(AUTOGEN_LEGACY_SUFFIX)
                or stem.startswith(AUTOGEN_LEGACY_PREFIX))

    def keep_track(self, index: int) -> str:
        if not (0 <= index < len(self.playlist)):
            return ""
        path = self.playlist[index]
        if not self.is_autogen(path):
            return os.path.basename(path)
        stem, ext = os.path.splitext(os.path.basename(path))
        if stem.startswith(AUTOGEN_PREFIX):
            stem = stem[len(AUTOGEN_PREFIX):]
        elif stem.endswith(AUTOGEN_LEGACY_SUFFIX):
            stem = stem[:-len(AUTOGEN_LEGACY_SUFFIX)]
        elif stem.startswith(AUTOGEN_LEGACY_PREFIX):
            stem = "bitcomposer_" + stem[len(AUTOGEN_LEGACY_PREFIX):]
        new_path = os.path.join(os.path.dirname(path), stem + ext)
        n = 2
        while os.path.exists(new_path):
            new_path = os.path.join(os.path.dirname(path), f"{stem} {n}{ext}")
            n += 1
        try:
            os.rename(path, new_path)
        except OSError as e:
            # Said in words, and kept as the last error for the window: it went on to say "nothing to keep" over it.
            # The song can be gone from the folder and still playing (the module is in memory).
            why = "it is not in the folder any more" if isinstance(e, FileNotFoundError) else e.strerror or str(e)
            self.last_error = f"cannot keep {os.path.basename(path)}: {why}"
            self.on_log(f"[KEEP] {self.last_error}")
            return ""
        self.playlist[index] = new_path
        if path in self._title_cache:
            self._title_cache[new_path] = self._title_cache.pop(path)
        with self._levels_lock:
            self._levels.moved(path, new_path)
        with self._lock:
            if self.module and self.module.filepath == path:
                self.module.filepath = new_path
        self._changed()
        return os.path.basename(new_path)

    def _prune_autogen(self) -> None:
        files = sorted((f for f in self.music_dir.rglob("*") if f.is_file() and f.suffix.lower() in EXTENSIONS
                        and self.is_autogen(str(f))), key=lambda f: f.stat().st_mtime)
        playing = self.module.filepath if self.module else None
        removed = False
        while len(files) > AUTOGEN_MAX:
            oldest = files.pop(0)
            if str(oldest) == playing:
                continue
            try:
                oldest.unlink()
                removed = True
                self.on_log(f"[AUTOGEN] pruned {oldest.name}")
            except OSError as e:
                self.on_log(f"[AUTOGEN] prune error: {e}")
        if removed:
            self.playlist = [f for f in self.playlist if Path(f).exists()]
            self._rebuild_shuffle()
            if self.module is not None and self.module.filepath in self.playlist:
                self.current_index = self.playlist.index(self.module.filepath)

    # ── transport ──
    def _load(self, index: int) -> bool:
        if not (0 <= index < len(self.playlist)):
            return False
        path = self.playlist[index]
        try:
            new = Module(path)
        except (RuntimeError, LibraryMissing, OSError) as e:
            self.last_error = said(e)
            self.on_log(f"[ERROR] {e}")
            return False
        new.set_stereo_separation(round(self.width * 100))   # the width the user set, on every module loaded
        level = self.level_of(path) if self.level_on else None
        with self._lock:
            if self.module:
                self.module.destroy()
            self.module = new
            self.current_index = index
            self._live_mix = {}
            self._muted, self._soloed, self._silent, self._echo_off = set(), set(), set(), False   # a new module: every channel heard
            self._master = False
            self._level_db = level
            self._level_gain = leveling.gain_for(level) if self.level_on else 1.0
        self._changed()
        return True

    def _load_on(self, index: int, direction: int = 1) -> bool:
        """_load, stepping over songs whose file has gone since the folder was read (deleted or renamed outside the
        player, its drive unplugged), each with a message, so playback goes on. Module() raised FileNotFoundError and
        nothing caught it: playback stopped without a word, and a song ending before a gone one ended the playing."""
        start = self.current_index
        for _ in range(len(self.playlist)):
            if not (0 <= index < len(self.playlist)) or os.path.isfile(self.playlist[index]):
                return self._load(index)
            self.on_log(f"[PLAYLIST] {os.path.basename(self.playlist[index])} is not in the folder any more: skipped")
            self.current_index = index                 # the next step is taken from the song skipped
            index = self._step_index(direction)
        self.current_index = start
        return False

    def _start_decoder(self) -> None:
        """Start the decode thread, which opens the output and then plays. The open is the thread's, not the caller's:
        on Windows waveOutOpen blocks for as long as the audio engine is stalled, and PLAY pressed then hung the window
        until it came back (8.95 s measured, the whole of the stall). The status is "Playing" at once, the player having
        been told to play, and the sound follows when the output opens; an open that fails is said and stops it
        (_open_failed), as it was said before."""
        try:
            out = make_output(SAMPLE_RATE, self.output_kind)
        except OutputUnavailable as e:
            self._refused(str(e))
            return
        # The thread is given its output and a stop of its own, and reads neither from self: one that outlives
        # _halt_decoder's joins (its output stuck), or is still opening when it is halted, never writes to a later
        # output, and never sees a later stop cleared.
        self._stop_event = stop = threading.Event()
        self.status = "Playing"
        self.opening = True
        self._pacer = Pacer(SAMPLE_RATE, getattr(out, "latency", 0.0))
        self._heard.clear()
        self._decode_thread = threading.Thread(target=self._decode_loop, args=(out, stop, self._pacer), daemon=True)
        self._decode_thread.start()
        self._changed()

    def _refused(self, why: str) -> None:
        """The output could not be made or opened: said, and the player stopped, the song left where it was."""
        self.last_error = why
        self.on_log(f"[AUDIO] {why}")
        self.status = "Stopped"
        self._open_over()
        self._changed()

    def _opened(self, stop: threading.Event) -> None:
        if stop.is_set():                    # halted since, which ended the open's wait
            return
        self._open_over()
        self._changed()                      # the output works: the window clears an audio error it showed

    def _open_failed(self, stop: threading.Event, why: str) -> None:
        if stop.is_set():                    # stopped, or another song started, while it opened: theirs to say
            return
        self._decode_thread = None           # it has ended
        self._refused(why)

    def _open_over(self) -> None:
        """The playing decoder's open is over: opened, refused, or halted before it was. What waited for it runs now."""
        self.opening = False
        waiting, self._when_open = self._when_open, []
        for fn in waiting:
            fn()

    def _after_open(self, fn) -> None:
        """Run fn once the playing decoder's output has opened or could not, or the decoder was halted first; at once
        when no open is under way. GENERATE says what became of the song it wrote by it: "composed" had been said over
        a sound device that refused it, once the open was no longer the caller's to wait for."""
        if self.opening:
            self._when_open.append(fn)
        else:
            fn()

    def _halt_decoder(self) -> None:
        """Stop the decode thread, then close its output. The other way round, the output was closed under the running
        thread: on Linux its next write met None (an AttributeError in the thread), and waveOut's close could free
        buffers the driver still held while a write went in between its reset and its close. The thread looks at its
        stop between buffers, and a write returns once the output takes the buffer, about a buffer's time (43 ms) while
        it plays, so the first join is short. A write still blocked after it is one the output is not taking (paplay
        stalled, a device that stopped): closing the output is what ends it (paplay killed breaks the pipe), and the
        thread is joined once more. Nothing here can hang: no lock is held across a join, both joins have a timeout,
        and the thread waits on nothing of the face's (schedule only posts).

        A thread still opening its output is not waited for at all: it has written nothing, and it closes the output
        itself when the open returns (_decode_loop), so STOP or another PLAY while Windows' open is held by a stalled
        audio engine answers at once. What waited for that open (_after_open) runs here, before the caller changes the
        status. And where the output stopped taking audio (a buffer rendered that it has not taken: the write gave up,
        or is still blocked after the first join), the output is asked what it played before it is closed, and the
        place heard is that (audio.Pacer.stalled)."""
        self._stop_event.set()
        thread, self._decode_thread = self._decode_thread, None
        if self.opening:
            self._open_over()
        with self._lock:                     # the thread hands its output over under the lock, if no stop came first
            out, self._out = self._out, None
        if out is None:                      # never started, refused, or still opening
            return
        if thread:
            thread.join(timeout=DECODE_JOIN)
        pacer = self._pacer
        if pacer is not None and pacer.untaken and hasattr(out, "unplayed"):
            pacer.stalled(out.unplayed())
        out.close()
        if thread and thread.is_alive():
            thread.join(timeout=DECODE_JOIN)

    def _decode_loop(self, out, stop: threading.Event, pacer: Pacer) -> None:
        """Open the output, then render and write, held to real time by the pacer (audio.Pacer): a buffer is rendered
        when it is nearly due, so the position, the meters and a change to the mix are a quarter second from the sound
        and not the half second and more the output would take ahead."""
        try:
            out.open()
        except Exception as e:                               # said, never a thread ended with "Playing" left on
            why = str(e) if isinstance(e, OutputUnavailable) else said(e)
            self.schedule(lambda: self._open_failed(stop, why))
            return
        with self._lock:
            kept = not stop.is_set()
            if kept:
                self._out = out                              # the engine's to close from here on
        if not kept:                                         # halted while it opened: no one else has it
            out.close()
            return
        self.schedule(lambda: self._opened(stop))
        reapply_left = 3
        while pacer.wait(stop):
            with self._lock:
                if self.module is None:
                    break
                frames = self.module.read_stereo(FRAMES_PER_BUFFER, self._buf)
                if reapply_left:
                    self._reapply_mix()
                    reapply_left -= 1
            if frames == 0:
                if pacer.drain(stop):                        # the song's last notes sound before the next song closes the output
                    self.schedule(lambda: self._on_track_ended(stop))
                break
            raw = bytes(self._buf)[:frames * CHANNELS * 2]
            gain = self.volume * self._level_gain            # the user's GAIN over the song's trim to the common level
            if gain != 1.0:
                raw = _apply_gain(raw, frames * CHANNELS, gain)
            pacer.rendered(frames)
            if not out.write(raw):
                if not stop.is_set():
                    name = getattr(out, "command", "")
                    self.schedule(lambda: self._on_output_failed(stop, name))
                break
            pacer.wrote(frames)

    def _on_track_ended(self, stop: threading.Event) -> None:
        if stop.is_set():                    # stopped, paused, sought or another song started since: theirs to say
            return
        if self.auto_generate and not self._generating:
            self._auto_generate_next()
        else:
            self.next()

    def _on_output_failed(self, stop: threading.Event, name: str) -> None:
        """The output stopped taking audio (no sound server, the server restarted, the device unplugged): playback
        stops and the window says so. It was taken for the song's end, and the player stepped on through the songs,
        opening an output for each, hundreds a second (AUTO composing a song each time), without a word."""
        if stop.is_set():
            return
        self.last_error = f"the sound output stopped working{f' ({name})' if name else ''}; playback stopped"
        self.on_log(f"[AUDIO] {self.last_error}")
        self.stop()

    def play(self, index: int | None = None) -> None:
        self.stop()
        if index is not None:
            if not self._load_on(index):
                return
        elif self.module is None:
            if not self._load_on(0):
                return
        self._start_decoder()

    def _lag(self) -> float:
        """Seconds the playing module's position is ahead of the sound (the decoder's pacer says); 0 when not playing."""
        pacer = self._pacer
        return pacer.lag() if pacer is not None and self.status == "Playing" else 0.0

    def pause(self) -> None:
        if self.status == "Playing":
            with self._lock:                                 # where the sound is, not where the decoder got to: what it
                self._pause_position = max(0.0, self.module.position - self._lag()) if self.module else 0.0   # wrote ahead is dropped with the output
            self._halt_decoder()
            self.status = "Paused"
            self._changed()
        elif self.status == "Paused" and self.module:
            with self._lock:
                self.module.seek(self._pause_position)
                self._reapply_mix()
            self._start_decoder()

    def play_pause(self) -> None:
        if self.status == "Playing":
            self.pause()
        elif self.status == "Paused":
            self.pause()
        else:
            self.play()

    def stop(self) -> None:
        self._halt_decoder()
        if self.status != "Stopped":
            # The song stays loaded and PLAY goes on from where the sound stopped, as after a pause: the module is put
            # back to the place heard. Left where the decoder had got to, a quarter second ahead (audio.LAG), STOP then
            # PLAY skipped that much of the song, and a stop after a pause skipped what the pause had taken off. Read
            # once the decoder has stopped, with the status not yet changed: where the output was closed.
            heard = self.position()
            with self._lock:
                if self.module:
                    self.module.seek(heard)
                    self._reapply_mix()
            self.status = "Stopped"
            self._changed()

    def next(self) -> None:
        if not self.playlist:
            return
        idx = self._step_index(+1)
        was_playing = self.status == "Playing"
        self.stop()
        if self._load_on(idx, +1) and was_playing:
            self.play()

    def previous(self) -> None:
        if not self.playlist:
            return
        if self.module and self.module.position > 3.0:
            self.seek(0)
            return
        idx = self._step_index(-1)
        was_playing = self.status == "Playing"
        self.stop()
        if self._load_on(idx, -1) and was_playing:
            self.play()

    def seek(self, seconds: float) -> None:
        was_playing = self.status == "Playing"
        if was_playing:
            self._halt_decoder()
        with self._lock:
            if self.module:
                self.module.seek(max(0.0, seconds))
                self._reapply_mix()
        if was_playing:
            self._start_decoder()
        elif self.status == "Paused":
            self._pause_position = max(0.0, seconds)

    def set_shuffle(self, enabled: bool) -> None:
        self.shuffle = bool(enabled)
        if enabled:
            self._rebuild_shuffle()
        self.persist()

    def set_width(self, width: float) -> None:
        """The stereo width heard at playback, 0 (mono) to 1 (each voice where the song puts it): libopenmpt's stereo
        separation on the playing module and on every module loaded after, saved with the settings. A written song's
        voices sit where its token's game song put them (round 84), by amplitude alone as the SNES pans, which was made
        for a television's speakers; on headphones a lead at 0.25 held all song sits far to one side. The vocabulary keeps
        saying where the game put each voice; this is how the player presents it (HEADPHONES: 0.6)."""
        self.width = max(0.0, min(1.0, float(width)))
        with self._lock:
            if self.module:
                self.module.set_stereo_separation(round(self.width * 100))
        self._changed()

    def set_volume(self, vol: float) -> None:
        self.volume = max(0.0, min(VOLUME_MAX, float(vol)))
        self.persist()

    # ── the common level ──
    def level_of(self, path: str) -> float | None:
        """The song's level in dBFS (level.measure), measured once a file and kept. The measuring is done outside the
        lock, so the song playing, a song just composed and the folder's other songs can be measured side by side."""
        with self._levels_lock:
            known, level = self._levels.cached(path)
        if known:
            return level
        level = leveling.measure(path)
        with self._levels_lock:
            self._levels.put(path, level)
        return level

    def set_level(self, on: bool) -> None:
        """LEVEL: every song played at one common level, or each as it was written. The trim is a gain at playback
        beside the volume, on the playing song at once and on every song loaded after; no file is changed."""
        self.level_on = bool(on)
        path = self.module.filepath if self.module else None
        level = self.level_of(path) if self.level_on and path else None
        with self._lock:
            self._level_db = level
            self._level_gain = leveling.gain_for(level) if self.level_on else 1.0
        self.persist()
        if self.level_on:
            self._measure_ahead()
        self._changed()

    def level_trim(self) -> float | None:
        """The loaded song's trim in dB (under zero: turned down), or None where the level is off or it has none."""
        if not self.level_on or self._level_db is None or self.module is None:
            return None
        return 20.0 * math.log10(self._level_gain)

    def _measure_ahead(self) -> None:
        """The folder's songs not measured yet, measured in the background so that the first play of each does not
        wait for it. One pass at a time; a song it has not reached is measured when it loads."""
        if not self.level_on or (self._measure_thread and self._measure_thread.is_alive()):
            return
        with self._levels_lock:
            todo = [f for f in self.playlist if not self._levels.cached(f)[0]]
        if not todo:
            return
        self._measure_stop.clear()
        self._measure_thread = threading.Thread(target=self._measure_folder, args=(todo, self._measure_stop), daemon=True)
        self._measure_thread.start()

    def _measure_folder(self, paths: list[str], stop: threading.Event) -> None:
        for path in paths:
            if stop.is_set():
                return                         # stopped: whoever stopped it saves
            self.level_of(path)
        if not stop.is_set():
            self.schedule(self._save_levels)   # the face's thread writes the file, never this one: a pass that ends as its
                                               # player's settings folder goes (a second player in one process) writes nothing

    def _save_levels(self) -> None:
        if self._closed:
            return
        with self._levels_lock:
            self._levels.save()

    def _halt_measuring(self) -> None:
        self._measure_stop.set()
        if self._measure_thread:
            self._measure_thread.join(timeout=MEASURE_JOIN)   # a measure still running is left to end; it saves nothing
            self._measure_thread = None
        with self._levels_lock:
            self._levels.save()

    # ── mixer ──
    def _reapply_mix(self) -> None:
        if self.module:
            for ch, vol in self._live_mix.items():
                self.module.set_channel_volume(ch, vol)

    def set_channel_volume(self, ch: int, vol: int) -> bool:
        with self._lock:
            if not self.module:
                return False
            ok = self.module.set_channel_volume(ch, vol)
            if ok:
                self._live_mix[ch] = vol
            return ok

    def channel_volumes(self) -> list[int]:
        with self._lock:
            if not self.module:
                return []
            return [self.module.channel_volume(ch) for ch in range(self.module.num_channels)]

    def levels(self) -> list[float]:
        """Each channel's level in the audio just rendered (about 0 to 1), for
        the window's meters; empty when nothing is playing."""
        with self._lock:
            if not self.module or self.status != "Playing":
                return []
            now = [self.module.channel_vu(ch) for ch in range(self.module.num_channels)]
        return _heard_now(self._heard, time.monotonic(), self._lag(), now)

    def set_band(self, muted, soloed) -> None:
        """THE BAND's M and S: the named channels muted and the ones soloed (`silenced` says what that silences). For
        the loaded song only, and never written into the file."""
        with self._lock:
            if not self.module:
                return
            layout, echo_of, master, converted = self._channels()
            if self._master is False:
                # A converted or written module from before the master channel line: the master's is its last channel
                # where it holds no note (one with no volume move to play is not in the module at all).
                last = self.module.num_channels - 1
                self._master = master if master is not None or not converted or self.module.channel_has_notes(last) else last
            n = self.module.num_channels
            parts = set(band_parts(layout, n, echo_of, self._master))       # an echo's own row, or the master's, takes neither
            self._muted, self._soloed = set(muted) & parts, set(soloed) & parts
            silent, self._echo_off = silenced(layout, n, self._muted, self._soloed, echo_of, self._master)
            for ch in silent ^ self._silent:
                self.module.set_channel_muted(ch, ch in silent)
            self._silent = silent
        self._changed()

    def band(self) -> dict:
        """What THE BAND's M and S are set to: {"muted", "soloed", "echoOff" (an echo no voice is named for is
        silenced with them)}."""
        with self._lock:
            if not self.module:
                return {"muted": [], "soloed": [], "echoOff": False}
            return {"muted": sorted(self._muted), "soloed": sorted(self._soloed), "echoOff": self._echo_off}

    def apply_mix_to_file(self) -> bool:
        """Write the live mix into the loaded file's header so it survives a reload."""
        with self._lock:
            if not self.module:
                return False
            vols = [self.module.channel_volume(ch) for ch in range(self.module.num_channels)]
            path = self.module.filepath
        try:
            write_channel_volumes(path, vols)
            with self._levels_lock:
                self._levels.forget(path)      # the file keeps its time and its size: a new mix is a new level
            return True
        except (OSError, ValueError) as e:
            self.on_log(f"[MIX] {e}")
            return False

    # ── what is loaded ──
    def _channels(self, info: dict | None = None) -> tuple[list[str], dict[int, int], int | None, bool]:
        """The loaded module's channels, under the lock: (the layout, each echo repeat channel's voice, the master
        channel where the message names it, whether the module is the SPC converter's: a converted or a written song)."""
        msg = self.module.message
        info = info or parse_message(msg)
        n = self.module.num_channels
        layout = info["layout"]
        if layout is None:
            layout = LEGACY_LAYOUT[:n] if n == 14 and "bitcomposer" in msg.lower() else [f"ch{i + 1}" for i in range(n)]
        converted = bool(info["lines"]) and info["lines"][-1].startswith("rows ")      # the converter's own last line
        return layout, info["echo_of"], info["master"], converted

    def metadata(self) -> dict:
        with self._lock:
            if not self.module:
                return {}
            info = parse_message(self.module.message)
            n = self.module.num_channels
            layout = self._channels(info)[0]
            facts, details = song_card(info["lines"], self.module.title, info["drew"])
            return {"facts": facts, "details": details,
                    "title": self.module.title, "artist": self.module.artist, "type": self.module.type_name,
                    "duration": self.module.duration, "position": max(0.0, self.module.position - self._lag()),
                    "channels": n, "patterns": self.module.num_patterns,
                    "file": os.path.basename(self.module.filepath), "layout": layout,
                    "voices": info["voices"], "drew": info["drew"], "echo": info["echo"],
                    "blurb": "  /  ".join(info["lines"][1:]), "autogen": self.is_autogen(self.module.filepath)}

    def position(self) -> float:
        with self._lock:
            if not self.module:
                return 0.0
            return self._pause_position if self.status == "Paused" else max(0.0, self.module.position - self._lag())

    # ── generation ──
    def generate(self, flags: str = "", play: bool = True, on_done=None) -> None:
        """Compose one song into the music dir (in a thread) and play it."""
        if self._generating:
            return
        self._generating = True
        self.last_error = ""                 # what on_done reads is this song's own error, from writing it or playing it
        threading.Thread(target=self._do_generate, args=(flags, play, on_done), daemon=True).start()

    def _auto_generate_next(self) -> None:
        self.generate(self.auto_generate_settings, play=True)

    def _do_generate(self, flags: str, play: bool, on_done) -> None:
        from ..cli import build_parser, compose_from_args   # the CLI's option parsing, in-process
        try:
            args = build_parser().parse_args(shlex.split(flags) + ["-d", str(self.music_dir), "--prefix", AUTOGEN_PREFIX])
            path, _info = compose_from_args(args)
        except SystemExit:
            path = None
            self.last_error = f"bad settings: {flags!r}"
        except Exception as e:                      # keep the player alive on any failure
            path = None
            self.last_error = f"generation failed: {e}"
        if path is None:
            self.on_log(f"[AUTOGEN] {self.last_error}")
        elif self.level_on:
            self.level_of(str(path))           # measured here, in the composing thread, so the song plays without a wait
        self.schedule(lambda: self._generated(path, play, on_done))

    def _generated(self, path, play: bool, on_done) -> None:
        self._generating = False
        if path:
            self.on_log(f"[AUTOGEN] {os.path.basename(path)}")
        self.scan()
        started = False
        if path and play and (self.auto_generate or on_done is not None):
            for i, f in enumerate(self.playlist):
                if f == str(path):
                    self.stop()
                    if self._load(i):
                        self.play()
                        started = True
                    break
        if on_done:
            if started:
                self._after_open(lambda: on_done(path))      # what it says of the song waits for its output
            else:
                on_done(path)
        self._changed()

    def preview(self, path: str) -> None:
        """Play a short module (a pack voice's phrase: packs.library.preview)
        on an output of its own. A song playing pauses for it and goes on
        after; a new preview cuts the one before."""
        self._preview_stop.set()
        resume = self.status == "Playing" or self._preview_resume
        if self.status == "Playing":
            self.pause()
        self._preview_resume = resume
        stop = self._preview_stop = threading.Event()
        threading.Thread(target=self._play_preview, args=(path, stop), daemon=True).start()

    def _play_preview(self, path: str, stop: threading.Event) -> None:
        try:
            module = Module(path)
            module.set_stereo_separation(round(self.width * 100))
        except Exception as e:                      # a preview never takes the player down
            self.on_log(f"[PACKS] cannot play the preview: {e}")
            return
        out = None
        try:
            out = make_output(SAMPLE_RATE, self.output_kind)
            out.open()
            buf = (ctypes.c_int16 * (FRAMES_PER_BUFFER * CHANNELS))()
            pacer = Pacer(SAMPLE_RATE, getattr(out, "latency", 0.0))
            while pacer.wait(stop):
                frames = module.read_stereo(FRAMES_PER_BUFFER, buf)
                if not frames:
                    pacer.drain(stop)                       # the voice's tail sounds before the output is closed
                    break
                raw = bytes(buf)[:frames * CHANNELS * 2]
                if self.volume != 1.0:
                    raw = _apply_gain(raw, frames * CHANNELS, self.volume)
                if not out.write(raw):
                    break
                pacer.wrote(frames)
        except OutputUnavailable as e:
            self.on_log(f"[AUDIO] {e}")
        finally:
            if out:
                out.close()
            module.destroy()
        if not stop.is_set() and self._preview_resume:
            self._preview_resume = False
            self.schedule(lambda: self.status == "Paused" and self.pause())   # pause() on a paused song plays it

    def set_auto_generate(self, enabled: bool, flags: str | None = None) -> None:
        self.auto_generate = bool(enabled)
        if flags is not None:
            self.auto_generate_settings = flags
        self.persist()

    def shutdown(self) -> None:
        self.stop()
        self._halt_measuring()
        self._closed = True
        with self._lock:
            if self.module:
                self.module.destroy()
                self.module = None
