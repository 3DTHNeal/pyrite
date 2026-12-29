"""Figures a draft writes in ways the assay doesn't read as one, since each is also an ordinary way to say something else:
"twentyfold", "x8", "three quarters", "more than half", "to a third", "three times faster", "2/3", "7-figure" and "€9.000" where a
source has a 9 (#285).

The assay blocks a number no source gives, and these pass it without a word. This finds them, says what each one is, and
whether a source gives that amount in any form. It judges nothing: checks.figure_warnings warns of one that none does. What the
assay does read is left to it, so a form it learns to read stops being found here by itself. Numbers it reads so since 1.11,
"$3.000.000", "7_000 units" and "USD900K", are found by `respelled`, for the checks that have to know what's in them.
"""
import functools
import itertools
import re
from collections.abc import Iterable, Iterator
from typing import NamedTuple

from assay.numbers import Quantity, in_digits, quantities

from . import units

MULTIPLE, SHARE, NUMBER, SUM = "multiple", "share", "number", "sum"


class Figure(NamedTuple):
    """One figure: where it stands in its line, as it's written, and what it is. A share is a part of one, and a sum
    is known only by how many figures long it is. A share said to be more than, nearly or about its amount may be any from
    `low` to `high`, and one that something was cut `to` is what's left of it. A `rough` one gives no amount, "most of"."""
    start: int
    end: int
    said: str
    kind: str
    amount: float
    low: float = 0
    high: float = 0
    left: bool = False
    rough: bool = False

    def read(self) -> str:
        """What the figure is, as a warning says it."""
        if self.kind == SUM:
            return f"a sum {self.amount:.0f} figures long"
        if self.rough:
            return "or over half" if self.low < 0.6 else "or close to all"
        if self.kind == SHARE:
            return f"or {int(100 * self.amount + 0.5)}%"
        return f"or {self.amount:,.12g}{'x' if self.kind == MULTIPLE else ''}"


_ONES = {name: at for at, name in enumerate(("one", "two", "three", "four", "five", "six", "seven", "eight", "nine"), 1)}
_TEENS = {name: at for at, name in enumerate(("eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"), 11)}
_TENS = {name: 10 * at for at, name in enumerate(("twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"), 2)}
_PARTS = {"half": 2, "third": 3, "quarter": 4, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10}

_FOLD = re.compile(rf"\b(?:(?P<tens>{'|'.join(_TENS)})(?:[- ]?(?P<ones>{'|'.join(_ONES)}))?|(?P<teens>{'|'.join(_TEENS)}))[- ]?fold\b", re.I)
# "x8", but not the lanes of a card, "PCIe x8", nor the name of a processor.
_BY = re.compile(r"(?<![\w.,/×-])(?<!\d )[x×](?!(?:86|64|32)\b)(?P<by>\d{1,4}(?:\.\d+)?)(?![\w/×]|-(?!x\d)|\.\d)")
_LANES = re.compile(r"(?:\bPCIe?|\bPCI[ -]Express|\bSATA|\bNVMe|\bDDR\w*|\bGen\s?\d|\blanes?|\bslots?)\s*$", re.I)
_LANES_AFTER = re.compile(r"\s*(?:lanes?|slots?|links?|cards?|risers?|architectures?|processors?)\b", re.I)
_TIMES = re.compile(r"(?<![\w.,-])(?P<times>\d{1,4}(?:\.\d+)?)(?:-times\b|\s+times\s+over\b)", re.I)

_WORDED = re.compile(rf"\b(?P<of>a|{'|'.join(_ONES)}|\d{{1,2}})[- ](?P<part>{'|'.join(_PARTS)})(?P<more>s?)\b(?![-'’])", re.I)
_SLASHED = re.compile(r"(?<![\w./⁄$€£-])(?<!\d )(?P<top>\d)(?P<bar>\s?[/⁄]\s?)(?P<bottom>\d{1,2})(?![\w/⁄-]|\.\d|[\"”″'])")
# What a part is cut into, or a length or a time that a fraction only measures: "a half hour", "3/8 inch", "one third party".
_MEASURED = re.compile(r"\s+(?:(?:an?\s+)?(?:hours?|days?|minutes?|seconds?|weeks?|months?|years?|inch(?:es)?|in\.|miles?|feet|foot|ft|m?m\b|cm|"
                       r"cups?|points?|steps?|turns?|marathons?|scale|dozen|percent|million|billion|part(?:y|ies)|rounds?|graders?|grade)\b)", re.I)
