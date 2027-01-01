"""The page's state: what the dashboard shows, worked out from the workspace each time it's asked for.

`build_state()` gives every job as the page draws it, the counts, the to-do list, the sources, the latest field report
and the runs under way. server.py answers the page with it, and this module never imports server.py.
"""
import functools
import hashlib
import json
import re
import shutil
import statistics
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from . import (
    allowed,
    calllimit,
    checks,
    claude_code,
    companies,
    deadline,
    dealbreakers,
    discover,
    doctor,
    drafts,
    gaps,
    guide,
    health,
    inbox,
    interviews,
    mail,
    manages,
    mapped,
    moving,
    nearby,
    offers,
    options,
    outcomes,
    outreach,
    pay,
    prep,
    prices,
    profile,
    quality,
    recheck,
    recorded_twice,
    refresh,
    relocate,
    sends,
    signals,
    signin,
    spend,
    store,
    tasks,
    tracking,
    whyfailed,
    words,
    worksearch,
)
from . import score as scoring
from .discover import ghost_after_days, ghosting, last_full_sweep, waiting_on_gone
from .pipeline import (
    JUDGE_SAID,
    JUDGED_SKIP,
    PLACE_SAID,
    build_trouble,
    changed_said,
    changed_since_check,
    edited_by_hand,
    fit_disagreement,
    judge_skip,
    near_places,
    no_posting,
    no_posting_said,
    place_now,
    read_first,
    send_order,
    send_reasons,
    tailor_line,
    worth_a_look,
    worth_judging,
    written_last,
    yours_to_judge,
)
from .postings import safe_url
from .store import (
    ACTIVE,
    DEFAULT_FIX_ATTEMPTS,
    IS_EXAMPLE,
    ROOT,
    STATUSES,
    TODO_BLOCKED,
    TODO_CLOSING,
    TODO_DUE,
    TODO_FIX,
    TODO_JUDGE,
    TODO_LATER,
    TODO_SEND,
    TODO_SETUP,
    TODO_URGENT,
    fix_attempts,
    job_dict,
    possible_replies,
    quiet_days_since,
    sent_changes,
    shorten,
)
from .util import employer_key

# Where setup suggests making your workspace: beside the code folder, as docs/setup.md does.
SETUP_FOLDER = "my-job-search"

# What a possible reply looks like, from `mailtext.reply_kind`, as the to-do list says it. A receipt is never listed.
REPLY_LOOKS = {"rejection": "Looks like a rejection", "response": "Looks like a response"}

# Logged the first time you open a prospect, so the Prospects tab can show what you haven't looked at yet.
SEEN = "seen"
# Jobs that haven't gone out, and so the statuses Pass can be undone back to. Anything further along is Reopen's job.
NOT_SENT = ("new", "shortlisted", "needs_fix", "ready")
CLOSED_STATUSES = tuple(status for status in STATUSES if status not in ACTIVE)
DEFAULT_MAX_PER_COMPANY = 3
# How alike two titles at one company must be to count as the same job, such as a second requisition of it.
SAME_TITLE = 0.9
# Days. A deadline this close is urgent: first on the to-do list. One within [run] decide_days is on it.
SOON = 2
# How many of the drafts To do lists under Send start open. It lists every one, in the order to send them (#525).
SEND_LISTED = 5
# A to-do item shows the start of a long fit reason. The job panel has all of it.
ORDER_REASON = 200
# Days after applying when a short note to the hiring manager is due, until one is logged.
REACH_OUT_DAYS = range(1, 4)


