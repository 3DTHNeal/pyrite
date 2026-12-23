"""The unit a number is given in, read from a closed table of time, size, distance, weight and rate units, so that "42 ms"
is told from the "42 s" your facts give and "42 seconds" isn't (#261).

The assay holds a number to its value and scale and says nothing of its unit. This reads the unit and compares two
amounts. It judges nothing: checks.unit_warnings says what a difference means. A unit the table doesn't have is no unit
here, and so is a short form that's a word too, such as "in" for inches.
"""
import math
import re
from collections.abc import Sequence
from typing import NamedTuple

from assay.numbers import Quantity

# Each kind of unit, in one base unit: seconds, bits, metres and grams. A unit people use for more than one amount has
# each: a KB is 1,000 or 1,024 bytes, and a month 28 to 31 days.
_MINUTE, _HOUR, _DAY = 60, 3600, 86400
_WEEK, _MONTH, _YEAR = (7 * _DAY,), (28 * _DAY, 30 * _DAY, 30.44 * _DAY, 31 * _DAY), (364 * _DAY, 365.25 * _DAY)
_POWERS = (("K", "kilo", 1), ("M", "mega", 2), ("G", "giga", 3), ("T", "tera", 4), ("P", "peta", 5))


class Reading(NamedTuple):
    """One way to read a unit: `size` of its kind's base unit, for each `per` seconds, or as an amount where that's 0."""
    kind: str
    size: float
    per: float = 0


class Amount(NamedTuple):
    """A number with its unit, as a text gives it: "42 s". A number that shares the unit after a later one, as the 42 of
    "from 42 to 9 s", is given it."""
    text: str
    end: int  # Where it ends in the text, past the unit.
    number: float
    readings: tuple[Reading, ...]
    # Whether the unit is in the table, or is only how often something counted happened: "1,200 requests per minute".
    named: bool


def _table() -> tuple[dict[str, tuple[Reading, ...]], dict[str, tuple[Reading, ...]]]:
    """The units, as (those spelled out, in lowercase, and those in short, as written)."""
    words: dict[str, tuple[Reading, ...]] = {}
    symbols: dict[str, tuple[Reading, ...]] = {}

    def add(kind: str, sizes: Sequence[float], spelled: str = "", short: str = "", per: float = 0) -> None:
        readings = tuple(Reading(kind, size, per) for size in sizes)
        for name in spelled.split():
            words.update({name: readings, f"{name}s": readings})
        for name in short.split():
            symbols[name] = symbols.get(name, ()) + readings

    add("time", (1e-9,), "nanosecond nanosec", "ns nsec")
    add("time", (1e-6,), "microsecond microsec", "us usec \u00b5s \u03bcs")
    add("time", (1e-3,), "millisecond millisec", "ms msec msecs")
    add("time", (1,), "second sec", "s")
    add("time", (_MINUTE,), "minute min", "m")
    add("time", (_HOUR,), "hour hr", "h")
    add("time", (_DAY,), "day", "d")
    add("time", _WEEK, "week wk")
    add("time", _MONTH, "month mo")
    add("time", _YEAR, "year yr")
    add("size", (1,), "bit")
    add("size", (8,), "byte")
    for letter, prefix, power in _POWERS:
        plain, binary = 1000.0 ** power, 1024.0 ** power
        whole = (8 * plain, 8 * binary)
        add("size", (plain,), f"{prefix}bit", f"{letter}b {letter}bit {letter}bits")
        add("size", whole, f"{prefix}byte", f"{letter}B {letter}iB")
        # In lowercase it's as often bytes as bits.
        add("size", (*whole, plain), "", f"{letter.lower()}b")
        add("size", (plain,), "", f"{letter}bps {letter.lower()}bps", per=1)
        add("size", whole, "", f"{letter}Bps", per=1)
        # "Gigabit Ethernet" and "a 10 Gb link" leave out the second.
        add("size", (plain,), "", f"{letter}b {letter}bit", per=1)
    add("size", (8000, 8192), "", "kB")
    add("size", (1000,), "", "kbit kbits")
    add("size", (1,), "", "bps", per=1)
    add("length", (1e-9,), "nanometer nanometre", "nm")
    add("length", (1e-6,), "micrometer micrometre micron", "um \u00b5m \u03bcm")
    add("length", (1e-3,), "millimeter millimetre", "mm")
    add("length", (0.01,), "centimeter centimetre", "cm")
    add("length", (1,), "meter metre", "m")
    add("length", (1000,), "kilometer kilometre", "km Km KM kms")
    add("length", (0.0254,), "inch")
    words["inches"] = words.pop("inchs")
    add("length", (0.3048,), "foot", "ft")
    words["feet"] = words.pop("foots")
    add("length", (0.9144,), "yard", "yd yds")
    add("length", (1609.344,), "mile", "mi")
    add("length", (1609.344,), "", "mph MPH", per=_HOUR)
    add("length", (1000,), "", "kph kmph kmh KPH", per=_HOUR)
    add("weight", (1e-6,), "microgram", "ug \u00b5g \u03bcg")
    add("weight", (1e-3,), "milligram", "mg")
    add("weight", (1,), "gram gramme", "g")
    add("weight", (1000,), "kilogram kilogramme kilo", "kg kgs Kg KG")
    add("weight", (28.3495,), "ounce", "oz")
    add("weight", (453.592,), "pound", "lb lbs")
    add("weight", (907185, 1e6, 1016047), "ton")
    add("weight", (1e6,), "tonne", "t")
    # How many times: Hz, frames or requests a second, and "1,200 requests per minute" as `read` gives it.
    add("count", (1,), "hertz", "Hz hz fps FPS rps RPS qps QPS tps TPS", per=1)
    for prefix, short, size in (("kilo", "kHz KHz khz", 1e3), ("mega", "MHz Mhz mhz", 1e6), ("giga", "GHz Ghz ghz", 1e9)):
        add("count", (size,), f"{prefix}hertz", short, per=1)
    add("count", (1,), "", "rpm RPM", per=_MINUTE)
    return words, symbols


