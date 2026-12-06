"""The form counted (a section of rhythm; the account of how a bar is read
is readings.py's).

A song's form is its parts in order. The units: what each part is to the
ones before it (part_kind, form_units), its length in bars (length_units),
the song's part-length habit (length_habit_units) and the parts' letters
in order as one outcome (letters_units).
"""
from __future__ import annotations
import statistics

from .. import tables

from . import readings as readings_mod   # noqa: E402  the package's other sections


# --- the form: the parts' letters and lengths ---

FORM_SIZES = ((1, "one part"), (4, "a few"), (8, "several"), (1e9, "many"))   # parts a song has
PART_LENGTHS = ((4, "short"), (8, "medium"), (1e9, "long"))                 # a song's median part length, in bars
LONG = 32                            # bars: a part this long or longer is one outcome
KINDS = ("new", "again", "back")     # a part: new material, the part before once more, an earlier part returning
LEVELS = ("part", "section")


def level_parts(song: readings_mod.Song, level: str = "part") -> list:
    return song.parts if level == "part" else song.sections


def part_kind(parts: list, i: int) -> str:
    """What a part is to the ones before (KINDS)."""
    bar, n, of, label = parts[i]
    if of is None:
        return "new"
    return "again" if parts[i - 1][3] == label else "back"


def _length_name(n: int) -> str:
    return str(n) if n < LONG else f"{LONG}+"


def form_units(songs, level: str = "part") -> list:
    """Each part of each song's form (at a level, LEVELS) as a unit: its
    outcome what it is to the parts before (KINDS); its values the part
    (form), the meter, the tempo band, its index in the form (1 to 5+), how
    many letters came before it (0 to 4+), the kind of the part before
    (START at the first) and the song's size in parts (FORM_SIZES)."""
    out = []
    for s in songs:
        parts = level_parts(s, level)
        if not parts:
            continue
        size = next(name for top, name in FORM_SIZES if len(parts) <= top)
        tempo, previous, seen = readings_mod.band(s.bpm), readings_mod.START, set()
        for i, (bar, n, of, label) in enumerate(parts):
            kind = part_kind(parts, i)
            out.append(tables.Unit(s.sid, s.game, kind, {
                "part": "form", "meter": s.meter, "tempo": tempo, "index": min(i + 1, 5), "letters": min(len(seen), 4),
                "previous": previous, "habit": size}))
            seen.add(label)
            previous = kind
    return out


def length_units(songs, level: str = "part") -> list:
    """Each part of each song's form as a unit: its outcome its length in
    bars (LONG and over one outcome); its values the part (form), the
    meter, the tempo band, its kind (KINDS), its index, the length of the
    part before (START at the first) and the song's habit, its median part
    length (PART_LENGTHS)."""
    out = []
    for s in songs:
        parts = level_parts(s, level)
        if not parts:
            continue
        habit = next(name for top, name in PART_LENGTHS if statistics.median(p[1] for p in parts) <= top)
        tempo, previous = readings_mod.band(s.bpm), readings_mod.START
        for i, (bar, n, of, label) in enumerate(parts):
            out.append(tables.Unit(s.sid, s.game, _length_name(n), {
                "part": "form", "meter": s.meter, "tempo": tempo, "kind": part_kind(parts, i), "index": min(i + 1, 5),
                "previous": previous, "habit": habit}))
            previous = _length_name(n)
    return out


def length_habit_units(songs, level: str = "part") -> list:
    """Each song's form as a unit: its outcome its part-length habit (PART_LENGTHS: the median part's length), its value the part (form)."""
    out = []
    for s in songs:
        parts = level_parts(s, level)
        if parts:
            out.append(tables.Unit(s.sid, s.game, next(name for top, name in PART_LENGTHS if statistics.median(p[1] for p in parts) <= top),
                                   {"part": "form"}))
    return out


def letters_units(songs, level: str = "part") -> list:
    """Each song's form as one unit: its outcome the parts' letters in order
    (A B B C B B C D D E); its values the part (form), the meter, the tempo
    band and the song's size in parts (FORM_SIZES)."""
    out = []
    for s in songs:
        parts = level_parts(s, level)
        if not parts:
            continue
        size = next(name for top, name in FORM_SIZES if len(parts) <= top)
        out.append(tables.Unit(s.sid, s.game, " ".join(p[3] for p in parts),
                               {"part": "form", "meter": s.meter, "tempo": readings_mod.band(s.bpm), "parts": size}))
    return out
