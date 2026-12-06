"""Tables: outcomes counted under a context, over songs; what the generator
will play from (docs/idiom/phase-3-tables.md, the framework).

An outcome is a value drawn as a string (a bar's rhythm as its positions,
a chord's voicing); a context is a tuple of conditioning values (the part,
the meter, the tempo band, the game). A table counts, under each context,
the songs playing each outcome, each song's votes summing to one: once
for each distinct outcome it plays under the context ("songs"), so one
song's ostinato is one vote and a figure forty songs share is forty, or
the share of its units each outcome is ("shares"), which keeps how much a
song repeats itself; the unit counts (bars, events) are kept beside for
the report. The probability of an outcome under a context interpolates
the votes with the next coarser context's (the tuple without its last
value, down to no context at all, and below that the floor: an even share
for every outcome the table knows and one slot for the ones it does not,
or a model given for it, such as the bar as a chain of beat cells, so an
outcome never counted still has a likelihood and can be drawn; a floor
that is itself conditioned on the first few values takes over below them,
so the chain never passes through a pooled level coarser than the floor),
Witten-Bell's way: the coarser estimate gets the weight t / (n + t), t the
distinct outcomes seen under the context and n its votes, so a context
seen in few songs, or one whose songs all play something different, leans
on the broader one; or by absolute discounting (a discount D given): each
outcome gives up D of its votes, or all of them if it has fewer, and what
is given up goes to the coarser estimate, so an outcome one song played a
little gives up nearly everything and one forty songs play keeps nearly
all (the better fit where most outcomes are one song's). A per-game table is the shared context with the game
last, backing off to the shared one; a conditioning proposed is tried by
adding it.

A song is loyal to its own outcomes in a way no context of a bar's
captures: a bass holds one figure through a section. Cache sets a song's
own outcomes as a mixture over a table: at each unit the song repeats the
one before (same), returns to one it played earlier (earlier, each by how
often so far) or plays a new one drawn from the table; the three shares
are a table of their own (RECALL) under the part and the habit. Its
likelihood is the mixture's, scored song by song in order, and its draws
run the same urn, so a written part keeps the figures it has.

Shapes (which conditionings, in what backoff order) are compared by the
mean log-likelihood, in bits per unit, of the held-out units under a
table fitted on the development ones, the games split in half (half():
the split phase 1 used) or, to try a per-game table, the songs within
each game (a held-out game is never seen, so its context backs off whole);
the shape predicting the unseen songs best is kept, and the table then
fitted on every song. Beside the fit, simulate() draws what the table
would play for the held-out songs and measures its spread against theirs:
how many different outcomes a song gets, and how much of it is the song's
most common one (its ostinato), since a table that predicted well by
playing the mode would make every song the same. A draw returns from the
whole distribution with a seed, never the mode.

    python -m bitcomposer.translate.tables TABLE [--db PATH] [--split game|song] [--votes songs|shares] [--floor none|cells]

TABLE is one of the tables in SPECS (--help lists them).
"""
import argparse
import hashlib
import itertools
import math
import random
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field

GAME = "game"                        # the conditioning that is the song's game (a per-game table)
UNSEEN = "\x00"                      # the slot every outcome the table has not seen shares
DEVELOPMENT, HELD_OUT = "development", "held-out"
SONGS, SHARES = "songs", "shares"    # how a song votes (the module)
BY_GAME, BY_SONG = "game", "song"    # how the halves are split


def half(game: str) -> str:
    """Which half a game's songs are in: fitted on, or held out to score (phase 1's split)."""
    return DEVELOPMENT if int(hashlib.sha1(game.encode()).hexdigest(), 16) % 2 == 0 else HELD_OUT


def half_of(unit, split: str = BY_GAME) -> str:
    """The unit's half: its game's, or by its song within the game."""
    return half(unit.game) if split == BY_GAME else half(unit.song)


@dataclass
class Unit:
    """One thing counted (a song's bar, an event): its outcome, and the
    values it might be conditioned on by name."""
    song: str
    game: str
    outcome: str
    values: dict = field(default_factory=dict)


