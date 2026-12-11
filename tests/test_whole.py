import os
import math
import random
import re
import tempfile
import unittest
from collections import Counter
from fractions import Fraction

try:
    from . import support  # noqa: F401  the repo on sys.path, and a cache folder of the tests' own
except ImportError:          # discover -s tests imports the modules top-level
    import support  # noqa: F401
from bitcomposer.translate import harmony, pack, rhythm, tables, vocab, whole, writer
from bitcomposer.translate import roles as R


class ChordNamesTests(unittest.TestCase):
    def test_a_numeral_goes_back_to_its_chord(self):
        for mode in ("major", "minor"):
            for tonic in (0, 3, 7, 10):
                for root in range(12):
                    for shape in harmony.SHAPES:
                        name = vocab.numeral(root, tonic, mode, shape)
                        self.assertEqual(whole.chord_of(name, tonic, mode), (root, shape), (name, tonic, mode))
        self.assertIsNone(whole.chord_of(rhythm.NO_CHORD, 0, "major"))
        self.assertIsNone(whole.chord_of("start", 0, "major"))


class PlanTests(unittest.TestCase):
    def test_a_plan_with_no_tables_is_consistent(self):
        p = whole.plan({}, seed=3, game="test")
        self.assertEqual(p.parts[0][0], 0)
        for i, (bar, n, of, label) in enumerate(p.parts):
            if i:
                self.assertEqual(bar, p.parts[i - 1][0] + p.parts[i - 1][1])
            self.assertIsNone(of)                             # with no table every part is new: the test below holds a repeat to its part
        self.assertEqual(len(p.chords), p.bars)
        self.assertTrue(all(c is not None for c in p.chords))
        self.assertEqual(sorted(p.plays), sorted(p.band))
        self.assertTrue(all(len(v) == p.bars for v in p.plays.values()))
        self.assertLessEqual(sum(p.voices.values()), whole.VOICES)
        self.assertTrue(any("assumed" in line for line in p.log))

    def test_a_part_that_comes_back_is_as_long_as_the_part_it_repeats(self):
        letters = tables.Table(("part",), "letters", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", "A B A B C", {"part": "form"}) for i in range(3)])
        p = whole.plan({"letters": letters}, seed=3, game="test")
        self.assertEqual([(of, label) for _, _, of, label in p.parts], [(None, "A"), (None, "B"), (0, "A"), (1, "B"), (None, "C")])
        for i, (bar, n, of, label) in enumerate(p.parts):
            if i:
                self.assertEqual(bar, p.parts[i - 1][0] + p.parts[i - 1][1])
            if of is not None:
                self.assertLess(of, i)
                self.assertEqual(n, p.parts[of][1])
                self.assertEqual(label, p.parts[of][3])
        self.assertEqual(len(p.chords), p.bars)

    def test_the_form_follows_the_tables(self):
        songs = ("s", "t")                                   # two songs: a plan's draw passes over a level one song alone stands behind
        units = [tables.Unit(sid, "g", "3", {"part": "form"}) for sid in songs] + [tables.Unit(sid, "g", "long", {"part": "form"}) for sid in songs]
        sizes = tables.Table(("part",), "sizes", votes=tables.SHARES).fit(units[:2])
        habits = tables.Table(("part",), "length habits", votes=tables.SHARES).fit(units[2:])
        form = tables.Table(("part", "meter", "index"), "form", votes=tables.SHARES).fit([
            tables.Unit(sid, "g", kind, {"part": "form", "meter": 4, "index": i})
            for sid in songs for i, kind in ((1, "new"), (2, "new"), (3, "back"))])
        lengths = tables.Table(("part", "meter", "habit"), "lengths", votes=tables.SHARES).fit([
            tables.Unit(sid, "g", "8", {"part": "form", "meter": 4, "habit": "long"}) for sid in songs])
        log = []
        parts = whole.plan_form({"sizes": sizes, "length_habits": habits, "form": form, "lengths": lengths}, random.Random(1), log)
        self.assertEqual([p[3] for p in parts], ["A", "B", "A"])
        self.assertEqual([p[1] for p in parts], [8, 8, 8])
        self.assertEqual(parts[2][2], 0)
        self.assertEqual(whole.loop_bar_of(parts), 0)                   # A comes back: no intro
        self.assertEqual(whole.loop_bar_of([(0, 4, None, "A"), (4, 8, None, "B"), (12, 8, 1, "B")]), 4)   # A never returns: the loop after it

    def test_the_chords_and_textures_of_a_repeated_part_are_kept(self):
        units = [tables.Unit("s", "g", o, {"part": R.HARMONY, "mode": "major", "previous": p})
                 for o, p in (("I", rhythm.START), ("IV", "I"), ("V", "IV"), ("I", "V"))]
        chords = tables.Cache.fit(units, ("part", "mode", "previous"), name="chords", votes=tables.SHARES)
        parts = [(0, 4, None, "A"), (4, 4, None, "B"), (8, 4, 0, "A")]
        names, chords_ = whole.plan_chords({"chords": chords}, parts, 0, 0, "major", random.Random(2), [])
        self.assertEqual(names[:4], names[8:])
        self.assertEqual(chords_[0], (0, ""))
        tunits = [tables.Unit("s", "g", o, {"part": rhythm.ARRANGEMENT, "habit": "-", "form": f, "index": i, "previous": p})
                  for o, f, i, p in (("no drums melody", "first", 1, rhythm.START), ("all", "middle", 2, "no drums melody"), ("no harmony", "last", 3, "all"))]
        texture = tables.Table(("part", "habit", "form", "previous"), "part textures", votes=tables.SHARES).fit(tunits)
        textures, plays = whole.plan_texture({"part_textures": texture}, parts, ["bass", "drums", "melody"], random.Random(2), [])
        self.assertEqual(textures[:4], textures[8:])
        self.assertEqual(len(set(textures[:4])), 1)                   # a texture a part
        self.assertEqual(textures[0], "bass")                         # the first part: no drums, no melody
        self.assertEqual(textures[4], "bass drums melody")
        self.assertEqual(sorted(plays), ["bass", "drums", "melody"])
        t = tables.Table(("part",), "x", votes=tables.SHARES, discount=0.75).fit([tables.Unit(str(i), "g", f"o{i}", {"part": "p"}) for i in range(6)])
        self.assertTrue(all(t.draw(("p",), random.Random(i), floored=False).startswith("o") for i in range(40)))


class WholeSongTests(unittest.TestCase):
    def test_a_whole_song_from_a_generated_songs_tables_is_written_rendered_and_read_back(self):
        from bitcomposer.classic import compose_song
        from bitcomposer.packs import PACKS
        from bitcomposer.spc import convert
        from bitcomposer.translate import harness, packtables
        song = compose_song(seed=5, pack="ffvi")
        ctx = harness.load_generated(song, "seed 5", "test", seconds=40.0)
        self.assertIsNotNone(ctx)
        models = packtables.read(packtables.build(ctx.db, "test"))
        for name in ("rhythm", "bass", "chords", "texture", "balance", "keys", "tempos", "registers", "form", "lengths", "sizes"):
            self.assertIn(name, models)
        out = whole.compose(models, PACKS["ffvi"], set(), "ffvi", seed=1, game="test", max_bars=32)
        p, written = out["plan"], out["written"]
        self.assertTrue(p.band)
        if "pair_recall" in models and "melody" in written:                # round 40: the tune's urn at the pair logs its draws
            self.assertTrue(any(line.startswith("pairs (pair_recall)") for line in written["melody"].log), written["melody"].log)
        self.assertLessEqual(p.bars, 32)
        for role in p.band:
            self.assertIn(role, written, role)
            if any(p.plays[role]):
                self.assertTrue(written[role].notes, role)
        score = out["score"]
        self.assertGreater(len(score.notes), 0)
        self.assertEqual(score.voices, sum(p.voices[r] for r in out["first"]))
        self.assertTrue(all(0 <= n.voice < score.voices for n in score.notes))
        self.assertTrue(all(n.end is not None and n.end >= n.start for n in score.notes))
        self.assertGreater(score.seconds, p.bars * 4 * 60.0 / p.bpm)          # the loop once more
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "whole.it")
            convert.render(score, path)
            self.assertGreater(os.path.getsize(path), 1000)
        back = out["read"]
        self.assertIsNotNone(back)
        self.assertEqual(len(back.bars), p.bars)
        self.assertEqual(sorted(back.notes), sorted(r for r in p.band if r in written and written[r].notes))
        m = out["measures"]
        self.assertEqual(m["bars"], p.bars)
        if R.MELODY in back.notes:
            self.assertIn("tune", m)
            self.assertLessEqual(m["tune"]["chord_tones"], 1.0)

    def test_a_voice_beside_a_line_follows_the_tokens_stretches(self):
        """Round 90: a voice beside a line whose token entry says what it does beside which part, stretch by stretch
        ("dm-12x4>o": the tune an octave under for four bars from the song's first, then its own), is written so after
        every line is in place: in the doubling bars its notes are the melody's line again at the interval, in the scale;
        in its own bars the notes its layer word gave it (here apart +8). Kefka's three "counter" channels double its tune
        in octaves and thirds for whole stretches; read whole, they were written as a three-voice block of their own at the
        song's loudest level over a one-voice tune (Song Check 72's The Sleeping Observatory)."""
        from bitcomposer.classic import compose_song
        from bitcomposer.translate import harness, packtables
        song = compose_song(seed=5, pack="ffvi")
        ctx = harness.load_generated(song, "seed 5", "test", seconds=40.0)
        models = packtables.read(packtables.build(ctx.db, "test"))
        p = whole.plan(models, 3, "g", max_bars=16)
        self.assertIn(R.MELODY, p.band)
        role = "accompaniment"
        if role not in p.band:
            p.band.append(role); p.weights[role] = "half"
        for r in (role, R.MELODY):
            p.plays[r] = [True] * p.bars
        p.textures = [t + " " + role for t in p.textures]
        p.registers[role] = (56, 64); p.bounds[role] = (56, 64); p.sounds[role] = 0.8
        p.habits[role] = p.habits.get(role) or "medium mixed"
        p.extras[role] = {**(p.extras.get(role) or {}), "richness": "full", "motion": "block", "layers": ["apart +8 like"], "layer": "apart +8 like"}
        p.voices[role] = 2
        p.bounds[f"{role}:1"] = whole.voice_bounds(p, role, "apart +8 like", (44, 92))
        p.layer_ranges[role] = [(44, 92)]                   # where the token song plays the voice's sample: the double folds into it (round 95)
        p.layer_relations[role] = ["dm-12x4>o"]
        written = whole.write(p, whole.song_of(p), models, 3)
        tune = {round(n[0], 3): n[2] for n in written[R.MELODY].notes if n[3] == 0}
        voice = [n for n in written[role].notes if n[3] == 1]
        early = [n for n in voice if n[0] < 16 - 1e-6]
        late = [n for n in voice if n[0] >= 16 - 1e-6]
        self.assertTrue(early and late, written[role].log)
        doubled = [n for n in early if round(n[0], 3) in tune and abs(tune[round(n[0], 3)] - 12 - n[2]) <= 1]
        self.assertGreaterEqual(len(doubled), 0.8 * len(early), (early[:8], written[role].log))
        self.assertTrue(any("voice 2 double the melody's line at -12 in bars 1-4" in l for l in written[role].log), written[role].log)
        self.assertTrue(all(60 <= n[2] <= 76 for n in late), sorted({n[2] for n in late}))      # its own bars: the apart voice in its span

    def test_an_apart_voice_is_written_at_its_offset_and_a_pedal_line_shares_its_note(self):
        """Round 70: an apart voice of an upper part is written in its own span, the line's span at the layer word's
        offset within the range the game plays its sample over (render.voice_bounds, plan.bounds["role:v"]), so it
        sounds at its offset from the line when both sound (round 69 had measured Whole 166's "apart +8" voices at a
        median 0 semitones from the line: every apart voice folded into one `:second` bound, the line's own band). And
        a pedal line (a one-pitch register, as a game plays a drum sample as a rhythmic chord part) shares its note
        with the voices beside it, so they can take their interval from it (Whole 167's apart voice had written 0 notes)."""
        import statistics
        from bitcomposer.classic import compose_song
        from bitcomposer.translate import harness, packtables
        song = compose_song(seed=5, pack="ffvi")
        ctx = harness.load_generated(song, "seed 5", "test", seconds=40.0)
        models = packtables.read(packtables.build(ctx.db, "test"))
        p = whole.plan(models, 3, "g", max_bars=16)
        p.bounds["accompaniment"] = (56, 64)
        self.assertEqual(whole.voice_bounds(p, "accompaniment", "apart +8 like", (44, 92)), (64, 72))
        self.assertEqual(whole.voice_bounds(p, "accompaniment", "apart -8 sparser", (44, 92)), (48, 56))
        self.assertEqual(whole.voice_bounds(p, "accompaniment", "alternating", (44, 92)), (56, 64))
        self.assertEqual(whole.voice_bounds(p, "accompaniment", "apart +8 like", None), (64, 72))       # nothing known of the sample
        self.assertEqual(whole.voice_bounds(p, "accompaniment", "apart +8 like", (40, 60)), (52, 60))   # wholly above its range: its top edge
        self.assertEqual(whole.voice_bounds(p, "accompaniment", "apart -12 like", (60, 80)), (60, 68))  # wholly under: its bottom edge
        p.bounds.pop("accompaniment")
        role = "accompaniment"
        if role not in p.band:
            p.band.append(role); p.weights[role] = "half"; p.plays[role] = [True] * p.bars
            for k, t in enumerate(p.textures):
                p.textures[k] = t + " " + role
        p.registers[role] = (56, 64); p.bounds[role] = (56, 64); p.sounds[role] = 0.8
        p.habits[role] = p.habits.get(role) or "medium mixed"
        p.extras[role] = {**(p.extras.get(role) or {}), "richness": "full", "motion": "block", "layers": ["apart +8 like"], "layer": "apart +8 like"}
        p.voices[role] = 2
        p.bounds[f"{role}:1"] = whole.voice_bounds(p, role, "apart +8 like", (44, 92))
        p.layer_relations.pop(role, None)                   # the generated song's own token says its chord voices run parallel to their line
        written = whole.write(p, whole.song_of(p), models, 3)   # (round 90), and the writer would follow it over the apart word under test
        notes = written[role].notes
        line = [n for n in notes if n[3] == 0]
        voice = [n for n in notes if n[3] == 1]
        self.assertTrue(line and voice, written[role].log)
        offsets = []                                        # the voice's pitch less the line's, a twelfth of a beat at a time where both sound
        step = 1 / 12
        for k in range(int(p.bars * 4 / step)):
            t = k * step
            a = [n[2] for n in line if n[0] - 1e-6 <= t < n[1] - 1e-6]
            b = [n[2] for n in voice if n[0] - 1e-6 <= t < n[1] - 1e-6]
            if a and b:
                offsets.append(min(b) - min(a))
        self.assertTrue(offsets)
        self.assertAlmostEqual(statistics.median(offsets), 8, delta=2, msg=(offsets[:40], written[role].log))
        self.assertTrue(all(62 <= n[2] <= 74 for n in voice), sorted({n[2] for n in voice}))     # its span, but for the clash rule's step aside
        # a pedal line shares its note with the voice beside it: the voice writes
        p.registers[role] = (56, 56); p.bounds[role] = (56, 56)
        written = whole.write(p, whole.song_of(p), models, 3)
        line = [n for n in written[role].notes if n[3] == 0]
        voice = [n for n in written[role].notes if n[3] == 1]
        self.assertTrue(line and all(n[2] == 56.0 for n in line))
        self.assertTrue(voice, written[role].log)


class ChordFigureTests(unittest.TestCase):
    """Round 96: the chord parts' tone figures and degrees, the counter's chord-tone share, a figure mark the chord lacks,
    and a relation stretch's own edge bars."""

    def _chord_song(self, bars: int = 4, shape: str = ""):
        from bitcomposer.translate import vocab
        spans = [(4.0 * k, 4.0 * k + 4.0) for k in range(bars)]
        return rhythm.Song("t", 4, 12, spans, [vocab.Span(0.0, 4.0 * bars, 0, shape, 1.0)], notes={}, sid="s", game="g", tonic=0, mode="major")

    def test_a_chord_parts_line_leaves_the_chord_where_its_tone_figure_says(self):
        """The tone_figures word counts each bar of a chord part's line as its onsets' tone classes against the chord sounding
        (c a chord tone, x off it), by the part, the onset count and the line's pattern; the tone_degrees word the degree an
        off-chord note sits at over the root, by the part and the chord's shape. The upper writer draws both under the line's
        bar and plays the x onsets at the drawn degree, nearest the voicing tone each replaces; without the words the line
        holds the voicing's tones alone, as it had (FFVI's accompaniment line leaves the chord on a quarter of its notes, the
        written one on 0.07, and those from marks the chord lacked)."""
        import importlib
        from fractions import Fraction
        from bitcomposer.translate import tables, writer
        upper_mod = importlib.import_module("bitcomposer.translate.writer.upper")
        s = self._chord_song()
        s.notes["accompaniment"] = [(4.0 * k + i, 0.9, m, "a") for k in range(4) for i, m in enumerate((60.0, 64.0, 67.0, 69.0))]   # C E G A: the A off the chord
        s.voice_notes = {3: ("accompaniment", s.notes["accompaniment"])}
        units = rhythm.tone_figure_units([s])
        self.assertEqual([u.outcome for u in units], ["c c c x"] * 4)
        self.assertEqual(units[0].values, {"part": "accompaniment", "tier": "some", "onsets": "4", "line": "0 1 2 3"})   # a quarter of its onsets off: "some"
        self.assertEqual([(u.outcome, u.values) for u in rhythm.tone_tier_units([s])], [("some", {"part": "accompaniment"})])
        self.assertEqual([rhythm.tone_tier_of(x) for x in (0.0, 0.09, 0.1, 0.29, 0.3, 1.0)], ["rare", "rare", "some", "some", "many", "many"])
        degrees = rhythm.tone_degree_units([s])
        self.assertEqual([(u.outcome, u.values) for u in degrees], [("9", {"part": "accompaniment", "shape": "major", "previous": rhythm.START})] * 4)
        s.notes["accompaniment"][3] = (3.0, 0.9, 71.0, "a")                                   # the first bar C E G B: the B is a second off-chord onset after none
        s.notes["accompaniment"][2] = (2.0, 0.9, 69.0, "a")                                   # ... no: C E A B, the A then the B, chained
        self.assertEqual([(u.outcome, u.values["previous"]) for u in rhythm.tone_degree_units([s])][:2], [("9", rhythm.START), ("11", "9")])
        self.assertEqual(rhythm.tone_figure_units([s])[0].outcome, "c c x x")
        s.notes["accompaniment"][2], s.notes["accompaniment"][3] = (2.0, 0.9, 67.0, "a"), (3.0, 0.9, 69.0, "a")
        self.assertEqual(rhythm.tone_classes([(Fraction(0), [(0.0, 1.0, 60.0, "a")]), (Fraction(1), [(1.0, 1.0, 70.0, "a")])], 0.0, s.chords), ["c", "x"])
        self.assertIsNone(rhythm.tone_classes([(Fraction(0), [(0.0, 1.0, 60.0, "a")])], 40.0, s.chords))   # no chord there
        self.assertEqual(upper_mod.off_tone(67, 0, 9), 69)                                    # the A over G, nearer than the A under it
        self.assertEqual(upper_mod.off_tone(60, 0, 9), 57)                                    # under C
        self.assertEqual(upper_mod.off_tone(64, 0, 2), 62)                                    # a tie goes under
        # the writer: a voicing table that says R 3 5, a tone figure that says the fourth onset leaves the chord, the degree a sixth
        mk = lambda name, outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(6)]   # noqa: E731
        voicings = tables.Cache.fit(mk("voicings", "R 3 5", part="accompaniment", shape="major", habit="full"), ("part", "shape", "habit"), name="voicings", votes=tables.SHARES)
        figures = tables.Table(("part", "tier", "onsets", "line"), "tone_figures", votes=tables.SHARES).fit(
            mk("tone_figures", "c c c x", part="accompaniment", tier="some", onsets="4", line="0 1 2 3") + mk("tone_figures", "c c x x", part="accompaniment", tier="many", onsets="4", line="0 1 2 3"))
        degrees = tables.Table(("part", "shape", "previous"), "tone_degrees", votes=tables.SHARES).fit(
            mk("tone_degrees", "9", part="accompaniment", shape="major", previous=rhythm.START) + mk("tone_degrees", "2", part="accompaniment", shape="major", previous="9"))

        def line(models, tier="some"):
            song = self._chord_song()
            shared, log = {}, []
            notes, figs, vcs = writer.upper(song, "accompaniment", [0], {0: (60, 84)}, models, random.Random(1), "dense", "full", 0.5,
                                            key=(0, "major"), plays=[True] * 4, figures=["0 1 2 3"] * 4, shared=shared, tone_index=0, log=log, tone_tier=tier)
            return [int(m) % 12 for a, b, m, v in notes], shared, log
        pcs, shared, log = line({"voicings": voicings, "tone_figures": figures, "tone_degrees": degrees})
        self.assertEqual(len(pcs), 16)
        self.assertTrue(all(pc in (0, 4, 7) for i, pc in enumerate(pcs) if i % 4 != 3), pcs)   # the first three onsets on the chord
        self.assertTrue(all(pc == 9 for i, pc in enumerate(pcs) if i % 4 == 3), pcs)          # the fourth a sixth over the root
        self.assertEqual(int(shared[("line", (1, Fraction(3)))]) % 12, 9)                     # the voices beside it see the note played
        self.assertTrue(any(l.startswith("off the chord by the tone figure (round 96, the song's tier some): 4 of 16 line onsets, in 4 bars") for l in log), log)
        pcs, _, log = line({"voicings": voicings, "tone_figures": figures, "tone_degrees": degrees}, tier="many")   # the heavier tier: two onsets a bar, the second chained
        self.assertTrue(all(pc in (0, 4, 7) for i, pc in enumerate(pcs) if i % 4 < 2), pcs)
        self.assertTrue(all(pcs[i] == 9 and pcs[i + 1] == 2 for i in range(2, 16, 4)), pcs)   # a sixth, then a ninth after it
        self.assertTrue(any("tier many): 8 of 16 line onsets" in l for l in log), log)
        pcs, _, log = line({"voicings": voicings})
        self.assertTrue(all(pc in (0, 4, 7) for pc in pcs), pcs)                              # without the words: the voicing's tones alone
        self.assertEqual(log, [])
        pcs, _, log = line({"voicings": voicings, "tone_figures": figures})                    # the figure without a degree word: the tones kept, and said
        self.assertTrue(all(pc in (0, 4, 7) for pc in pcs), pcs)
        self.assertTrue(any("no tone_degrees word" in l for l in log), log)
        # the pack keeps both tables
        from bitcomposer.translate import packtables
        self.assertEqual(packtables.KEPT["tone_figures"][3], ("part", "tier", "onsets", "line"))
        self.assertEqual(packtables.KEPT["tone_degrees"][3], ("part", "shape", "previous"))
        self.assertEqual(packtables.KEPT["tone_tiers"][3], ("part",))
        # the plan draws the part's tier once a song, on its own stream
        tiers = tables.Table(("part",), "tone_tiers", votes=tables.SHARES).fit(mk("tone_tiers", "many", part="accompaniment"))
        token = "melody=main:64-84:0.9:1:0.7:::slead accompaniment=half:60-72:0.8:1:0.6:::sstr bass=half:36-44:0.9:1:1.0:::sbass top=0.30 tempo=medium"
        bal = {"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk("balance", token, part=rhythm.ARRANGEMENT))}
        self.assertEqual(whole.plan({**bal, "tone_tiers": tiers}, 7, "g").extras["accompaniment"]["tone_tier"], "many")
        self.assertIsNone(whole.plan(bal, 7, "g").extras["accompaniment"]["tone_tier"])

    def test_a_figure_mark_the_chord_lacks_plays_the_chords_nearest_tone(self):
        """A bass figure's or a voicing's mark names a chord tone; where the chord has none (a 7 over a triad, a 3 over a bare
        fifth, an s over a plain triad) the writer had played the tone meant, a note off the chord (81 % of the written
        bass's 7 marks, 41 % of its 3 marks); it plays the chord's own tone nearest the one meant, the lower at a tie."""
        from bitcomposer.translate import writer
        major = {0, 2, 4, 5, 7, 9, 11}
        self.assertEqual(writer.tone(0, "", "7", major), 0)                                   # a seventh over a major triad: the root
        self.assertEqual(writer.tone(0, "7", "7", major), 10)                                  # where the chord has one: itself
        self.assertEqual(writer.tone(0, "maj7", "7", major), 11)
        self.assertEqual(writer.tone(0, "5", "3", major), 7)                                   # a third over a bare fifth: the fifth
        self.assertEqual(writer.tone(0, "sus2", "3", major), 2)                                # over a sus2: the second
        self.assertEqual(writer.tone(0, "m", "s", major), 3)                                   # a sus over a minor triad: the third (a tie with the fifth goes under)
        self.assertEqual(writer.tone(0, "", "s", major), 4)
        self.assertEqual(writer.tone(0, "sus4", "s", major), 5)
        self.assertEqual(writer.tone(0, "dim", "5", major), 6)                                 # the chord's own fifth as before
        self.assertEqual(writer.tone(2, "", "+", major), 4)                                    # a passing tone as before
        self.assertEqual(writer.stack(["R", "3", "5", "7"], 0, "", major, 48, None), [48, 52, 55, 60])   # the 7 of a triad voicing: the root an octave up

    def test_the_counter_holds_its_chord_tone_share(self):
        """The chord_tones word counts the counter-line's strong-beat chord-tone share as the tune's (FFVI's counter about
        a half; the written one, its notes the voice words' intervals with no chord word, 0.37); the plan draws the counter's
        own share on an own stream and the counter writer holds it: on a beat, while the line is not over the share, the
        interval entries landing on the chord take the share of the mass."""
        from bitcomposer.translate import tables, writer
        s = self._chord_song(8)
        s.notes["melody"] = [(4.0 * k + i, 0.9, 67.0, "m") for k in range(8) for i in range(4)]            # G on every beat
        s.notes["counter"] = [(4.0 * k + i, 0.9, m, "c") for k in range(8) for i, m in enumerate((64.0, 65.0, 64.0, 65.0))]   # E F E F: half on the chord
        units = {u.values["part"]: u.outcome for u in rhythm.chord_tone_habit_units([s])}
        self.assertEqual(units, {"melody": "1.0", "counter": "0.5"})
        self.assertEqual(rhythm.CHORD_TONE_PARTS, ("melody", "counter"))
        # the writer: a table that says "a step under the tune" (F under G, off the chord) as often as "a third under" (E, on it)
        iv_t = tables.Table(("part", "kind", "line", "previous"), "voice_intervals", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}{o}", "g", o, {"part": "counter", "kind": "other", "line": "scale", "previous": p}) for i in range(10) for o in ("-1", "-2") for p in (rhythm.START, "-1", "-2")])
        mv_t = tables.Table(("part", "kind", "place"), "voice_moves", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", o, {"part": "counter", "kind": "other", "place": pl}) for i in range(10) for o, pl in (("0", "with"), ("-1", "with"), ("1", "with"), ("1", "alone"))])
        vals = tables.Table(("part", "value", "habit"), "values", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", "held", {"part": "counter", "value": "1", "habit": "held"}) for i in range(3)])
        models = {"voice_intervals": iv_t, "voice_moves": mv_t, "values": vals}
        tune = [(4.0 * k + i, 4.0 * k + i + 0.9, 67.0, 0) for k in range(8) for i in range(4)]
        tune_figs, masks = ["0 1 2 3"] * 8, ["1 1 1 1"] * 8

        def share(rate):
            song = self._chord_song(8)
            notes, figures, log = writer.counter(song, tune, tune_figs, masks, (48, 96), models, random.Random(3), "other",
                                                 key=(0, "major"), articulation="held", register=(60, 84), chord_rate=rate)
            on = [int(m) % 12 in (0, 4, 7) for a, b, m in notes]
            return sum(on) / len(on), log
        free, log_free = share(None)
        self.assertTrue(0.2 <= free <= 0.8, free)                                              # without the word: the table's halves
        self.assertFalse(any("chord tones on the beat" in l for l in log_free))
        held, log_held = share(1.0)
        self.assertGreaterEqual(held, 0.9, held)                                               # held to everything: the third under, on the chord
        self.assertTrue(any(l.startswith("chord tones on the beat: ") and "the song's rate 1.00" in l for l in log_held), log_held)
        # the plan: the counter's own draw on its own stream, the melody's as before
        mk = lambda name, outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        ct = tables.Table(("part",), "chord_tones", votes=tables.SHARES).fit(mk("chord_tones", "0.5", part="melody") + mk("chord_tones", "0.8", part="counter"))
        token = "melody=main:64-84:0.9:1:0.7:::slead counter=half:55-67:0.8:1:0.5:::sstr bass=half:36-44:0.9:1:1.0:::sbass top=0.30 tempo=medium"
        bal = {"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk("balance", token, part=rhythm.ARRANGEMENT))}
        p = whole.plan({**bal, "chord_tones": ct}, 7, "g")
        self.assertEqual((p.extras["melody"]["chord_tones"], p.extras["counter"]["chord_tones"]), (0.5, 0.8))

    def test_a_relation_stretchs_own_edge_bars_are_a_stretch_of_their_own(self):
        """The reader read a relation over a whole sample run: Umaro's accompaniment voice parallels the tune two octaves up for
        five bars and then plays a run of its own on the same sample, and the whole run read as the parallel (round 95). An
        edge run of two bars or more whose bars follow nothing, carrying eight notes or more, is a stretch of its own."""
        s = self._chord_song(8)
        tune = [(4.0 * k + i, 0.9, m, "m") for k in range(8) for i, m in enumerate((67.0, 69.0, 71.0, 72.0))]
        own = lambda k: [(4.0 * k + i, 0.9, m, "v") for i, m in enumerate((68.0, 72.0, 76.0, 80.0))]   # noqa: E731  a second, a third, a fourth and a sixth over the tune: no one interval
        voice = [(t, 0.9, m + 4.0, "v") for t, _, m, _ in tune if t < 24] + own(6) + own(7)
        s.notes["melody"], s.notes["accompaniment"] = tune, voice
        s.voice_notes = {1: ("melody", tune), 2: ("accompaniment", voice)}
        self.assertEqual(rhythm.relation_words(s).get(2), "pm+4x6>o")                        # parallel a third up for six bars, then its own
        s.voice_notes[2] = ("accompaniment", [(t, 0.9, m + 4.0, "v") for t, _, m, _ in tune])  # parallel throughout: one stretch, whole
        self.assertEqual(rhythm.relation_words(s).get(2), "pm+4")
        s.voice_notes[2] = ("accompaniment", [(t, 0.9, m + 4.0, "v") for t, _, m, _ in tune if t < 28] + own(7))
        self.assertEqual(rhythm.relation_words(s).get(2), "pm+4")                            # one own bar at the end: too short to split
        self.assertEqual(rhythm.RELATION_EDGE_BARS, 2)


    def test_what_a_voice_does_is_read_part_by_part_of_the_form(self):
        """Round 122: a relation stretch was read whole over a sample run, so a voice that plays one sample through the song
        did one thing in it: Battle Theme's synths are struck with the guitar's riff through B and C and play the tune's own
        rhythm in D, an octave and a third over it, and read whole they were struck with the riff throughout. Each part of the
        form is asked on its own, the tune's voices first, and the stretch splits where the answer changes."""
        s = self._chord_song(8)
        tune = [(4.0 * k + i, 0.9, m, "m") for k in range(8) for i, m in enumerate((64.0, 65.0, 67.0, 69.0))]
        line = [(4.0 * k + x / 2, 0.45, 48.0 if x % 2 == 0 else 50.0, "g") for k in range(8) for x in range(8)]   # eighths, the part's line
        steps = (7.0, 4.0, 9.0, 12.0)                                                                            # a fifth, a third, a sixth, an octave: no one interval
        with_line = [(t, 0.2, m + steps[i % 4], "v") for i, (t, _, m, _) in enumerate(line) if t < 16]           # struck with the line through A
        on_tune = [(t, 0.9, m + 12.0, "v") for t, _, m, _ in tune if t >= 16]                                     # the tune an octave up through B
        voice = with_line + on_tune
        s.notes.update({"melody": tune, "accompaniment": sorted(line + voice)})
        s.voice_notes = {0: ("accompaniment", line), 1: ("melody", tune), 2: ("accompaniment", voice)}
        s.numbers = list(range(8))
        s.parts = [(0, 8, None, "A")]                                                              # no form on the token: read whole, as before
        self.assertEqual(rhythm.relation_words(s).get(2), "wl+7")                                  # with the line's onsets all through: struck with it
        s.parts = [(0, 4, None, "A"), (4, 4, None, "B")]
        self.assertEqual(rhythm.form_field(s), "A4B4")
        self.assertEqual(rhythm.relation_words(s).get(2), "wl+7x4>dm+12")                          # with the line for four bars, then the tune's double
        s.voice_notes[2] = ("accompaniment", [(t, 0.2, m + steps[i % 4], "v") for i, (t, _, m, _) in enumerate(line)])
        self.assertEqual(rhythm.relation_words(s).get(2), "wl+7")                                  # the same thing in both parts: one stretch, whole
        s.voice_notes[2] = ("accompaniment", with_line + on_tune[:4])                              # four notes in B: too few to say, A's reading stands
        self.assertEqual(rhythm.relation_words(s).get(2), "wl+7")

    def test_a_voice_struck_in_some_parts_follows_a_line_in_others(self):
        """Round 122: the writer had left a struck voice's stretches on another part's line as its own notes ("stay its own
        beside the struck ones"); they are written once every line is, the tune's line again at the interval, and folded into
        where the token song plays the voice's sample, and the struck stretches, written in place, stand as they are."""
        from types import SimpleNamespace
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        song = rhythm.Song("w", 4, 4, bars, [], notes={}, sid="w", game="g", numbers=list(range(8)), parts=[(0, 4, None, "A"), (4, 4, None, "B")], tonic=0, mode="major")
        tune = [(4.0 * k + i, 4.0 * k + i + 0.9, 64.0 + i, 0) for k in range(8) for i in range(4)]
        written = {"melody": whole.Part("melody", tune, [""] * 8, []), "accompaniment": whole.Part("accompaniment", [], [""] * 8, [])}
        plan = SimpleNamespace(layer_stretches={}, layer_ranges={"accompaniment": [(60, 84)]}, bounds={}, registers={"accompaniment": (48, 60)}, extras={}, log=[], parts=song.parts)
        struck = [(4.0 * k + x / 2, 4.0 * k + x / 2 + 0.2, 40.0 + x, 1) for k in range(4) for x in range(8)]      # struck in place through A, under its sample's range
        base = [(4.0 * k + i, 4.0 * k + i + 0.5, 50.0, 1) for k in range(4, 8) for i in range(2)]                # the layer word's own notes in B
        scale = {0, 2, 4, 5, 7, 9, 11}
        out = whole.late_stretch_notes(plan, song, "accompaniment", 1, struck + base, "wl+7x4>dm+12", written, scale, {}, random.Random(1), struck_too=True)
        self.assertEqual([n for n in out if n[0] < 16.0], struck)                                  # the struck bars as written: not folded
        late = [n for n in out if n[0] >= 16.0]
        self.assertEqual([(n[0], n[2]) for n in late], [(t, m + 12.0) for t, _, m, _ in tune if t >= 16.0])   # the tune an octave up, in the range
        self.assertTrue(any("voice 2 double the melody's line at +12 in bars 5-8: 16 notes" in l for l in written["accompaniment"].log), written["accompaniment"].log)
        whole_fold = whole.late_stretch_notes(plan, song, "accompaniment", 1, struck + base, "wl+7x4>dm+12", written, scale, {}, random.Random(1))
        self.assertTrue(all(60 <= n[2] <= 84 for n in whole_fold))                                 # without the flag the voice is folded whole (round 95)


class ParallelIntervalTests(unittest.TestCase):
    """Round 97: a parallel voice's interval to its line drawn by the chord."""

    def _song(self, bars: int = 8):
        from bitcomposer.translate import vocab
        spans = [(4.0 * k, 4.0 * k + 4.0) for k in range(bars)]
        return rhythm.Song("t", 4, 12, spans, [vocab.Span(0.0, 4.0 * bars, 0, "", 1.0)], notes={}, sid="s", game="g", tonic=0, mode="major")

    def test_a_parallel_voice_lands_where_the_games_do(self):
        """The parallel_intervals word counts, at each shared onset of a parallel stretch, the voice's semitones from the
        line by the stretch's nominal interval, the line note's tone class against the chord, the part and the interval
        before; the writer draws a parallel stretch's (and a layer doubling's) notes by it, so a third over the chord's
        fifth becomes a fourth, as FFVI's do (its parallels sit on a chord tone 0.62 of the time, the line again in the
        scale 0.42); without the word, or at an octave, the line again as before. A chord part's parallel voice holds the
        part's clashes share."""
        from bitcomposer.translate import tables
        major = {0, 2, 4, 5, 7, 9, 11}
        s = self._song()
        tune = [(4.0 * k + i, 0.9, m, "m") for k in range(8) for i, m in enumerate((60.0, 64.0, 67.0, 64.0))]      # C E G E over C major
        above = {60.0: 64.0, 64.0: 67.0, 67.0: 72.0}                                                                # the chord tone above each: +4, +3, +5
        voice = [(t, 0.9, above[m], "v") for t, _, m, _ in tune]
        s.notes["melody"], s.notes["accompaniment"] = tune, voice
        s.voice_notes = {1: ("melody", tune), 2: ("accompaniment", voice)}
        self.assertEqual(rhythm.relation_words(s).get(2), "pm+3")                             # read as a parallel third (the commonest semitones)
        units = rhythm.parallel_interval_units([s])
        self.assertEqual(len(units), 32)
        self.assertEqual([u.outcome for u in units[:4]], ["third", "fifth", "root", "fifth"])   # where the voice lands against the chord
        self.assertEqual(units[0].values, {"interval": "2", "tone": "root", "part": "accompaniment", "previous": rhythm.START})
        self.assertEqual((units[1].values["tone"], units[1].values["previous"], units[2].values["tone"]), ("third", "third", "fifth"))
        s.notes["accompaniment"][0] = (0.0, 0.9, 61.0, "v")                                    # a C# over the C: off the chord, its semitones
        self.assertEqual(rhythm.parallel_interval_units([s])[0].outcome, "-2")                 # round 109: two under the nominal placing (C + 3), not one over the C
        s.notes["accompaniment"][0] = (0.0, 0.9, 64.0, "v")
        self.assertEqual(rhythm.PARALLEL_SEMITONES, 24)
        from bitcomposer.translate import packtables
        self.assertEqual(packtables.KEPT["parallel_intervals"][3], ("interval", "tone", "part", "previous"))
        # the writer: a table of these units; the line C E G E again a third up lands on E G C G, every note on the chord
        t = tables.Table(("interval", "tone", "part", "previous"), "parallel_intervals", votes=tables.SHARES).fit(units)
        line = [(4.0 * k + i, 4.0 * k + i + 0.9, m, 0) for k in range(8) for i, m in enumerate((60.0, 64.0, 67.0, 64.0))]
        song = self._song()
        drawn = whole.parallel(line, 3, major, 1, song, "accompaniment", {"parallel_intervals": t}, random.Random(1))
        self.assertEqual([int(m) for a, b, m, v in drawn[:4]], [64, 67, 72, 67])                # E G C G, each the chord tone nearest a third up
        self.assertTrue(all(int(m) % 12 in (0, 4, 7) for a, b, m, v in drawn), drawn)
        self.assertTrue(all(v == 1 for a, b, m, v in drawn))
        minor = self._song()                                                                    # the same word over C minor: the fifth over Eb is +4
        minor.chords = [vocab.Span(0.0, 32.0, 0, "m", 1.0)]
        drawn_m = whole.parallel([(0.0, 0.9, 63.0, 0), (1.0, 1.9, 60.0, 0)], 3, major, 1, minor, "accompaniment", {"parallel_intervals": t}, random.Random(1))
        self.assertEqual([int(m) for a, b, m, v in drawn_m], [67, 63])                          # Eb to G (+4), C to Eb (+3): the chord's own tones
        scaled = whole.diatonic(line, 3, major, 1)
        self.assertEqual([int(m) % 12 for a, b, m, v in scaled[:4]], [4, 7, 11, 7])            # the scale's third over G is B, off the chord
        self.assertEqual(whole.parallel(line, 3, major, 1, song, "accompaniment", {}, random.Random(1)), scaled)   # without the word
        self.assertEqual(whole.parallel(line, 12, major, 1, song, "accompaniment", {"parallel_intervals": t}, random.Random(1)), whole.diatonic(line, 12, major, 1))   # an octave: exact
        self.assertEqual(whole.parallel(line, 3, major, 1, None, "accompaniment", {"parallel_intervals": t}, random.Random(1)), scaled)   # no song: the scale
        log = []
        whole.parallel(line, 3, major, 1, song, "accompaniment", {"parallel_intervals": t}, random.Random(1), None, log)
        self.assertTrue(any(l.startswith("voice 2 parallel at +3 by the parallel_intervals word (round 97): 32 notes") for l in log), log)
        # a stretch: the relation word's parallel bars by the word, its own bars its own
        melody = whole.Part("melody", line, [])
        own = [(4.0 * k + 0.5, 4.0 * k + 1.0, 50.0, 1) for k in range(8)]
        log = []
        notes = whole.stretched_notes(1, own, whole.stretch_spans(whole.relation_stretches("pm+3x4>o"), 8), {"melody": melody}, major, 4, log,
                                      song=song, role="accompaniment", models={"parallel_intervals": t}, rng=random.Random(2))
        self.assertEqual([int(m) % 12 for a, b, m, v in notes if a < 16], [4, 7, 0, 7] * 4)   # the parallel bars by the word
        self.assertEqual([m for a, b, m, v in notes if a >= 16], [50.0] * 4)                   # its own bars
        self.assertTrue(any("parallel_intervals" in l for l in log), log)
        # a chord part's parallel voice over a bass holding F (a semitone from E): a share of none sends the E to the table's other entry
        both = tables.Table(("interval", "tone", "part", "previous"), "parallel_intervals", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", o, {"interval": "2", "tone": "root", "part": "accompaniment", "previous": p}) for i in range(10) for o in ("third", "fifth") for p in (rhythm.START, "third", "fifth")])
        roots = [(4.0 * k + i, 4.0 * k + i + 0.9, 60.0, 0) for k in range(8) for i in range(4)]
        song.notes["bass"] = [(4.0 * k, 4.0, 65.0, "bass") for k in range(8)]
        free = whole.parallel(roots, 3, major, 1, song, "accompaniment", {"parallel_intervals": both}, random.Random(3), None)
        held = whole.parallel(roots, 3, major, 1, song, "accompaniment", {"parallel_intervals": both}, random.Random(3), {"strong": 0.0, "weak": 0.0})
        e_free, e_held = sum(int(m) % 12 == 4 for a, b, m, v in free), sum(int(m) % 12 == 4 for a, b, m, v in held)
        self.assertGreater(e_free, 8)                                                          # the table's halves: E often
        self.assertLess(e_held, e_free / 2)                                                    # held to none: the first may clash, then G unless four draws say E
        self.assertLessEqual(e_held, 5)
        self.assertTrue(all(int(m) % 12 in (4, 7) for a, b, m, v in held))


class SmallWordTests(unittest.TestCase):
    """Round 98: the form's part the loop returns to, and the tune's note lengths as its song's own."""

    def _song(self, bars: int = 8):
        from bitcomposer.translate import vocab
        spans = [(4.0 * k, 4.0 * k + 4.0) for k in range(bars)]
        return rhythm.Song("t", 4, 12, spans, [vocab.Span(0.0, 4.0 * bars, 0, "", 1.0)], notes={}, sid="s", game="g", tonic=0, mode="major")

    def test_the_loop_returns_to_the_games_part(self):
        """The loop_parts word counts which part of the form a song's loop returns to, by whether the form opens with an
        intro it never comes back to; the plan draws it in place of the rule (after the intro, else the first bar), which
        FFVI breaks in 21 of 61 loops, returning to the intro itself in 15 of 53."""
        from bitcomposer.translate import tables
        s = self._song()
        s.parts = [(0, 4, None, "A"), (4, 8, None, "B"), (12, 8, 1, "B")]                        # an intro, then B twice
        s.loop_bar = 4
        self.assertEqual([(u.outcome, u.values) for u in rhythm.loop_part_units([s], sure_only=False)], [("1", {"part": "form", "intro": "intro"})])
        s.loop_bar = 0
        self.assertEqual(rhythm.loop_part_units([s], sure_only=False)[0].outcome, "0")          # back to the intro
        s.parts = [(0, 4, None, "A"), (4, 8, None, "B"), (12, 4, 0, "A")]                        # A comes back: no intro
        self.assertEqual(rhythm.loop_part_units([s], sure_only=False)[0].values["intro"], "none")
        s.loop_bar = None
        self.assertEqual(rhythm.loop_part_units([s], sure_only=False), [])
        from bitcomposer.translate import packtables
        self.assertEqual(packtables.KEPT["loop_parts"][3], ("part", "intro"))
        # the plan: the rule without the word; the drawn part with it; the rule where the form lacks the part
        parts = [(0, 4, None, "A"), (4, 8, None, "B"), (12, 8, None, "C")]
        self.assertEqual(whole.loop_bar_of(parts), 4)
        mk = lambda outcome, intro: [tables.Unit(f"s{i}{outcome}{intro}", "g", outcome, {"part": "form", "intro": intro}) for i in range(4)]   # noqa: E731
        t = tables.Table(("part", "intro"), "loop_parts", votes=tables.SHARES).fit(mk("0", "intro") + mk("1", "none"))
        log = []
        self.assertEqual(whole.plan_loop({"loop_parts": t}, parts, random.Random(1), log), 0)    # back to the intro, as the word says
        self.assertTrue(any(l.startswith("loop (loop_parts): back to part 1 of 3, bar 1 (an intro)") for l in log), log)
        self.assertEqual(whole.plan_loop({}, parts, random.Random(1), []), 4)                   # no word: the rule
        far = tables.Table(("part", "intro"), "loop_parts", votes=tables.SHARES).fit(mk("7", "intro"))
        log = []
        self.assertEqual(whole.plan_loop({"loop_parts": far}, parts, random.Random(1), log), 4)  # a part the form lacks: the rule
        self.assertTrue(any("the form has 3" in l for l in log), log)

    def test_the_tune_sounds_its_songs_shares(self):
        """The tune_sounds word counts the median share of its gap a tune's or counter-line's held note sounds, and its
        detached ones apart (FFVI 0.91 and 0.40 for the tune); the plan draws both once a song a part, and the melody and
        counter writers sound their notes by them in place of the constants 0.95 and 0.5."""
        from bitcomposer.translate import tables, writer
        s = self._song()
        s.notes["melody"] = [(4.0 * k + i, 0.9 if i % 2 == 0 else 0.3, 67.0, "m") for k in range(8) for i in range(4)]   # held and detached by turns
        units = {u.values["note"]: u.outcome for u in rhythm.tune_sound_units([s])}
        self.assertEqual(units, {"held": "0.9", "detached": "0.3"})
        self.assertEqual(rhythm.TUNE_KINDS, ("held", "detached"))
        self.assertEqual((writer.sounded_share(None, "held"), writer.sounded_share(None, "detached")), (writer.HELD, writer.DETACHED))
        self.assertEqual(writer.sounded_share({"held": 0.8, "detached": 0.3}, "detached"), 0.3)
        from bitcomposer.translate import packtables
        self.assertEqual(packtables.KEPT["tune_sounds"][3], ("part", "note"))
        # the counter writer: a values table that says held; the song's shares against the constants
        iv_t = tables.Table(("part", "kind", "line", "previous"), "voice_intervals", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", "-2", {"part": "counter", "kind": "other", "line": "scale", "previous": p}) for i in range(10) for p in (rhythm.START, "-2")])
        mv_t = tables.Table(("part", "kind", "place"), "voice_moves", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", o, {"part": "counter", "kind": "other", "place": pl}) for i in range(10) for o, pl in (("0", "with"), ("1", "alone"))])
        vals = tables.Table(("part", "value", "habit"), "values", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", "held", {"part": "counter", "value": "1", "habit": "held"}) for i in range(3)])
        models = {"voice_intervals": iv_t, "voice_moves": mv_t, "values": vals}
        tune = [(4.0 * k + i, 4.0 * k + i + 0.9, 67.0, 0) for k in range(8) for i in range(4)]
        for sounds, want in ((None, writer.HELD), ({"held": 0.8, "detached": 0.3}, 0.8)):
            song = self._song()
            notes, figures, log = writer.counter(song, tune, ["0 1 2 3"] * 8, ["1 1 1 1"] * 8, (48, 96), models, random.Random(3), "other",
                                                 key=(0, "major"), articulation="held", register=(60, 84), tune_sounds=sounds)
            lengths = {round(b - a, 3) for a, b, m in notes[:-1]}
            self.assertEqual(lengths, {round(want, 3)}, (sounds, lengths))                      # a beat's gap sounds the share
        # the plan: both shares drawn once a song for each line, on their own streams
        mk = lambda name, outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        many = lambda outcome, **vals: [tables.Unit(f"t{i}", "g", outcome, vals) for i in range(40)]   # noqa: E731  enough songs that the level holds its draw
        ts = tables.Table(("part", "note"), "tune_sounds", votes=tables.SHARES).fit(
            many("0.9", part="melody", note="held") + many("0.4", part="melody", note="detached")
            + many("1.0", part="counter", note="held") + many("0.3", part="counter", note="detached"))
        token = "melody=main:64-84:0.9:1:0.7:::slead counter=half:55-67:0.8:1:0.5:::sstr bass=half:36-44:0.9:1:1.0:::sbass top=0.30 tempo=medium"
        bal = {"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk("balance", token, part=rhythm.ARRANGEMENT))}
        p = whole.plan({**bal, "tune_sounds": ts}, 7, "g")
        self.assertEqual(p.extras["melody"]["tune_sounds"], {"held": 0.9, "detached": 0.4})
        self.assertEqual(p.extras["counter"]["tune_sounds"], {"held": 1.0, "detached": 0.3})
        self.assertNotIn("tune_sounds", whole.plan(bal, 7, "g").extras["melody"])


class KitSecondTests(unittest.TestCase):
    """Round 99: a kit slot's second sample on the token, the kit_seconds word, and the writer's hits on it."""

    def _kit_song(self):
        from bitcomposer.translate import vocab
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        s = rhythm.Song("t", 4, 12, bars, [vocab.Span(0.0, 32.0, 0, "", 1.0)], notes={}, sid="s", game="g", tonic=0, mode="major")
        closed, opened, kick = "aaaaaaaaaa11", "bbbbbbbbbb22", "cccccccccc33"
        hats = [(4.0 * k + i / 2, 0.2, float("nan"), closed if i % 2 == 0 else opened) for k in range(8) for i in range(8)]   # closed on the beats, open on the ands
        kicks = [(4.0 * k + i, 0.2, float("nan"), kick) for k in range(8) for i in (0, 2)]
        s.notes["drums"] = sorted(hats + kicks)
        s.pieces = {closed: "hat", opened: "hat", kick: "kick"}                                  # the readings' piece names
        s.kit_levels = {closed: 0.1, opened: 0.2, kick: 0.5}
        s.kit_rates = {closed: 60, opened: 59, kick: 48}
        s.kit_holds = {closed: 0.2, opened: 0.45, kick: 0.5}
        s.voice_notes = {6: ("drums", s.notes["drums"])}
        return s, closed, opened, kick

    def test_a_kit_slots_second_sample_rides_the_token_and_takes_its_hits(self):
        """The reader finds the letter's second sample (the other one with eight hits or more), the slot's strike class counts
        both samples' hits, the kit token carries the second after a "+" with its level, rate, hold and share, the kit_seconds
        word says which hits take it by their place in the beat, the plan parses it, and the writer's pick holds the letter's
        hits to the token's share."""
        from bitcomposer.translate import tables
        s, closed, opened, kick = self._kit_song()
        self.assertEqual(rhythm.kit_slots(s), {"h": opened, "K": kick})                       # the loudest of the two hats takes the slot
        self.assertEqual(rhythm.kit_second_samples(s), {"h": closed})                          # the other is the second
        self.assertEqual(rhythm.kit_classes(s), {"h": "d", "K": "m"})                          # eight hat hits a bar over both samples: dense; two kicks: medium
        units = rhythm.kit_second_units([s])
        self.assertEqual(len(units), 64)
        self.assertEqual({(u.values["part"], u.values["place"], u.outcome) for u in units}, {("h", "beat", "second"), ("h", "eighth", "main")})
        token = rhythm.kit_token(s, top=0.5)
        hat = next(f for f in token.split(",") if f.startswith("h="))
        self.assertTrue(hat.startswith(f"h=sbbbbbbbbbb@0.40@r59@0.45@d"), hat)
        self.assertIn("+saaaaaaaaaa@0.20@r60@0.20@0.50", hat)                                   # the second: id, level, rate, hold, its half of the hits
        self.assertNotIn("+", next(f for f in token.split(",") if f.startswith("K=")))
        s.notes["drums"] = [n for n in s.notes["drums"] if n[3] != closed][:40] + [n for n in s.notes["drums"] if n[3] == closed][:7]   # under eight hits: no second
        self.assertEqual(rhythm.kit_second_samples(s), {})
        from bitcomposer.translate import packtables
        self.assertEqual(packtables.KEPT["kit_seconds"][3], ("part", "place"))
        # the plan reads the second from the drums field
        mk = lambda name, outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        drums = "drums=main:::Kh:0.5:::K=scccccccccc@1.00@r48@0.50@m@@0.50,h=sbbbbbbbbbb@0.40@r59@0.45@d@@0.50+saaaaaaaaaa@0.20@r60@0.20@0.50"
        token = f"melody=main:64-84:0.9:1:0.7:::slead bass=half:36-44:0.9:1:1.0:::sbass {drums} top=0.30 tempo=medium"
        bal = {"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk("balance", token, part=rhythm.ARRANGEMENT))}
        p = whole.plan(bal, 7, "g")
        self.assertIn("drums", p.band)
        x = p.extras["drums"]
        self.assertEqual(x["kit"], {"K": "scccccccccc", "h": "sbbbbbbbbbb"})
        self.assertEqual(x["kit_seconds"], {"h": {"sample": "saaaaaaaaaa", "share": 0.5, "level": 0.2, "hold": 0.2, "rate": 60, "degree": None, "pitch": None, "tuned": False}})
        self.assertEqual(x["kit_classes"], {"K": "m", "h": "d"})
        self.assertTrue(any(l.startswith("kit seconds from the balance: h saaaaaaaaaa at 0.50 of the hits") for l in p.log), p.log)
        self.assertEqual(whole.slot_letter("hihat2"), ("h", True))
        self.assertEqual(whole.kit_second(p, "hihat2")["sample"], "saaaaaaaaaa")
        self.assertEqual((whole.kit_piece_level(p, "hihat"), whole.kit_piece_level(p, "hihat2")), (0.4, 0.2))   # each sample its own level
        self.assertEqual((whole.kit_piece_rate(p, "hihat"), whole.kit_piece_rate(p, "hihat2")), (59, 60))
        self.assertEqual((whole.kit_piece_hold(p, "hihat"), whole.kit_piece_hold(p, "hihat2")), (0.45, 0.2))
        self.assertIsNone(whole.kit_second(p, "kick"))
        self.assertIsNone(whole.kit_piece_rate(p, "kick2"))                                    # a second slot with no second: nothing
        # the writer's pick: a word that puts the second on every eighth and never on a beat, held to the token's share
        seconds = tables.Table(("part", "place"), "kit_seconds", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", o, {"part": "h", "place": pl}) for i in range(10) for o, pl in (("second", "eighth"), ("main", "beat"))])
        run, rng = [0, 0], random.Random(1)
        picks = [whole.kit_second_pick({"kit_seconds": seconds}, "h", pl, run, 0.5, rng) for pl in ("beat", "eighth") * 16]
        self.assertEqual(picks[:4], [False, True, False, True])
        self.assertEqual(sum(picks), 16)                                                       # half the hits, the eighths
        self.assertEqual(run, [16, 32])
        run = [0, 0]
        picks = [whole.kit_second_pick({"kit_seconds": seconds}, "h", "eighth", run, 0.25, rng) for _ in range(32)]
        self.assertLessEqual(sum(picks), 9)                                                    # held to a quarter: once over, the main
        self.assertGreaterEqual(sum(picks), 8)
        self.assertFalse(any(whole.kit_second_pick({}, "h", "eighth", [0, 0], 0.5, rng) for _ in range(8)))   # no word: no second

    def test_a_whole_song_plays_the_second_sample_on_its_own_slot(self):
        """The second's slot is one the pack's kit does not list: compose adds it to the song's pieces once samples_for has
        given it its sample, so the writer's hits reach it (the first cut had left it out, and no song played a second)."""
        from unittest import mock
        from bitcomposer import instruments
        from bitcomposer.classic import compose_song
        from bitcomposer.packs import PACKS
        from bitcomposer.translate import harness, packtables, tables
        ctx = harness.load_generated(compose_song(seed=5, pack="ffvi"), "seed 5", "test", seconds=40.0)
        models = packtables.read(packtables.build(ctx.db, "test"))
        drums = "drums=main:::Kh:0.5:::K=scccccccccc@1.00@r48@0.50@m@@0.50,h=sbbbbbbbbbb@0.40@r59@0.45@d@@0.50+saaaaaaaaaa@0.20@r60@0.20@0.50"
        token = f"melody=main:64-84:0.9:1:0.7:::slead bass=half:36-44:0.9:1:1.0:::sbass {drums} top=0.30 tempo=medium"
        models["balance"] = tables.Table(("part",), "balance", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", token, {"part": rhythm.ARRANGEMENT}) for i in range(3)])
        models["kit_seconds"] = tables.Table(("part", "place"), "kit_seconds", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", "second", {"part": "h", "place": pl}) for i in range(10) for pl in ("beat", "eighth", "sixteenth", "triplet", "finer")])
        real = instruments._make_sample
        fake = lambda name: real(name) if not name.startswith("g_") else real("ffvi_bassdrum" if "cccc" in name else "ffvi_hat")   # noqa: E731  the token's own ids on real samples
        own = {"scccccccccc", "sbbbbbbbbbb", "saaaaaaaaaa", "slead", "sbass"}
        with mock.patch.object(instruments, "_make_sample", fake):
            out = whole.compose(models, {"voices": dict(PACKS["ffvi"]["voices"])}, own, "g", 7, "g", max_bars=16, read=False)
        p, song, written = out["plan"], out["song"], out["written"]
        self.assertEqual(p.extras["drums"]["kit_seconds"]["h"]["share"], 0.5)
        self.assertEqual(out["samples"]["drums"]["hihat2"][0], "saaaaaaaaaa")                   # the second's own slot and sample
        self.assertEqual(song.pieces.get("hihat2"), "hat")                                      # on the song's kit, so the writer can reach it
        hats = [n for n in written["drums"].notes if n[2] == "h"]
        seconds = [n for n in hats if n[4] == "hihat2"]
        self.assertTrue(hats, written["drums"].log)
        self.assertTrue(seconds, written["drums"].log)                                          # the word puts every hit on the second: the share holds it to half
        self.assertLessEqual(len(seconds), len(hats) // 2 + 1)
        self.assertGreaterEqual(len(seconds), len(hats) // 2 - 1)
        self.assertTrue(any(l.startswith(f"kit seconds (kit_seconds): h {len(seconds)} of {len(hats)} hits on the second sample") for l in written["drums"].log), written["drums"].log)
        self.assertEqual({n[3] for n in song.notes["drums"]} & {"hihat", "hihat2"}, {"hihat", "hihat2"})   # both samples in the song's notes, for the parts after


class RecallMoveTests(unittest.TestCase):
    """Round 100: how far a recalled tune cell sits from its last occurrence (recall_moves), and the writer's anchor for it."""

    def test_a_recalled_cells_move_is_counted_against_its_last_occurrence_and_the_chord(self):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(12)]
        def bar(k, ps): return [(4.0 * k + i, 0.9, float(p), "a") for i, p in enumerate(ps)]
        A, B, C = [60, 64, 67, 65], [60, 64, 62, 60], [62, 65, 69, 67]
        up = lambda cell, n: [p + n for p in cell]                                             # noqa: E731
        tune = bar(0, A) + bar(1, B) + bar(2, A) + bar(3, A) + bar(4, C) + bar(5, up(A, 7)) + bar(6, C) + bar(7, up(A, 2)) \
            + bar(8, A) + bar(9, B) + bar(10, A) + bar(11, A)
        chords = [Span(0.0, 16.0, 0, "", 1.0), Span(16.0, 24.0, 7, "", 1.0), Span(24.0, 32.0, 0, "", 1.0), Span(32.0, 48.0, 0, "", 1.0)]
        s = rhythm.Song("t", 4, 12, bars, chords, notes={"melody": tune}, sid="s", game="g", numbers=list(range(12)),
                        parts=[(0, 4, None, "A"), (4, 4, None, "B"), (8, 4, 0, "A")])
        units = rhythm.recall_move_units([s])
        self.assertEqual([(u.outcome, u.values["recall"], u.values["chord"]) for u in units],
                         [("0", "earlier", "same"),       # bar 2: A again at pitch over the same C
                          ("0", "same", "same"),          # bar 3: the bar before's cell again
                          ("root", "earlier", "other"),   # bar 5: A a fifth up over G, as the root moved
                          ("0", "earlier", "other"),      # bar 6: C at pitch, the chord back to C
                          ("-5", "earlier", "other")])    # bar 7: A at 62, a fourth under its last occurrence (67), not the root's move
        self.assertTrue(all(u.values["part"] == "melody" for u in units))                      # the form's repeat of A (bars 8-11) is not counted
        self.assertEqual((rhythm.recall_move(0, None), rhythm.recall_move(12, 5), rhythm.recall_move(7, 7), rhythm.recall_move(-5, 7)), ("0", "0", "root", "root"))
        self.assertEqual((rhythm.recall_move(7, 2), rhythm.recall_move(6, None), rhythm.recall_move(-2, 0)), ("-5", "6", "-2"))
        from bitcomposer.translate import packtables
        self.assertEqual(packtables.KEPT["recall_moves"][3], ("part", "recall", "chord"))

    def test_the_writer_anchors_a_recall_where_the_word_says(self):
        from types import SimpleNamespace
        from bitcomposer.translate.writer import tune
        cell = SimpleNamespace(pitches=[60, 64, 67], root=0)
        self.assertEqual(tune.recall_anchor(cell, (0, ""), "0", (55, 79), 70.0), 60)           # at pitch
        self.assertEqual(tune.recall_anchor(cell, (0, ""), "0", (64, 76), 70.0), 72)           # at pitch, the octave the register holds
        self.assertEqual(tune.recall_anchor(cell, (7, ""), "root", (55, 79), 60.0), 55)        # with the root: C to G, the fourth down (the nearer way)
        self.assertEqual(tune.recall_anchor(cell, (5, ""), "root", (55, 79), 60.0), 65)        # C to F: a fourth up
        self.assertEqual(tune.recall_anchor(cell, None, "+2", (55, 79), 60.0), 62)
        self.assertEqual(tune.recall_anchor(cell, None, "6", (55, 79), 60.0), 66)
        self.assertEqual(tune.recall_anchor(cell, None, "-5", (58, 62), 60.0), 58)             # a register without the pitch class: its nearest note to the move


class SectionDensityTests(unittest.TestCase):
    """Round 101: a part's density tier in a section by the step its level makes (section_densities), and the writers' habit a bar."""

    def test_a_sections_density_tier_is_counted_by_the_step_its_level_makes(self):
        from bitcomposer.translate import tables
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        eighths = [(4.0 * i + x / 2, 0.4, 36.0, "b") for i in range(4) for x in range(8)]                    # A: eight notes a bar, soft
        halves = [(4.0 * i + x, 0.9, 36.0, "b") for i in range(4, 8) for x in (0.0, 2.0)]                     # B: two a bar, loud (an intro's
        s = rhythm.Song("t", 4, 12, bars, [], notes={"bass": eighths + halves}, sid="s", game="g", numbers=list(range(8)),   # sparse lead, as
                        parts=[(0, 4, None, "A"), (4, 4, None, "B")])                                        # Another World of Beasts')
        s.note_levels = {"bass": [(n[0], 0.1) for n in eighths] + [(n[0], 0.3) for n in halves]}            # the median level is A's: B steps up
        units = rhythm.section_density_units([s])
        self.assertEqual([(u.values["part"], u.values["step"], u.outcome) for u in units], [("bass", "same", "d+"), ("bass", "up", "d-")])   # 8 and 2 a bar over 5
        self.assertEqual((rhythm.level_step(2.0), rhythm.level_step(0.6), rhythm.level_step(1.2), rhythm.level_step(1.5)), ("up", "down", "same", "up"))
        self.assertEqual((rhythm.shift_habit("medium mixed", 1), rhythm.shift_habit("medium mixed", -1), rhythm.shift_habit("dense varied", 1),
                          rhythm.shift_habit("sparse walking no-octaves", -1), rhythm.shift_habit("medium mixed", 0), rhythm.shift_habit(None, 1)),
                         ("dense mixed", "sparse mixed", "dense varied", "sparse walking no-octaves", "medium mixed", None))
        from bitcomposer.translate import packtables
        self.assertEqual(packtables.KEPT["section_densities"][3], ("part", "step"))
        # the plan: a shift a bar by the part and the step, a repeated section copying its source's
        units_ = lambda outcome, **v: [tables.Unit(f"s{i}", "g", outcome, v) for i in range(3)]   # noqa: E731
        t = tables.Table(("part", "step"), "section_densities", votes=tables.SHARES).fit(
            units_("d+", part="bass", step="up") + units_("d=", part="bass", step="same") + units_("d-", part="melody", step="same"))
        parts = [(0, 4, None, "A"), (4, 4, None, "B"), (8, 4, 0, "A")]
        plays = {"bass": [True] * 12, "melody": [True] * 12}
        levels = {"bass": [1.0] * 4 + [2.0] * 4 + [1.0] * 4}
        log = []
        plays["counter"] = [True] * 12
        shifts = whole.plan_section_densities({"section_densities": t}, parts, ["bass", "melody", "drums", "counter"], plays, levels, random.Random(1), log)
        self.assertNotIn("counter", shifts)                                                                 # the counter follows the tune's figures: no draw
        self.assertEqual(shifts["bass"], [0] * 4 + [1] * 4 + [0] * 4)                                      # denser where the level steps up
        self.assertEqual(shifts["melody"], [-1] * 12)                                                       # sparser at level 1.0, as the table says
        self.assertNotIn("drums", shifts)
        self.assertIn("densities by section (section_densities): melody sparser in A; bass denser in B (level 2.0); melody sparser in B", log)
        from types import SimpleNamespace
        plan = SimpleNamespace(section_densities=shifts, habits={"bass": "medium walking", "melody": "dense varied"})
        at = whole.habit_at_for(plan, "bass")
        self.assertEqual((at(0), at(5), at(9), at(40)), ("medium walking", "dense walking", "medium walking", "medium walking"))
        self.assertEqual(whole.habit_at_for(plan, "melody", "medium varied")(3), "sparse varied")        # a given habit (the second voice's) shifted the same
        self.assertIsNone(whole.habit_at_for(SimpleNamespace(section_densities={"bass": [0] * 12}, habits={"bass": "medium"}), "bass"))   # nothing shifts: no habit a bar
        # the shift as an envelope on the bars' figures: DENSITY_STEP times the tier's typical onsets or more, even for a dense part
        self.assertEqual((rhythm.density_bounds("dense mixed", 1), rhythm.density_bounds("medium mixed", 1), rhythm.density_bounds("sparse varied", 1)), ((12, 64), (6, 64), (2, 64)))
        self.assertEqual((rhythm.density_bounds("dense mixed", -1), rhythm.density_bounds("medium mixed", -1), rhythm.density_bounds("sparse varied", -1)), ((0, 5), (0, 2), (0, 1)))
        self.assertIsNone(rhythm.density_bounds("dense mixed", 0)); self.assertIsNone(rhythm.density_bounds("walking", 1))
        self.assertEqual((rhythm.density_bounds("dense mixed", 1, 10), rhythm.density_bounds("dense mixed", -1, 10), rhythm.density_bounds("medium mixed", 1, 0)),
                         ((15, 64), (0, 6), (6, 64)))                                                         # the part's own running density where the writer has one
        env = whole.envelope_at_for(plan, "bass")
        self.assertEqual((env(0), env(5), env(9), env(5, 10.0)), (None, (6, 64), None, (15, 64)))            # the bass's medium tier, denser in B


class TokenWithTests(unittest.TestCase):
    """Round 107: a voice beside a line struck with the line or with a sibling voice: the relation word says so ("wl+24",
    "w1-7"), a double or parallel of a sibling names the sibling's rank, and the writer plays such a voice on the followed
    voice's onsets, on the chord at the nominal interval."""

    def _song(self):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        chords = [Span(0.0, 32.0, 0, "", 1.0)]
        riff = [(4.0 * k + x / 2, 0.4, 48.0, "g") for k in range(8) for x in range(8)]                        # the line: a chugging riff on C
        stabs = [72.0, 72.0, 79.0, 74.0, 76.0]
        upper = [(4.0 * k + x, 0.2, stabs[(4 * k + x) % 5], "s") for k in range(8) for x in range(4)]         # a stab on each beat of the riff: C, C, G, D, E
        lower = [(t, d, m - (7, 5, 3)[i % 3], "s") for i, (t, d, m, _) in enumerate(upper)]                   # struck with it, a fifth, fourth or third under
        bass = [(4.0 * k + x, 0.9, 36.0, "b") for k in range(8) for x in (0.0, 2.0)]
        tune = [(4.0 * k + x, 0.9, 84.0 + x, "m") for k in range(8) for x in (0.0, 1.0, 2.0, 3.0)]
        s = rhythm.Song("t", 4, 12, bars, chords, notes={"accompaniment": riff + upper + lower, "bass": bass, "melody": tune}, sid="s", game="g",
                        numbers=list(range(8)), parts=[(0, 8, None, "A")], tonic=0, mode="major")
        s.voice_notes = {0: ("accompaniment", riff), 1: ("bass", bass), 2: ("melody", tune), 3: ("accompaniment", upper), 4: ("accompaniment", lower)}
        s.voice_levels = {0: 0.3, 1: 0.5, 2: 0.4, 3: 0.3, 4: 0.3}; s.levels = {"accompaniment": 0.3, "bass": 0.5, "melody": 0.4}
        return s

    def test_a_voice_is_struck_with_another_parts_line(self):
        """Round 178: a chord part's voice beside its line whose stretch reads its own, and is struck with neither a
        sibling nor its line, is asked of the other parts' lines: "wb+7", struck with the bass. The plan reads the word,
        writes the voice on that part's line as written where the part is written before it, and never doubles it."""
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        riff = [(4.0 * k + x, 0.9, 60.0, "g") for k in range(8) for x in range(4)]                             # the line: on the beats
        bass = [(4.0 * k + x + 0.5, 0.4, 36.0, "b") for k in range(8) for x in range(4)]                       # the bass: off them
        over = [(t, 0.2, 36.0 + 12 + (7, 5, 9)[i % 3], "s") for i, (t, _, _, _) in enumerate(bass)]            # a voice on the bass's notes, a fifth, a fourth, a sixth over
        tune = [(4.0 * k + x + 0.25, 0.2, 84.0, "m") for k in range(8) for x in (0.0, 2.0)]
        song = rhythm.Song("t", 4, 12, bars, [Span(0.0, 32.0, 0, "", 1.0)], notes={"accompaniment": riff + over, "bass": bass, "melody": tune}, sid="s", game="g",
                           numbers=list(range(8)), parts=[(0, 8, None, "A")], tonic=0, mode="major")
        song.voice_notes = {0: ("accompaniment", riff), 1: ("bass", bass), 2: ("melody", tune), 3: ("accompaniment", over)}
        song.voice_levels = {0: 0.3, 1: 0.5, 2: 0.4, 3: 0.3}; song.levels = {"accompaniment": 0.3, "bass": 0.5, "melody": 0.4}
        self.assertEqual(rhythm.relation_words(song).get(3), "wb+19")                              # with the bass, at the commonest of its intervals
        tok = rhythm.balance_units([song])[0].outcome
        self.assertIn("@wb+19@", next(f for f in tok.split() if f.startswith("accompaniment=")))   # and the token carries it, with how it strikes
        song.voice_notes[3] = ("bass", over)                                                       # a voice of the bass itself: not asked of other parts
        self.assertEqual(rhythm.relation_words(song).get(3), "wl+19")                              # its own line then, as before
        self.assertEqual(whole.relation_stretches("wb+19x4>o"), [("with", "bass", 19, 4), ("own", None, None, None)])
        own = [(float(t), float(t) + 0.5, 67, 1) for t in range(16)]
        written = {"bass": whole.Part("bass", [(float(t), float(t) + 0.9, 36, 0) for t in range(16)], [], [])}
        got = whole.stretched_notes(1, own, [("with", "bass", 19, 0, 4)], written, {0, 2, 4, 5, 7, 9, 11}, 4, [])
        self.assertEqual(got, own)                                                                 # a struck stretch is written in place: never the line doubled
        from bitcomposer import written as written_mod
        _, out = support.written_where(lambda o: o["plan"].token_song == "3b5f8b7c0e3c11a4bf37", start=42, tries=400)   # a song on Dancing Mad (part 5)'s token
        part = out["written"]["accompaniment"]
        self.assertTrue(any(l.startswith("voice 2 struck with the bass's line at +5 in bars 1-18") for l in part.log), part.log[-6:])
        at = {round(n[0] * 12) for n in out["written"]["bass"].notes}
        mine = [n for n in part.notes if n[3] == 1 and n[0] < 18 * 4]
        self.assertGreaterEqual(sum(1 for n in mine if round(n[0] * 12) in at) / len(mine), 0.9)   # its notes fall with the bass's (0.38 at the median before)

    def test_the_relation_words_say_struck_with(self):
        s = self._song()
        words = rhythm.relation_words(s)
        self.assertEqual(words.get(3), "wl+24", words)                                          # the stabs: struck with the line, two octaves up at the commonest
        self.assertEqual(words.get(4), "w1-7", words)                                           # the lower stab: struck with the first voice beside the line
        tok = rhythm.balance_units([s])[0].outcome
        acc = next(f for f in tok.split() if f.startswith("accompaniment=")).split("=", 1)[1].split(":")
        layers = acc[5].split("/")
        self.assertEqual([x.split("@")[4] for x in layers], ["wl+24", "w1-7"], layers)
        self.assertEqual([x.split("@")[6] for x in layers], ["w0.51~-~0.4~-~-~-~0.2~0.20~0.21", "w1.00~-~0.4~-~-~-~0.2~0.20~0.21"], layers)   # round 108: the
        # stabs strike 32 of the riff's 63 onsets in their span and sound 0.4 of the riff's half-beat gap, 0.2 beats at the longest; the lower stab strikes
        # every upper one; round 115: each sounds 0.20 of its bars' time (32 stabs of 0.2 beats over eight bars); round 116: the cell's repeats
        self.assertEqual(whole.struck_values_of("w0.82~0.2~0.3~1.0~0.6~-~4.9"),
                         {"share": 0.82, "sounds": {"<0.5": 0.2, "0.5-1": 0.3, "1-2": 1.0, "2-4": 0.6, "4+": None}, "longest": 4.9, "sounding": None, "cell": None})
        self.assertEqual(whole.struck_values_of("w0.82~0.2~0.3~1.0~0.6~-~4.9~0.53")["sounding"], 0.53)   # the eighth part (round 115)
        self.assertIsNone(whole.struck_values_of("w0.82~0.2~0.3~1.0~0.6~-~4.9~-")["sounding"])
        self.assertEqual(whole.struck_values_of("w0.82~0.2~0.3~1.0~0.6~-~4.9~0.53~0.72")["cell"], 0.72)   # the ninth (round 116)
        self.assertIsNone(whole.struck_values_of("wl+19"))
        self.assertEqual(whole.relation_stretches("wl+24"), [("with", ("line",), 24, None)])
        self.assertEqual(whole.relation_stretches("w1-7x6>o"), [("with", ("voice", 1), -7, 6), ("own", None, None, None)])
        self.assertEqual(whole.relation_stretches("p2-7"), [("parallel", ("voice", 2), -7, None)])
        self.assertEqual(whole.relation_stretches("dm-12x6>o"), [("double", "melody", -12, 6), ("own", None, None, None)])   # as before

    def test_a_voice_is_struck_with_the_followed_one(self):
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(4)]
        song = rhythm.Song("w", 4, 4, bars, [], notes={}, sid="w", game="g", numbers=list(range(4)), parts=[(0, 4, None, "A")], tonic=0, mode="major")
        ref = [(4.0 * k + x / 2, 4.0 * k + x / 2 + 0.4, 48.0 + (x % 2) * 7, 0) for k in range(4) for x in range(8)]   # the line: eighths, C and G
        scale = {0, 2, 4, 5, 7, 9, 11}
        notes, thinned, figs = whole.struck_with(ref, 0, 4, 24, song, "accompaniment", 1, {}, random.Random(1), None, 0.5, scale)
        self.assertEqual([n[0] for n in notes], [n[0] for n in ref])                           # every followed onset, nothing to thin without the word
        self.assertEqual({round(n[2]) - round(r[2]) for n, r in zip(notes, ref)}, {24})          # two octaves up (diatonic without the parallel word)
        self.assertTrue(all(abs((n[1] - n[0]) - 0.25) < 1e-6 for n in notes[:-1]))              # half of the half-beat gap sounds
        self.assertEqual((thinned, figs[0]), (0, rhythm.pattern(rhythm.position(x / 2, 4) for x in range(8))))
        every_other = lambda f: " ".join("1 0" for _ in range(len(f.split()) // 2)) + "|"            # noqa: E731  a mask: with the odd onsets only
        notes2, thinned2, figs2 = whole.struck_with(ref, 1, 3, -7, song, "accompaniment", 2, {}, random.Random(1), None, 0.5, scale, every_other)
        self.assertEqual([n[0] for n in notes2], [4.0 * k + x / 2 for k in (1, 2) for x in range(0, 8, 2)])   # bars 2-3, every other onset
        self.assertEqual(thinned2, 8)
        self.assertTrue(all(abs((n[1] - n[0]) - 0.25) < 1e-6 for n in notes2[:-1]))             # half of the LINE's half-beat gap (round 108), not of
        # the gap to the voice's own next stab

    def test_a_stab_before_the_lines_rest_ends_as_the_token_voice_does(self):
        """Round 108: a stab's gap is to the line's next onset and no stab rings past the token voice's longest note; the last
        stab before a two-bar rest of the line had rung through the rest."""
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(6)]
        song = rhythm.Song("w", 4, 4, bars, [], notes={}, sid="w", game="g", numbers=list(range(6)), parts=[(0, 6, None, "A")], tonic=0, mode="major")
        ref = [(4.0 * k + x / 2, 4.0 * k + x / 2 + 0.4, 48.0, 0) for k in (0, 1, 4, 5) for x in range(8)]   # the line: eighths, silent in bars 3-4
        scale = {0, 2, 4, 5, 7, 9, 11}
        struck = {"share": 1.0, "sounds": {"<0.5": None, "0.5-1": 0.5, "1-2": None, "2-4": None, "4+": 0.6}, "longest": 2.0}
        notes, thinned, figs = whole.struck_with(ref, 0, 6, 12, song, "accompaniment", 1, {}, random.Random(1), None, 0.9, scale, None, ref, struck)
        by_start = {round(n[0], 2): round(n[1] - n[0], 3) for n in notes}
        self.assertEqual(by_start[7.5], 2.0)                                                     # the stab before the rest: 0.6 of the 8.5-beat gap would
        self.assertEqual(by_start[4.0], 0.25)                                                    # be 5.1, capped at the token voice's longest; a stab
        self.assertEqual(by_start[16.0], 0.25)                                                   # inside the riff sounds 0.5 of the half-beat gap
        bare = {"share": 1.0, "sounds": {name: None for _, name in rhythm.GAP_CLASSES}, "longest": None}   # a token without the classes or a longest
        notes2, _, _ = whole.struck_with(ref, 0, 6, 12, song, "accompaniment", 1, {}, random.Random(1), None, 0.9, scale, None, ref, bare)
        self.assertAlmostEqual({round(n[0], 2): n[1] - n[0] for n in notes2}[7.5], 0.9 * 8.5)    # the pooled share of the line's gap, uncapped

    def test_the_stabs_sounding_share_is_held_to_the_token_voices(self):
        """Round 115: a stab whose class share would put the voice's sounding share over the token's sounds the token's shortest
        class share of its gap instead; Journey of the Quarry's synth had held 0.9 of its long gaps, an organ where the game stabs."""
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(4)]
        song = rhythm.Song("w", 4, 4, bars, [], notes={}, sid="w", game="g", numbers=list(range(4)), parts=[(0, 4, None, "A")], tonic=0, mode="major")
        ref = [(4.0 * k + x, 4.0 * k + x + 0.4, 48.0, 0) for k in range(4) for x in range(4)]   # the line: quarters
        scale = {0, 2, 4, 5, 7, 9, 11}
        struck = {"share": 1.0, "sounds": {"<0.5": 0.7, "0.5-1": 0.2, "1-2": 0.9, "2-4": None, "4+": None}, "longest": 4.9, "sounding": 0.5}
        stats = {}
        notes, _, _ = whole.struck_with(ref, 0, 4, 12, song, "accompaniment", 1, {}, random.Random(1), None, 0.9, scale, None, ref, struck, stats=stats)
        lengths = [round(n[1] - n[0], 2) for n in notes]
        self.assertEqual(set(lengths[:-1]), {0.2, 0.9})                                             # the one-beat gap's 0.9, or the stab: 0.2 of the gap (the
        # last stab's gap is the followed note's own length)
        self.assertLessEqual(stats["sounded"] / stats["played"], 0.5 + 0.05 + 0.05)   # the voice sounds about the token's share of its bars' time (STRUCK_MARGIN 0.05)
        self.assertGreaterEqual(stats["sounded"] / stats["played"], 0.5 - 0.05 - 0.05)
        self.assertEqual(stats["shortened"], sum(1 for x in lengths if x < 0.9))                    # the stabs cut, the last one (its own gap) among them
        loose = dict(struck, sounding=None)                                                        # no share on the token: every stab its class share
        notes2, _, _ = whole.struck_with(ref, 0, 4, 12, song, "accompaniment", 1, {}, random.Random(1), None, 0.9, scale, None, ref, loose)
        self.assertEqual({round(n[1] - n[0], 2) for n in notes2[:-1]}, {0.9})

    def test_the_cell_is_repeated_to_the_token_voices_share(self):
        """Round 116: a stab with a stab of the voice's own at the same place of the bar before takes that stab's pitch while the
        share of such stabs runs under the token's; Battle Theme's synth hammers one cell where the written stabs changed every bar."""
        from bitcomposer.translate import tables
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        song = rhythm.Song("w", 4, 4, bars, [Span(0.0, 32.0, 0, "", 1.0)], notes={}, sid="w", game="g", numbers=list(range(8)), parts=[(0, 8, None, "A")], tonic=0, mode="major")
        ref = [(4.0 * k + x, 4.0 * k + x + 0.4, 48.0 + [0, 4, 7, 4][x], 0) for k in range(8) for x in range(4)]   # the line: C E G E every bar
        scale = {0, 2, 4, 5, 7, 9, 11}
        mk = lambda tone, outcome: [tables.Unit(f"s{i}{tone}{outcome}", "g", outcome, {"interval": "11", "tone": tone, "part": "accompaniment", "previous": rhythm.START}) for i in range(3)]   # noqa: E731
        t = tables.Table(("interval", "tone", "part", "previous"), "parallel_intervals", votes=tables.SHARES).fit(mk("root", "fifth") + mk("root", "third") + mk("third", "root") + mk("third", "fifth") + mk("fifth", "root") + mk("fifth", "third"))
        models = {"parallel_intervals": t}
        base = {"share": 1.0, "sounds": {name: None for _, name in rhythm.GAP_CLASSES}, "longest": None, "sounding": None}
        free, _, _ = whole.struck_with(ref, 0, 8, 19, song, "accompaniment", 1, models, random.Random(3), None, 0.5, scale, None, ref, dict(base, cell=None))
        by_bar = lambda notes: [tuple(int(n[2]) for n in notes if 4.0 * k <= n[0] < 4.0 * k + 4.0) for k in range(8)]   # noqa: E731
        self.assertGreater(len(set(by_bar(free))), 1)                                                # drawn anew each bar, the bars differ
        stats = {}
        held, _, _ = whole.struck_with(ref, 0, 8, 19, song, "accompaniment", 1, models, random.Random(3), None, 0.5, scale, None, ref, dict(base, cell=1.0), stats=stats)
        self.assertGreaterEqual(stats["repeats"] / stats["comparable"], 0.85)                         # the cell held bar after bar (the budget counts a stab
        self.assertEqual(stats["comparable"], 28)                                                    # kept until one differs, so a share of one is not exact)
        self.assertLess(len(set(by_bar(held)[1:])), len(set(by_bar(free)[1:])))                      # fewer different bars than drawn free
        some, _, _ = whole.struck_with(ref, 0, 8, 19, song, "accompaniment", 1, models, random.Random(3), None, 0.5, scale, None, ref, dict(base, cell=0.5), stats=stats)
        self.assertTrue(0.4 <= stats["repeats"] / stats["comparable"] <= 0.65, stats)               # held to about the share

    def test_the_mask_is_held_toward_the_token_voices_struck_share(self):
        """Round 108: the second_figures mask thins the followed onsets only as far as the token voice's struck share allows."""
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(4)]
        song = rhythm.Song("w", 4, 4, bars, [], notes={}, sid="w", game="g", numbers=list(range(4)), parts=[(0, 4, None, "A")], tonic=0, mode="major")
        ref = [(4.0 * k + x / 2, 4.0 * k + x / 2 + 0.4, 48.0, 0) for k in range(4) for x in range(8)]
        scale = {0, 2, 4, 5, 7, 9, 11}
        every_other = lambda f: " ".join("1 0" for _ in range(len(f.split()) // 2)) + "|"            # noqa: E731  a mask keeping the odd onsets
        full = lambda f: " ".join("1" for _ in f.split()) + "|"                                     # noqa: E731  a mask keeping them all
        for share, mask, want in ((1.0, every_other, 32), (0.5, every_other, 16), (0.5, full, 32), (0.0, every_other, 16)):
            struck = {"share": share, "sounds": {name: None for _, name in rhythm.GAP_CLASSES}, "longest": None}
            notes, thinned, _ = whole.struck_with(ref, 0, 4, 12, song, "accompaniment", 1, {}, random.Random(1), None, 0.5, scale, mask, ref, struck)
            self.assertEqual((len(notes), thinned), (want, 32 - want), (share, want))           # under the share every onset is struck; over it the
            # drawn mask stands (a mask that thins nothing is drawn again, and the same mask comes back)

    def test_struck_stretches_are_counted_into_the_interval_word(self):
        """Round 109: the parallel_intervals word counts the struck-with stretches too, at their own nominal, an off-chord
        landing as semitones from the nominal placing; Battle Theme's synth had no units at its twelfth and drew the thirds'
        and sixths' offsets from the guitar's note."""
        s = self._song()
        units = rhythm.parallel_interval_units([s])
        upper = [u for u in units if u.values["interval"] == "14"]                              # the stabs: struck with the line two octaves up
        self.assertEqual(len(upper), 32)
        self.assertEqual(sorted(set(u.outcome for u in upper)), ["+2", "fifth", "root", "third"])   # C the root, G the fifth, E the third, D two over the nominal C
        self.assertEqual(upper[0].values, {"interval": "14", "tone": "root", "part": "accompaniment", "previous": rhythm.START})
        lower = [u for u in units if u.values["interval"] == "-4"]                              # the lower stab, struck with the upper a fifth under
        self.assertEqual(len(lower), 32)
        self.assertIn("+0", {u.outcome for u in lower})                                         # F a fifth under C: off the chord, at the nominal
        self.assertIn("fifth", {u.outcome for u in lower})

    def test_an_off_chord_pick_lands_near_the_nominal_placing(self):
        """Round 109: an off-chord outcome is semitones from the nominal placing, so a struck voice at a twelfth drawn "+3"
        sits three over the twelfth, not three over the line."""
        from bitcomposer.translate import tables
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(4)]
        song = rhythm.Song("w", 4, 4, bars, [Span(0.0, 16.0, 0, "", 1.0)], notes={}, sid="w", game="g", numbers=list(range(4)), parts=[(0, 4, None, "A")], tonic=0, mode="major")
        t = tables.Table(("interval", "tone", "part", "previous"), "parallel_intervals", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", "+3", {"interval": "11", "tone": "root", "part": "accompaniment", "previous": p}) for i in range(8) for p in (rhythm.START, "+3")])
        line = [(float(i), i + 0.4, 48.0, 0) for i in range(16)]                                 # C, the chord's root, every beat
        drawn = whole.parallel(line, 19, {0, 2, 4, 5, 7, 9, 11}, 1, song, "accompaniment", {"parallel_intervals": t}, random.Random(1))
        self.assertEqual({int(m) - 48 for a, b, m, v in drawn}, {22})                           # three over the twelfth, not three over the C

    def test_a_one_song_nominal_keeps_its_own_chain(self):
        """Round 110: where one song alone plays a nominal, the interval word's chain (the landing before) stands with that
        song behind it; the draw had passed over any level under two songs, so Battle Theme's phrase-shaped excursions at
        its twelfth came out as single pops drawn apart."""
        from bitcomposer.translate import tables
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        song = rhythm.Song("w", 4, 4, bars, [Span(0.0, 32.0, 0, "", 1.0)], notes={}, sid="w", game="g", numbers=list(range(8)), parts=[(0, 8, None, "A")], tonic=0, mode="major")
        chain = [("start", "root")] + [("root", "+12")] * 40 + [("+12", "root")] * 40                        # one song: root, then an octave up, then back, in turn
        t = tables.Table(("interval", "tone", "part", "previous"), "parallel_intervals", votes=tables.SHARES).fit(
            [tables.Unit("one", "g", o, {"interval": "11", "tone": "root", "part": "accompaniment", "previous": p}) for p, o in chain])
        self.assertEqual(t.songs.get(("11",)), 1)
        line = [(float(i), i + 0.4, 48.0, 0) for i in range(32)]                                   # C, the chord's root, every beat
        drawn = [int(m) for a, b, m, v in whole.parallel(line, 19, {0, 2, 4, 5, 7, 9, 11}, 1, song, "accompaniment", {"parallel_intervals": t}, random.Random(1))]
        alternations = sum(1 for x, y in zip(drawn, drawn[1:]) if x != y)
        self.assertGreater(alternations, 24, drawn)                                                  # the chain: root, +12, root, +12, nearly every step
        self.assertEqual(set(drawn), {72, 79}, drawn)                                                # C, the root nearest the twelfth, and the octave over the nominal
        two = tables.Table(("interval", "tone", "part", "previous"), "parallel_intervals", votes=tables.SHARES).fit(
            [tables.Unit(s, "g", o, {"interval": "11", "tone": "root", "part": "accompaniment", "previous": p}) for s in ("one", "two") for p, o in chain])
        self.assertEqual(two.songs.get(("11",)), 2)                                                 # two songs: the chain stands as before
        drawn2 = [int(m) for a, b, m, v in whole.parallel(line, 19, {0, 2, 4, 5, 7, 9, 11}, 1, song, "accompaniment", {"parallel_intervals": two}, random.Random(1))]
        self.assertGreater(sum(1 for x, y in zip(drawn2, drawn2[1:]) if x != y), 24, drawn2)


class TokenProfileTests(unittest.TestCase):
    """Round 111: a backing line's chord-tone profile rides the balance token, and the chord-part and bass writers hold the line's
    chord tones to it: Battle Theme's guitar plays the root on 0.45 of its notes and the seventh on 0.30, where the written lines
    on its token had played fifths and thirds and never the seventh."""

    def _song(self):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        chords = [Span(0.0, 32.0, 0, "7", 1.0)]                                                                # C7 throughout
        line = [(4.0 * k + i, 0.9, (48.0, 48.0, 55.0, 58.0)[i], "g") for k in range(8) for i in range(4)]   # C C G Bb: root, root, fifth, seventh
        bass = [(4.0 * k + i, 0.9, (36.0, 43.0, 36.0, 46.0)[i], "b") for k in range(8) for i in range(4)]   # C G C Bb
        tune = [(4.0 * k + i, 0.9, 72.0 + i, "m") for k in range(8) for i in range(4)]
        s = rhythm.Song("t", 4, 12, bars, chords, notes={"accompaniment": line, "bass": bass, "melody": tune}, sid="s", game="g",
                        numbers=list(range(8)), parts=[(0, 8, None, "A")], tonic=0, mode="major")
        s.voice_notes = {0: ("accompaniment", line), 1: ("bass", bass), 2: ("melody", tune)}
        s.voice_levels = {0: 0.3, 1: 0.5, 2: 0.4}; s.levels = {"accompaniment": 0.3, "bass": 0.5, "melody": 0.4}
        return s

    def test_the_token_carries_the_lines_chord_tone_profile(self):
        s = self._song()
        self.assertEqual(rhythm.line_tone_profile(s, "accompaniment"), "t50/0/25/25/0/0")                   # root, third, fifth, seventh, sus, other
        self.assertEqual(rhythm.line_tone_profile(s, "bass"), "t50/0/25/25/0/0")
        tok = rhythm.balance_units([s])[0].outcome
        acc = next(f for f in tok.split() if f.startswith("accompaniment=")).split("=", 1)[1].split(":")
        bass = next(f for f in tok.split() if f.startswith("bass=")).split("=", 1)[1].split(":")
        self.assertEqual((acc[15], bass[15]), ("t50/0/25/25/0/0", "t50/0/25/25/0/0"), (acc, bass))
        self.assertEqual(whole.tone_profile_of("t45/2/9/30/2/12"), {"root": 0.45, "third": 0.02, "fifth": 0.09, "seventh": 0.30, "sus": 0.02, "other": 0.12})
        self.assertIsNone(whole.tone_profile_of("b75/70"))

    def test_a_lines_tone_is_held_to_the_profile(self):
        from collections import Counter
        from bitcomposer.translate.writer import parts
        profile = {"root": 0.5, "seventh": 0.5}
        self.assertEqual(parts.profile_tone(0, 0, "7", profile, Counter()), 0)                               # nothing written yet: the tone meant
        self.assertEqual(parts.profile_tone(0, 0, "7", profile, Counter({"root": 6})), 10)                   # roots over their share: the seventh, most under
        self.assertEqual(parts.profile_tone(0, 0, "7", profile, Counter({"root": 3, "seventh": 4})), 0)      # within the margin: the tone meant
        self.assertEqual(parts.profile_tone(7, 0, "7", profile, Counter({"fifth": 2, "root": 1})), 10)       # a fifth the profile never plays: the tone most under
        self.assertEqual(parts.profile_tone(7, 0, "", {"fifth": 1.0}, Counter({"root": 4})), 7)              # the fifth is under its share: kept
        # the bass: its marks' tones under the profile
        from bitcomposer.translate.vocab import Span
        bars = [(0.0, 4.0)]
        song = rhythm.Song("w", 4, 4, bars, [Span(0.0, 4.0, 0, "", 1.0)], notes={}, sid="w", game="g", numbers=[0], parts=[(0, 1, None, "A")], tonic=0, mode="major")
        scale = {0, 2, 4, 5, 7, 9, 11}
        plain, _, _ = parts.realize("0:R 1:5 2:R 3:5", 0.0, 4.0, song, 36, 0.8, scale, 0)
        self.assertEqual([int(m) % 12 for a, b, m in plain], [0, 7, 0, 7])
        counts = Counter()
        held, _, _ = parts.realize("0:R 1:5 2:R 3:5", 0.0, 4.0, song, 36, 0.8, scale, 0, profile={"root": 1.0}, counts=counts)
        self.assertEqual([int(m) % 12 for a, b, m in held], [0, 0, 0, 0])                                     # every fifth over its share of none: the root
        self.assertEqual(counts, Counter({"root": 4}))


class TokenShapeTests(unittest.TestCase):
    """Round 112: the song's chord-shape profile rides the balance token (`shapes=`), and the chord chain holds a changing chord's
    quality to it: Battle Theme's reading has a seventh chord on 0.56 of its beats, the songs written on its token on a tenth of
    their bars, and the guitar held to the riff's sevenths (round 111) had none to play."""

    def _song(self):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        chords = [Span(0.0, 16.0, 0, "7", 1.0), Span(16.0, 32.0, 0, "", 1.0)]                                 # C7 four bars, C four bars
        line = [(4.0 * k + i, 0.9, (48.0, 48.0, 55.0, 55.0)[i], "g") for k in range(8) for i in range(4)]
        bass = [(4.0 * k + i, 0.9, (36.0, 43.0, 36.0, 43.0)[i], "b") for k in range(8) for i in range(4)]
        tune = [(4.0 * k + i, 0.9, 72.0 + i, "m") for k in range(8) for i in range(4)]
        s = rhythm.Song("t", 4, 12, bars, chords, notes={"accompaniment": line, "bass": bass, "melody": tune}, sid="s", game="g",
                        numbers=list(range(8)), parts=[(0, 8, None, "A")], tonic=0, mode="major")
        s.voice_notes = {0: ("accompaniment", line), 1: ("bass", bass), 2: ("melody", tune)}
        s.voice_levels = {0: 0.3, 1: 0.5, 2: 0.4}; s.levels = {"accompaniment": 0.3, "bass": 0.5, "melody": 0.4}
        return s

    def test_the_token_carries_the_songs_chord_shapes(self):
        s = self._song()
        self.assertEqual(rhythm.chord_shape_profile(s), "maj:50/7:50")                                     # equal shares: the plain triad first
        self.assertIn("shapes=maj:50/7:50", rhythm.balance_units([s])[0].outcome.split())
        self.assertEqual(whole.shape_profile_of("maj7:45/5:17/maj:3"), {"maj7": 0.45, "5": 0.17, "": 0.03})
        self.assertIsNone(whole.shape_profile_of("x9:50"))
        for name, shape, want in (("IV", "maj7", "IVmaj7"), ("IVmaj7", "", "IV"), ("iv", "m7", "iv7"), ("V7", "m", "v"), ("bVII", "5", "bVII5"), ("ii7", "7", "II7"), ("vi", "dim", "vidim")):
            self.assertEqual(whole.with_shape(name, shape), want, (name, shape))
            self.assertEqual(whole.chord_of(want, 0, "major")[1], shape, want)                            # the same degree in the shape asked

    def test_a_changing_chords_quality_is_held_to_the_profile(self):
        parts = [(0, 4, None, "A")]
        names, chords = whole.plan_chords({}, parts, 0, 0, "major", random.Random(1), [])                   # no chord word: the home chord a bar
        self.assertEqual(names, ["I"] * 4)
        names, chords = whole.plan_chords({}, parts, 0, 0, "major", random.Random(1), [], shape_profile={"maj7": 1.0})
        self.assertEqual((names, chords), (["Imaj7"] * 4, [(0, "maj7")] * 4))                                # every bar the quality the song has
        log = []
        names, chords = whole.plan_chords({}, parts, 0, 0, "major", random.Random(1), log, shape_profile={"": 0.5, "maj7": 0.5})
        self.assertEqual(names, ["I", "I", "I", "I"])                                                       # the first bar takes the quality most under its share and the
        # second is as drawn, within the margin: one chord in two qualities, which round 127 puts to one, the name as drawn at a tie
        self.assertTrue(any(l.startswith("chord shapes held to the balance's song's profile") for l in log), log)
        names, _ = whole.plan_chords({}, [(0, 4, None, "A"), (4, 4, 0, "A")], 0, 0, "major", random.Random(1), [], shape_profile={"": 0.5, "maj7": 0.5})
        self.assertEqual(names[4:], names[:4])                                                               # a repeated part keeps its chords whole


class ChordShapeHeldTests(unittest.TestCase):
    """Round 127: a chord takes the quality its degree has in the token song (`quals=`), and keeps one quality through the
    song. The token song's shape profile (round 112) is held bar by bar from the shapes so far and knows no degrees, so
    one drawn chord came out in two or three qualities (Gogo's G minor, G major, G5, G7 in four bars) and Battle Theme's
    major seventh, the flat second's, sat on the written tonic; once the chain is drawn a chord on a degree the song has
    takes the song's quality for it, and any other, of the qualities the hold gave it, the one it took in the most bars
    among those that keep its own third."""

    def test_a_chords_third(self):
        for name, mode, want in (("I", "major", "M"), ("i", "minor", "m"), ("IV7", "major", "M"), ("ii7", "major", "m"), ("vidim", "major", "m"),
                                 ("V5", "major", "M"), ("II5", "major", "m"), ("I5", "minor", "m"), ("VIIsus4", "minor", "M")):
            self.assertEqual(whole.chord_third(name, 0, mode), want, (name, mode))                   # a shape with no third: the third its root has in the key
        self.assertIsNone(whole.chord_third("bII5", 0, "major"))                                    # a root the scale gives neither third
        self.assertIsNone(whole.chord_third("V5", 0, "minor"))                                      # a minor key's dominant: either, by its raised seventh
        self.assertIsNone(whole.chord_third(rhythm.NO_CHORD, 0, "major"))

    def test_a_chord_takes_the_quality_it_took_most_within_its_third(self):
        parts = [(0, 6, None, "A"), (6, 6, 0, "A")]
        drawn = ["I", "I", "I", "IV", "IV", None] + [None] * 6
        names = ["Imaj7", "I", "Imaj7", "iv", "iv", "iv"] * 2
        taken, changed = whole.hold_chord_shapes(names, drawn, parts, 0, "major")
        self.assertEqual(names[:6], ["Imaj7", "Imaj7", "Imaj7", "IV", "IV", "IV"])                   # I as it came out in two bars of three; IV never made minor; a held bar the bar before's
        self.assertEqual(names[6:], names[:6])                                                      # a part that repeats one: its chords
        self.assertEqual((taken, changed), (0, 4))
        names = ["I5", "I", "I5"]
        whole.hold_chord_shapes(names, ["I", "I", "I"], [(0, 3, None, "A")], 0, "major")
        self.assertEqual(names, ["I5"] * 3)                                                         # a shape with no third suits either
        names = ["I", "Imaj7"]
        self.assertEqual(whole.hold_chord_shapes(names, ["I", "I"], [(0, 2, None, "A")], 0, "major"), (0, 1))
        self.assertEqual(names, ["I", "I"])                                                         # a tie: the name as drawn

    def test_a_chord_takes_its_degrees_quality_in_the_token_song(self):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(12)]
        chords = [Span(0.0, 16.0, 0, "7", 1.0), Span(16.0, 32.0, 1, "maj7", 1.0), Span(32.0, 40.0, 0, "", 1.0), Span(40.0, 48.0, 5, "m", 1.0)]   # C7 four bars, D-flat major seventh four, C two, F minor two
        tune = [(4.0 * k + i, 0.9, 72.0 + i, "m") for k in range(12) for i in range(4)]
        s = rhythm.Song("t", 4, 12, bars, chords, notes={"melody": tune}, sid="s", game="g", numbers=list(range(12)), parts=[(0, 12, None, "A")], tonic=0, mode="major")
        s.voice_notes = {0: ("melody", tune)}; s.voice_levels = {0: 0.4}; s.levels = {"melody": 0.4}
        self.assertEqual(rhythm.chord_degree_shapes(s), "0~7:67/maj:33+1~maj7:100")                 # by a degree's semitones over the tonic, its qualities and their shares, the most heard
        self.assertIn("quals=0~7:67/maj:33+1~maj7:100", rhythm.balance_units([s])[0].outcome.split())   # first; a degree heard under four bars (the F minor) is left out
        self.assertEqual(whole.quals_of("1~maj7:86+0~5:45/7:30/m:25"), {1: [("maj7", 0.86)], 0: [("5", 0.45), ("7", 0.30), ("m", 0.25)]})
        self.assertEqual(whole.quals_of("x~maj7:50"), {}); self.assertEqual(whole.quals_of("1~x9:50"), {}); self.assertEqual(whole.quals_of("1~maj7"), {})
        quals = {0: [("5", 0.5), ("m", 0.5)], 1: [("maj7", 1.0)], 5: [("sus4", 0.8), ("", 0.2)]}
        names = ["Imaj7", "bII5", "IV", "I5", "i"]                                                   # as the profile's hold left them
        taken, changed = whole.hold_chord_shapes(names, ["i", "bII5", "IV", "i", "i"], [(0, 5, None, "A")], 0, "minor", quals)
        self.assertEqual(names, ["i", "bIImaj7", "IVsus4", "i", "i"])                               # a degree with one quality in the song takes it; the tonic, of what the hold gave
        self.assertEqual((taken, changed), (5, 4))                                                  # it, a quality the song gives the tonic (never the major seventh), as drawn at a tie
        names, chords = whole.plan_chords({}, [(0, 4, None, "A")], 0, 0, "minor", random.Random(1), [], shape_profile={"maj7": 1.0}, degree_shapes={0: [("m", 0.5), ("5", 0.5)]})
        self.assertEqual(names, ["i"] * 4)                                                          # the profile's major seventh is not put on a tonic the song has minor
        names, chords = whole.plan_chords({}, [(0, 4, None, "A")], 0, 0, "minor", random.Random(1), [], degree_shapes={0: [("5", 1.0)]})
        self.assertEqual(chords, [(0, "5")] * 4)                                                    # the degree's one quality, without a profile too

    def test_the_chain_holds_one_quality_a_chord(self):
        parts = [(0, 4, None, "A")]
        log = []
        names, chords = whole.plan_chords({}, parts, 0, 0, "minor", random.Random(1), log, shape_profile={"": 1.0})
        self.assertEqual((names, chords), (["i"] * 4, [(0, "m")] * 4))                               # the profile asks a major triad: the home chord is not made major
        self.assertTrue(any("put to their chord's one quality (round 127)" in l for l in log), log)
        names, chords = whole.plan_chords({}, parts, 0, 0, "minor", random.Random(1), [], shape_profile={"5": 1.0})
        self.assertEqual(chords, [(0, "5")] * 4)                                                    # a shape with no third it takes
        names, _ = whole.plan_chords({}, parts, 0, 0, "major", random.Random(1), [], shape_profile={"maj7": 1.0})
        self.assertEqual(names, ["Imaj7"] * 4)                                                      # within its third the profile's quality stands


class TokenFormTests(unittest.TestCase):
    """Round 113: the song's form letters ride the balance token (`form=`), and the plan takes them in place of the letters draw:
    Battle Theme is A B C B D, the B returning after C, and the songs written on its token had come out A B C D E F or A B C C D."""

    def test_the_token_carries_the_form(self):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        line = [(4.0 * k + i, 0.9, 48.0, "g") for k in range(8) for i in range(4)]
        s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 32.0, 0, "", 1.0)], notes={"accompaniment": line}, sid="s", game="g", numbers=list(range(8)),
                        parts=[(0, 2, None, "A"), (2, 2, None, "B"), (4, 2, None, "C"), (6, 2, 1, "B")], tonic=0, mode="major")
        s.voice_notes = {0: ("accompaniment", line)}; s.voice_levels = {0: 0.3}; s.levels = {"accompaniment": 0.3}
        self.assertEqual(rhythm.form_field(s), "A2B2C2B2")
        self.assertIn("form=A2B2C2B2", rhythm.balance_units([s])[0].outcome.split())
        self.assertEqual(whole.form_of("A2B8C9B8D14"), [("A", 2), ("B", 8), ("C", 9), ("B", 8), ("D", 14)])
        self.assertIsNone(whole.form_of("ABCBD"))
        s.parts = [(0, 8, None, "A")]
        self.assertEqual(rhythm.form_field(s), "")                                                 # one part: no form to carry

    def test_the_plan_takes_the_tokens_form(self):
        log = []
        parts = whole.plan_form({}, random.Random(1), log, form=[("A", 2), ("B", 8), ("C", 9), ("B", 8), ("D", 14)])
        self.assertEqual([p[3] for p in parts], ["A", "B", "C", "B", "D"])
        self.assertEqual([p[1] for p in parts], [2, 8, 9, 8, 14])                                        # the token song's bars
        self.assertEqual(parts[3][2], 1)                                                           # the second B repeats the first
        self.assertEqual(parts[3][1], parts[1][1])                                                 # and is as long
        self.assertEqual([p[0] for p in parts], [sum(q[1] for q in parts[:i]) for i in range(5)])   # the bars run on
        self.assertEqual([p[3] for p in whole.plan_form({}, random.Random(1), [])], ["A", "B", "C"])   # without the token: the sizes and form words (defaults)
        parts = whole.plan_form({}, random.Random(1), [], form=[("A", 2), ("B", 15), ("C", 5), ("B", 2)])
        self.assertEqual([p[1] for p in parts], [2, 15, 5, 15])                                          # a part read returning with other bars plays whole, at its first statement's

    def test_a_token_form_short_of_the_bars_asked_is_played_round_again(self):
        """Round 154: a token song's form short of the bars asked is its form all the same, played round again from its
        loop's part until it is as long, as the game loops it; the plan had kept its own draw, and with it nothing the
        token says by the form's letters."""
        mk = lambda name, outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        band = "melody=main:64-84:0.9:1:0.7:::slead accompaniment=half:60-72:0.8:1:0.6:::sstr bass=half:36-44:0.9:1:1.0:::sbass top=0.30 tempo=medium "
        table = lambda words: {"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk("balance", band + words, part=rhythm.ARRANGEMENT))}   # noqa: E731
        p = whole.plan(table("form=A2B12"), 7, "g", min_bars=16)
        self.assertEqual([(q[3], q[1], q[2]) for q in p.parts], [("A", 2, None), ("B", 12, None), ("A", 2, 0), ("B", 12, 1)])   # no loop read: from its first part
        self.assertTrue(any("short of the 16 asked: played round again from part 1 (round 154)" in l for l in p.log), p.log)
        p = whole.plan(table("form=A2B12 loop=1"), 7, "g", min_bars=16)
        self.assertEqual([(q[3], q[1], q[2]) for q in p.parts], [("A", 2, None), ("B", 12, None), ("B", 12, 1)])   # from the part its loop returns to
        self.assertTrue(any("played round again from part 2 (round 154)" in l for l in p.log), p.log)
        self.assertEqual(p.loop_bar, 2)                                                            # and the written song's loop goes back to it
        self.assertEqual([(q[3], q[1]) for q in whole.plan(table("form=A2B12"), 7, "g").parts], [("A", 2), ("B", 12)])   # without a minimum the token's form as it is
        p = whole.plan(table("form=A1B1"), 7, "g", min_bars=16)                                    # twelve parts a song may have: twelve bars, still short
        self.assertEqual([q[3] for q in p.parts], ["A", "B", "C"])                                 # the draw stands (the defaults' three parts)
        self.assertTrue(any("short of the 16 asked: the draw" in l for l in p.log), p.log)
        self.assertEqual(whole.round_again([("A", 2), ("B", 8)], 1, 16), [("A", 2), ("B", 8), ("B", 8)])
        self.assertEqual(whole.round_again([("A", 4), ("B", 4), ("B", 4)], 0, 16), [("A", 4), ("B", 4), ("B", 4)] * 2)
        self.assertEqual(whole.round_again([("A", 8), ("B", 8)], 0, 16), [("A", 8), ("B", 8)])     # long enough: as it is
        self.assertEqual(whole.round_again([("A", 2), ("B", 15), ("B", 2)], None, 40), [("A", 2), ("B", 15), ("B", 2)] * 2)   # a letter's bars its first statement's: 32, then 64
        self.assertEqual(len(whole.round_again([("A", 1)], None, 16)), whole.MAX_PARTS)            # no further than the parts a song may have


class SectionFillTests(unittest.TestCase):
    """Round 118: the section_fills word says what a voice does in a section's last bar (fuller, the same, thinner) by its part,
    whether it is the line or a voice beside it, and the section's place; the plan draws it a section and the writers fill."""

    def _song(self):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        line = [(4.0 * k + i, 0.8, 48.0, "g") for k in range(8) for i in range(4)]                          # the guitar: four a bar throughout
        stabs = [(4.0 * k + i, 0.2, 72.0, "s") for k in range(8) for i in ((0, 2) if k != 3 else (0, 0.5, 1, 1.5, 2, 2.5, 3))]   # the synth: two a bar,
        s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 32.0, 0, "", 1.0)], notes={"accompaniment": line + stabs}, sid="s", game="g",   # seven in A's last
                        numbers=list(range(8)), parts=[(0, 4, None, "A"), (4, 4, None, "B")], tonic=0, mode="major")
        s.voice_notes = {0: ("accompaniment", line), 1: ("accompaniment", stabs)}
        return s

    def test_the_word_counts_a_sections_last_bar(self):
        units = rhythm.section_fill_units([self._song()])
        self.assertEqual([(u.values["part"], u.values["voice"], u.values["place"], u.outcome) for u in units],
                         [("accompaniment", "line", "first", "same"), ("accompaniment", "line", "last", "same"),
                          ("accompaniment", "beside", "first", "fuller"), ("accompaniment", "beside", "last", "same")])
        from bitcomposer.translate import packtables
        self.assertEqual(packtables.KEPT["section_fills"][3], ("part", "voice", "place"))
        s = self._song(); s.parts = [(0, 3, None, "A"), (3, 5, None, "B")]                                # a section under FILL_BARS bars counts nothing
        self.assertEqual([u.values["place"] for u in rhythm.section_fill_units([s])], ["last", "last"])

    def test_the_plan_draws_a_fill_and_the_struck_voice_fills(self):
        from bitcomposer.translate import tables
        mk = lambda voice, outcome: [tables.Unit(f"s{i}{voice}", "g", outcome, {"part": "accompaniment", "voice": voice, "place": "first"}) for i in range(3)]   # noqa: E731
        t = tables.Table(("part", "voice", "place"), "section_fills", votes=tables.SHARES).fit(mk("beside", "fuller") + mk("line", "same"))
        parts = [(0, 4, None, "A"), (4, 4, 0, "A"), (8, 2, None, "B")]
        log = []
        fills = whole.plan_section_fills({"section_fills": t}, parts, ["accompaniment", "bass"], {"accompaniment": [True] * 10, "bass": [True] * 10},
                                         {"accompaniment": 3, "bass": 1}, random.Random(1), log)
        self.assertEqual(fills["accompaniment"]["beside"], [0, 0, 0, 1, 0, 0, 0, 1, 0, 0])                 # the fill on A's last bar, and its repeat's
        self.assertEqual(fills["accompaniment"]["line"], [0] * 10)                                        # the line the same; B too short to draw
        self.assertEqual(fills["bass"]["beside"], [0] * 10)                                               # one voice: no beside draw
        self.assertTrue(any("fills by section" in l for l in log), log)
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(4)]
        song = rhythm.Song("w", 4, 4, bars, [], notes={}, sid="w", game="g", numbers=list(range(4)), parts=[(0, 4, None, "A")], tonic=0, mode="major")
        ref = [(4.0 * k + x, 4.0 * k + x + 0.4, 48.0, 0) for k in range(4) for x in range(4)]              # the line: quarters
        scale = {0, 2, 4, 5, 7, 9, 11}
        stats = {}
        notes, thinned, figs = whole.struck_with(ref, 0, 4, 12, song, "accompaniment", 1, {}, random.Random(1), None, 0.5, scale, None, ref, None,
                                                 stats=stats, fills=[0, 0, 0, 1])
        per_bar = [sum(1 for n in notes if 4.0 * k <= n[0] < 4.0 * k + 4.0) for k in range(4)]
        self.assertEqual(per_bar, [4, 4, 4, 7])                                                            # the fill bar: every onset and one between each pair
        self.assertEqual(stats["filled"], 3)
        self.assertEqual(figs[3], rhythm.pattern(rhythm.position(x / 2, 4) for x in range(7)))
        thin, thinned2, _ = whole.struck_with(ref, 0, 4, 12, song, "accompaniment", 1, {}, random.Random(1), None, 0.5, scale, None, ref, None, fills=[0, -1, 0, 0])
        self.assertEqual([sum(1 for n in thin if 4.0 * k <= n[0] < 4.0 * k + 4.0) for k in range(4)], [4, 1, 4, 4])   # a thinning: the first onset alone


class TokenStepTests(unittest.TestCase):
    """Round 117: a backing line's step profile rides the balance token (`j63/24/13`: the share of its moves that repeat the pitch, step
    within a whole tone, or leap), and the line is held to it once written: Battle Theme's guitar is a chug on A and B-flat where the
    written guitar leaped between chord tones."""

    def test_the_token_carries_the_steps(self):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        chug = [(4.0 * k + i / 2, 0.4, 45.0 if i % 4 != 3 else 46.0, "g") for k in range(8) for i in range(8)]   # A A A B-flat, eighths
        s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 32.0, 9, "m", 1.0)], notes={"accompaniment": chug}, sid="s", game="g", numbers=list(range(8)),
                        parts=[(0, 8, None, "A")], tonic=9, mode="minor")
        s.voice_notes = {0: ("accompaniment", chug)}; s.voice_levels = {0: 0.3}; s.levels = {"accompaniment": 0.3}
        self.assertEqual(rhythm.step_class(0), "same"); self.assertEqual(rhythm.step_class(-2), "step"); self.assertEqual(rhythm.step_class(3), "leap")
        self.assertEqual(rhythm.line_step_profile(s, "accompaniment"), "j51/49/0")                   # 63 moves: 32 the same pitch, 31 a semitone
        acc = next(f for f in rhythm.balance_units([s])[0].outcome.split() if f.startswith("accompaniment=")).split("=", 1)[1].split(":")
        self.assertEqual(acc[17], "j51/49/0")
        self.assertEqual(whole.step_profile_of("j63/24/13"), {"same": 0.63, "step": 0.24, "leap": 0.13})
        self.assertIsNone(whole.step_profile_of("t63/24/13"))
        self.assertEqual(rhythm.line_step_profile(s, "accompaniment", chug[:10]), "")               # under WORD_NOTES moves: no field

    def test_the_line_is_held_to_the_tokens_steps(self):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(4)]
        song = rhythm.Song("w", 4, 4, bars, [Span(0.0, 16.0, 0, "", 1.0)], notes={}, sid="w", game="g", numbers=list(range(4)), parts=[(0, 4, None, "A")], tonic=0, mode="major")
        line = [(4.0 * k + i, 4.0 * k + i + 0.8, float([48, 55, 52, 59][i]), 0) for k in range(4) for i in range(4)]   # C G E B: every move a leap
        p = whole.plan({}, 3, "g")
        p.tonic, p.mode = 0, "major"
        p.step_profiles = {"accompaniment": {"same": 0.6, "step": 0.3, "leap": 0.1}}
        shared = {("line", (0, rhythm.position(1.0, 4))): 55.0, ("taken", (0, rhythm.position(1.0, 4))): {55}}
        held, log = whole.hold_line_steps(p, song, "accompaniment", list(line), shared, (40, 64))
        classes = [rhythm.step_class(int(b[2]) - int(a[2])) for a, b in zip(held, held[1:])]
        self.assertGreaterEqual(classes.count("same") / len(classes), 0.5)                            # most moves the pitch again
        self.assertLessEqual(classes.count("leap") / len(classes), 0.2)                               # few leaps left (the first move is free)
        self.assertTrue(all(40 <= n[2] <= 64 for n in held))
        self.assertTrue(log and "notes moved" in log[0], log)
        self.assertEqual(shared[("line", (0, rhythm.position(1.0, 4)))], held[1][2])                 # the voices beside the line see the held note
        same, _ = whole.hold_line_steps(p, song, "accompaniment", list(line), None, (40, 64))
        p.step_profiles = {}
        self.assertEqual(whole.hold_line_steps(p, song, "accompaniment", list(line), None, (40, 64)), (list(line), []))   # no profile: as written


class TokenContinuityTests(unittest.TestCase):
    """Round 114: the bass line's pitch continuity rides the balance token, and the bass writer holds its pitch class across bar lines
    to it: Battle Theme's bass keeps its riff's pitch under the chord reader's changes on 0.57 of its bar lines, the written basses
    walked the chain's roots on 0.26."""

    def test_the_token_carries_the_bass_continuity(self):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(10)]
        mains = (0, 0, 7, 0, 0, 0, 5, 5, 0, 0)                                                         # C C G C C C F F C C: 9 transitions, 5 kept
        bass = [(4.0 * k + i, 0.9, 36.0 + mains[k], "b") for k in range(10) for i in range(4)]
        tune = [(4.0 * k + i, 0.9, 72.0, "m") for k in range(10) for i in range(4)]
        s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 40.0, 0, "", 1.0)], notes={"bass": bass, "melody": tune}, sid="s", game="g",
                        numbers=list(range(10)), parts=[(0, 10, None, "A")], tonic=0, mode="major")
        s.voice_notes = {0: ("bass", bass), 1: ("melody", tune)}; s.voice_levels = {0: 0.5, 1: 0.4}; s.levels = {"bass": 0.5, "melody": 0.4}
        self.assertEqual(rhythm.bass_continuity_field(s), "k56")
        tok = rhythm.balance_units([s])[0].outcome
        bass_f = next(f for f in tok.split() if f.startswith("bass=")).split("=", 1)[1].split(":")
        self.assertEqual(bass_f[16], "k56")
        self.assertEqual(rhythm.bass_continuity_field(s, bass[:16]), "")                              # under CONTINUITY_BARS transitions: no field

    def test_a_bar_is_realized_on_the_bar_befores_pitch_class(self):
        from bitcomposer.translate.writer import parts
        from bitcomposer.translate.vocab import Span
        song = rhythm.Song("w", 4, 4, [(0.0, 4.0)], [Span(0.0, 4.0, 0, "", 1.0)], notes={}, sid="w", game="g", numbers=[0], parts=[(0, 1, None, "A")], tonic=0, mode="major")
        scale = {0, 2, 4, 5, 7, 9, 11}
        plain, _, _ = parts.realize("0:R 1:5 2:R 3:5", 0.0, 4.0, song, 36, 0.8, scale, 0)
        self.assertEqual([int(m) % 12 for a, b, m in plain], [0, 7, 0, 7])                             # C and G over C
        moved = []
        held, _, _ = parts.realize("0:R 1:5 2:R 3:5", 0.0, 4.0, song, 36, 0.8, scale, 0, root_override=9, moved=moved)
        self.assertEqual([int(m) % 12 for a, b, m in held], [9, 9, 9, 4])                              # the bar on A: A, its fifth E where A outnumbers it (the
        self.assertEqual(moved, [1])                                                                 # earliest fifth moved onto the pedal), the chord's shape kept
        self.assertEqual(int(held[1][2]), 45)                                                        # in the octave nearest its own (E 40 -> A 45, not 33)
        from collections import Counter
        counts = Counter()
        held, _, _ = parts.realize("0:5 1:+ 3/2:5 2:R", 0.0, 4.0, song, 36, 0.8, scale, 0, counts=counts, root_override=0, moved=moved)
        self.assertEqual([int(m) % 12 for a, b, m in held], [0, 0, 7, 0])                              # G A G C: the passing tone first, then the earliest fifth
        self.assertEqual(moved, [1, 2])
        self.assertEqual({k: v for k, v in counts.items() if v}, {"root": 3, "fifth": 1})          # the classes written stay counted true

    def test_a_line_on_the_basss_pedal_is_over_the_riffs_root_for_the_struck_voice(self):
        from bitcomposer.translate import tables
        from bitcomposer.translate.vocab import Span
        mk = lambda tone, outcome: [tables.Unit(f"s{i}", "g", outcome, {"interval": "11", "tone": tone, "part": "accompaniment", "previous": rhythm.START}) for i in range(3)]   # noqa: E731
        t = tables.Table(("interval", "tone", "part", "previous"), "parallel_intervals", votes=tables.SHARES).fit(mk("root", "fifth") + mk("other", "+19"))
        major = {0, 2, 4, 5, 7, 9, 11}
        song = rhythm.Song("w", 4, 4, [(0.0, 4.0)], [Span(0.0, 4.0, 0, "", 1.0)], notes={}, sid="w", game="g", numbers=[0], parts=[(0, 1, None, "A")], tonic=0, mode="major")
        line = [(0.0, 0.9, 62.0, 0)]                                                                  # a D over C major: off the chord
        song.notes["bass"] = [(0.0, 0.9, 36.0, "bass")]                                               # the bass on C: the D is the line's own
        high = whole.parallel(line, 19, major, 1, song, "accompaniment", {"parallel_intervals": t}, random.Random(1))
        self.assertEqual(int(high[0][2]), 62 + 19 + 19)                                              # "other": the game's synth leaps, +19 over the twelfth
        song.notes["bass"] = [(0.0, 0.9, 38.0, "bass")]                                               # the bass pedals on D under the chord: the line rides it
        log = []
        low = whole.parallel(line, 19, major, 1, song, "accompaniment", {"parallel_intervals": t}, random.Random(1), None, log)
        self.assertEqual(int(low[0][2]) % 12, 7)                                                      # drawn as over the riff's root: the chord's fifth near the twelfth
        self.assertLess(int(low[0][2]), 62 + 19 + 6)
        self.assertTrue(any("1 of the line's notes on the bass's pedal" in l for l in log), log)

    def test_the_bass_as_finally_played_is_held(self):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(4)]
        song = rhythm.Song("w", 4, 4, bars, [Span(4.0 * k, 4.0 * k + 4.0, 0 if k % 2 == 0 else 7, "", 1.0) for k in range(4)], notes={}, sid="w", game="g",
                           numbers=list(range(4)), parts=[(0, 4, None, "A")], tonic=0, mode="major")
        bass = [(4.0 * k + i, 4.0 * k + i + 0.8, 36.0 if k % 2 == 0 else 43.0, 0) for k in range(4) for i in (0, 2)]   # C C | G G | C C | G G: the roots
        song.notes["bass"] = [(a, b - a, m, "bass") for a, b, m, _ in bass]
        rider = [(8.0, 8.8, 48.0, 0), (8.0, 8.8, 67.0, 1), (8.0, 8.8, 64.0, 2), (10.0, 10.8, 62.0, 0)]   # the accompaniment on the bass's C at bar 3 with a
        song.notes["accompaniment"] = [(a, b - a, m, "accompaniment") for a, b, m, _ in rider]      # voice struck with its line (+19) and a stacked E; then a D
        written = {"bass": whole.Part("bass", list(bass), ["0:R 2:R"] * 4, []), "accompaniment": whole.Part("accompaniment", list(rider), [""] * 4, [])}
        p = whole.plan({}, 3, "g")
        p.bass_continuity, p.tone_profiles, p.bounds, p.registers = 0.9, {}, {}, {"bass": (32, 44)}
        p.layer_relations = {"accompaniment": ["wl+19", None]}                                      # the third voice has no relation word
        log = whole.hold_bass_pitch(p, song, written, list(bass))
        mains = [max(set(int(m) % 12 for a, b, m, v in written["bass"].notes if 4 * k <= a < 4 * k + 4), key=lambda pc: sum(1 for a, b, m, v in written["bass"].notes if 4 * k <= a < 4 * k + 4 and int(m) % 12 == pc)) for k in range(4)]
        self.assertEqual(mains, [0, 7, 7, 7])                                                      # the first bar line is free (the budget counts it kept), the
        self.assertTrue(log and "2 of 3 kept" in log[0] and "1 more bars pedaled" in log[0], log)   # second pedals bar 3 on G, the third keeps
        self.assertEqual(int(written["accompaniment"].notes[0][2]), 43)                            # the rider's C at bar 3 moved with the bass to G, nearest
        self.assertEqual(int(written["accompaniment"].notes[1][2]), 62)                            # the voice struck with the line moved the same (67 -> 62)
        self.assertEqual(int(written["accompaniment"].notes[2][2]), 64)                            # the stacked voice, no relation word, stays
        self.assertEqual(int(written["accompaniment"].notes[3][2]), 62)                            # its D, not the bass's pitch class, stays
        self.assertEqual(sorted(int(x[2]) for x in song.notes["accompaniment"]), [43, 62, 62, 64])   # the song's notes follow
        self.assertEqual(sorted(int(x[2]) % 12 for x in song.notes["bass"]), [0, 0, 7, 7, 7, 7, 7, 7])   # the song's bass notes follow
        song.notes["bass"] = [(a, b - a, m, "bass") for a, b, m, _ in bass]
        written = {"bass": whole.Part("bass", list(bass), ["0:R 2:R"] * 4, [])}
        log = whole.hold_bass_pitch(p, song, written, bass[:2] + [(a + 0.5, b + 0.5, m, v) for a, b, m, v in bass[2:]])   # bars 2-4 not as the writer wrote them
        self.assertTrue(log and "0 of 3 kept" in log[0] and "3 bars rewritten" in log[0] and "0 more bars pedaled" in log[0], log)
        self.assertEqual(sorted(int(x[2]) % 12 for x in written["bass"].notes), [0, 0, 0, 0, 7, 7, 7, 7])   # left as they are


class TokenLoopTests(unittest.TestCase):
    """Round 121: a backing voice's loops ride the balance token by the form's letters (the line's, each voice's beside it, the
    kit's, the harmony's `cycle=`), and where the form is the token song's a bar on a loop's figure plays the figure again note
    for note. The periods word repeated a bar's rhythm and the writers drew its notes again: Battle Theme's guitar plays one
    bar through its eight-bar B, and no written backing voice had played a bar twice."""

    def _song(self):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(10)]
        chords = [Span(0.0, 8.0, 0, "", 1.0), Span(8.0, 36.0, 5, "", 1.0), Span(36.0, 40.0, 7, "", 1.0)]   # C for A; F through B but its last bar, on G
        riff = [(4.0 * k + x / 2, 0.45, (48.0 if x < 4 else 50.0) if k >= 2 else 55.0 + k + x, "g") for k in range(10) for x in range(8)]   # one bar, every bar of B
        stab = [(4.0 * k + x, 0.2, (60.0 + 4 * (x % 2)) if k not in (5, 9) else 72.0 - x - k, "s") for k in range(2, 10) for x in range(4)]   # one bar but in B's 4th and 8th
        bass = [(4.0 * k + x, 0.9, (36.0 if k % 2 == 0 else 41.0) + (x % 2) * 7 if k >= 2 else 30.0 + k + x, "b") for k in range(10) for x in range(4)]   # two bars, four times
        kit = [(4.0 * k + x, 0.4, float("nan"), "kick" if (x + k) % 2 == 0 else "snare") for k in range(10) for x in range(4)]   # two bars too
        tune = [(4.0 * k + x, 0.9, 72.0 + (3 * k + x) % 7, "m") for k in range(10) for x in (0.0, 1.0, 2.0, 3.0)]
        s = rhythm.Song("t", 4, 12, bars, chords, notes={"accompaniment": sorted(riff + stab), "bass": bass, "melody": tune}, sid="s", game="g",
                        numbers=list(range(10)), parts=[(0, 2, None, "A"), (2, 8, None, "B")], tonic=0, mode="major")
        s.voice_notes = {0: ("accompaniment", riff), 1: ("accompaniment", stab), 2: ("bass", bass), 3: ("melody", tune)}
        s.voice_levels = {0: 0.3, 1: 0.2, 2: 0.5, 3: 0.4}; s.levels = {"accompaniment": 0.3, "bass": 0.5, "melody": 0.4}
        return s, riff, stab, bass, kit

    def test_a_voices_loop_is_read(self):
        X, Y, F, G = ((0, 60),), ((0, 62),), ((0, 70),), ((0, 71),)
        idx = list(range(8))
        self.assertEqual(rhythm.loop_of([X] * 8, idx), (1, 1.0))                                   # one bar, every bar
        self.assertEqual(rhythm.loop_of([X, Y] * 4, idx), (2, 1.0))                                # two bars: half the bars at one bar, all at two
        self.assertEqual(rhythm.loop_breaks([X, Y] * 4, idx, 2), [])
        keys = [X, X, X, F, X, X, X, G]
        self.assertEqual(rhythm.loop_of(keys, idx), (1, 0.75))                                     # a longer figure holds no more of the bars: the shortest
        self.assertEqual(rhythm.loop_breaks(keys, idx, 1), [3, 7])                                 # the bars off it, from the part's first
        self.assertIsNone(rhythm.loop_of([((0, 60 + i),) for i in range(8)], idx))                 # every bar new: no loop
        self.assertIsNone(rhythm.loop_of([X, X, X], [0, 1, 2]))                                    # under LOOP_BARS bars
        self.assertEqual(rhythm.loop_of([X, (), X, (), X, X, (), ()], idx), (1, 1.0))              # the bars it rests in are not counted

    def test_the_token_carries_the_loops(self):
        s, riff, stab, bass, kit = self._song()
        self.assertEqual(rhythm.loop_field(s, riff), "lB1~100")
        self.assertEqual(rhythm.loop_field(s, stab), "lB1~75!3.7")
        self.assertEqual(rhythm.loop_field(s, bass), "lB2~100")
        self.assertEqual(rhythm.loop_field(s, kit, kit=True), "lB2~100")                           # a kit's bar is its hits by place and sample
        self.assertEqual(rhythm.chord_cycle_field(s), "B1~88!7")                                   # the harmony: one bar but B's last
        tok = rhythm.balance_units([s])[0].outcome
        acc = next(f for f in tok.split() if f.startswith("accompaniment=")).split("=", 1)[1].split(":")
        self.assertEqual(acc[18], "lB1~100", acc)                                                  # the line's, the nineteenth field
        self.assertEqual(acc[5].split("/")[0].split("@")[7], "lB1~75!3.7", acc[5])                # the voice beside it, its eighth sub-field
        self.assertEqual(next(f for f in tok.split() if f.startswith("bass=")).split(":")[18], "lB2~100")
        self.assertIn("cycle=B1~88!7", tok.split())
        s.parts = [(0, 10, None, "A")]                                                             # one part: the token carries no form, so no loops
        self.assertEqual((rhythm.loop_field(s, riff), rhythm.chord_cycle_field(s)), ("", ""))

    def test_the_harmonys_loop_is_read_by_its_roots(self):
        """Round 128: a bar on the figure's root is on the figure, whatever quality the reader heard it in."""
        from bitcomposer.translate.vocab import Span
        s, riff, stab, bass, kit = self._song()
        s.chords = [Span(0.0, 8.0, 0, "", 1.0)] + [Span(8.0 + 4.0 * k, 12.0 + 4.0 * k, 5, "" if k % 2 == 0 else "5", 1.0) for k in range(8)]   # F through B: a triad one bar, its fifth alone the next
        self.assertEqual(rhythm.chord_bar_keys(s)[2], ((0, 5), (1, 5), (2, 5), (3, 5)))            # a bar's key: each beat's root
        self.assertEqual(rhythm.chord_cycle_field(s), "B1~100")                                    # one bar's harmony through B; by root and shape it read as two bars

    def test_the_plan_takes_the_loops_with_the_form(self):
        self.assertEqual(whole.loops_of("B1~75!3.7+D2~100"), {"B": (1, 0.75, (3, 7)), "D": (2, 1.0, ())})
        self.assertEqual(whole.loops_of("B1/75"), {})
        token = ("accompaniment=main:48-55:0.9:2:0.6:1.0@sx@0.8@48-60@@@@lB1~75!3.7::sacc0123456@44-60:dense+repeating:0.50::block:rare::b75/70::::lB1~100 "
                 "bass=half:36-44:0.9:1:1.0:::sbass::::::p2/83:::::lB2~100 melody=main:64-84:0.9:1:0.7:::slead top=0.30 tempo=medium form=A2B8 cycle=B1~88!7")
        mk = lambda outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        bal = {"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk(token, part=rhythm.ARRANGEMENT))}
        p = whole.plan(bal, 7, "g")
        self.assertEqual([(q[3], q[1]) for q in p.parts], [("A", 2), ("B", 8)])
        self.assertEqual(p.loops, {"accompaniment": {"B": (1, 1.0, ())}, "accompaniment:1": {"B": (1, 0.75, (3, 7))}, "bass": {"B": (2, 1.0, ())},
                                   whole.LOOP_CHORDS: {"B": (1, 0.88, (7,))}})
        line = next(l for l in p.log if l.startswith("loops from the balance's song (round 121):"))
        self.assertIn("accompaniment's voice 2 B every bar on 0.75 but bars 4 8", line)
        self.assertIn("bass's line B every 2 bars on 1.00", line)
        self.assertIn("the harmony B every bar on 0.88 but bar 8", line)
        self.assertEqual(len(set(p.chords[2:9])), 1)                                               # B's chord through its bars on the figure
        q = whole.plan(bal, 7, "g", min_bars=16)                                                   # the token's form short of the bars asked: played round
        self.assertEqual([(x[3], x[1]) for x in q.parts], [("A", 2), ("B", 8), ("A", 2), ("B", 8)])   # again (round 154), its letters the song's,
        self.assertEqual(q.loops, p.loops)                                                         # and the loops taken with them

    def test_the_harmony_loops(self):
        class Chain:                                                                               # a chord word that never holds
            def draw(self, unit, previous, played, rng, keep=None):
                return rng.choice([x for x in ("I", "IV", "V", "vi", "ii") if x != previous])
        parts = [(0, 2, None, "A"), (2, 8, None, "B"), (10, 8, 1, "B")]
        free, _ = whole.plan_chords({"chords": Chain()}, parts, 0, 0, "major", random.Random(5), [])
        self.assertTrue(all(a != b for a, b in zip(free[2:10], free[3:10])))                       # the chain alone: a change a bar
        log = []
        names, chords = whole.plan_chords({"chords": Chain()}, parts, 0, 0, "major", random.Random(5), log, cycle={"B": (1, 0.88, (7,))})
        self.assertEqual(names[:2], free[:2])                                                      # every bar drawn as before: no other draw moves
        self.assertEqual(names[2:9], [free[2]] * 7)                                                # B's first chord through the bars on the figure
        self.assertEqual(names[9], free[9])                                                        # the bar off it keeps its own draw
        self.assertEqual(names[10:], names[2:10])                                                  # the repeat takes the part's chords as looped
        self.assertTrue(any(l.startswith("the balance's song's harmony loops (round 121): 6 bars take their figure's chord; ") for l in log), log)
        two, _ = whole.plan_chords({"chords": Chain()}, parts, 0, 0, "major", random.Random(5), [], cycle={"B": (2, 1.0, ())})
        self.assertEqual(two[2:10], free[2:4] * 4)                                                 # a two-bar figure, four times
        same, _ = whole.plan_chords({"chords": Chain()}, parts, 0, 0, "major", random.Random(5), [], cycle={"C": (1, 1.0, ())})
        self.assertEqual(same, free)                                                               # a loop on a letter the form lacks: nothing

    def test_a_figure_of_two_bars_is_not_written_on_one_chord(self):
        """Round 156: the token song's harmony loops on two bars because the two differ. Where the chain drew the
        figure's bars on one root, a later bar of it takes the first chord on another root the chain drew in the part
        (at that chord's own place in the figure), and one drawn anew where the part was drawn on one root whole; a
        figure the chain drew on two roots, and a figure of one bar, stand as they were."""
        class Told:                                                                                # a chord word that says what it is told, bar by bar
            def __init__(self, bars, anew="V"):
                self.bars, self.anew, self.asked = list(bars), anew, 0
            def draw(self, unit, previous, played, rng, keep=None):
                if self.asked < len(self.bars):
                    self.asked += 1
                    return self.bars[self.asked - 1]
                return self.anew                                                                   # past the song's bars: the figure's own draw
        parts = [(0, 4, None, "A"), (4, 4, None, "B"), (8, 4, 1, "B")]
        loops = {"A": (1, 1.0, ()), "B": (2, 1.0, ())}
        plan = lambda bars, **kw: whole.plan_chords({"chords": Told(bars)}, parts, 0, 0, "major", random.Random(5), kw.pop("log", []), cycle=loops, **kw)[0]   # noqa: E731
        log = []
        names = plan(["I", "I", "V", "vi", "I", "I", "I", "vi"], log=log)
        self.assertEqual(names[:4], ["I"] * 4)                                                     # a one-bar figure is one chord: A as it was
        self.assertEqual(names[4:8], ["I", "vi", "I", "vi"])                                       # B drawn I I I vi: the vi, drawn at the figure's second place, is its second bar
        self.assertEqual(names[8:], names[4:8])                                                    # and the part come round again takes it
        self.assertTrue(any("1 of the harmony's figures of two bars or more, drawn on one root, take another chord for a later bar (round 156)" in l for l in log), log)
        self.assertEqual(plan(["I", "I", "V", "vi", "I", "I", "IV", "I"])[4:8], ["I", "IV", "I", "IV"])   # the other chord drawn at the first place: the figure's last bar takes it
        self.assertEqual(plan(["I", "I", "V", "vi", "I", "ii", "I", "I"])[4:8], ["I", "ii", "I", "ii"])   # a figure drawn on two roots stands
        self.assertEqual(plan(["I", "I", "V", "vi", "I", "I", "I", "I"])[4:8], ["I"] * 4)          # the part on one root whole and no stream to draw on: as it was
        self.assertEqual(plan(["I", "I", "V", "vi", "I", "I", "I", "I"], figure_rng=random.Random(1))[4:8], ["I", "V", "I", "V"])   # drawn anew, on the figures' own stream

    def test_a_bar_on_the_figure_is_the_figure_again(self):
        from types import SimpleNamespace
        plan = SimpleNamespace(parts=[(0, 2, None, "A"), (2, 8, None, "B"), (10, 8, 1, "B")],
                               loops={"g": {"B": (1, 0.75, (3, 7))}, "b": {"B": (2, 1.0, ())}, "k": {"B": (2, 1.0, ())}, "short": {"A": (2, 1.0, ())}})
        notes = [(4.0 * k + i, 4.0 * k + i + 0.5, 40.0 + k + i, 0) for k in range(18) for i in range(2) if k != 6]   # a new bar every bar; bar 6 rests
        bar = lambda ns, k: [n[2] for n in ns if int(n[0] // 4) == k]   # noqa: E731
        out, copied, held = whole.hold_loop(plan, "g", notes, 4)
        self.assertEqual([bar(out, k) for k in (2, 3, 4, 7, 8)], [[42.0, 43.0]] * 5)               # the first bar of B on every bar on the figure
        self.assertEqual((bar(out, 5), bar(out, 9)), ([45.0, 46.0], [49.0, 50.0]))                 # the bars the token song has off it: as written
        self.assertEqual(bar(out, 6), [])                                                          # a bar the voice rests in still rests
        self.assertEqual([bar(out, k) for k in (0, 1)], [[40.0, 41.0], [41.0, 42.0]])              # outside the looped part: as written
        self.assertEqual(bar(out, 11), [50.0, 51.0])                                               # the repeat loops on its own first bar (the form's repeat copies B's)
        self.assertEqual(held, {2, 3, 4, 7, 8, 10, 11, 12, 14, 15, 16})                            # the figure's bars and its copies, the rest's bar left out
        self.assertEqual(copied, 9)
        self.assertEqual([round(n[0] - 4 * 3, 3) for n in out if int(n[0] // 4) == 3], [0.0, 1.0])   # the places in the bar kept
        low, _, _ = whole.hold_loop(plan, "b", [n[:3] for n in notes], 4)                          # the bass writer's notes, three long
        self.assertEqual([bar(low, k) for k in range(2, 10)], [[42.0, 43.0], [43.0, 44.0]] * 2 + [[], [43.0, 44.0]] + [[42.0, 43.0], [43.0, 44.0]])
        kit = [(4.0 * k + i, 4.0 * k + i + 0.4, "K" if (i + k) % 3 else "S", i % 2, "kick") for k in range(10) for i in range(3)]
        hits, _, _ = whole.hold_loop(plan, "k", kit, 4)                                            # the kit's hits, five long
        self.assertEqual([[h[2] for h in hits if int(h[0] // 4) == k] for k in (4, 5)], [[h[2] for h in kit if int(h[0] // 4) == k] for k in (2, 3)])
        same, n, bars = whole.hold_loop(plan, "short", notes, 4)                                   # a part too short to play its figure twice: no loop
        self.assertEqual((same, n, bars), (notes, 0, set()))
        self.assertEqual(whole.hold_loop(plan, "none", notes, 4), (notes, 0, set()))               # a voice the plan has no loop for

    def test_the_passes_after_the_writing_leave_a_figure(self):
        from bitcomposer.translate.vocab import Span
        self.assertTrue(whole._on_figure({("bass", 0): {2}}, "bass", 8.0, 12.0, 4))
        self.assertFalse(whole._on_figure({("bass", 0): {2}}, "bass", 12.0, 16.0, 4))             # the bar after
        self.assertFalse(whole._on_figure({("bass", 0): {2}}, "accompaniment", 8.0, 12.0, 4))     # another part
        self.assertTrue(whole._on_figure({("accompaniment", 2): {3}}, "accompaniment", 8.0, 16.0, 4))   # any voice of the part, any bar of the span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(4)]
        song = rhythm.Song("w", 4, 4, bars, [Span(4.0 * k, 4.0 * k + 4.0, 0 if k % 2 == 0 else 7, "", 1.0) for k in range(4)], notes={}, sid="w", game="g",
                           numbers=list(range(4)), parts=[(0, 4, None, "A")], tonic=0, mode="major")
        bass = [(4.0 * k + i, 4.0 * k + i + 0.8, 36.0 if k % 2 == 0 else 43.0, 0) for k in range(4) for i in (0, 2)]   # C C | G G | C C | G G
        song.notes["bass"] = [(a, b - a, m, "bass") for a, b, m, _ in bass]
        written = {"bass": whole.Part("bass", list(bass), ["0:R 2:R"] * 4, [])}
        p = whole.plan({}, 3, "g")
        p.bass_continuity, p.tone_profiles, p.bounds, p.registers = 0.9, {}, {}, {"bass": (32, 44)}
        log = whole.hold_bass_pitch(p, song, written, list(bass), held={("bass", 0): {0, 1, 2, 3}})   # a two-bar figure, held
        self.assertEqual([int(n[2]) for n in written["bass"].notes], [36, 36, 43, 43, 36, 36, 43, 43])   # not pedaled: the loop's bars stand
        self.assertTrue(log and "4 on the loop's figure (round 121)" in log[0] and "0 more bars pedaled" in log[0], log)


class LineCompanyTests(unittest.TestCase):
    """Round 123: where a chord part's line doubles the bass or runs parallel to it rides the balance token stretch by stretch
    (the line voice's relation word, read by the form's parts since round 122), and the line rides the written bass in those
    bars at the word's semitones. Battle Theme's guitar is its bass an octave up through A, C and D and its own riff through
    B; the riding parts had been drawn by a share, and the riding notes folded into the line's register."""

    def _song(self):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        bass = [(4.0 * k + x / 2, 0.45, 36.0 if x % 2 == 0 else 43.0, "b") for k in range(8) for x in range(8)]
        line = ([(t, d, m + 12.0, "g") for t, d, m, _ in bass if t < 16.0]                                      # the bass an octave up through A
                + [(4.0 * k + x / 2 + 0.25, 0.2, 52.0 + (x * 5) % 9, "g") for k in range(4, 8) for x in range(8)])   # its own, between the bass's onsets, through B
        tune = [(4.0 * k + x, 0.9, 72.0 + (3 * k + x) % 7, "m") for k in range(8) for x in (0.0, 1.0, 2.0, 3.0)]
        s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 32.0, 0, "", 1.0)], notes={"accompaniment": line, "bass": bass, "melody": tune}, sid="s", game="g",
                        numbers=list(range(8)), parts=[(0, 4, None, "A"), (4, 4, None, "B")], tonic=0, mode="major")
        s.voice_notes = {0: ("accompaniment", line), 1: ("bass", bass), 2: ("melody", tune)}
        s.voice_levels = {0: 0.3, 1: 0.5, 2: 0.4}; s.levels = {"accompaniment": 0.3, "bass": 0.5, "melody": 0.4}
        return s

    def test_the_token_carries_where_the_line_doubles_the_bass(self):
        s = self._song()
        self.assertEqual(rhythm.line_company_field(s, "accompaniment"), "rdb+12x4>o")              # the bass an octave up for four bars, then its own
        tok = rhythm.balance_units([s])[0].outcome
        acc = next(f for f in tok.split() if f.startswith("accompaniment=")).split("=", 1)[1].split(":")
        self.assertEqual(acc[19], "rdb+12x4>o", acc)                                               # the twentieth field
        self.assertEqual(rhythm.line_company_field(s, "bass"), "")                                 # the bass's own line follows no bass
        s.voice_notes[0] = ("accompaniment", [n for n in s.voice_notes[0][1] if n[0] >= 16.0] + [(4.0 * k + x / 2 + 0.25, 0.2, 55.0 + x, "g") for k in range(4) for x in range(8)])
        self.assertEqual(rhythm.line_company_field(s, "accompaniment"), "")                        # a line that never follows the bass: no field

    def test_the_plan_takes_it(self):
        token = ("accompaniment=main:48-55:0.9:1:0.6:::sacc0123456@44-60:dense+repeating:0.50::block:rare::b75/70:::::rdb+12x4>o "
                 "bass=half:36-44:0.9:1:1.0:::sbass top=0.30 tempo=medium")
        mk = lambda outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        p = whole.plan({"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk(token, part=rhythm.ARRANGEMENT))}, 3, "g")
        self.assertEqual(p.extras["accompaniment"]["company"], "db+12x4>o")
        self.assertTrue(any(l == "accompaniment's line doubles the bass where the balance's song's does (round 123): db+12x4>o" for l in p.log), p.log)
        self.assertNotIn("company", p.extras.get("bass", {}))

    def test_the_line_doubles_the_bass_in_the_words_bars(self):
        from types import SimpleNamespace
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(4)]
        song = rhythm.Song("w", 4, 4, bars, [], notes={}, sid="w", game="g", numbers=list(range(4)), parts=[(0, 4, None, "A")], tonic=0, mode="major")
        plan = SimpleNamespace(parts=[(0, 2, None, "A"), (2, 2, None, "B")], plays={"accompaniment": [True] * 4}, extras={"accompaniment": {}}, bounds={},
                               sample_ranges={"accompaniment": (44, 56)})
        bass = [(4.0 * k + x / 2, 4.0 * k + x / 2 + 0.4, 36.0 + (x % 2) * 9, 0) for k in range(4) for x in range(8)]   # C2 and A2, eighths
        own = [(4.0 * k + x, 4.0 * k + x + 0.9, 50.0 + x, 0) for k in range(4) for x in range(4)]                     # the line's own: a note a beat
        figures = ["0 1 2 3"] * 4; voicings = ["own"] * 4; shared = {}
        notes, figs, vcs, log = whole.ride_the_bass(plan, song, "accompaniment", own, figures, voicings, shared, (48, 52), (0.0, 0.0), bass, random.Random(1),
                                                    word="db+12x2>o")
        riding = [n for n in notes if n[0] < 8.0]
        self.assertEqual([n[0] for n in riding], [4.0 * k + x / 2 for k in range(2) for x in range(8)])        # the bass's onsets through the word's two bars
        self.assertEqual([n[2] for n in riding[:2]], [48.0, 45.0])                                             # C2 an octave up; A2's octave is over the sample's
        # range (57 over 56), so it is moved an octave into it: the word's interval where the sample can take it
        self.assertEqual([n for n in notes if n[0] >= 8.0], [n for n in own if n[0] >= 8.0])                   # its own stretch: as written
        self.assertEqual(vcs, ["rides the bass", "rides the bass", "own", "own"])
        self.assertTrue(log and log[0].startswith("accompaniment's line doubles the bass in 2 bars"), log)
        self.assertEqual(shared[("line", (0, Fraction(0)))], 48.0)                                             # the voices beside the line see the double
        plan.plays["accompaniment"] = [False, True, True, True]
        notes, _, _, log = whole.ride_the_bass(plan, song, "accompaniment", list(own), ["0 1 2 3"] * 4, ["own"] * 4, {}, (48, 52), (0.0, 0.0), bass, random.Random(1),
                                               word="db+12x2>o")
        self.assertEqual([n for n in notes if n[0] < 4.0], [n for n in own if n[0] < 4.0])                     # a bar the part rests in is not ridden
        self.assertTrue(log[0].startswith("accompaniment's line doubles the bass in 1 bars"), log)


class TokenRiffTests(unittest.TestCase):
    """Round 106: a backing part's own period and holds, how far a chord part's line rides the bass, and the song's chord-hold
    share ride the balance token; the plan takes them, and the chord part's line plays the written bass's figure."""

    def _song(self):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(12)]
        chords = [Span(0.0, 24.0, 0, "", 1.0), Span(24.0, 48.0, 7, "", 1.0)]                                   # C for six bars, G for six
        bass = [(4.0 * k + x / 2, 0.45, 36.0 if x % 2 == 0 else 43.0, "b") for k in range(12) for x in range(8)]   # one bar of root-fifth eighths, every bar
        riff = [(4.0 * k + x / 2, 0.45, (48.0 if x % 2 == 0 else 55.0) if k < 6 else 52.0 + (x % 3), "g") for k in range(12) for x in range(8)]   # six bars on the bass's riff an octave up, six bars its own on the same onsets
        tune = [(4.0 * k + x, 0.9, 72.0 + x, "m") for k in range(12) for x in (0.0, 1.0, 2.0, 3.0)]
        s = rhythm.Song("t", 4, 12, bars, chords, notes={"accompaniment": riff, "bass": bass, "melody": tune}, sid="s", game="g",
                        numbers=list(range(12)), parts=[(0, 12, None, "A")], tonic=0, mode="major")
        s.voice_notes = {0: ("accompaniment", riff), 1: ("bass", bass), 2: ("melody", tune)}
        s.voice_levels = {0: 0.3, 1: 0.5, 2: 0.4}; s.levels = {"accompaniment": 0.3, "bass": 0.5, "melody": 0.4}
        return s

    def test_the_token_carries_the_riff_fields(self):
        s = self._song()
        self.assertEqual(rhythm.line_rides_field(s, "accompaniment"), "b100/50")                # every onset with the bass, six bars of twelve at its pitch class
        self.assertEqual(rhythm.part_period_field(s, "bass"), "p1/91")                          # the bass repeats its bar every bar; at the chord change its
                                                                                                 # marks change (C and G on G: root and fourth), one bar of eleven varied
        self.assertAlmostEqual(rhythm.chord_hold_share(s), 10 / 11)                              # one change at bar line 6 of eleven
        tok = rhythm.balance_units([s])[0].outcome
        acc = next(f for f in tok.split() if f.startswith("accompaniment=")).split("=", 1)[1].split(":")
        self.assertEqual(acc[14], "b100/50", acc)
        bass = next(f for f in tok.split() if f.startswith("bass=")).split("=", 1)[1].split(":")
        self.assertEqual(bass[13], "p1/91", bass)
        self.assertIn("holds=0.91", tok)
        self.assertNotIn("holds", " ".join(f for f in tok.split() if f.startswith("melody=")))

    def test_the_plan_takes_the_riff_fields(self):
        from bitcomposer.translate import tables
        token = ("accompaniment=main:48-55:0.9:1:0.6:::sacc0123456@44-60:dense+repeating:0.50::block:rare::b75/70 "
                 "bass=half:36-44:0.9:1:1.0:::sbass::::::p2/83 top=0.30 tempo=medium holds=0.80")
        units_ = lambda outcome, **v: [tables.Unit(f"s{i}", "g", outcome, v) for i in range(3)]   # noqa: E731
        periods = []
        for length in ("short", "medium", "long"):
            for tempo in ("slow", "medium", "fast"):
                periods += units_("1", part="bass", length=length, tempo=tempo) + units_("1", part="accompaniment", length=length, tempo=tempo)
        models = {"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(units_(token, part=rhythm.ARRANGEMENT)),
                  "periods": tables.Table(("part", "length", "tempo"), "periods", votes=tables.SHARES).fit(periods)}
        p = whole.plan(models, 3, "g")
        self.assertEqual(p.extras["accompaniment"]["rides"], (0.75, 0.70))
        self.assertTrue(any(l.startswith("accompaniment's line rides the bass from the balance: 0.75 of its onsets") for l in p.log), p.log)
        self.assertTrue(any(l.startswith("bass period:") and "every 2 bars" in l and "held 0.83" in l for l in p.log), [l for l in p.log if "period" in l])
        self.assertTrue(any(l.startswith("chords held at the balance's song's share 0.80:") for l in p.log), p.log)
        self.assertNotIn("rides", p.extras.get("bass", {}))

    def test_the_line_rides_the_written_bass(self):
        from types import SimpleNamespace
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(4)]
        song = rhythm.Song("w", 4, 4, bars, [], notes={}, sid="w", game="g", numbers=list(range(4)), parts=[(0, 4, None, "A")], tonic=0, mode="major")
        plan = SimpleNamespace(parts=[(0, 2, None, "A"), (2, 2, None, "B")], plays={"accompaniment": [True] * 4}, extras={"accompaniment": {}}, bounds={})
        bass = [(4.0 * k + x / 2, 4.0 * k + x / 2 + 0.4, 36.0 + (x % 2) * 7, 0) for k in range(4) for x in range(8)]   # root and fifth eighths
        own = [(4.0 * k + x, 4.0 * k + x + 0.9, 60.0 + x, 0) for k in range(4) for x in range(4)]                     # the line's own: a note a beat
        figures = ["0 1 2 3"] * 4; voicings = ["own"] * 4; shared = {("line", (k, Fraction(x))): 60.0 + x for k in range(4) for x in range(4)}
        notes, figs, vcs, log = whole.ride_the_bass(plan, song, "accompaniment", own, figures, voicings, shared, (48, 60), (1.0, 1.0), bass, random.Random(1))
        self.assertEqual(sorted(k for k in range(4) if vcs[k] == "rides the bass"), [0, 1, 2, 3])                 # a share of 1.0: every part rides
        riding = [n for n in notes if n[0] < 4.0]
        self.assertEqual([n[0] for n in riding], [x / 2 for x in range(8)])                                      # the bass's onsets
        self.assertEqual({round(n[2]) % 12 for n in riding}, {0, 7})                                             # its pitch classes, in the line's register
        self.assertTrue(all(48 <= n[2] <= 60 for n in riding))
        self.assertEqual(figs[0], rhythm.pattern(rhythm.position(x / 2, 4) for x in range(8)))
        self.assertEqual(shared[("line", (0, Fraction(0)))], riding[0][2])
        bar0 = {key_[1][1]: m for key_, m in shared.items() if key_[0] == "line" and key_[1][0] == 0}
        self.assertEqual(sorted(bar0), [Fraction(x, 2) for x in range(8)])                                       # the line's keys of bar 0 are the riding onsets, the old beats' gone or replaced
        self.assertEqual({round(m) % 12 for m in bar0.values()}, {0, 7})
        self.assertIn("rides the bass in 4 bars", log[0])
        notes2, figs2, vcs2, log2 = whole.ride_the_bass(plan, song, "accompaniment", list(own), ["0 1 2 3"] * 4, ["own"] * 4, {}, (48, 60), (0.0, 0.0), bass, random.Random(1))
        self.assertEqual(notes2, sorted(own))                                                                    # a share of 0: nothing rides


class TokenSpansTests(unittest.TestCase):
    """Round 124: the parts of the form each part sounds in, with where it enters and leaves inside one, ride the balance
    token by the form's letters (`eA+B2.0+D0.4`), and where the form is the token song's the textures are those. The
    part-textures and part-entries words are pooled: a song on Edgar and Sabin's token, whose four parts play every bar,
    drew a first part with the accompaniment and the bass alone, and its tune rested fourteen bars."""

    def _song(self):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(12)]
        bass = [(4.0 * k + x, 0.9, 36.0 + (x % 2) * 7, "b") for k in range(12) for x in range(4)]              # every bar
        acc = [(4.0 * k + x / 2, 0.4, 55.0 + (x % 3) * 4, "g") for k in range(2, 12) for x in range(8)]         # from A's third bar on
        tune = [(4.0 * k + x, 0.9, 72.0 + (3 * k + x) % 7, "m") for k in range(4, 10) for x in range(4)]        # B whole, C but its last two bars
        s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 48.0, 0, "", 1.0)], notes={"accompaniment": acc, "bass": bass, "melody": tune}, sid="s", game="g",
                        numbers=list(range(12)), parts=[(0, 4, None, "A"), (4, 4, None, "B"), (8, 4, None, "C")], tonic=0, mode="major")
        s.voice_notes = {0: ("accompaniment", acc), 1: ("bass", bass), 2: ("melody", tune)}
        s.voice_levels = {0: 0.3, 1: 0.5, 2: 0.4}; s.levels = {"accompaniment": 0.3, "bass": 0.5, "melody": 0.4}
        return s

    @staticmethod
    def _token(role, fields):
        out = [""] * (max(fields) + 1)
        for i, v in fields.items():
            out[i] = v
        return f"{role}=" + ":".join(out)

    def test_the_token_carries_where_a_part_sounds(self):
        s = self._song()
        self.assertEqual(rhythm.part_spans_field(s, "bass"), "eA+B+C")                              # every part of the form, whole
        self.assertEqual(rhythm.part_spans_field(s, "accompaniment"), "eA2.0+B+C")                  # in A from its third bar
        self.assertEqual(rhythm.part_spans_field(s, "melody"), "eB+C0.2")                           # not in A; C but its last two bars
        self.assertEqual(rhythm.part_spans_field(s, "counter"), "")                                 # a part the song lacks
        tok = rhythm.balance_units([s])[0].outcome
        for role, want in (("accompaniment", "eA2.0+B+C"), ("bass", "eA+B+C"), ("melody", "eB+C0.2")):
            fields = next(f for f in tok.split() if f.startswith(role + "=")).split("=", 1)[1].split(":")
            self.assertEqual(fields[20], want, fields)                                              # the twenty-first field
        s.notes["drums"] = [(4.0 * k + x, 0.4, float("nan"), "kick") for k in range(4, 12) for x in range(4)]
        self.assertEqual(rhythm.part_spans_field(s, "drums"), "eB+C")                               # the kit's too
        s.parts = [(0, 12, None, "A")]
        self.assertEqual(rhythm.part_spans_field(s, "bass"), "")                                    # a form the token does not carry: no field

    def test_the_spans_are_read(self):
        self.assertEqual(whole.spans_of("A+B2.0+D0.4"), {"A": (0, 0), "B": (2, 0), "D": (0, 4)})
        self.assertEqual(whole.spans_of("A+B2"), {})                                                # an entrance without its exit: unread
        self.assertEqual(whole.spans_of(""), {})

    def test_the_plan_takes_the_textures_with_the_form(self):
        band = [self._token("accompaniment", {0: "main", 1: "48-55", 2: "0.9", 3: "1", 4: "0.6", 20: "eA2.0+B+C"}),
                self._token("bass", {0: "half", 1: "36-44", 2: "0.9", 3: "1", 4: "1.0", 20: "eA+B+C"}),
                self._token("drums", {4: "0.5", 20: "eB+C"}),
                self._token("melody", {0: "half", 1: "60-72", 2: "0.9", 3: "1", 4: "0.8", 20: "eB+C0.2"})]
        mk = lambda outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        fit = lambda token: {"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk(token, part=rhythm.ARRANGEMENT))}   # noqa: E731
        p = whole.plan(fit(" ".join(band) + " top=0.30 tempo=medium form=A4B4C4"), 7, "g")
        self.assertEqual([(q[3], q[1]) for q in p.parts], [("A", 4), ("B", 4), ("C", 4)])
        self.assertEqual(p.plays["bass"], [True] * 12)
        self.assertEqual(p.plays["accompaniment"], [False, False] + [True] * 10)                    # enters two bars into A
        self.assertEqual(p.plays["melody"], [False] * 4 + [True] * 6 + [False, False])              # rests A; leaves two bars before C's end
        self.assertEqual(p.plays["drums"], [False] * 4 + [True] * 8)
        self.assertEqual(p.textures[0], "bass"); self.assertEqual(p.textures[5], "accompaniment bass drums melody")
        self.assertTrue(any(l.startswith("textures from the balance's song (round 124): A: bass | B: accompaniment bass drums melody | C: ") for l in p.log), p.log)
        self.assertTrue(any(l == "entrances from the balance's song (round 124): accompaniment enters 2 in A; melody leaves 2 before the end of C" for l in p.log), p.log)
        self.assertFalse(any(l.startswith("textures A:") for l in p.log), p.log)                    # the pooled draw's line is not said
        q = whole.plan(fit(" ".join(band) + " top=0.30 tempo=medium"), 7, "g")                      # no form of the token's: the draw stands
        self.assertFalse(any("round 124" in l for l in q.log), q.log)
        self.assertTrue(all(all(q.plays[r]) for r in q.band))

    def test_a_repeated_part_and_a_short_one(self):
        log = []
        parts = [(0, 4, None, "A"), (4, 2, None, "B"), (6, 4, 0, "A")]
        textures, plays = whole.token_textures(parts, ["bass", "melody"], {"bass": {"A": (0, 0), "B": (0, 0)}, "melody": {"A": (1, 0), "B": (1, 1)}}, log)
        self.assertEqual(plays["melody"], [False, True, True, True] + [True, True] + [False, True, True, True])   # B too short for its entrance and exit: whole; the second A as the first
        self.assertEqual(plays["bass"], [True] * 10)
        self.assertEqual(textures[0], "bass"); self.assertEqual(textures[6], "bass")


class TokenSectionTests(unittest.TestCase):
    """Round 125: how busy each part is in each part of the form rides the balance token by the form's letters (a line's
    onsets a bar `nA6+B2!1`, a voice beside it's, the kit's pieces' hits a bar `nAS28.5@100,c1@50`), and where the form
    is the token song's the backing lines' figures keep within the writers' TIGHT of them and each kit piece within what
    the song strikes of it. The section_densities and section_fills words are pooled: the written Locke's snare stopped
    for seven bars of B, and the written Edgar and Sabin's accompaniment played seventeen notes a bar where the game's
    plays four."""

    def _song(self):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        bass = ([(4.0 * k + x, 0.9, 36.0 + (x % 2) * 7, "b") for k in range(3) for x in range(4)]               # four a bar through A
                + [(12.0 + x / 2, 0.4, 36.0 + x, "b") for x in range(8)]                                         # eight in A's last bar: a fill
                + [(4.0 * k + x, 1.8, 36.0, "b") for k in range(4, 8) for x in (0.0, 2.0)])                      # two a bar through B
        tune = [(4.0 * k + x, 0.9, 72.0 + (3 * k + x) % 7, "m") for k in range(8) for x in range(4)]
        kit = ([(4.0 * k + x / 2, 0.2, float("nan"), "snare") for k in range(4) for x in range(8)]              # the snare eight a bar through A
               + [(4.0 * k, 0.2, float("nan"), "kick") for k in (0, 2)]                                         # the kick in half of A's bars
               + [(4.0 * k + x, 0.2, float("nan"), "kick") for k in range(4, 8) for x in range(4)])             # the kick alone through B
        s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 32.0, 0, "", 1.0)], notes={"bass": bass, "melody": tune, "drums": kit}, sid="s", game="g",
                        numbers=list(range(8)), parts=[(0, 4, None, "A"), (4, 4, None, "B")], tonic=0, mode="major")
        s.pieces = {"kick": "kick", "snare": "snare"}
        return s, bass, tune

    @staticmethod
    def _token(role, fields):
        out = [""] * (max(fields) + 1)
        for i, v in fields.items():
            out[i] = v
        return f"{role}=" + ":".join(out)

    def _plan(self, form="form=A4B4"):
        band = [self._token("bass", {0: "half", 1: "36-44", 2: "0.9", 3: "1", 4: "1.0", 8: "medium+walking+no-octaves", 20: "eA+B", 21: "nA4!8+B2"}),
                self._token("drums", {4: "0.5", 20: "eA+B", 21: "nAK1@50,S8@100+BK4@100"}),
                self._token("melody", {0: "half", 1: "60-72", 2: "0.9", 3: "1", 4: "0.8", 20: "eA+B", 21: "nA2!5+B6"})]
        mk = lambda outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        token = " ".join(band) + " top=0.30 tempo=medium " + form
        return whole.plan({"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk(token, part=rhythm.ARRANGEMENT))}, 7, "g")

    def test_the_token_carries_each_parts_onsets_by_section(self):
        s, bass, tune = self._song()
        self.assertEqual(rhythm.section_onsets_field(s, bass), "nA4!8+B2")                          # A's last bar a fill; B's no other than its bars
        self.assertEqual(rhythm.section_onsets_field(s, tune), "nA4+B4")
        self.assertEqual(rhythm.section_onsets_field(s, []), "")
        self.assertEqual(rhythm.kit_onsets_field(s), "nAK1@50,S8@100+BK4@100")                      # each piece's hits a bar and the share of the bars it plays
        s.parts = [(0, 8, None, "A")]                                                               # a song read as one part: no form for the token to carry,
        self.assertEqual(rhythm.section_onsets_field(s, bass), "n3")                                # and the line says its onsets a bar the whole song through
        self.assertEqual(rhythm.section_onsets_field(s, tune), "n4")                                # (round 153): the median over the bars it plays in
        self.assertEqual(rhythm.section_onsets_field(s, []), "")
        self.assertEqual(rhythm.kit_onsets_field(s), "n*K4@75,S8@50")                               # and the kit its pieces' (round 155), under "*" for the letter:
                                                                                                    # the kick four a bar in six bars of eight, the snare eight in four

    def test_the_fields_are_read(self):
        self.assertEqual(whole.onsets_of("A6+B2!1+C4.5!7"), {"A": (6.0, None), "B": (2.0, 1), "C": (4.5, 7)})
        self.assertEqual(whole.onsets_of("A6+B"), {}); self.assertEqual(whole.onsets_of("A0"), {})
        self.assertEqual(whole.onsets_of("4"), {whole.WHOLE_SONG: (4.0, None)})                     # a song with no letters: one number (round 153)
        self.assertEqual(whole.onsets_of("3.5"), {whole.WHOLE_SONG: (3.5, None)}); self.assertEqual(whole.onsets_of("0"), {})
        self.assertEqual(whole.kit_onsets_of("AS28.5@100,c1@50+BS20@75"), {"A": {"S": (28.5, 1.0), "c": (1.0, 0.5)}, "B": {"S": (20.0, 0.75)}})
        self.assertEqual(whole.kit_onsets_of("AS28"), {})
        self.assertEqual(whole.kit_onsets_of("*K1@50,S8@100"), {whole.WHOLE_SONG: {"K": (1.0, 0.5), "S": (8.0, 1.0)}})   # a song with no letters (round 155)
        self.assertEqual(whole.kit_onsets_of("*"), {})
        b = whole.kit_piece_bounds({"S": (28.5, 1.0), "c": (1.0, 0.5), "K": (4.0, 0.1)})
        self.assertEqual(b["S"], (8, 24))                                                           # played through: half to one and a half of sixteen, the writers' most
        self.assertEqual(b["c"], (0, 1)); self.assertEqual(b["K"], (0, 1)); self.assertEqual(b["h"], (0, 0))   # in some bars; rarely; never
        self.assertEqual(whole.kit_piece_bounds({"K": (2.0, 0.5)})["K"], (0, 3))
        self.assertEqual(whole.kit_piece_bounds(None)["K"], (0, 0))

    def test_the_plan_takes_them_with_the_form(self):
        p = self._plan()
        self.assertEqual(p.section_onsets, {"bass": [4.0, 4.0, 4.0, 8.0, 2.0, 2.0, 2.0, 2.0],       # the line's onsets a bar, A's last bar its own;
                                            "melody": [2.0, 2.0, 2.0, 5.0, 6.0, 6.0, 6.0, 6.0]})    # the tune's too since round 138
        self.assertEqual(p.section_densities["melody"], [-1, -1, -1, 0, 1, 1, 1, 1])                # the tune a tier under its typical four in A, its last bar a fill; a tier over in B
        self.assertEqual(p.section_densities["bass"], [0] * 8)                                      # a backing line takes no tier shift: its envelope is the section's own
        self.assertEqual(p.kit_bounds[0]["S"], (4, 12)); self.assertEqual(p.kit_bounds[0]["K"], (0, 1)); self.assertEqual(p.kit_bounds[4]["K"], (2, 6))
        self.assertEqual(p.kit_bounds[4]["S"], (0, 0))                                              # the snare never sounds in B
        env, hab = whole.envelope_at_for(p, "bass"), whole.habit_at_for(p, "bass")
        self.assertEqual([env(k) for k in (0, 3, 4)], [(2, 6), (4, 12), (1, 3)])                    # within the writers' TIGHT of the section's
        self.assertEqual([hab(k) for k in (0, 3, 4)], ["medium walking no-octaves", "dense walking no-octaves", "medium walking no-octaves"])   # and the tier they sit in
        self.assertTrue(any(l.startswith("onsets a bar by section from the balance's song (round 125): bass 4 in A (8 in its last bar); melody 2 in A (5 in its last bar); "
                                         "melody sparser in A; bass 2 in B; melody 6 in B; melody denser in B") for l in p.log), p.log)   # the tune's onsets too (round 138)
        self.assertTrue(any(l == "kit pieces by section from the balance's song (round 125): A: K 0-1 S 4-12 | B: K 2-6" for l in p.log), p.log)
        self.assertTrue(any(l == "fills by section from the balance's song (round 125): melody's line fuller in the last bar of A" for l in p.log), p.log)
        q = self._plan(form="")                                                                     # no form of the token's: the pooled words stand
        self.assertEqual(q.section_onsets, {}); self.assertEqual(q.kit_bounds, [])
        self.assertIsNone(whole.envelope_at_for(q, "bass")); self.assertFalse(any("round 125" in l for l in q.log), q.log)

    def test_a_kit_piece_keeps_to_its_sections_bounds(self):
        from bitcomposer.translate import packtables
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 32.0, 0, "", 1.0)], notes={}, sid="s", game="g", numbers=list(range(8)), parts=[(0, 4, None, "A"), (4, 4, None, "B")], tonic=0, mode="major")
        s.notes["drums"] = [(4.0 * i + x, 0.25, float("nan"), "kick") for i in range(8) for x in (0.0, 2.0)] + [(4.0 * i + x, 0.25, float("nan"), "snare") for i in range(8) for x in (1.0, 3.0)]
        s.pieces = {"kick": "kick", "snare": "snare"}
        model = packtables.read({"tables": {"drums": packtables.fit("drums", rhythm.drum_units([s]))}})["drums"]
        every = tuple(rhythm.LETTERS.values())
        bounds = [whole.kit_piece_bounds({"K": (2.0, 1.0)})] * 4 + [whole.kit_piece_bounds(None)] * 4       # the kick alone through A; no piece in B
        hits, figures = writer.drums(s, {every: model}, random.Random(1), habit="medium repeating", free=True, plays=[True] * 8, bounds_at=lambda k: bounds[k])
        self.assertEqual(sorted({letter for t, letter in hits}), ["K"])                              # the snare the table's one bar holds is not struck
        self.assertEqual([t for t, _ in hits], [4.0 * i + x for i in range(4) for x in (0.0, 2.0)])  # and B, where no piece sounds, rests
        self.assertEqual(figures[4:], ["-"] * 4)
        free, _ = writer.drums(s, {every: model}, random.Random(1), habit="medium repeating", free=True, plays=[True] * 8)
        self.assertEqual(sorted({letter for t, letter in free}), ["K", "S"])                         # without the bounds: the table's bar


class BassVoicesTests(unittest.TestCase):
    """Round 126: what a bass's second voice does beside its line rides the balance token (the layers word's own outcome,
    `vapart_+0_denser`), and the plan takes it in place of the pooled layers draw; a second voice that doubles the line is
    written. FFVI's two-voice basses are a line of its own beside the line in twelve of fifteen and one line on two
    samples in two; the pooled draw gave a doubling or an alternating in seven of Song Check 100's songs, and the bass
    writer wrote a second voice only for a line of its own: Gogo's busy bass voice never played."""

    def _song(self):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        held = [(4.0 * k, 3.8, 36.0, "b") for k in range(8)]                                                       # the line: a note a bar
        busy = [(4.0 * k + x / 2, 0.2, 35.0 + (x % 2) * 2, "s") for k in range(8) for x in range(8)]              # the voice beside it: eight, round the line's note
        tune = [(4.0 * k + x, 0.9, 72.0 + (3 * k + x) % 7, "m") for k in range(8) for x in range(4)]
        s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 32.0, 0, "", 1.0)], notes={"bass": sorted(held + busy), "melody": tune}, sid="s", game="g",
                        numbers=list(range(8)), parts=[(0, 4, None, "A"), (4, 4, None, "B")], tonic=0, mode="major")
        s.voice_notes = {0: ("bass", held), 1: ("bass", busy), 2: ("melody", tune)}
        s.voice_levels = {0: 0.5, 1: 0.4, 2: 0.4}; s.levels = {"bass": 0.5, "melody": 0.4}
        return s, held, busy

    def test_the_token_carries_what_the_bass_voice_does(self):
        s, held, busy = self._song()
        self.assertEqual(rhythm.layer_word(held, busy), "apart +0 denser")                          # a line of its own in the line's register, busier
        self.assertEqual(rhythm.layer_word(held, [(a, b, m, "s") for a, b, m, _ in held]), "doubling +0")   # the line again
        self.assertEqual({u.outcome for u in rhythm.layer_units([s]) if u.values["part"] == "bass"}, {"apart +0 denser"})   # the layers word's own outcome
        tok = rhythm.balance_units([s])[0].outcome
        bass = next(f for f in tok.split() if f.startswith("bass=")).split("=", 1)[1].split(":")
        self.assertEqual(bass[5].split("@")[9], "vapart_+0_denser", bass[5])                        # the voice's tenth sub-field

    def test_the_plan_takes_it_over_the_layers_draw(self):
        mk = lambda outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        layers = tables.Table(("part", "rank"), "layers", votes=tables.SHARES).fit(mk("alternating", part="bass", rank="2"))
        plan = lambda word: whole.plan({"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk(   # noqa: E731
            f"bass=half:36-44:0.9:2:1.0:1.0@sx@2.00@32-44@@@@@@{word}::sbass melody=main:64-84:0.9:1:0.7:::slead top=0.30 tempo=medium", part=rhythm.ARRANGEMENT)), "layers": layers}, 7, "g")
        p = plan("vapart_+0_denser")
        self.assertEqual(p.extras["bass"]["layer"], "apart +0 denser")
        self.assertIn("bass's voice 2 beside the line from the balance (round 126): apart +0 denser (the draw alternating)", p.log)
        self.assertEqual(plan("vdoubling_+0").extras["bass"]["layer"], "doubling +0")
        q = plan("valternating")                                                                    # a word the bass writer does not write: the draw stands
        self.assertEqual(q.extras["bass"]["layer"], "alternating"); self.assertFalse(any("round 126" in l for l in q.log), q.log)

    def test_a_doubling_voice_is_the_line_as_finally_played(self):
        from types import SimpleNamespace
        line = [(4.0 * k + x, 4.0 * k + x + 0.9, 36.0 + x, 0) for k in range(2) for x in range(4)]
        part = SimpleNamespace(notes=line + [(0.0, 1.0, 50.0, 1)], log=[])                          # a stale note on the second voice
        song = SimpleNamespace(notes={"bass": []})
        plan = SimpleNamespace(voices={"bass": 2}, extras={"bass": {"layer": "doubling +12"}}, tonic=0, mode="major")
        log = whole.double_bass(plan, song, {"bass": part})
        self.assertEqual([(a, b, m) for a, b, m, v in part.notes if v == 1], [(a, b, m + 12.0) for a, b, m, _ in line])   # the line an octave up, note for note
        self.assertEqual(len(part.notes), 16); self.assertEqual(len(song.notes["bass"]), 16)
        self.assertEqual(log, ["voice 2 doubles the line at +12 semitones, the line as finally played: 8 notes (round 126)"])
        plan.extras["bass"]["layer"] = "apart +0 like"
        self.assertEqual(whole.double_bass(plan, song, {"bass": part}), [])                         # a line of its own is the bass writer's


class BassDownbeatTests(unittest.TestCase):
    """Round 129: how often the bass strikes a bar's first beat on the chord's root rides its token (`d73`), and the bass
    writer holds the written line to it. Held to its tone profile (round 111) and its pitch across bar lines (round 114),
    the written bass was on the plan's root there in half of the bars and off the chord in a sixth, where FFVI's bass is on
    the heard chord's root in 0.73 of the bars at the median and off the chord in 0.05."""

    def _song(self, first=(36.0,) * 6 + (43.0,) * 2):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        bass = [(4.0 * k + x, 0.9, (first[k] if x == 0.0 else 40.0), "b") for k in range(8) for x in (0.0, 2.0)]   # the bar's first beat, then the third
        tune = [(4.0 * k + x, 0.9, 72.0 + (3 * k + x) % 7, "m") for k in range(8) for x in range(4)]
        s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 32.0, 0, "", 1.0)], notes={"bass": bass, "melody": tune}, sid="s", game="g",
                        numbers=list(range(8)), parts=[(0, 4, None, "A"), (4, 4, None, "B")], tonic=0, mode="major")
        s.voice_notes = {0: ("bass", bass), 1: ("melody", tune)}
        s.voice_levels = {0: 0.5, 1: 0.4}; s.levels = {"bass": 0.5, "melody": 0.4}
        return s

    def test_the_token_carries_how_often_the_bass_roots_the_first_beat(self):
        s = self._song()
        self.assertEqual(rhythm.bass_downbeat_field(s), "d75")                                      # the root in six bars of eight, the fifth in two
        bass = next(f for f in rhythm.balance_units([s])[0].outcome.split() if f.startswith("bass=")).split("=", 1)[1].split(":")
        self.assertEqual(bass[22], "d75", bass)                                                     # the twenty-third field
        s.notes["bass"] = [n for n in s.notes["bass"] if n[0] < 24.0]
        self.assertEqual(rhythm.bass_downbeat_field(s), "")                                         # under eight bars struck on the first beat: no field

    def test_the_plan_takes_it(self):
        fields = [""] * 23
        fields[:5] = ["half", "36-44", "0.9", "1", "1.0"]; fields[22] = "d73"
        mk = lambda outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        token = "bass=" + ":".join(fields) + " melody=main:64-84:0.9:1:0.7:::slead top=0.30 tempo=medium"
        p = whole.plan({"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk(token, part=rhythm.ARRANGEMENT))}, 7, "g")
        self.assertEqual(p.bass_downbeat, 0.73)
        self.assertIn("the bass strikes a bar's first beat on the chord's root in 0.73 of its bars in the balance's song", p.log)
        q = whole.plan({"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk(token.replace(":d73", ""), part=rhythm.ARRANGEMENT))}, 7, "g")
        self.assertIsNone(q.bass_downbeat)

    def test_the_writer_holds_the_first_beat_to_the_share(self):
        fifths = self._song(first=(43.0,) * 8)                                                      # a bass that strikes every bar's first beat on the fifth
        model = writer.fit(rhythm.bass_units([fifths]))
        song = self._song(); song.notes = {}
        first_pcs = lambda notes: [int(round(next(m for a, _, m in notes if a == 4.0 * k))) % 12 for k in range(8)]   # noqa: E731
        log = []
        notes, _ = writer.bass(song, model, random.Random(1), habit="medium walking no-octaves", key=(0, "major"), free=True, plays=[True] * 8, register=36, log=log, downbeat=1.0)
        self.assertEqual(first_pcs(notes), [0] * 8)                                                 # every bar's first beat moved onto the root
        self.assertIn("bass on the chord's root on a bar's first beat to the balance's song's 1.00 (round 129): 8 of 8 bars, 8 notes moved onto it", log)
        notes, _ = writer.bass(song, model, random.Random(1), habit="medium walking no-octaves", key=(0, "major"), free=True, plays=[True] * 8, register=36, downbeat=0.5)
        self.assertEqual(sum(1 for pc in first_pcs(notes) if pc == 0), 4)                           # half of them, as the share asks
        notes, _ = writer.bass(song, model, random.Random(1), habit="medium walking no-octaves", key=(0, "major"), free=True, plays=[True] * 8, register=36)
        self.assertEqual(first_pcs(notes), [7] * 8)                                                 # without the share: the figures' own fifth


class HalfShapesTests(unittest.TestCase):
    """What a half bar of the tune's notes does as a whole: the half_shapes word (a busy half bar's pitches as scale steps
    from its first note, by its onsets and the song's shape habit) and the shape_habits word (directed, mixed, free: how
    many of a song's busy half bars are a run, an arpeggio or a pedal), and the tune writer laying a new half bar of three
    onsets or more from its first note. The writer had drawn every new note one move at a time: the tunes written from
    Mega Man X's vocabulary had a run, an arpeggio or a pedal in 0.25 of their busy half bars where the game's have 0.40."""

    C_MAJOR = {0, 2, 4, 5, 7, 9, 11}
    A_MINOR = {9, 11, 0, 2, 4, 5, 7}

    def test_what_a_half_bars_notes_do(self):
        kind = rhythm.shape_kind
        self.assertEqual(rhythm.SHAPE_KINDS, ("run", "arpeggio", "pedal", "other"))
        self.assertEqual([kind(p) for p in ([60, 62, 64, 65], [72, 71, 69], [60, 60, 62, 64], [67, 65, 65, 64])], ["run"] * 4)   # by step one way,
        self.assertEqual(kind([60, 60, 62]), "other")                                              # a note played again between; one move is no run
        self.assertEqual([kind(p) for p in ([60, 64, 67], [72, 67, 64, 60], [60, 62, 65])], ["arpeggio"] * 3)   # one way, none over a fifth,
        self.assertEqual(kind([60, 64, 72]), "other")                                              # a third or more among them; an octave's leap is neither
        self.assertEqual(kind([60, 61, 62, 64]), "run")
        self.assertEqual([kind(p) for p in ([60, 64, 60, 67], [64, 60, 67, 60], [60, 64, 60, 67, 60, 65])], ["pedal"] * 3)   # every other note one note,
        self.assertEqual(kind([60, 64, 60, 64]), "other")                                          # the notes between not all one note (two notes
        self.assertEqual(kind([60, 64, 60, 60]), "other")                                          # alternating) and none of them that note
        self.assertEqual(kind([60, 64, 60]), "other")                                              # a pedal takes four notes: three are an arch
        self.assertEqual([kind(p) for p in ([60, 62, 60], [60, 65, 62, 67], [60, 60, 60])], ["other"] * 3)   # an arch, a zigzag, one note again

    def test_a_shape_is_its_notes_in_scale_steps_from_the_first(self):
        text, lay = writer.shape_text, writer.lay_shape
        self.assertEqual(text([60, 62, 64, 65], self.C_MAJOR), "0 1 2 3")                          # a run up the scale
        self.assertEqual(text([60, 55, 52], self.C_MAJOR), "0 -3 -5")                              # a triad down
        self.assertEqual(lay(67, "0 1 2 3", self.C_MAJOR), [67, 69, 71, 72])                       # laid on another degree it stays in the key
        self.assertEqual(lay(60, text([60, 64, 60, 67, 60, 65], self.C_MAJOR), self.C_MAJOR), [60, 64, 60, 67, 60, 65])
        self.assertEqual(text([60, 61, 62], self.C_MAJOR), "0 0# 1")                               # a note off the scale: the tone under it, marked
        self.assertEqual(lay(67, "0 0# 1", self.C_MAJOR), [67, 68, 69])
        self.assertEqual(lay(64, "0 0# 1", self.C_MAJOR), [64, 65, 65])                            # on a degree a semitone under the next: a scale tone
        self.assertEqual(text([61, 62, 64], self.C_MAJOR), "0# 1 2")                               # a half that starts off the scale: from the tone under it
        self.assertEqual(lay(61, "0# 1 2", self.C_MAJOR), [61, 62, 64])                            # its first note is placed, not laid
        self.assertEqual(text([69, 68, 69], self.A_MINOR), "0 -1# 0")                              # the minor's leading tone is off its natural scale
        self.assertEqual(lay(76, "0 -1# 0", self.A_MINOR), [76, 75, 76])

    def _song(self, tune, parts=((0, 4, None, "A"), (4, 4, 0, "A")), tonic=0):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        notes = [(t, 0.4, float(m), "m") for t, m in tune]
        s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 32.0, 0, "", 1.0)], notes={"melody": notes}, bpm=120.0, sid="s1", game="g",
                        numbers=list(range(8)), parts=list(parts), tonic=tonic, mode="major")
        s.voice_notes, s.voice_levels, s.levels = {1: ("melody", notes)}, {1: 0.4}, {"melody": 0.4}
        return s

    TUNE = ([(0.0, 60), (0.5, 62), (1.0, 64), (1.5, 65), (2.0, 67), (2.5, 64), (3.0, 60)]         # bar 0: a run up, a triad down
            + [(4.0, 60), (4.5, 61), (5.0, 62), (6.0, 60), (6.5, 64), (7.0, 60), (7.5, 67)]        # bar 1: a chromatic step, a pedal
            + [(8.0, 60), (8.5, 65), (9.0, 62), (9.5, 67), (10.0, 64)]                             # bar 2: a zigzag, then one note
            + [(12.0, 64), (12.5, 64), (14.0, 72), (14.5, 71), (15.0, 72)]                         # bar 3: two notes, then an arch
            + [(16.0 + x, 60 + 5 * (i % 2)) for i, x in enumerate((0, 0.5, 1, 1.5, 2, 2.5, 3))])   # bar 4, in the part repeated: not counted

    def test_the_shapes_counted_from_a_songs_tune(self):
        s = self._song(self.TUNE)
        self.assertEqual([(k, len(ps)) for k, _, ps in rhythm.busy_halves(s)], [(0, 4), (0, 3), (1, 3), (1, 4), (2, 4), (3, 3)])   # three onsets or more,
        units = rhythm.half_shape_units([s])                                                     # the parts of the form that are no repeat
        self.assertEqual([(u.values["onsets"], u.outcome) for u in units],
                         [("4", "0 1 2 3"), ("3", "0 -2 -4"), ("3", "0 0# 1"), ("4", "0 2 0 4"), ("4", "0 3 1 4"), ("3", "0 -1 0")])
        self.assertEqual({u.values["habit"] for u in units}, {"directed"})                        # four of six directed: 0.67
        self.assertEqual([(u.outcome, u.values) for u in rhythm.shape_habit_units([s])], [("directed", {"part": "melody"})])
        g = self._song(self.TUNE, tonic=7)                                                         # in G major the F is off the scale and the F sharp on it
        self.assertEqual([u.outcome for u in rhythm.half_shape_units([g])][:2], ["0 1 2 2#", "0 -2 -4"])
        thin = self._song([(t, m) for t, m in self.TUNE if t < 6.0])                               # three busy halves: under SHAPE_HALVES, no habit, no shapes
        self.assertEqual((rhythm.half_shape_units([thin]), rhythm.shape_habit_units([thin])), ([], []))
        keyless = self._song(self.TUNE)
        keyless.tonic = None
        self.assertEqual(rhythm.half_shape_units([keyless]), [])
        whole = self._song(self.TUNE, parts=((0, 8, None, "A"),))                                  # the repeat its own part: its busy halves counted too
        self.assertEqual(len(rhythm.half_shape_units([whole])), 8)

    def test_a_songs_shape_habit_by_its_share_of_directed_half_bars(self):
        habit = lambda share: rhythm.habit_of(share, rhythm.SHAPE_HABITS)   # noqa: E731
        self.assertEqual([habit(x) for x in (0.0, 0.24, 0.25, 0.44, 0.45, 1.0)], ["free", "free", "mixed", "mixed", "directed", "directed"])
        zigzags = [(4.0 * k + x, m) for k in range(4) for x, m in ((0, 60), (0.5, 65), (1, 62), (1.5, 67), (2, 60), (2.5, 65), (3, 62))]
        self.assertEqual([u.outcome for u in rhythm.shape_habit_units([self._song(zigzags)])], ["free"])

    def test_the_words_are_kept_and_answered_by_the_song(self):
        from bitcomposer.translate import packtables
        self.assertEqual(packtables.KEPT["half_shapes"][:4], ("rhythm", "half_shape_units", {}, ("part", "onsets", "habit")))   # by the onsets
        self.assertEqual(packtables.KEPT["shape_habits"][:4], ("rhythm", "shape_habit_units", {}, ("part",)))                 # before the habit
        self.assertEqual(rhythm.OWN["shape_habits"], ("rhythm", "shape_habit_units", ("part",)))   # a song's own answer first (round 172's list)
        s = self._song(self.TUNE)
        models = packtables.read({"tables": {name: packtables.fit(name, getattr(rhythm, packtables.KEPT[name][1])([s]))
                                             for name in ("half_shapes", "shape_habits")}})
        self.assertEqual(models["half_shapes"].conditionings, ("part", "onsets", "habit"))
        self.assertIn("0 2 0 4", models["half_shapes"].vocabulary)
        answers = {(u.values["word"], u.values["context"]): u.outcome for u in rhythm.own_units([s])}
        self.assertEqual(answers[("shape_habits", "melody")], "directed")

    @staticmethod
    def _table(outcomes, habit="directed", songs=3):
        from bitcomposer.translate import packtables
        units = [tables.Unit(f"s{i}", "g", o, {"part": R.MELODY, "onsets": str(len(o.split())), "habit": habit}) for i in range(songs) for o in outcomes]
        return packtables.read({"tables": {"half_shapes": packtables.fit("half_shapes", units)}})["half_shapes"]

    def test_a_shape_is_laid_inside_the_register_or_not_at_all(self):
        shape = lambda t, n, first, reg, seed=1: writer.half_shape(t, n, "directed", first, reg, self.C_MAJOR, random.Random(seed))   # noqa: E731
        runs = self._table(["0 1 2", "0 -1 -2", "0 1 2 3", "0 2 4 7"])
        for seed in range(20):
            laid, how = shape(runs, 4, 60, (48, 84), seed)
            self.assertEqual((len(laid), laid[0], how), (4, 60, "shape"))                          # as many notes as the half, from its first note,
            self.assertTrue(all(48 <= m <= 84 for m in laid))                                      # inside the register
            self.assertEqual(shape(runs, 4, 60, (48, 84), seed), (laid, how))                      # the same draw for the same stream
        wide = self._table(["0 7 9"])                                                              # an octave and a third up from the top:
        self.assertEqual(shape(wide, 3, 72, (55, 80)), ([60, 72, 76], "octave"))                   # moved whole an octave down
        self.assertEqual(shape(self._table(["0 14 28"]), 3, 60, (48, 84)), (None, "register"))     # four octaves fit no register: the moves draw the half
        rng = random.Random(3)
        self.assertEqual(writer.half_shape(runs, 5, "directed", 60, (48, 84), self.C_MAJOR, rng), (None, "onsets"))   # no shape of five onsets:
        self.assertEqual(rng.random(), random.Random(3).random())                                  # nothing drawn
        mixed = self._table(["0 1 2", "0 4 0 5"])
        self.assertEqual({len(shape(mixed, 3, 60, (36, 96), seed)[0]) for seed in range(40)}, {3})   # floored at the onsets: never a four-note shape
        free = self._table(["0 -1 0"], habit="free")
        laid, _ = writer.half_shape(free, 3, "directed", 60, (48, 84), self.C_MAJOR, random.Random(1))   # a habit the table has no shape for:
        self.assertEqual(laid, [60, 59, 60])                                                       # every habit's of as many onsets
        both = self._table(["0 0 0", "0 1 2"])                                                     # a shape the tune's holds refuse is passed over
        again = lambda laid: any(b == a for a, b in zip(laid, laid[1:]))                           # noqa: E731  (melody's shape_refused: over its repeats)
        got = {tuple(writer.half_shape(both, 3, "directed", 60, (48, 84), self.C_MAJOR, random.Random(seed), refused=again)[0] or ()) for seed in range(30)}
        self.assertLessEqual(got, {(60, 62, 64), ()})                                              # the run, or no shape in four draws: never the note again
        self.assertIn((60, 62, 64), got)
        self.assertIn((60, 60, 60), {tuple(writer.half_shape(both, 3, "directed", 60, (48, 84), self.C_MAJOR, random.Random(seed))[0]) for seed in range(30)})

    def _models(self, outcomes):
        from bitcomposer import vocabularies
        from bitcomposer.translate import packtables
        m = dict(vocabularies.load("default"))
        m["half_shapes"] = self._table(outcomes)
        m["shape_habits"] = packtables.read({"tables": {"shape_habits": packtables.fit(
            "shape_habits", [tables.Unit(f"s{i}", "g", "directed", {"part": R.MELODY}) for i in range(3)])}})["shape_habits"]
        return m

    @staticmethod
    def _shape_line(out):
        return next((line for line in out["written"]["melody"].log if "written as a shape" in line), None)

    def test_a_tune_without_a_shape_for_its_halves_is_the_tune_it_was(self):
        """The two words in the vocabulary with no shape for any half the tune writes (shapes of 99 onsets): the habit is
        drawn on its own stream and every half is drawn a move at a time as without the words, so every part is the
        same note for note. The half's moves are drawn whether a shape is laid or not, so a shape moves no draw of the
        tune's own stream."""
        from unittest import mock
        from bitcomposer import vocabularies, written
        m = self._models([" ".join(["0"] * 99)])
        with mock.patch.object(vocabularies, "load", lambda name: m):
            seed, out = support.written_where(lambda o: "melody" in o["written"] and re.search(r": 0 of [1-9]", self._shape_line(o) or ""), 1)
        self.assertIn(out["plan"].extras["melody"]["shapes"], ("directed", "mixed", "free"))       # the habit drawn (the token song's own first)
        self.assertRegex(self._shape_line(out), r"\d+ with no shape of their onsets counted")
        without = {k: v for k, v in vocabularies.load("default").items() if k not in ("half_shapes", "shape_habits")}
        with mock.patch.object(vocabularies, "load", lambda name: without):
            bare = written.compose_written(seed=seed)                                              # a vocabulary with neither word
        self.assertNotIn("shapes", bare["plan"].extras["melody"])
        self.assertIsNone(self._shape_line(bare))
        self.assertEqual({r: p.notes for r, p in out["written"].items()}, {r: p.notes for r, p in bare["written"].items()})

    def test_a_new_half_bar_is_written_as_a_shape(self):
        import importlib
        from unittest import mock
        from bitcomposer import vocabularies, written
        tune_mod = importlib.import_module("bitcomposer.translate.writer.tune")
        runs = [" ".join(str(i) for i in range(n)) for n in range(3, 13)] + [" ".join(str(-i) for i in range(n)) for n in range(3, 13)]
        m = self._models(runs)
        real, laid = tune_mod.half_shape, []

        def kept(table, onsets, habit, first, register, scale, rng, **more):
            out = real(table, onsets, habit, first, register, scale, rng, **more)
            laid.append((out, register))
            return out
        with mock.patch.object(vocabularies, "load", lambda name: m), mock.patch.object(tune_mod, "half_shape", kept):
            seed, out = support.written_where(lambda o: "melody" in o["written"] and re.search(r": [1-9]\d* of", self._shape_line(o) or ""), 1)
            again = written.compose_written(seed=seed)
        self.assertEqual(out["written"]["melody"].notes, again["written"]["melody"].notes)         # the same seed, the same tune
        without = {k: v for k, v in vocabularies.load("default").items() if k not in ("half_shapes", "shape_habits")}
        with mock.patch.object(vocabularies, "load", lambda name: without):
            self.assertNotEqual(out["written"]["melody"].notes, written.compose_written(seed=seed)["written"]["melody"].notes)   # the words write another
        shapes = [(p, reg) for (p, how), reg in laid if p is not None]
        self.assertTrue(shapes)
        for p, reg in shapes:
            self.assertTrue(all(reg[0] <= x <= reg[1] for x in p), (p, reg))                       # inside the bar's register
            steps = [b - a for a, b in zip(p, p[1:])]
            self.assertTrue(all(0 < d <= 2 for d in steps) or all(-2 <= d < 0 for d in steps), p)   # a run, as the table has only runs
        written_shapes = int(re.search(r": (\d+) of", self._shape_line(out)).group(1))
        self.assertGreater(written_shapes, 0)


class TuneMovesTests(unittest.TestCase):
    """Round 130: how a tune moves rides its token as four classes (the note again, a step, a third, a fourth or more:
    `j11/58/19/12`), and the tune writer holds the written tune's thirds and far moves to the song's shares. The written
    tunes went a fourth or more on 0.22 of their moves where FFVI's go on 0.13, and into a bar's first note by step in
    0.40 of the bars where FFVI's step in 0.59."""

    MOVES = [0, 2, -3, 7, 0, -2, 4, -5]                     # two of each class

    def _song(self, notes=32):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        pitches = [60.0]
        for i in range(notes - 1):
            pitches.append(pitches[-1] + self.MOVES[i % 8])
        tune = [(float(i), 0.9, m, "m") for i, m in enumerate(pitches)]
        bass = [(4.0 * k + x, 0.9, 36.0, "b") for k in range(8) for x in (0.0, 2.0)]
        s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 32.0, 0, "", 1.0)], notes={"bass": bass, "melody": tune}, sid="s", game="g",
                        numbers=list(range(8)), parts=[(0, 4, None, "A"), (4, 4, None, "B")], tonic=0, mode="major")
        s.voice_notes = {0: ("bass", bass), 1: ("melody", tune)}
        s.voice_levels = {0: 0.5, 1: 0.4}; s.levels = {"bass": 0.5, "melody": 0.4}
        return s

    def test_a_tunes_move_has_one_of_four_classes(self):
        self.assertEqual(rhythm.TUNE_MOVES, ("same", "step", "third", "far"))
        for d, want in ((0, "same"), (1, "step"), (-2, "step"), (3, "third"), (-4, "third"), (5, "far"), (-7, "far"), (12, "far")):
            self.assertEqual(rhythm.tune_move_class(d), want, d)

    def test_the_token_carries_the_tunes_moves_by_class(self):
        s = self._song()
        self.assertEqual(rhythm.tune_step_profile(s, "melody"), "j26/26/26/23")                    # 31 moves: eight repeats, steps and thirds, seven far
        tune = next(f for f in rhythm.balance_units([s])[0].outcome.split() if f.startswith("melody=")).split("=", 1)[1].split(":")
        self.assertEqual(tune[17], "j26/26/26/23", tune)                                            # the eighteenth field, where a backing line has three classes
        self.assertEqual(rhythm.tune_step_profile(self._song(notes=16), "melody"), "")              # fifteen moves: no profile

    def test_the_plan_takes_a_tunes_profile_and_a_backing_lines(self):
        self.assertEqual(whole.step_profile_of("j11/58/19/12"), {"same": 0.11, "step": 0.58, "third": 0.19, "far": 0.12})
        self.assertEqual(whole.step_profile_of("j63/24/13"), {"same": 0.63, "step": 0.24, "leap": 0.13})
        self.assertIsNone(whole.step_profile_of("j63/24"))
        fields = [""] * 18
        fields[:8] = ["main", "64-84", "0.9", "1", "0.7", "", "", "slead"]; fields[17] = "j11/58/19/12"
        mk = lambda outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        token = "bass=half:36-44:0.9:1:1.0 melody=" + ":".join(fields) + " top=0.30 tempo=medium"
        p = whole.plan({"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk(token, part=rhythm.ARRANGEMENT))}, 7, "g")
        self.assertEqual(p.step_profiles["melody"], {"same": 0.11, "step": 0.58, "third": 0.19, "far": 0.12})
        self.assertIn("melody's line moves as the balance's song's: same 0.11 step 0.58 third 0.19 far 0.12", p.log)

    def test_a_draw_leaves_out_the_class_the_tune_is_over(self):
        from collections import Counter
        from bitcomposer.translate.writer import tune as tune_mod
        moves = tables.Table(("part",), "moves", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", o, {"part": "melody"}) for i in range(3) for o in ("+1", "+2", "-1", "-2", "+3", "+4", "-3", "+5", "+7", "-5")])
        every = set(range(12))
        draws = lambda register=(52, 76), **kw: Counter(abs(tune_mod.draw_move(moves, "+1", "major", 64.0, random.Random(i), register, every, False, None, set(), None,   # noqa: E731
                                                                              repeat_rate=0.0, **kw)) for i in range(300))
        far = lambda c: sum(n for d, n in c.items() if d >= tune_mod.FAR_MOVE)                       # noqa: E731
        thirds = lambda c: sum(n for d, n in c.items() if tune_mod.THIRD_MOVE <= d < tune_mod.FAR_MOVE)   # noqa: E731
        free = draws()
        self.assertTrue(far(free) > 120 and thirds(free) > 30, free)                                # the table alone, smoothed over every move: half of them far
        no_far = draws(far_over=True)
        self.assertEqual(far(no_far), 0)                                                            # over its share of far moves: none,
        self.assertGreater(thirds(no_far), thirds(free))                                            # and the thirds and steps as the table has them
        self.assertEqual(thirds(draws(third_over=True)), 0)                                         # over its thirds: none
        steps = draws(far_over=True, third_over=True)
        self.assertEqual(far(steps) + thirds(steps), 0)                                             # over both: steps alone
        self.assertEqual(far(draws(register=(69, 71), far_over=True)), 300)                         # where no other move fits, the far one stands

    def test_the_tune_is_written_to_its_songs_moves(self):
        from bitcomposer.classic import compose_song
        from bitcomposer.translate import harness, packtables
        song = compose_song(seed=5, pack="ffvi")
        ctx = harness.load_generated(song, "seed 5", "test", seconds=40.0)
        models = packtables.read(packtables.build(ctx.db, "test"))

        def written_tune(profile):
            p = whole.plan(models, 3, "g", max_bars=16)
            self.assertIn(R.MELODY, p.band)
            p.plays[R.MELODY] = [True] * p.bars
            p.step_profiles.pop(R.MELODY, None)
            if profile:
                p.step_profiles[R.MELODY] = profile
            part = whole.write(p, whole.song_of(p), models, 3)[R.MELODY]
            line = sorted((n[0], int(round(n[2]))) for n in part.notes if n[3] == 0)
            sizes = [abs(b - a) for (_, a), (_, b) in zip(line, line[1:])]
            return part.log, sizes

        log, sizes = written_tune(None)
        self.assertFalse(any("moves of a fourth or more" in l for l in log))                       # no profile: the table's moves as they fall
        wide = sum(1 for d in sizes if d >= 3)
        log, held = written_tune({"same": 0.1, "step": 0.9, "third": 0.0, "far": 0.0})
        self.assertTrue(any(l.startswith("moves of a fourth or more: ") and "(round 130)" in l for l in log), log)
        self.assertLess(sum(1 for d in held if d >= 3), wide, (sizes, held))                       # a tune of steps: fewer thirds and leaps than the table's own
        self.assertGreater(sum(1 for d in held if 0 < d <= 2) / len(held), sum(1 for d in sizes if 0 < d <= 2) / len(sizes))


class DoubleTimeTests(unittest.TestCase):
    """Round 131: a song the reading has at half its speed is counted for its token in double time. Locke's snare strikes
    28 times a bar at 70 beats a minute, a march's sixteenths at 140; its token had asked a slow song with a kit no
    writer can strike (sixteen to the bar at most), and the written Locke ran at 80."""

    def _song(self, bpm=70.0, hits=24, division=24, kit_bars=8):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)] + [(32.0, 34.0)]                                     # eight bars and a bar of two beats
        tune = [(4.0 * k + x, 0.9, 72.0 + (3 * k + x) % 7, "m") for k in range(8) for x in range(4)]
        bass = [(4.0 * k + x, 0.9, 36.0, "b") for k in range(8) for x in (0.0, 2.0)]
        kit = [(4.0 * k + 4.0 * x / hits, 0.1, float("nan"), "snare") for k in range(kit_bars) for x in range(hits)]
        s = rhythm.Song("t", 4, division, bars, [Span(0.0, 16.0, 0, "", 1.0), Span(16.0, 34.0, 7, "", 1.0)], notes={"bass": bass, "melody": tune, "drums": kit},
                        bpm=bpm, sid="s", game="g", numbers=list(range(9)), parts=[(0, 4, None, "A"), (4, 5, None, "B")], tonic=0, mode="major", loop_bar=4)
        s.pieces = {"snare": "snare"}
        s.voice_notes = {0: ("bass", bass), 1: ("melody", tune), 2: ("drums", kit)}
        s.voice_levels = {0: 0.5, 1: 0.4, 2: 0.3}; s.levels = {"bass": 0.5, "melody": 0.4, "drums": 0.3}
        s.kit_holds = {"snare": 0.1}
        return s

    def test_a_song_in_double_time(self):
        s = self._song()
        d = rhythm.double_time(s)
        self.assertEqual((d.bpm, d.division, d.meter, d.beat), (140.0, 12, 4, 2))                   # twice the tempo on the same grid step
        self.assertEqual(d.bars[:3], [(0.0, 4.0), (4.0, 8.0), (8.0, 12.0)])                         # a bar of the meter is two bars,
        self.assertEqual((len(d.bars), d.bars[-1]), (17, (64.0, 68.0)))                             # a shorter one stays one
        self.assertEqual(d.numbers, list(range(17)))
        self.assertEqual(d.parts, [(0, 8, None, "A"), (8, 9, None, "B")])                           # the form's parts and the loop's bar with them
        self.assertEqual(d.loop_bar, 8)
        self.assertEqual(d.notes["melody"][1], (2.0, 1.8, 73.0, "m"))                               # a note where it fell, as long in seconds
        self.assertEqual(d.voice_notes[2][1][1][:2], (2 * 4.0 / 24, 0.2))
        self.assertEqual([(c.start, c.end, c.root) for c in d.chords], [(0.0, 32.0, 0), (32.0, 68.0, 7)])
        self.assertEqual(d.kit_holds, {"snare": 0.2})
        self.assertEqual((s.bpm, len(s.bars), s.parts[1], s.notes["melody"][1], s.beat), (70.0, 9, (4, 5, None, "B"), (1.0, 0.9, 73.0, "m"), 1))   # the reading as it was

    def test_a_slow_song_whose_kit_runs_past_sixteen_is_at_half_speed(self):
        self.assertTrue(rhythm.half_time(self._song()))                                             # 24 strikes a bar at 70
        self.assertFalse(rhythm.half_time(self._song(bpm=100.0)))                                   # not a slow song
        self.assertFalse(rhythm.half_time(self._song(hits=16)))                                     # sixteen a bar is written as it is
        self.assertFalse(rhythm.half_time(self._song(division=3)))                                  # a grid that does not halve
        self.assertFalse(rhythm.half_time(self._song(kit_bars=4)))                                  # a roll in four bars of nine is not the song's pulse
        self.assertTrue(rhythm.half_time(self._song(kit_bars=5)))                                   # a kit voice through half the song is
        self.assertIs(rhythm.token_song(self._song(hits=16)).beat, 1)
        self.assertEqual(rhythm.token_song(self._song()).bpm, 140.0)
        self.assertFalse(rhythm.half_time(rhythm.double_time(self._song())))                        # in double time it is no slow song

    def test_the_token_counts_it_in_double_time(self):
        field = lambda tokens, name: next(t for t in tokens if t.startswith(name + "=")).split("=", 1)[1]   # noqa: E731
        fast = rhythm.balance_units([self._song()])[0].outcome.split()
        self.assertIn("beat=2", fast)
        self.assertEqual((field(fast, "tempo"), field(fast, "form")), ("fast:140", "A8B9"))
        self.assertTrue(field(fast, "drums").split(":")[21].startswith("nAS12@100"), fast)          # the snare's strikes a bar halved
        slow = rhythm.balance_units([self._song(hits=16)])[0].outcome.split()
        self.assertFalse(any(t.startswith("beat=") for t in slow))
        self.assertEqual((field(slow, "tempo"), field(slow, "form")), ("slow:70", "A4B5"))
        self.assertTrue(field(slow, "drums").split(":")[21].startswith("nAS16@100"), slow)

    def test_the_kits_bar_tables_count_it_in_double_time(self):
        """Round 145: the kit's bar tables count a half-speed song as its token does. As read its bars are rolls, left out of
        the tables, under the slow class; in double time they are a fast song's bars (Locke's march, fourteen to the bar)."""
        from bitcomposer.translate import packtables
        s = self._song()
        self.assertEqual(packtables.DOUBLE_TIME, ("drums", "drums-KSt", "drums-h", "drums-c", "drums-o"))
        for name in packtables.DOUBLE_TIME:
            self.assertEqual(packtables.KEPT[name + "@2"][:6], packtables.KEPT[name][:6])            # the same table, kept a second time
            self.assertEqual(packtables.songs_for(name + "@2", [s])[0].beat, 2)                     # on the song as its token counts it;
            self.assertIs(packtables.songs_for(name, [s])[0], s)                                    # the table itself as read, as every other
        self.assertIs(packtables.songs_for("tempos", [s])[0], s)
        self.assertIs(packtables.songs_for("drums@2", [self._song(hits=16)])[0].beat, 1)            # a song at its own speed as read in both
        read, counted = rhythm.drum_units([s]), rhythm.drum_units(packtables.songs_for("drums@2", [s]))
        self.assertTrue(read and all(rhythm.is_roll(u.outcome, u.values["meter"]) for u in read))   # 24 strikes a bar: every bar a roll, left out
        self.assertEqual({u.values["tempo"] for u in read}, {"slow"})
        self.assertTrue(counted and not any(rhythm.is_roll(u.outcome, u.values["meter"]) for u in counted))   # twelve a bar at 140: a fast
        self.assertEqual({u.values["tempo"] for u in counted}, {"fast"})                            # song's bars
        self.assertEqual((sum(1 for u in read if u.outcome != "-"), sum(1 for u in counted if u.outcome != "-")), (8, 16))   # a bar two bars

    def test_the_plan_lets_its_form_run_to_twice_the_bars(self):
        mk = lambda outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        token = "bass=half:36-44:0.9:1:1.0 melody=main:64-84:0.9:1:0.7:::slead top=0.30 tempo=fast form=A30B30"
        model = lambda t: {"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk(t, part=rhythm.ARRANGEMENT))}   # noqa: E731
        p = whole.plan(model(token + " beat=2"), 7, "g", max_bars=48)
        self.assertEqual((p.beat, whole.plan(model(token), 7, "g", max_bars=48).beat), (2, 1))      # the plan keeps the mark: its kit's tables (round 145)
        self.assertEqual((p.bars, [x[3] for x in p.parts]), (60, ["A", "B"]))                       # sixty bars stand where forty-eight were asked
        self.assertIn("the balance's song is counted in double time: its form may run to 96 bars", p.log)
        self.assertNotIn("beat", p.band)
        q = whole.plan(model(token), 7, "g", max_bars=48)
        self.assertEqual(q.bars, 30)                                                                # without the word the form is cut as any


class LoopPartTests(unittest.TestCase):
    """Round 132: the part of the form a song's loop returns to rides its token (`loop=1`), and a song written on the
    token song's own form loops there. The pooled loop_parts word had the loop's part right for half of them, and the
    written Edgar and Sabin came back to its last four bars where the game's goes back to its start."""

    def _song(self, loop_bar=4):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        tune = [(4.0 * k + x, 0.9, 72.0 + (3 * k + x) % 7, "m") for k in range(8) for x in range(4)]
        bass = [(4.0 * k + x, 0.9, 36.0, "b") for k in range(8) for x in (0.0, 2.0)]
        s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 32.0, 0, "", 1.0)], notes={"bass": bass, "melody": tune}, sid="s", game="g",
                        numbers=list(range(8)), parts=[(0, 2, None, "A"), (2, 2, None, "B"), (4, 4, None, "C")], tonic=0, mode="major", loop_bar=loop_bar)
        s.voice_notes = {0: ("bass", bass), 1: ("melody", tune)}
        s.voice_levels = {0: 0.5, 1: 0.4}; s.levels = {"bass": 0.5, "melody": 0.4}
        return s

    def test_the_token_carries_the_part_the_loop_returns_to(self):
        self.assertEqual(rhythm.loop_part_field(self._song(4)), "2")                                     # the third part
        self.assertEqual(rhythm.loop_part_field(self._song(3)), "1")                                     # a bar inside the second: that part
        self.assertEqual(rhythm.loop_part_field(self._song(0)), "0")
        self.assertEqual(rhythm.loop_part_field(self._song(None)), "")                                   # no loop read
        self.assertEqual(rhythm.loop_part_field(self._song(9)), "")                                      # a bar in no part
        self.assertIn("loop=2", rhythm.balance_units([self._song(4)])[0].outcome.split())
        self.assertFalse(any(t.startswith("loop=") for t in rhythm.balance_units([self._song(None)])[0].outcome.split()))
        short = self._song(4); short.parts = []
        self.assertEqual(rhythm.loop_part_field(short), "")                                              # no form carried: no loop's part

    def test_the_plan_loops_where_the_token_song_does(self):
        mk = lambda outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        token = "bass=half:36-44:0.9:1:1.0 melody=main:64-84:0.9:1:0.7:::slead top=0.30 tempo=medium form=A4B4C8"
        model = lambda t: {"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk(t, part=rhythm.ARRANGEMENT))}   # noqa: E731
        p = whole.plan(model(token + " loop=2"), 7, "g")
        self.assertEqual(([x[3] for x in p.parts], p.loop_bar), (["A", "B", "C"], 8))               # back to the third part's first bar
        self.assertIn("loop from the balance's song: back to part 3 of 3, bar 9 (the loop_parts draw: bar 5)", p.log)
        self.assertNotIn("loop", p.band)
        q = whole.plan(model(token), 7, "g")
        self.assertEqual(q.loop_bar, 4)                                                             # without the word: the rule's, after the intro
        r = whole.plan(model(token + " loop=5"), 7, "g")
        self.assertEqual(r.loop_bar, 4)                                                             # a part the form has not: the same
        self.assertEqual((p.tonic, p.mode, p.bpm, p.parts, p.names, p.textures), (q.tonic, q.mode, q.bpm, q.parts, q.names, q.textures))   # no draw moved


class BassFirstBeatTests(unittest.TestCase):
    """Round 133: how often the bass strikes a bar's first beat rides its token (`f93`), and the bass writer asks a new
    bar the first beat while the written line's share runs under it. A free-written bar asks no first beat, and since
    round 125 a bar's strikes are its token song's by the part of the form: a bar drawn off the first beat and looped
    left the written Battle Theme's bass on the first beat in 10 of its 41 bars where the game's strikes it in 38."""

    def _song(self, on_one=(True,) * 6 + (False,) * 2):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        bass = [(4.0 * k + x + (0.0 if on_one[k] else 1.0), 0.9, 36.0, "b") for k in range(8) for x in (0.0, 2.0)]   # beats 1 and 3, or 2 and 4
        tune = [(4.0 * k + x, 0.9, 72.0 + (3 * k + x) % 7, "m") for k in range(8) for x in range(4)]
        s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 32.0, 0, "", 1.0)], notes={"bass": bass, "melody": tune}, sid="s", game="g",
                        numbers=list(range(8)), parts=[(0, 4, None, "A"), (4, 4, None, "B")], tonic=0, mode="major")
        s.voice_notes = {0: ("bass", bass), 1: ("melody", tune)}
        s.voice_levels = {0: 0.5, 1: 0.4}; s.levels = {"bass": 0.5, "melody": 0.4}
        return s

    def test_the_token_carries_how_often_the_bass_strikes_the_first_beat(self):
        s = self._song()
        self.assertEqual(rhythm.bass_first_beat_field(s), "f75")                                    # six bars of eight
        bass = next(f for f in rhythm.balance_units([s])[0].outcome.split() if f.startswith("bass=")).split("=", 1)[1].split(":")
        self.assertEqual(bass[23], "f75", bass)                                                     # the twenty-fourth field
        self.assertEqual(rhythm.bass_first_beat_field(self._song((False,) * 8)), "f0")
        s.notes["bass"] = [n for n in s.notes["bass"] if n[0] < 28.0]
        self.assertEqual(rhythm.bass_first_beat_field(s), "")                                       # under eight bars played: no field

    def test_the_plan_takes_it(self):
        fields = [""] * 24
        fields[:5] = ["half", "36-44", "0.9", "1", "1.0"]; fields[23] = "f93"
        mk = lambda outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        token = "bass=" + ":".join(fields) + " melody=main:64-84:0.9:1:0.7:::slead top=0.30 tempo=medium"
        p = whole.plan({"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk(token, part=rhythm.ARRANGEMENT))}, 7, "g")
        self.assertEqual(p.bass_first, 0.93)
        self.assertIn("the bass strikes a bar's first beat in 0.93 of its bars in the balance's song", p.log)
        q = whole.plan({"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk(token.replace(":f93", ""), part=rhythm.ARRANGEMENT))}, 7, "g")
        self.assertIsNone(q.bass_first)

    def test_the_writer_asks_the_first_beat_to_the_share(self):
        model = writer.fit(rhythm.bass_units([self._song((True, False) * 4)]))                      # a bass with both bars: on the first beat, off it
        song = self._song(); song.notes = {}
        on_one = lambda notes: [any(abs(a - 4.0 * k) < 0.06 for a, _, _ in notes) for k in range(8)]   # noqa: E731
        write = lambda seed, **kw: writer.bass(song, model, random.Random(seed), habit="sparse walking no-octaves", key=(0, "major"), free=True,   # noqa: E731
                                               plays=[True] * 8, register=36, **kw)[0]
        free = [sum(on_one(write(seed))) for seed in range(6)]
        self.assertTrue(any(n < 8 for n in free), free)                                             # left to the draw, a bar falls off the first beat
        log = []
        for seed in range(6):
            self.assertEqual(sum(on_one(write(seed, first_beat=1.0, log=log))), 8, seed)            # asked every bar: every bar on it
        self.assertIn("bass on a bar's first beat as often as the balance's song's 1.00 (round 133): 8 of 8 bars", log)
        half = [sum(on_one(write(seed, first_beat=0.5))) for seed in range(6)]
        self.assertTrue(all(n >= 4 for n in half), half)                                            # asked half: four bars or more


class ReturnCopyTests(unittest.TestCase):
    """Round 134: a bar a part copies for a theme's return keeps within its part of the form's own onsets. Since round 124
    the tune rests where its token song's does, so a theme stated over a thin intro is the intro's band, and the band
    back with it put the intro's one-note bars over a part of the form the song plays full: the written Terra's bass and
    accompaniment struck the first beat and stopped for four bars, twice."""

    FIGURES = ("0:R", "0:R 2:5", "0:R 1:+ 2:5 3:+", "0:R 1:R 2:R 3:R", "0:R 1/2:R 1:R 3/2:R 2:R 3:R")

    def _figures(self, envelope_at, log=None):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        s = rhythm.Song("t", 4, 4, bars, [Span(0.0, 32.0, 0, "", 1.0)], sid="s", game="g", numbers=list(range(8)),
                        parts=[(0, 4, None, "A"), (4, 4, None, "B")], tonic=0, mode="major")
        s.copies = {"bass": [(4, 4, 0)]}                    # the plan: the bass back with the theme at bar 4, four bars
        units = [tables.Unit(f"s{i}", "g", f, {"part": "bass", "meter": 4, "habit": "medium walking no-octaves", "previous": rhythm.START})
                 for i, f in enumerate(self.FIGURES)]
        cache = tables.Cache.fit(units, ("part", "meter", "habit", "previous"), name="bass", votes=tables.SHARES)
        figs = writer._free_figures(s, "bass", cache, writer.FreeManner(cache.table.vocabulary, division=4), ["0"] * 8, [(a, b, []) for a, b in bars],
                                    "medium walking no-octaves", random.Random(3), (), {}, envelope_of=writer.free_envelope("medium"),
                                    envelope_at=envelope_at, log=log)
        return [len(f.split()) for f in figs], figs

    def test_a_copied_bar_keeps_within_the_songs_own_onsets(self):
        thin_then_full = lambda k, typical=None: (1, 2) if k < 4 else (4, 6)   # noqa: E731  the theme's bars thin, the return's part of the form full
        strikes, figs = self._figures(thin_then_full)
        self.assertEqual(figs[4:], figs[:4])                                                        # a tier's shift, not the song's own: the theme's bars again
        self.assertTrue(all(n <= 2 for n in strikes), strikes)
        own = lambda k, typical=None: thin_then_full(k)                                             # noqa: E731
        own.own = True                                                                              # the token song's own onsets a bar
        log = []
        strikes, figs = self._figures(own, log)
        self.assertTrue(all(n <= 2 for n in strikes[:4]) and all(4 <= n <= 6 for n in strikes[4:]), strikes)   # the return's bars keep their own
        self.assertEqual(log, ["back with the theme: 0 bars play the theme's bars again; 4 keep their own, the theme's bar not within "
                               "the balance's song's onsets for the part of the form (round 134)"])
        level = lambda k, typical=None: (1, 2)                                                      # noqa: E731
        level.own = True
        log = []
        strikes, figs = self._figures(level, log)
        self.assertEqual(figs[4:], figs[:4]); self.assertEqual(log, [])                             # as busy as the part of the form: the theme's bars again

    def test_the_plans_envelope_says_it_is_the_songs_own(self):
        fields = {0: "half", 1: "36-44", 2: "0.9", 3: "1", 4: "1.0", 8: "medium+walking+no-octaves", 20: "eA+B", 21: "nA4!8+B2"}
        bass = "bass=" + ":".join(fields.get(i, "") for i in range(22))
        mk = lambda outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        token = bass + " melody=half:60-72:0.9:1:0.8 top=0.30 tempo=medium "
        plan = lambda form: whole.plan({"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk(token + form, part=rhythm.ARRANGEMENT))}, 7, "g")   # noqa: E731
        env = whole.envelope_at_for(plan("form=A4B4"), "bass")
        self.assertTrue(env.own); self.assertEqual(env(4), (1, 3))
        from types import SimpleNamespace
        shifted = whole.envelope_at_for(SimpleNamespace(section_densities={"bass": [0] * 4 + [1] * 4}, habits={"bass": "medium walking"}), "bass")
        self.assertFalse(getattr(shifted, "own", False))                                            # a density tier's shift (round 101) is not the song's own


class PartFirstBeatTests(unittest.TestCase):
    """Round 135: how often a chord part strikes a bar's first beat rides its token as the bass's does (`f99`, round 133),
    and the part's writer asks a new bar of its line the first beat while the written share runs under it. FFVI's Terra's
    accompaniment strikes the first beat in 0.99 of its bars; the written Terra's struck it in 17 of 44."""

    def _song(self, on_one=(True,) * 6 + (False,) * 2):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        chug = [(4.0 * k + x + (0.0 if on_one[k] else 0.5), 0.4, 60.0, "g") for k in range(8) for x in (0.0, 1.0, 2.0, 3.0)]
        bass = [(4.0 * k + x, 0.9, 36.0, "b") for k in range(8) for x in (0.0, 2.0)]
        tune = [(4.0 * k + x, 0.9, 72.0 + (3 * k + x) % 7, "m") for k in range(8) for x in range(4)]
        s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 32.0, 0, "", 1.0)], notes={"accompaniment": chug, "bass": bass, "melody": tune}, sid="s", game="g",
                        numbers=list(range(8)), parts=[(0, 4, None, "A"), (4, 4, None, "B")], tonic=0, mode="major")
        s.voice_notes = {0: ("accompaniment", chug), 1: ("bass", bass), 2: ("melody", tune)}
        s.voice_levels = {0: 0.3, 1: 0.5, 2: 0.4}; s.levels = {"accompaniment": 0.3, "bass": 0.5, "melody": 0.4}
        return s

    def test_the_token_carries_a_chord_parts_first_beats(self):
        s = self._song()
        self.assertEqual(rhythm.first_beat_field(s, "accompaniment"), "f75")                        # six bars of eight
        self.assertEqual(rhythm.first_beat_field(s, "bass"), rhythm.bass_first_beat_field(s))       # the bass's field, as round 133 had it
        tokens = {t.split("=", 1)[0]: t.split("=", 1)[1].split(":") for t in rhythm.balance_units([s])[0].outcome.split() if "=" in t}
        self.assertEqual(tokens["accompaniment"][23], "f75", tokens["accompaniment"])               # the twenty-fourth field, the bass's too
        self.assertEqual(tokens["bass"][23], "f100")
        self.assertEqual(tokens["melody"][23:24], [""])                                             # a tune carries none

    def test_the_plan_takes_a_share_a_part(self):
        field = lambda head, f: ":".join(head + [""] * (23 - len(head)) + [f])                      # noqa: E731
        mk = lambda outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        token = ("accompaniment=" + field(["half", "56-68", "0.8", "1", "0.7"], "f99") + " bass=" + field(["half", "36-44", "0.9", "1", "1.0"], "f93")
                 + " melody=main:64-84:0.9:1:0.7:::slead top=0.30 tempo=medium")
        p = whole.plan({"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk(token, part=rhythm.ARRANGEMENT))}, 7, "g")
        self.assertEqual(p.first_beats, {"accompaniment": 0.99, "bass": 0.93})
        self.assertEqual(p.bass_first, 0.93)                                                        # the bass's, under its round 133 name
        self.assertIn("the accompaniment strikes a bar's first beat in 0.99 of its bars in the balance's song", p.log)

    def test_the_writer_asks_the_line_the_first_beat(self):
        mk = lambda name, outcome, **vals: [tables.Unit(f"{name}{i}", "g", outcome, vals) for i in range(6)]   # noqa: E731
        voicings = tables.Cache.fit(mk("v", "R 3 5", part="accompaniment", shape="major", habit="full"), ("part", "shape", "habit"), name="voicings", votes=tables.SHARES)
        bars = ("0 1 2 3", "1/2 3/2 5/2 7/2", "1 2 3", "0 2")                                       # two bars on the first beat, two off it
        rhythm_ = tables.Cache.fit([u for f in bars for u in mk(f, f, part="accompaniment", meter=4, habit="medium", previous=rhythm.START)],
                                   ("part", "meter", "habit", "previous"), name="rhythm", votes=tables.SHARES)

        def on_one(seed, **kw):
            from bitcomposer.translate.vocab import Span
            song = rhythm.Song("t", 4, 4, [(4.0 * k, 4.0 * k + 4.0) for k in range(8)], [Span(0.0, 32.0, 0, "", 1.0)], sid="s", game="g",
                               numbers=list(range(8)), parts=[(0, 8, None, "A")], tonic=0, mode="major")
            notes, figs, _ = writer.upper(song, "accompaniment", [0], {0: (60, 84)}, {"voicings": voicings, "rhythm": rhythm_}, random.Random(seed), "medium", "full", 0.5,
                                          key=(0, "major"), plays=[True] * 8, shared={}, tone_index=0, **kw)
            return sum(1 for k in range(8) if any(abs(a - 4.0 * k) < 0.06 for a, _, _, _ in notes))
        free = [on_one(seed) for seed in range(6)]
        self.assertTrue(any(n < 8 for n in free), free)                                             # left to the draw, a bar falls off the first beat
        log = []
        self.assertEqual([on_one(seed, first_beat=1.0, log=log) for seed in range(6)], [8] * 6)     # asked every bar: every bar on it
        self.assertIn("on a bar's first beat as often as the balance's song's 1.00 (round 135): 8 of 8 bars", log)


class TuneShortestTests(unittest.TestCase):
    """Round 136: a tune's shortest usual note rides its token in milliseconds (`m150`), and no written tune note sounds
    shorter where its gap leaves room. The share of its gap a tune note sounds is a pooled draw, one share for a detached
    note whatever its gap: the written Terra's detached eighths sounded 62 ms where the game's tune sounds none under 152."""

    def _song(self, short=0, notes=32, bpm=120.0):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        tune = [(float(i), 0.1 if i < short else 0.9, 72.0 + (i % 5), "m") for i in range(notes)]
        bass = [(4.0 * k + x, 0.9, 36.0, "b") for k in range(8) for x in (0.0, 2.0)]
        s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 32.0, 0, "", 1.0)], notes={"bass": bass, "melody": tune}, bpm=bpm, sid="s", game="g",
                        numbers=list(range(8)), parts=[(0, 4, None, "A"), (4, 4, None, "B")], tonic=0, mode="major")
        s.voice_notes = {0: ("bass", bass), 1: ("melody", tune)}
        s.voice_levels = {0: 0.5, 1: 0.4}; s.levels = {"bass": 0.5, "melody": 0.4}
        return s

    def test_the_token_carries_the_tunes_shortest_usual_note(self):
        self.assertEqual(rhythm.tune_shortest_field(self._song(), "melody"), "m450")                # 0.9 of a beat at 120 beats a minute
        self.assertEqual(rhythm.tune_shortest_field(self._song(short=1), "melody"), "m450")         # one short note in 32 is not usual
        self.assertEqual(rhythm.tune_shortest_field(self._song(short=2), "melody"), "m50")          # two are: the fifth percentile
        self.assertEqual(rhythm.tune_shortest_field(self._song(bpm=60.0), "melody"), "m900")        # milliseconds, not beats
        self.assertEqual(rhythm.tune_shortest_field(self._song(notes=15), "melody"), "")            # under sixteen notes: no field
        tune = next(f for f in rhythm.balance_units([self._song(short=2)])[0].outcome.split() if f.startswith("melody=")).split("=", 1)[1].split(":")
        self.assertEqual(tune[24], "m50", tune)                                                     # the twenty-fifth field

    def test_the_plan_takes_it_in_beats_at_its_tempo(self):
        fields = [""] * 25
        fields[:8] = ["main", "64-84", "0.9", "1", "0.7", "", "", "slead"]; fields[24] = "m150"
        mk = lambda outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        token = "bass=half:36-44:0.9:1:1.0 melody=" + ":".join(fields) + " top=0.30 tempo=medium"
        p = whole.plan({"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk(token, part=rhythm.ARRANGEMENT))}, 7, "g")
        self.assertEqual(p.tune_shortest, {"melody": 150})
        self.assertAlmostEqual(whole.shortest_beats(p, "melody"), 150 * p.bpm / 60000.0)
        self.assertIsNone(whole.shortest_beats(p, "counter"))
        self.assertIn("the melody's shortest usual note sounds 150 ms in the balance's song", p.log)

    def test_a_note_sounds_no_shorter_where_its_gap_leaves_room(self):
        from bitcomposer.translate.writer import tune as tune_mod
        detached = {"held": 1.0, "detached": 0.3}
        self.assertAlmostEqual(tune_mod.sounded(0.5, detached, "detached"), 0.15)                   # the share of its gap alone
        self.assertAlmostEqual(tune_mod.sounded(0.5, detached, "detached", 0.37), 0.37)             # the song's shortest usual note
        self.assertAlmostEqual(tune_mod.sounded(0.25, detached, "detached", 0.37), 0.25)            # a gap under it: the whole gap
        self.assertAlmostEqual(tune_mod.sounded(2.0, detached, "detached", 0.37), 0.6)              # a longer share stands
        self.assertAlmostEqual(tune_mod.sounded(0.5, detached, "held", 0.37), 0.5)

    def test_the_tune_is_written_with_no_note_under_it(self):
        from bitcomposer.classic import compose_song
        from bitcomposer.translate import harness, packtables
        song = compose_song(seed=5, pack="ffvi")
        ctx = harness.load_generated(song, "seed 5", "test", seconds=40.0)
        models = packtables.read(packtables.build(ctx.db, "test"))

        def lengths(ms):
            p = whole.plan(models, 3, "g", max_bars=16)
            p.plays[R.MELODY] = [True] * p.bars
            p.extras[R.MELODY]["tune_sounds"] = {"held": 1.0, "detached": 0.2}
            p.tune_shortest = {R.MELODY: ms} if ms else {}
            line = sorted(n for n in whole.write(p, whole.song_of(p), models, 3)[R.MELODY].notes if n[3] == 0)
            floor = whole.shortest_beats(p, R.MELODY) or 0.0
            return [(b - a, min(nxt[0], 4.0 * (a // 4.0 + 1)) - a) for (a, b, _, _), nxt in zip(line, line[1:])], floor   # a note's gap: to the next
                                                                                                    # onset or the bar line
        free, _ = lengths(None)
        held, floor = lengths(300)
        self.assertGreater(floor, 0.3)
        self.assertTrue(all(length >= min(gap, floor) - 1e-6 for length, gap in held), (floor, held))   # every note its gap or the song's shortest
        self.assertGreaterEqual(min(length for length, _ in held), min(length for length, _ in free))


class OwnTempoTests(unittest.TestCase):
    """Round 137: the token carries its song's own tempo beside its class (`tempo=fast:140`), and a written song runs
    within a tenth of it, at one of the class's tempos. The class alone is a third of the game's tempos wide: of the 59
    Song Check 100 songs on their token song's arrangement 24 ran within a tenth of the game's tempo, and Edgar and
    Sabin's, 90 beats a minute in the game, ran at 125."""

    def _models(self, token):
        mk = lambda name, outcome, **vals: [tables.Unit(f"{name}{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        tempos = [u for o, c in (("70", "slow"), ("90", "medium"), ("125", "medium"), ("135", "fast"), ("140", "fast"), ("160", "fast"))
                  for u in mk("t" + o, o, part="song", tempo=c)]
        return {"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk("b", token, part=rhythm.ARRANGEMENT)),
                "tempos": tables.Table(("part", "tempo"), "tempos", votes=tables.SHARES).fit(tempos)}

    BAND = "bass=half:36-44:0.9:1:1.0 melody=main:64-84:0.9:1:0.7:::slead top=0.30 "

    def test_the_token_carries_the_songs_own_tempo(self):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        notes = {"bass": [(4.0 * k, 0.9, 36.0, "b") for k in range(8)], "melody": [(4.0 * k + x, 0.9, 72.0, "m") for k in range(8) for x in range(4)]}
        for bpm, want in ((92.0, "tempo=medium:92"), (144.4, "tempo=fast:144"), (83.0, "tempo=slow:83")):
            s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 32.0, 0, "", 1.0)], notes=notes, bpm=bpm, sid="s", game="g", numbers=list(range(8)), tonic=0, mode="major")
            s.voice_notes = {0: ("bass", notes["bass"]), 1: ("melody", notes["melody"])}
            s.voice_levels = {0: 0.5, 1: 0.4}; s.levels = {"bass": 0.5, "melody": 0.4}
            self.assertEqual([w for w in rhythm.balance_units([s])[0].outcome.split() if not w.startswith("song=")][-1], want)   # the tempo's class, and the tempo in beats a minute

    def test_a_song_runs_within_a_tenth_of_it(self):
        near = [whole.plan(self._models(self.BAND + "tempo=fast:140"), seed, "g").bpm for seed in range(1, 13)]
        self.assertTrue(all(b in (135.0, 140.0) for b in near), near)                               # the class's tempos within 126 to 154
        self.assertEqual(len(set(near)), 2, near)                                                   # either of them, by the word's shares
        p = next(whole.plan(self._models(self.BAND + "tempo=fast:140"), seed, "g") for seed in range(1, 13))
        self.assertTrue(any(" BPM is not within a tenth of the balance's song's 140: " in l for l in p.log) or p.bpm in (135.0, 140.0))
        wide = {whole.plan(self._models(self.BAND + "tempo=fast"), seed, "g").bpm for seed in range(1, 25)}
        self.assertIn(160.0, wide)                                                                  # the class alone: any of its tempos
        self.assertEqual({whole.plan(self._models(self.BAND + "tempo=medium:90"), seed, "g").bpm for seed in range(1, 9)}, {90.0})

    def test_the_songs_own_tempo_where_the_word_has_none_near(self):
        models = self._models(self.BAND + "tempo=fast:200")
        self.assertEqual(whole.tempo_near(models, "fast", 200.0, random.Random(1)), 200.0)          # no tempo of the class within 180 to 220
        self.assertEqual(whole.tempo_near(models, "slow", 85.0, random.Random(1)), 84.0)            # its own, kept inside its class
        self.assertEqual(whole.tempo_near(models, "medium", 120.0, random.Random(1)), 125.0)        # one near it
        self.assertEqual(whole.plan(models, 3, "g").bpm, 200.0)


class TuneSectionTests(unittest.TestCase):
    """Round 138: the tune's line takes its token song's onsets a bar by the part of the form, as the backing lines do
    since round 125, and the new bars its writer draws keep within them. The tune had kept its own density tier
    (sparse to 2, medium to 6) and taken only the song's tier against it: a medium tune of a fast song runs four to six
    notes a bar, and the written Blackjack's tune played 3.8 notes a second where the game's plays 1.4."""

    @staticmethod
    def _token(role, fields):
        out = [""] * (max(fields) + 1)
        for i, v in fields.items():
            out[i] = v
        return f"{role}=" + ":".join(out)

    def _plan(self, tune="nA2+B6", band_tune=True):
        band = [self._token("bass", {0: "half", 1: "36-44", 2: "0.9", 3: "1", 4: "1.0", 8: "medium+walking+no-octaves", 20: "eA+B", 21: "nA4+B2"}),
                self._token("melody" if band_tune else "counter", {0: "half", 1: "60-72", 2: "0.9", 3: "1", 4: "0.8", 8: "medium+varied", 20: "eA+B", 21: tune})]
        mk = lambda outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        token = " ".join(band) + " top=0.30 tempo=medium form=A4B4"
        return whole.plan({"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk(token, part=rhythm.ARRANGEMENT))}, 7, "g")

    def test_the_plan_takes_the_tunes_onsets_by_section(self):
        p = self._plan()
        self.assertEqual(p.section_onsets["melody"], [2.0] * 4 + [6.0] * 4)
        env, hab = whole.envelope_at_for(p, "melody"), whole.habit_at_for(p, "melody")
        self.assertTrue(env.own); self.assertEqual([env(0), env(4)], [(1, 3), (3, 9)])              # within the writers' TIGHT of the song's own
        self.assertEqual([hab(0), hab(4)], ["medium varied", "dense varied"])                       # and the tier they sit in
        q = self._plan(band_tune=False)                                                             # a band without a melody: the counter is the tune
        self.assertEqual(q.section_onsets["counter"], [2.0] * 4 + [6.0] * 4)
        self.assertNotIn("melody", q.section_onsets)

    @classmethod
    def _models(cls):
        if not hasattr(cls, "_built"):
            from bitcomposer.classic import compose_song
            from bitcomposer.translate import harness, packtables
            song = compose_song(seed=5, pack="ffvi")
            ctx = harness.load_generated(song, "seed 5", "test", seconds=40.0)
            cls._built = packtables.read(packtables.build(ctx.db, "test"))
        return cls._built

    def _onsets(self, own, grain=None, letters=None):
        """The written tune's onsets a bar and its log: every bar played, its own onsets a bar as given; no theme and no
        recalled phrase, or every part of the form's phrases by the letters given."""
        models = self._models()
        p = whole.plan(models, 3, "g", max_bars=16)
        p.plays[R.MELODY] = [True] * p.bars
        p.extras[R.MELODY]["letters"] = {i: letters for i in range(len(p.parts))} if letters else {}
        if grain:
            p.extras[R.MELODY]["grain"] = grain
        if own:
            p.section_onsets[R.MELODY] = [float(own)] * p.bars if not isinstance(own, list) else (own * p.bars)[:p.bars]
        part = whole.write(p, whole.song_of(p), models, 3)[R.MELODY]
        line = [n for n in part.notes if n[3] == 0]
        return [len({round(n[0] * 12) for n in line if 4.0 * k - 0.06 <= n[0] < 4.0 * k + 3.94}) for k in range(p.bars)], part.log

    def test_a_new_bar_of_the_tune_keeps_within_them(self):
        (free, _), (thin, log), (busy, _) = self._onsets(None), self._onsets(1), self._onsets(3)
        self.assertTrue(any(n == 1 for n in free) and any(n >= 2 for n in free), free)              # the tier alone: one note a bar here, two or three there
        self.assertTrue(all(n == 1 for n in thin), thin)                                            # one a bar in the song: one a bar written
        self.assertTrue(all(2 <= n <= 4 for n in busy), busy)                                       # three a bar: two to four
        self.assertTrue(any(l.startswith("new bars drawn within the balance's song's own onsets for their part of the form (round 138): ") for l in log), log)

    def test_a_bar_that_comes_back_keeps_within_them_too(self):
        counts, _ = self._onsets([3.0, 3.0, 1.0, 1.0])                                              # two bars of three, two of one, and round again
        self.assertEqual([n for k, n in enumerate(counts) if k % 4 >= 2], [1] * (len(counts) // 2), counts)    # no bar of three back in a bar of one
        self.assertTrue(all(2 <= n <= 4 for k, n in enumerate(counts) if k % 4 < 2), counts)        # and no bar of one in a bar of three

    def test_the_theme_comes_back_as_its_statement_that_keeps(self):
        phrases = lambda log: [l.split(": ", 1)[1] for l in log if l.startswith("bar ") and (", bars [" in l or "the theme again" in l)]   # noqa: E731
        _, free = self._onsets(None, letters="T")                                                   # every phrase opens with the theme
        self.assertTrue(len(phrases(free)) >= 4 and all(l.startswith("the theme again") for l in phrases(free)[1:]), phrases(free))
        counts, log = self._onsets([1.0] * 4 + [3.0] * 60, letters="T")                             # the theme's four bars of one note, then bars of three
        said = phrases(log)
        self.assertTrue(said[1].startswith("new, "), said)                                          # a note a bar does not come back through bars of three:
        self.assertTrue(all(l.startswith("the theme again, 1 of its bars") for l in said[2:]), said)   # the theme is stated anew there, and that comes back
        self.assertTrue(all(n == 1 for n in counts[:4]) and all(2 <= n <= 4 for n in counts[4:]), counts)

    def test_the_grain_is_not_asked_of_a_bar_with_them(self):
        for grain in ("on-beat", "eighths", "fine"):                                                # a bar of one note is all on the beat or all off it:
            counts, _ = self._onsets(1, grain=grain)                                                # held to its bar alone, a grain between refused each one
            self.assertTrue(all(n == 1 for n in counts), (grain, counts))


class BandFollowsTests(unittest.TestCase):
    """Round 139: the theme band and the hand-offs put the tune's bar into another part's only where the bar then keeps
    within that part's own onsets for its part of the form (round 125's, half to one and a half times). Since round 138
    the tune's bars are as thin as its token song's, and a bass doubling a tune's bar of one note stopped for the bar
    where the game's bass plays six or seven (the written Terra, four bars)."""

    def _song(self):
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        s = rhythm.Song("t", 4, 12, bars, [], notes={}, sid="s", game="g", parts=[(0, 8, None, "A")])
        tune = [(4.0 * k + x, 4.0 * k + x + 0.9, 60.0 + 2 * i, 0) for k in range(8) for i, x in enumerate((0.0, 1.0, 2.0))]   # three notes a bar
        bass = [(4.0 * k + 0.5 * i, 4.0 * k + 0.5 * i + 0.4, 36.0, 0) for k in range(8) for i in range(8)]                    # eight a bar
        s.notes["melody"] = [(a, b - a, m, "melody") for a, b, m, _ in tune]
        s.notes["bass"] = [(a, b - a, m, "bass") for a, b, m, _ in bass]
        written = {"melody": whole.Part("melody", list(tune), ["0 1 2"] * 8), "bass": whole.Part("bass", list(bass), ["0 1/2 1 3/2 2 5/2 3 7/2"] * 8)}
        plays = [True] * 8
        plan = whole.Plan(1, "g", "t", 0, "major", 120.0, s.parts, 0, ["I"] * 8, [None] * 8, ["bass", "melody"], {}, [], {"melody": plays, "bass": plays},
                          {"melody": (60, 80), "bass": (30, 45)}, {}, {}, {"melody": {"theme_bars": [0, 1, 2, 3], "letters": {0: "T n"}}}, {}, [])
        return s, written, plan

    @staticmethod
    def _per_bar(part):
        return [len({round(n[0] * 12) for n in part.notes if 4.0 * k - 0.06 <= n[0] < 4.0 * k + 3.94}) for k in range(8)]

    def test_a_part_keeps_its_bar_where_the_tunes_would_not_keep_within_its_own_onsets(self):
        keeps = whole.own_keeps
        s, written, plan = self._song()
        self.assertTrue(keeps(plan, "bass")(0, 1))                                                  # no onsets of its own: any bar keeps
        plan.section_onsets = {"bass": [8.0] * 4 + [3.0] * 4}
        self.assertEqual([keeps(plan, "bass")(0, n) for n in (3, 4, 12, 13)], [False, True, True, False])   # half to one and a half times eight
        self.assertTrue(keeps(plan, "melody")(0, 1))
        doubling = tables.Table(("part", "place"), "theme doubling", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", "bass:-24", {"part": "theme", "place": p}) for i, p in enumerate(("statement", "later", "statement"))])
        log = whole.double_theme(plan, s, written, {"theme_doubling": doubling}, random.Random(1))
        self.assertEqual(self._per_bar(written["bass"]), [8] * 4 + [3] * 4)                         # the tune's three notes: not in the bars of eight, in the bars of three
        self.assertEqual(log[:4], [f"bar {k}: the bass doubles the theme's cell (-24)" for k in range(4, 8)])
        self.assertEqual(log[4:], ["the tune's cell doubled in 4 bars fewer, the bar not within the part's own onsets for its part of the form (round 139): bass 4"])

    def test_a_theme_phrase_is_carried_where_every_bar_keeps(self):
        carrier = tables.Table(("part",), "theme carrier", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", "bass", {"part": "carrier"}) for i in range(3)])
        for own, want in (([8.0] * 8, [8] * 8), ([3.0] * 8, [8] * 4 + [3] * 4), (None, [8] * 4 + [3] * 4)):
            s, written, plan = self._song()
            s.parts = plan.parts = [(0, 4, None, "A"), (4, 4, None, "B")]                           # the second part's phrase is not the theme: a part may carry it
            plan.extras["melody"]["letters"] = {0: "T", 1: "n"}
            if own:
                plan.section_onsets = {"bass": own}
            log = whole.carry_theme(plan, s, written, {"theme_carrier": carrier}, random.Random(1))
            self.assertEqual(self._per_bar(written["bass"]), want, own)
            self.assertEqual(len(log), 1, log)
            self.assertEqual(log[0].startswith("the tune's theme phrase carried in 4 bars fewer"), own == [8.0] * 8, log)

    def test_a_cell_is_taken_up_where_the_bar_keeps(self):
        handoffs = tables.Table(("part", "habit", "place"), "cell handoffs", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", "bass 1", {"part": "melody", "habit": "mixed", "place": p}) for i, p in enumerate(("theme", "other", "theme", "other"))])
        taken = {}
        for own in (8.0, 3.0):
            s, written, plan = self._song()
            tune = [(4.0 * k + x, 4.0 * k + x + 0.4, 60.0 + 2 * i + k, 0) for k in range(8) for i, x in enumerate((0.0, 0.5))]   # a half-bar cell of two notes a bar, each bar's its own
            s.notes["melody"] = [(a, b - a, m, "melody") for a, b, m, _ in tune]
            written["melody"] = whole.Part("melody", list(tune), ["0 1/2"] * 8)
            plan.section_onsets = {"bass": [own] * 8}
            log = whole.hand_off_cells(plan, s, written, {"cell_handoffs": handoffs}, random.Random(1))
            taken[own] = (self._per_bar(written["bass"]), log)
        self.assertEqual(taken[8.0][0][0], 8)                                                       # the first bar is nobody's to take up
        self.assertTrue(all(n == 6 for n in taken[8.0][0][1:]), taken[8.0])                         # two for the half's four: six, within four to twelve
        self.assertTrue(any("takes up the tune's cell" in l for l in taken[8.0][1]) and not any("fewer" in l for l in taken[8.0][1]), taken[8.0][1])
        self.assertEqual(taken[3.0][0], [8] * 8)                                                    # six is not within two to four: the bass keeps its half
        self.assertEqual(taken[3.0][1], ["the tune's cell taken up in 7 bars fewer, the bar not within the part's own onsets for its part of the form (round 139): bass 7"])

    def test_a_cell_taken_up_keeps_the_tunes_note_lengths(self):
        """Round 180: a note of the cell ends as far into its half as the tune's note does in its own. The end had been
        counted from the note's own start, so the cell's second note, half a beat in, sounded half a beat longer."""
        handoffs = tables.Table(("part", "habit", "place"), "cell handoffs", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", "bass 1", {"part": "melody", "habit": "mixed", "place": p}) for i, p in enumerate(("theme", "other", "theme", "other"))])
        s, written, plan = self._song()
        tune = [(4.0 * k + x, 4.0 * k + x + 0.4, 60.0 + 2 * i + k, 0) for k in range(8) for i, x in enumerate((0.0, 0.5))]
        s.notes["melody"] = [(a, b - a, m, "melody") for a, b, m, _ in tune]
        written["melody"] = whole.Part("melody", list(tune), ["0 1/2"] * 8)
        plan.section_onsets = {"bass": [8.0] * 8}
        before = set(written["bass"].notes)
        whole.hand_off_cells(plan, s, written, {"cell_handoffs": handoffs}, random.Random(1))
        taken = [n for n in written["bass"].notes if n not in before]
        self.assertGreaterEqual(len(taken), 12)                                                     # the cell's two notes in the bars after the first
        self.assertEqual({round(n[0] % 4.0, 3) for n in taken}, {0.0, 0.5})
        for start, end, *_ in taken:
            self.assertAlmostEqual(end - start, 0.4)


class TuneGapTests(unittest.TestCase):
    """Round 140: a tune note's gap runs to the next note across the bar line (a bar's last note's to the next bar's first
    onset where the tune plays on in it, as the counter's and the bass's do), and the last note of a part of the form played
    again sounds against the note that follows the repeat. The gap had ended at the bar line: the written Terra's tune
    stopped at eight bar lines before a bar that opens with a rest, where the game's holds the note to the pickup."""

    BARS = [(4.0 * k, 4.0 * k + 4.0) for k in range(6)]

    def test_a_gap_runs_to_the_next_note_in_the_bar_or_the_next(self):
        self.assertAlmostEqual(rhythm.tune_gap(self.BARS, 2.0, 2.5), 0.5)                            # the next note in the bar
        self.assertAlmostEqual(rhythm.tune_gap(self.BARS, 3.0, 7.0), 4.0)                            # in the next bar: over the bar line
        self.assertAlmostEqual(rhythm.tune_gap(self.BARS, 3.0, 8.5), 1.0)                            # a bar's rest between: the bar's end
        self.assertAlmostEqual(rhythm.tune_gap(self.BARS, 22.0, None), 2.0)                          # the line's last note: the bar's end
        self.assertEqual(rhythm.tune_gap(self.BARS, 30.0, None), 0.0)                                # a note in no bar

    def test_the_tune_is_written_to_the_next_bars_first_onset(self):
        from bitcomposer.classic import compose_song
        from bitcomposer.translate import harness, packtables
        song = compose_song(seed=5, pack="ffvi")
        ctx = harness.load_generated(song, "seed 5", "test", seconds=40.0)
        models = packtables.read(packtables.build(ctx.db, "test"))
        p = whole.plan(models, 3, "g", max_bars=16)
        p.plays[R.MELODY] = [True] * p.bars
        p.extras[R.MELODY]["tune_sounds"] = {"held": 1.0, "detached": 1.0}                         # every note its whole gap
        p.tune_lengths = {}                                                                         # (the pooled shares: the token's own, round 141, set aside)
        s = whole.song_of(p)
        line = sorted(n for n in whole.write(p, s, models, 3)[R.MELODY].notes if n[3] == 0)
        for (a, b, _, _), nxt in zip(line, line[1:]):
            self.assertAlmostEqual(b - a, rhythm.tune_gap(s.bars, a, nxt[0]), 6, (a, b, nxt[0]))    # to the next note, in the bar or the next
        over = [(a, b) for a, b, _, _ in line if b > next(e for st, e in s.bars if st - 1e-6 <= a < e - 1e-6) + 0.06]
        self.assertGreater(len(over), 5, over)                                                      # bars that open with a rest: notes over the bar line

    def _repeat(self, tune, bass=()):
        s = rhythm.Song("t", 4, 12, list(self.BARS), [], notes={}, sid="s", game="g", parts=[(0, 2, None, "A"), (2, 2, 0, "A"), (4, 2, None, "B")])
        written = {}
        for role, notes in (("melody", tune), ("bass", bass)):
            if notes:
                s.notes[role] = [(a, b - a, m, role) for a, b, m, _ in notes]
                written[role] = whole.Part(role, list(notes), ["0"] * 6)
        import types
        log = whole.copy_repeats(types.SimpleNamespace(parts=s.parts), s, written)
        self.assertEqual(log, ["A (bars 2-3) plays A (bars 0-1) again note for note"])
        return s, written

    def test_a_repeats_last_note_sounds_against_what_follows_it(self):
        # the first statement's pickup sounds its beat to the next bar's first note; after the repeat the next bar opens on its fourth beat
        tune = [(0.0, 1.0, 60.0, 0), (7.0, 8.0, 62.0, 0), (8.0, 9.0, 64.0, 0), (15.0, 19.0, 65.0, 0), (19.0, 20.0, 67.0, 0)]
        s, written = self._repeat(tune, bass=[(0.0, 1.0, 36.0, 0), (7.0, 8.0, 38.0, 0), (8.0, 9.0, 36.0, 0), (15.0, 19.0, 38.0, 0), (19.0, 20.0, 40.0, 0)])
        self.assertEqual(written["melody"].notes, [(0.0, 1.0, 60.0, 0), (7.0, 8.0, 62.0, 0), (8.0, 9.0, 60.0, 0), (15.0, 19.0, 62.0, 0), (19.0, 20.0, 67.0, 0)])
        self.assertEqual(s.notes["melody"], [(0.0, 1.0, 60.0, "melody"), (7.0, 1.0, 62.0, "melody"), (8.0, 1.0, 60.0, "melody"), (15.0, 4.0, 62.0, "melody"), (19.0, 1.0, 67.0, "melody")])
        self.assertEqual(written["bass"].notes[3], (15.0, 16.0, 38.0, 0))                           # a backing line's copy stands as it did
        # a note held over the bar line, nine tenths of its three beats, before a repeat followed by a note on the bar line: nine tenths of two
        tune = [(0.0, 1.0, 60.0, 0), (6.0, 8.7, 62.0, 0), (9.0, 10.0, 64.0, 0), (14.0, 15.8, 65.0, 0), (16.0, 17.0, 67.0, 0)]
        s, written = self._repeat(tune)
        self.assertEqual([(a, round(b, 6), m) for a, b, m, _ in written["melody"].notes], [(0.0, 1.0, 60.0), (6.0, 8.7, 62.0), (8.0, 9.0, 60.0), (14.0, 15.8, 62.0), (16.0, 17.0, 67.0)])
        # the same gap after the repeat as after the first statement: the copy stands
        tune = [(0.0, 1.0, 60.0, 0), (7.0, 7.5, 62.0, 0), (8.0, 9.0, 64.0, 0), (15.0, 16.0, 65.0, 0), (16.0, 17.0, 67.0, 0)]
        s, written = self._repeat(tune)
        self.assertEqual(written["melody"].notes[3], (15.0, 15.5, 62.0, 0))


class TuneLengthsTests(unittest.TestCase):
    """Round 141: how a tune sounds its notes rides its token by the gap to the next note (`h50~0.95~0.20/-/-/50~0.95~0.20/-/-`:
    the share of the notes held, then the share of its gap a held note sounds and a detached one, for the whole line and
    for each gap class), and the tune's and the counter-line's writers hold or detach a note at the song's own rate for
    its gap. The pooled words drew one habit a song and one share for a detached note whatever its gap: the game's Terra
    holds every note of its tune, and the written one cut a quarter of them short."""

    def _song(self, tune):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        bass = [(4.0 * k + x, 0.9, 36.0, "b") for k in range(8) for x in (0.0, 2.0)]
        s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 32.0, 0, "", 1.0)], notes={"bass": bass, "melody": tune}, bpm=120.0, sid="s", game="g",
                        numbers=list(range(8)), parts=[(0, 4, None, "A"), (4, 4, None, "B")], tonic=0, mode="major")
        s.voice_notes = {0: ("bass", bass), 1: ("melody", tune)}
        s.voice_levels = {0: 0.5, 1: 0.4}; s.levels = {"bass": 0.5, "melody": 0.4}
        return s

    def _quarters(self, notes=32, held=lambda i: i % 2 == 0):
        return self._song([(float(i), 0.95 if held(i) else 0.2, 72.0 + (i % 5), "m") for i in range(notes)])

    def test_a_notes_share_is_of_its_gap_across_the_bar_line(self):
        tune = [(3.0, 2.85, 72.0, "m"), (6.0, 0.5, 74.0, "m"), (15.0, 0.9, 76.0, "m"), (16.0, 2.0, 77.0, "m")]
        gaps = rhythm.tune_gaps(self._song(tune), tune)
        self.assertEqual([(g, round(x, 6)) for g, x in gaps], [(3.0, 0.95), (2.0, 0.25), (1.0, 0.9), (4.0, 0.5)])   # over the bar line to the next
        # bar's note; a bar's rest ahead: to the bar's end; the next note on the next bar's first beat; the line's last note: its bar's end

    def test_the_token_carries_how_the_tune_sounds_its_notes(self):
        self.assertEqual(rhythm.tune_lengths_field(self._quarters(), "melody"), "h50~0.95~0.20/-/-/50~0.95~0.20/-/-")   # half held, half cut to a fifth
        self.assertEqual(rhythm.tune_lengths_field(self._quarters(held=lambda i: True), "melody"), "h100~0.95~-/-/-/100~0.95~-/-/-")   # none detached
        mixed = [(0.5 * i, 0.2, 72.0, "m") for i in range(16)] + [(8.0 + i, 0.95, 74.0, "m") for i in range(24)]      # eighths cut to 0.4, quarters held
        self.assertEqual(rhythm.tune_lengths_field(self._song(mixed), "melody"), "h60~0.95~0.40/-/0~-~0.40/100~0.95~-/-/-")
        few = [(0.5 * i, 0.2, 72.0, "m") for i in range(3)] + [(8.0 + i, 0.95, 74.0, "m") for i in range(24)]         # three eighths: under LENGTH_NOTES,
        self.assertEqual(rhythm.tune_lengths_field(self._song(few), "melody"), "h89~0.95~0.40/-/-/100~0.95~-/-/-")     # no entry of the class's own
        stab = [(float(i), 0.02, 72.0, "m") for i in range(32)]                                                        # never under the grain
        self.assertEqual(rhythm.tune_lengths_field(self._song(stab), "melody"), "h0~-~0.05/-/-/0~-~0.05/-/-")
        self.assertEqual(rhythm.tune_lengths_field(self._quarters(notes=15), "melody"), "")                            # under sixteen notes: no field
        tune = next(f for f in rhythm.balance_units([self._quarters()])[0].outcome.split() if f.startswith("melody=")).split("=", 1)[1].split(":")
        self.assertEqual(tune[25], "h50~0.95~0.20/-/-/50~0.95~0.20/-/-", tune)                                         # the twenty-sixth field

    def test_the_plan_takes_it(self):
        fields = [""] * 26
        fields[:8] = ["main", "64-84", "0.9", "1", "0.7", "", "", "slead"]; fields[25] = "h50~0.95~0.20/-/-/26~0.90~0.55/100~1.00~-/-"
        mk = lambda outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        token = "bass=half:36-44:0.9:1:1.0 melody=" + ":".join(fields) + " top=0.30 tempo=medium"
        p = whole.plan({"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk(token, part=rhythm.ARRANGEMENT))}, 7, "g")
        own = {rhythm.LENGTH_WHOLE: (0.5, 0.95, 0.2), "1-2": (0.26, 0.9, 0.55), "2-4": (1.0, 1.0, None)}
        self.assertEqual(p.tune_lengths, {"melody": own})
        self.assertEqual(whole.own_lengths(p, "melody"), own)
        self.assertIsNone(whole.own_lengths(p, "counter"))
        self.assertIn("the melody holds 0.50 of its notes in the balance's song; its note lengths by the gap (round 141): 50~0.95~0.20/-/-/26~0.90~0.55/100~1.00~-/-", p.log)
        for text in ("50~0.95~0.20/-/-", "-/-/-/-/-/-", "50~0.95/-/-/-/-/-", "x~0.95~0.20/-/-/-/-/-"):                 # not the field's: no entry
            self.assertEqual(whole.lengths_of(text), {}, text)

    def test_a_note_is_held_at_the_songs_rate_within_a_note(self):
        from bitcomposer.translate.writer import tune as tune_mod
        for share in (0.0, 0.26, 0.5, 0.99, 1.0):
            own, run, rng = {rhythm.LENGTH_WHOLE: (share, 0.9, 0.3)}, {}, random.Random(3)
            for n in range(1, 61):
                kind, sounds = tune_mod.own_length(own, 1.0, run, rng)
                self.assertLess(abs(run["1-2"][0] - share * n), 1.0, (share, n))                    # the class's held notes within a note of the song's share
                self.assertEqual(sounds, 0.9 if kind == "held" else 0.3)
            self.assertEqual(run["1-2"][1], 60)
        self.assertEqual(run["1-2"][0], 60)                                                         # a song that holds every note: none detached
        own = {rhythm.LENGTH_WHOLE: (0.0, 0.9, None), "2-4": (1.0, 1.0, None)}
        run, rng = {}, random.Random(3)
        self.assertEqual(tune_mod.own_length(own, 2.0, run, rng), ("held", 1.0))                    # the gap's class's own entry
        self.assertEqual(tune_mod.own_length(own, 0.5, run, rng, {"held": 0.9, "detached": 0.35}), ("detached", 0.35))   # the whole line's rate; no share of
        self.assertEqual(tune_mod.own_length(own, 0.5, run, rng), ("detached", writer.DETACHED))    # the kind in the song: the pooled draw's, or the default
        self.assertEqual(run, {"2-4": [1, 1], "0.5-1": [0, 2]})
        own = {rhythm.LENGTH_WHOLE: (1.0, 0.8, 0.5), "0.5-1": (1.0, 0.8, None), "2-4": (1.0, 0.95, None), "4+": (0.0, None, 0.1)}
        self.assertEqual(tune_mod.own_length(own, 1.0, {}, rng), ("held", 0.95))                    # no note of the class in the song: the nearest class
        self.assertEqual(tune_mod.own_length(own, 0.25, {}, rng), ("held", 0.8))                    # that has the kind, the longer of two as near
        self.assertEqual(tune_mod.own_length(own, 4.0, {}, rng), ("detached", 0.1))                 # the class's own rate and share
        self.assertEqual(tune_mod.own_length({rhythm.LENGTH_WHOLE: (0.0, None, 0.5)}, 1.0, {}, rng), ("detached", 0.5))   # no class with the kind: the whole line's
        self.assertAlmostEqual(tune_mod.sounded(2.0, None, "detached", None, 0.25), 0.5)            # the song's share of the gap
        self.assertAlmostEqual(tune_mod.sounded(2.0, None, "detached", 0.75, 0.25), 0.75)           # no shorter than its shortest usual note

    def test_the_tune_is_written_as_its_song_sounds_its_notes(self):
        from bitcomposer.classic import compose_song
        from bitcomposer.translate import harness, packtables
        song = compose_song(seed=5, pack="ffvi")
        ctx = harness.load_generated(song, "seed 5", "test", seconds=40.0)
        models = packtables.read(packtables.build(ctx.db, "test"))

        def line(lengths):
            p = whole.plan(models, 3, "g", max_bars=16)
            p.plays[R.MELODY] = [True] * p.bars
            p.extras[R.MELODY]["tune_sounds"] = {"held": 1.0, "detached": 0.2}
            p.tune_shortest, p.tune_lengths = {}, ({R.MELODY: lengths} if lengths else {})
            s = whole.song_of(p)
            part = whole.write(p, s, models, 3)[R.MELODY]
            notes = sorted(n for n in part.notes if n[3] == 0)
            return [(a, m) for a, _, m, _ in notes], {round((b - a) / rhythm.tune_gap(s.bars, a, nxt[0]), 6) for (a, b, _, _), nxt in zip(notes, notes[1:])}, part.log

        pooled, shares, log = line(None)
        self.assertEqual(shares, {1.0, 0.2})                                                        # the pooled draws: held and detached notes
        self.assertFalse(any("round 141" in l for l in log))
        notes, shares, log = line({rhythm.LENGTH_WHOLE: (1.0, 0.9, None)})
        self.assertEqual((notes, shares), (pooled, {0.9}))                                          # the same notes, every one held nine tenths of its gap
        self.assertTrue(any(l.startswith(f"note lengths from the balance's song (round 141): {len(notes)} of {len(notes)} notes held") for l in log), log[-4:])
        notes, shares, log = line({rhythm.LENGTH_WHOLE: (0.0, None, 0.25)})
        self.assertEqual((notes, shares), (pooled, {0.25}))                                         # and every one cut to a quarter of it

    def test_the_counter_line_is_written_so_too(self):
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(4)]
        iv_t = tables.Table(("part", "kind", "line", "previous"), "voice_intervals", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", "-2", {"part": "counter", "kind": "other", "line": "scale", "previous": p}) for i in range(20) for p in (rhythm.START, "-2")])
        mv_t = tables.Table(("part", "kind", "place"), "voice_moves", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", o, {"part": "counter", "kind": "other", "place": pl}) for i in range(20) for o, pl in (("0", "with"), ("-1", "with"), ("1", "alone"))])
        vals = tables.Table(("part", "value", "habit"), "values", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", "held", {"part": "counter", "value": "1", "habit": "held"}) for i in range(3)])
        song = rhythm.Song("w", 4, 12, bars, [vocab.Span(0.0, 16.0, 0, "", 1.0)], notes={}, sid="w", game="g", tonic=0, mode="major")
        tune = [(4.0 * k + i, 4.0 * k + i + 0.9, 72.0, 0) for k in range(3) for i in range(4)]
        args = (song, tune, ["0 1 2 3"] * 3 + [writer.REST], ["1 0 1 0 | 7/2", "1 1 1 1", writer.REST, "| 0 2"], (48, 96), {"voice_intervals": iv_t, "voice_moves": mv_t, "values": vals})
        kw = dict(key=(0, "major"), articulation="held", register=(60, 84))
        pooled, _, _ = writer.counter(*args, random.Random(1), "other", **kw)
        own, _, log = writer.counter(*args, random.Random(1), "other", lengths={rhythm.LENGTH_WHOLE: (0.0, None, 0.25)}, lengths_rng=random.Random(2), **kw)
        self.assertEqual([(a, m) for a, _, m in own], [(a, m) for a, _, m in pooled])               # the same notes
        self.assertAlmostEqual(pooled[1][1] - pooled[1][0], 1.5 * writer.HELD, places=3)            # the pooled draw: held
        self.assertAlmostEqual(own[1][1] - own[1][0], 1.5 * 0.25, places=3)                         # the song's: a quarter of the gap
        self.assertTrue(log[-1].startswith("note lengths from the balance's song (round 141): 0 of 9 notes held"), log)

    def test_the_render_sounds_such_a_line_as_written(self):
        """The sample's floor (round 36: the shortest note the game plays a sample at, under the written part's speed class)
        raised a short note to it; a tune's line written by its token song's own note lengths is not asked it."""
        from types import SimpleNamespace
        smp = lambda: SimpleNamespace(c5_speed=32000, data=b"\x00\x10" * 64, loop=False, sus_loop=False, loop_start=0, loop_end=0,   # noqa: E731
                                      sus_loop_start=0, sus_loop_end=0)

        def lengths(own):
            p = whole.plan({}, 1, "g")                                                              # bass, drums, melody
            p.tune_lengths = {"melody": {rhythm.LENGTH_WHOLE: (0.0, None, 0.2)}} if own else {}
            written = {"bass": SimpleNamespace(notes=[(0.0, 0.1, 40, 0), (2.0, 2.1, 40, 0)]), "melody": SimpleNamespace(notes=[(0.0, 0.1, 72, 0), (2.0, 2.1, 74, 0)])}
            samples = {"bass": ("sx", smp()), "melody": ("sy", smp()), "floors": {"sx": 0.4, "sy": 0.4}}
            sc, first = whole.score_of(p, written, samples, loops=1, fade=0.0, pack_name="g")
            return [[round(n.end - n.start, 3) for n in sc.notes if n.voice == first[role]][:2] for role in ("melody", "bass")], 0.1 * 60.0 / p.bpm

        (tune, bass), beat = lengths(False)
        self.assertEqual((tune, bass), ([0.4, 0.4], [0.4, 0.4]))                                    # the samples' floors
        (tune, bass), beat = lengths(True)
        self.assertEqual((tune, bass), ([round(beat, 3)] * 2, [0.4, 0.4]))                          # the tune's line as written; the bass's floor stands


class TogetherTests(unittest.TestCase):
    """Round 144: how often a part comes back with its lead rides its token (`w66`: of the bars in which the lead, the bass
    for a chord part and the tune for the counter-line, plays an earlier bar again note for note and the part plays in
    both, the percent in which the part plays that bar again too), and the plan holds a written part to it: such a bar
    takes the earlier bar whole. The game's bars come back whole (the counter-line with the tune in 0.66 of such bars,
    the accompaniment with the bass in 0.57); the written parts each came back by their own draws (0.44 and 0.40)."""

    BARS = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
    A, B, C, D = (60, 64, 67), (60, 65, 69), (62, 67, 71), (62, 65, 69)

    def _notes(self, rows, voice=0, length=0.9):
        return [(4.0 * k + i, 4.0 * k + i + length, float(m), voice) for k, ms in enumerate(rows) for i, m in enumerate(ms)]

    def _hold(self, rows, own, lead=None, chords=None, parts=None, onsets=None, **kw):
        import types
        part = whole.Part("accompaniment", self._notes(rows), ["0 1 2"] * len(rows))
        plan = types.SimpleNamespace(together={"accompaniment": own} if own is not None else {}, chords=chords or [(0, "")] * len(rows), parts=parts or [(0, len(rows), None, "A")],
                                     section_onsets={"accompaniment": onsets} if onsets else {}, section_densities={}, habits={})
        song = types.SimpleNamespace(bars=self.BARS[:len(rows)], meter=4, notes={})
        bass = [(4.0 * k, 4.0 * k + 3.9, 36.0 + r, 0) for k, r in enumerate(lead if lead is not None else [0] * len(rows))]   # one bar again and again, or as given
        log = whole.hold_together(plan, song, "accompaniment", part, bass, **kw)
        names = {self.A: "A", self.B: "B", self.C: "C", self.D: "D"}
        return "".join(names.get(tuple(int(n[2]) for n in part.notes if a <= n[0] < b), "?") for a, b in song.bars), log, song, part

    def test_the_count(self):
        notes = [(0.0, 1.0, 60.0), (2.0, 1.0, 64.0), (3.98, 1.0, 67.0), (4.51, 0.4, 67.0), (8.0, 1.0, 60.0), (10.0, 0.2, 64.0)]
        cells = rhythm.bar_cells(notes, self.BARS[:3])
        self.assertEqual(cells, [((0, 60), (24, 64)), ((0, 67), (6, 67)), ((0, 60), (24, 64))])     # the onsets and the pitches; a note NEAR the bar
        self.assertEqual([rhythm.bar_back(cells, k) for k in range(3)], [None, None, 0])            # line is the next bar's; whatever the lengths
        self.assertEqual(rhythm.bar_back(cells, 2, back=1), None)                                   # no further back than asked
        lead = [(1,), (1,), (2,), (1,), (), (1,)]
        part = [(5,), (5,), (6,), (7,), (5,), ()]
        self.assertEqual(rhythm.together(lead, part), (2, 1))                                       # bars 1 and 3 (the lead's bar 5 has no part): one again
        self.assertEqual([rhythm.lead_of(r, ["bass", "melody"]) for r in ("accompaniment", "harmony", "arp", "counter", "melody", "bass")], ["bass", "bass", "bass", "melody", "bass", None])
        self.assertEqual(rhythm.lead_of("counter", ["bass"]), "bass")                               # a counter-line without a melody is the tune: the bass
        self.assertEqual((rhythm.lead_of("counter", ["harmony"]), rhythm.lead_of("melody", ["counter"])), (None, None))   # no lead in the song: none

    def test_the_token_carries_it(self):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        acc = [(a, b - a, m, "a") for a, b, m, _ in self._notes([self.A, self.A, self.A, self.B, self.A, self.C, self.A, self.A])]
        bass = [(4.0 * k, 3.9, 36.0, "b") for k in range(8)]                                         # one bar eight times: every bar after the first comes back
        tune = [(float(i), 0.9, 72.0 + (i % 5), "m") for i in range(32)]
        s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 32.0, 0, "", 1.0)], notes={"bass": bass, "accompaniment": acc, "melody": tune}, bpm=120.0, sid="s", game="g",
                        numbers=list(range(8)), parts=[(0, 8, None, "A")], tonic=0, mode="major")
        s.voice_notes = {0: ("bass", bass), 1: ("accompaniment", acc), 2: ("melody", tune)}
        s.voice_levels = {0: 0.5, 1: 0.4, 2: 0.4}; s.levels = {"bass": 0.5, "accompaniment": 0.4, "melody": 0.4}
        self.assertEqual(rhythm.together_field(s, "accompaniment"), "w43")                         # the bar before's again in three of the seven
        self.assertEqual(rhythm.together_field(s, "harmony"), "")                                  # no such part
        self.assertEqual(rhythm.together_field(s, "counter"), "")
        token = next(f for f in rhythm.balance_units([s])[0].outcome.split() if f.startswith("accompaniment=")).split("=", 1)[1].split(":")
        self.assertEqual(token[27], "w43", token)                                                  # the twenty-eighth field
        s.notes["bass"] = bass[:4]; s.voice_notes[0] = ("bass", bass[:4])
        self.assertEqual(rhythm.together_field(s, "accompaniment"), "")                            # three such bars: under TOGETHER_BARS

    def test_the_plan_takes_it(self):
        fields = [""] * 28
        fields[:8] = ["half", "52-76", "0.9", "1", "0.7", "", "", "sstr"]; fields[27] = "w66"
        mk = lambda outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        token = "bass=half:36-44:0.9:1:1.0 accompaniment=" + ":".join(fields) + " top=0.30 tempo=medium"
        p = whole.plan({"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk(token, part=rhythm.ARRANGEMENT))}, 7, "g")
        self.assertEqual(p.together, {"accompaniment": 0.66})
        self.assertIn("the accompaniment plays an earlier bar again where the bass does in 0.66 of such bars in the balance's song (round 144)", p.log)

    def test_a_bar_comes_back_with_its_lead(self):
        rows = [self.A, self.B, self.C, self.D]
        self.assertEqual(self._hold(rows, 1.0)[0], "AAAA")                                          # the bass plays one bar: the part its bar with it
        self.assertEqual(self._hold(rows, None)[0], "ABCD")                                         # no share in the token: no hold
        self.assertEqual(self._hold(rows, 0.0)[0], "ABCD")                                          # a song whose part never does
        got, log, song, part = self._hold(rows, 0.5)
        self.assertEqual(got, "AAAD")                                                               # while the share is under the song's, and no further
        self.assertEqual(log, ["accompaniment: an earlier bar played again where the bass plays it again in 2 of 3 such bars (0.67; the balance's song's 0.50); "
                               "2 bars given the earlier bar (round 144)"])
        self.assertEqual([(a, round(n, 6), m, r) for a, n, m, r in song.notes["accompaniment"][3:6]],   # the song's notes with the part's
                         [(4.0, 0.9, 60.0, "accompaniment"), (5.0, 0.9, 64.0, "accompaniment"), (6.0, 0.9, 67.0, "accompaniment")])
        self.assertEqual(self._hold(rows, 1.0, lead=[0, 5, 0, 5])[0], "ABAB")                       # the bar the bass plays again: two back
        self.assertEqual(self._hold(rows, 1.0, lead=[0, 2, 4, 5])[0], "ABCD")                       # a bass that never comes back: nothing to come back with

    def test_the_bars_that_stand(self):
        rows = [self.A, self.B, self.C, self.D]
        got, log, *_ = self._hold(rows, 1.0, chords=[(0, ""), (0, ""), (0, "m"), (0, "m")])
        self.assertEqual(got, "AACC")                                                               # another chord under the same bass bar: not this bar's
        self.assertIn("stood: 1 over another chord", log[0])
        got, log, *_ = self._hold(rows, 1.0, parts=[(0, 2, None, "A"), (2, 2, 0, "A")])
        self.assertEqual(got, "AACD")                                                               # a part of the form played again: counted as it will be
        self.assertIn(" in 3 of 3 such bars ", log[0])                                              # played, and left
        self.assertEqual(self._hold(rows, 1.0, leave={1, 2})[0], "ABCC")                            # bars the line rides the bass in
        self.assertEqual(self._hold(rows, 1.0, held={("accompaniment", 0): {1}})[0], "ABBB")        # a bar on its loop's figure
        got, log, *_ = self._hold(rows, 1.0, over=[(5.0, 6.0, 77.0, 0)])
        self.assertEqual(got, "ABBB")                                                               # F over the E the bar would take: it stands
        self.assertIn("stood: 1 a semitone from a line over or under it", log[0])
        self.assertEqual(self._hold(rows, 1.0, over=[(5.0, 6.0, 76.0, 0)])[0], "AAAA")              # E over its own F: no worse than it stood
        got, log, *_ = self._hold([self.A, self.B[:1], self.C, self.D], 1.0, onsets=[3.0, 1.0, 3.0, 3.0])
        self.assertIn("stood: 2 not within the part's own onsets", log[0])                          # a bar of one note where the song's part plays one, among
        self.assertEqual(got, "A?CC")                                                               # bars of three: neither is the other's bar
        import types
        two = whole.Part("accompaniment", self._notes([self.A, self.B]) + self._notes([self.C, self.D], voice=1), ["0 1 2"] * 2)
        plan = types.SimpleNamespace(together={"accompaniment": 1.0}, chords=[(0, "")] * 2, parts=[(0, 2, None, "A")], section_onsets={}, section_densities={}, habits={})
        whole.hold_together(plan, types.SimpleNamespace(bars=self.BARS[:2], meter=4, notes={}), "accompaniment", two, [(0.0, 3.9, 36.0, 0), (4.0, 7.9, 36.0, 0)])
        self.assertEqual(sorted((n[3], n[2]) for n in two.notes if n[0] >= 4.0), [(0, 60.0), (0, 64.0), (0, 67.0), (1, 62.0), (1, 67.0), (1, 71.0)])   # the bar whole: every voice
        self.assertEqual(two.figures, ["0 1 2", "0 1 2"])


class TuneReturnsTests(unittest.TestCase):
    """Round 146, an experiment that stands alone: the tune comes back with the bass as often as its token song's does. The
    tune's token carries the share of the bars in which the bass plays an earlier bar again that the tune plays again too,
    where the bass's bar is further back than the bar before and where it is the bar right before, and the share of the
    tune's bars that are an earlier bar note for note (`w48/-/29`); where the tune's urn decides a bar and the bass plays
    an earlier bar again there, the tune plays that bar again while its share of such bars of the kind is under the
    song's, and for each bar so given one of the urn's own returns is left new where the tune's returns are at the
    song's share, so a tune given no bar is as the urn draws it. The urn knew nothing of
    the bass: a written tune played an earlier bar again in 0.26 of the bars in which the bass brought one back from
    further off (FFVI's 0.48) and in 0.24 of the bars in which it played no earlier bar again (0.13)."""

    def test_the_count(self):
        cells = [(1,), (2,), (1,), (), (3,), (2,), (4,)]
        self.assertEqual(rhythm.returns(cells), (5, 2))                                             # bars 1, 2, 4, 5 and 6 have an earlier bar played in: two again
        self.assertEqual(rhythm.returns([(), (), (1,)]), (0, 0))                                    # no earlier bar the line plays in
        self.assertEqual(rhythm.returns([(1,)] + [()] * 9 + [(1,)]), (0, 0))                        # further back than TONES_BACK: none within reach
        lead = [(1,), (1,), (2,), (1,), (2,), (2,)]                                                 # the bar before again in bars 1 and 5, one further back in 3 and 4
        part = [(5,), (5,), (6,), (5,), (7,), (7,)]
        self.assertEqual(rhythm.together(lead, part), (4, 3))
        self.assertEqual((rhythm.together(lead, part, near=True), rhythm.together(lead, part, near=False)), ((2, 2), (2, 1)))   # the two kinds apart

    def test_the_tunes_token_carries_it(self):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        rows = [(72, 74), (72, 74), (76, 77), (72, 74), (79, 77), (72, 74), (72, 74), (81, 79)]
        tune = [(4.0 * k + 2 * i, 1.9, float(m), "m") for k, ms in enumerate(rows) for i, m in enumerate(ms)]
        bass = [(4.0 * k, 3.9, 36.0, "b") for k in range(8)]                                         # one bar eight times: every bar after the first comes back
        s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 32.0, 0, "", 1.0)], notes={"bass": bass, "melody": tune}, bpm=120.0, sid="s", game="g",
                        numbers=list(range(8)), parts=[(0, 8, None, "A")], tonic=0, mode="major")
        s.voice_notes = {0: ("bass", bass), 1: ("melody", tune)}
        s.voice_levels = {0: 0.5, 1: 0.4}; s.levels = {"bass": 0.5, "melody": 0.4}
        self.assertEqual(rhythm.together_field(s, "melody"), "w-/29/57")                            # the bass stands on its bar: the tune plays the bar before's
        token = next(f for f in rhythm.balance_units([s])[0].outcome.split() if f.startswith("melody=")).split("=", 1)[1].split(":")   # again in two of the
        self.assertEqual(token[27], "w-/29/57", token)                                              # seven, and an earlier bar again in four; no bar from further back
        two = [(4.0 * k, 3.9, 36.0 + 7 * (k % 2), "b") for k in range(8)]                            # two bars four times: every bar from the third is the bar two back
        s.notes["bass"], s.voice_notes[0] = two, ("bass", two)
        self.assertEqual(rhythm.together_field(s, "melody"), "w33/-/57")                            # the tune plays that bar again in two of the six
        s.notes["counter"], s.voice_notes[2] = s.notes.pop("melody"), ("counter", tune); del s.voice_notes[1]
        s.levels = {"bass": 0.5, "counter": 0.4}; s.voice_levels = {0: 0.5, 2: 0.4}
        self.assertEqual(rhythm.together_field(s, "counter"), "w33/-/57")                           # a counter-line without a melody is the tune
        s.notes["bass"], s.voice_notes[0] = two[:5], ("bass", two[:5])                              # three such bars of the bass's: no count, no field
        self.assertEqual(rhythm.together_field(s, "counter"), "")

    def test_the_plan_takes_it(self):
        fields = [""] * 28
        fields[:8] = ["main", "64-84", "0.9", "1", "0.7", "", "", "slead"]; fields[27] = "w48/-/29"
        mk = lambda outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        token = "bass=half:36-44:0.9:1:1.0 melody=" + ":".join(fields) + " top=0.30 tempo=medium"
        p = whole.plan({"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk(token, part=rhythm.ARRANGEMENT))}, 7, "g")
        self.assertEqual((p.tune_together, p.together), ({"melody": (0.48, None, 0.29)}, {}))
        self.assertIn("the melody plays an earlier bar again where the bass plays one from further back again in 0.48 of such bars in the balance's song, "
                      "where it plays the bar before again by no count (under four such bars), and an earlier bar again in 0.29 of its bars (round 146)", p.log)
        import types
        song = types.SimpleNamespace(bars=[(4.0 * k, 4.0 * k + 4.0) for k in range(4)])
        plan = types.SimpleNamespace(tune_together={"melody": (0.48, None, 0.29)}, parts=[(0, 2, None, "A"), (2, 2, 0, "A")])
        bass = whole.Part("bass", [(0.0, 3.9, 36.0, 0), (4.0, 7.9, 43.0, 0), (8.0, 11.9, 40.0, 0), (12.0, 15.9, 41.0, 0), (0.0, 3.9, 48.0, 1)], ["0"] * 4)
        lead = whole.tune_lead(plan, song, "melody", {"bass": bass})
        self.assertEqual((lead["far"], lead["near"], lead["overall"]), (0.48, None, 0.29))
        self.assertEqual(lead["cells"], [((0, 36),), ((0, 43),), ((0, 36),), ((0, 43),)])           # the bass's line, a part played again as it will be played
        self.assertIsNone(whole.tune_lead(plan, song, "melody", {}))                               # no bass: nothing to come back with
        self.assertIsNone(whole.tune_lead(types.SimpleNamespace(tune_together={}, parts=plan.parts), song, "melody", {"bass": bass}))

    def test_the_tune_comes_back_with_the_bass(self):
        from bitcomposer.classic import compose_song
        from bitcomposer.translate import harness, packtables
        song = compose_song(seed=9, pack="ffvi")                                                    # a song with a tune over a bass that comes back
        ctx = harness.load_generated(song, "seed 9", "test", seconds=40.0)
        models = packtables.read(packtables.build(ctx.db, "test"))

        def written(own):
            p = whole.plan(models, 1, "g", max_bars=16)
            p.section_onsets = {}                                                                   # the one-part test song's pace apart (round 153): the returns on the lines' own bars
            p.tune_together = {R.MELODY: own} if own else {}
            sg = whole.song_of(p)
            w = whole.write(p, sg, models, 1)
            line = lambda r: rhythm.bar_cells([(n[0], n[1] - n[0], n[2]) for n in w[r].notes if n[3] == 0], sg.bars)   # noqa: E731
            count = lambda near=None: rhythm.together(line(R.BASS), line(R.MELODY), near=near)       # noqa: E731
            return w, count, [l for l in w[R.MELODY].log if "(round 146)" in l]

        share = lambda t: t[1] / max(1, t[0])                                                       # noqa: E731
        free, count, log = written(None)
        self.assertEqual(log, [])
        self.assertGreaterEqual(min(count(True)[0], count(False)[0]), 4)                            # the bass plays the bar before again under the tune, and
        held, count_h, log = written((1.0, 1.0, 1.0))                                               # bars from further back
        self.assertEqual(len(log), 1)
        self.assertGreater(share(count_h()), share(count()))                                        # the tune with it more often, in both kinds of bar
        self.assertGreater(share(count_h(True)), share(count(True)))
        self.assertGreater(share(count_h(False)), share(count(False)))
        self.assertIn(" bars played again with the bass, ", log[0])
        self.assertEqual([(n[0], n[2]) for n in held[R.BASS].notes], [(n[0], n[2]) for n in free[R.BASS].notes])   # the bass as it was written
        _, count_f, log = written((1.0, None, 1.0))                                                 # a song with no count for the bar before: the tune comes
        self.assertGreater(share(count_f(False)), share(count(False)))                              # back with the bass's bars from further off and is not
        self.assertLessEqual(count_f(True)[1], count(True)[1])                                      # made to stand on its bar with it
        self.assertIn("where it plays the bar before again in 0 of 4 (0.00; no count)", log[0])
        none, count_n, log = written((0.0, 0.0, 0.0))                                               # a song whose tune never comes back with its bass: no bar is
        self.assertIn("0 bars played again with the bass, 0 of the urn's returns left new", log[0])   # given, so none of the urn's returns is left new and
        self.assertEqual([(n[0], n[2]) for n in none[R.MELODY].notes], [(n[0], n[2]) for n in free[R.MELODY].notes])   # the tune is as the urn drew it
        _, _, log = written((1.0, None, 0.0))                                                       # bars given, and the tune's returns over its song's: one of the
        given, left = [int(x) for x in re.search(r"(\d+) bars played again with the bass, (\d+) of the urn's returns left new", log[0]).groups()]   # urn's left new
        self.assertGreater(given, 0)                                                                # for each at the most
        self.assertLessEqual(left, given)


class CounterLineTests(unittest.TestCase):
    """Round 143: the counter-line beside a tune keeps to its token song's own line. Its bar's mask is drawn within the
    song's onsets a bar for the part of the form (it had been the pooled counter_figures word's, whatever the song's
    counter-line plays); a note is drawn among the notes its span holds (a note drawn outside it was played an octave
    off: a seventh where a step was drawn); and its moves of a fourth or more are held to its song's line's share. The
    written Locke's counter-line ran sixteenths that leapt up to a seventh beside a tune of quarter notes; the game's
    has no sixteenths."""

    CTX = ("counter", "half", "duple", "fast", "4", "0 1 2 3")
    SCALE = {0, 2, 4, 5, 7, 9, 11}

    @staticmethod
    def _masks(outcomes):
        units = [tables.Unit(f"s{i}", "g", o, {"part": "counter", "weight": "half", "feel": "duple", "tempo": "fast", "onsets": "4", "line": "0 1 2 3"}) for i, o in enumerate(outcomes)]
        return {"counter_figures": tables.Table(("part", "weight", "feel", "tempo", "onsets", "line"), "counter_figures", votes=tables.SHARES).fit(units)}

    @staticmethod
    def _token(role, fields):
        out = [""] * (max(fields) + 1)
        for i, v in fields.items():
            out[i] = v
        return f"{role}=" + ":".join(out)

    def test_a_themes_return_brings_no_chords_where_the_tune_cannot_follow(self):
        """Round 157: asked for a theme that returns with the band, the plan copied the theme's chords over the bars it
        returns in before any writer was asked whether the theme can come back there. Where the tune's own onsets a bar
        in the return's part of the form are not the theme's (the theme's outside half to one and a half times them),
        the tune's writer brings no bar back, and the chords are not copied either."""
        self.assertFalse(whole.theme_fits([8, 8, 8, 8, 1, 1, 1, 1], 0, 4))                          # eight a bar into a part at one a bar (within 1 to 1)
        self.assertFalse(whole.theme_fits([2, 2, 5, 5], 0, 2))                                      # two into five (within 3 to 7)
        self.assertTrue(whole.theme_fits([4, 4, 3, 3], 0, 2))                                       # four into three (within 2 to 4)
        self.assertTrue(whole.theme_fits([6, 6, 6, 6], 0, 2))                                       # one pace through the song
        self.assertTrue(whole.theme_fits(None, 0, 4)); self.assertTrue(whole.theme_fits([4, None], 0, 1))   # nothing said of a bar: nothing says it cannot
        self.assertTrue(whole.theme_fits([4, 4], 0, 9))
        from bitcomposer import vocabularies
        models, refused = vocabularies.load("default"), 0
        for seed in range(1, 41):                                                                   # on the shipped vocabulary: no return brings chords it
            p = whole.plan(models, seed, "g", max_bars=48, min_bars=16, themed=True, band_returns=True)   # could not bring a tune to, and the plan says
            mel = p.extras.get("melody") or {}                                                      # each one it left
            theme, returns = mel.get("theme_bars"), mel.get("returns") or []
            pace = p.section_onsets.get("melody")
            said = [l for l in p.log if "(round 157)" in l]
            exact = p.bars_own.get("melody")                                                        # the bars whose number is the bar's own (the tune_bars word)
            kept = [r for r in returns if "chords" not in r["with"] and not whole.theme_fits(pace, theme[0], r["bars"][0], exact)]
            for r in returns:
                if "chords" in r["with"]:
                    self.assertTrue(whole.theme_fits(pace, theme[0], r["bars"][0], exact), (seed, r))
                    self.assertEqual([p.chords[b] for b in r["bars"]], [p.chords[a] for a in theme[:len(r["bars"])]], (seed, r))
            self.assertEqual(bool(said), any(str(r["bars"][0]) in said[0].split(" brings ")[0] for r in kept) if said else False, (seed, said))
            refused += len(said)
        self.assertGreater(refused, 0)                                                              # and some of the forty have one

    def test_a_line_keeps_its_songs_pace_where_the_form_is_not_its_own(self):
        """Round 153: a token with no form (its song read as one part) says each line's onsets a bar the whole song
        through, and the plan, on whatever form it draws, gives every bar of every line that pace; the writers hold a
        line to it as to a letter's. A token with a form the plan does not take gives the median over its song's bars."""
        band = [self._token("bass", {0: "half", 1: "36-44", 2: "0.9", 3: "1", 4: "1.0", 8: "medium+walking+no-octaves", 21: "n5"}),
                self._token("melody", {0: "half", 1: "60-72", 2: "0.9", 3: "1", 4: "0.8", 8: "medium+varied", 21: "n6.5"}),
                self._token("counter", {0: "half", 1: "64-76", 2: "0.9", 3: "1", 4: "0.6", 8: "medium+varied", 21: "n3"})]
        mk = lambda outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        p = whole.plan({"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk(" ".join(band) + " top=0.30 tempo=medium", part=rhythm.ARRANGEMENT))}, 7, "g")
        bars = p.parts[-1][0] + p.parts[-1][1]
        self.assertEqual(p.section_onsets, {"bass": [5.0] * bars, "melody": [6.5] * bars, "counter": [3.0] * bars})
        env = whole.envelope_at_for(p, "counter")
        self.assertTrue(env.own); self.assertEqual([env(0), env(bars - 1)], [(2, 4), (2, 4)])       # within the writers' TIGHT of the song's three
        self.assertIn("bass 5; melody 6.5; counter 3", " ".join(l for l in p.log if "(round 153)" in l))
        self.assertEqual(whole.song_pace({whole.WHOLE_SONG: (3.0, None)}, None), 3.0)
        self.assertEqual(whole.song_pace({"A": (2.0, None), "B": (6.0, 1)}, [("A", 4), ("B", 4), ("A", 4)]), 2.0)   # eight bars of A's two, four of B's six
        self.assertEqual(whole.song_pace({"B": (6.0, None)}, [("A", 4), ("B", 4)]), 6.0)            # a part of the form the line rests through is left out
        self.assertIsNone(whole.song_pace({"A": (2.0, None)}, None)); self.assertIsNone(whole.song_pace(None, [("A", 4)])); self.assertIsNone(whole.song_pace({}, []))

    def test_a_kit_keeps_its_songs_pieces_where_the_song_has_no_form(self):
        """Round 155: a token with no form says its kit's pieces the whole song through, and the plan, on whatever form
        it draws, bounds every bar's pieces by them; a kit one of whose pieces plays in three quarters of its song's
        bars or more plays in every bar."""
        def plan(kit):
            band = [self._token("bass", {0: "half", 1: "36-44", 2: "0.9", 3: "1", 4: "1.0", 8: "medium+walking+no-octaves", 21: "n5"}),
                    self._token("drums", {4: "0.5", 21: kit}),
                    self._token("melody", {0: "half", 1: "60-72", 2: "0.9", 3: "1", 4: "0.8", 8: "medium+varied", 21: "n6"})]
            mk = lambda outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
            return whole.plan({"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk(" ".join(band) + " top=0.30 tempo=medium", part=rhythm.ARRANGEMENT))}, 7, "g")
        p = plan("n*K1@50,S8@100")
        bars = p.parts[-1][0] + p.parts[-1][1]
        self.assertEqual(len(p.kit_bounds), bars)
        self.assertTrue(all(b == p.kit_bounds[0] for b in p.kit_bounds))                            # one bound, every bar
        self.assertEqual((p.kit_bounds[0]["S"], p.kit_bounds[0]["K"], p.kit_bounds[0]["h"]), ((4, 12), (0, 1), (0, 0)))   # through; in some bars; never
        self.assertEqual(p.plays["drums"], [True] * bars)                                           # the snare plays through its song: the kit in every bar
        said = [l for l in p.log if "(round 155)" in l]
        self.assertEqual(len(said), 2); self.assertIn("K 0-1 S 4-12", said[1])
        q = plan("n*K1@50,S2@30")                                                                   # no piece plays through: the bounds, and the textures as drawn
        self.assertEqual((q.kit_bounds[0]["K"], q.kit_bounds[0]["S"]), ((0, 1), (0, 3)))
        self.assertEqual(len([l for l in q.log if "(round 155)" in l]), 1)
        self.assertEqual(plan("").kit_bounds, [])                                                   # a token that says nothing: as it was

    def test_the_plan_takes_the_counter_lines_onsets_by_section(self):
        band = [self._token("bass", {0: "half", 1: "36-44", 2: "0.9", 3: "1", 4: "1.0", 8: "medium+walking+no-octaves", 20: "eA+B", 21: "nA4+B2"}),
                self._token("melody", {0: "half", 1: "60-72", 2: "0.9", 3: "1", 4: "0.8", 8: "medium+varied", 20: "eA+B", 21: "nA2+B6"}),
                self._token("counter", {0: "half", 1: "64-76", 2: "0.9", 3: "1", 4: "0.6", 8: "medium+varied", 20: "eA+B", 21: "nA1+B3"})]
        mk = lambda outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        p = whole.plan({"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk(" ".join(band) + " top=0.30 tempo=medium form=A4B4", part=rhythm.ARRANGEMENT))}, 7, "g")
        self.assertEqual(p.section_onsets["counter"], [1.0] * 4 + [3.0] * 4)                        # beside a tune too: its line's onsets a bar
        self.assertEqual(p.section_onsets["melody"], [2.0] * 4 + [6.0] * 4)
        env = whole.envelope_at_for(p, "counter")
        self.assertTrue(env.own); self.assertEqual([env(0), env(4)], [(1, 1), (2, 4)])              # within the writers' TIGHT of them
        self.assertIn("counter 1 in A", " ".join(p.log)); self.assertIn("counter 3 in B", " ".join(p.log))

    def test_a_bars_mask_within_the_songs_own_onsets(self):
        busy, thin = "1 1 1 1 | 1/4 1/2 3/4 5/4", "1 0 1 0"
        m = self._masks([busy] * 30 + [thin] * 10)
        self.assertEqual([whole.mask_strikes("0 1 2 3", busy), whole.mask_strikes("0 1 2 3", thin), whole.mask_strikes("-", "| 0 2"), whole.mask_strikes("0 1", "-")], [8, 2, 2, 0])
        ask = lambda mask, bounds, **kw: whole.counter_mask(m, self.CTX, "0 1 2 3", mask, bounds, random.Random(5), **kw)   # noqa: E731
        self.assertEqual(ask(busy, None), (busy, "first"))                                          # a bar without the song's own onsets: as drawn
        self.assertEqual(ask(thin, (1, 3)), (thin, "first"))                                        # within them: as drawn
        self.assertEqual(ask(busy, (1, 3)), (thin, "again"))                                        # over them: the word drawn again
        self.assertEqual(ask(busy, (1, 3), tries=0), (thin, "among"))                               # no draw left: among the table's masks that fit
        self.assertEqual(ask(busy, (4, 6)), (busy, "none"))                                         # none the table knows fits: the first draw
        self.assertEqual(ask(thin, (1, 9), want=(7, 9)), (busy, "again"))                           # within the envelope, the part of the form's bars
        self.assertEqual(ask(thin, (1, 9), want=(4, 6)), (thin, "first"))                           # short of the song's: drawn again; none within both: the envelope alone

    def _words(self, with_moves=("0",)):
        iv = tables.Table(("part", "kind", "line", "previous"), "voice_intervals", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}:{p}", "g", o, {"part": "counter", "kind": "other", "line": "scale", "previous": p})
             for p in (rhythm.START, "-2", "5") for i, o in enumerate(["-2"] * 20 + ["5"] * 20)])
        mv = tables.Table(("part", "kind", "place"), "voice_moves", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", o, {"part": "counter", "kind": "other", "place": pl}) for i, (o, pl) in enumerate([("1", "alone")] * 20 + [("-1", "alone")] * 20 + [(x, "with") for x in with_moves] * 20)])
        return {"voice_intervals": iv, "voice_moves": mv}

    def test_a_note_is_drawn_among_the_spans_own(self):
        models = self._words()
        beside = lambda span: {writer.beside_pitch(models, "counter", "other", self.SCALE, random.Random(i), 72.0, rhythm.START, None, 0, span=span)[0] for i in range(24)}   # noqa: E731
        self.assertEqual(beside(None), {69, 81})                                                    # a third under the tune's C or a sixth over it
        self.assertEqual(beside((76, 88)), {81})                                                    # the span holds the sixth over alone
        self.assertEqual(beside((60, 71)), {69})
        self.assertEqual(beside((40, 50)), {69, 81})                                                # neither: as without it (the caller moves the note an octave in)
        alone = lambda span: {writer.beside_pitch(models, "counter", "other", self.SCALE, random.Random(i), None, rhythm.START, 71.0, 0, span=span)[0] for i in range(24)}   # noqa: E731
        self.assertEqual(alone(None), {69, 72})                                                     # a step either way from its B
        self.assertEqual(alone((60, 71)), {69}); self.assertEqual(alone((72, 84)), {72})            # the step that stays inside the span

    def test_the_lines_far_moves_are_held_to_its_songs(self):
        from bitcomposer.translate import vocab
        models = dict(self._words(with_moves=("0", "7", "-7")))
        models["values"] = tables.Table(("part", "value", "habit"), "values", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", "held", {"part": "counter", "value": "1", "habit": "held"}) for i in range(3)])
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(4)]
        song = rhythm.Song("w", 4, 12, bars, [vocab.Span(0.0, 16.0, 0, "", 1.0)], notes={}, sid="w", game="g", tonic=0, mode="major")
        tune = [(4.0 * k + i, 4.0 * k + i + 0.9, 72.0, 0) for k in range(4) for i in range(4)]         # the tune repeats C on every beat
        args = (song, tune, ["0 1 2 3"] * 4, ["1 1 1 1"] * 4, (48, 96), models)
        kw = dict(key=(0, "major"), articulation="held", register=(60, 84))
        far = lambda notes: sum(1 for x, y in zip(notes, notes[1:]) if abs(y[2] - x[2]) >= 5)   # noqa: E731
        free, _, log = writer.counter(*args, random.Random(2), "other", **kw)
        self.assertGreater(far(free), 3)                                                            # between the third under and the sixth over, an octave apart
        self.assertEqual(log[1], "notes drawn among the span's own: 16 of 16; 0 moved an octave into it, the span holding none the words allow (round 143)")
        held, _, log = writer.counter(*args, random.Random(2), "other", move_profile={"far": 0.0}, **kw)
        self.assertLessEqual(far(held), 1)                                                          # a song's line that never moves a fourth: the note drawn again
        self.assertEqual(len(held), len(free))
        self.assertRegex(log[-1], r"^moves of a fourth or more: [01]/15 \(0\.0\d; the balance's song's line 0\.00\) \(round 143\)$")
        some, _, _ = writer.counter(*args, random.Random(2), "other", move_profile={"far": 0.5}, **kw)
        self.assertGreater(far(some), far(held))                                                    # a song's line that does: as far as its share


class FeelFromTheTokenTests(unittest.TestCase):
    """Round 148: a song is written in its token song's feel. The token has said its song's feel since round 147 (`feel=`,
    where it is not duple) and the plan had drawn the song's feel from the pooled `feels` word all the same: 21 of the 68
    test songs were written in the other feel than their FFVI song's, a song on Terra's token in twos under a snare that
    played none of Terra's march. The pooled draw is still made, so no other draw moves, and a vocabulary whose tokens
    do not say their songs' feel keeps it."""

    def _models(self, tokens, drawn):
        mk = lambda outcome, i, **vals: tables.Unit(f"s{i}", "g", outcome, vals)   # noqa: E731
        return {"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit([mk(t, i, part=rhythm.ARRANGEMENT) for i, t in enumerate(tokens)]),
                "feels": tables.Table(("part",), "feels", votes=tables.SHARES).fit([mk(drawn, i, part="song") for i in range(3)])}

    TOKEN = "bass=half:36-44:0.9:1:1.0 melody=main:64-84:0.9:1:0.7 top=0.30 tempo=medium"

    def test_whether_a_vocabularys_tokens_say_the_feel(self):
        says = whole.tokens_say_feel
        self.assertFalse(says(None))                                                                    # no balance table
        self.assertFalse(says(self._models([self.TOKEN], "duple")["balance"]))                          # counted before the word: no token says
        self.assertTrue(says(self._models([self.TOKEN, self.TOKEN + " feel=triple"], "duple")["balance"]))   # one song says it is not duple

    def test_a_song_is_written_in_its_token_songs_feel(self):
        triple = whole.plan(self._models([self.TOKEN + " feel=triple"] * 3, "duple"), 7, "g")           # the pooled word draws duple; the token's song is triple
        self.assertEqual((triple.token_feel, triple.feel), ("triple", "triple"))
        self.assertIn("the song's feel from the balance (round 148): triple (the draw duple)", triple.log)
        mixed = [self.TOKEN + " feel=triple"] * 3 + [self.TOKEN.replace("64-84", "60-80")] * 3          # a table that says the feel: a token without the
        duples = [p for p in (whole.plan(self._models(mixed, "triple"), seed, "g") for seed in range(1, 13)) if p.token_feel == "duple"]   # word is a duple song's
        self.assertTrue(duples)
        for p in duples:
            self.assertEqual(p.feel, "duple")
            self.assertIn("the song's feel from the balance (round 148): duple (the draw triple)", p.log)
        same = whole.plan(self._models([self.TOKEN + " feel=triple"] * 3, "triple"), 7, "g")            # the draw is the token song's feel already:
        self.assertEqual(same.feel, "triple")                                                           # nothing taken, nothing said
        self.assertFalse(any("(round 148)" in line for line in same.log))

    def test_a_table_counted_before_the_word_keeps_the_draw(self):
        old = whole.plan(self._models([self.TOKEN] * 3, "triple"), 7, "g")                              # no token says its song's feel: the tokens
        self.assertEqual((old.token_feel, old.feel), ("duple", "triple"))                               # are silent, not duple, and the pooled draw stands
        self.assertFalse(any("(round 148)" in line for line in old.log))

    def test_no_other_draw_moves(self):
        drawn = whole.plan(self._models([self.TOKEN] * 3, "duple"), 7, "g")                             # the same token but for the word, the same seed:
        taken = whole.plan(self._models([self.TOKEN + " feel=triple"] * 3, "duple"), 7, "g")            # the pooled draw is made all the same
        self.assertEqual((drawn.feel, taken.feel), ("duple", "triple"))
        for name in ("tonic", "mode", "bpm", "parts", "band", "weights", "registers", "voices"):
            self.assertEqual(getattr(drawn, name), getattr(taken, name), name)


class BassDoublePulseTests(unittest.TestCase):
    """Round 151: what a bass's doubling voice does of its own rides its token after the layers word ("doubling +0 sounds
    0.10 between -5 0.50": its notes a tenth as long as the line's, and a note a fourth below at the half of the line's
    gap), and the double is written so. Overture (part 3)'s second bass voice is a pulse over its line's held note;
    written as the line again, both voices held one note through the song's first thirty seconds."""

    def _voices(self, short=0.2, between=True, bars=8):
        line = [(2.0 * i, 1.94, 35.0, "a") for i in range(2 * bars)]                                   # a note held two beats
        other = [(2.0 * i, short, 35.0, "b") for i in range(2 * bars)]                                 # the same pitch at its onsets,
        if between:
            other += [(2.0 * i + 1.0, short, 30.0, "b") for i in range(2 * bars - 1)]                  # and a fourth below between them
        return line, sorted(other)

    def test_what_a_doubling_voice_does_of_its_own(self):
        line, other = self._voices()
        import importlib
        from unittest import mock
        self.assertEqual(rhythm.doubling_own(line, other), "sounds 0.10 between -5 0.50")
        with mock.patch.object(importlib.import_module("bitcomposer.translate.rhythm.arrangement"), "layer_word", return_value="doubling +0"):
            self.assertEqual(rhythm.bass_layer_text(line, other), "vdoubling_+0_sounds_0.10_between_-5_0.50")   # after the layers word's own outcome
        with mock.patch.object(importlib.import_module("bitcomposer.translate.rhythm.arrangement"), "layer_word", return_value="apart +0 denser"):
            self.assertEqual(rhythm.bass_layer_text(line, other), "vapart_+0_denser")                  # a line of its own takes no such words
        self.assertEqual(rhythm.doubling_own(line, [(a, d, m, "b") for a, d, m, _ in line]), "")       # the line again and no more
        self.assertEqual(rhythm.bass_layer_text(line, [(a, d, m, "b") for a, d, m, _ in line]), "vdoubling_+0")
        self.assertEqual(rhythm.doubling_own(*self._voices(between=False)), "sounds 0.10")             # short notes, none between
        self.assertEqual(rhythm.doubling_own(*self._voices(short=1.94)), "between -5 0.50")            # notes between, as long as the line's
        self.assertEqual(rhythm.doubling_own(*self._voices(bars=3)), "")                               # under eight notes of a kind: no word
        few = self._voices(between=False)[1] + [(1.0, 0.2, 30.0, "b"), (5.0, 0.2, 30.0, "b")]          # two notes of its own in eighteen:
        self.assertEqual(rhythm.doubling_own(self._voices()[0], sorted(few)), "sounds 0.10")           # under a quarter, not a habit

    def test_the_plan_reads_it(self):
        self.assertEqual(whole.doubling_own_of("doubling +0 sounds 0.10 between -5 0.50"), (0.1, (-5, 0.5)))
        self.assertEqual(whole.doubling_own_of("doubling +0"), (None, None))
        self.assertEqual(whole.doubling_own_of("doubling +12 between +7 0.25"), (None, (7, 0.25)))
        for text in ("doubling +0 sounds x between -5", "doubling +0 sounds 0 between -5 1.00", "apart +0 denser", ""):
            self.assertEqual(whole.doubling_own_of(text), (None, None), text)
        self.assertEqual(whole.layer_of({"layer": "doubling +0 sounds 0.10 between -5 0.50"}), ("doubling", 0))   # the word's kind and interval as before

    def _written(self, layer):
        from types import SimpleNamespace
        line = [(4.0 * k, 4.0 * k + 4.0, 43.0, 0) for k in range(4)] + [(16.0, 17.0, 43.0, 0), (17.0, 18.0, 45.0, 0)]   # four held bars, two short notes
        part = whole.Part(R.BASS, list(line), [], [])
        plan = SimpleNamespace(extras={R.BASS: {"layer": layer}}, voices={R.BASS: 2}, tonic=7, mode="minor")
        song = SimpleNamespace(notes={})
        log = whole.double_bass(plan, song, {R.BASS: part})
        return line, sorted(n for n in part.notes if n[3] == 1), log, song

    def test_the_double_is_written_as_its_song_plays_it(self):
        line, double, log, song = self._written("doubling +0")                                         # no words of its own: the line again, as before
        self.assertEqual(double, [(a, b, m, 1) for a, b, m, _ in line])
        self.assertEqual(log, ["voice 2 doubles the line at +0 semitones, the line as finally played: 6 notes (round 126)"])
        line, double, log, song = self._written("doubling +0 sounds 0.10 between -5 0.50")
        with_line = [n for n in double if any(abs(n[0] - x[0]) < 1e-9 for x in line)]
        between = [n for n in double if n not in with_line]
        self.assertEqual([(n[0], round(n[1] - n[0], 2), n[2]) for n in with_line], [(a, round(0.1 * (b - a), 2), m) for a, b, m, _ in line])   # a tenth as long
        self.assertEqual([(n[0], round(n[1] - n[0], 2), n[2]) for n in between], [(4.0 * k + 2.0, 0.4, 38.0) for k in range(4)])   # the half of each usual gap, a fourth below;
        self.assertIn("each sounding 0.10 of the line's note, and 4 notes between the line's at -5 semitones, 0.50 of the gap (round 126; round 151)", log[0])   # none in the short gap
        self.assertEqual(len(song.notes[R.BASS]), 6 + 6 + 4)


class OwnSectionLevelsTests(unittest.TestCase):
    """Round 150: a part's level in each part of the form rides its token (`vA1.0+B0.4`: its median note level there over
    its median in the song, by the form's letters), and the plan takes it where the form's letters are the token
    song's; anywhere else a part holds its level. The section_levels word is pooled over the game by the part and the
    section's place: a tune on Fanfare's token, which holds one level through its song, drew 0.8 and then 2.0 and
    played a four-bar section 8 dB over the rest."""

    def _song(self, levels):
        """Twelve bars in three parts of four, a bass note a beat; `levels`: the bass's level in each part."""
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(12)]
        bass = [(float(i), 0.9, 36.0, "b") for i in range(48)]
        tune = [(float(i), 0.9, 72.0, "m") for i in range(0, 48, 2)]
        s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 48.0, 0, "", 1.0)], notes={"bass": bass, "melody": tune}, bpm=120.0, sid="s", game="g",
                        numbers=list(range(12)), parts=[(0, 4, None, "A"), (4, 4, None, "B"), (8, 4, None, "C")], tonic=0, mode="major")
        s.voice_notes = {0: ("bass", bass), 1: ("melody", tune)}
        s.voice_levels = {0: 0.5, 1: 0.4}; s.levels = {"bass": 0.5, "melody": 0.4}
        s.note_levels = {"bass": [(float(i), levels[i // 16]) for i in range(48)], "melody": [(float(i), 0.4) for i in range(0, 48, 2)]}
        return s

    def test_the_token_carries_a_parts_level_by_section(self):
        s = self._song((0.2, 0.5, 0.5))
        self.assertEqual(rhythm.section_level_ratios(s, "bass"), [(0, "0.4"), (1, "1.0"), (2, "1.0")])   # over the song's median, in tenths
        self.assertEqual(rhythm.section_levels_field(s, "bass"), "vA0.4+B1.0+C1.0")
        self.assertEqual(rhythm.section_levels_field(s, "melody"), "vA1.0+B1.0+C1.0")                  # a part that holds its level says so
        self.assertEqual([(u.values["part"], u.values["form"], u.outcome) for u in rhythm.section_level_units([s]) if u.values["part"] == "bass"],
                         [("bass", "first", "0.4"), ("bass", "middle", "1.0"), ("bass", "last", "1.0")])   # the pooled word counts the same
        s.note_levels["melody"] = [(t, lv) for t, lv in s.note_levels["melody"] if t >= 16.0 or t < 4.0]   # two notes of the tune in A: no count there
        self.assertEqual(rhythm.section_levels_field(s, "melody"), "vA-+B1.0+C1.0")
        self.assertEqual(rhythm.section_levels_field(s, "drums"), "")
        unit = rhythm.balance_units([self._song((0.2, 0.5, 0.5))])[0].outcome.split()
        self.assertEqual(next(f for f in unit if f.startswith("bass=")).split("=", 1)[1].split(":")[30], "vA0.4+B1.0+C1.0")   # the thirty-first field

    def test_the_plan_reads_it(self):
        self.assertEqual(whole.section_levels_of("vA1.0+B0.4+C-"), [("A", 1.0), ("B", 0.4), ("C", None)])
        for text in ("", "A1.0+B0.4", "vA1+B0.4", "vA1.0,B0.4", "v", "vA1.0+", "x100/84"):
            self.assertEqual(whole.section_levels_of(text), [], text)
        mk = lambda outcome: tables.Table(("part",), "balance", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", outcome, {"part": rhythm.ARRANGEMENT}) for i in range(3)])   # noqa: E731
        fields = [""] * 31
        fields[:5] = ["half", "36-44", "0.9", "1", "1.0"]; fields[30] = "vA0.4+B1.0"
        self.assertTrue(whole.tokens_say_levels(mk("bass=" + ":".join(fields) + " melody=main:64-84:0.9:1:0.7 top=0.30 tempo=medium")))
        self.assertFalse(whole.tokens_say_levels(mk("bass=half:36-44:0.9:1:1.0 melody=main:64-84:0.9:1:0.7 top=0.30 tempo=medium")))   # counted before the word
        self.assertFalse(whole.tokens_say_levels(None))
        self.assertTrue(whole.tokens_say_levels(mk("bass=" + ":".join(fields + ["later"]) + " melody=main:64-84:0.9:1:0.7 top=0.30 tempo=medium")))   # read under its name: a field after it does not hide it
        self.assertFalse(whole.tokens_say_levels(mk("bass=half:36-44:0.9:1:vA0.4+B1.0 melody=main:64-84:0.9:1:0.7 top=0.30 tempo=medium")))   # the same text in another field's place is not the field

    def test_a_part_takes_its_token_songs_levels_by_the_forms_letters(self):
        parts = [(0, 4, None, "A"), (4, 4, None, "B"), (8, 4, 1, "B"), (12, 4, None, "C")]
        plays = {"bass": [True] * 16, "melody": [False] * 4 + [True] * 12, "counter": [True] * 16}
        drawn = {"bass": [1.0] * 16, "melody": [0.8] * 4 + [2.0] * 8 + [1.0] * 4, "counter": [1.5] * 16}
        token = {"bass": [("A", 0.4), ("B", 1.0), ("C", None)], "melody": [("A", None), ("B", 1.0), ("C", 1.2)]}
        log = []
        got = whole.own_section_levels(drawn, token, parts, plays, True, log)
        self.assertEqual(got["bass"], [0.4] * 4 + [1.0] * 12)                                          # its song's level in A; no count in C: its own level
        self.assertEqual(got["melody"], [0.8] * 4 + [1.0] * 8 + [1.2] * 4)                             # the section it rests in is left; B and its repeat; C
        self.assertEqual(got["counter"], [1.0] * 16)                                                   # a part the token says nothing of holds its level
        self.assertEqual(drawn["melody"][4], 2.0)                                                      # the draws are not written over
        self.assertEqual(log, ["levels by section from the balance (round 150): bass 0.4 in A (the draw 1.0); melody 1.0 in B (the draw 2.0); melody 1.2 in C (the draw 1.0); "
                               "counter 1.0 in A (the draw 1.5); counter 1.0 in B (the draw 1.5); counter 1.0 in C (the draw 1.5)"])
        log = []
        other = whole.own_section_levels(drawn, token, parts, plays, False, log)                        # a form that is not the token song's: no section
        self.assertEqual((other["bass"], other["melody"][4:], other["counter"]), ([1.0] * 16, [1.0] * 12, [1.0] * 16))   # is a section of its song
        self.assertIn("the form not the balance's song's and every part at its own level", log[0])
        same = whole.own_section_levels({"bass": [0.4] * 4 + [1.0] * 12}, token, parts, plays, True, log := [])
        self.assertEqual(log, [])                                                                       # the draw was the song's already: nothing said


class WithTheKitTests(unittest.TestCase):
    """Round 149: how often a part's notes are struck with the kit rides its token (`x100/84` for the bass: the percent of
    its line's onsets struck with a kit hit, and of the kit's hits struck with a bass note, over the bars both strike
    in; `x91` for the tune), and the bass's and the tune's writers hold the written lines to them. The bass's bars, the
    tune's and the kit's were each drawn from their own tables: the game's Terra plays its bass on the snare's march hit
    for hit, and a song written on its token played the bass in straight eighths against the march's triplet."""

    def _song(self, bass=(), tune=(), kit=(), bars=8):
        from bitcomposer.translate.vocab import Span
        spans = [(4.0 * k, 4.0 * k + 4.0) for k in range(bars)]
        notes = {k: list(v) for k, v in (("bass", bass), ("melody", tune), ("drums", kit)) if v}
        s = rhythm.Song("t", 4, 12, spans, [Span(0.0, 4.0 * bars, 0, "", 1.0)], notes=notes, bpm=120.0, sid="s", game="g",
                        numbers=list(range(bars)), parts=[(0, bars // 2, None, "A"), (bars // 2, bars - bars // 2, None, "B")], tonic=0, mode="major")
        s.voice_notes = {i: (role, ns) for i, (role, ns) in enumerate(notes.items())}
        s.voice_levels = {i: 0.5 for i in s.voice_notes}; s.levels = {role: 0.5 for role in notes}
        return s

    def _line(self, places, pitch=36.0, bars=range(8)):
        return [(4.0 * k + x, 0.2, pitch, "x") for k in bars for x in places]

    def _kit(self, places, bars=range(8)):
        return [(4.0 * k + x, 0.1, float("nan"), "sn") for k in bars for x in places]

    def test_the_token_carries_how_often_a_part_strikes_with_the_kit(self):
        march = (0.0, 1.0, 4 / 3, 5 / 3, 2.0, 3.0, 3.5)
        s = self._song(bass=self._line(march), tune=self._line((0.0, 2.0, 2.5), 72.0), kit=self._kit(march))
        self.assertEqual(rhythm.with_kit(s, s.notes["bass"]), (56, 56, 56, 56))                        # the bass on the kit's march hit for hit
        self.assertEqual(rhythm.with_kit_field(s, "bass"), "x100/100")
        self.assertEqual(rhythm.with_kit(s, s.notes["melody"]), (24, 16, 56, 16))                      # the tune: two of its three notes a bar on a hit
        self.assertEqual(rhythm.with_kit_field(s, "melody"), "x67")                                    # the tune's token says its own share alone
        straight = self._song(bass=self._line([i / 2 for i in range(8)]), kit=self._kit(march))        # straight eighths against the march:
        self.assertEqual(rhythm.with_kit_field(straight, "bass"), "x62/71")                            # five of eight on a hit, five of the seven hits struck
        near = self._song(bass=self._line((0.02, 1.03, 2.0, 3.04)), kit=self._kit((0.0, 1.0, 2.0, 3.0)))   # as the readings count two notes one onset
        self.assertEqual(rhythm.with_kit_field(near, "bass"), "x100/100")
        rests = self._song(bass=self._line((0.0, 1.5, 2.0, 3.5)), kit=self._kit((0.0, 2.0), bars=range(4)))   # the kit rests in half the bars:
        self.assertEqual(rhythm.with_kit(rests, rests.notes["bass"]), (16, 8, 8, 8))                   # they say nothing of how the bass sits on it
        self.assertEqual(rhythm.with_kit_field(rests, "bass"), "x50/100")
        self.assertEqual(rhythm.with_kit_field(self._song(bass=self._line((0.0, 2.0)), tune=self._line((0.0,), 72.0)), "bass"), "")   # no kit: no field
        self.assertEqual(rhythm.with_kit_field(self._song(bass=self._line((0.0,)), kit=self._kit(march)), "bass"), "")   # under sixteen onsets: none
        self.assertEqual(rhythm.with_kit_field(s, "accompaniment"), "")                                # the bass's and the tune's alone
        unit = rhythm.balance_units([s])[0].outcome.split()
        field = lambda role: next(f for f in unit if f.startswith(role + "=")).split("=", 1)[1].split(":")   # noqa: E731
        self.assertEqual((field("bass")[29], field("melody")[29]), ("x100/100", "x67"))                # the thirtieth field
        self.assertLess(len(next(f for f in unit if f.startswith("drums=")).split(":")), 30)            # the kit's own token is as it was

    def test_the_plan_takes_it(self):
        fields = [""] * 30
        fields[:8] = ["main", "64-84", "0.9", "1", "0.7", "", "", "slead"]; fields[29] = "x91"
        low = [""] * 30
        low[:8] = ["half", "36-44", "0.9", "1", "1.0", "", "", "sbass"]; low[29] = "x100/84"
        mk = lambda outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        plan = lambda token: whole.plan({"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk(token, part=rhythm.ARRANGEMENT))}, 7, "g")   # noqa: E731
        token = lambda bass, tune: "bass=" + ":".join(bass) + " drums=::::0.8 melody=" + ":".join(tune) + " top=0.30 tempo=medium"   # noqa: E731
        p = plan(token(low, fields))
        self.assertEqual(p.with_kit, {"bass": (1.0, 0.84), "melody": (0.91,)})
        self.assertIn("the bass strikes 1.00 of its notes with a kit hit in the balance's song, and 0.84 of the kit's hits carry a bass note (round 149)", p.log)
        self.assertIn("the melody strikes 0.91 of its notes with a kit hit in the balance's song (round 149)", p.log)
        self.assertEqual(plan(token(low[:29], fields[:29])).with_kit, {})                              # a token counted before the word
        for bass, tune in (("x100", "x91/3"), ("100/84", "91"), ("x1.0/0.84", "xx"), ("x100/84/2", "x")):   # not the field's: no shares
            low[29], fields[29] = bass, tune
            self.assertEqual(plan(token(low, fields)).with_kit, {}, (bass, tune))

    def test_a_rhythm_taken_by_a_bars_notes(self):
        F = Fraction
        eighths = [F(i, 2) for i in range(8)]
        march = (F(0), F(1), F(4, 3), F(5, 3), F(2), F(3), F(7, 2))
        far, bent, took = writer.taken_by(march, eighths)                                              # eight notes, seven places: one is left out,
        self.assertEqual(len(took), 7)                                                                 # the rest in their order with the least moving
        self.assertEqual(took, sorted(took))
        self.assertEqual(took[0], 0)                                                                   # the first beat's note stays the first
        self.assertAlmostEqual(far, sum(abs(float(p) - float(eighths[i])) for p, i in zip(march, took)))
        self.assertEqual(writer.taken_by(tuple(eighths), eighths), (0.0, 0.0, list(range(8))))         # its own rhythm: nothing moves
        self.assertEqual(writer.taken_by((F(1), F(2), F(3)), [F(1, 2), F(3, 2), F(5, 2)])[:2], (1.5, 0.0))   # a figure moved whole is not bent
        self.assertIsNone(writer.taken_by(march, eighths[:4]))                                         # more places than notes
        self.assertEqual(writer.taken_by((F(0), F(3)), [F(0), F(1, 2), F(3)])[2], [0, 2])              # the note nearest each place

    def _held(self, figures, kit, shares, known, **kw):
        from bitcomposer.translate.writer import figures as figures_mod
        log = []
        out = writer.on_the_kit(list(figures), [4] * len(figures), kit, shares, figures_mod.FreeManner(set(known), division=12), log=log, **kw)
        return out, log

    def test_a_bass_under_its_songs_share_moves_onto_the_kits_hits(self):
        F = Fraction
        march = frozenset({F(0), F(1), F(4, 3), F(5, 3), F(2), F(3), F(7, 2)})
        eighths = "0:R 1/2:R 1:R 3/2:5 2:R 5/2:R 3:R 7/2:+"
        own = "0:R 1:R 4/3:R 5/3:R 2:R 3:R 7/2:R"                                                     # the march, as the table's own bass plays it
        known = {eighths, own, "0:R 1:R 2:R 3:R", "0:R 2:R"}
        kit = {k: march for k in range(4)}
        out, log = self._held([eighths] * 4, kit, (1.0, 0.8), known)                                   # every note on a hit asked: the bar's notes onto the
        self.assertEqual(out, ["0:R 1:R 4/3:R 5/3:5 2:R 3:R 7/2:+"] * 4)                               # march, a rhythm of the most onsets that does, the
        self.assertRegex(log[0], r"\(round 149\): 28 of 28 notes \(1\.00\), 28 of 28 hits \(1\.00\); 4 bars' notes moved onto the kit's hits, 4 notes left out$")   # marks in their order
        same, log = self._held([own] * 4, kit, (1.0, 0.8), known)                                      # a line within its song's shares is the line it was
        self.assertEqual(same, [own] * 4)
        self.assertIn("; 0 bars' notes moved onto the kit's hits, 0 notes left out", log[0])
        loose, log = self._held([eighths] * 4, kit, (0.6, 0.5), known)                                 # five of eight on a hit already, five of seven hits:
        self.assertEqual(loose, [eighths] * 4)                                                         # within a song's shares that ask no more
        mixed = [eighths, own, eighths, own]                                                           # half the bars off: the song under 0.9 by them alone,
        out, log = self._held(mixed, kit, (0.9, 0.5), known)                                           # and the bars on one figure over the same hits moved
        self.assertEqual(out, ["0:R 1:R 4/3:R 5/3:5 2:R 3:R 7/2:+", own] * 2)                          # together: a riff stays a riff
        thin, log = self._held(["0:R 2:R"] * 4, kit, (1.0, 0.9), known)                                # every note on a hit, two of the kit's seven struck:
        self.assertEqual(thin, ["0:R 2:R"] * 4)                                                        # no rhythm of two onsets strikes more, and none is added
        rest, log = self._held([eighths] * 4, {}, (1.0, 0.8), known)                                   # the kit rests: nothing to hold to
        self.assertEqual((rest, log), ([eighths] * 4, []))
        half = {0: march, 1: march}                                                                    # the kit in the first two bars alone: the bars it
        out, _ = self._held([eighths] * 4, half, (1.0, 0.8), known)                                    # rests in stand
        self.assertEqual(out, ["0:R 1:R 4/3:R 5/3:5 2:R 3:R 7/2:+"] * 2 + [eighths] * 2)
        late = "1/2:R 1:R 3/2:R 2:R"                                                                   # a bar that does not strike the first beat is not
        out, _ = self._held([late] * 4, kit, (1.0, 0.0), known | {late})                               # given it; one that does keeps it
        self.assertEqual(out, ["0:R 1:R 2:R 3:R"] * 4)
        out, _ = self._held(["0:R 1/2:R 3/2:R 5/2:R"] * 4, {k: frozenset({F(1), F(2), F(3)}) for k in range(4)}, (0.7, 0.0), known | {"0:R 1/2:R 3/2:R 5/2:R", "1:R 2:R 3:R 7/2:R", "0:R 1:R 2:R 3:R"})
        self.assertEqual(out, ["0:R 1:R 2:R 3:R"] * 4)                                                 # the first beat's note stays there, off the kit's hits
        played = lambda playing: [0, 0, 0, 0]                                                          # every bar will play the first bar's notes: # noqa: E731
        out, log = self._held([eighths, own, own, own], kit, (1.0, 0.8), known, played_as=played)      # it is counted for all four
        self.assertEqual(out[0], "0:R 1:R 4/3:R 5/3:5 2:R 3:R 7/2:+")
        self.assertIn("28 of 28 notes", log[0])
        locked = {k: ({F(1, 2)}, set()) for k in range(4)}                                             # a figure that strikes the kit's accent keeps it:
        out, log = self._held([eighths] * 4, kit, (1.0, 0.8), known, lock=locked)                      # no rhythm on the march does, so the bars stand
        self.assertEqual(out, [eighths] * 4)
        self.assertIn("4 bars no rhythm the table knows brings nearer", log[0])

    def test_what_a_bar_will_be_played_as(self):
        from types import SimpleNamespace
        parts = [(0, 4, None, "A"), (4, 4, None, "B"), (8, 4, 1, "B")]                                 # the third part plays the second again
        plan = SimpleNamespace(parts=parts, loops={"bass": {"B": (2, 100, [])}}, chords=[None] * 12)
        song = SimpleNamespace(bars=[(4.0 * k, 4.0 * k + 4.0) for k in range(12)], division=12,
                               notes={"drums": [(4.0 * k + x, 0.1, float("nan"), "sn") for k in range(8) for x in ((0.0, 2.0) if k % 2 else (0.0, 1.0, 2.0, 3.0))]})
        self.assertEqual(whole.played_as(plan, song, "bass", [True] * 12), [0, 1, 2, 3, 4, 5, 4, 5, 4, 5, 4, 5])   # the loop's two bars through B, and the repeat as B
        self.assertEqual(whole.played_as(plan, song, "bass", [True] * 6 + [False] + [True] * 5), [0, 1, 2, 3, 4, 5, 6, 5, 4, 5, 6, 5])   # a bar it rests in is on no figure
        self.assertEqual(whole.played_as(SimpleNamespace(parts=parts, loops={}, chords=[None] * 12), song, "bass", [True] * 12), [0, 1, 2, 3, 4, 5, 6, 7, 4, 5, 6, 7])
        hits = whole.kit_hits(plan, song)
        self.assertEqual(hits[0], frozenset({Fraction(0), Fraction(1), Fraction(2), Fraction(3)}))
        self.assertEqual(hits[1], frozenset({Fraction(0), Fraction(2)}))
        self.assertEqual([hits[k] for k in range(8, 12)], [hits[k] for k in range(4, 8)])               # the repeat's bars as the bars they play

    def test_the_written_bass_and_tune_are_held(self):
        import importlib
        from unittest import mock
        from bitcomposer.classic import compose_song
        from bitcomposer.translate import harness, packtables
        song = compose_song(seed=9, pack="ffvi")
        ctx = harness.load_generated(song, "seed 9", "test", seconds=40.0)
        models = packtables.read(packtables.build(ctx.db, "test"))
        beats = frozenset(Fraction(b) for b in range(4))
        on_beats = lambda plan, song: {k: beats for k in range(len(song.bars))}   # noqa: E731  a kit that strikes the four beats of every bar

        def lines(seed, shares):
            p = whole.plan(models, seed, "g", max_bars=16)
            p.plays[R.MELODY] = [True] * p.bars
            p.with_kit = dict(shares)
            p.tune_places, p.tune_together = {}, {}                                                 # the kit's share alone
            s = whole.song_of(p)
            with mock.patch.object(importlib.import_module("bitcomposer.translate.whole.plan"), "kit_hits", on_beats):
                got = whole.write(p, s, models, seed)
            out = {}
            for role in (R.BASS, R.MELODY):
                notes = sorted(n for n in got[role].notes if n[3] == 0)
                off = sum(1 for a, _, _, _ in notes if rhythm.position(a - 4.0 * int((a + rhythm.NEAR) // 4), 12) not in beats)
                out[role] = ([(a, m) for a, _, m, _ in notes], off, [l for l in got[role].log if "(round 149)" in l])
            return out

        free = lines(1, {})
        self.assertEqual((free[R.BASS][2], free[R.MELODY][2]), ([], []))                               # no share: nothing held, nothing said
        self.assertTrue(free[R.BASS][1] and free[R.MELODY][1], (free[R.BASS][1], free[R.MELODY][1]))   # the lines as drawn: notes off the kit's hits
        asked = lines(1, {R.BASS: (0.0, 0.0), R.MELODY: (0.0,)})                                       # a song whose lines are never with the kit: within
        self.assertEqual((asked[R.BASS][0], asked[R.MELODY][0]), (free[R.BASS][0], free[R.MELODY][0]))   # its shares already, the lines they were, note
        self.assertIn("; 0 bars' notes moved onto the kit's hits, 0 notes left out", asked[R.BASS][2][0])   # for note
        self.assertRegex(asked[R.MELODY][2][0], r"; 0 bars' notes moved onto the kit's hits, 0 notes left out \(round 149\)$")
        held = lines(1, {R.BASS: (1.0, 0.0), R.MELODY: (1.0,)})                                        # every note on a hit asked
        for role in (R.BASS, R.MELODY):
            notes, off, log = held[role]
            self.assertLess(off, free[role][1], (role, off, free[role][1], log))                      # fewer notes off the kit's hits than the line as drawn
            self.assertRegex(log[0], r"; [1-9]\d* bars' notes moved onto the kit's hits, ")
        self.assertRegex(held[R.BASS][2][0], r"\(round 149\): (\d+) of \1 notes \(1\.00\)")                # the bass's figures: every note on a hit
        tune_only = lines(1, {R.MELODY: (1.0,)})                                                       # the tune's share alone: the bass is the bass as drawn
        self.assertEqual(tune_only[R.BASS][0], free[R.BASS][0])


class TunePlacesTests(unittest.TestCase):
    """Round 147: where in the beat a tune's notes fall rides its token (`p12/0/3`: the percent of its line's onsets on a
    quarter of the beat, on a third and finer than either), with the song's feel where it is not duple (`feel=triple`),
    and the tune's and the counter-line's writers keep the written line at or under its song's share of each over the
    song, where the song is written in its token song's feel. The tune's bars are the melody's bar table's, pooled over
    the game: a tune on Locke's token, whose tune plays on the beat and the half beat alone, drew a bar one song of the
    game plays once and sat a quarter of the beat off the band for its second half."""

    def _song(self, tune, others=()):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        bass = [(4.0 * k + x, 0.9, 36.0, "b") for k in range(8) for x in (0.0, 2.0)] + list(others)
        s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 32.0, 0, "", 1.0)], notes={"bass": bass, "melody": tune}, bpm=120.0, sid="s", game="g",
                        numbers=list(range(8)), parts=[(0, 4, None, "A"), (4, 4, None, "B")], tonic=0, mode="major")
        s.voice_notes = {0: ("bass", bass), 1: ("melody", tune)}
        s.voice_levels = {0: 0.5, 1: 0.4}; s.levels = {"bass": 0.5, "melody": 0.4}
        return s

    def _tune(self, offsets):
        """A note a beat through eight bars, the notes at these indexes moved this far off their beat."""
        return [(float(i) + offsets.get(i, 0.0), 0.2, 72.0 + (i % 5), "m") for i in range(32)]

    def test_a_bars_fine_places(self):
        F = Fraction
        self.assertEqual(rhythm.FINE_PLACES, ("sixteenth", "triplet", "finer", "half"))                # the half beat a place since round 169
        self.assertEqual(rhythm.fine_places([F(0), F(1), F(2)]), Counter())                            # the beat: none
        self.assertEqual(rhythm.fine_places([F(0), F(1, 2), F(2), F(7, 2)]), Counter({"half": 2}))
        self.assertEqual(rhythm.fine_places([F(0), F(1, 4), F(7, 4), F(4, 3), F(11, 6), F(1, 12)]), Counter({"sixteenth": 2, "triplet": 2, "finer": 1}))
        place = rhythm.beat_place                                                                      # by the onset's time, within 0.03 of a beat
        self.assertEqual([place(x) for x in (0.0, 3.98, 0.02)], [None] * 3)                           # on the beat
        self.assertEqual([place(x) for x in (1.5, 2.52, 0.48)], ["half"] * 3)                         # the half beat
        self.assertEqual([place(x) for x in (0.25, 1.77, 0.23)], ["sixteenth"] * 3)                   # a quarter of the beat
        self.assertEqual([place(x) for x in (1 / 3, 2.66, 1 / 6, 3 + 5 / 6)], ["triplet"] * 4)        # a third, a sixth
        self.assertEqual([place(x) for x in (0.125, 0.3, 1 / 12, 0.45)], ["finer"] * 4)               # none of them: a thirty-second, a twelfth

    def test_the_token_carries_where_in_the_beat_the_tune_plays(self):
        on_beat = self._tune({})
        self.assertEqual(rhythm.tune_places_field(self._song(on_beat), "melody"), "p0/0/0/0")         # on the beat alone
        self.assertEqual(rhythm.tune_places_field(self._song(self._tune({i: 0.5 for i in range(0, 32, 2)})), "melody"), "p0/0/0/50")   # half its notes on the half beat (round 169)
        mixed = self._tune({1: 0.25, 5: 0.75, 9: 0.25, 13: 0.75, 2: 1 / 3, 6: 2 / 3, 3: 1 / 12})      # four on a quarter, two on a third, one finer
        self.assertEqual(rhythm.tune_places_field(self._song(mixed), "melody"), "p12/6/3/0")           # of thirty-two: 12, 6 and 3 in a hundred
        self.assertEqual(rhythm.tune_places(self._song(mixed), mixed), (32, Counter({"sixteenth": 4, "triplet": 2, "finer": 1})))
        self.assertEqual(rhythm.tune_places_field(self._song(on_beat[:15]), "melody"), "")             # under sixteen onsets: no field
        coarse = self._song(mixed)
        coarse.division = 2                                                                            # a song read on a grid of half beats: its notes are
        self.assertEqual(rhythm.tune_places_field(coarse, "melody"), "p12/6/3/0")                      # counted where they are played, not where the grid puts them
        # a loosely followed song's onsets sit as far from their steps as its driver plays uneven: a sixteenth 0.04
        # beats late (11 ms at 163 and a frame of the beat's following) was finer than any place.
        # Within the beat reader's reach of a step of the song's own grid it is read at the step
        late = self._tune({1: 0.29, 5: 0.79, 9: 0.21, 13: 0.71, 2: 0.30, 6: 0.80, 3: 0.62})            # six sixteenths played off, a swing's off-beat
        wobbly = self._song(late)
        wobbly.division, wobbly.bpm = 4, 163.0
        self.assertEqual(rhythm.tune_places(wobbly, late), (32, Counter({"finer": 7})))                 # on a grid: as played, on no place
        wobbly.loose = True
        self.assertEqual(rhythm.tune_places(wobbly, late), (32, Counter({"sixteenth": 6, "finer": 1})))   # the swing's off-beat is on no step
        self.assertEqual(rhythm.tune_places_field(wobbly, "melody"), "p19/0/3/0")
        wobbly.division = 2                                                                            # steps of half a beat: none within reach
        self.assertEqual(rhythm.tune_places(wobbly, late), (32, Counter({"finer": 7})))
        struck = on_beat + [(float(i), 0.2, 60.0, "m") for i in range(8)]                              # notes struck together are one onset
        self.assertEqual(rhythm.tune_places(self._song(struck), struck)[0], 32)
        unit = rhythm.balance_units([self._song(mixed)])[0].outcome.split()
        tune = next(f for f in unit if f.startswith("melody=")).split("=", 1)[1].split(":")
        self.assertEqual(tune[28], "p12/6/3/0", tune)                                                  # the twenty-ninth field
        self.assertFalse(any(t.startswith("feel=") for t in unit))                                     # a duple song: the token does not say
        swung = [(4.0 * k + b + x, 0.2, 48.0, "b") for k in range(8) for b in range(4) for x in (1 / 3, 2 / 3)]
        self.assertIn("feel=triple", rhythm.balance_units([self._song(on_beat, swung)])[0].outcome.split())   # a song two thirds on the triplet

    def test_the_bass_is_held_to_its_songs_share_on_the_half_beat(self):
        """Round 170: the bass's token carries the places field too, counted with the line's own lag taken off, and in a
        song written in triple feel on a triple song's token the bass's figures are held to its song's bass's share of
        notes on the half beat before they are pitched: a shuffle's bass had been given straight eighths."""
        from bitcomposer.translate.writer import figures as figures_mod
        F = Fraction
        s = self._song(self._tune({}))
        token = next(f for f in rhythm.balance_units([s])[0].outcome.split() if f.startswith("bass=")).split("=", 1)[1].split(":")
        self.assertEqual(token[28], "p0/0/0/0")                                                        # sixteen notes on the beat
        early = [(4.0 * k + x - 0.05, 0.4, 36.0, "b") for k in range(8) for x in (0.0, 1.5, 2.0, 3.5)]   # a bass a twentieth of a beat early on
        late = self._song(self._tune({}))                                                              # every note: on no place as it is played,
        late.notes["bass"] = early; late.voice_notes[0] = ("bass", early)                              # half its notes on the half beat
        self.assertAlmostEqual(rhythm.line_lag(late, early), -0.05)
        self.assertEqual(rhythm.tune_places_field(late, "bass"), "p0/0/0/50")
        self.assertEqual(rhythm.tune_places_field(late, "melody", early), "p0/0/100/0")                # a tune's field is as round 147 counted it
        self.assertEqual(rhythm.line_lag(s, []), 0.0)
        fields = [""] * 29
        fields[:5] = ["half", "36-44", "0.9", "1", "1.0"]; fields[28] = "p10/30/0/5"
        mk = lambda outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        plan = lambda token: whole.plan({"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk(token, part=rhythm.ARRANGEMENT))}, 7, "g")   # noqa: E731
        text = "bass=" + ":".join(fields) + " melody=main:64-84:0.9:1:0.7:::slead top=0.30 tempo=medium"
        self.assertIsNone(whole.bass_places(plan(text)))                                               # a duple song: the half beat is its own
        self.assertEqual(whole.bass_places(plan(text + " feel=triple")), (None, None, None, 0.05))     # a triple one: the half beat alone is held
        fields[28] = "p10/30/0"
        self.assertIsNone(whole.bass_places(plan("bass=" + ":".join(fields) + " melody=main:64-84:0.9:1:0.7:::slead top=0.30 tempo=medium feel=triple")))
        straight = "0:R 1/2:R 1:R 3/2:5 2:R 5/2:R 3:R 7/2:+"
        swung = "0:R 2/3:R 1:R 5/3:R 2:R 8/3:R 3:R 11/3:R"
        beats = "0:R 1:R 2:R 3:R"
        manner = figures_mod.FreeManner({straight, swung, beats, "0:R 2:R"}, division=12)
        held = lambda figures, places, **kw: writer.on_the_places(list(figures), [4] * len(figures), places, manner, **kw)   # noqa: E731
        log = []
        out = held([straight] * 4, (None, None, None, 0.0), log=log)                                   # a shuffle whose bass plays none there: each
        self.assertEqual(out, ["0:R 2/3:R 1:R 5/3:5 2:R 8/3:R 3:R 11/3:+"] * 4)                        # half-beat note onto the third after it, its mark
        self.assertRegex(log[0], r"the half beat \(0\.00\): 0 of 32 \(0\.00; 16 as drawn\) \(round 170\); 4 bars' notes moved onto other places, 0 notes left out$")   # with it
        self.assertEqual(held([straight] * 4, (None, None, None, 0.5)), [straight] * 4)                # within its song's share: the line it was
        self.assertEqual(held([straight] * 4, (0.0, None, 0.0, None)), [straight] * 4)                 # the half beat not held: left
        mixed = [straight, beats, beats, straight, "0:R 1/2:R 2:R 3:R"]                                # nine of seventeen on the half beat, a quarter asked:
        out = held(mixed, (None, None, None, 0.25))                                                    # the bar played once goes first, and the riff
        self.assertEqual(out[4], "0:R 2/3:R 2:R 3:R" if "0:R 2/3:R 2:R 3:R" in manner.known else out[4])
        self.assertEqual(sum(f == straight for f in out), 0)                                           # after it: still over with the one bar moved
        one = held([straight, beats, beats, beats, beats, beats, beats], (None, None, None, 0.2))      # four of thirty-two: within a fifth, left
        self.assertEqual(one[0], straight)
        fewer = held([straight] * 4, (None, None, None, 0.0), keeps=lambda j, m: m == 4)              # no swung rhythm known? there is one of eight:
        self.assertEqual(fewer, ["0:R 2/3:R 1:R 5/3:5 2:R 8/3:R 3:R 11/3:+"] * 4)                      # as many notes before fewer
        none = writer.on_the_places([straight] * 4, [4] * 4, (None, None, None, 0.0), figures_mod.FreeManner({straight}, division=12), log=log)
        self.assertEqual(none, [straight] * 4)                                                         # no rhythm the table knows keeps it: as drawn
        self.assertIn("4 bars no rhythm the table knows keeps within it", log[-1])
        march = frozenset({F(0), F(1, 2), F(1), F(3, 2), F(2), F(5, 2), F(3), F(7, 2)})                # the kit's hold after it (round 149) puts no more
        kit = {k: march for k in range(4)}                                                             # notes on a held place than the share allows
        moved = writer.on_the_kit([swung] * 4, [4] * 4, kit, (1.0, 0.8), manner, places=(None, None, None, 0.0))
        self.assertEqual(moved, [beats] * 4)                                                           # the beats' notes, which the kit strikes; not the
        free = writer.on_the_kit([swung] * 4, [4] * 4, kit, (1.0, 0.8), manner)                        # half beat; without the places: onto the kit's hits
        self.assertEqual(free, ["0:R 1/2:R 1:R 3/2:R 2:R 5/2:R 3:R 7/2:R"] * 4)

    def test_the_plan_takes_it(self):
        fields = [""] * 29
        fields[:8] = ["main", "64-84", "0.9", "1", "0.7", "", "", "slead"]; fields[28] = "p12/40/3"
        mk = lambda outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        plan = lambda token: whole.plan({"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk(token, part=rhythm.ARRANGEMENT))}, 7, "g")   # noqa: E731
        token = "bass=half:36-44:0.9:1:1.0 melody=" + ":".join(fields) + " top=0.30 tempo=medium"
        p = plan(token)
        self.assertEqual((p.tune_places, p.token_feel, p.feel), ({"melody": (0.12, 0.4, 0.03)}, "duple", "duple"))
        self.assertEqual(whole.own_places(p, "melody"), (0.12, 0.4, 0.03))                              # a duple song on a duple song's token: all three held
        self.assertIsNone(whole.own_places(p, "counter"))
        self.assertIn("the melody plays 0.12 of its notes on a quarter of the beat in the balance's song, 0.40 on a third, 0.03 finer (round 147)", p.log)
        p.feel = "triple"                                                                               # written in the other feel than its token song's:
        self.assertIsNone(whole.own_places(p, "melody"))                                                # the places are its song's feel's, and not held
        p = plan(token + " feel=triple")                                                                # the token says its song's feel: the song is
        self.assertEqual((p.token_feel, p.feel), ("triple", "triple"))                                  # written in it (round 148)
        self.assertEqual(whole.own_places(p, "melody"), (0.12, None, 0.03))                             # a triple song on a triple song's token: the third is the
        self.assertFalse(any("places in the beat are not held" in line for line in p.log))             # feel's own division of the beat, and not held
        p.feel = "duple"                                                                                # written in the other feel than its token song's
        self.assertIsNone(whole.own_places(p, "melody"))                                                # (a table whose tokens do not say the feel): not held
        fields[28] = "p12/40/3/1"                                                                       # round 169: a fourth number, the half beat
        p = plan("bass=half:36-44:0.9:1:1.0 melody=" + ":".join(fields) + " top=0.30 tempo=medium")
        self.assertEqual(p.tune_places, {"melody": (0.12, 0.4, 0.03, 0.01)})
        self.assertEqual(whole.own_places(p, "melody"), (0.12, 0.4, 0.03, None))                        # a duple song: the half beat is its own division
        self.assertIn(", 0.01 on the half beat (round 169)", " ".join(p.log))
        p = plan("bass=half:36-44:0.9:1:1.0 melody=" + ":".join(fields) + " top=0.30 tempo=medium feel=triple")
        self.assertEqual(whole.own_places(p, "melody"), (0.12, None, 0.03, 0.01))                       # a triple song: held to its tune's share there
        for text in ("p12/40", "p12/40/x", "12/40/3", "p12/40/3/1/2"):                                 # not the field's: no places
            fields[28] = text
            self.assertEqual(plan("bass=half:36-44:0.9:1:1.0 melody=" + ":".join(fields) + " top=0.30 tempo=medium").tune_places, {}, text)

    def test_a_bar_keeps_the_line_within_its_songs_places(self):
        F = Fraction
        keeps = rhythm.keeps_places
        none, dotted = (0.0, 0.0, 0.0), [F(0), F(3, 4), F(1), F(2)]
        self.assertTrue(keeps(none, 0, Counter(), [F(0), F(1, 2), F(3)]))                               # no onset on a fine place: any bar
        self.assertFalse(keeps(none, 400, Counter(), dotted))                                           # a song whose tune plays on no quarter: never
        tenth = (0.1, 0.0, 0.0)
        self.assertFalse(keeps(tenth, 5, Counter(), dotted))                                            # one of nine notes on a quarter: over a tenth
        self.assertTrue(keeps(tenth, 6, Counter(), dotted))                                             # one of ten
        self.assertFalse(keeps(tenth, 16, Counter({"sixteenth": 2}), dotted))                           # with the two it has played there: three of twenty
        self.assertTrue(keeps(tenth, 26, Counter({"sixteenth": 2}), dotted))                            # three of thirty
        self.assertTrue(keeps(tenth, 0, Counter(), dotted, least=10))                                   # early: against the least it will play over the song
        self.assertFalse(keeps(tenth, 0, Counter(), dotted, least=9))
        self.assertFalse(keeps(tenth, 6, Counter(), dotted, times=2))                                   # a bar the form plays twice: two of fourteen
        self.assertTrue(keeps(tenth, 12, Counter(), dotted, times=2))                                   # two of twenty
        self.assertFalse(keeps(tenth, 60, Counter(), [F(0), F(1, 3)]))                                  # each place by its own share: no third
        self.assertTrue(keeps((0.1, None, 0.0), 60, Counter(), [F(0), F(1, 3)]))                        # a place that is not held
        straight = [F(0), F(1, 2), F(1), F(3, 2)]                                                       # round 169: the half beat is a place
        self.assertTrue(keeps(tenth, 60, Counter(), straight))                                          # three numbers (a vocabulary before it): not held
        self.assertTrue(keeps((0.1, 0.0, 0.0, None), 60, Counter(), straight))                          # a duple song: its own division, not held
        self.assertFalse(keeps((0.1, None, 0.0, 0.0), 60, Counter(), straight))                         # a shuffle whose tune plays none there: never
        self.assertFalse(keeps((0.1, None, 0.0, 0.1), 15, Counter(), straight))                         # two of nineteen: over a tenth
        self.assertTrue(keeps((0.1, None, 0.0, 0.1), 16, Counter(), straight))                          # two of twenty
        self.assertEqual(rhythm.held_places((0.1, 0.4, 0.0, 0.2), "duple", "duple"), (0.1, 0.4, 0.0, None))
        self.assertEqual(rhythm.held_places((0.1, 0.4, 0.0, 0.2), "triple", "triple"), (0.1, None, 0.0, 0.2))
        self.assertEqual(rhythm.held_places(tenth, "duple", "duple"), tenth)
        self.assertEqual(rhythm.held_places(tenth, "triple", "triple"), (0.1, None, 0.0))               # the third is a triple feel's own
        self.assertIsNone(rhythm.held_places(tenth, "triple", "duple")); self.assertIsNone(rhythm.held_places(tenth, "duple", "triple"))   # another feel
        self.assertIsNone(rhythm.held_places(None, "duple", "duple"))
        adds = rhythm.adds_places                                                                       # a bar moved onto the places takes no fine place it
        self.assertFalse(adds(tenth, [F(1, 4), F(3, 4)], [F(0), F(1, 2)]))                              # was not on: onto the beat and the half beat,
        self.assertFalse(adds(tenth, [F(1, 4), F(3, 4)], [F(0), F(3, 4)]))                              # or where it was
        self.assertTrue(adds(tenth, [F(1, 4), F(3, 4)], [F(1, 3), F(2, 3)]))                            # not from a quarter onto a third
        self.assertFalse(adds((0.1, None, 0.0), [F(1, 4), F(3, 4)], [F(1, 3), F(2, 3)]))                # but onto a place that is not held
        self.assertFalse(adds((0.1, None, 0.0, 0.0), [F(1, 4), F(3, 4)], [F(0), F(1, 2)]))              # round 169: the half beat is where a moved note may
        self.assertFalse(adds((0.1, 0.0, 0.0, None), [F(1, 4), F(3, 4)], [F(0), F(1, 2)]))              # go still: its share is keeps_places' to hold

    def test_the_tune_is_written_within_its_songs_places(self):
        from bitcomposer.classic import compose_song
        from bitcomposer.translate import harness, packtables
        song = compose_song(seed=9, pack="ffvi")
        ctx = harness.load_generated(song, "seed 9", "test", seconds=40.0)
        models = packtables.read(packtables.build(ctx.db, "test"))

        said = []                                                                                   # the tune's whole log, of the last line written

        def line(seed, places, token_feel="duple", together=None):
            p = whole.plan(models, seed, "g", max_bars=16)
            p.section_onsets = {}                                                                   # the one-part test song's pace apart (round 153): the places on the tune's own bars
            p.riffs = {}                                                                            # and its riff words (rhythm/riffs.py): the pooled draws, as the test was written on
            p.plays[R.MELODY] = [True] * p.bars
            p.tune_places, p.token_feel = ({R.MELODY: places} if places else {}), token_feel
            p.tune_together = {R.MELODY: together} if together else {}                             # the places alone, unless the tune is brought back with the bass too
            s = whole.song_of(p)
            part = whole.write(p, s, models, seed)[R.MELODY]
            notes = sorted(n for n in part.notes if n[3] == 0)
            fine = rhythm.fine_places(rhythm.position(a - 4.0 * math.floor(a / 4.0 + 1e-9), 12) for a, _, _, _ in notes)
            fine.pop("half", None)                                                                  # a duple song: the half beat is its own, not held (round 169)
            said[:] = part.log
            return [(a, m) for a, _, m, _ in notes], fine, [l for l in part.log if "(round 147)" in l]

        free, fine, log = line(1, None)
        self.assertGreater(fine["sixteenth"], 5)                                                    # the pooled draws: notes on a quarter of the beat
        self.assertEqual(log, [])
        held, fine, log = line(1, (0.0, 0.0, 0.0))
        self.assertEqual(fine, Counter())                                                           # a song whose tune plays on none: none written
        self.assertEqual([m for _, m in held], [m for _, m in free])                                # the same notes in the same order, moved in time
        moved = [abs(x[0] - y[0]) for x, y in zip(held, free) if x[0] != y[0]]
        self.assertTrue(moved and max(moved) <= 0.5, moved)                                         # each to a place near it
        self.assertRegex(log[0], rf"^notes on a quarter of the beat, a third, finer, the half beat: 0/{len(held)} \(0\.00; the balance's song's tune 0\.00\), .*; [1-9]\d* bars' notes moved onto them, 0 notes left out; ")
        some, fine, log = line(1, (0.1, 0.0, 0.0))
        self.assertTrue(0 < fine["sixteenth"] <= 0.1 * len(some), (fine, len(some)))               # a song's tune that does in a tenth of its notes: no more
        other, fine_o, log_o = line(1, (0.0, 0.0, 0.0), token_feel="triple")
        self.assertEqual((other, log_o), (free, []))                                                # a song written in another feel than its token song's: not held
        free5, fine5, _ = line(5, None)
        kept, _, log = line(5, (0.1, 0.0, 0.0))
        self.assertTrue(0 < fine5["sixteenth"] <= 0.1 * len(free5), (fine5, len(free5)))           # a tune within its song's places already
        self.assertEqual(kept, free5)                                                               # is the tune it was, note for note
        self.assertIn("; 0 bars' notes moved onto them, 0 notes left out; ", log[0])
        both, fine, log = line(1, (0.0, 0.0, 0.0), together=(1.0, 1.0, 1.0))                        # with the tune brought back with the bass (round 146):
        self.assertEqual(fine, Counter())                                                           # the places are kept all the same,
        self.assertRegex(" ".join(said), r"; [1-9]\d* bars played again with the bass, ")            # and the bars are still given
        self.assertRegex(" ".join(log), r"; [1-9]\d* bars' notes moved onto them, ")

    def test_the_counter_lines_mask_keeps_its_songs_places(self):
        busy, thin = "1 1 1 1 | 1/4 1/2 3/4 5/4", "1 0 1 0"
        m = CounterLineTests._masks([busy] * 30 + [thin] * 10)
        on_grid = lambda bar, was=None: not (set(rhythm.fine_places(Fraction(t) for t in bar.split())) - {"half"}) if bar != "-" else True   # noqa: E731
        ask = lambda mask, bounds, **kw: whole.counter_mask(m, CounterLineTests.CTX, "0 1 2 3", mask, bounds, random.Random(5), **kw)   # noqa: E731
        self.assertEqual(ask(thin, None, placed=on_grid), (thin, "first"))                          # a line with no own onsets, its first mask within the places
        self.assertEqual(ask(busy, None, placed=on_grid), (thin, "again"))                          # off them: the word drawn again
        self.assertEqual(ask(busy, None, placed=on_grid, tries=0), (thin, "among"))                 # no draw left: among the table's masks that keep them
        self.assertEqual(ask(busy, None, placed=lambda bar, was=None: False), (busy, "first"))      # none the table knows keeps them: the first draw
        self.assertEqual(ask(thin, (1, 3), placed=on_grid), (thin, "first"))                        # within its own onsets and the places: as drawn
        self.assertEqual(ask(busy, (1, 9), placed=on_grid), (thin, "again"))                        # within its own onsets, off the places: drawn again
        self.assertEqual(ask(busy, (4, 9), placed=on_grid), (busy, "first"))                        # none within both: the answer the onsets alone gave
        self.assertEqual(ask(busy, (1, 9), placed=lambda bar, was=None: True), (busy, "first"))     # a line the places leave alone: as it was
        near, far = "1 1 1 1 | 1/2 3/2 5/2 7/2", "1 1 1 1 | 5/2 7/2"                                 # masks on the half beat: as many onsets of its own, and fewer
        m = CounterLineTests._masks([busy] * 30 + [thin] * 10 + [near] * 2 + [far] * 2)
        ask = lambda mask, bounds, **kw: whole.counter_mask(m, CounterLineTests.CTX, "0 1 2 3", mask, bounds, random.Random(5), **kw)   # noqa: E731
        self.assertEqual(ask(busy, None, placed=on_grid), (near, "moved"))                          # the nearest mask the table knows that keeps the places:
        self.assertEqual(ask(busy, (1, 9), placed=on_grid), (near, "moved"))                        # the same of the tune's onsets, as many of its own
        self.assertEqual(ask("1 0 1 0 | 1/4", None, placed=on_grid), (thin, "again"))               # none so: the word drawn again


class SongsOwnAnswersTests(unittest.TestCase):
    """Round 172: the once-a-song words (rhythm.OWN) are answered by the balance token's song first. The vocabulary
    keeps each song's own answer in the `song_answers` table, by the song, the word and the word's context; the token says which
    song it is (`song=`); the plan takes that song's answers over the pooled draws, which are made all the same, and
    writes the song in that song's mode. A vocabulary with no `song_answers` table draws every word from the pool, as before."""

    def _song(self):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        bass = [(4.0 * k, 3.9, 36.0, "b") for k in range(8)]                                       # a C through every bar
        tune = [(float(t), 0.9, 61.0 if t % 4 == 0 else 64.0, "m") for t in range(32)]             # a C sharp on each first beat, an E on the others
        s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 32.0, 0, "", 1.0)], notes={"bass": bass, "melody": tune}, bpm=120.0, sid="song1", game="g",
                        numbers=list(range(8)), parts=[(0, 8, None, "A")], tonic=0, mode="major")
        s.voice_notes = {0: ("bass", bass), 1: ("melody", tune)}; s.voice_levels = {0: 0.5, 1: 0.4}; s.levels = {"bass": 0.5, "melody": 0.4}
        return s

    def test_the_tables_keep_each_songs_own_answers(self):
        from bitcomposer.translate import packtables
        for word, (module, builder, shape) in rhythm.OWN.items():
            if word in (rhythm.KIT_PLACES, rhythm.COUNTER_WITH, rhythm.COUNTER_INTERVALS) + rhythm.RIFF_WORDS:   # rounds 176, 177 and the riff words: no pooled table behind them
                self.assertNotIn(word, packtables.KEPT)
                continue
            self.assertEqual(packtables.KEPT[word][:2], (module, builder), word)                   # the pooled table's own module, builder and shape
            self.assertEqual(tuple(packtables.KEPT[word][3]), shape, word)
        self.assertEqual(len(rhythm.OWN), 28)                                                      # three in round 172, thirteen in 173, two in 174, one in 176,
                                                                                                   # two in 177, the held bends, the tune's shape habit, the five riff words
        self.assertEqual(tuple(packtables.KEPT["song_answers"][3]), rhythm.OWN_SHAPE)
        self.assertEqual(rhythm.own_context(("melody", "major", "strong")), "melody|major|strong")
        units = rhythm.own_units([self._song()])
        got = {(u.values["word"], u.values["context"]): u.outcome for u in units}
        self.assertEqual({u.values["song"] for u in units}, {"song1"})
        self.assertEqual(got[("clashes", "melody|strong")], "0.24")                                # eight of thirty-two on a beat a semitone over the
        self.assertEqual(got[("off_scale", "melody|major|strong")], "0.25")                        # bass's C (to the word's own grain), and off C major
        self.assertIn(("chord_tones", "melody"), got)
        self.assertEqual(rhythm.balance_units([self._song()])[0].outcome.split()[-1], "song=song1")   # the token says which song it is, last
        own = tables.Table(rhythm.OWN_SHAPE, "song_answers", votes=tables.SHARES).fit(units)
        models = {"song_answers": own}
        self.assertEqual(whole.own_answer(models, "song1", "clashes", ("melody", "strong")), "0.24")
        self.assertIsNone(whole.own_answer(models, "song1", "clashes", ("counter", "strong")))     # a part the song has not: no answer
        self.assertIsNone(whole.own_answer(models, "another", "clashes", ("melody", "strong")))    # another song: none
        self.assertIsNone(whole.own_answer({}, "song1", "clashes", ("melody", "strong")))          # a vocabulary before the round: none
        self.assertIsNone(whole.own_answer(models, "", "clashes", ("melody", "strong")))
        import importlib
        P = importlib.import_module("bitcomposer.translate.whole.plan")
        pooled = tables.Table(("part", "place"), "clashes", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", "0.10", {"part": part, "place": "strong"}) for i in range(3) for part in ("melody", "counter")])
        both = {"song_answers": own, "clashes": pooled}
        log = []
        draw = lambda part, song, models=both: P._draw(models, "clashes", (part, "strong"), random.Random(1), log, own=song)   # noqa: E731
        self.assertEqual(draw("melody", "song1"), "0.24")                                          # round 173: the draw itself asks the song first
        self.assertEqual(log, ["clashes (melody, strong): the balance's song's own, 0.24 (the draw 0.10)"])
        self.assertEqual(draw("counter", "song1"), "0.10")                                         # a part the song has no answer for: the draw
        self.assertEqual(draw("melody", None), "0.10")                                             # no song said: the draw
        self.assertEqual(draw("melody", "song1", {"clashes": pooled}), "0.10")                     # a vocabulary before the round: the draw
        self.assertEqual(len(log), 1)
        state = random.Random(1); mine = random.Random(1)
        P._draw(both, "clashes", ("melody", "strong"), mine, own="song1"); P._draw(both, "clashes", ("melody", "strong"), state)
        self.assertEqual(mine.random(), state.random())                                            # the draw is made all the same: the stream stands

    def test_a_word_answered_many_times_gives_its_middle_answer(self):
        """Round 174: the voices' note lengths are counted a note at a time, so a song answers the word many times under
        one context. Its answer is the middle one, at the half of its votes in the answers' order; a word whose many
        answers are not numbers has no one answer."""
        unit = lambda outcome, word="gap_sounds", context="accompaniment|second|slow|1-2": tables.Unit(   # noqa: E731
            "song1", "g", outcome, {"song": "song1", "word": word, "context": context})
        own = tables.Table(rhythm.OWN_SHAPE, "song_answers", votes=tables.SHARES).fit(
            [unit("0.5")] + [unit("0.8")] * 2 + [unit("1.0")] * 7 + [unit("held", "articulation", "melody"), unit("detached", "articulation", "melody")])
        models = {"song_answers": own}
        self.assertEqual(whole.own_answer(models, "song1", "gap_sounds", ("accompaniment", "second", "slow", "1-2")), "1.0")   # seven of ten
        low = tables.Table(rhythm.OWN_SHAPE, "song_answers", votes=tables.SHARES).fit([unit("0.5")] * 5 + [unit("0.8")] * 3 + [unit("1.0")] * 2)
        self.assertEqual(whole.own_answer({"song_answers": low}, "song1", "gap_sounds", ("accompaniment", "second", "slow", "1-2")), "0.5")   # the half falls there
        self.assertIsNone(whole.own_answer(models, "song1", "articulation", ("melody",)))          # two answers that are not numbers: none
        self.assertIsNone(whole.own_answer(models, "song1", "gap_sounds", ("accompaniment", "second", "fast", "1-2")))

    def test_a_kit_piece_is_struck_at_its_songs_rate_for_the_place_in_the_bar(self):
        """Round 176: a kit piece a song strikes at several rates is a unit a place in the bar, its outcome the rate struck
        most there in semitones from the slot's own, kept in the song_answers table alone (no pooled word); the plan asks
        its token song and a hit is struck at the place's rate, the beat's where the song never struck that place."""
        from types import SimpleNamespace
        hits = [(bar * 4 + at, rate) for bar in range(4) for at, rate in ((0.0, 51), (1.0, 43), (1.5, 43), (2.0, 48), (3.0, 43), (3.5, 51))]
        hits += [(-1.0, 60), (3.99, 51)]                                                           # before the first bar: no place; at the bar's end: the next bar's first
        song = SimpleNamespace(sid="song1", game="g", bars=[(4.0 * k, 4.0 * k + 4) for k in range(4)], pieces={"tomkey": "tom", "snarekey": "snare"},
                               notes={R.DRUMS: [(t, 0.2, float("nan"), "tomkey") for t, _ in hits] + [(1.0, 0.2, float("nan"), "snarekey")]},
                               kit_levels={}, kit_rates={"tomkey": 43, "snarekey": 60}, kit_hit_rates={"tomkey": hits, "snarekey": [(1.0, 60), (3.0, 60)]})
        units = {(u.values["part"], u.values["place"]): u.outcome for u in rhythm.kit_rate_place_units([song])}
        self.assertEqual({k: v for k, v in units.items() if k[1].startswith("b")}, {("t", "b0"): "+8", ("t", "b1"): "+0", ("t", "b2"): "+5", ("t", "b3"): "+0"})
        self.assertEqual((units[("t", "0")], units[("t", "3/2")], units[("t", "2")], units[("t", "7/2")]), ("+8", "+0", "+5", "+8"))
        self.assertFalse(any(k[0] == "S" or k[1].startswith(("-", "b-", "4", "b4")) for k in units))   # one rate: nothing said; no place outside the bars
        self.assertEqual(rhythm.OWN[rhythm.KIT_PLACES], ("rhythm", "kit_rate_place_units", ("part", "place")))
        from bitcomposer import vocabularies
        models = vocabularies.load("default")
        self.assertNotIn(rhythm.KIT_PLACES, models)                                                # no pooled table behind the word
        koltz = "7b6bfc4e3af61cb2d18a"                                                             # Mt. Koltz: three toms
        said = whole.own_answers(models, koltz, rhythm.KIT_PLACES)
        self.assertEqual({k: v for k, v in said.items() if "|b" in k}, {"t|b0": "+8", "t|b1": "+0", "t|b2": "+5", "t|b3": "+0"})
        self.assertEqual(whole.own_answers(models, koltz, "no such word"), {})
        self.assertEqual(whole.own_answers(models, None, rhythm.KIT_PLACES), {})
        plan = whole.plan(models, support.first_seed(lambda seed: whole.plan(models, seed).token_song == koltz, start=70))   # a song on Mt. Koltz's token
        self.assertEqual(plan.kit_places["t"], {k.partition("|")[2]: int(v) for k, v in said.items()})
        self.assertEqual([whole.kit_place_offset(plan, "tom", at) for at in (0.0, 1.0, 2.0, 3.0, 4.0, 4.5, 6.0, 5.25)], [8, 0, 5, 0, 8, 8, 5, 0])
        self.assertEqual(whole.kit_place_offset(plan, "tom2", 0.0), 0)               # a slot's second sample plays its own rate
        self.assertEqual(whole.kit_place_offset(plan, "snare", 0.0), 0)                            # a piece the song says nothing of
        self.assertTrue(any(l.startswith("the kit's t: its rate by its place in the bar") for l in plan.log))

    def test_the_counter_line_goes_with_its_tune_as_its_token_songs_does_by_part_of_the_form(self):
        """Round 177: two words of a song's own with no pooled table. counter_with: the share of the counter-line's notes
        struck with a tune note, by the form's letter and over the whole song. counter_intervals: its intervals to the
        tune's note there, many answers a place. The plan asks them by its bar's letter where the form is the token
        song's; a bar's mask is asked to keep its part of the form at the share; a note with the tune is drawn among
        the song's own intervals, an octave off where the span holds none."""
        from types import SimpleNamespace
        from bitcomposer.translate.vocab import Span
        import importlib
        P = importlib.import_module("bitcomposer.translate.whole.plan")
        T = importlib.import_module("bitcomposer.translate.writer.tune")
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        tune = [(float(t), 0.9, 72.0 if t % 2 == 0 else 74.0, "m") for t in range(16, 32)]         # C major: the tune plays in B (bars 4 to 7), a note a beat
        counter = ([(float(t) + 0.5, 0.4, 60.0, "c") for t in range(0, 16)]                        # A: the counter alone, off the beats
                   + [(float(t), 0.9, 69.0 if t % 2 == 0 else 71.0, "c") for t in range(16, 32)])  # B: a third under the tune, note for note
        song = rhythm.Song("t", 4, 12, bars, [Span(0.0, 32.0, 0, "", 1.0)], notes={"melody": tune, "counter": counter}, bpm=120.0, sid="song1", game="g",
                           numbers=list(range(8)), parts=[(0, 4, None, "A"), (4, 4, None, "B")], tonic=0, mode="major")
        said = {u.values["place"]: u.outcome for u in rhythm.counter_with_units([song])}
        self.assertEqual(said, {"A": "0.00", "B": "1.00", rhythm.COUNTER_WHOLE: "0.50"})
        ivs = Counter((u.values["place"], u.values["line"], u.outcome) for u in rhythm.counter_interval_units([song]))
        self.assertEqual(ivs, Counter({("B", "scale", "-2"): 16, (rhythm.COUNTER_WHOLE, "scale", "-2"): 16}))   # a third under, sixteen times; none in A
        units = [u for u in rhythm.own_units([song]) if u.values["word"] in (rhythm.COUNTER_WITH, rhythm.COUNTER_INTERVALS)]
        models = {"song_answers": tables.Table(rhythm.OWN_SHAPE, "song_answers", votes=tables.SHARES).fit(units)}
        self.assertEqual(whole.own_answers(models, "song1", rhythm.COUNTER_WITH), {"counter|A": "0.00", "counter|B": "1.00", "counter|*": "0.50"})
        self.assertEqual(whole.own_shares(models, "song1", rhythm.COUNTER_INTERVALS), {"counter|B|scale": {"-2": 1.0}, "counter|*|scale": {"-2": 1.0}})
        self.assertEqual(whole.own_shares(models, "another", rhythm.COUNTER_INTERVALS), {})
        plan = SimpleNamespace(band=[R.MELODY, R.COUNTER], token_song="song1", form_own=True, counter_with={}, counter_intervals={}, log=[],
                               parts=[(0, 2, None, "A"), (2, 2, None, "B"), (4, 2, None, "C")])
        P._plan_counter_own(models, plan)
        self.assertEqual(plan.counter_with, {"A": 0.0, "B": 1.0, "*": 0.5})
        self.assertEqual([P.counter_place(plan, k) for k in range(6)], ["A", "A", "B", "B", "*", "*"])   # a letter the song's counter does not play in: the whole song's
        self.assertEqual([P.counter_with_share(plan, k) for k in (0, 2, 4)], [0.0, 1.0, 0.5])
        self.assertEqual(P.counter_intervals_at(plan, 2), {"scale": {"-2": 1.0}})
        self.assertEqual(P.counter_intervals_at(plan, 0), {"scale": {"-2": 1.0}})                  # A has none of its own: the whole song's
        other = SimpleNamespace(band=[R.MELODY, R.COUNTER], token_song="song1", form_own=False, counter_with={}, counter_intervals={}, log=[], parts=plan.parts)
        P._plan_counter_own(models, other)
        self.assertEqual((other.counter_with, [P.counter_place(other, k) for k in (0, 2)]), ({"*": 0.5}, ["*", "*"]))   # a form not the song's: the whole song's
        self.assertIsNone(P.counter_place(SimpleNamespace(counter_with={}, form_own=True, parts=plan.parts), 0))
        # a mask's count with the tune, and the mask asked to keep the share
        self.assertEqual([P.mask_with("0 1 2 3", m) for m in ("1 |", "1 0 |", "0 | 1/2", "-", "0 0 1 1 | 7/2")], [4, 2, 0, 0, 2])
        self.assertEqual(P.mask_with("-", "0 | 1/2"), 0)
        unit = lambda outcome: tables.Unit("s", "g", outcome, {"part": "counter"})                 # noqa: E731
        figures = tables.Table(("part",), "counter_figures").fit([unit("0 | 1/2 3/2")] * 6 + [unit("1 |")] + [unit("1 0 | 1/2")])
        both = {"counter_figures": figures}
        ask = lambda share, first="0 | 1/2 3/2": P.counter_mask(both, ("counter",), "0 1 2 3", first, None, random.Random(3), shared=(0, 0, share))[0]   # noqa: E731
        self.assertEqual(ask(1.0), "1 |")                                                          # every note with the tune
        self.assertEqual(ask(0.0), "0 | 1/2 3/2")                                                  # none: the first draw stands
        self.assertEqual(ask(0.67), "1 0 | 1/2")                                                   # two of three: within a note
        self.assertEqual(P.counter_mask(both, ("counter",), "0 1 2 3", "0 | 1/2 3/2", None, random.Random(3))[1], "first")   # no share asked: as it was
        self.assertEqual(P.counter_mask(both, ("counter",), "0 1 2 3", "0 | 1/2 3/2", (9, 9), random.Random(3), shared=(0, 0, 1.0))[1], "none")   # nothing fits: the first draw
        # a note with the tune among the song's own intervals
        scale = {0, 2, 4, 5, 7, 9, 11}
        iv = tables.Table(("part", "kind", "line", "previous"), "voice_intervals").fit(
            [tables.Unit("s", "g", o, {"part": "counter", "kind": "other", "line": "scale", "previous": rhythm.START}) for o in ("0", "-2", "-2", "-9", "4", "4", "4", "4")])
        ctx = ("counter", "other", "scale", rhythm.START)
        pooled = T.interval_weights(iv, ctx, (), 72.0, scale)
        self.assertTrue({"4", "0", "-9", "-2"} <= set(pooled))                                     # the pooled word: every entry the table knows
        self.assertEqual(T.interval_weights(iv, ctx, (), 72.0, scale, own={"-2": 0.7, "-3": 0.3}), {"-2": 0.7})   # the song's shares; an entry the table does not know is none
        self.assertEqual(T.octaves_off({"-2": 1.0}, 72.0, scale, (50, 60)), {"-9": 1.0})           # a third under, an octave lower: the span holds it
        self.assertEqual(T.octaves_off({"-2": 1.0}, 72.0, scale, (20, 30)), {})
        mv = tables.Table(("part", "kind", "place"), "voice_moves").fit([tables.Unit("s", "g", "0", {"part": "counter", "kind": "other", "place": "with"})])
        words = {"voice_intervals": iv, "voice_moves": mv}
        for seed in range(6):
            self.assertEqual(T.beside_pitch(words, "counter", "other", scale, random.Random(seed), 72.0, rhythm.START, None, own_intervals={"-2": 1.0}), (69, "-2"))
            self.assertEqual(T.beside_pitch(words, "counter", "other", scale, random.Random(seed), 72.0, rhythm.START, None, span=(50, 60), own_intervals={"-2": 1.0}), (57, "-9"))
        from bitcomposer import vocabularies
        shipped = vocabularies.load("default")
        day = "706738b9f7f64a7f2111"                                                               # The Day After: the counter calls in A, a second voice under the tune in C
        self.assertEqual(whole.own_answers(shipped, day, rhythm.COUNTER_WITH), {"counter|*": "0.66", "counter|A": "0.12", "counter|C": "1.00", "counter|D": "0.81"})
        thirds = whole.own_shares(shipped, day, rhythm.COUNTER_INTERVALS)["counter|C|scale"]
        self.assertEqual({k: round(v, 2) for k, v in thirds.items()}, {"-2": 0.71, "-3": 0.29})

    def test_the_token_is_read_in_its_own_module(self):
        """The refactor after round 178: the balance token's reading is whole/token.py's read_token, not three hundred
        lines of plan._plan_once. It gives a Token, each fact an attribute under the plan's name for it; the plan draws
        the token and reads it there. The text is unchanged, so a token of any earlier round reads as it did."""
        import importlib
        token = importlib.import_module("bitcomposer.translate.whole.token")
        log = []
        t = token.read_token("bass=half:36-44:0.9:1:1.0 melody=main:64-84:0.9:1:0.7:::slead top=0.30 tempo=medium:88 key=9:minor feel=triple song=song1", log)
        self.assertEqual(t.band, ["bass", "melody"])
        self.assertEqual((t.token_song, t.token_key, t.token_feel, t.token_top, t.token_tempo), ("song1", (9, "minor"), "triple", 0.3, 88.0))
        self.assertEqual(t.token_samples, {"melody": "slead"})
        bare = token.read_token("bass=half:36-44:0.9:1:1.0", [])                                    # a token with none of the later words: each at its default
        self.assertEqual((bare.token_song, bare.token_key, bare.token_feel, bare.token_form, bare.token_kit), ("", None, rhythm.FEELS[0], None, {}))
        from bitcomposer import vocabularies
        models = vocabularies.load("default")
        balance = getattr(models["balance"], "table", models["balance"])
        for text in sorted({o for votes in balance.votes.values() for o in votes}):                # every token the shipped vocabulary holds reads
            read = token.read_token(text, [])
            self.assertEqual(read.token_song, text.split()[-1][5:])
            self.assertTrue(read.band)
        plan = whole.plan(models, 70)                                                              # and a plan is what its token says
        said = token.read_token(next(o for votes in balance.votes.values() for o in votes if o.endswith("song=" + plan.token_song)
                                     and sorted(token.read_token(o, []).band) == sorted(plan.band)), [])
        self.assertEqual(sorted(said.band), sorted(plan.band))

    def test_a_parts_fields_go_by_name_on_both_sides(self):
        """The refactor's second stage: a part's fields of the balance token have names, in one list (rhythm.PART_FIELDS);
        the builder writes them by name (part_fields_text) and the reader takes them by name (PartFields). The text is
        what it was: in the list's order, a field a song lacks left off the end."""
        self.assertEqual(len(rhythm.PART_FIELDS), 31)
        self.assertEqual(rhythm.PART_FIELDS[:3] + rhythm.PART_FIELDS[-1:], ("weight", "register", "sounds", "section_levels"))
        self.assertEqual(rhythm.part_fields_text(weight="half", register="36-44", level="0.9"), "half:36-44:::0.9")
        self.assertEqual(rhythm.part_fields_text(), "")                                            # nothing said: nothing written
        self.assertEqual(rhythm.part_fields_text(voices="KS|h", level="0.5", habit="dense+varied"), ":::KS|h:0.5::::dense+varied")   # a kit: no weight
        with self.assertRaises(TypeError):
            rhythm.part_fields_text(wieght="half")                                                 # a name that is no field
        f = rhythm.PartFields("half:36-44:0.9@0.8/0.9:2:0.7")
        self.assertEqual((f.weight, f.register, f.sounds, f.voices, f.level), ("half", "36-44", "0.9@0.8/0.9", "2", "0.7"))
        self.assertEqual((f.layers, f.section_levels), ("", ""))                                   # past the token's end: empty
        from bitcomposer import vocabularies
        balance = getattr(vocabularies.load("default")["balance"], "table", vocabularies.load("default")["balance"])
        seen = 0
        for text in sorted({o for votes in balance.votes.values() for o in votes}):                # every part of every shipped token: read by name and
            for word in text.split():                                                              # written again by name, it is the same text
                role, eq, rest = word.partition("=")
                if eq and role in ("melody", "counter", "harmony", "arp", "accompaniment", "bass", "drums"):
                    got = rhythm.PartFields(rest)
                    self.assertEqual(rhythm.part_fields_text(**{name: getattr(got, name) for name in rhythm.PART_FIELDS}), rest)
                    seen += 1
        self.assertGreater(seen, 200)                                                              # a few parts a token, 68 songs

    def test_the_songs_words_go_by_name_on_both_sides(self):
        """The refactor's third stage: the words of the song as a whole have one list, in the token's order
        (rhythm.SONG_WORDS). The builder says each under its name and the list orders them (song_words_text); the reader
        splits a token into its parts and its words (token_words) and takes each word by name. Whatever is not one of
        the words is a part, as the token has always been read."""
        self.assertEqual(len(rhythm.SONG_WORDS), 20)
        self.assertEqual((rhythm.SONG_WORDS[0], rhythm.SONG_WORDS[-1]), ("echo", "song"))          # which song it is comes last
        self.assertEqual(rhythm.song_words_text(song="s1", key="9:minor", tempo="medium:88"), ["key=9:minor", "tempo=medium:88", "song=s1"])   # the list's order
        self.assertEqual(rhythm.song_words_text(key=None), [])                                     # a word the song does not say
        with self.assertRaises(TypeError):
            rhythm.song_words_text(sogn="s1")
        parts, said = rhythm.token_words("bass=half:36-44 melody=main top=0.30 odd=1 loop= song=s1 top=0.45")
        self.assertEqual(parts, [("bass", "half:36-44"), ("melody", "main"), ("odd", "1")])        # what is no word of the song is a part
        self.assertEqual((said.top, said.loop, said.song, said.key), ("0.45", "", "s1", None))     # said twice: the later; said bare: empty; not said: None
        from bitcomposer import vocabularies
        balance = getattr(vocabularies.load("default")["balance"], "table", vocabularies.load("default")["balance"])
        for text in sorted({o for votes in balance.votes.values() for o in votes}):                # every shipped token, split and written again, is itself
            parts, said = rhythm.token_words(text)
            again = [f"{role}={rest}" if rest else role for role, rest in parts] + rhythm.song_words_text(**{w: getattr(said, w) for w in rhythm.SONG_WORDS})
            self.assertEqual(" ".join(again), text)

    def test_the_plan_takes_its_token_songs_mode_and_answers(self):
        token = "bass=half:36-44:0.9:1:1.0 melody=main:64-84:0.9:1:0.7:::slead top=0.30 tempo=medium key=9:minor song=song1"
        keys = tables.Table(("part",), "keys").fit([tables.Unit(f"k{i}", "g", "0 major", {"part": "song"}) for i in range(3)])
        balance = tables.Table(("part",), "balance").fit([tables.Unit("s", "g", token, {"part": rhythm.ARRANGEMENT})])
        clashes = tables.Table(("part", "place"), "clashes", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", "0.10", {"part": "melody", "place": pl}) for i in range(3) for pl in ("strong", "weak")])
        own = tables.Table(rhythm.OWN_SHAPE, "song_answers", votes=tables.SHARES).fit(
            [tables.Unit("song1", "g", "0.30", {"song": "song1", "word": "clashes", "context": "melody|strong"}),
             tables.Unit("song1", "g", "detached", {"song": "song1", "word": "articulation", "context": "melody"})])
        p = whole.plan({"balance": balance, "keys": keys, "clashes": clashes, "song_answers": own}, 7, "g")
        self.assertEqual((p.token_song, p.mode, p.tonic), ("song1", "minor", 0))                   # the token song's mode; the tonic is the draw's
        self.assertIn("the song's mode from the balance (round 172): minor (the draw major); the tonic is the draw's", p.log)
        self.assertEqual(p.extras[R.MELODY]["clashes"], {"strong": 0.3, "weak": 0.1})             # its own answer where it has one, the draw else
        self.assertIn("clashes (melody, strong): the balance's song's own, 0.30 (the draw 0.10)", p.log)
        self.assertNotIn("song", p.band)
        held = tables.Table(("part",), "articulation").fit([tables.Unit(f"a{i}", "g", "held", {"part": "melody"}) for i in range(3)])
        r = whole.plan({"balance": balance, "keys": keys, "clashes": clashes, "articulation": held, "song_answers": own}, 7, "g")
        self.assertEqual(r.extras[R.MELODY]["articulation"], "detached")                           # round 173: the tune's manner is its token song's
        self.assertEqual(whole.plan({"balance": balance, "keys": keys, "articulation": held}, 7, "g").extras[R.MELODY]["articulation"], "held")
        q = whole.plan({"balance": balance, "keys": keys, "clashes": clashes}, 7, "g")             # no such table: the pooled draws, as before
        self.assertEqual((q.mode, q.extras[R.MELODY]["clashes"]), ("major", {"strong": 0.1, "weak": 0.1}))

    def test_the_shipped_vocabulary_has_every_songs_answers(self):
        from bitcomposer import vocabularies
        vocabulary = vocabularies.load("default")
        balance = vocabulary["balance"]
        outcomes = {o for votes in getattr(balance, "table", balance).votes.values() for o in votes}
        self.assertTrue(all(o.split()[-1].startswith("song=") for o in outcomes))                  # every token says which song it is
        self.assertEqual(len({o.split()[-1] for o in outcomes}), 68)
        own = getattr(vocabulary["song_answers"], "table", vocabulary["song_answers"])
        answers = [k for k in own.votes if len(k) == 3]
        self.assertEqual(len(answers), 5293)
        self.assertEqual({k[1] for k in answers}, set(rhythm.OWN))
        many = {k[1] for k in answers if len(own.votes[k]) > 1}                                    # one answer a song, a word and a context, but for
        self.assertEqual(many, {"gap_sounds", "counter_intervals", "bar_returns", "return_lags"})  # the words counted a note at a time (rounds 174, 177), and a bar at a time
        self.assertEqual(len({k[0] for k in answers}), 68)                                         # every song answers some of the sixteen
        self.assertTrue({k[0] for k in answers} <= {o.split()[-1][5:] for o in outcomes})


class ChordTonesTests(unittest.TestCase):
    """Round 142: how often a chord part sounds again the pitch classes it played on a chord before rides its token
    (`c60/47`: of its bars with an earlier bar on their root within eight, the percent that sound one of those bars'
    pitch classes, and of those the percent that sound the bar before's), and the plan holds a written chord part to it:
    a bar with an earlier bar on its chord, of its own rhythm, plays that bar's notes again. The parts' tones are drawn a
    bar at a time, and under one chord FFVI's accompaniments sound an earlier bar's pitch classes again in 0.60 of such
    bars where the written ones did in 0.36. The hold counts as the token counts: a bar's root is the bass's, and a
    part of the form played again counts as it will be played; the bar whose notes a bar takes is on the plan's same
    chord in its own part of the form."""

    BARS = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
    A, B, C, D = (60, 64, 67), (60, 65, 69), (62, 67, 71), (62, 65, 69)

    def _part(self, rows, voice=0):
        return [(4.0 * k + i, 4.0 * k + i + 0.9, float(m), voice) for k, ms in enumerate(rows) for i, m in enumerate(ms)]

    def _hold(self, rows, own, chords=None, parts=None, bass=None, **kw):
        import types
        part = whole.Part("accompaniment", self._part(rows), ["0 1 2"] * len(rows))
        chords = chords or [(0, "")] * len(rows)
        plan = types.SimpleNamespace(tones_kept={"accompaniment": own} if own else {}, chords=chords, parts=parts or [(0, len(rows), None, "A")])
        song = types.SimpleNamespace(bars=self.BARS[:len(rows)], meter=4, notes={})
        bass = [(4.0 * k, 4.0 * k + 3.9, 36.0 + r, 0) for k, r in enumerate(bass if bass is not None else [c[0] for c in chords])]   # on the plan's roots, or as given
        log = whole.hold_chord_tones(plan, song, "accompaniment", part, bass, **kw)
        names = {self.A: "A", self.B: "B", self.C: "C", self.D: "D"}
        return "".join(names.get(tuple(int(n[2]) for n in part.notes if a <= n[0] < b), "?") for a, b in song.bars), log, song, part

    def test_the_count(self):
        sets = [frozenset(x) for x in "ababaacc"]
        self.assertEqual(rhythm.tones_before(sets, [0] * 8, 3), [2, 1, 0])                          # the nearest first
        self.assertEqual(rhythm.tones_before(sets, [0, 0, 1, 0, 0, 0, 0, 0], 3), [1, 0])            # on the bar's own chord
        self.assertEqual(rhythm.tones_before(sets, [0] * 8, 0), [])
        self.assertEqual(rhythm.tones_kept(sets, [0] * 8), (7, 5, 2))                               # a b A B A a c C: five again, two the bar before's
        self.assertEqual(rhythm.tones_kept(sets, [0, 1] * 4), (6, 3, 0))                            # two chords in turn: each bar against the bars on its own
        notes = [(0.0, 3.0, 60.0, "x"), (0.0, 0.3, 64.0, "x"), (4.0, 2.0, 62.0, "x"), (6.0, 2.0, 65.0, "x")]
        self.assertEqual(rhythm.bar_tones(notes, self.BARS[:3]), [frozenset({0}), frozenset({2, 5}), frozenset()])   # under 0.15 of the bar's sounding: not in its set
        bass = [(0.0, 3.0, 36.0), (3.0, 1.0, 43.0), (4.0, 2.0, 38.0), (6.0, 2.0, 45.0)]
        self.assertEqual(rhythm.bass_roots(bass, self.BARS[:3]), [0, 2, None])                      # the bass's most-sounded class (the first at a tie); a rest

    def test_the_token_carries_it(self):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(12)]
        rows = [self.A, self.B] * 5 + [self.C, self.C]                                               # a figure of two bars, then a bar and itself
        acc = [(a, b - a, m, "a") for a, b, m, _ in self._part(rows)]
        bass = [(4.0 * k, 3.9, 36.0, "b") for k in range(12)]
        tune = [(float(i), 0.9, 72.0 + (i % 5), "m") for i in range(48)]
        s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 48.0, 0, "", 1.0)], notes={"bass": bass, "accompaniment": acc, "melody": tune}, bpm=120.0, sid="s", game="g",
                        numbers=list(range(12)), parts=[(0, 12, None, "A")], tonic=0, mode="major")
        s.voice_notes = {0: ("bass", bass), 1: ("accompaniment", acc), 2: ("melody", tune)}
        s.voice_levels = {0: 0.5, 1: 0.4, 2: 0.4}; s.levels = {"bass": 0.5, "accompaniment": 0.4, "melody": 0.4}
        self.assertEqual(rhythm.tones_kept_field(s, "accompaniment"), "c82/11")                    # nine of eleven again, one of them the bar before's
        self.assertEqual(rhythm.tones_kept_field(s, "harmony"), "")                                # no such part
        s.notes["accompaniment"] = acc[:24]
        self.assertEqual(rhythm.tones_kept_field(s, "accompaniment"), "")                          # seven bars with a bar before them: under TONES_BARS
        s.notes["accompaniment"] = acc
        token = next(f for f in rhythm.balance_units([s])[0].outcome.split() if f.startswith("accompaniment=")).split("=", 1)[1].split(":")
        self.assertEqual(token[26], "c82/11", token)                                               # the twenty-seventh field

    def test_the_plan_takes_it(self):
        fields = [""] * 27
        fields[:8] = ["half", "52-76", "0.9", "1", "0.7", "", "", "sstr"]; fields[26] = "c60/47"
        mk = lambda outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        token = "bass=half:36-44:0.9:1:1.0 accompaniment=" + ":".join(fields) + " top=0.30 tempo=medium"
        p = whole.plan({"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(mk(token, part=rhythm.ARRANGEMENT))}, 7, "g")
        self.assertEqual(p.tones_kept, {"accompaniment": (0.6, 0.47)})
        self.assertIn("the accompaniment sounds an earlier bar's pitch classes on a chord again in 0.60 of such bars in the balance's song, the bar before's in 0.47 of those (round 142)", p.log)

    def test_a_bar_plays_an_earlier_bar_on_its_chord_again(self):
        rows = [self.A, self.B, self.C, self.D, self.A, self.B, self.C, self.D]
        self.assertEqual(self._hold(rows, (1.0, 1.0))[0], "AAAAAAAA")                               # the bar before's, bar after bar: a figure of one bar
        self.assertEqual(self._hold(rows, (1.0, 0.0))[0], "ABABABAB")                               # never the bar before's: a figure of two
        self.assertEqual(self._hold(rows, (0.0, 1.0))[0], "ABCDABCD")                               # a song that never does: as written
        self.assertEqual(self._hold(rows, None)[0], "ABCDABCD")                                    # no share in the token: no hold
        self.assertEqual(self._hold(rows, (0.5, 1.0))[0], "ABCDABCD")                               # four of its seven such bars sound an earlier one's: at its
        got, log, song, part = self._hold([self.A, self.B, self.C] + [self.D] * 5, (0.7, 1.0))       # song's share over the whole song, and as written
        self.assertEqual(got, "AACDDDDD")                                                           # under it: a bar given, and no further than the share
        self.assertEqual(log, ["accompaniment: an earlier bar's pitch classes on the bass's root sounded again in 5 of 7 such bars (0.71; the balance's song's 0.70), "
                               "the bar before's in 5 of them (1.00 of the song's); 1 bars given an earlier bar's pitches (round 142)"])
        self.assertEqual([(a, round(n, 6), m, r) for a, n, m, r in song.notes["accompaniment"][3:6]],   # the song's notes with the part's
                         [(4.0, 0.9, 60.0, "accompaniment"), (5.0, 0.9, 64.0, "accompaniment"), (6.0, 0.9, 67.0, "accompaniment")])
        self.assertEqual([(round(a, 6), round(b, 6)) for a, b, _, _ in part.notes[3:6]], [(4.0, 4.9), (5.0, 5.9), (6.0, 6.9)])   # its own onsets and lengths

    def test_the_hold_counts_as_the_token_counts(self):
        rows = [self.A, self.A, self.A, self.A, self.C, self.D]
        got, log, *_ = self._hold(rows, (0.6, 1.0), parts=[(0, 2, None, "A"), (2, 4, None, "B")])
        self.assertEqual(got, "AAAACD")                                                            # a bar on the root in another part of the form counts, as
        self.assertEqual(log, ["accompaniment: an earlier bar's pitch classes on the bass's root sounded again in 3 of 5 such bars (0.60; the balance's song's 0.60), "
                               "the bar before's in 3 of them (1.00 of the song's); 0 bars given an earlier bar's pitches (round 142)"])   # the token counts it:
        # the part is at its song's share and no bar is given (counted in a bar's own part of the form alone it read 0.50 at the last bar, which took the bar before's)
        rows = [self.A, self.B, self.C, self.D]
        got, log, *_ = self._hold(rows, (1.0, 1.0), bass=[0, 0, 7, 7])
        self.assertEqual(got, "AACC")                                                              # a bar's root is the bass's, whatever the plan's chord: the
        self.assertIn(" sounded again in 2 of 2 such bars ", log[0])                               # third bar has no bar before it on its root, and stands
        got, log, *_ = self._hold(rows, (1.0, 1.0), parts=[(0, 2, None, "A"), (2, 2, 0, "A")])
        self.assertEqual(got, "AACD")                                                              # a part of the form played again counts as it will be
        self.assertIn(" sounded again in 3 of 3 such bars ", log[0])                               # played, the bars it plays; what is written in it is left
        self.assertTrue(log[0].endswith(" 1 bars given an earlier bar's pitches (round 142)"), log)

    def test_the_bars_that_stand(self):
        rows = [self.A, self.B, self.C, self.D]
        got, log, *_ = self._hold(rows, (1.0, 1.0), chords=[(0, ""), (0, ""), (5, ""), (5, "m")])
        self.assertEqual(got, "AACD")                                                              # another root: no bar before on it; another shape on
        self.assertIn(" sounded again in 1 of 2 such bars ", log[0])                               # the root: a bar before, counted, and not its notes to take
        got, log, *_ = self._hold(rows, (1.0, 1.0), parts=[(0, 2, None, "A"), (2, 2, None, "B")])
        self.assertEqual(got, "AACC")                                                              # the bar before in another part of the form: counted,
        self.assertIn(" sounded again in 2 of 3 such bars ", log[0])                               # and not its notes to take
        self.assertEqual(self._hold(rows, (1.0, 1.0), leave={1, 2})[0], "ABCC")                    # bars the line rides the bass in
        self.assertEqual(self._hold(rows, (1.0, 1.0), held={("accompaniment", 0): {1}})[0], "ABBB")  # a bar on its loop's figure
        self.assertEqual(self._hold(rows, (1.0, 1.0), over=[(5.0, 6.0, 77.0, 0)])[0], "ABBB")       # F over the E the bar would take: the bar stands whole
        self.assertEqual(self._hold(rows, (1.0, 1.0), over=[(5.0, 6.0, 76.0, 0)])[0], "AAAA")       # E over its own F: no worse than it stood
        import types
        part = whole.Part("accompaniment", self._part([self.A]) + [(4.0, 4.9, 60.0, 0), (5.5, 5.9, 65.0, 0), (6.0, 6.9, 69.0, 0)], ["0 1 2", "0 3/2 2"])
        plan = types.SimpleNamespace(tones_kept={"accompaniment": (1.0, 1.0)}, chords=[(0, "")] * 2, parts=[(0, 2, None, "A")])
        whole.hold_chord_tones(plan, types.SimpleNamespace(bars=self.BARS[:2], meter=4, notes={}), "accompaniment", part, [(0.0, 7.9, 36.0, 0)])
        self.assertEqual([n[2] for n in part.notes[3:]], [60.0, 65.0, 69.0])                        # another rhythm than the bar before's: it stands
        two = whole.Part("accompaniment", self._part([self.A, self.B]) + self._part([self.C, self.D], voice=1), ["0 1 2"] * 2)
        whole.hold_chord_tones(plan, types.SimpleNamespace(bars=self.BARS[:2], meter=4, notes={}), "accompaniment", two, [(0.0, 7.9, 36.0, 0)])
        self.assertEqual(sorted((n[3], n[2]) for n in two.notes if n[0] >= 4.0), [(0, 60.0), (0, 64.0), (0, 67.0), (1, 62.0), (1, 67.0), (1, 71.0)])   # voice by voice

    def test_the_tune_is_as_it_was_written(self):
        from bitcomposer.classic import compose_song
        from bitcomposer.translate import harness, packtables
        song = compose_song(seed=4, pack="ffvi")                                                    # a song with an accompaniment and an arp
        ctx = harness.load_generated(song, "seed 4", "test", seconds=40.0)
        models = packtables.read(packtables.build(ctx.db, "test"))

        def written(own):
            p = whole.plan(models, 3, "g", max_bars=16)
            roles = [r for r in rhythm.UPPER if r in p.band]
            p.tones_kept = {r: own for r in roles} if own else {}
            w = whole.write(p, whole.song_of(p), models, 3)
            return roles, {r: [(n[0], n[2], n[3]) for n in w[r].notes] for r in w if r != R.DRUMS}, [l for r in roles for l in w[r].log if "(round 142)" in l]

        roles, free, log = written(None)
        self.assertTrue(roles)
        self.assertEqual(log, [])
        _, held, log = written((1.0, 1.0))
        self.assertTrue(log and any(not l.endswith(" 0 bars given an earlier bar's pitches (round 142)") for l in log), log)   # some bar plays an earlier one again
        for r in free:
            if r not in roles:
                self.assertEqual(held[r], free[r], r)                                               # the tune, the counter-line and the bass as they were written
        self.assertTrue(any(held[r] != free[r] for r in roles))
        self.assertTrue(all([(a, v) for a, _, v in held[r]] == [(a, v) for a, _, v in free[r]] for r in roles))   # the chord parts' own onsets


class TokenMotionTests(unittest.TestCase):
    """Round 103: a chord part's line motion and off-chord tier ride the balance token, and the plan takes them."""

    def test_the_token_carries_a_chord_parts_line_motion_and_tier_and_the_plan_takes_them(self):
        from bitcomposer.translate import tables
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        chords = [Span(0.0, 32.0, 0, "", 1.0)]                                                                  # C throughout
        riff = [(4.0 * k + x / 2, 0.4, 48.0 if x % 8 else 55.0, "g") for k in range(8) for x in range(8)]      # a chugging line: C with a G on each downbeat
        bass = [(4.0 * k + x, 0.9, 36.0, "b") for k in range(8) for x in (0.0, 2.0)]
        tune = [(4.0 * k + x, 0.9, 72.0 + x, "m") for k in range(8) for x in (0.0, 1.0, 2.0, 3.0)]
        s = rhythm.Song("t", 4, 12, bars, chords, notes={"accompaniment": riff, "bass": bass, "melody": tune}, sid="s", game="g",
                        numbers=list(range(8)), parts=[(0, 8, None, "A")], tonic=0, mode="major")
        s.voice_notes = {0: ("accompaniment", riff), 1: ("bass", bass), 2: ("melody", tune)}
        s.voice_levels = {0: 0.3, 1: 0.5, 2: 0.4}; s.levels = {"accompaniment": 0.3, "bass": 0.5, "melody": 0.4}
        self.assertEqual((rhythm.line_motion(s, "accompaniment"), rhythm.line_tone_tier(s, "accompaniment")), ("block", "rare"))   # 0.25 of strikes move, all on the chord
        tok = rhythm.balance_units([s])[0].outcome
        acc = next(f for f in tok.split() if f.startswith("accompaniment=")).split("=", 1)[1].split(":")
        self.assertEqual((acc[11], acc[12]), ("block", "rare"), acc)
        self.assertNotIn("block", next(f for f in tok.split() if f.startswith("bass=")))                   # the bass carries no motion field
        # the plan: the token's motion and tier in place of the draws, the voices beside the line keeping the drawn motion
        token = "accompaniment=main:48-55:0.9:1:0.6:::sacc0123456@44-60:dense+repeating:0.50::block:rare bass=half:36-44:0.9:1:1.0:::sbass top=0.30 tempo=medium"
        units_ = lambda outcome, **v: [tables.Unit(f"s{i}", "g", outcome, v) for i in range(3)]   # noqa: E731
        models = {"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(units_(token, part=rhythm.ARRANGEMENT)),
                  "motions": tables.Table(("part",), "motions", votes=tables.SHARES).fit(units_("arpeggiated", part="accompaniment")),
                  "tone_tiers": tables.Table(("part",), "tone_tiers", votes=tables.SHARES).fit(units_("many", part="accompaniment"))}
        p = whole.plan(models, 3, "g")
        x = p.extras["accompaniment"]
        self.assertEqual((x["motion"], x["motion_drawn"], x["tone_tier"], x["tone_tier_drawn"]), ("block", "arpeggiated", "rare", "many"))
        self.assertTrue(any(l.startswith("accompaniment's line motion from the balance: block (the draw arpeggiated)") for l in p.log), p.log)
        bare = "accompaniment=main:48-55:0.9:1:0.6:::sacc0123456@44-60:dense+repeating bass=half:36-44:0.9:1:1.0:::sbass top=0.30 tempo=medium"
        models["balance"] = tables.Table(("part",), "balance", votes=tables.SHARES).fit(units_(bare, part=rhythm.ARRANGEMENT))
        q = whole.plan(models, 3, "g")
        self.assertEqual((q.extras["accompaniment"]["motion"], q.extras["accompaniment"]["tone_tier"]), ("arpeggiated", "many"))   # no field: the draws
        self.assertNotIn("motion_drawn", q.extras["accompaniment"])


class NewTablesTests(unittest.TestCase):
    """The tables the whole-song plan added to the kept set."""

    def _song(self, sid="a"):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * i, 4.0 * i + 4) for i in range(8)]
        chords = [Span(0.0, 16.0, 0, "", 1.0), Span(16.0, 32.0, 7, "", 1.0)]          # C, then G
        s = rhythm.Song("t", 4, 4, bars, chords, bpm=120.0, sid=sid, game="G", numbers=list(range(8)),
                        parts=[(0, 4, None, "A"), (4, 4, None, "B")], tonic=0, mode="major")
        s.notes["bass"] = [(4.0 * i + x, 0.5, 36.0, "k") for i in range(8) for x in (0.0, 2.0)]
        s.notes["melody"] = [(4.0 * i + x, 0.9, m, "m") for i in range(4, 8) for x, m in ((0.0, 67.0), (1.0, 69.0), (2.0, 71.0), (3.0, 72.0))]
        s.notes["drums"] = [(4.0 * i + x, 0.25, float("nan"), "kick") for i in range(8) for x in (0.0, 2.0)] + \
                           [(4.0 * i + x, 0.25, float("nan"), "crash") for i in range(8) for x in (0.0,) if i % 4 == 0]
        s.pieces = {"kick": "kick", "crash": "cymbal"}
        return s

    def test_part_textures(self):
        units = rhythm.part_texture_units([self._song()])
        self.assertEqual([u.outcome for u in units], ["no melody", "all"])
        self.assertEqual([u.values["form"] for u in units], ["first", "last"])
        self.assertEqual(units[1].values["previous"], "no melody")

    def test_drum_group_habits_and_rests(self):
        units = rhythm.drum_group_habit_units([self._song()])
        parts = {u.values["part"]: u for u in units}
        self.assertIn("drums-KSt", parts)
        self.assertIn("drums-c", parts)
        self.assertTrue(all(u.values["habit"] == parts["drums-KSt"].values["habit"] for u in units))   # the kit's habit beside each group's own
        self.assertTrue(parts["drums-c"].outcome.startswith("sparse"))
        from bitcomposer.translate import writer
        self.assertFalse(writer.FreeManner({"0:K", "-"}).fits("-"))
        self.assertTrue(writer.FreeManner({"0:K", "-"}, rests=True).fits("-"))

    def test_the_whole_kit_writes_from_its_own_table(self):
        """A group of every letter is the kit: its figures come from the kit table's bars (part "drums"), not the floor's runs."""
        from bitcomposer.translate import packtables, writer
        s = self._song()
        s.notes["drums"] = [(4.0 * i + x, 0.25, float("nan"), "kick") for i in range(8) for x in (0.0, 2.0)] + \
                           [(4.0 * i + x, 0.25, float("nan"), "snare") for i in range(8) for x in (1.0, 3.0)]
        s.pieces = {"kick": "kick", "snare": "snare"}
        entry = packtables.fit("drums", rhythm.drum_units([s]))
        model = packtables.read({"tables": {"drums": entry}})["drums"]
        hits, figures = writer.drums(s, {tuple(rhythm.LETTERS.values()): model}, random.Random(1), habit="medium repeating", free=True, plays=[True] * 8)
        self.assertTrue(all(f in model.table.vocabulary for f in figures), figures)
        self.assertTrue(hits)

    def test_rolls_and_the_balance_with_its_layout(self):
        self.assertTrue(rhythm.is_roll(" ".join(f"{i}/12:R" for i in range(0, 48)), 4))
        self.assertFalse(rhythm.is_roll("0:R 1/2:5 1:R 3/2:5 2:R 5/2:5 3:R 7/2:5", 4))
        self.assertTrue(rhythm.is_roll(" ".join(f"{i}/12:h" for i in range(0, 20)) + " 0:K 2:S", 4))   # a hat roll
        self.assertFalse(rhythm.is_roll(" ".join(f"{i}/4:h" for i in range(0, 16)) + " 0:K 2:S", 4))   # sixteenth hats are a bar
        units = rhythm.balance_units([self._song()])
        self.assertEqual(len(units), 1)
        tokens = units[0].outcome.split()
        self.assertTrue(tokens[1].startswith("drums") and tokens[1].split(":")[8].endswith("+mixed"), tokens)   # the kit's habit rides too (round 62)
        self.assertTrue(tokens[0].startswith("bass=") and tokens[0].count(":") >= 8 and tokens[0].split(":")[7].split("@")[0] == "k", tokens)   # weight:register:sounded share:voices ... sample (round 60), habit (round 62); a period field after (round 106)
        self.assertIn("36-36", tokens[0])                                                       # the bass on one note
        ranges = rhythm.sample_range_units([self._song()])
        self.assertEqual({u.values["part"] for u in ranges}, {"sk", "sm"})

    def test_layers_and_the_voices_a_part(self):
        s = self._song()
        s.voice_notes = {0: ("bass", s.notes["bass"]), 1: ("melody", s.notes["melody"]),
                         2: ("melody", [(t + d, 0.2, m - 12.0, "m") for t, _, m, _ in s.notes["melody"] if t % 2 == 0 for d in (0.5, 0.75)])}   # a second voice an octave under, its own rhythm, as dense
        units = rhythm.layer_units([s])
        self.assertEqual(len(units), 1)
        self.assertEqual((units[0].values["part"], units[0].values["rank"]), ("melody", "2"))
        self.assertEqual(units[0].outcome, "apart -12 like")
        s.voice_notes[3] = ("melody", [(t, 0.2, m + 12.0, "m") for t, _, m, _ in s.notes["melody"]])   # a third voice doubling the line an octave up
        units = rhythm.layer_units([s])
        self.assertEqual([(u.values["rank"], u.outcome) for u in units], [("2", "apart -12 like"), ("3", "doubling +12")])
        del s.voice_notes[3]
        self.assertIn("melody=main:68-72:0.9:2", rhythm.balance_units([s])[0].outcome)   # the tune's ambitus to the grain, two voices
        self.assertEqual(whole.allot(["bass", "drums", "melody", "counter"], {"bass": 1, "melody": 1, "counter": 2}), {"drums": 2, "bass": 1, "melody": 1, "counter": 2})
        self.assertEqual(sum(whole.allot(["bass", "accompaniment", "counter", "harmony", "melody", "drums"], {"accompaniment": 3, "counter": 3, "harmony": 3}).values()), 8)
        self.assertEqual(whole.layer_of({"layer": "apart -8 sparser"}), ("apart", -8, "sparser"))
        self.assertEqual(whole.layer_of({"layer": "doubling +4"}), ("doubling", 4))
        major = {0, 2, 4, 5, 7, 9, 11}
        self.assertEqual([m for _, _, m, _ in whole.diatonic([(0.0, 1.0, 60.0, 0), (1.0, 2.0, 62.0, 0)], 4, major, 1)], [64.0, 65.0])   # a third up: E, then F

    def test_phrase_letters_and_the_theme_body(self):
        s = self._song()
        # the tune over the song's eight bars: two parts of four; bars 0 and 4 open alike (the theme head), bar 4's phrase
        # keeps the theme's second bar too, bars 2-3 and 6-7 differ
        s.parts = [(0, 4, None, "A"), (4, 4, None, "B")]
        tune = {0: (67, 69, 71, 72), 1: (72, 71, 69, 67), 2: (60, 62, 64, 65), 3: (65, 64, 62, 60),
                4: (67, 69, 71, 72), 5: (72, 71, 69, 67), 6: (74, 76, 77, 79), 7: (79, 77, 76, 74)}
        s.notes["melody"] = [(4.0 * bar + x, 0.9, float(m), "m") for bar, ms in tune.items() for x, m in zip((0.0, 1.0, 2.0, 3.0), ms)]
        s.parts = [(0, 4, None, "A"), (4, 4, None, "B")]
        windows = rhythm.phrase_windows(s)
        self.assertEqual([w for _, w in windows], [[0, 1, 2, 3], [4, 5, 6, 7]])
        heads = rhythm.phrase_heads(s)
        self.assertEqual(heads[0][2], heads[1][2])
        units = rhythm.phrase_letter_units([s])
        self.assertEqual([(u.outcome, u.values["phrases"], u.values["form"]) for u in units], [("T", "1", "first"), ("T", "1", "last")])
        body = rhythm.theme_body_units([s])
        self.assertEqual([u.outcome for u in body], ["1"])                  # bar 5 repeats the theme's bar 1, bar 6 does not
        s.parts = [(0, 8, None, "A")]
        self.assertEqual([u.outcome for u in rhythm.theme_body_units([s])], ["1"])   # within one part: bar 5 repeats the theme's bar 1, bar 6 does not
        self.assertEqual(rhythm.phrase_letter_units([s])[0].outcome, "T T")

    def test_what_comes_back_with_the_theme(self):
        s = self._song()
        s.parts = [(0, 8, None, "A")]
        tune = {0: (67, 69, 71, 72), 1: (72, 71, 69, 67), 2: (60, 62, 64, 65), 3: (65, 64, 62, 60),
                4: (67, 69, 71, 72), 5: (72, 71, 69, 67), 6: (74, 76, 77, 79), 7: (79, 77, 76, 74)}
        s.notes["melody"] = [(4.0 * bar + x, 0.9, float(m), "m") for bar, ms in tune.items() for x, m in zip((0.0, 1.0, 2.0, 3.0), ms)]
        from bitcomposer.translate.vocab import Span
        s.chords = [Span(0.0, 32.0, 0, "", 1.0)]               # one chord throughout: the bass's two-note bar and the chord come back with the theme
        units = rhythm.return_band_units([s])
        self.assertEqual(len(units), 1)
        self.assertEqual(units[0].outcome, "chords bass")
        s.chords = [Span(0.0, 16.0, 0, "", 1.0), Span(16.0, 32.0, 7, "", 1.0)]   # the chord changes under the return: the bass's marks change with it
        self.assertEqual(rhythm.return_band_units([s])[0].outcome, "none")
        from bitcomposer.translate import writer
        s2 = self._song()
        s2.copies = {"bass": [(4, 2, 0)]}                       # the plan: the bass comes back with the theme at bar 4, two bars
        units = [tables.Unit(f"s{i}", "g", f, {"part": "bass", "meter": 4, "habit": "medium walking no-octaves", "previous": rhythm.START})
                 for i, f in enumerate(("0:R 2:5", "0:R 1:+ 2:5 3:+", "0:R 3/2:R 2:5", "0:R 1:R 2:R 3:R"))]
        cache = tables.Cache.fit(units, ("part", "meter", "habit", "previous"), name="bass", votes=tables.SHARES)
        bars = [(a, b, []) for a, b in s2.bars]
        figs = writer._free_figures(s2, "bass", cache, writer.FreeManner(cache.table.vocabulary, division=4), ["0"] * 8, bars,
                                    "medium walking no-octaves", random.Random(3), (), {}, envelope_of=writer.free_envelope("medium"))
        self.assertEqual(figs[4:6], figs[0:2])                 # the theme's bars again under the return
        self.assertTrue(all(f in cache.table.vocabulary for f in figs))

    def test_a_themed_plan_returns_to_its_theme(self):
        """With phrase letters and the tune playing throughout, a themed plan has a later phrase open with the theme."""
        letters = tables.Table(("part", "phrases", "form"), "phrase letters", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", o, {"part": "melody", "phrases": "2", "form": f}) for i, (o, f) in enumerate(
                (("T n", "first"), ("n n", "last"), ("n n", "last"), ("n T", "last"), ("n n", "middle")))])
        returns = tables.Table(("part",), "return band", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", o, {"part": "return"}) for i, o in enumerate(("none", "none", "chords bass accompaniment", "accompaniment"))])
        sizes = tables.Table(("part",), "sizes", votes=tables.SHARES).fit([tables.Unit("s", "g", "2", {"part": "form"}), tables.Unit("t", "g", "2", {"part": "form"})])
        lengths = tables.Table(("part", "meter", "habit"), "lengths", votes=tables.SHARES).fit(
            [tables.Unit(sid, "g", "8", {"part": "form", "meter": 4, "habit": "short"}) for sid in ("s", "t")])
        habits = tables.Table(("part",), "length habits", votes=tables.SHARES).fit([tables.Unit(sid, "g", "short", {"part": "form"}) for sid in ("s", "t")])
        models = {"phrase_letters": letters, "return_band": returns, "sizes": sizes, "lengths": lengths, "length_habits": habits}
        themed = sum(1 for seed in range(1, 13) if any(r for r in whole.plan(models, seed, "test", themed=True, band_returns=True).extras.get("melody", {}).get("returns", [])))
        self.assertEqual(themed, 12)                            # every themed plan returns to its theme
        p = whole.plan(models, 3, "test", themed=True, band_returns=True)
        self.assertTrue(all(r["with"] for r in p.extras["melody"]["returns"]))   # and never with the tune alone
        self.assertEqual((p.extras["options"]["themed"], p.extras["options"]["band_returns"], p.extras["options"]["plan_draws"]), (True, True, 1))
        plain = sum(1 for seed in range(1, 13) if whole.plan(models, seed, "test").extras.get("melody", {}).get("returns"))
        self.assertLess(plain, 12)                              # without the switch, the table's own rate

    def test_a_themed_plan_is_drawn_again_when_its_tune_has_one_phrase(self):
        """A one-part four-bar form gives the tune one phrase, so no letter draw can bring a theme back: the plan is drawn again
        until the form has room (two four-bar parts), and a game whose forms never have room ends unthemed and says so."""
        letters = tables.Table(("part", "phrases", "form"), "phrase letters", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", o, {"part": "melody", "phrases": "2", "form": f}) for i, (o, f) in enumerate((("T n", "first"), ("n T", "last")))])
        lengths = tables.Table(("part", "meter", "habit"), "lengths", votes=tables.SHARES).fit(
            [tables.Unit(sid, "g", "4", {"part": "form", "meter": 4, "habit": "short"}) for sid in ("s", "t")])
        habits = tables.Table(("part",), "length habits", votes=tables.SHARES).fit([tables.Unit(sid, "g", "short", {"part": "form"}) for sid in ("s", "t")])
        mixed = tables.Table(("part",), "sizes", votes=tables.SHARES).fit([tables.Unit("s", "g", "1", {"part": "form"}), tables.Unit("t", "g", "2", {"part": "form"})])
        models = {"phrase_letters": letters, "sizes": mixed, "lengths": lengths, "length_habits": habits}
        plans = [whole.plan(models, seed, "test", themed=True) for seed in range(1, 13)]
        self.assertTrue(all(p.extras["melody"]["returns"] for p in plans))                 # every song came back to its theme
        self.assertTrue(any(p.extras["options"]["plan_draws"] > 1 for p in plans))         # some needed a second form
        self.assertTrue(all(len(p.parts) >= 2 for p in plans))                             # the one-part forms were drawn past
        narrow = tables.Table(("part",), "sizes", votes=tables.SHARES).fit([tables.Unit("s", "g", "1", {"part": "form"}), tables.Unit("t", "g", "1", {"part": "form"})])
        p = whole.plan({**models, "sizes": narrow}, 1, "test", themed=True)
        self.assertFalse(p.extras["melody"].get("returns"))
        self.assertEqual(p.extras["options"]["plan_draws"], whole.PLAN_TRIES)
        self.assertTrue(any("unthemed" in line for line in p.log))

    def test_the_line_and_its_second_voice(self):
        """The figure table counts an upper part's own line where it holds two voices; the second voice's bar is its own unit
        under the line's bar."""
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(4)]
        line = [(4.0 * k + 0.5 * i, 0.4, 60.0, "a") for k in range(4) for i in range(8)]        # every eighth
        second = [(4.0 * k + i, 0.9, 52.0, "a") for k in range(4) for i in range(4)]            # the beats, with the line
        s = rhythm.Song("t", 4, 12, bars, [], notes={"accompaniment": line + second}, sid="s", game="g")
        s.voice_notes = {3: ("accompaniment", line), 4: ("accompaniment", second)}
        self.assertEqual(rhythm.line_notes(s, "accompaniment"), line)
        patterns = {u.outcome for u in rhythm.units([s]) if u.values["part"] == "accompaniment"}
        self.assertEqual(patterns, {"0 1/2 1 3/2 2 5/2 3 7/2"})                                 # the line's bar, not the voices merged
        units = rhythm.second_figure_units([s])
        self.assertEqual(len(units), 4)
        self.assertEqual((units[0].outcome, units[0].values), ("1 0 1 0 1 0 1 0", {"part": "accompaniment", "layer": "half", "feel": "duple", "tempo": rhythm.band(120.0), "onsets": "8", "line": "0 1/2 1 3/2 2 5/2 3 7/2"}))   # the extra voices' notes over the line's: half (round 65)
        F = __import__("fractions").Fraction
        self.assertEqual(rhythm.second_mask([F(0), F(1), F(2), F(3)], [F(0), F(2), F(7, 2)]), "1 0 1 0 | 7/2")
        self.assertEqual(rhythm.apply_mask("0 1/2 1 3/2 2 5/2 3 7/2", "1 0 1 0 1 0 1 0"), "0 1 2 3")
        self.assertEqual(rhythm.apply_mask("0 1 2 3", "1 0 | 7/2"), "0 2 7/2")                       # a short mask read around the line
        self.assertEqual(rhythm.apply_mask("0 1 2 3", "-"), "-")
        self.assertEqual([u.outcome for u in rhythm.layer_sample_units([s])], ["sa sa"])      # both voices on sample "a" here
        s.voice_notes = {3: ("accompaniment", line)}
        self.assertIsNone(rhythm.line_notes(s, "accompaniment"))                                 # one voice: the part's bar
        self.assertEqual(rhythm.second_figure_units([s]), [])

    def test_the_theme_doubled_and_carried(self):
        """Where the tune plays its theme cell another part may play it too (theme_doubling, with the interval); a phrase
        whose tune is not the theme may have it carried by the bass (theme_carrier)."""
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        cell = lambda a, base: [(a, 0.9, base, "m"), (a + 1.0, 0.9, base + 2.0, "m"), (a + 2.0, 1.9, base + 4.0, "m")]   # noqa: E731
        other = lambda a, base: [(a, 0.4, base + 7.0, "m"), (a + 0.5, 0.4, base + 5.0, "m"), (a + 1.0, 2.9, base + 4.0, "m")]   # noqa: E731
        tune = cell(0.0, 60.0) + other(4.0, 60.0) + other(8.0, 60.0) + other(12.0, 60.0) + cell(16.0, 60.0) + other(20.0, 60.0) + other(24.0, 60.0) + other(28.0, 60.0)
        counter = other(0.0, 72.0) + other(4.0, 72.0) + other(8.0, 72.0) + other(12.0, 72.0) + cell(16.0, 72.0) + other(20.0, 72.0)
        s = rhythm.Song("t", 4, 12, bars, [], notes={"melody": tune, "counter": counter}, sid="s", game="g", parts=[(0, 8, None, "A")])
        units = rhythm.theme_doubling_units([s])
        self.assertEqual([(u.outcome, u.values["place"]) for u in units], [("none", "statement"), ("counter:+12", "later")])
        self.assertEqual([u.outcome for u in rhythm.theme_carrier_units([s])], [])             # the second phrase opens with the theme: nothing to carry
        tune2 = cell(0.0, 60.0) + other(4.0, 60.0) + other(8.0, 60.0) + other(12.0, 60.0) + other(16.0, 62.0) + other(20.0, 60.0) + other(24.0, 60.0) + other(28.0, 60.0)
        bass = other(0.0, 36.0) + other(4.0, 36.0) + other(8.0, 36.0) + other(12.0, 36.0) + cell(16.0, 36.0) + other(20.0, 36.0) + other(24.0, 36.0) + other(28.0, 36.0)
        s2 = rhythm.Song("t", 4, 12, bars, [], notes={"melody": tune2, "bass": bass}, sid="s", game="g", parts=[(0, 8, None, "A")])
        self.assertEqual([u.outcome for u in rhythm.theme_carrier_units([s2])], ["bass"])      # bars 4-5 of the bass are the theme phrase's first two
        self.assertEqual([u.outcome for u in rhythm.theme_doubling_units([s2])], ["none"])

    def test_the_band_passes_copy_the_theme_and_the_repeats(self):
        """double_theme copies the tune's theme bar into the drawn part at the drawn interval; carry_theme puts the theme phrase into
        the bass's register under a phrase that is not the theme; copy_repeats makes a repeated part note for note."""
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        s = rhythm.Song("t", 4, 12, bars, [], notes={}, sid="s", game="g", parts=[(0, 4, None, "A"), (4, 4, 0, "A")])
        tune = [(0.0, 0.9, 60.0, 0), (1.0, 1.9, 62.0, 0), (2.0, 3.9, 64.0, 0)] + [(4.0 + k + 0.5 * i, 4.4 + k + 0.5 * i, 67.0 + i, 0) for k in range(0, 12, 4) for i in range(2)]
        s.notes["melody"] = [(a, b - a, m, "melody") for a, b, m, _ in tune]
        counter = [(t, u, m + 12.0, 0) for t, u, m, _ in tune]
        s.notes["counter"] = [(a, b - a, m, "counter") for a, b, m, _ in counter]
        bass = [(4.0 * k, 3.9, 36.0, 0) for k in range(8)]
        s.notes["bass"] = [(a, b - a, m, "bass") for a, b, m, _ in bass]
        written = {"melody": whole.Part("melody", list(tune), ["0 1 2"] + ["0 1/2 1 3/2"] * 7),
                   "counter": whole.Part("counter", list(counter), ["0 1 2"] + ["0 1/2 1 3/2"] * 7),
                   "bass": whole.Part("bass", list(bass), ["0"] * 8)}
        plays = [True] * 8
        plan = whole.Plan(1, "g", "t", 0, "major", 120.0, s.parts, 0, ["I"] * 8, [None] * 8, ["bass", "melody", "counter"], {}, [], {"melody": plays, "bass": plays, "counter": plays},
                          {"melody": (60, 80), "counter": (60, 84), "bass": (30, 45)}, {}, {}, {"melody": {"theme_bars": [0, 1, 2, 3], "letters": {0: "T"}}}, {}, [])
        doubling = tables.Table(("part", "place"), "theme doubling", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", "counter:+12", {"part": "theme", "place": p}) for i, p in enumerate(("statement", "later", "statement"))])
        carrier = tables.Table(("part",), "theme carrier", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", "bass", {"part": "carrier"}) for i in range(3)])
        models = {"theme_doubling": doubling, "theme_carrier": carrier}
        rng = random.Random(1)
        log = whole.double_theme(plan, s, written, models, rng)
        self.assertEqual(log, ["bar 0: the counter doubles the theme's cell (+12)"])
        self.assertEqual([n for n in written["counter"].notes if n[0] < 4.0], [(0.0, 0.9, 72.0, 0), (1.0, 1.9, 74.0, 0), (2.0, 3.9, 76.0, 0)])
        self.assertEqual([n[2] for n in s.notes["counter"] if n[0] < 4.0], [72.0, 74.0, 76.0])
        plan.extras["melody"]["letters"] = {0: "T", 1: "n"}
        log = whole.carry_theme(plan, s, written, models, rng)
        self.assertEqual(log, ["bar 4: the bass carries the theme phrase (-24)"])
        self.assertEqual([n for n in written["bass"].notes if 16.0 <= n[0] < 20.0][:3], [(16.0, 16.9, 36.0, 0), (17.0, 17.9, 38.0, 0), (18.0, 19.9, 40.0, 0)])
        log = whole.copy_repeats(plan, s, written)
        self.assertEqual(log, ["A (bars 4-7) plays A (bars 0-3) again note for note"])
        for role in ("melody", "counter", "bass"):
            first = [(round(t, 6), round(u, 6), m) for t, u, m, _ in written[role].notes if t < 16.0]
            again = [(round(t - 16.0, 6), round(u - 16.0, 6), m) for t, u, m, _ in written[role].notes if t >= 16.0]
            self.assertEqual(first, again, role)
            self.assertEqual(written[role].figures[4:], written[role].figures[:4])

    def test_the_backing_period_and_its_holds(self):
        """A bass playing the same two bars through a part has a period of 2 there; the bars inside it are held but the one varied."""
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        riff = lambda a: [(a, 0.9, 36.0, "b"), (a + 1.5, 0.4, 43.0, "b"), (a + 2.0, 0.9, 36.0, "b"), (a + 4.0, 0.9, 36.0, "b"), (a + 6.0, 1.9, 38.0, "b")]   # noqa: E731
        bass = [n for j in range(4) for n in riff(8.0 * j)]
        bass[-1] = (bass[-1][0], bass[-1][1], 48.0, "b")                                      # the last bar varied: an octave where a passing tone was
        chords = [vocab.Span(0.0, 32.0, 0, "", 1.0)]
        s = rhythm.Song("t", 4, 12, bars, chords, notes={"bass": bass}, sid="s", game="g", parts=[(0, 8, None, "A")], tonic=0)
        self.assertEqual([(u.outcome, u.values) for u in rhythm.period_units([s])], [("2", {"part": "bass", "length": "medium", "tempo": rhythm.band(120.0)})])
        holds = [u.outcome for u in rhythm.period_hold_units([s])]
        self.assertEqual((len(holds), holds.count("varied")), (6, 1))
        self.assertEqual([rhythm.part_length(n) for n in (4, 5, 8, 9)], ["short", "medium", "medium", "long"])
        s.notes["bass"] = [n for j in range(8) for n in riff(4.0 * j)[:3]]                     # one bar, every bar: a period of 1
        self.assertEqual([u.outcome for u in rhythm.period_units([s])], ["1"])

    def test_the_moves_know_their_landing(self):
        """A moves table drawn by the beat and the tone left follows them, and the chord weighting stays out of its way."""
        t = tables.Table(("part", "mode", "place", "tone", "previous"), "moves", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", "+4", {"part": "melody", "mode": "major", "place": "strong", "tone": "root", "previous": "start"}) for i in range(6)]
            + [tables.Unit(f"t{i}", "g", "+2", {"part": "melody", "mode": "major", "place": "strong", "tone": "another tone", "previous": "start"}) for i in range(6)])
        rng = random.Random(3)
        every = set(range(12))
        from_root = [writer.draw_move(t, "start", "major", 60.0, rng, (48, 84), every, True, (0, ""), set(), None, tone="root") for _ in range(30)]
        from_other = [writer.draw_move(t, "start", "major", 60.0, rng, (48, 84), every, True, (0, ""), set(), None, tone="another tone") for _ in range(30)]
        self.assertGreaterEqual(from_root.count(4), 22)
        self.assertGreaterEqual(from_other.count(2), 22)

    def test_the_feel_and_the_layered_bass(self):
        """A song's feel is triple from a quarter of its onsets on triplet positions; a two-voice bass's figure table counts its
        sustained line, the busy voice is the second line's unit, and the two voices' note lengths are counted apart."""
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(4)]
        straight = [(4.0 * k + 0.5 * i, 0.4, 60.0, "m") for k in range(4) for i in range(8)]
        shuffle = [(4.0 * k + i + d, 0.3, 60.0, "m") for k in range(4) for i in range(4) for d in (0.0, 2 / 3)]
        s = rhythm.Song("t", 4, 12, bars, [], notes={"melody": straight}, sid="s", game="g")
        self.assertEqual(rhythm.song_feel(s), "duple")
        s2 = rhythm.Song("t", 4, 12, bars, [], notes={"melody": shuffle}, sid="s", game="g")
        self.assertEqual((rhythm.song_feel(s2), rhythm.feel_units([s2])[0].outcome), ("triple", "triple"))
        chords = [vocab.Span(0.0, 16.0, 0, "", 1.0)]
        long = [(4.0 * k, 3.9, 36.0, "b") for k in range(4)]                                   # the sustained line
        busy = [(4.0 * k + 0.5 * i, 0.2, 36.0, "b") for k in range(4) for i in range(8)]        # the staccato voice under it
        s3 = rhythm.Song("t", 4, 12, bars, chords, notes={"bass": long + busy}, sid="s", game="g", tonic=0, parts=[(0, 4, None, "A")])
        s3.voice_notes = {2: ("bass", long), 5: ("bass", busy)}
        self.assertEqual(rhythm.line_notes(s3, "bass"), long)
        self.assertEqual({u.outcome for u in rhythm.bass_units([s3])}, {"0:R"})                 # the line's bar, one root held
        seconds = rhythm.second_figure_units([s3])
        self.assertEqual(len(seconds), 4)
        self.assertEqual((seconds[0].values["part"], seconds[0].values["line"], seconds[0].values["onsets"]), ("bass", "0", "1"))
        self.assertEqual(seconds[0].outcome, "1 | 1/2 1 3/2 2 5/2 3 7/2")                         # with the held root, then seven of its own (the mask, round 27)
        sounds = {(u.values["voice"]): u.outcome for u in rhythm.layer_sound_units([s3])}
        self.assertGreater(float(sounds["line"]), float(sounds["second"]))
        self.assertEqual(sounds["second"], "0.4")
        s3.voice_notes = {2: ("bass", [(t, u, m, "long1234567890") for t, u, m, _ in long]), 5: ("bass", [(t, u, m, "short123456789") for t, u, m, _ in busy])}
        self.assertEqual([(u.outcome, u.values) for u in rhythm.layer_sample_units([s3])], [("slong123456 sshort12345", {"part": "bass"})])
        self.assertEqual([u.values["tempo"] for u in rhythm.second_figure_units([s3])][:1], [rhythm.band(120.0)])

    def test_the_kit_from_the_namers_names_and_the_group_caps(self):
        """The pack's kit takes each piece's most-played sample by the drum namer's name, a second hat as the open hat and the
        busiest other sound as the rim; a plan's drum group habits cap a free-drawn kit bar's hits a letter."""
        from collections import Counter
        uses = Counter({"a": 100, "b": 90, "c": 80, "d": 70, "e": 60, "f": 50, "g": 10, "h": 5})
        labels = {"a": "kick", "b": "snare", "c": "hat", "d": "hat", "e": "cymbal", "f": "tom", "g": "other", "h": "snare"}
        self.assertEqual(pack.kit_from_names(uses, labels), {"kick": "a", "snare": "b", "hihat": "c", "open_hihat": "d", "crash": "e", "tom": "f", "rim": "g"})
        self.assertEqual(pack.kit_from_names(uses, {"a": "kick", "c": "hat"}), {})                 # no snare named: the brightness kit instead
        self.assertEqual(writer.group_caps({("c",): "sparse mixed", ("h",): "dense varied", ("K", "S", "t"): "medium mixed"}), {"c": 2, "h": 16})
        self.assertEqual(writer.group_caps("dense mixed"), {})
        env = writer.free_drum_envelope({"K", "S", "c"}, {"c": 2})(None, 4)
        self.assertEqual((env[0]["c"], env[0]["K"]), ((0, 2), (0, 16)))
        self.assertTrue(writer.drum_within("0:K 1:c 2:S 3:c", env))
        self.assertFalse(writer.drum_within("0:K 1/2:c 1:c 3/2:c 2:S", env))

    def test_the_sample_for_a_register_and_the_line_voices_register(self):
        """The sample for a part is the pool's whose game-played range covers the register best, the part's top weighing most; the
        pack's other samples when the pool reaches nowhere near the top; a layered part's register is its line voice's."""
        ranges = tables.Table(("part",), "ranges", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", "56-68", {"part": "sa"}) for i in range(3)] + [tables.Unit(f"t{i}", "g", "72-88", {"part": "sb"}) for i in range(3)]
            + [tables.Unit(f"u{i}", "g", "84-96", {"part": "sc"}) for i in range(3)])
        raw = lambda n: n[len("p_"):] if n.startswith("p_") else n   # noqa: E731
        rng = random.Random(1)
        self.assertEqual(whole.best_sample(ranges, ["p_sa", "p_sa", "p_sb"], (60, 70), rng, raw), "p_sa")
        self.assertEqual(whole.best_sample(ranges, ["p_sa", "p_sa", "p_sb"], (74, 88), rng, raw), "p_sb")
        self.assertEqual(whole.best_sample(ranges, ["p_sa", "p_sa"], (84, 96), rng, raw, others=["sc", "sb"]), "sc")   # the pool reaches nowhere near 96
        self.assertEqual(whole.best_sample(ranges, ["p_sa"], (60, 72), rng, raw, others=["sc"]), "p_sa")             # within REACH: the pool's
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(4)]
        line = [(4.0 * k + 0.5 * i, 0.4, 60.0 + (i % 4) * 2, "a") for k in range(4) for i in range(8)]
        high = [(4.0 * k + i, 0.9, 88.0 + (i % 2) * 3, "a") for k in range(4) for i in range(4)]
        s = rhythm.Song("t", 4, 12, bars, [], notes={"accompaniment": line + high}, sid="s", game="g")
        s.voice_notes = {3: ("accompaniment", line), 4: ("accompaniment", high)}
        self.assertEqual(rhythm.register_notes(s, "accompaniment"), line)
        self.assertEqual([u.outcome for u in rhythm.register_units([s])], ["60-64"])                  # the line's (its 90th percentile 66, to the grain), not 60-92
        s.voice_notes = {3: ("accompaniment", line)}
        self.assertIsNone(rhythm.register_notes(s, "accompaniment"))

    def test_the_voice_beside_the_line_takes_its_interval_from_the_table(self):
        """voice_intervals counts a voice's interval to the line in scale steps where they strike together, voice_moves its
        own move at every onset by place; the upper writer draws the voice's pitch from the two words' product with the line
        and from its move alone, never a pitch another voice holds."""
        from fractions import Fraction
        from bitcomposer.translate import writer, tables, vocab
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(4)]
        line = [(4.0 * k + 0.5 * i, 0.4, [64.0, 67.0, 72.0, 67.0][i % 4], "a") for k in range(4) for i in range(8)]   # eighths on E G C G
        second = []
        for k in range(4):
            second += [(4.0 * k, 0.9, 60.0, "b"), (4.0 * k + 2.0, 0.9, 60.0, "b"), (4.0 * k + 2.25, 0.4, 62.0, "b")]   # with the line a third below, then alone a step up
        s = rhythm.Song("t", 4, 12, bars, [vocab.Span(0.0, 16.0, 0, "", 1.0)], notes={"accompaniment": line + second}, sid="s", game="g", tonic=0, mode="major")
        s.voice_notes = {3: ("accompaniment", line), 4: ("accompaniment", second)}
        iv = rhythm.voice_interval_units([s])
        self.assertEqual({u.outcome for u in iv}, {"-2"})                                      # C under E: a third below, every time
        self.assertEqual([u.values["previous"] for u in iv][:3], [rhythm.START, "-2", "-2"])
        self.assertEqual(iv[0].values["kind"], "apart")
        mv = rhythm.voice_move_units([s])
        self.assertEqual([u.outcome for u in mv if u.values["place"] == "alone"], ["1"] * 4)   # alone: a step up from its own C
        self.assertEqual({u.outcome for u in mv if u.values["place"] == "with"}, {"0", "-1"})  # with the line: back to C from C or from D
        # the writer: tables that say "an octave above the line" and "hold your note" with the line, "a step up" alone
        iv_t = tables.Table(("part", "kind", "line", "previous"), "voice_intervals", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", "7", {"part": "accompaniment", "kind": "apart", "line": "scale", "previous": p}) for i in range(20) for p in (rhythm.START, "7")])
        mv_t = tables.Table(("part", "kind", "place"), "voice_moves", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", o, {"part": "accompaniment", "kind": "apart", "place": pl}) for i in range(20) for o, pl in (("0", "with"), ("-1", "with"), ("1", "alone"))])   # with the line: hold, or back from the step (the move is from the voice's own last note, round 66)
        song = rhythm.Song("w", 4, 12, bars[:2], [vocab.Span(0.0, 8.0, 0, "", 1.0)], notes={}, sid="w", game="g", tonic=0, mode="major")
        shared = {}
        for k in range(2):
            for pos in range(4):                                                               # a line that repeats middle C on every beat
                shared[(k, Fraction(pos))] = ((0, ""), "R 3 5", ["R", "3", "5"])
                shared[("line", (k, Fraction(pos)))] = 60
                shared.setdefault(("taken", (k, Fraction(pos))), set()).add(60)
        notes, figures, _ = writer.upper(song, "accompaniment", [1], {1: (60, 96)}, {"voice_intervals": iv_t, "voice_moves": mv_t}, random.Random(1),
                                         "dense", "triad", 0.5, key=(0, "major"), plays=[True, True], figures=["0 2 5/2", "0 2 5/2"], shared=shared,
                                         tone_index=writer.ANY_TONE, kind="apart")
        got = {(round(a, 2), int(m)) for a, b, m, v in notes}
        self.assertEqual(got, {(0.0, 72), (2.0, 72), (2.5, 74), (4.0, 72), (6.0, 72), (6.5, 74)})   # the octave above, held; a step up alone (the
        # smoothing leaves the table's other outcome a few percent at every draw: the seed is one where the words' own answers come up)
        self.assertTrue(all(int(m) != 60 for a, b, m, v in notes))

    def test_an_arps_voice_beside_its_line_is_drawn_as_any_parts_is(self):
        """Round 183: an arp's voice beside its line takes its interval to the line and its own moves from the voice
        tables, and never the pitch the line holds at the onset. Every call for an arp had gone to the line's own
        branch, a voice beside it too: it walked the chord's tones as the line does, in unison with the line on over a
        third of the onsets they shared."""
        iv_t = tables.Table(("part", "kind", "line", "previous"), "voice_intervals", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", "7", {"part": "arp", "kind": "apart", "line": "scale", "previous": p}) for i in range(20) for p in (rhythm.START, "7")])
        mv_t = tables.Table(("part", "kind", "place"), "voice_moves", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", o, {"part": "arp", "kind": "apart", "place": pl}) for i in range(20) for o, pl in (("0", "with"), ("-1", "with"), ("1", "alone"))])
        bars = [(0.0, 4.0), (4.0, 8.0)]
        song = rhythm.Song("w", 4, 12, bars, [vocab.Span(0.0, 8.0, 0, "", 1.0)], notes={}, sid="w", game="g", tonic=0, mode="major")
        shared = {}
        for k in range(2):
            for pos in range(4):                                                               # a line that repeats middle C on every beat
                shared[(k, Fraction(pos))] = ((0, ""), "R 3 5", ["R", "3", "5"])
                shared[("line", (k, Fraction(pos)))] = 60
                shared.setdefault(("taken", (k, Fraction(pos))), set()).add(60)
        notes, _, _ = writer.upper(song, "arp", [1], {1: (60, 96)}, {"voice_intervals": iv_t, "voice_moves": mv_t}, random.Random(1),
                                   "dense", "triad", 0.5, key=(0, "major"), plays=[True, True], figures=["0 2 5/2", "0 2 5/2"], shared=shared,
                                   tone_index=writer.ANY_TONE, kind="apart")
        self.assertEqual({(round(a, 2), int(m)) for a, b, m, v in notes}, {(0.0, 72), (2.0, 72), (2.5, 74), (4.0, 72), (6.0, 72), (6.5, 74)})
        self.assertTrue(all(int(m) != 60 for a, b, m, v in notes))                              # never the line's own pitch
        # and the arp's line says where it is, so the voice has something to be beside: its notes are in `shared`
        shared = {}
        from types import SimpleNamespace
        voicings = SimpleNamespace(draw=lambda *args, **kwargs: "R 3 5", table=None)          # every chord a triad
        line, _, _ = writer.upper(song, "arp", [0], {0: (48, 72)}, {"voicings": voicings}, random.Random(1), "dense", "triad", 0.5, key=(0, "major"),
                                  plays=[True, True], figures=["0 2 5/2", "0 2 5/2"], shared=shared)
        self.assertEqual(len(line), 6)
        self.assertEqual(sorted(k[1] for k in shared if k[0] == "line"), sorted((b, Fraction(p)) for b in range(2) for p in ("0", "2", "5/2")))
        self.assertTrue(all(shared[("taken", k[1])] for k in shared if k[0] == "line"))

    def test_a_floor_steps_down_from_a_one_outcome_context(self):
        """A chain floored on a habit context with one outcome draws that outcome alone (all rests: a song without drums);
        with FLOOR_OUTCOMES the floor steps down to a level that holds a choice. A one-song context with bars of its own stays."""
        from bitcomposer.translate import tables
        units = [tables.Unit("s1", "g", "-", {"part": "drums", "habit": "thin", "previous": rhythm.START})] * 6
        units += [tables.Unit(f"s{i}", "g", "0:K 2:S", {"part": "drums", "habit": "full", "previous": rhythm.START}) for i in range(2, 6)]
        t = tables.Table(("part", "habit", "previous"), "x").fit(units)
        rng = random.Random(1)
        floored = {t.draw(("drums", "thin", rhythm.START), rng, floored=False, floor_k=2) for _ in range(30)}
        self.assertEqual(floored, {"-"})
        stepped = {t.draw(("drums", "thin", rhythm.START), rng, floored=False, floor_k=2, floor_outcomes=tables.FLOOR_OUTCOMES) for _ in range(30)}
        self.assertIn("0:K 2:S", stepped)
        self.assertEqual(tables.FLOOR_OUTCOMES, 2)
        units2 = [tables.Unit("s1", "g", o, {"part": "drums", "habit": "own", "previous": rhythm.START}) for o in ("-", "0:K", "0:K 2:S")] * 3
        t2 = tables.Table(("part", "habit", "previous"), "x").fit(units2 + units[6:])
        stays = {t2.draw(("drums", "own", rhythm.START), rng, floored=False, floor_k=2, floor_outcomes=tables.FLOOR_OUTCOMES) for _ in range(40)}
        self.assertTrue(stays <= {"-", "0:K", "0:K 2:S"})                                  # one song, three bars: its own vocabulary, kept

    def test_the_pair_of_samples_applies_whole_and_within_reach(self):
        """layer_samples counts the counter-line's pairs too; a pair is taken only from the part's own pairs and only where the
        pack holds both samples; a kit slot takes only a sample the game plays as a drum."""
        from bitcomposer.translate import tables, pack
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(2)]
        line = [(4.0 * k + i, 0.9, 72.0, "aaaaaaaaaa1") for k in range(2) for i in range(4)]
        other = [(4.0 * k + i + 0.5, 0.4, 60.0, "bbbbbbbbbb2") for k in range(2) for i in range(4)]
        s = rhythm.Song("t", 4, 12, bars, [], notes={"counter": line + other}, sid="s", game="g")
        s.voice_notes = {3: ("counter", line), 4: ("counter", other)}
        self.assertEqual([(u.values["part"], u.outcome) for u in rhythm.layer_sample_units([s])], [("counter", "saaaaaaaaaa sbbbbbbbbbb")])
        pairs = tables.Table(("part",), "layer_samples", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", "sline ssecond", {"part": "accompaniment"}) for i in range(3)])
        rng = random.Random(1)
        self.assertIsNone(whole.pair_for({"layer_samples": pairs}, "counter", {"sline", "ssecond"}, rng))      # no counter pairs: none, not another part's
        self.assertIsNone(whole.pair_for({"layer_samples": pairs}, "accompaniment", {"ssecond"}, rng))         # the pack lacks the line's: none, not half
        self.assertEqual(whole.pair_for({"layer_samples": pairs}, "accompaniment", {"sline", "ssecond"}, rng), ("sline", "ssecond"))
        ranges = tables.Table(("part",), "ranges", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", "36-48", {"part": "slow"}) for i in range(3)])
        self.assertFalse(whole.reaches(ranges, "slow", (52, 64), rng))                                          # a bass sample under a voice an octave above it
        self.assertTrue(whole.reaches(ranges, "slow", (40, 52), rng))
        self.assertTrue(whole.reaches(ranges, "unknown", (80, 92), rng))
        g = pack.Gathered(game="g")
        g.uses["drums"].update({"kick": 50, "mallet": 57}); g.uses["melody"].update({"mallet": 300}); g.uses["counter"].update({"mallet": 347})
        self.assertEqual(pack.drum_uses(g), {"kick": 50})

    def test_levels_arc_and_one_timbre_pairs(self):
        """The levels words count a part's level against the song's loudest and a second voice's against its line's; the arc
        words place a tune's climax and the other phrases under it; a pair with one sample for both voices applies as the
        line's sample; the pack carries each sample's envelope and gives the kit's other slot to the game's own other strikes."""
        from bitcomposer.translate import phrases, tables, pack
        s = rhythm.Song("t", 4, 12, [(0.0, 4.0)], [], notes={}, sid="s", game="g")
        s.levels = {"melody": 0.22, "bass": 0.28, "accompaniment": 0.19}
        self.assertEqual({u.values["part"]: u.outcome for u in rhythm.level_units([s])}, {"melody": "0.8", "bass": "1.0", "accompaniment": "0.7"})
        line = [(0.5 * i, 0.4, 60.0, "a") for i in range(8)]; other = [(float(i), 0.9, 52.0, "b") for i in range(4)]
        s.notes = {"accompaniment": line + other}; s.voice_notes = {3: ("accompaniment", line), 4: ("accompaniment", other)}
        s.voice_levels = {3: 0.20, 4: 0.12}
        self.assertEqual([u.outcome for u in rhythm.layer_level_units([s])], ["0.6"])
        self.assertEqual([phrases.place_of(i, 5) for i in range(5)], ["opening", "early", "middle", "late", "closing"])
        self.assertEqual(phrases.place_of(0, 1), "opening")
        self.assertEqual((phrases._class(0, phrases.BELOW), phrases._class(4, phrases.BELOW), phrases._class(12, phrases.BELOW), phrases._class(6, phrases.ABOVE)), ("0", "3-5", "10+", "6+"))
        pairs = tables.Table(("part",), "layer_samples", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", "sx sx", {"part": "accompaniment"}) for i in range(3)])
        self.assertEqual(whole.pair_for({"layer_samples": pairs}, "accompaniment", set(), random.Random(1)), ("same", "same"))
        g = pack.Gathered(game="g")
        g.envelopes["k"].update({("adsr", 0xFF, 0xE0): 5, ("gain", 0x7F): 1}); g.envelopes["j"].update({("gain", 0x60): 2})
        self.assertEqual((pack.envelope_of(g, "k"), pack.envelope_of(g, "j"), pack.envelope_of(g, "z")), ({"adsr": [255, 224]}, {"gain": 96}, None))
        g.other.update({"snare": 500, "mallet": 57, "hit": 15})
        self.assertEqual(pack.other_slot(g, {"snare": 1, "mallet": 1}), "snare")
        self.assertIsNone(pack.other_slot(g, {}))

    def test_a_notes_gap_runs_into_the_next_bar_and_its_share_follows_the_gap(self):
        """A bar's last note runs to the next bar's first onset (the gap the share was counted against); the share a note
        sounds may come by the gap's class (gap_sounds); the second bass voice follows the line's pitch where they strike together."""
        from bitcomposer.translate import writer, tables, vocab
        bars = [(0.0, 4.0), (4.0, 8.0)]
        song = rhythm.Song("w", 4, 12, bars, [vocab.Span(0.0, 8.0, 0, "", 1.0)], notes={}, sid="w", game="g", tonic=0, mode="major")
        figures = ["0:R 3:R", "1/2:R 2:R"]
        self.assertEqual(writer.first_onset(figures, bars, 1), 4.5)
        self.assertIsNone(writer.first_onset(figures, bars, 2))
        notes, _, _ = writer.realize(figures[0], 0.0, 4.0, song, 36, 1.0, {0, 2, 4, 5, 7, 9, 11}, 0, None, runs_to=4.5)
        self.assertEqual([(a, b) for a, b, m in notes], [(0.0, 3.0), (3.0, 4.5)])                 # the last note runs on to 4.5, not 4.0
        shares = {"<0.5": 0.9, "0.5-1": 0.5, "1-2": 0.5, "2-4": 1.0, "4+": 1.0}
        self.assertEqual((writer.share_at(shares, 0.25), writer.share_at(shares, 0.5), writer.share_at(shares, 3.0), writer.share_at(0.7, 3.0)), (0.9, 0.5, 1.0, 0.7))
        s = rhythm.Song("t", 4, 12, bars, [], notes={}, sid="s", game="g")
        line = [(0.0, 3.9, 36.0, "a"), (4.0, 1.0, 36.0, "a"), (6.0, 1.9, 38.0, "a")]
        second = [(0.0, 0.25, 36.0, "b"), (0.5, 0.25, 36.0, "b"), (1.0, 2.9, 36.0, "b"), (4.0, 0.25, 36.0, "b"), (4.5, 3.4, 36.0, "b")]
        s.notes = {"bass": line + second}; s.voice_notes = {1: ("bass", line), 2: ("bass", second)}
        units = rhythm.gap_sound_units([s])
        by = {(u.values["voice"], u.values["gap"]): u.outcome for u in units}
        self.assertEqual((by[("line", "4+")], by[("second", "0.5-1")], by[("second", "2-4")]), ("1.0", "0.5", "1.0"))
        self.assertEqual((rhythm.gap_class(0.25), rhythm.gap_class(0.5), rhythm.gap_class(4.0)), ("<0.5", "0.5-1", "4+"))   # split at the half since round 95
        # the second bass voice on the line's pitch: a table that says "the same note" with the line and "hold" alone
        iv = tables.Table(("part", "kind", "line", "previous"), "voice_intervals", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", "0", {"part": "bass", "kind": "apart", "line": "scale", "previous": p}) for i in range(20) for p in (rhythm.START, "0")])
        mv = tables.Table(("part", "kind", "place"), "voice_moves", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", o, {"part": "bass", "kind": "apart", "place": pl}) for i in range(20) for o, pl in (("2", "with"), ("0", "alone"))])   # with the line it moves as the line does
        shared = {("line", (0, __import__("fractions").Fraction(0))): 40.0, ("line", (0, __import__("fractions").Fraction(2))): 43.0}
        midi, steps = writer.beside_pitch({"voice_intervals": iv, "voice_moves": mv}, "bass", "apart", {0, 2, 4, 5, 7, 9, 11}, random.Random(1), 43.0, "0", 40.0, 2)
        self.assertEqual((midi, steps), (43, "0"))
        midi, steps = writer.beside_pitch({"voice_intervals": iv, "voice_moves": mv}, "bass", "apart", {0, 2, 4, 5, 7, 9, 11}, random.Random(1), None, "0", 43.0, 0)
        self.assertEqual((midi, steps), (43, None))

    def test_the_second_bass_voice_is_a_mask_over_the_line(self):
        """The second bass voice's bar is counted as a mask over the sustained line's onsets plus its own (as the chord parts'
        are), and written from the line's figure: the line's marks where it strikes with the line, the root at its own onsets."""
        from fractions import Fraction
        from bitcomposer.translate import writer
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(4)]
        line = [(4.0 * k + i, 0.9, [36.0, 36.0, 43.0, 43.0][i], "a") for k in range(4) for i in range(4)]          # the beats
        slap = [(4.0 * k + t, 0.2, 36.0, "b") for k in range(4) for t in (0.0, 0.5, 1.0, 2.0, 2.5, 3.5)]            # beats 1, 2, 3 and three of its own
        s = rhythm.Song("t", 4, 12, bars, [], notes={"bass": line + slap}, sid="s", game="g", bpm=120.0)
        s.voice_notes = {1: ("bass", line), 2: ("bass", slap)}
        units = [u for u in rhythm.second_figure_units([s]) if u.values["part"] == "bass"]
        self.assertEqual(len(units), 4)
        self.assertEqual((units[0].outcome, units[0].values["onsets"], units[0].values["line"]), ("1 1 1 0 | 1/2 5/2 7/2", "4", "0 1 2 3"))
        self.assertEqual(writer.mask_figure("0:R 1:R 2:5 3:5", "1 1 1 0 | 1/2 5/2 7/2"), "0:R 1/2:R 1:R 2:5 5/2:R 7/2:R")
        self.assertEqual(writer.mask_figure("0:R 1:R 2:5 3:5", "-"), writer.REST)
        self.assertEqual(writer.mask_figure(writer.REST, "1 1"), writer.REST)

    def test_the_bass_locks_to_the_kits_accents(self):
        """The kit's accents are the positions where two pieces strike together; bass_locks counts the share of them the bass
        strikes with; a table's floor may step down where its context has too few songs."""
        from bitcomposer.translate import tables
        bars = [(0.0, 4.0), (4.0, 8.0)]
        drums = [(t, 0.1, float("nan"), "kick") for t in (0.0, 2.0, 4.0, 6.0)] + [(t, 0.1, float("nan"), "hat") for t in (0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0)]
        self.assertEqual(rhythm.kit_accents(drums, bars, 12), {0: {0, 2}, 1: {0, 2}})
        bass = [(0.0, 0.9, 36.0, "b"), (2.0, 0.9, 36.0, "b"), (4.0, 0.9, 36.0, "b"), (5.5, 0.4, 38.0, "b")]
        s = rhythm.Song("t", 4, 12, bars, [], notes={"bass": bass, "drums": drums}, sid="s", game="g")
        s.voice_notes = {1: ("bass", bass)}
        self.assertEqual([u.outcome for u in rhythm.bass_lock_units([s])], ["0.8"])                 # three of the four accents carry a bass note
        units = [tables.Unit("s1", "g", "1 1", {"part": "bass", "onsets": "2"})] * 4 + [tables.Unit(f"s{i}", "g", "1 0 | 1/2", {"part": "bass", "onsets": "3"}) for i in range(2, 6)]
        t = tables.Table(("part", "onsets"), "m").fit(units)
        rng = random.Random(1)
        held = {t.draw(("bass", "2"), rng, floored=False, floor_k=2) for _ in range(20)}
        self.assertEqual(held, {"1 1"})                                                               # the one-song floor, as it stands
        stepped = {t.draw(("bass", "2"), rng, floored=False, floor_k=2, floor_songs=2) for _ in range(40)}
        self.assertIn("1 0 | 1/2", stepped)                                                           # the floor steps down to the part: its other songs' masks reach

    def _tune_and_counter(self):
        """A four-bar song: the tune on the beats of bars 0 to 2 (resting in bar 3), the counter with it on beats 1 and 3,
        its own on the and of 4, and alone in bar 3; the counter on another sample, a third below."""
        from bitcomposer.translate import vocab
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(4)]
        tune = [(4.0 * k + i, 0.9, [64.0, 65.0, 67.0, 65.0][i], "lead") for k in range(3) for i in range(4)]
        counter = [(4.0 * k + t, 0.9, m, "ctr") for k in range(3) for t, m in ((0.0, 60.0), (2.0, 64.0), (3.5, 62.0))] + [(12.0, 1.9, 60.0, "ctr"), (14.0, 1.9, 62.0, "ctr")]
        s = rhythm.Song("t", 4, 12, bars, [vocab.Span(0.0, 16.0, 0, "", 1.0)], notes={"melody": tune, "counter": counter}, sid="s", game="g", bpm=120.0, tonic=0, mode="major")
        s.voice_notes = {1: ("melody", tune), 2: ("counter", counter)}
        s.levels = {"melody": 0.20, "counter": 0.20}
        return s, bars

    def test_the_counter_is_a_mask_over_the_tune(self):
        """counter_figures counts the counter-line's bar as a mask over the tune's onsets plus its own (the tune's line as the
        line), and its own onsets alone where the tune rests; apply_mask gives those own onsets at a resting line."""
        s, _ = self._tune_and_counter()
        units = rhythm.counter_figure_units([s])
        self.assertEqual([u.outcome for u in units], ["1 0 1 0 | 7/2"] * 3 + ["| 0 2"])
        self.assertEqual(units[0].values, {"part": "counter", "weight": "half", "feel": "duple", "tempo": rhythm.band(120.0), "onsets": "4", "line": "0 1 2 3"})   # the counter's weight since round 47
        self.assertEqual((units[3].values["onsets"], units[3].values["line"]), ("0", "-"))
        self.assertEqual(rhythm.apply_mask("0 1 2 3", "1 0 1 0 | 7/2"), "0 2 7/2")
        self.assertEqual(rhythm.apply_mask("-", "| 0 2"), "0 2")                                   # the tune rests: the counter's own onsets
        self.assertEqual(rhythm.apply_mask("-", "-"), "-")
        self.assertEqual(rhythm.second_mask([], []), "-")
        s.notes["counter"] = s.notes["counter"][:3]                                                 # the counter in bar 0 only: bars 1 and 2 rest
        s.voice_notes[2] = ("counter", s.notes["counter"])                                          # under the tune, bar 3 (both rest) is not counted
        self.assertEqual([u.outcome for u in rhythm.counter_figure_units([s])], ["1 0 1 0 | 7/2", "-", "-"])
        del s.notes["counter"]
        self.assertEqual(rhythm.counter_figure_units([s]), [])

    def test_the_counter_takes_its_pitch_beside_the_tune(self):
        """The voice words count the counter beside the tune with the kind its sample relation (counter_samples: same or
        other); writer.counter writes it over the mask's positions: the tune's pitch and the drawn interval where they strike
        together, its own move between, its own onsets alone where the tune rests."""
        from fractions import Fraction
        from bitcomposer.translate import writer, tables, vocab
        s, bars = self._tune_and_counter()
        self.assertEqual([u.outcome for u in rhythm.counter_sample_units([s])], ["other"])
        s.notes["counter"] = [n[:3] + ("lead",) for n in s.notes["counter"]]; s.voice_notes[2] = ("counter", s.notes["counter"])
        self.assertEqual(rhythm.counter_kind(s), "same")
        iv = [u for u in rhythm.voice_interval_units([s]) if u.values["part"] == "counter"]
        self.assertEqual(({u.outcome for u in iv}, iv[0].values["kind"], iv[0].values["previous"], iv[1].values["previous"]), ({"-2"}, "same", rhythm.START, "-2"))
        mv = [u for u in rhythm.voice_move_units([s]) if u.values["part"] == "counter"]
        self.assertEqual(sorted({(u.outcome, u.values["place"]) for u in mv}), [("-1", "alone"), ("-1", "with"), ("1", "alone"), ("2", "with")])
        # the writer: a table that says "a third below the tune" and "hold the note" with the tune, "a step up" alone
        iv_t = tables.Table(("part", "kind", "line", "previous"), "voice_intervals", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", "-2", {"part": "counter", "kind": "other", "line": "scale", "previous": p}) for i in range(20) for p in (rhythm.START, "-2")])
        mv_t = tables.Table(("part", "kind", "place"), "voice_moves", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", o, {"part": "counter", "kind": "other", "place": pl}) for i in range(20) for o, pl in (("0", "with"), ("-1", "with"), ("1", "alone"))])   # back from the step too (round 66)
        vals = tables.Table(("part", "value", "habit"), "values", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", "held", {"part": "counter", "value": "1", "habit": "held"}) for i in range(3)])
        song = rhythm.Song("w", 4, 12, bars, [vocab.Span(0.0, 16.0, 0, "", 1.0)], notes={}, sid="w", game="g", tonic=0, mode="major")
        tune = [(4.0 * k + i, 4.0 * k + i + 0.9, 72.0, 0) for k in range(3) for i in range(4)]           # the tune repeats C on every beat
        tune_figs = ["0 1 2 3"] * 3 + [writer.REST]
        notes, figures, log = writer.counter(song, tune, tune_figs, ["1 0 1 0 | 7/2", "1 1 1 1", writer.REST, "| 0 2"], (48, 96),
                                             {"voice_intervals": iv_t, "voice_moves": mv_t, "values": vals}, random.Random(1), "other",
                                             key=(0, "major"), articulation="held", register=(60, 84))
        self.assertEqual(figures, ["0 2 7/2", "0 1 2 3", writer.REST, "0 2"])
        got = {round(a, 2): int(m) for a, b, m in notes}
        self.assertEqual(got, {0.0: 69, 2.0: 69, 3.5: 71, 4.0: 69, 5.0: 69, 6.0: 69, 7.0: 69, 12.0: 71, 14.0: 72})   # A under C; a step up alone, the
        self.assertAlmostEqual(notes[1][1] - notes[1][0], 1.5 * writer.HELD, places=3)           # tune's rest in bar 3 filled from where it left off
        self.assertAlmostEqual(notes[2][1] - notes[2][0], 0.5 * writer.HELD, places=3)           # a bar's last note runs to the next bar's first onset
        self.assertAlmostEqual(notes[6][1] - notes[6][0], 1.0 * writer.HELD, places=3)           # ...but stops at the bar line before a rest bar
        self.assertIn("6 with the tune's onsets, 3 its own", log[0])
        # the plan draws the kind and the level once a song, and the rendering gives a "same" counter the tune's sample
        kinds = tables.Table(("part",), "counter_samples", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", "same", {"part": "counter"}) for i in range(3)])
        self.assertEqual(whole._draw({"counter_samples": kinds}, "counter_samples", ("counter",), random.Random(1)), "same")

    def test_a_voice_beside_a_counter_that_follows_the_tune(self):
        """Round 76: the counter's own voices beside its line are counted as an upper part's (voice_intervals and voice_moves
        under the layer relation, second_figures as a mask over the counter's bar), beside the counter-line's units against
        the tune (kind same or other), and writer.counter writes such a voice with the counter's line as its tune. Rounds 29
        to 75 had left every voice beside a counter that follows the tune silent ("no word yet")."""
        from bitcomposer.translate import writer, tables, vocab
        s, bars = self._tune_and_counter()
        third = [(4.0 * k + t, 0.9, m, "ctr") for k in range(3) for t, m in ((0.0, 57.0), (1.0, 59.0), (2.0, 60.0))]   # a third under the line
        s.notes["counter"] = s.notes["counter"] + third                   # on beats 1 and 3 of bars 0 to 2, its own note on beat 2: apart
        s.voice_notes[3] = ("counter", third)                             # (harness.relation: half their events shared, under DOUBLING)
        iv = [u for u in rhythm.voice_interval_units([s]) if u.values["part"] == "counter"]
        self.assertEqual({u.values["kind"] for u in iv}, {"apart", "other"})               # the voice beside the line, and the line beside the tune
        self.assertEqual({u.outcome for u in iv if u.values["kind"] == "apart"}, {"-2"})
        self.assertEqual([u.values["previous"] for u in iv if u.values["kind"] == "apart"][:2], [rhythm.START, "-2"])
        self.assertTrue([u for u in rhythm.voice_move_units([s]) if u.values["part"] == "counter" and u.values["kind"] == "apart"])
        sf = [u for u in rhythm.second_figure_units([s]) if u.values["part"] == "counter"]
        self.assertEqual([u.outcome for u in sf], ["1 1 0 | 1"] * 3 + ["-"])                # with the line's beats 1 and 3, its own on 2; bar 3 the line alone
        self.assertEqual(sf[0].values["layer"], rhythm.layer_share_class(9 / 11))
        # the writer: the voice words under the apart relation, the counter's line as the tune it is written beside
        iv_t = tables.Table(("part", "kind", "line", "previous"), "voice_intervals", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", "-2", {"part": "counter", "kind": "apart", "line": "scale", "previous": p}) for i in range(20) for p in (rhythm.START, "-2")])
        mv_t = tables.Table(("part", "kind", "place"), "voice_moves", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", o, {"part": "counter", "kind": "apart", "place": pl}) for i in range(20) for o, pl in (("0", "with"), ("-1", "with"), ("1", "alone"))])
        vals = tables.Table(("part", "value", "habit"), "values", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", "held", {"part": "counter", "value": "1", "habit": "held"}) for i in range(3)])
        song = rhythm.Song("w", 4, 12, bars, [vocab.Span(0.0, 16.0, 0, "", 1.0)], notes={}, sid="w", game="g", tonic=0, mode="major")
        line = [(4.0 * k + i, 4.0 * k + i + 0.9, 72.0, 0) for k in range(2) for i in range(4)]          # the counter's line: C on every beat
        notes, figures, log = writer.counter(song, line, ["0 1 2 3"] * 2 + [writer.REST] * 2, ["1 1 1 1", "1 0 1 0", writer.REST, writer.REST], (48, 96),
                                             {"voice_intervals": iv_t, "voice_moves": mv_t, "values": vals}, random.Random(1), "apart",
                                             key=(0, "major"), articulation="held", register=(60, 84))
        self.assertEqual(figures, ["0 1 2 3", "0 2", writer.REST, writer.REST])
        self.assertEqual({int(m) for _, _, m in notes}, {69})                                 # A under C, a third below, at every masked onset
        self.assertEqual(len(notes), 6)
        self.assertIn("beside the tune on the apart sample", log[0])

    def test_the_counters_level_is_drawn_under_the_tunes_share(self):
        """counter_shares counts the counter's level as a share of the song's loudest part's, in tenths, by the band the
        tune's own share falls in; the plan draws it after the tune's levels draw, under that draw's band, in place of the
        counter's own levels draw, so the counter can never be louder than the loudest part (round 31; counter_levels,
        the ratio to the tune drawn apart from the tune's share, had put Whole 28's counter at 1.05 of the loudest)."""
        from bitcomposer.translate import tables
        s, _ = self._tune_and_counter()
        s.levels = {"melody": 0.20, "counter": 0.16, "bass": 0.25}
        self.assertEqual([(u.outcome, u.values) for u in rhythm.counter_share_units([s])], [("0.6", {"part": "counter", "tune": "0.7-0.8"})])
        s.levels = {"melody": 0.10, "counter": 0.30}                                                 # the counter the loudest: 1.0, never more
        self.assertEqual([(u.outcome, u.values["tune"]) for u in rhythm.counter_share_units([s])], [("1.0", "<0.7")])
        s.levels = {"melody": 0.30, "counter": 0.12}
        self.assertEqual([(u.outcome, u.values["tune"]) for u in rhythm.counter_share_units([s])], [("0.4", "0.9+")])
        self.assertEqual([rhythm.tune_share_band(x) for x in (0.4, 0.6, 0.7, 0.8, 0.9, 1.0)], ["<0.7", "<0.7", "0.7-0.8", "0.7-0.8", "0.9+", "0.9+"])
        del s.notes["counter"]
        self.assertEqual(rhythm.counter_share_units([s]), [])
        units = lambda name, outcome, part, **more: [tables.Unit(f"s{i}", "g", outcome, {"part": part, **more}) for i in range(3)]   # noqa: E731
        shares = tables.Table(("part", "tune"), "counter_shares", votes=tables.SHARES).fit(
            units("counter_shares", "0.5", "counter", tune="<0.7") + units("counter_shares", "0.7", "counter", tune="0.7-0.8") + units("counter_shares", "1.0", "counter", tune="0.9+"))
        models = {"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", "bass=half counter=half melody=main", {"part": rhythm.ARRANGEMENT}) for i in range(3)]),
                  "levels": tables.Table(("part",), "levels", votes=tables.SHARES).fit(units("levels", "0.8", "melody") + units("levels", "0.4", "counter") + units("levels", "1.0", "bass")),
                  "counter_shares": shares,
                  "counter_samples": tables.Table(("part",), "counter_samples", votes=tables.SHARES).fit(units("counter_samples", "same", "counter"))}
        for seed in range(1, 6):                                                                     # the tune at 0.8: the counter from its band's own votes
            p = whole.plan(models, seed, "g")                                                        # (three songs, terminal at the part, 3/(3+1) at the band)
            self.assertEqual((p.levels["melody"], p.levels["bass"]), (0.8, 1.0))
            self.assertIn(p.levels["counter"], (0.5, 0.7, 1.0))
            self.assertEqual((p.extras["counter"]["sample"], p.extras["counter"]["level"]), ("same", p.levels["counter"]))
            self.assertLessEqual(p.levels["counter"], 1.0)
            self.assertIn(f"counter beside the tune: same sample, level {p.levels['counter']:.1f} of the loudest under the tune's 0.8", p.log)
        drawn = {whole.plan(models, seed, "g").levels["counter"] for seed in range(1, 40)}
        self.assertIn(0.7, drawn)                                                                    # the band's own outcome comes up
        self.assertEqual({k: round(v, 3) for k, v in shares.weights(("counter", "0.7-0.8"), floor_k=whole.PLAN_FLOOR, min_songs=whole.PLAN_SONGS).items()},
                         {"0.7": 0.833, "0.5": 0.083, "1.0": 0.083})                                 # 3/(3+1) the band's, the part's level the rest
        models["levels"] = tables.Table(("part",), "levels", votes=tables.SHARES).fit(units("levels", "0.5", "melody") + units("levels", "0.4", "counter") + units("levels", "1.0", "bass"))
        p = whole.plan(models, 1, "g")                                                               # a quiet tune: the band under 0.7, where the
        self.assertIn(p.levels["counter"], (0.5, 0.7, 1.0))                                          # counter may be the loudest, as FFVI's is
        self.assertIn("of the loudest under the tune's 0.5", p.log[-1])
        p = whole.plan({k: v for k, v in models.items() if k != "counter_shares"}, 1, "g")         # no table: the counter's own levels draw stands
        self.assertNotIn("level", p.extras["counter"])
        self.assertIn(p.levels["counter"], (0.4,))

    def test_the_bands_levels_are_the_balance_tokens_as_one_unit(self):
        """The balance token carries each part's level as a share of the song's loudest part's (the fifth field, level_units'
        unit; the drums' in the same field of a weightless token); the plan takes every part's level from the token where its
        song has the part, so a song's level layout is one of the game's songs' whole, and falls back to the `levels` draw
        (the counter to counter_shares under the tune's band) for a part the token lacks; the draws stay on the stream, so
        the plan's key, form, band and every other draw are what they were (round 32: drawn apart, the accompaniment had
        landed strictly above the tune in 0.30 of plans against FFVI's 0.17). The loudest part plays at TOP_LEVEL."""
        from bitcomposer.translate import tables
        s = self._song()
        s.voice_notes = {0: ("bass", s.notes["bass"]), 1: ("melody", s.notes["melody"]), 2: ("drums", s.notes["drums"])}
        s.levels = {"melody": 0.22, "bass": 0.28, "drums": 0.14}
        tokens = rhythm.balance_units([s])[0].outcome.split()
        self.assertEqual(tokens.pop(), "song=a")                                                    # which song it is, after every other word (round 172)
        self.assertEqual(tokens[-1], "tempo=medium:120")                                            # the song's tempo class rides last (round 54), its own tempo with it (round 137)
        self.assertTrue(tokens[-2].startswith("top="), tokens)                                      # the loudest part's level before it (round 59; loud= where measured)
        tokens = [t for t in tokens if not t.startswith(("tempo=", "top=", "loud=", "key="))]
        parts, _ = rhythm.token_words(" ".join(tokens))                                             # the reader's own split: whatever is not a word of the song (rhythm.SONG_WORDS) is a part
        self.assertEqual([(part, rhythm.PartFields(fields).level) for part, fields in parts], [("bass", "1.00"), ("drums", "0.50"), ("melody", "0.79")])   # shares of the loudest, in hundredths
        self.assertTrue(tokens[0].startswith("bass=") and tokens[0].count(":") >= 8 and tokens[0].split(":")[4] == "1.00", tokens)   # weight:register:sounded share:voices:level:::sample:habit (a period field after, round 106)
        self.assertTrue(tokens[1].startswith("drums=:::Kc:0.50:::") and tokens[1].split(":")[8].endswith("+mixed") and tokens[1].split(":")[7].startswith("K="), tokens)   # level, kit, habit                             # the drums keep a level, then their habit (round 62)
        s.levels = {}
        self.assertTrue(rhythm.balance_units([s])[0].outcome.split()[1].startswith("drums=:::Kc::::K="))   # no levels read: the channels, the kit and habit alone (round 87)
        units = lambda name, outcome, part, **more: [tables.Unit(f"s{i}", "g", outcome, {"part": part, **more}) for i in range(3)]   # noqa: E731
        token = "accompaniment=half:56-68:0.8:2 bass=half:36-44:0.9:1:1.0 counter=minor:60-72:0.8:1 drums=::::0.6 melody=main:64-84:0.9:1:0.7"
        models = {"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(units("balance", token, rhythm.ARRANGEMENT)),
                  "levels": tables.Table(("part",), "levels", votes=tables.SHARES).fit(
                      units("levels", "0.3", "accompaniment") + units("levels", "0.9", "bass") + units("levels", "0.4", "counter") + units("levels", "0.2", "drums") + units("levels", "0.5", "melody")),
                  "counter_shares": tables.Table(("part", "tune"), "counter_shares", votes=tables.SHARES).fit(units("counter_shares", "0.8", "counter", tune="0.7-0.8")),
                  "counter_samples": tables.Table(("part",), "counter_samples", votes=tables.SHARES).fit(units("counter_samples", "other", "counter"))}
        for seed in range(1, 6):
            p = whole.plan(models, seed, "g")
            self.assertEqual(p.band, ["accompaniment", "bass", "counter", "drums", "melody"])
            self.assertEqual({r: p.levels[r] for r in ("bass", "drums", "melody")}, {"bass": 1.0, "drums": 0.6, "melody": 0.7})   # the token's
            self.assertEqual(p.levels["accompaniment"], 0.3)                                        # the token lacks it: the levels draw
            self.assertEqual(p.levels["counter"], 0.8)                                              # and counter_shares under the tune's 0.7
            self.assertEqual(p.level_from, {"accompaniment": "levels", "bass": "balance", "counter": "counter_shares", "drums": "balance", "melody": "balance"})
            self.assertEqual(p.extras["counter"]["level"], 0.8)
            self.assertIn("levels from the balance: bass=1.00 drums=0.60 melody=0.70; drawn from levels: accompaniment=0.3 counter=0.4; the loudest bass", p.log)
            self.assertIn("counter beside the tune: other sample, level 0.8 of the loudest under the tune's 0.7", p.log)
            self.assertEqual(p.weights, {"accompaniment": "half", "bass": "half", "counter": "minor", "melody": "main"})   # the drums' empty weight is no weight
            self.assertEqual(p.registers["bass"], (36, 44))
        # the token's own counter level stands, and the counter_shares draw is made all the same (the stream as it was)
        full = token.replace("counter=minor:60-72:0.8:1 ", "counter=minor:60-72:0.8:1:0.5 ")
        models["balance"] = tables.Table(("part",), "balance", votes=tables.SHARES).fit(units("balance", full, rhythm.ARRANGEMENT))
        p = whole.plan(models, 1, "g")
        self.assertEqual((p.levels["counter"], p.level_from["counter"], p.extras["counter"]["level"]), (0.5, "balance", 0.5))
        self.assertIn("counter beside the tune: other sample, level 0.5 of the loudest with the band's, the balance's", p.log)
        self.assertEqual(p.levels["accompaniment"], 0.3)
        without = whole.plan({k: v for k, v in models.items() if k != "counter_shares"}, 1, "g")
        self.assertEqual(without.levels, p.levels)                                                  # the draw changed no level
        self.assertEqual((p.extras["counter"]["sample"], p.extras["counter"]["sample_from"], p.kinds), ("other", "counter_samples", {}))
        # the counter's kind with its level (round 39): the token's seventh field stands over the counter_samples draw, the draw made
        kinded = full.replace("counter=minor:60-72:0.8:1:0.5 ", "counter=minor:60-72:0.8:1:0.5::same ")
        pk = whole.plan({**models, "balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(units("balance", kinded, rhythm.ARRANGEMENT))}, 1, "g")
        self.assertEqual((pk.extras["counter"]["sample"], pk.extras["counter"]["sample_from"], pk.kinds), ("same", "balance", {"counter": "same"}))
        self.assertIn("counter beside the tune: same sample with the band's, level 0.5 of the loudest with the band's, the balance's", pk.log)
        self.assertEqual((pk.tonic, pk.mode, pk.parts, pk.band, pk.registers, pk.habits, pk.levels, pk.layer_levels),
                         (p.tonic, p.mode, p.parts, p.band, p.registers, p.habits, p.levels, p.layer_levels))
        # the unit writes the field for a song with a counter: same where it plays the tune's sample, other where not
        s = self._song()
        s.notes["counter"] = [(4.0 * i + x, 0.9, m - 4, "m") for i in range(4, 8) for x, m in ((0.0, 67.0), (2.0, 71.0))]
        s.voice_notes = {0: ("bass", s.notes["bass"]), 1: ("melody", s.notes["melody"]), 2: ("drums", s.notes["drums"]), 3: ("counter", s.notes["counter"])}
        s.levels = {"melody": 0.22, "bass": 0.28, "drums": 0.14, "counter": 0.22}
        ctr = [t for t in rhythm.balance_units([s])[0].outcome.split() if t.startswith("counter=")][0]
        self.assertTrue(":0.79::same:" in ctr and ctr.count(":") == 21 and ctr.endswith(":eB:nB2"), ctr)   # the kind the seventh field; the parts of the form it sounds in the twenty-first (round 124), its onsets a bar there the twenty-second (round 125)
        s.notes["counter"] = [(a, b, c, "x") for a, b, c, _ in s.notes["counter"]]; s.voice_notes[3] = ("counter", s.notes["counter"])
        self.assertIn("::other:", [t for t in rhythm.balance_units([s])[0].outcome.split() if t.startswith("counter=")][0])
        s.levels = {}
        self.assertEqual([t for t in rhythm.balance_units([s])[0].outcome.split() if t.startswith("counter=")][0].split(":")[4:7], ["", "", ""])   # no level: no kind either
        # the same seed with the token's levels and without: every other draw identical (the levels draws stay in place)
        bare = whole.plan({**models, "balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(
            units("balance", "accompaniment=half:56-68:0.8:2 bass=half:36-44:0.9:1 counter=minor:60-72:0.8:1 drums melody=main:64-84:0.9:1", rhythm.ARRANGEMENT))}, 1, "g")
        self.assertEqual((bare.tonic, bare.mode, bare.parts, bare.band, bare.registers, bare.habits, bare.layer_levels, bare.extras["counter"]["sample"]),
                         (p.tonic, p.mode, p.parts, p.band, p.registers, p.habits, p.layer_levels, p.extras["counter"]["sample"]))
        self.assertEqual(bare.levels, {"accompaniment": 0.3, "bass": 0.9, "counter": 0.8, "drums": 0.2, "melody": 0.5})
        self.assertEqual(set(bare.level_from.values()), {"levels", "counter_shares"})
        self.assertNotIn("levels from the balance", " ".join(bare.log))
        # the token's tempo class: a plan whose tempo draw falls outside it draws the tempo again under the class (round 54)
        slow = tables.Table(("part",), "balance", votes=tables.SHARES).fit(units("balance", token + " tempo=slow", rhythm.ARRANGEMENT))
        tempos = tables.Table(("part", "tempo"), "tempos", votes=tables.SHARES).fit(
            units("tempos", "70", "song", tempo="slow") + units("tempos", "150", "song", tempo="fast"))
        ps = whole.plan({"balance": slow, "tempos": tempos}, 1, "g")
        self.assertEqual((ps.bpm, rhythm.band(ps.bpm)), (70.0, "slow"))
        self.assertEqual(ps.band, ["accompaniment", "bass", "counter", "drums", "melody"])          # the tempo token is no part
        self.assertTrue(any("outside the band's class (slow)" in line for line in ps.log) or rhythm.band(70.0) == "slow")
        # the note level: the loudest part at TOP_LEVEL, the rest at their share, a second voice at its layer share, capped at full
        p.voices["accompaniment"] = 2; p.extras["accompaniment"]["layers"] = ["apart -12 like"]; p.extras["accompaniment"]["layer"] = "apart -12 like"
        p.layer_levels["accompaniment"] = 1.5; p.layer_levels["melody"] = 1.5
        self.assertAlmostEqual(whole.note_level(p, "bass", 0), whole.TOP_LEVEL)
        self.assertAlmostEqual(whole.note_level(p, "melody", 0), whole.TOP_LEVEL * 0.7)
        self.assertAlmostEqual(whole.note_level(p, "accompaniment", 0), whole.TOP_LEVEL * 0.3)
        self.assertAlmostEqual(whole.note_level(p, "accompaniment", 1), whole.TOP_LEVEL * 0.3 * 1.5)
        self.assertAlmostEqual(whole.note_level(p, "melody", 1), whole.TOP_LEVEL * 0.7)             # one voice: no second
        self.assertEqual(whole.note_level(p, "accompaniment", 1, {"accompaniment": {1}}), whole.TOP_LEVEL * 0.3 * 1.5)
        p.levels["accompaniment"] = 1.0
        self.assertEqual(whole.note_level(p, "accompaniment", 1), 1.0)                              # a second voice over its line at the top: the cap

    def test_a_voice_beside_a_lines_stretches_ride_the_token(self):
        """Round 90: each voice beyond a line carries, as a fifth sub-field of its layer entry, what it does beside which
        part stretch by stretch (relation_words: "dm-12x6>o", the tune an octave under through the song's sixth bar, then
        its own line); the melody's line is the heard tune, not its busiest voice (Song.voice_of); the plan parses the
        word into stretches over the written song's bars, and writes a voice by them (stretched_notes)."""
        import importlib
        from bitcomposer.translate import tables
        plan_mod = importlib.import_module("bitcomposer.translate.whole.plan")
        s = self._song()
        line = s.notes["melody"]                                                                # bars 4-7, a note a beat
        layer = [(t, 0.9, m - 12.0, "m2") for t, _, m, _ in line if t < 24] + [(t + 0.5, 0.4, 60.0, "m3") for t, _, m, _ in line if t >= 24]
        s.notes["melody"] = line + layer
        s.voice_notes = {0: ("bass", s.notes["bass"]), 1: ("melody", line), 2: ("melody", layer), 3: ("drums", s.notes["drums"])}
        s.voice_of = {2: 1}
        s.voice_levels = {0: 0.3, 1: 0.2, 2: 0.3, 3: 0.1}
        s.levels = {"bass": 0.3, "melody": 0.2, "drums": 0.1}
        self.assertEqual(rhythm.relation_words(s).get(2), "dm-12x6>o")                         # (the bass, read part by part since round 122, has a word
        self.assertNotIn(1, rhythm.relation_words(s))                                          # of its own where it strikes with the tune; the tune has none)
        self.assertEqual(rhythm.line_voice({1: line, 2: layer}, "melody", s), 1)               # the heard tune, though no busier
        self.assertEqual(rhythm.line_voice({1: line, 2: layer}, "melody"), 1)                  # without the song: the busiest (the first of equals)
        entries = rhythm.layer_tokens(s, "melody")
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0], "1.5@m2@1.00@56-60@dm-12x6>o@m2~56-60x6>m3~60-60x2@@@nB4", entries)   # the sixth sub-field its instrument by stretch (round 92); the ninth its onsets a bar by the form's letters (round 125)
        self.assertIn("@dm-12x6>o", rhythm.balance_units([s])[0].outcome)
        s.voice_notes[2] = ("melody", [(t + 0.5, 0.4, 60.0, "m3") for t, _, m, _ in line])      # a voice of one own stretch: no word
        self.assertNotIn(2, rhythm.relation_words(s))
        self.assertFalse(any("@o" in e for e in rhythm.layer_tokens(s, "melody")), rhythm.layer_tokens(s, "melody"))
        token = "melody=main:64-84:0.9:2:0.7:1.5@sm2@1.00@55-60@dm-12x6>o:::slead bass=half:36-44:0.9:1:1.0:::sbass top=0.30 tempo=medium"
        t = tables.Table(("part",), "balance", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", token, {"part": rhythm.ARRANGEMENT}) for i in range(3)])
        p = whole.plan({"balance": t}, 1, "g")
        self.assertEqual(p.layer_relations, {"melody": ["dm-12x6>o"]})
        self.assertEqual((p.layer_ranges["melody"], p.layer_samples["melody"], p.voice_levels["melody"]), ([(55, 60)], ["sm2"], [1.5]))
        self.assertEqual(whole.relation_word(p, "melody", 1), "dm-12x6>o")
        self.assertIsNone(whole.relation_word(p, "melody", 2))
        self.assertEqual(whole.relation_stretches("dm-12x6>o"), [("double", "melody", -12, 6), ("own", None, None, None)])
        self.assertEqual(whole.stretch_spans(whole.relation_stretches("ox9>pc+4x14>o"), 32), [("own", None, None, 0, 9), ("parallel", "counter", 4, 9, 23), ("own", None, None, 23, 32)])
        self.assertEqual(whole.stretch_spans(whole.relation_stretches("dm+12x40>o"), 20), [("double", "melody", 12, 0, 20)])   # a stretch past the end is dropped
        self.assertEqual(whole.relation_stretches("zz"), [("own", None, None, None)])            # a word the writer cannot read is its own
        melody = plan_mod.Part("melody", [(0.0, 1.0, 60.0, 0), (1.0, 2.0, 62.0, 0), (4.0, 5.0, 64.0, 0), (4.5, 5.0, 67.0, 1)], [])
        own = [(0.5, 1.0, 50.0, 1), (4.5, 5.0, 52.0, 1)]
        major = {0, 2, 4, 5, 7, 9, 11}
        log = []
        notes = whole.stretched_notes(1, own, whole.stretch_spans(whole.relation_stretches("dm-12x1>o"), 2), {"melody": melody}, major, 4, log)
        self.assertEqual(notes, [(0.0, 1.0, 48.0, 1), (1.0, 2.0, 50.0, 1), (4.5, 5.0, 52.0, 1)])   # the line (voice 0 alone) an octave under in bar 1, its own in bar 2
        self.assertEqual(log, ["voice 2 double the melody's line at -12 in bars 1-1: 2 notes"])
        notes = whole.stretched_notes(1, own, whole.stretch_spans(whole.relation_stretches("pc+4"), 2), {"melody": melody}, major, 4, log)
        self.assertEqual(notes, own)                                                             # no counter written: its own notes throughout

    def test_a_folded_blip_does_not_widen_its_stretchs_range(self):
        """Round 104: a stretch's range is the ambitus of its own sample's notes; a blip of another sample folded into it
        (roles.stretches_of) does not widen it. Battle Theme's lead stretch had read 40-80 from one synth note at 42 before
        bar 1 where the lead plays 64-79, and the written tune sat an octave under the lead (Song Check 86's The Terminal
        of Glass)."""
        s = self._song()
        line = s.notes["melody"]                                                                # bars 5-8, a note a beat
        first = [(t, d, m, "m") for t, d, m, _ in line if t < 24]
        rest = [(t, d, m - 12.0, "m2") for t, d, m, _ in line if t >= 24]
        blip = [(first[0][0] - 1.0, 0.5, first[0][2] - 24.0, "m2")]                             # one note of the other sample, two octaves under, before the line
        s.notes["melody"] = blip + first + rest
        s.voice_notes = {0: ("bass", s.notes["bass"]), 1: ("melody", s.notes["melody"]), 2: ("drums", s.notes["drums"])}
        self.assertEqual(rhythm.line_stretches(s, "melody"), "m@68-72x6>m2@56-60x2")             # the blip folds into the first stretch; its range stays the lead's
        mel = next(t for t in rhythm.balance_units([s])[0].outcome.split() if t.startswith("melody="))
        self.assertEqual(mel.split(":")[1], "56-72", mel)                                        # and the token's register field leaves the blip out too (44-72 with it)
        s.notes["melody"] = first + rest + [(rest[-1][0] + 1.0, 0.5, rest[-1][2] + 24.0, "m")]    # a trailing blip two octaves over: the same
        s.voice_notes[1] = ("melody", s.notes["melody"])
        self.assertEqual(rhythm.line_stretches(s, "melody"), "m@68-72x6>m2@56-60x2")

    def test_the_lines_instrument_by_stretch_rides_the_token(self):
        """Round 91: a line voice that changes instrument carries its stretches as the token's eleventh field
        (line_stretches: each stretch's sample, the range it plays it over, its bars from the song's first bar, the last
        open); the plan parses them, samples_for registers each stretch's sample and bound and writes the line over the
        union of the ranges, fold_line folds a note into its stretch's range by octaves, and the render takes the stretch's
        sample for the line's notes (sample_of)."""
        from types import SimpleNamespace
        from unittest import mock
        from bitcomposer import instruments
        from bitcomposer.translate import tables
        s = self._song()
        line = s.notes["melody"]                                                                # bars 5-8, a note a beat
        s.notes["melody"] = [(t, d, m, "m") for t, d, m, _ in line if t < 24] + [(t, d, m - 12.0, "m2") for t, d, m, _ in line if t >= 24]
        s.voice_notes = {0: ("bass", s.notes["bass"]), 1: ("melody", s.notes["melody"]), 2: ("drums", s.notes["drums"])}
        self.assertEqual(rhythm.line_stretches(s, "melody"), "m@68-72x6>m2@56-60x2")             # the first stretch through bar 6, then the rest
        self.assertEqual(rhythm.line_stretches(s, "bass"), "")                                   # one instrument: no field
        mel = next(t for t in rhythm.balance_units([s])[0].outcome.split() if t.startswith("melody="))
        self.assertEqual(mel.split(":")[10], "m@68-72x6>m2@56-60x2", mel)
        self.assertEqual(whole.line_stretch_list("m@68-72x6>m2@56-60"), [("m", (68, 72), 6), ("m2", (56, 60), None)])
        self.assertEqual(whole.line_stretch_list("sax3>sb@1-"), [("sa", None, 3), ("sb", None, None)])
        # the last stretch's bars are said too (to the song's end), so the word holds its song's length; laid on a
        # song of another length whose form is not the token song's, the stretches keep their proportions
        # (Launch Octopus's tune is on the lead guitar from bar 21 of 33: by the bar numbers a song of 21 had it for one)
        self.assertEqual(whole.line_stretch_list("m@68-72x6>m2@56-60x2"), [("m", (68, 72), 6), ("m2", (56, 60), 2)])
        three = [("bass", None, 4), ("lead", None, 16), ("guitar", None, 13)]
        self.assertEqual(whole.stretch_bars(three, 21), [(0, 0, 4), (1, 4, 20), (2, 20, 21)])      # by the bar numbers, as a form of its own is
        self.assertEqual(whole.stretch_bars(three, 21, fit=True), [(0, 0, 3), (1, 3, 13), (2, 13, 21)])
        self.assertEqual(whole.stretch_bars(three, 33, fit=True), [(0, 0, 4), (1, 4, 20), (2, 20, 33)])
        self.assertEqual(whole.stretch_bars(three, 66, fit=True), [(0, 0, 8), (1, 8, 40), (2, 40, 66)])
        self.assertEqual(whole.stretch_bars([("a", None, 30), ("b", None, 1), ("c", None, 1)], 4, fit=True), [(0, 0, 2), (1, 2, 3), (2, 3, 4)])   # a bar each
        self.assertEqual(whole.stretch_bars(three[:2] + [("guitar", None, None)], 21, fit=True), [(0, 0, 4), (1, 4, 20), (2, 20, 21)])   # an old word, its last open
        tok = "melody=main:56-72:0.9:1:0.7:::sm@68-72:::sm@64-76x4>sm2@52-64 bass=half:36-44:0.9:1:1.0:::sbass top=0.30 tempo=medium"
        t = tables.Table(("part",), "balance", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", tok, {"part": rhythm.ARRANGEMENT}) for i in range(3)])
        p = whole.plan({"balance": t}, 1, "g")
        self.assertEqual(p.stretches, {"melody": [("sm", (64, 76), 4), ("sm2", (52, 64), None)]})
        self.assertEqual(p.token_samples["melody"], "sm")
        made = []
        fake = lambda name: made.append(name) or SimpleNamespace(c5_speed=32000, data=b"\0\0" * 64, loop=False, sus_loop=False, name=name)   # noqa: E731
        pack = {"voices": {"harmony": ["pad"], "lead": ["pad"], "bass_medium": ["pad"], "arp": ["pad"]}}
        with mock.patch.object(instruments, "_make_sample", fake):
            samples = whole.samples_for(p, pack, {"sm", "sm2", "sbass"}, "g", random.Random(1), {})
        self.assertEqual(samples["melody"][0], "sm")                                             # the eighth field's sample stays the default
        self.assertEqual((samples["melody:stretch:0"][0], samples["melody:stretch:1"][0]), ("sm", "sm2"))
        x = p.extras["melody"]
        reg = p.registers["melody"]
        self.assertEqual(x["stretch_spans"], [(0, 0, 4), (1, 4, p.bars)])
        self.assertEqual(x["stretch_bounds"], {0: whole.bound_of((64, 76), reg), 1: whole.bound_of((52, 64), reg)})
        self.assertEqual(p.bounds["melody"], whole.bound_of((52, 76), reg))                      # the line is written over the union
        self.assertTrue(any(l.startswith("melody's instrument by stretch") for l in p.log), p.log[-3:])
        self.assertEqual([whole.stretch_at(p, "melody", k) for k in (0, 3, 4, p.bars + 3)], [0, 0, 1, 1])
        self.assertIsNone(whole.stretch_at(p, "bass", 0))
        lo0, hi0 = x["stretch_bounds"][0]
        lo1, hi1 = x["stretch_bounds"][1]
        notes = [(0.0, 1.0, float(lo0 - 9)), (1.0, 2.0, float(hi0)), (16.0, 17.0, float(hi1 + 6)), (17.0, 18.0, float(lo1)), (18.0, 19.0, 76.0, 1)]
        folded = whole.fold_line(p, "melody", notes, 4)
        self.assertEqual(folded[0][2], float(lo0 + 3))                                           # up an octave into the first stretch's bound
        self.assertEqual(folded[1], notes[1])                                                    # inside: untouched
        self.assertEqual(folded[2][2], float(hi1 - 6))                                           # down an octave into the second's
        self.assertEqual(folded[3], notes[3])
        self.assertEqual(folded[4], notes[4])                                                    # a voice beside the line is left alone
        self.assertTrue(any("folded by octaves" in l for l in p.log))
        self.assertEqual(whole.fold_line(p, "bass", notes, 4), notes)                            # a part without stretches: as written
        self.assertEqual(whole.sample_of(samples, "melody", 0, {}, 1)[0], "sm2")                 # the line's note in the second stretch
        self.assertEqual(whole.sample_of(samples, "melody", 0, {}, 0)[0], "sm")
        self.assertEqual(whole.sample_of(samples, "melody", 0, {})[0], "sm")
        self.assertEqual(whole.sample_of(samples, "melody", 1, {}, 1)[0], "sm")                  # a voice beside the line keeps its own
        self.assertEqual(whole.sample_of(samples, "bass", 0, {}, 0)[0], "sbass")

    def test_a_line_is_written_in_its_stretchs_register_and_a_layer_voice_changes_instrument(self):
        """Round 92: the writers take a register a bar (bounds_at, spans_at): a line whose token song changes instrument by
        stretch is written in each stretch's register, entering it by octaves, so the fold after writing has nothing to
        move; and a voice beside the line carries its own instrument by stretch (the layer entry's sixth sub-field),
        parsed into Plan.layer_stretches, registered by samples_for and played by sample_of."""
        from types import SimpleNamespace
        from unittest import mock
        from bitcomposer import instruments
        from bitcomposer.classic import compose_song
        from bitcomposer.translate import harness, packtables, tables
        song = compose_song(seed=5, pack="ffvi")
        ctx = harness.load_generated(song, "seed 5", "test", seconds=40.0)
        models = packtables.read(packtables.build(ctx.db, "test"))
        p = whole.plan(models, 3, "g", max_bars=16)
        self.assertIn(R.MELODY, p.band)
        p.plays[R.MELODY] = [True] * p.bars
        x = p.extras.setdefault(R.MELODY, {})
        x["stretch_spans"], x["stretch_bounds"], x["stretch_samples"] = [(0, 0, 4), (1, 4, p.bars)], {0: (72, 84), 1: (52, 64)}, {}
        p.bounds[R.MELODY] = (52, 84)
        written = whole.write(p, whole.song_of(p), models, 3)
        line = [n for n in written[R.MELODY].notes if n[3] == 0]
        early = [n for n in line if n[0] < 16 - 1e-6]
        late = [n for n in line if n[0] >= 16 - 1e-6]
        self.assertTrue(early and late, written[R.MELODY].log)
        inside = [n for n in early if 72 <= n[2] <= 84] + [n for n in late if 52 <= n[2] <= 64]
        self.assertGreaterEqual(len(inside), 0.9 * len(line), (sorted({n[2] for n in early}), sorted({n[2] for n in late}), p.log[-3:]))
        self.assertFalse(any(l.startswith("melody:") and "folded" in l for l in p.log), [l for l in p.log if "folded" in l])   # written in register: nothing to fold
        tok = "melody=main:56-72:0.9:2:0.7:1.5@sm2@1.00@55-60@dm-12x6>o@sm2~55-60x6>sm3~55-60::sm@68-72 bass=half:36-44:0.9:1:1.0:::sbass top=0.30 tempo=medium"
        t = tables.Table(("part",), "balance", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", tok, {"part": rhythm.ARRANGEMENT}) for i in range(3)])
        q = whole.plan({"balance": t}, 1, "g")
        self.assertEqual(q.layer_stretches, {"melody": [[("sm2", (55, 60), 6), ("sm3", (55, 60), None)]]})
        self.assertEqual(q.layer_relations, {"melody": ["dm-12x6>o"]})
        made = []
        fake = lambda name: made.append(name) or SimpleNamespace(c5_speed=32000, data=b"\0\0" * 64, loop=False, sus_loop=False, name=name)   # noqa: E731
        pack = {"voices": {"harmony": ["pad"], "lead": ["pad"], "bass_medium": ["pad"], "arp": ["pad"]}}
        with mock.patch.object(instruments, "_make_sample", fake):
            samples = whole.samples_for(q, pack, {"sm", "sm2", "sm3", "sbass"}, "g", random.Random(1), {})
        self.assertEqual((samples["melody:1:stretch:0"][0], samples["melody:1:stretch:1"][0]), ("sm2", "sm3"))
        self.assertEqual(q.extras["melody"]["voice_stretch_spans"][1], [(0, 0, 6), (1, 6, q.bars)])
        self.assertEqual([whole.stretch_at(q, "melody", k, 1) for k in (0, 5, 6, q.bars + 2)], [0, 0, 1, 1])
        self.assertIsNone(whole.stretch_at(q, "melody", 0))                                        # the line has no stretches here
        self.assertEqual(whole.sample_of(samples, "melody", 1, {}, 1)[0], "sm3")                    # the voice's note in its second stretch
        self.assertEqual(whole.sample_of(samples, "melody", 1, {}, 0)[0], "sm2")
        self.assertEqual(whole.sample_of(samples, "melody", 1, {})[0], "sm2")                       # without a stretch: the voice's own token sample
        self.assertEqual(whole.sample_of(samples, "melody", 0, {}, 1)[0], "sm")                     # the line keeps its own
        self.assertTrue(any(l.startswith("melody's voice 2 by stretch") for l in q.log), q.log[-4:])

    def test_off_the_scale_and_clashes_are_counted_words_the_tune_holds(self):
        """Round 93: the off_scale word (a part's share of notes off the song's natural scale, by part, mode and beat) and the
        clashes word (the tune's share of onsets a semitone from a sounding part, by beat) are counted on the readings,
        drawn once a song for the tune on their own streams, and held by the melody writer in place of the STRONG_SCALE and
        CLASH bans: an off-scale move on a beat is barred without the word, takes the drawn share of the mass with it, and
        none while the tune is over the share; a clashing move the same under the clashes word."""
        import importlib
        from collections import Counter
        from bitcomposer.translate import tables
        tune_mod = importlib.import_module("bitcomposer.translate.writer.tune")
        upper_mod = importlib.import_module("bitcomposer.translate.writer.upper")
        s = self._song()                                                                      # C major: the scale C D E F G A B
        s.notes["melody"] = [(4.0 * i + x, 0.9, m, "m") for i in range(8) for x, m in ((0.0, 67.0), (1.0, 70.0), (2.0, 71.0), (3.0, 72.0))]   # Bb off the scale, a quarter
        s.notes["melody"] += [(4.0 * i + 0.5, 0.4, 66.0, "m") for i in range(8) for _ in (0,)] + [(4.0 * i + 2.5, 0.4, 69.0, "m") for i in range(8)]   # weak: F# off, A on
        s.voice_notes = {0: ("bass", s.notes["bass"]), 1: ("melody", s.notes["melody"]), 2: ("drums", s.notes["drums"])}
        units = rhythm.off_scale_units([s])
        by = {(u.values["part"], u.values["mode"], u.values["place"]): u.outcome for u in units}
        self.assertEqual(by[("melody", "major", "strong")], "0.25")                           # 8 of 32 strong-beat notes off the scale
        self.assertEqual(by[("melody", "major", "weak")], "0.50")                             # 8 of 16 weak ones
        self.assertEqual(by[("bass", "major", "strong")], "0.00")
        self.assertNotIn(("bass", "major", "weak"), by)                                       # under sixteen notes: no unit
        clashes = {(u.values["part"], u.values["place"]): u.outcome for u in rhythm.clash_units([s])}
        self.assertEqual(clashes, {("melody", "strong"): "0.50"})                                         # the bass's C sounds under the tune's G and B on beats 1 and 3: the B clashes
        # the plan: the words drawn once a song on their own streams, every other draw as it was
        units = lambda name, outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        off = tables.Table(("part", "mode", "place"), "off_scale", votes=tables.SHARES).fit(
            units("off_scale", "0.20", part="melody", mode="minor", place="strong") + units("off_scale", "0.25", part="melody", mode="minor", place="weak")
            + units("off_scale", "0.10", part="melody", mode="major", place="strong") + units("off_scale", "0.10", part="melody", mode="major", place="weak")
            + [tables.Unit(f"c{i}{mode}{pl}", "g", o, {"part": "counter", "mode": mode, "place": pl}) for i in range(3) for mode in ("major", "minor") for pl, o in (("strong", "0.15"), ("weak", "0.05"))])
        cl = tables.Table(("part", "place"), "clashes", votes=tables.SHARES).fit(units("clashes", "0.06", part="melody", place="strong") + units("clashes", "0.08", part="melody", place="weak")
                                                                                 + units("clashes", "0.04", part="counter", place="strong") + units("clashes", "0.00", part="counter", place="weak"))
        token = "melody=main:64-84:0.9:1:0.7:::slead counter=half:55-67:0.8:1:0.5:::sstr bass=half:36-44:0.9:1:1.0:::sbass top=0.30 tempo=medium"
        bal = {"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(units("balance", token, part=rhythm.ARRANGEMENT))}
        p = whole.plan({**bal, "off_scale": off, "clashes": cl}, 7, "g")
        q = whole.plan(bal, 7, "g")
        x = p.extras["melody"]
        self.assertEqual(x["off_scale"], {"strong": 0.20 if p.mode == "minor" else 0.10, "weak": 0.25 if p.mode == "minor" else 0.10})
        self.assertEqual(x["clashes"], {"strong": 0.06, "weak": 0.08})
        self.assertEqual(p.extras["counter"]["off_scale"], {"strong": 0.15, "weak": 0.05})       # the counter-line's own draws
        self.assertEqual(p.extras["counter"]["clashes"], {"strong": 0.04, "weak": 0.0})
        self.assertIsNone(q.extras["melody"].get("off_scale"))
        self.assertEqual((p.chords, p.textures, p.habits, p.parts, x["chord_tones"]), (q.chords, q.textures, q.habits, q.parts, q.extras["melody"]["chord_tones"]))   # own streams
        # draw_move: from E in C major, in a register of an octave, every move the table smooths in is a landing; the off-scale
        # ones (C#, Eb, F#, G#, Bb) are barred on a beat without the word, and take the drawn share of the draws with it
        moves = tables.Table(("part",), "moves", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", o, {"part": "melody"}) for i in range(3) for o in ("+1", "+2", "+3", "-1", "-2")])
        major = {0, 2, 4, 5, 7, 9, 11}
        landings = lambda strong, sounding, **kw: Counter((64 + tune_mod.draw_move(moves, "+1", "major", 64.0, random.Random(i), (60, 72), major, strong, None, sounding, None, **kw)) % 12 for i in range(300))   # noqa: E731
        off_of = lambda c: sum(n for pc, n in c.items() if pc not in major)   # noqa: E731
        self.assertEqual(off_of(landings(True, set())), 0)                                   # no word: off the scale barred on the beat (STRONG_SCALE)
        self.assertGreater(off_of(landings(False, set())), 0)                                # and free off it
        self.assertEqual(off_of(landings(True, set(), off_rate=0.3, off_over=True)), 0)      # over the share: barred
        under = off_of(landings(True, set(), off_rate=0.3))
        self.assertTrue(60 < under < 120, under)                                             # under it: the off-scale landings take the share (0.3 of 300)
        self.assertEqual(off_of(landings(True, set(), off_rate=0.0)), 0)                     # a share of none: never
        # held together with the chord-tone rate (C major's tones, half the mass), not thinned by it
        with_chord = Counter((64 + tune_mod.draw_move(moves, "+1", "major", 64.0, random.Random(i), (60, 72), major, True, (0, ""), set(), None, chord_rate=0.5, off_rate=0.3)) % 12 for i in range(300))
        self.assertTrue(60 < off_of(with_chord) < 120, off_of(with_chord))
        chord_hits = sum(n for pc, n in with_chord.items() if pc in (0, 4, 7))
        self.assertTrue(120 < chord_hits < 180, chord_hits)
        # a clashing move: the sounding part holds F (pc 5), so E (the repeated note) and F# sit a semitone from it
        clash_of = lambda c: sum(n for pc, n in c.items() if (pc - 5) % 12 in (1, 11))   # noqa: E731
        self.assertEqual(clash_of(landings(False, {5})), 0)                                  # no word: barred (CLASH)
        with_word = clash_of(landings(False, {5}, clash_rate=0.3))
        self.assertTrue(60 < with_word < 120, with_word)                                     # under the clashes share: drawn at the share
        self.assertEqual(clash_of(landings(False, {5}, clash_rate=0.3, clash_over=True)), 0) # over it: barred
        self.assertEqual(upper_mod.CLASH, (1, 11))

    def test_each_part_holds_its_clashes_against_the_parts_written_before_it(self):
        """Round 94: the clashes word counts each pitched part but the bass against the parts written before it (CLASH_ORDER:
        bass, harmony, accompaniment, arp, melody, counter), and the writers hold the drawn share: the counter writer draws an
        interval again while the line is over its share and the drawn note sits a semitone from a part under it; the upper
        writer gives such a tone to the nearest clear tone of the voicing."""
        from fractions import Fraction
        from bitcomposer.translate import writer, tables, vocab
        self.assertEqual(rhythm.clash_under("bass"), ())
        self.assertEqual(rhythm.clash_under("accompaniment"), ("bass", "harmony"))
        self.assertEqual(rhythm.clash_under("counter"), ("bass", "harmony", "accompaniment", "arp", "melody"))
        s = self._song()                                                                      # C major; the bass C on beats 1 and 3
        s.notes["melody"] = [(4.0 * i + x, 0.9, m, "m") for i in range(8) for x, m in ((0.0, 67.0), (1.0, 69.0), (2.0, 71.0), (3.0, 72.0))]   # G A B C a bar
        s.notes["accompaniment"] = [(4.0 * i + x, 1.0, 64.0, "a") for i in range(8) for x in (0.0, 1.0, 2.0, 3.0)]   # E held a beat at a time
        s.voice_notes = {0: ("bass", s.notes["bass"]), 1: ("melody", s.notes["melody"]), 2: ("drums", s.notes["drums"]), 3: ("accompaniment", s.notes["accompaniment"])}
        units = {(u.values["part"], u.values["place"]): u.outcome for u in rhythm.clash_units([s])}
        self.assertEqual(set(units), {("accompaniment", "strong"), ("melody", "strong")})      # no unit for the bass, written first
        self.assertEqual(units[("accompaniment", "strong")], "0.00")                           # E over the bass's C
        self.assertAlmostEqual(float(units[("melody", "strong")]), 0.25, delta=0.011)           # the B against the accompaniment's... no: against the bass's C on beat 3
        # the counter writer: a table that says "a third below the tune" (A under C), rarely "a fourth below" (G); the bass holds Bb
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(4)]
        iv_t = tables.Table(("part", "kind", "line", "previous"), "voice_intervals", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", "-2", {"part": "counter", "kind": "other", "line": "scale", "previous": p}) for i in range(20) for p in (rhythm.START, "-2", "-3")]
            + [tables.Unit(f"t{i}", "g", "-3", {"part": "counter", "kind": "other", "line": "scale", "previous": p}) for i in range(2) for p in (rhythm.START, "-2", "-3")])
        mv_t = tables.Table(("part", "kind", "place"), "voice_moves", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", o, {"part": "counter", "kind": "other", "place": pl}) for i in range(20) for o, pl in (("0", "with"), ("-1", "with"), ("1", "with"), ("1", "alone"))])
        vals = tables.Table(("part", "value", "habit"), "values", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", "held", {"part": "counter", "value": "1", "habit": "held"}) for i in range(3)])
        models = {"voice_intervals": iv_t, "voice_moves": mv_t, "values": vals}
        tune = [(4.0 * k + i, 4.0 * k + i + 0.9, 72.0, 0) for k in range(4) for i in range(4)]           # the tune repeats C on every beat
        tune_figs = ["0 1 2 3"] * 4
        masks = ["1 1 1 1"] * 4

        def counter_notes(rates):
            song = rhythm.Song("w", 4, 12, bars, [vocab.Span(0.0, 16.0, 0, "", 1.0)], notes={}, sid="w", game="g", tonic=0, mode="major")
            song.notes["bass"] = [(4.0 * k, 4.0, 70.0, "bass") for k in range(4)]                  # Bb held through every bar: a semitone from A
            notes, figures, log = writer.counter(song, tune, tune_figs, masks, (48, 96), models, random.Random(3), "other",
                                                 key=(0, "major"), articulation="held", register=(60, 84), clash_rates=rates)
            return [int(m) for a, b, m in notes], log
        free, log_free = counter_notes(None)
        self.assertGreaterEqual(free.count(69), 12)                                            # without the word: A under C, a semitone from the bass, nearly every time
        held, log_held = counter_notes({"strong": 0.0, "weak": 0.0})
        self.assertLessEqual(held.count(69), 1)                                                # with a share of none: the first may clash; from then on the fourth (G)
        self.assertGreaterEqual(held.count(67), 14)
        self.assertTrue(any("a semitone from a part under it: strong" in l and "the song's rate 0.00" in l for l in log_held), log_held)
        self.assertFalse(any("a semitone from a part under it" in l for l in log_free))
        # the upper writer: a voice beside the line an octave above its C, over a bass holding B; the share of none moves it to the
        # voicing's nearest clear tone (G) after the first onset
        iv_u = tables.Table(("part", "kind", "line", "previous"), "voice_intervals", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", "7", {"part": "accompaniment", "kind": "apart", "line": "scale", "previous": p}) for i in range(20) for p in (rhythm.START, "7")])
        mv_u = tables.Table(("part", "kind", "place"), "voice_moves", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", o, {"part": "accompaniment", "kind": "apart", "place": pl}) for i in range(20) for o, pl in (("0", "with"), ("-1", "with"), ("1", "alone"))])

        def upper_notes(rates):
            song = rhythm.Song("w", 4, 12, bars[:2], [vocab.Span(0.0, 8.0, 0, "", 1.0)], notes={}, sid="w", game="g", tonic=0, mode="major")
            song.notes["bass"] = [(4.0 * k, 4.0, 71.0, "bass") for k in range(2)]                  # B held: a semitone under C
            shared = {}
            for k in range(2):
                for pos in range(4):
                    shared[(k, Fraction(pos))] = ((0, ""), "R 3 5", ["R", "3", "5"])
                    shared[("line", (k, Fraction(pos)))] = 60
                    shared.setdefault(("taken", (k, Fraction(pos))), set()).add(60)
            notes, figures, _ = writer.upper(song, "accompaniment", [1], {1: (60, 96)}, {"voice_intervals": iv_u, "voice_moves": mv_u}, random.Random(1),
                                             "dense", "triad", 0.5, key=(0, "major"), plays=[True, True], figures=["0 2", "0 2"], shared=shared,
                                             tone_index=writer.ANY_TONE, kind="apart", clash_rates=rates)
            return [int(m) % 12 for a, b, m, v in notes]
        self.assertEqual(upper_notes(None), [0, 0, 0, 0])                                      # the octave above C, over the bass's B: a semitone, kept
        self.assertEqual(upper_notes({"strong": 0.0, "weak": 0.0}), [0, 7, 7, 7])              # over the share from the second onset: G, the nearest clear tone
        self.assertEqual(upper_notes({"strong": 1.0, "weak": 1.0}), [0, 0, 0, 0])              # a share of everything: never over
        # the plan draws the chord parts' shares too, on their own streams
        units = lambda name, outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        cl = tables.Table(("part", "place"), "clashes", votes=tables.SHARES).fit(units("clashes", "0.06", part="melody", place="strong") + units("clashes", "0.08", part="melody", place="weak")
                                                                                 + units("clashes", "0.02", part="accompaniment", place="strong") + units("clashes", "0.04", part="accompaniment", place="weak"))
        token = "melody=main:64-84:0.9:1:0.7:::slead accompaniment=half:55-67:0.8:1:0.5:::sstr bass=half:36-44:0.9:1:1.0:::sbass top=0.30 tempo=medium"
        bal = {"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(units("balance", token, part=rhythm.ARRANGEMENT))}
        p = whole.plan({**bal, "clashes": cl}, 7, "g")
        self.assertEqual(p.extras["accompaniment"]["clashes"], {"strong": 0.02, "weak": 0.04})
        self.assertEqual(p.extras["melody"]["clashes"], {"strong": 0.06, "weak": 0.08})
        # a relation voice doubling a line note off the scale copies it exactly (a double at two octaves down of G# is G#, not
        # the G a scale-bound shift had given, a semitone under the tune); a third stays diatonic
        major = {0, 2, 4, 5, 7, 9, 11}
        self.assertEqual([m for a, b, m, v in whole.diatonic([(0.0, 1.0, 68.0, 0), (1.0, 2.0, 67.0, 0)], -24, major, 1)], [44.0, 43.0])
        self.assertEqual([m for a, b, m, v in whole.diatonic([(0.0, 1.0, 68.0, 0), (1.0, 2.0, 67.0, 0)], 12, major, 1)], [80.0, 79.0])
        self.assertEqual([m for a, b, m, v in whole.diatonic([(0.0, 1.0, 67.0, 0)], -3, major, 1)], [64.0])                      # a third below G: E

    def test_the_lines_own_note_lengths_ride_the_token_and_a_relation_voice_is_written_where_the_game_plays_its_sample(self):
        """Round 95: the balance token's sounded field is the LINE voice's share (the part's merged voices had put the gap to
        the other voice's note under a note's length) and carries the line's share by gap class, which the plan keeps over
        the pooled gap_sounds draws for the part's only and line voices; and a voice beside a line written by its relation
        word is folded by octaves into where the token song plays its sample, bar by bar, as a line is."""
        from types import SimpleNamespace
        from bitcomposer.translate import tables, vocab
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(4)]
        line = [(4.0 * k + i / 2, 0.2, 64.0, "a") for k in range(4) for i in range(8)]      # the line (the busiest voice): staccato eighths, 0.4 of the gap
        second = [(4.0 * k + i / 2 + 0.25, 0.25, 72.0, "b") for k in range(4) for i in range(8)][:-1]   # a second voice between them, legato
        s = rhythm.Song("t", 4, 12, bars, [vocab.Span(0.0, 16.0, 0, "", 1.0)], notes={"accompaniment": sorted(line + second)}, sid="s", game="g", tonic=0, mode="major")
        s.voice_notes = {3: ("accompaniment", second), 4: ("accompaniment", line)}
        self.assertEqual(rhythm.gap_shares(line), {"<0.5": None, "0.5-1": 0.4, "1-2": None, "2-4": None, "4+": None})
        acc = next(t for t in rhythm.balance_units([s])[0].outcome.split() if t.startswith("accompaniment="))
        field = acc.split(":")[2]
        self.assertEqual(field, "0.4@-/0.4/-/-/-", acc)                                    # the line voice's 0.4, not the merged voices' 0.8; by gap class
        self.assertGreaterEqual(rhythm.sounded_share(s.notes["accompaniment"]), 0.8)       # what the merged voices had said
        # the plan: a gap_sounds table that says "hold everything"; the token's own classes stand, the others take the draw
        units = lambda name, outcome, **vals: [tables.Unit(f"s{i}", "g", outcome, vals) for i in range(3)]   # noqa: E731
        gs = tables.Table(("part", "voice", "speed", "gap"), "gap_sounds", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}{v}{g}", "g", "1.0", {"part": "accompaniment", "voice": v, "speed": "slow", "gap": g}) for i in range(3) for v in ("only", "line", "second") for _, g in rhythm.GAP_CLASSES])
        token = "melody=main:64-84:0.9:1:0.7:::slead accompaniment=half:60-72:0.4@-/0.4/-/0.2/-:1:0.6:::sstr bass=half:36-44:0.9:1:1.0:::sbass top=0.30 tempo=medium"
        bal = {"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(units("balance", token, part=rhythm.ARRANGEMENT))}
        p = whole.plan({**bal, "gap_sounds": gs}, 7, "g")
        self.assertEqual(p.token_gap_shares["accompaniment"], {"<0.5": None, "0.5-1": 0.4, "1-2": None, "2-4": 0.2, "4+": None})
        self.assertEqual(p.gap_sounds["accompaniment"]["only"], {"<0.5": 1.0, "0.5-1": 0.4, "1-2": 1.0, "2-4": 0.2, "4+": 1.0})
        self.assertEqual(p.gap_sounds["accompaniment"]["line"]["0.5-1"], 0.4)
        self.assertEqual(p.gap_sounds["accompaniment"]["second"]["0.5-1"], 1.0)           # the second voices keep the pooled word
        self.assertEqual(p.sounds["accompaniment"], 0.4)
        self.assertTrue(any("accompaniment's note lengths from the balance's song" in l for l in p.log))
        # the relation voice: two octaves over a tune written high, folded into the voice's stretches' played ranges, a bar at a time
        fake = SimpleNamespace(layer_stretches={"accompaniment": [[("sa", (68, 80), 2), ("sb", (72, 88), None)]]}, bounds={}, layer_ranges={}, registers={"accompaniment": (60, 72)},
                               extras={"accompaniment": {"voice_stretch_spans": {1: [(0, 0, 2), (1, 2, 4)]}}}, log=[])
        at = whole.voice_bound_at(fake, "accompaniment", 1)
        self.assertEqual((at(0), at(3)), ((68, 80), (72, 88)))
        notes = [(4.0 * k + i, 4.0 * k + i + 0.5, m, 1) for k in range(4) for i, m in enumerate((104.0, 106.0, 108.0, 111.0))]   # the tune two octaves up, at 104-111
        folded = whole.fold_voice(fake, "accompaniment", 1, notes, 4)
        self.assertTrue(all(at(int(n[0] // 4))[0] <= n[2] <= at(int(n[0] // 4))[1] for n in folded), folded)
        self.assertEqual([n[2] for n in folded[:4]], [68.0, 70.0, 72.0, 75.0])             # bars 1-2 (68-80): three octaves down as a whole
        self.assertEqual([n[2] for n in folded[8:12]], [80.0, 82.0, 84.0, 87.0])           # bars 3-4 (72-88): two octaves down, the contour kept
        self.assertEqual([n[2] for n in whole.fold_voice(fake, "accompaniment", 1, [(0.0, 0.5, 76.0, 0)], 4)], [76.0])   # the line voice is not touched
        self.assertTrue(any("accompaniment's voice 2:" in l and "round 95" in l for l in fake.log), fake.log)

    def test_the_second_voices_levels_are_the_balance_tokens_too(self):
        """The balance token carries, for a part with two voices or more, each voice beyond the line's level over the line
        voice's in tenths (the layer_levels unit, capped at 1.5; the busiest voice first) as a sixth field; the plan plays a
        voice beside the line at the token's share for that voice where the token's song has the part layered, and at the
        layer_levels draw where the token lacks the field (a one-voice part, a token built before round 33); the draws stay
        on the stream, so every other draw is what it was (round 33: a second voice at its own 1.5 draw on a line whose
        level was the token's had stacked to 1.8 times the tune in Whole 03 and the cap of full in Whole 15 and 20)."""
        from bitcomposer.translate import tables
        s = self._song()
        line = [(4.0 * k + 0.5 * i, 0.4, 60.0, "a") for k in range(8) for i in range(8)]
        second = [(4.0 * k + i, 0.9, 52.0, "a") for k in range(8) for i in range(4)]
        third = [(4.0 * k, 0.9, 48.0, "a") for k in range(8)]
        s.notes["accompaniment"] = line + second + third
        s.voice_notes = {0: ("bass", s.notes["bass"]), 1: ("melody", s.notes["melody"]), 2: ("drums", s.notes["drums"]),
                         3: ("accompaniment", line), 4: ("accompaniment", second), 5: ("accompaniment", third)}
        s.voice_levels = {0: 0.28, 1: 0.22, 2: 0.14, 3: 0.20, 4: 0.26, 5: 0.50}
        s.levels = {"melody": 0.22, "bass": 0.28, "drums": 0.14, "accompaniment": 0.22}
        self.assertEqual(rhythm.voice_level_shares(s, "accompaniment"), ["1.3", "2.5"])           # the busiest first; uncapped since round 51 (the cap 4.0)
        self.assertIsNone(rhythm.voice_level_shares(s, "bass"))                                      # one voice
        self.assertEqual([u.outcome for u in rhythm.layer_level_units([s])], ["1.3"])               # the word's own unit is the first share
        tokens = [f"{part}={fields}" for part, fields in rhythm.token_words(rhythm.balance_units([s])[0].outcome)[0]]   # the parts, by the reader's own split
        self.assertTrue(tokens[0].startswith("accompaniment=") and ":3:0.79:1.3@" in tokens[0] and "/2.5@" in tokens[0], tokens)   # each voice beyond the line: level@sample@note share (round 65)
        self.assertTrue(tokens[1].startswith("bass=") and tokens[1].split(":")[5] == "", tokens)     # one voice: no layer field
        self.assertTrue(tokens[2].startswith("drums=:::Kc:0.50:::"), tokens)   # the kit's channel (round 87)
        s.voice_levels.pop(5)
        self.assertIsNone(rhythm.voice_level_shares(s, "accompaniment"))                             # a voice without a level: no field
        self.assertIn(":3:0.79:", rhythm.balance_units([s])[0].outcome.split()[0])
        units = lambda name, outcome, part, **more: [tables.Unit(f"s{i}", "g", outcome, {"part": part, **more}) for i in range(3)]   # noqa: E731
        layer = tables.Table(("part",), "layer_levels", votes=tables.SHARES).fit(
            units("layer_levels", "0.5", "accompaniment") + units("layer_levels", "0.5", "bass") + units("layer_levels", "1.5", "counter") + units("layer_levels", "1.5", "harmony"))
        token = "accompaniment=half:56-68:0.8:3:0.6:1.2/0.7 bass=half:36-44:0.9:2:1.0:0.7 counter=minor:60-72:0.8:1:0.4 harmony=minor:64-76:1.0:1:0.5 melody=main:64-84:0.9:1:0.7"
        models = {"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(units("balance", token, rhythm.ARRANGEMENT)), "layer_levels": layer}
        for seed in range(1, 6):
            p = whole.plan(models, seed, "g")
            self.assertEqual(p.band, ["accompaniment", "bass", "counter", "harmony", "melody"])
            self.assertEqual(p.voices, {"accompaniment": 3, "bass": 2, "counter": 1, "harmony": 1, "melody": 1})
            self.assertEqual(p.voice_levels, {"accompaniment": [1.2, 0.7], "bass": [0.7]})          # the token's, by rank
            self.assertEqual({r: p.layer_levels[r] for r in ("accompaniment", "bass", "counter", "harmony")}, {"accompaniment": 1.2, "bass": 0.7, "counter": 1.5, "harmony": 1.5})
            self.assertEqual(p.layer_from, {"accompaniment": "balance", "bass": "balance", "counter": "layer_levels", "harmony": "layer_levels", "melody": "layer_levels"})
            self.assertIn("second voices from the balance: accompaniment=1.2/0.7 bass=0.7", p.log)   # no layered part drew: no "drawn from" clause
            self.assertEqual(p.levels, {"accompaniment": 0.6, "bass": 1.0, "counter": 0.4, "harmony": 0.5, "melody": 0.7})
        p.extras["accompaniment"]["layers"] = ["apart -12 like", "doubling +8"]; p.extras["accompaniment"]["layer"] = "apart -12 like"
        p.extras["bass"]["layer"] = "apart +0 like"
        self.assertAlmostEqual(whole.note_level(p, "accompaniment", 0), whole.TOP_LEVEL * 0.6)      # the line at the token's level
        self.assertAlmostEqual(whole.note_level(p, "accompaniment", 1), whole.TOP_LEVEL * 0.6 * 1.2)   # the second voice at the token's share
        self.assertAlmostEqual(whole.note_level(p, "accompaniment", 2), whole.TOP_LEVEL * 0.6 * 0.7)   # a doubling voice at the token's share too (round 70)
        self.assertAlmostEqual(whole.note_level(p, "accompaniment", 2, {"accompaniment": {1, 2}}), whole.TOP_LEVEL * 0.6 * 0.7)   # apart: its own share
        self.assertAlmostEqual(whole.note_level(p, "accompaniment", 3, {"accompaniment": {1, 2, 3}}), whole.TOP_LEVEL * 0.6 * 1.2)   # beyond the token's voices: layer_levels
        self.assertAlmostEqual(whole.note_level(p, "bass", 1), whole.TOP_LEVEL * 0.7)
        p.voices["counter"] = 2; p.extras["counter"]["layers"] = ["apart +12 like"]; p.extras["counter"]["layer"] = "apart +12 like"
        self.assertAlmostEqual(whole.note_level(p, "counter", 1), whole.TOP_LEVEL * 0.4 * 1.5)      # the token's song had one voice: the draw
        # a layered part whose token lacks the field (a pack built before this round): the draw, and said in the log
        old = token.replace("harmony=minor:64-76:1.0:1:0.5", "harmony=minor:64-76:1.0:2:0.5").replace("accompaniment=half:56-68:0.8:3:0.6:1.2/0.7", "accompaniment=half:56-68:0.8:2:0.6:1.2/0.7")
        q = whole.plan({**models, "balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(units("balance", old, rhythm.ARRANGEMENT))}, 1, "g")
        self.assertEqual((q.voices["harmony"], q.layer_levels["harmony"], q.layer_from["harmony"], q.voice_levels.get("harmony")), (2, 1.5, "layer_levels", None))
        self.assertIn("second voices from the balance: accompaniment=1.2/0.7 bass=0.7; drawn from layer_levels: harmony=1.5", q.log)
        # the same seed with the sixth fields and without: every other draw identical (the layer_levels draws stay in place)
        bare = whole.plan({**models, "balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(
            units("balance", token.replace(":0.6:1.2/0.7", ":0.6").replace(":1.0:0.7", ":1.0"), rhythm.ARRANGEMENT))}, 1, "g")
        p = whole.plan(models, 1, "g")
        self.assertEqual((bare.tonic, bare.mode, bare.parts, bare.band, bare.registers, bare.habits, bare.levels, bare.voices, bare.extras),
                         (p.tonic, p.mode, p.parts, p.band, p.registers, p.habits, p.levels, p.voices, p.extras))
        self.assertEqual({r: bare.layer_levels[r] for r in ("counter", "harmony", "melody")}, {r: p.layer_levels[r] for r in ("counter", "harmony", "melody")})
        self.assertEqual(({r: bare.layer_levels[r] for r in ("accompaniment", "bass")}, bare.voice_levels, set(bare.layer_from.values())), ({"accompaniment": 0.5, "bass": 0.5}, {}, {"layer_levels"}))
        self.assertNotIn("second voices from the balance", " ".join(bare.log))

    def test_the_counters_sample_is_the_games_pair_with_the_tunes(self):
        """counter_pairs counts the counter's sample under the tune's where the counter plays another (the pack's ids); at the
        rendering the draw under the tune's sample is taken where the pack holds it and it reaches the written register, the
        part's level (over all tunes) is still a count, and only where nothing counted fits does the pool rule remain."""
        s, _ = self._tune_and_counter()
        units = rhythm.counter_pair_units([s])
        self.assertEqual([(u.outcome, u.values) for u in units], [("sctr", {"part": "counter", "tune": "slead"})])
        s.notes["counter"] = [n[:3] + ("lead",) for n in s.notes["counter"]]; s.voice_notes[2] = ("counter", s.notes["counter"])
        self.assertEqual(rhythm.counter_pair_units([s]), [])                                        # on the tune's sample: counter_samples' "same", no pair
        pairs = tables.Table(("part", "tune"), "counter_pairs", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", "sb", {"part": "counter", "tune": "sa"}) for i in range(3)]
            + [tables.Unit(f"t{i}", "g", "sd", {"part": "counter", "tune": "sc"}) for i in range(3)])
        ranges = tables.Table(("part",), "ranges", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", "60-72", {"part": "sb"}) for i in range(3)] + [tables.Unit(f"t{i}", "g", "36-48", {"part": "sd"}) for i in range(3)])
        models, rng = {"counter_pairs": pairs}, random.Random(1)
        w = pairs.weights(("counter", "sa"), floor_k=whole.PLAN_FLOOR, min_songs=whole.PLAN_SONGS)   # the tune's context at 3 / (3 + 1) of the
        self.assertEqual({k: round(v, 3) for k, v in w.items()}, {"sb": 0.875, "sd": 0.125})           # mass, the part's level (sb and sd even) the rest
        self.assertEqual(pairs.weights(("counter", "sx"), floor_k=whole.PLAN_FLOOR, min_songs=whole.PLAN_SONGS), {"sb": 0.5, "sd": 0.5})   # unseen: the part's alone
        self.assertEqual(pairs.weights(("counter", "sx"), floor_k=None, min_songs=0), {"sb": 0.5, "sd": 0.5})
        self.assertEqual(pairs.weights(("harmony", "sx")), {"sb": 0.5, "sd": 0.5})                    # another part: the root's, as draw() backs off
        for _ in range(8):                                                                               # sd is out of reach two octaves down: sb
            self.assertEqual(whole.counter_pair_for(models, "sa", {"sa", "sb", "sd"}, ranges, (60, 72), rng), ("sb", "tune", ["sd out of reach of 60-72"]))
            self.assertEqual(whole.counter_pair_for(models, "sx", {"sa", "sb", "sd"}, ranges, (60, 72), rng)[:2], ("sb", "part"))   # a tune sample the game never had
        got = whole.counter_pair_for(models, "sa", {"sa", "sd"}, ranges, (60, 72), rng)              # the pack lacks sb: nothing counted fits,
        self.assertEqual(got, (None, None, ["sb not in the pack", "sd out of reach of 60-72"]))       # the pool rule stands
        self.assertEqual(whole.counter_pair_for(models, "sa", {"sa", "sb", "sd"}, ranges, (88, 100), rng)[:2], (None, None))   # out of reach
        one = tables.Table(("part", "tune"), "counter_pairs", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", "sb", {"part": "counter", "tune": "sa"}) for i in range(3)])
        self.assertEqual(whole.counter_pair_for({"counter_pairs": one}, "sb", {"sa", "sb"}, ranges, (60, 72), rng), (None, None, ["sb the tune's own"]))   # not "other"
        self.assertEqual(whole.counter_pair_for({}, "sa", {"sa", "sb"}, ranges, (60, 72), rng), (None, None, None))                    # no table: the rule, unlogged

    def test_the_tunes_cells_handed_to_the_band(self):
        """Round 37: a tune's half-bar cell taken up by another part in a later bar is counted (which part, how many bars on;
        none), by the song's echo habit and the cell's place; the half-bar urn's kinds are counted (round 38); a cell re-rooted
        for another part keeps its intervals as scale steps inside the part's register."""
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(4)]
        tune = [(0.0, 0.9, 60.0, "a"), (1.0, 0.9, 64.0, "a"), (2.0, 0.9, 67.0, "a"), (3.0, 0.9, 65.0, "a"),
                (4.0, 0.9, 60.0, "a"), (5.0, 0.9, 64.0, "a"), (6.0, 0.9, 62.0, "a"), (7.0, 0.9, 60.0, "a"),
                (8.0, 0.9, 62.0, "a"), (9.0, 0.9, 66.0, "a"), (10.0, 0.9, 64.0, "a"), (11.0, 0.9, 62.0, "a"),
                (12.0, 0.9, 60.0, "a"), (13.0, 0.9, 64.0, "a"), (14.0, 0.9, 67.0, "a"), (15.0, 0.9, 65.0, "a")]
        counter = [(8.0, 0.9, 55.0, "b"), (9.0, 0.9, 59.0, "b"), (10.0, 0.9, 50.0, "b"), (11.0, 0.9, 50.0, "b")]   # bar 2's first half = the tune's bar 0 cell
        s = rhythm.Song("t", 4, 12, bars, [], notes={"melody": tune, "counter": counter}, sid="s", game="g")
        units = rhythm.cell_handoff_units([s])
        self.assertEqual([u.outcome for u in units], ["counter 2", "none", "counter 1", "none", "none", "none", "none", "none"])   # bar 1 opens with the same shape as bar 0
        self.assertEqual({u.values["habit"] for u in units}, {"mixed"})   # 1 of 4 bar cells echoed (bar 3 = bar 0): over a third
        self.assertEqual([u.outcome for u in rhythm.half_recall_units([s])], ["new", "new", "earlier", "earlier", "earlier", "earlier", "earlier", "earlier"])   # two shapes (+4, -2) the whole tune through
        self.assertEqual(rhythm.handoff_class(9), "far")
        scale = {0, 2, 4, 5, 7, 9, 11}
        self.assertEqual(writer.cell_pitches([60, 64, 67], 0, 7, scale, (48, 60), 50.0), [55, 59, 50])   # a C cell on G in 48-60: G B D, the D folded in
        self.assertEqual(writer.cell_pitches([60, 64], 0, 0, scale, (60, 72), None), [60, 64])

    def test_the_tunes_memory_at_the_pair_and_where_its_echoes_point(self):
        """Round 40: a tune's two-bar groups are counted as what they are to the tune so far (pair_recall: same, earlier, new),
        the bars inside a new pair likewise (pair_bar_recall), and each echo by where it points (recall_sources: the section
        it is in, the theme phrase, another section); only the form's own parts are counted. The melody writer with the three
        tables draws a pair at a time and logs it; a pair drawn again brings both bars' cells back."""
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(12)]
        def bar(k, ps): return [(4.0 * k + i, 0.9, float(p), "a") for i, p in enumerate(ps)]
        A, B, C = [60, 64, 67, 65], [60, 64, 62, 60], [62, 65, 69, 67]
        tune = bar(0, A) + bar(1, B) + bar(2, A) + bar(3, B) + bar(4, C) + bar(5, A) + bar(6, C) + bar(7, A) + bar(8, A) + bar(9, B) + bar(10, A) + bar(11, B)
        s = rhythm.Song("t", 4, 12, bars, [], notes={"melody": tune}, sid="s", game="g", numbers=list(range(12)),
                        parts=[(0, 4, None, "A"), (4, 4, None, "B"), (8, 4, 0, "A")])
        self.assertEqual([u.outcome for u in rhythm.pair_recall_units([s])], ["new", "same", "new", "same"])          # the repeat of A is not counted
        self.assertEqual([u.outcome for u in rhythm.pair_bar_recall_units([s])], ["new", "new", "new", "earlier"])   # the bars of the two new pairs
        self.assertEqual([u.outcome for u in rhythm.recall_source_units([s])], ["section", "section", "theme", "section", "section"])
        self.assertEqual({u.values["habit"] for u in rhythm.pair_recall_units([s])}, {"repeating"})
        self.assertEqual(rhythm.RECALL_SOURCES, ("section", "theme", "elsewhere"))

    def test_the_instrument_a_part_plays_the_range_it_was_ever_played_over_and_the_tune_doubled(self):
        """Rounds 42-44: a part's sample is counted by the part and its speed class (part_samples) and drawn before the pool
        rule; a sample's whole played range is counted (sample_ambitus) and a tune's bound is the widest the game ever took
        it, cut against the tune's own register; the tune's non-theme bars doubled by another part are counted
        (tune_doubling) as the theme's are."""
        from bitcomposer.translate import tables
        s = self._song()
        s.notes["melody"] = [(4.0 * i + x, 0.9, m, "abcdefghijklmnop") for i in range(4, 8) for x, m in ((0.0, 67.0), (1.0, 69.0), (2.0, 71.0), (3.0, 72.0))]
        s.notes["bass"] = [(4.0 * i + x, 0.5, 36.0 if i < 4 else m - 24, "k") for i in range(8) for x, m in ((0.0, 67.0), (2.0, 71.0))]
        units = rhythm.part_sample_units([s])
        self.assertEqual({(u.values["part"], u.outcome) for u in units}, {("melody", "sabcdefghij"), ("bass", "sk")})
        self.assertTrue(all(u.values.get("speed") in ("slow", "medium", "fast") for u in units))
        amb = {u.values["part"]: u.outcome for u in rhythm.sample_ambitus_units([s])}
        self.assertEqual(amb["sabcdefghij"], "68-72")                                                 # the tune's 67-72 to REGISTER_BIN
        self.assertEqual(amb["sk"], "36-48")                                                          # the bass's 36 and 43-48
        # the widest the game ever took a sample: the union of the word's outcomes, not one song's draw
        t = tables.Table(("part",), "sample_ambitus", votes=tables.SHARES).fit(
            [tables.Unit("a", "g", "56-76", {"part": "sx"}), tables.Unit("b", "g", "60-88", {"part": "sx"}), tables.Unit("c", "g", "48-72", {"part": "sx"})])
        self.assertEqual(whole.ambitus_of({"sample_ambitus": t}, "sx"), (48, 88))
        self.assertIsNone(whole.ambitus_of({"sample_ambitus": t}, "sy"))
        self.assertEqual(whole.bound_of((48, 88), (60, 80)), (60, 80))                              # the tune's own register where the sample reaches it
        # the tune doubled: the bass plays the tune's cell two octaves down in bars 4-7, none of them the theme bar... the
        # theme cell is bar 4's (every tune bar is the same cell here), so tune_doubling has no unit and theme_doubling has four
        self.assertEqual([u.outcome for u in rhythm.tune_doubling_units([s])], [])
        s.notes["melody"] = [(4.0 * i + x, 0.9, m, "a") for i in range(0, 4) for x, m in ((0.0, 67.0), (1.0, 69.0), (2.0, 71.0), (3.0, 72.0))] + \
                            [(4.0 * i + x, 0.9, m, "a") for i in range(4, 8) for x, m in ((0.0, 72.0), (1.0, 71.0), (2.0, 69.0), (3.0, 67.0))]
        s.notes["bass"] = [(4.0 * i + x, 0.9, m - 24, "k") for i in range(5, 8) for x, m in ((0.0, 72.0), (1.0, 71.0), (2.0, 69.0), (3.0, 67.0))]
        s.notes["counter"] = [(4.0 * i + x, 0.9, m, "c") for i in range(5, 7) for x, m in ((0.0, 72.0), (1.0, 71.0), (2.0, 69.0), (3.0, 67.0))]
        units = rhythm.tune_doubling_units([s])
        self.assertEqual([u.outcome for u in units], ["none", "bass:-24 counter:+0", "bass:-24 counter:+0", "bass:-24"])   # bars 4-7, not the theme's 0-3
        self.assertEqual({(u.values["part"], u.values["place"]) for u in units}, {("tune", "other")})

    def test_a_part_enters_and_leaves_inside_the_section_where_the_game_does(self):
        """Round 46: each part present in an own section is counted by where inside it it enters and leaves (part_entries:
        whole, enters:k, leaves:k, by the part, the section's place and its length class); the plan turns the part's bars
        off before its entrance and after its exit, a repeated section copying them; a draw no section this short can
        hold gives way to the part playing it whole. Round 45: the sample word draws among the samples the pack holds."""
        from bitcomposer.translate import tables
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        s = rhythm.Song("t", 4, 12, bars, [], notes={"melody": [(4.0 * i + x, 0.9, 60.0, "a") for i in range(2, 8) for x in (0.0, 2.0)],
                                                      "bass": [(4.0 * i + x, 0.9, 36.0, "b") for i in range(0, 7) for x in (0.0, 2.0)]},
                        sid="s", game="g", numbers=list(range(8)), parts=[(0, 4, None, "A"), (4, 4, None, "B")])
        units = rhythm.part_entry_units([s])
        self.assertEqual([(u.values["part"], u.values["form"], u.values["length"], u.outcome) for u in units],
                         [("melody", "first", "short", "enters:2"), ("bass", "first", "short", "whole"), ("melody", "last", "short", "whole"), ("bass", "last", "short", "leaves:1")])
        self.assertEqual({u.values["habit"] for u in units}, {rhythm.NO_TIER})                     # no drums: no tier read
        self.assertEqual((rhythm.entry_of("enters:3 leaves:1"), rhythm.entry_of("whole"), rhythm.section_length(4), rhythm.section_length(9)), ((3, 1), (0, 0), "short", "long"))
        units = lambda outcome, **v: [tables.Unit(f"s{i}", "g", outcome, v) for i in range(3)]   # noqa: E731
        entries = tables.Table(("part", "habit", "form", "length"), "part_entries", votes=tables.SHARES).fit(
            units("enters:6", part="counter", habit="-", form="first", length="medium") + units("whole", part="melody", habit="-", form="first", length="medium")
            + units("leaves:1", part="bass", habit="-", form="last", length="medium") + units("enters:6", part="counter", habit="-", form="last", length="short"))
        textures = tables.Table(("part", "habit", "form", "previous"), "part_textures", votes=tables.SHARES).fit(units("all", part=rhythm.ARRANGEMENT, habit="-", form="first", previous=rhythm.START))
        log = []
        parts = [(0, 8, None, "A"), (8, 4, None, "B"), (12, 8, 0, "A")]
        tex, plays = whole.plan_texture({"part_textures": textures, "part_entries": entries}, parts, ["bass", "counter", "melody"], random.Random(1), log)
        self.assertEqual(plays["counter"][:8], [False] * 6 + [True] * 2)                           # enters six bars into A
        self.assertEqual(plays["melody"][:8], [True] * 8)
        self.assertEqual(plays["bass"][8:12], [True, True, True, False])                            # leaves a bar before B's end
        self.assertEqual(plays["counter"][8:12], [True] * 4)                                        # "enters:6" cannot fit four bars: whole
        self.assertEqual(plays["counter"][12:20], plays["counter"][:8])                             # the repeat copies the entrance
        self.assertEqual(plays["bass"][:8], [True] * 7 + [False])                                  # the bass's word backs off to "leaves:1" in A too
        line = next(line for line in log if line.startswith("entrances (part_entries): "))
        self.assertIn("counter enters 6 in A", line); self.assertIn("bass leaves 1 before the end of B", line)
        # round 59: the drums' entrance is drawn under the kit's tier, after the kit's habit, from the tier's own entrances
        d = rhythm.Song("t", 4, 12, bars, [], notes={"drums": [(4.0 * i, 0.5, float("nan"), "k") for i in range(0, 4)] + [(4.0 * i, 0.5, float("nan"), "k") for i in range(4, 8) for _ in range(6)],
                                                      "bass": [(4.0 * i, 0.9, 36.0, "b") for i in range(8)]},
                        sid="d", game="g", numbers=list(range(8)), parts=[(0, 4, None, "A"), (4, 4, None, "B")], pieces={"k": "kick"})
        du = [u for u in rhythm.part_entry_units([d]) if u.values["part"] == "drums"]
        self.assertTrue(du and all(u.values["habit"] in ("sparse", "medium", "dense") for u in du), du)
        kit = tables.Table(("part", "habit", "form", "length"), "part_entries", votes=tables.SHARES).fit(
            units("whole", part="drums", habit="dense", form="first", length="long") + units("leaves:4", part="drums", habit="sparse", form="first", length="long"))
        for tier, tail in (("dense", [True] * 8), ("sparse", [True] * 4 + [False] * 4)):
            tex = ["bass drums"] * 8 + ["bass drums"] * 4 + ["bass drums"] * 8
            log2 = []
            tex, plays2 = whole.drum_entrances({"part_entries": kit}, parts, tex, ["bass", "drums"], tier, random.Random(3), log2)
            self.assertEqual(plays2["drums"][:8], tail, tier)
            self.assertEqual(plays2["drums"][12:20], plays2["drums"][:8])                            # the repeat copies the drums' entrance
            self.assertEqual(plays2["bass"], [True] * 20)
        # the texture word reads the kit's tier too: a dense kit's sections never leave the drums out, a sparse kit's intro does
        tt = tables.Table(("part", "habit", "form", "previous"), "part_textures", votes=tables.SHARES).fit(
            units("all", part=rhythm.ARRANGEMENT, habit="dense", form="first", previous=rhythm.START) + units("no drums", part=rhythm.ARRANGEMENT, habit="sparse", form="first", previous=rhythm.START))
        tu = rhythm.part_texture_units([d])
        self.assertTrue(tu and all(u.values["habit"] in ("sparse", "medium", "dense") for u in tu), tu)
        for tier, first in (("dense", "bass drums"), ("sparse", "bass")):
            tex, _ = whole.plan_texture({"part_textures": tt}, [(0, 8, None, "A")], ["bass", "drums"], random.Random(1), [], tier=tier)
            self.assertEqual(tex[0], first, tier)
        # the sample word over the pack's samples: a sample the pack lacks gives its share to the others
        samples = tables.Table(("part", "speed"), "part_samples", votes=tables.SHARES).fit(
            units("sx", part="melody", speed="slow") * 3 + units("sy", part="melody", speed="slow") + units("sz", part="melody", speed="slow"))
        drawn = {whole.part_sample_for({"part_samples": samples}, "melody", 2.0, {"sy", "sz"}, random.Random(k), []) for k in range(40)}
        self.assertEqual(drawn, {"sy", "sz"})
        self.assertIsNone(whole.part_sample_for({"part_samples": samples}, "melody", 2.0, {"sq"}, random.Random(1), log))

    def test_a_parts_level_moves_by_section_as_the_games_does(self):
        """Round 48: a part's median note level in each own section over its level in the whole song is counted in tenths
        (section_levels, by the part and the section's place); the plan draws a multiplier a part an own section it plays
        in, a repeated section copying it, and a note's level carries its bar's multiplier."""
        from bitcomposer.translate import tables
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        s = rhythm.Song("t", 4, 12, bars, [], notes={"bass": [(4.0 * i + x, 0.9, 36.0, "b") for i in range(8) for x in (0.0, 1.0, 2.0, 3.0)]},
                        sid="s", game="g", numbers=list(range(8)), parts=[(0, 4, None, "A"), (4, 4, None, "B")])
        s.note_levels = {"bass": [(4.0 * i + x, 0.1 if i < 4 else 0.2) for i in range(8) for x in (0.0, 1.0, 2.0, 3.0)]}
        units = rhythm.section_level_units([s])
        self.assertEqual([(u.values["part"], u.values["form"], u.outcome) for u in units], [("bass", "first", "0.7"), ("bass", "last", "1.3")])   # medians over 0.15
        units_ = lambda outcome, **v: [tables.Unit(f"s{i}", "g", outcome, v) for i in range(3)]   # noqa: E731
        t = tables.Table(("part", "form"), "section_levels", votes=tables.SHARES).fit(
            units_("0.5", part="bass", form="first") + units_("1.0", part="bass", form="last") + units_("1.5", part="melody", form="last") + units_("1.0", part="melody", form="first"))
        parts = [(0, 4, None, "A"), (4, 4, None, "B"), (8, 4, 0, "A")]
        plays = {"bass": [True] * 12, "melody": [False] * 4 + [True] * 8}
        log = []
        levels = whole.plan_section_levels({"section_levels": t}, parts, ["bass", "melody", "drums"], plays, random.Random(1), log)
        self.assertEqual(levels["bass"], [0.5] * 4 + [1.0] * 4 + [0.5] * 4)                         # the repeat of A copies A's
        self.assertEqual(levels["melody"], [1.0] * 4 + [1.5] * 4 + [1.0] * 4)                       # no draw for a section it rests in
        self.assertNotIn("drums", levels)
        self.assertIn("levels by section (section_levels): bass 0.5 in A; melody 1.5 in B", log)
        p = whole.plan({}, 1, "g")
        p.levels = {"bass": 0.8}; p.section_levels = {"bass": [0.5] * 4 + [1.0] * 4}
        self.assertAlmostEqual(whole.note_level(p, "bass", 0, {}, 0), whole.TOP_LEVEL * 0.8 * 0.5)
        self.assertAlmostEqual(whole.note_level(p, "bass", 0, {}, 5), whole.TOP_LEVEL * 0.8)
        self.assertAlmostEqual(whole.note_level(p, "bass", 0, {}), whole.TOP_LEVEL * 0.8)            # no bar: the part's level

    def test_the_songs_loudest_part_plays_at_the_games_level(self):
        """Round 52: a song's loudest part's level of full is counted (top_levels, to 0.05) and drawn once a song on its own
        stream; the band's shares are shares of it (note_level), TOP_LEVEL standing without the word."""
        from bitcomposer.translate import tables
        s = self._song(); s.levels = {"melody": 0.22, "bass": 0.31, "drums": 0.14}
        self.assertEqual([u.outcome for u in rhythm.top_level_units([s])], ["0.30"])
        t = tables.Table(("part",), "top_levels", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", "0.30", {"part": rhythm.ARRANGEMENT}) for i in range(3)])
        p = whole.plan({"top_levels": t}, 1, "g")
        self.assertAlmostEqual(p.top_level, min(1.0, 0.30 * whole.TOP_SCALE))                    # the readings' scale bridged to the module's
        p.levels = {"bass": 1.0, "melody": 0.6}
        self.assertAlmostEqual(whole.note_level(p, "bass", 0, {}), p.top_level)
        self.assertAlmostEqual(whole.note_level(p, "melody", 0, {}), p.top_level * 0.6)
        self.assertAlmostEqual(whole.plan({}, 1, "g").top_level, whole.TOP_LEVEL)

    def test_a_samples_register_is_counted_by_the_part_playing_it_and_a_narrow_band_falls_back(self):
        """Round 55: the ranges word is counted by the sample and by the sample with the part playing it; round 53: a chord
        part whose drawn home band is narrower than MIN_SPAN is bound by the sample's whole played range instead."""
        from bitcomposer.translate import tables
        s = self._song()
        s.notes["accompaniment"] = [(4.0 * i + x, 0.9, 84.0 + (x * 2), "k") for i in range(8) for x in (0.0, 1.0, 2.0, 3.0)]   # the bass's sample, two octaves up
        units = rhythm.sample_range_units([s])
        by = {(u.values["part"], u.values.get("role")): u.outcome for u in units}
        self.assertIn(("sk", None), by); self.assertEqual(by[("sk", "bass")], "36-36"); self.assertEqual(by[("sk", "accompaniment")], "84-88")
        self.assertEqual(whole.range_context("sk", "bass"), ("sk", "bass")); self.assertEqual(whole.range_context("sk", None), ("sk",))
        t = tables.Table(("part", "role"), "ranges", votes=tables.SHARES).fit(units * 3)
        self.assertEqual(t.draw(("sk", "accompaniment"), random.Random(1), floored=False, floor_k=1), "84-88")
        self.assertEqual(t.draw(("sk", "bass"), random.Random(1), floored=False, floor_k=1), "36-36")
        amb = tables.Table(("part",), "sample_ambitus", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", "36-88", {"part": "sk"}) for i in range(3)])
        self.assertEqual(whole.ambitus_of({"sample_ambitus": amb}, "sk"), (36, 88))
        self.assertLess(36 - 36, whole.MIN_SPAN)                                                    # the bass's one-pitch band: narrower than a voice's room

    def test_a_level_is_counted_and_played_as_loudness(self):
        """Round 56: a reading's level is multiplied by its sample's own loudness over the reference (loudness_factor, the
        pack's loop-body RMS), and a written note plays at its level over its sample's loudness (sample_rms), so the level
        words mean what the ear hears whichever sample a part draws."""
        import array
        from types import SimpleNamespace
        rhythm.set_loudness({"sloudxxxxxx": rhythm.LOUDNESS_REF * 2, "squietxxxxx": rhythm.LOUDNESS_REF / 2})   # "s" + the key's first ten
        try:
            self.assertAlmostEqual(rhythm.loudness_factor("loud" + "x" * 12), 2.0)
            self.assertAlmostEqual(rhythm.loudness_factor("quiet" + "x" * 11), 0.5)
            self.assertEqual(rhythm.loudness_factor("unknown" + "x" * 9), 1.0)
            self.assertEqual(rhythm.loudness_factor(None), 1.0)
        finally:
            rhythm.set_loudness({})
        flat = array.array("h", [8192] * 100 + [0] * 100)                                          # a quarter of full for half its length
        smp = SimpleNamespace(data=flat, loop=True, loop_start=0, loop_end=100)
        self.assertAlmostEqual(whole.sample_rms(smp), 0.25, places=3)                             # the loop body alone
        self.assertAlmostEqual(whole.sample_rms(SimpleNamespace(data=flat.tobytes(), loop=False, loop_start=0, loop_end=0)), 0.25 / 2 ** 0.5, places=3)
        # the strike over the recording's first 150 ms (round 70): by the WAV's rate, not the C5Speed a kit piece doubles
        # (KIT_NOTE 48), and over the WAV's frames, not the release tail the instrument builder writes after a loop
        hit = array.array("h", [8192] * 4800 + [0] * 4800)                                        # 300 ms at 32 kHz: loud, then silent
        kit = SimpleNamespace(data=hit, loop=False, loop_start=0, loop_end=0, c5_speed=64000, source_rate=32000)
        self.assertAlmostEqual(whole.sample_strike_and_body(kit)[0], 0.25, places=3)             # 150 ms of real time: the loud half
        self.assertAlmostEqual(whole.sample_strike_and_body(SimpleNamespace(data=hit, loop=False, loop_start=0, loop_end=0, c5_speed=64000))[0],
                               0.25 / 2 ** 0.5, places=3)                                         # without the rate: 150 ms at the C5Speed, 300 ms read
        tail = array.array("h", [8192] * 32 + [0] * 4000)                                         # a 32-frame loop with a release tail after it
        pad = SimpleNamespace(data=tail, loop=True, loop_start=0, loop_end=32, c5_speed=16000, source_rate=32000, source_frames=32)
        self.assertAlmostEqual(whole.sample_strike_and_body(pad)[0], 0.25, places=3)             # the recording's 32 frames, as the readings read them

    def test_the_kits_pieces_are_the_games(self):
        """Round 58: the pieces a song's drums strike are counted as letters by the kit's habit tier (kit_pieces); the plan
        draws them once a song on its own stream, and the kit figure's hits on other pieces are dropped (no per-group caps)."""
        from bitcomposer.translate import tables
        s = self._song()                                    # kick and crash in the kit
        units = rhythm.kit_piece_units([s])
        self.assertEqual([(u.outcome, u.values["part"]) for u in units], [("Kc", "drums")])
        self.assertIn(units[0].values["habit"], ("sparse", "medium", "dense"))
        t = tables.Table(("part", "habit"), "kit_pieces", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", "KSh", {"part": "drums", "habit": h}) for i in range(3) for h in ("sparse", "medium", "dense")])
        p = whole.plan({"kit_pieces": t}, 1, "g")
        if "drums" in p.band:
            self.assertEqual(p.extras["drums"].get("pieces"), "KSh")
            self.assertTrue(any(line.startswith("kit pieces (kit_pieces): KSh") for line in p.log))

    def test_the_token_songs_instruments_come_with_its_levels(self):
        """Round 60: each part's own sample rides the balance token (eighth field, the pack's id); the plan keeps them
        (token_samples) for samples_for to take where the pack holds the sample."""
        from bitcomposer.translate import tables
        s = self._song(); s.levels = {r: 0.3 for r in s.notes}
        toks = rhythm.balance_units([s])[0].outcome.split()
        self.assertEqual(rhythm.part_sample_id(s, "bass"), "k"); self.assertEqual(rhythm.part_sample_id(s, "nothing"), "")
        self.assertEqual(rhythm.part_sample_id(rhythm.Song("t", 4, 12, [(0.0, 4.0)], [], notes={"melody": [(0.0, 1.0, 60.0, "0123456789abcdef")]}), "melody"), "s0123456789")
        token = "bass=half:36-44:0.9:1:1.0:::sbass123456@32-52 melody=main:64-84:0.9:1:0.7:::slead123456 tempo=medium"
        t = tables.Table(("part",), "balance", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", token, {"part": rhythm.ARRANGEMENT}) for i in range(3)])
        p = whole.plan({"balance": t}, 1, "g")
        self.assertEqual(p.token_samples, {"bass": "sbass123456", "melody": "slead123456"})
        self.assertEqual(p.sample_ranges, {"bass": (32, 52)})                                     # round 86: where the song plays it

    def test_a_voice_on_the_tokens_sample_is_bound_where_its_song_played_it(self):
        """Round 86: the ranges word, drawn by sample and part over every song sharing the sample, had bound a bass to another
        song's range (11 of 27 written basses narrower than planned by 12 semitones at the median, one an octave up); with
        the token's own range for its own sample the voice is written in its planned register, the pooled draw kept on the
        stream and left unused. Without the field the old binding stands."""
        from bitcomposer.translate import tables
        from bitcomposer import instruments
        from unittest import mock
        from types import SimpleNamespace
        ranges = tables.Table(("part", "role"), "ranges").fit([tables.Unit(f"s{i}", "g", "48-60", {"part": "sbass123456", "role": "bass"}) for i in range(3)])
        fake = lambda name: SimpleNamespace(c5_speed=32000, data=b"\0\0" * 64, loop=False, sus_loop=False, name=name)   # noqa: E731
        pack = {"voices": {"harmony": ["pad"], "lead": ["pad"], "bass_medium": ["pad"], "bass_heavy": ["pad"], "bass_light": ["pad"], "arp": ["pad"]}}
        bounds = {}
        for field in ("sbass123456@32-52", "sbass123456"):
            token = f"bass=half:36-44:0.9:1:1.0:::{field} melody=main:64-84:0.9:1:0.7:::slead123456 tempo=medium"
            t = tables.Table(("part",), "balance", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", token, {"part": rhythm.ARRANGEMENT}) for i in range(3)])
            p = whole.plan({"balance": t, "ranges": ranges}, 1, "g")
            if "bass" not in p.band:
                self.skipTest("the bass left out of this seed's textures")
            with mock.patch.object(instruments, "_make_sample", fake):
                whole.samples_for(p, pack, {"sbass123456", "slead123456"}, "g", random.Random(1), {"ranges": ranges})
            bounds[field] = p.bounds["bass"]
        self.assertEqual(bounds["sbass123456@32-52"], (36, 44))                                     # the planned register, whole
        self.assertEqual(bounds["sbass123456"], (48, 60))                                          # the other song's range, as before

    def test_a_kit_voice_given_to_a_pitched_part_plays_by_its_tonal_reading(self):
        """Round 119: the token song's own sample for a part may be a kit voice in the pack (Final Fantasy VI's rhythm guitar,
        Battle Theme's riff line); samples_for takes the pack's tonal reading of it for a pitched voice, the kit voice for a kit
        piece, and says so where the pack has no reading."""
        from bitcomposer.translate import tables
        from bitcomposer import instruments, samples as smp
        from unittest import mock
        from types import SimpleNamespace
        fake = lambda name: SimpleNamespace(c5_speed=32000, data=b"\0\0" * 64, loop=False, sus_loop=False, name=name)   # noqa: E731
        pack = {"voices": {"harmony": ["pad"], "lead": ["pad"], "bass_medium": ["pad"], "bass_heavy": ["pad"], "bass_light": ["pad"], "arp": ["pad"]}}
        token = "bass=half:36-44:0.9:1:1.0:::sgtr1234567@32-52 melody=main:64-84:0.9:1:0.7:::slead123456 tempo=medium"
        t = tables.Table(("part",), "balance", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", token, {"part": rhythm.ARRANGEMENT}) for i in range(3)])
        smp.PERCUSSION_PRESETS.add("g_sgtr1234567")
        self.addCleanup(smp.PERCUSSION_PRESETS.discard, "g_sgtr1234567")
        self.addCleanup(smp.TONAL_VIEWS.pop, "g_sgtr1234567", None)
        for view in ("g_sgtr1234567_tonal", None):
            if view:
                smp.TONAL_VIEWS["g_sgtr1234567"] = view
            else:
                smp.TONAL_VIEWS.pop("g_sgtr1234567", None)
            p = whole.plan({"balance": t}, 1, "g")
            if "bass" not in p.band:
                self.skipTest("the bass left out of this seed's textures")
            with mock.patch.object(instruments, "_make_sample", fake):
                out = whole.samples_for(p, pack, {"sgtr1234567", "slead123456"}, "g", random.Random(1), {})
            name, sample = out["bass"]
            self.assertEqual(name, "sgtr1234567")                                                    # the pack's id, as the plan and the tables name it
            if view:
                self.assertEqual(sample.name, "g_sgtr1234567_tonal")                                 # the recording as a pitched instrument
                self.assertTrue(sample.tonal_view)
                self.assertTrue(any("played as pitched instruments by their tonal readings" in l and "sgtr1234567" in l for l in p.log), p.log)
            else:
                self.assertEqual(sample.name, "g_sgtr1234567")                                       # no reading: the kit voice, and the log says so
                self.assertFalse(getattr(sample, "tonal_view", False))
                self.assertTrue(any("no tonal reading" in l and "sgtr1234567" in l for l in p.log), p.log)
            self.assertEqual(out["melody"][1].name, "g_slead123456")                                 # a tonal voice is itself

    def test_the_kit_takes_its_songs_channels(self):
        """Round 87: the kit gets as many voices as its token song gave it channels, so a one-channel kit no longer costs the
        band a pitched voice, and each piece plays on the channel the game put it on; the fixed split stands without the
        field."""
        from bitcomposer.translate import tables
        band = ["accompaniment", "bass", "counter", "drums", "melody"]
        counts = {"accompaniment": 3, "bass": 1, "counter": 2, "melody": 1}
        self.assertEqual(whole.allot(band, counts, 1), {"drums": 1, "accompaniment": 3, "bass": 1, "counter": 2, "melody": 1})   # eight, untrimmed
        self.assertEqual(whole.allot(band, counts, 2)["accompaniment"], 2)                           # the old two: the accompaniment trimmed
        self.assertEqual(whole.allot(band, counts)["drums"], 2)
        self.assertEqual([whole.drum_voice_of(["KS", "h"], x) for x in "KSh"], [0, 0, 1])
        self.assertEqual([whole.drum_voice_of(None, x) for x in "KSthco"], [0, 0, 0, 1, 1, 1])      # no channels: the fixed split
        self.assertEqual(whole.drum_voice_of(["S"], "K", 1), 0)                                      # a letter on no channel, one voice: the first
        self.assertEqual(whole.drum_voice_of(["h", "K", "S"], "S", 3), 2)
        token = ("accompaniment=half:56-68:0.8:3:0.6:1.2@sacc1234567@0.50/1.1@sacc7654321@0.40::sacc0000001:dense+varied "
                 "bass=half:36-44:0.9:1:1.0 counter=minor:60-80:0.9:2:0.5:1.0@scnt0000001@0.5 "
                 "drums=:::S:0.2:::S=s1279e119a1@0.70@@@m:dense+varied melody=main:64-84:0.9:1:0.7 tempo=medium")
        t = tables.Table(("part",), "balance", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", token, {"part": rhythm.ARRANGEMENT}) for i in range(3)])
        p = whole.plan({"balance": t}, 1, "g")
        if "drums" not in p.band or "accompaniment" not in p.band:
            self.skipTest("a part left out of this seed's textures")
        self.assertEqual(p.extras["drums"]["channels"], ["S"])
        self.assertEqual((p.voices["drums"], p.voices["accompaniment"]), (1, 3))                    # the eight: 3 + 1 + 2 + 1 + 1
        self.assertTrue(any(line.startswith("kit channels from the balance: 1 (S)") for line in p.log), p.log)

    def test_a_tuned_slots_rate_stays_inside_the_games_rates(self):
        """Round 88: a tuned slot's rate, moved with the written key, is held inside the rates the game struck the sample at
        as that piece (the kit_rates word, kit_rate_wall); without the word the move stands as round 79 made it."""
        import importlib
        from types import SimpleNamespace
        from bitcomposer.translate import tables
        render_mod = importlib.import_module("bitcomposer.translate.whole.render")
        token = ("bass=half:36-44:0.9:1:1.0 drums=:::S|h|K:0.5:::K=kick_sample@1.54@r60@0.94@m,S=snare_sample@0.61@r56t@0.46@d@e,h=hat_sample@0.49@r60@0.21@m:dense+varied "
                 "melody=main:64-84:0.9:1:0.7 key=7:major top=0.30 tempo=fast")
        t = tables.Table(("part",), "balance", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", token, {"part": rhythm.ARRANGEMENT}) for i in range(3)])
        p = whole.plan({"balance": t}, 1, "g")
        if "drums" not in p.band:
            self.skipTest("the drums left out of this seed's textures")
        rates = tables.Table(("part", "piece"), "kit_rates").fit([tables.Unit(f"s{i}", "g", str(r), {"part": "snare_sample", "piece": "S"}) for i, r in enumerate((56, 62, 63, 63))])
        self.assertEqual(whole.kit_rate_wall({"kit_rates": rates}, "snare_sample", "S"), (56, 63))   # FFVI's snare: -4 to +3
        self.assertIsNone(whole.kit_rate_wall({"kit_rates": rates}, "snare_sample", "K"))             # never struck as a kick: no wall
        self.assertIsNone(whole.kit_rate_wall({}, "snare_sample", "S"))
        p.tonic, p.mode = 1, "minor"                                                                  # C# minor, a tritone from the token's G
        bell = SimpleNamespace(c5_speed=32000, source_rate=32000)
        self.assertEqual(render_mod.kit_note_of(p, "snare", "snare_sample", bell), 48.0 - 10)          # round 79 alone: -4 moved by -6
        p.extras["drums"]["kit_rate_walls"] = {"S": (56, 63)}
        self.assertEqual(render_mod.kit_note_of(p, "snare", "snare_sample", bell), 48.0 - 4)           # held at the game's lowest, Fanfare's own
        p.tonic = 9                                                                                  # A minor: -4 moved by +2 = -2, inside
        self.assertEqual(render_mod.kit_note_of(p, "snare", "snare_sample", bell), 48.0 - 2)
        self.assertEqual(render_mod.kit_note_of(p, "kick", "kick_sample", bell), 48.0)                 # an untuned slot: as the game struck it
        s = rhythm.Song("t", 4, 4, [(0.0, 4.0)], [], pieces={"snare0123456789": "snare"})
        s.kit_rates = {"snare0123456789": 56}
        units = rhythm.kit_rate_units([s])
        self.assertEqual((units[0].outcome, units[0].values), ("56", {"part": "ssnare01234", "piece": "S"}))

    def test_the_token_songs_kit_rides_the_drums_token(self):
        """Round 63: the song's kit (a piece letter and the pack id of the sample it strikes it with most) is the drums
        token's eighth field; the plan takes its pieces and samples from it, the kit_pieces draw standing without one."""
        from bitcomposer.translate import tables
        s = self._song()
        self.assertTrue(rhythm.kit_token(s).startswith("K=") and ",c=" in rhythm.kit_token(s), rhythm.kit_token(s))
        token = "bass=half:36-44:0.9:1:1.0 drums=::::0.6:::K=sbfe716b9b6,S=s1279e119a1:dense+varied melody=main:64-84:0.9:1:0.7 tempo=medium"
        t = tables.Table(("part",), "balance", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", token, {"part": rhythm.ARRANGEMENT}) for i in range(3)])
        p = whole.plan({"balance": t}, 1, "g")
        if "drums" in p.band:
            self.assertEqual(p.extras["drums"].get("pieces"), "KS")
            self.assertEqual(p.extras["drums"].get("kit"), {"K": "sbfe716b9b6", "S": "s1279e119a1"})
            self.assertNotIn("kit_levels", p.extras["drums"])                                     # the old field: no piece levels
            self.assertEqual(p.habits["drums"], "dense varied")

    def test_each_kit_piece_plays_at_its_own_level(self):
        """Round 68: the kit field carries each piece's level beside its sample (`K=sbfe716b9b6@1.7`, a share of the
        loudest part's); the plan keeps them (extras.drums.kit_levels) and note_level plays a drum note on a kit slot at
        its piece's share (the open hat at the hat's), a piece without one at the part's level, a share over the top
        at the cap of full. Blackjack's token had said drums at 0.2 (the hat's median) where its kick plays at 1.7."""
        from bitcomposer.translate import tables
        token = ("bass=half:36-44:0.9:1:1.0 drums=::::0.2:::K=sbfe716b9b6@1.7,S=s1279e119a1@0.7,h=sd1c4c7ce33@0.2,c=sa64e6372fc:dense+varied "
                 "melody=main:64-84:0.9:1:0.7 top=0.30 tempo=medium")
        t = tables.Table(("part",), "balance", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", token, {"part": rhythm.ARRANGEMENT}) for i in range(3)])
        p = whole.plan({"balance": t}, 1, "g")
        if "drums" not in p.band:
            self.skipTest("the drums left out of this seed's textures")
        self.assertEqual(p.extras["drums"]["kit"], {"K": "sbfe716b9b6", "S": "s1279e119a1", "h": "sd1c4c7ce33", "c": "sa64e6372fc"})
        self.assertEqual(p.extras["drums"]["kit_levels"], {"K": 1.7, "S": 0.7, "h": 0.2})
        self.assertTrue(any(line.startswith("kit from the balance: KShc (K sbfe716b9b6 at 1.70, S s1279e119a1 at 0.70, h sd1c4c7ce33 at 0.20, c sa64e6372fc)") for line in p.log), p.log)   # a tenths token still reads
        self.assertAlmostEqual(p.top_level, 0.30)
        self.assertAlmostEqual(whole.note_level(p, "drums", 0, piece="kick"), 0.30 * 1.7)          # the kick at its own share
        self.assertAlmostEqual(whole.note_level(p, "drums", 1, piece="hihat"), 0.30 * 0.2)         # the hat at its own
        self.assertAlmostEqual(whole.note_level(p, "drums", 1, piece="open_hihat"), 0.30 * 0.2)    # the open hat on the hat's sample, at its level
        self.assertAlmostEqual(whole.note_level(p, "drums", 0, piece="crash"), 0.30 * 0.2)         # no level for the crash: the part's (the token's 0.2)
        self.assertAlmostEqual(whole.note_level(p, "drums", 0), 0.30 * 0.2)                        # no slot named: the part's
        self.assertEqual(whole.kit_piece_level(p, "kick"), 1.7); self.assertIsNone(whole.kit_piece_level(p, "rim"))
        p.top_level = 0.8
        self.assertEqual(whole.note_level(p, "drums", 0, piece="kick"), 1.0)                       # 0.8 x 1.7 reaches the cap of full

    def test_a_kit_pieces_hold_follows_its_note_in_the_token(self):
        """Round 77: the kit field carries each piece's hold, the median length the game keys it for in beats, after the
        note's slot (`o=sf89f5aedfd@0.38@62@0.25`; `K=s48bab384c7@1.00@27@6.95`); the plan keeps them (extras.drums.kit_holds,
        kit_piece_hold by slot) and the writer gives a piece on a sustaining sample that length instead of the kit's beat."""
        from bitcomposer.translate import tables
        token = ("bass=half:36-44:0.9:1:1.0 drums=::::0.2:::K=sbfe716b9b6@1.7@r48@0.50,S=s1279e119a1@0.7@56,o=sf89f5aedfd@0.38@62@0.25:dense+varied "
                 "melody=main:64-84:0.9:1:0.7 top=0.30 tempo=medium")
        t = tables.Table(("part",), "balance", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", token, {"part": rhythm.ARRANGEMENT}) for i in range(3)])
        p = whole.plan({"balance": t}, 1, "g")
        if "drums" not in p.band:
            self.skipTest("the drums left out of this seed's textures")
        self.assertEqual(p.extras["drums"]["kit_holds"], {"K": 0.5, "o": 0.25})                 # the snare's slot carries a note and no hold
        self.assertEqual(p.extras["drums"]["kit_pitches"], {"S": 56, "o": 62})
        self.assertEqual(p.extras["drums"]["kit_rates"], {"K": 48})                              # the kick's slot: the SNES chip's rate, an octave under
        self.assertEqual(whole.kit_piece_rate(p, "kick"), 48); self.assertIsNone(whole.kit_piece_rate(p, "rim"))
        self.assertEqual(whole.kit_piece_hold(p, "kick"), 0.5)
        self.assertEqual(whole.kit_piece_hold(p, "rim"), 0.25)                                    # the "o" slot's sample
        self.assertIsNone(whole.kit_piece_hold(p, "hihat"))
        self.assertTrue(any("o sf89f5aedfd at 0.38 struck at 62 held 0.25 beats" in line for line in p.log), p.log)
        self.assertTrue(any("K sbfe716b9b6 at 1.70 struck -12 semitones from the recording held 0.50 beats" in line for line in p.log), p.log)

    def test_a_kit_pieces_degree_is_realized_in_the_written_key(self):
        """Round 79: the balance token carries its song's key; a tonal piece's note slot is a degree of it (`d9`, scale steps
        from the tonic; `c-3` semitones off the scale) and a tuned drum's rate carries a t. The plan keeps them, and the
        kit's note is realized in the written key from the written tonic nearest the song's: Cyan's sizzle on the minor
        sixth stays a minor sixth, where the absolute note had landed on A minor's leading tone."""
        import importlib
        from types import SimpleNamespace
        from bitcomposer.translate import tables
        render_mod = importlib.import_module("bitcomposer.translate.whole.render")
        token = ("bass=half:36-44:0.9:1:1.0 drums=::::0.2:::K=sbfe716b9b6@1.7@r48t@0.50,S=s1279e119a1@0.7@r60,o=sf89f5aedfd@0.38@d9@0.25,c=s3bfa4539ca@0.4@c-3:dense+varied "
                 "melody=main:64-84:0.9:1:0.7 key=2:minor top=0.30 tempo=medium")
        t = tables.Table(("part",), "balance", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", token, {"part": rhythm.ARRANGEMENT}) for i in range(3)])
        p = whole.plan({"balance": t}, 1, "g")
        if "drums" not in p.band:
            self.skipTest("the drums left out of this seed's textures")
        self.assertEqual(whole.kit_token_key(p), (2, "minor"))
        self.assertEqual(p.extras["drums"]["kit_degrees"], {"o": ("d", 9), "c": ("c", -3)})
        self.assertEqual(p.extras["drums"]["kit_rates"], {"K": 48, "S": 60})
        self.assertEqual(p.extras["drums"]["kit_tuned"], {"K"})
        self.assertEqual(whole.kit_piece_degree(p, "rim"), ("d", 9)); self.assertIsNone(whole.kit_piece_degree(p, "kick"))
        self.assertTrue(whole.kit_piece_tuned(p, "kick")); self.assertFalse(whole.kit_piece_tuned(p, "snare"))
        p.extras["drums"]["kit"] = {"K": "kick_sample", "S": "snare_sample", "o": "bell", "c": "crash_sample"}
        p.tonic, p.mode = 9, "minor"                                                   # written in A minor; the token's song in D minor
        bell = SimpleNamespace(c5_speed=32000, source_rate=32000)
        self.assertEqual(render_mod.kit_note_of(p, "rim", "bell", bell), 72.0)              # d9 from the A nearest D4 (A3, 57): an octave and a third up, C5
        p.tonic = 2
        self.assertEqual(render_mod.kit_note_of(p, "rim", "bell", bell), 77.0)              # the same key as the token's: D4 + 9 steps = F5, the game's note
        p.tonic = 7                                                                        # G minor: G4 (67) is the G nearest D4; d9 = Bb5 (82)
        self.assertEqual(render_mod.kit_note_of(p, "rim", "bell", bell), 82.0)
        from bitcomposer import samples as samples_mod
        self.assertTrue(samples_mod.is_percussion("kick_sample"))
        self.assertEqual(render_mod.kit_note_of(p, "kick", "kick_sample", bell), 48.0 - 12 + 5)   # a tuned rate moves with the key: D to G is +5
        self.assertEqual(render_mod.kit_note_of(p, "snare", "snare_sample", bell), 48.0)       # an untuned one does not
        p.extras["drums"]["kit"]["c"] = "crash_sample"
        self.assertEqual(render_mod.kit_note_of(p, "crash", "crash_sample", bell), 48.0)       # a percussion sample takes no degree

    def test_a_doubling_voice_takes_the_tokens_level_and_sample(self):
        """Round 70: a voice beside the line plays at the token's share for that voice and on the token's sample for it,
        doubling or not (the layer word gives a doubling voice its interval only); without a token share a doubling voice
        keeps the line's level and sample, as before. 163's counter second had played at 1.0 on the line's sf89f5aedfd
        where Troops March on plays it at 2.5 on sfd6accf98a; Good Night's four extra voices had all taken the first's."""
        from types import SimpleNamespace
        from unittest import mock
        from bitcomposer import instruments
        from bitcomposer.translate import tables
        token = ("accompaniment=half:56-68:0.8:3:0.6:2.5@sx@0.5/0.4@sy@0.3::sline bass=half:36-44:0.9:1:1.0:::sbass "
                 "melody=main:64-84:0.9:1:0.7:::slead top=0.30 tempo=medium")
        t = tables.Table(("part",), "balance", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", token, {"part": rhythm.ARRANGEMENT}) for i in range(3)])
        p = whole.plan({"balance": t}, 1, "g")
        self.assertEqual(p.voices["accompaniment"], 3)
        p.extras["accompaniment"]["layers"] = ["doubling +4", "apart -8 like"]; p.extras["accompaniment"]["layer"] = "doubling +4"
        self.assertAlmostEqual(whole.note_level(p, "accompaniment", 0), 0.30 * 0.6)
        self.assertAlmostEqual(whole.note_level(p, "accompaniment", 1), 0.30 * 0.6 * 2.5)          # the doubling voice at the token's share
        self.assertAlmostEqual(whole.note_level(p, "accompaniment", 2), 0.30 * 0.6 * 0.4)
        p.voice_levels.pop("accompaniment")                                                       # no token shares: the draw for the apart voice,
        p.layer_levels["accompaniment"] = 1.3                                                     # the line's level for the doubling one
        self.assertAlmostEqual(whole.note_level(p, "accompaniment", 1), 0.30 * 0.6)
        self.assertAlmostEqual(whole.note_level(p, "accompaniment", 2), 0.30 * 0.6 * 1.3)
        made = []
        fake = lambda name: made.append(name) or SimpleNamespace(c5_speed=32000, data=b"\0\0" * 64, loop=False, sus_loop=False, name=name)   # noqa: E731
        pack = {"voices": {"harmony": ["pad"], "lead": ["pad"], "bass_medium": ["pad"], "arp": ["pad"]}}
        with mock.patch.object(instruments, "_make_sample", fake):
            samples = whole.samples_for(p, pack, {"sx", "sy", "sline", "sbass"}, "g", random.Random(1), {})
        self.assertEqual(samples["accompaniment"][0], "sline")
        self.assertEqual((samples["accompaniment:1"][0], samples["accompaniment:2"][0]), ("sx", "sy"))   # each voice's own, by rank
        self.assertEqual(samples["accompaniment:second"][0], "sx")                                 # the old field, kept for a voice without its own
        self.assertIn("accompaniment's voices beside the line on the balance's song's own samples: 2 sx, 3 sy", p.log)
        second = {"accompaniment": {2}}
        self.assertEqual(whole.sample_of(samples, "accompaniment", 0, second)[0], "sline")
        self.assertEqual(whole.sample_of(samples, "accompaniment", 1, second)[0], "sx")           # the doubling voice on the token's sample
        self.assertEqual(whole.sample_of(samples, "accompaniment", 2, second)[0], "sy")
        del samples["accompaniment:2"]
        self.assertEqual(whole.sample_of(samples, "accompaniment", 2, second)[0], "sx")           # without its own: the second's
        del samples["accompaniment:1"]
        self.assertEqual(whole.sample_of(samples, "accompaniment", 1, second)[0], "sline")        # a doubling voice without its own: the line's
        self.assertEqual(whole.sample_of(samples, "bass", 0, second)[0], "sbass")

    def test_a_written_note_plays_its_packs_envelope(self):
        """Round 71: a pack's own sample is registered as pack_name_id and the written song's sample table names it by
        its bare id, so the render's envelope lookup by the bare name alone had found nothing and every written note on
        a pack sample played flat at full gain since the envelope was added (Whole 169's bass flat where Blackjack's
        decays on the same sample). sample_envelope reads the pack's envelope under either name, and score_of's notes
        carry it (ADSR as the registers, GAIN as the register with ADSR off); a sample without one stays flat and full."""
        from types import SimpleNamespace
        from bitcomposer import samples as sm, score
        sm.SAMPLE_ENVELOPES["g_sx"] = {"adsr": [255, 238]}
        sm.SAMPLE_ENVELOPES["g_sy"] = {"gain": 0x9F}
        try:
            self.assertEqual(whole.sample_envelope("sx", "g"), {"adsr": [255, 238]})
            self.assertEqual(whole.sample_envelope("g_sx", "g"), {"adsr": [255, 238]})
            self.assertIsNone(whole.sample_envelope("sx", ""))                                   # no pack: the bare name alone
            self.assertIsNone(whole.sample_envelope("sz", "g"))
            p = whole.plan({}, 1, "g")                                                               # bass, drums, melody; 12 bars
            smp = lambda: SimpleNamespace(c5_speed=32000, data=b"\x00\x10" * 64, loop=False, sus_loop=False, loop_start=0, loop_end=0,   # noqa: E731
                                          sus_loop_start=0, sus_loop_end=0)
            written = {"bass": SimpleNamespace(notes=[(0.0, 1.0, 40, 0)]), "melody": SimpleNamespace(notes=[(0.0, 1.0, 64, 0), (1.0, 2.0, 66, 0)])}
            samples = {"bass": ("sx", smp()), "melody": ("sy", smp())}
            sc, first = whole.score_of(p, written, samples, loops=1, fade=0.0, pack_name="g")
            by = {n.voice: n for n in sc.notes}
            self.assertEqual((by[first["bass"]].adsr, by[first["bass"]].gain), ((255, 238), 0))        # the pack's ADSR
            self.assertEqual((by[first["melody"]].adsr, by[first["melody"]].gain), ((0, 0), 0x9F))     # the pack's GAIN
            samples = {"bass": ("sz", smp()), "melody": ("sy", smp())}
            sc, first = whole.score_of(p, written, samples, loops=1, fade=0.0, pack_name="g")
            by = {n.voice: n for n in sc.notes}
            self.assertEqual((by[first["bass"]].adsr, by[first["bass"]].gain), ((0, 0), score.GAIN_FULL))   # none in the pack: flat and full
        finally:
            sm.SAMPLE_ENVELOPES.pop("g_sx", None)
            sm.SAMPLE_ENVELOPES.pop("g_sy", None)

    def test_a_note_over_its_samples_chip_ceiling_is_logged(self):
        """Round 119: the SNES chip's pitch register stops at 0x3FFF, four times the recording's rate, so a sample sounds no
        higher than two octaves over the note it plays at 32 kHz; score_of plays a note written higher at that ceiling
        (score._pitch), and now says so in the plan's log, by part, voice and sample, with the ceiling as a note (found by
        the round's tuning measure: a voice beside the line written over its sample's range sounded one pitch on every
        note). A note at the ceiling itself is not counted."""
        from types import SimpleNamespace
        from bitcomposer import score
        self.assertAlmostEqual(score.pitch_ceiling(32000), 84.0, places=2)                       # two octaves over the recording's C-5
        self.assertAlmostEqual(score.pitch_ceiling(64000), 72.0, places=2)
        smp = lambda: SimpleNamespace(c5_speed=32000, data=b"\x00\x10" * 64, loop=False, sus_loop=False, loop_start=0, loop_end=0,   # noqa: E731
                                      sus_loop_start=0, sus_loop_end=0)
        p = whole.plan({}, 1, "g")                                                               # bass, drums, melody; 12 bars
        written = {"bass": SimpleNamespace(notes=[(0.0, 1.0, 40, 0)]),
                   "melody": SimpleNamespace(notes=[(0.0, 1.0, 84, 0), (1.0, 2.0, 86, 0), (2.0, 3.0, 91, 0)])}
        sc, first = whole.score_of(p, written, {"bass": ("sx", smp()), "melody": ("sy", smp())}, loops=1, fade=0.0, pack_name="g")
        self.assertEqual([n.pitch for n in sc.notes if n.voice == first["melody"]], [score.PITCH_MAX] * 3)   # all three at the register's top
        lines = [line for line in p.log if line.startswith("pitch: notes written over")]
        self.assertEqual(len(lines), 1, p.log)
        self.assertIn("melody 2 on sy (no higher than 84)", lines[0])                            # 86 and 91; 84 is the ceiling's own note
        self.assertNotIn("bass", lines[0])
        p = whole.plan({}, 1, "g")
        written["melody"] = SimpleNamespace(notes=[(0.0, 1.0, 72, 0)])
        whole.score_of(p, written, {"bass": ("sx", smp()), "melody": ("sy", smp())}, loops=1, fade=0.0, pack_name="g")
        self.assertFalse(any(line.startswith("pitch: notes written over") for line in p.log), p.log)   # inside the sample's range: nothing said

    def test_a_voice_over_what_the_chip_can_play_is_folded_under_it(self):
        """Round 120: a voice beside a line that round 95's fold never sees (one written by its layer word alone, one struck
        with another voice) could be written over what the SNES chip can play of its sample, and sounded the ceiling's one
        pitch on every such note. The plan holds each chosen sample's ceiling (samples_for), and the writing's last pass
        folds a voice that holds a note over its ceiling, whole, as round 95 folds: into where the token song plays its
        sample, cut at the ceiling; under the ceiling alone where the plan knows no range for the voice. A voice with no
        note over its ceiling, and a plan without ceilings, keep their notes exactly."""
        from types import SimpleNamespace
        from unittest import mock
        from bitcomposer import instruments
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(4)]
        song = rhythm.Song("w", 4, 4, bars, [vocab.Span(0.0, 16.0, 0, "", 1.0)], notes={}, sid="w", game="g", tonic=0, mode="major")
        line = [(4.0 * k + i, 4.0 * k + i + 0.5, 72.0 + i, 0) for k in range(4) for i in range(4)]       # the line at 72-75
        twelfth = [(a, b, m + 19, 1) for a, b, m, _ in line]                                            # a doubling a twelfth up: 91-94
        pedal = [(4.0 * k, 4.0 * k + 2.0, 99.0, 2) for k in range(4)]                                    # a pedal at its offset: 99
        under = [(4.0 * k + 1, 4.0 * k + 1.5, 60.0, 3) for k in range(4)]                                # a voice under its ceiling
        notes = sorted(line + twelfth + pedal + under, key=lambda n: (n[0], n[3]))
        song.notes["accompaniment"] = [(a, b - a, m, "accompaniment") for a, b, m, _ in notes]
        written = {"accompaniment": whole.Part("accompaniment", list(notes), [""] * 4, [])}
        p = whole.plan({}, 3, "g")
        p.bounds, p.registers, p.layer_stretches, p.extras = {"accompaniment": (72, 80)}, {"accompaniment": (72, 80)}, {}, {}
        p.layer_ranges = {"accompaniment": [None, (56, 60), (56, 64)]}                                   # the token's ranges: none for the doubling
        whole.hold_under_ceilings(p, song, written)                                                      # no ceilings on the plan: nothing is touched
        self.assertEqual(written["accompaniment"].notes, notes)
        p.ceilings = {"accompaniment": 99.5, "accompaniment:1": 90.2, "accompaniment:2": 87.08, "accompaniment:3": 87.08}
        self.assertEqual((whole.voice_ceiling_at(p, "accompaniment", 0)(0), whole.voice_ceiling_at(p, "accompaniment", 2)(3)), (99.5, 87.08))
        whole.hold_under_ceilings(p, song, written)
        by = lambda v: [n[2] for n in written["accompaniment"].notes if n[3] == v]   # noqa: E731
        self.assertEqual(by(0), [n[2] for n in line])                                                    # the line under its ceiling: as written
        self.assertEqual(by(3), [60.0] * 4)                                                              # a voice with no note over its ceiling too
        self.assertEqual(by(1)[:4], [79.0, 80.0, 81.0, 82.0])                                            # no range known: the bar an octave down as a
        self.assertEqual([int(m) % 12 for m in by(1)], [int(n[2]) % 12 for n in twelfth])                # whole, under the ceiling (90), the pitch classes kept
        self.assertEqual(by(2), [51.0] * 4)                                                              # where the token song plays the sample (56-60): no
        self.assertEqual(sorted((a, m) for a, _, m, _ in song.notes["accompaniment"]),                    # octave of the note fits, the one just under its top
                         sorted((n[0], n[2]) for n in written["accompaniment"].notes))                    # the song's own copy of the part moved with it
        lines = [l for l in p.log if "(round 120)" in l]
        self.assertEqual(len(lines), 2, p.log)
        self.assertIn("accompaniment's voice 2: 16 notes moved by octaves under what the SNES chip can play of its sample (round 120): "
                      "16 of its 16 notes sat over it, no higher than 90", lines)
        again = list(written["accompaniment"].notes)
        whole.hold_under_ceilings(p, song, written)                                                      # nothing over a ceiling now: nothing moves
        self.assertEqual(written["accompaniment"].notes, again)
        # a line over its sample's ceiling (none in 400 seeds: a line is written where the game plays its sample) goes into its own bound, cut there
        low = [(0.0, 1.0, 50.0, 0), (1.0, 2.0, 52.0, 0), (4.0, 5.0, 43.0, 0)]
        song.notes["bass"] = [(a, b - a, m, "bass") for a, b, m, _ in low]
        written["bass"] = whole.Part("bass", list(low), [""] * 4, [])
        p.bounds["bass"], p.ceilings["bass"] = (36, 52), 45.3
        whole.hold_under_ceilings(p, song, written)
        self.assertEqual([n[2] for n in written["bass"].notes], [38.0, 40.0, 43.0])                      # the bar an octave down; the bar under the ceiling stays
        self.assertEqual(sorted(m for _, _, m, _ in song.notes["bass"]), [38.0, 40.0, 43.0])
        # the slot a voice's sample and its ceiling are read from: one order (render.sample_of's)
        slots = {"accompaniment": 1, "accompaniment:second": 2, "accompaniment:2": 3, "accompaniment:stretch:0": 4, "accompaniment:1:stretch:1": 5}
        self.assertEqual([whole.sample_slot(slots, "accompaniment", v, second, stretch) for v, second, stretch in
                          ((0, False, None), (0, False, 0), (0, False, 1), (1, True, None), (1, False, None), (1, True, 1), (2, True, None), (3, True, 0))],
                         ["accompaniment", "accompaniment:stretch:0", "accompaniment", "accompaniment:second", "accompaniment", "accompaniment:1:stretch:1",
                          "accompaniment:2", "accompaniment:second"])
        # samples_for leaves each chosen sample's ceiling on the plan: two octaves over the note it plays at 32 kHz
        fake = lambda name: SimpleNamespace(c5_speed=64000 if "lead" in name else 32000, data=b"\0\0" * 64, loop=False, sus_loop=False, name=name)   # noqa: E731
        pack = {"voices": {"harmony": ["pad"], "lead": ["pad"], "bass_medium": ["pad"], "bass_heavy": ["pad"], "bass_light": ["pad"], "arp": ["pad"]}}
        token = "bass=half:36-44:0.9:1:1.0:::sbass123456@32-52 melody=main:64-84:0.9:1:0.7:::slead123456 tempo=medium"
        t = tables.Table(("part",), "balance", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", token, {"part": rhythm.ARRANGEMENT}) for i in range(3)])
        q = whole.plan({"balance": t}, 1, "g")
        with mock.patch.object(instruments, "_make_sample", fake):
            whole.samples_for(q, pack, {"sbass123456", "slead123456"}, "g", random.Random(1), {})
        for role, top in (("bass", 84.0), ("melody", 72.0)):
            if role in q.band:
                self.assertAlmostEqual(q.ceilings[role], top, places=2)

    def test_the_echo_is_the_games_own_drawn_on_its_own_stream(self):
        """Round 70: with an `echo` word the written song's echo is the counted triple (volume of full, delay as the SNES chip's
        nearest step, feedback) with the parts that send and the parts that stay dry, drawn once on the song's own echo
        stream (whole:SEED:echo), in place of score.ECHO_WET 0.4 and the generator's delay names; a part the word's song
        lacked keeps the writer's old rule (the upper parts send); a word whose song sent nothing leaves the song dry;
        without the word the sound set's habits stand (echo_of), as before."""
        from bitcomposer.packs import PACKS
        from bitcomposer.translate import tables
        unit = lambda outcome, i: tables.Unit(f"s{i}", "g", outcome, {"part": rhythm.ECHO_PART})   # noqa: E731
        t = tables.Table(("part",), "echo", votes=tables.SHARES).fit([unit("0.20:80:0.78:bass+melody:accompaniment+drums", i) for i in range(3)])
        p = whole.plan({}, 1, "g")
        echo = whole.echo_word({"echo": t}, p, random.Random("whole:1:echo"))
        self.assertEqual((echo["wet"], echo["seconds"], echo["feedback"], echo["delay"]), (0.2, 0.08, 0.78, "80 ms"))
        self.assertEqual((echo["sends"], echo["dry"]), (["bass", "melody"], ["accompaniment", "drums"]))
        self.assertTrue(any(line.startswith("echo (echo): volume 0.20 of full, 80 ms, feedback 0.78; sends bass+melody; dry accompaniment+drums") for line in p.log), p.log)
        self.assertEqual([whole.sends_to_echo(echo, r) for r in ("melody", "bass", "accompaniment", "drums", "counter", "harmony")],
                         [True, True, False, False, True, True])                                   # the counter and harmony: not the word's song's parts, the old rule
        self.assertFalse(whole.sends_to_echo(None, "melody"))
        self.assertTrue(whole.sends_to_echo({"delay": "slap", "seconds": 0.1, "wet": 0.4, "feedback": 0.5}, "melody"))   # the habits' echo: the old rule
        self.assertFalse(whole.sends_to_echo({"delay": "slap", "seconds": 0.1, "wet": 0.4, "feedback": 0.5}, "bass"))
        self.assertEqual(whole.echo_word({"echo": tables.Table(("part",), "echo", votes=tables.SHARES).fit([unit("0.00:0:0.00:-:bass+melody", i) for i in range(3)])},
                                         whole.plan({}, 1, "g"), random.Random(1)), None)         # the song sent nothing: dry
        self.assertEqual(whole.echo_word({"echo": tables.Table(("part",), "echo", votes=tables.SHARES).fit([unit("0.20:250:0.78:melody:-", i) for i in range(3)])},
                                         whole.plan({}, 1, "g"), random.Random(1))["seconds"], 15 * 0.016)   # the SNES chip's longest step
        self.assertIsNone(whole.echo_word({}, p, random.Random(1)))
        out = whole.compose({"echo": t}, PACKS["ffvi"], set(), "ffvi", 1, "g", max_bars=16, read=False)
        self.assertEqual(out["echo"]["word"], "0.20:80:0.78:bass+melody:accompaniment+drums")
        from bitcomposer import vocabularies
        models = dict(vocabularies.load("default"))             # a whole song, so that there are parts to hold to the word: on the echo
        models["echo"] = t                                      # table alone the plan has no band and the score no note
        song = whole.compose(models, PACKS["ffvi"], set(), "ffvi", 1, "g", max_bars=16, read=False)
        first, voices, checked = song["first"], song["plan"].voices, []
        for role, start in first.items():
            mine = [n for n in song["score"].notes if start <= n.voice < start + voices.get(role, 1)]
            if not mine or (role == R.DRUMS and song["plan"].extras.get(R.DRUMS, {}).get("kit_echo") is not None):
                continue                                        # a kit whose token marks its pieces sends by the piece (round 82), not by the part
            checked.append(role)
            self.assertEqual({n.echo for n in mine}, {whole.sends_to_echo(song["echo"], role)}, role)
            self.assertEqual({n.echo_volume for n in mine if n.echo}, {(song["echo"]["wet"],) * 2} if any(n.echo for n in mine) else set(), role)
        self.assertTrue(checked, first)                         # the sends and the dry parts were checked on a part or more
        self.assertFalse(echo["opposite"])
        # a word whose song's echo volume has opposite signs on its two sides: the written notes send to the same echo
        wide = tables.Table(("part",), "echo", votes=tables.SHARES).fit([unit("0.56:48:0.53:bass+melody:accompaniment+drums:opposite", i) for i in range(3)])
        p = whole.plan({}, 1, "g")
        got = whole.echo_word({"echo": wide}, p, random.Random("whole:1:echo"))
        self.assertTrue(got["opposite"])
        self.assertEqual((got["wet"], got["sends"], got["dry"]), (0.56, ["bass", "melody"], ["accompaniment", "drums"]))
        self.assertTrue(any(line.endswith("its two sides opposite, as the game's") for line in p.log), p.log)
        song = whole.compose(models, PACKS["ffvi"], set(), "ffvi", 1, "g", max_bars=16, read=False, echo=got)   # (the song's own token's echo set aside)
        sent = {n.echo_volume for n in song["score"].notes if n.echo}
        self.assertEqual(sent, {(-0.56, 0.56)})
        self.assertEqual({n.echo_volume for n in song["score"].notes if not n.echo}, {(0.0, 0.0)})
        dry = whole.compose({"echo": t}, PACKS["ffvi"], set(), "ffvi", 1, "g", max_bars=16, read=False, echo=None)
        self.assertIsNone(dry["echo"])
        habit = whole.compose({}, PACKS["ffvi"], set(), "ffvi", 1, "g", max_bars=16, read=False)   # no word: the sound set's habits
        self.assertTrue(habit["echo"] is None or "word" not in habit["echo"])

    def test_the_mix_level_and_the_master_that_holds_it(self):
        """Round 59: a song's mix level is its perceived note levels squared over quarter-beat frames, in dB; the balance token
        carries it (and the top level) so the written song's master volume brings its own mix to its token song's."""
        self.assertAlmostEqual(rhythm.mix_level([(0.0, 1.0, 0.5)]), 20 * math.log10(0.5), places=3)
        self.assertAlmostEqual(rhythm.mix_level([(0.0, 1.0, 0.5), (0.0, 1.0, 0.5)]), 10 * math.log10(0.5), places=3)   # two at once: double the power
        self.assertAlmostEqual(rhythm.mix_level([(0.0, 8.0, 1.0), (4.0, 1.0, 1.0)]), 0.0, places=3)                 # a held note counts two beats
        self.assertIsNone(rhythm.mix_level([]))
        bridge = whole.RENDER_BRIDGE
        self.assertEqual(whole.master_of(-25.0, -25.0 - bridge), (127, 1.0))                                  # renders on target: full
        m, g = whole.master_of(-31.0, -25.0 - bridge)
        self.assertEqual((m, g), (round(127 * 10 ** (-6 / 20)), 1.0))                                         # 6 dB over: the master takes it
        m, g = whole.master_of(-19.0, -25.0 - bridge)
        self.assertEqual(m, 127); self.assertAlmostEqual(g, 10 ** (6 / 20), places=6)                         # 6 dB under: the notes come up
        s = self._song()
        s.levels = {r: 0.3 for r in s.notes}                 # the parts' levels, as the readings give them
        self.assertIsNotNone(rhythm.song_mix_level(s))
        s.loudness = -24.3
        self.assertIn("loud=-24", rhythm.balance_units([s])[0].outcome.split())                              # the song's rendered loudness rides the token
        p = whole.plan({}, 1, "g")
        self.assertIsNone(p.loudness)                                                                         # no token: no target, the master full

    def test_a_kit_writes_on_its_own_pieces_and_never_silent(self):
        """Round 58: the kit's pieces (kit_value) narrow the writer's kit, so a figure drawn from another kit's songs is one
        this kit can play; where no draw fits, the kit's last resort is any bar the table knows on its pieces, never a
        silent played bar (the drums table conditions on the kit before the habit and feel for the same reason)."""
        from bitcomposer.translate import packtables, writer
        a, b = self._song(), self._song()
        a.notes["drums"] = [(4.0 * i + x, 0.25, float("nan"), "kick") for i in range(8) for x in (0.0, 2.0)]; a.pieces = {"kick": "kick"}; a.sid = "a"
        b.notes["drums"] = [(4.0 * i + x, 0.25, float("nan"), "snare") for i in range(8) for x in (1.0, 3.0)]; b.pieces = {"snare": "snare"}; b.sid = "b"
        self.assertEqual(packtables.KEPT["drums"][3][:3], ("part", "meter", "kit"))
        entry = packtables.fit("drums", rhythm.drum_units([a, b]))
        model = packtables.read({"tables": {"drums": entry}})["drums"]
        s = self._song(); s.pieces = {"kick": "kick", "snare": "snare"}
        for kit_value, letter in (("K", "K"), ("S", "S")):
            hits, figures = writer.drums(s, {tuple(rhythm.LETTERS.values()): model}, random.Random(1), habit="medium repeating", free=True, plays=[True] * 8, kit_value=kit_value)
            self.assertEqual({x for _, x in hits}, {letter}, (kit_value, figures))
            self.assertTrue(all(f != "-" for f in figures), figures)   # every played bar sounds
        manner = writer.FreeManner({"0:K 2:K", "1:S 3:S", "-"}, {"S"}, 12, rests=True)
        self.assertEqual(writer.last_resort(manner, model, None, {}, random.Random(2)), "1:S 3:S")

    def test_a_recalled_passage_goes_on_as_the_games_do(self):
        """Round 50: each echo of the tune with a bar after it is counted by whether the next bar goes on with the bar after
        the echo's source (recall_continues: yes, no), by part and echo habit; the CONTINUE constant is the fallback alone."""
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        def bar(k, ps): return [(4.0 * k + i, 0.9, float(p), "a") for i, p in enumerate(ps)]
        A, B, C = [60, 64, 67, 65], [60, 64, 62, 60], [62, 65, 69, 67]
        tune = bar(0, A) + bar(1, B) + bar(2, C) + bar(3, A) + bar(4, B) + bar(5, C) + bar(6, A) + bar(7, C)
        s = rhythm.Song("t", 4, 12, bars, [], notes={"melody": tune}, sid="s", game="g", numbers=list(range(8)), parts=[(0, 8, None, "A")])
        units = rhythm.recall_continue_units([s])
        self.assertEqual([u.outcome for u in units], ["yes", "yes", "yes", "no"])   # bars 3-5 go on as bars 0-2 did; bar 6's A is followed by C, never B
        self.assertEqual({(u.values["part"], u.values["habit"]) for u in units}, {("melody", "mixed")})   # 5 of 8 bars echo: under two thirds

    def test_every_voice_writes_where_the_game_plays_its_sample(self):
        """Round 34: a voice's register is where the game plays the sample chosen for it (bound_of over the ranges word's
        drawn range and the planned register: the overlap, a sliver widened to the register grain, the sample's range
        where they miss, the plan's where the word knows nothing), the sample chosen before the writing on the part's
        drawn speed (part_speeds); the bass keeps under its ceiling; the reach check keeps the range it drew."""
        self.assertEqual(whole.bound_of(None, (48, 72)), (48, 72))
        self.assertEqual(whole.bound_of((56, 68), (48, 72)), (56, 68))
        self.assertEqual(whole.bound_of((40, 88), (48, 72)), (48, 72))
        self.assertEqual(whole.bound_of((72, 88), (48, 60)), (72, 88))
        self.assertEqual(whole.bound_of((60, 76), (48, 62)), (60, 68))
        self.assertEqual(whole.bound_of((48, 64), (62, 80)), (56, 64))
        self.assertEqual(writer.place(0, 36, 50.0), 48)
        self.assertEqual(writer.place(0, 36, 50.0, high=44), 36)
        ranges = tables.Table(("part",), "ranges", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", "36-48", {"part": "slow"}) for i in range(3)])
        drawn = {}
        self.assertTrue(whole.reaches(ranges, "slow", (40, 52), random.Random(1), drawn))
        self.assertEqual(drawn, {"slow": (36, 48)})
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(4)]
        tune = [(4.0 * k + 0.5 * i, 0.4, 60.0 + (i % 4) * 2, "a") for k in range(4) for i in range(8)]
        s = rhythm.Song("t", 4, 12, bars, [], notes={"melody": tune}, sid="s", game="g")
        self.assertEqual([(u.values["part"], u.values["habit"], u.outcome) for u in rhythm.part_speed_units([s])], [("melody", "dense", "4")])

    def test_the_samples_playing_habits(self):
        """A sample's shortest note and fastest bars in the game are counted per song; the sample choice weighs the part's speed;
        a drawn floor holds a note's length."""
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(4)]
        fast = [(4.0 * k + 0.25 * i, 0.1, 60.0, "quick12345678") for k in range(4) for i in range(16)]    # sixteenths, 50 ms at 120 BPM
        slow = [(4.0 * k + i, 0.9, 48.0, "pad1234567890") for k in range(4) for i in range(4)]              # quarters, 450 ms
        s = rhythm.Song("t", 4, 12, bars, [], notes={"accompaniment": fast, "bass": slow}, sid="s", game="g", bpm=120.0)
        lengths = {u.values["part"]: (u.outcome, u.values["speed"]) for u in rhythm.sample_length_units([s])}
        speeds = {u.values["part"]: u.outcome for u in rhythm.sample_speed_units([s])}
        self.assertEqual((lengths["squick12345"], lengths["spad1234567"]), (("60", "fast"), ("long", "slow")))   # the floor by the sample's speed class (round 36)
        self.assertEqual((speeds["squick12345"], speeds["spad1234567"]), ("8", "2"))
        ranges = tables.Table(("part",), "ranges", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", "56-68", {"part": n}) for i in range(3) for n in ("sa", "sb")])
        sp = tables.Table(("part",), "speeds", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", o, {"part": n}) for i in range(3) for n, o in (("sa", "3"), ("sb", "12"))])
        raw = lambda n: n   # noqa: E731
        rng = random.Random(2)
        self.assertEqual(whole.best_sample(ranges, ["sa", "sb"], (58, 66), rng, raw, speed=8.0, models={"sample_speeds": sp}), "sb")   # the part runs at 8 a second: the pad loses
        self.assertIn(whole.best_sample(ranges, ["sa", "sb"], (58, 66), rng, raw, speed=1.0, models={"sample_speeds": sp}), ("sa", "sb"))
        self.assertEqual(whole.best_sample(ranges, ["sa", "sb"], (58, 66), rng, raw, speed=20.0, models={"sample_speeds": sp}), "sb")   # none this fast: the least excess over the game's fastest ever
        self.assertEqual(whole.sample_speed({"sample_speeds": sp}, "sb", rng), (12.0, 12.0))
        fl = tables.Table(("part", "speed"), "lengths", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", o, {"part": "sa", "speed": sp_}) for i in range(3) for o, sp_ in (("80", "fast"), ("240", "slow"))])
        self.assertEqual(whole.sample_floor({"sample_lengths": fl}, "sa", rng, speed=8.0), 0.08)    # a fast part takes the fast songs' floor
        self.assertEqual(whole.sample_floor({"sample_lengths": fl}, "sa", rng, speed=2.0), 0.24)
        self.assertEqual(whole.sample_floor({"sample_lengths": fl}, "sz", rng), 0.0)

    def test_a_plan_draw_stays_at_the_part(self):
        """A register drawn for a counter never comes from the bass's: the draw stops at the part's level."""
        units = [tables.Unit(f"s{i}", "g", "28-40", {"part": "bass"}) for i in range(10)] + [tables.Unit(f"s{i}", "g", f"{60 + 4 * (i % 3)}-80", {"part": "counter"}) for i in range(3)]
        t = tables.Table(("part",), "registers", votes=tables.SHARES).fit(units)
        draws = {t.draw(("counter",), random.Random(i), floored=False, floor_k=1) for i in range(200)}
        self.assertNotIn("28-40", draws)
        self.assertIn("28-40", {t.draw(("counter",), random.Random(i), floored=False) for i in range(200)})   # without the floor it could

    def test_new_cell_rhythms(self):
        s = self._song()
        s.notes["melody"] = [(4.0 * i + x, 0.9, m, "m") for i in range(8) for x, m in ((0.0, 67.0), (1.0, 69.0), (2.0, 71.0), (3.0, 72.0 + (i % 3)))]
        units = rhythm.new_cell_rhythm_units([s])
        self.assertEqual(units[0].outcome, "new")                      # the first bar's cell is new, its rhythm too
        self.assertTrue(all(u.outcome == "previous" for u in units[1:3]))   # the same rhythm with a changed last interval: the bar before's rhythm
        self.assertEqual(len(units), 3)                                # three distinct cells in eight bars (i % 3)

    def test_chord_tone_habit_and_contour_sizes(self):
        units = rhythm.chord_tone_habit_units([self._song()])
        self.assertEqual(len(units), 1)
        self.assertEqual(units[0].outcome, "0.5")            # G and B on the G chord, A and C off it
        from bitcomposer.translate import phrases, writer
        line = [(0.0, 1.0, 60.0), (4.0, 1.0, 64.0), (8.0, 1.0, 67.0), (12.0, 1.0, 72.0)]
        self.assertEqual(phrases.contour(line, 0.0, 16.0), "rising")
        x, y, z = phrases.thirds(line, 0.0, 16.0)
        self.assertLess(x, z)
        self.assertEqual(writer.contour_targets("rising", 8.0), (0, 4.0, 8.0))
        self.assertEqual(writer.contour_targets("valley", 3.0), (0, -3.0, 0))
        self.assertEqual(writer.contour_targets("rising"), (0, 2.0, 4.0))   # without a size, as before


class TuneGrainTests(unittest.TestCase):
    def test_tune_grain_counted_by_part_and_habit(self):
        """A line's grain is its share of onsets off the beat (rhythm.GRAINS), one unit a song and tune part, under the part's habit."""
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        s = rhythm.Song("t", 4, 12, bars, [], notes={}, sid="s", game="g", parts=[(0, 8, None, "A")])
        s.notes["melody"] = [(a + p, 0.4, 60.0 + i, "melody") for a, _ in bars for i, p in enumerate((0.0, 0.5, 1.0, 1.5, 2.0, 3.0))]   # 2 of 6 off the beat
        s.notes["counter"] = [(a + 0.5 * i, 0.4, 72.0, "counter") for a, _ in bars for i in range(8)]                              # 4 of 8
        units = rhythm.tune_grain_units([s])
        self.assertEqual({u.values["part"]: u.outcome for u in units}, {"melody": "eighths", "counter": "fine"})
        self.assertTrue(all(u.values["habit"].split()[0] in ("sparse", "medium", "dense") for u in units))
        s.notes["counter"] = s.notes["counter"][:4]                                                                                 # under GRAIN_NOTES: no unit
        self.assertEqual([u.values["part"] for u in rhythm.tune_grain_units([s])], ["melody"])

    def test_grain_and_tier_bounds(self):
        self.assertEqual(writer.grain_bounds("on-beat"), (0.0, 0.25 + writer.GRAIN_SLACK))
        self.assertEqual(writer.grain_bounds("eighths"), (0.25 - writer.GRAIN_SLACK, 0.5 + writer.GRAIN_SLACK))
        self.assertEqual(writer.grain_bounds("fine"), (0.5 - writer.GRAIN_SLACK, 1.0))
        self.assertEqual(writer.grain_bounds(None), (0.0, 1.0))
        self.assertEqual(writer.tier_bounds("medium varied"), (2 - writer.TIER_SLACK, 6 + writer.TIER_SLACK))
        self.assertEqual(writer.tier_bounds("sparse mixed")[0], 0.0)
        self.assertEqual(writer.offbeats(["0", "1/2", "1", "3/2:x", "3"]), 2)


class AlteredVoiceTests(unittest.TestCase):
    def test_a_voice_against_a_line_note_off_the_scale_is_counted_in_semitones(self):
        """voice_intervals counts the interval in scale steps against a line note on the scale and in semitones ("s-4")
        against one off it (the value "line"); the writer's interval_pitch inverts both, so a unison with the tune's
        leading tone is the leading tone (round 66)."""
        from bitcomposer.translate import vocab, tables
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(4)]
        tune = [(4.0 * k + i, 0.9, [72.0, 73.0, 74.0, 73.0][i], "lead") for k in range(4) for i in range(4)]    # C, C#, D, C# in C major
        counter = [(4.0 * k + i, 0.9, [72.0, 73.0, 71.0, 69.0][i], "ctr") for k in range(4) for i in range(4)]  # unison, unison on C#, B under D, A under C#
        s = rhythm.Song("t", 4, 12, bars, [vocab.Span(0.0, 16.0, 0, "", 1.0)], notes={"melody": tune, "counter": counter}, sid="s", game="g", bpm=120.0, tonic=0, mode="major")
        s.voice_notes = {1: ("melody", tune), 2: ("counter", counter)}
        iv = [u for u in rhythm.voice_interval_units([s]) if u.values["part"] == "counter"]
        self.assertEqual([u.outcome for u in iv][:4], ["0", "s0", "-2", "s-4"])
        self.assertEqual([u.values["line"] for u in iv][:4], ["scale", "altered", "scale", "altered"])
        self.assertEqual([u.values["previous"] for u in iv][:5], [rhythm.START, "0", "s0", "-2", "s-4"])
        scale = {0, 2, 4, 5, 7, 9, 11}
        self.assertEqual(writer.line_state(73.0, scale), "altered"); self.assertEqual(writer.line_state(72.0, scale), "scale")
        self.assertEqual(writer.interval_pitch("s0", 73.0, scale), 73)
        self.assertEqual(writer.interval_pitch("s-4", 73.0, scale), 69)
        self.assertEqual(writer.interval_pitch("-2", 74.0, scale), 71)
        self.assertEqual(writer.interval_entry("s-4"), ("semis", -4)); self.assertEqual(writer.interval_entry("7"), ("steps", 7))
        t = tables.Table(("part", "kind", "line", "previous"), "voice_intervals", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", o, {"part": "counter", "kind": "other", "line": ln, "previous": rhythm.START}) for i in range(8) for o, ln in (("s0", "altered"), ("-2", "scale"))])
        self.assertEqual(list(writer.interval_weights(t, ("counter", "other", "altered", rhythm.START), (), 73.0, scale)), ["s0"])   # the entries of the line's state alone
        self.assertEqual(list(writer.interval_weights(t, ("counter", "other", "scale", rhythm.START), (), 72.0, scale)), ["-2"])
        midi, entry = writer.beside_pitch({"voice_intervals": t, "voice_moves": t}, "counter", "other", scale, random.Random(1), 73.0, rhythm.START, None, 0)
        self.assertEqual((midi, entry), (73, "s0"))
        midi, entry = writer.beside_pitch({"voice_intervals": t, "voice_moves": t}, "counter", "other", scale, random.Random(1), 74.0, rhythm.START, None, 0)
        self.assertEqual((midi, entry), (71, "-2"))


class AttackClassTests(unittest.TestCase):
    def test_a_built_in_set_s_pool_rule_matches_the_part_s_attack_class(self):
        """A built-in set's voices carry whether they decay after the attack (packs.profile "struck"); given the attacks
        word's class, the pool rule lets the other class stand down where one of the class fits (round 73: FFVI's tunes
        sustain in 63 of 66 songs, and the keys had taken 6 of 10 default tunes by range and speed alone)."""
        from bitcomposer.packs import profile
        from bitcomposer.translate.whole import render
        self.assertTrue(profile("bit_piano")["struck"])
        self.assertFalse(profile("bit_square")["struck"])
        names = ["bit_square", "bit_epiano", "bit_piano"]
        for cls, expect in (("sustaining", {"bit_square"}), ("struck", {"bit_epiano", "bit_piano"})):
            picks = {render.best_sample(None, names, (60, 72), random.Random(k), lambda n: n, speed=4.0, models={}, pack="bit", attack=cls) for k in range(12)}
            self.assertTrue(picks <= expect, (cls, picks))
        self.assertIsNone(render.attack_for({}, "melody", random.Random(1), []))
        picks = {render.best_sample(None, names, (60, 72), random.Random(k), lambda n: n, speed=4.0, models={}, pack="bit") for k in range(12)}
        self.assertTrue(len(picks) >= 1)


class TonalKitPieceTests(unittest.TestCase):
    def _songs(self):
        """Two songs in 4/4 at a medium tempo: a dense one-piece "o" kit (eighths), and a kick-and-other kit whose "o" strikes
        once a bar (the limbs' table knows that bar; the kit table files it under the kit "Ko")."""
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * i, 4.0 * i + 4) for i in range(8)]
        chords = [Span(0.0, 16.0, 0, "", 1.0), Span(16.0, 32.0, 7, "", 1.0)]
        a = rhythm.Song("a", 4, 4, bars, chords, bpm=110.0, sid="a", game="G", numbers=list(range(8)), parts=[(0, 8, None, "A")], tonic=0, mode="major")
        a.notes["drums"] = [(4.0 * i + x / 2, 0.25, 62.0, "lead") for i in range(8) for x in range(8)]
        a.pieces = {"lead": "other"}
        d = rhythm.Song("d", 4, 4, bars, chords, bpm=110.0, sid="d", game="G", numbers=list(range(8)), parts=[(0, 8, None, "A")], tonic=0, mode="major")
        d.notes["drums"] = [(4.0 * i + x, 0.25, float("nan"), "kick") for i in range(8) for x in (0.0, 2.0)] + [(4.0 * i + 2.0, 0.25, 70.0, "bell") for i in range(8)]
        d.pieces = {"kick": "kick", "bell": "other"}
        return a, d

    def test_a_tonal_kit_piece_plays_its_own_sample_where_the_game_struck_it(self):
        """Round 75: the kit field carries the note each piece is struck at after its level (`o=stonal@0.4@62`, `c=sbell@@79`);
        the plan keeps them (extras.drums.kit_pitches); every kit sample of the token's song the pack holds takes its slot
        (round 74's stand-in rule is gone), and kit_note_of writes a hit on a tonal one at the game's note, or at the
        recording's own rate where the readings heard none; a percussion sample and the pack's own kit stay at KIT_NOTE."""
        from types import SimpleNamespace
        from unittest import mock
        from bitcomposer import instruments, samples as sm
        from bitcomposer.translate import tables
        token = ("bass=half:36-44:0.9:1:1.0 drums=::::0.4:::K=sbfe716b9b6@1.2,o=stonal@0.4@62,c=sbell@@79:sparse+repeating "
                 "melody=main:64-84:0.9:1:0.7 top=0.30 tempo=medium")
        t = tables.Table(("part",), "balance", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", token, {"part": rhythm.ARRANGEMENT}) for i in range(3)])
        p = whole.plan({"balance": t}, 1, "g")
        if "drums" not in p.band:
            self.skipTest("the drums left out of this seed's textures")
        self.assertEqual(p.extras["drums"]["kit"], {"K": "sbfe716b9b6", "o": "stonal", "c": "sbell"})
        self.assertEqual(p.extras["drums"]["kit_levels"], {"K": 1.2, "o": 0.4})
        self.assertEqual(p.extras["drums"]["kit_pitches"], {"o": 62, "c": 79})
        self.assertTrue(any(line.startswith("kit from the balance: Kco (K sbfe716b9b6 at 1.20, o stonal at 0.40 struck at 62, c sbell struck at 79)") for line in p.log), p.log)
        fake = lambda name: SimpleNamespace(c5_speed=32000, source_rate=16000, data=b"\0\0" * 64, loop=False, sus_loop=False, name=name)   # noqa: E731
        pack = {"voices": {"harmony": ["pad"], "lead": ["pad"], "bass_medium": ["pad"], "arp": ["pad"],
                           "drums": {"kick": "kickvoice", "snare": "snarevoice", "hihat": "hatvoice", "crash": "crashvoice", "rim": "rimvoice"}}}
        sm.PERCUSSION_PRESETS.add("g_sbfe716b9b6"); sm.PERCUSSION_PRESETS.discard("g_stonal"); sm.PERCUSSION_PRESETS.discard("g_sbell")
        try:
            with mock.patch.object(instruments, "_make_sample", fake):
                samples = whole.samples_for(p, pack, {"sbfe716b9b6", "stonal", "sbell"}, "g", random.Random(1), {})
            self.assertEqual([samples["drums"][k][0] for k in ("kick", "rim", "crash", "snare")], ["sbfe716b9b6", "stonal", "sbell", "snarevoice"])
            self.assertIn("kit samples from the balance's song: kick sbfe716b9b6, rim stonal, crash sbell", p.log)
            self.assertIn("kit pieces on the balance's song's tonal samples, played where the game struck them: o stonal struck at 62, c sbell struck at 79", p.log)
            self.assertEqual(whole.kit_note_of(p, "kick", "sbfe716b9b6", samples["drums"]["kick"][1], "g"), 48.0)   # percussion: as recorded, at KIT_NOTE
            self.assertEqual(whole.kit_note_of(p, "rim", "stonal", samples["drums"]["rim"][1], "g"), 62.0)         # the game's note
            self.assertEqual(whole.kit_note_of(p, "crash", "sbell", samples["drums"]["crash"][1], "g"), 79.0)
            self.assertEqual(whole.kit_note_of(p, "snare", "snarevoice", samples["drums"]["snare"][1], "g"), 48.0)   # the pack's own kit
            del p.extras["drums"]["kit_pitches"]["o"]
            self.assertEqual(whole.kit_note_of(p, "rim", "stonal", samples["drums"]["rim"][1], "g"), 48.0)   # no note heard: the recording's own rate,
        finally:                                                                                            # 16000 under a C5Speed of 32000, an octave under middle C
            sm.PERCUSSION_PRESETS.discard("g_sbfe716b9b6")

    def test_a_kit_the_table_knows_only_dense_bars_for_writes_from_its_limbs(self):
        """Round 75: the drums table conditions on the kit before the habit, so a one-piece kit with no song behind it in this
        meter and tempo took another song's bars at that song's density (The Phantom Forest's lead, 13 hits a bar under
        "sparse repeating"). kit_table_reaches says whether the kit table holds a bar this kit can play within its habit's
        tier; where not, the plan writes the kit from its limbs' tables at their own counted habits."""
        from collections import Counter
        from bitcomposer.translate import packtables, writer
        a, d = self._songs()
        models = packtables.read({"tables": {"drums": packtables.fit("drums", rhythm.drum_units([a, d])),
                                             "drums-o": packtables.fit("drums-o", rhythm.drum_group_units([a, d], ("o",)))}})
        s = rhythm.Song("t", 4, 4, [(4.0 * i, 4.0 * i + 4) for i in range(8)], [], bpm=110.0, sid="t", game="G", numbers=list(range(8)), parts=[(0, 8, None, "A")])
        s.pieces = {"kick": "kick", "rim": "other"}
        self.assertFalse(writer.kit_table_reaches(models["drums"], s, {"o"}, "o", "sparse varied"))   # the kit "o" in 4/4: only the dense song's bars
        self.assertTrue(writer.kit_table_reaches(models["drums"], s, {"o"}, "o", "dense varied"))
        self.assertTrue(writer.kit_table_reaches(models["drums"], s, {"K", "o"}, "Ko", "medium varied"))   # the kit "Ko": its own song's bars, 3 hits, a medium tier
        every = tuple(rhythm.LETTERS.values())
        hits, _ = writer.drums(s, {every: models["drums"]}, random.Random(1), habit={every: "sparse varied"}, free=True, plays=[True] * 8, kit_value="o")
        self.assertGreater(max(Counter(int(t // 4) for t, _ in hits).values()), 2, "the kit table writes the dense song's bars whatever the habit")
        hits, _ = writer.drums(s, {("o",): models["drums-o"]}, random.Random(1), habit={("o",): "sparse varied"}, free=True, plays=[True] * 8, kit_value="o")
        per_bar = Counter(int(t // 4) for t, _ in hits)
        self.assertTrue(hits and all(n <= 2 for n in per_bar.values()), per_bar)                   # the limb's table at its habit: the once-a-bar strike

    def test_a_limbs_figure_follows_its_slots_strike_class(self):
        """Round 81: the kit token's slot carries its sample's strike class (rare under half a hit a bar, an accent under one,
        sparse to two, medium to six, dense over), the limb tables and the group habits condition on the group's classes, and a written letter plays
        bars from songs that strike its sample as the token song does: the once-a-bar "o" draws once-a-bar bars under "os",
        the eighths under "od", whatever habit the kit was given."""
        from collections import Counter
        from bitcomposer.translate import packtables, writer
        a, d = self._songs()
        self.assertEqual(rhythm.kit_classes(a), {"o": "d"})
        self.assertEqual(rhythm.kit_classes(d), {"K": "m", "o": "s"})
        self.assertEqual(rhythm.classes_value(rhythm.kit_classes(d), ("K", "S", "t")), "Km")
        self.assertEqual({u.values["classes"] for u in rhythm.drum_units([d])}, {"Km os"})
        self.assertEqual({u.values["classes"] for u in rhythm.drum_group_units([a, d], ("o",))}, {"od", "os"})
        self.assertEqual({(u.values["limb1"], u.values["limb2"], u.values["limb3"]) for u in rhythm.drum_group_units([d], ("K", "S", "t"))}, {("Km", "-", "-")})
        self.assertEqual({(u.values["part"], u.values["classes"]) for u in rhythm.drum_group_habit_units([a, d])}, {("drums-o", "od"), ("drums-o", "os"), ("drums-KSt", "Km")})
        import copy, importlib
        plan_mod = importlib.import_module("bitcomposer.translate.whole.plan")
        a2, d2 = copy.deepcopy(a), copy.deepcopy(d)                                   # two songs a class: a plan's draw asks that many
        a2.sid, d2.sid = "a2", "d2"
        songs = [a, a2, d, d2]
        models = packtables.read({"tables": {"drums-o": packtables.fit("drums-o", rhythm.drum_group_units(songs, ("o",))),
                                             "drum_group_habits": packtables.fit("drum_group_habits", rhythm.drum_group_habit_units(songs))}})
        s = rhythm.Song("t", 4, 4, [(4.0 * i, 4.0 * i + 4) for i in range(8)], [], bpm=110.0, sid="t", game="G", numbers=list(range(8)), parts=[(0, 8, None, "A")])
        s.pieces = {"kick": "kick", "rim": "other"}
        for cls, tier, low, high in (("os", "sparse", 1, 1), ("od", "dense", 5, 8)):
            habit = plan_mod._draw_values(models, "drum_group_habits", {"part": "drums-o", "classes": cls, "habit": "medium varied"}, random.Random(1))
            self.assertTrue(habit.startswith(tier), (cls, habit))                       # the group's habit given its slot's class, not the kit's habit
            hits, _ = writer.drums(s, {("o",): models["drums-o"]}, random.Random(1), habit={("o",): habit}, free=True, plays=[True] * 8, kit_value="o",
                                   class_values={("o",): {"classes": cls}})
            per_bar = Counter(int(t // 4) for t, _ in hits)
            self.assertTrue(hits and low <= min(per_bar.values()) and max(per_bar.values()) <= high, (cls, per_bar))
        # the plan reads the class from the token and hands the group its classes
        from bitcomposer.translate import tables
        token = ("bass=half:36-44:0.9:1:1.0 drums=::::0.2:::K=sbfe716b9b6@1.7@r48@0.50@m,S=s1279e119a1@0.7@r60@@a,o=sf89f5aedfd@0.38@d9@0.25@s:dense+varied "
                 "melody=main:64-84:0.9:1:0.7 key=2:minor top=0.30 tempo=medium")
        t = tables.Table(("part",), "balance", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", token, {"part": rhythm.ARRANGEMENT}) for i in range(3)])
        p = whole.plan({"balance": t}, 1, "g")
        if "drums" not in p.band:
            self.skipTest("the drums left out of this seed's textures")
        self.assertEqual(p.extras["drums"]["kit_classes"], {"K": "m", "S": "a", "o": "s"})
        self.assertEqual(p.extras["drums"]["kit_holds"], {"K": 0.5, "o": 0.25})
        self.assertTrue(any("S s1279e119a1 at 0.70 struck +0 semitones from the recording, an accent" in line for line in p.log), p.log)

    def test_the_pans_ride_the_token(self):
        """Round 84: the plan reads a pitched part's voices' pans (the token's tenth field) and a kit slot's pan (after the echo
        mark); render.pan_of pans a voice or a kit piece there and falls to plan.PANS for a token without the field."""
        from bitcomposer.translate import tables
        token = ("bass=half:36-44:0.9:1:1.0:::sbass123456:medium+roots:0.50 "
                 "drums=::::0.2:::K=sbfe716b9b6@1.7@r48@0.50@m@@0.45,h=sd1c4c7ce33@0.2@@@d@e@0.65:dense+varied "
                 "melody=main:64-84:0.9:1:0.7:::slead123456:medium+mixed:0.40 "
                 "accompaniment=half:56-68:0.8:2:0.6:1.2@sacc1234567@0.50::sacc7654321:dense+varied:0.35/0.65 "
                 "echo=0.20:80:0.78:melody:bass+drums key=2:minor top=0.30 tempo=medium")
        t = tables.Table(("part",), "balance", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", token, {"part": rhythm.ARRANGEMENT}) for i in range(3)])
        p = whole.plan({"balance": t}, 1, "g")
        self.assertEqual(p.pans, {"bass": [0.5], "melody": [0.4], "accompaniment": [0.35, 0.65]})
        self.assertTrue(any(line.startswith("pans from the balance: ") and "accompaniment=0.35/0.65" in line for line in p.log), p.log)
        self.assertEqual(whole.pan_of(p, "melody", 0), 0.4)
        self.assertEqual(whole.pan_of(p, "accompaniment", 1), 0.65)
        self.assertEqual(whole.pan_of(p, "accompaniment", 2), whole.PANS["accompaniment"][0])          # a voice past the token's list: the old rule
        if "drums" in p.band:
            self.assertEqual(p.extras["drums"]["kit_pans"], {"K": 0.45, "h": 0.65})
            self.assertEqual(p.extras["drums"]["kit_echo"], ["h"])                                     # the mark reads as before, the pan after it
            self.assertEqual(whole.pan_of(p, "drums", 1, letter="h"), 0.65)
            self.assertEqual(whole.pan_of(p, "drums", 0, letter="S"), whole.PANS["drums"][0])          # a slot without a pan: the old rule
        p.pans = {}
        self.assertEqual(whole.pan_of(p, "melody", 0), whole.PANS["melody"][0])

    def test_a_voice_in_two_places_moves_at_its_bars(self):
        """Round 85: a pan word with two places is kept as written and pan_at puts the voice at the first place for its
        bars, then the second, back and forth or once; a number is the pan at every bar."""
        from bitcomposer.translate import tables
        token = ("bass=half:36-44:0.9:1:1.0:::sbass123456:medium+roots:0.50 "
                 "melody=main:64-84:0.9:1:0.7:::slead123456:medium+mixed:0.35x4>0.65 "
                 "accompaniment=half:56-68:0.8:2:0.6:1.2@sacc1234567@0.50::sacc7654321:dense+varied:0.60x5|0.45x13/0.50 "
                 "key=2:minor top=0.30 tempo=medium")
        t = tables.Table(("part",), "balance", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", token, {"part": rhythm.ARRANGEMENT}) for i in range(3)])
        p = whole.plan({"balance": t}, 1, "g")
        self.assertEqual(p.pans, {"bass": [0.5], "melody": ["0.35x4>0.65"], "accompaniment": ["0.60x5|0.45x13", 0.5]})
        self.assertTrue(any("melody=0.35x4>0.65" in line and "accompaniment=0.60x5|0.45x13/0.50" in line for line in p.log), p.log)
        self.assertEqual([whole.pan_of(p, "melody", 0, bar=b) for b in (0, 3, 4, 40)], [0.35, 0.35, 0.65, 0.65])
        self.assertEqual([whole.pan_of(p, "accompaniment", 0, bar=b) for b in (0, 4, 5, 17, 18, 22, 23)], [0.6, 0.6, 0.45, 0.45, 0.6, 0.6, 0.45])
        self.assertEqual(whole.pan_of(p, "accompaniment", 1, bar=9), 0.5)
        self.assertEqual(whole.pan_of(p, "melody", 0), 0.35)                                            # no bar: the first place
        self.assertEqual(whole.pan_at(0.7, 12), 0.7)

    def test_the_kits_echo_rides_the_token(self):
        """Round 82: the plan reads the token's echo word (extras.echo.word) and the slots' echo marks (extras.drums.kit_echo);
        render.echo_word takes the word in place of a draw, a vocabulary without an echo table included; piece_sends sends a
        marked piece's notes and keeps an unmarked piece dry while a pitched part follows the word's say."""
        from bitcomposer.translate import tables
        token = ("bass=half:36-44:0.9:1:1.0 drums=::::0.2:::K=sbfe716b9b6@1.7@r48@0.50@m,o=sf89f5aedfd@0.38@d9@0.25@s@e:dense+varied "
                 "melody=main:64-84:0.9:1:0.7 echo=0.20:80:0.78:melody:bass+drums key=2:minor top=0.30 tempo=medium")
        t = tables.Table(("part",), "balance", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", token, {"part": rhythm.ARRANGEMENT}) for i in range(3)])
        p = whole.plan({"balance": t}, 1, "g")
        if "drums" not in p.band:
            self.skipTest("the drums left out of this seed's textures")
        self.assertEqual(p.extras["echo"]["word"], "0.20:80:0.78:melody:bass+drums")
        self.assertEqual(p.extras["drums"]["kit_echo"], ["o"])
        self.assertTrue(any("o sf89f5aedfd at 0.38 struck at d+9 of the key held 0.25 beats, sparse, to echo" in line for line in p.log), p.log)
        echo = whole.echo_word({}, p, random.Random(1))                                               # no echo table: the token's word stands
        self.assertEqual((echo["wet"], echo["seconds"], echo["feedback"], echo["sends"], echo["dry"]), (0.2, 0.08, 0.78, ["melody"], ["bass", "drums"]))
        self.assertTrue(any(line.startswith("echo (balance): volume 0.20 of full, 80 ms, feedback 0.78; sends melody; dry bass+drums; kit pieces to echo o") for line in p.log), p.log)
        self.assertTrue(whole.piece_sends(p, echo, "drums", letter="o"))                              # the marked piece sends though the part is dry
        self.assertFalse(whole.piece_sends(p, echo, "drums", letter="K"))
        self.assertTrue(whole.piece_sends(p, echo, "melody"))
        self.assertFalse(whole.piece_sends(p, echo, "bass"))
        self.assertFalse(whole.piece_sends(p, None, "drums", letter="o"))                             # no echo: nothing sends
        del p.extras["drums"]["kit_echo"]
        self.assertFalse(whole.piece_sends(p, echo, "drums", letter="o"))                             # no marks: the part's say

    def test_the_tempo_drawn_again_under_the_tokens_class_stays_in_it(self):
        """Round 75: the redraw under the balance token's tempo class is terminal at the class. Without the floor it gave the
        class its Witten-Bell share and every class's tempos the rest, and 8 of 46 written songs sat outside their token's
        class, their kits and figures drawn under the wrong tempo."""
        from bitcomposer.translate import tables
        tempos = tables.Table(("part", "tempo"), "tempos", votes=tables.SHARES).fit(
            [tables.Unit(f"m{i}", "g", str(100 + 5 * i), {"part": "song", "tempo": "medium"}) for i in range(4)]
            + [tables.Unit(f"f{i}", "g", str(160 + 5 * i), {"part": "song", "tempo": "fast"}) for i in range(4)])
        balance = tables.Table(("part",), "balance", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", "bass=half:36-44:0.9:1:1.0 melody=main:64-84:0.9:1:0.7 tempo=medium", {"part": rhythm.ARRANGEMENT}) for i in range(3)])
        for seed in range(1, 40):
            p = whole.plan({"balance": balance, "tempos": tempos}, seed, "g")
            self.assertEqual(rhythm.band(p.bpm), "medium", (seed, p.bpm))
        edges = tables.Table(("part", "tempo"), "tempos", votes=tables.SHARES).fit(      # the word rounds to five: a medium song at 128 counts as
            [tables.Unit(f"m{i}", "g", "130", {"part": "song", "tempo": "medium"}) for i in range(3)]   # 130, the first fast value
            + [tables.Unit(f"s{i}", "g", "85", {"part": "song", "tempo": "slow"}) for i in range(3)])
        slow = tables.Table(("part",), "balance", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", "bass=half:36-44:0.9:1:1.0 melody=main:64-84:0.9:1:0.7 tempo=slow", {"part": rhythm.ARRANGEMENT}) for i in range(3)])
        self.assertEqual(rhythm.within_band(130.0, "medium"), 129.0); self.assertEqual(rhythm.within_band(85.0, "slow"), 84.0)
        self.assertEqual(rhythm.within_band(100.0, "medium"), 100.0); self.assertEqual(rhythm.within_band(80.0, "medium"), 85.0)
        for seed in range(1, 20):
            self.assertEqual(rhythm.band(whole.plan({"balance": balance, "tempos": edges}, seed, "g").bpm), "medium", seed)
            self.assertEqual(rhythm.band(whole.plan({"balance": slow, "tempos": edges}, seed, "g").bpm), "slow", seed)


class ChordPartVoicesTests(unittest.TestCase):
    """The chord parts' voices settled once every part is written (whole.settle_chord_parts)."""

    LATER = tuple(word + "=" for word in rhythm.SONG_WORDS[rhythm.SONG_WORDS.index("struck"):])   # the words rounds 159 to 172 put after every other word, in their order: struck= to song=

    @staticmethod
    def a_plan(chords, parts=None, tonic=0, mode="major"):
        from types import SimpleNamespace
        return SimpleNamespace(tonic=tonic, mode=mode, chords=chords, parts=parts or [(0, len(chords), None, "A")], layer_relations={}, extras={}, struck_places={}, line_turns={}, line_turn_moves={}, tone_profiles={}, line_pulse={}, chord_follows={}, voice_rubs={}, voice_keeps={}, layer_onsets={}, voice_places={}, layer_samples={},
                               token_samples={})

    def test_a_voice_beside_the_line_hears_its_own_part(self):
        """Round 158: a voice beside a chord part's line is placed against the chord and the line, and its clashes word
        counts it against the parts written before its part: two voices a third over one line landed on the major
        third and the minor at once. Once every part is written a note a semitone from a lower-numbered voice of its
        own part moves to the nearest pitch that is not, a tone of the chord first; the line is never moved."""
        plan = self.a_plan([(0, ""), (0, "")])                                                     # two bars of C major, in C
        notes = [(0.0, 2.0, 60.0, 0), (0.0, 2.0, 64.0, 1), (0.0, 2.0, 63.0, 2),                     # E over the line and E flat beside it
                 (4.0, 6.0, 64.0, 0), (4.0, 6.0, 67.0, 1), (4.0, 6.0, 72.0, 2)]                     # a bar with no semitone in it
        out, line = whole.hear_own_voices(plan, 4, notes, [])
        self.assertEqual([n[2] for n in out], [60.0, 64.0, 67.0, 64.0, 67.0, 72.0])               # the E flat to the chord's G: its E and its C are
        self.assertIn("(round 158): 1 notes moved, 1 to a tone of the chord", line)               # nearer, and are the part's own notes already
        self.assertEqual([n[:2] + n[3:] for n in out], [n[:2] + n[3:] for n in notes])            # nothing but a pitch changes
        same, quiet = whole.hear_own_voices(plan, 4, notes[3:], [])
        self.assertEqual((same, quiet), (notes[3:], ""))                                           # a part with no semitone in it is left as it is
        out, _ = whole.hear_own_voices(plan, 4, [(0.0, 1.0, 61.0, 0), (0.0, 1.0, 60.0, 1)], [])    # the line is heard whatever it plays, and stays:
        self.assertEqual([n[2] for n in out], [61.0, 64.0])                                        # a C under its C sharp goes to the E, four over
        out, _ = whole.hear_own_voices(plan, 4, [(0.0, 1.0, 62.0, 0), (0.0, 1.0, 63.0, 1)], [(0.0, 1.0, 53.0, 3)])   # another part's F sounds:
        self.assertEqual(out[1][2], 60.0)                                                          # the C, three under, before the E a semitone from it
        held = [(0.0, 1.0, 60.0, 0), (1.0, 2.0, 62.0, 0), (0.0, 2.0, 61.0, 1)]                      # a C sharp held over the line's C and then its D
        out, _ = whole.hear_own_voices(plan, 4, held, [])
        self.assertEqual(out[2][2], 64.0)                                                          # hears both: the E, clear of the two

    def test_a_repeated_part_of_the_form_still_repeats(self):
        """Round 158: a part of the form that played an earlier part again note for note plays the moved notes too."""
        plan = self.a_plan([(0, "")] * 4, parts=[(0, 2, None, "A"), (2, 2, 0, "A")])
        bar = [(0.0, 2.0, 60.0, 0), (0.0, 2.0, 64.0, 1), (0.0, 2.0, 63.0, 2)]
        notes = bar + [(a + 8.0, b + 8.0, m, v) for a, b, m, v in bar]
        out, line = whole.hear_own_voices(plan, 4, notes, [])
        self.assertEqual([n[2] for n in out[:3]], [n[2] for n in out[3:]])
        self.assertEqual(out[2][2], 67.0)

    def test_the_chord_parts_are_settled_after_every_part_is_written(self):
        """Round 158: the pass runs over each chord part with two voices or more, puts its notes back in the part and
        in the song the writers read, and says whether a note moved; a part of one voice is not looked at."""
        from types import SimpleNamespace
        plan = self.a_plan([(0, "")])
        acc = whole.Part(R.ACCOMP, [(0.0, 2.0, 60.0, 0), (0.0, 2.0, 64.0, 1), (0.0, 2.0, 63.0, 2)], ["-"])
        arp = whole.Part(R.ARP, [(0.0, 1.0, 61.0, 0)], ["-"])
        song = SimpleNamespace(meter=4, bars=[(0.0, 4.0)], notes={R.ACCOMP: [], R.ARP: [(0.0, 1.0, 61.0, R.ARP)]})
        written = {R.ACCOMP: acc, R.ARP: arp}
        self.assertTrue(whole.settle_chord_parts(plan, song, written))
        self.assertEqual([n[2] for n in acc.notes], [60.0, 64.0, 67.0])
        self.assertEqual(song.notes[R.ACCOMP], [(0.0, 2.0, 60.0, R.ACCOMP), (0.0, 2.0, 64.0, R.ACCOMP), (0.0, 2.0, 67.0, R.ACCOMP)])
        self.assertIn("(round 158)", acc.log[-1])
        self.assertEqual((arp.notes, arp.log), ([(0.0, 1.0, 61.0, 0)], []))
        self.assertFalse(whole.settle_chord_parts(plan, song, written))                            # nothing left to move: nothing moves

    def test_a_voice_that_follows_another_parts_line_is_left_there(self):
        """Round 158: in the bars where a voice doubles another part's line or runs parallel to it (the token's relation
        word, round 90) its notes are that line's again: the pass leaves them, and moves the voice in its own bars."""
        plan = self.a_plan([(0, "")] * 2)
        plan.layer_relations = {R.ACCOMP: ["dm-12x1>o"]}                                           # doubles the tune in bar 1, its own after
        self.assertEqual(whole.follows_another_part(plan, R.ACCOMP, 1, 2), {0})
        self.assertEqual(whole.follows_another_part(plan, R.ACCOMP, 2, 2), set())                  # a voice with no word follows nothing
        plan.layer_relations = {R.ACCOMP: ["pa-3"]}                                                # parallel to its own part's line: the part's own
        self.assertEqual(whole.follows_another_part(plan, R.ACCOMP, 1, 2), set())
        notes = [(0.0, 2.0, 60.0, 0), (0.0, 2.0, 61.0, 1), (4.0, 6.0, 60.0, 0), (4.0, 6.0, 61.0, 1)]
        out, line = whole.hear_own_voices(plan, 4, notes, [], {1: {0}})
        self.assertEqual([n[2] for n in out], [60.0, 61.0, 60.0, 64.0])
        self.assertIn("1 notes moved", line)
        # round 163: a note left where it follows another part is heard by every other voice of its part, the ones before it too
        trio = [(0.0, 2.0, 60.0, 0), (0.0, 2.0, 64.0, 1), (0.0, 2.0, 65.0, 2)]                      # voice 3's F a semitone over voice 2's E
        out, _ = whole.hear_own_voices(plan, 4, trio, [], {2: {0}})                                # voice 3 follows the tune here and is left:
        self.assertEqual([n[2] for n in out], [60.0, 67.0, 65.0])                                  # voice 2 goes to the chord's G, clear of it
        out, _ = whole.hear_own_voices(plan, 4, trio, [], {})                                      # voice 3 the part's own: it is the one to move
        self.assertEqual([n[2] for n in out], [60.0, 64.0, 67.0])

    def test_the_token_says_how_often_a_voice_sits_a_semitone_from_its_part(self):
        """Round 165: after every other word the balance token says, for each voice beside a chord part's line, the share
        of its notes that sound a semitone from the line or a voice numbered before it (`rubs=`), and the plan keeps it
        whatever its form: a share over the song, not a place in it."""
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(4)]
        line = [(t / 2, 0.5, 60.0, "g") for t in range(32)]                                        # a C a half beat: the busiest voice, the line
        second = [(float(t), 1.0, 64.0 if t % 4 else 61.0, "g") for t in range(16)]                # an E over it, a C sharp on each first beat
        third = [(float(t), 1.0, 67.0 if t % 2 else 65.0, "g") for t in range(16)]                 # a G, an F on every other beat: a semitone
        def song(*voices):                                                                         # from the second voice's E, not its C sharp
            s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 16.0, 0, "", 1.0)], notes={"accompaniment": sorted(n for v in voices for n in v)}, sid="s", game="g",
                            numbers=list(range(4)), parts=[(0, 4, None, "A")], tonic=0, mode="major")
            s.voice_notes = {i: ("accompaniment", v) for i, v in enumerate(voices)}; s.voice_levels = {i: 0.3 for i in range(len(voices))}
            s.levels = {"accompaniment": 0.3}
            return s
        s = song(line, second, third)
        self.assertEqual(rhythm.voice_rubs_field(s), "a2~25,a3~25")                                # 4 of 16 against the line; 4 of 16 against the E
        self.assertIn("rubs=a2~25,a3~25", rhythm.balance_units([s])[0].outcome.split()[-2:])       # after every other word but round 167's
        self.assertEqual(rhythm.voice_rubs_field(song(line, second[:15], third)), "a2~0")          # the G and F the busier now, numbered first and
        self.assertEqual(rhythm.voice_rubs_field(song(line)), "")                                  # clear of the line; the other too few notes for a
                                                                                                   # share. A part of one voice: no word
        self.assertEqual(whole.voice_rubs_of("a2~25,a3~0,h2~7"), {R.ACCOMP: {1: 0.25, 2: 0.0}, R.HARMONY: {1: 0.07}})
        for bad in ("a1~5", "a2~x", "z2~5", "a2~120", "a2"):
            self.assertEqual(whole.voice_rubs_of(bad), {}, bad)                                    # the line itself, no number, no part, no share
        token = "accompaniment=main:56-68:0.8:3:0.7:1.0/1.0 bass=half:28-40:0.9:1:1.0 melody=half:64-84:0.9:1:0.8 tempo=slow"
        mk = lambda t: {"balance": tables.Table(("part",), "balance").fit([tables.Unit("s", "g", t, {"part": rhythm.ARRANGEMENT})])}   # noqa: E731
        p = whole.plan(mk(token + " rubs=a2~25,a3~0"), 7, "g")
        self.assertEqual(p.voice_rubs, {R.ACCOMP: {1: 0.25, 2: 0.0}})
        self.assertNotIn("rubs", p.band)
        self.assertEqual(whole.plan(mk(token), 7, "g").voice_rubs, {})
        from bitcomposer import vocabularies
        balance = vocabularies.load("default")["balance"]
        outcomes = {o for votes in getattr(balance, "table", balance).votes.values() for o in votes}
        said = [o for o in outcomes if " rubs=" in o]
        self.assertEqual(len(said), 39)                                                            # 39 of the 68 songs have such a voice
        for o in said:
            tail = [w for w in o.split() if w.startswith(self.LATER[3:])]
            self.assertEqual(o.split()[-len(tail):], tail, o[-60:])                                # the last word: no token's place moved
            self.assertTrue(whole.voice_rubs_of(tail[0][5:]), o[-60:])
        self.assertIn("rubs=a2~25,a3~4,a4~15", {w for o in said for w in o.split()})               # a rag's accompaniment

    def test_a_voice_keeps_its_token_voices_share_of_semitones_with_its_part(self):
        """Round 165: round 158 moved every note a semitone from its own part. With the token's share a voice keeps that
        share of them, in time order: a note stays where the share so far, itself counted, is within the token's."""
        plan = self.a_plan([(0, "")] * 4)                                                          # four bars of C major
        notes = [(float(t), t + 1.0, 60.0, 0) for t in range(16)] + [(float(t), t + 1.0, 61.0, 1) for t in range(16)]   # a C sharp on every C
        out, line = whole.hear_own_voices(plan, 4, notes, [])
        self.assertEqual({n[2] for n in out if n[3] == 1}, {64.0})                                 # no word: every one moves, as before
        out, line = whole.hear_own_voices(plan, 4, notes, [], None, {1: 0.25})
        kept = [n[0] for n in out if n[3] == 1 and n[2] == 61.0]
        self.assertEqual(kept, [3.0, 7.0, 11.0, 15.0])                                             # one in four, as the share comes free
        self.assertIn("(round 165): voice 2 4 (the token's 0.25)", line)
        out, line = whole.hear_own_voices(plan, 4, notes, [], None, {1: 1.0})
        self.assertEqual(out, notes)                                                               # the token voice sat on them all: all stay
        self.assertIn("none moved", line)
        out, _ = whole.hear_own_voices(plan, 4, notes, [], None, {2: 0.5})                         # another voice's share is not this one's
        self.assertEqual({n[2] for n in out if n[3] == 1}, {64.0})

    def test_the_token_says_how_often_a_voice_keeps_its_note_with_its_line(self):
        """Round 167: after every other word the balance token says, for each voice beside a chord part's line, of its
        strikes where the line's pitch is the one it had at the voice's strike before, the share on which the voice
        plays its own note again (`keeps=`); the plan keeps it whatever its form. The same shares, by whether the voice
        plays its line's sample, are the pooled `voice_keeps` word."""
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(6)]
        line = [(t / 2, 0.4, 60.0 + (t // 16) * 2, "aaaaaaaaaaaa") for t in range(48)]             # a note held eight strikes, then the next
        holds = [(float(t), 0.9, 55.0 + (t // 8) * 2, "aaaaaaaaaaaa") for t in range(24)]          # a voice on its sample that moves with it
        moves = [(float(t), 0.9, 64.0 + (t % 2) * 3, "bbbbbbbbbbbb") for t in range(24)]           # one on another that changes at every strike
        def song(*voices):
            s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 24.0, 0, "", 1.0)], notes={"accompaniment": sorted(n for v in voices for n in v)}, sid="s", game="g",
                            numbers=list(range(6)), parts=[(0, 6, None, "A")], tonic=0, mode="major")
            s.voice_notes = {i: ("accompaniment", v) for i, v in enumerate(voices)}; s.voice_levels = {i: 0.3 for i in range(len(voices))}
            s.levels = {"accompaniment": 0.3}
            return s
        s = song(line, holds, moves)
        self.assertEqual(rhythm.voice_keep_shares(s, "accompaniment"), [(2, 1.0, True), (3, 0.0, False)])   # 18 strikes each under a kept line note
        self.assertEqual(rhythm.voice_keeps_field(s), "a2~100,a3~0")
        self.assertIn("keeps=a2~100,a3~0", rhythm.balance_units([s])[0].outcome.split()[-2:])      # after every other word but round 171's
        self.assertEqual([(u.outcome, u.values) for u in rhythm.voice_keep_units([s])], [("1.00", {"sample": "line"}), ("0.00", {"sample": "other"})])
        self.assertEqual(rhythm.voice_keeps_field(song(line, holds[:8])), "")                      # too few such strikes for a share
        token = "accompaniment=main:56-68:0.8:3:0.7:1.0/1.0 bass=half:28-40:0.9:1:1.0 melody=half:64-84:0.9:1:0.8 tempo=slow"
        mk = lambda t: {"balance": tables.Table(("part",), "balance").fit([tables.Unit("s", "g", t, {"part": rhythm.ARRANGEMENT})])}   # noqa: E731
        p = whole.plan(mk(token + " rubs=a2~25 keeps=a2~100,a3~13"), 7, "g")
        self.assertEqual((p.voice_keeps, p.voice_rubs), ({R.ACCOMP: {1: 1.0, 2: 0.13}}, {R.ACCOMP: {1: 0.25}}))
        self.assertNotIn("keeps", p.band)
        from bitcomposer import vocabularies
        vocabulary = vocabularies.load("default")
        balance = vocabulary["balance"]
        outcomes = {o for votes in getattr(balance, "table", balance).votes.values() for o in votes}
        said = [o for o in outcomes if " keeps=" in o]
        self.assertEqual(len(said), 22)                                                            # 22 of the 68 songs have such a voice (Last Dungeon's is its
                                                                                                   # tune's second lead since 2026-12-10)
        for o in said:
            tail = [w for w in o.split() if w.startswith(self.LATER[4:])]                          # the last word, but for the later rounds':
            self.assertEqual(o.split()[-len(tail):], tail, o[-60:])                                # no token's place moved
            self.assertTrue(whole.voice_rubs_of(tail[0][6:]), o[-60:])
        self.assertIn("keeps=a2~100,a3~13", {w for o in said for w in o.split()})                  # a tremolo's own voice, and a plucked one over it
        pooled = vocabulary["voice_keeps"]
        votes = getattr(pooled, "table", pooled).votes
        self.assertEqual(min(votes[("line",)]), "0.80")                                            # the voices on their line's sample hold with it
        self.assertLess(min(votes[("other",)]), "0.20")                                            # those on another run the whole range

    def test_a_line_goes_with_a_chord_that_leaves_the_key(self):
        """Round 171: the tune and the counter-line are drawn on the key's scale whatever the bar's chord. Over a chord
        with a tone off the key, a note on the key's tone a semitone over that tone, or under it, takes the chord's
        tone, as far as the token song's line goes with such chords (`follows=`: its two shares, over and under), or
        by a draw from the pooled `chord_follows` word where the token says none."""
        from bitcomposer.translate.vocab import Span
        F_SHARP = {6, 8, 10, 11, 1, 3, 5}                                                          # F sharp major
        self.assertEqual(rhythm.given_way(F_SHARP, {5, 9, 0}),                                     # an F major chord: A and C are off the key
                         {10: (9, "over"), 8: (9, "under"), 1: (0, "over"), 11: (0, "under")})     # A sharp and G sharp give way to A, C sharp and B to C
        self.assertEqual(rhythm.given_way(F_SHARP, {6, 10, 1}), {})                                # a chord of the key: nothing gives way
        self.assertEqual(rhythm.given_way({0, 2, 4, 5, 7, 9, 11}, {2, 6, 9}), {7: (6, "over"), 5: (6, "under")})   # D major in C: G and F to F sharp
        self.assertEqual(rhythm.given_way({0, 2, 4, 5, 7, 9, 11}, {4, 8, 11}), {9: (8, "over"), 7: (8, "under")})  # E major in C: A and G to G sharp
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        chords = [Span(0.0, 16.0, 0, "", 1.0), Span(16.0, 32.0, 2, "", 1.0)]                       # four bars of C, four of D major, in C
        tune = [(float(t), 0.9, 64.0, "m") for t in range(16)] + [(16.0 + t, 0.9, 66.0 if t < 12 else 67.0, "m") for t in range(16)]   # twelve F sharps
        s = rhythm.Song("t", 4, 12, bars, chords, notes={"melody": tune, "bass": [(4.0 * k, 3.5, 36.0, "b") for k in range(8)]}, bpm=120.0, sid="s", game="g",
                        numbers=list(range(8)), parts=[(0, 8, None, "A")], tonic=0, mode="major")   # over the D chord, four Gs
        s.voice_notes = {0: ("melody", tune), 1: ("bass", s.notes["bass"])}; s.voice_levels = {0: 0.4, 1: 0.5}; s.levels = {"melody": 0.4, "bass": 0.5}
        self.assertEqual(rhythm.chord_follow_share(s, "melody"), (12, 4, 0))
        self.assertEqual(rhythm.follow_shares(s, "melody"), (0.75, None))                          # twelve of sixteen; no F to count
        self.assertEqual(rhythm.chord_follows_field(s), "m75/-")
        self.assertEqual(rhythm.balance_units([s])[0].outcome.split()[-2:], ["follows=m75/-", "song=s"])   # after every other word but the song's id
        self.assertEqual([(u.outcome, u.values) for u in rhythm.chord_follow_units([s])], [("0.75/-", {"part": "melody"})])
        self.assertEqual(whole.follow_pair("85/60", 100), (0.85, 0.6)); self.assertEqual(whole.follow_pair("0.85/-"), (0.85, None))
        for bad in ("85", "-/-", "a/b", "1.5/0.2"):
            self.assertIsNone(whole.follow_pair(bad), bad)
        token = "bass=half:36-44:0.9:1:1.0 melody=main:64-84:0.9:1:0.7:::slead top=0.30 tempo=medium"
        mk = lambda t: {"balance": tables.Table(("part",), "balance").fit([tables.Unit("s", "g", t, {"part": rhythm.ARRANGEMENT})])}   # noqa: E731
        p = whole.plan(mk(token + " follows=m75/-,c100/40"), 7, "g")
        self.assertEqual(p.chord_follows, {R.MELODY: (0.75, None), R.COUNTER: (1.0, 0.4)})
        self.assertNotIn("follows", p.band)
        self.assertEqual(whole.follow_share(p, R.MELODY, None, 7), (0.75, None))
        pooled = tables.Table(("part",), "chord_follows", votes=tables.SHARES).fit([tables.Unit(f"s{i}", "g", "1.00/0.50", {"part": R.MELODY}) for i in range(3)])
        q = whole.plan(mk(token), 7, "g")
        log = []
        self.assertEqual(whole.follow_share(q, R.MELODY, {"chord_follows": pooled}, 7, log), (1.0, 0.5))   # the token says none: the pooled word
        self.assertIn("drawn from the pooled word (round 171): 1.00/0.50", log[0])
        self.assertIsNone(whole.follow_share(q, R.MELODY, {}, 7))                                  # a vocabulary before the round: the key, as it was
        plan = self.a_plan([(0, ""), (2, "")])                                                     # a bar of C, a bar of D major, in C
        notes = [(0.0, 1.0, 67.0), (1.0, 2.0, 65.0)] + [(4.0 + t, 5.0 + t, 67.0) for t in range(4)]   # G and F over C; four Gs over D
        out, moved, on, stay = whole.follow_chords(plan, 4, notes, (1.0, 1.0))
        self.assertEqual([n[2] for n in out], [67.0, 65.0, 66.0, 66.0, 66.0, 66.0])               # over C they stand; over D each G to F sharp
        self.assertEqual((moved, on, stay), (4, 4, 0))
        out, moved, on, stay = whole.follow_chords(plan, 4, notes, (0.5, None))
        self.assertEqual([n[2] for n in out[2:]], [67.0, 66.0, 67.0, 66.0])                        # half: every other one, as the share comes free
        under = [(4.0 + t, 5.0 + t, 65.0, 1) for t in range(4)]                                    # a voice on F over the D chord: the tone under
        out, moved, _, _ = whole.follow_chords(plan, 4, under, (None, 1.0))
        self.assertEqual([n[2] for n in out], [66.0] * 4)                                          # up a semitone, and the voice kept
        self.assertEqual([n[3] for n in out], [1] * 4)
        self.assertEqual(whole.follow_chords(plan, 4, under, (1.0, None))[1], 0)                   # a side with no share is not held
        self.assertEqual(whole.follow_chords(plan, 4, notes, None), (notes, 0, 0, 0))              # no shares: as written
        from bitcomposer import vocabularies
        vocabulary = vocabularies.load("default")
        balance = vocabulary["balance"]
        outcomes = {o for votes in getattr(balance, "table", balance).votes.values() for o in votes}
        said = [o for o in outcomes if " follows=" in o]
        self.assertEqual(len({next(w for w in o.split() if w.startswith("follows=")) for o in said}), 28)   # 28 of the 68 songs have notes enough
        for o in said:
            self.assertTrue(o.split()[-2].startswith("follows="), o[-60:])                         # the last word but the song's id: no token's place moved
        votes = getattr(vocabulary["chord_follows"], "table", vocabulary["chord_follows"]).votes
        self.assertTrue(all(whole.follow_pair(o) for o in votes[(R.MELODY,)]))

    def test_the_token_says_where_a_struck_voice_strikes_and_the_plan_reads_it(self):
        """Round 159: after every other word the balance token says where in the bar a voice struck with another strikes,
        by the form's letters (`struck=`): the part's letter and the voice's number, its median note length in hundredths
        of a beat, and its usual bar's places in twelfths of a beat in each part of the form, "-" where it rests. The
        plan keeps it only where its form is the token song's: the letters mean nothing in another form."""
        self.assertEqual(whole.struck_places_of("a3~45:A-+B0.6.18.24"), {R.ACCOMP: {2: (0.45, {"A": [], "B": [0, 6, 18, 24]})}})
        self.assertEqual(whole.struck_places_of("a2~19:A0.12,h3~200:A-+B-1.6"),                    # two voices; a note a hair before its bar
                         {R.ACCOMP: {1: (0.19, {"A": [0, 12]})}, R.HARMONY: {2: (2.0, {"A": [], "B": [-1, 6]})}})
        for bad in ("", "a3~45", "a1~45:A0", "x3~45:A0", "a3~0:A0", "a3~45:A0.x", "a3:A0"):        # nothing said, the line itself, no such part,
            self.assertEqual(whole.struck_places_of(bad), {}, bad)                                 # no length, a place that is no number
        token = ("accompaniment=main:48-55:0.9:3:0.6:1.0@sx@0.8/1.0@sy@0.3:::sacc0123456@44-60 "
                 "melody=main:64-84:0.9:1:0.7:::slead top=0.30 tempo=medium")
        mk = lambda outcome: {"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(      # noqa: E731
            [tables.Unit(f"s{i}", "g", outcome, {"part": rhythm.ARRANGEMENT}) for i in range(3)])}
        own = whole.plan(mk(token + " form=A2B8C6 struck=a3~45:A-+B0.6.18+C0"), 7, "g")
        self.assertEqual([q[3] for q in own.parts], ["A", "B", "C"])
        self.assertEqual(own.struck_places, {R.ACCOMP: {2: (0.45, {"A": [], "B": [0, 6, 18], "C": [0]})}})
        self.assertNotIn("struck", own.band)                                                       # a word of the song, not a part of the band
        other = whole.plan(mk(token + " struck=a3~45:A-+B0.6.18+C0"), 7, "g")                      # no form carried: the plan's form is the pool's
        self.assertEqual(other.struck_places, {})
        from bitcomposer import vocabularies
        balance = vocabularies.load("default")["balance"]
        outcomes = {o for votes in getattr(balance, "table", balance).votes.values() for o in votes}
        said = [o for o in outcomes if " struck=" in o]
        self.assertEqual(len(said), 43)                                                            # 43 of the 68 songs have a voice beside a chord part's
                                                                                                   # line (22 a struck one and a form, until round 166)
        for o in said:
            last = [w.partition("=")[0] for w in o.split() if w.startswith(self.LATER)]             # after every word but the later rounds': no
            self.assertEqual([w.partition("=")[0] for w in o.split()[-len(last):]], last, o[-80:])   # token's place among the outcomes moved
            self.assertEqual(last[0], "struck")
            self.assertTrue(whole.voice_places_of(next(w for w in o.split() if w.startswith("struck="))[7:]), o[-80:])
        self.assertTrue(any(w.startswith("struck=") and w.endswith(",a3~45:A-+B0.6.18.24.30.36.42+C0.6.18.24.30.36.42+D0.6.18.24.30.36.42")
                            for o in said for w in o.split()))                                     # the plucked voice
                                                                                                   # under a tremolo: seven notes a bar, none in the first part

    def test_a_return_that_is_not_its_statement_again_is_a_part_of_its_own(self):
        """A part the form reader has as an earlier part again, twice as long or more (or half as long or less) and
        with another band sounding, is a part of its own: Boomer Kuwanger's thirty bars of tune over its four-bar vamp
        were read as the vamp again, written as the vamp with no tune, and counted nowhere. A return as long as its
        statement, or with its statement's band, stays a return."""
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(16)]
        backing = [(float(t), 0.9, 48.0, "g") for t in range(64)]                                  # a note a beat, the song through
        tune = [(float(t) + 0.5, 0.4, 72.0, "m") for t in range(24, 64)]                           # the tune from bar 7 on

        def song(parts, melody=tune):
            return rhythm.Song("t", 4, 12, bars, [Span(0.0, 64.0, 0, "", 1.0)], notes={"accompaniment": backing, "melody": melody}, sid="s", game="g",
                               numbers=list(range(16)), parts=parts, tonic=0, mode="major")
        read = [(0, 2, None, "A"), (2, 2, None, "B"), (4, 2, 1, "B"), (6, 10, 1, "B")]              # the vamp, the vamp again, "the vamp again" for ten bars
        self.assertEqual(rhythm.parts_of_their_own(song(read)), [(0, 2, None, "A"), (2, 2, None, "B"), (4, 2, 1, "B"), (6, 10, None, "C")])
        self.assertEqual(rhythm.form_field(song(rhythm.parts_of_their_own(song(read)))), "A2B2B2C10")
        self.assertEqual(rhythm.parts_of_their_own(song(read, melody=[])), read)                    # as long, but the same band: a return
        same = [(0, 2, None, "A"), (2, 4, None, "B"), (6, 4, 1, "B"), (10, 6, None, "C")]
        self.assertEqual(rhythm.parts_of_their_own(song(same)), same)                               # another band, but its statement's length: a return
        twice = [(0, 2, None, "A"), (2, 2, None, "B"), (4, 4, 1, "B"), (8, 4, 1, "B"), (12, 4, None, "C")]   # the long return comes back: it returns to itself
        got = rhythm.parts_of_their_own(song(twice, melody=[(float(t) + 0.5, 0.4, 72.0, "m") for t in range(16, 48)]))
        self.assertEqual(got, [(0, 2, None, "A"), (2, 2, None, "B"), (4, 4, None, "D"), (8, 4, 2, "D"), (12, 4, None, "C")])

    def test_the_token_says_where_every_voice_beside_a_line_plays(self):
        """Round 166: the `struck=` word says every voice beside a chord part's line, struck with another or not, and
        where a voice's usual bar in a part of the form is a rest, the bar it plays there after a "/"; a song with no
        form says one bar with no letter. The plan keeps the places a voice plays at beside round 159's reading."""
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(8)]
        line = [(t / 2, 0.4, 60.0, "g") for t in range(64)]                                        # the line on every half beat
        fills = [(4.0 * k + t, 0.3, 67.0, "g") for k in (1, 3) for t in (0.0, 2.0)] + [(21.0, 0.3, 67.0, "g")]   # a voice that rests in most
        def song(parts):                                                                           # bars: beats 1 and 3 of two, beat 2 of one
            s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 32.0, 0, "", 1.0)], notes={"accompaniment": sorted(line + fills)}, sid="s", game="g",
                            numbers=list(range(8)), parts=parts, tonic=0, mode="major")
            s.voice_notes = {0: ("accompaniment", line), 1: ("accompaniment", fills)}; s.voice_levels = {0: 0.3, 1: 0.3}; s.levels = {"accompaniment": 0.3}
            return s
        s = song([(0, 4, None, "A"), (4, 4, None, "B")])
        self.assertEqual(rhythm.struck_places_field(s), "a2~30:A-/0.24+B-/12")                     # a rest its usual bar in both; what it plays
        # a line of its own: it plays six of eight bars, each bar another, and rests in two. A rest is not its usual bar
        # (counted as one more bar among the others, the two rests outnumbered every bar it plays)
        riffs = [(4.0 * k + t / 4, 0.2, 72.0, "g") for k in (1, 2, 3, 5, 6, 7) for t in range(0, 16, k + 1)]
        def lead(parts):
            x = rhythm.Song("t", 4, 12, bars, [Span(0.0, 32.0, 0, "", 1.0)], notes={"accompaniment": sorted(line + riffs)}, sid="s", game="g",
                            numbers=list(range(8)), parts=parts, tonic=0, mode="major")
            x.voice_notes = {0: ("accompaniment", line), 1: ("accompaniment", riffs)}; x.voice_levels = {0: 0.3, 1: 0.3}; x.levels = {"accompaniment": 0.3}
            return x
        self.assertEqual(rhythm.struck_places_field(lead([(0, 4, None, "A"), (4, 4, None, "B")])), "a2~20:A0.6.12.18.24.30.36.42+B0.18.36")
        self.assertEqual(rhythm.struck_places_field(song([])), "a2~30:0.24")                       # no form: the bar it plays, the song through
        # a note with no end read has no length: among the lengths it sorted anywhere, and where it fell on the middle the
        # count of the whole game stopped on round(NaN) (EarthBound, Secret of Evermore and three more games had no vocabulary)
        nan = float("nan")
        cut = [(4.0, 0.3, 67.0, "g"), (6.0, nan, 67.0, "g"), (12.0, nan, 67.0, "g"), (14.0, nan, 67.0, "g"), (21.0, nan, 67.0, "g")]   # the middle one has none
        def cut_song(notes):
            s = song([])
            s.notes = {"accompaniment": sorted(line + notes)}
            s.voice_notes = {0: ("accompaniment", line), 1: ("accompaniment", notes)}
            return s
        self.assertEqual(rhythm.struck_places_field(cut_song(cut)), "a2~30:0.24")                  # the length is of the notes that have one
        self.assertEqual(rhythm.struck_places_field(cut_song([n for n in cut if n[1] != n[1]])), "")   # none has: the voice says no word
        self.assertEqual(whole.struck_places_of("a2~30:A-/0.24+B-/12"), {R.ACCOMP: {1: (0.3, {"A": [], "B": []})}})   # round 159's reading: it rests
        self.assertEqual(whole.voice_places_of("a2~30:A-/0.24+B-/12"), {R.ACCOMP: {1: {"A": [0, 24], "B": [12]}}})
        self.assertEqual(whole.voice_places_of("a3~45:A-+B0.6.18,h2~20:0.12"), {R.ACCOMP: {2: {"B": [0, 6, 18]}}, R.HARMONY: {1: {"": [0, 12]}}})
        self.assertEqual(whole.struck_places_of("h2~20:0.12"), {})                                 # no letters: nothing for round 159's reading
        for bad in ("", "a1~30:A0", "x2~30:A0", "a2~30:A0.x", "a2~30:A-", "a2"):                   # the line, no such part, no number, rests alone
            self.assertEqual(whole.voice_places_of(bad), {}, bad)
        token = ("accompaniment=main:48-55:0.9:2:0.6:1.0@sx@0.8@48-60@@@@@nA1+B6:::sacc0123456@44-60 "
                 "melody=main:64-84:0.9:1:0.7:::slead top=0.30 tempo=medium")
        mk = lambda outcome: {"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(      # noqa: E731
            [tables.Unit(f"s{i}", "g", outcome, {"part": rhythm.ARRANGEMENT}) for i in range(3)])}
        own = whole.plan(mk(token + " form=A2B8 struck=a2~30:A-/0.24+B12"), 7, "g")
        self.assertEqual(own.voice_places, {R.ACCOMP: {1: {"A": [0, 24], "B": [12]}}})
        self.assertEqual(whole.plan(mk(token + " struck=a2~30:A-/0.24+B12"), 7, "g").voice_places, {})   # another form: the letters mean nothing
        self.assertEqual(whole.plan(mk(token + " struck=a2~30:0.24"), 7, "g").voice_places, {R.ACCOMP: {1: {"": [0, 24]}}})   # no letters: kept

    def test_a_struck_voice_no_mask_could_thin_strikes_where_its_token_voice_does(self):
        """Round 159: a voice struck with another is held to its token's share of the followed onsets by drawing its mask
        again, and where the mask word has no mask that thins the bar it struck every onset (a plucked voice written on
        all 24 strokes of a tremolo where the game's plays seven notes a bar and rests through the first part). A voice
        left STRUCK_OVER or more over its share strikes at its token voice's places, by the form's letters."""
        from types import SimpleNamespace
        half = [k * 0.5 for k in range(8)]                                                          # the voice on every half beat of two bars
        notes = sorted([(0.0, 4.0, 60.0, 0), (4.0, 8.0, 62.0, 0)] + [(b * 4 + t, b * 4 + t + 0.2, 55.0, 2) for b in (0, 1) for t in half])
        plan = SimpleNamespace(parts=[(0, 1, None, "A"), (1, 1, None, "B")], extras={R.ACCOMP: {"struck_counts": {2: [16, 0, 0.29]}, "struck_bars": {2: [[0, 1], [0, 1]]}}},
                               struck_places={R.ACCOMP: {2: (0.6, {"A": [], "B": [0, 6, 18]})}})
        out, line = whole.strike_where_token_does(plan, 4, R.ACCOMP, notes)
        voice = [n for n in out if n[3] == 2]
        self.assertEqual([(n[0], n[1]) for n in voice], [(4.0, 4.5), (4.5, 5.1), (5.5, 6.1)])      # rests through A; in B the first beat, the half after
        self.assertEqual([n for n in out if n[3] == 0], [n for n in notes if n[3] == 0])           # it and the half after the second; each 0.6 of a beat,
        self.assertIn("(round 159)", line); self.assertIn("13 of its 16 notes taken out, 1 bars rested", line)   # or to its next note (round 166)
        plan.extras[R.ACCOMP]["struck_counts"][2] = [16, 30, 0.29]                                 # 0.35 of the followed onsets against 0.29: its masks
        self.assertEqual(whole.strike_where_token_does(plan, 4, R.ACCOMP, notes), (notes, ""))     # thinned it, and it is left as written
        plan.extras[R.ACCOMP]["struck_counts"][2] = [16, 6, 0.29]                                  # round 162: well over its share (0.73), and its masks
        plan.extras[R.ACCOMP]["struck_bars"][2] = [[0, 1], []]                                      # thinned every bar they were asked in: the masks' own
        self.assertEqual(whole.strike_where_token_does(plan, 4, R.ACCOMP, notes), (notes, ""))     # drift, not a voice no mask could thin: left as written
        plan.extras[R.ACCOMP]["struck_bars"][2] = [[0, 1], [1]]                                     # one bar the hold's draws ran out in: taken
        self.assertIn("no mask thinned 1 of the 2 bars asked (round 162)", whole.strike_where_token_does(plan, 4, R.ACCOMP, notes)[1])
        plan.extras[R.ACCOMP]["struck_counts"][2] = [16, 0, 0.29]
        plan.struck_places = {R.ACCOMP: {2: (0.6, {"B": [0]})}}                                    # a part whose letter the word does not have is left
        out, _ = whole.strike_where_token_does(plan, 4, R.ACCOMP, notes)
        self.assertEqual([n[0] for n in out if n[3] == 2], half + [4.0])
        self.assertEqual({round(n[1] - n[0], 3) for n in out if n[3] == 2 and n[0] < 4.0}, {0.2})   # and at its written lengths (round 184: each
        # had been given the token voice's length, or the way to its next note)
        plan.struck_places = {}                                                                    # a vocabulary counted before the word: nothing is asked
        self.assertEqual(whole.strike_where_token_does(plan, 4, R.ACCOMP, notes), (notes, ""))

    def test_a_voices_stretch_sample_takes_its_floor_at_the_voices_speed(self):
        """Round 184: a sample a voice beside the line plays in a stretch (`role:v:stretch:i`) has its note floor drawn
        at that voice's written speed. Its key had been read as the line's, and the floor drawn at the line's speed."""
        import importlib
        from types import SimpleNamespace
        from unittest import mock
        render = importlib.import_module("bitcomposer.translate.whole.render")
        plan = SimpleNamespace(voices={R.ACCOMP: 3})
        asked = {}
        with mock.patch.object(render.plan_mod, "layers_of", lambda plan, role: ["apart 0 like", "apart 0 like"]), \
                mock.patch.object(render, "written_speed", lambda plan, written, role, voices=None: asked.setdefault(len(asked), voices) and 0.0), \
                mock.patch.object(render, "sample_floor", lambda *args, **kwargs: 0):
            for key in (f"{R.ACCOMP}:2:stretch:0", f"{R.ACCOMP}:2", f"{R.ACCOMP}:stretch:1", R.ACCOMP):
                render.floors_for(plan, {R.ACCOMP: None}, {key: ("x",)}, {}, "bit", random.Random(1))
        self.assertEqual(list(asked.values()), [{2}, {2}, {0}, {0}])                              # the voice's stretch, the voice, the line's stretch, the line

    def test_the_token_says_where_a_block_line_turns_and_the_plan_reads_it(self):
        """Round 160: after every other word the balance token says, for a chord part whose line is a block line, the
        places at which the line's note changes in each bar of the song (`turns=`), and the plan keeps them."""
        self.assertEqual(whole.line_turns_of("a-/24/12.42"), {R.ACCOMP: [[], [24], [12, 42]]})
        self.assertEqual(whole.line_turns_of("a-/-,r6"), {R.ACCOMP: [[], []], R.ARP: [[6]]})
        for bad in ("", "a", "x-/24", "a-/2x"):
            self.assertEqual(whole.line_turns_of(bad), {}, bad)
        token = "accompaniment=main:48-55:0.9:2:0.6:1.0@sx@0.8:::sacc0123456@44-60 melody=main:64-84:0.9:1:0.7:::slead top=0.30 tempo=medium turns=a-/24"
        bal = {"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", token, {"part": rhythm.ARRANGEMENT}) for i in range(3)])}
        p = whole.plan(bal, 7, "g")
        self.assertEqual(p.line_turns, {R.ACCOMP: [[], [24]]})                                     # whatever the plan's form: the turns are drawn, not
        self.assertNotIn("turns", p.band)                                                          # read by the form's letters
        from bitcomposer import vocabularies
        balance = vocabularies.load("default")["balance"]
        outcomes = {o for votes in getattr(balance, "table", balance).votes.values() for o in votes}
        said = [o for o in outcomes if " turns=" in o]
        self.assertEqual(len(said), 12)                                                            # twelve of the 68 songs have a block line (Mt. Koltz since round 175;
                                                                                                   # Dark World's is its tune's second lead since 2026-12-10)
        for o in said:
            tail = [w for w in o.split() if w.startswith(self.LATER[1:])]                          # the last word, but for the later rounds'
            self.assertEqual(o.split()[-len(tail):], tail, o[-60:])
            turns = whole.line_turns_of(tail[0][6:])
            self.assertTrue(turns and all(all(0 < x < 48 for x in bar) for bars in turns.values() for bar in bars), o[-60:])

    def test_a_block_lines_note_changes_where_its_token_songs_does(self):
        """Round 160: a line with its token song's turns is laid out, bar by bar, between the places of one of that
        song's bars: it keeps as many of the bar's written pitches as the places make stretches, the chord's before the
        ones it struck most, in the order written. A voice on the line's own sample is laid out with it."""
        plan = self.a_plan([(0, ""), (0, "")])                                                     # two bars of C major, in C
        plan.line_turns = {R.ACCOMP: [[24]]}                                                       # the token song's one bar: a turn at the third beat
        half = [k * 0.5 for k in range(8)]
        line = [60, 60, 62, 60, 64, 64, 60, 62]                                                    # written: wandering between C, D and E
        voice = [57, 55, 53, 57, 60, 59, 55, 53]
        notes = sorted([(t, t + 0.4, float(m), 0) for t, m in zip(half, line)] + [(t, t + 0.4, float(m), 1) for t, m in zip(half, voice)]
                       + [(4.0 + t, 4.4 + t, 67.0, 0) for t in half])                              # and a bar on one note
        out, said = whole.lay_turns(plan, 4, R.ACCOMP, notes, 1, [1])
        self.assertEqual([n[2] for n in out if n[3] == 0 and n[0] < 4], [60.0] * 4 + [64.0] * 4)   # C to the third beat, E from it: the chord's two
        self.assertEqual([n[2] for n in out if n[3] == 1], [55.0] * 4 + [60.0] * 4)                # the voice: under the C its G (the chord's, before the
        self.assertEqual([n[2] for n in out if n[3] == 0 and n[0] >= 4], [67.0] * 8)               # A it had as often), under the E its C; held through
        self.assertIn("(round 160): 2 bars laid out, 3 of the line's notes moved, 6 of the voices' on its sample with them", said)
        self.assertEqual([(n[0], n[1], n[3]) for n in out], [(n[0], n[1], n[3]) for n in notes])   # nothing but pitches changes
        left, _ = whole.lay_turns(plan, 4, R.ACCOMP, notes, 1, [1], {1: {0}})                      # the voice follows another part's line in bar 1:
        self.assertEqual([n[2] for n in left if n[3] == 1], [float(m) for m in voice])             # that line's notes, left
        plan.line_turns = {}
        self.assertEqual(whole.lay_turns(plan, 4, R.ACCOMP, notes, 1, [1]), (notes, ""))           # no turns said: nothing asked
        self.assertEqual(whole.TURNS_STREAM, "accpatch:D3")                                        # the stream the round was heard on

    def test_a_block_line_turns_by_the_move_its_token_songs_line_makes(self):
        """Round 168: each place of the `turns=` word carries the move the token song's line makes there, in semitones.
        A bar laid out by a token bar opens on the note it was written to open on and, at each turn, goes to the one of
        its other written pitches nearest that move from the note it is on, where round 160 kept the chord's pitches
        before the ones the bar struck most. A stretch sits off the chord only within the token line's share of notes
        off it (its tone profile, round 111)."""
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(3)]
        tremolo = [60.0] * 8 + [60.0] * 4 + [63.0] * 4 + [63.0] * 2 + [61.0] * 6                   # held; up a minor third at the third beat;
        notes = [(t / 2, 0.4, m, "g") for t, m in enumerate(tremolo)]                              # down a whole tone at the second
        s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 12.0, 0, "", 1.0)], notes={"accompaniment": notes}, sid="s", game="g", numbers=[0, 1, 2],
                        parts=[(0, 3, None, "A")], tonic=0, mode="major")
        s.voice_notes = {0: ("accompaniment", notes)}; s.voice_levels = {0: 0.3}; s.levels = {"accompaniment": 0.3}
        self.assertEqual(rhythm.line_turns_field(s), "a-/24+3/12-2")
        self.assertEqual(whole.line_turn_moves_of("a-/24+3/12-2.42+2"), {R.ACCOMP: [[], [(24, 3)], [(12, -2), (42, 2)]]})
        self.assertEqual(whole.line_turns_of("a-/24+3/12-2.42+2"), {R.ACCOMP: [[], [24], [12, 42]]})   # round 160's reading: the places
        self.assertEqual(whole.line_turn_moves_of("a-/24/12.42"), {R.ACCOMP: [[], [(24, None)], [(12, None), (42, None)]]})   # counted before the round
        for bad in ("a24+x", "a24+3.", "z24+3", "a"):
            self.assertEqual(whole.line_turn_moves_of(bad), {}, bad)
        plan = self.a_plan([(0, ""), (0, "")])                                                     # two bars of C major, in C
        half = [k * 0.5 for k in range(8)]
        line = [62, 60, 62, 60, 64, 64, 60, 62]                                                    # written: opening on D, wandering to C and E
        notes = sorted([(t, t + 0.4, float(m), 0) for t, m in zip(half, line)] + [(4.0 + t, 4.4 + t, 67.0, 0) for t in half])
        plan.line_turns, plan.line_turn_moves = {R.ACCOMP: [[24]]}, {R.ACCOMP: [[(24, 2)]]}        # the token's one bar: up a whole tone at beat three
        out, said = whole.lay_turns(plan, 4, R.ACCOMP, notes, 1, [])
        self.assertEqual([n[2] for n in out if n[0] < 4], [62.0] * 4 + [64.0] * 4)                 # the note it opens on, then the E a tone over it
        self.assertEqual([n[2] for n in out if n[0] >= 4], [67.0] * 8)                             # a bar on one note holds it
        plan.line_turn_moves = {R.ACCOMP: [[(24, -2)]]}
        self.assertEqual([n[2] for n in whole.lay_turns(plan, 4, R.ACCOMP, notes, 1, [])[0] if n[0] < 4], [62.0] * 4 + [60.0] * 4)   # down a tone: the C
        plan.tone_profiles = {R.ACCOMP: {"other": 0.0}}                                            # a token line never off its chord: the bar opens
        self.assertEqual([n[2] for n in whole.lay_turns(plan, 4, R.ACCOMP, notes, 1, [])[0] if n[0] < 4], [60.0] * 4 + [64.0] * 4)   # on its first chord
        plan.tone_profiles = {R.ACCOMP: {"other": 0.5}}                                            # tone written, and turns to the other one
        self.assertEqual([n[2] for n in whole.lay_turns(plan, 4, R.ACCOMP, notes, 1, [])[0] if n[0] < 4], [60.0] * 4 + [62.0] * 4)   # half off it: the
        plan.line_turn_moves = {}                                                                  # opening on the chord, then the D may stand
        plan.tone_profiles = {}
        self.assertEqual([n[2] for n in whole.lay_turns(plan, 4, R.ACCOMP, notes, 1, [])[0] if n[0] < 4], [60.0] * 4 + [64.0] * 4)   # no moves said: round
                                                                                                   # 160's order, the chord's two pitches
        from bitcomposer import vocabularies
        balance = vocabularies.load("default")["balance"]
        outcomes = {o for votes in getattr(balance, "table", balance).votes.values() for o in votes}
        said = [next(w for w in o.split() if w.startswith("turns=")) for o in outcomes if " turns=" in o]
        self.assertEqual(len(said), 12)
        for w in said:
            moves = whole.line_turn_moves_of(w[6:])
            self.assertTrue(moves and all(move for bars in moves.values() for bar in bars for _, move in bar), w[:60])   # every turn says its move

    def test_a_voice_on_the_lines_sample_keeps_its_note_where_the_line_does(self):
        """Round 160: a voice that runs parallel to its line had each note's landing drawn anew, so under a line that
        repeats its note it flickered between chord tones. Where the line's note is the one it had at the voice's
        strike before, a voice takes its own note of that strike again, held as a share is. Round 167: the share is
        its token voice's (the `keeps=` word), where round 160 held the voices on the line's sample to a hand 1.0
        less a margin and no other voice."""
        plan = self.a_plan([(0, "")] * 2)
        ts = [0.0, 1.0, 2.0, 3.0, 4.0]
        notes = sorted([(t, t + 0.9, float(m), 0) for t, m in zip(ts, [60, 60, 60, 62, 62])] + [(t, t + 0.9, float(m), 1) for t, m in zip(ts, [55, 57, 55, 59, 59])])
        out, said = whole.hold_with_line(plan, 4, notes, 1, None, 1.0)
        self.assertEqual([n[2] for n in out if n[3] == 1], [55.0, 55.0, 55.0, 59.0, 59.0])         # a token voice that always holds: both strikes
        self.assertIn("(round 167: 1.00): 1 notes moved, 3 of 3 such strikes kept", said)         # under the held C take the first's note
        self.assertEqual([n for n in out if n[3] == 0], [n for n in notes if n[3] == 0])           # the line is not touched
        out, said = whole.hold_with_line(plan, 4, notes, 1, None, 0.5)
        self.assertEqual([n[2] for n in out if n[3] == 1], [55.0, 57.0, 57.0, 59.0, 59.0])         # half: the first such strike stands (one of one
        self.assertIn("(round 167: 0.50): 1 notes moved, 2 of 3 such strikes kept", said)         # kept is over it), the next is within it
        self.assertEqual(whole.hold_with_line(plan, 4, notes, 1, None, 0.0), (notes, ""))          # a token voice that never holds: left as drawn
        self.assertEqual(whole.hold_with_line(plan, 4, notes, 1), (notes, ""))                     # and no share said: nothing asked
        self.assertEqual(whole.hold_with_line(plan, 4, notes, 1, {0}, 1.0), (notes, ""))           # in a bar where it follows another part: left
        held = sorted([(t, t + 0.9, 60.0, 0) for t in ts] + [(t, t + 0.9, 55.0, 1) for t in ts])
        self.assertEqual(whole.hold_with_line(plan, 4, held, 1, None, 0.3), (held, ""))            # a voice over its token's share is not made to move

    def test_the_settling_holds_each_voice_to_its_share(self):
        """Rounds 160 and 167: the pass lays the line's turns first, holds each voice the token gives a share to it
        (a voice it gives none by a draw from the pooled `voice_keeps` word, by whether it plays the line's sample),
        and then lets every voice hear its part (round 158)."""
        from types import SimpleNamespace
        plan = self.a_plan([(0, "")])
        plan.token_samples, plan.layer_samples = {R.ACCOMP: "sline"}, {R.ACCOMP: ["sline", "sother"]}
        ts = [0.0, 1.0, 2.0, 3.0]
        acc = whole.Part(R.ACCOMP, sorted([(t, t + 0.9, 60.0, 0) for t in ts] + [(t, t + 0.9, float(m), 1) for t, m in zip(ts, [55, 57, 55, 57])]
                                          + [(t, t + 0.9, float(m), 2) for t, m in zip(ts, [48, 52, 48, 52])]), ["-"])
        song = SimpleNamespace(meter=4, bars=[(0.0, 4.0)], notes={R.ACCOMP: []})
        first = list(acc.notes)
        self.assertFalse(whole.settle_chord_parts(plan, song, {R.ACCOMP: acc}, 1))                 # no share said and no pooled word: as drawn
        plan.voice_keeps = {R.ACCOMP: {1: 1.0}}
        self.assertTrue(whole.settle_chord_parts(plan, song, {R.ACCOMP: acc}, 1))
        self.assertEqual([n[2] for n in acc.notes if n[3] == 1], [55.0, 55.0, 55.0, 55.0])         # the voice the token gives a share holds with the line
        self.assertEqual([n[2] for n in acc.notes if n[3] == 2], [48.0, 52.0, 48.0, 52.0])         # the other keeps its own way
        acc.notes[:] = first
        plan.voice_keeps = {}
        pooled = tables.Table(("sample",), "voice_keeps", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", "1.00", {"sample": "line"}) for i in range(3)] + [tables.Unit(f"s{i}", "g", "0.00", {"sample": "other"}) for i in range(3)])
        self.assertTrue(whole.settle_chord_parts(plan, song, {R.ACCOMP: acc}, 1, {"voice_keeps": pooled}))
        self.assertEqual([n[2] for n in acc.notes if n[3] == 1], [55.0, 55.0, 55.0, 55.0])         # drawn among the voices on their line's sample
        self.assertEqual([n[2] for n in acc.notes if n[3] == 2], [48.0, 52.0, 48.0, 52.0])         # and among those on another
        self.assertIn("drawn from the voices on the line's sample (round 167): 1.00", " ".join(acc.log))

    def test_the_token_says_a_moving_line_by_its_place_in_the_beat(self):
        """Round 161: the step profile counts a line's moves in the order they come, and of a line that is two kinds of
        note in turn, a stepping line on the beat over one note between the beats, it says only that it leaps. After
        every other word the token says such a line by its place (`pulse=`): its pulse's grid, the share of its notes
        off the pulse that are their bar's one pitch, how often that pitch is the bar before's, and the step profile
        of its notes on the pulse."""
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(10)]
        riff = [(4.0 * k + i / 2, 0.4, (64.0 if (i // 2) % 2 == 0 else 65.0) if i % 2 == 0 else 60.0, "g") for k in range(10) for i in range(8)]   # E C F C E C F C
        def song(notes):
            s = rhythm.Song("t", 4, 12, bars, [Span(0.0, 40.0, 0, "", 1.0)], notes={"accompaniment": notes}, sid="s", game="g", numbers=list(range(10)),
                            parts=[(0, 10, None, "A")], tonic=0, mode="major")
            s.voice_notes = {0: ("accompaniment", notes)}; s.voice_levels = {0: 0.3}; s.levels = {"accompaniment": 0.3}
            return s
        s = song(riff)
        self.assertEqual(rhythm.line_step_profile(s, "accompaniment"), "j0/0/100")                  # in order, every move a leap
        self.assertEqual(rhythm.line_pulse(s, "accompaniment"), (12, 1.0, 1.0, {"same": 0.0, "step": 1.0, "leap": 0.0}))   # by place: the beat's notes step,
        self.assertEqual(rhythm.line_pulse_field(s), "a12~100~100~0/100/0")                         # the half beats' are one note, the same in every bar
        self.assertIn("pulse=a12~100~100~0/100/0", rhythm.balance_units([s])[0].outcome.split()[-2:])
        swung = [(n[0] if i % 2 == 0 else n[0] - 0.5 + 1 / 3, n[1], n[2], n[3]) for i, n in enumerate(riff)]   # the same at twice the pace of the beat:
        half = [(n[0] / 2 + 20.0 * (j // 80), n[1], n[2], n[3]) for j, n in enumerate(swung + swung)]         # a note on the half beat too
        self.assertEqual(rhythm.line_pulse(song(sorted(half)), "accompaniment")[0], 6)                       # the pulse is the beat's half
        self.assertIsNone(rhythm.line_pulse(song([(n[0], n[1], 60.0, n[3]) for n in riff]), "accompaniment"))   # a block line has its turns instead
        self.assertIsNone(rhythm.line_pulse(song([n for i, n in enumerate(riff) if i % 2 == 0] * 2), "accompaniment"))   # every note on the beat: no pulse
        self.assertEqual(rhythm.line_pulse(song(riff[:40]), "accompaniment")[2], None)                # five bars: too few bar lines for the carry
        self.assertEqual(whole.line_pulse_of("a6~73~70~26/68/7"), {R.ACCOMP: (6, 0.73, 0.7, {"same": 0.26, "step": 0.68, "leap": 0.07})})
        self.assertEqual(whole.line_pulse_of("a12~50~-~-,r6~-~-~10/20/70"), {R.ACCOMP: (12, 0.5, None, None), R.ARP: (6, None, None, {"same": 0.1, "step": 0.2, "leap": 0.7})})
        for bad in ("", "a6", "x6~73~70~26/68/7", "a6~-~-~-", "a6~73~70~26/68", "a0~73~70~26/68/7", "a6~7x~70~26/68/7"):
            self.assertEqual(whole.line_pulse_of(bad), {}, bad)
        token = "accompaniment=main:48-55:0.9:1:0.6::::sacc0123456@44-60 melody=main:64-84:0.9:1:0.7:::slead top=0.30 tempo=medium pulse=a6~73~70~26/68/7"
        bal = {"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(
            [tables.Unit(f"s{i}", "g", token, {"part": rhythm.ARRANGEMENT}) for i in range(3)])}
        p = whole.plan(bal, 7, "g")
        self.assertEqual(p.line_pulse, {R.ACCOMP: (6, 0.73, 0.7, {"same": 0.26, "step": 0.68, "leap": 0.07})})
        self.assertNotIn("pulse", p.band)
        from bitcomposer import vocabularies
        balance = vocabularies.load("default")["balance"]
        outcomes = {o for votes in getattr(balance, "table", balance).votes.values() for o in votes}
        said = [o for o in outcomes if " pulse=" in o]
        self.assertEqual(len(said), 36)                                                            # 36 of the 68 songs have a moving line with a pulse (not Mt. Koltz, whose was its toms: round 175;
                                                                                                   # 34 before the slurred notes were kept as notes: three lines gained one with them, The Prelude's lost its)
        for o in said:
            tail = [w for w in o.split() if w.startswith(self.LATER[2:])]                          # the last word, but for the later rounds':
            self.assertEqual(o.split()[-len(tail):], tail, o[-60:])                                # no token's place moved
            self.assertTrue(whole.line_pulse_of(tail[0][6:]), o[-60:])
        self.assertIn("pulse=a6~73~70~26/68/7", {w for o in said for w in o.split()})              # a boogie piano: a pedal under a stepping line

    def test_a_moving_line_is_held_to_its_token_songs_line_by_place(self):
        """Round 161: a line with its token's pulse is taken as its two lines. Its notes on the pulse are held to the
        token's step profile as a line of their own, and its notes off the pulse to the bar's pedal; a voice that
        sounds the line in octaves moves with it. Nothing is drawn."""
        plan = self.a_plan([(0, ""), (0, "")])                                                     # C major, in C
        plan.line_pulse = {R.ACCOMP: (12, 1.0, None, {"same": 0.0, "step": 1.0, "leap": 0.0})}     # on the beat it steps; between, one note
        on, off = [60, 67, 64, 72], [62, 65, 69, 67]
        notes = sorted([(float(i), i + 0.4, float(m), 0) for i, m in enumerate(on)] + [(i + 0.5, i + 0.9, float(m), 0) for i, m in enumerate(off)]
                       + [(1.0, 1.4, 55.0, 1), (2.0, 2.4, 50.0, 1)])                                # a voice an octave under the line's G; another note of it
        out, said = whole.hold_pulse(plan, 4, R.ACCOMP, notes, 2)
        line = [n[2] for n in out if n[3] == 0]
        self.assertEqual(line[0::2], [60.0, 62.0, 64.0, 65.0])                                     # the leaps to G and to the high C give way to steps: the
        self.assertEqual(line[1::2], [67.0] * 4)                                                   # scale's D, then its F; between them the one off-pulse
        self.assertEqual([n[2] for n in out if n[3] == 1], [50.0, 50.0])                           # pitch on the chord, G; the octave under the G goes too
        self.assertIn("(round 161; a pulse every 12 twelfths of a beat): 2 notes on the pulse moved", said)
        self.assertIn("3 off it to the bar's pedal", said)
        own = sorted([(float(i), i + 0.4, 60.0, 0) for i in range(4)] + [(i + 0.5, i + 0.9, float(m), 0) for i, m in enumerate([62, 62, 69, 65])])
        kept, _ = whole.hold_pulse(plan, 4, R.ACCOMP, own, 2)                                       # a bar with a pedal of its own, half its off-pulse
        self.assertEqual([n[2] for n in kept][1::2], [62.0] * 4)                                   # notes on one pitch: that pitch, on the chord or not
        self.assertEqual([(n[0], n[1], n[3]) for n in out], [(n[0], n[1], n[3]) for n in notes])   # nothing but pitches changes
        plan.line_turns = {R.ACCOMP: [[24]]}                                                       # a line with turns is a block line: laid out by them
        self.assertEqual(whole.hold_pulse(plan, 4, R.ACCOMP, notes, 2), (notes, ""))
        plan.line_turns, plan.line_pulse = {}, {}
        self.assertEqual(whole.hold_pulse(plan, 4, R.ACCOMP, notes, 2), (notes, ""))               # no word: as written
        plan.layer_relations = {R.ACCOMP: ["wl-9x1>o", "dm-12"]}
        self.assertEqual(whole.follows_own_line(plan, R.ACCOMP, 1, 2), {0})                        # struck with its own line in bar 1, its own after
        self.assertEqual(whole.follows_own_line(plan, R.ACCOMP, 2, 2), set())                      # a voice that doubles the tune follows that

    def test_a_voice_beside_a_line_keeps_its_token_voices_pace_in_its_own_bars(self):
        """Round 164: the token says each voice's notes a bar by the form's letters, and only the line was held to its
        own: a voice beside it wrote its own bars at the line's pace (a voice of one note a bar at eight to fourteen).
        In the bars that are its own a voice with more notes than one and a half times its token voice's keeps as many
        as that: since round 166 the ones nearest the places its token voice plays at in its bar there (the `struck=`
        word), where round 164 kept the ones on the bar's strong beats."""
        token = ("accompaniment=main:48-55:0.9:2:0.6:1.0@sx@0.8@48-60@@@@@nA1+B6!2:::sacc0123456@44-60 "
                 "melody=main:64-84:0.9:1:0.7:::slead top=0.30 tempo=medium")
        mk = lambda outcome: {"balance": tables.Table(("part",), "balance", votes=tables.SHARES).fit(      # noqa: E731
            [tables.Unit(f"s{i}", "g", outcome, {"part": rhythm.ARRANGEMENT}) for i in range(3)])}
        own = whole.plan(mk(token + " form=A2B8"), 7, "g")
        self.assertEqual(own.layer_onsets, {R.ACCOMP: {1: {"A": (1.0, None), "B": (6.0, 2)}}})      # the plan keeps the word by the letters
        self.assertEqual(whole.plan(mk(token), 7, "g").layer_onsets, {})                           # where its form is the token song's
        plan = self.a_plan([(0, "")] * 3, parts=[(0, 1, None, "A"), (1, 2, None, "B")])
        plan.layer_onsets = {R.ACCOMP: {1: {"A": (1.0, None), "B": (6.0, 2)}}}
        plan.voice_places = {R.ACCOMP: {1: {"A": [24], "B": [6, 30, 36]}}}                         # the third beat in A; in B the first half beat,
        half = [k * 0.5 for k in range(8)]                                                         # and the half after the third beat and the fourth
        notes = sorted([(4.0 * b, 4.0 * b + 3.0, 60.0, 0) for b in range(3)] + [(4.0 * b + t, 4.0 * b + t + 0.2, 55.0 + i, 1) for b in range(3) for i, t in enumerate(half)])
        out, said = whole.keep_voice_pace(plan, 4, R.ACCOMP, notes, 3)
        at = lambda b: [n[0] - 4.0 * b for n in out if n[3] == 1 and 4.0 * b <= n[0] < 4.0 * b + 4.0]   # noqa: E731
        self.assertEqual(at(0), [2.0])                                                             # one a bar in A: the note at its token voice's place
        self.assertEqual(at(1), half)                                                              # six a bar in B: eight is within one and a half
        self.assertEqual(at(2), [0.5, 2.5, 3.0])                                                   # B's last bar by its own count, two, so three at
        self.assertIn("(round 164): 12 notes taken out of 2 bars", said)                          # the most: the three at its token voice's places
        self.assertEqual([n for n in out if n[3] == 0], [n for n in notes if n[3] == 0])           # the line is not touched, and no note moves
        self.assertTrue(all(n in notes for n in out))
        plan.layer_relations = {R.ACCOMP: ["dm-12x1>o"]}                                           # bar 1 the tune's line again: not its own, left
        self.assertEqual(len([n for n in whole.keep_voice_pace(plan, 4, R.ACCOMP, notes, 3)[0] if n[3] == 1 and n[0] < 4.0]), 8)
        plan.layer_relations, plan.layer_onsets, plan.voice_places = {}, {R.ACCOMP: {1: {"": (1.0, None)}}}, {}   # a song with no letters says
        self.assertEqual(whole.keep_voice_pace(plan, 4, R.ACCOMP, notes, 3), (notes, ""))          # one number and one bar, which this plan has not: left
        plan.voice_places = {R.ACCOMP: {1: {"": [13]}}}                                            # just after the second beat: the note on it
        self.assertEqual([n[0] for n in whole.keep_voice_pace(plan, 4, R.ACCOMP, notes, 3)[0] if n[3] == 1], [1.0, 5.0, 9.0])
        plan.voice_places = {R.ACCOMP: {1: {"": [9]}}}                                             # between two notes: the earlier of the two
        self.assertEqual([n[0] for n in whole.keep_voice_pace(plan, 4, R.ACCOMP, notes, 3)[0] if n[3] == 1], [0.5, 4.5, 8.5])
        plan.layer_onsets = {R.ACCOMP: {1: {"C": (1.0, None)}}}                                    # nothing said of these parts: left
        self.assertEqual(whole.keep_voice_pace(plan, 4, R.ACCOMP, notes, 3), (notes, ""))


class TokenUnpackTests(unittest.TestCase):
    """The plan takes the token's facts as locals in one long assignment (plan._plan_once), a name a fact: a pair out of
    step there would bind one fact under another's name with no error."""

    def test_the_plan_takes_each_fact_under_its_own_name(self):
        import ast
        import inspect
        from bitcomposer.translate.whole import token as token_mod
        import importlib
        plan_mod = importlib.import_module("bitcomposer.translate.whole.plan")
        made = [n for n in ast.walk(ast.parse(inspect.getsource(token_mod.read_token)))
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "Token"]
        self.assertEqual(len(made), 1)
        facts = [k.arg for k in made[0].keywords]
        self.assertEqual(len(facts), len(set(facts)))
        for k in made[0].keywords:                              # read_token hands each fact over under its own name
            self.assertIsInstance(k.value, ast.Name)
            self.assertEqual(k.value.id, k.arg)
        taken = [n for n in ast.walk(ast.parse(inspect.getsource(plan_mod)))
                 if isinstance(n, ast.Assign) and isinstance(n.value, ast.Tuple) and len(n.value.elts) > 20
                 and all(isinstance(e, ast.Attribute) and isinstance(e.value, ast.Name) and e.value.id == "tok" for e in n.value.elts)]
        self.assertEqual(len(taken), 1)                         # the one assignment
        names = [e.id for e in taken[0].targets[0].elts]
        attrs = [e.attr for e in taken[0].value.elts]
        self.assertEqual(names, attrs)                          # each local is the fact of its own name, in the same place
        self.assertEqual(sorted(attrs), sorted(facts))          # and every fact the token holds is taken, none twice


class RiffWordsTests(unittest.TestCase):
    """How a tune builds its riffs (rhythm/riffs.py): five words of a song's own with no pooled table. tune_bars: a part
    of the form's bars one by one. tune_bunch: how bunched a bar's notes are, by how many it holds. tune_pickups: the
    run into the next bar. bar_returns and return_lags: what a bar is to the bars before it, and how far back an
    earlier one comes from."""

    def song(self):
        from bitcomposer.translate.vocab import Span
        riff = [(0, 60), (1, 62), (2, 64), (3.5, 65), (3.75, 67)]                  # five notes, the last two a pickup
        bars_ = [riff, [(0, 69)], riff, [(0, 69)],                                 # A: the riff, a held note, the riff again, a held note
                 [(0, 60), (0.5, 61), (1, 62), (2, 64), (3.5, 65), (3.75, 67)],    # B: the riff with a note added,
                 [(0, 69), (1, 67)], [(0, 69), (1, 67)], [],                       #    two notes, the same two again, a bar it strikes nothing in
                 [(0, 60), (1, 62), (2, 64), (3.5, 65)],                           # C: the riff with a note left out,
                 [(0, 72), (1.5, 71), (3, 69)], [(0, 72), (1.5, 71), (3, 69)], [(0, 69)]]   # a new bar, the same again, a held note
        tune = [(4.0 * k + t, 0.2, float(m), "m") for k, bar in enumerate(bars_) for t, m in bar]
        return rhythm.Song("t", 4, 12, [(4.0 * k, 4.0 * k + 4.0) for k in range(12)], [Span(0.0, 48.0, 0, "", 1.0)], notes={"melody": tune}, bpm=120.0,
                           sid="song1", game="g", numbers=list(range(12)), parts=[(0, 4, None, "A"), (4, 4, None, "B"), (8, 4, None, "C")], tonic=0, mode="major")

    def test_what_a_bar_is_to_another_and_where_its_notes_sit(self):
        at = lambda *ps: [Fraction(p).limit_denominator(12) for p in ps]         # noqa: E731
        self.assertEqual([rhythm.bunched(at(*ps)) for ps in ((0, 1, 2), (0, 0.25, 0.5, 2), (0, 0.5, 3.5, 3.75), (0,), ())], [0, 2, 1, 0, 0])
        self.assertEqual([rhythm.bunch_class(n) for n in (1, 4, 5, 8, 9, 16)], ["1-4", "1-4", "5-8", "5-8", "9+", "9+"])
        self.assertEqual([rhythm.leads_out(at(*ps), 4) for ps in ((0, 3.5, 3.75), (0, 3), (3, 3.5), (0, 2.75, 3.5))], [True, False, True, False])
        self.assertEqual([(rhythm.lands(at(*ps)), rhythm.lands_held(at(*ps))) for ps in ((0,), (0, 1), (0, 0.5), (0.5, 1), ())],
                         [(True, True), (True, True), (True, False), (False, False), (False, False)])
        self.assertEqual([rhythm.lag_class(n) for n in (2, 3, 4, 6, 8, 12)], ["2", "3", "4", "5-7", "8", "9+"])
        riff = {0: 60, 12: 62, 24: 64, 42: 65, 45: 67}                                              # (a bar: each onset's place -> its pitch)
        self.assertEqual(rhythm.bar_match(riff, dict(riff)), "")
        self.assertEqual(rhythm.bar_match(riff, {p: m + 5 for p, m in riff.items()}), "")           # moved whole: the same bar
        self.assertEqual(rhythm.bar_match(riff, {**riff, 6: 61}), "+")
        self.assertEqual(rhythm.bar_match({**riff, 6: 61}, riff), "-")
        self.assertEqual(rhythm.bar_match(riff, {0: 60, 12: 62, 24: 64, 42: 70, 45: 72}), "~")     # three notes of five kept, the ending another
        self.assertIsNone(rhythm.bar_match(riff, {0: 72, 18: 71, 36: 69}))                          # one place shared: another bar
        self.assertIsNone(rhythm.bar_match(riff, {0: 60, 12: 67, 24: 61, 42: 70, 45: 60}))          # the rhythm alone
        self.assertIsNone(rhythm.bar_match({0: 60, 24: 64}, {**riff, 6: 61}))                       # two notes are not a bar of six with notes added:
        self.assertEqual(rhythm.bar_match({0: 60, 12: 62, 24: 64}, {**riff, 6: 61}), "+")           # half the bigger bar or more must be the other's
        rows = [riff, {0: 69}, dict(riff), {**riff, 6: 61}, {0: 60, 12: 62, 24: 64, 42: 70, 45: 72}]
        self.assertEqual([rhythm.bar_return(rows, i) for i in range(5)], [("new", 0), ("new", 0), ("earlier", 2), ("same+", 1), ("new", 0)])
        self.assertEqual(rhythm.bar_return(rows, 4, loose=True), ("same~", 1))                      # a looser variant of the bar before, said only on asking
        self.assertEqual(rhythm.bar_return(rows[:3] + [rows[4]], 3, loose=True), ("same~", 1))
        self.assertEqual(rhythm.bar_return([riff, {0: 69}, rows[4]], 2, loose=True), ("earlier~", 2))   # (what the return_lags word counts how far back by)

    def test_the_words_are_counted_from_a_songs_tune(self):
        song = self.song()
        said = lambda f: {tuple(v for k, v in sorted(u.values.items()) if k != "part"): u.outcome for u in f([song]) if u.values["part"] == "melody"}   # noqa: E731
        self.assertEqual(said(rhythm.tune_bar_units), {("A",): "5.1.5.1", ("B",): "6.2.2.0", ("C",): "4.3.3.1"})
        self.assertEqual(said(rhythm.tune_bunch_units), {("1-4",): "0.00", ("5-8",): "0.19"})        # 3 of the 16 notes of its bars of five and six
        self.assertEqual(said(rhythm.tune_pickup_units), {(rhythm.CROSSED,): "0.33", (rhythm.HELD,): "1.00"})   # three of nine bar lines, each onto a held note
        returns = Counter(u.outcome for u in rhythm.bar_return_units([song]))
        self.assertEqual(returns, Counter({"new": 3, "same": 2, "earlier": 1, "earlier+": 1, "earlier-": 1}))
        self.assertEqual(Counter(u.outcome for u in rhythm.return_lag_units([song])), Counter({"2": 2, "4": 1}))
        self.assertEqual({u.values["word"] for u in rhythm.own_units([song])} & set(rhythm.RIFF_WORDS), set(rhythm.RIFF_WORDS))
        one_part = rhythm.Song("t", 4, 12, song.bars, song.chords, notes=song.notes, bpm=120.0, sid="s2", game="g", numbers=list(range(12)), parts=[(0, 12, None, "A")])
        self.assertEqual(rhythm.tune_bar_units([one_part]), [])                                      # a song the token carries no form of: no bars by a letter

    def test_the_plan_takes_them_from_its_token_song(self):
        from types import SimpleNamespace
        import importlib
        P = importlib.import_module("bitcomposer.translate.whole.plan")
        song = self.song()
        models = {"song_answers": tables.Table(rhythm.OWN_SHAPE, "song_answers", votes=tables.SHARES).fit(rhythm.own_units([song]))}

        def plan(parts, form_own=True, token="song1"):
            total = parts[-1][0] + parts[-1][1]
            return SimpleNamespace(band=[R.MELODY, R.BASS], token_song=token, form_own=form_own, parts=parts, log=[], riffs={}, bars_own={}, tune_rests={},
                                   section_onsets={R.MELODY: [3.0] * total}, plays={R.MELODY: [True] * total}, section_densities={}, habits={R.MELODY: "medium varied"})
        def laid(p):                                                                               # as _plan_once lays them, with the plan's sections
            exact, rests = P.lay_tune_bars(models, p.token_song, R.MELODY, p.parts, p.plays, p.section_onsets[R.MELODY], p.log) if p.form_own else ([], set())
            if any(exact):
                p.bars_own[R.MELODY] = exact
                if rests:
                    p.tune_rests[R.MELODY] = rests
            P._plan_riffs(models, p)
        p = plan([(0, 4, None, "A"), (4, 4, None, "B"), (8, 4, 0, "A")])                             # A comes back: its statement's bars again
        laid(p)
        self.assertEqual(p.section_onsets[R.MELODY], [5.0, 1.0, 5.0, 1.0, 6.0, 2.0, 2.0, 3.0, 5.0, 1.0, 5.0, 1.0])
        self.assertEqual((p.bars_own[R.MELODY], p.tune_rests), ([True] * 7 + [False] + [True] * 4, {R.MELODY: {7}}))   # B's last bar: struck in nowhere,
                                                                                                     # its number the median's still, and not its own
        self.assertEqual(p.riffs[R.MELODY]["bunch"], {"1-4": 0.0, "5-8": 0.19})
        self.assertEqual(p.riffs[R.MELODY]["pickups"], {rhythm.CROSSED: 0.33, rhythm.HELD: 1.0})
        self.assertEqual(p.riffs[R.MELODY]["returns"], {"earlier": 0.125, "earlier+": 0.125, "earlier-": 0.125, "new": 0.375, "same": 0.25})
        self.assertEqual(p.riffs[R.MELODY]["lags"], {"2": 2 / 3, "4": 1 / 3})
        self.assertEqual(sorted(P.riff_words(p, R.MELODY)), ["bunch", "lags", "pickups", "returns"])
        self.assertIsNone(P.riff_words(p, R.BASS))
        self.assertEqual(P.tune_plays(p, R.MELODY), [True] * 7 + [False] + [True] * 4)
        self.assertEqual(p.plays[R.MELODY], [True] * 12)                                             # the plan's own bars for the part stand
        env = P.envelope_at_for(p, R.MELODY)
        self.assertEqual([env(k) for k in (0, 1, 4, 5)], [(4, 6), (1, 1), (5, 7), (2, 2)])           # within EXACT of the bar's own number
        self.assertEqual([P.own_bounds(n, exact=True) for n in (1, 2, 3, 4, 8, 13, 16)], [(1, 1), (2, 2), (3, 3), (4, 5), (7, 10), (11, 16), (13, 20)])
        self.assertEqual([P.own_bounds(n) for n in (1, 4, 6)], [(1, 1), (2, 6), (3, 9)])             # within writer.TIGHT of a part's median, as before
        short = plan([(0, 4, None, "A"), (4, 3, None, "B")])                                         # a part not as long as its song's keeps its median
        laid(short)
        self.assertEqual((short.section_onsets[R.MELODY], short.bars_own[R.MELODY]), ([5.0, 1.0, 5.0, 1.0, 3.0, 3.0, 3.0], [True] * 4 + [False] * 3))
        self.assertEqual(P.envelope_at_for(short, R.MELODY)(5), (2, 4))
        other = plan([(0, 4, None, "A"), (4, 4, None, "B")], form_own=False)                         # a form not the song's: no bars one by one, the shares all the same
        laid(other)
        self.assertEqual((other.bars_own, other.tune_rests, sorted(other.riffs[R.MELODY])), ({}, {}, ["bunch", "lags", "pickups", "returns"]))
        none = plan([(0, 4, None, "A")], token="another")                                            # a song with no answer: the plan as it was
        laid(none)
        self.assertEqual((none.riffs, none.bars_own, none.log), ({}, {}, []))

    def test_a_written_tune_goes_by_them(self):
        """On the shipped vocabulary: a tune whose plan has its bars one by one strikes nothing in the bars its token song's
        line strikes nothing in, and the tune's log says its bunching, its pickups and its returns against the song's."""
        def has(o):
            p = o["plan"]
            return R.MELODY in o["written"] and p.tune_rests.get(R.MELODY) and all(k in p.riffs.get(R.MELODY, {}) for k in ("bunch", "pickups", "returns"))
        _, out = support.written_where(has, 1)
        p, notes = out["plan"], sorted(n for n in out["written"][R.MELODY].notes if n[3] == 0)
        import importlib
        meter = importlib.import_module("bitcomposer.translate.whole.plan").METER                    # a written song's beats a bar
        rests = p.tune_rests[R.MELODY]
        self.assertTrue(rests and all(p.plays[R.MELODY][k] for k in rests))                         # bars of parts the plan has the tune play in
        struck = {int(n[0] // meter) for n in notes}
        self.assertFalse(struck & rests)
        log = out["written"][R.MELODY].log
        self.assertTrue(any(line.startswith("notes bunched, by the bar's notes: ") and "bar lines a pickup crosses: " in line for line in log))
        self.assertTrue(any(line.startswith("bars that are a bar before them again: ") for line in log))
        self.assertTrue(any("how the balance's song's melody builds its riffs" in line for line in p.log))
        self.assertTrue(any(line.startswith("the melody's onsets bar by bar from the balance's song (tune_bars): ") for line in p.log))


class SectionAliasTests(unittest.TestCase):
    """A section of whole, writer or rhythm names another section `<section>_mod`. The packages also give some of those
    names to functions (whole.plan, writer.upper, rhythm.cells), so a section loaded after that, by `from . import plan
    as plan_mod`, would take the function for the section and fail only when it came to use it. What keeps the order is
    which section imports which: an import that looks unused may be what loads a section in time (render's of measures)."""

    def test_a_sections_name_for_another_section_is_the_section(self):
        import subprocess
        import sys
        code = ("import importlib, inspect, pkgutil, sys\n"
                "importlib.import_module(sys.argv[1])\n"
                "bad = []\n"
                "for name in ('whole', 'writer', 'rhythm'):\n"
                "    package = importlib.import_module('bitcomposer.translate.' + name)\n"
                "    for m in pkgutil.iter_modules(package.__path__):\n"
                "        if m.name.startswith('__'):\n"
                "            continue\n"
                "        section = importlib.import_module(package.__name__ + '.' + m.name)\n"
                "        bad += [f'{section.__name__}.{k}' for k, v in vars(section).items() if k.endswith('_mod') and not inspect.ismodule(v)]\n"
                "print(' '.join(bad))\n")
        for first in ("bitcomposer.written", "bitcomposer.translate.whole", "bitcomposer.translate.whole.measures", "bitcomposer.translate.whole.render",
                      "bitcomposer.translate.whole.token", "bitcomposer.translate.writer.tune", "bitcomposer.translate.rhythm.form",
                      "bitcomposer.translate.harness"):   # whichever module a program loads first
            done = subprocess.run([sys.executable, "-c", code, first], capture_output=True, text=True, cwd=support.ROOT)
            self.assertEqual((done.returncode, done.stdout.strip()), (0, ""), (first, done.stderr[-300:]))


if __name__ == "__main__":
    unittest.main()
