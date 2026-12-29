"""run-notes.md, where the code reads it: Emphasis by track, what drafts lead with for each role type in the candidate's
own words, and where the My roles section is, which myroles.py keeps.

My roles is written last in the file, so whatever else adds a line goes through `append()`, or the line would read as
part of its last role and go with it."""
import re
from typing import Any

from assay.factbank import COMMENT

from . import factsdoc

MY_ROLES = "My roles"

# The "**Emphasis by track:**" bullet in run-notes.md, and one track's line under it: "  - *AI systems:* the agents lead."
BULLET = re.compile(r"(?P<indent>[ \t]*)[-*][ \t]+\*\*Emphasis by track:?\*\*:?")
# The same list under a heading of its own, "## Emphasis by track", whose lines aren't indented: "- *AI systems:* ...".
HEADING = re.compile(r"(?P<marks>#{2,6})[ \t]+Emphasis by track:?\s*", re.I)
LINE = re.compile(r"(?P<lead>[ \t]*[-*][ \t]+)\*(?P<name>[^*\r\n]+?):?\*:?[ \t]*(?P<text>.*)")
ANY_HEADING = re.compile(r"(?P<marks>#{1,6})[ \t]+\S")
TOP_HEADING = re.compile(r"#{1,2}[ \t]+\S")


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def commented(doc: factsdoc.Doc) -> set[int]:
    """The lines a <!-- comment --> starts, ends or runs through, when it holds more than one or the whole of one."""
    found: set[int] = set()
    text, starts, at = doc.render(), [], 0
    for line in doc.lines:
        starts.append(at)
        at += len(line)
    for match in COMMENT.finditer(text):
        first = max(i for i, start in enumerate(starts) if start <= match.start())
        last = max(i for i, start in enumerate(starts) if start < match.end())
        if last > first or doc.bare(first).strip() == match.group():
            found.update(range(first, last + 1))
    return found


def my_roles(doc: factsdoc.Doc) -> factsdoc.Section | None:
    """The My roles section: from its heading to the next at its level or above, past any that's commented out."""
    hidden = commented(doc)
    found = next((s for s in doc.sections() if s.title.strip().lower() == MY_ROLES.lower() and s.start not in hidden), None)
    if found:
        found.end = next((at for at in range(found.start + 1, len(doc.lines))
                          if at not in hidden and TOP_HEADING.match(doc.bare(at))), len(doc.lines))
    return found


def append(doc: factsdoc.Doc, lines: list[str]) -> None:
    """Add lines at the end of the run notes, or above My roles."""
    found = my_roles(doc)
    doc.insert(found.start if found else len(doc.lines), [*lines, ""] if found else lines)


def for_prompt(text: str) -> str:
    """The run notes as a run is given them: without My roles, whose picks for this job the prompt says itself. Another
    role's would compete with them, and one whose fact is gone would still read as something to lead with."""
    doc = factsdoc.Doc(text)
    found = my_roles(doc)
    if found:
        doc.delete(found.start, found.end)
    return doc.render()


def emphasis(text: str) -> dict[str, Any]:
    """The Emphasis by track bullet or heading in run-notes.md: its line, where the lines under it end, how they
    start, and each track's line and whole text by name, with its bullet as factsdoc reads one."""
    doc = factsdoc.Doc(text)
    items: dict[str, factsdoc.Item] = {}

    def track(line: re.Match[str], at: int, end: int) -> tuple[int, str]:
        """A track's line, and what it says over every line it's wrapped onto."""
        item = doc.item_at(at, end)
        whole = LINE.fullmatch(f"- {item.text}") if item else None
        if item and whole:
            items.setdefault(line["name"].strip(), item)
        return at, (whole or line)["text"].strip()

    for index in range(len(doc.lines)):
        match = BULLET.match(doc.bare(index))
        if not match:
            continue
        tracks: dict[str, tuple[int, str]] = {}
        lead = ""
        end = index + 1
        stop = next((at for at in range(end, len(doc.lines)) if not doc.bare(at).strip() or _indent(doc.bare(at)) <= len(match["indent"])),
                    len(doc.lines))
        while end < stop:
            line = LINE.fullmatch(doc.bare(end))
            if line:
                tracks.setdefault(line["name"].strip(), track(line, end, stop))
                lead = lead or line["lead"]
            end += 1
        return {"line": index, "end": end, "lead": lead or f"{match['indent']}  - ", "tracks": tracks, "items": items}
    for index in range(len(doc.lines)):
        heading = HEADING.fullmatch(doc.bare(index))
        if not heading:
            continue
        tracks, lead, end = {}, "", index + 1
        for at in range(index + 1, len(doc.lines)):
            above = ANY_HEADING.match(doc.bare(at))
            if above and len(above["marks"]) <= len(heading["marks"]):
                break
            line = LINE.fullmatch(doc.bare(at))
            if line:
                tracks.setdefault(line["name"].strip(), track(line, at, len(doc.lines)))
                item = items.get(line["name"].strip())
                lead, end = lead or line["lead"], max(at + 1, item.end if item and item.line == at else 0)
            elif end == at > index + 1 and doc.bare(at).strip() and _indent(doc.bare(at)) > _indent(lead):
                end = at + 1  # The rest of the line above, wrapped, or a list under it.
        return {"line": index, "end": end, "lead": lead or "- ", "tracks": tracks, "items": items}
    return {"line": None, "end": len(doc.lines), "lead": "  - ", "tracks": {}, "items": {}}


def lines_for(names: list[str], lines: list[str]) -> dict[str, str]:
    """The name each role type's line has under Emphasis by track, for those with one: exactly its own, or else the first
    that's its own but for the case, unless that's another role type's."""
    found = {name: name for name in names if name in lines}
    for name in names:
        line = next((line for line in lines if line not in found.values() and line.lower() == name.lower()), None)
        if line is not None:
            found.setdefault(name, line)
    return found


def emphasis_tracks(text: str) -> list[tuple[str, str]]:
    """Each track under Emphasis by track in run-notes.md, as its name and what it says to lead with, in order."""
    found = emphasis(text)["tracks"]
    return [(name, said) for name, (_, said) in sorted(found.items(), key=lambda item: item[1][0])]
