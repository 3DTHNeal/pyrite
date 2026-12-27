"""Runs you start yourself, from the dashboard or the command line: a sweep, the Claude run, a tailoring batch, a
generic resume, the AI usage review, a check of drafts again, or a rescore.

Each runs in its own process, one of each kind at a time, and reports its progress through the
`tasks` table so the dashboard can show it. The Claude run, the tailoring batch, a generic resume
and the AI usage review all have Claude write, so only one of those goes at a time. A check of drafts (recheck.py)
takes turns with the two that write applications, unless Pyrite started it by itself. A rescore is done where it was asked
for, in a few seconds, and goes beside no other run.
"""
import hashlib
import json
import os
import sqlite3
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from datetime import UTC, datetime, timedelta
from typing import Any

from . import backup, claude_code, confirm, confirmed, discover, doctor, drafthold, launch, mail, notices, runstop, secondcopy, store, util, words
from .claude_code import find_claude, sign_in_help
from .store import IS_EXAMPLE, ROOT, ConfigError, get_meta, log_event, now, read_config, set_meta, source_text

SWEEP, CLAUDE, TAILOR, GENERIC, AI_USAGE, CHECK = "sweep", "claude", "tailor", "generic", "ai_usage", "check"
# The check of ready drafts that Pyrite starts by itself (recheck.by_itself), which builds nothing. It waits for no run and
# no run waits for it, and an update, a restart or Put back stops it (recheck_aside), so it's never what's "going" (#813).
RECHECK = "recheck"
# Your filters applied again to the prospects, by `pyrite rescore` or Rescore now (#815). A board check's own is part of it.
RESCORE = "rescore"
LABELS = {SWEEP: "board check", CLAUDE: "Claude run", TAILOR: "tailoring batch", GENERIC: "generic resume", AI_USAGE: "AI usage review",
          CHECK: "check of your drafts", RECHECK: "check of your ready drafts", RESCORE: "rescore"}
WRITERS = (CLAUDE, TAILOR, GENERIC, AI_USAGE)  # all have Claude write, so they take turns
# The writers that write from your fact bank, so can't start while it's the example's or blank. The AI usage review
# writes from the evidence alone, and writes under profile/, so it only takes turns with them.
FROM_FACTS = (CLAUDE, TAILOR, GENERIC)
DRAFTERS = (CLAUDE, TAILOR, CHECK)  # all write or judge the drafts under applications/, so they take turns too
# With no word from a run for this long, when its worker's process can't be told apart from another, it must have
# died, for instance when the PC restarted.
# The Claude run and the tailoring batch say what they're doing before every step, and the longest step is one Claude
# run or one build of the documents (five minutes at most), so their limit is that step with room to spare. A limit
# for a whole job would let a long tailoring job look dead while it still writes, and a second writer start beside it.
STEP_MINUTES = claude_code.ASK_MINUTES + 10
STALE_MINUTES = {SWEEP: 60, CLAUDE: STEP_MINUTES, TAILOR: STEP_MINUTES, GENERIC: STEP_MINUTES, AI_USAGE: STEP_MINUTES,
                 CHECK: STEP_MINUTES, RECHECK: STEP_MINUTES, RESCORE: STEP_MINUTES}
# How long `pyrite run`, as the daily run's timer starts it, waits for a pan or a tailoring batch before it gives up for
# the day, and how often it looks. A pan takes minutes; a long tailoring batch can take an hour or more.
WAIT_MINUTES = 120
WAIT_SECONDS = 30
# How long it waits for today's board check to start when one looks due, as when the two timers catch up together after the
# computer was asleep and the pan's random delay puts it after the run's. Then it goes ahead without it.
PAN_GRACE_MINUTES = 15
# The runs with a Stop on the dashboard (#790), and what it says once pressed. The longest step is one call to Claude.
STOPPABLE = (SWEEP, CLAUDE, TAILOR)
STOPPING = f"Stopping once this step is done. A step with Claude can take up to {claude_code.ASK_MINUTES} minutes."
DIED = "The run stopped without finishing."
STOPPED = "The run was stopped before it finished, and so was the Claude run it had going."
REFUSED = "run_refused"
CHECK_STOPPED = "It was stopped before it finished."


def _minutes_since(iso: str) -> float:
    return (datetime.now(UTC) - datetime.fromisoformat(iso)).total_seconds() / 60


