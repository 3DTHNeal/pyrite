"""What your work pays in each metro area, scaled to what that's worth where you live, for Pay on the Outlook map.

The same salary buys less in one city than in another, so a place isn't judged by the pay there but by the pay at home that
would leave you living as well, after both places' taxes and prices, by relocate.py's reckoning. That's set against what the
same work pays at home, in five bands.

The pay is the average for each occupation in each metro area that the Labor Department puts out each July for its foreign
labour programs, from the Bureau of Labor Statistics' survey. It says of each figure where it's from: the area itself, the area
with those next to it, the state for want of either, or the whole country for want of that. The last says nothing of a place, so
it's no figure here. The state's stands only for the state it's from: an area over two of them is given its first city's. Where
most of an area's pay is past the survey's top bracket, the file says only that it's high: that's no average, so the area is
ranked only if even the bracket's floor would put it at the top, and a state with more than a few people in one
has no average. A state is the average of its metro areas' by how
many people live in the part of each that's in it, from the Census Bureau's estimates, since the cities in one state
can differ as much as two states do.

Both files come whole, the same for everyone, so no request says what you do or where.
"""
import csv
import io
import zipfile
import zlib
from collections.abc import Container, Iterable, Iterator
from datetime import date
from typing import Any

from . import prices, publicfile, relocate
from .score import US_STATES

WAGES = "https://flag.dol.gov/sites/default/files/wages/OFLC_Wages_{start}-{end:02d}.zip"
ABOUT = "https://flag.dol.gov/wage-data/wage-data-downloads"
PEOPLE = "https://www2.census.gov/programs-surveys/popest/datasets/2020-{year}/metro/totals/cbsa-est{year}-alldata.csv"
TABLE = "ALC_Export.csv"  # Every employer's. The file beside it is for colleges and research bodies.
MOST_UNPACKED = 200_000_000
YEARS_BACK = 3
TOP = 239_200  # The survey's top bracket begins here. Where most of an area's pay is in it, the file may give "High Wage" and no average.
HOURS = 2080  # In the year the Labor Department goes by.
FEWEST_METROS = 300
OWN, WITH_NEIGHBOURS, STATES, COUNTRYS = 1, 2, 3, 4  # Where a figure is from, as the file numbers them.
HIGH = 9  # Kept in their place where the file says only that the pay is high.

CUTS = (-15, -5, 5, 15)  # Percent, against the same work at home.
SAID = ("Worth much less than at home", "Worth less than at home", "Worth about the same as at home", "Worth more than at home",
        "Worth much more than at home")
WHO = {("single", "rent"): "a single person who rents", ("single", "own"): "a single person who owns their home",
       ("married", "rent"): "a married couple with one income who rent", ("married", "own"): "a married couple with one income who own their home"}
NO_FIGURE = "There's no pay figure for this work here."
NONE_ANYWHERE = "The Labor Department's wage files have no figure for this work, so there's no pay to compare."
TOO_HIGH = "In some or all of this state the wage files say only that pay for this work is $239,200 or more, so there's no average to go by."
HOME_TOO_HIGH = "The wage files say only that pay for this work where you live is $239,200 or more, so there's no average to set the others against."
HOME_ANOTHERS = "The only pay figure for this work in your metro area is for {state}, so there's nothing to set the others against."
NONE_AT_HOME = "There's no pay figure for this work where you live, so there's nothing to set this against."


def _today() -> date:
    return date.today()


# ---- The files ----

def _newest(address: str, years: Iterable[int]) -> tuple[bytes, int]:
    """The first of these years' files there is."""
    missing: publicfile.Missing | None = None
    for year in years:
        try:
            return publicfile.download(address.format(year=year, start=year, end=(year + 1) % 100)), year
        except publicfile.Missing as err:
            missing = err
    raise publicfile.Unavailable(f"{address.split('/')[2]} has no file for the last few years where it's always been.") from missing


