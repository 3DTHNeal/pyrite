"""facts.md as sections and bullets, read and written without losing a byte.

The fact bank is Markdown written by hand, and the Profile tab changes it a line at a time. Every line is kept exactly
as it was read, ending included, so an unchanged document renders to the same bytes and a change touches only the
lines it's about. Which lines are facts is the assay's to say, so its own patterns decide it here: a comment is out
however many lines it runs over, and a heading at any level can start what approves nothing (#785). The Timeline is also
read as employers and roles, since Work history edits those, but a line that doesn't read as either is left alone rather
than guessed at.
"""
import re
from collections.abc import Collection
from dataclasses import dataclass, field

from assay.binding import fact_ids
from assay.factbank import COMMENT, CONTACT_SECTION, DO_NOT_USE_SECTION, EXCLUDED_SECTION, FACT_ID, HEADING

from . import confirmed

BULLET = re.compile(r"(?P<indent>[ \t]*)[-*][ \t]+(?P<text>.*?)\s*$")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
MONTH = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?"
DATES = re.compile(rf"(?P<start>{MONTH} \d{{4}}|\d{{4}})(?P<sep>\s*(?:[–—-]|to)\s*)"
                   rf"(?P<end>{MONTH} \d{{4}}|\d{{4}}|[Pp]resent|[Nn]ow)")
BOLD = re.compile(r"\*\*(?P<bold>.+?)\*\*")
# What starts something of its own in Markdown rather than carrying on the bullet above it, as wrapped text does.
OTHER_BLOCK = re.compile(r"[ \t]*(?:[+>|]|<!--|\d+[.)][ \t]|`{3}|~{3}|(?:[-*_][ \t]*){3,}$)")
# Words left out of an id made from a fact's wording, so "Managed a team of 7" is managed-team-7.
ID_SKIP = frozenset(["a", "an", "and", "as", "at", "by", "for", "from", "in", "into", "of", "on", "or", "over", "the", "to", "with"])
ID_WORDS = 3


def split_id(text: str) -> tuple[str, str]:
    """A fact's wording and its id, `{#id}` at the end of its line, which a draft cites it by. No id is ""."""
    match = FACT_ID.search(text)
    return (text[:match.start()].rstrip(), match.group(1)) if match else (text, "")


def ids_in(text: str) -> set[str]:
    """The ids of facts a draft can cite: as the assay reads them, so not in a comment or under Do not use or
    Unsupported. Binding is on once there's one."""
    return set(fact_ids(text))


def uncited(item: "Item") -> bool:
    """Whether a draft can't cite all of a fact: it has no id, or it's wrapped, and the assay reads an id by line, so the
    figures on its other lines are bound to nothing (#786)."""
    return item.level == 0 and (not split_id(item.text)[1] or len(item.own) > 1)


def without_id_count(text: str) -> int:
    """How many facts a draft can't cite, or not all of, which it must once the bank uses ids."""
    doc = Doc(text)
    return sum(uncited(item) for section in doc.sections() if section.kind == "facts" for item in doc.items(section))


def new_id(wording: str, taken: set[str]) -> str:
    """An id for a fact, from the first words of its wording, that no other fact has. It's added to `taken`."""
    words = [w for w in re.findall(r"[a-z0-9]+", wording.lower()) if w not in ID_SKIP][:ID_WORDS] or ["fact"]
    base = "-".join(words)[:36].strip("-") or "fact"
    found, n = base, 2
    while found in taken:
        found, n = f"{base}-{n}", n + 1
    taken.add(found)
    return found


class FactsError(ValueError):
    """A change that can't be made to facts.md as it's written, so nothing was changed."""


@dataclass
class Row:
    """A line as the assay reads it, without comments. One that a comment runs through takes in every line of the
    comment, since what's before it and what's after it then read as one."""
    start: int
    end: int
    text: str
    parts: list[tuple[int, int, str]]  # Each piece of the text: the line it's on, where in that line, and what it says.

    def at(self, position: int) -> tuple[int, int]:
        """The line and column the character at `position` of the text is at."""
        for line, column, text in self.parts:
            if position < len(text):
                return line, column + position
            position -= len(text)
        line, column, text = self.parts[-1]
        return line, column + len(text)

    @property
    def commented(self) -> bool:
        return self.end - self.start > 1 or len(self.parts) != 1 or self.parts[0][1] > 0


