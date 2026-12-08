# Contributing

bitComposer is small on purpose: the generator is pure Python with no runtime
dependencies (the player adds Qt), and every generator change is judged by
measurement rather than by ear alone.

## Branches

`main` holds released code and nothing else. Work goes into `dev` through
pull requests, one topic each; `dev` merges into `main` for a release.

Pull requests into `dev` run the tests on GitHub on every supported Python
(`ci.yml`), and once more with every optional part the tests use, but not
the Windows build, which alone takes ten minutes. Run
the tests below locally first, with the player's dependencies. Pull
requests into `main` run everything: the tests and the Windows build. A
pull request stacked on another feature branch runs neither. Either
workflow can also be started by hand on any branch (`gh workflow run ci.yml
--ref <branch>`, or `windows.yml`): for a stacked pull request, or when a
change could break Windows.

The workflows name each action they use by its commit, with the version
that commit is in a comment beside it (`actions/checkout@11d5960...   #
v4.4.0`): a version tag can be moved to other code, and three of the
workflows publish or build what users install. To move one to a newer
version, take the commit the new version's tag points at (`gh api
repos/OWNER/REPO/git/ref/tags/vX.Y.Z`, and through `git/tags/SHA` where the
tag is an annotated one), write it and the version in every workflow that
uses the action, and start the workflows it touches by hand on the branch.

## Issues and pull requests

Anyone can open an issue: a problem (the form asks for the version and what
happened) or an idea. A security problem goes privately instead, as
[SECURITY.md](SECURITY.md) says.

Pull requests come from collaborators. To work on something, open an issue
about it first; the maintainer invites contributors as collaborators.
Collaborators push branches of their own and open pull requests into `dev`;
only the maintainer merges into `dev` and `main` and makes release tags
(`v*`, and `emu-v*` for the emulator). Only `main` and `v*` tags can reach
the signing environment, and only those release tags the PyPI one.

## Before you open a pull request

1. Run the tests:

   ```bash
   python3 -m unittest discover -s tests -v
   ```

   On a machine with many cores, `python3 tools/run_tests.py` runs the same
   suite in parallel, each test in a process of its own (`--workers N` for
   fewer; a module prefix such as `test_spc` for part of it): as long as its
   longest test rather than all of them added up. It names every test that
   skipped and why, reports a test whose process crashed, and stops a test
   still running after ten minutes (`--timeout SECONDS`) and counts it
   failed; a prefix that matches no test is an error, not a pass. Its
   docstring gives the exit codes.

   The generator's tests need nothing. The others skip without what they
   test, and a skip is not a pass. The player's (`tests/test_player.py`)
   need what CI installs: the package itself (`pip install .`, or
   `pip install -e .`), which brings PySide6-Essentials and jeepney with
   `pyproject.toml`'s pins (no PySide6 6.12 on Python 3.10 and 3.11) and
   puts `bitcomposer-player` on the PATH for the one test that launches it
   (`SecondLaunch`); libopenmpt (`libopenmpt0` on Debian and Ubuntu); and
   `dbus-daemon`. The SPC tests need the emulator, the package's `import`
   extra (`pip install ".[import]"`, or a wheel built from `emu/`: Building
   the emulator), and libopenmpt where they play the module back;
   the measures' tests in `tests/test_spc_check.py` need numpy too (`pip
   install numpy`; the rest of that file runs without it). The
   archive tests in `tests/test_translate.py` need 7-Zip and unar (`7zip`
   and `unar` on Debian and Ubuntu). With all of these no test skips, but
   from Python 3.12 on the one that checks a PySide6 fault of the older
   Pythons (`QtReferences`); CI's `everything` job installs them all and
   fails on any other skip. Have them
   before touching `bitcomposer/player/` or `bitcomposer/spc/`. The
   window's tests run Qt offscreen, so no display is needed.

2. Leave Classic alone. Classic, the 1.x generator behind `--classic`,
   lives in `bitcomposer/classic/` and is frozen: no file in that folder
   changes, nothing in it imports from outside it, and code outside it
   takes only the names of its front door (`bitcomposer/classic/__init__.py`).
   `tests/test_classic_wall.py` holds all three, each file to its
   checksum, and `tests/test_classic_lock.py` holds 109 Classic songs to
   the files they were. A fault found in code the writer has a copy of is
   put right in the writer's copy. Classic plays its own sounds and reads
   no pack file.

   The analyzer (`tools/analyze.py`; `docs/ANALYSIS.md` explains its
   columns) reads Classic's channel layout: it measured changes to
   Classic and still reads a Classic song, and it does not measure a
   written one. A change to the writer carries the measures its round's
   record gives (`docs/idiom/phase-4-writing.md`).

3. Keep seeded output deterministic. If your change alters what a seed
   produces, say so; that is fine, silently breaking it is not. A change
   meant to leave the music alone (a refactor, a cleanup, moving code
   between modules) must leave every file byte-identical: see the check
   below. Classic's songs need no check by hand: the lock in the suite
   holds them, and neither its file nor the wall's is written again to
   make a change pass.

4. Keep it dependency-free. The generator must run with a bare `python3`.

5. Move the reader's version with the reader. A song's reading is kept
   with the version of the code that read it (`VERSION` in
   `bitcomposer/translate/store.py`): an import reads again a song another
   version read, and the counts take only this version's songs.
   `tests/test_reader_lock.py` holds the files that decide what a reading
   is to that version, each to its checksum. If your change to one of
   them can alter what a song is read as, move `VERSION` and say in the
   changelog that games are to be imported again; if it cannot (a
   comment, a refactor with the same readings), say so in the pull
   request. Either way write the lock again
   (`python tests/test_reader_lock.py --write`), never to make a failing
   change pass without that answer.

## Where things live

| path | what |
|---|---|
| `bitcomposer/classic/` | Classic, the 1.x generator behind `--classic`, whole and frozen behind its wall. `composer.py` is `compose_song` (the draws, the section loop, the song message) and `compose_and_save`; `builder.py` writes one pattern at a time (chord timeline, key plan, every layer); the parts are `melody.py`, `harmony.py`, `bass.py`, `arp.py`, `drums.py`; `registers.py` is the register plan, placed once per song; `theory.py`, `structure.py`, `names.py` are scales and chords, song forms, titles. It has its own copies of the sounds (`samples/`, `packs/`) and of `it_format.py`, `pattern.py`, `instruments.py`, `echo.py`, `mix.py`, as they stood when it was walled off. Nothing in it imports from outside it but the package's version, nothing in it changes, and it reads no pack file. Outside code takes the names of `bitcomposer/classic/__init__.py` (`compose_song`, `compose_and_save`, `save_song`, `resolve_sound`, `SOUNDS`, `STYLES`, `theory`) and reaches no deeper |
| `bitcomposer/instruments.py`, `echo.py`, `mix.py`, `drums.py`, `pattern.py`, `it_format.py`, `names.py` | the writer's side of what the two once shared, less what only Classic used (that is in `classic/` alone): palettes and a voice made into a sample, the echo's settings tables, channel volumes and trims, the kit's note, the channel roles and the echo planning that Classic's `--score` and the tests read, the IT module writer, titles |
| `bitcomposer/samples/` | the writer's sounds: `dsp.py` builders and filters; `chip.py`, `snes.py`, `genesis.py` palettes; `recipe.py` a voice synthesised from a recipe; `__init__.py` the registry, loudness rules, `generate_instrument` |
| `bitcomposer/packs/bit_voices.py`, `bit_voices_data.py` | bitComposer's own voices (`docs/VOICES.md`): sounds made from recipes, each standing for a game's samples, registered in the bit set under their ids; what a written song plays on unless a set or a game is named (`written.OWN_VOICES`) |
| `emu/` | the SNES sound CPU and SNES chip emulator, in Rust (a second package, `bitcomposer-emu`); see Building the emulator |
| `bitcomposer/spc/` | SPC snapshots read: the file, ID666, the DSP registers, BRR decoding (`brr.py`); running the driver (`emulate.py`, needs `bitcomposer-emu`), its writes as notes (`notes.py`), sample pitch (`tuning.py`), SPC to IT (`convert.py` decides, in stages, how IT carries a song; `snes_chip.py` is the SNES chip's sound from a note's registers; `it_song.py` writes the IT song on a row grid and knows nothing of the SNES); `python -m bitcomposer.spc` |
| `bitcomposer/translate/` | the translator (`docs/TRANSLATOR.md`): a song's played notes read as music (`events.py` the notes, `beat.py` beat and bar, `roles.py` each voice's part, `harmony.py` key and chords, `form.py` its parts and loop, `reading.py` all of it), kept in a database on the user's machine (`store.py`); `measures.py` the yardsticks shared by a soundtrack and the generator's songs; `pack.py` a thin pack from a game's songs; `archives.py` a game's SPC files from a folder, a zip or a set 7-Zip or unar unpacks; `python -m bitcomposer.translate` |
| `bitcomposer/written.py`, `performance.py`, `score.py`, `vocabularies/` | what the CLI and the player write by default since 2.0 (without `--classic`): `written.py` a song from a vocabulary on a sound set (`compose_written`), rendered through `spc/convert.py`; `performance.py` the player's performance of it (the theme asked for, the echo, the vibrato, the loop twice), kept out of the writer; `score.py` a Classic song as a score of voices for that back end (`--score`); `vocabularies/` the shipped vocabulary (`default.json.gz`) beside the library's and each imported game's |
| `bitcomposer/translate/` (the writer) | the whole-song writer: `whole/` the plan (`plan.py`, every draw from the tables; `token.py`, the balance token read into named facts) and the render (`render.py`); `writer/` each part's line bar by bar; `rhythm/` the counted words and the balance token's fields (`fields.py`, a part's fields by name); `harness.py` a part written into a real song in place of its own; `tables.py` outcomes counted under a context; `packtables.py` the tables a pack carries (`KEPT`); `lead.py` the lead pass (which voice carries the tune) |
| `bitcomposer/packs/` | the writer's sound sets, one module per style pack: its voices, their registry entries and its `PACK` habits; `packfile.py` reads pack files (`docs/PACKS.md`); `library.py` the packs on this machine, for the player's LIBRARY and SOUNDS screens (import in a worker process, add, export, move a voice, previews) |
| `bitcomposer/pattern.py`, `it_format.py` | channel layout, note writing, echo planning; the `.it` writer |
| `bitcomposer/cli.py` | the command line; its parser is also the player's list of compose settings |
| `bitcomposer/player/` | the player: `engine.py` (playlist, playback, auto-generate, the prune and KEEP, voice previews), the Qt window (`qml/Main.qml`, `backend.py`, `app.py`; the LIBRARY and SOUNDS screens are in them), `openmpt.py` and `audio.py` (libopenmpt and the sound output), `level.py` (the one level every song plays at, measured from its audio), `mpris.py` and `mediakeys_win.py` (media keys), `autostart.py`, `desktop.py` (the Linux menu entry), `update.py` (the release check, CANDIDATES, UPDATE and GET THE EMULATOR) |
| `tools/analyze.py` | measures Classic's songs from the files on disk, on Classic's channel layout (the harness behind Classic's tests, `tests/classic_support.py`); it does not measure a written song |
| `tools/spc_check.py` | measures SPC-to-IT conversions against the emulator, voice by voice; sweeps a folder of SPC files and reports by music driver |
| `tools/make_logo.py` | writes the README logo from the icon and the bundled font |
| `tools/windows/` | the Windows build: PyInstaller launchers (`launch_player.py` is also IMPORT's worker, started with `library.WORKER`), the icon and version-details makers, the Inno Setup installer and its privacy page |
| `docs/` | ANALYSIS, ROADMAP, PORTABILITY, PACKS (the pack file format), SPC-IMPORT (the plan), TRANSLATOR (its stages), IDIOM (the writer, in phases; `idiom/` holds their records and the vocabulary), LIMITS (the written songs' known limits), `drivers/` (the games the converter was tested on, by music driver); `images/` (the logo, the icon and the player's picture); the listening page (`index.html`, `tracks/`, `player/`), served by GitHub Pages |
| `tests/` | one module per area, sharing `support.py` |

A pack can also be a pack file, with no code at all (`docs/PACKS.md`). A habit or role the
composer starts reading must be added to `packs/packfile.py` too, or pack files cannot carry it;
the round-trip test in `tests/test_packfile.py` fails until it is.

Adding a built-in pack, a sound set a written song can play on (Classic
never sees it: it plays its own copies of its sounds, in
`bitcomposer/classic/`):

- its module in `bitcomposer/packs/`, as the four styled sets have theirs:
  the voices (`PRESETS`, `RELEASE`, and `ENVELOPES` where a voice is played
  with an SNES chip envelope of its own), `RANGES` for every pitched voice
  the pools name (a voice without one has no profile, `packs.profile`, and
  the writer cannot fit it to a part's register and speed), and `PACK`, its
  table in the shape `docs/PACKS.md` gives a pack file (palette, label,
  voices by role, habits, trims). A written song takes its voices from the
  pools by role and the kit, and reads the habits only for the echo, where
  the vocabulary has no echo word;
- registered in `packs/__init__.py` (the import, `_MODULES` and `PACKS`);
- its name in `written.SOUND_SETS`, the sets a written song may play on:
  `written.sound_set` turns any other name into bitComposer's own (`bit`),
  so without it `--pack NAME` plays on `bit` and says nothing;
- its name in the CLI's `--pack` choices (`cli.py`), and in the list of
  sets `--vocabulary`'s help gives;
- its name in `tests/test_written.py`'s test that every built-in voice has
  a profile, which names the sets it checks. `tests/test_packfile.py`
  reads every built-in pack back through the pack file format without
  being told.

Not in `--sound` or the player's `builtinSounds`
(`bitcomposer/player/qml/Main.qml`): those are Classic's lists, and Classic
refuses a sound it does not have. The player offers a written song
bitComposer's own voices or a game read on this machine, never a styled
set, so a new set is played from the command line (`--pack NAME`), as
`ffvi`, `mana`, `evermore` and `megamanx` are. Nothing draws it at random:
`--pack random`, the default, is not a draw, and a written song given no
set plays on `bit` (or, written from one of your games, on that game's
samples).

The byte-identical check, on one version, before and after the change:
written songs, as the player performs them and bare (without `--classic`
the command line writes from the vocabulary and does not read `--sound`):

```bash
mkdir -p /tmp/before
for s in $(seq 1 10); do python3 -m bitcomposer.cli -s $s -o /tmp/before/written-$s.it; python3 -m bitcomposer.cli --bare -s $s -o /tmp/before/bare-$s.it; done
```

then the same into `/tmp/after`, and compare:

```bash
diff <(cd /tmp/before && sha256sum *.it) <(cd /tmp/after && sha256sum *.it)
```

No output means no song changed. Add the options your change touches to
the loop (`--pack ffvi`, `--pack-file PACK.json`, `--no-carry-theme`,
...). Classic is not in the loop: it cannot change, and the suite's lock
says so on every run.

## Building the emulator

The emulator in `emu/` is Rust (why: `docs/SPC-IMPORT.md`), and is the one
part of the repository that needs a compiler: the Rust toolchain
(rustup.rs) and, for the Python module, maturin (`pip install maturin`).
Everything else stays pure Python.

```bash
cd emu
cargo test                          # the emulator alone; no Python involved
maturin build --release -o dist     # the Python module, as a wheel for this machine
```

The wheel is abi3: one file serves every Python from 3.10 on. Install it where the Python tests run (`pip install emu/dist/bitcomposer_emu-*.whl`) and they exercise it too; without it they skip. `bitcomposer/spc/emulate.py` names the emulator version it calls (`NEEDS`); bump both together when the binding changes.

`emu/Cargo.lock` is committed, so every wheel of a version is built from
the same crates; `cargo update` is a change to review like any other.

### Releasing the emulator

The emulator is published on PyPI as `bitcomposer-emu`, with a binary
wheel for each platform, on its own tags, apart from the package's
releases (it changes rarely, and a `bitcomposer` release needs no new
emulator unless `NEEDS` moved). The version lives in `emu/Cargo.toml` and
`emu/pyproject.toml`, which must agree, and the tag names it:

1. Bump both versions and, if the binding changed, `NEEDS` in
   `bitcomposer/spc/emulate.py` and the extra's floor in `pyproject.toml`.
2. Tag and push the tag, from `main` once the change is there:

   ```bash
   git tag -a emu-vX.Y.Z -m "emulator X.Y.Z: one line on what it is"
   git push origin emu-vX.Y.Z
   ```

   `emu.yml` runs the Rust tests with the whole instruction suite (fetched
   from SingleStepTests), builds a wheel for Linux x86_64 and aarch64 and
   Windows x64 (no macOS wheel for now; one was built through 0.3.2), and
   the sdist, runs the SPC tests against each wheel, and uploads them all
   through trusted publishing
   (the `pypi` environment, the pending publisher registered on pypi.org
   for this workflow file). Pull requests into `main` that touch `emu/`
   build and test the same way and publish nothing, as does a run started
   by hand (`gh workflow run emu.yml --ref <branch>`).
3. Check: `pip install bitcomposer-emu==X.Y.Z` in a fresh venv, and
   `python -m bitcomposer.spc --to-it song.it game.spc` runs on it.

Where no wheel matches (another architecture, a free-threaded Python,
which abi3 does not serve), pip takes the sdist and needs cargo; that is
why `bitcomposer` asks for the emulator as the `import` extra and not as
a dependency. On a pipx install the player's UPDATE asks for the extra
whenever the emulator is installed (`player/update.py`), so a release
that raises `NEEDS` brings the emulator along, and pipx remembers the
extra for a `pipx reinstall`.

The SNES sound CPU is checked against the SingleStepTests suite, 1,000
cases per instruction (81 MB, not in the repository): fetch
[ProcessorTests](https://github.com/SingleStepTests/ProcessorTests)'
`spc700/v1` folder and run

```bash
SPC700_TESTS=path/to/spc700/v1 cargo test --release -- --nocapture
```

Without `SPC700_TESTS` the suite says it was skipped and passes. To watch
a driver run: `cargo run --release --example run_spc -- song.spc 10`.

### Checking the SPC converter

`tools/spc_check.py` (it needs numpy, `pip install numpy`, for the arithmetic;
the package does not) renders a conversion and the emulator's own output and
compares them, the whole mix and then voice by voice (the emulator can play
one voice alone): loudness over time, the gap in dB, the level, the tone,
and each voice's echo against its dry sound. A converter change is judged
this way first and by ear second.

```bash
python3 tools/spc_check.py voice song.spc --seconds 30              # one song, voice by voice
python3 tools/spc_check.py voice song.spc --trace 3 --bands         # voice 3 over time; octave levels
python3 tools/spc_check.py sweep ~/spc /tmp/sweep --workers 12      # every <game>/*.spc under ~/spc
python3 tools/spc_check.py report /tmp/sweep/results.jsonl          # the summary, by music driver
python3 tools/spc_check.py sweep ~/spc /tmp/smoke --smoke /tmp/sweep/results.jsonl   # each driver's worst, a minute
python3 tools/spc_check.py sweep ~/spc /tmp/next --since /tmp/sweep/results.jsonl    # only what changed is measured
python3 tools/spc_check.py report /tmp/next/results.jsonl --against /tmp/sweep/results.jsonl   # what moved
python3 tools/spc_check.py traits ~/spc /tmp/traits.json             # what each song's driver does, per game
python3 tools/spc_check.py doc ~/spc /tmp/traits.json /tmp/sweep/results.jsonl   # docs/drivers/'s measured tables
python3 tools/spc_check.py family ~/spc                            # which games' drivers share code
```

`docs/drivers/` records every game tested, by console and music driver
(a file per driver family): its composer, what the driver does with the
sound chip, the scores and what is still off. A converter change or a new
game updates it from a sweep.

A `drivers.json` beside the game folders (`{"<game folder>": {"driver":
"<driver file>", "game": "<its name>"}}`) names each game's music driver,
which groups the report and decides which file in `docs/drivers/` a game
belongs in. `family` helps choose: it compares the games' driver code. The SPC files and the converted modules
are the user's and stay out of the repository.

## Style

Match the surrounding code. Comments explain *why* — most of them record a
defect that was measured and what the fix changed, so the next reader does
not re-break it.

## Cutting a release

The version lives in one place, `bitcomposer/__init__.py`; pyproject reads
it from there and the publish workflow refuses a tag that does not match it.

1. `CHANGELOG.md`: the Unreleased section becomes `## X.Y.Z — date`, with a
   one-paragraph summary at its top the way the earlier releases have.
