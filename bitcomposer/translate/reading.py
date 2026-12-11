"""A song read: its notes, beat, parts, key, chords and form, from its snapshot."""
import hashlib
import json
import math
import os
import statistics
from dataclasses import dataclass, field

from . import beat, events, form as form_mod, harmony, measures as measures_mod, phase as phase_mod, roles as roles_mod


@dataclass
class Reading:
    id: str                          # the snapshot's hash
    file: str
    folder: str
    game: str
    title: str
    composer: str
    driver: str | None
    song: events.Song
    grid: beat.Grid | None           # None: free time
    roles: list = field(default_factory=list)
    key: tuple | None = None         # (tonic pitch class, "major"/"minor", fit)
    scale: tuple | None = None       # (tonic pitch class, the scale's name in harmony.MODES, fit)
    chords: list = field(default_factory=list)
    form: form_mod.Form | None = None   # its parts and loop
    measures: dict = field(default_factory=dict)   # the yardsticks it shares with the generator's songs
    echo: dict = field(default_factory=dict)       # the song's echo as the SNES chip had it at key-on (echo_of_notes): volume, delay_ms, feedback,
                                                   # and each voice's share of notes that send (voice_N); kept as features of source "echo"
    vibrato: dict = field(default_factory=dict)    # each voice's vibrato on its held notes (vibrato_of_notes, round 72); features of source "vibrato"
    bends: dict = field(default_factory=dict)      # each voice's notes bent to another pitch that holds (bends_of_notes); features of source "bends"


ECHO_FIELDS = ("volume", "delay_ms", "feedback")

# Vibrato (round 72): a note HELD this long or more may carry it; it CARRIES vibrato when its pitch writes swing back and
# forth through VIBRATO_CYCLES full cycles or more, each swing VIBRATO_MIN_DEPTH cents or more about the centre (a slide is
# monotonic, a one-off bend is one swing); a swing of VIBRATO_TRILL cents or more is a trill, counted apart. The length
# classes the word's shares are counted by, in seconds. The hold was 0.35 s (the player's old rule's threshold, kept as
# the count's) until the held bends were read: at 170 beats a minute a beat is 0.35 s, so a fast song's written tune had
# almost no note long enough (one note in a whole written song), where Mega Man X's leads waver on 0.77 of their notes of
# 0.3 s or more (the bend census's looser test, not note_vibrato's). 0.3 s is the long note of the bend census, and the
# first class starts there, so a note the performance may give vibrato always has a class (performance.VIBRATO_HOLD is
# the same number). A reading made before counted the first class from 0.35 s.
VIBRATO_HOLD = 0.3
VIBRATO_CYCLES = 1.5
VIBRATO_MIN_DEPTH = 3.0
VIBRATO_TRILL = 90.0
VIBRATO_CLASSES = ((0.3, 0.5), (0.5, 1.0), (1.0, 2.0), (2.0, float("inf")))
# A BEND THAT HOLDS: a note keyed on and then moved most of a semitone or more to another pitch that then holds (a guitar
# note pushed up a whole step ~110 ms in and held). Most pitch writes while a note sounds are not that: the driver writes
# the NEXT note's pitch just as a note ends, within a few ms of its end, on nearly every note (Spark Mandrill's lead
# voices: 328 of 347 and 346 of 383 notes have their last write within 40 ms of their end). A write is a held bend when it
# moves BEND_STEP semitones or more from the pitch held before it (the key-on pitch, or the last held bend's), comes before
# the note's last BEND_TAIL seconds, and holds BEND_HOLD seconds or more before the next pitch write (or the note's end).
BEND_STEP = 0.9                       # semitones from the pitch held before: most of a semitone (a vibrato's swing is a tenth of one)
BEND_HOLD = 0.040                     # seconds the new pitch must sound before the next write: a slide's steps come every 16 ms
BEND_TAIL = 0.040                     # seconds: a write in the note's last this-many is the driver setting the next note's pitch
# A bend INTO a note lands early in it; a move that lands later is another note played on the same key-on (a slur, below)
# or a late slide, and is no bend. Final Fantasy VI's tunes and counters hold 468 first moves upward: 227 land 0.5
# to 0.7 of the way through the note (two notes of equal length on one key-on, 0.15 to 0.5 s in), 233 in its first 0.4,
# none between; Mega Man X's 233 land in the first 0.4 of the note in 218 and within 0.15 s of key-on in 224.
BEND_EARLY = 0.45                     # of the note's length: a bend lands in the note's first this-much
BEND_SOON = 0.2                       # seconds from key-on: and within this (a slurred line's first move comes 0.37 s in on Shadow)
# A SLURRED NOTE: in a note whose first held move lands late, each held move the pitch reaches at once is another note
# played on the same key-on, and is kept as a note where the notes are stored (store.pack). "At once": SLUR_STEP seconds
# before the move lands the pitch still sounds within half a BEND_STEP of the pitch held before it. A pitch that takes
# longer to get there is a slide, and stays inside the note it is in. Measured before the rule was set, by the time
# from the first pitch write off the pitch held before to the landing: Final Fantasy VI's 1,628 held moves in late notes
# are reached with no write on the way in 1,381 (the tunes of Shadow, Under Martial Law, Strago, Gau and Cyan, the
# basses of Setzer and Slam Shuffle) and by a slide of 40 to 120 ms in 231 (221 of them Slam Shuffle's accompaniment, a
# slide into every note); Super Castlevania IV's 1,759 with none in 1,722; EarthBound's 1,641 by a slide of 120 ms or
# more in 1,384, and with none in 5; Secret of Mana's 35 and Super Metroid's 90 by such a slide every one; Mega Man
# X's 99 with none in 25 and in under 40 ms in 18.
SLUR_STEP = 0.040                     # seconds: the pitch gets to a slurred note within this (a slide's steps come every 16 ms)
# A HALF-WRITTEN pitch (round 179): the SNES chip's pitch is two registers, the low byte and the high, written one after the
# other, and the decoder notes the pitch after each write. Where a pitch crosses a high-byte boundary the register holds, between
# the two writes, the new low byte under the old high byte: a value as much as a semitone off that lasts under a tenth of a
# millisecond and is never heard. A value the next write replaces within this many seconds is left out before the swings are
# counted (FFVI: 23,223 such values, every one across a high-byte change, and no other pitch write under 1 ms from the next).
VIBRATO_HALF_WRITTEN = 0.001


