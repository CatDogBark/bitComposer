"""The chord parts written (a section of writer; the account of how a
backing part is written is parts.py's).

upper writes an upper part (the harmony, the accompaniment, the arp)
under the song's chords: its rhythm from the part's bar table, its chord
tones a span from the voicings, laid onto the part's voices lowest
first.

Its helpers: a voicing's tones as notes and whether a voicing may be
written (stack, voiced); a note moved by octaves into a voice's register
(in_register); the pitch classes a line sounds at a time, and a note kept
off a semitone from the tune (sounding_pcs, unclashed); a line's tones on
and off the chord by its token song's tone figures (tone_figure_for,
tone_degree_for, off_tone).
"""
from __future__ import annotations
import math
import random
from collections import Counter
from fractions import Fraction

from .. import harmony, rhythm, roles as R, tables
from ..vocab import FIT, tone_of

from . import figures as figures_mod, tune as tune_mod, parts as parts_mod   # noqa: E402  the package's other sections


# --- the upper parts: harmony, accompaniment and arp under the song's own chords (phase 4) ---

UPPER_LOW = 0.1                       # a voice's register: from this quantile of its own notes
UPPER_HIGH = 0.9                      # to this one; a written note is moved by octaves to sit inside it
TONE_MARKS = {"sus": "s"}             # the voicing table's marks as tone() reads them


def stack(marks: list, root: int, shape: str, scale: set, low: int, previous: float | None) -> list[int]:
    """A voicing's tones as midi notes, lowest first: the first mark placed in
    the register nearest the note before, each next the nearest above (a
    close stack; the spread between parts is their voices' own registers)."""
    if not marks:
        return []
    pcs = [parts_mod.tone(root, shape, TONE_MARKS.get(m, m), scale) for m in marks]
    out = [parts_mod.place(pcs[0], low, previous)]
    for pc in pcs[1:]:
        out.append(out[-1] + ((pc - out[-1]) % 12 or 12))
    return out


def in_register(midi: int, register: tuple) -> int:
    """The note moved by octaves into the voice's register (low, high); where the register is under an
    octave and no octave fits, the one just under its ceiling."""
    low, high = register
    while midi > high:
        midi -= 12
    while midi < low:
        midi += 12
    while midi > high:
        midi -= 12
    return midi


UPPER_LOCK = {R.HARMONY: 0.0, R.ACCOMP: 2 / 3, R.ARP: 2 / 3}   # the share of the band's shared hits an upper part strikes (a pad holds through)


MOTION_STEP = {"block": 0, "mixed": 0.5, "arpeggiated": 1}   # how far along the stack a voice moves a strike
CHORD_MARKS = {"R", "3", "5", "7", "sus"}   # a written voicing holds one of these at least, and only these are realized: the
                                      # table's "+" is mostly the chord reader's noise (Terra's own accompaniment plays 4 % other)
CLASH = (1, 11)                       # semitones (mod 12) a written tone may not sit from a note the tune sounds at the same time


RICH_TONES = {"thin": 1, "full": 2, "rich": 3}   # chord tones a written voicing holds at least, by the richness habit
PEDAL_VOICE = 2                       # semitones: a voice whose own register is this narrow or narrower is a pedal and keeps its note
TONE_FLOOR = 3                        # a tone figure's draw never backs off below (part, tier, onsets): the figure is read onset by onset (round 96)
DEGREE_FLOOR = 2                      # a tone degree's draw never backs off below (part, shape): the chord decides which degrees are off it
TONE_SONGS = 2                        # a finer level of either is used only with this many songs behind it (plan.PLAN_SONGS)


def voiced(outcome: str, tones: int = 1) -> bool:
    """Whether a voicing from the table may be written: it holds `tones` chord
    tones at least (the table's "+" counts for nothing: it is mostly the chord
    reader's noise, and realized it was a ninth in every strum)."""
    return len(set(outcome.split()) & CHORD_MARKS) >= tones


def sounding_pcs(line: list, at: float) -> set:
    """The pitch classes a line (start, length, midi, ...) sounds at a time."""
    out = set()
    for n in line:
        length = n[1] if not math.isnan(n[1]) else 0.25
        if n[0] - rhythm.NEAR <= at < n[0] + length - rhythm.NEAR and not math.isnan(n[2]):
            out.add(round(n[2]) % 12)
    return out


