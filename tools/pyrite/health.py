"""Health checks on Pyrite itself: whether its scheduled runs are running, whether Claude and the job boards answer,
and whether the workspace's backups, disk and database are sound.

Pyrite watches job boards and Claude runs, and this watches Pyrite. Each check says `ok`, `warn`, `fail` or `off` (not
set up, paused, or not checked this time), in plain words and without naming an employer, so a report can go to a lock
screen or a log. A report only reads. `record` keeps each problem as an incident, opened when a check first goes wrong
and resolved when it's right again, so the history says how often each part breaks and for how long. `alert` sends a
notification when an incident first reaches `fail`, and once more when it's resolved.

Like the rest of Pyrite, this records and advises: no check retries, repairs or changes anything. `watch` runs the
three steps and never raises, so a check that breaks can't stop the run that calls it. The dashboard calls it every
fifteen minutes, and each run when it ends, so the pan and the daily run watch each other; `pyrite health` lets
anything else watch too.
"""
import json
import os
import shutil
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from time import monotonic as time_now
from typing import Any

from . import backup, doctor, inbox, interviews, inuse, notify, schedule, secondcopy, signin, store, tasks, util, whyfailed
from .discover import unread_boards, watched_status

OK, WARN, FAIL, OFF = "ok", "warn", "fail", "off"
STATES = (OK, WARN, FAIL, OFF)
RANK = {OFF: 0, OK: 0, WARN: 1, FAIL: 2}
# A scheduled run is overdue once this long has passed since its time with no start. The daily run waits up to two
# hours for the pan, and a pan's timer may start it a little late, so less would call a run on its way overdue.
GRACE = timedelta(hours=3)
# A start this much before the scheduled time still counts for it, as a clock a little ahead of the scheduler's.
EARLY = timedelta(minutes=10)
# With no scheduler to ask, a run that started on this many of the last week's days is taken to be daily.
REGULAR_DAYS = 3
# Calls to Claude: this many failing in a row is a failure, and fewer a warning. Older than the window, none count.
CLAUDE_FAILS = 3
CLAUDE_WINDOW = timedelta(days=3)
# A job board still tried but not read for this long. A day or two is a board's own bad day; three is something broken.
BOARD_DAYS = 3
MAIL_DAYS = 2
# The pan makes a backup each day, or while the runs are paused, once the newest is over a week old
# (cli.PAUSED_BACKUP_DAYS), which a pan may find a day after that.
BACKUP_DAYS = 3
PAUSED_BACKUP_DAYS = 9
# An overdue run is told only once it has been seen overdue this long: a computer that wakes after a run's time starts
# the missed runs itself within minutes, and a check that ran first would otherwise cry wolf.
CONFIRM = timedelta(minutes=10)
# The runs going at the last look, by check, each with when it was first seen and first found silent past its limit, so each is
# called hung only at a second look of its own (#820). Time this computer slept counts for neither (#915): how long it had
# slept in all is kept with each, and at every look, so what it slept before a run was first seen is known too.
SILENT = "health_silent"
SLEPT = "health_slept"
# How long the answer from the scheduler is kept. Asking can start a process, and the dashboard reports every refresh.
SCHEDULE_SECONDS = 300
DISK_WARN = 1024 * 2**20
DISK_FAIL = 256 * 2**20
UNCHECKED = "unchecked"
# A run going now. It hasn't yet put right a failure someone was told of, so that waits until it ends.
GOING = "going"
# For an alert: what's wrong, in a few words a lock screen can show.
SAID = {"pan": {"overdue": "the board check is overdue", "failed": "the board check failed", "died": "the board check failed"},
        "run": {"overdue": "the daily run is overdue", "failed": "the daily run failed", "died": "the daily run failed"},
        "claude": "calls to Claude keep failing", "boards": "no job board can be read", "disk": "disk space is low",
        "database": "the database check failed", "mail": "mail isn't being read", "backup": "backups are behind"}
OPEN = "Open Pyrite to see why."
# Settings › Notifications turns alerts off with this. It's on unless set to false, since an alert names nothing
# about the search, only which part of Pyrite needs a look.
SWITCH = "notify_health"


def _at(iso: str | None) -> datetime | None:
    if not iso:
        return None
    try:
        moment = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds")


def _when(moment: datetime | None, now: datetime) -> str:
    """A time as the report says it: "today at 07:05", "yesterday at 05:15" or "on Mon 14 Dec at 07:05"."""
    if moment is None:
        return "never"
    local, today = moment.astimezone(), now.astimezone().date()
    clock = local.strftime("%H:%M")
    if local.date() == today:
        return f"today at {clock}"
    if local.date() == today - timedelta(days=1):
        return f"yesterday at {clock}"
    return f"on {local.strftime('%a %d %b')} at {clock}"