# What says a fraction is a share of something, before it or after it.
_OF_IT = re.compile(r"\s+(?:of\b(?!\s+(?:(?:steady|strong|straight|consecutive|solid|record|revenue|sales|profit)\s+)*(?:growth|profits?|results|losses|"
                    r"(?:19|20)\d\d|fiscal|last|this|next)\b)|(?:less|more|fewer|faster|slower|lower|higher|shorter|smaller|larger|cheaper|quicker|"
                    r"the|as)\b)", re.I)
_NEARLY = r"(?:about|around|roughly|nearly|almost|approximately|just|over|under|only|some)"
_BY_IT = re.compile(rf"\b(?:(?:by|than|least|most|{_NEARLY})\s+)(?:{_NEARLY}\s+)*$", re.I)
# How a share is said to be more than its amount, less than it or near it, and how far from it a source's own figure may be for
# the words to be true: "by more than half" of 55%, "by nearly half" of 45%, and "by about a third" of 35%.
_ABOVE = r"(?:(?:well|just|a\s+little|slightly|far)\s+)?(?:more\s+than|over|above|upwards\s+of|at\s+least|(?:no|not)\s+less\s+than)"
_BELOW = (r"(?:(?:well|just|a\s+little|slightly|very)\s+)?(?:nearly|almost|close\s+to|(?:not\s+)?quite|less\s+than|under|up\s+to|as\s+much\s+as"
          r"|at\s+most|(?:no|not)\s+more\s+than)")
_ABOUT = r"(?:about|around|roughly|approximately|some|just|only|easily|fully)"
_HEDGE = rf"(?:(?P<above>{_ABOVE})|(?P<below>{_BELOW})|{_ABOUT})"
_HEDGED = re.compile(rf"\b(?P<by>by|to)\s+(?P<hedge>{_HEDGE})\s+$", re.I)
_HALF = re.compile(rf"\b(?:by|to)\s+(?:(?:{_ABOVE}|{_BELOW}|{_ABOUT})\s+)?(?P<half>half)\b(?![-'’])", re.I)
_CLOSE, _NEAR_IT = 0.1, 0.05
# "Cut to a third", not "expanded to a third site" or "to a third": what's left after a cut, with no thing it's the third of.
_CUT = re.compile(r"\b(?:cut|reduc|lower|shr[aiu]nk|drop|down|trim|decreas|f[ae]ll|slash|br(?:ing|ought)|short|squeez|halv|scal|t(?:ook|ake|aking)\b)", re.I)
_NOTHING_MORE = re.compile(r"\s*(?:$|[^\w\s]|(?:of|and|or|but|in|on|at|for|with|within|over|after|before|by|while|when|where|from|through|across|since"
                           r"|during|without|using|compared|versus|per|its|their|the|as|what|that|which|so|then)\b)", re.I)
# "Three times faster", "three times the volume" and "three times as many", not "three times a week".
_WORD_TIMES = re.compile(r"\b(?P<word>two|three|four|five|six|seven|eight|nine|ten)[- ]times\s+(?:(?:more|less|fewer|better|worse)\b"
                         r"|(?!(?:over|other|under|after|ever|never|whether|winner|together|however)\b)[a-z]+er\b|as\s+[a-z]+\s+as\b"
                         r"|as\s+(?:many|much|fast|quick|quickly|often|large|big|long)\b"
                         r"|the\s+(?:(?:usual|normal|previous|old|original|average|industry|team)\s+)?(?:size|speed|volume|rate|output|throughput|number|amount|capacity|work|"
                         r"traffic|revenue|sales|load|pace|cost|price|value|performance|average|norm|target)\b)", re.I)
