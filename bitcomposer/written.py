"""A song written from a vocabulary (docs/IDIOM.md, phase 6): the whole-song
writer of the idiom on a shipped vocabulary's tables and one of the built-in
sound sets, the way `tools/whole.py` writes for the Song Checks, under the
product's performance (`performance.py`: what the player asks for and adds,
kept out of the writer). Classic (`classic/composer.py`) stays the generator without
a vocabulary."""
from __future__ import annotations

import random

from . import names, performance as performance_mod, vocabularies
from .packs import PACKS
from .performance import Performance

SOUND_SETS = ("bit", "ffvi", "mana", "evermore", "megamanx")   # the built-in sound sets a written song may play on
DEFAULT_SOUNDS = "bit"                                  # bitComposer's own: what it plays on unless a set or a game is named
OWN_VOICES = True                                       # on bitComposer's own set, the voices that stand for the vocabulary's game's samples
                                                        # (packs/bit_voices.py) in place of the first set's pools (packs/bit.py): on since
                                                        # they were heard as whole songs; off, the first set plays as it did
# The form's bounds, the tail and the fade are the performance's now (performance.Performance); these names stay for
# the bare performance's record: the writer's own constants, as the Song Checks had them.
MAX_BARS = 48
MIN_BARS = 12
TAIL_BARS = 4
FADE = 3.0


def sound_set(pack: str | None, rng: random.Random) -> str:
    """The sound set a written song plays on: the one named, else bitComposer's own ("random", "none" and the chip
    palette have no SNES samples to write on; the four styled sets are Classic's, and a written song takes one only by
    name). `rng` is kept for the signature's sake: the default is not drawn."""
    return pack if pack in SOUND_SETS else DEFAULT_SOUNDS


def pack_sounds(pack_file) -> tuple[str, set]:
    """An imported pack's samples as the sound set: its voices registered, its samples' loudness known to the writer;
    (the pack's name, its own sample ids)."""
    import json
    from pathlib import Path
    from .packs.packfile import load_pack_file
    from .translate import rhythm
    name = load_pack_file(str(pack_file))
    data = json.loads(Path(pack_file).read_text(encoding="utf-8"))
    rhythm.set_loudness(rhythm.load_loudness(Path(pack_file).parent))
    return name, set(data.get("samples") or {})


