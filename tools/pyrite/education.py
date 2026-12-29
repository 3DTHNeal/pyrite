"""What a draft says of a degree, held to the lines of the record that give one: its degree, field, school, year and honors.

A part of the fact check, as figures.py is: it finds what a line claims and whether the record gives it, and checks.py says so.
The words of a degree are ordinary ones, "master's" and "honors", and its year may be anywhere in the sources, so neither the
terms check nor the numbers check sees a degree that isn't yours.
"""
import functools
import re
from collections.abc import Iterable, Iterator
from typing import NamedTuple

from .score import US_STATES

SECTION = re.compile(r"##\s+.*\b(?:education|academic|degrees?|qualifications|schooling|studies)\b", re.I)

# The letters that hold a degree's field as well, and the words they stand for beside "Bachelor of Science in" and the like.
_WITH_FIELD = tuple((re.compile(rf"(?<![\w.])(?:{pattern})(?![\w])"), level, kind, frozenset(field.split())) for pattern, level, kind, field in (
    (r"B\.?S\.?N\.?", "bachelor", "science", "nursing"),
    (r"M\.?S\.?N\.?", "master", "science", "nursing"),
    (r"B\.?S\.?E\.?E\.?", "bachelor", "science", "electrical engineering"),
    (r"M\.?S\.?E\.?E\.?", "master", "science", "electrical engineering"),
    (r"B\.?S\.?M\.?E\.?", "bachelor", "science", "mechanical engineering"),
    (r"M\.?S\.?M\.?E\.?", "master", "science", "mechanical engineering"),
    (r"B\.?S\.?C\.?S\.?", "bachelor", "science", "computer science"),
    (r"M\.?S\.?C\.?S\.?", "master", "science", "computer science"),
    (r"B\.?S\.?B\.?A\.?", "bachelor", "science", "business administration"),
    (r"B\.?S\.?W\.?", "bachelor", "", "social work"),
    (r"B\.?\s?Tech\.?", "bachelor", "technology", "technology"),
    (r"B\.?\s?Com\.?", "bachelor", "commerce", "commerce"),
    (r"M\.?Ed\.?", "master", "education", "education"),
    (r"A\.?D\.?N\.?|A\.?S\.?N\.?", "associate", "", "nursing"),
    (r"A\.?\s?A\.?\s?S\.?", "associate", "", "applied science"),
))
# Each way a degree is written, as its level and its kind. A kind left out, as in "bachelor's degree", fits any of its level.
_DEGREES = tuple((re.compile(rf"(?<![\w.])(?:{pattern})(?![\w])", flags), level, kind) for pattern, level, kind, flags in (
    (r"Ph\.?\s?D\.?|D\.?\s?Phil\.?|Doctor of Philosophy", "doctor", "philosophy", re.I),
    (r"J\.?D\.|JD|Juris Doctor", "doctor", "law", 0),
    (r"M\.D\.|Doctor of Medicine", "doctor", "medicine", 0),
    (r"Ed\.?D\.?|Doctor of Education", "doctor", "education", 0),
    (r"D\.?N\.?P\.?|Doctor of Nursing(?: Practice)?", "doctor", "nursing", 0),
    (r"Pharm\.?\s?D\.?|Doctor of Pharmacy", "doctor", "pharmacy", 0),
    (r"doctorate|doctoral degree|doctor(?:'s|’s) degree", "doctor", "", re.I),
    (r"M\.?B\.?A\.?|Master(?:'s|’s)? (?:of|in) Business Administration", "master", "business", 0),
    (r"M\.?Ed\.?|Master of Education", "master", "education", 0),
    (r"M\.?F\.?A\.?|Master of Fine Arts", "master", "fine arts", 0),
    (r"M\.?P\.?H\.?|Master of Public Health", "master", "public health", 0),
    (r"M\.?S\.?W\.?|Master of Social Work", "master", "social work", 0),
    (r"M\.?\s?Eng\.?|Master of Engineering", "master", "engineering", 0),
    (r"M\.\s?S\.?\s?[cC]?\.?|MSc|MSN|MSEE|MSME|MSCS|Master(?:'s|’s)? of Science", "master", "science", 0),
    (r"M\.\s?A\.?|Master(?:'s|’s)? of Arts", "master", "arts", 0),
    (r"master(?:'s|’s|s)?(?: degree)?(?= in\b)|master(?:'s|’s|s)? degree|master(?:'s|’s)|master of", "master", "", re.I),
    (r"B\.?\s?Eng\.?|Bachelor of Engineering", "bachelor", "engineering", 0),
    (r"B\.?B\.?A\.?|Bachelor of Business Administration", "bachelor", "business", 0),
    (r"B\.?F\.?A\.?|Bachelor of Fine Arts", "bachelor", "fine arts", 0),
    (r"B\.\s?S\.?\s?[cC]?\.?|BSc?|BSN|BSEE|BSME|BSCS|Bachelor(?:'s|’s)? of Science", "bachelor", "science", 0),
    (r"B\.\s?A\.?|BA|Bachelor(?:'s|’s)? of Arts", "bachelor", "arts", 0),
    (r"Bachelor of Technology", "bachelor", "technology", 0),
    (r"Bachelor of Commerce", "bachelor", "commerce", 0),
    (r"bachelor(?:'s|’s|s)?(?: degree)?(?= in\b)|bachelor(?:'s|’s|s)? degree|bachelor(?:'s|’s)|bachelor of", "bachelor", "", re.I),
    (r"A\.\s?A\.?\s?S?\.?|A\.\s?S\.?|AAS?|ADN|associate(?:'s|’s|s)? degree|associate(?:'s|’s)|associate (?:of|in)(?= \w)", "associate", "", re.I),
    (r"high school (?:diploma|equivalency(?: diploma)?)|GED|G\.E\.D\.", "school", "", re.I),
    (r"certificate(?= (?:in|of)\b)|(?<=\w )certificate(?=\s*(?:$|[,;|(]|\s[-–—]))|diploma", "certificate", "", re.I),
))
# Two letters that are also a state's: a degree only where they open the line or go on to its field, "MS in Robotics".
_STATE_TOO = re.compile(r"^\W*(M[SA])(?=\s*(?:,|in\b|\|))|(?<![\w.,])(?<!, )(M[SA])(?= in\b)")
_HONORS = re.compile(r"\b(?P<latin>summa|magna)\s+cum\s+laude\b|\bcum\s+laude\b|\bwith\s+(?:(?:high|highest|first[- ]class)\s+)?(?:honou?rs|distinction)\b"
                     r"|\bhon(?:ou?r)?s\b|\bfirst[- ]class\b", re.I)
