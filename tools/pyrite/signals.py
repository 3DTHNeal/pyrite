"""Pyrite's own read of a posting beyond its score: when it closes, what it pays, what it asks that nobody could have,
and how rare a role like it is where you live. All plain code, worked out afresh each time a job is shown or queued.

- Deadline (deadline.py): a firm deadline that has passed makes a job a pass, and one within [run] decide_days puts
  the tailor-or-pass decision in front of you while there's still time to tailor.
- Pay (pay.py): against what postings for the same kind of role, at the same level, pay. Too low to bother means the
  daily run doesn't spend Claude judging it.
- Skill ages (skillage.py): asks for more years of a skill than it has existed.
- Rarity: how many other postings in the same track, near you, Pyrite has seen lately. A role that rarely comes up
  where you live is worth more of a look than one that turns up every week, since there may not be another soon.
  Remote roles are never rare by this measure: they compete with the whole country, not your area. It waits until
  Pyrite has been watching long enough to know, and it only knows the boards you watch and the postings your filters
  kept, so it's a nudge to priority, not a verdict.
- Outside your area: a job you'd have to move for, whichever setting kept it, ranks below local and remote ones of the same
  kind, by `elsewhere_penalty` under [freshness], until triage calls it a strong fit. Moving is a lot to ask, so only a
  near-perfect role is worth seeing beside the ones near home.
- Turned down here before (outcomes.py): an employer that turned you down before an interview lately already said no
  to the resume once. A no is let off once the employer shows it's interested, such as by asking for more.
- Interest (companies.py): an employer that showed it's interested in you, and one you ticked, each add
  `interest_points` under [freshness], so what's new at one isn't lost among the rest.
- In your area: a job there adds `near_points` under [freshness], since it asks for no move. The run also keeps up
  to half its judging for these (pipeline.queue), as points alone lose to fresh remote postings.

Pay, rarity, place, past rejections and interest add to a job's priority, beside its age and your [promote] cities and
industries. None of it changes the filter score, which still decides what's kept and tailored.
"""
import copy
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import closehint, companies, deadline, nearby, outcomes, pay, score, skillage
from .sources import find_comp
from .util import PER_POSTING

# The dashboard reads every job's pay twice on each refresh, from text that rarely changes. Cached here rather than on
# find_comp itself, so a sweep reading thousands of postings once each doesn't keep them all.
_find_comp = lru_cache(maxsize=PER_POSTING)(find_comp)

RARE_DAYS = 90
RARE_WATCHED_DAYS = 30
DEFAULT_RARE_MAX = 2
DEFAULT_RARE_POINTS = 5
DEFAULT_ELSEWHERE_PENALTY = 30
NEAR_POINTS = 15


@dataclass
class Context:
    """What judging one job needs to know about all the others."""
    today: date
    peers: dict[str, Any]
    local: Counter[str]
    watched_days: int | None
    decide_days: int
    # Whether `peers` was read from every tracked job, so a job judged against it is among them and is left out.
    counted: bool = False
    # The days each employer turned you down before an interview lately, by outcomes.company_key.
    turned_down: dict[str, list[date]] = field(default_factory=dict)
    # The employers that lately showed they're interested in you, and those you said you're interested in, by the same key.
    keen: frozenset[str] = frozenset()
    ticked: frozenset[str] = frozenset()
    # When each board last answered with postings, by its source key. An empty answer is likelier an outage.
    boards: dict[str, str] = field(default_factory=dict)
    # The place, workplace and link of each listing still up of a draft you haven't sent, by job id.
    listed: dict[int, list[tuple[str, str, str]]] = field(default_factory=dict)


def decide_days(cfg: dict[str, Any]) -> int:
    return int((cfg.get("run") or {}).get("decide_days", deadline.DECIDE_DAYS))


def _recent(first_seen: str | None, today: date) -> bool:
    seen = score.parse_date(first_seen)
    return seen is not None and seen >= today - timedelta(days=RARE_DAYS)


