"""Public job listings. No logins, and no scraping of sites that forbid it.

Greenhouse, Lever, Ashby, SmartRecruiters, Recruitee, Personio, Teamtailor and Workable
publish these listings for the public. Workday has no published API, so its reader calls
the same JSON endpoint its public careers pages use, and Oracle Recruiting's reader the
one its careers pages do.

Written for a slow connection: everything is compressed, and where a board offers a
light listing, full descriptions are fetched only for postings that pass the filters.
"""
import html
import http.client
import json
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import Any, cast
from xml.parsers import expat

from . import nearby, net, pay, score

# The most a board's answer may be, unzipped. The biggest boards list thousands of postings in a few megabytes.
MAX_FEED_BYTES = 50_000_000
TIMEOUT = 60  # Per socket read, so slow but steady downloads still finish.
# The currencies pay.parse reads: dollars of any country, euros and pounds, or a currency's code written before the
# figures, as "EUR 60,000".
_DOLLARS = rf"(?<![A-Za-z])(?:(?:US|CA|C|AU|A|NZ|S|MX|HK|R)?\$|[€£]|(?:{pay._CODES})(?=\s?\d))\s?"
# A figure: thousands with separators, as "8,000", "160,000", "60.000", "3.500", "55.000,00", "120'000" or "60 000", or
# plain digits, as "45" or "100000", never the start of a longer figure. A lone digit with no separator is left out,
# since "$5 - $9" is a stipend or a price, not pay.
_FIGURE = (r"(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?(?![\d.])"
           r"|\d{1,3}(?:['’ \u202f\xa0]\d{3})+(?:[.,]\d{1,2})?(?![\d%])|\d{2,7}(?:\.\d+)?(?!\d|['’ \u202f\xa0]\d{3}(?![\d%])))\s?[kK]?")
# A period written after the first figure as well as the second: "$45/hr - $60/hr".
_EACH = r"(?i:\s*/\s*(?:yr|year|hr|hour|mo|month|wk|week|day)\b)?"
# What a range says after it, kept so pay.parse can read it: the currency, then the period it's paid by.
_PAID = (rf"(?:\s*(?:{pay._CODES})\b)?"
         r"(?i:\s*(?:/\s*(?:yr|year|hr|hour|mo|month|wk|week|day)\b|(?:per|an|a)\s+(?:year|annum|hour|month|week|day)\b"
         r"|annually|hourly|monthly|weekly|daily))?")
COMP = re.compile(
    rf"(?i:between)\s+{_DOLLARS}{_FIGURE}{_EACH}\s+and\s+(?:{_DOLLARS})?{_FIGURE}{_PAID}"
    rf"|{_DOLLARS}{_FIGURE}{_EACH}\s*(?:-|–|—|to)\s*(?:{_DOLLARS})?{_FIGURE}{_PAID}"
    # The sign or code after the figures: "60.000 € - 80.000 €", "90,000 - 110,000 EUR". One that opens the next figure
    # (pay._OPENS), as in "Hours: 30 - 40 $25 - $30", trails nothing, unless the first figure has one too, or both are
    # written as pay is, as in "55,000 - 65,000 GBP 5,000 bonus" (pay.PAY_RANGE_TRAILED).
    rf"|(?<![\w.,'’$€£])(?<!\d[ \u202f\xa0]){pay.PAY_RANGE_TRAILED}{_FIGURE}(?:\s?(?P<mid>[$€£]))?{_EACH}\s*(?:-|–|—|to)\s*{_FIGURE}"
    rf"(?:\s?[$€£]|\s?(?:{pay._CODES})(?![\w-]))(?(big)|(?(mid)|{pay._OPENS})){_PAID}"
)
# The period a range says it's paid by, within the range.
_PERIOD = re.compile(r"(?i)/\s*(?:yr|year|hr|hour|mo|month|wk|week|day)\b|\b(?:per|an|a)\s+(?:year|annum|hour|month|week|day)\b"
                     r"|\b(?:annually|hourly|monthly|weekly|daily)\b")
_AMOUNTS = re.compile(r"(\d(?:[\d,.]|['’ \u202f\xa0](?=\d{3}))*)\s?([kK]?)")
# The period written as a label just before a range: "Monthly salary:", "Daily rate:", "Salary (per month):".
_PERIOD_LABEL = re.compile(
    r"\b(?:(hourly|daily|day(?=\s+rate)|weekly|monthly|annual|yearly)"
    r"(?:\s+(?:gross|net|base|basic|pay|salary|rate|wage|compensation|income|range|band))*"
    r"|(?:salary|pay|rate|wage|compensation)\s*\(?(?:per|a|an)\s+(hour|day|week|month|year|annum)\)?)\s*\)?\s*[:=\-–]?\s*$",
    re.I)
_LABEL_UNIT = {"hourly": "hour", "daily": "day", "weekly": "week", "monthly": "month", "annual": "year", "yearly": "year",
               "annum": "year", "hour": "hour", "day": "day", "week": "week", "month": "month", "year": "year"}
# How a currency Lever names is written before its figures, so pay.parse reads it and the dashboard shows it. One with
# no sign of its own is written by its code, and one pay.parse doesn't know isn't written at all.
_SIGNS = {"USD": "$", "EUR": "€", "GBP": "£", "CAD": "CA$", "AUD": "A$", "NZD": "NZ$", "SGD": "S$", "HKD": "HK$", "MXN": "MX$"}
# A range for something other than base pay, named just before it on its line or just after it.
_NOT_BASE = re.compile(r"\b(?:sign[\s-]*on|signing|bonus|relocation|stipend|commission|allowance)", re.I)
_BASE = re.compile(r"\b(?:base|salary|pay|compensation|wage)\b", re.I)
# Money that's no one's pay: what a role sells, spends or looks after, or what the company raised. Named in the clause
# before a range, with no word for pay there, or just after it, as in "$2,000,000 - $4,000,000 in annual revenue".
_BUSINESS = (r"revenue|budgets?|raised|raising|raise|funding|valuation|arr|mrr|gmv|turnover|quotas?|portfolios?|worth"
             r"|book of business|invest(?:ment|ments|ed|ors)|spend(?:ing)?|assets|aum|profits?|p&l|savings|saves?|saved"
             r"|grants?|costs|valued|donors?|donations?|deals?|sales")
# Before a range, "grants" only as a sum, "grants of", since a Grants Manager's pay is labelled with it.
_GRANTS_OF = r"grants?(?=\s+(?:of|totall?ing|worth|ranging|averaging)\b)"
_BUSINESS_BEFORE = re.compile(rf"\b(?:{_BUSINESS.replace('|sales', '').replace('grants?', _GRANTS_OF)})(?!\w)", re.I)
_BUSINESS_AFTER = re.compile(
    rf"^[\s,]*(?:(?:in|of|a|an|the|per|each|every|year|annual|annually|yearly|recurring|total|new|net|gross|usd|eur|gbp|cad|aud)\s+){{0,3}}"
    rf"(?:{_BUSINESS})(?!\w)", re.I)
# The same named a few words on, after "in", "of" or "from", as in "in annual cloud spend", but not sales or deals,
# which pay's commission is often on. "Plus profit sharing" doesn't count.
_BUSINESS_LATER = re.compile(rf"^[\s,]*(?:in|of|from)\s+(?:[^\s.;,]+\s+){{0,3}}?(?:{_BUSINESS.replace('|deals?|sales', '')})(?!\w)", re.I)
# A range in millions or billions, "$50 - $100 million" or "$10 - $20M", is never pay, whatever it's for. "M-F", Monday
# to Friday, isn't millions.
_MILLIONS = re.compile(
    r"^\s?(?:[mMbB](?![\w/]|\s?[-–—]\s?[A-Za-z]|\s+(?:thru|through)\s)|(?:million|billion|mn|bn|mil|mio|mrd|mln)\b)", re.I)
