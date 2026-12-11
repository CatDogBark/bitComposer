"""riffs: how a tune builds its riffs, as each song's own words.

A written tune was level: every bar of a part of the form near one number of notes, its notes on the eighths, nothing
running over a bar line, and a bar that came back an exact copy from anywhere. A game's tune holds a note for a bar and
then plays sixteen; its fast notes bunch, often at a bar's end, and run into the next bar's first note; and its riff
comes back from the bar before or four bars back, the same bar with notes added. Five words say that of a song, each
the song's own answer in the `song_answers` table with no pooled table behind it (rhythm.OWN), counted on the tune's
line (the melody's, and the counter-line's for a band whose tune it carries), in the song as its balance token counts
it (arrangement.token_song: in double time where the reading has it at half its speed):

    tune_bars      a part of the form's bars one by one: the line's onsets in each ("7.4.6.2.10"), by the form's letter
    tune_bunch     how bunched a bar's notes are, by how many it holds: the share of the bars' onsets that come a
                   quarter of a beat or less after the onset before them
    tune_pickups   the run into the next bar: the share of the bar lines the line plays across that a pickup crosses
                   (two onsets or more in the bar's last beat, and the next bar's first beat struck), and the share of
                   those that land on a held note (nothing more for a beat)
    bar_returns    what each bar of two notes or more is to the bars before it: new, the bar before again, an earlier
                   bar again, and either of those with notes added or with notes left out
    return_lags    how far back a bar that comes back from before the bar before comes from

The writer's side is writer/tune.py; the tests here are the definitions both sides go by.
"""
from __future__ import annotations

import importlib
from collections import Counter
from fractions import Fraction

from .. import roles as R
from .. import tables
from . import readings as readings_mod

cells_mod = importlib.import_module(__package__ + ".cells")              # the sections by their modules' names: the package gives the
arrangement_mod = importlib.import_module(__package__ + ".arrangement")  # name `cells` to a function once it is whole

TUNE_BARS = "tune_bars"
TUNE_BUNCH = "tune_bunch"
TUNE_PICKUPS = "tune_pickups"
BAR_RETURNS = "bar_returns"
RETURN_LAGS = "return_lags"
RIFF_WORDS = (TUNE_BARS, TUNE_BUNCH, TUNE_PICKUPS, BAR_RETURNS, RETURN_LAGS)
RIFF_PARTS = (R.MELODY, R.COUNTER)    # the lines the words are counted for: a band's tune is its melody, or its counter-line without one

BUNCH_GAP = Fraction(1, 4)            # beats: an onset this near the one before it, or nearer, is bunched with it
BUNCH_CLASSES = ((4, "1-4"), (8, "5-8"), (10 ** 6, "9+"))   # a bar by the onsets it holds
BUNCH_NOTES = 8                       # onsets a class needs in a song for its share to be said
PICKUP_NOTES = 2                      # onsets in a bar's last beat that make a pickup
PICKUP_LINES = 4                      # bar lines a song's line needs to play across for the word to be said
HELD_BEATS = 1                        # a pickup lands on a held note where nothing more is struck for this many beats
CROSSED, HELD = "crossed", "held"     # the pickups word's two contexts
RETURN_BARS = 6                       # bars of two notes or more a line needs for its returns to be said
RETURN_KINDS = ("new", "same", "same+", "same-", "earlier", "earlier+", "earlier-")   # a bar against the bars before it: the bar before
                                      # again, an earlier one again; "+" with notes added, "-" with notes left out
RETURN_NOTES = 2                      # notes a bar needs to be one that can come back
RETURN_KEPT = 0.5                     # of each of the two bars, the share that must be the other's notes for one to be the other varied
LAG_CLASSES = ("2", "3", "4", "5-7", "8", "9+")   # how many bars back an earlier bar is


def bunch_class(n: int) -> str:
    """The class of a bar of n onsets (BUNCH_CLASSES)."""
    return next(name for top, name in BUNCH_CLASSES if n <= top)