_SCHOOL = re.compile(r"\b(?:University|Universit\w+|Univ|College|Institute|School|Academy|Polytechnic|Seminary|Conservatory)\b")
_YEAR = re.compile(r"(?<!\d)(?:19|20)\d\d(?!\d)")
_BREAK = re.compile(r"\s*[,;|·•()\[\]:]\s*|\.\s+(?=\x00)|\s+[-–—/]\s+|\s+(?:at|from)\s+(?=(?:the\s+)?[A-Z])")
_WORD = re.compile(r"[^\W\d_]+(?:['’&][^\W\d_]+)*")
_SMALL = frozenset(("of", "the", "and", "in", "at", "for", "with", "a", "an", "degree", "major", "majoring", "minor", "double", "from", "graduated", "earned",
                    "completed", "s", "university", "univ", "college", "school", "institute", "honors", "honours", "program", "department", "expected",
                    "candidate", "present", "progress", "state"))
# What a part right after a degree may be besides its field.
_NO_FIELD = re.compile(r"(?i:expected|in progress|graduat\w+|completed|gpa|with|hono|dean|summa|magna|cum|coursework|relevant|thesis|minor|class|candidate"
                       r"|present|dissertation|capstone|concentration|emphasis|focus)\b|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\b|\d|[A-Z]{2}$")


class Degree(NamedTuple):
    """What one line says of a degree. `named` is the words of its field and its school, without the ordinary ones, and `words` all
    its words, with those its letters stand for: "BSN" gives nursing."""
    degrees: frozenset[tuple[str, str]]
    named: tuple[str, ...]
    years: frozenset[str]
    honors: frozenset[str]
    words: frozenset[str]
    initials: str


# Said right after a degree, what makes it somebody else's, or no degree at all: "mentored two master's students".
_NOBODYS = r"(?!\s+(?:students?|candidates?|programs?|programmes?|thes[ei]s|holders?|level|graduates?|interns?|projects?|applicants?|touch|or\s+equivalent)\b)"
_YOUR_OWN = re.compile(_NOBODYS)


