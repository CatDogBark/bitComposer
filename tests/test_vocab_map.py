"""The vocabulary's map tool (tools/vocab_map.py): its reading of the writer's source against what a written song
really reads, and its check of the vocabulary page."""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

try:
    from . import support  # noqa: F401  the repo on sys.path, and a cache folder of the tests' own
except ImportError:          # discover -s tests imports the modules top-level
    import support  # noqa: F401

TOOL = os.path.join(support.ROOT, "tools", "vocab_map.py")
PAGE = os.path.join(support.ROOT, "docs", "idiom", "VOCABULARY.md")


def tool():
    spec = importlib.util.spec_from_file_location("vocab_map", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DrawSites(unittest.TestCase):
    @unittest.skipIf(sys.version_info < (3, 11), "a frame's function is named whole (co_qualname) from Python 3.11 on")
    def test_every_table_a_written_song_reads_is_on_the_map(self):
        """The map says where each table is read from the writer's source alone. Songs are written here with every read
        off the models noted (the table, the file, the function the read is made in or, for a function that takes a
        table's name, the one that called it): each must be a site the tool found. A read it cannot follow would leave
        the map and the page's trailers saying less than the code does, and nothing else would tell."""
        vm = tool()
        static = vm.draw_sites()
        takers = set(vm.draw_sites.takers)
        from bitcomposer import vocabularies, written
        from bitcomposer.performance import Performance
        kept, package = set(vm.packtables.KEPT), os.path.join(support.ROOT, "bitcomposer")
        seen = set()

        class Spy(dict):
            def note(self, key):
                if isinstance(key, str) and key in kept:
                    f = sys._getframe(2)
                    while f is not None:
                        name = f.f_code.co_qualname
                        top = name.split(".")[0] if "<locals>" in name else name.split(".")[-1]
                        if top not in takers and not top.startswith("<") and f.f_code.co_filename.startswith(package):
                            seen.add((key, os.path.relpath(f.f_code.co_filename, os.path.join(package, "translate")).replace(os.sep, "/"), top))
                            return
                        f = f.f_back

            def __getitem__(self, k):
                self.note(k)
                return dict.__getitem__(self, k)

            def get(self, k, d=None):
                self.note(k)
                return dict.get(self, k, d)

            def __contains__(self, k):
                self.note(k)
                return dict.__contains__(self, k)

        models = Spy(vocabularies.load(vocabularies.DEFAULT))
        with unittest.mock.patch.object(vocabularies, "load", lambda name: models):
            for seed in (1, 2, 3):
                written.compose_written(seed=seed)
            written.compose_written(seed=4, pack="ffvi", performance=Performance.none())
        on_map = {(table, f, fn) for table, sites in static.items() for f, fn in sites}
        self.assertGreater(len({t for t, _, _ in seen}), 60)             # the songs read most of the vocabulary: the trace is not empty
        self.assertEqual(sorted(seen - on_map), [])

    def test_a_quoted_word_that_is_no_read_is_no_site(self):
        """A table's name as a role's text, another dict's key or a context's value is not a read: `form` is a context's
        value in plan_loop, `echo` a key of the plan's extras in _plan_once, `bass` a default name in the writer's fit."""
        sites = tool().draw_sites()
        functions = lambda table: {fn for _, fn in sites.get(table, ())}   # noqa: E731
        self.assertNotIn("plan_loop", functions("form"))
        self.assertNotIn("_plan_once", functions("echo"))
        self.assertNotIn("fit", functions("bass"))
        self.assertIn("vibrato_words", functions("vibrato"))               # read in the performance, outside the writer's packages
        self.assertIn("answer", functions("song_answers"))                 # read under a constant's name
        self.assertIn("drums", functions("drums-h"))                       # named by its letters where it is read, and handed to the drum writer


class Check(unittest.TestCase):
    def run_tool(self, *args):
        return subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True, cwd=support.ROOT)

    def test_the_page_and_the_map_are_the_codes(self):
        self.assertEqual(self.run_tool("--check", PAGE).returncode, 0)
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "map.md")
            self.assertEqual(self.run_tool("--out", out).returncode, 0)
            with open(out, encoding="utf-8") as made, open(os.path.join(support.ROOT, "docs", "idiom", "vocabulary-map.md"), encoding="utf-8") as kept:
                self.assertEqual(made.read(), kept.read())

    def test_a_trailer_that_is_not_the_codes_line_fails_the_check_and_is_written_again(self):
        with open(PAGE, encoding="utf-8") as fh:
            page = fh.read()
        self.assertIn("drawn in plan_form.*", page)
        with tempfile.TemporaryDirectory() as d:
            stale = os.path.join(d, "VOCABULARY.md")
            with open(stale, "w", encoding="utf-8") as fh:
                fh.write(page.replace("drawn in plan_form.*", "drawn in another_function.*", 1))
            for more in ((), ("--out", os.path.join(d, "map.md"))):          # with a map asked for too, where the check's answer was once lost
                done = self.run_tool("--check", stale, *more)
                self.assertEqual(done.returncode, 1, more)
                self.assertIn("trailers that are not the code's line", done.stdout)
            self.assertEqual(self.run_tool("--trailers", stale).returncode, 0)
            with open(stale, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), page)                             # written again as the code has it
            missing = os.path.join(d, "missing.md")
            with open(missing, "w", encoding="utf-8") as fh:
                fh.write(page.replace("- **widths**", "- **widths_gone**", 1))
            done = self.run_tool("--check", missing, "--out", os.path.join(d, "map.md"))
            self.assertEqual(done.returncode, 1)
            self.assertIn("tables with no VOCABULARY entry: widths", done.stdout)


if __name__ == "__main__":
    unittest.main()
