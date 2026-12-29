"""The workspace's profile files as one view, and the one way the Profile tab writes them.

These files decide what a resume may claim and what Pyrite searches for, and the dashboard that changes them has no
login. So the files it may write are fixed here by name and never come from a request. A write names the version of
each file it was based on and is refused if any has changed since. Several files change together or not at all, and
the text each one had before is kept in data/history, so any save can be put back.
"""
import difflib
import hashlib
import json
import os
import re
import sqlite3
import tomllib
from collections.abc import Collection
from contextlib import closing, suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from . import (
    backup,
    blocked,
    confirm,
    coverage,
    dealbreakers,
    demo,
    doctor,
    factsdoc,
    gaps,
    schedule,
    score,
    settings,
    store,
    unenforced,
    util,
    worksearch,
    workspace,
)

# What may be written, by key. The paths are fixed here and never come from a request.
FILES = {
    "facts": "profile/facts.md",
    "terms": "profile/approved-terms.txt",
    "run_notes": "profile/run-notes.md",
    "resume": "profile/resume.md",
    "letter": "profile/cover-letter.md",
    "config": "profile/search.toml",
}
MAX_BYTES = 200_000
ALLOWED_CONTROL = "\n\r\t"
# Earlier copies kept for each file. Older ones are deleted as new ones arrive.
HISTORY_KEEP = 50
ROLE_HEADING = re.compile(r"(?m)^####[ \t]+([^|\r\n]+?)[ \t]*(?:\||$)")
STAMP = re.compile(r"\d{8}T\d{12}Z")
# A History diff longer than this many lines is shown cut short. Put back still writes the whole copy.
DIFF_LINES = 400

