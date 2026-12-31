"""What a posting pays, read from its pay text, and how that compares with what the same kind of role pays elsewhere.

Boards write pay every way there is: "$130,700 to $205,200 USD", "$257K – $285K • Offers Equity", "CA$250K – CA$535K",
"$45 - $60 an hour", "EUR 60,000 - 80,000", "60.000 € - 80.000 €", "CHF 120'000". This reads the first range, scales
k and M, and turns an hourly, daily, weekly or monthly figure into a year's (2,080 working hours, 260 working days, 52
weeks, 12 months), so every range compares as annual pay. The period is the one written beside the range, so
"$120k-$160k/yr; contractors $90/hr" is a year's pay. A figure with three places after a point ("$194.390",
"€55.000,00") has its thousands written with dots, and a range whose top is more than MAX_SPREAD times its bottom isn't
read at all, since one end of it has to be wrong. Nor is a range with no currency, or in one not among CODES: unread
is better than taken for dollars.

The yardstick is the position, not you: the median middle of the ranges Pyrite has seen for other postings like this
one, in the same track and at the same level (level_top or level_mid in the title), widening to the whole track and
then to every track while there are fewer than MIN_PEERS to compare with. The posting itself is left out, so it isn't
measured partly against itself. One in your area is compared with the others in your area, at its level and then in
its track, since remote and big-city roles pay what their own market does. With too few of those it's compared with
postings everywhere, which can say it pays under the going rate but never that it's too low to bother (#757). The
level is read as `level` says: "manager" in a Product or Program Manager's title names the role rather than a rung,
and an entry-level title is compared only with other entry-level ones, since senior pay says nothing about what a
junior role should pay. Against that:

- Too low to bother: even the top of the range is under TOO_LOW of what the role typically pays in the middle, at
  its own level. The employer has pitched the job well under the market, and the daily run doesn't spend Claude on
  judging it. Against a whole track or every track, which mix levels, it's only under the going rate.
- Under the going rate: the middle of the range is under LOW of the typical middle.
- Well above similar roles: the middle is HIGH or more of it. That usually means a level above the title, a range
  set for a high-cost city, or a typo, and any of those is worth knowing before you count on it.
- A wide range: the top is WIDE or more times the bottom, which spans more than one level.

None of it is proof. It's only as good as the postings seen so far, which are the ones your filters kept from the
boards you watch, so it waits until there are enough of them. A range in another currency isn't compared.
"""
import re
import statistics
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from . import score, store

MIN_PEERS = 5
TOO_LOW = 0.75  # The top of the range under this share of the typical middle.
LOW = 0.8  # The middle under this share.
HIGH = 1.4
WIDE = 1.8
MAX_SPREAD = 5  # A top over this many times the bottom is a misread or a typo, not a range.
DEFAULT_POINTS = 5
PER_YEAR = {"hour": 2080, "day": 260, "week": 52, "month": 12, "year": 1}
ENTRY = "entry"
LEVELS = {"top": "senior-most", "mid": "senior", ENTRY: "entry-level", "": "unlevelled"}
# A manager of a product, program or account, not of people: "manager" in level_top doesn't make these senior-most.
_ROLE_MANAGER = re.compile(
    r"\b(?:product|program|project|account|marketing|sales|community|partner|customer success)\s+manager\b", re.I)
_ENTRY = re.compile(
    r"\b(?:entry[\s-]*level|junior|jr\.?|intern(?:ship)?|new[\s-]*grad(?:uate)?|early[\s-]*career|apprentice(?:ship)?)(?!\w)", re.I)