def _since(moment: datetime | None, now: datetime) -> str:
    """A time after "since" or "from", which takes no "on": "since Mon 14 Dec at 07:05"."""
    return _when(moment, now).removeprefix("on ")


def _found(check_id: str, label: str, state: str, detail: str, cause: str = "", why: str = "") -> dict[str, Any]:
    return {"id": check_id, "label": label, "state": state, "detail": detail, "cause": cause, "why": why}


# ---- the checks ----

RUN_LABELS = {"pan": "Board check", "run": "Daily run"}
RUN_KINDS = {"pan": tasks.SWEEP, "run": tasks.CLAUDE}


def _starts(conn, check_id: str) -> list[datetime]:
    """When the run started, newest first, by any route: the schedule, a button, or for the pan `pyrite discover`."""
    rows = conn.execute("SELECT started_at FROM tasks WHERE kind = ? ORDER BY id DESC LIMIT 30", (RUN_KINDS[check_id],)).fetchall()
    if check_id == "pan":
        rows += conn.execute("SELECT started_at FROM runs ORDER BY id DESC LIMIT 30").fetchall()
    return sorted((at for at in (_at(row[0]) for row in rows) if at), reverse=True)


def _last_due(at: str, now: datetime) -> datetime | None:
    """The latest time of day `at` ("07:00", local) that is a grace period or more ago."""
    try:
        hour, minute = (int(part) for part in at.split(":"))
    except (AttributeError, ValueError):
        return None
    local = now.astimezone()
    day = local.date()
    # Each step goes back a calendar day, rather than 24 hours, so a change of clocks keeps the time of day.
    due = datetime.combine(day, time(hour, minute)).astimezone()
    while due + GRACE > local:
        day -= timedelta(days=1)
        due = datetime.combine(day, time(hour, minute)).astimezone()
    return due


_scheduled: dict[str, Any] = {}


def _own_tasks() -> dict[str, Any] | None:
    asked = schedule.changes
    if _scheduled and _scheduled["changes"] == asked and time_now() - _scheduled["at"] < SCHEDULE_SECONDS:
        return _scheduled["tasks"]
    try:
        found = schedule.own_tasks()
    except Exception:
        found = None  # A scheduler that can't be asked is one with nothing to say, so the run's history judges.
    _scheduled.update(at=time_now(), tasks=found, changes=asked)
    return found


def _pause_ended(conn) -> datetime | None:
    """When the latest pause of the daily runs ended: the start of its last day, or when they were started again by
    hand. A run it held back isn't overdue."""
    value = store.get_meta(conn, interviews.PAUSE_KEY) or ""
    ended = []
    if len(value) == 10 and value[4] == "-":
        try:
            ended.append(datetime.combine(datetime.fromisoformat(value).date(), time()).astimezone())
        except ValueError:
            pass
    resumed = _at(store.get_meta(conn, interviews.RESUMED_KEY))
    if resumed:
        ended.append(resumed)
    return max(ended) if ended else None


def _said_last(conn, kind: str, task_id: int) -> tuple[str, int, datetime] | None:
    """The run going now, by a mark that changes once it moves on, its process and when it last said anything, or None when
    that isn't known. A board check says something with each board it reads too."""
    row = conn.execute("SELECT started_at, updated_at, pid FROM tasks WHERE id = ?", (task_id,)).fetchone()
    said = row["updated_at"]
    if kind == tasks.SWEEP:
        said = max(said, conn.execute("SELECT MAX(last_run) FROM source_status").fetchone()[0] or "")
    last = _at(said)
    if last is None or not row["pid"]:
        return None
    return f"{task_id} {said}", int(row["pid"]), last


def _looks(conn, check_id: str) -> dict[str, dict[str, Any]]:
    """What earlier looks noted of the runs going then, by mark. One an older Pyrite noted is looked at afresh."""
    runs = json.loads(store.get_meta(conn, f"{SILENT}:{check_id}") or "{}").get("runs")
    return runs if isinstance(runs, dict) else {}


