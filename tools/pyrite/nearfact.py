"""The fact a blocked line most likely contradicts, and the section of the fact bank the line belongs in.

The assay says a number isn't in the fact bank, not that the fact bank gives another one for the same thing. A blocked
draft's panel quotes the fact it contradicts beside the number (#584), and adds a line you keep to the section it fits,
beside a fact it disagrees with (#585). This only points: the verdict is the check's, never this. You're told to change
the line or to keep one of the two, so a fact is given only when both plainly measure the same thing, and otherwise
nothing is, rather than a guess that would cost you a true fact (#614).
"""
import functools
import re
from dataclasses import dataclass

from assay.numbers import Quantity, quantities
from assay.text import matchable

from . import checks, factsdoc

WORD = re.compile(r"[A-Za-z][A-Za-z'’]*")
# How much of a very long sentence is read either side of a number: what it's about stands near it.
REACH = 400
YEAR = re.compile(r"(?:19|20)\d\d")
# Verbs that say the same was done, each family a set. Any other verb is only the same as itself, so "Interviewed 12
# engineers" says nothing about how many you mentored.
VERBS = tuple(frozenset(family.split()) for family in (
    "mentored mentoring coached coaching supervised supervising advised advising guided guiding",
    "managed managing led leading headed heading directed directing oversaw overseeing",
    "hired hiring recruited recruiting", "taught teaching instructed instructing",
    "built building wrote writing created creating developed developing made making added adding designed designing",
    "shipped shipping released releasing launched launching delivered delivering",
    "won winning secured securing raised raising awarded"))
# Where a second thing done opens, after a number: "mentored 5 engineers and ran the lab".
NEXT_VERB = re.compile(rf"\sand\s+(?=(?:\w+ed|ran|cut|set|gave|took|kept|held|grew|drove|brought|{'|'.join(sorted(set().union(*VERBS)))})\b)", re.I)
# A noun after a number that's its unit, so what it measures is said elsewhere: "drive image size from 512 KB".
UNIT = re.compile(r"(?:[kmgt]i?b|[munp]?s|k?hz|mhz|ghz|k?[wv]|rpm|dpi|fps|qps|(?:milli|micro|nano)?seconds?|secs?|minutes?|mins?|"
                  r"hours?|hrs?|days?|weeks?|months?|years?|(?:kilo|mega|giga|tera)?bytes?|points?|dollars?)", re.I)
# What a result is a measure of, which alone doesn't say what was measured: two costs are rarely one cost.
GENERIC = checks.UNMEASURED | {"cost", "size", "speed", "price", "spend", "load", "usage", "error", "failure", "bug", "defect",
                               "count", "score", "quality", "performance", "efficiency", "accuracy", "latency", "throughput"}
# Words after a count that say where without saying it was another one: "across 2 sites".
ANYWHERE = frozenset({"site", "team", "office", "location", "group", "company", "department", "product", "project"})
# Where a result was measured, after its number, and what ends the words that name a result.
PLACE = re.compile(r"\b(?:on|at|in|across|over|during|for|within|under)\s+", re.I)
NAMED_ENDS = re.compile(r"\s(?:of|at|in|on|for|from|to|with|during|across|over|by)\s", re.I)


def facts(text: str) -> list[dict[str, str]]:
    """The fact bank's lines as {"text", "section"}, in order: those of its themed sections, which are the ones
    Achievements shows, never the Timeline's nor any under Do not use, Unsupported or Confirmed lines."""
    doc = factsdoc.Doc(text)
    return [{"text": factsdoc.split_id(item.text)[0], "section": section.title}
            for section in doc.sections() if section.kind == "facts" for item in doc.items(section)]


def plain(line: str) -> str:
    """A draft's line as the check reads it, without its bullet, notes and citations."""
    return re.sub(r"^\s*(?:[-*+•]|\d+\.)\s+", "", matchable(checks.printed(line)).replace("**", "")).strip()


def _stems(text: str) -> set[str]:
    return {checks._stem(word) for word in WORD.findall(text) if len(word) >= 3 and word.lower() not in checks.COUNT_STOP}


