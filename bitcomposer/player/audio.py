"""Audio output for the player: raw 16-bit stereo PCM to the platform's
device, through nothing but the standard library.

Linux: a pipe into paplay (PulseAudio or PipeWire's compatibility layer),
or pw-cat, or aplay. Windows: waveOut through winmm by ctypes. Each backend
has open(), write(bytes) that blocks while the device is full, close(), and
`latency`: about how long what it has been given waits before it sounds.

A decoder writes through a Pacer, which holds it to real time: an output
takes audio far faster than it plays it (a pipe holds a third of a second
before a write blocks, the sound server more behind it), and a decoder that
ran as far ahead as the output let it was half a second ahead of the sound.
"""
import ctypes
import shutil
import subprocess
import sys
import threading
import time

CHANNELS = 2
LATENCY_MS = 150
LAG = 0.25                   # seconds the decoder is held ahead of the sound, the output's own latency counted in: the cushion
                             # against a late buffer (the window and a song being written share the interpreter with the
                             # decoder), and so how late a mute, a fader or the gain is heard
BEHIND = 0.05                # seconds the decoder may fall behind real time before its clock is set again (the output stalled)


class OutputUnavailable(RuntimeError):
    pass


class Pacer:
    """Holds a decoder to real time, LAG ahead of the sound and no more.

    The decoder asks wait() before it renders a buffer and tells wrote() once the output has taken it. Seconds written
    less seconds gone by since the first write is its lead; with the output's own latency that is how far the rendered
    position is ahead of what is heard (lag()), which the player takes off the position it shows, the place a pause
    comes back to and the meters, and which drain() waits out at a song's end, so the last notes sound before the output
    is closed. An output that stalls (its write blocks, or the machine sleeps) plays silence, not the song: once the
    decoder is BEHIND real time its clock is set again from there, or it would run ahead by the length of the stall
    for the rest of the song."""

    def __init__(self, rate: int, latency: float = 0.0, clock=time.monotonic):
        self.rate, self.latency, self.clock = rate, max(0.0, latency), clock
        self.ahead = max(0.0, LAG - self.latency)           # the lead the decoder is held to: the output holds the rest of LAG
        self.start = None                                   # when the first buffer was written
        self.written = 0.0                                  # seconds of audio written since
        self.untaken = 0.0                                  # seconds rendered that the output has not taken: the buffer in a
                                                            # write, or the one a write gave up on
        self.stall = None                                   # the lag where the output stopped taking audio (stalled()), or None

    def lead(self) -> float:
        return 0.0 if self.start is None else self.written - (self.clock() - self.start)

    def lag(self) -> float:
        """Seconds the rendered position is ahead of the sound now."""
        if self.stall is not None:
            return self.stall
        return 0.0 if self.start is None else max(0.0, self.lead()) + self.latency

    def wait(self, stop) -> bool:
        """Before a buffer is rendered: wait until the decoder is no further ahead than it may be. False once `stop`
        (an Event) is set, at once or while waiting."""
        over = self.lead() - self.ahead
        return not stop.wait(over) if over > 0 else not stop.is_set()

    def rendered(self, frames: int) -> None:
        """A buffer rendered, about to be written."""
        self.untaken = frames / self.rate

    def wrote(self, frames: int) -> None:
        now = self.clock()
        if self.start is None:
            self.start = now
        elif self.written - (now - self.start) < -BEHIND:
            self.start = now - self.written
        self.written += frames / self.rate
        self.untaken = 0.0

    def stalled(self, unplayed) -> None:
        """The output stopped taking audio, and `unplayed` is how much of what it was given it says it has not played
        (seconds), or None where it cannot say. The sound stopped there: the lag is that and the buffer it did not take.
        lag() takes the time since the last write as played, which a stalled device did not do: PLAY after a stall went
        on about 0.3 s past where the sound had stopped on Windows (the quarter second queued in the device and the
        buffer the write gave up on). Where the output cannot say, lag() stays as it is."""
        if unplayed is not None:
            self.stall = unplayed + self.untaken

    def drain(self, stop) -> bool:
        """After the last buffer: wait until what was written has sounded. False if `stop` was set meanwhile."""
        return not stop.wait(self.lag() + BEHIND)


