"""My roles: what a draft should lead with for each kind of role, picked from the person's own record.

A role is a name, the words in a job title that make a job one, and two lists of picks: what leads, in order, and what
to use too where a posting gives a reason. A pick is a section of facts.md, one fact in it, or a Timeline line such as
Education. The picks are kept in run-notes.md under "## My roles", where they can be read and edited by hand. A run
that writes a draft is told which role the job is and what the picks say, in the record's words as they are now. No run
is given the section itself, so another role's picks, or one whose fact is gone, never reach a draft.

A pick only orders what the fact bank already says. It approves nothing, and the assay judges the draft as before.

Claude can suggest picks. It runs with no tools, from an empty folder outside the workspace, and answers with numbers
from a list of what there is, so it can't add a claim or name anything the record doesn't hold. Nothing is written here.
"""
import hashlib
import json
import re
import sqlite3
import tempfile
import threading
from contextlib import closing
from pathlib import Path
from typing import Any

from . import claude_code, factsdoc, forms, runnotes, score, store

SECTION = runnotes.MY_ROLES
INTRO = "What drafts lead with for each kind of role, picked on Profile › My roles."
PROMPT_HEADING = "## What leads for this kind of role"
RECORD = "Timeline"
JOIN = " › "
ROLE_HEADING = re.compile(r"###[ \t]+(?P<name>.+?)\s*$")
LABEL = re.compile(r"[-*][ \t]+\*\*(?P<label>Titles|Lead with|Also use):?\*\*:?[ \t]*(?P<text>.*?)\s*$", re.I)
NESTED = re.compile(r"[ \t]+[-*][ \t]+(?P<text>.*?)\s*$")
WORD = re.compile(r"[^\s,\-–.()]+")
# A longer fact is named by its start, so run-notes.md stays readable and a change to its end doesn't lose the pick.
NAMED_CHARS = 140
MAX_NAME = 80
MAX_TITLE = 100
MAX_ROLES = 30
MAX_TITLES = 30
MAX_PICKS = 40

KIND = "role_picks"
TIME_LIMIT_MINUTES = 5
MAX_LEAD = 5
MAX_ALSO = 8
MAX_WHY = 200
# The latest postings for the role that Claude reads, and how much of each.
POSTINGS = 5
POSTING_CHARS = 3_000
OPEN = ("new", "needs_fix", "ready")
FENCE = re.compile(r"\A\s*(`{3,}|~{3,})[\w-]*[ \t]*\n(?P<body>.*?)\n?\1\s*\Z", re.S)
REFUSED = "Claude's answer couldn't be read, so there's nothing to show. Try again, or pick by hand."

_running = threading.Lock()


def role(name: str, titles: list[str], lead: list[str], also: list[str], extra: list[str] | None = None) -> dict[str, Any]:
    """`extra` is any line written by hand under the role, which a save keeps and a draft for it is told."""
    return {"name": name, "titles": titles, "lead": lead, "also": also, "extra": extra or []}


# ---------- what there is to pick from ----------

def _start(text: str) -> str:
    return text if len(text) <= NAMED_CHARS else text[:NAMED_CHARS].rsplit(" ", 1)[0].rstrip() + "…"


def _credentials(doc: factsdoc.Doc) -> list[dict[str, Any]]:
    """Each Timeline line such as Education, with what's listed under it. Two with one label are named by their text too."""
    home = doc.section("timeline")
    items = doc.items(home) if home else []
    rows = []
    for line in doc.timeline()[1]:
        under = [factsdoc.split_id(item.text)[0] for item in items if line.line < item.line < next(i.end for i in items if i.line == line.line)]
        text = "; ".join(part for part in (factsdoc.split_id(line.text)[0], *under) if part)
        if text:
            rows.append((line.label, text))
    labels = [label for label, _ in rows]
    return [{"ref": f"{RECORD}{JOIN}{label}" + (f": {_start(text)}" if labels.count(label) > 1 else ""),
             "kind": "record", "group": RECORD, "text": f"{label}: {text}", "id": ""} for label, text in rows]