@dataclass
class Section:
    title: str
    start: int  # The heading's line.
    end: int  # The line after the section's last.
    level: int = 2
    # The title of the section this one is the rest of, whose rule it goes by: one that picks up again after a
    # sub-heading that approves nothing goes on being what it was.
    within: str = ""

    @property
    def rule(self) -> str:
        return self.within or self.title

    @property
    def kind(self) -> str:
        """contact, timeline, excluded (approves nothing), confirmed (lines you confirmed as honest, which approve
        nothing either) or facts."""
        title = self.rule.lower()
        if EXCLUDED_SECTION.match(title):
            return "excluded"
        if confirmed.SECTION.match(title):
            return "confirmed"
        if title.startswith("contact") or CONTACT_SECTION.match(title):
            return "contact"
        if title.startswith("timeline"):
            return "timeline"
        return "facts"

    @property
    def never(self) -> bool:
        """Whether an excluded section lists what's never to be named, rather than what isn't true."""
        return bool(DO_NOT_USE_SECTION.match(self.rule))


@dataclass
class Item:
    """A bullet, with any lines that continue it or sit under it. `text` is the whole of what it says, however many
    lines it's wrapped over, without comments, and with its id at the end."""
    line: int
    level: int
    text: str
    end: int
    own: list[Row] = field(default_factory=list)  # The rows its text is on: its bullet's, and any it wraps onto.


@dataclass
class Role:
    line: int
    text: str  # The whole line, without its ending.
    title: str
    place: str
    start: str
    end: str
    note: str
    head: tuple[int, int]  # Where the title and place are in the line.
    start_at: tuple[int, int]
    end_at: tuple[int, int]


@dataclass
class Employer:
    line: int
    name: str
    start: str
    end: str
    roles: list[Role] = field(default_factory=list)
    single: bool = False  # Written on one line, "**Name,** Title, Place, dates", with no roles under it.


@dataclass
class Labeled:
    """A Timeline line such as "**Education:** ..." that isn't an employer."""
    line: int
    label: str
    text: str


def month_text(value: str) -> str:
    """'2023-01' as 'Jan 2023'. An empty value is the present."""
    if not value:
        return "Present"
    match = re.fullmatch(r"(\d{4})-(\d{2})", value)
    if not match or not 1 <= int(match[2]) <= 12:
        raise FactsError(f"{value!r} isn't a month. Use the form 2023-01.")
    return f"{MONTHS[int(match[2]) - 1]} {match[1]}"


def month_value(text: str) -> str:
    """'Jan 2023' as '2023-01', a bare year as '2023', and the present as ''."""
    text = text.strip()
    if text.lower() in ("present", "now"):
        return ""
    match = re.fullmatch(rf"({MONTH}) (\d{{4}})", text)
    if match:
        return f"{match[2]}-{MONTHS.index(match[1][:3]) + 1:02d}"
    if re.fullmatch(r"\d{4}", text):
        return text
    raise FactsError(f"{text!r} isn't a month and year.")


