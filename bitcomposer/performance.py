"""The product's performance of a written song: what the player asks the writer
for and how it presents what comes back. Kept out of `translate/` on purpose.

The writer (`translate.whole`) is tuned against the games and measured by the
tools (`tools/whole.py`, the copy check, the Song Checks); nothing here may
move it. A `Performance` is the one place the default player's choices live:

- what it asks for: a theme that comes back and the band with it, a least
  form length, how many times the loop plays, the tail and the fade;
- the echo: the vocabulary's `echo` word (round 70: the game's volume, delay,
  feedback and the parts that send), drawn on the performance's own stream
  by the writer's own draw (`whole.render.echo_word`, so the two paths cannot
  drift), the sound set's habits where a vocabulary has no such word (an
  import counted before round 70);
- vibrato on held notes of the tune and the counter, as a performance of the
  score after it is written: a bend a row, the figures and the tune untouched;
- before it, the vocabulary's `bends` word: some of the tune's and the
  counter's notes keyed on a scale step under their written pitch and bent up
  to it, the pitch that holds the written one.

`Performance.none()` is the writer bare, exactly what `compose_written` did
before this module: the tools' way. `Performance.player()` is the default
player's. A test holds the bare path byte for byte to `whole.compose`, and
another that `translate/` never imports this module.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass

ECHO_HABIT = "habit"                  # whole.compose's default (the tools' way): the vocabulary's echo word where it has one, else the sound set's habits

# The player's old vibrato rule, the fallback where a vocabulary has no `vibrato` word (an import counted before round 72)
VIBRATO_HOLD = 0.3                    # seconds a note must sound to take vibrato: reading.VIBRATO_HOLD, where the word's first length class
                                      # starts (0.35 until the held bends were read: a fast song's tune had almost no note that long)
VIBRATO_DELAY = 0.12                  # seconds into the note before it starts
VIBRATO_RISE = 0.25                   # seconds it takes to reach its depth
VIBRATO_DEPTH = 10.0                  # cents either side (the module slides in 1/64 of a semitone, 1.6 cents)
VIBRATO_RATE = 5.5                    # Hz
VIBRATO_STEP = 0.01                   # seconds between bends: the module's row (100 a second)
VIBRATO_PARTS = ("melody", "counter")
BEND_PARTS = VIBRATO_PARTS            # the parts whose notes the `bends` word bends (rhythm.BEND_PARTS, the parts it is counted for)
BEND_ROOM = 0.06                      # seconds a bent note must still sound after its bend lands: a shorter note is never bent


@dataclass(frozen=True)
class Performance:
    name: str
    themed: bool                      # the tune's phrases drawn again until its theme comes back
    band_returns: bool                # and the chords, the bass or the accompaniment come back with it
    min_bars: int | None              # a form shorter is drawn again
    max_bars: int | None              # and longer
    loops: int                        # how many times the loop plays in all
    tail_bars: int                    # the loop's first bars once more after the form, fading
    fade: float                       # seconds
    echo: str                         # ECHO_HABIT (the writer's own draw), "song" (the player's policy) or "off"
    vibrato: bool
    bends: bool = False               # the `bends` word's notes bent up and held (a performance made before the word bends none)

    @classmethod
    def player(cls) -> "Performance":
        """The default player's: a theme that returns with the band, at least sixteen bars, the loop twice, the
        echo by the song, notes bent up and held by the vocabulary's word, vibrato on held notes."""
        return cls("player", themed=True, band_returns=True, min_bars=16, max_bars=48, loops=2, tail_bars=4, fade=3.0,
                   echo="song", vibrato=True, bends=True)

    @classmethod
    def none(cls) -> "Performance":
        """The writer bare, as the tools and the Song Checks have it: nothing asked for, nothing added."""
        return cls("bare", themed=False, band_returns=False, min_bars=12, max_bars=48, loops=1, tail_bars=4, fade=3.0,
                   echo=ECHO_HABIT, vibrato=False, bends=False)

    def asking(self, carry_theme: bool | None, band_returns: bool | None) -> "Performance":
        """This performance with the two switches as the caller set them (None: as the performance has them)."""
        if carry_theme is None and band_returns is None:
            return self
        return Performance(self.name, self.themed if carry_theme is None else bool(carry_theme),
                           self.band_returns if band_returns is None else bool(band_returns), self.min_bars, self.max_bars,
                           self.loops, self.tail_bars, self.fade, self.echo, self.vibrato, self.bends)


