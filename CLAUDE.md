# CLAUDE.md

bitComposer is procedural 16-bit game music: a pure-Python generator with no runtime dependencies that writes Impulse Tracker `.it` files, and a Qt player (`bitcomposer-player`; PySide6, plus jeepney on Linux) that composes as you listen. Since 2.0 the generator writes from a shipped vocabulary, and the 1.x generator is kept as Classic (`--classic`).

Read CONTRIBUTING.md first: it covers the tests, Classic's wall, the byte-identical check, where things live, building and releasing the emulator, checking the SPC converter and cutting a release. The notes below add to it.

## Branches, CI and pull requests

- `main` holds released code and nothing else. Work goes into `dev` through pull requests, one topic each, and `dev` merges into `main` for a release (CONTRIBUTING.md, Branches).
- CI as the workflows define it: `ci.yml` (the unit tests on Python 3.10 to 3.14, plus the vocabulary-map check; and the `everything` job, the whole suite on one Python with every optional part installed, failing on a skip not on its list) runs on every pull request into `dev` and into `main`, and on pushes to `main`. The Windows build (`windows.yml`) runs only on pull requests into `main`, on `v*` tags, or by hand.
- Before calling a pull request ready, run the whole suite locally with the player's dependencies (Qt offscreen; a skip is not a pass), plus CONTRIBUTING.md's byte-identical check when generator code changed. For a change that could break Windows, start `windows.yml` by hand on the branch (`gh workflow run windows.yml --ref <branch>`), since pull requests into `dev` don't run it.
- Writer changes are judged by measured metrics (the round's record, as the whole-song writer section below describes), never by ear alone. `tools/analyze.py` reads Classic's channel layout and does not measure a written song.
- A refactor of the writer must leave every written song byte-identical: CONTRIBUTING.md's loop (written songs as performed and bare, over fixed seeds, with the options the change touches) and a sha256 diff. Without `--classic` the CLI writes a written song and does not read `--sound`.
- Keep the CHANGELOG as you go: every pull request adds its own entry under `## Unreleased`, internal changes (tests, CI, docs, process) included. At release, check that every pull request merged into `dev` since the last tag is covered.
- Through release candidates the CHANGELOG heading stays `## Unreleased`; it becomes `## X.Y.Z` only at the final release, with the rcs as bullets inside that section.
- Run `rm -rf build` before building a wheel locally: a stale git-ignored `build/` makes `pip wheel` ship files already deleted from the source, and it can hide packaging faults (the package list is `[tool.setuptools.packages.find] include = ["bitcomposer*"]`). Check packaging from a clean `git archive` in a fresh venv, not from the working tree.

## Classic is frozen

- Classic, the 1.x generator behind `--classic`, lives in `bitcomposer/classic/` behind a wall and does not change: not a fix, not a comment, not a new file. `tests/test_classic_wall.py` holds every file in the folder to its checksum and `tests/test_classic_lock.py` holds 109 Classic songs to the files they were. Never write either test's checksum file again to make a change pass; if one of them fails, the change is at fault.
- The wall is one way. Nothing in `bitcomposer/classic/` imports from outside it (the standard library and the package's `__version__` apart). Code outside it (`bitcomposer/`, `tools/`) takes Classic only as `from bitcomposer.classic import <name>` with a name in its `__all__` (`compose_song`, `compose_and_save`, `save_song`, `resolve_sound`, `SOUNDS`, `STYLES`, `theory`), never a module inside the folder. Classic's own tests (`tests/test_classic_*.py`, `tests/classic_support.py`) do reach in.
- The folder holds Classic's own copies of `samples/`, `packs/`, `it_format`, `pattern`, `instruments`, `drums`, `echo`, `mix` and `names`. The modules of those names outside the folder are the writer's: change those, never Classic's, and do not try to keep the two alike.
- Classic plays its own sounds (chip, snes, genesis, bit, ffvi, mana, evermore, megamanx) and reads no pack file. A new built-in set, a new voice or an imported game is the writer's and does not reach Classic's lists.
- A written song must load none of Classic: the command line imports the front door inside its Classic branch only.

## Writing in the repository

- Repo files, docs, code comments, commit messages and pull request bodies never name a person for the maintainer: write "by ear", "on the listening page" or "the maintainer", as CONTRIBUTING.md does.
- The copyright holder is Enlightened Solutions LLC: LICENSE line 3 (the MIT text unchanged), the installer's AppPublisher and AppCopyright, and the executables' version resources (`tools/windows/make_version_file.py`, CompanyName and LegalCopyright), which `windows.yml` checks. The public contact is catdogbark@pm.me (README, pyproject authors, the installer's AppContact, the listening page's footer); the author is CatDogBark.
- In SPC work, write "SNES chip" for the S-DSP and "SNES sound CPU" for the SPC700, never a bare "chip", because `chip` is also the generator's NES-style palette (`--sound chip`). S-DSP and SPC700 may be given alongside. This holds in pull request notes and commit messages too.

## What the repository never holds

- Never commit a readings database or note data: the readings are the game's music. SPC files and converted modules stay out (CONTRIBUTING.md), the tune-copy reference set is kept outside (`tools/copycheck.py`), and only fitted statistics in `bitcomposer/vocabularies/` ship.
- bitComposer never ships a third-party program. Archives it cannot read itself (`.rsn`, `.rar`, `.7z`) are unpacked by the 7-Zip or unar already installed on the machine (`translate/archives.py`, whose docstring records the decision).
- Code under LGPL, Artistic or no stated licence (spc2it/OpenSPC/SNEeSe, snes_spc) is studied, never pasted. Code that enters the repo must be under a licence that fits an MIT project (MIT, BSD, zlib), with credit (docs/SPC-IMPORT.md).

## Packs and game sets

- Adding a game set: put the game folders beside the others, add each to `drivers.json` (`{"folder": {"driver": "<file slug>", "game": "...", "composer": optional}}`), run `tools/spc_check.py` `traits`, `sweep` and `doc` (`doc` regenerates the generated blocks in `docs/drivers/` and writes a skeleton file for a new driver), then hand-write the driver file's notes. CONTRIBUTING.md gives the commands.
- When SPC measurement shows a built-in style pack (ffvi, mana, evermore, megamanx) got a habit wrong, add a row with the numbers and where they were measured to `docs/drivers/snes/README.md`, "The style packs against the drivers in play", in the same pull request as the finding. Don't change the packs themselves unless asked.
- A thin pack with tables: `python -m bitcomposer.spc <spc dir> --pack <out dir> --name <name>`, then `python -m bitcomposer.translate.packtables --db READINGS --game GAME --into <out dir>/pack.json` adds the tables and marks the pack format 2 (docs/PACKS.md). `python -m bitcomposer.translate FOLDER --against SOUND --songs N` measures Classic songs on one of Classic's own sounds against the game's own (Classic reads no pack file).
- bitComposer's own voices (`docs/VOICES.md`): a recipe describes a sound and never holds one, no sample value and no phase, levels in whole decibels, times in whole milliseconds (`tests/test_bit_voices.py` holds it). A recipe changed on purpose rewrites `tests/bit_voices_lock.json` in the same pull request (`python tests/test_bit_voices.py --write`), naming the voices that moved; never to make a failing change pass. A voice stands for a game's samples by id (`stands_for`); a new game's sample joins a voice that already makes its sound or gets one of its own.
- Whole songs from a format-2 pack: `python tools/whole.py --pack PACK.json --seeds 1-20 -o DIR --game "Final Fantasy VI" --db readings.db` (defaults: the loop once, at most 48 bars, a 3 s fade). `--pack` is required; `--themed` and `--band-returns` turn on the two switches, `--stems DIR` writes each part alone, `--tail-bars N` plays the loop's first bars once more after the form, `--min-bars N` draws again any form shorter than N bars.

## The whole-song writer (`bitcomposer/translate/`)

### Before you change it

- Read the record of the earlier rounds that touched the same part or table: `docs/idiom/phase-4-writing.md` ("The integration" and the round records after it) for the writing, the Record section of `docs/idiom/phase-3-tables.md` for the tables, and `docs/idiom/VOCABULARY.md` for the tables the writer draws. The rules and numbers there were measured and heard, and the record says why each one stands.
- A writer is not patched past what its vocabulary says. When written songs miss something the games do, ask whether the vocabulary (the counted tables) has a word for it: if not, count a new unit from the readings and keep it as a table, never a weight, constant or steering rule in the writer; if a word exists and the writer still misses, fix how the tables are drawn from, as a fault. Where the choice between stretching an existing vocabulary and counting a new one is open, put it to the maintainer first; it is not made in code (docs/IDIOM.md, Rules of evidence).

### What a writer change carries

- A writer round is one branch and one pull request into `dev` (or stacked on the round below), merged with a merge commit, never squashed. Its commits: code and tests (with the refit `bitcomposer/vocabularies/default.json.gz` when the tables changed), then a separate commit for the docs, the round's record and the regenerated vocabulary map.
- The docs go in the same pull request: a CHANGELOG entry under `## Unreleased`, `docs/idiom/VOCABULARY.md` entries for new or changed tables, `docs/LIMITS.md` for what stays open, `docs/idiom/rules-to-words.md` where a rule becomes a word, the regenerated `docs/idiom/vocabulary-map.md`, and the round's record as a section in `docs/idiom/phase-4-writing.md`.

### The vocabulary map check

- `docs/idiom/VOCABULARY.md` describes every kept table (what it counts and what it controls) and is updated whenever a table is added or its counting changes. CI runs `python tools/vocab_map.py --check docs/idiom/VOCABULARY.md` and checks that `python tools/vocab_map.py --out /tmp/vocabulary-map.md` reproduces `docs/idiom/vocabulary-map.md` exactly; run both before pushing a change to the tables or the writer's source. The check also holds each table's italic trailer on the page to the code's own line (its shape, the functions that read it, the tables it conditions): `python tools/vocab_map.py --trailers docs/idiom/VOCABULARY.md` writes them. A new table needs its entry (a double-time `@2` table is covered by its base's entry when the page names it in code type).
- Each kept table needs a bold `**table**` entry in `docs/idiom/VOCABULARY.md`, or the map check fails.
- `tools/vocab_map.py` reads the writer's source (`bitcomposer/translate/whole/`, `writer/`, `harness.py`, `bitcomposer/performance.py`) by its syntax: a table is read where its name stands in a reading position off the models (`models["x"]`, `models.get("x")`, `"x" in models`, or an argument of a function that reads its parameter so, `_draw(models, "x", ...)`), and a table handed to a writer (`writer.bass(song, models["bass"], ...)`) is listed under that writer too. A quoted word anywhere else (a role's text, another dict's key, a context's value) is not a site. `tests/test_vocab_map.py` writes songs with every read off the models traced and fails where one is not on the map: a new way of reaching a table (another name for the models, a name put together where it is read) must be one the tool follows.
- Which table gives a conditioning its value is hand-kept in `tools/vocab_map.py`: `SOURCES` by the conditioning's name, and `SOURCES_OF` table by table where one name holds different facts (`habit` is a density habit, the echo habit, the step habit, the articulation and more). A new table whose conditioning is given by another table's outcome needs its entry there, and a new conditioning must not take a name `SOURCES` gives another meaning (a conditioning once named `kind` was renamed `note` for this).