# Currencies a range can name by code, before its figures or after them. One not here is a currency Pyrite doesn't
# know, and a range in it is left unread rather than taken for dollars. Codes that are also common words or names in a
# posting, such as PHP and TRY, are left out for the same reason.
CODES = ("USD", "CAD", "AUD", "NZD", "EUR", "GBP", "CHF", "SGD", "INR", "JPY", "MXN", "HKD", "BRL", "SEK", "NOK", "DKK",
         "ISK", "PLN", "CZK", "HUF", "RON", "BGN", "RSD", "UAH", "ILS", "AED", "QAR", "ZAR", "NGN", "KES", "EGP", "CNY",
         "TWD", "KRW", "MYR", "THB", "IDR", "VND", "PKR", "BDT", "LKR", "ARS", "CLP", "COP", "UYU")
_CODES = "|".join(CODES)
# A figure: "160,000" or "149,750.00", "60.000" or "55.000,00" as most of Europe writes them, "120'000" or "60 000" as
# Switzerland and France do, or plain digits. Never the start of a longer figure, so "CHF 120'000" isn't CHF 120.
_AMOUNT = (r"(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?(?![\d.])"
           r"|\d{1,3}(?:['’ \u202f\xa0]\d{3})+(?:[.,]\d{1,2})?(?![\d%])|\d+(?:\.\d+)?(?!\d|['’ \u202f\xa0]\d{3}(?![\d%])))"
           r"\s?([kKmM](?![a-zA-Z]))?")
_EACH = r"(?i:\s*/\s*(?:yr|year|hr|hour|mo|month|wk|week|day)\b)?"
# A dash, "to", or anything a bad decode made of a dash.
_TO = r"\s*(?:-|–|—|�|to|and)\s*"
# The first amount, with its period if it has one ("$45/hr - $60/hr"), then optionally a second.
_RANGE = re.compile(
    rf"(?<![A-Za-z])([A-Z]{{1,2}})?([$€£])\s?{_AMOUNT}{_EACH}(?:{_TO}(?:[A-Z]{{1,2}})?[$€£]?\s?{_AMOUNT})?"
)
# The code first: "EUR 60,000 - 80,000", "CHF 120,000 - CHF 140,000".
_CODED = re.compile(rf"(?<![A-Za-z])({_CODES})\s?{_AMOUNT}{_EACH}(?:{_TO}(?:(?:{_CODES})\s?)?{_AMOUNT})?")
# What says a sign or code after a figure opens the next one instead: a figure right against the sign, as in "Band 6
# £35,392" or "30 - 40 $25", or on the same line one written as pay is, with thousands or a k, as in "Grades 7 - 8 EUR
# 60,000", or one paid by a period, as in "Hours: 30 - 40 € 25 per hour". A small number after it, as in "70.000 € 13
# Gehälter", a year, or one on the next line, opens nothing.
_OPENS = (r"(?!\d|[^\S\n]?[$€£]?[^\S\n]?(?:\d{1,3}[,.'’ \u202f\xa0]\d{3}(?!\d)"
          r"|(?!(?:19|20)\d\d(?!\d|\s*(?:-|–|—|to)\s*\d))\d{4}|\d{1,3}\s?[kK](?![a-zA-Z])"
          r"|\d{1,4}(?:[.,]\d{1,2})?\s*(?:/\s*(?:hr|hour|h|day|wk|week|mo|month)\b|(?i:per|an?)\s+(?:hour|day|week|month)\b|(?i:hourly)\b)))")