def _alive(pid: int) -> bool:
    """Whether a process with this id is running on this computer."""
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return kernel32.GetLastError() == 5  # Access denied: it's there, as someone else's.
        code = ctypes.c_ulong()
        try:
            return bool(kernel32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True  # Someone else's, so it can't be signalled, but it's there.
    return True


# Runs found dead, by their id, start and worker, so the dashboard, which asks every few seconds, asks the system
# about each once. A process that has ended never comes back.
_dead: set[tuple[int, str, str]] = set()


def _died(row) -> bool:
    """Whether a run with no finish has stopped. Its worker's process says, once it has recorded one and when it
    started: gone, or another process at its id, means dead, even moments after its last word, and still there means
    still going, even after a laptop slept through an hour of it. A worker that couldn't record when it started, as
    under an older Pyrite, is dead once gone, or once it's been silent too long, since its id may be another's by then."""
    if not row["pid_started"] and util.time_is_up(row["updated_at"], STALE_MINUTES.get(row["kind"], 60)):
        return True
    if not row["pid"]:
        return False  # Not started yet.
    key = (row["id"], row["started_at"], f"{row['pid']} {row['pid_started']}")
    if key not in _dead:
        pid = int(row["pid"])
        gone = launch.process_started(pid) != row["pid_started"] if row["pid_started"] else not _alive(pid)
        if gone:
            _dead.add(key)
    return key in _dead


def _problem(row) -> dict[str, Any] | None:
    """What stopped a failed run, in a form the dashboard can act on, when the run said."""
    try:
        found = json.loads(row["problem"]) if row["problem"] else None
    except ValueError:
        return None
    return found if isinstance(found, dict) else None


def latest(conn) -> dict[str, dict[str, Any]]:
    """The latest run of each kind, by kind: its state, when it started and what it last said.

    A failed run you've cleared, by saying the profile change that stopped it was yours, is "cleared" rather than
    "failed", so it no longer counts as a problem. One you stopped is "done", with `by_you`: it did what you asked of it.
    `stoppable` is whether Stop would reach a run, and `stopping` what to say of one that you've asked."""
    rows = conn.execute("SELECT * FROM tasks WHERE id IN (SELECT MAX(id) FROM tasks GROUP BY kind)").fetchall()
    found = {}
    for row in rows:
        state, detail = "running", row["detail"]
        if row["finished_at"]:
            state = "done" if row["ok"] else "cleared" if row["cleared_at"] else "failed"
        elif _died(row):
            state, detail = "failed", DIED
        can_stop = state == "running" and row["kind"] in STOPPABLE
        stopping = can_stop and runstop.path(row["id"], row["started_at"]).exists()
        found[row["kind"]] = {"id": row["id"], "state": state, "started_at": row["started_at"],
                              "finished_at": row["finished_at"], "detail": detail, "problem": _problem(row),
                              "cleared_at": row["cleared_at"], "stopped": state == "failed" and detail in (STOPPED, CHECK_STOPPED),
                              "by_you": state == "done" and (_problem(row) or {}).get("kind") == runstop.KIND,
                              "stoppable": can_stop and not stopping, "stopping": STOPPING if stopping else ""}
    return found


def stop(conn, task_id: Any) -> None:
    """Ask a run to stop once the step it's on is done (#790). It writes nothing to the database, which the run may be
    holding. Raises ValueError, to say to the person."""
    runs = {kind: run for kind, run in latest(conn).items() if run["state"] == "running" and kind in STOPPABLE}
    run = next((run for run in runs.values() if run["id"] == task_id and not isinstance(task_id, bool)), None)
    if run is None:
        raise ValueError("That run has ended already.")
    try:
        runstop.ask(run["id"], run["started_at"], [runstop.path(other["id"], other["started_at"]) for other in runs.values()])
    except OSError as err:
        raise ValueError(f"The run couldn't be asked to stop: {err.strerror or type(err).__name__}. It goes on.") from err


def accept_profile_change(conn, task_id: int, request_id=None, code=None) -> str:
    """Say the profile change that stopped this writing run was yours. That one warning clears, and the job whose draft
    went back keeps on its timeline that you said so. No file changes here, so this changes nothing a draft may say:
    the files under profile/ already decide that. Returns the run's kind, so it can be started again.

    A line that appeared under "Confirmed lines", which the dashboard didn't write, needs the code the dashboard asks
    before it writes one (confirm.require_for), since only that shows a person confirmed it, not an agent (#434)."""
    row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    problem = _problem(row) if row else None
    newest = conn.execute("SELECT MAX(id) FROM tasks WHERE kind = ?", (row["kind"],)).fetchone()[0] if row else None
    if (not problem or problem.get("kind") != claude_code.PROFILE_CHANGED or row["ok"] or row["cleared_at"]
            or newest != task_id):
        raise ValueError("That warning isn't showing any more: it was cleared already, or a newer run took its place.")
    lines, facts = _unconfirmed_lines(conn, row, problem)
    if lines:
        # The code is for this warning and facts.md as it is now, so it can't be spent on any other.
        what = json.dumps({"accept": task_id, "facts": hashlib.sha256(facts.encode()).hexdigest(), "lines": lines})
        confirm.require_for([confirm.confirmed_line(line) for line in lines], what, request_id, code)
    conn.execute("UPDATE tasks SET cleared_at = ? WHERE id = ?", (now(), task_id))
    job_id, files = problem.get("job_id"), [str(path) for path in problem.get("files") or ()]
    if isinstance(job_id, int) and conn.execute("SELECT 1 FROM jobs WHERE id = ?", (job_id,)).fetchone():
        log_event(conn, job_id, "profile_change_accepted",
                  f"You said the change to {claude_code.some(files) or 'profile/'} that stopped the {LABELS[row['kind']]} "
                  "was yours.")
    conn.commit()
    return row["kind"]


# The latest lines confirmed in a generic resume, each with when, since no job's timeline says so.
GENERIC_CONFIRMED = "generic_confirmed"
GENERIC_KEPT = 20


def note_generic_confirmed(conn, line: str) -> None:
    kept = json.loads(get_meta(conn, GENERIC_CONFIRMED) or "[]")
    set_meta(conn, GENERIC_CONFIRMED, json.dumps([*kept, [now(), line]][-GENERIC_KEPT:], ensure_ascii=False))


def _unconfirmed_lines(conn, row, problem: dict[str, Any]) -> tuple[list[str], str]:
    """The lines that appeared under "Confirmed lines" while this run wrote, that facts.md still confirms and that the
    dashboard didn't write since the run began, after its code; and facts.md's text, as read for that."""
    from .checks import FACTS_FILE  # Here, since checks reaches much of Pyrite.
    from .drafts import CONFIRMED  # Here, since drafts needs this module.

    said = [line for line in problem.get("confirmed") or () if isinstance(line, str)]
    if not said:
        return [], ""
    text = source_text(ROOT / FACTS_FILE)  # One that can't be read is refused, never read as confirming nothing (#838).
    held = confirmed.lines(confirmed.keys(text))  # Whatever place each was confirmed at (#433).
    marker = f"“{confirmed.TITLE}”: "
    written = {confirmed.key(detail.partition(marker)[2]) for (detail,) in conn.execute(
        "SELECT detail FROM events WHERE kind = ? AND ts >= ?", (CONFIRMED, row["started_at"])) if marker in detail}
    # One confirmed in a generic resume has no job's timeline to be on (#839).
    written |= {confirmed.key(line) for ts, line in json.loads(get_meta(conn, GENERIC_CONFIRMED) or "[]") if ts >= row["started_at"]}
    return [line for line in said if confirmed.key(line) in held and confirmed.key(line) not in written], text


def _scheduled_sweep_running(conn) -> bool:
    """A sweep with no row in `tasks` of its own, as `pyrite discover` starts. A row in `runs` started while the latest
    pan in `tasks` went is that pan's, so once that pan has ended, stopped or died, its row counts for nothing, even if
    it was left open."""
    row = conn.execute("SELECT id, started_at, finished_at FROM runs ORDER BY id DESC LIMIT 1").fetchone()
    if not row or row["finished_at"]:
        return False
    note = json.loads(store.get_meta(conn, discover.RUN_PROCESS) or "{}")
    there = drafthold.there(note) if note.get("run") == row["id"] else None
    if there is False or (there is None and util.time_is_up(row["started_at"], STALE_MINUTES[SWEEP])):
        return False
    pan = latest(conn).get(SWEEP)
    return not (pan and pan["state"] != "running"
                and pan["started_at"] <= row["started_at"] <= (pan["finished_at"] or row["started_at"]))


def going(conn) -> str | None:
    """The run going now, by its label, or None. A pan the timer started counts too, and a RECHECK never does."""
    for kind, run in latest(conn).items():
        if run["state"] == "running" and kind != RECHECK:
            return LABELS.get(kind, kind)
    return LABELS[SWEEP] if _scheduled_sweep_running(conn) else None


def _facts_still_example() -> bool:
    """A workspace copied from the example and not yet made yours. A Claude run there spends usage on a fictional candidate."""
    return "profile/facts.md" in doctor.still_example(ROOT)


def _config() -> dict[str, Any]:
    """search.toml as it reads now, or nothing while it's missing or can't be read, which is reported on its own."""
    try:
        return read_config(ROOT / "profile" / "search.toml")
    except (OSError, ConfigError):
        return {}


def not_ready(kind: str) -> str | None:
    """Why this kind of run can't start in this workspace at all, whatever else is going on. The dashboard disables
    the run's button with this as its reason, rather than asking to spend your Claude plan and then refusing."""
    if kind == RESCORE:
        return "This is the demo, so its prospects can't be scored again." if store.IS_EXAMPLE else None
    if IS_EXAMPLE:
        if kind == SWEEP:
            return "The demo doesn't read real job boards. In your own workspace, this reads them and checks your mail."
        if kind == TAILOR:
            return "The demo doesn't run Claude. In your own workspace, this writes every draft waiting under Being tailored."
        if kind == GENERIC:
            return "The demo doesn't run Claude. In your own workspace, this writes a generic resume."
        if kind in (CHECK, RECHECK):
            return "The demo doesn't rebuild documents."
        if kind == AI_USAGE:
            return "The demo doesn't run Claude. In your own workspace, this reviews how you use AI from the evidence you gather."
        return "The demo doesn't run Claude. In your own workspace, this judges new postings and tailors resumes."
    if kind == AI_USAGE:
        from . import aiusage  # Here, since it reads the checker's rules.

        return aiusage.evidence_problem()
    if kind in FROM_FACTS and _facts_still_example():
        return ("profile/facts.md is still the fictional example's, so Claude would judge and write for someone else. "
                "Make it yours first: `pyrite doctor` lists what else is left.")
    if kind in FROM_FACTS and "profile/facts.md" in doctor.still_blank(ROOT):
        return ("profile/facts.md is still blank, so Claude has nothing true to write from. Fill it in first: "
                "`pyrite doctor` lists what else is left.")
    if kind in FROM_FACTS and (unread := store.unread_sources(_config())):
        return next(iter(unread.values()))  # Nothing is judged or written against half a fact bank (#767).
    if kind in FROM_FACTS:
        unwritten = doctor.not_written_yet(ROOT, _config())
        if unwritten:
            return f"{unwritten['what']} {unwritten['fix']}"
    return None


def _turns_with(kind: str) -> list[str]:
    """The kinds of run this one never goes beside, in the order they're looked for."""
    if kind == RECHECK:
        return []  # It waits for no run, and no run waits for it.
    return [other for other in LABELS if other not in (kind, RECHECK)
            and (RESCORE in (kind, other) or any(kind in group and other in group for group in (WRITERS, DRAFTERS)))]


def refusal(conn, kind: str) -> str | None:
    """Why this run can't start right now, if there's a reason."""
    if kind not in LABELS:
        return "Unknown kind of run."
    why = not_ready(kind)
    if why:
        return why
    if kind == RESCORE:
        from . import inuse  # Here, since it reaches the runs on one job, and through them this module.

        busy = inuse.going(conn)
        if busy:
            return f"{busy}, and a rescore could leave out a prospect it's working on. Rescore once it's done."
    running ={name for name, run in latest(conn).items() if run["state"] == "running"}
    if kind in running or (kind == SWEEP and _scheduled_sweep_running(conn)):
        return f"A {LABELS[kind]} is already going."
    if kind == RECHECK and held_aside(conn):
        return "Pyrite is being updated or restarted, or a backup is being put back. Your ready drafts are checked after it."
    for other in _turns_with(kind):
        if other in running:
            if CHECK in (kind, other) or other == RESCORE:
                return f"A {LABELS[other]} is already going. {'Check these again' if kind == CHECK else 'Start this'} once it's done."
            if {kind, other} - {CLAUDE, TAILOR}:
                return (f"A {LABELS[other]} is already going, and only one run that has Claude write goes at a time. "
                        "Start this once it's done.")
            return f"A {LABELS[other]} is already going, and both write drafts, so this waits for it."
    return None


def args_of(conn, task_id: int) -> str | None:
    """What a run was asked for, such as a generic resume's lean, so starting it again asks for the same."""
    row = conn.execute("SELECT args FROM tasks WHERE id = ?", (task_id,)).fetchone()
    return row["args"] if row else None


def in_the_way(conn, kind: str) -> str | None:
    """What the daily run waits for before it starts, by its label: the other writing run, since the two take turns,
    or a pan, so the run judges this morning's postings rather than yesterday's, as after a late wake when the two
    timers start together. A pan the timer started counts too."""
    if kind not in WRITERS:
        return None
    running = {name for name, run in latest(conn).items() if run["state"] == "running"}
    for other in _turns_with(kind):
        if other in running:
            return LABELS[other]
    if SWEEP in running or _scheduled_sweep_running(conn):
        return LABELS[SWEEP]
    return None


def pan_due(conn, moment: datetime | None = None) -> bool:
    """Whether today's pan looks yet to come: a pan started on one of the last three days, none has started today,
    and it's past the time of day the earliest of those started. A run started by hand in the night, before the
    pan's time, doesn't wait for it."""
    moment = (moment or datetime.now(UTC)).astimezone()
    starts = []
    for (started,) in conn.execute("SELECT started_at FROM (SELECT started_at FROM tasks WHERE kind = ? ORDER BY id DESC "
                                   "LIMIT 20) UNION ALL SELECT started_at FROM (SELECT started_at FROM runs ORDER BY id "
                                   "DESC LIMIT 20)", (SWEEP,)):
        try:
            at = datetime.fromisoformat(started)
        except (TypeError, ValueError):
            continue
        at = (at if at.tzinfo else at.replace(tzinfo=UTC)).astimezone()
        if moment - timedelta(days=3) <= at <= moment:
            starts.append(at)
    if not starts or any(at.date() == moment.date() for at in starts):
        return False
    return moment.time() >= min(at.time() for at in starts)


# A scheduled run waiting its turn notes it in `meta` under this and its kind, so the dashboard can say so rather than
# look as if it never started (#345). "due" stands for a pan that looks due to start.
WAITING = "waiting:"
DUE = "due"


def _wait_key(kind: str) -> str:
    """This process's note for its run of `kind`, apart from another's, as a run started by hand beside the timer's."""
    return f"{WAITING}{kind}:{os.getpid()}"


def _note_wait(conn, kind: str, behind: str | None) -> None:
    """Note that this process's run of `kind` waits behind `behind`, by its label, or that it no longer waits (None).
    Only for the dashboard, so a database another write holds past the wait, as a pan's rescore can, leaves the note
    unwritten rather than stop the run (#358)."""
    try:
        _write_wait(conn, kind, behind)
    except sqlite3.OperationalError as err:
        if not store.busy(err):
            raise
        with suppress(sqlite3.Error):
            conn.rollback()


def _write_wait(conn, kind: str, behind: str | None) -> None:
    key = _wait_key(kind)
    if behind is None:
        conn.execute("DELETE FROM meta WHERE key = ?", (key,))
    else:
        pid = os.getpid()
        note = {"behind": behind, "since": now(), "pid": pid, "pid_started": launch.process_started(pid)}
        found = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        with suppress(ValueError, TypeError, KeyError):
            before = json.loads(found[0]) if found else {}
            if before.get("pid_started") == note["pid_started"]:
                note["since"] = before["since"]  # The same wait, now behind something else.
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, json.dumps(note)))
    conn.commit()