def context(conn, cfg: dict[str, Any], today: date) -> Context:
    rows = [{**dict(row), "comp": comp_for(dict(row)), "level": pay.level(row["title"], cfg)}
            for row in conn.execute("SELECT title, track, location, source_key, location_kind, first_seen, comp, description FROM jobs WHERE left_out IS NULL")]
    local = Counter(row["track"] for row in rows if row["location_kind"] == "local" and row["track"] and _recent(row["first_seen"], today))
    first = conn.execute("SELECT MIN(started_at) FROM runs").fetchone()[0]
    watched = (today - date.fromisoformat(first[:10])).days if first else None
    turned_down = companies.unanswered(conn, outcomes.turned_down(conn, today, outcomes.settings(cfg)[1]))
    # The demo's own rows don't say when, so theirs is their last good read.
    boards = {row[0]: row[1] for row in conn.execute(
        "SELECT source_key, COALESCE(listed_at, CASE WHEN last_count > 0 THEN last_ok END) AS at FROM source_status WHERE at IS NOT NULL")}
    listed: dict[int, list[tuple[str, str, str]]] = {}
    for row in conn.execute("SELECT job_id, listings.location, listings.workplace, listings.url FROM listings JOIN jobs ON jobs.id = listings.job_id "
                            "WHERE jobs.status IN ('ready', 'needs_fix') AND jobs.applied_at IS NULL AND listings.closed_at IS NULL"):
        listed.setdefault(row[0], []).append((row[1] or "", row[2] or "", row[3] or ""))
    return Context(today, pay.peers(rows, pay.settings(cfg)["currency"]), local, watched, decide_days(cfg), counted=True,
                   turned_down=turned_down, keen=companies.keen(conn, today), ticked=companies.ticked(conn), boards=boards, listed=listed)


def alone(cfg: dict[str, Any], today: date) -> Context:
    """A context that knows nothing of the other jobs, so pay isn't judged against anything, nothing is rare and no
    employer has turned you down."""
    return Context(today, {}, Counter(), None, decide_days(cfg))


def comp_for(job: dict[str, Any]) -> str:
    """The job's pay text. The one stored when it was found, unless reading its description now finds more: a range
    that was missed then, or the same range with the period or currency that came after it, which older code dropped.
    A stored range too big to be anyone's pay gives way to what the description says, or to none, and so does a board's
    "Offers Equity", which names no pay, where the description does. And so does the first range of a board's posting where
    each is for a place, which older code took whatever place the job is in."""
    stored = (job.get("comp") or "").strip()
    said = job.get("description") or "", job.get("title") or ""
    found = _find_comp(*said, job.get("location") or "")
    read = pay.parse(stored)
    if read and read.implausible:
        return found  # Revenue or funding that older code took for the pay, as "$2,000,000 - $4,000,000".
    unsaid = not stored or (stored.startswith("Offers ") and not any(letter.isdigit() for letter in stored))
    if found and (unsaid or found.startswith(stored)):
        return found
    # On one you added, the pay may be what you put there.
    first = found and job.get("source_key") not in (None, "manual") and stored == find_comp(*said, by_place=False)
    return found if first else stored