WORDS, SYMBOLS = _table()
# What a rate can be for. "kg/m" is for each metre, so the "m" of minutes isn't one.
_TIMES = {name: table[name] for table in (WORDS, SYMBOLS) for name in table
          if all(reading.kind == "time" for reading in table[name])}
_SPELLED = "|".join(sorted(WORDS, key=len, reverse=True))
_SHORT = "|".join(sorted(map(re.escape, SYMBOLS), key=len, reverse=True))
# A unit ends where its word does, and a hyphen goes on to another word, as "month-end" and "second-year" do, but for one
# that leaves it a unit: "42-second-long".
_ENDS = r"(?![\w'’])(?!-(?!(?:long|old|wide|tall|deep|high|thick|plus|per|to)\b)[A-Za-z])"
_UNIT = rf"(?:(?i:{_SPELLED})|{_SHORT}){_ENDS}"
UNIT = re.compile(rf"\+?[ \t-]?({_UNIT})")
# What a rate is for: "per second", "/s", "a day", "every month", "weekly". "Hired 3 engineers a month after" isn't one.
_EVERY = rf"(?:(?:\s?/\s?|\s+per\s+)({_UNIT})|\s+(?:an?|each|every)\s+({_UNIT})(?!\s+(?:after|before|later|earlier|ago|into|from|sooner|ahead)\b))"
OFTEN = {"hourly": "hour", "daily": "day", "nightly": "day", "weekly": "week", "monthly": "month", "yearly": "year", "annually": "year"}
RATE = re.compile(rf"{_EVERY}|\s+((?i:{'|'.join(OFTEN)}))\b")
# The same said later in the clause: "2 TB of logs daily" (#698). Not past a number or a word that starts another part of the
# sentence, nor for how long it took, "in a day", or a word for the next one, "daily batches".
LATER = re.compile(r"(?:\s+(?!(?:in|within|for|over|after|before|than|and|or|then|but|while)\b)[A-Za-z][\w'’-]*){1,6}?"
                   rf"(?:{_EVERY}|\s+((?i:{'|'.join(OFTEN)}))(?=\s*(?:$|[,;:.)–—])|\s+(?:from|to|at|in|on|for|and|or|by|with|across|over|"
                   r"after|before|since|into|through|via|while|as|between|using)\b))")
# What was counted, before how often: "1,200 planner requests per minute". Words that join it to more of the sentence end it.
COUNTED = re.compile(r"(?:\s+(?!(?:an?|per|each|every|to|from|in|on|at|of|for|and|or|with|by|over|the|" + "|".join(OFTEN)
                     + r")\b)[A-Za-z][\w'’-]*){0,3}?(?=\s+(?:an?|per|each|every|" + "|".join(OFTEN) + r")\b|\s?/)")
# What joins two numbers that share the unit written once, after the second: "42 to 9 s", "90–120 min", "5 or 6 days",
# "8- and 16-bit", "8/16-bit", "42 down to 9 s".
JOINED = re.compile(r"\s?(?:-\s(?:and|or|to)\b|-|–|—|→|->|/|\b(?:(?:down|up)\s)?to\b|\bor\b)\s?"
                    r"(?:(?:about|around|under|over|just|only|roughly|nearly|below)\s|~|<)?", re.I)
