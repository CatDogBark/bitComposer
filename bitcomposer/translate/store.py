"""The readings, kept: a SQLite database on the user's machine (never in
the repository: a game's notes are its music, its samples its files).

A song is kept by its snapshot's hash with the translator's version that
read it, so only what changed is read again. Its notes are kept a voice at
a time as packed arrays (a soundtrack is a few hundred thousand notes),
beside what was read from them: the beat, the key, each voice's part, the
chords, the form (its parts and loop), and features for the measures packs are made from and the
generator's songs are held against."""
import json
import sqlite3
import math
from array import array
from pathlib import Path

SCHEMA = 5                           # 2: songs.loose; 3: songs.loop_*, form; 4: form.level; 5: samples.piece
VERSION = "19"                       # the translator's; a song read by another is read again (9: round 77's drum clause; 10: the note's rate;
                                     # 11: round 82's echo send a sample; 12: round 83's melodic kit pieces as voices; 13: round 89's second
                                     # instruments as voices, and the pad on a drum-named sample no kit; 14: round 90, a voice doubling
                                     # the tune or parallel with it for half its notes, stretch by stretch, is the melody's; 15: the readers
                                     # as 2.3.0 has them. 14 stood from 2026-11-07 while rounds 102, 105, 107, 175 and 179 and the
                                     # translator's edges changed what is read, so a "14" may be any of them; 16: a loose beat's steps
                                     # as fine as its onsets, beat._steps; 17: the echo's opposite sides kept; 18: a second lead read
                                     # bar by bar, roles.shadow_bars; 19: the notes slurred on one key-on kept as notes, a
                                     # note eight fields wide). It moves whenever a
                                     # reader's change can alter a reading: tests/test_reader_lock.py holds the readers' files to it.

TABLES = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS songs (
    id TEXT PRIMARY KEY, file TEXT, folder TEXT, game TEXT, title TEXT, composer TEXT, driver TEXT,
    seconds REAL, version TEXT,
    bpm REAL, meter INTEGER, division INTEGER, on_grid REAL, swing REAL,
    key_tonic INTEGER, key_mode TEXT, key_fit REAL, loose INTEGER,
    loop_bar INTEGER, loop_bars INTEGER, loop_seconds REAL);
CREATE TABLE IF NOT EXISTS samples (
    song TEXT, idx INTEGER, key TEXT, start INTEGER, loop INTEGER, f0 REAL, offset REAL,
    frames INTEGER, loops INTEGER, piece TEXT, PRIMARY KEY (song, idx));   -- piece: the drum namer's name
CREATE TABLE IF NOT EXISTS voices (
    song TEXT, voice INTEGER, role TEXT, of INTEGER, evidence TEXT, notes BLOB, PRIMARY KEY (song, voice));
CREATE TABLE IF NOT EXISTS beats (song TEXT PRIMARY KEY, beats BLOB, bars BLOB);
CREATE TABLE IF NOT EXISTS chords (song TEXT, start REAL, end REAL, root INTEGER, shape TEXT, fit REAL);
CREATE TABLE IF NOT EXISTS features (song TEXT, source TEXT, name TEXT, value REAL, PRIMARY KEY (song, source, name));
CREATE TABLE IF NOT EXISTS form (song TEXT, idx INTEGER, label TEXT, bar INTEGER, bars INTEGER, start REAL, of INTEGER,
    level TEXT, PRIMARY KEY (song, idx));     -- level: 'part' (a phrase) or 'section' (a short phrase and its repeats)
CREATE INDEX IF NOT EXISTS chords_song ON chords (song);
"""
NOTE_FIELDS = 8                      # start and length in beats, midi (NaN: unpitched), level, pan, sample index (-1: noise), rate
                                      # (the SNES chip's pitch register as a note: 60 the sample at 32 kHz, 48 an octave under; NaN unknown),
                                      # slurred (1: a note played on the key-on of the note before it, with no strike of its own; 0: keyed)


def default_path() -> Path:
    from ..packs.library import data_dir      # beside the packs made from it
    return data_dir() / "readings.db"


def connect(path=None) -> sqlite3.Connection:
    path = Path(path) if path else default_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.executescript(TABLES)
    row = db.execute("SELECT value FROM meta WHERE key = 'schema'").fetchone()
    old = int(row[0]) if row else SCHEMA
    if old < 2:
        db.execute("ALTER TABLE songs ADD COLUMN loose INTEGER")   # a beat followed loosely, on no grid
    if old < 3:
        for column in ("loop_bar INTEGER", "loop_bars INTEGER", "loop_seconds REAL"):
            db.execute(f"ALTER TABLE songs ADD COLUMN {column}")
    if 3 <= old < 4:
        db.execute("ALTER TABLE form ADD COLUMN level TEXT")
    if old < 5 and "piece" not in {r[1] for r in db.execute("PRAGMA table_info(samples)")}:
        db.execute("ALTER TABLE samples ADD COLUMN piece TEXT")
    db.execute("INSERT OR REPLACE INTO meta VALUES ('schema', ?)", (str(SCHEMA),))
    db.commit()
    return db


def known(db, song_id: str) -> bool:
    """Whether the song is kept, read by this version."""
    row = db.execute("SELECT version FROM songs WHERE id = ?", (song_id,)).fetchone()
    return bool(row) and row[0] == VERSION


CURRENT = "version = ?"              # the condition, on the songs table, that a song was read by this version; its argument is VERSION


def outdated(db) -> dict:
    """The songs kept that another version read, by game: {game: how many}. They are not counted (rhythm.load,
    phrases.load): a newer reader reads a song otherwise, its rows may not even be this version's shape (2.0.0's hold
    six fields a note where seven are read now, and the count stopped on them), and nothing here can read them again,
    since the game's files are not kept. An import of the game reads them again and replaces them (known)."""
    return {game or "": n for game, n in db.execute(
        "SELECT game, COUNT(*) FROM songs WHERE version IS NULL OR version != ? GROUP BY game ORDER BY game", (VERSION,))}


