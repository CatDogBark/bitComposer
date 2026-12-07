"""The lead by salience (bitcomposer.translate.lead): the tune is the labelled melody where heard, else the most varied heard voice."""
import os
import sys
import tempfile
import time
import types
import unittest
import unittest.mock
from multiprocessing.pool import ThreadPool

try:
    from . import support  # noqa: F401  the repo on sys.path, and a cache folder of the tests' own
except ImportError:          # discover -s tests imports the modules top-level
    import support  # noqa: F401
from bitcomposer.translate import lead, store
from bitcomposer.translate import roles as R


class LeadTests(unittest.TestCase):
    def voices(self, mel_lufs, ctr_lufs, acc_lufs=-20.0):
        return {0: {"role": R.MELODY, "lufs": mel_lufs, "pc": 2.8, "presence": 0.6, "median": 70},
                1: {"role": R.COUNTER, "lufs": ctr_lufs, "pc": 2.6, "presence": 0.7, "median": 74},
                2: {"role": R.ACCOMP, "lufs": acc_lufs, "pc": 1.2, "presence": 0.9, "median": 62},
                3: {"role": R.BASS, "lufs": -3.0, "pc": 2.2, "presence": 0.9, "median": 40}}

    def test_a_heard_melody_keeps_the_lead(self):
        self.assertEqual(lead.lead_of(self.voices(-8.0, -2.0)), (0, "label kept"))          # 6 dB under the loudest: heard
        self.assertEqual(lead.relabel_plan(self.voices(-8.0, -2.0), 0), {})

    def test_a_buried_melody_gives_the_lead_to_the_most_varied_heard_voice(self):
        v = self.voices(-14.0, -2.0)
        self.assertEqual(lead.lead_of(v), (1, "relabel"))                                   # 11 dB under the bass (-3): the counter leads
        self.assertEqual(lead.relabel_plan(v, 1), {1: R.MELODY, 0: R.COUNTER})              # the old melody is the counter-line
        v2 = self.voices(-14.0, -2.0); v2[4] = {"role": R.COUNTER, "lufs": -12.0, "pc": 2.5, "presence": 0.5, "median": 66}
        self.assertEqual(lead.relabel_plan(v2, 1), {1: R.MELODY, 0: R.ACCOMP})             # a counter remains: the old melody accompanies

    def test_the_bass_never_leads_and_a_pad_is_passed_over(self):
        v = self.voices(-14.0, -14.0, acc_lufs=-1.0)                                        # only the pad (pc 1.2) and the bass are heard
        self.assertEqual(lead.lead_of(v), (2, "relabel"))                                   # the pad, over the bass: heard voices short of variety still beat nothing
        v = self.voices(-14.0, -14.0, acc_lufs=-14.0)
        self.assertEqual(lead.lead_of(v)[1], "nothing heard")                               # nothing but the bass within the window: the label stands
        self.assertEqual(lead.lead_of({3: v[3]}), (None, "no melody"))

    def test_the_features_the_rule_reads(self):
        f = lead.features_of([(0.0, 1.0, 60.0, "a"), (1.0, 1.0, 64.0, "a"), (2.0, 1.0, 67.0, "a"), (3.0, 1.0, 72.0, "a")], 8)
        self.assertAlmostEqual(f["pc"], 1.5, places=6); self.assertEqual(f["presence"], 0.5); self.assertEqual(f["median"], 65.5)


