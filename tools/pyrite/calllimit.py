"""Limits you set on how many Claude calls the daily run and Tailor these now may make (#562).

Two settings under [run] in search.toml, both off (0) unless you set them in Settings › Daily run: `max_calls` stops a
run once it has made that many calls, and `max_calls_week` skips a run, or stops one, once the last 7 days have made
that many, counting every Claude call Pyrite started that reached Claude's model. Pyrite never sets either itself, and a run started by hand, from
the dashboard or with `pyrite run --anyway`, is held to them as a scheduled one is.

A run asks before each call, never during one, so it stops between steps: a draft it wrote has been checked, and one
that passed keeps its warnings rather than spend a call clearing them. A one-job run, such as Refresh resume, asks you
first every time and isn't held by these.
"""
from datetime import UTC, datetime, timedelta
from typing import Any

from . import claude_code, runstop, whyfailed
from .util import clock, day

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


# A call your limits count: one that reached Claude's model. One stopped before it, by a plan's limit or a lost sign-in, did
# no work, so it uses up none of yours (#781). A row's `why` opens with its cause, in rows an older Pyrite wrote too.
_COUNTED = ("NOT (ok = 0 AND COALESCE(input_tokens, 0) + COALESCE(output_tokens, 0) = 0 AND ("
            + " OR ".join(["substr(COALESCE(why, ''), 1, ?) = ?"] * len(whyfailed.STOPS)) + "))")
_COUNTED_ARGS = tuple(part for begins in whyfailed.unasked() for part in (len(begins), begins))


def _week(conn, now: datetime | None = None) -> list[str]:
    """When each call the week's limit counts was made, oldest first."""
    return [row[0] for row in conn.execute(f"SELECT ts FROM claude_runs WHERE ts >= ? AND {_COUNTED} ORDER BY ts",
                                           (claude_code.week_start(now), *_COUNTED_ARGS))]


def week_used(conn) -> int:
    return len(_week(conn))


def _limit(count: int, limit: int, per: str) -> str:
    return f"your limit for a {per}" if count <= limit else f"over your limit of {limit} a {per}"


def week_reached(count: int, limit: int) -> str:
    return f"the last {claude_code.WEEK_DAYS} days made {calls(count)}, {_limit(count, limit, 'week')}"


def until(conn, cfg: dict[str, Any], now: datetime | None = None) -> str:
    """About when the weekly limit lifts, as "until about Tue Dec 22": when enough of the last 7 days' calls are over 7
    days old for a run to make one (#586). "" with no weekly limit or with room under it. "About", since a run on one
    job started meanwhile counts too, and puts it off."""
    now = now or datetime.now(UTC)
    limit = limits(cfg)[1]
    if not limit:
        return ""
    made = _week(conn, now)
    if len(made) < limit:
        return ""
    lifts = (datetime.fromisoformat(made[len(made) - limit]) + timedelta(days=claude_code.WEEK_DAYS)).astimezone()
    return f"until about {clock(lifts)} today" if lifts.date() == now.astimezone().date() else f"until about {day(lifts)}"


def held(conn, cfg: dict[str, Any]) -> str:
    """Why a run your limits hold would make no call now, for its button to say instead of asking (#586). "" when it
    could make one."""
    limit = limits(cfg)[1]
    when = until(conn, cfg)
    return (f"{_first_up(week_reached(week_used(conn), limit))}, so a run makes none {when}. {WHERE} sets the limit."
            if when else "")


def judge_said(conn, cfg: dict[str, Any]) -> str:
    """To do's Judge item while the week's limit holds (#586, #640): when, why and the way out. "" when it doesn't. When
    comes first, since a narrow window shows only two lines of it."""
    when = until(conn, cfg)
    return (f"No runs {when}: you've reached your weekly limit on Claude calls ({week_used(conn)} of {limits(cfg)[1]}). "
            f"To start sooner, raise it in {WHERE}." if when else "")


