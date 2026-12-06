"""Palettes, and a voice made into the sample a module carries. The per-song instrument draw (with the contrast
rule) is Classic's and lives with it, `bitcomposer/classic/instruments.py`."""
from . import samples as smp
from .it_format import ITSample


# Per-style instrument pools. "chip" is the original waveform palette — square
# and triangle leads over synthesized drums, which is really a NES/Game Boy
# sound. "snes" is the sampled palette: strings, brass, choir, plucks and a
# gated drum kit, the way the SPC700 actually worked. "genesis" is FM.
PALETTES = {
    # Chip roles follow the hardware: pulse leads, triangle or thin pulse
    # underneath, decaying pulse blips for the arp at a different duty from
    # the lead (Classic's instrument draw enforces it), triangle or square bass.
    "chip": {
        "lead": ["square_lead", "pulse_lead", "pwm_lead", "filtered_lead"],
        "harmony": ["triangle_lead", "pulse12_lead", "filtered_lead"],
        "arp": ["pulse_pluck", "square_pluck", "pulse12_pluck", "tri_pluck"],
        "bass_heavy": ["triangle_bass", "sine_bass", "square_bass", "saw_bass", "filtered_bass"],
        "bass_medium": ["square_bass", "triangle_bass", "filtered_bass"],
        "bass_light": ["pluck_bass", "thin_bass", "bright_bass"],
        "alt_lead": ["square_lead", "pulse_lead", "triangle_lead", "pwm_lead", "filtered_lead"],
        "drums": None,  # chosen below: classic or layered kit
    },
    "snes": {
        "lead": ["snes_flute", "snes_brass", "snes_synth_lead", "snes_epiano",
                 "snes_strings", "snes_bell", "snes_choir"],
        "harmony": ["snes_strings", "snes_choir", "snes_organ", "snes_epiano", "snes_brass"],
        "arp": ["snes_pizz", "snes_harp", "snes_marimba", "snes_bell", "snes_epiano"],
        "bass_heavy": ["snes_pluck_bass", "snes_synth_bass", "snes_slap_bass"],
        "bass_medium": ["snes_pluck_bass", "snes_slap_bass", "snes_synth_bass"],
        "bass_light": ["snes_slap_bass", "snes_pizz", "snes_marimba"],
        "alt_lead": ["snes_flute", "snes_brass", "snes_synth_lead", "snes_epiano",
                     "snes_bell", "snes_strings"],
        "drums": {"kick": "snes_kick", "snare": "snes_snare", "hihat": "snes_hat",
                  "tom": "snes_tom", "crash": "snes_crash", "open_hihat": "snes_open_hat",
                  "rim": "snes_rim"},
    },
    # Genesis roles: feedback-FM leads and brass, FM pad or organ underneath
    # with the PSG square as an occasional thin voice, FM blips for arps,
    # slap/sub FM basses, and 8-bit DAC drums. See samples.py.
    "genesis": {
        "lead": ["gen_lead", "gen_saw_lead", "gen_brass", "gen_bell"],
        "harmony": ["gen_pad", "gen_pad", "gen_pad", "fm_organ", "psg_square"],
        "arp": ["gen_pluck", "gen_pluck", "gen_pluck", "gen_bell", "gen_bell", "psg_square"],
        "bass_heavy": ["gen_slap_bass", "gen_slap_bass", "gen_sub_bass", "fm_bass"],
        "bass_medium": ["gen_slap_bass", "gen_sub_bass", "fm_bass"],
        "bass_light": ["gen_pluck_bass", "gen_pluck_bass", "gen_sub_bass"],
        "alt_lead": ["gen_lead", "gen_saw_lead", "gen_brass", "gen_bell"],
        "drums": {"kick": "gen_kick", "snare": "gen_snare", "hihat": "gen_hat",
                  "tom": "gen_tom", "crash": "gen_crash", "open_hihat": "gen_open_hat",
                  "rim": "gen_rim"},
    },
}


def _make_sample(name: str, strike_rule: bool = False) -> ITSample:
    return _sample_from_inst(name, smp.generate_instrument(name, strike_rule=strike_rule))


def _sample_from_inst(name: str, inst: dict) -> ITSample:
    s = ITSample(
        name=name.replace("_", " ").title(),
        filename=name[:12],
        data=inst["data"],
        length=inst["length"],
        loop=inst["loop"],
        loop_start=inst["loop_start"],
        loop_end=inst["loop_end"],
        sus_loop=inst.get("sus_loop", False),
        sus_loop_start=inst["loop_start"],
        sus_loop_end=inst["loop_end"],
        default_volume=inst["volume"],
        c5_speed=inst["rate"],
    )
    s.source_rate = inst.get("source_rate") or inst["rate"]   # the recording's own rate and frames (a kit piece's C5Speed is twice its WAV's;
    s.source_frames = inst.get("source_frames") or inst["length"]   # a release tail follows a pack voice's loop): the writer reads a sample's
    return s                                                 # strike over the recording's first 150 ms by them, as the readings do