# Words that make a range pay after all, whatever else its clause says: "a package worth $150,000 - $180,000", "Hiring
# budget: $90,000 - $110,000".
_PAY_WORDS = re.compile(
    r"\b(?:base|salary|salaries|pay|paid|compensation|wages?|earn\w*|ote|income|package|hiring budget"
    r"|budget(?:ed)? for (?:this|the) (?:role|position|hire|job|opening))\b", re.I)
# A rate by the hour or the day, which no revenue or budget is written as.
_RATE = re.compile(r"(?i)/\s*(?:hr|hour|day)\b|\b(?:per|an|a)\s+(?:hour|day)\b|\b(?:hourly|daily)\b")
# Words that say a range in a sentence is likely the pay, though not enough to outweigh revenue or a budget named with
# it: "The range for this role is", "We're offering", "Starting at".
_PAY_HINT = re.compile(r"\b(?:range|hiring|offer\w*|target|expected|starting|for this (?:role|position|job))\b", re.I)
# A label of a few words before a range, as "Senior:" or "Base pay:", rather than a sentence it sits in.
_SHORT_LABEL = re.compile(r"\s*(?:[-*•]\s*)?[^\W\d][^:\n]{0,40}:\s*")
# The words a pay band's label and a title share when they mean the same level.
LEVEL_WORDS = {"intern", "junior", "associate", "mid", "senior", "staff", "principal", "lead", "distinguished", "fellow",
               "manager", "director", "head", "vp", "ii", "iii", "iv"}
LEVEL_ALIASES = {"sr": "senior", "jr": "junior", "snr": "senior"}
BLOCK_TAGS = {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "table", "section", "article", "main", "header",
              "footer", "aside", "nav", "blockquote", "pre", "address", "figure", "figcaption", "caption", "dl", "details", "summary"}
# What stays on its row's line, or its term's, apart from what's before it, so "Pay range" and "$120,000 - $150,000" in two
# cells aren't one word.
CELL_TAGS = {"td", "th", "dd"}
VOID_TAGS = {"br", "img", "hr", "input", "meta", "link", "area", "base", "col", "embed", "source", "track", "wbr"}
# Inline styles that hide text from a reader but not from a model. Whitespace and CSS comments are removed first, so
# "display:\tnone" and "display:/**/none" count. Text too small or faint to read, and text the color of its own
# background, are judged in _unreadable, since those take numbers and colors rather than one fixed spelling.
# Each is matched without reaching across the style, so a huge one is read in time.
HIDING_STYLE = re.compile(
    r"display:none|visibility:(?:hidden|collapse)|(?:^|;)color:transparent"
    r"|clip(?:-path)?:(?:rect\(0|inset\(50%)|text-indent:-\d{3,}|(?:left|top):-\d{4,}"
)
# A box of no height or width hides its text when what overflows it is hidden, whichever is written first.
ZERO_SIZE = re.compile(r"(?:height|width):0(?:px)?(?![.\d])")
# Shrunk to nothing, read within the one declaration.
SCALED_AWAY = re.compile(r"scale(?:x|y|3d)?\((?:0|0?\.0+)[,)]")
# Below these no one reads the text, though a model still does. font-size:0.9em and opacity:0.5 stay visible.
TINY_FONT = {"px": 2, "pt": 1.5, "em": 0.15, "rem": 0.15, "%": 15}
FAINT_OPACITY = 0.05
# Colors written by name that a hiding trick uses most, as the hex they stand for.
NAMED_COLORS = {"white": "#ffffff", "black": "#000000"}


def strip_invisible(text: str) -> str:
    """Remove format characters: zero-width spaces and joiners, direction overrides, and the Unicode tag block that
    can spell out a whole instruction no reader sees. And half an emoji, as JSON carries one a site cut its text in the
    middle of, which nothing can save or print."""
    return text if text.isascii() else "".join(ch for ch in text if unicodedata.category(ch) not in ("Cf", "Cs"))


def savable(ident: str) -> str:
    """A posting's id as its board writes it, but for half an emoji. Nothing else goes, or a job kept under it would be lost."""
    return ident.encode("utf-8", "ignore").decode()


def plain_text(text: str) -> str:
    """A board's own plain-text field, held to the same rule as text taken from its HTML."""
    return strip_invisible(text or "").strip()


@dataclass
class Posting:
    source_key: str
    source_id: str
    company: str
    title: str
    location: str = ""
    workplace: str = ""
    url: str = ""
    description: str = ""
    comp: str = ""
    posted_at: str | None = None

    def __post_init__(self):
        # Every field a board fills in goes into Claude's prompts or the database, so they're all held to one rule, here,
        # whichever board it came from: no instruction spelled in characters the dashboard never shows (#819).
        for name in ("company", "title", "location", "workplace", "url", "description", "comp"):
            setattr(self, name, strip_invisible(getattr(self, name) or ""))
        self.source_id = savable(self.source_id)
        if isinstance(self.posted_at, str):
            self.posted_at = strip_invisible(self.posted_at)
        self.workplace = score.workplace_kind(self.workplace)


class _Text(HTMLParser):
    """Visible text only, so text hidden in a posting's markup never reaches Claude."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden_stack = []

    @staticmethod
    def _is_hidden(tag, attrs):
        if tag in ("script", "style", "noscript", "template", "head"):
            return True
        attr = dict(attrs)
        if "hidden" in attr or attr.get("aria-hidden") == "true":
            return True
        # An old <font color="white"> is white on a posting's white page.
        if tag == "font" and _color(attr.get("color") or "") == NAMED_COLORS["white"]:
            return True
        style = _without_comments(re.sub(r"\s+", "", attr.get("style") or "")).lower()
        return HIDING_STYLE.search(style) is not None or _shrunk(style) or _unreadable(style)

    def handle_starttag(self, tag, attrs):
        if tag in VOID_TAGS:
            if tag in ("br", "hr") and not self.hidden_stack:
                self.parts.append("\n")
            return
        if self.hidden_stack or self._is_hidden(tag, attrs):
            self.hidden_stack.append(tag)
            return
        if tag in BLOCK_TAGS or tag == "dt":
            self.parts.append("\n")
        elif tag in CELL_TAGS:
            self.parts.append(" ")
        if tag == "li":
            self.parts.append("- ")

    def handle_endtag(self, tag):
        if self.hidden_stack:
            if tag in self.hidden_stack:
                while self.hidden_stack.pop() != tag:
                    pass
            return
        if tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden_stack:
            self.parts.append(data)


def _without_comments(style: str) -> str:
    """A style with its CSS comments taken out, in one pass however many there are. One never closed is left in, so
    whatever follows it is still judged."""
    kept, at = [], 0
    while (start := style.find("/*", at)) >= 0:
        end = style.find("*/", start + 2)
        if end < 0:
            break
        kept.append(style[at:start])
        at = end + 2
    kept.append(style[at:])
    return "".join(kept)


def _shrunk(style: str) -> bool:
    """Whether a style shrinks its text to nothing: a box of no size with its overflow hidden, or scaled to zero."""
    if "overflow:hidden" in style and ZERO_SIZE.search(style):
        return True
    return any(SCALED_AWAY.search(declaration) for declaration in style.split(";") if "transform:" in declaration)


def _color(value: str) -> str:
    """A CSS color as lowercase six-digit hex, or the value as written if it's some other form."""
    value = value.strip().lower().removesuffix("!important")
    value = NAMED_COLORS.get(value, value)
    if re.fullmatch(r"#[0-9a-f]{3}", value):
        return "#" + "".join(ch * 2 for ch in value[1:])
    rgb = re.fullmatch(r"rgba?\((\d+),(\d+),(\d+)(?:,[\d.]+)?\)", value.replace(" ", ""))
    if rgb:
        return "#" + "".join(f"{min(int(part), 255):02x}" for part in rgb.groups())
    return value