class Table:
    """Outcomes counted under contexts, each song voting once for each
    distinct outcome it plays under a context (see the module)."""

    def __init__(self, conditionings=(), name: str = "", votes: str = SONGS, floor=None, discount: float | None = None,
                 covers: int = 0):
        self.conditionings = tuple(conditionings)
        self.name = name
        self.by = votes                  # SONGS or SHARES (the module)
        self.floor = floor               # below the root: None (an even share), or a model with p(outcome, values) and draw(values, rng)
        self.discount = discount         # None: Witten-Bell; else absolute discounting by this much a vote
        self.covers = min(covers, len(self.conditionings)) if floor is not None else 0   # the leading conditionings the floor accounts for: no level coarser than them
        self._mass: dict = {}            # context -> (the votes kept at its level, the votes given to the coarser one)
        self.votes: dict = {}            # context -> {outcome: songs voting for it}
        self.songs: Counter = Counter()  # context -> songs counted under it
        self.units: Counter = Counter()  # context -> units counted under it
        self.vocabulary: set = set()
        self._dist: dict = {}            # context -> its votes laid out for draws (_level)

    def context(self, unit: Unit) -> tuple:
        return tuple(unit.game if c == GAME else unit.values.get(c, "?") for c in self.conditionings)

    def fit(self, units) -> "Table":
        """Count the units; the table before was empty."""
        played = defaultdict(Counter)                  # context -> (song, outcome) -> units
        for u in units:
            ctx = self.context(u)
            self.vocabulary.add(u.outcome)
            for k in range(self.covers, len(ctx) + 1):  # the context and every coarser one down to the floor's
                c = ctx[:k]
                played[c][u.song, u.outcome] += 1
                self.units[c] += 1
        for c, counts in played.items():
            totals = Counter()
            for (song, _), n in counts.items():
                totals[song] += n
            votes = defaultdict(float)
            for (song, outcome), n in counts.items():
                votes[outcome] += n / totals[song] if self.by == SHARES else 1
            self.votes[c] = dict(votes)
            self.songs[c] = len(totals)
        self._weigh()
        return self

    def _weigh(self) -> None:
        """Each context's mass kept at its level and given to the coarser one (the module's two smoothings)."""
        self._mass.clear()
        self._dist.clear()
        for c, votes in self.votes.items():
            n = sum(votes.values())
            if self.discount is None:
                self._mass[c] = (n, len(votes))
            else:
                given = sum(min(v, self.discount) for v in votes.values())
                self._mass[c] = (n - given, given)

    def p(self, outcome: str, context: tuple, values: dict | None = None) -> float:
        """The outcome's probability under the context (see the module);
        `values` are the unit's, for a floor model that conditions on them."""
        if self.floor is None:
            o = outcome if outcome in self.vocabulary else UNSEEN
            prob = 1.0 / (len(self.vocabulary) + 1)
        else:
            o = outcome
            prob = self.floor.p(outcome, values or {})
        for k in range(self.covers, len(context) + 1):
            c = context[:k]
            votes = self.votes.get(c)
            if not votes:
                continue                                # a context never seen: the coarser estimate stands
            kept, given = self._mass[c]
            own = votes.get(o, 0) if self.discount is None else max(votes.get(o, 0) - self.discount, 0)
            prob = (own + given * prob) / (kept + given)
        return prob

    def score(self, units) -> float:
        """The mean log-likelihood of the units, in bits a unit (higher is better)."""
        units = list(units)
        if not units:
            return float("nan")
        return sum(math.log2(self.p(u.outcome, self.context(u), u.values)) for u in units) / len(units)

    def _level(self, context: tuple):
        """A context's own votes, for draws: (outcomes, their cumulative
        weights, the mass kept at this level, the mass given to the coarser
        one), or None where the context was never seen or keeps nothing."""
        if context not in self._dist:
            votes = self.votes.get(context)
            level = None
            if votes:
                weights = {o: v if self.discount is None else max(v - self.discount, 0) for o, v in votes.items()}
                outcomes = [o for o, w in weights.items() if w > 0]
                if outcomes:
                    cum = list(itertools.accumulate(weights[o] for o in outcomes))
                    level = (outcomes, cum) + self._mass[context]
            self._dist[context] = level
        return self._dist[context]

    @property
    def chain_floor(self) -> int:
        """The level a writer's draw never backs off past: the conditionings before "previous" (the song's part, meter
        and habit stay; only the bar before is let go when thin), or every conditioning where there is no chain."""
        return self.conditionings.index("previous") if "previous" in self.conditionings else len(self.conditionings)

    def weights(self, context: tuple, floor_k: int | None = None, min_songs: int = 0) -> dict:
        """The distribution draw() samples from under the context with `floored` off: {outcome: probability}, each
        level's votes at the mass the draw gives it (its own share n / (n + t), a terminal level or the coarsest seen
        level the rest); {} where no level was seen. For a draw restricted to the outcomes that fit (the counter's
        sample given the tune's, among the samples the pack holds in reach of the register): the fitting outcomes drawn
        by these weights are the table's own conditional, where drawing and refusing would leave the table for a rule
        at the first misfit (round 30)."""
        out, rest, coarsest = {}, 1.0, None
        for k in range(len(context), self.covers - 1, -1):
            level = self._level(context[:k])
            if level is None:
                continue
            outcomes, cum, kept, given = level
            coarsest = level
            terminal = floor_k is not None and k <= floor_k
            if not terminal and self.songs.get(context[:k], 0) < min_songs:
                continue
            share = 1.0 if terminal else kept / (kept + given)
            prev = 0.0
            for o, c in zip(outcomes, cum):
                out[o] = out.get(o, 0.0) + rest * share * (c - prev) / cum[-1]
                prev = c
            rest *= 1.0 - share
            if terminal:
                return out
        if coarsest is not None and rest > 0:
            outcomes, cum, _, _ = coarsest
            prev = 0.0
            for o, c in zip(outcomes, cum):
                out[o] = out.get(o, 0.0) + rest * (c - prev) / cum[-1]
                prev = c
        return out

    def draw(self, context: tuple, rng: random.Random, values: dict | None = None, floored: bool = True,
             floor_k: int | None = None, min_songs: int = 0, floor_outcomes: int = 0, floor_songs: int = 0) -> str:
        """An outcome drawn from the whole distribution under the context:
        from the finest level down, the level's own votes with the weight
        n / (n + t) else the coarser level's; below the root, the floor
        model's draw, or any known outcome evenly (the unseen slot's share
        redrawn). `floored` off: the coarsest level seen draws from its
        votes alone, never the floor or the even share (a song planned
        from a game's tables takes the game's own keys, registers and
        bands, weighted as the game has them, not its vocabulary evenly).
        `floor_k`: the level (a count of leading conditionings) that is
        terminal when seen: it draws from its own votes alone, with no
        weight given to anything coarser (a bass habit's bars never mix
        with every habit's; a part's register never with every part's).
        `min_songs`: a finer level than the floor with fewer songs than
        this is passed over (the data does not reach it). `floor_outcomes`:
        the floor itself steps down to the deepest level holding that many
        outcomes (a figure chain floored on a context with one outcome
        would write that outcome alone: a kit of rests). A one-song context
        with bars of its own stays the floor: those bars are the game's.
        `floor_songs`: the floor steps down to the deepest level that many
        songs reach (a mask drawn for the bass from a thirteen-song table
        under a floor one song held had doubled the line where the game
        fills)."""
        if floor_k is not None and floor_outcomes:          # outcomes that are not the rest: a level of one figure and its rests is no
            while floor_k > self.covers and sum(1 for o in (self.votes.get(context[:floor_k]) or {}) if o != REST) < floor_outcomes:
                floor_k -= 1                                # vocabulary (round 58; a song's own kit, of many bars, is)
        if floor_k is not None and floor_songs:
            while floor_k > self.covers and self.songs.get(context[:floor_k], 0) < floor_songs:
                floor_k -= 1
        coarsest = None
        for k in range(len(context), self.covers - 1, -1):
            level = self._level(context[:k])
            if level is None:
                continue
            outcomes, cum, kept, given = level
            coarsest = level
            terminal = floor_k is not None and k <= floor_k
            if terminal or (self.songs.get(context[:k], 0) >= min_songs and rng.random() * (kept + given) < kept):
                return rng.choices(outcomes, cum_weights=cum)[0]
        if not floored and coarsest is not None:
            outcomes, cum, _, _ = coarsest
            return rng.choices(outcomes, cum_weights=cum)[0]
        if self.floor is not None:
            return self.floor.draw(values or {}, rng)
        if "" not in self._dist:
            self._dist[""] = sorted(self.vocabulary)
        # No outcome at all: a table fitted from no units, said so where random.choice's IndexError said nothing. A table
        # with units always knows an outcome, so the test draws nothing and its draws are as they were.
        if not self._dist[""]:
            raise ValueError(f"table {self.name or '(unnamed)'}: fitted from no units, there is nothing to draw")
        return rng.choice(self._dist[""])

    def entries(self) -> int:
        """How many (context, outcome) counts the table holds at its finest level."""
        return sum(len(v) for c, v in self.votes.items() if len(c) == len(self.conditionings))

    def to_json(self) -> dict:
        out = {"conditionings": list(self.conditionings), "votes_by": self.by, "discount": self.discount,
               "covers": self.covers, "vocabulary": sorted(self.vocabulary),
               "contexts": [{"context": list(c), "songs": self.songs[c], "units": self.units[c], "votes": v}
                            for c, v in sorted(self.votes.items(), key=lambda cv: (len(cv[0]), [str(x) for x in cv[0]]))]}
        if self.floor is not None and hasattr(self.floor, "to_json"):
            out["floor"] = self.floor.to_json()
        return out

    @classmethod
    def from_json(cls, d: dict, name: str = "", floor=None) -> "Table":
        """The table back from to_json(); `floor` the floor model, or None to
        read the one written with it (FLOORS by its kind)."""
        if floor is None and d.get("floor"):
            floor = FLOORS[d["floor"]["kind"]](d["floor"])
        t = cls(d["conditionings"], name, d.get("votes_by", SONGS), floor=floor, discount=d.get("discount"),
                covers=d.get("covers", 0))
        t.vocabulary = set(d["vocabulary"])
        for row in d["contexts"]:
            c = tuple(row["context"])
            t.votes[c] = dict(row["votes"])
            t.songs[c] = row["songs"]
            t.units[c] = row.get("units", 0)
        t._weigh()
        return t


