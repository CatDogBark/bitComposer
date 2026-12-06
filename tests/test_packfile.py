"""Pack files: the format, the loader, the CLI. Run with: python3 -m unittest discover -s tests"""
import json
import math
import random
import shutil
import struct
import unittest
import wave
from pathlib import Path
from unittest import mock

from support import os, samples, tempfile, unittest  # noqa: F401,F811
from bitcomposer import cli  # noqa: E402
from bitcomposer.packs import PACKS, PACK_NAMES  # noqa: E402
from bitcomposer.packs import packfile as pf  # noqa: E402


def write_wav(path, values, rate=22050, width=2, channels=1):
    """values in -1..1, one per frame, written to every channel."""
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels); w.setsampwidth(width); w.setframerate(rate)
        out = bytearray()
        for v in values:
            for _ in range(channels):
                if width == 1:
                    out += bytes([128 + int(v * 127)])
                else:
                    out += int(v * (2 ** (8 * width - 1) - 1)).to_bytes(width, "little", signed=True)
        w.writeframes(bytes(out))


class PackFiles(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        d = self.dir.name
        write_wav(os.path.join(d, "flute.wav"),
                  [math.sin(2 * math.pi * 441 * i / 22050) * min(1, i / 600) for i in range(22050)])
        r = random.Random(1)
        write_wav(os.path.join(d, "thump.wav"),
                  [0.7 * math.sin(2 * math.pi * 60 * i / 22050) * math.exp(-i / 2500)
                   + r.uniform(-.2, .2) * math.exp(-i / 300) for i in range(8000)])
        self.pack = {"bitcomposer_pack": 1, "name": "testpack", "label": "Test pack", "palette": "snes",
                     "voices": {"lead": ["flute"], "drums": {"kick": "thump"}},
                     "habits": {"tempo": {"slow": 1, "medium": 3}, "echo": 1.0, "echo_feedback": [0.4, 0.5]},
                     "samples": {"flute": {"file": "flute.wav", "hz": 441, "loop": [11025, 22050], "release": "flute"},
                                 "thump": {"file": "thump.wav"}}}

    def save(self, pack=None):
        path = os.path.join(self.dir.name, "pack.json")
        with open(path, "w") as fh:
            json.dump(pack or self.pack, fh)
        return path

    def load(self, pack=None):
        name = pf.load_pack_file(self.save(pack))
        self.addCleanup(pf.unload, name)
        return name

    def test_builtin_packs_read_back_through_the_format(self):
        """Everything a built-in pack says, a pack file can say: each one
        written as pack file data and read back is the same table."""
        for name in PACK_NAMES:
            data = json.loads(json.dumps(pf.to_data(name)))
            parsed, own = pf.parse(data, self.dir.name, source=name)
            expected = dict(PACKS[name]); expected.setdefault("trims", {})
            self.assertEqual(parsed["table"], expected, name)
            self.assertEqual(own, {})

    def test_a_pack_file_with_its_own_voices_composes(self):
        name = self.load()
        self.assertEqual(name, "testpack")
        self.assertNotIn(name, PACK_NAMES)                 # never in SOUND's random draw
        self.assertEqual(PACKS[name]["voices"]["alt_lead"], ["testpack_flute"])   # filled from the lead
        self.assertEqual(PACKS[name]["habits"]["echo_feedback"], (0.4, 0.5))
        self.assertEqual(PACKS[name]["voices"]["drums"]["snare"], "snes_snare")   # the palette's kit fills in
        # the kit voice is percussion though its name says nothing; the flute sustains, with its release
        self.assertTrue(samples.is_percussion("testpack_thump"))
        self.assertFalse(samples.is_struck("testpack_flute"))
        self.assertEqual(samples.PRESET_RELEASE["testpack_flute"], "flute")
        from bitcomposer import instruments, written
        flute = instruments._make_sample("testpack_flute")
        self.assertEqual(flute.name, "Testpack Flute")
        # in tune: a 441 Hz recording at 22050 Hz plays middle C at its C5Speed
        self.assertEqual(flute.c5_speed, round(22050 * 2 ** ((60 - (69 + 12 * math.log2(441 / 440))) / 12)))
        self.assertEqual((flute.sus_loop_start, flute.sus_loop_end), (11025, 22050))
        # a written song plays on it, and the same seed is the same song (Classic plays its own sounds: it takes no pack file)
        out = written.compose_written("default", None, 3, pack_file=self.save())
        self.assertEqual(out["sounds"], name)
        again = written.compose_written("default", None, 3, pack_file=self.save())
        self.assertEqual([(n.voice, n.start, n.pitch) for n in again["score"].notes], [(n.voice, n.start, n.pitch) for n in out["score"].notes])
        # unloading takes it all back out
        pf.unload(name)
        self.assertNotIn(name, PACKS)
        self.assertNotIn("testpack_flute", samples.INSTRUMENT_PRESETS)
        self.assertFalse(samples.is_percussion("testpack_thump"))

    def test_two_packs_whose_voice_keys_coincide_do_not_load_together(self):
        """A voice is registered as name_key and both halves may hold underscores: `game` with `strings_soft` and
        `game_strings` with `soft` would share `game_strings_soft`, and unloading the second had taken the first's
        voice away (reported by an outside scan 2026-10-22). The second load is refused, with the pack to rename."""
        first = dict(self.pack, name="game", voices={"lead": ["strings_soft"]},
                     samples={"strings_soft": {"file": "flute.wav", "hz": 441, "loop": [11025, 22050], "release": "flute"}})
        self.load(first)
        second = dict(self.pack, name="game_strings", voices={"lead": ["soft"]},
                      samples={"soft": {"file": "flute.wav", "hz": 441, "loop": [11025, 22050], "release": "flute"}})
        d2 = tempfile.TemporaryDirectory(); self.addCleanup(d2.cleanup)
        shutil.copy(os.path.join(self.dir.name, "flute.wav"), d2.name)
        path = os.path.join(d2.name, "pack.json")
        with open(path, "w") as fh:
            json.dump(second, fh)
        with self.assertRaises(pf.PackError) as cm:
            pf.load_pack_file(path)
        self.assertIn("game_strings_soft", str(cm.exception))
        self.assertIn("'game'", str(cm.exception))
        self.assertNotIn("game_strings", pf._loaded)                           # nothing of it registered

    def test_a_voice_whose_registered_name_is_a_built_in_voice_is_refused(self):
        """The same collision with a built-in voice: a pack `mmx` with a sample `bell` would register `mmx_bell`, which is
        megamanx's. It had loaded over it (`--pack megamanx` played the pack's sample) and unloading it had taken the
        built-in voice away for the rest of the run."""
        self.assertIn("mmx_bell", pf.BUILTIN_VOICES)
        self.assertIn("mmx_bell", PACKS["megamanx"]["voices"]["arp"])
        builtin = samples.INSTRUMENT_PRESETS["mmx_bell"]
        pack = dict(self.pack, name="mmx", voices={"lead": ["bell"]},
                    samples={"bell": {"file": "flute.wav", "hz": 441, "loop": [11025, 22050], "release": "flute"}})
        with self.assertRaises(pf.PackError) as cm:
            self.load(pack)
        self.assertIn("'bell'", str(cm.exception))
        self.assertIn("mmx_bell", str(cm.exception))
        self.assertIn("built-in voice", str(cm.exception))
        self.assertNotIn("mmx", pf._loaded)                                    # nothing of it registered
        self.assertIs(samples.INSTRUMENT_PRESETS["mmx_bell"], builtin)         # the built-in voice is the one it was
        pf.unload("mmx")
        self.assertIs(samples.INSTRUMENT_PRESETS["mmx_bell"], builtin)         # and unloading the name takes nothing away
        self.assertGreater(samples.generate_instrument("mmx_bell")["length"], 0)

    def test_loading_again_is_free_and_a_changed_file_reloads(self):
        name = self.load()
        before = samples.INSTRUMENT_PRESETS["testpack_flute"]
        self.assertEqual(pf.load_pack_file(self.save()), name)        # rewritten, same bytes: reloaded
        self.pack["habits"]["tempo"] = {"fast": 1}
        self.load()
        self.assertEqual(PACKS[name]["habits"]["tempo"], {"fast": 1})
        self.assertIsNot(samples.INSTRUMENT_PRESETS["testpack_flute"], before)

    def test_the_cli_composes_with_a_pack_file(self):
        path = self.save()
        self.addCleanup(pf.unload, "testpack")
        args = cli.build_parser().parse_args(["--classic", "--pack-file", path, "--sound", "chip", "-s", "5",
                                              "-o", os.path.join(self.dir.name, "song.it")])
        with self.assertRaises(ValueError) as cm:                    # Classic plays its own sounds and reads no pack file
            cli.compose_from_args(args)
        self.assertIn("--classic takes no --pack-file", str(cm.exception))
        self.assertFalse(os.path.exists(os.path.join(self.dir.name, "song.it")))
        args = cli.build_parser().parse_args(["--pack-file", path, "-s", "5", "-o", os.path.join(self.dir.name, "written.it")])
        out, info = cli.compose_from_args(args)                      # the writer, on the pack file's samples (2.0)
        self.assertTrue(os.path.exists(out))
        self.assertEqual(info["sounds"], "testpack")

    def test_mistakes_are_named_with_where_they_are(self):
        def broken(change, expect):
            pack = json.loads(json.dumps(self.pack))
            change(pack)
            with self.assertRaises(pf.PackError) as cm:
                pf.load_pack_file(self.save(pack))
            self.assertIn(expect, str(cm.exception))
        broken(lambda p: p.pop("bitcomposer_pack"), "bitcomposer_pack: must be 1 or 2")
        broken(lambda p: p.update(name="ffvi"), "name: 'ffvi' is a built-in sound")
        broken(lambda p: p.update(name="Bad Name"), "name: lower-case")
        broken(lambda p: p.update(palette="nes"), "palette: one of")
        broken(lambda p: p["habits"].update(tempo={"medum": 1}), "habits.tempo.medum: not one of slow, medium, fast")
        broken(lambda p: p["habits"].update(tempos={"slow": 1}), "habits.tempos: not a habit")
        broken(lambda p: p["habits"].update(echo=2), "habits.echo: a chance from 0 to 1")
        broken(lambda p: p["voices"].update(lead=["flute", "nosuch"]), "voices.lead[1]: 'nosuch' is neither")
        broken(lambda p: p["voices"].update(drums={"cowbell": "thump"}), "voices.drums.cowbell: not a kit piece")
        broken(lambda p: p["samples"]["flute"].update(loop=[0, 99999]), "samples.flute.loop: start and end inside")
        broken(lambda p: p["samples"]["flute"].update(file="missing.wav"), "samples.flute.file: no such file")
        broken(lambda p: p["samples"]["flute"].pop("hz"), "samples.flute: a tonal voice needs its pitch")
        broken(lambda p: p["samples"]["flute"].pop("loop"), "samples.flute.release: a release fades")
        broken(lambda p: p["samples"].update(snes_brass=p["samples"]["flute"]), "samples.snes_brass: a built-in voice")
        broken(lambda p: p.update(trims={"kick": 99}), "trims.kick: a channel volume")
        broken(lambda p: p.update(extra=1), "extra: not a pack field")

    def test_a_samples_file_stays_in_the_packs_folder(self):
        """A sample's file is named relative to the pack file, and only inside its folder: an absolute name, a `..`, and
        on Windows a drive-relative (`C:x.wav`), rooted (`\\x.wav`) or UNC name (`\\\\host\\share\\x.wav`, a share on
        another machine, which Windows opens with the user's credentials) had been read wherever they pointed. Refused
        from the name, by POSIX's and Windows' rules alike on every system, before anything is opened."""
        outside = os.path.join(os.path.dirname(self.dir.name), f"outside-{os.path.basename(self.dir.name)}.wav")
        shutil.copy(os.path.join(self.dir.name, "flute.wav"), outside)
        self.addCleanup(os.remove, outside)
        refused = (outside, "../" + os.path.basename(outside), "sub/../../" + os.path.basename(outside), "sub/../flute.wav",
                   "C:flute.wav", "C:/flute.wav", "C:\\flute.wav", "\\flute.wav", "/flute.wav",
                   "\\\\host\\share\\flute.wav", "//host/share/flute.wav", "sub\\..\\..\\flute.wav")
        for name in refused:
            with self.subTest(name=name):
                self.assertFalse(pf.stays_inside(name))
                pack = json.loads(json.dumps(self.pack))
                pack["samples"]["flute"]["file"] = name
                with mock.patch.object(pf, "read_wav", side_effect=AssertionError(f"{name} was opened")), \
                        mock.patch.object(wave, "open", side_effect=AssertionError(f"{name} was opened")):
                    with self.assertRaises(pf.PackError) as cm:
                        pf.load_pack_file(self.save(pack))
                self.assertIn("samples.flute.file: a file beside the pack file or in a folder under it", str(cm.exception))
        os.mkdir(os.path.join(self.dir.name, "sub"))
        shutil.copy(os.path.join(self.dir.name, "flute.wav"), os.path.join(self.dir.name, "sub", "flute.wav"))
        for name in ("flute.wav", "sub/flute.wav", "./sub/flute.wav"):                 # beside it, or in a folder under it
            with self.subTest(name=name):
                self.assertTrue(pf.stays_inside(name))
                pack = json.loads(json.dumps(self.pack))
                pack["samples"]["flute"]["file"] = name
                self.assertEqual(self.load(pack), "testpack")
                pf.unload("testpack")

    def test_every_malformed_input_is_a_pack_error(self):
        """Whatever is wrong with a pack file or its WAVs, load_pack_file says so as a PackError, the one exception its
        callers catch. A name of the wrong type, a table's model that is no object, a palette or release that cannot be
        looked up, JSON nested past what the reader follows, and a WAV cut short after its header had escaped as
        TypeError, AttributeError, RecursionError, IndexError and struct.error (the last only when a song came to play the
        voice); a format of `true` had been read as format 1."""
        def spec(**over):
            return dict(self.pack["samples"]["flute"], **over)

        def tabled(tables):
            return {"bitcomposer_pack": 2, "tables": tables}

        entry = {"what": "", "shape": [], "mixture": False, "units": 1, "songs": 1, "model": {"contexts": [], "vocabulary": []}}
        changes = {
            "the file a list": {"__whole__": []},
            "the file a number": {"__whole__": 3},
            "name a list": {"name": ["testpack"]},
            "name an object": {"name": {"a": 1}},
            "name a number": {"name": 3},
            "format true": {"bitcomposer_pack": True},
            "format a list": {"bitcomposer_pack": [1]},
            "format a string": {"bitcomposer_pack": "1"},
            "palette a list": {"palette": ["snes"]},
            "palette an object": {"palette": {"snes": 1}},
            "label a list": {"label": ["Test"]},
            "samples a list": {"samples": ["flute.wav"]},
            "a sample a list": {"samples": {"flute": ["flute.wav"]}},
            "a sample's file a list": {"samples": {"flute": spec(file=["flute.wav"])}},
            "a sample's file a number": {"samples": {"flute": spec(file=7)}},
            "a sample's release a list": {"samples": {"flute": spec(release=["flute"])}},
            "a sample's release an object": {"samples": {"flute": spec(release={"flute": 1})}},
            "a sample's loop of strings": {"samples": {"flute": spec(loop=["0", "9"])}},
            "a sample's envelope a list": {"samples": {"flute": spec(envelope=[1, 2])}},
            "a sample's volume a string": {"samples": {"flute": spec(volume="60")}},
            "a sample's hz a string": {"samples": {"flute": spec(hz="441")}},
            "a tonal reading's release a list": {"samples": {"thump": {"file": "thump.wav", "tonal": {"hz": 60, "loop": [0, 100], "release": ["bass"]}}}},
            "voices a list": {"voices": ["flute"]},
            "a pool a string": {"voices": {"lead": "flute"}},
            "a pool of lists": {"voices": {"lead": [["flute"]]}},
            "the kit a list": {"voices": {"drums": ["thump"]}},
            "a kit piece a list": {"voices": {"drums": {"kick": ["thump"]}}},
            "bass_hi a list": {"voices": {"bass_hi": ["flute"]}},
            "habits a list": {"habits": ["tempo"]},
            "a weighted habit a list": {"habits": {"tempo": ["slow"]}},
            "echo_feedback of strings": {"habits": {"echo_feedback": ["0.4", "0.5"]}},
            "power_chords of numbers": {"habits": {"power_chords": [1]}},
            "lead_ranges a list": {"habits": {"lead_ranges": [60, 72]}},
            "trims a list": {"trims": [64]},
            "a trim a string": {"trims": {"kick": "64"}},
            "tables a list": tabled([]),
            "tables' source a list": tabled({"source": [], "tables": {}}),
            "tables' tables a list": tabled({"source": {}, "tables": []}),
            "a table a list": tabled({"source": {}, "tables": {"t": []}}),
            "a table missing its model": tabled({"source": {}, "tables": {"t": {k: v for k, v in entry.items() if k != "model"}}}),
            "a mixture's model a list": tabled({"source": {}, "tables": {"t": dict(entry, mixture=True, model=[])}}),
            "a plain model a list": tabled({"source": {}, "tables": {"t": dict(entry, model=[])}}),
            "a mixture's table a list": tabled({"source": {}, "tables": {"t": dict(entry, mixture=True, model={"table": []})}}),
            "a model's contexts an object": tabled({"source": {}, "tables": {"t": dict(entry, model={"contexts": {}, "vocabulary": []})}}),
        }
        with open(os.path.join(self.dir.name, "flute.wav"), "rb") as fh:
            flute = fh.read()

        def riff(fmt_tag=1, ch=1, rate=22050, width=2, frames=400, data=None, data_size=None):
            body = data if data is not None else bytes(frames * ch * width)
            fmt = struct.pack("<HHIIHH", fmt_tag, ch, rate, rate * ch * width, ch * width, 8 * width)
            inner = b"WAVE" + b"fmt " + struct.pack("<I", 16) + fmt + b"data" + struct.pack("<I", len(body) if data_size is None else data_size) + body
            return b"RIFF" + struct.pack("<I", len(inner)) + inner

        wavs = {
            "an empty WAV": b"",
            "a WAV that is no RIFF": b"this is not a wave file at all",
            "a WAV of its header alone": flute[:20],
            "a WAV cut in its format": flute[:30],
            "a 16-bit WAV cut short": flute[:len(flute) // 2],
            "an 8-bit WAV cut short": riff(width=1, frames=400)[:44 + 200],
            "a stereo WAV cut short": riff(ch=2, frames=400)[:44 + 800],
            "a float WAV": riff(fmt_tag=3, width=4),
            "a WAV of no channels": riff(ch=0),
            "a WAV of 40-bit samples": riff(width=5),
            "a WAV at no rate": riff(rate=0),
            "a WAV whose header says four billion bytes": riff(data_size=0xFFFFFFF0),
        }
        texts = {"not JSON": b"{", "not UTF-8": b"\xff\xfe\x00{", "nested past the reader": b"[" * 200_000 + b"]" * 200_000}
        cases = [(k, "data", v) for k, v in changes.items()] + [(k, "wav", v) for k, v in wavs.items()] + [(k, "text", v) for k, v in texts.items()]
        cases.append(("a WAV that is a folder", "folder", None))
        path = os.path.join(self.dir.name, "pack.json")
        wav = os.path.join(self.dir.name, "flute.wav")
        for what, kind, change in cases:
            with self.subTest(what):
                if kind == "data":
                    pack = change["__whole__"] if "__whole__" in change else dict(json.loads(json.dumps(self.pack)), **change)
                    with open(path, "w") as fh:                                       # save() would take an empty list for no pack
                        json.dump(pack, fh)
                elif kind == "text":
                    with open(path, "wb") as fh:
                        fh.write(change)
                else:
                    self.save()
                    os.remove(wav)
                    if kind == "folder":
                        os.mkdir(wav)
                    else:
                        with open(wav, "wb") as fh:
                            fh.write(change)
                self.addCleanup(pf.unload, "testpack")
                try:
                    with self.assertRaises(pf.PackError) as cm:
                        pf.load_pack_file(path)
                    self.assertTrue(str(cm.exception).startswith(str(Path(path).resolve())), str(cm.exception))
                finally:
                    if kind in ("wav", "folder"):
                        os.rmdir(wav) if kind == "folder" else os.remove(wav)
                        with open(wav, "wb") as fh:
                            fh.write(flute)
        self.assertEqual(self.load(), "testpack")                                     # and the pack as it was still loads

    def test_checking_a_pack_changes_no_loudness(self):
        """parse checks a pack and registers nothing: a format 2 pack's check had put its samples' loudness into the table
        the writer reads (rhythm.SAMPLE_LOUDNESS), and the player checks a pack on its window's thread whenever a pack is
        changed, while a song may be being written on another. Whoever writes on the pack sets it (written.pack_sounds)."""
        from bitcomposer import written
        from bitcomposer.translate import rhythm
        self.addCleanup(rhythm.set_loudness, {})
        pack = json.loads(json.dumps(self.pack))
        pack["bitcomposer_pack"] = 2
        pack["tables"] = {"source": {"game": "Test", "songs": 1}, "tables": {}}
        path = self.save(pack)
        rhythm.set_loudness({"sother00001": 0.5}, {"sother00001": 0.4})
        pf.parse(pack, Path(self.dir.name), source="t")
        self.assertEqual(dict(rhythm.SAMPLE_LOUDNESS), {"sother00001": 0.5})
        name = pf.load_pack_file(path)
        self.addCleanup(pf.unload, name)
        self.assertEqual(dict(rhythm.SAMPLE_LOUDNESS), {"sother00001": 0.5})
        own = dict(rhythm.load_loudness(self.dir.name))
        self.assertEqual(sorted(own), ["flute", "thump"])
        written.pack_sounds(path)                                                     # writing on the pack sets its own, and nothing else
        self.assertEqual(dict(rhythm.SAMPLE_LOUDNESS), own)

    def test_the_second_format_carries_tables_and_still_composes(self):
        """A format 2 pack: the tables field beside the voices, checked for
        shape, kept on the table, and a written song still plays on the pack's sounds."""
        model = {"conditionings": ["part"], "votes_by": "shares", "discount": 0.75, "covers": 0, "vocabulary": ["4"],
                 "contexts": [{"context": [], "songs": 1, "units": 1, "votes": {"4": 1.0}},
                              {"context": ["form"], "songs": 1, "units": 1, "votes": {"4": 1.0}}]}
        pack = json.loads(json.dumps(self.pack))
        pack["bitcomposer_pack"] = 2
        pack["tables"] = {"source": {"game": "Test", "songs": 1},
                          "tables": {"lengths": {"what": "a part's length", "shape": ["part"], "mixture": False,
                                                 "units": 1, "songs": 1, "model": model}}}
        name = self.load(pack)
        self.assertEqual(PACKS[name]["tables"]["tables"]["lengths"]["model"]["vocabulary"], ["4"])
        from bitcomposer.translate import packtables
        self.assertEqual(packtables.read(PACKS[name]["tables"])["lengths"].p("4", ("form",)) > 0.5, True)
        from bitcomposer import written
        out = written.compose_written("default", None, 3, pack_file=self.save(pack))
        self.assertEqual(out["sounds"], name)
        broken = json.loads(json.dumps(pack))
        broken["tables"]["tables"]["lengths"].pop("model")
        with self.assertRaises(pf.PackError) as cm:
            pf.parse(broken, Path(self.dir.name), source="t")
        self.assertIn("tables.tables.lengths: missing model", str(cm.exception))
        plain = json.loads(json.dumps(self.pack))
        plain["tables"] = {}
        with self.assertRaises(pf.PackError) as cm:
            pf.parse(plain, Path(self.dir.name), source="t")
        self.assertIn("tables: not a pack field", str(cm.exception))

    def test_a_kit_voice_carries_its_tonal_reading(self):
        """Round 119: a kit voice's `tonal` field registers the same recording as a pitched voice beside it, tuned by the note it
        sounds at its own rate and looped; the kit voice keeps the kit's convention (as recorded at KIT_NOTE). Final Fantasy VI's
        rhythm guitar is a kit voice in its pack and the riff's line in Battle Theme: by the kit's convention it sounded a minor
        third under every note written for it."""
        pack = dict(self.pack, samples=dict(self.pack["samples"], thump={"file": "thump.wav", "tonal": {"hz": 60, "loop": [2000, 8000]}}))
        name = self.load(pack)
        kit, view = f"{name}_thump", f"{name}_thump_tonal"
        self.assertEqual(samples.tonal_view(kit), view)
        self.assertIsNone(samples.tonal_view(f"{name}_flute"))
        self.assertTrue(samples.is_percussion(kit)); self.assertFalse(samples.is_percussion(view))
        k, t = samples.generate_instrument(kit), samples.generate_instrument(view)
        self.assertEqual(k["rate"], 2 * 22050)                                                      # the kit: as recorded at KIT_NOTE (48), C-5 an octave up
        self.assertEqual(t["rate"], round(22050 * 2 ** ((60 - (69 + 12 * math.log2(60 / 440))) / 12)))   # the reading: 60 Hz at the file's rate
        self.assertFalse(k["loop"]); self.assertTrue(t["loop"])
        self.assertEqual((t["loop_start"], t["loop_end"]), (2000, 8000))
        self.assertEqual(t["source_rate"], 22050)
        pf.unload(name)
        self.assertIsNone(samples.tonal_view(kit))                                                   # gone with the pack
        for bad, word in (({"file": "flute.wav", "hz": 441, "tonal": {"hz": 441}}, "a kit voice's reading"),
                          ({"file": "thump.wav", "tonal": {}}, "note (MIDI) or hz, one of them"),
                          ({"file": "thump.wav", "tonal": {"hz": 60, "note": 35}}, "one of them"),
                          ({"file": "thump.wav", "tonal": {"hz": 60, "loop": [9000, 100]}}, "start first"),
                          ({"file": "thump.wav", "tonal": {"hz": 60, "release": "bass"}}, "give the reading a loop"),
                          ({"file": "thump.wav", "tonal": {"hz": 60, "speed": 2}}, "optionally loop and release")):
            key = "flute" if bad["file"] == "flute.wav" else "thump"
            with self.assertRaises(pf.PackError) as e:
                pf.parse(dict(self.pack, samples=dict(self.pack["samples"], **{key: bad})), Path(self.dir.name))
            self.assertIn(word, str(e.exception), bad)
        write_wav(os.path.join(self.dir.name, "other.wav"), [0.1] * 400)
        with self.assertRaises(pf.PackError) as e:                                                   # the reading's name is its own
            pf.parse(dict(self.pack, samples=dict(pack["samples"], thump_tonal={"file": "other.wav", "hz": 100})), Path(self.dir.name))
        self.assertIn("kept for the tonal reading", str(e.exception))

    def test_the_builder_writes_a_kit_voices_tonal_reading(self):
        """Round 119: the reading's note is the pitch at the rate the kit voice's file is written at; the loop only where the
        file holds the sample whole; an existing pack gains the field for the kit voices its game plays pitched."""
        from bitcomposer.translate import pack as tpack
        self.assertEqual(tpack.tonal_reading(95.0, 37133, (2720, 7104), 7104), {"note": 45.04, "loop": [2720, 7104]})   # FFVI's guitar: A2 as struck
        self.assertEqual(tpack.tonal_reading(95.0, tpack.RATE, None, 7104), {"note": 42.46})
        self.assertIsNone(tpack.tonal_reading(None, 32000, None, 100))
        data = {"samples": {"sgtr": {"file": "sgtr.wav", "percussion": True, "piece": "snare"}, "skick": {"file": "skick.wav", "percussion": True},
                            "slead": {"file": "slead.wav", "note": 64.0}}}
        changed = tpack.add_tonal_readings(data, {"sgtr": (37133, 7104), "skick": (32000, 2192)},
                                           {"sgtr": (95.0, (2720, 7104), 7104), "slead": (333.3, (1824, 1920), 1920)})
        self.assertEqual(changed, ["sgtr"])
        self.assertEqual(data["samples"]["sgtr"]["tonal"], {"note": 45.04, "loop": [2720, 7104]})
        self.assertNotIn("tonal", data["samples"]["skick"]); self.assertNotIn("tonal", data["samples"]["slead"])
        self.assertEqual(tpack.add_tonal_readings(data, {"sgtr": (37133, 7104)}, {"sgtr": (95.0, (2720, 7104), 7104)}), [])   # already there
        cut = {"samples": {"sgtr": {"file": "sgtr.wav", "percussion": True}}}
        tpack.add_tonal_readings(cut, {"sgtr": (37133, 4000)}, {"sgtr": (95.0, (2720, 7104), 7104)})
        self.assertEqual(cut["samples"]["sgtr"]["tonal"], {"note": 45.04})                           # a cut file: no loop

    def test_wav_sample_formats(self):
        """8, 16 and 24-bit, mono and stereo all come out as the same 16-bit voice."""
        values = [math.sin(i / 7) * 0.8 for i in range(200)]
        out = {}
        for width in (1, 2, 3):
            for channels in (1, 2):
                path = os.path.join(self.dir.name, f"w{width}{channels}.wav")
                write_wav(path, values, width=width, channels=channels)
                data, frames, rate = pf.read_wav(pf.Path(path))
                self.assertEqual((frames, rate), (200, 22050))
                out[(width, channels)] = struct.unpack("<200h", data)
        ref = out[(2, 1)]
        for k, v in out.items():
            tolerance = 512 if k[0] == 1 else 2           # 8-bit: steps of 256, written at 127/128 scale
            self.assertLessEqual(max(abs(a - b) for a, b in zip(v, ref)), tolerance, k)


if __name__ == "__main__":
    unittest.main()