def _number(value: str) -> tuple[float, str] | None:
    """A CSS number and its unit, such as (0.01, "px") from "0.01px" or (0.0, "") from ".0"."""
    found = re.fullmatch(r"(\d*\.?\d+)([a-z%]*)", value.removesuffix("!important"))
    return (float(found[1]), found[2]) if found else None


def _unreadable(style: str) -> bool:
    """Whether an inline style, with its spaces taken out, leaves its text too small or faint to read, or the color of
    its own background."""
    rules = dict(part.split(":", 1) for part in style.split(";") if ":" in part)
    size = _number(rules.get("font-size", ""))
    if size and (size[0] == 0 or size[0] < TINY_FONT.get(size[1], 0)):
        return True
    opacity = _number(rules.get("opacity", ""))
    if opacity and opacity[0] / (100 if opacity[1] == "%" else 1) <= FAINT_OPACITY:
        return True
    color = _color(rules.get("color", ""))
    background = _color(rules.get("background-color") or rules.get("background") or "")
    return bool(color) and color == background


def html_to_text(markup: str, escaped: bool = False) -> str:
    """The visible text of a posting's HTML. `escaped` is for a board that sends its HTML escaped, as Greenhouse does:
    only then is it unescaped first. Unescaping real HTML would turn text such as "&lt;/div&gt;" into tags, and let
    text hidden inside an element out of it."""
    if not markup:
        return ""
    parser = _Text()
    parser.feed(html.unescape(markup) if escaped else markup)
    parser.close()
    text = strip_invisible("".join(parser.parts))
    text = re.sub(r"[ \t\xa0]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _level_words(text: str) -> set[str]:
    words = {LEVEL_ALIASES.get(word, word) for word in re.findall(r"[a-z]+", text.lower())}
    return words & LEVEL_WORDS


def _figure(digits: str, scale: str) -> float:
    """A figure as written in a range: "8,000", "60.000" or "55.000,00" (thousands with dots), "45.50" or "150" with k
    after it."""
    digits = re.sub(r"['’ \u202f\xa0]", "", digits)
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?", digits):
        digits = digits.replace(".", "").replace(",", ".")
    try:
        return float(digits.replace(",", "")) * (1000 if scale else 1)
    except ValueError:
        return 0.0


def _unsaid_period(words: str) -> bool:
    """Whether a range is a few thousand with no period written, as "$2,000 - $5,000": a bonus, an allowance, or a
    month's pay that says so elsewhere. pay.parse would take it for a year's pay, and a job for one paying too little to
    bother with. An hourly rate, "$45 - $60", and a year's pay, "$90,000 - $120,000", are read as ever."""
    if _PERIOD.search(words):
        return False
    found = _AMOUNTS.findall(words)
    # "$150 - $200k" is thousands at both ends, as pay.parse reads it.
    thousands = any(scale for _digits, scale in found)
    figures = [_figure(digits, scale or ("k" if thousands and "," not in digits else "")) for digits, scale in found]
    return len(figures) >= 2 and min(figures) < 10_000 and max(figures) >= 500


# Every place but the ones named: "all other locations", "outside California", which is no name of a place it's for.
_ELSEWHERE = re.compile(r"\b(?:(?:all|any|every) other|other (?:us |u\.s\. )?(?:locations?|states?|areas?|cities|regions?|markets?)|rest of|elsewhere|outside|"
                        r"except|excluding|other than|not in)\b", re.I)
_US_SAID = re.compile(r"\b(?:United States|USA?)\b|\bU\.S\.")
_STATE_IN = re.compile("|".join((rf"\b(?:{'|'.join(sorted(score.US_STATES.values(), key=len, reverse=True))})\b", rf"\b(?:{'|'.join(score.US_STATES)})\b")))
_COUNTRY_IN = re.compile(rf"\b(?:{'|'.join(map(re.escape, sorted(score.COUNTRIES, key=len, reverse=True)))})\b")
_STATE_CODES = {name: code for code, name in score.US_STATES.items()}
_GOES_ON = re.compile(r"[,;.)]\s+(?:and |or |it is |it['’]s )?$", re.I)
# What a range is set out under, and the name after it: "San Francisco Bay Area: $150,000 - $180,000", "$150,000 - $180,000 in Austin".
_NAMED = re.compile(r"([^\W\d_][^:]{0,60}):\s*$")
_IN_NAMED = re.compile(r"^\s*,?\s*(?:\(|in\s+(?:the\s+)?)([A-Z][^,;()]{1,60})")
# A number in one is a level's, "Level 4", unless it's a zone's.
_NO_PLACE = re.compile(rf"^(?!.*\b(?:zone|tier|region|area|geo\w*)\b).*\d|{_PAY_WORDS.pattern}|{_BASE.pattern}", re.I)
# What leads from a range to the place it's for: "$70,000 - $80,000 in Texas", "(Texas)", "for candidates in Texas".
_FOR_PLACE = re.compile(r"\s*,?\s*(?:\(|[-–—:]\s|(?:in|for|within|if|when|at|based|located)\b)", re.I)


def _places_in(words: str) -> frozenset[str]:
    """The states, by their codes, and countries that words about a range name."""
    if _ELSEWHERE.search(words):
        return frozenset({"elsewhere"})
    words = re.sub(r"\bWashington,? D\.?C\b\.?", "DC", words)
    return frozenset([*(_STATE_CODES.get(said, said) for said in _STATE_IN.findall(words)), *_COUNTRY_IN.findall(words),
                      *(["US"] if _US_SAID.search(words) else [])])


def _goes_on(label: str) -> bool:
    """Whether the words between two ranges only join them: a comma, or the place the first is for, as in "$70,000 -
    $80,000 in Texas and $95,000 - $115,000 in Wisconsin"."""
    return bool(_GOES_ON.search(label) or (_FOR_PLACE.match(label) and (_places_in(label) or _IN_NAMED.match(label)) and not re.search(r"[.;:\n]", label)))


def _for_place(kept: list[tuple[str, str, re.Match[str]]], text: str, place: str, title: str) -> str:
    """The pay for a posting's own place, where the ranges are for places, as "$70,000 - $80,000 in Texas; $95,000 - $115,000
    in Wisconsin" are. Where none is said to be for it, the lowest of them to the highest, never the first: a range whose
    place Pyrite doesn't know, as in "San Francisco Bay Area: $150,000 - $180,000", may be yours or not. "" where they
    aren't for different places, or one names a level or a job."""
    if len(kept) < 2:
        return ""
    before, after = [], []
    for _words, label, match in kept:
        before.append(re.split(r"[;\n]|\.\s", label)[-1])
        rest = re.split(r"[;\n]|\.\s|\.$", text[match.end():match.end() + 200])[0]
        following = COMP.search(rest)
        after.append(rest[:following.start()] if following else rest)
    if any(_level_words(words) for words in (*before, *after)):
        return ""
    towns = [town for town, _state in nearby.towns(place)] + list(nearby.towns_alone(place))
    own_town = re.compile(rf"\b(?:{'|'.join(map(re.escape, towns))})\b", re.I) if towns else None
    for said, leads in ((after, True), (before, False)):
        named = [_places_in(words) | ({"your town"} if own_town and own_town.search(words) and not _ELSEWHERE.search(words) else set())
                 for words in said]
        if leads:
            named = [places if _FOR_PLACE.match(words) else frozenset() for places, words in zip(named, said, strict=True)]
        # A name Pyrite doesn't know as a place, as "Zone 1:" or "in Austin", counts as one where every range has its own.
        names = [found[1].strip().lower() if (found := (_IN_NAMED if leads else _NAMED).search(words)) else "" for words in said]
        ours = {word for word in re.findall(r"[^\W\d_]{3,}", title.lower())} - {"and", "for", "the"}
        others = len(set(names)) == len(names) and not any(not name or _NO_PLACE.search(name) or ours & set(re.findall(r"\w+", name)) for name in names)
        if (any(named) or others) and len(set(zip(named, names, strict=True))) > 1:
            break
    else:
        return ""
    own = _places_in(place)
    ways = ({"your town"}, own - {"US"}, {"US"} if own & set(score.US_STATES) or "US" in own else set())
    fits = next((ranges for way in ways if (ranges := [words for (words, *_), places in zip(kept, named, strict=True) if places & way])), None)
    return _spanning(fits or [words for words, *_ in kept])


def _spanning(ranges: list[str]) -> str:
    """The lowest of several ranges to the highest, or "" where they aren't of one currency and period."""
    if len(ranges) == 1:
        return ranges[0]
    read = [(found, words) for words in ranges if (found := pay.parse(words))]
    if len(read) < len(ranges) or len({found.currency for found, _ in read}) > 1:
        return ""
    least, most = min(read, key=lambda one: one[0].low), max(read, key=lambda one: one[0].high)
    ends = [re.split(r"\s*(?:-|–|—|\bto\b)\s*", words, maxsplit=1) for words in (least[1], most[1])]
    said = f"{ends[0][0]} - {ends[1][-1]}"
    return said if pay.parse(said) == pay.Range(least[0].low, most[0].high, least[0].currency) else ""


def find_comp(text: str, title: str = "", place: str = "", by_place: bool = True) -> str:
    """The pay range in a posting's text. Where it lists a band per level ("Senior: $141,380 - $194,390", then
    "Staff: $163,270 - $224,500"), the band whose label names the title's level. Where each range is for a place, the one for
    `place`, the posting's own (_for_place), unless `by_place` is off. Else the first range."""
    text = pay.said_once(text or "")
    found = list(COMP.finditer(text))
    labels = []
    for i, match in enumerate(found):
        # A band's label is what comes before it on its line, back to the band before it.
        start = max(text.rfind("\n", 0, match.start()) + 1, found[i - 1].end() if i else 0)
        labels.append(text[start:match.start()])
    def other_pay(match, label: str) -> bool:
        """A sign-on bonus or a stipend, named right after the range or in its own clause before it."""
        clause = re.split(r"[,;.]\s", label)[-1]
        return bool(_NOT_BASE.match(text[match.end():match.end() + 20].lstrip(" :-–—("))
                    or (_NOT_BASE.search(clause) and not _BASE.search(clause)))

    def written(match, label: str) -> str:
        """The range as pay.parse should read it: "between $132,000 and $198,000" as the range it is, and a period
        written as a label before it, as "Monthly salary: $8,000 - $10,000", written after it."""
        words = re.sub(r"\s+", " ", match.group(0)).strip()
        words = re.sub(r"^between\s+(.*?)\s+and\s+", r"\1 - ", words, flags=re.I)
        said = None if _PERIOD.search(words) else _PERIOD_LABEL.search(label[-60:])
        if said:
            words += f" per {_LABEL_UNIT[(said[1] or said[2]).lower()]}"
        return words

    def labelled(match, label: str) -> bool:
        """Whether words for pay name the range: in its own clause before it, in the rest of its sentence after it, or,
        when it starts its line, in a short heading on the line above."""
        clause = re.split(r"[,;.]\s", label)[-1]
        after = re.split(r"[,;\n]|\.\s|\.$", text[match.end():match.end() + 60])[0]
        if _PAY_WORDS.search(clause) or _PAY_WORDS.search(after):
            return True
        if clause.strip(" \t-*•"):
            return False
        end = text.rfind("\n", 0, match.start())
        for _ in range(3):  # Past a blank line or two, as a heading's markup leaves them.
            if end <= 0:
                return False
            start = text.rfind("\n", 0, end) + 1
            above = text[start:end]
            if above.strip():
                return len(above.split()) <= 6 and _PAY_WORDS.search(above) is not None
            end = start - 1
        return False

    def in_prose(label: str) -> bool:
        """Whether a range sits in a sentence, as "You will manage $250,000 - $400,000 in spend", rather than on a line
        of its own, after a short label, or after words that hint at pay."""
        clause = re.split(r"[,;.]\s", label)[-1]
        return bool(clause.strip(" \t-*•")) and not _SHORT_LABEL.fullmatch(clause) and not _PAY_HINT.search(clause)

    def business(match, label: str, words: str) -> bool:
        """Revenue, a budget, spend or funding rather than pay, by the words around it or a size no pay reaches. Words for
        pay near it, or a rate by the hour or day, make it pay whatever else is said."""
        if _MILLIONS.match(text[match.end():match.end() + 10]):
            return True
        read = pay.parse(words)
        if read and read.implausible:
            return True
        if _RATE.search(words) or labelled(match, label):
            return False
        clause = re.split(r"[,;.]\s", label)[-1]
        after = text[match.end():match.end() + 60]
        return bool(_BUSINESS_AFTER.match(after) or _BUSINESS_LATER.match(re.split(r"[;\n]|\.\s|\.$", after)[0])
                    or _BUSINESS_BEFORE.search(clause))

    kept = [(words, label, match) for match, label in zip(found, labels, strict=True)
            if not other_pay(match, label) and not _unsaid_period(words := written(match, label))
            and not business(match, label, words)]
    # A range named as pay, or set apart on its own line or after a short label, wins over one in the middle of a
    # sentence about something else, which is more often a project's size or a sum to look after than the pay.
    plain = [(words, label, match) for words, label, match in kept if labelled(match, label) or not in_prose(label)]
    # One that only goes on from it, as in "$70,000 - $80,000 in Texas, and $95,000 - $115,000 in Iowa", is pay too.
    at = {match: i for i, match in enumerate(found)}
    named = {at[match] for _words, _label, match in plain}
    placed: list[tuple[str, str, re.Match[str]]] = []
    for one in kept:
        if at[one[2]] in named or (placed and at[one[2]] == at[placed[-1][2]] + 1 and _goes_on(one[1])):
            placed.append(one)
    kept = plain or kept
    if not kept:
        return ""
    wanted = _level_words(title)
    fits = [(len(_level_words(label) & wanted), -len(_level_words(label) - wanted)) for _, label, _ in kept]
    # max keeps the first of equals. With no label naming the title's level, the first range, as it always was.
    best = max(range(len(kept)), key=fits.__getitem__)
    return kept[best][0] if fits[best][0] else (by_place and _for_place(placed, text, place, title)) or kept[0][0]


# A remote job's place that names no place. "Anywhere", "Worldwide" and "Distributed" aren't here, since they say the job is
# open past any one country.
_BARE_REMOTE = re.compile(
    r"(?:remote(?:ly)?|fully|100\s?%|wfh|virtual(?:ly)?|work(?:ing)?|from|at|home|office|based|tele-?(?:work|commut)\w*"
    r"|[\s\-–(),:/])+", re.I)
# The US as boards name it, and the places its codes give a code of their own.
_US = re.compile(r"(?:US|USA|U\.S\.(?:A\.)?|United States(?: of America)?|America|PR|GU|VI|AS|MP|UM|Puerto Rico|Guam)", re.I)


def country_named(said: Any) -> str:
    """A country as a board gives it, by its code or its name, as a place is written: "India" for "IN". "" for the US, for
    none, and for anything that can't be one."""
    said = " ".join(strip_invisible(str((said.get("descriptor") or said.get("name")) if isinstance(said, dict) else said or "")).split())
    if not said or _US.fullmatch(said) or not re.fullmatch(r"[^\W\d_][^\d_|;()\n]{1,59}", said):
        return ""
    if len(said) == 2:
        return score.country_of(said.upper()) or said.upper()
    return score.country_of(said) or said


def remote_in(location: str, workplace: str, country: Any) -> str:
    """The place of a remote job that names none, with the country its board files it under: "Remote (India)". Left as it is where
    the place names one, or the country is the US. It's there to be seen: it never leaves a job out, since boards file a job open
    in several countries under one of them, and only `score.evaluate` weighs it (`score.with_country`)."""
    named = country_named(country)
    remote = score.workplace_kind(workplace) == "remote" or score.REMOTE.search(location) is not None
    if not named or not remote or not all(_BARE_REMOTE.fullmatch(place) for place in location.split("|") if place.strip()):
        return location
    return score.with_country(location.strip() or "Remote", named)


def _request_bytes(url: str, payload: dict[str, Any] | None = None, retries: int = 3,
                   accept: str = "application/json") -> bytes:
    """A board's answer, unzipped, retried while the board is busy or the connection drops."""
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"Accept": accept}
    if data:
        headers["Content-Type"] = "application/json"
    for attempt in range(retries + 1):
        try:
            return net.fetch(url, max_bytes=MAX_FEED_BYTES, timeout=TIMEOUT, data=data, headers=headers).body
        except (net.TooLarge, net.TooSlow):
            raise  # Asking again would only read it again, and wait as long.
        except urllib.error.HTTPError as err:
            if err.code not in (429, 500, 502, 503, 504) or attempt == retries:
                raise
            err.close()  # It holds the response open, and the retry won't read it.
        except (OSError, http.client.HTTPException):
            # A refused, reset or half-finished connection, not only a failed lookup.
            if attempt == retries:
                raise
        time.sleep(2 * (attempt + 1))
    raise RuntimeError("unreachable")


