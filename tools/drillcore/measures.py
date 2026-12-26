"""What a figure measures: the label it stands beside and the period it covers.

The commonest error in a set of notes isn't a wrong number but the right number for the wrong thing: the third quarter
against nine months, a fiscal year against a calendar one, restated against as first reported, gross against net. This
reads the words that say what a figure measures, around it in a note and around the same number in a source, so the
two can be compared.

- A period is read from words such as "Q3 2025", "3Q25", "nine months ended September 30, 2025", "FY2025", "H1 2025",
  "fiscal 2025", "calendar 2025" or a bare year, and as economic data names one, "October 2025", "Oct-25", "2025Q3" or
  "2025M10". It has a length in months where the words give one, which quarter, half or month where they say, whether
  a year is fiscal or calendar where they say, and a year. A date, such as "September 30, 2025", isn't a month. A year
  to a month, "the year to October 2025" or "the 12 months to September 2025", as statistics offices state an annual
  rate, says the month it ends in. For a rate alone it isn't told apart from that month, or a quarter or half ending in
  it, by its length: the annual rate at a month is the change over the year to it. An amount over the year isn't the
  month's, and a fiscal or financial year to a month is a reporting period whatever its figure. A split year, "2024/25",
  is named by either of its years, and a span of years, "the three years to March 2025", is as many years long.
- A label is the words that name the line: a table row's first cell, or in prose the clause the figure stands in. A
  qualifier tells apart two lines that share a noun: gross, operating or net; basic or diluted; restated or as reported;
  adjusted or not; before or after tax; and in economic data, real or nominal; core or headline; seasonally adjusted
  or not; a change on the year, the quarter or the month; a forecast or an outturn. A source that calls a figure a
  forecast, where the note states it without saying so, names another line too.

In a source, a figure in a table is read with its row's label and its column's heading; elsewhere, with the clause
around it. A comparative in brackets, "£551.1m (2024: £572.5m)", is a clause of its own, so the prior year is the
bracketed figure's and not the one before it. Nothing is guessed: what can't be read comes back empty, and an empty
reading never disagrees with anything.

This module reads text only. It needs nothing installed and imports nothing else from Drillcore.
"""
import functools
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace

YEAR = r"(?P<year>(?:19|20)\d{2})(?![\d,.]\d)"
# A year written after a quarter, a half or a length of months: "Q3 2025", "Q3 FY2025", "Q3 of fiscal 2025", "3Q25".
YEAR_AFTER = (r"(?:\s*(?:of\s+)?(?:(?P<fy>fiscal|FY)\s*(?:year\s*)?)?(?P<year>(?:19|20)\d{2})(?![\d,.]\d)"
              r"|['’]?(?P<yy>\d{2})(?![\d.,%]))?")
WORD_NUMBER = {"three": 3, "six": 6, "nine": 9, "twelve": 12, "first": 1, "second": 2, "third": 3, "fourth": 4}
MONTH_NAMES = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
               "November", "December")
MONTH_NUMBER = {name[:3].lower(): number for number, name in enumerate(MONTH_NAMES, 1)}
# A month and its year, as economic data names a period: "October 2026", "Oct. 2026", "Oct-26", "Oct '26". The name
# starts with a capital, so "may" is a verb. A month with a day before it ("28 October 2026") or after it ("October 28,
# 2026") is a date, not a month, and a month after "ended" or "to" closes a longer period, so neither is read as one.
MONTH = re.compile(
    r"(?<!\d )(?<!\d\w\w )(?<!ended )(?<!ending )(?<!\bto )(?<!through )"
    r"\b(?=(?-i:[A-Z]))(?P<month>Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?"
    r"|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?"
    r"(?:\s+|\s*[-'’]\s*)(?:(?P<year>(?:19|20)\d{2})(?![\d,.]\d)|(?<=[-'’])(?P<yy>\d{2})(?![\d.,%]))", re.I)
# A year to a month with no day, "the year to October 2025", "the 12 months ending in September", "the twelve months to
# the September 2025 quarter": an annual rate, as statistics offices state one. A year ended on a date, "the year ended
# 31 March 2025", is a reporting period, and is read with the other years below.
YEAR_TO_MONTH = re.compile(
    r"\b(?:(?:12|twelve)[\s-]+months?|(?:(?P<fy>fiscal|financial)\s+)?years?)\s+(?:to|ended|ending|through)\s+(?:in\s+)?"
    r"(?:the\s+)?(?:end\s+of\s+)?(?=(?-i:[A-Z]))(?P<month>Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?"
    r"|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\b\.?(?!\s*\d{1,2}(?:st|nd|rd|th)?\b)"
    r"(?:\s+(?P<year>(?:19|20)\d{2})(?![\d,.]\d))?", re.I)
# A year written across two that follow each other, "2024/25", "2024-25" or "FY2024/25", as a UK March year-end names
# its year: a year a note may name by either. Only a second part of two figures makes one: "2019-2020" or "2024/2025"
# may be a range as well, and a range of years, "2021-2025" or "2024-26", is no one year, so each is read as nothing. A
# year and two figures that can't be a range's end, "2025-10", are a date or a citation, and are read as before.
SPLIT_YEAR_PERIOD = re.compile(r"(?<![\d.,$£€¥#/-])(?:(?P<fy>FY)\s*)?(?P<first>(?:19|20)\d{2})\s*[/–-]\s*"
                               r"(?P<second>(?:19|20)\d{2}|\d{2})(?![\d%]|[/–-]\d)", re.I)
YEARS_WORD = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
# A span of years to an end, "the three years to March 2025", "the five years through 2025": as many years long, never a
# year to a month. "The three years ended December 31, 2025" is read as each a year, as a filing heads three years side
# by side; in prose it may be a span, but that reading would warn of each year's figure in such a table.
YEARS_TO = re.compile(r"(?<![\d.,$£€¥])\b(?P<n>two|three|four|five|six|seven|eight|nine|ten|\d{1,2}(?:\.\d)?)[\s-]+years?\s+"
                      r"(?P<to>to|ended|ending|through)\b(?!\s+date)(?:[^.;|\n]{0,30}?(?:(?P<fy>\bFY|\bfiscal|\bfinancial)\s*"
                      r"(?:year\s+)?)?(?<!\d)(?P<year>(?:19|20)\d{2})(?![\d,.]\d))?", re.I)
