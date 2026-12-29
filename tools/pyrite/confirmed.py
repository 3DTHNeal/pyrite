"""Lines you confirmed as honest: a line of a draft the fact check blocked for a title, a role or a win, which you
said is true as written.

The title, role and win rules lean one way on purpose, so now and then they block a true line. Rather than loosen a rule for
every draft, you confirm that one line, and it's written into the fact bank under its own heading, "Confirmed lines",
where you can read it, change it or take it off like any other line there.

A confirmed line is no source. Its words, titles and numbers approve nothing anywhere else, so it's left out of the
sources every check reads, as "Do not use" and "Unsupported" are. It only lets through a line of a draft that reads the
same, character for character once markup and citations are out: that line skips the title, role and win
checks, and nothing else but one warning: that a sentence of a letter or an answer claims a tie to the job's town. Its
numbers still need the fact bank, its terms a source and its citations a fact, and "Do not use" and "Unsupported" stay
absolute, so a line that names either can't be confirmed, and a confirmed line that names one is still blocked for it.

Adding a line lets drafts say more, so the dashboard asks for a code first, as approving a term does
(confirm.loosening), and a run that finds one added while Claude wrote stops and says so.
"""
import re
import unicodedata

from assay.factbank import COMMENT, EXCLUDED_SECTION, HEADING, split_sections, uncommented
from assay.text import disguises

TITLE = "Confirmed lines"
# The section, at any heading level, as the assay finds "Do not use": its heading starts with these words.
SECTION = re.compile(r"\W*confirmed[- ]lines?\b", re.I)
EXPLAIN = ("<!-- Lines of drafts you confirmed as honest on the dashboard, when the fact check blocked them for a title, "
           "a role or a win. Each lets through only a draft line that reads exactly the same, where the note after it says it "
           "sat, past the title, role and win checks, and "
           "approves nothing else: not its titles, words or numbers anywhere else. Take a line off to block it again. -->")
# A resume line is a sentence or two. One this long was pasted, and is too long to read through before confirming it.
MAX_LINE = 600
BULLET = re.compile(r"^[-*+•][ \t]+")
# Bold as tools/build_resume.py prints it: only a pair of ** around some text. A lone * or _ prints as itself.
BOLD = re.compile(r"\*\*(.+?)\*\*")


def without(text: str) -> str:
    """Text without its "Confirmed lines" section, which is no source: what every check reads as a source."""
    return split_sections(text, SECTION)[0]


def _shown(line: str) -> str:
    """A line as a document prints it, on one line: notes and citations out, spacing made single, no bullet."""
    from .checks import printed  # Here, since checks reads this module as it loads.

    return BULLET.sub("", " ".join(printed(line).split()), count=1)


def _hidden(line: str) -> bool:
    """Whether a line holds a character that shows as nothing or as a break: a control, format or separator character.
    A tab is spacing."""
    return any(ch != "\t" and (unicodedata.category(ch)[0] == "C" or unicodedata.category(ch) in ("Zl", "Zp")) for ch in line)


def key(line: str) -> str:
    """What a line is compared by: as printed, bold and spacing aside, without its bullet, and otherwise exactly as
    written, a lone * or _ included, since the builder prints it. Not as the checks read it, which folds accents,
    look-alike letters and forms such as 3⁷ for 37: two lines that print differently are different lines. "" for a line
    that can never be confirmed: a heading, the headline, the contact line, nothing at all, or one with a character
    that shows as nothing or as a break."""
    if _hidden(line):
        return ""
    row = BULLET.sub("", " ".join(BOLD.sub(r"\1", unicodedata.normalize("NFC", _shown(line))).split()), count=1)
    return "" if not row or row.startswith(("#", "=", "@")) else row