def _silence(conn, check_id: str, mark: str, last: datetime, limit: timedelta, now: datetime) -> tuple[dict[str, Any], bool]:
    """What this look notes of a run going that last said anything then, and whether it's hung: silent past its limit now, and
    at an earlier look long enough ago, both by the time this computer was awake."""
    slept = util.slept()

    def awake_since(then: dict[str, Any]) -> timedelta:
        return now - (_at(then["at"]) or now) - timedelta(seconds=max(0.0, slept - then["slept"]))

    note = _looks(conn, check_id).get(mark)
    if note is None:
        before = store.get_meta(conn, SLEPT)
        asleep = slept - float(before) if before else 0.0
        if asleep < 0:  # It has been started again since that look, and has slept this much since.
            asleep = slept
        note = {"at": _iso(now), "slept": slept, "asleep": min(asleep, max(0.0, (now - last).total_seconds()))}
    first = _at(note["at"]) or now
    past = first - last - timedelta(seconds=note["asleep"]) + awake_since(note) > limit
    if past and "past" not in note:
        note = {**note, "past": {"at": _iso(now), "slept": slept}}
    return note, past and awake_since(note["past"]) >= CONFIRM


def _to_end(pid: int) -> str:
    return f"taskkill /T /F /PID {pid}" if os.name == "nt" else f"kill {pid}"


def _on_a_job(conn, now: datetime) -> dict[str, Any]:
    """Whether a run on one job is hung, which holds up every update for as long as its process is there (#906)."""
    label = LABELS["jobs"]
    looks, runs = {}, []
    for run in inuse.on_a_job(conn):
        looks[run.mark], hung = _silence(conn, "jobs", run.mark, run.since, run.limit, now)
        runs += [run] if hung else []
    if not runs:
        said = "One has gone on past its limit. The next look says whether it's stuck." if any("past" in look for look in looks.values()) \
            else "None has gone on past its limit."
        return {**_found("jobs", label, OK, said), "looks": looks}
    each, stuck = ("its", "it if it's") if len(runs) == 1 else ("their", "any that's")
    said = _join([f"{run.name}, going since {_since(run.since, now)} ({_to_end(run.pid)} in a terminal ends it)"
                  for run in runs])
    return {**_found("jobs", label, WARN, f"Past {each} limit, and updates wait: {said}. End {stuck} stuck, or "
                                          "restart the computer, then start it again.", "silent"),
            "looks": looks}


def _going(conn, check_id: str, label: str, run: dict[str, Any], now: datetime) -> dict[str, Any]:
    """The report on a run going now: hung, at the second look that finds it silent, or in the way of one that was set to
    start. Pyrite never ends one itself, since a silent run may only be slow."""
    since = _since(_at(run["started_at"]), now)
    kind, looks = RUN_KINDS[check_id], {}
    said = _said_last(conn, kind, run["id"])
    if said:
        mark, pid, last = said
        looks[mark], hung = _silence(conn, check_id, mark, last, timedelta(minutes=tasks.STALE_MINUTES[kind]), now)
        if hung:
            return {**_found(check_id, label, WARN, f"Going since {since}, but it has said nothing since {_since(last, now)}, and the "
                                                    f"next can't start. If it's stuck, end process {pid}, with {_to_end(pid)} in a terminal.",
                             "silent"), "looks": looks}
    refused = tasks.refused_while(conn, kind, run["id"])
    if refused:
        found = _found(check_id, label, WARN, f"Going now, since {since}. Another was to start {_when(_at(refused), now)} and "
                                              "didn't, since this one was going.", "refused")
    else:
        found = _found(check_id, label, OK, f"Going now, since {since}.", GOING)
    return {**found, "looks": looks}