# What the words for a period look like, most particular first. Each match is taken out of the text before the next
# pattern reads it, so "Q3 2025" is one period, not a quarter and a year.
PERIODS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("split", SPLIT_YEAR_PERIOD),
    # The year first, as statistics offices write a quarter or a month: "2026Q3", "2026:Q3", "2026 Q3", "2026M10".
    ("quarter", re.compile(r"(?<![\d.,$£€¥#/])(?:(?P<fy>FY)\s*)?(?P<year>(?:19|20)\d{2})\s?[:-]?\s?Q(?P<n>[1-4])\b", re.I)),
    ("month", re.compile(r"(?<![\d.,$£€¥#/])(?P<year>(?:19|20)\d{2})-?M(?P<number>0?[1-9]|1[0-2])\b", re.I)),
    ("quarter", re.compile(rf"\b(?:Q(?P<n>[1-4])|(?P<m>[1-4])Q)(?=[\s'’]|\d{{2}}|\b){YEAR_AFTER}", re.I)),
    ("quarter", re.compile(rf"\b(?P<word>first|second|third|fourth)\s+(?:fiscal\s+)?quarter\b{YEAR_AFTER}", re.I)),
    ("half", re.compile(rf"\b(?:H(?P<n>[12])|(?P<m>[12])H)(?=[\s'’]|\d{{2}}|\b){YEAR_AFTER}", re.I)),
    ("half", re.compile(rf"\b(?P<word>first|second)\s+half\b{YEAR_AFTER}", re.I)),
    ("years", YEARS_TO),
    ("year to", YEAR_TO_MONTH),
    ("months", re.compile(r"(?<![\d.,$£€¥])\b(?P<n>3|6|9|12|three|six|nine|twelve)(?:\s*M(?=\b|\d)|[\s-]+months?\b)"
                          r"(?:[^.;|\n]{0,30}?\b(?P<year>(?:19|20)\d{2})(?![\d,.]\d)|['’]?(?P<yy>\d{2})(?![\d.,%]))?", re.I)),
    ("year", re.compile(r"\b(?P<fy>fiscal|financial)?\s*years?\s+(?:ended|ending|to(?!\s+date))\b"
                        r"(?:[^.;|\n]{0,30}?\b(?P<year>(?:19|20)\d{2})(?![\d,.]\d))?", re.I)),
    ("year", re.compile(r"\b(?:full[\s-]year|annual)\b(?:\s+(?P<year>(?:19|20)\d{2})(?![\d,.]\d))?", re.I)),
    ("month", MONTH),
    ("fiscal", re.compile(r"\bFY\s*['’]?(?:(?P<year>(?:19|20)\d{2})|(?P<yy>\d{2}))(?![\d.,%])", re.I)),
    ("fiscal", re.compile(rf"\b(?:fiscal|financial)\s+(?:year\s+)?{YEAR}", re.I)),
    ("calendar", re.compile(r"\bCY\s*['’]?(?:(?P<year>(?:19|20)\d{2})|(?P<yy>\d{2}))(?![\d.,%])", re.I)),
    ("calendar", re.compile(rf"\bcalendar\s+(?:year\s+)?{YEAR}", re.I)),
    ("year", re.compile(rf"(?<![\d.,$£€¥#/-]){YEAR}(?![%\d])")),
)


@dataclass(frozen=True)
class Period:
    """What a figure covers. Each part is None or "" when the words don't say."""
    months: int | None = None
    part: str = ""        # Q1 to Q4, H1 or H2, or a month as M1 to M12
    basis: str = ""       # fiscal or calendar
    year: int | None = None
    ends: int | None = None  # for a year to a month, "the year to October 2025", the month it ends in, 1 to 12
    split: int | None = None  # for a split year, "2024/25", the later year; `year` is then None

    def shown(self) -> str:
        """The period as a person writes it: "Q3 2025", "9M 2025", "FY2025", "Oct 2025", "year to Oct 2025", "2025",
        "2024/25"."""
        if self.split:
            return f"{'FY' if self.basis == 'fiscal' else ''}{self.split - 1}/{self.split % 100:02d}"
        if self.ends:
            head = f"year to {MONTH_NAMES[self.ends - 1][:3]}"
        elif self.part.startswith("M"):
            head = MONTH_NAMES[int(self.part[1:]) - 1][:3]
        elif self.part:
            head = self.part
        elif self.basis == "fiscal":
            head = "FY"
        elif self.basis == "calendar":
            head = "CY"
        elif self.months and self.months != 12:
            head = f"{self.months}M"
        elif self.months == 12:
            head = "full year"
        else:
            head = ""
        year = str(self.year) if self.year else ""
        if head in ("FY", "CY"):
            return f"{head}{year}" if year else head
        return " ".join(part for part in (head, year) if part) or "a period"

    def filled_from(self, other: "Period") -> "Period":
        """This period with what it doesn't say taken from another that doesn't contradict it."""
        if differ(self, other):
            return self
        return Period(self.months or other.months, self.part or other.part, self.basis or other.basis, self.year or other.year,
                      self.ends or other.ends, None if (self.year or other.year) else self.split or other.split)


def end_month(period: Period) -> int | None:
    """The month a period ends in, where its words say: a year to a month's, or a month's, quarter's or half's last."""
    if period.ends:
        return period.ends
    if period.part:
        return int(period.part[1:]) * {"M": 1, "Q": 3, "H": 6}[period.part[0]]
    return None


def _rate_to(year_to: Period, other: Period) -> bool:
    """Whether a year to a month and a shorter period ending in that month may give one rate: the annual rate at a
    month, a quarter or a half is the change over the year to its end. Not a fiscal or financial year, a reporting
    period whatever its figure."""
    return bool(year_to.ends) and year_to.months == 12 and year_to.basis != "fiscal" and end_month(other) == year_to.ends


def _years(period: Period) -> set[int]:
    """The years a period may be named by: its year, or either of a split year's."""
    if period.year:
        return {period.year}
    return {period.split - 1, period.split} if period.split else set()


def differ(a: Period, b: Period, rate: bool = False) -> str:
    """How two periods differ, as a few words, or "" when nothing either says contradicts the other. `rate` says the
    figure is a rate, so a year to a month may give the same figure as that month, or a quarter or half ending in it
    (`_rate_to`)."""
    if a.split and b.split and a.split != b.split:
        return "year"
    if _years(a) and _years(b) and not _years(a) & _years(b):
        return "year"
    if a.months and b.months and a.months != b.months and not (rate and (_rate_to(a, b) or _rate_to(b, a))):
        return "length"
    if a.ends and b.ends and a.ends != b.ends:
        return "month it ends in"
    if a.part and b.part and a.part != b.part:
        return "part of the year"
    if a.basis and b.basis and a.basis != b.basis:
        return "fiscal against calendar year"
    return ""


