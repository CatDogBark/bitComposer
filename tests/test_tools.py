"""The tools in tools/: each runs from a plain checkout, and the copy check writes its songs as the product does."""
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import types
import unittest
import unittest.mock
from contextlib import redirect_stdout

try:
    from . import support  # noqa: F401  the repo on sys.path, and a cache folder of the tests' own
except ImportError:          # discover -s tests imports the modules top-level
    import support  # noqa: F401
ROOT = support.ROOT


class FromACheckoutTests(unittest.TestCase):
    def test_each_tool_finds_the_checkout_it_is_in(self):
        """A tool puts its checkout first on the path, as tools/whole.py does: run from elsewhere, with no site-packages
        (-S) and no PYTHONPATH (-E), these four had found no bitcomposer, and where the package was installed they had
        silently taken the installed release instead of the code beside them."""
        with tempfile.TemporaryDirectory() as elsewhere:
            for tool in ("known_answers", "substitute", "table_parts", "table_bass", "copycheck", "whole", "vocab_map"):
                out = subprocess.run([sys.executable, "-E", "-S", os.path.join(ROOT, "tools", f"{tool}.py"), "--help"],
                                     capture_output=True, text=True, cwd=elsewhere)
                self.assertEqual(out.returncode, 0, f"{tool}: {out.stderr}")
                self.assertIn("usage:", out.stdout, tool)


class CopyCheckTests(unittest.TestCase):
    def test_its_songs_are_written_as_the_product_writes_them(self):
        """Unless asked otherwise, tools/copycheck.py hands the product's own switches on (None: the player's
        performance, the theme carried and the band returning with it), as its docstring says: two store_true flags had
        handed False for both, and the release check probed songs the product does not write."""
        spec = importlib.util.spec_from_file_location("copycheck", os.path.join(ROOT, "tools", "copycheck.py"))
        copycheck = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(copycheck)
        asked = []

        def compose(vocabulary, pack, seed, carry_theme=None, band_returns=None):
            asked.append((carry_theme, band_returns))
            return {"written": {}, "plan": None, "title": f"Song {seed}"}
        with tempfile.NamedTemporaryFile(suffix=".json") as reference, \
                unittest.mock.patch.object(copycheck, "compose_written", compose), \
                unittest.mock.patch.object(copycheck.reference, "load", lambda path: []), \
                unittest.mock.patch.object(copycheck.reference, "Index", lambda rows: types.SimpleNamespace(rows=rows)), \
                redirect_stdout(io.StringIO()):
            for flags, switches in (([], (None, None)), (["--carry-theme", "--band-returns"], (True, True)),
                                    (["--no-carry-theme", "--no-band-returns"], (False, False)), (["--no-band-returns"], (None, False))):
                self.assertEqual(copycheck.main(["--seeds", "1", "--reference", reference.name] + flags), 0, flags)
                self.assertEqual(asked.pop(), switches, flags)
        from bitcomposer.performance import Performance
        p = Performance.player().asking(None, None)                     # what None asks for: the product's own
        self.assertEqual((p.themed, p.band_returns), (True, True))


if __name__ == "__main__":
    unittest.main()