2. `bitcomposer/__init__.py`: `__version__ = "X.Y.Z"`.
3. `docs/ROADMAP.md`: move what shipped out of the open items.
   If the release calls a newer emulator (`emulate.NEEDS`), release that
   first (Releasing the emulator, above) and raise the `import` extra's
   floor in `pyproject.toml` to it; a test fails until the two agree, and
   UPDATE then brings the new emulator with the release.
   If the shipped vocabulary changed since the last release, run the copy
   check on a machine that holds the games' reference phrases
   (`tools/copycheck.py`; the reference set is kept outside the
   repository, and the environment variable `BITCOMPOSER_REFERENCE` names
   its file): `python3 tools/copycheck.py --seeds 1-200 --carry-theme --band-returns`
   must find no copy.
4. The listening page (`docs/index.html`, which GitHub Pages serves from
   main's `docs`) plays the songs in `docs/tracks/`, listed in
   `tracks.json` in two sections: the writer's (`"generator": "writer"`,
   seeds 1 to 5 on bitComposer's own voices) and Classic's (`"generator": "classic"`,
   one each for six of its sounds). When a generator's sound changed,
   write its section again after step 2 (a Classic song's message names
   the version that wrote it; a written song's does not): each entry's
   `command` writes it, with `-o` and `-v` added, e.g.
   `python3 -m bitcomposer.cli -s 1 -o "docs/tracks/The Buried Arcade.it" -v`
   or `python3 -m bitcomposer.cli --classic --sound megamanx -s 24 -o "docs/tracks/Grotto Charge.it" -v`
   (without `--classic` a command writes a written song). Bring the entry
   up to date from the `-v` output (key, tempo, form, length) and set its
   version. `-v` names a written song's parts, not their voices; the voices
   are the plan's (`written.compose_written(seed=1)["plan"].log`, each
   part's "voice" line). A changed title renames the file.
   If the window changed, retake the README's picture of it after step 2,
   so it shows the new version; a home folder of its own keeps the four
   demo songs out of your Music folder and still shows `~/Music/bitComposer`:

   ```bash
   HOME=$(mktemp -d) sh -c 'python3 -m bitcomposer.player --screenshot docs/images/player.png --music-dir "$HOME/Music/bitComposer"'
   ```
5. Open a pull request from `dev` into `main`: CI (tests on every Python)
   and the Windows build run on it. Merge when both are green. There is
   nothing to wait for after the merge: main takes nothing but these pull
   requests, so the merge commit is the tree the pull request tested (CI
   runs once more on the push, for the README's badge; the Windows build
   does not).
6. Tag and push the tag:

   ```bash
   git tag -a vX.Y.Z -m "X.Y.Z: one line on what it is"
   git push origin vX.Y.Z
   ```

   The tag starts two workflows: `publish.yml` builds the sdist and wheel,
   checks the tag against the version and uploads to PyPI through trusted
   publishing; `windows.yml` builds the executables and the installer,
   installs and uninstalls it on the runner, creates the GitHub release
   from the tag message if none exists, attaches the zip and
   `bitComposer-setup.exe`, and adds the code signing policy link to the
   notes.
7. Check both: `pip install bitcomposer==X.Y.Z` in a fresh venv, and the
   release page carries `bitComposer-windows.zip` and `bitComposer-setup.exe`.
8. Start a player on the previous release (pipx on Linux, the installed
   one on Windows): it should offer UPDATE to the new version and come
   back on it. On a pipx install without the emulator, LIBRARY's GET THE
   EMULATOR should add it and come back with IMPORT ready.

The update path can be tried before any tag: `--try-update` makes the
player offer a local file as the update. On a pipx install, build a wheel
(`python3 -m pip wheel --no-deps -w dist .`) and run
`bitcomposer-player --try-update dist/bitcomposer-X.Y.Z-py3-none-any.whl`;
on Windows, `bitComposer.exe --try-update bitComposer-setup.exe` with an
installer from a Windows build. A player already open is handed the file.
In the Windows zip, UPDATE opens the release page instead, here the
file's folder.

A pre-release tag (`v1.0.0rc1`) goes through the same path. PyPI lists it
as a pre-release that `pip` and `pipx` only install by exact version, so it
proves the pipeline without becoming anyone's default. UPDATE offers it to
a player on a candidate, and to a release player whose SET → CANDIDATES
is on.