def unclashed(midi: int, options: list, tune: set) -> int:
    """The note, or where it sits a semitone from the tune, the nearest of the voicing's other tones that does not."""
    if not tune or not any((midi - pc) % 12 in CLASH for pc in tune):
        return midi
    clear = [m for m in options if not any((m - pc) % 12 in CLASH for pc in tune)]
    return min(clear, key=lambda m: (abs(m - midi), m)) if clear else midi


def tone_figure_for(models: dict, role: str, tier: str | None, pattern: str, rng: random.Random) -> list | None:
    """The bar's tone figure (rhythm.tone_figure_units: a letter an onset, CHORD_TONE or OFF_TONE) drawn under the line's
    bar for the part under the song's tier (rhythm.tone_tier_units; "?" without one), read around the line's onsets where
    the drawn figure's count differs (as a mask is); None without the word or for a resting bar (round 96)."""
    t = models.get("tone_figures")
    if t is None or pattern in (figures_mod.REST, ""):
        return None
    t = t.table if hasattr(t, "table") else t
    n = len(pattern.split())
    drawn = t.draw((role, tier or "?", str(n), pattern), rng, floored=False, floor_k=TONE_FLOOR, min_songs=TONE_SONGS).split()
    return [drawn[i % len(drawn)] for i in range(n)] if drawn else None


def tone_degree_for(models: dict, role: str, shape: str, previous: str, rng: random.Random) -> int | None:
    """The degree (semitones over the chord's root) a line's off-chord onset takes (rhythm.tone_degree_units), drawn by the
    part, the chord's shape and the bar's previous off-chord degree (rhythm.START at the first); None without the word
    (round 96)."""
    t = models.get("tone_degrees")
    if t is None:
        return None
    t = t.table if hasattr(t, "table") else t
    try:
        return int(t.draw((role, shape or "major", previous), rng, floored=False, floor_k=DEGREE_FLOOR, min_songs=TONE_SONGS))
    except ValueError:
        return None


def off_tone(midi: int, root: int, degree: int) -> int:
    """The note `degree` semitones over the chord's root nearest the voicing tone it replaces (the lower at a tie)."""
    pc = (root + degree) % 12
    d = (pc - int(round(midi))) % 12
    up, down = int(round(midi)) + d, int(round(midi)) + d - 12
    return down if abs(down - midi) <= abs(up - midi) else up


