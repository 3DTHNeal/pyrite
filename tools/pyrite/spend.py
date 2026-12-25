"""What a Claude run may spend, said before you start one, and what one spent, said after it ends.

Pyrite advises and you decide. Every figure here is an estimate, worked out from three things Pyrite knows: the limits
under [run] in search.toml, the most tries each kind of run makes (the constants in the modules that run them), and what
earlier runs recorded in claude_runs. Nothing here holds a run back, cuts one short or changes a limit: the buttons ask
as they always did, with the estimate in the question. The limits on Claude calls you can set (calllimit.py) are what
stops a run, and the estimate for a run they hold says when one would.

Each row of claude_runs is one Claude call, so a run is counted by its calls. A daily run's calls are told apart from
another run's going at the same time by their kinds, inside the start and finish its row in `tasks` keeps; a one-job
run's, by its job, from the event that started it.
"""
from dataclasses import dataclass
from typing import Any

from . import aiusage_review, answers, calllimit, claude_code, culture, localtax, outlook, outreach, prep, refresh, skillage, tasks, whoto, worksearch
from .calllimit import calls
from .daily import ATTEMPTS, RUN_KINDS
from .pipeline import queue

# A first try at a draft, up to two fixes when the assay blocks it, and one pass to clear the warnings of one that passed.
PER_DRAFT = ATTEMPTS + 1
# How many earlier runs of a kind are looked through for one that made a call, as one that failed at once made none.
LOOK_BACK = 20
ESTIMATE = "An estimate: nothing stops a run at it."
# The runs your limits on Claude calls hold (#562): the daily run and Tailor these now.
LIMITED = (tasks.CLAUDE, tasks.TAILOR)


@dataclass(frozen=True)
class Action:
    """One kind of Claude run started from a button: how its calls are counted, and the most one run makes."""
    kinds: tuple[str, ...]
    most: int
    how: str  # What those calls are, after "1 to 4 Claude calls: ".
    task: str | None = None  # The kind of row in `tasks` whose start and finish bound one run.
    started: tuple[str, ...] = ()  # Or the events on its job that start one.


_AGAIN = "up to two more if the assay blocks it"
_REWRITE = f"a rewrite, {_AGAIN}, and one pass to clear its warnings"
_WEB = "one, with web search"
_STARTS = tuple(kind.started for kind in refresh.KINDS.values())
ACTIONS: dict[str, Action] = {
    "refresh": Action(("refresh",), refresh.ATTEMPTS + 1, _REWRITE, started=_STARTS),
    "refresh_letter": Action(("refresh_letter",), refresh.ATTEMPTS + 1, _REWRITE, started=_STARTS),
    "redraft": Action(("redraft",), refresh.ATTEMPTS + 1, _REWRITE, started=_STARTS),
    "prep": Action(("prep",), prep.ATTEMPTS, f"a brief, and {_AGAIN}", started=(prep.STARTED,)),
    "answers": Action((answers.USAGE,), answers.ATTEMPTS, "one for all the questions, and up to two more for answers the assay blocks",
                      started=(answers.STARTED,)),
    "note": Action((outreach.USAGE,), outreach.ATTEMPTS, "one, to pick them", started=(outreach.STARTED,)),
    "generic": Action(("generic",), ATTEMPTS, f"a draft, and {_AGAIN}", task=tasks.GENERIC),
    "ai_usage": Action((aiusage_review.KIND,), aiusage_review.ATTEMPTS,
                       "a review, and up to two more for lines the evidence doesn't bear out", task=tasks.AI_USAGE),
    "outlook": Action((outlook.KIND,), 1, _WEB),
    "culture": Action((culture.KIND,), 1, _WEB),
    "who": Action((whoto.KIND,), 1, _WEB),
    "localtax": Action((localtax.KIND,), 1, _WEB),
    "worksearch": Action((worksearch.KIND,), 1, _WEB),
    "fact_import": Action(("fact_import",), 1, "one, with no tools"),
    "fact_interview": Action(("fact_interview",), 1, "one, with no tools"),
    "role_picks": Action(("role_picks",), 1, "one, with no tools"),
    "gap_chat": Action(("gap_chat",), 1, "one for each message, with no tools"),
}


def tokens(count: float) -> str:
    """A count of tokens as the Claude usage table shows it: 950, 112k, 1.2M."""
    if count >= 999.5e3:  # 999,600 would round to 1000k.
        return f"{count / 1e6:.1f}M"
    return f"{round(count / 1e3)}k" if count >= 1e3 else str(round(count))


def minutes(value: float) -> str:
    return "under a minute" if value < 1 else f"{int(value + 0.5)} min"  # 2.5 is 3, not round()'s 2


def used(totals: dict[str, Any]) -> str:
    """"14 Claude calls, under a minute, about 112k tokens", from claude_code.spent's totals. Tokens are left out when
    none were reported, as for runs stopped before Claude Code said, rather than claimed to be none."""
    count = totals["input_tokens"] + totals["output_tokens"]
    return f"{calls(totals['runs'])}, {minutes(totals['minutes'])}" + (f", about {tokens(count)} tokens" if count else "")


