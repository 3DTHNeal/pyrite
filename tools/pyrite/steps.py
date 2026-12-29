"""Each Profile section's form, turned into the files it writes.

The page sends what its form says, never file text of its own, and gets back every file as a save would leave it,
with a diff of each, anything worth knowing first, and what a save would need a code for. Every preview runs the real
code: factsdoc and tomledit write the text, and the fact check's own patterns judge it. Nothing here writes a file.
The page sends the text back to save, where profile.write and confirm.require decide as they would for any save.

A form is drafted whole each time, against the files as the page read them, so line numbers from the page stay
right: a draft based on a file that has changed since is refused, as a save would be.

Each section with an editor is a module of its own under sections/, named for its id in profile.STEPS: its drafter,
registered with @drafter, and its part of view(), registered with @view_part. What two or more sections use stays here,
with the resume import, which drafts several sections at once.
"""
import difflib
import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from assay.text import matchable

from . import checks, confirm, doctor, factsdoc, forms, profile, runnotes, store, tomledit

# Parts of a contact line: "Madison, WI · (555) 010-0142 · alex@example.com".
CONTACT_SEP = re.compile(r"(\s+[·|•]\s+)")
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
PHONE = re.compile(r"\+?[\d(][\d\s().-]{6,}\d")
LINK = re.compile(r"(?:https?://|www\.)\S+|[\w.-]+\.(?:com|net|org|io|dev|me|co|ai|app|page|site|info)(?:/\S*)?", re.I)
HEADING_PARTS = re.compile(r"\s*\|\s*")
MAX_PATTERN = 300


@dataclass
class Draft:
    texts: dict[str, str]
    count: int
    notes: list[str] = field(default_factory=list)
    preview: dict[str, Any] = field(default_factory=dict)


Drafter = Callable[[dict[str, Any], dict[str, Any], dict[str, Any]], Draft]
# Each section's drafter, by its id in profile.STEPS. A drafter adds itself with @drafter where it's defined, so a new
# section changes no shared line that another section's branch also changes.
DRAFTERS: dict[str, Drafter] = {}


def drafter(step: str) -> Callable[[Drafter], Drafter]:
    """Register the function below as the drafter for the Profile section `step`. A second drafter for one section
    stops Pyrite loading rather than quietly replacing the first, as two merged branches could otherwise do."""
    if step not in profile.STEP_IDS:
        raise RuntimeError(f"{step!r} isn't a Profile section, so it can't have a drafter.")

    def register(func: Drafter) -> Drafter:
        if step in DRAFTERS:
            raise RuntimeError(f"Two drafters for the {step!r} section: {DRAFTERS[step].__name__} and {func.__name__}.")
        DRAFTERS[step] = func
        return func

    return register


ViewPart = Callable[[dict[str, str], dict[str, Any]], dict[str, Any]]
# Each section's part of view(), by its id in profile.STEPS, given the files as read and search.toml as read (or {}
# when it can't be). Its keys go into the page's data beside every other section's.
VIEW_PARTS: dict[str, ViewPart] = {}


def view_part(step: str) -> Callable[[ViewPart], ViewPart]:
    """Register the function below as what the Profile section `step` adds to view(), as @drafter does for drafts."""
    if step not in profile.STEP_IDS:
        raise RuntimeError(f"{step!r} isn't a Profile section, so it can't have a view part.")

    def register(func: ViewPart) -> ViewPart:
        if step in VIEW_PARTS:
            raise RuntimeError(f"Two view parts for the {step!r} section: {VIEW_PARTS[step].__name__} and {func.__name__}.")
        VIEW_PARTS[step] = func
        return func

    return register


_one_line = forms.one_line


def _list(value, what: str, of: type | None = None) -> list[Any]:
    """A list from a form, or [] for none. With `of`, every item must be that type, since one used as a key or a set
    member would otherwise fail as a server error rather than a refusal."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"{what} should be a list.")
    if of is not None and not all(isinstance(item, of) for item in value):
        raise ValueError(f"{what} should be a list of {'numbers' if of is int else 'text'}.")
    return value


def _keep_end(old: str, text: str) -> str:
    """Text in place of a line, keeping the line's ending."""
    return text + old[len(old.rstrip("\r\n")):]