FLOORS: dict = {}                    # a floor's kind -> a function of its JSON giving the floor back (rhythm registers its)


@dataclass
class Comparison:
    """One shape's showing: fitted on the development half, scored on the held-out."""
    shape: tuple
    bits: float                      # held-out mean log-likelihood, bits a unit
    by: dict                         # a part (or whatever `by` names) -> its bits
    contexts: int                    # contexts at the finest level
    entries: int
    spread: tuple | None = None      # (distinct drawn, distinct real, ostinato share drawn, real), means over held-out songs


def shapes(base: tuple, extras=(), game: bool = True, covers: int = 0) -> list[tuple]:
    """The standard shapes to compare: no context, each prefix of the base
    chain (from the ones the floor covers), the chain with each extra
    conditioning added, and each of those a game (the game last, backing
    off to the shared table)."""
    out = [base[:k] for k in range(covers, len(base) + 1)] + [base + (e,) for e in extras]
    if game:
        out += [s + (GAME,) for s in out]
    return out


FLOOR = ("floor",)                   # the shape that is the floor model alone, for the comparison
CACHE = "cache"                      # the mark on a shape's name for its Cache mixture
RECALL = ("same", "earlier", "new")  # what a unit is to its song so far (Cache)
NEW_TRIES = 20                       # draws a Cache makes for an outcome new to the song before taking one it played
REST = "-"                           # the rest bar in the figure tables
FLOOR_SONGS = 1                      # songs a chain's floor level needs: one. Round 57 had asked two (a floor one song held had written a
                                      # band's main arp as nothing, that song's arp resting in 0.94 of its bars); round 58 counts the floor's
                                      # outcomes without the rest instead (FLOOR_OUTCOMES), which steps that arp down and keeps a song's own
                                      # kit, whose bars are its pieces' (two songs had sent a one-kit level to any kit's bars, then cut them)