def rarity(job: dict[str, Any], cfg: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Whether a local job is rare in its track, and the priority that earns it. One whose title no role type takes has no
    kind to be rare in."""
    rules = cfg.get("freshness") or {}
    result = {"rare": False, "rare_reason": "", "rare_points": 0}
    track = job.get("track") or ""
    if job.get("location_kind") != "local" or track in ("", score.OTHER_TRACK) or (ctx.watched_days or 0) < RARE_WATCHED_DAYS:
        return result
    others = ctx.local.get(track, 0) - (1 if _recent(job.get("first_seen"), ctx.today) else 0)
    if others > int(rules.get("rare_max", DEFAULT_RARE_MAX)):
        return result
    points = int(rules.get("rare_points", DEFAULT_RARE_POINTS))
    seen = "no other" if not others else f"only {others} other"
    reason = f"{seen} {track} role{'' if others == 1 else 's'} near you in {RARE_DAYS} days"
    return {"rare": True, "rare_reason": reason, "rare_points": points}


def elsewhere(job: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    """What being outside your area costs a job, whichever setting kept it. Nothing once triage has called it a strong fit,
    and nothing for one you added yourself, since you chose it."""
    if job.get("location_kind") != score.ELSEWHERE or job.get("source_key") == "manual":
        return {"elsewhere_points": 0, "elsewhere_reason": ""}
    if job.get("fit") == "strong":
        return {"elsewhere_points": 0, "elsewhere_reason": "Outside your area, but a strong fit +0"}
    penalty = int((cfg.get("freshness") or {}).get("elsewhere_penalty", DEFAULT_ELSEWHERE_PENALTY))
    return {"elsewhere_points": -penalty, "elsewhere_reason": f"Outside your area -{penalty}" if penalty else ""}


def near_points(cfg: dict[str, Any]) -> int:
    """What being in your area adds to a job's priority. 0, or anything under it, also keeps no places in a run for one."""
    return max(0, int((cfg.get("freshness") or {}).get("near_points", NEAR_POINTS)))


def near(job: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    """The priority a job in your area earns, while it's not yet sent. A place you list is your area however far it is
    from home, so the reason doesn't call it near."""
    points = near_points(cfg) if job.get("location_kind") == "local" and not job.get("applied_at") else 0
    return {"near_points": points, "near_reason": f"In your area {points:+d}" if points else ""}


def interest(job: dict[str, Any], cfg: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """The priority an interest between you and the job's employer earns it, and why. Only for a job not yet sent: for
    one already sent, the order no longer matters."""
    points, key = companies.interest_points(cfg), outcomes.company_key(job.get("company") or "")
    reasons = [said for said, there in (("Interested in you", key in ctx.keen), ("You're interested in them", key in ctx.ticked)) if there]
    if not points or job.get("applied_at"):
        reasons = []
    return {"interest_points": points * len(reasons), "interest_reasons": [f"{said} {points:+d}" for said in reasons]}


def read(job: dict[str, Any], cfg: dict[str, Any], ctx: Context, folder: Path | None) -> dict[str, Any]:
    """Everything this module knows about one job, and the priority points and reasons it adds."""
    description = job.get("description") or ""
    found = deadline.for_stored(job, folder, ctx.today, deadline.your_places(cfg))
    found["deadline_expired"] = deadline.expired(found)
    found["decide_soon"] = deadline.decide_soon(found, ctx.decide_days)
    found["deadline_hint"] = closehint.for_job(job, found, ctx.today, deadline.your_places(cfg))
    if found["deadline_hint"] and (found["days_to_deadline"] or 0) < 0:
        found["decide_soon"] = False  # "Priority until" a day gone by, and said to be filled, is nothing to hurry for.
    skills = copy.deepcopy(skillage.signals(description, ctx.today))  # Cached, so each job gets its own.
    # A note that only restates an ask nobody could meet isn't something to settle before applying.
    found["impossible_blockers"] = [b for b in found["blockers"] if skillage.only_restates(b, ctx.today)]
    found["blockers"] = [b for b in found["blockers"] if b not in found["impossible_blockers"]]
    comp = comp_for(job)
    kind = job.get("location_kind") or ""
    maybe = bool(comp) and score.maybe_local(kind, job.get("location") or "", cfg, description, job.get("url") or "", job.get("workplace") or "")
    money = pay.judge(comp, job.get("track") or "", pay.level(job.get("title") or "", cfg), cfg, ctx.peers, ctx.counted,
                      kind == "local", maybe)
    rare = rarity(job, cfg, ctx)
    far = elsewhere(job, cfg)
    home = near(job, cfg)
    refused = outcomes.employer(job, cfg, ctx.turned_down, ctx.today)
    wanted = interest(job, cfg, ctx)
    reasons = list(money["pay_reasons"])
    if rare["rare"]:
        reasons.append(f"Rare near you, {rare['rare_reason']} {rare['rare_points']:+d}")
    if home["near_reason"]:
        reasons.append(home["near_reason"])
    if far["elsewhere_reason"]:
        reasons.append(far["elsewhere_reason"])
    if refused["turned_down"]:
        reasons.append(f"Turned down here before, {refused['turned_down_reason']} {refused['turned_down_points']:+d}")
    reasons += wanted["interest_reasons"]
    points = (money["pay_points"] + rare["rare_points"] + far["elsewhere_points"] + refused["turned_down_points"]
              + wanted["interest_points"] + home["near_points"])
    # Its board was read since the posting was last seen, and it wasn't there. A board that couldn't be read says nothing.
    off_its_board = ctx.boards.get(job.get("source_key") or "", "") > (job.get("last_seen") or "")
    return {**found, **skills, **money, **rare, **home, **far, **refused, **wanted, "comp": comp, "signal_points": points,
            "signal_reasons": reasons, "off_its_board": off_its_board}


def apply(job: dict[str, Any], found: dict[str, Any]) -> dict[str, Any]:
    """The job with these signals in it, their points in its priority and their reasons with the others."""
    job.update(found)
    job["rank"] = (job.get("rank") or 0) + found["signal_points"]
    job["freshness_reasons"] = list(job.get("freshness_reasons") or []) + found["signal_reasons"]
    return job


MOST_PLACES = 12  # Of the places you list, how many a judging run is told by name.


def _some(names: list[str], joined: str = " or ") -> str:
    names = [" ".join(name.split()) for name in names]
    more = [f"{len(names) - MOST_PLACES} more"] if len(names) > MOST_PLACES else []
    return joined.join(names[:MOST_PLACES] + more)


def _near_which(location: str, cfg: dict[str, Any], description: str, link: str) -> str:
    """Which of your settings a job in your area is in the area of."""
    loc = cfg["location"]
    if place := score.your_place(location, cfg, description, link):
        return f"in {place}, a place they list"
    text = score.read_place(location, description, link, cfg)
    if near := nearby.area(text, score._plain(loc.get("places")), loc):
        return f"about {near[1]:.0f} miles from {near[0]}, a place they list"
    if nearby.within(text, loc) or nearby.at_home(text, loc):
        far = score.miles(location, "local", cfg)
        return f"{f'about {far:.0f} miles from' if far else 'in'} {loc['home']}, their home, and they take up to {nearby.radius(loc):g}"
    return "by a pattern in their settings"


def _their_area(cfg: dict[str, Any]) -> str:
    """Where you'll work, by your settings, for a job whose place says too little to tell."""
    loc = cfg["location"]
    said = [f"in or near {_some(places)}"] if (places := score._plain(loc.get("places"))) else []
    if loc.get("home") and nearby.radius(loc) is not None:
        said.append(f"within {nearby.radius(loc):g} miles of {loc['home']}")
    said.append("in a remote role" if loc.get("accept_remote", True) else "never in a remote role")
    return ", ".join(said) + (", and would relocate" if loc.get("accept_relocation") else "")


def place_line(job: dict[str, Any], cfg: dict[str, Any]) -> str:
    """Where a job is against Where you'll work, for a judging run, and which setting has it so (#759). Every name in it
    is from your settings, never the posting's, since it stands outside the posting's fence."""
    location, workplace, description, link = (job.get(key) or "" for key in ("location", "workplace", "description", "url"))
    company, title = job.get("company") or "", job.get("title") or ""
    kind = score.place_kind(location, workplace, cfg, company, title, description, link)
    if kind == "local":
        return f"in the candidate's area, {_near_which(location, cfg, description, link)}"
    if kind == "remote":
        return "remote, which the candidate takes"
    if kind == "unknown":
        return ("not clear from what the job board gives, so read the posting for it. The candidate would work "
                f"{_their_area(cfg)}")
    far = "outside the candidate's area, so taking it would mean a move"
    kept = []
    # Only a job in a place of its own is one to relocate for, not a remote one that's open somewhere else.
    if kind == score.ELSEWHERE and cfg["location"].get("accept_relocation"):
        kept.append("their settings say they'd relocate for a job")
    if cities := score.kept_for_city(location, cfg, description, link, workplace):
        kept.append(f"they'd move to {_some(cities)}")
    if industries := score.kept_anywhere(company, title, location, cfg, description, link):
        kept.append(f"they'd move for work in {_some(industries)}")
    if job.get("source_key") == "manual":
        return f"{far}. They added this posting themselves, and {' and '.join(kept)}" if kept else f"{far}, though they added this posting themselves"
    return f"{far}. It's kept because {' and '.join(kept)}" if kept else f"{far}, and none of their settings asks for one there"


def moving_line(job: dict[str, Any], cfg: dict[str, Any]) -> str:
    """What a letter says of moving for this job, by Where you'll work, and what its notes say instead (#947). Like
    place_line, it has no word of the posting's."""
    location, workplace, description, link = (job.get(key) or "" for key in ("location", "workplace", "description", "url"))
    try:
        kind = score.place_kind(location, workplace, cfg, job.get("company") or "", job.get("title") or "", description, link)
        cities = score.kept_for_city(location, cfg, description, link, workplace) if kind == score.ELSEWHERE else []
    except (KeyError, TypeError, ValueError, AttributeError, re.error):
        kind, cities = "unknown", []  # Settings the filters can't use say nothing of a move.
    if kind == score.ELSEWHERE:
        return f"a letter says once that the candidate would move {f'to {_some(cities)}' if cities else 'to where this job is'}"
    if kind in ("local", "remote"):
        return "a letter says nothing of moving, since the job asks for no move"
    if kind == "unknown":
        return "a letter says nothing of moving, since where the job is isn't clear. Say in the notes that it isn't"
    return ("a letter says nothing of moving, since none of the candidate's settings asks for a job there. Give where the job is a "
            "**Check before applying:** line in the notes")


def moving_marking(job: dict[str, Any], cfg: dict[str, Any]) -> str:
    return f"- Moving, by the candidate's settings: {moving_line(job, cfg)}"


def place_and_moving(job: dict[str, Any], cfg: dict[str, Any]) -> dict[str, str]:
    """The same two markings for a session that reads a job with `pyrite job --json`."""
    return {"place": " ".join(_place_marking(job, cfg)).removeprefix("- "), "moving": moving_marking(job, cfg).removeprefix("- ")}


def _place_marking(job: dict[str, Any], cfg: dict[str, Any] | None) -> list[str]:
    if cfg is not None:
        try:
            return [f"- Place, by the candidate's settings: {place_line(job, cfg)}"]
        except (KeyError, TypeError, ValueError, AttributeError, re.error):
            pass  # Settings the filters can't use. What was stored when it was found still says the rest.
    outside = job.get("location_kind") == score.ELSEWHERE and job.get("source_key") != "manual"
    return ["- Outside the candidate's area: taking it would mean a move"] if outside else []


def markings(job: dict[str, Any], cfg: dict[str, Any] | None = None) -> list[str]:
    """Lines for a triage run about the deadline, pay, rarity, place and past rejections, in Pyrite's words. The skills'
    ages have their own section. `cfg` is search.toml, for its place as your settings read it now; without it, only a
    job kept outside your area has a line on that."""
    lines = []
    if job.get("deadline"):
        when = deadline.label(job["deadline"])
        days = job.get("days_to_deadline")
        later = deadline.label(job["deadline_later"]) if job.get("deadline_later") else ""
        also = f", and the posting also says it takes applications until {later}" if later else ""
        if deadline.both_gone(job):
            lines.append(f"- Deadline: the posting took applications until {when}, then until {later}, and both have gone by")
        elif job.get("deadline_put_off"):
            lines.append(f"- Deadline: it was {when}{also}")
        elif job.get("deadline_unsure"):
            lines.append(f"- Deadline: the posting takes applications until {when}, and that has gone by, so it may close any day")
        elif job.get("deadline_gone"):
            lines.append(f"- Deadline: the posting gives {when}, with no year, as its closing date, and that has gone by")
        elif not job.get("deadline_firm", True):
            lines.append(f"- Deadline: applications accepted at least until {when}, a floor rather than a closing date{also}")
        elif days is not None and days >= 0:
            lines.append(f"- Deadline: {when}, " + ("today" if days == 0 else f"in {days} day{'' if days == 1 else 's'}") + also)
    if hint := job.get("deadline_hint"):  # Its sentence is the posting's, which is there to read.
        short = hint["short"]
        lines.append(f"- Deadline: {'' if job.get('deadline') else 'none read. '}{short}{', in a sentence about applying or closing' if '(' in short else ''}")
    for sign in job.get("pay_signs") or []:
        lines.append(f"- Pay: {sign['label']}. {sign['detail']}")
    if job.get("rare"):
        lines.append(f"- Rare near the candidate: {job['rare_reason']}")
    lines += _place_marking(job, cfg)
    if job.get("turned_down"):
        lines.append(f"- This employer turned the candidate down {job['turned_down_reason']}")
    return lines
