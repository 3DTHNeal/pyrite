"""The clauses of a letter or an answer that claim a tie to the job's town: that you grew up or lived there, or have family,
friends or a home there (#948).

checks.set_aside_places lets a draft name the job's town where it only says you live near it or would move there, and a tie
is said in the same shape, so one that Claude made up passed without a word. This finds each tie and whether your sources
say it. It judges nothing: checks.tie_warnings warns of one they don't.
"""
import re
from collections.abc import Iterator
from typing import NamedTuple

GREW, LIVED, FAMILY, FRIENDS, HOME = "grew", "lived", "family", "friends", "home"

_KIN = (r"(?:famil(?:y|ies)(?!\s+of\b)|relatives|folks|(?:grand)?parents|in-laws|kids|children|siblings|(?:grand)?(?:mother|father|son|daughter)s?|"
        r"mom|mum|dad|sisters?|brothers?|wife|husband|(?<!our )partner|spouse|fianc[eé]e?|girlfriend|boyfriend|cousins?|aunts?|uncles?|nieces?|nephews?)"
        # Not "our sister plant" or "a partner site".
        r"(?!\s+(?:plants?|sites?|compan(?:y|ies)|facilit(?:y|ies)|offices?|teams?|labs?|firms?|brands?|programs?|products?|stores?)\b)")
_WHOSE = r"\b(?:my|our|have|having|had|has|['’]ve|with|visit(?:ing)?|near|closer\s+to|close\s+to|see(?:ing)?|got)\s+(?:(?!I\b|we\b)[\w'’-]+\s+){0,3}?"
# The word that makes a tie, the last of them before the place. What was built, brought up or born at work isn't one: "I brought up
# the motor board", "the product was born in Austin", "I built home energy meters".
_BROUGHT_UP = (rf"\b(?:I|we|who|{_KIN})\s+(?:(?:was|were|had\s+been|have\s+been)\s+)(?:(?:mostly|largely|partly|born\s+and)\s+)?brought\s+up\b"
               r"|\bborn\s+and\s+brought\s+up\b|^\W*brought\s+up(?=\s*$)")
_TIES = re.compile(
    rf"\b(?:the|this|that|its|their|our)\s+(?!{_KIN})(?:[\w-]+\s+){{1,3}}(?:was|were|is)\s+born\b|"
    rf"(?P<grew>\bgrew\s+up|\bborn\b(?!\s+and\s+brought)|{_BROUGHT_UP}|\b(?:was|were|and)\s+raised|\bspent\s+my\s+(?:\w+\s+)?(?:childhood|youth|summers)|"
    r"\b(?:my|have|has|deep|with|family)\s+roots|\bmy\s+(?:childhood|hometown)|\b(?:am|['’]m|come|came)\s+(?:originally\s+)?(?=from\s))|"
    r"(?P<lived>\b(?:lived(?!\s+(?:through|and\s+breathed|the\s+(?:problems?|challenges?|pain))\b)|resided|used\s+to\s+live|been\s+living)\b)|"
    rf"(?P<family>{_WHOSE}{_KIN}(?:['’]s?)?(?![\w-]))|(?P<friends>{_WHOSE}friends?\b)|"
    r"(?P<home>\b(?:have|has|['’]ve|own|owned|bought|keep|kept|built)\s+(?:[\w'’-]+\s+){0,3}?(?:home|house|farm|cabin|cottage|condo|apartment)\b"
    r"(?!\s+(?!and\b)[a-z]+\s*$|\s+(?:automation|energy|security|audio|theat(?:er|re)|network\w*|appliances?|batter(?:y|ies)|robots?|health|heating|charg\w+)\b))",
    re.I)
_FAR = r"(?:an?|half\s+an|\d{1,3}|one|two|a\s+few|a\s+couple\s+of)\s+(?:short\s+)?(?:hours?|minutes?|miles?)(?:['’]s?)?(?:\s+drive)?\s+"
_NEAR = re.compile(
    rf"\s*\b(?:in|within|around|near|nearby|by|(?:just\s+)?outside(?:\s+of)?|close\s+to|not\s+far\s+from|"
    rf"(?:{_FAR})?(?:away\s+)?from|{_FAR}(?:outside(?:\s+of)?|(?:north|south|east|west)\s+of))(?:\s+(?:downtown|greater|rural|the))*\s+$", re.I)