def _config(text: str) -> dict[str, Any]:
    try:
        # A \b in double quotes reads as written, as store.parse_config reads it (#377).
        cfg = store.as_written(tomllib.loads(text)) if text.strip() else {}
    except tomllib.TOMLDecodeError as err:
        raise ValueError(f"profile/search.toml can't be read ({err}), so nothing can be changed here until it's fixed.") from err
    for wrong, fix, pattern in store.guard_problems(cfg):
        if pattern:  # What a change would block or let through can't be told. A missing line can be added here.
            raise ValueError(f"{wrong} {fix} Nothing can be changed here until it's fixed in the file.")
    return {**cfg, **({"watch": store.searched_read({"watch": cfg["watch"]})[0]["watch"]} if "watch" in cfg else {})}


def _written(rel: str) -> bool:
    return rel in profile.FILES.values()


def _diff(old: str, new: str) -> dict[str, Any]:
    lines = list(difflib.unified_diff(old.splitlines(), new.splitlines(), "now", "after", n=1, lineterm=""))[2:]
    return {"lines": lines[:profile.DIFF_LINES], "cut": max(0, len(lines) - profile.DIFF_LINES)}


class Plan:
    """Line changes to make to a document at once, so the line numbers they name all refer to the text as it was read."""

    def __init__(self):
        self.replace: dict[int, str] = {}
        self.deletes: list[tuple[int, int]] = []
        self.inserts: dict[int, list[str]] = {}

    def set(self, line: int, text: str) -> None:
        self.replace[line] = text

    def delete(self, start: int, end: int) -> None:
        self.deletes.append((start, end))

    def change(self, changes: tuple[dict[int, str], list[tuple[int, int]]]) -> None:
        """The lines to set and to take out, as Doc.said() and Doc.retitled() give them."""
        self.replace.update(changes[0])
        self.deletes += changes[1]

    def remove(self, doc: factsdoc.Doc, start: int, end: int) -> None:
        """Take lines out of facts.md, unless that would leave a comment there open."""
        doc.removable(start, end)
        self.delete(start, end)

    def insert(self, at: int, texts: list[str]) -> None:
        self.inserts.setdefault(at, []).extend(texts)

    def apply(self, doc: factsdoc.Doc) -> None:
        for line, text in self.replace.items():
            doc.set_line(line, text)
        # From the bottom up, so each change leaves the lines above it where they were. At one place, a deletion goes
        # first, so what's inserted there isn't deleted with it. A line and one nested under it, taken out together, go once:
        # the second would take whatever moved up into their place.
        spans = set(self.deletes)
        whole = [(start, end) for start, end in spans if not any(a <= start and end <= b for a, b in spans - {(start, end)})]
        ops = [(start, 1, end) for start, end in whole] + [(at, 0, 0) for at in self.inserts]
        for at, kind, end in sorted(ops, reverse=True):
            if kind:
                doc.delete(at, end)
            else:
                doc.insert(at, self.inserts[at])


def _set_emphasis(text: str, kept: list[tuple[str | None, str, str | None]], removed: list[str]) -> tuple[str, int]:
    """run-notes.md with each track's line under Emphasis by track renamed, changed, added or taken out to match.
    `kept` is each track's old name (None for a new one), its name now, and its emphasis, or None to leave it as is."""
    found = runnotes.emphasis(text)
    lines = found["tracks"]
    doc = factsdoc.Doc(text)
    plan = Plan()
    adds: list[str] = []
    count = 0
    for old, new, said in kept:
        at = lines.get(old) if old is not None else None
        if at is None:
            if said:
                adds.append(f"*{new}:* {said}")
                count += 1
            continue
        line, was = at
        want = was if said is None else said
        item = found["items"].get(old)
        if said is not None and not want:
            plan.delete(line, item.end if item else line + 1)
            count += 1
        elif new != old or want != was:
            match = runnotes.LINE.fullmatch(doc.bare(line))
            assert match is not None  # It was found by this pattern.
            if item and want:
                plan.change(doc.said(item, f"*{new}:* {want}"))
            else:
                plan.set(line, f"{match['lead']}*{new}:* {want}".rstrip())
            count += 1
    for old in removed:
        if old in lines:
            item = found["items"].get(old)
            plan.delete(lines[old][0], item.end if item else lines[old][0] + 1)
            count += 1
    if adds and found["line"] is not None:
        plan.insert(found["end"], [found["lead"] + line for line in adds])
    plan.apply(doc)
    if adds and found["line"] is None:
        if not text.strip():
            return "# Run notes\n\n- **Emphasis by track:**\n" + "".join(f"  - {line}\n" for line in adds), count
        runnotes.append(doc, ["- **Emphasis by track:**", *(f"  - {line}" for line in adds)])
    return doc.render(), count


