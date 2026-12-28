"""Figures a draft writes in ways the assay reads past, since a true line may say the same of something else: "three
quarters", "nine-tenths", "by a half", "x8" with nothing beside it that changed, and "€9.000" where a source has a 9 (#285).

The assay blocks a number no source gives, and these pass it without a word. This finds them, says what each one is, and
whether a source gives that amount in any form. It judges nothing: checks.figure_warnings warns of one that none does. What the
assay does read is left to it, "twentyfold", "by 2/3" and "$3.000.000" among them (assay 1.11), so a form it learns to read
stops being found here by itself. Of those it reads by what they say and not by their digits, this says where they stand
(`respelled`) and what the digits are (`in_digits`), for the checks that have to know.
"""
import functools
import re
from collections.abc import Iterable, Iterator
from typing import NamedTuple

from assay.numbers import Quantity, quantities

from . import units

MULTIPLE, SHARE, NUMBER, SUM = "multiple", "share", "number", "sum"


class Figure(NamedTuple):
    """One figure: where it stands in its line, as it's written, and what it is. A share is a part of one, and a sum
    is known only by how many figures long it is."""
    start: int
    end: int
    said: str
    kind: str
    amount: float

    def read(self) -> str:
        """What the figure is, as a warning says it."""
        if self.kind == SUM:
            return f"a sum {self.amount:.0f} figures long"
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
_LANES_AFTER = re.compile(r"\s*(?:lanes?|slots?|links?|cards?|risers?|interfaces?|connectors?|architectures?|processors?)\b", re.I)
# What makes an "x8" a count and no multiple, so an 8 of the sources is enough for it: the things after it, "x8 GPUs", or a
# name or a bracket before it, "Dean's List x4", "(x2)".
_COUNTS = re.compile(r"\s+(?!(?:times|less|more|fewer|as|across|versus|plus|this|its|is|was|has)\b)(?:[a-z][\w-]*\s+)?(?:[a-z]{2,}(?<!s)s|[A-Z]{2,}s?)\b")
_NAMED = re.compile(r"\S\s+[A-Z][\w'’-]*\s+$|[(]\s*$")
_TIMES = re.compile(r"(?<![\w.,-])(?P<times>\d{1,4}(?:\.\d+)?)(?:-times\b|\s+times\s+over\b)", re.I)

_WORDED = re.compile(rf"\b(?P<of>a|{'|'.join(_ONES)}|\d{{1,2}})[- ](?P<part>{'|'.join(_PARTS)})(?P<more>s?)\b(?![-'’])", re.I)
_SLASHED = re.compile(r"(?<![\w./⁄$€£-])(?<!\d )(?P<top>\d)(?P<bar>\s?[/⁄]\s?)(?P<bottom>\d{1,2})(?![\w/⁄-]|\.\d|[\"”″'])")
# What a part is cut into, or a length or a time that a fraction only measures: "a half hour", "3/8 inch", "3/4 of an inch", "one
# third party".
_MEASURED = re.compile(r"\s+(?:(?:of\s+)?(?:an?|one)\s+)?(?:(?:hours?|days?|minutes?|seconds?|weeks?|months?|years?|inch(?:es)?|miles?|feet|foot|ft|"
                       r"yards?|[munµ]?m|cm|km|mils?|(?:kilo|centi|milli|micro|nano)?met(?:er|re)s?|microns?|degrees?|pixels?|px|bits?|bytes?|"
                       r"cups?|points?|steps?|turns?|laps?|octaves?|stops?|notch(?:es)?|marathons?|scale|dozen|percent|percentage|million|billion|"
                       r"part(?:y|ies)|rounds?|graders?|grade|tons?|tonnes?|pounds?|lbs?|kgs?|mg|ounces?|oz|gallons?|quarts?|pints?|"
                       r"lit(?:er|re)s?|m?L|teaspoons?|tablespoons?|acres?|hectares?|pages?|credits?|bolts?|pipes?|plywood|hp|horsepower|watts?|k?W|"
                       r"volts?|m?V|amps?|m?A|[kMG]?Hz|dB|psi|bar|rpm|sigma|waves?|wavelengths?|FTEs?|tooth|teeth)\b|in\.)", re.I)