# The sign or code after: "60.000 € - 80.000 €", "70.000€", "90,000 - 110,000 EUR". Not one that opens the next figure
# (_OPENS): "Band 6 £35,392 - £42,618" is £35,392 - £42,618, not £6. A sign after the first figure as well, as in
# "60.000 € - 70.000 € 1.000 Bonus", says the second trails its figures all the same.
# A figure written as pay is, with its thousands grouped or a k: "55,000", "60.000", "60k". Not plain digits, which may
# be a year.
_PAY_FIGURE = r"(?:\d{1,3}(?:[,.'’ \u202f\xa0]\d{3})+(?:[.,]\d{1,2})?(?![\d.,])|\d{1,3}\s?[kK](?![a-zA-Z]))"
# A range of two such figures right before a sign or code, which trails them whatever follows: in "55,000 - 65,000 GBP
# 5,000 bonus" the bonus is a figure of its own, where in "Grades 7 - 8 EUR 60,000" the code opens the pay.
PAY_RANGE_TRAILED = (rf"(?P<big>(?={_PAY_FIGURE}\s?(?:[$€£]\s?)?{_TO}{_PAY_FIGURE}\s?(?:[$€£]|(?:{_CODES})(?![\w-]))))?")
_TRAILED = re.compile(
    rf"(?<![\w.,'’$€£])(?<!\d[ \u202f\xa0]){PAY_RANGE_TRAILED}(?:{_AMOUNT}(?:\s?(?P<mid>[$€£]))?{_EACH}{_TO})?{_AMOUNT}\s?"
    rf"(?:([$€£])|({_CODES})(?![\w-]))(?(big)|(?(mid)|{_OPENS}))")
# A range with its currency or its period after each figure, as large employers on Workday write it: "186,400 USD - 291,300
# USD", "$57.69 per hour - $72.12 per hour", "$57.69/hr. - $72.12/hr.". The same words have to follow both, so "$25 per hour -
# 40 hours per week" isn't one. "$45/hr - $60/hr" is read as it stands.
_PLAIN = r"(?:\d{1,3}(?:[,.'’ \u202f\xa0]\d{3}){1,3}(?:[.,]\d{1,2})?|\d{1,9}(?:\.\d{1,3})?)(?:\s?[kK])?"
_UNIT = r"(?:yr|year|annum|hr|hour|mo|month|wk|week|day)"
_SAID_TWICE = re.compile(
    rf"(?<![\w.,'’])(?P<first>{_PLAIN})"
    rf"(?:\s?(?P<code>{_CODES})\b)?(?i:\s*(?:/|\b(?:per|an?)\b)\s*(?P<unit>{_UNIT})\b\.?|\s+(?P<ly>hourly|daily|weekly|monthly|yearly|annually)\b)?"
    rf"(?P<to>\s*(?:-|–|—|�|to|(?P<and>and))\s*)(?P<lead>(?:[A-Z]{{1,3}})?[$€£]\s?)?(?P<last>{_PLAIN})"
    r"(?=(?(code)\s?(?P=code)\b)(?(unit)(?i:\s*(?:/|\b(?:per|an?)\b)\s*(?P=unit)\b))(?(ly)(?i:\s+(?P=ly)\b)))")
# What says such a range is money beside the pay, right after its last figure or right before its first: "$1,000 per month to
# $2,000 per month housing stipend". Not "$45 per hour - $60 per hour plus bonus", which is the pay.
_BESIDE_PAY = r"(?:stipends?|allowances?|per[- ]diems?|reimburse\w*|bonus(?:es)?|commissions?|subsid(?:y|ies)|differentials?|relocation|credits?)"
_BESIDE_AFTER = re.compile(rf"[^\S\n]*(?:(?:{_CODES})\b[^\S\n]*)?(?i:(?:(?:/|\b(?:per|an?)\b)[^\S\n]*{_UNIT}|hourly|daily|weekly|monthly|yearly|annually)\b)?"
                           rf"(?:\.(?=[^\S\n]+[a-z]))?[^\S\n]*\(?(?i:(?:(?!(?:plus|and|with|or|base|salary|pay)\b)[\w'’-]+[^\S\n]+){{0,4}}{_BESIDE_PAY}\b)"
                           r"(?!(?i:[\s-]*(?:eligible|eligibility)))")
_BESIDE_BEFORE = re.compile(rf"(?<!plus )(?<!and )(?<!\+ )\b{_BESIDE_PAY}\b(?:\s*(?:\([^()\n]{{0,30}}\)|:|–|—|-)"
                            r"|\s+(?:of|is|are|from|between|range|ranges|ranging|up|to|for|housing|travel|meals)\b)*\W{0,4}$", re.I)