_WHILE = re.compile(rf"\b(?:for|in|within|over|last|past|next|first|final|after|every|each)\s+(?:the\s+)?(?:(?:last|past|next|first|final)\s+)?"
                    rf"(?:{_NEARLY}\s+)*$", re.I)
# What two numbers and a slash name rather than share: "phase 2/3".
_NAMES = re.compile(r"\b(?:phase|tier|level|type|class|stage|version|page|part|step|gen|generation|group|category|grade|season|section|"
                    r"question|SIL|ASIL)s?\s+$", re.I)
NEAR = 40  # How far before and after a figure is read for what it says.

# "Most of the people I hired had been promoted" and "resolved nearly all of our open tickets": a share in a word, of what came of the work. What
# most of them were or did all day, "most of my patients were elderly", is no result, nor is most of a time or of one thing.
_MOST = re.compile(r"\b(?P<said>(?P<all>(?:nearly|almost|virtually|practically)\s+(?:all|every\s+one))(?:\s+of)?|(?:the\s+)?(?:(?:vast|great|"
                   r"large)\s+)?majority\s+of|most\s+of)\s+"
                   r"(?:(?:the|our|my|its|their|those|these)\s+)?(?:(?!of\b)[\w'’-]+\s+){0,2}?"
                   r"(?!(?:years|days|weeks|months|hours|nights|mornings|afternoons|evenings|weekends|holidays|summers|winters|times)\b)"
                   r"(?:[\w'’-]+[^\Ws]s|people|children|women|men|staff)\b", re.I)
_CAME_OF_IT = (r"(?:promoted|stayed|passed|improved|said(?!\s+(?:the\s+same|so|it|yes|no|hello)\b)|reported|returned|recovered|renewed|re-?signed|"
               r"finished|completed|graduated|adopted|switched|retained|exceeded|beat|"
               r"reached|gained|dropped|fell|rose|grew|closed|resolved|solved|approved|accepted|funded|certified|licensed|rated|recommended|won|doubled|tripled|"
               r"eliminated|automated|converted|cleared|cured|hired|placed\s+in|met\s+(?:their|the|our)|came\s+back|went\s+on\s+to|moved\s+(?:up|on\s+to|into))")
_RESULT_AFTER = re.compile(rf"[^.;:]{{0,80}}?(?<!\bI )(?<!\bwe )(?<!\b[Ww]ho )\b{_CAME_OF_IT}\b", re.I)
_RESULT_BEFORE = re.compile(r"(?:\b(?:I|we|and|we['’]ve|I['’]ve|have)\s+(?:\w+ly\s+)?|^\W*)(?:automated|eliminated|removed|resolved|solved|closed|"
                            r"cleared|retained|kept|converted|"
                            r"won\s+back|recovered|renewed|promoted|cut|replaced|collected)\s+$", re.I)
_OPENS_CLAUSE = re.compile(r"(?:^\W*|[,;:—–]\s*|\b(?:and|but|that|so|where|because|until|which|when|while|then|now|today)\s+"
                           r"|^\W*(?:by|within|in|after|at|since|over|last|this)\b[^.;:]{0,30}\s)$", re.I)
# How a source says such a share, or one that makes it true: "every order went out the same day".
_ROUGHLY = re.compile(r"\b(?:(?P<all>(?:(?:nearly|almost|virtually|practically)\s+)?(?:all|every|each|everyone))|most|majority)\b", re.I)


def _in_a_word(text: str) -> Iterator[Figure]:
    """The shares a line gives in a word, of what came of the work."""
    for m in _MOST.finditer(text):
        before = text[max(0, m.start() - NEAR):m.start()]
        if _RESULT_BEFORE.search(before) or _OPENS_CLAUSE.search(before) and _RESULT_AFTER.match(text, m.end()):
            low, amount = (0.85, 0.95) if m["all"] else (0.5, 0.75)
            yield Figure(m.start("said"), m.end("said"), m["said"].lower(), SHARE, amount, low, 1.0, rough=True)