FLOOR_OUTCOMES = 2                   # outcomes a floor level needs: a context with one outcome is no vocabulary to draw from, and a chain
                                     # floored on it wrote that outcome alone (a kit habit one triple-feel song had, all rests: no drums for a song)
RECALL_SHAPE = ("part", "habit")     # what the recall shares are conditioned on (the values a unit has of these)


def recall_units(units) -> list[Unit]:
    """Each unit as what it is to its song so far: the same as the one
    before, one played earlier in the song (not the one before), or new."""
    out, by_song = [], defaultdict(list)
    for u in units:
        by_song[u.song, u.values.get("part", "")].append(u)
    for us in by_song.values():
        previous, seen = None, set()
        for u in us:
            kind = "same" if u.outcome == previous else "earlier" if u.outcome in seen else "new"
            out.append(Unit(u.song, u.game, kind, {k: u.values[k] for k in RECALL_SHAPE if k in u.values}))
            seen.add(u.outcome)
            previous = u.outcome
    return out


class Cache:
    """A song's own outcomes as a mixture over a table (the module)."""

    def __init__(self, table: Table, recall: Table):
        self.table = table
        self.recall = recall

    @classmethod
    def fit(cls, units, shape, **table_args) -> "Cache":
        units = list(units)
        recall = Table(tuple(k for k in RECALL_SHAPE if units and k in units[0].values), "recall").fit(recall_units(units))
        return cls(Table(shape, **table_args).fit(units), recall)

    def to_json(self) -> dict:
        return {"table": self.table.to_json(), "recall": self.recall.to_json()}

    @classmethod
    def from_json(cls, d: dict, name: str = "", floor=None) -> "Cache":
        return cls(Table.from_json(d["table"], name, floor), Table.from_json(d["recall"], "recall"))

    def shares(self, unit: Unit, previous, cache: Counter) -> tuple[float, float, float]:
        """The shares of same, earlier and new at this unit: the recall table's, what cannot apply given to new."""
        ctx = self.recall.context(unit)
        same, earlier, new = (self.recall.p(k, ctx) for k in RECALL)
        same, earlier, new = (x / (same + earlier + new) for x in (same, earlier, new))   # the table's unseen slot left out
        pool = sum(cache.values()) - cache.get(previous, 0)
        if previous is None:
            new, same = new + same, 0.0
        if pool <= 0:
            new, earlier = new + earlier, 0.0
        return same, earlier, new

    def p(self, unit: Unit, previous, cache: Counter) -> float:
        same, earlier, new = self.shares(unit, previous, cache)
        pool = sum(cache.values()) - cache.get(previous, 0)
        prob = new * self.table.p(unit.outcome, self.table.context(unit), unit.values)
        if unit.outcome == previous:
            prob += same
        elif pool > 0 and unit.outcome in cache:
            prob += earlier * cache[unit.outcome] / pool
        return prob

    def score(self, units) -> float:
        """The mean log-likelihood of the units in bits, song by song in order."""
        units = list(units)
        if not units:
            return float("nan")
        total = 0.0
        for us in _by_song(units).values():
            previous, cache = None, Counter()
            for u in us:
                total += math.log2(self.p(u, previous, cache))
                cache[u.outcome] += 1
                previous = u.outcome
        return total / len(units)

    def draw(self, unit: Unit, previous, cache: Counter, rng: random.Random, keep=None, floor_outcomes: int | None = None,
             floor_songs: int | None = None, rest_new: bool = False) -> str:
        """The next outcome for the song: the same, an earlier one by the urn,
        or a new one from the table, new to the song (an outcome the song
        has not played: the three are drawn as they were counted,
        recall_units' partition; a "new" draw that could hand back the bar
        before had the written songs repeating a bar in a third of their
        bars under a "varied" habit where the songs do in a sixth, the
        table's own chain repeating on top of the share: docs/idiom/phase-
        4-writing.md, the integration). `keep`: a test a new draw must
        pass, tried a few times before any draw is taken; when no outcome
        new to the song passes, one the song played may."""
        same, earlier, _ = self.shares(unit, previous, cache)
        x = rng.random()
        if x < same:
            return previous
        if x < same + earlier:
            pool = {k: v for k, v in cache.items() if k != previous}
            return rng.choices(list(pool), list(pool.values()))[0]
        return self.draw_new(unit, cache, rng, keep, floor_outcomes, floor_songs, rest_new)

    def draw_new(self, unit: Unit, cache: Counter, rng: random.Random, keep=None, floor_outcomes: int | None = None,
                 floor_songs: int | None = None, rest_new: bool = False) -> str:
        """The "new" draw alone: an outcome from the table new to the song
        (not in `cache`), on the data (never the floor's: a run of cells no
        song played whole, which a writer's manner refuses); one the song
        played when none new passes `keep`. For a writer whose own urn has
        already chosen new (the tune's cells: a new cell takes a new
        rhythm, not a second urn's draw). `floor_outcomes`: the figures besides the rest a floor level needs (FLOOR_OUTCOMES
        without; a drum limb under its slot's class asks one, round 81: a rare crash's vocabulary is the downbeat crash and
        its rests); `floor_songs` likewise the songs it needs (FLOOR_SONGS without; a limb under its class asks two: a one-song
        habit level under the class had rested in 0.87 of its bars and silenced a hat). `rest_new`: the rest counts as new
        however often the song has rested (a drum limb under its slot's class, round 81: the rest is the class's own rate,
        where "new to the song" had let a limb rest only from the urn's same and earlier shares after its first rest, and
        a blip struck two bars in three in the game played in four of five)."""
        ctx = self.table.context(unit)
        floor_outcomes = FLOOR_OUTCOMES if floor_outcomes is None else floor_outcomes
        floor_songs = FLOOR_SONGS if floor_songs is None else floor_songs
        floor_k = self.table.chain_floor                    # the bar before may be let go when thin; the part, meter and habit never
        out = None
        for _ in range(NEW_TRIES):
            out = self.table.draw(ctx, rng, unit.values, floored=False, floor_k=floor_k, floor_outcomes=floor_outcomes, floor_songs=floor_songs)
            if ((rest_new and out == REST) or out not in cache) and (keep is None or keep(out)):
                return out
        for _ in range(NEW_TRIES):
            out = self.table.draw(ctx, rng, unit.values, floored=False, floor_k=floor_k, floor_outcomes=floor_outcomes, floor_songs=floor_songs)
            if keep is None or keep(out):
                return out
        return out


