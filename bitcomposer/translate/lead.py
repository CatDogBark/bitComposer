"""The lead by salience (round 64): which voice carries the tune, read from each voice rendered alone.

    python -m bitcomposer.translate.lead GAME SPC_FOLDER [--db PATH] [--window 9] [--dry-run] [--out DIR] [--workers N]

The readings pick a song's melody by variety and stepwise motion, with a voice's raw volume as the only loudness test (a
quarter of the loudest voice's, under a square root in the score). A buried voice with a wide line wins over an audible
one: in FFVI the labelled melody sits 9 dB or more under the whole in one song of seven, and the FFVI Lead Check
(2026-10-29), each voice heard alone, named another voice the tune in every one of those and agreed with the label in
every song where the melody was within 8 dB. So the lead is the labelled melody where it is heard, within LEAD_WINDOW
dB of the loudest tonal voice as each renders alone (K-weighted loudness over the first minute, the Song Check method),
else the most varied heard voice (pitch-class entropy, then loudness) among those that are present, not a bass and below
the tune's ceiling. The voice that was the melody becomes a counter-line, or an accompaniment where the song has a
counter already. The rule matched 12 of the Lead Check's 14 picks and relabels 9 FFVI songs of 66.

This pass renders each tonal voice of each song alone (the emulator and libopenmpt needed), keeps every voice's
loudness as a readings feature (source "render", name "voice_lufs_<voice>"), and rewrites the voices' roles in the
readings; the roles it changed are kept too (source "lead", name "was_melody" / "now_melody"), so the pass is repeatable
and reversible. A song read again by a newer translator loses the relabel: run the pass again after a re-read, before
the tables are counted. `passed` says whether a game's readings have been through it, and the tables' source keeps the
answer (packtables.build), so a vocabulary counted without the pass says so.
"""
import argparse
import array
import glob
import math
import os
import shutil
import statistics
import tempfile
from collections import Counter
from multiprocessing import Pool

from . import rhythm, store
from . import roles as R

LEAD_WINDOW = 9.0                     # dB: a labelled melody heard within this of the loudest tonal voice keeps the lead
LEAD_VARIETY = 2.0                    # pitch-class entropy a heard voice needs to be a tune
LEAD_PRESENT = 0.25                   # share of the song's beats a heard voice needs a note on
LEAD_CEILING = 84                     # the tune's highest median pitch (roles.MELODY_CEILING)
SECONDS = 60.0
RATE = 48000                          # Hz: a render is heard at this rate, in stereo
READ = 256                            # frames a read (libopenmpt's samples follow the reads' size in their last bits)
PIECE = 150 * READ                    # frames read before they are measured: 0.8 s, eight steps of 100 ms
STEP = 0.1                            # s: the energy is summed a step at a time, and a block starts at each
BLOCK_STEPS = 4                       # a block is 400 ms (four steps): 75 % overlap
ABSOLUTE_GATE = -70.0                 # LUFS: a block under this is silence, and the loudness of nothing heard
RELATIVE_GATE = -10.0                 # LU: a block this far under the mean of the blocks heard is a rest or a tail
GRAIN = 100                           # bins a decibel in the blocks' histogram
BINS = int((10.0 - ABSOLUTE_GATE) * GRAIN) + 1   # -70 to +10 LUFS
AT_REST = 1e-20                       # a filter whose memory has rung down under this (of full scale) is put at rest


def k_weighting(rate: int = RATE) -> tuple:
    """BS.1770's K-weighting at `rate`: the pre-filter (a shelf, +4 dB above about 1.7 kHz) as (b0, b1, b2, a1, a2), and
    the RLB filter (a high-pass at 38 Hz; its numerator 1, -2, 1) as (a1, a2): the standard's 48 kHz biquads, their
    poles and gains derived again for the rate."""
    f0, gain, q = 1681.974450955533, 3.999843853973347, 0.7071752369554196
    k = math.tan(math.pi * f0 / rate)
    vh = 10.0 ** (gain / 20.0)
    vb = vh ** 0.4996667741545416
    a0 = 1.0 + k / q + k * k
    pre = ((vh + vb * k / q + k * k) / a0, 2.0 * (k * k - vh) / a0, (vh - vb * k / q + k * k) / a0,
           2.0 * (k * k - 1.0) / a0, (1.0 - k / q + k * k) / a0)
    f0, q = 38.13547087602444, 0.5003270373238773
    k = math.tan(math.pi * f0 / rate)
    return pre, (2.0 * (k * k - 1.0) / (1.0 + k / q + k * k), (1.0 - k / q + k * k) / (1.0 + k / q + k * k))


