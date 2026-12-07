"""PyInstaller entry for the player. The package imports itself relatively,
which fails when PyInstaller runs a module as a loose script, so the
executable starts here and imports the package by name.

It is the Windows build's worker too. The SPC import runs `python -m
bitcomposer.spc` in a process of its own, and the frozen executable has no
-m: started with library.WORKER first, it runs that command instead of the
window (packs/library.py). The import's pool starts its helpers the
Windows way, by running this executable again, so freeze_support() comes
before anything but helper_streams(): it is what sends a helper to its
task, where otherwise every helper would open a player."""
import multiprocessing
import multiprocessing.spawn
import os
import sys


def helper_streams() -> None:
    """A helper of the import's pool starts, as this windowed executable, with no sys.stdout or sys.stderr. A helper
    whose import was stopped meets a broken pipe and writes it to sys.stderr, which raised AttributeError on None;
    PyInstaller showed that as an "Unhandled exception in script" box, the helper running on behind it until the box
    was closed. A helper's missing stream is os.devnull. The window and the worker are left as they start: the worker
    takes up the handles it is given (packs/library.py, run_worker)."""
    if multiprocessing.spawn.is_forking(sys.argv):
        for name in ("stdout", "stderr"):
            if getattr(sys, name) is None:
                setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))


if __name__ == "__main__":
    helper_streams()
    multiprocessing.freeze_support()
    from bitcomposer.packs.library import WORKER, run_worker
    if sys.argv[1:2] == [WORKER]:
        sys.exit(run_worker(sys.argv[2:]))
    from bitcomposer.player.window import main
    sys.exit(main())
