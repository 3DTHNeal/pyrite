"""The dashboard server. Localhost only, because this data includes your whole job search.

Posting text comes from the internet, so the page never treats it as HTML, and
requests from other websites can neither read this data nor change it.
"""
import base64
import hashlib
import http.cookies
import json
import os
import re
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import tomllib
import traceback
import webbrowser
from collections.abc import Callable, Iterator
from contextlib import ExitStack, closing, contextmanager, suppress
from dataclasses import asdict
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse

from . import (
    allowed,
    answers,
    backup,
    blocked,
    checks,
    claude_code,
    companies,
    confirm,
    confirmed,
    culture,
    dashkey,
    dealbreakers,
    demand,
    discover,
    doctor,
    drafthold,
    drafts,
    errorlog,
    export,
    facts,
    factsuggest,
    fill,
    gapchat,
    gaps,
    guide,
    health,
    interviews,
    inuse,
    keepdraft,
    launch,
    link,
    mail,
    market,
    myroles,
    nearby,
    notify,
    offers,
    options,
    outlook,
    outreach,
    pay,
    places,
    prep,
    prices,
    profile,
    publicfile,
    recheck,
    recorded_twice,
    refresh,
    relocate,
    resumeimport,
    schedule,
    secondcopy,
    settings,
    signals,
    signin,
    steps,
    store,
    stretch,
    tasks,
    tidy,
    tracking,
    unenforced,
    update,
    whyfailed,
    words,
    workday,
    worksearch,
    workspace,
)
from . import score as scoring
from .discover import last_full_sweep
from .pagestate import (
    DEFAULT_MAX_PER_COMPANY,
    NOT_SENT,
    SEEN,
    _applied_by_company,
    _attach_history,
    _attach_judging,
    _attach_runs,
    _changed_since_check,
    _enrich,
    _facts_now,
    _nothing_named,
    _replies,
    _scam_alerts,
    _verdict_key,
    build_state,
)
from .pipeline import NO_TEXT_SAID, download_name, finish_job, fit_disagreement, no_posting, ready_to_send, recheck_after_facts, send_order, send_reasons
from .postings import SameRole, add_manual_job, add_posting, safe_url, tracked_by_role, tracked_by_url  # noqa: F401
from .store import (
    ACTIVE,
    DEFAULT_FIX_ATTEMPTS,
    IS_EXAMPLE,
    ROOT,
    TAILOR_REQUESTED,
    connect,
    fix_attempts,
    get_job,
    job_dict,
    load_config,
    log_event,
    set_status,
)

STATIC = Path(__file__).parent / "static"
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
SERVABLE_ROOTS = ("applications", "archive")
MIME = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".md": "text/plain; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}
STAGE_TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/static/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/static/focus.js": ("focus.js", "text/javascript; charset=utf-8"),
    "/static/hint.js": ("hint.js", "text/javascript; charset=utf-8"),
    "/static/style.css": ("style.css", "text/css; charset=utf-8"),
    "/static/look.css": ("look.css", "text/css; charset=utf-8"),
    "/static/look.js": ("look.js", "text/javascript; charset=utf-8"),
    # The outlines the map on Prospects is drawn on, made by art/map/build.py.
    "/static/us-states.json": ("us-states.json", "application/json; charset=utf-8"),
    # The same country stretched by where an industry's jobs are, a file for each, made by art/map/stretch.py.
    **{f"/static/jobs/{path.name}": (f"jobs/{path.name}", "application/json; charset=utf-8") for path in sorted((STATIC / "jobs").glob("*.json"))},
    "/static/profile.js": ("profile.js", "text/javascript; charset=utf-8"),
    # Each Profile section's editor is its own file, and page() loads every one of them.
    **{f"/static/profile/{path.name}": (f"profile/{path.name}", "text/javascript; charset=utf-8")
       for path in sorted((STATIC / "profile").glob("*.js"))},
    "/static/companies.js": ("companies.js", "text/javascript; charset=utf-8"),
    "/static/stages.js": ("stages.js", "text/javascript; charset=utf-8"),
    # Each Pipeline stage's page is a script and a stylesheet of its own, and page() loads every one of them.
    **{f"/static/stages/{path.name}": (f"stages/{path.name}", STAGE_TYPES[path.suffix])
       for path in sorted((STATIC / "stages").iterdir()) if path.suffix in STAGE_TYPES},
    # The other views that have moved out of app.js, a script each, and page() loads every one of them (#247).
    **{f"/static/views/{path.name}": (f"views/{path.name}", "text/javascript; charset=utf-8")
       for path in sorted((STATIC / "views").glob("*.js"))},
    # The mark, its two animations and the stage icons, drawn by art/icons/build.py.
    **{f"/static/icons/{path.name}": (f"icons/{path.name}", "image/png") for path in sorted((STATIC / "icons").glob("*.png"))},
}
# Each of them as it was when the dashboard started, so a code folder that changes under it, as by a git pull, can't put
# a newer page in front of the Python still running (#247).
STATIC_READ = {src: (STATIC / name).read_bytes() for src, (name, _) in STATIC_FILES.items()}
# The lines in index.html that page() replaces: with a script tag for each Profile section's editor, with a script tag
# and a stylesheet link for each stage's page, and with a script tag for each other view.
SECTIONS_MARK = "<!-- profile sections -->"
STAGES_MARK = "<!-- stage pages -->"
STAGE_STYLES_MARK = "<!-- stage styles -->"
VIEWS_MARK = "<!-- views -->"
WORKSPACE_MARK = 'data-workspace=""'


def _tags(folder: str, suffix: str, tag: str) -> str:
    return "\n".join(tag.format(src) for src in STATIC_FILES if src.startswith(f"/static/{folder}/") and src.endswith(suffix))


def page() -> bytes:
    """index.html with a script tag for every file in static/profile/, static/stages/ and static/views/, and a link for
    every stage's stylesheet, each in place of its mark. No section's, stage's or view's file uses another's as it loads,
    so their order doesn't matter, and adding one adds no line to a list here.

    It also names the workspace, for the copy of the state the browser keeps, so one workspace's is never drawn for
    another (#825). The page is served to a browser without the key, so the name says nothing of where the workspace is."""
    named = hashlib.sha256(f"{dashkey.get()}\n{ROOT.resolve()}".encode()).hexdigest()[:16]
    text = STATIC_READ["/"].decode("utf-8").replace(WORKSPACE_MARK, f'data-workspace="{named}"', 1)
    script = '<script src="{}"></script>'
    for mark, folder in ((SECTIONS_MARK, "profile"), (STAGES_MARK, "stages"), (VIEWS_MARK, "views")):
        text = text.replace(mark, _tags(folder, ".js", script), 1)
    return text.replace(STAGE_STYLES_MARK, _tags("stages", ".css", '<link rel="stylesheet" href="{}">'), 1).encode()
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
HEARD_BACK = {"reply": "responded", "interview": "interviewing", "offer": "offer", "rejected": "rejected"}
# What the dashboard's own buttons set. Ready and needs_fix come only from the fact checker, and accepted only from an
# offer, with the accept action.
USER_STATUSES = ("applied", "passed", "ghosted", "withdrawn")
RECHECKABLE = recheck.RECHECKABLE
# The buttons that have Claude rewrite a draft, and which kind of rewrite each is.
REFRESH_ACTIONS = {"refresh_resume": refresh.RESUME_KIND, "refresh_letter": refresh.LETTER_KIND, "draft_again": refresh.AGAIN_KIND}
# The longest text each box on the page takes. The page stops typing at these, and the server refuses longer rather
# than cutting it short without saying so.
MAX_NOTE = 2000  # The note that goes with a status change.
MAX_NOTES = 5000  # Your notes on a job.
MAX_NEXT_STEP = 300
MAX_LINK = 2000  # A posting's web address. Anything longer was pasted into the wrong box.
MAX_RESUME = 5_000_000  # A resume to import, in bytes. A PDF with a photo in it still fits.
# How much of a post that's too large is read and dropped, so its sender still sees the answer.
DRAIN_LIMIT = 16_000_000
IMPORT_BODY = MAX_RESUME * 4 // 3 + 100_000  # The post that carries one, base64 in JSON.
# The posts that carry a file inside their JSON, so may be bigger than the rest.
UPLOADS = ("/api/profile/import-resume", "/api/profile/suggest-facts")
IMPORT_PREFIX = "pyrite-import-"  # The folder a resume is read in, gone once it has been read.
# A job's or an alert's number. Longer ones can't be one, and SQLite can't even look them up.
JOB_ID = r"(\d{1,18})"
# Tells this server from the one that replaces it after an update, so the page knows when to reload.
SERVER_ID = f"{os.getpid()}-{time.time_ns()}"
# How long a browser keeps the key: 400 days, the most a browser will keep a cookie.
KEY_COOKIE_SECONDS = 400 * 86400


def _text(body: dict[str, Any], key: str, label: str, limit: int) -> str:
    """A text field from a request, trimmed. Anything but text, or text over `limit`, is refused rather than stored
    some other way or cut short."""
    value = body.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{label} should be text.")
    value = value.strip()
    if len(value) > limit:
        raise ValueError(f"{label} can be at most {limit:,} characters, and that's {len(value):,}, so nothing was saved. Shorten it and try again.")
    return value


def _status_before_pass(conn, job_id: int) -> str | None:
    """What a passed job was before you passed on it, if that was a job not yet sent. None means Pass can't be undone. One
    your filters left out was a prospect."""
    if get_job(conn, job_id)["left_out"]:
        return "new"
    kinds = tracking.decisions(conn, job_id)
    if not kinds or kinds[0] != "passed":
        return None
    # A job found and passed has no status event before the pass.
    before = next((kind for kind in kinds if kind != "passed"), "new")
    return before if before in NOT_SENT else None


class _Build:
    def __init__(self, changes: int) -> None:
        self.changes = changes
        self.done = threading.Event()
        self.state: dict[str, Any] | None = None
        self.error: BaseException | None = None


class SharedState:
    """The page's state, worked out once for every request that asks while a build is going.

    The first build after a start reads every posting and takes several seconds, and two at once would each take about
    twice as long. So a request that comes while one is going waits for it and takes its answer, unless something was
    changed through the dashboard since that build began: then it gets a build of its own, so a job you just passed
    never comes back. `warm` starts a build as the server starts, before the page asks.
    """

    def __init__(self, build: Callable[[], dict[str, Any]]) -> None:
        self._build = build
        self._lock = threading.Lock()
        self._quiet = threading.Condition(self._lock)
        self._changes = 0  # Changes begun through the dashboard.
        self._changing = 0  # Changes still going.
        self._settling = 0  # Those of them that wait in settle(), which wait for no other that does.
        self._mine = threading.local()  # Whether this thread has a change going.
        self._going: _Build | None = None

    @contextmanager
    def changing(self) -> Iterator[None]:
        """Around anything that may change what the state says."""
        with self._lock:
            self._changes += 1
            self._changing += 1
        self._mine.going = True
        try:
            yield
        finally:
            self._mine.going = False
            with self._lock:
                self._changing -= 1
                self._quiet.notify_all()

    def settle(self, seconds: float) -> bool:
        """Wait up to this long for every change but this thread's own to be over, and say whether they are."""
        mine = int(getattr(self._mine, "going", False))
        with self._lock:
            self._settling += mine
            self._quiet.notify_all()
            try:
                return self._quiet.wait_for(lambda: self._changing <= self._settling, seconds)
            finally:
                self._settling -= mine

    def get(self) -> dict[str, Any]:
        with self._lock:
            going = self._going
            if going is None or going.changes != self._changes:
                going = None
                mine = _Build(self._changes)
                # A build that began while a change was going may have missed it, so nothing else takes its answer.
                if not self._changing:
                    self._going = mine
        if going is not None:
            going.done.wait()
            if going.error is not None or going.state is None:
                raise going.error or RuntimeError("The dashboard's state couldn't be worked out.")
            return going.state
        try:
            mine.state = self._build()
        except BaseException as err:
            mine.error = err
            raise
        finally:
            mine.done.set()
            with self._lock:
                if self._going is mine:
                    self._going = None
        return mine.state

    def warm(self) -> None:
        """Start a build now, in the background. A problem it finds is said when the page asks, not here."""
        def build() -> None:
            try:
                self.get()
            except Exception:
                pass
        threading.Thread(target=build, name="pyrite-warm", daemon=True).start()


def _state_now() -> dict[str, Any]:
    with closing(connect()) as conn:
        cfg = load_config()
        # What a killed run left of a draft is settled first, or To do would list it as it isn't, and so is a next step whose
        # round is over. The page never goes without its state for any: a draft stays as it is until it's opened, or marked
        # for Check all.
        for settles in (lambda: keepdraft.mend_all(conn), lambda: recheck.by_itself(conn, cfg), lambda: offers.move_steps_on(conn)):
            try:
                settles()
            except Exception as err:
                conn.rollback()
                _kept(err)
        return build_state(conn, cfg)


STATE = SharedState(_state_now)