def contact_parts(line: str) -> tuple[list[dict[str, Any]], str]:
    """A contact line's parts, each with what kind it reads as, and the separator it uses."""
    pieces = CONTACT_SEP.split(line)
    seps = pieces[1::2]
    parts, place = [], False
    for text in (piece.strip() for piece in pieces[0::2]):
        if not text:
            continue
        kind = ("email" if EMAIL.fullmatch(text) else "phone" if PHONE.fullmatch(text)
                else "link" if LINK.fullmatch(text) else "other" if place else "place")
        place = place or kind == "place"
        parts.append({"kind": kind, "text": text})
    return parts, seps[0] if seps else " · "


def _reader(texts: dict[str, Any]) -> Callable[[str], str]:
    """A source's text as the page has it drafted, or as saved for a file the Profile tab doesn't write."""
    by_path = {path: texts[key] for key, path in profile.FILES.items()}

    def read(rel: str) -> str:
        if rel in by_path:
            return by_path[rel]
        path = store.ROOT / rel
        return path.read_text(encoding="utf-8") if path.is_file() else ""
    return read


def view() -> dict[str, Any]:
    """What the section editors need beyond profile.view(): each section's own part, from the function it registered
    with @view_part, and whether to offer to start from the resume you have."""
    texts = {key: profile.read(key) for key in profile.FILES}
    try:
        cfg = _config(texts["config"])
    except ValueError:
        cfg = {}
    found: dict[str, Any] = {
        # Start with your resume, offered while there's no resume to start from: no employer in the Timeline,
        # or a master resume with nothing written in it.
        "import_offered": not factsdoc.Doc(texts["facts"]).timeline(profile.known_titles(cfg))[0]
                          or doctor.unwritten(texts["resume"]),
        "resume_unwritten": doctor.unwritten(texts["resume"]),
    }
    for step, part in VIEW_PARTS.items():
        for key, value in part(texts, cfg).items():
            if key in found:
                raise RuntimeError(f"The {step!r} section's view gives {key!r}, which another part already gives.")
            found[key] = value
    return found


def _begun_from(key: str, found: str) -> str | None:
    """The text of a file as the version `found` names it, from the copies History keeps, or None when it isn't kept."""
    if found == profile.version(""):
        return ""
    for entry in profile.history(limit=10_000):
        if entry["key"] == key and entry["kept"] and profile.version(text := profile.kept(key, entry["stamp"])) == found:
            return text
    return None


def _before_own_save(texts: dict[str, str], keys, based_on: dict[str, Any], saved: Any) -> dict[str, str]:
    """The files as a form that has saved once already began from them, for each its save changed. `saved` has the
    versions that save wrote, of those files alone: one at any other has changed since, and isn't in the answer."""
    versions = saved.get("versions") if isinstance(saved, dict) else None
    if not isinstance(versions, dict):
        return {}
    found = {}
    for key in keys:
        now = profile.version(texts[key])
        if based_on.get(key) != now == versions.get(key) and (text := _begun_from(key, str(based_on.get(key)))) is not None:
            found[key] = text
    return found


def draft(step: str, edits, based_on, saved=None) -> dict[str, Any]:
    """A section's form as the files it would write, without writing them.

    A form edited while its own save was on its way goes on from the files as they were before that save, line numbers
    and all, so its edits, the saved ones among them, are made to those, and what's left to write is what differs from
    the files now. `saved` is what that save wrote: the version of each file it changed, and how many changes it made."""
    if step not in DRAFTERS:
        raise ValueError("That section can't be edited here yet.")
    if not isinstance(edits, dict):
        raise ValueError("Nothing to draft.")
    keys = next(s["files"] for s in profile.STEPS if s["id"] == step)
    texts = {key: profile.read(key) for key in profile.FILES}
    based_on = based_on if isinstance(based_on, dict) else {}
    # The settings may have changed since, as after a save on Settings, where this section only reads them (#887). It's
    # refused if it would write them, since its form still has them as they were.
    earlier = _before_own_save(texts, keys, based_on, saved)
    profile.refuse_stale({key: texts[key] for key in keys if key != "config" and key not in earlier}, based_on)
    began = {**texts, **earlier}
    cfg = _config(began["config"])
    try:
        result = DRAFTERS[step](began, cfg, edits)
    except (factsdoc.FactsError, tomledit.EditError) as err:
        raise ValueError(str(err)) from err
    changes = {key: text for key, text in {**earlier, **result.texts}.items() if key in keys and text != texts[key]}
    count = result.count
    if earlier and isinstance(saved.get("count"), int):
        count -= saved["count"]
    if "config" in changes and "config" not in earlier:
        profile.refuse_stale({"config": texts["config"]}, based_on)
    for key, text in changes.items():
        profile._clean(key, text)  # Refused here as a save would refuse it, before you get as far as saving.
    return {
        "changes": changes,
        "count": max(count, 1) if changes else 0,
        "notes": result.notes,
        # A new workspace needs no code until it's set up, as confirm.require says.
        "code": [] if not confirm.asks() else
                confirm.summary(changes, texts),
        "diffs": [{"key": key, "path": profile.FILES[key], **_diff(texts[key], text)} for key, text in changes.items()],
        "preview": result.preview,
    }


