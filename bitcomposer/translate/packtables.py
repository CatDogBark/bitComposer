"""The tables a pack carries in the format's second version (docs/PACKS.md,
"The tables"): the shapes phase 3 kept (docs/idiom/phase-3-tables.md, the
record), fitted on one game's readings, written as JSON beside the voices
and read back as the models the writers draw from.

    python -m bitcomposer.translate.packtables --db PATH --game NAME [--out tables.json] [--into pack.json]

`--out` writes the tables alone; `--into` adds them to a pack file (the
importer's, docs/TRANSLATOR.md stage 2) and marks it format 2. Every kept
table is counted with share votes and absolute discounting (DISCOUNT); the
figure tables stand on the bar-cell floor and, like most, are drawn as the
song's own mixture (tables.Cache: the recall table beside the table)."""
import argparse
import json
import sys
from pathlib import Path

from . import phrases, rhythm, tables

VERSION = 1                          # of the tables' layout inside a pack
VOTES = tables.SHARES
DISCOUNT = None                      # Witten-Bell for every table a pack carries: a pack's tables are drawn from, not scored
                                     # (phase 3 chose absolute discounting at 0.75 a vote for held-out bits), and under
                                     # absolute discounting a draw left the data: a one-vote-an-outcome table (registers,
                                     # balances) gave 56 % of its draws to the vocabulary evenly, and the figure tables gave
                                     # their long tail (a bar one song played) wholly to the cell floor, whose runs the
                                     # manner refuses, so a "new" bar was mostly a common bar again (the whole songs'
                                     # rounds 1 to 3, docs/idiom/phase-4-writing.md)
FIGURE = ("part", "meter", "tempo", "habit", "feel", "previous")   # the figure tables' shape: the tempo class (round 61), the habit, then the song's feel, before the chain (writer.SHAPE);
                                                           # a floor stepping down from a one-song context lets the feel go first and keeps the habit
DRUM_FIGURE = ("part", "meter", "classes", "tempo", "feel", "previous")   # a single-letter drum limb's: its slot's strike class (round 81) before the tempo class, so a draw
                                                           # keeps the class while the tempo and the feel go; the class says the density, so the habit is not in the shape
                                                           # (it drives the recall urn, and the cap of a kit written without classes): a one-song habit level under the
                                                           # class had rested in 0.87 of its bars and silenced the hat
LIMB_FIGURE = ("part", "meter", "limb1", "limb2", "limb3", "tempo", "feel", "previous")   # the kick-snare-tom limb's: a field a letter, the densest slot's first
                                                           # (readings.limb_order), so a draw lets the sparser letters' classes go and keeps the backbone's

