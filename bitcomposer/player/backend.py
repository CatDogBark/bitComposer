"""The QObject the player window binds to: engine.Player's state as Qt
properties, its actions as slots. app.py owns the window, tray and dialogs;
this owns nothing visual.
"""
import json
import os
import shlex
import shutil
import sqlite3
import sys
import tempfile
import threading
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Qt, Signal, Slot

from .. import __version__
from ..packs import library
from ..packs.packfile import PackError
from .engine import Player, VOLUME_MAX, AUTOGEN_MAX, state_file
from . import autostart as startup   # the module; `autostart` below is the Qt property
from . import update as upd
from . import said


class _Dispatcher(QObject):
    """Runs callables on the thread it lives on (the main one): the engine's
    `schedule`, safe to call from the decode and generation threads."""
    call = Signal(object)

    def __init__(self):
        super().__init__()
        self.call.connect(self._run, Qt.QueuedConnection)

    @Slot(object)
    def _run(self, fn):
        fn()


def _short(path: Path) -> str:
    home = str(Path.home())
    s = str(path)
    return "~" + s[len(home):] if s.startswith(home) else s


class Backend(QObject):
    stateChanged = Signal()
    positionChanged = Signal()
    levelsChanged = Signal()
    playlistChanged = Signal()
    channelVolumesChanged = Signal()
    bandChanged = Signal()
    screenChanged = Signal()
    noticeChanged = Signal()
    updateChanged = Signal()
    trayChanged = Signal()
    titleChanged = Signal(str)
    # Asks for app.py: dialogs and quitting live there.
    folderRequested = Signal()
    openFolderRequested = Signal(str)
    openUrlRequested = Signal(str)
    quitRequested = Signal()
    raiseRequested = Signal()
    autostartChanged = Signal()
    mediaKeysChanged = Signal()
    packsChanged = Signal()
    importChanged = Signal()          # an import's progress, and ADD's "replace?": the packs themselves are unchanged
    packImportRequested = Signal()
    packAddRequested = Signal()
    packExportRequested = Signal(str)
    countingChanged = Signal()        # "your library" being counted again after songs were forgotten, or done

    def __init__(self, music_dir=None, quiet=False, output_kind=None):
        super().__init__()
        self._dispatch = _Dispatcher()
        self.quiet = quiet
        # Footer lines that a later action makes untrue, kept so that action can clear them (_clear_notice): they had
        # stayed on screen after it. An audio error, untrue once a song plays; the music folder's "cannot reach", once
        # the folder in use is the one chosen; an ADD's error, once the next ADD begins.
        self._said_audio = self._said_folder = self._said_add = ""
        self.player = Player(music_dir=music_dir, schedule=self._dispatch.call.emit, output_kind=output_kind)
        self.player.on_change = self._changed
        self.player.on_log = self._log
        self._state = {}
        self._position = 0.0
        self._playlist = []
        self._playlist_sig = None
        self._channel_volumes = []
        self._band = {"muted": [], "soloed": [], "echoOff": False}
        self._file = None
        self._screen = [0, 0]
        self._notice = ""
        self._release = None
        self._upd_error = ""                # why the last check could not say (SET > UPDATES), or ""
        self._updating = False
        # The update screen: "" (closed), "confirm", "running", "failed", "done".
        self._upd_state = ""
        self._upd_log = []
        self._upd_progress = -1.0           # 0..1, or -1 while it cannot be known
        self._upd_stop = None               # set by STOP: the Windows build's download ends at its next block
        # What the update screen is doing: "" (an update to a newer release)
        # or "emulator" (LIBRARY's GET THE EMULATOR: this version again, with
        # the import extra), and the release-like record it runs.
        self._purpose = ""
        self._emu_release = None
        self._tray = False
        self._tray_icon = None            # app.py's tray icon (QSystemTrayIcon), for the note at a close to the tray
        self._dirty = False
        self.restart_after_quit = False
        self.mpris = None                 # app.py starts one on Linux
        self.media_keys = None            # and gives one on Windows (mediakeys_win.MediaKeys)
        self._media_keys = ""
        self._tick = QTimer(self)
        self._tick.setInterval(100)             # the position, and the meters' levels
        self._tick.timeout.connect(self._update_position)
        # LIBRARY: the packs on this machine, an import while one runs, an ADD
        # waiting for "replace?", and where voice previews are written.
        self._packs = []
        self._import = None
        # "bar": how far the import's stage is through its songs, 0..1, or -1 while it has nothing to count
        self._import_state = {"busy": False, "done": 0, "total": 0, "name": "", "error": "", "stage": "", "step": 0, "steps": 0, "bar": -1.0}
        self._levels = []
        self._pending_add = ""
        self._pending_name = ""
        # The songs kept from games no pack has any more (library.kept), and "your library" counted again in the
        # worker after songs are forgotten: one count at a time, another after it where songs went meanwhile.
        self._kept = []
        self._outdated = []                                 # the songs an older version read, by game (library.outdated): not counted
        self._counting = self._count_again = False
        self._previews = None
        self._can_import = None
        # What an import stopped by a quit or a crash left beside the packs. Only the player itself (app.py hands a
        # second start to it, so no import runs yet): a screenshot run or a test (quiet) may share the folder with one.
        if not quiet:
            library.clear_leftovers()
        self._load_packs()
        self.player.scan()
        self._refresh()

    # ── engine → window ──
    def _changed(self):
        # The engine reports every step of an action (stop, load, start);
        # one refresh per turn of the event loop is plenty.
        if not self._dirty:
            self._dirty = True
            QTimer.singleShot(0, self._refresh)

    def _log(self, msg: str):
        if not self.quiet:
            print(msg, file=sys.stderr)
        text = msg.split("] ", 1)[1] if msg.startswith("[") and "] " in msg else msg
        if threading.current_thread() is threading.main_thread():
            self._say(msg, text)          # in order with what the caller says next
        else:
            self._dispatch.call.emit(lambda: self._say(msg, text))

    def _say(self, msg: str, text: str):
        if msg.startswith("[AUDIO] "):
            self._said_audio = text
        elif msg.startswith("[FOLDER] cannot reach "):
            self._said_folder = text
        self._set_notice(text)

    def _set_notice(self, text: str):
        self._notice = text
        self.noticeChanged.emit()

    def _clear_notice(self, text: str):
        """Clear the footer's line if it still says `text`, a line the action just taken has made untrue. Anything
        said since is left as it is."""
        if text and self._notice == text:
            self._set_notice("")

    def _refresh(self):
        self._dirty = False
        p = self.player
        m = p.metadata()
        st = {
            "status": p.status, "shuffle": p.shuffle, "autoGenerate": p.auto_generate,
            "volume": p.volume, "width": p.width, "level": p.level_on, "levelTrim": p.level_trim(),
            "currentIndex": p.current_index, "generating": p._generating,
            "musicDir": str(p.music_dir), "shortDir": _short(p.music_dir),
            # the folder chosen, where another stands in for it because it cannot be reached; else ""
            "unreachableDir": _short(p.chosen_dir) if p.chosen_dir != p.music_dir else "",
        }
        if m:
            st.update({
                "title": m["title"], "artist": m["artist"], "format": m["type"], "file": m["file"],
                "channels": m["channels"], "patterns": m["patterns"], "duration": m["duration"],
                # The widget's line: key and tempo, sound and form, the voices.
                "message": "  /  ".join(m["blurb"].split("  /  ")[:3]) if m["blurb"] else "",
                "voices": m["voices"], "drew": m["drew"], "layout": m["layout"], "autogen": m["autogen"],
                # The deck's line beside the title (key, tempo, form) and what MORE opens.
                "facts": m["facts"], "details": m["details"],
            })
        if p.status == "Playing" and not p.opening:
            self._clear_notice(self._said_audio)        # the output works again (opened: playing while it opens, it may not)
        if not st["unreachableDir"]:
            self._clear_notice(self._said_folder)       # FOLDER chose another folder ("is back" says itself)
        old_title = self._state.get("title", "")
        self._state = st
        self.stateChanged.emit()
        if st.get("title", "") != old_title:
            self.titleChanged.emit(st.get("title", ""))

        sig = tuple(p.playlist)
        if sig != self._playlist_sig:
            self._playlist_sig = sig
            self._playlist = [{"file": f, "title": p.track_title(f), "auto": p.is_autogen(f)} for f in p.playlist]
            self.playlistChanged.emit()

        f = m.get("file") if m else None
        if f != self._file:
            self._file = f
            self._channel_volumes = p.channel_volumes()
            self.channelVolumesChanged.emit()
        band = p.band()
        if band != self._band:
            self._band = band
            self.bandChanged.emit()
        self._update_position()
        if p.status == "Playing":
            self._tick.start()
        else:
            self._tick.stop()
        if self.mpris:
            self.mpris.update()
        if self.media_keys:
            # Held while a song is playing or paused and given back otherwise. A next song stops the player and starts
            # it again in one turn of the event loop, and this runs once after it: the keys are not let go between.
            self.media_keys.follow(p.status)
            self.set_media_keys(self.media_keys.describe())

    def _update_position(self):
        pos = self.player.position()
        if abs(pos - self._position) > 0.01:
            self._position = pos
            self.positionChanged.emit()
        levels = [round(min(2.0, v), 3) for v in self.player.levels()]
        if levels != self._levels:
            self._levels = levels
            self.levelsChanged.emit()

    # ── properties ──
    def _get_state(self): return self._state
    state = Property("QVariantMap", _get_state, notify=stateChanged)

    def _get_position(self): return self._position
    position = Property(float, _get_position, notify=positionChanged)

    def _get_levels(self): return self._levels
    levels = Property("QVariantList", _get_levels, notify=levelsChanged)    # each channel's level while playing, else []

    def _get_playlist(self): return self._playlist
    playlist = Property("QVariantList", _get_playlist, notify=playlistChanged)

    def _get_channel_volumes(self): return self._channel_volumes
    channelVolumes = Property("QVariantList", _get_channel_volumes, notify=channelVolumesChanged)

    # THE BAND's M and S: the channels muted, the channels soloed, and whether an echo the file names no voice for is
    # silenced with them. The engine keeps them, for the loaded song only.
    def _get_muted(self): return self._band["muted"]
    mutedChannels = Property("QVariantList", _get_muted, notify=bandChanged)

    def _get_soloed(self): return self._band["soloed"]
    soloChannels = Property("QVariantList", _get_soloed, notify=bandChanged)

    def _get_band_echo_off(self): return self._band["echoOff"]
    bandEchoOff = Property(bool, _get_band_echo_off, notify=bandChanged)

    def _get_screen(self): return self._screen
    screenAvail = Property("QVariantList", _get_screen, notify=screenChanged)

    def _get_notice(self): return self._notice
    notice = Property(str, _get_notice, notify=noticeChanged)

    def _get_update_version(self): return self._release["version"] if self._release else ""
    updateVersion = Property(str, _get_update_version, notify=updateChanged)

    def _get_updating(self): return self._updating
    updating = Property(bool, _get_updating, notify=updateChanged)

    def _get_upd_state(self): return self._upd_state
    updateState = Property(str, _get_upd_state, notify=updateChanged)

    def _get_upd_log(self): return self._upd_log
    updateLog = Property("QVariantList", _get_upd_log, notify=updateChanged)

    def _get_upd_progress(self): return self._upd_progress
    updateProgress = Property(float, _get_upd_progress, notify=updateChanged)

    def _get_upd_error(self): return self._upd_error
    updateError = Property(str, _get_upd_error, notify=updateChanged)

    def _get_upd_kind(self): return upd.install_kind()
    updateKind = Property(str, _get_upd_kind, constant=True)

    def _get_purpose(self): return self._purpose
    updatePurpose = Property(str, _get_purpose, notify=updateChanged)

    def _get_tray(self): return self._tray
    trayAvailable = Property(bool, _get_tray, notify=trayChanged)

    def _get_autostart(self): return startup.is_enabled()
    autostart = Property(bool, _get_autostart, notify=autostartChanged)

    def _get_autostart_supported(self): return startup.supported()
    autostartSupported = Property(bool, _get_autostart_supported, constant=True)

    def _get_check_updates(self): return self.player.check_updates
    checkUpdates = Property(bool, _get_check_updates, notify=updateChanged)

    def _get_prereleases(self): return self.player.prereleases
    prereleases = Property(bool, _get_prereleases, notify=updateChanged)

    def _get_tray_note(self): return self.player.tray_note
    trayNote = Property(bool, _get_tray_note, notify=trayChanged)

    def _get_media_keys(self): return self._media_keys
    mediaKeys = Property(str, _get_media_keys, notify=mediaKeysChanged)

    def set_media_keys(self, text: str):
        if text != self._media_keys:
            self._media_keys = text
            self.mediaKeysChanged.emit()

    def _get_version(self): return __version__
    version = Property(str, _get_version, constant=True)

    def _get_max_gain(self): return VOLUME_MAX
    maxGain = Property(float, _get_max_gain, constant=True)

    def _get_autogen_max(self): return AUTOGEN_MAX
    autogenMax = Property(int, _get_autogen_max, constant=True)

    def _get_packs(self): return self._packs
    packs = Property("QVariantList", _get_packs, notify=packsChanged)

    # Its own signal: on packsChanged, every progress line had the window read every vocabulary again (each pack file
    # parsed several times) and build LIBRARY's panels anew, which also wiped a name being typed into RENAME.
    def _get_import_state(self): return dict(self._import_state, pendingAdd=self._pending_name)
    importState = Property("QVariantMap", _get_import_state, notify=importChanged)

    def _get_kept(self): return self._kept
    keptSongs = Property("QVariantList", _get_kept, notify=packsChanged)

    def _get_outdated(self): return self._outdated
    outdatedSongs = Property("QVariantList", _get_outdated, notify=packsChanged)   # the songs an older version read, by game: not counted

    def _get_counting(self): return self._counting
    libraryCounting = Property(bool, _get_counting, notify=countingChanged)

    def _get_can_import(self):
        if self._can_import is None:
            self._can_import = library.can_import()
        return self._can_import
    canImport = Property(bool, _get_can_import, constant=True)

    # ── for app.py ──
    def set_screen(self, w: int, h: int):
        if [w, h] != self._screen:
            self._screen = [w, h]
            self.screenChanged.emit()

    def screen_size(self):
        return self._screen

    def notify(self, text: str):
        """A line for the window's footer."""
        self._set_notice(text)

    def on_main(self, fn):
        """Run fn on the main thread (from the MPRIS thread, say)."""
        self._dispatch.call.emit(fn)

    def current_path(self) -> str:
        m = self.player.module
        return m.filepath if m is not None else ""

    def set_tray(self, on: bool, icon=None):
        """The window closes to the tray (on), and the tray icon that says so at each close (hiddenToTray)."""
        self._tray = on
        self._tray_icon = icon
        self.trayChanged.emit()

    def load_first(self):
        """Screenshot mode: a track loaded, nothing playing."""
        if self.player.playlist:
            self.player._load(0)
        self._refresh()

    def start(self):
        """After the window is up: the update check, off the main thread,
        unless it is turned off (SET > UPDATES)."""
        if not self.player.check_updates:
            return

        prereleases = self.player.prereleases

        def check():
            rel = upd.newer_release(__version__, prereleases=prereleases)
            err = upd.last_error
            if err is not None and not self.quiet:
                print(f"[UPDATE] could not check for updates: {err!r}", file=sys.stderr)   # the whole of it, for a terminal
            reason = upd.failure_reason(err) if err is not None else ""
            self._dispatch.call.emit(lambda: self._checked(rel, reason))
        threading.Thread(target=check, daemon=True).start()

    def _checked(self, rel, reason: str):
        """A check's answer: a release to offer, and why it failed (SET >
        UPDATES says so; a failed check had said nothing at all), or "".
        An offer made by --try-update (tag "local") is kept: the check,
        which answers a few seconds after the start, put GitHub's release
        in its place, and UPDATE then installed that one."""
        self._upd_error = reason
        self.updateChanged.emit()
        if rel and not (self._release and self._release.get("tag") == "local"):
            self._offer(rel)

    def offer(self, rel):
        """Show UPDATE for this release (the check's, or --try-update's)."""
        self._offer(rel)

    def _offer(self, rel):
        self._release = rel
        self.updateChanged.emit()
        self._set_notice(f"version {rel['version']} is out")

    def start_update(self):
        rel = self._emu_release if self._purpose == "emulator" else self._release
        if not rel or self._updating:
            return
        self._updating = True
        self._upd_state = "running"
        self._upd_log = []
        self._upd_progress = -1.0
        self._upd_stop = stop = threading.Event()
        self.updateChanged.emit()

        def report(text, progress):            # from the update thread
            self._dispatch.call.emit(lambda: self._update_line(text, progress))

        def work():
            try:
                quit_now = upd.apply_update(rel, report, restart=None, stop=stop)
            except Exception as e:               # never leave the screen spinning
                report(f"update failed: {said(e)}", None)
                quit_now = False
            self._dispatch.call.emit(lambda: self._update_done(quit_now))
        threading.Thread(target=work, daemon=True).start()

    def _update_line(self, text: str, progress):
        if not self.quiet:
            print(f"[UPDATE] {text}", file=sys.stderr)
        self._upd_log = (self._upd_log + [text])[-400:]
        if progress is not None:
            self._upd_progress = float(progress)
        self.updateChanged.emit()

    def _update_done(self, quit_now: bool):
        self._updating = False
        self._upd_state = "done" if quit_now else "failed"
        if not quit_now and self._purpose == "emulator":
            self._upd_log = self._upd_log + [
                "the emulator was not installed. Where PyPI has no build of it for this machine, pip tries to "
                "compile it and needs Rust; it can be built from source instead (CONTRIBUTING.md)"]
        self.updateChanged.emit()
        if quit_now:
            self.restart_after_quit = upd.install_kind() == "pipx"
            QTimer.singleShot(1500, self.quitRequested.emit)   # long enough to read "restarting"

    def shutdown(self):
        self._tick.stop()
        if self._import:
            self._import.cancel()
        if self._previews:
            shutil.rmtree(self._previews, ignore_errors=True)
        if self.mpris:
            self.mpris.stop()
        self.player.shutdown()
        self.player.persist()

    def autoFlags(self) -> str:
        return self.player.auto_generate_settings

    # ── window → engine ──
    @Slot()
    def playPause(self): self.player.play_pause()

    @Slot()
    def stop(self): self.player.stop()

    @Slot()
    def next(self): self.player.next()

    @Slot()
    def previous(self): self.player.previous()

    @Slot()
    def toggleShuffle(self):
        self.player.set_shuffle(not self.player.shuffle)
        self._refresh()

    @Slot(float)
    def setVolume(self, gain):
        self.player.set_volume(gain)
        self._refresh()

    @Slot(float)
    def setWidth(self, width):
        self.player.set_width(width)
        self._refresh()

    @Slot(bool)
    def setLevel(self, on):
        """SET > LEVEL: every song played at one common level (player/level.py), or each as it was written."""
        self.player.set_level(on)
        self._set_notice("plays every song at one level" if on else "plays each song at the level it was written at")
        self._refresh()

    @Slot(int)
    def playIndex(self, idx): self.player.play(idx)

    @Slot(float)
    def seek(self, seconds):
        self.player.seek(seconds)
        self._update_position()
        if self.mpris:
            self.mpris.seeked(self.player.position())

    @Slot(str)
    def generate(self, flags):
        if self.player._generating:
            return
        self._set_notice("composing…")

        def done(path):
            if not path:
                self._set_notice(self.player.last_error or "generation failed")
            elif self.player.status != "Playing":
                # Written, and it could not be played (no sound device): "composed" alone was said over the audio
                # error. Untrue once a song plays, as that error is.
                why = self.player.last_error
                self._said_audio = f"composed {Path(path).name}, but it cannot be played" + (f": {why}" if why else "")
                self._set_notice(self._said_audio)
            else:
                self._set_notice(f"composed {Path(path).name}")
        self.player.generate(flags, play=True, on_done=done)
        self._refresh()

    @Slot(bool, str)
    def setAutoGenerate(self, enabled, flags):
        p = self.player
        was_on = p.auto_generate
        p.set_auto_generate(enabled, flags)
        # A real off→on switch with nothing playing starts the radio now
        # (the daemon's rule: settings changes alone never start a track).
        if enabled and not was_on and p.status != "Playing" and not p._generating:
            self._set_notice("composing…")
            p.generate(flags, play=True)
        self._refresh()

    @Slot(str)
    def setAutoFlags(self, flags):
        """Settings changed in the window: they are what AUTO composes next."""
        if flags != self.player.auto_generate_settings:
            self.player.set_auto_generate(self.player.auto_generate, flags)

    @Slot(int, int)
    def setChannelVolume(self, ch, vol): self.player.set_channel_volume(ch, vol)

    @Slot("QVariantList", "QVariantList")
    def setBand(self, muted, soloed):
        self.player.set_band([int(c) for c in muted], [int(c) for c in soloed])

    @Slot(result=bool)
    def applyMix(self):
        ok = self.player.apply_mix_to_file()
        self._set_notice("mix written into the file" if ok else "could not write the mix")
        if ok:
            self._channel_volumes = self.player.channel_volumes()
        return ok

    @Slot(int)
    def keep(self, idx):
        new = self.player.keep_track(idx)
        if new:
            self._set_notice(f"kept as {new}")
        elif not 0 <= idx < len(self.player.playlist):
            self._set_notice("nothing to keep")
        # else the rename failed, and the engine has said why

    @Slot()
    def rescan(self): self.player.scan()

    @Slot()
    def openFolder(self):
        try:
            self.player.music_dir.mkdir(parents=True, exist_ok=True)
        except OSError as e:                  # gone since the last scan (a drive unplugged): REFRESH finds another
            self._set_notice(f"cannot open {_short(self.player.music_dir)}: {e.strerror or e}")
            return
        self.openFolderRequested.emit(str(self.player.music_dir))

    @Slot()
    def chooseFolder(self): self.folderRequested.emit()

    @Slot()
    def applyUpdate(self):
        """UPDATE in the header: the update screen, asking first."""
        if self._release and not self._updating:
            self._purpose = ""
            self._upd_state = "confirm"
            self._upd_log = []
            self._upd_progress = -1.0
            self.updateChanged.emit()

    @Slot()
    def confirmUpdate(self):
        if self._upd_state == "confirm":
            self.start_update()

    @Slot()
    def stopUpdate(self):
        """STOP while the Windows build downloads its installer: the download ends at its next block, the player is
        unchanged and the screen offers CLOSE. The screen had no way out while it ran, so a stalled download held the
        window until the player was quit from the tray. pipx is never stopped part way (a reinstall cut short can leave
        the player unable to start): the stop is looked at by the download alone."""
        if self._updating and self._upd_stop is not None and upd.install_kind() == "frozen":
            self._upd_stop.set()
            self._update_line("stopping the download…", None)

    @Slot()
    def closeUpdate(self):
        if not self._updating:
            self._upd_state = ""
            self._purpose = ""
            self.updateChanged.emit()

    @Slot()
    def openReleasePage(self):
        rel = self._emu_release if self._purpose == "emulator" else self._release
        if rel:
            self.openUrlRequested.emit(rel["page"])

    @Slot()
    def getEmulator(self):
        """LIBRARY: add the SNES emulator to this pipx install, through the
        update screen: pipx install --force bitcomposer[import] at this very
        version, then a restart. Asked for, never added by an update: where
        no wheel matches, pip would fail the whole update trying to build it."""
        if self._updating or upd.install_kind() != "pipx":
            return
        self._purpose = "emulator"
        self._emu_release = {"version": __version__, "tag": "emulator", "page": upd.BUILD_HELP,
                             "spec": upd.update_spec(__version__, emulator=True)}
        self._upd_state = "confirm"
        self._upd_log = []
        self._upd_progress = -1.0
        self.updateChanged.emit()

    @Slot(bool)
    def setPrereleases(self, on):
        """SET > CANDIDATES: release candidates offered too. Turned
        on, the check runs again now; turned off, a candidate offered to a
        release player is withdrawn (on a candidate, they are its line)."""
        self.player.prereleases = bool(on)
        self.player.persist()
        if on:
            self._set_notice("offers release candidates too")
            self.start()
        else:
            self._set_notice("offers releases only")
            if self._release and not self._updating and upd.is_prerelease(self._release["version"]) \
                    and not upd.is_prerelease(__version__):
                self._release = None
        self.updateChanged.emit()

    @Slot(bool)
    def setCheckUpdates(self, on):
        self.player.check_updates = bool(on)
        self.player.persist()
        if not on and self._release and not self._updating:
            self._release = None              # no UPDATE offer from a check the user turned off
        if not on:
            self._upd_error = ""
        self._set_notice("checks GitHub for a newer version at start" if on else "never checks for updates")
        self.updateChanged.emit()

    @Slot(bool)
    def setAutostart(self, on):
        err = startup.set_enabled(on)
        self._set_notice(err or ("starts at login, in the tray" if on else "no longer starts at login"))
        self.autostartChanged.emit()

    @Slot(bool)
    def setTrayNote(self, on):
        """SET > TRAY NOTE: a close to the tray says what the player is doing there, or says nothing."""
        self.player.tray_note = bool(on)
        self.player.persist()
        self._set_notice("says what it is doing at each close to the tray" if on else "closes to the tray without a word")
        self.trayChanged.emit()

    @Slot()
    def hiddenToTray(self):
        """The window closed to the tray: what the player is doing there is said at every close, in a desktop
        notification from the tray icon, unless SET > TRAY NOTE is off. It was a footer line said at the first close
        of a session only, set while the window was already hidden, so it was seen only on reopening, and a later close
        could show the first close's words under a paused song. Where the desktop shows no notifications, the footer
        line stands in, said at every close."""
        if not self.player.tray_note:
            return
        doing = {"Playing": "still playing in the tray", "Paused": "paused in the tray"}
        text = f"{doing.get(self.player.status, 'in the tray')}; quit from its menu"
        icon = self._tray_icon
        if icon is not None and icon.supportsMessages():
            icon.showMessage("bitComposer", text, icon.icon())
        else:
            self._set_notice(text)

    # ── LIBRARY and SOUNDS ──
    def _load_packs(self):
        left_out = []                                       # packs whose pack file is broken: listed without them, said when new
        try:
            self._packs = library.listing(left_out)
        except OSError as e:
            self._packs = []
            self._set_notice(f"cannot read the packs folder: {said(e)}")
        if left_out and left_out != getattr(self, "_left_out", None):
            self._set_notice(f"a pack left out: {_short(left_out[0])}" + (f" (and {len(left_out) - 1} more)" if len(left_out) > 1 else ""))
        self._left_out = left_out
        try:
            self._kept = library.kept()
        except (OSError, sqlite3.Error):                     # the readings unreadable: nothing to offer to forget
            self._kept = []
        try:
            self._outdated = library.outdated()             # read by an older version: left out of the counts until imported again
        except (OSError, sqlite3.Error):
            self._outdated = []
        self.packsChanged.emit()

    def _pack_action(self, fn, done: str = ""):
        """Run a library change, report it, and show the packs as they are now."""
        try:
            fn()
        except (PackError, OSError) as e:
            self._set_notice(said(e))
        else:
            if done:
                self._set_notice(done)
        self._load_packs()

    @Slot()
    def importGame(self):
        if self._import is None:
            self.packImportRequested.emit()

    def import_from(self, source: str):
        """Read a game's SPC files into a pack: a folder of them or a zip (from app.py's dialog)."""
        def progress(done, total):
            self._dispatch.call.emit(lambda: self._import_progress(done, total))

        def finished(name, error):
            self._dispatch.call.emit(lambda: self._import_done(name, error))

        def stage(text):
            self._dispatch.call.emit(lambda: self._import_stage(text))
        try:
            job = library.Import(source, on_progress=progress, on_done=finished, on_stage=stage)
            job.start()
        except (PackError, OSError) as e:
            self._set_notice(said(e))
            return
        self._import = job
        self._import_state = {"busy": True, "done": 0, "total": 0, "name": job.name, "error": "", "stage": "", "step": 0, "steps": 0, "bar": -1.0}
        self._set_notice(f"importing {Path(source).name}…")
        self.importChanged.emit()

    def _import_progress(self, done, total):
        self._import_state = dict(self._import_state, done=done, total=total, bar=done / total if total else -1.0)
        self.importChanged.emit()

    def _import_stage(self, text):
        # Each stage has the bar to itself: nothing to count until the
        # stage says its first progress, and some stages never do.
        from ..translate.pack import STAGES
        step = STAGES.index(text) + 1 if text in STAGES else 0
        self._import_state = dict(self._import_state, stage=text, step=step, steps=len(STAGES) if step else 0,
                                  done=0, total=0, bar=-1.0)
        self.importChanged.emit()

    def _import_done(self, name, error):
        job, self._import = self._import, None
        self._import_state = {"busy": False, "done": 0, "total": 0, "name": "", "error": error or "", "stage": "", "step": 0, "steps": 0, "bar": -1.0}
        if name:
            # What the import could not do (the lead pass, the vocabulary's count) is said beside it: the worker said it
            # only on its standard output, which nothing reads, and a game's first import left "your library" uncounted
            # without a word.
            self._set_notice("; ".join([f"imported {name}: {job.songs} songs read", *job.notes]))
        else:
            self._set_notice(f"import stopped: {error}")
        self.importChanged.emit()
        self._load_packs()                    # the packs as they are now: packsChanged, and the window reads them again

    @Slot()
    def cancelImport(self):
        if self._import:
            self._import.cancel()

    @Slot()
    def addPack(self):
        self._clear_notice(self._said_add)              # an earlier ADD's error, not this one's
        self.packAddRequested.emit()

    def add_path(self, path: str):
        """ADD from app.py's dialog: an exported pack (.zip) or a pack file.
        A pack of that name here already waits for confirmReplace."""
        try:
            name = library.add(path)
        except library.Exists as e:
            self._pending_add, self._pending_name = path, e.name
            self.importChanged.emit()
            return
        except (PackError, OSError) as e:
            self._said_add = said(e)
            self._set_notice(self._said_add)
            return
        self._set_notice(f"added {name}")
        self._load_packs()

    @Slot(bool)
    def confirmReplace(self, yes):
        path, self._pending_add, self._pending_name = self._pending_add, "", ""
        self.importChanged.emit()
        if yes and path:
            self._pack_action(lambda: library.add(path, replace=True), "replaced")

    @Slot(str)
    def exportPack(self, name): self.packExportRequested.emit(name)

    def export_to(self, name: str, dest: str):
        self._pack_action(lambda: self._set_notice(f"exported to {_short(library.export(name, dest))}"))

    @Slot(str)
    def deletePack(self, name):
        self._pack_action(lambda: library.delete(name), f"deleted {name}")

    @Slot(str)
    def deletePackAndSongs(self, name):
        """DELETE's YES, AND ITS SONGS: the pack, and the songs that are its own taken out of the readings
        (library.delete); "your library" is then counted again in the worker, the window answering meanwhile."""
        def delete():
            gone, why = library.delete(name, songs=True, recount=False)
            if why:
                return f"deleted {name}, and kept its songs: {why}"
            if not gone:
                return f"deleted {name}; no song in your library was its own alone"
            self._count_library()
            return f"deleted {name} and its {gone} {'song' if gone == 1 else 'songs'}; counting your library again…"
        self._forget_action(delete)

    @Slot(str)
    def forgetSongs(self, game):
        """FORGET on a game no pack has any more: its songs kept by an earlier DELETE taken out of the readings, and
        "your library" counted again as after a DELETE with its songs."""
        def forget():
            gone = library.forget_game(game, recount=False)
            if not gone:
                return f"no songs of {game or 'that game'} to forget"
            self._count_library()
            return f"forgot {gone} {'song' if gone == 1 else 'songs'} of {game or 'a game with no name'}; counting your library again…"
        self._forget_action(forget)

    def _forget_action(self, fn):
        """Run a change that forgets songs, say what it did, and show the packs and the songs kept as they are now.
        Not while an import runs: its worker is adding songs to the readings, and the pack it is making records them
        only at its end, so a song it has just read could be taken for no pack's."""
        if self._import is not None:
            self._set_notice("an import is running: forget songs once it has ended")
            return
        try:
            self._set_notice(fn())
        except (PackError, OSError) as e:
            self._set_notice(said(e))
        except sqlite3.Error as e:
            self._set_notice(f"the readings could not be changed: {e}")
        self._load_packs()

    def _count_library(self):
        """Count "your library" again in the worker (library.count_library_apart), off the window's thread, and say in
        the footer when it is done or why it failed; the WRITE screen's card is read again then (packsChanged). Asked
        again while one runs, it counts once more after it, over the readings as they are by then."""
        if self._counting:
            self._count_again = True
            return
        self._counting = True
        self.countingChanged.emit()

        def done(error):
            words = f"your library was not counted: {error}" if error else self._library_said()   # here: it reads the file
            self._dispatch.call.emit(lambda: self._library_counted(words))
        library.count_library_apart(done)

    @staticmethod
    def _library_said() -> str:
        from .. import vocabularies
        try:
            source = vocabularies.source(vocabularies.LIBRARY)
        except KeyError:
            return "your library is empty: no song is left to count, and its vocabulary is gone"
        except (OSError, ValueError) as e:
            return f"your library was counted, but cannot be read: {said(e)}"
        n, games = int(source.get("songs") or 0), len(source.get("games") or [])
        return f"your library counted again: {n} {'song' if n == 1 else 'songs'} of {games} {'game' if games == 1 else 'games'}"

    def _library_counted(self, words: str):
        self._counting = False
        if self._count_again:
            self._count_again = False
            self._count_library()
        else:
            self._set_notice(words)
            self.countingChanged.emit()
        self._load_packs()                    # the vocabularies read again: the WRITE screen's "your library" card

    @Slot(str, str)
    def renamePack(self, name, new):
        self._pack_action(lambda: library.rename(name, new.strip().lower()), f"renamed to {new.strip().lower()}")

    @Slot(str, str, str)
    def movePack(self, name, voice, to):
        self._pack_action(lambda: library.move(name, voice, to))

    @Slot(str, str, str)
    def previewVoice(self, name, voice, part):
        """Hear one of a pack's voices: a short phrase in its part's register."""
        try:
            if not self._previews:
                self._previews = tempfile.mkdtemp(prefix="bitcomposer-preview-")
            path = library.preview(name, voice, part, Path(self._previews) / "preview.it")
        except (PackError, OSError, ValueError) as e:
            self._set_notice(f"cannot preview {voice}: {said(e)}")
            return
        self.player.preview(str(path))

    @Slot(str, result=str)
    def packFlags(self, name):
        """What SOUND adds to the settings for one of these packs."""
        return " --pack-file " + shlex.quote(str(library.pack_file(name)))

    @Slot(result=str)
    def vocabularies(self):
        """The vocabularies on this machine for the window's STYLE row beside Classic: JSON [{name, label, songs, ready,
        kind}]; every one is offered, one that is not ready (fewer than vocabularies.MIN_SONGS songs behind it) as small,
        behind a warning the listener accepts."""
        from ..vocabularies import listing
        try:
            return json.dumps(listing())
        except OSError:
            return "[]"

    # The window's own settings (compose choices, preset, tab, zoom), as the
    # QML hands them over: JSON beside the engine's player.json.
    @Slot(result=str)
    def loadUi(self):
        try:
            return (state_file().parent / "window.json").read_text()
        except OSError:
            return ""

    @Slot(str)
    def saveUi(self, text):
        try:
            p = state_file().parent / "window.json"
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(text)
            os.replace(tmp, p)
        except OSError:
            pass
