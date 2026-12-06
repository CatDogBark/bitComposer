"""tools/spc_check.py: its measures, and a conversion measured against the
emulator (synthetic: no game files). Run with: python3 -m unittest discover -s tests"""
import importlib.util
import math
import random
import subprocess
import sys
from array import array

from support import ROOT, os, unittest  # noqa: F401

# numpy, the tool's one extra (CONTRIBUTING.md), for its measures alone: the tool imports it where it is used, so the
# tests of the rest (the driver record, the families, the sweeps' bookkeeping, the traits) run without it
NUMPY = importlib.util.find_spec("numpy") is not None
from test_spc_convert import KON0, TINY, _have_openmpt, tiny  # noqa: E402
from bitcomposer.spc import convert, emulate  # noqa: E402

_spec = importlib.util.spec_from_file_location("spc_check", os.path.join(ROOT, "tools", "spc_check.py"))
check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check)


@unittest.skipUnless(NUMPY, "the measures need numpy")
class Measures(unittest.TestCase):
    def test_the_gap_and_the_sides_a_sound_is_on(self):
        self.assertAlmostEqual(check.gap_db([100.0] * 50, [200.0] * 50), 6.02, places=2)   # twice as loud
        self.assertEqual(check.gap_db([100.0] * 50, [100.0] * 50), 0.0)
        left = array("h", (v for i in range(16000) for v in (int(8000 * math.sin(i / 5)), 0)))
        self.assertEqual(check.active_sides(left), (0,))                     # a hard-left voice: the right is not scored

    def test_tone_tells_a_hiss_from_a_beep(self):
        r = random.Random(1)
        hiss = [r.randint(-8000, 8000) for _ in range(2 * 16000)]
        beep = [int(8000 * math.sin(2 * math.pi * 1000 * (i // 2) / 32000)) for i in range(2 * 16000)]
        self.assertGreater(check.tone(hiss, hiss), 0.99)
        self.assertLess(check.tone(hiss, beep), 0.5)


@unittest.skipUnless(NUMPY, "the measures need numpy")
@unittest.skipUnless(emulate.available() and _have_openmpt(), "needs the compiled emulator and libopenmpt")
class Conversion(unittest.TestCase):
    def test_a_voice_alone_leaves_out_the_snapshot_s_echo_tail(self):
        # no note keyed, but the echo buffer (32 ms at 0x8000, echo writes on) holds what played
        # before the snapshot: the mix plays that tail out, no voice alone does
        from bitcomposer import spc
        data = bytearray(tiny(()).raw)
        for reg, v in ((0x6D, 0x80), (0x7D, 0x02), (0x2C, 0x40), (0x3C, 0x40), (0x0D, 0x40), (0x0F, 0x7F),
                       (0x0C, 0x7F), (0x1C, 0x7F), (0x6C, 0x00)):
            data[spc.DSP + reg] = v
        r = random.Random(2)
        data[spc.RAM + 0x8000:spc.RAM + 0x8000 + 4096] = bytes(r.randrange(256) for _ in range(4096))
        snap = spc.read(bytes(data))
        self.assertGreater(max(map(abs, check.emulated(snap, 0.1))), 1000)
        self.assertEqual(max(max(map(abs, a)) for a in check.each_alone(snap, 0.1).values()), 0)

    def test_a_tiny_driver_measures_as_itself(self):
        # without its echo (a steady tone's repeats stack as the hardware's only by chance on IT's
        # 10 ms rows: docs/SPC-IMPORT.md) and at a volume IT can reach (50 a side is IT volume 50 of
        # 64; the tiny driver's 100 would need 100): this is about the measuring
        quiet = {0x4D: 0, 0x00: 50, 0x01: 50}
        snap = tiny(tuple((r, quiet.get(r, v)) for r, v in TINY) + KON0)
        song = convert.convert(snap, 1.5)
        ref = check.emulated(snap, 1.0, 0)
        own, echo, master = check.channels_of(song, 0)
        it = check.render_channels(song, {own, master, *echo}, 1.0)
        sides = check.active_sides(ref)
        m = check.compare(ref, it, sides)
        self.assertEqual(sides, (0, 1))
        self.assertLess(m["gap_db"], 1.5)
        self.assertAlmostEqual(m["level"], 1.0, delta=0.25)
        self.assertGreater(check.tone(ref, it, sides), 0.9)
        dry, wet = check.echo_split(snap, 0, 1.0, ref)
        self.assertLess(check.rms(wet[0::2]), 0.01 * check.rms(dry[0::2]))      # no echo sent: the solo is all dry
        echoing = tiny()
        dry, wet = check.echo_split(echoing, 0, 1.0)
        self.assertGreater(check.rms(wet[0::2]) / check.rms(dry[0::2]), 0.2)  # the echo, apart from the dry sound


class DriverRecord(unittest.TestCase):
    def test_a_block_between_its_markers_and_nothing_else(self):
        text = "before\n<!-- generated: x -->\nold\n<!-- end generated -->\nafter\n"
        self.assertEqual(check.fill(text, "x", "new\n"), "before\n<!-- generated: x -->\nnew\n<!-- end generated -->\nafter\n")
        with self.assertRaises(ValueError):
            check.fill(text, "y", "new")

    def test_the_record_from_traits_and_a_sweep(self):
        import json
        import tempfile
        trait = {"notes": 100, "tick_hz": 50.0, "on_ticks": True, "adsr_share": 1.0, "rewritten_share": 0.0,
                 "envelope_writes_per_note": 0.0, "pitch_writes_per_note": 1.0, "noise_notes": 0, "pitch_modulated": False,
                 "echo_delay_ms": 80, "echo_feedback": 0.5, "echo_volume": 0.25, "echo_inverted": False, "echo_filter_dc": 1.0,
                 "master_volume": 127, "median_note_s": 0.2, "artist": "A Composer"}
        traits = [dict(trait, game_folder=g, song=f"{g} {i}", game=f"Tagged {g}") for g in ("one", "two") for i in range(3)]
        voices = {"0": {"rms": 900, "tone": 0.99, "contour": 0.98, "gap_db": 0.5, "level": 1.0}}
        results = [{"game": g, "song": f"{g} {i}", "emu_rms": 900, "contour": 0.97, "gap_db": 0.4, "level": 1.0, "voices": voices}
                   for g in ("one", "two") for i in range(3)]
        with tempfile.TemporaryDirectory() as d:
            docs, root = os.path.join(d, "drivers"), os.path.join(d, "spc")
            os.makedirs(os.path.join(docs, "snes")); os.makedirs(root)
            with open(os.path.join(docs, "README.md"), "w") as fh:
                fh.write("<!-- generated: games snes -->\n<!-- end generated -->\n<!-- generated: composers snes -->\n<!-- end generated -->\n")
            with open(os.path.join(docs, "snes", "README.md"), "w") as fh:
                fh.write("<!-- generated: scores -->\n<!-- end generated -->\n")
            with open(os.path.join(root, "drivers.json"), "w") as fh:
                json.dump({"one": {"driver": "shared", "game": "Game One"}, "two": "shared"}, fh)
            for name, data in (("traits.json", traits), ("results.jsonl", results)):
                with open(os.path.join(d, name), "w") as fh:
                    fh.write(json.dumps(data) if name.endswith(".json") else "\n".join(map(json.dumps, data)))
            class Args:
                spc_root, traits, results = root, os.path.join(d, "traits.json"), os.path.join(d, "results.jsonl")
            Args.docs = docs
            self.assertEqual(check.cmd_doc(Args), 0)
            with open(os.path.join(docs, "snes", "shared.md")) as fh:
                driver = fh.read()
            with open(os.path.join(docs, "README.md")) as fh:
                index = fh.read()
        self.assertIn("| Game One | A Composer | 3 (3) |", driver)                 # the manifest's name
        self.assertIn("| Tagged two | A Composer | 3 (3) |", driver)                # else the tags'
        self.assertIn("| Clock | 50 Hz, on its ticks (6 songs) |", driver)         # both games, one driver
        self.assertIn("to write", driver)                                         # a new driver's file, to fill in
        self.assertIn("[shared](snes/shared.md)", index)


def driver(base: int, body: bytes) -> bytes:
    """An SPC file whose driver at `base` calls `body` (at base + 0x100) over and over, stopped
    on body's RET: what it runs is found through the return address on its stack."""
    from bitcomposer import spc
    data = bytearray(spc.SIZE)
    data[:len(spc.MAGIC)] = spc.MAGIC
    data[0x23] = 27
    sub = base + 0x100
    data[spc.RAM + base:spc.RAM + base + 5] = bytes([0x3F, sub & 0xFF, sub >> 8, 0x2F, 0xFB])   # CALL sub; BRA base
    data[spc.RAM + sub:spc.RAM + sub + len(body) + 1] = body + b"\x6F"                           # ...; RET
    data[0x25:0x27] = (sub + len(body)).to_bytes(2, "little")
    data[0x2B] = 0xEF
    data[spc.RAM + 0x1F0:spc.RAM + 0x1F2] = (base + 3).to_bytes(2, "little")
    return bytes(data)


# sixteen instructions writing the SNES chip in a loop, and another driver's fifteen
BODY = bytes([0xE8, 0x4C, 0xC4, 0xF2, 0xE8, 0x01, 0xC4, 0xF3, 0x8F, 0x5C, 0xF2, 0x8F, 0x00, 0xF3, 0x3D,
              0xC8, 0x08, 0xD0, 0xED, 0xDD, 0x5D, 0x1C, 0x7D, 0xBC, 0xFC, 0x8D, 0x10])
OTHER = bytes([0xCD, 0x07, 0xF5, 0x00, 0x30, 0xD4, 0x20, 0x1D, 0x10, 0xF8, 0xE4, 0x40, 0x9F, 0xCF, 0xEB, 0x41,
               0xAB, 0x41, 0x6D, 0xEE, 0x0B, 0x42, 0x2D, 0xAE])


class Family(unittest.TestCase):
    def test_a_driver_moved_elsewhere_still_matches_itself(self):
        from bitcomposer import spc
        here, moved = spc.read(driver(0x0800, BODY)), spc.read(driver(0x2400, BODY.replace(b"\x4C", b"\x3C")))
        other = spc.read(driver(0x0800, OTHER))
        self.assertEqual(len(check.driver_code(here)), 2 + 16 + 1)               # the loop, the body and its RET
        self.assertEqual(check.shared_code(check.code_runs(check.driver_code(here)), check.code_runs(check.driver_code(moved))), 1.0)
        self.assertEqual(check.shared_code(check.code_runs(check.driver_code(here)), check.code_runs(check.driver_code(other))), 0.0)

    def test_the_nearest_games_and_their_drivers(self):
        import contextlib
        import io
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            for game, base, body in (("one", 0x0800, BODY), ("two", 0x3000, BODY), ("three", 0x0800, OTHER)):
                os.makedirs(os.path.join(d, game))
                for i in range(3):
                    with open(os.path.join(d, game, f"{i}.spc"), "wb") as fh:
                        fh.write(driver(base + 0x10 * i, body))
            with open(os.path.join(d, "drivers.json"), "w") as fh:
                json.dump({"one": "known"}, fh)
            class Args:
                spc_root, workers = d, 1
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(check.cmd_family(Args), 0)
        lines = out.getvalue().splitlines()
        self.assertIn("two (not in drivers.json): one 1.00 (known), three 0.00 (not in drivers.json)", lines)


class Sweeps(unittest.TestCase):
    def rec(self, song, key, gap, tone, driver="d"):
        return {"game": "g", "song": song, "driver": driver, "key": key, "emu_rms": 900, "contour": 0.95, "gap_db": gap,
                "level": 1.0, "voices": {"0": {"rms": 900, "tone": tone, "contour": 0.95, "gap_db": gap, "level": 1.0}}}

    def test_what_moved_between_two_sweeps(self):
        before = [self.rec("same", "k1", 1.0, 0.9), self.rec("fixed", "k2", 3.0, 0.5), self.rec("broken", "k3", 0.5, 0.99)]
        now = [self.rec("same", "k1", 1.0, 0.9), self.rec("fixed", "k2b", 0.4, 0.98), self.rec("broken", "k3b", 2.5, 0.6)]
        lines = check.moved(now, before)
        self.assertIn("2 songs' modules changed, 1 the same", lines[0])
        better, worse = lines.index("Better (1):"), lines.index("Worse (1):")
        self.assertIn("g/fixed", lines[better + 1])
        self.assertIn("g/broken", lines[worse + 1])

    def test_a_smoke_set_takes_each_driver_s_worst(self):
        results = [self.rec(f"s{i}", None, gap=i / 10, tone=1 - i / 100, driver=d) for d in ("a", "b") for i in range(10)]
        picked = check.smoke_set(results + [{"game": "g", "song": "failed", "error": "x"}], 4)
        self.assertEqual(picked, {("g", "s9"), ("g", "s8"), ("g", "failed")})   # the same songs for both drivers here

    def test_a_song_cut_short_by_it_s_patterns_is_at_a_limit(self):
        # a song longer than IT's 200 patterns hold stops at their end (info "cut": the seconds left out): the report
        # lists it with the songs at IT's other limits, where it had gone unsaid
        import contextlib
        import io
        import json
        import tempfile
        limits = {"instruments": 10, "samples": 10, "unbaked": 0, "off_keys": 0}
        recs = [dict(self.rec("long", "k1", 1.0, 0.9), cut=100.0, **limits), dict(self.rec("short", "k2", 1.0, 0.9), cut=0.0, **limits)]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "results.jsonl")
            with open(path, "w") as fh:
                fh.write("\n".join(map(json.dumps, recs)))
            class Args:
                results, against, top = path, None, 15
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(check.cmd_report(Args), 0)
        lines = out.getvalue().splitlines()
        at = next(i for i, line in enumerate(lines) if line.startswith("At an IT limit"))
        self.assertTrue(lines[at].endswith(": 1"))
        self.assertIn("g/long", lines[at + 1])
        self.assertIn("100.0 s past IT's patterns left out", lines[at + 1])


class WithoutNumpy(unittest.TestCase):
    def test_the_tool_runs_without_numpy_but_for_its_measures(self):
        # numpy is the measures' alone: imported at the top, it kept the whole tool (and every test of it) from a
        # machine without it, though traits, doc, family and report never use it
        program = (
            "import importlib.util, sys\n"
            "sys.modules['numpy'] = None\n"                       # as on a machine without it: importing it fails
            f"sys.path.insert(0, {ROOT!r})\n"
            f"spec = importlib.util.spec_from_file_location('spc_check', {os.path.join(ROOT, 'tools', 'spc_check.py')!r})\n"
            "check = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(check)\n"
            "text = '<!-- generated: x -->\\nold\\n<!-- end generated -->\\n'\n"
            "assert check.fill(text, 'x', 'new') == '<!-- generated: x -->\\nnew\\n<!-- end generated -->\\n'\n"
            "assert check.moved([], [])[0].startswith('Since then: 0 songs')\n"
            "try:\n"
            "    check.rms([1.0, 2.0])\n"
            "except ImportError:\n"
            "    print('the measures ask for numpy')\n"
        )
        done = subprocess.run([sys.executable, "-c", program], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip(), "the measures ask for numpy")


@unittest.skipUnless(NUMPY, "the measures need numpy")
@unittest.skipUnless(emulate.available() and _have_openmpt(), "needs the compiled emulator and libopenmpt")
class Reuse(unittest.TestCase):
    def test_a_song_unchanged_is_not_measured_again(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "spc", "g")); os.makedirs(os.path.join(d, "out", "it"))
            path = os.path.join(d, "spc", "g", "one.spc")
            with open(path, "wb") as fh:
                fh.write(tiny().raw)
            check._init(os.path.join(d, "out"), {}, 1.0)
            first = check.measure(path)
            check._init(os.path.join(d, "out"), {}, 1.0, {("g", "one"): first})
            again = check.measure(path)
            self.assertTrue(again.get("reused"))
            self.assertEqual((again["key"], again["voices"]), (first["key"], first["voices"]))
            quieter = {0x00: 50, 0x01: 50}
            with open(path, "wb") as fh:
                fh.write(tiny(tuple((r, quieter.get(r, v)) for r, v in TINY) + KON0).raw)
            changed = check.measure(path)
            self.assertFalse(changed.get("reused"))
            self.assertNotEqual(changed["key"], first["key"])


@unittest.skipUnless(emulate.available(), "needs the compiled emulator")
class Traits(unittest.TestCase):
    def test_what_the_tiny_driver_does(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "tiny"))
            path = os.path.join(d, "tiny", "one note.spc")
            with open(path, "wb") as fh:
                fh.write(tiny().raw)
            t = check.song_traits(path)
        self.assertEqual((t["game_folder"], t["song"], t["notes"]), ("tiny", "one note", 1))
        self.assertEqual((t["echo_delay_ms"], t["echo_feedback"], t["echo_sending"]), (32, 0.5, 1))
        self.assertEqual((t["adsr_share"], t["master_volume"]), (0.0, 127))      # GAIN direct, the master full
        self.assertFalse(t["pitch_modulated"])


if __name__ == "__main__":
    unittest.main()