def _by_song(units) -> dict:
    by = defaultdict(list)
    for u in units:
        by[u.song, u.values.get("part", "")].append(u)
    return by


def compare(units, shape_list, by: str | None = None, rng_seed: int = 1, split: str = BY_GAME,
            votes: str = SONGS, floor=None, discount: float | None = None, covers: int = 0,
            cache: bool = False) -> list[Comparison]:
    """Fit each shape on the development half, score it on the held-out
    half (overall and by the value of `by`), and measure the spread of what
    it draws; best first. `floor`: a function of the development units
    giving the floor model, fitted once for every shape and scored alone
    too (FLOOR). `cache`: each shape also as the Cache mixture over it."""
    units = list(units)
    dev = [u for u in units if half_of(u, split) == DEVELOPMENT]
    held = [u for u in units if half_of(u, split) == HELD_OUT]
    groups = defaultdict(list)
    for u in held:
        groups[u.values.get(by, "") if by else ""].append(u)
    bottom = floor(dev) if floor else None
    out = []
    for shape in list(shape_list) + ([FLOOR] if bottom else []):
        if shape == FLOOR:
            t = Table((), floor=bottom)                # nothing counted: the floor's own likelihood and draws
        else:
            t = Table(shape, votes=votes, floor=bottom, discount=discount, covers=covers).fit(dev)
        out.append(Comparison(shape, t.score(held), {k: t.score(v) for k, v in groups.items()},
                              sum(1 for c in t.votes if len(c) == len(shape)), t.entries(),
                              simulate(t, held, random.Random(rng_seed))))
        if cache and shape != FLOOR:
            m = Cache(t, Table(tuple(k for k in RECALL_SHAPE if dev and k in dev[0].values), "recall").fit(recall_units(dev)))
            out.append(Comparison(shape + (CACHE,), m.score(held), {k: m.score(v) for k, v in groups.items()},
                                  out[-1].contexts, out[-1].entries, simulate_cache(m, held, random.Random(rng_seed))))
    out.sort(key=lambda c: -c.bits)
    return out