def _year(match: re.Match[str]) -> int | None:
    found = match.groupdict()
    if found.get("year"):
        return int(found["year"])
    if found.get("yy"):
        return 2000 + int(found["yy"])
    return None


def _period(kind: str, match: re.Match[str]) -> Period | None:
    """The period a pattern's match names, or None when the match isn't one after all and its words are left to the
    patterns after it."""
    found = match.groupdict()
    fiscal = "fiscal" if found.get("fy") else ""
    if kind == "split":
        first, second = int(found["first"]), int(found["second"])
        if second >= 1900:
            return Period() if second > first else None
        later = first - first % 100 + second + (100 if second <= first % 100 else 0)
        if later == first + 1:
            return Period(None, "", fiscal, None, split=later)
        # A range's end is a few years on; "2025-10" is no range to 2110, but a month or a citation.
        return Period() if later <= first + 10 else None
    if kind == "years":
        if found["to"].lower().startswith("end"):
            return Period(12, "", fiscal, _year(match))
        written = found["n"].lower()
        return Period(round(12 * float(YEARS_WORD.get(written, written))), "", fiscal, _year(match))
    if kind in ("quarter", "half"):
        number = found.get("n") or found.get("m") or str(WORD_NUMBER[found["word"].lower()])
        months = 3 if kind == "quarter" else 6
        return Period(months, f"{'Q' if kind == 'quarter' else 'H'}{number}", fiscal, _year(match))
    if kind == "month":
        number = int(found["number"]) if found.get("number") else MONTH_NUMBER[found["month"][:3].lower()]
        return Period(1, f"M{number}", "", _year(match))
    if kind == "year to":
        return Period(12, "", fiscal, _year(match), MONTH_NUMBER[found["month"][:3].lower()])
    if kind == "months":
        written = found["n"].lower()
        return Period(int(WORD_NUMBER.get(written, written)), "", "", _year(match))
    if kind == "fiscal":
        return Period(12, "", "fiscal", _year(match))
    if kind == "calendar":
        return Period(12, "", "calendar", _year(match))
    # "year": a year ended, a full year, or a bare year, which says nothing of its length.
    whole = match.group(0).lower()
    length = 12 if ("year" in whole or "annual" in whole) else None
    return Period(length, "", fiscal, _year(match))


@functools.lru_cache(maxsize=1 << 16)
def period_spans(text: str) -> tuple[tuple[int, int, Period], ...]:
    """Every period the words of a text name, with where each is, in order. A table's heading row is read for every
    cell under it, so what's read is kept."""
    found: list[tuple[int, int, Period]] = []
    rest = text
    for kind, pattern in PERIODS:
        taken: list[tuple[int, int]] = []
        for match in pattern.finditer(rest):
            period = _period(kind, match)
            if period is None:
                continue
            if period != Period():
                found.append((match.start(), match.end(), period))
            taken.append(match.span())
        for low, high in taken:
            rest = rest[:low] + " " * (high - low) + rest[high:]
    return tuple(sorted(found, key=lambda item: item[0]))


def periods(text: str) -> list[Period]:
    """The distinct periods a text names, in the order it names them."""
    return list(_distinct_periods(text))


@functools.lru_cache(maxsize=1 << 16)
def _distinct_periods(text: str) -> tuple[Period, ...]:
    return tuple(dict.fromkeys(period for _, _, period in period_spans(text)))


def one(found: Iterable[Period]) -> Period | None:
    """The period a list agrees on, when it names one and only one; None otherwise."""
    distinct = list(dict.fromkeys(found))
    return distinct[0] if len(distinct) == 1 else None


# ---------------------------------------------------------------- labels

# Phrases read as one word before a label is split, so "order book" and "backlog" are the same line.
PHRASES = (
    (r"\bearnings per (?:common )?share\b|\beps\b", " eps "),
    (r"\bresearch (?:and|&) development\b|\br\s?&\s?d\b", " research "),
    (r"\border ?book\b|\bbacklog\b", " orderbook "),
    (r"\b(?:as )?(?:previously|originally|first) reported\b|\bas reported\b", " asreported "),
    (r"\bas restated\b", " restated "),
    (r"\b(?:before|pre)[\s-]?(?:income )?tax(?:es|ation)?\b", " pretax "),
    (r"\b(?:after|net of)[\s-]?(?:income )?tax(?:es|ation)?\b", " aftertax "),
    (r"\bnon[\s-]current\b", " noncurrent "),
    (r"\bnon[\s-](?:gaap|ifrs)\b", " adjusted "),
    (r"\bper share\b", " pershare "),
    # Economic data: whether a series is seasonally adjusted, and what a change is measured against.
    (r"\b(?:not|non)[\s-]seasonally[\s-]adjusted\b|\bseasonally[\s-]unadjusted\b|\bnsa\b", " notseasadj "),
    (r"\bseasonally[\s-]adjusted\b|\bsaar\b", " seasadj "),
    (r"\byear[\s-](?:on|over)[\s-]year\b|\by/y\b|\byoy\b|\by-o-y\b|\bfrom a year (?:earlier|ago|before)\b", " yoy "),
    (r"\bquarter[\s-](?:on|over)[\s-]quarter\b|\bq/q\b|\bqoq\b|\bq-o-q\b|\bfrom the (?:previous|prior) quarter\b", " qoq "),
    (r"\bmonth[\s-](?:on|over)[\s-]month\b|\bm/m\b|\bmom\b|\bm-o-m\b|\bfrom the (?:previous|prior) month\b", " mom "),
    (r"\breal[\s-]estate\b", " realestate "),
)
SAME_WORD = {"sale": "revenue", "turnover": "revenue", "revenu": "revenue", "income": "profit", "earning": "profit",
             "employee": "staff", "headcount": "staff", "people": "staff", "workforce": "staff", "personnel": "staff",
             "underlying": "adjusted", "statutory": "unadjusted", "gaap": "unadjusted", "ifrs": "unadjusted",
             "projection": "forecast", "projected": "forecast", "forecasted": "forecast", "outturn": "actual"}
