"""What is writing or building a draft now, so no two ever write the same one (#616), and none is kept as sent half done
(#645).

A daily run or a tailoring batch and a rewrite each take a draft before they read it and let go once they've judged
what they wrote. So does each check that builds its documents: Check again, Save and check, a line you confirm and
`pyrite finish`. I applied takes nothing: it asks inside a write transaction of its own (`free`), which no claim can
come into. Taking is one database transaction, so of two that try at once, from the dashboard or the command line,
one gets it. The note names its process, as a scheduled run's wait does (tasks.waiting), so one that died, or whose
computer restarted, holds nothing, and one that slept through an hour still does. The dashboard's own process outlives
each check it runs, so it also keeps which of its holds have ended, for one it couldn't take off a busy database (#671).
"""
import itertools
import json
import os
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from datetime import timedelta
from typing import Any

from . import launch, util
from .store import get_meta, now

RUN, REWRITE, CHECK = "run", "rewrite", "check"
KEY = "draft_hold:"
# For a process that couldn't say when it started, whose id may be another's by now: longer than any run's time limit.
UNSURE = timedelta(hours=3)
# Processes found gone, by id and start, so a dashboard that asks every few seconds asks the system about each once.
_gone: set[tuple[int, str]] = set()
# This process's own holds whose work has ended, by their notes as written, and those of them still in the database.
_ended: set[str] = set()
_left: set[str] = set()
_count = itertools.count(1)  # So no two notes of this process are the same.


class Held(ValueError):
    """Something else is writing this draft. `str()` says what, to the person."""


def _going(note: dict[str, Any]) -> bool:
    pid, started = int(note["pid"]), note.get("pid_started")
    if not started:
        return not util.time_is_up(note["since"], UNSURE.total_seconds() / 60)
    if (pid, started) not in _gone and launch.process_started(pid) != started:
        _gone.add((pid, started))
    return (pid, started) not in _gone


def this_process() -> dict[str, Any]:
    """This process, as a run notes the one that has it."""
    pid = os.getpid()
    return {"pid": pid, "pid_started": launch.process_started(pid)}


def there(note: Any) -> bool | None:
    """Whether the process a run noted is still there, or None when none was, or it couldn't say when it started, so its
    id may be another's by now."""
    try:
        return _going(note) if note and note.get("pid_started") else None
    except (AttributeError, ValueError, TypeError, KeyError):
        return None


def _read(value: str | None) -> dict[str, Any] | None:
    try:
        note = json.loads(value or "null")
        return {**note, "going": value not in _ended and _going(note)} if note else None
    except (ValueError, TypeError, KeyError):
        return None


def notes(conn, by: str) -> dict[int, dict[str, Any]]:
    """Each draft's latest hold of one kind that wasn't let go, by job id: `since`, and whether its process is `going`."""
    _take_off_left(conn)
    found = {int(key[len(KEY):]): _read(value) for key, value in
             conn.execute("SELECT key, value FROM meta WHERE key LIKE ?", (KEY + "%",))}
    return {job_id: note for job_id, note in found.items() if note and note["by"] == by}


def forget(conn, by: str) -> None:
    """Take out every hold of one kind, from a copy of the database that nothing is working on."""
    conn.executemany("DELETE FROM meta WHERE key = ?", [(f"{KEY}{job_id}",) for job_id in notes(conn, by)])
    conn.commit()


def holder(conn, job_id: int) -> str | None:
    """RUN, REWRITE or CHECK while one has this job's draft, or None."""
    _take_off_left(conn)
    note = _read(get_meta(conn, f"{KEY}{job_id}"))
    return note["by"] if note and note["going"] else None


def free(conn, refusal: Callable[[], str | None]) -> None:
    """Begin a write transaction in which nothing can take a draft until it's committed, unless `refusal`, asked inside
    it, says why not: then raises Held, with nothing begun."""
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        why = refusal()
        if why:
            raise Held(why)
    except BaseException:
        conn.rollback()
        raise


@contextmanager
def holding(conn, job_id: int, by: str, refusal: Callable[[], str | None] = lambda: None) -> Iterator[None]:
    """Hold a job's draft while the block runs. Raises Held, having taken nothing, when another has it or `refusal`,
    asked inside the claim, says why not. What a run that was killed left of the draft is put back first (keepdraft).
    Stopped by Ctrl+C or a signal, the note stays: the process is ending, and a note of one that ended says the run died."""
    key = f"{KEY}{job_id}"
    pid = os.getpid()
    mine = json.dumps({"by": by, "pid": pid, "pid_started": launch.process_started(pid), "since": now(), "n": next(_count)})

    def why() -> str | None:
        said, other = refusal(), holder(conn, job_id)
        return said or (f"Another {other} has this draft." if other else None)
    free(conn, why)
    try:
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, mine))
    except BaseException:
        conn.rollback()
        raise
    conn.commit()
    try:
        from . import keepdraft  # Here, since it asks this module who has a draft.

        keepdraft.claimed(conn, job_id)
        yield
    except Exception:
        conn.rollback()
        _let_go(conn, key, mine)
        raise
    _let_go(conn, key, mine)


def _let_go(conn, key: str, mine: str) -> None:
    """The work is over, whether or not the database can be told so now: it's told at the next look (_take_off_left).
    Nothing is raised, since what the check found is kept already, or what it broke on is on its way up."""
    _ended.add(mine)
    try:
        conn.execute("DELETE FROM meta WHERE key = ? AND value = ?", (key, mine))
        conn.commit()
    except sqlite3.Error:
        _left.add(mine)
        with suppress(sqlite3.Error):
            conn.rollback()


def _take_off_left(conn) -> None:
    """Take off the holds that ended and couldn't be, so a command in another process sees the draft is free too. Never
    inside a transaction, which is someone's, and without waiting for the database."""
    if not _left or conn.in_transaction:
        return
    wait = conn.execute("PRAGMA busy_timeout").fetchone()[0]
    conn.execute("PRAGMA busy_timeout = 0")
    try:
        for note in list(_left):
            conn.execute("DELETE FROM meta WHERE key LIKE ? AND value = ?", (KEY + "%", note))
            conn.commit()
            _left.discard(note)
    except sqlite3.Error:
        with suppress(sqlite3.Error):
            conn.rollback()
    finally:
        conn.execute(f"PRAGMA busy_timeout = {wait}")