def _people(blob: bytes, year: int) -> tuple[dict[str, dict[str, int]], dict[str, str]]:
    """How many people live in each state's part of each metro area, by its code, adding up its counties, and each one's name."""
    metros: dict[str, str] = {}
    found: dict[str, dict[str, int]] = {}
    for row in csv.DictReader(io.StringIO(blob.decode("latin-1"))):
        code, state = row["CBSA"].strip(), row["NAME"].rsplit(", ", 1)[-1].strip()
        if row["LSAD"].startswith("Metropolitan Statistical"):
            metros[code] = row["NAME"].strip()
        elif row["LSAD"].startswith("County") and state in US_STATES:
            parts = found.setdefault(code, {})
            parts[state] = parts.get(state, 0) + int(row[f"POPESTIMATE{year}"])
    return {code: parts for code, parts in sorted(found.items()) if code in metros}, metros


def _rows(blob: bytes) -> Iterator[dict[str, str]]:
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        if archive.getinfo(TABLE).file_size > MOST_UNPACKED:
            raise ValueError
        with archive.open(TABLE) as file:
            yield from csv.DictReader(io.TextIOWrapper(file, "utf-8-sig", errors="replace"))


def _build() -> dict[str, Any]:
    today = _today()
    start = today.year if today.month >= 7 else today.year - 1  # The figures' year begins in July.
    blob, start = _newest(WAGES, range(start, start - YEARS_BACK, -1))
    counts, year = _newest(PEOPLE, range(today.year, today.year - YEARS_BACK, -1))
    try:
        metros, names = _people(counts, year)
    except (KeyError, ValueError, AttributeError, csv.Error) as err:
        raise publicfile.Unavailable("The Census Bureau's count of people wasn't the table it should be.") from err
    at = {code: n for n, code in enumerate(metros)}
    yearly: dict[str, list[int | None]] = {}
    levels: dict[str, list[str]] = {}
    seen: set[str] = set()
    try:
        for row in _rows(blob):
            n, average, level = at.get(row["Area"]), publicfile.number(row["Average"]), row["GeoLvl"]
            if average is None and row["Label"] == "High Wage":
                average, level = TOP, str(HIGH)
            if n is None or not average or level not in ("1", "2", "3", str(HIGH)):
                continue
            seen.add(row["Area"])
            code = row["SocCode"]
            if code not in yearly:
                yearly[code], levels[code] = [None] * len(at), ["0"] * len(at)
            yearly[code][n] = round(average if row["Label"] == "Annual Wage" or average > 1000 else average * HOURS)
            levels[code][n] = level
    except (KeyError, ValueError, AttributeError, csv.Error, zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError) as err:
        raise publicfile.Unavailable("The Labor Department's download wasn't the table of wages it should be.") from err
    if len(seen) < FEWEST_METROS:
        raise publicfile.Unavailable("The Labor Department's wages were missing metro areas, so they weren't used.")
    return {"start": start, "metros": metros, "names": {code: names[code] for code in metros}, "pay": yearly,
            "level": {code: "".join(each) for code, each in levels.items()}}


def _whole(held: Any) -> bool:
    if not isinstance(held, dict) or not isinstance(held.get("start"), int):
        return False
    if not all(isinstance(held.get(key), dict) for key in ("metros", "names", "pay", "level")):
        return False
    size = len(held["metros"])
    return (all(isinstance(parts, dict) and all(isinstance(n, int) for n in parts.values()) for parts in held["metros"].values())
            and held["names"].keys() == held["metros"].keys() and all(isinstance(name, str) for name in held["names"].values())
            and held["pay"].keys() == held["level"].keys()
            and all(isinstance(each, list) and len(each) == size and all(pay is None or isinstance(pay, int) for pay in each) for each in held["pay"].values())
            and all(isinstance(each, str) and len(each) == size and set(each) <= set("01239") for each in held["level"].values()))


PAY = publicfile.Kept("pay", _build, _whole)


# ---- Against home ----

def band(change: float) -> int:
    """1 for the least to 5 for the most. A change on a cut is in the band nearer the middle."""
    low, under, over, high = CUTS
    return 1 if change < low else 2 if change < under else 3 if change <= over else 4 if change <= high else 5


