"""Stop, for a board check, a daily run or a tailoring batch (#790): asked for on the dashboard, and taken by the run between
one step and the next.

It's asked for with an empty file in `data`, named for that one run, rather than in the database: the run may be holding that,
and a request nobody took could stop another day's. The run looks for the file before each step, and takes it away as it ends.
"""
import re
from collections.abc import Callable, Iterable
from contextlib import suppress
from pathlib import Path

from . import store

# What a run's record keeps of one that ended for this, so it isn't taken for one that did everything, or for a failure.
KIND = "stopped_by_you"
SAID = "You stopped this run"
_NAME = "stop-{}-{}.tmp"  # A .tmp, so it goes in no second copy.

Asked = Callable[[], bool]


def never() -> bool:
    return False


def path(task_id: int, started_at: str) -> Path:
    """By its start too, since a copy of the database, put back, counts its runs from an earlier number."""
    return store.ROOT / "data" / _NAME.format(int(task_id), re.sub(r"\D", "", started_at))


def ask(task_id: int, started_at: str, going: Iterable[Path] = ()) -> None:
    """Raises OSError when the file can't be written. `going` is the path() of each run going now: any other's file is of a
    run that ended before it could look, and is taken away."""
    ours = path(task_id, started_at)
    for old in ours.parent.glob(_NAME.format("*", "*")):
        if old not in going:
            with suppress(OSError):
                old.unlink()
    ours.parent.mkdir(exist_ok=True)
    ours.touch()


class Stop:
    """Whether you've asked this run to stop. `taken` is whether the run was told so, and so left something undone."""

    def __init__(self, task_id: int, started_at: str):
        self.path, self.taken = path(task_id, started_at), False

    def __call__(self) -> bool:
        self.taken = self.taken or self.path.exists()
        return self.taken

    def over(self) -> None:
        with suppress(OSError):  # Another run's file has another name.
            self.path.unlink(missing_ok=True)
