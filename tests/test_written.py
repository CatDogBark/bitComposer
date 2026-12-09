import hashlib
import random
import os
import struct
import tempfile
import unittest
from unittest import mock

try:
    from . import support  # noqa: F401  the repo on sys.path, and a cache folder of the tests' own
except ImportError:          # discover -s tests imports the modules top-level
    import support  # noqa: F401
from bitcomposer import vocabularies, written
from bitcomposer.cli import build_parser, compose_from_args
from bitcomposer.spc import convert
from bitcomposer.translate import whole


class ShippedVocabularyTests(unittest.TestCase):
    def test_the_player_ships_a_default_vocabulary(self):
        """The shipped vocabulary is a format 2 pack's tables, fitted on a game's readings (its source says which): statistics,
        no samples, and no game's name in front of the user."""
        self.assertIn("default", vocabularies.names())
        self.assertEqual(vocabularies.DEFAULT, "default")
        self.assertEqual(vocabularies.label("default"), "bitComposer")
        src = vocabularies.source("default")
        self.assertEqual((src["game"], src["songs"]), ("Final Fantasy VI", 68))   # 68 since round 77: Quiet Beach's pad read as a part, not a drum
        self.assertIn("Final Fantasy VI", src["fitted_on"])
        self.assertEqual(src["lead"], {"heard": 68, "relabelled": 9})   # counted on readings the lead pass has heard (round 152): nine tunes on the voice heard as the tune
        models = vocabularies.load("default")
        for name in ("rhythm", "balance", "habits", "moves", "voice_intervals", "tune_grain"):
            self.assertIn(name, models)
        self.assertGreaterEqual(len(models), 90)
        with self.assertRaises(KeyError):
            vocabularies.path("no-such-game")