def _energy(xs, memory: list, pre: tuple, rlb: tuple) -> float:
    """One channel's samples `xs` K-weighted, the sum of their squares. `memory` holds the two filters' last two samples
    in and out (x1, x2, y1, y2, z1, z2), carried from the samples before and left for those after. A sample at a time in
    plain Python (about 0.4 s for a minute of stereo), each output summed in the difference equation's order as round
    64's meter summed it. Silence into filters at rest is silence out, and is not filtered: a voice alone rests often."""
    x1, x2, y1, y2, z1, z2 = memory
    if not (x1 or x2 or y1 or y2 or z1 or z2) and not any(xs):
        return 0.0
    b0, b1, b2, a1, a2 = pre
    c1, c2 = rlb
    total = 0.0
    for x in xs:
        y = x * b0 + x1 * b1 + x2 * b2 - y1 * a1 - y2 * a2
        z = y - 2.0 * y1 + y2 - z1 * c1 - z2 * c2
        total += z * z
        x2 = x1
        x1 = x
        y2 = y1
        y1 = y
        z2 = z1
        z1 = z
    if max(abs(x1), abs(x2), abs(y1), abs(y2), abs(z1), abs(z2)) < AT_REST:
        x1 = x2 = y1 = y2 = z1 = z2 = 0.0     # rung down to nothing: what it would add is under a block's floor (1e-12)
    memory[:] = (x1, x2, y1, y2, z1, z2)
    return total


_ENERGY = [10.0 ** ((i / GRAIN + ABSOLUTE_GATE + 0.691) / 10.0) for i in range(BINS)]   # a bin's floor as energy


class Loudness:
    """The integrated loudness of stereo audio fed to it in pieces, by ITU-R BS.1770 as round 64 measured it (ffmpeg's
    ebur128 filter, which the pass was built and checked on), to its detail: each channel K-weighted and its energy
    summed every 100 ms; a block of 400 ms every 100 ms, the two channels' energy together (each weighted 1) and 1e-12,
    over the block's samples; the blocks under -70 LUFS left out, then those more than 10 LU under the mean energy of
    the rest. The blocks are counted in bins of 0.01 LU, each in the bin at or under its loudness (the bin's floor, not
    the nearest: 0.005 LU louder otherwise, and a block beside the gate kept or dropped the other way), and the loudness
    is the mean energy of the bins counted. A step of 100 ms not complete at the end is not counted."""

    def __init__(self, rate: int = RATE):
        self.step = int(rate * STEP)
        self.pre, self.rlb = k_weighting(rate)
        self.memory = ([0.0] * 6, [0.0] * 6)
        self.steps = ([], [])                                # each channel's energy in each step
        self.held = array.array("f")                         # frames short of a whole step, kept for the next piece

    def feed(self, frames) -> None:
        """Interleaved stereo samples (left, right, left...), full scale 1.0, in an array of 32-bit floats ("f"): any
        number of frames."""
        frames = self.held + frames
        whole = len(frames) // (2 * self.step) * 2 * self.step
        self.held = frames[whole:]
        for ch in (0, 1):
            xs = frames[ch:whole:2]
            for i in range(0, len(xs), self.step):
                self.steps[ch].append(_energy(xs[i:i + self.step], self.memory[ch], self.pre, self.rlb))

    def integrated(self) -> float:
        """The loudness in LUFS; ABSOLUTE_GATE where no block is heard."""
        left, right = self.steps
        samples = BLOCK_STEPS * self.step
        counts = [0] * BINS
        kept, heard = 0.0, 0
        for j in range(BLOCK_STEPS - 1, len(left)):
            power = (1e-12 + (left[j - 3] + left[j - 2] + left[j - 1] + left[j])
                     + (right[j - 3] + right[j - 2] + right[j - 1] + right[j])) / samples
            loud = -0.691 + 10.0 * math.log10(power)
            if loud >= ABSOLUTE_GATE:
                counts[min(BINS - 1, int((loud - ABSOLUTE_GATE) * GRAIN))] += 1
                kept += power
                heard += 1
        if not heard:
            return ABSOLUTE_GATE
        gate = -0.691 + 10.0 * math.log10(kept / heard) + RELATIVE_GATE
        energy, counted = 0.0, 0
        for i in range(min(BINS - 1, max(0, int((gate - ABSOLUTE_GATE) * GRAIN))), BINS):
            energy += counts[i] * _ENERGY[i]
            counted += counts[i]
        return -0.691 + 10.0 * math.log10(energy / counted)