@nearby.one_look()
def job_detail(conn, job_id: int, cfg: dict[str, Any]) -> dict[str, Any]:
    keepdraft.mend(conn, job_id)  # Before it's read: a run that was killed may have left the draft half written (#779).
    last_run = last_full_sweep(conn)
    job = _enrich(get_job(conn, job_id), cfg, date.today().isoformat(), include_description=True,
                  swept_at=last_run["started_at"] if last_run else None, context=signals.context(conn, cfg, date.today()))
    job.update(discover.marks(conn, get_job(conn, job_id), job, cfg))
    _attach_runs(job, _replies(conn), refresh.states(conn), prep.states(conn), fix_attempts(conn),
                 _scam_alerts(mail.open_alerts(conn)))
    _attach_history(job, _applied_by_company(conn), cfg.get("dashboard", {}).get("max_per_company", DEFAULT_MAX_PER_COMPANY),
                    companies.keen(conn, date.today()))
    _attach_judging(job, store.unclear_verdicts(conn))
    job["encouraged"] = job_id in companies.encouraged(conn)
    # Its employer: each other's interest, and how much has been done there (companies.py).
    job["employer"] = companies.of_job(conn, get_job(conn, job_id))
    job["seen"] = bool(conn.execute("SELECT 1 FROM events WHERE job_id = ? AND kind = ?", (job_id, SEEN)).fetchone())
    # Why it ranks here, as the page's own list has it (#548, #554): Score against Fit, and for a draft that can go,
    # what put it at its place in the order To do's Send items keep.
    job["fit_gap"] = fit_disagreement(job, cfg["run"])
    # For a stretch, what it's missing and the fact bank's own lines to lead with, held to the fact bank as it is now;
    # and in the Score's reasons, which keywords you listed the fact bank doesn't hold (#579). Neither number changes.
    job["stretch_advice"] = stretch.advice(job, get_job(conn, job_id)["fit_advice"], cfg)
    # Before you apply quotes the flags that warn, so the Score's line has only their points (#627), and nothing of one at 0,
    # a dealbreaker that moved no number (#665).
    said = {f"{label.lower()} +0" for label in job["flag_warns"]}
    job["score_reasons"] = scoring.quoted_reasons(
        [reason for reason in stretch.marked_reasons(job["score_reasons"], stretch.unheld_keywords(job, cfg)) if reason not in said],
        {label: quote for label, quote in job["flag_quotes"].items() if label not in job["flag_warns"]})
    job["send_why"] = ""
    if job["status"] == "ready" and not job["posting_closed_at"] and not job["refreshing"] and not job["changed_since_check"]:
        running = {i for i, run in refresh.states(conn).items() if run and run.get("state") == "running"}
        line = send_reasons(send_order(j for j in ready_to_send(conn, cfg) if j["id"] not in running))
        job["send_why"] = next((j["send_why"] for j in line if j["id"] == job_id), "")
    job["can_unpass"] = job["status"] == "passed" and _status_before_pass(conn, job_id) is not None
    # A ready draft that passed after blocked tries says what the first was blocked for, beside its pass (#524).
    job["passed_after"] = store.passed_after(conn, job_id) if job["status"] == "ready" else None
    job["reached_out"] = job_id in store.outreach(conn)
    # For a second record of an application, the job that is the application (recorded_twice.py).
    job["application"] = store.application_of(conn, job_id) if job["joined_to"] else None
    job["applied_on"] = _as_shown(get_job(conn, job_id), tracking.APPLIED_ON)
    job["can_reach_out"] = bool(job["applied_at"]) and job["status"] in store.ACTIVE
    # What Edit, Remove and Back a stage offer (tracking.py).
    job["also_listed"] = discover.also_listed(conn, job, cfg)
    job["added_by_you"] = job["source_key"] in tracking.ADDED_BY_YOU
    job["can_remove"] = job["added_by_you"] and not job["app_folder"]
    job["on_work_record"] = job["can_remove"] and worksearch.goes_with(conn, cfg, job_id)
    job["can_go_back"] = job["status"] in tracking.AFTER_REPLY
    job["can_unsend"] = tracking.undo_takes_applied(conn, get_job(conn, job_id))
    job["last_move"] = tracking.last_move(get_job(conn, job_id))
    job["pay_editable"] = job["added_by_you"] or tracking.pay_is_yours(conn, store.get_job(conn, job_id))
    job["text_editable"] = job["added_by_you"] or tracking.text_is_yours(conn, store.get_job(conn, job_id))
    # Interview rounds and the people on it, once it's sent (interviews.py).
    job["rounds"] = interviews.rounds(conn, job_id)
    job["undo_takes_round"] = tracking.undo_takes_round(store.get_job(conn, job_id))
    job["people"] = interviews.people(conn, job_id)
    job["round_kinds"], job["person_roles"] = interviews.KINDS, interviews.ROLES
    job["fix_limit"] = cfg["run"].get("fix_attempts", DEFAULT_FIX_ATTEMPTS)
    job["can_refresh"] = job["status"] in refresh.REFRESHABLE and bool(job["app_folder"]) and not job["frozen"] and not job["no_posting"]
    job["can_recheck"] = job["status"] in RECHECKABLE and bool(job["app_folder"]) and not IS_EXAMPLE
    # The draft's own text, so it can be read against the posting here, and edited while it's still a draft.
    job["draft_text"] = drafts.shown(get_job(conn, job_id))
    job["draft_hash"] = drafts.hashes(job["draft_text"])
    job["written_with"] = myroles.written_with(conn, job, cfg)
    job["can_edit"] = drafts.refusal(conn, job) is None
    # Why a rewrite waits, for a ready draft a run is still writing, which the page can't tell for itself (#616).
    job["rewrite_waits"] = refresh.run_writing(conn, job_id, "Rewrite it") or ""
    job["posting_changed"] = discover.changed_since_drafted(conn, job) if job["status"] == "ready" else None
    # Edited on the dashboard since Claude last wrote it, so a rewrite would throw the edit away (#569).
    job["hand_edited"] = drafts.hand_edited(conn, job_id)
    # Which line each number and term the verdict lists is on, in the documents as they are now (#531).
    job["check_where"] = drafts.check_where(job["draft_text"], job["check_result"])
    # The fact each blocked number contradicts, beside it, and the lines Add it to your fact bank takes (#584, #585).
    # None is offered while the facts can't be read: with no line of theirs to go by, any number would look new.
    facts = _facts_now()
    job["blocked_lines"] = drafts.blocked_lines(job, facts) if facts is not None else []
    # The lines of a blocked draft you could confirm as honest, and the fact bank's version they'd be added to (#417).
    job["confirmable"] = drafts.confirmable_now(conn, job, cfg)
    job["facts_version"] = profile.version(profile.read("facts")) if job["confirmable"] else ""
    # The titles your record holds, which confirming a line that gives another names beside it (#580).
    job["record_titles"] = list(profile.known_titles(cfg)) if job["confirmable"] else []
    # A new workspace being set up asks for no code (confirm.asks), so the panel says which it is.
    job["confirm_needs_code"] = confirm.asks()
    job["can_refresh_letter"] = job["can_refresh"] and job["draft_text"]["letter"] is not None
    # A draft blocked for its resume can't pass by a new letter, so Refresh cover letter's question says so first (#573).
    job["resume_blocks"] = refresh.resume_blocks(job)
    # Nor can one blocked for its letter by a new resume, which isn't offered until that's fixed (#734).
    job["letter_blocks"] = job["status"] == "needs_fix" and bool(drafts.letter_errors(job["check_result"]))
    # What fixes a blocked draft now, which its main button names (#533), and which findings a line offered to confirm
    # would clear, which the verdict then points to rather than saying twice (#532).
    job["blocked_fix"] = drafts.panel_fix(job)
    job["rewrite_fix"] = drafts.rewrite_fix(job) if job["status"] == "needs_fix" else None
    job["confirm_covers"] = drafts.covered_by(job)
    # The verdict by line, each said once with every reason after it (#625), and which rewrites would lose your edit (#624).
    job["blocked_box"] = drafts.blocked_box(job)
    # Why a ready draft can't be judged now, for a panel that says so in place of Ready to send, as To do does (#767).
    job["unread_source"] = next(iter(store.unread_sources(cfg).values()), "") if job["status"] == "ready" else ""
    job["rewrites_your_edit"] = drafts.rewrites_your_edit(conn, job)
    # The application's own questions and the answers that passed the assay, read-only once sent.
    job["answers"] = answers.panel(job, cfg)
    job["answers_run"] = answers.states(conn).get(job_id)
    job["can_answer"] = answers.refusal(conn, job) is None
    # The note the application is due, with the facts Claude picked for a first one (#229).
    job["note"] = outreach.panel(conn, get_job(conn, job_id), cfg)
    job["note_run"] = outreach.states(conn).get(job_id)
    # Offered on any job you've heard back from. Without a resume to write from it's greyed, saying why.
    job["can_prep"] = prep.preppable(job["status"], bool(job["rounds"]))
    job["prep_blocked"] = prep.no_resume(job) if job["can_prep"] else ""
    # Each with what it was in words, for the panel's timeline, and an email's text while it's kept, since a status or
    # Dismiss takes it off everywhere else.
    texts = dict(conn.execute("SELECT detail, excerpt FROM reply_mail WHERE detail IN (SELECT detail FROM events WHERE job_id = ? AND kind = ?)",
                              (job_id, store.REPLY_DETECTED)).fetchall())
    job["events"] = [{**dict(r), "label": words.event_name(r["kind"])} for r in conn.execute(
        f"SELECT id, ts, kind, detail, {store.SETTLES_NOTHING} AS settles_nothing FROM events WHERE job_id = ? AND kind != ? "
        "ORDER BY ts DESC, id DESC", (job_id, SEEN)
    )]
    # What became of each email is store's to say, not the page's to work out: a reply logged from one is dated when it
    # was sent (#909), so by their times it comes before the line of the email it answered.
    became = store.mail_by_job(conn).get(job_id, {})
    twice = recorded_twice.asides(conn, job_id)
    for event in job["events"]:
        if event["kind"] == store.RECORDED_TWICE:
            event["opens"] = twice.get(event["id"])
        if event["kind"] == store.REPLY_DETECTED:
            event["mail_text"] = texts.get(event["detail"]) or ""
            event["settled"] = became.get(event["detail"], store.WAITING) > store.WAITING
        event["settled_mail"] = event.pop("id") in became.values()
    job["mail_read"] = store.settled_mail(conn).get(job_id, []) if job["status"] in interviews.AFTER_REPLY else []
    job["notes_md"], job["notes_unread"] = "", ""
    job["prep_file"] = ""
    # The brief itself, for Documents to show beside the button that writes it, and when it was written (#544).
    job["prep_md"] = ""
    job["prep_written"] = None
    job["fill_sheet"] = ""
    job["can_fill"] = False
    if job["app_folder"]:
        folder = ROOT / job["app_folder"]
        path = folder / "notes.md"
        if path.exists():
            try:
                job["notes_md"] = store.source_text(path)
            except store.UnreadableFile as err:
                # Shown as far as they read, and marked. Nothing is written over them from this (refresh._run_kept, #811).
                job["notes_unread"] = str(err)
                try:
                    job["notes_md"] = path.read_text(encoding="utf-8", errors="replace").replace("\0", "")
                except OSError:
                    pass
        if (kept := keepdraft.standing(get_job(conn, job_id)).get("notes.md")) is not None:
            job["notes_md"], job["notes_unread"] = kept.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\0", ""), ""
        if (folder / prep.BRIEF).exists():
            job["prep_file"] = f"{job['app_folder']}/{prep.BRIEF}"
            job["prep_md"] = (folder / prep.BRIEF).read_text(encoding="utf-8", errors="replace")
            job["prep_written"] = prep.written(conn, job_id, folder / prep.BRIEF)
        # One with lines the draft no longer has isn't offered: it would put them on the employer's form. A sent job's stays,
        # as part of its record.
        if (folder / fill.SHEET).exists() if job["frozen"] else fill.up_to_date(folder, job["company"], job["title"]):
            job["fill_sheet"] = f"{job['app_folder']}/{fill.SHEET}"
        # The sheet is for filling the form, so a sent job doesn't get a new one.
        job["can_fill"] = (folder / "resume.md").exists() and (ROOT / fill.PASTE_SHEET).exists() and not job["frozen"] and not IS_EXAMPLE
    row = get_job(conn, job_id)
    job["sent_drift"] = store.sent_drift(row) if job["frozen"] else None
    job["autofill"] = workday.states(conn).get(job_id)
    job["autofill_refusal"] = workday.refusal(conn, row, cfg)
    job["can_autofill"] = job["autofill_refusal"] is None or (job["autofill"] or {}).get("state") == "running"
    job["autofill_log"] = f"{job['app_folder']}/{workday.LOG}" if job["app_folder"] and (ROOT / job["app_folder"] / workday.LOG).exists() else ""
    # What the web says about the employer, shared by every job there, and where to read reviews yourself.
    job["culture"] = culture.status(row["company"]) if culture.company_key(row["company"]) else None
    job["culture_links"] = culture.links(row["company"])
    # For a job that asks you to move: its pay after taxes and prices there, against yours now where you live.
    # By the place as it was found: one that says Outside your area since isn't one you've asked to move for.
    placed = {**job, "location_kind": row["location_kind"]}
    job["relocation"] = relocate.for_job(placed, cfg)
    job["pay_home"] = relocate.pay_at_home(placed, relocate.home(cfg)) if prices.here() else None
    return job


def _reopen_target(conn, job, cfg: dict[str, Any]) -> str:
    """Where a reopened job goes back to. Ready only if the assay's last verdict was a pass and nothing has changed since:
    having once been ready says nothing about the draft on disk now. An offer you took goes back to being an offer, and
    so does one that was still an offer when it closed, declined or withdrawn (#908)."""
    if job["status"] == offers.ACCEPTED or next((kind for kind in tracking.decisions(conn, job["id"]) if kind in ACTIVE), "") == "offer":
        return "offer"
    if job["applied_at"]:
        return "applied"
    if not job["app_folder"]:
        return "shortlisted"
    if not job["check_result"]:
        return "shortlisted"
    return "needs_fix" if checks.not_covered(ROOT / job["app_folder"], cfg, job["check_result"], job) else "ready"


# The buttons that move a job, whose change Undo can take back for a few minutes after (tracking.py).
UNDOABLE = ("status", "heard_back", "accept", "tailor_next", "reopen", "unpass", "applied_without_draft", "back_a_stage", "posting_gone")


def _next_pick(conn, job_id: int = 0) -> int:
    """The priority a job gets when you pick it: over every earlier pick's, so the latest goes first (#741). Those from
    before picks had an order are all 1. Zero is no pick. One that's first already keeps its number, so a second press
    changes nothing and leaves the first its Undo."""
    most = int(conn.execute("SELECT COALESCE(MAX(priority), 0) FROM jobs").fetchone()[0])
    first = [row[0] for row in conn.execute("SELECT id FROM jobs WHERE priority = ?", (most,))] if most else []
    return most if first == [job_id] else most + 1


def apply_action(conn, job_id: int, body: dict[str, Any], cfg: dict[str, Any], pick: int | None = None) -> dict[str, Any]:
    """Do what a button asks, and answer what the page needs to know of it: for an edit to a draft, its documents'
    digests as the save left them, so what's typed after it goes over that and nothing written since. `pick` is the
    priority of jobs picked together, which are in their own order among themselves."""
    action = body.get("action")
    if not isinstance(action, str):
        raise ValueError(f"Unknown action {action!r}")
    if action == "status" and body.get("status") == "applied":
        return {"move": _record_sent(conn, job_id, body, cfg)}
    elif action in UNDOABLE:
        if "stage" in body:
            # The write lock, held to the commit, so nothing moves the job between this look at it and the change.
            conn.commit()
            conn.execute("BEGIN IMMEDIATE")
        was = get_job(conn, job_id)
        before = tracking.before_change(conn, job_id)
        _apply_action(conn, job_id, body, cfg, pick)
        _not_from_behind(was, get_job(conn, job_id)["status"], body)
        return {"move": tracking.keep_undo(conn, job_id, before)}
    elif action == "edit_draft":
        return {"draft_hash": drafts.save(conn, cfg, job_id, body)["draft_hash"]}
    answer = _apply_action(conn, job_id, body, cfg) or {}
    if action == "add_round" and tracking.undo_takes_round(get_job(conn, job_id)):
        # The round asked for after Interview goes with that move's Undo.
        answer["move"] = tracking.last_move(get_job(conn, job_id))
    return answer


def _not_from_behind(job, to: str, body: dict[str, Any]) -> None:
    """Refuse a move `to` a status by a press on a page that showed the job at another stage than it's at, when it would
    lose where the job is now: back a stage, or anywhere else once it has closed, such as from rejected to ghosted or out
    of an offer you took. `stage` is the one the page showed. A move on loses nothing, and a request with no `stage`,
    from a script or Undo, is done as asked."""
    stage = body.get("stage", job["status"])
    if stage not in store.STATUSES:
        raise ValueError("The stage as the page showed it should be one a job can be at.")
    was = job["status"]
    # Got a reply on a job that's further on logs nothing, so it isn't said to have.
    if was != stage and body.get("action") == "heard_back" and body.get("kind") == "reply" and was in ("interviewing", "offer"):
        to = HEARD_BACK["reply"]
    if was in (stage, to):
        return
    back = was in ACTIVE and to in ACTIVE and ACTIVE.index(to) < ACTIVE.index(was)
    if back or was not in ACTIVE:
        name = words.status_name(was)
        raise settings.Conflict(f"{job['company']} is {f'at {name}' if was in ACTIVE else name.lower()} now, and this page was older. "
                                "Nothing was changed.")


def _numbers(value: Any) -> bool:
    """Whether a request's value is a list of ids, with at least one."""
    return isinstance(value, list) and bool(value) and all(type(each) is int for each in value)


def _record_sent(conn, job_id: int, body: dict[str, Any], cfg: dict[str, Any]) -> int | None:
    """I applied: keep the documents as what was sent, only while nothing is writing them and, when the page says which
    draft and verdict it showed, only if they're still those (#645, #667). Nothing can start on the draft until it's
    recorded."""
    drafthold.free(conn, lambda: refresh.unsettled(conn, get_job(conn, job_id)))
    try:
        job = get_job(conn, job_id)
        _not_from_behind(job, "applied", body)
        if not job["applied_at"] and job["app_folder"]:
            _as_seen(job_dict(job), body, cfg)
            answers.record_as_shown(job, body.get("keep"))
        before = tracking.before_change(conn, job_id)
        _apply_action(conn, job_id, body, cfg)
        move = tracking.keep_undo(conn, job_id, before)
    except BaseException:
        conn.rollback()
        raise
    conn.commit()
    return move


def _as_seen(job: dict[str, Any], body: dict[str, Any], cfg: dict[str, Any]) -> None:
    """Refuse a draft that isn't as the page showed it. `verdict` is what its check said there, as _verdict_key() has it.
    `seen` is what that draft's pass covered, each file's hash under "checked", and what the page said had changed after
    it, under "changed", which the question named. A request with neither, from a script, is recorded as it is."""
    if "verdict" in body:
        verdict = body["verdict"]
        if not isinstance(verdict, str):
            raise ValueError("The verdict as the page showed it should be text.")
        result = job["check_result"]
        if verdict != _verdict_key(result, drafts.confirmed_in(job, cfg)):
            raise settings.Conflict(
                "The assay blocked this draft after this page showed it. Nothing was recorded." if result and not result.get("ok")
                else "This draft was checked again after this page showed it, and the check says something else now. "
                     "Nothing was recorded. Look it over, then press I applied again.")
    if "seen" not in body:
        return
    seen = body["seen"]
    checked, changed = (seen.get("checked"), seen.get("changed")) if isinstance(seen, dict) else (None, None)
    if (not isinstance(checked, dict) or not all(value is None or isinstance(value, str) for value in checked.values())
            or not isinstance(changed, list) or not all(isinstance(name, str) for name in changed)):
        raise ValueError("The draft as the page showed it should be the files its pass covered and those that changed since.")
    # The files against the draft shown, and what its pass was judged by, such as the fact bank, against the pass.
    now = dict.fromkeys([*checks.changed_since(ROOT / job["app_folder"], checked), *_changed_since_check(job, cfg)])
    moved = [name for name in now if name not in changed]
    if moved:
        raise settings.Conflict(f"{' and '.join(moved)} changed after this page showed you the draft, so nothing was "
                                "recorded. Look the draft over, then press I applied again.")


