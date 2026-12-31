"""The workflow both front ends drive: what a run works on next, a verdict on a posting, a job's folder, and building
and checking its documents. The command line and the dashboard call these; neither holds any of it.
"""
import codecs
import contextlib
import itertools
import json
import re
import subprocess
import sys
import time
import unicodedata
from collections.abc import Callable, Iterable
from datetime import date
from pathlib import Path
from typing import Any

from assay import seal

from . import aiusage, blocked, checks, deadline, dealbreakers, discover, drafthold, handedit, moving, nearby, places, quality, score, signals, store, util
from .store import CODE_ROOT, get_job, job_dict, log_event, set_status, shorten

# The dashboard runs under pythonw, with no console of its own, so a console program it starts would open a window
# of its own unless told not to.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

BUILD = CODE_ROOT / "tools" / "build_resume.py"
BUILD_TIMEOUT_SECONDS = 300
# What LibreOffice says on the way that has nothing to do with whether the PDF was made, such as that Java won't start.
# The same as build_resume.NOISE, which the builder keeps from its own output; a test holds them together.
BUILD_NOISE = re.compile(r"(?im)^(?:.*javaldx.*|.*java may not function.*|convert .* using filter.*|.*Gtk-WARNING.*|\(soffice:\d+\).*)$\n?")


def slug(text: str, words: int = 6) -> str:
    # Accents folded first, so "Acmé" is "acme" rather than "acm". A name with no Latin letters at all keeps its own
    # words, as file_token does, rather than leaving the folder name a run of dashes.
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    found = re.findall(r"[a-z0-9]+", folded) or re.findall(r"[^\W_]+", text.lower())
    return "-".join(found[:words])


def file_token(company: str) -> str:
    # Letters and digits in any script, so a name outside ASCII still makes a file name.
    return "_".join(re.findall(r"[^\W_]+", company))[:40] or "Company"


def file_prefix(cfg: dict[str, Any]) -> str:
    return "_".join(re.findall(r"[^\W_]+", cfg["candidate"]["name"])) or "Candidate"


def document_names(cfg: dict[str, Any], company: str) -> tuple[str, str]:
    """What finish names a job's resume and its cover letter, without an ending."""
    return f"{file_prefix(cfg)}_Resume_{file_token(company)}", f"{file_prefix(cfg)}_Cover_Letter_{file_token(company)}"


def download_name(conn, path: Path) -> str:
    """What a browser saves a draft's document as. A folder's documents are named for the employer alone, so while two drafts
    you haven't sent there have one of the same name, each is saved with its job's title too, and the wrong one isn't
    uploaded. The file in the folder keeps its name."""
    root = store.ROOT.resolve()
    rows = conn.execute("SELECT id, title, app_folder FROM jobs WHERE applied_at IS NULL AND app_folder != '' "
                        "AND status IN ('shortlisted', 'needs_fix', 'ready')").fetchall()
    same = {row["id"]: (row["title"], row["app_folder"]) for row in rows if (root / row["app_folder"] / path.name).is_file()}
    mine = next((job_id for job_id, (_, folder) in same.items() if (root / folder).resolve() == path.parent.resolve()), None)
    if mine is None or len(same) < 2:
        return path.name
    titles = {job_id: file_token(title) for job_id, (title, _) in same.items()}
    told = titles[mine] if list(titles.values()).count(titles[mine]) == 1 else f"{titles[mine]}_{mine}"
    return f"{path.stem}_{told}{path.suffix}"


def _ranker(conn, cfg: dict[str, Any], last: dict[str, Any] | None):
    """A job row as a run ranks it: its priority, deadline, signals and dealbreakers, as of today and the last pan."""
    today = date.today()
    swept_at = last["started_at"] if last else None
    context = signals.context(conn, cfg, today)
    unclear = store.unclear_verdicts(conn)

    def ranked(row) -> dict[str, Any]:
        folder = store.ROOT / row["app_folder"] if row["app_folder"] else None
        job = {**job_dict(row), **score.freshness(dict(row), cfg, today, swept_at), "scam_signs": discover.scam_signs(conn, row)}
        signals.apply(job, signals.read(dict(row), cfg, context, folder))
        place_now(job, row, cfg, context)
        job["flags"] = score.flags_now(job["flags"], row["title"], row["description"], cfg)
        job["dealbreakers"] = dealbreakers.check(job, cfg, row["description"])
        job["your_town"] = row["location_kind"] == "unknown" and score.names_your_town(
            row["location"] or "", cfg.get("location") or {}, row["description"] or "", row["url"] or "", row["workplace"] or "")
        job["no_posting"] = no_posting(row)
        job["judge_skip"] = judge_skip(not (row["description"] or "").strip(), unclear.get(row["id"], 0))
        return job
    return ranked


def place_now(job: dict[str, Any], row, cfg: dict[str, Any], context: signals.Context) -> None:
    """Reads the place of a draft you haven't sent by today's rules, for this look alone: nothing stored changes, nor do its
    Score and Priority. A rescore leaves drafts as they were found, so one could say Remote and lead the line while its
    posting, "Remote - TX", is open only to people elsewhere. One outside your area carries that mark, whatever keeps it.
    `out_of_reach` is one the filters would refuse if it were new, which goes last in send_order(); where you'd relocate,
    none is. A remote job's limit says nothing until home says which state you live in, and settings the filters can't use
    say nothing either, so both leave the place as it was stored. So does another of its listings that's still up and open
    to you, which the next board check has the job follow."""
    if job["status"] not in ("ready", "needs_fix") or job["applied_at"]:
        return
    def read(location: str, workplace: str, link: str) -> str:
        return score.place_kind(location, workplace, cfg, row["company"] or "", row["title"] or "", row["description"] or "", link)
    try:
        kind = read(row["location"] or "", row["workplace"] or "", row["url"] or "")
        if kind == "out" and any(read(*listing) != "out" for listing in context.listed.get(row["id"], ())):
            return
        if kind == "out" and score.REMOTE.search(row["location"] or "") and not nearby.home_state(cfg["location"]):
            return
        job["out_of_reach"] = kind == "out" and not cfg["location"].get("accept_relocation")
    except (KeyError, TypeError, ValueError, AttributeError, re.error):
        return
    outside = kind in ("out", score.ELSEWHERE)
    job["location_kind"] = score.ELSEWHERE if outside else kind
    job["flags"] = ([score.ELSEWHERE_FLAG] if outside else []) + [flag for flag in job["flags"] if flag != score.ELSEWHERE_FLAG]


def _yours(job: dict[str, Any]) -> bool:
    """Whether you picked a job, or added its posting yourself: either way the boards' filters, its score, pay and
    deadline, don't hold it back or put it last. Only a pick goes ahead of your dealbreakers and Claude's stretch (#539)."""
    return bool(job["priority"] or job.get("added"))


def _current(job: dict[str, Any]) -> bool:
    """Not past a firm deadline, unless you picked it or added it: the sweep passes on one no board you watch lists, and any
    other stays with its date marked, and costs no Claude call."""
    return bool(_yours(job) or not job["deadline_expired"])


# Answers with no single verdict in them before a posting leaves the line, so it doesn't take a place every morning. What
# JUDGE_SAID says of one counts them in words.
JUDGE_TRIES = 2
_THEN = "read it yourself, then use Tailor a resume next, or pass."
# Why no run can judge a posting, by judge_skip(), with what to do about it.
JUDGE_SAID = {
    "text": "It has no text, so Claude can't judge it. Paste the posting in with Edit, under More, or pass.",
    "verdict": f"Claude answered twice without one clear verdict, so runs leave it to you: {_THEN}",
}


def judge_skip(no_text: bool, tries: int) -> str:
    """Why no run can judge a posting, as JUDGE_SAID has it, or "": it has no text, or Claude's answers on it, `tries` of
    them (store.unclear_verdicts), held no single verdict. True of one you picked too, until you pick it again (#808)."""
    return "text" if no_text else "verdict" if tries >= JUDGE_TRIES else ""


def _would_judge(job: dict[str, Any]) -> bool:
    """Whether a run would judge this prospect if it could: see worth_judging()."""
    return (job["status"] == "new" and not job["applied_at"] and _current(job)
            and bool(_yours(job) or not job["pay_too_low"]) and not dealbreakers.holds(job))


# What to do about a posting that holds no job, whichever way it was found.
_PASTE_IT = "with Edit, under More, then ask again."
NO_TEXT_SAID = f"This posting has no text to tailor to. Paste it in {_PASTE_IT}"
TEXT_CHANGED_SAID = "The posting's text has changed since this draft was written. Tailor this one first writes it again."