def lufs(path: str, seconds: float = SECONDS) -> float | None:
    """A module's K-weighted integrated loudness over its first `seconds` (Loudness), to a tenth of a decibel as the
    readings have always kept it; None for a file libopenmpt cannot read. The module plays through the player's
    libopenmpt with its defaults (interpolation, stereo separation, ramping, no repeat) at 48 kHz in stereo, in floats,
    READ frames a read: the samples round 64's meter heard, to the bit, from the same libopenmpt. A missing libopenmpt
    is raised, not taken for silence: it says itself in every song's turn."""
    from ..player.openmpt import LibraryMissing, Module
    try:
        module = Module(path)
    except LibraryMissing:
        raise
    except (OSError, RuntimeError):
        return None
    meter = Loudness(RATE)
    piece = array.array("f", bytes(PIECE * 2 * 4))
    address = piece.buffer_info()[0]
    left = int(round(seconds * RATE))
    try:
        while left > 0:
            want, got = min(PIECE, left), 0
            while got < want:
                n = module.read_float_stereo(READ, address + got * 8, RATE)
                got += n
                if n < READ:                                 # the song's end
                    break
            meter.feed(piece[:2 * min(got, left)])
            left -= got
            if got < want:
                break
    finally:
        module.destroy()
    return round(meter.integrated(), 1)


def features_of(notes: list, nbeats: int) -> dict:
    """What the lead rule asks of a voice's notes (start, length, midi, key): pitch-class entropy, presence, median pitch."""
    seq = [round(n[2]) for n in notes if not math.isnan(n[2])]
    counts = Counter(m % 12 for m in seq)
    total = sum(counts.values())
    pc = -sum(v / total * math.log2(v / total) for v in counts.values()) if total else 0.0
    return {"pc": pc, "presence": len({math.floor(n[0]) for n in notes}) / max(1, nbeats), "median": statistics.median(seq) if seq else None, "notes": len(notes)}


def lead_of(voices: dict, window: float = LEAD_WINDOW) -> tuple[int | None, str]:
    """The voice that carries the tune. `voices`: {voice: {"role", "lufs", "pc", "presence", "median"}} for the song's
    tonal voices (no drums, no doubles). Returns (voice, why): the labelled melody where heard, else the most varied heard
    voice ("relabel"), else the label ("nothing heard"); (None, "no melody") without a melody."""
    heard_all = {v: x for v, x in voices.items() if x.get("lufs") is not None}
    mel = next((v for v, x in voices.items() if x["role"] == R.MELODY and x.get("of") is None), None)   # a layer of the tune is never the lead (round 90)
    if mel is None:
        return None, "no melody"
    if not heard_all:
        return mel, "nothing rendered"
    loud = max(x["lufs"] for x in heard_all.values())
    if mel in heard_all and heard_all[mel]["lufs"] >= loud - window:
        return mel, "label kept"
    heard = [v for v, x in heard_all.items() if x["lufs"] >= loud - window and x["role"] != R.BASS and x.get("of") is None]
    varied = [v for v in heard if x_fits(heard_all[v])] or heard
    if not varied:
        return mel, "nothing heard"
    return max(varied, key=lambda v: (round(heard_all[v]["pc"], 1), heard_all[v]["lufs"])), "relabel"


def x_fits(x: dict) -> bool:
    return x["pc"] >= LEAD_VARIETY and x["presence"] >= LEAD_PRESENT and (x["median"] or 0) <= LEAD_CEILING


def relabel_plan(voices: dict, lead: int) -> dict:
    """{voice: new role} for a song whose lead is `lead`: the lead becomes the melody; the voice that was the melody
    becomes a counter-line, or an accompaniment where the song has a counter already."""
    mel = next((v for v, x in voices.items() if x["role"] == R.MELODY and x.get("of") is None), None)
    if lead is None or lead == mel:
        return {}
    has_counter = any(x["role"] == R.COUNTER for v, x in voices.items() if v != lead)
    plan = {lead: R.MELODY, mel: R.ACCOMP if has_counter else R.COUNTER}
    for v, x in voices.items():                              # the old tune's layers (round 90) go back to the parts they read as
        if x.get("of") == mel and x.get("was"):
            plan[v] = x["was"]
    return plan