def _request(url: str, payload: dict[str, Any] | None = None, retries: int = 3) -> dict[str, Any] | list[Any]:
    return cast(dict[str, Any] | list[Any], json.loads(_request_bytes(url, payload, retries)))


def _xml(url: str) -> ET.Element:
    """A board's XML feed. It's read as UTF-8 text, whatever its first line says, so no other encoding can hide what
    follows from the check below. One that declares a document type or its own entities is refused unread: a few lines
    of them can expand to gigabytes, and no job feed needs them. ElementTree never fetches anything a feed names."""
    try:
        text = _request_bytes(url, accept="application/xml, application/rss+xml, text/xml").decode("utf-8-sig")
    except UnicodeDecodeError as err:
        raise ValueError(f"The feed at {url} isn't UTF-8, which Pyrite reads.") from err
    _refuse_declarations(text, url)
    return ET.fromstring(text)  # noqa: S314  Refused above: what defusedxml refuses, entities and a DTD.


def _refuse_declarations(text: str, url: str) -> None:
    """Raise ValueError if a feed declares a document type or entities. Expat reports a real declaration, never one
    quoted inside a posting's text, so one posting that mentions <!DOCTYPE html> can't fail its whole board."""
    def refuse(*_: Any) -> None:
        raise ValueError(f"The feed at {url} declares its own entities, which Pyrite doesn't read.")

    def doctype(name: str, *_: Any) -> None:
        if name.lower() == "html":
            raise ValueError(f"{url} answered with a web page, not a job feed. Check the board's address against the "
                             "company's careers page.")
        refuse()

    check = expat.ParserCreate()
    check.StartDoctypeDeclHandler = doctype
    check.EntityDeclHandler = refuse
    try:
        check.Parse(text, True)
    except expat.ExpatError as err:
        raise ValueError(f"The feed at {url} isn't well-formed XML: {err}") from err