def _apply_action(conn, job_id: int, body: dict[str, Any], cfg: dict[str, Any], pick: int | None = None) -> dict[str, Any] | None:
    action = body.get("action")
    note = _text(body, "note", "The note", MAX_NOTE)
    follow_up = cfg["run"]["follow_up_days"]
    job = get_job(conn, job_id)
    if action not in ("acknowledge_changes", "keep_sent"):  # A second record still keeps its own sent copy.
        store.not_joined(conn, job)

    if action == "status":
        if body.get("status") not in USER_STATUSES:
            raise ValueError("That status can't be set from the dashboard. A draft becomes ready only by passing the assay.")
        sent = tracking.sent_not_passed(job) if body["status"] == "passed" else None
        if sent:
            raise ValueError(f"This one {sent} Withdraw takes it out of the running.")
        # One already there is left alone, as `pyrite status` leaves it, so a stale second tab doesn't log it again.
        if job["status"] != body["status"]:
            on = tracking.day_sent(job, _text(body, "date", "The day you applied", 40), body.get("anyway")) if body["status"] == "applied" else None
            set_status(conn, job_id, body["status"], note, follow_up, keep=body.get("keep"), on=on)
    elif action == "keep_sent":
        # sent/ isn't what was recorded: put back what was, or with `keep`, record what's there as what you sent.
        if not job["applied_at"]:
            raise ValueError("This job hasn't been applied to, so there's nothing sent to keep.")
        store.freeze_sent(conn, job_id, keep=body.get("keep"))
    elif action == "heard_back":
        kind = body.get("kind")
        if not isinstance(kind, str) or kind not in HEARD_BACK:
            raise ValueError("Unknown kind of reply.")
        # Hearing back is about an application, and the reply rate counts it against one.
        if not job["applied_at"]:
            raise ValueError("This one hasn't been sent, so there's no reply to log. Mark it applied first if you did apply.")
        if job["status"] == offers.ACCEPTED:
            raise ValueError("You took this offer, and logging a reply would undo that. Dismiss the mail, or press Reopen first if the offer fell through.")
        encouraged = body.get("encouraged", False)
        if not isinstance(encouraged, bool) or (encouraged and kind != "rejected"):
            raise ValueError("Only a rejection can come with encouragement to apply again.")
        # The message the button was on, if it was on one.
        if not isinstance(body.get("reply", ""), str):
            raise ValueError("The mail it was logged for should be its line, as the page showed it.")
        sent = store.reply_sent(conn, job, kind == "rejected", body.get("reply", ""))
        if kind == "reply" and job["status"] in ("responded", "interviewing", "offer"):
            # It's heard back already, so the stage stands, and a reply logged there settles the mail that says it.
            if store.open_replies(conn).get(job_id):
                log_event(conn, job_id, "responded", note)
                conn.execute("UPDATE events SET ts = COALESCE(?, ts) WHERE id = last_insert_rowid()", (sent,))
        elif job["status"] != HEARD_BACK[kind]:
            set_status(conn, job_id, HEARD_BACK[kind], note, follow_up, at=sent)
        if encouraged:
            # Tied to the rejection, whichever tab logged it, so Undo takes both.
            said_no = conn.execute("SELECT MAX(id) FROM events WHERE job_id = ? AND kind = 'rejected'", (job_id,)).fetchone()[0]
            companies.encourage(conn, job_id, note, said_no)
    elif action == "accept":
        offers.accept(conn, job_id, note, follow_up)
    elif action == "offer_terms":
        if "was" in body:
            if body["was"] is not None and not isinstance(body["was"], dict):
                raise ValueError("The terms as the page loaded them should be a set of fields, or none.")
            wanted = offers.clean(body.get("terms"), pay.settings(cfg)["currency"])
            _unchanged(conn, job_id, lambda row: offers.read(row) in (body["was"], wanted, _terms_as_kept(body["was"], cfg)),
                       "This offer's terms changed after you opened them")
        offers.save(conn, job_id, body.get("terms"), cfg)
    elif action == "wrap_up":
        offers.wrap_up(conn, job_id, body.get("which"), follow_up)
    elif action in ("add_round", "update_round", "delete_round", "undo_round", "add_person", "delete_person"):
        fields = body.get("fields") or {}
        if not isinstance(fields, dict):
            raise ValueError("Say what to record.")
        raw = body.get("id")
        if action not in ("add_round", "add_person") and (not isinstance(raw, int) or isinstance(raw, bool)):
            raise ValueError("Say which one.")
        which = int(raw or 0)
        if action == "add_round" or action == "update_round" and "at" in fields:
            interviews.check_year(conn, job_id, fields.get("at"), which)
        if action == "add_round":
            tracking.add_round(conn, job_id, fields)
        elif action == "update_round":
            if "was" in body and "notes" in fields:
                if not isinstance(body["was"], str):
                    raise ValueError("The notes as the page loaded them should be text.")
                typed = fields["notes"].strip() if isinstance(fields["notes"], str) else fields["notes"]

                def round_notes(_row: sqlite3.Row) -> bool:
                    found = conn.execute("SELECT notes FROM rounds WHERE id = ? AND job_id = ?", (which, job_id)).fetchone()
                    # A round gone since is for update_round to say.
                    return found is None or (found[0] or "") in (body["was"], body["was"].strip(), typed)
                _unchanged(conn, job_id, round_notes, "The notes on this round changed after you opened them")
            interviews.update_round(conn, job_id, which, fields)
        elif action == "delete_round":
            interviews.delete_round(conn, job_id, which)
        elif action == "undo_round":
            interviews.undo_round(conn, job_id, which)
        elif action == "add_person":
            interviews.add_person(conn, job_id, fields)
        else:
            interviews.delete_person(conn, job_id, which)
    elif action == "undo":
        # A page names the move its press made. None by name is of a press that made none, so the last is another window's. An
        # older page and a script name nothing at all, and take back the last.
        move = body.get("move")
        if "move" in body and move is None:
            raise ValueError("That press changed nothing, so there's nothing of it to undo.")
        if move is not None and (not isinstance(move, int) or isinstance(move, bool)):
            raise ValueError("Say which move to take back.")
        tracking.undo(conn, job_id, move)
    elif action == "back_a_stage":
        tracking.back_a_stage(conn, job_id, follow_up)
    elif action == "edit":
        fields = body.get("fields")
        if not isinstance(fields, dict):
            raise ValueError("Say what to change.")
        if "was" in body:
            was = body["was"]
            if not isinstance(was, dict) or not all(key in (*tracking.EDITABLE, tracking.APPLIED_ON) and isinstance(value, str) for key, value in was.items()):
                raise ValueError("What the page loaded should be each field's text.")
            _unchanged(conn, job_id, lambda row: all(_as_shown(row, key) in (value, _edited(key, value), _edited(key, fields.get(key, value)))
                                                     for key, value in was.items()),
                       "This job changed after you opened Edit")
        had = tracking.last_move(get_job(conn, job_id))
        tracking.edit(conn, job_id, fields, cfg, body.get("anyway"))
        if tracking.APPLIED_ON in fields:
            # A day put right has an Undo of its own, unless it was that day already.
            move = tracking.last_move(get_job(conn, job_id))
            return {"move": None if move == had else move}
    elif action == "remove":
        tracking.remove(conn, job_id)
    elif action == "applied_without_draft":
        tracking.record_applied(conn, job_id, _text(body, "date", "The day", 40), note, follow_up)
    elif action == "dismiss_reply":
        # The message the page showed, so mail that came since is still there to read. A page from before #861 names none.
        if "reply" in body and not isinstance(body["reply"], str):
            raise ValueError("The mail to dismiss should be its line, as the page showed it.")
        if "jobs" in body and not (_numbers(body["jobs"]) and job_id in body["jobs"]):
            raise ValueError("The jobs to dismiss it on should be the ones the page named, this one among them.")
        return {"dismissed": store.dismiss_reply(conn, job_id, body.get("reply"), body.get("jobs"))}
    elif action == "undo_dismiss":
        if not _numbers(body.get("events")):
            raise ValueError("Say what to undo.")
        store.undo_dismissal(conn, body["events"])
    elif action == "acknowledge_changes":
        store.acknowledge_sent_changes(conn, job_id)
    elif action == "reached_out":
        store.log_outreach(conn, job_id, _text(body, "date", "The day", 40), _text(body, "to", "Who you reached", 120), note, follow_up)
    elif action == "tailor_next":
        if no_posting(job) == "text":
            raise ValueError(NO_TEXT_SAID)  # Nothing to tailor to, so a run would write a draft you can't send.
        if job["applied_at"]:
            raise ValueError(f"This one was sent on {store.day_applied(job)}, so it can't be tailored again. A second application is a new job.")
        conn.execute("UPDATE jobs SET priority = ? WHERE id = ?", (pick or _next_pick(conn, job_id), job_id))
        # Also the marker that gives a draft the daily run gave up on a fresh set of tries.
        log_event(conn, job_id, TAILOR_REQUESTED, "You asked for this one next")
        if job["status"] in ("new", "passed", "closed"):
            set_status(conn, job_id, "shortlisted", "You asked for this one next", follow_up)
    elif action == "recheck":
        if IS_EXAMPLE:
            raise ValueError("The demo doesn't rebuild documents.")
        if job["status"] not in RECHECKABLE or not job["app_folder"]:
            raise ValueError("Only a draft you haven't sent can be checked again.")
        with drafthold.holding(conn, job_id, drafthold.CHECK, lambda:
                               "This resume is being refreshed, and that run checks it when it's done." if refresh.rewriting(conn, job_id)
                               else refresh.run_writing(conn, job_id, "Check it again")):
            # One the page runs by itself, once a blocked line is in the fact bank, is no try at the draft (#662).
            finish_job(conn, cfg, job_id, count_try=not body.get("by_itself"))
    elif action == "fill_sheet":
        if IS_EXAMPLE:
            raise ValueError("The demo doesn't write fill sheets.")
        if job["applied_at"]:
            raise ValueError("This job was sent, so its folder is a record. A second application is a new job.")
        if not job["app_folder"]:
            raise ValueError("No application folder yet, so there's no tailored resume to merge.")
        try:
            report = fill.make_sheet(ROOT / job["app_folder"], job["company"], job["title"], job["url"],
                                     source=fill.posting_source(job["source_key"], job["url"]),
                                     unchecked=checks.not_covered(ROOT / job["app_folder"], cfg, job["check_result"], job))
        except FileNotFoundError as err:
            raise ValueError(str(err)) from err
        log_event(conn, job_id, "fill_sheet", fill.summary(report))
    elif action == "autofill":
        workday.start(conn, job_id, cfg)
    elif action == "answers":
        answers.start(conn, job_id, body.get("questions") or "")
    elif action in REFRESH_ACTIONS:
        refresh.start(conn, job_id, REFRESH_ACTIONS[action], body.get("ask"))
    elif action == "note_facts":
        outreach.start(conn, job_id)
    elif action == "interview_prep":
        prep.start(conn, job_id)
    elif action == "reopen":
        set_status(conn, job_id, _reopen_target(conn, job, cfg), store.REOPENED, follow_up)
    elif action == "unpass":
        before = _status_before_pass(conn, job_id) if job["status"] == "passed" else None
        if before is None:
            raise ValueError("Only a job you passed on before sending it can be put back. Use Reopen instead.")
        set_status(conn, job_id, before, "Pass undone", follow_up)
        discover.score_returned(conn, job_id, cfg)
    elif action == "posting_gone":
        tracking.posting_gone(conn, job_id, note)
    elif action == "gap_seen":
        log_event(conn, job_id, gaps.SEEN, "You kept this draft as it is after answering a gap it lists.")
    elif action == "seen":
        if not conn.execute("SELECT 1 FROM events WHERE job_id = ? AND kind = ?", (job_id, SEEN)).fetchone():
            log_event(conn, job_id, SEEN)
    elif action == "note":
        notes = _text(body, "notes", "Your notes", MAX_NOTES)
        if "was" in body:
            if not isinstance(body["was"], str):
                raise ValueError("Your notes as the page loaded them should be text.")
            _unchanged(conn, job_id, lambda row: (row["notes"] or "") in (body["was"], body["was"].strip(), notes), "Your notes changed after you opened them")
        conn.execute("UPDATE jobs SET notes = ? WHERE id = ?", (notes, job_id))
    elif action == "next_action":
        text = _text(body, "text", "The next step", MAX_NEXT_STEP)
        when = _text(body, "date", "The date", 40) or None
        if when:
            try:
                # The pattern first, since fromisoformat also takes forms such as 20260102 that the page never sends.
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", when):
                    raise ValueError
                date.fromisoformat(when)
            except ValueError:
                raise ValueError(f"{when} isn't a date. Give it as YYYY-MM-DD.") from None
        if "was" in body:
            was = body["was"]
            if not isinstance(was, dict) or set(was) != {"text", "date"} or not all(isinstance(v, str) for v in was.values()):
                raise ValueError("The next step as the page loaded it should be its text and date.")
            # Compared as the page has them: trimmed text, and an empty date for none.
            _unchanged(conn, job_id, lambda row: ((row["next_action"] or "").strip(), row["next_action_date"] or "")
                       in ((was["text"].strip(), was["date"]), (text, when or "")),
                       "The next step changed after you opened it")
        conn.execute("UPDATE jobs SET next_action = ?, next_action_date = ? WHERE id = ?", (text, when, job_id))
        log_event(conn, job_id, "next_action", f"{text} {when or ''}".strip())
        if not text and not when:
            offers.step_again(conn, job_id)
    else:
        raise ValueError(f"Unknown action {action!r}")
    return None


def _unchanged(conn, job_id: int, still: Callable[[sqlite3.Row], bool], what: str) -> None:
    """Refuse a save made from what the page loaded, sent as `was`, once `still` says the job no longer has it, unless
    the save would leave it as it is anyway: another tab or window saved since, and this would silently replace that.
    `was` may be what the page itself just saved, as it was typed, so it's also compared as that is stored.
    A request without `was`, from a page loaded before the check came in or from a script, is saved as before. The
    write lock is taken first and held to the commit, so no other save can come between this look and the write."""
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    if not still(get_job(conn, job_id)):
        raise settings.Conflict(f"{what}, probably in another tab or window, so nothing was saved over that. What you "
                                "typed is still in the box: copy it, reload the page to see what's there now, and add "
                                "yours to it.")


def _terms_as_kept(was: Any, cfg: dict[str, Any]) -> dict[str, Any] | None:
    """An offer's terms as saving them stores them, or as they are when that would be refused."""
    try:
        return offers.clean(was, pay.settings(cfg)["currency"]) if was else was
    except ValueError:
        return was


def _as_shown(row: sqlite3.Row, key: str) -> str:
    """A field Edit offers as the page has it: the link as `_enrich` makes it safe, the day applied as a day here, the
    rest as stored."""
    if key == tracking.APPLIED_ON:
        return store.day_applied(row).isoformat() if row["applied_at"] else ""
    return (safe_url(row[key]) if key == "url" else row[key]) or ""


def _edited(key: str, raw: Any) -> str:
    """A field as Edit would store it, or "" when that would be refused, which `tracking.edit` then says."""
    if key == tracking.APPLIED_ON:
        return raw if isinstance(raw, str) else ""
    try:
        return tracking._clean(key, raw) or ""
    except ValueError:
        return ""


