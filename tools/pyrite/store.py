"""SQLite storage and the application state machine."""
import errno
import json
import os
import re
import secrets
import shlex
import shutil
import sqlite3
import subprocess
import sys
import time
import tomllib
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple

from . import util

CODE_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_ROOT = (CODE_ROOT / "example").resolve()
# A one-line, git-ignored file holding the path to your private workspace.
HOME_POINTER = CODE_ROOT / ".pyrite-home"
# Set by the entry point for `init` and help, which a workspace that's named but not made yet mustn't stop: `init` is
# how it gets made. They then see the example, and nothing else is allowed to.
MAY_BE_MISSING = "PYRITE_WORKSPACE_MAY_BE_MISSING"


def command_line(*args: str) -> str:
    """What to type in a terminal on this computer to run this copy of Pyrite with `args`. Its launchers put no
    `pyrite` command on the PATH, so it's this Python and tools/pyrite.py by their full paths, quoted for the shell:
    a POSIX one, or on Windows the Command Prompt."""
    words = [sys.executable, str(CODE_ROOT / "tools" / "pyrite.py"), *args]
    return subprocess.list2cmdline(words) if os.name == "nt" else shlex.join(words)


def _read_pointer(path: Path) -> str:
    """The path in the pointer file, however it was saved. PowerShell's `>` writes UTF-16, and some editors add a byte-order mark.

    Only the first line that names something counts, so a blank line or a `#` comment around it is a note to whoever
    reads the file, not part of the path."""
    raw = path.read_bytes()
    encoding = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    try:
        text = raw.decode(encoding)
    except UnicodeError:
        raise SystemExit(f"Can't read {path}. Save it as plain text holding one line: the path to your workspace.") from None
    for line in text.splitlines():
        line = line.strip().strip('"').strip()
        if line and not line.startswith("#"):
            return line
    return ""


def _resolve(chosen: str, base: Path) -> Path:
    """A workspace path made whole. A relative one is read from `base`, so the same words name the same folder from
    wherever Pyrite was started: the pointer file's own folder for .pyrite-home, the starting folder for PYRITE_HOME."""
    return (base / Path(_windows_path(chosen)).expanduser()).resolve()


def pointer_target() -> Path | None:
    """The workspace .pyrite-home names, or None when there's no such file or it names nothing."""
    if not HOME_POINTER.exists():
        return None
    chosen = _read_pointer(HOME_POINTER)
    return _resolve(chosen, HOME_POINTER.parent) if chosen else None


def _not_a_workspace(workspace: Path, origin: str) -> str:
    """Why a folder can't be the workspace, with what to do about it, or "" when it can be."""
    said = f"That path comes from {origin}."
    make = f"make a workspace with `pyrite init {workspace} --name \"Your Name\"`, with your own name."
    if not workspace.is_dir():
        return f"The Pyrite workspace doesn't exist: {workspace}\n{said} Fix the path, or {make}"
    if workspace == CODE_ROOT or CODE_ROOT in workspace.parents:
        # Its applications and database would sit where `git add` picks them up, in a repository meant to be public.
        return (f"The Pyrite workspace {workspace} is inside the code repository, where your applications and database "
                f"could be committed and published.\n{said} Move the workspace outside {CODE_ROOT} and point that at it, "
                "or make a new one beside the repository with `pyrite init ../my-job-search --name \"Your Name\"`, "
                "with your own name.")
    if not (workspace / "profile" / "search.toml").is_file() and not (workspace / "data" / "pyrite.db").is_file():
        # Used as it is, the first command would start an empty database there, and that looks exactly like a lost one.
        fix = ("Copy example/profile/search.toml into its profile/ to start." if (workspace / "profile").is_dir()
               else f"Fix the path, or {make}")
        return f"{workspace} isn't a Pyrite workspace: it has no profile/search.toml and no data/pyrite.db.\n{said} {fix}"
    return ""


def find_workspace() -> Path:
    """Where the data lives: PYRITE_HOME, then .pyrite-home, then the fictional example.

    The code and the data are separate on purpose, so that nothing personal can be
    committed from this repository. A workspace that was named but can't be found
    stops here, because an empty database would look exactly like a lost one. So does
    a folder that isn't a workspace, and one inside this repository.
    """
    chosen, origin, base = os.environ.get("PYRITE_HOME", "").strip(), "PYRITE_HOME", Path.cwd()
    if not chosen and HOME_POINTER.exists():
        chosen, origin, base = _read_pointer(HOME_POINTER), str(HOME_POINTER), HOME_POINTER.parent
    if not chosen:
        return EXAMPLE_ROOT
    workspace = _resolve(chosen, base)
    if workspace == EXAMPLE_ROOT:
        return workspace  # The demo, which the entry point points here on purpose.
    problem = _not_a_workspace(workspace, origin)
    if problem:
        if os.environ.get(MAY_BE_MISSING):
            return EXAMPLE_ROOT
        raise SystemExit(problem)
    if origin == "PYRITE_HOME":
        # Made whole once, here, for every process this one starts: the dashboard's workers start in the code folder,
        # where a relative path would name some other folder.
        os.environ["PYRITE_HOME"] = str(workspace)
    return workspace


def _windows_path(chosen: str) -> str:
    """A path as Git Bash writes it, such as /d/jobs, in the form Windows reads, D:/jobs. Elsewhere, unchanged."""
    match = re.fullmatch(r"/([A-Za-z])(/.*)?", chosen) if os.name == "nt" else None
    return f"{match[1].upper()}:{match[2] or '/'}" if match else chosen


ROOT = find_workspace()
IS_EXAMPLE = ROOT == EXAMPLE_ROOT


# Set beside PYRITE_HOME, to the same path, when the dashboard restarts itself on a workspace: the restart names the
# folder that way for its own process, and it isn't a PYRITE_HOME you set.
HOME_SET_BY_LAUNCH = "PYRITE_HOME_SET_BY_LAUNCH"


def home_from_env() -> str:
    """The PYRITE_HOME you set, or "" when there's none or it's only the one a dashboard's restart set for itself."""
    value = os.environ.get("PYRITE_HOME", "").strip()
    return "" if value and os.environ.get(HOME_SET_BY_LAUNCH, "").strip() == value else value


def nothing_named() -> bool:
    """Whether nothing names a workspace at all: no PYRITE_HOME, and no .pyrite-home naming one."""
    return not os.environ.get("PYRITE_HOME", "").strip() and pointer_target() is None


# The dashboard then opens on making a workspace, over the demo. The demo names the example on purpose, and a named
# folder that's missing stopped above, so neither of those is this.
NEEDS_SETUP = IS_EXAMPLE and nothing_named()

DB_PATH = ROOT / "data" / "pyrite.db"
CONFIG_PATH = ROOT / "profile" / "search.toml"

# Discovery -> tailoring -> your application -> what came back. Accepted is the offer you took, the one ending that
# isn't a loss, so like the rest after it, it closes the job.
STATUSES = (
    "new", "shortlisted", "needs_fix", "ready",
    "applied", "responded", "interviewing", "offer", "accepted",
    "rejected", "ghosted", "withdrawn", "passed", "closed",
)
ACTIVE = ("new", "shortlisted", "needs_fix", "ready", "applied", "responded", "interviewing", "offer")
# Only the fact checker's verdict puts a job in these, through `pyrite finish`. No command or button sets them by hand.
CHECKER_ONLY = ("ready", "needs_fix")
# Logged when you ask for a job to be tailored next, which also gives a blocked draft a fresh set of tries.
TAILOR_REQUESTED = "tailor_requested"
# Logged by a run that asked Claude about a posting and got no single verdict back, and by one that met a posting with no
# text to judge (#808).
NO_VERDICT, NO_TEXT = "no_verdict", "no_text"
# Failed tries at a draft before the daily run stops retrying it. `fix_attempts` under [run] overrides this.
DEFAULT_FIX_ATTEMPTS = 6
# Event kinds for mail that might be a reply. Neither one changes a job's status.
REPLY_DETECTED = "reply_detected"
# An application on record, which every count and list asks for this way: one sent, and not a second record of another
# (jobs.joined_to, #942). EVER_SENT is any job sent, for what's kept whichever it is, such as its folder and its backups.
SENT = "applied_at IS NOT NULL AND joined_to IS NULL"
EVER_SENT = "applied_at IS NOT NULL"
REPLY_DISMISSED = "reply_dismissed"
# Mail from the employer that a check left out, on the timeline by its sender, subject and date alone. Neither is a reply, so
# nothing counts them and To do never shows them.
READ_AS_RECEIPT, CAME_BEFORE = "read_as_receipt", "came_before"
# Mail no address or name ties to one application for sure, which has something of this one's: listed on To do by its sender and
# subject until you dismiss it, log a status on the job, or it has been there MAY_BE_DAYS. It's no reply, and nothing counts it as one.
MAY_BE_ABOUT, ABOUT_DISMISSED = "may_be_about", "may_be_about_dismissed"
MAY_BE_DAYS = 14
# How the two statuses the board check sets on a sent application are noted, by which they're told from yours: the
# start of the line that marks one ghosted, and the whole of the one that puts it back once its posting is up again.
AUTO_GHOSTED = "The posting came down"
AUTO_WAITING = "The posting is back up, so this is waiting to hear again"
# The same, asked of a row of events. A status the board check set says nothing about mail, so it never settles a reply
# (#747).
BY_BOARD_CHECK = (f"((kind = 'ghosted' AND detail LIKE '{AUTO_GHOSTED} on %nothing came back in %') "
                  f"OR (kind = 'applied' AND detail = '{AUTO_WAITING}'))")
# How Reopen notes its status. It logs nothing the mail said, so it settles none either: on a job marked ghosted with an
# invitation waiting, it's the first button there, and on an offer you took, the one to press when mail takes it back.
REOPENED = "Reopened"
# How Back a stage notes its status, which takes back a move made by mistake, and so all that move settled (`taken_back`).
MOVED_BACK = "Moved back a stage"
# A status line neither you nor the mail had a say in, which settles no mail. One with no detail is a plain status.
SETTLES_NOTHING = (f"COALESCE({BY_BOARD_CHECK} OR kind IN ('applied', 'offer') AND detail = '{REOPENED}' "
                   f"OR kind IN ('applied', 'responded', 'interviewing') AND detail = '{MOVED_BACK}', 0)")
# Logged when you reach out about an application, such as a note to the hiring manager. It doesn't change the status.
REACHED_OUT = "reached_out"
# Where each kind of to-do item sits on To do, as its "rank", most urgent first (#534). What can't wait leads: a possible
# scam or reply, an interview today or tomorrow and an interview's or offer's next step, then anything closing within
# two days. Then the drafts to send, the morning's main action, then the week's interviews and the rounds just over
# (#558), then blocked drafts, which one edit can make today's to send, and what closes within `decide_days` (#589),
# then postings waiting to be judged, then what setup still needs, then what's due, such as a follow-up, then what else
# needs fixing or a decision, and last what can wait.
(TODO_URGENT, TODO_CLOSING, TODO_SEND, TODO_ROUND, TODO_BLOCKED, TODO_JUDGE, TODO_SETUP, TODO_DUE, TODO_FIX,
 TODO_LATER) = range(10)

# What a new database is made with, and the first step an older one takes. A change after it is a step of its own under
# MIGRATIONS, below, and never an edit here: a database already past the first step wouldn't get the edit.
SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY,
    source_key TEXT NOT NULL,
    source_id TEXT NOT NULL,
    dedupe_key TEXT,
    company TEXT NOT NULL,
    title TEXT NOT NULL,
    location TEXT DEFAULT '',
    location_kind TEXT DEFAULT '',
    workplace TEXT DEFAULT '',
    url TEXT DEFAULT '',
    description TEXT DEFAULT '',
    comp TEXT DEFAULT '',
    posted_at TEXT,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    posting_closed_at TEXT,
    score INTEGER DEFAULT 0,
    score_reasons TEXT DEFAULT '[]',
    track TEXT DEFAULT '',
    flags TEXT DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'new',
    status_changed_at TEXT,
    fit TEXT DEFAULT '',
    fit_reason TEXT DEFAULT '',
    priority INTEGER DEFAULT 0,
    app_folder TEXT DEFAULT '',
    files TEXT DEFAULT '[]',
    check_result TEXT DEFAULT '',
    ready_at TEXT,
    applied_at TEXT,
    response_at TEXT,
    interview_at TEXT,
    offer_at TEXT,
    closed_out_at TEXT,
    next_action TEXT DEFAULT '',
    next_action_date TEXT,
    notes TEXT DEFAULT '',
    first_posted_at TEXT,
    reposts INTEGER DEFAULT 0,
    redates INTEGER DEFAULT 0,
    last_reposted_at TEXT,
    UNIQUE (source_key, source_id)
);
CREATE INDEX IF NOT EXISTS jobs_status ON jobs (status);
CREATE INDEX IF NOT EXISTS jobs_dedupe ON jobs (dedupe_key);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    job_id INTEGER NOT NULL REFERENCES jobs (id),
    ts TEXT NOT NULL,
    kind TEXT NOT NULL,
    detail TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS events_job ON events (job_id);
