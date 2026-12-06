"""
The channel layout and the timing grid, and the echo planning and sustain helpers that the score of a Classic song
(`score.py`, `--classic --score`) and the tests read. The note writers that were here are Classic's and live with
it, `bitcomposer/classic/pattern.py`.
"""

from .it_format import (
    ITPattern, ITNote, NOTE_CUT, NOTE_OFF,
    FX_VOLUME_SLIDE, FX_SET_PAN, FX_SPECIAL,
)


# ── Channel assignments ──

CH_MELODY = 0
CH_HARMONY = 1
CH_HARMONY2 = 2
CH_HARMONY3 = 3
CH_BASS = 4
CH_ARP = 5
# Echo returns. The SNES fed its voices through one hardware delay with a
# per-voice send; a tracker fakes that with delayed, quieter copies of each
# sent part on channels of their own. The lead's three taps share two
# channels (first and third on one), each harmony voice has one channel for
# both of its taps (held chords rarely collide), and the arp's two taps get
# a channel each (fast notes would).
CH_ECHO1 = 12                 # lead, taps 1 and 3
CH_ECHO2 = 13                 # lead, tap 2
CH_ECHO_HARMONY = (14, 15, 16)
CH_ECHO_ARP = (17, 18)
CH_ECHO_ALL = (CH_ECHO1, CH_ECHO2) + CH_ECHO_HARMONY + CH_ECHO_ARP

NUM_CHANNELS = 19

# Role of every channel, in order, written into the song message as a
# "layout:" line so a player can group faders (the player's ECHO bus) without
# hard-coding this table. "echo.<role>" marks a return of that role.
CHANNEL_ROLES = ["melody", "harmony", "harmony", "harmony", "bass", "arp",
                 "kick", "snare", "hihat", "tom", "crash", "openhat",
                 "echo.melody", "echo.melody",
                 "echo.harmony", "echo.harmony", "echo.harmony",
                 "echo.arp", "echo.arp"]
assert len(CHANNEL_ROLES) == NUM_CHANNELS

# Timing grid. IT plays 4 rows per quarter note at the speed/tempo pairing we
# write, so one bar of 4/4 is 16 rows and a 64-row pattern holds 4 bars.
# Drum templates are 16 steps of one 16th note each — one step per row.
ROWS_PER_BEAT = 4
ROWS_PER_BAR = 16

# Tonal channels that can ring (drums naturally stop)
TONAL_CHANNELS = [CH_MELODY, CH_HARMONY, CH_HARMONY2, CH_HARMONY3, CH_BASS, CH_ARP,
                  *CH_ECHO_ALL]


# ── Note endings ──

# Sample indices (1-based) whose sample has a sustain loop and a release
# tail. Set per song by the composer. A note on one of these ends with a
# note-off, which lets the tail play; anything else still gets a hard cut.
RELEASE_INSTRUMENTS: set[int] = set()


def end_note(instrument: int) -> int:
    """The note value that ends a note on this instrument: NOTE_OFF for a
    voice with a release tail, NOTE_CUT otherwise."""
    return NOTE_OFF if instrument in RELEASE_INSTRUMENTS else NOTE_CUT


# ── Effects ──


def echo_send_rows(pattern: ITPattern, src: int, hold: int = 0, rest: int = 0,
                   accent: float = 0.0) -> set[int]:
    """Rows of src's note-ons that the echo should carry.

    The SNES echoed every note a voice played; we can choose. With hold,
    rest and accent all 0 every note is sent. A note is sent when it is held
    for at least `hold` rows or is followed by a rest of at least `rest`
    rows, so held notes and phrase endings get a tail and fast runs stay
    dry. With accent > 0 only notes at or above that fraction of the
    channel's loudest note-on are sent: an arp's strong and normal steps,
    not its weak ones, so the repeats sit on the figure's shape instead of
    filling every gap between plucks.
    """
    events = [r for r in range(pattern.rows) if pattern.data[r][src].note != 0]
    floor = 0
    if accent > 0:
        vols = [pattern.data[r][src].volume if pattern.data[r][src].volume != 255 else 64
                for r in events if pattern.data[r][src].note not in (NOTE_CUT, NOTE_OFF)]
        floor = accent * max(vols) if vols else 0
    sent = set()
    for i, r in enumerate(events):
        if pattern.data[r][src].note in (NOTE_CUT, NOTE_OFF):
            continue
        vol = pattern.data[r][src].volume if pattern.data[r][src].volume != 255 else 64
        if floor and vol < floor:
            continue
        end = events[i + 1] if i + 1 < len(events) else pattern.rows
        if hold == 0 and rest == 0:
            sent.add(r)
            continue
        if end - r >= hold:
            sent.add(r)
            continue
        if rest and end < pattern.rows and pattern.data[end][src].note in (NOTE_CUT, NOTE_OFF):
            after = events[i + 2] if i + 2 < len(events) else pattern.rows
            if after - end >= rest:
                sent.add(r)
    return sent