def _judged(pay: float, worth: float, at_home: float) -> dict[str, Any]:
    change = round((worth / at_home - 1) * 100)
    return {"pay": round(pay), "worth": round(worth / 100) * 100, "change": change, "band": band(change)}


def _average(parts: list[tuple[int, float]]) -> float | None:
    people = sum(n for n, _ in parts)
    return sum(n * each for n, each in parts) / people if people else None


def _figures(held: dict[str, Any], code: str, listed: Container[str]) -> dict[str, tuple[int, int]]:
    """An occupation's yearly pay in each metro area that has a figure, and where that's from. The projections lump together a
    few occupations that this file splits, and it then gives each part the figure for the lot, so theirs is taken where
    they all agree. A part that's in `listed`, the projections' own occupations, isn't one of the lot."""
    parts = [code] if code in held["pay"] else [one for one in held["pay"] if one[:6] == code[:6] and one not in listed]
    found = {}
    for n, metro in enumerate(held["metros"]):
        each = {(held["pay"][part][n], held["level"][part][n]) for part in parts}
        if len(each) == 1:
            pay, level = each.pop()
            if pay is not None:
                found[metro] = (pay, int(level))
    return found


Part = tuple[prices.Area, str, int]  # A metro area's part in one state, and how many live there.


def _too_high(paid: dict[str, tuple[int, int]], parts: list[Part]) -> bool:
    """Whether more than a tenth of these people are where the file gives no average, only that pay is high: the average of
    the rest would come out low."""
    return 10 * sum(people for area, _state, people in parts if paid[area.code][1] == HIGH) > sum(people for *_, people in parts)


def _at_home(here: relocate.Home, paid: dict[str, tuple[int, int]], parts: list[Part]) -> tuple[float | None, str]:
    """What the work pays where you live, or None and why there's nothing to set the others against."""
    if here.area.kind == "metro":
        pay, level = paid.get(here.area.code, (None, 0))
        if level == STATES and here.state != here.area.states[0]:
            return None, HOME_ANOTHERS.format(state=US_STATES[here.area.states[0]])
        return (None, HOME_TOO_HIGH) if level == HIGH else (pay, NONE_AT_HOME)
    mine = [part for part in parts if part[1] == here.state]
    if _too_high(paid, mine):
        return None, HOME_TOO_HIGH
    # Reckoned as any other state is below, so the state you live in comes out as home.
    return _average([(people, relocate.worth_at_home(here, area, state, _city(area), paid[area.code][0]))
                     for area, state, people in mine if paid[area.code][1] != HIGH]), NONE_AT_HOME


def _against(here: relocate.Home, held: dict[str, Any], code: str, matches: dict[tuple[str, str], int], listed: Container[str]) -> dict[str, Any]:
    """One occupation's pay in every metro area and state, set against what it pays at home."""
    paid = _figures(held, code, listed)
    if not paid:
        return {"home": None, "none": NONE_ANYWHERE, "states": {state: {"none": NO_FIGURE} for state in US_STATES}, "metros": {}}
    areas = {area.code: area for area in _priced(held["metros"])}
    # Each part of an area in a state of its own, less those whose figure is another state's.
    parts = [(area, state, people) for metro, area in areas.items() if metro in paid
             for state, people in held["metros"][metro].items() if paid[metro][1] != STATES or state == area.states[0]]
    at_home, why = _at_home(here, paid, parts)
    if not at_home:
        return {"home": None, "none": why, "states": {state: {"none": why} for state in US_STATES}, "metros": {}}
    found: dict[str, list[dict[str, Any]]] = {}
    for area, state, people in parts:
        pay, level = paid[area.code]
        home = area.code == here.area.code and state == here.state
        whole = held["metros"][area.code]
        everyone = sum(whole.values())
        entry = {"code": area.code, "name": area.name, "people": everyone, "level": level, "pay": pay, "home": home,
                 "most": max(whole, key=lambda abbr: whole[abbr])}
        judged = _judged(pay, at_home if home else relocate.worth_at_home(here, area, state, _city(area), pay), at_home)
        # Pay that's only said to be high could be worth anything more than this, so only the top shade is sure.
        if level != HIGH or judged["band"] == len(SAID):
            entry |= judged
        if level == HIGH:
            entry["top"] = True
        if len(whole) > 1:
            entry["side"] = round(100 * people / everyone)  # Percent of its people who live in this state, whose taxes these are.
        if (area.code, state) in matches and not home:
            entry["matches"] = matches[area.code, state]
        found.setdefault(state, []).append(entry)
    ranked = {state: sorted(mine, key=lambda entry: (-entry["people"], entry["name"])) for state, mine in found.items()}
    left: dict[str, list[str]] = {}
    for metro in paid.keys() - areas.keys():
        for state in held["metros"][metro]:
            left.setdefault(state, []).append(held["names"][metro])
    return {"home": round(at_home), "states": {state: _state(state, paid, parts, ranked.get(state, []), at_home) for state in US_STATES},
            "left": {state: sorted(names) for state, names in left.items()}, "metros": ranked,
            **({"home_level": paid[here.area.code][1]} if here.area.kind == "metro" and paid[here.area.code][1] != OWN else {})}