def vibrato_class(seconds: float) -> int | None:
    """Which length class a held note falls in (0 to 3), None under the hold."""
    for k, (lo, hi) in enumerate(VIBRATO_CLASSES):
        if lo <= seconds < hi:
            return k
    return None


def note_vibrato(note) -> dict | None:
    """What a decoded note (spc.notes.Note: its key-on pitch register and its `bends`, (time, register) while it
    sounds) carries of periodic pitch modulation: None where none, else {"depth": cents either side of the centre (the
    median half swing), "rate": Hz (one cycle per two swings), "onset": seconds from key-on to the modulation's start
    (the first extreme less a quarter cycle), "rise": the first swing's depth over the median (1.0: no rise),
    "trill": whether the swings are a trill's (VIBRATO_TRILL cents or more)}. A half-written pitch (VIBRATO_HALF_WRITTEN)
    is not a swing: counted as one, each made two extra turns, so a vibrato across a high-byte boundary read three times
    as fast and deeper than it is played, and a slide across two read as a vibrato."""
    p0 = note.pitch
    bends = [b for i, b in enumerate(note.bends) if i + 1 == len(note.bends) or note.bends[i + 1][0] - b[0] >= VIBRATO_HALF_WRITTEN]
    if p0 <= 0 or len(bends) < 3:
        return None
    series = [(0.0, 0.0)] + [(t - note.start, 1200.0 * math.log2(p / p0)) for t, p in bends if p > 0]
    ext, n, i = [], len(series), 1
    while i < n - 1:                                       # local extremes, a plateau's first point, the ends left out
        t, c = series[i]
        j = i
        while j + 1 < n and series[j + 1][1] == c:
            j += 1
        if j >= n - 1:
            break
        prev, nxt = series[i - 1][1], series[j + 1][1]
        if (c > prev and c > nxt) or (c < prev and c < nxt):
            ext.append((t, c))
        i = j + 1
    swings = [(t0, t1, abs(c1 - c0) / 2.0) for (t0, c0), (t1, c1) in zip(ext, ext[1:])]
    best, run = [], []                                     # the longest run of consecutive swings deep enough
    for s in swings:
        if s[2] >= VIBRATO_MIN_DEPTH:
            run.append(s)
        else:
            best, run = (run if len(run) > len(best) else best), []
    best = run if len(run) > len(best) else best
    if len(best) < 2 * VIBRATO_CYCLES:
        return None
    periods = [b[1] - a[1] for a, b in zip(best, best[2:])]
    if not periods or min(periods) <= 0:
        return None
    depth = statistics.median(s[2] for s in best)
    rate = 1.0 / statistics.median(periods)
    return {"depth": depth, "rate": rate, "onset": max(0.0, best[0][0] - 0.25 / rate), "rise": best[0][2] / depth if depth else 1.0,
            "trill": depth >= VIBRATO_TRILL}