class Unreadable(ValueError):
    """A change facts.md wouldn't read back as it was typed, with each role it wouldn't, as (employer, title)."""

    def __init__(self, roles: list[tuple[str, str]]) -> None:
        name, title = roles[0]
        super().__init__(f"facts.md wouldn't read “{title}” at {name} back as you typed it, so nothing was changed. A "
                         "comma in a title reads as where the place starts, unless your master resume already uses that title.")
        self.roles = roles


def _whole_employers(employers: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """The employers and roles read from a resume that Work history can take, and a line naming each one it can't, such as
    a career break with no title under it or a role with no dates, so one of those doesn't keep the others out (#567)."""
    from .sections.history import _role  # Here, since the sections import this module.

    kept: list[dict[str, Any]] = []
    told: list[str] = []

    def leave(what: str, why: str, then: str) -> None:
        told.append(f"{what} was left out of the Timeline of {profile.FILES['facts']}: {why} {then} in Work history after saving.")

    for employer in employers:
        name = employer["name"].strip()
        roles = []
        for role in employer["roles"]:
            try:
                _role(role)
                if not name:
                    raise ValueError("no employer was read for it.")
                roles.append(role)
            except ValueError as err:
                leave(f"“{role['title']}”" + (f" at {name}" if name else ""), str(err), "Add it")
        if name and not employer["roles"]:
            leave(f"“{name}”", "no title was read under it.", "If it was a job, add it with its title")
        if roles:
            kept.append({**employer, "roles": roles})
    return kept, told


def facts_from_resume(texts: dict[str, Any]) -> tuple[str, list[str], list[str]]:
    """facts.md with its Contact line and Timeline filled in from texts["resume"], where it has neither yet, worked out
    without writing anything. Each goes through its section's own drafter, so it's written and checked as a save from
    the Profile tab is, and nothing already in facts.md is changed. Returns the new text, what was filled in, such as
    "the Contact line", and why anything that couldn't be wasn't."""
    texts = dict(texts)
    filled: list[str] = []
    failed: list[str] = []
    path = profile.FILES["facts"]

    def fill(step: str, edits: dict[str, Any], what: str) -> None:
        try:
            try:
                result = DRAFTERS[step](texts, _config(texts["config"]), edits)
            except Unreadable as err:
                # A role facts.md wouldn't read back is left out on its own, and named, and the others go in (#567).
                left = set(err.roles)
                kept = [{**employer, "roles": [role for role in employer["roles"] if (employer["name"], role["title"]) not in left]}
                        for employer in edits["employers"]]
                edits = {**edits, "employers": [employer for employer in kept if employer["roles"]]}
                result = DRAFTERS[step](texts, _config(texts["config"]), edits) if edits["employers"] else Draft(texts, 0)
                failed.append(f"{_and([f'“{title}” at {name}' for name, title in err.roles])} "
                              f"{'was' if len(err.roles) == 1 else 'were'} left out of the Timeline of {path}: it reads "
                              "a comma in a title as where the place starts, unless the resume your drafts' headings are "
                              "checked against heads a role with that title. Add "
                              f"{'it' if len(err.roles) == 1 else 'them'} in Work history after saving.")
            facts = result.texts.get("facts", texts["facts"])
            # Only facts.md: the resume is the source here, so it stays as it was read.
            if facts != texts["facts"]:
                texts["facts"] = profile._clean("facts", facts)
                filled.append(what)
        except (ValueError, factsdoc.FactsError, tomledit.EditError) as err:
            failed.append(f"{what[0].upper()}{what[1:]} of {path} wasn't filled in: {err}")

    facts = factsdoc.Doc(texts["facts"])
    if facts.contact() is None:
        line = next((row[2:].strip() for row in texts["resume"].splitlines() if row.startswith("@ ")), "")
        parts = [part["text"] for part in contact_parts(line)[0]]
        if parts:
            fill("basics", {"contact": parts}, "the Contact line")
    if not factsdoc.Doc(texts["facts"]).timeline(profile.known_titles(_config(texts["config"])))[0]:
        employers: list[dict[str, Any]] = []
        for head in _heads(factsdoc.Doc(texts["resume"])):
            parts = head["parts"]
            dates = head["dates"]
            span = {"start": dates["start"] if dates else "", "end": dates["end"] if dates else ""}
            if head["level"] == 3:
                employers.append({"line": None, "name": parts[0], "roles": [], **span})
            else:
                if not employers:  # A role with no employer read above it, which is named rather than passed over.
                    employers.append({"line": None, "name": "", "roles": [], "start": "", "end": ""})
                place = parts[1] if len(parts) > (2 if dates else 1) else ""
                employers[-1]["roles"].append({"line": None, "title": parts[0], "place": place, **span})
        for employer in employers:
            # One role with no dates of its own has its employer's, as in "### Employer | dates" over "#### Title | Place".
            if len(employer["roles"]) == 1 and not employer["roles"][0]["start"]:
                employer["roles"][0].update(start=employer["start"], end=employer["end"])
        employers, left_out = _whole_employers(employers)
        failed += left_out
        if employers:
            edits: dict[str, Any] = {"employers": employers}
            # Education or certifications already in the Timeline are yours, so they're left as they are: the
            # drafter takes `other` as the whole list, and would drop any line it doesn't hold.
            if not factsdoc.Doc(texts["facts"]).timeline(profile.known_titles(_config(texts["config"])))[1]:
                edits["other"] = _labeled_lines(texts["resume"])
            fill("history", edits, "the Timeline")
    return texts["facts"], filled, failed


# The resume's sections whose lines go in the Timeline as labeled lines, such as **Education:**.
LABELED_SECTION = re.compile(r"(education|certifications?|certificates?|licen[sc]es?( (and|&) certifications?)?)", re.I)


def _labeled_lines(resume: str) -> list[dict[str, str]]:
    """Each bullet under the resume's Education or Certifications heading, as a Timeline line labeled with it."""
    found: list[dict[str, str]] = []
    label = ""
    for row in resume.splitlines():
        stripped = row.strip()
        if stripped.startswith("#"):
            heading = stripped.lstrip("#").strip()
            label = heading if stripped.startswith("## ") and LABELED_SECTION.fullmatch(heading) else ""
        # Only a top-level bullet: one indented under it is a detail of that line, such as honours, and each claim
        # still goes into the facts by hand.
        elif label and row[:2] in ("- ", "* ") and row[2:].strip():
            try:
                found.append({"label": label, "text": _one_line(row[2:], "A line")})
            except ValueError:
                continue  # Left for Work history, rather than keeping the roles out of the Timeline with it.
    return found


def fill_from_resume(reason: str) -> list[str]:
    """Fill the Contact line and the Timeline of facts.md from the master resume, where facts.md has neither yet, and
    return what to tell the person. For a resume that was just imported, so its contact details and work history
    aren't typed a second time."""
    texts = {key: profile.read(key) for key in profile.FILES}
    facts, filled, failed = facts_from_resume(texts)
    if filled:
        profile.write({"facts": facts}, profile.versions(), reason, step="history")
    path = profile.FILES["facts"]
    return [f"Filled in {what} of {path} from it. Check it on the Profile tab." for what in filled] + failed


def import_review(resume: str, based_on, name: str = "") -> dict[str, Any]:
    """What importing a resume would write, in the shape draft() returns: the master resume as read, and facts.md's
    Contact line and Timeline filled in from it where it has neither, as `import-resume --save` does. Nothing is
    written. It writes no achievements into facts.md: each claim still goes in by hand. With `name`, that becomes
    your name everywhere, as Name and contact would change it (#610)."""
    texts = {key: profile.read(key) for key in profile.FILES}
    keys = ("resume", "facts", "letter", *(["config"] if name else []))
    profile.refuse_stale({key: texts[key] for key in keys}, based_on if isinstance(based_on, dict) else {})
    after = {**texts, "resume": profile._clean("resume", resume)}
    # What it filled in isn't a note: the page says so in a sentence, and the diffs show it (#689).
    after["facts"], _filled, failed = facts_from_resume(after)
    # The cover letter takes the contact line the resume has, as Name and contact would put it there, so that section
    # has nothing left to propose after the import.
    try:
        letter = DRAFTERS["basics"](after, _config(after["config"]), {}).texts.get("letter", after["letter"])
        if letter != after["letter"]:
            after["letter"] = profile._clean("letter", letter)
    except (ValueError, factsdoc.FactsError, tomledit.EditError):
        pass
    notes = list(failed)
    if name:
        renamed = DRAFTERS["basics"](after, _config(after["config"]), {"name": name})
        after = {key: profile._clean(key, text) if text != after[key] else text for key, text in renamed.texts.items()}
        notes += renamed.notes
    changes = {key: after[key] for key in keys if after[key] != texts[key]}
    return {
        "changes": changes,
        "count": len(changes),
        "notes": notes,
        "code": [] if not confirm.asks() else
                confirm.summary(changes, texts),
        "diffs": [{"key": key, "path": profile.FILES[key], **_diff(texts[key], text)} for key, text in changes.items()],
    }


def with_contact(text: str, contact: str) -> str | None:
    """A master resume or letter with “@ contact” put under its name, and under its headline if one follows the name.
    None when it has a contact line already, or no “# Name” line near the top to put one under."""
    lines = text.splitlines(keepends=True)
    if not contact or any(row.startswith("@ ") for row in lines):
        return None
    name = next((i for i, row in enumerate(lines[:6]) if row.startswith("# ")), None)
    if name is None:
        return None
    end = "\r\n" if lines[name].endswith("\r\n") else "\n"
    at = name + 1
    if at < len(lines) and lines[at].startswith("= "):
        at += 1
    if not lines[at - 1].endswith("\n"):
        lines[at - 1] += end
    lines.insert(at, f"@ {contact}{end}")
    return "".join(lines)


def _value(text: str) -> str:
    try:
        return factsdoc.month_value(text)
    except factsdoc.FactsError:
        return text


def _section_end(doc: factsdoc.Doc, section: factsdoc.Section) -> int:
    at = section.end
    while at > section.start + 1 and not doc.bare(at - 1).strip():
        at -= 1
    return at


def _heads(doc: factsdoc.Doc) -> list[dict[str, Any]]:
    """The resume's ### employer and #### role headings, read as name or title, place and date values."""
    found = []
    for index in range(len(doc.lines)):
        row = doc.bare(index)
        stripped = row.strip()
        level = 4 if stripped.startswith("#### ") else 3 if stripped.startswith("### ") else 0
        if not level:
            continue
        parts = HEADING_PARTS.split(stripped[level + 1:].strip())
        dates = factsdoc.DATES.fullmatch(parts[-1]) if len(parts) > 1 else None
        found.append({"line": index, "level": level, "parts": parts, "dates": dates,
                      "start": _value(dates["start"]) if dates else None, "end": _value(dates["end"]) if dates else None,
                      "prefix": row[:len(row) - len(row.lstrip())] + "#" * level + " "})
    return found


def _pattern(raw) -> str:
    pattern = _one_line(raw, "A pattern")
    if not pattern:
        raise ValueError("A pattern can't be empty.")
    if len(pattern) > MAX_PATTERN:
        raise ValueError(f"A pattern can be at most {MAX_PATTERN} characters.")
    try:
        compiled = re.compile(pattern, re.I)
    except re.error as err:
        raise ValueError(f"{pattern!r} isn't a pattern Pyrite can read ({err}).") from None
    if compiled.search(""):
        raise ValueError(f"{pattern!r} matches nothing at all, so it would block every draft.")
    return pattern


def _fact_notes(texts: dict[str, Any], cfg: dict[str, Any], facts: list[str]) -> list[str]:
    """New facts that name something on Never mention or Haven't done, judged against the fact bank as it was read,
    so it's pointed out before they're added."""
    notes = []
    guard = checks.with_listed(cfg.get("guard", {}), cfg, _reader(texts))
    for fact in facts:
        for hit in checks.explain(fact, guard)["hits"]:
            words = matchable(fact)[hit["start"]:hit["end"]]
            if hit["kind"] == "never":
                notes.append(f"“{fact}” names “{words}”, which is on Never mention, so any draft that uses it will be blocked.")
            elif hit["kind"] == "claim":
                notes.append(f"“{fact}” claims “{words}”, which is on Haven't done. Take it off that list first if it's now true.")
    return notes


def _and(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


# Last, since each section's module imports what it shares from here. Importing the package loads every section in it.
from . import sections  # noqa: E402,F401