def _state(state: str, paid: dict[str, tuple[int, int]], parts: list[Part], entries: list[dict[str, Any]], at_home: float) -> dict[str, Any]:
    """A state as the average of its metro areas by how many people live in the part of each that's in it."""
    mine = [part for part in parts if part[1] == state]
    if _too_high(paid, mine):
        return {"none": TOO_HIGH}
    people = {area.code: here for area, _state, here in mine}
    counted = [(people[entry["code"]], entry) for entry in entries if entry["level"] != HIGH]
    pay, worth = (_average([(n, entry[key]) for n, entry in counted]) for key in ("pay", "worth"))
    if pay is None or worth is None:
        return {"none": NO_FIGURE}
    judged = _judged(pay, worth, at_home)
    said = {**judged, "says": SAID[judged["band"] - 1]}
    if 2 * sum(n for n, entry in counted if entry["level"] == OWN) < sum(n for n, _entry in counted):
        said["borrowed"] = True
    if len(counted) < len(entries):
        said["without"] = [entry["name"] for entry in entries if entry["level"] == HIGH]
    return said


def _priced(metros: Iterable[str]) -> list[prices.Area]:
    """These metro areas, less any the price levels don't have, since there's no scaling those."""
    known = {area.code: area for area in prices.metros()}
    return [known[code] for code in metros if code in known]


def _city(area: prices.Area) -> str:
    return area.name.split(",")[0].split("-")[0]


def view(cfg: dict[str, Any], codes: Iterable[str], again: bool = False, listed: Container[str] = ()) -> dict[str, Any]:
    """The pay half of the Outlook map for each occupation in `codes`, or what's missing for it: `needs` and the `tab` it's set
    on, or `failed`. Nothing is asked for before there's a home to compare with."""
    shown: dict[str, Any] = {"works": {}, "source": None, "failed": "", "home": None, "state": None, "bands": list(SAID)}
    try:
        here = relocate.home(cfg)
    except prices.Unavailable as err:
        return {**shown, "failed": str(err)}
    if isinstance(here, str):
        return {**shown, "needs": here, "tab": "profile/where"}
    held, why = PAY.get(again)
    shown |= {"failed": why, "home": here.area.name, "state": here.state, "mine": here.pay is not None,
              "missed": here.missed, "whole_state": here.area.kind == "state", "for": WHO[here.filing, here.housing]}
    if held is None:
        return shown
    matches = {}
    if here.pay is not None:
        for area in _priced(held["metros"]):
            for state in held["metros"][area.code]:
                matches[area.code, state] = relocate.matching(here, area, state, _city(area))
    return {**shown, "source": {"period": f"July {held['start']} to June {held['start'] + 1}", "url": ABOUT},
            "works": {code: _against(here, held, code, matches, listed) for code in codes}}