def vibrato_of_notes(notes) -> dict:
    """Each voice's vibrato over its held notes (VIBRATO_HOLD or longer), from the decoded notes, round 72:
    {"voice_N_held": how many notes it held, "voice_N_vib": how many of them carry vibrato (trills left out),
    "voice_N_held_K" and "voice_N_vib_K": the same by length class K (VIBRATO_CLASSES), "voice_N_depth",
    "voice_N_rate", "voice_N_onset": the medians over its vibrato notes (cents, Hz, seconds)}; a voice with no held
    note has no entries. FFVI (the vocabulary's 68 songs, round 179's count, the half-written pitches left out): the
    tune's held notes carry vibrato in 0.18 of cases, the counter's in 0.11, the accompaniment's in 0.06, the bass's in
    0.08; over the songs with any, the depth's median is 24 cents on the tune (quartiles 16 to 31) and 22 on the counter,
    the rate 5.7 Hz (4.5 to 6 on every tune: round 72's "15 to 19 Hz in a third of them" was the half-written pitches
    counted as swings), the onset a median 0.7 s from key-on, so a tune's note held under half a second never carries
    it, one held half a second to a second in 0.09 of cases, one held over a second in half."""
    held, vib, depths, rates, onsets = {}, {}, {}, {}, {}
    for n in notes:
        if n.end is None or getattr(n, "noise", False) or n.pitch <= 0:
            continue
        k = vibrato_class(n.end - n.start)
        if k is None:
            continue
        v = n.voice
        held.setdefault(v, [0, 0, 0, 0])[k] += 1
        r = note_vibrato(n)
        if r is None or r["trill"]:
            continue
        vib.setdefault(v, [0, 0, 0, 0])[k] += 1
        depths.setdefault(v, []).append(r["depth"])
        rates.setdefault(v, []).append(r["rate"])
        onsets.setdefault(v, []).append(r["onset"])
    out = {}
    for v in sorted(held):
        out[f"voice_{v}_held"] = float(sum(held[v]))
        out[f"voice_{v}_vib"] = float(sum(vib.get(v, [0, 0, 0, 0])))
        for k in range(len(VIBRATO_CLASSES)):
            out[f"voice_{v}_held_{k}"] = float(held[v][k])
            out[f"voice_{v}_vib_{k}"] = float(vib.get(v, [0, 0, 0, 0])[k])
        if v in depths:
            out[f"voice_{v}_depth"] = statistics.median(depths[v])
            out[f"voice_{v}_rate"] = statistics.median(rates[v])
            out[f"voice_{v}_onset"] = statistics.median(onsets[v])
    return out


def note_bends(note) -> list:
    """A decoded note's bends that hold (spc.notes.Note: its key-on pitch register and its `bends`, (time, register)
    while it sounds), in time order: [(semitones from the pitch held before it, seconds from key-on)], empty for none.
    A write counts where it moves BEND_STEP semitones or more from the pitch held before it (the key-on pitch at first,
    then the last bend counted), comes before the note's last BEND_TAIL seconds and holds BEND_HOLD seconds or more
    before the next write or the note's end; a write that does not count leaves the pitch held before as it was, so a
    slide counts once, where it lands and holds, and a vibrato (swings of a tenth of a semitone) never counts. The
    driver's write of the next note's pitch at a note's end is in its last BEND_TAIL and never holds that long. On Mega
    Man X's Spark Mandrill (the whole file, spc.convert.score_of) the two lead guitars' voices 2 and 7 hold 23 and 57
    such moves, 19 and 38 of them upward, a whole step at the median, the landing 112 and 121 ms into the note."""
    end = note.end
    if end is None or note.pitch <= 0 or getattr(note, "noise", False):
        return []
    writes = [(t, p) for t, p in note.bends if p > 0]
    out, held = [], 0.0
    for i, (t, p) in enumerate(writes):
        semitones = 12.0 * math.log2(p / note.pitch)
        until = min(writes[i + 1][0], end) if i + 1 < len(writes) else end
        if t < end - BEND_TAIL and abs(semitones - held) >= BEND_STEP and until - t >= BEND_HOLD:
            out.append((semitones - held, t - note.start))
            held = semitones
    return out