def simulate_cache(model: Cache, units, rng: random.Random, previous: str = "previous") -> tuple:
    """simulate() for a Cache: the urn run song by song, the spread of its draws beside the songs' own."""
    chained = previous in model.table.conditionings
    distinct, ostinato = [], []
    for us in _by_song(units).values():
        drawn, last, cache = [], None, Counter()
        for u in us:
            values = dict(u.values)
            if chained:
                values[previous] = last if last is not None else values.get(previous, "start")
            last = model.draw(Unit(u.song, u.game, u.outcome, values), last, cache, rng)
            cache[last] += 1
            drawn.append(last)
        real = [u.outcome for u in us]
        distinct.append((len(set(drawn)), len(set(real))))
        ostinato.append((Counter(drawn).most_common(1)[0][1] / len(us), Counter(real).most_common(1)[0][1] / len(us)))
    if not distinct:
        return (0.0, 0.0, 0.0, 0.0)
    n = len(distinct)
    return (sum(a for a, _ in distinct) / n, sum(b for _, b in distinct) / n,
            sum(a for a, _ in ostinato) / n, sum(b for _, b in ostinato) / n)


def simulate(table: Table, units, rng: random.Random, previous: str = "previous") -> tuple:
    """Draw an outcome for each unit, song by song in order (a conditioning
    named `previous` fed the last draw), and set the spread of the draws
    beside the songs' own: (distinct outcomes a song drawn, real; the
    share of its units that are its most common outcome drawn, real), means."""
    by_song = defaultdict(list)
    for u in units:
        by_song[u.song, u.values.get("part", "")].append(u)
    chained = previous in table.conditionings
    distinct, ostinato = [], []
    for us in by_song.values():
        drawn, last = [], "start"
        for u in us:
            values = dict(u.values)
            if chained:
                values[previous] = last
            last = table.draw(table.context(Unit(u.song, u.game, u.outcome, values)), rng, values)
            drawn.append(last)
        real = [u.outcome for u in us]
        distinct.append((len(set(drawn)), len(set(real))))
        ostinato.append((Counter(drawn).most_common(1)[0][1] / len(us), Counter(real).most_common(1)[0][1] / len(us)))
    if not distinct:
        return (0.0, 0.0, 0.0, 0.0)
    n = len(distinct)
    return (sum(a for a, _ in distinct) / n, sum(b for _, b in distinct) / n,
            sum(a for a, _ in ostinato) / n, sum(b for _, b in ostinato) / n)