class Doc:
    def __init__(self, text: str):
        self.lines = text.splitlines(keepends=True)
        self.eol = "\r\n" if "\r\n" in text else "\n"
        self._rows: list[Row] | None = None

    def render(self) -> str:
        return "".join(self.lines)

    def bare(self, index: int) -> str:
        return self.lines[index].rstrip("\r\n")

    # ---------- reading ----------

    def rows(self) -> list[Row]:
        """The lines as the assay reads them."""
        if self._rows is not None:
            return self._rows
        found: list[Row] = []
        spans = [match.span() for match in COMMENT.finditer(self.render())]
        offset, inside = 0, False
        for index, whole in enumerate(self.lines):
            bare = self.bare(index)
            if inside:
                row = found[-1]
                row.end = index + 1
            else:
                row = Row(index, index + 1, "", [])
                found.append(row)
            at, stop = offset, offset + len(bare)
            while spans and spans[0][0] < stop:
                start, end = spans[0]
                if start > at:
                    row.parts.append((index, at - offset, bare[at - offset:start - offset]))
                at = max(at, min(end, stop))
                if end > stop:
                    break
                spans.pop(0)
            if at < stop or not row.parts:
                row.parts.append((index, at - offset, bare[at - offset:]))
            offset += len(whole)
            # A comment that takes in this line's ending joins the next line to it.
            inside = bool(spans) and spans[0][0] < offset
        for row in found:
            row.text = "".join(text for _, _, text in row.parts)
        self._rows = found
        return found

    def sections(self) -> list[Section]:
        """Each run of lines that goes by one rule, by the heading above it: every ## heading, one at any level that
        starts what approves nothing, and the heading after that, where the section above it picks up again. Inside Do
        not use, Unsupported or Confirmed lines a deeper heading is part of it, as the assay has it."""
        found: list[Section] = []
        above: list[Section] = []  # The sections approving nothing that the line is inside, outermost first.
        parent = ""  # The ## section around them, whose rule its later sub-headings go back to.
        for row in self.rows():
            match = HEADING.match(row.text)
            if not match:
                continue
            level, title = len(match[1]), match[2].strip()
            section = Section(title, row.at(match.start(1))[0], len(self.lines), level)
            left = False
            while above and (level <= above[-1].level or (level <= 2 and above[-1].kind == "contact")):
                above.pop()
                left = True
            special = section.kind in ("excluded", "confirmed", "contact")
            if special and above and above[0].kind == "excluded" and section.kind != "excluded":
                special = False  # It's inside what approves nothing already.
            if not special and not left and level > 2:
                continue
            if above and not special:
                if not left:
                    continue
                section.within = above[-1].rule
            elif special:
                above.append(section)
            elif level > 2:
                section.within = parent
            if level <= 2:
                parent = section.title
            if found:
                found[-1].end = row.start
            found.append(section)
        # A # heading is mostly the file's own title. It holds facts only when there are some right under it.
        return [s for s in found if s.level > 1 or s.kind != "facts" or self.items(s)]

    def section(self, name: str) -> Section | None:
        """The first section whose title starts with `name`, ignoring case."""
        name = name.lower()
        return next((s for s in self.sections() if s.title.lower().startswith(name)), None)

    def themes(self) -> list[tuple[str, list[Item]]]:
        """Each section of facts by its title, with its facts, those after a sub-heading that approves nothing included."""
        found: list[tuple[str, list[Item]]] = []
        for section in self.sections():
            if section.kind != "facts":
                continue
            if section.within and found and found[-1][0] == section.within:
                found[-1][1].extend(self.items(section))
            else:
                found.append((section.title, self.items(section)))
        return found

    def excluded(self, never: bool) -> list[Section]:
        """Every section of what's never to be named (`never`), or of what isn't true, in order."""
        return [s for s in self.sections() if s.kind == "excluded" and s.never == never]

    def listed(self, section: Section) -> list[str]:
        """Everything a section says under its headings: each bullet's text, without its id, and any line that isn't on
        a bullet."""
        items = self.items(section)
        own = {row.start for item in items for row in item.own}
        others = [row.text.strip() for row in self.rows() if section.start < row.start and row.end <= section.end
                  and row.start not in own and not HEADING.match(row.text)]
        return [*(split_id(item.text)[0] for item in items), *(text for text in others if text)]

    def off_limits(self) -> set[tuple[bool, str]]:
        """Every line that approves nothing, with whether it's never to be named rather than not true."""
        return {(section.never, line) for section in self.sections() if section.kind == "excluded" for line in self.listed(section)}

    def row_of(self, line: int) -> Row:
        """The row a line is in, whose start and end are where something can be put above or below it without landing
        inside a comment."""
        return next(row for row in self.rows() if row.start <= line < row.end)

    def items(self, section: Section) -> list[Item]:
        rows = [row for row in self.rows() if section.start < row.start and row.end <= section.end]
        return self._items(rows, wraps=section.kind != "timeline")

    def item_at(self, line: int, end: int) -> Item | None:
        """The bullet on `line`, with what's under it down to `end`."""
        rows = [row for row in self.rows() if line <= row.start and row.end <= end]
        return next((item for item in self._items(rows) if item.line == line), None)

    def _items(self, rows: list[Row], wraps: bool = True) -> list[Item]:
        """The bullets on these rows. A bullet's text wraps onto the lines after it: those indented past it and, with
        `wraps`, those that aren't but that Markdown reads as the rest of it all the same."""
        found: list[Item] = []
        for index, row in enumerate(rows):
            match = BULLET.fullmatch(row.text)
            if not match:
                continue
            indent = len(match["indent"].expandtabs(2))
            own, end, open_, loose = [row], row.end, True, wraps
            for below in rows[index + 1:]:
                text = below.text
                bare = self.bare(below.start)
                bullet = BULLET.fullmatch(text)
                if not bare.strip() or HEADING.match(text) or (bullet and len(bullet["indent"].expandtabs(2)) // 2 <= indent // 2):
                    break
                under = len(bare) - len(bare.lstrip()) > indent
                if bullet:
                    open_ = False
                elif not text.strip():
                    if not under:
                        break  # A comment of its own.
                    loose = False  # What isn't indented after one is a line of its own.
                elif OTHER_BLOCK.match(text):
                    if not under:
                        break
                    open_ = False
                elif not under and not loose:
                    break
                elif open_:
                    own.append(below)
                end = below.end
            said = _whole_text(match["text"], own)
            if said:  # One with only a comment says nothing.
                found.append(Item(row.at(match.end("indent"))[0], indent // 2, said, end, own))
        return found

    def contact(self) -> tuple[int, str] | None:
        """The contact line: the first line of text under ## Contact, past any <!-- comment --> saying what goes there."""
        section = self.section("contact")
        if not section:
            return None
        for row in self.rows():
            if row.start > section.start and row.end <= section.end and row.text.strip():
                line = row.at(len(row.text) - len(row.text.lstrip()))[0]
                return line, self.bare(line).strip()
        return None

    # ---------- the Timeline ----------

    def timeline(self, titles: tuple[str, ...] = ()) -> tuple[list[Employer], list[Labeled], list[int]]:
        """Employers with their roles, labeled lines such as Education, and the lines that read as neither.

        `titles` are job titles known to be right, such as the master resume's, which settle where a title that has a
        comma in it ends and its place begins."""
        section = self.section("timeline")
        employers: list[Employer] = []
        labeled: list[Labeled] = []
        unread: list[int] = []
        if not section:
            return employers, labeled, unread
        for item in self.items(section):
            if item.level > 0:
                continue
            employer = self._employer(item, titles)
            if isinstance(employer, Employer):
                employers.append(employer)
            elif isinstance(employer, Labeled):
                labeled.append(employer)
            else:
                unread.append(item.line)
        return employers, labeled, unread

    def _employer(self, item: Item, titles: tuple[str, ...]) -> Employer | Labeled | None:
        line = self.bare(item.line)
        bold = BOLD.search(line)
        if not bold:
            return None
        inside = bold["bold"].strip()
        if inside.endswith(":"):
            label = BOLD.search(item.text)
            return Labeled(item.line, inside[:-1].strip(), item.text[label.end():].strip()) if label else None
        if inside.endswith(","):
            role = _role(item.line, line, bold.end(), titles)
            if not role:
                return None
            return Employer(item.line, inside[:-1].strip(), role.start, role.end, [role], single=True)
        dates = _last_dates(inside)
        if not dates:
            return None
        employer = Employer(item.line, inside[:dates.start()].rstrip(" ,"), dates["start"], dates["end"])
        for row in self.rows():
            match = BULLET.fullmatch(row.text) if item.line < row.start and row.end <= item.end else None
            if match:
                index = row.at(match.start("text"))[0]
                role = _role(index, self.bare(index), len(match["indent"]) + 2, titles)
                if role:
                    employer.roles.append(role)
        return employer

    # ---------- writing ----------

    def set_line(self, index: int, text: str) -> None:
        """Replace one line's text, keeping its line ending."""
        old = self.lines[index]
        ending = old[len(old.rstrip("\r\n")):] or self.eol
        if "\n" in text or "\r" in text:
            raise FactsError("One line can't hold a line break.")
        self.lines[index] = text + ending
        self._rows = None

    def insert(self, index: int, texts: list[str]) -> None:
        if index > 0 and not self.lines[index - 1].endswith("\n"):
            self.lines[index - 1] += self.eol
        self.lines[index:index] = [text + self.eol for text in texts]
        self._rows = None

    def delete(self, start: int, end: int) -> None:
        del self.lines[start:end]
        self._rows = None

    def said(self, item: Item, text: str) -> tuple[dict[int, str], list[tuple[int, int]]]:
        """The changes that make a bullet say `text` on one line: each line to set, and the lines to take out, those its
        old text was wrapped onto. Comments beside the old text stay, after the new, and so does everything under it."""
        bullet = BULLET.fullmatch(item.own[0].text)
        assert bullet is not None  # An item's first row is one.
        return self._said(item.own, bullet.start("text"), text)

    def retitled(self, section: Section, title: str) -> tuple[dict[int, str], list[tuple[int, int]]]:
        """The changes that give a section another title, its marks and any comment beside it as they were."""
        row = self.row_of(section.start)
        heading = HEADING.match(row.text)
        assert heading is not None  # A section starts at one.
        return self._said([row], heading.start(2), title)

    def _said(self, rows: list[Row], at: int, text: str) -> tuple[dict[int, str], list[tuple[int, int]]]:
        lines: dict[int, str] = {}
        gone: list[tuple[int, int]] = []
        first, column = rows[0].at(at)
        for row in rows:
            for index in range(row.start, row.end):
                parts = [(start, start + len(part)) for line, start, part in row.parts if line == index and part.strip()]
                if index < first or not (parts or index == first):
                    continue  # Only a comment.
                bare, notes, done = self.bare(index), [], column if index == first else 0
                for start, end in parts:
                    notes.append(bare[done:max(done, start)])
                    done = max(done, end)
                kept = " ".join(note.strip() for note in (*notes, bare[done:]) if note.strip())
                if index == first:
                    lines[index] = bare[:column] + text.strip() + (f" {kept}" if kept else "")
                elif kept:
                    lines[index] = bare[:len(bare) - len(bare.lstrip())] + kept
                else:
                    gone.append((index, index + 1))
        return lines, gone

    def under(self, row: Row, level: int = 3, ends: Collection[int] = ()) -> list[Row]:
        """A heading's row and those under it, down to the next heading of `level` or above, or to a line of `ends` with
        words of the heading's before it, less any blank ones at the end."""
        rows = self.rows()
        found = [row]
        for below in rows[rows.index(row) + 1:]:
            heading = HEADING.match(below.text)
            if heading and len(heading[1]) <= level or below.start in ends and any(self.bare(each.start).strip() for each in found[1:]):
                break
            found.append(below)
        while len(found) > 1 and not self.bare(found[-1].start).strip():
            found.pop()
        return found

    def without(self, rows: list[Row]) -> tuple[dict[int, str], list[tuple[int, int]]]:
        """The changes that take these rows out and leave each comment on them: lines to set, and lines to take out."""
        lines: dict[int, str] = {}
        gone: list[tuple[int, int]] = []
        for row in rows:
            for index in range(row.start, row.end):
                parts = [(start, start + len(part)) for line, start, part in row.parts if line == index]
                if not parts:
                    continue  # Inside a comment.
                bare, notes, done = self.bare(index), [], 0
                for start, end in parts:
                    notes.append(bare[done:start])
                    done = end
                kept = " ".join(note.strip() for note in (*notes, bare[done:]) if note.strip())
                if kept:
                    lines[index] = kept
                else:
                    gone.append((index, index + 1))
        return lines, gone

    def set_item(self, item: Item, text: str) -> None:
        lines, gone = self.said(item, text)
        for line, said in lines.items():
            self.set_line(line, said)
        for start, end in reversed(gone):
            self.delete(start, end)

    def removable(self, start: int, end: int) -> None:
        """Refuse to take out lines that would leave a comment open: ones that start where one above them ends."""
        if any(row.start < at < row.end for row in self.rows() for at in (start, end)):
            raise FactsError("A <!-- comment --> in facts.md ends on the same line as that. Give it a line of its own in the "
                             "file, then try again.")

    def below(self, items: list[Item]) -> int:
        """Where a new bullet goes after these: past what's under them, and past a line of plain text right there, which
        would read as the rest of the new one."""
        at = max(item.end for item in items)
        for row in self.rows():
            if row.start == at and row.text.strip() and not any(p.match(row.text) for p in (BULLET, HEADING, OTHER_BLOCK)):
                at = row.end
        return at

    def add_item(self, section: Section, text: str, after: Item | None = None, level: int = 0) -> int:
        """Add a bullet after `after` (and anything under it), or after the section's last bullet. Returns its line."""
        items = self.items(section)
        if after is not None or items:
            at = self.below([after] if after is not None else items)
        else:
            at = self.row_of(section.start).end
            while at < section.end and not self.bare(at).strip():
                at += 1
        self.insert(at, ["  " * level + "- " + text.strip()])
        return at

    def remove_item(self, item: Item) -> None:
        self.removable(item.line, item.end)
        self.delete(item.line, item.end)

    def add_section(self, title: str, texts: tuple[str, ...] | list[str] = ()) -> Section:
        """A new section, before the ones that approve nothing so those stay last."""
        sections = self.sections()
        # Not above one inside another section, which would then be the new section's.
        last = next((s for s in sections if s.level < 3 and s.kind == "excluded" or s.level == 1 and s.kind == "confirmed"), None)
        at = self.row_of(last.start).start if last else len(self.lines)
        block = [f"## {title.strip()}", *("- " + text.strip() for text in texts), ""]
        if at == len(self.lines) and self.lines and self.bare(len(self.lines) - 1).strip():
            block.insert(0, "")
        self.insert(at, block)
        at += not block[0]
        return next(s for s in self.sections() if s.start == at)

    def set_role(self, role: Role, title: str | None = None, place: str | None = None,
                 start: str | None = None, end: str | None = None) -> None:
        """Change a role's title, place or dates. Dates are written as the line already writes them, such as Jan 2023."""
        self.set_line(role.line, role_text(role, title, place, start, end))


def _whole_text(first: str, own: list[Row]) -> str:
    """A bullet's text over the rows it's on, on one line. An id is written at the end of a line, so one on a line of a
    wrapped fact goes to the end of the whole."""
    if len(own) == 1 and not own[0].commented:
        return first
    texts = [first, *(row.text for row in own[1:])]
    split = [split_id(text) for text in texts]
    ids = [found for _, found in split if found]
    if len(ids) == 1:
        texts = [*(text for text, _ in split), f"{{#{ids[0]}}}"]
    return " ".join(" ".join(texts).split())


def role_text(role: Role, title: str | None = None, place: str | None = None,
              start: str | None = None, end: str | None = None) -> str:
    """The role's line with its title, place or dates changed, and everything else, such as a note, as it was."""
    line = role.text
    changes = []
    if title is not None or place is not None:
        head = ", ".join(part for part in ((title if title is not None else role.title).strip(),
                                            (place if place is not None else role.place).strip()) if part)
        changes.append((role.head, head))
    if start is not None:
        changes.append((role.start_at, start))
    if end is not None:
        changes.append((role.end_at, end))
    for (a, b), new in sorted(changes, reverse=True):
        line = line[:a] + new + line[b:]
    return line


def employer_text(line: str, name: str | None = None, start: str | None = None, end: str | None = None) -> str:
    """An employer's line with its name or dates changed. A one-line employer ("**Name,** Title, ...") has only its name
    here: its dates are its role's."""
    bold = BOLD.search(line)
    if not bold:
        raise FactsError("That line isn't an employer any more.")
    inside, offset = bold["bold"], bold.start("bold")
    changes = []
    if inside.rstrip().endswith(","):
        if name is not None:
            core = inside.rstrip()[:-1]
            lead = len(core) - len(core.lstrip())
            changes.append((offset + lead, offset + len(core), name.strip()))
    else:
        dates = _last_dates(inside)
        if not dates:
            raise FactsError("That employer's line has no dates any more.")
        if start is not None:
            changes.append((offset + dates.start("start"), offset + dates.end("start"), start))
        if end is not None:
            changes.append((offset + dates.start("end"), offset + dates.end("end"), end))
        if name is not None:
            head = inside[:dates.start()].rstrip(" ,")
            lead = len(head) - len(head.lstrip())
            changes.append((offset + lead, offset + len(head), name.strip()))
    for a, b, new in sorted(changes, reverse=True):
        line = line[:a] + new + line[b:]
    return line


def date_separator(text: str) -> str:
    """How the first date range in the text joins its dates, such as " – ", for new lines to match."""
    match = DATES.search(text)
    return match["sep"] if match else " – "


def _last_dates(text: str) -> re.Match[str] | None:
    """The last date range in the text, since a role's title or note can hold a date of its own."""
    matches = list(DATES.finditer(text))
    return matches[-1] if matches else None


def _split_title(head: str, titles: tuple[str, ...]) -> tuple[str, str]:
    for title in sorted(titles, key=len, reverse=True):
        if head == title:
            return title, ""
        if head.startswith(title + ", "):
            return title, head[len(title) + 2:]
    title, _, place = head.partition(", ")
    return title, place


def _role(index: int, line: str, offset: int, titles: tuple[str, ...]) -> Role | None:
    """A role from `line`, whose title starts at `offset`: "Title, Place, Jan 2020 – Mar 2023 (a note)"."""
    dates = _last_dates(line[offset:])
    if not dates:
        return None
    raw_head = line[offset:offset + dates.start()]
    head = raw_head.rstrip(" ,")
    lead = len(head) - len(head.lstrip())
    head = head.strip()
    if not head:
        return None
    title, place = _split_title(head, titles)
    start = offset + lead
    return Role(
        line=index, text=line, title=title, place=place, start=dates["start"], end=dates["end"],
        note=line[offset + dates.end():].strip(), head=(start, start + len(head)),
        start_at=(offset + dates.start("start"), offset + dates.end("start")),
        end_at=(offset + dates.start("end"), offset + dates.end("end")),
    )
