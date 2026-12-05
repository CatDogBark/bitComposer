"""tools/run_tests.py, the parallel runner, on folders of tiny test modules made here: what it reports and the code it
exits with when every test passes, one fails, a module does not import or skips itself, a test's process dies, a test
runs past its time, nothing matches, and when the run is stopped."""
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

RUNNER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "run_tests.py")

PASSES = """
import unittest
class Passes(unittest.TestCase):
    def test_one(self):
        pass
    def test_two(self):
        pass
"""
FAILS = """
import unittest
class Fails(unittest.TestCase):
    def test_wrong(self):
        self.assertEqual(1, 2)
"""
BROKEN = """
import no_such_module_anywhere
"""
SKIPS = """
import unittest
raise unittest.SkipTest("not on this machine")
"""
DIES = """
import os, signal, unittest
class Dies(unittest.TestCase):
    def test_segfaults(self):
        os.kill(os.getpid(), signal.SIGSEGV)
"""
SLOW = """
import time, unittest
class Slow(unittest.TestCase):
    def test_sleeps(self):
        time.sleep(60)
"""
STOPPED = """
import os, time, unittest
class Waits(unittest.TestCase):
    def test_waits(self):
        with open(os.environ["RUN_TESTS_MARK"], "w") as fh:
            fh.write(f"{os.getpid()} {os.environ['BITCOMPOSER_CACHE_DIR']}")
        time.sleep(60)
"""


def folder(modules: dict) -> str:
    d = tempfile.mkdtemp(prefix="run-tests-")
    for name, text in modules.items():
        with open(os.path.join(d, name + ".py"), "w", encoding="utf-8") as fh:
            fh.write(text)
    return d


class RunTests(unittest.TestCase):
    def run_on(self, modules: dict, *args) -> tuple:
        """The runner on a folder of `modules` ({name: source}): (exit code, what it printed, seconds)."""
        d = folder(modules)
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        start = time.time()
        r = subprocess.run([sys.executable, RUNNER, "--tests", d, "--workers", "4", *args], capture_output=True, text=True,
                           timeout=60, env={k: v for k, v in os.environ.items() if k != "BITCOMPOSER_CACHE_DIR"})
        return r.returncode, r.stdout + r.stderr, time.time() - start

    def test_every_test_passing(self):
        code, out, _ = self.run_on({"test_passes": PASSES})
        self.assertEqual(code, 0, out)
        self.assertIn("Ran 2 tests", out)
        self.assertEqual(out.strip().splitlines()[-1], "OK")

    def test_one_failing(self):
        code, out, _ = self.run_on({"test_passes": PASSES, "test_fails": FAILS})
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL: test_fails.Fails.test_wrong", out)
        self.assertIn("AssertionError: 1 != 2", out)
        self.assertIn("Ran 3 tests", out)
        self.assertEqual(out.strip().splitlines()[-1], "FAILED (1 failed)")

    def test_a_module_that_does_not_import(self):
        code, out, _ = self.run_on({"test_passes": PASSES, "test_broken": BROKEN})
        self.assertEqual(code, 1, out)
        self.assertIn("IMPORT ERROR: test_broken", out)
        self.assertIn("no_such_module_anywhere", out)                    # with the error itself
        self.assertEqual(out.strip().splitlines()[-1], "FAILED (0 failed, 1 modules did not import)")

    def test_a_module_that_skips_itself_at_import(self):
        code, out, _ = self.run_on({"test_passes": PASSES, "test_skips": SKIPS})
        self.assertEqual(code, 0, out)
        self.assertIn("SKIP: test_skips: not on this machine", out)
        self.assertNotIn("ERROR", out)
        self.assertIn("Ran 3 tests", out)                                # the module counts as one skipped test
        self.assertEqual(out.strip().splitlines()[-1], "OK (skipped=1)")
        code, out, _ = self.run_on({"test_skips": SKIPS}, "test_skips")    # a prefix that matches only it is not a prefix that matches nothing
        self.assertEqual(code, 0, out)

    @unittest.skipUnless(os.name == "posix", "the test kills its own process with a POSIX signal")
    def test_a_test_whose_process_dies(self):
        code, out, _ = self.run_on({"test_passes": PASSES, "test_dies": DIES})
        self.assertEqual(code, 1, out)
        self.assertIn("CRASH: test_dies.Dies.test_segfaults", out)
        self.assertIn("SIGSEGV", out)
        self.assertIn("test_dies.py", out)                               # where it was, as faulthandler printed it
        self.assertIn("Ran 3 tests", out)                                # and the run went on to the end
        self.assertEqual(out.strip().splitlines()[-1], "FAILED (0 failed, 1 crashed)")

    def test_a_test_past_its_time(self):
        code, out, took = self.run_on({"test_passes": PASSES, "test_slow": SLOW}, "--timeout", "1")
        self.assertEqual(code, 1, out)
        self.assertIn("TIMEOUT: test_slow.Slow.test_sleeps", out)
        self.assertLess(took, 20)                                         # stopped, not waited for
        if os.name == "posix":
            self.assertIn("test_slow.py", out)                           # where it was stuck
        self.assertIn("Ran 3 tests", out)
        self.assertEqual(out.strip().splitlines()[-1], "FAILED (0 failed, 1 timed out)")

    def test_a_prefix_that_matches_nothing(self):
        code, out, _ = self.run_on({"test_passes": PASSES}, "test_pases")
        self.assertEqual(code, 5, out)
        self.assertIn("No test matched", out)
        self.assertNotIn("OK", out)
        code, out, _ = self.run_on({})
        self.assertEqual(code, 5, out)

    @unittest.skipUnless(os.name == "posix", "stopped with POSIX signals")
    def test_a_stopped_run_stops_its_tests_and_leaves_no_folder(self):
        for sig, expected in ((signal.SIGINT, 130), (signal.SIGTERM, 143)):
            d = folder({"test_waits": STOPPED})
            self.addCleanup(shutil.rmtree, d, ignore_errors=True)
            mark = os.path.join(d, "mark")
            env = {k: v for k, v in os.environ.items() if k != "BITCOMPOSER_CACHE_DIR"}
            env["RUN_TESTS_MARK"] = mark
            # Ctrl-C as a terminal sends it, whatever this process was started with (a shell's background job ignores SIGINT)
            boot = ("import runpy, signal, sys; signal.signal(signal.SIGINT, signal.default_int_handler); "
                    f"sys.argv = [{RUNNER!r}, '--tests', {d!r}]; runpy.run_path({RUNNER!r}, run_name='__main__')")
            proc = subprocess.Popen([sys.executable, "-c", boot], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            deadline = time.time() + 20
            while not os.path.exists(mark) and time.time() < deadline and proc.poll() is None:
                time.sleep(0.05)
            if not os.path.exists(mark):
                proc.kill()
                self.fail(f"the test never started: {proc.communicate()[0]}")
            time.sleep(0.1)                                               # the mark written whole
            with open(mark, encoding="utf-8") as fh:
                pid, cache = fh.read().split(" ", 1)
            self.assertTrue(os.path.isdir(cache))
            proc.send_signal(sig)
            out = proc.communicate(timeout=20)[0]
            self.assertEqual(proc.returncode, expected, out)
            self.assertFalse(os.path.exists(cache), "the run's cache folder is left behind")
            deadline = time.time() + 5
            while time.time() < deadline:
                try:
                    os.kill(int(pid), 0)
                except ProcessLookupError:
                    break
                time.sleep(0.05)
            else:
                self.fail("the test still runs after its run was stopped")


if __name__ == "__main__":
    unittest.main()
