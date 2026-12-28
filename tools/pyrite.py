#!/usr/bin/env python3
"""Pyrite command line. Run `python3 tools/pyrite.py --help`."""
import os
import sys

# Kept to syntax any Python 3 can read, so an old one gets this message instead of a traceback.
if sys.version_info < (3, 11):  # noqa: UP036
    sys.exit("Pyrite needs Python 3.11 or newer, and this is {}.{}. On Windows, `py -3 tools/pyrite.py ...` runs the newest "
             "one installed, and elsewhere `python3` may be newer. docs/setup.md shows how to make a venv with it.".format(*sys.version_info[:2]))


def mend():
    """Finish or undo an update that was cut off, before anything of the package is imported, since it may be half old and half new.
    The Pyrite that began it left what does that beside its marker: see pyrite/halfway.py."""
    code = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    git = os.path.join(code, ".git")
    if os.path.isfile(git):  # A linked worktree's, which says where its own is.
        with open(git, encoding="utf-8") as file:
            git = os.path.join(code, file.read().partition(":")[2].strip())
    left = os.path.join(git, "pyrite-update")
    if os.path.exists(os.path.join(left, "marker.json")) and os.path.exists(os.path.join(left, "finish.py")):
        import runpy
        from pathlib import Path

        try:
            at_start = runpy.run_path(os.path.join(left, "finish.py"))["at_start"]
        except Exception:
            return  # It isn't whole itself. The package's own copy tries it next.
        at_start(Path(code))


if __name__ == "__main__":
    mend()

from pyrite.__main__ import run  # noqa: E402  Not before the package is whole.

if __name__ == "__main__":
    run()
