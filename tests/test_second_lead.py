"""A second lead: a voice that is the tune's own notes again (in place, a lag off, in parallel, or its earlier bars).

The reader had two tests for a voice that goes with the tune: the whole voice the tune's notes at one delay (a
double: then dropped from every count), or its stretches on one sample struck with the tune's notes (a layer of the
tune). A lead guitar that echoes the tune a third of a beat off for some bars, harmonises it for others and keeps its
earlier riff under the next phrase passed neither, and was written by a backing part's rules. These tests hold the
bar-by-bar reading (roles.shadow_bars), the word that says it (arrangement.shadow_word, lag_text), its parsing
(token.relation_stretches, relation_lags) and the writing of an earlier bar again (plan.stretched_notes)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import unittest  # noqa: E402,F401

from bitcomposer.translate import rhythm, roles, whole  # noqa: E402
from bitcomposer.translate.rhythm import readings  # noqa: E402
from bitcomposer.translate.whole import plan as _unused  # noqa: E402,F401
from bitcomposer.translate.whole import token  # noqa: E402

RIFF = [(0.5, 70), (1.0, 77), (1.5, 70), (2.0, 78), (2.5, 70), (3.0, 80), (3.5, 70)]   # a pedal riff on the half beats


class ShadowBars(unittest.TestCase):
    def test_a_bar_is_the_tunes_in_place_a_lag_off_in_parallel_or_an_earlier_bar(self):
        tune = RIFF
        self.assertEqual(roles.shadow_bar(list(RIFF), tune, []), ("double", 0, 0.0, 0))
        ahead = [(t - 1 / 3, m) for t, m in RIFF]                                         # the same notes a third of a beat sooner
        kind, semi, lag, back = roles.shadow_bar(ahead, tune, [])
        self.assertEqual((kind, semi, back), ("double", 0, 0))
        self.assertAlmostEqual(lag, -1 / 3)
        behind = [(t + 0.25, m) for t, m in RIFF]                                         # and a sixteenth later
        self.assertAlmostEqual(roles.shadow_bar(behind, tune, [])[2], 0.25)
        thirds = [(t, m + (3 if i % 2 else 4)) for i, (t, m) in enumerate(RIFF)]          # the rhythm a third over (3 or 4 semitones)
        self.assertEqual(roles.shadow_bar(thirds, tune, [])[:2], ("parallel", 4))
        chord = [(t, 60 + 7 * (i % 3)) for i, (t, _) in enumerate(RIFF)]                  # the rhythm at any notes: a part struck with it
        self.assertEqual(roles.shadow_bar(chord, tune, [])[0], "own")
        held = [(0.0, 82), (2.0, 85)]                                                     # the tune holds long notes; the voice keeps the riff
        self.assertEqual(roles.shadow_bar(list(RIFF), held, [[(0.0, 60)], RIFF, held]), ("again", 0, 0.0, 2))
        self.assertEqual(roles.shadow_bar(ahead, held, [RIFF])[0], "again")               # a lag off it too
        self.assertEqual(roles.shadow_bar([(0.0, 50), (1.0, 55), (2.5, 59)], tune, [])[0], "own")

    def test_a_voice_is_read_bar_by_bar(self):
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(6)]
        tune = sorted((4.0 * k + t, m, "g") for k in range(6) for t, m in RIFF)
        voice = sorted([(4.0 * k + t - 1 / 3, m, "g") for k in (1, 2) for t, m in RIFF if t > 0.5]        # two bars an echo
                       + [(4.0 * k + t, m + 4, "g") for k in (3, 4) for t, m in RIFF]                   # two a third over
                       + [(20.0, 40, "g")])                                                             # a bar of one note: no bar
        rows = roles.shadow_bars(voice, tune, bars)
        self.assertEqual([r and r[0] for r in rows], [None, "double", "double", "parallel", "parallel", None])
        self.assertEqual(roles.shadow_share(rows), (4, 1.0))


class ShadowWord(unittest.TestCase):
    def _song(self, voice, tune, n=12):
        from bitcomposer.translate.vocab import Span
        bars = [(4.0 * k, 4.0 * k + 4.0) for k in range(n)]
        return rhythm.Song("t", 4, 4, bars, [Span(0.0, 4.0 * n, 0, "", 1.0)], notes={"melody": tune}, sid="s", game="g", numbers=list(range(n)))

    def test_the_word_says_the_echo_the_riff_kept_and_the_harmony(self):
        long_notes = [(0.0, 82), (2.0, 85)]
        tune = sorted([(4.0 * k + t, m) for k in range(0, 4) for t, m in RIFF] + [(4.0 * k + t, m) for k in range(4, 8) for t, m in long_notes]
                      + [(4.0 * k + t, m) for k in range(8, 12) for t, m in RIFF])
        voice = sorted([(4.0 * k + t - 1 / 3, m) for k in range(0, 4) for t, m in RIFF if t > 0.5]       # four bars an echo, a third of a beat ahead
                       + [(4.0 * k + t, m) for k in range(4, 8) for t, m in RIFF]                       # four keeping the riff, four bars back
                       + [(4.0 * k + t, m + 4) for k in range(8, 11) for t, m in RIFF])                 # three a third over, then a rest
        word = rhythm.shadow_word(self._song(voice, tune), [(t, m, "g") for t, m in voice], [(t, m, "g") for t, m in tune])
        self.assertEqual(word, "dm+0~-4x4>rm+0b4x4>pm+4x3>o")
        self.assertEqual(token.relation_stretches(word), [("double", "melody", 0, 4), (("again", 4), "melody", 0, 4), ("parallel", "melody", 4, 3), ("own", None, None, None)])
        self.assertEqual([round(x, 3) for x in token.relation_lags(word)], [-0.333, 0.0, 0.0, 0.0])
        self.assertEqual(token.relation_stretches("ox9>dm-12x14>o"), [("own", None, None, 9), ("double", "melody", -12, 14), ("own", None, None, None)])   # as before
        self.assertEqual(token.relation_lags("ox9>dm-12x14>o"), [0.0, 0.0, 0.0])
        self.assertEqual(token.relation_stretches("db+12x2>w1+24"), [("double", "bass", 12, 2), ("with", ("voice", 1), 24, None)])     # a "b" part is no bars back

    def test_a_voice_its_own_in_most_bars_has_no_such_word(self):
        tune = sorted((4.0 * k + t, m) for k in range(12) for t, m in RIFF)
        own = sorted((4.0 * k + t, 50 + (3 * i + k) % 11) for k in range(12) for i, t in enumerate((0.0, 0.75, 1.5, 2.25, 3.0)))
        self.assertEqual(rhythm.shadow_word(self._song(own, tune), [(t, m, "g") for t, m in own], [(t, m, "g") for t, m in tune]), "")

    def test_a_lag_is_said_in_twelfths_of_a_beat(self):
        self.assertEqual((rhythm.lag_text(1 / 3), rhythm.lag_text(-0.25), rhythm.lag_text(0.02), rhythm.lag_text(1.0)), ("g4", "g-3", "", "g12"))
        self.assertEqual((rhythm.lag_of("g4"), rhythm.lag_of("g-3"), rhythm.lag_of(""), rhythm.lag_of("gx")), (1 / 3, -0.25, 0.0, 0.0))


class DoublesOfTheTune(unittest.TestCase):
    def test_a_double_of_the_tune_is_the_tunes_voice_and_another_parts_is_not(self):
        read_as = {0: ("melody", None), 1: ("double", 0), 2: ("bass", None), 3: ("double", 2), 4: ("double", 1), 5: ("melody", 0), 6: ("double", 5)}
        self.assertEqual(readings._tune_doubled(1, read_as, {"echo_ms": 120.0}, 150.0), (0, 0.3))          # 120 ms at 150: 0.3 beats
        self.assertEqual(readings._tune_doubled(1, read_as, {"share": 0.9, "delay": 0.0}, 150.0), (0, 0.0))
        self.assertEqual(readings._tune_doubled(3, read_as, {"echo_ms": 120.0}, 150.0), (None, 0.0))       # the bass's double: as it was
        self.assertEqual(readings._tune_doubled(4, read_as, {"echo_ms": 60.0}, 120.0)[0], 0)               # a double of the tune's double
        self.assertEqual(readings._tune_doubled(6, read_as, {"echo_ms": 60.0}, 120.0), (None, 0.0))        # of a layer of the tune: not the tune's voice


class WritingASecondLead(unittest.TestCase):
    def test_an_earlier_bar_of_the_line_is_played_again(self):
        from types import SimpleNamespace
        line = [(4.0 * k + t, 4.0 * k + t + 0.4, float(m), 0) for k in range(4) for t, m in ((0.0, 60 + k), (1.0, 64 + k), (2.5, 67 + k))]
        written = {"melody": SimpleNamespace(notes=line)}
        log = []
        spans = [(("again", 2), "melody", 0, 2, 4)]                                      # bars 3 and 4: the line's bars 1 and 2
        got = whole.stretched_notes(1, [], spans, written, set(range(12)), 4, log)
        self.assertEqual([(n[0], n[2], n[3]) for n in got], [(8.0 + t if k == 0 else 12.0 + t, float(m + k), 1) for k in range(2) for t, m in ((0.0, 60), (1.0, 64), (2.5, 67))])
        self.assertTrue(any("2 bars before again" in line_ for line_ in log), log)
        self.assertEqual(whole.stretched_notes(1, [], [(("again", 9), "melody", 0, 2, 4)], written, set(range(12)), 4, []), [])   # no such bars: nothing

    def test_a_voice_is_played_its_lag_behind_its_line(self):
        from types import SimpleNamespace
        p = SimpleNamespace(layer_relations={"melody": ["dm+0~-4x2>pm+4x2>o"]}, layer_lags={"melody": [0.25]}, bars=8)
        self.assertAlmostEqual(whole.lag_at(p, "melody", 1, 0), -1 / 3)                   # the stretch's own lag
        self.assertAlmostEqual(whole.lag_at(p, "melody", 1, 3), 0.25)                     # a stretch with none: the voice's
        self.assertEqual(whole.lag_at(p, "melody", 0, 0), 0.0)                            # the line itself: none
        q = SimpleNamespace(layer_relations={}, layer_lags={}, bars=8)
        self.assertEqual(whole.lag_at(q, "melody", 1, 0), 0.0)


if __name__ == "__main__":
    unittest.main()
