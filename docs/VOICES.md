# bitComposer's own voices

A written song names its instruments the way its vocabulary does: by the sample ids of the game the vocabulary was
counted from. The token's instrument for a part, its kit, and the ranges, speeds and lengths the tables hold are all
said of those ids. bitComposer's first set of its own sounds (`packs/bit.py`) has names of its own, so on it none of
those words had an answer, and a handful of hand-set tables (ranges, speeds, pools, one envelope, a fixed kit) stood in
for them.

bitComposer's own voices are sounds made by bitComposer, each of which says which game samples it stands for.
Registered in the bit set under those ids, a voice is what the writer finds when a song asks for one of them, so the
counted words answer for it exactly as they do on the game's own samples: a song on the voices is, note for note, the
song the game's samples would play. None of the game's audio is held or shipped.

## Where they live

| path | what |
|---|---|
| `bitcomposer/samples/recipe.py` | a voice from a recipe: the synthesis, `render(recipe, seed)` and `voice(recipe, seed)` |
| `bitcomposer/packs/bit_voices_data.py` | the voices (`VOICES`: each one's recipe, its seed and the samples it stands for) and, for each game, the facts its samples are played by (`GAMES`) |
| `bitcomposer/packs/bit_voices.py` | `use(game)`: the voices synthesised and registered once a process, and the set's table for the writer |
| `tests/test_bit_voices.py`, `tests/bit_voices_lock.json` | the recipe rule, each voice's sound held to its checksum, a song on the voices against a pack file of the same sounds |

They are what a written song plays on unless a sound set or a game is named: `written.OWN_VOICES` is on for
bitComposer's own set (`bit`, the default) since the voices were heard as whole songs, each beside the same song on the
game's samples. With it off, nothing of them is loaded and the first set plays as it did. The voices are made the first
time a song asks for them (a few seconds). A song on them is made in about the time one on the first set takes (0.86
against 0.82 seconds a song, the render included, the mean over twenty seeds on one machine). The voices' samples are as long as the
game's, several times the first set's, and the render makes a copy of each sample for each repeat of the echo, which
made a song on them take twice as long until 2.2.0; each copy is now made by one multiplication (`spc/snes_chip.py`,
`echo_coloured`).

What was made is kept, so only the first run pays for the making: one file in the user's cache folder
(`~/.cache/bitcomposer` on Linux, `bitComposer\cache` under the local application data on Windows, or wherever
`BITCOMPOSER_CACHE_DIR` says), which the next run reads back. The file is named for everything the sounds depend on
(each voice's recipe and seed, the samples it stands for, `recipe.py` itself, the version), so a change to any of them
makes the voices again and clears the file before it away; a file that is not whole is made again; a folder that
cannot be written costs only the making. It is audio bitComposer made and can make again, never a game's, and may be
deleted at any time. `bit_voices.kept()` is what a song takes; `bit_voices.rendered()` always makes them now. The
tests keep theirs in a temporary folder, never the user's (`tests/support.py`, `tools/run_tests.py`).

## A recipe describes a sound and holds none

A recipe is a short description, measured once from a recording and kept in place of it. Two kinds:

- **tone**, a pitched voice that loops: the levels of its harmonics while it sustains (`steady`) and in its first
  moments (`onset`), in whole decibels; its period and how many periods its loop runs (`period`, `periods`); its level
  at a few moments of its attack (`env`, whole milliseconds and decibels) and how long the attack is (`attack`); and,
  where it has them, how wide its chorus is (`chorus`), how much breath noise it carries (`breath`) and the noise of
  its strike (`strike`).
  The attack crosses from the onset's harmonics to the steady ones over its whole length, unless the recipe says how
  long the onset lasts (`onset_ms`, whole milliseconds). The attack is everything before the loop, and a voice's first
  breath may be gone long before that: one whose onset is a 40 ms puff of air ahead of a quarter second of steady tone
  kept its puff, fading, through all of it, and its tunes came out brighter than the game's.

  A tone may be one voice whose pitch moves, in place of a chorus: its pitch over the loop (`bend`, a few points in
  whole milliseconds from the loop's start and whole cents about its pitch, the last joined to the first), which the
  attack carries too. A singer's vibrato need not be centred on the note, so the pitch the voice is played by stays
  its period's, and its loop is as long as its own turn of the bend (`periods` need not be whole for such a voice).
  Its wave's own period may be a few of its pitch's (`under`): a voice that carries a series on half its pitch. And
  its harmonics may be given at even steps round the loop (`turn`, a list of them, the first at the loop's start),
  for a sung vowel: its bright places stay where they are while the harmonics move under them, so each harmonic
  swells and falls as the pitch turns. A chorus is several voices a little apart, and its copies beat against each
  other, faster the higher the harmonic: a singer's vibrato made as a chorus is rough where the voice is bright.

  A voice like that is measured with all its harmonics weighed together. One partial alone is a poor witness where
  it is weak: this one's pitch partial drops 8 dB at the bottom of each turn, and read by it the vibrato came out 20
  cents shallow there, enough for a note's first moments to read a semitone low.
- **hit**, a sound that plays once: a few partials, each with where its pitch starts and ends and its level at four
  moments (`partials`); noise in half-octave bands at four moments (`noise`); its level curve (`env`). A hit may give
  its own moments in place of the four quarters (`moments`, the bounds in whole milliseconds, spaced as a strike decays:
  0, 5, 15, 35, 75, 150, 300 ...), so a cymbal's first thump and its wash are told apart; how long it waits before it
  strikes (`delay`, whole milliseconds), where a level curve read over a window could not open that sharply; and its
  loudness as an RMS (`rms`) in place of its peak (`peak`).

  A partial is one steady line, a sine, unless it says how wide it is (`wide`, whole Hz): then it is a band of noise
  that wide with its middle on the partial's pitch. A cymbal's mode shimmers, a jingle beats against its neighbour, a
  drum's body is a rise in its noise and no tone at all: made as sines, these ring like struck metal bars. What a
  partial is, is measured and not assumed: a line of the recording is set against a sine and against bands of several
  widths made by `recipe.py` itself and read the same way, and takes the nearest; where the recording has no line, the
  recipe has no partial.

  A hit that gives its own moments has its level curve met in the mean: at each point the gain is the curve's level
  over the level the parts are given there, and what was drawn is not read. The noise keeps its own grain, and the
  quiet parts are not lifted each time a band of noise dips of itself (read and set right point by point, as the four
  quarters' curve is, such a voice came out brighter than its recording). The noise has sixteen half-octave bands;
  the last band a recipe gives runs to half its rate.

A recipe holds no wave: no sample value and no phase. Every phase and every noise sample is drawn by `recipe.py` from
the voice's seed, so the same recipe and seed make the same sound on every run, and the sound is bitComposer's own. A
recipe imitates the sound of an instrument; it is not a copy of a recording, and it must never become one.
`tests/test_bit_voices.py` holds every recipe to that: its fields, levels in whole decibels, times in whole
milliseconds, a bounded number of values.

The recipes in the repository were measured from Final Fantasy VI's samples, read from an imported pack. The tool that
measures them reads the game's own recordings and is kept outside the repository for now.

A measured voice is checked against its recording on two things, and both must hold. Energy by third-octave band and
moment says the sound is as loud in each place at each time. It cannot tell a pure tone from a rustle of the same
energy, so tone against noise is read beside it: in each band, how far the loudest line stands over the band's mean,
and which lines the two sounds share. A noisy voice is one draw of its noise, and so is a recording: the scores are
taken over several seeds, and two of the voice's own seeds differ by about as much as a good voice differs from its
recording.

## Standing for a game

`GAMES` holds, for each game the voices stand for, what a recipe does not say: each sample's envelope, release family,
level and percussion flag (a tone's pitch and loop are its recipe's; a one-shot keeps the pitch it was read at), which
samples each part draws from (`pools`, a sample as often as the game's songs give it the part), the kit, and the habits
of the game's scores. These are counted from the game's songs, like a vocabulary.

A voice's `stands_for` lists, by game, the samples it answers for. A second game's samples are added the same way: a
sample whose sound an existing voice already makes joins that voice's `stands_for`; one no voice makes gets a voice of
its own. The set grows as the writer learns more games.

## Changing a voice

A recipe changed on purpose changes that voice's sound, and its checksum in `tests/bit_voices_lock.json` with it:
write the lock again in the same change (`python tests/test_bit_voices.py --write`), and say in the change which voices
moved and why. The lock is never written again to make a failing change pass.