def passing(conn, cfg: dict[str, Any], high: int, run: str) -> str:
    """For the question of a run the limits don't hold, such as Refresh resume, whose calls still count: that the week's
    limit is passed, or could be by a run of up to `high` calls (#586). `run` is what to call it: "one-job run"."""
    limit = limits(cfg)[1]
    if not limit:
        return ""
    used = week_used(conn)
    if used > limit:
        return f"You're past your weekly limit of {limit} ({used} so far); this {run} isn't held by it."
    if used == limit:
        return f"You've reached your weekly limit of {limit}; this {run} isn't held by it."
    if used + high > limit:
        return f"This could take you past your weekly limit of {limit} ({used} so far); a {run} isn't held by it."
    return ""


def check(cfg: dict[str, Any], worst: int) -> dict[str, Any]:
    """`pyrite doctor`'s line for the limits (#586). `worst` is the most calls a daily run makes without one."""
    per_run, per_week = limits(cfg)
    parts = ([f"{per_run} a run"] if per_run else []) + ([f"{per_week} a week"] if per_week else [])
    if parts:
        return {"ok": True, "what": f"Claude call limits: {', '.join(parts)}", "fix": ""}
    return {"ok": None, "what": "Claude call limits: no limit set",
            "fix": f"A daily run, scheduled or not, can make up to {calls(worst)} with your settings. {WHERE} sets a limit."}


def _first_up(text: str) -> str:
    return text[:1].upper() + text[1:]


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

    Once a limit stops it, it stays stopped, and `why` says which: "Stopped at 20 Claude calls, your limit for a run". So it
    does once you stop it (#790), which `stop` says, and `by_you` is then True."""

    def __init__(self, conn, cfg: dict[str, Any], kinds: tuple[str, ...], stop: runstop.Asked = runstop.never):
        self.conn, self.kinds, self.stop, self.by_you = conn, kinds, stop, False
        self.after = int(conn.execute("SELECT COALESCE(MAX(id), 0) FROM claude_runs").fetchone()[0])
        self.per_run, self.per_week = limits(cfg)
        self.why = ""
        self.cut = 0  # Drafts stopped between tries, which the next run tries again.

    def used(self) -> int:
        marks = ", ".join("?" * len(self.kinds))
        return int(self.conn.execute(f"SELECT COUNT(*) FROM claude_runs WHERE id > ? AND kind IN ({marks}) AND {_COUNTED}",
                                     (self.after, *self.kinds, *_COUNTED_ARGS)).fetchone()[0])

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
        if self.stop():
            self.why, self.by_you = runstop.SAID, True
        elif self.per_run and (made := self.used()) >= self.per_run:
            self.why = f"Stopped at {calls(made)}, {_limit(made, self.per_run, 'run')}"
        elif self.per_week and (week := week_used(self.conn)) >= self.per_week:
            self.why = f"Stopped at {calls(week)} in the last {claude_code.WEEK_DAYS} days, {_limit(week, self.per_week, 'week')}"
        return not self.why

    def said(self, cfg: dict[str, Any], postings: int, drafts: int) -> str:
        """The field report's first sentences for a run that this stopped, with what waits for the next one."""
        if self.by_you:
            left = waiting(postings, drafts)
            return f"{self.why}. {left} {_waits(postings, drafts)} for the next one." if left else f"{self.why}."
        return stopped(self.why, postings, drafts, until(self.conn, cfg))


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


def _holds(when: str) -> str:
    return f" The limit holds {when}." if when else ""


def wait_said(postings: int, drafts: int) -> str:
    """"3 postings to judge and 2 drafts wait for the next run.\""""
    return f"{waiting(postings, drafts)} {_waits(postings, drafts)} for the next run."


def stopped(why: str, postings: int, drafts: int, when: str = "") -> str:
    """The field report's sentence for a run a limit stopped, with what waits for the next one. `when` is until()'s,
    for the week's limit: a run's own lifts with the next run."""
    left = waiting(postings, drafts)
    if not left:
        return f"{why}.{_holds(when)}"
    return f"{why}; {left} {_waits(postings, drafts)} for the next run.{_holds(when)}"


def skipped_said(skipped: str, postings: int, drafts: int, when: str = "") -> str:
    """The field report of a run the week's limit skipped: why, what waits, until about when, and where it's set."""
    left = waiting(postings, drafts)
    waits = f" {left[0].upper()}{left[1:]} {_waits(postings, drafts)} for a run under it." if left else ""
    return f"{skipped}{waits}{_holds(when)} {WHERE} sets the limit."
