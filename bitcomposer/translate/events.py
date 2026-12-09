"""A song as played: the notes the SNES chip decoder finds, each named (a
MIDI pitch from its sample's measured tuning), with the samples they play.

A driver plays an equal-tempered pitch table, so every note of a sample
falls the same fraction of a semitone off: that fraction is the sample's
own tuning (its measured pitch, and how the composer tuned it), and each
note is named with it taken out. FFVI's instruments do not share one: in
Locke, from 12 cents flat to 23 sharp."""
import hashlib
import math
import statistics
from collections import Counter
from dataclasses import dataclass, field

from ..spc import RATE, brr, emulate, notes as notes_mod, snes_chip, tuning
from . import drums as drums_mod

LONGEST = 240.0                      # seconds of a song read: past its loop, for any song a player would loop


@dataclass
class Sample:
    """A sample a song plays, by the addresses the SNES chip read."""
    addr: tuple[int, int]            # start, loop
    key: str                         # its BRR data's hash: the same sample in another song, or game
    f0: float | None                 # its fundamental at its own rate (pitch 0x1000), None: no pitch found
    frames: int
    loops: bool
    offset: float = 0.0              # its notes' fraction of a semitone, as played (taken out of their midi)
    piece: str | None = None         # what the drum namer calls it as the song plays it (drums.name: kick, snare,
                                     # hat, tom, cymbal, other, none); None where it could not be measured
    by_play: bool = False            # an instrument by how the song strikes it (drums.instrument_by_play, round 102): a looped
                                     # drum-named sound with no clean fundamental, struck across the chords; its f0 is the loop's
                                     # rough one (tuning.rough_fundamental), else its notes take the rate as their pitch, 60 at the
                                     # recording's, as the kit rates are kept
    ring: bool = False               # a drum's ring (tuning.ring): a drum-named loop that repeats at nothing shorter than itself
                                     # with nothing on its first two lines. Its loop's rate was its pitch; it has none, and no
                                     # song's striking makes it an instrument


@dataclass
class Played:
    """A note in musical terms."""
    voice: int
    start: float                     # seconds from the snapshot, as the SNES chip sounds it
    end: float | None                # None: still sounding when the reading ends
    sample: Sample | None            # None: noise
    midi: float | None               # its pitch at key-on, its sample's tuning taken out; None: unpitched
    level: float                     # its volume, the two sides' mean, 0-1
    pan: float                       # the right side's share, 0 (left) to 1 (right)
    note: notes_mod.Note = field(repr=False)

    @property
    def length(self) -> float | None:
        return None if self.end is None else self.end - self.start


@dataclass
class Song:
    """A song as played: its notes in order of their start, and its samples."""
    source: str
    seconds: float
    notes: list[Played]
    samples: dict                    # BRR addresses -> Sample
    tags: object = None
    writes: list = field(default_factory=list, repr=False)


def _key(ram, start: int) -> str:
    """A hash of a sample's BRR blocks, through its end block."""
    blocks = bytearray()
    a = start
    for _ in range(brr.MAX_BLOCKS):
        block = bytes(ram[(a + i) & 0xFFFF] for i in range(brr.BLOCK))
        blocks += block
        a = (a + brr.BLOCK) & 0xFFFF
        if block[0] & 1:
            break
    return hashlib.sha1(blocks).hexdigest()[:16]


def song_seconds(snap) -> float:
    """How long a song is read: its tag's length and fade, or a minute and a half without one."""
    tag = (snap.tags.length_s or 0) + (snap.tags.fade_ms or 0) / 1000
    return min(LONGEST, float(tag) if tag > 0 else 90.0)


def play(snap, seconds: float | None = None) -> Song:
    """Run the snapshot's driver and name its notes."""
    seconds = song_seconds(snap) if seconds is None else seconds
    run = emulate.run(snap, seconds)
    found = notes_mod.played(snap, run.writes, until=seconds, keyons=run.keyons)
    decoded = lambda addr: brr.decode(snap.ram, *addr) if 0 < addr[0] < 0xFFC0 else None     # noqa: E731
    return of_notes(found, decoded, lambda addr: _key(snap.ram, addr[0]), seconds, snap.source, snap.tags, run.writes)


def of_score(score, source: str = "") -> Song:
    """The readers' song from a score (spc.convert.Score): a snapshot's, or one
    the generator wrote. The same naming as play(), without running the
    driver again."""
    snap = score.snap
    def decoded(addr):
        if addr in score.pcm_of:
            return score.pcm_of[addr]
        return brr.decode(snap.ram, *addr) if snap is not None and 0 < addr[0] < 0xFFC0 else None
    def key(addr):
        if addr in score.key_of:
            return score.key_of[addr]
        return _key(snap.ram, addr[0]) if snap is not None else f"{addr[0]:04x}-{addr[1]:04x}"
    return of_notes(score.notes, decoded, key, score.seconds, source or (snap.source if snap is not None else score.title),
                    snap.tags if snap is not None else None)