def plan_echo(pattern: ITPattern, src: int, taps, hold: int = 0, rest: int = 0,
              accent: float = 0.0) -> dict[int, list[tuple[int, ITNote]]]:
    """Echo events for src, on a timeline that runs past the pattern's end.

    `taps` is a list of (dst_channel, delay_rows, level, inst_map[, pan]);
    inst_map maps a source instrument to the (darker) one the tap plays, or
    is None; pan (0-255), if given, is written as an Xxx effect on the copy's
    note row, so taps on one channel can still bounce between sides.
    Several taps may share a channel: where two land on one row the louder
    wins, and a copy's end (the source note's cut, note-off or next note-on,
    shifted by the delay) is written only while that copy still owns the
    channel, so a later tap never cuts an earlier one short.

    Each copy also carries the effect column the source has under its note
    (harmony fades, vibrato), so a stab's echo decays like the stab. Those
    cells are written only where the return channel has nothing.

    Returns {dst_channel: [(row, ITNote)]} with rows that may be >= rows;
    apply_echo_taps keeps the in-pattern part; the rest is Classic's to carry over (classic/pattern.py, apply_echo_spill_taps).
    """
    events = [r for r in range(pattern.rows) if pattern.data[r][src].note != 0]
    sent = echo_send_rows(pattern, src, hold, rest, accent)
    by_channel: dict[int, list] = {}
    for i, r in enumerate(events):
        if r not in sent:
            continue
        cell = pattern.data[r][src]
        end = events[i + 1] if i + 1 < len(events) else pattern.rows
        end_cell = pattern.data[end][src] if end < pattern.rows else None
        vol = cell.volume if cell.volume != 255 else 64
        for dst, delay, level, inst_map, *more in taps:
            pan = more[0] if more else None
            ticks = more[1] if len(more) > 1 else 0
            inst = (inst_map or {}).get(cell.instrument, cell.instrument)
            if end_cell is not None and end_cell.note in (NOTE_CUT, NOTE_OFF):
                end_note_value = end_cell.note
            else:
                end_note_value = end_note(inst)
            copy = ITNote(note=cell.note, instrument=inst, volume=max(1, int(vol * level)))
            if ticks:
                # A sub-row delay (the slap echo): SDx holds the note x ticks.
                copy.effect, copy.effect_val = FX_SPECIAL, 0xD0 | max(1, min(15, int(ticks)))
            elif pan is not None:
                copy.effect, copy.effect_val = FX_SET_PAN, max(0, min(255, int(pan)))
            by_channel.setdefault(dst, []).append(
                (r + delay, level, copy, end + delay, end_note_value, r, delay))
    out: dict[int, list[tuple[int, ITNote]]] = {}
    for dst, items in by_channel.items():
        items.sort(key=lambda t: (t[0], -t[1]))
        chosen = []
        for item in items:
            if chosen and chosen[-1][0] == item[0]:
                continue                      # same row: the louder tap was first
            chosen.append(item)
        evs = []
        for k, (row, _, note, end_row, end_value, src_row, delay) in enumerate(chosen):
            evs.append((row, note))
            next_row = chosen[k + 1][0] if k + 1 < len(chosen) else None
            stop = end_row if next_row is None else min(end_row, next_row)
            for r in range(src_row + 1, min(stop - delay, pattern.rows)):
                c = pattern.data[r][src]
                if c.note == 0 and c.effect:
                    evs.append((r + delay, ITNote(effect=c.effect,
                                                  effect_val=_scaled_effect(c, note.volume / 64.0))))
            if next_row is None or end_row < next_row:
                evs.append((end_row, ITNote(note=end_value)))
        out[dst] = evs
    return out


