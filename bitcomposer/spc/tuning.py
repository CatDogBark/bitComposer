"""
What pitch a BRR sample sounds at its own rate (32 kHz, pitch 0x1000), so
that a voice's pitch register names a note.

A looped sample's loop usually holds a whole number of cycles, which pins
the period down: the shortest of the periods dividing the loop length that
repeats nearly perfectly is a whole number of cycles (its multiples repeat
too; its fractions do not), and the cycle is the shortest fraction of it
the wave repeats at, since a cycle is rarely a whole number of samples
(FFVI's bass loops hold 28 cycles of 169.14 samples: every 1184 repeats,
seven cycles). Loops that are not a whole number of clean cycles (an
ensemble, a chorus) and samples without a loop (a pluck) are measured by
autocorrelation over the periods a note can have, 25 Hz to 4 kHz, a
one-shot past its attack, a long one where it has settled. Either way a period only
counts once the waveform has stopped resembling itself (at a short enough
lag every smooth wave "repeats"), and a shorter period is judged on the
wave smoothed to its low harmonics, the ones the ear names a pitch by: the
noise riding on a plucked bass's cycles matches an octave down a little
better, but does not make a cycle two cycles long. When nothing repeats (a
drum, a noise burst) there is no pitch: None.

A period found in a loop is then held against the loop's own lines
(_confirmed). A loop laid end to end is exactly periodic, so its spectrum
is lines at whole numbers of cycles a loop, and three things the
similarity cannot see are plain in them: a period a few percent off the
true one, which still repeats at 0.95 and puts every note a semitone out;
a tone above 4 kHz, whose period is shorter than the shortest lag tried;
and a loop of noise, which repeats perfectly at its own length and at
nothing shorter, and was given its length as its period.
"""
import math

RATE = 32000
LONGEST = RATE // 25         # periods, in samples, a pitched note can have
SHORTEST = RATE // 4000
CLEAN = 0.95                 # how well a loop-dividing period must repeat
PITCHED = 0.6                # below this, nothing repeats: no pitch
APART = 0.5                  # a wave has moved on from itself once its similarity falls below this
NEARLY = 0.9                 # a shorter period repeating this well, against a longer one, is the period
HARMONICS = 8                # a shorter period is judged on the wave smoothed to this many of its harmonics
HALF = 0.5                   # semitones: a period this far from the loop's strongest line names its notes a semitone out
HOLDS = 0.98                 # a series of lines holds a loop's power when all but a fiftieth is on it
LOW = 16                     # the harmonics a loop taken whole as one cycle must have power on to be one
NOTHING = 0.125              # ... and a loop with under this share of its power on them is no cycle: noise, a hiss, a rattle.
                             # An eighth: of the 561 loops of 39 games taken whole, the 31 under it were measured as noise
                             # or as nothing decidable (and by ear, 2026-12-08, six of them are drums and percussion; the
                             # highest of those has 0.114); no loop measured right has under 0.16
RING = 0.01                  # a drum-named loop taken whole with under this share on its first two lines is a drum's ring


def _similarity(x, lag: int) -> float:
    """Normalised correlation of x with itself `lag` samples on."""
    n = len(x) - lag
    if n < 16:
        return 0.0
    a, b = x[:n], x[lag:]
    num = sum(p * q for p, q in zip(a, b))
    den = math.sqrt(sum(p * p for p in a) * sum(q * q for q in b))
    return num / den if den else 0.0


def _at(x, lag: float) -> float:
    """Similarity at a lag between whole samples, x interpolated."""
    i = int(lag)
    f = lag - i
    if f < 1e-6:
        return _similarity(x, i)
    n = len(x) - i - 1
    if n < 16:
        return 0.0
    a = x[:n]
    b = [(1 - f) * p + f * q for p, q in zip(x[i:i + n], x[i + 1:i + 1 + n])]
    num = sum(p * q for p, q in zip(a, b))
    den = math.sqrt(sum(p * p for p in a) * sum(q * q for q in b))
    return num / den if den else 0.0


def _smoothed(x, width: int) -> list:
    """x through a moving average `width` wide (its first null at the frequency of that period)."""
    if width <= 1:
        return x
    out, acc = [], 0.0
    for i, v in enumerate(x):
        acc += v
        if i >= width:
            acc -= x[i - width]
        if i >= width - 1:
            out.append(acc)
    return out