def _run(conn, check_id: str, now: datetime, own: dict[str, Any] | None, paused: dict[str, Any] | None) -> dict[str, Any]:
    label = RUN_LABELS[check_id]
    name = "board check" if check_id == "pan" else "daily run"
    kind = RUN_KINDS[check_id]
    if paused is not None:
        until = f"until {paused['until']}" if paused.get("until") else "until you start them again"
        return _found(check_id, label, OFF, f"The daily runs are paused {until}.", "paused")
    latest = tasks.latest(conn).get(kind)
    starts = _starts(conn, check_id)
    last = starts[0] if starts else None
    if latest and latest["state"] == "running":
        return _going(conn, check_id, label, latest, now)
    if kind in tasks.waiting(conn):
        return _found(check_id, label, OK, "Waiting its turn to start.")
    # A failed run is judged by itself until something starts after it ended: `pyrite discover` notes its own start a
    # moment after the pan's, so it's only a later one that counts.
    if latest and latest["state"] == "failed":
        ended = _at(latest["finished_at"]) or _at(latest["started_at"])
        if ended is not None and not any(at > ended for at in starts):
            if latest["stopped"]:
                return _found(check_id, label, WARN, f"The last {name} was stopped {_when(ended, now)}.", "stopped")
            # One that died never got to say so, so no run notification told anyone.
            cause = "failed" if latest["finished_at"] and latest["detail"] != tasks.DIED else "died"
            return _found(check_id, label, FAIL, f"The last {name} failed {_when(ended, now)}.", cause, latest["detail"] or "")
    planned = own.get(check_id) if own is not None else None
    if planned is not None and planned.get("disabled"):
        ran = f"Last ran {_when(last, now)}." if last else "It hasn't run yet."
        return _found(check_id, label, WARN, f"Its scheduled task is turned off, so it won't run by itself. {ran}", "disabled")
    # A run the pause held back counts as if it had started when the pause ended.
    resumed = _pause_ended(conn)
    counted = max((at for at in (last, resumed if resumed and resumed <= now else None) if at), default=None)
    if planned is not None:
        at = str(planned.get("time") or "")
        due = _last_due(at, now)
        if due is not None and (counted is None or counted < due - EARLY):
            # Nor does it count for a time that had passed before the run was set for it (#784).
            since = _at(schedule.seen_since(conn, check_id, at))
            if since is not None and since < due:
                ran = f"Hasn't run since {_since(last, now)}" if last else "Hasn't run yet"
                return _found(check_id, label, FAIL, f"{ran}, though it's set for {at} each day.", "overdue")
            if last is not None:
                return _found(check_id, label, OK, f"Set for {at} each day. Last ran {_when(last, now)}.", "set")
    if last is None:
        return _found(check_id, label, OFF, "Hasn't run yet.", "never")
    fine = _found(check_id, label, OK, f"Last ran {_when(last, now)}.")
    if latest and latest["by_you"] and (ended := _at(latest["finished_at"])) and not any(at > ended for at in starts):
        # No fault, and no sign that one before it is mended either, so nobody is told it's back to normal (#790).
        fine = _found(check_id, label, OK, f"You stopped the last {name} {_when(ended, now)}.", "stopped")
    if planned is not None:
        return fine
    # Not one Pyrite set up, or no scheduler to ask: a run that has been starting most days is taken to be daily, as
    # one set up by hand or with cron would be.
    # Counted back from the last start, so a run that has stopped stays judged daily however long it stays stopped.
    week = {at.astimezone().date() for at in starts if last - at <= timedelta(days=7)}
    if len(week) < REGULAR_DAYS:
        return _found(check_id, label, OFF, f"Not on a daily schedule Pyrite can see. Settings › Daily run sets it up. "
                                            f"Last ran {_when(last, now)}.", "unscheduled")
    if now - (counted or last) > timedelta(days=1) + GRACE:
        return _found(check_id, label, FAIL, f"Hasn't run since {_since(last, now)}, though it had been running daily.", "overdue")
    return fine


def _timer(check_id: str, own: dict[str, Any] | None) -> dict[str, str]:
    """The time a run is set for now, for `record` to note since when: "" for one that isn't set up or is turned off, so
    one turned on again counts from then. Nothing when the scheduler can't say."""
    if own is None:
        return {}
    planned = own.get(check_id) or {}
    return {"timer": "" if planned.get("disabled") else str(planned.get("time") or "")}


def _why_failing(conn, call: sqlite3.Row) -> tuple[str, int | None]:
    """The cause and next step of a failed call, so an overloaded Claude isn't put down to a sign-in (#600), and the failed
    daily run or batch that made it, by its id in `tasks`, or None for any other call, even one while a run went (#618)."""
    from .daily import RUN_KINDS  # Here, since the daily run ends by asking this module for a report.

    if call["kind"] in RUN_KINDS:
        row = conn.execute("SELECT id, problem FROM tasks WHERE ok = 0 AND started_at <= ? AND finished_at >= ? AND problem IS NOT "
                           "NULL ORDER BY id DESC LIMIT 1", (call["ts"], call["ts"])).fetchone()
        problem = json.loads(row["problem"]) if row else {}
        if problem.get("kind") == whyfailed.KIND:
            return whyfailed.short(problem), row["id"]
    return call["why"] or "", None


