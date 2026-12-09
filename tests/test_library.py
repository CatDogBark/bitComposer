"""The packs on this machine (the player's LIBRARY screen): add, move, rename,
export, delete, import. Run with: python3 -m unittest discover -s tests"""
import json
import math
import os
import random
import shutil
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

from support import unittest  # noqa: F401
from bitcomposer.packs import library, packfile  # noqa: E402
from test_packfile import write_wav  # noqa: E402


def make_pack(folder: Path) -> dict:
    """A small pack in `folder`: three pitched samples (lead and bass), two
    drums, and why they are where they are. Returns its pack file's data."""
    tone = [math.sin(2 * math.pi * 441 * i / 22050) * min(1, i / 600) for i in range(11025)]
    for v in ("flute", "oboe", "horn"):
        write_wav(folder / f"{v}.wav", tone)
    r = random.Random(2)
    for v in ("thump", "tick"):
        write_wav(folder / f"{v}.wav", [r.uniform(-.5, .5) * math.exp(-i / 400) for i in range(4000)])
    pitched = {"hz": 441, "loop": [5000, 11025], "release": "lead"}
    data = {"bitcomposer_pack": 1, "name": "test_quest", "label": "Test Quest", "palette": "snes",
            "voices": {"lead": ["flute"] * 4 + ["oboe"] * 2, "bass_heavy": ["horn"], "bass_medium": ["horn"],
                       "bass_light": ["horn"], "drums": {"kick": "thump", "snare": "tick"}},
            "samples": {"flute": {"file": "flute.wav", **pitched}, "oboe": {"file": "oboe.wav", **pitched},
                        "horn": {"file": "horn.wav", **pitched},
                        "thump": {"file": "thump.wav", "percussion": True},
                        "tick": {"file": "tick.wav", "percussion": True}}}
    (folder / "pack.json").write_text(json.dumps(data))
    (folder / library.WHY).write_text(json.dumps({"songs": 9, "why": {"flute": [["melody", 7, 900]]}}))
    return data


