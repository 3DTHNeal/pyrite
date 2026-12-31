"""Pull postings from every watched company, filter, rank and store the keepers."""
import hashlib
import json
import queue
import re
import sqlite3
import threading
from bisect import bisect_right
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager, suppress
from datetime import UTC, date, datetime, timedelta
from functools import partial
from http.client import HTTPException
from pathlib import Path
from typing import Any, cast
from urllib.error import HTTPError
from urllib.parse import parse_qs, unquote, urlparse

from assay import seal

from . import backup, checks, deadline, drafthold, link, nearby, net, quality, runstop, sources, store, tracking, words
from . import score as scoring
from .store import (
    ACTIVE,
    AUTO_GHOSTED,
    AUTO_WAITING,
    NEW_JOB_ID,
    REPLY_DETECTED,
    ROOT,
    SCORING_SETTINGS,
    SCORING_VERSION,
    STATUSES,
    ConfigError,
    get_job,
    get_meta,
    ghosted_by_board_check,
    load_config,
    local_day,
    log_event,
    now,
    places_listed,
    possible_replies,
    quiet_days_since,
    record_listing,
    scoring_version,
    set_meta,
    set_status,
)
from .util import dedupe_key, employer_key

# How much of a posting's vocabulary must match for an edited repost to count as the same job.
NEAR_TWIN_OVERLAP = 0.85
# How many of their title words two postings under one requisition id must share. Below it, the id was reused for another job.
SAME_REQUISITION_TITLE_OVERLAP = 0.5
# Workday ends a posting's link with its requisition id, and adds -1, -2 and so on when the requisition is posted again.
WORKDAY_REQUISITION = re.compile(r"_([A-Za-z]*-?\d[\w-]*?)(?:-\d{1,2})?$")
# Short forms boards use in titles, so "Sr. Firmware Engr" and "Senior Firmware Engineer" read as one title.
TITLE_WORDS = {"sr": "senior", "jr": "junior", "mgr": "manager", "engr": "engineer", "eng": "engineer", "dir": "director",
               "assoc": "associate", "tpm": "technical program manager"}
# The jobs whose posting a pan watches: every one still in play, and the ones your filters left out, which may come back.
WATCHED = f"(status IN ({','.join('?' * len(ACTIVE))}) OR left_out IS NOT NULL)"
# Days a sent application's posting can be down, with nothing heard, before it counts as ghosted. 0 turns this off.
DEFAULT_GHOST_AFTER_DOWN_DAYS = 14
# How a pass set because a posting's deadline went by starts, so Undo pass sticks: the sweep passes on a job once.
AUTO_PASSED = "Passed automatically: its deadline"
# Jobs a passed deadline can still pass on: anything not yet sent.
NOT_SENT = tracking.NOT_SENT
# How the sweep notes putting a closed prospect back, so a rescore can tell that from a status you set.
BACK_UP = "The posting is back up"
# Jobs the sweep closes when their posting comes down, and puts back as they were if it comes back.
CLOSED_BY_SWEEP = NOT_SENT
# The longest a check spends asking links whether their postings are still up, in minutes, and how many of one site's go
# without an answer, one after another, before it leaves the rest of that site's for the next check.
LINK_MINUTES = 10
LINK_MISSES = 3
# And how much longer it may spend asking again the ones that said their page is gone, so running out of time never
# leaves a dead link standing.
LINK_MINUTES_AGAIN = 2
# Days a job closed for a dead link is still asked about, in case the site was only having a bad morning. One its board
# still lists is asked about for as long as it does.
LINK_ASKED_AGAIN_DAYS = 14
# Days after its closing date a job its board still lists has its text read at each check, in case the date moved. After
# that, only where the board's list says something else of it.
PAST_ASKED_DAYS = 30
# Who can say a listing's page is gone.
GONE_BY = (store.BY_YOU, store.BY_LINK)
# How many of a board's jobs have to say their page is gone, every one asked about, before that says something about the
# site instead: a careers page that was moved or broke. With fewer, the links of a few more postings the board lists are
# asked, and any of those that works says the site is well.
WHOLE_SITE = 3
OTHERS_ASKED = 2
# When pans began judging places by name alone because the Census list that measures miles from home was missing. The
# postings they left out for their place are judged again once it's here.
PLACES_MISSING_SINCE = "places_missing_since"
# The settings the postings left out for their title or place were last judged with (score.settings_used). Once they
# change, as a save on the Profile tab changes them, the next pan reads again the ones the change lets in.
LEFT_OUT_SETTINGS = "left_out_settings"
# What a rescore logs on a prospect your filters stop taking, with the reason as the detail, and on one they take again. The
# job is never deleted (#815): while it's left out its status is "passed" and jobs.left_out has the reason, which tells it
# from one you passed on. set_status clears the reason, so any status you set makes the job yours.
LEFT_OUT, LET_IN = "left_out", "let_in"
# The scoring version the postings left out before were last read again for (_read_newer_scoring).
LEFT_OUT_VERSION = "left_out_version"
# When postings left out before their places were read one by one (#763) began to be read again and the last day some were,
# or "done". So many a day at most, since each may cost a board a request.
PLACES_AGAIN = "places_read_again"
PLACES_AGAIN_A_DAY = 100
# The last day some of the postings dropped for their wording before their text was kept were read again (#775). The two share
# the day's number.
WORDING_AGAIN = "wording_read_again"
# The reasons that come from a sentence of the posting's rather than from your filters. One left out for these keeps its text,
# is listed on Sources with the sentence and Keep it, and is forgotten once no board has listed it for this many days (#775).
WORDING = ("not_open", "scam", "expired")
WORDING_DAYS = 90
_WORDING = "IN ('not_open', 'scam', 'expired')"
# Events Pyrite logs on a prospect by itself, which say nothing about whether you've acted on it. "seen" is the
# dashboard's marker for a prospect you've opened, and opening one isn't deciding about it. "triage_failed" and
# "tailor_failed" are daily's for a Claude call that failed on it, which is Pyrite's doing, not yours, and so is
# "limit_cut", a try your limit left for the next run, and a posting Claude gave no clear verdict on or had no text of.
MOVED = "listing_moved"  # A job's own listing came down, or a better place turned up, so it follows another of its listings.
OTHER_SPELLING = "other_spelling"  # A listing of the job gives its employer's name another way (#769).
CLOSING_MOVED = "closing_moved"  # Its board gives another closing date than the text it was found with, or none (#764).
EDITED = "posting_changed"  # Its board changed what the posting says, other than its closing date (#764).
# The best place first: a job open in several is the one nearest what you want.
BEST_PLACE = ("local", "remote", "unknown", scoring.ELSEWHERE)
UNPROMPTED_EVENTS = ("found", LEFT_OUT, LET_IN, MOVED, CLOSING_MOVED, EDITED, OTHER_SPELLING, "linked", "reposted", "redated", "posting_down",
                     "posting_up", "seen", REPLY_DETECTED, "triage_failed", "tailor_failed", "limit_cut", store.NO_VERDICT, store.NO_TEXT,
                     store.READ_AS_RECEIPT, store.CAME_BEFORE, store.MAY_BE_ABOUT)


# How many postings stored or left out without their text a day's board checks ask for, and where they keep their place:
# the day, how many were asked for in it, the last one, and when this began.
TEXTS_A_DAY = 25
TEXTS_READ = "texts_read"


def _watchlist(cfg: dict[str, Any]) -> list[tuple[str, str, Any]]:
    watch = cfg.get("watch", {})
    out = []
    for kind in sources.FEEDS:
        out += [(kind, board, name) for board, name in watch.get(kind, {}).items()]
    out += [("workday", tenant, spec) for tenant, spec in watch.get("workday", {}).items()]
    return out


def watched_status(conn, cfg: dict[str, Any], demo: bool | None = None) -> list[dict[str, Any]]:
    """Each source's row of source_status that search.toml watches now, and the inbox's by the way it's read now. A board
    taken out of it isn't checked any more, and nor is mail by the other way, so its last good read, or its last error,
    would otherwise be reported for good: as working on the Sources tab, or as failing in `pyrite queue` and the morning
    briefing. The demo's boards are made up, and the
    example's search.toml can't watch them without asking real boards for companies that don't exist, so the demo
    lists every one. `demo` says whether this is the demo, and is the example workspace's flag unless given."""
    every = store.IS_EXAMPLE if demo is None else demo
    watched = {f"{kind}:{ident}" for kind, ident, _ in _watchlist(cfg)}
    watched.add("inbox:gmail" if (cfg.get("inbox") or {}).get("source") == "gmail" else "inbox:imap")
    return [{**dict(row), **board_verdict(row)} for row in conn.execute("SELECT * FROM source_status ORDER BY company")
            if every or row["source_key"] in watched]


def board_verdict(row) -> dict[str, str]:
    """What came of reading a board, from its row of source_status, for everything that says so to go by: its `state`,
    that in words, and what there is to say `about` it. Nothing for mail, which says its own. "failing", or "working"; or
    "quiet", one that listed postings and has listed none since an earlier day, and "empty", one never seen with any, which
    answer as they should: a small company often has nothing open, so neither is ever an alert (#772)."""
    kind = row["source_key"].partition(":")[0]
    if kind not in BOARD_KINDS:
        return {}
    missed = json.loads(row["missed"] or "{}")
    if row["last_error"]:
        return {"state": "failing", "state_said": "Failing", "about": " ".join(filter(None, (
            words.missed_names(missed), words.garbled(missed), words.unsaved(missed), words.others_unread(missed))))}
    searched = kind == "workday"  # Which gives only what its searches and the places near you find.
    if row["empty_since"] and not row["listed_at"]:
        return {"state": "empty", "state_said": "Nothing found yet" if searched else "Nothing listed yet",
                "about": ("Your Workday searches have found nothing here yet. Check the site's address against the company's careers "
                          "page, and the searches under Companies to watch.") if searched else f"It has never listed a posting here. {CHECK_ADDRESS}"}
    if row["empty_since"] and local_day(row["last_ok"]) > local_day(row["empty_since"]):
        day = local_day(row["empty_since"])
        since = f"{day:%B} {day.day}" + (f", {day.year}" if day.year != local_day(now()).year else "")
        return {"state": "quiet", "state_said": f"{'Finding' if searched else 'Listing'} nothing since {since}",
                "about": f"{'Your Workday searches found postings here' if searched else 'It listed postings'} before that. The company "
                         "may have moved its jobs to another board, so check its careers page. No job is closed for this."}
    return {"state": "working", "state_said": "Working", "about": f"{words.missed(missed)} {words.TRIED_AGAIN}" if missed else ""}


# For a board that answers and lists nothing.
CHECK_ADDRESS = "A small company may have nothing open, but check the board's address against its careers page."


def unread_boards(conn, cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """The boards search.toml watches that no run has read yet, as rows like source_status's, each marked unread. The
    Sources tab lists them, so a board just added isn't missing from it until the next check."""
    read = {row["source_key"] for row in conn.execute("SELECT source_key FROM source_status")}
    return [{"source_key": f"{kind}:{ident}", "company": _company(ident, spec), "last_run": None, "last_ok": None,
             "last_error": "", "last_count": 0, "left_out": 0, "left_out_why": "", "unread": True}
            for kind, ident, spec in _watchlist(cfg) if f"{kind}:{ident}" not in read]


def watch_problem(kind: str, ident: str, spec) -> str:
    """What's wrong with how one watched company is written in search.toml, or "" if nothing is. Workday needs a
    table of three settings, and the other boards a name, so the one written the other's way says which it needs."""
    # A key that would put another host into its feed's address is refused at every run, not only on the Profile tab.
    if kind in NEW_KINDS and board_problem(kind, ident):
        return f"[watch.{kind}] in profile/search.toml: {board_problem(kind, ident)}"
    if kind == "workday":
        if isinstance(spec, dict) and all(isinstance(spec.get(key), str) and spec[key].strip() for key in ("name", "wd", "site")):
            tenant, another, site = ident.partition("/")
            if not WORKDAY_TENANT.fullmatch(tenant) or not WORKDAY_WD.fullmatch(spec["wd"]):
                return board_problem(kind, tenant, spec["wd"], spec["site"])
            # The key is what tells one site's jobs from another's, so it can't name a site that isn't the one read.
            if another and site.casefold() != spec["site"].strip().casefold():
                return (f'[watch.workday] "{ident}" in profile/search.toml names the site {site or "nothing"}, and its site is '
                        f'{spec["site"].strip()}. Write the same one in both.')
            return ""
        written = f'"{ident}"' if "/" in ident else ident
        return (f"[watch.workday] {ident} in profile/search.toml needs a name, wd and site, written as "
                f'{written} = {{ name = "Company", wd = "wd1", site = "External" }}, with the wd and site from its careers page address.')
    if isinstance(spec, str) and spec.strip():
        return ""
    if kind == "lever":
        if (isinstance(spec, dict) and set(spec) <= {"name", "eu"} and isinstance(spec.get("name"), str)
                and spec["name"].strip() and isinstance(spec.get("eu", False), bool)):
            return ""
        return (f'[watch.lever] {ident} in profile/search.toml should be the company\'s name, written as {ident} = "Company", '
                f'or {ident} = {{ name = "Company", eu = true }} for a board on Lever\'s EU site, jobs.eu.lever.co.')
    written = f'"{ident}"' if kind == "oracle" else ident  # Its dots and slash need quotes in a key.
    return f'[watch.{kind}] {ident} in profile/search.toml should be the company\'s name, written as {written} = "Company".'


def lever_eu(spec) -> bool:
    """Whether a [watch.lever] board is on Lever's EU site, written as { name = "Company", eu = true }."""
    return isinstance(spec, dict) and spec.get("eu") is True


def _read_feed(kind: str, ident: str, spec, company: str) -> list[sources.Posting]:
    """One board's listing, other than Workday's, from the feed its entry names."""
    read = cast(Callable[..., list[sources.Posting]], sources.FEEDS[kind])
    if kind == "lever" and lever_eu(spec):
        return read(ident, company, eu=True)
    return read(ident, company)




def watch_problems(cfg: dict[str, Any]) -> list[str]:
    """watch_problem for every watched company that has one."""
    return [problem for kind, ident, spec in _watchlist(cfg) if (problem := watch_problem(kind, ident, spec))]


# The boards whose posted date is the day a listing was published, which a board can move forward to make an old
# listing look new, so a pan checks it for re-dates (Workday's comes from its search). Lever and Personio report the day
# a listing was created, which never moves, and Greenhouse falls back to the day it was last edited, which moves with
# every edit.
REDATED_BOARDS = ("ashby", "smartrecruiters", "recruitee", "teamtailor", "workable", "oracle")

# The boards Pyrite reads, as the Profile tab names them.
BOARD_KINDS = {"greenhouse": "Greenhouse", "lever": "Lever", "ashby": "Ashby", "smartrecruiters": "SmartRecruiters",
               "recruitee": "Recruitee", "personio": "Personio", "teamtailor": "Teamtailor", "workable": "Workable",
               "oracle": "Oracle", "workday": "Workday"}
# The boards whose key is the first label of their careers site's host, as acme in acme.recruitee.com. Their feed is on
# that host too, so the key is a host label and no more: no dot, so it can't name some other host.
# The boards added in December 2026, whose keys are checked at every run as the Profile tab checks them. The older
# boards' keys were never checked there, and a watchlist that works shouldn't start failing.
NEW_KINDS = ("smartrecruiters", "recruitee", "personio", "teamtailor", "workable", "oracle")
SUBDOMAIN_KINDS = ("recruitee", "personio", "teamtailor")
# What a board's key may be. Each one is put into the address of its board's own feed, so nothing in it may change
# which site that address names: no slash, colon, at sign, question mark or anything else that ends a path segment.
BOARD_KEY = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9_.-]{0,78}[A-Za-z0-9])?")
# An Ashby board is its company's job board name, which may hold spaces and other punctuation, as "Acme Labs" in
# jobs.ashbyhq.com/Acme%20Labs. Its feed address takes it percent-encoded, every character but a letter, digit, _ . -
# or ~, so nothing in it can end the path segment it's in. It starts with a letter or digit, so it's never . or .., and
# holds no slash, backslash, %, ? or #, so even decoded at the other end it can't read as a path, a query or another
# encoding.
ASHBY_BOARD = re.compile(r"[^\W_](?:[\w .,&'()+!-]{0,98}[\w.,&'()+!-])?")
# How many pages each Workday search may read, and how many it reads when [workday] max_pages isn't set. Each page is
# a request to every watched Workday site, for every search.
WORKDAY_PAGES = (1, 10)
DEFAULT_WORKDAY_PAGES = 2
# A Workday tenant is the first label of its host, <tenant>.<wdN>.myworkdayjobs.com, so it's a host label and no more. A
# company's first site is watched under its tenant alone, as every one was before it could have two, and another under
# "tenant/Site" (#796): its own board, as an Oracle site is, so changing or removing one says nothing of the other's jobs.
WORKDAY_TENANT = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")
WORKDAY_WD = re.compile(r"wd\d{1,3}")
WORKDAY_SITE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}")
# The language a Workday careers address may start with, as in /en-US/External.
WORKDAY_LOCALE = re.compile(r"[a-z]{2}(?:-[A-Za-z]{2})?")
WORKDAY_HOST = re.compile(r"([a-z0-9-]+)\.(wd\d{1,3})\.myworkdayjobs\.com")
# Workday's other careers host, <tenant>.<wdN>.myworkdaysite.com/recruiting/<tenant>/<site>, often without the tenant
# in front. It names the same tenant, server and site, so the board is read from its myworkdayjobs.com feed as any other.
WORKDAY_SITE_HOST = re.compile(r"(?:([a-z0-9-]+)\.)?(wd\d{1,3})\.myworkdaysite\.com")
# An Oracle Recruiting board's host is <company>.fa.<data centre>.oraclecloud.com, and a company can have more than one
# careers site there, each the part of its address after /sites/. So a board's key is both, as "acme.fa.us2/CX_1": two
# sites are two boards, and changing the site is another board, which closes nothing found on the first.
_ORACLE = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.fa\.[a-z0-9]{2,12}"
ORACLE_KEY = re.compile(rf"{_ORACLE}/{WORKDAY_SITE.pattern}")
ORACLE_HOST = re.compile(rf"({_ORACLE})\.oraclecloud\.com")
# Each board's careers page and feed hosts, and how many path parts come before the board's key on each.
BOARD_HOSTS = {
    "boards.greenhouse.io": ("greenhouse", 0), "job-boards.greenhouse.io": ("greenhouse", 0),
    "boards-api.greenhouse.io": ("greenhouse", 2),  # /v1/boards/<board>/jobs
    "jobs.lever.co": ("lever", 0), "api.lever.co": ("lever", 2),  # /v0/postings/<board>
    "jobs.eu.lever.co": ("lever", 0), "api.eu.lever.co": ("lever", 2),
    "jobs.ashbyhq.com": ("ashby", 0), "api.ashbyhq.com": ("ashby", 2),  # /posting-api/job-board/<board>
    "careers.smartrecruiters.com": ("smartrecruiters", 0), "jobs.smartrecruiters.com": ("smartrecruiters", 0),
    "api.smartrecruiters.com": ("smartrecruiters", 2),  # /v1/companies/<company>/postings
    "apply.workable.com": ("workable", 0),
}
# Other ways a board writes its key into a path: the path's first parts, then how many parts come before the key.
BOARD_PATHS = {
    "jobs.smartrecruiters.com": ("smartrecruiters", ["oneclick-ui", "company"], 2),
    "apply.workable.com": ("workable", ["api", "v1", "widget", "accounts"], 4),
    "www.workable.com": ("workable", ["api", "accounts"], 2),
}
# Careers sites on a subdomain of the board's own host, as acme.recruitee.com. Personio's are also on jobs.personio.com.
SUBDOMAIN_HOSTS = (
    (re.compile(r"([a-z0-9-]+)\.recruitee\.com"), "recruitee"),
    (re.compile(r"([a-z0-9-]+)\.jobs\.personio\.(?:de|com)"), "personio"),
    (re.compile(r"([a-z0-9-]+)\.teamtailor\.com"), "teamtailor"),
    (re.compile(r"([a-z0-9-]+)\.workable\.com"), "workable"),
)
# Subdomains the boards keep for their own sites, which are never a company's careers site.
BOARD_OWN_LABELS = {"www", "app", "api", "apply", "docs", "help", "support", "status", "blog", "partner", "jobs", "resources"}
# Lever's EU site, whose boards are read from its EU feed.
LEVER_EU_HOSTS = {"jobs.eu.lever.co", "api.eu.lever.co"}


def board_problem(kind: str, key: str, wd: str = "", site: str = "") -> str:
    """What's wrong with a board's key, or a Workday site's wd and site, for the Profile tab to write it or test it, or
    "" if nothing is. Only these parts make up the address a board is read from, so a key that passes can only name
    that board's own site."""
    if kind not in BOARD_KINDS:
        return f"A board is {_kinds_said('or')}."
    if kind == "workday":
        if not WORKDAY_TENANT.fullmatch(key):
            return (f"“{key}” isn't a Workday tenant. It's the first part of the careers page address, as acme in "
                    "acme.wd1.myworkdayjobs.com.")
        if not WORKDAY_WD.fullmatch(wd):
            return f"“{wd}” isn't a Workday server. It's the wd and a number after the tenant, as wd1 in acme.wd1.myworkdayjobs.com."
        if not WORKDAY_SITE.fullmatch(site):
            return (f"“{site}” isn't a Workday site. It's the part after the address's last slash, as External in "
                    "acme.wd1.myworkdayjobs.com/External.")
        return ""
    if kind == "oracle":
        if not ORACLE_KEY.fullmatch(key):
            return (f"“{key}” isn't an Oracle careers site. It's its address up to .oraclecloud.com, a slash, and the part after "
                    f"/sites/, as acme.fa.us2/CX_1 for {_example_address(kind)}.")
        return ""
    if kind in SUBDOMAIN_KINDS:
        if not WORKDAY_TENANT.fullmatch(key):
            return (f"“{key}” isn't a {BOARD_KINDS[kind]} board. It's the first part of the careers page address, as acme "
                    f"in {_example_address(kind)}.")
        return ""
    if not (ASHBY_BOARD if kind == "ashby" else BOARD_KEY).fullmatch(key):
        return (f"“{key}” isn't {'an' if kind == 'ashby' else 'a'} {BOARD_KINDS[kind]} board. It's the part of the careers page address after the "
                f"site's name, as acme in {_example_address(kind)}.")
    return ""


def _example_address(kind: str) -> str:
    return {"greenhouse": "boards.greenhouse.io/acme", "lever": "jobs.lever.co/acme", "ashby": "jobs.ashbyhq.com/acme",
            "smartrecruiters": "careers.smartrecruiters.com/acme", "recruitee": "acme.recruitee.com",
            "personio": "acme.jobs.personio.de", "teamtailor": "acme.teamtailor.com", "workable": "apply.workable.com/acme",
            "oracle": "acme.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1",
            "workday": "acme.wd1.myworkdayjobs.com/External"}[kind]


def _kinds_said(joined: str = "and") -> str:
    """Every kind of board Pyrite reads, as Greenhouse, Lever, ... and Workday."""
    names = list(BOARD_KINDS.values())
    return f"{', '.join(names[:-1])} {joined} {names[-1]}"


def watch_tables() -> str:
    """The search.toml tables a company can be watched under, for a to-do that says where to add one."""
    tables = [f"[watch.{kind}]" for kind in BOARD_KINDS]
    return f"{', '.join(tables[:-1])} or {tables[-1]}"


# A board's feed saying there's no board at its address: 404 Not Found, or 410 Gone, as urllib words them. A run keeps
# the error's type in front, as "HTTPError: HTTP Error 404: Not Found".
BOARD_GONE = re.compile(r"\bHTTP Error 4(?:04|10)\b")


def gone_hint(kind: str, error: str, answered_before: bool = False) -> str:
    """What it means when a board's feed says there's no board at its address, or "" for any other failure. A board
    that has never answered is most likely the wrong address. One that answered before has been taken down: the company
    closed it, or moved its jobs to another board, and Pyrite can't tell which."""
    if kind not in BOARD_KINDS or not BOARD_GONE.search(error or ""):
        return ""
    if answered_before:
        return (f"No {BOARD_KINDS[kind]} board answers at this address any more, though one did before. The company may "
                "have closed it or moved its jobs to another board, so check its careers page.")
    return (f"No {BOARD_KINDS[kind]} board answers at that address. Check it against the careers page, or the company "
            "may use another board.")


# A board that never answered: no connection, a name that didn't resolve, a firewall, proxy or certificate in the way,
# or a wait that ran out, as urllib and the socket word them. An HTTP error isn't one, since the board's server answered.
BOARD_UNREACHED = re.compile(r"<urlopen error|\btimed out\b|\bTimeoutError\b|\bConnection(?:Reset|Refused|Aborted)Error\b|"
                             r"\bRemoteDisconnected\b|\bgetaddrinfo failed\b|Name or service not known|"
                             r"Temporary failure in name resolution|Connection reset by peer|forcibly closed by the remote|"
                             r"Remote end closed connection|connection was aborted|Connection refused|Network is unreachable|"
                             r"No route to host")


