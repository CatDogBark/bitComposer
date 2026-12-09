"""The player engine, headless: a null audio output paces the decode thread,
so transport, the live mixer, KEEP and in-process generation run as they do
in the window, without a device."""
import os
import queue
import sys
import tempfile
import time
import unittest
import unittest.mock

try:
    from . import support  # noqa: F401  the repo on sys.path
except ImportError:          # discover -s tests imports the modules top-level
    import support  # noqa: F401
from bitcomposer.classic import compose_and_save      # Classic songs, as files for the player to play
from bitcomposer.player import engine
from bitcomposer.player import level as leveling
from bitcomposer.player.openmpt import LibraryMissing, lib


def _have_openmpt():
    try:
        lib()
        return True
    except LibraryMissing:
        return False


@unittest.skipUnless(_have_openmpt(), "libopenmpt is not installed")
class QtReferences(unittest.TestCase):
    """PySide6 6.12 gives back a reference to True that it never took each
    time a signal fires. Before Python 3.12 True can be freed: the player,
    whose position signal fires four times a second, crashed after some
    minutes of playing (Fatal Python error: bool_dealloc), and this suite
    at its exit. pyproject.toml keeps 6.12 out on those Pythons; this says
    when a newer PySide6 is clean (or not). From 3.12 on True is immortal,
    and there is nothing to count."""

    @unittest.skipIf(sys.version_info >= (3, 12), "True is immortal from Python 3.12 on")
    def test_a_signal_leaves_true_s_references_alone(self):
        try:
            from PySide6.QtCore import QObject, Signal
        except ImportError:
            self.skipTest("needs PySide6")

        class Source(QObject):
            fired = Signal()
        source, heard = Source(), []
        source.fired.connect(lambda: heard.append(1))   # a direct connection: no application needed
        source.fired.emit()
        before = sys.getrefcount(True)
        for _ in range(200):
            source.fired.emit()
        self.assertEqual(len(heard), 201)
        self.assertLess(before - sys.getrefcount(True), 20,
                        "each signal fired took a reference to True away (PySide6 6.12's bug)")


class Pacing(unittest.TestCase):
    """The decoder held to real time (audio.Pacer), and the meters shown as they sound (engine._heard_now)."""

    class Clock:
        def __init__(self):
            self.now, self.stopped = 100.0, False

        def __call__(self):
            return self.now

        def wait(self, seconds):                              # an Event's wait: the time goes by, or the stop is already set
            if not self.stopped:
                self.now += max(0.0, seconds)
            return self.stopped

        def is_set(self):
            return self.stopped

    def test_a_decoder_runs_a_quarter_second_ahead_of_the_sound_and_no_more(self):
        from bitcomposer.player import audio
        clock, buffer = self.Clock(), 2048 / 48000
        pacer = audio.Pacer(48000, latency=0.15, clock=clock)
        self.assertEqual((pacer.lead(), pacer.lag()), (0.0, 0.0))                 # nothing written: nothing ahead
        for _ in range(500):                                                      # an output that takes every buffer at once, as a pipe does
            self.assertTrue(pacer.wait(clock))
            pacer.wrote(2048)
            self.assertLessEqual(pacer.lead(), audio.LAG - 0.15 + buffer + 1e-9)  # never further ahead than it may be, by a buffer
            self.assertLessEqual(pacer.lag(), audio.LAG + buffer + 1e-9)          # so the position is that close to the sound
        self.assertAlmostEqual(clock.now - 100.0, 500 * buffer - pacer.lead(), places=6)   # 500 buffers took their own length of time
        self.assertGreater(pacer.lag(), 0.15)
        before = clock.now                                                        # the song's end: what was written is waited out
        self.assertTrue(pacer.drain(clock))
        self.assertGreaterEqual(clock.now - before, pacer.latency)
        self.assertLessEqual(pacer.lead(), 0.0)                                   # all of it has sounded
        clock.stopped = True
        self.assertFalse(pacer.wait(clock))
        self.assertFalse(pacer.drain(clock))

    def test_an_output_that_stalled_does_not_leave_the_decoder_running_ahead(self):
        from bitcomposer.player import audio
        clock, buffer = self.Clock(), 2048 / 48000
        pacer = audio.Pacer(48000, latency=0.0, clock=clock)
        for _ in range(50):
            pacer.wait(clock)
            pacer.wrote(2048)
        clock.now += 3.0                                                          # a write that blocked three seconds: silence, not the song
        pacer.wrote(2048)
        at, taken = clock.now, 0
        while clock.now == at:                                                    # the buffers it then writes with no wait
            pacer.wait(clock)
            pacer.wrote(2048)
            taken += 1
        self.assertLessEqual(taken * buffer, audio.LAG + 2 * buffer)              # a cushion's worth, not three seconds' worth
        self.assertLessEqual(pacer.lag(), audio.LAG + buffer + 1e-9)

    def test_where_the_output_stalled_the_lag_is_what_it_did_not_play(self):
        """lag() takes the time since the last write as played, which a stalled device did not do: PLAY after a stall
        went on about 0.3 s past where the sound had stopped (measured on Windows). Told what the output did not play,
        the lag is that and the buffer it did not take; told nothing (an output that cannot say), it is as it was."""
        from bitcomposer.player import audio
        clock, buffer = self.Clock(), 2048 / 48000
        pacer = audio.Pacer(48000, latency=0.0, clock=clock)
        for _ in range(6):
            pacer.wait(clock)
            pacer.rendered(2048)
            self.assertAlmostEqual(pacer.untaken, buffer)                         # rendered, not yet taken
            pacer.wrote(2048)
            self.assertEqual(pacer.untaken, 0.0)
        pacer.rendered(2048)                                                      # a write the output never finishes
        clock.now += 2.0
        self.assertEqual(pacer.lag(), 0.0)                                        # the clock says it all sounded
        pacer.stalled(None)
        self.assertEqual(pacer.lag(), 0.0)                                        # cannot say: as it was
        pacer.stalled(0.2)
        self.assertAlmostEqual(pacer.lag(), 0.2 + buffer)
        clock.now += 5.0
        self.assertAlmostEqual(pacer.lag(), 0.2 + buffer)                         # and it stays where the sound stopped

    def test_the_meters_show_what_is_sounding(self):
        import collections
        kept = collections.deque()
        self.assertEqual(engine._heard_now(kept, 10.00, 0.25, [0.5, 0.1]), [0.0, 0.0])    # rendered now, heard in a quarter second
        self.assertEqual(engine._heard_now(kept, 10.10, 0.25, [0.6, 0.2]), [0.0, 0.0])
        self.assertEqual(engine._heard_now(kept, 10.25, 0.25, [0.7, 0.3]), [0.5, 0.1])    # the first is sounding
        self.assertEqual(engine._heard_now(kept, 10.30, 0.25, [0.8, 0.4]), [0.5, 0.1])
        self.assertEqual(engine._heard_now(kept, 10.36, 0.25, [0.9, 0.5]), [0.6, 0.2])
        self.assertEqual(engine._heard_now(kept, 12.00, 0.25, [0.0, 0.0]), [0.9, 0.5])    # the newest that is old enough; the older are dropped
        self.assertEqual(len(kept), 2)
        self.assertEqual(engine._heard_now(collections.deque(), 5.0, 0.0, [0.3]), [0.3])  # no lag: as rendered


class WaveOutTimer(unittest.TestCase):
    """Windows' output (audio.WaveOutOutput) asks for a 1 ms timer while it is open, and gives it back once on close.
    winmm is a stand-in, so this runs anywhere."""

    class Winmm:
        def __init__(self, begin=0, opens=0):
            self.calls, self.begin, self.opens = [], begin, opens

        def waveOutOpen(self, *a):
            self.calls.append("open")
            return self.opens

        def timeBeginPeriod(self, ms):
            self.calls.append(("begin", ms))
            return self.begin

        def timeEndPeriod(self, ms):
            self.calls.append(("end", ms))
            return 0

        def __getattr__(self, name):                                  # waveOutReset, waveOutClose: nothing to say
            return lambda *a: 0

    def output(self, winmm):
        from bitcomposer.player import audio
        out = audio.WaveOutOutput.__new__(audio.WaveOutOutput)
        out.rate, out.winmm, out.timer = 48000, winmm, False
        out.hwo, out.headers, out.buffers, out.next = audio.ctypes.c_void_p(), [], [], 0
        return out

    def test_the_timer_is_asked_on_open_and_given_back_once_on_close(self):
        from bitcomposer.player import audio
        w = self.Winmm()
        out = self.output(w)
        out.open()
        self.assertEqual(w.calls, ["open", ("begin", audio.WaveOutOutput.TIMER_MS)])
        out.hwo = audio.ctypes.c_void_p(1)                           # as waveOutOpen would have set it
        out.close()
        out.close()                                                   # closed twice (the engine may): given back once
        self.assertEqual(w.calls.count(("end", audio.WaveOutOutput.TIMER_MS)), 1)
        self.assertEqual(audio.WaveOutOutput.TIMER_MS, 1)

    def test_a_timer_refused_or_an_output_that_did_not_open_owes_nothing(self):
        w = self.Winmm(begin=97)                                      # TIMERR_NOCANDO
        out = self.output(w)
        out.open()
        out.close()
        self.assertFalse([c for c in w.calls if c[0] == "end"])
        w = self.Winmm(opens=2)                                       # no device
        out = self.output(w)
        from bitcomposer.player import audio
        with self.assertRaises(audio.OutputUnavailable):
            out.open()
        self.assertEqual(w.calls, ["open"])


class RunningMutex(unittest.TestCase):
    """On Windows the player holds a named mutex while it runs, and the uninstaller asks for it to be quit while the
    mutex is there (installer.iss). Its name carries the program's folder, and it is made in the session's namespace
    and as Global\\, so an uninstaller in any session sees the player of its own folder and no other. kernel32 and
    advapi32 are stand-ins, so this runs anywhere."""

    EXE = r"C:\Users\tester\AppData\Local\Programs\bitComposer\bitComposer.exe"
    FOLDER = r"C:\Users\tester\AppData\Local\Programs\bitComposer"

    class Kernel32:
        def __init__(self, gives=(41, 42), fails=False, long=None):
            self.calls, self.gives, self.fails, self.long = [], list(gives), fails, long

        def CreateMutexExW(self, attributes, name, flags, access):
            self.calls.append((attributes, name, flags, access))
            if self.fails:
                raise OSError("refused")
            return self.gives.pop(0)

        def GetLongPathNameW(self, short, out, size):
            if self.long is None:
                return 0                                             # failed: the path as it is
            out.value = self.long
            return len(self.long)

    class Advapi32:
        def __init__(self, gives=True):
            self.asked, self.gives = [], gives

        def ConvertStringSecurityDescriptorToSecurityDescriptorW(self, sddl, revision, descriptor, size):
            self.asked.append((sddl, revision))
            descriptor.value = 0x5D0
            return self.gives

    def setUp(self):
        from bitcomposer.player import app
        self.app = app
        for p in (unittest.mock.patch.object(app, "_running_mutex", None),
                  unittest.mock.patch.object(sys, "executable", self.EXE)):    # the Windows build's player
            p.start()
            self.addCleanup(p.stop)

    def on(self, platform):
        p = unittest.mock.patch.object(sys, "platform", platform)
        p.start()
        self.addCleanup(p.stop)

    def test_created_once_on_windows_in_both_namespaces_by_the_folders_name(self):
        self.on("win32")
        k, a = self.Kernel32(), self.Advapi32()
        self.assertEqual(self.app.hold_running_mutex(k, a), (41, 42))
        self.assertEqual(self.app.hold_running_mutex(k, a), (41, 42))   # asked again: the handles it holds
        name = self.app.running_mutex_name(self.FOLDER)
        self.assertEqual([c[1:] for c in k.calls], [(name, 0, self.app.SYNCHRONIZE),             # the session's
                                                    ("Global\\" + name, 0, self.app.SYNCHRONIZE)])  # every session's
        self.assertNotIn("\\", name)

    def test_anyone_may_wait_on_both_and_do_nothing_more(self):
        self.on("win32")
        k, a = self.Kernel32(), self.Advapi32()
        self.app.hold_running_mutex(k, a)
        self.assertEqual(a.asked, [("D:(A;;0x100000;;;WD)", 1)])     # Everyone (WD): SYNCHRONIZE, what Inno opens with
        self.assertEqual(self.app.SYNCHRONIZE, 0x00100000)
        first, second = (c[0] for c in k.calls)
        self.assertIs(first, second)
        self.assertEqual(first.contents.lpSecurityDescriptor, 0x5D0)
        self.assertEqual(first.contents.bInheritHandle, 0)

    def test_without_the_descriptor_both_are_made_with_windows_default(self):
        self.on("win32")
        k = self.Kernel32()
        self.assertEqual(self.app.hold_running_mutex(k, self.Advapi32(gives=False)), (41, 42))
        self.assertEqual([c[0] for c in k.calls], [None, None])

    def test_the_folder_is_named_in_long_names(self):
        self.on("win32")
        with unittest.mock.patch.object(sys, "executable", r"C:\Users\tester\AppData\Local\Programs\BITCOM~1\bitComposer.exe"):
            k = self.Kernel32(long=self.FOLDER)
            self.app.hold_running_mutex(k, self.Advapi32())
        self.assertEqual(k.calls[0][1], self.app.running_mutex_name(self.FOLDER))

    def test_the_same_folder_however_spelt_has_one_name(self):
        name = self.app.running_mutex_name
        one = name(r"C:\Program Files\bitComposer")
        for spelt in (r"c:\program files\BITCOMPOSER", "C:/Program Files/bitComposer", "C:\\Program Files\\bitComposer\\",
                      "C:/Program Files/bitComposer//"):
            self.assertEqual(name(spelt), one, spelt)
        # The folder installer.iss hashes for a per-user install of user "tester": the name the VM round looks for.
        self.assertEqual(name(self.FOLDER), "bitComposer-player-running-"
                         "b66a39c5a6e7b1f377ac557c97e27d3cd825594fd76a17db3b9e90f6525db186")
        # Hashed as UTF-16LE: Inno's own example, GetSHA256OfUnicodeString('Test') = 'e6fa3ca8...'.
        import hashlib
        self.assertEqual(hashlib.sha256("Test".encode("utf-16-le")).hexdigest(),
                         "e6fa3ca87b1b641ab646d3b4933bba8d0970763f030b6578a60abdeae7366247")

    def test_other_folders_have_other_names(self):
        name = self.app.running_mutex_name
        folders = [r"C:\Program Files\bitComposer", r"D:\Program Files\bitComposer", r"C:\Program Files\bitComposer2",
                   r"C:\Users\ann\AppData\Local\Programs\bitComposer", r"C:\Users\bob\AppData\Local\Programs\bitComposer",
                   r"C:\Users\tester\bc\zip\bitComposer"]
        names = [name(f) for f in folders]
        self.assertEqual(len(set(names)), len(folders))
        for n in names:
            self.assertTrue(n.startswith(self.app.RUNNING_MUTEX_PREFIX))
            self.assertNotIn(",", n)                                   # Inno's CheckForMutexes splits its list at commas
            self.assertLessEqual(len("Global\\" + n), 260)             # MAX_PATH, the longest name Windows takes
        # Only A to Z are folded, as Inno's LowerCase folds them: a Greek user's folder keeps its own letters.
        self.assertNotEqual(name(r"C:\Users\Ζωή\AppData\Local\Programs\bitComposer"),
                            name(r"C:\Users\ΖΩΉ\AppData\Local\Programs\bitComposer"))
        self.assertEqual(name(r"C:\Users\Ζωή\AppData\Local\Programs\bitComposer"),
                         name(r"c:\users\Ζωή\appdata\local\programs\BITCOMPOSER"))

    def test_nothing_elsewhere(self):
        for platform in ("linux", "darwin"):
            self.on(platform)
            k = self.Kernel32()
            self.assertIsNone(self.app.hold_running_mutex(k, self.Advapi32()))
            self.assertEqual(k.calls, [])

    def test_a_failure_is_ignored(self):
        self.on("win32")
        self.assertIsNone(self.app.hold_running_mutex(self.Kernel32(fails=True), self.Advapi32()))
        self.assertIsNone(self.app.hold_running_mutex(self.Kernel32(gives=(0, 0)), self.Advapi32()))   # NULL: both failed
        self.assertEqual(self.app.hold_running_mutex(self.Kernel32(gives=(0, 42)), self.Advapi32()), (42,))  # Global\ alone
        self.assertEqual(self.app.hold_running_mutex(self.Kernel32(), self.Advapi32()), (42,))     # held: not made again


class InstallerScript(unittest.TestCase):
    """What tools/windows/installer.iss must say for the player beside it. Inno Setup runs only on Windows, so this
    reads the script; the Windows build installs and uninstalls with it."""

    @classmethod
    def setUpClass(cls):
        from pathlib import Path
        cls.iss = (Path(__file__).resolve().parent.parent / "tools" / "windows" / "installer.iss").read_text(encoding="utf-8")

    def line(self, start):
        found = [ln for ln in self.iss.splitlines() if ln.startswith(start)]
        self.assertEqual(len(found), 1, start)
        return found[0]

    def test_the_uninstaller_waits_for_the_player_by_its_mutex(self):
        from bitcomposer.player import app
        self.assertIn(f"PlayerMutexPrefix = '{app.RUNNING_MUTEX_PREFIX}';", self.iss)
        self.assertIn("function InitializeUninstall: Boolean;", self.iss)
        self.assertIn("CheckForMutexes(Mutex + ',Global\\' + Mutex)", self.iss)   # both namespaces
        self.assertIn("MB_RETRYCANCEL, IDCANCEL) = IDRETRY", self.iss)    # suppressed message boxes answer Cancel
        self.assertNotIn("AppMutex=", self.iss)                            # setup never checks: UPDATE would race it
        self.assertNotIn("'bitComposer-player-running'", self.iss)        # the name before 2.3.0 blocks nothing

    def test_the_player_s_shortcuts_carry_the_name_it_gives_windows(self):
        # Windows names a notification (the tray note) by the shortcut that carries the process's app id; with none, it
        # showed the raw id as the header (round H, on the VM).
        from bitcomposer.player import app
        for start in ('Name: "{group}\\bitComposer";', 'Name: "{autodesktop}\\bitComposer";'):
            self.assertIn(f'AppUserModelID: "{app.APP_ID}"', self.line(start))

    def test_the_uninstaller_names_its_folder_as_the_player_does(self):
        # app.running_mutex_name's steps, in Inno's words: {app}, / to \, no trailing \, A to Z lowered, SHA-256 of
        # the UTF-16 string. Inno runs only on Windows; the VM round checks the names meet.
        body = self.iss.split("function PlayerMutexName: String;", 1)[1].split("end;", 1)[0]
        steps = ["ExpandConstant('{app}')", "StringChangeEx(Folder, '/', '\\', True)",
                 "LowerCase(RemoveBackslash(Folder))", "PlayerMutexPrefix + GetSHA256OfUnicodeString(Folder)"]
        at = [body.find(s) for s in steps]
        self.assertNotIn(-1, at, body)
        self.assertEqual(at, sorted(at))

    def test_the_relaunch_the_entries_and_the_name(self):
        relaunch = self.line('Filename: "{app}\\bitComposer.exe"; Flags: nowait')
        self.assertIn("runasoriginaluser", relaunch)
        self.assertIn("Check: Relaunch", relaunch)
        cli = self.line('Name: "{group}\\bitComposer command line"')
        # The program's folder on the prompt's PATH, so bitcomposer-cli runs by its name in Music; cmd's own
        # %USERPROFILE%, read when the entry is opened; the whole command quoted once more for cmd /k.
        self.assertIn('Parameters: "/k ""set ""PATH={app};%PATH%"" & cd /d ""%USERPROFILE%\\Music"" 2>nul || '
                      'cd /d ""%USERPROFILE%"" & bitcomposer-cli --help"""', cli)
        self.assertNotIn("{%USERPROFILE", cli)
        self.assertEqual(self.line("UninstallDisplayName="), "UninstallDisplayName=bitComposer")


class WaveOutStall(unittest.TestCase):
    """A buffer Windows' output is never given back (an audio engine that stopped taking audio) ends the write after
    STALL_WAITS polls, about 2 s, so the engine can say the output stopped: it was waited for for ever, with "Playing"
    on and the time frozen. And waveOutOpen's commonest refusals are said in words. winmm is WaveOutTimer's stand-in."""

    def filled(self):
        """An open output whose ring of buffers is full: the next write waits for its first buffer to come back."""
        from bitcomposer.player import audio
        out = WaveOutTimer.output(self, WaveOutTimer.Winmm())
        for _ in range(audio.WaveOutOutput.BUFFERS):
            self.assertTrue(out.write(bytes(64)))
        return out

    def test_a_buffer_never_given_back_ends_the_write_after_the_limit(self):
        import types
        from bitcomposer.player import audio
        out, polls = self.filled(), []
        with unittest.mock.patch.object(audio, "time", types.SimpleNamespace(sleep=polls.append)):
            self.assertFalse(out.write(bytes(64)))
        self.assertEqual(len(polls), audio.WaveOutOutput.STALL_WAITS)           # counted in waits, not by the clock
        self.assertEqual(set(polls), {audio.WaveOutOutput.POLL})
        self.assertEqual((audio.WaveOutOutput.STALL_WAITS, audio.WaveOutOutput.POLL), (1000, 0.002))   # about 2 s

    def test_a_buffer_given_back_on_the_last_poll_is_written_again(self):
        import types
        from bitcomposer.player import audio
        out, polls = self.filled(), []

        def poll(seconds):
            polls.append(seconds)
            if len(polls) == audio.WaveOutOutput.STALL_WAITS:                    # the device gives the buffer back
                out.headers[0].dwFlags |= audio.WaveOutOutput.WHDR_DONE
        data = bytes(range(64))
        with unittest.mock.patch.object(audio, "time", types.SimpleNamespace(sleep=poll)):
            self.assertTrue(out.write(data))
        self.assertEqual(len(polls), audio.WaveOutOutput.STALL_WAITS)
        self.assertEqual(out.buffers[0].raw, data)                               # written into the buffer it waited for
        self.assertEqual(out.headers[0].dwFlags, 0)

    def test_waveoutopen_s_refusals_are_said_in_words(self):
        from bitcomposer.player import audio
        for rc, said in ((2, "no sound device (2)"), (4, "the sound device is in use (4)"),
                         (6, "the Windows audio service is not running (6)"), (11, "waveOutOpen failed (11)")):
            out = WaveOutTimer.output(self, WaveOutTimer.Winmm(opens=rc))
            with self.assertRaises(audio.OutputUnavailable) as cm:
                out.open()
            self.assertEqual(str(cm.exception), said)

    class Stuck:
        """winmm with an audio engine that takes no audio: no buffer comes back, and waveOutReset blocks until `go` is
        set, as Windows' calls did with its audio engine suspended. Each call is kept by name, with the thread that made
        it (and nothing of its arguments, which would keep them alive)."""

        def __init__(self):
            import threading
            self.go, self.calls = threading.Event(), []

        def waveOutOpen(self, handle, *a):
            import threading
            self.calls.append(("waveOutOpen", threading.get_ident()))
            handle._obj.value = 1                                        # the device's handle
            return 0

        def waveOutReset(self, hwo):
            import threading
            self.calls.append(("waveOutReset", threading.get_ident()))
            self.go.wait(10)
            return 0

        played = 0                                                       # frames the device says it has played
        position_kind = 2                                                # TIME_SAMPLES

        def waveOutGetPosition(self, hwo, mmtime, size):
            import threading
            self.calls.append(("waveOutGetPosition", threading.get_ident()))
            mmtime._obj.wType, mmtime._obj.u = self.position_kind, self.played
            return 0

        def __getattr__(self, name):
            import threading

            def call(*a):
                self.calls.append((name, threading.get_ident()))
                return 0
            return call

        def made(self, name):
            return [c for c in self.calls if c[0] == name]

    def test_what_the_device_has_not_played_is_what_it_took_less_its_position(self):
        """After a stall the engine asks the output how much of what it took the device has not played
        (waveOutGetPosition), so PLAY goes on from where the sound stopped. Asked on a thread of its own and waited for
        ASK_WAIT at most, since the device's calls can block during a stall and the engine asks from the window's thread;
        an answer that cannot be right is not taken."""
        import threading
        from bitcomposer.player import audio
        w = self.Stuck()
        out = WaveOutTimer.output(self, w)
        self.assertIsNone(out.unplayed())                                  # not open
        out.open()
        for _ in range(audio.WaveOutOutput.BUFFERS):
            self.assertTrue(out.write(bytes(2048 * 4)))
        self.assertEqual(out.given, audio.WaveOutOutput.BUFFERS * 2048)
        w.played = 4800
        self.assertAlmostEqual(out.unplayed(), (6 * 2048 - 4800) / 48000)
        self.assertNotEqual(w.made("waveOutGetPosition")[-1][1], threading.get_ident())   # not the caller's thread
        w.position_kind, w.played = audio.WaveOutOutput.TIME_BYTES, 4800 * 4               # a driver that answers in bytes
        self.assertAlmostEqual(out.unplayed(), (6 * 2048 - 4800) / 48000)
        w.position_kind, w.played = audio.WaveOutOutput.TIME_MS, 100                        # or in milliseconds
        self.assertAlmostEqual(out.unplayed(), (6 * 2048 - 4800) / 48000)
        w.position_kind = 2
        for played in (6 * 2048 + 1, 0):                                   # more played than taken; a count that never ran
            w.played = played
            out.given = 6 * 2048 if played else 60 * 2048                 # (60 buffers taken, 2.6 s, none played)
            self.assertIsNone(out.unplayed())
        out.given, w.played = 6 * 2048, 0
        self.assertAlmostEqual(out.unplayed(), 6 * 2048 / 48000)          # nothing played yet: all of it
        w.waveOutGetPosition = lambda *a: 5                                # MMSYSERR_NOTSUPPORTED
        self.assertIsNone(out.unplayed())
        held = threading.Event()
        w.waveOutGetPosition = lambda *a: held.wait(10) and 0             # a device that does not answer
        start = time.monotonic()
        self.assertIsNone(out.unplayed())
        took = time.monotonic() - start
        self.assertGreaterEqual(took, audio.WaveOutOutput.ASK_WAIT - 0.02)
        self.assertLess(took, audio.WaveOutOutput.ASK_WAIT + 0.3)
        held.set()
        self.assertEqual((audio.WaveOutOutput.ASK_WAIT, audio.WaveOutOutput.MOST_UNPLAYED), (0.1, 1.0))
        self.assertEqual(audio.ctypes.sizeof(audio.WaveOutOutput.MMTIME), 12)   # MMTIME as winmm lays it out
        w.go.set()
        out.close()

    def test_after_a_stall_the_close_does_not_wait_for_the_device(self):
        """The engine closes the output on the window's thread, and after a stall the device's calls block until the
        audio engine takes audio again: the window hung, "Not Responding", for as long as it was suspended. A stalled
        output is given back on a thread of its own, which holds the headers and buffers until the reset and the
        unprepares have returned (winmm may still read them) and ends the timer once."""
        import gc
        import threading
        import types
        import weakref
        from bitcomposer.player import audio
        w = self.Stuck()
        out = WaveOutTimer.output(self, w)
        out.open()
        for _ in range(audio.WaveOutOutput.BUFFERS):
            self.assertTrue(out.write(bytes(64)))
        with unittest.mock.patch.object(audio, "time", types.SimpleNamespace(sleep=lambda s: None)):
            self.assertFalse(out.write(bytes(64)))
        self.assertTrue(out.stalled)
        held = [weakref.ref(x) for x in out.headers + out.buffers]
        self.assertEqual(len(held), 2 * audio.WaveOutOutput.BUFFERS)
        start = time.monotonic()
        out.close()
        self.assertLess(time.monotonic() - start, 0.5)                    # back at once, the reset still blocked
        end = time.monotonic() + 5
        while not w.made("waveOutReset") and time.monotonic() < end:
            time.sleep(0.01)
        self.assertNotEqual(w.made("waveOutReset")[0][1], threading.get_ident())
        gc.collect()
        self.assertTrue(all(r() is not None for r in held))              # held while winmm may read them
        self.assertEqual((w.made("waveOutUnprepareHeader"), w.made("timeEndPeriod")), ([], []))
        self.assertEqual((out.headers, out.buffers, bool(out.hwo), out.stalled), ([], [], False, False))
        out.close()                                                      # closed again (the engine may): nothing more
        w.go.set()
        end = time.monotonic() + 5
        while any(r() is not None for r in held) and time.monotonic() < end:
            time.sleep(0.01)
            gc.collect()
        self.assertTrue(all(r() is None for r in held))                  # let go once the device is given back
        self.assertEqual(len(w.made("waveOutUnprepareHeader")), audio.WaveOutOutput.BUFFERS)
        self.assertEqual(len(w.made("waveOutClose")), 1)
        self.assertEqual(len(w.made("timeEndPeriod")), 1)
        self.assertEqual(len(w.made("waveOutReset")), 1)


    def test_a_close_before_the_write_gives_up_does_not_hang(self):
        """STOP in the first 2 s of a stall, before the write had given up on its buffer, still closed the device on the
        window's thread, and the reset blocked it until the audio engine took audio again. The close gives the device
        back on a thread of its own and waits for it at most CLOSE_WAIT; the write still waiting gives up at once, and
        touches nothing of the output after the close (it had gone on into the emptied lists)."""
        import threading
        from bitcomposer.player import audio
        w = self.Stuck()
        out = WaveOutTimer.output(self, w)
        out.open()
        for _ in range(audio.WaveOutOutput.BUFFERS):
            self.assertTrue(out.write(bytes(64)))
        wrote, failed = [], []

        def write():
            try:
                wrote.append(out.write(bytes(64)))                         # waits: no buffer comes back
            except Exception as e:
                failed.append(e)
        writer = threading.Thread(target=write, daemon=True)
        writer.start()
        time.sleep(0.2)                                                    # well inside the 2 s
        self.assertTrue(writer.is_alive())
        start = time.monotonic()
        out.close()
        took = time.monotonic() - start
        self.assertGreaterEqual(took, audio.WaveOutOutput.CLOSE_WAIT - 0.05)   # waited for the device, as long as it may
        self.assertLess(took, audio.WaveOutOutput.CLOSE_WAIT + 0.4)
        writer.join(1)
        self.assertFalse(writer.is_alive())
        self.assertEqual((wrote, failed), ([False], []))
        self.assertFalse(out.stalled)                                      # gave up on the close, not on the limit
        self.assertNotEqual(w.made("waveOutReset")[0][1], threading.get_ident())
        self.assertEqual(w.made("waveOutClose"), [])                       # the reset still blocked
        w.go.set()
        end = time.monotonic() + 5
        while not w.made("timeEndPeriod") and time.monotonic() < end:
            time.sleep(0.01)
        self.assertEqual((len(w.made("waveOutClose")), len(w.made("timeEndPeriod"))), (1, 1))
        self.assertEqual(len(w.made("waveOutUnprepareHeader")), audio.WaveOutOutput.BUFFERS)   # none from the write
        calls = len(w.calls)
        self.assertFalse(out.write(bytes(64)))                            # a write after the close does nothing
        self.assertEqual((len(w.calls), out.headers, out.buffers), (calls, [], []))

    def test_a_working_device_is_given_back_before_the_close_returns(self):
        """The close waits for the device it gives back on its thread: a reset that answers at once is done, the device
        closed and the timer ended, when close() returns, as when it was given back on the close's own thread."""
        from bitcomposer.player import audio
        w = self.Stuck()
        w.go.set()                                                         # the reset answers at once
        out = WaveOutTimer.output(self, w)
        out.open()
        self.assertTrue(out.write(bytes(64)))
        start = time.monotonic()
        out.close()
        self.assertLess(time.monotonic() - start, audio.WaveOutOutput.CLOSE_WAIT)
        self.assertEqual([c[0] for c in w.calls[-4:]], ["waveOutReset", "waveOutUnprepareHeader", "waveOutClose", "timeEndPeriod"])
        calls = len(w.calls)
        out.close()                                                        # closed again: nothing more, no thread
        self.assertEqual(len(w.calls), calls)
        self.assertEqual(audio.WaveOutOutput.CLOSE_WAIT, 0.5)