def _claude(conn, now: datetime) -> dict[str, Any]:
    rows = conn.execute("SELECT ts, ok, kind, why FROM claude_runs WHERE ts >= ? ORDER BY ts DESC, id DESC LIMIT 20",
                        (_iso(now - CLAUDE_WINDOW),)).fetchall()
    failing = 0
    for row in rows:
        if row["ok"]:
            break
        failing += 1
    if not rows:
        # Nothing to judge by, which isn't the same as working again: a problem stays open until a call works.
        return _found("claude", "Claude calls", OFF, "No calls in the last three days.", UNCHECKED)
    if failing:
        known, task = _why_failing(conn, rows[0])
        if known.startswith(whyfailed.SIGNED_OUT) and not signin.look(conn).out:
            return _found("claude", "Claude calls", OK, "You've signed in since the last call, which was refused for that.")
        if failing >= CLAUDE_FAILS:
            return {**_found("claude", "Claude calls", FAIL, f"The last {failing} calls to Claude failed" + (
                f": {known}" if known else ". Settings › Claude Code says whether it's signed in."), "failing"), "task": task}
        return {**_found("claude", "Claude calls", WARN, f"The last {'call' if failing == 1 else f'{failing} calls'} to "
                                                      f"Claude failed{f': {known}' if known else '.'}", "failing"), "task": task}
    return _found("claude", "Claude calls", OK, f"The last call worked, {_when(_at(rows[0]['ts']), now)}.")


def _boards(conn, cfg: dict[str, Any], now: datetime) -> dict[str, Any]:
    if not cfg:  # A run whose search.toml couldn't be read watches with none, which is no word on the boards.
        return _found("boards", "Job boards", OFF, "search.toml couldn't be read, so which boards you watch isn't known.", UNCHECKED)
    rows = [row for row in watched_status(conn, cfg) if row.get("state")]  # Mail's row has none.
    new = [] if store.IS_EXAMPLE else unread_boards(conn, cfg)
    count = len(rows) + len(new)
    if not rows:
        return _found("boards", "Job boards", OFF, "The boards you watch haven't been read yet." if new else "No job boards are watched yet.")
    since, week = now - timedelta(days=BOARD_DAYS), now - timedelta(days=7)
    read = stuck = mute = never = 0
    idle = len(new)
    for row in rows:
        tried, last_ok = _at(row["last_run"]), _at(row["last_ok"])
        # One whose list was read, failing only since it gave none of its postings' texts (discover.board_verdict).
        listed = row["state"] == "failing" and bool(row["missed"]) and tried is not None and tried >= since
        read += listed or (last_ok is not None and last_ok >= since)
        if last_ok is not None and last_ok >= since:
            continue
        if row["state"] != "failing" or tried is None or tried < week:
            idle += 1
        elif last_ok is not None or (first := _at(row["tracked_since"])) is None or first < since:
            # One first read lately that has given no posting's text yet has a day or two, as any other.
            mute += listed
            # One never read, not even its list, has no last time to count the days from.
            unlisted = not listed and last_ok is None and _at(row["tracked_since"]) is None
            never += unlisted
            stuck += not listed and not unlisted
    if stuck or mute or never:
        said = [f"{stuck} of {count} job boards haven't been read for {BOARD_DAYS} days." if stuck else "",
                f"{mute} of {count} job boards gave no text for any posting that fits in the last {BOARD_DAYS} days." if mute else "",
                f"{never} of {count} job boards couldn't be read yet." if never else "",
                "The Sources tab says why."]
        return _found("boards", "Job boards", FAIL if stuck + mute + never == len(rows) else WARN, " ".join(filter(None, said)), "unread")
    if not read:  # Nothing to judge by, as with no calls to Claude.
        return _found("boards", "Job boards", OFF, f"No job board has been read in the last {BOARD_DAYS} days"
                      f"{', or tried' if idle == count else ''}.", UNCHECKED)
    return _found("boards", "Job boards", OK, f"{'All' if read == count else f'{read} of'} {count} read in the last {BOARD_DAYS} days."
                  + (f" {idle} not tried in that time." if idle else ""))


def _mail(conn, cfg: dict[str, Any], now: datetime, paused: dict[str, Any] | None) -> dict[str, Any]:
    if doctor.mail_check(cfg).get("ok") is None:
        return _found("mail", "Mail", OFF, "Reply detection isn't set up.")
    if paused is not None:
        return _found("mail", "Mail", OFF, "Paused with the daily runs.", "paused")
    source = str((cfg.get("inbox") or {}).get("source", "imap"))
    key = "inbox:gmail" if source == "gmail" else inbox.SOURCE_KEY
    row = conn.execute("SELECT last_ok, last_error FROM source_status WHERE source_key = ?", (key,)).fetchone()
    last_ok = _at(row["last_ok"]) if row else None
    if last_ok is not None and now - last_ok <= timedelta(days=MAIL_DAYS):
        return _found("mail", "Mail", OK, f"Last read {_when(last_ok, now)}.")
    trouble = (row["last_error"] or "").strip() if row else ""
    if last_ok is None and not trouble:
        return _found("mail", "Mail", OFF, "Not read yet.", "never")
    said = f"Not read since {_since(last_ok, now)}." if last_ok else "Not read yet: the last check failed."
    return _found("mail", "Mail", WARN, said, "unread", trouble)


