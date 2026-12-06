"""bitComposer's own voices (packs/bit_voices.py, docs/VOICES.md).

- A recipe describes a sound and holds none: levels in whole decibels, times in whole milliseconds, a few rates in
  hertz, no phase and no sample value.
- Every voice is the sound it was (bit_voices_lock.json: the sha256 of each voice's samples). A recipe changed on
  purpose rewrites the lock in the same change: `python tests/test_bit_voices.py --write`. Never to make a failing
  change pass.
- Every sample of the game the voices stand for has one voice, and a song on the voices is, note for note, the song a
  pack file of the same sounds writes.
- With the voices off nothing of them is loaded, and the sound sets taking turns in one process each write the file
  they write alone."""
import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
import wave
from unittest import mock

import support  # noqa: F401  the repo on sys.path
from bitcomposer.packs import bit_voices, bit_voices_data as data  # noqa: E402
from bitcomposer.samples import recipe  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LOCK = os.path.join(HERE, "bit_voices_lock.json")
FIELDS = {"tone": {"kind", "rate", "period", "periods", "frames", "rms", "steady", "onset", "attack", "env", "chorus", "breath", "strike", "off",
                   "struck_as_kit", "under", "bend", "turn", "onset_ms"},
          "hit": {"kind", "rate", "frames", "peak", "env", "partials", "noise", "note", "moments", "rms", "delay"}}


def digests() -> dict:
    return {name: hashlib.sha256(recipe.voice(v["recipe"], v["seed"])[0]).hexdigest() for name, v in data.VOICES.items()}


def run(program: str, hash_seed: str = "0") -> list:
    r = subprocess.run([sys.executable, "-c", program], cwd=ROOT, capture_output=True, text=True, timeout=600,
                       env=dict(os.environ, PYTHONPATH=ROOT, PYTHONHASHSEED=hash_seed, PYTHONDONTWRITEBYTECODE="1"))
    if r.returncode != 0:
        raise AssertionError(r.stderr[-3000:])
    return r.stdout.split()


TURNS = """
import hashlib, os, sys, tempfile
from unittest import mock
from bitcomposer import written
from bitcomposer.spc import convert
for step in STEPS:
    kind, seed = step.split(":")
    with mock.patch.object(written, "OWN_VOICES", kind == "own"):
        out = written.compose_written(seed=int(seed), pack="mana" if kind == "mana" else None)
    with tempfile.TemporaryDirectory() as d:
        convert.render(out["score"], os.path.join(d, "s.it"))
        print(step + "=" + hashlib.sha256(open(os.path.join(d, "s.it"), "rb").read()).hexdigest())
"""


