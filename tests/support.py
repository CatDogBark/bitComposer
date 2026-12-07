"""Shared setup for the test modules: the repo on sys.path and the modules several files use. Classic's own tests
have their own (classic_support.py)."""
import itertools
import os
import random
import struct
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

if "BITCOMPOSER_CACHE_DIR" not in os.environ:                 # the tests keep what bitComposer caches in a folder of their own, never the user's:
    import atexit                                           # one for the run (tools/run_tests.py names it for every test's process), or one
    import shutil                                           # for this process and the processes it starts
    os.environ["BITCOMPOSER_CACHE_DIR"] = tempfile.mkdtemp(prefix="bitcomposer-test-cache-")
    atexit.register(shutil.rmtree, os.environ["BITCOMPOSER_CACHE_DIR"], ignore_errors=True)

from bitcomposer import it_format, names, pattern, samples  # noqa: E402,F401


def first_seed(holds, start: int, tries: int = 400) -> int:
    """The first seed from `start` on for which `holds(seed)` is true. A test that needs a song with some fact (a kit,
    an echo, one song's token) asks for it here in place of naming a seed that happened to have it: when the shipped
    vocabulary is counted again and the draws move, the seed moves by itself, and the test fails, saying so, only when
    none of `tries` seeds in a row has the fact."""
    for seed in range(start, start + tries):
        if holds(seed):
            return seed
    raise AssertionError(f"no seed from {start} to {start + tries - 1} has what the test needs")


def written_where(holds, start: int, tries: int = 60, **options) -> tuple:
    """(the seed, the song) of the first written song from seed `start` on for which `holds(song)` is true, each song as
    `written.compose_written(seed=seed, **options)` gives it (first_seed). Where `start` has the fact, as it has
    while the vocabulary stands, this writes the one song the test would write anyway."""
    from bitcomposer import written
    made = {}

    def has(seed):
        made.clear()
        made[seed] = written.compose_written(seed=seed, **options)
        return holds(made[seed])
    seed = first_seed(has, start, tries)
    return seed, made[seed]
