"""Fill the example workspace's database with a believable, entirely fictional job search.

Everything here is invented so the dashboard can be shown without showing anyone's real
search. The fact checker's verdicts are real: it runs on each draft, and the scorer scores
each posting.
"""
import json
from datetime import UTC, datetime, timedelta
from typing import Any

from . import checks, companies, mailtext, store
from . import score as scoring
from .store import REPLY_DETECTED, ROOT, SCORING_SETTINGS, SCORING_VERSION, log_event, set_meta, set_status

ACME = "applications/2026-11-acme-robotics-principal-robotics-software-engineer"
GLOBEX = "applications/2026-11-globex-automation-staff-firmware-engineer"
GHOST = "Massive Dynamic"
# The Companies view's two: one that said no and asked for more, with what it said, and one the candidate is after.
ENCOURAGED = "Soylent Labs"
ENCOURAGED_SAID = "The recruiter said to keep applying, and that a controls team is forming."
KEEN_ON = "Cyberdyne Research"

# company, title, location, fit, why, status, days ago found. The score, track and kind of place are the scorer's.
JOBS = [
    ("Acme Robotics", "Principal Robotics Software Engineer", "Madison, WI", "strong",
     "Motor control and test automation are the core of the job and of the record.", "applied", 12),
    ("Globex Automation", "Staff Firmware Engineer", "Remote - US", "good",
     "Strong firmware match, but the posting requires safety certification experience.", "needs_fix", 3),
    ("Initech Controls", "Firmware Engineering Manager", "Middleton, WI", "strong",
     "Matches the management years, the team size and the location.", "ready", 2),
    ("Stark Dynamics", "Principal Engineer, AI Developer Tools", "Remote - US", "good",
     "The agent workflow is direct evidence, though the pilot was small.", "ready", 2),
    ("Wayne Aerospace", "Senior Embedded Software Engineer", "Madison, WI", "good",
     "Solid firmware fit in a new industry.", "shortlisted", 1),
    ("Contoso Machines", "Staff Simulation Engineer", "Remote - US", "good",
     "Simulation is real but secondary in the record.", "interviewing", 26),
    ("Tyrell Systems", "Director of Software Engineering", "Sun Prairie, WI", "stretch",
     "A level above anything on the record, and worth one try.", "responded", 18),
    ("Soylent Labs", "Principal Embedded Engineer", "Remote - US", "good",
     "Good match on paper.", "rejected", 30),
    ("Aperture Science", "Senior Controls Engineer", "Verona, WI", "good",
     "Controls-heavy role close to home.", "ghosted", 44),
    ("Hooli Autonomy", "Director of Firmware Engineering", "Remote - US", "skip",
     "Needs a decade of people management, and the record has under three years.", "passed", 6),
    ("Cyberdyne Research", "Staff Robotics Engineer", "Madison, WI", "", "", "new", 0),
    ("Massive Dynamic", "Principal Firmware Engineer", "Remote - US", "", "", "new", 0),
    ("Umbrella Instruments", "Senior Firmware Engineer", "Waunakee, WI", "", "", "new", 1),
    ("Oscorp Robotics", "Staff AI Engineer, Inference", "Remote - US", "", "", "new", 1),
    ("Vandelay Motion", "Staff Motion Control Engineer", "Austin, TX", "", "", "new", 2),
    ("Wonka Industries", "Senior Firmware Engineer", "Fitchburg, WI", "strong",
     "Motor control firmware for packaging lines, close to home.", "offer", 34),
    ("Sirius Cybernetics", "Staff Robotics Engineer", "Remote - US", "good",
     "Robot fleet software, a close match on test automation.", "applied", 40),
]
# What the judging run said of a stretch's gap, and the example's own fact-bank lines to lead with, word for word
# (stretch.py), as a stretch's verdict carries it.
FIT_ADVICE: dict[str, dict[str, Any]] = {
    "Tyrell Systems": {
        "gap": "The record has no director-level work, such as leading managers or a whole software group, which this role is built around.",
        "unsupported": [],
        "lead_with": ["Managed a team of 7 firmware and test engineers (as manager, not as principal)",
                      "Hired 4 engineers; 2 promoted", "Software lead on 3 robot launches"],
        "worth": "Worth one try: the team you built is real, and the interview will turn on how you'd grow it.",
    },
}
# Pay ranges, as boards write them, for the postings that give one. A job elsewhere with one shows Moving for it.
COMP = {"Vandelay Motion": "$165,000 - $215,000 a year, plus equity", "Wonka Industries": "$150,000 - $172,000 a year"}
# A next step of your own, as (what, days from today), for the jobs past applying, so each stage has a date to go by.
NEXT_STEPS = {
    "Contoso Machines": ("Panel interview with the simulation team", 2),
    "Tyrell Systems": ("Phone screen with the recruiter", 4),
    "Wonka Industries": ("Answer the offer", 6),
}
# Interview rounds already held, as (kind, who it was with, days ago, time), after the job moved to Interviewing and
# before any offer. The work search record counts an interview on its round's day, so these are the demo's interviews.
ROUNDS = {
    "Contoso Machines": [("phone_screen", "the recruiter", 6, "10:00")],
    "Wonka Industries": [("technical", "the controls team", 9, "14:00"), ("onsite", "the plant manager", 7, "09:30")],
}
# What an offer came with, as written on the Offer page, with its dates as days from today. Its answer-by date is the
# day of its next step above, as saving the terms would set it.
OFFER_TERMS: dict[str, dict[str, Any]] = {
    "Wonka Industries": {"base": 158000, "per": "year", "currency": "USD", "bonus": "10% annual target",
                         "equity": "None", "start": 34, "answer_by": 6},
}
# Each application's folder under example/applications: its drafts and, once past the assay, its built documents.
FOLDERS = {
    "Acme Robotics": ACME,
    "Globex Automation": GLOBEX,
    "Initech Controls": "applications/2026-11-initech-controls-firmware-engineering-manager",
    "Stark Dynamics": "applications/2026-11-stark-dynamics-principal-engineer-ai-developer-tools",
}
# The steps a job passes through on its way to its final status.
PATH = {
    "applied": ["shortlisted", "ready", "applied"],
    "needs_fix": ["shortlisted", "needs_fix"],
    "ready": ["shortlisted", "ready"],
    "shortlisted": ["shortlisted"],
    "interviewing": ["shortlisted", "ready", "applied", "responded", "interviewing"],
    "responded": ["shortlisted", "ready", "applied", "responded"],
    "offer": ["shortlisted", "ready", "applied", "responded", "interviewing", "offer"],
    "rejected": ["shortlisted", "ready", "applied", "rejected"],
    "ghosted": ["shortlisted", "ready", "applied", "ghosted"],
    "passed": ["passed"],
    "new": [],
}
# The note on the status change that closed a job, which the Closed tab shows. A pass says why in its fit reason.
CLOSING_NOTES = {
    "rejected": "They went with someone who has safety certification.",
    "ghosted": "Nothing back, even after a follow-up.",
}
# When each step came, as a share of the days since a job was found: one found 10 days ago was shortlisted 9.5 days
# ago, applied to 8 days ago, and so on. Its timeline then reads in order and agrees with its dates.
STEP_AT = {"found": 1.0, "shortlisted": 0.95, "passed": 0.9, "needs_fix": 0.9, "ready": 0.9, "applied": 0.8, "sent_copy": 0.8,
           "responded": 0.4, "interviewing": 0.3, "rejected": 0.25, "offer": 0.15, "ghosted": 0.1}