def options(facts: str) -> list[dict[str, Any]]:
    """Everything a role can lead with, in the fact bank's order: each credential in the Timeline, then each section
    that holds a fact, followed by its facts. `ref` is how run-notes.md names it."""
    doc = factsdoc.Doc(facts)
    found = _credentials(doc)
    for home, items in doc.themes():
        rows = [factsdoc.split_id(item.text) for item in items if item.level == 0]
        rows = [row for row in dict.fromkeys(rows) if row[0]]
        if not rows:
            continue
        found.append({"ref": home, "kind": "section", "group": home, "text": home, "id": ""})
        starts = [_start(text) for text, _ in rows]
        for (text, fact_id), start in zip(rows, starts, strict=True):
            said = (start if starts.count(start) == 1 else text) + (f" {{#{fact_id}}}" if fact_id else "")
            found.append({"ref": f"{home}{JOIN}{said}", "kind": "fact", "group": home, "text": text, "id": fact_id})
    return list({option["ref"]: option for option in reversed(found)}.values())[::-1]


def find(ref: str, among: list[dict[str, Any]]) -> dict[str, Any] | None:
    """What a pick names now: by its exact words, its fact's id, the same words with an id added or taken off since, or
    the one line in its section that starts as it does."""
    exact = next((option for option in among if option["ref"] == ref), None)
    if exact:
        return exact
    group, joined, said = ref.partition(JOIN)
    if not joined:
        return None
    said, fact_id = factsdoc.split_id(said)
    named = next((option for option in among if fact_id and option["id"] == fact_id), None)
    if named:
        return named
    here = [option for option in among if option["group"] == group and option["kind"] != "section"]
    start = said.removesuffix("…").strip() if said.endswith("…") else ""
    alike = [option for option in here if option["text"] == said] or \
        [option for option in here if (start and option["text"].startswith(start)) or
         (option["kind"] == "record" and option["text"].startswith(f"{said}: "))]
    return alike[0] if len(alike) == 1 else None


def current(picks: list[str], among: list[dict[str, Any]], but: list[str] | None = None) -> list[str]:
    """The picks as the record names them now, each once and none that's in `but`. One that's gone from it stays as it was."""
    named = [option["ref"] if (option := find(pick, among)) else pick for pick in picks]
    return [pick for pick in dict.fromkeys(named) if pick not in (but or [])]


# ---------- run-notes.md ----------

def _trimmed(lines: list[str]) -> list[str]:
    """The lines without the blank ones at either end."""
    kept = [at for at, line in enumerate(lines) if line.strip()]
    return lines[kept[0]:kept[-1] + 1] if kept else []


def _parsed(doc: factsdoc.Doc, here: factsdoc.Section) -> tuple[list[str], list[dict[str, Any]]]:
    """The lines above the first role, and each role. What isn't a role's titles or picks, a comment included, is kept as
    it was written."""
    intro: list[str] = []
    roles: list[dict[str, Any]] = []
    into: list[str] | None = None
    hidden = runnotes.commented(doc)
    for index in range(here.start + 1, here.end):
        line = doc.bare(index)
        heading = None if index in hidden else ROLE_HEADING.fullmatch(line)
        if heading:
            roles.append(role(heading["name"], [], [], []))
            into = None
            continue
        if not roles:
            intro.append(line)
            continue
        label, nested = (None, None) if index in hidden else (LABEL.fullmatch(line), NESTED.fullmatch(line))
        titles = roles[-1]["titles"]
        if label:
            key = {"titles": "titles", "lead with": "lead", "also use": "also"}[label["label"].lower()]
            into = roles[-1][key]
            texts = label["text"].split(";") if into is titles else [label["text"]]
            into += [text.strip() for text in texts if text.strip()]
        elif nested and into is not None:
            texts = nested["text"].split(";") if into is titles else [nested["text"]]
            into += [text.strip() for text in texts if text.strip()]
        elif into and index not in hidden and line[:1] in " \t" and line.strip() and doc.bare(index - 1).strip():
            into[-1] += f" {line.strip()}"  # The line above, wrapped.
        elif line.strip():
            into = None
            roles[-1]["extra"].append(line)
        elif into is None:
            roles[-1]["extra"].append(line)
    for one in roles:
        one["extra"] = _trimmed(one["extra"])
    return _trimmed(intro), roles