_MONEY = re.compile(r"(?P<sign>[$€£])\s?(?P<money>\d{1,3}(?:\.\d{3}){2,4}|\d{2,3}\.\d{3}|\d\.000)(?![\d,]|\.\d)")
_DOTTED = re.compile(r"(?<![\w.,$€£-])(?<![$€£] )(?P<dotted>\d{1,3}(?:\.\d{3}){2})(?![\w-]|[.,]\d)")
_UNDERSCORED = re.compile(r"(?<![\w.,])(?P<under>\d{1,3}(?:_\d{3})+)(?![\w.]\d|\w)")
_LONG = re.compile(r"(?<![\w.,-])(?P<long>[4-9]|1[0-2])(?:-figures?\b|\s+figure\b|\s+figures\b(?P<many>))", re.I)
_MONEY_BEFORE = re.compile(r"\b(?:sav\w+|earn\w*|worth|into|reach\w*|low|mid|high|rais\w+|made|making|paid|clos\w+|sold|won|spen[dt]\w*)\s+$", re.I)
_LISTED = re.compile(r"\s*(?:and|or|in|for|with|,)", re.I)
# A letter O where a zero belongs. A small one only between digits, since "4o" names a model.
_LETTER_O = re.compile(r"(?<![\w.,-])(?<!GPT )(?=\d*[Oo])(?P<zeros>\d(?:\d|O|o(?=\d))*)(?P<scale>[KkMB])?(?!\w)")
_SCALES = {"": 1, "k": 1e3, "m": 1e6, "b": 1e9}


def _left(before: str, after: str) -> bool:
    """Whether "to a third" between these is what a cut left, not the third of some thing."""
    return bool(_CUT.search(before) and _NOTHING_MORE.match(after))


def _hedged(start: int, end: int, text: str, amount: float, hedge: re.Match[str] | None) -> Figure:
    """A share as said, with the words before it that make it more than its amount, less or about it."""
    if hedge is None:
        return Figure(start, end, text[start:end], SHARE, amount, left=bool(re.search(r"\bto\s+$", text[max(0, start - NEAR):start], re.I)))
    low, high = (0.0, _CLOSE) if hedge["above"] else (-_CLOSE, 0.0) if hedge["below"] else (-_NEAR_IT, _NEAR_IT)
    opens = start - len(hedge[0]) + hedge.start("hedge") - hedge.start()
    return Figure(opens, end, text[opens:end], SHARE, amount, amount + low, amount + high, hedge["by"].lower() == "to")


def _shares(text: str, sure: bool = False) -> Iterator[Figure]:
    """The fractions a line gives as a share. With `sure`, any it gives, however it's put, as a source's are read."""
    for m in _HALF.finditer(text):
        before, after = text[max(0, m.start("half") - NEAR):m.start("half")], text[m.end():m.end() + NEAR]
        hedged = _HEDGED.search(before)
        if _MEASURED.match(after) is None and (hedged or m[0].lower().startswith("to") and _left(before, after)):
            yield _hedged(m.start("half"), m.end(), text, 0.5, hedged)
    for m in _WORDED.finditer(text):
        of, part = m["of"].lower(), m["part"].lower()
        top, bottom = int(of) if of.isdigit() else _ONES.get(of, 1), _PARTS[part]
        if not 0 < top < bottom:
            continue
        before, after = text[max(0, m.start() - NEAR):m.start()], text[m.end():m.end() + NEAR]
        if sure:
            share = True
        elif _MEASURED.match(after) or (top == 1) == bool(m["more"]):
            share = False
        elif of == "a" or top == 1 and re.search(r"\bto\s+$", before, re.I):
            # "By a half" and "to a third". The assay reads "by a third".
            share = bool(before.lower().endswith("by ") or _HEDGED.search(before) or re.search(r"\bto\s+$", before, re.I) and _left(before, after))
        elif part == "quarter":
            share = bool(_OF_IT.match(after) or _BY_IT.search(before) and not _WHILE.search(before))  # Or a stretch of a year.
        else:
            share = "-" in m[0] or bool(_OF_IT.match(after) or _BY_IT.search(before))
        if share:
            yield _hedged(m.start(), m.end(), text, top / bottom, None if sure else _HEDGED.search(before))
    for m in _SLASHED.finditer(text):
        top, bottom = int(m["top"]), int(m["bottom"])
        if not 0 < top < bottom or not sure and bottom > 10:
            continue
        before, after = text[max(0, m.start() - NEAR):m.start()], text[m.end():m.end() + NEAR]
        if sure or _MEASURED.match(after) is None and not _NAMES.search(before) and ("⁄" in m["bar"] or _OF_IT.match(after) or _BY_IT.search(before)):
            yield Figure(m.start(), m.end(), m[0].replace("⁄", "/"), SHARE, top / bottom)