def no_posting(row) -> str:
    """Why a job's draft has no job to send it to, or "": "text", its posting has no text; "posting", the draft's notes say
    there's no job in it; or "changed", they said that of a text it no longer has, so only a new draft can say. No run
    writes one for the first two."""
    text = _posting_text(row)
    if not text:
        return "text"
    verdict = json.loads(row["check_result"] or "{}") if row["status"] == "needs_fix" else {}
    if verdict.get(NO_POSTING) == "text":
        return "changed"  # Blocked for want of a text it has now.
    said = verdict.get(NO_JOB)
    return "" if not said else "posting" if said["text"] == seal.value_digest(text) else "changed"


def no_posting_said(why: str, verdict: dict[str, Any]) -> str:
    """What to say of a draft for want of a job, `why` as no_posting() has it now, which may not be how `verdict`, its last
    check, found it."""
    if why != "posting":
        return NO_TEXT_SAID if why == "text" else TEXT_CHANGED_SAID
    found = verdict[NO_JOB]["said"]
    said = f"Claude found no job in this posting{f': {shorten(found, NO_JOB_SAID)}' if found else ''}".rstrip(".")
    return f"{said}. Paste the posting's text in {_PASTE_IT}"


def _posting_text(row) -> str:
    """The text a job's draft is written to: its posting's, or the copy in its folder when that's the only one."""
    text = (row["description"] or "").strip()
    return text or (checks.saved_posting(store.ROOT / row["app_folder"]) if row["app_folder"] else "")


def yours_to_judge(job: dict[str, Any]) -> bool:
    """Whether a prospect a run would judge is left to you, since none can (judge_skip)."""
    return bool(job.get("judge_skip")) and _would_judge(job)


def worth_judging(job: dict[str, Any]) -> bool:
    """Whether a run would judge this prospect, ranked as queue() ranks it: one whose firm deadline has passed isn't,
    and one paying too little for the role to bother with, or with one of your dealbreakers,
    isn't judged, unless you picked it, or added it for pay. Nor is one no run can judge (judge_skip), which would only
    keep another's place. To do counts the same ones as waiting to be judged (#527)."""
    return not job.get("judge_skip") and _would_judge(job)


def near_places(cfg: dict[str, Any], places: int) -> int:
    """How many of a run's `places` for judging are kept for jobs in your area: half, or none with `near_points` at 0."""
    return places // 2 if signals.near_points(cfg) else 0


# The most places a day kept for judging jobs outside your area: enough that a really good one is found within days, and
# few enough that it costs the ones near home little.
FAR_PLACES = 2