def lands_late(when: float, length: float) -> bool:
    """Whether a note's first held move, `when` seconds into a note `length` seconds long, lands too late to be a bend
    into it: past its first BEND_EARLY, or more than BEND_SOON seconds in."""
    return when > BEND_SOON or when > BEND_EARLY * length


def note_slurs(note) -> list:
    """The notes slurred on a decoded note's key-on, in time order: [(semitones from the key-on pitch, seconds from
    key-on)], empty for a note that holds none. A note whose first held move (note_bends) lands late (`lands_late`) holds
    another note at each held move its pitch reaches at once: SLUR_STEP seconds before the move lands, the pitch still
    sounds within half a BEND_STEP of the pitch held before it (a vibrato on the note before is well inside that). A
    held move reached by a slide starts no note, and the pitch it lands on is what a later slurred note is measured
    from. A note bent early (a bend into it, and its release) holds no slur."""
    moves = note_bends(note)
    if not moves or not lands_late(moves[0][1], note.end - note.start):
        return []
    writes = [(t, 12.0 * math.log2(p / note.pitch)) for t, p in note.bends if p > 0]
    out, held = [], 0.0
    for semitones, when in moves:
        before = note.start + when - SLUR_STEP
        was = 0.0                                            # the pitch sounding SLUR_STEP before the landing: the key-on's, or
        for t, at in writes:                                 # the last write's by then
            if t > before:
                break
            was = at
        if abs(was - held) < BEND_STEP / 2:
            out.append((held + semitones, when))
        held += semitones
    return out


def bends_of_notes(notes, unpitched=()) -> dict:
    """Each voice's bends that hold (note_bends), from the decoded notes: {"voice_N_notes": the notes read (pitched and
    ended), "voice_N_up": how many of them are bent up and held (their first held bend upward and early in the note, in
    its first BEND_EARLY and within BEND_SOON seconds of key-on: a bend and its release back down is a bend up),
    "voice_N_down": how many bent down first, as early, "voice_N_late": how many whose first held move lands later than
    that (another note on the same key-on, a slur, or a late slide: no bend), "voice_N_slurs": the notes slurred on
    those notes' key-ons (note_slurs: the notes the store keeps beside the voice's keyed ones, so the voice's notes
    are its "notes" and its "slurs" together; none on a note in `unpitched`, the decoded notes whose sample's pitch
    was not read, which the store keeps whole), "voice_N_moves": the held moves in all (a note bent and released
    holds two), and where any is bent up,
    "voice_N_size": the median semitones of those first upward bends and "voice_N_when": the median seconds from key-on
    to them}; a voice with no note read has no entries. The count is the note's, by its first bend, since a performance keys a note on under its written pitch and bends it up
    to it. Across 39 games 2% of the tune's notes are bent up or down and held (Contra III 13.7%, EarthBound 10.8%);
    Spark Mandrill's voice 2 bends 17 of its 346 notes up and holds them, voice 7 32 of 382 (and 2 down), a whole step
    90 and 70 ms in at the median. Bent-up notes are local high points 2 to 3 times as often as plain notes and longer
    (a median 250 to 460 ms against 100 to 200); the bend comes 14 to 233 ms into the note by the game."""
    counts, sizes, whens = {}, {}, {}
    whole = {id(n) for n in unpitched}
    for n in notes:
        if n.end is None or getattr(n, "noise", False) or n.pitch <= 0:
            continue
        c = counts.setdefault(n.voice, {"notes": 0, "up": 0, "down": 0, "late": 0, "slurs": 0, "moves": 0})
        c["notes"] += 1
        moves = note_bends(n)
        if not moves:
            continue
        c["moves"] += len(moves)
        semitones, when = moves[0]
        if lands_late(when, n.end - n.start):
            c["late"] += 1
            if id(n) not in whole:
                c["slurs"] += len(note_slurs(n))
        elif semitones > 0:
            c["up"] += 1
            sizes.setdefault(n.voice, []).append(semitones)
            whens.setdefault(n.voice, []).append(when)
        else:
            c["down"] += 1
    out = {}
    for v in sorted(counts):
        for name, value in counts[v].items():
            out[f"voice_{v}_{name}"] = float(value)
        if v in sizes:
            out[f"voice_{v}_size"] = statistics.median(sizes[v])
            out[f"voice_{v}_when"] = statistics.median(whens[v])
    return out