def read(run_notes: str) -> list[dict[str, Any]]:
    """Each role under "## My roles" in run-notes.md, in order."""
    doc = factsdoc.Doc(run_notes)
    found = runnotes.my_roles(doc)
    return _parsed(doc, found)[1] if found else []


def _lines(one: dict[str, Any]) -> list[str]:
    """A role as it's written. The lines written by hand come first, where they can't read as part of a list of picks."""
    lines = [f"### {one['name']}", *([*one["extra"], ""] if one["extra"] else [])]
    if one["titles"]:
        lines.append(f"- **Titles:** {'; '.join(one['titles'])}")
    for label, picks in (("Lead with", one["lead"]), ("Also use", one["also"])):
        if picks:
            lines += [f"- **{label}:**", *(f"  - {pick}" for pick in picks)]
    return lines if not lines[-1] else [*lines, ""]


def write(run_notes: str, roles: list[dict[str, Any]]) -> str:
    """run-notes.md with these roles under "## My roles", and the rest of it as it was. With none, the section goes,
    unless it opens with words of the person's own."""
    doc = factsdoc.Doc(run_notes)
    here = runnotes.my_roles(doc)
    intro, was = _parsed(doc, here) if here else ([], [])
    if roles == was:
        return run_notes
    if not roles and intro in ([], [INTRO]):
        if here:
            doc.delete(here.start, here.end)
        return doc.render()
    block = ["", *(intro or [INTRO]), "", *(line for one in roles for line in _lines(one))]
    if here:
        last = here.end == len(doc.lines)
        doc.delete(here.start + 1, here.end)
        doc.insert(here.start + 1, block[:-1] if last else block)
        return doc.render()
    gap = [""] if doc.lines and doc.bare(len(doc.lines) - 1).strip() else []
    doc.insert(len(doc.lines), [*gap, f"## {SECTION}", *block[:-1]])
    return doc.render()


def renamed(run_notes: str, names: dict[str, str]) -> tuple[str, list[str]]:
    """run-notes.md with each role that has a role type's old name given its new one, so its picks go on applying, and
    what to say about any that couldn't be, because another role has that name."""
    was = read(run_notes)
    to = {old.lower(): new for old, new in names.items()}
    now = [{**one, "name": to.get(one["name"].lower(), one["name"])} for one in was]
    taken = [one["name"].lower() for one in now]
    clash = [f"My roles already has picks under {new['name']}, so those under {old['name']} stay under that name. Open My roles to settle them."
             for old, new in zip(was, now, strict=True) if old["name"] != new["name"] and taken.count(new["name"].lower()) > 1]
    return (run_notes, clash) if clash else (write(run_notes, now), [])


# ---------- which role a job is ----------

def takes_title(title: str, words: list[str]) -> bool:
    return any(re.search(score.plain_pattern(phrase), title, re.I) for phrase in words)


def type_now(track: str | None, cfg: dict[str, Any] | None) -> str:
    """What the role type a job is filed under is called now. A job already drafted keeps the name its role type had, which
    Roles you want keeps in search.toml as the role type's `renamed_from` (#774). A name a role type has now is that one's,
    and one that two of them had could be either's, so it stays as it is."""
    found = (cfg or {}).get("track")
    types = [each for each in found if isinstance(each, dict) and each.get("name")] if isinstance(found, list) else []
    name = (track or "").lower()
    own = [str(each["name"]) for each in types if str(each["name"]).lower() == name]
    if not name or own:
        return track if track and track in own else own[0] if name else ""
    had = []
    for each in types:
        was = each.get("renamed_from") or []
        if name in (str(one).lower() for one in ([was] if isinstance(was, str) else was if isinstance(was, list) else [])):
            had.append(str(each["name"]))
    return had[0] if len(had) == 1 else track or ""