def _found(text: str) -> list[tuple[int, int, str, str]]:
    """Each degree a line names, as (start, end, level, kind), the first way of writing it that fits."""
    found: list[tuple[int, int, str, str]] = []
    taken = bytearray(len(text))
    for pattern, level, kind in (*((letters, level, kind) for letters, level, kind, _field in _WITH_FIELD), *_DEGREES):
        for m in pattern.finditer(text):
            if not any(taken[m.start():m.end()]):
                found.append((m.start(), m.end(), level, kind))
                taken[m.start():m.end()] = b"\x01" * (m.end() - m.start())
    for m in _STATE_TOO.finditer(text):
        at = m.start(m.lastindex or 0)
        if not any(taken[at:at + 2]):
            found.append((at, at + 2, "master", "science" if m[m.lastindex or 0] == "MS" else "arts"))
    return sorted(one for one in found if _YOUR_OWN.match(text, one[1]))


def _words(text: str) -> tuple[str, ...]:
    return tuple(word for m in _WORD.finditer(text) if (word := re.sub(r"['’]s?$", "", m[0]).lower()) not in _SMALL and len(word) > 1)


def read(line: str) -> Degree | None:
    """What a line says of a degree, or None where it names no degree and no school."""
    text = re.sub(r"^\s*(?:#{2,6}|[-+*•])\s+", "", line).strip()
    found = _found(text)
    if not found and not _SCHOOL.search(text):
        return None
    honors = frozenset((m["latin"] or ("cum laude" if "laude" in m[0].lower() else "honors")).lower() for m in _HONORS.finditer(text))
    # Marked where a degree stood, so what's right beside it is read as its field.
    left = list(text)
    for start, end, _level, _kind in found:
        left[start:end] = "\x00" * (end - start)
    for m in _HONORS.finditer(text):
        left[m.start():m.end()] = " " * (m.end() - m.start())
    parts = [part.strip() for part in _BREAK.split("".join(left)) if part and part.strip()]
    named: list[str] = []
    for i, part in enumerate(parts):
        bare = re.sub(r"^\W*(?:degree\s+)?(?:in|of)\s+", "", part.replace("\x00", " ").strip(" .")).strip()
        beside = "\x00" in part or i > 0 and "\x00" in parts[i - 1]
        before = i == 0 and len(parts) > 1 and "\x00" in parts[1] and len(bare.split()) <= 5
        if bare and (_SCHOOL.search(part) or (beside or before) and not _NO_FIELD.match(bare)):
            named += _words(bare)
    words = {m[0].lower() for m in _WORD.finditer(text)}
    for start, end, _level, _kind in found:
        words.update(*(field for letters, _of, _by, field in _WITH_FIELD if letters.fullmatch(text, start, end)))
    return Degree(frozenset((level, kind) for _start, _end, level, kind in found), tuple(dict.fromkeys(named)), frozenset(_YEAR.findall(text)),
                  honors, frozenset(words),
                  "".join(m[0][0] for m in _WORD.finditer(text) if m[0][0].isupper()).lower())


def _gives(held: Degree, said: Degree) -> bool:
    """Whether one line of the record gives all that a line of a draft says. A part left out is fine."""
    def known(word: str) -> bool:
        return (word in held.words or len(word) >= 3 and any(other.startswith(word) for other in held.words)
                or 2 <= len(word) <= 5 and word in held.initials)
    return (all(any((level == other or level == "certificate" and other == "school") and (not kind or not of or kind == of) for other, of in held.degrees)
                for level, kind in said.degrees)
            and all(map(known, said.named)) and said.years <= held.years
            and all(kind in held.honors or kind == "honors" and bool(held.honors) for kind in said.honors))


@functools.lru_cache(maxsize=16)
def on_record(record: str, sources: str) -> tuple[tuple[str, Degree], ...]:
    """Each line of the record's education, and any other line of the sources that names a degree, with what it says. A
    degree set out over a few lines, or under a heading that names its school, is read whole as well."""
    given: dict[str, Degree] = {}
    inside, headed = False, ""
    block: list[str] = []

    def keep(line: str) -> None:
        said = read(line)
        if said:
            given.setdefault(re.sub(r"^\s*(?:#{2,6}|[-+*•])\s+", "", line).strip(), said)

    def close() -> None:
        for size in (2, 3):
            for at in range(len(block) - size + 1):
                run = block[at:at + size]
                if sum(bool(_found(row)) for row in run) == 1:
                    keep(", ".join(run))
        block.clear()
    for row in record.splitlines():
        line = row.strip()
        if re.match(r"##?\s", line):
            close()
            inside, headed = bool(SECTION.match(line)), ""
            continue
        if not inside or not line:
            continue
        bare = re.sub(r"^\s*(?:#{2,6}|[-+*•])\s+", "", line).strip()
        if line.startswith("### "):
            close()
            headed = bare
        keep(line)
        if headed and headed != bare:
            keep(f"{headed}, {bare}")
        block.append(bare)
    close()
    for row in sources.splitlines():
        if not row.startswith("#") and _found(row):
            keep(row.strip())
    return tuple(given.items())