_BETWEEN = re.compile(r"\bbetween\s+\S{0,4}$", re.I)
_DOT_THOUSANDS = re.compile(r"\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?")
# A code anywhere in the text, as a dollar range's currency, as it has always been read.
_CODE = re.compile(r"\b(USD|CAD|AUD|NZD|EUR|GBP|CHF|SGD|INR|JPY|MXN|HKD|BRL)\b")
# A code just after a range: "$120,000 - $140,000 SEK".
_CODE_AFTER = re.compile(rf"\s*\(?({_CODES})(?![\w-])")
_SYMBOL = {"$": "USD", "€": "EUR", "£": "GBP"}
_PREFIX = {"US": "USD", "CA": "CAD", "C": "CAD", "A": "AUD", "AU": "AUD", "NZ": "NZD", "S": "SGD"}
_PERIODS = {
    "hour": re.compile(r"\b(?:hour|hourly|hr)\b", re.I),
    "day": re.compile(r"\b(?:day|daily|diem)\b", re.I),
    "week": re.compile(r"\b(?:week|weekly|wk)\b", re.I),
    "month": re.compile(r"\b(?:month|monthly|mo)\b", re.I),
    "year": re.compile(r"\b(?:year|yearly|yr|annual|annually|annum)\b", re.I),
}
# Where the words that go with a range stop: the next clause, line, sentence or figure.
_CLAUSE = re.compile(r"[;\n]|\.\s|[$€£]|\d")
# A period that goes with another figure, as working time does: "40 hours per week", "37.5 per week", "4 days a week".
# "40 hours per week, £55,000 - £65,000" isn't paid by the week.
_OTHER_FIGURES_PERIOD = re.compile(
    r"\d(?:[\d.,]*\d)?\s*(?:hours?|hrs?|h|days?|shifts?)?\s*(?:per|a|an|/|each|every)\s*(?:week|wk|month|mo|day|year|yr|hour|hr)\b", re.I)


# A year's pay at or over this, in a currency worth about a dollar or more, is no one's pay: it's revenue, a budget or
# funding that a posting's text put where pay usually goes.
MOST_PAY = 1_000_000
_DOLLAR_SIZED = {"USD", "CAD", "AUD", "NZD", "SGD", "EUR", "GBP", "CHF"}


@dataclass(frozen=True)
class Range:
    low: float  # A year's pay, in `currency`.
    high: float
    currency: str

    @property
    def middle(self) -> float:
        return (self.low + self.high) / 2

    @property
    def implausible(self) -> bool:
        """Whether no one is paid this much a year, so the figure is something else."""
        return self.currency in _DOLLAR_SIZED and self.high >= MOST_PAY


def _found(text: str) -> tuple[re.Match[str], str | None, str, str, str | None, str | None, str | None, str | None] | None:
    """The first range in the text, however its currency is written: (match, its prefix such as CA, its sign or code,
    low, low's scale, high, high's scale, a code written with it)."""
    best = None
    for pattern in (_RANGE, _CODED, _TRAILED):
        found = pattern.search(text)
        if found and (best is None or found.start() < best.start()):
            best = found
    if not best:
        return None
    groups = best.groups()
    if best.re is _RANGE:
        prefix, symbol, low, low_scale, high, high_scale = groups
        return best, prefix, symbol, low, low_scale, high, high_scale, None
    if best.re is _CODED:
        code, low, low_scale, high, high_scale = groups
        return best, None, code, low, low_scale, high, high_scale, code
    _big, first, first_scale, _mid, last, last_scale, symbol, code = groups
    low, low_scale, high, high_scale = (first, first_scale, last, last_scale) if first else (last, last_scale, None, None)
    return best, None, symbol or code, low, low_scale, high, high_scale, code