# Words that say nothing of what was done in a title: joining words, that it was held, and how, when, how long or in
# what part of the employer. A line with only these beside its titles, the titles' own words, its names (capitalized)
# and its dates is a bare title.
NOT_CONTENT = frozenset({
    "and", "the", "for", "from", "with", "since", "until", "till", "through", "thru", "present", "current", "currently",
    "now", "then", "later", "also", "via", "per", "plus", "interim", "acting", "former", "formerly", "temporary",
    "temp", "contract", "contractor", "freelance", "part", "full", "time", "remote", "hybrid", "onsite", "site", "based",
    "inc", "llc", "ltd", "corp", "gmbh", "company", "was", "were", "been", "being", "became", "become", "served",
    "serving", "worked", "working", "held", "holding", "named", "appointed", "promoted", "title", "role", "position",
    "job", "years", "year", "yrs", "months", "month", "mos", "weeks", "week", "days", "team", "teams", "group",
    "department", "dept", "division", "unit", "org", "organization", "organisation", "office", "lab", "labs",
    "function",
})
_WORD = re.compile(r"[^\W\d_]+")
# Where an employer's name can stand beside a title, even in lowercase: after "at" or "@", or set off by a separator, as
# in "Firmware lead, northbridge robotics" (#434). A part with more words than a name says more than an employer, and
# so does one set off by a separator with a word for something done, as in "rebuilding the bench" or "shipped the
# tests". After "at", such a word is the name, as in "at boeing".
EMPLOYER_MARK = re.compile(r"[|·•,;:()\[\]–—]|\s-\s|(?<![^\W\d_])at(?![^\W\d_])|@", re.I)
DOING = re.compile(r"\w{2,}(?:ed|ing)$", re.I)
EMPLOYER_WORDS = 3
# What makes a part a clause that says what was done, which no employer's name is (#452): "I" or "we", a past that
# doesn't end in -ed, such as "led", "wrote" or "rebuilt", or a word ending in -ed or -ing anywhere but in the lowercase
# name a part opens with after "at". That name ends at a capital, as in "at Northbridge Robotics shipping 3 products",
# or at a word that starts a clause, as in "at northbridge and shipped 3 products". Words that only say a title was
# taken, such as "made", "took" or "began", say nothing done in it, so they aren't here.
DONE = frozenset({"led", "built", "rebuilt", "wrote", "rewrote", "ran", "drove", "grew", "cut", "set", "spun", "sped",
                  "shrank", "taught", "sold", "oversaw", "undertook"})
CLAUSE_JOINS = frozenset({"and", "then", "while", "whilst", "where", "when", "by"})

# What makes a line a claim whatever its words (#570): an amount or a percentage, a count of something ("3 robot
# launches", "a 28-bed ward", "3-year research grant"), or a piece of work named with its article. Not a year, a length
# of time or a date beside the title, nor a department such as "special projects".
_TIME = r"(?:years?|yrs?|months?|mos?|weeks?|wks?|days?|hours?|hrs?)\b"
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b"
CLAIMED = re.compile(
    rf"[$€£]\s?\d|\d\s?%|(?<![\w.,-])(?!(?:19|20)\d\d\b)\d{{1,3}}(?:,\d{{3}})*(?:-(?!{_TIME})|\s+(?!{_TIME}|{_MONTH}|to\b|of\b|and\b))"
    rf"(?P<counted>[a-z]{{3,}})|(?<![\w-])\d+-{_TIME}\s+[a-z]{{3,}}|"
    r"(?<!\w)(?:a|an|the)\s+(?:[\w-]+\s+){0,3}(?:grant|project|program|programme|study|trial|launch|rollout|migration|prototype|"
    r"campaign|budget)(?!\w)")


def _claims(text: str) -> bool:
    """Whether a line, its titles blanked, holds an amount, a count or a piece of work. A name right after "at" may start
    with a number, as in "at 42 robotics"."""
    return any(found.group("counted") not in NOT_CONTENT and not re.search(r"(?:\bat|@)\s*$", text[:found.start()][-6:], re.I)
               for found in CLAIMED.finditer(text))


def _says_done(part: str, named: bool, own: set[str]) -> bool:
    """Whether a part of a line beside its title is a clause that says what was done rather than an employer's name.
    `named` says it follows "at" or "@", and `own` holds the title's own words."""
    name = named
    for written in _WORD.findall(part):
        word = written.lower()
        if written == "I" or word == "we":
            return True
        if name and (not written[0].islower() or word in CLAUSE_JOINS):
            name = False
        if word in own or word in NOT_CONTENT or not written[0].islower():
            continue
        if word in DONE or (not name and DOING.match(word)):
            return True
    return False


# "Award-winning" says nothing of what was won, so a title it's put before is as bare as without it.
_PRAISED = re.compile(r"\b(?:award|prize)[ -]winning\b", re.I)


