"""Signing in to Claude from Pyrite: one press on the dashboard, or by itself when a scheduled run finds Claude signed out.

A sign-in to Claude Code has a fixed end, which using it doesn't put off, so it comes round every few weeks, and until it's
renewed no mail is read through Claude and nothing is judged or written. Claude Code's own `auth login` needs no terminal:
it opens the approval page in the browser and waits for your answer. A worker of Pyrite's holds that wait, for a day at
most, so a page opened at 6 AM can still be approved at 9. You approve it yourself: Pyrite never sees a password or a
token, and reads only what `auth status` says.

What was signed out, and whether a sign-in since has put it right, is decided in `look()` alone. Once you've approved,
what that stopped is done again: the mail check, and today's daily run.
"""
import json
import os
import secrets
import sqlite3
import subprocess
import tempfile
import time
from collections.abc import Callable
from contextlib import closing, suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from . import claude_code, launch, notify, store, whyfailed
from .store import TODO_URGENT, get_meta, now, set_meta

COMMAND = "sign-in"  # The hidden command its worker runs as.
WAIT = "claude_sign_in"  # The sign-in going, or how the last one ended.
SIGNED_AT = "claude_signed_in_at"  # When one last worked here.
OPENED_AT = "claude_sign_in_opened_at"  # When Pyrite last opened the page by itself.
TOLD_AT = "claude_sign_in_told_at"  # When its notification last went, or you had a page open already.
LIMIT = timedelta(hours=24)
SAID_FOR = timedelta(minutes=10)  # How long the page goes on saying that you've signed in.
# How often the worker looks for its answer, whether a newer sign-in has taken its place, and whether you signed in some
# other way, such as in a terminal. The last starts Claude Code, so it's the rarest.
ANSWER_SECONDS, OTHER_WAY_SECONDS = 2, 60
# A worker that hasn't said which process it is after this long never started.
START_SECONDS = 60
# While Claude is signed out, how old what Claude Code last said may be before it's asked again.
ASK_SECONDS = 60
# Claude Code gives the latest day a sign-in can end, and it may end up to three days before. It's offered this long
# before the earliest, so a week holds a day you're at the computer.
EARLY = timedelta(days=3)
OFFER = timedelta(days=3)
ABOUT = "signin"
TITLE = "Pyrite: sign in to Claude"
TEXT = "Claude is signed out. Approve the page open in your browser, or open Pyrite to start again."
NOT_HERE = "Signing in is turned off here, since notifications are."
STOPPED = "The sign-in page stopped waiting. Open a new one."
# The causes that say Claude took the sign-in, though the call failed.
PAST_SIGN_IN = ("limit", "credit")
WAITING, WORKED, DIDNT = "waiting", "done", "failed"


@dataclass(frozen=True)
class Login:
    """What's known of the sign-in: whether it's `out`, whether signing in again would mend it, whether Pyrite has ever
    used it, needed to or been asked to sign in, the first day it may end when that's near, and whose it is, when Claude Code says."""
    out: bool
    mends: bool
    used: bool
    ends: datetime | None
    account: str


# ---- whether Claude is signed out ----

def _at(iso: str | None) -> datetime | None:
    try:
        found = datetime.fromisoformat(iso or "")
    except ValueError:
        return None
    return found if found.tzinfo else found.replace(tzinfo=UTC)


def _refused_call(conn) -> str | None:
    """When Claude last refused a call for want of a sign-in, if none since got past that. One that failed for something
    else, such as no connection, says nothing of the sign-in."""
    known = [whyfailed.begins(cause) for cause in ("signin", *PAST_SIGN_IN)]
    row = conn.execute(f"""SELECT ts, ok, why FROM claude_runs WHERE ok = 1 OR {" OR ".join(["substr(why, 1, ?) = ?"] * len(known))}
                           ORDER BY id DESC LIMIT 1""", [part for begins in known for part in (len(begins), begins)]).fetchone()
    return row["ts"] if row and not row["ok"] and row["why"].startswith(whyfailed.SIGNED_OUT) else None


