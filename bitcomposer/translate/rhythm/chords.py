"""The harmony counted (a section of rhythm; the account of how a bar is
read is readings.py's).

A bar's chord is the one sounding most of it (chord_in, bar_spans,
bar_chords), named as a numeral in the song's key (numeral_of). The units:
the chords bar by bar through each part of the form, by degree and by
shape (chord_units, degree_units, shape_units), where in the bar the chord
changes (change_units), how a part of the form ends (cadence_units), and
the chord and the part of the form the loop returns to (loop_units,
loop_part_units). A song's variety and motion are its harmony habits
(harmony_habits). The tables are counted only on songs whose tonic is
also the root they play most (tonic_sure).
"""
from __future__ import annotations
from collections import Counter

from .. import roles as R, tables, vocab
from ..vocab import FIT

from . import readings as readings_mod   # noqa: E402  the package's other sections


# --- harmony: the chords by degree, their rhythm in the bar, the cadences and the loop ---

VARIETY = ((1, "one chord"), (3, "few"), (6, "several"), (1e9, "many"))   # distinct chords a song plays
MOTION = ((1 / 3, "static"), (2 / 3, "mixed"), (2, "moving"))            # its share of bars that change chord
NO_CHORD = "(none)"                  # a bar's chord where none sounds


def tonic_sure(song: readings_mod.Song) -> bool:
    """Whether the key reader's tonic is also the chord root the song plays
    most: the harmony tables' gate (the ear round of 2026-10-22: this keeps
    eight right tonics of the labelled dozen and no wrong one)."""
    if song.tonic is None:
        return False
    time = Counter()
    for c in song.chords:
        if c.root is not None and c.fit >= FIT:
            time[c.root] += c.beats
    return bool(time) and max(time, key=time.get) == song.tonic


def chord_in(chords, a: float, b: float):
    """The fit chord sounding most of [a, b), the first at a tie; None when none."""
    best = None
    for c in chords:
        if c.root is None or c.fit < FIT or c.end <= a or c.start >= b:
            continue
        cover = min(c.end, b) - max(c.start, a)
        if best is None or cover > best[0] + 1e-9:
            best = (cover, c)
    return best[1] if best else None


def numeral_of(song: readings_mod.Song, c) -> str:
    """A chord as a numeral in the song's key, its shape kept (I, iv, V7, bVII)."""
    return vocab.numeral(c.root, song.tonic, song.mode, c.shape)


def bar_spans(song: readings_mod.Song) -> list:
    """Each bar's chord span (the one sounding most of it), None where none."""
    return [chord_in(song.chords, a, b) for a, b in song.bars]


def bar_chords(song: readings_mod.Song) -> list[str]:
    """Each bar's chord (the one sounding most of it) as a numeral, NO_CHORD where none."""
    return [numeral_of(song, c) if c is not None else NO_CHORD for c in bar_spans(song)]


BY = ("numeral", "degree", "shape")  # what a chord unit's outcome is: the numeral with its shape, the degree alone, the shape alone


def harmony_habits(names: list) -> tuple[str, str]:
    """A song's variety (distinct chords, VARIETY) and motion (the share of
    its bars changing chord from the bar before, MOTION) from its bars' chords."""
    played = [n for n in names if n != NO_CHORD]
    variety = next(name for top, name in VARIETY if len(set(played)) <= top)
    changes = sum(1 for x, y in zip(played, played[1:]) if x != y)
    motion = readings_mod.habit_of(changes / (len(played) - 1), MOTION) if len(played) > 1 else "static"
    return variety, motion


def form_place(song: readings_mod.Song, i: int) -> str:
    """A part's place in the form: the only, first, middle or last part."""
    n = len(song.parts)
    return "only" if n == 1 else "first" if i == 0 else "last" if i == n - 1 else "middle"


def _own_parts(song: readings_mod.Song):
    """The form's parts that are not repeats of an earlier one: (index, first bar number, bars)."""
    for i, (bar, n, *rest) in enumerate(song.parts):
        if not rest or rest[0] is None:
            yield i, bar, n


def chord_units(songs, sure_only: bool = True, by: str = "numeral") -> list:
    """Each bar of each part of the form (a part repeating an earlier one
    left out) as a table's unit: its outcome the bar's chord as a numeral in
    the song's key (the chord sounding most of the bar, its shape kept;
    NO_CHORD for a bar without one), or by BY its degree alone (I, IV, bVII)
    or its shape alone (major, m, 5, 7, sus4; then the degree is a value);
    its values the part (harmony), the mode, the meter, the tempo band, the
    outcome of the bar before and of the one before that (START at the
    part's first bar), the bar's place in its part, the part's place in the
    form, and the song's habits, its variety and its motion. Songs whose
    tonic is not the chord root they play most are left out (tonic_sure)
    unless `sure_only` is off."""
    out = []
    for s in songs:
        if s.tonic is None or (sure_only and not tonic_sure(s)):
            continue
        spans = bar_spans(s)
        names = [numeral_of(s, c) if c is not None else NO_CHORD for c in spans]
        degrees = [vocab.degree(x) if x != NO_CHORD else NO_CHORD for x in names]
        shapes_ = [(c.shape or "major") if c is not None else NO_CHORD for c in spans]
        outcomes = {"numeral": names, "degree": degrees, "shape": shapes_}[by]
        variety, motion = harmony_habits(names)
        index = {num: k for k, num in enumerate(s.numbers)}
        tempo = readings_mod.band(s.bpm)
        for i, bar, n in _own_parts(s):
            previous, before, form = readings_mod.START, readings_mod.START, form_place(s, i)
            for num in range(bar, bar + n):
                k = index.get(num)
                if k is None:
                    continue
                out.append(tables.Unit(s.sid, s.game, outcomes[k], {
                    "part": R.HARMONY, "mode": s.mode, "meter": s.meter, "tempo": tempo, "previous": previous,
                    "before": before, "place": readings_mod.place_in_part(s, num), "form": form, "habit": variety, "motion": motion,
                    "degree": degrees[k]}))
                before, previous = previous, outcomes[k]
    return out


