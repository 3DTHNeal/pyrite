"""Emphasis by track in run-notes.md: what drafts lead with for each role type, in the candidate's own words."""
import re
from typing import Any

from . import factsdoc

# The "**Emphasis by track:**" bullet in run-notes.md, and one track's line under it: "  - *AI systems:* the agents lead."
BULLET = re.compile(r"(?P<indent>[ \t]*)[-*][ \t]+\*\*Emphasis by track:?\*\*:?")
# The same list under a heading of its own, "## Emphasis by track", whose lines aren't indented: "- *AI systems:* ...".
HEADING = re.compile(r"(?P<marks>#{2,6})[ \t]+Emphasis by track:?\s*", re.I)
LINE = re.compile(r"(?P<lead>[ \t]*[-*][ \t]+)\*(?P<name>[^*\r\n]+?):?\*:?[ \t]*(?P<text>.*)")
ANY_HEADING = re.compile(r"(?P<marks>#{1,6})[ \t]+\S")


def read(text: str) -> dict[str, Any]:
    """The Emphasis by track bullet or heading in run-notes.md: its line, where the lines under it end, how they
    start, and each track's line and text by name."""
    doc = factsdoc.Doc(text)
    for index in range(len(doc.lines)):
        match = BULLET.match(doc.bare(index))
        if not match:
            continue
        tracks: dict[str, tuple[int, str]] = {}
        lead = ""
        end = index + 1
        while end < len(doc.lines) and doc.bare(end).strip() and \
                len(doc.bare(end)) - len(doc.bare(end).lstrip()) > len(match["indent"]):
            line = LINE.fullmatch(doc.bare(end))
            if line:
                tracks.setdefault(line["name"].strip(), (end, line["text"].strip()))
                lead = lead or line["lead"]
            end += 1
        return {"line": index, "end": end, "lead": lead or f"{match['indent']}  - ", "tracks": tracks}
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
                tracks.setdefault(line["name"].strip(), (at, line["text"].strip()))
                lead, end = lead or line["lead"], at + 1
        return {"line": index, "end": end, "lead": lead or "- ", "tracks": tracks}
    return {"line": None, "end": len(doc.lines), "lead": "  - ", "tracks": {}}


def tracks(text: str) -> list[tuple[str, str]]:
    """Each track under Emphasis by track in run-notes.md, as its name and what it says to lead with, in order."""
    found = read(text)["tracks"]
    return [(name, said) for name, (_, said) in sorted(found.items(), key=lambda item: item[1][0])]