class StartFailures(unittest.TestCase):
    """A start that fails says why: on the console it was started from, or in a message box where there is none. The
    Windows build's exe is a windowed program, whose stderr is None: a missing DLL, a Qt that did not load or a window
    that did not load went to a console that was not there, and a double-click did nothing at all. user32 is a
    stand-in, so this runs anywhere."""

    class User32:
        def __init__(self):
            self.boxes = []

        def MessageBoxW(self, owner, text, title, flags):
            self.boxes.append((owner, text, title, flags))
            return 1                                                     # IDOK

    def windll(self, **dlls):
        import types
        return unittest.mock.patch("ctypes.windll", types.SimpleNamespace(**dlls), create=True)

    def test_with_no_console_the_reason_is_a_message_box(self):
        import io
        from bitcomposer.player import window
        user32 = self.User32()
        with self.windll(user32=user32), unittest.mock.patch.object(sys, "stderr", None):
            window.say_failure("libopenmpt.dll is missing")
        self.assertEqual(user32.boxes, [(None, "bitComposer could not start.\n\nlibopenmpt.dll is missing", "bitComposer",
                                         window.MB_ICONERROR)])
        self.assertEqual(window.MB_ICONERROR, 0x10)
        # A stand-in put in stderr's place is no console either: the stderr the program started with says so.
        with self.windll(user32=user32), unittest.mock.patch.object(sys, "stderr", io.StringIO()) as err, \
                unittest.mock.patch.object(sys, "__stderr__", None):
            window.say_failure("libopenmpt.dll is missing")
        self.assertEqual((len(user32.boxes), err.getvalue()), (2, ""))
        # With a console it is printed there, as it was, and no box opens.
        with self.windll(user32=user32), unittest.mock.patch.object(sys, "stderr", io.StringIO()) as err:
            window.say_failure("libopenmpt.dll is missing")
        self.assertEqual((len(user32.boxes), err.getvalue()), (2, "libopenmpt.dll is missing\n"))
        # No console and no user32 (not Windows): nowhere to say it, and nothing raised.
        with self.windll(), unittest.mock.patch.object(sys, "stderr", None):
            window.say_failure("libopenmpt.dll is missing")

    def test_a_missing_library_and_a_qt_that_does_not_load_go_through_it(self):
        from bitcomposer.player import window
        said = []
        with unittest.mock.patch.object(window, "say_failure", said.append):
            def missing():
                raise LibraryMissing("libopenmpt.dll is missing: it ships with the release zip and installer")
            with unittest.mock.patch.object(window, "openmpt_lib", missing):
                self.assertEqual(window.main([]), 1)
            # Qt is asked for before run() starts: app.py loads it only inside run(), where its ImportError went past.
            with unittest.mock.patch.object(window, "openmpt_lib", lambda: None), \
                    unittest.mock.patch.dict(sys.modules, {"PySide6": None}):
                self.assertEqual(window.main([]), 1)
        self.assertEqual(said[0], "libopenmpt.dll is missing: it ships with the release zip and installer")
        self.assertTrue(said[1].startswith(window.QT_HINT + " ("), said[1])
        self.assertEqual(len(said), 2)
        self.assertIn("pipx install --force bitcomposer puts it back", window.QT_HINT)    # not the Windows build: pipx's


