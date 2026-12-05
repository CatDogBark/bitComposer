#!/usr/bin/env python3
"""
Runs the test suite in parallel: every test in a fresh process of its own,
as many at once as the machine has threads.

The suite run one test at a time takes a few minutes, nearly all of it a
handful of long tests (a song composed, a player started) waiting on one
core. Spread over a 16-thread machine it takes as long as its longest test.
A process per test keeps tests from sharing anything (Qt allows one
application a process; some tests set the environment), at the cost of a
second or so of start-up each.

Usage:
    python3 tools/run_tests.py                 # the whole suite, a worker per thread
    python3 tools/run_tests.py --workers 4     # fewer (a laptop that throttles when hot)
    python3 tools/run_tests.py test_spc        # the test modules whose names start so
    python3 tools/run_tests.py --timeout 120   # a test still running after 120 s is stopped (default 600)

Prints what `unittest` prints for a failure or an error, what a test's
process wrote when it crashed or ran past its time, each skipped test and
why, then a line like `Ran 130 tests in 14.2 s` and OK or FAILED. A test
module that skips itself at import counts as one skipped test.
Runs Qt offscreen unless QT_QPA_PLATFORM is set.

Exit codes:
    0    every test passed or skipped
    1    a test failed, raised an error, crashed its process or ran past its
         time, or a test module did not import
    2    the arguments were wrong
    5    no test matched (unittest's own code for a run of no tests)
    130  stopped by Ctrl-C (143 on SIGTERM); the running tests are stopped too
"""
import argparse
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS = os.path.join(ROOT, "tests")
sys.path.insert(0, ROOT)          # run as a script, sys.path[0] is tools/: the test modules that do not import support need the package found
TIMEOUT = 600.0                   # seconds: generous (the longest test takes well under a minute, and the tests give their own child processes 600)
TAIL = 40                         # lines of a crashed or stopped process's output shown