def bulk_action(conn, body: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    """Pass, Tailor or Undo on many jobs at once: those ticked on Prospects (`ids`), or for Pass, every prospect and
    unready draft from one employer (`company`). Each is done as its own button would do it, so Undo takes back each
    one. A job the action doesn't fit is skipped and said why, and the rest go ahead."""
    action, ids, company = body.get("action"), body.get("ids"), body.get("company")
    if action not in ("pass", "tailor", "undo"):
        raise ValueError(f"Unknown action {action!r}")
    if isinstance(company, str) and company.strip() and action == "pass":
        ids = tracking.employer_jobs(conn, company)
    elif not isinstance(ids, list) or not ids or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
        raise ValueError("Tick the jobs to do this to first.")
    if len(ids) > tracking.MOST_AT_ONCE:
        raise ValueError(f"That's more than {tracking.MOST_AT_ONCE} at once. Narrow the list with its filters first.")
    note = _text(body, "note", "The note", MAX_NOTE)
    done, skipped = [], []
    pick = _next_pick(conn) if action == "tailor" else None
    for job_id in dict.fromkeys(ids):
        try:
            job = store.get_job(conn, job_id)
        except store.JobNotFound:
            skipped.append({"id": job_id, "why": "it isn't tracked any more"})
            continue
        why = tracking.why_not(job, action) if action != "undo" else None
        if not why and action == "tailor" and no_posting(job) == "text":
            why = "it has no text to tailor to"
        if why:
            skipped.append({"id": job_id, "why": why})
            continue
        try:
            if action == "pass":
                apply_action(conn, job_id, {"action": "status", "status": "passed", "note": note}, cfg)
            elif action == "tailor":
                apply_action(conn, job_id, {"action": "tailor_next", "note": note}, cfg, pick)
            else:
                tracking.undo(conn, job_id)
        except ValueError as err:
            skipped.append({"id": job_id, "why": str(err)})
            continue
        done.append(job_id)
    return {"done": done, "skipped": skipped}


def allowed_hosts(cfg: dict[str, Any]) -> set[str]:
    """The extra names under [dashboard] allowed_hosts, in lower case. Only a list of names counts: a single string
    would let any piece of it match, so it allows nothing, and `pyrite doctor` says so."""
    dashboard = cfg.get("dashboard", {})
    names = dashboard.get("allowed_hosts", []) if isinstance(dashboard, dict) else []
    if not isinstance(names, list):
        return set()
    return {name.strip().lower() for name in names if isinstance(name, str) and name.strip()}


def resolve_file(rel: str) -> Path | None:
    """Only finished application documents can be served, never the database or anything else.

    Both sides are resolved before they're compared, since one folder can be written more than one way,
    such as a Windows short name or a path with ".." in it.
    """
    root = ROOT.resolve()
    target = (root / rel).resolve()
    allowed = any(target.is_relative_to(root / folder) for folder in SERVABLE_ROOTS)
    if allowed and target.is_file() and target.suffix in MIME:
        return target
    return None


def _saved_as(target: Path) -> str:
    """What a browser saves this file as: a document as pipeline.download_name() has it, and its own name when the
    database can't say, since the file can be read all the same."""
    if target.suffix not in (".docx", ".pdf", ".txt"):
        return target.name
    try:
        with closing(connect()) as conn:
            return download_name(conn, target)
    except sqlite3.Error:
        return target.name


def _kept(err: BaseException) -> str:
    """Keep what went wrong, in full in the window the dashboard runs in if it has one, and in the log, which holds nothing
    private. Returns where to look, as a sentence."""
    traceback.print_exc()
    log = errorlog.note(err, "The dashboard")
    return f"The details are in {log}." if log else "The details are in the window the dashboard is running in."


class Handler(BaseHTTPRequestHandler):
    server_version = "Pyrite"
    sys_version = ""
    # Whether /api/ and /files/ answer only a browser holding the key (see dashkey). The test suite turns it off for its
    # own servers, and tests it on a server of its own.
    require_key = True
    # Seconds a connection may sit between bytes. Past this a client that stalls mid-request is dropped, rather than
    # holding one of the server's threads for good.
    timeout = 30

    def log_message(self, *args):
        pass

    def _host_ok(self) -> bool:
        # Refusing unknown Host headers stops DNS rebinding from reading this data. A request with no Host at all
        # names nothing this server answers to, so it's refused too.
        host = re.sub(r":\d+$", "", self.headers.get("Host", "")).strip().lower()
        if not host:
            return False
        try:
            extra = allowed_hosts(load_config())
        except (OSError, tomllib.TOMLDecodeError, store.ConfigError):
            extra = set()  # Localhost still gets through, so the page can say what's wrong with the file.
        return host in ALLOWED_HOSTS or host in extra

    def _key_ok(self) -> bool:
        if not self.require_key:
            return True
        cookies = http.cookies.SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
        except http.cookies.CookieError:
            return False
        morsel = cookies.get(dashkey.COOKIE)
        return dashkey.matches(morsel.value if morsel else None)

    def _key_needed(self) -> None:
        # The demo is started from a terminal, which printed its own keyed link: `pyrite open` is for a workspace.
        demo = " Started with `pyrite demo`? Open the link it printed, which carries the key." if IS_EXAMPLE else ""
        self._json({"error": "This browser doesn't have Pyrite's key yet, so nothing can be shown or changed. Open Pyrite "
                             "from its launcher, or run `pyrite open`. On another device, open the link `pyrite key` prints."
                             + demo, "key_needed": True, "demo": IS_EXAMPLE}, 401)

    def _take_key(self) -> bool:
        """The launcher's link, /?key=…: keep the key in a cookie the page's scripts can't read, and send the browser on
        to the page without it in the address. A wrong key sets nothing, and the page says how to get the right one."""
        given = parse_qs(urlparse(self.path).query).get("key", [""])[0]
        if not dashkey.matches(given):
            return False
        cookie = f"{dashkey.COOKIE}={given}; Path=/; Max-Age={KEY_COOKIE_SECONDS}; HttpOnly; SameSite=Strict"
        self._send(303, b"", "text/plain; charset=utf-8", {"Location": "/", "Set-Cookie": cookie})
        return True

    def _site_ok(self) -> bool:
        """Whether the browser says this request came from this page, a typed address or a bookmark. Another website,
        even one on this computer at another port, gets 'cross-site' or 'same-site', and is refused: an <img> pointing
        here would otherwise start work or fetch a document. A client that sends no such header isn't a browser."""
        return self.headers.get("Sec-Fetch-Site", "same-origin") in ("same-origin", "none")

    def _guarded(self, handle) -> None:
        """Answer every request, even a failed one. A dropped connection tells the page nothing."""
        try:
            handle()
        except tomllib.TOMLDecodeError as err:
            self._json({"error": f"profile/search.toml can't be read, so nothing loaded. Fix it and reload: {err}"}, 500)
        except store.UnreadableFile as err:
            # Not search.toml's own trouble: only what reads this file stops, and To do and Profile say what to do (#767).
            self._json({"error": f"{err} Then reload: this needs it, and most of the dashboard doesn't."}, 500)
        except store.ConfigError as err:
            self._json({"error": f"{err} Nothing loads until it's fixed, so reload once it is."}, 500)
        except sqlite3.OperationalError as err:
            if "locked" in str(err) or "busy" in str(err):
                self._json({"error": "The database is busy, probably with a sweep. Try again in a moment."}, 503)
            else:
                # The details are kept, as below, and not answered: an error's text can quote the query that failed.
                self._json({"error": f"The database couldn't do that. {_kept(err)}"}, 500)
        except store.Unusable as err:
            # Its words say what to do. `newer` has the page look for the restart they ask for (#246).
            # `put_back` has it open where a copy is put back, when that's the way out (#797).
            self._json({"error": str(err), "newer": isinstance(err, store.Newer), "put_back": err.put_back}, 500)
        except ConnectionError:
            pass  # The browser went away mid-answer.
        except Exception as err:
            if store.damaged(err):  # Its header was whole, so it opened.
                return self._json({"error": store.damaged_said(err), "put_back": True}, 500)
            # The details go to the log, not to whatever sent the request.
            self._json({"error": f"Something went wrong on the server, so that didn't work. {_kept(err)}"}, 500)

    def _send(self, status: int, body: bytes, content_type: str, extra: dict[str, Any] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP)
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, status: int = 200) -> None:
        if (status >= 400 and str(data.get("error") or "").startswith(whyfailed.SIGNED_OUT)
                and signin.mends(claude_code.login_seen())):
            # A button Claude had to be signed in for. The page has a button for that, where a terminal has a command.
            data = {**data, "error": "Claude is signed out. Sign in to Claude, then try again.", "signed_out": True}
        self._send(status, json.dumps(data, default=str).encode(), "application/json")

    def do_GET(self):
        self._guarded(self._get)

    def do_POST(self):
        with STATE.changing():
            self._guarded(self._post)

    def _get(self):
        if not self._host_ok():
            return self._json({"error": "bad host"}, 403)
        path = urlparse(self.path).path
        if path.startswith(("/api/", "/files/")) and not self._site_ok():
            return self._json({"error": "bad site"}, 403)
        if path == "/" and "key=" in urlparse(self.path).query and self._take_key():
            return None
        if path.startswith(("/api/", "/files/")) and not self._key_ok():
            return self._key_needed()
        try:
            if path in STATIC_FILES:
                return self._send(200, page() if path == "/" else STATIC_READ[path], STATIC_FILES[path][1])
            if path == "/api/state":
                # Which dashboard answered, and the code it started on, so a page can tell when it restarted under it.
                return self._json({**STATE.get(), "server": SERVER_ID, "code": update.started()})
            if path == "/api/settings":
                return self._json(_settings_page())
            if path == "/api/settings/schedule":
                return self._json(_schedule_page(schedule.view()))
            if path == "/api/settings/local-taxes":
                return self._json(options.local_taxes_view())
            if path == "/api/settings/status":
                fresh = parse_qs(urlparse(self.path).query).get("fresh") == ["1"]
                return self._json(options.status(load_config(), fresh))
            if path == "/api/facts":
                return self._json(facts.view())
            if path == "/api/profile":
                return self._json(_profile_page())
            if path == "/api/profile/tools":
                fresh = parse_qs(urlparse(self.path).query).get("fresh") == ["1"]
                return self._json({"tools": doctor.tool_checks(load_config(), options.claude_status(fresh))})
            if path == "/api/profile/workspace":
                return self._json(_workspace_page())
            if path == "/api/profile/rescore":
                return self._json(_rescore_state())
            if path == "/api/profile/tidy":
                return self._json(_tidy_page())
            if path == "/api/profile/kept":
                query = parse_qs(urlparse(self.path).query)
                try:
                    return self._json(profile.compare(query.get("key", [""])[0], query.get("stamp", [""])[0]))
                except ValueError as err:
                    return self._json({"error": str(err)}, 404)
            if path == "/api/update":
                return self._json(update_state(load_config(), fresh="fresh=1" in urlparse(self.path).query.split("&")))
            if path == "/api/help":
                return self._json(guide.view())
            match = re.fullmatch(r"/api/help/([^/]+)", path)
            if match:
                return self._json(guide.page(match.group(1)))
            if path == "/api/alive":
                # Which workspace this has open, for `pyrite open` to compare with its own (#823), and what's going there.
                said: dict[str, Any] = {"server": SERVER_ID, "workspace": dashkey.mark(store.ROOT)}
                if parse_qs(urlparse(self.path).query).get("going") == ["1"]:
                    try:
                        said["going"] = _going() or ("An update is going there" if update.going() else None)
                    except ValueError as err:
                        said["going"] = str(err)
                return self._json(said)
            if path == "/api/industries":
                conn = connect()
                try:
                    return self._json(market.view(conn, load_config()))
                finally:
                    conn.close()
            if path == "/api/demand":
                with closing(connect()) as conn:
                    cfg = load_config()
                    return self._json(demand.view(cfg, _your_roles(conn, cfg)))
            if path == "/api/demand/search":
                try:
                    return self._json(demand.search(parse_qs(urlparse(self.path).query).get("q", [""])[0][:200]))
                except publicfile.Unavailable as err:
                    return self._json({"error": f"The list of occupations isn't here to search. {err}"}, 503)
            if path in ("/api/work-search", "/api/work-search.csv"):
                conn = connect()
                try:
                    if path == "/api/work-search":
                        return self._json(worksearch.view(conn, load_config()))
                    # With a byte-order mark, so a spreadsheet opens an employer's accented name as written.
                    record = worksearch.csv_text(conn, load_config()).encode("utf-8-sig")
                    return self._send(200, record, "text/csv; charset=utf-8",
                                      {"Content-Disposition": f'attachment; filename="work-search-{date.today().isoformat()}.csv"'})
                finally:
                    conn.close()
            if path == "/api/applications.csv":
                # Your applications as a spreadsheet, for the days asked for, with a byte-order mark as above.
                query = parse_qs(urlparse(self.path).query)
                try:
                    first, last = export.days(query.get("from", [""])[0], query.get("to", [""])[0])
                except ValueError as err:
                    return self._json({"error": str(err)}, 400)
                with closing(connect()) as conn:
                    sheet = export.csv_text(conn, first, last).encode("utf-8-sig")
                return self._send(200, sheet, "text/csv; charset=utf-8",
                                  {"Content-Disposition": f'attachment; filename="applications-{date.today().isoformat()}.csv"'})
            match = re.fullmatch(rf"/api/job/{JOB_ID}", path)
            if match:
                conn = connect()
                try:
                    return self._json(job_detail(conn, int(match.group(1)), load_config()))
                finally:
                    conn.close()
            match = re.fullmatch(rf"/api/job/{JOB_ID}/(?:round-(\d+)|next-step)\.ics", path)
            if match:
                conn = connect()
                try:
                    text = interviews.calendar(conn, int(match.group(1)), int(match.group(2)) if match.group(2) else None)
                except ValueError as err:
                    return self._json({"error": str(err)}, 404)
                finally:
                    conn.close()
                name = f"pyrite-job-{match.group(1)}-{f'round-{match.group(2)}' if match.group(2) else 'next-step'}.ics"
                return self._send(200, text.encode(), "text/calendar; charset=utf-8", {"Content-Disposition": f'attachment; filename="{name}"'})
            if path == "/api/generic":
                # Profile › Generic resume: what one can lean towards, the ones made, and the latest run of the kind.
                from . import generic

                with closing(connect()) as conn:
                    run = tasks.latest(conn).get(tasks.GENERIC)
                    why = tasks.refusal(conn, tasks.GENERIC)
                return self._json({"leanings": generic.leanings(), **_generic_made(generic), "run": run,
                                   "not_ready": tasks.not_ready(tasks.GENERIC), "refusal": why})
            if path == "/api/ai-usage":
                # Profile › AI usage review: the review, where it stands, and the latest run of the kind.
                with closing(connect()) as conn:
                    return self._json(_ai_usage_page(conn, load_config()))
            if path == "/api/settings/pause":
                with closing(connect()) as conn:
                    return self._json({"paused": interviews.paused(conn)})
            if path.startswith("/files/"):
                target = resolve_file(unquote(path[len("/files/"):]))
                if not target:
                    return self._json({"error": "not found"}, 404)
                # Headers are Latin-1 only, so a name outside it travels percent-encoded, with a plain fallback.
                name = _saved_as(target)
                plain = re.sub(r'[^\x20-\x7e]|["\\]', "_", name)
                extra = {"Content-Disposition": f"inline; filename=\"{plain}\"; filename*=UTF-8''{quote(name)}"}
                return self._send(200, target.read_bytes(), MIME[target.suffix], extra)
            return self._json({"error": "not found"}, 404)
        except KeyError as err:
            return self._json({"error": str(err)}, 404)

    def _post(self):
        if not self._host_ok():
            return self._json({"error": "bad host"}, 403)
        if not self._site_ok():
            return self._json({"error": "bad site"}, 403)
        if not self._key_ok():
            return self._key_needed()
        # A website can't send JSON here without a preflight this server never approves.
        origin = self.headers.get("Origin")
        if origin and urlparse(origin).netloc != self.headers.get("Host"):
            return self._json({"error": "bad origin"}, 403)
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            return self._json({"error": "json only"}, 415)
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length < 0:
                # read(-1) would wait for a close that never comes, holding a thread.
                return self._json({"error": "bad request"}, 400)
            # A resume or letter to import travels inside the JSON, so those posts may be bigger.
            if length > (IMPORT_BODY if urlparse(self.path).path in UPLOADS else 500_000):
                # Read what was sent, up to a bound, before answering: closing on unread bytes resets the connection on
                # Windows, and the page would never see why. Then close, since a body left unread can't be skipped.
                self.close_connection = True
                left = min(length, DRAIN_LIMIT)
                while left > 0:
                    chunk = self.rfile.read(min(left, 65536))
                    if not chunk:
                        break
                    left -= len(chunk)
                return self._json({"error": "too large"}, 413)
            body = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, RecursionError):
            # RecursionError is JSON nested deeper than Python will follow, which no page of this dashboard sends.
            return self._json({"error": "bad request"}, 400)
        if not isinstance(body, dict):
            return self._json({"error": "bad request"}, 400)

        path = urlparse(self.path).path
        if path == "/api/profile/test-board":
            try:
                return self._json(_test_board(body))
            except ValueError as err:
                return self._json({"error": str(err)}, 400)
        if path == "/api/setup":
            try:
                folder, told = make_workspace(body)
            except ValueError as err:
                # A folder that's a workspace already is named, so the form can offer to use it (#306).
                there = getattr(err, "workspace", None)
                return self._json({"error": getattr(err, "page", str(err)), **({"workspace": str(there)} if there else {})}, 400)
            restart = getattr(self.server, "restart_soon", None)
            self._json({"told": told, "folder": str(folder), "used": body.get("use") is True, "restarting": restart is not None, "server": SERVER_ID})
            if restart:
                restart(folder)
            return None
        if path == "/api/profile/restore":
            try:
                # One that's only in the second folder, as after a lost disk, is brought here first.
                secondcopy.fetch(store.ROOT, secondcopy.config(), body.get("name"))
                with _nothing_going("nothing was put back. Try again"):
                    done = backup.restore(store.ROOT, str(body.get("name") or ""))
            except ValueError as err:
                return self._json({"error": str(err)}, 400)
            # Started again, so nothing the dashboard worked out from the database before stays on the page.
            restart = getattr(self.server, "restart_soon", None)
            self._json({**done, **_workspace_page(), "restarting": restart is not None, "server": SERVER_ID})
            if restart:
                setattr(self.server, "restart_reason", f"{done['restored']} was put back")  # noqa: B010  For the console line.
                restart()
            return None
        if path == "/api/quit":
            stop = getattr(self.server, "stop_soon", None)
            self._json({"stopping": stop is not None})
            if stop:
                stop()
            return None
        if path in PROFILE_WRITES:
            before = _facts_bytes()
            try:
                done = PROFILE_WRITES[path](body)
                if not isinstance(done, dict) or _facts_bytes() == before:
                    return self._json(done)
                # facts.md changed, so the page reloads its state at once: a ready draft may now be one to check again,
                # or blocked, which `rechecked` names when the save only added lines.
                rechecked = recheck_ready(before)
                return self._json({**done, "facts_changed": True, **({"rechecked": rechecked} if rechecked is not None else {})})
            except confirm.CodeNeeded as err:
                # 428 Precondition Required: the page asks for the code that was just sent, then sends the change again.
                return self._json(err.payload, 428)
            except confirm.CodeError as err:
                return self._json({"error": str(err), "code_failed": True}, 403)
            except settings.Conflict as err:
                return self._json({"error": str(err)}, 409)
            except ValueError as err:
                return self._json({"error": str(err)}, 400)
        if path in ("/api/update", "/api/restart"):
            # Before the database is opened, since either may be what it needs: newer code has moved it on (#246).
            try:
                return self._restart() if path == "/api/restart" else self._update(load_config(), body.get("switch") is True)
            except ValueError as err:
                return self._json({"error": str(err)}, 400)
        if path == "/api/run/stop":
            # Before search.toml is read, which may be broken, and with nothing written to the database, which the run may hold.
            try:
                with closing(connect()) as conn:
                    tasks.stop(conn, body.get("id"))
                return self._json({"ok": True}, 202)
            except ValueError as err:
                return self._json({"error": str(err)}, 400)
        conn = connect()
        cfg = load_config()
        try:
            if path == "/api/jobs":
                made = add_posting(conn, cfg, body)
                if body.get("applied_on") and "id" in made and made.get("application") != "kept":
                    made.update(worksearch.after_action(conn, cfg, made["id"], {"action": "applied_without_draft"}))
                conn.commit()
                return self._json(made, 201 if "id" in made and not made.get("existing") else 200)
            if path == "/api/jobs/read":
                # What the posting at a link says, so the Add a posting form can fill itself in. Nothing is saved.
                return self._json(link.read(_text(body, "url", "The link", MAX_LINK)))
            if path == "/api/run":
                kind = str(body.get("kind") or "")
                if kind == tasks.CHECK:
                    return self._json({"ok": True, "id": recheck.start(conn, body.get("ids"))}, 202)
                lean = body.get("lean")
                if kind == tasks.GENERIC and lean is not None and not isinstance(lean, str):
                    raise ValueError("Say which lean to take by its key, or none for a balanced resume.")
                return self._json({"ok": True, "id": tasks.start(conn, kind, lean if kind == tasks.GENERIC else None)}, 202)
            if path == "/api/ai-usage/gather":
                # Count the evidence again. Only code reads it, from what [ai_usage] names.
                from . import aiusage

                said = aiusage.gathered_said(aiusage.gather(cfg, conn))
                return self._json({"said": said, **_ai_usage_page(conn, cfg)})
            if path == "/api/ai-usage/check":
                # Check an out of date review's lines again. Only code reads them, and only the seal can change.
                from . import aiusage_review

                checked = aiusage_review.check_again(conn, cfg)
                return self._json({"said": checked["said"] if checked["sealed"] else "", "checked_again": checked,
                                   **_ai_usage_page(conn, cfg)})
            if path == "/api/ai-usage/line":
                # Hide or show one line of the review. Only its id is read: no text from the page reaches the review.
                from . import aiusage

                hidden = body.get("hidden")
                if not isinstance(hidden, bool):
                    raise ValueError("Say whether to hide the line or show it.")
                aiusage.set_hidden(body.get("id"), hidden)
                return self._json(_ai_usage_page(conn, cfg))
            if path == "/api/sign-in":
                # Opens Claude's approval page in this computer's browser. What you approve there never passes through here.
                signin.start(conn)
                return self._json({"sign_in": signin.view(conn, cfg)}, 202)
            if path == "/api/run/accept":
                # "I made this change": clears one run's profile-changed warning, and with retry starts that run again.
                task_id = body.get("id")
                if not isinstance(task_id, int) or isinstance(task_id, bool):
                    raise ValueError("Say which run's warning to clear.")
                try:
                    kind = tasks.accept_profile_change(conn, task_id, body.get("request_id"), body.get("code"))
                except confirm.CodeNeeded as err:
                    # A line under Confirmed lines the dashboard didn't write: the page asks for the code (#434).
                    return self._json(err.payload, 428)
                except confirm.CodeError as err:
                    return self._json({"error": str(err), "code_failed": True}, 403)
                if body.get("retry") is True:
                    tasks.start(conn, kind, tasks.args_of(conn, task_id) if kind == tasks.GENERIC else None)
                    return self._json({"ok": True, "started": kind}, 202)
                return self._json({"ok": True})
            if path == "/api/demand":
                return self._json(demand.view(cfg, _your_roles(conn, cfg), again=True))
            if path == "/api/demand/occupations":
                return self._json({"ok": True, "occupations": demand.save(body.get("add"), body.get("remove"))})
            if path == "/api/industries/outlook":
                outlook.start(cfg, str(body.get("name") or ""))
                return self._json({"ok": True}, 202)
            if path == "/api/work-search/log":
                if IS_EXAMPLE:
                    raise ValueError("This is the demo, so nothing is logged. Point PYRITE_HOME at your own workspace to keep yours.")
                item = body.get("id")
                if item:
                    noted = worksearch.update(conn, item, body)
                    found: dict[str, Any] = {"ok": True, **({"note": noted} if noted else {})}
                else:
                    found = worksearch.add(conn, body)
                conn.commit()
                return self._json(found)
            if path == "/api/work-search/remove":
                if IS_EXAMPLE:
                    raise ValueError("This is the demo, so nothing is taken off.")
                worksearch.remove(conn, body.get("id"), undo=body.get("undo") is True)
                conn.commit()
                return self._json({"ok": True})
            if path == "/api/recorded-twice":
                # Whether two jobs for one posting were one application, or Undo of either answer.
                if IS_EXAMPLE:
                    raise ValueError("This is the demo, so nothing is changed.")
                jobs, one = body.get("jobs"), body.get("one")
                if body.get("undo") is True:
                    recorded_twice.undo(conn, jobs)
                    settled: dict[str, Any] = {}
                elif isinstance(one, bool):
                    settled = recorded_twice.answer(conn, cfg, jobs, one)
                else:
                    raise ValueError("Say whether it was one application or two.")
                conn.commit()
                return self._json({"ok": True, **settled})
            if path == "/api/work-search/research":
                worksearch.start(str(body.get("state") or ""))
                return self._json({"ok": True}, 202)
            match = re.fullmatch(rf"/api/job/{JOB_ID}/culture", path)
            if match:
                culture.start(conn, int(match.group(1)))
                return self._json({"ok": True}, 202)
            if path == "/api/company":
                # What you say about a company: that you're interested, or a sign that it is.
                answer = companies.act(conn, body)
                conn.commit()
                return self._json(answer)
            if path == "/api/left-out/keep":
                # Keep it, on a posting left out for what it says (#775). Undo is the job's own.
                kept = discover.keep_anyway(conn, cfg, _text(body, "source_key", "The board", MAX_LINK), _text(body, "source_id", "The posting", MAX_LINK))
                conn.commit()
                return self._json(kept)
            if path == "/api/jobs/bulk":
                done = bulk_action(conn, body, cfg)
                conn.commit()
                return self._json(done)
            match = re.fullmatch(rf"/api/job/{JOB_ID}/draft-check", path)
            if match:
                # The assay on an edit as it stands in the boxes. Nothing is written.
                return self._json(drafts.preview(conn, cfg, int(match.group(1)), body))
            match = re.fullmatch(rf"/api/job/{JOB_ID}/action", path)
            if match:
                answer = apply_action(conn, int(match.group(1)), body, cfg)
                conn.commit()
                return self._json({"ok": True, **answer, **worksearch.after_action(conn, cfg, int(match.group(1)), body)})
            match = re.fullmatch(rf"/api/alert/{JOB_ID}/dismiss", path)
            if match:
                mail.dismiss_alert(conn, int(match.group(1)))
                conn.commit()
                return self._json({"ok": True})
            return self._json({"error": "not found"}, 404)
        except store.WhichSent as err:
            # The page asks which was sent, then sends I applied again with `keep`.
            conn.rollback()
            return self._json({"error": str(err), "which_sent": err.files, "kept_on": err.day}, 409)
        except settings.Conflict as err:
            # A save from a page whose copy is older than what's saved now, such as notes saved in another tab.
            conn.rollback()
            return self._json({"error": str(err)}, 409)
        except (ValueError, KeyError) as err:
            conn.rollback()
            return self._json({"error": str(err)}, 400)
        finally:
            conn.close()

    def _update(self, cfg: dict[str, Any], switch: bool) -> None:
        """Update Pyrite's code to GitHub's main, then restart on it once the page has heard what happened. `switch`
        says the page offered to switch the code folder to main, so a folder on another branch may be."""
        if IS_EXAMPLE:
            raise ValueError("This is the demo, which doesn't ask GitHub. Update with `git pull`, then start it again.")
        # The page hides the button then, but `check_updates = false` promises GitHub is never asked, so this keeps it.
        if not updates_on(cfg):
            raise ValueError("check_updates = false under [dashboard], so Pyrite doesn't ask GitHub. Update with "
                             "`git pull` instead.")
        done = _apply_update(switch=switch)
        restart = getattr(self.server, "restart_soon", None)
        self._json({**done, "restarting": restart is not None, "server": SERVER_ID})
        if restart:
            STATE.settle(SETTLE_SECONDS)  # For a save begun while the update went.
            restart()

    def _restart(self) -> None:
        """Restart the dashboard on the code in Pyrite's folder now, once the page has heard. Only when that has changed
        since this one started, so a page can't stop the dashboard for nothing."""
        moved = update.moved()
        if not moved:
            raise ValueError("The dashboard already runs the code in Pyrite's folder, so there's nothing to restart for.")
        if IS_EXAMPLE:
            raise ValueError(RESTART_DEMO)
        with _nothing_going("a restart could cut it off. Restart"), _no_recheck():
            pass
        restart = getattr(self.server, "restart_soon", None)
        self._json({**moved, "restarting": restart is not None, "server": SERVER_ID})
        if restart:
            restart()