def _found(text: str) -> Iterator[Figure]:
    for m in _FOLD.finditer(text):
        amount = _TEENS[m["teens"].lower()] if m["teens"] else _TENS[m["tens"].lower()] + _ONES.get((m["ones"] or "").lower(), 0)
        yield Figure(m.start(), m.end(), m[0], MULTIPLE, amount)
    for m in _BY.finditer(text):
        if not _LANES.search(text, max(0, m.start() - NEAR), m.start()) and not _LANES_AFTER.match(text, m.end()):
            yield Figure(m.start(), m.end(), m[0], MULTIPLE, float(m["by"]))
    for m in _TIMES.finditer(text):
        yield Figure(m.start(), m.end(), m[0], MULTIPLE, float(m["times"]))
    for m in _WORD_TIMES.finditer(text):
        yield Figure(m.start(), m.end("word") + len(" times"), text[m.start():m.end("word") + len(" times")], MULTIPLE, _ONES.get(m["word"].lower(), 10))
    yield from _shares(text)
    yield from _in_a_word(text)
    for pattern, name in ((_MONEY, "money"), (_DOTTED, "dotted"), (_UNDERSCORED, "under")):
        for m in pattern.finditer(text):
            yield Figure(m.start(), m.end(), m[0], NUMBER, float(re.sub(r"[._]", "", m[name])))
    for m in _LONG.finditer(text):
        if m["many"] is None or _MONEY_BEFORE.search(text, max(0, m.start() - NEAR), m.start()) and not _LISTED.match(text, m.end()):
            yield Figure(m.start(), m.end(), m[0], SUM, float(m["long"]))
    for m in _LETTER_O.finditer(text):
        yield Figure(m.start(), m.end(), m[0], NUMBER, float(re.sub("[Oo]", "0", m["zeros"])) * _SCALES[(m["scale"] or "").lower()])


# What each figure has in it, so a line with none is passed by at once.
_ANY = re.compile(r"fold\b|[x×]\d|\btimes\b|-times|hal(?:f|ves)\b|\bmost\s+of\b|\bmajority\s+of\b|\b(?:all|every\s+one)\b|(?:third|quarter|fourth|"
                  r"fifth|sixth|seventh|eighth|ninth|tenth)s?\b|"
                  r"\d\s?[/⁄]\s?\d|\d\.\d{3}|\d_\d|figure|\d[Oo]", re.I)


_CODE = re.compile(r"[A-Z]{3}(?=\d)")  # A currency code against its amount, USD900K.


def respelled(text: str) -> list[Quantity]:
    """The numbers of one line that are written so that their digits alone say something else, "$3.000.000", "9.000" or "USD900K",
    and that the assay reads by what they say, each once: "7_000 times faster" is a multiple, and its 7,000 no other number."""
    read = in_digits(text)
    found = [q for q in quantities(text) if q.also or _CODE.match(q.text) or read[q.start:q.end] != q.text]
    multiples = {q.start for q in found if q.kind == MULTIPLE}
    return [q for q in found if q.kind == MULTIPLE or q.start not in multiples]


