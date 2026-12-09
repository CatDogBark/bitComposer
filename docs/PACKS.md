# Pack files

A pack is a sound for the generator: a palette (the chip it imitates),
voices for each part, and the habits of the scores it follows. The five
built-in packs (`bit`, bitComposer's own, and Classic's four styled sets)
are code; a **pack file** is the same thing as data, so a
pack can be added without touching the code. The SPC importer writes
them from a game's songs: the player's LIBRARY screen (IMPORT), or
`python -m bitcomposer.spc --pack OUT FOLDER|ARCHIVE`, a first thin pack
(`TRANSLATOR.md`, stage 2). A pack file is for written songs: a written
song takes a pack's sounds (`translate/whole/render.py`), and its echo
habits where the vocabulary has no echo word. Classic plays its own
sounds and reads no pack file, so a pack file's tempo, form, other
habits and trims are read by nothing; the format keeps them, and the
built-in packs say the same things in code for Classic.

A pack file is a JSON file, with the pack's own voices as WAV files
beside it. It is data only: a pack someone sends you cannot run anything.

```bash
bitcomposer --pack-file mypack/pack.json -s 7 -v
```

composes a written song on its sounds. A pack file is never drawn by a
random sound, only used when named, and `--classic` refuses one.

In the player, LIBRARY keeps the packs on this machine, each a folder in the
user's data folder (`~/.local/share/bitcomposer/packs`, or under
`BITCOMPOSER_DATA_DIR`): ADD A PACK brings one in from its pack file or
from an exported pack (one zip file of its folder, which EXPORT writes),
and USE ITS SOUNDS plays the next songs on it (WRITE shows it under YOUR
GAMES).

