"""The product's performance of a written song (bitcomposer/performance.py) and
its wall against the writer: the bare performance is the writer byte for
byte, the engine never imports the product layer, the player's choices are
what they say."""
import math
import subprocess
import sys
import tempfile
import unittest

try:
    from . import support  # noqa: F401  the repo on sys.path, and a cache folder of the tests' own
except ImportError:          # discover -s tests imports the modules top-level
    import support  # noqa: F401
from bitcomposer import performance, vocabularies, written
from bitcomposer.cli import build_parser, compose_from_args
from bitcomposer.packs import bit_voices
from bitcomposer.performance import Performance
from bitcomposer.translate import whole


def _notes(score):
    return [(n.voice, round(n.start, 6), n.pitch, n.volume, None if n.end is None else round(n.end, 6), tuple(n.bends), n.echo)
            for n in score.notes]


C_MAJOR = {0, 2, 4, 5, 7, 9, 11}
LINE = [(0, 1, 60), (1, 1, 64), (2, 0.5, 62), (2.5, 0.5, 65), (3, 0.25, 60), (3.25, 0.25, 67), (3.5, 1.5, 60), (5, 2, 69), (7, 1, 67)]
SECOND = [(0, 4, 55), (4, 4, 55)]     # the tune's second voice: two held notes at one pitch, no high point


def _register(midi):
    return round(0x1000 * 2 ** ((midi - 60) / 12))


def _bend_song(passes=2):
    """A small written song for the bends step, in C major at 120 beats a minute (a beat 0.5 s), two bars played
    `passes` times (the loop from the first bar): the tune's line (LINE: start and length in beats, midi), its high
    points at beats 1 (E, 0.5 s), 2.5 (F, 0.25 s), 3.25 (G, 0.125 s) and 5 (A, 1 s), and its second voice (SECOND).
    Returns (score, plan, first, written) as perform has them."""
    from types import SimpleNamespace
    from bitcomposer.spc.notes import Note
    written = {"melody": SimpleNamespace(notes=[(a, a + b, m, 0) for a, b, m in LINE] + [(a, a + b, m, 1) for a, b, m in SECOND])}
    plan = SimpleNamespace(band=["melody"], voices={"melody": 2}, tonic=0, mode="major", bpm=120.0, bars=2, loop_bar=0, log=[], token_song=None)
    notes = []
    for j in range(passes):
        for a, b, m, v in written["melody"].notes:
            notes.append(Note(v, (a + 8 * j) * 0.5, 1, _register(m), (64, 64), (0, 0), 127, False, False, end=(b + 8 * j) * 0.5))
    notes.sort(key=lambda n: (n.start, n.voice))
    return SimpleNamespace(notes=notes), plan, {"melody": 0}, written


def _bent_table(outcome="0.10:2:0.10"):
    """A `bends` table counted from three songs whose tune and counter-line both answer `outcome`."""
    from bitcomposer.translate import tables
    return tables.Table(("part",), "bends", votes=tables.SHARES).fit(
        [tables.Unit(f"s{i}", "g", outcome, {"part": part}) for i in range(3) for part in ("melody", "counter")])


def _held_and_vibrato(n):
    """A performed note's bends as (the held bend or None, the vibrato's): a first bend most of a semitone or more over
    the register the note is keyed on is the `bends` word's, and what follows it is the vibrato about the written pitch."""
    if n.bends and n.bends[0][1] >= n.pitch * 2 ** (0.9 / 12):
        return n.bends[0], n.bends[1:]
    return None, n.bends