# What says a fraction is a share of something, before it or after it.
_OF_IT = re.compile(r"\s+(?:of\b(?!\s+(?:(?:steady|strong|straight|consecutive|solid|record|revenue|sales|profit)\s+)*(?:growth|profits?|results|losses|"
                    r"(?:19|20)\d\d|fiscal|last|this|next)\b)|(?:less|more|fewer|faster|slower|lower|higher|shorter|smaller|larger|cheaper|quicker|"
                    r"the|as)\b)", re.I)
_NEARLY = r"(?:about|around|roughly|nearly|almost|approximately|just|over|under|only|some)"
_BY_IT = re.compile(rf"\b(?:(?:by|than|least|most|{_NEARLY})\s+)(?:{_NEARLY}\s+)*$", re.I)
_WHILE = re.compile(rf"\b(?:for|in|within|over|last|past|next|first|final|after|every|each)\s+(?:the\s+)?(?:(?:last|past|next|first|final)\s+)?"
                    rf"(?:{_NEARLY}\s+)*$", re.I)
# What two numbers and a slash name rather than share: "phase 2/3", "layer 2/3 of the network".
_NAMES = re.compile(r"\b(?:phase|tier|level|type|class|stage|version|page|part|step|gen|generation|group|category|grade|season|section|"
                    r"question|module|lesson|chapter|unit|sprint|week|day|round|milestone|layer|wave|track|line|lane|zone|gate|port|"
                    r"year|shift|building|bay|cell|batch|lot|figure|table|item|site|channel|stream|Python|ROS|SIL|ASIL)s?\s+$", re.I)
# What says "by 3/4" is a day: something done or due then, or an amount already given for the change, "cut scrap 10% by 2/3".
_A_DAY = re.compile(r"\b(?:deliver|ship|finish|complet|start|submit|launch|clos|install|releas|deploy|approv|sign|relocat|mov|join|begin)"
                    r"(?:e|ed|es|s|ped|ping|ing)?\b|\b(?:began|begun|done|due|ready|live|available|online|running|out|over)\s+by\s"
                    r"|\d\S*(?:\s+[\w-]+){0,3}\s+by\s", re.I)
# A share with no word that makes it one, after what changed: "Cut call volume 2/3."
_CHANGED = re.compile(r"\b(?:cut|reduc|rais|improv|increas|decreas|boost|lower|gr[eo]w|shr[aiu]nk|slash|trim|lift|sped|speed|accelerat|drop|f[ae]ll|"
                      r"r[io]se|climb|jump|sav|shorten|shav|tighten|expand|optimi|minimi|down|up)\w*\s", re.I)
_ENDS = re.compile(r"\s*(?:$|[.,;:!?)])|\s+(?:in|on|with|without|within|over|across|while|and|but|after|from|during|by|via|using|when)\b", re.I)
_RATED = re.compile(r"\b(?:rat(?:ed|ings?)|scor\w+|averag\w+|stars?|reviews)\s|\b(?:on|from|since|until|before|after|to)\s+$", re.I)
NEAR = 40  # How far before and after a figure is read for what it says.