def bunched(positions) -> int:
    """How many of a bar's onsets come BUNCH_GAP or less after the onset before them in the bar (positions: beats from the
    bar line, on the grid or within readings.NEAR of it)."""
    ps = sorted(float(p) for p in positions)
    return sum(1 for a, b in zip(ps, ps[1:]) if b - a <= float(BUNCH_GAP) + readings_mod.NEAR / 2)


def leads_out(positions, meter) -> bool:
    """Whether a bar ends in a pickup: PICKUP_NOTES onsets or more in its last beat."""
    return sum(1 for p in positions if float(p) >= meter - 1 - readings_mod.NEAR / 2) >= PICKUP_NOTES


def lands(positions) -> bool:
    """Whether a bar's first beat is struck (where a pickup lands)."""
    return any(float(p) <= readings_mod.NEAR / 2 for p in positions)


def lands_held(positions) -> bool:
    """Whether a bar's first beat is struck and nothing more for HELD_BEATS: a held note."""
    return lands(positions) and not any(readings_mod.NEAR / 2 < float(p) < HELD_BEATS - readings_mod.NEAR / 2 for p in positions)


def lag_class(bars_back: int) -> str:
    """How far back an earlier bar is, as the return_lags word says it (LAG_CLASSES)."""
    return "2" if bars_back <= 2 else "3" if bars_back == 3 else "4" if bars_back == 4 else "5-7" if bars_back <= 7 else "8" if bars_back == 8 else "9+"


def bar_match(earlier: dict, later: dict) -> str | None:
    """What a later bar is to an earlier one, each {an onset's place in the bar: its pitch}: "" the same bar
    (every onset, and the notes the same or all moved by one interval), "+" the earlier bar with notes added (every
    onset of the earlier one kept with its note, moved or not, and more besides), "-" with notes left out, "~" varied
    otherwise; None where it is none of them. For all but the same bar, RETURN_KEPT of each bar or more is the other's
    notes at the same places, moved or not, two notes at the least: a bar of two notes is not every busier bar that
    holds them with notes added."""
    shared = [p for p in later if p in earlier]
    if len(shared) < RETURN_NOTES:
        return None
    _, kept = Counter(later[p] - earlier[p] for p in shared).most_common(1)[0]
    if kept == len(earlier) == len(later):
        return ""
    if kept < RETURN_NOTES or kept < RETURN_KEPT * len(later) or kept < RETURN_KEPT * len(earlier):
        return None
    if kept == len(earlier) < len(later):
        return "+"
    if kept == len(later) < len(earlier):
        return "-"
    return "~"


def bar_return(rows: list, i: int, loose: bool = False) -> tuple:
    """(kind, bars back): what bar i of `rows` (each bar as bar_match takes it, {} or one note for a bar that cannot come
    back) is to the bars before it, in RETURN_KINDS: the bar before again ("same"), an earlier bar again ("earlier", the
    nearest), either with notes added or left out; "new" for a bar that is none of them, or only a looser variant of
    one (bar_match's "~": a bar the writer writes new and brings half of back). An exact return counts before one with
    notes added or left out, and the bar before's before an earlier bar's of the same kind. `loose`: a bar that is only
    a looser variant of an earlier one says so ("same~", "earlier~", the nearest such bar) in place of "new": what the
    return_lags word counts how far back by."""
    if len(rows[i]) < RETURN_NOTES:
        return "new", 0
    best = None
    for j in range(i - 1, -1, -1):
        if len(rows[j]) < RETURN_NOTES:
            continue
        how = bar_match(rows[j], rows[i])
        if how in ("", "+", "-") or (loose and how == "~"):
            rank = (0 if how == "" else 2 if how == "~" else 1, i - j)
            if best is None or rank < best[0]:
                best = (rank, how, i - j)
            if how == "":
                break
    if best is None:
        return "new", 0
    _, how, back = best
    return ("same" if back == 1 else "earlier") + how, back