# What a board's failure means, in words, in place of urllib's: (pattern, words). A run keeps urllib's own words, which
# gone_hint and unreachable_hint read; these are only what's shown.
ERROR_WORDS = (
    (BOARD_GONE, "The board's address wasn't found. Check its name under Companies to watch."),
    (re.compile(r"\bHTTP Error 403\b"), "The board refused to let Pyrite read it. Check its name under Companies to watch, "
                                        "and whether the company still uses this board."),
    (re.compile(r"\bHTTP Error 429\b"), "The board asked Pyrite to slow down, so it answered nothing this time. The next board "
                                        "check tries again."),
    (re.compile(r"\btimed out\b|\bTimeoutError\b", re.I), "The board took too long to answer. The next board check tries again."),
    (BOARD_UNREACHED, "Pyrite couldn't reach the board: the connection failed before it answered. Check that this "
                      "computer is online and that no firewall, VPN or proxy blocks it. The next board check tries again."),
    (re.compile(r"\bHTTP Error 5\d\d\b"), "The board's own site had a problem, so it answered nothing this time. The next board "
                                           "check tries again."),
)
# Failures that pass by themselves, on the board's side or the network's, so changing what you watch won't mend them.
PASSING = re.compile(r"\bHTTP Error (?:429|5\d\d)\b|\btimed out\b|\bTimeoutError\b", re.I)


def error_words(error: str) -> str:
    """A board's failure in plain words, such as "The board's address wasn't found." for urllib's "HTTPError: HTTP
    Error 404: Not Found". Anything else is given as it is."""
    return next((said for pattern, said in ERROR_WORDS if pattern.search(error or "")), error or "")


def mended_in_companies(kind: str, error: str) -> bool:
    """Whether a board's failure is one to mend under Companies to watch: its address, or something the next check
    won't put right by itself. A busy or broken board, or a connection that failed, isn't."""
    return bool(error) and kind in BOARD_KINDS and not PASSING.search(error) and not BOARD_UNREACHED.search(error)


def unreachable_hint(kind: str, error: str) -> str:
    """What to check when a board couldn't be reached at all, in place of urllib's own words, or "" for any other
    failure. The next board check tries again by itself, so nothing needs changing in Pyrite."""
    if kind not in BOARD_KINDS or not BOARD_UNREACHED.search(error or ""):
        return ""
    return (f"Pyrite couldn't reach {BOARD_KINDS[kind]}: the connection failed before the board answered. Check that this "
            "computer is online and that no firewall, VPN or proxy blocks it. The next board check tries again.")


def _name_from(key: str) -> str:
    """A first guess at a company's name from its board's key, as Acme Robotics from acme-robotics."""
    words = [word for word in re.split(r"[-_.\s]+", key) if word]
    return " ".join(word if word[:1].isupper() else word.capitalize() for word in words)


def _workday_site(host: str, tenant: str | None, wd: str, parts: list[str]) -> dict[str, str]:
    """The Workday board a <tenant>.<wdN>.myworkdaysite.com address names: /recruiting/<tenant>/<site>, after a
    language if there is one, or the /wday/cxs/<tenant>/<site> its own page reads."""
    if parts and WORKDAY_LOCALE.fullmatch(parts[0]):
        parts = parts[1:]
    if parts[:1] == ["recruiting"]:
        named = parts[1:3]
    elif parts[:2] == ["wday", "cxs"]:
        named = parts[2:4]
    else:
        named = []
    if len(named) < 2:
        raise ValueError(f"That address has no Workday tenant and site after the slash. It looks like "
                         f"{host}/recruiting/acme/External: open a job on it and paste that.")
    if tenant and tenant != named[0].lower():
        raise ValueError(f"That address names two Workday tenants, {tenant} and {named[0]}, so Pyrite can't tell which "
                         "board it is.")
    return {"kind": "workday", "key": named[0].lower(), "wd": wd, "site": named[1]}


def _workday_elsewhere(host: str, parts: list[str]) -> str:
    """What to say about an address that looks like a Workday careers site on a company's own domain, or "" if it
    doesn't. Only Workday's own hosts say which tenant and server a site is on, and Pyrite never opens an address it's
    sent to find out, so it can't read one of these."""
    lowered = [part.lower() for part in parts]
    at = next((i for i in range(len(lowered) - 1) if lowered[i:i + 2] == ["wday", "cxs"]), None)
    job = next((i for i, part in enumerate(lowered) if part == "job"), None)
    if at is None and not (job is not None and job + 1 < len(parts) and WORKDAY_REQUISITION.search(parts[-1])):
        return ""
    named = ""
    if at is not None and len(parts) > at + 3:
        named = f" It names the tenant {parts[at + 2]} and the site {parts[at + 3]}, but not the Workday server (wd1, wd5 and so on)."
    return (f"{host} looks like a Workday careers site on the company's own domain. Pyrite reads Workday at "
            f"<tenant>.<wdN>.myworkdayjobs.com, and this address doesn't say which Workday board is behind it.{named} "
            "Pyrite won't open the page to find out. Open a job there: its Apply button often goes to a myworkdayjobs.com "
            "address, which Pyrite can read. Otherwise add it under Check by hand.")


def _subdomain_board(host: str) -> dict[str, Any] | None:
    """The board a careers site on one of the boards' own subdomains names, as acme.recruitee.com, or None."""
    for pattern, kind in SUBDOMAIN_HOSTS:
        match = pattern.fullmatch(host)
        if match and match.group(1) not in BOARD_OWN_LABELS:
            return {"kind": kind, "key": match.group(1)}
    return None


def board_from_url(text: str) -> dict[str, Any]:
    """The board a careers page address names, as {kind, key, name}, with wd and site for Workday and eu for a Lever
    board on its EU site. The address may be a job's own page, or leave out https://. Raises ValueError, saying what
    Pyrite can read, for any other address. Nothing is fetched: the board is read from the address alone."""
    raw = text.strip() if isinstance(text, str) else ""
    if not raw:
        raise ValueError("Paste a careers page address.")
    if not re.match(r"[a-z][a-z0-9+.-]*://", raw, re.I):
        raw = "https://" + raw
    parsed = urlparse(raw)
    try:
        host = (parsed.hostname or "").lower()
    except ValueError:
        host = ""
    parts = [unquote(part) for part in parsed.path.split("/") if part]
    if parsed.scheme.lower() not in ("http", "https") or not host:
        raise ValueError("That isn't a web address.")
    found: dict[str, Any]
    workday = WORKDAY_HOST.fullmatch(host)
    elsewhere = WORKDAY_SITE_HOST.fullmatch(host)
    if elsewhere:
        found = _workday_site(host, elsewhere.group(1), elsewhere.group(2), parts)
    elif workday:
        tenant, wd = workday.groups()
        if parts[:2] == ["wday", "cxs"] and len(parts) >= 4:
            site = parts[3]
        else:
            if parts and WORKDAY_LOCALE.fullmatch(parts[0]):
                parts = parts[1:]
            site = parts[0] if parts else ""
        if not site:
            raise ValueError(f"That address has no Workday site after the slash. Open a job on it and paste that, or add the "
                             f"site's name, as {host}/External.")
        found = {"kind": "workday", "key": tenant, "wd": wd, "site": site}
    elif oracle := ORACLE_HOST.fullmatch(host):
        at = next((i for i, part in enumerate(parts) if part == "sites"), len(parts))
        if at + 1 >= len(parts):
            raise ValueError(f"That address has no Oracle careers site in it. It looks like {_example_address('oracle')}: open a job "
                             "on it and paste that.")
        found = {"kind": "oracle", "key": f"{oracle.group(1)}/{parts[at + 1]}"}
    elif host in BOARD_PATHS and parts[:len(BOARD_PATHS[host][1])] == BOARD_PATHS[host][1]:
        kind, _, skip = BOARD_PATHS[host]
        key = parts[skip] if len(parts) > skip else ""
        if not key:
            raise ValueError(f"That address has no board after the slash. It looks like {_example_address(kind)}.")
        found = {"kind": kind, "key": key}
    elif host == "apply.workable.com" and parts[:1] == ["j"]:
        raise ValueError("That's one job's short link on Workable, which doesn't say whose board it is. Open the company's "
                         "Workable careers page, apply.workable.com/<company>, and paste that.")
    elif host in BOARD_HOSTS:
        kind, skip = BOARD_HOSTS[host]
        key = parts[skip] if len(parts) > skip else ""
        if kind == "greenhouse" and parts[:1] == ["embed"]:
            key = (parse_qs(parsed.query).get("for") or [""])[0]
        if not key:
            raise ValueError(f"That address has no board after the slash. It looks like {_example_address(kind)}.")
        found = {"kind": kind, "key": key}
        if host in LEVER_EU_HOSTS:
            found["eu"] = True
    elif sub := _subdomain_board(host):
        found = sub
    else:
        said = _workday_elsewhere(host, parts)
        if said:
            raise ValueError(said)
        raise ValueError(f"Pyrite reads {_kinds_said()} job boards, and {host} isn't one of them. "
                         "A company's own careers page often sends its Apply links to one: open a job there and paste "
                         "where its Apply button goes. Otherwise add it under Check by hand.")
    problem = board_problem(found["kind"], found["key"], found.get("wd", ""), found.get("site", ""))
    if problem:
        raise ValueError(problem)
    return {**found, "name": _name_from(found["key"].split(".")[0] if found["kind"] == "oracle" else found["key"])}


def check_source(kind: str, ident: str, spec) -> dict[str, Any]:
    """Try one watched source once, as `pyrite sources` does, and say how many postings it lists. Nothing is saved."""
    name = _company(ident, spec)
    problem = watch_problem(kind, ident, spec)
    if problem:
        return {"source": f"{kind}:{ident}", "company": name, "ok": False, "error": problem}
    try:
        if kind == "workday":
            api, _ = sources.workday_base(sources.workday_spec(ident, spec))
            page = cast(dict[str, Any], sources._request(f"{api}/jobs", {"limit": 1, "offset": 0, "searchText": "", "appliedFacets": {}}, retries=0))
            count = page.get("total", 0)
        else:
            count = len(_read_feed(kind, ident, spec, name))
        return {"source": f"{kind}:{ident}", "company": name, "ok": True, "count": count, **({} if count else {"hint": CHECK_ADDRESS})}
    except Exception as err:
        return {"source": f"{kind}:{ident}", "company": name, "ok": False, "error": str(err)[:120]}


def _company(ident: str, spec) -> str:
    """The company's name for a watched source, however its entry is written."""
    if isinstance(spec, dict):
        return str(spec.get("name") or ident)
    return str(spec or ident)


def check_patterns(cfg: dict[str, Any]) -> None:
    """Stop before reading any board when a pattern in search.toml can't be read, since it would fail every posting, or when
    a list under [scoring] isn't there to judge one by."""
    missing = store.scoring_missing(cfg)
    if missing:
        raise ConfigError(" ".join(missing))
    problems = scoring.pattern_problems(cfg)
    if problems:
        raise ConfigError(" ".join(problems) + " Fix it, then try again.")


def _is_candidate(title: str, location: str, cfg: dict[str, Any], workplace: str = "", company: str = "") -> bool:
    """Worth the slower call for a full description, for its title or for its words (_chances)?"""
    return any(_chances(title, location, cfg, workplace, company))


def _chances(title: str, location: str, cfg: dict[str, Any], workplace: str = "", company: str = "",
             near: dict[tuple[str, str], bool] | None = None) -> tuple[bool, bool]:
    """Whether a posting's title and place could keep it: with a title a role type takes, and for the words its text asks for
    though none does, as near home or a remote one with no senior word.

    A track limited to industries counts as one that takes it, since the industry is judged from the description this
    would fetch. A job outside your area counts in an industry kept anywhere or in a preferred city, and so does one whose
    place the description's pay could put in your area. `near` remembers which places are near home by these settings, for a
    caller that asks of thousands: most have a title no role type takes, and few places between them."""
    def takes(place: str) -> bool:
        return scoring.match_track(title, cfg, {"company": company}, industry_unknown=True, place=place) is not None

    named, other = takes(scoring.ANY), scoring.other_title(title, cfg)
    if not named and not other:
        return False, False
    if scoring.MULTI_LOCATION.match(location):
        return named, False
    if not named:
        near, at = {} if near is None else near, (location, workplace)
        if at not in near:
            near[at] = any(scoring.whereabouts(scoring.classify_location(place, workplace, cfg), place, cfg, [], workplace=workplace) == scoring.NEAR
                           for place in dict.fromkeys((location, deadline.as_country(location))))
        return False, near[at]
    by_title = by_words = False
    # A code a US state shares with a country that only the posting's pay could settle, as in "Kassel, DE", is judged
    # both ways here, since the pay isn't in until the fetch. The full reading after it decides.
    for place in dict.fromkeys((location, deadline.as_country(location))):
        kind = scoring.classify_location(place, workplace, cfg)
        cities = scoring.kept_for_city(place, cfg, workplace=workplace) if kind in ("out", "unknown") else []
        if kind == "out" and not cities and not scoring.kept_anywhere(company, title, place, cfg):
            continue
        where = scoring.whereabouts(kind, place, cfg, cities)
        by_title = by_title or takes(where)
        by_words = by_words or (other and where == scoring.NEAR) or (kind == "remote" and takes(scoring.CITY))
    return by_title, by_words


def _near(place: str, cfg: dict[str, Any]) -> bool:
    """Whether a place is in your area, or in a preferred city's, or may be, as your town's name with no state is."""
    return bool(scoring.whereabouts(scoring.classify_location(place, "", cfg), place, cfg, scoring.kept_for_city(place, cfg)))


def _on_site(spec: dict[str, Any], url: str | None) -> bool | None:
    """Whether a posting's link is on the Workday site being read, or None when it doesn't say. A company can have several
    sites, and one says nothing of a posting that's on another (#796)."""
    try:
        found = board_from_url(url or "")
    except ValueError:
        return None
    if found["kind"] != "workday":
        return None
    return all(str(found[part]).casefold() == str(there).casefold() for part, there in (
        ("key", spec["tenant"]), ("wd", spec["wd"]), ("site", spec["site"])))


def _probe_workday(spec: dict[str, Any], open_links: dict[str, str | None], hits: dict[str, Any], deadline: float) -> tuple[list[str], list[str]]:
    """Ask Workday about each tracked posting its search left out, but one whose own link is on another site: as after the
    site you watch was changed, when the new one has none of the old one's. Returns the paths that are gone, and those
    still up. One whose link doesn't say where it was found can only be up.

    This runs with the other network calls, before anything is saved, so a slow board never
    holds the database. A posting it couldn't ask about is in neither list and stays as it was.
    """
    closed: list[str] = []
    live: list[str] = []
    for path, url in open_links.items():
        if path in hits or net.clock() > deadline or (here := _on_site(spec, url)) is False:
            continue
        try:
            gone = sources.is_workday_closed(spec, path)
        except Exception:  # A probe that fails leaves the job as it was.
            continue
        if gone is False:
            live.append(path)
        elif gone and here:
            closed.append(path)
    return closed, live


NOT_REACHED = "Not reached before the board check's time limit."


def _unread(item: tuple[str, str, Any], error: str) -> dict[str, Any]:
    """What comes of a board that wasn't read."""
    kind, ident, spec = item
    return {"source_key": f"{kind}:{ident}", "company": _company(ident, spec), "postings": [], "seen": [], "dates": {},
            "error": error, "complete": True, "closed": [], "live": [], "near_whole": True, "texts": {}, "closing": {}, "links": {}, "missed": {},
            "nothing": False, "moved": []}


def _text_ever_read(conn, key: str) -> bool:
    """Whether Pyrite has read the text of any posting on a board that fit, today or before: a job it saved with one, or one
    left out for what its text says. Then the board can still give you a job, and isn't failing for the texts it won't give."""
    return bool(conn.execute(
        "SELECT EXISTS (SELECT 1 FROM listings JOIN jobs ON jobs.id = listings.job_id WHERE listings.source_key = ? AND TRIM(jobs.description) != '') "
        "OR EXISTS (SELECT 1 FROM rejected WHERE source_key = ? AND reason IN ('score', 'not_open', 'scam', 'expired'))", (key, key)).fetchone()[0])


def _came_down(err: Exception) -> bool:
    """Whether what a posting's own call said is that it's gone, as when it came down since its board listed it."""
    if isinstance(err, HTTPError):
        return err.code in (404, 410) or (err.code == 403 and sources._taken_down(err))
    # Workday and Oracle also answer as usual with no posting in it.
    return (isinstance(err, KeyError) and err.args == ("jobPostingInfo",)) or "had no posting in it" in str(err)


def _why_unread(err: Exception) -> str:
    """Why a posting's text couldn't be read. Not in urllib's words, which would be read as the board's own failure."""
    if isinstance(err, HTTPError):
        return "The board asked Pyrite to slow down." if err.code == 429 else f"The board answered {err.code} when asked for the text."
    if isinstance(err, (OSError, HTTPException)):
        return "The connection failed, or the board took too long to answer."
    return f"The board's answer couldn't be read ({type(err).__name__})."


def _missed(fits: list[tuple[str, Exception | None]], of: int) -> dict[str, Any]:
    """What to keep of the postings that fit, of `of` in all that the board lists, whose text wasn't read: each one's title,
    and the error, or None where the time limit came first. One that came down between its board's list and its own call is
    no news."""
    down = [err for _, err in fits if err and _came_down(err)]
    if len(down) == 1:
        fits, of = [(title, err) for title, err in fits if err is not down[0]], of - 1
    if not fits:
        return {}
    failed = [err for _, err in fits if err]
    return {"count": len(fits), "of": of, "late": len(fits) - len(failed), "why": _why_unread(failed[-1]) if failed else "",
            "titles": [title for title, _ in fits[:words.NAMED]]}


def _garbled(sent: list[tuple[str, str]]) -> dict[str, Any]:
    """What to keep of the postings a board sent with a part missing or of the wrong kind, each by its id and title."""
    return {"garbled": len(sent), "garbled_titles": [title for _, title in sent[:words.NAMED]]} if sent else {}


def _fetch_one(item: tuple[str, str, Any], cfg: dict[str, Any], known: set[str], rejected: set[str], deadline: float,
               open_links: dict[str, str | None] | None = None, textless: Iterable[str] = (), overdue: Iterable[str] = (),
               worded: Iterable[str] = (), followed: dict[str, Any] | None = None, left: dict[str, Any] | None = None) -> dict[str, Any]:
    """Read one board: what it lists, and the texts this check needs. `followed` has the listings of the jobs you haven't
    sent, by id, each with what the board's list said of it before, so one the board has edited is read again (#764), and
    `left` the postings the filters left out, as _left_edited reads them, to judge an edited one again as a new one."""
    kind, ident, spec = item
    source_key = f"{kind}:{ident}"
    # One entry written the wrong way fails only its own source, saying how to write it.
    result = _unread(item, watch_problem(kind, ident, spec))
    company = result["company"]
    if result["error"]:
        return result
    if net.clock() > deadline:
        result["error"] = NOT_REACHED
        return result
    fits, unread = 0, []
    # The ones only their words may keep are read last, after all this check follows, so a time limit cuts those short first.
    others: list[tuple[str, Callable[[], sources.Posting]]] = []
    result["whole"] = []  # The ones read apart from the list, whose words aren't the list's.

    def take(title: str, read: Callable[[], sources.Posting]) -> None:
        """Read the text of a posting that fits, or note that it wasn't read. It's never recorded as left out, so the next
        check tries again."""
        nonlocal fits
        fits += 1
        why = None
        if net.clock() < deadline:
            try:
                found = read()
                result["postings"].append(found)
                result["whole"].append(found.source_id)
                return
            except Exception as err:
                why = err
        unread.append((title, why))

    def take_others() -> None:
        """Read those. They don't count among the postings that fit, which say whether a board gives its texts."""
        late = []
        for title, read in others:
            try:
                if net.clock() < deadline:
                    found = read()
                    result["postings"].append(found)
                    result["whole"].append(found.source_id)
                    continue
            except Exception as err:
                if _came_down(err):
                    continue
            late.append(title)
        if late:
            result["missed"] |= {"others": len(late), "others_titles": late[:words.NAMED]}

    def in_all(listed: Iterable[tuple[str, str, str, str]]) -> int:
        """How many postings that fit the board lists, given each one's id, title, place and workplace: the ones asked for
        now, and the ones read before, whether they were saved or left out for what their text said."""
        return fits + sum(_chances(title, place, cfg, workplace, company)[0] for source_id, title, place, workplace in listed
                          if source_id in known or source_id in rejected) if unread else fits

    try:
        if kind == "workday":
            # Workday lists are search results, so absence doesn't mean a posting closed.
            result["complete"] = False
            spec = sources.workday_spec(ident, spec)
            # A search.toml written by hand may have no [workday] table, which searches for nothing, as no queries do.
            searches = cfg.get("workday") or {}
            hits = sources.workday_search(spec, searches.get("queries") or [], searches.get("max_pages", DEFAULT_WORKDAY_PAGES))
            # The searches read only their first pages, so the jobs near you are read by place too, whatever their titles.
            near_you = scoring.has_area(cfg)
            if near_you:
                near, result["near_whole"] = sources.workday_near(spec, lambda place: _near(place, cfg), deadline=deadline)
                hits = {**near, **hits}
            hits = {sources.savable(path): hit for path, hit in hits.items()}
            result["seen"] = list(hits)
            result["lists"] = {path: _as_listed(sources.plain_text(str(hit.get("title") or "")), sources.plain_text(str(hit.get("locationsText") or "")),
                                                str(hit.get("remoteType") or "").lower(), None) for path, hit in hits.items()}
            rejected = rejected - _left_edited(left or {}, result["lists"], cfg, company, True)
            today = date.today()
            result["dates"] = {path: sources.workday_posted_date(hit.get("postedOn"), today) for path, hit in hits.items()}
            garbled = []
            for path, hit in hits.items():
                if path in known or path in rejected:
                    continue
                title, listed = hit.get("title"), hit.get("locationsText") or ""  # A place left out is in its own text.
                if not (title and isinstance(title, str) and isinstance(listed, str)):
                    garbled.append((path, str(title or "")))
                    continue
                # Some sites list a remote role under a city and say it's remote only in this field.
                workplace = str(hit.get("remoteType") or "").lower()
                by_title, by_words = _chances(title, listed, cfg, workplace, company)
                if not by_title and not by_words:
                    result["postings"].append(sources.Posting(source_key, path, company, title, listed, workplace))
                else:
                    title, read_whole = sources.plain_text(title), partial(sources.workday_detail, spec, company, path)
                    take(title, read_whole) if by_title else others.append((title, read_whole))
            result["missed"] = _missed(unread, in_all(
                (path, str(hit.get("title") or ""), str(hit.get("locationsText") or ""), str(hit.get("remoteType") or "").lower())
                for path, hit in hits.items())) | _garbled(garbled)
            result["closed"], result["live"] = _probe_workday(spec, open_links or {}, hits, deadline)
            # Listed or up on this site, so it's asked about here from now on, wherever it was found.
            result["moved"] = [path for path, url in (open_links or {}).items()
                               if (path in hits or path in result["live"]) and not _on_site(spec, url)]
            result["nothing"] = bool((near_you or searches.get("queries")) and result["near_whole"] and not hits and not result["live"])
            site = sources.workday_base(spec)[1]
            result["links"] = {path: (f"{site}{path}", sources.plain_text(str((hits.get(path) or {}).get("remoteType") or "")).lower())
                               for path in (*hits, *result["live"])}
            result["texts"] = _read_texts(textless, lambda path: sources.workday_detail(spec, company, path), deadline)
            result["closing"] = _read_texts([path for path in overdue if path in hits or path in result["live"]],
                                            lambda path: sources.workday_detail(spec, company, path), deadline)
            for path, said in result["lists"].items():
                said["listed_date"] = result["dates"][path] or ""
            result["edits"] = {**result["closing"], **_read_texts(_to_read_again(result, followed or {}),
                                                                  lambda path: sources.workday_detail(spec, company, path), deadline)}
            take_others()
            return result

        postings = _read_feed(kind, ident, spec, company)
        # A board read short may still list what it didn't send, so only what it confirms counts as closed.
        garbled = getattr(postings, "unread", [])
        # One it sent that couldn't be read is still up. With no id to tell which, nothing is taken as closed.
        result["complete"] = getattr(postings, "complete", True) and all(source_id for source_id, _ in garbled)
        result["seen"] = [*(p.source_id for p in postings), *(sources.savable(source_id) for source_id, _ in garbled if source_id)]
        result["nothing"] = result["complete"] and not postings and not garbled
        result["links"] = {p.source_id: (p.url, p.workplace) for p in postings}
        if kind in REDATED_BOARDS:
            result["dates"] = {p.source_id: p.posted_at for p in postings}
        result["lists"] = {posting.source_id: _as_listed(posting.title, posting.location, posting.workplace, posting.posted_at,
                                                          None if kind in sources.DETAILS else posting.comp) for posting in postings}
        rejected = rejected - _left_edited(left or {}, result["lists"], cfg, company, kind in sources.DETAILS)
        for posting in postings:
            if posting.source_id in known or posting.source_id in rejected:
                continue
            # A board with no description to fetch apart from its listing sent all it has, so a candidate with none
            # is judged on its title and place.
            by_title, by_words = ((False, False) if posting.description or kind not in sources.DETAILS
                                  else _chances(posting.title, posting.location, cfg, posting.workplace, company))
            if not by_title and not by_words:
                result["postings"].append(posting)
            else:
                read_whole = partial(getattr(sources, sources.DETAILS[kind]), ident, company, posting.source_id)
                take(posting.title, read_whole) if by_title else others.append((posting.title, read_whole))
        result["missed"] = _missed(unread, in_all(
            (posting.source_id, posting.title, posting.location, posting.workplace) for posting in postings)) | _garbled(garbled)
        listed = {posting.source_id: posting for posting in postings}
        # What a board that sends every text says now of the ones left out for theirs, to judge them by (_worded_again).
        result["sent"] = {source_id: listed[source_id] for source_id in worded if source_id in listed}

        def read(source_id: str) -> sources.Posting:
            whole = bool(listed[source_id].description) or kind not in sources.DETAILS
            return listed[source_id] if whole else getattr(sources, sources.DETAILS[kind])(ident, company, source_id)
        result["texts"] = _read_texts([source_id for source_id in textless if source_id in listed], read, deadline)
        result["closing"] = _read_texts([source_id for source_id in overdue if source_id in listed], read, deadline)
        # A board that sends every text is compared by it. One that lists without is asked again only where its list says something else.
        again = _to_read_again(result, followed or {}) if kind in sources.DETAILS else [source_id for source_id in followed or {} if source_id in listed]
        result["edits"] = {**result["closing"], **_read_texts(again, read, deadline)}
        take_others()
    except Exception as err:  # Reported on the dashboard, so a dead source is never silent.
        result["error"] = f"{type(err).__name__}: {err}"[:300]
    return result


