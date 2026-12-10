"""The render of a whole written song (phase 4 of docs/IDIOM.md): a plan and
its written parts made into a score on a sound set's samples. The account
of the whole path, plan first, is plan.py's.

Before the parts are written, each part's sample is chosen (samples_for:
the token song's own sample where the set has it, else the best of the
part's pool for its register and speed, best_sample; a layered part's pair,
pair_for and counter_pair_for), and with it the register each voice is
written in (bound_of, voice_bounds, second_register): a voice writes where
the game plays its sample. After the writing, each sample's shortest note
by the speed it was written at (floors_for, sample_floor).

The score (score_of) takes each note's level (note_level: the part's share
of the song's loudest part, the section's level, a voice's own share), its
pan (pan_of, pan_at), whether it sends to the echo (sends_to_echo,
piece_sends), a kit hit's note and rate (kit_note_of, kit_rate_wall,
walled), each sample's envelope and loudness (sample_envelope,
sample_strike_and_body, heard_rms) and the song's master volume
(master_of). The echo itself is the vocabulary's echo word (echo_word) or
the sound set's habits (echo_of); measures.compose chooses between them.

Beside the score: each part alone as a module of its own (stems_of), and
the score read back by the readers on the plan's own beat (read_back), for
the measures.
"""
from __future__ import annotations
import math
import random
from collections import Counter

from .. import harmony, rhythm
from ..writer import scale_index, scale_pitch
from .. import roles as R

from . import plan as plan_mod, measures as measures_mod   # noqa: E402,F401  the package's other sections. measures is not used here and must stay:
# it is loaded here, while the package's `plan` still names the section; the package then gives that name to the function, and a
# measures loaded after that would take the function for the section


# --- the rendering: the written notes on the pack's samples, through the converter's back end ---

REACH = 7                             # semitones a part's top may sit above the best pool sample's game-played range before the pack's
                                      # other tonal samples are tried for it


SPEED_WEIGHT = 3                      # a sample's score loses this a note a second the part's fastest bar runs past the sample's fastest in the game


def builtin_profile(rid: str, pack: str | None = None) -> dict | None:
    """A built-in voice's profile (packs.profile: its range, speed and floor, set for the voice itself), the stand-in for
    the tables' answers about a game's own sample where the sample is a built-in voice (phase 6). `rid` is the id as the
    pool gives it, the set's prefix stripped ("harp" of "ffvi_harp"), so the set's name `pack` puts it back. Before it,
    a written song on a built-in set drew every part's voice at random from its pool: the vocabulary names samples by
    the game's ids, the pool's voices carried none, and the fit found nothing to score."""
    from ...packs import profile
    return (profile(f"{pack}_{rid}") if pack else None) or profile(rid)


def sample_speed(models, rid: str, rng: random.Random, pack: str | None = None) -> tuple[float, float] | None:
    """How fast the game plays a sample, notes a second (the sample_speeds table's class tops): a song's fastest bars on
    it, drawn (a song plays a pad at eight notes a second where most hold it), and the fastest bars of any song; a
    built-in voice's own speed for both; None unknown."""
    t = (models or {}).get("sample_speeds")
    if t is None or t.songs.get((rid,), 0) == 0:
        prof = builtin_profile(rid, pack)
        return (prof["speed"], prof["speed"]) if prof else None
    top = lambda c: float(c) if c != "faster" else 48.0   # noqa: E731
    drawn = t.draw((rid,), rng, floored=False, floor_k=plan_mod.PLAN_FLOOR)
    return top(drawn), max(top(c) for c in (t.votes.get((rid,)) or {drawn: 1}))