def line_rows(song, role: str) -> tuple:
    """(the tune's line's bars as bar_match takes them, each bar's onsets' places in beats) for a song's part, bar by bar
    over song.bars, whatever a bar's length: the line voice's notes (cells.tune_line), notes struck together the highest,
    each at its step of the song's grid."""
    line = sorted(arrangement_mod._line(cells_mod.tune_line(song, role)))
    rows, places = [], []
    for a, b in song.bars:
        mine = [n for n in line if a - readings_mod.NEAR <= n[0] < b - readings_mod.NEAR]
        at = [max(Fraction(0), readings_mod.position(n[0] - a, song.division)) for n in mine]   # on the song's grid: a note a little late
        rows.append({p: round(n[2]) for p, n in zip(at, mine)})                                  # or early is at its step, as a written one is
        places.append(sorted(set(at)))
    return rows, places


def _songs(songs) -> list:
    return [arrangement_mod.token_song(s) for s in songs]


def tune_bar_units(songs) -> list:
    """Each part of the form a song's tune plays in, as a unit: its outcome the line's onsets bar by bar over the part's
    first statement ("7.4.6.2.10": onsets as the figure tables count them, 0 for a bar it rests in), its values the part
    and the place (the form's letter). The song's own answer (the song_answers table; no pooled table): the balance token
    says a part of the form's onsets a bar as one number, the median of its bars (round 125), and a written bar was drawn
    within half to one and a half times it, so a part of the form could not hold a bar of one note beside a bar of
    sixteen. Mega Man X's Spark Mandrill plays 6 4 3 9 1 1 1 10 5 8 13 16 6 11 6 0 0 3 over its last part; the token
    says 6, and the written tune played 2 to 9 in every bar. A song whose form the token does not carry says nothing."""
    out = []
    for s in _songs(songs):
        if not arrangement_mod.form_field(s) or not s.bars:
            continue
        index = {num: k for k, num in enumerate(getattr(s, "numbers", None) or range(len(s.bars)))}
        for role in RIFF_PARTS:
            if not cells_mod.tune_line(s, role):
                continue
            _, places = line_rows(s, role)                  # every bar, whatever its length: a short bar the tune plays in is no rest
            counts = {k: len(ps) for k, ps in enumerate(places)}
            seen = set()
            for bar, n, of, label in s.parts:
                if of is not None or label in seen:
                    continue
                seen.add(label)
                mine = [counts.get(index[num], 0) if num in index else 0 for num in range(bar, bar + n)]
                if any(mine):
                    out.append(tables.Unit(s.sid, s.game, ".".join(str(c) for c in mine), {"part": role, "place": label}))
    return out


def tune_bunch_units(songs) -> list:
    """How bunched a song's tune's notes are, by how many its bars hold, as units: one a class of bars (BUNCH_CLASSES: bars
    of 1 to 4 onsets, 5 to 8, 9 or more) with BUNCH_NOTES onsets or more over the song, its outcome the share of those
    bars' onsets that come a quarter of a beat or less after the onset before them in the bar (to hundredths), its values
    the part and the class. The song's own answer. The tune_grain word says how fine a tune's notes fall as one share over
    the tune, and since round 138 a tune written to its token song's own onsets a bar is not asked it (held bar by bar it
    refused every one-note bar): nothing then asked for fast notes, and the bars the pooled table gives are mostly even.
    Over 1,500 songs written on Mega Man X's bands 0.04 of the tune's notes fell between the eighths where the game's
    tunes have 0.18, in bars of every size: a game's bar of four notes is often three fast ones and a long one."""
    out = []
    for s in _songs(songs):
        for role in RIFF_PARTS:
            _, places = line_rows(s, role)
            by = {}
            for ps in places:
                if ps:
                    a = by.setdefault(bunch_class(len(ps)), [0, 0])
                    a[0] += bunched(ps)
                    a[1] += len(ps)
            for name, (near, notes) in sorted(by.items()):
                if notes >= BUNCH_NOTES:
                    out.append(tables.Unit(s.sid, s.game, f"{near / notes:.2f}", {"part": role, "notes": name}))
    return out


