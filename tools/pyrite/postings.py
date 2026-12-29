"""Postings you add yourself, and finding one already tracked.

The dashboard's Add a posting form and `pyrite add` both come here, so a posting goes in the same way from either: at the
front of the line, scored in full, and never twice under the same link.
"""
import hashlib
import json
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse

from . import discover, interviews, store, tracking, words
from . import score as scoring
from .sources import find_comp, strip_invisible
from .store import log_event, now

MAX_NAME = 200  # A company, title or location you add by hand.


def safe_url(url: str) -> str:
    url = (url or "").strip()
    return url if urlparse(url).scheme in ("http", "https") else ""


# Parameters a link picks up from where it was shared, which say nothing of which posting it is (#365): a board's own
# "where from", as ?gh_src= and ?lever-source[]=, and the usual campaign and click tags. Any other parameter, as a
# careers page's ?gh_jid=, can name the posting, so it's kept.
TRACKING_PARAMS = {"gh_src", "lever-source", "lever-origin", "lever-via", "ashby_src", "fbclid", "gclid", "dclid",
                   "msclkid", "mc_cid", "mc_eid", "_hsenc", "_hsmi", "igshid", "trk", "trackingid", "refid"}
# Hosts that serve the same postings at the same paths.
SAME_HOSTS = {"job-boards.greenhouse.io": "boards.greenhouse.io"}
# Workday's hosts, which tag a link with where it was reached from, as ?source=LinkedIn or ?src=JB-10060, and serve a
# posting with its locale first in the path or without it: /en-US/External/job/... is /External/job/....
_WORKDAY = re.compile(r"(?:^|\.)(?:myworkdayjobs|myworkdaysite)\.com$")
WORKDAY_TRACKING = {"source", "src"}
_LOCALE = re.compile(r"^/[a-z]{2}(?:[-_][a-z]{2})?(?=/)", re.I)
# What a posting's apply page adds to its path, /<board>/<posting>, where it's a page of its own.
APPLY_PAGES = {"jobs.lever.co": "apply", "jobs.eu.lever.co": "apply", "jobs.ashbyhq.com": "application"}


def _tracking(name: str, host: str = "") -> bool:
    name = name.lower().removesuffix("[]")
    return name.startswith("utm_") or name in TRACKING_PARAMS or (name in WORKDAY_TRACKING and bool(_WORKDAY.search(host)))


def workday_posting(path: str) -> str:
    """A Workday path without what the posting's apply page adds to it: /apply, then maybe how, as /apply/applyManually,
    after the posting's own part, which ends in an underscore and its number, so a place or a title called Apply isn't
    one."""
    steps = path.split("/")
    at = next((i for i, step in enumerate(steps) if step == "apply" and "_" in steps[i - 1]), len(steps))
    return "/".join(steps[:at])


def _path(parts) -> str:
    """A link's path as two copies of it share: without a trailing slash, a Workday locale, or what the posting's apply
    page adds to it (#866)."""
    path, host = parts.path.rstrip("/"), parts.hostname or ""
    if _WORKDAY.search(host):
        return _LOCALE.sub("", workday_posting(path))
    steps = path.split("/")
    return "/".join(steps[:3]) if len(steps) == 4 and steps[3] == APPLY_PAGES.get(host) else path


def same_posting(url: str) -> str:
    """A link in the form every copy of it shares: no fragment, no trailing slash, the host in lower case, no tracking
    parameter, with the rest in order, no locale in a Workday path, and the posting's page for its apply page. "" for
    text that's no link."""
    try:
        parts = urlparse(url.strip())
    except ValueError:  # Half an address, as "https://[x/".
        return ""
    if not parts.netloc:
        return ""
    host = parts.netloc.lower()
    query = urlencode(sorted((name, value) for name, value in parse_qsl(parts.query, keep_blank_values=True)
                             if not _tracking(name, parts.hostname or "")))
    return f"{SAME_HOSTS.get(host, host)}{_path(parts)}?{query}"