def plainly(q: Quantity) -> str:
    """A number that respelled() finds as it's written most often, in as many characters: "9,000" for "9.000" and "  $3M" for
    "USD3M"."""
    return _CODE.sub("  $", q.text.replace(".", ",") if q.also else in_digits(f"{q.text} units")[:len(q.text)])


def read_by_the_assay(text: str) -> list[tuple[int, int]]:
    """Where one line gives a number that the assay reads by what it says and by nothing else, as "9.000", read as a 9 too, isn't."""
    return [(q.start, q.end) for q in respelled(text) if not q.also]


def unread(text: str) -> list[Figure]:
    """The figures of one line that the assay doesn't read, in the order they stand."""
    if not _ANY.search(text):
        return []
    found = sorted(set(_found(text)))
    held = [*read_by_the_assay(text), *((q.start, q.end) for q in quantities(text) if q.kind == MULTIPLE)] if found else []
    taken = {at for start, end in held for at in range(start, end)}
    return [figure for figure in found if taken.isdisjoint(range(figure.start, figure.end))]


def blanked(text: str, spans: Iterable[tuple[int, int]]) -> str:
    """One line with a space for each character of these stretches of it."""
    letters = list(text)
    for start, end in spans:
        letters[start:end] = " " * (end - start)
    return "".join(letters)


def without(text: str) -> str:
    """One line with each number blanked that the assay reads by what it says, so the USD of "USD3M" is no term."""
    return blanked(text, read_by_the_assay(text))


class Decades(NamedTuple):
    """How long a line says something went on, in decades or in years written as a word: where, as it's written, the years it comes to, the
    least that makes it true, and what it was."""
    start: int
    said: str
    years: int
    least: float
    of: str


# "A decade", "two decades" and "more than a decade and a half", and "decades of", which is two at least. "The past decade" is a time and
# no length, and nor is "a decade ago" or "a decade-old system".
_DECADES = re.compile(rf"\b(?:(?:(?P<above>{_ABOVE})|(?P<below>{_BELOW}|the\s+better\s+part\s+of)|{_ABOUT})\s+)?"
                      rf"(?:(?P<count>an?(?:\s+full)?|{'|'.join(_ONES)}|[1-9])\s+decades?(?P<half>\s+and\s+a\s+half)?|(?P<many>(?:several\s+)?decades)(?=\s+(?:of|in)\b))\b"
                      r"(?![\s-]+(?:old|ago|later|earlier|before|from\s+now)\b)", re.I)
_LASTING = re.compile(r"\s+(?:(?:of|in|as|with|leading|managing|building|working\s+(?:in|on|with))\s+)(?P<of>[^.,;:()]{1,80}?)"
                      r"(?=[.,;:()]|\s+(?:and|at|with|who|that|to|across|for)\b|$)", re.I)


# "Over ten years", which the assay reads as a figure only from eleven up. "Two years ago", "a three years' plan" and "the next five years" are
# no length of what you did.
_YEAR_WORDS = {"thirty": 30, "a dozen": 12} | {word: n for n, word in enumerate((
    "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
    "seventeen", "eighteen", "nineteen", "twenty"), 2)}
_WORD_YEARS = re.compile(
    rf"(?<!next\s)(?<!coming\s)(?<!every\s)(?<!first\s)(?<!within\s)\b"
    rf"(?:(?:(?P<above>{_ABOVE})|(?P<below>{_BELOW}|the\s+better\s+part\s+of)|{_ABOUT})\s+)?"
    rf"(?:the\s+(?:last|past)\s+)?(?P<count>{'|'.join(_YEAR_WORDS)})\s+(?:(?:full|long|solid)\s+)?years(?P<half>\s+and\s+a\s+half)?\b"
    r"(?!['’]|[\s-]+(?:old|ago|later|earlier|before|after|from\s+now|apart|in\s+a\s+row|running|straight|ahead|of\s+(?:age|warranty|data))\b)", re.I)