_MONEY = re.compile(r"(?P<sign>[$€£])\s?(?P<money>\d{1,3}(?:\.\d{3}){2,4}|\d{2,3}\.\d{3}|\d\.000)(?![\d,]|\.\d)")
_DOTTED = re.compile(r"(?<![\w.,$€£-])(?<![$€£] )(?P<dotted>\d{1,3}(?:\.\d{3}){2})(?![\w-]|[.,]\d)")
_UNDERSCORED = re.compile(r"(?<![\w.,])(?P<under>\d{1,3}(?:_\d{3})+)(?![\w.]\d|\w)")
_LONG = re.compile(r"(?<![\w.,-])(?P<long>[4-9]|1[0-2])(?:-figures?\b|\s+figure\b|\s+figures\b(?P<many>))", re.I)
_MONEY_BEFORE = re.compile(r"\b(?:sav\w+|earn\w*|worth|into|reach\w*|low|mid|high|rais\w+|made|making|paid|clos\w+|sold|won|spen[dt]\w*)\s+$", re.I)
_LISTED = re.compile(r"\s*(?:and|or|in|for|with|,)", re.I)
_EARNED = re.compile(r"\b(?:sav(?:ed|es?|ing)|earn\w*|worth|spen[dt]\w*|rais(?:ed|es|ing)|clos(?:ed|es|ing)|sold|won|paid)\s+$", re.I)
_FOR = re.compile(r"\s+for\s", re.I)  # "Saved 7 figures for the client".
# A letter O where a zero belongs. A small one only between digits, since "4o" names a model.
_LETTER_O = re.compile(r"(?<![\w.,-])(?<!GPT )(?=\d*[Oo])(?P<zeros>\d(?:\d|O|o(?=\d))*)(?P<scale>[KkMB])?(?!\w)")
_SCALES = {"": 1, "k": 1e3, "m": 1e6, "b": 1e9}


def _shares(text: str, sure: bool = False) -> Iterator[Figure]:
    """The fractions a line gives as a share. With `sure`, any it gives, however it's put, as a source's are read."""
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
        elif of == "a":
            share = before.lower().endswith("by ")  # "By a half". The assay reads "by a third".
        elif part == "quarter":
            share = bool(_OF_IT.match(after) or _BY_IT.search(before) and not _WHILE.search(before))  # Or a stretch of a year.
        else:
            share = "-" in m[0] or bool(_OF_IT.match(after) or _BY_IT.search(before))
        if share:
            yield Figure(m.start(), m.end(), m[0], SHARE, top / bottom)
    for m in _SLASHED.finditer(text):
        top, bottom = int(m["top"]), int(m["bottom"])
        if not 0 < top < bottom or not sure and bottom > 10:
            continue
        before, after = text[max(0, m.start() - NEAR):m.start()], text[m.end():m.end() + NEAR]
        if sure or _MEASURED.match(after) is None and not _NAMES.search(before) and (
                "⁄" in m["bar"] or _OF_IT.match(after) or not (before.lower().endswith("by ") and _A_DAY.search(before)) and (
                    _BY_IT.search(before) or _CHANGED.search(before) and _ENDS.match(after) and not _RATED.search(before))):
            yield Figure(m.start(), m.end(), m[0].replace("⁄", "/"), SHARE, top / bottom)


def _found(text: str) -> Iterator[Figure]:
    for m in _FOLD.finditer(text):
        amount = _TEENS[m["teens"].lower()] if m["teens"] else _TENS[m["tens"].lower()] + _ONES.get((m["ones"] or "").lower(), 0)
        yield Figure(m.start(), m.end(), m[0], MULTIPLE, amount)
    for m in _BY.finditer(text):
        if not _LANES.search(text, max(0, m.start() - NEAR), m.start()) and not _LANES_AFTER.match(text, m.end()):
            count = _COUNTS.match(text, m.end(), m.end() + NEAR) or _NAMED.search(text, max(0, m.start() - NEAR), m.start())
            yield Figure(m.start(), m.end(), m[0], NUMBER if count else MULTIPLE, float(m["by"]))
    for m in _TIMES.finditer(text):
        yield Figure(m.start(), m.end(), m[0], MULTIPLE, float(m["times"]))
    yield from _shares(text)
    for pattern, name in ((_MONEY, "money"), (_DOTTED, "dotted"), (_UNDERSCORED, "under")):
        for m in pattern.finditer(text):
            yield Figure(m.start(), m.end(), m[0], NUMBER, float(re.sub(r"[._]", "", m[name])))
    for m in _LONG.finditer(text):
        before = (text, max(0, m.start() - NEAR), m.start())
        if m["many"] is None or _MONEY_BEFORE.search(*before) and not _LISTED.match(text, m.end()) or _EARNED.search(*before) and _FOR.match(text, m.end()):
            yield Figure(m.start(), m.end(), m[0], SUM, float(m["long"]))
    for m in _LETTER_O.finditer(text):
        yield Figure(m.start(), m.end(), m[0], NUMBER, float(re.sub("[Oo]", "0", m["zeros"])) * _SCALES[(m["scale"] or "").lower()])