def week_said(conn) -> str:
    week = claude_code.spent(conn, claude_code.week_start())
    if not week["runs"]:
        return f"No Claude calls in the last {claude_code.WEEK_DAYS} days."
    return f"In the last {claude_code.WEEK_DAYS} days: {used(week)}."


def _task_run(conn, task: str, kinds: tuple[str, ...]) -> dict[str, Any] | None:
    """What the latest finished run of this kind that made a call used, with when it ended."""
    rows = conn.execute("SELECT started_at, finished_at FROM tasks WHERE kind = ? AND finished_at IS NOT NULL "
                        "ORDER BY id DESC LIMIT ?", (task, LOOK_BACK)).fetchall()
    for row in rows:
        totals = claude_code.spent(conn, row["started_at"], row["finished_at"], kinds)
        if totals["runs"]:
            return {**totals, "at": row["finished_at"]}
    return None


def _job_run(conn, action: Action) -> dict[str, Any] | None:
    """What the latest one-job run of this kind used: its calls on that job, from the event that started it."""
    marks = ", ".join("?" * len(action.kinds))
    last = conn.execute(f"SELECT job_id, ts FROM claude_runs WHERE kind IN ({marks}) ORDER BY id DESC LIMIT 1",
                        action.kinds).fetchone()
    if not last:
        return None
    since = last["ts"]
    if action.started and last["job_id"] is not None:
        start = conn.execute(f"SELECT ts FROM events WHERE job_id = ? AND ts <= ? AND kind IN ({', '.join('?' * len(action.started))}) "
                             "ORDER BY id DESC LIMIT 1", (last["job_id"], last["ts"], *action.started)).fetchone()
        since = start["ts"] if start else since
    return {**claude_code.spent(conn, since, last["ts"], action.kinds, last["job_id"]), "at": last["ts"]}


def last_run(conn, key: str) -> dict[str, Any] | None:
    """What the latest run of this kind used, or None when none is on record. `key` is "claude" for the daily run,
    "tailor" for Tailor these now, or one of ACTIONS."""
    if key == tasks.CLAUDE:
        return _task_run(conn, tasks.CLAUDE, RUN_KINDS)
    if key == tasks.TAILOR:
        # Its own last run, or else the drafting part of the last daily run that drafted, whichever is later, since
        # both write drafts the same way (#574). "drafting" marks the second.
        own = _task_run(conn, tasks.TAILOR, ("tailor",))
        daily = _task_run(conn, tasks.CLAUDE, ("tailor",))
        if daily and (not own or daily["at"] > own["at"]):
            return {**daily, "drafting": True}
        return own
    action = ACTIONS[key]
    return _task_run(conn, action.task, action.kinds) if action.task else _job_run(conn, action)


def _range(low: int, high: int) -> str:
    return f"About {calls(high)}" if low == high else f"About {low} to {calls(high)}"


def _history(last: dict[str, Any] | None, none: str = "No earlier run to go by.") -> str:
    if not last:
        return none
    # Tailor these now with none of its own goes by the drafting part of the last daily run (#574).
    return f"The last run's drafting: {used(last)}." if last.get("drafting") else f"Last time: {used(last)}."


def _short(low: int, high: int, last: dict[str, Any] | None, passing: str = "") -> str:
    """The estimate in a line, for beside a button that starts its run without a question, such as a web search, with
    `passing`, the sentence that it passes your weekly limit, when it does (#586)."""
    said = (("One Claude call" + (f" (last time {_size(last)})." if last else ".")) if high == 1
            else f"{_range(low, high)}" + (f"; last time {used(last)}." if last else "."))
    return f"{said} {passing}".rstrip()


def _size(totals: dict[str, Any]) -> str:
    """What a run used, without its count of calls: "2 min, about 40k tokens"."""
    return used(totals).split(", ", 1)[1]


def worst_case(cfg: dict[str, Any]) -> int:
    """The most Claude calls a daily run makes under its limits: every posting it may judge, every draft it may write
    at its every try, and the skill look-up when that's on. Settings › Daily run shows it, and works it out again as
    you type, the same way (static/app.js, dailyWorst)."""
    run = cfg["run"]
    return run["triage_per_day"] + run["tailor_per_day"] * PER_DRAFT + int(skillage.enabled(cfg))


def _daily(cfg: dict[str, Any], judge: int, in_line: int) -> tuple[int, int, str]:
    """A daily run's calls, low and high, and what they are. `judge` is how many prospects it would judge, and `in_line`
    how many drafts are in line to be written now. Judging can put more in line, up to the run's limit."""
    run = cfg["run"]
    judging = min(judge, run["triage_per_day"])
    now = min(in_line, run["tailor_per_day"])
    most = min(run["tailor_per_day"], now + judging)
    looks = int(skillage.enabled(cfg) and judging > 0)
    parts = [f"{judging} posting{'' if judging == 1 else 's'} to judge"] if judging else []
    if most:
        parts.append(f"{'up to ' if most > now else ''}{most} draft{'' if most == 1 else 's'} at up to {PER_DRAFT} calls each")
    if looks:
        parts.append("up to one skill look-up")
    return judging + now, judging + most * PER_DRAFT + looks, ", ".join(parts)