Since 2.0rc1 an import also counts the game's tables into its pack file
(the second format, `bitcomposer_pack: 2`, with `tables` beside the voices:
`translate/packtables.py`) and keeps the songs' readings in the data
folder's `readings.db`, so the pack is a vocabulary the writer draws from
as well as a set of sounds (`bitcomposer --vocabulary pack:NAME`; the
README's "Packs from your games").

A reading is kept with the version of the reader that made it
(`translate/store.py`, `VERSION`). An import reads again a song another
version read and leaves alone one this version read; the counts (a
game's tables, the library's) take only this version's songs, and
LIBRARY lists the others by game until their game is imported again.
Nothing can read them again by itself: a game's SPC files are not kept.

The readings outlive the pack. DELETE in LIBRARY asks "DELETE IT?" with
three answers: YES removes the pack's folder and keeps its songs'
readings, which the library's vocabulary goes on counting; YES, AND ITS
SONGS takes out of `readings.db` as well the songs that are the pack's
own, and counts the library again (its `vocabularies/library.json` goes
where no song is left); NO. Since 2.3.0 an import records the songs it
made the pack from, by their reading ids, in the pack's `translator.json`
(`song_ids`), since the game's name in the songs' tags is one two packs
can share; a song another pack records stays. A pack imported before
2.3.0 has no record and falls back to its game's name, only where no
other pack has that game: otherwise its songs are kept and the window
says why. Songs a DELETE kept, of games no pack has any more, are listed
under SONGS KEPT FROM DELETED GAMES, each game's with FORGET.

## An example

```json
{
  "bitcomposer_pack": 1,
  "name": "myrpg",
  "label": "My RPG",
  "palette": "snes",
  "voices": {
    "lead": ["flute", "flute", "snes_synth_lead"],
    "harmony": ["strings"],
    "drums": {"kick": "thump"}
  },
  "habits": {
    "tempo": {"slow": 2, "medium": 3, "fast": 0},
    "harmony_mode": {"sustain": 3, "stabs": 1},
    "echo": 1.0,
    "echo_delay": {"eighth": 1, "dotted": 2}
  },
  "trims": {"hihat": 20},
  "samples": {
    "flute":   {"file": "flute.wav", "note": 72, "loop": [1200, 5400], "release": "flute"},
    "strings": {"file": "strings.wav", "hz": 220, "loop": [3000, 9000], "release": "strings", "volume": 58},
    "thump":   {"file": "kick.wav"}
  }
}
```

## Fields

- **`bitcomposer_pack`**: `1`, or `2` for a file that carries the
  `tables` (below). Marks the file as a pack file and says which version
  of this format it is.
- **`name`**: lower-case letters, digits and `_`, starting with a letter,
  at most 24 characters, and not the name of a built-in sound. The pack's
  own voices are known by `<name>_<voice>` in songs and the mixer. A pack
  in the player's library is a folder of its name, so the library refuses
  the names Windows keeps for its devices (`con`, `prn`, `aux`, `nul`,
  `com1` to `com9`, `lpt1` to `lpt9`) on every platform.
- **`label`**: a short name to show. Defaults to `name`.
- **`palette`**: `chip`, `snes` or `genesis`: the chip whose engine rules
  the pack plays by (the SNES echo, the mix, the voices it can borrow).
- **`voices`**: the voices each part draws from. Any role left out keeps
  the palette's own voices, so a pack can change as little as its lead.
  - Lists of voice names, one drawn per song, a name repeated to draw it
    more often: `lead`, `alt_lead` (the bridge's lead; defaults to `lead`),
    `harmony`, `counter` (the counter-line), `arp`, `bass_heavy`,
    `bass_medium`, `bass_light`.
  - `bass_hi`: one voice, the bass line's upper-register sample.
  - `drums`: kit pieces and their voices: `kick`, `snare`, `hihat`, `tom`,
    `crash`, `open_hihat`, `rim`. Pieces left out keep the palette's kit;
    the chip palette has none, so a chip pack gives all seven.

  A voice name is one of the pack's own `samples`, or a built-in voice
  (any voice the palettes and packs have: `snes_strings`, `ffvi_harp`,
  `gen_lead`, ...).
- **`habits`**: weighted draws and settings in the shape Classic's
  built-in packs keep them. Classic reads no pack file, so of a pack
  file's habits only the echo ones are read, by a written song, as
  above. The list is below.
- **`trims`**: channel volumes (0 to 64) by part, in the shape of Classic's
  mix (read by nothing from a pack file):
  `melody`, `harmony`, `bass`, `arp`, `kick`, `snare`, `hihat`, `tom`, `crash`,
  `openhat`, `echo.melody`, `echo.harmony`, `echo.arp`.
- **`samples`**: the pack's own voices, by name (see below).

## Samples

Each of the pack's own voices is a WAV file (PCM, 8, 16, 24 or 32-bit,
mono or stereo, any rate; stereo is averaged to mono; at most two million
frames).

- **`file`**: the WAV, named relative to the pack file.
- **`note`** or **`hz`**: the pitch the recording sounds at its own rate,
  as a MIDI note (60 is middle C; fractions are cents) or in Hz. The voice
  is tuned from it. A kit voice may leave both out: it then plays as
  recorded.
- **`loop`**: `[start, end]` in sample frames, the part repeated while a
  note is held. Without one, the sample plays once (a pluck, a drum).
- **`release`**: how a held note fades when it ends, by family: `strings`,
  `choir`, `pad`, `brass`, `flute`, `organ`, `lead`, `keys`, `bass`, `psg`.
  Needs a loop. Without one, a note ends where it is cut.
- **`percussion`**: `true` for a kit voice: it is left at its own level
  rather than evened out with the tonal voices. Defaults to `true` for a
  voice the `drums` use and `false` otherwise.
- **`tonal`**: on a kit voice only, the same recording read as a pitched
  instrument: `{"note": 45.04, "loop": [2720, 7104]}`, with `note` or
  `hz` as above and `loop` and `release` optional, as above. A game may
  play as an instrument a recording the pack holds as a kit voice (Final
  Fantasy VI's distorted rhythm guitar, a snare to the pack's drum
  namer, is Battle Theme's riff). The kit still strikes the voice as
  recorded; a pitched part given it is tuned, and looped, by this
  reading. Without one a pitched part plays the kit voice as the kit
  does, its pitch unknown, and the written song's log says so. The
  reading is kept as a sample of its own under the voice's name with
  `_tonal` after it, so no other sample may take that name. The pack
  builder writes it for a kit sample the game plays as a pitched part;
  `tools/pack_tonal.py` adds it to a pack already built.
- **`volume`**: the default note volume, 1 to 64. Defaults to 60.
- **`envelope`**: the SNES chip envelope the game plays the sample with,
  as the SNES chip's own register bytes (0 to 255): `{"adsr": [ADSR1, ADSR2]}`
  or `{"gain": GAIN}`, one of the two. A written song plays the voice's
  notes with it, and the voice's `tonal` reading takes it too; without
  one they play flat at full level. Classic does not use it. The pack
  builder writes the envelope the game plays the sample with most.
- **`piece`**: on a kit voice, the drum the pack builder's namer took it
  for (`kick`, `snare`, `hat`, `tom`, `cymbal`). A record only: the
  reader accepts it and nothing reads it.

Tonal voices are evened out the way the built-in ones are: a sustaining
voice by its loop, so like voices sit at like levels. A voice whose loop
is much quieter than its attack, or that has no loop, counts as struck (a
pluck, a bell), which the harmony and the arp take into account.

## Habits

Weighted draws, as `{"name": weight}`; a name weighted 0 is never drawn,
and names left out are out:

| habit | names |
|---|---|
| `tempo` | `slow`, `medium`, `fast` |
| `energy` | `chill`, `normal`, `intense` |
| `scale_family` | `minor`, `major`, `pentatonic` |
| `harmony_voicing` | `full`, `thin` |
| `harmony_mode` | `stabs`, `sustain`, `rhythmic`, `ostinato`, `pulse`, `chug_sync`, `chug_offbeat`, `chug_gallop` |
| `bass_weight` | `heavy`, `medium`, `light` |
| `bass_style` | `steady`, `walking`, `octave`, `driving`, `drone`, `riff` |
| `riffs` | the bass riff when `bass_style` draws `riff`: `rock`, `gallop`, `drop`, `fifth_bounce`, `funk`, `octaves`, `pedal_push` |
| `drum_density` | `sparse`, `normal`, `busy` |
| `drum_swing` | `off`, `light`, `heavy` |
| `form` | `standard`, `aaba`, `rondo`, `short`, `linear` |
| `intro` | `arp_bed`, `pad_hook`, `riff_vamp`, `drum_pickup` |
| `arp_figures` | the arpeggio figures, `classic_up`, `up_down`, `broken_octave`, `cascade`, `sync_push`, `run16`, `gallop`, `offbeat_stabs`, `quarter_up`, `pedal_bounce`, `sparse_pulse` |
| `echo_wet` | `light`, `normal`, `wet` |
| `echo_delay` | `eighth`, `dotted`, `quarter`, `slap` (48 ms), `row` (one row) |
| `echo_stereo` | `bounce`, `centre` |

Chances, from 0 to 1:

- `echo`: that a song has echo at all.
- `counter_line`: that a chorus or bridge pattern carries a counter-line
  (0.3 without the habit).
- `drumless`: that a whole song has no kit.
- `crash_chance`: that a phrase start gets a crash.

Others:

- `section_rolls` (`true`/`false`): a tom roll into the next section.
- `fill_crash` (`true`/`false`): crashes in the drum fills.
- `hat_stroke` (0 to 1): the level of every second hi-hat hit, a
  player's back stroke; 1 plays them alike.
- `lead_shift` (semitones, -24 to 24): moves the lead's register.
- `echo_feedback` (`[low, high]`): each repeat's level relative to the
  last, drawn per song between the two.
- `power_chords`: `true` for fifths under every harmony voice, or a list
  of the harmony voices that play them.
- `lead_ranges`: lead voices and their `[lowest, highest]` MIDI notes.

The program checks all of this when it loads a pack, and a mistake is
reported with where it is (`habits.tempo.medum: not one of slow, medium,
fast`).

## The tables (format 2)

A pack file whose `bitcomposer_pack` is `2` may carry a `tables` field
beside the voices: what the game's songs do, counted from their readings
(`docs/idiom/phase-3-tables.md` records each table and why its shape was
kept). Everything else is as in format 1, and a format 1 file still
loads. The importer's pack is written in format 2 when its tables are
counted (`python -m bitcomposer.translate.packtables --db READINGS
--game NAME --into pack.json`); since 2.0 the writer draws from them
(`docs/IDIOM.md`, phase 6), as above.

```json
"tables": {
  "source": {"game": "Final Fantasy VI", "songs": 82, "version": 1, "votes": "shares", "discount": null,
             "lead": {"heard": 82, "relabelled": 9}},
  "tables": {
    "bass": {"what": "the bass's bar as a figure: positions with chord-tone marks",
             "shape": ["part", "meter", "tempo", "habit", "feel", "previous"], "mixture": true,
             "units": 4210, "songs": 71,
             "model": {"table": {"conditionings": [...], "vocabulary": [...], "contexts": [...], "floor": {...}},
                       "recall": {...}}},
    "lengths": {"what": "a part's length in bars, by the song's habit", "shape": ["part", "meter", "habit"],
                "mixture": false, "units": 410, "songs": 80, "model": {...}}
  }
}
```

- **`source`**: the game, how many of its songs were read, the tables'
  layout version, how they were counted (share votes, the discount), and
  whether the lead pass had run on the readings (`lead`: how many songs it
  heard voice by voice, and in how many it moved the tune to another
  voice; `heard` is 0 where the pass had not run on the readings as they
  were, `translate/lead.py`). `reader` is the version of the reader whose
  readings were counted (`translate/store.py`); tables an older release
  counted do not carry it.
- **`tables`**: by name, the tables `translate/packtables.py` keeps
  (`KEPT`: `rhythm`, `bass`, `chords`, `balance`, `echo` and the rest;
  `docs/idiom/VOCABULARY.md` names and explains every one, and CI checks
  that it does), among them the kit's bar tables a second time with `@2`
  after the name, counted in double time (`drums@2`, `drums-KSt@2`, ...);
  a table with nothing to count is left out. Each says what it
  is (`what`), its conditionings in order (`shape`), whether it is drawn
  as the song's own mixture (`mixture`: the model then holds the `table`
  and the `recall` shares), how much it was counted from (`units`,
  `songs`), and the `model` as `translate.tables` writes it: the
  vocabulary, the votes under each context, and for the figure tables
  the bar-cell `floor` that gives a bar never counted its likelihood.

The loader checks the field's shape only; `translate.packtables.read`
turns it back into the models.

## Where it is checked

`bitcomposer/packs/packfile.py` reads the format; the tests in
`tests/test_packfile.py` read every built-in pack back through it, so the
format can say everything the built-in packs say.