def waiting(conn) -> dict[str, dict[str, Any]]:
    """The scheduled runs waiting their turn now, by kind: what each waits behind, since when, and that in words. One
    whose process has ended, as when the computer restarted while it waited, isn't, and as for a run, a process that
    couldn't say when it started counts while one has its id."""
    found = {}
    for key, value in conn.execute("SELECT key, value FROM meta WHERE key LIKE ? ORDER BY key", (WAITING + "%",)):
        kind = key[len(WAITING):].partition(":")[0]
        try:
            note = json.loads(value)
            pid, behind, since = int(note["pid"]), str(note["behind"]), str(note["since"])
        except (ValueError, TypeError, KeyError):
            continue
        started = note.get("pid_started")
        if kind not in LABELS or kind in found or not (launch.process_started(pid) == started if started else _alive(pid)):
            continue
        if behind == DUE:
            detail = (f"The scheduled {LABELS[kind]} waits up to {PAN_GRACE_MINUTES} minutes for today's board check to start, "
                      "to judge this morning's postings.")
        else:
            detail = (f"The scheduled {LABELS[kind]} waits for the {behind} to finish, for up to {WAIT_MINUTES} minutes, "
                      "and then starts by itself.")
        found[kind] = {"behind": behind, "since": since, "detail": detail}
    return found