# What a change is measured against: the year, the quarter or the month before.
CHANGES = frozenset({"yoy", "qoq", "mom"})
# Each group holds qualifiers that tell apart lines sharing a noun. A label with one, beside a label with another of the
# same group and not its own, names a different line.
QUALIFIERS = (
    frozenset({"gross", "operating", "net"}),
    frozenset({"basic", "diluted"}),
    frozenset({"restated", "asreported"}),
    frozenset({"adjusted", "unadjusted"}),
    frozenset({"pretax", "aftertax"}),
    frozenset({"current", "noncurrent"}),
    frozenset({"real", "nominal"}),
    frozenset({"core", "headline"}),
    frozenset({"seasadj", "notseasadj"}),
    CHANGES,
    frozenset({"forecast", "actual"}),
)
# A note can say a figure is a forecast in more ways than a source is taken to: "the IMF expects", "sees growth at".
# A source is held to the plain words alone, since "higher than expected" beside a result doesn't make it a forecast,
# and "project" only as a verb, since a capital project is no forecast either.
SOURCE_FORECAST = re.compile(r"\b(?:forecast(?:s|ed|ing)?|projections?|projected)\b"
                             r"|\b(?:we|it|they|staff) projects?\b|\bprojects?\s+(?:that|growth|inflation)\b", re.I)
NOTE_FORECAST = re.compile(r"\b(?:forecast|project|expect|anticipat|predict|outlook|guid|estimat|sees?\b|seen\b|will\b"
                           r"|(?:is|are|was|were) (?:set|due|likely) to\b)", re.I)
# Words that say nothing about which line a figure is on.
_GENERIC_WORDS = """
a about above after against also an and approximately are as at be been below by came compared down during end ended
ending fell for from grew had has have in increased decreased is it its item line measure metric million billion
thousand mn bn m k of on or over rose same stood the their this to total totalled totaled under up us usd was were
which with year years quarter quarters month months half fiscal calendar full annual period q h fy cy reached around
roughly some nearly almost per cent percent pct eur gbp jpy rmb cny chf hkd
"""
# A month's name says when, not which line: "October 2025: 3.4" names no line that "CPI" doesn't (#79).
GENERIC = frozenset(_GENERIC_WORDS.split()) | {name.lower() for name in MONTH_NAMES} | set(MONTH_NUMBER) | {"sept"}
WORD = re.compile(r"[a-z][a-z&]*")


@functools.lru_cache(maxsize=1 << 16)
def label_words(text: str) -> frozenset[str]:
    """The words of a label that say which line it is: lower case, a trailing s dropped, phrases and words that mean
    the same read as one, and words that name a period, a unit or nothing in particular left out."""
    lowered = " " + text.lower() + " "
    for pattern, word in PHRASES:
        lowered = re.sub(pattern, word, lowered)
    words: set[str] = set()
    for word in WORD.findall(lowered):
        if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        word = SAME_WORD.get(word, word)
        if word not in GENERIC and len(word) > 1:
            words.add(word)
    return frozenset(words)


def qualifier_clash(note: frozenset[str], source: frozenset[str]) -> str:
    """How two labels name different lines by their qualifiers, as "net where the note says gross", or ""."""
    for group in QUALIFIERS:
        said, there = note & group, source & group
        if said and there and not said & there:
            return f"{'/'.join(sorted(there))} where the note says {'/'.join(sorted(said))}"
    return ""


# ---------------------------------------------------------------- units

# A currency, as a sign or a code.
MONEY = r"(?:US\$|HK\$|[$€£¥]|(?<![A-Za-z])(?:USD|EUR|GBP|JPY|RMB|CNY|CHF|HKD|ILS|NIS))"
UNIT_STATED = re.compile(rf"{MONEY}\s?(?:(?P<word>(?i:thousand|million|billion))s?|(?P<letter>[KkMmBb]|MM|bn|mn))(?![A-Za-z])"
                         r"|\b(?i:in) (?P<plain>(?i:thousand|million|billion))s\b")
UNIT_WORD = {"k": "thousand", "m": "million", "mm": "million", "mn": "million", "b": "billion", "bn": "billion"}


@functools.lru_cache(maxsize=1 << 16)
def unit_stated(text: str) -> str:
    """The unit a table's heading or lead-in states for its figures, as thousand, million or billion, or "" for none."""
    stated = UNIT_STATED.search(text)
    if not stated:
        return ""
    word = stated.group("word") or stated.group("plain")
    return word.lower() if word else UNIT_WORD[stated.group("letter").lower()]


# A table's heading cell that names a year and nothing else: "2025", "FY2025", "fiscal 2025", "December 31, 2025",
# "2024 (restated)". "Change from 2024", "January 3, 2026" or "2024/25" isn't one.
YEAR_CELL = re.compile(r"\s*(?:(?P<fy>FY|fiscal(?:\s+year)?)\s*)?(?:(?:Dec(?:ember)?\.?\s+31,?|31\s+Dec(?:ember)?\.?,?)\s*)?"
                       r"(?P<year>(?:19|20)\d{2})(?:\s*\((?:restated|audited|unaudited)\)|\s+(?:restated|as reported))?\s*", re.I)
# Words in a table's heading or lead-in that say its columns aren't each a whole year as the calendar names it: a part
# of a year, or a year ending in another month than December.
NOT_WHOLE_YEARS = re.compile(r"\b(?:months?|weeks?|quarters?|half|halves|period|ytd|year[\s-]to[\s-]date|Jan(?:uary)?"
                             r"|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sep(?:t(?:ember)?)?"
                             r"|Oct(?:ober)?|Nov(?:ember)?)\b", re.I)


def year_cell(cell: str) -> Period | None:
    """The year a table's heading cell names, when it names one and nothing else (`YEAR_CELL`); None otherwise."""
    found = YEAR_CELL.fullmatch(cell)
    if not found:
        return None
    return Period(None, "", "fiscal" if found.group("fy") else "", int(found.group("year")))


def _heading_cell(cell: str) -> bool:
    """Whether a table's cell reads as a heading's: no digit in it but those of the periods it names."""
    rest = cell
    for low, high, _ in period_spans(cell):
        rest = rest[:low] + " " * (high - low) + rest[high:]
    return not re.search(r"\d", rest)


def _heading_row(text: str, start: int) -> tuple[list[str], list[str], int, str, bool] | None:
    """For a figure in a source's table, (the heading row's cells, the figure's row's cells, the figure's column, the
    line leading into the table, whether another heading row stands above it). The heading is the nearest row above
    with no figure in it but the periods it names, every row between having as many cells; the lead-in is the line
    above the heading, when that line isn't a table's. None outside a table, or when no such heading can be found."""
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", start)
    line_end = len(text) if line_end < 0 else line_end
    row = text[line_start:line_end]
    if "|" not in row:
        return None
    cells = row.split("|")
    column = row.count("|", 0, start - line_start)
    lines = text[max(0, line_start - 4000):line_start].split("\n")[:-1]
    for at in range(len(lines) - 1, -1, -1):
        above = lines[at]
        if "|" not in above:
            return None
        heads = above.split("|")
        if len(heads) != len(cells):
            return None
        if all(_heading_cell(cell) for cell in heads):
            stacked = at > 0 and "|" in lines[at - 1]
            return heads, cells, column, "" if stacked or at == 0 else lines[at - 1], stacked
    return None


