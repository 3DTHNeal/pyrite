"""The clauses of a letter or an answer that claim a tie to the job's town: that you grew up or lived there, or have family,
friends or a home there (#948).

checks.set_aside_places lets a draft name the job's town where it only says you live near it or would move there, and a tie
is said in the same shape, so one that Claude made up passed without a word. This finds each tie and whether your sources
say it. It judges nothing: checks.tie_warnings warns of one they don't.
"""
import re
from collections.abc import Iterator
from typing import NamedTuple

from assay.factbank import CONTACT_SECTION, HEADING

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
    FAMILY: re.compile(rf"\b{_KIN}(?![\w-])", re.I), FRIENDS: re.compile(r"\bfriends?\b", re.I),
    HOME: re.compile(r"\b(?:home|house|farm|cabin|cottage|condo|apartment)\b", re.I),
}
# What says someone lived in the place it leads to, "Lives near Fargo", "Based in Fargo", "Home: Fargo", or the one just before it,
# "Fargo native". "Raised yield in Fargo" and "home energy meters in Fargo" don't.
_LIVED_IN = re.compile(r"\b(?:live[sd]?|living|reside[sd]?|residing|based|home(?:\s*town)?|gr[eo]wn?\s+up|born|raised)"
                       r"(?:\s+and\s+(?:raised|educated|worked|based))?(?:\s*:|\s+(?:is|was|in|near|at|around|outside|just|since|for|from|until|on|an?|\d+)\b"
                       r"|\s*(?=[(,–—-]|$))[^.;|]{0,60}$", re.I)
_OF_IT = re.compile(r"(?:,?\s+[A-Z]{2})?\s+(?:native|resident|born|raised|based)\b|(?:,?\s+[A-Z]{2})?-(?:born|raised|based)\b(?!\s+[a-z]+s?\b)"
                    r"|(?:,?\s+[A-Z]{2})?\s+(?:is|was)\s+(?:my\s+)?home\b", re.I)


# Who a line says lives there, when that isn't you: "a supplier based in Fargo", "my sister lives in Fargo".
_ANOTHERS = re.compile(rf"\b(?:an?|the|our|their|its|with|for|from|to|{_KIN})\s+(?:[\w-]+\s+){{0,3}}$", re.I)
_MINE = re.compile(r"\bI\b")


class Tie(NamedTuple):
    """One claimed tie: what kind it is, the place as the sentence names it, and how long or since when it says, in years, for
    having lived there."""
    kind: str
    place: str
    years: float = 0
    since: int = 0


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


_SMALL = {word: at for at, word in enumerate(("a", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen",
                                              "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty"), 1)}
_FOR_YEARS = re.compile(rf"\b(?:for|the\s+(?:last|past))\s+(?:[a-z]+\s+){{0,2}}?(?P<n>\d{{1,2}}|{'|'.join(_SMALL)}|thirty|forty|decades|a\s+decade)(?:\+|\b)"
                        r"(?:\s+(?P<tens>decades?))?(?:\s+(?:[a-z]+\s+)?years?)?", re.I)
_SINCE = re.compile(r"\bsince\s+(?:[A-Za-z]+\.?\s+)?((?:19|20)\d\d)\b", re.I)


_CLAUSE = re.compile(r"[,;:]|\b(?:and|but|while|before|after|where)\b", re.I)


def _how_long(before: str, after: str) -> tuple[float, int]:
    """How many years, and since which, a sentence says you lived in a place, by the words around it, or 0 for each it doesn't
    say. "For ten years, I lived in Fargo" and "Fargo, where I lived for ten years" say it in a clause beside its own."""
    where = _WHERE.match(after)
    opening = re.match(r"\W*(?:for|since|over)\b[^,]*,", before, re.I)
    said = f"{opening[0] if opening else ''} {_CLAUSE.split(before)[-1]} . {_CLAUSE.split(after[where.end() if where else 0:])[0]}"
    since = _SINCE.search(said)
    years = 0.0
    for m in _FOR_YEARS.finditer(said):
        n = " ".join(m["n"].lower().split())
        if n in ("decades", "a decade") or m["tens"] or re.search(r"years?$", m[0], re.I):
            years = {"decades": 20, "a decade": 10, "thirty": 30, "forty": 40}.get(n) or float(_SMALL.get(n) or n) * (10 if m["tens"] else 1)
            break
    return years, int(since[1]) if since else 0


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
            years, since = _how_long(before, after) if kind == LIVED else (0, 0)
            yield Tie(kind, place, years, since)