def _apart(x, hi: int) -> int | None:
    """The first lag at which x no longer resembles itself."""
    lag = SHORTEST
    while lag <= hi:
        if _similarity(x, lag) < APART:
            return lag
        lag += max(1, lag // 50)
    return None


def _cycle(x, period: float, lo: int) -> float:
    """The shortest whole fraction of `period` (down to lag `lo`) the wave
    repeats at nearly as well, each judged on the wave smoothed to HARMONICS
    of it. A fraction of a period is a period only if every fraction it
    divides is too, so only those are tried."""
    found = {1}
    k = 2
    while period / k >= max(lo, SHORTEST):
        q = period / k
        if all(k // d in found for d in range(2, k) if k % d == 0) and _similarity(x, round(q)) >= 0.5 * _at(x, period):
            s = _smoothed(x, round(q / HARMONICS))
            if _at(s, q) >= NEARLY * _at(s, period):
                found.add(k)
        k += 1
    return period / max(found)


def _autocorrelation(x, rate: int) -> tuple[float | None, float]:
    """The fundamental by autocorrelation, past the lag where the wave has
    moved on from itself: coarse lags first, then the region of the first
    one repeating nearly as well as the best (a longer one may be a
    multiple of it) at every lag, then any fraction of that it repeats at.
    With it, how well the wave repeats at best."""
    hi = min(LONGEST, len(x) // 2)
    start = _apart(x, hi) if hi > SHORTEST else None
    if start is None:
        return None, 0.0
    coarse, lag = [], start
    while lag <= hi:
        coarse.append((_similarity(x, lag), lag))
        lag += max(1, lag // 50)
    best = max(coarse, default=(0.0, 0))[0]
    if best < PITCHED:
        return None, best
    for s, lag in coarse:                      # the first region repeating nearly as well
        if s >= NEARLY * best:
            return rate / _cycle(x, _peak(x, lag, start, hi), start), best
    return None, best


def _peak(x, lag: int, lo: int, hi: int) -> float:
    """Climb from `lag` to the top of its similarity peak, then place the
    top between whole lags (a parabola through the three around it): a
    period is rarely a whole number of samples, and a whole-sample lag is
    off by several cents at the pitches notes have."""
    s = _similarity(x, lag)
    for step in (1, -1):
        while lo <= lag + step <= hi:
            t = _similarity(x, lag + step)
            if t <= s:
                break
            lag, s = lag + step, t
    a, c = _similarity(x, lag - 1), _similarity(x, lag + 1)
    bend = a - 2 * s + c
    return lag + (0.5 * (a - c) / bend if bend < 0 else 0.0)


def _fft(re: list, im: list) -> None:
    """The discrete Fourier transform of re + i*im in place; the length a power of two."""
    n = len(re)
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j |= bit
        if i < j:
            re[i], re[j] = re[j], re[i]
            im[i], im[j] = im[j], im[i]
    size = 2
    while size <= n:
        half = size >> 1
        step = -2.0 * math.pi / size
        wr, wi = [math.cos(step * k) for k in range(half)], [math.sin(step * k) for k in range(half)]
        for a in range(0, n, size):
            for k in range(half):
                b, c = a + k, a + k + half
                tr, ti = re[c] * wr[k] - im[c] * wi[k], re[c] * wi[k] + im[c] * wr[k]
                re[c], im[c] = re[b] - tr, im[b] - ti
                re[b] += tr
                im[b] += ti
        size <<= 1


def _lines(loop: list) -> list:
    """The power of a loop's lines: at index c, the line at c cycles a loop (0 to half the loop's length), as the SNES
    chip's interpolation colours the sample (snes_chip.GAUSS_RESPONSE: it dulls what sits near the sample's own rate, so
    a line there is not the sound's strongest for being the wave's). The loop is laid on a power of two of points
    between its samples, which keeps every line at its whole number of cycles; the dulling that laying does is taken
    out again."""
    from .snes_chip import GAUSS_RESPONSE as g
    n = len(loop)
    size = 1
    while size < n:
        size <<= 1
    mean = sum(loop) / n
    re = [0.0] * size
    for j in range(size):
        at = j * n / size
        i = int(at)
        f = at - i
        re[j] = (1 - f) * loop[i] + f * loop[(i + 1) % n] - mean
    im = [0.0] * size
    _fft(re, im)
    norm = g[0] + 2 * sum(g[1:])
    out = [0.0]
    for c in range(1, n // 2 + 1):
        u = math.pi * c / n
        laid = (math.sin(u) / u) ** 4                       # the points between samples: a triangle's response, squared
        w = 2 * u
        chip = ((g[0] + sum(2 * g[k] * math.cos(k * w) for k in range(1, len(g)))) / norm) ** 2
        out.append((re[c] * re[c] + im[c] * im[c]) / laid * chip)
    return out


def _confirmed(loop: list, cycles: int, whole: bool) -> float | None:
    """The cycles a loop holds, given the count a repeating period claims, held against the loop's own lines; None for
    a loop that holds no cycle at all. Three corrections, each a fault found by measuring every sample of 39 games:

    - a near miss. A period within a few percent of the true one still repeats at CLEAN, and only the periods
      dividing the loop's length are tried: a loop of 1632 holding 46 cycles was read as 48 of 34 samples, 0.74 of a
      semitone sharp, past what a sample's offset can take out, so every note it played was named a semitone out.
      Where the strongest line sits HALF a semitone or more from the claimed count's nearest harmonic, the count is
      the line's (the line over that harmonic, where that is a whole number).
    - a tone too high for the lags. No period under SHORTEST samples is tried, so a 16-sample loop of two or three
      cycles (4 and 6 kHz) was read as one (2 kHz). Where a multiple of the count HOLDS the power, the largest such
      multiple is the count.
    - a loop that is no cycle. A loop laid end to end repeats perfectly at its own length whatever it holds, so the
      whole loop passed as the period where nothing shorter did (`whole`), and a loop of noise was given its length as
      a pitch: a snare read as a bass at MIDI 16. A loop taken whole with NOTHING on its first LOW harmonics holds no
      cycle. A bright single cycle (a buzz of 96 samples, two thirds of its power above the sixteenth harmonic) has
      plenty there and stays."""
    power = _lines(loop)
    total = sum(power)
    if total <= 0:
        return None
    top = max(range(1, len(power)), key=lambda c: power[c])
    harmonic = max(1, round(top / cycles))
    if abs(12 * math.log2(top / (harmonic * cycles))) > HALF and top % harmonic == 0:
        cycles = top // harmonic
    for m in range((len(power) - 1) // cycles, 1, -1):
        if sum(power[m * cycles::m * cycles]) >= HOLDS * total:
            cycles *= m
            break
    if whole and cycles == 1 and sum(power[1:LOW + 1]) < NOTHING * total:
        return None
    return cycles


def _clean_period(sample) -> tuple | None:
    """A looped sample's shortest period that divides its loop and repeats at CLEAN: (the loop, the loop laid end to
    end, the first lag it has moved on from itself by, the period); None for a one-shot or a loop with none."""
    if not (sample.loops and sample.loop_end - sample.loop_start >= SHORTEST):
        return None
    loop = list(sample.pcm[sample.loop_start:sample.loop_end])
    n = len(loop)
    x = (loop * (2 + 2 * LONGEST // n))[:max(2 * n, 2 * LONGEST + 256)]
    start = _apart(x, min(LONGEST, n)) or n
    periods = sorted({n // k for k in range(1, n // SHORTEST + 1) if n % k == 0 and start <= n // k <= LONGEST})
    for p in periods:
        if _similarity(x, p) >= CLEAN:
            return loop, x, start, p
    return None


def ring(sample) -> bool:
    """Whether a looped sample is a drum's ring where it was read as one long cycle: nothing shorter than its loop
    repeats (no divisor of it cleanly, no fraction of it by _cycle), and its first two lines hold under RING of its power, so its strong lines sit many times over the loop's
    rate and that rate is no pitch. For a sample the drum namer calls a drum (the caller's to ask): a tom's loop of
    576 samples with its lines at four and six times its rate was read as a bass at MIDI 20 through 3,208 notes (Lufia II),
    another's at nine times as a bass at MIDI 3 (Donkey Kong Country 2). By ear (2026-12-08) both are drums. A drum-named
    loop with its fundamental there keeps it: the namer calls many a bass sample a tom."""
    found = _clean_period(sample)
    if found is None or found[3] != len(found[0]):
        return False
    loop, x, start, p = found
    if round(len(loop) / _cycle(x, p, start)) != 1 or _confirmed(loop, 1, whole=True) != 1:
        return False                                        # read as several cycles a loop: its fundamental is one of those lines
    power = _lines(loop)
    total = sum(power)
    return total > 0 and sum(power[1:3]) < RING * total


def fundamental(sample, rate: int = RATE) -> float | None:
    """The sample's fundamental in Hz at `rate`, or None when it has none."""
    pcm = sample.pcm
    if sample.loops and sample.loop_end - sample.loop_start >= SHORTEST:
        found = _clean_period(sample)
        if found is None:
            loop = list(pcm[sample.loop_start:sample.loop_end])
            n = len(loop)
            return _autocorrelation((loop * (2 + 2 * LONGEST // n))[:max(2 * n, 2 * LONGEST + 256)], rate)[0]
        loop, x, start, p = found
        n = len(loop)
        cycle = _cycle(x, p, start)
        claimed = round(n / cycle)                          # a whole number of cycles a loop: p divides the loop, a cycle p
        held = _confirmed(loop, claimed, whole=p == n)
        if held is None:
            return None
        return rate / cycle if held == claimed else rate * held / n
    # a one-shot: past its attack, at 50 ms; a long one further along, where two places agree and each
    # repeats better than it did at 50 ms (a struck tone's pitch falls through its attack)
    span = 2 * LONGEST + 256
    early = _autocorrelation(list(pcm[min(len(pcm) // 4, rate // 20):][:span]), rate)
    later = [_autocorrelation(list(pcm[a:a + span]), rate) for a in (len(pcm) // 4, len(pcm) // 2) if a > rate // 20]
    if len(later) == 2 and all(f and best > early[1] for f, best in later) and abs(later[0][0] / later[1][0] - 1) < 0.03:
        return max(later, key=lambda f: f[1])[0]
    return early[0]


NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


ROUGH = 0.5                          # the least similarity a looped instrument's loop must repeat at for a rough fundamental (round 102)


def rough_fundamental(sample, rate: int = RATE) -> float | None:
    """A looped sample's fundamental where fundamental() finds none (round 102: a distorted guitar's loop repeats too roughly
    for CLEAN or PITCHED, and its notes had no pitch at all): the shortest lag between 40 and 1000 Hz at which the loop
    repeats at ROUGH or better and within NEARLY of its best lag (a power chord's sub-octave repeats as well as its root;
    the shorter lag is the note), as Hz at `rate`; None for a one-shot or a loop that never repeats that well. Rough: a
    register, not a tuning; its notes' fraction of a semitone is taken out as every sample's is."""
    if not sample.loops or sample.loop_end is None or sample.loop_end - sample.loop_start < SHORTEST:
        return None
    loop = list(sample.pcm[sample.loop_start:sample.loop_end])
    n = len(loop)
    x = (loop * (2 + 2 * LONGEST // n))[:max(2 * n, 2 * LONGEST + 256)]
    lo, hi = max(SHORTEST, rate // 1000), min(LONGEST, rate // 40, len(x) // 2)
    sims = [(_similarity(x, lag), lag) for lag in range(lo, hi + 1)]
    best = max(sims, default=(0.0, 0))[0]
    if best < ROUGH:
        return None
    lag = next(l for s, l in sims if s >= NEARLY * best)   # the first region repeating nearly as well as the best
    if lag == n and _confirmed(loop, 1, whole=True) is None:   # the loop's own length and nothing shorter, on a loop of noise:
        return None                                            # no register either (fundamental()'s third correction)
    return rate / _cycle(x, _peak(x, lag, lo, hi), lo)        # climbed to its peak and placed between whole lags, as fundamental() does


def midi(f0: float, pitch: int) -> float:
    """The MIDI note (cents as the fraction) a sample with fundamental f0
    plays at pitch register `pitch`."""
    return 69 + 12 * math.log2(f0 * pitch / 0x1000 / 440)


def name(m: float) -> str:
    n = round(m)
    cents = round(100 * (m - n))
    return f"{NAMES[n % 12]}{n // 12 - 1}" + (f" {cents:+d}c" if cents else "")