def _said(q: Quantity) -> str:
    """A quantity as a finding lists it."""
    return q.form() + "%" if q.kind == "percent" else q.form()


def values(text: str) -> set[str]:
    """Every number a text gives, as a finding lists it."""
    return {_said(q) for q in quantities(text)}


@dataclass(frozen=True)
class Measure:
    """What one number on a line is said to measure: `what` is the noun it `counts`, or the last word of the name of the
    result, as "time" is in "boot time by 40%". `named` holds the words before that, `rest` those that say of what or
    where, and `verb` what was done. `held` and `rest_held` are the same words as a fact gives them, hyphenated ones by
    their parts too."""
    value: str
    kind: str
    counts: bool
    what: str
    named: frozenset[str]
    held: frozenset[str]
    rest: frozenset[str]
    rest_held: frozenset[str]
    verb: str


def _words(text: str, source: bool = False) -> frozenset[str]:
    """The stems of the words that could say what's measured. For a draft's line a hyphenated word is one stem, and for
    a fact its parts count too, so "start-up" and "startup" are the same."""
    found: set[str] = set()
    for word in checks._MEASURE_WORD.findall(text):
        found |= checks._measure_stems([word] if source else [word.replace("-", "")], source=source)
    return frozenset(found)


def _verb(clause: str) -> tuple[str, int]:
    """The last verb of what was done in the words before a number, as (its family, where it starts), or ("", 0)."""
    said, at, before = "", 0, "and"
    for match in checks._MEASURE_WORD.finditer(clause):
        word = match.group(0).lower()
        family = next((min(verbs) for verbs in VERBS if word in verbs), "")
        opens = before in ("and", "then", "also", "i", "we") or before.endswith("ly")
        # "Teaching labs" and "leading brands" are no verb, unless they open what's said.
        if opens and (family or (len(word) > 4 and word.endswith("ed"))) or (family and not word.endswith("ing")):
            said, at = family or word, match.start()
        before = word
    return said, at


def _clause(sentence: str, start: int, end: int) -> tuple[str, str]:
    """The words around sentence[start:end] in its own clause, before it and after it."""
    before, after = sentence[max(0, start - REACH):start], sentence[end:end + REACH]
    cuts = list(checks.MEASURE_BREAK.finditer(before))
    ends = [cut.start() for cut in (checks.MEASURE_BREAK.search(after), NEXT_VERB.search(after)) if cut]
    return before[cuts[-1].end():] if cuts else before, after[:min(ends)] if ends else after


def _count(sentence: str, q: Quantity, noun: str) -> Measure:
    """What a number that counts a noun counts: "5 junior firmware engineers", and who did what with them."""
    before, after = _clause(sentence, q.start, q.end)
    at = re.search(rf"\b{re.escape(noun)}", after)
    named, after = (after[:at.start()], after[at.end():]) if at else ("", after)
    verb, opens = _verb(before)
    around = f"{before[opens:].partition(' ')[2] if verb else before} {after}"
    return Measure(_said(q), "$" if "$" in q.text else "count", True, checks._stem(noun), _words(named), _words(named, source=True),
                   _words(around) - ANYWHERE, _words(around, source=True), verb)


def _result(sentence: str, q: Quantity) -> Measure | None:
    """What a percentage, or a number with only a unit after it, is plainly said to measure: "cut boot time by 40%"."""
    stems, words, before = checks._measured(sentence, q.start, q.end)
    if not stems:
        return None
    name = NAMED_ENDS.split(f"{words} ", maxsplit=1)[0]
    last = (checks._MEASURE_WORD.findall(name) or [""])[-1]
    what = checks._stem(last)
    others = re.sub(rf"\b{re.escape(last)}\b", " ", words, count=1)
    if not what or (what in GENERIC and not _words(others)):
        return None
    clause = _clause(sentence, q.start, q.end)
    places = " ".join(m.group(0) for m in checks.MEASURED_AT.finditer(clause[0])) if before else ""
    after = PLACE.search(clause[1]) if before else None
    if after:
        places += " " + clause[1][after.end():]
    kind = "$" if "$" in q.text else "count" if q.kind in ("number", "spelled") else q.kind
    if kind in ("$", "count") and re.search(r"\bby\s+(?:\w+\s+){0,2}$", clause[0]):
        kind += " less"  # "Cut boot time by 33 s" is how much, and "from 42 s to 9 s" is from what to what.
    return Measure(_said(q), kind, False, what, _words(others), _words(others, source=True), _words(places) - ANYWHERE,
                   _words(places, source=True), "")