# name -> (where the units come from, the builder, its keyword arguments, the shape, on the cell floor, as the song's
# mixture, what the table says), in the record's order
KEPT = {
    "rhythm": ("rhythm", "units", {}, FIGURE, True, True, "a part's bar as an onset pattern (an upper part's own line where it holds two voices or more)"),
    "values": ("rhythm", "value_units", {}, ("part", "value", "habit"), False, False, "a melody note held or detached, by its value"),
    "habits": ("rhythm", "rhythm_habit_units", {}, ("part", "tempo", "weight"), False, False, "a part's density and repetition habit, drawn once a song given the tempo and the part's weight in the band"),
    "bass": ("rhythm", "bass_units", {}, FIGURE, True, True, "the bass's bar as a figure: positions with chord-tone marks"),
    "bass_habits": ("rhythm", "bass_habit_units", {}, ("part", "tempo", "weight"), False, False, "the bass's habit (density, tones, octaves), drawn once a song given the tempo and its weight"),
    "drums": ("rhythm", "drum_units", {}, ("part", "meter", "kit", "tempo", "habit", "feel", "previous"), True, True, "the kit's bar as one figure, every piece on its slot's sample (round 81), under the pieces the song's kit strikes, then the tempo class (round 61), before its habit and feel (round 58: a draw backing off past the kit had landed on every kit's bars, none on this kit's pieces, and left the bar silent): what a song written whole repeats and varies as a kit does; a kit whose token carries strike classes is written from its limbs instead (round 81)"),
    "drums-KSt": ("rhythm", "drum_group_units", {"letters": ("K", "S", "t")}, LIMB_FIGURE, True, True, "the kick, snare and toms' bar, under the three slots' strike classes, the densest slot's first (round 81: each slot's sample's hits a bar in its song, rare under half, an accent under one, sparse to two, medium to six, dense over)"),
    "drums-h": ("rhythm", "drum_group_units", {"letters": ("h",)}, DRUM_FIGURE, True, True, "the hat's bar, under the hat slot's strike class (round 81: Strago's click on beat two is an accent, a ride in eighths is dense)"),
    "drums-c": ("rhythm", "drum_group_units", {"letters": ("c",)}, DRUM_FIGURE, True, True, "the cymbals' bar, under the cymbal slot's strike class (round 81)"),
    "drums-o": ("rhythm", "drum_group_units", {"letters": ("o",)}, DRUM_FIGURE, True, True, "the other drum sounds' bar, under the slot's strike class (round 81: Wild West's pitched blip, two a bar, is medium)"),
    "drum_habits": ("rhythm", "drum_habit_units", {}, ("part",), False, False, "the drums' density habit, drawn once a song"),
    "kit_pieces": ("rhythm", "kit_piece_units", {}, ("part", "habit"), False, False, "the kit pieces a song's drums strike (letters: kick, snare, hat, tom, cymbal, other), by the kit's habit tier, drawn once a song"),
    "voicings": ("rhythm", "voicing_units", {}, ("part", "shape", "habit"), False, True, "which chord tones an upper part holds in a span"),
    "widths": ("rhythm", "width_units", {}, ("part", "shape", "previous"), False, True, "how wide the upper voicing sits"),
    "voicing_habits": ("rhythm", "voicing_habit_units", {}, ("part",), False, False, "an upper part's richness habit, drawn once a song"),
    "motions": ("rhythm", "upper_motion_units", {}, ("part",), False, False, "how an upper part moves through its tones (block, mixed, arpeggiated), drawn once a song"),
    "chords": ("rhythm", "chord_units", {}, ("part", "mode", "previous"), False, True, "a bar's chord as a numeral in the key, after the bar before's"),
    "changes": ("rhythm", "change_units", {}, ("part", "meter", "habit"), False, False, "where in the bar the chord changes, by the song's motion"),
    "cadences": ("rhythm", "cadence_units", {}, ("part", "mode", "length"), False, False, "how a part's progression ends"),
    "loops": ("rhythm", "loop_units", {}, ("part",), False, False, "the chord the loop returns to"),
    "loop_parts": ("rhythm", "loop_part_units", {}, ("part", "intro"), False, False, "the form's part the loop returns to (0 the first, 1 the second), by whether the song opens with an intro the form never comes back to; drawn once a song on an own stream (round 98)"),
    "form": ("rhythm", "form_units", {}, ("part", "meter", "index"), False, False, "a part of the form: new, again or back, by its index"),
    "lengths": ("rhythm", "length_units", {}, ("part", "meter", "habit"), False, False, "a part's length in bars, by the song's habit"),
    "letters": ("rhythm", "letters_units", {}, ("part",), False, False, "a song's form as its parts' letters in order (A B A B C), drawn whole"),
    "phrase_letters": ("rhythm", "phrase_letter_units", {}, ("part", "phrases", "form"), False, False, "a part's phrases as letters: the theme head again, an earlier head again, or new"),
    "theme_body": ("rhythm", "theme_body_units", {}, ("part",), False, False, "how much of the theme phrase comes back with its head"),
    "return_band": ("rhythm", "return_band_units", {}, ("part",), False, False, "which of the chords, the bass and the accompaniment come back with the theme"),
    "theme_doubling": ("rhythm", "theme_doubling_units", {}, ("part", "place"), False, False, "which other parts double the theme's cell where the tune plays it, and how far from the tune, at its statement or later"),
    "tune_doubling": ("rhythm", "tune_doubling_units", {}, ("part", "place"), False, False, "which other parts double the tune's cell in a bar that is not the theme's, and how far from the tune"),
    "theme_carrier": ("rhythm", "theme_carrier_units", {}, ("part",), False, False, "the part that carries the theme phrase where the tune's phrase is not the theme: the bass, the counter, the accompaniment, or none"),
    "contours": ("phrases", "contour_units", {}, ("part", "mode"), False, True, "a four-bar phrase's contour"),
    "peaks": ("phrases", "peak_units", {}, ("part", "mode", "contour"), False, False, "where a phrase peaks, by its contour"),
    "endings": ("phrases", "ending_units", {}, ("part", "mode"), False, True, "the note a phrase ends on, against the key"),
    "relations": ("phrases", "relation_units", {}, ("part", "mode", "habit"), False, True, "how a phrase stands to the one before"),
    "moves": ("phrases", "move_units", {}, ("part", "mode", "habit", "place", "tone", "previous"), False, True, "the tune's move note to note, under the song's stepwise habit, by where the arriving note falls in its beat and the tone the note left stands on against the chord, after the move before"),
    "step_habits": ("phrases", "step_habit_units", {}, ("part",), False, False, "how stepwise a song's tune is (leaping, mixed, stepwise), drawn once a song"),
    "repeat_habits": ("phrases", "repeat_habit_units", {}, ("part",), False, False, "how often a song's tune repeats a note (rare, some, many), drawn once a song"),
    "melody_recall": ("rhythm", "melody_recall_units", {}, ("part", "habit"), False, False, "the tune's urn: a bar the same as the one before, an earlier one again, or new, by the song's echo habit"),
    "cell_rhythms": ("rhythm", "new_cell_rhythm_units", {}, ("part",), False, False, "a new cell's rhythm: new to the tune, the bar before's, or an earlier one's"),
    "echo_habits": ("rhythm", "echo_habit_units", {}, ("part", "tempo", "weight"), False, False, "how much of its tune a song echoes bar by bar, drawn once a song"),
    "texture": ("rhythm", "texture_units", {}, ("part", "meter", "previous"), False, True, "which parts sound in a bar, after the bar before's"),
    "presence": ("rhythm", "presence_units", {}, ("part", "meter", "previous"), False, True, "a part playing or resting in a bar"),
    "parts": ("rhythm", "parts_units", {}, ("part", "band"), False, False, "whether a song has each part, by the band's size"),
    "voices": ("rhythm", "voices_units", {}, ("part", "band"), False, False, "how many voices a song uses"),
    "doubles": ("rhythm", "double_units", {}, ("part",), False, False, "what a song's double voices double, and how"),
    "layers": ("rhythm", "layer_units", {}, ("part", "rank"), False, False, "what each voice of a part beside its line does, by its rank: doubling at an interval, alternating, or apart (how far off, how dense)"),
    "feels": ("rhythm", "feel_units", {}, ("part",), False, False, "a song's feel, duple or triple (a quarter of its onsets or more on triplet positions), drawn once a song; every figure table is drawn by it"),
    "layer_sounds": ("rhythm", "layer_sound_units", {}, ("part", "voice"), False, False, "the share of its gap a note sounds for a layered part's line and for its second voice"),
    "periods": ("rhythm", "period_units", {}, ("part", "length", "tempo"), False, False, "a backing part's period inside a part of the form: the lag in bars at which its bars repeat (1, 2, 4, 8) or none, by the part's length and the tempo"),
    "period_holds": ("rhythm", "period_hold_units", {}, ("part", "period"), False, False, "inside a backing part's period, a bar playing the bar a period before again (held) or not (varied)"),
    "second_figures": ("rhythm", "second_figure_units", {}, ("part", "layer", "feel", "tempo", "onsets", "line"), False, False, "a layered part's second line, under its voices' note share over the line (sparse, half, full; round 65) (an upper part's pattern, the bass's figure, the counter's bar beside its line since round 76) under the line's own bar, by the song's feel and tempo band, where the part holds two voices or more"),
    "layer_samples": ("rhythm", "layer_sample_units", {}, ("part",), False, False, "the samples a layered part's line and its second voice play, as a pair, drawn once a song"),
    "voice_intervals": ("rhythm", "voice_interval_units", {}, ("part", "kind", "line", "previous"), False, False, "a voice beside the line's interval to the line's note where they strike together, in scale steps (7 an octave) where the line's note is on the scale and in semitones (s-4) where it is off it, by the part, the relation (apart or alternating; the counter-line's beside the tune: same sample as the tune, or other), the line note's state (scale, altered) and its interval before"),
    "voice_moves": ("rhythm", "voice_move_units", {}, ("part", "kind", "place"), False, False, "a voice beside the line's move from its own last note, in scale steps, by the part, the relation and whether it strikes with the line or alone"),
    "counter_figures": ("rhythm", "counter_figure_units", {}, ("part", "weight", "feel", "tempo", "onsets", "line"), False, False, "the counter-line's bar as a mask over the tune's bar: which of the tune's onsets it strikes with and its own, by the counter's weight in the band, the song's feel and tempo band, the tune's onset count and pattern (its own onsets alone where the tune rests)"),
    "counter_samples": ("rhythm", "counter_sample_units", {}, ("part",), False, False, "whether a song's counter-line plays the tune's sample (same) or another (other), drawn once a song: the kind its interval and move words are drawn under, and its sample at the rendering"),
    "counter_shares": ("rhythm", "counter_share_units", {}, ("part", "tune"), False, False, "the counter-line's level as a share of the song's loudest part's, in tenths, by the band the tune's own share falls in, drawn once a song after the tune's"),
    "counter_pairs": ("rhythm", "counter_pair_units", {}, ("part", "tune"), False, False, "the counter-line's sample where it plays another than the tune's, by the tune's sample (the pack's ids), drawn once a song at the rendering"),
    "sample_lengths": ("rhythm", "sample_length_units", {}, ("part", "speed"), False, False, "the shortest note a sample is played at (ms, a class), by the sample and its speed class in the song (slow, medium, fast): a note's floor on it"),
    "sample_speeds": ("rhythm", "sample_speed_units", {}, ("part",), False, False, "the fastest bars a sample is played in (notes a second, a class), by the sample: weighed in its choice for a part"),
    "cell_handoffs": ("rhythm", "cell_handoff_units", {}, ("part", "habit", "place"), False, False, "a tune's half-bar cell taken up by another part in a later bar: which part and how many bars on, by the song's echo habit and the cell's place (theme or other)"),
    "half_recall": ("rhythm", "half_recall_units", {}, ("part", "habit"), False, False, "what a tune's half-bar cell is to the tune so far (same, earlier, new), by the song's echo habit: the tune writer's urn at the half bar"),
    "half_shapes": ("rhythm", "half_shape_units", {}, ("part", "onsets", "habit"), False, False, "what a half bar of the tune's notes does as a whole, for each half bar of three onsets or more in a part of the form that is not a repeat: its pitches as scale steps of the song's key from its first note (\"0 1 2 3\" a run up; a note off the scale the scale tone under it marked #), by the half's onsets and the song's shape habit: the tune writer lays a new half bar of as many onsets from its first note"),
    "shape_habits": ("rhythm", "shape_habit_units", {}, ("part",), False, False, "how directed a song's tune is half bar by half bar (directed: 0.45 or more of its half bars of three onsets or more a run by step one way, an arpeggio one way or a pedal; free: under 0.25; mixed), drawn once a song, its balance token's song's own first: what the half_shapes word is drawn under"),
    "recall_moves": ("rhythm", "recall_move_units", {}, ("part", "recall", "chord"), False, False, "how far a recalled tune cell sits from its last occurrence (at pitch, with the chord root, or by semitones), by whether it is the bar before's cell and whether the chord under it is the one under its source: the tune's echoes land as the game's do"),
    "recall_continues": ("rhythm", "recall_continue_units", {}, ("part", "habit"), False, False, "whether a passage the tune recalls goes on with the bar after its source (yes, no), by the song's echo habit"),
    "pair_recall": ("rhythm", "pair_recall_units", {}, ("part", "habit"), False, False, "what a two-bar group of the tune is to the tune so far (same, earlier, new), by the song's echo habit: the tune writer's urn at the pair"),
    "pair_bar_recall": ("rhythm", "pair_bar_recall_units", {}, ("part", "habit"), False, False, "what a bar inside a new pair is to the tune so far (same, earlier, new), by the song's echo habit: the bar urn inside a new pair"),
    "recall_sources": ("rhythm", "recall_source_units", {}, ("part", "habit"), False, False, "where a tune's echo points: the section it is in, the theme phrase, or another section, by the song's echo habit"),
    "part_speeds": ("rhythm", "part_speed_units", {}, ("part", "habit"), False, False, "a part's fastest bars (notes a second, a class), by the part and its habit's density: what its sample is fitted to for speed before the part is written"),
    "registers": ("rhythm", "register_units", {}, ("part",), False, False, "the register a part plays in (midi low-high)"),
    "keys": ("rhythm", "key_units", {}, ("part",), False, False, "a song's key, tonic and mode"),
    "tempos": ("rhythm", "tempo_units", {}, ("part", "tempo"), False, False, "a song's tempo, to five beats a minute, by its class (the balance token's since round 54)"),
    "weights": ("rhythm", "weight_units", {}, ("part",), False, False, "a part's weight in the band (minor, half, main)"),
    "sizes": ("rhythm", "form_size_units", {}, ("part",), False, False, "how many parts a song's form has"),
    "length_habits": ("rhythm", "length_habit_units", {}, ("part",), False, False, "a song's part-length habit (short, medium, long), drawn once a song"),
    "balance": ("rhythm", "balance_units", {}, ("part",), False, False, "a song's band with each part's weight, register, sounded share, voices, level (a share of the loudest part's, in tenths) and, for a layered part, each voice beyond the line's level over the line's (in tenths, the busiest first) and, for the counter, whether it plays the tune's sample (same/other) in it, each pitched part's voices' pans (the right side's share, the line first; round 84), the song's key (key=9:minor), and the drums' kit (each piece's sample, level, struck note (a tonal piece's as a degree of the key, d9; a drum piece's the chip's rate as a note, r48 an octave under, r63t where the game tunes it), hold, strike class (round 81: its sample's hits a bar in the song, x/a/s/m/d) and echo mark (round 82: an e where the game sends the sample's channel to echo)), and the song's echo word (round 82, echo=0.20:80:0.78:sends:dry, as the echo table counts it), drawn once a song as one unit"),
    "tune_sounds": ("rhythm", "tune_sound_units", {}, ("part", "note"), False, False, "the share of its gap a tune's or counter-line's note sounds, its held notes and its detached ones apart (the values word says which a note is), the median to a tenth, drawn once a song a part on its own streams (round 98)"),
    "sounds": ("rhythm", "sound_units", {}, ("part",), False, False, "the share of its gap a part's note sounds"),
    "gap_sounds": ("rhythm", "gap_sound_units", {}, ("part", "voice", "speed", "gap"), False, False, "the share of its gap a note sounds, by the voice, the part's speed class (its fastest bar: slow, medium, fast) and the gap's length (under a beat, one to two, two to four, a bar or more)"),
    "bass_locks": ("rhythm", "bass_lock_units", {}, ("part",), False, False, "the share of the kit's accents (two pieces together) the bass strikes with, in tenths"),
    "levels": ("rhythm", "level_units", {}, ("part",), False, False, "a part's level as a share of the song's loudest part's, in tenths"),
    "top_levels": ("rhythm", "top_level_units", {}, ("part",), False, False, "a song's loudest part's level of full, drawn once a song: what the band's shares are shares of"),
    "layer_levels": ("rhythm", "layer_level_units", {}, ("part",), False, False, "a layered part's second voice's level against its line's, in tenths (the fallback for a part the balance token has no second-voice shares for)"),
    "climax": ("phrases", "climax_units", {}, ("part",), False, False, "the place among a song's tune phrases of the one holding the tune's highest note"),
    "arc": ("phrases", "arc_units", {}, ("part", "place"), False, False, "how far a tune phrase's top sits under the song's, by the phrase's place"),
    "summit": ("phrases", "summit_units", {}, ("part",), False, False, "how far the tune's highest note sits above its register's top"),
    "ranges": ("rhythm", "sample_range_units", {}, ("part", "role"), False, False, "the register a sample is played in, by the sample and the part playing it"),
    "sample_ambitus": ("rhythm", "sample_ambitus_units", {}, ("part",), False, False, "the whole range a sample is played in, lowest note to highest, by the sample: the tune's bound"),
    "kit_seconds": ("rhythm", "kit_second_units", {}, ("part", "place"), False, False, "whether a kit letter's hit takes the slot's second sample (the letter's other sample, struck eight times or more in the song) or the slot's own, by the letter and the hit's place in the beat (on the beat, an eighth, a sixteenth, a triplet, finer); the writer draws it a hit for a letter whose token carries a second, holding the letter's hits to the token's share for it (round 99)"),
    "kit_rates": ("rhythm", "kit_rate_units", {}, ("part", "piece"), False, False, "the rate a percussion kit sample is struck at, as a note (60 as recorded), by the sample and the piece: the wall a tuned slot's moved rate stays inside"),
    "part_samples": ("rhythm", "part_sample_units", {}, ("part", "speed"), False, False, "the sample a part's line plays, by the part and the speed class of its fastest bar, drawn once a song before the writing"),
    "articulation": ("rhythm", "habit_units", {}, ("part",), False, False, "the tune's articulation habit (detached, mixed, held), drawn once a song"),
    "part_textures": ("rhythm", "part_texture_units", {}, ("part", "habit", "form", "previous"), False, False, "the texture a part of the form keeps (which parts sound), by the kit's density tier (round 59; NO_TIER without drums), its place in the form and the part before's"),
    "section_levels": ("rhythm", "section_level_units", {}, ("part", "form"), False, False, "a part's level in a section over its level in the whole song, in tenths, by the part and the section's place in the form: dynamics by section"),
    "section_fills": ("rhythm", "section_fill_units", {}, ("part", "voice", "place"), False, False, "what a voice does in a section's last bar against the section's bars before (fuller, the same, thinner), by its part, whether it is the line or a voice beside it, and the section's place in the form: the flourish into the next section"),
    "section_densities": ("rhythm", "section_density_units", {}, ("part", "step"), False, False, "a part's density tier in a section against its song density (denser, the same, sparser), by the step the section's level makes: a level step rides a figure change as the game's does"),
    "part_entries": ("rhythm", "part_entry_units", {}, ("part", "habit", "form", "length"), False, False, "where inside a section a part present in it enters and leaves (so many bars after its start, so many before its end, or whole), by the part, for the drums the kit's density tier (round 59), the section's place in the form and its length class"),
    "drum_group_habits": ("rhythm", "drum_group_habit_units", {}, ("part", "classes", "habit"), False, False, "a drum group's own habit given its backbone slot's strike class (round 81: the densest of the kick, snare and toms for their limb) and the kit's habit, drawn once a song on its own stream"),
    "chord_tones": ("rhythm", "chord_tone_habit_units", {}, ("part",), False, False, "the share of a line's notes on a beat that are chord tones, for the tune and (since round 96) the counter-line, each drawn once a song and held by its writer"),
    "off_scale": ("rhythm", "off_scale_units", {}, ("part", "mode", "place"), False, False, "the share of a part's notes off the song's natural scale, by the part, the mode and the beat (strong, weak); the tune's drawn once a song and held in place of a ban"),
    "clashes": ("rhythm", "clash_units", {}, ("part", "place"), False, False, "a part's share of onsets under a sounding note of a part written before it (the bass, then the chord parts, then the tune, then the counter) that sit a semitone from it, by the beat; each writer holds its draw"),
    "voice_keeps": ("rhythm", "voice_keep_units", {}, ("sample",), False, False, "the share of a voice's strikes, where its chord part's line keeps its note, on which the voice keeps its own, by whether the voice plays the line's sample; drawn once a voice, on an own stream, for a voice its balance token gives no share (round 167)"),
    "song_answers": ("rhythm", "own_units", {}, ("song", "word", "context"), False, False, "each song's own answer to the once-a-song words (the list rhythm.OWN), by the song, the word and the word's context; not drawn: the plan looks the balance token's song up in it and draws the pooled word where that song has no answer (round 172)"),
    "chord_follows": ("rhythm", "chord_follow_units", {}, ("part",), False, False, "of a tune's or a counter-line's notes on a tone a chord has off the key or on the key's tone a semitone over it, the share on the chord's tone, and the same against the key's tone a semitone under it; drawn once a line, on an own stream, for a line its balance token gives no shares (round 171)"),
    "parallel_intervals": ("rhythm", "parallel_interval_units", {}, ("interval", "tone", "part", "previous"), False, False, "where a parallel voice's note sits against the chord at each shared onset (the chord tone it lands on, or its semitones from the line's note off the chord), by the stretch's nominal interval in scale steps, the tone class of the line's note against the chord, the part and the landing before: the writer's parallel voice lands where the game's does, on the chord, instead of the line again in the scale (round 97)"),
    "tone_tiers": ("rhythm", "tone_tier_units", {}, ("part",), False, False, "how much of a chord part's line leaves the chord over the song (rare: under a tenth of its onsets, some: under 0.3, many), drawn once a song a part on an own stream: the tier its tone figures are drawn under (round 96)"),
    "tone_figures": ("rhythm", "tone_figure_units", {}, ("part", "tier", "onsets", "line"), False, False, "a chord part's line bar as its onsets' tone classes against the chord sounding (c a tone of the chord, x a tone off it), by the part, the song's tier, the onset count and the line's own pattern: where the line leaves the chord, drawn a bar under the line's bar by the upper writer (round 96)"),
    "tone_degrees": ("rhythm", "tone_degree_units", {}, ("part", "shape", "previous"), False, False, "the degree a chord part's line plays where it leaves the chord, as semitones from the chord's root (2 a ninth, 5 a fourth, 9 a sixth), by the part, the chord's shape and the bar's previous off-chord degree; drawn an off-chord onset, which takes the degree nearest the voicing tone it replaces (round 96)"),
    "contour_sizes": ("phrases", "contour_size_units", {}, ("part", "mode", "contour"), False, False, "how far a phrase's contour goes, in semitones, by its shape"),
    "phrase_shifts": ("phrases", "phrase_shift_units", {}, ("part", "mode", "relation"), False, False, "how far a phrase sits above or below the one before, in semitones, by its relation to it"),
    "repeat_rates": ("phrases", "repeat_rate_units", {}, ("part",), False, False, "the share of the tune's moves that repeat the note, drawn once a song"),
    "tune_grain": ("rhythm", "tune_grain_units", {}, ("part", "habit"), False, False, "the tune's grain (on-beat, eighths, fine: its share of onsets off the beat), by the part and its habit's density tier, drawn once a song and held over the melody writer's new rhythms"),
    "echo": ("rhythm", "echo_units", {}, ("part",), False, False, "the song's echo as the chip had it: its volume of full, its delay in ms, its feedback, the parts that send to it and the parts that stay dry, drawn once a song on its own stream (round 70)"),
    "attacks": ("rhythm", "attack_units", {}, ("part",), False, False, "whether a part's line plays a struck sample (its strike over 6 dB above its loop body: a sound that decays) or a sustaining one, by the part; a built-in set's pool rule matches the drawn class (FFVI's tunes: sustaining in 63 of 66 songs)"),
    "vibrato": ("rhythm", "vibrato_units", {}, ("part",), False, False, "a part's vibrato on its held notes: the share carrying it in each length class (0.3-0.5 s, 0.5-1, 1-2, 2 and over; 0.35-0.5 s for the first before the held bends were read), its depth in cents, its rate in Hz and its onset in seconds, drawn once a song a part by the player's performance on its own stream (round 72)"),
    "bends": ("rhythm", "bend_units", {}, ("part",), False, False, "the tune's or the counter-line's notes bent up and held (keyed on, then moved most of a semitone or more to a pitch that holds 40 ms or more): the share of the part's notes, the usual size in semitones and the usual time into the note the bend lands, drawn once a song a part by the player's performance on its own stream, the token song's own answer first"),
}
MODULES = {"rhythm": rhythm, "phrases": phrases}
OWN_TABLE = "song_answers"            # the table of every song's own answers to the once-a-song words (rhythm.own)
DOUBLE_TIME = ("drums", "drums-KSt", "drums-h", "drums-c", "drums-o")   # the kit's bar tables, kept a second time (round 145) with a song the
                                      # reading has at half its speed counted in double time, as its balance token has been since round 131
                                      # (rhythm.token_song): Locke's snare strikes 28 times a bar at 70 beats a minute, bars the tables leave
                                      # out as rolls under the slow class; at 140 they are a march's sixteenths, fourteen to the bar, a fast
                                      # song's bars. A song written on such a song's token takes its kit's bars from these (plan.write);
                                      # every other song's from the tables as read, so its kit stands (the tables themselves counted so
                                      # moved the kit in 23 of the 68 Song Check 100 songs and, through the bass that strikes with it,
                                      # the tune in 9)