# How long ago the last pan finished. The field report comes after it, so everything in the demo happened before the
# report, and it doesn't open out of date.
PAN_AGO = 0.2
# The demo's watchlist, which Profile › Companies to watch shows in place of the example's search.toml. Those boards are
# made up, so search.toml can't watch them without asking real boards for companies that don't exist.
WATCH: dict[str, dict[str, Any]] = {
    "greenhouse": {"acme": "Acme Robotics", "initech": "Initech Controls"},
    "lever": {"stark": "Stark Dynamics"},
    "ashby": {"cyberdyne": "Cyberdyne Research"},
    "workday": {"contoso": {"name": "Contoso Machines", "wd": "wd5", "site": "External"},
                "umbrella": {"name": "Umbrella Instruments", "wd": "wd1", "site": "Careers"}},
}


def watching(cfg: dict[str, Any]) -> dict[str, Any]:
    """search.toml as Companies to watch and its card read it: the demo's watchlist in the demo, and as it is elsewhere."""
    return {**cfg, "watch": WATCH} if store.IS_EXAMPLE else cfg


# How many postings each watched board listed at the last pan, or why it failed.
LISTED = {"greenhouse:acme": 41, "greenhouse:initech": 18, "lever:stark": 96, "ashby:cyberdyne": 57, "workday:contoso": 203}
FAILED = {"workday:umbrella": "HTTPError: HTTP Error 503: Service Unavailable"}
# A failing board's last good read, in days ago: the pan that found its posting, before it began failing.
LAST_GOOD = {"workday:umbrella": 1}
# The Sources tab's boards, as (source key, company, postings, error), built from WATCH so the two can't drift apart.
SOURCES = [
    (f"{kind}:{key}", spec if isinstance(spec, str) else spec["name"], LISTED.get(f"{kind}:{key}", 0), FAILED.get(f"{kind}:{key}", ""))
    for kind, table in WATCH.items() for key, spec in table.items()
] + [("inbox:imap", "Email replies", 64, "")]
# Of each board's postings, how many the fictional search leaves out, and why. Most of any board is other kinds of work.
LEFT_OUT = {
    "greenhouse:acme": {"title": 30, "location": 8},
    "greenhouse:initech": {"title": 12, "location": 3, "score": 1},
    "lever:stark": {"title": 71, "location": 20, "score": 2},
    "ashby:cyberdyne": {"title": 42, "location": 11, "score": 1},
    "workday:contoso": {"title": 146, "location": 46, "score": 3},
}
# Work search done outside Pyrite, as (days ago, kind, employer or event, position, how, contact, result, note), so the
# Work search tab has weeks to count. Applications and interview rounds on the jobs above count by themselves.
WORK_SEARCH = [
    (1, "job_fair", "County tech job fair", "", "In person", "Exhibition hall", "Talked to 4 employers", ""),
    (3, "contact", "Wayne Aerospace", "Senior Embedded Software Engineer", "Phone", "Front desk, (555) 010-0188", "Sent to the hiring manager", ""),
    (6, "assessment", "Northwind Fabrication", "Controls Engineer", "Online", "", "Sent back", "Take-home: ladder logic for a conveyor"),
    (9, "workshop", "Job center resume workshop", "", "In person", "", "", "Resume review and a session on interviewing"),
    (12, "application", "Northwind Fabrication", "Controls Engineer", "In person", "Plant office", "Waiting to hear", ""),
    (16, "networking", "Embedded systems meetup", "", "In person", "", "", "Met two engineers from local employers"),
]
BRIEFING = (
    "Four new postings overnight. Two resumes are ready: send Initech Controls first, since it's local and matches "
    "your management years. The Globex draft is blocked by the assay and needs a rewrite. Umbrella Instruments' "
    "board is failing. Acme Robotics may have replied, so check your mail."
)