def decades(text: str) -> Iterator[Decades]:
    """Each length of time one line gives in decades, and in years written as a word."""
    for m in _WORD_YEARS.finditer(text) if "ears" in text else ():
        years = _YEAR_WORDS[" ".join(m["count"].lower().split())]
        of = _LASTING.match(text, m.end())
        yield Decades(m.start(), m[0], years, years * 0.85 if m["below"] else years if m["above"] else years - 0.5,
                      text[m.end():of.end()].strip() if of else "")
    for m in _DECADES.finditer(text):
        word = (m["count"] or "").lower().split(" ")[0]
        years = 20 if m["many"] else 10 * (int(word) if word.isdigit() else _ONES.get(word, 1)) + (5 if m["half"] else 0)
        of = _LASTING.match(text, m.end())
        least = years * 0.85 if m["below"] else years if m["above"] else years - 0.5
        yield Decades(m.start(), m[0], years, least, text[m.end():of.end()].strip() if of else "")


class Given(NamedTuple):
    """What the sources give, in every form a figure may be checked against."""
    said: frozenset[str]
    multiples: tuple[float, ...]
    shares: tuple[float, ...]
    numbers: frozenset[float]
    sums: frozenset[int]
    roughly: tuple[float, ...] = ()


_WORD_MULTIPLE = re.compile(r"\b(?:(?P<two>doubl\w+|twice)|(?P<three>tripl\w+|thrice)|(?P<four>quadrupl\w+)|(?P<half>halv\w+|half))\b", re.I)
_N_TIMES = re.compile(r"(?<![\w.,])(\d{1,4}(?:\.\d+)?)[- ]times\b", re.I)
_SUM_SAID = re.compile(r"(?<![\w.,])(\d{1,2})[- ]figures?\b", re.I)
# What joins two numbers of a line that give one share or multiple between them: "8 of 12", "from 40 minutes to 10".
_JOINED = re.compile(r"(?:\bout\s+of\b|\bof\b|\bto\b|\binto\b|\binstead\s+of\b|\brather\s+than\b|\bagainst\b|\bversus\b|\bvs\b|/|→|->|=>)", re.I)


# Two numbers with only "to" between them are a range, "2 to 3 patients", unless the line says something went from the one to the other.
_RANGE = re.compile(r"\W*(?:[a-z%°$€£]+\W+)?(?:to|[-–])\W*", re.I)
_WENT = re.compile(r"\b(?:from|went|gr[eo]w\w*|r[io]s\w+|rais\w+|increas\w+|expand\w*|doubl\w+|scal\w+|climb\w*|up|cut|down)\b", re.I)


def _plain(text: str) -> str:
    return re.sub(r"[-\s]+", " ", text.replace("⁄", "/")).strip().lower()


def _undated(counted: list[Quantity], row: str, dates: re.Pattern[str] | None) -> list[Quantity]:
    """The numbers of a line that are no part of a date, in the order they stand."""
    spans = [m.span() for m in dates.finditer(row)] if dates and len(counted) > 1 else []
    left, at = [], 0
    for q in counted:
        while at < len(spans) and spans[at][1] <= q.start:
            at += 1
        if at == len(spans) or q.start < spans[at][0]:
            left.append(q)
    return left


def _part_of_whole(row: str, counted: list[Quantity], i: int, sizes: tuple[float, float]) -> bool:
    """Whether counted[i] and the number after it, `sizes`, are a part and a whole or a before and an after: joined by "of" or "to", say,
    and neither a range, "2 to 3 patients", nor two of a row of sizes, "8/16/32 GB"."""
    one, other = counted[i], counted[i + 1]
    if other.start - one.end > NEAR or not _JOINED.search(row, one.end, other.start):
        return False
    if row[one.end:other.start].strip() == "/":
        return not any(k >= 0 and k + 1 < len(counted) and row[counted[k].end:counted[k + 1].start].strip() == "/" for k in (i - 1, i + 1))
    ranged = sizes[0] < sizes[1] and _RANGE.fullmatch(row, one.end, other.start)
    return not ranged or bool(_WENT.search(row, max(0, one.start - NEAR), one.start))


