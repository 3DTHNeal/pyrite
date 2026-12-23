"""My roles: what a draft should lead with for each kind of role, picked from the person's own record.

A role is a name, the words in a job title that make a job one, and two lists of picks: what leads, in order, and what
to use too where a posting gives a reason. A pick is a section of facts.md, one fact in it, or a Timeline line such as
Education. The picks are kept in run-notes.md under "## My roles", where they can be read and edited by hand. A run
that writes a draft is told which role the job is and what the picks say, in the record's words as they are now.

A pick only orders what the fact bank already says. It approves nothing, and the assay judges the draft as before.

Claude can suggest picks. It runs with no tools, from an empty folder outside the workspace, and answers with numbers
from a list of what there is, so it can't add a claim or name anything the record doesn't hold. Nothing is written here.
"""
import json
import re
import sqlite3
import tempfile
import threading
from contextlib import closing
from pathlib import Path
from typing import Any

from . import claude_code, factsdoc, forms, score, store

SECTION = "My roles"
INTRO = "What drafts lead with for each kind of role, picked on Profile › My roles."
PROMPT_HEADING = "## What leads for this kind of role"
RECORD = "Timeline"
JOIN = " › "
COMMENTS = re.compile(r"<!--.*?-->", re.DOTALL)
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
    """`extra` is any line written by hand under the role, which a save keeps."""
    return {"name": name, "titles": titles, "lead": lead, "also": also, "extra": extra or []}


# ---------- what there is to pick from ----------

def _start(text: str) -> str:
    return text if len(text) <= NAMED_CHARS else text[:NAMED_CHARS].rsplit(" ", 1)[0].rstrip() + "…"


def options(facts: str) -> list[dict[str, Any]]:
    """Everything a role can lead with, in the fact bank's order: each credential in the Timeline, then each section
    that holds a fact, followed by its facts. `ref` is how run-notes.md names it."""
    doc = factsdoc.Doc(COMMENTS.sub("", facts))
    found = [{"ref": f"{RECORD}{JOIN}{line.label}", "kind": "record", "group": RECORD, "text": f"{line.label}: {line.text}", "id": ""}
             for line in doc.timeline()[1] if line.text]
    for home in doc.sections():
        if home.kind != "facts":
            continue
        rows = [factsdoc.split_id(item.text) for item in doc.fact_items(home) if item.level == 0]
        rows = [(text.strip(), fact_id) for text, fact_id in dict.fromkeys(rows) if text.strip()]
        if not rows:
            continue
        found.append({"ref": home.title, "kind": "section", "group": home.title, "text": home.title, "id": ""})
        starts = [_start(text) for text, _ in rows]
        for (text, fact_id), start in zip(rows, starts, strict=True):
            said = (start if starts.count(start) == 1 else text) + (f" {{#{fact_id}}}" if fact_id else "")
            found.append({"ref": f"{home.title}{JOIN}{said}", "kind": "fact", "group": home.title, "text": text, "id": fact_id})
    return list({option["ref"]: option for option in reversed(found)}.values())[::-1]


def find(ref: str, among: list[dict[str, Any]]) -> dict[str, Any] | None:
    """What a pick names now: by its fact's id, its exact words, or the one fact in its section that starts as it does."""
    exact = next((option for option in among if option["ref"] == ref), None)
    if exact:
        return exact
    group, joined, said = ref.partition(JOIN)
    if not joined:
        return None
    said, fact_id = factsdoc.split_id(said)
    if fact_id:
        return next((option for option in among if option["id"] == fact_id), None)
    start = said.removesuffix("…").strip()
    if not said.endswith("…") or not start:
        return None
    alike = [option for option in among if option["kind"] == "fact" and option["group"] == group and option["text"].startswith(start)]
    return alike[0] if len(alike) == 1 else None


# ---------- run-notes.md ----------

def section(doc: factsdoc.Doc) -> factsdoc.Section | None:
    return next((s for s in doc.sections() if s.title.strip().lower() == SECTION.lower()), None)