def another_posting(url: str, other: str) -> bool:
    """Whether two links are to two postings on one site. A link elsewhere, as to a company's own page, may be the same one."""
    one, two = same_posting(url), same_posting(other)
    return bool(one and two) and one != two and one.partition("/")[0] == two.partition("/")[0]


def tracked_by_url(conn, url: str):
    """The job already tracked at this link, whoever found it, or None. Two postings can share a title, but not a link."""
    wanted = same_posting(safe_url(url))
    if not wanted:
        return None
    # Only links with the same path can be the same posting, so only those are read in full.
    path = _path(urlparse(safe_url(url)))
    rows = conn.execute("SELECT id, company, title, status, url FROM jobs WHERE url != '' AND instr(url, ?) > 0 "
                        "ORDER BY id", (path,)).fetchall()
    return _application(conn, next((row for row in rows if same_posting(row["url"]) == wanted), None))


def _application(conn, job):
    """The job that's the application, for one you said is a second record of it, or the job itself."""
    if job is None:
        return None
    kept = store.application_of(conn, job["id"])
    return job if kept == job["id"] else store.get_job(conn, kept)


def tracked_by_role(conn, company: str, title: str):
    """The newest job already tracked with this company and title, in any status, or None. One your filters left out
    isn't one you've dealt with, so it doesn't count. The company's name may be spelled another way, and titles are
    compared as the sweep compares a repost's. Another link to the same role, such as an aggregator's copy of a board's posting, would
    otherwise go in as a second job at the front of the line, to be tailored, and maybe sent, a second time."""
    wanted, employer = discover.norm_title(title), interviews.employer_key(company)
    rows = conn.execute("SELECT id, company, title, status FROM jobs WHERE left_out IS NULL ORDER BY id DESC").fetchall()
    return _application(conn, next((row for row in rows if interviews.employer_key(row["company"]) == employer
                                    and discover.norm_title(row["title"]) == wanted), None))


class SameRole(ValueError):
    """A posting being added has the company and title of a job already tracked, and wasn't asked for anyway. Another
    place or another team can be another opening, so it's a question for you, not a refusal."""

    def __init__(self, job) -> None:
        super().__init__(f"You already have {job['company']}: {job['title']}, as job {job['id']} ({words.status_name(job['status'])}).")
        self.job = job


def add_manual_job(conn, cfg, company, title, url="", location="", description="", anyway=False) -> int:
    """A posting you found yourself always goes in, whatever the filters think, judged ahead of the boards' postings,
    and marked as added by you, which isn't a pick: a stretch you add is still written after the better fits (#539). One already
    tracked at the same link isn't added twice: that job's number comes back instead. Without a link, the same company,
    title, place and text is the same posting. Another link, place or text with a company and title already tracked
    raises SameRole unless `anyway`, since it may be the same job listed twice, or may be another opening."""
    company, title, url, location, description = map(strip_invisible, (company, title, url, location, description))  # As a board's are.
    company, title = company.strip(), title.strip()
    if not company or not title:
        raise ValueError("Company and title are required.")
    for label, value in (("Company", company), ("Title", title), ("Location", location.strip())):
        if len(value) > MAX_NAME:
            raise ValueError(f"{label} is over {MAX_NAME} characters. Shorten it, and paste the rest into the description.")
    url = safe_url(url)
    known = tracked_by_url(conn, url)
    if known:
        if store.get_job(conn, known["id"])["left_out"]:
            # Asked for by you, so it's kept whatever your filters think, as any posting you add is (#815).
            store.set_status(conn, known["id"], "new", "Added by you")
            discover.score_returned(conn, known["id"], cfg)
        return known["id"]
    text = hashlib.sha1(description.encode(), usedforsecurity=False).hexdigest()
    source_id = hashlib.sha1(f"{company}|{title}|{url}|{location}|{text}".encode(), usedforsecurity=False).hexdigest()[:16]
    existing = conn.execute(
        """SELECT id FROM jobs WHERE source_key = 'manual' AND (source_id = ?
               OR (company = ? AND title = ? AND url = ? AND location = ? AND description = ?))""",
        (source_id, company, title, url, location, description),
    ).fetchone()
    if existing:
        return store.application_of(conn, existing["id"])
    same = tracked_by_role(conn, company, title)
    if same and not anyway:
        raise SameRole(same)
    # Scored in full even where a filter would refuse it, so the score says how it compares rather than a flat 0.
    verdict = scoring.evaluate(title, location, "", description, cfg, company, added=True, link=url)
    ts = now()
    cursor = conn.execute(
        f"""INSERT INTO jobs (id, source_key, source_id, company, title, location, location_kind, url, description, comp,
               first_seen, last_seen, score, score_reasons, track, flags, status, status_changed_at, priority)
           VALUES ({store.NEW_JOB_ID}, 'manual', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'new', ?, 0)""",
        (source_id, company, title, location, verdict.location_kind, url, description, find_comp(description, title), ts, ts,
         verdict.score, json.dumps(verdict.reasons), verdict.track or scoring.ADDED_TRACK,
         json.dumps(verdict.flags), ts),
    )
    # Added beside a job with the same company and title, its timeline says which, so the two are easy to tell apart.
    log_event(conn, cursor.lastrowid, "found", f"Added by you, beside job {same['id']}, which has the same company and title"
              if same else "Added by you")
    discover.meet_again(conn, company, title, location, url)
    return cursor.lastrowid