# What makes the words between a tie and the place another clause, or a wish: "my family and I could live in Dayton".
_ANOTHER = re.compile(r"[,;:]|\b(?:I|we|would|could|can|will|may|might|to|if|when|so|but|mov\w+|relocat\w+)\b", re.I)
_DENIED = re.compile(r"\b(?:no|not|never|without|neither|nor|if|whether|cannot)\b|n['’]t\b", re.I)
# What stands for a place already named: "there", and "the area" after a word that says near or in it.
_THERE = re.compile(r"\bthere\b(?!\s+(?:is|are|was|were)\b)|\b(?:the|that)\s+(?:area|region|city|town)\b", re.I)
# A tie said after the place: "Dayton, where I grew up", "Dayton is my hometown", "a Dayton native".
_WHERE = re.compile(r"\s*,?\s*(?:(?:is|was|and)\s+)?where\s+(?:I\s+|we\s+)?", re.I)
_YOURS = re.compile(r"\s*,?\s*(?:is\s+|was\s+)?(?:my\s+(?:\w+\s+)?(?:home\s*town|birthplace)\b|(?-i:native)\b(?=\s*(?:$|[.,;:!?]|and\b|who\b|myself\b)))", re.I)
WORDS = 7  # As many words as may stand between a tie and its place.
WINDOW = 160  # As much of a sentence as is read on either side of one.

_BACKS = {
    GREW: re.compile(r"\b(?:gr[eo]wn?\s+up|born|raised|native|home\s*town|childhood|roots|originally\s+from)\b", re.I),
    LIVED: re.compile(r"\b(?:lives?|lived|living|reside[sd]?|residen(?:t|ce)|based|home|gr[eo]wn?\s+up|born|raised|native)\b", re.I),
    FAMILY: re.compile(rf"\b{_KIN}(?![\w-])", re.I), FRIENDS: re.compile(r"\bfriends?\b", re.I),
    HOME: re.compile(r"\b(?:home|house|farm|cabin|cottage|condo|apartment)\b", re.I),
}
# A line that gives your address, or where a job of yours was and when: whoever it's about lived there.
_YOUR_ADDRESS = re.compile(r"[\w.+-]+@[\w-]+\.\w|\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}|\b(?:19|20)\d\d\b")


class Tie(NamedTuple):
    """One claimed tie: what kind it is, and the place as the sentence names it."""
    kind: str
    place: str


def _claimed(text: str) -> str | None:
    """The kind of the last tie in the words before a place, when they run on from it to the place and don't deny it."""
    found = list(_TIES.finditer(text))
    if not found:
        return None
    last = found[-1]
    between = text[last.end():]
    if _ANOTHER.search(between) or len(between.split()) > WORDS:
        return None
    clause = re.split(r"[,;:]|\bbut\b", text[:last.end()])[-1]
    return None if _DENIED.search(clause) or _DENIED.search(between) else last.lastgroup


def found_in(sentence: str, places: re.Pattern[str], earlier: str = "") -> Iterator[Tie]:
    """The ties a sentence claims to a place `places` matches. `earlier` is the place the sentence before named, which a
    "there" may stand for."""
    named = [(m.start(), m.end(), m[0]) for m in places.finditer(sentence)]
    if place := named[0][2] if named else earlier:
        named += [(m.start(), m.end(), place) for m in _THERE.finditer(sentence)]
    for start, end, place in named:
        before, after = sentence[max(0, start - WINDOW):start], sentence[end:end + WINDOW]
        near = _NEAR.search(before)
        kind = None
        if near or sentence[start:end].lower() == "there":
            kind = _claimed(before[:near.start()] + " " if near else before)
            if near and not kind and re.search(r"\bfrom\s+$", before, re.I):  # "I am from Dayton", which the word from ends.
                kind = GREW if re.search(r"\bI(?:['’]m|\s+am|\s+come)\s+(?:originally\s+)?from\s+$", before, re.I) else None
        if not kind and (where := _WHERE.match(after)):
            clause = re.split(r"[,;:.]", after[where.end():])[0]
            kind = None if re.search(r"\b(?:in|near)\s", clause) else _claimed(clause + " ")  # "Where I have family in Troy" is Troy's.
        if not kind and _YOURS.match(after):
            kind = GREW
        if kind:
            yield Tie(kind, place)


def backed(tie: Tie, sources: str, places: re.Pattern[str], states: dict[str, str]) -> bool:
    """Whether a line of your sources says the tie, to the same town. A tie to one of the `states`, whose codes these are by
    name, is backed by one to any place in it, such as "Madison, WI" for Wisconsin.
    Having lived there is backed by your address and by a job you had there too."""
    town = " ".join(tie.place.split(",")[0].split()).lower()
    in_state = re.compile(rf",\s*{states[town]}(?![\w-])") if town in states else None
    for line in sources.splitlines():
        if in_state:
            there = places.search(line) or in_state.search(line)
        else:
            there = places.search(line) and re.search(rf"(?<!\w){re.escape(town)}(?!\w)", line.lower())
        if not there:
            continue
        if _BACKS[tie.kind].search(line) or tie.kind == LIVED and _YOUR_ADDRESS.search(line):
            return True
    return False