def _mail_stopped(conn) -> str | None:
    """When the last mail check stopped for want of a sign-in, if that's how it stands."""
    from .mail import SOURCE_KEY  # Here, since mail runs Claude, which this is under.

    row = conn.execute("SELECT last_run, last_error FROM source_status WHERE source_key = ?", (SOURCE_KEY,)).fetchone()
    return row["last_run"] if row and (row["last_error"] or "").startswith(whyfailed.SIGNED_OUT) else None


def _run_stopped(conn) -> str | None:
    """When a run last failed for want of a sign-in. One that asked Claude Code first never got as far as a call."""
    return conn.execute("SELECT MAX(finished_at) FROM tasks WHERE ok = 0 AND json_extract(problem, '$.cause') = 'signin'").fetchone()[0]


def _last_worked(conn) -> str:
    return conn.execute("SELECT MAX(ts) FROM claude_runs WHERE ok = 1").fetchone()[0] or ""


def _last_in(conn) -> str:
    """When Claude was last known to be signed in: a call worked, or you approved a sign-in here."""
    return max(_last_worked(conn), get_meta(conn, SIGNED_AT) or "")


def _signed_in_since(conn, refused: str, call: bool, found: dict[str, Any] | None) -> bool:
    """Whether there's been a sign-in since Claude refused one at `refused`. Claude Code can go on saying it's signed in
    with one that's refused, so that alone is no answer for a `call` it refused: then it must be another sign-in, by its end."""
    if (get_meta(conn, SIGNED_AT) or "") >= refused:
        return True
    if found is None or not claude_code.login_good(found):
        return False
    if not call:
        return True  # The mail check and a run ask first, so it stopped because Claude Code itself said no.
    try:
        before = json.loads(get_meta(conn, claude_code.REFUSED_LOGIN) or "null")
    except ValueError:
        before = None
    return isinstance(before, dict) and (not before.get("in") or before.get("ends") != str(found.get("loginExpiresAt") or ""))


def mends(found: dict[str, Any] | None) -> bool:
    """Whether signing in would change anything, from what Claude Code last said: not with an API key or another provider."""
    return found is None or (found.get("apiProvider") in (None, "firstParty") and found.get("authMethod") in (None, "none", "claude.ai"))


def look(conn, fresh: bool = False) -> Login:
    """The one answer to whether Claude is signed out. Claude Code is asked only when something says it may be, and then
    at most once a minute, or now with `fresh`."""
    call, worked = _refused_call(conn), _last_worked(conn)
    mail, run = (at if at and at >= worked else None for at in (_mail_stopped(conn), _run_stopped(conn)))
    # What was asked before any of these, or before you signed in here, may no longer be so.
    since = max(call or "", mail or "", run or "", get_meta(conn, SIGNED_AT) or "")
    found = claude_code.login_seen()
    if fresh or call or mail or run or claude_code.login_older(since) or (found is not None and not claude_code.login_good(found)):
        claude = claude_code.find_claude()
        found = claude_code.login_lately(claude, 0 if fresh else ASK_SECONDS, since) if claude else None
    out = bool(found is not None and not claude_code.login_good(found))
    for refused in filter(None, (call, mail, run)):
        out = out or not _signed_in_since(conn, refused, refused == call, found)
    ends = claude_code.login_ends(found) if found and not out and found.get("authMethod") == "claude.ai" else None
    ends = ends - EARLY if ends else None
    near = ends if ends and ends - datetime.now(UTC) <= OFFER else None
    return Login(out, mends(found), bool(call or mail or run or worked or get_meta(conn, WAIT)), near, str((found or {}).get("email") or ""))


# ---- the sign-in going ----

def _wait(conn) -> dict[str, Any]:
    try:
        found = json.loads(get_meta(conn, WAIT) or "{}")
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def _waiting(wait: dict[str, Any]) -> bool:
    """Whether a sign-in is still waiting for its answer: its process says. Once that's gone, approving the page does nothing."""
    if wait.get("state") != WAITING:
        return False
    if not wait.get("pid"):
        begun = _at(wait.get("at"))
        return begun is not None and datetime.now(UTC) - begun < timedelta(seconds=START_SECONDS)
    return launch.process_started(int(wait["pid"])) == wait.get("pid_started")