def _tests(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from _tests(t)
        else:
            yield t


def discover(prefix: str = "", tests: str = TESTS) -> tuple[list[str], list[tuple[str, str]], list[tuple[str, str]]]:
    """Every test's id; the modules that failed to import, each with its error; and the modules that skipped
    themselves at import, each with its reason. unittest stands a test in for each of those modules
    (_FailedTest, ModuleSkipped) whose id names no test a process could load, so they are read here, not run."""
    sys.path.insert(0, tests)
    suite = unittest.TestLoader().discover(tests, pattern=f"{prefix}*.py" if prefix else "test*.py")
    ids, broken, skipped = [], [], []
    for t in _tests(suite):
        name = t.id()
        if name.startswith(("unittest.loader._FailedTest.", "unittest.loader.ModuleSkipped.")):
            result = unittest.TestResult()
            t.run(result)                                       # raises what the import raised, or the module's SkipTest
            if result.skipped:
                skipped.append((name.rsplit(".", 1)[1], result.skipped[0][1]))
            else:
                broken.append((name.rsplit(".", 1)[1], "\n".join(text for _, text in result.errors + result.failures)))
        else:
            ids.append(name)
    return ids, broken, skipped


def run_here(test_id: str, result_path: str, tests: str = TESTS) -> int:
    """One test, in this (fresh) process; its (outcome, report, seconds) written to `result_path` as JSON."""
    import faulthandler
    faulthandler.enable()                                       # a crash (a segfault in Qt) prints where it happened first
    if hasattr(signal, "SIGUSR1"):
        faulthandler.register(signal.SIGUSR1, all_threads=True)   # and a test past its time, where it is stuck
    sys.path[:0] = [tests, ROOT]
    os.chdir(ROOT)
    start = time.time()
    stream = io.StringIO()
    result = unittest.TextTestRunner(stream=stream, verbosity=0).run(unittest.TestLoader().loadTestsFromName(test_id))
    if result.errors or result.failures:
        outcome = "error" if result.errors else "fail"
        report = "\n".join(text for _, text in result.errors + result.failures)
    elif result.unexpectedSuccesses:
        outcome, report = "fail", "an expected failure passed"
    elif result.skipped:
        outcome, report = "skip", result.skipped[0][1]
    else:
        outcome, report = "ok", ""
    with open(result_path, "w", encoding="utf-8") as fh:
        json.dump([outcome, report, time.time() - start], fh)
    return 0


def _tail(path: str) -> str:
    """What a crashed or stopped process wrote, TAIL lines of it: from where faulthandler's report starts if there is
    one (it prints the newest call first, so the place it happened is at its head, and a deep stack's tail is all
    unittest's own frames), else its last lines."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        lines = fh.read().rstrip().splitlines()
    start = next((i for i, line in enumerate(lines) if line.startswith(("Fatal Python error", "Current thread 0x", "Thread 0x"))), None)
    if start is not None:
        return "\n".join((["..."] if start else []) + lines[start:start + TAIL] + (["..."] if len(lines) > start + TAIL else []))
    return "\n".join((["..."] if len(lines) > TAIL else []) + lines[-TAIL:])


def _died(code: int) -> str:
    if code < 0:
        try:
            return f"killed by {signal.Signals(-code).name}"
        except ValueError:
            return f"killed by signal {-code}"
    return f"exit code {code}"


class Runner:
    """Starts each test as a process of its own and keeps the ones running, so that a stop (Ctrl-C) or a test past
    its time stops them and whatever they started."""

    def __init__(self, tests: str, timeout: float, scratch: str):
        self.tests, self.timeout, self.scratch = tests, timeout, scratch
        self.lock = threading.Lock()
        self.running = set()
        self.stopping = False

    def _stop(self, proc, ask_where=False):
        if ask_where and hasattr(signal, "SIGUSR1") and proc.poll() is None:
            try:
                os.kill(proc.pid, signal.SIGUSR1)               # faulthandler prints every thread's stack
                proc.wait(0.5)
            except (OSError, subprocess.TimeoutExpired):
                pass
        try:
            if os.name == "posix":
                os.killpg(proc.pid, signal.SIGKILL)             # its own session: the test and any process it started
            else:
                proc.kill()
        except OSError:
            pass

    def stop_all(self):
        with self.lock:
            self.stopping = True
            running = list(self.running)
        for proc in running:
            self._stop(proc)

    def run(self, n: int, test_id: str):
        """(id, outcome, report, seconds), or None when the run was stopped before this test started."""
        log, result = os.path.join(self.scratch, f"{n}.log"), os.path.join(self.scratch, f"{n}.json")
        start = time.time()
        with open(log, "wb") as out:
            with self.lock:
                if self.stopping:
                    return None
                # a session of its own (POSIX), so a test past its time is stopped with everything it started; the
                # terminal's Ctrl-C then reaches only this runner, which stops them (stop_all)
                proc = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--run-here", test_id, "--result", result,
                                         "--tests", self.tests], cwd=ROOT, stdin=subprocess.DEVNULL, stdout=out,
                                        stderr=subprocess.STDOUT, start_new_session=(os.name == "posix"))
                self.running.add(proc)
            try:
                proc.wait(self.timeout)
                late = False
            except subprocess.TimeoutExpired:
                late = True
                self._stop(proc, ask_where=True)
                proc.wait()
            finally:
                with self.lock:
                    self.running.discard(proc)
        took = time.time() - start
        if late:
            return test_id, "timeout", f"still running after {self.timeout:g} s, so stopped; what it wrote:\n{_tail(log)}", took
        if not os.path.exists(result):
            return test_id, "crash", f"its process ended ({_died(proc.returncode)}) before the test did; what it wrote:\n{_tail(log)}", took
        with open(result, encoding="utf-8") as fh:
            outcome, report, seconds = json.load(fh)
        if proc.returncode != 0:                                # the test finished, then its process died on the way out
            return test_id, "crash", f"the test ended {outcome}, then its process died ({_died(proc.returncode)}); what it wrote:\n{_tail(log)}", took
        return test_id, outcome, report, seconds


def run_all(args, scratch: str) -> int:
    ids, broken, module_skips = discover(args.prefix, args.tests)
    for name, error in broken:
        print(f"IMPORT ERROR: {name}\n{error}", flush=True)
    if not (ids or broken or module_skips):
        where = f"no test module in {args.tests} starts with {args.prefix!r}" if args.prefix else f"no test module in {args.tests}"
        print(f"No test matched: {where}", file=sys.stderr)
        return 5
    runner = Runner(args.tests, args.timeout, scratch)
    start = time.time()
    results = []
    pool = ThreadPoolExecutor(args.workers)
    try:
        for future in as_completed([pool.submit(runner.run, n, i) for n, i in enumerate(ids)]):
            r = future.result()
            if r is None:
                continue
            results.append(r)
            if r[1] in ("fail", "error", "crash", "timeout"):
                print(f"{r[1].upper()}: {r[0]}\n{r[2]}", flush=True)
    finally:
        runner.stop_all()                                       # nothing more starts; on a stop, what runs is stopped
        pool.shutdown(wait=True, cancel_futures=True)
    took = time.time() - start
    skips = sorted(module_skips + [(r[0], r[2]) for r in results if r[1] == "skip"])
    for name, why in skips:
        print(f"SKIP: {name}: {why}")
    if args.slowest and results:
        print("Slowest: " + ", ".join(f"{r[0].split('.', 1)[1]} {r[3]:.1f} s"
                                     for r in sorted(results, key=lambda r: -r[3])[:args.slowest]))
    print(f"Ran {len(results) + len(module_skips)} tests in {took:.1f} s with {args.workers} workers")
    failed, crashed, late = (sum(1 for r in results if r[1] in kinds) for kinds in (("fail", "error"), ("crash",), ("timeout",)))
    if failed or crashed or late or broken:
        said = [f"{failed} failed"] + [f"{crashed} crashed"] * bool(crashed) + [f"{late} timed out"] * bool(late) + \
               [f"{len(broken)} modules did not import"] * bool(broken)
        print(f"FAILED ({', '.join(said)})")
        return 1
    print("OK" + (f" (skipped={len(skips)})" if skips else ""))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Run the test suite in parallel, a process a test.")
    ap.add_argument("prefix", nargs="?", default="", help="only the test modules whose names start so (e.g. test_spc)")
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 2)
    ap.add_argument("--slowest", type=int, default=5, help="list the slowest tests (0: none)")
    ap.add_argument("--timeout", type=float, default=TIMEOUT, metavar="SECONDS",
                    help=f"stop a test still running after this long and count it failed (default {TIMEOUT:g})")
    ap.add_argument("--tests", default=TESTS, metavar="DIR", help="the folder of test modules (default: the repository's tests/)")
    ap.add_argument("--run-here", metavar="ID", help=argparse.SUPPRESS)     # a worker: run one test in this process
    ap.add_argument("--result", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    args.tests = os.path.abspath(args.tests)
    if args.run_here:
        return run_here(args.run_here, args.result, args.tests)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))   # stopped from outside: clean up as for Ctrl-C
    made = []
    try:
        if "BITCOMPOSER_CACHE_DIR" not in os.environ:         # one cache folder for the run, not the user's: every test is a process of its
            made.append(tempfile.mkdtemp(prefix="bitcomposer-test-cache-"))   # own, and each would make bitComposer's own voices again without it
            os.environ["BITCOMPOSER_CACHE_DIR"] = made[-1]
        made.append(tempfile.mkdtemp(prefix="bitcomposer-test-run-"))       # each test's output and outcome
        return run_all(args, made[-1])
    except KeyboardInterrupt:
        print("Stopped: the tests still running were stopped too", file=sys.stderr)
        return 130
    finally:
        for folder in made:
            shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