def _stamp(days_ago: float) -> str:
    return (datetime.now(UTC) - timedelta(days=days_ago)).isoformat(timespec="seconds")


def _clear(conn) -> None:
    for table in ("company_signs", "companies", "events", "reply_mail", "listings", "claude_runs", "tasks", "rounds", "people", "jobs",
                  "rejected", "source_status", "runs", "briefings", "work_search", "work_search_off"):
        conn.execute(f"DELETE FROM {table}")


def _add_job(conn, cfg, row, index) -> int:
    company, title, location, fit, why, status, days = row
    # A posting found today was found by the last pan, which was before the field report.
    age = max(days, PAN_AGO)
    found = _stamp(age)
    slug = company.split()[0].lower()
    folder = FOLDERS.get(company, "")
    files = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / folder).iterdir() if p.suffix in (".pdf", ".docx")) if folder else []
    posting_file = ROOT / folder / "posting.md" if folder else None
    description = (
        posting_file.read_text(encoding="utf-8").partition("- **Saved:**")[2].partition("\n")[2].strip()
        if posting_file else f"Fictional posting. {company} is hiring a {title} to work on firmware, robots and motor control in C++."
    )
    # Scored by the scorer, so the Profile tab doesn't find every prospect out of step with the settings.
    verdict = scoring.evaluate(title, location, "", description, cfg, company)
    source = f"demo:{slug}"
    if not verdict.keep:
        # One the filters drop, such as a job outside the area, is there because it was added by hand, and is stored
        # as one, so a rescore judges it the way it was judged here.
        verdict = scoring.evaluate(title, location, "", description, cfg, company, added=True)
        source = "manual"
    cursor = conn.execute(
        """INSERT INTO jobs (source_key, source_id, company, title, location, location_kind, url, description, first_seen, last_seen,
               score, score_reasons, track, flags, status, status_changed_at, fit, fit_reason, app_folder, files, comp)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', 'new', ?, ?, ?, ?, ?, ?)""",
        (source, str(index), company, title, location, verdict.location_kind,
         f"https://careers.{slug}.example/jobs/{1000 + index}", description, found, _stamp(PAN_AGO), verdict.score,
         json.dumps(verdict.reasons), verdict.track, found, fit, why, folder, json.dumps(files), COMP.get(company, "")),
    )
    job_id = cursor.lastrowid
    if company in FIT_ADVICE:
        conn.execute("UPDATE jobs SET fit_advice = ? WHERE id = ?", (json.dumps(FIT_ADVICE[company]), job_id))
    log_event(conn, job_id, "found", f"score {verdict.score}")
    # A posting that keeps coming back, to show the ghost-job warning. The rest are as dated.
    reposts, first_posted = (3, _stamp(140)) if company == GHOST else (0, found)
    conn.execute("UPDATE jobs SET posted_at = ?, first_posted_at = ?, reposts = ? WHERE id = ?", (found, first_posted, reposts, job_id))
    follow_up = cfg["run"]["follow_up_days"]
    steps = PATH[status]
    for step in steps:
        set_status(conn, job_id, step, why if step == "shortlisted" else CLOSING_NOTES.get(step, ""), follow_up)
    _backdate(conn, job_id, age, steps, follow_up)
    return job_id