def far_places(places: int) -> int:
    """How many of a run's `places` for judging go to jobs outside your area while any wait (#848)."""
    return min(FAR_PLACES, places // 3)


def _near(job: dict[str, Any]) -> bool:
    return job["location_kind"] == "local"


def _far(job: dict[str, Any], cfg: dict[str, Any]) -> bool:
    """Whether a job is one you'd have to move for, so its deadline gains it less. Not with `near_points` at 0, where being
    near home counts for nothing."""
    return job["location_kind"] == score.ELSEWHERE and signals.near_points(cfg) > 0


def _close(job: dict[str, Any], cfg: dict[str, Any]) -> bool:
    """Whether a job outside your area is a close match, by the rule Prospects shows."""
    return bool((moving.worth_moving(job, job.get("description"), cfg) or {}).get("close"))


def _far_deadlines(line: list[dict[str, Any]], cfg: dict[str, Any], group: Callable[[dict[str, Any]], Any] = lambda job: None) -> list[dict[str, Any]]:
    """The line with each job outside your area that closes soon moved ahead of the ones that aren't in your area, back to the
    last that is: a deadline says when to go for a job, not that it's worth a move (#848). None leaves its `group`."""
    keyed, stretch, last = [], 0, None
    for at, job in enumerate(line):
        near, now = _near(job), group(job)
        stretch += bool(near or now != last)
        last = now
        keyed.append((stretch, not near, not (_far(job, cfg) and job["decide_soon"]), at, job))
    return [job for *_, job in sorted(keyed, key=lambda key: key[:-1])]


def judging_line(jobs, cfg: dict[str, Any], places: int) -> list[dict[str, Any]]:
    """The postings a run judges, in order, from jobs ranked as queue() ranks them: your picks, then postings you added,
    then near deadlines, then the best ones in your area, up to half the run's places, then the rest by priority. Points
    alone can't promise a local posting a place, since a fresh remote one gains more for its age (#756). Half is the
    least they get, never the most: more of them can come in by priority, and places they don't need go to the rest.
    The kept ones come straight after the first, so a run cut short still reaches them. Those that local postings leave go
    to ones naming only your town, with no state, which earn no points and would wait behind every remote one. With
    `near_points` at 0, none is kept.

    A job outside your area goes first for its deadline only among others outside it (_far_deadlines), and the one or two
    with the best scores are judged each day while any wait, whatever their priority, which falls as they age, close matches
    (moving.worth_moving) before the rest, since most far ones tie on their score. They take
    the places of the last jobs that aren't in your area, or with none, of the last ones past the share kept (#848)."""
    jobs = list(jobs)
    ahead = {job["id"]: bool(_yours(job) or (job["decide_soon"] and not _far(job, cfg))) for job in jobs}
    line = sorted(jobs, key=lambda j: (-j["priority"], not j.get("added"), not ahead[j["id"]], -j["rank"]))
    first = [job for job in line if ahead[job["id"]]]
    rest = _far_deadlines([job for job in line if not ahead[job["id"]]], cfg)
    share = near_places(cfg, places)
    kept = [job for job in rest if job["location_kind"] == "local"][:share]
    if len(kept) < share:
        kept += itertools.islice((job for job in rest if job["your_town"]), share - len(kept))
    held = {job["id"] for job in kept}
    others = [job for job in rest if job["id"] not in held][:max(0, places - len(first) - len(kept))]
    best = sorted((job for job in rest if job["location_kind"] == score.ELSEWHERE), key=lambda j: (not _close(j, cfg), -j["score"], -j["rank"]))
    far = best[:min(far_places(places), len(others))]
    held = {job["id"] for job in far}
    left = [job for job in others if job["id"] not in held]
    spare = len(left) + len(far) - len(others)  # As many of the far ones as priority alone wouldn't have brought in.
    out = {job["id"] for job in [*filter(_near, left), *itertools.filterfalse(_near, left)][len(left) - spare:]}
    return [*first, *kept, *far, *(job for job in left if job["id"] not in out)][:places]


def queue(conn, cfg: dict[str, Any], limit: int | None = None) -> dict[str, Any]:
    """What a run should work on, best first: the postings to judge and the drafts to write."""
    run_cfg = cfg["run"]
    last = discover.last_full_sweep(conn)
    ranked = _ranker(conn, cfg, last)

    # Your own picks first, then postings you added, then any whose deadline leaves just enough time to tailor, then the
    # best in your area, up to their share, then the best of the rest, of those worth_judging() keeps (judging_line). Never a
    # job you've sent, whatever its status says: a run would rewrite the folder that's the record of it.
    prospects = list(map(ranked, conn.execute("SELECT * FROM jobs WHERE status = 'new' AND applied_at IS NULL")))
    triage = judging_line(filter(worth_judging, prospects), cfg, limit or run_cfg["triage_per_day"])
    yours = sorted(filter(yours_to_judge, prospects), key=lambda j: -j["rank"])
    held = [job["id"] for job in prospects if _current(job) and dealbreakers.holds(job)]
    waiting = list(map(ranked, conn.execute("SELECT * FROM jobs WHERE status IN ('shortlisted', 'needs_fix') AND applied_at IS NULL")))
    edited = edited_by_hand(conn, waiting)
    from . import recheck  # Here, since it's built on this module.

    line, left = tailor_line(waiting, cfg, store.fix_attempts(conn), edited=edited, unchecked=recheck.waiting(conn, cfg))
    # Only the sources watched now, as the Sources tab shows them: one taken off the list keeps its last error for good.
    failing = [{key: row[key] for key in ("company", "source_key", "last_error")}
               for row in discover.watched_status(conn, cfg) if row["last_error"]]
    stuck = [job_id for job_id, why in left.items() if why == "stuck"]
    # What your dealbreakers keep from this run: prospects it won't judge, and drafts it won't write.
    held += [job_id for job_id, why in left.items() if why == "dealbreaker"]
    return {"last": last, "failing": failing, "stuck": stuck, "held": held, "to_triage": triage, "yours": yours,
            "why_held": {job["id"]: job["dealbreakers"] for job in (*prospects, *waiting) if job["id"] in set(held)},
            "edited": sorted(edited), "unchecked": sorted(job_id for job_id, why in left.items() if why == "check"),
            "to_tailor": line[:limit or run_cfg["tailor_per_day"]]}


def edited_by_hand(conn, jobs) -> set[int]:
    """The blocked drafts among these that still hold an edit you made on the dashboard (handedit), which no run writes
    over: Pyrite advises and you act, so the edit is yours to finish, or to give up with Refresh resume, which asks."""
    return {job["id"] for job in jobs if job["status"] == "needs_fix" and handedit.edited(conn, job)}


def written_last(job: dict[str, Any], run_cfg: dict[str, Any]) -> str | None:
    """Why a draft goes after the rest of the line, or None: "score", under `tailor_min_score`, which doesn't count for
    one you added (#539), or "stretch", a stretch fit. A job you picked is never last. Neither keeps a job from being
    written: it takes a place the better fits leave, so nothing Claude judged worth a try waits on you to say so."""
    if job["priority"]:
        return None
    if not job.get("added") and job["score"] < run_cfg["tailor_min_score"]:
        return "score"
    return "stretch" if job["fit"] == "stretch" else None


def tailor_line(jobs, cfg: dict[str, Any], tries: dict[int, int],
                edited: set[int] | frozenset[int] = frozenset(),
                unchecked: set[int] | frozenset[int] = frozenset()) -> tuple[list[dict[str, Any]], dict[int, str]]:
    """Every draft waiting to be written, in the order a run writes them, from jobs ranked as queue() ranks them: your
    own picks first, the latest ahead, then postings you added, then any whose deadline leaves just enough time to
    tailor, then strong fits before good or unjudged ones, as they're sent (_fit_place), then the best of the rest, with a
    far one's deadline moving it only past
    others outside your area (#848), and after all of those the ones written_last() names, in the same order among
    themselves. And why each of the others isn't in it, by id: "stuck", a draft that has failed the fact checker
    `fix_attempts` times, which takes no place until you ask for it again; "edited", a blocked draft in `edited`, one
    that still holds an edit you made by hand, which a run would write over (#569); "build", a draft whose documents
    couldn't be built, which no rewrite fixes (#406), until you ask for it again after that failure (#428); "expired", a
    firm deadline that has passed; "scam", a posting with a scam's tells, and more than one that may be ordinary
    (quality.MAYBE), which a run spends no Claude call on; "dealbreaker", one of yours under [dealbreakers]; "text", a
    posting with no text to tailor to, picked or not; "posting", one whose last draft found no job in it, until its
    text changes or you ask for it again (no_posting); or "check", a blocked draft in `unchecked`, one an update to
    the fact check may pass as it stands, which is checked again before a run spends a Claude call on
    writing it anew (#895). A job you picked is never left out for a deadline, a scam's tells or a dealbreaker, and one you
    added isn't for its deadline (#539). The daily run takes the first `tailor_per_day`, so every place it counts is one it writes.
    Tailor these now takes them all."""
    run_cfg = cfg["run"]
    fix_limit = run_cfg.get("fix_attempts", store.DEFAULT_FIX_ATTEMPTS)
    line, left = [], {}
    for job in jobs:
        if job["id"] in edited:
            left[job["id"]] = "edited"
        elif job.get("no_posting") == "text" or (job.get("no_posting") == "posting" and not (job["priority"] and not tries.get(job["id"], 0))):
            left[job["id"]] = job["no_posting"]
        elif job["status"] == "needs_fix" and tries.get(job["id"], 0) >= fix_limit:
            left[job["id"]] = "stuck"
        elif build_failed(job) and not (job["priority"] and not tries.get(job["id"], 0)):
            # Picking a job doesn't exempt it: asking for it again after the failure does, which leaves no try since.
            left[job["id"]] = "build"
        elif not _yours(job) and job["deadline_expired"]:
            left[job["id"]] = "expired"
        elif quality.sure(job.get("scam_signs") or ()) and not job["priority"]:
            left[job["id"]] = "scam"
        elif dealbreakers.holds(job):
            left[job["id"]] = "dealbreaker"
        elif job["id"] in unchecked:
            left[job["id"]] = "check"
        else:
            line.append(job)
    def ahead(j: dict[str, Any]) -> tuple[int, bool, bool, bool]:
        return -j["priority"], bool(written_last(j, run_cfg)), not j.get("added"), not (j["decide_soon"] and not (_far(j, cfg) and not _yours(j)))
    line.sort(key=lambda j: (*ahead(j), _fit_place(j), -j["rank"]))
    return _far_deadlines(line, cfg, ahead), left


# The fits a draft goes by, best first, both to be written and to be sent. One with no verdict ("") goes with the good ones: you had it
# tailored before any run judged its posting, and no verdict is no doubt about it.
SEND_FIT_ORDER = {"strong": 0, "good": 1, "": 1, "stretch": 2, "skip": 3}


def _fit_place(job: dict[str, Any]) -> int:
    return SEND_FIT_ORDER.get(job.get("fit") or "", SEND_FIT_ORDER["skip"])


def _doubt(job: dict[str, Any], name: str) -> tuple[int, str]:
    """How far a draft's posting may not be open, and why, by name: 0 and "" when it looks live. Only the marks Pyrite
    works out itself count, not what the notes say: the board may have listed it that same day. One the last board check
    didn't see is less in doubt than a possible ghost, and not at all when that check couldn't read its board."""
    if job.get("ghost_risk"):
        return 2, f"{name} may be a ghost ({job.get('ghost_reason')})"
    return (1, f"the last board check didn't see {name}") if job.get("unconfirmed") and job.get("off_its_board") else (0, "")


def send_order(jobs) -> list[dict[str, Any]]:
    """Drafts ready to send, in the order to send them, from jobs ranked as queue() ranks them (#526). Those closing
    within `decide_days`, or whose floor date has just gone by, come first, the one closing soonest first among them, so
    a deadline is never lost behind a better fit. One whose place is closed to you (place_now) goes after every other,
    however soon it closes, since you can't take the job, and before those one whose closing date has gone by
    (deadline.past). Then postings that look live before those that may not be open (_doubt, #865), so the first to send
    isn't a likely ghost. Then strong fits before good or unjudged ones before stretch, and the best
    priority first within each. The field report's "send first" is the first of these, and To do, the Ready to send column and
    its page list them in this order, so all of them name the same draft. The callers pass the drafts in different
    orders, so a tie goes to the higher score, then to the draft waiting longer, then to the older row: never to the
    order they came in."""
    def key(job: dict[str, Any]) -> tuple[bool, bool, bool, int, int, int, float, float, str, int]:
        soon = bool(job.get("decide_soon"))
        days = max(job.get("days_to_deadline") or 0, 0) if soon else 0
        return (bool(job.get("out_of_reach")), deadline.past(job), not soon, days, _doubt(job, "")[0], _fit_place(job),
                -(job.get("rank") or 0), -(job.get("score") or 0), job.get("first_seen") or "", job.get("id") or 0)
    return sorted(jobs, key=key)


# What each of priority's own points says of the job it's on, {name}, or of what its reason lists, {what}.
_POINT_SAID = (
    (re.compile(r"Preferred city (?P<what>.+)"), "{what} is a city you prefer", None),
    (re.compile(r"Preferred industry (?P<what>.+)"), "{what} is an industry you prefer", "{what} are industries you prefer"),
    (re.compile(r"Posted (?P<what>.+)"), "{name} was posted {what}", None),
    (re.compile(r"Reposted "), "{name} has been reposted or re-dated", None),
    (re.compile(r"Rare near you"), "{name} is a kind of job that's rare near you", None),
    (re.compile(r"In your area"), "{name} is in your area", None),
    (re.compile(r"Outside your area"), "{name} is outside your area", None),
    (re.compile(r"Interested in you"), "{name} has shown it's interested in you", None),
    (re.compile(r"You're interested in them"), "{name} is a company you said you're interested in", None),
    (re.compile(r"Turned down here before"), "{name} turned you down before", None),
    (re.compile(r"Pay .*-\d+$"), "{name} pays under the going rate", None),
)


def _point_said(reason: str, name: str) -> str:
    """A priority reason as a clause about the job it's on, or "" for one there are no words for."""
    for pattern, one, several in _POINT_SAID:
        if found := pattern.match(reason):
            what = _POINTS.sub("", found["what"]).strip() if "what" in pattern.groupindex else ""
            listed = what.split(", ") if several else [what]
            return (several if several and len(listed) > 1 else one).format(name=name, what=_joined(listed))
    return ""


# A priority reason ends in the points it gave, such as "Preferred city Sunnydale +10" or "Reposted 1, re-dated 0 -15".
_POINTS = re.compile(r"([+-]\d+)$")


def _signed(job: dict[str, Any], sign: str) -> list[str]:
    """The job's priority reasons that gave points of this sign, "+" or "-"."""
    return [reason for reason in job.get("freshness_reasons") or [] if (points := _POINTS.search(reason)) and points[1][0] == sign]


def _joined(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


def _closes(job: dict[str, Any]) -> str:
    """When a draft inside decide_days closes, as the reason it goes ahead: "today", "tomorrow" or "in 3 days". A floor
    date, such as a priority date, has its date rather than closing, and one gone by may close any day, unless the posting
    says it takes applications until a later one."""
    days = job.get("days_to_deadline") or 0
    if days < 0 and job.get("deadline_later"):
        first = "deadline" if job.get("deadline_put_off") else "date"
        return f"is past its {first}, though it says it takes applications until {deadline.label(job['deadline_later'])}"
    if days < 0:
        return "is past its date, so may close any day"
    when = "today" if days == 0 else "tomorrow" if days == 1 else f"in {days} days"
    return f"closes {when}" if job.get("deadline_firm", True) else f"has its date {when}"


def _fit_said(job: dict[str, Any], name: str) -> str:
    """A draft's fit as a comparison says it, by name."""
    fit = job.get("fit") or ""
    return (f"{name} has no fit yet" if not fit else f"Claude said skip {name}" if fit == "skip"
            else f"{name} is a stretch" if fit == "stretch" else f"{name} is a {fit} fit")


def _told_apart(ahead: dict[str, Any], behind: dict[str, Any]) -> tuple[str, str]:
    """What to call each of two drafts: the company, with the title where they share it, and the number where both do."""
    if ahead.get("company") != behind.get("company"):
        return str(ahead.get("company")), str(behind.get("company"))
    named = [f"{job.get('title')} at {job.get('company')}" for job in (ahead, behind)]
    if named[0] == named[1]:
        named = [f"{name} (job {job.get('id')})" for name, job in zip(named, (ahead, behind), strict=True)]
    return named[0], named[1]


# How much of a posting's place a sentence quotes. Some list dozens.
PLACE_SAID = 80


def _send_why(ahead: dict[str, Any], behind: dict[str, Any], first: bool) -> str:
    """What put `ahead` before `behind` in send_order(), the key that decided it: said on the first in line (`first`),
    against the one after it, or on any other, against the one just before it. One sentence, with what decided it before
    any figure (#635), and names rather than "its" or "this one's", which leave you to work out whose they are, through a
    translation above all (#609).
    No name is made possessive, which reads badly after one ending in s."""
    a, b = _told_apart(ahead, behind)
    lead = f"Ahead of {b}" if first else f"After {a}"
    if behind.get("out_of_reach") and not ahead.get("out_of_reach"):
        # One ahead may be outside your area too, kept for a city or an industry you'd move for.
        place = shorten(behind.get("location") or "", PLACE_SAID)
        return (f"{lead}: you'd move for {a}, not for {b} ({place})." if ahead.get("location_kind") == score.ELSEWHERE
                else f"{lead}: {b} is outside your area ({place}).")
    if deadline.past(behind) and not deadline.past(ahead):
        return f"{lead}: the deadline for {b} has passed."
    soon_a, soon_b = bool(ahead.get("decide_soon")), bool(behind.get("decide_soon"))
    if soon_a and (not soon_b or max(ahead.get("days_to_deadline") or 0, 0) < max(behind.get("days_to_deadline") or 0, 0)):
        return f"{lead}: {a} {_closes(ahead)}" + (f"; {b} {_closes(behind)}." if soon_b else ".")
    if _doubt(ahead, a)[0] < (doubt := _doubt(behind, b))[0]:
        return f"{lead}: {doubt[1]}."
    # By the order's own key: a good fit and no verdict at all go alike, so neither decides between them. A fit that
    # didn't decide isn't said, since it helps with nothing (#865).
    if _fit_place(ahead) != _fit_place(behind):
        return f"{lead}: {_fit_said(ahead, a)}, {_fit_said(behind, b)}."
    rank_a, rank_b = ahead.get("rank") or 0, behind.get("rank") or 0
    score_a, score_b = ahead.get("score") or 0, behind.get("score") or 0
    if rank_a != rank_b:
        higher = f"{lead}: {a} has the higher priority ({rank_a} to {rank_b})."
        if score_a >= score_b:
            return higher
        # The puzzle a card's Score poses: priority's own points outweigh the Score, so say the one that weighs most, of
        # those the two don't share, since one both have decides nothing between them.
        points = ([(reason, a) for reason in _signed(ahead, "+") if reason not in _signed(behind, "+")]
                  + [(reason, b) for reason in _signed(behind, "-") if reason not in _signed(ahead, "-")])
        weight = {reason: abs(int(found[1])) for reason, _ in points if (found := _POINTS.search(reason))}
        said = next(filter(None, (_point_said(*point) for point in sorted(points, key=lambda point: -weight[point[0]]))), "")
        return f"{lead}: {said} (priority {rank_a} to {rank_b})." if said else higher
    if score_a != score_b:
        return f"{lead}: the same priority; {a} has the higher Score ({score_a} to {score_b})."
    # Then the one waiting longer, then the older row, as send_order() breaks a tie.
    waited = "has waited longer" if (ahead.get("first_seen") or "") != (behind.get("first_seen") or "") else "was added first"
    return f"{lead}: the same priority and Score; {a} {waited}."


def send_reasons(ordered: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each draft in send_order() with `send_why`, what decided its place (#548): the first against the second, every
    other one against the one just before it. Empty for a draft alone, which has no place to explain. Send goes by fit,
    then Priority, which is the Score plus points for a fresh posting and your preferred places and industries, so a
    Score 70 draft can go before a Score 75 one: the reason then names the points that put it there. It explains the
    order and never changes it."""
    for at, job in enumerate(ordered):
        if len(ordered) < 2:
            job["send_why"] = ""
        else:
            job["send_why"] = _send_why(job, ordered[1], True) if at == 0 else _send_why(ordered[at - 1], job, False)
    return ordered


def worth_a_look(job: dict[str, Any]) -> int:
    """How many of the assay's warnings a ready draft has, as its panel lists under Worth a look: what a list of drafts to
    send marks it with, so a warned draft doesn't look like any other (#582). Nothing about passing changes."""
    if job["status"] != "ready":
        return 0
    return len((job.get("check_result") or {}).get("warnings") or [])


def read_first(warned: int) -> str:
    """What the draft to send first says beside its name when the assay left warnings on it (#602), the same on To do and
    in the field report. The warnings don't change the order, since one can be a false alarm. Empty with none."""
    return f"(read its {warned} thing{'' if warned == 1 else 's'} worth a look first)" if warned else ""


def fit_disagreement(job: dict[str, Any], run_cfg: dict[str, Any]) -> str:
    """One line when Score and Fit fall far apart (#554), naming Claude's reason; empty when they don't. Score measures
    the posting against what you asked for in search.toml, Fit is Claude's read of your record against the posting, so
    neither overrides the other and this changes neither. A high Score is in the upper half of the scores from
    `tailor_min_score` to 100, and a low one is under `tailor_min_score`. A high Score with a stretch
    or a skip disagrees, and so does a low Score with a strong fit."""
    fit, score = job.get("fit"), job.get("score") or 0
    floor = run_cfg.get("tailor_min_score") or 0
    reason = (job.get("fit_reason") or "").strip().rstrip(".") if job.get("fit_reason") != store.REASON_HELD else ""
    because = f": {reason}." if reason else "."
    if score >= (floor + 100) / 2 and fit in ("stretch", "skip"):
        claude = "Claude calls it a stretch" if fit == "stretch" else "Claude says skip it"
        return f"Scores high on what you asked for ({score}), but {claude}{because}"
    if score < floor and fit == "strong":
        return f"Scores low on what you asked for ({score}, under your mark of {floor}), but Claude calls it a strong fit{because}"
    return ""


def changed_since_check(job: dict[str, Any], cfg: dict[str, Any], root: Path) -> list[str]:
    """Files that changed after the assay passed a draft you haven't sent, so the pass no longer covers them. The fact
    bank and the [guard] rules count too: a pass against a fact since taken back says nothing now. Such a draft is one
    to check again, not one to send."""
    result = job["check_result"] or {}
    checked = result.get("checked")
    if job["status"] != "ready" or not job["app_folder"]:
        return []
    changed = checks.changed_since(root / job["app_folder"], checked) + checks.sources_changed(cfg, result.get("checked_sources")) if checked else []
    if checked:
        changed += checks.posting_changed(root / job["app_folder"], result)
        changed += checks.renamed_said(checks.renamed(root / job["app_folder"], cfg, result, job))
    # A pass from before its sources were recorded can't show that one changed, and no draft is ready while one can't be read (#767).
    return changed + [rel for rel in store.unread_sources(cfg) if rel not in changed]


def changed_said(changed: list[str]) -> str:
    """What changed_since_check() found, in a sentence, for To do, the panel and the Ready to send page: the checker's own
    update is no change to a file of yours, so it's said as what it is (#705), and so is a month gone by."""
    files = [name for name in changed if name not in checks.OF_THE_CHECK]
    named = " and ".join(part for part in (", ".join(files[:-1]), *files[-1:]) if part)
    if len(files) == len(changed):
        return f"{named} changed after the assay passed it." if files else ""
    updated = "The assay was updated since it passed this." if checks.CHECKER_KEY in changed else "The assay passed this in an earlier month."
    return f"{updated} {named} changed after that pass." if files else updated


def ranked_now(conn, cfg: dict[str, Any], job_id: int) -> dict[str, Any]:
    """One job as a run ranks it now, whatever its status, which is what its markings are read from."""
    return _ranker(conn, cfg, discover.last_full_sweep(conn))(get_job(conn, job_id))


def ready_to_send(conn, cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """Every draft that can go now, in send_order(): ready, never sent, its posting still up, and its pass still
    covering its files. What the run wrote today and what earlier runs left waiting alike."""
    ranked = _ranker(conn, cfg, discover.last_full_sweep(conn))
    rows = conn.execute("SELECT * FROM jobs WHERE status = 'ready' AND applied_at IS NULL AND posting_closed_at IS NULL")
    jobs = [ranked(row) for row in rows]
    return send_order(job for job in jobs if not changed_since_check(job, cfg, store.ROOT))


# A build that failed on a line of the draft itself, as the builder names one: a rewrite can fix that. Also one recorded
# before the file's name was kept, cut somewhere in it, such as "...md: " (#428).
DRAFT_LINE = re.compile(r"Build failed: (?:(?:resume|cover-letter)\.md|\.\.\.(?:[\w-]*\.)?md): ")
# A build the PDF converter failed, LibreOffice or Word, or whose documents couldn't replace the ones there, as the
# builder and finish_job say it: not the draft's doing.
CONVERTER = re.compile(r"Build failed: (?:Making the PDF|making the documents took)")
# Where the builder's own message starts in what it printed: a line of a draft, the converter, or a PDF that won't read.
BUILDER_SAYS = re.compile(r"(?m)^(?:(?:resume|cover-letter)\.md: |Making the PDF |[^\n]*?\.pdf would not parse)")
BUILD_SAID = 300
NO_JOB_SAID = 240  # As much of why there's no job in a posting as a block quotes from the notes.


def build_said(said: str) -> str:
    """What a failed build said, short enough to show. The builder's own message is kept from its start, which names the
    file or the converter, and its end, cutting the middle; anything else, such as a traceback, keeps only its end."""
    own = list(BUILDER_SAYS.finditer(said))
    if not own:
        return said if len(said) <= BUILD_SAID else "..." + said[-BUILD_SAID:]
    said = said[own[-1].start():]
    half = BUILD_SAID // 2
    return said if len(said) <= BUILD_SAID else f"{said[:half].rstrip()} ... {said[-half:].lstrip()}"


def _build_errors(job) -> list[str]:
    result = job["check_result"] or {}
    if job["status"] != "needs_fix":
        return []
    return [str(error) for error in result.get("errors") or []
            if str(error).startswith("Build failed") and not DRAFT_LINE.match(str(error))]


def build_failed(job) -> bool:
    """Whether a draft failed because its documents couldn't be built, such as a PDF that wouldn't read back or a converter
    that hung. Claude rewriting it again can't fix that, so the daily run leaves it until you check it again."""
    return bool(_build_errors(job))


def build_trouble(job) -> str | None:
    """Why a draft's documents couldn't be built, when they couldn't: "converter", LibreOffice or Word failed or hung,
    or a document there is open and couldn't be replaced, which nothing in the draft fixes; or "document", the PDF was made but
    didn't read back as it should, or the draft changed while it was made."""
    errors = _build_errors(job)
    if not errors:
        return None
    return "converter" if any(CONVERTER.match(error) for error in errors) else "document"


# What a job board supplied, as opposed to what you or the filters added.
BOARD_FIELDS = ("title", "location", "workplace", "comp", "url", "posted_at", "first_posted_at")


# How the note on a pass by a judging run begins.
JUDGED_SKIP = "Triage: "


def apply_triage(conn, job_id: int, fit: str, reason: str, advice: dict[str, Any] | None = None, held: str = "") -> None:
    """Record a verdict on a posting that's still being weighed. Skip passes on it, and anything else shortlists it.

    `advice` is what the judging run said of a stretch's gap and the honest material for it (stretch.py). Any other
    verdict, or one given without it, clears what an earlier verdict left. `held` is why the reason can't be shown
    (stretch.reason_held): the verdict stands without it, here and on the timeline."""
    job = get_job(conn, job_id)
    if job["status"] not in ("new", "shortlisted", "needs_fix", "passed"):
        # A wrong id must not close out a job you've applied to.
        raise ValueError(f"{job_id} {job['company']} - {job['title']} is already {job['status'].replace('_', ' ')}, so triage left it alone.")
    if job["applied_at"]:
        # Sent once, it stays sent, whatever its status was set back to since.
        raise ValueError(f"{job_id} {job['company']} - {job['title']} was sent on {store.day_applied(job)}, so triage left it alone.")
    kept = json.dumps(advice) if advice and fit == "stretch" else ""
    conn.execute("UPDATE jobs SET fit = ?, fit_reason = ?, reason_held = ?, fit_advice = ? WHERE id = ?",
                 (fit, "" if held else reason, held or None, kept, job_id))
    reason = store.REASON_HELD if held else reason
    if fit == "skip":
        set_status(conn, job_id, "passed", f"{JUDGED_SKIP}{reason}")
    elif job["status"] == "new":
        set_status(conn, job_id, "shortlisted", f"Triage {fit}: {reason}")


def text_read(job) -> str:
    """A hash of the posting text a run is about to write from, for finish_job's `read`."""
    return seal.value_digest(_posting_text(job))


def write_posting(folder: Path, job, overwrite: bool = True) -> None:
    path = folder / "posting.md"
    if overwrite or not path.exists():
        path.write_text(
            f"# {job['company']}: {job['title']}\n\n"
            f"- **Link:** {job['url']}\n- **Location:** {job['location']}\n- **Saved:** {date.today()}\n\n"
            f"{job['description']}\n",
            encoding="utf-8",
        )


def ensure_folder(conn, job_id: int) -> str:
    """The job's application folder, relative to the workspace. Made on first use, with a copy of the posting, since postings vanish."""
    job = get_job(conn, job_id)
    from . import tidy  # Here, since it asks what's going, and through that this module.

    if job["app_folder"]:
        if not (store.ROOT / job["app_folder"]).is_dir():
            tidy.heal_quietly(conn)  # Moved, and an older database put back since.
        return get_job(conn, job_id)["app_folder"]
    month = date.today().strftime("%Y-%m")
    base = f"{month}-{slug(job['company'], 3)}-{slug(job['title'])}"
    # A name no folder has in any place, since a tidy finds a folder it was stopped moving by its name (tidy.heal).
    folder = store.ROOT / tidy.first_place(conn, job, store.load_config()) / places.free_name(store.ROOT, base)
    folder.mkdir(parents=True)
    write_posting(folder, job)
    rel = folder.relative_to(store.ROOT).as_posix()
    conn.execute("UPDATE jobs SET app_folder = ? WHERE id = ?", (rel, job_id))
    conn.commit()
    return rel


def _build(source: Path, name: str, author: str, paper: str = "letter", letter: tuple[Path, str] | None = None) -> str:
    """Build a resume, and its cover letter with it when there is one: Word's first PDF export in a process is the slow one."""
    cmd = [sys.executable, str(BUILD), str(source), "--name", name, "--author", author, "--paper", paper]
    if letter:
        cmd += ["--letter-source", str(letter[0]), "--letter-name", letter[1]]
    # A stuck PDF export, such as Word waiting on a dialog nobody can see, must not hang a run for good.
    return subprocess.run(cmd, capture_output=True, text=True, check=True, cwd=store.ROOT, timeout=BUILD_TIMEOUT_SECONDS,
                          creationflags=NO_WINDOW).stdout.strip()


def _put_aside(folder: Path, names: list[str], current: tuple[str, ...] = ()) -> list[str]:
    """Move documents built under an older name into the folder's superseded/, now that the new ones are built. They
    are kept, never deleted, and one already there under the same name isn't written over. Returns what was moved; a
    file that can't be moved stays, and the check after the build says so.

    Where names differ only in case, as Windows reads them, the build wrote the new document over the old one, which
    keeps the old spelling: that file is the new document, so it takes the new name instead."""
    moved = []
    for name in names:
        path = folder / name
        if not path.is_file():
            continue
        same = [new for stem in current if (new := folder / f"{stem}{path.suffix}").exists() and _same_file(path, new)]
        if same:
            try:
                path.rename(same[0])
            except OSError:
                pass
            continue
        aside = folder / checks.SUPERSEDED_FOLDER
        target, number = aside / name, 2
        while target.exists():
            target, number = aside / f"{path.stem} ({number}){path.suffix}", number + 1
        try:
            aside.mkdir(exist_ok=True)
            path.rename(target)
        except OSError:
            continue
        moved.append(name)
    return moved


def _same_file(one: Path, other: Path) -> bool:
    try:
        return one.samefile(other)
    except OSError:
        return False


def built_now(folder: Path) -> list[Path]:
    """The documents built from the drafts that are in the folder now."""
    return [path for path in sorted(folder.iterdir()) if path.is_file() and checks._built(path)] if folder.is_dir() else []


def keep_draft(folder: Path, names: Iterable[str]) -> tuple[list[Path], dict[Path, bytes]]:
    """The files a run may change, and the bytes of those there now: the drafts it writes, by name, and the documents
    built from them. A rewrite that passed the text checks was built, so its PDF, one too long for the page say, would
    otherwise be left behind and judged with the draft put back. A file under a name finish never gives is yours, and no
    run changes it."""
    files = [folder / name for name in names] + [path for path in built_now(folder) if store.SENT_BUILD.search(path.stem)]
    return files, {path: path.read_bytes() for path in files if path.exists()}


def differs(path: Path, was: bytes | None) -> bool:
    """Whether a file isn't as it was, or, held open by another program, can't be told to be."""
    try:
        return (path.read_bytes() if path.exists() else None) != was
    except OSError:
        return True


def _restore(path: Path, was: bytes | None) -> None:
    if was is None:
        path.unlink(missing_ok=True)
    else:
        util.write_bytes_atomic(path, was)  # Cut short by a full disk, it would be the only copy lost (#748).


def put_back(files: list[Path], kept: dict[Path, bytes], documents: tuple[str, ...] = ()) -> list[str]:
    """The files as they were before a run, with any the run added taken away again, and any it built since under the
    names in `documents`, which document_names() gives. Any other document there is one you added, so it stays. Only a
    file that differs is written: on Windows a PDF you have open can't be, and mostly it's the same one (#748). One that
    can't be written stays whole and doesn't keep the rest from going back. Returns the names of those."""
    added = [path for folder in {path.parent for path in files} for path in built_now(folder) if path.stem in documents]
    refused = []
    for path in dict.fromkeys([*files, *added]):
        if differs(path, kept.get(path)):
            try:
                _restore(path, kept.get(path))
            except OSError:
                refused.append(path.name)
    return refused


def not_put_back(refused: list[str]) -> str:
    """What to say of the files put_back() couldn't, as a sentence after the others, or "" when all went back."""
    names = " and ".join(refused)
    return f" {names} couldn't be put back, though, so look the draft over: another program may have it open." if refused else ""


# What a verdict was given on besides the files, the sources and the checker, which not_covered() compares.
JUDGED_BY = ("company", "title", "description", "source_key", "source_id", "app_folder")


# Under this, a blocked verdict keeps what it was given on: the draft's files and built documents, the sources, rules and
# checker, and the posting (#895). It's apart from a pass's `checked` and `checked_sources`, which say a draft may be sent.
JUDGED_ON = "judged_on"


# In a block for want of a job to tailor to, which of no_posting()'s reasons it was.
NO_POSTING = "no_posting"
# And, when the draft's notes say there's none, what they say and a hash of the text they say it of.
NO_JOB = "no_job"


def _no_job_in(job, folder: Path, read: str = "") -> dict[str, Any] | None:
    """The verdict on a draft whose posting holds no job, by its text or by what the draft's own notes say of it, or None.
    Whatever else the draft says, there's nothing to send it to, so nothing more is checked or built. What the notes said at
    the last check is still about the text it was then, unless a run has just written the draft: then it's about the text that run `read`."""
    notes = folder / "notes.md"
    found = deadline.no_job(notes.read_text(encoding="utf-8", errors="replace")) if notes.is_file() else None
    text = _posting_text(job)
    if text and found is None:
        return None
    report: dict[str, Any] = {"ok": False, "errors": [], "warnings": [], "overlap": None, NO_POSTING: "text"}
    if found is not None:
        now = seal.value_digest(text)
        before = json.loads(job["check_result"] or "{}").get(NO_JOB) or {}
        report[NO_JOB] = before if before.get("said") == found and not read else {"text": read or now, "said": found}
        if text:
            report[NO_POSTING] = "posting" if report[NO_JOB]["text"] == now else "changed"
    report["errors"] = [no_posting_said(report[NO_POSTING], report)]
    return report


def note_no_job(folder: Path, report: dict[str, Any]) -> None:
    """Open a draft's notes with what a rewrite that's been thrown away found, that its posting holds no job, so every later
    check of the draft that's back reads it. The rest of the notes stays as it is."""
    path = folder / "notes.md"
    notes = (path.read_bytes() if path.exists() else b"").removeprefix(codecs.BOM_UTF8)
    if deadline.no_job(notes.decode("utf-8", errors="replace")) is None:
        end = b"\r\n" if b"\r\n" in notes else b"\n"
        line = f"- **No job in this posting:** {report[NO_JOB]['said']}".rstrip().encode("utf-8")
        util.write_bytes_atomic(path, line + end + (end + notes if notes else b""))


def forget_no_job(folder: Path) -> bool:
    """Take the line that says the posting holds no job out of a draft's notes, once you've written the draft to the text it
    has now (#944), as a new draft leaves it out. True when one was there. The rest of the notes stays as it is."""
    path = folder / "notes.md"
    rows = path.read_bytes().splitlines(keepends=True) if path.is_file() else []
    kept = [row for row in rows if deadline.no_job(row.removeprefix(codecs.BOM_UTF8).decode("utf-8", errors="replace")) is None]
    if len(kept) == len(rows):
        return False
    util.write_bytes_atomic(path, b"".join(kept))
    return True


def posting_digest(job) -> str:
    """A hash of what a verdict reads of a job besides its folder and the sources."""
    posting = checks.posting_text(job, store.ROOT / job["app_folder"])
    # The folder as it was first made: one that's been tidied into another place is the same draft.
    judged = {**{key: job[key] or "" for key in JUDGED_BY}, "app_folder": places.as_first_made(job["app_folder"] or "")}
    return seal.value_digest([judged[key] for key in JUDGED_BY if key != "description"] + [posting])


def _judged_on(cfg: dict[str, Any], job) -> dict[str, Any]:
    """What a check of a draft is about to read, for JUDGED_ON. Taken before the check, so a file saved while it runs shows
    as changed since, rather than as one the check read."""
    folder = store.ROOT / job["app_folder"]
    sources = checks.source_fingerprints(cfg)
    if checks.review_called_for(job["title"], checks.posting_text(job, folder)):
        items = aiusage.fact_items(cfg, store.ROOT)
        if items:
            sources[checks.AI_REVIEW_KEY] = aiusage.lines_digest(items)
    return {"files": _files_now(folder), "sources": sources, "posting": posting_digest(job), **_posting_read(folder)}


def _posting_read(folder: Path) -> dict[str, str]:
    """posting.md as a check is about to read it, as a pass keeps it: apart from the posting_digest, so that a block from before
    this, which has none, is still told from one whose posting changed."""
    try:
        found = checks.posting_print(checks.saved_posting(folder))
    except OSError:
        found = ""
    return {checks.WRITTEN_FROM: found} if found else {}


def _files_now(folder: Path, drafts: bool = True) -> dict[str, str]:
    """The hash of each document built in a draft's folder, and of each draft too unless `drafts` is False."""
    names = [path.name for path in folder.iterdir() if path.is_file() and checks._built(path)] if folder.is_dir() else []
    prints = {name: seal.file_digest(folder / name) for name in [*(checks.DRAFT_LABELS if drafts else ()), *names]}
    return {name: found for name, found in prints.items() if found}


def judge_put_back(conn, cfg: dict[str, Any], job_id: int, was, read: str = "") -> dict[str, Any]:
    """The verdict on a draft just put back. `was` is the job's row from before the run. When it had passed, and every
    file, source and rule is as that pass covered it, the pass is still the verdict, so it comes back as it was and
    nothing is built again (#748). Anything else is checked and built like any draft, though not as a try at it."""
    job = get_job(conn, job_id)
    folder = store.ROOT / job["app_folder"]
    report = json.loads(was["check_result"] or "{}")
    if (not job["applied_at"] and report.get("checked_sources") and all(job[key] == was[key] for key in JUDGED_BY)
            and not checks.not_covered(folder, cfg, report, job) and not checks.old_names(folder, cfg, job["company"])
            and not _no_job_in(job, folder)):
        return report if _keep_verdict(conn, job_id, folder, report) else _frozen(get_job(conn, job_id))
    return finish_job(conn, cfg, job_id, count_try=False, read=read)


def polish_undone(why: str, what: str, back: dict[str, Any], refused: list[str]) -> str:
    """What the timeline says of a pass to clear warnings that wasn't kept, for `why`, with `back`, the verdict on the
    draft or rewrite that passed before it, now it's been put back, all but the files put_back() `refused`."""
    if refused:
        blocked = "" if back["ok"] else f" What's there is blocked: {'; '.join(back['errors'])}"
        return (f"A pass to clear the assay's warnings {why}, and the {what} that passed isn't back as it was."
                f"{not_put_back(refused)}{blocked}")[:store.FINDINGS_KEPT]
    said = (f"so the {what} {store.PUT_BACK}." if back["ok"]
            else f"and the {what} that passed can't be made ready again yet: {'; '.join(back['errors'])}")
    return f"A pass to clear the assay's warnings {why}, {said}"[:store.FINDINGS_KEPT]


# What the timeline says of a draft that passed once it was written.
TAILORED = "Tailored and passed the assay"


def collect_files(folder: Path) -> list[str]:
    wanted = [p for p in sorted(folder.iterdir()) if p.suffix in (".pdf", ".docx", ".txt", ".md")]
    # Forward slashes on every system, since the dashboard builds its document links from these.
    return [p.relative_to(store.ROOT).as_posix() for p in wanted]


def finish_job(conn, cfg: dict[str, Any], job_id: int, say_building: bool = False, count_try: bool = True,
               passed: str = TAILORED, undecided: bool = False, read: str = "") -> dict[str, Any]:
    """Check a job's draft with the full assay and build it if it passes, recording the verdict. With `count_try` False,
    a draft already blocked that still fails stays blocked without its failure counting as one of the daily run's tries,
    as when you confirm one of its lines as honest: that's no attempt at the draft. `passed` is what the timeline says of
    a pass that makes the draft ready. `undecided` is a try at a draft whose run hasn't ended: it tries again or puts back
    the draft that passed, so one that's ready stays so, with its pass, if the try fails. `read` is the text_read() a run has
    just written the draft from, since you may paste the posting in while it writes. The caller holds the draft (drafthold),
    so nothing else writes it or keeps it as sent while it's built (#645)."""
    job = get_job(conn, job_id)
    folder = store.ROOT / job["app_folder"]

    if job["applied_at"]:
        # Sent documents are a record. Rebuilding them would replace what the company has with something else.
        return _frozen(job)

    # Check the text first: nothing confidential should be built into a .docx, even briefly.
    # A document left under an older name doesn't stop the build that replaces it.
    judged = _judged_on(cfg, job)
    report = _no_job_in(job, folder, read) or checks.check_application(
        folder, cfg, job["company"], job["title"], job["description"], job["source_key"], job["source_id"], rebuilding=True, sent=False,
        location=store.places_listed(conn, job))
    if report["ok"]:
        names, author = document_names(cfg, job["company"]), cfg["candidate"]["name"]
        paper = cfg.get("documents", {}).get("paper", "letter")
        letter = folder / "cover-letter.md"
        if say_building:
            # Word's first PDF export in a process takes most of a minute, which looks like a hang with nothing said.
            print("Building the documents. With Word, the first PDF takes most of a minute.", file=sys.stderr, flush=True)
        try:
            built = _build(folder / "resume.md", names[0], author, paper, (letter, names[1]) if letter.exists() else None)
            if built:
                # The files it made, beside the note above. Stdout is left to the verdict, which `finish --json` prints alone.
                print(built, file=sys.stderr)
        except subprocess.CalledProcessError as err:
            report["ok"] = False
            report.pop("superseded", None)  # Nothing was built, so nothing was put aside.
            # The builder's own message, or a traceback's end: its first lines say only where it started.
            said = BUILD_NOISE.sub("", err.stderr or err.stdout or "").strip()
            report["errors"].append(f"Build failed: {build_said(said)}")
        except subprocess.TimeoutExpired:
            report["ok"] = False
            report.pop("superseded", None)
            report["errors"].append(f"Build failed: making the documents took over {BUILD_TIMEOUT_SECONDS // 60} minutes, so it was stopped.")
        else:
            moved = _put_aside(folder, report.get("superseded") or [], names)
            if moved:
                log_event(conn, job_id, "superseded", f"Built under the new name, so the documents under the old one went into "
                          f"{checks.SUPERSEDED_FOLDER}/: {', '.join(moved)}.")
            # Page counts only exist once the PDFs do.
            report = edited_since(report, checks.check_application(folder, cfg, job["company"], job["title"], job["description"],
                                                                   job["source_key"], job["source_id"], sent=False, location=store.places_listed(conn, job)))
        # The build may have written the documents again, and those are its own, not an edit of yours.
        judged["files"] = {name: found for name, found in judged["files"].items() if name in checks.DRAFT_LABELS} | _files_now(folder, drafts=False)
    count_try = count_try and report.get(NO_POSTING) != "changed"  # Nothing has been tried on the text as it is.
    if not _keep_verdict(conn, job_id, folder, report, count_try, judged=judged, passed=passed, cfg=cfg, undecided=undecided):
        return _frozen(get_job(conn, job_id))
    return report


def edited_since(before: dict[str, Any], report: dict[str, Any]) -> dict[str, Any]:
    """`report`, the check after a build, held to the text that was built: `before` is the check that passed that text. A
    draft saved outside Pyrite in between passes as it is now, beside documents that say what it said then (#745)."""
    changed = [name for name in checks.DRAFT_LABELS if report["ok"] and report["checked"].get(name) != before["checked"].get(name)]
    if not changed:
        return report
    return {**{key: value for key, value in report.items() if key not in ("checked", "checked_sources")}, "ok": False, "errors": [
        f"Build failed: {' and '.join(changed)} changed while the documents were being built, so they may not say what it "
        "says now. Check again to build them from it."]}


def _frozen(job) -> dict[str, Any]:
    return {"ok": False, "warnings": [], "overlap": None, "errors": [
        f"Applied on {store.day_applied(job)}, so this job's documents are frozen and won't be rebuilt. "
        "A new application is a new job with its own folder."]}


def _keep_verdict(conn, job_id: int, folder: Path, report: dict[str, Any], count_try: bool = True,
                  still: Callable[[Any], bool] = lambda job: True, judged: dict[str, Any] | None = None,
                  passed: str = TAILORED, cfg: dict[str, Any] | None = None, undecided: bool = False) -> bool:
    """Record a check's verdict, with when it was made, and move the job to match: a pass makes a draft ready, and a
    draft that was ready and no longer passes isn't. A blocked draft that fails again logs one more failed try
    (store.fix_attempts), unless `count_try` is False. A block keeps what it was given on, `judged`, so an update to the
    fact check can tell which blocked drafts are as they were (recheck.py), and `passed` is what the timeline says of a pass.

    The job is read again first, since a build takes most of a minute with Word: one recorded as sent meanwhile isn't
    moved and keeps the verdict it was sent with (#645), and nor is one `still` says no to. `cfg` is given for a check just
    made, not for a verdict put back. Of an `undecided` block of a ready draft (finish_job), only the terms are logged.
    Returns whether it was kept."""
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if not job or job["applied_at"] or not still(job):
        conn.rollback()
        return False
    status = job["status"]
    # A pass carries the hashes of what it read, under "checked" and "checked_sources", so a later change shows, and
    # every verdict when it was made. One that comes back with the draft it was given on keeps its own (judge_put_back).
    report["checked_at"] = report.get("checked_at") or store.now()
    if cfg is not None:
        # And with every company and title the job was checked for, so that checking again after it was renamed doesn't
        # settle a letter to the old name, nor does a rewrite that's taken back, or an earlier letter put back (#782).
        named = report.get(checks.NAMED) or []
        before = (json.loads(job["check_result"] or "null") or {}).get(checks.NAMED) or []
        if before:
            report[checks.NAMED] = [*(pair for pair in before if pair not in named), *named]
    if undecided and status == "ready" and not report["ok"]:
        report[JUDGED_ON] = judged  # Whole, for keepdraft.stands() to keep if the run leaves this text in place after all.
        blocked.record(conn, job_id, report)
        conn.commit()
        return True
    kept = {**report, JUDGED_ON: judged} if judged and not report["ok"] else report
    conn.execute(
        "UPDATE jobs SET check_result = ?, files = ? WHERE id = ?",
        (json.dumps(kept), json.dumps(collect_files(folder)), job_id),
    )
    # The result above is replaced by the next check, so what it blocked is logged where a retry can't overwrite it.
    blocked.record(conn, job_id, report)
    keep_sources(conn, sources_of(kept))
    if report["ok"]:
        if status in ("new", "shortlisted", "needs_fix"):
            set_status(conn, job_id, "ready", passed)
        with contextlib.suppress(OSError):  # Left there, it only holds the next check to more.
            (folder / checks.POSTING_BEFORE).unlink(missing_ok=True)
    elif status == "needs_fix" and not count_try:
        pass  # Still blocked, for what the new verdict says, with no try used.
    elif status in ("new", "shortlisted", "needs_fix", "ready"):
        # Ready means the draft on disk passes. One that was ready and no longer passes isn't.
        set_status(conn, job_id, "needs_fix", "; ".join(report["errors"])[:store.FINDINGS_KEPT])
    conn.commit()
    return True


# The sources that lines are only ever added to by a save that approves something, a fact or a term, each with where `meta`
# keeps the text an unsent draft's verdict was given against, by its hash. So an edit to one can be told from lines only
# added to it (recheck.py).
TERMS_FILE = "profile/approved-terms.txt"
FACTS_CHECKED = "facts_checked:"
ADDED_TO = {checks.FACTS_FILE: FACTS_CHECKED, TERMS_FILE: "terms_checked:"}


def sources_of(report: dict[str, Any]) -> dict[str, Any]:
    """The hashes of what a verdict was judged against: a pass's, or a block's (JUDGED_ON), or {} for one from before
    either kept them."""
    return report.get("checked_sources") or (report.get(JUDGED_ON) or {}).get("sources") or {}


def keep_sources(conn, prints: dict[str, Any]) -> None:
    """Keep the text of each ADDED_TO source that's still the one with its hash in `prints`, and drop those no unsent
    draft's verdict is of any more."""
    kept = []
    for rel, prefix in ADDED_TO.items():
        digest = prints.get(rel)
        if digest and source_checked(conn, rel, digest) is None:
            try:
                text = (checks.ROOT / rel).read_bytes()
                if seal.digest(text) == digest:
                    store.set_meta(conn, prefix + digest, text.decode("utf-8"))
            except (OSError, UnicodeDecodeError):
                pass
        kept.append([key for (key,) in conn.execute("SELECT key FROM meta WHERE key LIKE ?", (prefix + "%",))])
    if any(len(keys) > 1 for keys in kept):
        verdicts = [sources_of(json.loads(result)) for (result,) in
                    conn.execute("SELECT check_result FROM jobs WHERE applied_at IS NULL AND check_result != ''")]
        used = {prefix + str(found.get(rel)) for found in verdicts for rel, prefix in ADDED_TO.items()}
        conn.executemany("DELETE FROM meta WHERE key = ?", [(key,) for keys in kept for key in keys if key not in used])


def source_checked(conn, rel: str, digest: str) -> bytes | None:
    text = store.get_meta(conn, ADDED_TO[rel] + digest)
    return text.encode("utf-8") if text is not None else None


def added_only(before: bytes | None, after: bytes | None) -> bool:
    """Whether `after` is `before` with lines added and none changed or taken out, line endings and the byte-order mark
    some editors add aside. A file that
    wasn't there had no lines; one that isn't there now, or isn't UTF-8 text, wasn't only added to."""
    if after is None:
        return False
    try:
        old = before.decode("utf-8-sig").splitlines() if before is not None else []
        new = after.decode("utf-8-sig").splitlines()
    except UnicodeDecodeError:
        return False
    # Each old line found in the new text in order, each new line used once: the old text is a subsequence of the new.
    rest = iter(new)
    return len(new) > len(old) and all(any(line == other for other in rest) for line in old)


def check_ready_again(conn, cfg: dict[str, Any], row) -> dict[str, Any] | None:
    """Judge a ready draft again with the full assay, as `row` read it from `jobs`, and keep the new verdict: it stays ready
    only by passing. Nothing is built, since none of its own files changed. Returns the report, or None when the job isn't
    as it was read: one sent, checked again or taken by a run meanwhile has a verdict of its own. What a run that was killed
    left of the draft goes back first, since it would take its earlier verdict with it later, and a draft it can't go back
    to yet isn't judged."""
    from . import keepdraft  # Here, since it's built on this module.

    if not keepdraft.mend(conn, row["id"]):
        return None
    folder = store.ROOT / row["app_folder"]
    judged = _judged_on(cfg, row)
    report = _no_job_in(row, folder) or checks.check_application(
        folder, cfg, row["company"], row["title"], row["description"], row["source_key"], row["source_id"], sent=False,
        location=store.places_listed(conn, row))

    def as_read(now) -> bool:
        return not drafthold.holder(conn, row["id"]) and (now["status"], now["check_result"]) == (row["status"], row["check_result"])
    return report if _keep_verdict(conn, row["id"], folder, report, still=as_read, judged=judged, cfg=cfg) else None


def recheck_after_facts(conn, cfg: dict[str, Any], before: bytes | None, source: str = checks.FACTS_FILE,
                        seconds: float | None = None) -> dict[str, Any] | None:
    """After a change to facts.md that only added lines, such as a line you confirmed as honest (#525) or a new fact,
    check each ready draft again whose pass that change alone took away. None when facts.md wasn't only added to.
    `source` names another approved source changed that way, such as approved-terms.txt for a term you approved. With
    `seconds`, no draft is begun after that long, and `left` says how many weren't, for recheck.hand_over (#813).

    A pass records the hash of the fact bank it was judged against, so any change to facts.md, a confirmation of a line
    in another draft included, stops it vouching for a draft. Rather than mark every ready draft "Changed since checked"
    for a confirmation that can't change their verdict, this runs the full assay on each again, against the sources as
    they are now, and keeps the new verdict: a draft stays ready only by passing it, and one that doesn't goes back to
    blocked, as Check again would leave it. Nothing is rebuilt, since none of its own files changed.

    Only a draft whose pass was current until this change, or until an update to the check or a new month just before it (#900), is
    checked: one passed against `before`, the fact bank as it was, with nothing else changed since, neither its files, the
    other sources nor the [guard] rules. Any other is left marked, as is every ready draft after an edit or a removal in
    facts.md: those are for you to look at."""
    path = checks.ROOT / source
    try:
        after = path.read_bytes() if path.exists() else None
    except OSError:
        return None
    if not added_only(before, after):
        return None
    was = seal.digest(before) if before is not None else "missing"
    found: dict[str, Any] = {"checked": 0, "dropped": []}
    begun = time.monotonic()
    rows = conn.execute("SELECT * FROM jobs WHERE status = 'ready' AND applied_at IS NULL AND app_folder IS NOT NULL").fetchall()
    for row in rows:
        if drafthold.holder(conn, row["id"]):
            continue  # Being written now, and judged by that run when it's done (#616).
        result = json.loads(row["check_result"]) if row["check_result"] else {}
        checked, recorded = result.get("checked"), result.get("checked_sources")
        if not result.get("ok") or not checked or not recorded or recorded.get(source) != was:
            continue
        folder = store.ROOT / row["app_folder"]
        if not folder.is_dir() or checks.changed_since(folder, checked) or checks.posting_changed(folder, result) \
                or set(checks.sources_changed(cfg, recorded)) - checks.OF_THE_CHECK != {source}:
            continue
        if seconds is not None and found["checked"] and time.monotonic() - begun >= seconds:
            found["left"] = found.get("left", 0) + 1
            continue
        report = check_ready_again(conn, cfg, row)
        if report is None:
            continue
        found["checked"] += 1
        if not report["ok"]:
            found["dropped"].append(row["id"])
    return found