def _claim(conn, by_itself: bool) -> str | None:
    """Take the one place a sign-in has, from any still waiting, or with `by_itself` only when none is and Pyrite may open
    the page: once for each time Claude is signed out."""
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    token = secrets.token_hex(8)
    if by_itself:
        going, may = _waiting(_wait(conn)), (get_meta(conn, OPENED_AT) or "") <= _last_in(conn) and bool(_last_worked(conn))
        if may:
            set_meta(conn, OPENED_AT, now())
        if may and going:  # Yours, so you know.
            set_meta(conn, TOLD_AT, now())
        if going or not may:
            conn.commit()
            return None
    set_meta(conn, WAIT, json.dumps({"token": token, "state": WAITING, "at": now()}))
    conn.commit()
    return token


def _put(conn, token: str, **said: Any) -> bool:
    """Note how the sign-in stands, unless a newer one has taken its place."""
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    wait = _wait(conn)
    mine = wait.get("token") == token
    if mine:
        set_meta(conn, WAIT, json.dumps({**wait, **said}))
    conn.commit()
    return mine


def start(conn, by_itself: bool = False) -> bool:
    """Open the approval page and wait for the answer in a process of its own. Raises ValueError saying why it can't.
    False when, `by_itself`, the page wasn't Pyrite's to open."""
    if store.IS_EXAMPLE:
        raise ValueError("The demo doesn't run Claude, so there's nothing to sign in to.")
    if os.environ.get(notify.QUIET):
        raise ValueError(NOT_HERE)
    if not claude_code.find_claude():
        raise ValueError("Claude Code wasn't found on this computer, so there's nothing to sign in to.")
    if not look(conn).mends:
        raise ValueError("Claude Code here uses an API key or another provider, which signing in wouldn't change.")
    token = _claim(conn, by_itself)
    if token is None:
        return False
    try:
        claude_code.spawn_worker(COMMAND, token, cwd=store.ROOT)
    except OSError as err:
        _put(conn, token, state=DIDNT, said=f"it couldn't start: {err}")
        if by_itself:
            set_meta(conn, OPENED_AT, "")  # Nothing opened, so the next run may try.
            conn.commit()
        raise ValueError(f"The sign-in couldn't start: {err}") from err
    return True


def told(conn) -> bool:
    """Whether you've been told that Claude is signed out since it was last known to be signed in."""
    return (get_meta(conn, TOLD_AT) or "") > _last_in(conn)


def by_itself(conn, cfg: dict[str, Any], since: str, stopped_run: bool) -> bool:
    """As a scheduled run that began at `since` ends: if it found Claude signed out, open the page and say so in one
    notification, once for each time. `stopped_run` says that's what the run failed for. Whether you've been told, now or
    before, so that no other notification says the same. Never raises."""
    from .health import alerts_on  # Here, since health asks this module.

    try:
        if not alerts_on(cfg) or os.environ.get(notify.QUIET):
            return False
        # What another run met isn't this one's to say, such as a board check that never asks Claude for anything.
        if not (stopped_run or max(_refused_call(conn) or "", _mail_stopped(conn) or "") >= since):
            return False
        login = look(conn)
        if not (login.out and login.mends):
            return False
        if start(conn, by_itself=True) and notify.send(TITLE, TEXT, TEXT, about=(ABOUT,)):
            set_meta(conn, TOLD_AT, now())
            conn.commit()
        return told(conn)
    except Exception:  # What it's about is on the dashboard, and the run it follows is over.
        _undo(conn)
        return False


def _undo(conn) -> None:
    with suppress(sqlite3.Error):
        conn.rollback()


# ---- the worker ----

def _reason(said: str) -> str:
    """Why Claude Code couldn't sign in, in its words, without the address it printed or its prompt."""
    line = next((line for line in reversed(said.splitlines()) if line.strip()), "").rpartition("prompted >")[2].strip()
    if "no authorization code" in line.lower():
        return "the page wasn't approved"
    line = line.partition(": ")[2] if line.lower().startswith(("couldn't log in:", "login failed:")) else line
    return "" if "http" in line else line[:200].rstrip(". ")