def _backdate(conn, job_id: int, age: float, steps: list[str], follow_up: int) -> None:
    """Move a job's events and dates back to when each step came. set_status stamps them now, which would put every
    event after the field report, and every timeline at today under dates days earlier."""
    stamps = {kind: _stamp(age * share) for kind, share in STEP_AT.items() if kind in ("found", "sent_copy", *steps)}
    for kind, ts in stamps.items():
        conn.execute("UPDATE events SET ts = ? WHERE job_id = ? AND kind = ?", (ts, job_id, kind))
    last = stamps[steps[-1]] if steps else stamps["found"]
    dates: dict[str, str | None] = {
        "first_seen": stamps["found"], "ready_at": stamps.get("ready"), "applied_at": stamps.get("applied"),
        "response_at": stamps.get("responded") or stamps.get("rejected"), "interview_at": stamps.get("interviewing"),
        "offer_at": stamps.get("offer"), "status_changed_at": last, "closed_out_at": last}
    for column, when in dates.items():
        # Only the dates set_status set: a job that never heard back has no reply date to move.
        if when:
            conn.execute(f"UPDATE jobs SET {column} = ? WHERE id = ? AND {column} IS NOT NULL", (when, job_id))
            if day := store.DAY_OF.get(column):
                conn.execute(f"UPDATE jobs SET {day} = ? WHERE id = ? AND {column} IS NOT NULL", (store.local_day(when).isoformat(), job_id))
    if "applied" in stamps:
        # The follow-up falls due a set time after applying, as it would have then.
        due = (datetime.fromisoformat(stamps["applied"]) + timedelta(days=follow_up)).astimezone().date().isoformat()
        conn.execute("UPDATE jobs SET next_action_date = ? WHERE id = ? AND next_action = 'Follow up'", (due, job_id))