def said_once(text: str) -> str:
    """The text with what follows both figures of a range written after the last alone, where every range is read from:
    "186,400 USD - 291,300 USD" is "186,400 - 291,300 USD", and "$57.69 per hour - $72.12 per hour" "$57.69 - $72.12 per
    hour"."""
    def once(found: re.Match[str]) -> str:
        words = text[found.end("first"):found.start("to")]
        if not words.strip() or re.fullmatch(r"\s*/\s*\w+", words):
            return found.group(0)
        if _BESIDE_AFTER.match(text, found.end()) or _BESIDE_BEFORE.search(text[max(0, found.start() - 60):found.start()]):
            return found.group(0)  # A stipend or an allowance isn't the pay, and its two figures were never read as a range.
        if found["and"] and not _BETWEEN.search(text[max(0, found.start() - 20):found.start()]):
            return found.group(0)  # "$25 per hour and $30 per hour on Sundays" is two rates.
        # "Between 120,000 USD and 150,000 USD" has no sign to say it's a range, so a dash does.
        to = " - " if found["and"] and not found["lead"] else found["to"]
        return f"{found['first']}{to}{found['lead'] or ''}{found['last']}"
    return _SAID_TWICE.sub(once, text)


# A build of the dashboard's state reads every tracked job's pay, so what a text says is kept.
@lru_cache(maxsize=10000)
def parse(text: str) -> Range | None:
    """The first pay range in the text, as a year's pay, or None if there's no figure to read, or no currency
    Pyrite knows."""
    text = said_once((text or "").strip())
    read = _found(text)
    if not read:
        return None
    found, prefix, symbol, low, low_scale, high, high_scale, own_code = read
    scale = {"k": 1e3, "m": 1e6}

    def value(digits: str, unit: str | None, other: str | None) -> float:
        unit = (unit or other or "").lower()
        # No pay is written to a tenth of a cent, so "$194.390" is $194,390 and "€55.000,00" is €55,000. "$1.25M" keeps
        # its point.
        digits = re.sub(r"['’ \u202f\xa0](?=\d{3})", "", digits)
        if _DOT_THOUSANDS.fullmatch(digits) and not (unit and "," not in digits and digits.count(".") == 1):
            digits = digits.replace(".", "").replace(",", ".")
        elif re.search(r",\d{1,2}$", digits) and digits.count(",") == 1:
            digits = digits.replace(",", ".")  # "120 000,50" as France writes it.
        return float(digits.replace(",", "")) * scale.get(unit, 1)

    # "$150-200k" means thousands at both ends.
    first = value(low, low_scale, high_scale)
    second = value(high, high_scale, low_scale) if high else first
    lo, hi = min(first, second), max(first, second)
    if lo and hi / lo > MAX_SPREAD:
        return None  # No real range spans that much: one end is a typo the text can't settle.
    # With no word for it, a bare figure this small is an hourly rate: no salaried job pays $95 a year.
    per = _period(text, found.start(), found.end()) or ("hour" if hi < 500 else "year")
    if hi * PER_YEAR[per] < 1000:
        return None  # A bonus percentage or a stipend, not pay.
    after = _CODE_AFTER.match(text, found.end())
    code = own_code or (after[1] if after else None) or (found_code[1] if (found_code := _CODE.search(text)) else None)
    if code:
        currency = code
    elif prefix and symbol == "$":
        # Dollars of a country this doesn't know, such as MX$ or R$, are still not US dollars.
        currency = _PREFIX.get(prefix, f"{prefix}$")
    else:
        currency = _SYMBOL[symbol]
    return Range(lo * PER_YEAR[per], hi * PER_YEAR[per], currency)