class PipeOutput:
    """A command that reads s16le stereo PCM on stdin."""

    latency = LATENCY_MS / 1000      # what the player is asked to hold (paplay; the others are taken to hold about as much)

    COMMANDS = {
        "paplay": lambda rate: ["paplay", "--format=s16le", f"--rate={rate}", f"--channels={CHANNELS}", "--raw",
                                f"--latency-msec={LATENCY_MS}", "--stream-name=bitComposer"],
        "pw-cat": lambda rate: ["pw-cat", "--playback", "--format=s16", f"--rate={rate}", f"--channels={CHANNELS}",
                                "--raw", "-"],
        "aplay": lambda rate: ["aplay", "-q", "-t", "raw", "-f", "S16_LE", "-r", str(rate), "-c", str(CHANNELS)],
    }

    def __init__(self, rate: int):
        self.rate = rate
        self.proc = None
        self.command = next((c for c in self.COMMANDS if shutil.which(c)), None)
        if not self.command:
            raise OutputUnavailable("no audio player found: install pulseaudio-utils (paplay), pipewire-bin (pw-cat) or alsa-utils (aplay)")

    def open(self):
        self.proc = subprocess.Popen(self.COMMANDS[self.command](self.rate), stdin=subprocess.PIPE,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def write(self, data: bytes) -> bool:
        try:
            self.proc.stdin.write(data)
            self.proc.stdin.flush()
            return True
        except (BrokenPipeError, OSError):
            return False

    def close(self):
        if self.proc:
            try:
                self.proc.kill()
                self.proc.wait(timeout=0.5)
            except Exception:
                pass
            self.proc = None


class WaveOutOutput:
    """winmm waveOut with a ring of prepared buffers.

    While it is open the process asks Windows for a 1 ms timer (timeBeginPeriod). Without it a timed wait is
    rounded up to the system's tick, about 15.6 ms, and that includes the wait of a thread asking Python for the
    interpreter back (5 ms by the interpreter's own clock): the decoder asks after each call to winmm and to
    libopenmpt, five or six times a buffer of 43 ms, so while a song was being written beside it every buffer
    cost it more than its length, its quarter second ran out and the song playing broke up."""

    TIMER_MS = 1
    # A buffer the device does not give back is waited for this many polls of 2 ms, about 2 s, and then the output is
    # taken to have stopped: the write returns False and the engine stops playback and says so. Without a limit an audio
    # engine that stopped taking audio left "Playing" on with the time frozen, for ever. The limit counts waits, not
    # the clock, so a machine that slept in the middle of one is not taken for a stall when it wakes. Where Windows
    # refused the 1 ms timer each poll is a tick, about 15.6 ms, and the limit is longer, which errs the safe way.
    STALL_WAITS = 1000
    POLL = 0.002
    stalled = False              # the write gave up on a buffer: close() then does not wait for the device at all
    closed = False               # close() has begun: a write still waiting for a buffer gives up
    given = 0                    # frames the device has taken since the open (unplayed())
    # Seconds close() waits for the device to be given back. It takes a few milliseconds; a device that takes longer is
    # one that has stopped taking audio, and is left to its thread.
    CLOSE_WAIT = 0.5
    # waveOutOpen's commonest refusals in words, the code kept after them; another is said by its code alone.
    OPEN_ERRORS = {2: "no sound device",                               # MMSYSERR_BADDEVICEID
                   4: "the sound device is in use",                    # MMSYSERR_ALLOCATED
                   6: "the Windows audio service is not running"}      # MMSYSERR_NODRIVER
    WAVE_FORMAT_PCM = 1
    WAVE_MAPPER = 0xFFFFFFFF
    WHDR_DONE = 0x1
    CALLBACK_NULL = 0
    BUFFERS = 6
    TIME_MS, TIME_SAMPLES, TIME_BYTES = 1, 2, 4                         # MMTIME's kinds, for waveOutGetPosition
    # Seconds unplayed() waits for the device to say its position, and the most it may say is still to play: its buffers
    # hold a quarter second and the audio engine's own a few tens of milliseconds, so more is a count that wrapped or
    # never ran, and is not taken.
    ASK_WAIT = 0.1
    MOST_UNPLAYED = 1.0
    latency = 0.0                # a buffer given to the device plays next: the queue of them is the decoder's lead

    class MMTIME(ctypes.Structure):
        _fields_ = [("wType", ctypes.c_uint), ("u", ctypes.c_uint), ("pad", ctypes.c_uint)]   # the union is 8 bytes wide

    class WAVEFORMATEX(ctypes.Structure):
        _fields_ = [("wFormatTag", ctypes.c_ushort), ("nChannels", ctypes.c_ushort), ("nSamplesPerSec", ctypes.c_uint),
                    ("nAvgBytesPerSec", ctypes.c_uint), ("nBlockAlign", ctypes.c_ushort), ("wBitsPerSample", ctypes.c_ushort),
                    ("cbSize", ctypes.c_ushort)]

    class WAVEHDR(ctypes.Structure):
        pass

    WAVEHDR._fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", ctypes.c_uint), ("dwBytesRecorded", ctypes.c_uint),
                        ("dwUser", ctypes.c_void_p), ("dwFlags", ctypes.c_uint), ("dwLoops", ctypes.c_uint),
                        ("lpNext", ctypes.POINTER(WAVEHDR)), ("reserved", ctypes.c_void_p)]

    def __init__(self, rate: int):
        self.rate = rate
        try:
            self.winmm = ctypes.windll.winmm
        except AttributeError as e:
            raise OutputUnavailable("winmm is not available") from e
        self.hwo = ctypes.c_void_p()
        self.headers = []
        self.buffers = []
        self.next = 0
        self.timer = False                                  # timeBeginPeriod asked, so timeEndPeriod owed

    def open(self):
        fmt = self.WAVEFORMATEX(self.WAVE_FORMAT_PCM, CHANNELS, self.rate, self.rate * CHANNELS * 2, CHANNELS * 2, 16, 0)
        rc = self.winmm.waveOutOpen(ctypes.byref(self.hwo), self.WAVE_MAPPER, ctypes.byref(fmt), 0, 0, self.CALLBACK_NULL)
        if rc != 0:
            words = self.OPEN_ERRORS.get(rc)
            raise OutputUnavailable(f"{words} ({rc})" if words else f"waveOutOpen failed ({rc})")
        self.headers, self.buffers, self.next, self.given, self.closed = [], [], 0, 0, False
        if not self.timer:
            self.timer = self.winmm.timeBeginPeriod(self.TIMER_MS) == 0    # TIMERR_NOERROR

    def write(self, data: bytes) -> bool:
        if self.closed:                  # a write after the close: the device is not this output's any more
            return False
        if len(self.headers) < self.BUFFERS:
            buf = ctypes.create_string_buffer(data, len(data))
            hdr = self.WAVEHDR()
            hdr.lpData = ctypes.cast(buf, ctypes.c_void_p)
            hdr.dwBufferLength = len(data)
            hdr.dwFlags = 0
            self.buffers.append(buf)
            self.headers.append(hdr)
            idx = len(self.headers) - 1
        else:
            idx = self.next
            self.next = (self.next + 1) % self.BUFFERS
            hdr = self.headers[idx]
            waits = 0
            while not (hdr.dwFlags & self.WHDR_DONE):
                if self.closed:
                    return False
                if waits == self.STALL_WAITS:
                    self.stalled = True
                    return False
                time.sleep(self.POLL)
                waits += 1
            if self.closed:              # given back by close()'s reset, not played: nothing here is the write's any more
                return False
            self.winmm.waveOutUnprepareHeader(self.hwo, ctypes.byref(hdr), ctypes.sizeof(hdr))
            buf = ctypes.create_string_buffer(data, len(data))
            self.buffers[idx] = buf
            hdr.lpData = ctypes.cast(buf, ctypes.c_void_p)
            hdr.dwBufferLength = len(data)
            hdr.dwFlags = 0
        if self.winmm.waveOutPrepareHeader(self.hwo, ctypes.byref(hdr), ctypes.sizeof(hdr)) != 0:
            return False
        if self.winmm.waveOutWrite(self.hwo, ctypes.byref(hdr), ctypes.sizeof(hdr)) != 0:
            return False
        self.given += len(data) // (CHANNELS * 2)
        return True

    def unplayed(self):
        """Seconds of what the device was given that it has not played: the frames written less its position
        (waveOutGetPosition). None where it cannot say: not open, the call refused, no answer within ASK_WAIT, or an
        answer that cannot be right (more played than given, or more than MOST_UNPLAYED still to play). Asked on a thread
        of its own, as the close is: the engine asks from the window's thread once the output has stopped taking audio,
        and the device's calls can block for as long as the audio engine is stalled."""
        hwo, given = self.hwo, self.given
        if not hwo:
            return None
        answer = []

        def ask():
            t = self.MMTIME(self.TIME_SAMPLES, 0, 0)
            if self.winmm.waveOutGetPosition(hwo, ctypes.byref(t), ctypes.sizeof(t)) == 0:
                answer.append((t.wType, t.u))
        asking = threading.Thread(target=ask, daemon=True, name="waveOut position")
        asking.start()
        asking.join(self.ASK_WAIT)
        if not answer:
            return None
        kind, value = answer[0]
        played = {self.TIME_SAMPLES: value, self.TIME_BYTES: value // (CHANNELS * 2),   # a driver may answer in another kind
                  self.TIME_MS: value * self.rate // 1000}.get(kind)
        if played is None or not 0 <= given - played <= self.MOST_UNPLAYED * self.rate:
            return None
        return (given - played) / self.rate

    def close(self):
        """Give the device back on a thread of its own, waited for up to CLOSE_WAIT, and not at all after a stall. The
        engine closes on the window's thread, and a device that has stopped taking audio blocks its calls (waveOutReset
        first) for as long as the audio engine takes none: with Windows' audio engine suspended the window hung, "Not
        Responding", until it came back. A STOP in the first 2 s of such a stall, before the write had given up on it,
        still did. A write still waiting for a buffer gives up when the close begins. The output is cleared here, so
        nothing after the close reaches the device through it."""
        self.closed = True
        hwo, headers, buffers, timer = self.hwo, self.headers, self.buffers, self.timer
        self.hwo, self.headers, self.buffers, self.timer = ctypes.c_void_p(), [], [], False
        wait, self.stalled = (0 if self.stalled else self.CLOSE_WAIT), False
        if not hwo and not timer:
            return                                          # never opened, or closed already (the engine may close twice)
        closing = threading.Thread(target=self._give_back, args=(hwo, headers, buffers, timer), daemon=True,
                                   name="waveOut close")
        closing.start()
        closing.join(wait)

    def _give_back(self, hwo, headers, buffers, timer) -> None:
        """Reset, unprepare and close the device, then end the timer. The headers and the buffers are held here until
        the reset and the unprepares have returned: until then winmm may still read them."""
        if hwo:
            try:
                self.winmm.waveOutReset(hwo)
                for hdr in headers:
                    self.winmm.waveOutUnprepareHeader(hwo, ctypes.byref(hdr), ctypes.sizeof(hdr))
                self.winmm.waveOutClose(hwo)
            except Exception:
                pass
        if timer:
            self.winmm.timeEndPeriod(self.TIMER_MS)
        del headers, buffers                                # let go only now


class NullOutput:
    """Paces like a device, plays nothing (tests, a machine with no audio)."""

    latency = 0.0

    def __init__(self, rate: int):
        self.rate = rate

    def open(self):
        pass

    def write(self, data: bytes) -> bool:
        time.sleep(len(data) / (self.rate * CHANNELS * 2))
        return True

    def close(self):
        pass


def make_output(rate: int, kind: str | None = None):
    if kind == "null":
        return NullOutput(rate)
    if sys.platform.startswith("win"):
        return WaveOutOutput(rate)
    return PipeOutput(rate)