def report(comparisons, columns=(), title: str = "") -> str:
    """The comparison as text: each shape's held-out bits a unit (and the
    gain over no context), its bits by column, its size and its spread."""
    base = next((c.bits for c in comparisons if c.shape == ()),
                next((c.bits for c in comparisons if c.shape == FLOOR), None))   # the gain over no context, or over the floor
    w = max(12, max(len(_shape(c.shape)) for c in comparisons))
    head = f"{'shape':{w}} {'bits':>6} {'gain':>6} " + " ".join(f"{str(col)[:7]:>7}" for col in columns) + \
        f" {'ctx':>6} {'entries':>7}  distinct drawn/real  ostinato drawn/real"
    lines = [title, head] if title else [head]
    for c in comparisons:
        gain = f"{c.bits - base:+.3f}" if base is not None else ""
        cols = " ".join(f"{c.by.get(col, float('nan')):7.3f}" for col in columns)
        s = c.spread or (0, 0, 0, 0)
        lines.append(f"{_shape(c.shape):{w}} {c.bits:6.3f} {gain:>6} {cols} {c.contexts:6d} {c.entries:7d}"
                     f"  {s[0]:6.1f} / {s[1]:<6.1f}     {s[2]:5.2f} / {s[3]:<5.2f}")
    return "\n".join(lines)


def _shape(shape: tuple) -> str:
    return "+".join(shape) if shape else "(none)"


