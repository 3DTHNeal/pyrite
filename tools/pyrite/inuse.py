"""What is using Pyrite's code and database now, asked in one place by everything that would change them under it: an update,
an automatic one, a restart, Put back and a rescore (#794).

A process that's running loads more of the code later, and one that's writing keeps the database's old contents in mind. So a
board check, a daily run and the other batch runs, a scheduled run that waits its turn, a rewrite, each run on one job, the
research on the web and a Claude call this process waits for all count, whichever process has them. A check of the ready
drafts that Pyrite started by itself never does: it's asked to stop instead (tasks.recheck_aside).
"""
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from . import answers, claude_code, culture, localtax, outlook, outreach, prep, refresh, research, tasks, whoto, workday, worksearch

# The runs a button starts on one job, beside the rewrites, which refresh.going names. Each as what it's called and its states.
_ON_A_JOB: tuple[tuple[str, Callable[..., dict[int, dict[str, Any]]]], ...] = (
    ("Interview prep", prep.states), ("Draft answers", answers.states), ("Picking facts for a first note", outreach.states),
    ("Autofill", workday.states))


def _researched() -> Iterator[tuple[str, Path, int]]:
    """Each web research's file, as what it's called, the file and its time limit in minutes."""
    for name, folder, limit in (("Research on an employer", culture.folder(), culture.TIME_LIMIT_MINUTES),
                                ("A look for who to write to", whoto.folder(), whoto.TIME_LIMIT_MINUTES),
                                ("An industry's outlook", outlook.folder(), outlook.TIME_LIMIT_MINUTES)):
        for path in sorted(folder.glob("*.json")) if folder.is_dir() else ():
            yield name, path, limit
    yield "Local tax research", localtax.path(), localtax.TIME_LIMIT_MINUTES
    yield "Research on work search rules", worksearch.research_path(), worksearch.TIME_LIMIT_MINUTES


def going(conn) -> str | None:
    """What an update, a restart, Put back or a rescore waits for, as a sentence with no end, "A board check is going", or
    None. `conn` may be read-only."""
    label = tasks.going(conn)
    if label:
        return f"{'An' if label[0] in 'AEIOaeio' else 'A'} {label} is going"
    for kind in tasks.waiting(conn):
        return f"The scheduled {tasks.LABELS[kind]} is waiting its turn"
    writing = refresh.going(conn)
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