@functools.lru_cache(maxsize=1024)
def _measures(text: str) -> tuple[Measure, ...]:
    """What each number of a line measures, where the line plainly says. A year, or a number that's part of a name such
    as IEC 62304, measures nothing."""
    found = []
    for sentence in checks._sentences(text):
        for q in quantities(sentence):
            if (q.kind == "number" and YEAR.fullmatch(q.value)) or checks._labelled(sentence, q.start, 0):
                continue
            noun = checks._count_noun(sentence, q.end) if q.kind in ("number", "spelled") else ""
            measure = _count(sentence, q, noun) if noun and not UNIT.fullmatch(noun) else _result(sentence, q)
            if measure:
                found.append(measure)
    return tuple(found)


def _same(mine: Measure, theirs: Measure) -> bool:
    """Whether a draft's line and a fact plainly measure the same thing. The draft may leave out what the fact says, as
    "5 engineers" does of "3 junior firmware engineers", but what it adds could make it another thing."""
    if mine.kind != theirs.kind or not checks._same_noun(mine.what, theirs.what) or not mine.named <= theirs.held:
        return False
    if not mine.named and (mine.what in GENERIC or mine.counts and not (mine.verb or mine.rest)):
        return False  # "Costs", or "on 3 launches", doesn't say whose or which.
    shared = len(mine.rest & theirs.rest_held)
    if mine.verb != theirs.verb and not (shared and not (mine.verb and theirs.verb)):
        return False
    return not mine.rest or 2 * shared > len(mine.rest)


def nearest(line: str, value: str, bank: list[dict[str, str]]) -> dict[str, str] | None:
    """The fact that gives another number for what `value`, as the finding lists it, measures on this line of a draft, as
    {"text", "section", "says": the number it gives instead, or "" when it gives more than one}. None when no fact
    plainly does, or when two that disagree fit as well as each other."""
    ours = _measures(plain(line))
    # A number the line gives too, for the same kind of thing, isn't what this one contradicts.
    said = {(measure.value, measure.what) for measure in ours}
    fits: list[tuple[bool, frozenset[str], dict[str, str]]] = []
    for mine in (measure for measure in ours if measure.value == value):
        for fact in bank:
            same = [theirs for theirs in _measures(fact["text"]) if (theirs.value, theirs.what) not in said and _same(mine, theirs)]
            if same:
                exact = any(theirs.named <= mine.named for theirs in same)
                fits.append((exact, frozenset(theirs.value for theirs in same), fact))
    best = [fit for fit in fits if fit[0]] or fits
    if not best or len({given for _exact, given, _fact in best}) != 1:
        return None
    _exact, given, fact = best[0]
    return {**fact, "says": next(iter(given)) if len(given) == 1 else ""}


def clashes(line: str, bank: list[dict[str, str]], added: list[str]) -> list[str]:
    """The facts that give another number for something a line you're adding measures, each once and in the line's order.
    The lines `added` with it are each read apart, so two new ones that disagree with a fact and each other all count."""
    old = [fact for fact in bank if fact["text"] not in added]
    banks = [old, *([fact] for fact in bank if fact["text"] in added)]
    found = (nearest(line, measure.value, facts) for measure in _measures(plain(line)) for facts in banks)
    return list(dict.fromkeys(fact["text"] for fact in found if fact))


def section_for(line: str, bank: list[dict[str, str]]) -> str:
    """The themed section a line belongs in: the one whose lines, title included, share the most words with it, the
    first of them on a tie. "" when none shares any."""
    words = _stems(plain(line))
    sections: dict[str, set[str]] = {}
    for fact in bank:
        sections.setdefault(fact["section"], _stems(fact["section"])).update(_stems(fact["text"]))
    best = max(sections, key=lambda title: len(words & sections[title]), default="")
    return best if best and words & sections[best] else ""