def _stale_sign_off(folder: Path, cfg: dict[str, Any]) -> dict[str, str]:
    """The letter in a folder, with the name it signs off as, when that isn't your name as it is now."""
    try:
        signed = checks.signature((folder / "cover-letter.md").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return {}
    name = str(cfg["candidate"]["name"])
    return {"cover-letter.md": signed} if signed is not None and not checks.signs_as(signed, name) else {}


def _enrich(row, cfg: dict[str, Any], today: str, include_description: bool = False, swept_at: str | None = None,
            context: signals.Context | None = None) -> dict[str, Any]:
    """One job as the page shows it. `context` is what judging pay and rarity needs to know about the other jobs:
    without it, those two are left out."""
    job = job_dict(row, include_description)
    job["days_since_applied"] = quiet_days_since(job["applied_at"] and (job["applied_day"] or job["applied_at"]))
    job["days_in_status"] = quiet_days_since(job["status_changed_at"])
    job["follow_up_due"] = bool(job["next_action_date"] and job["next_action_date"] <= today)
    job["url"] = safe_url(job["url"])
    job["changed_since_check"] = _changed_since_check(job, cfg)
    job["changed_said"] = changed_said(job["changed_since_check"])
    # A draft that still opens with your name from before you changed it can't pass Check again, which doesn't change
    # drafts, so the Ready desk says what to do instead (#364).
    job["stale_name"] = checks.stale_names(ROOT / job["app_folder"], cfg) if job["changed_since_check"] else {}
    # And a letter signed with it, which the desk names too, or changing only the "# " line still fails (#409).
    job["stale_sign_off"] = _stale_sign_off(ROOT / job["app_folder"], cfg) if job["changed_since_check"] else {}
    # And a contact line from before a change, which Check again can't pass for the same reason (#429).
    job["stale_contact"] = checks.stale_contacts(ROOT / job["app_folder"], cfg) if job["changed_since_check"] else {}
    # And the company or title the job had when it was checked, which only a change to the draft takes out (#782).
    job["stale_job"] = checks.renamed(ROOT / job["app_folder"], cfg, job["check_result"], job) if job["changed_since_check"] else []
    # The lines you confirmed as honest that a ready draft holds, which I applied's question names, here and on the
    # Ready desk (#596).
    job["confirmed_in_draft"] = drafts.confirmed_in(job, cfg)
    # Once sent, the documents are a record, not a draft: nothing rebuilds or refreshes them.
    job["frozen"] = bool(job["applied_at"])
    job["verdict"] = "" if job["frozen"] else _verdict_key(job["check_result"], job["confirmed_in_draft"])
    if job["frozen"]:
        job["check_result"] = checks.as_sent(job["check_result"])
    # The terms its findings ask about, each of which approving clears, and which warnings quote their whole line, so that
    # allowing one holds for that line in every draft (allowed.py).
    result = job["check_result"] or {}
    job["terms_asked"] = [] if job["frozen"] else drafts.terms_asked(result)
    job["warns_of_line"] = [allowed.quotes_line(finding) for finding in result.get("warnings") or []]
    # Which drafter built the documents is worth a word only when it's an older one.
    job["older_drafter"] = checks.older_drafters(job["check_result"])
    # Being tailored lists a blocked draft's findings, so each number and term one lists is on its line there too (#531).
    if job["status"] == "needs_fix" and not job["frozen"]:
        job["check_where"] = drafts.check_where(drafts.texts(job), job["check_result"])
    changed, acknowledged = sent_changes(row) if job["frozen"] else ([], False)
    job["changed_after_sending"] = [] if acknowledged else changed
    # Changes you've said are fine, or a draft you said isn't the copy you sent (#703).
    # They show again, as changed_after_sending, if the folder changes after that.
    job["acknowledged_changes"] = changed if acknowledged else []
    # A copy already in sent/ that nothing recorded: you may have applied before an older database was put back (#694).
    job["kept_copy"] = store.kept_copy(row)
    job["kept_on"] = store.kept_on(row) if job["kept_copy"] else ""  # The day I applied will record, when it isn't today.
    job["sent_files"] = [p.relative_to(ROOT).as_posix() for p in store.sent_on_record(row)] if job["frozen"] else []
    # The whole row, because priority reads the description even when the page isn't sent it.
    job.update(scoring.freshness(dict(row), cfg, date.fromisoformat(today), swept_at))
    # The deadline, pay, skills' ages and rarity, with what pay and rarity add to the priority.
    context = context or signals.alone(cfg, date.fromisoformat(today))
    signals.apply(job, signals.read(dict(row), cfg, context, ROOT / job["app_folder"] if job["app_folder"] else None))
    place_now(job, row, cfg, context)  # A draft's place as today's rules read it, before anything is said of it.
    # Miles from home to the nearest place it names, once home is set and the Census list is here. None for a remote
    # role, which names no place to measure, and for a place the list doesn't have.
    job["miles"] = scoring.miles(job["location"], job["location_kind"], cfg)
    job["near_place"] = scoring.near_place(job["location"], job["location_kind"], cfg)
    # The places it lists, nearest first, and the states they're in, for its row and Hide places on Prospects.
    if job["status"] == "new":
        job["places"] = mapped.nearest_first(nearby.places_named(job["location"] or ""), cfg)
    # And the towns the map draws it at, for a prospect and for one still in hand.
    if job["status"] in ACTIVE:
        job["map"] = mapped.drawn(job["location"], job["location_kind"], cfg)
    # Whether it manages people, a product or program, or neither, which its track doesn't say.
    job["manages"] = manages.read(row["title"], row["description"])
    job["no_posting"] = no_posting(row) if job["status"] in NOT_SENT else ""
    if job["no_posting"] in ("posting", "changed"):  # The last check may have been of another text than it has now.
        job["check_result"] = {**job["check_result"], "errors": [no_posting_said(job["no_posting"], job["check_result"])]}
    job["no_text"] = not (row["description"] or "").strip()
    # What the notes say of a minimum the posting states and you don't meet, for a draft's line on Ready to send (#944).
    job["unmet_minimum"] = gaps.unmet_in(ROOT / job["app_folder"]) if job["status"] == "ready" and job["app_folder"] else ""
    job["flags"] = scoring.flags_now(job["flags"], row["title"], row["description"], cfg)
    # The posting's own sentence behind each flag, which the page isn't sent the posting to find.
    job["flag_quotes"] = scoring.flag_quotes(job["flags"], row["title"], row["description"], cfg)
    job["flag_points"] = scoring.flag_points(job["flags"], cfg)
    job["flag_warns"] = dealbreakers.warning_flags(job["flags"], cfg)
    # Your [dealbreakers], for a job a run could still judge or write. Past that they hold nothing back.
    job["dealbreakers"] = (dealbreakers.check(job, cfg, row["description"])
                           if job["status"] in dealbreakers.STATUSES and not job["applied_at"] else [])
    if job["status"] not in NOT_SENT:
        job["blockers"], job["decide_soon"] = [], False
    return job


def _verdict_key(result: dict[str, Any] | None, confirmed: list[str]) -> str:
    """What the assay's last check says of a draft, as a few letters: whether it passed, what it found, and the lines you
    confirmed that it holds. The page sends it back with I applied, and draws an open job again when it's another (#667).
    The same said again, by a check that ran since, is the same verdict."""
    if not result:
        return ""
    said = [bool(result.get("ok")), result.get("errors") or [], result.get("warnings") or [], confirmed]
    return hashlib.sha256(json.dumps(said).encode()).hexdigest()[:16]


def _changed_since_check(job: dict[str, Any], cfg: dict[str, Any]) -> list[str]:
    """Files that changed after the fact checker passed a draft you haven't sent, as the run's field report counts them."""
    return changed_since_check(job, cfg, ROOT)


def _scam_alerts(alerts: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    """The latest open scam warning that names each job's company, by job id: one that may be a real background check only
    where there's no other."""
    by_job: dict[int, dict[str, Any]] = {}
    for alert in sorted(alerts, key=lambda alert: bool(alert["check"])):
        if alert["job_id"] is not None:
            by_job.setdefault(alert["job_id"], alert)
    return by_job


def _title_key(title: str) -> str:
    words = re.findall(r"[a-z0-9]+", (title or "").lower())
    return " ".join("senior" if w == "sr" else w for w in words)


def _applied_by_company(conn) -> dict[str, list[dict[str, Any]]]:
    """Every application sent so far, grouped by employer, oldest first."""
    history: dict[str, list[dict[str, Any]]] = {}
    for row in conn.execute(f"SELECT id, company, title, applied_at, applied_day FROM jobs WHERE {store.SENT} ORDER BY applied_at"):
        history.setdefault(outcomes.company_key(row["company"]), []).append(dict(row))
    return history


def _attach_history(job: dict[str, Any], history: dict[str, Any], limit: int, keen: frozenset[str] = frozenset()) -> None:
    """How many times you've applied to this employer, whether that's over your limit, and whether one of them was this
    same job under another listing. An employer in `keen` has shown it's interested in you, so no number is too many."""
    sent = [a for a in history.get(outcomes.company_key(job["company"]), []) if a["id"] != job["id"]]
    job["applied_here"] = len(sent)
    job["company_limit"] = limit
    job["over_limit"] = len(sent) >= limit and outcomes.company_key(job["company"]) not in keen
    same = None
    if not job["applied_at"]:
        title = _title_key(job["title"])
        same = next((a for a in reversed(sent) if SequenceMatcher(None, _title_key(a["title"]), title).ratio() >= SAME_TITLE), None)
    job["same_title_applied"] = {key: same[key] for key in ("id", "title", "applied_at", "applied_day")} if same else None


def _closing_notes(conn) -> dict[int, str]:
    """For each closed job, the note on the status change that closed it, by job id: why it was passed, rejected or let
    go, as given then. The fit reason is the case for applying, which says nothing about why it ended. A board check logs
    no status when it closes one, only that the posting came down."""
    marks = ", ".join("?" * len(CLOSED_STATUSES))
    rows = conn.execute(
        f"""SELECT e.job_id, e.detail FROM events e JOIN jobs j ON j.id = e.job_id
            WHERE j.status IN ({marks}) AND (e.kind = j.status OR (j.status = 'closed' AND e.kind = 'posting_down'))
            ORDER BY e.id""", CLOSED_STATUSES)
    # The latest wins, since a job can close, be reopened and close again.
    notes = {job_id: detail or "" for job_id, detail in rows}
    return notes | {job_id: words.left_out_by(reason) for job_id, reason in
                    conn.execute("SELECT id, left_out FROM jobs WHERE left_out IS NOT NULL")}


def _deadline_text(job: dict[str, Any]) -> str:
    """When a job's posting stops taking applications, for To do, with the later day it gives beside that, where it does."""
    if job["days_to_deadline"] is None or job.get("deadline_hint"):  # Beside a date, only a word that it's closed.
        return (job.get("deadline_hint") or {}).get("text", "")
    if not job.get("deadline_later"):
        return _first_day_text(job)
    first, later = deadline.label(job["deadline"]), deadline.label(job["deadline_later"])
    if deadline.both_gone(job):
        return f"It took applications until {first}, then until {later}, and both have passed{_kept_or_check(job)}"
    if job["days_to_deadline"] < 0:
        was = f"Its deadline was {first}" if job.get("deadline_put_off") else f"It took applications at least until {first}"
        return f"{was}, and it also says it takes applications until {later}."
    return f"{_first_day_text(job)} It also says it takes applications until {later}."


def _kept_or_check(job: dict[str, Any]) -> str:
    """What follows a closing date gone by: why the job is still here (discover.kept_past), or to look for yourself."""
    return f". {job['kept_past']}" if job.get("kept_past") else ": check the posting is still open."


def _first_day_text(job: dict[str, Any]) -> str:
    days = job["days_to_deadline"]
    label = deadline.label(job["deadline"])
    if days < 0 and not job.get("deadline_firm", True) and not job.get("deadline_gone"):
        return f"It took applications at least until {label}, so it may close any day."
    if days < 0:
        return f"Its stated deadline, {label}, has passed{_kept_or_check(job)}"
    if not job.get("deadline_firm", True):
        # A floor, such as a priority date, isn't when it closes: it may stay open after it.
        when = "today" if days == 0 else "tomorrow" if days == 1 else f"in {days} days"
        return f"It takes applications at least until {label}, {when}: a floor, not a closing date."
    if days == 0:
        return f"Apply today: the posting gives {label}."
    if days == 1:
        return f"Apply by tomorrow, {label}."
    return f"Apply by {label}, in {days} days."


def _history_text(job: dict[str, Any]) -> str:
    same = job.get("same_title_applied")
    if same:
        sent = store.day_applied(same)
        return f"You applied for {same['title']} here on {sent:%b} {sent.day}: this may be another listing of it."
    if job.get("over_limit"):
        return f"You've already applied here {job['applied_here']} times."
    return ""


def _blocked_words(job: dict[str, Any], fix_limit: int) -> str:
    """To do's words for a blocked draft: the step, in the words of its main button, then why (drafts.step_now, #636),
    then what the daily run won't do about it, when it won't."""
    if job.get("refreshing"):
        return "Claude is rewriting it now, and it's checked again when that's done."
    if job.get("queue_skip") == "build":
        return "Open it to see why its documents couldn't be built, then Check again. The daily run leaves it to you."
    if job.get("queue_skip") == "edited":
        # The run won't write over an edit of yours (#569).
        return _joined(job["blocked_step"], "The daily run leaves your edit alone.")
    if job.get("queue_skip") == "check":
        return _joined(job["blocked_step"], "The fact check was updated, so the daily run leaves it until it's been checked again.")
    if job.get("fix_attempts", 0) >= fix_limit:
        return _joined(job["blocked_step"], "The daily run has stopped retrying it.")
    return job["blocked_step"]


def _outside(job: dict[str, Any]) -> str:
    """To do's words for a draft whose posting is outside your area, with the place, or nothing."""
    return f"{scoring.ELSEWHERE_FLAG}: {shorten(job['location'], PLACE_SAID)}." if scoring.ELSEWHERE_FLAG in job["flags"] and job["location"] else ""


def _joined(*parts: str) -> str:
    return " ".join(part for part in parts if part)


def _replies(conn) -> dict[int, dict[str, Any]]:
    """The mail to show on each job, with whether an interview there is logged, when mail with no label may be a no, and
    whether To do lists it. For an offer you took that's until the day you start, and the job shows it until
    `inbox.offer_mail_ends`."""
    found, talked = possible_replies(conn), interviews.interviewed(conn, booked=True)
    if not found:
        return {}
    today, over, started = date.today(), set(), set()
    for row in conn.execute("SELECT * FROM jobs WHERE status = ?", (offers.ACCEPTED,)):
        if row["id"] not in found:
            continue
        if (ends := inbox.offer_mail_ends(row)) and ends < today:
            over.add(row["id"])
        elif (first := offers.starts(row)) and first < today:
            started.add(row["id"])
    found = {job_id: reply for job_id, reply in found.items() if job_id not in over}
    named = {row["id"]: {**dict(row), "interviewed": row["id"] in talked} for row in conn.execute(
        f"SELECT id, company, title, applied_at, applied_day FROM jobs WHERE id IN ({', '.join('?' * len(found))}) ORDER BY id", tuple(found))}
    on: dict[str, list[dict[str, Any]]] = {}  # The jobs each email waits on, those with an interview first.
    for job_id in sorted(found, key=lambda job_id: (job_id not in talked, job_id)):
        for message in found[job_id]["waiting"]:
            on.setdefault(message["detail"], []).append(named[job_id])

    def with_others(job_id, message):
        return {**message, "also": [job for job in on[message["detail"]] if job["id"] != job_id]}
    return {job_id: {**with_others(job_id, reply), "interviewed": job_id in talked, "job": named[job_id], "to_do": job_id not in started,
                     "shared": sum(len(on[message["detail"]]) > 1 for message in reply["waiting"]),
                     "waiting": [with_others(job_id, message) for message in reply["waiting"]]} for job_id, reply in found.items()}


def _says_soon(line: str, today: date) -> bool:
    """Whether the subject of an email's timeline line has a day or a time soon in it."""
    try:
        sent = store.local_day(store.reply_date(line).replace(" UTC", "+00:00"))
    except ValueError:  # An old line without its date.
        return False
    return inbox.soon(inbox.subject_of(line), sent, today)


def _reply_orders(replies: dict[int, dict[str, Any]], today: date) -> list[dict[str, Any]]:
    """Each email that may be a reply, once, with every job it still waits on: what has a day or a time soon in its subject, then
    what reads as an answer or may be about a job you've interviewed for, then the rest, then what has no label and a mailing's
    subject, each newest first. Pyrite never picks which of several it's about. Mail that is only about a job you've started at
    isn't here."""
    emails: dict[str, dict[str, Any]] = {}
    for reply in replies.values():
        if not reply["to_do"]:
            continue
        for message in reply["waiting"]:
            if message["detail"] not in emails:
                jobs = [job for job in (reply["job"], *message["also"])]
                emails[message["detail"]] = {**message, "jobs": sorted(jobs, key=lambda job: (not job["interviewed"], job["id"]))}

    def place(one):
        mailing = not one["kind"] and inbox.has_a_mailings_subject(inbox.subject_of(one["detail"]), one["jobs"])
        first = 0 if mailing else 3 if _says_soon(one["detail"], today) else 2 if one["kind"] else 1 + one["jobs"][0]["interviewed"]
        return first, store.reply_date(one["detail"])
    orders = []
    for mail_ in sorted(emails.values(), key=place, reverse=True):
        jobs, looks = mail_["jobs"], REPLY_LOOKS.get(mail_["kind"], "")
        one = jobs[0] if len(jobs) == 1 else None
        at = list({employer_key(job["company"]): job["company"] for job in jobs}.values())
        who = f"{', '.join(at[:-1])} or {at[-1]}" if 1 < len(at) < 4 else at[0] if len(at) == 1 else f"{len(at)} employers"
        orders.append({"rank": TODO_URGENT, "kind": "Possible reply", "job_id": one["id"] if one else None, "drawer": "overview",
                       "text": f"{one['company']}: {one['title']}" if one else f"{who}: may be about {len(jobs)} jobs",
                       "detail": _joined(looks and f"{looks}.", mail_["detail"]), "reply": mail_["detail"], "jobs": jobs,
                       "reply_kind": mail_["kind"], "mail_text": mail_["excerpt"]})
    return orders


def _mention_orders(mentions: dict[str, list[int]], jobs: list[dict[str, Any]], today: date) -> list[dict[str, Any]]:
    """Each email that may be about an application and couldn't be matched to one, once, by its sender and subject. They go last,
    but for one with a day or a time soon in its subject, which is among what's urgent."""
    by_id, orders = {job["id"]: job for job in jobs}, []
    for line, ids in mentions.items():
        about = [{key: by_id[number][key] for key in ("id", "company", "title", "applied_at")} for number in ids if number in by_id]
        if not about:
            continue
        names = list(dict.fromkeys(job["company"] for job in about))
        orders.append({"rank": TODO_URGENT if _says_soon(line, today) else TODO_LATER, "kind": "Other mail", "drawer": "overview",
                       "job_id": about[0]["id"] if len(about) == 1 else None,
                       "text": f"May be about {about[0]['company']}: {about[0]['title']}" if len(about) == 1
                       else f"May be about {' or '.join(names) if len(names) < 4 else f'{len(names)} employers'}",
                       "detail": line, "reply": line, "jobs": about})
    return orders


def _scam_orders(marked: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What postings you haven't sent say that a scam would: one item for each sentence an employer's postings share, since
    a notice of recruitment fraud is on every one. What only may be a scam's word goes last (quality.MAYBE)."""
    alike: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for job in marked:
        alike.setdefault((employer_key(job["company"]), job["scam_said"]), []).append(job)
    orders = []
    for (_, said), jobs in alike.items():
        one, many = jobs[0], len(jobs) > 1
        orders.append({"rank": TODO_URGENT if any(quality.sure(job["scam_signs"]) for job in jobs) else TODO_LATER, "kind": "Possible scam",
                       "job_id": None if many else one["id"], "text": f"{one['company']}: {f'{len(jobs)} postings' if many else one['title']}",
                       "detail": f"{'Each' if many else 'Its posting'} says “{said}” Unless that's a warning, check {'them' if many else 'it'} on the "
                                 f"company's own site before you apply, or pass on {'them' if many else 'it'}.",
                       **({"jobs": [{key: job[key] for key in ("id", "company", "title", "applied_at")} for job in jobs]} if many else {})})
    return orders


def _attach_runs(job: dict[str, Any], replies: dict[int, dict[str, Any]], refreshes: dict[int, dict[str, Any]],
                 preps: dict[int, dict[str, Any]], tries: dict[int, int], scams: dict[int, dict[str, Any]] | None = None) -> None:
    job["possible_reply"] = replies.get(job["id"])
    job["scam_alert"] = (scams or {}).get(job["id"])
    job["refresh"] = refreshes.get(job["id"])
    job["prep"] = preps.get(job["id"])
    job["fix_attempts"] = tries.get(job["id"], 0)
    # A refresh rewrites the draft in place and checks it when it's done, so it isn't one to check again meanwhile. Nor
    # is it one to send: the pass on record covers a file the refresh is replacing.
    job["refreshing"] = bool(job["refresh"] and job["refresh"]["state"] == "running")
    if job["refreshing"]:
        job["changed_since_check"] = []


def _attach_judging(job: dict[str, Any], unclear: dict[int, int]) -> None:
    """Why no run can judge a prospect, and what to do about it, or "" (pipeline.judge_skip)."""
    job["judge_skip"] = judge_skip(job["no_text"], unclear.get(job["id"], 0))
    job["judge_said"] = JUDGE_SAID[job["judge_skip"]] if yours_to_judge(job) else ""


def _gone_text(job: dict[str, Any], ghost_days: int) -> str:
    """What happens to a sent application whose posting came down, and when, as discover.ghosting() has it."""
    down = quiet_days_since(job["posting_closed_at"]) or 0
    since = {0: "today", 1: "yesterday"}.get(down, f"{down} days ago")
    if not ghost_days:
        return f"The posting came down {since} and you haven't heard. Mark it ghosted or rejected if you think it's filled."
    due = job.get("ghosting") or {}
    if not due.get("on"):
        return f"The posting came down {since} and you haven't heard. An interview is still to come, so it stays here."
    left = (due["on"] - date.today()).days
    when = "on the next board check" if left <= 0 else "tomorrow" if left == 1 else f"in {left} days"
    counted = f", counted from {due['counted']}," if due["counted"] else ""
    return (f"The posting came down {since} and you haven't heard. It counts as ghosted {when}{counted} "
            f"unless you log a reply or set a next step. {due['unread']}").strip()


def _rework_words(said: str) -> str:
    """Which gaps you answered after a draft was written, in a few words, from what gaps.rework() says of it."""
    named = [f"“{label}”" for label in dict.fromkeys(gaps.ABOUT.findall(said))]
    named = named if len(named) <= 3 else [*named[:2], f"{len(named) - 2} more"]
    return f"Written before you answered {store._and(named)}." if named else said


def _chase(job: dict[str, Any], rounds: tuple[str, date] | None, quiet_days: int, reach_out: bool) -> str:
    """Why a sent application needs a nudge now, or "" when it doesn't: its posting came "down", it's gone "quiet", its
    follow-up is "due", or it's in its first days with no note to "reach" anyone. To do, Waiting to hear, the card and
    the counts all read this one answer. A possible reply comes before any of them, and is read first (#536).

    With a round ahead there's nothing to chase (#894, #810). Once it has passed, To do asks how it went, and then, with
    nothing written of it, the nudges are back: the step it left behind stands for the reminder it replaced. With its
    notes written you've heard from them, so quiet counts from that day."""
    if waiting_on_gone(job):
        return "down"
    if job["status"] not in ("applied", "responded"):
        return ""
    waits = job["status"] == "applied"
    stands, last = rounds or ("", None)
    own = bool(job["next_action"]) and job["next_action"] != "Follow up" and not job["round_step"]
    if stands == "ahead":
        return ""
    if stands != "asked":
        since = (date.today() - last).days if last and stands == "noted" else job["days_since_applied"] or 0
        if waits and since >= quiet_days:
            return "quiet"
    if job["follow_up_due"] and (own or (stands != "asked" and (not job["round_step"] or (waits and stands == "over")))):
        return "due"
    if waits and reach_out and not rounds and not job["reached_out"] and job["days_since_applied"] in REACH_OUT_DAYS:
        return "reach"
    return ""


def _reach_out_order(waiting: list[dict[str, Any]]) -> dict[str, Any]:
    """One to-do item for every application due a note to the hiring manager, so a busy week of applying doesn't fill
    the list with them. It names the one whose window closes first and counts the rest."""
    waiting = sorted(waiting, key=lambda j: (-j["days_since_applied"], j["applied_at"] or ""))
    first = waiting[0]
    detail = (f"Applied {_days(first['days_since_applied'])} ago with no outreach logged. Send the hiring manager a short note, "
              "then log it with Reached out.")
    others = [job["company"] for job in waiting[1:]]
    if others:
        # Each employer named once, and "more" counts the applications at the ones not named, so it all adds up.
        shown = list(dict.fromkeys(others))[:4]
        rest = sum(company not in shown for company in others)
        named = ", ".join(shown) + (f" and {rest} more" if rest else "")
        detail += f" {len(others)} more {'is' if len(others) == 1 else 'are'} due one too: {named}."
    return {"rank": TODO_LATER, "kind": "Reach out", "job_id": first["id"], "text": f"{first['company']}: {first['title']}", "detail": detail,
            "drawer": "overview", "focus": "note"}


def _orders(jobs: list[dict[str, Any]], fix_limit: int = DEFAULT_FIX_ATTEMPTS, alerts: Sequence[dict[str, Any]] = (),
            ghost_days: int = 0) -> list[dict[str, Any]]:
    """Today's to-do list, most urgent first."""
    def soon(job):
        """Urgent: closing within SOON days, or a floor date already past. Never one whose place is closed to you."""
        days = job["days_to_deadline"]
        return bool(job.get("decide_soon")) and not job.get("out_of_reach") and days is not None and days <= SOON

    def joined(*parts):
        return " ".join(part for part in parts if part)

    orders = []
    reach: list[dict[str, Any]] = []
    advice = "Don't reply, click or pay."
    for alert in alerts:
        # The sender and subject were written by whoever sent the mail, so the page shows them as text only.
        orders.append({"rank": TODO_URGENT, "kind": "Possible scam", "job_id": alert["job_id"], "alert_id": alert["id"],
                       "text": f"{alert['sender']}: {alert['subject'] or '(no subject)'}",
                       # What to ask the employer goes first, since a narrow window shows only the start.
                       "detail": joined(alert["check"], f"{'; '.join(alert['reasons'])}.", "" if alert["check"] else advice, "Dismiss this if it's genuine."),
                       "mail_text": alert.get("excerpt") or ""})
    orders += _reply_orders({job["id"]: job["possible_reply"] for job in jobs if job["possible_reply"]}, date.today())
    orders += _scam_orders([job for job in jobs if job["scam_signs"] and job["status"] in NOT_SENT])
    for job in jobs:
        name = f"{job['company']}: {job['title']}"
        # A next step a round set is the round's own item, from interviews.round_orders, which knows whether the round
        # is still ahead or over (#535), so it isn't said again here. Nor is an offer's answer-by day (offers.answer_orders).
        stepped = job["follow_up_due"] and not job["round_step"] and not offers.only_answer(job)
        if job["status"] in ("interviewing", "offer") and stepped:
            orders.append({"rank": TODO_URGENT, "kind": "Act now", "job_id": job["id"], "text": name,
                           "detail": job["next_action"] or "Next step is due"})
        elif job["possible_reply"]:
            pass  # Mail that may be its reply is read first, not chased, nor called unheard (#536). Dismissed, they're back.
        elif job["chase"] == "down":
            orders.append({"rank": TODO_FIX, "kind": "Posting down", "job_id": job["id"], "text": name,
                           "detail": _gone_text(job, ghost_days)})
        elif job["chase"] == "quiet":
            quiet = f"No reply in {job['days_since_applied']} days."
            orders.append({"rank": TODO_LATER, "kind": "Gone quiet", "job_id": job["id"], "text": name, "own": quiet, "drawer": "overview", "focus": "note",
                           "detail": f"{quiet} Mark it ghosted, or try one last nudge."})
        elif job["chase"] == "due":
            when = f"Applied {_days(job['days_since_applied'])} ago." if job["days_since_applied"] is not None else ""
            orders.append({"rank": TODO_DUE, "kind": "Follow up", "job_id": job["id"], "text": name,
                           # A step of your own may be no note at all.
                           **({"drawer": "overview", "focus": "note"} if job["next_action"] == "Follow up" or job["round_step"] else {}),
                           # The pill says Follow up already, so only a step of your own is worth adding (#716).
                           "detail": when if when and (job["next_action"] == "Follow up" or job["round_step"]) else f"{when} {job['next_action']}".strip()})
        elif job["status"] in ("applied", "responded") and stepped and job["next_action"] != "Follow up":
            # A step of your own that's due with a round ahead is as an interview's is (#894).
            orders.append({"rank": TODO_URGENT, "kind": "Act now", "job_id": job["id"], "text": name,
                           "detail": job["next_action"] or "Next step is due"})
        elif job["chase"] == "reach":
            reach.append(job)
        elif job["status"] == "needs_fix":
            # One edit can make it a draft to send today, so it sits right after them (#589). This is the job's one item,
            # so a deadline that's close leads it, as it would lead Closing soon, unless a dealbreaker holds it back.
            late = deadline.past(job)
            closes = _deadline_text(job) if (job.get("decide_soon") or late or job.get("deadline_hint")) and not dealbreakers.holds(job) else ""
            # As its card says, and as a draft to send does (#908).
            orders.append({"rank": TODO_FIX if late else TODO_CLOSING if closes and soon(job) else TODO_BLOCKED, "kind": "Blocked", "job_id": job["id"],
                           "text": name, "drawer": "documents",
                           "detail": joined(_outside(job), closes, _blocked_words(job, fix_limit))})
    # In the order to send them, as the field report picks its "send first" (#526): the ones closing first lead, so a
    # deadline is never cut off the end of the list, then strong fits before good or unjudged ones before stretch. Every one is listed,
    # so Send counts what the header's "ready to send" does: a long group starts folded on the page (#525). One past its
    # closing date, which its board may list by mistake, goes after what can still be answered.
    def send_rank(job: dict[str, Any]) -> int:
        return TODO_CLOSING if soon(job) else TODO_FIX if deadline.past(job) else TODO_SEND

    ready = send_order(j for j in jobs if j["status"] == "ready" and not j["posting_closed_at"])
    before_ready = len(orders)
    for job in ready:
        if job.get("refreshing"):
            continue  # Its new verdict isn't in yet. The Ready to send page says to wait for it.
        # The short label, since the whole reason is in the job's panel.
        labels = job.get("blocker_labels") or {}
        label = labels.get(job["blockers"][0], job["blockers"][0]) if job["blockers"] else ""
        first = f"Check first: {label}{'' if label[-1:] in '.?!…' else '.'}" if label else ""
        outside = _outside(job)
        if job["changed_since_check"]:
            first = joined(outside, first)
            # Not ready to send: the pass no longer covers what's on file.
            named, reached = bool(job.get("stale_name") or job.get("stale_sign_off")), bool(job.get("stale_contact"))
            renamed = job.get("stale_job") or []
            if named or reached or renamed:
                # Checking again can't pass a draft that keeps your old name or contact line, and a failed check uses a
                # try (#383, #409, #429).
                what = " and ".join(part for part, kept in (("name", named), ("contact line", reached)) if kept)
                what = " and ".join(part for part in (f"your {what} from before you changed it" if what else "",
                                                      " and ".join(f"“{words}”, which the job isn't called any more" for words in renamed)) if part)
                old = f"It still has {what}, which Check again doesn't change, so change it with Edit on the job, or Draft again."
                orders.append({"rank": send_rank(job), "kind": "Check again", "job_id": job["id"],
                               "text": f"{job['company']}: {job['title']}", "own": joined(_deadline_text(job), old, first),
                               "detail": joined(_deadline_text(job), old, first)})
                continue
            orders.append({"rank": send_rank(job), "kind": "Check again", "job_id": job["id"], "action": "recheck",
                           "text": f"{job['company']}: {job['title']}", "own": joined(_deadline_text(job), first),
                           "detail": joined(_deadline_text(job), job["changed_said"], "Check it again before you send it.", first)})
            continue
        detail = (joined(_deadline_text(job), first, _history_text(job)) or shorten(job["fit_reason"] or "", ORDER_REASON)
                  or shorten(job["notes"] or "", ORDER_REASON) or ("" if job.get("kept_copy") else "Read it through, then send."))
        # What put it at its place among the Send items, so an order that isn't by Score isn't a mystery (#548). The first
        # is tagged Send first, and the one after it says the comparison (#635).
        why = job.get("send_why", "") if any(order["kind"] == "Send" for order in orders) else ""
        detail = joined(outside, detail, why)
        orders.append({"rank": send_rank(job), "kind": "Send", "job_id": job["id"],
                       "text": f"{job['company']}: {job['title']}", "detail": detail, "worth_a_look": worth_a_look(job),
                       "whole": bool(why)})  # Its reason is shown whole, not cut to two lines (#609).
    # One written before you answered a gap it lists is marked on the item it has, with Got it beside it (#875). That leads,
    # and its place in line comes after: a phone shows two lines of it, and has no hover to explain the mark.
    outdated = {job["id"]: _rework_words(job["rework"]) for job in ready if job["rework"]}
    for order in orders[before_ready:]:
        if said := outdated.get(order["job_id"]):
            order.update(rework=said, detail=joined(said, order["detail"]), **({"own": joined(said, order["own"])} if "own" in order else {}))
    # One you may have sent already says so first, and in full (#694).
    kept = {job["id"]: job["kept_copy"] for job in ready if job.get("kept_copy")}
    for order in orders[before_ready:]:
        if said := kept.get(order["job_id"]):
            order.update(detail=joined(said, order["detail"]), whole=True, **({"own": joined(said, order["own"])} if "own" in order else {}))
    sends = [order for order in orders if order["kind"] == "Send"]
    past = {job["id"] for job in ready if deadline.past(job)}
    if len(sends) > 1 and sends[0]["job_id"] not in past:
        # The one to send first, which the field report names too, and what to read before it goes. One alone is no choice.
        sends[0].update(first=True, read_first=read_first(sends[0]["worth_a_look"]))
    listed = {o["job_id"] for o in orders} | {job["id"] for o in orders for job in o.get("jobs", ())}
    # Within [run] decide_days, so there's time to tailor before it closes. A prospect not yet judged needs that first.
    # One of your dealbreakers has already decided, unless you picked the job anyway.
    closing = sorted((j for j in jobs if j["status"] in ("new", "shortlisted", "needs_fix") and j.get("decide_soon") and j["id"] not in listed
                      and not dealbreakers.holds(j)),
                     key=lambda j: (max(j["days_to_deadline"], 0), -j["rank"]))
    for job in closing[:5]:
        decide = "Tailor it now or pass." if job["status"] != "new" else "Decide now: use Tailor this one first, or pass."
        said = job.get("judge_said", "")
        orders.append({"rank": TODO_CLOSING if soon(job) else TODO_BLOCKED, "kind": "Closing soon", "job_id": job["id"],
                       "text": f"{job['company']}: {job['title']}", "own": joined(_deadline_text(job), _history_text(job), said),
                       "detail": joined(_deadline_text(job), _history_text(job), said or decide)})
        listed.add(job["id"])
    yours = sorted((j for j in jobs if j.get("judge_said") and j["id"] not in listed), key=lambda j: -j["rank"])
    blank = {job["id"] for job in yours if job["judge_skip"] == "text"}
    if len(blank) > 1:  # What to do is the same for each, so they're one item, which opens the list of them (#851).
        listed |= blank
        # It counts what that list shows: any whose own item is above, since it closes soon, too.
        many = sum(bool(job.get("judge_said")) and job["judge_skip"] == "text" for job in jobs)
        orders.append({"rank": TODO_JUDGE, "kind": "Your call", "job_id": None, "tab": "radar", "show": "no-text",
                       "text": f"{many} postings have no text to judge", "detail": "Paste each one in with Edit, under More, or pass."})
    for job in (job for job in yours if job["id"] not in listed):
        orders.append({"rank": TODO_JUDGE, "kind": "Your call", "job_id": job["id"], "text": f"{job['company']}: {job['title']}",
                       "detail": job["judge_said"]})
        listed.add(job["id"])
    fresh = sorted((j for j in jobs if j["status"] == "new" and j["is_new"] and not j.get("pay_too_low") and not deadline.past(j) and j["id"] not in listed
                    and not dealbreakers.holds(j)), key=lambda j: -j["rank"])
    for job in fresh[:3]:
        posted = {0: "today", 1: "yesterday"}.get(job["age_days"], f"{job['age_days']} days ago")
        orders.append({"rank": TODO_LATER, "kind": "New listing", "job_id": job["id"],
                       "text": f"{job['company']}: {job['title']}",
                       "detail": joined(f"Posted {posted}. Score {job['score']}.", _deadline_text(job), _history_text(job))})
    going = {job["id"] for job in ready}  # Its one item is above, or it's being rewritten now.
    for job in jobs:
        if job["rework"] and job["id"] not in going:
            orders.append({"rank": TODO_FIX, "kind": "Rework", "job_id": job["id"], "action": "gap_seen",
                           "text": f"{job['company']}: {job['title']}", "own": job["rework"],
                           "detail": f"{job['rework']} Refresh resume or Tailor this one first, or Got it to keep it as it is."})
    if reach:
        orders.append(_reach_out_order(reach))
    orders += offers.orders(jobs)
    return sorted(orders, key=lambda o: o["rank"])


# How many days To do names a ready draft a board check closed.
DRAFT_CLOSED_DAYS = 3


def _draft_closed_orders(conn) -> list[dict[str, Any]]:
    """The ready drafts a board check closed lately because their posting is gone, so none leaves the ones to send unsaid.
    The check logs no status when it closes a job, so the last one logged is where the job stood."""
    since = (datetime.now(UTC) - timedelta(days=DRAFT_CLOSED_DAYS)).isoformat(timespec="seconds")
    marks = ", ".join("?" * len(STATUSES))
    rows = [row for row in conn.execute(
        f"""SELECT id, company, title FROM jobs WHERE status = 'closed' AND applied_at IS NULL AND posting_closed_at IS NOT NULL
            AND closed_out_at >= ? AND (SELECT kind FROM events WHERE job_id = jobs.id AND kind IN ({marks}, 'posting_down')
                                        ORDER BY id DESC LIMIT 1) = 'posting_down'
            ORDER BY closed_out_at DESC, id""", (since, *STATUSES)).fetchall() if tracking.decisions(conn, row["id"])[:1] == ["ready"]]
    return [{"rank": TODO_FIX, "kind": "Draft closed", "job_id": row["id"], "text": f"{row['company']}: {row['title']}",
             "own": "Its posting is gone.",
             "detail": "Its posting is gone, so this ready draft is in Closed now. It comes back by itself if the posting does, or use Reopen."}
            for row in rows]


# What every item of a kind has in common, said once over the group when there's more than one. Each item in a group
# then shows its `own` words, where it has them, so the shared sentence isn't read again on every line.
INBOX_CAUSES = {
    "Finish setup": "What Pyrite needs before it can find jobs and write your resumes. Each opens the section that fixes it.",
    "Possible scam": "Mail or postings with a scam's signs. Don't reply, click or pay until you've checked each one.",
    "Possible reply": "Mail that may answer an application of yours, each email once. Open the job it's about to log what it says, or dismiss it.",
    "Other mail": "Mail since you applied that has something of an application's, and that no address ties to one. "
                  "Read each where your mail is, or dismiss it.",
    "Act now": "Interviews today, interviews and offers with a next step that's due, and anything that stops Pyrite working.",
    "Upcoming": "What's coming in the next week. An interview opens the job's Documents, where its prep brief is.",
    "Set a day": "They're in touch, and nothing is dated next. Give each a day, so it comes up here before then.",
    "How it went": "Interviews that are over. Note what was asked and how it went while you remember: the next prep brief for that employer reads it.",
    "Wrap up": "What's still open after the offer you took.",
    "Recorded twice": "Applications on record as two jobs, so every count has two. Say which it was, and it isn't asked again.",
    "Follow up": "Applications due a follow-up note.",
    "Send": "Drafts that passed the assay. Read each through, then send it.",
    "Check again": ("What the assay read changed after it passed them, a draft, your fact bank or the assay itself after an "
                    "update, so check each again before you send it."),
    "Closing soon": "Postings that close before the next runs could get to them. Decide on each now: Tailor this one first, or pass.",
    "Blocked": ("Drafts that failed the assay. Open one to see what blocked it and fix it now; otherwise the next run tries "
                "each again, up to its limit, but never one you edited by hand."),
    "Posting down": "Postings you applied to that have come down.",
    "Draft closed": ("Ready drafts whose posting is gone, so the board check moved them to Closed. Each comes back by itself if its "
                     "posting does, or use Reopen."),
    "Rework": "Drafts written before you answered a gap they list. Refresh resume or Tailor this one first, or Got it to keep one as it is.",
    "Gone quiet": "Applications with no reply in a long while. Mark each ghosted, or try one last nudge.",
    "New listing": "Posted in the last few days, best first.",
    "Runs back on": "A pause you set in Settings has run out.",
    "Judge": "Postings no Claude run has judged yet.",
    "Your call": "Postings Claude can't judge, so runs leave them to you. Read each, then use Tailor a resume next, or pass.",
}

# Groups that start open with more items than the page's own limit, by kind, and how many. Send lists every draft it
# names, since sending is the morning's main action (#534).
INBOX_OPEN_UP_TO = {"Send": SEND_LISTED, "Possible reply": 10}


def _inbox(orders: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The to-do list as the page shows it: one group for each kind of item, led by its most urgent, so many items of one
    kind fold into a single heading. A group's `action` is the one every item in it shares, for a button that does all.
    Its `open_up_to` is how many items it can have and still start open, or None for the page's own limit."""
    groups: dict[str, dict[str, Any]] = {}
    for order in orders:
        group = groups.setdefault(order["kind"], {"kind": order["kind"], "cause": INBOX_CAUSES.get(order["kind"]), "orders": [],
                                                  "open_up_to": INBOX_OPEN_UP_TO.get(order["kind"])})
        group["orders"].append(order)
    for group in groups.values():
        actions = {order.get("action") for order in group["orders"]}
        # A first run's one step that fills most of setup is on show, however many follow it (#634).
        if "pick-resume" in actions:
            group["open_up_to"] = len(group["orders"])
        # One with a day or a time soon is on show, not folded away with the rest.
        if group["kind"] == "Other mail" and group["orders"][0]["rank"] == TODO_URGENT:
            group["open_up_to"] = INBOX_OPEN_UP_TO["Possible reply"]
        group["action"] = actions.pop() if len(actions) == 1 else None
        # Send says how many of its drafts have something worth a look, which each one's tag names (#582).
        warned = sum(bool(order.get("worth_a_look")) for order in group["orders"])
        if warned and group["cause"]:
            group["cause"] += f" {_warned_words(warned, len(group['orders']))} something worth a look: read it before you send."
    return list(groups.values())


def _warned_words(warned: int, of: int) -> str:
    """Who has something worth a look, of a group's drafts: "It has", "Both have", "All 3 have" or "2 of them have"."""
    if of == 1:
        return "It has"
    if warned == of:
        return "Both have" if of == 2 else f"All {of} have"
    return f"{warned} of them {'has' if warned == 1 else 'have'}"


# The panels app.js draws on Settings beside the ones options.SECTIONS names, by their section's id. Not Claude's and
# Mail's Connection, nor Claude usage, which Go to has on Sources. test_help.py holds the page's headings to these.
OWN_PANELS = {"run": ("When it runs", "Pause", "What a run can spend"), "relocation": ("Local taxes at home",), "dashboard": ("New look",),
              "ranking": ("Points", "Cities", "Industries"),
              "dealbreakers": ("Listings", "Places, employers and words", "Flags", "What these hold back now")}
# Words someone may look for that a place's own name doesn't have, by the address that opens it.
ALSO = {"settings/dealbreakers": "sponsorship visa ghost salary", "settings/mail": "password", "settings/work_search": "unemployment",
        "profile/basics": "phone email address linkedin website", "profile/where": "miles distance commute home remote onsite relocate",
        "profile/workspace": "export spreadsheet csv excel download second folder restore git stop the dashboard",
        "help/words": "glossary meaning"}


@functools.lru_cache(maxsize=1)
def _guide_places(_docs: Path) -> tuple[tuple[str, str], ...]:
    """Each page of the guide by its name and title. Kept while this runs, since the pages come with the code."""
    return tuple((page["name"], page["title"]) for page in guide.pages())


def _places() -> list[dict[str, Any]]:
    """Every Profile and Settings section, each panel on Settings, and each page of the guide, with the address that
    opens it, for the page's Go to box."""
    found: list[dict[str, Any]] = [{"label": step["label"], "where": f"Profile, {step['group']}", "tab": f"profile/{step['id']}"} for step in profile.STEPS]
    found += [{"label": section["label"], "where": "Settings", "tab": f"settings/{section['id']}"} for section in options.SECTIONS]
    found += [{"label": "Cities and industries", "where": "Settings", "tab": "settings/ranking"},
              {"label": "Dealbreakers", "where": "Settings", "tab": "settings/dealbreakers"}]
    panels = {section["id"]: tuple(panel["title"] for panel in section["panels"]) for section in options.SECTIONS}
    for place in found:
        if place["tab"] in ALSO:
            place["also"] = ALSO[place["tab"]]
    for place in [place for place in found if place["tab"].startswith("settings/")]:
        section = place["tab"].partition("/")[2]
        found += [{"label": title, "where": f"Settings, {place['label']}", "tab": place["tab"], "panel": True}
                  for title in panels.get(section, ()) + OWN_PANELS.get(section, ())]
    return found + [{"label": title, "where": "Help", "tab": f"help/{name}",
                     "also": f"{name} {ALSO.get(f'help/{name}', '')}".strip()} for name, title in _guide_places(guide.DOCS)]


def _gaps_order(found: dict[str, Any]) -> list[dict[str, Any]]:
    """One to-do item for the gaps that keep coming up, once one has come up in gaps.ORDER_FROM applications."""
    asked = gaps.questions(found)
    if not asked or asked[0]["count"] < gaps.ORDER_FROM:
        return []
    top = ", ".join(f"“{g['label']}” in {g['count']}" for g in asked[:2])
    many = len(asked)
    return [{"rank": TODO_LATER, "kind": "Gaps to answer", "job_id": None, "tab": "profile/gaps",
             "text": f"{many} requirement{'s keep' if many > 1 else ' keeps'} coming up as gaps in your drafts",
             "detail": f"{top}. You may have done some of them: answer them so drafts stop guessing."}]


def _days(count: int) -> str:
    return f"{count} day{'' if count == 1 else 's'}"


def _setup_orders(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """What a new workspace still has to change, on the to-do list after what's urgent and the drafts to send (#534). The
    demo is the example on purpose, so it has none."""
    if IS_EXAMPLE:
        return []
    # Each opens the Profile section that fixes it, where there is one, and otherwise the tab that does. A note ("info"),
    # such as a workspace other accounts can open, is for Profile's Needs you, not something setup must finish.
    return [{"rank": TODO_SETUP, "kind": "Finish setup", "job_id": None, "text": todo.get("title", todo["what"]),
             "detail": todo.get("detail", todo["fix"]),
             # Picking a resume has its own button there, and the item itself opens Profile, where the same card is first.
             **({"tab": "profile", "action": todo["action"]} if todo.get("action") else
                {"tab": f"profile/{todo['step']}" if todo.get("step") in profile.STEP_IDS else todo.get("tab")})}
            for todo in profile.setup_todos(cfg) if todo.get("severity") != "info" and todo.get("id") != doctor.UNREAD]


def _facts_now() -> str | None:
    """facts.md as it is, or None while it's there and can't be read, which is never the same as an empty one."""
    try:
        return profile.read("facts")
    except store.UnreadableFile:
        return None


def _unread_order(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """One to-do item for the profile files that can't be read, which leads: until they are, no draft can go (#767)."""
    found = doctor.unread_todos(ROOT, cfg)
    rules = [{"rank": TODO_URGENT, "kind": "Act now", "job_id": None, "tab": "profile", "text": todo["title"], "detail": todo["detail"]}
             for todo in doctor.guard_todos(cfg)]
    if not found:
        return rules
    files = [todo["file"] for todo in found]
    return [*rules, {"rank": TODO_URGENT, "kind": "Act now", "job_id": None, "tab": "profile",
             "text": found[0]["title"] if len(found) == 1 else f"{', '.join(files[:-1])} and {files[-1]} can't be read.",
             "detail": found[0]["detail"] if len(found) == 1 else "Profile says why for each, and where its earlier copies are."}]


def _nothing_kept_order(jobs: list[dict[str, Any]], last_run: dict[str, Any] | None) -> list[dict[str, Any]]:
    """A to-do item for a search that has never kept a posting though the boards list some, with why they're left out.
    "0 new" alone reads the same as a quiet day, and this is the day it matters most: the first check of a new
    workspace, when a title, a place or a limit that's a little off leaves out everything. Once a board's posting has
    been kept, a check that finds nothing new is an ordinary one, and this never shows again."""
    if IS_EXAMPLE or not last_run or not last_run.get("left_out"):
        return []
    if any(job["source_key"] not in ("manual", "seed") for job in jobs):
        return []
    # The section that changes the reason most of them share.
    reasons = last_run["stats"]["left_out"]
    most = max(reasons, key=lambda reason: reasons[reason])
    return [{"rank": TODO_SETUP, "kind": "Finish setup", "job_id": None,
             "text": f"Your search keeps none of the {last_run['stats']['postings']:,} postings the boards list. It leaves "
                     f"out {last_run['left_out_why']}.",
             "detail": "Try a title under Roles you want, and Test a location under Where you'll work, each say why a "
                       "posting would be kept or left out.",
             "tab": "profile/where" if most == "location" else "profile/roles"}]


def judge_sends() -> str:
    """What Run Claude now sends, in the words its question says it in, with where the whole of it is (sends.py, #542, #574)."""
    return f"{sends.LEAD.format(sends.goes_to(ROOT))}{sends.BRIEF[tasks.CLAUDE]}. Help › {sends.TITLE} has the full list."


def _judge_order(jobs: list[dict[str, Any]], cfg: dict[str, Any], runs: dict[str, Any], waiting: dict[str, Any],
                 why: str | None, estimate: dict[str, Any] | None = None, limit: str = "") -> list[dict[str, Any]]:
    """One to-do item for the postings a Claude run would judge (#527), so the morning's first step isn't only inside
    the status line. It opens Prospects, and its Run Claude now presses the status line's, which asks first. Where
    Claude can't run yet, `why` says why, and the item says it after what setup still needs, with no button. After a run
    that failed, it says what stopped it, which the button would only meet again. `estimate` is the run's calls, low and
    high, as spend.estimates has them (#552), and `limit` what to say while a weekly limit you've reached holds runs (#586).

    While a Claude run is going or waiting its turn, the item stays where it was, saying when it started and what it's
    doing, with no button (#551): that's where you look once you've pressed it. It needs no decision, so it's `busy`,
    which the badge doesn't count. When the run ends it gives way to what the run made."""
    last = runs.get(tasks.CLAUDE) or {}
    after = "What it writes shows under Send when it's done, and the field report says what it did."
    if last.get("state") == "running":
        doing = (last.get("stopping") or last.get("detail") or "").strip().rstrip(".")
        started = datetime.fromisoformat(last["started_at"]).astimezone() if last.get("started_at") else None
        clock = f", started {started.strftime('%I:%M %p').lstrip('0')}" if started else ""
        return [{"rank": TODO_JUDGE, "kind": "Judge", "job_id": None, "tab": "radar", "busy": True,
                 "text": f"Claude run going{clock}", "detail": f"{doing}. {after}" if doing else after}]
    if tasks.CLAUDE in waiting:
        return [{"rank": TODO_JUDGE, "kind": "Judge", "job_id": None, "tab": "radar", "busy": True,
                 "text": "Claude run waiting its turn", "detail": f"{waiting[tasks.CLAUDE]['detail']} {after}"}]
    count = sum(map(worth_judging, jobs))
    if not count:
        return []
    per_run = cfg["run"]["triage_per_day"]
    them = f"{per_run} of them" if count > per_run else "it" if count == 1 else "them"
    # Which it judges, when not all: Prospects, which this opens, is by Priority alone (pipeline.judging_line, #756).
    first = f" Near deadlines{' and jobs in your area' if near_places(cfg, per_run) else ''} go first." if count > per_run else ""
    does = f"Run Claude now judges {them} and writes drafts for the best."
    if IS_EXAMPLE:
        detail = f"In your own workspace, {does} The demo doesn't run Claude."
    elif why:
        detail = f"{does} It can't start yet: {why}"
    elif last.get("state") == "failed" and (last.get("problem") or {}).get("kind") == whyfailed.KIND:
        # The cause and the step that fits it. The long detail is under the field report, said once (#600).
        detail = f"The last run failed: {whyfailed.short(last['problem'])}"
    elif last.get("state") == "failed" and last.get("detail") and not last.get("stopped"):
        # Such as Claude Code signed out, which the button would only meet again. Once it's fixed, it's the way to retry.
        detail = f"The last run failed, so fix this first: {last['detail'].strip()}"
    else:
        # What it does and its cost in the first two lines, which are all a narrow window shows (#716). An estimate, which
        # stops nothing. The question the button asks says the rest before anything starts.
        room = (estimate or {}).get("room")
        stops = f", which your limit stops at {room}" if room and estimate and estimate["high"] > room else ""
        size = f": about {estimate['low']} to {estimate['high']} calls" if estimate and estimate["high"] else ","
        detail = f"Claude judges {them} and drafts the best{size} on your plan{stops}.{first} {judge_sends()}"
    capped = bool(not IS_EXAMPLE and not why and estimate and estimate.get("room") == 0)
    if capped:
        # Your own limit on the week's calls is reached, so a run would make none, and the item offers none (#562).
        detail = limit
    plural = "posting" if count == 1 else "postings"
    return [{"rank": TODO_SETUP if why and not IS_EXAMPLE else TODO_JUDGE, "kind": "Judge", "job_id": None, "tab": "radar",
             "action": None if why or capped else "run-claude", "text": f"{count} {plural} not judged yet", "detail": detail}]


# Where a job the field report names has got to since, in its words (#547).
REPORT_NOW = {"ready": "ready to send", "needs_fix": "blocked by the assay", "shortlisted": "back in line to be tailored",
              "new": "back among prospects"}


def _report_part(briefing: dict[str, Any], part: str) -> dict[str, Any] | None:
    """A report in its parts, as daily.save_briefing kept them: "failed" for a failed run's (#600), "lost" for one that
    lost some of its work to Claude (#622), "held" for what your dealbreakers held back (#606), or None for any other."""
    try:
        named = json.loads(briefing.get("named") or "null")
    except ValueError:
        return None
    found = named.get(part) if isinstance(named, dict) else None
    return found if isinstance(found, dict) and found.get("line") else None


def _report_moved(conn, briefing: dict[str, Any], jobs: list[dict[str, Any]], orders: list[dict[str, Any]]) -> None:
    """Say how far the field report is out of date. It names jobs as they stood when it was written, so `since` counts
    what you've applied to and passed on since, with Pyrite's own passes apart: `expired`, whose closing date has gone by,
    and `judged`, which a run judged a skip. A pass you undid or reopened doesn't count, since the job is where the report
    left it, nor does an application from before it that's back at Waiting to hear. `changed` names any other job it names whose state has moved, such
    as a blocked draft Refresh fixed, and `pick` the draft To do now says to send first, where it isn't the report's
    (#547). A report from before it kept what it named says only `since`."""
    # Each job's last pass, since one Pyrite made and you put back may be yours now.
    passes = conn.execute(
        """SELECT e.job_id, e.detail FROM events e JOIN jobs j ON j.id = e.job_id
           WHERE e.id IN (SELECT MAX(id) FROM events WHERE kind = 'passed' GROUP BY job_id)
             AND e.ts > ? AND j.joined_to IS NULL AND j.status = 'passed'""", (briefing["ts"],)).fetchall()
    since: dict[str, set[int]] = {}
    for job_id, detail in passes:
        by = "expired" if (detail or "").startswith(discover.AUTO_PASSED) else "judged" if (detail or "").startswith(JUDGED_SKIP) else "passed"
        since.setdefault(by, set()).add(job_id)
    if sent := store.sent_since_report(conn) & {row[0] for row in conn.execute(f"SELECT id FROM jobs WHERE {store.SENT}")}:
        since["applied"] = sent
    briefing["since"] = {kind: len(ids) for kind, ids in since.items()}
    briefing["changed"], briefing["pick"] = [], None
    try:
        named = json.loads(briefing.pop("named", None) or "null")
    except ValueError:
        named = None
    if not isinstance(named, dict):
        return
    # The run's result in a few words, said when it ends (daily.headline, #576).
    if isinstance(named.get("said"), str):
        briefing["said"] = named["said"]
    by_id = {job["id"]: job for job in jobs}
    said = set().union(*since.values())
    name = lambda job: f"{job['company']} ({job['title']})"  # As the report names each.
    for key, was in (named.get("jobs") or {}).items():
        job = by_id.get(int(key))
        if job and job["status"] != was and job["id"] not in said:
            briefing["changed"].append({"name": name(job), "now": REPORT_NOW.get(job["status"], words.status_name(job["status"], job["left_out"]).lower())})
    first = named.get("first")
    sends = [order["job_id"] for order in orders if order["kind"] == "Send"]
    now = sends[0] if sends else None
    if now != first and (first or now):
        briefing["pick"] = {"was": name(by_id[first]) if first in by_id else None, "now": name(by_id[now]) if now in by_id else None}
        if now in by_id and (read := read_first(worth_a_look(by_id[now]))):
            briefing["pick"]["read_first"] = read  # The report sends you to it, so it says what to read first (#602).


def _badges(orders: list[dict[str, Any]], jobs: list[dict[str, Any]]) -> None:
    """Mark how the rail's To do badge counts each item (#559): "now" in its number, which is what needs a decision now,
    "setup" in a mark of its own beside it, or None for an item that only says what's going on, such as a run under
    way. Mail that only may be about an application counts as one, however much there is. Setup is told apart once any
    draft exists: before the first, finishing it is what there is to do, so it's counted in the number. Every item stays
    on the list either way."""
    drafted = any(job["ready_at"] or job["status"] in ("ready", "needs_fix") for job in jobs)
    other_mail = False
    for order in orders:
        again, other_mail = other_mail and order["kind"] == "Other mail", other_mail or order["kind"] == "Other mail"
        order["badge"] = None if order.get("busy") or again else "setup" if drafted and order["kind"] == "Finish setup" else "now"


def _round_orders(conn, preps: dict[int, dict[str, Any]], jobs: list[dict[str, Any]], today: date) -> list[dict[str, Any]]:
    """The interview rounds' to-do items, and those for the next step of each job that heard back (#754). A round coming
    up whose job has a prep brief opens the brief itself, on Documents, rather than the top of the tab (#544)."""
    found = interviews.round_orders(conn, prep_line=lambda row: _prep_line(row, preps))
    folders = {row["id"]: row["app_folder"] for row in conn.execute("SELECT id, app_folder FROM jobs WHERE app_folder != ''")}
    for order in found:
        folder = folders.get(order["job_id"])
        if order["kind"] in ("Upcoming", "Act now") and folder and (ROOT / folder / prep.BRIEF).is_file():
            order["focus"] = "prep"
    said = {order["job_id"] for order in found} | {job["id"] for job in jobs if offers.only_answer(job)}
    steps = interviews.step_orders(conn, jobs, said, bool(offers.standing(jobs)), today)
    # The day may be in the email you logged, so it can be read where it's asked for.
    read = store.settled_mail(conn) if any(order["kind"] == "Set a day" for order in steps) else {}
    for order in steps:
        if order["kind"] == "Set a day":
            order["mail"] = read.get(order["job_id"], [])
    return found + steps


def _prep_line(row, preps: dict[int, dict[str, Any]]) -> str:
    """What an interview's to-do item says of its prep brief: read it, it's being written, or how to have one (#535).
    Nothing where one can't be written, since Interview prep is off there."""
    if (preps.get(row["job_id"]) or {}).get("state") == "running":
        return "Its interview prep brief is being written."
    if row["app_folder"] and (ROOT / row["app_folder"] / prep.BRIEF).is_file():
        return "Read its interview prep brief, on Documents."
    if prep.preppable(row["status"], True) and not prep.no_resume(row):  # A round of its own is on record: it's this item's.
        return "No prep brief yet: Interview prep, on Documents, has Claude write one."
    return ""


def _run_settings(cfg) -> dict[str, Any]:
    run = cfg["run"]
    return {
        "tailor_per_day": run["tailor_per_day"],
        "tailor_min_score": run["tailor_min_score"],
        "fix_attempts": run.get("fix_attempts", DEFAULT_FIX_ATTEMPTS),
        "cover_letters": run.get("cover_letters", True) is not False,
        "decide_days": signals.decide_days(cfg),
        # So the page can show the follow-up I applied sets before the next state says so.
        "follow_up_days": run["follow_up_days"],
    }


# What the page shows of a closed job you never sent: on Closed, in Go to and at its company, and its place and track in the
# lists of those. The rest of it is a request away, in its panel. `left_out` is why a board check would now leave it out.
SHORT_ROW = ("id", "company", "title", "status", "status_changed_at", "closed_out_at", "closed_out_day", "applied_at", "ready_at",
             "posting_closed_at", "location", "track", "source_key", "left_out")


def _is_short(row, whole: set[int]) -> bool:
    """Whether a job is closed and was never sent, so nothing on the page works it out again (#801). Those pile up for as
    long as the boards are read. One that heard back all the same, or is among `whole`, has more to show."""
    return (row["status"] in CLOSED_STATUSES and row["status"] != offers.ACCEPTED and row["id"] not in whole
            and not any(row[at] for at in ("applied_at", "response_at", "interview_at", "offer_at")))


def _short_row(row, closing: dict[int, str]) -> dict[str, Any]:
    columns = row.keys()
    said = closing.get(row["id"]) or (row["fit_reason"] if row["status"] == "passed" else "") or ""
    return {"short": True, **{key: row[key] for key in SHORT_ROW if key in columns}, "closing_note": said}


@nearby.one_look()
def build_state(conn, cfg) -> dict[str, Any]:
    today = date.today().isoformat()
    rows = conn.execute("SELECT * FROM jobs WHERE joined_to IS NULL ORDER BY score DESC, first_seen DESC").fetchall()
    last_run = last_full_sweep(conn)
    swept_at = last_run["started_at"] if last_run else None
    context = signals.context(conn, cfg, date.fromisoformat(today))
    replies, refreshes, preps, tries = _replies(conn), refresh.states(conn), prep.states(conn), fix_attempts(conn)
    booked = {row[0] for row in conn.execute("SELECT DISTINCT job_id FROM rounds")}
    closing = _closing_notes(conn)
    whole = {*replies, *booked}
    jobs = [_short_row(r, closing) if _is_short(r, whole) else {
        **(job := _enrich(r, cfg, today, swept_at=swept_at, context=context)), **discover.marks(conn, r, job, cfg)} for r in rows]
    # Every job but the closed ones never sent, which have only what SHORT_ROW lists.
    live = [job for job in jobs if not job.get("short")]
    noted, unclear = outreach.states(conn), store.unclear_verdicts(conn)
    alerts = mail.open_alerts(conn)
    scams = _scam_alerts(alerts)
    history = _applied_by_company(conn)
    limit = cfg.get("dashboard", {}).get("max_per_company", DEFAULT_MAX_PER_COMPANY)
    seen = {r[0] for r in conn.execute("SELECT DISTINCT job_id FROM events WHERE kind = ?", (SEEN,))}
    reached = store.outreach(conn)
    rework = gaps.rework(conn, live, ROOT)
    stepped, rounds = interviews.round_steps(conn), interviews.standing(conn)
    reach_out = bool(cfg.get("dashboard", {}).get("reach_out", True))
    encouraged = companies.encouraged(conn)
    ghosted_on = ghosting(conn, cfg)
    unread = mail.unread_said(conn, cfg, swept_at) if ghosted_on else ""
    # A blocked draft's words name the fact it goes against, or none while the facts can't be read.
    facts = (_facts_now() or "") if any(job["status"] == "needs_fix" for job in jobs) else ""
    for job in jobs:
        job["encouraged"] = job["id"] in encouraged
        job["seen"] = job["id"] in seen
        # Claude's runs on it: one still going when you passed on its job says so when it ends.
        if job.get("short"):
            job.update({key: runs[job["id"]] for key, runs in (("refresh", refreshes), ("prep", preps), ("note_run", noted)) if job["id"] in runs})
    # What a far prospect's pay is worth at home needs the price levels, and the page never waits for those to download.
    postings = {row["id"]: row["description"] for row in rows if row["status"] == "new"}
    here = relocate.home(cfg) if prices.here() else ""
    for job in live:
        job["worth_a_look"] = worth_a_look(job)
        job["round_step"] = job["id"] in stepped
        # Whether the round that set its step is over, by the hour, as To do asks how it went.
        job["step_over"] = job["round_step"] and rounds.get(job["id"], ("ahead",))[0] != "ahead"
        # Interviewing, with no job at it, names those with a round to come at an earlier stage.
        job["round_ahead"] = job["id"] in rounds and rounds[job["id"]][0] == "ahead"
        job["answer_day"] = answer.isoformat() if (answer := offers.answer_day(job)) else None
        if job["id"] in ghosted_on:
            job["ghosting"] = {**ghosted_on[job["id"]], "unread": unread}
        _attach_runs(job, replies, refreshes, preps, tries, scams)
        _attach_judging(job, unclear)
        if job["status"] == "new":
            job["move"] = moving.worth_moving(job, postings[job["id"]], cfg)
            job["pay_home"] = relocate.pay_at_home(job, here)
        job["note_run"] = noted.get(job["id"])
        _attach_history(job, history, limit, context.keen)
        job["reached_out"] = job["id"] in reached
        job["chase"] = _chase(job, rounds.get(job["id"]), cfg["run"]["quiet_days"], reach_out)
        # Whether its card says a step is due. One a round set is the round's to say on an application still unanswered.
        job["step_due"] = job["follow_up_due"] if job["status"] not in ("applied", "responded") or not job["round_step"] else job["chase"] == "due"
        job["rework"] = rework.get(job["id"])
        job["closing_note"] = closing.get(job["id"], "")
        if job["status"] == "needs_fix":
            # What fixes a blocked draft now, as its main button names it, so To do says the same (#533).
            job["blocked_fix"] = drafts.fix_now(conn, job, cfg)
            job["blocked_step"] = drafts.step_now(conn, job, cfg, job["blocked_fix"], facts)
    # Where each draft waiting to be written stands in the line a run takes, counting from 1, as `pyrite queue` has it,
    # so Being tailored shows the run's own order, with why one goes after the rest: "score" or "stretch". A job with no
    # place says why: "edited", "stuck", "expired", "build", "dealbreaker", "text", "posting" or "check".
    in_line = [j for j in live if j["status"] in ("shortlisted", "needs_fix") and not j["applied_at"]]
    edited = edited_by_hand(conn, in_line)
    line, left = tailor_line(in_line, cfg, tries, edited=edited, unchecked=recheck.waiting(conn, cfg))
    place = {job["id"]: index for index, job in enumerate(line, start=1)}
    for job in live:
        job["queue_place"] = place.get(job["id"])
        job["queue_skip"] = left.get(job["id"])
        job["queue_last"] = written_last(job, cfg["run"]) if job["queue_place"] else None
        # Whether a failed build was the converter's doing, so Being tailored doesn't send you to edit the draft.
        job["build_trouble"] = build_trouble(job)

    applied = [j for j in jobs if j["applied_at"]]
    # An interview is an answer too, whether or not you pressed anything for it (#897).
    talked = interviews.interviewed(conn, booked=True)
    heard = [j for j in applied if j["response_at"] or j["id"] in talked]
    # A rejection is hearing back, but it isn't progress, so replies and rejections are counted apart.
    answered = store.replied(conn)
    replied = [j for j in heard if j["id"] in answered or j["id"] in talked]
    rejected = [j for j in applied if j["status"] == "rejected" and j not in replied]
    days_to_reply = [
        # Calendar days, as Replied counts them for each. Never below 0, as when the day you applied is corrected to today after a reply this morning.
        max((store.local_day(j["response_at"]) - store.day_applied(j)).days, 0)
        for j in replied if interviews.reply_known(j)
    ]
    this_week = [j for j in applied if (j["days_since_applied"] or 0) < 7]
    radar = [j for j in jobs if j["status"] == "new"]

    sendable = [j for j in jobs if j["status"] == "ready" and not j["posting_closed_at"]]
    # Each draft's place in the order to send them, from 1, for the Ready to send column and its page. A posting that
    # came down has none, since that draft can't go, and nor has one being refreshed until its new verdict is in.
    for line_at, job in enumerate(send_order(j for j in sendable if not j["refreshing"]), start=1):
        job["send_place"] = line_at
    # What put each draft that can go where it is in that order, against its neighbour, as To do's Send items, the
    # column and the Ready to send page list them: those whose pass still covers them (#548). It explains the order and
    # never changes it.
    for job in live:
        job["send_why"] = ""
        # Where Score, your own asks, and Fit, Claude's read of your record, fall far apart (#554).
        job["fit_gap"] = fit_disagreement(job, cfg["run"])
    send_reasons(send_order(j for j in sendable if not j["refreshing"] and not j["changed_since_check"]))
    stats = {
        # Ready to send means it can go: a draft whose posting came down can't, though the funnel still has it there.
        "ready": len(sendable),
        "ready_rewriting": sum(bool(j["refreshing"]) for j in sendable),
        "ready_recheck": sum(bool(j["changed_since_check"]) for j in sendable),
        "ready_closed": sum(j["status"] == "ready" and bool(j["posting_closed_at"]) for j in jobs),
        "awaiting": sum(j["status"] == "applied" for j in jobs),
        # As To do lists them under Follow up: a job with mail that may be its reply isn't.
        "follow_ups": sum(j["chase"] == "due" and not j["possible_reply"] for j in live),
        "applied": len(applied),
        "applied_week": len(this_week),
        "heard": len(heard),
        "response_rate": round(100 * len(heard) / len(applied)) if applied else None,
        "replied": len(replied),
        "rejected": len(rejected),
        "ghosted": sum(j["status"] == "ghosted" and bool(j["applied_at"]) for j in jobs),
        "reply_rate": round(100 * len(replied) / len(applied)) if applied else None,
        "median_days_to_reply": statistics.median(days_to_reply) if days_to_reply else None,
        # A job with a round booked counts, as Upcoming lists it, though its status may still say it replied (#558).
        "interviews": len(talked & {j["id"] for j in live}),
        "offers": sum(bool(j["offer_at"]) for j in live),
        "accepted": sum(j["status"] == offers.ACCEPTED for j in jobs),
        "fresh": sum(j["is_new"] for j in radar),
        "possible_ghosts": sum(j["ghost_risk"] for j in radar),
        "to_triage": len(radar),
    }
    # Each job once, at the stage it's at now, so a resume that went out counts as sent and no longer as ready.
    at = lambda *statuses: sum(j["status"] in statuses for j in jobs)
    # Each stage's icon reads the search as a fire assay: panned, forged, tested, in the furnace, melting, weighed, the bead.
    funnel = [
        {"stage": "Prospects", "icon": "pan", "count": at("new")},
        {"stage": "Being tailored", "icon": "anvil", "count": at("shortlisted", "needs_fix")},
        {"stage": "Ready to send", "icon": "streak", "count": at("ready")},
        {"stage": "Waiting to hear", "icon": "furnace", "count": at("applied")},
        {"stage": "Replied", "icon": "crucible", "count": at("responded")},
        {"stage": "Interviewing", "icon": "balance", "count": at("interviewing")},
        {"stage": "Offer", "icon": "cupel", "count": at("offer")},
    ]
    closed_labels = {"accepted": "accepted", "rejected": "rejected", "ghosted": "ghosted", "withdrawn": "withdrawn", "passed": "passed",
                     "closed": "posting closed"}
    # The ones your filters left out are counted apart from the ones you passed on (#815).
    closed = [{"label": label, "count": count} for status, label in closed_labels.items()
              if (count := sum(j["status"] == status and not j["left_out"] for j in jobs))]
    if filtered := sum(bool(j["left_out"]) for j in jobs):
        closed.append({"label": "left out by your filters", "count": filtered})
    brief = conn.execute("SELECT * FROM briefings ORDER BY id DESC LIMIT 1").fetchone()
    briefing = dict(brief) if brief else None
    sign_in = signin.view(conn, cfg)
    # The boards search.toml watches now, and the inbox, as `pyrite queue` and the briefing report them.
    source_rows = discover.watched_status(conn, cfg, demo=IS_EXAMPLE)
    # How many of each board's postings the filters leave out, and why in words, in place of the JSON it's kept as.
    for source in source_rows:
        out = discover.left_out(source)
        # By reason as well, or None where none were counted: mail, and a board last read before they were.
        counted = source.get("left_out") and source["source_key"].split(":", 1)[0] in discover.BOARD_KINDS
        source.update(left_out=sum(out.values()), left_out_why=words.left_out(out), left_out_by=out if counted else None)
        source["partly"] = source["source_key"] == mail.SOURCE_KEY and mail.partly(conn, source["last_error"])
        if source["source_key"] == mail.SOURCE_KEY and source["last_error"]:
            # A Gmail connector that needs you: what to do, and a link to where it's done.
            source["help"] = mail.connector_help(source["last_error"])
            if source["last_error"].startswith(whyfailed.SIGNED_OUT) and (sign_in or not signin.look(conn).out):
                source["sign_in"] = True
                source["last_error"] = ("Claude is signed out, so no mail was read." if (sign_in or {}).get("out")
                                        else "Claude was signed out, so no mail was read. The next board check reads it.")
        # Mail that may be replies, past what one check reads.
        note = {inbox.SOURCE_KEY: inbox.unread_note, mail.SOURCE_KEY: mail.unread_note}.get(source["source_key"])
        source["note"] = (note(conn) if note and not source["last_error"] else "") or None
        # A board whose feed says it isn't there any more: what that means, for the Sources tab to say beside the error.
        kind = source["source_key"].split(":", 1)[0]
        source["gone"] = discover.gone_hint(kind, source["last_error"], bool(source["last_ok"] or source["listed_at"])) or None
        # A board that couldn't be reached at all: what to check, beside urllib's own words for it.
        source["unreachable"] = discover.unreachable_hint(kind, source["last_error"]) or None
        # The failure in plain words, for the status line and the Sources tab. Mail's are its own already.
        source["said"] = discover.error_words(source["last_error"]) if source["last_error"] and kind in discover.BOARD_KINDS else source["last_error"]
        # Where a failing board is mended, when it's one you can mend: its address, under Companies to watch.
        source["mend_in_companies"] = discover.mended_in_companies(kind, source["last_error"])
    if not IS_EXAMPLE:
        # A board added since the last check: listed as not read yet. The demo's boards are its own, all read.
        source_rows += discover.unread_boards(conn, cfg)
    if last_run:
        out = last_run["stats"].get("left_out") or {}  # A check from before these were counted has none.
        last_run = {**last_run, "left_out": sum(out.values()), "left_out_why": words.left_out(out), "again": " ".join(words.again(last_run["stats"]))}
    # Most urgent first, by each item's tier (#534). The sort keeps the order within a tier, so setup's own items stay
    # in the order doctor gives them, and the drafts to send in the order to send them.
    runs, waiting = tasks.latest(conn), tasks.waiting(conn)
    for kind, run in runs.items():
        if (run.get("problem") or {}).get("cause") == "signin" and (step := signin.next_step(conn, sign_in, kind == tasks.CLAUDE)):
            run["problem"]["next"] = step
    not_ready = {kind: why for kind in tasks.LABELS if kind != tasks.AI_USAGE and (why := tasks.not_ready(kind))}
    # What each Claude button would spend, from the postings waiting, the drafts in line, the limits and past runs (#552).
    spent = spend.estimates(conn, cfg, judge=sum(map(worth_judging, live)), in_line=len(line),
                            # One Claude is rewriting now isn't written twice, as the button's own count has it (#575).
                            batch=sum(not j["refreshing"] for j in line))
    orders = sorted(signin.orders(sign_in) + offers.answer_orders(live, date.fromisoformat(today)) + _setup_orders(cfg) + _nothing_kept_order(jobs, last_run)
                    + _judge_order(live, cfg, runs, waiting, not_ready.get(tasks.CLAUDE), spent["runs"][tasks.CLAUDE],
                                   calllimit.judge_said(conn, cfg))
                    + _orders(live, cfg["run"].get("fix_attempts", DEFAULT_FIX_ATTEMPTS), alerts, ghost_after_days(cfg))
                    + _unread_order(cfg) + (_gaps_order(gaps.view(conn, ROOT)) if _facts_now() is not None else [])
                    + worksearch.reminders(conn, cfg) + recorded_twice.orders(conn) + interviews.orders(conn)
                    + _round_orders(conn, preps, live, date.fromisoformat(today)) + _draft_closed_orders(conn)
                    + _mention_orders(store.open_mentions(conn), live, date.fromisoformat(today)),
                    key=lambda order: order["rank"])
    _badges(orders, jobs)
    # The to-do list has them all. A job says only the one it shows, so each email's text isn't sent once for every job.
    for job in live:
        if job["possible_reply"]:
            job["possible_reply"] = {key: value for key, value in job["possible_reply"].items() if key not in ("waiting", "job")}
    if briefing:
        for part in ("failed", "lost", "held"):
            if found := _report_part(briefing, part):
                briefing[part] = found
                if found.get("cause") == "signin" and (step := signin.next_step(conn, sign_in, True)):
                    found["next"] = step
        _report_moved(conn, briefing, jobs, orders)
    # What the header counts as ready to send: what To do lists under Send, so the two never disagree (#525). A draft to
    # check again isn't, and is counted apart.
    stats["to_send"] = sum(order["kind"] == "Send" for order in orders)
    # Of those, how many have warnings under Worth a look, which the header's tooltip says (#582).
    stats["to_send_warned"] = sum(order["kind"] == "Send" and bool(order.get("worth_a_look")) for order in orders)
    for job in jobs:
        # The company it's listed under on Companies, and whether that has lately shown it's interested.
        job["company_key"] = companies.listed_as(job["company"])
        job["they_want"] = job["company_key"] in context.keen
        # What the board changed in the posting after a draft to send was written, and whether writing it again loses your edits (#764).
        if job["status"] == "ready" and (changed := discover.changed_since_drafted(conn, job)):
            job["posting_changed"], job["hand_edited"] = changed, drafts.hand_edited(conn, job["id"])
    return {
        "jobs": jobs,
        # Every employer with a job here or an interest logged, with what's new and what's been done (companies.py).
        "companies": companies.view(conn, jobs, source_rows, cfg.get("manual_check", [])),
        "company_signs": companies.SIGNS,
        "stats": stats,
        "funnel": funnel,
        "closed": closed,
        # The offer you took, while the search it ended stands, for the Offer page to wrap up. None otherwise.
        "taken": (offers.standing(jobs) or {}).get("id"),
        "orders": orders,
        "inbox": _inbox(orders),
        "places": _places(),
        "alerts": alerts,
        "sources": source_rows,
        # What was left out for its wording, for Sources to list with Keep it (#775).
        "left_out_for_wording": [{**each, "url": safe_url(each["url"])} for each in discover.left_out_for_wording(conn, cfg)],
        "manual_check": cfg.get("manual_check", []),
        "last_run": last_run,
        "briefing": briefing,
        "before_send": cfg.get("dashboard", {}).get("before_send", []),
        # The [run] settings Being tailored explains the line by: how many drafts a run writes, the score one needs
        # unpicked, how many tries a failed one gets, whether a letter is written and how near a deadline is near.
        "run": _run_settings(cfg),
        # Which of your dealbreakers are set, by key, so Being tailored can say where to set some when none are.
        "dealbreakers_on": dealbreakers.on(cfg),
        # Each state's name by its letters, so Hide places on Prospects takes either.
        "states": scoring.US_STATES,
        # Home, the miles round it and the cities you named, for the map on Prospects.
        "map": mapped.about(cfg),
        # The currency [pay] compares ranges in, so the Prospects tab's lowest pay leaves another currency's alone.
        "pay_currency": pay.settings(cfg)["currency"],
        # This week's work search against the rule, for the rail. None until a rule and a claim_start are set.
        "work_search": worksearch.this_week(conn, cfg),
        # Whether the rail shows Work search at all: off for someone not claiming benefits (#553).
        "work_search_on": worksearch.on(cfg),
        # Whether J, K, T, P, / and ? are keys, under Settings › Dashboard (#581). Off for a screen reader's own letters.
        "letter_keys": cfg.get("dashboard", {}).get("letter_keys", True) is not False,
        # Whether Prospects' map offers Sized by jobs, an experiment that's off until it's turned on in Settings › Dashboard.
        "sized_map": cfg.get("dashboard", {}).get("sized_map") is True,
        # What each fit and the assay mean, from the guide's page of words, for their hints (#572).
        "means": guide.means(),
        "usage": claude_code.usage(conn),
        # What each Claude button would spend, said in its question, and Settings › Daily run's worst case (spend.py).
        "spend": spent,
        # What each Claude button's run sends and to whom, said in its question or beside it (sends.py, #542).
        "sends": sends.view(cfg, ROOT),
        # The same in short for the daily run and Tailor these now, as their questions say it, after the estimate (#574).
        "sends_brief": sends.brief(cfg, ROOT),
        "tasks": runs,
        # Scheduled runs waiting their turn behind a pan or the other writing run, by kind, so they don't look lost.
        "waiting": waiting,
        # Runs this workspace can't start at all yet, with why, so their buttons say so instead of being pressed.
        # The AI usage review says its own on its Profile section, since what it waits for is evidence, not setup.
        "not_ready": not_ready,
        "demo": IS_EXAMPLE,
        # Whether Settings › Daily run has the scheduled runs paused, and till when (interviews.py).
        "paused": interviews.paused(conn),
        # Pyrite's own health: each check's state, for the status line (health.py).
        "health": health.view(conn, cfg),
        # Claude signed out, or soon to be, and the sign-in going, for Sign in to Claude wherever it shows (signin.py).
        "sign_in": sign_in,
        "setup": setup_info(),
        # How far a new workspace's guided setup has got, for the rail. None when no setup is going.
        "guide": profile.progress(),
    }


def _nothing_named() -> bool:
    """Whether this dashboard opened with no workspace named, and none has been since, as by `pyrite init` in a terminal."""
    try:
        return store.NEEDS_SETUP and store.nothing_named()
    except (OSError, SystemExit):
        return False  # A .pyrite-home that can't be read may name one.


def setup_info() -> dict[str, Any] | None:
    """What the page's Make your workspace form starts from, or None once a workspace is named."""
    if not _nothing_named():
        return None
    return {"suggested": str(store.CODE_ROOT.parent / SETUP_FOLDER), "code_folder": str(store.CODE_ROOT),
            "git": shutil.which("git") is not None}