def pickups_of(places: list, meter: int) -> tuple:
    """(bar lines the line plays across, those a pickup crosses, those of them that land on a held note) over a line's
    bars' onset places: a bar line is played across where the bars either side both hold a note; a pickup crosses it
    where the bar before ends in one (leads_out) and the bar after's first beat is struck (lands)."""
    lines = crossed = held = 0
    for before, after in zip(places, places[1:]):
        if before and after:
            lines += 1
            if leads_out(before, meter) and lands(after):
                crossed += 1
                held += lands_held(after)
    return lines, crossed, held


def tune_pickup_units(songs) -> list:
    """The run into the next bar, as units: for a song's tune that plays across PICKUP_LINES bar lines or more, the share
    of them a pickup crosses (its values the part and "crossed"), and where any does, the share of those that land on a
    held note ("held"); to hundredths. The song's own answer. The tune is written a bar at a time and no unit of it
    spans a bar line, so a run into the next bar's first note came only by chance: a pickup crosses 0.31 of the bar
    lines of the median tune over 39 games, 0.15 of a tune's written on Mega Man X's bands and 0.26 on Final Fantasy
    VI's (0.43 in the game)."""
    out = []
    for s in _songs(songs):
        for role in RIFF_PARTS:
            _, places = line_rows(s, role)
            lines, crossed, held = pickups_of(places, s.meter)
            if lines >= PICKUP_LINES:
                out.append(tables.Unit(s.sid, s.game, f"{crossed / lines:.2f}", {"part": role, "what": CROSSED}))
                if crossed:
                    out.append(tables.Unit(s.sid, s.game, f"{held / crossed:.2f}", {"part": role, "what": HELD}))
    return out


def bar_return_units(songs) -> list:
    """Each bar of two notes or more of a song's tune, as a unit: its outcome what the bar is to the bars before it
    (bar_return, RETURN_KINDS), its value the part; for a line with RETURN_BARS such bars or more. Many answers a song:
    its own shares (the song_answers table; whole.own.shares). The tune's urn drew a bar the bar before again, an
    earlier one again or new at the pooled word's shares for the song's echo habit, and a bar that came back was an
    exact copy: over 1,500 songs written on Mega Man X's bands 0.28 of the tune's bars were new where the game's tunes
    have 0.44, and on Spark Mandrill's band the bar before came back in 0.14 of the returns where the game's lead
    brings it back in 0.31, half of its varied bars the earlier one with notes added."""
    out = []
    for s in _songs(songs):
        for role in RIFF_PARTS:
            rows, _ = line_rows(s, role)
            mine = [i for i, r in enumerate(rows) if len(r) >= RETURN_NOTES]
            if len(mine) < RETURN_BARS:
                continue
            for i in mine:
                out.append(tables.Unit(s.sid, s.game, bar_return(rows, i)[0], {"part": role}))
    return out


def return_lag_units(songs) -> list:
    """Each bar of a song's tune that an earlier bar than the bar before comes back in, whole, with notes added or left
    out, or varied (bar_return's loose reading: half of each bar or more the other's notes), as a unit: its outcome how
    many bars back that bar is (lag_class), its value the part; for the lines bar_return_units counts. Many answers a
    song: its own shares. An earlier bar, and an earlier half bar, came back from anywhere in the tune, by how often it
    had been played; Spark Mandrill's lead brings its bars back from four bars back in 0.46 of its returns, the written
    tunes on its band in 0.14."""
    out = []
    for s in _songs(songs):
        for role in RIFF_PARTS:
            rows, _ = line_rows(s, role)
            mine = [i for i, r in enumerate(rows) if len(r) >= RETURN_NOTES]
            if len(mine) < RETURN_BARS:
                continue
            for i in mine:
                kind, back = bar_return(rows, i, loose=True)
                if kind.startswith("earlier"):
                    out.append(tables.Unit(s.sid, s.game, lag_class(back), {"part": role}))
    return out