def upper(song: rhythm.Song, role: str, voices: list, registers: dict, models: dict, rng: random.Random,
          habit: str, richness: str, sounds: float, key: tuple | None = None, hold=(), lock=None,
          motion: str = "block", energy: list | None = None, pedals: dict | None = None,
          plays: list | None = None, figures: list | None = None, shared: dict | None = None,
          tone_index: int = 0, kind: str | None = None, bounds_at=None, clash_rates: dict | None = None,
          tone_rng: random.Random | None = None, log: list | None = None, tone_tier: str | None = None, habit_at=None,
          envelope_at=None, tone_profile: dict | None = None, first_beat: float | None = None) -> tuple[list, list, list]:
    """An upper part written for the song under its own chords (the module):
    the rhythm from the part's bar table (free of the song's own part), the
    chord tones a span from the voicings mixture, the spread from the widths
    mixture, laid onto the part's voices (lowest first; a lone arp voice
    cycles the tones). `voices`: the part's voices low to high; `registers`:
    voice -> its register (low, high); `pedals`: voice -> the note a pedal
    voice (a register PEDAL_VOICE semitones or narrower) holds; `models`:
    rhythm and voicings (Caches); `figures`: the bars given (a second line's,
    drawn under the line's own bars from the second_figures table) instead
    of drawn here; `shared`: the part's voicing at each (bar, position),
    filled by the line's call (tone_index 0) and read by a voice beside it
    (tone_index 1, 2...); `kind`: that voice's relation to the line (apart,
    alternating): with the voice_intervals and voice_moves tables it takes
    its interval to the line's note where they strike together and its own
    move where it strikes alone, drawn (the line's notes are in `shared`
    under ("line", (bar, position))); without them, the tone that many
    steps up the line's voicing. `bounds_at`: bar -> the line voice's
    register there, where the token song's line changes instrument by
    stretch (round 92); `registers` else. `clash_rates`: the clashes word's
    draw for the part ({"strong": share, "weak": share}): a tone a semitone
    from a part written before this one (rhythm.clash_under: the bass, the
    chord parts before it) while the part is over its share for the beat
    gives way to the nearest tone of the voicing clear of them (round 94).
    `tone_rng`: the stream the line's tone figures and degrees are drawn on
    (round 96: with the tone_figures word the line leaves the chord where
    its bar's figure says, drawn under the song's `tone_tier` (the
    tone_tiers word's draw for the part: how much of the line leaves the
    chord over the song), each such onset at a tone_degrees draw chained on
    the bar's previous one, the degree nearest the voicing tone it
    replaces; an own stream, so every other draw stands; `rng` without
    one). `tone_profile`: the token song's chord-tone profile for the line
    (round 111): a chord-tone onset of the line whose class runs over its
    share takes the chord's tone most under its share instead
    (parts.profile_tone). `first_beat` (round 135): the share of its bars
    the token song's part strikes on the first beat; a new bar of the line
    is asked it while the written share runs under (parts._free_figures,
    as the bass since round 133). `log`: lines on what the words did,
    appended.
    Returns the notes [(start, end in beats, midi, voice)], the figures and
    the voicings drawn a bar."""
    lock = lock or {}
    bars = [(a, b, struck) for _, a, b, struck in rhythm.all_bars_of(song, role)]
    own = parts_mod.plays_as_own(plays, bars) if plays is not None else [rhythm.pattern(p for p, _ in struck) if struck else figures_mod.REST for _, _, struck in bars]
    if figures is None:
        figures = parts_mod._free_figures(song, role, models["rhythm"], figures_mod.FreeManner(models["rhythm"].table.vocabulary, division=song.division), own, bars,
                                habit, rng, hold, lock, envelope_of=figures_mod.free_envelope(habit), lock_share=UPPER_LOCK.get(role, 1.0), energy=energy,
                                habit_at=habit_at, envelope_at=envelope_at, log=log,   # the habit and the envelope a bar: the density tier by the section (round 101)
                                first_beat=first_beat)
        if first_beat is not None and log is not None:      # the line's first beats against its token song's part's (round 135)
            struck = [f for f in figures if f != figures_mod.REST]
            log.append(f"on a bar's first beat as often as the balance's song's {first_beat:.2f} (round 135): "
                       f"{sum(1 for f in struck if figures_mod.on_first_beat(f))} of {len(struck)} bars")
    else:
        figures = [f if o != figures_mod.REST else figures_mod.REST for f, o in zip(figures, own)]
    step = MOTION_STEP.get(motion, 0)
    pedals = pedals or {}
    walked = 0.0                                            # how far along the stack the voices have moved (motion)
    tune_line = sorted(song.notes.get(R.MELODY, []) + song.notes.get(R.COUNTER, []))   # what the written part must not clash with
    under_line = sorted(n for r in rhythm.clash_under(role) for n in song.notes.get(r, [])) if clash_rates else []   # the parts written before this one (round 94)
    run = {"strong": [0, 0], "weak": [0, 0]}                # its onsets a semitone from one of them, and its onsets under one, so far

    def held(midi: int, options: list, start: float, p) -> int:
        """The note held to the part's clashes share (round 94): a semitone from a part written before this one while the part
        is over its drawn share for the beat, the nearest tone of the voicing clear of them, if one is; the running share kept."""
        if not under_line:
            return midi
        under = sounding_pcs(under_line, start)
        if not under:
            return midi
        place = "strong" if abs(float(p) - round(float(p))) < rhythm.NEAR else "weak"
        r = clash_rates.get(place)
        hit = any((midi - pc) % 12 in CLASH for pc in under)
        if hit and r is not None and run[place][1] > 0 and run[place][0] / run[place][1] > r:
            midi = unclashed(midi, options, under)
            hit = any((midi - pc) % 12 in CLASH for pc in under)
        run[place][1] += 1
        run[place][0] += int(hit)
        return midi
    tonic, mode = key if key else (0, "major")
    scale = {(tonic + i) % 12 for i in harmony.MODES["major" if mode == "major" else "natural_minor"]}
    notes, voicings = [], []
    played_v, prev_v = Counter(), None
    last_chord, marks, previous_low = None, ["R", "3", "5"], None
    periods = getattr(song, "periods", {}).get(role, {})   # a held bar of the part's period takes its source bar's voicing too, on the same chord
    by_bar = {}
    own_tone = max(1, tone_index)                           # the tone a voice beside the line takes of the line's voicing (a span at a time with ANY_TONE)
    beside = bool(tone_index) and kind in figures_mod.VOICE_KINDS and "voice_intervals" in models and "voice_moves" in models and shared is not None
    prev_steps, prev_midi = rhythm.START, None              # a voice beside the line: its last interval with the line, its last note

    def line_before(k, p, strict=False):
        """The line's note last struck at or before (bar k, position p); `strict`: before it."""
        best = None
        for key_, m in shared.items():
            if isinstance(key_[0], str) and key_[0] == "line" and (key_[1] < (k, p) if strict else key_[1] <= (k, p)) and (best is None or key_[1] > best[0]):
                best = (key_[1], m)
        return best[1] if best else None

    def weighted(weights: dict):
        """One key drawn by its weight; None where nothing weighs."""
        total = sum(weights.values())
        if total <= 0:
            return None
        x, acc = rng.random() * total, 0.0
        for key_, w in weights.items():
            acc += w
            if x < acc:
                return key_
        return next(reversed(weights))
    in_bar = {}                                             # bar -> positions the line's voicing is known at (shared), for a voice beside it
    off, off_bars = [0, 0], 0                               # the line's onsets written off the chord by the tone figure, its onsets, its bars with any (round 96)
    tone_counts = Counter()                                 # the line's chord-tone classes written, for the profile hold (round 111)
    def profiled(midi, i_, reg):
        """The line's chord-tone onset under the token song's profile (round 111): the tone meant, or the chord's tone most under its share."""
        if not tone_profile or tone_index or (tones is not None and tones[i_] == rhythm.OFF_TONE):
            return midi
        pc = parts_mod.profile_tone(int(round(midi)) % 12, chord[0], chord[1], tone_profile, tone_counts)
        return in_register(off_tone(midi, chord[0], (pc - chord[0]) % 12), reg) if pc != int(round(midi)) % 12 else midi
    for k, ((a, b, _), figure) in enumerate(zip(bars, figures)):
        if figure == figures_mod.REST:
            voicings.append(figures_mod.REST)
            continue
        regs = {v: (tuple(bounds_at(k)) if bounds_at is not None and v == voices[0] and bounds_at(k) else registers[v]) for v in voices}   # the bar's registers (round 92)
        positions = [Fraction(t.partition(":")[0]) for t in rhythm._tokens(figure)]
        tones = tone_figure_for(models, role, tone_tier, rhythm.pattern(positions), tone_rng or rng) if not tone_index else None   # the line's bar against the chord (round 96)
        prev_degree = rhythm.START                          # the bar's last off-chord degree: the chain the next is drawn on
        if tones is not None and rhythm.OFF_TONE in tones:
            off_bars += 1
        bar_voicing = []
        runs_to = tune_mod.first_onset(figures, bars, k + 1)        # the bar's last note runs to the next bar's first, as the share was counted
        for i, p in enumerate(positions):
            start = a + float(p)
            until = a + float(positions[i + 1]) if i + 1 < len(positions) else (runs_to if runs_to is not None and runs_to > b - rhythm.NEAR else b)
            c = rhythm._chord_at(song.chords, start)
            chord = (c.root, c.shape) if c is not None and c.root is not None and c.fit >= FIT else last_chord
            if chord is None:
                continue
            src = by_bar.get(k - periods[k], {}).get(i) if k in periods else None
            known = None
            if shared is not None and tone_index:           # a voice beside the line: the line's voicing at this onset, or the last before it
                at = shared.get((k, p))
                if at is None:
                    before = [q for (kk, q) in shared if kk == k and q <= p]
                    at = shared.get((k, max(before))) if before else None
                known = at if at is not None and at[0] == chord else None
            if known is not None:
                prev_v, marks = known[1], list(known[2])
                if chord != last_chord or not bar_voicing:      # a new span: the tone this voice takes of the line's voicing (ANY_TONE: drawn)
                    own_tone = rng.randrange(1, max(2, len(marks))) if tone_index == figures_mod.ANY_TONE else tone_index
                last_chord = chord
                if not bar_voicing or bar_voicing[-1] != prev_v:
                    bar_voicing.append(prev_v)
            elif src is not None and src[0] == chord and src[1] is not None and (chord != last_chord or not bar_voicing):
                prev_v, marks = src[1], src[2]                  # the period's bar again: its voicing with it
                last_chord = chord
                bar_voicing.append(prev_v)
            elif chord != last_chord or not bar_voicing:
                shape = chord[1] or "major"
                v_unit = tables.Unit(song.sid, song.game, "", {"part": role, "shape": shape, "habit": richness, "previous": prev_v or rhythm.START})
                need = min(RICH_TONES.get(richness, 2), max(1, len(voices)))   # a lone voice needs one tone, a trio up to three
                full = lambda o, _n=need: voiced(o, _n)   # noqa: E731
                drawn = models["voicings"].draw(v_unit, prev_v, played_v, rng, keep=full)
                for _ in range(figures_mod.TRIES):
                    if full(drawn):
                        break
                    drawn = models["voicings"].table.draw(models["voicings"].table.context(v_unit), rng, v_unit.values, floored=False, floor_k=models["voicings"].table.chain_floor)
                marks = [m for m in drawn.split() if m in CHORD_MARKS] if full(drawn) else (["R", "5"] if need > 1 else ["R"])
                played_v[drawn] += 1
                prev_v = drawn
                last_chord = chord
                bar_voicing.append(drawn)
            by_bar.setdefault(k, {})[i] = (chord, prev_v, list(marks))
            if shared is not None and not tone_index:
                shared[(k, p)] = (chord, prev_v, list(marks))
            pitches = stack(marks, chord[0], chord[1], scale, regs[voices[0]][0], previous_low)
            previous_low = float(pitches[0]) if pitches else previous_low
            tune = sounding_pcs(tune_line, start)
            if role == R.ARP and len(voices) == 1 and not beside:   # the arp's line; a voice beside it is drawn below as any part's is (round 183)
                midi = profiled(in_register(pitches[i % len(pitches)], regs[voices[0]]), i, regs[voices[0]])
                if tones is not None:                       # the line's onset off the chord by its tone figure (round 96)
                    off[1] += 1
                    if tones[i] == rhythm.OFF_TONE:
                        degree = tone_degree_for(models, role, chord[1], prev_degree, tone_rng or rng)
                        if degree is not None:
                            midi = in_register(off_tone(midi, chord[0], degree), regs[voices[0]])
                            off[0] += 1
                            prev_degree = str(degree)
                if shared is not None and not tone_index:
                    shared[("line", (k, p))] = midi     # the line's note here, for the voices beside it (round 183: an arp's line had shared none)
                midi = unclashed(midi, [in_register(m, regs[voices[0]]) for m in pitches], tune)
                midi = held(midi, [in_register(m, regs[voices[0]]) for m in pitches], start, p)
                if shared is not None:
                    shared.setdefault(("taken", (k, p)), set()).add(int(round(midi)))
                if tone_profile and not tone_index:
                    tone_counts[tone_of(int(round(midi)) % 12, chord[0], chord[1])] += 1
                notes.append((start, start + (until - start) * tune_mod.share_at(sounds, until - start), float(midi), voices[0]))
                continue
            # the tones onto the voices, lowest first; spare voices double the stack an octave up; spare tones are dropped
            # from the middle; with motion, each voice walks along the stack a step a strike (the voices interlocking)
            stacked = list(pitches)
            while len(stacked) < len(voices):
                stacked.append(stacked[len(stacked) - len(pitches)] + 12)
            if len(stacked) > len(voices):
                stacked = [stacked[0]] + stacked[-(len(voices) - 1):] if len(voices) > 1 else [stacked[0]]
            offset = int(walked) if len(pitches) > 1 else 0
            for j, v in enumerate(voices):
                low_v, high_v = regs[v]
                if high_v - low_v <= PEDAL_VOICE:           # a pedal voice: the song's drone, struck on the figure
                    notes.append((start, start + (until - start) * tune_mod.share_at(sounds, until - start), float(pedals.get(v, low_v)), v))
                    if shared is not None and not tone_index:   # the line's note here, for the voices beside it (round 70: a pedal line had
                        shared[("line", (k, p))] = float(pedals.get(v, low_v))   # shared none, and Whole 167's apart voice wrote 0 notes)
                    continue
                taken = shared.setdefault(("taken", (k, p)), set()) if shared is not None else None   # the part's notes at this onset (a 2-tuple key: the voicing look-up unpacks every key)
                if beside and len(voices) == 1:            # a voice beside the line: with the line, its interval to the line's note (voice_intervals);
                    with_line = (k, p) in shared            # alone, its move from its own last note (voice_moves); both in scale steps, drawn
                    ref = (shared.get(("line", (k, p))) if with_line else line_before(k, p)) if with_line or prev_midi is None else None
                    if (with_line or prev_midi is None) and ref is None:
                        continue
                    t_iv = models["voice_intervals"].table if hasattr(models["voice_intervals"], "table") else models["voice_intervals"]
                    t_mv = models["voice_moves"].table if hasattr(models["voice_moves"], "table") else models["voice_moves"]
                    refused = set()
                    for _ in range(figures_mod.VOICE_TRIES):            # a pitch another voice of the part holds at this onset is drawn again (two copies of one
                        if ref is not None:                 # sample on one pitch phase); the onset is skipped when every try lands on one
                            ctx_iv = (role, kind, tune_mod.line_state(ref, scale), prev_steps)
                            chained = with_line and prev_steps != rhythm.START and prev_midi is not None
                            # the note both words agree on: its interval to the line's note (voice_intervals, chained on the interval
                            # before) and its own move from its last note (voice_moves); held out on FFVI the product beats either
                            # word alone (3.36 bits a unit against 3.87 and 3.71)
                            entry = weighted(tune_mod.interval_weights(t_iv, ctx_iv, refused, ref, scale, t_mv if chained else None, (role, kind, "with"), prev_midi if chained else None))
                            if entry is None:
                                break
                            steps = entry                   # the chain's next context
                            target = tune_mod.interval_pitch(entry, ref, scale)   # in semitones against a line note off the scale (round 66)
                        else:
                            steps = None
                            move = weighted({c: t_mv.p(str(c), (role, kind, "alone")) for c in range(-rhythm.VOICE_STEPS, rhythm.VOICE_STEPS + 1)
                                             if c not in refused and str(c) in t_mv.vocabulary})   # as a draw: never an interval or move the game never made
                            if move is None:
                                break
                            target = tune_mod.scale_pitch(tune_mod.scale_index(prev_midi, scale) + move, scale)
                        midi = in_register(target, regs[v])
                        if taken is None or midi not in taken:
                            break
                        refused.add(steps if steps is not None else move)
                    else:
                        continue
                    if taken is not None and midi in taken:
                        continue
                    if with_line and steps is not None:
                        prev_steps = str(steps)
                    prev_midi = midi
                elif tone_index and len(voices) == 1:      # no tables for it: a tone up the line's voicing (its rank's, or one drawn a span), walking with the motion
                    order = [(own_tone + int(walked) + d) % len(pitches) for d in range(len(pitches))]
                    free = [pitches[i] for i in order if taken is None or in_register(pitches[i], regs[v]) not in taken]
                    if not free:                            # every tone of the voicing already sounds in the part: the voice sits this onset out
                        continue
                    midi = in_register(free[0], regs[v])
                else:
                    midi = in_register(pitches[(j + offset) % len(pitches)] if offset else stacked[j], regs[v])
                    if j == 0:
                        midi = profiled(midi, i, regs[v])   # the line's chord tone under the token song's profile (round 111)
                    if tones is not None and j == 0:        # the line's onset off the chord by its tone figure (round 96)
                        off[1] += 1
                        if tones[i] == rhythm.OFF_TONE:
                            degree = tone_degree_for(models, role, chord[1], prev_degree, tone_rng or rng)
                            if degree is not None:
                                midi = in_register(off_tone(midi, chord[0], degree), regs[v])
                                off[0] += 1
                                prev_degree = str(degree)
                    if shared is not None and not tone_index:
                        shared[("line", (k, p))] = midi     # the line's note here, for the voices beside it
                midi = unclashed(midi, [in_register(m, regs[v]) for m in pitches], tune)
                midi = held(midi, [in_register(m, regs[v]) for m in pitches], start, p)
                if tone_profile and j == 0 and not tone_index:
                    tone_counts[tone_of(int(round(midi)) % 12, chord[0], chord[1])] += 1
                if taken is not None:
                    taken.add(int(round(midi)))
                notes.append((start, start + (until - start) * tune_mod.share_at(sounds, until - start), float(midi), v))
            walked += step
        voicings.append(" | ".join(bar_voicing) if bar_voicing else figures_mod.REST)
    if log is not None and tone_profile and not tone_index and sum(tone_counts.values()):
        n_ = sum(tone_counts.values())
        log.append("the line's chord tones held to the balance's song's profile (round 111): " + " ".join(f"{k} {tone_counts[k] / n_:.2f}" for k in rhythm.TONE_PROFILE_CLASSES)
                   + " (the song's " + " ".join(f"{k} {tone_profile.get(k, 0.0):.2f}" for k in rhythm.TONE_PROFILE_CLASSES) + ")")
    if log is not None and not tone_index and "tone_figures" in models:
        log.append(f"off the chord by the tone figure (round 96, the song's tier {tone_tier or '?'}): {off[0]} of {off[1]} line onsets, in {off_bars} bars"
                   + ("" if "tone_degrees" in models else "; no tone_degrees word: the voicing's tones kept"))
    return notes, figures, voicings