def wait_turn(conn, kind: str, say=print) -> str | None:
    """Wait, for WAIT_MINUTES at most, while a run this one waits for is going, and for PAN_GRACE_MINUTES at most for
    a pan that looks due to start. None once nothing's in the way, or the label of what was still going when the time
    ran out. While it waits, the dashboard says so."""
    try:
        return _wait_turn(conn, kind, say)
    finally:
        # A note left by a database that stayed busy counts for nothing once this process ends, and the dashboard
        # doesn't show a run waiting while one of its kind is going.
        with suppress(sqlite3.Error):
            if conn.execute("SELECT 1 FROM meta WHERE key = ?", (_wait_key(kind),)).fetchone():
                conn.rollback()
                _note_wait(conn, kind, None)


def _wait_turn(conn, kind: str, say) -> str | None:
    begun = time.monotonic()
    told = None
    while True:
        other = in_the_way(conn, kind)
        waited = time.monotonic() - begun
        if other is None and kind in WRITERS and waited < 60 * PAN_GRACE_MINUTES and pan_due(conn):
            if told != DUE:
                say(f"Today's board check hasn't started yet, so the {LABELS[kind]} waits up to {PAN_GRACE_MINUTES} minutes "
                    "for it, to judge this morning's postings.")
                told = DUE
                _note_wait(conn, kind, DUE)
            time.sleep(WAIT_SECONDS)
            continue
        if other is None:
            return None
        if waited >= 60 * WAIT_MINUTES:
            return other
        if other != told:
            say(f"A {other} is going, so the {LABELS[kind]} waits for it to finish, for up to {WAIT_MINUTES} minutes.")
            told = other
            _note_wait(conn, kind, other)
        time.sleep(WAIT_SECONDS)