def _end(process: subprocess.Popen[Any], claude: str) -> None:
    """Stop waiting. Only the program itself ends, since the browser it opened may be its child. An npm .cmd shim on
    Windows is the exception: ending that alone would leave Claude Code running on in node."""
    if process.poll() is None:
        if claude.lower().endswith((".cmd", ".bat")):
            claude_code._kill_tree(process)
        else:
            process.kill()
    process.wait()


def _ask_for_approval(claude: str, mine: Callable[[], bool], other_way: Callable[[], bool]) -> tuple[str, str]:
    """Run `auth login` until it's answered. How it ended, and why: WORKED, DIDNT, or WAITING when another took its place.
    What it says goes to a file, since a browser it opened could hold a pipe open long after it's done."""
    with tempfile.TemporaryFile() as output:
        process = subprocess.Popen([claude, "auth", "login"], stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                                   creationflags=claude_code.NO_WINDOW | claude_code.NEW_GROUP, start_new_session=os.name != "nt")
        begun = asked = time.monotonic()
        # By the wall clock as well, since the other may stand still while the computer sleeps.
        until = datetime.now(UTC) + LIMIT
        try:
            while True:
                with suppress(subprocess.TimeoutExpired):
                    if process.wait(timeout=ANSWER_SECONDS) == 0:
                        return WORKED, ""
                    output.seek(0)
                    return DIDNT, _reason(output.read().decode("utf-8", "replace"))
                if not mine():
                    return WAITING, ""
                if time.monotonic() - asked >= OTHER_WAY_SECONDS:
                    asked = time.monotonic()
                    if other_way():
                        return WORKED, ""
                if datetime.now(UTC) >= until or time.monotonic() - begun >= LIMIT.total_seconds():
                    return DIDNT, STOPPED
        finally:
            _end(process, claude)


def _reading(ask: Callable[[Any], bool], unsure: bool) -> bool:
    """Ask the database one thing and let it go, since a wait of hours mustn't stand in the way of a copy being put back."""
    try:
        with closing(store.connect()) as conn:
            return ask(conn)
    except (sqlite3.Error, store.Unusable):
        return unsure


def run(token: str) -> bool:
    """The worker: hold the approval page's wait, and once it's approved start what the sign-out had stopped."""
    claude = None if os.environ.get(notify.QUIET) else claude_code.find_claude()
    with closing(store.connect()) as conn:
        if not claude or not _put(conn, token, pid=os.getpid(), pid_started=launch.process_started(os.getpid())):
            return False
        was_out = look(conn, fresh=True).out
        with suppress(Exception):  # Loads what it needs now, since an update may change the files during the wait.
            stopped(conn)
    try:
        state, said = _ask_for_approval(claude, lambda: _reading(lambda conn: _wait(conn).get("token") == token, True),
                                        lambda: was_out and _reading(lambda conn: not look(conn, fresh=True).out, False))
    except OSError as err:
        state, said = DIDNT, f"it couldn't start: {err}"
    if state == WAITING:
        return False
    with closing(store.connect()) as conn:
        if state == WORKED:
            set_meta(conn, SIGNED_AT, now())
            conn.commit()
            _put(conn, token, state=WORKED, at=now(), said="", again=[])
            account, again = "", None
            try:
                account = look(conn, fresh=True).account
                again = stopped(conn)
                _put(conn, token, account=account, again=again)
            except Exception:  # Such as new files under old code. The next process looks for itself.
                _undo(conn)
            notify.take_back(ABOUT)
            if again is None or again:
                claude_code.spawn_worker(COMMAND, "again", cwd=store.ROOT)
            return True
        _put(conn, token, state=DIDNT, at=now(), said=said)
        return False


# ---- afterwards ----

def stopped(conn) -> list[str]:
    """What the sign-out stopped, to do again: "mail" and "run". Not while the daily runs are paused, and not a run from
    another day, which the next one makes up for."""
    from . import interviews, tasks  # Here, since both reach this module.

    if interviews.paused(conn):
        return []
    runs = tasks.latest(conn)
    mail, run = _mail_stopped(conn), runs.get(tasks.CLAUDE) or {}
    again = ["mail"] if mail and (runs.get(tasks.SWEEP) or {}).get("state") != "running" else []
    ended = _at(run.get("finished_at"))
    if (run.get("state") == "failed" and (run.get("problem") or {}).get("cause") == "signin" and ended
            and ended.astimezone().date() == datetime.now().astimezone().date()):
        again.append("run")
    return again