def make_workspace(body: dict[str, Any]) -> tuple[Path, list[str]]:
    """Setup's Make your workspace: the folder made, and what `pyrite init` would have said, a line at a time. Only while
    nothing names a workspace, so a page can never make a second one or move Pyrite off the one in use. A relative
    folder is read from the code folder, as docs/setup.md writes them, such as ../my-job-search. With `use`, the
    folder is a workspace already, such as one copied from another computer, and is pointed at as it is (#306)."""
    if store.NEEDS_SETUP and not _nothing_named():
        raise ValueError("A workspace has been named since this page opened, so no other was made. Run `pyrite open`, or start "
                         "Pyrite from its launcher, to open that one.")
    if not store.NEEDS_SETUP:
        raise ValueError("Pyrite already has a workspace, so setup can't make another. `pyrite init` in a terminal can.")
    folder_text, name = body.get("folder"), body.get("name")
    if not isinstance(folder_text, str) or not folder_text.strip():
        raise ValueError("Say which folder to make your workspace in.")
    if body.get("use") is True:
        if any(ord(char) < 32 for char in folder_text):
            raise ValueError("The folder can't hold line breaks or control characters. Nothing was changed.")
        folder = (store.CODE_ROOT / Path(folder_text.strip()).expanduser()).resolve()
        return folder, [line.strip() for line in workspace.create(str(folder), "", use=True) if line.strip()]
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Give your name as it goes on your documents. Nothing was made.")
    if body.get("start") not in ("blank", "example") or not isinstance(body.get("git", False), bool):
        raise ValueError("Say whether to start from blank files or from the example.")
    updates = body.get("updates")
    if updates is not None and not isinstance(updates, bool):
        raise ValueError("Say whether Pyrite may ask GitHub once an hour for a newer version. Nothing was made.")
    if any(ord(char) < 32 for char in folder_text + name):
        raise ValueError("The folder and name can't hold line breaks or control characters. Nothing was made.")
    folder = (store.CODE_ROOT / Path(folder_text.strip()).expanduser()).resolve()
    told = workspace.create(str(folder), name, blank=body["start"] == "blank", git=bool(body.get("git")), check_updates=updates)
    return folder, [line.strip() for line in told if line.strip()]


# A restart starts `pyrite serve`, which isn't the demo, so the demo is started again by hand instead.
RESTART_DEMO = "This is the demo, so it isn't restarted from here. Stop it and start the demo again to run the new code."


def updates_on(cfg: dict[str, Any]) -> bool:
    """Whether the dashboard may ask GitHub for a newer Pyrite: yes, unless `check_updates` under [dashboard] is there and
    isn't true. One written as "false", in quotes, is meant as off, so it is (#800)."""
    return cfg.get("dashboard", {}).get("check_updates", True) is True


# How long an update, a restart or Put back waits for a save that's under way before it refuses (#794).
SETTLE_SECONDS = 5.0
UNDER_IT = "updating the code under it could break it. Update"


def _going() -> str | None:
    """What an update, a restart or Put back waits for, as inuse.going says it. Asked of a database newer than this code
    too, since an update is what that needs. One that's lost or damaged has nothing going that could finish, and what asks
    may be its way out."""
    try:
        with closing(connect(newer_ok=True)) as conn:
            return inuse.going(conn)
    except sqlite3.DatabaseError as err:
        if isinstance(err, store.Unusable) or store.damaged(err):
            return None
        raise ValueError(_why_not_asked(err)) from err


def _why_not_asked(err: sqlite3.Error) -> str:
    return store.busy_said() if store.busy(err) else f"Pyrite couldn't tell whether anything is going: {err}. Try again."


def _refuse_going(why: str) -> None:
    busy = _going()
    if busy:
        raise ValueError(f"{busy}, and {why} once it's done.")


@contextmanager
def _nothing_going(why: str, updating: bool = False) -> Iterator[None]:
    """Around a change to the code or the database under this dashboard: raises ValueError, naming it, while anything is
    using them, and gives a save that's under way SETTLE_SECONDS. No Claude run starts
    here meanwhile. `why` follows "A board check is going, and". An update being tried counts too, but for the update itself,
    which says so with `updating`."""
    _refuse_going(why)
    if not updating and update.going():
        raise ValueError(f"An update is being tried, and {why} once it's done.")
    if not STATE.settle(SETTLE_SECONDS):
        _refuse_going(why)  # A Claude call begun meanwhile, by its name.
        raise ValueError(f"Something you saved is still being worked on, and {why} once it's done.")
    with claude_code.none_starts("Pyrite is being updated or restarted, or a backup is being put back. Try again in a minute."):
        _refuse_going(why)  # Asked again, in case one started since.
        yield


@contextmanager
def _no_recheck() -> Iterator[None]:
    """tasks.recheck_aside, on a connection of its own, or nothing with no database that opens to have a check going."""
    with ExitStack() as stack:
        try:
            stack.enter_context(tasks.recheck_aside(stack.enter_context(closing(connect(newer_ok=True)))))
        except sqlite3.DatabaseError as err:
            if not (isinstance(err, store.Unusable) or store.damaged(err)):
                raise ValueError(_why_not_asked(err)) from err
        yield


@contextmanager
def _code_moves() -> Iterator[None]:
    """Held while the code moves: nothing is using it, and a check of the ready drafts that Pyrite started by itself has
    stopped (#813)."""
    with _nothing_going(UNDER_IT, updating=True), _no_recheck():
        _refuse_going(UNDER_IT)  # In case one started, as in a terminal, while that check was stopping.
        yield