def refused_while(conn, kind: str, task_id: int) -> str | None:
    """When another run of its kind was last refused because this one was going, or None."""
    which, _, at = (store.get_meta(conn, f"{REFUSED}:{kind}") or "").partition(" ")
    return at if which == str(task_id) else None


def record_refusal(conn, kind: str, why: str) -> None:
    """Show a run that couldn't start as one that failed, saying why, so a scheduled run that didn't happen isn't
    missed. While one of its kind is going, which the record would hide, only that it was refused is kept, for health to
    say of that one (#820). Never in the demo."""
    if IS_EXAMPLE or kind not in LABELS:
        return
    ts, same = now(), latest(conn).get(kind, {})
    if same.get("state") == "running":
        store.set_meta(conn, f"{REFUSED}:{kind}", f"{same['id']} {ts}")
        conn.commit()
        return
    conn.execute("INSERT INTO tasks (kind, started_at, updated_at, finished_at, ok, detail) VALUES (?, ?, ?, ?, 0, ?)",
                 (kind, ts, ts, ts, why[:1500]))
    conn.commit()
    cfg = _config()
    notices.after_task(conn, cfg, kind, ok=False)  # As for a run that failed, if you've asked to be told.
    _watch(conn, cfg)


class Refused(ValueError):
    """A run that can't start now. `str()` says why, and nothing was changed."""


def begin(conn, kind: str, args: str | None = None, here: bool = False) -> int:
    """Claim the run, so a double click can't start two. `args` is what it was asked for, such as a generic resume's
    lean, which the worker reads back. `here` says this process does the work, so if it's killed at once the run is known
    to have stopped, rather than thought to be starting until its time limit."""
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    problem = refusal(conn, kind)
    if problem:
        conn.rollback()
        raise Refused(problem)
    ts = now()
    task_id = conn.execute(
        "INSERT INTO tasks (kind, started_at, updated_at, detail, args, pid, pid_started) VALUES (?, ?, ?, 'Starting', ?, ?, ?)",
        (kind, ts, ts, args, *((os.getpid(), launch.process_started(os.getpid())) if here else (None, None)))
    ).lastrowid
    conn.commit()
    return task_id


def progress(conn, task_id: int, detail: str) -> None:
    conn.execute("UPDATE tasks SET detail = ?, updated_at = ? WHERE id = ?", (detail[:300], now(), task_id))
    conn.commit()


def _stop_of(conn, task_id: int) -> runstop.Stop:
    return runstop.Stop(task_id, conn.execute("SELECT started_at FROM tasks WHERE id = ?", (task_id,)).fetchone()["started_at"])


def _by_you(asked: runstop.Stop) -> dict[str, Any] | None:
    """What a run's record keeps when it left something undone since you stopped it."""
    return {"kind": runstop.KIND} if asked.taken else None


def _finish(conn, task_id: int, ok: bool, detail: str, problem: dict[str, Any] | None = None) -> None:
    ts = now()
    conn.execute("UPDATE tasks SET finished_at = ?, updated_at = ?, ok = ?, detail = ?, problem = ? WHERE id = ?",
                 (ts, ts, int(ok), detail[:1500], json.dumps(problem) if problem else None, task_id))
    conn.commit()