def load(conn, cfg: dict[str, Any]) -> str:
    """Replace whatever the database holds with the demo. Callers must have checked this is the example."""
    _clear(conn)
    ids = {row[0]: _add_job(conn, cfg, row, index) for index, row in enumerate(JOBS, start=1)}
    for company, (text, days) in NEXT_STEPS.items():
        due = (datetime.now().astimezone() + timedelta(days=days)).date().isoformat()
        conn.execute("UPDATE jobs SET next_action = ?, next_action_date = ? WHERE id = ?", (text, due, ids[company]))
    for company, held in ROUNDS.items():
        for kind, with_whom, days, clock in held:
            day = (datetime.now().astimezone() - timedelta(days=days)).date().isoformat()
            conn.execute("INSERT INTO rounds (job_id, at, kind, with_whom, notes, created_at) VALUES (?, ?, ?, ?, '', ?)",
                         (ids[company], f"{day}T{clock}", kind, with_whom, _stamp(days)))
    for company, terms in OFFER_TERMS.items():
        dates = {key: (datetime.now().astimezone() + timedelta(days=terms[key])).date().isoformat() for key in ("start", "answer_by")}
        conn.execute("UPDATE jobs SET offer_terms = ? WHERE id = ?", (json.dumps({**terms, **dates}), ids[company]))

    said_no = conn.execute("SELECT id, ts FROM events WHERE job_id = ? AND kind = 'rejected'", (ids[ENCOURAGED],)).fetchone()
    companies.add_sign(conn, ENCOURAGED, companies.ENCOURAGED, store.local_day(said_no["ts"]).isoformat(), ENCOURAGED_SAID,
                       ids[ENCOURAGED], said_no["id"])
    companies.set_you(conn, KEEN_ON, True)

    # The real checker, on the deliberately bad draft and on the good ones.
    for company, folder in FOLDERS.items():
        job = conn.execute("SELECT * FROM jobs WHERE id = ?", (ids[company],)).fetchone()
        report = checks.check_application(ROOT / folder, cfg, company, job["title"], job["description"])
        conn.execute("UPDATE jobs SET check_result = ? WHERE id = ?", (json.dumps(report), ids[company]))

    reply = f"From Sam Lee <sam@acme-robotics.example> | Subject: Your application | Date: {_stamp(0.3)[:16].replace('T', ' ')} UTC"
    log_event(conn, ids["Acme Robotics"], REPLY_DETECTED, reply)
    conn.execute("UPDATE events SET ts = ? WHERE job_id = ? AND kind = ?", (_stamp(0.3), ids["Acme Robotics"], REPLY_DETECTED))
    text = ("Hi Alex,\n\nThanks for applying for the robotics software role. I'd like to set up a 30-minute phone screen this week. "
            "Could you send me a few times that work for you? https://acme-robotics.example/careers/schedule\n\nBest,\nSam")
    conn.execute("INSERT INTO reply_mail (detail, ts, kind, excerpt) VALUES (?, ?, ?, ?)",
                 (reply, _stamp(0.3), mailtext.reply_kind("Your application", text), mailtext.excerpt(text)))

    now_stamp = _stamp(PAN_AGO)
    for key, company, count, error in SOURCES:
        conn.execute(
            "INSERT INTO source_status (source_key, company, last_run, last_ok, last_error, last_count, left_out) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (key, company, now_stamp, _stamp(LAST_GOOD[key]) if key in LAST_GOOD else None if error else now_stamp, error, count,
             json.dumps(LEFT_OUT.get(key, {}))),
        )
    left_out: dict[str, int] = {}
    for counts in LEFT_OUT.values():
        for reason, count in counts.items():
            left_out[reason] = left_out.get(reason, 0) + count
    stats = {"partial": False, "sources": len(SOURCES) - 1, "failed": len(FAILED), "postings": sum(s[2] for s in SOURCES[:-1]),
             "new": 4, "rejected": {"title": 3, "location": 1}, "left_out": left_out, "closed": 0, "new_ids": []}
    conn.execute("INSERT INTO runs (started_at, finished_at, stats) VALUES (?, ?, ?)", (_stamp(PAN_AGO + 0.01), now_stamp, json.dumps(stats)))
    conn.execute("INSERT INTO briefings (ts, body) VALUES (?, ?)", (_stamp(0.1), BRIEFING))
    for days_ago, kind, employer, position, how, contact, result, note in WORK_SEARCH:
        day = (datetime.now().astimezone() - timedelta(days=days_ago)).date().isoformat()
        conn.execute("INSERT INTO work_search (day, kind, employer, position, method, contact, result, note, created_at) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (day, kind, employer, position, how, contact, result, note, _stamp(days_ago)))
    # Scored with the settings in search.toml now, as the pan that found them would have been.
    set_meta(conn, SCORING_VERSION, str(scoring.VERSION))
    set_meta(conn, SCORING_SETTINGS, scoring.settings_key(cfg))
    # A few Claude runs, so the usage table on the Sources tab has something to show.
    for company, kind, days_ago, ok, seconds, turns, tokens_in, tokens_out, cost in (
        ("Initech Controls", "refresh", 2, 1, 212, 14, 286_000, 5_100, 0.61),
        ("Globex Automation", "refresh", 3, 0, 547, 31, 702_000, 12_400, 1.48),
        ("Contoso Machines", "prep", 9, 1, 164, 11, 241_000, 3_900, 0.52),
    ):
        conn.execute(
            """INSERT INTO claude_runs (job_id, ts, kind, ok, seconds, turns, input_tokens, output_tokens, cost_usd)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (ids[company], _stamp(days_ago), kind, ok, seconds, turns, tokens_in, tokens_out, cost),
        )
    conn.commit()
    return f"Loaded {len(JOBS)} fictional jobs into {ROOT / 'data'}."