def written_speed(plan: plan_mod.Plan, written: dict, role: str, voices: set | None = None) -> float:
    """A written part's fastest bar, notes a second, over its voices (`voices`: a set of voice indices, all without)."""
    if role not in written:
        return 0.0
    counts = Counter((n[3], int(n[0] // plan_mod.METER)) for n in written[role].notes if voices is None or n[3] in voices)
    return max(counts.values(), default=0) * plan.bpm / (60.0 * plan_mod.METER)


def floors_for(plan: plan_mod.Plan, written: dict, samples: dict, models: dict | None, pack_name: str, rng: random.Random) -> dict:
    """Each chosen sample's note floor (sample_floor) under the speed class of the fastest written voice playing it, drawn
    on a stream of its own once the parts are written (round 36). The plan's drawn speed (part_speeds) fits the sample;
    the figures decide what the part then plays, and a part drawn at 6 a second that writes sixteenths at 120 BPM plays
    8: its floor must follow the notes it has, not the class it was fitted under, or a medium-class floor of 240 ms sits
    on 125 ms sixteenths."""
    raw = lambda n: n[len(pack_name) + 1:] if n.startswith(pack_name + "_") else n   # noqa: E731
    fastest = {}
    for key, chosen in samples.items():
        if not isinstance(chosen, tuple):
            continue
        role, _, which = key.partition(":")
        beside = {v for v, w in enumerate(plan_mod.layers_of(plan, role), start=1) if not w.startswith("doubling")}
        owned = {v for v in range(1, plan.voices.get(role, 1)) if f"{role}:{v}" in samples}   # on their own token sample (round 70)
        if which.split(":")[0].isdigit():                   # a voice beside the line, or one of its stretches (`role:v:stretch:i`, round 184:
            voices = {int(which.split(":")[0])}             # a stretch's sample had its floor at the line's speed)
        elif which == "second":
            voices = beside - owned
        else:
            voices = {0} | ({v for v in range(1, plan.voices.get(role, 1))} - beside - owned)
        fastest[chosen[0]] = max(fastest.get(chosen[0], 0.0), written_speed(plan, written, role, voices))
    return {name_: sample_floor(models, raw(name_), rng, speed if written else None, pack=pack_name) for name_, speed in fastest.items()}


def sample_floor(models, rid: str, rng: random.Random, speed: float | None = None, pack: str | None = None) -> float:
    """The shortest note the game plays a sample at, in seconds (the sample_lengths table's class top); 0 unknown. `speed`:
    the fastest bar of the part playing it, notes a second: the floor is drawn under the sample's speed class (round 36),
    a fast part taking a fast song's floor. A floor drawn by the sample alone had taken a slow song's 120 ms for Whole 02's
    string pad at sixteenths, raising the notes round 35 had shortened to 50 ms back past where they were."""
    t = (models or {}).get("sample_lengths")
    if t is None or t.songs.get((rid,), 0) == 0:
        prof = builtin_profile(rid, pack)
        return prof["floor"] if prof else 0.0
    context = (rid, rhythm.speed_tier(speed)) if speed is not None else (rid,)
    drawn = t.draw(context, rng, floored=False, floor_k=plan_mod.PLAN_FLOOR)
    return (float(drawn) if drawn != "long" else 400.0) / 1000.0


def attack_for(models: dict | None, role: str, rng: random.Random, log: list) -> str | None:
    """The attack class the attacks word gives a part (round 73): "struck" or "sustaining", drawn under the part on its
    own stream; None without the word, and the pool rule then weighs range and speed alone. FFVI's tunes sustain in 63
    of 66 songs; a built-in set's keys had taken 6 of 10 default tunes by range and speed alone."""
    t = (models or {}).get("attacks")
    t = t.table if hasattr(t, "table") else t
    if t is None:
        return None
    cls = t.draw((role,), rng, floored=False, floor_k=plan_mod.PLAN_FLOOR)
    log.append(f"{role}'s attack (attacks): {cls}")
    return cls


def best_sample(ranges, names: list, register: tuple, rng: random.Random, raw, others: list = (), speed: float = 0.0, models: dict | None = None,
                drawn: dict | None = None, role: str | None = None, pack: str | None = None, attack: str | None = None) -> str:
    """The sample for a part's register and speed: of the pool's samples (`names`, repeated by their share), one the game
    plays as fast as the part's fastest bar (the sample_speeds table) whose game-played range (the ranges table, by the
    pack's own sample id, `raw(name)`) covers the register best, the part's top weighing most; when none of the pool
    reaches the register's top within REACH or none plays this fast, the pack's other tonal samples (`others`) are
    tried; then one some song plays this fast in its fastest bars; where none does, the speed's excess over the
    game's fastest ever on the sample weighs against the range's fit (SPEED_WEIGHT a note a second); the pool's share
    decides a tie. Never a random one: a sample pushed far above where the game played it
    turns shrill (8 to 10 % of written notes had sat over an octave above the recording against FFVI's 0 to 2 %; the
    fit had asked only that the register's centre lie near the range, and by the pack's prefixed names it had found no
    range at all and drawn at random), and a slow-attack pad played at sixteenths never reaches its body (Song Check
    14's Whole 02: FFVI plays that pad under six notes a second; the part ran at eight). With `attack` (the attacks
    word's class, round 73) a built-in voice of the other class stands down wherever one of the class is there to
    choose; a pack's own samples carry no profile and are not sorted by it."""
    if attack:
        def same(name):
            prof = builtin_profile(raw(name), pack)
            return prof is None or bool(prof.get("struck")) is (attack == "struck")
        names = [n for n in names if same(n)] or list(names)
        others = [n for n in others if same(n)] or list(others)

    def score(name):
        rid = raw(name)
        if ranges is not None and ranges.songs.get((rid,), 0):
            lo, hi = (int(x) for x in ranges.draw(range_context(rid, role), rng, floored=False, floor_k=plan_mod.PLAN_FLOOR).split("-"))
        else:
            prof = builtin_profile(rid, pack)           # a built-in voice: its own range (phase 6)
            if prof is None:
                return None
            lo, hi = prof["range"]
        if drawn is not None:
            drawn[rid] = (lo, hi)
        a, b = register
        fastest = sample_speed(models, rid, rng, pack)       # the part's fastest bar against the sample's fastest in the game
        slow = max(0.0, speed - fastest[0]) if fastest is not None else 0.0     # past a song's fastest on it
        ever = max(0.0, speed - fastest[1]) if fastest is not None else 0.0     # past any song's
        return max(0, min(b, hi) - max(a, lo)) - 2 * max(0, b - hi) - max(0, lo - a), hi, slow, ever

    def scored(pool):
        return [(s, n) for s, n in ((score(n), n) for n in pool) if s is not None]

    def choose(cands):
        """The best of the candidates, in three reaches: among those overlapping the register that a song of the game
        plays this fast, by the fit; else among those some song plays this fast in its fastest bars; else by the fit
        less the speed's excess over the game's fastest ever on the sample. (reach 2, 1 or 0, value, names at it)."""
        for reach, held in ((2, lambda s: s[0] > 0 and s[2] == 0), (1, lambda s: s[0] > 0 and s[3] == 0)):
            fitting = [(s, n) for s, n in cands if held(s)]
            if fitting:
                best = max(s[0] for s, _ in fitting)
                return reach, best, [n for s, n in fitting if s[0] == best]
        value = lambda s: s[0] - SPEED_WEIGHT * s[3]   # noqa: E731
        best = max(value(s) for s, _ in cands)
        return 0, best, [n for s, n in cands if value(s) == best]

    known = scored(names)
    if not known:
        return rng.choice(names)
    got, best, top = choose(known)
    reach = max(s[1] for s, _ in known)
    if others and (register[1] - reach > REACH or got < 2):
        wider = scored([n for n in others if n not in names])
        if wider:
            got2, best2, top2 = choose(wider)
            if (got2, best2) > (got, best):
                top = top2
    return rng.choice(top)


def _sounds_text(sounds) -> str:
    """A sounded share for a log: one share, or the gap_sounds word's by gap class."""
    if isinstance(sounds, dict):
        return " ".join(f"{g} {sounds[g]:.1f}" for _, g in rhythm.GAP_CLASSES if g in sounds)
    return f"{float(sounds):.2f}"


def second_register(plan: plan_mod.Plan, role: str) -> tuple:
    """The register of a layered part's first voice beside the line, as write() gives it: the part's at the layer word's
    offset (apart), or the part's own (alternating)."""
    low, high = plan.registers[role]
    for w in plan_mod.layers_of(plan, role):
        rel = plan_mod.layer_of({"layer": w})
        if rel[0] != "doubling":
            offset = rel[1] if rel[0] == "apart" else 0
            return (max(24, low + offset), min(100, high + offset))
    return (low, high)


def voice_bounds(plan: plan_mod.Plan, role: str, word: str, played: tuple | None) -> tuple:
    """The span a voice beside the line is written in (round 70): the line's own span (plan.bounds, where the line is
    written) at the layer word's offset (apart: its semitones; alternating: none), bounded by the range the game plays
    the voice's sample over (`played`: the sample's whole ambitus, bound_of's rules), the offset span alone where the
    word knows nothing of the sample. Round 69 measured Whole 166's four extra accompaniment voices, drawn "doubling
    -4, apart -8, apart +8, apart +8", at a median -3, 0, 0 and 0 semitones from the line: every apart voice had been
    folded into one `:second` bound, the first extra voice's sample's home band, which was the line's own."""
    rel = plan_mod.layer_of({"layer": word})
    offset = rel[1] if rel[0] == "apart" else 0
    low, high = plan.bounds[role] if role in plan.bounds else plan.registers[role]
    wanted = (max(24, low + offset), min(100, high + offset))
    if played is not None and (wanted[1] < played[0] or wanted[0] > played[1]):   # wholly outside the sample's range: its nearest
        span = min(wanted[1] - wanted[0], played[1] - played[0])                   # edge, the span's width kept
        return (played[0], played[0] + span) if wanted[1] < played[0] else (played[1] - span, played[1])
    return bound_of(played, wanted)


def range_context(rid: str, role: str | None) -> tuple:
    """The ranges word's context for a sample as a part plays it (round 55: by the sample and the part, the sample alone where
    no part is named or the table knows no songs of the pair, which the draw's back-off handles)."""
    return (rid, role) if role else (rid,)


def reaches(ranges, rid: str, register: tuple, rng: random.Random, drawn: dict | None = None, role: str | None = None) -> bool:
    """Whether a sample's game-played range (the ranges table) comes within REACH of a register at both ends; True where
    the table knows nothing of the sample. `drawn`: a dict the drawn range is kept in by the sample's id (the register the
    voice is then written in, bound_of)."""
    if ranges is None or ranges.songs.get((rid,), 0) == 0:
        return True
    lo, hi = (int(x) for x in ranges.draw(range_context(rid, role), rng, floored=False, floor_k=plan_mod.PLAN_FLOOR).split("-"))
    if drawn is not None:
        drawn[rid] = (lo, hi)
    if min(hi, register[1]) - max(lo, register[0]) >= plan_mod.MIN_SPAN:   # the voice is then written in the overlap (bound_of): a planned
        return True                                             # register wider than any one song's range (the counter's 48-88) fits
    return register[1] - hi <= REACH and lo - register[0] <= REACH


def bound_of(played: tuple | None, planned: tuple) -> tuple:
    """The register a voice is written in: where the game plays the sample chosen for it (`played`, the ranges word's
    drawn range), within the part's planned register where the two overlap; the sample's range alone where they do not;
    a sliver widened to MIN_SPAN inside the sample's range; the planned register where the word knows nothing of the
    sample. Round 34: the register used to come first and the sample was found for it after the writing, so three rules
    (the span a voice beside a line wrote in, the bass's floor plus REACH, the reach check) and a fold covered the seam,
    and the bass line still wrote 24 % of its notes past its sample's widest band, the melody 2 %."""
    if played is None:
        return tuple(planned)
    lo, hi = max(played[0], planned[0]), min(played[1], planned[1])
    if hi < lo:
        return tuple(played)
    if hi - lo < plan_mod.MIN_SPAN:
        centre = (lo + hi) / 2
        lo = int(max(played[0], min(centre - plan_mod.MIN_SPAN / 2, played[1] - plan_mod.MIN_SPAN)))
        hi = int(min(played[1], lo + plan_mod.MIN_SPAN))
    return (int(lo), int(hi))


def pair_for(models: dict | None, role: str, own: set, rng: random.Random) -> tuple | None:
    """The game's own pair of samples for a layered part (layer_samples), drawn from the part's pairs alone and only
    where the pack holds both: (line's, second's) as the pack's own ids; None otherwise. A pair drawn from another
    part's (a counter-line with no pairs of its own took an accompaniment's) or applied by halves (the pack lacking the
    line's sample, the second's taken anyway) had put a bass sample an octave and a half above where the game plays it
    (Song Check 17's Whole 22, Whole 24)."""
    t = (models or {}).get("layer_samples")
    if t is None:
        return None
    t = t.table if hasattr(t, "table") else t
    if t.songs.get((role,), 0) == 0:
        return None
    pair = t.draw((role,), rng, floored=False, floor_k=plan_mod.PLAN_FLOOR, min_songs=plan_mod.PLAN_SONGS).split()
    if len(pair) == 2 and pair[0] == pair[1]:
        return ("same", "same")                             # one sample for both voices: the second takes the line's, whatever the pack gave it
    return (pair[0], pair[1]) if len(pair) == 2 and pair[0] in own and pair[1] in own else None


def counter_pair_for(models: dict | None, tune: str, own: set, ranges, register: tuple, rng: random.Random, drawn: dict | None = None) -> tuple | None:
    """The counter-line's sample beside the tune's where it plays another (counter_pairs): drawn once a song under the
    tune's sample (the pack's id) from the table's distribution as a plan draw sees it (the tune's context mixed with its
    back-off, the counter's sample over all tunes, the part's level still a count), restricted to the samples that fit:
    ones the pack holds, not the tune's own, reaching the register the counter was written in (reaches, as pair_for checks
    a layered part's pair). (the sample, "tune" where the game pairs it with this tune sample or "part" where it plays it
    as a counter against other tunes only, what was passed over and why), the sample and level None where nothing counted
    fits (the pool rule by register and speed is the last fallback then), all three None without the table or its units.
    A draw refused at the first misfit had left the table for the rule in eight songs of ten (a sample the pack lacks, or
    one drawn range short of the register); the rule had given Whole 28's counter sdbd05ab4d5 beside a tune on sf89f5aedfd
    at a 0.28 chance, a sample 4.2 dB louder in its body and nearly twice as bright, which FFVI never plays as a counter
    against another tune sample; FFVI's partners for that tune sample are sfd6accf98a four times in ten and s256b199ccf
    three (round 30)."""
    t = (models or {}).get("counter_pairs")
    if t is None:
        return None, None, None
    t = t.table if hasattr(t, "table") else t
    if t.songs.get((R.COUNTER,), 0) == 0:
        return None, None, None
    weights = t.weights((R.COUNTER, tune), floor_k=plan_mod.PLAN_FLOOR, min_songs=plan_mod.PLAN_SONGS)
    passed, fitting = {}, {}
    for sid, w in weights.items():                          # the pack and the tune's own first: no stream spent on them
        if sid not in own:
            passed.setdefault("not in the pack", []).append(sid)
        elif sid == tune:
            passed.setdefault("the tune's own", []).append(sid)
        elif not reaches(ranges, sid, register, rng, drawn, R.COUNTER):
            passed.setdefault(f"out of reach of {register[0]}-{register[1]}", []).append(sid)
        else:
            fitting[sid] = w
    over = [f"{' '.join(sids)} {why}" for why, sids in passed.items()]
    if not fitting:
        return None, None, over
    sid = rng.choices(list(fitting), weights=list(fitting.values()))[0]
    fine = t.votes.get((R.COUNTER, tune), {}) if t.songs.get((R.COUNTER, tune), 0) >= plan_mod.PLAN_SONGS else {}
    return sid, "tune" if sid in fine else "part", over


def _weighted(rng: random.Random, options: list, weights: list):
    """One of the options by their weights."""
    x = rng.random() * sum(weights)
    for o, w in zip(options, weights):
        x -= w
        if x < 0:
            return o
    return options[-1]


def wide_enough(models: dict | None, rid: str, played: tuple | None, role: str, log: list, pack: str | None = None) -> tuple | None:
    """A chord part's home band (the ranges word's draw) where it is at least MIN_SPAN wide, else the sample's whole played
    range (sample_ambitus) in its place (round 53): a song that strikes a sample at one pitch had bound a three-voice
    accompaniment to that pitch for 45 bars. A sample the game only ever plays at one pitch (a drum sample as a rhythmic
    chord part, FFVI's accompaniment in 0.08 of songs) keeps its one pitch: that is how the game plays it."""
    if played is None or played[1] - played[0] >= plan_mod.MIN_SPAN:
        return played
    whole_range = ambitus_of(models, rid, pack=pack)
    if whole_range is None or whole_range == tuple(played):
        return played
    log.append(f"{role}'s home band on {rid} {played} is under {plan_mod.MIN_SPAN} semitones: bound by the sample's whole range {whole_range}")
    return whole_range


def part_sample_for(models: dict, role: str, speed: float | None, own: set, rng: random.Random, log: list) -> str | None:
    """The sample the part_samples word gives a part (round 42): drawn under the part and the speed class of its fastest
    bar (the table backs off to the part alone) from the word's shares over the samples the pack holds (round 45: a
    sample the pack lacks gives its share to the others, as an echo's empty source does); None, logged, where the pack
    holds none of the word's samples, and the pool rule then chooses."""
    t = models["part_samples"]
    t = t.table if hasattr(t, "table") else t
    ctx = (role, rhythm.speed_tier(speed)) if speed else (role,)
    held = sorted(o for o in t.vocabulary if o in own)   # round 45: the word's shares over the samples the pack holds (a draw the pack
    if not held:                                         # could not serve had fallen to the pool rule in 25 of 45 plans, the pack holding
        log.append(f"{role}'s samples (part_samples): none in the pack; the pool rule chooses")   # 0.86 of the word's mass a part)
        return None
    weights = [t.p(o, ctx) for o in held]
    return _weighted(rng, held, weights) if sum(weights) > 0 else rng.choice(held)


def ambitus_of(models: dict | None, rid: str, rng: random.Random = None, pack: str | None = None) -> tuple | None:
    """The whole range the game ever played a sample over (sample_ambitus, round 43): the lowest low and the highest high
    of the word's outcomes for it, not one song's draw. A tune's register is its balance token's (one song's ambitus,
    20 semitones at FFVI's median), and a bound drawn from another song's ambitus and cut against it had left the
    tune the overlap of two songs' ranges (Whole 38: 76-84 of a planned 76-92); the sample's wall is where the game
    took it at all. None without the word, or for a sample it has no song for."""
    t = (models or {}).get("sample_ambitus")
    t = t.table if hasattr(t, "table") else t
    if t is None or not t.songs.get((rid,), 0):
        prof = builtin_profile(rid, pack)               # a built-in voice: its whole range is where it sounds right
        return prof["range"] if prof else None
    spans = [tuple(int(x) for x in o.split("-")) for o in t.votes.get((rid,), {})]
    if not spans:
        return None
    return min(lo for lo, _ in spans), max(hi for _, hi in spans)


def samples_for(plan: plan_mod.Plan, pack: dict, own: set, pack_name: str, rng: random.Random, models: dict | None = None) -> dict:
    """Each part's sample from the pack's pools: {role: (voice name, ITSample)}; the drums' kit {piece: (name, ITSample)}.
    `own`: the pack file's own sample names (registered as pack_name_voice), the rest built-in voices. With the pack's
    ranges table, a pitched part takes a sample of its pool the game played in the part's register (the pool's own
    weights among those), fitted for speed to the part's drawn fastest bar (part_speeds); the pool's draw where none is
    known to fit. Chosen BEFORE the writing (round 34): the range drawn for the chosen sample is the register the voice
    is then written in (plan.bounds, bound_of), so every voice plays where the game plays its sample. The sample had
    come after the writing, fitted to the written notes' speed, and three rules with a fold had covered the seam."""
    from ...instruments import _make_sample
    from ... import samples as samples_mod
    viewed, untuned = [], []                                # kit voices played as pitched instruments, with and without a tonal reading

    def make(name, tonal=False):
        """A sample by its name; `tonal`: for a pitched voice. A kit voice of the pack given to a pitched voice (the token
        song's own sample for the part) plays by its tonal reading where the pack carries one (round 119): tuned by the kit's
        convention, every piece at KIT_NOTE as recorded, Battle Theme's guitar had sounded a minor third under every note
        written for it, and unlooped."""
        voice = f"{pack_name}_{name}" if name in own else name
        if tonal and samples_mod.is_percussion(voice):
            view = samples_mod.tonal_view(voice)
            if view is not None:
                sample = _make_sample(view)
                sample.tonal_view = True                    # the kit voice's other face: an instrument of its own in the song (score_of)
                if name not in viewed:
                    viewed.append(name)
                return name, sample
            if name not in untuned:
                untuned.append(name)
        return name, _make_sample(voice)
    voices = pack["voices"]
    ranges = (models or {}).get("ranges")
    out, drawn = {}, {}                                     # drawn: each sample's range as the fit drew it, by the pack's id
    kind = plan.extras.get(R.COUNTER, {}).get("sample")   # the counter-line's sample relation to the tune's (counter_samples), where drawn
    for role in sorted(plan.band, key=lambda r: r == R.COUNTER):   # the counter last: its sample is the tune's, or another
        if role == R.DRUMS:
            out[role] = {piece: make(name) for piece, name in (voices.get("drums") or {}).items()}
            given_kit = plan.extras.get(R.DRUMS, {}).get("kit") or {}   # the token song's own kit (round 63), slot by piece letter, where
            taken, tonal, off_rate = [], [], []                         # the pack holds the sample; a tonal one is struck where the game struck
            for letter, sid in given_kit.items():                       # it (round 75, kit_note_of), not at the kit's one note
                slot = plan_mod.KIT_SLOT.get(letter)
                if not slot or sid not in own:
                    continue
                out[role][slot] = make(sid)
                taken.append(f"{slot} {sid}")
                if slot == "hihat" and "open_hihat" in out[role]:
                    out[role]["open_hihat"] = make(sid)
                second = plan_mod.kit_second(plan, slot)    # the letter's second sample (round 99), its own slot name
                if second and second.get("sample") in own:
                    slot2 = slot + plan_mod.SECOND_SLOT
                    out[role][slot2] = make(second["sample"])
                    taken.append(f"{slot2} {second['sample']} ({second['share']:.2f} of the {letter} hits)")
                    if not samples_mod.is_percussion(f"{pack_name}_{second['sample']}"):
                        plan.extras.setdefault(R.DRUMS, {}).setdefault("tonal_slots", set()).add(slot2)
                if plan_mod.kit_piece_tuned(plan, slot):           # a tuned slot's moved rate stays inside the game's rates for the
                    wall = kit_rate_wall(models, sid, letter)       # sample as this piece (round 88), read before any note is placed
                    if wall is not None:
                        plan.extras.setdefault(R.DRUMS, {}).setdefault("kit_rate_walls", {})[letter] = wall
                if not samples_mod.is_percussion(f"{pack_name}_{sid}"):
                    pitch, rate = plan_mod.kit_piece_pitch(plan, slot), plan_mod.kit_piece_rate(plan, slot)
                    degree, hold = plan_mod.kit_piece_degree(plan, slot), plan_mod.kit_piece_hold(plan, slot)
                    plan.extras.setdefault(R.DRUMS, {}).setdefault("tonal_slots", set()).add(slot)   # the writer holds such a piece as the game does (round 77)
                    tonal.append(f"{letter} {sid}" + (f" struck at {degree[0]}{degree[1]:+d} of the key, {kit_note_of(plan, slot, sid, out[role][slot][1], pack_name):.0f} here" if degree is not None
                                                      else f" struck at {pitch}" if pitch is not None else f" struck {rate - 60:+d} semitones from the recording" if rate is not None
                                                      else " at the recording's own pitch") + (f", held {hold:.2f} beats" if hold else ""))
                else:
                    rate = plan_mod.kit_piece_rate(plan, slot)   # a percussion piece's struck rate (round 78), as a note: 60 as recorded
                    if rate is not None and (rate != 60 or plan_mod.kit_piece_tuned(plan, slot)):
                        off_rate.append(f"{letter} {sid} {rate - 60:+d} semitones" + (f", tuned: {kit_note_of(plan, slot, sid, out[role][slot][1], pack_name) - 48:+.0f} in this key" if plan_mod.kit_piece_tuned(plan, slot) else ""))
            if taken:
                plan.log.append("kit samples from the balance's song: " + ", ".join(taken))
            if tonal:
                plan.log.append("kit pieces on the balance's song's tonal samples, played where the game struck them: " + ", ".join(tonal))
            if off_rate:
                plan.log.append("kit pieces struck off the recording's rate, played at the game's: " + ", ".join(off_rate))
            continue
        pool = plan_mod.POOLS.get(role)
        if role == R.BASS:
            pool = plan_mod.BASS_POOLS.get(plan.weights.get(R.BASS, "half"), "bass_medium")
        elif role == R.ACCOMP:
            pool = "arp" if plan.extras.get(R.ACCOMP, {}).get("motion") == "arpeggiated" else "harmony"
        names = list(voices.get(pool) or voices.get("harmony") or voices.get("lead"))
        raw = lambda n: n[len(pack_name) + 1:] if n.startswith(pack_name + "_") else n   # noqa: E731  the pack's own id, as the ranges table names it
        drums = {raw(n) for n in (voices.get("drums") or {}).values()}
        tonal = sorted(n for n in own if n not in drums)
        register = plan.registers.get(role)
        given = plan.token_samples.get(role)                # the token song's own instrument for the part (round 60), where the pack holds it
        if given and given in own:
            out[role] = make(given, tonal=True)
            if ranges is not None and ranges.songs.get((given,), 0):   # the pooled draw stays on the stream; the token's own range stands
                drawn[given] = tuple(int(x) for x in ranges.draw(range_context(given, role), rng, floored=False, floor_k=plan_mod.PLAN_FLOOR).split("-"))
            own_range = plan.sample_ranges.get(role)         # in its place where the token carries it (round 86)
            if own_range:
                drawn[given] = tuple(own_range)
            plan.log.append(f"{role}'s sample {given}: the balance's song's own (its levels were counted on it)"
                            + (f", played {own_range[0]}-{own_range[1]} there" if own_range else ""))
        if role == R.COUNTER and kind and R.MELODY in out and role not in out:   # the counter beside the tune (round 29): on the tune's sample as the plan drew it
            if kind == "same":                              # (counter_samples: 18 of FFVI's 52 songs with both; the pool's own choice had given
                out[role] = out[R.MELODY]                   # 3 of 14, and 10 of 14 once the counter sat in the tune's register), else on another,
                continue                                    # chosen for where the counter was written, which is where the tune is
            tune = raw(out[R.MELODY][0])                    # by the pack's id: the pool names the sample with the pack's prefix and the pack's
            names = [n for n in names if raw(n) != tune] or names   # other tonal samples without it, and a name-for-name exclusion had let the
            tonal = [n for n in tonal if n != tune]         # rule give an "other" counter the tune's own sample under its other name
            if register:                                    # the game's own pair for the tune's sample (counter_pairs, round 30) before the
                sid, level, passed = counter_pair_for(models, tune, own, ranges, register, rng, drawn)   # pool rule: FFVI's counter sample is
                over = f" (passed over: {'; '.join(passed)})" if passed else ""                    # darker than the tune's in 17 pairs of 23
                if sid is not None:
                    out[role] = make(sid, tonal=True)
                    plan.log.append(f"counter's sample {sid}: " + (f"the game's pair under the tune's {tune}" if level == "tune"
                                                                    else "the counter's sample over all tunes") + f" (counter_pairs){over}")
                elif passed is not None:
                    plan.log.append(f"counter's sample by the pool rule for {register[0]}-{register[1]}: no counted pair fits{over}")
        if role not in out and role in rhythm.SAMPLE_PARTS and (models or {}).get("part_samples") is not None:
            sid = part_sample_for(models, role, plan.speeds.get(role), own, random.Random(f"whole:{plan.seed}:sample:{role}"), plan.log)   # the instrument
            # the game gives the part (round 42), on its own stream (round 56: on the render stream it moved with every draw before it)
            if sid is not None:
                out[role] = make(sid, tonal=True)
                if ranges is not None and ranges.songs.get((sid,), 0):
                    drawn[sid] = tuple(int(x) for x in ranges.draw(range_context(sid, role), rng, floored=False, floor_k=plan_mod.PLAN_FLOOR).split("-"))
        if role not in out:
            attack = attack_for(models, role, random.Random(f"whole:{plan.seed}:attack:{role}"), plan.log)   # the part's attack class (round 73), on its own stream
            out[role] = make(best_sample(ranges, names, register, rng, raw, tonal, speed=plan.speeds.get(role, 0.0), models=models, drawn=drawn, role=role,
                                         pack=pack_name, attack=attack)
                             if register else rng.choice(names), tonal=True)
            if register:
                fit = drawn.get(raw(out[role][0]))
                plan.log.append(f"{role}'s voice {out[role][0]} by the pool rule for {register[0]}-{register[1]} at {plan.speeds.get(role, 0.0):.1f} a second"
                                + (f": it plays {fit[0]}-{fit[1]}" if fit else ": nothing known of its range, drawn from the pool"))
        if register:
            played = drawn.get(raw(out[role][0]))
            own_range = plan.sample_ranges.get(role) if given and raw(out[role][0]) == given and role not in (R.MELODY, R.COUNTER) else None
            if own_range and own_range[1] - own_range[0] >= plan_mod.MIN_SPAN:   # the token song's own range for its own sample (round 86);
                played = tuple(own_range)                   # the voice is written where its token song played this very sample. A tune keeps
            elif role in (R.MELODY, R.COUNTER):             # round 43's wall: FFVI's tunes change sample mid-song, and the main sample's own
                # range had cut 9 of 30 written tunes under their token's ambitus; a tune's bound is the whole range the game took the sample over
                played = ambitus_of(models, raw(out[role][0]), pack=pack_name) or played
            else:
                played = wide_enough(models, raw(out[role][0]), played, role, plan.log, pack=pack_name)
            plan.bounds[role] = bound_of(played, register)
        stretches = plan.stretches.get(role)                # the line's instrument by stretch (round 91): each stretch's sample where the pack
        if stretches and register:                          # holds it, bound to the range the token song played it over; the line written over
            spans = plan_mod.stretch_bars(stretches, plan.bars, fit=not plan.form_own)   # the union of those ranges and folded into each in its bars (plan.fold_line)
            x = plan.extras.setdefault(role, {})
            x["stretch_spans"], x["stretch_bounds"], x["stretch_samples"] = spans, {}, {}
            for i, a, b in spans:
                sid, played_i, _ = stretches[i]
                if sid in own:
                    out[f"{role}:stretch:{i}"] = make(sid, tonal=True)
                    x["stretch_samples"][i] = sid
                if played_i:
                    x["stretch_bounds"][i] = bound_of(played_i, register)
            known = [stretches[i][1] for i, _, _ in spans if stretches[i][1]]
            if known:
                plan.bounds[role] = bound_of((min(r[0] for r in known), max(r[1] for r in known)), register)
            plan.log.append(f"{role}'s instrument by stretch (the balance's song's own): " + ", ".join(
                f"bars {a + 1}-{b} {stretches[i][0]}" + (f" {stretches[i][1][0]}-{stretches[i][1][1]}" if stretches[i][1] else "")
                + ("" if stretches[i][0] in own else " (not in the pack: the line's sample)") for i, a, b in spans)
                + f"; written over {plan.bounds[role][0]}-{plan.bounds[role][1]}")
        # a layered part apart: its line and its second voice on the game's own pair of samples (layer_samples) where the
        # pack holds both and each reaches its voice's register; else the second voice's sample by its own register and
        # speed, as the line's is chosen
        if any(not w.startswith("doubling") for w in plan_mod.layers_of(plan, role)) and role in plan.registers:
            reg2 = second_register(plan, role)
            pair = pair_for(models, role, own, rng)
            second = None
            given2 = (plan.layer_samples.get(role) or [""])[0]   # the token song's own sample for its voice beside the line (round 65)
            if given2 and given2 in own:
                second = make(given2, tonal=True)
                own2 = (plan.layer_ranges.get(role) or [None])[0]   # where the token song plays the second voice's sample (round 86)
                if own2:
                    drawn[given2] = tuple(own2)
                plan.log.append(f"{role}'s second voice's sample {given2}: the balance's song's own" + (f", played {own2[0]}-{own2[1]} there" if own2 else ""))
            elif pair == ("same", "same"):                  # FFVI gives one sample to both voices in half its layered chord parts
                second = out[role]
            elif pair is not None and reaches(ranges, pair[0], plan.registers[role], rng, drawn, role) and reaches(ranges, pair[1], reg2, rng, drawn, role):
                out[role] = make(pair[0], tonal=True)
                second = make(pair[1], tonal=True)
                plan.bounds[role] = bound_of(wide_enough(models, pair[0], drawn.get(pair[0]), role, plan.log, pack=pack_name), plan.registers[role])
            if second is None:
                second = make(best_sample(ranges, names, reg2, rng, raw, tonal, speed=plan.speeds.get(role, 0.0), models=models, drawn=drawn, role=role, pack=pack_name),
                              tonal=True)
            out[f"{role}:second"] = second
            plan.bounds[f"{role}:second"] = bound_of(wide_enough(models, raw(second[0]), drawn.get(raw(second[0])), f"{role}:second", plan.log, pack=pack_name), reg2)
        # each voice beyond the line on the token song's own sample for THAT voice (round 70), doubling or not, where the
        # pack holds it (`role:v`, score_of reads it first): the one `:second` sample had been the first extra voice's for
        # every voice beside the line, and a doubling voice had taken the line's whatever the token counted (163's
        # counter second at 2.5 on sfd6accf98a played at 1.0 on the line's sf89f5aedfd)
        taken_v = []
        for v, sid in enumerate(plan.layer_samples.get(role) or [], start=1):
            if sid and sid in own and v < plan.voices.get(role, 1):
                out[f"{role}:{v}"] = make(sid, tonal=True)
                taken_v.append(f"{v + 1} {sid}")
        if taken_v:
            plan.log.append(f"{role}'s voices beside the line on the balance's song's own samples: " + ", ".join(taken_v))
        for v, sts in enumerate(plan.layer_stretches.get(role) or [], start=1):   # a voice beside the line's instrument by stretch (round 92)
            if not sts or v >= plan.voices.get(role, 1):
                continue
            spans = plan_mod.stretch_bars(sts, plan.bars, fit=not plan.form_own)
            x = plan.extras.setdefault(role, {})
            x.setdefault("voice_stretch_spans", {})[v] = spans
            x.setdefault("voice_stretch_samples", {})[v] = {}
            for i, a, b in spans:
                if sts[i][0] in own:
                    out[f"{role}:{v}:stretch:{i}"] = make(sts[i][0], tonal=True)
                    x["voice_stretch_samples"][v][i] = sts[i][0]
            plan.log.append(f"{role}'s voice {v + 1} by stretch (the balance's song's own): " + ", ".join(
                f"bars {a + 1}-{b} {sts[i][0]}" + ("" if sts[i][0] in own else " (not in the pack: the voice's sample)") for i, a, b in spans))
        # an apart or alternating voice of an upper part written in its own span (round 70): the line's span at the layer
        # word's offset, within the whole range the game plays the voice's sample over
        if role in rhythm.UPPER and role in plan.bounds:
            spans = []
            for v, word in enumerate(plan_mod.layers_of(plan, role), start=1):
                if word.startswith("doubling"):
                    continue
                chosen = out.get(f"{role}:{v}") or out.get(f"{role}:second") or out[role]
                own_v = (plan.layer_ranges.get(role) or [])[v - 1] if out.get(f"{role}:{v}") and v - 1 < len(plan.layer_ranges.get(role) or []) else None
                played = tuple(own_v) if own_v else (ambitus_of(models, raw(chosen[0]), pack=pack_name) or drawn.get(raw(chosen[0])))   # the token's own (round 86)
                plan.bounds[f"{role}:{v}"] = voice_bounds(plan, role, word, played)
                spans.append(f"voice {v + 1} {plan.bounds[f'{role}:{v}'][0]}-{plan.bounds[f'{role}:{v}'][1]} ({word}, {raw(chosen[0])} {played[0]}-{played[1]})" if played
                             else f"voice {v + 1} {plan.bounds[f'{role}:{v}'][0]}-{plan.bounds[f'{role}:{v}'][1]} ({word})")
            if spans:
                plan.log.append(f"{role}'s voices beside the line at their offsets: " + ", ".join(spans))
    floors, fastest = {}, {}                                # each chosen sample's shortest note in the game (sample_lengths): a note's floor on
    for key, chosen in list(out.items()):                   # it, under the speed class of the fastest part it serves (round 36)
        if isinstance(chosen, tuple):
            fastest[chosen[0]] = max(fastest.get(chosen[0], 0.0), plan.speeds.get(key.split(":")[0], 0.0))
    for name_, speed in fastest.items():
        floors[name_] = sample_floor(models, raw(name_), rng, speed if plan.speeds else None, pack=pack_name)
    out["floors"] = floors
    from ... import score as score_mod
    plan.ceilings = {key: score_mod.pitch_ceiling(chosen[1].c5_speed) for key, chosen in out.items()   # what the SNES chip can play of each chosen
                     if isinstance(chosen, tuple) and getattr(chosen[1], "c5_speed", 0)}                # sample (round 120): the writing holds under it
    if plan.bounds:
        plan.log.append("written where the game plays each sample: " + ", ".join(f"{k} {lo}-{hi}" for k, (lo, hi) in plan.bounds.items()))
    if viewed:
        plan.log.append("the pack's kit voices played as pitched instruments by their tonal readings (round 119): " + ", ".join(viewed))
    if untuned:
        plan.log.append("the pack's kit voices given to pitched voices with no tonal reading, played by the kit's convention (their pitch unknown): "
                        + ", ".join(untuned))
    return out


def models_or_empty(models) -> dict:
    return models or {}


def echo_of(habits: dict, bpm: float, rng: random.Random) -> dict | None:
    """The echo as the pack's habits give it (score.of_song's reading of the generator's): None for a dry song."""
    from ...echo import ECHO_DELAYS, ECHO_WETNESS
    from ...score import ECHO_STEP, ECHO_WET
    chance = habits.get("echo", 0.0)
    if rng.random() >= float(chance or 0.0):
        return None

    def pick(weights, default):
        if isinstance(weights, dict):
            names = [k for k, w in weights.items() if w]
            return rng.choices(names, [weights[k] for k in names])[0] if names else default
        return weights if isinstance(weights, str) else default
    delay, wet = pick(habits.get("echo_delay"), "eighth"), pick(habits.get("echo_wet"), "normal")
    fb = habits.get("echo_feedback", 0.5)
    feedback = rng.uniform(*fb) if isinstance(fb, (list, tuple)) else float(fb)
    row_s = 60.0 / (bpm * 4)
    steps = max(1, min(15, round(ECHO_DELAYS.get(delay, 2) * row_s / ECHO_STEP)))
    return {"delay": delay, "seconds": steps * ECHO_STEP, "wet": ECHO_WETNESS.get(wet, 1.0) * ECHO_WET, "feedback": feedback}


def echo_word(models: dict | None, plan: plan_mod.Plan, rng: random.Random) -> dict | None:
    """The song's echo as the `echo` word gives it (round 70), drawn once on `rng` (compose: the song's own echo stream):
    {"delay": "80 ms", "seconds", "wet": the volume of full, "feedback", "sends": the parts that send, "dry": the parts
    that stay dry, "word": the outcome, "opposite": whether the word's song's echo volume has opposite signs on its two
    sides (the notes then send to an echo of -wet on the left and +wet on the right, the wide echo the converter plays
    as surround for a voice near the middle)}, or None for a dry song (no part sends, or the volume is nothing). The delay is
    the SNES chip's EDL step nearest the counted ms (ECHO_STEP, 1 to 15). None where the pack has no such word (echo_of, the
    sound set's habits, then stands)."""
    from ...score import ECHO_STEP
    word = (plan.extras.get("echo") or {}).get("word")       # the token song's own echo word (round 82): no draw, the same room as its kit
    if word is None and not (models or {}).get("echo"):
        return None
    outcome = word if word is not None else plan_mod._draw(models, "echo", (rhythm.ECHO_PART,), rng, plan.log)
    source = "balance" if word is not None else "echo"
    fields = outcome.split(":")
    if len(fields) < 5:
        return None
    volume, ms, feedback = float(fields[0]), float(fields[1]), float(fields[2])
    sends = sorted(set(fields[3].split("+")) - {"-", ""})   # lists: the echo is written into the song's JSON record
    dry = sorted(set(fields[4].split("+")) - {"-", ""})
    steps = max(1, min(15, round(ms / 1000 / ECHO_STEP)))
    marks = plan.extras.get(R.DRUMS, {}).get("kit_echo")
    if volume <= 0 or not (sends or marks):
        plan.log.append(f"echo ({source}): dry; the game's song sent nothing" + (f" (sends {'+'.join(sorted(sends))} at {volume:.2f})" if sends else ""))
        return None
    opposite = len(fields) > 5 and fields[5] == rhythm.ECHO_OPPOSITE   # the game's echo volume of opposite signs on its two sides
    plan.log.append(f"echo ({source}): volume {volume:.2f} of full, {steps * ECHO_STEP * 1000:.0f} ms, feedback {feedback:.2f}; sends "
                    + ("+".join(sends) or "-") + (f"; dry {'+'.join(dry)}" if dry else "") + (f"; kit pieces to echo {''.join(marks)}" if marks else "; kit pieces dry" if marks is not None else "")
                    + ("; its two sides opposite, as the game's" if opposite else ""))
    return {"delay": f"{steps * ECHO_STEP * 1000:.0f} ms", "seconds": steps * ECHO_STEP, "wet": volume, "feedback": feedback,
            "sends": sends, "dry": dry, "word": outcome, "opposite": opposite}


def sends_to_echo(echo: dict | None, role: str) -> bool:
    """Whether a part sends to the song's echo: the echo word's say where it names the part (sends or dry); the writer's
    old rule (plan.SENDS: the upper parts) for a part the word's song lacked, or an echo from the sound set's habits."""
    if echo is None:
        return False
    if role in echo.get("sends", ()) or role in echo.get("dry", ()):
        return role in echo["sends"]
    return role in plan_mod.SENDS


def pan_at(word, bar: int | None) -> float:
    """A voice's pan word at a bar (round 85): a number is the pan; "0.60x5|0.45x13" sits at 0.60 for 5 bars, at 0.45 for 13
    and again from the song's first bar; "0.35x4>0.65" sits at 0.35 for 4 bars, then at 0.65; without a bar, the first place."""
    if isinstance(word, (int, float)):
        return float(word)
    once = ">" in word
    first, second = word.split(">" if once else "|")
    a, na = first.split("x")
    a, na = float(a), max(1, int(na))
    if once:
        return a if bar is None or bar < na else float(second)
    b, nb = second.split("x")
    b, nb = float(b), max(1, int(nb))
    return a if bar is None or (bar % (na + nb)) < na else b


def pan_of(plan: plan_mod.Plan, role: str, voice: int, letter: str | None = None, bar: int | None = None) -> float:
    """Where a note sits in the stereo field, as the right side's share (round 84): a kit piece at its slot's pan where the
    token carries one (extras.drums.kit_pans), a pitched part's voice at the token's pan for that voice (plan.pans, the
    line first, the voices beyond it by rank), and the writer's fixed pans (plan.PANS) for a token without the field or
    a voice past its list. FFVI pans half its voices 0.1 or more off centre and a part's voices 0.15 to 0.18 apart at the
    median; the fixed pans had given every written song one stereo picture, the tune at centre, the counter at 0.6."""
    if role == R.DRUMS and letter is not None:
        kit = plan.extras.get(R.DRUMS, {}).get("kit_pans") or {}
        if letter in kit:
            return kit[letter]
    pans = (getattr(plan, "pans", None) or {}).get(role)
    if pans and 0 <= voice < len(pans):
        return pan_at(pans[voice], bar)                     # a voice in two places sits where its word has it at this bar (round 85)
    return plan_mod.PANS[role][voice % len(plan_mod.PANS[role])]


def piece_sends(plan: plan_mod.Plan, echo: dict | None, role: str, letter: str | None = None) -> bool:
    """Whether a note sends to the song's echo: a kit piece whose token carries echo marks (round 82) by its letter's mark,
    the game's channel send for that sample, so Wild West's blip is wet while its kick beside it is dry; any other note
    by its part (sends_to_echo)."""
    marks = plan.extras.get(R.DRUMS, {}).get("kit_echo")
    if echo is not None and role == R.DRUMS and marks is not None and letter is not None:
        return letter in marks
    return sends_to_echo(echo, role)


def voice_map(plan: plan_mod.Plan, written: dict) -> dict:
    """The score's voices: {role: first voice}, the parts in the band's order, each its allotted voices."""
    out, n = {}, 0
    for role in plan.band:
        if role in written and written[role].notes:
            out[role] = n
            n += plan.voices[role]
    return out


def note_level(plan: plan_mod.Plan, role: str, voice: int, second_voice: dict | None = None, bar: int | None = None, piece: str | None = None) -> float:
    """A note's level of full: the part's share of the song's loudest part's (plan.levels: the balance token's where its
    song has the part, so the band's levels are one FFVI song's as one unit and the loudest part plays at TOP_LEVEL and
    the rest at their share; the `levels` table's for a part the token lacks; the counter-line's from counter_shares
    under the tune's share band; LEVELS without a levels word), a voice beside the line at its own share of the line's
    (the balance token's share for that voice where its song has the part layered, plan.voice_levels by rank, so the
    line and the voices beside it are one FFVI song's together; the layer_levels draw for a voice the token has no share
    for; `second_voice` those voices by part, layers_of's apart and alternating voices; a doubling voice plays the token's
    share for its voice too, since round 70, and the line's level only where the token has none for it). A drum note on
    kit slot `piece` plays at that piece's own share where the token carries one (round 68,
    plan_mod.kit_piece_level: the part's one median was the most frequent piece's, the hat's, and the kick played as
    quiet as a hat), the part's share where not. Never under 0.05 nor over 1.0 of full: a part's share is at most 1.0,
    so only a second voice over 1.0 of its line, or a kit piece louder than the loudest pitched part, can reach the cap."""
    share = plan_mod.kit_piece_level(plan, piece) if role == R.DRUMS and piece else None
    if share is not None:
        base = plan.top_level * share
    else:
        base = plan.top_level * plan.levels[role] if role in plan.levels else plan_mod.LEVELS[role]   # the loudest part at the song's top level (round 52)
    if bar is not None and role in plan.section_levels and 0 <= bar < len(plan.section_levels[role]):
        base *= plan.section_levels[role][bar]              # the section's level over the part's (section_levels, round 48)
    if second_voice is None:
        second_voice = {role: {v for v, w in enumerate(plan_mod.layers_of(plan, role), start=1) if not w.startswith("doubling")}}
    shares = plan.voice_levels.get(role) or []
    if 0 < voice <= len(shares):                            # the token's voice, doubling or not (round 70: a doubling voice had played the
        base *= shares[voice - 1]                           # line's level whatever the token counted for it; 163's counter second at 2.5)
    elif voice in second_voice.get(role, ()):
        base *= plan.layer_levels.get(role, 1.0)
    return max(0.05, min(1.0, base))


def sample_rms(sample) -> float:
    """A module sample's own loudness: the RMS of its loop body (the whole sample without a loop), 0-1 (round 56)."""
    return sample_strike_and_body(sample)[1]


def sample_strike_and_body(sample) -> tuple[float, float]:
    """A module sample's loudness in two numbers, 0-1: the RMS of its strike
    (its first STRIKE_WINDOW seconds at its own rate) and of its loop body
    (the whole sample without a loop). A note hears the strike first and
    the body after (`heard_rms`): a short chord on a struck sample is as
    loud as its attack, not as its tail (round 59: Whole 79's accompaniment
    rendered 8 dB over its estimate by the body alone)."""
    import array
    data = sample.data
    x = data if isinstance(data, array.array) else array.array("h", bytes(data)[: (len(data) // 2) * 2])
    if not len(x):
        return 0.0, 0.0
    a, b = 0, len(x)
    for flag, start, end in (("loop", "loop_start", "loop_end"), ("sus_loop", "sus_loop_start", "sus_loop_end")):
        lo, hi = getattr(sample, start, 0), getattr(sample, end, 0)
        if getattr(sample, flag, False) and hi > lo:         # the loop a held note sits in: the ordinary loop, else the sustain loop (a pack
            a, b = lo, hi                                   # voice with a release holds its sustain loop; read as the whole sample, its quiet
            break                                           # release tail had halved the loudness and the writer boosted the note, round 59)
    body = x[a:b] if b <= len(x) and b > a else x
    rate = getattr(sample, "source_rate", None) or getattr(sample, "c5_speed", 0) or 32000   # the recording's own rate (round 70): a kit
    n = max(1, int(rate * rhythm.STRIKE_SECONDS))           # piece's C5Speed is twice its WAV's (KIT_NOTE 48 brings it to pitch), so
    recorded = getattr(sample, "source_frames", None) or len(x)   # 150 ms at the C5Speed read 300 ms of the tom and crash, -0.5 to -2.9 dB
    strike = x[:max(1, min(len(x), n, recorded))]           # against the readings' strike (load_loudness: the WAV's first 150 ms); and the
                                                            # recording's frames alone: the instrument builder writes a release tail after a
                                                            # pack voice's loop, which the readings never see (7 dB under on a 32-frame loop)
    rms = lambda seg: math.sqrt(sum(v * v for v in seg) / len(seg)) / 32768   # noqa: E731
    return rms(strike), rms(body)


def heard_rms(strike: float, body: float, seconds: float) -> float:
    """rhythm.heard_rms: the loudness a note of `seconds` hears from its sample, its strike then its body (round 65 shares it with the readings)."""
    return rhythm.heard_rms(strike, body, seconds)


def sample_envelope(name: str, pack_name: str = "") -> dict | None:
    """The SNES chip envelope the game plays a written voice's sample with (samples.SAMPLE_ENVELOPES, the pack file's
    `envelope`), by the voice's registered name: a pack's own sample is registered as pack_name_id and the written
    song's sample table names it by its bare id (samples_for's make), so the lookup by the bare name alone had found
    nothing and every written note on a pack sample played flat at full gain since the envelope was added (round 71,
    2026-10-30: Whole 169's bass instrument carried a two-node envelope where Blackjack's decays over six on the same
    sample, ADSR FF/EE). None where the pack carries none: flat and full."""
    from ... import samples as samples_mod
    env = samples_mod.SAMPLE_ENVELOPES.get(name)
    if env is None and pack_name and not name.startswith(pack_name + "_"):
        env = samples_mod.SAMPLE_ENVELOPES.get(f"{pack_name}_{name}")
    return env


def kit_rate_wall(models: dict | None, sid: str, letter: str) -> tuple | None:
    """The rates the game struck a percussion kit sample at as a given piece (the kit_rates word, round 88): (lowest,
    highest) as notes, 60 the recording; None without the word or a song for the pair. A tuned slot's rate, moved with
    the written key (round 79), stays inside: FFVI tunes its pitched snare within -4 to +3, and a tritone's move had taken
    it to -10."""
    t = (models or {}).get("kit_rates")
    t = t.table if hasattr(t, "table") else t
    if t is None or not t.songs.get((sid, letter), 0):
        return None
    rates = [int(o) for o in t.votes.get((sid, letter), {})]
    return (min(rates), max(rates)) if rates else None


def walled(plan: plan_mod.Plan, slot: str, offset: float) -> float:
    """A kit slot's rate offset from the recording held inside the game's rates for its sample as that piece
    (extras.drums.kit_rate_walls, set by samples_for from the kit_rates word; round 88), as it is without a wall."""
    letter, _ = plan_mod.slot_letter(slot)
    wall = (plan.extras.get(R.DRUMS, {}).get("kit_rate_walls") or {}).get(letter)
    return max(wall[0] - 60, min(wall[1] - 60, offset)) if wall else offset


def kit_note_of(plan: plan_mod.Plan, slot: str, name: str, sample, pack_name: str = "", at: float | None = None) -> float:
    """The note a kit slot's hit is written at. KIT_NOTE for the pack's own kit (a kit voice is registered to sound as
    recorded at KIT_NOTE). A percussion sample the balance token's song filled the slot with plays at the rate the game
    struck it (round 78: the token's note slot carries the SNES chip's rate as a note, 60 as recorded, 48 an octave under, so
    KIT_NOTE plus the offset; FFVI plays its crash an octave down in all 22 songs that use it, and the written crash had
    been twice as bright and half as long), as recorded where the token carries none. A slot the song filled with one
    of its tonal samples (round 75; FFVI's "other" pieces are tonal in ten tokens of eleven: a lead struck as an accent,
    a bell, a pad) plays the note the game struck the piece at (kit_piece_pitch) and, where the readings heard none, the
    note at which the sample plays at its recording's own rate. Until round 74 such a piece hammered at KIT_NOTE, two
    octaves under The Phantom Forest's accent; round 74 had the pack's own drum stand in, a snare for a lead. `at`: the
    hit's beat in the song; a piece the token's song strikes at several rates is struck at its rate for that place in the
    bar (round 176: plan.kit_place_offset, semitones from the slot's rate, added outside the wall, so the piece's drums keep
    their distances)."""
    from ... import samples as samples_mod
    from ...drums import KIT_NOTE
    from ..harmony import MODES
    from ..writer.tune import scale_index, scale_pitch
    letter, second = plan_mod.slot_letter(slot)
    given = (((plan_mod.kit_second(plan, slot) or {}).get("sample") if second else (plan.extras.get(R.DRUMS, {}).get("kit") or {}).get(letter))
             if letter else None)                           # a second slot plays its own sample's note (round 99)
    if given != name:
        return float(KIT_NOTE)
    key = plan_mod.kit_token_key(plan)                      # the token song's key (round 79): a degree or a tuned rate is read against it
    fold = ((plan.tonic - key[0] + 6) % 12) - 6 if key is not None else 0   # the written tonic's distance from the song's, within a tritone
    place = plan_mod.kit_place_offset(plan, slot, at) if at is not None else 0   # the piece's rate at this place in the bar (round 176)
    if samples_mod.is_percussion(name) or (pack_name and samples_mod.is_percussion(f"{pack_name}_{name}")):
        rate = plan_mod.kit_piece_rate(plan, slot)        # the SNES chip's rate as a note (round 78): 60 as recorded, 48 an octave under;
        shift = fold if plan_mod.kit_piece_tuned(plan, slot) else 0   # a tuned sample's rate moves with the key (round 79), inside the
        return float(KIT_NOTE + walled(plan, slot, (rate - 60) + shift) + place) if rate is not None else float(KIT_NOTE)   # game's rates (round 88)
    degree = plan_mod.kit_piece_degree(plan, slot)
    if degree is not None and key is not None:              # the degree realized in the written key (round 79), from the written tonic
        ref = 60 + key[0] + fold                            # nearest the song's own (the register the game struck it in, give or take a fourth)
        wscale = {(plan.tonic + i) % 12 for i in MODES["major" if plan.mode == "major" else "natural_minor"]}
        form, k = degree
        return float(scale_pitch(scale_index(ref, wscale) + k, wscale)) if form == "d" else float(ref + k)
    pitch = plan_mod.kit_piece_pitch(plan, slot)
    if pitch is not None:
        return float(pitch)
    c5 = getattr(sample, "c5_speed", 0) or 0
    source = getattr(sample, "source_rate", None) or c5
    own = 60.0 + 12.0 * math.log2(source / c5) if c5 and source else float(KIT_NOTE)   # the note at the recording's own rate
    rate = plan_mod.kit_piece_rate(plan, slot)             # a tonal sample the namer took for a drum (Another World of Beasts' pad as a
    shift = fold if plan_mod.kit_piece_tuned(plan, slot) else 0   # kick): the token carries the SNES chip's rate, and the pitch is the rate's offset
    return own + walled(plan, slot, (rate - 60) + shift) + place if rate is not None else own   # inside the game's rates for it (round 88)


def score_of(plan: plan_mod.Plan, written: dict, samples: dict, loops: int = 2, fade: float = 2.0, echo: dict | None = None, tail_bars: int = 0, pack_name: str = "",
             master: tuple | None = None):
    """The written parts as a score (spc.convert.Score) on the pack's
    samples: the form once, then the loop (from the loop's bar to the
    form's end) `loops` - 1 times more, fading at the end; with
    `tail_bars`, the loop's first bars once more after the last pass,
    fading through them, so a listener hears the song come back round to
    its hook; the echo as given (echo_of). Returns the score and {role:
    first voice}."""
    floors = samples.get("floors") or {}
    own_lines = {role for role in (R.MELODY, R.COUNTER) if plan_mod.own_lengths(plan, role)}   # the lines written by their token song's own note lengths
    # (round 141): the sample's floor, the shortest note the game plays the sample at under the written part's speed class, is not
    # asked of them. It had sounded a tune's cut notes whole in the songs whose tune is cut most: the floor drawn for the written
    # Gogo's tune was 240 ms where the game's tune stabs 50, for Umaro's 400 where its token's shortest usual note is 140
    second_voice = {role: {v for v, w in enumerate(plan_mod.layers_of(plan, role), start=1) if not w.startswith("doubling")}   # a layered part's own
                    for role in plan.band if role != R.DRUMS}                                                            # lines, on their sample
    from ... import score as score_mod
    from ...spc import convert, it_song, notes as notes_mod
    beat_s = 60.0 / plan.bpm
    form_beats = plan.bars * plan_mod.METER
    loop_start = plan.loop_bar * plan_mod.METER
    loop_beats = form_beats - loop_start
    tail = min(max(0, tail_bars), plan.bars - plan.loop_bar) * plan_mod.METER
    seconds = (form_beats + max(0, loops - 1) * loop_beats + tail) * beat_s
    if tail:
        fade = max(fade, tail * beat_s)
    first = voice_map(plan, written)
    n_voices = sum(plan.voices[r] for r in first)
    pcm_of, key_of, instruments = {}, {}, {}

    def instrument(name, sample):
        from ... import samples as samples_tuned
        key = name + samples_tuned.TONAL_SUFFIX if getattr(sample, "tonal_view", False) else name   # a kit voice's tonal reading is an
        if key not in instruments:                          # instrument of its own (round 119): one song may strike the recording and play it
            idx = len(instruments) + 1
            addr = (0x100 * idx, 0)
            pcm_of[addr], key_of[addr] = score_mod._Pcm(sample, sustain=True), key   # a sustaining voice loops (its sustain loop is the SNES chip's)
            instruments[key] = (idx, addr, sample.c5_speed)
        return instruments[key]
    steps_s, wet, feedback = (echo["seconds"], echo["wet"], echo["feedback"]) if echo else (0.0, 0.0, 0.0)
    sides = (-wet, wet) if echo and echo.get("opposite") else (wet, wet)   # the echo volume, left and right
    notes = []

    loud_of, strike_of, drum_loud_of, capped = {}, {}, {}, Counter()   # a sample's own loudness (round 56): a note plays at its level over it
    over = {}                                             # (part, voice, sample) -> [its notes written over the sample's ceiling on the SNES chip, the ceiling] (round 119)
    heard = []                                            # (start in beats, length in beats, perceived level): the mix level (round 59)

    def level_of(role, j, bar=None, name=None, sample=None, seconds=0.0, piece=None):
        level = note_level(plan, role, j, second_voice, bar, piece)
        if sample is None:
            return level, level
        if role == R.DRUMS:                                 # a drum at its level over its strike's loudness (round 63): the readings count
            if name not in drum_loud_of:                    # the kit's levels the same way (its own table: a song may strike a tonal voice);
                                                            # the level the piece's own where the token has it (round 68)
                strike, _ = sample_strike_and_body(sample)
                drum_loud_of[name] = rhythm.LOUDNESS_REF / strike if strike > 0 else 1.0
            played = min(1.0, level * drum_loud_of[name])
            if level * drum_loud_of[name] > 1.0:
                capped[name] += 1
            return played, played / drum_loud_of[name]
        if name not in loud_of:                             # the module sample's own loudness (round 59): the instrument builder scales a
            strike, rms = sample_strike_and_body(sample)    # sustaining voice's loop to one loudness (samples.LOUDNESS_TARGET), so the pack
            if rms <= 0:                                    # table's numbers (the game's samples as the game plays them, which the readings'
                rid = name[len(pack_name) + 1:] if name.startswith(pack_name + "_") else name   # levels are counted with) are not what
                rms = rhythm.SAMPLE_LOUDNESS.get(rid, 0.0)  # the module plays; round 56 had read the table first and boosted "quiet" samples
            loud_of[name] = rhythm.LOUDNESS_REF / rms if rms > 0 else 1.0   # the module had already brought up
            strike_of[name] = (strike, rms)
        strike, body = strike_of[name]                      # what this note hears of the sample: its strike, then its body (round 65: the level
        heard = heard_rms(strike, body, seconds) if body > 0 else 0.0   # too, as the readings count it, not the body alone)
        factor = rhythm.LOUDNESS_REF / heard if heard > 0 else loud_of[name]
        wanted = level * factor
        if wanted > 1.0:
            capped[name] += 1
        played = min(1.0, wanted)
        return played, played / factor

    def put(voice, role, t0, t1, midi, name, sample, j, bar=None, piece=None, letter=None):
        lag = plan_mod.lag_at(plan, role, j, bar) if role != R.DRUMS else 0.0   # a voice that plays behind the line it follows (a
        if lag:                                             # double of the tune's, a second lead's echo): written on the line's onsets,
            t0, t1 = t0 + lag * beat_s, t1 + lag * beat_s   # played its lag later (or sooner)
            if t0 < 0:
                return
        idx, addr, c5 = instrument(name, sample)
        pan = pan_of(plan, role, j, letter, bar)            # the token song's own pan for the voice or the kit piece (round 84), at this bar (85)
        send = piece_sends(plan, echo, role, letter)        # the echo word's parts (round 70), a kit piece's own mark (round 82), the upper parts without
        env = sample_envelope(name, pack_name)              # the envelope the game plays the sample with; flat and full without one
        adsr, gain = ((env["adsr"][0], env["adsr"][1]), 0) if env and "adsr" in env else ((0, 0), env["gain"] if env else score_mod.GAIN_FULL)
        played, perceived = level_of(role, j, bar, name, sample, min(t1, seconds) - t0, piece)
        heard.append((t0 / beat_s, (min(t1, seconds) - t0) / beat_s, perceived))
        if role != R.DRUMS and midi - score_mod.pitch_ceiling(c5) > plan_mod.CEILING_SLACK:   # over what the SNES chip can play of the sample (round 119):
            over.setdefault((role, j, name), [0, score_mod.pitch_ceiling(c5)])[0] += 1   # the register's top sounds, whatever the note's pitch class
        notes.append(notes_mod.Note(voice, t0, idx, score_mod._pitch(c5, midi), score_mod._sides(played, pan), adsr, gain,
                                    send, False, brr=addr, echo_delay=steps_s, echo_volume=sides if send else (0.0, 0.0),
                                    echo_feedback=feedback, echo_filter=score_mod.ECHO_FILTER, echo_writes=True, end=min(t1, seconds)))
    offsets = [0.0] + [form_beats - loop_start + j * loop_beats for j in range(max(0, loops - 1))]
    if tail:
        offsets.append(form_beats - loop_start + max(0, loops - 1) * loop_beats)
    for role, part in written.items():
        if role not in first:
            continue
        for j, offset in enumerate(offsets):
            for n in part.notes:
                a, b = n[0], n[1]
                if j and a < loop_start - 1e-9:
                    continue
                if tail and j == len(offsets) - 1 and a >= loop_start + tail - 1e-9:
                    continue
                t0, t1 = (a + offset) * beat_s, (b + offset) * beat_s
                if t0 >= seconds:
                    continue
                if role == R.DRUMS:
                    _, _, letter, v, kit_name = n
                    name, sample = samples[R.DRUMS][kit_name]
                    put(first[role] + v, role, t0, t1, kit_note_of(plan, kit_name, name, sample, pack_name, at=a), name, sample, v, piece=kit_name, letter=letter)   # the piece's
                else:
                    name, sample = sample_of(samples, role, n[3], second_voice, plan_mod.stretch_at(plan, role, int(a // plan_mod.METER), n[3]))
                    if not (n[3] == 0 and role in own_lines):   # never shorter than the game plays the sample (the next key-on cuts an overlap);
                        t1 = max(t1, t0 + floors.get(name, 0.0))   # a tune's line written by its token song's note lengths sounds them (round 141)
                    put(first[role] + n[3], role, t0, t1, float(n[2]), name, sample, n[3], int(a // plan_mod.METER))   # the bar's section level (round 48)
    if capped:
        plan.log.append("loudness: notes capped at full, their sample too quiet for their level: " + ", ".join(f"{k} {v}" for k, v in capped.most_common()))
    if over:
        plan.log.append("pitch: notes written over what the SNES chip can play of their sample (four times its recorded rate at most) sound at that ceiling: "
                        + ", ".join(f"{role}{f' voice {j + 1}' if j else ''} {n} on {name} (no higher than {math.floor(top + plan_mod.CEILING_SLACK)})"
                                    for (role, j, name), (n, top) in sorted(over.items())))
    notes.sort(key=lambda x: (x.start, x.voice))
    last = {}                                                # a floored note never runs into the voice's next: the key-on cuts it
    for n in notes:
        prev = last.get(n.voice)
        if prev is not None and prev.end is not None and prev.end > n.start:
            prev.end = n.start
        last[n.voice] = n
    tempo, row_hz = it_song.tempo_for(convert.FINE_GRID)
    given = master
    master, gain_up = 127, 1.0
    estimate = rhythm.mix_level(heard)
    if given is not None:                                   # a stem: the whole song's master and gain, so the stems sum to the whole
        master, gain_up = given
        if gain_up > 1.0:
            for n in notes:
                n.volume = tuple(int(max(-127, min(127, round(v * gain_up)))) for v in n.volume)
    elif plan.loudness is not None and estimate is not None:   # the song's master volume holds its loudness to the token's song's (round 59)
        master, gain_up = master_of(plan.loudness, estimate)
        plan.master = (master, gain_up)
        if gain_up > 1.0:                                   # a song under its target with the master already full: the notes come up
            for n in notes:
                n.volume = tuple(int(max(-127, min(127, round(v * gain_up)))) for v in n.volume)
        plan.log.append(f"master: the mix estimated at {estimate:.1f} dB renders near {estimate + plan_mod.RENDER_BRIDGE:.1f} dBFS against the song's "
                        f"{plan.loudness:.0f}: master {master} of 127" + (f", notes raised {20 * math.log10(gain_up):.1f} dB" if gain_up > 1.0 else ""))
    message = [f"{plan.title} - {harmony.NAMES[plan.tonic]} {plan.mode} - {round(plan.bpm)} BPM - form {plan.letters}",
               "Written by bitComposer from the pack's tables (docs/IDIOM.md, phase 4: the",
               "integration): every part free on a skeleton the tables gave, rendered as a game's song is."]
    score = convert.Score(notes, seconds, n_voices, [(0.0, master, master)], fade, plan.title[:25], plan.game, "bitComposer", row_hz, tempo,
                          0.0, 0.0, False, None, pcm_of, key_of, message=message)
    return score, first


def sample_of(samples: dict, role: str, voice: int, second_voice: dict, stretch: int | None = None) -> tuple:
    """The (name, ITSample) a part's voice plays: the token song's own for that voice (`role:v`, round 70) where the pack
    holds it, else the part's second sample for a voice beside the line (apart, alternating), else the line's; the line's
    (voice 0) its stretch's sample where the token song changes instrument there (`role:stretch:i`, round 91)."""
    return samples[plan_mod.sample_slot(samples, role, voice, voice in second_voice.get(role, ()), stretch)]   # one order for the sample and its ceiling (round 120)


def layer_class(plan: plan_mod.Plan, role: str) -> str:
    """The class the mask word is drawn under for a part's voices beside the line (round 65): the token song's extra
    voices' notes over the line's (sparse, half, full; rhythm.LAYER_SHARES), "half" where the token has no share."""
    shares = plan.layer_shares.get(role)
    return rhythm.layer_share_class(max(shares)) if shares else "half"


def master_of(target: float, estimate: float) -> tuple[int, float]:
    """The master volume (of 127) that brings a written song to its target
    loudness (the token's song's rendered loudness, dBFS) from its mix
    estimate (what it renders at is the estimate plus RENDER_BRIDGE):
    (master, the gain the notes take where the master is full already and
    the song still under). The master is the SNES chip's own lever, a
    song's from its first bar (FFVI's sit at 32 to 61 of 128 at a song's
    start); the converter trades it against the channels' volumes
    loudness-neutrally."""
    factor = 10 ** ((target - (estimate + plan_mod.RENDER_BRIDGE)) / 20)
    if factor <= 1.0:
        return max(plan_mod.MASTER_FLOOR, round(127 * factor)), 1.0
    return 127, factor


def stems_of(plan: plan_mod.Plan, written: dict, samples: dict, out_dir: str, loops: int = 1, fade: float = 3.0, echo: dict | None = None,
             tail_bars: int = 0, pack_name: str = "") -> list[str]:
    """Each written part alone as a module of its own (`<title> <part>.it`),
    for a page that plays the parts in sync and switches each: the same
    length, echo and samples as the whole, so their sum is the whole.
    Returns the paths."""
    import os
    from ...spc import convert
    os.makedirs(out_dir, exist_ok=True)
    paths = []
    if plan.master is None and plan.loudness is not None:   # the whole song's master first: every stem takes it (round 59), so the stems
        score_of(plan, written, samples, loops=loops, fade=fade, echo=echo, tail_bars=tail_bars, pack_name=pack_name)   # still sum to the whole
    for role, part in written.items():
        if not part.notes:
            continue
        score, _ = score_of(plan, {role: part}, samples, loops=loops, fade=fade, echo=echo, tail_bars=tail_bars, pack_name=pack_name,
                            master=plan.master or (127, 1.0))
        score.title = f"{plan.title} {role}"[:25]
        score.message = [f"{plan.title}: the {role} alone (a stem for the Song Check)"] + list(score.message or [])[1:]
        path = os.path.join(out_dir, f"{plan.title} {role}.it")
        convert.render(score, path)
        paths.append(path)
    return paths


def read_back(score, plan: plan_mod.Plan, first: dict, samples: dict) -> rhythm.Song | None:
    """The score read by the readers on the plan's own beat, the roles the
    plan's (its voices are known), the kit's pieces the pack's: the Song
    the measures are taken on; None where the readers kept nothing."""
    from .. import beat, reading, store
    from .. import roles as roles_mod
    period = 60.0 / plan.bpm
    n = max(2, int(math.ceil(score.seconds / period)) + 1)
    beats = [k * period for k in range(n)]
    section = beat.Section(0.0, beats[-1], period / plan_mod.DIVISION, 0.0, first=0.0, meter=plan_mod.METER, downbeat=0, division=plan_mod.DIVISION)
    grid = beat.Grid(period / plan_mod.DIVISION, plan_mod.DIVISION, [section], beats, [t for t in beats[::plan_mod.METER] if t < score.seconds - 1e-6], 1.0, 0.5)
    r = reading.of_score(score, game=plan.game, title=plan.title, grid=grid)
    if r.grid is None:
        return None
    r.file, r.folder = f"{plan.title}.whole", plan.game
    role_of = {first[role] + v: role for role in first for v in range(plan.voices[role])}
    pieces = {name: plan_mod.KIT_PIECES[piece] for piece, (name, _) in samples.get(R.DRUMS, {}).items()}
    r.roles = [roles_mod.Role(v, role) for v, role in sorted(role_of.items())]
    for p in r.song.notes:
        if p.sample is not None:
            p.sample.piece = pieces.get(p.sample.key, "none") if role_of.get(p.voice) == R.DRUMS else "none"
    db = store.connect(":memory:")
    store.keep(db, r)
    songs, _ = rhythm.load(db)
    db.close()
    return songs[0] if songs else None