@functools.lru_cache(maxsize=16)
def given(sources: str, dates: re.Pattern[str] | None = None) -> Given:
    """What these sources give. A line is read with its small numbers in words as digits too, so they're to be in it both ways
    (checks.figure_warnings). Two numbers a line joins give the share and the multiple between them as well: that's a sum to
    check, and no figure of its own. Those of the line's `dates` give none."""
    said: set[str] = set()
    multiples: set[float] = set()
    shares: set[float] = set()
    numbers: set[float] = set()
    sums: set[int] = set()
    roughly: set[float] = set()
    for row in sources.splitlines():
        found = quantities(row)
        roughly.update(1.0 if m["all"] else 0.75 for m in _ROUGHLY.finditer(row))
        for figure in _found(row):
            if figure.rough:
                continue
            said.add(_plain(figure.said))
            {MULTIPLE: multiples, SHARE: shares, NUMBER: numbers, SUM: sums}[figure.kind].add(figure.amount)  # type: ignore[attr-defined]
        shares.update(figure.amount for figure in _shares(row, sure=True))
        for m in _WORD_MULTIPLE.finditer(row):
            if m["half"]:
                shares.add(0.5)
            else:
                multiples.add(2 if m["two"] else 3 if m["three"] else 4)
        multiples.update(float(m[1]) for m in _N_TIMES.finditer(row))
        sums.update(int(m[1]) for m in _SUM_SAID.finditer(row))
        counted: list[Quantity] = []
        percents: list[Quantity] = []
        for q in found:
            if q.amount is None:
                continue
            amount = float(q.amount)
            if q.kind == "percent":
                percents.append(q)
                shares.add(amount / 100)
                multiples.add(amount / 100)
                numbers.add(amount)
            elif q.kind == MULTIPLE:
                multiples.add(amount)
            else:
                counted.append(q)
                numbers.add(amount)
                if 0 < amount < 1:
                    shares.add(amount)
                if q.money and amount >= 1:
                    sums.add(len(str(int(amount))))
        measured = units.read(row, counted) if len(counted) > 1 else {}
        for beside in (_undated(counted, row, dates), percents):
            for i, (one, other) in enumerate(itertools.pairwise(beside)):
                sizes = (float(one.amount or 0), float(other.amount or 0))
                if measured.get(one.start) and measured.get(other.start):
                    sizes = _size(sizes[0], measured[one.start]), _size(sizes[1], measured[other.start])
                low, high = sorted(sizes)
                if low > 0 and _part_of_whole(row, beside, i, sizes):
                    shares.update((low / high, 1 - low / high))
                    multiples.add(high / low)
    return Given(frozenset(said), tuple(sorted(multiples)), tuple(sorted(shares)), frozenset(numbers), frozenset(sums), tuple(sorted(roughly)))


def _size(amount: float, measured: units.Amount | None) -> float:
    return measured.number * measured.readings[0].size if measured and measured.readings else amount


def holds(sources: Given, figure: Figure) -> bool:
    """Whether the sources give the figure in some form: a share to the nearest percent either way, so 66% is two thirds."""
    if figure.rough:
        return about(sources, figure)
    if _plain(figure.said) in sources.said:
        return True
    if figure.kind == SHARE:
        return any(abs(share - figure.amount) < 0.01 for share in _as_said(sources, figure))
    if figure.kind == MULTIPLE:
        return any(abs(multiple - figure.amount) <= 0.02 * figure.amount for multiple in sources.multiples)
    return figure.amount in (sources.sums if figure.kind == SUM else sources.numbers)


def _as_said(sources: Given, figure: Figure) -> Iterable[float]:
    """The shares the sources give, and for a figure that something was cut to, what each of them leaves."""
    if figure.rough:
        return [*sources.shares, *sources.roughly]
    return [*sources.shares, *(1 - share for share in sources.shares)] if figure.left else sources.shares


def about(sources: Given, figure: Figure) -> bool:
    """Whether the sources give a share that makes a figure's own words true, as 55% does "more than half". It says nothing of what
    they give it for."""
    return figure.low < figure.high and any(figure.low - 0.005 <= share <= figure.high + 0.005 for share in _as_said(sources, figure))