class WrittenSongTests(unittest.TestCase):
    def test_every_built_in_voice_has_a_profile_and_the_pool_rule_fits_by_it(self):
        """Phase 6, 2.0rc2: a built-in voice carries its range, speed and floor (packs.profile), and on a built-in set
        the pool rule picks a voice whose range covers the part's register (it drew at random before: the vocabulary
        names samples by the game's ids, which a built-in voice never has). The default set is bitComposer's own."""
        from bitcomposer.packs import PACKS, profile
        for pack_name, pack in PACKS.items():
            if pack_name not in ("bit", "ffvi", "mana", "evermore", "megamanx"):   # a pack file another test loaded
                continue
            for pool, voices in pack["voices"].items():
                if pool == "drums":
                    continue
                for v in ([voices] if isinstance(voices, str) else voices):
                    if v in ("evm_wood_ping", "mmx_orch_hit"):        # percussion in a tonal pool: no range
                        continue
                    prof = profile(v)
                    self.assertIsNotNone(prof, f"{pack_name}: {v} has no profile")
                    self.assertLess(prof["range"][0], prof["range"][1], v)
                    self.assertIn(prof["speed"], (2.0, 3.0, 4.0, 6.0, 8.0, 12.0, 24.0), v)
        self.assertEqual(profile("ffvi_harp")["speed"], 24.0)             # struck: any speed
        self.assertEqual(profile("ffvi_strings")["speed"], 3.0)           # a 126 ms swell
        self.assertIsNone(profile("ffvi_hat"))
        self.assertEqual(written.sound_set(None, random.Random(1)), "bit")
        self.assertEqual(written.sound_set("random", random.Random(1)), "bit")
        for seed in (7, 8, 201):
            with mock.patch.object(written, "OWN_VOICES", False):   # the first set, whose voices the pool rule fits (bitComposer's own voices
                out = written.compose_written(seed=seed)            # answer by the game's sample ids and need no such rule: test_bit_voices.py)
            self.assertEqual(out["sounds"], "bit")
            plan = out["plan"]
            picks = [line for line in plan.log if "'s voice " in line and " by the pool rule for " in line]
            self.assertTrue(picks, seed)
            for line in picks:
                self.assertNotIn("nothing known of its range", line)
                import re
                m = re.search(r"voice (\S+) by the pool rule for (\d+)-(\d+) .*: it plays (\d+)-(\d+)", line)
                self.assertIsNotNone(m, line)
                lo, hi, plo, phi = (int(x) for x in m.groups()[1:])
                self.assertLessEqual(max(lo, plo), min(hi, phi), line)       # the voice's range overlaps the register (a one-note register, 32-32, included)
            self.assertIn("on its own sounds", out["score"].message[2])

    def test_a_seed_names_one_song_on_one_sound_set(self):
        """compose_written plays the sound set it is given, draws the title from the seed and writes the same bytes twice."""
        digests, titles = [], []
        for _ in range(2):
            out = written.compose_written("default", "mana", 7)
            with tempfile.TemporaryDirectory() as d:
                path = os.path.join(d, "s.it")
                convert.render(out["score"], path)
                digests.append(hashlib.md5(open(path, "rb").read()).hexdigest())
            titles.append(out["title"])
        self.assertEqual(digests[0], digests[1])
        self.assertEqual(titles[0], titles[1])
        self.assertLessEqual(len(titles[0]), 25)
        self.assertEqual(out["sounds"], "mana")
        self.assertEqual(out["info"]["vocabulary"], "bitComposer")
        self.assertIn("melody", out["info"]["band"])
        self.assertTrue(any(l.startswith("Written by bitComposer on the mana sounds") for l in out["score"].message))
        self.assertFalse(any("Fantasy" in l for l in out["score"].message))   # no game's name in front of the user
        self.assertTrue(any(l.startswith("layout: ") and "melody" in l for l in out["score"].message))

    def test_a_written_song_names_its_echo_and_master_channels(self):
        """The module's message says which channels are each sending voice's echo repeats and which is the master
        volume's (counted from 1), so a player can silence a voice with its echo and leave the master playing."""
        _, out = support.written_where(lambda o: any(n.echo for n in o["score"].notes), start=5)   # a song whose band sends to the echo
        with tempfile.TemporaryDirectory() as d:
            song = convert.render(out["score"], os.path.join(d, "s.it"))
        echoes, channels = song["info"]["echo_channels"], song["info"]["channels"]
        self.assertTrue(echoes)
        lines = song["message"].split("\r")
        said = ", ".join(f"{v + 1}={chs[0] + 1}-{chs[-1] + 1}" for v, chs in sorted(echoes.items()))
        self.assertEqual(lines[-2:], [f"echo channels: {said}", f"master channel: {channels}"])
        self.assertEqual(max(max(chs) for chs in echoes.values()), channels - 2)   # the repeats end where the master begins

    def test_a_set_not_named_is_bitcomposers_own_and_nothing_is_drawn(self):
        """A built-in set named is the one played; anything else ("random", "none", the chip palette, none at all) is
        bitComposer's own, and the seed's stream is left alone: the default is not drawn."""
        for pack in (None, "random", "none", "chip"):
            rng = random.Random(3)
            before = rng.getstate()
            self.assertEqual(written.sound_set(pack, rng), written.DEFAULT_SOUNDS, pack)
            self.assertEqual(rng.getstate(), before, pack)
        for pack in written.SOUND_SETS:
            self.assertEqual(written.sound_set(pack, random.Random(1)), pack)

    def test_the_command_line_writes_by_default_and_classic_on_its_flag(self):
        """Without a flag the writer composes: an .it named by the song's title, the info the writer's; --classic is the
        1.x generator."""
        with tempfile.TemporaryDirectory() as d:
            args = build_parser().parse_args(["--classic", "-s", "11", "-d", d])
            path, info = compose_from_args(args)
            self.assertTrue(os.path.exists(path))
            self.assertNotIn("vocabulary", info)                               # Classic's info
        with tempfile.TemporaryDirectory() as d:
            args = build_parser().parse_args(["--pack", "ffvi", "-s", "11", "-d", d, "--carry-theme", "--band-returns"])
            self.assertEqual(args.vocabulary, "default")
            path, info = compose_from_args(args)
            self.assertTrue(os.path.exists(path) and path.endswith(".it"))
            self.assertEqual(os.path.basename(path)[:-3], info["title"])
            self.assertEqual((info["sounds"], info["seed"], info["carry_theme"], info["band_returns"]), ("ffvi", 11, True, True))
            raw = open(path, "rb").read()
            self.assertEqual(raw[:4], b"IMPM")
            self.assertIn(info["title"].encode("latin-1"), raw[:30])

    def test_the_command_line_writes_where_its_output_cannot_print_the_path(self):
        """Output in a narrow code page (a file or a pipe on Windows) shows a ? for a character it cannot show: a song's
        path with a Greek or Japanese folder name raised UnicodeEncodeError after the song was written, and -n stopped
        at the first song. Every handler that can raise is replaced: the Windows build's redirected stdout is not
        "strict", and a guard for "strict" alone let it raise there. One that cannot raise, as stderr's, is kept."""
        import io
        import sys
        from bitcomposer import cli
        for handler in ("strict", "surrogateescape"):
            with self.subTest(handler=handler), tempfile.TemporaryDirectory() as d:
                folder = os.path.join(d, "Μουσική 音楽")
                out = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors=handler)
                err = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="backslashreplace")
                with mock.patch.object(sys, "argv", ["bitcomposer", "-s", "3", "-n", "2", "-d", folder]), \
                        mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
                    cli.main()                                             # returns: no exception, no exit code
                out.flush()
                printed = out.buffer.getvalue().decode("cp1252")
                self.assertEqual(len(os.listdir(folder)), 2)
                self.assertEqual(printed.count("Generated: "), 2, printed)
                self.assertIn(os.path.join(d, "??????? ??"), printed)          # the folder's name, each letter a ?
                self.assertEqual((out.errors, err.errors), ("replace", "backslashreplace"))

    def test_options_only_classic_reads_are_named_for_a_written_song(self):
        """A written song reads of Classic's options only --echo off; the others were dropped without a word. One line on
        stderr names those given, the same song is written with the same exit, and under --classic nothing is said."""
        import subprocess
        import sys
        from bitcomposer.cli import unread_note
        parser = build_parser()
        for argv in ([], ["-s", "3"], ["--echo", "off"], ["--pack", "ffvi", "-o", "x.it", "-n", "2", "-v", "--bare"],
                     ["--pack-file", "p.json", "--name", "timestamp", "--prefix", "a", "--suffix", "b", "-d", "d"]):
            self.assertIsNone(unread_note(parser, argv), argv)
        for argv, said in ((["--tempo", "fast", "--sound", "chip"], "--tempo, --sound; --classic reads them"),
                           (["--tempo", "random"], "--tempo; --classic reads it"),                 # given at its default: given
                           (["--echo", "on", "-s", "4", "--no-fills", "--score"], "--no-fills, --echo on, --score; --classic reads them"),
                           (["--lead-shift", "0", "--keys", "moving", "--echo-wet", "wet"], "--echo-wet, --lead-shift, --keys;")):
            self.assertIn(f"bitcomposer: a written song does not read {said}", unread_note(parser, argv) or "", argv)
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with tempfile.TemporaryDirectory() as d:
            def run(*argv):
                return subprocess.run([sys.executable, "-m", "bitcomposer", *argv], cwd=root, capture_output=True, text=True,
                                      timeout=600, env=dict(os.environ, PYTHONPATH=root))
            plain = run("-s", "3", "-o", os.path.join(d, "plain.it"))
            given = run("-s", "3", "--tempo", "fast", "--sound", "chip", "-o", os.path.join(d, "given.it"))
            classic = run("--classic", "--tempo", "fast", "-s", "3", "-o", os.path.join(d, "classic.it"))
            self.assertEqual((plain.returncode, given.returncode, classic.returncode), (0, 0, 0), given.stderr[-2000:])
            self.assertNotIn("does not read", plain.stderr + classic.stderr)
            self.assertEqual([line for line in given.stderr.splitlines() if "does not read" in line],
                             ["bitcomposer: a written song does not read --tempo, --sound; --classic reads them"])
            with open(os.path.join(d, "plain.it"), "rb") as a, open(os.path.join(d, "given.it"), "rb") as b:
                self.assertEqual(a.read(), b.read())
        help_text = parser.format_help()
        self.assertNotIn("the options above are its", help_text)
        self.assertNotIn("Overrides --style and --pack", help_text)


    def test_a_title_takes_its_keys_mood(self):
        """Round 185: a written song's title is drawn from the adjectives of its key's mood, a minor song's from the
        dark ones and a major song's from the bright. The key's name ("A minor") had been given where the scale's
        is looked up, so every title was drawn from the neutral adjectives alone."""
        from bitcomposer import names
        asked = []
        real = names.song_title
        with mock.patch.object(names, "song_title", lambda scale_name, **kwargs: asked.append(scale_name) or real(scale_name, **kwargs)):
            minor = written.compose_written(seed=1)
        self.assertTrue(minor["info"]["key"].endswith("minor"))
        self.assertEqual(asked, ["natural_minor"])
        self.assertIn(asked[0], names.MOOD)
        self.assertNotEqual(names._pool(asked[0], None), names.NEUTRAL)

    def test_the_tune_counts_its_repeated_notes_as_it_wrote_them(self):
        """Round 182: the tune's running counts hold the notes as written. A phrase's ending puts its last note on another
        pitch after the note was counted, and the counts kept the first pitch: a note a phrase, in the share of repeated
        notes the holds read (seeds 8 and 10 were each off). True of every seed: the count the tune's writer logs is the
        count over the notes it returns."""
        import importlib
        import re
        plan = importlib.import_module("bitcomposer.translate.whole.plan")
        real, tunes = plan.writer.melody, []

        def kept(*args, **kwargs):
            out = real(*args, **kwargs)
            tunes.append(out)
            return out
        for seed in (8, 10):
            tunes.clear()
            with mock.patch.object(plan.writer, "melody", kept):
                written.compose_written(seed=seed)
            notes, _, log = tunes[0]
            said = re.match(r"repeated notes: (\d+)/(\d+)", next(line for line in log if line.startswith("repeated notes:")))
            pitches = [int(round(n[2])) for n in sorted(notes)]
            self.assertEqual((int(said.group(1)), int(said.group(2))),
                             (sum(a == b for a, b in zip(pitches, pitches[1:])), len(pitches) - 1), seed)

    def test_a_written_plan_goes_into_json(self):
        """Plan.to_json, the plan's record tools/whole.py writes beside each song: the drums' pieces tuned to the key
        (kit_tuned, round 79) and the slots held as tonal (tonal_slots, round 77) are sets, and json.dump had raised on
        them and left the record cut short. A set goes in as a sorted list, the same whatever Python's hash seed, and the
        plan itself keeps its sets."""
        import json
        from bitcomposer.translate import roles as R
        carried = 0
        for seed in (3, 9, 11):                                         # 3 and 9 tune a kit piece; 9 and 11 hold a slot as tonal
            p = written.compose_written(seed=seed)["plan"]
            sets = {k: v for k, v in p.extras.get(R.DRUMS, {}).items() if isinstance(v, set)}
            carried += len(sets)
            d = json.loads(json.dumps(p.to_json()))
            self.assertEqual((d["seed"], d["form"], d["chords"]), (seed, p.letters, p.names))
            for k, v in sets.items():
                self.assertEqual(d["extras"][R.DRUMS][k], sorted(v), (seed, k))
                self.assertIsInstance(p.extras[R.DRUMS][k], set)
        self.assertGreaterEqual(carried, 4, "these seeds' plans no longer carry the sets this test is for: choose seeds whose do")