def pack(notes, grid, sample_index: dict, slurs: bool = True) -> bytes:
    """A voice's notes as a packed array, NOTE_FIELDS a note. A note that holds slurred notes (reading.note_slurs: its
    pitch stepped to another note's while it sounded, with no new key-on) is kept as the notes it is: it ends where the
    first of them starts, and each of them is a note of its own after it, at the pitch stepped to, with the keyed note's
    level, side and sample (a slurred note has no key-on to set its own) and marked slurred. The readers upstream (the
    beat, the bar, the key, the parts, the form) saw one note a key-on and are not asked again: only what is counted
    from the stored notes sees the slurred ones. `slurs` False keeps a note a key-on (a kit's voice: a drum's falling
    pitch is no second hit), and so is a note whose pitch was not read. Final Fantasy VI's Shadow keys its tune 36 times
    in what is read of it and plays 97 notes."""
    from .reading import note_slurs                         # (here, so that opening the readings loads no reader)
    a = array("f")
    nan = float("nan")
    for p in notes:
        chip = getattr(p, "note", None)
        pitch = getattr(chip, "pitch", 0) if chip is not None else 0
        level, pan, sample = p.level, p.pan, sample_index.get(p.sample.key, -1) if p.sample is not None else -1
        rate = 60.0 + 12.0 * math.log2(pitch / 4096) if pitch and pitch > 0 else nan   # the rate as a note (round 78)
        cuts = note_slurs(chip) if slurs and chip is not None and p.midi is not None and p.end is not None else []
        times = [p.start] + [p.start + when for _, when in cuts] + [p.end]
        for k, (t0, t1) in enumerate(zip(times, times[1:])):
            up = cuts[k - 1][0] if k else 0.0               # semitones over the key-on's pitch
            start = grid.beats(t0) if grid else t0
            end = (grid.beats(t1) if grid else t1) if t1 is not None else nan
            a.extend((start, end - start, p.midi + up if p.midi is not None else nan, level, pan, sample,
                      rate + up, 1.0 if k else 0.0))
    return a.tobytes()


def unpack(blob: bytes) -> list[tuple]:
    a = array("f")
    a.frombytes(blob)
    return [tuple(a[i:i + NOTE_FIELDS]) for i in range(0, len(a), NOTE_FIELDS)]


def keep(db, reading) -> None:
    """Keep a song's reading, replacing an older one, and the lead pass's marks on it (LEAD_MARKS)."""
    r = reading
    sid = r.id
    for table in ("songs", "samples", "voices", "beats", "chords", "form"):
        db.execute(f"DELETE FROM {table} WHERE {'id' if table == 'songs' else 'song'} = ?", (sid,))
    db.execute("DELETE FROM features WHERE song = ? AND source = 'soundtrack'", (sid,))
    db.execute(f"DELETE FROM features WHERE song = ? AND ({LEAD_MARKS})", (sid,))
    g = r.grid
    f = r.form
    db.execute("INSERT INTO songs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
        sid, r.file, r.folder, r.game, r.title, r.composer, r.driver, r.song.seconds, VERSION,
        g.bpm if g else None, g.meter if g else None, g.division if g else None, g.on_grid if g else None,
        g.swing if g else None, r.key[0] if r.key else None, r.key[1] if r.key else None, r.key[2] if r.key else None,
        int(g.loose) if g else None, f.loop_bar if f else None, f.loop_bars if f else None,
        f.loop_seconds if f else None))
    index = {}
    for i, s in enumerate(r.song.samples.values()):
        index[s.key] = i
        db.execute("INSERT INTO samples VALUES (?,?,?,?,?,?,?,?,?,?)",
                   (sid, i, s.key, s.addr[0], s.addr[1], s.f0, s.offset, s.frames, int(s.loops), s.piece))
    by_voice = {}
    for p in r.song.notes:
        by_voice.setdefault(p.voice, []).append(p)
    roles = {x.voice: x for x in r.roles}
    for v, notes in by_voice.items():
        x = roles.get(v)
        evidence = dict(x.evidence) if x else {}
        if g and v in g.lags:
            evidence["lag_ms"] = round(g.lags[v] * 1000, 1)     # keyed this far behind the others
        if g and v in g.ornaments:
            evidence["roll"] = True                             # left out of the grid
        db.execute("INSERT INTO voices VALUES (?,?,?,?,?,?)", (
            sid, v, x.role if x else None, x.of if x else None, json.dumps(evidence) if evidence else None,
            pack(notes, g, index, slurs=not (x and x.role == "drums"))))   # (roles.DRUMS)
    if g:
        db.execute("INSERT INTO beats VALUES (?,?,?)", (sid, array("d", g.beat_times).tobytes(),
                                                       array("d", g.bar_times).tobytes()))
    for c in r.chords:
        db.execute("INSERT INTO chords VALUES (?,?,?,?,?,?)", (sid, c.start, c.end, c.root, c.shape, c.fit))
    rows = [(p, "part") for p in (f.parts if f else [])] + [(p, "section") for p in (f.sections if f else [])]
    for i, (p, level) in enumerate(rows):
        db.execute("INSERT INTO form VALUES (?,?,?,?,?,?,?,?)", (sid, i, p.label, p.bar, p.bars, p.start, p.of, level))
    db.executemany("INSERT INTO features VALUES (?,?,?,?)",
                   [(sid, "soundtrack", k, float(v)) for k, v in r.measures.items()])
    keep_echo(db, sid, getattr(r, "echo", None) or {})
    keep_vibrato(db, sid, getattr(r, "vibrato", None) or {})
    keep_bends(db, sid, getattr(r, "bends", None) or {})
    db.commit()