LISTED_WORDS = ("listed_title", "listed_location", "listed_workplace")


def _as_listed(title: str, location: str, workplace: str, posted: str | None, comp: str | None = None) -> dict[str, str | None]:
    """What a board's list says of a listing, by the column of `listings` that keeps it. No pay where the board gives it only
    with each posting."""
    return {"listed_title": title, "listed_location": location, "listed_workplace": workplace, "listed_date": posted or "", "listed_comp": comp}


def _moved_in_list(was: Any, said: dict[str, str | None]) -> bool:
    """Whether a list gives a listing another title, place, workplace or date than it did. Nothing kept yet, or nothing said
    now, is no change. Nor is a day either way: Workday says how many days ago, by its own clock."""
    if any(was[name] is not None and said[name] and not _same_words(was[name], said[name])
           for name in LISTED_WORDS):
        return True
    before, after = scoring.parse_date(was["listed_date"]), scoring.parse_date(said["listed_date"])
    return bool(before and after and abs((after - before).days) > 1)


def _to_read_again(result: dict[str, Any], followed: dict[str, Any]) -> list[str]:
    """The followed listings whose board lists them otherwise than before, less any this check has read already."""
    return [source_id for source_id, was in followed.items()
            if source_id in result["lists"] and source_id not in result["closing"] and _moved_in_list(was, result["lists"][source_id])]


def _left_edited(left: dict[str, Any], lists: dict[str, dict[str, str | None]], cfg: dict[str, Any], company: str, light: bool) -> set[str]:
    """The postings the filters left out whose board lists them now with another title, place or workplace. On a board that lists
    without the text (`light`), a row holds the list's words unless the posting was read whole, and then _note_left_out keeps
    those beside it. One left out before it did may hold either. So one that would be read for it now is asked for once, only
    so many at a check, and one left out for its score, which was read whole for sure, waits until the list's words are kept."""
    edited, asked = set(), 0
    for source_id, row in left.items():
        now_ = lists.get(source_id)
        kept = row["sentence"]
        if now_ is None or row["title"] is None or (light and kept is None and row["reason"] == "score"):
            continue
        was = json.loads(kept) if kept else (row["title"], row["location"], row["workplace"])
        said = [now_[name] for name in LISTED_WORDS]
        if not any(new and not _same_words(old, new) for old, new in zip(was, said, strict=True)):
            continue
        if light and kept is None and _is_candidate(said[0] or "", said[1] or "", cfg, said[2] or "", company):
            asked += 1
            if asked > TEXTS_A_DAY:
                continue
        edited.add(source_id)
    return edited


def _note_left_out(conn, key: str, result: dict[str, Any]) -> None:
    """Keep what the board's list says of each posting that was read whole and left out for its title, place or score, as a JSON
    list in `sentence`, which only one left out for its wording has any other use for (_left_edited)."""
    light = key.partition(":")[0] in ("workday", *sources.DETAILS)
    whole, lists = set(result.get("whole", ())), result.get("lists", {})
    for row in conn.execute(f"SELECT source_id, reason FROM rejected WHERE source_key = ? AND sentence IS NULL AND title IS NOT NULL AND reason NOT {_WORDING}",
                            (key,)).fetchall():
        said = lists.get(row["source_id"])
        if said and (row["source_id"] in whole or (light and row["reason"] == "score")):
            conn.execute("UPDATE rejected SET sentence = ? WHERE source_key = ? AND source_id = ?",
                         (json.dumps([said[name] for name in LISTED_WORDS]), key, row["source_id"]))


def _read_texts(source_ids: Iterable[str], read: Callable[[str], sources.Posting], deadline: float) -> dict[str, sources.Posting]:
    """Postings read again: those of jobs stored with no text, whose closing date has gone by, or that their
    board may have edited."""
    found = {}
    for source_id in source_ids:
        if net.clock() > deadline:
            break
        with suppress(Exception):  # Asked for again another day.
            found[source_id] = read(source_id)
    return found


BOARDS_AT_ONCE = 3  # Light on purpose: heavier loads caused DNS failures across whole sources.
# How long past its limit a board check waits for the boards it's in the middle of: one last answer's own limit, and a
# little. All of it is less than tasks.STALE_MINUTES gives a board check to say something.
MARGIN_MINUTES = 6


def _as_read(items: list[Any], read: Callable[[Any], dict[str, Any]], until: float, stop: runstop.Asked = runstop.never) -> Iterator[dict[str, Any]]:
    """What `read` makes of each board, as each finishes."""
    return _as_finished(items, read, until, stop)


def _as_finished(items: list[Any], read: Callable[[Any], dict[Any, Any]], until: float, stop: runstop.Asked = runstop.never) -> Iterator[dict[Any, Any]]:
    """What `read` makes of each item, as each finishes, until `until` or you `stop` it, when the ones still being read are
    given up on: a board can take minutes, and the next check reads it whole. A read that never ends is left behind on a
    thread that doesn't keep the process from ending, as a pool's would (#820)."""
    waiting: queue.SimpleQueue[Any] = queue.SimpleQueue()
    done: queue.SimpleQueue[Any] = queue.SimpleQueue()
    over = threading.Event()
    for item in items:
        waiting.put(item)

    def work() -> None:
        while not (over.is_set() or stop()):
            try:
                item = waiting.get_nowait()
            except queue.Empty:
                return
            try:
                done.put(read(item))
            except BaseException as err:  # Raised where the board check itself can see it.
                done.put(err)

    for _ in range(min(BOARDS_AT_ONCE, len(items))):
        threading.Thread(target=work, daemon=True).start()
    try:
        for _ in items:
            while True:
                left = until - net.clock()
                try:
                    found = done.get(timeout=max(0.01, min(1, left)))  # A second at a time, so Ctrl+C is heard on Windows.
                    break
                except queue.Empty:
                    if left <= 0 or stop():
                        return
            if isinstance(found, BaseException):
                raise found
            yield found
    finally:
        over.set()  # Stopped, failed or given up on: the boards not yet started are dropped.


# The stats of a board check that didn't read every board, so nothing goes by it as the latest look.
CUT_SHORT = json.dumps({"partial": True, "unfinished": True})
# The process that has the latest board check, with its row in `runs`, so one that's going is known by it and not by the clock.
RUN_PROCESS = "board_check_process"


def run(conn, only: str | None = None, fresh: bool = False, cfg=None, max_minutes: float = 45, stop: runstop.Asked = runstop.never) -> dict[str, Any]:
    """Read the boards. Applications whose posting is gone are left for settle_gone(), which the caller runs once mail
    has been read, so an invitation that came this morning is seen before its job is marked ghosted (#747).

    Once you `stop` it (#790), what it read is kept and it ends there, with `stopped` in what it returns. It closes no job,
    since one that's gone from a board it read may be up on one it didn't, marks no board it didn't get to as failing, and
    counts as a partial look, so nothing goes by it as the latest."""
    cfg = cfg or load_config()
    check_patterns(cfg)
    # The Census list that measures miles from home, downloaded the first time home and radius_miles are both set.
    unmeasured = nearby.ensure_for(cfg)
    started = now()
    run_id = conn.execute("INSERT INTO runs (started_at) VALUES (?)", (started,)).lastrowid
    store.set_meta(conn, RUN_PROCESS, json.dumps({"run": run_id, **drafthold.this_process()}))
    conn.commit()  # So the check is seen to have begun, and nothing else waits on this one's write (#822).
    try:
        conn.execute(f"DELETE FROM rejected WHERE reason {_WORDING} AND COALESCE(listed, ts) < ?", (_days_ago(WORDING_DAYS),))
        if fresh:
            conn.execute(f"DELETE FROM rejected WHERE COALESCE(reason, '') NOT {_WORDING}")
        _places_measured(conn, unmeasured, started)
        mended = _read_newer_scoring(conn, cfg)
        read_again = _let_in_again(conn, cfg)
        boards = _watchlist(cfg)
        if only:
            boards = [item for item in boards if only.lower() in f"{item[0]}:{item[1]}".lower()]
        untitled = _read_untitled_again(conn, {f"{kind}:{ident}" for kind, ident, _ in boards})
        conn.commit()
        _fill_in_existing(conn, cfg)
        # Before reading the boards, so a listing that matches one this leaves out is judged by its own place.
        rescored = rescore_if_outdated(conn, cfg)
        places = _read_places_again(conn, cfg)
        worded = _read_wording_again(conn, PLACES_AGAIN_A_DAY - len(places))
        mended |= {*places, *worded}
        conn.commit()

        known_rows = conn.execute(
            "SELECT source_key, source_id FROM jobs UNION SELECT source_key, source_id FROM listings"
        ).fetchall()
        known: dict[str, set[str]] = {}
        for row in known_rows:
            known.setdefault(row["source_key"], set()).add(row["source_id"])
        textless, unread = _without_text(conn, cfg, {f"{kind}:{ident}" for kind, ident, _ in boards}, started)
        overdue: dict[str, list[str]] = {}
        for job, info in _overdue(conn, date.today(), cfg):
            # The date you set needs no asking, and a board that has left an old one up for weeks isn't asked at every check.
            if not job["closes_on"] and info["days_to_deadline"] >= -PAST_ASKED_DAYS:
                overdue.setdefault(job["source_key"], []).append(job["source_id"])
        followed: dict[str, dict[str, Any]] = {}
        for row in conn.execute(f"SELECT listings.* FROM listings JOIN jobs ON jobs.id = listings.job_id WHERE {_UNSENT} "
                                "OR (jobs.status = 'closed' AND jobs.applied_at IS NULL AND jobs.posting_closed_at IS NOT NULL)"):
            followed.setdefault(row["source_key"], {})[row["source_id"]] = dict(row)
        rejected: dict[str, set[str]] = {}
        said: dict[str, list[str]] = {}
        left: dict[str, dict[str, Any]] = {}
        for row in conn.execute("SELECT source_key, source_id, reason, title, location, workplace, sentence FROM rejected"):
            if row["reason"] not in WORDING:
                left.setdefault(row["source_key"], {})[row["source_id"]] = dict(row)
            else:
                said.setdefault(row["source_key"], []).append(row["source_id"])
            # One left out for its wording stays on record while it's read again, with the day it was first met.
            if not (row["source_id"] in unread.get(row["source_key"], ()) or (row["source_key"], row["source_id"]) in worded
                    or (fresh and row["reason"] in WORDING)):
                rejected.setdefault(row["source_key"], set()).add(row["source_id"])

        # Postings each source should still have up. Workday is asked about the ones its search doesn't return.
        open_links: dict[str, dict[str, str | None]] = {}
        for row in conn.execute(
            "SELECT listings.source_key, listings.source_id, listings.url FROM listings JOIN jobs ON jobs.id = listings.job_id "
            f"WHERE listings.closed_at IS NULL AND jobs.posting_closed_at IS NULL AND listings.gone_by IS NOT ? AND {WATCHED}",
            (store.KEPT, *ACTIVE)
        ):
            open_links.setdefault(row["source_key"], {})[row["source_id"]] = row["url"]

        items = boards

        deadline = net.clock() + max_minutes * 60
        stats = {"partial": bool(only), "sources": len(items), "failed": 0, "postings": 0, "new": 0,
                 "rejected": {"title": 0, "location": 0, "score": 0, "not_open": 0, "scam": 0, "expired": 0},
                 # Of `postings`, how many the filters leave out, by reason: the ones under "rejected", which this check
                 # met for the first time, and the ones an earlier check left out and this one passed over.
                 "left_out": {},
                 "closed": 0, "links_gone": 0, "drafts_closed": [], "reposted": 0, "redated": 0, "new_ids": []}
        if rescored and "put_off" in rescored:
            stats["rescore_put_off"] = rescored["put_off"]
        elif rescored:
            stats["rescored"] = rescored
        if unmeasured:
            stats["unmeasured"] = unmeasured
        if read_again:
            stats["read_again"] = read_again

        # Results are saved as each source finishes, so an interrupted sweep keeps what it got.
        saved = []
        # What this pan knows that the database doesn't: the boards it has yet to save, the ones it read, the ones you
        # watch, and the listings left until every board is read.
        pan: dict[str, Any] = {"pending": {f"{kind}:{ident}" for kind, ident, _ in items}, "read": set(),
                               "watched": {f"{kind}:{ident}" for kind, ident, _ in _watchlist(cfg)}, "deferred": []}

        def read(item: tuple[str, str, Any]) -> dict[str, Any]:
            key = f"{item[0]}:{item[1]}"
            return _fetch_one(item, cfg, known.get(key, set()), rejected.get(key, set()), deadline, open_links.get(key, {}),
                              textless.get(key, ()), overdue.get(key, ()), said.get(key, ()), followed.get(key), left.get(key))

        def stopped() -> dict[str, Any]:
            stats.update(partial=True, stopped=True, reached=len(items) - len(pan["pending"]))
            conn.execute("UPDATE runs SET finished_at = ?, stats = ? WHERE id = ?", (now(), json.dumps(stats), run_id))
            conn.commit()
            return stats

        for result in _as_read(items, read, deadline + MARGIN_MINUTES * 60, stop):
            before, counted = _pan_copy(pan), _counts(stats)
            try:
                _save_result(conn, result, cfg, started, stats, pan)
                saved.append({name: said for name, said in result.items() if name != "lists"})
            except Exception as err:  # One board's bad data mustn't cost the sweep every board after it.
                conn.rollback()
                pan.clear()
                pan.update(before)
                stats.clear()
                stats.update(counted)
                _save_result(conn, {**result, "error": f"Couldn't be saved. {type(err).__name__}: {err}"[:300]}, cfg, started, stats, pan)
        if stop():
            # The listings left until every board is read are left to the next check, which meets each as one it hasn't seen.
            return stopped()
        for item in items:
            if f"{item[0]}:{item[1]}" in pan["pending"]:
                _save_result(conn, _unread(item, NOT_REACHED), cfg, started, stats, pan)
        _take_in_deferred(conn, pan, items, cfg, stats, started)
        # Only the ones a board still lists were read again. The rest are gone from the boards, so there was nothing to read.
        reread = sum(len(untitled.get(result["source_key"], set()) & set(result["seen"])) for result in saved)
        if reread:
            stats["read_untitled"] = reread
        listed = {(result["source_key"], source_id) for result in saved for source_id in result["seen"]}
        if mended & listed:
            stats["rules_again"] = len(mended & listed)

        # Only once every board is saved, so a job one board dropped but another still lists stays as it is.
        for result in saved:
            if result["error"]:
                continue
            try:
                _close_missing(conn, result, cfg, started)
                conn.commit()
            except Exception:  # Left to the next sweep, which looks again.
                conn.rollback()
        if not only:
            _close_left_ready(conn, stats)
            _check_links(conn, saved, stats, started, run_id, min(deadline, net.clock() + LINK_MINUTES * 60), stop)
        if stop():  # The listings marked down are settled by the next check, as after one that was interrupted.
            return stopped()
        _settle(conn, cfg, pan["watched"], started, stats)

        read_today = {(result["source_key"], source_id): posting for result in saved for source_id, posting in result.get("edits", {}).items()}
        stats["expired"] = len(settle_expired(conn, cfg=cfg, read_today=read_today))
        conn.execute(
            "UPDATE runs SET finished_at = ?, stats = ? WHERE id = ?",
            (now(), json.dumps(stats), run_id),
        )
        conn.commit()
        return stats
    except BaseException:
        # Stopped, by Ctrl+C or a signal, or failed: the row is closed even so, as a partial look at the boards, or the
        # pan would still seem to be going and hold up the next one, and Rescore now, until it went stale.
        try:
            conn.rollback()
            conn.execute("UPDATE runs SET finished_at = ?, stats = ? WHERE id = ?",
                         (now(), CUT_SHORT, run_id))
            conn.commit()
        except sqlite3.Error:
            pass  # The database itself is the trouble: the row goes stale as before.
        raise


def _let_in_again(conn, cfg: dict[str, Any]) -> int:
    """Forget each posting left out for its title, place or score that a change to the settings may let in, so this
    pan reads it again as it would a new one, and return how many. A pan otherwise passes over a posting it left out
    before, so a wider filter would never bring one back.

    It judges as a board check does before it reads a whole posting, from the title and place kept with each, and as
    Profile's preview of what a change lets in does: one the settings it was last judged with would let past too was
    left out for what only the whole posting says, such as its industry, so it stays left out. Where those settings
    aren't known, as in a workspace from before they were kept, or were judged while the Census list was missing, each
    one the settings now let past is read again, once. A posting left out before Pyrite kept its title and place can't
    be judged from what's kept, so _read_untitled_again has the pan read it again instead.

    One that only its words could keep, with a title no role type takes, is read again when the words you score change.

    A score comes from the whole posting, which isn't kept, so one left out for its score is read again whenever its
    title and place still pass and the change could raise a score: anything that scores it, or a lower `min_score`.
    A higher limit alone lets none in. One that still falls short is left out again."""
    used = scoring.settings_used(cfg)
    had = get_meta(conn, LEFT_OUT_SETTINGS)
    if had == used:
        return 0
    judged, was = _gate_cfg(cfg), scoring.settings_judged(had)
    before = _gate_cfg(was) if was is not None else None
    reasons = ("title", "location", "score") if _score_may_rise(had, used) else ("title", "location")
    near: tuple[dict[tuple[str, str], bool], dict[tuple[str, str], bool]] = {}, {}
    other_words = before is not None and _keywords(before) != _keywords(judged)

    def let_in(row) -> bool:
        args = (row["title"] or "", row["location"] or "")
        named = (row["workplace"] or "", row["company"] or "")
        by_title, by_words = _chances(*args, judged, *named, near[0])
        if not by_title and not by_words:
            return False
        if row["reason"] == "score":
            return True
        try:
            title_before, words_before = (False, False) if before is None else _chances(*args, before, *named, near[1])
            return (by_title and not title_before) or (by_words and (not words_before or other_words))
        except (re.error, TypeError, ValueError, KeyError, AttributeError):
            return True  # Settings kept from before that can't be judged with any more: read it again.

    gone = [(row["source_key"], row["source_id"]) for row in conn.execute(
        "SELECT source_key, source_id, reason, company, title, location, workplace FROM rejected "
        f"WHERE reason IN ({','.join('?' * len(reasons))}) AND title IS NOT NULL", reasons).fetchall() if let_in(row)]
    conn.executemany("DELETE FROM rejected WHERE source_key = ? AND source_id = ?", gone)
    set_meta(conn, LEFT_OUT_SETTINGS, used)
    return len(gone)


def _keywords(cfg: dict[str, Any]) -> Any:
    """The words that score, which settings kept from before (score.settings_judged) may hold as another kind of list."""
    return json.loads(json.dumps(cfg["scoring"].get("keywords") or []))


def _read_newer_scoring(conn, cfg: dict[str, Any]) -> set[tuple[str, str]]:
    """Forget each posting left out before that a newer scoring may let in, so this pan reads it again, and return them. No
    setting changed, so nothing else would (_let_in_again). Not a rescore's to do, since that removes nothing (#815): one by hand keeps the
    version it found, for the next pan."""
    was = int(get_meta(conn, LEFT_OUT_VERSION) or scoring_version(conn))
    gone: set[tuple[str, str]] = set()
    if was < scoring.TOWN_ALONE_VERSION:
        gone |= {(row["source_key"], row["source_id"]) for row in conn.execute(
            "SELECT source_key, source_id, location FROM rejected WHERE reason = 'location'").fetchall()
            if scoring.names_your_town(row["location"] or "", cfg.get("location") or {})}
    if was < scoring.OTHER_TITLE_VERSION:  # And so before AREA_VERSION and SUBURB_VERSION, for the same ones.
        judged = _gate_cfg(cfg)
        gone |= {(row["source_key"], row["source_id"]) for row in conn.execute(
            "SELECT source_key, source_id, company, title, location, workplace FROM rejected "
            "WHERE reason IN ('title', 'location') AND title IS NOT NULL").fetchall()
            if _is_candidate(row["title"], row["location"] or "", judged, row["workplace"] or "", row["company"] or "")}
    conn.executemany("DELETE FROM rejected WHERE source_key = ? AND source_id = ?", sorted(gone))
    set_meta(conn, LEFT_OUT_VERSION, str(scoring.VERSION))
    return gone


def _read_untitled_again(conn, boards: set[str]) -> dict[str, set[str]]:
    """Forget each posting on these boards left out for its title or place before Pyrite kept those, so this pan reads
    it again, once, as a new one. Returns them by board. Nothing kept says what it was, so no setting could ever let it
    back in: a filter widened since would pass over it for good. This read keeps its title and place, so from here on
    it's judged as the rest. Judging a title and place again costs nothing more than reading the board. One left out for
    its score would have its whole posting fetched again, so those stay as they are."""
    found: dict[str, set[str]] = {}
    for row in conn.execute("SELECT source_key, source_id FROM rejected WHERE title IS NULL AND reason IN ('title', 'location')"):
        if row["source_key"] in boards:
            found.setdefault(row["source_key"], set()).add(row["source_id"])
    conn.executemany("DELETE FROM rejected WHERE source_key = ? AND source_id = ?",
                     [(board, source_id) for board, ids in found.items() for source_id in ids])
    return found


def _today() -> str:
    return date.today().isoformat()


def _without_text(conn, cfg: dict[str, Any], boards: set[str], started: str) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """The postings on these boards whose text this pan should ask for, by board: of the prospects stored without it, and
    of those left out for the score they got without it. Until #750 a board's remote role under a far town was judged by
    its title alone. Each is asked for until it's read once, TEXTS_A_DAY at most, in turn, so one that can't be read
    doesn't hold up the rest. One you've sent keeps the record it was sent with."""
    kept = json.loads(get_meta(conn, TEXTS_READ) or "{}")
    since = kept.get("since") or started
    used = kept.get("used", 0) if kept.get("day") == _today() else 0
    waiting = [("job", row["source_key"], row["source_id"]) for row in conn.execute(
        "SELECT jobs.source_key, jobs.source_id FROM jobs JOIN listings USING (source_key, source_id) "
        f"WHERE TRIM(jobs.description) = '' AND jobs.posting_closed_at IS NULL AND listings.read_at IS NULL "
        f"AND (jobs.status IN ({','.join('?' * len(NOT_SENT))}) OR jobs.left_out IS NOT NULL)", NOT_SENT)]
    judged = _gate_cfg(cfg)
    for row in conn.execute("SELECT * FROM rejected WHERE reason = 'score' AND workplace != '' AND ts < ?", (since,)):
        place = (row["title"] or "", row["location"] or "", judged)
        if (row["source_key"].partition(":")[0] in sources.DETAILS and _is_candidate(*place, row["workplace"], row["company"] or "")
                and not _is_candidate(*place, "", row["company"] or "")):
            waiting.append(("rejected", row["source_key"], row["source_id"]))
    last = tuple(kept.get("last") or ())
    waiting = sorted((found for found in waiting if found[1] in boards), key=lambda found: (found <= last, found))
    asked = waiting[:max(0, TEXTS_A_DAY - used)]
    set_meta(conn, TEXTS_READ, json.dumps({"since": since, "day": _today(), "used": used + len(asked),
                                          "last": asked[-1] if asked else list(last)}))
    conn.commit()
    by_board: tuple[dict[str, list[str]], dict[str, list[str]]] = ({}, {})
    for kind, key, source_id in asked:
        by_board[kind == "rejected"].setdefault(key, []).append(source_id)
    return by_board