def _period(text: str, start: int, end: int) -> str | None:
    """The period written with the range: the first one just after it, else the last one just before it, each within
    its own clause. Another figure's period isn't this one's: one later in the text, or past another figure, as "per
    week" in "£55,000 - £65,000, 37.5 hours per week"."""
    after = _CLAUSE.split(text[end:end + 40], maxsplit=1)[0]
    # The range itself may hold its period, after its first figure: "$45/hr - $60/hr", or "$4,000/mo" alone.
    for words in (after, text[start:end]):
        hits = [(m.start(), per) for per, pattern in _PERIODS.items() if (m := pattern.search(words))]
        if hits:
            return min(hits)[1]
    before = _OTHER_FIGURES_PERIOD.sub(" ", re.split(r"[;\n]|\.\s", text[:start])[-1])
    hits = [(m.start(), per) for per, pattern in _PERIODS.items() for m in list(pattern.finditer(before))[-1:]]
    return max(hits)[1] if hits else None


def settings(cfg: dict[str, Any]) -> dict[str, Any]:
    """[pay] from search.toml, with its defaults, on settings as they load or as they're written."""
    raw = store.searched_read({"pay": cfg.get("pay") or {}})[0]["pay"]
    return {"currency": str(raw.get("currency") or "USD").upper(), "points": int(raw.get("points", DEFAULT_POINTS))}


def level(title: str, cfg: dict[str, Any]) -> str:
    """How senior a title reads for pay: `score.level`, with a product, program or account manager's "manager" left
    out, and ENTRY for an entry-level title that names no higher rung."""
    title = _ROLE_MANAGER.sub(" ", title or "")
    return score.level(title, cfg) or (ENTRY if _ENTRY.search(title) else "")


def _groups(track: str, level: str) -> list[str]:
    """The comparison groups for a posting, narrowest first. An entry-level one is compared only with its own kind."""
    if track == score.OTHER_TRACK:  # Any kind of job, so it's no yardstick for another one there, nor for a role type.
        return []
    if level == ENTRY:
        return [f"{track}|{ENTRY}", f"*|{ENTRY}"]
    return [f"{track}|{level}", track, "*"]


# What starts the name of a group of the postings in your area alone.
NEAR = "near you|"


def peers(rows, currency: str = "USD") -> dict[str, list[float]]:
    """The middles of the ranges seen in each comparison group, in order: {group: [middle, ...]}. Each row needs comp,
    track and level, as `level` reads its title, and its location_kind says whether it's in your area. Every range counts
    toward its own level's group, its track and all tracks, an entry-level one too, and one in your area toward the same
    groups of those near you."""
    by_group: dict[str, list[float]] = {}
    for row in rows:
        found = parse(row["comp"] or "")
        if not found or found.currency != currency:
            continue
        track, rung = row["track"] or "", row["level"] or ""
        if track == score.OTHER_TRACK:
            continue
        near = row.get("location_kind") == "local"
        for group in dict.fromkeys([*_groups(track, rung), track, "*"]):
            for name in (group, NEAR + group) if near else (group,):
                by_group.setdefault(name, []).append(found.middle)
    return {group: sorted(values) for group, values in by_group.items()}


def money(amount: float, currency: str = "USD") -> str:
    """$185k, or CAD 185k for anything but dollars."""
    figure = f"{amount / 1000:,.0f}k"
    return f"${figure}" if currency == "USD" else f"{currency} {figure}"


def _yardstick(track: str, level: str, known: dict[str, list[float]], own: float | None = None,
               local: bool = False, maybe_local: bool = False) -> tuple[float, str, bool]:
    """The typical middle to compare with, the postings it's from in words, and whether they're enough like the posting
    to call it too low to bother: at its own level and, for a `local` or `maybe_local` one, in your area too. `own` is the
    posting's own middle when it's among `known`, and it's left out. A `maybe_local` one isn't among those near you."""
    said = LEVELS.get(level, level)
    words = ([f"other {said} {track} postings", f"other {said} postings"] if level == ENTRY
             else [f"other {said} {track} postings", f"other {track} postings", "other postings across your role types"])
    groups = [(group, described, rank == 0 or level == ENTRY)
              for rank, (group, described) in enumerate(zip(_groups(track, level), words, strict=False))]
    seen = "Pyrite has seen"
    if local or maybe_local:
        # Not every track near you: what another kind of role pays here says less than what this kind pays elsewhere.
        yardsticks = [(NEAR + group, f"{described} near you {seen}", alike) for group, described, alike in groups if group != "*"]
        yardsticks += [(group, f"{described} {seen} anywhere, since too few near you say what they pay", False) for group, described, _ in groups]
    else:
        yardsticks = [(group, f"{described} {seen}", alike) for group, described, alike in groups]
    for group, described, alike in yardsticks:
        values = list(known.get(group, []))
        if own is not None and own in values and (local or not group.startswith(NEAR)):
            values.remove(own)
        median = statistics.median(values) if len(values) >= MIN_PEERS else 0.0
        if median:
            return median, f"{len(values)} {described}", alike
    return 0.0, "", False