class LeadPassTests(unittest.TestCase):
    """The pass over a game (lead.run) with the rendering stood in for: four songs, the first one's render the slowest."""
    LUFS = {"a": {"whole": -10.0, 0: -8.0, 1: -12.0, 3: -3.0},      # the melody heard: the label kept
            "b": {"whole": -10.0, 0: -14.0, 1: -2.0, 3: -3.0}}      # the melody buried: the counter leads
    WAIT = {"a": 0.3, "b": 0.15, "d": 0.0}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.spc = os.path.join(self.tmp.name, "spc")
        os.makedirs(self.spc)
        for sid in "abd":                                            # song c has no SPC file
            open(os.path.join(self.spc, f"{sid}.spc"), "w").close()
        line = lambda *midis: [(float(i), 1.0, float(m), "k") for i, m in enumerate(midis)]
        self.songs = [types.SimpleNamespace(
            sid=sid, title=f"Song {sid.upper()}", bars=[(0.0, 4.0), (4.0, 8.0)], voice_of={},
            voices=[(0, R.MELODY, None, {}), (1, R.COUNTER, None, {}), (3, R.BASS, None, {})],
            voice_notes={0: (R.MELODY, line(60, 62, 64, 65, 67, 69, 71, 72)), 1: (R.COUNTER, line(72, 71, 69, 67, 65, 64, 62, 60)),
                         3: (R.BASS, line(36, 43, 36, 43, 36, 43, 36, 43)), 9: (R.DRUMS, line(36, 38))}) for sid in "abcd"]

    def render(self, job):
        spc_path, voices, out_dir, keep = job
        sid = voices.sid
        self.assertEqual(voices.voice_notes[9], (R.DRUMS, True))     # what is handed over: each voice's role, and whether it has notes
        self.assertFalse(keep)
        time.sleep(self.WAIT[sid])
        return ("ok", dict(self.LUFS[sid])) if sid in self.LUFS else ("error", "no driver known")

    def run_pass(self, workers, misses=None):
        db = store.connect(os.path.join(self.tmp.name, f"readings-{workers}.db"))
        self.addCleanup(db.close)
        for s in self.songs:
            db.execute("INSERT INTO songs (id, file, game) VALUES (?,?,?)", (s.sid, f"/elsewhere/{s.sid}.spc", "Test Quest"))
            for v, role, _, _ in s.voices:
                db.execute("INSERT INTO voices (song, voice, role) VALUES (?,?,?)", (s.sid, v, role))
        db.commit()
        said, counted, pools = [], [], []

        class Threads(ThreadPool):                                   # the pool's interface without its processes
            def __init__(self, count):
                pools.append(count)
                super().__init__(count)
        with unittest.mock.patch.object(lead.rhythm, "load", lambda db, game: (self.songs, {})), \
                unittest.mock.patch.object(lead, "_render", self.render), unittest.mock.patch.object(lead, "Pool", Threads):
            result = lead.run(db, "Test Quest", self.spc, say=said.append, progress=lambda done, total: counted.append((done, total)),
                              workers=workers, misses=misses)
        rows = [db.execute(f"SELECT * FROM {table} ORDER BY 1, 2, 3").fetchall() for table in ("features", "voices")]
        return result, said, counted, rows, pools

    def test_the_songs_are_settled_in_order_however_many_render_at_once(self):
        alone, together = self.run_pass(1), self.run_pass(3)
        self.assertEqual(alone[4], [])                               # one at a time: no pool
        self.assertEqual(together[4], [3])                           # three songs to render, three at once
        self.assertEqual(alone[:4], together[:4])                    # the same readings, words and counts either way
        result, said, counted, (features, voices), _ = together
        self.assertEqual(list(result), ["a", "b"])                   # heard, in the songs' order, though b's render came back first
        self.assertEqual([why for _, why, _ in result.values()], ["label kept", "relabel"])
        self.assertEqual(result["b"][2], {1: R.MELODY, 0: R.COUNTER})
        self.assertEqual([line.split(":")[0].strip() for line in said], ["Song A", "Song B", "Song C", "Song D"])
        self.assertIn("no SPC file", said[2]); self.assertIn("not rendered (no driver known)", said[3])
        self.assertEqual(counted, [(0, 4), (1, 4), (2, 4), (3, 4), (4, 4)])   # every song counted, heard or not
        self.assertIn(("b", 0, R.COUNTER, None, None, None), voices); self.assertIn(("b", 1, R.MELODY, None, None, None), voices)
        self.assertIn(("a", 0, R.MELODY, None, None, None), voices)
        self.assertIn(("b", "lead", "now_melody", 1.0), features); self.assertIn(("a", "render", "voice_lufs_3", -3.0), features)
        self.assertEqual(len(features), 3 + 3 + 2)                   # each heard voice's loudness, and b's two lead rows

    def test_the_songs_it_did_not_hear_are_handed_back(self):
        """A song with no SPC file and a song its render failed on are said on `say` alone, which an import's worker sends
        nowhere the window reads; `misses` hands them back, so the import can say that the pass heard only some."""
        misses = []
        result = self.run_pass(1, misses)[0]
        self.assertEqual(list(result), ["a", "b"])
        self.assertEqual(misses, [("Song C", "no SPC file"), ("Song D", "no driver known")])

    def reading_of(self, s, game="Test Quest", file=None, folder="spc"):
        """The song's reading as the translator keeps it (store.keep): its voices' notes, on the parts the reader gave them."""
        from bitcomposer.translate import events, reading
        sample = events.Sample((0x200, 0x200), "k", 440.0, 100, True)
        notes = sorted((events.Played(v, t, t + n, sample, m, 0.8, 0.5, None) for v, (_, ns) in s.voice_notes.items() for t, n, m, _ in ns),
                       key=lambda p: (p.start, p.voice))
        file = file or f"{s.sid}.spc"
        return reading.Reading(s.sid, file, folder, game, s.title, "", None, events.Song(file, 8.0, notes, {sample.addr: sample}), None,
                               [R.Role(v, role) for v, role, _, _ in s.voices])

    def test_a_game_read_again_has_not_been_through_the_pass(self):
        """What `passed` says, the readings kept as the translator keeps them (store.keep) and the pass run over them: a
        song read again loses the pass's marks with its relabel, its voices on the reader's parts again, so a game read
        again says the pass has not run on it, and the tables counted from it say so in their source (rounds 102 to 151
        were counted on the reader's label, the pass not run after the re-read). The song's rendered loudness (round 59)
        is the converted song's, not the reader's, and stays."""
        db = store.connect(os.path.join(self.tmp.name, "kept.db"))
        self.addCleanup(db.close)
        other = types.SimpleNamespace(**{**vars(self.songs[1]), "sid": "e", "title": "Song E"})   # another game's, read as b is
        open(os.path.join(self.spc, "e.spc"), "w").close()
        for s in self.songs:
            store.keep(db, self.reading_of(s))
        store.keep(db, self.reading_of(other, "Other Quest"))
        db.execute("INSERT INTO features VALUES ('b', 'render', 'loudness_dbfs', -25.0)")
        db.commit()
        self.assertEqual(lead.passed(db, "Test Quest"), {"heard": 0, "relabelled": 0})

        def heard(game, songs):
            with unittest.mock.patch.object(lead.rhythm, "load", lambda db, g: (songs, {})), \
                    unittest.mock.patch.object(lead, "_render", self.render), \
                    unittest.mock.patch.dict(self.LUFS, {"e": self.LUFS["b"]}), unittest.mock.patch.dict(self.WAIT, {"e": 0.0}):
                lead.run(db, game, self.spc, say=lambda line: None, workers=1)
        heard("Test Quest", self.songs)
        heard("Other Quest", [other])
        role = lambda sid, v: db.execute("SELECT role FROM voices WHERE song = ? AND voice = ?", (sid, v)).fetchone()[0]
        self.assertEqual(lead.passed(db, "Test Quest"), {"heard": 2, "relabelled": 1})       # a song counts once, whatever its voices
        self.assertEqual(lead.passed(db), {"heard": 3, "relabelled": 2})                     # every game's: the library's
        self.assertEqual((role("b", 0), role("b", 1)), (R.COUNTER, R.MELODY))
        store.keep(db, self.reading_of(self.songs[1]))                                       # b read again (by a newer translator)
        self.assertEqual((role("b", 0), role("b", 1)), (R.MELODY, R.COUNTER))                # the reader's label again,
        self.assertEqual(lead.passed(db, "Test Quest"), {"heard": 1, "relabelled": 0})       # and no mark of the pass says otherwise
        self.assertEqual(db.execute("SELECT source, name, value FROM features WHERE song = 'b' AND source IN ('render', 'lead')").fetchall(),
                         [("render", "loudness_dbfs", -25.0)])
        for s in self.songs:                                                                 # the whole game read again
            store.keep(db, self.reading_of(s))
        self.assertEqual(lead.passed(db, "Test Quest"), {"heard": 0, "relabelled": 0})
        self.assertEqual(lead.passed(db, "Other Quest"), {"heard": 1, "relabelled": 1})      # another game's marks stand

    def test_a_songs_file_is_found_by_its_own_name_in_its_own_folder(self):
        """The pass finds a song's SPC file by the name the readings keep, taken as it is (a glob of the bare name read
        "Battle [Boss].spc" as a pattern, found nothing and skipped the song) and, where a root of several games holds
        more than one of that name, the one in the song's own game folder."""
        root = os.path.join(self.tmp.name, "sets [all]")
        names = ["Battle [Boss].spc"] + (["Ending * 2.spc"] if os.name != "nt" else [])     # Windows allows no * in a name
        for game in ("Other Quest", "Test Quest", "Zeta Quest"):
            os.makedirs(os.path.join(root, game))
            for n in names:
                open(os.path.join(root, game, n), "w").close()
        db = store.connect(os.path.join(self.tmp.name, "found.db"))
        self.addCleanup(db.close)
        songs = [types.SimpleNamespace(**{**vars(self.songs[0]), "sid": f"s{i}", "title": n}) for i, n in enumerate(names)]
        for s, n in zip(songs, names):
            store.keep(db, self.reading_of(s, file=n, folder="Test Quest"))
        handed = []

        def render(job):
            handed.append(job[0])
            return "error", "not rendered here"
        with unittest.mock.patch.object(lead.rhythm, "load", lambda db, game: (songs, {})), unittest.mock.patch.object(lead, "_render", render):
            lead.run(db, "Test Quest", root, say=lambda line: None, workers=1)
        self.assertEqual(handed, [os.path.join(root, "Test Quest", n) for n in names])
        self.assertEqual(lead.find_spc(root, names[0], "Gone Quest"), os.path.join(root, "Other Quest", names[0]))   # no folder of its
        self.assertEqual(lead.find_spc(os.path.join(root, "Zeta Quest"), names[0], "Test Quest"),                   # own: the first of
                         os.path.join(root, "Zeta Quest", names[0]))                                                # its name
        self.assertIsNone(lead.find_spc(root, "Battle [Bos].spc", "Test Quest"))
        self.assertIsNone(lead.find_spc(root, None, "Test Quest"))

    @unittest.skipUnless(os.name == "posix", "the stand-in ffmpeg is a script")
    def test_ffmpegs_report_is_read_whatever_bytes_it_holds(self):
        """lead.lufs reads ffmpeg's report as UTF-8, a byte that is not replaced: read strictly in the locale's encoding,
        a byte that did not decode (the report prints the module's metadata too) raised, and the song went unheard."""
        bin_dir = os.path.join(self.tmp.name, "bin")
        os.makedirs(bin_dir)
        fake = os.path.join(bin_dir, "ffmpeg")
        with open(fake, "w", encoding="utf-8") as fh:
            fh.write(f"#!{sys.executable}\nimport sys\nsys.stderr.buffer.write(b'  title : Battle \\x81\\xfe\\n    I:         -23.4 LUFS\\n')\n")
        os.chmod(fake, 0o755)
        with unittest.mock.patch.dict(os.environ, {"PATH": bin_dir + os.pathsep + os.environ.get("PATH", "")}):
            self.assertEqual(lead.lufs("song.it"), -23.4)

    def test_a_dry_run_stores_nothing(self):
        db = store.connect(os.path.join(self.tmp.name, "dry.db"))
        self.addCleanup(db.close)
        db.execute("INSERT INTO songs (id, file, game) VALUES ('b', 'b.spc', 'Test Quest')")
        with unittest.mock.patch.object(lead.rhythm, "load", lambda db, game: (self.songs[1:2], {})), \
                unittest.mock.patch.object(lead, "_render", self.render):
            result = lead.run(db, "Test Quest", self.spc, dry_run=True, say=lambda line: None, workers=1)
        self.assertEqual(result["b"][1], "relabel")
        self.assertEqual(db.execute("SELECT count(*) FROM features").fetchone()[0], 0)


class LayerShareTests(unittest.TestCase):
    def test_every_share_has_a_class(self):
        from bitcomposer.translate import rhythm
        self.assertEqual([rhythm.layer_share_class(x) for x in (0.0, 0.39, 0.4, 0.79, 0.8, 9.0, 40.0)], ["sparse", "sparse", "half", "half", "full", "full", "full"])


if __name__ == "__main__":
    unittest.main()