class LibraryVocabularyTests(unittest.TestCase):
    """The vocabularies fitted on this machine: the library's over everything imported, and an imported pack's own."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = os.environ.get("BITCOMPOSER_DATA_DIR")
        os.environ["BITCOMPOSER_DATA_DIR"] = self.tmp.name

    def tearDown(self):
        if self.old is None:
            os.environ.pop("BITCOMPOSER_DATA_DIR", None)
        else:
            os.environ["BITCOMPOSER_DATA_DIR"] = self.old
        self.tmp.cleanup()

    def test_the_library_and_a_tabled_pack_are_listed_and_ready_by_their_songs(self):
        import json
        import sys
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from test_library import make_pack
        from bitcomposer.packs import library, packfile
        self.assertEqual(vocabularies.names(), vocabularies.shipped())
        tables = dict(vocabularies.raw("default"))
        vocabularies.library_dir().mkdir(parents=True)
        from bitcomposer.translate import store
        thin = {"source": dict(tables["source"], game="library", label="My library", songs=10), "tables": tables["tables"]}
        vocabularies.library_path().write_text(json.dumps(thin), encoding="utf-8")
        self.assertNotIn("library", vocabularies.names())                    # counted by an older release (its source names no reader):
        with self.assertRaises(KeyError) as older:                           # over songs no longer counted, and not offered
            vocabularies.raw("library")
        self.assertIn("older version", str(older.exception))
        thin["source"]["reader"] = store.VERSION
        vocabularies.library_path().write_text(json.dumps(thin), encoding="utf-8")
        self.assertIn("library", vocabularies.names())
        self.assertEqual((vocabularies.label("library"), vocabularies.songs("library"), vocabularies.ready("library")), ("your library", 10, False))
        thin["source"]["songs"] = 67
        vocabularies.library_path().write_text(json.dumps(thin), encoding="utf-8")
        self.assertTrue(vocabularies.ready("library"))
        folder = library.packs_dir() / "test_quest"
        folder.mkdir(parents=True)
        data = make_pack(folder)
        self.assertNotIn("pack:test_quest", vocabularies.names())            # a format 1 pack has no vocabulary
        data[packfile.KEY] = packfile.TABLED
        data[packfile.TABLES] = tables
        (folder / "pack.json").write_text(json.dumps(data), encoding="utf-8")
        self.assertIn("pack:test_quest", vocabularies.names())
        self.assertEqual(vocabularies.pack_name("pack:test_quest"), "test_quest")
        self.assertTrue(vocabularies.ready("pack:test_quest"))
        kinds = {v["name"]: v["kind"] for v in vocabularies.listing()}
        self.assertEqual((kinds["default"], kinds["library"], kinds["pack:test_quest"]), ("shipped", "library", "pack"))
        self.assertIn("pack:test_quest", build_parser().parse_args(["--vocabulary", "pack:test_quest"]).vocabulary)
        # written from the pack's vocabulary: on its own samples, unless a built-in set is named
        out = written.compose_written("pack:test_quest", None, 3)
        self.assertEqual(out["sounds"], "test_quest")
        self.assertEqual(out["info"]["vocabulary"], data.get("label", "test_quest"))
        out = written.compose_written("pack:test_quest", "mana", 3)
        self.assertEqual(out["sounds"], "mana")
        out = written.compose_written("default", None, 3, pack_file=folder / "pack.json")
        self.assertEqual(out["sounds"], "test_quest")
        # written from the library's vocabulary: each song on the samples of the game its band is taken from. The plan
        # says which song its balance token is of, and the pack that stands for that song is the sound set
        from unittest import mock
        asked = []
        with mock.patch.object(library, "pack_of_song", lambda sid: (asked.append(sid), folder / "pack.json")[1]):
            out = written.compose_written("library", None, 3)
            self.assertEqual((out["sounds"], out["info"]["sounds"]), ("test_quest", "test_quest"))
            self.assertEqual(asked, [out["plan"].token_song])                  # asked once, of the plan's own song
            self.assertTrue(asked[0])
            self.assertIn("sounds: test_quest, the pack that stands for the balance's song: its game's own samples", out["plan"].log)
            self.assertIn("on the test_quest sounds", "\n".join(out["score"].message))
            self.assertEqual(written.compose_written("library", "bit", 3)["sounds"], "bit")    # a set named: bitComposer's own, and
            self.assertEqual(len(asked), 1)                                                     # no pack is looked for
            out = written.compose_written("library", None, 3, pack_file=folder / "pack.json")  # a pack named is that pack
            self.assertEqual((out["sounds"], len(asked)), ("test_quest", 1))
        with mock.patch.object(library, "pack_of_song", lambda sid: None):     # no pack here stands for the song (its game deleted,
            out = written.compose_written("library", None, 3)                  # its songs kept): bitComposer's voices
            self.assertEqual(out["sounds"], "bit")
            self.assertIn("sounds: no pack here stands for the balance's song; bitComposer's own voices", out["plan"].log)
        with mock.patch.object(library, "pack_of_song", lambda sid: folder / "gone.json"):   # a pack that cannot be loaded: said, and
            out = written.compose_written("library", None, 3)                  # bitComposer's voices
            self.assertEqual(out["sounds"], "bit")
            self.assertTrue(any(line.startswith("sounds: the pack of the balance's song's game could not be loaded") for line in out["plan"].log))
        self.assertEqual(written.compose_written("default", None, 3)["sounds"], "bit")       # the default vocabulary looks for none

    def test_each_pack_is_read_once_a_question(self):
        """The listing had read every library pack twice for the names and twice again for each fact of each name (its
        label, its songs, whether it is ready), and an imported game's pack file carries its tables, megabytes of them;
        the command line and the player read the names for every parser they build. Each pack file is read once a call
        now, and nothing is kept between calls, so a pack changed since is read as it is."""
        import json
        from pathlib import Path
        from bitcomposer.packs import library
        tables = {"source": {"game": "Test", "label": "Test Game", "songs": 50}, "tables": {"t": {}}}
        for name, extra in (("alpha", {"bitcomposer_pack": 2, "tables": tables}), ("beta", {"bitcomposer_pack": 2, "tables": tables}),
                            ("gamma", {"bitcomposer_pack": 1})):
            (library.packs_dir() / name).mkdir(parents=True)
            (library.packs_dir() / name / "pack.json").write_text(json.dumps({"name": name, "label": name.title(), "palette": "snes", **extra}))
        reads = []
        real = Path.read_text

        def counted(path, *args, **kwargs):
            if path.name == "pack.json":
                reads.append(path.parent.name)
            return real(path, *args, **kwargs)
        with mock.patch.object(Path, "read_text", counted):
            for ask in (vocabularies.listing, vocabularies.names, lambda: vocabularies.raw("pack:alpha"),
                        lambda: vocabularies.label("pack:beta"), lambda: vocabularies.ready("pack:alpha")):
                reads.clear()
                ask()
                self.assertEqual(sorted(reads), ["alpha", "beta", "gamma"], ask)
        listed = {v["name"]: v for v in vocabularies.listing()}
        self.assertEqual((listed["pack:alpha"]["label"], listed["pack:alpha"]["songs"], listed["pack:alpha"]["ready"]), ("Alpha", 50, True))
        changed = dict(tables, source=dict(tables["source"], songs=3))                 # a pack changed between calls is read as it is now
        (library.packs_dir() / "alpha" / "pack.json").write_text(json.dumps({"name": "alpha", "palette": "snes", "bitcomposer_pack": 2, "tables": changed}))
        self.assertEqual((vocabularies.songs("pack:alpha"), vocabularies.ready("pack:alpha")), (3, False))


class ImportCountsAVocabularyTests(unittest.TestCase):
    """What an import does after the pack is written (pack._make): the game's tables into the pack as format 2 and the
    library vocabulary over every song in the readings; here on a generated song's readings, without the emulator."""

    def test_the_tables_go_into_the_pack_and_the_library_is_counted(self):
        import json
        import sys
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from test_library import make_pack
        from bitcomposer.classic import compose_song
        from bitcomposer.packs import library, packfile
        from bitcomposer.translate import harness, packtables
        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("BITCOMPOSER_DATA_DIR"); os.environ["BITCOMPOSER_DATA_DIR"] = tmp
            try:
                ctx = harness.load_generated(compose_song(seed=5, pack="ffvi"), "seed 5", "test", seconds=40.0)
                folder = library.packs_dir() / "test_quest"; folder.mkdir(parents=True)
                make_pack(folder)
                data = packtables.into(ctx.db, "test", folder / "pack.json")
                self.assertIn("rhythm", data["tables"])
                back = json.loads((folder / "pack.json").read_text(encoding="utf-8"))
                self.assertEqual(back[packfile.KEY], packfile.TABLED)
                self.assertEqual(back[packfile.TABLES]["source"]["game"], "test")
                self.assertIn("pack:test_quest", vocabularies.names())
                self.assertEqual(vocabularies.songs("pack:test_quest"), 1)
                self.assertFalse(vocabularies.ready("pack:test_quest"))                # one song is far under MIN_SONGS
                path = vocabularies.refit_library(ctx.db)
                self.assertEqual(path, vocabularies.library_path())
                self.assertIn("library", vocabularies.names())
                self.assertEqual((vocabularies.label("library"), vocabularies.songs("library")), ("your library", 1))
                self.assertEqual(vocabularies.source("library")["games"], ["test"])
                self.assertNotIn("library", [v["name"] for v in vocabularies.listing() if v["ready"]])
            finally:
                if old is None:
                    os.environ.pop("BITCOMPOSER_DATA_DIR", None)
                else:
                    os.environ["BITCOMPOSER_DATA_DIR"] = old

    def _importer(self):
        """pack._make on generated songs, in a data folder of the test's own, with stand-ins for what needs the emulator:
        the reading (in this process, each file given the next of the readings handed in, a generated song's reading
        by default), the samples' decoding (a tone each) and the lead pass (it fails: the import's note; `lead_run`
        stands in for it otherwise). Returns (the generated song's reading, its snapshot's stand-in, the pack's stage
        folder, run(songs=None, lead_run=None) -> the notes)."""
        import math
        from array import array
        from pathlib import Path
        from types import SimpleNamespace
        from bitcomposer.classic import compose_song
        from bitcomposer.packs import library, packfile
        from bitcomposer.translate import harness, lead, pack, rhythm, store
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        old = os.environ.get("BITCOMPOSER_DATA_DIR")
        os.environ["BITCOMPOSER_DATA_DIR"] = os.path.join(tmp.name, "data")
        self.addCleanup(lambda: os.environ.__setitem__("BITCOMPOSER_DATA_DIR", old) if old is not None
                        else os.environ.pop("BITCOMPOSER_DATA_DIR", None))
        self.addCleanup(rhythm.set_loudness, dict(rhythm.SAMPLE_LOUDNESS), dict(rhythm.SAMPLE_STRIKE))
        self.addCleanup(packfile.unload, "test_game")
        kept, keep = [], store.keep
        with mock.patch.object(store, "keep", lambda db, r: (kept.append(r), keep(db, r))):
            harness.load_generated(compose_song(seed=5, pack="ffvi"), "seed 5", "test", seconds=40.0)   # the reading, as the harness makes it
        [reading] = kept
        snap = SimpleNamespace(source="seed 5.spc", main_volume=(127, 127),
                               echo=SimpleNamespace(voices=0, writes=False, delay_ms=0, volume=(0, 0), feedback=0))

        class Pool:
            def __init__(self, workers):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def imap(self, fn, items):
                return map(fn, items)

        def decode(key):                                        # each sample a tone of its own, looped
            pcm = array("h", (int(8000 * math.sin(2 * math.pi * (200 + 7 * len(key)) * i / pack.RATE)) for i in range(3200)))
            return pcm, (1600, 3200)
        build = pack.build

        def no_lead(*args, **kwargs):
            raise RuntimeError("no emulator here")
        stage = library.packs_dir() / (library.STAGE + "test_game")

        def run(songs=None, lead_run=None):
            songs = songs or [lambda: (reading, snap)]
            given, notes = iter(songs), []
            files = [Path(tmp.name) / "Test Game" / f"{i + 1:02d}.spc" for i in range(len(songs))]
            with mock.patch("multiprocessing.Pool", Pool), mock.patch.object(pack, "_read", lambda path: next(given)()), \
                    mock.patch.object(pack, "build", lambda g, _decode, name, label=None: build(g, decode, name, label)), \
                    mock.patch.object(lead, "run", lead_run or no_lead):
                pack._make(files, files, stage, "test_game", 1, lambda *a: None, None, note=notes.append)
            return notes
        return reading, snap, stage, run

    def test_a_game_s_first_import_counts_the_library_with_its_samples_loudness(self):
        """A game's first import into an empty data folder counts "your library" with the new pack's samples' loudness
        known to the count, and a second import counts the same library. The count ran while the pack was still in its
        stage folder (.import-<name>), which the list of packs skips: the songs were counted with no loudness at all,
        and on Final Fantasy VI the count met a NaN and stopped, said only on the worker's standard output. Here
        pack._make runs on a generated song's reading (_importer)."""
        import json
        from bitcomposer.packs import library
        from bitcomposer.translate import rhythm
        _, _, stage, first_import = self._importer()
        self.assertEqual(first_import(), ["the lead pass did not run: RuntimeError: no emulator here"])
        self.assertEqual(library.listing(), [])                 # the pack still in its stage folder
        self.assertTrue(vocabularies.library_path().is_file())
        self.assertEqual((vocabularies.songs("library"), vocabularies.source("library")["games"]), (1, ["test"]))
        samples = json.loads((stage / "pack.json").read_text(encoding="utf-8"))["samples"]
        self.assertGreater(len(samples), 5)
        self.assertEqual(set(rhythm.SAMPLE_LOUDNESS), set(samples))   # what the library's count knew
        counted = vocabularies.library_path().read_bytes()
        os.replace(stage, library.packs_dir() / "test_game")    # where the player's import puts it
        self.assertEqual(first_import(), ["the lead pass did not run: RuntimeError: no emulator here"])
        self.assertEqual(vocabularies.library_path().read_bytes(), counted)

        def deaf(db, game, folder, misses=None, **kwargs):      # a pass that ran and heard no song: its SPC files gone
            misses.append(("Seed 5", "no SPC file"))
            return {}
        self.assertEqual(first_import(lead_run=deaf), ["the lead pass heard 0 of 1 songs (Seed 5: no SPC file)"])
        from bitcomposer.translate import pack
        why = json.loads((stage / pack.WHY).read_text(encoding="utf-8"))
        self.assertEqual((why["lead_heard"], why["lead_moved"]), (0, 0))   # as the readings hold it (lead.passed)

    def test_an_import_holds_one_song_at_a_time(self):
        """An import counts each song as it is read and lets it go: no reading is held once the next is read. Every
        reading had been kept to the end, only to be counted one at a time (7.6 GB for Final Fantasy VI's 82 songs).
        The counts are those of gather over the whole set, and the game is the one most of the songs name."""
        import copy
        import gc
        import json
        from bitcomposer.translate import pack, reading as readings
        reading, snap, stage, run = self._importer()
        alive = []

        def held():                                             # the readings of this test's songs alive in the process
            gc.collect()
            return sum(1 for o in gc.get_objects() if isinstance(o, readings.Reading) and o.id.startswith(reading.id + "-"))

        def song(i, game):
            def read():
                alive.append(held())                            # before this song is read: the songs read before it
                r = copy.copy(reading)
                r.id, r.game = f"{reading.id}-{i}", game
                return r, snap
            return read
        games = ["Test Quest", "Another Quest", "Test Quest"]
        run([song(i, game) for i, game in enumerate(games)])
        self.assertEqual(alive, [0, 0, 0])                      # it had been [0, 1, 2]
        why = json.loads((stage / pack.WHY).read_text(encoding="utf-8"))
        self.assertEqual((why["songs"], why["game"]), (3, "Test Quest"))
        whole = pack.gather([copy.copy(reading) for _ in games], [snap] * 3)
        self.assertEqual(why["why"], pack.why(whole, json.loads((stage / "pack.json").read_text(encoding="utf-8"))))