def add_posting(conn, cfg, body: dict[str, Any]) -> dict[str, Any]:
    """The Add a posting form: a posting you found, or with a day applied, one you've already sent, and with an outcome,
    an earlier application and what came of it, as `profile/seed.toml` has them. Nothing is added unless all of it
    goes in. Answers the job's number, with `existing` and its status for one already tracked, at that link or with all
    the same details, or `same` for a company and title already tracked, which the form asks about before adding. With
    a day applied, one already tracked says, as `application`, what tracking.readd_applied did, with the status it
    `was` and the day it was sent."""
    applied_on, outcome = str(body.get("applied_on") or ""), str(body.get("outcome") or "")
    if outcome and not applied_on:
        raise ValueError("An outcome goes with the day you applied. Give that day too.")
    if outcome and outcome not in tracking.OUTCOMES:
        raise ValueError("Pick one of the outcomes listed.")
    if applied_on:
        tracking.past_day(applied_on, "The day you applied")
    newest = conn.execute("SELECT COALESCE(MAX(id), 0) FROM jobs").fetchone()[0]
    application, was = "", ""
    conn.execute("SAVEPOINT add_posting")
    try:
        job_id = add_manual_job(
            conn, cfg, str(body.get("company", "")), str(body.get("title", "")),
            str(body.get("url", "")), str(body.get("location", "")), str(body.get("description", "")),
            anyway=body.get("anyway") is True,
        )
        follow_up = cfg["run"]["follow_up_days"]
        if applied_on and job_id > newest:
            tracking.record_applied(conn, job_id, applied_on, "", follow_up)
            tracking.record_outcome(conn, job_id, outcome or "applied", follow_up)
        elif applied_on:
            # One already tracked has its one application recorded or put back, not a second (#315). Undo on its panel
            # takes that back, as after a status button there.
            was = store.get_job(conn, job_id)["status"]
            before = tracking.before_change(conn, job_id)
            application = tracking.readd_applied(conn, job_id, applied_on, outcome, follow_up)
            tracking.keep_undo(conn, job_id, before)
    except SameRole as same:
        conn.execute("ROLLBACK TO add_posting")
        conn.execute("RELEASE add_posting")
        # Nothing was added. The form asks whether to open that job or add this one anyway.
        return {"same": {key: same.job[key] for key in ("id", "company", "title", "status")}}
    except BaseException:
        conn.execute("ROLLBACK TO add_posting")
        conn.execute("RELEASE add_posting")
        raise
    conn.execute("RELEASE add_posting")
    if job_id <= newest:
        job = store.get_job(conn, job_id)
        found = {"id": job_id, "existing": True, "status": job["status"]}
        if application:
            found.update(application=application, was=was, applied_at=job["applied_at"], applied_day=job["applied_day"])
        return found
    return {"id": job_id}