def compose_written(vocabulary: str = vocabularies.DEFAULT, pack: str | None = None, seed: int | None = None, carry_theme: bool | None = None,
                    band_returns: bool | None = None, pack_file=None, performance: Performance | None = None) -> dict:
    """One song from a vocabulary (shipped, the library's, or an imported pack's): {"score", "title", "seed", "sounds",
    "vocabulary", "info", "plan"}; the score renders through the SNES back end (`spc.convert.render`). The sounds: the
    built-in set `pack` names, the imported pack `pack_file` names, else an imported pack's own samples for its own
    vocabulary, else for the library's vocabulary the samples of the game each song's band is taken from (own_game,
    below), else bitComposer's own (`bit`). A seed names one song; without one, a seed is drawn. The
    `performance` is the player's unless given (Performance.none() is the writer bare); `carry_theme` and
    `band_returns` override its two switches where not None."""
    seed = random.randrange(1, 1_000_000) if seed is None else int(seed)
    perf = (performance or Performance.player()).asking(carry_theme, band_returns)
    rng = random.Random(f"written:{seed}")
    own = set()
    if pack_file is None and pack not in SOUND_SETS and vocabularies.pack_name(vocabulary):
        from .packs.library import pack_file as library_pack_file
        pack_file = library_pack_file(vocabularies.pack_name(vocabulary))
    if pack_file is not None:
        sounds, own = pack_sounds(pack_file)
    else:
        sounds = sound_set(pack, rng)
    table = PACKS[sounds]
    if pack_file is None and sounds == DEFAULT_SOUNDS and OWN_VOICES:
        from .packs import bit_voices
        table, own = bit_voices.use()
    models = vocabularies.load(vocabulary)
    label = vocabularies.label(vocabulary)
    from .translate import harmony, whole
    chosen = {"sounds": sounds, "table": table}

    def own_game(plan):
        """The library's song on its own game's samples. The library's vocabulary is counted over every game read, and
        a song written from it takes its band from one song of one of them (the balance token) and names that game's
        samples: on bitComposer's voices, which stand for the default vocabulary's game's, a part of another game found
        no voice of its own (none of Mega Man X's 95) and took whichever sat in its register. Once the plan says which
        song the token is of, the pack that stands for that song is the sound set; where no pack here does (the game
        deleted, its songs kept) the song keeps bitComposer's voices. The plan's log says which."""
        from .packs import library
        from .packs.packfile import PackError
        path = library.pack_of_song(getattr(plan, "token_song", None))
        if path is not None:
            try:
                name, ids = pack_sounds(path)
            except (PackError, OSError, ValueError) as e:
                plan.log.append(f"sounds: the pack of the balance's song's game could not be loaded ({e}); bitComposer's own voices")
            else:
                chosen.update(sounds=name, table=PACKS[name])
                plan.log.append(f"sounds: {name}, the pack that stands for the balance's song: its game's own samples")
                return PACKS[name], ids, name
        else:
            plan.log.append("sounds: no pack here stands for the balance's song; bitComposer's own voices")
        return None

    follows = pack_file is None and pack not in SOUND_SETS and vocabulary == vocabularies.LIBRARY   # no sounds named: each song its game's
    echo = ((lambda plan: performance_mod.echo_for(plan, seed, models, chosen["table"].get("habits") or {})) if perf.echo == "song"
            else None if perf.echo == "off" else perf.echo)
    out = whole.compose(models, table, own, sounds, seed, game=label, title=f"{label} {seed}", max_bars=perf.max_bars,
                        min_bars=perf.min_bars, tail_bars=perf.tail_bars, themed=perf.themed, band_returns=perf.band_returns, read=False,
                        fade=perf.fade, loops=perf.loops, echo=echo, sounds=own_game if follows else None)
    sounds = chosen["sounds"]
    p, score = out["plan"], out["score"]
    done = performance_mod.perform(out, perf, models, seed)
    key = f"{harmony.NAMES[p.tonic]} {p.mode}"
    scale = "major" if p.mode == "major" else "natural_minor"   # the name the title's moods are kept under (round 185: the key's own
    title = names.song_title(scale, rng=rng, sound=sounds, tempo=_tempo_word(p.bpm))[:names.MAX_TITLE]   # name, "A minor", found no mood)
    score.title = title
    layout = [None] * sum(p.voices[r] for r in out["first"])     # the window's channel names: each voice's part ("layout:" as Classic writes it)
    for role, start in out["first"].items():
        for v in range(p.voices[role]):
            layout[start + v] = role if v == 0 else f"{role} {v + 1}"
    if vocabulary == vocabularies.DEFAULT:
        source = "Written by bitComposer"
    elif vocabulary == vocabularies.LIBRARY:
        source = f"Written by bitComposer from your library ({vocabularies.songs(vocabulary)} songs)"
    else:
        source = f"Written by bitComposer from {label}'s songs"
    score.message = [f"{title} - {key} - {p.bpm:.0f} BPM - form {p.letters}",
                     "layout: " + ", ".join(x or "" for x in layout),
                     f"{source} on {'its own sounds' if sounds == DEFAULT_SOUNDS else 'the ' + sounds + ' sounds'} (seed {seed}; docs/IDIOM.md): the band, the figures, the tune and its",
                     "balance drawn from a vocabulary of counted habits, none of any song's notes.",
                     performance_mod.describe(perf, out["echo"], done)] + list(score.message or [])[3:]
    info = {"title": title, "key": key, "tempo": int(round(p.bpm)), "form": p.letters, "bars": p.bars, "band": list(p.band),
            "seconds": int(round(score.seconds)), "vocabulary": label, "sounds": sounds, "seed": seed,
            "carry_theme": perf.themed, "band_returns": perf.band_returns, "performance": perf.name,
            "echo": out["echo"]["delay"] if out["echo"] else None, "vibrato": done["vibrato"], "bends": done["bends"]}
    return {"score": score, "title": title, "seed": seed, "sounds": sounds, "vocabulary": vocabulary, "info": info, "plan": p,
            "written": out["written"]}


def _tempo_word(bpm: float) -> str:
    return "slow" if bpm < 95 else "fast" if bpm >= 140 else "medium"