def render_voices(spc_path: str, song, out_dir: str, seconds: float = SECONDS, keep: bool = True) -> dict:
    """Each tonal voice of the song rendered alone from its SPC: {voice: lufs}; the whole under "whole". The renders
    stay in `out_dir` when `keep`, else each is removed as soon as it is measured."""
    from .. import spc
    from ..spc import convert
    snap = spc.read(spc_path)
    score = convert.score_of(snap, seconds=seconds + 10.0, fade=0.0)

    def measured(part, path):
        try:
            convert.render(part, path)
            return lufs(path, seconds)
        finally:
            if not keep and os.path.exists(path):
                os.remove(path)

    out = {"whole": measured(score, os.path.join(out_dir, f"{song.sid}.it"))}
    for v, (role, ns) in song.voice_notes.items():
        if role in (R.DRUMS, R.DOUBLE) or not ns:
            continue
        notes = [n for n in score.notes if n.voice == v]
        if not notes:
            continue
        out[v] = measured(convert.Score(**{**score.__dict__, "notes": notes}), os.path.join(out_dir, f"{song.sid}-v{v}.it"))
    return out


class _Voices:
    """What render_voices asks of a song, small enough to hand to another process: its id, and each voice's role and
    whether it has notes."""

    def __init__(self, song):
        self.sid = song.sid
        self.voice_notes = {v: (role, bool(ns)) for v, (role, ns) in song.voice_notes.items()}


def _render(job):
    """One song's voices rendered in a process of the pool: ("ok", {voice: lufs}), or ("error", why) for a song the
    converter cannot score."""
    spc_path, voices, out_dir, keep = job
    try:
        return "ok", render_voices(spc_path, voices, out_dir, keep=keep)
    except Exception as e:                                  # noqa: BLE001  said by run(), in the song's turn
        return "error", str(e)


def find_spc(spc_folder: str, file: str | None, folder: str | None = None) -> str | None:
    """A song's SPC file under `spc_folder`, by the name the readings keep (`file`), taken as it is: a glob of the bare
    name read a `[` or `*` in it as a pattern, found nothing for "Battle [Boss].spc", and the song was skipped. Of the
    files of that name (in `spc_folder` or a folder under it), the one in a folder named as the song's own (the readings'
    `folder`), where there is one: a root of several games may hold another game's song of the same name. The first in
    sorted order; None where there is none."""
    if not file:
        return None
    found = sorted(glob.glob(os.path.join(glob.escape(spc_folder), "**", glob.escape(os.path.basename(file))), recursive=True))
    own = [p for p in found if folder and os.path.basename(os.path.dirname(p)) == folder]
    return (own or found or [None])[0]