# The Profile tab's sections, in the order it shows them. Setup walks the same ones. `files` are the keys a section
# writes, and `required` ones must be set before Pyrite can do its job. `meanwhile` is the way to make the same change
# without the dashboard, for people who'd rather edit the files, and `fallback` names the tab that edits it, if one
# does, with the section of that tab after a slash. A section with `settings` is set on the Settings tab for good, in
# the section of that name, so it says so and opens it rather than calling itself unbuilt.
STEPS: tuple[dict[str, Any], ...] = (
    {"id": "basics", "group": "About you", "label": "Name and contact", "required": True, "fallback": "facts",
     "files": ("config", "facts", "resume", "letter"),
     "meanwhile": "By hand: [candidate] name in profile/search.toml, the Contact line in profile/facts.md, and the name "
                  "and contact lines at the top of resume.md and cover-letter.md.",
     "why": "These go at the top of every resume and letter. The fact check blocks a draft that changes your name or "
            "contact line.",
     "writes": ("search.toml › [candidate] and [documents]", "facts.md › Contact",
                "resume.md and cover-letter.md › the name and @ lines")},
    {"id": "history", "group": "About you", "label": "Work history", "required": True, "fallback": "facts",
     "files": ("facts", "resume", "config"),
     "meanwhile": "By hand: the Timeline in profile/facts.md, and the same employer and role headings in your master resume.",
     "why": "Every draft must use these employers, titles and dates word for word. A draft that changes one is blocked.",
     "writes": ("facts.md › Timeline", "resume.md › employer and role headings", "search.toml › [guard] expected_on_resume")},
    {"id": "import_facts", "group": "About you", "label": "Import facts", "required": False, "fallback": None,
     "files": ("facts",),
     "meanwhile": "By hand: copy what you can back up from your old resumes and letters into the themed sections of "
                  "profile/facts.md, one fact to a line.",
     "why": "Claude drafts fact lines from resumes and letters you already have. You keep, edit or drop each one, and "
            "nothing is saved until you save.",
     "writes": ("facts.md › the sections you choose",)},
    {"id": "achievements", "group": "About you", "label": "Achievements", "required": True, "fallback": "facts",
     "files": ("facts", "run_notes"),
     "meanwhile": "By hand: the themed sections of profile/facts.md, one fact to a line.",
     "why": "Drafts may only claim what's here. A strong list is the biggest single thing you can do for draft quality.",
     "writes": ("facts.md › your themed sections", "run-notes.md › emphasis and wording rules")},
    {"id": "interview", "group": "About you", "label": "Interview me", "required": False, "fallback": None,
     "files": ("facts",),
     "meanwhile": "By hand: answer the questions for one role in a text editor and turn each answer into a line of "
                  "profile/facts.md.",
     "why": "A few questions about one role or kind of work, which Claude turns into fact lines in your own words for "
            "you to keep, edit or drop.",
     "writes": ("facts.md › the sections you choose",)},
    {"id": "offlimits", "group": "About you", "label": "Off limits", "required": False, "fallback": "facts",
     "files": ("facts", "config"),
     "meanwhile": "By hand: Do not use and Unsupported in profile/facts.md, and the patterns under [guard] in "
                  "profile/search.toml.",
     "why": "Confidential names and things you haven't done. Pyrite blocks any draft that mentions them.",
     "writes": ("facts.md › Do not use and Unsupported", "search.toml › [guard] forbidden and unsupported")},
    {"id": "skills", "group": "About you", "label": "Skills and terms", "required": False, "fallback": "facts",
     "files": ("terms",),
     "meanwhile": "By hand: profile/approved-terms.txt, one term to a line.",
     "why": "Specialist words a draft may use. Pyrite blocks unfamiliar ones until you say they're true of you.",
     "writes": ("approved-terms.txt",)},
    {"id": "blocked", "group": "About you", "label": "Blocked words", "required": False, "fallback": None,
     "files": ("terms",),
     "meanwhile": "By hand: add a term that's true of you to profile/approved-terms.txt. Each job's timeline names the "
                  "terms the assay blocked in it.",
     "why": "Words the fact check blocked in your drafts because no source has them. Approve the ones that are true "
            "of you, so later drafts may use them, and leave the rest blocked.",
     "writes": ("approved-terms.txt",)},
    {"id": "gaps", "group": "Resumes and gaps", "label": "Gaps to answer", "required": False, "fallback": None,
     "files": ("facts",),
     "meanwhile": "In a terminal: `pyrite gaps` asks the same questions.",
     "why": "Requirements your drafts keep calling gaps. Say how big each one really is, by hand or by talking it "
            "through with your agent, so drafts stop guessing.",
     "writes": ("facts.md › a section of facts, or Unsupported", "data/gap-answers.json › which questions you've answered")},
    {"id": "coverage", "group": "Resumes and gaps", "label": "Coverage by role", "required": False, "fallback": None,
     "files": (),
     "meanwhile": "Compare the skill terms under [scoring] keywords in profile/search.toml with the lines of "
                  "profile/facts.md.",
     "why": "For each role type you want, what its postings ask for and how much of your fact bank speaks to it. "
            "A thin spot that's true of you is worth a fact.",
     "writes": ()},
    {"id": "my_roles", "group": "Resumes and gaps", "label": "My roles", "required": False, "fallback": None,
     "files": ("run_notes",),
     "meanwhile": "By hand: under a My roles heading in profile/run-notes.md, a heading for each role over its Titles, Lead with "
                  "and Also use lists. Emphasis by track there has a line for each role type.",
     "why": "This only steers drafts: what they lead with from your background, for each kind of role you apply for.",
     "writes": ("run-notes.md › My roles and Emphasis by track",)},
    {"id": "masters", "group": "Resumes and gaps", "label": "Master resume and letter", "required": True, "fallback": None,
     "files": ("resume", "letter"),
     "meanwhile": "By hand: profile/resume.md and profile/cover-letter.md in any text editor.",
     "why": "Your master resume and letter. Every draft starts from these, and they must pass the fact check first.",
     "writes": ("resume.md", "cover-letter.md")},
    {"id": "generic", "group": "Resumes and gaps", "label": "Generic resume", "required": False, "fallback": None,
     "files": (),
     "meanwhile": "In a terminal: `pyrite generic --list` names what one can lean towards, and `pyrite generic --lean KEY` "
                  "writes one.",
     "why": "A resume for no particular posting, as when a recruiter asks for one without a req. It can lean towards a "
            "strength from your own facts, and it passes the same fact check as any draft. Pyrite doesn't send it anywhere.",
     "writes": ("applications/generic/ › a folder for each one",)},
    {"id": "ai_usage", "group": "Resumes and gaps", "label": "AI usage review", "required": False, "fallback": None,
     "files": ("config",),
     "meanwhile": "By hand: transcripts, repos and authors under [ai_usage] in profile/search.toml. In a terminal: "
                  "`pyrite ai-usage gather` counts the evidence from what they name, `pyrite ai-usage review` has Claude "
                  "review it, and `pyrite ai-usage` shows the review.",
     "why": "An evidence-based review of how you use AI, for jobs that ask about it. You choose what the evidence is "
            "counted from, and code counts it; the review is Claude's judgment of it, every line checked against it.",
     "writes": ("search.toml › [ai_usage]",
                "profile/ai-usage/ › evidence.md, review.md, seal.json and hidden.json, by Gather evidence and the run")},
    {"id": "roles", "group": "Your search", "label": "Roles you want", "required": True, "fallback": None,
     "files": ("config", "run_notes"),
     "meanwhile": "By hand: [[track]] and [scoring] in profile/search.toml hold the same settings.",
     "why": "This decides which postings Pyrite keeps from the boards. Everything else is dropped before you see it.",
     "writes": ("search.toml › [[track]] and [scoring]", "run-notes.md › Roles so far, and the names under Emphasis by track")},
    {"id": "where", "group": "Your search", "label": "Where you'll work", "required": True, "fallback": None,
     "files": ("config",),
     "meanwhile": "By hand: [location] and [market] in profile/search.toml hold the same settings.",
     "why": "Which locations count. Onsite roles elsewhere are dropped unless you'll relocate.",
     "writes": ("search.toml › [location] and [market]",)},
    {"id": "companies", "group": "Your search", "label": "Companies to watch", "required": True, "fallback": None,
     "files": ("config",),
     "meanwhile": "By hand: [watch.*] and [[manual_check]] in profile/search.toml, and `pyrite sources` to test them.",
     "why": "Pyrite reads these companies' job boards at each board check.",
     "writes": ("search.toml › [watch.*], [[manual_check]] and [workday] queries",)},
    {"id": "priorities", "group": "Your search", "label": "What comes first", "required": False, "fallback": "settings/ranking",
     "settings": "Cities and industries", "files": ("config",),
     "meanwhile": "Set on the Settings tab, under Cities and industries, beside the points each one adds to a job's score.",
     "why": "Cities and industries you want to see first. A city written with its state also keeps the onsite jobs there "
            "that are outside your area.",
     "writes": ("search.toml › [promote]",)},
    {"id": "avoid", "group": "Your search", "label": "What to avoid", "required": False, "fallback": "settings/dealbreakers",
     "settings": "Dealbreakers", "files": ("config",),
     "meanwhile": "Set on the Settings tab, under Dealbreakers, which shows what each one holds back now.",
     "why": "Places, employers and kinds of posting you'd rather not apply to. A job with one isn't judged or tailored "
            "unless you pick it.",
     "writes": ("search.toml › [dealbreakers]",)},
    {"id": "tools", "group": "Automation", "label": "Tools check", "required": False, "fallback": None,
     "files": (),
     "meanwhile": "`pyrite doctor` in a terminal checks the same things.",
     "why": "What Pyrite needs on this computer, and what each thing is for. Everything else works without the "
            "missing ones.",
     "writes": ()},
    {"id": "schedule", "group": "Automation", "label": "Schedule and mail", "required": False, "fallback": "settings/run",
     "settings": "Daily run", "files": ("config",),
     "meanwhile": "Set on the Settings tab: Daily run for when the runs start and how much each does, and Mail for "
                  "where it reads replies. Daily run sets them up in Task Scheduler, launchd or systemd. Elsewhere, "
                  "docs/schedule.md says how.",
     "why": "When Pyrite runs each morning, how much it does, and where it reads replies from.",
     "writes": ("search.toml › [run] and [inbox]",)},
    {"id": "workspace", "group": "Workspace", "label": "Workspace and backup", "required": False, "fallback": None,
     "files": (),
     "meanwhile": "`pyrite where` in a terminal names the folder in use.",
     "why": "Your resumes, fact bank and tracking data live in a private folder on this computer. Pyrite's own code "
            "folder never holds them.",
     "writes": ("data/backups › a copy of data/pyrite.db, when you make one", "search.toml › [backup] second_folder and [tidy]",
                "applications › its folders, moved when you tidy")},
)
STEP_IDS = {step["id"] for step in STEPS}