KEPT.update({name + rhythm.DOUBLE_TABLE: KEPT[name][:6] + (f"the `{name}` table with a song the reading has at half its speed counted in double time, for a song written on "
                                                           "such a song's token (round 145)",) for name in DOUBLE_TIME})


def fit(name: str, units) -> dict | None:
    """One kept table fitted on its units, as the JSON entry a pack holds;
    None where there are no units."""
    units = list(units)
    _, _, _, shape, on_floor, mixture, what = KEPT[name]
    if on_floor:                                            # a figure table: rolls the reader kept as bars are no bars to write
        units = [u for u in units if not rhythm.is_roll(u.outcome, u.values.get("meter", 4))]
    if not units:
        return None
    floor = rhythm.BarCells(units) if on_floor else None
    covers = len(rhythm.BarCells.COVERS) if on_floor else 0
    if mixture:
        model = tables.Cache.fit(units, shape, name=name, votes=VOTES, floor=floor, discount=DISCOUNT, covers=covers)
    else:
        model = tables.Table(shape, name, votes=VOTES, floor=floor, discount=DISCOUNT, covers=covers).fit(units)
    return {"what": what, "shape": list(shape), "mixture": mixture, "units": len(units),
            "songs": len({u.song for u in units}), "model": model.to_json()}