def _apply_update(switch: bool = False) -> dict[str, Any]:
    """Try the new code beside this one, then move to it once nothing is using this one. What's going is asked first too, so
    nothing is tried that couldn't be done."""
    _refuse_going(UNDER_IT)
    return update.apply(switch=switch, around=_code_moves)


def update_state(cfg: dict[str, Any], fresh: bool = False) -> dict[str, Any]:
    """What the Update available button needs: whether GitHub's main is ahead of this copy, and anything stopping the
    update. `check_updates = false` under [dashboard] means GitHub is never asked. Nor is it in the demo, which is also
    what shows while you've no workspace yet, before setup has asked whether Pyrite may (#587).

    GitHub is asked at most once an hour, or now with `fresh`, as when you look again after an update that didn't work.

    `moved` says the code folder has changed since this dashboard started, which only a restart picks up, with why
    that can't be done from here, if it can't. It reads only the folder, so it's there with check_updates = false too, and so
    is `lacks`, when the last update went on without a package it couldn't install."""
    since = update.moved()
    moved = {**since, "why_not": RESTART_DEMO if IS_EXAMPLE else None} if since else None
    if IS_EXAMPLE:
        return {"available": False, "demo": True, "moved": moved}
    lacks = {"lacks": True} if update.lacks() else {}
    if not updates_on(cfg):
        return {"available": False, "off": True, "moved": moved, **lacks}
    found = {**update.check(fresh=fresh), "moved": moved, **lacks}
    if found.get("available") and not found.get("why_not"):
        running = _going()
        if running:
            found["why_not"] = f"{running}, and {UNDER_IT} once it's done."
    return found


# Seconds before a dashboard set to install updates automatically first looks for one, and between looks after that.
# A look reads only the code folder, except that GitHub is asked at most once an hour, as for the button.
AUTO_FIRST, AUTO_EVERY = 60, 600


def auto_updates_on(cfg: dict[str, Any]) -> bool:
    """Whether the dashboard installs an update it finds without asking: `auto_update = true` under [dashboard]. Never
    while `check_updates = false`, which promises GitHub isn't asked."""
    return updates_on(cfg) and cfg.get("dashboard", {}).get("auto_update", False) is True


def auto_update(httpd: Any, cfg: dict[str, Any]) -> dict[str, Any] | None:
    """One look for a dashboard set to install updates automatically: when GitHub's main is ahead and the update could
    be done from the button, do it, then restart on it. What the update did, or None when nothing changed.

    It holds back wherever the dialog would say why the update can't be done, such as a run going or edits of your own,
    and when the update would switch the code folder to main, which the dialog asks about first. One that didn't work when it
    was tried isn't tried again for a while, unless GitHub's main moves. The demo never does it."""
    if IS_EXAMPLE or not auto_updates_on(cfg):
        return None
    found = update_state(cfg)
    if not found.get("available") or found.get("why_not") or found.get("switch") or found.get("tried"):
        return None
    try:
        done = _apply_update()
    except ValueError as err:
        # The new code didn't work, or something changed since the look, such as an update started from the page.
        print(f"Pyrite didn't update itself. {err}", flush=True)
        return None
    print(f"Pyrite updated itself from {done['from']} to {done['to']}. {done['packages'] or ''}".rstrip(), flush=True)
    restart = getattr(httpd, "restart_soon", None)
    if restart:
        restart()
    return done


def _auto_updates(httpd: Any, stop: threading.Event) -> None:
    """Look for an update now and then while the dashboard runs, for `auto_update = true`, until `stop` is set or one is
    installed. The setting is read afresh each time, so turning it on or off in Settings needs no restart."""
    wait = AUTO_FIRST
    while not stop.wait(wait):
        wait = AUTO_EVERY
        update.clear_trials()
        try:
            cfg = load_config()
        except (OSError, tomllib.TOMLDecodeError, store.ConfigError, SystemExit):
            continue  # The page says what's wrong with search.toml. Nothing is installed until it reads.
        try:
            if auto_update(httpd, cfg):
                return
        except Exception as err:
            _kept(err)  # The next look tries again.


# How often the dashboard checks Pyrite's health while it runs, and how long after it starts it first does (#511).
HEALTH_FIRST, HEALTH_EVERY = 90, 15 * 60


def _health_watch(stop: threading.Event) -> None:
    """Check Pyrite's health now and then while the dashboard runs, until `stop` is set. This is what notices a scheduled
    run that never started, which nothing in the run itself can. health.watch never raises."""
    wait = HEALTH_FIRST
    while not stop.wait(wait):
        wait = HEALTH_EVERY
        try:
            cfg = load_config()
            with closing(connect()) as conn:
                try:
                    signin.look(conn, fresh=True)  # So a sign-in that has ended, or soon will, is on To do before a run meets it.
                except Exception as err:
                    _kept(err)
                health.watch(conn, cfg)
        except Exception as err:
            _kept(err)  # The next look tries again.


def _settings_page() -> dict[str, Any]:
    """Everything the Settings tab shows: how Pyrite runs, the cities and industries to see first, and your dealbreakers."""
    return {**settings.view(), "options": options.view(), "dealbreakers": dealbreakers.view()}


def _your_roles(conn, cfg: dict[str, Any]) -> list[str]:
    """What you call your work, to offer occupations by: your roles and the titles under them, then the jobs in hand."""
    notes = ROOT / "profile" / "run-notes.md"
    mine = myroles.read(notes.read_text(encoding="utf-8")) if notes.exists() else []
    tracks = [track for track in cfg.get("track", []) if isinstance(track, dict)]
    named = [title for track in tracks for title in (track["titles"] if isinstance(track.get("titles"), list) else [])]
    marks = ", ".join("?" * (len(store.ACTIVE) - 1))
    held = conn.execute(f"SELECT title FROM jobs WHERE status IN ({marks}) AND joined_to IS NULL ORDER BY score DESC LIMIT 50", store.ACTIVE[1:])
    said = [*(title for role in mine for title in (*role["titles"], role["name"])), *named, *(track.get("name") for track in tracks),
            *(row["title"] for row in held)]
    return [title for title in dict.fromkeys(said) if isinstance(title, str) and title.strip()]


def _save_dealbreakers(body: dict[str, Any]) -> dict[str, Any]:
    dealbreakers.save(body)
    return _settings_page()


def _preview_dealbreakers(body: dict[str, Any]) -> dict[str, Any]:
    """What the dealbreakers on the page would hold back now, saved or not. It writes nothing."""
    with closing(connect()) as conn:
        return dealbreakers.preview(conn, load_config(), body.get("dealbreakers"))


def _save_settings(body: dict[str, Any]) -> dict[str, Any]:
    settings.save(body)
    return _settings_page()


def _save_options(body: dict[str, Any]) -> dict[str, Any]:
    if isinstance(body.get("values"), dict) and tidy.BY_ITSELF in body["values"]:
        raise ValueError("How applications are tidied is set in Profile, under Workspace and backup. Nothing was saved.")
    options.save(body)
    return _settings_page()


def _pause(body: dict[str, Any]) -> dict[str, Any]:
    """Pause the scheduled pan and daily run until a day, or until you start them again, or start them again now."""
    with closing(connect()) as conn:
        if body.get("resume") is True:
            interviews.resume(conn)
        else:
            until = body.get("until") or ""
            if not isinstance(until, str):
                raise ValueError("Give the day to start again as YYYY-MM-DD.")
            interviews.pause(conn, until)
        conn.commit()
        return {"paused": interviews.paused(conn)}


def _schedule_page(found: dict[str, Any]) -> dict[str, Any]:
    """The daily runs, with whether mail is read by Claude now, which decides what the board check uses."""
    return {**found, "mail_by_claude": load_config().get("inbox", {}).get("source") == "gmail"}


def _change_schedule(body: dict[str, Any]) -> dict[str, Any]:
    """Set up, move or remove one of the daily runs in Task Scheduler. It changes no file, and no run can say more
    than it could, so it needs no code: the page asks you to confirm before it sends."""
    return _schedule_page(schedule.change(body))


def _save_facts(body: dict[str, Any]) -> dict[str, Any]:
    """A save of facts.md or approved-terms.txt as text, from Advanced on the Profile tab. Approving a term or unlisting
    a "Do not use" item needs a code, as the section forms' saves do."""
    # The demo refuses every save, so it shouldn't send a code first.
    if not store.IS_EXAMPLE:
        # A save that would be refused is refused before any code is sent, so it never costs a code or a notification.
        key, text = facts._clean(body.get("file"), body.get("text"))
        current = facts._read(key)
        if body.get("version") != facts._version(current):
            raise settings.Conflict("This file changed after you opened it, so nothing was saved. Reload the Profile tab to see the latest.")
        confirm.require({key: text}, {key: current}, {key: body.get("version")}, body.get("request_id"), body.get("code"))
    return facts.save(body)


def _save_profile(body: dict[str, Any]) -> dict[str, Any]:
    if body.get("step") == "masters" and isinstance(body.get("imported"), dict):
        # Save these on an imported resume: once it's saved, the offer to draft fact lines from it is kept until you
        # answer it (#550). A save that's refused offers nothing.
        imported = body["imported"]
        saved = _write_profile(body.get("changes"), body.get("based_on"), body, str(body.get("reason") or ""), "masters")
        file, text = imported.get("file"), imported.get("text")
        if isinstance(file, str) and file.strip() and isinstance(text, str) and text.strip():
            resumeimport.keep_offer(file, text)
        return {**_profile_page(), "written": saved["written"]}
    if body.get("step") == "where" and body.get("remote_only") is True:
        # The answer "No, remote only" to setup's question may change no file, so it's kept on its own (#680).
        saved = (_write_profile(body.get("changes"), body.get("based_on"), body, str(body.get("reason") or ""), "where")
                 if body.get("changes") else {"written": {}})
        workspace.say_remote_only()
        return {**_profile_page(), "written": saved["written"]}
    if body.get("step") != "gaps":
        return _write_profile(body.get("changes"), body.get("based_on"), body, str(body.get("reason") or ""), body.get("step"))
    # Answers to gaps also keep which questions were answered and flag the drafts that raised them. What's kept follows
    # what the save actually added to facts.md, so the page can't record an answer the files don't hold.
    with closing(connect()) as conn:
        found = gaps.view(conn)
        changes = body.get("changes")
        text = changes.get("facts") if isinstance(changes, dict) else None
        gaps.refuse_unkept(found, body.get("answers"), profile._clean("facts", text) if isinstance(text, str) else profile.read("facts"))
        saved = _write_profile(changes, body.get("based_on"), body, str(body.get("reason") or ""), "gaps")
        gaps.record(conn, found, body.get("answers"), profile.read("facts"))
    return {**_profile_page(), "written": saved["written"]}


def _gap_question(body: dict[str, Any]) -> dict[str, Any]:
    """Put a gap back in triage. Its note comes out of facts.md, which the fact check reads past, so this changes nothing
    it approves or blocks. Every other answer is an ordinary save."""
    if store.IS_EXAMPLE:
        raise ValueError("This is the demo, so its questions can't be answered.")
    if body.get("action") != "forget":
        raise ValueError("The only thing to ask for here is a gap back in triage.")
    with closing(connect()) as conn:
        if not gaps.forget(str(body.get("id") or ""), conn):
            raise ValueError("That gap wasn't answered, so it's in triage already.")
    return _profile_page()


def _offlimits_review(body: dict[str, Any]) -> dict[str, Any]:
    """Whitelist lines under Unsupported that no pattern blocks, with a reason, or put one back to be asked about. A
    reason goes into facts.md as a note the fact check reads past, so neither changes what it approves or blocks."""
    if store.IS_EXAMPLE:
        raise ValueError("This is the demo, so its lists can't be reviewed.")
    if body.get("action") == "whitelist":
        with closing(connect()) as conn:
            unenforced.whitelist(body.get("lines"), body.get("reason"), conn=conn)
    elif body.get("action") == "forget":
        if not unenforced.forget(str(body.get("line") or "")):
            raise ValueError("That line is still asked about, so there's nothing to put back.")
    else:
        raise ValueError("Say whether to stop asking about the lines or put one back.")
    return _profile_page()


def _suggest_facts(body: dict[str, Any]) -> dict[str, Any]:
    """Import facts and Interview me: one Claude run with no tools, whose JSON is checked before any line is shown.
    Nothing is written: keeping lines is an ordinary save of facts.md."""
    if store.IS_EXAMPLE:
        raise ValueError("The demo doesn't run Claude. In your own workspace, this drafts facts for you to keep or drop.")
    claude = claude_code.find_claude()
    if not claude:
        raise ValueError("Claude Code wasn't found on this computer, so it can't draft facts.")
    if not claude_code.signed_in(claude):
        raise ValueError(claude_code.sign_in_help(claude))
    if body.get("kind") == "import" and body.get("data") is not None:
        body = {**body, "text": _uploaded_text(body.get("name"), body.get("data"))}
    with closing(connect()) as conn:
        return factsuggest.suggest(conn, load_config(), str(body.get("kind") or ""), body, claude=claude,
                                   facts=profile.read("facts"))


def _suggest_picks(body: dict[str, Any]) -> dict[str, Any]:
    """My roles' Suggest picks: one Claude run with no tools that chooses from what the fact bank holds. Nothing is
    written: taking a pick is an ordinary save of run-notes.md."""
    if store.IS_EXAMPLE:
        raise ValueError("The demo doesn't run Claude. In your own workspace, this suggests picks for you to take or leave.")
    claude = claude_code.find_claude()
    if not claude:
        raise ValueError("Claude Code wasn't found on this computer, so it can't suggest picks.")
    if not claude_code.signed_in(claude):
        raise ValueError(claude_code.sign_in_help(claude))
    with closing(connect()) as conn:
        return myroles.suggest(conn, load_config(), body, profile.read("facts"), profile.read("run_notes"), claude=claude)


def _gap_chat(body: dict[str, Any]) -> dict[str, Any]:
    """A turn of the chat on Gaps to answer: one Claude run with no tools, whose proposals are checked before any is shown.
    Nothing is written: taking one is an ordinary save of that section."""
    if store.IS_EXAMPLE:
        raise ValueError("The demo doesn't run Claude. In your own workspace, your agent works through your gaps with you here.")
    claude = claude_code.require_ready("there's no agent to work with")
    with closing(connect()) as conn:
        return gapchat.chat(conn, load_config(), body, profile.read("facts"), claude=claude)


def _uploaded_text(name, data) -> str:
    """The text of a .docx, PDF or .txt sent base64 in the JSON, read as `pyrite import-resume` reads one. The bytes
    are written to a folder of their own under a fixed name only while they're read."""
    if not isinstance(name, str) or not isinstance(data, str) or not data:
        raise ValueError("Pick the resume or letter to import.")
    if len(data) > MAX_RESUME * 4 // 3 + 4:
        raise ValueError(f"That file is too big: the most it reads is {MAX_RESUME // 1_000_000} MB.")
    try:
        raw = base64.b64decode(data, validate=True)
    except ValueError:
        raise ValueError("The file didn't arrive whole. Pick it again.") from None
    file = re.split(r"[\\/]", name)[-1].strip()[-120:] or "document"
    suffix = Path(file).suffix.lower()
    stored = f"document{suffix}" if re.fullmatch(r"\.[a-z0-9]{1,8}", suffix) else "document"
    with tempfile.TemporaryDirectory(prefix=IMPORT_PREFIX, ignore_cleanup_errors=True) as folder:
        path = Path(folder) / stored
        path.write_bytes(raw)
        try:
            lines, _notes = resumeimport.read(path)
        except resumeimport.Refused as err:
            raise ValueError(str(err).replace(str(path), file).replace(stored, file).replace(" resume", " document")) from None
    return "\n".join(line.text for line in lines)


def _blocked_term(body: dict[str, Any]) -> dict[str, Any]:
    """Leave a blocked word blocked, or list it again. Neither changes a file the assay reads, so neither needs a code."""
    if store.IS_EXAMPLE:
        raise ValueError("This is the demo, so its blocked words can't be changed.")
    action = body.get("action")
    if action not in ("leave", "ask_again"):
        raise ValueError("Say whether to leave the word blocked or list it again.")
    with closing(connect()) as conn:
        (blocked.leave if action == "leave" else blocked.ask_again)(conn, body.get("term"))
    return _profile_page()


