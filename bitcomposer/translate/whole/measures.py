"""One whole written song from end to end, and its measures (phase 4 of
docs/IDIOM.md). The account of the path is plan.py's.

compose is the one call that makes a song: the plan (plan.plan), the
samples (render.samples_for), the parts written (plan.write), the echo
(the vocabulary's word, the sound set's habits, or what the caller hands
in), the score (render.score_of) and, where asked, the score read back
by the readers. `written.compose_written` and tools/whole.py both go
through it.

measures gives a song read back its numbers part by part (the share of
bars a part plays, its strikes a bar, bars repeating the bar before,
distinct bars over SPAN), with the band, the form and the tune's own
(tune_measures: chord tones on the beat, repeated notes, steps and leaps,
distinct bar cells, bars echoing an earlier bar, its range).
"""
from __future__ import annotations
import random
import statistics

from .. import harmony, rhythm, vocab
from .. import roles as R

from . import plan as plan_mod, render as render_mod   # noqa: E402  the package's other sections


# --- the measures: the same numbers over a written song read back and over a game's songs ---

SPAN = 32                             # bars the distinct figures are counted over (as phase 4's slice tool counted them)


def tune_measures(song: rhythm.Song) -> dict:
    """The tune's numbers: chord tones on the beat, repeated notes, steps and leaps among its moves, distinct bar
    cells over SPAN bars, bars echoing an earlier bar, its range."""
    line = rhythm._line(song.notes.get(R.MELODY, []))
    if not line:
        return {}
    strong = [n for n in line if abs(n[0] - round(n[0])) < plan_mod.NEAR]
    on_chord = 0
    for n in strong:
        c = rhythm._chord_at(song.chords, n[0])
        if c is not None and c.root is not None and c.fit >= vocab.FIT:
            if round(n[2]) % 12 in {(c.root + i) % 12 for i in harmony.SHAPES.get(c.shape, harmony.SHAPES[""])}:
                on_chord += 1
    moves = [round(b[2] - a[2]) for a, b in zip(line, line[1:])]
    moving = [m for m in moves if m]
    cells = []
    for _, a, b, struck in rhythm.all_bars_of(song, R.MELODY):
        if struck:
            ms = [max(ns, key=lambda x: x[2])[2] for _, ns in struck]
            cells.append((tuple(float(p) for p, _ in struck), tuple(round(y - x) for x, y in zip(ms, ms[1:]))))
    heads = [h for i, w, h in rhythm.phrase_heads(song) if i is not None and h]
    theme_back = sum(1 for h in heads[1:] if h == heads[0]) / max(1, len(heads) - 1) if heads else 0.0
    live = [c for c in rhythm.melody_cells(song) if c]
    echoes_at = [i for i in range(len(live)) if live[i] in live[:i]]
    of_opening = sum(1 for i in echoes_at if live[i] in set(live[:4])) / max(1, len(echoes_at))
    return {"chord_tones": on_chord / max(1, len(strong)), "repeats": (len(moves) - len(moving)) / max(1, len(moves)),
            "steps": sum(1 for m in moving if abs(m) <= 2) / max(1, len(moving)), "leaps": sum(1 for m in moving if abs(m) >= 7) / max(1, len(moving)),
            "distinct": len(set(cells[:SPAN])), "echoes": sum(1 for i, c in enumerate(cells) if c in cells[:i]) / max(1, len(cells)),
            "range": max(n[2] for n in line) - min(n[2] for n in line),
            "theme_heads": theme_back, "theme_returns": int(theme_back > 0), "echoes_of_opening": of_opening}


def measures(song: rhythm.Song) -> dict:
    """A song's numbers, part by part: the share of bars it plays, strikes a bar, bars repeating the bar before,
    distinct bars over SPAN; the band, the form, the tune's (tune_measures)."""
    out = {"bars": len(song.bars), "parts": len(song.parts), "band": len(song.notes), "seconds": len(song.bars) * song.meter * 60.0 / song.bpm}
    for role in rhythm.PARTS:
        if role not in song.notes:
            continue
        bars = list(rhythm.all_bars_of(song, role))
        patterns = [rhythm.pattern(p for p, _ in struck) if struck else None for _, _, _, struck in bars]
        live = [p for p in patterns if p]
        if not live:
            continue
        out[role] = {"plays": len(live) / max(1, len(bars)), "strikes": statistics.mean(len(p.split()) for p in live),
                     "repeats": sum(1 for x, y in zip(live, live[1:]) if x == y) / max(1, len(live) - 1), "distinct": len(set(live[:SPAN]))}
    if R.MELODY in song.notes:
        out["tune"] = tune_measures(song)
    return out