def unlike(line: str, record: str, sources: str) -> str | None:
    """The line of the record nearest to a line of a draft's education that no line of it gives, "" where the record has none at
    all, or None where one does or the line names no degree or school."""
    said = read(line)
    if said is None:
        return None
    held = on_record(record, sources)
    if any(_gives(degree, said) for _line, degree in held):
        return None
    # Two degrees on one line, "MBA, Oak College, 2021. B.S., Physics, Iowa State University", are each held to a line of the record.
    each = [read(part) for part in re.split(r"(?<=\w)[.;]\s+(?=[A-Z])|\s+\|\s+", line)] if len(said.degrees) > 1 else []
    if len(each) > 1 and all(one and len(one.degrees) == 1 and any(_gives(degree, one) for _line, degree in held) for one in each):
        return None
    levels = {level for level, _kind in said.degrees}
    return max(held, default=("", said), key=lambda one: (len(set(said.named) & one[1].words), bool(levels & {level for level, _kind in one[1].degrees}),
                                                          -len(one[0])))[0]


# What a sentence claims in ordinary words, as (what it's called, how a draft says it, how a source does).
_HELD_WORDS = (
    ("a doctorate", "doctor", re.compile(rf"\b(?:doctorate|doctoral\s+degree)\b{_NOBODYS}", re.I)),
    ("a master's degree", "master", re.compile(rf"\bmaster(?:['’]s(?:\s+degree)?|s\s+(?=degree|in\b)(?:degree)?)(?!\w){_NOBODYS}", re.I)),
    ("a bachelor's degree", "bachelor", re.compile(rf"\bbachelor(?:['’]s(?:\s+degree)?|s\s+(?=degree|in\b)(?:degree)?)(?!\w){_NOBODYS}", re.I)),
)
_CLEARANCE = re.compile(r"\b(?:(?:top[- ]secret|secret|security|public\s+trust|DoD|TS/SCI|TS|Q)(?:/SCI)?\s+)+clearance\b(?!\s+process\b)|\bTS/SCI\b", re.I)
_BY_HONORS = re.compile(r"\b(?:with\s+(?:(?:high|highest|first[- ]class)\s+)?(?:honou?rs|distinction)|(?:(?:summa|magna)\s+)?cum\s+laude)\b"
                        r"(?!\s+students?\b)", re.I)
_HAVE = r"(?:hold|have|held|had|earned|completed|received|finished|got|did|obtained|maintain|carry|bring)"
_BETWEEN = (r"(?:\s+(?!(?:with|who|that|for|of|whose|no|not|never|toward|towards|to|asked?|asks|without"
            r"|than|colleagues?|managers?|students?)\b)[\w'’-]+){0,5}?\s+")
_YOURS = re.compile(rf"(?:\bI(?:['’]ve)?(?:\s+(?:also|still|currently|now|already|have|both))*\s+{_HAVE}|\bmy|\bI(?:['’]m|\s+am)\s[^.;:]{{0,60}}?\bwith)"
                    rf"(?:{_BETWEEN})$|\b(?:my|and\s+my)\s+$", re.I)
_BULLETS_OWN = re.compile(rf"^\W*(?:(?:{_HAVE}|with){_BETWEEN})?$"
                          r"|^(?!.*\b(?:for|people|colleagues?|managers|students?|teams?|engineers|nurses|staff|teachers|analysts|technicians|someone|mentor\w*|precept\w*|supervis\w*|coach\w*|recruit\w*|work\w*|hir\w+|led|manag\w+)\b).*"
                          r"\bwith(?:\s+(?:an?|active|current|both)){0,2}\s+$", re.I)