def of_notes(found: list, decoded, key, seconds: float, source: str = "", tags=None, writes: list | None = None) -> Song:
    """The notes named: each sample's fundamental and the fraction of a
    semitone its notes sit at (taken out of their midi), each note's level and
    pan. decoded(addr): the sample as a brr.Sample (None: none); key(addr):
    its name across songs."""
    samples, pcms = {}, {}
    for n in found:
        if n.noise or n.brr in samples:
            continue
        s = decoded(n.brr)
        f0 = tuning.fundamental(s) if s is not None and len(s.pcm) >= 16 else None
        samples[n.brr] = Sample(n.brr, key(n.brr), f0, len(s.pcm) if s else 0, bool(s and s.loops))
        if s is not None and len(s.pcm) >= 16:
            pcms[n.brr] = s
    # each sample named by its sound, as the song plays it (its commonest pitch, the median hold)
    for addr, s in pcms.items():
        theirs = [n for n in found if n.brr == addr and not n.noise]
        pitch = Counter(n.pitch for n in theirs if n.pitch).most_common(1)
        held = [n.end - n.start for n in theirs if n.end is not None]
        loop = (s.loop_start, s.loop_end) if s.loops and s.loop_end and s.loop_end > s.loop_start else None
        try:
            pcm = snes_chip.snes_interpolated(s.pcm, loop)
            if any(pcm):
                sound = drums_mod.measure(pcm, RATE * (pitch[0][0] / 0x1000 if pitch else 1.0), loop,
                                          statistics.median(held) if held else None)
                samples[addr].piece = drums_mod.name(sound)
        except Exception:
            pass
    # a drum's ring has no pitch (by ear, 2026-12-08: eight drum-like loops read as basses are drums and percussion, none a
    # bass). A looped drum-named sample read as one long cycle, its strong lines many times over its loop's rate: a tom's
    # loop was a bass at MIDI 20 through 3,208 notes (Lufia II), another's at MIDI 3 (Donkey Kong Country 2)
    for addr, s in samples.items():
        if s.piece in ("kick", "snare", "hat", "tom", "cymbal") and s.f0 and s.loops and addr in pcms and tuning.ring(pcms[addr]):
            s.f0, s.ring = None, True
    # a looped drum-named sample with no fundamental, struck across the chords, is an instrument the namer took for a drum
    # (round 102: FFVI's distorted guitar read as a snare in five songs, so the written kits had struck a guitar as one)
    for addr, s in samples.items():
        if s.piece in ("kick", "snare", "hat", "tom", "cymbal") and s.f0 is None and s.loops and not s.ring:
            struck = [12.0 * math.log2(n.pitch / 0x1000) for n in found if n.brr == addr and not n.noise and n.pitch and n.pitch > 0]
            if drums_mod.instrument_by_play(struck, s.loops):
                s.piece, s.by_play = "other", True
                if addr in pcms:                        # its register from the loop's rough fundamental, where one repeats well enough
                    s.f0 = tuning.rough_fundamental(pcms[addr])
    raw = [(n, samples.get(n.brr) if not n.noise else None) for n in found]
    for s in samples.values():
        if s.f0:
            s.offset = _offset([tuning.midi(s.f0, n.pitch) for n, x in raw if x is s])
    played = []
    for n, s in raw:
        if s is not None and s.f0:
            m = tuning.midi(s.f0, n.pitch) - s.offset
        elif s is not None and s.by_play and n.pitch and n.pitch > 0:
            m = 60.0 + 12.0 * math.log2(n.pitch / 0x1000)   # the rate as the note: its intervals right, its register the recording's
        else:
            m = None
        left, right = abs(n.volume[0]), abs(n.volume[1])
        played.append(Played(n.voice, n.start, n.end, s, m, (left + right) / 256,
                             right / (left + right) if left + right else 0.5, n))
    played.sort(key=lambda p: (p.start, p.voice))
    return Song(source, seconds, played, samples, tags, writes or [])


def _offset(midis: list[float]) -> float:
    """The circular mean of notes' fractions of a semitone, from -0.5 to 0.5."""
    if not midis:
        return 0.0
    ang = [2 * math.pi * (m - math.floor(m)) for m in midis]
    return math.atan2(sum(map(math.sin, ang)), sum(map(math.cos, ang))) / (2 * math.pi)