def _local(tag: str) -> str:
    """An XML tag's name without its namespace, as location for {https://teamtailor.com/locations}location."""
    return tag.rsplit("}", 1)[-1]


def _child_text(element: ET.Element, name: str) -> str:
    """The text of an element's first child called `name`, in any namespace, or ""."""
    for child in element:
        if _local(child.tag) == name:
            return (child.text or "").strip()
    return ""


class Listing(list[Posting]):
    """A board's postings. `complete` is false when the board listed more than Pyrite reads in one go, so a posting it
    didn't list may still be up and isn't taken as closed. `unread` has the ones it sent with a part missing or of the wrong
    kind, each by its id and title, or "" where that's what is missing."""

    def __init__(self, postings: Iterable[Posting] = (), complete: bool = True, unread: Iterable[tuple[str, str]] = ()):
        super().__init__(postings)
        self.complete, self.unread = complete, list(unread)


def _each(rows: Iterable[Any], read: Callable[[Any], Posting | None], ident: str = "id", title: str = "title",
          so_far: Collection[Posting] = ()) -> Listing:
    """The postings `read` makes of a board's rows, or None for one to pass over. One it can't read, as with a null where a
    list goes, is noted and the rest are read. A board where that's every one, of these and those read `so_far`, fails, as one that
    answers something else does."""
    postings, unread, error = [], [], None
    for row in rows:
        try:
            if posting := read(row):
                postings.append(posting)
        except (TypeError, ValueError, AttributeError, LookupError, ArithmeticError, OSError) as err:
            of = row if isinstance(row, dict) else {}
            unread.append((str(of.get(ident) or ""), str(of.get(title) or "")))
            error = error or err
    if error and not postings and not so_far:
        raise error
    return Listing(postings, unread=unread)


# How many pages of a paged listing are read, at 100 postings a page. A board with more stops there, read short.
MAX_PAGES = 20


def _text(value: Any) -> str:
    """A field a board may send as null, as text."""
    return str(value or "").strip()