def _take_text(conn, key: str, source_id: str, posting, cfg: dict[str, Any], ts: str, put_off: bool = False) -> None:
    """Give a job stored with no text the one its board has now, and judge a prospect with it, unless this check has `put_off`
    scoring them for want of a copy: then the rescore that waits does it (rescore_if_outdated)."""
    conn.execute("UPDATE listings SET read_at = ? WHERE source_key = ? AND source_id = ?", (ts, key, source_id))
    if not posting.description.strip():
        return
    conn.execute("UPDATE listings SET listed_text = ? WHERE source_key = ? AND source_id = ?", (_print(posting.description), key, source_id))
    changed = conn.execute(
        "UPDATE jobs SET description = ?, comp = COALESCE(NULLIF(comp, ''), ?), dedupe_key = ? WHERE source_key = ? AND source_id = ? "
        f"AND TRIM(description) = '' AND (status IN ({','.join('?' * len(NOT_SENT))}) OR left_out IS NOT NULL)",
        (posting.description, posting.comp, dedupe_key(posting.title, posting.description), key, source_id,
         *NOT_SENT)).rowcount
    row = conn.execute(f"SELECT * FROM jobs WHERE source_key = ? AND source_id = ? AND {_JUDGED}", (key, source_id)).fetchone()
    if changed and row and not put_off:
        _apply(conn, row, *_judgement(conn, row, cfg))


# The jobs a board's edits reach: any you haven't sent, and one your filters left out, which may take it now (#764).
_UNSENT = f"(jobs.applied_at IS NULL AND (jobs.status IN ({','.join(repr(status) for status in NOT_SENT)}) OR jobs.left_out IS NOT NULL))"


def _same_words(one: str | None, other: str | None) -> bool:
    return (one or "").split() == (other or "").split()


def _print(text: str) -> str:
    """A print of a posting's text, whatever its spacing and marks, with a figure told from another by where it's cut."""
    return hashlib.sha256(re.sub(r"(?<!\d)[\W_]+|[\W_]+(?!\d)", "", " ".join(text.split())).encode()).hexdigest()[:24]


def _letters(text: str) -> str:
    return re.sub(r"[\W_]+", "", text)


def _note_lists(conn, key: str, result: dict[str, Any]) -> None:
    """Keep what the board's list says of each listing, to tell an edit by. One it says something else of, whose posting
    couldn't be read again, keeps what was kept, so the next check asks for it."""
    lists, edits = result.get("lists", {}), result.get("edits", {})
    texts = {posting.source_id: _print(posting.description) for posting in result["postings"] if posting.description.strip()}
    for row in conn.execute(f"SELECT listings.*, {_UNSENT} AS unsent FROM listings JOIN jobs ON jobs.id = listings.job_id "
                            "WHERE listings.source_key = ?", (key,)).fetchall():
        said = lists.get(row["source_id"])
        # One you passed on keeps it too, in case you put it back.
        if said is None or (row["listed_title"] is not None and (not row["unsent"] or (row["source_id"] not in edits and _moved_in_list(row, said)))):
            continue
        said = {**said, "listed_date": said["listed_date"] or row["listed_date"] or "",  # "Posted 30+ Days Ago" is no date.
                "listed_text": row["listed_text"] or texts.get(row["source_id"])}
        if any(row[name] != value for name, value in said.items()):
            conn.execute(f"UPDATE listings SET {', '.join(f'{name} = ?' for name in said)} WHERE source_key = ? AND source_id = ?",
                         (*said.values(), key, row["source_id"]))


def _take_edit(conn, key: str, source_id: str, posting: sources.Posting, cfg: dict[str, Any], put_off: bool) -> None:
    """Give a job you haven't sent what its board's posting says now, and score it again (#764). What you wrote in stays, with
    the board's text kept beside it (`board_text`), unless it's what the posting said before. The date you set stays too. Of a
    listing the job doesn't follow only the place is taken, for _settle to go by."""
    listing = conn.execute("SELECT * FROM listings WHERE source_key = ? AND source_id = ?", (key, source_id)).fetchone()
    job = conn.execute(f"SELECT * FROM jobs WHERE id = ? AND {_UNSENT}", (listing["job_id"],)).fetchone() if listing else None
    if not job:
        return
    if key.startswith("ashby:") and (was_written := sources.ashby_place_was(posting.location)) and _same_words(listing["location"], was_written):
        listing, job = _write_place_anew(conn, listing, job, posting.location, cfg, put_off)
    same = _print(posting.description) if posting.description.strip() else None
    # A board that says nothing of the workplace has taken nothing back, unless the place is another.
    there = _same_words(job["location"] if listing["location"] is None else listing["location"], posting.location)
    place = {"location": posting.location, "workplace": posting.workplace or (listing["workplace"] if there else "")}
    placed = bool(posting.location.strip()) and not (
        there and (not posting.workplace or listing["workplace"] is None or scoring.workplace_kind(listing["workplace"]) == posting.workplace))
    if placed:
        conn.execute("UPDATE listings SET location = ?, workplace = ? WHERE source_key = ? AND source_id = ?", (*place.values(), key, source_id))
    if same:
        conn.execute("UPDATE listings SET listed_text = ? WHERE source_key = ? AND source_id = ?", (same, key, source_id))
    if (job["source_key"], job["source_id"]) != (key, source_id):
        return

    linked = _yours(conn, job)
    # Every word of a job with one listing is that listing's, so an edit made before Pyrite kept what a list says shows too.
    alone = not linked and conn.execute("SELECT COUNT(*) FROM listings WHERE job_id = ?", (job["id"],)).fetchone()[0] == 1
    wrote = {label: linked or tracking.written_in(conn, job["id"], label) for label in ("Pay", "Description")}
    changed: dict[str, Any] = {}
    news, what = [], []

    def take(field: str, was: str | None, now_: str, yours: bool) -> bool:
        """Whether the board changed this from what it `was`, having taken it unless what the job has is yours."""
        if was is None or _same_words(was, now_):
            return False
        if not yours or _same_words(job[field], was):
            changed[field] = now_
        return True

    was_title = job["title"] if alone else listing["listed_title"]
    if posting.title.strip() and take("title", was_title, posting.title, linked):
        news.append(f"title is now {posting.title}")
        what.append("title")
    if placed:
        if not linked or _same_words(job["location"], listing["location"]):
            changed.update(place)
        how = "" if posting.workplace in posting.location.lower() else f", {posting.workplace}"
        # The country an older version left out (sources.remote_in) is no news of the posting.
        own, country = scoring.split_country(posting.location)
        if not country or own != (job["location"] or "Remote"):
            news.append(f"place is now {posting.location}{how}")
            what.append("place")

    # The text itself, whose closing date and pay are named apart.
    before = _text(job)
    printed = listing["listed_text"] or (_print(before) if before.strip() and (linked or (alone and not wrote["Description"])) else None)
    # Nothing kept, and the same words apart only by their spaces and marks: an older version read the posting's tables run
    # together, as "Pay range$120,000". A job with no draft takes them as they're read now, which is no news of the posting.
    respaced = bool(same and printed and not listing["listed_text"] and _letters(before) == _letters(posting.description))
    if respaced and not linked and not job["app_folder"] and not _same_words(before, posting.description):
        changed["description"] = posting.description
    reworded = bool(same and printed and same != printed and not respaced)
    if reworded:
        if not wrote["Description"] or _print(job["description"] or "") == printed:
            changed["description"] = posting.description
        if job["board_text"] or "description" not in changed:
            changed["board_text"] = posting.description
    # Pay read from a text nobody changed is a rule of Pyrite's that did, which is no news of the posting.
    was_pay = (job["comp"] or "") if (alone or reworded) and not wrote["Pay"] else listing["listed_comp"]
    if (was_pay != posting.comp and (reworded or posting.comp != sources.find_comp(posting.description, posting.title, posting.location))
            and take("comp", was_pay, posting.comp, wrote["Pay"])):
        news.append(f"pay is now {posting.comp}" if posting.comp else "it no longer gives its pay")
        what.append("pay")
    today, places, dated, closing = date.today(), deadline.your_places(cfg), False, ""
    if reworded and (moved := _date_moved(job, before, posting, today, places)):
        dated = True
        if not job["closes_on"]:
            closing = moved[1]
            what.append("closing date")
        # With nothing in your notes to go by first, a job whose text is the board's again needs no date apart from it.
        noted = job["app_folder"] and deadline.read_notes(store.ROOT / job["app_folder"])[0]
        changed["board_closes_on"] = moved[0] or ("" if noted or "description" not in changed else None)
    # With nothing kept of the text before, other words may be only how an older version read it.
    if reworded and listing["listed_text"] and _otherwise(before, posting, job, what, dated, today, places):
        news.append("its text was edited")
        what.append("text")

    if changed.keys() & {"title", "description", "board_text"} and posting.description.strip():
        changed["dedupe_key"] = dedupe_key(posting.title, posting.description)
    # The posting before this edit and now, as far as the board said.
    where = (job["location"] if listing["location"] is None else listing["location"], listing["workplace"])
    was = _as_kept(was_title, *where, was_pay, printed or (_print(before) if before.strip() else None))
    is_now = _as_kept(posting.title if posting.title.strip() else was_title, *((place["location"], place["workplace"]) if placed else where),
                      posting.comp if "pay" in what else was_pay, same or was["text"])
    # A board that shows two versions by turns gives each its line once, not one at every check.
    version, had = _print(json.dumps(is_now))[:12], (listing["said"] or "").split()
    if (news or closing) and version not in had:
        if closing:
            log_event(conn, job["id"], CLOSING_MOVED, closing)
        if news:
            line = "; ".join(news)
            log_event(conn, job["id"], EDITED, line[0].upper() + line[1:])
        conn.execute("UPDATE listings SET said = ? WHERE source_key = ? AND source_id = ?", (" ".join([*had, version][-SAID_KEPT:]), key, source_id))
    if (what or "description" in changed) and job["app_folder"]:
        _note_edit(conn, job, what, was, is_now)
    if not changed:
        return
    conn.execute(f"UPDATE jobs SET {', '.join(f'{field} = ?' for field in changed)} WHERE id = ?", (*changed.values(), job["id"]))
    if put_off or not changed.keys() & {"title", "location", "workplace", "description", "comp"}:
        return
    now_at = get_job(conn, job["id"])
    judged = _judgement(conn, now_at, cfg)
    if not linked and (now_at["status"] == "new" or now_at["left_out"]):
        _apply(conn, now_at, *judged)
    elif not judged[2]:
        _score(conn, job["id"], judged[0])


def _write_place_anew(conn, listing, job, place: str, cfg: dict[str, Any], put_off: bool) -> tuple[Any, Any]:
    """Give a listing whose place an older version wrote otherwise (sources.ashby_place_was), and its job, the place as it's
    written now. No edit of the board's, so nothing is said or scored for it. Only a job left out for its place is judged again."""
    at = (listing["source_key"], listing["source_id"])
    conn.execute("UPDATE listings SET location = ? WHERE source_key = ? AND source_id = ?", (place, *at))
    if (job["source_key"], job["source_id"]) == at and _same_words(job["location"], listing["location"]):
        conn.execute("UPDATE jobs SET location = ? WHERE id = ?", (place, job["id"]))
        if job["left_out"] == "location" and not put_off:
            now_at = get_job(conn, job["id"])
            _apply(conn, now_at, *_judgement(conn, now_at, cfg))
    return conn.execute("SELECT * FROM listings WHERE source_key = ? AND source_id = ?", at).fetchone(), get_job(conn, job["id"])


def _date_moved(job, before: str, posting: sources.Posting, today: date, places: tuple[str, ...]) -> tuple[str, str] | None:
    """The firm closing date an edited posting gives now, "" for none, and what to say of it, or None where it's the one it gave."""
    link = job["url"] or ""

    def firm(text: str, place: str, title: str) -> str:
        when, sure = deadline.to_keep(text, today, place, places, link, title)
        return when if when and sure else ""
    was = firm(before, job["location"] or "", job["title"]) if job["board_closes_on"] is None else job["board_closes_on"]
    now_ = firm(posting.description, posting.location or job["location"] or "", posting.title)
    if was != now_:
        return now_, _moved_said(was, now_)
    # One held open by a later day it gave gives no firm date, but it did give a day, which its notes may have too.
    held = deadline.held(before, today, job["location"] or "", places, link, job["title"]) if job["board_closes_on"] is None and not was else ("", "")
    if held[0] and held != deadline.held(posting.description, today, posting.location or job["location"] or "", places, link, posting.title):
        return "", _moved_said(held[0], "")
    return None


def _moved_said(was: str, now_: str) -> str:
    if not now_:
        return f"The posting no longer says it closes on {deadline.label(was)}"
    return f"The board moved it from {deadline.label(was)} to {deadline.label(now_)}" if was else f"The posting now says it closes on {deadline.label(now_)}"


def _otherwise(before: str, posting: sources.Posting, job, what: list[str], dated: bool, today: date, places: tuple[str, ...]) -> bool:
    """Whether an edited text differs in more than what is already named: its title, pay or closing date."""
    def lines(text: str) -> dict[str, str]:
        return {_print(line): line for line in re.split(r"\n+|(?<=[.!?])\s+", text) if re.search(r"\w", line)}
    old, new = lines(before), lines(posting.description)

    def named(line: str) -> bool:
        return (("pay" in what and bool(sources.find_comp(line))) or (dated and deadline.in_posting(line, today, "", places)[0] is not None)
                or ("title" in what and any(title.lower() in line.lower() for title in (job["title"], posting.title))))
    return any(not named(line) for line in (*(old[at] for at in old.keys() - new.keys()), *(new[at] for at in new.keys() - old.keys())))


SAID_KEPT = 20  # How many of a posting's versions are remembered as said on the timeline.
# The meta record of what a posting changed since the draft in a job's folder was written from it, by the job's number.
SINCE_DRAFT = "posting_changed:"


def _posting_kept(job) -> str | None:
    """A print of posting.md, which the draft beside it was written from: what's kept of an edit stands while that's the same."""
    return seal.file_digest(store.ROOT / job["app_folder"] / checks.POSTING_FILE) if job["app_folder"] else None


def _as_kept(title: str | None, place: str | None, workplace: str | None, pay: str | None, text: str | None) -> dict[str, Any]:
    """A posting as SINCE_DRAFT keeps it, to tell one that's back to what it was."""
    return {"title": (title or "").split(), "place": [*(place or "").split(), scoring.workplace_kind(workplace or "")],
            "pay": (pay or "").split(), "text": text}


def _note_edit(conn, job, what: list[str], was: dict[str, Any], is_now: dict[str, Any]) -> None:
    """Keep what a board changed since the draft was written, or nothing where it has put all of it back. `was` is the
    posting before this edit, which is what the draft was written from where none is kept yet."""
    had = _noted(conn, job) or {"what": [], "was": was}
    moved = {name for name in is_now if had["was"][name] != is_now[name]}
    if not moved:
        drafted_anew(conn, job["id"])
        return
    # The closing date is in the text.
    both = [name for name in ("title", "place", "pay", "closing date", "text")
            if name in (*had["what"], *what) and ("text" if name == "closing date" else name) in moved]
    set_meta(conn, f"{SINCE_DRAFT}{job['id']}", json.dumps({"at": now(), "what": both, "posting": _posting_kept(job), "was": had["was"]}))


def _noted(conn, job) -> dict[str, Any] | None:
    """What's kept of the edits since a job's draft was written, for as long as posting.md is the one it was noted beside."""
    kept = get_meta(conn, f"{SINCE_DRAFT}{job['id']}") if job["app_folder"] else None
    found = json.loads(kept) if kept else None
    return found if found and found.get("was") and found["posting"] == _posting_kept(job) else None


def changed_since_drafted(conn, job) -> dict[str, Any] | None:
    """When a job's posting last changed since its draft was written, and what in it did, for a job you haven't sent (#764)."""
    found = None if job["applied_at"] else _noted(conn, job)
    return {"at": found["at"], "what": found["what"]} if found and found["what"] else None


def posting_is_old(conn, job) -> bool:
    """Whether the posting changed since posting.md was saved, so a whole new draft has it saved again first. One that says
    something else with no edit noted holds what you wrote in it, and stays."""
    if not job["app_folder"] or not get_meta(conn, f"{SINCE_DRAFT}{job['id']}"):
        return False
    return bool(_noted(conn, job) or checks.written_from(job, store.ROOT / job["app_folder"]))


def drafted_anew(conn, job_id: int) -> None:
    """The draft has been written from the posting as it is now, so nothing has changed since."""
    conn.execute("DELETE FROM meta WHERE key = ?", (f"{SINCE_DRAFT}{job_id}",))


def _read_places_again(conn, cfg: dict[str, Any]) -> list[tuple[str, str]]:
    """Forget the newest postings left out for their title or place before each place was read alone, if they'd pass now, so
    this pan reads them again as new ones: PLACES_AGAIN_A_DAY a day until none is left. Returns them. One left out
    again is dated after this began, so it's read once more and never twice."""
    since, _, last = (get_meta(conn, PLACES_AGAIN) or now()).partition(" ")
    today = now()[:10]
    if since == "done" or last == today:
        return []
    judged, gone = _gate_cfg(cfg), []
    for row in conn.execute("SELECT source_key, source_id, company, title, location, workplace FROM rejected WHERE title IS NOT NULL "
                            "AND reason IN ('title', 'location') AND ts < ? ORDER BY ts DESC, rowid DESC", (since,)):
        if _is_candidate(row["title"], row["location"] or "", judged, row["workplace"] or "", row["company"] or ""):
            gone.append((row["source_key"], row["source_id"]))
            if len(gone) == PLACES_AGAIN_A_DAY:
                break
    conn.executemany("DELETE FROM rejected WHERE source_key = ? AND source_id = ?", gone)
    set_meta(conn, PLACES_AGAIN, f"{since} {today}" if len(gone) == PLACES_AGAIN_A_DAY else "done")
    return gone


def _read_wording_again(conn, most: int) -> list[tuple[str, str]]:
    """The postings dropped as no opening, a scam or past their date before Pyrite kept the text of those, for this pan to
    read again: the newest `most` of them, which is what _read_places_again leaves of the day's number, until each has
    been read once. Read, one is a prospect, or left out with its text, which every check from then on judges it by
    (_worded_again). One whose title alone says it's no opening stays as it is."""
    today = now()[:10]
    if today in (get_meta(conn, WORDING_AGAIN), (get_meta(conn, PLACES_AGAIN) or "").partition(" ")[2]):
        return []
    waiting = [(row["source_key"], row["source_id"]) for row in conn.execute(
        f"SELECT source_key, source_id, title FROM rejected WHERE reason {_WORDING} AND description IS NULL "
        "ORDER BY COALESCE(listed, ts) DESC, ts DESC, rowid DESC") if not quality.not_an_opening(row["title"] or "", "")]
    if waiting:
        set_meta(conn, WORDING_AGAIN, today)
    return waiting[:most]


def _score_may_rise(had: str | None, used: str) -> bool:
    """Whether a change from the settings `had` to `used` (as score.settings_used writes them) could let in a posting
    left out for its score: anything but `min_score` changed, or it went down. Settings that can't be read back may."""
    try:
        was, now_ = json.loads(had or ""), json.loads(used)
    except ValueError:
        return True
    if not isinstance(was, dict) or not isinstance(now_, dict):
        return True
    old, new = was.pop("min_score", None), now_.pop("min_score", None)
    if was != now_:
        return True
    try:
        return new is None or old is None or float(new) < float(old)
    except (TypeError, ValueError):
        return old != new


def _pan_copy(pan: dict[str, Any]) -> dict[str, Any]:
    """What a pan knows, as it was before a board's save that may be rolled back."""
    return {**pan, "pending": set(pan["pending"]), "read": set(pan["read"]), "deferred": list(pan["deferred"])}


def _take_in_deferred(conn, pan: dict[str, Any], items, cfg: dict[str, Any], stats: dict[str, Any], started: str) -> None:
    """The listings that are reposts, or may be, now that every board is read, in the watch list's order, so it
    doesn't matter which board finished first. One that can't be saved is left to the next
    pan, which meets it as a listing it hasn't seen, and none of what it counted stays."""
    pan["pending"], pan["final"] = set(), True
    order = {f"{kind}:{ident}": at for at, (kind, ident, _) in enumerate(items)}
    deferred, pan["deferred"] = sorted(pan["deferred"], key=lambda entry: order.get(entry[1], len(order))), []
    for posting, key, ts, baseline, first in deferred:
        counted = _counts(stats)
        try:
            _ingest(conn, posting, cfg, stats, ts, key, started, baseline, pan, first)
            conn.commit()
        except Exception:
            conn.rollback()
            stats.clear()
            stats.update(counted)


def _places_measured(conn, unmeasured: str | None, started: str) -> None:
    """While the Census list is missing, places are judged by name alone, so a posting a few miles from home can be left
    out for its place. Once the list is here, those left out since it went missing that name a town and its state are
    forgotten, so this pan reads them again and measures them."""
    since = get_meta(conn, PLACES_MISSING_SINCE)
    if unmeasured:
        if not since:
            set_meta(conn, PLACES_MISSING_SINCE, started)
    elif since:
        for row in conn.execute("SELECT source_key, source_id, location FROM rejected WHERE reason = 'location' AND ts >= ?",
                                (since,)).fetchall():
            if nearby.towns_and_states(row["location"] or ""):
                conn.execute("DELETE FROM rejected WHERE source_key = ? AND source_id = ?", (row["source_key"], row["source_id"]))
        conn.execute("DELETE FROM meta WHERE key = ?", (PLACES_MISSING_SINCE,))


def ghost_after_days(cfg: dict[str, Any]) -> int:
    return cfg["run"].get("ghost_after_down_days", DEFAULT_GHOST_AFTER_DOWN_DAYS)


def waiting_on_gone(job) -> bool:
    """A sent application whose posting is down and that you haven't updated since: no reply, decision or next step of your own."""
    return (job["status"] == "applied" and bool(job["posting_closed_at"])
            and (job["next_action"] or "") in ("", "Follow up"))


def ghosting(conn, cfg: dict[str, Any], clock: datetime | None = None) -> dict[int, dict[str, Any]]:
    """When each application waiting on a posting that's gone counts as ghosted, by job: the day ("on"), and the day and
    the words of what it's counted from ("since", "counted"). To do, Waiting to hear and the board check all read it
    here, so the day the page names is the day it happens (#746).

    It's `ghost_after_down_days` after the last thing that happened: the posting came down, you applied, an interview was
    held, you wrote to them, or you changed its status. With an interview still to come, or the setting at 0, "on" is None."""
    from . import interviews, outreach  # Here, since outreach reads a good deal that a board check never needs.

    clock, days = clock or datetime.now(), ghost_after_days(cfg)
    found: dict[int, dict[str, Any]] = {}
    for job in conn.execute("SELECT * FROM jobs WHERE status = 'applied' AND posting_closed_at IS NOT NULL AND joined_to IS NULL").fetchall():
        if not waiting_on_gone(job):
            continue
        rounds = interviews.rounds(conn, job["id"])
        held = [date.fromisoformat(row["at"][:10]) for row in rounds if interviews._over(row["at"], clock)]
        # The first of two on one day is the one named, so the posting's own day is, unless something came after it.
        since, counted = max([(local_day(job["posting_closed_at"]), ""),
                              *([(store.day_applied(job), "when you applied")] if job["applied_at"] else []),
                              *((day, "your last interview") for day in held),
                              *((outreach._sent_day(row), "your last note") for row in outreach._sent(conn, job["id"])),
                              *([(local_day(job["status_changed_at"]), "your last update")]
                                if job["status_changed_at"] and job["status_changed_at"] != job["applied_at"] else [])],
                             key=lambda event: event[0])
        waits = not days or len(held) < len(rounds)
        found[job["id"]] = {"on": None if waits else since + timedelta(days=days), "since": since, "counted": counted}
    return found


def settle_gone(conn, cfg: dict[str, Any], clock: datetime | None = None, unread: str = "") -> list[int]:
    """Mark ghosted each sent application whose posting is down and whose day has come (ghosting()). The last step of a
    board check, after mail.

    Mail the inbox flagged that you haven't dealt with yet holds a job back, since it may be the reply. Mail that
    couldn't be read doesn't, or an expired login would hold every one for good: its line then says when it last was,
    which is `unread` (mail.unread_said()), and the job is still watched for a reply.
    """
    clock = clock or datetime.now()
    flagged = possible_replies(conn)
    settled = []
    for job_id, due in ghosting(conn, cfg, clock).items():
        if due["on"] is None or clock.date() < due["on"] or job_id in flagged:
            continue
        down, since = local_day(get_job(conn, job_id)["posting_closed_at"]), due["since"]
        counted = f", counted from {due['counted']} on {since:%b} {since.day}" if due["counted"] else ""
        set_status(conn, job_id, "ghosted",
                   f"{AUTO_GHOSTED} on {down:%b} {down.day} and nothing came back in {ghost_after_days(cfg)} days{counted}. "
                   f"{unread + ' ' if unread else ''}Reopen it if they get in touch.", cfg["run"]["follow_up_days"])
        settled.append(job_id)
    conn.commit()
    return settled