def echo_of_notes(notes, sample_keys: dict | None = None) -> dict:
    """The song's echo from its decoded notes (spc.notes.Note: the echo registers as they stood at key-on), round 70:
    {"volume": the echo volume of full (EVOL, the louder side's magnitude, the median over the notes that send),
    "delay_ms": the delay (EDL x 16 ms, the most common), "feedback": the feedback's magnitude (EFB, the median),
    "opposite": 1.0 where most of the notes that send found the echo volume's two sides of opposite signs (the wide
    echo: Mega Man X's is -0.56 on the left and +0.56 on the right in every song; the volume keeps the magnitude), and
    "voice_N": each voice's share of its notes that send (EON with echo writes on and a delay), and since round 82
    "sample_K": each sample's, K its key (`sample_keys`: the SNES chip's source number -> the sample's key, the BRR hash the
    readings key notes by; the source number itself without), as the game toggles a channel's echo note by note (Wild
    West's channel 4 holds its hat dry and its pitched blip wet)}; the three zero where no note sends. FFVI's echo volume is 0.20 of full in 70 of its 82 songs (round 69: quartiles 0.20..0.20), its
    delay 80 ms in every one, its feedback 0.78 at the median (0.55..0.78); the written songs sent at score.ECHO_WET
    0.4 with a "slap" delay of 48-144 ms, 6 dB wetter than the game ever plays on every sending voice, which was
    heard as vibrato and blur."""
    import statistics
    from collections import Counter
    by_voice, by_sample, sending = {}, {}, []
    for n in notes:
        send = bool(n.echo and n.echo_writes and n.echo_delay > 0)
        by_voice.setdefault(n.voice, []).append(send)
        if getattr(n, "sample", None) is not None:
            by_sample.setdefault((sample_keys or {}).get(n.sample, n.sample), []).append(send)
        if send:
            sending.append(n)
    out = {f"voice_{v}": sum(sends) / len(sends) for v, sends in sorted(by_voice.items())}
    out.update({f"sample_{i}": sum(sends) / len(sends) for i, sends in sorted(by_sample.items(), key=lambda kv: str(kv[0]))})   # keys or source numbers
    if sending:
        out["volume"] = statistics.median(max(abs(x) for x in n.echo_volume) for n in sending)
        out["delay_ms"] = float(Counter(round(n.echo_delay * 1000) for n in sending).most_common(1)[0][0])
        out["feedback"] = statistics.median(abs(n.echo_feedback) for n in sending)
        out["opposite"] = float(2 * sum(1 for n in sending if n.echo_volume[0] * n.echo_volume[1] < 0) > len(sending))
    else:
        out.update(volume=0.0, delay_ms=0.0, feedback=0.0, opposite=0.0)
    return out


