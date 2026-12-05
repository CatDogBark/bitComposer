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