_GRADUATED = re.compile(r"\bI\b[^.;:]{0,80}\b(?:graduated|finished|completed|earned|degree|studied)\b[^.;:]{0,60}$|^\W*graduated\b[^.;:]{0,60}$", re.I)
_NOT_SAID = re.compile(r"\b(?:not|no|never|without|lack\w*|if|hope|plan|want|would|will|could|considering|toward|towards|pursuing|instead"
                       r"|rather|neither|nor)\b|n['’]t\b"
                       # Still under way, or not begun: "am working on my master's degree", "my next step is a master's degree".
                       r"|\b(?:work(?:ing)?\s+on|stud(?:y|ying)\s+for|start(?:ed|ing)?|beg(?:in|an|un)|beginning|enrolled\s+in)\s+(?:my|an?|the)\s+$"
                       r"|\bmy\s+(?:next\s+\w+|goal|aim)\s+is\b", re.I)
NEAR = 120


def claims(sentence: str, sources: str, resume: bool = False) -> list[tuple[int, str]]:
    """Each degree, honor or clearance a sentence says you have that no source names, as where it stands and what it is. `resume`
    says the sentence is a resume's, which leaves out the "I"."""
    found: list[tuple[int, str]] = []
    if not re.search(r"master|bachelor|doctor|hono|distinction|laude|clearance|SCI\b", sentence, re.I):
        return found
    held = held_words(sources)

    def yours(m: re.Match[str], frame: re.Pattern[str]) -> bool:
        before = sentence[max(0, m.start() - NEAR):m.start()]
        clause = re.split(r"[;:]|,\s+(?:and|but|so)\s", before)[-1]
        return not _NOT_SAID.search(clause) and bool(frame.search(before) or resume and frame is _YOURS and _BULLETS_OWN.search(before))
    for name, level, pattern in _HELD_WORDS:
        if level not in held:
            found += [(m.start(), name) for m in pattern.finditer(sentence) if yours(m, _YOURS)][:1]
    if "clearance" not in held:
        found += [(m.start(), "a security clearance") for m in _CLEARANCE.finditer(sentence) if yours(m, _YOURS)][:1]
    if "honors" not in held:
        found += [(m.start(), "honors") for m in _BY_HONORS.finditer(sentence) if yours(m, _GRADUATED)][:1]
    return found


@functools.lru_cache(maxsize=16)
def held_words(sources: str) -> frozenset[str]:
    """The levels of degree the sources name, and "honors" and "clearance" where they name either."""
    held: set[str] = set()
    for row in sources.splitlines():
        held.update(level for _start, _end, level, _kind in _found(row))
        if held & {"master", "doctor"}:
            held.add("bachelor")  # Which either takes, said or not.
        if _HONORS.search(row) or re.search(r"\bdean['’]?s\s+list\b", row, re.I):
            held.add("honors")
        if re.search(r"\bclearance\b|\bTS/SCI\b", row, re.I):
            held.add("clearance")
    return frozenset(held)


# An answer that is a degree with nobody named, "A master's degree in electrical engineering.", up to where it says more of it.
_ANSWERS_WITH = re.compile(r"^\W*(?:yes\b\W*)?(?:(?:an?|one|both)\s+)?(?=\w)", re.I)
_SAYS_MORE = re.compile(r",?\s+(?:which|that|where|who|with|and|plus|so|but)\b|;", re.I)
_SAID_OF_IT = re.compile(r"\b(?:is|are|was|were|be|would|will|can|could|should|has|have|had|isn['’]t|wasn['’]t|no|not|without)\b", re.I)


def answered(sentence: str) -> str:
    """The degree an answer's sentence gives with no "I have" before it, as a line of a resume's education would, or ""."""
    opens = _ANSWERS_WITH.match(sentence)
    said = _SAYS_MORE.split(sentence[opens.end() if opens else 0:], maxsplit=1)[0]
    return said if any(start == 0 for start, *_rest in _found(said)) and not _SAID_OF_IT.search(said) else ""


class Standing(NamedTuple):
    """One thing only you can say of yourself in law: how a warning says it, and that it isn't so, how a line does, and which others it
    goes with, so a source that has you a citizen has you free to work too."""
    said: str
    denied: str
    pattern: re.Pattern[str]
    also: tuple[str, ...] = ()


# Somebody else's, or a thing with that name: "green card applications", "a visa sponsorship program", "clearance between the parts".
_A_THING = (r"(?!\s+(?:applica\w+|programs?|process\w*|services?|cases?|petitions?|paperwork|holders|forms?|track\w*|portals?|systems?|software|"
            r"tools?|polic\w+|requirements?|questions?|matters?|teams?|of|between|for|from|sales?|items?)\b)")