def _scaled_effect(cell: ITNote, level: float) -> int:
    """A copy's effect parameter. A plain volume slide down (D0y) is in
    absolute units per tick, so at a third of the level it would die three
    times as fast; scale it with the level (floor 1) so the copy fades in
    proportion. Fine slides and every other effect are copied as they are."""
    if cell.effect == FX_VOLUME_SLIDE and cell.effect_val & 0xF0 == 0:
        return max(1, round((cell.effect_val & 0x0F) * level))
    return cell.effect_val


def apply_echo_taps(pattern: ITPattern, src: int, taps, hold: int = 0, rest: int = 0,
                    accent: float = 0.0):
    """Write the echo of src into the pattern for every tap (see plan_echo).

    Events past the pattern end are dropped: patterns are shared between
    order positions, so a tail cannot spill into whichever one happens to
    come next (Classic's apply_echo_spill_taps handles the safe cases).
    """
    for dst, evs in plan_echo(pattern, src, taps, hold, rest, accent).items():
        for row, note in evs:
            if row >= pattern.rows:
                continue
            if note.note == 0 and pattern.data[row][dst].note != 0:
                continue                      # an effect never displaces a note event
            pattern.data[row][dst] = note


def apply_fade(pattern: ITPattern, channel: int, fade_in: bool = False,
               fade_out: bool = False, rows_count: int = 8):
    """Fade a channel in over the first rows_count rows or out over the last.

    The volume column of each note-on inside the window is scaled, so new
    notes come in at the faded level, and empty rows get a volume slide so
    held notes move too. The previous version only wrote slides: a slide-up
    on notes that already carried their full volume made the intro *louder*
    than the song, and a slide-down was undone by the next note's volume
    column, so fade-outs stepped back up every beat.
    """
    def scale_note(cell: ITNote, factor: float):
        if cell.note == 0 or cell.note in (NOTE_CUT, NOTE_OFF):
            return
        base = cell.volume if cell.volume != 255 else 64
        cell.volume = max(1, min(64, int(round(base * factor))))

    if fade_in:
        n = min(rows_count, pattern.rows)
        for r in range(n):
            cell = pattern.data[r][channel]
            scale_note(cell, (r + 1) / n)
            if cell.note == 0 and cell.effect == 0:
                cell.effect = FX_VOLUME_SLIDE
                cell.effect_val = 0x10  # slide up 1 per tick
    if fade_out:
        n = min(rows_count, pattern.rows)
        start = pattern.rows - n
        for r in range(start, pattern.rows):
            cell = pattern.data[r][channel]
            scale_note(cell, 1.0 - (r - start) / n)
            if cell.note == 0 and cell.effect == 0:
                cell.effect = FX_VOLUME_SLIDE
                cell.effect_val = 0xF1  # fine slide down 1 per row


# ── Sustain management ──


def _pattern_last_note_rings(pat: ITPattern, ch: int) -> int:
    """If a channel's last event is a note (not a cut), return its instrument
    (so it rings past the pattern end); 0 otherwise."""
    last_inst = 0
    for row in range(pat.rows):
        cell = pat.data[row][ch]
        if cell.note == NOTE_CUT or cell.note == NOTE_OFF:
            last_inst = 0
        elif cell.note != 0:
            last_inst = cell.instrument or -1
    return last_inst


def silence_inactive_channels(orders: list[int], patterns: list[ITPattern]):
    """Insert NOTE_CUT at row 0 to prevent notes ringing across pattern boundaries.

    If a channel had a ringing note in the previous pattern and the current
    pattern has no early event on that channel, insert a cut at row 0.

    The cut is written into the pattern itself. A pattern can sit at several
    order positions, but a cut on a channel that is silent for its first
    max_ring rows is harmless wherever it plays — it either stops something
    that was ringing in or stops nothing. The old deep-copy-per-order approach
    left every song carrying orphaned, unplayed patterns and defeated the
    order-list reuse the composer works to produce.
    """
    max_ring = 12  # match the in-pattern safety net

    for ord_idx in range(1, len(orders)):
        prev_pat = patterns[orders[ord_idx - 1]]
        cur_pat = patterns[orders[ord_idx]]

        for ch in TONAL_CHANNELS:
            ringing = _pattern_last_note_rings(prev_pat, ch)
            if not ringing:
                continue
            has_early_event = any(
                cur_pat.data[row][ch].note != 0
                for row in range(min(max_ring, cur_pat.rows)))
            if not has_early_event:
                # Keep whatever effect the cell carried (a fade slide, say).
                cur_pat.data[0][ch].note = end_note(ringing)
                cur_pat.data[0][ch].instrument = 0
                cur_pat.data[0][ch].volume = 255