def compose(models: dict, pack: dict, own: set, pack_name: str, seed: int, game: str = "", title: str | None = None,
            max_bars: int | None = None, loops: int = 2, reference=None, read: bool = True, fade: float = 2.0,
            min_bars: int | None = None, tail_bars: int = 0, themed: bool = False, band_returns: bool = False,
            echo="habit", sounds=None) -> dict:
    """One whole song: the plan, the parts written, the score (and {role: first voice}), the song read back and its
    measures; {"plan", "song", "written", "score", "first", "samples", "echo", "read", "measures"}. `echo`: "habit"
    (the default, the tools' way) draws it: the vocabulary's echo word where it has one, else the sound set's habits; a
    dict is used as given; None is a dry song.
    The caller may hand in a function of the plan too, called once the plan is drawn (the product's policy lives
    outside this package: bitcomposer.performance).
    `sounds`: a function of the plan as well, called as soon as the plan is drawn and before anything is chosen from
    the sound set: (pack, own, pack_name) to play this song on in place of the three given, or None to keep them. A
    plan says which song its balance token is of, and a vocabulary counted over several games' songs has each of its
    songs on its own game's samples only if the sounds are chosen after the plan (bitcomposer.written)."""
    p = plan_mod.plan(models, seed, game, title, max_bars, min_bars, themed=themed, band_returns=band_returns)
    if sounds is not None:
        got = sounds(p)
        if got is not None:
            pack, own, pack_name = got
    kit = (pack.get("voices") or {}).get("drums") or {}
    song = plan_mod.song_of(p, kit)
    rng = random.Random(f"whole:{seed}:render")
    samples = render_mod.samples_for(p, pack, own, pack_name, rng, models)   # before the writing: every voice writes where the game plays its sample
    song.pieces.update({slot: plan_mod.KIT_PIECES[slot] for slot in samples.get(R.DRUMS) or {} if slot in plan_mod.KIT_PIECES and slot not in song.pieces})
    written = plan_mod.write(p, song, models, seed, reference)   # ^ the kit's second samples (round 99) are slots the pack's kit does not list: the writer
    if isinstance(echo, str) and echo == "habit":          # the game's own echo where the vocabulary counts it (round 70), on its own stream;
        echo = render_mod.echo_word(models, p, random.Random(f"whole:{seed}:echo")) if (models or {}).get("echo") else render_mod.echo_of(pack.get("habits") or {}, p.bpm, rng)
    elif callable(echo):
        echo = echo(p)
    samples["floors"] = render_mod.floors_for(p, written, samples, models, pack_name, random.Random(f"whole:{seed}:floors"))   # by the written speed
    score, first = render_mod.score_of(p, written, samples, loops=loops, fade=fade, echo=echo, tail_bars=tail_bars, pack_name=pack_name)
    out = {"plan": p, "song": song, "written": written, "score": score, "first": first, "samples": samples, "echo": echo, "read": None, "measures": None}
    if read:
        once, _ = render_mod.score_of(p, written, samples, loops=1, fade=0.0, echo=echo, pack_name=pack_name)
        back = render_mod.read_back(once, p, first, samples)
        out["read"] = back
        out["measures"] = measures(back) if back is not None else None
        if out["measures"] is not None:                      # the reader's form, heard as a player hears it: with the loop
            twice, _ = render_mod.score_of(p, written, samples, loops=2, fade=0.0, echo=echo, pack_name=pack_name)
            looped = render_mod.read_back(twice, p, first, samples)
            out["measures"]["parts"] = len(looped.parts) if looped is not None else 0
            out["measures"]["loop_heard"] = int(looped is not None and looped.loop_bar is not None)
    return out