def _parsed(doc: factsdoc.Doc, here: factsdoc.Section) -> tuple[list[str], list[dict[str, Any]]]:
    """The lines above the first role, and each role."""
    intro: list[str] = []
    roles: list[dict[str, Any]] = []
    into: list[str] | None = None
    for index in range(here.start + 1, here.end):
        line = doc.bare(index)
        heading = ROLE_HEADING.fullmatch(line)
        if heading:
            roles.append(role(heading["name"], [], [], []))
            into = None
            continue
        if not roles:
            intro.append(line)
            continue
        label, nested = LABEL.fullmatch(line), NESTED.fullmatch(line)
        if label:
            into = None
            if label["label"].lower() == "titles":
                roles[-1]["titles"] += [title for part in label["text"].split(";") if (title := part.strip())]
            else:
                into = roles[-1]["lead" if label["label"].lower() == "lead with" else "also"]
                if label["text"]:
                    into.append(label["text"])
        elif nested and into is not None:
            if nested["text"]:
                into.append(nested["text"])
        elif line.strip():
            into = None
            roles[-1]["extra"].append(line)
    return intro, roles


def read(run_notes: str) -> list[dict[str, Any]]:
    """Each role under "## My roles" in run-notes.md, in order."""
    doc = factsdoc.Doc(run_notes)
    found = section(doc)
    return _parsed(doc, found)[1] if found else []


def _lines(one: dict[str, Any]) -> list[str]:
    lines = [f"### {one['name']}"]
    if one["titles"]:
        lines.append(f"- **Titles:** {'; '.join(one['titles'])}")
    for label, picks in (("Lead with", one["lead"]), ("Also use", one["also"])):
        if picks:
            lines += [f"- **{label}:**", *(f"  - {pick}" for pick in picks)]
    return [*lines, *one["extra"], ""]


def write(run_notes: str, roles: list[dict[str, Any]]) -> str:
    """run-notes.md with these roles under "## My roles", and the rest of it as it was. With none, the section goes."""
    doc = factsdoc.Doc(run_notes)
    here = section(doc)
    intro, was = _parsed(doc, here) if here else ([], [])
    if roles == was:
        return run_notes
    if not roles:
        if here:
            doc.delete(here.start, here.end)
        return doc.render()
    while intro and not intro[-1].strip():
        intro.pop()
    while intro and not intro[0].strip():
        intro.pop(0)
    block = ["", *(intro or [INTRO]), "", *(line for one in roles for line in _lines(one))]
    if here:
        last = here.end == len(doc.lines)
        doc.delete(here.start + 1, here.end)
        doc.insert(here.start + 1, block[:-1] if last else block)
        return doc.render()
    gap = [""] if doc.lines and doc.bare(len(doc.lines) - 1).strip() else []
    doc.insert(len(doc.lines), [*gap, f"## {SECTION}", *block[:-1]])
    return doc.render()


def renamed(run_notes: str, names: dict[str, str]) -> str:
    """run-notes.md with each role that has a role type's old name given its new one, so its picks go on applying. A
    rename that would leave two roles with one name changes nothing."""
    was = read(run_notes)
    now = [{**one, "name": names.get(one["name"], one["name"])} for one in was]
    if len({one["name"].lower() for one in now}) < len(now):
        return run_notes
    return write(run_notes, now)


# ---------- which role a job is ----------

def takes_title(title: str, words: list[str]) -> bool:
    return any(re.search(score.plain_pattern(phrase), title, re.I) for phrase in words)