def table_year(text: str, start: int) -> Period | None:
    """The one whole year a source's table gives the figure at `start`, read only where it can't be read two ways: its
    column's heading names a year and nothing else (`year_cell`), the heading is the table's first row (no heading
    above it, such as "Three months ended"), the row's own label names no date or number, and neither the heading nor
    the line leading into the table speaks of months, weeks, quarters, halves or a year ending in another month than
    December. None otherwise."""
    found = _heading_row(text, start)
    if found is None:
        return None
    heads, cells, column, lead, stacked = found
    if stacked:
        return None
    label = next((cell for cell in cells[:column] if cell.strip()), "")
    if not label or re.search(r"\d", label) or NOT_WHOLE_YEARS.search(label) or NOT_WHOLE_YEARS.search(" ".join([*heads, lead])):
        return None
    return year_cell(heads[column]) if column < len(heads) else None


def source_unit(text: str, start: int) -> tuple[str, str]:
    """The unit a source's table states for a bare figure in it at `start`, and the words that state it: read from the
    table's heading row, its first cell or the figure's column, or from the line leading into the table, as "(in
    thousands, except per share amounts)" leads into a filing's statement. ("", "") outside a table, or for a table that
    states none or whose heading can't be found."""
    found = _heading_row(text, start)
    if found is None:
        return "", ""
    heads, _, column, lead, _ = found
    first = next((cell for cell in heads if cell.strip()), "")
    for words in (first, heads[column] if column < len(heads) else "", lead):
        unit = unit_stated(words)
        if unit:
            return unit, words.strip()
    return "", ""


# ---------------------------------------------------------------- a figure's surroundings

@dataclass(frozen=True)
class Context:
    """What the words around a figure say it measures. `label` is "" and `periods` empty when they can't be read.
    `row` says the label is a table row's own, a clear name for the line rather than the words of a sentence. In a
    note, `titled` says its period is the one the note's title names, not its own words'; in a source, `comparative`
    says it stands in a comparative in brackets, "(2024: £572.5m)", and `before` names the year of such a comparative
    directly after it, which it isn't (`before_comparative`). `rate` says the figure is a rate: a per cent, a percentage
    point or a basis point, or a figure its words or a heading over it say is one."""
    label: str = ""
    periods: tuple[Period, ...] = ()
    row: bool = False
    titled: bool = False
    comparative: bool = False
    rate: bool = False
    before: Period | None = None


# Where a clause ends, so the period a figure is read with is the one in its own clause: at a semicolon, at a comma
# not inside a date or a number, and before a word that brings in a second figure to compare.
CLAUSE_END = re.compile(r";|,(?!\s?\d)|\s(?=(?:against|compared (?:with|to)|versus|vs\.?|from|up from|down from)\s)|"
                        r"(?<=[.!?])\s+(?=[A-Z])|\n")
# A comparative in brackets, as UK and European reports give the prior year beside this year's figure: "£551.1m (2024:
# £572.5m)", "1,757 staff (FY24: 1,820)". It's read only when what comes before its colon names a period and what
# comes after holds a figure.
COMPARATIVE = re.compile(r"\((?P<head>[^():;\n]{1,30}?)\s*:\s*(?P<body>[^()\n]{1,60})\)")


def comparatives(text: str) -> list[tuple[int, int]]:
    """Where each comparative in brackets stands in a text, its brackets included."""
    return [(found.start(), found.end()) for found in COMPARATIVE.finditer(text)
            if periods(found.group("head")) and re.search(r"\d", found.group("body"))]


# A comparative in brackets for a bare year, directly after a figure and its unit: "£58.4m (2024: £51.7m)".
BEFORE_COMPARATIVE = re.compile(r"\s?(?:%|pp|bps?|bn|mn|[kmbpc]|cents?|pence|thousands?|millions?|billions?)?\s*"
                                r"\(\s*(?P<year>(?:19|20)\d{2})\s*:\s*(?P<body>[^()\n]{1,60})\)", re.I)
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def before_comparative(text: str, start: int, end: int) -> Period | None:
    """The year of a comparative in brackets directly after a figure, "£58.4m (2024: £51.7m)", which the figure, whatever
    its own period, isn't: the brackets give that year another. Read only where it can't be read two ways: the brackets
    name a bare calendar year (not "30 June 2025", "FY24" or "2024 restated") and nothing but a figure other than this
    one (not "£51.7m at constant currency", which may be the same year's other measure), the figure's clause names no
    period of its own, and its sentence says nothing of "respectively", an opening balance, a part of a year or a month
    other than December. None otherwise (#79)."""
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    line = text[line_start:len(text) if line_end < 0 else line_end]
    at, until = start - line_start, end - line_start
    found = BEFORE_COMPARATIVE.match(line, until)
    if not found or any(left < at and until < right for left, right in comparatives(line)):
        return None
    own, other = NUMBER.search(line, at, until), NUMBER.search(found.group("body"))
    if (not own or not other or not FIGURE_CELL.fullmatch(found.group("body"))
            or own.group(0).replace(",", "") == other.group(0).replace(",", "")):
        return None
    low, high = clause(line, at, until)
    sentence_low = line.rfind(". ", 0, at) + 1
    sentence_high = line.find(". ", found.end())
    sentence = line[sentence_low:len(line) if sentence_high < 0 else sentence_high]
    if (period_spans(line[low:high]) or re.search(r"respectively", sentence, re.I) or OPENING.search(sentence)
            or NOT_WHOLE_YEARS.search(sentence)):
        return None
    return Period(None, "", "", int(found.group("year")))


def clause(text: str, start: int, end: int) -> tuple[int, int]:
    """The bounds of the clause around a span of text. A comparative in brackets is a clause of its own: its period is
    the figure's inside it, and never the one's before it."""
    brackets = comparatives(text)
    for low, high in brackets:
        if low < start and end < high:
            return low + 1, high - 1
    begins = [m.end() for m in CLAUSE_END.finditer(text, 0, start)] + [high for _, high in brackets if high <= start]
    after = CLAUSE_END.search(text, end)
    ends = ([after.start()] if after else []) + [low for low, _ in brackets if low >= end]
    return max(begins, default=0), min(ends, default=len(text))