def end_all(conn) -> None:
    """End every run that a copy of the database, about to be put back, says is going: none is, and what each did after the
    copy was made isn't in it (#798). Each keeps its start, which today's schedule goes by, and is cleared, so it isn't
    shown, told of or counted as one that failed. An older Pyrite's copy may lack the column, which connect() would add."""
    columns = {row[1] for row in conn.execute("PRAGMA table_info(tasks)")}
    if columns:
        if "cleared_at" not in columns:
            conn.execute("ALTER TABLE tasks ADD COLUMN cleared_at TEXT")
        conn.execute("UPDATE tasks SET finished_at = updated_at, ok = 0, cleared_at = updated_at, detail = ? WHERE finished_at IS NULL",
                     ("It was going when this copy of the database was made.",))
    if conn.execute("PRAGMA table_info(meta)").fetchone():
        conn.execute("DELETE FROM meta WHERE key LIKE ?", (ASIDE + "%",))  # Of the Put back that saved this copy first.
    if conn.execute("PRAGMA table_info(runs)").fetchone():
        conn.execute("UPDATE runs SET finished_at = started_at, stats = ? WHERE finished_at IS NULL", (discover.CUT_SHORT,))
    conn.commit()


# While an update, a restart or Put back needs the check of ready drafts (RECHECK) out of its way, it says so in `meta` under
# this, with its process, so one that was stopped holds nothing off.
ASIDE = "recheck_aside:"
# How long it waits for the check to end: longer than checking any one draft takes. And how long for the database to say so.
ASIDE_SECONDS = 10.0
ASIDE_WRITE_SECONDS = 2


def held_aside(conn) -> bool:
    """Whether something needs the check of ready drafts to stop, and none to start."""
    for (value,) in conn.execute("SELECT value FROM meta WHERE key LIKE ?", (ASIDE + "%",)):
        with suppress(ValueError, TypeError, KeyError):
            note = json.loads(value)
            if launch.process_started(int(note["pid"])) == note["pid_started"] and _minutes_since(note["since"]) < STEP_MINUTES:
                return True
    return False


def _recheck_there(conn) -> bool:
    """Whether the latest check of ready drafts still has its process: it's going, or has just said how it went."""
    row = conn.execute("SELECT * FROM tasks WHERE kind = ? ORDER BY id DESC LIMIT 1", (RECHECK,)).fetchone()
    if not row or row["pid"] == str(os.getpid()):
        return False
    if not row["finished_at"]:
        return not _died(row)
    return bool(row["pid"] and row["pid_started"]) and launch.process_started(int(row["pid"])) == row["pid_started"]


@contextmanager
def recheck_aside(conn) -> Iterator[None]:
    """Have the check of ready drafts stop at the draft it's on, and none start, while the block runs. The block starts once
    its process has gone. Raises ValueError, to say to the person, for one that doesn't stop. What it left is checked
    afterwards (recheck.by_itself)."""
    pid = os.getpid()
    key = f"{ASIDE}{pid}:{time.monotonic_ns()}"
    wait = conn.execute("PRAGMA busy_timeout").fetchone()[0]
    conn.execute(f"PRAGMA busy_timeout = {ASIDE_WRITE_SECONDS * 1000}")
    noted = False
    try:
        conn.execute("INSERT INTO meta (key, value) VALUES (?, ?)",
                     (key, json.dumps({"pid": pid, "pid_started": launch.process_started(pid), "since": now()})))
        conn.commit()
        noted = True
    except sqlite3.OperationalError as err:
        conn.rollback()
        # Held by another write, so no check can start either, and what the block does says so for itself if it matters.
        if not store.busy(err):
            raise
    finally:
        conn.execute(f"PRAGMA busy_timeout = {wait}")
    try:
        until = time.monotonic() + ASIDE_SECONDS
        while _recheck_there(conn):
            if time.monotonic() > until:
                raise ValueError("Your ready drafts are still being checked again. Try again in a minute.")
            time.sleep(0.1)
        yield
    finally:
        if noted:
            with suppress(sqlite3.Error):
                conn.execute("DELETE FROM meta WHERE key = ?", (key,))
                conn.commit()


def start(conn, kind: str, args: str | None = None) -> int:
    """The dashboard buttons: check it can work, then run in the background so the page doesn't wait. Answers the run's
    id, by which the page knows its end from another run's. `args` is a generic resume's lean, checked against your record
    before anything starts, or which drafts to check (recheck.py)."""
    if kind == GENERIC:
        from . import generic

        generic.leaning(args)  # Raises ValueError for a lean that isn't there.
        args = args or ""
    elif kind == RESCORE:
        raise ValueError("Rescore now is under Roles you want and Where you'll work, on the Profile tab.")
    elif kind not in (CHECK, RECHECK):
        args = None
    problem = refusal(conn, kind)
    if problem:
        raise ValueError(problem)
    if kind in WRITERS:
        claude = find_claude()
        if not claude:
            raise ValueError("Claude Code wasn't found on this PC, so the run can't start.")
        if not claude_code.signed_in(claude):
            raise ValueError(sign_in_help(claude))
    task_id = begin(conn, kind, args)
    try:
        claude_code.spawn_worker("task", task_id, cwd=ROOT)
    except OSError as err:
        _finish(conn, task_id, False, f"Couldn't start: {err}")
        raise ValueError(f"Couldn't start the {LABELS[kind]}: {err}") from err
    return task_id