def _put_back(body: dict[str, Any]) -> dict[str, Any]:
    """History's Put back: the copy a file had before an earlier save, or with `whole`, every file that save changed.
    The copies are read here rather than sent by the page, and written like any other save, so one that loosens a
    check still needs a code."""
    key, stamp = str(body.get("key") or ""), str(body.get("stamp") or "")
    if store.IS_EXAMPLE:
        raise ValueError("This is the demo, so the fictional candidate's profile can't be changed.")
    texts = profile.kept_save(stamp) if body.get("whole") is True else {key: profile.kept(key, stamp)}
    return _write_profile(texts, body.get("based_on"), body, profile.put_back_reason(list(texts), stamp), None, mends=True)


def _write_profile(changes, based_on, body: dict[str, Any], reason: str, step, mends: bool = False) -> dict[str, Any]:
    """Save the files and answer the Profile page as they leave it, with `written`: the version of each file as this save
    wrote it, for a form that goes on from it. The page is read after, so another save may be in that already.

    `mends` is for an earlier copy put back, which may go over a file that can't be read. What that one held can't be told, so
    neither can what the copy lets drafts say that it didn't, and it always asks for a code."""
    if store.IS_EXAMPLE:
        raise ValueError("This is the demo, so the fictional candidate's profile can't be changed.")
    if not isinstance(changes, dict) or not changes or not isinstance(based_on, dict):
        raise ValueError("Nothing to save.")
    # Everything that would refuse the save is checked before any code is sent, so a save that can't go through
    # never costs a code or a notification: what each file would hold, then whether the form is stale.
    changes = {key: profile._clean(key, text) for key, text in changes.items()}
    held = {key: profile.held(key) if mends else (profile.read(key), None) for key in changes}
    current = {key: text for key, (text, _raw) in held.items()}
    unread = [key for key, (_text, raw) in held.items() if raw is not None]
    profile.refuse_stale(current, based_on)
    confirm.require(changes, current, based_on, body.get("request_id"), body.get("code"), unread)
    profile.write(changes, based_on, reason, step if isinstance(step, str) else None, mends=bool(unread))
    return {**_profile_page(), "written": {key: profile.version(text) for key, text in changes.items()}}


def _profile_page() -> dict[str, Any]:
    """Everything the Profile tab shows: the files as the sections read them, History, and the offer to draft fact lines
    from a resume just imported, while it stands (#550). While one of the files can't be read, it's which, and the
    sections that still open."""
    shown = profile.view()
    if shown.get("unread"):
        return {**shown, "history": profile.history(), "resume_offer": None}
    return {**shown, **steps.view(), "history": profile.history(), "resume_offer": resumeimport.offer()}


# What you can say to the offer to draft fact lines from a resume you imported. Each puts it away for good.
RESUME_OFFER_ANSWERS = ("draft", "hand", "not_now")


def _resume_offer(body: dict[str, Any]) -> dict[str, Any]:
    """Answer the offer: Draft fact lines from this resume, Write them by hand, or Not now (#550). Import facts stays
    on Profile whichever you choose."""
    if store.IS_EXAMPLE:
        raise ValueError("This is the demo, so the fictional candidate's profile can't be changed.")
    if body.get("answer") not in RESUME_OFFER_ANSWERS:
        raise ValueError("Say Draft, Write by hand or Not now.")
    resumeimport.drop_offer()
    return _profile_page()


def _import_resume(body: dict[str, Any]) -> dict[str, Any]:
    """Start with your resume: read a .docx, PDF or .txt resume, as `pyrite import-resume` does, with no AI,
    and say what it read and what a save would change. The file's bytes arrive base64 inside the JSON, since the server
    takes nothing else, and are written to a folder of their own only while they're read. Nothing is kept or saved:
    accepting it is an ordinary save of the changes it returns."""
    if store.IS_EXAMPLE:
        raise ValueError("This is the demo, so the fictional candidate's profile can't be changed.")
    name, data = body.get("name"), body.get("data")
    if not isinstance(name, str) or not isinstance(data, str):
        raise ValueError("Pick the resume to start from.")
    if not data:
        raise ValueError("That file is empty, so there's nothing to read. Pick the resume itself.")
    if len(data) > MAX_RESUME * 4 // 3 + 4:
        raise ValueError(f"That file is too big to be a resume: the most it reads is {MAX_RESUME // 1_000_000} MB.")
    try:
        raw = base64.b64decode(data, validate=True)
    except ValueError:
        raise ValueError("The file didn't arrive whole. Pick it again.") from None
    if len(raw) > MAX_RESUME:
        raise ValueError(f"That file is too big to be a resume: the most it reads is {MAX_RESUME // 1_000_000} MB.")
    # The name is only for show: its last part, shortened. The file is written under a fixed name with only the
    # extension kept, so no name can be too long for the system, a device such as CON, or anywhere else.
    file = re.split(r"[\\/]", name)[-1].strip()[-120:] or "resume"
    suffix = Path(file).suffix.lower()
    stored = f"resume{suffix}" if re.fullmatch(r"\.[a-z0-9]{1,8}", suffix) else "resume"
    ours = str(load_config().get("candidate", {}).get("name", "")).strip()
    with tempfile.TemporaryDirectory(prefix=IMPORT_PREFIX, ignore_cleanup_errors=True) as folder:
        path = Path(folder) / stored
        path.write_bytes(raw)
        try:
            found = resumeimport.draft(path, ours)
        except resumeimport.Refused as err:
            raise ValueError(str(err).replace(str(path), file).replace(stored, file)) from None
    # A resume headed with another form of your name could be saved, and then no draft from it could pass, so the page
    # asks which name goes on your documents, with what a save would change for each (#610).
    theirs = doctor.other_name(found.text, ours)
    text = resumeimport.with_name(found.text, ours) if theirs else found.text
    problems = doctor.master_problems(text, "resume", ours)
    # Where each is put right once it's saved. Master resume and letter takes no headings and no contact line.
    lacks = "; ".join(problems)
    todo = ["After saving, fill in Name and contact, which writes the line."] if "contact" in lacks else []
    rows = ["your employers"] * ("Experience" in lacks or "Employer" in lacks) + ["an Education line"] * ("Education" in lacks)
    todo += [f"After saving, add {' and '.join(rows)} under Work history, which writes the headings."] if rows else []

    def review(name: str = "") -> dict[str, Any]:
        made = steps.import_review(text, body.get("based_on"), name)
        if problems:
            made["notes"].append(f"It still has {doctor._and(problems)}, which the assay needs. " + " ".join(todo))
        return made

    names = []
    if theirs:
        names = [{"name": theirs, "whose": "resume", "text": resumeimport.with_name(text, theirs), **review(theirs)},
                 {"name": ours, "whose": "workspace", "text": text, **review()}]
        if not resumeimport.likely_same(theirs, ours):
            names.reverse()
        text = names[0]["text"]
    first = {key: value for key, value in names[0].items() if key not in ("name", "whose", "text")} if names else review()
    return {"read": {"file": file, "text": text, "notes": found.notes, "problems": problems, "listed": asdict(found.listed)}, "names": names, **first}


def _draft_profile(body: dict[str, Any]) -> dict[str, Any]:
    """What a section's form would write, worked out by the same code a save uses. Nothing is written."""
    return steps.draft(str(body.get("step") or ""), body.get("edits"), body.get("based_on"), body.get("saved"))


def _test_board(body: dict[str, Any]) -> dict[str, Any]:
    """Companies to watch's Test: read one board once, as `pyrite sources` does, and say whether it answers and how many
    postings it lists. Nothing is saved. The request names a board by its kind and key, or by a careers page address,
    never by the address to fetch: only the key goes into the address of that board's own feed, and a key that could
    name any other site is refused before anything is fetched."""
    if body.get("url") is not None:
        board = discover.board_from_url(_text(body, "url", "The address", MAX_LINK))
    else:
        board = {part: body.get(part) or "" for part in ("kind", "key", "wd", "site", "name")}
        if not all(isinstance(value, str) for value in board.values()):
            raise ValueError("Say which board to test.")
        board = {part: value.strip() for part, value in board.items()}
        if board["kind"] == "lever" and body.get("eu") is True:
            board["eu"] = True  # Lever's EU site: the same key, read from its EU feed.
    kind, key = board["kind"], board["key"]
    problem = discover.board_problem(kind, key, board.get("wd", ""), board.get("site", ""))
    if problem:
        raise ValueError(problem)
    name = board.get("name") or key
    spec: Any = {"name": name, "wd": board["wd"], "site": board["site"]} if kind == "workday" else name
    if kind == "lever" and board.get("eu") is True:
        spec = {"name": name, "eu": True}
    found = discover.check_source(kind, key, spec)
    hint = "" if found["ok"] else discover.gone_hint(kind, found["error"]) or discover.unreachable_hint(kind, found["error"])
    if hint:
        found["hint"] = hint
    return {**found, "board": {**board, "kind": kind, "key": key}}


def _back_up(body: dict[str, Any]) -> dict[str, Any]:
    """Copy data/pyrite.db into data/backups. It adds a file and changes none, so it needs no code. The second folder
    is a request of its own, so a drive that's slow or gone never holds this one up."""
    made = backup.make(store.ROOT)
    return {**_workspace_page(), "made": made}


def _workspace_page() -> dict[str, Any]:
    """What Workspace and backup shows, with the version a save of the second folder is based on."""
    try:
        version = options.view()["version"]
    except (OSError, ValueError):  # A search.toml that can't be read hides nothing else here, and refuses the save.
        version = ""
    return {**backup.about(store.ROOT), "version": version}


def _second_folder(body: dict[str, Any]) -> dict[str, Any]:
    """Name the second folder, or none, and copy the newest backup there at once, so a folder that won't do says so now."""
    secondcopy.save(body)
    return _second_copy(body)


def _second_copy(body: dict[str, Any]) -> dict[str, Any]:
    """Copy the newest backup to the second folder."""
    secondcopy.send(store.ROOT, secondcopy.config())
    return _workspace_page()


def _meant_to_be_gone(body: dict[str, Any]) -> dict[str, Any]:
    """What you sent for a job isn't to be missed in the second folder's zip again, then the copy there made afresh."""
    secondcopy.meant_to_be_gone(store.ROOT, body.get("job"), body.get("folder"))
    return _second_copy(body)


def _tidy_page(done: dict[str, Any] | None = None) -> dict[str, Any]:
    """What a tidy of the applications folder would do now, with the version a save of its settings is based on, and what
    the one just made did."""
    with closing(connect()) as conn:
        if not IS_EXAMPLE:
            tidy.heal_quietly(conn)
        found = {} if IS_EXAMPLE else tidy.look(conn, load_config())
    return {**found, "demo": IS_EXAMPLE, "places": {"ready": places.READY, "in_progress": places.IN_PROGRESS, "archive": places.ARCHIVE,
            "old": places.OLD}, "version": _workspace_page()["version"], **({"done": done, "said": tidy.said(done)} if done else {})}


def _tidy(body: dict[str, Any]) -> dict[str, Any]:
    """Tidy the applications folder now, or save whether it's done by itself."""
    action, by_itself = body.get("action"), body.get("by_itself")
    unsaid = tidy.settings(load_config())["by_itself"] is None

    def save() -> None:
        options.save({"version": body.get("version"), "values": {tidy.BY_ITSELF: by_itself}}, where="under Workspace and backup")
    if action == "settings":
        if unsaid:
            raise ValueError("Look over the first list and press Tidy now first. Nothing was saved.")
        save()
        return _tidy_page()
    if action != "tidy":
        raise ValueError("Say what to tidy.")
    with closing(connect()) as conn:
        # The first list you say yes to settles whether the rest wait to be asked for, from the box beside the button.
        if unsaid and by_itself is not None:
            why = tidy.busy(conn)
            if why:
                raise ValueError(why)
            save()
        done = tidy.run(conn, load_config())
    return _tidy_page(done)