_COUNTRY = r"(?:(?:U\.?\s?S\.?(?:\s?A\.?)?|United\s+States|American|(?-i:[A-Z][a-z]+(?:an|ese|ish|ch|sh|i)?)|EU|UK|dual|naturali[sz]ed|natural-born)\s+)"
_NAMED_ONE = r"(?:the\s+)?(?-i:[A-Z])[\w.]*(?:\s+(?-i:[A-Z])\w+)*"
_NAMED_ONES = rf"{_NAMED_ONE}(?:\s*(?:/|&|\band\b)\s*{_NAMED_ONE})*"
STANDING = {
    "citizen": Standing("you're a citizen", "you're not a citizen", re.compile(
        rf"\b(?P<what>{_COUNTRY}(?:citizen|national)\b(?!\s+(?:data|develop\w+|scien\w+|service\w*))|(?:citizen\s+of|citizenship\s*:)\s+{_NAMED_ONES}|"
        rf"{_COUNTRY}citizenship)\b{_A_THING}", re.I), ("authorized", "sponsorship")),
    "resident": Standing("you're a permanent resident", "you're not a permanent resident", re.compile(rf"\bpermanent\s+residen(?:t|cy|ce)\b{_A_THING}", re.I),
                         ("green card", "authorized", "sponsorship")),
    "green card": Standing("you have a green card", "you have no green card",
                           re.compile(rf"\bgreen\s+card\b{_A_THING}", re.I), ("resident", "authorized", "sponsorship")),
    "visa": Standing("you're on a visa or need one", "you need no visa", re.compile(
        rf"\b(?:visa(?:\s+(?:status|type))?\s*:\s*(?:H-?1B|H-?4|L-?1|O-?1|TN|E-?3|F-?1|J-?1)\b|(?:H-?1B|H-?4|L-?1|O-?1|TN|E-?3|F-?1|J-?1|"
        rf"work)\s+(?:visa|status|permit)|(?-i:visa)|(?-i:OPT|CPT|EAD))\b(?!\s+sponsorship){_A_THING}", re.I)),
    "sponsorship": Standing("you need sponsorship", "you don't need sponsorship", re.compile(
        rf"\b(?:(?:need|require|seek)\w*\b[^.;:]{{0,40}}?\b(?:sponsorship|to\s+be\s+sponsored)\b|(?:no|without)\s+(?:[\w-]+\s+){{0,2}}sponsorship\b|"
        rf"sponsorship\s+(?:is\s+|is\s+not\s+|not\s+)?(?:need|requir)\w+){_A_THING}", re.I)),
    "authorized": Standing("you're authorized to work", "you're not authorized to work", re.compile(
        r"\b(?:(?:authori[sz]ed|eligible|permitted|entitled)\s+to\s+(?:\w+ly\s+)?work\b(?!\s+(?:with|on|from|alone|near|under|at)\b)|"
        rf"(?:right|authori[sz]ation)\s+to\s+work\b|work\s+authori[sz]ation\b{_A_THING})", re.I)),
    "clearance": Standing("you have a clearance", "you have no clearance", re.compile(
        r"\b(?:(?:active|current|inactive|valid|full|top[- ]secret|secret|security|public\s+trust|DoD|government|federal|TS/SCI|TS|SCI)\s+)+clearance\b"
        rf"{_A_THING}|\b(?:hold|have|with|maintain|carry)\s+an?\s+clearance\b{_A_THING}|"
        r"\bcleared\s+(?:at|to|for|up\s+to)\s+(?:the\s+)?(?:top[- ]secret|secret|TS|SCI|public\s+trust)\b|\bTS/SCI\b", re.I)),
}
_ANY_STANDING = re.compile(r"citizen|permanent\s+residen|green\s+card|\bvisa\b|H-?1B|\bTN\b|\bEAD\b|\b[OC]PT\b|sponsor|to\s+(?:\w+ly\s+)?work\b|"
                           r"work\s+(?:authori|permit|status)|clearance|cleared|SCI\b", re.I)
_DENIED = re.compile(r"\b(?:not|no|never|without|neither|nor)\b|n['’]t\b", re.I)
# Someone else's before it, or work done on it: "helped 40 nurses with visa forms", "you offer", "candidates who need sponsorship".
_THEIRS = re.compile(r"\b(?:you|your|yours|they|their|them|he|she|his|her|who|whose|we|our|candidates?|applicants?|employees?|students?|customers?|"
                     r"clients?|people|staff|hires|whether|if|role|position|job|posting)\b", re.I)