def _backup(root: Path, now: datetime, paused: dict[str, Any] | None, cfg: dict[str, Any]) -> dict[str, Any]:
    failed = backup.daily_failed(root)
    if failed:
        return _found("backup", "Backups", WARN, f"The last daily backup failed: {failed}", "failed")
    made, ahead = backup.latest(root, now), backup.dated_ahead(root, now)
    dated = datetime.fromisoformat(ahead["at"]) if ahead else None
    if dated and dated - now <= backup.AHEAD:
        made, dated = made or dated, None
    if made is None and dated is None:
        return _found("backup", "Backups", WARN, "There's no backup yet. Back up now, in Profile › Workspace and backup, makes one.", "none")
    days = PAUSED_BACKUP_DAYS if paused is not None else BACKUP_DAYS
    if made and now - made > timedelta(days=days):
        return _found("backup", "Backups", WARN, f"The newest backup is from {_since(made, now)}.", "old")
    second = secondcopy.behind(root, cfg, now)
    if second:
        return _found("backup", "Backups", WARN, second, "second")
    if ahead and dated:
        return _found("backup", "Backups", WARN, f"data/backups has a copy dated {dated:%b} {dated.day}, {dated.year}, ahead of this "
                      f"computer's clock: {ahead['name']}. If the clock is right, back up now, then move that copy to another folder.", "ahead")
    return _found("backup", "Backups", OK, f"The newest is from {_since(made, now)}.")


def _disk(root: Path) -> dict[str, Any]:
    free = shutil.disk_usage(root).free
    said = f"{free / 2**30:.1f} GB free" if free >= 2**30 else f"{free / 2**20:.0f} MB free"
    if free < DISK_FAIL:
        return _found("disk", "Disk", FAIL, f"Only {said} where the workspace is. Pyrite stops writing when it's full.", "low")
    if free < DISK_WARN:
        return _found("disk", "Disk", WARN, f"Only {said} where the workspace is.", "low")
    return _found("disk", "Disk", OK, f"{said} where the workspace is.")


def _database(conn, deep: bool) -> dict[str, Any]:
    if not deep:
        return _found("database", "Database", OFF, "Checked by `pyrite health --deep`, which reads the whole file.", UNCHECKED)
    said = [str(row[0]) for row in conn.execute("PRAGMA quick_check").fetchall()]
    if said == ["ok"]:
        return _found("database", "Database", OK, "SQLite's quick check found nothing wrong.")
    return _found("database", "Database", FAIL, "SQLite's quick check found damage. Profile › Workspace and backup can put back a "
                                                "backup.", "damaged", "; ".join(said[:5]))


CHECKS = ("pan", "run", "jobs", "claude", "boards", "mail", "backup", "disk", "database")
LABELS = {**RUN_LABELS, "jobs": "Runs on one job", "claude": "Claude calls", "boards": "Job boards", "mail": "Mail", "backup": "Backups",
          "disk": "Disk", "database": "Database"}


def report(conn, cfg: dict[str, Any], now: datetime | None = None, deep: bool = False, root: Path | None = None) -> dict[str, Any]:
    """Every check, and the worst state among them. Reads only. A check that breaks is reported as a warning about
    itself, never raised, so one can't hide the rest."""
    now = now or datetime.now(UTC)
    root = root or store.ROOT
    paused = interviews.paused(conn)
    own = _own_tasks()
    makers: dict[str, Callable[[], dict[str, Any]]] = {
        "pan": lambda: {**_run(conn, "pan", now, own, paused), **_timer("pan", own)},
        "run": lambda: {**_run(conn, "run", now, own, paused), **_timer("run", own)},
        "jobs": lambda: _on_a_job(conn, now),
        "claude": lambda: _claude(conn, now),
        "boards": lambda: _boards(conn, cfg, now),
        "mail": lambda: _mail(conn, cfg, now, paused),
        "backup": lambda: _backup(root, now, paused, cfg),
        "disk": lambda: _disk(root),
        "database": lambda: _database(conn, deep),
    }
    checks = []
    for check_id in CHECKS:
        try:
            checks.append(makers[check_id]())
        except Exception as err:
            checks.append(_found(check_id, LABELS[check_id], WARN, f"This check couldn't run: {err}", "broken"))
    worst = max((c["state"] for c in checks), key=lambda state: RANK[state], default=OK)
    return {"state": OK if worst == OFF else worst, "checked_at": _iso(now), "checks": checks}