def _limit_said(room: int | None, which: str, high: int, when: str = "") -> tuple[str, str]:
    """For a run your limits hold, whether one would cut it short (#562): a sentence that goes with the estimate when
    one would, since it changes the number you decide on (#574), and the estimate's last sentence otherwise. One of
    the two is always empty. `when` is about when the week's limit lifts (#586)."""
    if room is None:
        return "", f"An estimate: nothing stops a run at it unless you set a limit under {calllimit.WHERE}."
    if room == 0:
        return f"{which[0].upper() + which[1:]}, so it would make none{f' {when}' if when else ''}. {calllimit.WHERE} sets the limit.", ""
    if high > room:
        return f"Your limit stops it at {calls(room)}, between one call and the next.", ""
    return "", f"An estimate, within your limit for a {which}."


def estimates(conn, cfg: dict[str, Any], judge: int = 0, in_line: int = 0, batch: int = 0) -> dict[str, Any]:
    """What each Claude button would spend, for the dashboard: by run, its calls low and high and `said`, the sentences
    its question adds. `lead` is the first of them, the estimate with any limit that would stop the run, which the
    question puts straight after itself, and `more` what follows what the run does: what the last run used and the
    week's (#574), or on a run on one job the week's alone. `judge` is how many prospects a daily run would judge, `in_line` how many drafts it would find
    in line, and `batch` how many Tailor these now would write."""
    week = week_said(conn)
    found: dict[str, Any] = {}

    room, which = calllimit.room(conn, cfg)
    when = calllimit.until(conn, cfg)

    def keep(key: str, low: int, high: int, what: str) -> None:
        last = last_run(conn, key)
        head = f"{_range(low, high)}: {what}." if high else "Nothing is waiting, so it should make no Claude calls."
        # A run your limits don't hold still says when it passes the week's, which you set to see it coming (#586).
        passing = "" if key in LIMITED else calllimit.passing(conn, cfg, high, "one-job run" if ACTIONS[key].started else "run")
        stops, tail = _limit_said(room, which, high, when) if key in LIMITED else (passing, ESTIMATE)
        # A run of one job's is one of many kinds, so "no earlier run" says of its own kind, not as if Pyrite never ran.
        none = ("No earlier Tailor these now to go by." if key == tasks.TAILOR else "No earlier run to go by." if key == tasks.CLAUDE
                else "No earlier run of this kind to go by.")
        lead = " ".join(part for part in (head, stops) if part)
        rest = " ".join(part for part in (_history(last, none), week, tail) if part)
        # A one-job run is small and asked for often, so its question has the week's use alone (#608).
        more = week if key in ACTIONS and ACTIONS[key].started else rest
        found[key] = {"low": low, "high": high, "last": last, "lead": lead, "more": more, "said": f"{lead} {rest}",
                      "short": _short(low, high, last, passing), **({"room": room} if key in LIMITED else {})}

    keep(tasks.CLAUDE, *_daily(cfg, judge, in_line))
    keep(tasks.TAILOR, batch, batch * PER_DRAFT, f"{batch} draft{'' if batch == 1 else 's'} at up to {PER_DRAFT} calls each")
    for key, action in ACTIONS.items():
        keep(key, 1, action.most, action.how)
    last = found[tasks.CLAUDE]["last"]
    return {
        "runs": found,
        "week": week,
        # Why the daily run and Tailor these now would make no call, and until about when, for their buttons (#586).
        "held": calllimit.held(conn, cfg),
        # Settings › Daily run works its worst case out again as you type, from these.
        "daily": {"per_draft": PER_DRAFT, "worst": worst_case(cfg), "last": f"The last run made {used(last)}." if last else ""},
    }


def daily_said(conn, cfg: dict[str, Any]) -> str:
    """What a daily run started now may spend, for `pyrite run`: the sentence Run Claude now's question leads with (#563)."""
    waiting = queue(conn, cfg)
    found = estimates(conn, cfg, judge=len(waiting["to_triage"]), in_line=len(waiting["to_tailor"]))
    return str(found["runs"][tasks.CLAUDE]["lead"])


def run_said(conn, since: str, kinds: tuple[str, ...] = RUN_KINDS) -> str:
    """The field report's last line: what this run's Claude calls used, from `since`, and the last 7 days' with it."""
    this = claude_code.spent(conn, since, kinds=kinds)
    week = claude_code.spent(conn, claude_code.week_start())
    if not this["runs"]:
        return "Used no Claude calls."
    if week["runs"] == this["runs"]:
        return f"Used {used(this)}, the only Claude calls in the last {claude_code.WEEK_DAYS} days."
    return f"Used {used(this)}; in the last {claude_code.WEEK_DAYS} days, {used(week)}."