class EngineHeadless(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.music = os.path.join(self.tmp.name, "music")
        os.makedirs(self.music)
        os.environ["XDG_CONFIG_HOME"] = os.path.join(self.tmp.name, "cfg")
        compose_and_save(os.path.join(self.music, "Kept.it"), seed=3, sound="chip")
        compose_and_save(os.path.join(self.music, "Fresh (auto).it"), seed=4, sound="chip")
        self.q = queue.Queue()
        self.p = engine.Player(music_dir=self.music, schedule=self.q.put, output_kind="null")
        self.p.on_log = lambda *_: None

    def tearDown(self):
        self.p.shutdown()
        self.tmp.cleanup()

    def pump(self, seconds, until=None):
        end = time.time() + seconds
        while time.time() < end:
            try:
                self.q.get(timeout=0.05)()
            except queue.Empty:
                pass
            if until and until():
                return True
        return bool(until and until())

    def test_transport_mixer_keep_and_generate(self):
        p = self.p
        p.scan()
        self.assertEqual([p.is_autogen(t) for t in p.playlist], [True, False])
        p.play(1)
        self.pump(0.8)
        m = p.metadata()
        self.assertEqual(p.status, "Playing")
        self.assertEqual(m["channels"], 19)
        self.assertEqual(m["layout"][:2], ["melody", "harmony"])
        self.assertGreater(p.position(), 0.3)
        # pause holds the position, resume moves on from it
        p.pause(); self.pump(0.2)
        held = p.position()
        self.assertEqual(p.status, "Paused")
        p.pause(); self.pump(0.6)
        self.assertGreater(p.position(), held)
        # the live mixer survives a seek and APPLY writes it into the file
        self.assertTrue(p.set_channel_volume(1, 5))
        p.seek(20.0); self.pump(0.3)
        self.assertEqual(p.channel_volumes()[1], 5)
        # the stereo width: libopenmpt's separation on the playing module, 100 the pans as written; WIDTH sets it live
        self.assertEqual(p.module.stereo_separation(), 100)
        p.set_width(0.6)
        self.assertEqual(p.width, 0.6)
        self.assertAlmostEqual(p.module.stereo_separation(), 60, delta=1)   # libopenmpt keeps it in 128ths: 59 or 60 back
        p.set_width(1.0)
        self.assertEqual(p.module.stereo_separation(), 100)
        self.assertTrue(p.apply_mix_to_file())
        with open(p.playlist[1], "rb") as fh:
            fh.seek(0x80)
            self.assertEqual(fh.read(2)[1], 5)
        # KEEP strips the suffix
        self.assertEqual(p.keep_track(0), "Fresh.it")
        self.assertFalse(p.is_autogen(p.playlist[0]))
        # generation in-process lands in the folder as an (auto) track and plays
        done = []
        p.generate("--sound chip -s 9", play=True, on_done=done.append)
        playing = lambda: (done and p.status == "Playing" and p.module is not None                    # noqa: E731
                           and os.path.basename(p.module.filepath) == os.path.basename(done[0]))
        self.pump(60, until=playing)                      # 60 s at most: a song takes a second or two
        self.assertEqual(len(done), 1)
        self.assertTrue(os.path.basename(done[0]).startswith("(auto) "))   # the mark in front
        self.assertEqual(p.status, "Playing")
        self.assertEqual(os.path.basename(p.module.filepath), os.path.basename(done[0]))
        # KEEP takes the mark off the front
        new = p.playlist.index(done[0])
        self.assertEqual(p.keep_track(new), os.path.basename(done[0])[len("(auto) "):])
        self.assertFalse(p.is_autogen(p.playlist[new]))

    def test_newest_first_and_a_remix_stays_put(self):
        p = self.p
        p.scan()
        names = [os.path.basename(f) for f in p.playlist]
        self.assertEqual(names, ["Fresh (auto).it", "Kept.it"])     # composed second, listed first
        older = os.path.join(self.music, "Kept.it")
        os.utime(older, (time.time() + 60, time.time() + 60))        # touched later: now the newest
        p.scan()
        self.assertEqual(os.path.basename(p.playlist[0]), "Kept.it")
        before = os.stat(older).st_mtime_ns
        engine.write_channel_volumes(older, [5] * 19)                # APPLY TO TRACK
        self.assertEqual(os.stat(older).st_mtime_ns, before)

    def heard(self, index, seconds=4.0):
        """What reaches the output when the player plays a song: its first `seconds` as blocks' mean squares (the
        level's own blocks), taken at the device, after the gain."""
        p, got = self.p, bytearray()
        want = int(seconds * engine.SAMPLE_RATE) * engine.CHANNELS * 2

        class Tap:
            def open(self): pass
            def close(self): pass
            def write(self, data):
                got.extend(data)
                return len(got) < want

        with unittest.mock.patch.object(engine, "make_output", lambda rate, kind: Tap()):
            p.play(index)
            end = time.time() + 30
            while len(got) < want and time.time() < end:
                time.sleep(0.02)
            p.stop()
        self.assertGreaterEqual(len(got), want)
        import array
        frames = int(leveling.BLOCK_SECONDS * engine.SAMPLE_RATE) * engine.CHANNELS
        samples = array.array("h")
        samples.frombytes(bytes(got[:want]))
        return [leveling._square_sum(samples[i:i + frames]) / frames for i in range(0, len(samples) - frames + 1, frames)]

    def test_every_song_plays_at_one_level(self):
        """LEVEL: a song is measured once and trimmed at playback to the common level, the file untouched. Two files of
        one song, the second at half the volume (the IT header's global volume), leave the player the same; with the
        level off they leave it 6 dB apart, as written."""
        import json
        import shutil
        p = self.p
        loud, quiet = os.path.join(self.music, "Kept.it"), os.path.join(self.music, "Quiet.it")
        shutil.copyfile(loud, quiet)
        with open(quiet, "r+b") as fh:
            fh.seek(0x30)
            volume = fh.read(1)[0]
            fh.seek(0x30)
            fh.write(bytes([volume // 2]))
        from pathlib import Path
        before = {f: Path(f).read_bytes() for f in (loud, quiet)}
        a, b = leveling.measure(loud), leveling.measure(quiet)
        self.assertAlmostEqual(a - b, 20 * __import__("math").log10(volume / (volume // 2)), delta=0.3)   # the measure hears the 6 dB
        p.scan()
        i, j = p.playlist.index(loud), p.playlist.index(quiet)
        self.assertTrue(p.level_on)                                  # on unless turned off
        on_loud, on_quiet = self.heard(i), self.heard(j)
        self.assertAlmostEqual(p.level_trim(), leveling.TARGET_DB - b, delta=0.01)   # the song loaded last: the quiet one's trim
        for x, y in zip(on_loud, on_quiet):                          # block for block the same level at the device
            self.assertAlmostEqual(leveling._db(x), leveling._db(y), delta=0.5)
        p.set_level(False)
        self.assertIsNone(p.level_trim())
        off_loud, off_quiet = self.heard(i), self.heard(j)
        apart = [leveling._db(x) - leveling._db(y) for x, y in zip(off_loud, off_quiet)]
        self.assertAlmostEqual(sum(apart) / len(apart), a - b, delta=0.5)            # as written: 6 dB apart
        trim = [leveling._db(x) - leveling._db(y) for x, y in zip(on_loud, off_loud)]
        self.assertAlmostEqual(sum(trim) / len(trim), leveling.TARGET_DB - a, delta=0.3)   # the trim is the gain heard
        self.assertEqual({f: Path(f).read_bytes() for f in (loud, quiet)}, before)   # no file changed
        p.set_level(True)
        self.assertAlmostEqual(p.level_trim(), leveling.TARGET_DB - b, delta=0.01)   # on again, on the loaded song at once
        # the setting and the levels survive a restart: a second player measures nothing it has measured
        p.shutdown()
        with open(engine.state_file()) as fh:
            self.assertTrue(json.load(fh)["level"])
        with open(engine.levels_file()) as fh:
            self.assertEqual(set(json.load(fh)), set(p.playlist))
        calls = []
        with unittest.mock.patch.object(leveling, "measure", lambda path, *a: calls.append(path) or -20.0):
            again = engine.Player(music_dir=self.music, schedule=self.q.put, output_kind="null")
            again.on_log = lambda *_: None
            again.scan()
            self.assertAlmostEqual(again.level_of(quiet), b, places=3)   # the kept level; two measures of a file differ in the seventh place (libopenmpt dithers)
            self.assertEqual(calls, [])
            os.utime(quiet, (time.time() + 5, time.time() + 5))      # a file changed since is measured again
            self.assertEqual(again.level_of(quiet), -20.0)
            self.assertEqual(calls, [quiet])
            again._load(again.playlist.index(loud))
            self.assertTrue(again.apply_mix_to_file())               # a new mix keeps the file's time and size: measured again
            self.assertEqual(again.level_of(loud), -20.0)
            again.shutdown()

    def test_a_measure_cut_short_by_a_shutdown_writes_nothing_after_it(self):
        """The folder's songs are measured in the background. A shutdown does not wait for a long measure, and the
        pass, ended, saves nothing: the settings folder may be gone by then (a test's, or an uninstall's)."""
        import threading
        p, gate, started = self.p, threading.Event(), threading.Event()

        def slow(path, *a):
            started.set()
            gate.wait(10)
            return -20.0
        with unittest.mock.patch.object(leveling, "measure", slow), unittest.mock.patch.object(engine, "MEASURE_JOIN", 0.05):
            p.scan()
            self.assertTrue(started.wait(5))
            thread = p._measure_thread
            p.shutdown()                                   # gives up on the measure still running
            self.assertTrue(thread.is_alive())
            if os.path.exists(engine.levels_file()):
                os.remove(engine.levels_file())
            gate.set()
            thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertFalse(os.path.exists(engine.levels_file()))

    def test_the_background_measure_leaves_the_saving_to_the_face(self):
        """The folder's pass, ended, asks the face's thread to save and writes nothing by its own: a second player in
        one process whose settings folder is taken away under it (a test's, shut down after its folder goes) left a
        file behind in it. A save asked for and reached after the shutdown is not made."""
        p = self.p
        p.scan()
        p._measure_thread.join(30)
        self.assertFalse(p._measure_thread.is_alive())
        self.assertFalse(os.path.exists(engine.levels_file()))       # measured, and nothing written yet
        asked = []
        while not self.q.empty():
            asked.append(self.q.get())
        self.assertIn(p._save_levels, asked)                         # the save handed to the face
        p._save_levels()
        self.assertTrue(os.path.exists(engine.levels_file()))        # the face's thread writes it
        p.shutdown()
        os.remove(engine.levels_file())
        p._save_levels()                                             # one that arrives after the shutdown
        self.assertFalse(os.path.exists(engine.levels_file()))

    def test_the_level_s_gates_and_trim(self):
        full = leveling.FULL_SCALE
        self.assertIsNone(leveling.gated([]))
        self.assertIsNone(leveling.gated([0.0, full * 1e-9]))                        # nothing over the absolute gate
        self.assertAlmostEqual(leveling.gated([full / 100] * 5), -20.0, places=6)
        self.assertAlmostEqual(leveling.gated([full / 100] * 5 + [0.0] * 20), -20.0, places=6)          # a rest is not counted
        self.assertAlmostEqual(leveling.gated([full / 100] * 5 + [full / 100000] * 20), -20.0, places=6)   # nor a tail 30 dB under
        self.assertLess(leveling.gated([full / 100] * 5 + [full / 400] * 5), -20.0)                      # a passage 6 dB under is
        self.assertEqual(leveling.gain_for(None), 1.0)
        self.assertAlmostEqual(leveling.gain_for(leveling.TARGET_DB), 1.0)
        self.assertAlmostEqual(leveling.gain_for(leveling.TARGET_DB + 6.0), 10 ** (-6 / 20))
        self.assertAlmostEqual(leveling.gain_for(-90.0), 10 ** (leveling.MAX_TRIM_DB / 20))              # near silence is not made a song
        self.assertIsNone(leveling.measure(os.path.join(self.music, "no such file.it")))

    def test_the_band_s_mute_and_solo(self):
        """THE BAND's M and S silence channels in the playing module: a part's echo with it, every other part for a
        solo, through a seek and a pause, and for the loaded song only."""
        p = self.p
        p.scan()
        p.play(1)
        self.pump(0.5)
        layout = p.metadata()["layout"]
        self.assertEqual(layout[12:], ["echo.melody"] * 2 + ["echo.harmony"] * 3 + ["echo.arp"] * 2)
        silent = lambda: [ch for ch in range(len(layout)) if p.module.channel_muted(ch)]   # noqa: E731
        self.assertEqual(silent(), [])
        p.set_band([0], [])                                   # the tune muted: its two echo returns go with it
        self.assertEqual(silent(), [0, 12, 13])
        p.set_band([0, 1], [])                                # one harmony voice of three: the harmony's echo still sounds
        self.assertEqual(silent(), [0, 1, 12, 13])
        p.set_band([1, 2, 3], [])                             # all three: now it does not, and the tune is back
        self.assertEqual(silent(), [1, 2, 3, 14, 15, 16])
        p.set_band([1, 2, 3], [4])                            # the bass alone: a solo wins over the mutes
        self.assertEqual(silent(), [ch for ch in range(19) if ch != 4])
        p.set_band([1, 2, 3], [4, 5])                         # a second solo adds its part, and its echo
        self.assertEqual(silent(), [ch for ch in range(19) if ch not in (4, 5, 17, 18)])
        self.assertEqual(p.band(), {"muted": [1, 2, 3], "soloed": [4, 5], "echoOff": False})
        p.seek(20.0); self.pump(0.3)
        p.pause(); self.pump(0.2)
        p.pause(); self.pump(0.3)
        self.assertEqual(silent(), [ch for ch in range(19) if ch not in (4, 5, 17, 18)])
        p.set_band([1, 2, 3], [])                             # the last solo off: back to what the mutes say
        self.assertEqual(silent(), [1, 2, 3, 14, 15, 16])
        p.play(0)                                             # another song: every channel heard, nothing kept
        self.pump(0.3)
        self.assertEqual(silent(), [])
        self.assertEqual(p.band(), {"muted": [], "soloed": [], "echoOff": False})

    def test_a_written_song_s_echo_goes_with_its_voice(self):
        """A written song's echo repeats are on channels after its voices, each sending voice's own: a part muted
        takes its own, a part soloed keeps its own, and the master volume's channel always plays. A song written
        before the message named them loses all its echo while a part is silenced."""
        from bitcomposer import written
        from bitcomposer.spc import convert
        out = written.compose_written(seed=5)
        song = convert.render(out["score"], os.path.join(self.music, "A new one.it"))
        with unittest.mock.patch.object(convert, "_channel_lines", lambda *_: []):
            convert.render(out["score"], os.path.join(self.music, "An old one.it"))
        echoes, channels = song["info"]["echo_channels"], song["info"]["channels"]
        voices, master = min(min(chs) for chs in echoes.values()), channels - 1   # the repeats begin where the voices end
        tune = max(echoes)                                    # the last sending voice: the melody
        p = self.p
        p.scan()
        silent = lambda: {ch for ch in range(channels) if p.module.channel_muted(ch)}   # noqa: E731
        p.play(p.playlist.index(os.path.join(self.music, "A new one.it")))
        self.pump(0.3)
        self.assertEqual(p.module.num_channels, channels)
        self.assertEqual(len(p.metadata()["layout"]), voices)
        p.set_band([0], [])
        self.assertEqual(silent(), {0, *echoes[0]})
        p.set_band([0], [tune])
        self.assertEqual(silent(), set(range(channels)) - {tune, *echoes[tune], master})
        self.assertFalse(p.band()["echoOff"])
        p.set_band([echoes[0][0], master], [channels + 3])   # only a part can be muted or soloed
        self.assertEqual(p.band(), {"muted": [], "soloed": [], "echoOff": False})
        self.assertEqual(silent(), set())
        p.play(p.playlist.index(os.path.join(self.music, "An old one.it")))
        self.pump(0.3)
        self.assertEqual(silent(), set())
        p.set_band([0], [])
        self.assertEqual(silent(), {0, *range(voices, master)})
        self.assertTrue(p.band()["echoOff"])
        p.set_band([], [tune])
        self.assertEqual(silent(), set(range(channels)) - {tune, master})
        p.set_band([], [])
        self.assertEqual(silent(), set())
        self.assertFalse(p.band()["echoOff"])

    def test_what_a_mute_silences(self):
        """engine.silenced on a written song's channels: the voices, each sending voice's echo repeats, the master
        volume's channel last."""
        layout = ["accompaniment", "bass", "melody"]
        echo_of = {3: 0, 4: 0, 5: 2, 6: 2}                    # channels 3-4 the accompaniment's repeats, 5-6 the tune's
        of = lambda muted, soloed, echo=echo_of, master=7: engine.silenced(layout, 8, set(muted), set(soloed), echo, master)   # noqa: E731
        self.assertEqual(of([], []), (set(), False))
        self.assertEqual(of([0], []), ({0, 3, 4}, False))     # a voice and its echo
        self.assertEqual(of([1], []), ({1}, False))           # a dry voice
        self.assertEqual(of([], [2]), ({0, 1, 3, 4}, False))  # the tune alone keeps its echo; the master is never silenced
        self.assertEqual(of([0, 1, 2], []), ({0, 1, 2, 3, 4, 5, 6}, False))
        self.assertEqual(of([2], [7, 9]), ({2, 5, 6}, False))  # a solo on no named channel is no solo
        # a file from before the echo channels line: whose echo is whose cannot be told, so all of it goes while a part is silenced
        self.assertEqual(of([], [], echo={}), (set(), False))
        self.assertEqual(of([1], [], echo={}), ({1, 3, 4, 5, 6}, True))
        self.assertEqual(of([], [2], echo={}), ({0, 1, 3, 4, 5, 6}, True))
        # a module with no layout names every channel: each is its own row, and the master still plays
        raw = [f"ch{i + 1}" for i in range(8)]
        self.assertEqual(engine.silenced(raw, 8, set(), {0}, {}, 7), ({1, 2, 3, 4, 5, 6}, False))
        self.assertEqual(engine.silenced(raw, 8, set(), {0}, echo_of, 7), ({1, 2, 5, 6}, False))   # and an echo it names follows its voice
        self.assertEqual(engine.silenced(raw, 8, {3, 7}, {4}, echo_of, 7), (set(), False))        # an echo's own row, or the master's, does nothing
        # the lines a converted or written module carries, counted from 1 there and from 0 here
        info = engine.parse_message("T\rlayout: accompaniment, bass, melody\rrows at 100 a second; 9 notes\recho channels: 1=4-5, 3=6-7\rmaster channel: 8\r")
        self.assertEqual(info["echo_of"], echo_of)
        self.assertEqual(info["master"], 7)
        self.assertEqual(info["lines"], ["T", "rows at 100 a second; 9 notes"])

    def test_what_the_deck_says_of_a_song(self):
        """engine.song_card: the facts beside the title and the details behind MORE, from each kind of message."""
        card = lambda message, title: engine.song_card(engine.parse_message(message)["lines"], title, engine.parse_message(message)["drew"])   # noqa: E731
        written = ("Winding Valley - E minor - 70 BPM - form A B C\rlayout: bass, melody\r"
                   "Written by bitComposer on its own sounds (seed 3; docs/IDIOM.md): the band, the figures, the tune and its\r"
                   "balance drawn from a vocabulary of counted habits, none of any song's notes.\r"
                   "performance: the theme returns with the band, the loop twice\rrows at 100 a second; 1286 notes\r"
                   "echo channels: 2=3-4\rmaster channel: 5")
        self.assertEqual(card(written, "Winding Valley"),
                         (["E minor", "70 BPM", "form A B C"],
                          ["Written by bitComposer on its own sounds (seed 3; docs/IDIOM.md)",       # less what every written song's message says
                           "the theme returns with the band, the loop twice", "rows at 100 a second; 1286 notes"]))
        self.assertEqual(card(written, "A title given since")[0], ["E minor", "70 BPM", "form A B C"])   # the tempo finds the facts, not the title
        classic = ("The Canyon of Tides\rG harmonic minor - 106 BPM\rchip - standard form\rsquare_lead / triangle_bass\r"
                   "seed 1 - bitcomposer 2.0.0\rdrew: sound=chip,form=standard\rlayout: melody,bass")
        self.assertEqual(card(classic, "The Canyon of Tides"),
                         (["G harmonic minor", "106 BPM", "standard form"],
                          ["chip - standard form", "square_lead / triangle_bass", "seed 1 - bitcomposer 2.0.0"]))
        converted = "Terra - Final Fantasy VI - Nobuo Uematsu\rConverted from an SPC snapshot by bitComposer\rrows on the driver's clock, 62.50 Hz"
        self.assertEqual(card(converted, "Terra"),
                         (["Final Fantasy VI", "Nobuo Uematsu"], ["Converted from an SPC snapshot by bitComposer", "rows on the driver's clock, 62.50 Hz"]))
        other = "\r".join(f"line {i}" for i in range(20))            # any other module: no facts, the message's first lines
        self.assertEqual(card(other, "Some Module"), ([], [f"line {i}" for i in range(engine.DETAIL_LINES)]))
        self.assertEqual(card("", "Untitled"), ([], []))

    def test_message_parsing_and_header_write(self):
        info = engine.parse_message("Title\r\nC major - 120 BPM\r\nvoices: melody=a,harmony=b\r\ndrew: sound=chip,form=aaba\r\nlayout: melody,harmony,echo.melody\r\n")
        self.assertEqual(info["layout"], ["melody", "harmony", "echo.melody"])
        self.assertEqual(info["voices"]["harmony"], "b")
        self.assertEqual(info["drew"]["form"], "aaba")
        self.assertEqual(info["lines"], ["Title", "C major - 120 BPM"])
        path = os.path.join(self.music, "Kept.it")
        engine.write_channel_volumes(path, [1, 2, 3])
        with open(path, "rb") as fh:
            fh.seek(0x80)
            self.assertEqual(fh.read(3), bytes([1, 2, 3]))

    def test_a_music_folder_that_cannot_be_made_has_another_stand_in(self):
        """A saved music folder that cannot be made (a drive not plugged in) stopped the player from starting. The
        default folder stands in for it, or failing that a temporary one, and says so; the saved setting stays, and a
        scan once the folder can be made goes back to it."""
        import json
        import shutil
        from pathlib import Path
        env = unittest.mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("BITCOMPOSER_MUSIC_DIR", None)                  # which would win over the saved folder
        blocker = os.path.join(self.tmp.name, "unplugged")             # a file where the folder's parent should be:
        open(blocker, "w").close()                                     # mkdir fails as on a drive that is not there
        chosen = Path(blocker) / "Music"
        default = Path(self.tmp.name) / "default"
        os.makedirs(os.path.dirname(engine.state_file()), exist_ok=True)
        with open(engine.state_file(), "w") as fh:
            json.dump({"music_dir": str(chosen)}, fh)
        said = []
        self.addCleanup(shutil.rmtree, self.tmp.name, True)            # last: the shutdowns save into it after tearDown
        with unittest.mock.patch.object(engine, "default_music_dir", lambda: default):
            p = engine.Player(schedule=self.q.put, output_kind="null")
            p.on_log = said.append
            self.addCleanup(p.shutdown)
            p.scan()                                                   # raised NotADirectoryError
            self.assertEqual(p.music_dir, default)
            self.assertTrue(default.is_dir())
            self.assertEqual(p.chosen_dir, chosen)
            self.assertEqual(len(said), 1)
            self.assertIn(f"cannot reach {chosen}", said[0])
            self.assertIn(f"using {default}", said[0])
            p.scan()                                                   # said once, not at every scan
            self.assertEqual(len(said), 1)
            p.persist()
            with open(engine.state_file()) as fh:
                self.assertEqual(json.load(fh)["music_dir"], str(chosen))   # the setting is not overwritten
        # the default unreachable too: a temporary folder, the same one at every scan
        with unittest.mock.patch.object(engine, "default_music_dir", lambda: Path(blocker) / "Default"):
            q = engine.Player(schedule=self.q.put, output_kind="null")
            q.on_log = said.append
            self.addCleanup(q.shutdown)
            q.scan()
            spare = q.music_dir
            self.addCleanup(lambda: os.path.isdir(spare) and os.rmdir(spare))
            self.assertTrue(spare.is_dir())
            self.assertTrue(str(spare).startswith(tempfile.gettempdir()))
            q.scan()
            self.assertEqual(q.music_dir, spare)
        # the drive back: the next scan uses the chosen folder again
        os.remove(blocker)
        p.scan()
        self.assertEqual(p.music_dir, chosen)
        self.assertTrue(chosen.is_dir())
        self.assertIn(f"{chosen} is back", said[-1])

    class Instant:
        """An output that takes whatever it is given at once, as a pipe does until it is full, and says when."""
        latency = 0.15

        def __init__(self):
            self.frames, self.first, self.last = 0, None, None

        def open(self): pass
        def close(self): pass

        def write(self, data):
            self.last = time.monotonic()
            self.first = self.first or self.last
            self.frames += len(data) // (engine.CHANNELS * 2)
            return True

    def test_the_position_and_a_pause_are_where_the_sound_is(self):
        """An output takes audio far faster than it plays it, and the decoder ran as far ahead as it was let: the position
        shown, the meters and the place a pause came back to were half a second past the sound. The decoder is held a
        quarter second ahead, and that is taken off."""
        from bitcomposer.player import audio
        p, out = self.p, self.Instant()
        p.scan()
        with unittest.mock.patch.object(engine, "make_output", lambda rate, kind: out):
            p.play(0)
            self.pump(1.5)
            gone = time.monotonic() - out.first
            with p._lock:
                rendered = p.module.position
            shown = p.position()
            p.pause()
        self.assertLess(rendered - gone, audio.LAG - out.latency + 0.15)           # held to real time: it had run the whole song ahead
        self.assertGreater(rendered - gone, -0.1)
        self.assertLess(abs(shown - (gone - out.latency)), 0.15)                  # the position is the sound's
        self.assertLess(abs(p._pause_position - (gone - out.latency)), 0.2)       # and a pause comes back to where it was heard
        self.assertLess(p._pause_position, rendered)

    def test_stop_then_play_goes_on_from_where_the_sound_stopped(self):
        """STOP keeps the song loaded and PLAY goes on with it. The module was left where the decoder had got to, its
        lead (audio.LAG) ahead of the sound, so PLAY skipped that much (0.22 s measured on Windows); a stop after a pause
        skipped what the pause had taken off. It is put back to the place heard, as a pause is."""
        p, out = self.p, self.Instant()
        p.scan()
        # Where STOP puts the module back to is read off its seek: libopenmpt lands a seek at a row, up to a row (0.13 s
        # in these songs) after the time asked, as it does for a pause's.
        with unittest.mock.patch.object(engine, "make_output", lambda rate, kind: out):
            p.play(0)
            self.pump(1.5)
            gone = time.monotonic() - out.first
            with p._lock:
                rendered = p.module.position
            with unittest.mock.patch.object(p.module, "seek", wraps=p.module.seek) as seek:
                p.stop()
            self.assertEqual(p.status, "Stopped")
            self.assertEqual(seek.call_count, 1)
            heard = seek.call_args[0][0]
            self.assertLess(abs(heard - (gone - out.latency)), 0.15)      # where the sound stopped
            self.assertGreater(rendered - heard, out.latency)             # not where the decoder had got to, a lead ahead
            p.play()
            self.assertEqual(p.status, "Playing")
            self.pump(0.5)
            p.pause()
            paused = p._pause_position
            with unittest.mock.patch.object(p.module, "seek", wraps=p.module.seek) as seek:
                p.stop()                                                  # STOP while paused: PLAY goes on from the pause
                p.stop()                                                  # and a second STOP moves nothing
            self.assertEqual([c[0][0] for c in seek.call_args_list], [paused])

    def test_a_refresh_keeps_the_playing_mark_on_its_file(self):
        """REFRESH kept the playing song's place in the list as a number while the list changed under it: with the
        song's folder gone, the song now at that place was marked as playing. The mark follows the file, and with the
        file gone from the list no song is marked."""
        import shutil
        p = self.p
        game = os.path.join(self.music, "game")
        os.makedirs(game)
        compose_and_save(os.path.join(game, "Away.it"), seed=5, sound="chip")
        for name, at in (("Kept.it", 100), ("Fresh (auto).it", 200), ("game/Away.it", 300)):
            os.utime(os.path.join(self.music, name), (at, at))
        p.scan()
        self.assertEqual([os.path.basename(f) for f in p.playlist], ["Away.it", "Fresh (auto).it", "Kept.it"])
        p.play(2)                                                      # Kept.it
        compose_and_save(os.path.join(self.music, "Newer.it"), seed=6, sound="chip")   # a song lands at the top
        p.scan()
        self.assertEqual(os.path.basename(p.playlist[p.current_index]), "Kept.it")
        p.play(p.playlist.index(os.path.join(game, "Away.it")))
        shutil.rmtree(game)                                            # its folder gone, the song still playing from memory
        p.scan()
        self.assertEqual([os.path.basename(f) for f in p.playlist], ["Newer.it", "Fresh (auto).it", "Kept.it"])
        self.assertEqual(p.current_index, -1)                          # was 1: Fresh (auto).it marked as playing
        self.assertEqual(p.status, "Playing")
        p.next()                                                       # NEXT from a song not listed: the first
        self.assertEqual(os.path.basename(p.module.filepath), "Newer.it")

    def test_keep_on_a_song_gone_from_the_folder_says_why(self):
        """KEEP on a song deleted since the folder was read (it can still be playing) said only "nothing to keep",
        over the rename's error. The engine says what went wrong, in words, and keeps it as the last error."""
        p, said = self.p, []
        p.on_log = said.append
        p.scan()
        self.assertTrue(p.is_autogen(p.playlist[0]))
        os.remove(p.playlist[0])
        self.assertEqual(p.keep_track(0), "")
        self.assertEqual(p.last_error, "cannot keep Fresh (auto).it: it is not in the folder any more")
        self.assertEqual(said, [f"[KEEP] {p.last_error}"])

    def test_a_songs_end_is_heard_before_the_next_song_takes_the_output(self):
        """The song's end was announced when its last buffer was written, a half second before that buffer sounded, and
        the next song closed the output on it: every song lost its last notes."""
        p, out, ended = self.p, self.Instant(), []
        p.scan()
        p._load(0)
        length = p.module.duration
        on_end = p._on_track_ended
        p._on_track_ended = lambda stop: (ended.append(time.monotonic()), on_end(stop))
        with unittest.mock.patch.object(engine, "make_output", lambda rate, kind: out):
            p.seek(length - 0.6)
            p.play()
            self.assertTrue(self.pump(5.0, until=lambda: ended))
            p.stop()
        written = out.frames / engine.SAMPLE_RATE
        self.assertGreater(written, 0.3)
        self.assertGreaterEqual(ended[0] - out.first, written + out.latency - 0.02)   # not before everything written has sounded
        self.assertLess(ended[0] - out.first, written + out.latency + 0.5)

    def test_an_output_that_fails_stops_playback_and_says_so(self):
        """An output that stops taking audio (no sound server, a device unplugged) was taken for the song's end: the
        player stepped on through the songs, an output opened for each, hundreds a second, and said nothing."""
        p, opened, said = self.p, [], []
        p.on_log = said.append

        class Dead:
            command = "paplay"
            def open(self): opened.append(self)
            def close(self): pass
            def write(self, data): return False

        p.scan()
        with unittest.mock.patch.object(engine, "make_output", lambda rate, kind: Dead()):
            p.play(1)
            self.pump(1.0)
        self.assertEqual(len(opened), 1)
        self.assertEqual(p.status, "Stopped")
        self.assertEqual(p.current_index, 1)                           # the song it was playing, not one stepped on to
        self.assertIn("the sound output stopped working (paplay)", p.last_error)
        self.assertEqual(said, [f"[AUDIO] {p.last_error}"])

    def test_a_windows_output_that_stops_taking_audio_stops_playback_and_says_so(self):
        """waveOut's write gives up on a buffer the device never gives back (audio.WaveOutOutput.STALL_WAITS) and returns
        False, which is the engine's "the sound output stopped working": "Playing" stayed on with the time frozen. And the
        window's thread makes no call to the device at all: its close went to the device after the stall, which blocks
        until the audio engine takes audio again, and the window hung; its open did the same for a PLAY pressed during
        one. winmm is WaveOutStall's stand-in, whose reset blocks, and the limit is cut to a few polls to keep the test
        short."""
        import threading
        from bitcomposer.player import audio
        p, said, w = self.p, [], WaveOutStall.Stuck()
        p.on_log = said.append
        out = WaveOutTimer.output(self, w)
        p.scan()
        try:
            with unittest.mock.patch.object(engine, "make_output", lambda rate, kind: out), \
                    unittest.mock.patch.object(audio.WaveOutOutput, "STALL_WAITS", 5):
                p.play(1)
                self.assertTrue(self.pump(3.0, until=lambda: p.status == "Stopped"))
            self.assertEqual(p.current_index, 1)
            self.assertEqual(p.last_error, "the sound output stopped working; playback stopped")
            self.assertEqual(said, [f"[AUDIO] {p.last_error}"])
            self.assertEqual(out.headers, [])                            # closed
            here = threading.get_ident()                                 # the window's thread, in this test
            self.assertEqual(sorted({name for name, thread in w.calls if thread == here}), [])
            self.assertEqual(len(w.made("waveOutOpen")), 1)
            self.assertFalse(w.go.is_set())
        finally:
            w.go.set()

    class Opening:
        """An output whose open() blocks until `go` is set, as waveOutOpen does while Windows' audio engine is stalled,
        and then opens, or raises `fails`. It says what was done to it."""
        latency = 0.0

        def __init__(self, fails=None):
            import threading
            self.go, self.fails = threading.Event(), fails
            self.opened, self.closed, self.frames = threading.Event(), threading.Event(), 0

        def open(self):
            self.go.wait(10)
            if self.fails:
                raise self.fails
            self.opened.set()

        def write(self, data):
            self.frames += len(data) // (engine.CHANNELS * 2)
            time.sleep(len(data) / (engine.SAMPLE_RATE * engine.CHANNELS * 2))
            return True

        def close(self):
            self.closed.set()

    def test_play_does_not_wait_for_an_output_slow_to_open(self):
        """PLAY opened the output on the window's thread, and waveOutOpen blocks for as long as the audio engine is
        stalled: the window hung, 8.95 s measured. The decode thread opens it: PLAY returns at once with the player
        "Playing" and no sound yet, STOP, PAUSE or another PLAY during the open answer at once too, and an output opened
        after its decoder was stopped is closed by that decoder, never written to."""
        p = self.p
        p.scan()
        outs = []

        def make(rate, kind):
            outs.append(self.Opening())
            return outs[-1]
        p._load(1)                                                     # its level measured first, once, as a first load does
        with unittest.mock.patch.object(engine, "make_output", make):
            began = time.monotonic()
            p.play()
            self.assertLess(time.monotonic() - began, 0.5)             # the open is held for up to 10 s
            self.assertEqual((p.status, p.opening), ("Playing", True))
            self.pump(0.3)
            self.assertEqual((p.status, p.opening, p.position()), ("Playing", True, 0.0))   # no sound, the time still
            began = time.monotonic()
            p.stop()                                                   # STOP during the open
            self.assertLess(time.monotonic() - began, 0.5)
            self.assertEqual((p.status, p.opening), ("Stopped", False))
            outs[0].go.set()                                           # the device answers after all
            self.assertTrue(outs[0].closed.wait(2))                    # closed by its own decoder
            self.assertEqual(outs[0].frames, 0)
            p.play(1)                                                  # PLAY, and PLAY again, during the open
            began = time.monotonic()
            p.play(1)
            self.assertLess(time.monotonic() - began, 0.5)
            outs[1].go.set()
            outs[2].go.set()
            self.assertTrue(outs[1].closed.wait(2))
            self.assertTrue(self.pump(2, lambda: outs[2].frames > 0 and not p.opening))
            self.assertEqual(outs[1].frames, 0)
            self.assertEqual(p.status, "Playing")
            p.pause()                                                  # PAUSE, and PLAY from it: its open is held
            p.pause()
            self.assertEqual((p.status, p.opening), ("Playing", True))
            p.pause()                                                  # PAUSE during that open
            self.assertEqual(p.status, "Paused")
            outs[3].go.set()
            self.assertTrue(outs[3].closed.wait(2))
            self.assertEqual(outs[3].frames, 0)
            p.pause()                                                  # and PLAY from the pause plays
            outs[4].go.set()
            self.assertTrue(self.pump(2, lambda: outs[4].frames > 0 and not p.opening))   # the open's word is the window's
            self.assertEqual((p.status, p.opening), ("Playing", False))                   # thread's: frames can come first
            p.stop()
        self.assertEqual(p.last_error, "")

    def test_an_output_that_cannot_open_is_said_once_play_has_returned(self):
        """The open's refusal comes from the decode thread now, after PLAY has returned: said as before (the last
        error, the log line the footer shows) and the player stopped, the song still loaded; a refusal after STOP is
        not said; an open that fails in another way is said in words, never a thread that dies with "Playing" on."""
        from bitcomposer.player.audio import OutputUnavailable
        p, said = self.p, []
        p.on_log = said.append
        p.scan()
        out = self.Opening(OutputUnavailable("no sound device (2)"))
        with unittest.mock.patch.object(engine, "make_output", lambda rate, kind: out):
            p.play(1)
            self.assertEqual(p.status, "Playing")
            out.go.set()
            self.assertTrue(self.pump(2, lambda: p.status == "Stopped"))
        self.assertEqual((p.last_error, said, p.current_index, p.opening), ("no sound device (2)", ["[AUDIO] no sound device (2)"], 1, False))
        self.assertFalse(out.closed.is_set())                          # never opened: nothing to close
        said.clear()
        p.last_error = ""
        out = self.Opening(OutputUnavailable("no sound device (2)"))
        with unittest.mock.patch.object(engine, "make_output", lambda rate, kind: out):
            p.play(1)
            p.stop()
            out.go.set()
            self.pump(0.3)
        self.assertEqual((p.status, p.last_error, said), ("Stopped", "", []))
        out = self.Opening(FileNotFoundError(2, "No such file or directory", "paplay"))
        out.go.set()
        with unittest.mock.patch.object(engine, "make_output", lambda rate, kind: out):
            p.play(1)
            self.assertTrue(self.pump(2, lambda: p.status == "Stopped"))
        self.assertEqual(said, ["[AUDIO] No such file or directory: paplay"])

    def test_after_a_stall_play_goes_on_from_where_the_device_stopped(self):
        """The quarter second queued in a stalled device was counted as heard, and PLAY after the stall went on about
        0.3 s past where the sound had stopped (0.31 to 0.34 s measured on Windows), after the write gave up and after a
        STOP during the stall alike. The place heard is what the device says it played (waveOutGetPosition): the song is
        put back to it. winmm is WaveOutStall's stand-in, which says it played a tenth of a second; the song starts at
        its beginning, where libopenmpt's position is the frames rendered."""
        from bitcomposer.player import audio
        p = self.p
        p.scan()
        for gives_up in (True, False):
            w = WaveOutStall.Stuck()
            w.played = 4800
            out = WaveOutTimer.output(self, w)
            try:
                with unittest.mock.patch.object(engine, "make_output", lambda rate, kind: out), \
                        unittest.mock.patch.object(audio.WaveOutOutput, "STALL_WAITS", 5 if gives_up else 100000):
                    p.stop()
                    p._load(1)
                    with unittest.mock.patch.object(p.module, "seek", wraps=p.module.seek) as seek:
                        p.play()
                        if gives_up:                                   # the write gives up: "the sound output stopped working"
                            self.assertTrue(self.pump(3.0, until=lambda: p.status == "Stopped"))
                        else:                                          # STOP while the write still waits for the device
                            self.assertTrue(self.pump(3.0, until=lambda: p._pacer.untaken and len(out.headers) == audio.WaveOutOutput.BUFFERS))
                            time.sleep(0.1)
                            p.stop()
                self.assertEqual(seek.call_count, 1)
                self.assertAlmostEqual(seek.call_args[0][0], 4800 / engine.SAMPLE_RATE, places=3)   # was 0.3 s past it
                self.assertEqual(len(w.made("waveOutGetPosition")), 1)
            finally:
                w.go.set()

        class Fails(self.Instant):                                     # an output that cannot say what it played
            def write(self, data):
                return self.frames < 6 * 2048 and super().write(data)
        out = Fails()
        with unittest.mock.patch.object(engine, "make_output", lambda rate, kind: out):
            p.play(1)
            self.assertTrue(self.pump(3.0, until=lambda: p.status == "Stopped"))
        self.assertIsNone(p._pacer.stall)                              # as before: the clock's lag

    def test_a_stop_joins_the_decode_thread_before_closing_its_output(self):
        """Stop, pause, seek and next stop the decode thread first and then close its output: closed under the
        running thread, the output met a write after it was closed (an AttributeError on Linux; on Windows waveOut
        freed buffers the driver still held). A write the output never finishes does not hang the stop."""
        import threading
        p, wrong = self.p, []

        class Watched:
            def __init__(self):
                self.writing, self.closed = False, False
            def open(self): pass
            def write(self, data):
                if self.closed:
                    wrong.append("a write after the close")
                self.writing = True
                time.sleep(len(data) / (engine.SAMPLE_RATE * engine.CHANNELS * 2))   # a device's pace
                self.writing = False
                return True
            def close(self):
                if self.writing:
                    wrong.append("closed in the middle of a write")
                self.closed = True

        p.scan()
        with unittest.mock.patch.object(engine, "make_output", lambda rate, kind: Watched()):
            for act in (p.stop, p.pause, lambda: p.seek(10.0), p.next) * 2:
                p.play(1)
                time.sleep(0.12)
                act()
            p.stop()
        self.assertEqual(wrong, [])

        class Stuck:                                                   # paplay stalled: a write that returns once it is killed
            def __init__(self):
                self.killed = threading.Event()
            def open(self): pass
            def write(self, data):
                self.killed.wait(10)
                return False
            def close(self):
                self.killed.set()

        class Hung(Stuck):                                             # and one that never returns at all
            def close(self): pass

        for kind in (Stuck, Hung):
            out = kind()
            with unittest.mock.patch.object(engine, "make_output", lambda rate, k: out), \
                    unittest.mock.patch.object(engine, "DECODE_JOIN", 0.1):
                p.play(1)
                time.sleep(0.1)
                thread, began = p._decode_thread, time.monotonic()
                p.stop()
                self.assertLess(time.monotonic() - began, 1.0)        # two joins of 0.1 s at most, never a hang
                self.assertEqual(p.status, "Stopped")
                if kind is Stuck:
                    self.assertFalse(thread.is_alive())                # the close ended the write
            out.killed.set()

    def test_a_song_gone_from_the_folder_is_skipped(self):
        """A song deleted after the scan stopped playback, with no message (Module() raised FileNotFoundError and
        nothing caught it). It is skipped with a message, as the next song after one that ended and as one picked."""
        from bitcomposer.player.openmpt import Module
        p, said = self.p, []
        p.on_log = said.append
        gone = os.path.join(self.music, "Gone.it")
        compose_and_save(gone, seed=5, sound="chip")
        for name, at in (("Kept.it", 100), ("Fresh (auto).it", 200), ("Gone.it", 300)):
            os.utime(os.path.join(self.music, name), (at, at))
        p.scan()
        self.assertEqual([os.path.basename(f) for f in p.playlist], ["Gone.it", "Fresh (auto).it", "Kept.it"])
        os.remove(gone)
        # the last song ends, and the next, the first, is gone: the one after it plays
        p.play(2)
        end = Module(p.playlist[2])
        length = end.duration
        end.destroy()
        p.seek(length - 0.3)
        self.assertTrue(self.pump(10, lambda: p.current_index == 1 and p.status == "Playing"))
        self.assertIn("[PLAYLIST] Gone.it is not in the folder any more: skipped", said)
        # picked from the list: skipped to the next song along, which plays
        said.clear()
        p.play(0)
        self.assertEqual((p.status, p.current_index), ("Playing", 1))
        self.assertEqual(said, ["[PLAYLIST] Gone.it is not in the folder any more: skipped"])
        # every song gone: nothing plays, and the song that was loaded stays loaded
        p.stop()
        for f in p.playlist[1:]:
            os.remove(f)
        p.next()
        p.play(0)
        self.assertEqual(p.status, "Stopped")
        self.assertEqual(p.current_index, 1)


class SettingsFolder(unittest.TestCase):
    def test_an_empty_config_home_is_an_unset_one(self):
        """XDG_CONFIG_HOME set to nothing is unset (the XDG spec), and so is an empty APPDATA: read as a path, it put
        the settings under whatever folder the player started in."""
        from pathlib import Path
        from unittest import mock
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": ""}), mock.patch.object(sys, "platform", "linux"):
            self.assertEqual(engine.state_file(), Path.home() / ".config" / "bitcomposer" / "player.json")
        with mock.patch.dict(os.environ, {"APPDATA": ""}), mock.patch.object(sys, "platform", "win32"):
            self.assertEqual(engine.state_file(), Path.home() / "bitComposer" / "player.json")
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": os.path.join(os.sep, "cfg")}), mock.patch.object(sys, "platform", "linux"):
            self.assertEqual(engine.state_file(), Path(os.sep, "cfg", "bitcomposer", "player.json"))

    def test_the_default_music_folder_on_windows_is_the_one_windows_knows(self):
        """On Windows the default music folder is in the Music folder Windows knows (SHGetKnownFolderPath), wherever the
        user put it, on another drive or in OneDrive, which the home folder's Music missed. Where Windows does not say,
        it is the home folder's, as before. shell32 and ole32 are stand-ins, so this runs anywhere."""
        import ctypes
        import types
        from pathlib import Path
        from unittest import mock

        class Shell32:
            def __init__(self, path):
                self.rc, self.asked, self.text = 0, [], ctypes.create_unicode_buffer(path)

            def SHGetKnownFolderPath(self, guid, flags, token, found):
                self.asked.append((bytes(guid._obj), flags, token))
                found._obj.value = ctypes.addressof(self.text)           # the string Windows gives, for the caller to free
                return self.rc

        class Ole32:
            def __init__(self):
                self.freed = []

            def CoTaskMemFree(self, pointer):
                self.freed.append(pointer.value)

        # FOLDERID_Music, {4BD8D571-6D19-48D3-BE97-422220080E43}, as a GUID lies in memory: the first three fields little-endian.
        music_id = bytes.fromhex("71D5D84B" "196D" "D348" "BE97422220080E43")
        with tempfile.TemporaryDirectory() as t:
            moved, home = Path(t, "OneDrive", "Music"), Path(t, "home")
            moved.mkdir(parents=True)
            (home / "Music").mkdir(parents=True)
            env = {k: v for k, v in os.environ.items() if k != "BITCOMPOSER_MUSIC_DIR"}
            env["HOME"] = str(home)
            shell32, ole32 = Shell32(str(moved)), Ole32()
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sys, "platform", "win32"), \
                    mock.patch.object(ctypes, "windll", types.SimpleNamespace(shell32=shell32, ole32=ole32), create=True):
                self.assertEqual(engine.default_music_dir(), moved / "bitComposer")
                self.assertEqual(shell32.asked, [(music_id, 0, None)])
                self.assertEqual(ole32.freed, [ctypes.addressof(shell32.text)])
                shell32.rc = -2147467259                                  # E_FAIL: the home folder's, and the string still freed
                self.assertEqual(engine.default_music_dir(), home / "Music" / "bitComposer")
                self.assertEqual(len(ole32.freed), 2)
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sys, "platform", "win32"), \
                    mock.patch.object(ctypes, "windll", types.SimpleNamespace(), create=True):     # no shell32 to ask
                self.assertEqual(engine.default_music_dir(), home / "Music" / "bitComposer")


class UpdateCheck(unittest.TestCase):
    def test_versions_and_release_choice(self):
        import json
        from bitcomposer.player import update as u
        self.assertLess(u.parse_version("1.0.0rc2"), u.parse_version("1.0.0"))
        self.assertLess(u.parse_version("1.0.0rc1"), u.parse_version("1.0.0rc2"))
        self.assertLess(u.parse_version("1.0.0"), u.parse_version("1.0.1"))
        self.assertEqual(u.parse_version("garbage"), ())
        rels = [{"tag_name": "v1.0.0rc3", "prerelease": True, "html_url": "p",
                 "assets": [{"name": "bitComposer-setup.exe", "browser_download_url": "u"}]},
                {"tag_name": "v0.9.1", "prerelease": False, "html_url": "q", "assets": []}]
        fetch = lambda url: json.dumps(rels).encode()
        # a candidate player sees the next candidate; a release player does not
        self.assertEqual(u.newer_release("1.0.0rc2", fetch)["version"], "1.0.0rc3")
        self.assertEqual(u.newer_release("1.0.0rc2", fetch)["installer"], "u")
        self.assertIsNone(u.newer_release("0.9.1", fetch))
        # ... unless it asks for candidates too (SET > CANDIDATES)
        self.assertEqual(u.newer_release("0.9.1", fetch, prereleases=True)["version"], "1.0.0rc3")
        rels.append({"tag_name": "v1.0.0", "prerelease": False, "html_url": "r", "assets": []})
        self.assertEqual(u.newer_release("0.9.1", fetch)["version"], "1.0.0")
        self.assertEqual(u.newer_release("0.9.1", fetch, prereleases=True)["version"], "1.0.0")   # the newest wins
        self.assertEqual(u.newer_release("1.0.0rc2", fetch)["version"], "1.0.0")
        self.assertIsNone(u.newer_release("1.0.0", fetch))
        # a dead network is no update, not an error
        self.assertIsNone(u.newer_release("1.0.0", lambda url: (_ for _ in ()).throw(OSError("offline"))))
        self.assertIn(u.install_kind(), ("frozen", "portable", "pipx", "other"))

    def test_pipx_is_told_by_its_metadata_file(self):
        """pipx's venv python links to the system one, so the interpreter's
        path says nothing; the venv's pipx_metadata.json does."""
        from unittest import mock
        from bitcomposer.player import update as u
        with tempfile.TemporaryDirectory() as venv:
            with mock.patch.object(sys, "prefix", venv):
                self.assertEqual(u.install_kind(), "other")
                open(os.path.join(venv, "pipx_metadata.json"), "w").close()
                self.assertEqual(u.install_kind(), "pipx")

    def test_pipx_update_streams_its_output(self):
        """The update screen gets pipx's lines as they come, cleaned of its
        debug prefixes, and a failure says so instead of vanishing."""
        from unittest import mock
        from bitcomposer.player import update as u
        with tempfile.TemporaryDirectory() as t:
            def fake_pipx(code):
                f = os.path.join(t, f"pipx{code}")
                with open(f, "w") as fh:
                    fh.write("#!/bin/sh\necho 'pipx >(install_package:247): Installing bitcomposer from spec x'\n"
                             "echo 'installing bitcomposer...'\necho 'done! \u2728'\nexit %d\n" % code)
                os.chmod(f, 0o755)
                return [f]
            rel = {"version": "9.9.9", "tag": "v9.9.9", "page": "p"}
            for code, expect in ((0, True), (1, False)):
                lines = []
                with mock.patch.object(u, "install_kind", lambda: "pipx"), \
                        mock.patch.object(u, "emulator_installed", lambda: False), \
                        mock.patch.object(u, "pipx_command", lambda c=code: fake_pipx(c)):
                    self.assertEqual(u.apply_update(rel, lambda text, prog: lines.append(text)), expect)
                self.assertEqual(lines[0], "$ pipx install --force bitcomposer==9.9.9")
                self.assertIn("Installing bitcomposer from spec x", lines)          # the prefix gone
                self.assertIn("done!", lines)                                       # the pictograph gone
                self.assertTrue(lines[-1].startswith("updated to" if expect else "pipx exited with 1"))

    def test_pipx_update_asks_again_past_a_stale_index(self):
        """pip's saved copy of PyPI's version list can predate the release
        the player saw on GitHub: the update asks once more without pip's
        cache, and says PyPI is behind when it still has no such version."""
        from unittest import mock
        from bitcomposer.player import update as u
        with tempfile.TemporaryDirectory() as t:
            def fake_pipx(listed_without_cache):
                f = os.path.join(t, f"pipx-{listed_without_cache}")
                with open(f, "w") as fh:
                    fh.write("#!/bin/sh\n"
                             f"if [ -n \"$PIP_NO_CACHE_DIR\" ] && [ {int(listed_without_cache)} = 1 ]; then echo 'done!'; exit 0; fi\n"
                             "echo '    ERROR: Could not find a version that satisfies the requirement bitcomposer==9.9.9 (from versions: 9.9.8)'\n"
                             "echo '    ERROR: No matching distribution found for bitcomposer==9.9.9'\nexit 1\n")
                os.chmod(f, 0o755)
                return [f]
            rel = {"version": "9.9.9", "tag": "v9.9.9", "page": "p"}
            for listed, expect in ((True, True), (False, False)):
                lines = []
                with mock.patch.object(u, "install_kind", lambda: "pipx"), \
                        mock.patch.object(u, "emulator_installed", lambda: False), \
                        mock.patch.object(u, "pipx_command", lambda l=listed: fake_pipx(l)):
                    self.assertEqual(u.apply_update(rel, lambda text, prog: lines.append(text)), expect)
                self.assertIn("$ PIP_NO_CACHE_DIR=1 pipx install --force bitcomposer==9.9.9", lines)
                if expect:
                    self.assertTrue(lines[-1].startswith("updated to 9.9.9"))
                else:
                    self.assertTrue(any(l.startswith("PyPI does not list 9.9.9 yet") for l in lines))
                    self.assertTrue(lines[-1].startswith("pipx exited with 1"))
            # any other failure is not retried
            lines = []
            with mock.patch.object(u, "install_kind", lambda: "pipx"), \
                    mock.patch.object(u, "emulator_installed", lambda: False), \
                    mock.patch.object(u, "pipx_command", lambda: ["false"]):
                self.assertFalse(u.apply_update(rel, lambda text, prog: lines.append(text)))
            self.assertFalse(any("PIP_NO_CACHE_DIR" in l for l in lines))

    def test_pipx_update_carries_the_emulator(self):
        """With the emulator installed, UPDATE asks for the import extra: pip
        then moves the emulator to what the release asks for, and pipx
        remembers the extra for a reinstall. Without it, the plain package,
        so a player without the emulator never tries to build one."""
        import re
        from importlib import metadata
        from unittest import mock
        from bitcomposer.player import update as u
        with mock.patch.object(u, "emulator_installed", lambda: True):
            self.assertEqual(u.update_spec("9.9.9"), "bitcomposer[import]==9.9.9")
        with mock.patch.object(u, "emulator_installed", lambda: False):
            self.assertEqual(u.update_spec("9.9.9"), "bitcomposer==9.9.9")
        # the extra is the one pyproject.toml declares
        with open(os.path.join(os.path.dirname(__file__), "..", "pyproject.toml")) as fh:
            pyproject = fh.read()
        self.assertIsNotNone(re.search(rf"^{u.EXTRA} = \[\"{u.EMULATOR}", pyproject, re.M), "the updater's extra is not in pyproject.toml")
        # "installed" is the package's presence, whatever its version: an
        # emulator older than the release needs is the one that must move
        with mock.patch.object(metadata, "distribution", lambda name: object()):
            self.assertTrue(u.emulator_installed())
        with mock.patch.object(metadata, "distribution", mock.Mock(side_effect=metadata.PackageNotFoundError)):
            self.assertFalse(u.emulator_installed())
        # and the spec with the extra is what pipx is given
        with tempfile.TemporaryDirectory() as t:
            f = os.path.join(t, "pipx")
            with open(f, "w") as fh:
                fh.write("#!/bin/sh\necho \"args: $*\"\nexit 0\n")
            os.chmod(f, 0o755)
            rel = {"version": "9.9.9", "tag": "v9.9.9", "page": "p"}
            lines = []
            with mock.patch.object(u, "install_kind", lambda: "pipx"), \
                    mock.patch.object(u, "emulator_installed", lambda: True), \
                    mock.patch.object(u, "pipx_command", lambda: [f]):
                self.assertTrue(u.apply_update(rel, lambda text, prog: lines.append(text)))
            self.assertEqual(lines[0], "$ pipx install --force bitcomposer[import]==9.9.9")
            self.assertIn("args: install --force --verbose bitcomposer[import]==9.9.9", lines)

    def test_the_extra_asks_for_the_emulator_the_code_calls(self):
        """The import extra's floor is the version emulate.py calls
        (NEEDS): a release that needs a newer emulator and forgot to ask
        pip for it would leave IMPORT greyed out after UPDATE."""
        import re
        from bitcomposer.spc import emulate
        with open(os.path.join(os.path.dirname(__file__), "..", "pyproject.toml")) as fh:
            m = re.search(r'^import = \["bitcomposer-emu>=([0-9.]+),<([0-9.]+)"\]', fh.read(), re.M)
        self.assertIsNotNone(m, "pyproject.toml's import extra is not the emulator with a floor and a cap")
        self.assertEqual(tuple(int(x) for x in m.group(1).split(".")), emulate.NEEDS)
        cap = tuple(int(x) for x in m.group(2).split("."))
        self.assertGreater(cap, emulate.NEEDS)

    def test_try_update_offers_a_local_installer(self):
        """--try-update: the UPDATE button for a setup.exe on this machine,
        so the update path runs without a published release."""
        from bitcomposer.player import update as u
        with tempfile.TemporaryDirectory() as t:
            setup = os.path.join(t, "bitComposer-setup.exe")
            with open(setup, "wb") as fh:
                fh.write(b"MZ")
            rel = u.local_release(setup, "1.0.0rc2")
            self.assertEqual(rel["version"], "1.0.0rc2 (test)")
            import urllib.request
            got = os.path.join(t, "copy.exe")
            urllib.request.urlretrieve(rel["installer"], got)          # what apply_update does with it
            with open(got, "rb") as fh:
                self.assertEqual(fh.read(), b"MZ")
            # a wheel says its own version, and pipx installs it by path
            wheel = os.path.join(t, "bitcomposer-1.0.0rc5-py3-none-any.whl")
            rel = u.local_release(wheel, "1.0.0rc4")
            self.assertEqual(rel["version"], "1.0.0rc5 (test)")
            self.assertEqual(rel["spec"], wheel)

    def test_a_failed_update_is_said_without_a_path_s_repr(self):
        """An OSError on the update screen is said in its own words and the file it names as it is. Its str() quotes the
        path and doubles every backslash ('C:\\\\Users\\\\...'), as Python writes it, and the screen showed that."""
        from unittest import mock
        from bitcomposer.player import said, update as u
        path = r"C:\Users\tester\AppData\Local\Temp\bitComposer-setup.exe"
        refused = OSError(1392, "The file or directory is corrupted and unreadable", path)
        self.assertIn("\\\\", str(refused))                                  # what was shown
        rel = {"version": "9.9.9", "tag": "v9.9.9", "page": "p", "installer": "https://example.invalid/bitComposer-setup.exe"}
        lines = []

        def startfile(*a):
            raise refused
        with tempfile.TemporaryDirectory() as t, \
                mock.patch.object(u, "install_kind", lambda: "frozen"), \
                mock.patch.object(u.tempfile, "gettempdir", lambda: t), \
                mock.patch.object(u, "download", lambda url, target, report, stop: True), \
                mock.patch.object(os, "startfile", startfile, create=True):
            self.assertFalse(u.apply_update(rel, lambda text, progress: lines.append(text)))
        self.assertIn(f"update failed: The file or directory is corrupted and unreadable: {path}", lines)
        # the same words for the window's other lines: both files of a move, and any other error as its own text
        self.assertEqual(said(PermissionError(13, "Access is denied", r"C:\a", None, r"C:\b")), r"Access is denied: C:\a -> C:\b")
        self.assertEqual(said(OSError("the download ended at 3 of 9 bytes")), "the download ended at 3 of 9 bytes")
        self.assertEqual(said(OSError(2, "No such file or directory")), "No such file or directory")
        self.assertEqual(said(ValueError()), "ValueError")
        # Windows' words with a %1 for the file's name, which Python leaves in (seen on the update screen)
        self.assertEqual(said(OSError(216, "This version of %1 is not compatible with the version of Windows you're running.", path)),
                         f"This version of bitComposer-setup.exe is not compatible with the version of Windows you're running: {path}")

    def test_the_installer_download_times_out_and_can_be_stopped(self):
        """The Windows build's UPDATE downloads the installer with a timeout (urlretrieve had none: a stalled download
        held the update screen until the player was quit from the tray), and STOP ends it. The download and the start
        of the installer run here against a stand-in server; os.startfile, Windows' own, is replaced."""
        import socket
        import threading
        from unittest import mock
        from bitcomposer.player import update as u
        payload = bytes(range(256)) * 1200                             # 300 KB: a few blocks

        class Served:
            def __init__(self, data, length=None, stall=False):
                self.data, self.stall = data, stall
                self.headers = {"Content-Length": str(len(data) if length is None else length)}
            def read(self, n):
                if self.stall:
                    raise TimeoutError("timed out")
                block, self.data = self.data[:n], self.data[n:]
                return block
            def __enter__(self): return self
            def __exit__(self, *exc): return False

        rel = {"version": "9.9.9", "tag": "v9.9.9", "page": "p", "installer": "https://example.invalid/bitComposer-setup.exe"}
        with tempfile.TemporaryDirectory() as t:
            def update(serve, stop=None):
                asked, started, lines = [], [], []

                def opener(url, timeout=None):
                    asked.append(timeout)
                    return serve()
                with mock.patch.object(u, "install_kind", lambda: "frozen"), \
                        mock.patch.object(u.tempfile, "gettempdir", lambda: t), \
                        mock.patch.object(u.urllib.request, "urlopen", opener), \
                        mock.patch.object(os, "startfile", lambda *a: started.append(a), create=True):
                    quit_now = u.apply_update(rel, lambda text, progress: lines.append((text, progress)), stop=stop)
                return quit_now, asked, started, lines

            quit_now, asked, started, lines = update(lambda: Served(payload))
            self.assertTrue(quit_now)
            self.assertEqual(asked, [u.DOWNLOAD_TIMEOUT])
            target = os.path.join(t, u.INSTALLER_NAME)
            with open(target, "rb") as fh:
                self.assertEqual(fh.read(), payload)
            self.assertEqual([s[0] for s in started], [target])       # the installer started
            self.assertIn(("  100%     0.3 of 0.3 MB", 1.0), lines)
            # a stalled connection: the timeout ends it, and nothing is started; what came is deleted at once (each
            # update had left its installer in the temporary folder), here and in each way out below
            quit_now, asked, started, lines = update(lambda: Served(payload, stall=True))
            self.assertFalse(quit_now)
            self.assertEqual(started, [])
            self.assertTrue(any(text.startswith("update failed: timed out") for text, _ in lines))
            self.assertFalse(os.path.exists(target))
            # cut short: not an installer
            quit_now, _, started, lines = update(lambda: Served(payload[:1000], length=len(payload)))
            self.assertFalse(quit_now)
            self.assertEqual(started, [])
            self.assertTrue(any("ended at 1000 of" in text for text, _ in lines))
            self.assertFalse(os.path.exists(target))
            # STOP: the download ends at its next block, and the part that came goes
            stop = threading.Event()
            written = []

            class Stopped(Served):
                def read(self, n):
                    stop.set()                                         # pressed while the first block comes in
                    written.append(os.path.exists(target))
                    return super().read(n)
            quit_now, _, started, lines = update(lambda: Stopped(payload), stop=stop)
            self.assertFalse(quit_now)
            self.assertEqual(started, [])
            self.assertEqual(lines[-1][0], "download stopped; the player is unchanged")
            self.assertEqual(written, [True])                          # it was being written
            self.assertFalse(os.path.exists(target))
            # and the timeout reaches the socket: a server that takes the connection and never answers
            server = socket.socket()
            server.bind(("127.0.0.1", 0))
            server.listen(1)
            self.addCleanup(server.close)
            with mock.patch.object(u, "DOWNLOAD_TIMEOUT", 0.3):
                began = time.monotonic()
                with self.assertRaises((TimeoutError, OSError)):
                    u.download(f"http://127.0.0.1:{server.getsockname()[1]}/setup.exe", os.path.join(t, "x.exe"), lambda *a: None)
                self.assertLess(time.monotonic() - began, 5)

    def test_a_failed_check_is_kept_and_said_in_plain_words(self):
        """newer_release still answers None when it could not check, and says why in last_error: a failed check had
        said nothing at all, so a fresh Windows 11, which lacks the root certificate GitHub's API needs, was never
        offered an update nor told why. The reason is put in a few plain words, a certificate's not as OpenSSL's
        line."""
        import socket
        import ssl
        import urllib.error
        from bitcomposer.player import update as u
        self.addCleanup(setattr, u, "last_error", None)

        def failing(e):
            def fetch(url):
                raise e
            return fetch
        cert = ssl.SSLCertVerificationError(1, "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: "
                                               "unable to get local issuer certificate (_ssl.c:1018)")
        self.assertIsNone(u.newer_release("1.0.0", failing(urllib.error.URLError(cert))))
        self.assertIsInstance(u.last_error, urllib.error.URLError)
        self.assertEqual(u.failure_reason(u.last_error), "the connection to GitHub could not be verified")
        # a check that worked clears it, a newer release or none
        self.assertIsNone(u.newer_release("1.0.0", lambda url: b"[]"))
        self.assertIsNone(u.last_error)
        for e, words in ((urllib.error.HTTPError(u.RELEASES_URL, 403, "rate limit exceeded", {}, None), "GitHub answered with error 403"),
                         (urllib.error.URLError(socket.gaierror(-3, "Temporary failure in name resolution")), "GitHub could not be found: this computer may be offline"),
                         (urllib.error.URLError(ConnectionRefusedError(111, "Connection refused")), "GitHub could not be reached"),
                         (TimeoutError("The read operation timed out"), "GitHub did not answer in time"),
                         (urllib.error.URLError(socket.timeout("timed out")), "GitHub did not answer in time"),
                         (urllib.error.URLError(ssl.SSLError(1, "[SSL: WRONG_VERSION_NUMBER] wrong version number")), "the secure connection to GitHub failed"),
                         (cert, "the connection to GitHub could not be verified")):
            self.assertIsNone(u.newer_release("1.0.0", failing(e)))
            self.assertIs(u.last_error, e)
            self.assertEqual(u.failure_reason(u.last_error), words)
        self.assertIsNone(u.newer_release("1.0.0", lambda url: b"<html>"))      # not GitHub's JSON
        self.assertEqual(u.failure_reason(u.last_error), "GitHub's answer could not be read")
        self.assertEqual(u.failure_reason(RuntimeError("first line\nsecond")), "first line")

    def test_windows_verifies_github_through_windows(self):
        """On Windows the check and the download verify GitHub through Windows itself (truststore), which fetches a
        root certificate the machine lacks; Python's own verification read only the roots already there. Elsewhere,
        and where truststore is not installed, no context is passed: Python's own verification, as before."""
        import ssl
        import types
        from pathlib import Path
        from unittest import mock
        from bitcomposer.player import update as u
        self.addCleanup(setattr, u, "last_error", None)
        made = []

        class Context:
            def __init__(self, protocol):
                made.append(protocol)
        truststore = types.ModuleType("truststore")
        truststore.SSLContext = Context

        class Answer:
            headers = {"Content-Length": "2"}

            def __init__(self):
                self.data = b"[]"
            def read(self, n=-1):
                block, self.data = self.data, b""
                return block
            def __enter__(self): return self
            def __exit__(self, *exc): return False
        asked = []

        def urlopen(url, timeout=None, **kw):
            asked.append(kw)
            return Answer()
        with tempfile.TemporaryDirectory() as t, mock.patch.object(u.urllib.request, "urlopen", urlopen):
            for platform, module, through_windows in (("win32", truststore, True), ("linux", truststore, False),
                                                      ("darwin", truststore, False), ("win32", None, False)):
                asked.clear()
                with mock.patch.object(sys, "platform", platform), mock.patch.dict(sys.modules, {"truststore": module}):
                    self.assertIsNone(u.newer_release("1.0.0"))                 # the check
                    self.assertIsNone(u.last_error)
                    self.assertTrue(u.download("https://example.invalid/bitComposer-setup.exe", Path(t) / "x.exe",
                                               lambda *a: None))                # the installer's download
                self.assertEqual(len(asked), 2, platform)
                for kw in asked:
                    if through_windows:
                        self.assertIsInstance(kw.get("context"), Context)
                    else:
                        self.assertNotIn("context", kw, (platform, module))
        self.assertEqual(made, [ssl.PROTOCOL_TLS_CLIENT] * 2)

    def test_the_zip_copy_is_sent_to_the_release_page(self):
        """The Windows zip runs without installing, and its UPDATE ran the installer, which put a second, installed
        copy beside it and left the zip's as it was. It is told from the installed copy by Inno's uninstaller, which
        the installer leaves beside the exe, and its UPDATE downloads nothing and gives the release page."""
        from unittest import mock
        from bitcomposer.player import update as u
        with tempfile.TemporaryDirectory() as t:
            exe = os.path.join(t, "bitComposer.exe")
            open(exe, "wb").close()
            with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(sys, "executable", exe):
                self.assertEqual(u.install_kind(), "portable")
                lines = []
                rel = {"version": "9.9.9", "tag": "v9.9.9", "page": "https://example.invalid/releases/tag/v9.9.9",
                       "installer": "https://example.invalid/bitComposer-setup.exe"}
                with mock.patch.object(u, "download", mock.Mock(side_effect=AssertionError("downloaded"))), \
                        mock.patch.object(os, "startfile", mock.Mock(side_effect=AssertionError("started")), create=True):
                    self.assertFalse(u.apply_update(rel, lambda text, progress: lines.append(text)))
                self.assertIn("without installing", lines[0])
                self.assertTrue(lines[-1].endswith(rel["page"]))
                open(os.path.join(t, "unins000.exe"), "wb").close()
                self.assertEqual(u.install_kind(), "frozen")

    def test_the_new_player_removes_the_installer_left_behind(self):
        """The installer an UPDATE downloaded is removed by the player it starts (each update had left its 57 MB in
        the temporary folder); the Windows executable only, and a refusal (the installer still finishing) is let be."""
        from unittest import mock
        from bitcomposer.player import update as u
        with tempfile.TemporaryDirectory() as t, mock.patch.object(u.tempfile, "gettempdir", lambda: t):
            left = os.path.join(t, u.INSTALLER_NAME)
            open(left, "wb").close()
            u.remove_leftover_installer()                                      # not the Windows executable: kept
            self.assertTrue(os.path.exists(left))
            with mock.patch.object(sys, "frozen", True, create=True):
                with mock.patch.object(u.Path, "unlink", mock.Mock(side_effect=PermissionError(13, "in use"))):
                    u.remove_leftover_installer()
                self.assertTrue(os.path.exists(left))
                u.remove_leftover_installer()
                self.assertFalse(os.path.exists(left))
                u.remove_leftover_installer()                                  # none there: nothing to say

    def test_a_second_launch_hands_on_try_update(self):
        """A launch while a player is open hands off to it and quits, and it dropped --try-update: it sends it now,
        with the file's whole path, and the open player offers it as a --try-update at its own start does."""
        from pathlib import Path
        from unittest import mock
        from bitcomposer.player import app
        from bitcomposer.player import update as u
        with tempfile.TemporaryDirectory() as t:
            setup = os.path.join(t, "a folder", "bitComposer-setup.exe")
            os.makedirs(os.path.dirname(setup))
            open(setup, "wb").close()
            here = os.getcwd()
            os.chdir(t)                                                         # given as the second launch's folder has it
            try:
                message = app._hand_off("token-1", os.path.join("a folder", "bitComposer-setup.exe"))
            finally:
                os.chdir(here)
            whole = str(Path(setup).resolve())
            pending = bytearray()
            pending.extend(message[:9])                                         # a line can come in pieces
            got = app._requests(pending)
            pending.extend(message[9:])
            got += app._requests(pending)
            self.assertEqual(got, [("show", "token-1"), ("try-update", whole)])
            self.assertEqual(pending, b"")
            # without --try-update, the message is the one it always was, and an older player's still reads
            self.assertEqual(app._hand_off("", None), b"show \n")
            self.assertEqual(app._requests(bytearray(b"show \n")), [("show", "")])

            class Window:
                def __init__(self):
                    self.offered, self.told = [], []
                def offer(self, rel): self.offered.append(rel)
                def notify(self, text): self.told.append(text)
            for kind, offered in (("frozen", True), ("portable", True), ("pipx", True), ("other", False)):
                w = Window()
                with mock.patch.object(u, "install_kind", lambda k=kind: k):
                    app._try_update(w, whole)
                if offered:
                    self.assertEqual([r["installer"] for r in w.offered], [Path(whole).as_uri()])
                    self.assertEqual(w.told, [])
                else:
                    self.assertEqual((w.offered, len(w.told)), ([], 1))

    def test_restart_leaves_the_one_time_options_behind(self):
        """After an update the new player starts on the same command, less a
        test release (offered again otherwise) and a hidden start."""
        from unittest import mock
        from bitcomposer.player import update as u
        argv = ["/x/bitcomposer-player", "--minimized", "--try-update", "a.whl",
                "--try-update=b.whl", "--music-dir", "/m"]
        with mock.patch.object(sys, "argv", argv), mock.patch.object(os, "execv") as execv:
            u.restart_self()
        self.assertEqual(execv.call_args[0][1][-2:], ["--music-dir", "/m"])
        self.assertFalse([a for a in execv.call_args[0][1] if "update" in a or a == "--minimized"])


def _have_qt():
    try:
        import PySide6.QtQuick  # noqa: F401
        return True
    except ImportError:
        return False


def _item(win, name, item=None):
    """The window's item of that objectName, looked for in the item tree: a Repeater's delegates are not in the object
    tree."""
    item = item or win.contentItem()
    if item.objectName() == name:
        return item
    for kid in item.childItems():
        got = _item(win, name, kid)
        if got is not None:
            return got
    return None


def _click(test, win, item):
    """A left click at the middle of item, as the mouse makes it: through the window's hit-testing, so a button whose
    click area has no size fails (the WRITE card's once had none), where emitting its signal passed."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest
    test.assertIsNotNone(item)
    spot = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
    test.assertTrue(0 <= spot.x() < win.width() and 0 <= spot.y() < win.height(), f"{item.objectName()} is outside the window")
    QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, spot)


@unittest.skipUnless(_have_qt(), "needs PySide6")
class MediaKeysOnWindows(unittest.TestCase):
    """Windows' media keys (mediakeys_win) are held only while a song is playing or paused, and given back on STOP:
    held for as long as the player ran, stopped or in the tray, they were taken from every other program. A key another
    program holds is said once a session. user32 is a stand-in, so this runs anywhere."""

    class User32:
        def __init__(self, taken=()):
            self.held, self.taken, self.calls = set(), set(taken), []

        def RegisterHotKey(self, window, hid, modifiers, vk):
            self.calls.append(("register", hid))
            if vk in self.taken or hid in self.held:
                return 0
            self.held.add(hid)
            return 1

        def UnregisterHotKey(self, window, hid):
            self.calls.append(("unregister", hid))
            self.held.discard(hid)
            return 1

    def keys(self, user32, said, backend=None):
        import types
        from bitcomposer.player import mediakeys_win
        with unittest.mock.patch.object(mediakeys_win.ctypes, "windll", types.SimpleNamespace(user32=user32), create=True):
            return mediakeys_win.MediaKeys(backend, log=said.append)

    def test_held_while_a_song_is_playing_or_paused_and_given_back_on_stop(self):
        from bitcomposer.player.mediakeys_win import KEYS
        user32, said = self.User32(), []
        keys = self.keys(user32, said)
        self.assertEqual(user32.held, set())                            # a player that starts holds nothing
        self.assertEqual(keys.describe(), "held while a song is playing or paused")
        keys.follow("Playing")
        self.assertEqual(user32.held, set(KEYS))
        self.assertEqual(keys.describe(), "4 of 4 keys, held while a song is playing or paused")
        keys.follow("Paused")
        keys.follow("Playing")
        self.assertEqual(sum(c[0] == "register" for c in user32.calls), 4)   # held once, not asked for again
        keys.follow("Stopped")
        self.assertEqual((user32.held, keys.ids), (set(), []))
        keys.follow("Stopped")
        self.assertEqual(sum(c[0] == "unregister" for c in user32.calls), 4)  # given back once
        keys.follow("Paused")
        self.assertEqual(user32.held, set(KEYS))
        keys.release()                                                  # at quit
        self.assertEqual(user32.held, set())
        self.assertEqual(said, [])

    def test_a_key_is_heard_only_while_held(self):
        import ctypes
        from ctypes import wintypes
        from bitcomposer.player import mediakeys_win
        pressed = []
        backend = unittest.mock.Mock(playPause=lambda: pressed.append("playPause"))
        keys = self.keys(self.User32(), [], backend=backend)
        msg = wintypes.MSG(message=mediakeys_win.WM_HOTKEY, wParam=0xB17)      # play/pause
        keys.follow("Playing")
        self.assertEqual(keys.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(msg)), (True, 0))
        keys.follow("Stopped")
        self.assertEqual(keys.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(msg)), (False, 0))
        self.assertEqual(pressed, ["playPause"])

    def test_a_key_another_program_holds_is_said_once_a_session(self):
        user32, said = self.User32(taken={0xB3}), []                     # play/pause, as another player holds it
        keys = self.keys(user32, said)
        for _ in range(3):
            keys.follow("Playing")
            keys.follow("Stopped")
        self.assertEqual(said, ["[KEYS] playPause: taken by another program"])
        keys.follow("Playing")
        self.assertEqual(keys.describe(), "3 of 4 keys, held while a song is playing or paused")
        user32, said = self.User32(taken={0xB3, 0xB0, 0xB1, 0xB2}), []
        keys = self.keys(user32, said)
        keys.follow("Playing")
        self.assertEqual(keys.describe(), "taken by another program")
        keys.follow("Stopped")
        keys.follow("Playing")
        self.assertEqual(len(said), 4)


@unittest.skipUnless(_have_openmpt() and _have_qt(), "needs libopenmpt and PySide6")
class WindowHeadless(unittest.TestCase):
    """The Qt face offscreen: the bridge the QML binds to, driven the way
    the window drives it, and the window itself loading without a QML
    error and fitting the screen it is told about."""

    @classmethod
    def setUpClass(cls):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        os.environ["QT_QUICK_BACKEND"] = "software"
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.music = os.path.join(self.tmp.name, "music")
        os.makedirs(self.music)
        os.environ["XDG_CONFIG_HOME"] = os.path.join(self.tmp.name, "cfg")
        compose_and_save(os.path.join(self.music, "Kept.it"), seed=3, sound="chip")
        compose_and_save(os.path.join(self.music, "Fresh (auto).it"), seed=4, sound="chip")
        from bitcomposer.player.backend import Backend
        self.b = Backend(music_dir=self.music, quiet=True, output_kind="null")

    def tearDown(self):
        self.b.shutdown()
        self.tmp.cleanup()

    def pump(self, seconds, until=None):
        end = time.time() + seconds
        while time.time() < end:
            self.app.processEvents()
            if until and until():
                return True
            time.sleep(0.02)
        return bool(until and until())

    def test_bridge(self):
        b = self.b
        self.assertEqual([t["auto"] for t in b.playlist], [True, False])
        self.assertEqual(b.state["currentIndex"], -1)
        b.playIndex(1)
        self.assertTrue(self.pump(2, lambda: b.position > 0.3))
        st = b.state
        self.assertEqual(st["status"], "Playing")
        self.assertEqual(st["currentIndex"], 1)
        self.assertEqual(st["layout"][0], "melody")
        self.assertIn("BPM", st["message"])
        self.assertEqual(len(b.channelVolumes), 19)
        self.assertTrue(self.pump(2, lambda: len(b.levels) == 19 and max(b.levels) > 0))   # the meters' levels, live
        b.setChannelVolume(1, 7)
        self.assertTrue(b.applyMix())
        self.assertEqual(b.channelVolumes[1], 7)
        b.keep(0)
        self.pump(0.2)
        self.assertEqual([t["auto"] for t in b.playlist], [False, False])
        # turning AUTO on while playing composes nothing yet
        b.setAutoGenerate(True, "--sound chip")
        self.pump(0.2)
        self.assertFalse(b.state["generating"])
        self.assertTrue(b.state["autoGenerate"])
        # GENERATE composes in the background and plays the new track. The
        # flag is up as soon as generate() returns; checked before pumping,
        # since a fast machine can finish a chip song inside a short pump
        # (CI did, on Python 3.12).
        b.generate("--sound chip -s 9")
        self.assertTrue(b.state["generating"])
        self.assertTrue(self.pump(60, lambda: not b.state["generating"]))
        self.assertEqual(len(b.playlist), 3)
        self.assertEqual(b.state["status"], "Playing")
        self.assertTrue(b.state["file"].startswith("(auto) "))
        self.assertIn("composed", b.notice)
        # the window's own settings round-trip
        b.saveUi('{"settTempo": "fast"}')
        self.assertEqual(b.loadUi(), '{"settTempo": "fast"}')
        # the update check can be turned off, and stays off
        import json
        from bitcomposer.player.engine import state_file
        self.assertTrue(b.checkUpdates)
        b.setCheckUpdates(False)
        self.assertFalse(b.checkUpdates)
        with open(state_file()) as fh:
            self.assertFalse(json.load(fh)["check_updates"])
        # LEVEL: on unless turned off, the loaded song's trim in the state, and the switch saved
        self.assertTrue(b.state["level"])
        self.assertIsInstance(b.state["levelTrim"], float)
        b.setLevel(False)
        self.assertFalse(b.state["level"])
        self.assertIsNone(b.state["levelTrim"])
        with open(state_file()) as fh:
            self.assertFalse(json.load(fh)["level"])
        b.setLevel(True)
        self.assertTrue(b.state["level"])

    def test_the_windows_media_keys_follow_what_is_playing(self):
        """On Windows the media keys are held while a song is playing or paused and given back on STOP, as the window
        follows the player (Backend._refresh), and SET says which; a next song does not let them go between. user32 is
        a stand-in."""
        b, user32 = self.b, MediaKeysOnWindows.User32()
        keys = MediaKeysOnWindows.keys(self, user32, said=[], backend=b)
        from bitcomposer.player.mediakeys_win import KEYS
        b.media_keys = keys
        b.set_media_keys(keys.describe())                               # as app.py does
        self.assertEqual(b.mediaKeys, "held while a song is playing or paused")
        b.playIndex(1)
        self.assertTrue(self.pump(2, lambda: user32.held == set(KEYS)))
        self.assertEqual(b.mediaKeys, "4 of 4 keys, held while a song is playing or paused")
        b.next()                                                        # stopped and started again in one turn
        self.assertTrue(self.pump(2, lambda: b.state["status"] == "Playing" and b.state["currentIndex"] == 0))
        self.pump(0.2)
        self.assertNotIn("unregister", [c[0] for c in user32.calls])
        b.playPause()
        self.assertTrue(self.pump(2, lambda: b.state["status"] == "Paused"))
        self.assertEqual(user32.held, set(KEYS))                        # paused: still held
        b.stop()
        self.assertTrue(self.pump(2, lambda: not user32.held))
        self.assertEqual(b.mediaKeys, "held while a song is playing or paused")
        self.assertEqual(sum(c[0] == "register" for c in user32.calls), 4)

    def test_window_loads_and_fits(self):
        from pathlib import Path
        from PySide6.QtCore import QUrl
        from PySide6.QtQml import QQmlApplicationEngine
        from PySide6.QtQuick import QQuickWindow  # noqa: F401
        import bitcomposer.player as pkg
        warnings = []
        eng = QQmlApplicationEngine()
        eng.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
        self.b.set_screen(1280, 672)       # 1920x1080 at 150%, less a taskbar
        eng.rootContext().setContextProperty("backend", self.b)
        eng.setInitialProperties({"startSettings": True, "startMaster": True, "still": True})
        eng.load(QUrl.fromLocalFile(str(Path(pkg.__file__).parent / "qml" / "Main.qml")))
        self.assertTrue(eng.rootObjects(), warnings)
        win = eng.rootObjects()[0]
        self.b.playIndex(0)
        win.show()
        self.pump(1.0)
        self.assertEqual(warnings, [])
        # both panels open: taller than the screen, so the window stops at
        # the screen and the column scrolls inside it
        self.assertGreater(win.property("contentH"), 672)
        self.assertLessEqual(win.height(), 672)
        self.assertLessEqual(win.width(), 1280)
        win.close()
        del eng

    def test_the_band_s_buttons(self):
        """Each row of THE BAND has an M and an S: pressed, they light, the row dims, and the engine silences the
        part (the kit's row every piece)."""
        from pathlib import Path
        from PySide6.QtCore import QUrl
        from PySide6.QtQml import QQmlApplicationEngine
        from PySide6.QtQuick import QQuickWindow  # noqa: F401
        import bitcomposer.player as pkg
        warnings = []
        eng = QQmlApplicationEngine()
        eng.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
        eng.rootContext().setContextProperty("backend", self.b)
        eng.setInitialProperties({"still": True})
        eng.load(QUrl.fromLocalFile(str(Path(pkg.__file__).parent / "qml" / "Main.qml")))
        win = eng.rootObjects()[0]
        self.b.playIndex(1)
        win.show()
        self.assertTrue(self.pump(3, lambda: self.b.state.get("status") == "Playing"))
        self.pump(0.3)

        def find(item, name):                                 # a Repeater's rows are in the item tree, not the object tree
            if item.objectName() == name:
                return item
            for kid in item.childItems():
                got = find(kid, name)
                if got is not None:
                    return got
            return None

        def press(name):                                      # a mouse click on it: a click area with no size fails here
            _click(self, win, find(win.contentItem(), name))
            self.pump(0.2)

        module = self.b.player.module
        silent = lambda: [ch for ch in range(19) if module.channel_muted(ch)]   # noqa: E731
        lit = lambda name: find(win.contentItem(), name).property("on")         # noqa: E731
        press("bandMute0")
        self.assertEqual(silent(), [0, 12, 13])
        self.assertTrue(lit("bandMute0"))
        self.assertFalse(lit("bandMute1"))
        self.assertEqual(list(self.b.mutedChannels), [0])
        press("bandSoloKit")                                  # the kit alone: its six pieces
        self.assertEqual(silent(), [0, 1, 2, 3, 4, 5, 12, 13, 14, 15, 16, 17, 18])
        self.assertTrue(lit("bandSoloKit"))
        self.assertEqual(list(self.b.soloChannels), [6, 7, 8, 9, 10, 11])
        press("bandSoloKit")
        press("bandMute0")
        self.assertEqual(silent(), [])
        self.assertFalse(lit("bandMute0"))
        press("bandMuteKit")
        self.assertEqual(silent(), [6, 7, 8, 9, 10, 11])
        self.b.playIndex(0)                                   # the next song starts with every part heard
        self.assertTrue(self.pump(3, lambda: not self.b.mutedChannels))
        self.assertFalse(lit("bandMuteKit"))
        self.assertEqual(warnings, [])
        win.close()
        del eng

    def test_the_deck_folds_and_the_songs_take_the_room(self):
        """PLAY's top is one panel, the deck: the title with the song's key, tempo and form, the position between the
        transport and GENERATE, the rest of the message behind MORE. THE BAND and GAIN & WIDTH fold to their headings,
        remembered, and the song list takes what the window has left, so the page itself does not scroll."""
        import json
        import shutil
        from pathlib import Path
        from PySide6.QtCore import QUrl
        from PySide6.QtQml import QQmlApplicationEngine
        from PySide6.QtQuick import QQuickWindow  # noqa: F401
        import bitcomposer.player as pkg
        for i in range(30):
            shutil.copy(os.path.join(self.music, "Kept.it"), os.path.join(self.music, f"Copy {i:02d}.it"))
        self.b.rescan()
        self.assertTrue(self.pump(2, lambda: len(self.b.playlist) == 32))
        warnings = []
        eng = QQmlApplicationEngine()
        eng.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
        self.b.set_screen(1920, 1000)
        eng.rootContext().setContextProperty("backend", self.b)
        eng.setInitialProperties({"still": True})
        eng.load(QUrl.fromLocalFile(str(Path(pkg.__file__).parent / "qml" / "Main.qml")))
        win = eng.rootObjects()[0]
        self.b.playIndex(0)
        win.show()
        self.assertTrue(self.pump(3, lambda: win.property("_sized")))
        self.pump(0.5)

        def find(name, item=None):
            item = item or win.contentItem()
            if item.objectName() == name:
                return item
            for kid in item.childItems():
                got = find(name, kid)
                if got is not None:
                    return got
            return None

        def signal(name, what):                               # MORE and M clicked, a heading toggled: by a mouse click on it
            _click(self, win, find(name))
            self.pump(0.3)

        flick, songs = find("scroll"), find("songList")
        fits = lambda: flick.property("contentHeight") <= flick.height() + 1     # noqa: E731
        row = songs.property("rowH")
        # the deck: one panel, the facts beside the title, the position in the transport's row
        self.assertLess(find("deck").height(), 120)
        self.assertEqual(find("deckTitle").property("text"), self.b.state["title"])
        self.assertIn(" BPM  ·  ", find("deckFacts").property("text"))
        self.assertTrue(find("deckPosition").property("visible"))
        self.assertFalse(find("deckDetails").property("visible"))
        signal("deckMore", "clicked")
        self.assertTrue(find("deckDetails").property("visible"))
        signal("deckMore", "clicked")
        # the list: more songs than fit, so it takes what is left and the page stays put
        self.assertTrue(fits())
        before = songs.height()
        self.assertGreaterEqual(before, 4 * row)
        self.assertLess(before, songs.property("contentHeight"))
        # THE BAND folded: its rows go, its heading says what it holds and what is silenced out of sight, the list grows
        signal("bandMute0", "clicked")
        signal("bandHeading", "toggled")
        self.assertFalse(win.property("bandOpen"))
        self.assertIsNone(find("bandMute0"))
        self.assertEqual(find("bandHeading").property("aside"), "7 parts · 1 muted")
        self.assertTrue(self.b.player.module.channel_muted(0))
        self.assertGreater(songs.height(), before + 4 * row)
        self.assertTrue(fits())
        folded = songs.height()
        signal("soundHeading", "toggled")
        self.assertEqual(find("soundHeading").property("aside"), "gain 100% · width 100%")
        self.assertGreater(songs.height(), folded + 2 * row)
        self.assertTrue(fits())
        saved = json.loads(self.b.loadUi())                   # remembered for the next start
        self.assertEqual((saved["bandOpen"], saved["soundOpen"], saved["showDetails"]), (False, False, False))
        signal("bandHeading", "toggled")
        self.assertIsNotNone(find("bandMute0"))
        self.assertTrue(find("bandMute0").property("on"))
        # a narrow window: the position goes over the buttons
        win.setWidth(440)
        self.pump(0.4)
        self.assertFalse(find("deckPosition").property("visible"))
        self.assertEqual(warnings, [])
        win.close()
        del eng

    def test_packs_panel(self):
        """LIBRARY: a pack added is listed there and among the sounds (YOUR
        GAMES under PLAYED ON); USE ITS SOUNDS composes with it, on the writer
        only; a voice previews (the song pauses for it) and moves; DELETE
        takes it away and the sounds go back to the seed's pick ("random")."""
        from pathlib import Path
        from PySide6.QtCore import QUrl
        from PySide6.QtQml import QQmlApplicationEngine
        import bitcomposer.player as pkg
        from bitcomposer.packs import packfile
        from test_library import make_pack
        old = os.environ.get("BITCOMPOSER_DATA_DIR")
        os.environ["BITCOMPOSER_DATA_DIR"] = os.path.join(self.tmp.name, "data")
        self.addCleanup(lambda: os.environ.__setitem__("BITCOMPOSER_DATA_DIR", old) if old is not None
                        else os.environ.pop("BITCOMPOSER_DATA_DIR", None))
        self.addCleanup(packfile.unload, "test_quest")
        src = Path(self.tmp.name) / "made"
        src.mkdir()
        make_pack(src)
        b = self.b
        b.add_path(str(src / "pack.json"))
        self.assertEqual([p["name"] for p in b.packs], ["test_quest"])
        b.add_path(str(src / "pack.json"))                       # again: it asks first
        self.assertEqual(b.importState["pendingAdd"], "test_quest")
        b.confirmReplace(False)
        self.assertEqual(b.importState["pendingAdd"], "")

        warnings = []
        eng = QQmlApplicationEngine()
        eng.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
        eng.rootContext().setContextProperty("backend", b)
        eng.setInitialProperties({"still": True})
        eng.load(QUrl.fromLocalFile(str(Path(pkg.__file__).parent / "qml" / "Main.qml")))
        win = eng.rootObjects()[0]
        win.show()
        win.setProperty("showPacks", True)
        win.setProperty("packOpen", "test_quest")
        self.pump(0.5)
        self.assertIn("test_quest", win.property("soundOptions").toVariant())   # a QJSValue: the QML array
        win.setProperty("settSound", "test_quest")              # USE
        self.pump(0.3)
        self.assertIn("--pack-file", b.autoFlags())
        self.assertIn("test_quest", b.autoFlags())
        win.setProperty("settGenerator", "classic")             # Classic plays its own sounds: the game stays the writer's
        self.pump(0.3)
        self.assertIn("--classic", b.autoFlags())
        self.assertNotIn("--pack-file", b.autoFlags())
        self.assertNotIn("test_quest", b.autoFlags())
        self.assertNotIn("--sound", b.autoFlags())              # the seed's pick
        win.setProperty("settGenerator", "bitcomposer")
        self.pump(0.3)
        self.assertIn("--pack-file", b.autoFlags())             # and is still the writer's choice when the writer is back

        b.playIndex(1)
        self.assertTrue(self.pump(2, lambda: b.state["status"] == "Playing"))
        b.previewVoice("test_quest", "flute", "lead")           # the song pauses for it, then goes on
        self.assertEqual(b.player.status, "Paused")
        self.assertTrue(self.pump(5, lambda: b.state["status"] == "Playing"))
        win.setProperty("packVoice", "flute")
        win.setProperty("packVoicePart", "lead")
        b.movePack("test_quest", "flute", "arp")
        self.pump(0.3)
        self.assertEqual(b.packs[0]["parts"]["arp"], ["flute"])
        b.deletePack("test_quest")
        self.pump(0.3)
        self.assertEqual(b.packs, [])
        self.assertEqual(win.property("settSound"), "random")
        self.assertEqual(warnings, [])
        win.close()
        del eng

    def test_an_import_shows_each_stage_with_its_own_count(self):
        """LIBRARY while an import runs: which step of the import the worker
        is at, and the bar and the count for that stage's songs alone, from
        nothing again as the next stage begins."""
        from pathlib import Path
        from PySide6.QtCore import QObject, QUrl
        from PySide6.QtQml import QQmlApplicationEngine
        import bitcomposer.player as pkg
        from bitcomposer.translate import pack
        b = self.b
        warnings = []
        eng = QQmlApplicationEngine()
        eng.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
        eng.rootContext().setContextProperty("backend", b)
        eng.setInitialProperties({"still": True})
        eng.load(QUrl.fromLocalFile(str(Path(pkg.__file__).parent / "qml" / "Main.qml")))
        win = eng.rootObjects()[0]
        win.show()
        win.setProperty("showPacks", True)
        b._import_state = dict(b._import_state, busy=True, name="test_quest_spc")   # as import_from leaves it, with no worker
        b.importChanged.emit()
        self.pump(0.3)
        bar, count, words = (win.findChild(QObject, name) for name in ("importBar", "importCount", "importStage"))
        self.assertTrue(bar.property("visible"))

        def shown():
            self.pump(0.1)
            said = words.property("text")
            return b.importState["bar"], count.property("text"), said.split("…")[0] if "…" in said else ""
        self.assertEqual(shown(), (-1.0, "", ""))                                # before the worker's first word
        b._import_stage(pack.UNPACKING)
        self.assertEqual(shown(), (-1.0, "", "step 1 of 5: unpacking the set"))
        b._import_stage(pack.READING)
        b._import_progress(0, 82)
        self.assertEqual((shown()[1], bar.property("on")), ("0 of 82 songs", 0))
        b._import_progress(41, 82)
        self.assertEqual(shown(), (0.5, "41 of 82 songs", "step 2 of 5: reading the songs"))
        self.assertIn("if you stop, the next import starts from the first song again", words.property("text"))   # a stopped import keeps no song
        self.assertEqual(bar.property("on"), 20)
        b._import_progress(82, 82)
        self.assertEqual((shown()[1], bar.property("on")), ("82 of 82 songs", 40))
        b._import_stage(pack.HEARING)                                            # the lead pass: the bar and the count are its own
        self.assertEqual(shown(), (-1.0, "", "step 3 of 5: hearing which voice leads"))
        self.assertEqual((b.importState["done"], b.importState["total"]), (0, 0))
        b._import_progress(0, 67)
        self.assertEqual((shown()[1], bar.property("on")), ("0 of 67 songs", 0))
        b._import_progress(17, 67)
        self.assertEqual((shown()[1], bar.property("on")), ("17 of 67 songs", 10))
        b._import_progress(67, 67)
        self.assertEqual((shown()[1], bar.property("on")), ("67 of 67 songs", 40))
        b._import_stage(pack.COUNTING_GAME)                                      # nothing to count: the bar steps by the second
        self.assertEqual(shown(), (-1.0, "", "step 4 of 5: counting the game's vocabulary"))
        self.assertLess(bar.property("on"), 40)
        self.assertTrue(self.pump(10, lambda: bar.property("on") > 0))
        b._import_stage(pack.COUNTING_LIBRARY)
        self.assertEqual(shown(), (-1.0, "", "step 5 of 5: counting the library's vocabulary"))
        b._import_stage("something a newer worker says")                         # a stage this player does not know: no step
        self.assertEqual(shown(), (-1.0, "", "something a newer worker says"))
        b._import_state = dict(b._import_state, busy=False)
        b.importChanged.emit()
        self.pump(0.2)
        self.assertFalse(bar.property("visible"))
        self.assertEqual(warnings, [])
        win.close()
        del eng

    def test_minimized_start_stays_in_the_tray(self):
        """--minimized (start at login): no window until asked for; shown
        later, it sizes itself as a normal start does."""
        from pathlib import Path
        from PySide6.QtCore import QUrl
        from PySide6.QtQml import QQmlApplicationEngine
        from PySide6.QtQuick import QQuickWindow  # noqa: F401
        import bitcomposer.player as pkg
        warnings = []
        eng = QQmlApplicationEngine()
        eng.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
        self.b.set_screen(1920, 1152)
        eng.rootContext().setContextProperty("backend", self.b)
        eng.setInitialProperties({"still": True, "startHidden": True})
        eng.load(QUrl.fromLocalFile(str(Path(pkg.__file__).parent / "qml" / "Main.qml")))
        win = eng.rootObjects()[0]
        self.pump(0.8)
        self.assertFalse(win.isVisible())
        self.assertFalse(win.property("_sized"))
        win.show()
        self.assertTrue(self.pump(3, lambda: win.property("_sized")))
        self.pump(0.3)
        self.assertLess(win.height(), 1152 - 64)          # shrunk to the content, as a normal start
        self.assertEqual(warnings, [])
        win.close()
        del eng

    def test_candidates_setting(self):
        """CANDIDATES on: saved, and the check runs again asking for release
        candidates; off: a candidate offered to this release player goes."""
        import json
        from unittest import mock
        from bitcomposer import __version__
        from bitcomposer.player import update as u
        from bitcomposer.player.engine import state_file
        asked = []

        def newer(current, fetch=None, prereleases=False):
            asked.append(prereleases)
            return {"version": "99.0.0rc1", "tag": "v99.0.0rc1", "page": "p", "installer": None} if prereleases else None
        self.assertFalse(self.b.prereleases)
        with mock.patch.object(u, "newer_release", newer):
            self.b.setPrereleases(True)
            self.assertTrue(self.pump(3, lambda: self.b.updateVersion == "99.0.0rc1"))
            self.assertEqual(asked, [True])
            with open(state_file()) as fh:
                self.assertTrue(json.load(fh)["prereleases"])
            self.b.setPrereleases(False)
            if not u.is_prerelease(__version__):
                self.assertEqual(self.b.updateVersion, "")      # withdrawn from a release player
        with open(state_file()) as fh:
            self.assertFalse(json.load(fh)["prereleases"])

    def test_get_the_emulator(self):
        """LIBRARY's GET THE EMULATOR, on a pipx install: the update screen,
        worded for it, asks first; GET IT runs pipx with the import extra at
        this very version; a failure says why it may have failed and leaves
        the player as it was; CLOSE goes back to a plain update screen."""
        from pathlib import Path
        from unittest import mock
        from PySide6.QtCore import QObject, QUrl
        from PySide6.QtQml import QQmlApplicationEngine
        from PySide6.QtQuick import QQuickWindow  # noqa: F401
        import bitcomposer.player as pkg
        from bitcomposer import __version__
        from bitcomposer.player import update as u
        warnings = []
        eng = QQmlApplicationEngine()
        eng.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
        self.b.set_screen(1920, 1152)
        eng.rootContext().setContextProperty("backend", self.b)
        eng.setInitialProperties({"still": True})
        eng.load(QUrl.fromLocalFile(str(Path(pkg.__file__).parent / "qml" / "Main.qml")))
        win = eng.rootObjects()[0]
        win.show()
        win.setProperty("showPacks", True)
        self.pump(0.5)
        with mock.patch.object(u, "install_kind", lambda: "other"):
            self.b.getEmulator()                                  # a checkout: told what to run, nothing started
        self.assertEqual(self.b.updateState, "")
        ran = []

        def fake(rel, report, restart=None, stop=None):
            ran.append(rel["spec"])
            report(f"$ pipx install --force {rel['spec']}", None)
            report("pipx exited with 1; the player is unchanged", None)
            return False
        with mock.patch.object(u, "install_kind", lambda: "pipx"), mock.patch.object(u, "apply_update", fake):
            self.b.getEmulator()
            self.pump(0.3)
            self.assertEqual((self.b.updateState, self.b.updatePurpose), ("confirm", "emulator"))
            self.assertTrue(win.findChild(QObject, "updatePanel").property("visible"))
            self.b.confirmUpdate()
            self.assertTrue(self.pump(3, lambda: self.b.updateState == "failed"))
        self.assertEqual(ran, [f"bitcomposer[import]=={__version__}"])
        self.assertIn("built from source", self.b.updateLog[-1])
        self.b.closeUpdate()
        self.pump(0.2)
        self.assertEqual((self.b.updateState, self.b.updatePurpose), ("", ""))
        self.assertEqual(warnings, [])
        win.close()
        del eng

    def test_update_screen(self):
        """UPDATE opens the update screen asking first; UPDATE NOW runs it and
        its lines reach the screen's log; a failure ends on CLOSE, and the
        player is unchanged."""
        from pathlib import Path
        from unittest import mock
        from PySide6.QtCore import QObject, QUrl
        from PySide6.QtQml import QQmlApplicationEngine
        from PySide6.QtQuick import QQuickWindow  # noqa: F401
        import bitcomposer.player as pkg
        from bitcomposer.player import update as u
        warnings = []
        eng = QQmlApplicationEngine()
        eng.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
        self.b.set_screen(1920, 1152)
        eng.rootContext().setContextProperty("backend", self.b)
        eng.setInitialProperties({"still": True})
        eng.load(QUrl.fromLocalFile(str(Path(pkg.__file__).parent / "qml" / "Main.qml")))
        win = eng.rootObjects()[0]
        win.show()
        self.pump(0.5)
        panel = win.findChild(QObject, "updatePanel")
        self.assertFalse(panel.property("visible"))
        self.b.offer({"version": "9.9.9", "tag": "v9.9.9", "page": "p", "installer": None})
        self.b.applyUpdate()
        self.pump(0.3)
        self.assertEqual(self.b.updateState, "confirm")
        self.assertTrue(panel.property("visible"))

        def fake(rel, report, restart=None, stop=None):
            report("$ pipx install --force bitcomposer==9.9.9", None)
            report("installing bitcomposer...", None)
            report("pipx exited with 1; the player is unchanged", None)
            return False
        with mock.patch.object(u, "apply_update", fake):
            self.b.confirmUpdate()
            self.assertTrue(self.pump(3, lambda: self.b.updateState == "failed"))
        self.pump(0.3)
        self.assertEqual(len(self.b.updateLog), 3)
        self.assertEqual(win.findChild(QObject, "updateLog").property("count"), 3)
        self.b.closeUpdate()
        self.pump(0.2)
        self.assertFalse(panel.property("visible"))
        self.assertEqual(warnings, [])
        win.close()
        del eng

    def test_an_import_adds_its_vocabulary_to_the_window_at_once(self):
        """The vocabularies the window offers (WRITE's cards, LIBRARY's rows) are read again whenever the packs
        change: a game imported in this session shows as ready without a restart (found by the 2.0rc2 smoke test)."""
        import json
        from pathlib import Path
        from PySide6.QtCore import QUrl, Slot
        from PySide6.QtQml import QQmlApplicationEngine
        import bitcomposer.player as pkg
        from bitcomposer.player.backend import Backend

        class Reading(Backend):
            offered = [{"name": "default", "label": "bitComposer", "songs": 67, "ready": True, "kind": "shipped"}]

            @Slot(result=str)
            def vocabularies(self):
                return json.dumps(self.offered)
        b = Reading(music_dir=self.music, quiet=True, output_kind="null")
        self.addCleanup(b.shutdown)
        warnings = []
        eng = QQmlApplicationEngine()
        eng.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
        eng.rootContext().setContextProperty("backend", b)
        eng.setInitialProperties({"still": True})
        eng.load(QUrl.fromLocalFile(str(Path(pkg.__file__).parent / "qml" / "Main.qml")))
        win = eng.rootObjects()[0]
        self.assertEqual(win.property("vocabularyOptions").toVariant(), ["default"])
        b.offered = b.offered + [{"name": "pack:quest", "label": "Test Quest", "songs": 41, "ready": True, "kind": "pack"}]
        b.packsChanged.emit()                                   # what an import's end does
        self.pump(0.3)
        self.assertEqual(win.property("vocabularyOptions").toVariant(), ["default", "pack:quest"])
        self.assertEqual(warnings, [])
        win.close()
        del eng

    def test_played_on_shows_what_a_game_s_vocabulary_plays_on(self):
        """PLAYED ON says what the next song plays on. A game's own vocabulary plays on that game's samples unless a
        set is named, and the panel had BITCOMPOSER lit while it did, with no way to ask for bitComposer's voices.
        Picking a game under WRITTEN FROM now lights the game under PLAYED ON (and a card can be picked: its click
        area had no height, so only LIBRARY's WRITE FROM IT could); BITCOMPOSER there names bitComposer's set to the
        writer; leaving the game's vocabulary puts PLAYED ON back if it was still on that game; and settings
        saved before this light the game, so the songs play on what they did."""
        import json
        from pathlib import Path
        from PySide6.QtCore import QObject, QPointF, Qt, QUrl, Slot
        from PySide6.QtQml import QQmlApplicationEngine, QQmlExpression
        from PySide6.QtQuick import QQuickWindow  # noqa: F401
        from PySide6.QtTest import QTest
        import bitcomposer.player as pkg
        from bitcomposer.packs import packfile
        from bitcomposer.player.backend import Backend
        from test_library import make_pack
        old = os.environ.get("BITCOMPOSER_DATA_DIR")
        os.environ["BITCOMPOSER_DATA_DIR"] = os.path.join(self.tmp.name, "data")
        self.addCleanup(lambda: os.environ.__setitem__("BITCOMPOSER_DATA_DIR", old) if old is not None
                        else os.environ.pop("BITCOMPOSER_DATA_DIR", None))
        self.addCleanup(packfile.unload, "test_quest")

        class Reading(Backend):                                 # the game's vocabulary as ready: the test pack has 9 songs behind it
            @Slot(result=str)
            def vocabularies(self):
                return json.dumps([{"name": "default", "label": "bitComposer", "songs": 67, "ready": True, "kind": "shipped"},
                                   {"name": "library", "label": "your library", "songs": 41, "ready": True, "kind": "library"},
                                   {"name": "pack:test_quest", "label": "Test Quest", "songs": 41, "ready": True, "kind": "pack"}])
        b = Reading(music_dir=self.music, quiet=True, output_kind="null")
        self.addCleanup(b.shutdown)
        src = Path(self.tmp.name) / "made"
        src.mkdir()
        make_pack(src)
        b.add_path(str(src / "pack.json"))
        self.assertEqual([p["name"] for p in b.packs], ["test_quest"])
        warnings = []

        def window():
            eng = QQmlApplicationEngine()
            eng.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
            eng.rootContext().setContextProperty("backend", b)
            eng.setInitialProperties({"still": True})
            eng.load(QUrl.fromLocalFile(str(Path(pkg.__file__).parent / "qml" / "Main.qml")))
            return eng, eng.rootObjects()[0]

        def choose(win, eng, what):                             # a card under WRITTEN FROM, or WRITE FROM IT in LIBRARY
            QQmlExpression(eng.rootContext(), win, f"writeFrom({json.dumps(what)})").evaluate()
            self.pump(0.3)

        def heard(win):
            return win.property("settVocabulary"), win.property("settSound")

        def summary(win, eng):                                  # the line under GENERATE (PySide gives the value and whether it was undefined)
            return QQmlExpression(eng.rootContext(), win, "settingsSummary()").evaluate()[0]

        eng, win = window()
        self.assertEqual(heard(win), ("default", "random"))
        win.setWidth(1100)
        win.setHeight(900)
        win.show()
        win.setProperty("tab", 1)                               # WRITE
        self.pump(0.5)
        def find(item, name):                                   # a Repeater's cards are in the item tree, not the object tree
            if item.objectName() == name:
                return item
            for kid in item.childItems():
                got = find(kid, name)
                if got is not None:
                    return got
            return None
        card = find(win.contentItem(), "writtenFrom:pack:test_quest")
        spot = card.mapToScene(QPointF(card.width() / 2, card.height() - 12)).toPoint()     # low on the card, under its words: the whole
        QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, spot)                           # card is the button (its click area had no height)
        self.pump(0.3)
        self.assertEqual(heard(win), ("pack:test_quest", "test_quest"))     # the game's card: its sounds come with it, and PLAYED ON shows them

        def lit(row):                                           # the buttons of one of PLAYED ON's rows that are lit
            def under(item):
                yield item
                for kid in item.childItems():
                    yield from under(kid)
            return [i.property("text") for i in under(find(win.contentItem(), row)) if i.property("on") is True]
        self.assertEqual((lit("playedOnBuiltIn"), lit("playedOnGames")), ([], ["TEST QUEST"]))
        flags = b.autoFlags()
        self.assertIn("--vocabulary pack:test_quest", flags)
        self.assertIn("--pack-file", flags)
        self.assertNotIn("--pack bit", flags)
        self.assertIn("on Test Quest's sounds", summary(win, eng))
        win.setProperty("settSound", "random")                  # BITCOMPOSER under PLAYED ON: the game's writing on bitComposer's voices
        self.pump(0.3)
        flags = b.autoFlags()
        self.assertIn("--vocabulary pack:test_quest", flags)
        self.assertIn("--pack bit", flags)
        self.assertNotIn("--pack-file", flags)
        self.assertEqual((lit("playedOnBuiltIn"), lit("playedOnGames")), (["BITCOMPOSER"], []))
        self.assertIn("on bitComposer's own voices", summary(win, eng))
        self.assertEqual(json.loads(b.loadUi())["savedRev"], 1)
        choose(win, eng, "default")                             # back to the default: still bitComposer's, and no set need be named
        self.assertEqual(heard(win), ("default", "random"))
        self.assertNotIn("--pack", b.autoFlags())
        choose(win, eng, "pack:test_quest")
        choose(win, eng, "library")                             # your library: each song on the sounds of the game its band is taken from
        self.assertEqual(heard(win), ("library", "each-game"))
        flags = b.autoFlags()
        self.assertIn("--vocabulary library", flags)
        self.assertNotIn("--pack", flags)                       # no set named: the writer finds each song's own game's pack
        self.assertEqual((lit("playedOnBuiltIn"), lit("playedOnGames")), ([], ["EACH SONG'S OWN GAME"]))
        self.assertIn("on each song's own game's sounds", summary(win, eng))
        win.setProperty("settSound", "random")                  # BITCOMPOSER under PLAYED ON: the library's songs on bitComposer's voices
        self.pump(0.3)
        self.assertIn("--pack bit", b.autoFlags())
        self.assertEqual((lit("playedOnBuiltIn"), lit("playedOnGames")), (["BITCOMPOSER"], []))
        self.assertIn("on bitComposer's own voices", summary(win, eng))
        win.setProperty("settSound", "each-game")
        self.pump(0.3)
        choose(win, eng, "default")                             # leaving your library with PLAYED ON still on its own: back to bitComposer's
        self.assertEqual(heard(win), ("default", "random"))
        self.assertNotIn("--pack", b.autoFlags())
        choose(win, eng, "library")
        win.setProperty("settSound", "test_quest")              # the game's sounds chosen for another vocabulary are that choice: they stay
        self.pump(0.3)
        choose(win, eng, "default")
        self.assertEqual(heard(win), ("default", "test_quest"))
        self.assertIn("--pack-file", b.autoFlags())
        win.close()
        del eng, win

        # settings saved before: a game's vocabulary with BITCOMPOSER lit played on the game's samples, so the game is lit
        b.saveUi(json.dumps({"settVocabulary": "pack:test_quest", "settSound": "random"}))
        eng, win = window()
        self.assertEqual(heard(win), ("pack:test_quest", "test_quest"))
        win.close()
        del eng, win
        b.saveUi(json.dumps({"settGenerator": "classic", "settVocabulary": "pack:test_quest", "settSound": "genesis"}))
        eng, win = window()                                     # Classic's own pick of a sound is left as it was
        self.assertEqual(heard(win), ("pack:test_quest", "genesis"))
        win.close()
        del eng, win
        b.saveUi(json.dumps({"savedRev": 1, "settVocabulary": "library", "settSound": "random"}))
        eng, win = window()                                     # your library saved before it had its own sounds: on bitComposer's, and stays
        self.assertEqual(heard(win), ("library", "random"))
        win.setProperty("settSeed", "7")
        self.pump(0.3)
        self.assertIn("--pack bit", b.autoFlags())
        win.close()
        del eng, win
        b.saveUi(json.dumps({"savedRev": 1, "settVocabulary": "library", "settSound": "each-game"}))
        eng, win = window()                                     # and saved on its own: its own when the window opens again
        self.assertEqual(heard(win), ("library", "each-game"))
        win.setProperty("settSeed", "7")
        self.pump(0.3)
        self.assertNotIn("--pack", b.autoFlags())
        win.close()
        del eng, win
        b.saveUi(json.dumps({"savedRev": 1, "settVocabulary": "pack:test_quest", "settSound": "random"}))
        eng, win = window()                                     # saved since: BITCOMPOSER was chosen, and stays
        self.assertEqual(heard(win), ("pack:test_quest", "random"))
        win.setProperty("settSeed", "7")                        # any change sends the flags
        self.pump(0.3)
        self.assertIn("--pack bit", b.autoFlags())
        self.assertEqual(warnings, [])
        win.close()
        del eng, win

    def test_a_small_vocabulary_is_offered_behind_a_warning(self):
        """A vocabulary with fewer songs behind it than the count asks for was not offered at all: its card under WRITE
        could not be pressed and LIBRARY had no WRITE FROM IT, so a game of 34 songs could be read and never written
        from. It is offered now as small: the card says so, a press shows the warning on the card and changes nothing,
        CANCEL takes the warning back, WRITE FROM IT ANYWAY picks it with its sounds, LIBRARY's WRITE FROM IT goes to
        the card and asks there, and once picked it stays picked when the window opens again."""
        import json
        from pathlib import Path
        from PySide6.QtCore import QUrl, Slot
        from PySide6.QtQml import QQmlApplicationEngine
        import bitcomposer.player as pkg
        from bitcomposer.packs import packfile
        from bitcomposer.player.backend import Backend
        from test_library import make_pack
        old = os.environ.get("BITCOMPOSER_DATA_DIR")
        os.environ["BITCOMPOSER_DATA_DIR"] = os.path.join(self.tmp.name, "data")
        self.addCleanup(lambda: os.environ.__setitem__("BITCOMPOSER_DATA_DIR", old) if old is not None
                        else os.environ.pop("BITCOMPOSER_DATA_DIR", None))
        self.addCleanup(packfile.unload, "test_quest")

        class Reading(Backend):                                 # a game of 34 songs and a library of 34: both small
            @Slot(result=str)
            def vocabularies(self):
                return json.dumps([{"name": "default", "label": "bitComposer", "songs": 68, "ready": True, "kind": "shipped"},
                                   {"name": "library", "label": "your library", "songs": 34, "ready": False, "kind": "library"},
                                   {"name": "pack:test_quest", "label": "Test Quest", "songs": 34, "ready": False, "kind": "pack"}])
        b = Reading(music_dir=self.music, quiet=True, output_kind="null")
        self.addCleanup(b.shutdown)
        src = Path(self.tmp.name) / "made"
        src.mkdir()
        make_pack(src)
        b.add_path(str(src / "pack.json"))
        self.assertEqual([p["name"] for p in b.packs], ["test_quest"])
        warnings = []

        def window():
            eng = QQmlApplicationEngine()
            eng.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
            eng.rootContext().setContextProperty("backend", b)
            eng.setInitialProperties({"still": True})
            eng.load(QUrl.fromLocalFile(str(Path(pkg.__file__).parent / "qml" / "Main.qml")))
            win = eng.rootObjects()[0]
            win.setWidth(1100)
            win.setHeight(900)
            win.show()
            return eng, win

        def state(win):
            return win.property("settVocabulary"), win.property("settSound"), win.property("smallAsk")

        def shown(win, name):
            item = _item(win, name)
            return item is not None and bool(item.property("visible"))

        def press(win, name):
            _click(self, win, _item(win, name))
            self.pump(0.3)

        eng, win = window()
        self.assertEqual(win.property("vocabularyOptions").toVariant(), ["default", "library", "pack:test_quest"])
        win.setProperty("tab", 1)                               # WRITE
        self.pump(0.5)
        self.assertFalse(shown(win, "smallSays:pack:test_quest"))
        press(win, "writtenFrom:pack:test_quest")               # the card: nothing is picked, the warning shows on it
        self.assertEqual(state(win), ("default", "random", "pack:test_quest"))
        self.assertTrue(shown(win, "smallSays:pack:test_quest"))
        self.assertIn("34 songs", _item(win, "smallSays:pack:test_quest").property("text"))
        self.assertNotIn("--vocabulary", b.autoFlags())
        press(win, "smallNo:pack:test_quest")                   # CANCEL: as it was
        self.assertEqual(state(win), ("default", "random", ""))
        self.assertFalse(shown(win, "smallSays:pack:test_quest"))
        press(win, "writtenFrom:pack:test_quest")
        press(win, "smallYes:pack:test_quest")                  # WRITE FROM IT ANYWAY: picked, its sounds with it
        self.assertEqual(state(win), ("pack:test_quest", "test_quest", ""))
        self.assertIn("--vocabulary pack:test_quest", b.autoFlags())
        press(win, "writtenFrom:pack:test_quest")               # the card it is writing from asks nothing
        self.assertEqual(state(win), ("pack:test_quest", "test_quest", ""))
        press(win, "writtenFrom:default")                       # a ready one is picked at once
        self.assertEqual(state(win), ("default", "random", ""))

        win.setProperty("tab", 2)                               # LIBRARY: WRITE FROM IT is there for a small one, and asks under WRITE
        self.pump(0.5)
        press(win, "writeFromIt:library")
        self.assertEqual(win.property("tab"), 1)
        self.assertEqual(state(win), ("default", "random", "library"))
        self.assertTrue(shown(win, "smallSays:library"))
        win.setProperty("tab", 0)                               # WRITE left with the warning unanswered: taken back
        self.pump(0.3)
        self.assertEqual(state(win), ("default", "random", ""))
        win.setProperty("tab", 2)
        self.pump(0.5)
        press(win, "writeFromIt:test_quest")
        self.assertEqual((win.property("tab"), win.property("smallAsk")), (1, "pack:test_quest"))
        press(win, "smallYes:pack:test_quest")
        self.assertEqual(state(win), ("pack:test_quest", "test_quest", ""))
        win.close()
        del eng, win

        eng, win = window()                                     # opened again: the small vocabulary accepted is still the one written from
        self.assertEqual(state(win), ("pack:test_quest", "test_quest", ""))
        self.assertIn("--vocabulary pack:test_quest", b.autoFlags())
        self.assertEqual(warnings, [])
        win.close()
        del eng, win

    def test_generate_writes_by_default_and_classic_is_a_setting(self):
        """GENERATE writes from the shipped vocabulary with no choice made: the flags carry only the sounds and the two
        switches, none of Classic's; WRITER set to classic adds --classic and Classic's options come back (phase 6)."""
        from pathlib import Path
        from PySide6.QtCore import QUrl
        from PySide6.QtQml import QQmlApplicationEngine
        import bitcomposer.player as pkg
        warnings = []
        eng = QQmlApplicationEngine()
        eng.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
        eng.rootContext().setContextProperty("backend", self.b)
        eng.setInitialProperties({"still": True})
        eng.load(QUrl.fromLocalFile(str(Path(pkg.__file__).parent / "qml" / "Main.qml")))
        win = eng.rootObjects()[0]
        self.assertEqual(win.property("settGenerator"), "bitcomposer")
        self.assertEqual(win.property("vocabularyOptions").toVariant(), ["default"])      # nothing imported: no FROM row to show
        win.setProperty("settTempo", "fast")
        win.setProperty("settSound", "mana")
        win.setProperty("settCarryTheme", True)
        self.pump(0.3)
        flags = self.b.autoFlags()
        self.assertNotIn("--vocabulary", flags)
        self.assertNotIn("--classic", flags)
        self.assertNotIn("--pack", flags)                       # the writer plays on its own set unless a game of yours is chosen
        self.assertIn("--carry-theme", flags)
        self.assertNotIn("--tempo", flags)                      # Classic's options do not apply to the writer
        win.setProperty("settGenerator", "classic")
        self.pump(0.3)
        flags = self.b.autoFlags()
        self.assertIn("--classic", flags)
        self.assertIn("--tempo fast", flags)
        self.assertNotIn("--carry-theme", flags)
        self.assertEqual(warnings, [])
        win.close()

    def test_panels_open_inside_the_window(self):
        """SET and MIX opened after start leave the window's size alone (it
        grew before, off the bottom of a Wayland screen, and flashed) and
        scroll the opened panel into view."""
        from pathlib import Path
        from PySide6.QtCore import QObject, QUrl
        from PySide6.QtQml import QQmlApplicationEngine
        from PySide6.QtQuick import QQuickWindow  # noqa: F401
        import bitcomposer.player as pkg
        warnings = []
        eng = QQmlApplicationEngine()
        eng.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
        self.b.set_screen(1920, 1152)
        eng.rootContext().setContextProperty("backend", self.b)
        eng.setInitialProperties({"still": True})
        eng.load(QUrl.fromLocalFile(str(Path(pkg.__file__).parent / "qml" / "Main.qml")))
        win = eng.rootObjects()[0]
        self.b.playIndex(0)
        win.show()
        self.assertTrue(self.pump(3, lambda: win.property("_sized")))
        self.pump(0.5)
        size = (win.width(), win.height())
        self.assertLess(win.height(), 1152 - 64)          # panels closed: the content, not the screen
        scroll = win.findChild(QObject, "scroll")
        win.setProperty("showSettings", True)
        self.pump(0.5)
        win.setProperty("showMaster", True)
        self.pump(0.6)
        self.assertEqual((win.width(), win.height()), size)
        self.assertGreater(win.property("contentH"), win.height())
        mix = win.findChild(QObject, "masterPanel")          # MIX is in view (2.0 puts the panels at the top, so no scroll is needed)
        self.assertTrue(mix.property("visible"))
        top = mix.property("y") - scroll.property("contentY")
        self.assertGreaterEqual(top, 0)
        self.assertLess(top + mix.property("height"), win.height())
        self.assertEqual(warnings, [])
        win.close()
        del eng

    def _window(self, b, warnings, width=None, height=None):
        from pathlib import Path
        from PySide6.QtCore import QUrl
        from PySide6.QtQml import QQmlApplicationEngine
        from PySide6.QtQuick import QQuickWindow  # noqa: F401
        import bitcomposer.player as pkg
        eng = QQmlApplicationEngine()
        eng.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
        eng.rootContext().setContextProperty("backend", b)
        eng.setInitialProperties({"still": True})
        eng.load(QUrl.fromLocalFile(str(Path(pkg.__file__).parent / "qml" / "Main.qml")))
        win = eng.rootObjects()[0]
        if width:
            win.setWidth(width)
            win.setHeight(height)
        return eng, win

    def _a_game(self):
        """A pack in a data folder of the test's own, and a backend whose vocabularies are the default and each pack's
        own as ready (the test pack has too few songs for a real one), counting how often the window reads them."""
        import json
        import shutil
        from pathlib import Path
        from PySide6.QtCore import Slot
        from bitcomposer.packs import packfile
        from bitcomposer.player.backend import Backend
        from test_library import make_pack
        old = os.environ.get("BITCOMPOSER_DATA_DIR")
        os.environ["BITCOMPOSER_DATA_DIR"] = os.path.join(self.tmp.name, "data")
        self.addCleanup(lambda: os.environ.__setitem__("BITCOMPOSER_DATA_DIR", old) if old is not None
                        else os.environ.pop("BITCOMPOSER_DATA_DIR", None))

        class Reading(Backend):
            reads = 0

            @Slot(result=str)
            def vocabularies(self):
                Reading.reads += 1
                return json.dumps([{"name": "default", "label": "bitComposer", "songs": 67, "ready": True, "kind": "shipped"}]
                                  + [{"name": "pack:" + p["name"], "label": p["label"], "songs": 41, "ready": True, "kind": "pack"}
                                     for p in self.packs])
        b = Reading(music_dir=self.music, quiet=True, output_kind="null")
        self.addCleanup(shutil.rmtree, self.tmp.name, True)       # last: the shutdown saves into it after tearDown removed it
        self.addCleanup(b.shutdown)
        src = Path(self.tmp.name) / "made"
        src.mkdir()
        make_pack(src)
        self.addCleanup(packfile.unload, "test_quest")
        b.add_path(str(src / "pack.json"))
        self.assertEqual([p["name"] for p in b.packs], ["test_quest"])
        return b, Reading

    def test_a_music_folder_that_cannot_be_reached_still_opens_the_player(self):
        """A saved music folder that cannot be made (a drive not plugged in) raised in Backend(), and launched from the
        menu the player never opened. It opens on another folder, and the footer and the folder's line say so; REFRESH
        once the folder is back goes back to it."""
        import json
        import shutil
        from pathlib import Path
        from unittest import mock
        from bitcomposer.player.backend import Backend
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("BITCOMPOSER_MUSIC_DIR", None)                  # which would win over the saved folder
        blocker = os.path.join(self.tmp.name, "unplugged")
        open(blocker, "w").close()
        os.makedirs(os.path.dirname(engine.state_file()), exist_ok=True)
        with open(engine.state_file(), "w") as fh:
            json.dump({"music_dir": os.path.join(blocker, "Music")}, fh)
        default = Path(self.tmp.name) / "default"
        with mock.patch.object(engine, "default_music_dir", lambda: default):
            b = Backend(quiet=True, output_kind="null")
        self.addCleanup(shutil.rmtree, self.tmp.name, True)           # last: the shutdown saves into it after tearDown removed it
        self.addCleanup(b.shutdown)
        self.assertEqual(b.player.music_dir, default)
        self.assertIn("cannot reach", b.notice)
        self.assertTrue(b.state["unreachableDir"].endswith(os.path.join("unplugged", "Music")))
        warnings = []
        eng, win = self._window(b, warnings)
        line = _item(win, "musicDirLine")
        self.assertIn("in place of " + b.state["unreachableDir"] + ", which cannot be reached", line.property("text"))
        os.remove(blocker)
        b.rescan()
        self.pump(0.2)
        self.assertEqual(b.state["unreachableDir"], "")
        self.assertNotIn("in place of", line.property("text"))
        self.assertIn("is back", b.notice)
        self.assertEqual(warnings, [])
        win.close()
        del eng, win

    def test_the_player_clears_what_a_stopped_import_left_as_it_starts(self):
        """A quit or a crash during an import leaves its stage beside the packs; the player clears it as it starts, when
        no import of its runs. A quiet Backend (a screenshot run, a test) leaves it: it may share the folder with a
        player that is importing."""
        import contextlib
        import io
        from unittest import mock
        from bitcomposer.packs import library
        from bitcomposer.player.backend import Backend
        env = mock.patch.dict(os.environ, {"BITCOMPOSER_DATA_DIR": os.path.join(self.tmp.name, "data")})
        env.start()
        self.addCleanup(env.stop)
        stage = library.packs_dir() / ".import-game_spc"
        stage.mkdir(parents=True)
        (library.packs_dir() / ".import-game_spc.progress").write_text("stage reading the songs\n")
        quiet = Backend(music_dir=self.music, quiet=True, output_kind="null")
        quiet.shutdown()
        self.assertTrue(stage.is_dir())
        with contextlib.redirect_stderr(io.StringIO()):
            b = Backend(music_dir=self.music, output_kind="null")
            b.shutdown()
        self.assertEqual(list(library.packs_dir().iterdir()), [])

    def test_an_import_s_progress_leaves_the_vocabularies_and_the_packs_alone(self):
        """An import's progress has a signal of its own. On packsChanged, every progress line had the window read every
        vocabulary again (each pack file parsed several times) and build LIBRARY's panels anew, which wiped a name being
        typed into RENAME. The packs changing still does both."""
        from types import SimpleNamespace
        from bitcomposer.translate import pack
        b, Reading = self._a_game()
        warnings = []
        eng, win = self._window(b, warnings, 1100, 900)
        win.show()
        win.setProperty("tab", 2)
        win.setProperty("packRenaming", "test_quest")
        self.pump(0.3)
        _item(win, "renameField:test_quest").setProperty("text", "half typed")
        before = Reading.reads
        b._import_state = dict(b._import_state, busy=True, name="next_game")   # as import_from leaves it, with no worker
        b._import_stage(pack.READING)
        for i in range(1, 21):
            b._import_progress(i, 20)
            self.pump(0.02)
        self.assertEqual(Reading.reads, before)                            # 21 more on packsChanged: one a line
        self.assertEqual(_item(win, "importCount").property("text"), "20 of 20 songs")   # the progress still shows
        self.assertEqual(_item(win, "renameField:test_quest").property("text"), "half typed")
        b._import = SimpleNamespace(songs=20, notes=[])
        b._import_done("next_game", "")                                    # the import's end: the packs are read again
        self.pump(0.2)
        self.assertGreater(Reading.reads, before)
        self.assertFalse(_item(win, "importBar").property("visible"))
        self.assertEqual(warnings, [])
        win.close()
        del eng, win

    def test_what_an_import_went_on_without_is_said_beside_its_end(self):
        """A step the import went on without (here the library's count) is said in the footer beside "imported ...". A
        game's first import left "your library" uncounted, and the window said only that the game was imported: the
        worker said the rest on its standard output, which the player throws away."""
        from pathlib import Path
        from unittest import mock
        from bitcomposer.packs import library
        b, _ = self._a_game()
        src = Path(self.tmp.name) / "made"
        lines = ("stage reading the songs\nprogress 2 2\nstage counting the library's vocabulary\n"
                 "note the vocabulary was not counted: ValueError: cannot convert float NaN to integer\n")

        class Worker(library.Import):                                      # the worker's progress file, and its pack
            def command(self):
                return [sys.executable, "-c", f"import shutil, sys\nopen(sys.argv[2], 'a').write({lines!r})\n"
                        f"shutil.copytree({str(src)!r}, sys.argv[1])", str(self.stage), str(self.progress)]
        with mock.patch.object(library, "Import", Worker), mock.patch.object(library, "can_import", lambda: True):
            b.import_from(str(src))
            self.assertTrue(self.pump(20, lambda: not b.importState["busy"]))
        self.assertEqual(b.notice, "imported made_spc: 2 songs read; the vocabulary was not counted: ValueError: cannot convert float NaN to integer")
        self.assertIn("made_spc", [p["name"] for p in b.packs])

    def test_renaming_a_pack_keeps_what_used_it(self):
        """RENAME leaves WRITTEN FROM, PLAYED ON and SOUNDS on the pack under its new name. The packs change inside the
        rename, and their handlers had put WRITTEN FROM back to the default and closed the pack in SOUNDS before SAVE's
        handler looked at them."""
        import json
        from PySide6.QtQml import QQmlExpression
        from bitcomposer.packs import packfile
        b, _ = self._a_game()
        self.addCleanup(packfile.unload, "new_quest")
        warnings = []
        eng, win = self._window(b, warnings, 1100, 900)
        win.show()
        QQmlExpression(eng.rootContext(), win, 'writeFrom("pack:test_quest")').evaluate()
        win.setProperty("packOpen", "test_quest")
        win.setProperty("tab", 2)
        win.setProperty("packRenaming", "test_quest")
        self.pump(0.3)
        heard = lambda: tuple(win.property(k) for k in ("settVocabulary", "settSound", "packOpen"))   # noqa: E731
        self.assertEqual(heard(), ("pack:test_quest", "test_quest", "test_quest"))
        _item(win, "renameField:test_quest").setProperty("text", "New_Quest ")
        _click(self, win, _item(win, "renameSave:test_quest"))
        self.pump(0.3)
        self.assertEqual([p["name"] for p in b.packs], ["new_quest"])
        self.assertEqual(heard(), ("pack:new_quest", "new_quest", "new_quest"))
        flags = b.autoFlags()
        self.assertIn("--vocabulary pack:new_quest", flags)
        self.assertIn(os.path.join("new_quest", "pack.json"), flags)
        self.assertEqual(json.loads(b.loadUi())["settVocabulary"], "pack:new_quest")
        self.assertEqual(warnings, [])
        win.close()
        del eng, win

    def test_a_saved_vocabulary_that_is_gone_falls_back_to_the_default(self):
        """A game's vocabulary saved as WRITTEN FROM and gone by the next start (deleted, renamed outside the player)
        stayed chosen: every GENERATE and AUTO failed on it. It falls back to the default at start, saved so, AUTO's
        settings too, and says nothing; one that is there stays."""
        import json
        b, _ = self._a_game()
        warnings = []
        b.saveUi(json.dumps({"savedRev": 1, "settVocabulary": "pack:deleted_game", "settSound": "random"}))
        b.player.set_auto_generate(False, "--vocabulary pack:deleted_game --carry-theme --band-returns")
        eng, win = self._window(b, warnings)
        self.pump(0.2)
        self.assertEqual(win.property("settVocabulary"), "default")
        self.assertEqual(json.loads(b.loadUi())["settVocabulary"], "default")
        self.assertNotIn("--vocabulary", b.autoFlags())
        with open(engine.state_file()) as fh:
            self.assertNotIn("--vocabulary", json.load(fh)["auto_generate_settings"])
        win.close()
        del eng, win
        b.saveUi(json.dumps({"savedRev": 1, "settVocabulary": "pack:test_quest", "settSound": "random"}))
        eng, win = self._window(b, warnings)
        self.pump(0.2)
        self.assertEqual(win.property("settVocabulary"), "pack:test_quest")
        self.assertEqual(warnings, [])
        win.close()
        del eng, win

    def test_the_update_download_has_a_way_out(self):
        """The Windows build's update screen while it downloads the installer: STOP ends the download and CLOSE then
        leaves the screen. It had no button while it ran and closeUpdate refused, so a stalled download held the
        window until the player was quit from the tray."""
        from unittest import mock
        from bitcomposer.player import update as u
        b, warnings = self.b, []
        with mock.patch.object(u, "install_kind", lambda: "frozen"):
            eng, win = self._window(b, warnings, 1100, 900)
            win.show()
            b.offer({"version": "9.9.9", "tag": "v9.9.9", "page": "p", "installer": "https://example.invalid/setup.exe"})
            b.applyUpdate()
            self.pump(0.3)
            stop_button = _item(win, "updateStop")
            self.assertFalse(stop_button.property("visible"))           # asking first: LATER and UPDATE NOW

            def fake(rel, report, restart=None, stop=None):
                report("downloading", 0.0)
                report("download stopped; the player is unchanged" if stop.wait(10) else "never stopped", None)
                return False
            with mock.patch.object(u, "apply_update", fake):
                b.confirmUpdate()
                self.assertTrue(self.pump(3, lambda: b.updateLog == ["downloading"]))
                self.assertEqual(b.updateState, "running")
                self.assertTrue(stop_button.property("visible"))
                b.closeUpdate()                                            # no way out but STOP while it runs
                self.assertEqual(b.updateState, "running")
                _click(self, win, stop_button)
                self.assertTrue(self.pump(3, lambda: b.updateState == "failed"))
            self.assertEqual(b.updateLog[-1], "download stopped; the player is unchanged")
            self.assertFalse(stop_button.property("visible"))
            b.closeUpdate()
            self.pump(0.2)
            self.assertEqual(b.updateState, "")
        self.assertEqual(warnings, [])
        win.close()
        del eng, win

    def test_with_no_sound_device_the_footer_says_so_until_a_song_plays(self):
        """GENERATE with no sound device said "composed ..." over the audio error, as if the song were playing; it says
        the song was written and cannot be played, and why. An audio error stayed in the footer while a song played
        again; it goes once one plays."""
        from unittest import mock
        from bitcomposer.player.audio import OutputUnavailable
        b = self.b

        def none(rate, kind):
            raise OutputUnavailable("waveOutOpen failed (2)")
        with mock.patch.object(engine, "make_output", none):
            b.playIndex(1)
            self.assertEqual(b.notice, "waveOutOpen failed (2)")
            b.generate("--classic --sound chip -s 9")
            self.assertTrue(self.pump(60, lambda: not b.state["generating"]))
            self.pump(0.2)
            self.assertEqual(b.state["status"], "Stopped")
            self.assertTrue(b.state["file"].startswith("(auto) "))
            self.assertEqual(b.notice, f"composed {b.state['file']}, but it cannot be played: waveOutOpen failed (2)")
        b.playPause()                                                  # the device back: the song plays
        self.assertTrue(self.pump(2, lambda: b.state["status"] == "Playing"))
        self.pump(0.2)
        self.assertEqual(b.notice, "")
        b.stop()
        with mock.patch.object(engine, "make_output", none):
            b.playPause()
            self.assertEqual(b.notice, "waveOutOpen failed (2)")
        b.playPause()
        self.assertTrue(self.pump(2, lambda: b.state["status"] == "Playing"))
        self.pump(0.2)
        self.assertEqual(b.notice, "")
        b.notify("something else")                                     # a line said since is not the error's to clear
        b.stop()
        b.playPause()
        self.pump(0.2)
        self.assertEqual(b.notice, "something else")

    def test_what_is_said_of_a_song_waits_for_its_output_to_open(self):
        """The output opens on the decode thread, after PLAY has returned. A device that refuses it is said as before,
        and GENERATE says the song it wrote cannot be played and why, as when the open was PLAY's own ("composed" alone
        was once said over it). An audio error stays in the footer while an output is still opening, and goes once one
        has opened. GENERATE waits for the open to say "composed", and a STOP during it does not make the song one that
        cannot be played."""
        from unittest import mock
        from bitcomposer.player.audio import OutputUnavailable
        b, outs = self.b, []

        def opening(fails=None):
            def make(rate, kind):
                outs.append(EngineHeadless.Opening(fails))
                return outs[-1]
            return make
        with mock.patch.object(engine, "make_output", opening(OutputUnavailable("no sound device (2)"))):
            b.playIndex(1)
            self.pump(0.1)
            self.assertEqual((b.state["status"], b.notice), ("Playing", ""))
            outs[-1].go.set()
            self.assertTrue(self.pump(2, lambda: b.notice == "no sound device (2)" and b.state["status"] == "Stopped"))
            b.generate("--classic --sound chip -s 9")
            self.assertTrue(self.pump(60, lambda: not b.state["generating"]))
            outs[-1].go.set()
            self.assertTrue(self.pump(2, lambda: b.state["status"] == "Stopped"))
            self.pump(0.2)
            self.assertTrue(b.state["file"].startswith("(auto) "))
            self.assertEqual(b.notice, f"composed {b.state['file']}, but it cannot be played: no sound device (2)")
        with mock.patch.object(engine, "make_output", opening()):
            b.playPause()                                               # the device back, slow to answer
            self.pump(0.3)
            self.assertEqual(b.state["status"], "Playing")
            self.assertTrue(b.notice.endswith("no sound device (2)"))   # not opened yet: still true
            outs[-1].go.set()
            self.assertTrue(self.pump(2, lambda: b.notice == ""))
            b.generate("--classic --sound chip -s 10")
            self.assertTrue(self.pump(60, lambda: not b.state["generating"]))
            self.pump(0.2)
            self.assertFalse(b.notice.startswith("composed"))          # not said while its output is still opening
            outs[-1].go.set()
            self.assertTrue(self.pump(2, lambda: b.notice.startswith("composed ")))
            self.assertEqual(b.notice, f"composed {b.state['file']}")
            b.generate("--classic --sound chip -s 11")
            self.assertTrue(self.pump(60, lambda: not b.state["generating"]))
            b.stop()                                                    # STOP while it opens
            self.assertEqual(b.notice, f"composed {b.state['file']}")
            outs[-1].go.set()
            self.pump(0.3)
            self.assertEqual((b.state["status"], b.notice), ("Stopped", f"composed {b.state['file']}"))

    def test_keep_on_a_deleted_song_says_what_went_wrong(self):
        """KEEP on a song deleted since the folder was read said "nothing to keep" over the engine's own message."""
        b = self.b
        os.remove(os.path.join(self.music, "Fresh (auto).it"))
        b.keep(0)
        self.assertEqual(b.notice, "cannot keep Fresh (auto).it: it is not in the folder any more")
        b.keep(5)
        self.assertEqual(b.notice, "nothing to keep")

    def test_a_folder_chosen_clears_the_line_about_the_one_that_cannot_be_reached(self):
        """The footer's "cannot reach ..." stayed after FOLDER chose another folder; it goes, and the folder's line with
        it. A line said since stays."""
        import json
        import shutil
        from pathlib import Path
        from unittest import mock
        from bitcomposer.player.backend import Backend
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("BITCOMPOSER_MUSIC_DIR", None)
        blocker = os.path.join(self.tmp.name, "unplugged")
        open(blocker, "w").close()
        os.makedirs(os.path.dirname(engine.state_file()), exist_ok=True)
        with open(engine.state_file(), "w") as fh:
            json.dump({"music_dir": os.path.join(blocker, "Music")}, fh)
        with mock.patch.object(engine, "default_music_dir", lambda: Path(self.tmp.name) / "default"):
            b = Backend(quiet=True, output_kind="null")
        self.addCleanup(shutil.rmtree, self.tmp.name, True)           # last: the shutdown saves into it after tearDown removed it
        self.addCleanup(b.shutdown)
        self.assertIn("cannot reach", b.notice)
        b.player.set_music_dir(Path(self.music))                       # what FOLDER's dialog does
        self.pump(0.2)
        self.assertEqual(b.state["unreachableDir"], "")
        self.assertEqual(b.notice, "")
        self.assertEqual(len(b.playlist), 2)
        b.notify("version 9.9.9 is out")
        b.player.set_music_dir(Path(self.music))
        self.pump(0.2)
        self.assertEqual(b.notice, "version 9.9.9 is out")

    def test_an_add_s_error_goes_when_the_next_add_begins(self):
        """A pack that could not be added left its error in the footer through the next ADD, its "replace?" and its
        cancel. The next ADD clears it; any other line stays."""
        from pathlib import Path
        b, _ = self._a_game()
        bad = Path(self.tmp.name) / "notapack.zip"
        bad.write_bytes(b"PK\x03\x04 not a zip at all")
        b.add_path(str(bad))
        self.assertIn("notapack.zip", b.notice)
        b.addPack()                                                    # ADD again: its dialog opens
        self.assertEqual(b.notice, "")
        b.add_path(str(Path(self.tmp.name) / "made" / "pack.json"))    # the same pack again: "replace?", then cancelled
        self.assertEqual(b.importState["pendingAdd"], "test_quest")
        b.confirmReplace(False)
        self.assertEqual(b.notice, "")
        self.assertEqual([p["name"] for p in b.packs], ["test_quest"])
        b.notify("kept as Song.it")
        b.addPack()
        self.assertEqual(b.notice, "kept as Song.it")

    def test_a_seed_typed_without_enter_is_the_one_written(self):
        """The seed field applied its text on Enter or when it lost focus, and WRITE AND PLAY takes no focus: a seed typed
        and then the button wrote a song drawn at random. WRITE AND PLAY, GENERATE and AUTO take the field as it is."""
        from PySide6.QtCore import Qt, Slot
        from PySide6.QtQml import QQmlExpression
        from PySide6.QtTest import QTest
        from bitcomposer.player.backend import Backend

        class Asked(Backend):                                          # what the buttons ask for, nothing written
            asked = []

            @Slot(str)
            def generate(self, flags):
                Asked.asked.append(flags)

            @Slot(bool, str)
            def setAutoGenerate(self, enabled, flags):
                Asked.asked.append(flags)
        b = Asked(music_dir=self.music, quiet=True, output_kind="null")
        self.addCleanup(b.shutdown)
        warnings = []
        eng, win = self._window(b, warnings, 1100, 900)
        win.show()
        win.requestActivate()
        win.setProperty("tab", 1)                                      # WRITE
        self.pump(0.5)
        field = _item(win, "seedField")
        _click(self, win, field)
        for key in (Qt.Key_4, Qt.Key_1):                               # typed, as the keyboard sends it
            QTest.keyClick(win, key)
        self.pump(0.2)
        self.assertEqual(field.property("text"), "41")
        self.assertEqual(win.property("settSeed"), "")                 # typed, no Enter: not applied yet
        _click(self, win, _item(win, "writeAndPlay"))
        self.pump(0.2)
        self.assertIn("-s 41", Asked.asked[-1])
        self.assertEqual(win.property("settSeed"), "41")               # and kept, as Enter would have
        win.setProperty("tab", 0)                                      # PLAY: GENERATE, the field out of sight
        self.pump(0.3)
        field.setProperty("text", "7")                                 # a text the field has not applied
        _click(self, win, _item(win, "generate"))
        self.pump(0.2)
        self.assertIn("-s 7", Asked.asked[-1])
        field.setProperty("text", "")                                  # blank draws one
        QQmlExpression(eng.rootContext(), win, "toggleAutoGenerate()").evaluate()
        self.pump(0.2)
        self.assertNotIn(" -s ", Asked.asked[-1])
        self.assertEqual(warnings, [])
        win.close()
        del eng, win

    def test_the_header_keeps_its_screens_on_one_row_with_update(self):
        """At the window's starting width (760) UPDATE, named with its version, beside the version wrapped the header's
        four screens to two rows. UPDATE takes the version's room and the header's items stand closer while it shows."""
        from pathlib import Path
        from PySide6.QtGui import QFontDatabase
        import bitcomposer.player as pkg
        for f in sorted((Path(pkg.__file__).parent / "fonts").glob("*.ttf")):   # the window's own fonts, as app.py loads them
            font = QFontDatabase.addApplicationFont(str(f))
            self.addCleanup(QFontDatabase.removeApplicationFont, font)
        b = self.b
        b.set_screen(1920, 1032)
        warnings = []
        eng, win = self._window(b, warnings)
        win.show()
        self.pump(0.5)
        self.assertEqual(win.width(), 760)
        tabs, update = _item(win, "tabs"), _item(win, "updateButton")
        row = max(t.height() for t in tabs.childItems() if t.isVisible())
        self.assertEqual(tabs.height(), row)
        b.offer({"version": "2.3.0rc1", "tag": "v2.3.0rc1", "page": "p", "installer": None})
        self.pump(0.3)
        self.assertTrue(update.isVisible())
        self.assertEqual(tabs.height(), row)                           # 80: SOUNDS on a second row
        self.assertEqual(update.property("text"), "UPDATE")
        b._updating = True                                             # while it runs: dimmed, the same width
        b.updateChanged.emit()
        self.pump(0.2)
        self.assertEqual(tabs.height(), row)
        self.assertAlmostEqual(update.property("opacity"), 0.45)
        b._updating = False
        self.assertEqual(warnings, [])
        win.close()
        del eng, win

    def _songs_of_a_game(self):
        """A backend whose data folder has a pack recording the songs it was made from (2.3.0), those songs in the
        readings (stand-ins: test_library.keep_song), and a library vocabulary counted over them; the vocabularies the
        backend's own, read from the folder."""
        import json
        import shutil
        from pathlib import Path
        from bitcomposer import vocabularies
        from bitcomposer.packs import library, packfile
        from bitcomposer.player.backend import Backend
        from bitcomposer.translate import store
        from test_library import keep_song, make_pack
        old = os.environ.get("BITCOMPOSER_DATA_DIR")
        os.environ["BITCOMPOSER_DATA_DIR"] = os.path.join(self.tmp.name, "data")
        self.addCleanup(lambda: os.environ.__setitem__("BITCOMPOSER_DATA_DIR", old) if old is not None
                        else os.environ.pop("BITCOMPOSER_DATA_DIR", None))
        b = Backend(music_dir=self.music, quiet=True, output_kind="null")
        self.addCleanup(shutil.rmtree, self.tmp.name, True)       # last: the shutdown saves into it after tearDown removed it
        self.addCleanup(b.shutdown)
        self.addCleanup(packfile.unload, "test_quest")
        src = Path(self.tmp.name) / "made"
        src.mkdir(exist_ok=True)
        make_pack(src)
        db = store.connect()
        for sid in ("a", "b"):
            keep_song(db, sid, "Test Quest")
        db.close()
        b.add_path(str(src))
        why = library.packs_dir() / "test_quest" / library.WHY
        why.write_text(json.dumps({"songs": 2, "game": "Test Quest", library.SONG_IDS: ["a", "b"], "why": {}}))
        tables = dict(vocabularies.raw("default"))
        vocabularies.library_dir().mkdir(parents=True, exist_ok=True)
        vocabularies.library_path().write_text(json.dumps({"source": dict(tables["source"], game="library", label="My library",
                                                                           songs=67, games=["Test Quest"], reader=store.VERSION),
                                                           "tables": tables["tables"]}))
        b._load_packs()
        return b

    def test_deleting_a_games_songs_counts_the_library_off_the_windows_thread(self):
        """YES, AND ITS SONGS and FORGET take the songs out of the readings at once, and count "your library" again in
        the import's worker: the slot returns while it counts, the window's thread goes on answering, and the footer
        says when it is done. Asked again while one count runs, it counts once more after it. While an import runs,
        nothing is deleted."""
        from PySide6.QtCore import QTimer
        from bitcomposer.packs import library
        from bitcomposer.translate import store
        b = self._songs_of_a_game()
        runs = []
        original = library.worker_command

        def slow(args):
            runs.append(args)
            return [sys.executable, "-c", "import time; time.sleep(1.5)"]
        library.worker_command = slow
        self.addCleanup(setattr, library, "worker_command", original)
        b._import = object()                                                # an import running
        b.deletePackAndSongs("test_quest")
        self.assertIn("an import is running", b.notice)
        self.assertEqual([p["name"] for p in b.packs], ["test_quest"])
        b._import = None
        ticks = []
        timer = QTimer()
        timer.setInterval(50)
        timer.timeout.connect(lambda: ticks.append(time.monotonic()))
        timer.start()
        began = time.monotonic()
        b.deletePackAndSongs("test_quest")
        self.assertLess(time.monotonic() - began, 0.5)                     # back at once: the count is the worker's
        self.assertEqual(b.notice, "deleted test_quest and its 2 songs; counting your library again…")
        self.assertTrue(b.libraryCounting)
        self.assertEqual((b.packs, runs), ([], [["--count-library"]]))
        db = store.connect()
        self.assertEqual(db.execute("SELECT count(*) FROM songs").fetchone()[0], 0)
        keep_song = __import__("test_library").keep_song
        keep_song(db, "c", "Gone Quest")                                    # a song an earlier DELETE kept
        db.close()
        b._load_packs()
        self.assertEqual(b.keptSongs, [{"game": "Gone Quest", "songs": 1}])
        b.forgetSongs("Gone Quest")                                         # while the count runs: counted once more after it
        self.assertEqual(b.notice, "forgot 1 song of Gone Quest; counting your library again…")
        self.assertEqual((b.keptSongs, len(runs)), ([], 1))
        self.assertTrue(self.pump(10, lambda: not b.libraryCounting))
        timer.stop()
        self.assertEqual(len(runs), 2)
        self.assertGreater(time.monotonic() - began, 2.9)                   # the two counts, one after the other
        gaps = [y - x for x, y in zip(ticks, ticks[1:])]
        self.assertGreater(len(ticks), 30)
        self.assertLess(max(gaps), 0.5)                                     # the window's thread answered throughout
        self.assertEqual(b.notice, "your library counted again: 67 songs of 1 game")   # the file as it stands (the stand-in count wrote none)
        b.forgetSongs("Gone Quest")
        self.assertEqual(b.notice, "no songs of Gone Quest to forget")
        self.assertEqual(len(runs), 2)

    def test_library_lists_the_songs_an_older_version_read(self):
        """LIBRARY says which games hold songs an older version of the reader read: they are left out of the counts,
        and only importing the game again reads them as this version does. Nothing is listed while every song is
        this version's."""
        from bitcomposer.translate import store
        from test_library import keep_song
        b = self._songs_of_a_game()
        warnings = []
        eng, win = self._window(b, warnings, 1100, 900)
        win.show()
        win.setProperty("tab", 2)
        self.pump(0.5)
        self.assertEqual(b.outdatedSongs, [])
        self.assertFalse(_item(win, "outdatedSongs").isVisible())
        db = store.connect()
        keep_song(db, "o1", "Old Quest", version="14")
        keep_song(db, "o2", "Old Quest", version="14")
        db.close()
        b._load_packs()                                                     # what an import's end, a delete and the window's start do
        self.pump(0.5)
        self.assertEqual(b.outdatedSongs, [{"game": "Old Quest", "songs": 2}])
        self.assertTrue(_item(win, "outdatedSongs").isVisible())
        self.assertEqual(_item(win, "outdated:Old Quest").property("text"), "Old Quest · 2 songs")
        # a library an older release counted is over those songs and is not offered: after an upgrade the window had
        # shown "your library, 41 songs, VOCABULARY READY" above the list of the same songs as left out
        import json
        from bitcomposer import vocabularies
        self.assertIn("library", [v["name"] for v in json.loads(b.vocabularies())])
        self.assertTrue(_item(win, "librarySongs").isVisible())
        old = json.loads(vocabularies.library_path().read_text())
        del old["source"]["reader"]                                         # as 2.3.0 and before wrote it: no reader named
        vocabularies.library_path().write_text(json.dumps(old))
        b._load_packs()
        self.pump(0.5)
        self.assertNotIn("library", [v["name"] for v in json.loads(b.vocabularies())])
        self.assertFalse(_item(win, "librarySongs").isVisible())
        self.assertIsNone(_item(win, "writtenFrom:library"))
        self.assertEqual(warnings, [])
        win.close()
        del eng, win

    def test_library_s_delete_asks_about_its_songs_and_forget_takes_those_kept(self):
        """LIBRARY: DELETE asks "DELETE IT?" YES / YES, AND ITS SONGS / NO, and says what each keeps; YES keeps the
        songs, which are then listed under SONGS KEPT FROM DELETED GAMES with FORGET, and a confirm; FORGET and YES,
        AND ITS SONGS take them out, and "your library" is counted again by the worker (here over no song: its file
        goes), its card on WRITE and in LIBRARY going with it."""
        import json
        from bitcomposer import vocabularies
        from bitcomposer.packs import library
        from bitcomposer.translate import store
        from PySide6.QtCore import QPointF
        b = self._songs_of_a_game()
        warnings = []
        eng, win = self._window(b, warnings)
        win.show()
        win.setProperty("tab", 2)
        self.pump(0.5)
        flick = _item(win, "scroll")
        said = []
        b.noticeChanged.connect(lambda: said.append(b.notice))

        def into_view(item):                                                # the screen scrolled to it: the footer covers what is under the view
            flick.setProperty("contentY", 0)
            self.pump(0.1)
            top = item.mapToItem(flick, QPointF(0, 0)).y()
            flick.setProperty("contentY", max(0.0, top - 60))
            self.pump(0.2)
        kept = _item(win, "keptSongs")
        self.assertFalse(kept.isVisible())                                  # every song is the pack's
        self.assertTrue(_item(win, "librarySongs").isVisible())
        into_view(_item(win, "delete:test_quest"))
        _click(self, win, _item(win, "delete:test_quest"))
        self.pump(0.2)
        yes, songs, says = (_item(win, n + ":test_quest") for n in ("deleteYes", "deleteSongs", "deleteSays"))
        self.assertTrue(yes.isVisible() and songs.isVisible() and says.isVisible())
        self.assertEqual((yes.property("text"), songs.property("text")), ("YES", "YES, AND ITS SONGS"))
        self.assertTrue(yes.property("hot"))
        self.assertFalse(songs.property("hot"))                             # keeping the songs is the default
        self.assertIn("keeps its songs", says.property("text"))
        _click(self, win, yes)
        self.pump(0.3)
        self.assertEqual(b.packs, [])
        self.assertEqual(b.keptSongs, [{"game": "Test Quest", "songs": 2}])
        self.assertTrue(kept.isVisible())
        self.assertFalse(b.libraryCounting)                                 # YES counts nothing: the songs are all there
        into_view(_item(win, "forget:Test Quest"))
        _click(self, win, _item(win, "forget:Test Quest"))
        self.pump(0.2)
        forget = _item(win, "forgetYes:Test Quest")
        self.assertTrue(forget.isVisible())
        _click(self, win, forget)
        self.assertTrue(self.pump(60, lambda: not b.libraryCounting))       # the real worker, over no song
        self.assertEqual(said[-2:], ["forgot 2 songs of Test Quest; counting your library again…",
                                     "your library is empty: no song is left to count, and its vocabulary is gone"])
        self.assertFalse(vocabularies.library_path().exists())
        self.pump(0.3)
        self.assertFalse(kept.isVisible())
        self.assertFalse(_item(win, "librarySongs").isVisible())
        win.setProperty("tab", 1)
        self.pump(0.3)
        self.assertIsNone(_item(win, "writtenFrom:library"))                # WRITE's card for it is gone too
        self.assertIsNotNone(_item(win, "writtenFrom:default"))
        # the same pack again, and YES, AND ITS SONGS
        db = store.connect()
        for sid in ("a", "b"):
            __import__("test_library").keep_song(db, sid, "Test Quest")
        db.close()
        b.add_path(str(__import__("pathlib").Path(self.tmp.name) / "made"))
        (library.packs_dir() / "test_quest" / library.WHY).write_text(json.dumps({"game": "Test Quest", library.SONG_IDS: ["a", "b"]}))
        win.setProperty("tab", 2)
        self.pump(0.3)
        into_view(_item(win, "delete:test_quest"))
        _click(self, win, _item(win, "delete:test_quest"))
        self.pump(0.2)
        _click(self, win, _item(win, "deleteSongs:test_quest"))
        self.assertTrue(self.pump(60, lambda: not b.libraryCounting))
        self.assertEqual(said[-2], "deleted test_quest and its 2 songs; counting your library again…")
        self.assertTrue(said[-1].startswith("your library is empty"))
        self.assertEqual((b.packs, b.keptSongs), ([], []))
        self.assertEqual(warnings, [])
        win.close()
        del eng, win

    def test_library_s_rename_and_replace(self):
        """LIBRARY: RENAME's field takes the keys as it opens, its text selected to type over; RENAME stays where it is,
        where DELETE slid into its place, so a double click on RENAME asked to delete. ADD's "replace?" says CANCEL for
        what it does, where it said KEEP BOTH OFF."""
        from pathlib import Path
        b, _ = self._a_game()
        warnings = []
        eng, win = self._window(b, warnings)
        win.show()
        win.setProperty("tab", 2)
        self.pump(0.5)
        rename, delete = _item(win, "rename:test_quest"), _item(win, "delete:test_quest")
        where = (rename.x(), delete.x())
        _click(self, win, rename)
        self.pump(0.2)
        field = _item(win, "renameField:test_quest")
        self.assertTrue(field.isVisible())
        self.assertTrue(field.property("activeFocus"))
        self.assertEqual(field.property("selectedText"), "test_quest")
        self.assertTrue(rename.isVisible())
        self.assertTrue(rename.property("on"))
        self.assertEqual((rename.x(), delete.x()), where)
        _click(self, win, rename)                                      # a double click's second
        self.pump(0.2)
        self.assertEqual((win.property("packRenaming"), win.property("packConfirm")), ("test_quest", ""))
        _click(self, win, _item(win, "delete:test_quest"))             # DELETE asks, and closes the rename
        self.pump(0.2)
        self.assertEqual((win.property("packRenaming"), win.property("packConfirm")), ("", "test_quest"))
        win.setProperty("packConfirm", "")
        b.add_path(str(Path(self.tmp.name) / "made" / "pack.json"))    # the same pack again
        self.pump(0.2)
        cancel = _item(win, "cancelAdd")
        self.assertTrue(cancel.isVisible())
        self.assertEqual(cancel.property("text"), "CANCEL")
        _click(self, win, cancel)
        self.pump(0.2)
        self.assertEqual(b.importState["pendingAdd"], "")
        self.assertFalse(cancel.isVisible())
        self.assertEqual([p["name"] for p in b.packs], ["test_quest"])
        self.assertEqual(warnings, [])
        win.close()
        del eng, win


    class Tray:
        """A stand-in for the tray icon (QSystemTrayIcon): whether the desktop shows notifications, and those shown."""

        def __init__(self, messages=True):
            self.messages, self.shown = messages, []

        def supportsMessages(self):
            return self.messages

        def icon(self):
            return "the tray's icon"

        def showMessage(self, title, text, icon=None, msecs=10000):
            self.shown.append((title, text, icon))

    def test_every_close_to_the_tray_says_what_the_player_is_doing(self):
        """The line was said at the first close of a session only, in the footer of a window already hidden: it was seen
        only on reopening, and a later close while paused could show the first close's "in the tray". Every close says
        it now, as it is then, in a notification from the tray icon; the footer is left alone."""
        b, tray = self.b, self.Tray()
        b.set_tray(True, tray)
        self.assertTrue(b.trayNote)                                     # on unless turned off
        for start, said in ((lambda: None, "in the tray; quit from its menu"),
                            (lambda: b.player.play(0), "still playing in the tray; quit from its menu"),
                            (lambda: (b.player.play(0), b.player.pause()), "paused in the tray; quit from its menu"),
                            (lambda: None, "in the tray; quit from its menu")):
            b.player.stop()
            start()
            b.hiddenToTray()
            b.hiddenToTray()                                            # and again: every close
            self.assertEqual(tray.shown[-2:], [("bitComposer", said, "the tray's icon")] * 2)
        self.assertEqual(len(tray.shown), 8)
        self.assertNotIn("in the tray", b.notice)
        b.player.stop()

    def test_the_tray_note_can_be_turned_off_and_stays_off(self):
        """SET > TRAY NOTE off: a close to the tray says nothing at all. Saved with the other settings, and read back
        at the next start."""
        import json
        from bitcomposer.player.backend import Backend
        from bitcomposer.player.engine import state_file
        b, tray = self.b, self.Tray()
        b.set_tray(True, tray)
        b.setTrayNote(False)
        self.assertFalse(b.trayNote)
        self.assertEqual(b.notice, "closes to the tray without a word")
        with open(state_file()) as fh:
            self.assertFalse(json.load(fh)["tray_note"])
        b._set_notice("")
        b.player.play(0)
        b.hiddenToTray()
        self.assertEqual((tray.shown, b.notice), ([], ""))
        again = Backend(music_dir=self.music, quiet=True, output_kind="null")   # the player started again
        try:
            self.assertFalse(again.trayNote)
            again.setTrayNote(True)
            self.assertEqual(again.notice, "says what it is doing at each close to the tray")
        finally:
            again.shutdown()
        with open(state_file()) as fh:
            self.assertTrue(json.load(fh)["tray_note"])

    def test_where_the_desktop_shows_no_notifications_the_footer_says_it(self):
        """A desktop that shows no notifications (supportsMessages() false), or no tray icon to show one from: the
        footer line stands in, at every close, as it is then, and TRAY NOTE off stops it too."""
        b = self.b
        for icon in (self.Tray(messages=False), None):
            b.set_tray(True, icon)
            b.player.play(0)
            b.player.pause()
            b.hiddenToTray()
            self.assertEqual(b.notice, "paused in the tray; quit from its menu")
            b.player.stop()
            b.hiddenToTray()                                            # a later close, stopped: its own words
            self.assertEqual(b.notice, "in the tray; quit from its menu")
            if icon is not None:
                self.assertEqual(icon.shown, [])
            b.setTrayNote(False)
            b._set_notice("")
            b.hiddenToTray()
            self.assertEqual(b.notice, "")
            b.setTrayNote(True)

    def test_the_tray_note_is_a_switch_under_set(self):
        """TRAY NOTE sits under SET with LOGIN and UPDATES, an on/off row with its line, shown where there is a tray."""
        b, warnings = self.b, []
        b.set_tray(True, self.Tray())
        eng, win = self._window(b, warnings, 1100, 1600)
        win.show()
        win.setProperty("showSettings", True)
        self.pump(0.3)
        row = _item(win, "trayNoteRow")
        self.assertTrue(row.property("visible"))
        self.assertEqual((row.property("label"), row.property("value")), ("TRAY NOTE", "on"))

        def button(item, text):
            if item.property("text") == text:
                return item
            for kid in item.childItems():
                got = button(kid, text)
                if got is not None:
                    return got
            return None
        _click(self, win, button(row, "OFF"))
        self.pump(0.2)
        self.assertFalse(b.trayNote)
        self.assertEqual(row.property("value"), "off")
        _click(self, win, button(row, "ON"))
        self.pump(0.2)
        self.assertTrue(b.trayNote)
        b.set_tray(False)
        self.pump(0.2)
        self.assertFalse(row.property("visible"))                      # no tray: closing quits, nothing to say
        self.assertEqual(warnings, [])
        win.close()
        del eng, win

    def test_the_update_check_leaves_a_try_update_offer_in_place(self):
        """--try-update offers a file on this machine; the check, answering a few seconds after the start, put
        GitHub's newer release in its place, and UPDATE then installed that. A check's release is still offered where
        nothing else is."""
        from bitcomposer import __version__
        from bitcomposer.player import update as u
        b = self.b
        github = {"version": "99.0.0", "tag": "v99.0.0", "page": "p", "installer": "u"}
        b.offer(u.local_release(os.path.join(self.tmp.name, "bitComposer-setup.exe"), __version__))
        b._checked(github, "")
        self.assertEqual(b._release["tag"], "local")
        self.assertEqual(b.updateVersion, f"{__version__} (test)")
        b._release = None
        b._checked(github, "")
        self.assertEqual(b.updateVersion, "99.0.0")

    def test_a_failed_update_check_is_said_under_set(self):
        """A check that could not say whether a newer release exists says why under SET > UPDATES, in plain words: it
        had said nothing. A check that works again takes it away, and so does turning the check off."""
        import ssl
        import urllib.error
        from unittest import mock
        from bitcomposer.player import update as u
        b, warnings = self.b, []
        self.addCleanup(setattr, u, "last_error", None)
        cert = urllib.error.URLError(ssl.SSLCertVerificationError(
            1, "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: unable to get local issuer certificate (_ssl.c:1018)"))

        def check(error):
            def newer(current, fetch=None, prereleases=False):
                u.last_error = error
                return None
            return newer
        eng, win = self._window(b, warnings, 1100, 900)
        win.show()
        win.setProperty("showSettings", True)
        self.pump(0.3)
        said = _item(win, "updateError")
        self.assertFalse(said.property("visible"))
        with mock.patch.object(u, "newer_release", check(cert)):
            b.start()
            self.assertTrue(self.pump(3, lambda: b.updateError != ""))
        self.pump(0.2)
        self.assertTrue(said.property("visible"))
        self.assertEqual(said.property("text"), "Could not check for updates (the connection to GitHub could not be verified).")
        self.assertEqual(b.updateVersion, "")
        with mock.patch.object(u, "newer_release", check(None)):
            b.start()
            self.assertTrue(self.pump(3, lambda: b.updateError == ""))
        self.pump(0.2)
        self.assertFalse(said.property("visible"))
        with mock.patch.object(u, "newer_release", check(TimeoutError("timed out"))):
            b.start()
            self.assertTrue(self.pump(3, lambda: b.updateError == "GitHub did not answer in time"))
        b.setCheckUpdates(False)
        self.pump(0.2)
        self.assertEqual(b.updateError, "")
        self.assertFalse(said.property("visible"))
        self.assertEqual(warnings, [])
        win.close()
        del eng, win

    def test_the_zip_copy_s_update_opens_the_release_page(self):
        """The Windows zip's UPDATE says it is the copy that runs without installing and offers the release page,
        where the new zip is, in place of UPDATE NOW: it ran the installer, which put a second copy beside it."""
        from unittest import mock
        from bitcomposer.player import update as u
        b, warnings, opened = self.b, [], []
        b.openUrlRequested.connect(opened.append)
        with mock.patch.object(u, "install_kind", lambda: "portable"):
            eng, win = self._window(b, warnings, 1100, 900)
            win.show()
            b.offer({"version": "9.9.9", "tag": "v9.9.9", "page": "https://example.invalid/releases/tag/v9.9.9",
                     "installer": "https://example.invalid/bitComposer-setup.exe"})
            b.applyUpdate()
            self.pump(0.3)
            self.assertEqual(b.updateState, "confirm")
            self.assertFalse(_item(win, "updateNow").property("visible"))
            page = _item(win, "updatePage")
            self.assertTrue(page.property("visible"))
            self.assertTrue(page.property("hot"))
            _click(self, win, page)
            self.pump(0.2)
        self.assertEqual(opened, ["https://example.invalid/releases/tag/v9.9.9"])
        self.assertEqual(b.updateState, "confirm")                      # LATER closes it, as for a checkout
        self.assertEqual(warnings, [])
        win.close()
        del eng, win


class DesktopEntry(unittest.TestCase):
    """The Linux app-menu entry: the first launch of an installed player
    adds it, a moved program is repaired, a removed entry stays removed."""

    def setUp(self):
        from unittest import mock
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.bin = os.path.join(t, "bin")
        os.makedirs(self.bin)
        self.exe = os.path.join(self.bin, "bitcomposer-player")
        open(self.exe, "w").close()
        os.chmod(self.exe, 0o755)
        self.patches = [
            mock.patch.dict(os.environ, {"XDG_DATA_HOME": os.path.join(t, "data"), "XDG_CONFIG_HOME": os.path.join(t, "cfg"),
                                         "PATH": self.bin}),
            mock.patch.object(sys, "argv", [self.exe]),
            mock.patch.object(sys, "platform", "linux"),
        ]
        for p in self.patches:
            p.start()
        os.environ.pop("FLATPAK_ID", None)
        from bitcomposer.player import desktop
        self.d = desktop
        self.entry, self.icon = desktop._paths()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def read(self):
        with open(self.entry) as fh:
            return fh.read()

    def test_first_launch_repair_and_removal(self):
        d = self.d
        self.assertEqual(d.ensure_entry(), "added")
        text = self.read()
        self.assertIn(f"Exec={self.exe}\n", text)
        self.assertIn("Icon=bitcomposer\n", text)
        self.assertIn("StartupWMClass=bitcomposer-player\n", text)
        self.assertTrue(os.path.exists(self.icon))
        self.assertEqual(d.ensure_entry(), "")              # nothing to do the second time
        with open(self.icon, "w") as fh:                     # an older version's icon
            fh.write("<svg/>")
        self.assertEqual(d.ensure_entry(), "icon")
        self.assertEqual(d.ensure_entry(), "")
        # the program moved (a reinstall elsewhere): the entry follows it
        moved = os.path.join(self.tmp.name, "other bin", "bitcomposer-player")
        os.makedirs(os.path.dirname(moved))
        os.rename(self.exe, moved)
        with unittest.mock.patch.object(sys, "argv", [moved]), unittest.mock.patch.dict(os.environ, {"PATH": os.path.dirname(moved)}):
            self.assertEqual(d.ensure_entry(), "repaired")
            self.assertIn(f'Exec="{moved}"\n', self.read())
            self.assertEqual(d.ensure_entry(), "")          # quoted path with a space reads back
        # removed by the user: stays removed until asked for
        self.assertEqual(len(d.remove_entry()), 2)
        self.assertEqual(d.ensure_entry(), "")
        self.assertFalse(os.path.exists(self.entry))

    def test_start_at_login(self):
        from bitcomposer.player import autostart
        self.assertTrue(autostart.supported())
        self.assertFalse(autostart.is_enabled())
        self.assertEqual(autostart.set_enabled(True), "")
        f = os.path.join(os.environ["XDG_CONFIG_HOME"], "autostart", "bitcomposer-player.desktop")
        with open(f) as fh:
            text = fh.read()
        self.assertIn(f"Exec={self.exe} --minimized\n", text)   # in the tray, not the window
        self.assertTrue(autostart.is_enabled())
        self.assertEqual(autostart.set_enabled(False), "")
        self.assertFalse(os.path.exists(f))
        with unittest.mock.patch.object(sys, "argv", ["-m"]):    # a checkout run cannot be started at login
            self.assertFalse(autostart.supported())
            self.assertNotEqual(autostart.set_enabled(True), "")

    def test_install_desktop_needs_an_installed_copy(self):
        """--install-desktop writes the entry for an installed player, and from a checkout says why it does not: the
        entry it wrote there quoted `python -m bitcomposer.player` whole, as one program's path, which no menu can
        start, and it reported success."""
        import contextlib
        import io
        from bitcomposer.player import window
        with unittest.mock.patch.object(self.d, "announce_icons", lambda: None):
            with unittest.mock.patch.object(sys, "argv", ["-m"]), contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(window.install_desktop(), 1)
            self.assertFalse(os.path.exists(self.entry))
            self.assertIn("installed copy", out.getvalue())
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(window.install_desktop(), 0)
            self.assertIn(f"Exec={self.exe}\n", self.read())
            self.assertIn(f"runs {self.exe}", out.getvalue())

    def test_site_icon_is_the_app_icon(self):
        """docs/ is all GitHub Pages serves, so the site keeps a copy of the tile."""
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        self.assertEqual((root / "docs/images/bitcomposer.svg").read_bytes(),
                         (root / "bitcomposer/player/icons/bitcomposer.svg").read_bytes())

    def test_leaves_alone(self):
        d = self.d
        os.makedirs(os.path.dirname(self.entry))
        with open(self.entry, "w") as fh:                    # someone's own entry, no mark
            fh.write("[Desktop Entry]\nExec=/gone/bitcomposer-player\n")
        self.assertEqual(d.ensure_entry(), "")
        self.assertEqual(self.read(), "[Desktop Entry]\nExec=/gone/bitcomposer-player\n")
        os.remove(self.entry)
        with unittest.mock.patch.dict(os.environ, {"FLATPAK_ID": "io.github.CatDogBark.bitComposer"}):
            self.assertEqual(d.ensure_entry(), "")           # a Flatpak ships its own
        with unittest.mock.patch.object(sys, "argv", ["-m"]):
            self.assertEqual(d.ensure_entry(), "")           # python -m from a checkout: a menu cannot start that
        self.assertFalse(os.path.exists(self.entry))


def _have_bus_tools():
    import shutil
    try:
        import jeepney  # noqa: F401
    except ImportError:
        return False
    return shutil.which("dbus-daemon") is not None and sys.platform.startswith("linux")


@unittest.skipUnless(_have_openmpt() and _have_qt() and _have_bus_tools(), "needs libopenmpt, PySide6, jeepney and dbus-daemon")
class MprisOnAPrivateBus(unittest.TestCase):
    """The player as an MPRIS service, driven over a bus of its own the way
    the media keys, the Plasma applet and playerctl drive it."""

    @classmethod
    def setUpClass(cls):
        import subprocess
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        cls.daemon = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--print-address=1"],
                                      stdout=subprocess.PIPE, text=True)
        cls.address = cls.daemon.stdout.readline().strip()

    @classmethod
    def tearDownClass(cls):
        cls.daemon.terminate()
        cls.daemon.wait(5)

    def setUp(self):
        from jeepney.io.blocking import open_dbus_connection
        from bitcomposer.player.backend import Backend
        from bitcomposer.player.mpris import Mpris
        self.tmp = tempfile.TemporaryDirectory()
        self.music = os.path.join(self.tmp.name, "music")
        os.makedirs(self.music)
        os.environ["XDG_CONFIG_HOME"] = os.path.join(self.tmp.name, "cfg")
        compose_and_save(os.path.join(self.music, "One.it"), seed=3, sound="chip")
        compose_and_save(os.path.join(self.music, "Two.it"), seed=4, sound="chip")
        self.b = Backend(music_dir=self.music, quiet=True, output_kind="null")
        self.m = Mpris(self.b, bus=self.address)
        self.assertTrue(self.m.start())
        self.b.mpris = self.m
        self.client = open_dbus_connection(bus=self.address)

    def tearDown(self):
        self.client.close()
        self.b.shutdown()
        self.tmp.cleanup()

    def pump(self, seconds, until=None):
        end = time.time() + seconds
        while time.time() < end:
            self.app.processEvents()
            if until and until():
                return True
            time.sleep(0.02)
        return bool(until and until())

    def call(self, iface, member, sig=None, body=()):
        from jeepney import DBusAddress, new_method_call
        from bitcomposer.player import mpris
        addr = DBusAddress(mpris.PATH, bus_name=mpris.BUS_NAME, interface=iface)
        reply = self.client.send_and_get_reply(new_method_call(addr, member, sig, body), timeout=3)
        return reply.body

    def prop(self, name, iface="org.mpris.MediaPlayer2.Player"):
        (variant,) = self.call("org.freedesktop.DBus.Properties", "Get", "ss", (iface, name))
        return variant

    def test_media_keys_and_what_the_desktop_reads(self):
        from jeepney import MatchRule, message_bus
        from bitcomposer.player import mpris
        self.assertEqual(self.prop("Identity", mpris.ROOT), ("s", "bitComposer"))
        self.assertEqual(self.prop("DesktopEntry", mpris.ROOT), ("s", "bitcomposer-player"))
        self.assertIn("org.mpris.MediaPlayer2.Player", self.call("org.freedesktop.DBus.Introspectable", "Introspect")[0])
        self.assertEqual(self.prop("PlaybackStatus"), ("s", "Stopped"))
        changes = MatchRule(type="signal", interface="org.freedesktop.DBus.Properties", member="PropertiesChanged")
        seeks = MatchRule(type="signal", interface=mpris.PLAYER, member="Seeked")
        self.client.send_and_get_reply(message_bus.AddMatch(changes), timeout=3)
        self.client.send_and_get_reply(message_bus.AddMatch(seeks), timeout=3)
        with self.client.filter(changes) as changed, self.client.filter(seeks) as seeked:
            self.call(mpris.PLAYER, "PlayPause")                          # the play/pause key
            self.assertTrue(self.pump(3, lambda: self.b.state.get("status") == "Playing"))
            sig = self.client.recv_until_filtered(changed, timeout=3)
            self.assertEqual(sig.header.fields[8], "sa{sv}as")          # 8: the signature field
            iface, props, invalidated = sig.body
            self.assertEqual((iface, invalidated), (mpris.PLAYER, []))
            self.assertEqual(props["PlaybackStatus"], ("s", "Playing"))
            meta = props["Metadata"][1]
            self.assertEqual(meta["mpris:trackid"][0], "o")
            self.assertEqual(meta["mpris:length"][0], "x")
            self.assertGreater(meta["mpris:length"][1], 10_000_000)
            self.assertEqual(meta["xesam:artist"][0], "as")
            self.pump(0.6)
            sig_pos, us = self.prop("Position")
            self.assertEqual(sig_pos, "x")
            self.assertGreater(us, 200_000)
            # SetPosition with the current track's id, then the Seeked signal
            tid = self.prop("Metadata")[1]["mpris:trackid"][1]
            self.call(mpris.PLAYER, "SetPosition", "ox", (tid, 30_000_000))
            self.assertTrue(self.pump(3, lambda: self.b.player.position() >= 29.5))   # the seek runs on this (the main) thread
            got = self.client.recv_until_filtered(seeked, timeout=3)
            self.assertAlmostEqual(got.body[0] / 1e6, 30.0, delta=0.5)
            # volume from the desktop's slider, next from the key, pause
            self.call("org.freedesktop.DBus.Properties", "Set", "ssv", (mpris.PLAYER, "Volume", ("d", 0.5)))
            self.assertTrue(self.pump(2, lambda: abs(self.b.state.get("volume", 1) - 0.5) < 1e-6))
            first = self.b.state["file"]
            self.call(mpris.PLAYER, "Next")
            self.assertTrue(self.pump(3, lambda: self.b.state.get("file") != first))
            self.call(mpris.PLAYER, "Pause")
            self.assertTrue(self.pump(3, lambda: self.b.state.get("status") == "Paused"))
            self.call(mpris.PLAYER, "Pause")                              # Pause is not a toggle
            self.pump(0.3)
            self.assertEqual(self.b.state.get("status"), "Paused")
        raised = []
        self.b.raiseRequested.connect(lambda: raised.append(1))
        self.call(mpris.ROOT, "Raise")
        self.assertTrue(self.pump(2, lambda: raised))


def _player_script():
    import shutil
    here = os.path.join(os.path.dirname(sys.executable), "bitcomposer-player")
    return here if os.path.exists(here) else shutil.which("bitcomposer-player")


@unittest.skipUnless(_have_openmpt() and _have_qt() and sys.platform.startswith("linux") and _player_script(),
                     "needs libopenmpt, PySide6 and an installed bitcomposer-player")
class SecondLaunch(unittest.TestCase):
    """A launch while a player already runs hands off to it and quits, but
    puts the app-menu entry back first (a terminal launch beside an older
    player left the menu empty)."""

    def test_entry_written_before_the_hand_off(self):
        import subprocess
        with tempfile.TemporaryDirectory() as t:
            env = dict(os.environ, QT_QPA_PLATFORM="offscreen", XDG_CONFIG_HOME=os.path.join(t, "cfg"),
                       XDG_DATA_HOME=os.path.join(t, "data"), BITCOMPOSER_MUSIC_DIR=os.path.join(t, "music"))
            entry = os.path.join(t, "data", "applications", "bitcomposer-player.desktop")
            flag = os.path.join(t, "cfg", "bitcomposer", "desktop-entry")
            first = subprocess.Popen([_player_script()], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                end = time.time() + 20
                while time.time() < end and not os.path.exists(entry):
                    time.sleep(0.2)
                self.assertTrue(os.path.exists(entry))
                time.sleep(1.0)                                  # the first player is listening by now
                os.remove(entry)
                os.remove(flag)
                second = subprocess.run([_player_script()], env=env, timeout=20, capture_output=True)
                self.assertEqual(second.returncode, 0)
                self.assertTrue(os.path.exists(entry))
                self.assertIsNone(first.poll())                  # handed off, the first one still runs
            finally:
                first.terminate()
                first.wait(10)