def echo_stream(seed: int) -> random.Random:
    """The performance's own stream for the echo: apart from the writer's (`whole:SEED:echo`), so the player's draw
    moves nothing of the writing."""
    return random.Random(f"written:{seed}:performance:echo")


def echo_for(plan, seed: int, models: dict | None = None, habits: dict | None = None) -> dict | None:
    """The player's echo for a written song, in the shape `whole.score_of` takes ({"delay", "seconds", "wet",
    "feedback", and the word's "sends" and "dry"}), or None for a dry song: the vocabulary's `echo` word, drawn on the
    performance's own stream by the writer's own draw (`render.echo_word`: the game's echo volume of full, its delay
    in ms, its feedback and the parts that send, one unit a song; round 70), so the player plays the echo the game
    played. Until round 72 the player had drawn its own rule here (a delay by tempo and density, a wetness name over
    `score.ECHO_WET` 0.4): 0.24 to 0.6 of full against FFVI's 0.20 in every song. Where a vocabulary has no `echo`
    word (an import counted before round 70), the sound set's habits stand, as they do for the writer bare
    (`render.echo_of`, Classic's way), on the same stream; `describe` says which."""
    from .translate.whole import render as render_mod
    rng = echo_stream(seed)
    if (models or {}).get("echo"):
        echo = render_mod.echo_word(models, plan, rng)
        if echo is not None:
            echo["from"] = "word"
        return echo
    echo = render_mod.echo_of(habits or {}, plan.bpm, rng)
    if echo is not None:
        echo["from"] = "habit"
        plan.log.append(f"performance: echo {echo['delay']} ({echo['seconds'] * 1000:.0f} ms) at {echo['wet']:.2f} of full, "
                        f"feedback {echo['feedback']:.2f}: the sound set's habit, the vocabulary having no echo word")
    else:
        plan.log.append("performance: no echo (the sound set's habit, the vocabulary having no echo word)")
    return echo


def bends_stream(seed: int) -> random.Random:
    """The performance's own stream for the held bends: the words a part, then the order among equal notes. Apart from
    the vibrato's, so a vocabulary without the word draws the vibrato it drew before."""
    return random.Random(f"written:{seed}:performance:bends")


def bend_words(models: dict | None, plan, rng: random.Random) -> dict | None:
    """The `bends` word drawn for each of BEND_PARTS in the band (rhythm.bend_units: the share of a part's notes the
    game bends up and holds, the usual size in semitones and the usual time in, one unit a song a part), drawn as the
    vibrato's is: the token song's own answer first (rhythm.OWN), the pooled table where it has none. {role: {"share",
    "size", "when"}}, or None where the vocabulary has no such word (no note is bent: an import counted before it, and
    the shipped vocabulary until it is counted again). Upward bends only: the word counts no bend down."""
    from .translate import rhythm
    from .translate.whole.plan import _draw
    if not (models or {}).get("bends"):
        return None
    out = {}
    for role in BEND_PARTS:
        if role not in plan.band:
            continue
        outcome = _draw(models, "bends", (role,), rng, plan.log, own=getattr(plan, "token_song", None))
        word = rhythm.bend_word(outcome)
        if word is None:
            continue
        out[role] = word
        plan.log.append(f"performance: the {role}'s held bends (bends): {word['share']:.2f} of its notes bent up "
                        f"{word['size']} semitone{'s' if word['size'] != 1 else ''} and held, {word['when'] * 1000:.0f} ms in")
    return out


def _form_place(plan, seconds: float) -> float:
    """Where in the written form a score's time falls, in beats: a note of the loop played again or of the tail is at its
    place in the form's first pass, so a passage bent once is bent alike each time the loop plays it (render.score_of
    lays the passes out this way: the form once, the loop from plan.loop_bar again, the tail the loop's first bars)."""
    import importlib
    plan_mod = importlib.import_module("bitcomposer.translate.whole.plan")   # the module: the package's `plan` is the function
    x = seconds * plan.bpm / 60.0
    form_beats = plan.bars * plan_mod.METER
    loop_start = plan.loop_bar * plan_mod.METER
    loop_beats = form_beats - loop_start
    if x >= form_beats - 1e-6 and loop_beats > 0:
        x = loop_start + round(x - form_beats, 6) % loop_beats
    return round(x, 4)