# The lead pass's marks (lead.py): each voice's loudness rendered alone (source "render", "voice_lufs_<voice>") and the
# relabel (source "lead"). They were made on the old reading's voices, a newer reader may number the voices otherwise, and
# the relabel is undone as the voices' roles are written again, so a song kept again loses them. Left in, they had
# lead.passed say the pass had run on a game read again since, and the tables counted on the reader's label say so in
# their source. The song's rendered loudness (render/loudness_dbfs, round 59) is the converted song's, not the reader's,
# and is kept.
LEAD_MARKS = "source = 'lead' OR (source = 'render' AND name LIKE 'voice_lufs_%')"

ECHO = "echo"                        # the features source the song's echo is kept under (reading.echo_of_notes's dict; round 70)
VIBRATO = "vibrato"                  # and each voice's vibrato on its held notes (reading.vibrato_of_notes's dict; round 72)
BENDS = "bends"                      # and each voice's notes bent to another pitch that holds (reading.bends_of_notes's dict)


def keep_echo(db, sid: str, echo: dict) -> None:
    """A song's echo (reading.echo_of_notes) as features of source ECHO, replacing an older one; nothing for an empty dict."""
    _keep_features(db, sid, ECHO, echo)


def keep_vibrato(db, sid: str, vibrato: dict) -> None:
    """A song's voices' vibrato (reading.vibrato_of_notes) as features of source VIBRATO, replacing an older one."""
    _keep_features(db, sid, VIBRATO, vibrato)


def keep_bends(db, sid: str, bends: dict) -> None:
    """A song's voices' held bends (reading.bends_of_notes) as features of source BENDS, replacing an older one. A song
    read before they were has none, and its counts take it as never read for them (rhythm.bend_units), not as unbent."""
    _keep_features(db, sid, BENDS, bends)


def _keep_features(db, sid: str, source: str, values: dict) -> None:
    db.execute("DELETE FROM features WHERE song = ? AND source = ?", (sid, source))
    if values:
        db.executemany("INSERT INTO features VALUES (?,?,?,?)", [(sid, source, k, float(v)) for k, v in values.items()])
    db.commit()


def forget(db, ids) -> int:
    """Take songs out of the readings, by id: their row in `songs` and every row of theirs in a table that holds a song's
    (any with a `song` column: the samples, voices, beats, chords, form and every source of features, the lead pass's
    marks among them), so that no count over the readings finds them. The tables are found in the database rather
    than listed, so that a table added later is not missed. Returns how many of the songs were kept."""
    ids = list(dict.fromkeys(ids))
    tables = [t for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
              if "song" in {c[1] for c in db.execute(f"PRAGMA table_info({t})")}]
    gone = 0
    for i in range(0, len(ids), 500):                      # under SQLite's limit on a statement's parameters (999 before 3.32)
        some = ids[i:i + 500]
        marks = ",".join("?" * len(some))
        gone += db.execute(f"DELETE FROM songs WHERE id IN ({marks})", some).rowcount
        for t in tables:
            db.execute(f"DELETE FROM {t} WHERE song IN ({marks})", some)
    db.commit()
    return gone


def features(db, songs, source: str = "soundtrack") -> dict:
    """The measures kept for these songs: name -> their values."""
    out = {}
    for sid in songs:
        for name, value in db.execute("SELECT name, value FROM features WHERE song = ? AND source = ?",
                                      (sid, source)):
            out.setdefault(name, []).append(value)
    return out
