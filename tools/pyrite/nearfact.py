"""The fact a blocked line most likely contradicts, and the section of the fact bank the line belongs in.

The assay says a number isn't in the fact bank, not that the fact bank gives another one for the same thing. A blocked
draft's panel quotes the nearest fact beside the number (#584), and adds a line you keep to the section it fits, beside
a fact it disagrees with (#585). This only points: the verdict is the check's, never this, and where nothing in the
bank counts the same thing it says nothing rather than guess.
"""
import functools
import re
from typing import Any

from assay.numbers import Quantity, quantities
from assay.text import matchable

from . import checks, factsdoc

WORD = re.compile(r"[A-Za-z][A-Za-z'’]*")
# How much of a very long sentence is read either side of a number: what it's about stands near it.
REACH = 400
YEAR = re.compile(r"(?:19|20)\d\d")
# Of the words that say what a number is about, the share two lines must have in common to be about the same thing.
SHARED = 0.5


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


@functools.lru_cache(maxsize=1024)
def _measures(text: str) -> tuple[dict[str, Any], ...]:
    """Each number a line gives that could contradict another: what it is, what it counts, and the words around it. A
    year, or a number that's part of a name such as IEC 62304, counts nothing."""
    found = []
    for sentence in checks._sentences(text):
        for q in quantities(sentence):
            if (q.kind == "number" and YEAR.fullmatch(q.value)) or checks._labelled(sentence, q.start, 0):
                continue
            counts = q.kind in ("number", "spelled")
            noun = checks._stem(checks._count_noun(sentence, q.end)) if counts else ""
            around = _stems(f"{sentence[max(0, q.start - REACH):q.start]} {sentence[q.end:q.end + REACH]}")
            found.append({"value": _said(q), "noun": noun, "kind": "$" if "$" in q.text else "count" if counts else q.kind,
                          "about": {stem for stem in around if not (noun and checks._same_noun(stem, noun))}})
    return tuple(found)


def nearest(line: str, value: str, bank: list[dict[str, str]]) -> dict[str, Any] | None:
    """The fact that gives another number for what `value`, as the finding lists it, measures on this line of a draft, as
    {"text", "section", "close"}. `close` says the two are about the same thing: at least half the words of the shorter
    one are the other's too. Otherwise they only count the same noun. None when no fact does either."""
    ours = _measures(plain(line))
    best: tuple[tuple[bool, int], dict[str, Any]] | None = None
    for mine in (measure for measure in ours if measure["value"] == value):
        for fact in bank:
            for theirs in _measures(fact["text"]):
                if theirs["kind"] != mine["kind"] or any(other["value"] == theirs["value"] for other in ours):
                    continue
                same = bool(mine["noun"] and theirs["noun"]) and checks._same_noun(mine["noun"], theirs["noun"])
                if not same and (mine["noun"] or theirs["noun"]):
                    continue
                shared = len(mine["about"] & theirs["about"])
                least = min(len(mine["about"]), len(theirs["about"]))
                # Without a noun to go by, as for "cut overshoot 40%", more than one word must say it's the same thing.
                close = shared >= (1 if same else 2) and shared >= SHARED * least
                if not close and not same:
                    continue
                rank = (close, shared)
                if best is None or rank > best[0]:
                    best = rank, {**fact, "close": close}
    return best[1] if best else None


def section_for(line: str, bank: list[dict[str, str]]) -> str:
    """The themed section a line belongs in: the one whose lines, title included, share the most words with it, the
    first of them on a tie. "" when none shares any."""
    words = _stems(plain(line))
    sections: dict[str, set[str]] = {}
    for fact in bank:
        sections.setdefault(fact["section"], _stems(fact["section"])).update(_stems(fact["text"]))
    best = max(sections, key=lambda title: len(words & sections[title]), default="")
    return best if best and words & sections[best] else ""