# What each figure has in it, so a line with none is passed by at once.
_ANY = re.compile(r"fold\b|[x×]\d|\btimes\b|-times|hal(?:f|ves)\b|(?:third|quarter|fourth|fifth|sixth|seventh|eighth|ninth|tenth)s?\b|"
                  r"\d\s?[/⁄]\s?\d|\d\.\d{3}|\d_\d|figure|\d[Oo]", re.I)


# A dot before three digits, which the assay reads both ways, as 9 and as 9,000, and passes when a source gives either.
_ONE_DOT = re.compile(r"\D*\d{1,3}\.\d{3}")
_RESPELLED = re.compile(r"\d[Oo]|\d_\d|\d\.\d{3}")  # What any number in_digits() changes has in it.
_ZEROS = re.compile(r"(?<=\d)[\dOo,]+")
_CODE = re.compile(r"^[A-Za-z]{3}(?=\d)")
_GROUPED = re.compile(r"\d{1,3}(?:_\d{3})+|\d{1,3}(?:\.\d{3}){2,}")


def respelled(text: str) -> list[Quantity]:
    """The figures of one line that are written so that their digits alone say something else, "4O", "$3.000.000", "9.000", "x8" or
    "2/3", and that the assay reads by what they say."""
    return [q for q in quantities(text) if q.also]


@functools.lru_cache(maxsize=256)
def in_digits(text: str) -> str:
    """A text with each number a letter O, dots or underscores write, "4O", "$3.000.000" or "7_000", in digits and commas, where the
    assay reads it so. Each takes the place of one character, so every place in the text still holds."""
    if not _RESPELLED.search(text):
        return text
    rows = text.split("\n")
    for i, row in enumerate(rows):
        if _RESPELLED.search(row):
            for q in respelled(row):
                said = _ZEROS.sub(lambda m: m[0].replace("O", "0").replace("o", "0"), q.text)
                rows[i] = rows[i][:q.start] + _GROUPED.sub(lambda m: re.sub(r"[._]", ",", m[0]), said) + rows[i][q.end:]
    return "\n".join(rows)


def two_ways(q: Quantity) -> bool:
    """Whether a number is one with a dot before three digits, "9.000", which is 9 to some and 9,000 to others."""
    return q.kind == "number" and _ONE_DOT.fullmatch(q.text) is not None


def plainly(q: Quantity) -> str:
    """A number that respelled() finds as it's written most often, in as many characters: "60" for "6O", "9,000" for "9.000" and
    "  $3M" for "USD3M"."""
    said = in_digits(q.text)
    return _CODE.sub("  $", said.replace(".", ",") if two_ways(q) else said)


def read_by_the_assay(text: str) -> list[tuple[int, int]]:
    """Where one line gives a figure that the assay reads by what it says and not by its digits, such as "8 times over", so no
    digit in it is a number of its own."""
    return [(q.start, q.end) for q in respelled(text) if not two_ways(q)]


def apart(found: list[Figure], held: Iterable[tuple[int, int]]) -> list[Figure]:
    """The figures that share no character with any of these stretches of their line."""
    taken = {at for start, end in held for at in range(start, end)}
    return [figure for figure in found if taken.isdisjoint(range(figure.start, figure.end))]