def degree_units(songs, sure_only: bool = True) -> list:
    """chord_units by degree alone: the progression without the chords' shapes."""
    return chord_units(songs, sure_only, by="degree")


def shape_units(songs, sure_only: bool = True) -> list:
    """chord_units by shape alone, the degree a value: the chord's shape given its degree."""
    return chord_units(songs, sure_only, by="shape")


def change_units(songs) -> list:
    """Each bar of each song as a unit for the harmonic rhythm: its outcome
    where in the bar the chord changes (beats from the bar line on the half
    beat, "none" when it does not); its values the part (harmony), the
    meter, the mode, the tempo band, the bar's place in its part, the bar
    before's outcome (START at a part's first bar and the song's) and the
    song's motion (MOTION). Every song counts: no tonic is needed."""
    out = []
    for s in songs:
        names = bar_chords(s)
        _, motion = harmony_habits(names)
        tempo = readings_mod.band(s.bpm)
        starts = []
        for i, c in enumerate(s.chords):
            if c.root is None or c.fit < FIT:
                continue
            earlier = s.chords[i - 1] if i else None
            if earlier is None or (earlier.root, earlier.shape) != (c.root, c.shape):
                starts.append(c.start)
        previous = readings_mod.START
        for k, (a, b) in enumerate(s.bars):
            where = readings_mod.place_in_part(s, s.numbers[k])
            if where == "first":
                previous = readings_mod.START
            inside = sorted({readings_mod.position(t - a, 2) for t in starts if a - readings_mod.NEAR <= t < b - readings_mod.NEAR})
            outcome = " ".join(str(p) for p in inside) or "none"
            out.append(tables.Unit(s.sid, s.game, outcome, {
                "part": R.HARMONY, "meter": s.meter, "mode": s.mode, "tempo": tempo, "place": where,
                "previous": previous, "habit": motion}))
            previous = outcome
    return out


def cadence_units(songs, sure_only: bool = True) -> list:
    """Each part of the form (repeats left out) of each sure song as a unit:
    its outcome how the part's chord sequence ends (phrases.CADENCES); its
    values the part (harmony), the mode, the part's place in the form, the
    length of the progression it is built on (phrases.SPANS) and the song's
    variety."""
    from .. import phrases                                  # phrases imports this module
    out = []
    for s in songs:
        if s.tonic is None or (sure_only and not tonic_sure(s)):
            continue
        names = bar_chords(s)
        variety, _ = harmony_habits(names)
        index = {num: k for k, num in enumerate(s.numbers)}
        for i, bar, n in _own_parts(s):
            seq = []
            for num in range(bar, bar + n):
                k = index.get(num)
                if k is None or names[k] == NO_CHORD:
                    continue
                d = vocab.degree(names[k])
                if not seq or seq[-1] != d:
                    seq.append(d)
            if not seq:
                continue
            length = next(name for top, name in phrases.SPANS if len(phrases.cycle(seq)) <= top)
            out.append(tables.Unit(s.sid, s.game, phrases.cadence(seq), {
                "part": R.HARMONY, "mode": s.mode, "form": form_place(s, i), "length": length, "habit": variety}))
    return out


def loop_part_units(songs, sure_only: bool = True) -> list:
    """Each sure song's loop as a unit (round 98): its outcome the index of the form's part the loop returns to ("0" the
    first part, "1" the second), its values the part (form) and whether the song opens with an intro, a first part the
    form never comes back to ("intro", "none"). The writer had sent every loop to the second part after an intro and to
    the first without one (plan.loop_bar_of, right for 40 of FFVI's 61 loops); FFVI returns to the intro itself in 15 of
    its 53 intro songs, to the second part in 33, further on in 5, and to the first part in 7 of 8 songs without one."""
    out = []
    for s in songs:
        if s.loop_bar is None or not s.parts or (sure_only and not tonic_sure(s)):
            continue
        idx = next((i for i, p in enumerate(s.parts) if p[0] <= s.loop_bar < p[0] + p[1]), None)
        if idx is None:
            continue
        intro = len(s.parts) > 1 and s.parts[0][3] not in {p[3] for p in s.parts[1:]}
        out.append(tables.Unit(s.sid, s.game, str(idx), {"part": "form", "intro": "intro" if intro else "none"}))
    return out


def loop_units(songs, sure_only: bool = True) -> list:
    """Each sure song's loop as a unit: its outcome the chord the loop returns
    to (the numeral at its first bar); its values the part (harmony), the
    mode and the chord of the song's last bar (together, the loop's move)."""
    out = []
    for s in songs:
        if s.tonic is None or s.loop_bar is None or (sure_only and not tonic_sure(s)):
            continue
        names = bar_chords(s)
        index = {num: k for k, num in enumerate(s.numbers)}
        k = index.get(s.loop_bar)
        if k is None or not names:
            continue
        out.append(tables.Unit(s.sid, s.game, names[k], {"part": R.HARMONY, "mode": s.mode, "last": names[-1]}))
    return out