@contextmanager
def _here(conn, kind: str) -> Iterator[tuple[list[str], runstop.Stop]]:
    """Claim a run and do it in the block, in this process, so it's going for as long as it takes and none starts beside
    it that shouldn't. The block adds what the run did, in a line, and asks whether you've stopped it. One that fails or is
    stopped says so."""
    task_id = begin(conn, kind, here=True)
    said: list[str] = []
    asked = _stop_of(conn, task_id)
    try:
        yield said, asked
    except BaseException as err:
        with suppress(sqlite3.Error):
            conn.rollback()
            _finish(conn, task_id, False, _why(err) if isinstance(err, Exception) else CHECK_STOPPED)
        raise
    finally:
        asked.over()
    _finish(conn, task_id, True, " ".join(said), _by_you(asked))


def discover_now(conn, cfg: dict[str, Any], read: Callable[[runstop.Stop], dict[str, Any]]) -> dict[str, Any]:
    """`pyrite discover`: the board check without the mail, as a run. Raises Refused, naming it, while any run is going.
    `read` is given what says whether you've stopped it."""
    busy = going(conn)
    if busy:
        raise Refused(f"A {busy} is going, so the boards weren't read. Try again once it's done.")
    with _here(conn, SWEEP) as (said, asked):
        stats = read(asked)
        said.append(words.discover(stats, []).replace("\n", " "))
    return stats


def rescore(conn, cfg: dict[str, Any]) -> dict[str, Any]:
    """Apply your filters again to the prospects, for `pyrite rescore` and Rescore now alike (#815): refused, naming it,
    while any run is going, and only once the database has a copy in data/backups. Returns what discover.rescore did,
    with the copy as `backup`."""
    with _here(conn, RESCORE) as (said, _):
        try:
            copy = discover.copy_first(conn)
        except (OSError, ValueError, sqlite3.Error) as err:
            why = err.strerror if isinstance(err, OSError) and err.strerror else str(err)
            raise Refused(f"The database couldn't be copied first, so nothing was scored again: {why.rstrip('.')}.") from err
        done = discover.rescore(conn, cfg)
        said.append(words.rescore(done).replace("\n", " "))
    return {**done, "backup": copy}


# After what a board check you stopped before its last step says of the boards.
MAIL_UNREAD = "Your mail wasn't checked."


def _sweep(conn, cfg: dict[str, Any], task_id: int, stop: runstop.Asked = runstop.never) -> str:
    progress(conn, task_id, "Reading the job boards")
    started = now()
    stats = discover.run(conn=conn, cfg=cfg, stop=stop)
    if stats.get("stopped"):
        return f"{words.check_stopped(stats)} {MAIL_UNREAD}"
    said = (f"{stats['postings']:,} postings read across {words.plural(stats['sources'], 'source')}, {stats['new']} new"
            + (f", {stats['failed']} failing" if stats["failed"] else "") + ".")
    out = stats.get("left_out") or {}
    if out:
        said += f" Your filters leave out {sum(out.values()):,} of them: {words.left_out(out)}."
    said = " ".join([said, *words.again(stats)])
    if stats.get("links_gone"):
        said += f" {words.plural(stats['links_gone'], 'job')} closed for a dead link."
    if stats.get("drafts_closed"):
        said += " " + words.drafts_closed(stats["drafts_closed"])
    if stats.get("links_doubted"):
        said += " " + words.links_doubted(stats["links_doubted"])
    if stats.get("missed"):
        said += " " + words.boards_missed(stats["missed"])
    if stats.get("near_unread"):
        said += " " + words.near_unread(stats["near_unread"])
    if stats.get("unmeasured"):
        said += f" {stats['unmeasured']} Places were judged by name alone, and the next check tries again."
    if rescored := words.rescored(stats.get("rescored")):
        said += " " + rescored
    if stats.get("rescore_put_off"):
        said += f" {stats['rescore_put_off']}"
    if stop():  # So no application is marked ghosted either: a reply may be in the mail that wasn't read.
        return f"{runstop.SAID} once the boards were read. {MAIL_UNREAD} {said}"
    gmail = cfg.get("inbox", {}).get("source", "imap") == mail.SOURCE
    progress(conn, task_id, "Checking mail for replies" + (", through Claude Code and your Gmail connector" if gmail else ""))
    try:
        result = mail.check(conn, cfg)
    except Exception as err:  # Trouble reading mail never fails a sweep. It shows on the Sources tab instead.
        conn.rollback()
        result = mail.failed(conn, cfg, f"The mail check stopped with {type(err).__name__}: {err}")
    # Last, so the mail just read is seen first, and whether or not it could be read: To do has named the day.
    stats["ghosted"] = len(discover.settle_gone(conn, cfg, unread=mail.unread_said(conn, cfg, started)))
    notices.mail_found(cfg, result)
    notices.closing(conn, cfg)
    return f"{said} {mail.summary(result)}"


class Unrecorded(RuntimeError):
    """A run that failed and couldn't record why, since the database stayed busy or the disk was full. `str()` says
    what happened. The dashboard shows the run as stopped once its process has ended."""


def _why(err: BaseException) -> str:
    """What a run that failed says it stopped for: in plain words for a busy database or a full disk (#291)."""
    if store.busy(err):
        return store.busy_said()
    if store.disk_full(err):
        return store.full_said()
    return f"{err}" if str(err) else type(err).__name__


def run_claimed(conn, read_settings: Callable[[], dict[str, Any]], task_id: int, by_itself: bool = False) -> bool:
    """`run`, with your settings read first. The run is claimed by then, so settings that can't be read end it, saying
    why, rather than leave it looking as if it were going (#671)."""
    try:
        cfg = read_settings()
    except (Exception, SystemExit) as err:  # SystemExit is how a missing search.toml is said.
        kind = conn.execute("SELECT kind FROM tasks WHERE id = ?", (task_id,)).fetchone()["kind"]
        _finish(conn, task_id, False, _why(err))
        notices.after_task(conn, {}, kind, ok=False)
        _watch(conn, {})
        return False
    return run(conn, cfg, task_id, by_itself)