def unread(text: str) -> list[Figure]:
    """The figures of one line that the assay doesn't read, in the order they stand."""
    if not _ANY.search(text):
        return []
    found = sorted(set(_found(text)))
    return apart(found, [*read_by_the_assay(text), *((q.start, q.end) for q in quantities(text) if q.kind == MULTIPLE)]) if found else []


def blanked(text: str, spans: Iterable[tuple[int, int]]) -> str:
    """One line with a space for each character of these stretches of it."""
    letters = list(text)
    for start, end in spans:
        letters[start:end] = " " * (end - start)
    return "".join(letters)


def without(text: str) -> str:
    """One line with each figure blanked that the assay reads by what it says."""
    return blanked(text, read_by_the_assay(text))


class Given(NamedTuple):
    """What the sources give, in every form a figure may be checked against."""
    said: frozenset[str]
    multiples: tuple[float, ...]
    shares: tuple[float, ...]
    numbers: frozenset[float]
    sums: frozenset[int]


_WORD_MULTIPLE = re.compile(r"\b(?:(?P<two>doubl\w+|twice)|(?P<three>tripl\w+|thrice)|(?P<four>quadrupl\w+)|(?P<half>halv\w+|half))\b", re.I)
_N_TIMES = re.compile(r"(?<![\w.,])(\d{1,4}(?:\.\d+)?)[- ]times\b", re.I)
_SUM_SAID = re.compile(r"(?<![\w.,])(\d{1,2})[- ]figures?\b", re.I)
# What joins two numbers of a line that give one share or multiple between them: "8 of 12", "from 40 minutes to 10".
_JOINED = re.compile(r"(?:\bout\s+of\b|\bof\b|\bto\b|\binto\b|\binstead\s+of\b|\brather\s+than\b|\bagainst\b|\bversus\b|\bvs\b|/|→|->|=>)", re.I)


def _plain(text: str) -> str:
    return re.sub(r"[-\s]+", " ", text.replace("⁄", "/")).strip().lower()


@functools.lru_cache(maxsize=16)
def given(sources: str) -> Given:
    """What these sources give. A line is read with its small numbers in words as digits too, so they're to be in it both ways
    (checks.figure_warnings). Two numbers a line joins give the share and the multiple between them as well: that's a sum to
    check, and no figure of its own."""
    said: set[str] = set()
    multiples: set[float] = set()
    shares: set[float] = set()
    numbers: set[float] = set()
    sums: set[int] = set()
    for row in sources.splitlines():
        found = quantities(row)
        for figure in _found(row):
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
        counted = []
        for q in found:
            if q.amount is None:
                continue
            amount = float(q.amount)
            if q.kind == "percent":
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
        for one, other in zip(counted, counted[1:], strict=False):
            if other.start - one.end > NEAR or not _JOINED.search(row, one.end, other.start):
                continue
            sizes = [_size(float(q.amount or 0), measured.get(q.start)) for q in (one, other)]
            low, high = sorted(sizes if measured.get(one.start) and measured.get(other.start) else [float(one.amount or 0), float(other.amount or 0)])
            if low > 0:
                shares.update((low / high, 1 - low / high))
                multiples.add(high / low)
    return Given(frozenset(said), tuple(sorted(multiples)), tuple(sorted(shares)), frozenset(numbers), frozenset(sums))


def _size(amount: float, measured: units.Amount | None) -> float:
    return measured.number * measured.readings[0].size if measured and measured.readings else amount


def holds(sources: Given, figure: Figure) -> bool:
    """Whether the sources give the figure in some form: a share to the nearest percent either way, so 66% is two thirds."""
    if _plain(figure.said) in sources.said:
        return True
    if figure.kind == SHARE:
        return any(abs(share - figure.amount) < 0.01 for share in sources.shares)
    if figure.kind == MULTIPLE:
        return any(abs(multiple - figure.amount) <= 0.02 * figure.amount for multiple in sources.multiples)
    return figure.amount in (sources.sums if figure.kind == SUM else sources.numbers)