# What `pyrite health` exits with when it couldn't check at all, so a monitor doesn't take it for a warning.
BROKEN = 3


def exit_code(found: dict[str, Any]) -> int:
    """For `pyrite health`, and any monitor that runs it: 0 when nothing fails or warns, 1 for a warning, 2 for a failure."""
    return RANK[found["state"]]


# ---- incidents ----

def _open(conn) -> dict[str, sqlite3.Row]:
    return {row["check_id"]: row for row in conn.execute("SELECT * FROM health_incidents WHERE resolved_at IS NULL")}


def record(conn, found: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Open an incident for each check gone wrong, and resolve each that's right again. Returns the failures no one
    has been told about yet, for `alert`, and the checks working again that someone was. A check turned off, by a pause
    or a schedule taken away, resolves its incident without calling it fixed. The caller commits."""
    ts = found["checked_at"]
    open_now = _open(conn)
    store.set_meta(conn, SLEPT, str(util.slept()))
    recovered = []
    for check in found["checks"]:
        if check.get("looks", {}) != _looks(conn, check["id"]) and check["cause"] != "broken":
            store.set_meta(conn, f"{SILENT}:{check['id']}", json.dumps({"runs": check.get("looks", {})}))
        if "timer" in check:
            since = schedule.seen_since(conn, check["id"], check["timer"])
            if since is None or since > ts:  # Dated ahead, it was noted while the clock was wrong.
                schedule.note_seen(conn, check["id"], check["timer"], ts)
        row = open_now.get(check["id"])
        if check["state"] in (WARN, FAIL):
            if row is None:
                conn.execute("INSERT OR IGNORE INTO health_incidents (check_id, state, opened_at, detail) VALUES (?, ?, ?, ?)",
                             (check["id"], check["state"], ts, check["detail"]))
            elif row["state"] != check["state"] or row["detail"] != check["detail"]:
                conn.execute("UPDATE health_incidents SET state = ?, detail = ? WHERE id = ?",
                             (check["state"], check["detail"], row["id"]))
        elif row is not None and check["cause"] != UNCHECKED and not (check["cause"] == GOING and row["notified_at"]):
            conn.execute("UPDATE health_incidents SET resolved_at = ? WHERE id = ?", (ts, row["id"]))
            if row["notified_at"] and check["state"] == OK and check["cause"] not in ("set", "stopped"):  # It hasn't run in full again yet.
                recovered.append(check)
    # Each failure open and untold: a new one, one a warning turned into, and one a notification couldn't show
    # before. An overdue run waits until it has been overdue a while, since a computer that has just woken starts it.
    still = _open(conn)
    now = _at(ts) or datetime.now(UTC)
    failed = []
    for check in found["checks"]:
        row = still.get(check["id"])
        if check["state"] != FAIL or row is None or row["notified_at"]:
            continue
        opened = _at(row["opened_at"]) or now
        if check["cause"] == "overdue" and now - opened < CONFIRM:
            continue
        failed.append(check)
    return {"failed": failed, "recovered": recovered}


def _said(check: dict[str, Any]) -> str:
    said = SAID.get(check["id"], check["label"].lower())
    return said.get(check["cause"], next(iter(said.values()))) if isinstance(said, dict) else said


def _join(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


def alerts_on(cfg: dict[str, Any]) -> bool:
    return not store.IS_EXAMPLE and (cfg.get("dashboard") or {}).get(SWITCH) is not False


def cant_open(run: str) -> None:
    """Tell of a scheduled run that couldn't use the database, which can keep neither the failure nor that it was told, so
    each one tells (#797). Never raises."""
    try:
        cfg = store.read_config(store.ROOT / "profile" / "search.toml")
    except (OSError, store.ConfigError):
        cfg = {}
    try:
        if alerts_on(cfg):
            said = f"The {run} couldn't use Pyrite's database."
            notify.send("Pyrite needs a look", f"{said} {OPEN}", said)
    except Exception:
        pass


def _mark(conn, checks: list[dict[str, Any]], ts: str) -> None:
    for check in checks:
        conn.execute("UPDATE health_incidents SET notified_at = ? WHERE check_id = ? AND resolved_at IS NULL", (ts, check["id"]))


def _sign_in_said(conn, check: dict[str, Any]) -> bool:
    """Whether a failure is Claude being signed out, which the notification to sign in has told of already."""
    if check["id"] == "run":
        why = (tasks.latest(conn).get(tasks.CLAUDE) or {}).get("problem") or {}
        signed_out = check["cause"] == "failed" and why.get("cause") == "signin"
    else:
        signed_out = check["id"] == "claude" and whyfailed.SIGNED_OUT in check["detail"]
    return signed_out and signin.told(conn)


def alert(conn, cfg: dict[str, Any], changes: dict[str, list[dict[str, Any]]], ts: str) -> None:
    """One notification for what newly failed, and one for what's working again that someone was told had broken.
    Neither says why, which can name an employer: the dashboard does. The caller commits."""
    if not alerts_on(cfg):
        return
    from .notices import enabled

    # Only a run that ended by itself and failed was announced by its own notification, so only that one is skipped.
    told = [c for c in changes["failed"] if c["id"] in RUN_KINDS and c["cause"] == "failed" and enabled(cfg, "run")]
    _mark(conn, told, ts)  # The run's own notification said so when it failed.
    fresh = [c for c in changes["failed"] if c not in told and not _sign_in_said(conn, c)]
    if fresh:
        text = _join([_said(c) for c in fresh])
        text = f"{text[0].upper()}{text[1:]}."
        if notify.send("Pyrite needs a look", f"{text} {OPEN}", text, about=[c["id"] for c in fresh]):
            _mark(conn, fresh, ts)
    if changes["recovered"]:
        text = f"{_join([c['label'] for c in changes['recovered']])}: back to normal."
        notify.send("Pyrite is working again", text, text, about=[c["id"] for c in changes["recovered"]])


def watch(conn, cfg: dict[str, Any], now: datetime | None = None, root: Path | None = None) -> None:
    """Check, keep the incidents and alert, never from the demo. Nothing that goes wrong here may stop the caller."""
    if store.IS_EXAMPLE:
        return
    try:
        found = report(conn, cfg, now=now, root=root)
        _lock(conn)
        changes = record(conn, found)
        alert(conn, cfg, changes, found["checked_at"])
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except sqlite3.Error:
            pass


def watch_now(conn, cfg: dict[str, Any], deep: bool = False) -> dict[str, Any]:
    """For `pyrite health`: the report, kept and alerted on as `watch` would, outside the demo. A report that couldn't
    be kept, as when another run holds the database, is still returned, with why under "unrecorded"."""
    found = report(conn, cfg, deep=deep)
    if not store.IS_EXAMPLE:
        try:
            _lock(conn)
            changes = record(conn, found)
            alert(conn, cfg, changes, found["checked_at"])
            conn.commit()
        except sqlite3.Error as err:
            conn.rollback()
            found["unrecorded"] = str(err)
            # Another run holding the database is nothing wrong. Anything else, such as a damaged file, is.
            found["broken"] = not store.busy(err)
    return found


def _lock(conn) -> None:
    """Take the write lock before reading the open incidents, so the dashboard and a run ending at the same moment, in
    two processes, can't both find none open and both alert."""
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")


def view(conn, cfg: dict[str, Any], now: datetime | None = None, root: Path | None = None) -> dict[str, Any]:
    """The report for the dashboard, each problem with when its incident opened. Reads only, and never raises: the page
    must load even when this can't say."""
    if store.IS_EXAMPLE:
        # The demo can't back up, schedule or save, so a check would only nag about what it can't do.
        return {"state": OK, "checked_at": _iso(now or datetime.now(UTC)), "checks": [], "demo": True}
    try:
        found = report(conn, cfg, now=now, root=root)
        open_now = _open(conn)
    except Exception as err:
        return {"state": OK, "checked_at": _iso(now or datetime.now(UTC)), "checks": [], "error": str(err)}
    for check in found["checks"]:
        check.pop("looks", None)  # For the next look, not the page.
        row = open_now.get(check["id"])
        check["since"] = row["opened_at"] if row and check["state"] in (WARN, FAIL) else None
    return found


def history(conn, limit: int = 20) -> list[dict[str, Any]]:
    """The latest incidents, newest first, each with how many minutes it lasted (None while open)."""
    rows = conn.execute("SELECT * FROM health_incidents ORDER BY opened_at DESC, id DESC LIMIT ?", (limit,)).fetchall()
    found = []
    for row in rows:
        opened, resolved = _at(row["opened_at"]), _at(row["resolved_at"])
        minutes = round((resolved - opened).total_seconds() / 60) if opened and resolved else None
        found.append({"check_id": row["check_id"], "label": LABELS.get(row["check_id"], row["check_id"]),
                      "state": row["state"], "opened_at": row["opened_at"], "resolved_at": row["resolved_at"],
                      "minutes": minutes, "detail": row["detail"], "notified": bool(row["notified_at"])})
    return found