def _overdue(conn, today: date, cfg: dict[str, Any]) -> list[tuple[Any, dict[str, Any]]]:
    """Each job not yet sent whose firm deadline has gone by, with that deadline. A floor ("at least until") doesn't count,
    and a job you put back with Undo pass after the sweep passed on it is left alone from then on. `cfg`'s places say the
    country of a job's town written alone, which says how its date is written."""
    places, found = deadline.your_places(cfg), []
    for job in conn.execute(f"SELECT * FROM jobs WHERE status IN ({','.join('?' * len(NOT_SENT))}) AND applied_at IS NULL", NOT_SENT).fetchall():
        info = deadline.for_stored(dict(job), ROOT / job["app_folder"] if job["app_folder"] else None, today, places)
        if deadline.expired(info) and not _passed_once(conn, job):
            found.append((job, info))
    return found


def _passed_once(conn, job) -> bool:
    """Whether Pyrite passed on a job for its date before, which it does once."""
    return conn.execute("SELECT 1 FROM events WHERE job_id = ? AND kind = 'passed' AND detail LIKE ?", (job["id"], AUTO_PASSED + "%")).fetchone() is not None


def _may_be_listed(conn, job, cfg: dict[str, Any]) -> bool:
    """Whether a board you watch lists a job, so its closing date alone doesn't pass on it: one seen there lately, or on a board
    that hasn't been out of reach for as long as a listing counts for (_out_of_reach). Not one whose date you set."""
    if job["closes_on"] or job["source_key"] not in {f"{kind}:{ident}" for kind, ident, _ in _watchlist(cfg)}:
        return False
    at = conn.execute("SELECT closed_at, last_seen FROM listings WHERE source_key = ? AND source_id = ?",
                      (job["source_key"], job["source_id"])).fetchone() or {"closed_at": job["posting_closed_at"], "last_seen": job["last_seen"]}
    if at["closed_at"] or at["last_seen"] >= _unseen_since(cfg):
        return not at["closed_at"]
    return job["source_key"] not in _answering(conn) and not _out_of_reach(conn, cfg)(job["source_key"], at["last_seen"])


def _known_by(job, today: date, places: tuple[str, ...]) -> tuple[str | None, bool]:
    """The closing date a job's board is known to give it, and whether it's firm."""
    return ((job["board_closes_on"], True) if job["board_closes_on"]
            else deadline.to_keep(_text(job), today, job["location"] or "", places, job["url"] or "", job["title"]))


def _moved_to(job, posting: sources.Posting, today: date, places: tuple[str, ...]) -> str | None:
    """The closing date to act on in place of one that has gone by, from the job's posting as it is today: the one it gives,
    if that hasn't gone by too, though it may never have moved, as where your notes had another. "" where it gives no firm
    one any more, or None where it has nothing to say against the one gone by."""
    when, firm = deadline.to_keep(posting.description, today, job["location"] or "", places, job["url"] or "", posting.title)
    if when and firm:
        return when if when >= today.isoformat() else None
    return None if (when, firm) == _known_by(job, today, places) else ""


def settle_expired(conn, today: date | None = None, cfg: dict[str, Any] | None = None,
                   read_today: dict[tuple[str, str], sources.Posting] | None = None) -> list[int]:
    """Pass on each job not yet sent whose firm deadline has gone by (_overdue), unless a board you watch still lists it. A date
    read from words may be only for early applicants, or for somebody else, so while the board has the job up it stays, and
    says its date has passed (kept_past). Taken down, it closes as any other (_settle). The date you set yourself passes on
    it wherever it's listed.

    `read_today` has the postings a board check has just read, by board and id. One that gives another date than the one gone
    by moves it (#764), and the new one is kept apart in `board_closes_on`, since a draft is checked against the text it was
    written from."""
    today, cfg = today or date.today(), cfg or {}
    passed = []
    for job, info in _overdue(conn, today, cfg):
        if _may_be_listed(conn, job, cfg):
            posting, places = (read_today or {}).get((job["source_key"], job["source_id"])), deadline.your_places(cfg)
            if posting and posting.description.strip() and (moved := _moved_to(job, posting, today, places)) is not None:
                conn.execute("UPDATE jobs SET board_closes_on = ? WHERE id = ?", (moved, job["id"]))
                was = deadline.label(info["deadline"])
                log_event(conn, job["id"], CLOSING_MOVED, f"Its board says {deadline.label(moved)}, not {was}"
                          if moved and moved == _known_by(job, today, places)[0] else _moved_said(info["deadline"], moved))
            continue
        set_status(conn, job["id"], "passed",
                   f"{AUTO_PASSED}, {deadline.label(info['deadline'])}, has gone by"
                   + (f", and so has the later day it gave, {deadline.label(info['deadline_later'])}" if info["deadline_later"] else "")
                   + ". Undo the pass if it's still taking applications.")
        passed.append(job["id"])
    conn.commit()
    return passed


def kept_past(conn, job, cfg: dict[str, Any]) -> str:
    """Why a job whose firm deadline has gone by isn't passed on, in a sentence, or "" where the next board check passes on it."""
    if _passed_once(conn, job):
        return "You put it back, so no board check passes on it again."
    if not _may_be_listed(conn, job, cfg):
        return ""
    seen = conn.execute("SELECT last_seen FROM listings WHERE source_key = ? AND source_id = ?", (job["source_key"], job["source_id"])).fetchone()
    board = conn.execute("SELECT last_run, last_error FROM source_status WHERE source_key = ?", (job["source_key"],)).fetchone()
    # Up only as far as the last check of its board says: one that couldn't read it says nothing either way.
    listed = board and not board["last_error"] and (seen or job)["last_seen"] >= (board["last_run"] or "")
    return ("Its board still lists it, so Pyrite didn't pass on it." if listed
            else "The last board check couldn't tell whether it's still listed, so Pyrite didn't pass on it.")


def gate(description: str, today: date | None = None, place: str = "", places: tuple[str, ...] = (), link: str = "", title: str = "") -> str:
    """Why a posting that passed the filters still isn't worth storing: "expired" when its own firm deadline has gone by,
    or nothing. Only a new posting is held to this. A rescore mustn't drop a job for a date: the sweep passes on those
    instead, so their record stays. `place` is where the job is, which says how it writes a date in numbers, with the
    places you list (`places`) for a town written alone and the posting's `link`, and `title` whether
    it's an internship."""
    found = deadline.for_job(description, None, today or date.today(), place=place, places=places, link=link, title=title)
    return "expired" if deadline.expired(found) else ""


def _counts(stats: dict[str, Any]) -> dict[str, Any]:
    """What a check has counted so far, to go back to when what it's about to save is taken back."""
    return {key: dict(value) if isinstance(value, dict) else list(value) if isinstance(value, list) else value for key, value in stats.items()}


@contextmanager
def _by_itself(conn, posting, stats: dict[str, Any], lost: dict[str, tuple[str, Exception]]) -> Iterator[None]:
    """One posting's part of a board's save. If it can't be saved, it alone is taken back, with what it counted, and noted
    in `lost`. A database that's full or in use is no fault of the posting's, and stops the board's save as ever."""
    counted = _counts(stats)
    conn.execute("SAVEPOINT posting")
    try:
        yield
    except sqlite3.OperationalError:
        raise
    except Exception as err:
        conn.execute("ROLLBACK TO posting")
        stats.clear()
        stats.update(counted)
        lost[posting.source_id] = posting.title, err
    conn.execute("RELEASE posting")


def _save_result(conn, result, cfg, started, stats, pan: dict[str, Any] | None = None):
    key = result["source_key"]
    ts = now()
    if pan is not None:
        pan["pending"].discard(key)
        # Read as far as this pan goes: a job it listed that it doesn't list now isn't up any more.
        (pan["read"].discard if result["error"] else pan["read"].add)(key)
    if result["error"]:
        stats["failed"] += 1
        conn.execute(
            """INSERT INTO source_status (source_key, company, last_run, last_error, last_count)
               VALUES (?, ?, ?, ?, 0)
               ON CONFLICT (source_key) DO UPDATE SET last_run = excluded.last_run,
                   last_error = excluded.last_error, company = excluded.company, missed = NULL""",
            (key, result["company"], ts, result["error"]),
        )
        conn.commit()
        return

    count = len(result["seen"])
    stats["postings"] += count
    # The first look at a board has no history, so duplicates it finds there can't be called reposts.
    tracked = conn.execute("SELECT tracked_since, workplaces_read FROM source_status WHERE source_key = ?", (key,)).fetchone()
    baseline = not (tracked and tracked["tracked_since"])
    # A board that lists postings and has never given one text of those that fit can't give you a job, so it's failing (#758).
    # What it lists is still taken in below: which jobs are up, and which came down.
    missed = result.get("missed") or {}
    error = words.missed(missed, names=0) if missed.get("count") and missed["count"] == missed["of"] and not _text_ever_read(conn, key) else ""
    stats["failed"] += bool(error)
    conn.execute(
        """INSERT INTO source_status (source_key, company, last_run, last_ok, last_error, last_count)
           VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT (source_key) DO UPDATE SET company = excluded.company, last_run = excluded.last_run,
               last_ok = COALESCE(excluded.last_ok, last_ok), last_error = excluded.last_error, last_count = excluded.last_count""",
        (key, result["company"], ts, None if error else ts, error, count),
    )
    if not result.get("near_whole", True):
        stats.setdefault("near_unread", []).append(result["company"])
    for source_id in result["seen"]:
        _mark_seen(conn, key, source_id, ts, cfg, stats)
    # A posting Workday confirmed is up counts as seen, though its search didn't return it. Otherwise
    # the same job turning up in another city would look like a repost of one that had gone.
    for source_id in result.get("live", []):
        conn.execute("UPDATE listings SET last_seen = ? WHERE source_key = ? AND source_id = ?", (ts, key, source_id))
        conn.execute("UPDATE jobs SET last_seen = ? WHERE source_key = ? AND source_id = ?", (ts, key, source_id))
    # One recorded before each listing kept its own link has it from here on (#749), and so has one found on another site.
    conn.executemany("UPDATE listings SET url = NULL WHERE source_key = ? AND source_id = ?", [(key, path) for path in result.get("moved", [])])
    conn.executemany("UPDATE listings SET url = ?, workplace = COALESCE(workplace, ?) WHERE source_key = ? AND source_id = ? AND url IS NULL",
                     [(*link, key, source_id) for source_id, link in result.get("links", {}).items()])
    if not (tracked and tracked["workplaces_read"]):
        _read_workplaces_again(conn, key, result.get("links", {}), cfg, "rescore_put_off" in stats)
        conn.execute("UPDATE source_status SET workplaces_read = ? WHERE source_key = ?", (ts, key))
    _note_redates(conn, result, cfg, ts, stats)

    lost: dict[str, tuple[str, Exception]] = {}
    for source_id, posting in result.get("texts", {}).items():
        with _by_itself(conn, posting, stats, lost):
            _take_text(conn, key, source_id, posting, cfg, ts, "rescore_put_off" in stats)
    for source_id, posting in result.get("edits", {}).items():
        with _by_itself(conn, posting, stats, lost):
            _take_edit(conn, key, source_id, posting, cfg, "rescore_put_off" in stats)
    # One left out before that was read again is judged as a new one, and so is one that what it says no longer leaves out.
    result = {**result, "postings": [*result["postings"], *_worded_again(conn, key, result, cfg, ts)]}
    first = {row["source_id"]: row["first_seen"] or row["ts"] for row in
             conn.execute(f"SELECT source_id, first_seen, ts FROM rejected WHERE source_key = ? AND reason {_WORDING}", (key,))}
    conn.executemany("DELETE FROM rejected WHERE source_key = ? AND source_id = ?",
                     [(key, posting.source_id) for posting in result["postings"]])

    # A job you added is linked to the listing its link names before any other, then to one in its own city, wherever
    # those come in the list, and with no place, to the only one that fits.
    fresh = {(key, posting.source_id): (posting.company, norm_title(posting.title)) for posting in result["postings"]}
    _attach_by_link(conn, result["postings"], ts, key, cfg)
    for how in ("town", "alone"):
        for posting in result["postings"]:
            with _by_itself(conn, posting, stats, lost):
                if _job_id_for_listing(conn, key, posting.source_id) is None:
                    _attach_to_existing(conn, posting, ts, key, cfg, how=how, fresh=fresh)
    for posting in result["postings"]:
        if posting.source_id not in lost:
            with _by_itself(conn, posting, stats, lost):
                _ingest(conn, posting, cfg, stats, ts, key, started, baseline, pan, first.get(posting.source_id, ""))
    if lost:
        if len(lost) >= count:  # Every posting it lists, so it isn't one posting's fault.
            raise next(iter(lost.values()))[1]
        missed = {**missed, "unsaved": len(lost), "unsaved_titles": [title for title, _ in lost.values()][:words.NAMED]}
    if missed:
        stats.setdefault("missed", []).append({"company": result["company"], **missed})

    _note_lists(conn, key, result)
    _note_left_out(conn, key, result)
    # Kept with the board for the Sources tab, and added up over the boards this check read for its own summary.
    out, in_all = _left_out_of(conn, key, result["seen"], ts), stats.setdefault("left_out", {})
    for reason, count in out.items():
        in_all[reason] = in_all.get(reason, 0) + count
    conn.execute("UPDATE source_status SET tracked_since = COALESCE(tracked_since, ?), left_out = ?, missed = ? WHERE source_key = ?",
                 (ts, json.dumps(out, sort_keys=True), json.dumps(missed) if missed else None, key))
    # A list cut short with nothing in it says neither.
    if result["seen"] or result.get("live"):
        conn.execute("UPDATE source_status SET listed_at = ?, empty_since = NULL WHERE source_key = ?", (ts, key))
    elif result.get("nothing"):
        conn.execute("UPDATE source_status SET empty_since = COALESCE(empty_since, ?) WHERE source_key = ?", (ts, key))
    conn.commit()


def _wording(title: str, description: str, place: str, link: str, cfg: dict[str, Any]) -> tuple[str, str]:
    """Which of WORDING a posting's own words leave it out for, and the sentence that does, or two empties. A title that names no
    particular job is the reason with no sentence."""
    if reason := quality.rejection(title, description):
        return reason, quality.sentence(reason, description)
    places = deadline.your_places(cfg)
    if gate(description, place=place, places=places, link=link, title=title):
        return "expired", deadline.sentence(description, date.today(), place, places, link, title)
    return "", ""


def _worded_again(conn, key: str, result: dict[str, Any], cfg: dict[str, Any], ts: str) -> list[sources.Posting]:
    """Judge again each posting on a board that was left out for its wording, by today's rules and day: with the text the board
    sent now, or the one kept with it, so nothing is asked for. Returns the ones it's no longer left out for, to take in as
    new. The others keep what they say now."""
    listed, asked = {*result["seen"], *result.get("live", [])}, {posting.source_id for posting in result["postings"]}
    again = []
    for row in conn.execute(f"SELECT * FROM rejected WHERE source_key = ? AND reason {_WORDING} AND description IS NOT NULL", (key,)).fetchall():
        if row["source_id"] not in listed and row["reason"] == "scam":
            # Nothing is left out as a scam any more, so one its board has taken down since is of no use on Sources.
            conn.execute("DELETE FROM rejected WHERE source_key = ? AND source_id = ?", (key, row["source_id"]))
        if row["source_id"] not in listed or row["source_id"] in asked:
            continue
        sent = result.get("sent", {}).get(row["source_id"])
        posting = sent if sent and sent.description.strip() else _as_posting(row)
        reason, sentence = _wording(posting.title, posting.description, posting.location, posting.url, cfg)
        if not reason:
            again.append(posting)
        elif (reason, sentence, posting) != (row["reason"], row["sentence"], _as_posting(row)):
            _leave_worded(conn, posting, key, ts, reason, sentence)
    return again


def _as_posting(row) -> sources.Posting:
    """A posting left out for its wording, as its board had it."""
    return sources.Posting(row["source_key"], row["source_id"], row["company"] or "", row["title"] or "", row["location"] or "",
                           row["workplace"] or "", row["url"] or "", row["description"] or "", row["comp"] or "", row["posted_at"])


def _leave_worded(conn, posting, key: str, ts: str, reason: str, sentence: str = "", first: str = "") -> None:
    """Record a posting the filters leave out for `reason`. One left out for its wording keeps its text and the `sentence`, as it
    can be judged again and kept. The day it was `first` met stays through every time it's judged again."""
    words_too = (posting.description, posting.url, posting.comp, posting.posted_at, sentence) if reason in WORDING else (None,) * 5
    conn.execute(
        "INSERT INTO rejected (source_key, source_id, reason, ts, company, title, location, workplace, description, url, comp, "
        "posted_at, sentence, first_seen) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (source_key, source_id) DO UPDATE "
        "SET reason = excluded.reason, ts = excluded.ts, company = excluded.company, title = excluded.title, location = excluded.location, "
        "workplace = excluded.workplace, description = excluded.description, url = excluded.url, comp = excluded.comp, "
        "posted_at = excluded.posted_at, sentence = excluded.sentence, first_seen = COALESCE(first_seen, rejected.ts)",
        (key, posting.source_id, reason, ts, posting.company, posting.title, posting.location, posting.workplace, *words_too, first or ts))