_WORKED_ON = re.compile(r"\b(?!(?:need|sponsored|authori[sz]ed|cleared|naturali[sz]ed|granted|obtained|received|earned|renewed|required|held|became|issued|"
                        r"based|maintained|skilled|experienced|certified|licensed|registered|named|proceed|indeed|united)\b)(?:\w+ed|\w+(?<!work)ing|built|wrote|ran|led|"
                        r"made|taught|kept|won)\b", re.I)


_CLAUSE = re.compile(r"[,;:]\s|\b(?:and|but)\s")


def _denies(sentence: str, m: re.Match[str]) -> bool:
    """Whether a sentence says the thing isn't so, by its own clause up to the end of it."""
    near = max(0, m.start() - NEAR)
    opens = max((cut.end() for cut in _CLAUSE.finditer(sentence, near, m.start())), default=near)
    return bool(_DENIED.search(sentence, opens, m.end()) or re.match(r"\s*(?::|is|-|–)?\s*(?:not|no)\b", sentence[m.end():m.end() + 12], re.I))


class Said(NamedTuple):
    """One thing a line says of your standing. `of` is the countries it's in, or the levels of a clearance, none where it names none."""
    name: str
    denied: bool
    of: frozenset[str]
    over: bool
    what: str


_US = re.compile(r"\bU\.?\s?S\.?(?:\s?A\.?)?(?![\w])|\bUnited\s+States\b|\bAmerican?\b")
_UK = re.compile(r"\bU\.?K\.?(?!\w)|\bUnited\s+Kingdom\b|\bBrit(?:ish|ain)\b")
# Any other country goes by its first letters, which "Canada" and "Canadian" share. One whose letters differ costs a warning at most.
_ELSEWHERE = re.compile(r"\b(?:in|of|for)\s+(?:the\s+)?(?P<country>EU\b|[A-Z][a-z]{3,})|\b(?P<people>EU\b|[A-Z][a-z]+(?:an|ese|ish|ch|sh|i))\s+"
                        r"(?=citizen|national|permanent|work|green)|\b(?:US|UK|[A-Z][a-z]{3,})\s+(?:and|or)\s+(?:the\s+)?(?P<too>[A-Z][a-z]{3,})")
_LEVELS = (("ts/sci", re.compile(r"\bSCI\b")), ("top secret", re.compile(r"\btop[- ]secret\b|\bTS\b|\bQ\b", re.I)), ("secret", re.compile(r"\bsecret\b", re.I)),
           ("public trust", re.compile(r"\bpublic\s+trust\b", re.I)))
_OVER = re.compile(r"\b(?:lapsed|expired|inactive|former(?:ly)?|previous(?:ly)?|ended|until|had|once|no\s+longer|revoked)\b", re.I)
_BILLING = re.compile(r"\bICD\b|\bHCPCS\b|\bbilling\b|\bcod(?:es?|ing|er)\b", re.I)


def _places(text: str) -> frozenset[str]:
    found = {"us"} if _US.search(text) or any(f" {state}" in text for state in US_STATES.values()) else set()
    if _UK.search(text):
        found.add("uk")
    for m in _ELSEWHERE.finditer(_UK.sub("UK", _US.sub("US", text))):
        name = m["country"] or m["people"] or m["too"]
        if not any(state.startswith(name) for state in US_STATES.values()) and name != "United":
            found.add(name[:4].lower())
    return frozenset(found)


# "in the US and in Canada" after it, and "US and" or "a US" before it.
_FIRST_NAMED = re.compile(r"[^A-Z]*(?:[A-Z][\w.]*\s*)+(?:(?:and|or|&)\s+(?:in\s+)?(?:the\s+)?(?:[A-Z][\w.]*\s*)+)?")
_JUST_BEFORE = re.compile(r"(?:(?<![\w.])[\w.]+\s*(?:\band\b|\bor\b|/|&)\s*)?(?<![\w.])[\w.]*\s*$")