# What sets the parts of a heading or an address apart: "Prairie Avionics | Fargo, ND", "Lead (Fargo, ND)".
_PARTS = re.compile(r"[|·•;()]|\s{2,}|\s[-–—]\s")
_LISTED = re.compile(r"^\s*(?:[-*+•]|\d{1,2}[.)])\s+")
_LABEL = re.compile(r"^\s*(?:(?:home\s+)?address|home|location|city|residence|based\s+in|lives?\s+in)\s*:\s*", re.I)
_REACHED_AT = re.compile(r"[\w.+-]+@[\w-]+\.\w|\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}")
_LINK = re.compile(r"\b[\w-]+\.[a-z]{2,}/\S", re.I)
# When a job was: "Jun 2014 – May 2018", "2014 to present", "06/14 – 05/18", "2016".
_WHEN = (r"\b(?:(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|Spring|Summer|Fall|Autumn|Winter)[a-z]{0,6}\.?,?\s{1,3}|\d{1,2}/)?"
         r"(?:19|20)\d\d\b")
_DATES = re.compile(rf"[\s,(]{{0,3}}(?P<start>{_WHEN})(?:\s{{0,3}}(?:[-–—]|to|until)\s{{0,3}}(?P<end>{_WHEN}|(?:present|now|current|today)\b))?\)?", re.I)
# A job done from somewhere else than where its employer is. "Remote sensing" is the work itself.
_REMOTE = re.compile(r"\b(?:remote(?:ly)?|telecommut\w+)\b(?!\s+(?:sens|control|operat|monitor|access|diagnos|terminal|vehicle|hands))", re.I)
# What says a line is about the work, and not where it was: "Client: Holt Foods, Fargo, ND", "Sold to plants in Austin, Fargo, ND".
_THE_WORK = re.compile(r"^\s*(?:(?!(?:applied|advanced|embedded|certified|associated|united|allied|consolidated|integrated)\b)\w+ed|sold|built|ran|led|wrote|"
                       r"made|won|drove|kept|took|brought|never|not)\b|\b(?:in(?!\s+(?:test|residence|training)\b)|(?<!assistant )to|from|near|on|into|by|"
                       r"(?:client|customer|supplier|vendor)(?:['’]?s)?['’]?\s+(?:sites?|plants?|facilit(?:y|ies)|offices?|labs?))\b", re.I)
_LETTER = re.compile(r"^\s*(?:dear|hello|hi|greetings|to\s+(?:whom|the)|sincerely|(?:best|kind|warm)?\s*regards|respectfully)\b", re.I)
NOW = 9999
ROLE_WORDS = 8  # As many words as a line under a job's heading may have and still be its title, place or dates, unless it's in bold.


def _plain(row: str) -> str:
    return re.sub(r"[*_]{1,3}", "", row).strip()