# Words before a year in a source's sentence that make it a base or a bound, not the figure's own: "7% above 2024",
# "higher than in 2024", "up 7% on 2024", "since 2021" (#79). "Over" and "on" only directly before it: "over the twelve
# months to September 2025" is the figure's own period.
BASE_BEFORE = re.compile(r"(?:\b(?:above|below|than|since|from|against|versus|vs|beyond|behind|ahead\s+of"
                         r"|compared\s+(?:with|to)|relative\s+to)\W+(?:\w+\W+)?|\b(?:over|on)\W+)$", re.I)


def nearest_period(text: str, start: int, end: int, bases: bool = False) -> tuple[Period, ...]:
    """The period named in the clause around a figure. When the clause names more than one, the one nearest the figure,
    if one is clearly nearer; otherwise none. With `bases`, as a source is read, a period a base or a bound's words
    come before (`BASE_BEFORE`) is left out."""
    low, high = clause(text, start, end)
    spans = [(max(s - end, start - e, 0), period) for s, e, period in period_spans(text[low:high])
             for s, e in [(s + low, e + low)] if not (bases and BASE_BEFORE.search(text, low, s))]
    distinct = {period for _, period in spans}
    if len(distinct) <= 1:
        return tuple(distinct)
    spans.sort(key=lambda item: item[0])
    if spans[1][0] - spans[0][0] < 4 and spans[0][1] != spans[1][1]:
        return ()
    return (spans[0][1],)


def _split(row: str) -> list[str]:
    return row.split("|")


def _cell_at(row: str, offset: int) -> int:
    return row.count("|", 0, offset)


NUMERIC_CELL = re.compile(r"\s*[$€£¥]?\s*\(?-?[$€£¥]?\d[\d,]*(?:\.\d+)?\)?\s*%?\s*")
# A cell that holds a figure, with its sign, currency and unit: "1,757", "(12.4)", "£58.4m", "41.2%", "62 cents".
FIGURE_CELL = re.compile(r"\s*[-–(]?\s*(?:US\$|[$€£¥])?\s*[-–(]?\s*\d[\d,]*(?:\.\d+)?\s*(?:%|pp|bps?|[kmbpc]|bn|mn"
                         r"|cents?|pence|thousands?|millions?|billions?)?\s*\)?\s*", re.I)


def figure_row(line: str) -> bool:
    """Whether a table's row holds a figure, as a heading row doesn't: a cell that is a number and names no period."""
    return any(FIGURE_CELL.fullmatch(cell) and not periods(cell) for cell in _split(line))


def column_period(header: str, row: str, column: int) -> Period | None:
    """The period a header row gives the column a figure is in. Cells line up when the two rows have as many; when
    they don't, as when a currency sign has a cell of its own, the figures in the row are matched in order to the
    header's cells that name a period, if there are as many of each; failing that, a header naming one period alone
    gives it to every column."""
    heads, cells = _split(header), _split(row)
    if len(heads) == len(cells):
        found = one(periods(heads[column]))
        if found:
            return found
    numeric = [index for index, cell in enumerate(cells) if NUMERIC_CELL.fullmatch(cell)]
    named = [one(periods(cell)) for cell in heads if periods(cell)]
    if column in numeric and len(named) == len(numeric):
        return named[numeric.index(column)]
    return one(periods(header))


def table_context(lines: list[str], at: int, offset: int) -> Context:
    """What a figure in a table row measures: the row's label, the first cell before the figure with words in it, and
    the period its column's heading gives, read from the nearest row above that names one and holds no figure: a row of
    figures, "Annual dividend, cents | 62 | 58", is no heading, whatever its label says. A heading that gives only a
    year takes the length or quarter that the rows above it, or the line before the table, name, when they name one.
    With no such heading, the row's own label gives its period. The figure is a rate when its label names one
    (`RATE_WORDS`), or when its label, its column's heading, the table's first heading or a short line before the
    table writes a per cent (`RATE_HEAD`)."""
    row = lines[at]
    column = _cell_at(row, offset)
    cells = _split(row)
    label = next((cell.strip() for cell in cells[:column] if len(re.findall(r"[A-Za-z]", cell)) >= 2), "")
    own = periods(label)
    found: Period | None = None
    above = at - 1
    while above >= 0 and "|" in lines[above]:
        if periods(lines[above]) and not figure_row(lines[above]):
            found = column_period(lines[above], row, column)
            break
        above -= 1
    # What the rows above the heading, and the line before the table, say of the length.
    top = above
    while top >= 0 and "|" in lines[top]:
        top -= 1
    # The heading row itself may give the length in a cell of its own: "Year ended December 31 | 2025 | 2024".
    kinds = [period for line in lines[max(top, 0):max(above, 0) + 1] for period in periods(line)]
    kinds += periods(lines[top]) if top >= 0 else []
    heads = _split(lines[above]) if found else []
    # The line before the table counts as a caption, "CPI 12-month rates (%)", when it's short: not a paragraph.
    lead = lines[top] if top >= 0 and len(lines[top]) <= 100 else ""
    said = [label, *(heads[index] for index in {0, column} if index < len(heads)), lead]
    rate = bool(RATE_WORDS.search(label)) or any(RATE_HEAD.search(words) for words in said)
    if found:
        lengths = one(Period(p.months, p.part, p.basis) for p in kinds if p.months and p.months <= 12)
        if lengths:
            found = found.filled_from(lengths)
        return Context(label, (found,), True, rate=rate)
    return Context(label, tuple(own), True, rate=rate)


# What says a figure is a rate, written after it.
RATE_AFTER = re.compile(r"\s?(?:%|per\s?cent\b|percent\b|pp\b|percentage[\s-]points?\b|bps?\b|basis[\s-]points?\b)", re.I)
# The words of a label that name a rate: "wage growth", "the inflation rate", "CPI 12-month rate" (#79).
RATE_WORDS = re.compile(r"\b(?:rates?|growth|inflation)\b", re.I)
# A per cent written in a heading, over a table's column or as its unit: "(%)", "% y/y", "Per cent".
RATE_HEAD = re.compile(r"%|\bper\s?cent\b|\bpercent(?:age)?s?\b|\bpct\b", re.I)