def title_only(line: str) -> bool:
    """Whether a line gives a title and nothing that says what was done in it: the title alone, or with an employer, a
    place, dates or a word such as "interim". Confirmed, such a line would pass wherever a title stands alone, as the
    line under your name, a letter's signature or a role line under any employer, so it can't be confirmed: a title you
    held goes into your record, and one that heads a resume under headline_titles. A line that names a win or an honour,
    such as "Engineer of the Year, 2021", says more than a title (#736)."""
    from .checks import HONOUR, WIN  # Here, since checks reads this module as it loads.
    from .titles import _title_line, _title_spans

    text = _title_line(_shown(BOLD.sub(r"\1", line)))
    spans = _title_spans(text)
    praised = _PRAISED.sub(" ", text)
    if not spans or WIN.search(praised) or HONOUR.search(praised):
        return False
    rest = list(text)
    own = set()
    for phrase, _key, _before, start, _sure in spans:
        rest[start:start + len(phrase)] = " " * len(phrase)
        own |= {word.lower() for word in _WORD.findall(phrase)}
    blanked = "".join(rest)
    if _claims(blanked):
        return False

    def content(part: str) -> list[str]:
        return [word for word in _WORD.findall(part)
                if word[0].islower() and len(word) > 2 and word.lower() not in NOT_CONTENT | own]

    # The line in parts, each with where it starts. The part a title stands in has nothing but the title; one other part
    # may name the employer, in lowercase as in capitals.
    parts, at, after_at = [], 0, False
    for mark in EMPLOYER_MARK.finditer(blanked):
        parts.append((at, blanked[at:mark.start()], after_at))
        at, after_at = mark.end(), mark.group(0).lower() in ("at", "@")
    parts.append((at, blanked[at:], after_at))
    starts = [start for _phrase, _key, _before, start, _sure in spans]
    titled = {index for index, (begin, part, _at) in enumerate(parts)
              if any(begin <= start < begin + max(len(part), 1) for start in starts)}
    if any(content(parts[index][1]) for index in titled):
        return False
    others = [(words, named, part) for index, (_begin, part, named) in enumerate(parts)
              if index not in titled and (words := content(part))]
    return len(others) <= 1 and all(len(words) <= EMPLOYER_WORDS and not _says_done(part, named, own)
                                    for words, named, part in others)


# Where a line sat when you confirmed it (#433), written after it as a note, which no check reads as a source:
# "- Firmware lead on 3 robot launches <!-- where: resume, Experience › Northbridge Robotics › Firmware Engineering
# Manager -->". The same words are a different claim under another role, or in the summary, so a confirmation with a
# place covers its line only there. One without, confirmed before places were kept or written in by hand, covers it
# anywhere, as it always did.
WHERE = re.compile(r"[ \t]*<!--[ \t]*where:[ \t]*(?P<where>[^\n]*?)[ \t]*-->[ \t]*$")
# Between a place and a line in the keys a confirmation with a place is compared by. Neither can hold it: key() refuses
# a line with a control character, and placed() makes a place single-spaced words.
PLACED = "\x1f"
DOCUMENTS = {"resume": "resume", "letter": "cover letter", "answer": "an answer"}
# How the place of a line confirmed in a generic resume starts (#839), before the resume's own place, such as "generic
# resume, Experience › Northbridge Robotics". No job's draft has a place like it, so it covers nothing in one.
GENERIC = "generic "
HEADING_LEVELS = (2, 3, 4)  # A section, then an employer, then a role, as the master resume heads them.
MAX_WHERE = 300


def _heading_name(title: str) -> str:
    """A heading as a place names it: its first part, before any "|" of place or dates, without bold, single-spaced."""
    return " ".join(BOLD.sub(r"\1", title.split("|")[0]).replace("*", " ").split())


def places(text: str, kind: str) -> list[str]:
    """For each row of a document, where it sits: the document, and for a resume the section, employer and role
    headings above it, as "resume, Experience › Northbridge Robotics › Firmware Engineering Manager". A letter's or
    an answer's every row is the document alone, since neither has headings that say whose a line is."""
    document = DOCUMENTS.get(kind, kind)
    rows = text.split("\n")
    if kind != "resume":
        return [document] * len(rows)
    found, above = [], {level: "" for level in HEADING_LEVELS}
    for row in rows:
        heading = HEADING.match(row)
        if heading and len(heading.group(1)) in HEADING_LEVELS:
            level = len(heading.group(1))
            above.update({deeper: "" for deeper in HEADING_LEVELS if deeper > level})
            above[level] = _heading_name(heading.group(2))
        names = [above[level] for level in HEADING_LEVELS if above[level]]
        found.append(f"{document}, {' › '.join(names)}" if names else document)
    return found