def fetch_greenhouse(board: str, company: str) -> list[Posting]:
    """The light listing. Descriptions come from greenhouse_detail, for candidates only."""
    key = f"greenhouse:{board}"
    data = cast(dict[str, Any], _request(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs"))
    # A posting with no id can't be followed from one check to the next, so it's passed over.
    return _each(data.get("jobs") or [], lambda job: Posting(
        key, str(job["id"]), company, _text(job.get("title")), (job.get("location") or {}).get("name", ""), "",
        job.get("absolute_url", ""), "", "", job.get("first_published") or job.get("updated_at")) if job.get("id") else None)


def greenhouse_detail(board: str, company: str, job_id: str) -> Posting:
    job = cast(dict[str, Any], _request(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{job_id}", retries=1))
    # Greenhouse sends the description's HTML escaped, as "&lt;p&gt;".
    description = html_to_text(job.get("content", ""), escaped=True)
    title = _text(job.get("title"))
    location = (job.get("location") or {}).get("name", "")
    return Posting(
        f"greenhouse:{board}", str(job.get("id") or job_id), company, title, location, "", job.get("absolute_url", ""),
        description, find_comp(description, title, location), job.get("first_published") or job.get("updated_at"),
    )


def _lever_pay(salary: dict[str, Any]) -> str:
    """Lever's salaryRange as text pay.parse reads, keeping its currency and how often it's paid, as
    {"currency": "CAD", "interval": "per-hour-wage", "min": 40, "max": 50}."""
    if not (salary.get("min") and salary.get("max")):
        return ""
    interval = str(salary.get("interval") or "").lower()
    per = next((word for word in ("hour", "day", "week", "month") if word in interval), "year")
    currency = str(salary.get("currency") or "USD").upper()
    sign = _SIGNS.get(currency)
    if sign:
        return f"{sign}{salary['min']:,} - {sign}{salary['max']:,} {currency} per {per}"
    # Pay in a currency Pyrite doesn't know is left unread, never taken for dollars.
    return f"{currency} {salary['min']:,} - {salary['max']:,} per {per}" if currency in pay.CODES else ""


def fetch_lever(board: str, company: str, eu: bool = False) -> list[Posting]:
    """A Lever board's postings. `eu` reads a board on Lever's EU site, jobs.eu.lever.co, from its own feed."""
    key = f"lever:{board}"
    host = "api.eu.lever.co" if eu else "api.lever.co"
    data = cast(list[dict[str, Any]], _request(f"https://{host}/v0/postings/{board}?mode=json"))

    def read(job: dict[str, Any]) -> Posting | None:
        if not job.get("id"):
            return None
        categories = job.get("categories") or {}
        places = categories.get("allLocations") or [categories.get("location", "")]
        sections = "\n".join(
            f"{plain_text(section.get('text', ''))}\n{html_to_text(section.get('content', ''))}"
            for section in job.get("lists") or []
        )
        description = "\n".join(filter(None, [
            # The HTML first: only there can text hidden with CSS be told apart and dropped.
            html_to_text(job.get("description", "")) or plain_text(job.get("descriptionPlain", "")),
            sections,
            html_to_text(job.get("additional", "")) or plain_text(job.get("additionalPlain", "")),
        ]))
        comp = _lever_pay(job.get("salaryRange") or {})
        created = job.get("createdAt")
        posted = datetime.fromtimestamp(created / 1000, UTC).isoformat() if created else None
        title = _text(job.get("text"))
        workplace = job.get("workplaceType", "") or ""
        location = remote_in(" | ".join(filter(None, places)), workplace, job.get("country"))
        return Posting(
            key, str(job["id"]), company, title, location, workplace, job.get("hostedUrl", ""), description,
            comp or find_comp(description, title, location), posted,
        )
    return _each(data, read, title="text")


def fetch_ashby(board: str, company: str) -> list[Posting]:
    key = f"ashby:{board}"
    # A board's name may hold a space or other punctuation, so it's percent-encoded whole, slashes too.
    path = urllib.parse.quote(board, safe="")
    data = cast(dict[str, Any], _request(f"https://api.ashbyhq.com/posting-api/job-board/{path}?includeCompensation=true"))

    def read(job: dict[str, Any]) -> Posting | None:
        if job.get("isListed") is False or not (job.get("id") or job.get("jobUrl")):
            return None
        places = [job.get("location", "")] + [
            place.get("location", "") for place in job.get("secondaryLocations") or []
        ]
        address = ((job.get("address") or {}).get("postalAddress") or {}).get("addressCountry", "")
        # The address is the first office's, so its country goes with that and says nothing of the others.
        if address and address not in (places[0] or ""):
            places[0] = f"{places[0]} ({address})" if places[0] else address
        location = " | ".join(filter(None, places))
        # isRemote is also true on hybrid roles, so workplaceType decides when it's present.
        workplace = job.get("workplaceType") or ("remote" if job.get("isRemote") else "")
        description = html_to_text(job.get("descriptionHtml", "")) or plain_text(job.get("descriptionPlain", ""))
        title = _text(job.get("title"))
        # "Offers Equity" alone says nothing of the pay the text may give.
        comp = (job.get("compensation") or {}).get("compensationTierSummary") or ""
        comp = comp if pay.parse(comp) else find_comp(description, title, location) or comp
        return Posting(
            key, job.get("id") or job["jobUrl"], company, title, location, workplace.lower(),
            job.get("jobUrl", ""), description, comp, job.get("publishedAt"),
        )
    return _each(data.get("jobs") or [], read)


_FIRST_COUNTRY = re.compile(r"([^|]*?) \(([^()|]+)\)((?: \| [^|]+)+)")


def ashby_place_was(location: str) -> str:
    """An Ashby job's place as older versions wrote it, with the first office's country after the last one, as "London |
    Madison (United Kingdom)", unless another named it, or "" for one they wrote the same."""
    found = _FIRST_COUNTRY.fullmatch(location)
    if not found:
        return ""
    return f"{found[1]}{found[3]}" + ("" if found[2] in found[1] + found[3] else f" ({found[2]})")


def workday_tenant(ident: str) -> str:
    """The tenant in a Workday board's key under [watch.workday]: "contoso", a company's first site, or "contoso/Campus",
    another of its sites, by name."""
    return ident.partition("/")[0]


def workday_spec(ident: str, spec: dict[str, Any]) -> dict[str, Any]:
    """A [watch.workday] entry with what its key says: the board it is, and the tenant its address needs."""
    return {**spec, "board": ident, "tenant": workday_tenant(ident)}


def workday_base(spec: dict[str, Any]) -> tuple[str, str]:
    host = f"{spec['tenant']}.{spec['wd']}.myworkdayjobs.com"
    return (
        f"https://{host}/wday/cxs/{spec['tenant']}/{spec['site']}",
        f"https://{host}/en-US/{spec['site']}",
    )


def workday_detail(spec: dict[str, Any], company: str, path: str) -> Posting:
    api, site = workday_base(spec)
    info = cast(dict[str, Any], _request(f"{api}{path}", retries=1))["jobPostingInfo"]
    places = [info.get("location", "")] + (info.get("additionalLocations") or [])
    description = html_to_text(info.get("jobDescription", ""))
    workplace = (info.get("remoteType") or "").lower()
    location = remote_in(" | ".join(filter(None, places)), workplace, info.get("country"))
    return Posting(
        f"workday:{spec.get('board') or spec['tenant']}", path, company, info.get("title", "").strip(), location, workplace,
        info.get("externalUrl") or f"{site}{path}", description, find_comp(description, info.get("title", ""), location),
        info.get("startDate"),
    )


def workday_search(spec: dict[str, Any], queries: list[str], max_pages: int) -> dict[str, dict[str, Any]]:
    """Search one Workday site. Returns {external path: summary}."""
    api, _ = workday_base(spec)
    found: dict[str, dict[str, Any]] = {}
    for query in queries:
        for page in range(max_pages):
            data = cast(dict[str, Any], _request(f"{api}/jobs", {
                "limit": 20, "offset": page * 20, "searchText": query, "appliedFacets": {},
            }))
            jobs = data.get("jobPostings") or []
            for job in jobs:
                if isinstance(job, dict) and job.get("externalPath"):
                    found[job["externalPath"]] = job
            if len(jobs) < 20:
                break
    return found


# How many pages of the jobs in your area are read from one Workday site, at 20 postings a page.
WORKDAY_NEAR_PAGES = 20


def _workday_places(facets: Any) -> list[tuple[str, list[tuple[str, str]]]]:
    """The lists of places a Workday site filters by, each as the name it's filtered under and its (place, id) pairs. They
    come nested in a group with the countries and regions, or by themselves, and the plain list of places comes first."""
    found: list[tuple[str, list[tuple[str, str]]]] = []
    for facet in facets if isinstance(facets, list) else []:
        values = facet.get("values") if isinstance(facet, dict) else None
        if not isinstance(values, list):
            continue
        found += _workday_places(values)
        name = facet.get("facetParameter")
        places = [(value["descriptor"], value["id"]) for value in values if isinstance(value, dict)
                  and isinstance(value.get("descriptor"), str) and isinstance(value.get("id"), str)]
        if isinstance(name, str) and "location" in name.lower() and places:
            found.append((name, places))
    return sorted(found, key=lambda each: each[0] != "locations")


def workday_near(spec: dict[str, Any], wanted: Callable[[str], bool], max_pages: int = WORKDAY_NEAR_PAGES,
                 deadline: float = float("inf")) -> tuple[dict[str, dict[str, Any]], bool]:
    """Every posting at the places `wanted` takes, by the site's own list of places, as workday_search gives them, and
    whether that's all of them. It's False when a page couldn't be read, there were more than `max_pages`, or `deadline`
    went by, and what was read still counts, as the searches do. A site that lists no such place costs one request, and
    one that won't filter by place has nothing more to give."""
    api, _ = workday_base(spec)
    found: dict[str, dict[str, Any]] = {}
    applied: dict[str, list[str]] = {}
    for page in range(-1, max_pages):  # The first request is for the list of places.
        if net.clock() > deadline:
            return found, False
        try:
            answer = cast(dict[str, Any], _request(f"{api}/jobs", {"limit": 20, "offset": max(page, 0) * 20, "searchText": "",
                                                                   "appliedFacets": applied}))
        except urllib.error.HTTPError as err:
            err.close()
            return found, bool(applied) and err.code in (400, 422)
        except (OSError, http.client.HTTPException, ValueError):
            return found, False
        if page < 0:
            applied = next(({name: ids} for name, places in _workday_places(answer.get("facets"))
                            if (ids := [ident for place, ident in places if wanted(place)])), {})
            if not applied:
                return found, True
            continue
        jobs = answer.get("jobPostings") or []
        found.update({job["externalPath"]: job for job in jobs if isinstance(job, dict) and job.get("externalPath")})
        if len(jobs) < 20:
            return found, True
    return found, False


def workday_posted_date(text: str | None, today: date) -> str | None:
    """Workday lists say "Posted 3 Days Ago". "Posted 30+ Days Ago" isn't a date, so that gives nothing."""
    text = (text or "").lower()
    if "+" in text:
        return None
    if "today" in text:
        days = 0
    elif "yesterday" in text:
        days = 1
    else:
        match = re.search(r"(\d+)\s+day", text)
        if not match:
            return None
        days = int(match.group(1))
    return (today - timedelta(days=days)).isoformat()


# What Workday's own JSON calls a posting that was taken down, sent with a 403. Its page then says it doesn't exist.
WORKDAY_TAKEN_DOWN = "S22"


def _taken_down(err: urllib.error.HTTPError) -> bool:
    """Whether a 403 is Workday's own answer for a posting taken down, not a block or a sign-in wall, which say nothing
    about the posting."""
    try:
        said = json.loads(err.read(10_000))
    except (OSError, http.client.HTTPException, ValueError):
        return False
    return isinstance(said, dict) and said.get("errorCode") == WORKDAY_TAKEN_DOWN


def is_workday_closed(spec: dict[str, Any], path: str) -> bool | None:
    """True if a posting is gone, False if live, None if we couldn't tell."""
    api, _ = workday_base(spec)
    try:
        info = _request(f"{api}{path}", retries=1)
    except urllib.error.HTTPError as err:
        with err:
            return True if err.code in (404, 410) or (err.code == 403 and _taken_down(err)) else None
    except (OSError, http.client.HTTPException, ValueError):
        return None
    return "jobPostingInfo" not in info if isinstance(info, dict) else None


def _segment(key: str) -> str:
    """A board's key as one path segment of its feed's address, every character but a letter, digit, _ . - or ~ encoded."""
    return urllib.parse.quote(key, safe="", errors="ignore")  # Half an emoji in one posting's id mustn't fail its board.


def _place(*parts: Any) -> str:
    return ", ".join(str(part).strip() for part in parts if part and str(part).strip())


def _sr_location(location: dict[str, Any]) -> str:
    return str(location.get("fullLocation") or "").strip() or _place(
        location.get("city"), location.get("region"), str(location.get("country") or "").upper())


def _sr_workplace(location: dict[str, Any]) -> str:
    return "remote" if location.get("remote") else "hybrid" if location.get("hybrid") else ""


def fetch_smartrecruiters(company_id: str, company: str) -> Listing:
    """The light listing from SmartRecruiters' public Posting API, a page of 100 at a time. Descriptions come from
    smartrecruiters_detail, for candidates only."""
    key = f"smartrecruiters:{company_id}"
    base = f"https://api.smartrecruiters.com/v1/companies/{_segment(company_id)}/postings"
    postings: dict[str, Posting] = {}
    unread: list[tuple[str, str]] = []
    offset = most = unnamed = 0

    def read(job: dict[str, Any]) -> Posting | None:
        if not job.get("id"):
            return None
        location = job.get("location") or {}
        return Posting(
            key, str(job["id"]), company, str(job.get("name") or "").strip(), _sr_location(location), _sr_workplace(location),
            f"https://jobs.smartrecruiters.com/{_segment(company_id)}/{_segment(str(job['id']))}", "", "", job.get("releasedDate"),
        )
    for _ in range(MAX_PAGES):
        data = cast(dict[str, Any], _request(f"{base}?limit=100&offset={offset}"))
        content = data.get("content") or []
        total = data.get("totalFound")
        page = _each(content, read, title="name", so_far=postings.values())
        unread += page.unread
        unnamed += len(content) - len(page)
        for posting in page:
            postings.setdefault(posting.source_id, posting)
        offset += len(content)
        if isinstance(total, int) and not isinstance(total, bool):
            most = max(most, total)
            if offset >= total or not content:
                # The most it said it had is held against the postings read and not the rows, as fetch_oracle does: when the list
                # moves up between two pages, one is never sent. Short of it, none is taken as closed.
                return Listing(postings.values(), complete=len(postings) + unnamed >= most, unread=unread)
        elif len(content) < 100:
            return Listing(postings.values(), unread=unread)
    return Listing(postings.values(), complete=False, unread=unread)


def smartrecruiters_detail(company_id: str, company: str, job_id: str) -> Posting:
    job = cast(dict[str, Any], _request(
        f"https://api.smartrecruiters.com/v1/companies/{_segment(company_id)}/postings/{_segment(job_id)}", retries=1))
    sections = ((job.get("jobAd") or {}).get("sections") or {})
    description = "\n\n".join(filter(None, (
        html_to_text((sections.get(name) or {}).get("text", ""))
        for name in ("companyDescription", "jobDescription", "qualifications", "additionalInformation")
    )))
    location = job.get("location") or {}
    title = str(job.get("name") or "").strip()
    return Posting(
        f"smartrecruiters:{company_id}", str(job["id"]), company, title, _sr_location(location), _sr_workplace(location),
        f"https://jobs.smartrecruiters.com/{_segment(company_id)}/{_segment(str(job['id']))}",
        description, find_comp(description, title, _sr_location(location)), job.get("releasedDate"),
    )


def fetch_recruitee(subdomain: str, company: str) -> list[Posting]:
    """A Recruitee careers site's published offers, from its public Careers Site API."""
    key = f"recruitee:{subdomain}"
    data = cast(dict[str, Any], _request(f"https://{subdomain}.recruitee.com/api/offers/"))

    def read(offer: dict[str, Any]) -> Posting | None:
        if offer.get("status") not in (None, "published") or not offer.get("id"):
            return None
        location = str(offer.get("location") or "").strip() or _place(offer.get("city"), offer.get("country"))
        workplace = "remote" if offer.get("remote") else "hybrid" if offer.get("hybrid") else ""
        description = "\n\n".join(filter(None, (html_to_text(offer.get("description") or ""),
                                                html_to_text(offer.get("requirements") or ""))))
        title = str(offer.get("title") or "").strip()
        location = remote_in(location, workplace, offer.get("country"))
        return Posting(
            key, str(offer["id"]), company, title, location, workplace, str(offer.get("careers_url") or ""),
            description, find_comp(description, title, location), offer.get("published_at") or offer.get("created_at"),
        )
    return _each(data.get("offers") or [], read)


def fetch_personio(subdomain: str, company: str) -> list[Posting]:
    """A Personio careers site's open positions, from the XML feed it publishes for them."""
    key = f"personio:{subdomain}"
    root = _xml(f"https://{subdomain}.jobs.personio.de/xml?language=en")
    postings = []
    for position in root.iter("position"):
        ident = _child_text(position, "id")
        if not ident:
            continue
        offices = [_child_text(position, "office")] + [
            (office.text or "").strip() for extra in position.iter("additionalOffices") for office in extra.iter("office")]
        parts = []
        for section in position.iter("jobDescription"):
            body = html_to_text(_child_text(section, "value"))
            if body:
                parts.append(f"{plain_text(_child_text(section, 'name'))}\n{body}".strip())
        description = "\n\n".join(parts)
        title = _child_text(position, "name")
        location = " | ".join(dict.fromkeys(filter(None, offices)))
        postings.append(Posting(
            key, ident, company, title, location, "",
            f"https://{subdomain}.jobs.personio.de/job/{_segment(ident)}?language=en",
            description, find_comp(description, title, location), _child_text(position, "createdAt") or None,
        ))
    return postings


def _rss_date(text: str) -> str | None:
    try:
        return parsedate_to_datetime(text).isoformat() if text else None
    except (TypeError, ValueError):
        return None


def fetch_teamtailor(subdomain: str, company: str) -> Listing:
    """A Teamtailor careers site's jobs, from the RSS feed it publishes for them, a page at a time until a page brings
    nothing new. That holds whatever size of page the feed sends, and stops if it ignores the offset."""
    key = f"teamtailor:{subdomain}"
    postings: list[Posting] = []
    seen: set[str] = set()
    for _ in range(MAX_PAGES):
        root = _xml(f"https://{subdomain}.teamtailor.com/jobs.rss?per_page=100&offset={len(seen)}")
        before = len(seen)
        for item in root.iter("item"):
            link = _child_text(item, "link")
            ident = _child_text(item, "guid") or link
            if not ident or ident in seen:
                continue
            seen.add(ident)
            places = [_place(_child_text(place, "city"), _child_text(place, "country"))
                      for place in item.iter() if _local(place.tag) == "location"]
            remote = _child_text(item, "remoteStatus").lower()
            workplace = "remote" if remote in ("fully", "remote") else "hybrid" if remote == "hybrid" else ""
            # RSS carries the description's HTML as text, which ElementTree has already unescaped once.
            description = html_to_text(_child_text(item, "description"))
            title = _child_text(item, "title")
            location = " | ".join(dict.fromkeys(filter(None, places)))
            postings.append(Posting(
                key, ident, company, title, location, workplace, link,
                description, find_comp(description, title, location), _rss_date(_child_text(item, "pubDate")),
            ))
        if len(seen) == before:
            return Listing(postings)
    return Listing(postings, complete=False)


def fetch_workable(slug: str, company: str) -> list[Posting]:
    """A Workable account's public jobs, from the listing its careers page widget reads."""
    key = f"workable:{slug}"
    data = cast(dict[str, Any], _request(f"https://apply.workable.com/api/v1/widget/accounts/{_segment(slug)}?details=true"))

    def read(job: dict[str, Any]) -> Posting | None:
        code = str(job.get("shortcode") or "")
        if not code:
            return None
        places = [_place(place.get("city"), place.get("region"), place.get("country"))
                  for place in job.get("locations") or [] if isinstance(place, dict) and not place.get("hidden")]
        location = " | ".join(dict.fromkeys(filter(None, places))) or _place(job.get("city"), job.get("state"), job.get("country"))
        kind = str(job.get("workplace_type") or "").lower().replace("_", "-")
        workplace = kind if kind in ("remote", "hybrid") else "remote" if job.get("telecommuting") else ""
        description = html_to_text(job.get("description") or "")
        title = str(job.get("title") or "").strip()
        return Posting(
            key, code, company, title, location, workplace,
            f"https://apply.workable.com/{_segment(slug)}/j/{_segment(code)}/",
            description, find_comp(description, title, location), job.get("published_on") or job.get("created_at"),
        )
    return _each(data.get("jobs") or [], read, ident="shortcode")


# How many pages of 100 are read from an Oracle board. Its employers are large, so it's more than MAX_PAGES.
ORACLE_PAGES = 50


def _oracle_address(board: str) -> tuple[str, str, str]:
    """Where an Oracle board's listing is read, its careers site, and what its jobs' own addresses start with. `board` is its
    address before .oraclecloud.com and its site, as "acme.fa.us2/CX_1"."""
    host, _, site = board.partition("/")
    base, site = f"https://{host}.oraclecloud.com", _segment(site)
    return f"{base}/hcmRestApi/resources/latest", site, f"{base}/hcmUI/CandidateExperience/en/sites/{site}/job/"


def _oracle_item(answer: Any, what: str) -> dict[str, Any]:
    """The one thing an Oracle answer holds. It answers 200 with nothing in it for a posting that's gone."""
    items = answer.get("items") if isinstance(answer, dict) else None
    if not isinstance(items, list) or not items or not isinstance(items[0], dict):
        raise ValueError(f"Oracle's answer had no {what} in it")
    return items[0]


def _oracle_posting(board: str, company: str, job: dict[str, Any], posted: Any, description: str = "") -> Posting:
    others = [place.get("Name") for place in job.get("secondaryLocations") or [] if isinstance(place, dict)]
    kind = f"{job.get('WorkplaceTypeCode') or ''} {job.get('WorkplaceType') or ''}".lower()
    ident, title = str(job["Id"]), _text(job.get("Title"))
    workplace = next((said for said in ("remote", "hybrid") if said in kind), "")
    location = remote_in(" | ".join(dict.fromkeys(filter(None, map(_text, [job.get("PrimaryLocation"), *others])))), workplace,
                         job.get("PrimaryLocationCountry"))
    return Posting(
        f"oracle:{board}", ident, company, title, location, workplace, _oracle_address(board)[2] + _segment(ident),
        description, find_comp(description, title, location), posted,
    )


def fetch_oracle(board: str, company: str) -> Listing:
    """The light listing of an Oracle Recruiting careers site, newest first, a page of 100 at a time. Descriptions come from
    oracle_detail, for candidates only."""
    api, site, _ = _oracle_address(board)
    postings: dict[str, Posting] = {}
    unread: list[tuple[str, str]] = []
    offset = total = 0
    for _ in range(ORACLE_PAGES):
        found = _oracle_item(_request(
            f"{api}/recruitingCEJobRequisitions?onlyData=true&expand=requisitionList.secondaryLocations&finder=findReqs;"
            f"siteNumber={site},facetsList=NONE,limit=100,offset={offset},sortBy=POSTING_DATES_DESC"), "listing")
        jobs, listed = found.get("requisitionList"), found.get("TotalJobsCount")
        if not isinstance(listed, int) or (jobs is None and listed > offset):
            raise ValueError("Oracle's answer had no list of jobs in it")
        total = max(total, listed)
        page = _each([job for job in jobs or [] if isinstance(job, dict) and job.get("Id")],
                     lambda job: _oracle_posting(board, company, job, job.get("PostedDate")), "Id", "Title", postings.values())
        unread += page.unread
        for posting in page:
            postings.setdefault(posting.source_id, posting)
        offset += len(jobs or [])
        if offset >= total or not jobs:
            break
    # The total is held against the jobs read and not the rows: one that moved a page while it was read is sent twice, and
    # another not at all. A board read short takes nothing it didn't send as closed.
    return Listing(postings.values(), complete=len(postings) + len(unread) >= total, unread=unread)


def oracle_detail(board: str, company: str, job_id: str) -> Posting:
    api, site, _ = _oracle_address(board)
    job = _oracle_item(_request(
        f"{api}/recruitingCEJobRequisitionDetails?expand=all&onlyData=true&finder=ById;"
        f"Id=%22{_segment(job_id)}%22,siteNumber={site}", retries=1), "posting")
    description = "\n\n".join(filter(None, (html_to_text(_text(job.get(part))) for part in (
        "ExternalDescriptionStr", "ExternalResponsibilitiesStr", "ExternalQualificationsStr", "CorporateDescriptionStr"))))
    return _oracle_posting(board, company, {**job, "Id": job_id}, job.get("ExternalPostedStartDate"), description)


FEEDS = {"greenhouse": fetch_greenhouse, "lever": fetch_lever, "ashby": fetch_ashby, "smartrecruiters": fetch_smartrecruiters,
         "recruitee": fetch_recruitee, "personio": fetch_personio, "teamtailor": fetch_teamtailor, "workable": fetch_workable,
         "oracle": fetch_oracle}
# The boards whose listing is light, each with the name of the call that reads one posting's description.
DETAILS = {"greenhouse": "greenhouse_detail", "smartrecruiters": "smartrecruiters_detail", "oracle": "oracle_detail"}