def _rescore_state() -> dict[str, Any]:
    """What Rescore now needs, under Your prospects in Roles you want and Where you'll work: what a rescore would change
    now, why it can't run if it can't, and when the latest pan started, since the next one rescores too."""
    with closing(connect()) as conn:
        why_not = tasks.refusal(conn, tasks.RESCORE)
        row = conn.execute("SELECT started_at FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        try:
            due: dict[str, Any] = discover.rescore_due(conn, load_config())
        except ValueError as err:
            due = {"error": f"Pyrite couldn't score your prospects with your settings ({err})."}
    return {"due": due, "why_not": why_not or "", "last_pan": row["started_at"] if row else None}


def _rescore_now(body: dict[str, Any]) -> dict[str, Any]:
    """Rescore now: copy data/pyrite.db into data/backups, as Back up now does, then score the prospects again as
    `pyrite rescore` does, and say what that did. Refused in the demo, and while any run is going, as an update is."""
    with closing(connect()) as conn:
        why_not = tasks.refusal(conn, tasks.RESCORE)  # Before waiting for a save, so a Claude call is named at once.
        if why_not:
            raise ValueError(why_not)
        if not STATE.settle(SETTLE_SECONDS):
            raise ValueError("Something you saved is still being worked on. Rescore once it's done.")
        result = tasks.rescore(conn, load_config())
    return {**result, "said": words.rescore(result), "backup": {**(result["backup"] or {}), "folder": backup.FOLDER.as_posix()},
            **_rescore_state()}


def _confirm_line(body: dict[str, Any]) -> dict[str, Any]:
    """Confirm a line of a blocked draft as honest (#417): it goes into facts.md under "Confirmed lines", where it lets
    that exact line through the title, role and win checks, and no other. Only a line the check blocks for one of them
    now, in the draft on disk, can be confirmed, and the line written is the one read from the draft, never text the
    page sent. It lets drafts say more, so it needs a code, as approving a term does, and a stale page is refused.

    Then the draft is checked again by itself, with the full assay, as Check again would (#525): it's ready only if it
    passes now, and otherwise blocked for what's left, which the answer says under "check". The other ready drafts
    are checked again quietly once the fact bank has the line (recheck_ready)."""
    if store.IS_EXAMPLE:
        raise ValueError("This is the demo, so no line can be confirmed. In your own workspace, this adds the line to "
                         "your fact bank as one you confirmed is honest.")
    if "generic" in body:
        return _confirm_generic_line(body)
    job_id, kind, line, based_on = body.get("job"), body.get("kind"), body.get("line"), body.get("based_on")
    if not isinstance(job_id, int) or isinstance(job_id, bool) or kind not in drafts.FILES or not isinstance(line, str):
        raise ValueError("Say which job, which document and which line to confirm.")
    if not isinstance(based_on, dict):
        raise ValueError("The request didn't say which version of facts.md it was based on.")
    # A stale page is refused before the check runs or a code is sent, so it costs neither.
    current = profile.read("facts")
    profile.refuse_stale({"facts": current}, based_on)
    cfg = load_config()
    with closing(connect()) as conn:
        try:
            job = get_job(conn, job_id)
        except store.JobNotFound as err:
            raise ValueError(str(err)) from None
        entry = _line_offered(drafts.confirmable(job, cfg).get(kind, []), line, body.get("where"), drafts.FILES[kind],
                              "Reload the job to see where its draft stands.")
        # Tied to where it sits: the same words under another role are another claim (#433).
        updated = confirmed.add(current, entry["text"], entry.get("where"))
        confirm.require({"facts": updated}, {"facts": current}, based_on, body.get("request_id"), body.get("code"))
        profile.write({"facts": updated}, based_on, f"Confirmed a line of the {job['company']} draft as honest")
        # The line itself goes last, after the section's name, where a run that stopped for it reads it back (#434).
        where = f", only where it sits ({entry['where']})," if entry.get("where") else ""
        log_event(conn, job_id, drafts.CONFIRMED, f"You confirmed this line of {drafts.FILES[kind]} as honest{where} and it went "
                                                  f"into facts.md under “{confirmed.TITLE}”: {entry['stored']}")
        conn.commit()
        check = _checked_after(conn, cfg, job_id, job["status"])
    return {"ok": True, "stored": entry["stored"], "facts_version": profile.version(profile.read("facts")), "check": check}


def _line_offered(offered: list[dict[str, Any]], line: str, where: Any, name: str, look: str) -> dict[str, Any]:
    """The line asked for, of the ones offered to confirm. The same words may stand at two places, each its own line to
    confirm (#433): the one asked for, by its place when the request names one."""
    entry = next((found for found in offered if found["text"] == line.strip()
                  and (not isinstance(where, str) or found.get("where") == where)), None)
    if entry is None:
        raise ValueError(f"That line isn't blocked for a title, a role or a win in {name} now, so there's nothing to confirm. {look}")
    if entry.get("refused"):
        raise ValueError(entry["refused"])
    return entry


def _confirm_generic_line(body: dict[str, Any]) -> dict[str, Any]:
    """The same for a line of a generic resume (#839), which has no job. It's confirmed as a generic resume's, so it clears
    no job's draft. Then the resume is checked again, and built if it passes."""
    from . import generic

    rel, line, based_on = body.get("generic"), body.get("line"), body.get("based_on")
    if not isinstance(rel, str) or body.get("kind") != "resume" or not isinstance(line, str) or not isinstance(based_on, dict):
        raise ValueError("Say which generic resume and which line to confirm.")
    current = profile.read("facts")
    profile.refuse_stale({"facts": current}, based_on)
    cfg = load_config()
    if rel not in [made["folder"] for made in generic.listing(cfg)]:
        raise ValueError("That generic resume isn't there now. Reload the page to see the ones there are.")
    entry = _line_offered(generic.confirmable(rel, cfg), line, body.get("where"), "resume.md", "Reload the page to see where it stands.")
    updated = confirmed.add(current, entry["text"], entry["where"])
    confirm.require({"facts": updated}, {"facts": current}, based_on, body.get("request_id"), body.get("code"))
    with closing(connect()) as conn:
        tasks.note_generic_confirmed(conn, entry["stored"])
        profile.write({"facts": updated}, based_on, "Confirmed a line of a generic resume as honest")
        conn.commit()
    report = generic.finish(cfg, rel)
    return {"ok": True, "stored": entry["stored"], "facts_version": profile.version(profile.read("facts")),
            "check": {"ok": report["ok"], "errors": report["errors"]}}


def _generic_made(generic) -> dict[str, Any]:
    """The generic resumes made, each blocked one with the lines of it you could confirm as honest, and what asking
    about one needs, as a job's panel has them (#839)."""
    cfg: dict[str, Any] | None = None
    try:
        cfg = load_config()
    except (OSError, ValueError):  # They're still listed, with no line offered: none can be checked.
        pass
    made = generic.listing(cfg)
    for item in made:
        item["confirmable"] = generic.confirmable(item["folder"], cfg) if cfg and item["verdict"] == "blocked" else []
    any_line = any(item["confirmable"] for item in made)
    return {"made": made, "facts_version": profile.version(profile.read("facts")) if any_line else "",
            "record_titles": list(profile.known_titles(cfg)) if cfg and any_line else [], "confirm_needs_code": confirm.asks()}


def _found_job(conn, job_id) -> dict[str, Any]:
    """A job as the panel shows it, for a request about its findings. Refuses one that isn't there or was sent, since
    what was sent is a record."""
    if not isinstance(job_id, int) or isinstance(job_id, bool) or not 0 < job_id < 2**63:
        raise ValueError("Say which job.")
    try:
        job = job_dict(get_job(conn, job_id))
    except store.JobNotFound as err:
        raise ValueError(str(err)) from None
    if job["applied_at"]:
        raise ValueError("This draft was sent, so what the assay found in it is a record and can't be changed.")
    return job


def _allow_finding(body: dict[str, Any]) -> dict[str, Any]:
    """Allow a finding under Worth a look, with your reason: it's listed under Allowed by you instead, here and, when it
    quotes its line, in every draft with that line (allowed.py). Only a warning the draft has now can be. It lets
    nothing past a block, so it asks for no code."""
    if store.IS_EXAMPLE:
        raise ValueError("This is the demo, so nothing can be allowed. In your own workspace, this keeps your reason and stops asking.")
    finding = body.get("finding")
    with closing(connect()) as conn:
        job = _found_job(conn, body.get("job"))
        result = job["check_result"] or {}
        if finding in (result.get("errors") or []):
            raise ValueError("That finding blocks this draft, so it can't be allowed: confirm the line, add the fact, approve the term or change the draft.")
        if not isinstance(finding, str) or finding not in [*(result.get("warnings") or []), *(row["finding"] for row in result.get("allowed") or [])]:
            raise ValueError("The assay doesn't ask about that in this draft now. Reload the job to see where it stands.")
        row = allowed.allow(job["id"], finding, body.get("reason"))
        holds = "every draft with this line" if row["everywhere"] else "this draft"
        log_event(conn, job["id"], allowed.EVENT, f"You allowed this in {holds}: {finding} Your reason: {row['reason']}")
        conn.commit()
    return {"ok": True, "everywhere": row["everywhere"]}


def _stop_allowing(body: dict[str, Any]) -> dict[str, Any]:
    """Ask about a finding you allowed again, wherever it held."""
    if store.IS_EXAMPLE:
        raise ValueError("This is the demo, so nothing can be allowed or stopped.")
    finding = body.get("finding")
    with closing(connect()) as conn:
        job = _found_job(conn, body.get("job"))
        if not isinstance(finding, str) or not allowed.stop(job["id"], finding):
            raise ValueError("That finding isn't allowed now. Reload the job to see where it stands.")
        log_event(conn, job["id"], allowed.STOPPED, f"You stopped allowing this: {finding}")
        conn.commit()
    return {"ok": True}


def _approve_term(body: dict[str, Any]) -> dict[str, Any]:
    """Approve one term a draft's findings ask about, from its panel, with your reason: both go into approved-terms.txt,
    the reason as a note the assay leaves out. It holds for every draft, so it needs a code, as approving one on Blocked
    words does. Then this draft is checked again, as confirming a line does (#525), and the other ready ones with it, for as
    long as a save can wait. The rest follow in a worker, as after a new fact (#900)."""
    if store.IS_EXAMPLE:
        raise ValueError("This is the demo, so no term can be approved. In your own workspace, this adds it to your approved terms.")
    term, terms_file = body.get("term"), checks.ROOT / profile.FILES["terms"]
    cfg = load_config()
    with closing(connect()) as conn:
        job = _found_job(conn, body.get("job"))
        if not isinstance(term, str) or term not in drafts.terms_asked(job["check_result"]):
            raise ValueError("The assay doesn't ask about that term in this draft now. Reload the job to see where it stands.")
        reason = allowed.why(body.get("reason"))
        current = profile.read("terms")
        based_on = {"terms": profile.version(current)}
        note = f"Approved from a draft on {date.today().isoformat()}: {reason}"
        updated = blocked.approve_noted(current, term, note)
        confirm.require({"terms": updated}, {"terms": current}, based_on, body.get("request_id"), body.get("code"))
        before = terms_file.read_bytes() if terms_file.exists() else None
        profile.write({"terms": updated}, based_on, f"Approved {term} from the {job['company']} draft: {reason}")
        log_event(conn, job["id"], blocked.APPROVED, f"You approved {term} for every draft. Your reason: {reason}")
        conn.commit()
        check = _checked_after(conn, cfg, job["id"], job["status"])
        rechecked = None
        with suppress(Exception):  # As recheck_ready: one that can't finish leaves the drafts marked changed.
            rechecked = recheck_after_facts(conn, cfg, before, profile.FILES["terms"], seconds=SAVE_SECONDS)
            if rechecked and rechecked.get("left"):
                recheck.hand_over(conn, cfg)
    return {"ok": True, "check": check, "rechecked": rechecked}


def _checked_after(conn, cfg: dict[str, Any], job_id: int, status: str) -> dict[str, Any] | None:
    """What checking a draft again found, once a line in it was confirmed or a term approved, or None for one being
    written, which that run checks when it's done, as Check again says. That's no try at the draft, so one still blocked
    uses none of the daily run's tries, which Check again's do."""
    if status in RECHECKABLE:
        with suppress(drafthold.Held), drafthold.holding(conn, job_id, drafthold.CHECK, lambda: refresh.rewriting(conn, job_id)):
            report = finish_job(conn, cfg, job_id, count_try=False)
            return {"ok": report["ok"], "errors": report["errors"]}
    return None


def _facts_bytes() -> bytes | None:
    """facts.md as it is on disk, before a save that may change it, or None when it isn't there or can't be read."""
    path = checks.ROOT / checks.FACTS_FILE
    try:
        return path.read_bytes() if path.exists() else None
    except OSError:
        return None


# How long a save that added a fact waits for the ready drafts to be checked again. The rest follow in a worker (#813).
SAVE_SECONDS = 1.5


def recheck_ready(before: bytes | None) -> dict[str, Any] | None:
    """After a save from the Profile tab or the job panel, check the ready drafts again quietly if it only added lines
    to facts.md, as pipeline.recheck_after_facts() does, and say how many were checked, which no longer pass, and how many
    are `left` to a worker once SAVE_SECONDS have gone. None when facts.md wasn't only added to, which leaves every ready
    draft marked as changed, as any other change does. A check that can't finish leaves them marked too: the save itself
    went through."""
    if store.IS_EXAMPLE or _facts_bytes() == before:
        return None
    try:
        with closing(connect()) as conn:
            cfg = load_config()
            found = recheck_after_facts(conn, cfg, before, seconds=SAVE_SECONDS)
            if found and found.get("left"):
                recheck.hand_over(conn, cfg)
            return found
    except Exception as err:  # Anything here only leaves the drafts marked "Changed since checked", as before.
        _kept(err)
        return None


def _ai_usage_page(conn, cfg: dict[str, Any]) -> dict[str, Any]:
    """What Profile › AI usage review shows: the review and its lines, the evidence, what [ai_usage] names, and the latest
    run, with why one can't start now, if it can't."""
    from . import aiusage

    return {**aiusage.state(cfg), "settings": aiusage.settings(cfg), "run": tasks.latest(conn).get(tasks.AI_USAGE),
            "not_ready": tasks.not_ready(tasks.AI_USAGE), "refusal": tasks.refusal(conn, tasks.AI_USAGE)}


def _profile_code(body: dict[str, Any]) -> dict[str, Any]:
    """Send a waiting change's code again, or give up on it."""
    if body.get("action") == "resend":
        return confirm.resend(body.get("request_id"))
    if body.get("action") == "cancel":
        confirm.cancel(body.get("request_id"))
        return {"ok": True}
    raise ValueError("Ask to resend or cancel a code.")


# Saves that change the profile, and the drafts that show what one would do. Each refuses a stale form, and any save
# that loosens a check asks for a code first.
PROFILE_WRITES = {
    "/api/profile/draft": _draft_profile,
    "/api/profile/import-resume": _import_resume,
    "/api/profile/resume-offer": _resume_offer,
    "/api/settings": _save_settings,
    "/api/settings/options": _save_options,
    "/api/settings/schedule": _change_schedule,
    "/api/settings/pause": lambda body: _pause(body),
    "/api/settings/local-taxes": lambda body: options.save_local_taxes(body),
    "/api/settings/local-taxes/research": lambda body: options.research_local_taxes(body),
    "/api/settings/dealbreakers": _save_dealbreakers,
    "/api/settings/dealbreakers/preview": _preview_dealbreakers,
    "/api/facts": _save_facts,
    "/api/facts/confirm-line": _confirm_line,
    "/api/profile": _save_profile,
    "/api/profile/put-back": _put_back,
    "/api/profile/code": _profile_code,
    "/api/profile/backup": _back_up,
    "/api/profile/backup/folder": _second_folder,
    "/api/profile/backup/second": _second_copy,
    "/api/profile/backup/gone": _meant_to_be_gone,
    "/api/profile/backup/there": lambda body: {"copies": secondcopy.there(secondcopy.config())},
    "/api/profile/rescore": _rescore_now,
    "/api/profile/tidy": _tidy,
    "/api/gaps": _gap_question,
    "/api/gaps/chat": _gap_chat,
    "/api/offlimits/review": _offlimits_review,
    "/api/blocked-terms": _blocked_term,
    "/api/blocked-terms/approve": _approve_term,
    "/api/findings/allow": _allow_finding,
    "/api/findings/stop": _stop_allowing,
    "/api/profile/suggest-facts": _suggest_facts,
    "/api/profile/suggest-picks": _suggest_picks,
    "/api/work-search/rule": worksearch.save_rule,
}


class DashboardServer(ThreadingHTTPServer):
    """The dashboard's server, which won't share its port.

    HTTPServer turns on SO_REUSEADDR. On Windows that lets a second process listen on a port that's already taken, so a
    second dashboard would start without complaint and requests would go to either one. Any other program on this
    machine could do the same to answer in the dashboard's place. Windows gets an exclusive port instead, and elsewhere
    SO_REUSEADDR only lets a restart reuse the port of one that just closed.
    """
    allow_reuse_address = sys.platform != "win32"
    # Set once an update has moved the code, or setup has made a workspace, so serve() starts a new dashboard after
    # this one stops.
    restarting = False
    # Why, when it isn't an update or setup, as "pyrite-….db was put back".
    restart_reason = ""
    # The workspace setup just made, which the new dashboard opens. None to open the one this one has.
    restart_home: Path | None = None

    def restart_soon(self, home: Path | None = None) -> None:
        """Stop serving, from another thread, since the one serving can't wait for itself, and come back on the new
        code, or on the workspace `home` that setup just made."""
        self.restarting = True
        self.restart_home = home
        threading.Thread(target=self.shutdown, daemon=True).start()

    def stop_soon(self) -> None:
        """Stop serving, from another thread, and don't come back: the page's Stop the dashboard."""
        self.restarting = False
        threading.Thread(target=self.shutdown, daemon=True).start()

    def server_bind(self) -> None:
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def make_server(port: int) -> DashboardServer:
    try:
        return DashboardServer(("127.0.0.1", port), Handler)
    except OverflowError:
        raise SystemExit(f"{port} isn't a port: a port is a number from 1 to 65535. Pick one with --port.") from None
    except OSError as err:
        raise SystemExit(f"Port {port} is already in use, so the dashboard didn't start ({err.strerror or err}).\n"
                         f"If Pyrite is already running, open http://127.0.0.1:{port}. Otherwise pick another port with --port.") from None


def serve(port: int = 8787, open_browser: bool = False) -> None:
    """Serve the dashboard until Ctrl+C. The link with the key is printed, and with `open_browser`, as `pyrite demo`
    asks, opened in the browser too, from a thread of its own once the port is taken, so a browser that waits for the
    page gets it."""
    # First, as the code it notes is what this process has just loaded.
    update.remember_start()
    if not IS_EXAMPLE:
        update.clear_trials()
    try:
        with closing(connect()) as conn:
            if not IS_EXAMPLE:
                tidy.heal_quietly(conn)
    except store.Unusable as err:  # The page says so too, and is where a copy is put back, so it opens all the same (#797).
        print(f"{err}\nThe dashboard opens all the same, to put a copy back.", file=sys.stderr, flush=True)
    server = make_server(port)
    STATE.warm()
    link = dashkey.link(launch.url(port))
    # Spelled out first, since a backslash can't go inside an f-string's braces before Python 3.12.
    first = "It should open in your browser now. If it doesn't, open" if open_browser else "Open"
    print(f"Pyrite: {link}\n{first} that link in your browser: it carries the dashboard's key. The dashboard runs while "
          "this window is open, and Ctrl+C stops it.", flush=True)
    stop = threading.Event()
    if not IS_EXAMPLE:
        notify.remove_old_codes()
        threading.Thread(target=_auto_updates, args=(server, stop), name="pyrite-auto-update", daemon=True).start()
        threading.Thread(target=_health_watch, args=(stop,), name="pyrite-health", daemon=True).start()
    if open_browser:
        # Beside the server, never before it: a console browser, or one named in BROWSER, runs until it's closed, and
        # would wait for a page this thread can't serve until the browser returns.
        threading.Thread(target=webbrowser.open, args=(link,), name="pyrite-browser", daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        # Ctrl+C is how a dashboard started by hand is meant to stop, so it isn't an error worth a traceback.
        print("Stopped.", flush=True)
    finally:
        stop.set()
        server.server_close()
        claude_code.end_calls()
    # Only an update or setup sets it, and only to True. Anything else standing in for a server must never start a dashboard.
    if server.restarting is True:
        home = server.restart_home if isinstance(server.restart_home, Path) else None
        reason = server.restart_reason if isinstance(server.restart_reason, str) else ""
        print(f"Your workspace is made at {home}, so the dashboard is starting again on it." if home else
              f"{reason}, so the dashboard is starting again." if reason else
              "Pyrite was updated, so the dashboard is starting again on the new code.", flush=True)
        if launch.supervised():
            try:
                launch.replace(port, home)  # Under systemd, the new dashboard takes this process's place, and the unit's.
            except OSError as err:
                # A dashboard started apart would be ended with the unit, so stop with an error, which systemd's
                # Restart=on-failure answers by starting the unit again.
                print(f"It couldn't start again ({err}), so systemd starts it again in a few seconds.", flush=True)
                raise SystemExit(1) from err
        if launch.restart(port, home):
            print(f"It's running in the background at {launch.url(port)}, and keeps going after this window closes.", flush=True)
        else:
            print(f"It didn't come back on port {port}. Run `pyrite open` to start it, or `pyrite serve` to see why not.",
                  flush=True)