_BETWEEN = re.compile(r"\bbetween\s*$", re.I)
_AND = re.compile(r"\s+and\s+", re.I)
# "The 90s" and "the 2010s" are years, as a number read with "s" for seconds would never be said.
_DECADE = re.compile(r"\b(?:the|early|mid|late|his|her|their|my)[ -]*$", re.I)
_TENS = re.compile(r"(?:(?:1[89]|20)\d|[1-9])0")
_NUMBERS = {name: number for number, name in enumerate(
    ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"), 1)
    } | {"a": 1, "an": 1, "twenty": 20, "thirty": 30, "forty": 40, "sixty": 60, "ninety": 90}
_IN_WORDS = re.compile(rf"\b((?i:{'|'.join(_NUMBERS)}))(?:\s|-)({_UNIT})")


def _looked_up(name: str) -> tuple[Reading, ...]:
    return SYMBOLS.get(name) or WORDS[name.lower()]


def _per(found: re.Match[str]) -> tuple[float, ...]:
    name = found.group(1) or found.group(2) or OFTEN[found.group(3).lower()]
    return tuple(reading.size for reading in _TIMES.get(name) or _TIMES.get(name.lower(), ()))


def _unit_at(text: str, end: int) -> tuple[int, tuple[Reading, ...], bool] | None:
    """The unit right after a number that ends at `end`, as (where the unit ends, its readings, whether the table names
    it), or None."""
    unit = UNIT.match(text, end)
    if unit:
        readings = _looked_up(unit.group(1))
        every = RATE.match(text, unit.end()) if not all(reading.per for reading in readings) else None
        seconds = _per(every) if every else ()
        if every and seconds:
            # "1.5 m/s" is metres a second, never minutes, though "30m a day" may be either.
            whole = [r for r in readings if not r.per]
            kept = [r for r in whole if r.kind != "time" or min(seconds) > r.size] or whole
            return every.end(), tuple(r._replace(per=per) for r in kept for per in seconds), True
        later = LATER.match(text, unit.end()) if not all(reading.per for reading in readings) else None
        # Read both ways, as the amount and as how much each time, since the clause may be about something else by then.
        often = tuple(r._replace(per=per) for r in readings if not r.per and r.kind != "time" for per in _per(later)) if later else ()
        return unit.end(), (*readings, *often), True
    counted = COUNTED.match(text, end)
    every = RATE.match(text, counted.end()) if counted else None
    seconds = _per(every) if every else ()
    return (every.end(), tuple(Reading("count", 1, per) for per in seconds), False) if every and seconds else None


def read(text: str, quantities: Sequence[Quantity]) -> dict[int, Amount]:
    """The numbers of a text that have a unit, by where each starts. `quantities` is what the assay reads in it."""
    numbers = [q for q in quantities if q.kind == "number" and q.amount is not None and not q.spaced and q.text[0] not in "$€£"]
    ends = [q.start + len(q.text.rstrip(",")) for q in numbers]
    found: dict[int, Amount] = {}
    shared: tuple[int, int, tuple[Reading, ...], bool] | None = None  # The next number's unit: where it is, and what.
    for at in range(len(numbers) - 1, -1, -1):
        q, end = numbers[at], ends[at]
        unit = _unit_at(text, end)
        if unit and text[end:unit[0]] == "s" and _TENS.fullmatch(q.text) and _DECADE.search(text, max(0, q.start - 8), q.start):
            unit = None
        if unit:
            shared = (end, *unit)
        elif shared:
            after = numbers[at + 1].start
            joins = JOINED.fullmatch(text, end, after) or (
                _AND.fullmatch(text, end, after) and _BETWEEN.search(text, max(0, q.start - 12), q.start))
            shared = shared if joins else None
        if shared:
            start, stop, readings, named = shared
            found[q.start] = Amount(text[q.start:end] + text[start:stop], stop, float(q.amount or 0), readings, named)
    return found


def in_words(text: str) -> list[Amount]:
    """The amounts a text gives with the number in words, "one hour" or "six weeks", which hold the same in digits."""
    return [Amount(m.group(0), m.end(), _NUMBERS[m.group(1).lower()], _looked_up(m.group(2)), True) for m in _IN_WORDS.finditer(text)]


def _same(one: Reading, other: Reading, by: float, to: float) -> bool:
    if one.kind != other.kind:
        return False
    if bool(one.per) != bool(other.per):
        # "5 hours" of the facts' "5 hours a week" leaves out how often, and is no other unit.
        return one.kind == "time" and math.isclose(by * one.size, to * other.size, rel_tol=0.01)
    return math.isclose(by * one.size / (one.per or 1), to * other.size / (other.per or 1), rel_tol=0.01)


def same(one: Amount, other: Amount) -> bool:
    """Whether two amounts are one, whatever unit each is given in, on some reading of both: 0.5 s and 500 ms, 5 km and
    3.1 miles, 1 KB and 1,024 bytes. Within one part in a hundred, as a conversion is rounded."""
    return any(_same(a, b, one.number, other.number) for a in one.readings for b in other.readings)


def same_kind(one: Amount, other: Amount) -> bool:
    """Whether both are times, or both rates of size, and so on, so one could be a slip for the other."""
    return any(a.kind == b.kind and bool(a.per) == bool(b.per) for a in one.readings for b in other.readings)
