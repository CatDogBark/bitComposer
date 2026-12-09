"""The reader's version, held to the reader's files.

A song's reading is kept with the version of the code that read it (translate/store.py's VERSION): an import reads
again a song another version read and leaves alone one this version read, and the counts take only this version's
songs. That holds only while the version moves with the reader. It stood at "14" from 2026-11-07 while five rounds
and a review changed what a song is read as, so a game imported again kept its old readings without a word, and
readings two versions apart were counted as one.

These tests hold the files that decide what a reading is (READERS) to the version they were at
(reader_lock.json: the version, and each file's sha256). A change to one of them fails here until the lock is
written again, `python tests/test_reader_lock.py --write`, and the one who writes it answers one question first:

- **can the change alter what a song is read as** (a note, a part, the beat, the key, the chords, the form, the
  kit's names, the echo, the vibrato, the lead pass's choice, or how any of them is kept)? Then move store.VERSION
  in the same change, and say in the changelog that games are to be imported again;
- **if it cannot** (a comment, a message, a refactor with the same readings), write the lock again under the same
  version and say so in the pull request.

The lock is never written again to make a failing change pass without that answer. The emulator is a package of its
own with its own version and is not held here; neither is the converter the lead pass renders through
(spc/convert.py), whose sound has its own check (CONTRIBUTING.md)."""
import hashlib
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
LOCK = os.path.join(HERE, "reader_lock.json")
READERS = (                           # the files that decide what a song's reading holds, from the repository's top
    "bitcomposer/spc/__init__.py",    # the snapshot read, its samples found
    "bitcomposer/spc/brr.py",         # a sample decoded
    "bitcomposer/spc/emulate.py",     # the emulator's log of the SNES chip's registers
    "bitcomposer/spc/notes.py",       # the notes that log holds
    "bitcomposer/spc/snes_chip.py",   # the SNES chip's envelopes and interpolation
    "bitcomposer/spc/tuning.py",      # a sample's fundamental
    "bitcomposer/translate/events.py",    # the notes as a song's events
    "bitcomposer/translate/beat.py",      # the beat and the bar
    "bitcomposer/translate/phase.py",     # where the bar starts
    "bitcomposer/translate/roles.py",     # each voice's part
    "bitcomposer/translate/drums.py",     # the kit's pieces by sound
    "bitcomposer/translate/harmony.py",   # the key and the chords
    "bitcomposer/translate/form.py",      # the form and the loop
    "bitcomposer/translate/measures.py",  # the measures kept beside a reading
    "bitcomposer/translate/reading.py",   # the reading whole: the echo and the vibrato too
    "bitcomposer/translate/lead.py",      # the lead pass: the tune's voice by what is heard
    "bitcomposer/translate/store.py",     # how a reading is kept, and the version itself
)


def checksums() -> dict:
    """Each reader file by its path: the sha256 of its text, line ends as "\\n"."""
    out = {}
    for name in READERS:
        with open(os.path.join(ROOT, *name.split("/")), "rb") as fh:
            out[name] = hashlib.sha256(fh.read().replace(b"\r\n", b"\n")).hexdigest()
    return out


def version() -> str:
    from bitcomposer.translate import store
    return store.VERSION


class ReaderLock(unittest.TestCase):
    def setUp(self):
        with open(LOCK, encoding="utf-8") as fh:
            self.lock = json.load(fh)

    def test_the_version_is_the_one_the_readers_were_locked_at(self):
        self.assertEqual(self.lock["version"], version(),
                         "store.VERSION moved: write the lock again (python tests/test_reader_lock.py --write) in the same change")

    def test_every_reader_file_is_the_file_it_was_at_this_version(self):
        now = checksums()
        self.assertEqual(sorted(self.lock["files"]), sorted(now), "the list of reader files changed: write the lock again")
        changed = sorted(name for name in now if now[name] != self.lock["files"][name])
        self.assertEqual(changed, [], "reader files changed since the lock was written. If the change can alter what a song is "
                                      "read as, move store.VERSION; then write the lock again: python tests/test_reader_lock.py --write "
                                      "(this file's docstring says when)")

    def test_a_song_read_by_another_version_is_not_known(self):
        """What the version is for: an import reads again a song another version read."""
        from bitcomposer.translate import store
        db = store.connect(":memory:")
        row = lambda sid, v: (sid, "", "", "Test Quest", sid, "", None, 8.0, v, 120.0, 4, 2, 1.0, 0.5, 0, "major", 0.8, 0, None, None, None)
        db.execute("INSERT INTO songs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", row("now", store.VERSION))
        db.execute("INSERT INTO songs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", row("then", str(int(store.VERSION) - 1)))
        self.assertTrue(store.known(db, "now"))
        self.assertFalse(store.known(db, "then"))
        self.assertEqual(store.outdated(db), {"Test Quest": 1})


def write() -> None:
    with open(LOCK, "w", encoding="utf-8") as fh:
        json.dump({"version": version(), "files": checksums()}, fh, indent=1, sort_keys=True)
        fh.write("\n")
    print(f"{LOCK}: {len(READERS)} files at version {version()}")


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        write()
    else:
        unittest.main()