def _written_pitches(plan, first: dict, written: dict | None) -> dict:
    """Each written note of BEND_PARTS by its score voice and place in the form: {(voice, beats): midi}; empty without the
    written parts. The score's pitch is a register on the note's own sample (and capped at its ceiling), so the tune's
    shape and its notes against the scale are read from what was written."""
    out = {}
    for role in BEND_PARTS:
        if role not in first or not written or role not in written:
            continue
        for note in written[role].notes:
            out[(first[role] + note[3], round(note[0], 4))] = float(note[2])
    return out


def bend_from(midi: float | None, size: int, scale: set) -> int:
    """How many semitones under its written pitch a bent note is keyed on: the song's scale's note under it, one or two
    semitones (the word's size first where both are on the scale, as under a note off the scale); the word's size where
    the written pitch is not known, where neither is on the scale, or where the word bends further than a step."""
    if midi is None or not scale or size > 2:
        return size
    for k in (size, 3 - size):
        if (round(midi) - k) % 12 in scale:
            return k
    return size


def bends(score, plan, first: dict, words: dict, rng: random.Random, written: dict | None = None) -> int:
    """Notes of the tune and the counter bent up and held, by the `bends` word (bend_words): a part's word bends its share
    of the part's notes (every voice of the part, every pass of the loop; the share is of all the part's notes, as the
    reading counts it, so a song bends as many of its notes as the game bends of its own), chosen among its eligible
    notes, never more than there are: a note is eligible when it sounds the word's time in and BEND_ROOM more and has
    no bend yet. The order the game's bends show (Spark Mandrill's and the census's bent-up notes are local high points
    2 to 3 times as often as plain notes, and longer): a note higher than the notes before and after it in its voice
    first, then the longer, then by a draw on `rng` a place in the form, so a passage the loop plays again is bent
    alike. A bent note is keyed on under its written pitch (bend_from: the scale's note under it, else the word's
    size) and reaches its written pitch at the word's time in, a bend (time, register) the module plays as a slide: the
    pitch that is heard held is the written one, and no note starts, ends or changes its written pitch. Returns how
    many notes were bent."""
    from .translate import harmony
    scale = {(plan.tonic + i) % 12 for i in harmony.MODES["major" if plan.mode == "major" else "natural_minor"]}
    pitch_of = _written_pitches(plan, first, written)
    count = 0
    for role in BEND_PARTS:
        word = words.get(role)
        if role not in first or word is None or word["share"] <= 0 or word["size"] < 1:
            continue
        by_voice = {}
        for n in score.notes:
            if first[role] <= n.voice < first[role] + plan.voices.get(role, 1) and n.end is not None and not n.noise and n.pitch > 0:
                by_voice.setdefault(n.voice, []).append(n)
        notes, eligible = 0, []
        for v in sorted(by_voice):
            ns = sorted(by_voice[v], key=lambda n: n.start)
            notes += len(ns)
            places = [_form_place(plan, n.start) for n in ns]
            midis = [pitch_of.get((v, p)) for n, p in zip(ns, places)]
            heights = midis if None not in midis else [12.0 * math.log2(n.pitch) for n in ns]   # the registers where one is not known
            for i, n in enumerate(ns):
                if n.bends or n.end - n.start < word["when"] + BEND_ROOM:
                    continue
                peak = 0 < i < len(ns) - 1 and heights[i] > heights[i - 1] and heights[i] > heights[i + 1]
                eligible.append((n, midis[i], peak, (v, places[i])))
        want = min(len(eligible), int(math.floor(word["share"] * notes + 0.5)))
        if want <= 0:
            continue
        ties = {key: rng.random() for key in sorted({e[3] for e in eligible})}
        eligible.sort(key=lambda e: (not e[2], -round(e[0].end - e[0].start, 3), ties[e[3]], e[0].start, e[0].voice))
        for n, midi, _, _ in eligible[:want]:
            k = bend_from(midi, word["size"], scale)
            target = n.pitch
            n.pitch = max(1, round(target * 2 ** (-k / 12.0)))
            n.bends = [(n.start + word["when"], target)]
        count += want
        plan.log.append(f"performance: {want} of the {role}'s {notes} notes bent up and held ({len(eligible)} long enough), "
                        f"{sum(1 for e in eligible[:want] if e[2])} of them high points")
    return count