def judge(comp: str, track: str, level: str, cfg: dict[str, Any], known: dict[str, list[float]],
          counted: bool = False, local: bool = False, maybe_local: bool = False) -> dict[str, Any]:
    """What a posting's pay says about it. Returns pay_low and pay_high (a year's pay, or None), pay_too_low, pay_signs
    (each a label, a tone and a sentence for the dashboard), pay_points for its priority, and pay_reasons. `counted`
    says the posting's own range is among `known`, as it is when `known` was read from every tracked job. `local` says
    it's in your area, so others there are what it's compared with, and `maybe_local` that it may be (score.maybe_local), so
    that what remote ones pay never refuses it either."""
    rules = settings(cfg)
    found = parse(comp)
    result: dict[str, Any] = {"pay_low": None, "pay_high": None, "pay_currency": None, "pay_too_low": False, "pay_signs": [],
                    "pay_points": 0, "pay_reasons": []}
    if not found:
        return result
    result.update({"pay_low": round(found.low), "pay_high": round(found.high), "pay_currency": found.currency})
    signs, points = result["pay_signs"], 0
    if found.currency != rules["currency"]:
        signs.append({"label": f"Paid in {found.currency}", "tone": "muted",
                      "detail": f"The range is in {found.currency}, so it isn't compared with the {rules['currency']} ranges Pyrite has seen."})
        return result
    unit = found.currency
    span = f"{money(found.low, unit)}–{money(found.high, unit)}" if found.high > found.low else money(found.low, unit)
    median, scope, alike = _yardstick(track or "", level or "", known, found.middle if counted else None, local, maybe_local)
    if median:
        # Too low means the daily run skips it, so that takes postings at its own level, and in your area for one that is or
        # may be there. A track or every track mixes levels, and against those it can only be under the going rate.
        if found.high < median * TOO_LOW and alike:
            result["pay_too_low"] = True
            signs.append({"label": "Too low to bother", "tone": "bad",
                          "detail": f"Even the top of {span} is under {TOO_LOW:.0%} of the {money(median, unit)} typical of the {scope}. "
                                    "The daily run doesn't judge it unless you pick it."})
            points -= rules["points"] * 3
        elif found.middle < median * LOW:
            signs.append({"label": "Pays under the going rate", "tone": "warn",
                          "detail": f"The middle of {span} is {found.middle / median:.0%} of the {money(median, unit)} typical of the {scope}."})
            points -= rules["points"]
        elif found.middle >= median * HIGH:
            signs.append({"label": "Pays well above similar roles", "tone": "info",
                          "detail": f"The middle of {span} is {found.middle / median:.1f}× the {money(median, unit)} typical of the {scope}. "
                                    "That usually means a level above the title, a range set for a high-cost city, or a typo. "
                                    "Check the level before you count on it."})
    if found.low and found.high / found.low >= WIDE:
        signs.append({"label": "Wide range", "tone": "muted",
                      "detail": f"{span} spans more than one level. Ask early where you'd land in it."})
    result["pay_points"] = points
    if points:
        result["pay_reasons"].append(f"Pay {span} {points:+d}")
    return result