class Library(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        old = os.environ.get("BITCOMPOSER_DATA_DIR")
        os.environ["BITCOMPOSER_DATA_DIR"] = os.path.join(self.dir.name, "data")
        self.addCleanup(lambda: os.environ.__setitem__("BITCOMPOSER_DATA_DIR", old) if old is not None
                        else os.environ.pop("BITCOMPOSER_DATA_DIR", None))
        self.src = Path(self.dir.name) / "made"
        self.src.mkdir()
        self.data = make_pack(self.src)
        self.addCleanup(packfile.unload, "test_quest")

    def test_a_pack_added_from_its_folder_is_listed_part_by_part(self):
        self.assertEqual(library.add(self.src), "test_quest")
        [p] = library.listing()
        self.assertEqual(p["parts"], {"lead": ["flute", "oboe"], "bass": ["horn"]})
        self.assertEqual(p["kit"], {"kick": "thump", "snare": "tick"})
        self.assertEqual((p["songs"], p["samples"], p["out"]), (9, 5, []))
        self.assertEqual(p["why"]["flute"], [["melody", 7, 900]])
        self.assertEqual(packfile.load_pack_file(p["path"]), "test_quest")

    def test_moving_a_sample_keeps_how_often_it_is_drawn(self):
        library.add(self.src)
        library.move("test_quest", "flute", "bass")                   # to all three bass pools, four times each
        voices = json.loads(library.pack_file("test_quest").read_text())["voices"]
        self.assertEqual(voices["lead"], ["oboe"] * 2)
        self.assertEqual(voices["bass_light"], ["horn", "flute", "flute", "flute", "flute"])
        library.move("test_quest", "thump", "snare")                  # a kit piece holds one drum: tick goes out
        [p] = library.listing()
        self.assertEqual((p["kit"], p["out"]), ({"snare": "thump"}, ["tick"]))
        library.move("test_quest", "oboe", "out")
        self.assertNotIn("lead", library.listing()[0]["parts"])
        with self.assertRaises(packfile.PackError):
            library.move("test_quest", "horn", "kick")               # a pitched sample is no drum
        with self.assertRaises(packfile.PackError):
            library.move("test_quest", "tick", "arp")                # nor a drum an arp

    def test_an_exported_pack_comes_back_as_it_went(self):
        library.add(self.src)
        library.move("test_quest", "oboe", "harmony")
        before = library.listing()
        zipped = library.export("test_quest", Path(self.dir.name) / "out")
        self.assertEqual(zipped.suffix, ".zip")
        self.assertEqual(sorted(zipfile.ZipFile(zipped).namelist()),
                         sorted(["pack.json", library.WHY, "flute.wav", "oboe.wav", "horn.wav", "thump.wav", "tick.wav"]))
        library.delete("test_quest")
        self.assertEqual(library.listing(), [])
        self.assertEqual(library.add(zipped), "test_quest")
        self.assertEqual(library.listing(), before)
        with self.assertRaises(library.Exists):
            library.add(zipped)
        self.assertEqual(library.add(zipped, replace=True), "test_quest")

    def test_a_zip_reaching_out_of_its_folder_is_refused(self):
        bad = Path(self.dir.name) / "bad.zip"
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("pack.json", json.dumps(self.data))
            z.writestr("../flute.wav", b"RIFF")
        with self.assertRaises(packfile.PackError):
            library.add(bad)
        self.assertFalse((Path(self.dir.name) / "data" / "flute.wav").exists())

    def test_a_file_named_zip_that_is_no_zip_is_refused_as_a_pack_is(self):
        """ADD of a file that only ends in .zip, or of a zip with a member that cannot be unpacked, raised what zipfile
        raises (BadZipFile, an error ADD's callers do not catch: the player showed nothing). It is a PackError."""
        fake = Path(self.dir.name) / "notes.zip"
        fake.write_text("this is not a zip")
        with self.assertRaises(packfile.PackError) as cm:
            library.add(fake)
        self.assertIn("notes.zip: not a zip file", str(cm.exception))
        whole = Path(self.dir.name) / "whole.zip"
        with zipfile.ZipFile(whole, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("pack.json", json.dumps(self.data))
            for wav in sorted(self.src.glob("*.wav")):
                z.writestr(wav.name, wav.read_bytes())
        raw = whole.read_bytes()
        cut = Path(self.dir.name) / "cut.zip"                          # its last bytes gone: the list of its members with them
        cut.write_bytes(raw[:len(raw) // 2])
        with self.assertRaises(packfile.PackError):
            library.add(cut)
        at = raw.index(b"flute.wav") + len(b"flute.wav") + 40         # a byte inside the first WAV's packed data turned over
        hurt = Path(self.dir.name) / "hurt.zip"
        hurt.write_bytes(raw[:at] + bytes([raw[at] ^ 0xFF]) + raw[at + 1:])
        with self.assertRaises(packfile.PackError) as cm:
            library.add(hurt)
        self.assertIn("hurt.zip: cannot unpack", str(cm.exception))
        self.assertEqual(library.listing(), [])                       # nothing of any of them was added
        self.assertEqual(library.add(whole), "test_quest")             # and the whole one is

    def test_a_zip_or_a_pack_file_naming_a_drive_is_refused(self):
        """A name with a drive (`c:flute.wav`) is relative on POSIX but joins outside the pack's folder on Windows: a zip's
        member is refused before anything is unpacked, and EXPORT refuses a pack file naming one before reading it."""
        bad = Path(self.dir.name) / "drive.zip"
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("pack.json", json.dumps(self.data))
            z.writestr("c:flute.wav", (self.src / "flute.wav").read_bytes())
        with self.assertRaises(packfile.PackError) as cm:
            library.add(bad)
        self.assertIn("c:flute.wav: not a file a pack holds", str(cm.exception))
        self.assertEqual(library.listing(), [])
        library.add(self.src)
        data = json.loads(library.pack_file("test_quest").read_text())
        data["samples"]["flute"]["file"] = "C:flute.wav"
        library.pack_file("test_quest").write_text(json.dumps(data))
        with self.assertRaises(packfile.PackError) as cm:
            library.export("test_quest", Path(self.dir.name) / "out.zip")
        self.assertIn("samples.flute.file", str(cm.exception))

    def test_a_pack_whose_voice_would_be_a_built_in_voice_is_not_added_or_renamed_to(self):
        """packfile.check_voices on ADD and RENAME as on load: a pack `mmx` with a sample `bell` would register megamanx's
        `mmx_bell`. Refused before anything is copied or written, naming the voice."""
        self.assertIn("mmx_bell", packfile.BUILTIN_VOICES)
        data = dict(self.data, name="mmx", samples=dict(self.data["samples"], bell=self.data["samples"]["flute"]))
        (self.src / "pack.json").write_text(json.dumps(data))
        with self.assertRaises(packfile.PackError) as cm:
            library.add(self.src)
        self.assertIn("mmx_bell", str(cm.exception))
        self.assertEqual(library.listing(), [])
        (self.src / "pack.json").write_text(json.dumps(dict(data, name="test_quest")))
        self.assertEqual(library.add(self.src), "test_quest")
        with self.assertRaises(packfile.PackError) as cm:
            library.rename("test_quest", "mmx")
        self.assertIn("mmx_bell", str(cm.exception))
        self.assertEqual([p["name"] for p in library.listing()], ["test_quest"])
        self.assertEqual(json.loads(library.pack_file("test_quest").read_text())["name"], "test_quest")
        self.assertFalse((library.packs_dir() / "mmx").exists())

    def test_a_wav_cut_short_is_refused_when_the_pack_is_added(self):
        """A WAV whose data ends before its header says had passed ADD and failed only when a song came to play it."""
        raw = (self.src / "oboe.wav").read_bytes()
        (self.src / "oboe.wav").write_bytes(raw[:len(raw) - 1000])
        with self.assertRaises(packfile.PackError) as cm:
            library.add(self.src)
        self.assertIn("oboe.wav is cut short", str(cm.exception))
        self.assertEqual(library.listing(), [])

    def test_a_broken_pack_file_is_left_out_and_said(self):
        """One malformed pack.json in the library had stopped every run of the command line (--version and --help
        included) and every song the player wrote: the listing read its voices as an object. The pack is left out, the
        others are listed, and the command line says which folder and what was wrong, once, on stderr."""
        import contextlib
        import io
        import subprocess
        from bitcomposer import cli, vocabularies
        library.add(self.src)
        (library.packs_dir() / "test_quest" / library.WHY).write_text("[1, 2]")      # an unreadable why is no reason to leave a pack out
        broken = {"voices_list": json.dumps({"name": "voices_list", "voices": ["lead"]}),
                  "not_json": "{", "a_list": "[]", "nested": "[" * 200_000 + "]" * 200_000,
                  "sample_a_name": json.dumps(dict(self.data, name="sample_a_name", samples={"flute": "flute.wav"})),
                  "label_a_list": json.dumps(dict(self.data, name="label_a_list", label=["x"])),
                  "pool_a_number": json.dumps(dict(self.data, name="pool_a_number", voices={"lead": 3})),
                  "kit_a_list": json.dumps(dict(self.data, name="kit_a_list", voices={"drums": ["thump"]})),
                  "tables_a_list": json.dumps(dict(self.data, name="tables_a_list", bitcomposer_pack=2, tables=[]))}
        for name, text in broken.items():
            (library.packs_dir() / name).mkdir()
            (library.packs_dir() / name / "pack.json").write_text(text)
        faults = []
        self.assertEqual([p["name"] for p in library.listing(faults)], ["test_quest"])
        self.assertEqual(len(faults), len(broken))
        said = dict(zip(sorted(broken), faults))
        for name, line in said.items():
            self.assertTrue(line.startswith(f"{library.packs_dir() / name}: "), line)
        self.assertIn("voices: an object of roles", said["voices_list"])
        self.assertIn("pack.json: cannot be read (", said["not_json"])
        self.assertTrue(said["nested"].endswith("pack.json: cannot be read (nested deeper than a pack file is)"), said["nested"])   # the same words every run
        self.assertIn("file: a pack file is one JSON object", said["a_list"])
        self.assertIn("samples: an object", said["sample_a_name"])
        self.assertIn("label: ", said["label_a_list"])
        self.assertIn("voices.lead: a list of voice names", said["pool_a_number"])
        self.assertIn("voices.drums: ", said["kit_a_list"])
        self.assertIn("tables: an object", said["tables_a_list"])
        self.assertEqual([p["name"] for p in library.listing()], ["test_quest"])       # and with no list to tell, as quietly as before
        self.assertEqual([v["name"] for v in vocabularies.listing()], vocabularies.shipped())
        # the command line: --version, --help and a song run, and the broken packs are said once each
        out = io.StringIO()
        self.addCleanup(lambda: [cli._SAID.discard(f) for f in faults])
        with contextlib.redirect_stderr(out):
            self.assertEqual(cli._vocabulary_names(), vocabularies.shipped())
            cli._vocabulary_names()
        self.assertEqual(out.getvalue().splitlines(), [f"bitcomposer: a pack left out: {f}" for f in faults])
        cli.build_parser().parse_args(["-s", "1"])
        root = Path(__file__).resolve().parent.parent
        song = Path(self.dir.name) / "song.it"
        for argv in (["--version"], ["--help"], ["-s", "1", "-o", str(song)]):
            r = subprocess.run([sys.executable, "-m", "bitcomposer", *argv], cwd=root, capture_output=True, text=True, timeout=600,
                               env=dict(os.environ, PYTHONPATH=str(root)))
            self.assertEqual(r.returncode, 0, (argv, r.stderr[-2000:]))
            self.assertEqual([line for line in r.stderr.splitlines() if "a pack left out" in line],
                             [f"bitcomposer: a pack left out: {f}" for f in faults], argv)
        self.assertTrue(song.is_file())

    def test_a_renamed_pack_moves_its_folder(self):
        library.add(self.src)
        library.rename("test_quest", "quest_two")
        self.addCleanup(packfile.unload, "quest_two")
        self.assertEqual([p["name"] for p in library.listing()], ["quest_two"])
        self.assertEqual(json.loads(library.pack_file("quest_two").read_text())["name"], "quest_two")
        with self.assertRaises(packfile.PackError):
            library.rename("quest_two", "ffvi")                      # a built-in sound's name

    def test_a_preview_is_a_module_of_the_voice(self):
        library.add(self.src)
        for voice, part in (("flute", "lead"), ("oboe", "harmony"), ("horn", "bass"), ("thump", "kick")):
            path = library.preview("test_quest", voice, part, Path(self.dir.name) / f"{voice}.it")
            raw = path.read_bytes()
            self.assertEqual(raw[:4], b"IMPM")
            self.assertEqual(int.from_bytes(raw[0x24:0x26], "little"), 1)   # one sample

    def test_an_import_is_named_from_its_folder_or_zip(self):
        self.assertEqual(library.Import(Path(self.dir.name) / "Test Quest").name, "test_quest_spc")
        self.assertEqual(library.Import(Path(self.dir.name) / "Test Quest (SPC).zip").name, "test_quest_spc")
        zipped = Path(self.dir.name) / "test_quest.zip"
        self.assertEqual(library.Import(zipped).command()[-1], str(zipped))     # the zip goes to the child as it is

    def run_import(self, script: str):
        """An import whose worker is `script` run by this Python, with the
        stage and the progress file as its arguments (nothing is emulated)."""
        done, finished = [], threading.Event()

        class Fake(library.Import):
            def command(self):
                return [sys.executable, "-c", script, str(self.stage), str(self.progress)]
        job = Fake(self.src, "test_quest", on_progress=lambda d, t: done.append((d, t)),
                   on_stage=lambda words: done.append(("stage", words)),
                   on_done=lambda name, error: (done.append((name, error)), finished.set()))
        original = library.can_import
        library.can_import = lambda: True
        self.addCleanup(setattr, library, "can_import", original)
        job.start()
        self.assertTrue(finished.wait(20))
        self.job = job
        return done

    def test_an_import_made_anew_replaces_the_pack(self):
        # the worker says how far it is in its progress file, then writes the pack
        library.add(self.src)
        library.move("test_quest", "oboe", "out")
        done = self.run_import(
            "import shutil, sys, time\n"
            "for line in ('stage reading the songs', 'progress 1 2', 'progress 2 2', 'stage hearing which voice leads'):\n"
            "    open(sys.argv[2], 'a').write(line + '\\n'); time.sleep(0.3)\n"
            f"shutil.copytree({str(self.src)!r}, sys.argv[1])")
        self.assertEqual(done, [("stage", "reading the songs"), (1, 2), (2, 2), ("stage", "hearing which voice leads"), ("test_quest", None)])
        self.assertEqual(library.listing()[0]["parts"]["lead"], ["flute", "oboe"])   # fresh: the move is gone
        self.assertFalse(any(p.name.startswith(".") for p in library.packs_dir().iterdir()))   # nothing left over

    def test_each_stage_of_an_import_counts_its_own_songs(self):
        # the reading counts two songs, the lead pass three of its own (the readings held one of the game's already)
        lines = ("stage unpacking the set", "stage reading the songs", "progress 0 2", "progress 1 2", "progress 2 2",
                 "stage hearing which voice leads", "progress 0 3", "progress 1 3", "progress 3 3", "stage counting the game's vocabulary")
        done = self.run_import(
            "import shutil, sys\n"
            f"open(sys.argv[2], 'a').write({chr(10).join(lines) + chr(10)!r})\n"
            f"shutil.copytree({str(self.src)!r}, sys.argv[1])")
        self.assertEqual(done[:-1], [("stage", "unpacking the set"), ("stage", "reading the songs"), (0, 2), (1, 2), (2, 2),
                                     ("stage", "hearing which voice leads"), (0, 3), (1, 3), (3, 3),
                                     ("stage", "counting the game's vocabulary")])
        self.assertEqual(self.job.songs, 2)                          # the songs read, whatever the later stages counted
        self.assertEqual((self.job.done, self.job.total), (0, 0))    # the last stage counted none
        from bitcomposer.translate import pack
        self.assertEqual([line[6:] for line in lines if line.startswith("stage ")], [s for s in pack.STAGES if s != pack.COUNTING_LIBRARY])

    def test_a_step_the_worker_could_not_take_reaches_the_import(self):
        """A step the worker went on without (the lead pass, the vocabulary's count) is a note line in its progress file,
        one line whatever the error's words held, and the import keeps the notes in order for the window to say at its
        end. The worker had said them only on its standard output, which the player throws away. Here the worker is
        the real one, with pack.make standing in for the emulator's work."""
        notes = ["the lead pass did not run: OSError: no ffmpeg", "the vocabulary was not counted: ValueError:\n  cannot convert"]
        done = self.run_import(
            "import shutil, sys\n"
            "from bitcomposer.spc.__main__ import main\n"
            "from bitcomposer.translate import pack\n"
            "def make(paths, out, name, progress=None, stage=None, note=None):\n"
            "    stage(pack.HEARING)\n"
            f"    note({notes[0]!r})\n"
            "    stage(pack.COUNTING_LIBRARY)\n"
            f"    note({notes[1]!r})\n"
            f"    shutil.copytree({str(self.src)!r}, out)\n"
            "pack.make = make\n"
            "sys.exit(main(['--pack', sys.argv[1], '--progress', sys.argv[2], 'game']))")
        self.assertEqual(done, [("stage", "hearing which voice leads"), ("stage", "counting the library's vocabulary"), ("test_quest", None)])
        self.assertEqual(self.job.notes, ["the lead pass did not run: OSError: no ffmpeg", "the vocabulary was not counted: ValueError: cannot convert"])

    def test_an_import_that_stops_says_why(self):
        done = self.run_import("import sys; open(sys.argv[2], 'a').write('progress 1 9\\nerror no wheel here\\n'); "
                               "sys.exit(1)")
        self.assertEqual(done, [(1, 9), (None, "no wheel here")])
        # without an error line, the worker's last word on stderr
        done = self.run_import("import sys; sys.stderr.write('Traceback...\\nKeyError: 3\\n'); sys.exit(1)")
        self.assertEqual(done, [(None, "KeyError: 3")])
        self.assertEqual(library.listing(), [])

    def test_an_import_s_temporary_files_go_with_it(self):
        """The worker's temporary folder is its own, beside the packs (TMPDIR, TEMP and TMP point there), and goes at
        the import's end, a stopped import's too. In the system's, a STOP (the worker ended by force, so its own
        cleanup never ran) left every stopped import's unpacked SPC files behind."""
        temp = library.packs_dir() / ".import-test_quest.temp"
        worker = ("import os, sys, tempfile\n"
                  "d = tempfile.mkdtemp(prefix='bitcomposer-spc-')\n"
                  "open(os.path.join(d, 'a.spc'), 'wb').write(b'x')\n"
                  "sys.stderr.write(tempfile.gettempdir() + '\\n'); sys.exit(1)")
        self.assertEqual(self.run_import(worker), [(None, str(temp))])    # where the worker's tempfile put it
        self.assertFalse(temp.exists())
        # stopped part way, its files still there
        started, finished, said = threading.Event(), threading.Event(), []

        class Slow(library.Import):
            def command(self):
                return [sys.executable, "-c", "import os, sys, tempfile, time\n"
                        "d = tempfile.mkdtemp(prefix='bitcomposer-spc-')\n"
                        "open(os.path.join(d, 'a.spc'), 'wb').write(b'x')\n"
                        "open(sys.argv[1], 'a').write('stage unpacking the set\\n')\n"
                        "time.sleep(30)", str(self.progress)]
        job = Slow(self.src, "test_quest", on_stage=lambda words: started.set(),
                   on_done=lambda name, error: (said.append((name, error)), finished.set()))
        original = library.can_import
        library.can_import = lambda: True
        self.addCleanup(setattr, library, "can_import", original)
        job.start()
        self.assertTrue(started.wait(20))
        self.assertEqual([f.name for d in temp.iterdir() for f in d.iterdir()], ["a.spc"])
        job.cancel()
        self.assertTrue(finished.wait(20))
        self.assertEqual(said, [(None, "cancelled")])
        self.assertFalse(temp.exists())
        self.assertEqual(list(library.packs_dir().iterdir()), [])

    def refused(self, folder: Path, error=PermissionError):
        """os.replace as Windows answers it while a file in `folder` is open: moving the folder is refused."""
        from unittest import mock
        real = os.replace

        def replace(src, dst):
            if Path(src) == folder:
                raise error(13, "Permission denied", str(src))
            return real(src, dst)
        return mock.patch("os.replace", replace)

    def test_windows_device_names_are_refused_as_pack_names(self):
        """A pack is a folder of its name, and Windows can make none named con, nul, com1 and the rest: RENAME to nul
        said a pack of that name was here already. Refused on every platform, for RENAME, ADD and IMPORT alike."""
        library.add(self.src)
        for name in sorted(library.DEVICES):
            with self.assertRaises(packfile.PackError) as cm:
                library.rename("test_quest", name)
            self.assertEqual(str(cm.exception), f"{name} is a name Windows keeps for itself: choose another")
            with self.assertRaises(packfile.PackError):
                library.Import(self.src, name)
        self.assertEqual(len(library.DEVICES), 22)
        self.assertEqual([p["name"] for p in library.listing()], ["test_quest"])
        nul = Path(self.dir.name) / "nul"
        nul.mkdir()
        make_pack(nul)
        (nul / "pack.json").write_text(json.dumps(dict(self.data, name="nul")))
        with self.assertRaisesRegex(packfile.PackError, "nul is a name Windows keeps for itself"):
            library.add(nul)
        self.assertEqual([p.name for p in library.packs_dir().iterdir()], ["test_quest"])
        # an import named from its source gets _spc, so a device's name never reaches it
        for name in library.DEVICES:
            for source in (name, name.upper() + ".zip", f"{name} (SPC).7z"):
                self.assertEqual(library.Import(Path(self.dir.name) / source).name, f"{name}_spc")

    def test_a_rename_windows_refuses_leaves_the_pack_as_it_was(self):
        """RENAME moves the folder first and writes the new name second: a move Windows refuses (a file of the pack
        open) leaves the pack untouched. Written first, pack.json had said the new name in the old folder."""
        library.add(self.src)
        before = library.pack_file("test_quest").read_bytes()
        with self.refused(library.packs_dir() / "test_quest"):
            with self.assertRaises(packfile.PackError) as cm:
                library.rename("test_quest", "quest_two")
        self.assertEqual(str(cm.exception), "the pack is in use: close what has a file of it open, then rename it again")
        self.assertEqual(library.pack_file("test_quest").read_bytes(), before)
        self.assertEqual([p.name for p in library.packs_dir().iterdir()], ["test_quest"])
        # moved, but its new pack file not written: moved back
        from unittest import mock
        with mock.patch.object(library, "_write", side_effect=OSError(28, "No space left on device")):
            with self.assertRaises(OSError):
                library.rename("test_quest", "quest_two")
        self.assertEqual(library.pack_file("test_quest").read_bytes(), before)
        self.assertEqual([p.name for p in library.packs_dir().iterdir()], ["test_quest"])

    def test_a_pack_in_use_is_not_lost_to_its_import_made_anew(self):
        """Importing a game again while a file of its pack is open: on Windows the file survived the old pack's removal,
        the new pack's move in was refused inside the following thread, and the window waited at its last step for ever
        over a gutted pack. The old pack is moved aside first; refused, it is left whole and the import says why."""
        library.add(self.src)
        library.move("test_quest", "oboe", "out")
        before = library.pack_file("test_quest").read_bytes()
        worker = f"import shutil, sys; shutil.copytree({str(self.src)!r}, sys.argv[1])"
        with self.refused(library.packs_dir() / "test_quest"):
            done = self.run_import(worker)
        self.assertEqual(done, [(None, "the pack test_quest is in use: close what has a file of it open, then import again")])
        self.assertEqual(library.pack_file("test_quest").read_bytes(), before)
        self.assertEqual(sorted(p.name for p in (library.packs_dir() / "test_quest").iterdir()),
                         sorted(p.name for p in self.src.iterdir()))
        self.assertEqual([p.name for p in library.packs_dir().iterdir()], ["test_quest"])   # the stage is gone
        self.assertEqual(self.run_import(worker), [("test_quest", None)])                    # closed, it goes through
        self.assertEqual(library.listing()[0]["parts"]["lead"], ["flute", "oboe"])
        self.assertEqual([p.name for p in library.packs_dir().iterdir()], ["test_quest"])

    def test_whatever_goes_wrong_finishing_an_import_reaches_the_window(self):
        """Any error in the import's last step is said through on_done, and the pack here before stays."""
        from unittest import mock
        library.add(self.src)
        before = library.pack_file("test_quest").read_bytes()
        worker = f"import shutil, sys; shutil.copytree({str(self.src)!r}, sys.argv[1])"
        stage = library.packs_dir() / ".import-test_quest"
        with self.refused(stage, error=OSError):                   # the new pack's move in fails: the old one back
            [(name, why)] = self.run_import(worker)
        self.assertIsNone(name)
        self.assertEqual(why, f"the import could not be finished (Permission denied: {stage})")   # no repr's quotes
        with mock.patch.object(library, "unload", side_effect=RuntimeError("boom")):
            self.assertEqual(self.run_import(worker), [(None, "the import could not be finished (RuntimeError: boom)")])
        self.assertEqual(library.pack_file("test_quest").read_bytes(), before)
        self.assertEqual([p.name for p in library.packs_dir().iterdir()], ["test_quest"])

    def test_what_a_stopped_import_left_is_cleared(self):
        """A quit or a crash during an import leaves its stage, its progress and errors files, or a pack moved aside;
        the player clears them as it starts. Packs and the rest stay."""
        library.clear_leftovers()                                  # no packs folder yet: nothing to do
        library.add(self.src)
        root = library.packs_dir()
        for d in (".import-game_spc", ".import-game_spc.temp", ".import-test_quest.old"):
            (root / d / "sub").mkdir(parents=True)
            (root / d / "sub" / "a.wav").write_bytes(b"x")
        for f in (".import-game_spc.progress", ".import-game_spc.errors"):
            (root / f).write_text("stage reading the songs\n")
        (root / ".elsewhere").mkdir()
        library.clear_leftovers()
        self.assertEqual(sorted(p.name for p in root.iterdir()), [".elsewhere", "test_quest"])
        self.assertEqual([p["name"] for p in library.listing()], ["test_quest"])

    def test_an_old_pack_moved_aside_is_put_back_where_it_is_the_only_copy(self):
        """An import made anew moves the old pack aside to .import-<name>.old. Where the player stopped before the new
        pack got in, or putting the old one back failed, that is the pack's only copy: the next start puts it back, and
        removes it only where the new pack is in. A stage of the same name is not taken for it."""
        root = library.packs_dir()
        old = root / ".import-foo.old"
        shutil.copytree(self.src, old)
        (root / ".import-foo").mkdir()                             # the stage: removed, never put back
        (root / ".import-foo" / "pack.json").write_text("{}")
        library.clear_leftovers()
        self.assertEqual(sorted(p.name for p in root.iterdir()), ["foo"])
        self.assertEqual(sorted(p.name for p in (root / "foo").iterdir()), sorted(p.name for p in self.src.iterdir()))
        self.assertEqual((root / "foo" / "pack.json").read_bytes(), (self.src / "pack.json").read_bytes())
        shutil.copytree(self.src, old)                             # the new pack got in: the old one goes
        library.clear_leftovers()
        self.assertEqual(sorted(p.name for p in root.iterdir()), ["foo"])
        shutil.rmtree(root / "foo")
        shutil.copytree(self.src, old)                             # cannot be put back: left for a later start
        with self.refused(old):
            library.clear_leftovers()
        self.assertEqual(sorted(p.name for p in root.iterdir()), [".import-foo.old"])
        library.clear_leftovers()
        self.assertEqual(sorted(p.name for p in root.iterdir()), ["foo"])

    def test_stopping_an_import_on_windows_ends_its_helpers_too(self):
        """cancel() ended only the worker; its pool's helpers ran on (each until its broken pipe had been said, in a box
        of its own). On Windows the worker's whole tree is ended (taskkill /T), the worker's own kill if that fails."""
        import subprocess
        from unittest import mock

        class Worker:
            pid, killed = 4321, 0

            def poll(self):
                return None

            def kill(self):
                self.killed += 1
        job = library.Import(self.src, "test_quest")
        for platform, code, runs, kills in (("win32", 0, 1, 0), ("win32", 128, 1, 1), ("linux", 0, 0, 1)):
            job.proc, job._cancelled = Worker(), False
            with mock.patch.object(sys, "platform", platform), \
                    mock.patch.object(subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True), \
                    mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], code)) as run:
                job.cancel()
            self.assertTrue(job._cancelled)
            self.assertEqual((run.call_count, job.proc.killed), (runs, kills), platform)
            if runs:
                cmd, kw = run.call_args[0][0], run.call_args[1]
                self.assertEqual((Path(cmd[0].replace("\\", "/")).name, cmd[1:]), ("taskkill.exe", ["/T", "/F", "/PID", "4321"]))
                self.assertEqual(kw["creationflags"], 0x08000000)    # no console window
        with mock.patch.object(sys, "platform", "win32"), mock.patch.object(subprocess, "run", side_effect=FileNotFoundError):
            job.proc = Worker()
            job.cancel()
        self.assertEqual(job.proc.killed, 1)                         # no taskkill: the worker's own kill

    def test_the_windows_launcher_gives_a_helper_somewhere_to_write(self):
        """A pool helper of the windowed executable starts with no sys.stderr, and its broken pipe, said there when the
        import stopped, raised in a box of PyInstaller's. A helper gets os.devnull; the window and the worker do not
        (the worker takes up the handles it is given)."""
        import runpy
        launcher = Path(__file__).resolve().parent.parent / "tools" / "windows" / "launch_player.py"
        streams = runpy.run_path(str(launcher), run_name="launcher")["helper_streams"]   # not __main__: nothing runs
        saved = sys.argv, sys.stdout, sys.stderr
        given = []
        try:
            for argv in ([str(launcher), "--multiprocessing-fork", "parent_pid=1", "pipe_handle=2"], [str(launcher)],
                         [str(launcher), library.WORKER, "--pack", "out"]):
                sys.argv, sys.stdout, sys.stderr = argv, None, None
                streams()
                given.append((sys.stdout, sys.stderr))
        finally:
            sys.argv, sys.stdout, sys.stderr = saved
        (out, err), window, worker = given
        self.addCleanup(out.close)
        self.addCleanup(err.close)
        self.assertEqual((out.name, err.name), (os.devnull, os.devnull))
        err.write("BrokenPipeError\n")                               # said to nowhere, raising nothing
        self.assertEqual((window, worker), ((None, None), (None, None)))

    def test_the_worker_is_this_python_or_the_windows_exe(self):
        args = ["--pack", "out", "game"]
        self.assertEqual(library.worker_command(args), [sys.executable, "-m", "bitcomposer.spc", *args])
        sys.frozen = True                                   # the Windows build: no -m, the marker instead
        try:
            self.assertEqual(library.worker_command(args), [sys.executable, library.WORKER, *args])
        finally:
            del sys.frozen

    def test_the_windows_launcher_runs_the_worker_and_not_the_window(self):
        import contextlib
        import io
        import runpy
        launcher = Path(__file__).resolve().parent.parent / "tools" / "windows" / "launch_player.py"
        empty, progress = Path(self.dir.name) / "empty", Path(self.dir.name) / "progress.txt"
        empty.mkdir()
        argv = sys.argv
        sys.argv = [str(launcher), library.WORKER, "--pack", str(Path(self.dir.name) / "out"),
                    "--progress", str(progress), str(empty)]
        try:
            with self.assertRaises(SystemExit) as stop, contextlib.redirect_stderr(io.StringIO()):
                runpy.run_path(str(launcher), run_name="__main__")
        finally:
            sys.argv = argv
        self.assertEqual(stop.exception.code, 1)
        self.assertEqual(progress.read_text(), "stage unpacking the set\nerror no SPC files to read\n")



def keep_song(db, sid: str, game: str, version: str | None = None) -> None:
    """A song in the readings as a stand-in: a row of it in every table that holds a song's (no notes worth reading),
    read by this version of the reader unless another is named."""
    from bitcomposer.translate import store
    db.execute("INSERT INTO songs (id, file, game, version) VALUES (?,?,?,?)", (sid, f"{sid}.spc", game, version or store.VERSION))
    db.execute("INSERT INTO samples (song, idx, key) VALUES (?,?,?)", (sid, 0, "k"))
    db.execute("INSERT INTO voices (song, voice, role) VALUES (?,?,?)", (sid, 0, "melody"))
    db.execute("INSERT INTO beats VALUES (?,?,?)", (sid, b"", b""))
    db.execute("INSERT INTO chords VALUES (?,?,?,?,?,?)", (sid, 0.0, 1.0, 0, "maj", 1.0))
    db.execute("INSERT INTO form (song, idx, label) VALUES (?,?,?)", (sid, 0, "A"))
    for source in ("soundtrack", "lead", "render", "echo"):                  # the lead pass's marks too
        db.execute("INSERT INTO features VALUES (?,?,?,?)", (sid, source, "x", 1.0))
    db.commit()


def imported(name: str, game: str | None, ids: list | None) -> Path:
    """A pack as an import leaves it: make_pack's, its WHY file saying its game and, from 2.3.0, its songs' ids (None:
    one imported before, with no record)."""
    folder = library.packs_dir() / name
    folder.mkdir(parents=True)
    data = make_pack(folder)
    data["name"] = name
    (folder / library.PACK).write_text(json.dumps(data))
    why = {"songs": len(ids or []), "game": game, "why": {}}
    if ids is not None:
        why[library.SONG_IDS] = ids
    (folder / library.WHY).write_text(json.dumps(why))
    return folder


class Songs(unittest.TestCase):
    """A deleted pack's songs (2.3.0): kept in the readings by default, forgotten with YES, AND ITS SONGS where they are
    its own alone, and FORGET for those an earlier DELETE kept; "your library" counted again after."""

    def setUp(self):
        from bitcomposer.translate import store
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        old = os.environ.get("BITCOMPOSER_DATA_DIR")
        os.environ["BITCOMPOSER_DATA_DIR"] = os.path.join(self.dir.name, "data")
        self.addCleanup(lambda: os.environ.__setitem__("BITCOMPOSER_DATA_DIR", old) if old is not None
                        else os.environ.pop("BITCOMPOSER_DATA_DIR", None))
        for name in ("test_quest", "quest_two", "old_quest", "other_quest"):
            self.addCleanup(packfile.unload, name)
        self.db = store.connect()
        self.addCleanup(self.db.close)
        for sid in "abc":
            keep_song(self.db, sid, "Test Quest")
        keep_song(self.db, "x", "Other Quest")
        self.counted = []
        original = library.count_library
        library.count_library = lambda say=None: self.counted.append(1)
        self.addCleanup(setattr, library, "count_library", original)

    def songs(self) -> list:
        return sorted(sid for (sid,) in self.db.execute("SELECT id FROM songs"))

    def rows_of(self, sid: str) -> int:
        tables = [t for (t,) in self.db.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT IN ('meta', 'songs')")]
        return sum(self.db.execute(f"SELECT count(*) FROM {t} WHERE song = ?", (sid,)).fetchone()[0] for t in tables)

    def test_yes_keeps_the_songs_and_yes_and_its_songs_forgets_only_its_own(self):
        """Two packs of one game's name, as round G's two imports of FFVI sets were both "Final Fantasy 6": each
        records the songs it was made from. YES keeps every song (the default); YES, AND ITS SONGS forgets the pack's
        own, a song the other pack records staying, and counts the library again."""
        imported("test_quest", "Test Quest", ["a", "b"])
        imported("quest_two", "Test Quest", ["b", "c"])
        self.assertEqual(library.delete("quest_two"), (0, ""))
        self.assertEqual(self.songs(), ["a", "b", "c", "x"])
        self.assertEqual(self.counted, [])
        self.assertEqual(library.kept(), [{"game": "Other Quest", "songs": 1}, {"game": "Test Quest", "songs": 1}])   # c: no pack's now
        imported("quest_two", "Test Quest", ["b", "c"])
        self.assertEqual(library.delete("test_quest", songs=True), (1, ""))     # a alone: b is quest_two's too
        self.assertEqual(self.songs(), ["b", "c", "x"])
        self.assertEqual((self.rows_of("a"), self.rows_of("b")), (0, 9))       # every table's rows of it, the features' every source
        self.assertEqual(self.counted, [1])
        self.assertFalse((library.packs_dir() / "test_quest").exists())
        self.assertEqual(library.delete("quest_two", songs=True, recount=False), (2, ""))
        self.assertEqual(self.songs(), ["x"])
        self.assertEqual(self.counted, [1])                                    # the caller counts it (the player, in its worker)
        with self.assertRaises(packfile.PackError):
            library.delete("quest_two", songs=True)

    def test_a_pack_imported_before_2_3_0_falls_back_to_its_game_where_no_other_pack_has_it(self):
        imported("old_quest", "Test Quest", None)
        imported("other_quest", "Other Quest", ["x"])
        self.assertEqual(library.own_songs("old_quest"), (["a", "b", "c"], ""))
        imported("quest_two", "Test Quest", ["c"])                             # another pack of its game: which are its own cannot be told
        ids, why = library.own_songs("old_quest")
        self.assertEqual(ids, [])
        self.assertIn("cannot be told", why)
        self.assertIn("quest_two", why)
        self.assertEqual(library.own_songs("quest_two"), ([], ""))             # and old_quest stands for every song of its game
        self.assertEqual(library.delete("old_quest", songs=True), (0, why))    # the pack goes, every song stays
        self.assertFalse((library.packs_dir() / "old_quest").exists())
        self.assertEqual(self.songs(), ["a", "b", "c", "x"])
        self.assertEqual(self.counted, [])
        library.add(self._made())                                            # a pack added, never imported here: no game, no record
        gone, why = library.delete("test_quest", songs=True)
        self.assertEqual(gone, 0)
        self.assertIn("does not say which songs", why)
        imported("old_quest", "Test Quest", None)
        library.delete("quest_two")
        self.assertEqual(library.delete("old_quest", songs=True), (3, ""))     # its game alone now: its songs, all three
        self.assertEqual(self.songs(), ["x"])

    def _made(self) -> Path:
        src = Path(self.dir.name) / "made"
        src.mkdir()
        make_pack(src)
        return src

    def test_the_pack_that_stands_for_a_song(self):
        """A song written from the library's vocabulary plays on the samples of the game its band is taken from: the pack
        that records the song among those it was made from, else one imported before 2.3.0 (no record) whose game is the
        song's; none where the game was deleted and its songs kept."""
        self.assertIsNone(library.pack_of_song("a"))                         # no pack yet
        self.assertIsNone(library.pack_of_song(None))
        imported("test_quest", "Test Quest", ["a", "b"])
        imported("quest_two", "Test Quest", ["c"])                           # the same game read as a second pack: its own song
        self.assertEqual(library.pack_of_song("a"), library.pack_file("test_quest"))
        self.assertEqual(library.pack_of_song("c"), library.pack_file("quest_two"))
        self.assertIsNone(library.pack_of_song("x"))                         # Other Quest's song: no pack stands for it
        imported("old_quest", "Other Quest", None)                           # imported before 2.3.0: it stands for its game's songs
        self.assertEqual(library.pack_of_song("x"), library.pack_file("old_quest"))
        self.assertIsNone(library.pack_of_song("not a song"))

    def test_songs_an_older_version_read_are_listed_by_game(self):
        """A song is kept with the version of the reader that read it. One another version read is not counted, and
        LIBRARY lists it by its game until the game is imported again (library.outdated)."""
        from bitcomposer.translate import store
        self.assertEqual(library.outdated(), [])                             # the fixture's songs are this version's
        keep_song(self.db, "o1", "Old Quest", version="14")
        keep_song(self.db, "o2", "Old Quest", version="8")
        keep_song(self.db, "t9", "Test Quest", version="14")
        self.db.execute("INSERT INTO songs (id, file, game) VALUES ('n', 'n.spc', 'Old Quest')")   # and one that says no version
        self.db.commit()
        self.assertEqual(library.outdated(), [{"game": "Old Quest", "songs": 3}, {"game": "Test Quest", "songs": 1}])
        self.assertEqual(store.outdated(self.db), {"Old Quest": 3, "Test Quest": 1})
        self.assertFalse(store.known(self.db, "o1"))                         # an import reads it again
        self.assertTrue(store.known(self.db, "a"))

    def test_forget_takes_the_songs_a_delete_kept(self):
        imported("test_quest", "Test Quest", ["a", "b", "c"])
        self.assertEqual(library.kept(), [{"game": "Other Quest", "songs": 1}])
        library.delete("test_quest")
        self.assertEqual(library.kept(), [{"game": "Other Quest", "songs": 1}, {"game": "Test Quest", "songs": 3}])
        self.assertEqual(library.forget_game("Test Quest"), 3)
        self.assertEqual(self.songs(), ["x"])
        self.assertEqual([self.rows_of(sid) for sid in "abc"], [0, 0, 0])
        self.assertEqual(self.counted, [1])
        self.assertEqual(library.kept(), [{"game": "Other Quest", "songs": 1}])
        self.assertEqual(library.forget_game("Test Quest"), 0)                 # nothing left of it: nothing counted
        self.assertEqual(self.counted, [1])
        imported("old_quest", "Other Quest", None)                             # a pack imported before 2.3.0 stands for its game's songs
        self.assertEqual(library.kept(), [])
        self.assertEqual(library.forget_game("Other Quest", recount=False), 0)
        self.assertEqual(self.songs(), ["x"])
        keep_song(self.db, "y", "")                                             # a song whose tags name no game
        self.assertEqual(library.kept(), [{"game": "", "songs": 1}])
        self.assertEqual(library.forget_game("", recount=False), 1)
        self.assertEqual(self.songs(), ["x"])

    def test_no_readings_no_songs(self):
        """A data folder with no readings has no songs to keep or forget, and asking makes none."""
        from bitcomposer.translate import store
        self.db.close()
        os.remove(store.default_path())
        imported("test_quest", "Test Quest", ["a"])
        self.assertEqual((library.kept(), library.own_songs("test_quest"), library.forget_game("Test Quest")), ([], ([], ""), 0))
        self.assertEqual(library.delete("test_quest", songs=True), (0, ""))
        self.assertFalse(store.default_path().exists())

    def test_forgetting_takes_a_song_from_every_table_that_holds_one(self):
        """store.forget finds the tables that hold a song's rows in the database, so a table added later is not missed,
        and takes ids in batches under SQLite's limit on a statement's parameters."""
        from bitcomposer.translate import store
        self.db.execute("CREATE TABLE later (song TEXT, what TEXT)")
        self.db.execute("INSERT INTO later VALUES ('a', 'kept since')")
        many = [f"s{i}" for i in range(1200)]
        self.db.executemany("INSERT INTO songs (id, game) VALUES (?, 'Many')", [(i,) for i in many])
        self.db.commit()
        self.assertEqual(store.forget(self.db, ["a", "a", "gone"] + many), 1201)   # a once; "gone" was never kept
        self.assertEqual(self.songs(), ["b", "c", "x"])
        self.assertEqual(self.rows_of("a"), 0)
        self.assertEqual(self.rows_of("b"), 9)

    def test_the_library_is_counted_again_and_its_file_removed_when_no_song_is_left(self):
        """After songs are forgotten the library's vocabulary is counted over what is left; where nothing is, its file
        goes: refit_library returns None then, and the file left in place went on offering the songs."""
        from bitcomposer import vocabularies
        from bitcomposer.classic import compose_song
        from bitcomposer.translate import harness, store
        library.count_library = type(self).real_count
        self.db.close()
        os.remove(store.default_path())
        db = store.connect()
        self.addCleanup(db.close)
        sids = []
        for seed, game in ((5, "Test Quest"), (6, "Other Quest")):            # two songs read as a game's are
            ctx = harness.load_generated(compose_song(seed=seed, pack="ffvi"), f"seed {seed}", game, seconds=40.0)
            for table in ("songs", "samples", "voices", "beats", "chords", "form", "features"):
                rows = ctx.db.execute(f"SELECT * FROM {table}").fetchall()
                if rows:
                    db.executemany(f"INSERT INTO {table} VALUES ({','.join('?' * len(rows[0]))})", rows)
            db.commit()
            sids.append(ctx.sid)
        imported("test_quest", "Test Quest", [sids[0]])
        self.assertEqual(library.count_library(), vocabularies.library_path())
        self.assertEqual((vocabularies.songs("library"), vocabularies.source("library")["games"]), (2, ["Other Quest", "Test Quest"]))
        self.assertEqual(library.delete("test_quest", songs=True), (1, ""))
        self.assertEqual((vocabularies.songs("library"), vocabularies.source("library")["games"]), (1, ["Other Quest"]))
        self.assertEqual(library.kept(), [{"game": "Other Quest", "songs": 1}])
        self.assertEqual(library.forget_game("Other Quest"), 1)
        self.assertFalse(vocabularies.library_path().exists())
        self.assertNotIn("library", vocabularies.names())
        self.assertIsNone(vocabularies.refit_library())                      # and nothing is written over no songs

    real_count = staticmethod(library.count_library)

    def test_the_count_runs_in_the_worker_and_says_why_it_failed(self):
        """count_library_apart runs the import's worker for its last stage alone (`--count-library`), the window's
        thread free, and says the worker's last line where it failed."""
        from bitcomposer import vocabularies
        from bitcomposer.spc.__main__ import main as spc_main
        vocabularies.library_dir().mkdir(parents=True)
        vocabularies.library_path().write_text("{}")                          # a count of songs since forgotten
        self.db.execute("DELETE FROM songs")
        self.db.commit()
        said, done = [], threading.Event()
        library.count_library_apart(lambda error: (said.append(error), done.set()))
        self.assertTrue(done.wait(60))
        self.assertEqual(said, [None])
        self.assertFalse(vocabularies.library_path().exists())                 # no song left: no file
        original = library.worker_command
        library.worker_command = lambda args: [sys.executable, "-c", "import sys; sys.stderr.write('Traceback...\\nbitcomposer.spc: OSError: disk full\\n'); sys.exit(1)"]
        self.addCleanup(setattr, library, "worker_command", original)
        done.clear()
        library.count_library_apart(lambda error: (said.append(error), done.set()))
        self.assertTrue(done.wait(20))
        self.assertEqual(said[-1], "OSError: disk full")
        library.worker_command = lambda args: ["/no/such/program"]
        done.clear()
        library.count_library_apart(lambda error: (said.append(error), done.set()))
        self.assertTrue(done.wait(20))
        self.assertIn("/no/such/program", said[-1])
        with self.assertRaises(SystemExit):                                    # files are still needed but for the count
            import contextlib
            import io
            with contextlib.redirect_stderr(io.StringIO()):
                spc_main([])


if __name__ == "__main__":
    unittest.main()
