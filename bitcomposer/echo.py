"""The echo's settings tables: the names a sound set's echo habits are written in (`packs/packfile.py` checks a
pack file's against them) and what each stands for, which the writer reads where a vocabulary has no echo word
(`translate/whole/render.py`, `echo_of`). The bus that turned them into taps and darker sample variants is
Classic's and lives with it, `bitcomposer/classic/echo.py`."""


# Per-song echo settings. Delay in rows is picked
# for the tempo so the repeat stays a musical fraction in a 180-450 ms band:
# fast songs favour the dotted eighth and quarter, slow songs the eighth.
# "slap" is the Mega Man X echo: 48 ms, under a row, written as a tick delay
# (SDx) on the copy's note row instead of a pan, so it takes the channel's pan.
# "row" is one row (100-150 ms at 100-150 BPM): the Secret of Mana echo sits
# at 96 and 176 ms, between the slap and the eighth; only packs draw it.
ECHO_DELAYS = {"eighth": 2, "dotted": 3, "quarter": 4, "slap": 0.5, "row": 1}
ECHO_WET_WEIGHTS = {"light": 1, "normal": 2, "wet": 1}
# How the repeats sit in the stereo field. "bounce" alternates sides per tap,
# an effect the ear files as an effect. "centre" puts every repeat under its
# source, on the source's own side: the hardware's echo came back on both
# sides at once, behind the voice, and reads as a room. An earlier "spread"
# mode put every repeat hard on the far side of the part, and a copy arriving
# a quarter second late from another direction is heard as a second player
# coming in late (Sunlit Expanse, Veiled Meridian), so it is gone. Pans are
# IT Xxx values (0-255); the sources sit at melody 128, harmony 80/128/176,
# arp 160 (DEFAULT_CHANNEL_PANS, 0-64, times 4).
ECHO_STEREO_WEIGHTS = {"bounce": 3, "centre": 2}
# --echo-wet scales every send; "random" is "normal" until the per-song
# wetness pass (stage three) draws it.
ECHO_WETNESS = {"light": 0.6, "normal": 1.0, "wet": 1.5, "random": 1.0}