def _said_of_you(sentence: str) -> Iterator[Said]:
    """What a line says of your citizenship, your right to work or a clearance. It's yours with "I" or with nobody named, unless the words
    before it are of someone else or of work done."""
    if not _ANY_STANDING.search(sentence):
        return
    over, billing = bool(_OVER.search(sentence)), bool(_BILLING.search(sentence))
    for name, one in STANDING.items():
        for m in one.pattern.finditer(sentence):
            before = sentence[max(0, m.start() - NEAR):m.start()]
            mine = re.split(r"\bI\b", before)[-1]
            near = _CLAUSE.split(mine)[-1]
            denied = _denies(sentence, m)
            if _THEIRS.search(mine) or _WORKED_ON.search(near) or name == "clearance" and denied:
                continue
            if name == "clearance" and re.search(r"\b(?:eligible|able|willing|happy|obtain|welcome|seek|pursue|hope|want)\b", near, re.I):
                continue  # Not one you hold.
            if name == "visa" and (billing or not denied and not re.search(
                    r"\b(?:have|hold|on|with|need|require|under|current|valid)\b", before, re.I) and ":" not in m[0]
                    and not re.match(r"\s+holder\b", sentence[m.end():]) and sentence[:m.start()].strip(" -*•") + sentence[m.end():].strip(" .")):
                continue
            # The countries are the ones beside it, never where you live: "a US citizen and moved to Astoria", "to work in the US, from Salem".
            after = "" if name in ("citizen", "resident", "green card") and not re.match(r"\s+of\b", sentence[m.end():]) else re.split(
                r"[;,.](?:\s|$)", re.sub(r"\bU\.\s?S\.(?:\s?A\.)?", "US", sentence[m.end():m.end() + 60]))[0]
            beside = _FIRST_NAMED.match(after)
            by = _JUST_BEFORE.search(before)
            named = re.sub(r"^citizenship\W+", "citizen of ", m[0], flags=re.I)
            of = (frozenset([level for level, pattern in _LEVELS if pattern.search(m[0])][:1]) if name == "clearance"
                  else _places(f"{by[0] if by else ''}{named} {beside[0] if beside else ''}"))
            yield Said(name, denied, of, over, " ".join((m.groupdict().get("what") or "").split()))


@functools.lru_cache(maxsize=16)
def standing_held(sources: str) -> frozenset[Said]:
    """What the sources say of your own standing. A citizen is free to work there and needs no sponsor there."""
    held: set[Said] = set()
    for row in sources.splitlines():
        for said in _said_of_you(row):
            held.add(said._replace(what=""))
            # Where it's another country's, it says nothing of a place that isn't named.
            held.update(Said(other, other == "sponsorship", said.of, said.over, "derived") for other in STANDING[said.name].also if not said.denied)
    return frozenset(held)


def _holds(held: Said, said: Said) -> bool:
    """Whether one thing a source says of you gives what a draft does: the same status, in no other country, at that level or over it, and
    not one that's over unless the draft says so too."""
    if (held.name, held.denied) != (said.name, said.denied) or held.over and not said.over:
        return False
    if said.name == "clearance":
        order = [level for level, _pattern in _LEVELS]
        return not said.of or any(order.index(other) <= order.index(level) for level in said.of for other in held.of)
    if not said.of:
        return not held.what or not held.of or "us" in held.of
    return not held.of or bool(said.of & held.of)


def standing(sentence: str, sources: str) -> list[str]:
    """What a sentence says of your citizenship, your right to work or a clearance that no source says, each as a warning has it: "you're a
    US citizen"."""
    found: dict[str, str] = {}
    for said in dict.fromkeys(_said_of_you(sentence)):
        held = [one for one in standing_held(sources) if _holds(one, said)]
        # Two countries at once need a source for each: "authorized to work in the US and Canada".
        if said.name in found or held and (
                said.name == "clearance" or any(not one.of for one in held) or said.of <= frozenset().union(*(one.of for one in held))):
            continue
        one, what = STANDING[said.name], said.what
        if what and what.lower().endswith(("citizen", "national")):
            found[said.name] = f"you're {'not ' if said.denied else ''}{'an' if what[0] in 'AEIO' else 'a'} {what}"
        else:
            found[said.name] = one.denied if said.denied else one.said
    return list(found.values())


def lines_of(rows: Iterable[str]) -> list[tuple[str, bool]]:
    """Each line of a document that isn't a heading, and whether it's under its education."""
    found: list[tuple[str, bool]] = []
    inside = False
    for row in rows:
        line = row.strip()
        if re.match(r"##?\s", line):
            inside = bool(SECTION.match(line))
        elif line and not line.startswith(("#", "= ", "@ ")):
            found.append((line, inside))
    return found