def _where(place: str) -> str:
    """A place as it's written into the fact bank: one line of plain words that can't close or open a note."""
    words = re.sub(r"<!--|-->|[<>]", " ", "".join(ch for ch in place if not _hidden(ch) or ch == "\t"))
    return " ".join(words.split())[:MAX_WHERE].strip()


def placed(place: str, line_key: str) -> str:
    """The key a confirmation with a place is compared by: the place, in any case and spacing, and the line's key."""
    return f"{' '.join(_where(place).lower().split())}{PLACED}{line_key}"


def covers(confirmed: frozenset[str] | set[str], line_key: str, place: str) -> bool:
    """Whether a line, by its key, standing at `place`, is one you confirmed: there, or with no place, anywhere."""
    return bool(line_key) and (line_key in confirmed or placed(place, line_key) in confirmed)


def in_generic(confirmed: frozenset[str] | set[str]) -> set[str]:
    """What a set of confirmations covers in a generic resume: all it covers in a job's, and the lines confirmed in a
    generic one, each where it sat there."""
    return set(confirmed) | {found[len(GENERIC):] for found in confirmed if PLACED in found and found.startswith(f"{GENERIC}{DOCUMENTS['resume']}")}


def lines_at(confirmed: frozenset[str] | set[str], place: str) -> set[str]:
    """The lines you confirmed that cover `place`, by their keys: the ones confirmed there, or with no place."""
    return {line for line in lines(confirmed) if covers(confirmed, line, place)}


def lines(confirmed: frozenset[str] | set[str]) -> set[str]:
    """The lines a set of confirmations covers somewhere, by their keys, whatever their places."""
    return {found.rpartition(PLACED)[2] for found in confirmed}


def entries(text: str) -> list[tuple[str, str | None]]:
    """Each line a fact bank lists under "Confirmed lines", as written, with where it was confirmed, or None for one
    with no place. A note of any other kind, as anywhere in the file, says nothing."""
    kept = COMMENT.sub(lambda note: note.group(0) if WHERE.fullmatch(" " + note.group(0)) else "", text)
    outside = split_sections(kept, EXCLUDED_SECTION)[0]
    inside = split_sections(outside, SECTION)[1]
    found: list[tuple[str, str | None]] = []
    for row in inside.splitlines():
        if HEADING.match(row):
            continue
        where = WHERE.search(row)
        line = BULLET.sub("", (row[:where.start()] if where else row).strip(), count=1)
        if line:
            found.append((line, where.group("where") if where else None))
    return found


def listed(text: str) -> list[str]:
    """The lines a fact bank lists under "Confirmed lines", as written, without bullets, headings or comments. One
    inside "Do not use" or "Unsupported" is theirs, not a confirmation."""
    outside = split_sections(uncommented(text), EXCLUDED_SECTION)[0]
    inside = split_sections(outside, SECTION)[1]
    rows = (BULLET.sub("", row.strip(), count=1) for row in inside.splitlines() if not HEADING.match(row))
    return [row for row in rows if row]


def keys(text: str) -> frozenset[str]:
    """The confirmed lines of a fact bank's text, as they're compared: a line confirmed with a place by placed(), and
    one with none by its key alone, which covers it anywhere (#433). A bare title confirms nothing, even written in by
    hand (title_only)."""
    found = set()
    for line, where in entries(text):
        line_key = key(line)
        if line_key and not title_only(line_key):
            found.add(placed(where, line_key) if where else line_key)
    return frozenset(found)


def stored(line: str) -> str:
    """The line as it's written into the fact bank."""
    return _shown(line).strip()