class Conflict(settings.Conflict):
    """A file changed after the page read it."""


def _path(key: str) -> Path:
    return store.ROOT / FILES[key]


def _history_dir() -> Path:
    return store.ROOT / "data" / "history"


def read(key: str) -> str:
    """A profile file's text as it is on disk, its line endings included, as util.read_edited reads it, or "" if it
    doesn't exist. One that can't be read raises store.UnreadableFile, which names it."""
    return store.edited_text(_path(key))


def held(key: str) -> tuple[str, bytes | None]:
    """A profile file's text as read() gives it, and None. For one that isn't text all through, as far as it reads, each
    part that doesn't as \ufffd, and its bytes as they are, so an earlier copy can be put back over it and it's still kept.
    One that can't be opened raises store.UnreadableFile."""
    try:
        return read(key), None
    except store.UnreadableFile:
        raw = store.source_bytes(_path(key)) or b""
        return raw.decode("utf-8", errors="replace").replace("\0", "\ufffd"), raw


def held_versions() -> dict[str, str]:
    """versions(), with those of the files held() can give only in part, and without any that can't be opened."""
    found = {}
    for key in FILES:
        with suppress(store.UnreadableFile):
            found[key] = version(held(key)[0])
    return found


def version(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def versions() -> dict[str, str]:
    return {key: version(read(key)) for key in FILES}


def known_titles(cfg: dict[str, Any], texts: dict[str, str] | None = None) -> tuple[str, ...]:
    """Job titles from the resume every draft's headings must match, which settle where a title with a comma ends:
    "Postdoctoral Researcher, Robot Perception Lab" is one title where that resume heads a role with it. With `texts`,
    the profile's files as they will be once saved, where that resume is the master resume, its titles are those of
    texts["resume"], so a change read back before saving is read as it will be after (#567)."""
    source = str(cfg.get("guard", {}).get("heading_source", "") or "")
    if texts is not None and source == FILES["resume"] and "resume" in texts:
        return titles_in(texts["resume"])
    return titles_in(store.source_text(store.ROOT / source)) if source else ()


def titles_in(text: str) -> tuple[str, ...]:
    """The job titles a resume heads its roles with, its #### headings' first parts, once each."""
    return tuple(dict.fromkeys(m.group(1).strip() for m in ROLE_HEADING.finditer(text)))


def _terms(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]


def _config(text: str) -> tuple[dict[str, Any] | None, str]:
    """search.toml's settings, or None if it's missing or can't be read at all, and why Pyrite can't use them as they
    are, or "". The tab still opens on settings it can't read, so it can say what to fix."""
    if not text:
        return None, ""
    try:
        cfg = store.parse_config(text, FILES["config"])
    except store.ConfigError as err:
        return None, str(err)
    problems = store.config_problems(cfg)
    return store.settled(cfg), f"{FILES['config']}: {problems[0]}" if problems else ""


def _unread_view(unread: list[dict[str, Any]], cfg: dict[str, Any] | None) -> dict[str, Any]:
    """What the Profile tab shows while one of its files can't be read: which, with what to do, and the sections that
    read none of them, so a backup can still be put back (#767). Nothing here stands for what the others hold: they're
    left out, not empty."""
    works = {"tools": _tools_summary, "workspace": _workspace_summary}
    steps = [{**step, "status": "set", "summary": works[step["id"]]()[1], "changed": None} for step in STEPS if step["id"] in works]
    return {
        "unread": True, "editable": not store.IS_EXAMPLE, "versions": held_versions(), "steps": steps,
        "exists": {key: _path(key).exists() for key in FILES},
        "needs": [{key: todo[key] for key in ("severity", "title", "detail")} | {"step": None} for todo in unread],
        "setting_up": workspace.setting_up(), "guide": None, "by_itself": [], "work_search_on": worksearch.on(cfg or {}),
    }


def view() -> dict[str, Any]:
    """What the Profile tab shows: each file's version, and the parts of them it edits."""
    try:
        texts = {key: read(key) for key in FILES}
    except store.UnreadableFile:
        try:
            parsed = _config(read("config"))[0]
        except store.UnreadableFile:
            parsed = None
        return _unread_view(doctor.unread_todos(store.ROOT, parsed), parsed)
    parsed, unusable = _config(texts["config"])
    if unreadable := doctor.unread_todos(store.ROOT, parsed or {}):  # An approved source that isn't one of FILES.
        return _unread_view(unreadable, parsed)
    cfg = parsed or {}
    doc = factsdoc.Doc(texts["facts"])
    employers, labeled, unread = doc.timeline(known_titles(cfg))
    contact = doc.contact()
    sections = []
    for section in doc.sections():
        if section.kind in ("contact", "timeline"):
            continue
        sections.append({
            "title": section.title, "kind": section.kind, "line": section.start,
            # A fact's id, which drafts cite it by, is shown apart from its wording.
            "items": [{"line": item.line, "level": item.level, "text": factsdoc.split_id(item.text)[0],
                       "id": factsdoc.split_id(item.text)[1]} for item in doc.items(section)],
        })
    guard = cfg.get("guard", {})
    return {
        "editable": not store.IS_EXAMPLE,
        "versions": {key: version(text) for key, text in texts.items()},
        "exists": {key: _path(key).exists() for key in FILES},
        "basics": {
            "name": cfg.get("candidate", {}).get("name", ""),
            "contact": contact[1] if contact else "",
            "paper": cfg.get("documents", {}).get("paper", "letter"),
        },
        "timeline": {
            "employers": [{
                "line": employer.line, "name": employer.name, "single": employer.single,
                "start": employer.start, "end": employer.end,
                "roles": [{"line": role.line, "title": role.title, "place": role.place, "start": role.start,
                           "end": role.end, "note": role.note} for role in employer.roles],
            } for employer in employers],
            "other": [{"line": item.line, "label": item.label, "text": item.text} for item in labeled],
            # Lines that read as neither an employer nor a labeled line. The tab offers them as plain text.
            "unread": [{"line": line, "text": doc.bare(line)} for line in unread],
        },
        "sections": sections,
        "off_limits": {"forbidden": guard.get("forbidden", []), "unsupported": guard.get("unsupported", [])},
        "terms": _terms(texts["terms"]),
        **hub(texts, parsed, employers, sections, unread, unusable),
    }


# ---------- the hub: each section's state, and what needs you ----------

def _first_up(text: str) -> str:
    """A capital first letter, leaving the rest as it was: str.capitalize would lowercase a place's name in it."""
    return text[:1].upper() + text[1:]


def _watched(cfg: dict[str, Any]) -> int:
    return sum(len(board) for board in cfg.get("watch", {}).values() if isinstance(board, dict))


def _companies_said(cfg: dict[str, Any]) -> str:
    """How many companies' boards are read, and what's checked by hand, by name when it's one, as LinkedIn is from the
    start: "1 by hand" read as a company you'd added (#537)."""
    watched, by_hand = _watched(cfg), cfg.get("manual_check", [])
    said = f"{watched} watched" if watched else "None watched yet"
    if len(by_hand) == 1 and isinstance(by_hand[0], dict) and by_hand[0].get("name"):
        return f"{said}, {by_hand[0]['name']} (check by hand)"
    return f"{said}, {len(by_hand)} to check by hand" if by_hand else said


def _questions(found: dict[str, Any]) -> str:
    asked = gaps.questions(found)
    if asked:
        return f"{len(asked)} in triage, from {util.plural(found['applications'], 'application')}"
    standing = gaps.standing(found)
    if standing:
        return f"Nothing in triage: {', '.join(standing)}"
    return "Nothing keeps coming up" if found["applications"] else "No applications yet"


def roles_summary(tracks: list[str]) -> str:
    """The role types, the first three by name. A name can hold commas, as "Embedded, controls and simulation" does,
    so they're kept apart with " · ", as the job panel does."""
    if not tracks:
        return "No role types yet"
    return f"{util.plural(len(tracks), 'role type')}: {' · '.join(tracks[:3])}{'…' if len(tracks) > 3 else ''}"


def _off_limits_count(facts: str, kind: str, patterns: Any) -> int:
    """How many things Off limits lists under one of its lists, never or nottrue: the lines under its section of
    facts.md, which a pattern only stands behind, or with none, the patterns under [guard] (#373)."""
    from .sections.offlimits import _excluded

    return len(_excluded(factsdoc.Doc(facts), kind)[1]) or (len(patterns) if isinstance(patterns, list) else 0)


def _summaries(texts: dict[str, str], cfg: dict[str, Any], employers, sections: list[dict[str, Any]],
               found: dict[str, Any] | None = None, used: Collection[str] = ()) -> dict[str, tuple[bool, str]]:
    """Each section's one-line summary, and whether it's set at all. `used` names the sections you've saved from."""
    found = found or gaps.view()
    name = str(cfg.get("candidate", {}).get("name", "")).strip()
    contact = factsdoc.Doc(texts["facts"]).contact()
    place = re.split(r"\s*[·|•]\s*", contact[1])[0] if contact else ""
    roles = sum(len(employer.roles) for employer in employers)
    facts = sum(1 for section in sections if section["kind"] == "facts" for item in section["items"] if item["level"] == 0)
    themes = sum(1 for section in sections if section["kind"] == "facts" and section["items"])
    guard = cfg.get("guard", {})
    never, not_done = (_off_limits_count(texts["facts"], kind, guard.get(key, []))
                       for kind, key in (("never", "forbidden"), ("nottrue", "unsupported")))
    terms = len(_terms(texts["terms"]))
    # Every draft's headings are checked against heading_source, which needn't be profile/resume.md.
    heading = str(guard.get("heading_source", "") or "")
    has_master = bool(heading) and (store.ROOT / heading).is_file()
    # A new workspace's resume.md is there from the start, but only as the blank form, which isn't a master yet.
    blank = has_master and heading in doctor.still_blank(store.ROOT)
    has_master = has_master and not blank
    # Its headings come from Work history, so a resume can have its whole form and not a word under it yet. Every draft
    # starts from the master, and from the letter too unless letters are turned off, so neither counts until it's written.
    empty = has_master and doctor.unwritten(util.read_edited(store.ROOT / heading))
    no_letter = doctor.letters_wanted(cfg) and doctor.unwritten(texts["letter"])
    if not has_master:
        master = "Still the blank form" if blank else "No master resume yet"
    elif empty:
        master = "Headings only, nothing under them yet"
    elif heading != FILES["resume"]:
        master = f"Headings checked against {heading}"
    elif no_letter:
        master = "Resume written, no letter yet"
    else:
        master = "Resume and letter written" if doctor.letters_wanted(cfg) else "Resume written"
    has_master = has_master and not empty and not (no_letter and heading == FILES["resume"])
    tracks = [str(track.get("name", "")) for track in cfg.get("track", []) if isinstance(track, dict)]
    location = cfg.get("location", {})
    # Places are plain names. Patterns are written by hand, and one may be a whole state, so they're counted apart.
    named = len(score._plain(location.get("places")))
    patterns = len(location.get("local", [])) + len(location.get("local_exact", []))
    counted = ([util.plural(named, "place")] if named else []) + \
        ([util.plural(patterns, "pattern" if named else "location pattern")] if patterns else [])
    where = [" and ".join(counted)] if counted else []
    reach, home = location.get("radius_miles"), str(location.get("home") or "").strip()
    within = f"within {reach:g} miles of {home}" if home and isinstance(reach, int | float) and not isinstance(reach, bool) else ""
    where = [within, *where] if within else where
    where += ["remote" if location.get("accept_remote", True) else "no remote"]  # Taken unless it's turned off.
    where += ["will relocate"] if location.get("accept_relocation") else []
    where_said = workspace.where_said(cfg)
    if not where_said and where == ["remote"]:
        where = ["remote only so far"]
    watched, by_hand = _watched(cfg), len(cfg.get("manual_check", []))
    promote = cfg.get("promote", {})
    cities, industries = len(promote.get("cities", [])), len(promote.get("industry", []))
    return {
        "basics": (bool(name and contact), ", ".join(part for part in (name or "No name yet", place) if part)),
        "history": (bool(employers), f"{util.plural(roles, 'role')} at {util.plural(len(employers), 'employer')}" if employers
                    else "No employers yet"),
        "achievements": (facts > 0, f"{util.plural(facts, 'fact')} in {util.plural(themes, 'section')}" if facts else "No facts yet"),
        "offlimits": (bool(never or not_done), f"{never} never mentioned, {not_done} not done" + _reviewed(cfg)),
        "skills": (terms > 0, f"{util.plural(terms, 'approved term')}" if terms else "No approved terms"),
        # Each of these waits on something of yours to work with, so none is set until there is (#537). These two are
        # ways to add facts, so they're set once one was used, and not by facts that came another way.
        "import_facts": ("import_facts" in used, "From resumes and letters you have"),
        "interview": ("interview" in used, "A few questions about one role"),
        "blocked": _blocked_summary(cfg),
        "gaps": (bool(found["applications"]), _questions(found)),
        "coverage": _coverage_summary(cfg, texts["facts"]),
        "my_roles": _my_roles_summary(texts["run_notes"], texts["facts"]),
        "masters": (has_master, master),
        "generic": _generic_summary(),
        "ai_usage": _ai_usage_summary(cfg),
        "roles": (bool(tracks), roles_summary(tracks)),
        "where": (where_said, _first_up(", ".join(where))),
        "companies": (bool(watched or by_hand), _companies_said(demo.watching(cfg))),
        "priorities": (bool(cities or industries), f"{util.plural(cities, 'city', 'cities')}, {util.plural(industries, 'industry', 'industries')}"),
        "avoid": dealbreakers.summary(cfg),
        "tools": _tools_summary(),
        "schedule": _schedule_summary(cfg),
        "workspace": _workspace_summary(),
    }


def _my_roles_summary(run_notes: str, facts: str) -> tuple[bool, str]:
    """The roles with something picked to lead with, and how many picks have lost their fact."""
    from . import myroles

    roles = [one for one in myroles.read(run_notes) if one["lead"] or one["also"]]
    if not roles:
        return False, "Nothing picked yet"
    among = myroles.options(facts)
    gone = sum(myroles.find(pick, among) is None for one in roles for pick in (*one["lead"], *one["also"]))
    names = " · ".join(one["name"] for one in roles[:3]) + ("…" if len(roles) > 3 else "")
    return True, f"{util.plural(len(roles), 'role')}: {names}" + (f". {util.plural(gone, 'pick')} not in your fact bank" if gone else "")


def _generic_summary() -> tuple[bool, str]:
    """How many generic resumes have been made, set once there's one."""
    from . import generic

    made = generic.listing()
    passed = sum(item["verdict"] == "passed" for item in made)
    return bool(made), f"{len(made)} made, {passed} passed" if made else "None made yet"


def _ai_usage_summary(cfg: dict[str, Any]) -> tuple[bool, str]:
    """Where the AI usage review stands, set once there's evidence for one."""
    from . import aiusage

    try:
        said = aiusage.summary(cfg)
        return said != aiusage.NO_EVIDENCE, said
    except (OSError, ValueError):
        return True, "Can't read profile/ai-usage"


def _reviewed(cfg: dict[str, Any]) -> str:
    """How many of the lines no pattern blocks you've whitelisted, for Off limits' summary, or nothing with none."""
    done = unenforced.reviewed_count(cfg, store.ROOT)
    return f", {done} reviewed" if done else ""


def _blocked_summary(cfg: dict[str, Any]) -> tuple[bool, str]:
    """How many words the assay blocked that are still waiting for a yes or a no. None waiting counts as set, once
    there's been a draft to block one in."""
    try:
        conn = store.reader()
        if conn is None:
            return False, "Nothing waiting"
        with closing(conn):
            waiting = len(blocked.inbox(conn, cfg))
            drafted = conn.execute("SELECT 1 FROM jobs WHERE app_folder != '' LIMIT 1").fetchone() is not None
    except sqlite3.Error:
        return True, "Can't read the database"
    return bool(waiting) or drafted, f"{util.plural(waiting, 'word')} to look at" if waiting else "Nothing waiting"


def _coverage_summary(cfg: dict[str, Any], facts: str) -> tuple[bool, str]:
    """The track whose postings the fact bank backs least, by share. Only a summary: there's nothing to set."""
    try:
        conn = store.reader()
        if conn is None:
            return False, "No postings to compare yet"
        with closing(conn):
            rows = [row for row in coverage.by_track(conn, cfg, facts) if row["pct"] is not None]
    except sqlite3.Error:
        return True, "Can't read the database"
    if not rows:
        return False, "No postings to compare yet"
    low = min(rows, key=lambda row: row["pct"])
    return True, f"{low['track']}: {low['pct']}% backed" if len(rows) == 1 else f"Lowest: {low['track']}, {low['pct']}% backed"


def _schedule_summary(cfg: dict[str, Any]) -> tuple[bool, str]:
    """Whether the board check and the daily run start by themselves, as far as this computer can say, and where replies are
    read from. It's set once both runs are scheduled: reply detection is optional, so it's named and never counted."""
    if store.IS_EXAMPLE:
        return True, "The demo starts no runs by itself"
    mail = doctor.mail_check(cfg)
    source = "Gmail" if cfg.get("inbox", {}).get("source", "imap") == "gmail" else "mail (IMAP)"
    replies = "reply detection not set up" if mail["ok"] is None else \
        f"replies from {source}" if mail["ok"] else "reply detection's last check failed"
    tasks = schedule.own_tasks()
    if tasks is None:
        # No Task Scheduler to ask, or it didn't answer. Other systems start the runs themselves, where Pyrite can't look.
        where = "Scheduling is done outside Pyrite here" if not schedule.WINDOWS else "Settings › Daily run has the schedule"
        return False, f"{where}, {replies}"
    named = {"pan": "board check", "run": "daily run"}
    going = [f"{named[run]} {task['time'] or 'scheduled'}{' (turned off)' if task['disabled'] else ''}"
             for run, task in tasks.items() if task]
    missing = [named[run] for run, task in tasks.items() if not task]
    if not going:
        return False, f"Nothing starts by itself yet, {replies}"
    runs = ", ".join(going) + (f", no {missing[0]} yet" if missing else "")
    return not missing and not any(task["disabled"] for task in tasks.values() if task), f"{runs[0].upper()}{runs[1:]}, {replies}"


def _tools_summary() -> tuple[bool, str]:
    """Whether this computer has what every draft needs, and which of the programs that build documents it found.
    Claude Code takes a second or two to ask, so the section asks it when it's opened."""
    found = doctor.program_checks()
    missing = [check["name"] for check in found if check["required"] and check["ok"] is False]
    if missing:
        return False, f"Missing {' and '.join(missing)}"
    named = [check["what"].split(",")[0] if check["id"] == "pdf" else check["name"] for check in found if check["ok"]]
    return True, f"{', '.join(named[:-1])} and {named[-1]} found" if len(named) > 1 else f"{named[0]} found"


def _workspace_summary() -> tuple[bool, str]:
    """Whether data/pyrite.db has a recent copy in data/backups, and when the newest was made, or why the board check's daily
    copy failed, as when the database is damaged."""
    if store.IS_EXAMPLE:
        return True, "The demo's fictional example"
    failed = backup.daily_failed(store.ROOT)
    if failed:
        return False, f"The daily backup failed: {failed.split('. ')[0].rstrip('.')}."
    made = backup.latest(store.ROOT)
    if made is None:
        return False, "No backup here yet"
    return backup.is_fresh(store.ROOT), f"Last backup {made:%b} {made.day}, {made.year}"


def setup_todos(cfg: dict[str, Any] | None) -> list[dict[str, Any]]:
    """What the workspace still needs, the ones that stop every draft first: the one list behind To do's Finish setup
    and Profile's Needs you, so the two can't disagree (#537). Notes, whose severity is "info", are Profile's alone.

    `card` marks what a card at the top of Profile also says, so Needs you leaves it out there (#689).

    A resume you imported whose fact lines you haven't drafted, written or put off yet (#550) stands in for having no
    achievements, since drafting from it is the quickest way to them."""
    from . import resumeimport  # Here, since it reads the sections' form, which imports this module.

    todos = [*doctor.workspace_todos(store.ROOT, cfg), *doctor.program_todos()]
    offer = resumeimport.offer()
    if offer:
        title = f"{offer['file']} is saved. Next, draft fact lines from it"
        detail = ("Import facts has the resume in its box: Claude suggests lines and you keep, edit or drop each one. "
                  "Or write them by hand under Achievements, or put this away with Not now on Profile.")
        todos = [{"what": title, "title": title, "fix": detail, "detail": detail, "step": "import_facts", "card": True},
                 *(todo for todo in todos if todo.get("id") != doctor.NO_FACTS)]
    rank = {"bad": 0, "warn": 1, "info": 2}
    # Run notes are optional, so they open a tab with no section waiting on them, and come after what a draft needs.
    return sorted(todos, key=lambda todo: (rank.get(todo.get("severity", "warn"), 1), not todo.get("step") and bool(todo.get("tab"))))


def needs(cfg: dict[str, Any] | None, unread: list[int], asked: int = 0, unusable: str = "") -> list[dict[str, Any]]:
    """What the Profile tab asks you to look at, most important first: the health check `pyrite doctor` runs on the
    workspace, settings Pyrite can't use, and anything the tab couldn't read. Each names the section that fixes it,
    when one does. `unusable` is why search.toml can't be used, and with no `cfg` it couldn't be read at all."""
    found: list[dict[str, Any]] = []
    if unusable:
        found.append({"severity": "bad", "title": unusable,
                      "detail": "Pyrite reads every setting from it, so board checks and the daily run stop until it's fixed. "
                                "Fix it in a text editor, then come back here.", "step": None})
    if not store.IS_EXAMPLE:  # The demo is the example on purpose, so it has nothing left to set up.
        # Settings that can't be read would only add findings about settings that look missing.
        for todo in doctor.program_todos() if unusable and cfg is None else setup_todos(cfg):
            step = todo.get("step") if todo.get("step") in STEP_IDS else None
            # A finding's own words for the dashboard where it has them, naming sections rather than files.
            found.append({"severity": todo.get("severity", "warn"), "title": todo.get("title", todo["what"]),
                          "detail": todo.get("detail", todo["fix"]), "step": step,
                          **{key: todo[key] for key in ("action", "tab", "card") if todo.get(key)}})
    if unread:
        found.append({"severity": "info", "title": f"{util.plural(len(unread), 'line')} in the Timeline in facts.md "
                                                   f"{'reads' if len(unread) == 1 else 'read'} as neither an employer nor a labeled line.",
                      "detail": "Drafts can still use them. Work history shows them as plain text until they're in that form.",
                      "step": "history"})
    if asked:
        found.append({"severity": "info", "title": f"{util.plural(asked, 'requirement')} {'keeps' if asked == 1 else 'keep'} coming up as gaps in your drafts.",
                      "detail": "You may have done some of them. Answer them so drafts stop guessing.", "step": "gaps"})
    rank = {"bad": 0, "warn": 1, "info": 2}
    return sorted(found, key=lambda item: rank.get(item["severity"], 1))


def hub(texts: dict[str, str], cfg: dict[str, Any] | None, employers, sections: list[dict[str, Any]], unread: list[int],
        unusable: str = "") -> dict[str, Any]:
    """Each section with its state and summary, and the list of what needs you."""
    found = gaps.view()
    waiting = needs(cfg, unread, len(gaps.questions(found)), unusable)
    changed: dict[str, str] = {}
    for entry in history(limit=10_000):
        changed.setdefault(str(entry.get("step") or ""), entry["at"])
    summaries = _summaries(texts, cfg or {}, employers, sections, found, changed.keys())
    steps = []
    for step in STEPS:
        is_set, summary = summaries[step["id"]]
        # A note asks for nothing, so it marks no section, as it isn't counted under Needs you or on To do (#537).
        attention = any(item["step"] == step["id"] and item["severity"] != "info" for item in waiting)
        status = "attention" if attention else "set" if is_set else "not_set"
        steps.append({**step, "status": status, "summary": summary, "changed": changed.get(step["id"])})
    setting_up = was_setting_up = workspace.setting_up()
    if setting_up and all(step["status"] == "set" for step in steps if step["required"]):
        workspace.finish_setup()  # For good: from here on, loosening a check needs a code.
        setting_up = False
    # Setup goes on after an application is sent, but its changes need a code from then on (#788).
    no_code = setting_up and not confirm.asks()
    if no_code:
        waiting.append({"severity": "info", "title": "Your workspace is new, so changes need no code from this computer yet.",
                        "detail": "Once every required section is set, a change that lets drafts say more, such as "
                                  "approving a term, asks for a code sent to this computer's notifications.", "step": None})
    return {"steps": steps, "needs": waiting, "setting_up": no_code,
            "guide": guide(steps, setting_up, finished=was_setting_up and not setting_up,
                           resume_written=not doctor.unwritten(texts.get("resume", ""))),
            "by_itself": by_itself(cfg, summaries), "work_search_on": worksearch.on(cfg or {})}


def by_itself(cfg: dict[str, Any] | None, summaries: dict[str, tuple[bool, str]]) -> list[dict[str, Any]]:
    """The three things that make Pyrite run by itself once setup is done, none of which setup requires: the morning
    runs scheduled, reply detection, and a backup of the database. Each says whether it's done, what's so, and the
    place in the dashboard that sets it."""
    scheduled, said = summaries["schedule"]
    mail = doctor.mail_check(cfg or {})
    backed_up, backup_said = summaries["workspace"]
    return [
        {"id": "schedule", "done": scheduled, "open": "settings/run", "title": "Runs every morning by itself",
         "said": said.split(", replies")[0].split(", reply detection")[0]},
        {"id": "mail", "done": mail["ok"] is True, "open": "settings/mail", "title": "Notices replies in your mail",
         "said": mail["what"]},
        {"id": "backup", "done": backed_up, "open": "profile/workspace", "title": "A backup of what it tracks",
         "said": backup_said},
    ]


def guide(steps: list[dict[str, Any]], setting_up: bool, finished: bool = False, resume_written: bool = False) -> dict[str, Any]:
    """How far the guided setup has got, worked out from each section's state, so it's the files that say what's done
    and leaving part way loses nothing. It's `active` while a new workspace is being set up, and `finished` only in
    the answer that ended it, so the page can say so once."""
    required = [step for step in steps if step["required"]]
    left = [step["id"] for step in required if step["status"] != "set"]
    # The section setup opens next, which is the next required one, but for one case (#529): with no achievements yet
    # and a master resume written to draft them from, as after a resume is imported, Import facts comes first. It
    # drafts fact lines from that resume for you to keep, edit or drop, which beats retyping each one, and is still
    # optional. The master needn't be set: a missing letter leaves Master resume needing you, and the resume is there.
    first = left[0] if left else None
    if first == "achievements" and resume_written:
        first = "import_facts"
    # Once ended, it says so, and when, for a while after too, so a page that didn't see the answer that ended it, as
    # when the last sections were finished in the files, still says setup is done (#374).
    at = None if setting_up else workspace.setup_finished_at()
    return {"active": setting_up, "finished": finished or bool(at), "finished_at": at, "required": len(required),
            "set": len(required) - len(left), "left": left, "next": left[0] if left else None, "first": first}


def progress() -> dict[str, Any] | None:
    """The guided setup's progress for the rail, or None when no setup is going. Reading every section takes a
    moment, so it's only worked out while a new workspace is being set up. For a while after it ended, it says only
    that, and when."""
    if not workspace.setting_up():
        at = workspace.setup_finished_at()
        return {"active": False, "finished": True, "finished_at": at} if at else None
    found = view()["guide"]
    return found if found and (found["active"] or found["finished"]) else None


def _clean(key: str, text) -> str:
    if key not in FILES:
        raise ValueError("That isn't a file the Profile tab can change.")
    if not isinstance(text, str):
        raise ValueError(f"Nothing to save for {FILES[key]}.")
    if any(ord(char) < 32 and char not in ALLOWED_CONTROL for char in text) or "\x7f" in text:
        raise ValueError(f"The text for {FILES[key]} has control characters in it, so nothing was saved.")
    if len(text.encode()) > MAX_BYTES:
        raise ValueError(f"{FILES[key]} would be over {MAX_BYTES // 1000} KB, so nothing was saved.")
    if key == "facts" and not text.strip():
        raise ValueError("The fact bank can't be empty: every draft would fail without it.")
    if key == "config":
        try:
            parsed = tomllib.loads(text)
        except tomllib.TOMLDecodeError as err:
            raise ValueError(f"profile/search.toml wouldn't read after that change ({err}), so nothing was saved.") from err
        if not str(store._table(parsed, "candidate").get("name", "")).strip():
            raise ValueError("search.toml needs [candidate] name, so nothing was saved.")
    return text


def _stamp(keys: list[str]) -> str:
    """A save's stamp, which names the copies it keeps, so it must not be one those files already have.

    On Windows, Python 3.11's clock moves in steps of about 15 ms, so two quick saves could read the same time, and
    the second's copy of a file would overwrite the first's. The stamp is moved on a microsecond until it's free.
    """
    now = datetime.now(UTC)
    while True:
        stamp = now.strftime("%Y%m%dT%H%M%S%fZ")
        if not any((_history_dir() / key / f"{stamp}{Path(FILES[key]).suffix}").exists() for key in keys):
            return stamp
        now += timedelta(microseconds=1)


def _keep(stamp: str, key: str, text: str | bytes, reason: str, step: str | None) -> None:
    """Keep the text a file had before a save, and note why it changed and which section changed it."""
    folder = _history_dir() / key
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{stamp}{Path(FILES[key]).suffix}"
    util.write_bytes_atomic(folder / name, text if isinstance(text, bytes) else text.encode("utf-8"))
    with open(_history_dir() / "log.jsonl", "a", encoding="utf-8") as handle:
        entry = {"stamp": stamp, "key": key, "file": name, "reason": reason, **({"step": step} if step else {})}
        handle.write(json.dumps(entry) + "\n")
        handle.flush()
        os.fsync(handle.fileno())  # On the disk before the save it's of, as the copy is.
    for old in sorted(folder.iterdir())[:-HISTORY_KEEP]:
        old.unlink(missing_ok=True)


def keep(before: dict[str, str], reason: str) -> None:
    """Keep the text files had before a save made outside the Profile tab, as the Facts and Settings tabs make, so
    History lists that save too and can put it back. The caller holds settings._lock and writes the files itself.
    Refused while an approved source can't be read, before anything is kept or written (#838)."""
    confirm.refuse_unreadable(before)
    stamp = _stamp(list(before))
    for key, text in before.items():
        _keep(stamp, key, text, reason, None)


def refuse_stale(current: dict[str, str], based_on: dict[str, Any]) -> None:
    """Raise Conflict if any file changed since the version the page read."""
    for key, text in current.items():
        if based_on.get(key) != version(text):
            raise Conflict(f"{FILES[key]} changed after you opened it, so nothing was saved. "
                           "Reload to see the latest, then make your change again.")


def write(changes: dict[str, Any], based_on: dict[str, Any], reason: str, step: str | None = None,
          mends: bool = False) -> dict[str, Any]:
    """Write several profile files at once, each only if it hasn't changed since `based_on` says it was read.

    Every file's earlier text is kept in data/history first. If one write fails, the ones already made are put back,
    so a save never leaves half its files changed. With `mends`, for an earlier copy put back, a file that can't be read
    may be written over, and is kept as it was; anything else is refused while one can't. Returns the new versions of every
    file."""
    if store.IS_EXAMPLE:
        raise ValueError("This is the demo, so the fictional candidate's profile can't be changed. "
                         "Point PYRITE_HOME at your own workspace to edit yours.")
    if not isinstance(changes, dict) or not changes:
        raise ValueError("Nothing to save.")
    if not isinstance(based_on, dict):
        raise ValueError("The save didn't say which version it was based on.")
    reason = str(reason or "").strip()[:200] or "Changed on the Profile tab"
    step = step if step in STEP_IDS else None
    texts = {key: _clean(key, text) for key, text in changes.items()}
    if not mends:
        confirm.refuse_unreadable(texts)
    with settings._lock:
        before = {key: held(key) if mends else (read(key), None) for key in texts}
        current = {key: text for key, (text, _raw) in before.items()}
        refuse_stale(current, based_on)
        changed = [key for key, text in texts.items() if text != current[key]]
        existed = {key: _path(key).exists() for key in changed}
        stamp = _stamp(changed)
        for key in changed:
            if existed[key]:
                raw = before[key][1]
                _keep(stamp, key, current[key] if raw is None else raw, reason, step)
        done: list[str] = []
        try:
            for key in changed:
                _path(key).parent.mkdir(parents=True, exist_ok=True)
                settings._write(_path(key), texts[key])
                done.append(key)
        except Exception:
            for key in done:
                raw = before[key][1]
                if raw is not None:
                    util.write_bytes_atomic(_path(key), raw)
                elif existed[key]:
                    settings._write(_path(key), current[key])
                else:
                    _path(key).unlink(missing_ok=True)
            raise
    return held_versions()


def history(limit: int = 100) -> list[dict[str, Any]]:
    """Earlier copies, newest first, with why each file changed."""
    log = _history_dir() / "log.jsonl"
    if not log.exists():
        return []
    entries = []
    for line in log.read_text(encoding="utf-8").splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and entry.get("key") in FILES and STAMP.fullmatch(str(entry.get("stamp", ""))):
            entry["kept"] = (_history_dir() / entry["key"] / str(entry.get("file", ""))).is_file()
            entry["path"] = FILES[entry["key"]]
            entry["at"] = datetime.strptime(entry["stamp"], "%Y%m%dT%H%M%S%fZ").replace(tzinfo=UTC).isoformat()
            entries.append(entry)
    return entries[::-1][:limit]


def compare(key: str, stamp: str) -> dict[str, Any]:
    """What putting back the copy kept at `stamp` would change in the file as it is now, as diff lines."""
    old, (now, raw) = kept(key, stamp), held(key)
    lines = list(difflib.unified_diff(now.splitlines(), old.splitlines(), "now", "put back", n=2, lineterm=""))[2:]
    return {"key": key, "path": FILES[key], "stamp": stamp, "same": raw is None and old == now, "unread": raw is not None,
            "diff": lines[:DIFF_LINES], "cut": max(0, len(lines) - DIFF_LINES)}


def put_back_reason(keys: str | list[str], stamp: str) -> str:
    """The History line for putting back one file, or several, as they were before the save at `stamp`."""
    names = [Path(FILES[key]).name for key in ([keys] if isinstance(keys, str) else keys)]
    named = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
    when = datetime.strptime(stamp, "%Y%m%dT%H%M%S%fZ").replace(tzinfo=UTC).astimezone()
    return f"Put back {named} as {'it was' if len(names) == 1 else 'they were'} before the save of {when:%d %b %Y %H:%M}"


def kept_save(stamp: str) -> dict[str, str]:
    """Every file the save at `stamp` changed, as it was just before. A save that changed several files is put back
    whole or not at all, so it can't leave them out of step, such as a name changed back in one file but not another."""
    if not isinstance(stamp, str) or not STAMP.fullmatch(stamp):
        raise ValueError("That isn't a saved copy.")
    keys = list(dict.fromkeys(entry["key"] for entry in history(limit=10_000) if entry["stamp"] == stamp))
    if not keys:
        raise ValueError("That save isn't in History any more.")
    try:
        return {key: kept(key, stamp) for key in keys}
    except ValueError:
        raise ValueError("Some of that save's copies are no longer kept, so it can't be put back whole. "
                         "Put back the files that are kept one at a time.") from None


def kept(key: str, stamp: str) -> str:
    """The text a file had just before the save at `stamp`."""
    if key not in FILES or not isinstance(stamp, str) or not STAMP.fullmatch(stamp):
        raise ValueError("That isn't a saved copy.")
    path = _history_dir() / key / f"{stamp}{Path(FILES[key]).suffix}"
    if not path.is_file():
        raise ValueError("That copy is no longer kept.")
    try:
        return store.refuse_nuls(path, path.read_bytes().decode("utf-8"))
    except UnicodeDecodeError as err:  # The file as it was when an earlier copy was put back over it.
        raise store.unreadable(path, err) from None