class BitVoices(unittest.TestCase):
    def test_a_recipe_describes_a_sound_and_holds_none(self):
        for name, v in data.VOICES.items():
            r = v["recipe"]
            self.assertIn(r["kind"], FIELDS, name)
            self.assertLessEqual(set(r), FIELDS[r["kind"]], name)
            levels = [*r.get("steady", ()), *r.get("onset", ()), *(db for row in r.get("turn", ()) for db in row), *(db for row in r.get("noise", ()) for db in row),
                      *(db for p in r.get("partials", ()) for db in p["db"]), *(pt[1] for pt in r.get("env", ()))]
            self.assertTrue(all(isinstance(x, int) and -80 <= x <= 20 for x in levels), name)     # levels in whole decibels
            self.assertTrue(all(len(pt) == 2 and isinstance(pt[0], int) for pt in r.get("env", ())), name)   # times in whole ms
            self.assertLessEqual(len(r.get("steady", ())), 128, name)                                   # a harmonic a level, no more
            self.assertLessEqual(len(r.get("onset", ())), 128, name)
            self.assertTrue(len(r.get("turn", ())) <= 12 and all(len(row) <= 64 for row in r.get("turn", ())), name)   # its harmonics at a few steps round the loop
            bend = r.get("bend")
            if bend:                                                                        # a pitch curve over the loop: a few points, whole ms and whole cents
                self.assertTrue(2 <= len(bend) <= 32 and all(len(pt) == 2 and all(isinstance(x, int) for x in pt) for pt in bend), name)
                self.assertTrue([pt[0] for pt in bend] == sorted({pt[0] for pt in bend}) and bend[0][0] >= 0, name)
                self.assertLess(bend[-1][0], 1000.0 * r["period"] * r["periods"] / r["rate"], name)   # inside the loop
                self.assertEqual(r["periods"], round(r["periods"], 2), name)                  # its loop's length, to a hundredth of a period
                self.assertTrue(all(-1200 <= pt[1] <= 1200 for pt in bend), name)
                self.assertNotIn("chorus", r, name)                                         # one voice whose pitch moves, not several a little apart
            else:
                self.assertNotIn("turn", r, name)
                self.assertIsInstance(r.get("periods", 1), int, name)                        # whole periods, where the pitch does not move
            self.assertIn(r.get("under", 1), (1, 2, 3, 4), name)
            self.assertTrue(isinstance(r.get("onset_ms", 1), int) and r.get("onset_ms", 1) > 0 and ("onset" in r or "onset_ms" not in r), name)   # its onset's length, whole ms
            self.assertLessEqual(len(r.get("partials", ())), 24, name)
            for p in r.get("partials", ()):
                self.assertLessEqual({"hz", "db"}, set(p), name)
                self.assertLessEqual(set(p), {"hz", "db", "wide"}, name)
                self.assertEqual(len(p["hz"]), 2, name)                                            # where it starts and ends
                self.assertTrue(isinstance(p.get("wide", 1), int) and 0 < p.get("wide", 1) <= r["rate"] // 4, name)   # a width in whole Hz
            self.assertTrue(all(len(row) <= len(recipe.BAND_EDGES) for row in r.get("noise", ())), name)
            at = r.get("moments")
            if at:                                                                          # moments in whole ms, rising, a level a moment
                self.assertTrue(all(isinstance(m, int) for m in at) and at == sorted(set(at)) and at[0] == 0, name)
                self.assertTrue(len(at) <= 12, name)
                self.assertEqual(len(r["noise"]), len(at) - 1, name)
                self.assertTrue(all(len(p["db"]) == len(at) - 1 for p in r.get("partials", ())), name)
            else:
                self.assertTrue(all(len(p["db"]) == 4 for p in r.get("partials", ())), name)   # four quarters
            self.assertIsInstance(r.get("delay", 0), int, name)
            for k in ("breath", "strike", "chorus"):
                self.assertTrue(all(isinstance(x, (int, float)) for x in (r.get(k) or {}).values()), name)
            self.assertLessEqual(len(json.dumps(r)), 4096, name)
            self.assertIsInstance(v["seed"], int, name)

    def test_a_wide_partial_is_a_band_of_noise_on_its_pitch(self):
        line = {"kind": "hit", "rate": 16000, "frames": 8000, "peak": 0.5, "env": [], "noise": [],
                "partials": [{"hz": [2000.0, 2000.0], "db": [0, 0, 0, 0]}]}
        band = dict(line, partials=[dict(line["partials"][0], wide=80)])

        def rises(x):                                           # upward crossings of nothing: a pitch's count
            return sum(1 for a, b in zip(x, x[1:]) if a < 0 <= b)

        def shimmer(x):                                         # how far the level moves, 10 ms to 10 ms (dB), away from the ends
            levels = [10 * math.log10(sum(v * v for v in x[i:i + 160]) / 160 + 1e-12) for i in range(1600, 6400, 160)]
            mean = sum(levels) / len(levels)
            return math.sqrt(sum((v - mean) ** 2 for v in levels) / len(levels))

        steady, moving = recipe.render(line, 7)[0], recipe.render(band, 7)[0]
        self.assertAlmostEqual(rises(steady) / 0.5, 2000, delta=4)
        self.assertAlmostEqual(rises(moving) / 0.5, 2000, delta=40)   # on the same pitch
        self.assertLess(shimmer(steady), 0.2)
        self.assertGreater(shimmer(moving), 2.0)                # and its level moves of itself, as a band of noise's does
        self.assertEqual(moving, recipe.render(band, 7)[0])     # the same sound from the same seed
        self.assertNotEqual(moving, recipe.render(band, 8)[0])

    def test_a_hit_with_moments_meets_its_level_curve_in_the_mean(self):
        quiet = [-70] * 14
        row = lambda db: [db if b == 10 else -70 for b in range(14)]     # noqa: E731  one band of noise, 2400 to 3394 Hz
        r = {"kind": "hit", "rate": 16000, "frames": 4800, "peak": 0.5, "rms": 0.1, "moments": [0, 5, 15, 35, 75, 150, 300], "delay": 3,
             "env": [[4, -3], [8, 0], [25, -6], [60, -12], [120, -20], [200, -30]],
             "partials": [{"hz": [1500.0, 1500.0], "db": [-6, -3, -8, -14, -22, -32], "wide": 60}],
             "noise": [row(-9), row(-8), row(-12), row(-16), row(-25), row(-36)]}
        self.assertEqual(len(quiet), len(r["noise"][0]))
        sounds = [recipe.render(r, seed)[0] for seed in range(8)]
        self.assertTrue(all(max(abs(v) for v in x[:48]) == 0.0 for x in sounds))            # silent until it strikes
        at = lambda ms: 10 * math.log10(sum(sum(v * v for v in x[int(16 * ms) - 80: int(16 * ms) + 80]) for x in sounds) + 1e-12)   # noqa: E731
        for (a, da), (b, db) in zip(r["env"][1:], r["env"][2:]):
            self.assertAlmostEqual(at(b) - at(a), db - da, delta=2.5, msg=(a, b))             # the curve's falls, in the seeds' mean
        one = lambda x, ms: 10 * math.log10(sum(v * v for v in x[int(16 * ms) - 80: int(16 * ms) + 80]) + 1e-12)   # noqa: E731
        self.assertGreater(max(one(x, 60) for x in sounds) - min(one(x, 60) for x in sounds), 1.0)   # and each seed keeps its own grain

    def test_a_bent_tone_is_one_voice_whose_pitch_moves_and_its_loop_closes(self):
        bend = [[0, 20], [40, 30], [80, -60], [120, -120], [160, -40]]                    # sung mostly under its note, as a singer may
        r = {"kind": "tone", "rate": 32000, "period": 20, "periods": 320, "frames": 9600, "rms": 0.2, "attack": 3200, "steady": [0], "bend": bend}
        x, (start, end), note = recipe.render(r, 5)
        self.assertEqual((start, end), (3200, 3200 + 20 * 320))
        self.assertAlmostEqual(note, 69.0 + 12.0 * math.log2(32000 / 20 / 440.0), places=9)   # the pitch it is played by is its period's

        def turns(x, a, b):                                     # the wave's turns between two moments of the loop (ms)
            seg = x[start + int(32 * a): start + int(32 * b) + 1]
            return sum(1 for u, v in zip(seg, seg[1:]) if u < 0 <= v)
        self.assertGreater(turns(x, 5, 45) / turns(x, 100, 140), 2 ** (60 / 1200))         # higher where the bend is high than where it is low
        self.assertTrue(300 <= turns(x, 0, 200) < 320)                                     # under its note on the whole: fewer turns than periods
        steps = [abs(q - p) for p, q in zip(x[start:end], x[start + 1:end])]
        self.assertLess(abs(x[start] - x[end - 1]), 1.5 * max(steps))                      # the loop's end runs into its start: no step
        again = x[start:end] + x[start:end]
        self.assertEqual(sum(1 for u, v in zip(again, again[1:]) if u < 0 <= v), 2 * turns(x, 0, 200))   # and on a whole number of turns
        self.assertEqual(x, recipe.render(r, 5)[0])
        # the loop may be as long as the voice's own turn of its bend, not a whole number of its pitch's periods
        odd = recipe.render(dict(r, periods=317.37), 5)
        self.assertEqual(odd[1], (3200, 3200 + round(20 * 317.37)))
        self.assertLess(abs(odd[0][odd[1][0]] - odd[0][odd[1][1] - 1]), 1.5 * max(steps))
        # its harmonics at even steps round the loop: the fundamental alone through the first half, the fourth harmonic alone at the middle
        two = dict(r, steady=[0, -60, -60, 0], turn=[[0], [0], [-60, -60, -60, 0], [0]])
        y = recipe.render(two, 5)[0]
        self.assertGreater(turns(y, 90, 110) / turns(y, 15, 35), 3.0)
        # a wave whose own period is twice its pitch's: half the turns, the same pitch to play it by
        half = recipe.render(dict(r, under=2), 5)
        self.assertEqual(half[2], note)
        self.assertAlmostEqual(turns(half[0], 0, 200) / turns(x, 0, 200), 0.5, delta=0.01)

    def test_an_onset_lasts_as_long_as_it_is_given(self):
        r = {"kind": "tone", "rate": 16000, "period": 40, "periods": 1, "frames": 3240, "rms": 0.2, "attack": 3200,
             "steady": [0], "onset": [-60, -60, -60, 0]}        # the fourth harmonic alone at first, the fundamental alone once steady

        def turns(x, a, b):                                     # the wave's turns between two moments (ms)
            seg = x[16 * a: 16 * b + 1]
            return sum(1 for u, v in zip(seg, seg[1:]) if u < 0 <= v)
        whole, short = recipe.render(r, 2)[0], recipe.render(dict(r, onset_ms=20), 2)[0]
        self.assertGreater(turns(whole, 40, 80), 2 * turns(short, 40, 80))   # across the whole attack the onset is still there at 40 to 80 ms;
        self.assertAlmostEqual(turns(short, 40, 80), 16, delta=1)            # given 20 ms, the voice is the steady one by then
        self.assertTrue(turns(whole, 0, 10) >= 15 and turns(short, 0, 10) >= 15)   # and both begin as the onset
        self.assertEqual(whole[3200:], short[3200:])                         # the loop is the loop it was

    def test_the_voices_once_made_are_kept_and_read_back_whole(self):
        from pathlib import Path
        names = sorted(data.VOICES)[:3]                         # three voices stand for the set: the keeping does not look at what a voice is
        few = {n: data.VOICES[n] for n in names}
        game = dict(data.GAMES["ffvi"], samples={v["stands_for"]["ffvi"][0]: {} for v in few.values()})
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"BITCOMPOSER_CACHE_DIR": d}), \
                mock.patch.object(data, "VOICES", few), mock.patch.dict(data.GAMES, {"ffvi": game}):
            fresh = bit_voices.rendered()
            self.assertEqual(os.listdir(d), [])                 # making them keeps nothing: only what a song takes is kept
            self.assertEqual(bit_voices.kept(), fresh)
            files = os.listdir(d)
            self.assertEqual(len(files), 1)
            with mock.patch.object(recipe, "voice", side_effect=AssertionError("made again")):
                self.assertEqual(bit_voices.kept(), fresh)      # the next run reads them back, byte for byte, and makes nothing
            path = Path(d) / files[0]
            whole = path.read_bytes()
            for broken in (whole[:-10], whole[:40], b"", whole.replace(b"voices 1", b"voices 9", 1), whole[:-1] + bytes([whole[-1] ^ 1])):
                path.write_bytes(broken)                        # a file cut short, emptied, of another layout or with one bit turned:
                self.assertEqual(bit_voices.kept(), fresh)      # the voices are made again
                self.assertEqual(path.read_bytes(), whole)      # and kept again, the same file
            # a recipe changed is another making: its voices are kept under another name and the file before it is cleared away
            changed = dict(few, **{names[0]: dict(few[names[0]], seed=few[names[0]]["seed"] + 1)})
            before = bit_voices.made_from()
            with mock.patch.object(data, "VOICES", changed):
                self.assertNotEqual(bit_voices.made_from(), before)
                again = bit_voices.kept()
                self.assertNotEqual(again, fresh)
                self.assertEqual(again, bit_voices.rendered())
                self.assertEqual(len(os.listdir(d)), 1)
                self.assertNotEqual(os.listdir(d), files)
            # a folder that cannot be written costs only the making
            blocked = os.path.join(d, os.listdir(d)[0], "under-a-file")
            with mock.patch.dict(os.environ, {"BITCOMPOSER_CACHE_DIR": blocked}):
                self.assertEqual(bit_voices.kept(), fresh)

    def test_a_half_written_file_a_killed_run_left_is_cleared_away(self):
        """The voices are written beside their place under mkstemp's name and moved onto it whole; a run killed while
        writing left that file, which the clearing of other makings never matched (`*.bin`, the file is `*.bin.XXXX`), so
        it stayed for ever. Making the voices clears such files away; one written in the last LEFT_AFTER seconds may be
        another run's write still under way, and stays, as does another game's."""
        names = sorted(data.VOICES)[:3]
        few = {n: data.VOICES[n] for n in names}
        game = dict(data.GAMES["ffvi"], samples={v["stands_for"]["ffvi"][0]: {} for v in few.values()})
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"BITCOMPOSER_CACHE_DIR": d}), \
                mock.patch.object(data, "VOICES", few), mock.patch.dict(data.GAMES, {"ffvi": game}):
            old_name = f"voices-ffvi-{'0' * 24}.bin"
            left, writing, other = (os.path.join(d, f) for f in (old_name + ".k1ll3d", old_name + ".w41t1n", f"voices-othergame-{'0' * 24}.bin.k1ll3d"))
            for path in (left, writing, other):
                with open(path, "wb") as fh:
                    fh.write(bit_voices.KEPT + b"{\"made_from\":")       # what a write cut off part way leaves
            long_ago = os.path.getmtime(left) - bit_voices.LEFT_AFTER - 60
            os.utime(left, (long_ago, long_ago))
            os.utime(other, (long_ago, long_ago))
            fresh = bit_voices.kept()
            self.assertEqual(fresh, bit_voices.rendered())
            kept_as = os.path.basename(bit_voices._kept_file("ffvi"))
            self.assertEqual(sorted(os.listdir(d)), sorted([kept_as, os.path.basename(writing), os.path.basename(other)]))

    def test_a_song_on_kept_voices_is_the_song_on_voices_made_now(self):
        program = ("import hashlib, os, tempfile\nfrom bitcomposer import written\nfrom bitcomposer.spc import convert\n"
                   "out = written.compose_written(seed=11)\nwith tempfile.TemporaryDirectory() as d:\n"
                   "    convert.render(out['score'], os.path.join(d, 's.it'))\n"
                   "    print(hashlib.sha256(open(os.path.join(d, 's.it'), 'rb').read()).hexdigest(), len(os.listdir(os.environ['BITCOMPOSER_CACHE_DIR'])))\n")
        with tempfile.TemporaryDirectory() as d:
            first, second = (subprocess.run([sys.executable, "-c", program], cwd=ROOT, capture_output=True, text=True, timeout=600, check=True,
                                            env=dict(os.environ, PYTHONPATH=ROOT, BITCOMPOSER_CACHE_DIR=d, PYTHONDONTWRITEBYTECODE="1")).stdout.split() for _ in range(2))
        self.assertEqual(first, second)                         # made in one run, read back in the next: the same file of the song
        self.assertEqual(first[1], "1")

    def test_the_last_noise_band_a_recipe_gives_runs_to_the_top(self):
        def rises(rows):
            x = recipe.render({"kind": "hit", "rate": 32000, "frames": 3200, "peak": 0.5, "env": [], "partials": [], "noise": rows}, 3)[0]
            return sum(1 for a, b in zip(x, x[1:]) if a < 0 <= b)
        to_the_top = rises([[-70] * 14 + [0]] * 4)              # fifteen bands: the fifteenth is 9600 Hz to half the rate
        held_under = rises([[-70] * 14 + [0, -70]] * 4)         # sixteen: the fifteenth stops where the sixteenth starts
        self.assertGreater(to_the_top, held_under * 1.05)

    def test_every_sample_of_the_game_has_one_voice(self):
        g = data.GAMES["ffvi"]
        by = bit_voices.stands("ffvi")
        self.assertEqual(set(by), set(g["samples"]))
        self.assertTrue(all(v["stands_for"].get("ffvi") for v in data.VOICES.values()))
        used = {sid for pool in g["pools"].values() for sid in pool} | set(g["kit"].values())
        self.assertLessEqual(used, set(g["samples"]))
        self.assertTrue(all(n.startswith("bit_") and n == n.lower() for n in data.VOICES))
        self.assertEqual(sorted(bit_voices.names()), sorted(data.VOICES))

    def test_every_voice_is_the_sound_it_was(self):
        held = json.load(open(LOCK, encoding="utf-8"))["voices"]
        now = digests()
        self.assertEqual(sorted(now), sorted(held))
        self.assertEqual(sorted(n for n in held if now[n] != held[n]), [], "these voices are not the sounds they were")
        names = sorted(data.VOICES)[:4]
        program = ("import hashlib\nfrom bitcomposer.packs import bit_voices_data as d\nfrom bitcomposer.samples import recipe\n"
                   f"for n in {names!r}:\n    v = d.VOICES[n]\n    print(n + '=' + hashlib.sha256(recipe.voice(v['recipe'], v['seed'])[0]).hexdigest())\n")
        self.assertEqual(dict(x.split("=") for x in run(program, "4242")), {n: held[n] for n in names})   # under another hash seed

    def test_a_song_on_the_voices_is_the_song_a_pack_file_of_them_writes(self):
        from bitcomposer import written
        from bitcomposer.packs import packfile
        made = bit_voices.rendered()
        shaped = dict(bit_voices.pack_data(sounds=made), name="bitvoicestest")
        with tempfile.TemporaryDirectory() as d:
            for fname, (pcm, frames, rate) in bit_voices.audio(sounds=made).items():
                with wave.open(os.path.join(d, fname), "wb") as w:
                    w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(pcm)
            with open(os.path.join(d, "pack.json"), "w") as fh:
                json.dump(shaped, fh)
            self.addCleanup(packfile.unload, "bitvoicestest")
            for seed in (3, 11):
                a = written.compose_written(seed=seed, pack_file=os.path.join(d, "pack.json"))
                with mock.patch.object(written, "OWN_VOICES", True):
                    b = written.compose_written(seed=seed)
                self.assertEqual(b["sounds"], "bit")
                rows = lambda out: sorted((n.voice, round(n.start, 6), round(n.end or 0, 6), n.pitch, n.volume, n.adsr, n.gain,   # noqa: E731
                                           tuple(n.bends or ()), out["score"].key_of[n.brr]) for n in out["score"].notes)
                self.assertEqual(rows(a), rows(b), seed)
                self.assertLessEqual(set(b["score"].key_of.values()), set(data.GAMES["ffvi"]["samples"]))   # every voice on a sample id it stands for

    def test_the_voices_are_the_default_and_nothing_else_loads_them(self):
        program = ("import re, sys\nfrom bitcomposer import written, samples\nOFF\nout = written.compose_written(seed=3PACK)\n"
                   "print(out['sounds'], any(re.match(r'^bit_s[0-9a-f]{10}', k) for k in samples.INSTRUMENT_PRESETS), 'bitcomposer.packs.bit_voices' in sys.modules)\n")
        from bitcomposer import written
        self.assertTrue(written.OWN_VOICES)
        self.assertEqual(run(program.replace("OFF", "").replace("PACK", "")), ["bit", "True", "True"])              # a song with nothing named plays on them
        self.assertEqual(run(program.replace("OFF", "").replace("PACK", ", pack='mana'")), ["mana", "False", "False"])   # one of Classic's styled sets loads none
        self.assertEqual(run(program.replace("OFF", "written.OWN_VOICES = False").replace("PACK", "")), ["bit", "False", "False"])   # and off, the first set plays alone

    def test_the_sets_take_turns_in_one_process(self):
        steps = ["own:3", "mana:4", "first:5", "own:6", "first:5", "own:3"]
        together = [x.split("=", 1) for x in run(TURNS.replace("STEPS", repr(steps))) if "=" in x]   # a list: a step taken twice is compared both times
        self.assertEqual([step for step, _ in together], steps)
        alone = {step: dict(x.split("=", 1) for x in run(TURNS.replace("STEPS", repr([step]))) if "=" in x)[step] for step in sorted(set(steps))}
        for n, (step, song) in enumerate(together):
            self.assertEqual(song, alone[step], (n, step))


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        with open(LOCK, "w", encoding="utf-8") as fh:
            json.dump({"what": "bitComposer's own voices as they are: each voice's name and the sha256 of its 16-bit samples as "
                               "samples/recipe.py makes them from its recipe and seed", "voices": digests()}, fh, indent=1)
            fh.write("\n")
        print("wrote", LOCK)
    else:
        unittest.main()