def run(db, game: str, spc_folder: str, window: float = LEAD_WINDOW, dry_run: bool = False, out_dir: str | None = None, say=print,
        progress=None, workers: int | None = None, misses: list | None = None) -> dict:
    """The pass over a game's songs: render, decide, store. Returns {sid: (title, why, plan)}. The songs are rendered
    `workers` at a time (default: all the machine's cores but one), each in a process of its own, and decided and
    stored here in the readings' order, so the pass gives the same readings on any number of them.
    progress(done, total) after each song. `misses`, where given, gets (title, why) for each song not heard (no SPC
    file, or a render that failed): said only on `say`, an import's worker sends them nowhere the window reads, and a
    pass that heard no song at all had returned like one that moved no tune."""
    songs, _ = rhythm.load(db, game)
    files = {r[0]: (r[1], r[2]) for r in db.execute("SELECT id, file, folder FROM songs WHERE game = ?", (game,)).fetchall()}
    result = {}
    keep = out_dir is not None
    work = out_dir or tempfile.mkdtemp(prefix="bitcomposer-lead-")
    os.makedirs(work, exist_ok=True)
    jobs = []                                               # a song's render, or None without its SPC file
    for s in songs:
        found = find_spc(spc_folder, *files.get(s.sid, (None, None)))
        jobs.append((found, _Voices(s), work, keep) if found else None)
    todo = [j for j in jobs if j]
    count = min(workers or max(1, (os.cpu_count() or 2) - 1), len(todo))

    def settle(s, outcome):
        if outcome is None:
            say(f"  {s.title}: no SPC file under {spc_folder}")
            if misses is not None:
                misses.append((s.title, "no SPC file"))
            return
        if outcome[0] == "error":                           # a song the converter cannot score is left as read
            say(f"  {s.title}: not rendered ({outcome[1]})")
            if misses is not None:
                misses.append((s.title, outcome[1]))
            return
        rendered = outcome[1]
        nbeats = int(s.bars[-1][1] - s.bars[0][0]) if s.bars else 1
        voices = {}
        evidence = {voice: ev for voice, _, _, ev in s.voices}
        for v, (role, ns) in s.voice_notes.items():
            if v in rendered and role not in (R.DRUMS, R.DOUBLE):
                voices[v] = {"role": role, "lufs": rendered[v], "of": s.voice_of.get(v), "was": (evidence.get(v) or {}).get("was"),
                             **features_of(sorted(ns), nbeats)}
        lead, why = lead_of(voices, window)
        plan = relabel_plan(voices, lead)
        result[s.sid] = (s.title, why, plan)
        say(f"  {s.title}: {why}" + (f"; voice {lead} ({voices[lead]['role']}, {voices[lead]['lufs'] - rendered['whole']:+.1f} dB) leads: " + ", ".join(f"v{v} -> {r}" for v, r in plan.items()) if plan else ""))
        if dry_run:
            return
        for v, l in rendered.items():
            if v != "whole" and l is not None:
                db.execute("INSERT OR REPLACE INTO features VALUES (?,?,?,?)", (s.sid, "render", f"voice_lufs_{v}", l))
        if plan:
            mel = next(v for v, x in voices.items() if x["role"] == R.MELODY and x.get("of") is None)
            db.execute("INSERT OR REPLACE INTO features VALUES (?,?,?,?)", (s.sid, "lead", "was_melody", float(mel)))
            db.execute("INSERT OR REPLACE INTO features VALUES (?,?,?,?)", (s.sid, "lead", "now_melody", float(lead)))
            for v, r in plan.items():
                db.execute("UPDATE voices SET role = ? WHERE song = ? AND voice = ?", (r, s.sid, v))
                if voices.get(v, {}).get("of") == mel:          # a layer of the old tune follows no voice now
                    db.execute("UPDATE voices SET [of] = NULL WHERE song = ? AND voice = ?", (s.sid, v))
        db.commit()

    if progress:
        progress(0, len(songs))
    pool = Pool(count) if count > 1 else None
    try:
        rendered = pool.imap(_render, todo) if pool else map(_render, todo)     # in the songs' order either way
        for i, (s, job) in enumerate(zip(songs, jobs)):
            settle(s, next(rendered) if job else None)
            if progress:
                progress(i + 1, len(songs))
    finally:
        if pool:
            pool.terminate()
            pool.join()
        if not keep:
            shutil.rmtree(work, ignore_errors=True)
    return result


def passed(db, game: str | None = None) -> dict:
    """Whether the pass has run on a game's readings as they are now (None: every game's): {"heard": the songs with a
    voice's loudness kept, "relabelled": the songs whose lead it moved}. Nothing heard: the pass has not run, or the
    game was read again since, and every song's tune is the reader's label."""
    game_is = (" AND s.game = ?" if game else "") + f" AND s.{store.CURRENT}"   # of the songs this version read: the others are not counted
    args = ((game,) if game else ()) + (store.VERSION,)
    def count(source: str, name: str) -> int:
        return db.execute("SELECT COUNT(DISTINCT f.song) FROM features f JOIN songs s ON s.id = f.song "
                          f"WHERE f.source = ? AND f.name LIKE ?{game_is}", (source, name) + args).fetchone()[0]
    return {"heard": count("render", "voice_lufs_%"), "relabelled": count("lead", "now_melody")}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("game")
    ap.add_argument("spc_folder")
    ap.add_argument("--db")
    ap.add_argument("--window", type=float, default=LEAD_WINDOW)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--out", help="keep the renders here")
    ap.add_argument("--workers", type=int, help="songs rendered at a time (default: all the cores but one)")
    a = ap.parse_args(argv)
    db = store.connect(a.db) if a.db else store.connect()
    result = run(db, a.game, a.spc_folder, a.window, a.dry_run, a.out, workers=a.workers)
    kinds = Counter(why for _, why, _ in result.values())
    print(f"{len(result)} songs: {dict(kinds)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