#  table -> (its units from the rhythm module's songs, the chain every shape starts from, each extra tried on its end)
SPECS = {
    "rhythm": ("units", ("part", "meter"), ("tempo", "previous", "place", "chord", "habit")),
    "rhythm_habits": ("rhythm_habit_units", ("part",), ()),
    "values": ("value_units", ("part", "value"), ("meter", "tempo", "place", "beat", "previous", "habit")),
    "habits": ("habit_units", ("part",), ()),
    "bass": ("bass_units", ("part", "meter"), ("tempo", "shape", "chord", "next", "previous", "habit")),
    "bass_habits": ("bass_habit_units", ("part",), ()),
    "drums": ("drum_units", ("part", "meter"), ("tempo", "place", "kit", "previous", "habit")),
    "drum_habits": ("drum_habit_units", ("part",), ()),
    "voicings": ("voicing_units", ("part", "shape"), ("bass", "width", "previous", "habit")),
    "widths": ("width_units", ("part", "shape"), ("parts", "bass", "previous")),
    "chords": ("chord_units", ("part", "mode"), ("meter", "tempo", "previous", "before", "place", "form", "habit", "motion")),
    "degrees": ("degree_units", ("part", "mode"), ("meter", "tempo", "previous", "before", "place", "form", "habit", "motion")),
    "shapes": ("shape_units", ("part", "mode", "degree"), ("tempo", "previous", "habit")),
    "changes": ("change_units", ("part", "meter"), ("mode", "tempo", "place", "previous", "habit")),
    "cadences": ("cadence_units", ("part", "mode"), ("form", "length", "habit")),
    "loops": ("loop_units", ("part", "mode"), ("last",)),
    "form": ("form_units", ("part", "meter"), ("tempo", "index", "letters", "previous", "habit")),
    "lengths": ("length_units", ("part", "meter"), ("tempo", "kind", "index", "previous", "habit")),
    "letters": ("letters_units", ("part", "meter"), ("tempo", "parts")),
    "contours": ("phrases:contour_units", ("part", "mode"), ("place", "form", "source", "relation", "previous", "habit")),
    "relations": ("phrases:relation_units", ("part", "mode"), ("place", "form", "previous", "habit")),
    "endings": ("phrases:ending_units", ("part", "mode"), ("ends_part", "last", "contour", "place", "previous", "habit")),
    "peaks": ("phrases:peak_units", ("part", "mode"), ("contour", "place", "previous")),
    "moves": ("phrases:move_units", ("part", "mode"), ("place", "tone", "contour", "quarter", "previous", "habit")),
    "texture": ("texture_units", ("part", "meter"), ("tempo", "place", "form", "previous", "habit")),
    "presence": ("presence_units", ("part", "meter"), ("tempo", "place", "form", "others", "previous", "habit")),
    "band": ("band_units", ("part",), ("meter", "tempo")),
    "voices": ("voices_units", ("part",), ("band", "meter", "tempo")),
    "doubles": ("double_units", ("part",), ("band",)),
    "layers": ("layer_units", ("part",), ()),
    "parts": ("parts_units", ("part",), ("band", "tempo")),
}
FORM_TABLES = ("form", "lengths", "letters")   # the form's tables take a level (rhythm.LEVELS)
SURE_ONLY = ("chords", "degrees", "shapes", "cadences", "loops")   # the tables by degree: only songs whose tonic is sure (rhythm.tonic_sure)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="compare the shapes of a table on the readings")
    ap.add_argument("table", choices=sorted(SPECS))
    ap.add_argument("--db", help="the readings database (default: the product's)")
    ap.add_argument("--game", help="only this game's songs")
    ap.add_argument("--parts", help="only these parts, comma-separated")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--split", choices=(BY_GAME, BY_SONG), default=BY_GAME)
    ap.add_argument("--votes", choices=(SONGS, SHARES), default=SONGS)
    ap.add_argument("--floor", choices=("none", "cells"), default="none")
    ap.add_argument("--discount", type=float, default=0.0, help="absolute discounting by this much a vote; 0: Witten-Bell")
    ap.add_argument("--covers", type=int, default=None, help="how many of the chain's first values the floor accounts for (cells: 2)")
    ap.add_argument("--base", help="the chain every shape starts from (default: the table's)")
    ap.add_argument("--extras", help="each tried on the chain's end, comma-separated (default: the table's)")
    ap.add_argument("--no-game", action="store_true", help="leave out the per-game shapes")
    ap.add_argument("--cache", action="store_true", help="each shape also as the song's own mixture over it (Cache)")
    ap.add_argument("--recall", action="store_true", help="print the recall shares by part (and habit) instead")
    ap.add_argument("--unsure", action="store_true", help="the tables by degree: count the songs whose tonic is unsure too")
    ap.add_argument("--level", choices=("part", "section"), default="part", help="the form's tables: the form reader's level")
    ap.add_argument("--length", default="4", help="the phrase tables: the phrase length in bars, or 'part' (default 4)")
    args = ap.parse_args(argv)
    from . import rhythm, store
    db = store.connect(args.db)
    builder, base, extras = SPECS[args.table]
    if builder.startswith("phrases:"):
        from . import phrases
        songs, left = phrases.load(db, args.game)
        length = "part" if args.length == "part" else int(args.length)
        units = getattr(phrases, builder.split(":", 1)[1])(songs, length=length)
    else:
        songs, left = rhythm.load(db, args.game)
        if args.table in SURE_ONLY:
            units = getattr(rhythm, builder)(songs, sure_only=not args.unsure)
        elif args.table in FORM_TABLES:
            units = getattr(rhythm, builder)(songs, level=args.level)
        else:
            units = getattr(rhythm, builder)(songs)
    print(f"{len(songs)} songs counted, left out: {left}", file=sys.stderr)
    if args.parts:
        keep = set(args.parts.split(","))
        units = [u for u in units if u.values["part"] in keep]
    parts = [p for p in rhythm.PARTS if any(u.values["part"] == p for u in units)]
    if args.base is not None:
        base = tuple(x for x in args.base.split(",") if x)
    if args.extras is not None:
        extras = tuple(x for x in args.extras.split(",") if x)
    floor = rhythm.BarCells if args.floor == "cells" else None
    covers = args.covers if args.covers is not None else (len(rhythm.BarCells.COVERS) if floor else 0)
    if args.recall:
        t = Table(tuple(k for k in RECALL_SHAPE if k in units[0].values), "recall").fit(recall_units(units))
        for c in sorted(t.votes, key=lambda c: (len(c), [str(x) for x in c])):
            n = sum(t.votes[c].values())
            print(f"{'+'.join(str(x) for x in c) or '(all)':36} songs {t.songs[c]:5d}  " +
                  "  ".join(f"{k} {t.votes[c].get(k, 0) / n:.2f}" for k in RECALL))
        return 0
    cs = compare(units, shapes(base, extras, not args.no_game, covers), by="part", rng_seed=args.seed, split=args.split,
                 votes=args.votes, floor=floor, discount=args.discount or None, covers=covers, cache=args.cache)
    dev = sum(1 for u in units if half_of(u, args.split) == DEVELOPMENT)
    print(report(cs, parts, f"{args.table}: {len(units)} units, {dev} development, {len(units) - dev} held-out; "
                            f"split by {args.split}, votes {args.votes}, floor {args.floor} (covers {covers}), "
                            f"{'discount ' + str(args.discount) if args.discount else 'Witten-Bell'}"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