class PerformanceTests(unittest.TestCase):
    def test_the_bare_performance_is_the_writer_byte_for_byte(self):
        """compose_written under Performance.none() writes what whole.compose writes with the writer's own constants:
        the product's door adds a title and a message, no note, no bend, no echo of its own."""
        for seed in (7, 201):
            ours = written.compose_written(seed=seed, performance=Performance.none())
            label = vocabularies.label(vocabularies.DEFAULT)
            table, own = bit_voices.use()                       # bitComposer's own voices: the default set's table and the sample ids it answers for
            theirs = whole.compose(vocabularies.load(vocabularies.DEFAULT), table, own, "bit", seed, game=label,
                                   title=f"{label} {seed}", max_bars=written.MAX_BARS, min_bars=written.MIN_BARS,
                                   tail_bars=written.TAIL_BARS, themed=False, band_returns=False, read=False, fade=written.FADE, loops=1)
            self.assertEqual(_notes(ours["score"]), _notes(theirs["score"]), seed)
            self.assertEqual(ours["plan"].letters, theirs["plan"].letters)
            self.assertEqual(ours["info"]["performance"], "bare")
            self.assertEqual(ours["info"]["vibrato"], 0)
            self.assertIn("performance: none", ours["score"].message[4])

    def test_the_engine_never_imports_the_product_layer(self):
        """translate/ is tuned against the games and measured by the tools; the player's choices stay outside it."""
        code = ("import sys, bitcomposer.translate.whole, bitcomposer.translate.pack, bitcomposer.translate.packtables; "
                "print('bitcomposer.performance' in sys.modules)")
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
        self.assertEqual(out.stdout.strip(), "False")

    def test_the_players_performance_asks_and_adds_what_it_says(self):
        """The default: the theme returns with the band, at least sixteen bars, the loop twice, the echo the
        vocabulary's word (round 72: the delay in ms as the word carries it), vibrato on held notes of the tune and the
        counter only, as bends within the depth, no note moved; a note the `bends` word bent (keyed on under its
        written pitch and brought up to it) takes its vibrato about the written pitch."""
        echoes, vib = [], 0
        for seed in range(1, 13):
            out = written.compose_written(seed=seed)
            info, plan, score = out["info"], out["plan"], out["score"]
            self.assertEqual((info["performance"], info["carry_theme"], info["band_returns"]), ("player", True, True))
            self.assertGreaterEqual(plan.bars, 16, seed)
            if info["echo"] is not None:
                echoes.append(info["echo"])
                self.assertRegex(info["echo"], r"^\d+ ms$")
            vib += info["vibrato"]
            first = whole.voice_map(plan, out["written"])           # each part's first voice in the score
            voices = {v for role in performance.VIBRATO_PARTS if role in first for v in range(first[role], first[role] + plan.voices.get(role, 1))}
            for n in score.notes:
                if n.bends:
                    self.assertIn(n.voice, voices, seed)                # the tune's and the counter-line's voices, no other part's
                    held, swings = _held_and_vibrato(n)
                    about = held[1] if held else n.pitch                # a bent note's vibrato is about the pitch it was bent to
                    if swings:
                        self.assertGreaterEqual(n.end - n.start, performance.VIBRATO_HOLD)
                    for _, p in swings:
                        self.assertLessEqual(abs(1200 * math.log2(p / about)), 100.5)   # within a semitone (the word's depth, round 72), to the register's rounding
                    self.assertGreaterEqual(n.bends[0][0], n.start)   # a word's onset can be the note's own start (a game voice that bends from its first row)
                    self.assertLess(n.bends[-1][0], n.end)
            self.assertIn("performance:", score.message[4])
        self.assertGreater(len(echoes), 0)
        self.assertGreater(vib, 0)

    def test_the_players_echo_is_the_vocabularys_word_on_its_own_stream(self):
        """Round 72: the default player's echo is the `echo` word's outcome (volume, delay, feedback, the sending parts),
        drawn by the writer's own draw on the performance's stream, not a rule by tempo and density over ECHO_WET; the
        message says so. Without the word, the sound set's habits stand, and the message says that instead."""
        import random
        models = vocabularies.load(vocabularies.DEFAULT)
        for start in (68554, 87326, 5):
            seed, out = support.written_where(lambda o: o["info"]["echo"] is not None, start=start)   # three songs with an echo
            plan = out["plan"]
            plan.log = []
            word = whole.render.echo_word(models, plan, random.Random(f"written:{seed}:performance:echo"))
            self.assertEqual(word["delay"], out["info"]["echo"])
            self.assertTrue({n.voice for n in out["score"].notes if n.echo})
            self.assertIn(f"echo {word['delay']} at {word['wet']:.2f} of full (the vocabulary's word)", out["score"].message[4])
            self.assertIn(word["word"], models["echo"].vocabulary)        # one of FFVI's own echo words (wet 0 to 0.39), never the old 0.4 slap rule
            self.assertEqual(set(n.echo_delay for n in out["score"].notes), {word["seconds"]})
        # a vocabulary without the word: the sound set's habits, said so
        bare = {k: v for k, v in models.items() if k != "echo"}
        import unittest.mock as mock
        with mock.patch.object(vocabularies, "load", lambda name: bare):
            out = written.compose_written(seed=7)
        self.assertIn("(the sound set's habit)" if out["info"]["echo"] else "no echo", out["score"].message[4])
        self.assertTrue(any("the vocabulary having no echo word" in l for l in out["plan"].log))

    def test_the_vibratos_words_and_its_notes_are_drawn_on_one_stream(self):
        """Round 184: the words a part, then each held note's draw, on the one stream. Each had been given the stream
        made anew from its name, so the notes' draws were the numbers the words had just taken."""
        from unittest import mock
        from bitcomposer import performance
        streams = []
        with mock.patch.object(performance, "vibrato_words", lambda models, plan, rng: streams.append(rng) or {}), \
                mock.patch.object(performance, "vibrato", lambda score, plan, first, words, rng: streams.append(rng) or 0):
            performance.perform({"plan": None, "score": None, "first": {}}, performance.Performance.player(), {}, 5)
        self.assertEqual(len(streams), 2)
        self.assertIs(streams[0], streams[1])

    def test_the_players_vibrato_is_the_vocabularys_word_on_its_own_stream(self):
        """Round 72: the vibrato a held note of the tune or the counter takes is the `vibrato` word's (its share by the
        note's length class, its depth, rate and onset), drawn on the performance's own stream, not the fixed rule;
        the message says so. Without the word, the old rule stands and the message says that instead."""
        import random
        from bitcomposer.translate import reading
        models = vocabularies.load(vocabularies.DEFAULT)
        self.assertIn("vibrato", models)
        seen_word, seen_notes = 0, 0
        for seed in range(1, 25):
            out = written.compose_written(seed=seed)
            plan, score, info = out["plan"], out["score"], out["info"]
            plan.log = []
            words = performance.vibrato_words(models, plan, random.Random(f"written:{seed}:performance:vibrato"))
            self.assertIsNotNone(words)
            if any(any(w["shares"]) for w in words.values() if w["depth"] > 0):
                seen_word += 1
            bent = [n for n in score.notes if _held_and_vibrato(n)[1]]             # the notes with vibrato (a held bend is the `bends` word's)
            seen_notes += len(bent)
            self.assertEqual(len(bent), info["vibrato"])
            if bent:
                self.assertIn("(the vocabulary's word)", score.message[4])
            first = whole.voice_map(plan, out["written"])
            voices = {v: role for role in performance.VIBRATO_PARTS if role in first
                      for v in range(first[role], first[role] + plan.voices.get(role, 1))}
            for n in bent:
                word = words[voices[n.voice]]
                self.assertTrue(word["shares"][reading.vibrato_class(n.end - n.start)], seed)
                held, swings = _held_and_vibrato(n)
                about = held[1] if held else n.pitch                # a bent note's vibrato is about the pitch it was bent to
                self.assertGreaterEqual(swings[0][0] - n.start, word["onset"] - 1e-6)
                swing = 2 ** (word["depth"] / 1200.0)
                for _, p in swings:                 # within the depth, to the half step the pitch register rounds by (a low
                    self.assertGreaterEqual(p, about / swing - 0.5 - 1e-6)     # note's step is cents wide: 4.3 at 405, round 174)
                    self.assertLessEqual(p, about * swing + 0.5 + 1e-6)
        self.assertGreater(seen_word, 0)
        self.assertGreater(seen_notes, 0)
        bare = {k: v for k, v in models.items() if k not in ("vibrato", "bends")}
        import unittest.mock as mock
        with mock.patch.object(vocabularies, "load", lambda name: bare):
            _, out = support.written_where(lambda o: any(n.bends for n in o["score"].notes), start=68554)   # a song with a held note to bend
        bent = [n for n in out["score"].notes if n.bends]                           # the old rule: every held note of the tune and the counter,
        self.assertGreater(len(bent), 0)                                             # as before this round (the count moves with the vocabulary:
        self.assertEqual(out["info"]["vibrato"], len(bent))                          # 18 on the 67-song fit, 46 on the 68-song one)
        first = whole.voice_map(out["plan"], out["written"])
        allowed = {v for role in performance.VIBRATO_PARTS if role in first for v in range(first[role], first[role] + out["plan"].voices.get(role, 1))}
        self.assertTrue(all(n.voice in allowed for n in bent))
        self.assertIn("(the player's rule, no vibrato word)", out["score"].message[4])

    def test_a_word_bends_its_share_of_the_notes_at_the_high_points_first(self):
        """The `bends` word's share is of all the part's notes (both voices, both passes: 22), bent among the eligible
        ones (long enough for the bend's time in and BEND_ROOM: 18): the high points first (A, then E, then F), the longer
        before the shorter, a passage the loop plays again bent alike. A bent note is keyed on the scale's note under its
        written pitch and reaches the written register at the word's time in; no note starts or ends otherwise."""
        import random
        score, plan, first, written = _bend_song()
        plain = [(n.voice, n.start, n.end, n.pitch) for n in score.notes]
        count = performance.bends(score, plan, first, {"melody": {"share": 0.2, "size": 2, "when": 0.1}}, random.Random(1), written)
        self.assertEqual(count, 4)                                                       # 0.2 of 22, rounded
        bent = {(n.voice, n.start): n for n in score.notes if n.bends}
        self.assertEqual(sorted(bent), [(0, 0.5), (0, 2.5), (0, 4.5), (0, 6.5)])       # A (1 s) and E (0.5 s), in each pass
        for (voice, start), n in bent.items():
            midi = 69 if start in (2.5, 6.5) else 64                                    # A keyed on G, E on D: a whole step under
            self.assertEqual(n.pitch, round(_register(midi) * 2 ** (-2 / 12)))
            self.assertEqual(n.bends, [(start + 0.1, _register(midi))])
        self.assertEqual([(n.voice, n.start, n.end) for n in score.notes], [p[:3] for p in plain])
        self.assertTrue(any("4 of the melody's 22 notes bent up and held (18 long enough), 4 of them high points" in line for line in plan.log), plan.log)
        # a third: the high points all (F too, a semitone under it to E), then one held note of the second voice
        score, plan, first, written = _bend_song()
        self.assertEqual(performance.bends(score, plan, first, {"melody": {"share": 0.3, "size": 2, "when": 0.1}}, random.Random(1), written), 7)
        f = [n for n in score.notes if n.voice == 0 and n.start in (1.25, 5.25)]
        self.assertTrue(all(n.bends == [(n.start + 0.1, _register(65))] and n.pitch == round(_register(65) * 2 ** (-1 / 12)) for n in f))
        self.assertEqual(sum(1 for n in score.notes if n.bends and n.voice == 1), 1)
        # all it can: the eligible notes, never a note too short to hold the bend (G at 3.25, 0.125 s), never over the share
        score, plan, first, written = _bend_song()
        self.assertEqual(performance.bends(score, plan, first, {"melody": {"share": 1.0, "size": 1, "when": 0.1}}, random.Random(1), written), 18)
        self.assertFalse(any(n.bends for n in score.notes if n.end - n.start < 0.1 + performance.BEND_ROOM))
        # a note with a bend already is not bent again (the share is still four notes: F, the next high point, takes its
        # place); nothing for a share of none or a part the word does not name
        score, plan, first, written = _bend_song()
        a = next(n for n in score.notes if n.start == 2.5)
        a.bends = [(2.6, a.pitch + 1)]
        performance.bends(score, plan, first, {"melody": {"share": 0.2, "size": 2, "when": 0.1}}, random.Random(1), written)
        self.assertEqual((a.pitch, a.bends), (_register(69), [(2.6, _register(69) + 1)]))
        self.assertEqual(sorted((n.voice, n.start) for n in score.notes if n.bends and n is not a), [(0, 0.5), (0, 1.25), (0, 4.5), (0, 6.5)])
        for words in ({"melody": {"share": 0.0, "size": 0, "when": 0.0}}, {"counter": {"share": 0.5, "size": 2, "when": 0.1}}):
            score, plan, first, written = _bend_song()
            self.assertEqual(performance.bends(score, plan, first, words, random.Random(1), written), 0)
            self.assertFalse(any(n.bends for n in score.notes))

    def test_the_scale_says_how_far_under_a_bent_note_is_keyed(self):
        """The scale's note under the written pitch, a semitone or two; the word's size first where both are on the scale
        (under a note off it), and alone where the pitch is not known, neither is on the scale or the word bends further."""
        self.assertEqual([performance.bend_from(m, 2, C_MAJOR) for m in (64, 65, 60, 71, 72)], [2, 1, 1, 2, 1])   # E from D, F from E, C from B, B from A
        self.assertEqual([performance.bend_from(m, 1, C_MAJOR) for m in (64, 69, 65)], [2, 2, 1])
        self.assertEqual((performance.bend_from(66, 2, C_MAJOR), performance.bend_from(66, 1, C_MAJOR)), (2, 1))   # F#: E and F both on it
        self.assertEqual((performance.bend_from(None, 1, C_MAJOR), performance.bend_from(64, 3, C_MAJOR), performance.bend_from(64, 2, set())), (1, 3, 2))

    def test_which_of_equal_notes_is_bent_is_the_seeds(self):
        """Among notes equal in height and length, a draw on the bends stream for each place in the form: one seed bends
        the same notes every time, other seeds others, and each place is bent alike in each pass."""
        import random
        chosen = {}
        for seed in range(1, 31):
            picks = []
            for _ in range(2):
                score, plan, first, written = _bend_song()
                performance.bends(score, plan, first, {"melody": {"share": 0.3, "size": 2, "when": 0.1}}, performance.bends_stream(seed), written)
                picks.append(tuple(sorted((n.voice, n.start) for n in score.notes if n.bends and n.voice == 1)))
            self.assertEqual(picks[0], picks[1], seed)                                  # the same seed, the same notes
            chosen[seed] = picks[0]
        self.assertEqual(set(chosen.values()), {((1, 0.0),), ((1, 2.0),)})              # the second voice's first note or its second
        score, plan, first, written = _bend_song()                                       # at 0.5 the four held notes of the second voice: a
        performance.bends(score, plan, first, {"melody": {"share": 0.5, "size": 2, "when": 0.1}}, random.Random(3), written)   # place in both passes
        self.assertEqual(sorted(n.start for n in score.notes if n.bends and n.voice == 1), [0.0, 2.0, 4.0, 6.0])

    def test_no_bends_without_the_word_or_for_the_bare_writer(self):
        """A vocabulary without the `bends` table bends no note (an import counted before the word was), and neither
        does the writer bare with it; the shipped vocabulary has the word; the bends stream is not the vibrato's."""
        import random
        from types import SimpleNamespace
        plan = SimpleNamespace(band=["melody"], log=[], token_song=None)
        self.assertIsNone(performance.bend_words(None, plan, random.Random(1)))
        self.assertIsNone(performance.bend_words({"vibrato": object()}, plan, random.Random(1)))
        self.assertIn("bends", vocabularies.load(vocabularies.DEFAULT))
        self.assertTrue(Performance.player().bends)
        self.assertFalse(Performance.none().bends)
        self.assertTrue(Performance.player().asking(False, False).bends)
        self.assertNotEqual(performance.bends_stream(5).random(), performance.vibrato_stream(5).random())
        for perf, models in ((Performance.none(), {"bends": _bent_table()}), (Performance.player(), {})):
            score, plan, first, written = _bend_song()
            pitches = [n.pitch for n in score.notes]
            done = performance.perform({"plan": plan, "score": score, "first": first, "written": written}, perf, models, 5)
            self.assertEqual(done["bends"], 0)
            self.assertEqual([n.pitch for n in score.notes], pitches)                   # no note keyed under its pitch
            self.assertFalse(any(p >= n.pitch * 2 ** (0.9 / 12) for n in score.notes for _, p in n.bends))   # nor bent up (the player's
            self.assertEqual(any(n.bends for n in score.notes), perf.vibrato)          # old vibrato rule, without the vibrato word, is all)

    def test_the_players_bends_are_the_words_and_move_no_other_note(self):
        """With the `bends` table in the vocabulary the player bends the tune's and the counter's notes by its word (the
        token song's own answer first, so a song written on a game song that bends no note bends none), says so in the
        message and the info, and changes nothing else against the same vocabulary without the table: every note starts
        and ends where it did, a bent note's bend reaches the register it was keyed on before, and every note not bent
        keeps the vibrato it had (the bends draw on their own stream, and a bent note draws for its vibrato as it would
        unbent). A bent note that takes vibrato takes it after the bend."""
        from unittest import mock
        models = vocabularies.load(vocabularies.DEFAULT)
        without = {k: v for k, v in models.items() if k != "bends"}
        step = 2 ** (0.9 / 12)
        total, with_vibrato, songs, none = 0, 0, 0, 0
        for seed in range(1, 41):
            after = written.compose_written(seed=seed)
            if not after["info"]["bends"]:
                none += 1
                self.assertFalse(any(_held_and_vibrato(n)[0] for n in after["score"].notes))
                continue
            songs += 1
            with mock.patch.object(vocabularies, "load", lambda name: without):
                before = written.compose_written(seed=seed)
            self.assertEqual(before["info"]["bends"], 0)
            self.assertEqual([(n.voice, n.start, n.end) for n in before["score"].notes], [(n.voice, n.start, n.end) for n in after["score"].notes])
            plan = after["plan"]
            first = whole.voice_map(plan, after["written"])
            voices = {v for role in performance.BEND_PARTS if role in first for v in range(first[role], first[role] + plan.voices.get(role, 1))}
            bent = 0
            for b, a in zip(before["score"].notes, after["score"].notes):
                if a.bends and a.bends[0][1] >= a.pitch * step:                          # bent up and held
                    bent += 1
                    self.assertIn(a.voice, voices)
                    self.assertEqual(a.bends[0][1], b.pitch)                             # to the written register,
                    self.assertTrue(0 < a.bends[0][0] - a.start <= 0.2 + 1e-9)          # early in the note (reading.BEND_SOON)
                    self.assertGreaterEqual(round(12 * math.log2(b.pitch / a.pitch)), 1)   # keyed under it
                    if len(a.bends) > 1:
                        with_vibrato += 1
                        self.assertGreater(a.bends[1][0], a.bends[0][0])
                        self.assertTrue(all(abs(1200 * math.log2(p / b.pitch)) <= 100.5 for _, p in a.bends[1:]))   # about the written pitch
                else:
                    self.assertEqual((a.pitch, a.bends), (b.pitch, b.bends))
            self.assertEqual(bent, after["info"]["bends"])
            total += bent
            self.assertIn(f"{bent} notes bent up and held (the vocabulary's word)", after["score"].message[4])
            self.assertTrue(any("bent up and held" in line for line in plan.log))
            if songs == 4:
                break
        self.assertGreater(total, 0)
        self.assertGreater(none, 0)                                                      # most of FFVI's tunes bend no note

    def test_a_bent_note_takes_its_vibrato_after_the_bend(self):
        """The vibrato about the written pitch from a row after the bend at the earliest (or the word's onset, the later),
        the bend kept first; a note with other bends than one held bend is left as it is."""
        import random
        from types import SimpleNamespace
        from bitcomposer.spc.notes import Note
        plan = SimpleNamespace(voices={"melody": 1}, log=[])
        target = _register(64)
        bent = Note(0, 0.0, 1, round(target * 2 ** (-2 / 12)), (64, 64), (0, 0), 127, False, False, end=1.0, bends=[(0.1, target)])
        other = Note(0, 2.0, 1, target, (64, 64), (0, 0), 127, False, False, end=3.0, bends=[(2.1, target + 5), (2.2, target)])
        self.assertEqual(performance.vibrato(SimpleNamespace(notes=[bent, other]), plan, {"melody": 0}), 1)   # the old rule: every held note
        self.assertEqual(bent.bends[0], (0.1, target))
        self.assertAlmostEqual(bent.bends[1][0], performance.VIBRATO_DELAY)             # 0.12 s in: later than a row after the bend
        swing = 2 ** (performance.VIBRATO_DEPTH / 1200)
        self.assertTrue(all(target / swing - 0.5 <= p <= target * swing + 0.5 for _, p in bent.bends[1:]))
        self.assertEqual(other.bends, [(2.1, target + 5), (2.2, target)])
        word = {"melody": {"shares": [1.0, 1.0, 1.0, 1.0], "depth": 30.0, "rate": 6.0, "onset": 0.0}}
        bent.bends = [(0.1, target)]
        performance.vibrato(SimpleNamespace(notes=[bent]), plan, {"melody": 0}, word, random.Random(1))
        self.assertAlmostEqual(bent.bends[1][0], 0.1 + performance.VIBRATO_STEP)        # an onset of 0: a row after the bend

    def test_the_vibrato_takes_every_voice_of_the_two_parts_from_three_tenths_of_a_second(self):
        """Every voice the plan gives the tune and the counter (a tune's second voice too) and no other part's; a note
        of 0.32 s is held (VIBRATO_HOLD 0.3 s, where it was 0.35), one of 0.29 s is not."""
        from types import SimpleNamespace
        from bitcomposer.spc.notes import Note
        plan = SimpleNamespace(voices={"melody": 2, "counter": 1, "bass": 1}, log=[])
        first = {"bass": 0, "melody": 1, "counter": 3}
        notes = [Note(v, 0.0, 1, 0x1000, (64, 64), (0, 0), 127, False, False, end=length) for v in range(4) for length in (0.32,)] + \
                [Note(v, 1.0, 1, 0x1000, (64, 64), (0, 0), 127, False, False, end=1.29) for v in range(4)]
        self.assertEqual(performance.vibrato(SimpleNamespace(notes=notes), plan, first), 3)
        self.assertEqual(sorted(n.voice for n in notes if n.bends), [1, 2, 3])          # the tune's two voices and the counter's

    def test_echo_off_on_the_command_line_holds_for_a_written_song(self):
        with tempfile.TemporaryDirectory() as d:
            args = build_parser().parse_args(["-s", "7", "-d", d, "--echo", "off"])
            _path, info = compose_from_args(args)
            self.assertIsNone(info["echo"])
            args = build_parser().parse_args(["-s", "7", "-d", d, "--prefix", "b "])
            _path, info = compose_from_args(args)
            self.assertIsNotNone(info["echo"])

    def test_the_bare_song_and_the_performed_song_share_their_notes(self):
        """The performance adds to a song and asks the writer for things; where it asks for nothing (the switches off,
        the same bounds), the notes are the writer's with bends on top: the tune is the tune."""
        bare = written.compose_written(seed=11, performance=Performance.none())
        plain = Performance("plain", themed=False, band_returns=False, min_bars=written.MIN_BARS, max_bars=written.MAX_BARS,
                            loops=1, tail_bars=written.TAIL_BARS, fade=written.FADE, echo="song", vibrato=True)
        done = written.compose_written(seed=11, performance=plain)
        strip = lambda score: [(n.voice, round(n.start, 6), n.pitch, None if n.end is None else round(n.end, 6)) for n in score.notes]  # noqa: E731
        self.assertEqual(strip(bare["score"]), strip(done["score"]))

    def test_the_command_line_switches_and_bare(self):
        with tempfile.TemporaryDirectory() as d:
            for argv, want in ((["-s", "7"], ("player", True, True)),
                               (["-s", "7", "--no-carry-theme"], ("player", False, True)),
                               (["-s", "7", "--no-band-returns"], ("player", True, False)),
                               (["-s", "7", "--bare"], ("bare", False, False)),
                               (["-s", "7", "--bare", "--carry-theme"], ("bare", True, False))):
                args = build_parser().parse_args(argv + ["-d", d, "--prefix", "case" + str(len(argv)) + " "])
                _path, info = compose_from_args(args)
                self.assertEqual((info["performance"], info["carry_theme"], info["band_returns"]), want, argv)


if __name__ == "__main__":
    unittest.main()