def role_for(title: str | None, track: str | None, roles: list[dict[str, Any]], cfg: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """The role a job is: the one whose words its title has, or else the one named for the role type it's filed under, by
    that name or, with search.toml as `cfg`, the one the role type has now.
    The title comes first, since a product manager's job at an AI company is filed under AI. When the title has words of
    two roles, the longest wins: "product owner" over "product"."""
    found: tuple[tuple[int, int], dict[str, Any]] | None = None
    for one in roles:
        for words in one["titles"]:
            size = (len(words.split()), len(words))
            if (found is None or size > found[0]) and takes_title(title or "", [words]):
                found = (size, one)
    if found:
        return found[1]
    return next((one for name in (track, type_now(track, cfg)) if name for one in roles if one["name"].lower() == name.lower()), None)


def open_jobs() -> list[dict[str, Any]]:
    """Each job not sent yet, newest first, or none when there's no database to read."""
    try:
        conn = store.reader()
        if conn is None:
            return []
        with closing(conn):
            return [dict(row) for row in conn.execute(
                f"SELECT company, title, track FROM jobs WHERE status IN ({', '.join('?' * len(OPEN))}) ORDER BY id DESC", OPEN)]
    except sqlite3.Error:
        return []


def _file(root: Path, rel: str) -> str:
    try:
        return (root / rel).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def prompt_section(job, root: Path, cfg: dict[str, Any] | None = None) -> str:
    return told(job, root, cfg)[0]


def told(job, root: Path, cfg: dict[str, Any] | None = None) -> tuple[str, str]:
    """What a run that writes a draft for this job is told to lead with: its role's picks, or without any, whose line
    under Emphasis by track is its own, which it would otherwise guess. "" when there's neither. And the name of the role
    whose picks or note it's told, or "" for none."""
    notes = _file(root, "profile/run-notes.md")
    track = job["track"] if "track" in job.keys() else None  # noqa: SIM118
    chosen = role_for(job["title"], track, read(notes), cfg)
    # Its role type's line is under the name that has now, which My roles shows, or else the one the job is filed under.
    kinds = [type_now(track, cfg), track or ""]
    if chosen:
        kinds = [chosen["name"], *(kinds if chosen["name"].lower() in (kind.lower() for kind in kinds) else [])]
    lines = [name for name, said in runnotes.emphasis_tracks(notes) if said]
    emphasis = next((line for kind in kinds for line in runnotes.lines_for([kind], lines).values()), "")
    by_track = f"Under Emphasis by track in `profile/run-notes.md`, the line for “{emphasis}” is this job's.\n" if emphasis else ""
    if chosen is None:
        return f"\n{PROMPT_HEADING}\n\n{by_track}" if by_track else "", ""
    among = options(_file(root, "profile/facts.md"))

    def said(picks: list[str]) -> list[str]:
        found = [option for ref in picks if (option := find(ref, among))]
        return [f"the facts under “{option['text']}”" if option["kind"] == "section"
                else option["text"] + (f" [#{option['id']}]" if option["id"] else "") for option in found]

    leads = current(chosen["lead"], among)
    lead, also = said(leads), said(current(chosen["also"], among, but=leads))
    if not lead and not also and not chosen["extra"]:
        return f"\n{PROMPT_HEADING}\n\n{by_track}" if by_track else "", ""
    lines = [f"\n{PROMPT_HEADING}\n",
             f"This job is one the candidate calls “{chosen['name']}”. On My roles they picked what drafts for it should prioritize, "
             "from `profile/facts.md`. These are pointers to facts, not new claims: every limit in the fact bank still holds, and "
             "each stays with the employer or project it belongs to.\n"]
    if lead:
        lines += ["Lead with these, the first most of all, in the summary, the skills and the order of bullets, wherever the "
                  "posting has a use for them:\n", *(f"{n}. {text}" for n, text in enumerate(lead, 1)), ""]
    if also:
        lines += ["Use these too where the posting gives a reason to:\n", *(f"- {text}" for text in also), ""]
    if chosen["extra"]:
        lines += ["Their own note on this role:\n", *chosen["extra"], ""]
    if by_track:
        lines.append(by_track)
    if lead or also:
        lines.append("If one has no bearing on this posting, leave it out and say so in the notes.\n")
    return "\n".join(lines), chosen["name"]


# ---------- which role a resume was written with ----------

# How many of a job's resumes to remember, so an earlier one that's put back is still known.
REMEMBERED = 20


def _digest(text: bytes | str) -> str:
    data = text.encode("utf-8") if isinstance(text, str) else text
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()[:24]


def _written(conn, job_id: int) -> dict[str, str]:
    return json.loads(store.get_meta(conn, f"my_role:{job_id}") or "{}")


def wrote(conn, job_id: int, name: str, before: bytes | None, now: bytes | None) -> None:
    """Keep that a run wrote this resume with the picks of the role called `name`, by the resume's own text, so the panel
    says it only of that text. One the run left as it was (`before`) is none of its writing. The caller commits."""
    if name and now is not None and (before is None or _digest(before) != _digest(now)):
        kept = {digest: role for digest, role in _written(conn, job_id).items() if digest != _digest(now)}
        store.set_meta(conn, f"my_role:{job_id}", json.dumps(dict([*kept.items(), (_digest(now), name)][-REMEMBERED:]), ensure_ascii=False))


def edited(conn, job_id: int, before: bytes | None, now: bytes | None) -> None:
    """A resume you edited on the dashboard was still written with the role it was before."""
    if before is not None:
        wrote(conn, job_id, _written(conn, job_id).get(_digest(before), ""), before, now)


def written_with(conn, job, cfg: dict[str, Any] | None = None) -> str:
    """The My roles entry a job's resume, as it is now, was written with, or "" for none and where it isn't known: one
    written before this was kept, by you, or changed outside the dashboard. One that has gone with its role type's rename
    since is named as it is now too."""
    kept = _written(conn, job["id"])
    try:
        name = kept.get(_digest((store.ROOT / job["app_folder"] / "resume.md").read_bytes()), "") if kept and job["app_folder"] else ""
    except OSError:
        return ""
    now = type_now(name, cfg)
    if now.lower() == name.lower() or any(one["name"].lower() == name.lower() for one in read(_file(store.ROOT, "profile/run-notes.md"))):
        return name
    return f"{name}, now {now}"


# ---------- the section's form ----------

def form_role(raw: Any, before: dict[str, Any] | None, among: list[dict[str, Any]], tracks: set[str]) -> dict[str, Any] | None:
    """One role as the form has it, checked. `before` is what's saved for it. None for one with nothing in it: a card with
    no name yet, or a role type with nothing picked."""
    if not isinstance(raw, dict):
        raise ValueError("A role should be a name and its picks.")
    name = forms.one_line(raw.get("name"), "A role's name")

    def lines(key: str, what: str, most: int) -> list[str]:
        value = raw.get(key) or []
        if not isinstance(value, list):
            raise ValueError(f"{what} should be a list.")
        if len(value) > most:
            raise ValueError(f"{name or 'A role'} has more than {most} {what.lower()}.")
        return list(dict.fromkeys(line for item in value if (line := forms.one_line(item, what))))

    titles = lines("titles", "Title words", MAX_TITLES)
    lead = current(lines("lead", "Picks", MAX_PICKS), among)
    also = current(lines("also", "Picks", MAX_PICKS), among, but=lead)
    if not titles and not lead and not also and not (before and before["extra"]) and (not name or name.lower() in tracks):
        return None
    if not name:
        raise ValueError("Every role needs a name.")
    if len(name) > MAX_NAME:
        raise ValueError(f"“{name[:40]}…” is too long for a name: keep it under {MAX_NAME} characters.")
    if name.startswith("#"):
        raise ValueError(f"“{name}” would read as a heading in run-notes.md.")
    for title in titles:
        if ";" in title or not WORD.search(title) or len(title) > MAX_TITLE:
            raise ValueError(f"“{title[:40]}” can't be matched against a job title. Use plain words, such as product manager.")
    had = {*before["lead"], *before["also"]} if before else set()
    for pick in (*lead, *also):
        # One that's gone from the record since stays until it's taken off, so a fact reworded by hand isn't lost here.
        if pick not in had and find(pick, among) is None:
            raise ValueError(f"“{pick[:60]}” isn't in your fact bank. Reload and pick it again.")
    return role(name, titles, lead, also, before["extra"] if before else [])


def form(raws: Any, was: list[dict[str, Any]], facts: str, tracks: set[str]) -> list[dict[str, Any]]:
    """The roles the form asks for, in order. `tracks` is the role types' names in lower case. ValueError for one that
    can't be kept."""
    if not isinstance(raws, list):
        raise ValueError("Roles should be a list.")
    if len(raws) > MAX_ROLES:
        raise ValueError(f"Keep it to {MAX_ROLES} roles.")
    among = options(facts)
    left = list(was)
    found = []
    for raw in raws:
        old = raw.get("was") if isinstance(raw, dict) else None
        # Two written by hand can have one name, so each is taken once.
        before = next((one for one in left if one["name"] == old), None)
        if before:
            left.remove(before)
        one = form_role(raw, before, among, tracks)
        if one:
            found.append(one)
    names: set[str] = set()
    titles: dict[str, str] = {}
    for one in found:
        if one["name"].lower() in names:
            raise ValueError(f"There are two roles called “{one['name']}”.")
        names.add(one["name"].lower())
        for title in one["titles"]:
            if title.lower() in titles:
                raise ValueError(f"“{title}” is under both {titles[title.lower()]} and {one['name']}. A job is one role, so keep it in one.")
            titles[title.lower()] = one["name"]
    return found


# ---------- suggestions ----------

def _postings(conn, chosen: dict[str, Any], roles: list[dict[str, Any]], cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """The latest postings this role takes, open or not, that have a description."""
    others = [one for one in roles if one["name"].lower() != chosen["name"].lower()]
    found = []
    for row in conn.execute("SELECT company, title, track, description FROM jobs WHERE description IS NOT NULL AND description != '' "
                            "ORDER BY id DESC"):
        if role_for(row["title"], row["track"], [chosen, *others], cfg) is chosen:
            found.append(dict(row))
            if len(found) == POSTINGS:
                break
    return found


def prompt(chosen: dict[str, Any], among: list[dict[str, Any]], postings: list[dict[str, Any]]) -> str:
    listed = []
    for n, option in enumerate(among, 1):
        text = f"the whole section “{option['text']}”" if option["kind"] == "section" else option["text"]
        listed.append(f"{n}. {text}")
    record = claude_code.file_block("the candidate's record", "\n".join(listed))
    asked = "\n\n".join(claude_code.posting_block({"company": job["company"], "title": job["title"]}, job["description"][:POSTING_CHARS])
                        for job in postings)
    named = json.dumps({"role": chosen["name"], "job titles": chosen["titles"]}, ensure_ascii=False)
    return "\n".join([
        "Choose which parts of a candidate's background their resumes should lead with for one kind of role. They'll accept "
        "or drop each of your picks. You choose by number from the list below and can't add to it.",
        "",
        f"The kind of role, as they named it: {named}",
        "",
        "Their record, numbered. A section's facts follow it.",
        "",
        record,
        "",
        *(["Recent postings for this kind of role, to judge what employers ask for:", "", asked] if postings
          else ["There's no posting for this kind of role yet, so judge by what such roles usually ask for."]),
        "",
        "How to choose:",
        f"- lead: up to {MAX_LEAD}, the strongest first. What a hiring manager for this role would want to see before anything else.",
        f"- also: up to {MAX_ALSO} worth using when a posting asks for them.",
        "- Prefer evidence of the work this role does over evidence that only sounds senior. Look past job titles: coursework, "
        "a capstone or a personal project can be the best evidence there is for a role they haven't held.",
        "- Pick a whole section only when most of it bears on the role. Otherwise pick its facts.",
        "- A line that limits a claim (\"in simulation only\", \"never in production\") is a caution, not a strength.",
        "- Fewer good picks beat a full list.",
        "",
        "Reply with only a JSON object, with nothing before or after it, in exactly this shape:",
        '{"lead": [{"n": 1, "why": "..."}], "also": [{"n": 2, "why": "..."}]}',
        "- n: the number of the line you pick.",
        "- why: one short plain sentence to the candidate on why it matters for this role.",
    ])


def vet(answer: str, among: list[dict[str, Any]]) -> dict[str, list[dict[str, str]]]:
    """The picks to show. ClaudeFailed when the answer isn't the agreed JSON. A number that isn't on the list, one
    picked already, or a fact whose whole section is picked above it, is dropped."""
    fenced = FENCE.match(answer)
    try:
        data = json.loads(fenced["body"] if fenced else answer)
    except (ValueError, RecursionError):
        raise claude_code.ClaudeFailed("Claude's answer wasn't JSON.") from None
    if not isinstance(data, dict) or set(data) != {"lead", "also"}:
        raise claude_code.ClaudeFailed('Claude\'s answer wasn\'t an object with "lead" and "also".')
    for picks in data.values():
        if not isinstance(picks, list) or not all(
                isinstance(pick, dict) and set(pick) == {"n", "why"} and type(pick["n"]) is int and isinstance(pick["why"], str)
                for pick in picks):
            raise claude_code.ClaudeFailed("Claude's answer had a pick that wasn't a number with a reason.")
    seen: set[int] = set()
    whole: set[str] = set()
    found: dict[str, list[dict[str, str]]] = {"lead": [], "also": []}
    for key, most in (("lead", MAX_LEAD), ("also", MAX_ALSO)):
        for pick in data[key]:
            n = pick["n"]
            if not 0 < n <= len(among) or n in seen or len(found[key]) >= most:
                continue
            option = among[n - 1]
            if option["kind"] == "fact" and option["group"] in whole:
                continue
            seen.add(n)
            if option["kind"] == "section":
                whole.add(option["group"])
            why = " ".join(pick["why"].split())
            found[key].append({"ref": option["ref"], "text": option["text"], "why": why if len(why) <= MAX_WHY else why[:MAX_WHY - 1] + "…"})
    return found


def suggest(conn, cfg: dict[str, Any], body: dict[str, Any], facts: str, run_notes: str = "", claude: str | None = None,
            ask=claude_code.ask) -> dict[str, list[dict[str, str]]]:
    """One run: picks for the role in `body`, its name and title words as the form has them. ValueError for anything to
    tell the person. The run is counted on the Claude usage panel either way."""
    name = forms.one_line(body.get("name"), "The role's name")
    titles = body.get("titles") or []
    if not isinstance(titles, list):
        raise ValueError("Title words should be a list.")
    chosen = role(name[:MAX_NAME], [forms.one_line(title, "Title words")[:MAX_TITLE] for title in titles[:MAX_TITLES]], [], [])
    chosen["titles"] = [title for title in chosen["titles"] if WORD.search(title)]
    if not name:
        raise ValueError("Name the role first, so Claude knows what it's picking for.")
    among = options(facts)
    if not among:
        raise ValueError("There's nothing in your fact bank to pick from yet. Add facts under Achievements first.")
    claude = claude or claude_code.find_claude()
    if not claude:
        raise ValueError("Claude Code wasn't found on this computer, so it can't suggest picks.")
    if not _running.acquire(blocking=False):
        raise ValueError("Claude is already suggesting picks. Wait for that to finish.")
    try:
        text = prompt(chosen, among, _postings(conn, chosen, read(run_notes), cfg))
        cmd = claude_code.command(claude, [], cfg)
        # An empty folder of its own, so Claude Code picks up nothing from where it starts.
        with tempfile.TemporaryDirectory(prefix="pyrite-picks-") as nowhere:
            answer = ask(conn, None, KIND, cmd, text, Path(nowhere), TIME_LIMIT_MINUTES * 60, TIME_LIMIT_MINUTES)
        try:
            return vet(str(answer), among)
        except claude_code.ClaudeFailed:
            claude_code.mark_failed(conn, answer)
            raise ValueError(REFUSED) from None
    except claude_code.ClaudeFailed as err:
        raise ValueError(str(err)) from None
    finally:
        _running.release()