def run(conn, cfg: dict[str, Any], task_id: int, by_itself: bool = False) -> bool:
    """Do the work of a claimed run, in this process. Returns whether it worked. Raises Unrecorded for one that failed
    and couldn't say so in its row. One nobody pressed a button for, `by_itself`, opens the page to sign in to Claude when
    that's what it wanted for."""
    from . import signin  # Here, since it asks what's going, and through that this module.

    row = conn.execute("SELECT kind, args, started_at FROM tasks WHERE id = ?", (task_id,)).fetchone()
    kind, asked = row["kind"], runstop.Stop(task_id, row["started_at"])
    try:
        # So it's told from one that died, and from a process that took its id after.
        conn.execute("UPDATE tasks SET pid = ?, pid_started = ? WHERE id = ?",
                     (os.getpid(), launch.process_started(os.getpid()), task_id))
        conn.commit()
        from . import tidy  # Here, since it asks what's going, and through that this module.

        tidy.heal_quietly(conn)  # So the run finds every folder, whatever was stopped or put back before it.
        if kind == SWEEP:
            said = _sweep(conn, cfg, task_id, asked)
        elif kind == GENERIC:
            from . import generic

            said = generic.run(conn, cfg, lambda text: progress(conn, task_id, text), lean=row["args"] or "")
        elif kind == AI_USAGE:
            from . import aiusage_review

            said = aiusage_review.run(conn, cfg, lambda text: progress(conn, task_id, text))
        elif kind == CHECK:
            from . import recheck

            said = recheck.run(conn, cfg, lambda text: progress(conn, task_id, text), row["args"])
        elif kind == RECHECK:
            from . import recheck

            said = recheck.run_by_itself(conn, cfg, lambda text: progress(conn, task_id, text), task_id)
        else:
            from . import daily  # Here, because daily needs pipeline, and through it much of the package.

            work = daily.tailor_batch if kind == TAILOR else daily.run
            said = work(conn, cfg, lambda text: progress(conn, task_id, text), stop=asked)
    except Exception as err:  # Anything uncaught would leave the dashboard saying "running" until it went stale.
        conn.rollback()
        problem = getattr(err, "problem", None)  # one the dashboard offers a way past, such as daily.ProfileChanged
        said = _why(err)
        try:
            _finish(conn, task_id, False, said, problem if isinstance(problem, dict) else None)
            signed_out = isinstance(problem, dict) and problem.get("cause") == "signin"
            told = by_itself and signin.by_itself(conn, cfg, row["started_at"], signed_out)
            if not (told and signed_out):
                notices.after_task(conn, cfg, kind, ok=False)
            _watch(conn, cfg)
        except sqlite3.OperationalError as again:
            if not (store.busy(again) or store.disk_full(again)):
                raise
            raise Unrecorded(f"{said} The database couldn't take a note of that either, so the dashboard shows the "
                             f"{LABELS.get(kind, kind)} as stopped once this has ended.") from err
        return False
    except (KeyboardInterrupt, SystemExit):  # Stopped, by Ctrl+C or a signal: run_process has ended Claude already.
        conn.rollback()
        _finish(conn, task_id, False, CHECK_STOPPED if kind in (CHECK, RECHECK) else STOPPED)
        raise
    finally:
        asked.over()
    _finish(conn, task_id, True, said, _by_you(asked))
    if kind in (SWEEP, *DRAFTERS):
        tidied = tidy.after_check(conn)  # Before the day's backup, so the copy has each folder where it is.
        if tidied:
            with suppress(sqlite3.OperationalError):  # Busy, it goes unsaid. The run itself is on record as done.
                _finish(conn, task_id, True, f"{said.rstrip()} {tidied}".strip(), _by_you(asked))
    if not asked.taken:  # You know how one you stopped ended.
        notices.after_task(conn, cfg, kind, ok=True)
    if by_itself:
        signin.by_itself(conn, cfg, row["started_at"], False)  # A board check that couldn't read mail for it is done all the same.
    if kind == SWEEP:
        _after_pan(conn, cfg)
    elif kind != RECHECK:  # An update may be waiting for this one to end.
        _watch(conn, cfg)
    return True


def _after_pan(conn, cfg: dict[str, Any]) -> None:
    """The day's backup, once a pan is over. It never fails a pan: the Workspace section says how it went."""
    try:
        # A copy a day, so there's one even if you never click Back up now. After the pan is marked finished, so
        # putting the copy back doesn't show a pan that never ended.
        backup.daily(store.ROOT)
    except (OSError, ValueError, sqlite3.Error):
        pass
    _watch(conn, cfg)
    # Last of all, since the drive it's on may take its time.
    secondcopy.send(store.ROOT, cfg, wait=secondcopy.PAN_SECONDS)


def _watch(conn, cfg: dict[str, Any]) -> None:
    """Check Pyrite's own health as a run ends, so the pan and the daily run each notice when the other stops (#511).
    Here, rather than at the top, because health reads this module."""
    from . import health

    health.watch(conn, cfg)


def result(conn, task_id: int) -> str:
    return conn.execute("SELECT detail FROM tasks WHERE id = ?", (task_id,)).fetchone()["detail"]