def source_context(text: str, start: int, end: int) -> Context:
    """What a figure found in a source's text, between `start` and `end`, measures, as the words around it say. It's a
    rate when a per cent or a point follows it, when its label names one (`RATE_WORDS`), or in a table when a heading
    over it writes a per cent (`RATE_HEAD`)."""
    found = _source_context(text, start, end)
    return replace(found, rate=True) if RATE_AFTER.match(text, end) else found


def _source_context(text: str, start: int, end: int) -> Context:
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    line_end = len(text) if line_end < 0 else line_end
    line = text[line_start:line_end]
    if "|" in line:
        # The 40 lines up to this one are enough to find a table's heading, and far cheaper than all of a long filing.
        begin = line_start
        for _ in range(40):
            if begin == 0:
                break
            begin = text.rfind("\n", 0, begin - 1) + 1
        lines = text[begin:line_end].split("\n")
        return table_context(lines, len(lines) - 1, start - line_start)
    # A clause never runs past a line's end, so only the line is read.
    at, until = start - line_start, end - line_start
    low, high = clause(line, at, until)
    inside = any(left < at and until < right for left, right in comparatives(line))
    label = line[low:high].strip()
    return Context(label, nearest_period(line, at, until, bases=True), False, comparative=inside,
                   rate=bool(RATE_WORDS.search(label)), before=before_comparative(line, at, until))


# Words that set a note's figure at another time than its title's year, or at a part of it: a comparison, a span, an
# earlier or later year, a plan, or a quarter, half, month or week.
ANOTHER_TIME = re.compile(
    r"\b(?:earlier|prior|previous(?:ly)?|preceding|last|ago|before|after|since|until|till|from|against|compared|versus|vs"
    r"|than|between|over|through|respectively|changes?|changed|growth|grew|grown|rose|risen|fell|fallen|increase[ds]?"
    r"|decrease[ds]?|up|down|forecast\w*|guidance|outlook|expect\w*|target\w*|plan\w*|budget\w*|next|following"
    r"|comparatives?|restated|ytd|to date|weeks?|months?|quarters?|quarterly|half|halves|interim|monthly|weekly"
    r"|ambitions?|aims?|goals?|medium[\s-]term|long[\s-]term|future|projected|pro[\s-]forma|cumulative"
    r"|above|below|higher|lower|beat(?:s|ing)?|exceed\w*|surpass\w*|outperform\w*|ahead|behind|base\w*|began|begun"
    r"|begin\w*|start\w*|opening|initial|original\w*"
    r"|Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|June?|July?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?"
    r"|Nov(?:ember)?|Dec(?:ember)?)\b", re.I)
# Words that make a figure a balance at a year's start, which a source may give as the year before's end: "opening net
# debt for 2025" is net debt at the end of 2024 too, so the year it names can't be compared.
OPENING = re.compile(r"\b(?:opening|beginning|start\s+of|brought forward|b/f|bfwd|commencement|going into"
                     r"|when the (?:financial |fiscal )?year (?:began|started|opened)|(?:began|started) the year)\b"
                     r"|\bJan(?:uary)?\.?\s+1\b|\b1(?:st)?\s+Jan(?:uary)?\b", re.I)


# A year written across two, "2024/25" or "2024-2025": a fiscal year that may be named by either, or a range.
SPLIT_YEAR = re.compile(r"(?:19|20)\d{2}\s*[/–-]\s*(?:(?:19|20)\d{2}|\d{2})\b")
# The words of a title that say its year is a year's results: "2025 results", "annual report 2025", "full year 2025".
TITLE_RESULTS = re.compile(r"\b(?:results?|annual\s+(?:report|review|accounts)|full[\s-]year|accounts|financial\s+statements"
                           r"|year[\s-]end(?:ed|ing)?|years?\s+(?:ended|ending))\b", re.I)
# The words of a title that say its year is something else's: a part of it, an event in it, a plan for it, or the year
# a company began.
TITLE_NOT_RESULTS = re.compile(r"\b(?:half|halves|interim|quarter\w*|months?|weeks?|ytd|to[\s-]date|trading|updates?"
                               r"|AGM|EGM|meeting|founded|established|incorporated|since|outlook|guidance|forecasts?"
                               r"|budgets?|plans?|preview|targets?|H[12]|[12]H|Q[1-4]|[1-4]Q)\b", re.I)


def title_period(note: str) -> Period | None:
    """The one whole year a note's title names, "# Northbridge Robotics: 2025 results", for its lines that name no period:
    read only where it can't be read two ways. The title, the note's first heading, names one period and no other, a
    year as a whole (not a quarter, a half, a month, a year to a month or a split year such as "2024/25") and not a
    fiscal one, which a company may name by the year it starts or the year it ends in; it says the year is a year's
    results (`TITLE_RESULTS`) and nothing of a part of it or an event in it (`TITLE_NOT_RESULTS`), as "2025 interim
    results", "2025 AGM" or "(founded 2011)" do; and no other heading names another period. None otherwise."""
    headings = [line.strip() for line in note.splitlines() if line.startswith("#")]
    if not headings or not re.match(r"#\s", headings[0]) or SPLIT_YEAR.search(headings[0]):
        return None
    if not TITLE_RESULTS.search(headings[0]) or TITLE_NOT_RESULTS.search(headings[0]):
        return None
    named = periods(headings[0])
    if len(named) != 1 or not _whole_year(named[0]) or named[0].basis == "fiscal":
        return None
    title = named[0]
    if any(not _whole_year(period) or period.year != title.year or differ(period, title)
           for heading in headings[1:] for period in periods(heading)):
        return None
    return title


def _whole_year(period: Period) -> bool:
    return bool(period.year) and not period.part and not period.ends and period.months in (None, 12)


def _as_a_whole(period: Period) -> bool:
    """Whether a period is a year as a whole, whatever it says of its basis: "2025", "FY2025", "2024/25"."""
    return bool(period.year or period.split) and not period.part and not period.ends and period.months in (None, 12)


