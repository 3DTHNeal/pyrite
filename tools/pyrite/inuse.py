"""What is using Pyrite's code and database now, asked in one place by everything that would change them under it: an update,
an automatic one, a restart, Put back and a rescore (#794).

A process that's running loads more of the code later, and one that's writing keeps the database's old contents in mind. So a
board check, a daily run and the other batch runs, a scheduled run that waits its turn, a rewrite, each run on one job, the
research on the web and a Claude call this process waits for all count, whichever process has them. A check of the ready
drafts that Pyrite started by itself never does: it's asked to stop instead (tasks.recheck_aside).
"""
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from . import answers, claude_code, culture, drafthold, localtax, outlook, outreach, prep, refresh, research, tasks, workday, worksearch

# The runs a button starts on one job, beside the rewrites, which refresh.going names. Each as what it's called and its states.
_ON_A_JOB: tuple[tuple[str, Callable[..., dict[int, dict[str, Any]]]], ...] = (
    ("Interview prep", prep.states), ("Draft answers", answers.states), ("Picking facts for a first note", outreach.states),
    ("Autofill", workday.states))


# What each of those, and a rewrite, logs as it starts, and the minutes past which it has said nothing for too long. Not
# Autofill, which notes no process of its own: ending one would close a form that's being filled (#915).
_STARTS = {"Interview prep": ((prep.STARTED,), prep.STALE_MINUTES), "Draft answers": ((answers.STARTED,), answers.STALE_MINUTES),
           "Picking facts for a first note": ((outreach.STARTED,), outreach.STALE_MINUTES)}


@dataclass
class OnAJob:
    """A run on one job that's going. It says nothing between its start and its end."""
    name: str
    since: datetime
    limit: timedelta  # How long it may take, by the time this computer was awake.
    pid: int
    mark: str  # The same for as long as it's the same run.


def on_a_job(conn) -> list[OnAJob]:
    """The runs on one job whose process is there, the longest going first, for health.py to say which are past their limit
    (#906). One whose process nobody can name counts as over by then, so it holds nothing up."""
    rewrites, held = refresh.states(conn), drafthold.notes(conn, drafthold.REWRITE)
    going = [(refresh.KINDS[run["which"]].label, job_id, run, tuple(kind.started for kind in refresh.KINDS.values()), refresh.STALE_MINUTES)
             for job_id, run in rewrites.items()]
    going += [(name, job_id, run, *_STARTS[name]) for name, states in _ON_A_JOB if name in _STARTS
              for job_id, run in states(conn).items()]
    found = []
    for name, job_id, run, kinds, limit in going:
        if run["state"] == "running":
            pid = claude_code.process_of(conn, job_id, kinds)
            if not pid and run in rewrites.values() and held.get(job_id, {}).get("going"):
                pid = int(held[job_id]["pid"])  # A rewrite started in a terminal is known only by its hold on the draft.
            if pid:
                found.append(OnAJob(name, datetime.fromisoformat(run["at"]), timedelta(minutes=limit), pid, f"{job_id} {run['at']}"))
    return sorted(found, key=lambda run: run.since)


def _researched() -> Iterator[tuple[str, Path, int]]:
    """Each web research's file, as what it's called, the file and its time limit in minutes."""
    for name, folder, limit in (("Research on an employer", culture.folder(), culture.TIME_LIMIT_MINUTES),
                                ("An industry's outlook", outlook.folder(), outlook.TIME_LIMIT_MINUTES)):
        for path in sorted(folder.glob("*.json")) if folder.is_dir() else ():
            yield name, path, limit
    yield "Local tax research", localtax.path(), localtax.TIME_LIMIT_MINUTES
    yield "Research on work search rules", worksearch.research_path(), worksearch.TIME_LIMIT_MINUTES


def going(conn, but: int | None = None) -> str | None:
    """What an update, a restart, Put back or a rescore waits for, as a sentence with no end, "A board check is going", or
    None. `conn` may be read-only. `but` is a job whose draft the asker holds itself."""
    label = tasks.going(conn)
    if label:
        return f"{'An' if label[0] in 'AEIOaeio' else 'A'} {label} is going"
    for kind in tasks.waiting(conn):
        return f"The scheduled {tasks.LABELS[kind]} is waiting its turn"
    writing = refresh.going(conn, but)
    if writing:
        return writing
    for name, states in _ON_A_JOB:
        for job_id, run in states(conn).items():
            if run["state"] == "running":
                row = conn.execute("SELECT company FROM jobs WHERE id = ?", (job_id,)).fetchone()
                return f"{name} is going" + (f" for {row['company']}" if row else "")
    for name, path, limit in _researched():
        try:
            state = research.Record(path, {}, limit).status()["state"]
        except (OSError, ValueError):
            continue  # A file that can't be read says nothing of a run.
        if state == "running":
            return f"{name} is going"
    kinds = claude_code.calls()
    if kinds:
        return f"Claude is still busy with “{claude_code.KIND_LABELS.get(kinds[0], kinds[0])}”"
    return None