def vibrato_stream(seed: int) -> random.Random:
    """The performance's own stream for the vibrato: the words a part, then each held note's draw."""
    return random.Random(f"written:{seed}:performance:vibrato")


def vibrato_words(models: dict | None, plan, rng: random.Random) -> dict | None:
    """The `vibrato` word drawn for each of VIBRATO_PARTS in the band (round 72: a part's share of held notes carrying
    vibrato in each length class, its depth in cents, its rate in Hz, its onset in seconds; one unit a song a part,
    counted from the game's pitch writes while a note sounds): {role: {"shares", "depth", "rate", "onset"}}, or None
    where the vocabulary has no such word (the old rule then stands)."""
    from .translate import rhythm
    from .translate.whole.plan import _draw
    if not (models or {}).get("vibrato"):
        return None
    out = {}
    for role in VIBRATO_PARTS:
        if role not in plan.band:
            continue
        outcome = _draw(models, "vibrato", (role,), rng, plan.log, own=getattr(plan, "token_song", None))   # its token song's own (round 174)
        word = rhythm.vibrato_word(outcome)
        if word is None:
            continue
        out[role] = word
        shares = "/".join("-" if s is None else f"{s:.1f}" for s in word["shares"])
        plan.log.append(f"performance: the {role}'s vibrato (vibrato): shares {shares} of its held notes by length class, "
                        f"{word['depth']:.0f} cents at {word['rate']:.1f} Hz from {word['onset']:.1f} s in")
    return out


def vibrato(score, plan, first: dict, words: dict | None = None, rng: random.Random | None = None) -> int:
    """Vibrato on the held notes of the tune and the counter, as bends a row (the module slides the pitch a row at a
    time; 1/64 of a semitone a step). With `words` (vibrato_words), a held note takes it with the word's share for its
    length class (drawn on `rng`), at the word's depth and rate from the word's onset, rising over one cycle (FFVI's
    first swing is 0.41 of its depth at the median, round 72's measure); without, the old rule: every held note, after VIBRATO_DELAY, a sine of
    VIBRATO_RATE rising to VIBRATO_DEPTH cents over VIBRATO_RISE. A performance of the written score, never of the
    writing: no note moves, starts or ends differently. Returns how many notes took it.

    A held note is one of VIBRATO_HOLD (0.3 s) or more, on every voice of the two parts (the line and the voices beside
    it, `first` to the part's allotted voices). Until the held bends were read it was 0.35 s, and at 170 beats a minute
    a beat is 0.35 s: a fast song's written tune had almost no note that long (one note in a whole written song), where
    Mega Man X's leads waver on 0.77 of their notes of 0.3 s or more (the bend census's looser test: four pitch moves
    under a semitone and a half turning twice; note_vibrato finds it on 6 of the 99 such notes of Spark Mandrill's tune
    voice and 30 of 81 of its second lead, so that song's own word still gives its 0.3 to 0.5 s notes none). The word's
    length classes start at the same
    0.3 s (reading.VIBRATO_CLASSES), so a word counted before (its first class from 0.35 s) gives a note of 0.3 to 0.35 s
    its first class's share.

    The bends come first (perform): a note bent and held (bends: one bend, to its written pitch) takes its vibrato after
    the bend has landed, a row after it at the earliest, about the written pitch, and keeps its bend; a note with any
    other bends is left as it is. A bent note draws for its vibrato as it would unbent, so the bends move no other
    note's vibrato."""
    from .translate.reading import vibrato_class
    voices = {}
    for role in VIBRATO_PARTS:
        if role in first:
            for v in range(first[role], first[role] + plan.voices.get(role, 1)):
                voices[v] = role
    count = 0
    for n in score.notes:
        if n.voice not in voices or n.end is None or n.noise or len(n.bends) > 1 or n.end - n.start < VIBRATO_HOLD:
            continue
        held = n.bends[0] if n.bends else None      # a bend that holds (bends): the vibrato comes after it, about its pitch
        if words is not None:
            word = words.get(voices[n.voice])
            if word is None:
                continue
            share = word["shares"][vibrato_class(n.end - n.start)]
            if not share or rng.random() >= share:
                continue
            depth, rate, delay = word["depth"], word["rate"], word["onset"]
            if depth <= 0 or rate <= 0:
                continue
            rise_s = 1.0 / rate
        else:
            depth, rate, delay, rise_s = VIBRATO_DEPTH, VIBRATO_RATE, VIBRATO_DELAY, VIBRATO_RISE
        base, bends = n.pitch, []
        if held is not None:
            base, delay, bends = held[1], max(delay, held[0] - n.start + VIBRATO_STEP), [held]
        t = delay
        while n.start + t < n.end - VIBRATO_STEP:
            rise = min(1.0, (t - delay) / rise_s) if rise_s > 0 else 1.0
            cents = depth * rise * math.sin(2 * math.pi * rate * (t - delay))
            bends.append((n.start + t, max(1, round(base * 2 ** (cents / 1200.0)))))
            t += VIBRATO_STEP
        if len(bends) > (held is not None):
            n.bends = bends
            count += 1
    if count:
        plan.log.append(f"performance: vibrato on {count} held notes of the tune and the counter"
                        + (" (the vocabulary's word)" if words is not None else " (the player's rule, the vocabulary having no vibrato word)"))
    return count