### Tables and the shipped vocabulary

- A change to how a table is counted (`translate/packtables.py`, `KEPT`) reaches the songs only after the pack's tables are refit (`python -m bitcomposer.translate.packtables --db READINGS --game GAME --into PACK.json`) and the shipped vocabulary is written again from the refit pack. Rendering on an unrefit pack measures the old tables.
- A game read again loses what the lead pass wrote into its readings (which voice carries the tune, round 64): run `python -m bitcomposer.translate.lead GAME SPC_FOLDER --db READINGS` after every re-read and before the tables are counted. `packtables` says as it counts whether the pass has run, the tables' source keeps it (`"lead": {"heard", "relabelled"}`), and the shipped vocabulary's test in `tests/test_written.py` asserts it; rounds 102 to 151 were counted without it.
- A change that refits the counted tables commits `bitcomposer/vocabularies/default.json.gz` on its branch before the pull request; verify with `git log -3 -- bitcomposer/vocabularies/default.json.gz`.
- A fixed-seed test against the shipped vocabulary asserts the table's own values, never a bound that one draw happened to meet. Run the full local suite after the shipped vocabulary is in place. A test that needs a song with some fact (a kit, an echo, one song's token) finds its seed with `support.written_where` or `support.first_seed`, so a refit moves the seed and not the test.
- The sections of `whole`, `writer` and `rhythm` import one another, and each package gives some of its sections' names to functions (`whole.plan`, `writer.upper`, `rhythm.cells`). An import that looks unused may be what loads a section before its name is taken (`whole/render.py`'s of `measures`): `SectionAliasTests` in `tests/test_whole.py` fails when one is removed.
- The balance token is read in `whole/token.py` (`read_token` gives a `Token`, each fact an attribute; the readers of single fields and words, `form_of`, `loops_of` and the rest, are there too and `plan.py` imports them; `plan._plan_once` draws the token and unpacks it). A part's fields have names in one list, `rhythm.PART_FIELDS` (`translate/rhythm/fields.py`): the builder writes them with `part_fields_text(name=...)` and the reader takes `PartFields(text).name`, so a new field is a name added at the list's end, a value given in `rhythm.balance_units` and a read in `read_token`. The words of the song as a whole go the same way: `rhythm.SONG_WORDS` is their list in the token's order (`song=` last), the builder says `said["name"] = ...`, and `read_token` takes `spoken.name` (None where the token does not say it). A new token field is read there.
- The tests that read a balance token's parts split it with the reader's own `rhythm.token_words`, so a new word of the song as a whole needs no filter anywhere: its name in `rhythm.SONG_WORDS` is what tells it from a part. Since round 172 a fact of the song as a whole does not need a token field: add its table to `rhythm.OWN` and pass `own=token_song` where the plan draws it (`plan._draw`): the pooled draw is still made, and the token song's own answer is returned where it has one (`whole/own.py`). A fact with no pooled table at all (round 176, a kit piece's rate by its place in the bar) is a builder in `rhythm.OWN` alone: the plan reads every answer the song has with `own.answers`, and nothing is drawn.