def songs_for(name: str, songs: list) -> list:
    """The songs a table is counted on (round 145): for a kit bar table kept in double time (its name ends in
    rhythm.DOUBLE_TABLE) each as its balance token counts it, in double time where the reading has it at half its speed
    (rhythm.token_song); for every other table as read."""
    return [rhythm.token_song(s) for s in songs] if name.endswith(rhythm.DOUBLE_TABLE) else songs


def build(db, game: str | None, say=lambda *a: None) -> dict:
    """The tables for one game from its readings (None: every game's songs together, the library's vocabulary):
    {"source": ..., "tables": {name: entry}}."""
    from . import lead
    counted, left = rhythm.load(db, game)
    songs = {"rhythm": counted, "phrases": phrases.load(db, game)[0]}
    if left.get(rhythm.BELOW_RANGE):                        # said: a game's song the vocabulary is counted without
        say(f"  {left[rhythm.BELOW_RANGE]} songs left out: a part read {rhythm.BELOW_RANGE}")
    heard = lead.passed(db, game)                           # the tune's voice by ear (round 64): a game read again loses it, and its tables count the label
    from . import store
    out = {"source": {"game": game or "library", "songs": len(songs["rhythm"]), "version": VERSION,
                      "votes": VOTES, "discount": DISCOUNT, "lead": heard,
                      "reader": store.VERSION},             # the reader whose readings were counted: `version` is the tables' layout
           "tables": {}}
    say(f"  the lead pass: {heard['heard']} songs heard voice by voice, {heard['relabelled']} with the tune moved" if heard["heard"]
        else "  the lead pass has not run on these readings: every tune is the reader's label (python -m bitcomposer.translate.lead)")
    for name, (module, builder, kwargs, *_) in KEPT.items():
        units = getattr(MODULES[module], builder)(songs_for(name, songs[module]), **kwargs)   # the kit's bars in double time (round 145)
        if name == OWN_TABLE:                               # every song's own answers (round 172): the words counted on the phrases' songs too (round 173)
            units = list(units) + rhythm.own_units(songs["phrases"], "phrases", phrases)
        entry = fit(name, units)
        if entry is None:
            say(f"  {name}: no units, left out")
            continue
        base = out["tables"].get(name[:-len(rhythm.DOUBLE_TABLE)]) if name.endswith(rhythm.DOUBLE_TABLE) else None
        if base is not None and base["model"] == entry["model"]:   # no half-speed song strikes the group: the table as read is the table
            say(f"  {name}: as the table as read, left out")
            continue
        out["tables"][name] = entry
        say(f"  {name}: {entry['units']} units of {entry['songs']} songs")
    return out