def perform(out: dict, performance: Performance, models: dict | None = None, seed: int | None = None) -> dict:
    """What the performance adds to a written song after the writing: first the notes bent up and held, by the
    vocabulary's `bends` word where it has one (on their own stream; none without the word, so such a vocabulary writes
    what it wrote before), then the vibrato, by the vocabulary's word where it has one (drawn on the performance's own
    stream; `models` and `seed` given), the old rule where not; a bent note takes its vibrato after its bend. Returns
    what it did, for the song's message and its info: {"vibrato": notes, "vibrato_from": "word" | "rule" | None,
    "bends": notes}."""
    done = {"vibrato": 0, "vibrato_from": None, "bends": 0}
    if performance.bends and seed is not None:
        stream = bends_stream(seed)
        words = bend_words(models, out["plan"], stream)
        if words:
            done["bends"] = bends(out["score"], out["plan"], out["first"], words, stream, out.get("written"))
    if performance.vibrato:
        stream = vibrato_stream(seed) if seed is not None else None   # one stream for both (round 184): the notes' draws had started
        words = vibrato_words(models, out["plan"], stream) if seed is not None else None   # it again, on the numbers the words took
        done["vibrato_from"] = "word" if words is not None else "rule"
        done["vibrato"] = vibrato(out["score"], out["plan"], out["first"], words, stream)
    return done


def describe(performance: Performance, echo: dict | None, done: dict) -> str:
    """One line for the song's message: what the performance asked for and added."""
    if performance.name == "bare":
        return "performance: none (the writer bare, as the Song Checks have it)"
    parts = []
    if performance.themed:
        parts.append("the theme returns" + (" with the band" if performance.band_returns else ""))
    if echo:
        parts.append(f"echo {echo['delay']} at {echo['wet']:.2f} of full"
                     + (" (the vocabulary's word)" if echo.get("from") == "word" else " (the sound set's habit)" if echo.get("from") == "habit" else ""))
    else:
        parts.append("no echo")
    if done.get("bends"):
        parts.append(f"{done['bends']} notes bent up and held (the vocabulary's word)")
    if done.get("vibrato"):
        parts.append(f"vibrato on {done['vibrato']} held notes"
                     + (" (the vocabulary's word)" if done.get("vibrato_from") == "word" else " (the player's rule, no vibrato word)" if done.get("vibrato_from") == "rule" else ""))
    elif performance.vibrato and done.get("vibrato_from") == "word":
        parts.append("no vibrato (the vocabulary's word)")
    parts.append(f"the loop {'twice' if performance.loops == 2 else str(performance.loops) + ' times'}")
    return "performance: " + ", ".join(parts)
