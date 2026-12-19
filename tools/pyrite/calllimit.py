"""Limits you set on how many Claude calls the daily run and Tailor these now may make (#562).

Two settings under [run] in search.toml, both off (0) unless you set them in Settings › Daily run: `max_calls` stops a
run once it has made that many calls, and `max_calls_week` skips a run, or stops one, once the last 7 days have made
that many, counting every Claude call Pyrite started. Pyrite never sets either itself, and a run started by hand, from
the dashboard or with `pyrite run --anyway`, is held to them as a scheduled one is.

A run asks before each call, never during one, so it stops between steps: a draft it wrote has been checked, and one
that passed keeps its warnings rather than spend a call clearing them. A one-job run, such as Refresh resume, asks you
first every time and isn't held by these.
"""
from typing import Any

from . import claude_code

PER_RUN, PER_WEEK = "max_calls", "max_calls_week"
WHERE = "Settings › Daily run"


def calls(count: int) -> str:
    return f"{count} Claude call{'' if count == 1 else 's'}"


def _whole(value: Any) -> int:
    return int(value) if isinstance(value, int | float) and not isinstance(value, bool) and value > 0 else 0


def limits(cfg: dict[str, Any]) -> tuple[int, int]:
    """The most calls a run may make and the most the last 7 days may, each 0 for no limit."""
    run = cfg.get("run") or {}
    return _whole(run.get(PER_RUN)), _whole(run.get(PER_WEEK))


def week_used(conn) -> int:
    return int(claude_code.spent(conn, claude_code.week_start())["runs"])


def _limit(count: int, limit: int, per: str) -> str:
    return f"your limit for a {per}" if count <= limit else f"over your limit of {limit} a {per}"


def week_reached(count: int, limit: int) -> str:
    return f"the last {claude_code.WEEK_DAYS} days made {calls(count)}, {_limit(count, limit, 'week')}"


def room(conn, cfg: dict[str, Any]) -> tuple[int | None, str]:
    """How many calls a run starting now could make before a limit stops it, None for no limit, and which limit it is,
    in words: "your limit for a run" or the week's."""
    per_run, per_week = limits(cfg)
    found: list[tuple[int, str]] = []
    if per_run:
        found.append((per_run, "run"))
    if per_week:
        used = week_used(conn)
        found.append((max(0, per_week - used), week_reached(used, per_week) if used >= per_week else "week"))
    if not found:
        return None, ""
    return min(found)


class Budget:
    """What one run may still spend under your limits. `kinds` are the run's kinds of call, so its own are told from
    another run's going at the same time. Its calls are those recorded after it started, by the row they were given,
    since a run that starts in the same second another ended would otherwise count that one's too.

    Once a limit stops it, it stays stopped, and `why` says which: "Stopped at 20 Claude calls, your limit for a run"."""

    def __init__(self, conn, cfg: dict[str, Any], kinds: tuple[str, ...]):
        self.conn, self.kinds = conn, kinds
        self.after = int(conn.execute("SELECT COALESCE(MAX(id), 0) FROM claude_runs").fetchone()[0])
        self.per_run, self.per_week = limits(cfg)
        self.why = ""
        self.cut = 0  # Drafts stopped between tries, which the next run tries again.

    def used(self) -> int:
        marks = ", ".join("?" * len(self.kinds))
        return int(self.conn.execute(f"SELECT COUNT(*) FROM claude_runs WHERE id > ? AND kind IN ({marks})",
                                     (self.after, *self.kinds)).fetchone()[0])

    def skipped(self) -> str:
        """Why the run makes no call at all, before it starts: the week already at its limit. "" otherwise."""
        if self.per_week and (week := week_used(self.conn)) >= self.per_week:
            self.why = f"Stopped at {calls(week)} in the last {claude_code.WEEK_DAYS} days, {_limit(week, self.per_week, 'week')}"
            return f"Skipped: {week_reached(week, self.per_week)}, so this run made none."
        return ""

    def allows(self) -> bool:
        """Whether the run may make another call."""
        if self.why:
            return False
        if self.per_run and (made := self.used()) >= self.per_run:
            self.why = f"Stopped at {calls(made)}, {_limit(made, self.per_run, 'run')}"
        elif self.per_week and (week := week_used(self.conn)) >= self.per_week:
            self.why = f"Stopped at {calls(week)} in the last {claude_code.WEEK_DAYS} days, {_limit(week, self.per_week, 'week')}"
        return not self.why


def waiting(postings: int, drafts: int) -> str:
    """"3 postings to judge and 2 drafts", or "" for nothing."""
    parts = []
    if postings:
        parts.append(f"{postings} posting{'' if postings == 1 else 's'} to judge")
    if drafts:
        parts.append(f"{drafts} draft{'' if drafts == 1 else 's'}")
    return " and ".join(parts)


def _waits(postings: int, drafts: int) -> str:
    return "waits" if postings + drafts == 1 else "wait"


def stopped(why: str, postings: int, drafts: int) -> str:
    """The field report's sentence for a run a limit stopped, with what waits for the next one."""
    left = waiting(postings, drafts)
    if not left:
        return f"{why}."
    return f"{why}; {left} {_waits(postings, drafts)} for the next run."


def skipped_said(skipped: str, postings: int, drafts: int) -> str:
    """The field report of a run the week's limit skipped: why, what waits, and where the limit is set."""
    left = waiting(postings, drafts)
    waits = f" {left[0].upper()}{left[1:]} {_waits(postings, drafts)} for a run under it." if left else ""
    return f"{skipped}{waits} {WHERE} sets the limit."