def read(d: dict) -> dict:
    """The tables back as models: {name: Table or Cache}."""
    out = {}
    for name, entry in d.get("tables", {}).items():
        model = tables.Cache if entry.get("mixture") else tables.Table
        out[name] = model.from_json(entry["model"], name)
    return out


def into(db, game: str, pack_path, say=lambda *a: None) -> dict:
    """A game's tables counted with its pack's samples' loudness and written into the pack file as its second format
    (what the player's import does after the pack is made, and `--into` from the command line); the tables."""
    from ..packs import packfile
    path = Path(pack_path)
    rhythm.set_loudness(rhythm.load_loudness(path.parent))     # a level is counted as loudness (round 56)
    say(f"{path}: {len(rhythm.SAMPLE_LOUDNESS)} samples' loudness read")
    data = build(db, game, say=say)
    pack = json.loads(path.read_text(encoding="utf-8"))
    pack[packfile.KEY] = packfile.TABLED
    pack[packfile.TABLES] = data
    packfile.parse(pack, path.parent, source=path.name)         # it must still check before it is written
    path.write_text(json.dumps(pack, indent=1) + "\n", encoding="utf-8")
    say(f"{path}: format {packfile.TABLED}, {len(data['tables'])} tables")
    return data


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="write a game's tables for a pack's second format")
    ap.add_argument("--db", help="the readings database (default: the product's)")
    ap.add_argument("--game", required=True, help="the game's name in the readings")
    ap.add_argument("--out", help="write the tables alone to this JSON file")
    ap.add_argument("--into", help="add the tables to this pack file and mark it format 2")
    args = ap.parse_args(argv)
    from . import store
    db = store.connect(args.db)
    say = lambda line: print(line, file=sys.stderr)   # noqa: E731
    print(f"{args.game}: counting the kept tables", file=sys.stderr)
    if args.into:
        data = into(db, args.game, args.into, say=say)
    else:
        data = build(db, args.game, say=say)
    text = json.dumps(data, separators=(",", ":")) + "\n"
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"{args.out}: {len(data['tables'])} tables, {len(text) / 1e6:.1f} MB", file=sys.stderr)
    if not args.out and not args.into:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