class _Named:
    """Whether a part of a heading or an address is the place a tie is to, and not only a name with the place in it, as
    "Fargo display rig" is. A town beside another state than the job's own is another town."""

    def __init__(self, town: str, places: re.Pattern[str], states: dict[str, str]) -> None:
        def spelled(name: str) -> str:
            return r"\s+".join(map(re.escape, name.split()))
        self.codes = states
        self.wanted = {states[town]} if town in states else {
            code for code in states.values() if (found := places.search(f"{town}, {code}")) and found.end() == len(town) + 4}
        self.state = rf"(?P<state>{'|'.join(states.values())}|(?i:{'|'.join(map(spelled, sorted(states, key=len, reverse=True)))}))(?![\w-])"
        after = r"(?:,?\s+\d{5}(?:-\d{4})?)?(?:,?\s+(?:USA?|U\.S\.(?:A\.)?|United\s+States))?(?i:\s+(?:metro(?:politan)?\s+)?(?:area|region))?[\s,.:]*"
        a_town = rf"(?i:(?:greater\s+)?{spelled(town)})(?:[-–/][A-Z][\w.]+(?:\s[A-Z][\w.]+)?)?"  # "Fargo-Moorhead" too.
        place = rf"(?:[^,:]{{2,40}}[\s,]\s*)?{self.state}" if town in states else rf"{a_town}(?:,?\s+{self.state})?"
        self.address = re.compile(rf"(?:\d[^,]*,)*\s*{place}{after}")
        self.heading = re.compile(rf"(?:[^,]+,)*\s*(?:[^,]*\sin\s+)?{place}{after}")
        self.line = re.compile(rf"(?P<of>(?:[^,:]+,)*)\s*{place}{after}")
        self.other = re.compile(rf"(?:[^,:]+,)*\s*[^,:]{{2,40}},\s*{self.state}{after}")
        self.in_state = town in states
        self.next_row = re.compile(rf"\s*{self.state}{after}")

    def _agrees(self, state: str | None) -> bool:
        return not state or not self.wanted or (self.codes.get(" ".join(state.lower().split())) or state) in self.wanted

    def in_heading(self, row: str) -> bool:
        return any((found := self.heading.fullmatch(part)) and self._agrees(found["state"]) for part in _PARTS.split(_DATES.sub(" | ", _plain(row))))

    def in_line(self, row: str) -> bool:
        """Whether a line that's no heading gives the place as where a job was, by itself or after a title or an employer."""
        return any((found := self.line.fullmatch(part)) and self._agrees(found["state"])
                   and not _THE_WORK.search(part[:found.start("state")] if self.in_state else found["of"])
                   for part in _PARTS.split(_DATES.sub(" | ", _LABEL.sub("", _plain(row)))))

    def in_another(self, row: str) -> bool:
        """Whether a line gives some town and its state."""
        return any(self.other.fullmatch(part) for part in _PARTS.split(_DATES.sub(" | ", _LABEL.sub("", _plain(row)))))

    def in_address(self, row: str, below: str) -> bool:
        """Whether a row of a contact block is that place, whose state may be on the row `below` it."""
        for part in _PARTS.split(_LABEL.sub("", _plain(row))):
            if found := self.address.fullmatch(part):
                state = found["state"] or ((beside := self.next_row.match(_plain(below))) and beside["state"])
                if self._agrees(state):
                    return True
        return False


def _address_over_rows(rows: list[str], named: _Named) -> bool:
    """Whether a contact block, the rows under a file's name or under "Contact", gives the place on one of its lines and your
    phone or email on any. Past its first paragraph only what's an address, a link or a number goes on with it, and nothing
    does in a letter, whose next lines are the employer's address."""
    block: list[str] = []
    paragraph = 0
    a_letter = any(map(_LETTER.match, rows))
    for row in rows:
        row = _LISTED.sub("", row).removeprefix("@ ")
        if not row.strip():
            paragraph += bool(block) and bool(block[-1])
            block.append("")
        elif paragraph and (a_letter or not (_REACHED_AT.search(row) or _LINK.search(row) or re.match(r"\s*\d+\s[^,]*[^\W\d]", row)
                                             or named.in_address(row, "") or named.next_row.match(_plain(row)))):
            break
        else:
            block.append(row)
    block = [row for row in block if row]
    return any(map(_REACHED_AT.search, block)) and any(named.in_address(row, below) for row, below in zip(block, [*block[1:], ""], strict=True))


class _Job(NamedTuple):
    """What the lines of a job, or of one of its roles, say of where and when it was."""
    here: bool = False
    other: bool = False  # It was in another town. The first its lines give counts.
    remote: bool = False
    spans: tuple[tuple[int, int], ...] = ()  # The years it ran from and to, NOW for a job you still have.

    def with_row(self, here: bool, row: str, named: _Named) -> "_Job":
        here = self.here or here and not self.other
        return _Job(here, self.other or not here and named.in_another(row), self.remote or bool(_REMOTE.search(row)), (*self.spans, *_spans(row)))


def _spans(row: str) -> list[tuple[int, int]]:
    years = [(int(m["start"][-4:]), int(end[-4:]) if (end := m["end"] or m["start"])[-1].isdigit() else NOW) for m in _DATES.finditer(row)]
    return [(min(span), max(span)) for span in years]