def left_out_for_wording(conn, cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """The postings left out for what they say, newest first, each with the sentence that did it, for Sources to list with Keep
    it (#775): the ones that never became a job, and the prospects a later rule left out, whose number is `job`. A posting
    from before its text was kept isn't among them until it's been read again."""
    since, found = _days_ago(WORDING_DAYS), []
    for row in conn.execute("SELECT source_key, source_id, company, title, url, reason, sentence, COALESCE(first_seen, ts) AS first FROM rejected "
                            f"WHERE reason {_WORDING} AND description IS NOT NULL AND COALESCE(listed, ts) >= ?", (since,)):
        found.append({**dict(row), "job": None})
    for row in conn.execute(f"SELECT * FROM jobs WHERE left_out {_WORDING} AND posting_closed_at IS NULL AND last_seen >= ?", (since,)):
        said = (deadline.sentence(row["description"] or "", date.today(), row["location"] or "", deadline.your_places(cfg), row["url"] or "", row["title"])
                if row["left_out"] == "expired" else quality.sentence(row["left_out"], row["description"] or ""))
        found.append({**{name: row[name] for name in ("source_key", "source_id", "company", "title", "url")}, "reason": row["left_out"],
                      "sentence": said, "first": row["first_seen"], "job": row["id"]})
    for entry in found:
        entry["said"] = words.READS_AS[entry["reason"]]
    return sorted(found, key=lambda entry: (entry["first"], entry["title"]), reverse=True)


def keep_anyway(conn, cfg: dict[str, Any], key: str, source_id: str) -> dict[str, Any]:
    """Keep it: make a posting left out for what it says a prospect, scored as any other, that no rule for its wording leaves
    out or passes on again (`jobs.kept_anyway`). A scam's marks stay on it. Answers the job's number, and `already` when
    it turned out to be one you have, which stays as it is. Undo leaves it out again, still listed on Sources."""
    row = conn.execute(f"SELECT * FROM rejected WHERE source_key = ? AND source_id = ? AND reason {_WORDING} AND description IS NOT NULL",
                       (key, source_id)).fetchone()
    job_id = _job_id_for_listing(conn, key, source_id)
    if job_id is None:
        if row is None:
            raise ValueError("That posting isn't among the ones left out any more. The next board check may bring it back.")
        job_id = _job_left_out(conn, row, cfg)
    conn.execute("DELETE FROM rejected WHERE source_key = ? AND source_id = ?", (key, source_id))
    job = get_job(conn, job_id)
    if job["left_out"] not in WORDING:
        return {"id": job_id, "already": True}
    before, ts = tracking.before_change(conn, job_id), now()
    conn.execute("UPDATE jobs SET kept_anyway = left_out, left_out = NULL, status = 'new', status_changed_at = ?, closed_out_at = NULL WHERE id = ?",
                 (ts, job_id))
    log_event(conn, job_id, store.KEPT_ANYWAY, f"Its posting reads as {words.READS_AS[job['left_out']]}, and you kept it anyway")
    tracking.keep_undo(conn, job_id, before)
    score_returned(conn, job_id, cfg)
    return {"id": job_id, "already": False}


def _job_left_out(conn, row, cfg: dict[str, Any]) -> int:
    """The job of a posting left out for its wording: one you have already, by _ingest's rules for it, or a new one, left out as
    a rescore leaves a prospect out."""
    posting, ts, key, since = _as_posting(row), now(), row["source_key"], row["first_seen"] or row["ts"]
    if _attach_to_existing(conn, posting, ts, key, cfg, passes=True):
        return cast(int, _job_id_for_listing(conn, key, posting.source_id))
    fingerprint = dedupe_key(posting.title, posting.description)
    twin = _exact_twin(conn, posting, fingerprint, key) or _requisition_twin(conn, key, posting)
    if twin:
        record_listing(conn, twin["id"], key, posting.source_id, posting.location, posting.posted_at, ts, posting.url, posting.workplace)
        _note_spelling(conn, twin, posting)
        return twin["id"]
    judged = {"title": posting.title, "location": posting.location, "workplace": posting.workplace, "description": posting.description,
              "company": posting.company, "url": posting.url}
    job_id = _new_job(conn, posting, key, fingerprint, _in_full(judged, cfg, ""), since, row["listed"] or row["ts"])
    _leave_out(conn, get_job(conn, job_id), row["reason"])
    return job_id


def _kept_twin(conn, posting, key: str) -> bool:
    """Whether a posting is another listing of one you kept in spite of what it says, so its wording says nothing new."""
    return any(norm_title(row["title"]) == norm_title(posting.title) and _same_text(posting.description, _text(row))
               and _one_employer(conn, row, posting, key)
               for row in conn.execute("SELECT * FROM jobs WHERE kept_anyway IS NOT NULL").fetchall())


def _read_workplaces_again(conn, key: str, links: dict[str, tuple[str, str]], cfg: dict[str, Any], put_off: bool) -> None:
    """Give each listing a board has now the workplace it says, once for a board, since older rules read "Remote; not hybrid"
    as hybrid and a listing already known isn't read again (#763). A job you haven't sent has its listing's, and a prospect
    is judged with it, unless this check has `put_off` scoring them: then the rescore that waits does it. One you added
    keeps the workplace you gave it."""
    stored = {row["source_id"]: row["workplace"] or "" for row in conn.execute("SELECT source_id, workplace FROM listings WHERE source_key = ?", (key,))}
    for source_id, (_, said) in links.items():
        kind = scoring.workplace_kind(said)
        if source_id not in stored or not kind or kind == scoring.workplace_kind(stored[source_id]):
            continue
        conn.execute("UPDATE listings SET workplace = ? WHERE source_key = ? AND source_id = ?", (kind, key, source_id))
        job = conn.execute(f"SELECT * FROM jobs WHERE source_key = ? AND source_id = ? AND applied_at IS NULL "
                           f"AND status IN ({','.join('?' * len(NOT_SENT))}, 'passed')", (key, source_id, *NOT_SENT)).fetchone()
        if not job or _yours(conn, job):
            continue
        conn.execute("UPDATE jobs SET workplace = ? WHERE id = ?", (kind, job["id"]))
        there = get_job(conn, job["id"])
        if job["status"] == "new" or job["left_out"]:
            if not put_off:
                _apply(conn, there, *_judgement(conn, there, cfg))
        elif job["status"] != "passed":
            conn.execute("UPDATE jobs SET location_kind = ? WHERE id = ?", (judge(conn, there, cfg)[0].location_kind or scoring.ELSEWHERE, job["id"]))


def _left_out_of(conn, key: str, seen, ts: str) -> dict[str, int]:
    """Of the postings a board lists now, how many the filters have left out, by reason. A check counts under
    "rejected" only the postings it meets for the first time, and passes over one it left out before without reading
    it again. So that count says little after the first check, and this is how the dashboard knows that 230 of a
    board's 240 postings are left out for their titles."""
    listed = {str(source_id) for source_id in seen}
    counts: dict[str, int] = {}
    # A prospect they stopped taking is left out as much as a posting they never took.
    for row in conn.execute("SELECT source_id, reason FROM rejected WHERE source_key = ? UNION ALL "
                            "SELECT source_id, left_out FROM jobs WHERE source_key = ? AND left_out IS NOT NULL", (key, key)):
        if str(row["source_id"]) in listed:
            reason = row["reason"] or "other"
            counts[reason] = counts.get(reason, 0) + 1
    # When each was last listed, so Profile's sample of what's left out goes by what the boards still list.
    conn.executemany("UPDATE rejected SET listed = ? WHERE source_key = ? AND source_id = ?",
                     [(ts, key, source_id) for source_id in listed])
    return counts


# How many of what the filters left out a Profile preview shows, and how far back it looks: a posting no board has
# listed for this long has most likely been taken down.
LEFT_OUT_SHOWN = 8
LEFT_OUT_DAYS = 30


def _gate_cfg(cfg: dict[str, Any]) -> dict[str, Any]:
    """A config with the [scoring] lists the title filter reads, empty where search.toml has none."""
    scoring = cfg.get("scoring")
    return {**cfg, "scoring": {"level_top": [], "level_mid": [], "exclude_titles": [], **(scoring if isinstance(scoring, dict) else {})}}


def left_out_sample(conn, reason: str, cfg: dict[str, Any], before: dict[str, Any] | None = None,
                    limit: int = LEFT_OUT_SHOWN) -> dict[str, Any]:
    """Postings the boards listed that the filters left out for `reason` ("title" or "location"), newest first, and
    which of them `cfg` would let past the title and place filters, as a board check judges them before it reads a
    whole posting. With `before`, the settings as they are, one those would let past too isn't counted: it was left
    out for what only the whole posting says, such as its industry. Only rows that kept their title count: a check
    before this was built kept none.

    It says what a change would bring back. It doesn't bring them back: the next pan after the change is saved does
    that (_let_in_again)."""
    after, was = _gate_cfg(cfg), _gate_cfg(before) if before is not None else None
    since = (datetime.now(UTC) - timedelta(days=LEFT_OUT_DAYS)).isoformat(timespec="seconds")
    rows = conn.execute("SELECT company, title, location, workplace, COALESCE(listed, ts) AS at FROM rejected "
                        "WHERE reason = ? AND title IS NOT NULL AND at >= ? UNION ALL "
                        "SELECT company, title, location, workplace, last_seen FROM jobs WHERE left_out = ? AND last_seen >= ? "
                        "ORDER BY at DESC, title", (reason, since, reason, since)).fetchall()
    found: dict[str, Any] = {"total": len(rows), "sample": [], "let_in": [], "let_in_count": 0}
    near_after: dict[tuple[str, str], bool] = {}
    near_before = near_after if was is not None and was.get("location") == after.get("location") else {}  # Roles you want moves no place.
    for company, title, location, workplace, _ in rows:
        named = {"company": company or "", "title": title or "", "location": location or ""}
        if len(found["sample"]) < limit:
            found["sample"].append(named)
        args = (title or "", location or "")
        before_it = (False, False) if was is None else _chances(*args, was, workplace or "", company or "", near_before)
        if any(now_ and not then for now_, then in zip(_chances(*args, after, workplace or "", company or "", near_after), before_it, strict=True)):
            found["let_in_count"] += 1
            if len(found["let_in"]) < limit:
                found["let_in"].append(named)
    return found


def left_out_preview(reason: str, cfg: dict[str, Any], before: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """left_out_sample from the workspace's database, read without changing it, or None when there's none to read or
    the settings can't be judged with."""
    if not store.DB_PATH.is_file():
        return None
    try:
        with closing(sqlite3.connect(f"{store.DB_PATH.resolve().as_uri()}?mode=ro", uri=True)) as conn:
            return left_out_sample(conn, reason, cfg, before)
    except (sqlite3.Error, re.error, TypeError, ValueError, AttributeError, KeyError):
        return None


def left_out(row) -> dict[str, int]:
    """A board's count of postings left out, by reason, from its row of source_status. Empty until a check has counted
    them, as for a board last read by a version that didn't."""
    try:
        found = json.loads(row["left_out"] or "{}")
    except (ValueError, TypeError, KeyError, IndexError):
        return {}
    if not isinstance(found, dict):
        return {}
    return {str(reason): count for reason, count in found.items() if isinstance(count, int) and count > 0}


def _job_id_for_listing(conn, key: str, source_id: str) -> int | None:
    row = conn.execute("SELECT job_id FROM listings WHERE source_key = ? AND source_id = ?", (key, source_id)).fetchone()
    if row:
        return row["job_id"]
    row = conn.execute("SELECT id FROM jobs WHERE source_key = ? AND source_id = ?", (key, source_id)).fetchone()
    return row["id"] if row else None


def _count_repost(conn, job_id: int, ts: str, detail: str, stats: dict[str, Any]) -> None:
    conn.execute("UPDATE jobs SET reposts = reposts + 1, last_reposted_at = ? WHERE id = ?", (ts, job_id))
    log_event(conn, job_id, "reposted", detail)
    stats["reposted"] += 1


def _status_before_closing(conn, job_id: int) -> str | None:
    """Where a closed job stood before the sweep closed it, or None if you closed it yourself. The sweep logs no status
    when it closes a job, so the last status logged is where the job stood, and a prospect may have none. Closing one
    because its posting is gone isn't a decision about the job, so it stood where it did before that."""
    last = next(iter(tracking.decisions(conn, job_id)), None)
    if last == "closed":
        return None
    return last if last in CLOSED_BY_SWEEP else "new"


def _reopen_if_closed(conn, job, ts: str) -> None:
    """A job the sweep closed because its posting vanished goes back to where it was: a prospect, or one being tailored.
    Your own decisions are left alone."""
    if job["status"] == "closed":
        status = _status_before_closing(conn, job["id"])
        if status is None:
            return
        if status == "ready" and (json.loads(job["check_result"] or "null") or {}).get("ok") is False:
            status = "needs_fix"  # Checked again while it was closed, and blocked. Ready means the draft passes.
        conn.execute(
            "UPDATE jobs SET status = ?, status_changed_at = ?, closed_out_at = NULL WHERE id = ?", (status, ts, job["id"])
        )
        # A job back to being tailored gets a line of its own, since logging needs_fix again would count as a failed check.
        log_event(conn, job["id"], "new" if status == "new" else "posting_up", BACK_UP)
    elif job["status"] == "ghosted" and not job["joined_to"] and ghosted_by_board_check(conn, job["id"]):
        # Only the sweep's own call is undone. A job you marked ghosted yourself stays that way.
        set_status(conn, job["id"], "applied", AUTO_WAITING)


def _mark_seen(conn, key: str, source_id: str, ts: str, cfg: dict[str, Any], stats: dict[str, Any]) -> None:
    job_id = _job_id_for_listing(conn, key, source_id)
    if job_id is None:
        return
    was = conn.execute("SELECT closed_at, gone_by FROM listings WHERE source_key = ? AND source_id = ?", (key, source_id)).fetchone()
    if was and was["gone_by"] in GONE_BY:
        # Its page is gone though the board lists it. Only one the board dropped for a while and lists again is news.
        conn.execute("UPDATE listings SET last_seen = ? WHERE source_key = ? AND source_id = ?", (ts, key, source_id))
        return
    conn.execute("UPDATE listings SET last_seen = ?, closed_at = NULL WHERE source_key = ? AND source_id = ?", (ts, key, source_id))
    job = get_job(conn, job_id)
    # A job can also be down for another of its listings, while this one never was.
    other_down = was and not was["closed_at"] and conn.execute("SELECT 1 FROM listings WHERE job_id = ? AND closed_at IS NOT NULL", (job_id,)).fetchone()
    came_back = job["posting_closed_at"] and not other_down
    if came_back and quiet_days_since(job["posting_closed_at"]) >= cfg["freshness"]["came_back_after_days"]:
        _count_repost(conn, job_id, ts, "The same listing came back after being taken down", stats)
    _up_again(conn, job, ts)


def _up_again(conn, job, ts: str) -> None:
    """A job one of whose listings is up."""
    if job["posting_closed_at"] or job["status"] == "closed":  # Undo of a Reopen can close one with nothing marked down.
        _reopen_if_closed(conn, job, ts)
    conn.execute("UPDATE jobs SET last_seen = ?, posting_closed_at = NULL WHERE id = ?", (ts, job["id"]))


def _note_redates(conn, result: dict[str, Any], cfg: dict[str, Any], ts: str, stats: dict[str, Any]) -> None:
    """A listing whose posted date jumps forward is being made to look new. One change can reach a job through several
    listings, some on another board, as with a Workday company's two sites, each read on its own. So it counts only where
    the date is past the job's own too."""
    key = result["source_key"]
    tolerance = cfg["freshness"]["redate_tolerance_days"]
    counted = set()
    for source_id, posted in result["dates"].items():
        listing = conn.execute("SELECT * FROM listings WHERE source_key = ? AND source_id = ?", (key, source_id)).fetchone()
        shown = scoring.parse_date(posted)
        if not listing or not shown:
            continue
        stored = scoring.parse_date(listing["posted_at"])
        if stored and (shown - stored).days <= tolerance:
            continue
        conn.execute("UPDATE listings SET posted_at = ? WHERE source_key = ? AND source_id = ?", (posted, key, source_id))
        if not stored:
            # A date that turns up later isn't a re-date, but it does give a job that had none an age.
            conn.execute("UPDATE jobs SET posted_at = COALESCE(posted_at, ?), first_posted_at = COALESCE(first_posted_at, ?) WHERE id = ?",
                         (posted, posted, listing["job_id"]))
            continue
        job_id = listing["job_id"]
        had = scoring.parse_date(store.get_job(conn, job_id)["posted_at"])
        if job_id not in counted and not (had and (shown - had).days <= tolerance):
            counted.add(job_id)
            conn.execute("UPDATE jobs SET posted_at = ?, redates = redates + 1 WHERE id = ?", (posted, job_id))
            log_event(conn, job_id, "redated", f"The board moved its posted date from {stored} to {shown}")
            stats["redated"] += 1


def _fill_in(conn, row, cfg: dict[str, Any]) -> None:
    """Applications added before the sweep saw them have no score, track or fingerprint, so work those out from their text."""
    if not row["description"]:
        return
    if not row["dedupe_key"] and row["source_key"] != "manual":
        conn.execute("UPDATE jobs SET dedupe_key = ? WHERE id = ?",
                     (dedupe_key(row["title"], row["description"]), row["id"]))
    if row["score"]:
        return
    verdict = scoring.evaluate(row["title"], row["location"], row["workplace"], row["description"],
                               {**cfg, "run": {**cfg["run"], "min_score": 0}}, row["company"], link=row["url"] or "")
    if verdict.keep:
        conn.execute(
            "UPDATE jobs SET score = ?, score_reasons = ?, track = ?, flags = ?, location_kind = ? WHERE id = ?",
            (verdict.score, json.dumps(verdict.reasons), verdict.track, json.dumps(verdict.flags), verdict.location_kind, row["id"]),
        )


def _fill_in_existing(conn, cfg: dict[str, Any]) -> None:
    for row in conn.execute("SELECT * FROM jobs WHERE score = 0 OR dedupe_key IS NULL").fetchall():
        _fill_in(conn, row, cfg)


def norm_title(title: str) -> str:
    words = re.sub(r"\W+", " ", title).strip().lower().split()
    return " ".join(TITLE_WORDS.get(word, word) for word in words)


def requisition(source_key: str, source_id: str) -> str:
    """The requisition id in a Workday link, or nothing. Other boards keep it out of the link."""
    if not source_key.startswith("workday:"):
        return ""
    match = WORKDAY_REQUISITION.search(source_id or "")
    # A bare "_2" is a page counter, not an id.
    return match.group(1).upper() if match and len(re.sub(r"\D", "", match.group(1))) >= 4 else ""


def _requisition_twin(conn, key: str, posting):
    """A job already tracked under the same Workday requisition. A repost often comes back with its text or title
    rewritten, but the requisition id stays, so this catches what the text comparison can't."""
    wanted = requisition(key, posting.source_id)
    if not wanted:
        return None
    words, board = set(norm_title(posting.title).split()), f"workday:{sources.workday_tenant(key.partition(':')[2])}"
    # On any of the tenant's sites, since they share its requisitions. LIKE takes either case, as Workday does.
    for row in conn.execute(
        "SELECT jobs.*, listings.source_key AS listed_on, listings.source_id AS listed_id FROM listings JOIN jobs ON jobs.id = listings.job_id "
        "WHERE listings.source_key LIKE ? OR listings.source_key LIKE ?", (board, f"{board}/%"),
    ).fetchall():
        if (row["listed_on"], row["listed_id"]) == (key, posting.source_id) or requisition(key, row["listed_id"]) != wanted:
            continue
        others = set(norm_title(row["title"]).split())
        if words and others and len(words & others) / len(words | others) >= SAME_REQUISITION_TITLE_OVERLAP:
            return get_job(conn, row["id"])
    return None


# Jobs you added yourself, never linked to a board, that are over: rejected, passed, withdrawn and so on. A board's
# posting with the same title is then a new opening, so it becomes a job of its own. Linked to the old one, or counted
# as its repost, it would take the old status and never reach the queue. A board's own jobs still keep their status
# across reposts, so a posting you passed on stays passed when it comes back.
# One a board check closed because its page was gone isn't over: a board that lists it is where it's up.
_ADDED = "source_key IN ('seed', 'manual')"
_PAGE_GONE = ("(status = 'closed' AND applied_at IS NULL AND EXISTS (SELECT 1 FROM listings WHERE job_id = jobs.id AND gone_by IN "
              f"('{store.BY_YOU}', '{store.BY_LINK}')))")
_IN_PLAY = "(status IN (" + ",".join(f"'{status}'" for status in ACTIVE) + f") OR {_PAGE_GONE})"
_ADDED_AND_OVER = f"{_ADDED} AND NOT {_IN_PLAY}"


def _spellings(conn, rows: str, company: str) -> tuple[str, list[str]]:
    """The part of a query that finds one employer however `rows`, a table and any condition, spell its name, with its
    values. The names are compared here, each once, since a check asks this for every posting."""
    wanted = employer_key(company)
    found = [name for (name,) in conn.execute(f"SELECT DISTINCT company FROM {rows}") if employer_key(name) == wanted]
    return f"company IN ({','.join('?' * len(found))})", found


def _listed_as(conn, company: str, title: str) -> set[tuple[str, str]]:
    """Every listing with this company, however its name is spelled, and title that's up as far as anyone knows: one a
    job has, and one the filters left out."""
    ours, names = _spellings(conn, "jobs", company)
    theirs, others = _spellings(conn, "rejected", company)
    rows = [*conn.execute("SELECT listings.source_key, listings.source_id, jobs.title FROM listings JOIN jobs ON jobs.id = listings.job_id "
                          f"WHERE jobs.{ours} AND listings.closed_at IS NULL", names),
            *conn.execute(f"SELECT source_key, source_id, title FROM rejected WHERE {theirs} AND title IS NOT NULL AND COALESCE(listed, ts) >= ?",
                          (*others, _days_ago(LEFT_OUT_DAYS)))]
    return {(row["source_key"], row["source_id"]) for row in rows if norm_title(row["title"]) == norm_title(title)}


def _attach_by_link(conn, found: list[sources.Posting], ts: str, key: str, cfg: dict[str, Any]) -> None:
    """Link each job you added to the board's posting at its own link: that's the same posting, whatever you called it and
    whatever has come of it since. Its status stays, so one you passed on doesn't come back as new. A link says so by itself only
    where it's that posting's alone (_its_own_link). One to a page of all the board's openings brings each opening
    that comes up there, so it takes only the title that's the same."""
    from . import postings  # Here, since postings adds a job through this module.

    added: dict[str, list[Any]] = {}
    for row in conn.execute(f"SELECT *, {_IN_PLAY} AS in_play FROM jobs WHERE {_ADDED} AND url != '' ORDER BY in_play DESC, id").fetchall():
        added.setdefault(postings.same_posting(row["url"]), []).append(row)
    added.pop("", None)
    if not added:
        return
    at: dict[str, list[sources.Posting]] = {}
    for posting in found:
        if (link := postings.same_posting(posting.url or "")) in added and _job_id_for_listing(conn, key, posting.source_id) is None:
            at.setdefault(link, []).append(posting)
    for link, ones in at.items():
        rows = added[link]
        for posting in ones:
            row = next((row for row in rows if norm_title(row["title"]) == norm_title(posting.title)),
                       rows[0] if len(ones) == 1 and rows and _its_own_link(posting) else None)
            if row:
                rows.remove(row)
                _link(conn, row, posting, ts, key, cfg)


def _holds_id(link: str, source_id: str) -> bool:
    """Whether a link has a posting's id in it, as a board's link to one posting does."""
    start = "" if source_id.startswith("/") else r"(?<![\w-])"  # A Workday one's id is the end of its link's path.
    return bool(source_id) and re.search(rf"{start}{re.escape(source_id)}(?![\w-])", link) is not None


def _its_own_link(posting: sources.Posting) -> bool:
    """Whether a posting's link is to it alone, not to a page of all its board's openings: it has the posting's id in it, or its
    title, as Recruitee's and Teamtailor's do."""
    page = norm_title(unquote(urlparse(posting.url).path).rpartition("/")[2].replace("_", " "))
    return _holds_id(posting.url, posting.source_id) or f" {norm_title(posting.title) or '?'} " in f" {page} "


def _attach_to_existing(conn, posting, ts, key, cfg, passes: bool = False, how: str = "", fresh: dict[tuple[str, str], Any] | None = None) -> bool:
    """If you already added this job by hand and it's still in play, link it up rather than listing it twice.

    The same title in another city is another opening, so where both name a town, the posting is linked only to a job
    in the same one, whatever the filters make of it, since you chose that job. Where either names none, as for a job
    added without its place or a remote listing, it's linked once it has passed the filters (`passes`). `how` links by
    one thing alone, whatever the filters make of it: "town"; or "alone", for a job with no place,
    nor a link to another posting on that site, whose company lists that title once, among the board's `fresh` postings and all that Pyrite has met.
    One whose link is the posting's has been linked already (_attach_by_link).

    Where you spelled the company's name another way than the board, the two texts have to agree too (#769)."""
    from . import postings  # Here, since postings adds a job through this module.

    company, names = _spellings(conn, f"jobs WHERE {_ADDED}", posting.company)
    for row in conn.execute(f"SELECT * FROM jobs WHERE {company} AND {_ADDED} AND {_IN_PLAY}", names).fetchall():
        if norm_title(row["title"]) != norm_title(posting.title):
            continue
        if row["company"] != posting.company and not _same_text(posting.description, _text(row)):
            continue
        # One closed for a dead page may be another opening's title by now, so its text has to agree, or it has to be recent.
        if row["status"] == "closed" and not (_same_text(posting.description, _text(row)) if posting.description.strip() and _text(row).strip()
                                              else (row["closed_out_at"] or "") >= _days_ago(LINK_ASKED_AGAIN_DAYS)):
            continue
        if how == "alone":
            role = (posting.company, norm_title(posting.title))
            others = _listed_as(conn, *role) | {listing for listing, named in (fresh or {}).items() if named == role}
            fits = (not (row["location"] or "").strip() and not others - {(key, posting.source_id)}
                    and not postings.another_posting(row["url"] or "", posting.url))
        else:
            placed = bool(nearby.towns(row["location"] or "")) and bool(nearby.towns(posting.location))
            fits = nearby.same_town(row["location"], posting.location) if placed else passes
        if not fits:
            continue
        _link(conn, row, posting, ts, key, cfg)
        return True
    return False


def meet_again(conn, company: str, title: str, location: str, url: str = "") -> None:
    """Forget the postings your filters left out that are this one, which you've just added: the same company, however
    its name is spelled, at its link, or with its title and its town. With no place, the only one the company lists. The next
    board check then meets its listing as a new one, and _attach_to_existing links the two, so Pyrite sees it come down
    (#771). The same title in another town is another opening, and stays left out."""
    alone = not location.strip() and len(_listed_as(conn, company, title)) == 1
    # A posting left out kept no link of its own, but a board's links hold the posting's id.
    spelled, names = _spellings(conn, "rejected", company)
    same = [(row["source_key"], row["source_id"]) for row in conn.execute(
        f"SELECT source_key, source_id, title, location FROM rejected WHERE {spelled} AND title IS NOT NULL", names).fetchall()
        if _holds_id(url, row["source_id"])
        or (norm_title(row["title"]) == norm_title(title) and (alone or nearby.same_town(location, row["location"] or "")))]
    conn.executemany("DELETE FROM rejected WHERE source_key = ? AND source_id = ?", same)


def _link(conn, row, posting, ts: str, key: str, cfg: dict[str, Any]) -> None:
    """Link a job you added to a board's listing of it, keeping what you wrote and filling in what you left out.

    The board's text is what tells its other listings of the same posting, so the job's fingerprint becomes the
    board's. Where you wrote your own, the board's text is kept beside it (`board_text`), so another listing of the
    same posting joins the job, in this pan or a later one, and a repost of it is followed. Only matching reads it."""
    posted = row["posted_at"] or posting.posted_at
    conn.execute(
        """UPDATE jobs SET source_key = ?, source_id = ?, last_seen = ?, url = ?, description = ?, comp = ?,
               location = ?, posted_at = ?, first_posted_at = ? WHERE id = ?""",
        (key, posting.source_id, ts, row["url"] or posting.url, row["description"] or posting.description,
         row["comp"] or posting.comp, row["location"] or posting.location, posted, row["first_posted_at"] or posted, row["id"]),
    )
    record_listing(conn, row["id"], key, posting.source_id, posting.location, posting.posted_at, ts, posting.url, posting.workplace)
    log_event(conn, row["id"], "linked", "Matched to the live posting, so the sweep now watches whether it stays up")
    _note_spelling(conn, row, posting)
    if posting.description.strip():
        fingerprint = dedupe_key(posting.title, posting.description)
        board_text = None if not row["description"] or _same_text(posting.description, row["description"]) else posting.description
        conn.execute("UPDATE jobs SET dedupe_key = ?, board_text = ? WHERE id = ?", (fingerprint, board_text, row["id"]))
    if row["status"] == "closed":
        # Its own link is dead, or it wouldn't have been closed, so the board's is the one to open.
        conn.execute("UPDATE jobs SET url = COALESCE(NULLIF(?, ''), url) WHERE id = ?", (posting.url, row["id"]))
        _up_again(conn, get_job(conn, row["id"]), ts)
    _fill_in(conn, get_job(conn, row["id"]), cfg)


def _note_spelling(conn, job, posting) -> None:
    """Say once on a job's timeline that a listing of it gives its employer's name another way."""
    detail = f"This job is at {job['company']} here, and a board lists it under {posting.company}"
    if posting.company != job["company"] and not conn.execute(
            "SELECT 1 FROM events WHERE job_id = ? AND kind = ? AND detail = ?", (job["id"], OTHER_SPELLING, detail)).fetchone():
        log_event(conn, job["id"], OTHER_SPELLING, detail)


def _text(row) -> str:
    """The text that tells a job's listings: the board's, kept apart where the description is one you wrote."""
    return row["board_text"] or row["description"] or ""


def _same_text(one: str, other: str) -> bool:
    """Whether two descriptions share nearly all their vocabulary. With one of them empty nothing says they're the same: a
    wrong join is silent, and nothing undoes it (#750)."""
    words, others = set(re.findall(r"\w+", one.lower())), set(re.findall(r"\w+", other.lower()))
    if not words or not others:
        return False
    return len(words & others) / len(words | others) >= NEAR_TWIN_OVERLAP


def _one_employer(conn, job, posting, key: str) -> bool:
    """Whether a job and a posting on the board `key` are one employer's: by its name, however each spells it, or by the
    board, which knows its own jobs after the company's name is changed. The name alone joins no two postings (#769)."""
    return (employer_key(job["company"]) == employer_key(posting.company) or job["source_key"] == key
            or conn.execute("SELECT 1 FROM listings WHERE job_id = ? AND source_key = ?", (job["id"], key)).fetchone() is not None)


def _exact_twin(conn, posting, fingerprint: str, key: str):
    """One employer's job with the same title and opening text. The fingerprint reads only the first 600 characters, which many
    employers fill with the same paragraph about themselves, so the rest of the text has to agree too."""
    for row in conn.execute(f"SELECT * FROM jobs WHERE dedupe_key = ? AND NOT ({_ADDED_AND_OVER})", (fingerprint,)).fetchall():
        if _same_text(posting.description, _text(row)) and _one_employer(conn, row, posting, key):
            return row
    return None


def _near_twin(conn, posting, key: str, started: str, pan: dict[str, Any] | None = None) -> tuple[Any, bool]:
    """Reposts often come back lightly edited. A job that's still listed doesn't count, since two live ones may be two
    openings: one this pan has seen, or one on a board that couldn't be read. Returns the job, or None, and whether
    that waits on a board this pan hasn't read yet, which only the end of the pan can tell (see _still_listed)."""
    if not posting.description.strip():
        return None, False
    # One employer's, as _one_employer tells it: by its name, however it's spelled, or by the board `key`.
    company, names = _spellings(conn, "jobs", posting.company)
    for row in conn.execute(
        f"SELECT * FROM jobs WHERE ({company} OR source_key = ? OR id IN (SELECT job_id FROM listings WHERE source_key = ?)) "
        f"AND last_seen < ? AND COALESCE(NULLIF(board_text, ''), description) != '' AND NOT ({_ADDED_AND_OVER})",
        (*names, key, key, started),
    ).fetchall():
        if norm_title(row["title"]) == norm_title(posting.title) and _same_text(posting.description, _text(row)):
            listed = _still_listed(conn, row, started, pan)
            if listed is None or (listed is False and _deciding_later(pan)):
                return None, True
            if not listed:
                return row, False
    return None, False


def _deciding_later(pan: dict[str, Any] | None) -> bool:
    """Whether a repost is left until every board in the pan is read. All of them are, so that which job a listing is
    a repost of, and which listing it follows from then on, don't depend on which board finished first."""
    return pan is not None and not pan.get("final")


def _still_listed(conn, job, started: str, pan: dict[str, Any] | None = None) -> bool | None:
    """Whether a job's listing is up as far as anyone knows: this pan has seen it, or its posting isn't marked down and
    its board is one you watch that this pan couldn't read, or didn't read, as `pyrite discover lever` reads one. A job
    in this state that turns up under another listing, on its board or another, is listed twice, not reposted. A board
    taken off the watch list is never read again, so what it listed isn't up as far as anyone knows.

    None while its board's turn in this pan hasn't come: the boards are saved as they finish, in whatever order the
    network allows, so a listing that waits on one is decided once every board is read, and the same boards always
    tell the same story. `pan` says which boards those are; without it, as outside a pan, a board that hasn't been
    read since a pan last saw the job counts as still listing it."""
    if job["last_seen"] >= started:
        return True
    if job["posting_closed_at"]:
        return False
    if pan is None:
        board = conn.execute("SELECT last_ok FROM source_status WHERE source_key = ?", (job["source_key"],)).fetchone()
        return bool(board and board["last_ok"]) and board["last_ok"] <= job["last_seen"]
    if job["source_key"] in pan["pending"]:
        return None
    return job["source_key"] in pan["watched"] and job["source_key"] not in pan["read"]


def _add_listing(conn, job, posting, fingerprint: str, ts: str, key: str, started: str, baseline: bool, stats: dict[str, Any],
                 pan: dict[str, Any] | None = None) -> bool:
    """Another listing for a job already tracked: either the same job listed again while it's still up, in another
    place or the same one, or a repost. Returns False, having changed nothing, when that waits on a board this pan
    hasn't read yet, or that's a repost left until every board is read."""
    found_together = job["first_seen"] >= started
    listed = True if baseline or found_together else _still_listed(conn, job, started, pan)
    if listed is None or (not listed and _deciding_later(pan)):
        return False
    record_listing(conn, job["id"], key, posting.source_id, posting.location, posting.posted_at, ts, posting.url, posting.workplace)
    _note_spelling(conn, job, posting)
    if listed:
        if job["posting_closed_at"]:
            _up_again(conn, job, ts)  # As when an employer moves to another board, whose first look counts no reposts.
        else:
            conn.execute("UPDATE jobs SET last_seen = ? WHERE id = ?", (ts, job["id"]))
        return True

    # The job now follows its newest listing, so "posting down" reflects the one that's live.
    earliest = job["first_posted_at"] or job["posted_at"] or job["first_seen"]
    conn.execute(
        """UPDATE jobs SET source_key = ?, source_id = ?, dedupe_key = ?, url = COALESCE(NULLIF(?, ''), url),
               posted_at = COALESCE(?, posted_at), first_posted_at = ?, last_seen = ?, posting_closed_at = NULL,
               board_text = CASE WHEN board_text IS NULL THEN NULL ELSE ? END WHERE id = ?""",
        (key, posting.source_id, fingerprint, posting.url, posting.posted_at, earliest, ts, posting.description, job["id"]),
    )
    _count_repost(conn, job["id"], ts, f"Came back under a new listing, {posting.source_id}", stats)
    _reopen_if_closed(conn, job, ts)
    return True


def last_full_sweep(conn):
    """The latest sweep of every source. A retry of one board doesn't count as a fresh look."""
    for row in conn.execute("SELECT * FROM runs WHERE finished_at IS NOT NULL ORDER BY id DESC"):
        stats = json.loads(row["stats"])
        # Runs from before sweeps recorded `partial` are told apart by size, as they were then.
        partial = stats["partial"] if "partial" in stats else stats.get("sources", 0) <= 1
        if not partial:
            return {**dict(row), "stats": stats}
    return None


def acted_on(conn, job) -> bool:
    """Whether you've done anything with a prospect beyond opening it: a note, a next step, a pick, a folder, a verdict,
    or any status of your own, such as one put back by Undo pass, or adding it yourself before its board's listing was
    found. Only the sweep's and the inbox's own events don't count. A prospect you've acted on is never dropped by a
    rescore, so its history stays."""
    if job["notes"] or job["next_action"] or job["priority"] or job["app_folder"] or job["fit"] or _yours(conn, job):
        return True
    for event in conn.execute("SELECT kind, detail FROM events WHERE job_id = ?", (job["id"],)):
        if event["kind"] == "new" and event["detail"] == BACK_UP:
            continue
        if event["kind"] not in UNPROMPTED_EVENTS:
            return True
    return False


def _boards_text(conn, job) -> bool:
    """Whether the text a job has came from a board, not from you. Its board's key alone doesn't say so: a job you added has
    one once it's linked to a listing (_link), with the text you gave it, and so has a posting that came with no text once you
    paste one in. Such a text counts as the board's where it's word for word what a listing of the job says. In doubt, as with
    a job linked before that was kept, it's yours."""
    if tracking.added_by_you(job):
        return False
    if not _yours(conn, job) and not tracking.written_in(conn, job["id"], tracking.EDITABLE["description"]):
        return True
    text = job["description"] or ""
    says = {row[0] for row in conn.execute("SELECT listed_text FROM listings WHERE job_id = ?", (job["id"],))}
    return _print(text) in says | ({_print(job["board_text"])} if job["board_text"] else set())


def _scam(conn, job) -> tuple[tuple[str, ...], str]:
    """The scam tells in a job's posting, read as its board's only where its text is, and the sentence with the first."""
    text = job["description"] or ""
    watched = bool(quality.scam_signs(text)) and _boards_text(conn, job)
    signs = quality.scam_signs(text, watched=watched)
    return signs, quality.scam_sentence(text, watched) if signs else ""


def scam_signs(conn, job) -> list[str]:
    """The scam tells in a job's posting. Empty means none."""
    return list(_scam(conn, job)[0])


def marks(conn, row, job: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    """What the page and a run say of a job from its record and not its words alone: a scam's tells, and why one past its
    closing date is still here. `job` is the row with its signals, `row` as the database has it."""
    signs, sentence = _scam(conn, row)
    return {"scam_signs": list(signs), "scam_said": sentence, "scam_sure": quality.sure(signs),
            "kept_past": kept_past(conn, row, cfg) if job["deadline_expired"] and job["status"] in NOT_SENT else ""}


def judge(conn, row, cfg: dict[str, Any]) -> tuple[scoring.Verdict, str]:
    """A board's prospect scored again as `rescore` scores it, with why it would be dropped, or "" to keep it. The
    Profile tab's Roles you want previews a change to search.toml with this, so its preview is what a rescore does."""
    verdict = scoring.evaluate(row["title"], row["location"], row["workplace"], row["description"], cfg, row["company"],
                               link=row["url"] or "")
    if not verdict.keep:
        return verdict, verdict.reason
    if row["kept_anyway"]:
        return verdict, ""  # Keep it overruled what the posting says (#775).
    # Only one already left out for its date is held to it here: the sweep passes on any other instead (settle_expired).
    late = row["left_out"] == "expired" and gate(row["description"] or "", place=row["location"] or "", places=deadline.your_places(cfg),
                                                 link=row["url"] or "", title=row["title"])
    return verdict, quality.rejection(row["title"], row["description"] or "") or late or ""


def _unmeasured_place(reason: str, row, cfg: dict[str, Any]) -> bool:
    """Whether a prospect fails only for a town and state that can't be measured yet, since the Census list that
    measures miles from home is missing. A rescore leaves it as it was: judged by name alone, a town a few miles away
    would be dropped, for its place or for a title taken only near home. A place that names no town, such as "Remote -
    US", is judged as ever."""
    if reason not in ("location", "title") or not nearby.towns_and_states(row["location"] or "") or not nearby.waiting(cfg):
        return False
    job = {"company": row["company"], "description": row["description"] or ""}
    return (reason == "location" or scoring.match_track(row["title"], cfg, job, place=scoring.ANY) is not None
            or scoring.other_title(row["title"], cfg, row["description"] or ""))


# The jobs a rescore judges: a board's prospects, and the ones your filters left out, which come back once they pass.
_JUDGED = "source_key NOT IN ('seed', 'manual') AND (status = 'new' OR left_out IS NOT NULL)"


def _score(conn, job_id: int, verdict: scoring.Verdict) -> None:
    conn.execute("UPDATE jobs SET score = ?, score_reasons = ?, track = ?, flags = ?, location_kind = ? WHERE id = ?",
                 (verdict.score, json.dumps(verdict.reasons), verdict.track, json.dumps(verdict.flags), verdict.location_kind, job_id))


def _leave_out(conn, job, reason: str) -> None:
    """Pass over a prospect your filters no longer take, keeping the reason and everything about it (#815)."""
    if job["left_out"] == reason:
        return
    ts = now()
    conn.execute("UPDATE jobs SET left_out = ?, status = 'passed', status_changed_at = ?, closed_out_at = ? WHERE id = ?",
                 (reason, ts, ts, job["id"]))
    log_event(conn, job["id"], LEFT_OUT, words.LEFT_OUT.get(reason, reason))


def _let_in(conn, job, why: str = "") -> None:
    """Put one your filters left out back among the prospects, or under Closed if its posting came down meanwhile."""
    ts, down = now(), bool(job["posting_closed_at"])
    conn.execute("UPDATE jobs SET left_out = NULL, status = ?, status_changed_at = ?, closed_out_at = ? WHERE id = ?",
                 ("closed" if down else "new", ts, ts if down else None, job["id"]))
    log_event(conn, job["id"], LET_IN, why)


def _in_full(row, cfg: dict[str, Any], track: str) -> scoring.Verdict:
    """A job's score whatever your filters make of it, with `track` where no role type takes its title."""
    verdict = scoring.evaluate(row["title"], row["location"], row["workplace"], row["description"], cfg, row["company"],
                               added=True, link=row["url"] or "")
    verdict.track = verdict.track or track
    return verdict


def _judgement(conn, row, cfg: dict[str, Any]) -> tuple[scoring.Verdict, str, bool]:
    """What `judge` makes of a job, scored in full where it doesn't pass, for one that's kept even so, and whether its place
    can't be measured yet."""
    verdict, reason = judge(conn, row, cfg)
    return _in_full(row, cfg, row["track"] or "") if reason else verdict, reason, _unmeasured_place(reason, row, cfg)


def _apply(conn, row, verdict: scoring.Verdict, reason: str, unmeasured: bool) -> tuple[str, str]:
    """Give one of the _JUDGED jobs the score it was judged to have now, and leave it out or let it in. Returns what came
    of it, "kept", "back", "out", "held" or "dropped", and the reason where it doesn't pass."""
    if unmeasured:
        return "out" if row["left_out"] else "kept", reason
    if not reason:
        _score(conn, row["id"], verdict)
        if not row["left_out"]:
            return "kept", ""
        _let_in(conn, row)
        return "back", ""
    if not row["left_out"] and acted_on(conn, row):
        _score(conn, row["id"], verdict)
        return "held", reason
    _leave_out(conn, row, reason)
    return "out" if row["left_out"] else "dropped", reason


def score_returned(conn, job_id: int, cfg: dict[str, Any] | None = None, yours: bool = True) -> None:
    """Score a job that's a prospect again as a rescore would, since the settings may have changed while it was closed or
    passed, and a rescore judges only the prospects of its day (#809). One you brought back stays whatever your filters make
    of it. One its board did (`yours` False) is left out where they don't take it, as a rescore leaves one out. Settings that
    can't be read leave the score as it was, for the next rescore: putting a job back never waits on them."""
    job = get_job(conn, job_id)
    if job["status"] != "new" or job["source_key"] == "seed":
        return
    try:
        cfg = cfg or load_config()
        check_patterns(cfg)
    except (Exception, SystemExit):  # SystemExit is how a missing search.toml is said.
        return
    if job["source_key"] == "manual":
        _score(conn, job_id, _in_full(job, cfg, scoring.ADDED_TRACK))
        return
    verdict, reason, unmeasured = _judgement(conn, job, cfg)
    if not yours:
        _apply(conn, job, verdict, reason, unmeasured)
    elif not unmeasured:
        _score(conn, job_id, verdict)


def rescore(conn, cfg=None, lists: bool = True) -> dict[str, Any]:
    """Re-apply the current scoring and filters to prospects: jobs still new, found on a board. Nothing is ever deleted.

    Each one that passes gets its score and reasons again. One that no longer passes is left out, with the reason
    (_leave_out), unless you've acted on it: then it stays, with its new score, and is counted as held. `removed` names
    the ones left out now, and "dropped" counts them, the name each run's stats have always had for it. One left out
    before that passes again comes back, counted as `back`. `moved` counts the ones whose score changed, of those that
    stay. A posting you added is scored again too, and never left out. Jobs past new, and ones you imported, keep the
    score they were decided on. Ask through tasks.rescore, which copies the database first. Records that the prospects
    now have this code's scoring and these settings, so the next sweep doesn't do it again.

    Every prospect is judged before anything is written, so the database is held only while the results go in. `lists` is
    False from a board check, which has asked for the Census lists already (#822).
    """
    cfg = cfg or load_config()
    check_patterns(cfg)
    conn.commit()  # Never a download with a write open: everything else would wait for it.
    if lists:
        nearby.ensure_for(cfg)  # Best effort: without the list, places are judged by name alone, as they were before.
    count = {"kept": 0, "dropped": 0, "held": 0, "back": 0, "out": 0, "moved": 0}
    removed = []
    _fill_in_existing(conn, cfg)
    if get_meta(conn, LEFT_OUT_VERSION) is None:
        set_meta(conn, LEFT_OUT_VERSION, str(scoring_version(conn)))  # For the next pan, before this records the new one.
    conn.commit()
    at_best = _at_best(conn, cfg)

    def on_a_board(job) -> tuple[Any, tuple[scoring.Verdict, str, bool]]:
        row = at_best(job)
        return row, _judgement(conn, row, cfg)

    prospects, added = f"SELECT * FROM jobs WHERE {_JUDGED}", "SELECT * FROM jobs WHERE status = 'new' AND source_key = 'manual'"
    judged = {tuple(job): on_a_board(job) for job in conn.execute(prospects).fetchall()}
    scored = {tuple(job): _in_full(job, cfg, scoring.ADDED_TRACK) for job in conn.execute(added).fetchall()}
    # Read again now that nothing else can write: one you changed meanwhile, or that came in, is judged as it is.
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    for job in conn.execute(prospects).fetchall():
        row, judgement = judged.get(tuple(job)) or on_a_board(job)
        if _moves(job, row):
            _move(conn, job, row)
        came, reason = _apply(conn, row, *judgement)
        count[came] += 1
        count["moved"] += came in ("kept", "held") and get_job(conn, row["id"])["score"] != job["score"]
        if came == "dropped":
            removed.append(f"{row['company']}: {row['title']} ({reason.replace('_', ' ')})")
    for job in conn.execute(added).fetchall():
        verdict = scored.get(tuple(job)) or _in_full(job, cfg, scoring.ADDED_TRACK)
        _score(conn, job["id"], verdict)
        count["kept"] += 1
        count["moved"] += verdict.score != job["score"]
    set_meta(conn, SCORING_VERSION, str(scoring.VERSION))
    set_meta(conn, SCORING_SETTINGS, scoring.settings_key(cfg))
    conn.commit()
    return {**{came: count[came] for came in ("kept", "dropped", "held", "back", "moved")}, "removed": removed}


def rescore_due(conn, cfg: dict[str, Any]) -> dict[str, int]:
    """What `rescore` would do now, worked out without doing it: of the prospects it scores, how many would get another
    score, role type or place, or come back from being left out, how many would be left out ("dropped"), and how many
    you've acted on would be kept though they no longer pass. The Profile tab offers Rescore now from this once a save
    leaves prospects out of step. Changes nothing."""
    check_patterns(cfg)
    found = {"total": 0, "changed": 0, "dropped": 0, "held": 0}
    for row in map(_at_best(conn, cfg), conn.execute(f"SELECT * FROM jobs WHERE {_JUDGED}").fetchall()):
        verdict, reason = judge(conn, row, cfg)
        if row["left_out"]:
            back = not reason
            found["total"] += back
            found["changed"] += back
            continue
        found["total"] += 1
        if _unmeasured_place(reason, row, cfg):
            continue
        if reason:
            found["held" if acted_on(conn, row) else "dropped"] += 1
        elif (verdict.score, verdict.track, verdict.location_kind) != (row["score"], row["track"], row["location_kind"]):
            found["changed"] += 1
    for row in conn.execute("SELECT * FROM jobs WHERE status = 'new' AND source_key = 'manual'").fetchall():
        found["total"] += 1
        verdict = scoring.evaluate(row["title"], row["location"], row["workplace"], row["description"], cfg, row["company"],
                                   added=True, link=row["url"] or "")
        if (verdict.score, verdict.track or scoring.ADDED_TRACK, verdict.location_kind) != (row["score"], row["track"], row["location_kind"]):
            found["changed"] += 1
    return found


def rescore_if_outdated(conn, cfg: dict[str, Any]) -> dict[str, Any] | None:
    """Rescore when the prospects were scored otherwise than they would be now: by an older version of this code, or
    with search.toml settings that have changed since, as a save in Roles you want or Where you'll work changes them.
    For a board check, which has the Census lists. Returns what `rescore` did, the versions, and whether the settings had
    changed, None when the scores are current, or only why it was `put_off`, in words.

    A database from before the settings were recorded takes the ones in search.toml now as the ones it was scored with,
    so an update alone doesn't rescore it."""
    before = scoring_version(conn)
    key, had = scoring.settings_key(cfg), get_meta(conn, SCORING_SETTINGS)
    if had is None:
        set_meta(conn, SCORING_SETTINGS, key)
        had = key
    if before >= scoring.VERSION and had == key:
        return None
    # The database can't be made again, so a copy comes first, as for Rescore now. One that can't be made puts the rescore
    # off to the next pan rather than change every prospect without one, and says so, or the scores stay old for as long as
    # the copy fails with nobody told (#906).
    conn.commit()
    try:
        copy = copy_first(conn)
    except (OSError, ValueError, sqlite3.Error) as err:
        why = err.strerror if isinstance(err, OSError) and err.strerror else str(err)
        return {"put_off": "Your prospects keep their old scores for now: the database couldn't be copied before scoring them again "
                           f"({why.rstrip('.')}). The next board check tries again."}
    return {**rescore(conn, cfg, lists=False), "from": before, "to": scoring.VERSION, "settings": had != key, "backup": copy and copy["name"]}


def copy_first(conn, kind: str = "auto") -> dict[str, Any] | None:
    """Copy the workspace's database into data/backups before a rescore, and return the copy, one of Pyrite's own unless
    `kind` says it's one of yours (backup.make). Only the workspace's own data/pyrite.db is copied: a connection to any
    other database, as tests use, makes no copy."""
    row = conn.execute("PRAGMA database_list").fetchone()
    path = row[2] if row else ""
    if store.IS_EXAMPLE or not path or Path(path).resolve() != (store.ROOT / "data" / "pyrite.db").resolve():
        return None
    return backup.make(store.ROOT, kind)


def _ingest(conn, posting, cfg, stats, ts, key, started, baseline, pan: dict[str, Any] | None = None, first: str = ""):
    """Take in a posting this pan met: a job of its own, another listing of one, or left out, with why. `first` is the day it
    was first met, for one left out for its wording until now."""
    if _job_id_for_listing(conn, key, posting.source_id) is not None:
        return

    verdict = scoring.evaluate(posting.title, posting.location, posting.workplace, posting.description, cfg, posting.company,
                               link=posting.url)
    # A posting can pass every filter and still be no opening, as a talent pool is, or one too late to apply for.
    reason, sentence = (verdict.reason, "") if not verdict.keep else _wording(posting.title, posting.description, posting.location, posting.url, cfg)
    overruled = reason in WORDING and _kept_twin(conn, posting, key)
    if _attach_to_existing(conn, posting, ts, key, cfg, passes=not reason or overruled):
        return

    def leave_out() -> None:
        stats["rejected"][reason] = stats["rejected"].get(reason, 0) + 1
        _leave_worded(conn, posting, key, ts, reason, sentence, first)

    if reason and not overruled:
        leave_out()
        return

    fingerprint = dedupe_key(posting.title, posting.description)
    # One requisition is one job, on the first look at a board too, so its postings for other places don't list it twice.
    twin = _exact_twin(conn, posting, fingerprint, key) or _requisition_twin(conn, key, posting)
    undecided = False
    if not twin and not baseline:
        twin, undecided = _near_twin(conn, posting, key, started, pan)
    if twin and twin["left_out"]:
        # One your filters left out, listed again in a way they take: a prospect again, as this listing has it (#815).
        conn.execute("UPDATE jobs SET source_key = ?, source_id = ?, dedupe_key = ?, title = ?, location = ?, workplace = ?, url = ?, "
                     "description = ?, comp = ?, last_seen = ?, posting_closed_at = NULL, board_closes_on = NULL WHERE id = ?",
                     (key, posting.source_id, fingerprint, posting.title, posting.location, posting.workplace, posting.url,
                      posting.description, posting.comp, ts, twin["id"]))
        record_listing(conn, twin["id"], key, posting.source_id, posting.location, posting.posted_at, ts, posting.url, posting.workplace)
        _note_spelling(conn, twin, posting)
        _score(conn, twin["id"], verdict)
        _let_in(conn, get_job(conn, twin["id"]), f"Listed again: {posting.location or 'no place given'}")
        return
    if twin and twin["source_key"] in ("seed", "manual"):
        # A job you added that no board had listed yet, whose text this listing shares: its first sighting, not a repost.
        _link(conn, twin, posting, ts, key, cfg)
        return
    if twin and _add_listing(conn, twin, posting, fingerprint, ts, key, started, baseline, stats, pan):
        return
    if twin or undecided:
        # A repost, or one that may be, waiting on a board this pan hasn't read yet: taken in once every board is.
        cast(dict[str, Any], pan)["deferred"].append((posting, key, ts, baseline, first))
        return
    if reason:
        leave_out()  # Like one you kept, and not a listing of it: another opening, with words of its own to overrule.
        return

    job_id = _new_job(conn, posting, key, fingerprint, verdict, first or ts, ts)
    stats["new"] += 1
    stats["new_ids"].append(job_id)


def _new_job(conn, posting, key: str, fingerprint: str, verdict: scoring.Verdict, first_seen: str, last_seen: str) -> int:
    """Add a board's posting as a prospect, and return its number."""
    ts = now()
    cursor = conn.execute(
        f"""INSERT INTO jobs (id, source_key, source_id, dedupe_key, company, title, location, location_kind, workplace,
               url, description, comp, posted_at, first_posted_at, first_seen, last_seen, score, score_reasons, track, flags,
               status, status_changed_at)
           VALUES ({NEW_JOB_ID}, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'new', ?)""",
        (key, posting.source_id, fingerprint, posting.company, posting.title, posting.location,
         verdict.location_kind, posting.workplace, posting.url, posting.description, posting.comp,
         posting.posted_at, posting.posted_at, first_seen, last_seen, verdict.score, json.dumps(verdict.reasons), verdict.track,
         json.dumps(verdict.flags), ts),
    )
    record_listing(conn, cursor.lastrowid, key, posting.source_id, posting.location, posting.posted_at, last_seen, posting.url, posting.workplace)
    log_event(conn, cursor.lastrowid, "found", f"score {verdict.score}")
    return cast(int, cursor.lastrowid)


def _close_missing(conn, result, cfg: dict[str, Any], started: str) -> None:
    """Mark the listings a board has taken down. What that makes of their jobs is _settle's to say. They're down as of
    when the pan began, so one it saw on another board, before it got to this, isn't older than one it missed."""
    key = result["source_key"]
    gone = [row["source_id"] for row in conn.execute(
        "SELECT source_id FROM listings WHERE source_key = ? AND last_seen < ? AND closed_at IS NULL", (key, started))]
    if result["complete"]:
        # An empty feed is more likely an outage or a moved board than every job closing at once.
        if not result["seen"]:
            return
        # One whose page was gone while the board still listed it is off the board too by now, so listed anew, it's back.
        # A shorter gap is probably a board hiccup, as for a repost.
        dropped = _days_ago(cfg["freshness"]["came_back_after_days"])
        conn.execute("UPDATE listings SET gone_by = NULL WHERE source_key = ? AND last_seen < ? AND last_seen <= ? AND closed_at IS NOT NULL",
                     (key, started, dropped))
    else:
        # Only what the board itself confirmed is gone. That was asked before saving began.
        confirmed = set(result.get("closed", []))
        gone = [source_id for source_id in gone if source_id in confirmed]
    conn.executemany("UPDATE listings SET closed_at = ? WHERE source_key = ? AND source_id = ?",
                     [(started, key, source_id) for source_id in gone])


def _settle(conn, cfg: dict[str, Any], watched: set[str], started: str, stats: dict[str, Any]) -> None:
    """Now that every board is read, work out each job from the listings it has left: close one with none still up,
    and have the rest follow their best, then judge the prospects whose posting is back up by today's settings
    (score_returned). Done last, so the order the boards and listings came in changes nothing. While a rescore is put off
    for want of a copy, no score changes here either and nothing is left out: the next check does both."""
    put_off = "rescore_put_off" in stats
    listed = _listings(conn, "SELECT job_id FROM listings WHERE closed_at IS NOT NULL UNION "
                       "SELECT job_id FROM listings GROUP BY job_id HAVING COUNT(*) > 1")
    known = _as_known(conn, cfg, watched)
    for job_id, rows in listed.items():
        listings, came_down = known(rows), max(row["closed_at"] or "" for row in rows)
        try:
            if any(row["closed_at"] is None and row["source_key"] in watched for row in listings):
                _follow(conn, get_job(conn, job_id), listings, cfg, watched, started, put_off)
            # One on a board you no longer watch is never seen to come down, so it counts for as long as it was seen last,
            # and not at all once that's too long ago (_as_known).
            elif (any(row["gone_by"] == store.KEPT and not row["closed_at"] for row in listings)
                    and came_down <= (get_job(conn, job_id)["status_changed_at"] or "")):
                pass  # You put the job back after its page was gone, and nothing has come down since.
            elif came_down > max((row["last_seen"] for row in listings if not row["closed_at"]), default=""):
                _close(conn, get_job(conn, job_id), stats)
            conn.commit()
        except Exception:  # Left to the next sweep, which looks again.
            conn.rollback()
    # Once each has the listing it follows, and every time rather than only for this check's, so one that a check was
    # stopped before it scored is scored by the next.
    for row in [] if put_off else conn.execute("SELECT id FROM jobs WHERE status = 'new' AND id IN (SELECT job_id FROM events "
                                               "WHERE kind = 'new' AND detail = ?)", (BACK_UP,)).fetchall():
        try:
            score_returned(conn, row["id"], cfg, yours=False)
            conn.commit()
        except Exception:  # Left to the next sweep, which looks again.
            conn.rollback()


def _listings(conn, jobs: str) -> dict[int, list[Any]]:
    """Every listing of the jobs a query names, by job, oldest first."""
    found: dict[int, list[Any]] = {}
    for row in conn.execute(f"SELECT * FROM listings WHERE job_id IN ({jobs}) ORDER BY first_seen, source_key, source_id"):
        found.setdefault(row["job_id"], []).append(row)
    return found


def _unseen_since(cfg: dict[str, Any]) -> str:
    """How long ago a board may have gone out of reach and its listings still count as up, as a time."""
    return _days_ago(ghost_after_days(cfg) or DEFAULT_GHOST_AFTER_DOWN_DAYS)


def _answering(conn) -> set[str]:
    """The boards whose last read worked."""
    return {row["source_key"] for row in conn.execute("SELECT source_key FROM source_status WHERE COALESCE(last_error, '') = ''")}


def _out_of_reach(conn, cfg: dict[str, Any]) -> Callable[[str, str], bool]:
    """What says whether a board has been out of reach for so long that its listing last seen then isn't up as far as anyone
    knows. Counted from the first full check since then that didn't read the board, so weeks in which none ran, and one
    failed read after them, say nothing."""
    since = _unseen_since(cfg)
    read = {row["source_key"]: row["last_ok"] or "" for row in conn.execute("SELECT source_key, last_ok FROM source_status")}
    checks = [row["started_at"] for row in conn.execute(
        "SELECT started_at FROM runs WHERE COALESCE(stats, '') NOT LIKE '%\"partial\": true%' ORDER BY started_at")]

    def out(key: str, last_seen: str) -> bool:
        missed = bisect_right(checks, max(last_seen, read.get(key, "")))
        return missed < len(checks) and checks[missed] < since
    return out


def _as_known(conn, cfg: dict[str, Any], watched: set[str]) -> Callable[[list[Any]], list[Any]]:
    """What gives a job's listings as far as anyone knows. One on a board that can't be read or that you no longer watch,
    and hasn't been for `ghost_after_down_days` (the usual number where that's turned off), isn't up any more, so it counts
    as down since it was seen last (#911). A board that was read and doesn't say one is gone, as a Workday search doesn't,
    still has it, and so does one you put back after its page was gone."""
    answering, out = _answering(conn) & watched, _out_of_reach(conn, cfg)

    def known(listings: list[Any]) -> list[Any]:
        return [{**dict(row), "closed_at": row["last_seen"]} if not row["closed_at"] and row["gone_by"] != store.KEPT
                and row["source_key"] not in answering and out(row["source_key"], row["last_seen"]) else row for row in listings]
    return known


def _close(conn, job, stats: dict[str, Any]) -> None:
    """Flag a job whose every listing came down, without touching where you are in the process."""
    if job["posting_closed_at"] or (job["status"] not in ACTIVE and not job["left_out"]):
        return
    ts = now()
    dead = conn.execute("SELECT 1 FROM listings WHERE source_key = ? AND source_id = ? AND gone_by = ?",
                        (job["source_key"], job["source_id"], store.BY_LINK)).fetchone()
    conn.execute("UPDATE jobs SET posting_closed_at = ? WHERE id = ?", (ts, job["id"]))
    log_event(conn, job["id"], "posting_down", tracking.LINK_GONE if dead else "No longer listed on the company's site")
    stats["links_gone" if dead else "closed"] += not job["left_out"]
    _close_unsent(conn, job, ts, stats)


def _close_unsent(conn, job, ts: str, stats: dict[str, Any]) -> None:
    """Close a job whose posting is gone, if it's one you haven't sent. No status is logged, so that a posting that comes
    back puts it where it stood (_status_before_closing). A ready draft is named, since it was next to send."""
    if job["status"] not in CLOSED_BY_SWEEP or job["applied_at"]:
        return
    conn.execute("UPDATE jobs SET status = 'closed', status_changed_at = ?, closed_out_at = ? WHERE id = ?", (ts, ts, job["id"]))
    if job["status"] == "ready":
        stats["drafts_closed"].append({"id": job["id"], "company": job["company"], "title": job["title"]})


def _close_left_ready(conn, stats: dict[str, Any]) -> None:
    """Close each ready draft whose posting an older version marked down and left in Ready. One with a status since, as
    when you reopened it, stays where you put it."""
    for job in conn.execute("SELECT * FROM jobs WHERE status = 'ready' AND applied_at IS NULL AND posting_closed_at IS NOT NULL").fetchall():
        try:
            last = conn.execute(f"SELECT kind FROM events WHERE job_id = ? AND kind IN ({','.join('?' * len(STATUSES))}, 'posting_down') "
                                "ORDER BY id DESC LIMIT 1", (job["id"], *STATUSES)).fetchone()
            if last and last["kind"] == "posting_down":
                _close_unsent(conn, job, now(), stats)
            conn.commit()
        except Exception:  # Left to the next sweep, which looks again.
            conn.rollback()


def _check_links(conn, saved: list[dict[str, Any]], stats: dict[str, Any], started: str, run_id: int, deadline: float,
                 stop: runstop.Asked = runstop.never) -> None:
    """Ask the link of each job you haven't sent whether its page is still there, and mark the listing gone when the site
    says it isn't: the only way to tell for a job you added, for one on a board that's no longer watched, or for one a
    board goes on listing. What that makes of the job is _settle's to say, as for a listing its board took down: with
    another still up the job follows that, once that one's own link has been asked too, and with none it closes. A job
    closed for a dead page is asked about for a while longer, and is back where it was once the page is.

    A posting this check met for the first time isn't asked about, nor one Workday just answered for. Once you `stop` the
    check no answer counts, since what says that a whole site's links look dead for its own reasons is asked last."""
    answered = {(result["source_key"], source_id) for result in saved for source_id in result.get("live", [])}
    urls = {(result["source_key"], source_id): url for result in saved if not result["error"]
            for source_id, (url, _) in result.get("links", {}).items()}
    marks = ",".join("?" * len(CLOSED_BY_SWEEP))
    jobs = conn.execute(f"SELECT * FROM jobs WHERE applied_at IS NULL AND first_seen < ? AND ((status IN ({marks}) AND posting_closed_at IS NULL) "
                        f"OR (status = 'closed' AND posting_closed_at IS NOT NULL))", (started, *CLOSED_BY_SWEEP)).fetchall()
    listed = _listings(conn, "SELECT id FROM jobs WHERE applied_at IS NULL")
    conn.commit()  # Nothing holds the database while the sites are asked.

    def asking(job, row) -> dict[str, Any]:
        """A listing to ask about: where the job has it, and where its board does, which is another place once the
        employer's site has moved, or when you gave the link yourself."""
        key = (row["source_key"], row["source_id"]) if row else (job["source_key"], job["source_id"])
        follows = key == (job["source_key"], job["source_id"])
        at = urls.get(key) or (row["url"] if row else "") or ""
        return {"job": job, "key": key, "row": row, "url": (job["url"] if follows else at) or at, "board_url": at, "follows": follows,
                "seen": bool(row and row["last_seen"] >= started)}

    def up(row) -> bool:
        return row["closed_at"] is None and (row["source_key"], row["source_id"]) not in answered

    since = _days_ago(LINK_ASKED_AGAIN_DAYS)
    first, others = [], {}
    for job in jobs:
        rows = listed.get(job["id"], [])
        own = next((row for row in rows if (row["source_key"], row["source_id"]) == (job["source_key"], job["source_id"])), None)
        if job["status"] == "closed":
            # And any other listing not known to be down, as one on a board you've stopped watching.
            first += [asking(job, row) for row in rows if (row["gone_by"] in GONE_BY and (row["last_seen"] >= started or row["closed_at"] >= since))
                      or (row["closed_at"] is None and job["posting_closed_at"] >= since)]
            continue
        rest = [asking(job, row) for row in rows if row is not own and up(row)]
        if own is None or up(own):
            first.append(asking(job, own))
            others[job["id"]] = rest
        elif own["closed_at"]:
            first += rest  # The one it followed is down, so it's about to follow one of these.
    first.sort(key=lambda ask: _by_chance(run_id, ask["url"]))
    found = _ask_listings(first, deadline, stop)
    more = [ask for asked, answer in found if answer == link.GONE for ask in others.get(asked["job"]["id"], ())]
    found += _ask_listings(more, deadline, stop)

    doubted = _whole_sites(found, urls, saved, run_id, deadline, stop)
    if stop():
        return
    if doubted:
        stats["links_doubted"] = sorted({result["company"] for result in saved if result["source_key"] in doubted})
    for asked, answer in found:
        if answer == link.GONE and asked["key"][0] in doubted and _lately_listed(asked):
            continue
        try:
            _take_answer(conn, asked, answer, started)
            conn.commit()
        except Exception:  # Left to the next sweep, which asks again.
            conn.rollback()


def _days_ago(days: float) -> str:
    return (datetime.fromisoformat(now()) - timedelta(days=days)).isoformat(timespec="seconds")


def _lately_listed(asked: dict[str, Any]) -> bool:
    """Whether a listing's board had it lately. One it hasn't had for longer than a closed job is asked about, as on a
    board that has stayed empty or broken, is gone as far as anyone knows, so its link is taken at its word."""
    return bool(asked["row"] and asked["row"]["last_seen"] >= _days_ago(LINK_ASKED_AGAIN_DAYS))


def _by_chance(run_id: int, url: str) -> str:
    """What puts links in another order each check, so whatever one has no time for, or a slow site keeps it from, isn't
    always the same."""
    return hashlib.sha256(f"{run_id} {url}".encode(errors="replace")).hexdigest()


def _whole_sites(found: list[tuple[dict[str, Any], str]], urls: dict[tuple[str, str], str], saved: list[dict[str, Any]],
                 run_id: int, deadline: float, stop: runstop.Asked = runstop.never) -> set[str]:
    """The boards whose every link asked about is dead for what looks like the site's own reasons."""
    answers: dict[str, list[bool]] = {}
    for asked, answer in found:
        if answer and asked["job"]["status"] != "closed" and _lately_listed(asked):
            answers.setdefault(asked["key"][0], []).append(answer == link.GONE)
    read = {result["source_key"] for result in saved if not result.get("live")}  # Workday has just answered for one that's up.
    dead = {key: len(gone) for key, gone in answers.items() if all(gone) and key in read}
    had = {asked["url"] for asked, _ in found} | {asked["board_url"] for asked, _ in found}
    more = {key: sorted((url for (at, _), url in urls.items() if at == key and url and url not in had), key=lambda url: _by_chance(run_id, url))[:OTHERS_ASKED]
            for key in dead}
    said = _ask_links([url for asked in more.values() for url in asked], deadline + LINK_MINUTES_AGAIN * 60, stop) if dead else {}
    doubted = set()
    for key, count in dead.items():
        others = [said[url] for url in more[key] if said.get(url)]
        if all(answer == link.GONE for answer in others) and (others or count >= WHOLE_SITE):
            doubted.add(key)
    return doubted


def _take_answer(conn, asked: dict[str, Any], answer: str, started: str) -> None:
    """Mark a listing as its link answered. A job you've sent, moved, or given another link while it was being asked is
    left as you have it."""
    job, row, listing = asked["job"], asked["row"], asked["key"]
    now_at = conn.execute("SELECT * FROM jobs WHERE id = ?", (job["id"],)).fetchone()
    if now_at is None or any(now_at[key] != job[key] for key in ("status", "url", "source_key", "source_id", "applied_at")):
        return
    if asked.get("moved"):
        conn.execute("UPDATE listings SET url = ? WHERE source_key = ? AND source_id = ?", (asked["board_url"], *listing))
        if asked["follows"]:
            conn.execute("UPDATE jobs SET url = ? WHERE id = ?", (asked["board_url"], job["id"]))
    gone_by, at = (row["gone_by"] if row else None), "WHERE source_key = ? AND source_id = ?"
    if gone_by == store.KEPT:
        if answer == link.UP:  # As you said, so from here on its link is taken at its word again.
            conn.execute(f"UPDATE listings SET gone_by = NULL {at}", listing)
    elif answer == link.GONE:
        if gone_by != store.BY_LINK:
            tracking.mark_gone(conn, {**dict(job), "source_key": listing[0], "source_id": listing[1]}, store.BY_LINK, started)
    elif gone_by == store.BY_LINK:
        # A closed posting's link often leads to the whole board, so that isn't its page being back unless the board lists it.
        if answer == link.UP or (answer == link.MOVED and asked["seen"]):
            conn.execute(f"UPDATE listings SET gone_by = NULL, closed_at = NULL {at}", listing)
            if asked["follows"]:
                _up_again(conn, now_at, now())
            else:
                _follow_link(conn, now_at, row)
    elif answer == link.UP and row and not gone_by:
        if asked["follows"]:  # Seen today, though its board may not say so.
            conn.execute(f"UPDATE listings SET last_seen = ? {at}", (now(), *listing))
        else:
            _follow_link(conn, now_at, row)


def _follow_link(conn, job, row) -> None:
    """Have a job whose own listing is down follow another whose link was found up, on a board you've stopped watching: on
    one you watch, _settle does it."""
    ts = now()
    conn.execute("UPDATE listings SET last_seen = ? WHERE source_key = ? AND source_id = ?", (ts, row["source_key"], row["source_id"]))
    own = conn.execute("SELECT closed_at FROM listings WHERE source_key = ? AND source_id = ?", (job["source_key"], job["source_id"])).fetchone()
    if not (own and own["closed_at"]):
        return
    _up_again(conn, job, ts)
    job = get_job(conn, job["id"])
    if row["url"] and job["status"] in NOT_SENT:
        _move(conn, job, {**{name: row[name] or "" for name in FOLLOWED if name != "location"}, "location": row["location"] or job["location"]})


def _ask_listings(asked: list[dict[str, Any]], deadline: float, stop: runstop.Asked = runstop.never) -> list[tuple[dict[str, Any], str]]:
    """Each listing with what its link answers. One that's gone is asked about again at its board's own link, where that's
    another one, and again once the other links have been, so it's gone only when the site has said so twice."""
    answers = _ask_links([ask["url"] for ask in asked], deadline, stop)
    moved = [ask for ask in asked if answers.get(ask["url"]) == link.GONE and ask["board_url"] not in ("", ask["url"])]
    answers |= _ask_links([ask["board_url"] for ask in moved], deadline, stop)
    ends = {id(ask): ask["url"] for ask in asked}
    for ask in moved:
        there = answers.get(ask["board_url"], "")
        ask["moved"] = there in (link.UP, link.MOVED) or (not there and ask["seen"])
        ends[id(ask)] = ask["board_url"]
    gone = [url for url in ends.values() if answers.get(url) == link.GONE]
    again = _ask_links(gone, deadline + LINK_MINUTES_AGAIN * 60, stop)
    answers |= {url: again.get(url, "") for url in gone}
    return [(ask, answers.get(ends[id(ask)], "")) for ask in asked]


def _ask_links(urls: Iterable[str], deadline: float, stop: runstop.Asked = runstop.never) -> dict[str, str]:
    """What each link answers. A few sites are asked at a time and each one's links one after another, so no site is
    hurried."""
    sites: dict[str, list[str]] = {}
    for url in dict.fromkeys(url for url in urls if url):
        sites.setdefault(_site(url), []).append(url)
    found: dict[str, str] = {}
    for site in _as_finished(list(sites.values()), lambda asked: _ask_site(asked, deadline), deadline + link.TIMEOUT, stop):
        found |= site
    return found


def _site(url: str) -> str:
    try:
        return urlparse(url).hostname or ""
    except ValueError:
        return ""


def _ask_site(urls: list[str], deadline: float) -> dict[str, str]:
    """What the links on one site answer. One that has stopped answering is left for the next check."""
    found: dict[str, str] = {}
    misses = 0
    for url in urls:
        if misses >= LINK_MISSES or net.clock() > deadline:
            break
        try:
            found[url] = link.answer(url)
        except Exception:  # Whatever a site sent, it's no reason to stop the check.
            found[url] = ""
        misses = 0 if found[url] else misses + 1
    return found


def best_listing(conn, job, listings, cfg: dict[str, Any], watched: set[str]) -> dict[str, Any]:
    """A job as its best listing has it: the board, link and place of the one still up that passes your filters in the best
    place (BEST_PLACE), and of two as good, the one it follows already. A listing that can't be followed isn't up as far as
    anyone knows, on a board you don't watch, or has no link yet. With none, or while a town can't be measured, the job is
    as it was."""
    now_at = dict(job)
    options = []
    for listing in listings:
        follows = (listing["source_key"], listing["source_id"]) == (job["source_key"], job["source_id"])
        url = listing["url"] or (job["url"] if follows else "")
        if listing["closed_at"] or listing["source_key"] not in watched or not (url or follows):
            continue
        there = {**now_at, "source_key": listing["source_key"], "source_id": listing["source_id"], "url": url or "",
                 "location": listing["location"] or "", "workplace": listing["workplace"] or ""}
        verdict, reason = judge(conn, there, cfg)
        if _unmeasured_place(reason, there, cfg):
            return now_at
        kind = verdict.location_kind or scoring.ELSEWHERE
        options.append(((bool(reason), BEST_PLACE.index(kind), not follows), there))
    return min(options, key=lambda option: option[0])[1] if options else now_at


FOLLOWED = ("source_key", "source_id", "url", "location", "workplace")


def _moves(job, best: dict[str, Any]) -> bool:
    return any((best[name] or "") != (job[name] or "") for name in FOLLOWED)


def _move(conn, job, best: dict[str, Any]) -> None:
    """Have a job follow the listing `best` has it at. A ready draft that names a place the job was never listed in, as one
    you typed, is marked to be checked again, since its pass was given for that place."""
    was = places_listed(conn, job)
    conn.execute(f"UPDATE jobs SET {', '.join(f'{name} = ?' for name in FOLLOWED)} WHERE id = ?",
                 (*(best[name] for name in FOLLOWED), job["id"]))
    if best["location"] != job["location"]:
        log_event(conn, job["id"], MOVED, f"{job['location'] or 'No place given'} → {best['location'] or 'no place given'}")
        if job["status"] == "ready" and not job["applied_at"] and job["app_folder"] and job["check_result"]:
            result = checks.placed_elsewhere(ROOT / job["app_folder"], json.loads(job["check_result"]), was,
                                             places_listed(conn, get_job(conn, job["id"])))
            if result:
                conn.execute("UPDATE jobs SET check_result = ? WHERE id = ?", (json.dumps(result), job["id"]))


def _at_best(conn, cfg: dict[str, Any]) -> Callable[[Any], Any]:
    """What gives each prospect a rescore judges as its best listing has it, or as it is where it has only one."""
    watched = {f"{kind}:{ident}" for kind, ident, _ in _watchlist(cfg)}
    listed = _listings(conn, "SELECT job_id FROM listings GROUP BY job_id HAVING COUNT(*) > 1")
    known = _as_known(conn, cfg, watched)
    return lambda job: best_listing(conn, job, known(listed[job["id"]]), cfg, watched) if job["id"] in listed and not _yours(conn, job) else job


def _yours(conn, job) -> bool:
    """Whether you added a job yourself, before a board's listing of it was found."""
    return bool(conn.execute("SELECT 1 FROM events WHERE job_id = ? AND kind = 'linked'", (job["id"],)).fetchone())


def _follow(conn, job, listings, cfg: dict[str, Any], watched: set[str], started: str, put_off: bool = False) -> None:
    """Have a job you haven't sent follow its best listing, and score it there. One you added keeps the place and score
    you gave it, and moves only when its listing comes down. One you passed on stays as it was, unless it was far away
    and this pan saw it listed near you: then it's a prospect again, once, since where you passed on it isn't the only
    place. With scoring `put_off`, it moves and keeps its score, and one you passed on waits."""
    passed = job["status"] == "passed" and not job["left_out"]
    if job["applied_at"] or job["status"] not in (*NOT_SENT, "passed"):
        return
    if passed:
        listings = [row for row in listings if row["last_seen"] >= started]
    best = best_listing(conn, job, listings, cfg, watched)
    if _yours(conn, job):
        up = [row for row in listings if row["closed_at"] is None and row["source_key"] in watched]
        if passed or any((row["source_key"], row["source_id"]) == (job["source_key"], job["source_id"]) for row in up):
            return
        old = [row["url"] for row in listings if (row["source_key"], row["source_id"]) == (job["source_key"], job["source_id"])]
        conn.execute("UPDATE jobs SET source_key = ?, source_id = ?, url = ? WHERE id = ?",
                     (best["source_key"], best["source_id"], best["url"] if job["url"] in old else job["url"], job["id"]))
        return
    if not _moves(job, best):
        return
    verdict, reason = judge(conn, best, cfg)
    if passed and (put_off or reason or job["location_kind"] != scoring.ELSEWHERE or verdict.location_kind != "local"
                   or best["location"] == job["location"]):
        return
    _move(conn, job, best)
    if passed:
        conn.execute("UPDATE jobs SET fit = '', fit_reason = '', reason_held = NULL, fit_advice = '', undo = NULL WHERE id = ?", (job["id"],))
        _score(conn, job["id"], verdict)
        _let_in(conn, job, f"You passed on it in {job['location']}, and it's listed near you too: {best['location']}")
    elif job["status"] == "new" or job["left_out"]:
        there = get_job(conn, job["id"])
        if not put_off:
            _apply(conn, there, *_judgement(conn, there, cfg))
    elif not reason and not put_off:
        _score(conn, job["id"], verdict)
    else:
        conn.execute("UPDATE jobs SET location_kind = ? WHERE id = ?", (verdict.location_kind or scoring.ELSEWHERE, job["id"]))


def also_listed(conn, job, cfg: dict[str, Any]) -> list[str]:
    """The other places a job is listed in now, for its panel."""
    watched = {f"{kind}:{ident}" for kind, ident, _ in _watchlist(cfg)}
    return list(dict.fromkeys(
        row["location"] for row in conn.execute("SELECT * FROM listings WHERE job_id = ? AND closed_at IS NULL ORDER BY location", (job["id"],))
        if row["source_key"] in watched and row["location"] and row["location"] != job["location"]))


def check_sources(cfg=None) -> list[dict[str, Any]]:
    """Try each watched source once and report how many postings it returned. One that lists none now, but has before, has the
    right address, so it has no hint to check it."""
    cfg = cfg or load_config()
    check_patterns(cfg)
    with ThreadPoolExecutor(max_workers=3) as pool:
        report = list(pool.map(lambda item: check_source(*item), _watchlist(cfg)))
    if any("hint" in row for row in report):
        listed: set[str] = set()
        with suppress(sqlite3.Error, store.Unusable), closing(store.connect()) as conn:
            listed = {row["source_key"] for row in conn.execute("SELECT source_key FROM source_status WHERE listed_at IS NOT NULL")}
        report = [{key: value for key, value in row.items() if key != "hint" or row["source"] not in listed} for row in report]
    return report
