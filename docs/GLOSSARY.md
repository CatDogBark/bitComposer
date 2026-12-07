# Glossary

The words bitComposer's code and docs use in a sense of their own. Each line says what the code means by the word;
"Also" lists the other senses the same spelling carries, which is where a newcomer goes wrong. The table mechanics
(unit, outcome, conditioning, backoff, mixture, urn, mask) are in `docs/idiom/VOCABULARY.md`, "Terms", and are only
summarised here. A name in the code that carries two senses is said so and left: a table's name, a conditioning, a
token's field and a random stream's name are all in the shipped vocabulary or in the draws, and renaming one changes
songs.

## The program's pieces

- **the writer** — the 2.x whole-song writer: `translate/whole/` (the plan, `plan.py`; the render, `render.py`; its
  entry `whole.compose`, which lives in `whole/measures.py`), `translate/writer/` (each part's line bar by bar) and
  the front door `bitcomposer/written.py` (`compose_written`). Also called "the whole-song writer", "whole", "the
  idiom" (docs/IDIOM.md), and in older comments "the generator". **The writer bare**: `whole.compose` without the
  player's performance (`Performance.none()`, the tools and Song Checks).
- **written song** — a song the writer writes from a vocabulary (the product's default since 2.0).
- **Classic** — the 1.x generator, frozen in `bitcomposer/classic/` behind `--classic`. In code comments outside
  that folder, "the generator" and "the generator's songs" almost always mean Classic (`score.py`, `translate/
  against.py`, `translate/measures.py`); in CLAUDE.md and the README "the generator" means the whole product.
- **the translator** — the reading side of `bitcomposer/translate/`: a game's SPC music read as notes, beats, parts,
  chords and form (`events.py`, `beat.py`, `roles.py`, `harmony.py`, `form.py`, `reading.py`), kept in the readings
  database (`store.py`). The package `translate/` also holds the writer and the counting; the name covers both.
- **the importer / SPC converter** — `bitcomposer/spc/`: SPC files to a module and a thin pack.
- **performance** — what the player asks for and adds after the writing (theme, echo, vibrato, loops, fade):
  `bitcomposer/performance.py`.

## The vocabulary

- **reading / the readings** — a song's played notes read as music (`translate/reading.py`); the readings are the
  database of them on the user's machine. Also: `translate/rhythm/readings.py` is not a reader but the counting
  code's song loader and bar units (one letter from `reading.py`).
- **vocabulary** — the counted tables a song is written from: `{"source": {...}, "tables": {name: entry}}`. Three
  kinds: shipped (`vocabularies/default.json.gz`), `library` (all imports), `pack:<name>` (one import). Also:
  `translate/vocab.py` is stage 4's harmony counts (a report), not a vocabulary.
- **table** — outcomes counted under conditionings (`tables.Table`, or a `Cache` mixture). **Kept**: listed in
  `packtables.KEPT` and so counted into every vocabulary. Also: in `written.py` and `packfile.py` a sound set's dict
  is called `table` ("the pack's table"), one letter from "the pack's tables" (its vocabulary).
- **word** — VOCABULARY.md's name for a table ("the echo word", "the once-a-song words" of `rhythm.OWN`). Also: a
  song-level fact in the balance token (`rhythm.SONG_WORDS`: `key=`, `form=`, `song=`); the `word` conditioning of
  `song_answers`, which holds a table's name.
- **shape / conditioning** — a table's ordered list of the values it is counted under, coarsest first; backoff drops
  the last first. The first conditioning is nearly always named `part`, but holds whatever the table is keyed by: a part, a
  sample id (`ranges`, `sample_*`, `kit_rates`), a kit letter (`kit_seconds`), a drum group (`drums-KSt`), or a
  pseudo-part (`song`, `form`, `arrangement`, `echo`, `theme`, `tune`, `carrier`, `return`, `upper`).
- **habit** — a part's density and repetition class, drawn once a song (`habits`, `bass_habits`). As a conditioning
  name, any once-a-song class: the echo habit (the recall tables), the step habit (`moves`, `relations`), the
  articulation (`values`), the chord motion (`changes`), the chords' richness (`voicings`), the kit's density tier
  (`part_textures`, `part_entries`, `kit_pieces`), the length habit (`lengths`); `tools/vocab_map.py` says which, table
  by table (`SOURCES_OF`). Also: a sound set's **habits** (`pack["habits"]`: Classic-style knobs, `echo`,
  `tempo`, `scale_family`, `drumless`). Code disagreement: the builder `habit_units` counts the articulation habit
  (table `articulation`), and `rhythm_habit_units` the table `habits`; `tables.SPECS["habits"]` is the articulation.
- **tier** — the density third of a habit (sparse, medium, dense).
- **once a song / once a bar** — a word drawn one time for the song (a habit, a key) or bar by bar as a mixture.
- **@2 table** — a kit bar table counted a second time with half-speed songs in double time (`packtables.DOUBLE_TIME`).
- **balance token, token** — one game song's whole band as one string: per part `role=` and its fields
  (`rhythm.PART_FIELDS`), then the song's words (`SONG_WORDS`). A written song rides one token. `whole/token.py`
  reads it into a `Token`. Also: `fields.token_words` names each whitespace piece of the token a `token`.
- **token song / own answer** — the game song a token is (`song=`); its own answers to the `rhythm.OWN` words, kept
  in the `song_answers` table and taken over the pooled draw (`whole/own.py`).
- **own** — Also: the parameter `own` is a set of the pack's own sample names in `whole.compose`/`samples_for`, and
  the token song's id in `plan._draw`; `OWN_VOICES` is bitComposer's own sound set; "own stream" below.
- **own stream** — a draw on its own `random.Random(f"whole:{seed}:<name>")` so it shifts no other draw. Code: the
  writer's part streams are `"{seed}:<part>..."` without the prefix, the performance's `"written:{seed}:..."`.
- **hold** — a writer rule that keeps a line to its token's or word's share, repairing a failing bar in place
  (CLAUDE.md, "Holds"). Also: a **held** note (articulation: held or detached), a **held** bar (`period_holds`), a
  chord **hold** share (`holds=`), a kit piece's **hold** (how long it is keyed).
- **round** — one numbered change to the writer with its record (`docs/idiom/phase-4-writing.md`). Also: a form played
  "round again" (`round_again`).

## The music

- **part** — a band role: bass, harmony, accompaniment, arp, counter, melody, drums (`roles.py`; code spells it
  `role`, `R.BASS`). Also: a section of the form ("a part's length in bars": `lengths`, `loop_parts`, `sizes`),
  which other entries call a **section**.
- **upper parts / chord parts** — harmony, accompaniment, arp (`rhythm.UPPER`).
- **tune / melody / lead** — the tune is the `melody` part's line (`R.MELODY`); docs say tune, code says melody. The
  **lead** is the voice that carries the tune in a game song (the lead pass, `translate/lead.py`). Also: `lead` is
  the melody's sample pool in a pack (`POOLS[R.MELODY]`), an instrument family in `samples/`, and a key in a
  vocabulary's source.
- **theme** — the tune's opening phrase where it comes back (`phrase_letters`); a **themed** song is drawn until it does.
- **counter, counter-line** — a second melodic line beside the tune (`R.COUNTER`).
- **accompaniment** — the chord part that plays figures (`R.ACCOMP`).
- **voice** — one line of notes on one channel; a part holds one or more (`plan.voices`); the voices beyond the line
  are its **layers**. Also: one of the SNES chip's eight voices; one of bitComposer's own sounds (`bit_voices`,
  docs/VOICES.md); a pack's `voices` key, which holds sample pools by role, not voices.
- **sample** — a game's recorded instrument (BRR), named by its hash (`s` and ten hex digits); a sound set's samples.
- **sound set** — what a written song plays on: a built-in set (`bit`, `ffvi`, `mana`, `evermore`, `megamanx`;
  `written.SOUND_SETS`) or an imported pack. Code calls it `pack`, `table` or `sounds`; Classic's `--sound` lists are
  separate.
- **pack** — (a) a built-in style pack module (`packs/ffvi.py`); (b) a pack file (`pack.json`, `packs/packfile.py`;
  format 1 sounds only, format 2 with a vocabulary under `tables`); (c) an imported game in the library.
- **kit / piece / letter / slot** — the drums: the pieces kick, snare, hat, tom, cymbal, other; their letters
  K S h t c o; a slot is the sample name the kit strikes (`kick`, `hihat`, `open_hihat`). Also: the pack sample
  field `piece` (read by nothing).
- **figure** — a part's bar as a pattern (onsets, chord-tone marks); the figure tables are `rhythm`, `bass`, `drums*`.
- **cell** — a tune's bar or half bar as a rhythm with its intervals, the unit the tune recalls.
- **phrase** — four bars of the tune: contour, peak, ending, relation to the one before.
- **form** — the song's sections in order (`A B A C`). Also: two modules (`translate/form.py` reads a song's
  repeats; `translate/rhythm/form.py` counts the form tables), a table, and a token word.
- **loop** — where a song returns when it ends (`loops`: its chord; `loop_parts`, `loop=`: its section). Also: a
  voice's repeating figure (the `loops` part field, `hold_loop`; the harmony's are the `cycle=` word), and how many
  times the song plays through (`Performance.loops`).
- **echo** — the SNES chip's echo (EVOL, EDL, EFB): the `echo` table and the token's `echo=` word. Also: the **echo
  habit**, how much a tune repeats itself bar by bar (`echo_habits`, the recall tables), unrelated to the SNES chip's
  echo; `plan.extras["echo"]` is the SNES chip's, `plan.extras["melody"]["echo"]` the tune's habit; and
  `Performance.echo = "habit"` (the writer's own draw: the vocabulary's echo word, else the sound set's echo knobs).
- **measures** — yardsticks counted on a song (`translate/measures.py`), never bars. Also: `whole/measures.py` holds
  the writer's entry `compose` besides the measures.
- **chip** — `--sound chip`, the NES-style palette. Write **SNES chip** for the S-DSP (CLAUDE.md).
- **bit** — the brand prefix; the `bit` sound set (bitComposer's own sounds).