class SustainedVoicesTests(unittest.TestCase):
    def test_the_bit_voices_carry_an_envelope_and_the_lead_pool_lists_each_voice_once(self):
        """Round 72: every pitched voice of bitComposer's own set is registered with an SNES ADSR (attack 15, decay 7 to
        level 7, sustain rate 0: FFVI's own shape, round 71), so a written note on it goes out shaped as a game's
        sample does, where before it went out flat and cut hard; the kit stays flat. The lead pool lists the square
        once (it had been listed twice: the set's own list, not a game's count)."""
        from bitcomposer import samples
        from bitcomposer.packs import bit
        for name in bit.RELEASE:
            self.assertEqual(samples.SAMPLE_ENVELOPES.get(name), {"adsr": [0xFF, 0xE0]}, name)
        for name in bit.PACK["voices"]["drums"].values():
            self.assertNotIn(name, samples.SAMPLE_ENVELOPES)
        self.assertEqual(bit.PACK["voices"]["lead"].count("bit_square"), 1)
        with mock.patch.object(written, "OWN_VOICES", False):   # the first set: the voices that took its place carry each game sample's own envelope
            _, out = support.written_where(lambda o: "drums" in whole.voice_map(o["plan"], o["written"]), start=68555, pack="bit")   # a band with a kit
        first = whole.voice_map(out["plan"], out["written"])
        drums = set(range(first["drums"], first["drums"] + out["plan"].voices.get("drums", 1)))
        self.assertTrue(any(n.voice in drums for n in out["score"].notes) and any(n.voice not in drums for n in out["score"].notes))   # both kinds are there to check
        for n in out["score"].notes:
            if n.voice in drums:
                self.assertEqual((n.adsr, n.gain), ((0, 0), 0x7F), "a drum stays flat")
            else:
                self.assertEqual((n.adsr, n.gain), ((0xFF, 0xE0), 0), "a pitched note carries the set's envelope")

    def test_a_written_song_s_sustaining_voices_loop_in_the_module(self):
        """The render carries each voice's loop into the module: a sustaining voice's sample loops (the preset's sustain
        loop, the SNES chip's one loop), a one-shot's does not, and the file on disk says the same. Every written render had
        gone out with no looped sample, the imports' too (2026-10-30)."""
        _, out = support.written_where(lambda o: "drums" in whole.voice_map(o["plan"], o["written"]), start=68555, pack="bit")   # a band with a kit
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "song.it")
            song = convert.render(out["score"], path)
            by_name = {smp.name: smp for smp in song["samples"]}
            loops = {}
            for addr, held in out["score"].pcm_of.items():
                smp = by_name[f"SNES sample at {addr[0]:04X}"]
                self.assertEqual(smp.loop, held.loops, smp.name)
                if held.loops:
                    self.assertEqual((smp.loop_start, smp.loop_end), (held.loop_start, held.loop_end), smp.name)
                loops[smp.name] = smp.loop
            self.assertIn(True, loops.values())      # the tune's voice, the accompaniment's
            self.assertIn(False, loops.values())     # the kit
            data = open(path, "rb").read()
            n_orders, n_ins, n_smp = struct.unpack_from("<HHH", data, 0x20)
            offsets = struct.unpack_from(f"<{n_smp}I", data, 0xC0 + n_orders + 4 * n_ins)
            flags = {data[o + 0x14:o + 0x2E].split(b"\0")[0].decode(): bool(data[o + 0x12] & 16) for o in offsets}
            self.assertEqual({k: v for k, v in flags.items() if k.startswith("SNES sample at")}, loops)   # the echo's copies aside (round 72: every song echoes)
