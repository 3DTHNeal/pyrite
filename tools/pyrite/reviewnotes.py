"""Your reasons for what you've reviewed, kept in facts.md as notes the drafter reads and the fact check reads past.

A reason you give for whitelisting a gap, or a line under Unsupported that no pattern blocks, is evidence about you:
"the largest team I led was 7" says more than a bare "Team size". So it goes into facts.md, under Unsupported, as an
<!-- comment -->. The drafter reads the whole file, so it has the reason when it words a gap. The assay reads the file
without its comments (assay.factbank.uncommented), and nothing under Unsupported approves a claim anyway, so a reason
can never let a draft say more. A line's reason sits under its bullet; a gap's, which has no line, at the section's end.
"""
import re
from datetime import date

from assay import factbank

from . import factsdoc

UNSUPPORTED_TITLE = "Unsupported, so don't claim without new evidence"
_LINE_NOTE = re.compile(r"[ \t]*<!-- Reviewed \d{4}-\d{2}-\d{2}: .*-->[ \t]*")


def _gap_note(label: str) -> re.Pattern[str]:
    return re.compile(rf"<!-- Reviewed gap “{re.escape(_safe(label))}”, \d{{4}}-\d{{2}}-\d{{2}}: (?P<said>.*?) ?-->[ \t]*")


def _safe(text: str) -> str:
    """Text that can't end the comment it's put in early: "--" can't appear inside one."""
    text = re.sub(r"\s+", " ", text).strip()
    while "--" in text:
        text = text.replace("--", "–")
    return text


def _reading(text: str) -> tuple[list[str], list[str], list[str]]:
    def lines(part: str) -> list[str]:
        return [line.strip() for line in part.splitlines() if line.strip()]
    return lines(factbank.claimable(text)), lines(factbank.do_not_use(text)), factbank.unsupported_claims(text)


def _checked(before: str, after: str) -> str:
    """`after`, once it's plain the fact check reads it as it reads `before`: the same facts approved, the same names
    never to use and the same claims unsupported. A comment left open elsewhere in the file would be closed by a note's
    own end, which could bring commented-out text back, so then nothing is changed."""
    if _reading(after) != _reading(before):
        raise ValueError("Your reason can't go into facts.md without changing what the fact check reads there, most likely "
                         "because a <!-- comment in it is never closed. Nothing was changed. Close that comment in facts.md, "
                         "then try again.")
    return after


def _key(line: str) -> str:
    return re.sub(r"\s+", " ", line).strip().casefold()


def _unsupported(doc: factsdoc.Doc) -> factsdoc.Section | None:
    return next((s for s in doc.sections() if s.kind == "excluded" and s.title.lower().startswith("unsupported")), None)


def _item(doc: factsdoc.Doc, line: str) -> factsdoc.Item | None:
    section = _unsupported(doc)
    return next((item for item in doc.items(section) if _key(factsdoc.split_id(item.text)[0]) == _key(line)), None) if section else None


def without_line_note(facts: str, line: str) -> str:
    """facts.md without the reason under this Unsupported line, or as it is when there's none."""
    doc = factsdoc.Doc(facts)
    item = _item(doc, line)
    if item is None:
        return facts
    for index in range(item.end - 1, item.line, -1):
        if _LINE_NOTE.fullmatch(doc.bare(index)):
            doc.delete(index, index + 1)
    return _checked(facts, doc.render())


def with_line_note(facts: str, line: str, reason: str, day: date | None = None) -> str:
    """facts.md with this reason under the Unsupported line it's for, in place of any it had. Unchanged when the line
    isn't under Unsupported in facts.md, as when another of your sources lists it."""
    doc = factsdoc.Doc(without_line_note(facts, line))
    item = _item(doc, line)
    if item is None:
        return facts
    # Indented past its bullet, so it reads as part of that line however deep the bullet is.
    doc.insert(item.end, [f"{'  ' * (item.level + 1)}<!-- Reviewed {(day or date.today()).isoformat()}: {_safe(reason)} -->"])
    return _checked(facts, doc.render())


def kept(said: str) -> str:
    """What a note keeps of these words."""
    return _safe(said)


def gap_note(facts: str, label: str) -> str:
    """What the note kept for this gap says, or "" when there's none."""
    doc = factsdoc.Doc(facts)
    section = _unsupported(doc)
    lines = [doc.bare(index) for index in range(section.start + 1, section.end)] if section else []
    return next((match["said"] for line in lines if (match := _gap_note(label).fullmatch(line))), "")


def without_gap_note(facts: str, label: str) -> str:
    """facts.md without the reason kept for this gap."""
    doc = factsdoc.Doc(facts)
    section = _unsupported(doc)
    if section is None:
        return facts
    note = _gap_note(label)
    for index in range(section.end - 1, section.start, -1):
        if note.fullmatch(doc.bare(index)):
            doc.delete(index, index + 1)
    return _checked(facts, doc.render())


def with_gap_note(facts: str, label: str, reason: str, day: date | None = None) -> str:
    """facts.md with the reason for whitelisting this gap at the end of Unsupported, in place of any it had, making the
    section if there isn't one."""
    doc = factsdoc.Doc(without_gap_note(facts, label))
    section = _unsupported(doc) or doc.add_section(UNSUPPORTED_TITLE)
    # After the section's last line, and after the gap notes already there. Not at the section's end: a heading inside a
    # comment further down still ends the section as factsdoc reads it, and a note there would close that comment.
    items = doc.items(section)
    at = max((item.end for item in items), default=section.start + 1)
    while at < section.end and doc.bare(at).startswith("<!-- Reviewed gap "):
        at += 1
    doc.insert(at, [f"<!-- Reviewed gap “{_safe(label)}”, {(day or date.today()).isoformat()}: {_safe(reason)} -->"])
    return _checked(facts, doc.render())