def _jobs(lines: list[str], named: _Named) -> Iterator[_Job]:
    """Each job your sources give, and each role of one with where and when the job itself was: under a ### heading, by its heading,
    the lines before its first bullet and those of each #### role; and on a line of its own, "Lead, Fargo, ND, 2014 – 2018"."""
    level = 0
    job = role = None
    own = False
    for line in [*lines, "# "]:
        heading = HEADING.match(line)
        if heading and len(heading[1]) <= 3:
            if job:
                yield _whole(job, role)
            level, role, own = len(heading[1]), None, True
            job = _Job().with_row(named.in_heading(heading[2]), heading[2], named) if level == 3 else None
        elif heading and job:
            if role:
                yield _whole(job, role)
            role, own = _Job().with_row(named.in_heading(heading[2]), heading[2], named), True
        elif not line.strip():
            continue
        elif job and own and not _LISTED.match(line):
            if len(line.split()) <= ROLE_WORDS or re.match(r"\s*[*_]", line):
                if role:
                    role = role.with_row(named.in_line(line), line, named)
                else:
                    job = job.with_row(named.in_line(line), line, named)
        else:
            own = False
            row = _LISTED.sub("", line)
            if (here := named.in_line(row)) and _DATES.search(row) or any(m["end"] for m in _DATES.finditer(row)):
                yield _Job().with_row(here, row, named)


def _whole(job: _Job, role: _Job | None) -> _Job:
    """A job, or one of its roles with what the job's own lines say of it: where and when it was, unless the role says."""
    if role is None:
        return job
    return _Job(role.here or job.here and not role.other, False, job.remote or role.remote, role.spans or job.spans)


def _long_enough(tie: Tie, spans: set[tuple[int, int]], latest: int, this_year: int) -> bool:
    """Whether jobs of these years make it true that you've lived there as long as a tie says, or since then. `latest` is the last
    year your sources give a job, which is as good as now for one they don't say you still have."""
    if tie.since and not any(start <= tie.since and end >= latest for start, end in spans):
        return False
    return len({year for start, end in spans for year in range(start, min(end, this_year) + 1)}) >= tie.years


def _lived(tie: Tie, lines: list[str], places: re.Pattern[str], there: list[str], named: _Named, this_year: int) -> bool:
    """Whether your sources say you lived in the place: in a sentence, by your own address, or by a job you had there that wasn't
    remote, each on one line or over several (#951). A job says so only for as long as it ran."""
    for line in there:
        row = _LISTED.sub("", line).removeprefix("@ ")
        if _REACHED_AT.search(row) and (named.in_address(row, "") or named.in_line(_REACHED_AT.sub(" | ", row))):
            return True
        for m in places.finditer(line):
            before = line[max(0, m.start() - WINDOW):m.start()]
            said = _LIVED_IN.search(before)
            whose = re.split(r"[;.]", before[:said.start()])[-1] if said else ""
            if said and not _DENIED.search(whose) and not (_ANOTHERS.search(whose) and not _MINE.search(whose)) or _OF_IT.match(line, m.end()):
                return True
        if any(other.kind in (GREW, LIVED) for other in found_in(line, places)):
            return True
    headings = [(at, len(found[1]), found[2]) for at, line in enumerate(lines) if (found := HEADING.match(line))]
    for (at, level, title), (ends, _level, _title) in zip(headings, [*headings[1:], (len(lines), 0, "")], strict=False):
        if (level == 1 or CONTACT_SECTION.match(title)) and _address_over_rows(lines[at + 1:ends], named):
            return True
    jobs = list(_jobs(lines, named))
    spans = {span for job in jobs if job.here and not job.remote for span in job.spans}
    return bool(spans) and _long_enough(tie, spans, max((end for job in jobs for _start, end in job.spans if end != NOW), default=0), this_year)


def backed(tie: Tie, sources: str, places: re.Pattern[str], states: dict[str, str], this_year: int) -> bool:
    """Whether a line of your sources says the tie, to the same town. A tie to one of the `states`, whose codes these are by
    name, is backed by one to any place in it, such as "Madison, WI" for Wisconsin. What backs having lived there is _lived()'s to say, `this_year`
    being how far a job you still have has run."""
    town = " ".join(tie.place.split(",")[0].split()).lower()
    in_state = re.compile(rf",\s*{states[town]}(?![\w-])") if town in states else None
    lines = sources.splitlines()
    there = [line for line in lines if (
        places.search(line) or in_state.search(line) if in_state
        else places.search(line) and re.search(rf"(?<!\w){re.escape(town)}(?!\w)", line.lower()))]
    if tie.kind == LIVED:
        return _lived(tie, lines, places, there, _Named(town, places, states), this_year)
    return any(_BACKS[tie.kind].search(line) for line in there)