def again(conn, cfg: dict[str, Any]) -> None:
    """Do again what the sign-out stopped: check mail, and start today's daily run, under the limits it always has."""
    from . import mail, notices, tasks

    todo = stopped(conn)
    if "mail" in todo:
        try:
            notices.mail_found(cfg, mail.check(conn, cfg))
        except Exception as err:  # Shown on the Sources tab, as when a board check meets it, and the run still starts.
            _undo(conn)
            mail.failed(conn, cfg, f"The mail check stopped with {type(err).__name__}: {err}")
    if "run" in todo and "run" in stopped(conn):  # Not one you started while the mail was read.
        with suppress(ValueError):  # Such as another run going. The daily run's own line still says it failed.
            tasks.start(conn, tasks.CLAUDE)


# ---- for the dashboard ----

def view(conn, cfg: dict[str, Any]) -> dict[str, Any] | None:
    """How the sign-in stands, for the page: whether Claude is `out`, the day it `ends` when that's near, and the sign-in
    going or how the last one ended. None in the demo, and where signing in wouldn't help."""
    if store.IS_EXAMPLE:
        return None
    login, wait = look(conn), _wait(conn)
    state = wait.get("state") or ""
    said = str(wait.get("said") or "")
    if state == WAITING and not _waiting(wait):
        state, said = DIDNT, STOPPED
    # An old one's end says nothing of this time.
    begun = _at(wait.get("at"))
    if state != WAITING and (begun is None or datetime.now(UTC) - begun > (SAID_FOR if state == WORKED else 2 * LIMIT)):
        state = said = ""
    claude = claude_code.find_claude()
    if not claude or not login.mends or not (login.out or login.ends or state in (WAITING, WORKED)):
        return None
    return {"out": login.out, "used": login.used, "ends": login.ends.astimezone().date().isoformat() if login.ends else None,
            "ends_said": _ends_said(login.ends) if login.ends else "",
            "state": state, "at": wait.get("at"), "said": said, "again": wait.get("again") or [], "account": wait.get("account") or "",
            "stopped": said == STOPPED, "command": claude_code.sign_in_command(claude),
            "mail": str((cfg.get("inbox") or {}).get("source", "imap")) == "gmail"}


def _ends_said(ends: datetime) -> str:
    day = ends.astimezone()
    return f"Claude's sign-in may end {'any day now' if day.date() <= datetime.now().date() else f'{day:%A, %b} {day.day}'}"


def next_step(conn, found: dict[str, Any] | None, daily: bool) -> str:
    """What follows a run the sign-out stopped, as things are now: `found` is `view`, and `daily` says it was the daily
    run. Empty where it's still what the run said."""
    from . import tasks

    if daily and (tasks.latest(conn).get(tasks.CLAUDE) or {}).get("state") == "running":
        return "It's running again now."
    login = look(conn)
    if not login.out:
        return "You've signed in since. Run it again, or leave it: the next run picks up what's waiting."
    if not login.mends:
        return "Check the API key or provider Claude Code uses on this computer, then run it again."
    return f"{whyfailed.SIGN_IN_AT}, and it runs again by itself." if found and daily and "run" in stopped(conn) else ""


def orders(found: dict[str, Any] | None) -> list[dict[str, Any]]:
    """To do's item, from `view`: Claude is signed out, or soon will be. None for someone who has yet to use Claude here,
    which nothing needs."""
    if not found or not found["used"] or not (found["out"] or found["ends"]):
        return []
    item = {"rank": TODO_URGENT, "kind": "Act now", "job_id": None, "action": "sign-in"}
    if found["out"]:
        return [{**item, "text": "Claude is signed out",
                 "detail": f"Sign in, so Pyrite can {'read mail, ' if found['mail'] else ''}judge postings and write drafts."}]
    return [{**item, "text": found["ends_said"], "detail": "Sign in again first and no run is missed."}]