CREATE TABLE IF NOT EXISTS listings (
    source_key TEXT NOT NULL,
    source_id TEXT NOT NULL,
    job_id INTEGER NOT NULL REFERENCES jobs (id),
    location TEXT DEFAULT '',
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    posted_at TEXT,
    PRIMARY KEY (source_key, source_id)
);
CREATE INDEX IF NOT EXISTS listings_job ON listings (job_id);
CREATE TABLE IF NOT EXISTS rejected (
    source_key TEXT NOT NULL,
    source_id TEXT NOT NULL,
    reason TEXT,
    ts TEXT NOT NULL,
    company TEXT,
    title TEXT,
    location TEXT,
    workplace TEXT,
    listed TEXT,
    PRIMARY KEY (source_key, source_id)
);
CREATE TABLE IF NOT EXISTS source_status (
    source_key TEXT PRIMARY KEY,
    company TEXT,
    last_run TEXT,
    last_ok TEXT,
    last_error TEXT DEFAULT '',
    last_count INTEGER DEFAULT 0,
    tracked_since TEXT,
    left_out TEXT,
    listed_at TEXT,
    empty_since TEXT,
    missed TEXT,
    workplaces_read TEXT
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    stats TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS briefings (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,
    body TEXT NOT NULL,
    named TEXT
);
CREATE TABLE IF NOT EXISTS claude_runs (
    id INTEGER PRIMARY KEY,
    job_id INTEGER REFERENCES jobs (id),
    ts TEXT NOT NULL,
    kind TEXT NOT NULL,
    ok INTEGER NOT NULL DEFAULT 1,
    seconds REAL DEFAULT 0,
    turns INTEGER,
    input_tokens INTEGER,
    output_tokens INTEGER,
    cost_usd REAL,
    why TEXT
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    started_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    finished_at TEXT,
    ok INTEGER,
    detail TEXT DEFAULT '',
    problem TEXT,
    cleared_at TEXT,
    pid TEXT,
    pid_started TEXT,
    args TEXT
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS mail_alerts (
    id INTEGER PRIMARY KEY,
    message_id TEXT NOT NULL UNIQUE,
    ts TEXT NOT NULL,
    job_id INTEGER REFERENCES jobs (id),
    sender TEXT DEFAULT '',
    subject TEXT DEFAULT '',
    date TEXT,
    reasons TEXT DEFAULT '[]',
    dismissed_at TEXT,
    excerpt TEXT DEFAULT ''
);
-- What a possible reply looked like, beside its timeline line: a rejection, a receipt or a response, and the start of
-- its text made plain. The text is cleared after a while, and never goes to Claude.
CREATE TABLE IF NOT EXISTS reply_mail (
    detail TEXT PRIMARY KEY,
    ts TEXT NOT NULL,
    kind TEXT DEFAULT '',
    excerpt TEXT DEFAULT ''
);
-- Work search activities you logged yourself, for unemployment benefits: ones Pyrite can't know, such as a job fair or
-- an application made in person. Applications, outreach and interviews on a job are counted from the job. One taken
-- off keeps its row, with the time, so it can be put back.
CREATE TABLE IF NOT EXISTS work_search (
    id INTEGER PRIMARY KEY,
    day TEXT NOT NULL,
    kind TEXT NOT NULL,
    employer TEXT DEFAULT '',
    position TEXT DEFAULT '',
    method TEXT DEFAULT '',
    contact TEXT DEFAULT '',
    result TEXT DEFAULT '',
    note TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    removed_at TEXT
);
CREATE INDEX IF NOT EXISTS work_search_day ON work_search (day);
-- Activities Pyrite counted from a job that you took off the work search record, such as an application marked sent by
-- mistake, by their name on the record ("applied-12") and day. Putting one back deletes its row. The day is part of the
-- key, so a later activity under the same name, such as an interview on another day, still counts.
-- Interview rounds and the people on a job (interviews.py).
CREATE TABLE IF NOT EXISTS rounds (
    id INTEGER PRIMARY KEY,
    job_id INTEGER NOT NULL REFERENCES jobs (id),
    at TEXT NOT NULL,
    kind TEXT NOT NULL,
    with_whom TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS rounds_job ON rounds (job_id);
CREATE TABLE IF NOT EXISTS people (
    id INTEGER PRIMARY KEY,
    job_id INTEGER NOT NULL REFERENCES jobs (id),
    name TEXT NOT NULL,
    role TEXT DEFAULT '',
    email TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS people_job ON people (job_id);
CREATE TABLE IF NOT EXISTS work_search_off (
    activity TEXT NOT NULL,
    day TEXT NOT NULL,
    removed_at TEXT NOT NULL,
    PRIMARY KEY (activity, day)
);
-- Each problem Pyrite's health checks found with Pyrite itself (health.py): opened when a check first warns or fails,
-- resolved when it's right again. `notified_at` is when a notification said so, which a recovery is told only after.
CREATE TABLE IF NOT EXISTS health_incidents (
    id INTEGER PRIMARY KEY,
    check_id TEXT NOT NULL,
    state TEXT NOT NULL,
    opened_at TEXT NOT NULL,
    resolved_at TEXT,
    detail TEXT DEFAULT '',
    notified_at TEXT
);
-- One open incident a check at most, even when the dashboard and a run record at once.
CREATE UNIQUE INDEX IF NOT EXISTS health_incidents_open ON health_incidents (check_id) WHERE resolved_at IS NULL;
"""


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def write_private(path: Path, text: str) -> None:
    """Write a file only this account can read. It's made that way, never narrowed afterwards, so there's no moment when
    another account could open it, and it replaces the old one whole. Windows has no such modes, so there it's written
    as any other file is."""
    if os.name == "nt":
        path.write_text(text, encoding="utf-8")
        return
    staging = path.with_name(f".{path.name}.{secrets.token_hex(6)}")
    handle = os.open(staging, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(text)
        os.replace(staging, path)
    except BaseException:
        staging.unlink(missing_ok=True)
        raise


def today_plus(days: int) -> str:
    return (datetime.now().astimezone() + timedelta(days=days)).date().isoformat()


class ConfigError(ValueError):
    """search.toml can't be used as it is. The message is one line that names the setting or line to fix."""


# The settings that must be numbers, by table. Written as text, such as min_score = "forty", each would otherwise fail
# far from here, as a TypeError in the middle of a pan or a rescore. Two that only one part reads are apart, and go on with
# their defaults (_unusable): decide_days and lookback_days.
NUMBERS = {
    "run": ("triage_per_day", "tailor_per_day", "min_score", "tailor_min_score", "relocate_min_score", "follow_up_days", "quiet_days",
            "ghost_after_down_days", "fix_attempts", "max_calls", "max_calls_week"),
    "freshness": ("new_days", "older_points", "repost_penalty", "redate_penalty", "max_penalty", "redate_tolerance_days",
                  "came_back_after_days", "ghost_age_days", "ghost_repost_count", "ghost_age_if_reposted",
                  "interest_points", "near_points"),
    "promote": ("city_points", "industry_points", "mentions_needed"),
    "relocation": ("current_pay", "housing_share"),
}
# Of those, the ones a list is cut at or that are printed with a sign, which 2.5 can't be.
WHOLE = {"run": ("triage_per_day", "tailor_per_day"), "promote": ("city_points", "industry_points")}
# The ones under [freshness] that are read with int(), so nan or "five" stops what reads them. Each reader has its own default.
COUNTED = ("near_points", "interest_points", "elsewhere_penalty", "rare_points", "rare_max", "turned_down_penalty", "turned_down_days")
# What stands in for a line that's missing under [run], or for all of [run] when its heading is gone or misspelled: the
# numbers a new workspace starts with.
RUN_DEFAULTS = {"triage_per_day": 20, "tailor_per_day": 5, "min_score": 25, "tailor_min_score": 25, "follow_up_days": 7, "quiet_days": 30}
# The same for [freshness], as the example has them.
FRESHNESS_DEFAULTS = {"new_days": 7, "age_points": [[3, 30], [7, 20], [14, 10], [30, 0], [90, -10]], "older_points": -20, "repost_penalty": 15,
                      "redate_penalty": 10, "max_penalty": 45, "redate_tolerance_days": 2, "came_back_after_days": 2, "ghost_age_days": 90,
                      "ghost_repost_count": 2, "ghost_age_if_reposted": 45}
STAND_INS: dict[str, dict[str, Any]] = {"run": RUN_DEFAULTS, "freshness": FRESHNESS_DEFAULTS}
# The lists under [scoring]. Without one the pages open, and a board check stops (scoring_missing).
SCORING_LISTS = ("level_top", "level_mid", "exclude_titles", "keywords", "flags")
# The tables nothing opens without, and the ones only a page or two reads, for one that's written as a value: `run = 5`.
TABLES = ("run", "dashboard", "skills", "freshness", "location", "scoring")
LESSER_TABLES = ("claude", "culture", "inbox", "market", "promote", "relocation")
# The switches that let something reach the internet. Anything but true or false counts as off, so
# check_updates = "false" doesn't go on asking GitHub (#800).
REACHES_OUT = {"dashboard": ("check_updates", "auto_update"), "skills": ("research",)}


# How hard Claude Code can be asked to think, as its --effort takes it. `effort` under [claude] is one of these.
EFFORTS = ("low", "medium", "high", "xhigh", "max")
# A model's name or alias, such as "sonnet" or "claude-sonnet-5-5". It goes on Claude Code's command line, so it
# starts with a letter or digit and can never read as an option.
MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:\[\]-]{0,79}")


def _is_number(value) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _as_text(value: Any) -> str:
    """A setting's value as a message shows it."""
    return json.dumps(value, ensure_ascii=False, default=str)


def _countable(value: Any) -> bool:
    """Whether int() takes it, as what reads near_points and decide_days asks: "5" and true too, and not nan."""
    try:
        int(value)
    except (TypeError, ValueError, OverflowError):
        return False
    return True


def _unusable(table: str, key: str, value: Any) -> bool:
    """Whether a value would break the one part of Pyrite that reads it, such as the run's line for tailor_per_day = 2.5, so
    settled() leaves it out and its default stands in."""
    if key in WHOLE.get(table, ()):
        return not isinstance(value, int)
    if (table, key) == ("inbox", "lookback_days"):
        return isinstance(value, str) or not _countable(value)
    return (table == "freshness" and key in COUNTED or (table, key) == ("run", "decide_days")) and not _countable(value)


def config_problems(cfg: dict[str, Any]) -> list[str]:
    """Settings Pyrite can't use, each as a sentence naming it: a number written as text, a model or effort under
    [claude] that Claude Code wouldn't take, or a [scoring] list whose entries aren't the [pattern, points] pairs it
    needs. One of these stops the dashboard and every run, so only a value the dashboard could never open with belongs
    here. One that breaks a part of Pyrite, or that it can go on with, is config_warnings()'s."""
    problems = [f"{table} is {_as_text(cfg[table])}, which needs to be a table: a [{table}] heading, with its settings under it."
                for table in TABLES if cfg.get(table) and not isinstance(cfg[table], dict)]
    if problems:
        return problems  # The rest is read from inside them.
    for table, keys in NUMBERS.items():
        section = cfg.get(table)
        if not isinstance(section, dict):
            continue
        for key in keys:
            if key in section and not _is_number(section[key]):
                problems.append(f"{key} under [{table}] is {_as_text(section[key])}, which needs to be a number, written without quotes.")
    claude = cfg.get("claude")
    if isinstance(claude, dict):
        model, effort = claude.get("model"), claude.get("effort")
        if model is not None and not (isinstance(model, str) and MODEL_NAME.fullmatch(model)):
            problems.append(f"model under [claude] is {json.dumps(model)}, which isn't a model's name. Use one such as "
                            "\"sonnet\" or \"claude-sonnet-5-5\", or take the line out for Claude Code's default.")
        if effort is not None and effort not in EFFORTS:
            problems.append(f"effort under [claude] is {json.dumps(effort)}, which needs to be one of {', '.join(EFFORTS)}. "
                            "Take the line out for Claude Code's default.")
    ages = (cfg.get("freshness") or {}).get("age_points", [])
    if not isinstance(ages, list) or not all(isinstance(row, list) and len(row) == 2 and all(map(_is_number, row)) for row in ages):
        problems.append("age_points under [freshness] needs pairs of numbers, such as [[3, 30], [7, 20]].")
    scoring = cfg.get("scoring") or {}
    for key, shape, size in (("keywords", "['pattern', points]", 2), ("flags", "['Label', 'pattern', points]", 3)):
        for entry in scoring.get(key) or []:
            if not (isinstance(entry, list) and len(entry) == size and all(isinstance(part, str) for part in entry[:-1])
                    and _is_number(entry[-1])):
                problems.append(f"{key} under [scoring] has {json.dumps(entry)}, where each entry needs to be {shape}.")
                break
    for table, keys in PATTERN_LISTS.items():
        section = cfg.get(table)
        if not isinstance(section, dict):
            continue
        for key in keys:
            if key in section and not _is_strings(section[key]):
                problems.append(_not_a_list(f"{key} under [{table}]", key, section[key]))
    tracks = cfg.get("track", [])
    if not isinstance(tracks, list) or not all(isinstance(track, dict) for track in tracks):
        problems.append("the roles need a [[track]] heading each, with two pairs of brackets, and a name and titles under it.")
        tracks = []
    for at, track in enumerate(tracks, 1):
        name = track.get("name")
        if not (isinstance(name, str) and name.strip()):
            # Its name is what a kept posting is filed under, so without one the first posting it matched would fail.
            problems.append(f"[[track]] number {at} has no name. Give it one, such as name = \"Data engineering\".")
            name = f"number {at}"
        if "title" in track and not _is_strings(track["title"]):
            problems.append(_not_a_list(f"title under the [[track]] named {name}", "title", track["title"]))
        if "titles" in track and not (isinstance(track["titles"], str) or _is_strings(track["titles"])):
            problems.append(_not_a_list(f"titles under the [[track]] named {name}", "titles", track["titles"]))
    # Here, so this module still loads before every other one of Pyrite's, as it always has.
    from . import aiusage, dealbreakers, nearby, places, relocate, secondcopy, worksearch
    problems += (relocate.problems(cfg) + nearby.problems(cfg) + worksearch.problems(cfg) + dealbreakers.problems(cfg)
                 + aiusage.problems(cfg) + secondcopy.problems(cfg) + places.problems(cfg))
    return problems


def _table(cfg: dict[str, Any], name: str) -> dict[str, Any]:
    held = cfg.get(name)
    return held if isinstance(held, dict) else {}


def promote_read(cfg: dict[str, Any]) -> tuple[dict[str, Any], list[tuple[str, str]]]:
    """[promote] as Pyrite reads it, without what it can't use, and what it left out, as config_warnings() says it. A save
    from the page is refused over any of it but points, which the page would otherwise take out of the file unseen. A
    pattern that doesn't compile stays, so the page can show it to be mended, and promote_compiles() leaves it out."""
    promote, found = {**_table(cfg, "promote")}, []
    for key in WHOLE["promote"]:
        if key in promote and _unusable("promote", key, promote[key]):
            if _is_number(promote[key]):  # Anything else is config_problems()'s.
                found.append(("promote.points", f"{key} under [promote] is {_as_text(promote[key])}, which needs to be a whole number, "
                              "written without quotes. Until then it counts as 0."))
            del promote[key]

    def pointed(item: dict[str, Any], whose: str, instead: str) -> dict[str, Any]:
        if "points" not in item or isinstance(item["points"], int):
            return item
        found.append(("promote.points", f"points for {whose} is {_as_text(item['points'])}, which needs to be a whole number, "
                      f"written without quotes. Until then Pyrite uses {instead}."))
        return {key: value for key, value in item.items() if key != "points"}

    cities = promote.get("cities") or []
    if not isinstance(cities, list):
        found.append(("promote.cities", f"cities under [promote] is {_as_text(cities)}, which needs to be a list, such as "
                      "cities = [{ name = \"Springfield, IL\" }]. Until then none counts."))
        cities = []
    kept = []
    for city in cities:
        match = city.get("match") if isinstance(city, dict) else None
        if not isinstance(city, dict) or not (city.get("name") or isinstance(match, str) and match):
            found.append(("promote.cities", f"cities under [promote] has {_as_text(city)}, which needs a name, such as "
                          "{ name = \"Springfield, IL\" }. Until then it doesn't count."))
            continue
        whose = f"the city {_as_text(city.get('name') or match)} under [promote]"
        if match and not isinstance(match, str):
            found.append(("promote.cities", f"match for {whose} is {_as_text(match)}, which needs to be a pattern in quotes. Until then "
                          "it counts by its name."))
            city = {key: value for key, value in city.items() if key != "match"}
        kept.append(pointed(city, whose, "city_points"))
    if "cities" in promote:
        promote["cities"] = kept

    industries = promote.get("industry") or []
    if not isinstance(industries, list) or not all(isinstance(item, dict) for item in industries):
        found.append(("promote.industry", "the industries need a [[promote.industry]] heading each, with two pairs of brackets, "
                      "and a name under it. Until then none counts."))
        industries = []
    kept = []
    for at, item in enumerate(industries, 1):
        name = item.get("name")
        if not (isinstance(name, str) and name):
            found.append(("promote.industry", f"[[promote.industry]] number {at} has no name. Give it one, such as name = \"Robotics\". "
                          "Until then it doesn't count."))
            continue
        whose = f"the industry {_as_text(name)}"
        item = pointed({**item}, whose, "industry_points")
        for key in ("terms", "companies", "wants"):
            if key in item and not (isinstance(item[key], list) if key == "wants" else _is_strings(item[key])):
                found.append(("promote.industry", f"{_not_a_list(f'{key} for {whose}', key, item.pop(key))} Until then it's left out."))
        for want in item.get("wants", []):
            if not (isinstance(want, dict) and isinstance(want.get("name"), str) and want["name"] and isinstance(want.get("match", ""), str)):
                found.append(("promote.industry", f"wants for {whose} has {_as_text(want)}, which needs a name in quotes, such as "
                              "{ name = \"Firmware\" }, and any match in quotes too. Until then it's left out."))
                item["wants"] = [other for other in item["wants"] if other is not want]
        kept.append(item)
    if "industry" in promote:
        promote["industry"] = kept
    return promote, found


def searched_read(cfg: dict[str, Any]) -> tuple[dict[str, Any], list[tuple[str, str]]]:
    """[watch], [pay] and [[manual_check]] as Pyrite reads them, those of them that search.toml has, without what it can't
    use, and what it left out, as config_warnings() says it. Any of it stopped every page without naming the setting (#938)."""
    read: dict[str, Any] = {}
    found = []
    if "watch" in cfg:
        read["watch"] = {}
        # A company written wrong under its board's heading is discover.watch_problem()'s to say.
        needs = "needs a heading for each kind of board, such as [watch.greenhouse], with a company on each line under it, such as acme = \"Acme\""
        if not isinstance(cfg["watch"], dict):
            found.append(("watch", f"watch is {_as_text(cfg['watch'])}, and it {needs}. Until then no board is checked."))
        for kind, boards in _table(cfg, "watch").items():
            if isinstance(boards, dict):
                read["watch"][kind] = boards
            else:
                found.append((f"watch.{kind}", f"{kind} under [watch] is {_as_text(boards)}, and [watch] {needs}. Until then it isn't checked."))
    if "pay" in cfg:
        read["pay"] = {**_table(cfg, "pay")}
        if not isinstance(cfg["pay"], dict):
            found.append(("pay", f"pay is {_as_text(cfg['pay'])}, which needs to be a table: a [pay] heading, with its settings under it. "
                          "Until then Pyrite reads it as empty."))
        currency, points = read["pay"].get("currency"), read["pay"].get("points")
        if currency is not None and not isinstance(currency, str):
            found.append(("pay.currency", f"currency under [pay] is {_as_text(currency)}, which needs to be a currency's three letters in quotes, such as "
                          "\"USD\". Until then Pyrite uses USD."))
            del read["pay"]["currency"]
        if points is not None and not _countable(points):
            found.append(("pay.points", f"points under [pay] is {_as_text(points)}, which needs to be a whole number, written without quotes. "
                          "Until then Pyrite uses its own."))
            del read["pay"]["points"]
    if "manual_check" in cfg:
        read["manual_check"] = []
        needs = "a [[manual_check]] heading each, with two pairs of brackets, and a name under it"
        if not isinstance(cfg["manual_check"], list):
            found.append(("manual_check", f"manual_check is {_as_text(cfg['manual_check'])}, and what you check by hand needs {needs}. "
                          "Until then none is listed."))
        for entry in cfg["manual_check"] if isinstance(cfg["manual_check"], list) else []:
            if isinstance(entry, dict) and isinstance(entry.get("name"), str) and entry["name"].strip():
                said = {key: entry[key] if isinstance(entry.get(key), str) else "" for key in ("url", "why")}
                read["manual_check"].append({**entry, **said})
                found += [("manual_check", f"{key} for {_as_text(entry['name'])} under [[manual_check]] is {_as_text(entry[key])}, which needs to be text in "
                           "quotes. Until then it's left out.") for key in said if key in entry and not isinstance(entry[key], str)]
            else:
                found.append(("manual_check", f"manual_check has {_as_text(entry)}, and what you check by hand needs {needs}. Until then it isn't listed."))
    return read, found


# What Settings › Cities and industries can mend: a pattern promote_compiles() found, and a city listed two ways.
PROMOTE_PATTERNS, PROMOTE_CITIES = "promote.patterns", "promote.same_city"


def promote_compiles(promote: dict[str, Any]) -> tuple[dict[str, Any], list[tuple[str, str]]]:
    """[promote], as promote_read() gives it, without the patterns that don't compile, and what it left out: such a city goes
    by its name, if it has one, and such an industry by its other terms. It only orders what you see and widens what's kept,
    so no board check stops for one."""
    promote, found, cities = {**promote}, [], []
    for city in promote.get("cities", []):
        match, name = city.get("match"), city.get("name")
        if match and not _reads(match):
            meanwhile = "it counts by its name" if name else "it doesn't count"
            found.append((PROMOTE_PATTERNS, f"match for the city {_as_text(name or match)} under [promote] is {_as_text(match)}, which isn't a valid "
                          f"pattern. Until then {meanwhile}."))
            if not name:
                continue
            city = {key: value for key, value in city.items() if key != "match"}
        cities.append(city)
    if "cities" in promote:
        promote["cities"] = cities
    industries = []
    for item in promote.get("industry", []):
        bad = [term for term in item.get("terms", []) if not _reads(term)]
        found += [(PROMOTE_PATTERNS, f"terms for the industry {_as_text(item['name'])} has {_as_text(term)}, which isn't a valid pattern. "
                   "Until then that one is left out.") for term in bad]
        industries.append({**item, "terms": [term for term in item["terms"] if term not in bad]} if bad else item)
    if "industry" in promote:
        promote["industry"] = industries
    return promote, found


def scoring_missing(cfg: dict[str, Any]) -> list[str]:
    """What [scoring] lacks, each as a sentence. A board check stops by it (discover.check_patterns), since with no points or
    titles to go by it would leave out most of what it kept, and take what it left out."""
    scoring = _table(cfg, "scoring")
    waits = "Until then no board check runs."
    if not scoring:
        return [f"There's no [scoring] heading with settings under it, so no posting gets points for what it asks for. {waits}"]
    return [f"{key} under [scoring] isn't there, so Pyrite goes on with none. Write {key} = [] if that's what you want. {waits}"
            for key in SCORING_LISTS if key not in scoring]


def config_warnings(cfg: dict[str, Any]) -> list[tuple[str, str]]:
    """Settings that aren't what they need to be and that Pyrite goes on with, each as (its id, as "run.fix_attempts", a
    sentence naming it that says what Pyrite does meanwhile). For search.toml as it's written: load_config() has already
    settled what it gives (settled). `pyrite doctor`, Profile and To do say them, and nothing stops for one."""
    from . import options, settings  # Here, since they're built on nearly everything that reads this module.

    found = []
    for table, defaults in STAND_INS.items():
        held = cfg.get(table)
        if not held:
            found.append((next(f"{table}.{key}" for key in defaults), f"There's no [{table}] heading with settings under it, so Pyrite uses its own: "
                          f"{', '.join(f'{key} = {value}' for key, value in defaults.items())}."))
        elif isinstance(held, dict):
            found += [(f"{table}.{key}", f"{key} under [{table}] isn't there, so Pyrite uses {value}.") for key, value in defaults.items() if key not in held]
    for name in (*TABLES, *LESSER_TABLES):
        if name in cfg and not isinstance(cfg[name], dict) and (name not in (*STAND_INS, "scoring") or cfg[name]):
            found.append((name, f"{name} is {_as_text(cfg[name])}, which needs to be a table: a [{name}] heading, with its settings "
                                "under it. Until then Pyrite reads it as empty."))
    if not cfg.get("scoring") or isinstance(cfg["scoring"], dict):
        found += [("scoring", said) for said in scoring_missing(cfg)]
    stops = config_problems(cfg)
    for id, field in options.FIELDS.items():
        value = _table(cfg, field["table"]).get(field["key"])
        said = f"{field['key']} under [{field['table']}] is "
        if value is not None and not any(problem.startswith(said) for problem in stops) and (why := options.warning(field, value)):
            instead = f" Until then Pyrite uses {field['default']}." if _unusable(field["table"], field["key"], value) else ""
            found.append((id, f"{said}{_as_text(value)}, which needs to be {why}{instead}"))
    for key, value in _table(cfg, "freshness").items():
        said = f"{key} under [freshness] is "
        if f"freshness.{key}" not in options.FIELDS and _unusable("freshness", key, value) and not any(problem.startswith(said) for problem in stops):
            found.append((f"freshness.{key}", f"{said}{_as_text(value)}, which needs to be a whole number, written without quotes. "
                          "Until then Pyrite uses its own."))
    promote, unread = promote_read(cfg)
    cities = [city["name"] for city in promote.get("cities", []) if isinstance(city.get("name"), str)]
    # Settings refuses its next save for one of these, so it's said before then (#938).
    found += [(PROMOTE_CITIES, said) for said in settings.same_cities(cities)]
    return found + unread + promote_compiles(promote)[1] + searched_read(cfg)[1]


def settled(cfg: dict[str, Any]) -> dict[str, Any]:
    """The settings as everything reads them: search.toml's, with a value for each line missing under [run] and [freshness],
    a table for each one that's written as a value, off for a switch that reaches the internet and isn't true or false, and
    nothing that would break what reads it (_unusable, promote_read, searched_read)."""
    cfg = {name: {} if name in (*TABLES, *LESSER_TABLES) and not isinstance(value, dict) else value for name, value in cfg.items()}
    for table in ("run", "freshness", "inbox"):
        if table in cfg:
            cfg[table] = {key: value for key, value in cfg[table].items() if not _unusable(table, key, value)}
    for table, defaults in STAND_INS.items():
        cfg[table] = {**defaults, **_table(cfg, table)}
    if "promote" in cfg:
        cfg["promote"] = promote_compiles(promote_read(cfg)[0])[0]
    cfg.update(searched_read(cfg)[0])
    for name, keys in REACHES_OUT.items():
        if name in cfg:
            cfg[name] = {**cfg[name], **{key: False for key in keys if not isinstance(cfg[name].get(key, False), bool)}}
    if problems := guard_problems(cfg):
        cfg[GUARD_UNREAD], cfg["guard"] = problems, guard_read(_table(cfg, "guard"))
    if not isinstance(_table(cfg, "candidate").get("name"), str):
        cfg["candidate"] = {**_table(cfg, "candidate"), "name": ""}
    return cfg


# Lists of patterns, by table. One written without its brackets, such as local = "Oregon", would otherwise be read a
# letter at a time, and a single letter matches nearly every posting.
PATTERN_LISTS = {
    "location": ("local", "local_exact", "remote_home", "remote_elsewhere"),
    "scoring": ("exclude_titles", "level_top", "level_mid"),
}


def _is_strings(value) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _not_a_list(where: str, key: str, value) -> str:
    shown = json.dumps(value, ensure_ascii=False)
    fixed = f"{key} = [{shown}]" if isinstance(value, str) else f'{key} = ["..."]'
    return f"{where} is {shown}, which needs to be a list in brackets, such as {fixed}."


def _relative(path: Path) -> str:
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


class UnreadableFile(ConfigError):
    """A profile file or an approved source is there and can't be read. Nothing is judged or saved as though it were
    empty: what it holds, such as the names under "Do not use", would be let through unseen (#838)."""


def unreadable(path: Path, err: Exception) -> UnreadableFile:
    """The one error for a file that can't be read, which names it and says what to do."""
    if isinstance(err, UnicodeError):
        return UnreadableFile(f"{_relative(path)} can't be read, since it isn't saved as UTF-8 text. Save it as UTF-8 and "
                              "try again.")
    return UnreadableFile(f"{_relative(path)} can't be read ({getattr(err, 'strerror', None) or err}). Close anything that "
                          "has it open, check that you may read it, and try again.")


def _refuse_link_away(path: Path) -> None:
    """Raise UnreadableFile for a file that's missing only because it, or a folder it's in, is a link to somewhere that
    isn't there now, such as a drive that's unplugged."""
    if any(os.path.lexists(at) and not os.path.exists(at) for at in (path, *path.parents)):
        raise UnreadableFile(f"{_relative(path)} can't be read, since it's a link to somewhere that isn't there now, such "
                             "as a drive that isn't connected. Connect it, or put the file itself there, and try again.")


def refuse_nuls(path: Path, text: str) -> str:
    """The text of a file you write, unless NUL characters stand in it, which UTF-8 allows and no editor types: a power cut
    can leave them in place of the text, and UTF-16 has one beside each letter."""
    if "\0" in text:
        raise UnreadableFile(f"{_relative(path)} can't be read, since some of its text is NUL characters, as a power cut or "
                             "a save in another encoding than UTF-8 can leave. Put back an earlier copy, or save it as "
                             "UTF-8, and try again.")
    return text


def source_bytes(path: Path) -> bytes | None:
    """What an approved source holds, or None when there's no such file. Raises UnreadableFile for one that's there and
    can't be read."""
    try:
        return path.read_bytes()
    except (FileNotFoundError, NotADirectoryError):
        _refuse_link_away(path)
        return None
    except OSError as err:
        raise unreadable(path, err) from None


def source_text(path: Path) -> str:
    """An approved source's text, its line endings made \\n, or "" when there's no such file. Raises UnreadableFile for one
    that's there and can't be read as UTF-8."""
    try:
        return refuse_nuls(path, (source_bytes(path) or b"").decode("utf-8")).replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError as err:
        raise unreadable(path, err) from None


FACTS = "profile/facts.md"
BLANK_PROFILE = Path(__file__).parent / "blank"  # The profile files `pyrite init --blank` writes.
CONFIG = "profile/search.toml"
# What every draft is judged by under [guard], and how a new workspace writes each. The patterns are any or none of them.
GUARD_RULES = {"approved_sources": "['profile/facts.md', 'profile/approved-terms.txt', 'profile/resume.md', 'profile/cover-letter.md']",
               "heading_source": "'profile/resume.md'", "unsupported": "[] if there's nothing it should block"}
GUARD_PATTERNS = ("forbidden", "unsupported", "disclaimers")
GUARD_UNREAD = "guard_unread"  # Where settled() keeps what guard_problems() found, since it gives a [guard] that reads.


class GuardProblem(NamedTuple):
    wrong: str
    fix: str
    pattern: bool = False  # Whether it's a pattern, or a heading, that can't be read, and not a rule that's gone.


def _reads(pattern: str) -> bool:
    try:
        re.compile(pattern)
    except re.error:
        return False
    return True


def guard_problems(cfg: dict[str, Any]) -> list[GuardProblem]:
    """Each rule under [guard] that's gone or can't be read, with how to put it right, and your name under [candidate],
    which a draft's top line and a letter's sign-off are held to. While there's one no draft is ready and nothing is
    checked: a check without its rules would let through what they block."""
    if GUARD_UNREAD in cfg:
        return cfg[GUARD_UNREAD]
    guard = _table(cfg, "guard")
    named = _name_problems(cfg)
    if not guard:
        return [*named, GuardProblem(f"There's no [guard] heading with settings under it in {CONFIG}, which is what every draft is checked by.",
                             "Put back an earlier copy of the file, or copy that part from example/profile/search.toml and make it yours.")]
    found = named
    for key in dict.fromkeys((*GUARD_RULES, *GUARD_PATTERNS)):
        where, value = f"{key} under [guard] in {CONFIG}", guard.get(key)
        if value is None:
            if key in GUARD_RULES:
                found.append(GuardProblem(f"{where} isn't there.", f"Add the line, such as {key} = {GUARD_RULES[key]}."))
        elif key == "heading_source":
            if not (isinstance(value, str) and value):
                found.append(GuardProblem(f"{where} is {_as_text(value)}, which needs to be a file's name in quotes.",
                                          f"Write it as {key} = {GUARD_RULES[key]}."))
        elif not _is_strings(value):
            found.append(GuardProblem(f"{where} is {_as_text(value)}, which needs to be a list.", "Write it in brackets, with each entry in quotes."))
        elif key in GUARD_PATTERNS and (bad := [pattern for pattern in value if not _reads(pattern)]):
            found.append(GuardProblem(f"{where} has '{bad[0]}', which isn't a valid pattern.",
                                      "A literal character such as ( or + needs a backslash before it.", True))
    return found


def _name_problems(cfg: dict[str, Any]) -> list[GuardProblem]:
    """Your name under [candidate], where it's there and isn't text (#938). One that's blank is setup's to ask for."""
    held = cfg.get("candidate", {})
    write = 'Write it as a [candidate] heading with name = "Your Name" under it.'
    if not isinstance(held, dict):
        return [GuardProblem(f"candidate in {CONFIG} is {_as_text(held)}, which needs to be a [candidate] heading with your name under it.", write, True)]
    if "name" in held and not isinstance(held["name"], str):
        return [GuardProblem(f"name under [candidate] in {CONFIG} is {_as_text(held['name'])}, which needs to be your name in quotes.",
                             'Write it as name = "Your Name".')]
    return []


def masters(cfg: dict[str, Any]) -> dict[str, str]:
    """Your master resume and letter, by the name a draft made from each has: the resume every draft's headings are held to,
    which [guard] names, and the letter Master resume and letter keeps."""
    held = _table(cfg, "guard").get("heading_source")
    return {"resume.md": held if isinstance(held, str) and held else "profile/resume.md", "cover-letter.md": "profile/cover-letter.md"}


def guard_read(guard: dict[str, Any]) -> dict[str, Any]:
    """[guard] with what guard_problems() names left out, for the pages to open with. Nothing is judged by it."""
    kept = {**guard}
    for key in dict.fromkeys(("approved_sources", *GUARD_PATTERNS)):
        value = guard[key] if _is_strings(guard.get(key)) else []
        kept[key] = [item for item in value if key == "approved_sources" or _reads(item)]
    if not (isinstance(guard.get("heading_source"), str) and guard["heading_source"]):
        kept["heading_source"] = "profile/resume.md"
    return kept


def unread_sources(cfg: dict[str, Any]) -> dict[str, str]:
    """Each file drafts are judged by that's there and can't be read, by its path, with what UnreadableFile says of it:
    the fact bank, the approved sources and the heading source, and search.toml for a rule in it (guard_problems).
    While one is, no draft is ready to send and nothing is asked of Claude that rests on them (#767)."""
    guard = _table(cfg, "guard")
    named = guard.get("approved_sources")
    found = {}
    for rel in dict.fromkeys([FACTS, *(named if isinstance(named, list) else []), guard.get("heading_source")]):
        if isinstance(rel, str) and rel:
            try:
                source_text(ROOT / rel)
            except UnreadableFile as err:
                found[rel] = str(err)
    for wrong, fix, _ in guard_problems(cfg)[:1]:
        found[CONFIG] = f"{wrong} {fix}"
    return found


def refuse_guard(cfg: dict[str, Any]) -> None:
    """Raise UnreadableFile for the first of guard_problems()."""
    for wrong, fix, _ in guard_problems(cfg):
        raise UnreadableFile(f"{wrong} {fix}")


def refuse_unread(cfg: dict[str, Any]) -> None:
    """Raise UnreadableFile for the first of unread_sources(), before Claude is asked for what the check would refuse."""
    for said in unread_sources(cfg).values():
        raise UnreadableFile(said)


def edited_text(path: Path) -> str:
    """A profile file's text as util.read_edited reads it, or "" when there's no such file. Raises UnreadableFile for one
    that's there and can't be read."""
    try:
        return refuse_nuls(path, util.read_edited(path))
    except (FileNotFoundError, NotADirectoryError):
        _refuse_link_away(path)
        return ""
    except (OSError, UnicodeDecodeError) as err:
        raise unreadable(path, err) from None


def read_config(path: Path) -> dict[str, Any]:
    """A search.toml, read. A byte-order mark is skipped, since Windows PowerShell 5.1 writes one. A file that isn't
    valid TOML raises ConfigError naming the line, such as "profile/search.toml line 28: Expected '=' after a key"."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as err:
        raise ConfigError(f"{_relative(path)} isn't saved as UTF-8 ({err.reason}). Save it as UTF-8 and try again.") from None
    return parse_config(text, _relative(path))


def backspaced(value: Any, keys: tuple[str, ...] = ()) -> list[str]:
    """Each setting in a search.toml as TOML reads it whose text has a backspace in it, by where it is, as
    "[guard] disclaimers". In double quotes TOML reads \\b as a backspace, which no one types on purpose: it's a
    pattern's word boundary, or a Windows path, written as it would be in single quotes (#377)."""
    if isinstance(value, str):
        return [f"[{'.'.join(keys[:-1])}] {keys[-1]}" if len(keys) > 1 else keys[0] if keys else ""] if "\b" in value else []
    found: list[str] = []
    if isinstance(value, dict):
        found = [where for key, item in value.items() for where in backspaced(item, (*keys, key))]
    elif isinstance(value, list):
        found = [where for item in value for where in backspaced(item, keys)]
    return list(dict.fromkeys(found))


def as_written(value: Any) -> Any:
    """A setting with each backspace read back as the \\b it was written as (see backspaced)."""
    if isinstance(value, str):
        return value.replace("\b", "\\b")
    if isinstance(value, dict):
        return {key: as_written(item) for key, item in value.items()}
    if isinstance(value, list):
        return [as_written(item) for item in value]
    return value


def parse_config(text: str, name: str) -> dict[str, Any]:
    """search.toml's text, read as read_config reads it. `name` is the file as an error names it. A \\b in double
    quotes reads as written, not as a backspace, which is what the example had for its "n't\\b" until #377, so a
    workspace copied from it needs no change; `pyrite doctor` notes where."""
    try:
        return as_written(tomllib.loads(text.removeprefix("﻿")))  # A byte order mark, as Notepad can save one.
    except tomllib.TOMLDecodeError as err:
        found = re.fullmatch(r"(.*) \(at line (\d+), column \d+\)", str(err), re.S)
        if found:
            raise ConfigError(f"{name} line {found[2]}: {found[1]}. Fix that line and try again.") from None
        # Something left open, such as a list with no closing bracket, is only found at the end, with no line to name.
        why = re.sub(r" \(at end of document\)$", "", str(err))
        raise ConfigError(f"{name}: {why} at the end of the file, so something above it, such as a list or a quote, "
                          "isn't closed. Fix that and try again.") from None


def load_config() -> dict[str, Any]:
    if not CONFIG_PATH.exists():
        raise SystemExit(f"There's no {CONFIG_PATH}. Copy example/profile/search.toml there, or make a new workspace with "
                         "`pyrite init ../my-job-search --name \"Your Name\"`, with your own name in the quotes, then run "
                         "`pyrite doctor`.")
    cfg = read_config(CONFIG_PATH)
    problems = config_problems(cfg)
    if problems:
        raise ConfigError(f"{_relative(CONFIG_PATH)}: {problems[0]}")
    return settled(cfg)


class Unusable(sqlite3.DatabaseError):
    """A database file Pyrite can't open or can't write. `str()` says which, and what to do, in plain words. `put_back` says
    whether putting back a copy is the way out, which the page then opens on (#797)."""

    def __init__(self, said: str, put_back: bool = False):
        super().__init__(said)
        self.put_back = put_back


class Newer(Unusable):
    """A database that code after this copy's has moved on, which this copy might misread."""


# How long a connection waits on another's write before SQLite gives up with "database is locked".
BUSY_SECONDS = 30
WAL_SECONDS = 2
# Less room than this on the disk makes a "disk I/O error" a full disk rather than a damaged file: SQLite says only
# that when the disk fills while it writes its journal.
FULL_BYTES = 64 * 1024 * 1024


def busy(err: BaseException) -> bool:
    """Whether SQLite said the database is in use, rather than wrong: worth trying again, and never a reason to move it."""
    code = (getattr(err, "sqlite_errorcode", 0) or 0) & 0xFF
    return isinstance(err, sqlite3.Error) and (code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) or "locked" in str(err))


def damaged(err: BaseException) -> bool:
    """Whether SQLite said the file isn't a whole database, which a copy put back mends."""
    code = (getattr(err, "sqlite_errorcode", 0) or 0) & 0xFF
    return isinstance(err, sqlite3.Error) and code in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)


# Where a copy is put back, for each message whose way out it is.
WHERE_PUT_BACK = "under Profile › Workspace and backup, or with `pyrite restore`"


def damaged_said(err: BaseException, path: Path | None = None) -> str:
    """Where the file is comes last, since the page's top line may have room only for the rest."""
    return (f"Pyrite can't use its database: {err}. If the file is damaged, put back your latest backup of it {WHERE_PUT_BACK}. "
            f"The file is {path or DB_PATH}.")


def _workspace_of(path: Path) -> Path | None:
    """The workspace whose own database this is, or None for the demo's and any file elsewhere."""
    if (path.parent.name, path.name) != ("data", "pyrite.db"):
        return None
    root = path.absolute().parents[1]
    return None if root.resolve() == EXAMPLE_ROOT else root


def lost(path: Path | None = None) -> str:
    """What to say when a workspace had a database and it's gone, or was left empty, or "" when there's one, or never was.

    An empty database looks exactly like a lost one: the search starts over, and the copies made of it each day push out
    the good ones (#753). So one is only started where nothing says there was one before: a copy of it here or in the
    second folder, one Put back set aside, what SQLite hadn't written into it yet, or what you sent, which only I applied
    keeps."""
    path = path or DB_PATH
    try:
        if path.stat().st_size:
            return ""
        empty = True
    except FileNotFoundError:
        empty = False
    except OSError:  # It can't be looked at, which SQLite says better.
        return ""
    root = _workspace_of(path)
    if root is None:
        return ""
    from . import backup, places, secondcopy  # Here, since they're built on this module.

    said, was = f"Pyrite's database {'is empty' if empty else 'is missing'}.", f"This workspace had one: {path}. Nothing was changed."
    if backup.copies(root) or secondcopy.has_one(root):
        return f"{said} Put back a copy {WHERE_PUT_BACK}. {was}"
    aside = max((found.name for found in path.parent.glob("pyrite-broken-*.db")), default="")
    # Not a -journal, which another process may have open as it makes a new workspace's.
    unwritten = path.with_name(f"{path.name}-wal")
    if not (aside or (unwritten.is_file() and unwritten.stat().st_size) or any((folder / SENT_FOLDER).exists() for folder in places.folders(root))):
        return ""
    return (f"{said} There's no copy in data/backups to put back, so look for the file where this computer keeps what was deleted, or "
            "what an antivirus took, and put it there again."
            + (f" data/{aside} is the last one that was set aside." if aside else "") + f" {was}")


def busy_said(path: Path | None = None) -> str:
    """What to say when another write held the database past the wait."""
    return (f"The database, {path or DB_PATH}, was busy with another write for over {BUSY_SECONDS} seconds, as with "
            "a long board check or another program that has it open, so this stopped. Try again in a few minutes.")


def disk_full(err: BaseException, path: Path | None = None) -> bool:
    """Whether SQLite stopped for want of room on the disk: it says so, or says only "disk I/O error" on a disk that's
    all but full."""
    code = (getattr(err, "sqlite_errorcode", 0) or 0) & 0xFF
    if code == sqlite3.SQLITE_FULL or "disk is full" in str(err):
        return True
    if code != sqlite3.SQLITE_IOERR and "disk I/O error" not in str(err):
        return False
    try:
        return shutil.disk_usage((path or DB_PATH).parent).free < FULL_BYTES
    except OSError:
        return False


def full_said(path: Path | None = None) -> str:
    return (f"The disk that holds {path or DB_PATH} is full, so Pyrite can't write to its database. Free some space on "
            "it, such as by emptying the recycle bin or deleting old downloads, then try again. The file isn't damaged.")


def reader(path: Path | None = None) -> sqlite3.Connection | None:
    """The database opened to read only, for a page that shows what it holds: no schema to set up and no write, so it
    never waits on a run that's writing, and None when there's no database yet. The caller closes it."""
    path = path or DB_PATH
    if not path.is_file():
        return None
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def _use_wal(conn) -> None:
    """Put the database in WAL mode, which it then stays in. While it isn't yet, SQLite says "locked" at once if another
    process is writing, as when two open a new database together, so it's asked again for WAL_SECONDS. Not for longer:
    a database that can't have WAL, as on a network share, is asked on every open."""
    deadline = time.monotonic() + WAL_SECONDS
    while True:
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            return
        except sqlite3.OperationalError as err:
            if not busy(err) or time.monotonic() > deadline:
                raise
        time.sleep(0.05)


def connect(path: Path | None = None, newer_ok: bool = False) -> sqlite3.Connection:
    """The database, opened to read and write, once it's brought up to date with this code. One that newer code has
    moved on raises Newer. `newer_ok` opens that one too, for what must work even then: updating Pyrite, and putting a
    copy back. A new workspace's is made, but never in place of one that was lost, which raises Unusable (#753)."""
    path = path or DB_PATH
    if gone := lost(path):
        raise Unusable(gone, put_back=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not os.access(path, os.W_OK):
        # It opens, and the first change fails halfway through a command. Every run writes, so say so before any starts.
        raise Unusable(f"{path} is read-only, and Pyrite writes to its database on every run. Make it writable again. "
                       "Nothing was changed.")
    conn = sqlite3.connect(path, timeout=BUSY_SECONDS)
    try:
        conn.row_factory = sqlite3.Row
        # On every connection, since Put back can place an older database under a dashboard that's still open, and a run
        # on newer code can move this one on. First, so a newer one is refused before anything in it changes.
        if not (newer_ok and version(conn) > DB_VERSION):
            _migrate(conn, path)
        _use_wal(conn)
        conn.execute("PRAGMA foreign_keys=ON")
    except Unusable:
        conn.close()
        raise
    except sqlite3.DatabaseError as err:
        conn.close()
        if busy(err):
            raise  # Busy rather than broken, and the caller decides whether to wait.
        if disk_full(err, path):
            raise Unusable(full_said(path)) from err
        raise Unusable(f"{damaged_said(err, path)} Nothing was changed.", put_back=damaged(err)) from err
    return conn


SCORING_VERSION = "scoring_version"
# The search.toml settings the prospects were scored with, as `score.settings_key` gives them.
SCORING_SETTINGS = "scoring_settings"


def get_meta(conn, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_meta(conn, key: str, value: str) -> None:
    conn.execute("INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value", (key, value))


# Set once an older database's postings added by hand are no longer picks unless you picked them (#539).
ADDED_UNPICKED = "added_unpicked"


def _unpick_added(conn) -> None:
    """Earlier versions made every posting you added a pick, so each said "Your pick" and a stretch among them was
    drafted. Once, take that back from each one you never asked for with Tailor this one first, whose request is on its
    timeline. Those you did ask for stay picks."""
    if get_meta(conn, ADDED_UNPICKED) is not None:
        return
    conn.execute("""UPDATE jobs SET priority = 0 WHERE source_key = 'manual' AND priority != 0
                    AND NOT EXISTS (SELECT 1 FROM events WHERE events.job_id = jobs.id AND events.kind = ?)""",
                 (TAILOR_REQUESTED,))
    conn.execute("INSERT OR IGNORE INTO meta (key, value) VALUES (?, ?)", (ADDED_UNPICKED, "1"))


def _stamp_scoring(conn) -> None:
    """Record which scoring a database's postings have. A new one has none to rescore, so it starts at the current
    version. One from before versions were kept starts at 0, so its next sweep brings every prospect up to date."""
    if get_meta(conn, SCORING_VERSION) is not None:
        return
    from . import score

    empty = conn.execute("SELECT 1 FROM jobs LIMIT 1").fetchone() is None
    conn.execute("INSERT OR IGNORE INTO meta (key, value) VALUES (?, ?)", (SCORING_VERSION, str(score.VERSION if empty else 0)))


def scoring_version(conn) -> int:
    return int(get_meta(conn, SCORING_VERSION) or 0)


def _statements(script: str) -> Iterator[str]:
    """A script's statements, one at a time, since executescript() would commit the transaction it's run in."""
    part = ""
    for line in script.splitlines(keepends=True):
        part += line
        if sqlite3.complete_statement(part):
            yield part
            part = ""


def _up_to_versions(conn) -> None:
    """The first step: a new database's tables, or what an older one lacks. Versions weren't kept before it, so it reads
    what's there, and an older database may have any of it."""
    for statement in _statements(SCHEMA):
        conn.execute(statement)
    _add_columns(conn)
    _mark_cut_reasons(conn)
    _stamp_scoring(conn)
    _unpick_added(conn)


def _add_columns(conn) -> None:
    """Bring an older database's tables up to SCHEMA. Its listing history starts from what it already knows."""
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(jobs)")}
    task_columns = {row["name"] for row in conn.execute("PRAGMA table_info(tasks)")}
    alert_columns = {row["name"] for row in conn.execute("PRAGMA table_info(mail_alerts)")}
    source_columns = {row["name"] for row in conn.execute("PRAGMA table_info(source_status)")}
    rejected_columns = {row["name"] for row in conn.execute("PRAGMA table_info(rejected)")}
    call_columns = {row["name"] for row in conn.execute("PRAGMA table_info(claude_runs)")}
    briefing_columns = {row["name"] for row in conn.execute("PRAGMA table_info(briefings)")}
    # The sent copy's fingerprints, and the folder's as they were when you said its changes since were fine. Then a
    # failed run's problem in a form the dashboard can act on, and when you said it was yours. Then the start of a
    # scam warning's text. Then how many of a board's postings the filters leave out, by reason. Then an offer's terms,
    # as you wrote them down (offers.py). Then a closing date you set, and what Undo puts back (tracking.py). Then what a
    # posting left out was, so Profile can say what a change lets in. Then the process doing a run, and when it started (tasks.py).
    # Then the board's text of a job you added with your own, which tells the board's other listings of it (discover._link).
    # Then what a run was asked for, such as the lean a generic resume takes (tasks.py). Then the jobs a field report
    # names, as they stood, and its pick to send first (daily.save_briefing). Then what a stretch's judging run said of
    # its gap and the honest material for it (stretch.py). Then why a call to Claude failed (health.py).
    for table, column, have in (("jobs", "sent_files", columns), ("jobs", "sent_ack", columns), ("jobs", "offer_terms", columns),
                                ("jobs", "closes_on", columns), ("jobs", "undo", columns), ("jobs", "board_text", columns),
                                ("jobs", "fit_advice", columns),
                                ("tasks", "problem", task_columns), ("tasks", "cleared_at", task_columns),
                                ("tasks", "pid", task_columns), ("tasks", "pid_started", task_columns), ("tasks", "args", task_columns),
                                ("mail_alerts", "excerpt", alert_columns), ("source_status", "left_out", source_columns),
                                ("briefings", "named", briefing_columns), ("claude_runs", "why", call_columns),
                                *(("rejected", column, rejected_columns) for column in ("company", "title", "location", "workplace", "listed"))):
        if column not in have:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT")
    if "reposts" in columns:
        return
    for table, column, kind in (
        ("jobs", "first_posted_at", "TEXT"), ("jobs", "reposts", "INTEGER DEFAULT 0"),
        ("jobs", "redates", "INTEGER DEFAULT 0"), ("jobs", "last_reposted_at", "TEXT"),
        ("source_status", "tracked_since", "TEXT"),
    ):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
    conn.execute("UPDATE jobs SET first_posted_at = posted_at")
    conn.execute(
        """INSERT OR IGNORE INTO listings (source_key, source_id, job_id, location, first_seen, last_seen, posted_at)
           SELECT source_key, source_id, id, location, first_seen, last_seen, posted_at FROM jobs
           WHERE source_key NOT IN ('seed', 'manual')"""
    )


# Companies (companies.py), each by outcomes.company_key: whether you said you're interested, 1 or 0, or null for no word
# of yours; and each sign one gave of being interested in you, on the day it came. A sign logged with a rejection has that
# timeline line's id, so Undo takes both back. One taken off keeps its row, with the time, so it can be put back.
COMPANIES = """
CREATE TABLE IF NOT EXISTS companies (
    key TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    you INTEGER,
    you_at TEXT
);
CREATE TABLE IF NOT EXISTS company_signs (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL REFERENCES companies (key),
    day TEXT NOT NULL,
    kind TEXT NOT NULL,
    note TEXT DEFAULT '',
    job_id INTEGER REFERENCES jobs (id),
    event_id INTEGER,
    created_at TEXT NOT NULL,
    removed_at TEXT
);
CREATE INDEX IF NOT EXISTS company_signs_key ON company_signs (key);
"""


def _add_companies(conn) -> None:
    for statement in _statements(COMPANIES):
        conn.execute(statement)


def _add_left_out(conn) -> None:
    """Why your filters leave a prospect out, while they do: "title", "location" and so on, as discover.judge gives it. Its
    status is then "passed", and nothing calls it one you passed on (#815). And what a job's own board listings each
    said, so the job can be worked out from the ones still up (#749): the listing's link, its workplace, when it came
    down, and when its text was last asked for, for one stored with none (#750). The listing a job follows has its link
    and workplace from the job. The rest fill in as the boards are read."""
    for table, column in (("jobs", "left_out"), ("listings", "url"), ("listings", "workplace"), ("listings", "closed_at"),
                          ("listings", "read_at")):
        if column not in {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT")
    # A subquery each, since a join in an UPDATE needs a newer SQLite than some Pythons come with.
    follows = "FROM jobs WHERE id = listings.job_id AND source_key = listings.source_key AND source_id = listings.source_id"
    conn.execute(f"UPDATE listings SET url = (SELECT url {follows}), workplace = (SELECT workplace {follows}), "
                 f"closed_at = (SELECT posting_closed_at {follows}) WHERE EXISTS (SELECT 1 {follows})")


def _add_gone_by(conn) -> None:
    """Who said a listing's page is gone, whatever its board lists: GONE_BY."""
    if "gone_by" not in {row["name"] for row in conn.execute("PRAGMA table_info(listings)")}:
        conn.execute("ALTER TABLE listings ADD COLUMN gone_by TEXT")


# The day this version first ran on a database with something in it: the first on which two spellings of an employer's name
# are one on the work search record (interviews.one_name_from, #769).
ONE_NAME_FROM = "one_name_from"


def _keep_weeks_counted(conn) -> None:
    """Keep today as the first day of that, once, since an earlier week may be certified and stays as it was counted. A new
    workspace has no earlier weeks, so it has no such day."""
    if any(conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone() for table in ("jobs", "work_search")):
        conn.execute("INSERT OR IGNORE INTO meta (key, value) VALUES (?, ?)", (ONE_NAME_FROM, date.today().isoformat()))


def _rekey_companies(conn) -> None:
    """Move what you said of a company to the key its name has now that a suffix counts only as one and "C++" isn't "C"
    (util.company_key). The old key had neither, so no two rows meet. A row whose key isn't its name's is left as it is."""
    for row in conn.execute("SELECT key, name FROM companies").fetchall():
        key = util.company_key(row["name"])
        words = [word for word in re.sub("[+#]", " ", key).split() if word not in util.LEGAL_SUFFIXES]
        if key != row["key"] == " ".join(words):
            conn.execute("UPDATE OR IGNORE companies SET key = ? WHERE key = ?", (key, row["key"]))
            conn.execute("UPDATE company_signs SET key = ? WHERE key = ?", (key, row["key"]))


def _add_board_record(conn) -> None:
    """What came of reading a board, past whether it answered: when it last listed a posting, the first check since then to
    find it listing none, and the postings that fit it couldn't read (discover._missed). A board read before these were
    kept listed something last at its last good read, or, where that found none, when one of its postings was last seen.
    When its listings' workplaces were read by today's rules, which no board's are yet (discover._read_workplaces_again).
    The closing date a job's own board gives, for a board that has one. The day the step ran (_keep_weeks_counted). And
    each company's key as it's worked out now (_rekey_companies)."""
    for table, column in (("source_status", "listed_at"), ("source_status", "empty_since"), ("source_status", "missed"),
                          ("source_status", "workplaces_read"), ("jobs", "board_closes_on")):
        if column not in {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT")
    conn.execute("UPDATE source_status SET listed_at = COALESCE(CASE WHEN last_count > 0 THEN last_ok END, "
                 "(SELECT MAX(last_seen) FROM listings WHERE source_key = source_status.source_key), "
                 "(SELECT MAX(COALESCE(listed, ts)) FROM rejected WHERE source_key = source_status.source_key)) "
                 "WHERE listed_at IS NULL AND source_key NOT LIKE 'inbox:%'")
    _keep_weeks_counted(conn)
    _rekey_companies(conn)


# What step 6 adds, each NULL until something sets it.
CHOICES_AND_LISTINGS = {
    # `kept_anyway`: the reason a posting's wording would have it left out, "not_open", "scam" or "expired", which you
    # overruled with Keep it, so nothing drops the job for its wording again (#775).
    # `joined_to`: the number of the job this one is a second record of, once you've said the two were one application. It
    # then counts nowhere, and keeps its folder, sent copy and timeline (#942).
    # `reason_held`: why Claude's reason for its verdict isn't shown, as the check found it. `fit_reason` is then empty, and
    # `fit` stands (#873).
    "jobs": (("kept_anyway", "TEXT"), ("joined_to", "INTEGER"), ("reason_held", "TEXT")),
    # What the board's own list said of the listing at the last check, in its words, for one that says more only when each
    # posting is asked for: compared with what it says now, never with the job, which has the posting's own words (#764).
    # NULL means no list's word was kept yet, which isn't a change. "" means the list gave none. `listed_text` is a print of
    # the posting's text as it was last read, with the list or apart (discover._print). A change to how a board's text is
    # read has to empty it, or every posting would seem edited. `said` is a print of each version of the posting the timeline
    # has a line for, so one a board shows by turns is said once.
    "listings": (("listed_title", "TEXT"), ("listed_location", "TEXT"), ("listed_workplace", "TEXT"), ("listed_date", "TEXT"),
                 ("listed_comp", "TEXT"), ("listed_text", "TEXT"), ("said", "TEXT")),
    # A posting left out for its wording, as jobs has one, so it can be shown, judged again and kept (#775): its text,
    # link, pay and posted date, when a check first met it, and `sentence`, the words of the text that left it out. `ts` is
    # when it was last judged, and `listed` when a board last had it.
    "rejected": (("description", "TEXT"), ("url", "TEXT"), ("comp", "TEXT"), ("posted_at", "TEXT"), ("first_seen", "TEXT"),
                 ("sentence", "TEXT")),
}
# The day of each of these stamps as it was where you were when it was made, which step 6 also adds. A stamp is in UTC, so
# its day read again in another time zone can be the next or the one before, and a week you certified would change on a trip.
DAY_OF = {"applied_at": "applied_day", "closed_out_at": "closed_out_day"}


def _add_choices_and_listings(conn) -> None:
    """The columns of CHOICES_AND_LISTINGS, and each posting's fingerprint as it's worked out now, without its employer's
    name (util.dedupe_key, #769), from the text that tells its listings (discover._text). A job with none still has none.
    And the days of DAY_OF, for what was stamped before they were kept: as they read here and now, which is how the work
    search record has shown them."""
    for table, columns in CHOICES_AND_LISTINGS.items():
        have = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        for column, kind in columns:
            if column not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
    for row in conn.execute("SELECT id, title, COALESCE(NULLIF(board_text, ''), description, '') AS text, dedupe_key FROM jobs "
                            "WHERE dedupe_key IS NOT NULL").fetchall():
        fingerprint = util.dedupe_key(row["title"], row["text"])
        if fingerprint != row["dedupe_key"]:
            conn.execute("UPDATE jobs SET dedupe_key = ? WHERE id = ?", (fingerprint, row["id"]))
    have = {row["name"] for row in conn.execute("PRAGMA table_info(jobs)")}
    for stamp, column in DAY_OF.items():
        if column not in have:
            conn.execute(f"ALTER TABLE jobs ADD COLUMN {column} TEXT")
        for row in conn.execute(f"SELECT id, {stamp} AS stamp FROM jobs WHERE {stamp} IS NOT NULL AND {column} IS NULL").fetchall():
            try:
                conn.execute(f"UPDATE jobs SET {column} = ? WHERE id = ?", (local_day(row["stamp"]).isoformat(), row["id"]))
            except ValueError:
                pass  # Not a time, as a hand edit can leave, so it's read as it was.


# The steps that bring a database up to date, in order, each by the version it brings it to. That version is in the
# file, as its `PRAGMA user_version`: 0 for a new one, and for any made before versions were kept. To change the
# database, add a step at the end and raise DB_VERSION to its number. A step that people have run never changes, and
# none commits: they all go in one transaction.
MIGRATIONS: tuple[tuple[int, Callable[[sqlite3.Connection], None]], ...] = (
    (1, _up_to_versions), (2, _add_companies), (3, _add_left_out), (4, _add_gone_by), (5, _add_board_record),
    (6, _add_choices_and_listings))
# On a line of its own, since a dashboard whose code was updated under it reads it from the file (_code_on_disk).
DB_VERSION = 6


def version(conn) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def _migrate(conn, path: Path | None = None) -> None:
    """Take a database behind this code through the steps it hasn't had, all of them or none, so one that's stopped
    partway is as it was. One that's up to date is only looked at, and one ahead of this code is refused."""
    found = version(conn)
    if found < DB_VERSION:
        conn.execute("BEGIN IMMEDIATE")
        try:
            found = version(conn)  # Again, now that nothing else can write: another process may have got here first.
            if found < DB_VERSION and path:  # As connect() always gives it.
                _copy_first(conn, path)
            for number, step in MIGRATIONS:
                if number > found:
                    step(conn)
            if found < DB_VERSION:
                conn.execute(f"PRAGMA user_version = {DB_VERSION}")
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    if found > DB_VERSION:
        raise Newer(_newer_said(path or DB_PATH, found), put_back=_code_on_disk() < found)


def _copy_first(conn, path: Path) -> None:
    """A copy in data/backups of a workspace's database, before the steps change it, so there's one to go back to (#702).
    While it can't be made, they don't run. Called with the database held for writing, which still lets it be read: the
    copy has every write before them, and of two processes one makes it. A new database, the demo's, and one that isn't
    where a workspace keeps its own have none."""
    root = _workspace_of(path)
    if root is None:
        return
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' LIMIT 1").fetchone() is None:
        return
    from . import backup  # Here, since it's built on this module.

    folder = root / backup.FOLDER
    try:
        backup.make(root, "auto", updating=True)
        return
    except (OSError, ValueError, sqlite3.Error) as err:
        cause = err.__cause__ if isinstance(err.__cause__, sqlite3.Error) else err
        if busy(cause):
            raise cause from None
        code = (getattr(cause, "sqlite_errorcode", 0) or 0) & 0xFF
        if getattr(err, "errno", None) in (errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)) or disk_full(cause, path):
            why = ("The disk is full. Free some space on it, such as by emptying the recycle bin or deleting old downloads, "
                   "then try again.")
        elif getattr(err, "errno", None) in (errno.EACCES, errno.EPERM, errno.EROFS) or code in (
                sqlite3.SQLITE_CANTOPEN, sqlite3.SQLITE_READONLY, sqlite3.SQLITE_PERM):
            why = f"Pyrite can't write in {folder}. Make it a folder you can write in, then try again."
        elif isinstance(err, OSError):
            why = f"{folder} couldn't be used: {err.strerror or type(err).__name__}."
        else:
            why = str(err) if err.__cause__ else f"{err} That's done {WHERE_PUT_BACK}."  # Damaged.
        raise Unusable("Pyrite was updated and has to change its database to match. It copies the database first, and couldn't, "
                       f"so the change waits. {why} The database is {path}. Nothing was changed.",
                       put_back=isinstance(err, ValueError) and err.__cause__ is None) from err


def _code_on_disk() -> int:
    """The database version of the code in Pyrite's folder now, which this process may have started before."""
    try:
        said = re.search(r"^DB_VERSION = (\d+)$", Path(__file__).read_text(encoding="utf-8"), re.M)
    except (OSError, UnicodeDecodeError):
        said = None
    return int(said[1]) if said else DB_VERSION


def _newer_said(path: Path, found: int) -> str:
    if _code_on_disk() >= found:
        return ("Pyrite needs a restart: it was updated while this was running, and its database with it. Press Restart "
                "to update, or Update available, at the top of the dashboard, or run `pyrite stop` and then "
                "`pyrite open`. Nothing was changed.")
    return ("A newer Pyrite has used this database, and this copy is too old to read it safely. Update this copy: run "
            f"`git pull` in {CODE_ROOT}, then start Pyrite again. Or go back to a backup from before, {WHERE_PUT_BACK}. "
            f"The database is {path}. Nothing was changed.")


# Early versions cut a triage reason at 300 characters, often through a word and with nothing to say so.
CUT_REASON = "length(fit_reason) = 300 AND substr(fit_reason, -1) NOT IN ('.', '!', '?', '…', ')', '\"', '''')"


def _mark_cut_reasons(conn) -> None:
    """End each reason those versions cut with an ellipsis, so it reads as cut rather than finished. A marked reason is
    a character longer and never matches again, so this writes only while there's something left to mark."""
    if conn.execute(f"SELECT 1 FROM jobs WHERE {CUT_REASON} LIMIT 1").fetchone():
        conn.execute(f"UPDATE jobs SET fit_reason = fit_reason || '…' WHERE {CUT_REASON}")


def shorten(text: str, limit: int) -> str:
    """Text cut to fit a small space, at the end of a word rather than through one, with an ellipsis to say so."""
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "…"


SENT_FOLDER = "sent"
SENT_SUFFIXES = (".md", ".docx", ".pdf", ".txt")
# answers.md holds the answers to the application's own questions, drafted and checked before it was sent.
SENT_SOURCES = ("resume.md", "cover-letter.md", "answers.md")
# The documents the build makes, `<Name>_Resume_<Company>` and `<Name>_Cover_Letter_<Company>`. Only these and the two
# sources are what was sent: the autofill log, a posting saved as text or any other file in the folder isn't.
SENT_BUILD = re.compile(r"_(?:Resume|Cover_Letter)(?:_|$)")


def sent_copies(folder: Path) -> list[Path]:
    """The documents kept as the record of what was sent, if a copy was made."""
    sent = folder / SENT_FOLDER
    return sorted(p for p in sent.iterdir() if p.is_file()) if sent.is_dir() else []


def is_sent_document(path: Path) -> bool:
    """Whether a file in an application folder is one of the documents that go to the employer."""
    if path.name in SENT_SOURCES:
        return True
    return path.suffix in SENT_SUFFIXES and path.suffix != ".md" and bool(SENT_BUILD.search(path.stem))


def _remove_folder(folder: Path) -> None:
    """Delete a folder of read-only copies, which a plain rmtree can't do on Windows."""
    import shutil
    import stat

    for path in folder.iterdir():
        if path.is_dir():
            shutil.rmtree(path)
        else:
            os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
            path.unlink()
    folder.rmdir()


# ---- What was sent, one record in two places ----
#
# The database holds the fingerprints of what was sent, and sent/ the files. They can come apart: a stop between the copy
# and the commit, Undo, an older database put back, a file changed by hand. One rule settles them all (#645, #670, #673):
# - What the database has on record is what was sent. A sent/ that isn't that is said (`sent_drift`), and put right from
#   wherever files with those fingerprints still are.
# - With nothing on record, a copy there may be what went or may not, whoever made it: you may have applied before you put
#   an older database back. A draft ready to send says it's there (`kept_copy`), and if it isn't the draft's, you say which
#   was sent (#694). MADE says which copies are Pyrite's own.
# - What's kept is one draft whole, never some of each, and a copy that gives way is set aside, never deleted.

# Beside sent/: the fingerprints of every file Pyrite has put there, by name. It's written before a copy takes its place
# and never taken from, so no stop, and no database put back, leaves a copy of its own that it doesn't know.
MADE = f".{SENT_FOLDER}-by-pyrite.json"
ASIDE = f"{SENT_FOLDER}-set-aside-"
KEEP_DRAFT, KEEP_SENT = "draft", "sent"


class WhichSent(ValueError):
    """A copy in sent/ that nothing recorded isn't the draft's, so only the person knows which was sent. `files` are
    those there, `day` the one it's recorded as sent on if it's what you sent, where that isn't today, and `str()` says
    which differ."""
    day = ""

    def __init__(self, files: list[str], differs: list[str]):
        super().__init__(f"{SENT_FOLDER}/ in this job's folder already holds a copy that isn't this draft, in "
                         f"{_and(differs)}, and nothing on record says it was sent. "
                         "Which did you send? Nothing was recorded.")
        self.files = files


def _and(names: list[str]) -> str:
    return " and ".join(filter(None, [", ".join(names[:-1]), names[-1]])) if names else ""


def _fingerprint(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def _held(folder: Path) -> dict[str, str]:
    """The documents in sent/, whatever they're called there, each with its fingerprint, or "" for one that can't be read
    now, as while another program has it."""
    held = {}
    for path in sent_copies(folder):
        if path.suffix.lower() in SENT_SUFFIXES:
            try:
                held[path.name] = _fingerprint(path)
            except OSError:
                held[path.name] = ""
    return held


def _made(folder: Path) -> dict[str, list[str]]:
    """What MADE says. One that can't be read says nothing, so a copy there is asked about."""
    try:
        made = json.loads((folder / MADE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {name: prints for name, prints in made.items() if isinstance(prints, list)} if isinstance(made, dict) else {}


def _note_made(folder: Path, files: dict[str, str]) -> None:
    made = _made(folder)
    for name, print_ in files.items():
        made[name] = sorted({*made.get(name, []), print_})
    util.write_atomic(folder / MADE, json.dumps(made))


def _yours(folder: Path, held: dict[str, str]) -> list[str]:
    """The documents in sent/ that Pyrite didn't put there."""
    made = _made(folder)
    return [name for name, print_ in held.items() if print_ not in made.get(name, [])]


def sent_on_record(job) -> list[Path]:
    """The files in sent/ that are the record of a sent job: all of them, once the database has it, or what you put there
    yourself. A copy Pyrite made that nothing recorded isn't, as on a job recorded as applied to without a draft."""
    if not job["app_folder"]:
        return []
    folder = ROOT / job["app_folder"]
    copies = sent_copies(folder)
    if not copies or _recorded(job, "sent_files"):
        return copies
    yours = _yours(folder, _held(folder))
    return [path for path in copies if path.name in yours]


def kept_copy(job) -> str:
    """What a draft ready to send says of a copy already in its sent/, or "". Nothing recorded it as sent, as after an older
    database is put back or a stop as I applied was recorded, so you may have applied already, and only you know (#694)."""
    if IS_EXAMPLE or job["status"] != "ready" or job["applied_at"] or not job["app_folder"]:
        return ""
    folder = ROOT / job["app_folder"]
    held = _held(folder)
    if not held:
        return ""
    at = _dated(folder, held)
    day = "" if at is None else f"{at:%B} {at.day}" + (f", {at.year}" if at.year != datetime.now().astimezone().year else "")
    said = (f"There's a copy in {SENT_FOLDER}/ in this job's folder" + (f" from {day}" if day else "") if _yours(folder, held)
            else "Pyrite kept a copy to send" + (f" on {day}" if day else ""))
    return f"{said}. If you sent it, press I applied."


def _dated(folder: Path, held: dict[str, str]) -> datetime | None:
    """When a copy in sent/ was made, which is its files' own date: copying a document stamps it anew."""
    try:
        return datetime.fromtimestamp(max((folder / SENT_FOLDER / name).stat().st_mtime for name in held)).astimezone()
    except (OSError, OverflowError, ValueError):
        return None


def _kept_at(job) -> datetime | None:
    """When Pyrite kept the copy in sent/ that nothing recorded, so the day I applied puts on record is that one (#721).
    None for one of today, one with a date that can't be right, and one Pyrite didn't make, since a file copied by hand can
    keep the day it was written."""
    if IS_EXAMPLE or job["applied_at"] or not job["app_folder"] or _recorded(job, "sent_files"):
        return None
    folder = ROOT / job["app_folder"]
    held = _held(folder)
    at = _dated(folder, held) if held and not _yours(folder, held) else None
    return at if at and local_day(job["first_seen"]) <= at.date() < local_day(now()) else None


def kept_on(job) -> str:
    """The day I applied will record in place of today, as YYYY-MM-DD, or "": the copy's own, when it's this draft."""
    at = _kept_at(job)
    folder = ROOT / (job["app_folder"] or "")
    try:
        return at.date().isoformat() if at and not _differing(_documents(folder), _held(folder)) else ""
    except OSError:  # A draft another program has open. I applied says so when it's pressed.
        return ""


def sent_folders() -> dict[str, bool]:
    """Every job's application folder, with whether any job on it was sent, as the database has it now. Empty when it
    can't be read."""
    from contextlib import closing

    try:
        with closing(sqlite3.connect(f"{DB_PATH.resolve().as_uri()}?mode=ro", uri=True)) as conn:
            return {str(folder): bool(sent) for folder, sent in conn.execute(
                f"SELECT app_folder, MAX({EVER_SENT}) FROM jobs WHERE app_folder != '' GROUP BY app_folder")}
    except (sqlite3.Error, OSError):
        return {}


def holds_record(folder: Path, known: dict[str, bool]) -> bool:
    """Whether a folder is the record of what was sent, rather than a draft. `known` is sent_folders(): the database says,
    since a draft's folder can hold an old copy. A folder no job has goes by its sent/."""
    try:
        name = folder.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        name = ""
    return known.get(name, bool(sent_copies(folder)))


def set_aside(folder: Path) -> list[Path]:
    """The copies that gave way to another, oldest first."""
    return sorted((path for path in folder.iterdir() if path.is_dir() and path.name.startswith(ASIDE)),
                  key=lambda path: (path.name[:len(ASIDE) + 10], len(path.name), path.name)) if folder.is_dir() else []


def _on_file(folder: Path, recorded: dict[str, str]) -> dict[str, Path] | None:
    """Where each file on record still is, by its fingerprint: in sent/, in the folder, or in a copy set aside. None when
    any is nowhere."""
    found: dict[str, Path] = {}
    for name, print_ in recorded.items():
        for place in (folder / SENT_FOLDER, folder, *reversed(set_aside(folder))):
            try:
                if _fingerprint(place / name) == print_:
                    found[name] = place / name
                    break
            except OSError:
                continue
        else:
            return None
    return found


def sent_drift(job) -> dict[str, Any] | None:
    """How sent/ isn't what the database recorded as sent: files `missing` from it, and those that `differs`; whether
    every one on record was `found` somewhere, to be put back; and the documents it has instead, `held`. None when they
    agree or nothing's on record."""
    recorded = _recorded(job, "sent_files")
    if not recorded or not job["app_folder"] or IS_EXAMPLE:
        return None
    folder = ROOT / job["app_folder"]
    held = _held(folder)
    missing = sorted(name for name in recorded if name not in held)
    differs = sorted(name for name, print_ in held.items() if print_ and recorded.get(name, print_) != print_)
    if not missing and not differs:
        return None
    return {"missing": missing, "differs": differs, "found": _on_file(folder, recorded) is not None, "held": sorted(held)}


def _documents(source: Path) -> dict[str, Path]:
    """A draft's documents, by name."""
    return {path.name: path for path in sorted(source.iterdir()) if path.is_file() and is_sent_document(path)} if source.is_dir() else {}


def _differing(here: dict[str, Path], held: dict[str, str]) -> list[str]:
    """The files in sent/ that aren't the same in the draft."""
    return [name for name, print_ in held.items() if name not in here or _fingerprint(here[name]) != print_]


def another_sent(folder: Path) -> bool:
    """Whether sent/ holds a copy that isn't the draft in the folder, so only the person knows which was sent."""
    try:
        return bool(_differing(_documents(folder), _held(folder)))
    except OSError:
        return False


def freeze_sent(conn, job_id: int, source: Path | None = None, keep: str | None = None) -> dict[str, str]:
    """Keep a copy of what was sent, and record its fingerprints so later changes to the folder show, by the rule above.

    Copies resume.md, cover-letter.md, answers.md and the built documents into the folder's `sent/`, read-only, the
    first time a job is marked applied: a second application is a new job. `source` names another folder to copy from,
    for applications made before this existed. Once there's a record, this only puts sent/ right by it, and raises
    ValueError when the files it names are nowhere. `keep` says which was sent, KEEP_DRAFT or KEEP_SENT, where only the
    person knows: without it, that raises WhichSent. The fictional example is never written to.

    The copy is made in a folder of its own and put in place only once every file is in it, so a copy that fails
    part-way, as one does when Word holds a lock on a document, leaves no `sent/` to pass for the record."""
    if keep not in (None, KEEP_DRAFT, KEEP_SENT):
        raise ValueError(f"Say which copy to keep as {KEEP_DRAFT} or {KEEP_SENT}.")
    job = get_job(conn, job_id)
    if IS_EXAMPLE or not job["app_folder"] or not (ROOT / job["app_folder"]).is_dir():
        return {}
    folder = ROOT / job["app_folder"]
    _tidy_copies(folder)
    recorded, held = _recorded(job, "sent_files"), _held(folder)
    for name in [name for name, print_ in held.items() if not print_]:
        held[name] = _fingerprint(folder / SENT_FOLDER / name)  # Read again, to say what's wrong with it.
    if recorded and not keep:
        drift = sent_drift(job)
        if not drift:
            return recorded
        files = _on_file(folder, recorded)
        if files is None:
            raise ValueError(f"{SENT_FOLDER}/ isn't what was recorded when you applied: {_and(drift['missing'] + drift['differs'])}. "
                             "No file that matches the record is in the job's folder, so nothing was changed.")
        return _copy_in(conn, job_id, folder, files, held, "Put back the")
    here = _documents(source or folder)
    differs = _differing(here, held)
    if keep == KEEP_SENT and not held:
        raise ValueError(f"There's no copy in {SENT_FOLDER}/ to keep.")
    if keep == KEEP_SENT or (held and not here):
        import stat

        for name in held:
            os.chmod(folder / SENT_FOLDER / name, stat.S_IREAD)
        _record_copy(conn, job_id, held, f"Kept the {_files(held)} already in {SENT_FOLDER}/ as what you sent")
        # The folder isn't it, which is what you were just asked about, so that's no change since (#703).
        conn.execute("UPDATE jobs SET sent_ack = ? WHERE id = ?", (json.dumps(_folder_fingerprints(job, held)), job_id))
        return held
    if differs and not keep:
        raise WhichSent(sorted(held), sorted(differs))
    return _copy_in(conn, job_id, folder, here, held, "Kept a read-only copy of") if here else {}


def _files(names) -> str:
    return f"{len(names)} sent file{'' if len(names) == 1 else 's'}"


def _record_copy(conn, job_id: int, files: dict[str, str], said: str) -> None:
    # What you said of the folder's changes since was about the copy on record, so it goes with that.
    conn.execute("UPDATE jobs SET sent_ack = CASE WHEN sent_files = :files THEN sent_ack END, sent_files = :files WHERE id = :id",
                 {"files": json.dumps(files), "id": job_id})
    log_event(conn, job_id, "sent_copy", said)


def _tidy_copies(folder: Path) -> None:
    """Clear what a copy that was stopped left behind. One replaced by a copy that never took its place is put back."""
    staging, replaced = folder / f".{SENT_FOLDER}-copying", folder / f".{SENT_FOLDER}-replaced"
    if staging.is_dir():
        _remove_folder(staging)
    if replaced.is_dir():
        if (folder / SENT_FOLDER).exists():
            _remove_folder(replaced)
        else:
            os.replace(replaced, folder / SENT_FOLDER)


def _copy_in(conn, job_id: int, folder: Path, files: dict[str, Path], held: dict[str, str], said: str) -> dict[str, str]:
    """Make sent/ hold exactly these documents, and record them. A sent/ that held any other is set aside whole."""
    import stat

    sent, staging = folder / SENT_FOLDER, folder / f".{SENT_FOLDER}-copying"
    staging.mkdir()
    try:
        for name, path in files.items():
            shutil.copyfile(path, staging / name)
        prints = {name: _fingerprint(staging / name) for name in files}
        for name, print_ in prints.items():
            if held.get(name) == print_:  # The same file keeps the day it was first kept, for after an Undo (#721).
                was_at = (sent / name).stat()
                os.utime(staging / name, ns=(was_at.st_atime_ns, was_at.st_mtime_ns))
        other = any(prints.get(name) != print_ for name, print_ in held.items())
        if not other:
            for path in sent_copies(folder):
                if path.name not in prints:
                    shutil.copyfile(path, staging / path.name)  # Not a document, but not this code's to delete.
        for path in staging.iterdir():  # On the disk before the database says what was sent (#824).
            util.flush_file(path)
        util.flush_folder(staging)
        _note_made(folder, {name: print_ for name, print_ in prints.items() if held.get(name) != print_})
        was = _aside_name(folder) if other else folder / f".{SENT_FOLDER}-replaced"
        if sent.exists():
            os.replace(sent, was)
        try:
            os.replace(staging, sent)
        except OSError:
            if was.exists():
                os.replace(was, sent)
            raise
        util.flush_folder(folder)
    except BaseException:
        if staging.is_dir():
            _remove_folder(staging)
        raise
    if not other and was.exists():
        _remove_folder(was)
    for path in sent_copies(folder):
        os.chmod(path, stat.S_IREAD)
    _record_copy(conn, job_id, prints, f"{said} {_files(prints)} in {SENT_FOLDER}/"
                 + (f". The copy that was there is in {was.name}/" if other else ""))
    return prints


def _aside_name(folder: Path) -> Path:
    name = f"{ASIDE}{today_plus(0)}"
    path, n = folder / name, 2
    while path.exists():
        path, n = folder / f"{name}-{n}", n + 1
    return path


def sent_before(job) -> dict[str, Any]:
    """What sent/ holds as I applied is pressed, for Undo to put it back by: see `sent_after`."""
    folder = ROOT / job["app_folder"] if job["app_folder"] else None
    return {"held": _held(folder), "aside": [path.name for path in set_aside(folder)]} if folder else {"held": {}, "aside": []}


def sent_after(job, before: dict[str, Any]) -> dict[str, Any]:
    """What I applied put in sent/, each file with its fingerprint, and what it set aside to do it."""
    after = sent_before(job)
    aside = next((name for name in after["aside"] if name not in before["aside"]), "")
    return {"put": {name: print_ for name, print_ in after["held"].items() if aside or before["held"].get(name) != print_},
            "aside": aside}


def take_back_sent(job, put: dict[str, str], aside: str) -> None:
    """Undo of I applied: take away the files it put in sent/, while they're still those, and put back the copy it set
    aside. Whatever else is there was there before. One that can't be deleted, such as one open in Word, stays: it's
    Pyrite's own, so it's never taken for what was sent."""
    import stat
    from contextlib import suppress

    folder = ROOT / job["app_folder"]
    sent = folder / SENT_FOLDER
    for name, print_ in put.items():
        with suppress(OSError):
            if _fingerprint(sent / name) == print_:
                os.chmod(sent / name, stat.S_IREAD | stat.S_IWRITE)  # Still readable, if it stops here.
                (sent / name).unlink()
    with suppress(OSError):  # One that isn't empty has something else in it.
        sent.rmdir()
    if aside and not sent.exists() and (folder / aside).is_dir():
        with suppress(OSError):
            os.replace(folder / aside, sent)


def _recorded(job, column: str) -> dict[str, Any]:
    return json.loads(job[column] or "{}") if column in job.keys() else {}  # noqa: SIM118  sqlite3.Row has no __contains__ for names.


def _folder_fingerprints(job, names) -> dict[str, str | None]:
    """The fingerprint of each named file in the job's folder as it is now, or None for one that's gone."""
    import hashlib

    folder = ROOT / job["app_folder"]
    found: dict[str, str | None] = {}
    for name in names:
        try:
            found[name] = hashlib.sha256((folder / name).read_bytes()).hexdigest()
        except OSError:
            found[name] = None
    return found


def sent_changes(job) -> tuple[list[str], bool]:
    """Files in the folder that no longer match the sent copy, and whether you've said that's fine for the folder as
    it is now, by Got it or by picking the copy in sent/ over it as what you sent. A change after that shows again. Nothing
    changed when nothing was recorded."""
    recorded = _recorded(job, "sent_files")
    if not recorded or not job["app_folder"]:
        return [], False
    current = _folder_fingerprints(job, recorded)
    changed = sorted(name for name, digest in recorded.items() if current[name] != digest)
    return changed, bool(changed) and _recorded(job, "sent_ack") == current


def changed_after_sending(job) -> list[str]:
    """Files that no longer match the sent copy, unless you've already said the folder as it is now is fine."""
    changed, acknowledged = sent_changes(job)
    return [] if acknowledged else changed


def acknowledge_sent_changes(conn, job_id: int) -> list[str]:
    """Say the folder's changes since sending are fine as they are, so they stop being flagged until it changes again.
    The sent copy stays the record either way. Returns the files that differ from it."""
    job = get_job(conn, job_id)
    changed, acknowledged = sent_changes(job)
    if not changed:
        raise ValueError("Every file still matches the sent copy, so there's nothing to acknowledge.")
    if not acknowledged:
        current = _folder_fingerprints(job, _recorded(job, "sent_files"))
        conn.execute("UPDATE jobs SET sent_ack = ? WHERE id = ?", (json.dumps(current), job_id))
        log_event(conn, job_id, "sent_changes_acknowledged",
                  f"You kept the changes to {', '.join(changed)}. The copy in {SENT_FOLDER}/ is still what was sent.")
    return changed


def record_listing(conn, job_id: int, source_key: str, source_id: str, location: str, posted_at: str | None, ts: str,
                   url: str | None = None, workplace: str | None = None) -> None:
    """Keep what a board says of one listing of a job, which discover.best_listing works the job out from."""
    conn.execute(
        """INSERT OR IGNORE INTO listings (source_key, source_id, job_id, location, first_seen, last_seen, posted_at, url, workplace)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (source_key, source_id, job_id, location, ts, ts, posted_at, url, workplace),
    )


# The event of Keep it, on a posting left out for what it says (discover.keep_anyway, #775).
KEPT_ANYWAY = "kept_anyway"


# What a listing's `gone_by` says of its page: you found it gone, its own link answered that it is, or you put the job
# back after either, which stands until the link is found up and can be taken at its word again. A listing marked with
# one of the first two is down whatever its board lists, until the board has dropped it and lists it anew.
BY_YOU, BY_LINK, KEPT = "you", "link", "kept"


def _keep_gone(conn, job_id: int) -> None:
    """You put back a job that was closed because its page was gone, so go by that from now on. A posting its board took
    down stays marked down."""
    # One its board has been read without since has come down there too. Workday's is a search, so not being in it says nothing.
    conn.execute("UPDATE listings SET gone_by = NULL WHERE job_id = ? AND gone_by IN (?, ?) AND source_key NOT LIKE 'workday:%' AND last_seen < "
                 "(SELECT last_ok FROM source_status WHERE source_key = listings.source_key)", (job_id, BY_YOU, BY_LINK))
    conn.execute("UPDATE listings SET gone_by = ?, closed_at = NULL WHERE job_id = ? AND gone_by IN (?, ?)", (KEPT, job_id, BY_YOU, BY_LINK))
    if conn.execute("SELECT 1 FROM listings WHERE job_id = ? AND gone_by = ? AND closed_at IS NULL", (job_id, KEPT)).fetchone():
        conn.execute("UPDATE jobs SET posting_closed_at = NULL WHERE id = ?", (job_id,))


def places_listed(conn, job) -> str:
    """Every place a job is or was listed in, its own first, a line each: what a draft may name as where the job is, so one
    judged before the job followed another listing is judged the same after (#749)."""
    rows = conn.execute("SELECT location FROM listings WHERE job_id = ? ORDER BY first_seen, source_key, source_id", (job["id"],))
    return "\n".join(dict.fromkeys(place for place in (job["location"], *(row["location"] for row in rows)) if place))


# The highest number a removed job had. jobs.id isn't AUTOINCREMENT, so without this the next job would take the number
# of one removed from the top, and whatever still names it, such as the work search record or a link, would point at it.
REMOVED_HIGH = "removed_job_high"


# The number for a job being added, past every job there is and every one removed, as an expression an INSERT into jobs
# gives for its id. Worked out inside the INSERT, so a pan and the dashboard adding at once can't pick the same one.
NEW_JOB_ID = (f"(SELECT MAX(COALESCE(MAX(id), 0), COALESCE((SELECT CAST(value AS INTEGER) FROM meta WHERE key = '{REMOVED_HIGH}'), 0)) + 1 "
              "FROM jobs)")


def forget_job(conn, job_id: int) -> None:
    """Delete a job's row, and keep its number from going to the next one added. A sign of an employer's interest that was
    logged on it stays, since that's about the employer."""
    conn.execute("UPDATE company_signs SET job_id = NULL WHERE job_id = ?", (job_id,))
    for (other,) in conn.execute("SELECT id FROM jobs WHERE joined_to = ?", (job_id,)).fetchall():
        conn.execute("UPDATE jobs SET joined_to = NULL WHERE id = ?", (other,))
        conn.execute("DELETE FROM meta WHERE key = ?", (f"{JOINED}{other}",))
        log_event(conn, other, RECORDED_TWICE, f"Job {job_id} was removed, so this is the application again.")
    conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
    if job_id > int(get_meta(conn, REMOVED_HIGH) or 0):
        set_meta(conn, REMOVED_HIGH, str(job_id))


# The timeline line of a job you said is a second record of another, or of the one it's a record of, and the meta key, with
# the job's number, of what that changed (recorded_twice.py).
RECORDED_TWICE, JOINED = "recorded_twice", "joined:"


def application_of(conn, job_id: int) -> int:
    """The job that's the application, for one that's a second record of it, or its own number."""
    seen = {job_id}
    while (row := conn.execute("SELECT joined_to FROM jobs WHERE id = ?", (job_id,)).fetchone()) and row[0] and row[0] not in seen:
        job_id = row[0]
        seen.add(job_id)
    return job_id


def replied(conn) -> set[int]:
    """The jobs with an answer that's more than a no: a reply, an interview or an offer, on the job's own timeline or on
    that of a second record of it."""
    return {application_of(conn, row[0]) for row in conn.execute(
        "SELECT DISTINCT job_id FROM events WHERE kind IN ('responded', 'interviewing', 'offer')")}


def not_joined(conn, job) -> None:
    """ValueError for a job that's a second record of another, whose own status and notes count nowhere."""
    if job["joined_to"]:
        raise ValueError(f"This was recorded twice. The application is job {application_of(conn, job['id'])}.")


def log_event(conn, job_id: int, kind: str, detail: str = "") -> None:
    conn.execute(
        "INSERT INTO events (job_id, ts, kind, detail) VALUES (?, ?, ?, ?)",
        (job_id, now(), kind, detail),
    )


class JobNotFound(KeyError):
    """A job number that isn't in the database. `str()` gives the plain sentence, without a KeyError's quotes."""

    def __init__(self, job_id: int):
        super().__init__(job_id)
        self.job_id = job_id

    def __str__(self) -> str:
        return f"no job {self.job_id}"


def get_job(conn, job_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if row is None:
        raise JobNotFound(job_id)
    return row


# What each stamp after applying says happened, and the open stage that stamps it.
MILESTONES = (("response_at", "responded"), ("interview_at", "interviewing"), ("offer_at", "offer"))


def undone_milestones(was: str, status: str) -> list[str]:
    """The stamps a move from `was` back to an earlier open stage takes away. Such a move puts a status right, so the
    reply, interview or offer it undoes didn't happen: it leaves the numbers and the work search record. A closed job
    going back, as Reopen does, keeps what it reached before it closed, and so does moving forward."""
    if was not in ACTIVE or status not in ACTIVE:
        return []
    back_to, back_from = ACTIVE.index(status), ACTIVE.index(was)
    return [stamp for stamp, stage in MILESTONES if back_to < ACTIVE.index(stage) <= back_from]


def noon(day: date) -> str:
    """The stamp of a day known without its time. Noon UTC falls on that same calendar day across the US; where it
    doesn't, such as in New Zealand, it's noon there."""
    stamp = f"{day.isoformat()}T12:00:00+00:00"
    return stamp if local_day(stamp) == day else datetime(day.year, day.month, day.day, 12).astimezone(UTC).isoformat(timespec="seconds")


# The day the next mail check reads back to, however lately mail was read: an application recorded days after it was sent
# may have been answered in mail an earlier check passed over, with nothing on record to match it to (#770).
MAIL_READ_BACK = "mail_read_back"
MAIL_BACK_DAYS = 90


def read_mail_back(conn, day: date) -> None:
    """Have the next check read back to `day`. For today, only when a check has passed today's mail over already."""
    today = local_day(now())
    day = max(day, today - timedelta(days=MAIL_BACK_DAYS))
    held = mail_read_back(conn)
    if day == today:
        last = conn.execute("SELECT MAX(last_ok) FROM source_status WHERE source_key LIKE 'inbox:%'").fetchone()[0]
        if not last or local_day(last) < today:
            return
    if day <= today and (held is None or day < held):
        set_meta(conn, MAIL_READ_BACK, day.isoformat())


def _read_what_came_before(conn, job_id: int) -> None:
    """Have the next check read back to the first mail left out as from before an update of yours, once Back a stage has taken
    one back. Any from before one that still stands is left out again."""
    lines = conn.execute("SELECT detail FROM events WHERE job_id = ? AND kind = ?", (job_id, CAME_BEFORE)).fetchall()
    if sent := [reply_date(row["detail"]).replace(" UTC", "+00:00") for row in lines]:
        read_mail_back(conn, local_day(min(sent)))


def mail_read_back(conn) -> date | None:
    try:
        return date.fromisoformat(get_meta(conn, MAIL_READ_BACK) or "")
    except ValueError:
        return None


def mail_was_read_back(conn, to: date | None) -> None:
    """A check that read back `to` this day is done. A day asked for since it began stays for the next."""
    if to and mail_read_back(conn) == to:
        conn.execute("DELETE FROM meta WHERE key = ?", (MAIL_READ_BACK,))


def set_status(conn, job_id: int, status: str, note: str = "", follow_up_days: int = 7, keep: str | None = None,
               on: date | None = None, at: str | None = None) -> None:
    """Move a job to a status, stamping the funnel dates it has now reached. `keep` is freeze_sent's, for applied. It's
    dated `on`, the day you say it happened (#770), or `at`, when the mail that says so was sent (#909), or else today; for
    applied, or else the day Pyrite kept the copy in sent/ when that copy is what's recorded (#721). For an answer or a
    close, the job's last update is still now: mail is read from there on, and you'd seen what came before."""
    if status not in STATUSES:
        raise ValueError(f"unknown status {status!r}")
    job = get_job(conn, job_id)
    not_joined(conn, job)
    # A copy that isn't the draft is asked about below, before anything is saved, so without `keep` it's the draft.
    kept = _kept_at(job) if status == "applied" and keep != KEEP_DRAFT else None
    ts, today = now(), local_day(now())
    day = local_day(at) if at else on or (kept.date() if kept else today)
    if at:
        ts = at
    elif kept and day == kept.date():
        ts = kept.astimezone(UTC).isoformat(timespec="seconds")
    elif day != today:
        ts = noon(day)
        # A draft was ready before it was sent, so on that same day the timeline has them in that order.
        if status == "applied" and job["ready_at"] and local_day(job["ready_at"]) == day:
            ts = max(ts, job["ready_at"])
        # Nor was it answered before it was sent, and an answer with its very stamp is one whose day isn't known.
        if status != "applied" and job["applied_at"] and day_applied(job) == day:
            ts = max(ts, (datetime.fromisoformat(job["applied_at"]).astimezone(UTC) + timedelta(seconds=1)).isoformat(timespec="seconds"))
    # Whatever sets a status, it's no longer one only your filters left out (#815).
    fields: dict[str, Any] = {"status": status, "status_changed_at": now() if at or on and status != "applied" else ts, "left_out": None}

    def reached(stamp: str) -> str:
        """The first day it came that far, which is the day you give where what's on record came later, as a rejection's does for a
        reply you add once the job is open again."""
        return min(job[stamp], ts) if on and job[stamp] else job[stamp] or ts

    if status == "ready" and not job["ready_at"]:
        fields["ready_at"] = ts
    if status == "applied":
        if not job["applied_at"]:
            fields.update(applied_at=ts, applied_day=day.isoformat())
        fields["next_action"] = "Follow up"
        fields["next_action_date"] = (day + timedelta(days=follow_up_days)).isoformat()
    if status in ("responded", "interviewing", "offer", "accepted"):
        fields["response_at"] = reached("response_at")
        if job["next_action"] == "Follow up":
            fields["next_action"] = ""
            fields["next_action_date"] = None
    if status == "interviewing":
        fields["interview_at"] = reached("interview_at")
    if status in ("offer", "accepted"):
        fields["offer_at"] = reached("offer_at")
    if status == "rejected" and job["applied_at"]:
        # A rejection is still hearing back, so it counts toward the response rate.
        fields["response_at"] = job["response_at"] or ts
    for stamp in undone_milestones(job["status"], status):
        fields[stamp] = None
    if status not in ACTIVE:
        fields.update(closed_out_at=ts, closed_out_day=day.isoformat())
        fields["next_action"] = ""
        fields["next_action_date"] = None
    else:
        fields.update(closed_out_at=None, closed_out_day=None)

    assignments = ", ".join(f"{key} = ?" for key in fields)
    conn.execute(f"UPDATE jobs SET {assignments} WHERE id = ?", (*fields.values(), job_id))
    log_event(conn, job_id, status, note)
    if job["status"] not in ACTIVE and status in ACTIVE:
        _keep_gone(conn, job_id)
        from . import offers  # which imports this module
        # Closing it cleared its next step. A round still booked, or the day an offer needs your answer by, is it again.
        offers.step_again(conn, job_id)
    if at or day != today:
        conn.execute("UPDATE events SET ts = ? WHERE id = (SELECT MAX(id) FROM events WHERE job_id = ?)", (ts, job_id))
    if status == "applied" and (day != today or not job["applied_at"]):
        read_mail_back(conn, day)
    if note == MOVED_BACK:
        _read_what_came_before(conn, job_id)
    if status == "applied" and not job["applied_at"]:
        first_sent(conn, job_id)
        # From here on the documents are the record of what was sent, so keep a copy and freeze the draft.
        try:
            freeze_sent(conn, job_id, keep=keep)
        except WhichSent as err:
            err.day = kept.date().isoformat() if kept and not on else ""
            raise
        except OSError as err:
            name = Path(err.filename).name if isinstance(err.filename, str) else "A document"
            raise ValueError(f"{name} couldn't be copied, so nothing was recorded. Close it if it's open in another "
                             f"program, then try again. ({err.strerror or err})") from err


# The jobs first recorded as sent since the last field report, and which report that was. An application's line in the
# timeline is dated the day it was sent, which may be before the report, so it can't say.
SENT_SINCE = "sent_since_report"


def sent_since_report(conn) -> set[int]:
    """The jobs first recorded as sent since the last field report, whatever day each was sent. One put back at Waiting to
    hear since, by Reopen or Back a stage, isn't among them."""
    report = conn.execute("SELECT id, ts FROM briefings ORDER BY id DESC LIMIT 1").fetchone()
    if report is None:
        return set()
    held = json.loads(get_meta(conn, SENT_SINCE) or "null")
    if held:
        return set(held["jobs"]) if held["report"] == report["id"] else set()
    # Nothing recorded since this was kept: by when each was first sent.
    return {row[0] for row in conn.execute(
        "SELECT job_id FROM events WHERE id IN (SELECT MIN(id) FROM events WHERE kind = 'applied' GROUP BY job_id) AND ts > ?", (report["ts"],))}


def first_sent(conn, job_id: int) -> None:
    """Note a job as first recorded as sent just now."""
    report = conn.execute("SELECT MAX(id) FROM briefings").fetchone()[0]
    set_meta(conn, SENT_SINCE, json.dumps({"report": report, "jobs": sorted({*sent_since_report(conn), job_id})}))


def log_outreach(conn, job_id: int, on: str = "", to: str = "", note: str = "", follow_up_days: int = 7) -> None:
    """Record reaching out about a sent application, on the day `on` (today if empty), to whoever `to` names.

    While the automatic follow-up reminder still stands, it moves to `follow_up_days` after the later of the application
    and this, so it comes a week after you last made contact. So does the step of a round that's over, which stood in for
    it (#894). A next step you set yourself is left alone, and so is a round's still to come.
    """
    job = get_job(conn, job_id)
    if not job["applied_at"] or job["status"] not in ACTIVE:
        raise ValueError("Reaching out is logged on an application you've sent and haven't closed.")
    today = datetime.now().astimezone().date()
    try:
        day = date.fromisoformat(on) if on else today
    except ValueError:
        raise ValueError("Give the day as YYYY-MM-DD.") from None
    if day > today:
        raise ValueError("That day hasn't come yet. Log reaching out once you have.")
    from . import interviews  # interviews and tracking import this module
    from .tracking import oldest_day
    # The floor the day applied has (#343): a year mistyped in the date box, such as 1900, isn't a day anyone wrote.
    if day < (oldest := oldest_day(today)):
        raise ValueError(f"That day, {day.isoformat()}, is more than five years ago. Check the year: the earliest it "
                         f"takes is {oldest.isoformat()}.")
    to, note = " ".join(to.split())[:120], note.strip()[:2000]
    # With its year, or one dated last January would be read as this one's (worksearch._outreach).
    detail = f"On {day:%b} {day.day}, {day.year}" + (f", to {to}" if to else "") + "." + (f" {note}" if note else "")
    passed = job_id in interviews.round_steps(conn) and interviews.standing(conn)[job_id][0] != "ahead"
    if job["status"] == "applied" and (job["next_action"] == "Follow up" or passed):
        applied = day_applied(job)
        remind = (max(applied, day) + timedelta(days=follow_up_days)).isoformat()
        conn.execute("UPDATE jobs SET next_action = 'Follow up', next_action_date = ? WHERE id = ?", (remind, job_id))
    log_event(conn, job_id, REACHED_OUT, detail)


def outreach(conn) -> set[int]:
    """The jobs you've logged reaching out about."""
    return {row[0] for row in conn.execute("SELECT DISTINCT job_id FROM events WHERE kind = ?", (REACHED_OUT,))}


def taken_back(conn) -> set[int]:
    """The status lines Back a stage has taken back, by their ids: those since the stage it went back to, which then settle no
    mail. It goes back to the last line of that stage before it (`tracking.back_a_stage`), or where the timeline has none, past
    those of a later one."""
    marks = ", ".join("?" * len(STATUSES))
    rows = conn.execute(
        f"""SELECT id, job_id, kind, detail FROM events WHERE kind IN ({marks})
            AND job_id IN (SELECT job_id FROM events WHERE detail = ? AND kind IN ({marks})) ORDER BY id""",
        (*STATUSES, MOVED_BACK, *STATUSES)).fetchall()
    back: set[int] = set()
    standing: dict[int, list[tuple[int, str]]] = {}
    for row in rows:
        lines = standing.setdefault(row["job_id"], [])
        if row["detail"] == MOVED_BACK:
            to = next((place + 1 for place in reversed(range(len(lines))) if lines[place][1] == row["kind"]), None)
            if to is None:
                later = ACTIVE[ACTIVE.index(row["kind"]) + 1:] if row["kind"] in ACTIVE else ()
                to = next((place + 1 for place in reversed(range(len(lines))) if lines[place][1] not in later), 0)
            back.update(number for number, _ in lines[to:])
            del lines[to:]
        lines.append((row["id"], row["kind"]))
    return back


WAITING, DISMISSED = 0, -1


def mail_by_job(conn) -> dict[int, dict[str, int]]:
    """Each job's detected mail, by its timeline line in the order it came, and what became of it: WAITING, DISMISSED, or
    the id of the status event that settled it.

    A status you log settles all the mail before it, and one the board check or Reopen sets none of it, nor does one Back a
    stage has taken back. A dismissal
    settles the one message its line names, and one that names none, as every one did before #861, all the mail before
    it."""
    rows = conn.execute(
        f"""SELECT id, job_id, kind, detail FROM events
            WHERE kind IN ({", ".join("?" * (len(STATUSES) + 2))}) AND job_id IN (SELECT job_id FROM events WHERE kind = ?)
              AND job_id NOT IN (SELECT id FROM jobs WHERE joined_to IS NOT NULL) AND NOT {SETTLES_NOTHING}
            ORDER BY id""",
        (REPLY_DETECTED, REPLY_DISMISSED, *STATUSES, REPLY_DETECTED),
    ).fetchall()
    jobs: dict[int, dict[str, int]] = {}
    undone = taken_back(conn) if rows else set()
    for row in rows:
        if row["id"] in undone:
            continue
        mail = jobs.setdefault(row["job_id"], {})
        if row["kind"] == REPLY_DETECTED:
            mail[row["detail"]] = WAITING
        elif row["kind"] == REPLY_DISMISSED and row["detail"] in mail:
            mail[row["detail"]] = DISMISSED
        else:
            by = DISMISSED if row["kind"] == REPLY_DISMISSED else row["id"]
            mail.update({line: by for line, became in mail.items() if became == WAITING})
    return jobs


def _kept_mail(conn, detail: str) -> dict[str, Any]:
    """A message by its timeline line, with its kind and text where they were kept. The sender wrote the text, so it's
    shown as text only."""
    kept = conn.execute("SELECT kind, excerpt FROM reply_mail WHERE detail = ?", (detail,)).fetchone()
    return {"detail": detail, "kind": (kept["kind"] or "") if kept else "", "excerpt": (kept["excerpt"] or "") if kept else ""}


def settled_mail(conn) -> dict[int, list[dict[str, Any]]]:
    """The mail the last status you logged over any settled, by job, newest first, while its text is kept: what gave the
    day or the step that's asked for next, which nothing would show once it's settled."""
    found = {}
    for job_id, mail in mail_by_job(conn).items():
        last = max(mail.values(), default=WAITING)
        messages = [_kept_mail(conn, line) for line, became in mail.items() if became == last > WAITING]
        messages.sort(key=lambda message: reply_date(message["detail"]), reverse=True)
        if messages := [message for message in messages if message["excerpt"]]:
            found[job_id] = messages
    return found


def open_replies(conn) -> dict[int, list[dict[str, Any]]]:
    """Detected mail you haven't dealt with yet, by job, the one to show first leading: mail that reads as an answer, then
    mail that reads as nothing, each newest first, so a shop's statement never hides a rejection (#861)."""
    found: dict[int, list[dict[str, Any]]] = {}
    for job_id, mail in mail_by_job(conn).items():
        for detail in reversed([line for line, became in mail.items() if became == WAITING]):
            found.setdefault(job_id, []).append(_kept_mail(conn, detail))
    for messages in found.values():
        # By the date its line ends with, since a mail check may read an older message after a newer one.
        messages.sort(key=lambda message: (bool(message["kind"]), reply_date(message["detail"])), reverse=True)
    return found


def open_mentions(conn, at: datetime | None = None) -> dict[str, list[int]]:
    """The mail that may be about an application (MAY_BE_ABOUT) and still waits, the newest first, by its timeline line, with the
    jobs it's on."""
    since = ((at or datetime.now(UTC)) - timedelta(days=MAY_BE_DAYS)).isoformat(timespec="seconds")
    undone = ", ".join(map(str, sorted(taken_back(conn))))  # As mail_by_job leaves them out.
    found: dict[str, list[int]] = {}
    for row in conn.execute(
            f"""SELECT job_id, detail FROM events AS mail WHERE kind = ? AND ts >= ?
                AND job_id IN (SELECT id FROM jobs WHERE {SENT})
                AND NOT EXISTS (SELECT 1 FROM events WHERE job_id = mail.job_id AND id > mail.id
                                AND (kind IN (?, ?) AND detail = mail.detail OR kind IN ({', '.join('?' * len(STATUSES))}) AND NOT {SETTLES_NOTHING}
                                     AND id NOT IN ({undone})))
                ORDER BY id""", (MAY_BE_ABOUT, since, ABOUT_DISMISSED, REPLY_DETECTED, *STATUSES)):
        found.setdefault(row["detail"], []).append(row["job_id"])
    return dict(sorted(found.items(), key=lambda mail: reply_date(mail[0]), reverse=True))


def reply_sent(conn, job, rejected: bool, pressed: str = "") -> str | None:
    """When the mail you confirm by logging a reply, or a rejection, was sent (#909): the message you pressed the button
    on, by its line, or else the first waiting on the job that reads as what you log. Mail that reads as neither, such as
    a newsletter, says nothing of when you heard. None if there's none, or it gives no time. It's never ahead of now,
    whatever the mail says, nor before what the job had reached, which it answers."""
    waiting = open_replies(conn).get(job["id"], [])
    mail = (next((message for message in waiting if message["detail"] == pressed), None)
            or next((message for message in waiting if message["kind"] == ("rejection" if rejected else "response")), None))
    try:
        sent = datetime.fromisoformat(reply_date(mail["detail"]).replace(" UTC", "+00:00")) if mail else None
    except ValueError:
        return None
    if sent is None or sent.tzinfo is None:
        return None
    # A second after, since a reply with the application's own stamp is one whose day isn't known (interviews.reply_known).
    reached = [datetime.fromisoformat(job[at]).astimezone() + timedelta(seconds=1)
               for at in ("applied_at", "response_at", "interview_at", "offer_at") if job[at]]
    return min(max([sent, *reached]), datetime.fromisoformat(now())).astimezone(UTC).isoformat(timespec="seconds")


def reply_date(detail: str) -> str:
    """When a possible reply was sent, as its timeline line ends, in an order that sorts."""
    return detail.rpartition("| Date: ")[2]


def possible_replies(conn) -> dict[int, dict[str, Any]]:
    """The mail to show on each job with some you haven't dealt with yet, how many wait there, and all of them."""
    return {job_id: {**messages[0], "count": len(messages), "waiting": messages} for job_id, messages in open_replies(conn).items()}


def dismiss_reply(conn, job_id: int, detail: str | None = None, jobs: list[int] | None = None) -> list[int]:
    """Settle one message, by its timeline line: the one the page showed, or the one shown now if it names none. It's
    settled on this job, or on each of `jobs`, the ones the page named, and never on another that has it. Answers the
    events that did it, for undo_dismissal().

    Where it's settled already it's left as it is, as when a second tab presses what the first did. A job in `jobs`
    that never had it refuses them all."""
    waiting = open_replies(conn)
    if detail is None:
        if jobs is not None:
            raise ValueError("Say which mail to dismiss on those jobs.")
        detail = waiting[job_id][0]["detail"] if job_id in waiting else ""
    else:
        have = {row[0] for row in conn.execute("SELECT job_id FROM events WHERE kind IN (?, ?) AND detail = ?", (REPLY_DETECTED, MAY_BE_ABOUT, detail))}
        if not {job_id, *(jobs or ())} <= have:
            raise ValueError("That mail isn't on this job." if jobs is None else "That mail isn't on every job named.")
    settled, mentioned = [], open_mentions(conn).get(detail, [])
    for each in dict.fromkeys([job_id] if jobs is None else jobs):
        replied = detail in [message["detail"] for message in waiting.get(each, [])]
        if replied or each in mentioned:
            log_event(conn, each, REPLY_DISMISSED if replied else ABOUT_DISMISSED, detail)
            settled.append(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
    return settled


def undo_dismissal(conn, events: list[int]) -> None:
    """Take back one press of Dismiss, by the events it logged, so the mail waits again where nothing since settled it."""
    marks = ", ".join("?" * len(events))
    found = conn.execute(f"SELECT detail FROM events WHERE kind IN (?, ?) AND id IN ({marks})", (REPLY_DISMISSED, ABOUT_DISMISSED, *events)).fetchall()
    if len(found) != len(set(events)) or len({row["detail"] for row in found}) != 1:
        raise ValueError("That was undone already.")
    conn.execute(f"DELETE FROM events WHERE kind IN (?, ?) AND id IN ({marks})", (REPLY_DISMISSED, ABOUT_DISMISSED, *events))


def ghosted_by_board_check(conn, job_id: int) -> bool:
    """Whether the status a job stands at is the board check's own call that it was ghosted, not one of yours."""
    last = conn.execute(
        f"""SELECT kind, {BY_BOARD_CHECK} AS automatic FROM events
            WHERE job_id = ? AND kind IN ({', '.join('?' * len(STATUSES))}) ORDER BY id DESC LIMIT 1""", (job_id, *STATUSES)).fetchone()
    return bool(last and last["kind"] == "ghosted" and last["automatic"])


def fix_attempts(conn) -> dict[int, int]:
    """How many times each blocked draft has failed the fact checker since you last asked for it, by job.

    A block that took a ready draft out of Ready is no try at writing it: the draft passed, and what blocked it was a
    check of it again, after a hand edit, a refresh or a change to your sources (r4 adversarial 2, QA 4). Only the
    blocks after that one count, each a draft written again that failed."""
    rows = conn.execute(
        """SELECT e.job_id, e.kind FROM events AS e JOIN jobs AS j ON j.id = e.job_id
           WHERE j.status = 'needs_fix' AND e.kind IN ('needs_fix', 'ready', 'shortlisted', 'new', ?) AND e.id > COALESCE(
               (SELECT MAX(id) FROM events WHERE job_id = e.job_id AND kind = ?), 0)
           ORDER BY e.id""",
        (TAILOR_REQUESTED, TAILOR_REQUESTED),
    ).fetchall()
    tries: dict[int, int] = {}
    before: dict[int, str] = {}
    for row in rows:
        job_id, kind = row["job_id"], row["kind"]
        if kind == "needs_fix" and before.get(job_id) != "ready":
            tries[job_id] = tries.get(job_id, 0) + 1
        before[job_id] = kind
    return {job_id: count for job_id, count in tries.items() if count}


def unclear_verdicts(conn) -> dict[int, int]:
    """How many times Claude's answer on each prospect held no single verdict, by job, since you last asked for the job or
    changed its text. A Claude run that failed isn't one: that says nothing about the posting."""
    rows = conn.execute(
        """SELECT e.job_id, COUNT(*) FROM events AS e JOIN jobs AS j ON j.id = e.job_id
           WHERE j.status = 'new' AND e.kind = ? AND e.id > COALESCE(
               (SELECT MAX(id) FROM events WHERE job_id = e.job_id
                AND (kind = ? OR (kind = 'edited' AND detail LIKE 'Description:%'))), 0)
           GROUP BY e.job_id""", (NO_VERDICT, TAILOR_REQUESTED)).fetchall()
    return {job_id: count for job_id, count in rows}


# Where one of the assay's findings ends in a needs_fix event's detail, which joins them with "; ": before the next
# one's opening capital, outside any line a finding quotes, which may hold "; " and a capital itself.
NEXT_FINDING = re.compile(r"; (?=[A-Z])")
QUOTED_LINE = re.compile(r"(?<!\w)'[^\n]{2,}?'(?!\w)|(?<!\w)\"[^\n]{2,}?\"(?!\w)")
FINDINGS_KEPT = 500
# What a "polished" event says when the pass it made failed and the draft that passed before it was put back, so the
# block it logged was of a draft thrown away, and no try of the one that's back.
PUT_BACK = "that passed is back"
# How a "ready" event ends when it was an update to the fact check, or a fact you added, that let a blocked draft pass as
# it stood (#895): no try at the draft passed, so passed_after() counts none.
AS_IT_STOOD = "The draft itself didn't change."


def findings_of(detail: str) -> list[str]:
    """The assay's findings a needs_fix event's detail holds, each whole, in order."""
    quoted = [(found.start(), found.end()) for found in QUOTED_LINE.finditer(detail)]
    cuts = [match.start() for match in NEXT_FINDING.finditer(detail)
            if not any(start < match.start() < end for start, end in quoted)]
    pieces = [detail[start:end] for start, end in zip([0, *(cut + 2 for cut in cuts)], [*cuts, len(detail)], strict=True)]
    return [piece for piece in pieces if piece.strip()]


def passed_after(conn, job_id: int) -> dict[str, Any] | None:
    """For a draft whose latest pass came after the assay blocked tries at it, how many blocked tries there were and
    what the first was blocked for (#524): {"blocked": n, "first": its first finding, "findings": all of them}. None for
    a draft that passed first time.

    Only real tries count: the drafts written towards this pass. A block of a pass made to clear warnings, which was
    thrown away and the draft that passed put back, isn't one. Nor is a draft that passed before it was blocked again,
    by a recheck, an edit or a change to the fact bank: that pass is no Nth try, and the block may be of a draft that's
    gone, so nothing is said. One the fact check itself stopped blocking passed as it stood, on no try at all."""
    rows = conn.execute("SELECT kind, detail FROM events WHERE job_id = ? AND kind IN ('ready', 'needs_fix', 'polished') "
                        "ORDER BY id", (job_id,)).fetchall()
    if any((row["detail"] or "").endswith(AS_IT_STOOD) for row in rows[-1:]):
        return None
    seen: list[tuple[str, str]] = []
    for row in rows:
        if row["kind"] != "polished":
            seen.append((row["kind"], row["detail"] or ""))
        elif PUT_BACK in (row["detail"] or "") and [kind for kind, _ in seen[-3:]] == ["ready", "needs_fix", "ready"]:
            # The pass's own block, and the draft that passed put back. With no pass before them, as when the run was killed
            # before the pass was judged, they're the tries that led to this one (#898).
            del seen[-2:]
    if not seen or seen[-1][0] != "ready":
        return None
    blocked = []
    for kind, detail in reversed(seen[:-1]):
        if kind == "ready":
            return None
        blocked.append(detail)
    if not blocked:
        return None
    findings = findings_of(blocked[-1])
    # The event keeps the first FINDINGS_KEPT characters of the findings, so the last of them may be cut short.
    if findings and len(blocked[-1]) >= FINDINGS_KEPT:
        findings[-1] += "…"
    return {"blocked": len(blocked), "first": findings[0] if findings else "", "findings": findings}


# Said wherever Claude's reason would be, while the one it gave can't be shown (jobs.reason_held).
REASON_HELD = "Claude's reason was held back: it says something your facts don't."


def job_dict(row: sqlite3.Row, include_description: bool = False) -> dict[str, Any]:
    data = dict(row)
    data.pop("undo", None)  # Only Undo reads it.
    data.pop("board_text", None)  # Only matching a board's listings reads it, and it's the board's text, unfenced.
    data.pop("fit_advice", None)  # Only the job's own panel shows it, once it's checked against the fact bank (stretch.py).
    if data.pop("reason_held", None):  # What it was held back for repeats what it said.
        data["fit_reason"] = REASON_HELD
    if not include_description:
        data.pop("description", None)
    for key in ("score_reasons", "flags", "files"):
        data[key] = json.loads(data.get(key) or "[]")
    # A posting you added yourself, which is labelled so, judged ahead of the boards' postings and kept whatever their
    # filters think. It isn't a pick: that's `priority`, which only Tailor this one first sets (#539).
    data["added"] = data.get("source_key") == "manual"
    if data["score_reasons"]:
        from . import score  # Here, since score's own imports read this module.

        data["score_reasons"] = [score.said_now(reason) if isinstance(reason, str) else reason for reason in data["score_reasons"]]
    data["check_result"] = json.loads(data["check_result"]) if data.get("check_result") else None
    if data["check_result"]:
        from . import allowed  # Here, since it reads this module.

        # What you allowed is listed apart from what's worth a look, wherever the draft is shown or counted.
        data["check_result"] = allowed.sort_out(data["check_result"], data.get("id"), data.get("applied_at"), data.get("first_seen"))
    if "offer_terms" in data:
        try:
            terms = json.loads(data["offer_terms"]) if data["offer_terms"] else None
        except ValueError:
            terms = None
        data["offer_terms"] = terms if isinstance(terms, dict) and terms else None
    return data


def local_day(iso: str) -> date:
    """The day a stored timestamp falls on in this computer's time zone, the day the page shows for it. Its first ten
    characters are the day in UTC, which is tomorrow's date for an evening anywhere in the Americas."""
    return datetime.fromisoformat(iso).astimezone().date()


def day_of(job, stamp: str) -> date:
    """The day of one of a job's stamps in DAY_OF: the one kept with it, wherever it's read, or for one with none kept, as
    it falls here."""
    return date.fromisoformat(job[DAY_OF[stamp]]) if job[DAY_OF[stamp]] else local_day(job[stamp])


def day_applied(job) -> date:
    """The day an application was sent, as it was where you sent it."""
    return day_of(job, "applied_at")


def quiet_days_since(iso: str | None, today: date | None = None) -> int | None:
    """Days from the day of `iso` to today, both as calendar days here. Whole 24-hour periods would put "9 days" beside
    an application sent on the 28th when it's the 8th, for one sent late in the day."""
    if not iso:
        return None
    return ((today or datetime.now().astimezone().date()) - local_day(iso)).days