### Random streams

- Every new plan-time draw gets its own stream, `random.Random(f"whole:{seed}:<name>")`, never `_plan_once`'s shared rng: inserting a draw there shifts every later draw (habits, registers, samples, notes). Retired draws stay in place. For a before/after, diff the plans' habits, samples and part logs first and assert they match apart from the new word.
- `plan()` retries `_plan_once` on one shared stream for themed songs, so a draw added inside `_plan_once` shifts the next attempt's key, form and band. Put new once-a-song draws after the retry loop (as `_plan_counter` is) or on an own stream.
- A draw that a later word overrides stays on the plan stream: removing it would shift every draw after it, so never drop one without replaying.
- A per-part draw loop on one stream couples the parts: dropping one part's draw re-deals every later part's. Give each part its own stream.
- Changing the chord chain's state in the middle of its draws shifts later shared-stream draws; post-process after the chain instead.
- The render stream `whole:{seed}:render` is shared by `samples_for` and the pack-habit echo fallback, so reordering or re-pooling one part's sample choice moves the others (the floors and the echo word have their own streams).
- `Table.p()` mixes every coarser level down to the root, so adding one part's units to a shared table shifts other parts' draws.

### Holds

- A writer's hold counts exactly as its token field counts: the same roots, the form's repeats as they will be played, over the whole song.
- A share hold counts the candidate note (would this note put the line over its share) rather than acting only once already over; a lagging hold lets the first note of a never-played class through.
- Anything changed in a chord part before the tune is written re-writes the tune, so holds on chord parts run after the tune and the counter-line are written.
- For a hold inside a part's writer an own stream is not enough: a bar drawn again puts every later bar in another context and re-pitches the tune. Write the bar as before, check it, and repair a failing bar in place with no draw; compliant songs then stay identical.

### Traps in the code

- `compose_written(vocabulary="default")` draws from the vocabulary shipped in the checkout (a pack file lends only sounds), so an old pack file alone is not a "before": monkeypatch the writer or use another checkout. `whole.song_of(plan)` has no written notes (use the result's `["written"]`). A `Table`'s back-off drops the last conditioning first, so order conditionings by importance.
- The packages re-export their sections' names: `bitcomposer.translate.writer`'s `__init__` rebinds `upper` (and `whole`'s rebinds `plan`) to the functions, so patch a module through `importlib.import_module("bitcomposer.translate.writer.upper")`.
- A registered pack names its samples with the pack's prefix (`<pack>_<id>`) while the tables and the pack file key the bare sample id, so a lookup by the prefixed name silently never matches (once it made every pool sample choice random). Resolve against the raw ids: `translate/whole/render.py`'s `raw` lambda strips `<pack>_`, and `best_sample` takes it.
- The readings' `Song` dataclass is unhashable (it cannot be a dict key), and `readings.UPPER` cannot be read when `arrangement.py` is imported (a circular import), so `arrangement.py` uses a literal tuple.
- In the plan records, a layered part's figure strings are `"line || second"` joined; split on `" || "` to read them.