def role_for(title: str | None, track: str | None, roles: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The role a job is: the first whose words its title has, or else the one named for the role type it's filed under.
    The title comes first, since a product manager's job at an AI company is filed under AI."""
    by_title = next((one for one in roles if takes_title(title or "", one["titles"])), None)
    return by_title or next((one for one in roles if track and one["name"].lower() == track.lower()), None)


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


def prompt_section(job, root: Path) -> str:
    """What a run that writes a draft for this job is told to lead with, or "" when no role takes the job or none of its
    picks is in the record any more."""
    chosen = role_for(job["title"], job["track"] if "track" in job.keys() else None, read(_file(root, "profile/run-notes.md")))  # noqa: SIM118
    if chosen is None:
        return ""
    among = options(_file(root, "profile/facts.md"))

    def said(picks: list[str]) -> list[str]:
        found = [option for ref in picks if (option := find(ref, among))]
        return [f"the facts under “{option['text']}”" if option["kind"] == "section"
                else option["text"] + (f" [#{option['id']}]" if option["id"] else "") for option in found]

    lead, also = said(chosen["lead"]), said(chosen["also"])
    if not lead and not also:
        return ""
    lines = [f"\n{PROMPT_HEADING}\n",
             f"This job is one the candidate calls “{chosen['name']}”. On My roles they picked what drafts for it should prioritize, "
             "from `profile/facts.md`. These are pointers to facts, not new claims: every limit in the fact bank still holds.\n"]
    if lead:
        lines += ["Lead with these, the first most of all, in the summary, the skills and the order of bullets, wherever the "
                  "posting has a use for them:\n", *(f"{n}. {text}" for n, text in enumerate(lead, 1)), ""]
    if also:
        lines += ["Use these too where the posting gives a reason to:\n", *(f"- {text}" for text in also), ""]
    lines.append("If one has no bearing on this posting, leave it out and say so in the notes.\n")
    return "\n".join(lines)


# ---------- the section's form ----------

def form_role(raw: Any, was: list[dict[str, Any]], among: list[dict[str, Any]]) -> dict[str, Any] | None:
    """One role as the form has it, checked, or None for one with nothing in it."""
    if not isinstance(raw, dict):
        raise ValueError("A role should be a name and its picks.")
    name = forms.one_line(raw.get("name"), "A role's name")
    before = next((one for one in was if raw.get("was") is not None and one["name"] == raw["was"]), None)

    def lines(key: str, what: str, most: int) -> list[str]:
        value = raw.get(key) or []
        if not isinstance(value, list):
            raise ValueError(f"{what} should be a list.")
        if len(value) > most:
            raise ValueError(f"{name or 'A role'} has more than {most} {what.lower()}.")
        return list(dict.fromkeys(line for item in value if (line := forms.one_line(item, what))))

    titles = lines("titles", "Title words", MAX_TITLES)
    lead = lines("lead", "Picks", MAX_PICKS)
    also = [pick for pick in lines("also", "Picks", MAX_PICKS) if pick not in lead]
    if not titles and not lead and not also and not (before and before["extra"]):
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


def form(raws: Any, was: list[dict[str, Any]], facts: str) -> list[dict[str, Any]]:
    """The roles the form asks for, in order. ValueError for one that can't be kept."""
    if not isinstance(raws, list):
        raise ValueError("Roles should be a list.")
    if len(raws) > MAX_ROLES:
        raise ValueError(f"Keep it to {MAX_ROLES} roles.")
    among = options(facts)
    found = [one for raw in raws if (one := form_role(raw, was, among))]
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

def _postings(conn, chosen: dict[str, Any], roles: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The latest postings this role takes, open or not, that have a description."""
    others = [one for one in roles if one["name"].lower() != chosen["name"].lower()]
    found = []
    for row in conn.execute("SELECT company, title, track, description FROM jobs WHERE description IS NOT NULL AND description != '' "
                            "ORDER BY id DESC"):
        if role_for(row["title"], row["track"], [chosen, *others]) is chosen:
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
    picked already, or a fact whose whole section is picked, is dropped."""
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
    whole = {among[pick["n"] - 1]["group"] for picks in data.values() for pick in picks
             if 0 < pick["n"] <= len(among) and among[pick["n"] - 1]["kind"] == "section"}
    seen: set[int] = set()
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
        text = prompt(chosen, among, _postings(conn, chosen, read(run_notes)))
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