def note_context(row: str, start: int, end: int, header: list[str], heading: str, title: Period | None = None) -> Context:
    """What a figure in a note measures. In a table row: the row's first cell, and the period its column's heading
    names, or failing that its row or the table's first heading. Elsewhere: the clause it stands in, with the period
    that clause names. Failing both, its section's heading's period, but a heading's year as a whole only for a line
    that says nothing of another time (`ANOTHER_TIME`). A period that says only a year takes the length or quarter its
    section's heading names. A figure whose words and heading name no period takes the year the note's title names
    (`title_period`), unless its words or its heading set it at another time (`ANOTHER_TIME`), to be held against a
    source's comparatives in brackets alone (`compare`). A line directly under the title, a heading of the first level, takes nothing from the title's words
    but that: its title is no section's heading. A figure followed by a per cent or a point is a rate (`RATE_AFTER`),
    as is one whose label speaks of a change on the year, the quarter or the month, whose line up to it names a rate
    (`RATE_WORDS`), or whose section's heading, table's first heading or column's heading writes a per cent
    (`RATE_HEAD`)."""
    if row.startswith("|"):
        column = _cell_at(row, start) - 1
        cells = [cell.strip() for cell in row.strip().strip("|").split("|")]
        label = cells[0] if column > 0 else ""
        found = periods(header[column]) if 0 <= column < len(header) else []
        if not found:
            found = periods(label) or (periods(header[0]) if header else [])
    else:
        low, high = clause(row, start, end)
        label = row[low:high].strip(" -*")
        found = list(nearest_period(row, start, end))
    under_title = bool(re.match(r"#\s", heading))
    section = "" if under_title else heading
    said = label if not row.startswith("|") else " ".join([row, *header])
    if not found:
        given = periods(section)
        # A section's heading that names a year as a whole, "## 2025 results", gives it as a title does: not to a line
        # set at another time, "Net debt fell from £139.5m to £122.7m" (#79).
        if not (given and all(_as_a_whole(period) for period in given) and ANOTHER_TIME.search(said)):
            found = given
    titled = not found and bool(title) and not ANOTHER_TIME.search(said) and not ANOTHER_TIME.search(section)
    if titled and title:
        found = [title]
    lengths = one(Period(p.months, p.part, p.basis) for p in periods(section) if p.months and p.months <= 12)
    if lengths:
        found = [period.filled_from(lengths) for period in found]
    if row.startswith("|"):
        named, headed = label, [label, header[0] if header else "", header[column] if 0 <= column < len(header) else ""]
    else:
        # The line up to the figure's clause's end: "CPI 12-month rate, October 2025: 3.4" names a rate before its clause.
        named, headed = row[:clause(row, start, end)[1]], []
    rate = (bool(RATE_AFTER.match(row, end)) or bool(label_words(label) & CHANGES) or bool(RATE_WORDS.search(named))
            or any(RATE_HEAD.search(words) for words in [*headed, section]))
    return Context(label, tuple(dict.fromkeys(found)), row.startswith("|"), titled, rate=rate)


# ---------------------------------------------------------------- comparing them

AGREES, OTHER_PERIOD, OTHER_LABEL, UNREAD = "agrees", "other_period", "other_label", "unread"


def compare(note: Context, source: Context) -> tuple[str, str]:
    """Whether the words around a figure in a source say it measures what the note says it does: (AGREES or
    OTHER_PERIOD or OTHER_LABEL, why), or (UNREAD, "") when neither the period nor the label can be compared. A
    period the note takes from its title is compared only with a comparative in brackets, which says plainly that its
    figure is another period's: elsewhere, a year beside a figure may be a base or a bound ("7% above 2024", "since
    2021"), and a note's own words would say which. A figure directly before a comparative for a bare year isn't that
    year's (`before_comparative`), so a note's one calendar year that is it is another period. A balance at a year's
    start (`OPENING`) has no period compared. A year to a month is held to that month, or a quarter or half ending in
    it, only for a rate (`differ`): a per cent or a point after the figure in the note or the source, a change on the
    year, the quarter or the month in a label, or a rate its words or headings name (`Context.rate`)."""
    read = False
    said_words, there_words = label_words(note.label), label_words(source.label)
    rate = note.rate or source.rate or bool((said_words | there_words) & CHANGES)
    if note.periods and source.periods and (source.comparative or not note.titled) and not OPENING.search(note.label):
        read = True
        if not any(not differ(a, b, rate) for a in note.periods for b in source.periods):
            there = ", ".join(p.shown() for p in source.periods)
            said = ", ".join(p.shown() for p in note.periods)
            why = differ(note.periods[0], source.periods[0], rate)
            return OTHER_PERIOD, f"beside {there} in the source where the note says {said} ({why})"
    own = one(note.periods)
    if (source.before and own and _whole_year(own) and own.basis != "fiscal" and own.year == source.before.year
            and not OPENING.search(note.label)):
        # "£58.4m (2024: £51.7m)": whatever 58.4 is, the source gives 2024 another figure (#79).
        return OTHER_PERIOD, (f"before a comparative for {source.before.shown()} in the source, which gives that year "
                              f"another figure, where the note says {own.shown()} (year)")
    if rate and any(p.ends and p.basis != "fiscal" for p in source.periods) and not there_words & CHANGES:
        # A change over the year to a month is a change on the year, whether or not the source says "annual".
        there_words |= {"yoy"}
    clash = qualifier_clash(said_words, there_words)
    if clash:
        return OTHER_LABEL, f"beside {source.label[:60]!r}: {clash}"
    if (said_words and SOURCE_FORECAST.search(source.label) and not said_words & {"forecast", "actual"}
            and not NOTE_FORECAST.search(note.label)):
        return OTHER_LABEL, f"beside {source.label[:60]!r}: a forecast in the source, where the note doesn't say it is one"
    if said_words and there_words:
        if any(said_words & group and there_words & group for group in QUALIFIERS):
            read = True
        if source.row:
            read = True
            if not said_words & there_words:
                return OTHER_LABEL, f"in the row {source.label[:60]!r}, where the note's line reads {note.label[:60]!r}"
    return (AGREES, "") if read else (UNREAD, "")


def verdict(note: Context, sources: Iterable[Context]) -> tuple[str, str]:
    """The verdict over every place a source holds a figure. It agrees when one place agrees; it isn't judged when
    any place can't be read, since that may be the one meant; only when every place reads as another period or line is
    that the verdict, with the first place's reason."""
    outcomes = [compare(note, source) for source in sources]
    if not outcomes:
        return UNREAD, ""
    for wanted in (AGREES, UNREAD):
        if any(outcome == wanted for outcome, _ in outcomes):
            return wanted, ""
    first_period = next((o for o in outcomes if o[0] == OTHER_PERIOD), None)
    return first_period or outcomes[0]


def unreadable(note: Context) -> bool:
    """Whether a note's words say nothing a source could be compared with."""
    return not note.periods and not label_words(note.label)


def blank(text: str, pattern: re.Pattern[str]) -> str:
    """Text with every match of a pattern turned to blanks of the same length, so positions in it still hold."""
    return pattern.sub(lambda m: " " * len(m.group(0)), text)