def manifest(folder: str) -> dict:
    """The game folder's entry in a drivers.json beside it (spc_check's), if any."""
    parent, name = os.path.split(os.path.abspath(folder))
    path = os.path.join(parent, "drivers.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as fh:      # JSON is UTF-8: Windows' cp1252 cannot decode a composer's ō
        entry = json.load(fh).get(name, {})
    return entry if isinstance(entry, dict) else {"driver": entry}


def beat_and_parts(song) -> tuple:
    """The song's beat (None: free time) and each voice's part, the bar set
    again from the bass and its phase from where the song repeats itself;
    a voice echoing another is left out of the beat."""
    echoed = roles_mod.echoes(song)          # an echo's notes sit off the grid: a sure one is left out of the beat
    sure = {v for v, (u, delay, sureness) in echoed.items() if sureness >= roles_mod.ECHO_HELD}
    # (an echo found by the looser rule names a doubling but stays in the beat: which voices the beat is read
    #  from moves its level and its grid in dozens of songs, an open item of docs/idiom/phase-1-readers.md)
    grid = beat.find([(p.start, p.level, p.voice) for p in song.notes if p.voice not in sure])
    roles = roles_mod.assign(song, grid, echoed)
    if grid:
        bass = {x.voice for x in roles if x.role == roles_mod.BASS}
        beat.rebar(grid, [grid.beats(p.start) for p in song.notes if p.voice in bass])
        phase_mod.find(grid, song)
        drums = {x.voice for x in roles if x.role == roles_mod.DRUMS}   # the kit's voices alone: a snare-named sample on a
        beat.rebar_kit(grid, {piece: [grid.beats(p.start) for p in song.notes   # pitched part's voice (New Continent's one-pitch
                                      if p.voice in drums and p.sample is not None and p.sample.piece == piece]   # pedal) is no backbeat
                              for piece in beat.KIT_SIGNS})   # each section's bar from its kit (round 105)
    return grid, roles


def read(snap, seconds: float | None = None, song: events.Song | None = None) -> Reading:
    """Read a snapshot as music (song: its notes, if already played)."""
    song = song or events.play(snap, seconds)
    return _read(song, snap)


def of_score(score, song: events.Song | None = None, id: str | None = None, game: str = "", title: str = "",
             composer: str = "", driver: str | None = None, grid: beat.Grid | None = None) -> Reading:
    """Read a score (spc.convert.Score) as music, through the readers a
    snapshot goes through: a snapshot's score names itself; a generated one
    is named by the arguments, and may bring its own beat (`grid`: the
    generator's, which it knows), the beat reader then left out."""
    song = song or events.of_score(score)
    if score.snap is not None:
        return _read(song, score.snap, grid)
    r = _read(song, None, grid)
    r.id = id or hashlib.sha1(repr([(p.voice, round(p.start, 4), p.midi) for p in song.notes]).encode()).hexdigest()[:20]
    r.game, r.title, r.composer, r.driver = game or score.game, title or score.title, composer or score.artist, driver
    return r


def _read(song: events.Song, snap, grid: beat.Grid | None = None) -> Reading:
    roles_mod.split_melodic_pieces(song, grid)           # a tune on the drum channel is a voice of its own (round 83)
    if grid is None:
        grid, roles = beat_and_parts(song)
    else:
        roles = roles_mod.assign(song, grid, roles_mod.echoes(song))
    if roles_mod.split_second_instruments(song, roles, grid):   # a second instrument in its own register on a channel under
        roles = roles_mod.assign(song, grid, roles_mod.echoes(song))   # the tune is a voice of its own (round 89)
    source = snap.source if snap is not None else ""
    folder = os.path.basename(os.path.dirname(os.path.abspath(source))) if source else ""
    m = manifest(os.path.dirname(os.path.abspath(source))) if source else {}
    t = snap.tags if snap is not None else None
    r = Reading(hashlib.sha1(snap.raw).hexdigest()[:20] if snap is not None else "", os.path.basename(source), folder,
                m.get("game") or (t.game if t else "") or folder, (t.title if t else "") or "",
                m.get("composer") or (t.artist if t else "") or "", m.get("driver"), song, grid, roles)
    r.echo = echo_of_notes([p.note for p in song.notes if p.note is not None],
                           {p.note.sample: p.sample.key for p in song.notes if p.note is not None and p.sample is not None})
    r.vibrato = vibrato_of_notes([p.note for p in song.notes if p.note is not None])
    r.bends = bends_of_notes([p.note for p in song.notes if p.note is not None],
                             unpitched=[p.note for p in song.notes if p.note is not None and p.midi is None])
    if grid:
        r.chords = harmony.chords(song, grid, roles)
        r.scale = harmony.scale(song, grid, roles, r.chords)       # (tonic, the scale's name, fit)
        r.key = (r.scale[0], "major" if r.scale[1] in harmony.MAJOR_MODES else "minor", r.scale[2])
        r.form = form_mod.read(song, grid)
        score = measures_mod.of_reading(r)
        r.measures = measures_mod.measure(score) if score else {}
    return r