def refusal(line: str) -> str | None:
    """Why a line can't be written into the fact bank as a confirmation, if it can't. A confirmation is one line of
    plain text: nothing that could start a heading, open a note over the lines after it, give itself a fact's id, or
    show one way on the page and read another way in the file."""
    text = stored(line)
    if _hidden(line) or len(line.splitlines()) > 1:
        return "That line has invisible or control characters in it, so what you'd confirm isn't what you see. Retype it."
    if not key(line):
        return "Only a line of a draft's text can be confirmed: not a heading, the headline or the contact line."
    if title_only(text):
        return ("That line is only a title, so confirmed it would pass wherever a title can stand alone: under your name, "
                "under a letter's signature or as a role under any employer. Add a title you held to your master resume, "
                "or one that heads a resume to headline_titles under [guard] in search.toml, or confirm a line that says what you did.")
    if len(text) > MAX_LINE:
        return f"That line is over {MAX_LINE} characters, too long to confirm. Split it, then check again."
    if disguises(text, "That line"):
        return "That line spells words in look-alike letters, so what you'd confirm isn't what you see. Retype it."
    if "<!--" in text or "-->" in text or "{#" in text:
        return "That line holds a note's markers or a fact's id, which can't go into the fact bank as a line. Take them out."
    return None


def add(text: str, line: str, where: str | None = None) -> str:
    """The fact bank with `line` added under "Confirmed lines", in the file's own line endings, with `where` it sits,
    as places() names it, so it covers the line only there (#433). The section is made if there isn't one, before "Do
    not use" and "Unsupported" so it can't land inside either. ValueError if the line can't be confirmed, or the fact
    bank wouldn't read it back as confirmed and as nothing else."""
    problem = refusal(line)
    if problem:
        raise ValueError(problem)
    entry = stored(line)
    place = _where(where or "")
    held = keys(text)
    if key(entry) in held or (place and placed(place, key(entry)) in held):
        raise ValueError("That line is confirmed already. Check again to run the fact check with it.")
    written = f"{entry} <!-- where: {place} -->" if place else entry
    eol = "\r\n" if "\r\n" in text else "\n"
    rows = text.splitlines(keepends=True)
    found = _section(rows)
    if found is not None:
        start, end = found
        at = end
        while at > start + 1 and not rows[at - 1].strip():
            at -= 1
        block = [f"- {written}{eol}"]
    else:
        excluded = _first_excluded(rows)
        if excluded is not None:
            at, level = excluded
            block = [f"{'#' * level} {TITLE}{eol}", f"{EXPLAIN}{eol}", f"- {written}{eol}", eol]
        else:
            at = len(rows)
            block = [f"## {TITLE}{eol}", f"{EXPLAIN}{eol}", f"- {written}{eol}"]
            if rows and rows[-1].strip():
                block.insert(0, eol)
    if at > 0 and not rows[at - 1].endswith(("\n", "\r")):
        rows[at - 1] += eol
    updated = "".join(rows[:at] + block + rows[at:])
    # Read back as the checks will read it: the line confirmed, and every other line where it was.
    if (placed(place, key(entry)) if place else key(entry)) not in keys(updated) or len(listed(updated)) != len(listed(text)) + 1 \
            or split_sections(uncommented(updated), EXCLUDED_SECTION)[1] != split_sections(uncommented(text), EXCLUDED_SECTION)[1]:
        raise ValueError("The fact bank wouldn't read that line back as confirmed, so nothing was changed. Add it under "
                         f"“{TITLE}” in profile/facts.md yourself.")
    return updated


def _level(row: str) -> tuple[int, str] | None:
    found = HEADING.match(row.rstrip("\r\n"))
    return (len(found.group(1)), found.group(2)) if found else None


def _section(rows: list[str]) -> tuple[int, int] | None:
    """Where the first "Confirmed lines" section outside "Do not use" and "Unsupported" is: its heading's row and the
    row after its last."""
    inside_excluded: int | None = None
    for index, row in enumerate(rows):
        heading = _level(row)
        if not heading:
            continue
        level, title = heading
        if inside_excluded is not None and level <= inside_excluded:
            inside_excluded = None
        if inside_excluded is not None:
            continue
        if EXCLUDED_SECTION.match(title):
            inside_excluded = level
        elif SECTION.match(title):
            end = next((at for at in range(index + 1, len(rows)) if (h := _level(rows[at])) and h[0] <= level), len(rows))
            return index, end
    return None


def _first_excluded(rows: list[str]) -> tuple[int, int] | None:
    for index, row in enumerate(rows):
        heading = _level(row)
        if heading and EXCLUDED_SECTION.match(heading[1]):
            return index, heading[0]
    return None
