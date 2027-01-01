"""How far a posting's place is from home, in a straight line, so "local" can mean within so many miles of where you
live and not only the towns you name.

[location] home is where you live: a town and its state, as "Madison, WI", or a ZIP code. radius_miles is how far
counts as local. A posting counts when a place it names, as a town and its state, is on the Census Bureau's list of
places and within that many miles of home. A place the list doesn't have, or one written without its state, isn't
measured, so the towns you name under `places` still count as they always have.

A city you name counts as its area. A town and its state under `places`, or a preferred city under [promote], takes in
every place within area_miles of the city's edge, 20 unless set, since a suburb is as good as the city to someone
travelling to it. The edge is worked out from the city's land, as if it were a circle, so a large city reaches farther
than a small one. A city written without its state could be any of several, so it has no area.

The list is the Census Bureau's Gazetteer of places, and of ZIP code areas for a home written as a ZIP code: public
files, with no key or account. Each is downloaded once, trimmed to the names and coordinates, and kept in the
workspace's data/places/. Nothing about you is sent, since the same file is downloaded whoever asks, and the distances
are worked out on this computer.

Miles are as the crow flies, between the points the Census Bureau gives as each place's middle, so a large city's
far side can be a few miles nearer or farther than it says. A road trip is usually longer.
"""
import contextlib
import io
import math
import re
import threading
import unicodedata
import urllib.error
import zipfile
from collections.abc import Iterable, Iterator
from datetime import date
from functools import lru_cache, partial
from pathlib import Path
from typing import Any

from . import net, score, store, util
from .util import FileStamp

GAZETTEER = "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/{year}_Gazetteer/{year}_Gaz_{kind}_national.zip"
ABOUT = "https://www.census.gov/geographies/reference-files/time-series/geo/gazetteer-files.html"
# The newest year first. A year that isn't published yet answers 404 and the next is tried.
YEARS = (2025, 2024, 2023)
# The Gazetteer's own name for each list, and the file its trimmed copy is kept in.
FILES = {"place": "places.tsv", "zcta": "zips.tsv"}
TIMEOUT = 60
EARTH_MILES = 3958.8
MAX_RADIUS = 250
# How far past its own edge a city you name reaches, unless area_miles under [location] says, and the most it may.
AREA_MILES = 20
MAX_AREA = 100
# The farthest a city's edge is taken to be from its middle. A few places are a whole borough of wilderness.
MAX_EDGE = 20
# Nearby towns shown when you set home, as a check that it's the home you meant.
TOWNS_SHOWN = 12
# Fewer places than this in a downloaded list means it isn't the list it should be.
MIN_ROWS = 1000

ZIP = re.compile(r"\d{5}")
# A ZIP code inside a posting's place, as in "Madison, WI 53703", which says nothing the town and state don't.
_ZIP_IN = re.compile(r"\b\d{5}(?:-\d{4})?\b")
# Where one place a posting lists ends and the next begins.
_LISTED = re.compile(r"[|;]|\s+or\s+")
# Longer than any place that names only a town, or a few.
MAX_ALONE = 200
# As much of a posting's place as is read for the towns it names: over a hundred of them.
MAX_READ = 4000
# Workday's way of writing a place: "US-WI-Madison" or "USA-WI-Madison".
_CODED = re.compile(r"^\s*(?:US|USA)\s*-\s*([A-Z]{2})\s*-\s*(.+?)\s*$")
# What separates the parts of a place: commas, slashes and brackets, and a dash with space around it, since a dash
# between letters is part of a name, as in Winston-Salem.
_PARTS = re.compile(r"\s*(?:[,/()\[\]]|\s[-–—]\s|^[-–—]\s|\s[-–—]$)\s*")
_COUNTRY = re.compile(r"^(?:the\s+)?(?:united states(?: of america)?|u\.?\s?s\.?(?:\s?a\.?)?|usa|america)$", re.I)
# Words around a place that aren't part of its name.
_NOT_NAME = re.compile(
    r"\b(?:remote|hybrid|on-?site|in[- ]office|in[- ]person|office|flexible|headquarters|hq|campus|downtown|"
    r"greater|metro(?:politan)?(?:\s+area)?|area|region|based|location|near)\b", re.I)
# Words boards put before a town, once "Hybrid" or "Based" in front of them is gone: "Hybrid in Madison, WI".
_LEAD = re.compile(r"^(?:(?:in|at)\s+)+", re.I)
# A state or country written with stops, as "D.C." or "U.S.", which is read as its letters alone.
_DOTTED = re.compile(r"\b([A-Z])\.\s?([A-Z])\b\.?")
# Towns as boards and people write them otherwise than by their own name, by that name as it's compared. Only names
# that can mean nothing else: a town of the same name elsewhere would still be told apart by its state.
TOWN_NAMES = {"new york city": "new york", "nyc": "new york", "washington dc": "washington",
              "san francisco bay": "san francisco", "sf bay": "san francisco", "sf": "san francisco"}
# What the Census Bureau writes after a place's name: "Madison city", "Waunakee village", "Fitchburg CDP".
_KIND = re.compile(
    r"\s+(?:city and borough|consolidated government|metropolitan government|metro government|unified government|"
    r"urban county|city|town|township|village|borough|cdp|municipality|plantation|corporation|comunidad|zona urbana)$")
# The same, in the Census Bureau's own case, for a name as it's shown: "Fitchburg CDP" is shown as Fitchburg.
_KIND_SHOWN = re.compile(_KIND.pattern, re.I)
# A city and county governed as one, where the city goes by the name before the dash or slash: Nashville-Davidson,
# Louisville/Jefferson County, Augusta-Richmond County, Macon-Bibb County.
_JOINED = re.compile(r"government|urban county|\(balance\)|[-/][^,]*\bcounty$")
# Another name in brackets, which is the one people use: "San Buenaventura (Ventura) city". Not "(balance)", which
# only says the city's part of a joined government.
_OTHER_NAME = re.compile(r"\s*\((?!balance\))([^)]*)\)")
# Names the Census Bureau writes otherwise than everyone else does, by state. New York City's boroughs aren't places
# of their own on its list, so each is measured from the city's middle.
ALIASES = {
    ("ID", "boise"): "boise city",
    ("HI", "honolulu"): "urban honolulu",
    **{("NY", borough): "new york" for borough in ("manhattan", "brooklyn", "queens", "bronx", "the bronx", "staten island")},
}

_lock = threading.Lock()
# Why each list's last download failed, by the file it would be kept in, while this program runs. A list that isn't
# here was only tried and failed when it's in this, or a check of the boards says so (`discover.PLACES_MISSING_SINCE`).
_failed: dict[str, str] = {}
# What `one_look` holds, for the thread that opened it.
_look = threading.local()


class Unavailable(Exception):
    """The Census list couldn't be downloaded, with the reason in words."""


def folder() -> Path:
    return store.ROOT / "data" / "places"


def path(kind: str = "place") -> Path:
    return folder() / FILES[kind]


def have(kind: str = "place") -> bool:
    return bool(_stamp(kind)[1])


def normalize(name: str) -> str:
    """A place's name as it's compared: plain letters in lower case, with St., Ft. and Mt. written one way."""
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    text = re.sub(r"[.'’`]", "", text)
    text = " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())
    text = re.sub(r"\bsaint\b", "st", text)
    text = re.sub(r"\bft\b", "fort", text)
    return re.sub(r"\bmt\b", "mount", text)


def names(raw: str) -> list[str]:
    """The ways a place on the Census list may be written in a posting: its name with and without what kind of place it
    is, run together too, as "DeForest" is "De Forest"; another name it has in brackets; the part before a comma, as in
    "Lynchburg, Moore County metropolitan government"; and for a city and county governed as one, the city's own name."""
    plain = _OTHER_NAME.sub("", raw)
    full = normalize(plain)
    bare = re.sub(r"\s+balance$", "", full)
    bare = _KIND.sub("", bare) or bare
    found = [bare, full, bare.replace(" ", ""), *map(normalize, _OTHER_NAME.findall(raw))]
    if "," in plain:
        found.append(normalize(plain.split(",", 1)[0]))
    if _JOINED.search(plain.lower()):
        found.append(normalize(re.split(r"[-/,]", plain, maxsplit=1)[0]))
    return list(dict.fromkeys(name for name in found if name))


# ---------- The Census list ----------


def _download(url: str) -> bytes | None:
    """The file, or None when there's no such file, which is how a year not yet published looks."""
    try:
        return net.fetch(url, max_bytes=net.MAX_DATA_FILE, timeout=TIMEOUT).body
    except urllib.error.HTTPError as err:
        err.close()
        if err.code == 404:
            return None
        raise Unavailable(f"The Census Bureau answered {err.code}.") from err
    except OSError as err:
        raise Unavailable(f"Couldn't reach the Census Bureau: {getattr(err, 'reason', err)}") from err


def read_table(body: bytes) -> list[dict[str, str]]:
    """The rows of a Gazetteer file, from the zip it comes in or as plain text, by the names in its first line.

    Columns are found by name, since each year's file may add one, and the separator is a tab in older years and a
    bar in newer ones. The last column's name has spaces after it in some years.
    """
    if body[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            member = next((n for n in archive.namelist() if n.lower().endswith(".txt")), None)
            if member is None:
                raise Unavailable("The Census Bureau's file had no list in it.")
            body = archive.read(member)
    try:
        text = body.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = body.decode("latin-1")
    lines = text.splitlines()
    if not lines:
        return []
    separator = "|" if "|" in lines[0] else "\t"
    header = [column.strip().upper() for column in lines[0].split(separator)]
    return [dict(zip(header, (cell.strip() for cell in line.split(separator)), strict=False)) for line in lines[1:] if line.strip()]


def _coordinate(text: str, low: float, high: float) -> float | None:
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return value if low <= value <= high and math.isfinite(value) else None


def _trim(kind: str, rows: list[dict[str, str]]) -> list[str]:
    """The lines kept from a Gazetteer file: the state, name and point of each place, or the ZIP code and point of each
    ZIP code area."""
    needed = ("USPS", "NAME") if kind == "place" else ("GEOID",)
    if rows and not all(column in rows[0] for column in (*needed, "INTPTLAT", "INTPTLONG")):
        raise Unavailable("The Census Bureau's file isn't laid out as Pyrite expects, so nothing was kept.")
    kept = []
    for row in rows:
        lat, lon = _coordinate(row["INTPTLAT"], -90, 90), _coordinate(row["INTPTLONG"], -180, 180)
        if lat is None or lon is None:
            continue
        if kind == "place":
            state, name = row["USPS"].upper(), " ".join(row["NAME"].split())
            if re.fullmatch(r"[A-Z]{2}", state) and name and "\t" not in name:
                land = _coordinate(row.get("ALAND_SQMI", ""), 0, 1_000_000)
                kept.append(f"{state}\t{name}\t{lat:.5f}\t{lon:.5f}" + (f"\t{land:.2f}" if land is not None else ""))
        elif ZIP.fullmatch(row["GEOID"]):
            kept.append(f"{row['GEOID']}\t{lat:.5f}\t{lon:.5f}")
    return kept


def fetch(kind: str = "place") -> Path:
    """Download a Gazetteer list, newest year first, and keep a trimmed copy. Raises Unavailable."""
    for year in YEARS:
        body = _download(GAZETTEER.format(year=year, kind=kind))
        if body is None:
            continue
        try:
            kept = _trim(kind, read_table(body))
        except (zipfile.BadZipFile, KeyError) as err:
            raise Unavailable(f"The Census Bureau's {year} file couldn't be read: {err}") from err
        if len(kept) < MIN_ROWS:
            raise Unavailable(f"The Census Bureau's {year} file had only {len(kept)} places in it, so nothing was kept.")
        target = path(kind)
        heading = f"# The Census Bureau's {year} Gazetteer of {'places' if kind == 'place' else 'ZIP code areas'}, " \
                  f"downloaded {date.today().isoformat()} from {ABOUT}\n"
        util.write_atomic(target, heading + "\n".join(kept) + "\n")
        return target
    raise Unavailable("The Census Bureau has none of the years Pyrite knows to ask for.")


def ensure(kind: str = "place") -> Path:
    """The kept list, downloaded first if it isn't here yet. Raises Unavailable."""
    with _lock:
        if have(kind):
            return path(kind)
        try:
            kept = fetch(kind)
        except Unavailable as err:
            _failed[str(path(kind))] = str(err)
            raise
        _failed.pop(str(path(kind)), None)
        return kept


def failed(kind: str = "place") -> bool:
    """Whether this program tried to download a list that still isn't here, and couldn't."""
    return not have(kind) and str(path(kind)) in _failed


@contextlib.contextmanager
def one_look() -> Iterator[None]:
    """Within this, each list's file is looked at once and the answer kept, for work that reads the place of every job:
    asking the disk for each is slow with thousands of them (#791). Only around work that downloads no list."""
    outer = getattr(_look, "stamps", None)
    _look.stamps = {} if outer is None else outer
    try:
        yield
    finally:
        _look.stamps = outer


def _stamp(kind: str) -> FileStamp:
    """The kept list, when it last changed and its size, so a fresh download, or another workspace's list, is read
    afresh. The size as well as the time, since Windows can give two writes a moment apart the same time. The time is 0
    when there's none."""
    held = getattr(_look, "stamps", None)
    if held is not None and kind in held:
        return held[kind]
    file = path(kind)
    try:
        now = file.stat()
        found = str(file), now.st_mtime, now.st_size
    except OSError:
        found = str(file), 0.0, 0
    if held is not None:
        held[kind] = found
    return found


# The Bureau's point for San Francisco is out at sea by the Farallon Islands, which are part of the city, 30 miles from its
# streets. It's the one place whose point is that far from it, so it's put downtown as the list is read.
_MISPLACED = {("CA", "San Francisco city"): (37.7749, -122.4194)}


def _point(parts: list[str]) -> tuple[float, float]:
    """The point of a place on the kept list, from its line's fields."""
    return _MISPLACED.get((parts[0], parts[1])) or (float(parts[2]), float(parts[3]))


@lru_cache(maxsize=2)
def _places(stamp: FileStamp) -> dict[tuple[str, str], list[tuple[float, float]]]:
    """Every place's point, by its state and each way its name may be written."""
    found: dict[tuple[str, str], list[tuple[float, float]]] = {}
    if not stamp[1]:
        return found
    with Path(stamp[0]).open(encoding="utf-8") as handle:
        for line in handle:
            parts = line.rstrip("\n").split("\t")
            if len(parts) not in (4, 5) or line.startswith("#"):
                continue
            point = _point(parts)
            for name in names(parts[1]):
                found.setdefault((parts[0], name), []).append(point)
    return found


@lru_cache(maxsize=2)
def _edges(stamp: FileStamp) -> dict[tuple[float, float], float]:
    """How far each place's edge is from its middle, in miles, by its point: the radius of a circle with its land. A list
    kept before Pyrite kept the land has none."""
    found: dict[tuple[float, float], float] = {}
    if not stamp[1]:
        return found
    with Path(stamp[0]).open(encoding="utf-8") as handle:
        for line in handle:
            parts = line.rstrip("\n").split("\t")
            if len(parts) == 5 and not line.startswith("#"):
                found[_point(parts)] = min(math.sqrt(float(parts[4]) / math.pi), MAX_EDGE)
    return found


@lru_cache(maxsize=2)
def _towns(stamp: FileStamp) -> list[tuple[str, str, float, float]]:
    """Every place as (state, its name without what kind of place it is, latitude, longitude), for the towns near home."""
    found: list[tuple[str, str, float, float]] = []
    if not stamp[1]:
        return found
    with Path(stamp[0]).open(encoding="utf-8") as handle:
        for line in handle:
            parts = line.rstrip("\n").split("\t")
            if len(parts) in (4, 5) and not line.startswith("#"):
                bare = re.sub(r"\s+\(balance\)$", "", parts[1])
                bare = _KIND_SHOWN.sub("", bare) or bare
                found.append((parts[0], bare, *_point(parts)))
    return found


@lru_cache(maxsize=2)
def _shown_by_point(stamp: FileStamp) -> dict[tuple[str, float, float], str]:
    return {(state, lat, lon): name for state, name, lat, lon in _towns(stamp)}


def town_shown(state: str, point: tuple[float, float]) -> str:
    """The name a place on the list goes by, with its state, by its point: one name for it, however a posting writes it.
    "" for a point the list hasn't."""
    name = _shown_by_point(_stamp("place")).get((state, *point))
    return f"{name}, {state}" if name else ""


@lru_cache(maxsize=2)
def _zips(stamp: FileStamp) -> dict[str, tuple[float, float]]:
    found: dict[str, tuple[float, float]] = {}
    if not stamp[1]:
        return found
    with Path(stamp[0]).open(encoding="utf-8") as handle:
        for line in handle:
            parts = line.rstrip("\n").split("\t")
            if len(parts) == 3 and not line.startswith("#"):
                found[parts[0]] = (float(parts[1]), float(parts[2]))
    return found


# ---------- Reading a place ----------


@lru_cache(maxsize=1)
def _state_names() -> dict[str, str]:
    """Each state's abbreviation by its name in lower case."""
    return {name.lower(): abbr for abbr, name in score.US_STATES.items()}


@lru_cache(maxsize=1)
def _state_tails() -> tuple[re.Pattern[str], re.Pattern[str]]:
    """A part that ends in a state, by its abbreviation in capitals and by its name."""
    return (re.compile(rf"^(.+?)\s+({'|'.join(score.US_STATES)})$"),
            re.compile(rf"^(.+?)\s+({'|'.join(sorted(score.US_STATES.values(), key=len, reverse=True))})$", re.I))


def _state(part: str) -> str | None:
    """The state a part of a place is, by its abbreviation in capitals (so "in" and "or" stay words) or its name."""
    bare = part.replace(".", "").strip()
    if re.fullmatch(r"[A-Z]{2}", bare) and bare in score.US_STATES:
        return bare
    return _state_names().get(" ".join(part.lower().split()))


def _clean(part: str) -> str:
    return _LEAD.sub("", " ".join(_NOT_NAME.sub(" ", part).split()).strip(" -–—.:")).strip(" -–—.:")


def _undot(place: str) -> str:
    """A place with "D.C." and "U.S." written as DC and US, so they read as the state and country they are."""
    return _DOTTED.sub(r"\1\2", place)


def towns_and_states(location: str) -> list[tuple[str, str]]:
    """Each (town, state) a posting's place could be naming, likeliest first. "Madison, WI | Chicago, IL" gives both;
    "Madison" alone gives nothing, since a town without its state could be in any of several. A place that names one
    state may have its town anywhere in it. One that names more, as "Madison, AL / Chicago, IL", has each town in the
    state beside it alone (towns_beside), since no Madison is meant in Illinois (#762)."""
    found: list[tuple[str, str]] = []
    for place in _LISTED.split((location or "")[:MAX_READ]):
        place = _undot(place)
        coded = _CODED.match(place)
        if coded and coded.group(1) in score.US_STATES:
            found.append((coded.group(2), coded.group(1)))
            continue
        split = _parts_of(place)
        states = [(at, state) for at, part in enumerate(split) if (state := _state(part))]
        if len(states) > 1:
            found += [pair for pair in towns_beside(place) if pair not in found]
            continue
        for at, state in states:
            # The part beside the state is likeliest to be its town: before it, as in "Madison, WI", then after it, as
            # in "Wisconsin - Madison".
            for near in (at - 1, at + 1, *range(len(split))):
                if 0 <= near < len(split) and near != at and not re.fullmatch(r"[A-Z]{2}", split[near]):
                    pair = (split[near], state)
                    if pair not in found:
                        found.append(pair)
    return found


def _parts_of(place: str) -> list[str]:
    """The parts of one place, without its country, and with a state run on to its town apart from it."""
    parts = [_clean(part) for part in _PARTS.split(_ZIP_IN.sub(" ", place))]
    split: list[str] = []
    # "Madison WI" and "Madison Wisconsin", with no comma: the state is the last word or words.
    code, name = _state_tails()
    for part in (part for part in parts if part and not _COUNTRY.match(part)):
        tail = code.match(part) or name.match(part)
        split += [tail.group(1), tail.group(2)] if tail and not _state(part) and _state(tail.group(2)) else [part]
    return split


# What stands between two places a posting lists, besides what _LISTED has: a line, a bullet, "and", a slash with space
# around it, as in "Austin, TX / Remote", or the start of the next of Workday's own.
_PLACES_APART = re.compile(r"[|;\n•·&]|\s+(?:or|and)\s+|\s+/\s+|/(?=\s*remote\b)|(?<=remote)/|,\s*(?=USA?\s?-\s?[A-Z]{2}\s?-)", re.I)
# What a posting says it isn't open to, or where its office is, as in "Remote (not available in Colorado)" and "Remote
# (HQ: Austin, TX)". Neither is a place it lists.
_NOT_THERE = re.compile(r"\b(?:not|no|except|excluding|excludes?|other than|outside|hq|headquarter\w*|with travel|travel)\b.*$", re.I)
# Places it doesn't name: "Austin, TX, +2 more".
_MORE = re.compile(r"(?:\bplus )?(?:\+ ?\d{1,3}|\b\d{1,3} (?:more|others?|additional))\b[^,|;]*"
                   r"|\b(?:multiple|various|other) (?:locations|places|cities|sites)\b", re.I)
_NOWHERE = re.compile(r"(?:remote|anywhere|home|hybrid|work)\W*$", re.I)
_US_FIRST = re.compile(r"\s*(?:US|USA|United States)\b", re.I)
_REMOTE = re.compile(r"\bremote\b", re.I)
_WIDE = re.compile(r"^(?:europe|eu|emea|apac|latam|asia|north america|latin america)$", re.I)
# A part beside a town that names no other town: a street, a site's number or a ZIP code.
_NO_TOWN = re.compile(r"^\d+\b|\b(?:floor|building|bldg|suite|street|st\.?$)", re.I)
# A state's own area, as "Bay Area, CA", which the Census list has no town for.
_AN_AREA = re.compile(r"\b(?:area|metro|metroplex|region|valley|county)\b", re.I)


@lru_cache(maxsize=1)
def _state_ways() -> tuple[re.Pattern[str], re.Pattern[str]]:
    """Two more ways to write a state: "Washington State", and "US-TX" or "US-Texas-Austin", a country and then a state."""
    names = "|".join(sorted(score.US_STATES.values(), key=len, reverse=True))
    return (re.compile(rf"\b({names})\s+state\b", re.I),
            re.compile(rf"\bUSA?\s?-\s?({'|'.join(score.US_STATES)}|{names})\b(?:\s?-\s?)?"))


@lru_cache(maxsize=1)
def _run_on() -> re.Pattern[str]:
    """A state with its country run on to it, as in "Dayton, OH United States" and "Austin, TX. USA"."""
    names = "|".join(sorted(score.US_STATES.values(), key=len, reverse=True))
    return re.compile(rf"(,\s*)?\b({'|'.join(score.US_STATES)}|(?i:{names}))\.?\s+(?=(?:USA?|(?i:United States(?: of America)?))\b)")


def _apart(capitals: bool, run: re.Match[str]) -> str:
    """The state and a comma, so the country is a part of its own. "Remote IN USA" is in no one state, nor is anything with
    a word for its code where it's all in `capitals`, unless a comma says so."""
    word = run[2] in ("IN", "OR", "ME", "OK", "HI") and ((capitals and not run[1]) or _NOWHERE.search(run.string, max(0, run.start() - 20), run.start()))
    return run[0] if word else f"{run[1] or ''}{run[2]}, "


@lru_cache(maxsize=20000)
def places_named(location: str) -> tuple[dict[str, Any], ...]:
    """Each place a posting lists, for Hide places on Prospects: its `text` and, for one in a US state, the `state`'s
    letters and the `town`, by every name it may go by (`normalize`), empty for a state alone, as "Remote - Texas" is.
    Whatever no state is sure to cover is a place of its own, so "Chicago, Austin, TX" is Austin in Texas and a Chicago
    in no state: hiding a posting for a place it isn't in is worse than showing one."""
    found: list[dict[str, Any]] = []
    # Runs of space as one, so no pattern here has them to try over and over.
    text = "\n".join(" ".join(line.split()) for line in _undot((location or "")[:MAX_READ]).splitlines())
    for place in _PLACES_APART.split(text):
        place, more = _MORE.subn("", place)
        kept = _NOT_THERE.sub("", place).strip(" ,-–(")
        if kept:
            # A code in small letters after a comma, as in "Austin, Tx", is still the state's.
            kept = re.sub(r"(,\s*)([A-Za-z]{2})(?=\s*(?:$|[,(]))", lambda m: m[1] + (m[2].upper() if m[2].upper() in score.US_STATES else m[2]), kept)
            kept = _run_on().sub(partial(_apart, kept.isupper()), kept)
            found += _in_states(kept) or _in_none(kept)
        elif place.strip(" ,-("):
            found.append({"text": place.strip(" ,-(")})
        if more:
            found.append({"text": "more places"})
    return tuple(found)


def _in_none(place: str) -> list[dict[str, Any]]:
    """One listed place in no US state. "London, Paris, Berlin" is three, where "London, England, UK" ends in its country."""
    # "Remote (US, Canada)" is open in the United States too, whatever you hide.
    areas = [part for part in map(_clean, _PARTS.split(place)) if part]
    abroad = [part for part in areas if part.lower() in score._BY_NAME or _WIDE.match(part)]
    if abroad and len(abroad) < len(areas) and all(part in abroad or _COUNTRY.match(part) for part in areas):
        return [{"text": part} for part in areas]
    parts = [part.strip() for part in place.split(",") if part.strip()]
    return [{"text": place}] if len(parts) < 3 or _ends_abroad(parts) else [{"text": part} for part in parts]


def _ends_abroad(parts: list[str]) -> bool:
    """Whether a place's parts end in a country, or in letters that may be one or a region's."""
    return parts[-1].lower() in score._BY_NAME or bool(re.fullmatch(r"[A-Z]{2,3}", parts[-1]))


def _nearest(states: list[str | None]) -> list[str | None]:
    """For each part, the nearest state named before it, or None."""
    found: list[str | None] = []
    held = None
    for state in states:
        found.append(held)
        held = state or held
    return found


def _in_states(place: str) -> list[dict[str, Any]]:
    """One listed place's towns, each in its state, and whatever else it names. Nothing when it names no state."""
    coded = _CODED.match(place)
    if coded and coded.group(1) in score.US_STATES:
        # A site's name may follow its town, as in "US-WI-Middleton-Parmenter St", and a dash may be the town's own.
        words = coded.group(2).split("-")[:5]
        town = list(dict.fromkeys(normalize("-".join(words[:size])) for size in range(len(words), 0, -1)))
        return [{"text": place, "state": coded.group(1), "town": town}]
    reading = score.place_code(place)[0]
    if reading == "country" or (reading == "either" and not _AN_AREA.search(place)):
        return []
    said, us_first = _state_ways()
    parts = _parts_of(us_first.sub(r"\1 - ", said.sub(r"\1", place)))
    if len(parts) == 1 and TOWN_NAMES.get(normalize(parts[0])) == "new york":
        parts.append("NY")
    # "Bethesda, Montgomery County, MD" is the town. A county alone beside its state is all there is to go on.
    parts = [part for part in parts if not re.search(r"\bcounty$", part, re.I)] if len(parts) > 2 else parts
    states = [_state(part) for part in parts]
    # "Delaware, OH", "New York, NY" and "Washington, DC" are towns with a state's name. "Texas, Florida" is two states, as
    # "Texas, FL" is once the Census list is here to say Florida has no Texas.
    for at in range(len(parts) - 1):
        held, beside = states[at], states[at + 1]
        if held and beside and len(parts[at]) > 2 and (held == beside or (held, beside) == ("WA", "DC")
                                                       or (len(parts[at + 1]) == 2 and (not have() or points(parts[at], beside)))):
            states[at] = None
    # The other way about, "US, NY, New York" and "US, DC, Washington" end in the town, but not "US, NY, New York State".
    if _US_FIRST.match(place) and not said.search(place):
        for at in range(1, len(parts)):
            if len(parts[at - 1]) == 2 and (states[at - 1], parts[at].lower()) in (("NY", "new york"), ("DC", "washington")):
                states[at] = None
    if not any(states):
        return []
    # "US, WI, Madison" and "Wisconsin - Madison" put each state before its towns. "New York, San Francisco" is two towns.
    first = bool(states[0])
    sure = not first or bool(_US_FIRST.match(place)) or bool(re.search(r"\s[-–—]\s", place))
    found: list[dict[str, Any]] = []
    runs: list[list[str]] = [[]]  # What else it names, each run of parts together, as "Toronto, Canada" is.
    towned: set[str] = set()
    # What's asked of the whole place is asked once: asked again for each part, a long list of them took quadratic time.
    area, slashed = bool(_AN_AREA.search(place)), "/" in place
    aheads = _nearest(states) if first else _nearest(states[::-1])[::-1]
    for at, part in enumerate(parts):
        if states[at] or _NO_TOWN.search(part):
            runs.append([])
            continue
        ahead = aheads[at]
        near = at - 1 if first else at + 1
        name = normalize(part)
        listed = bool(ahead and points(part, ahead))
        adjoins = sure and 0 <= near < len(states) and bool(states[near]) and not (slashed and f"{part}/" in place)
        # Once the Census list is here, a code nothing settles, as in "Calgary, CA", and "Tbilisi, Georgia" aren't the state's.
        abroad = have() and not listed and not area and (reading == "unsure" or parts[near:near + 1] == ["Georgia"])
        if ahead and (listed or (adjoins and not abroad)):
            found.append({"text": f"{part}, {ahead}", "state": ahead, "town": list(dict.fromkeys((name, TOWN_NAMES.get(name, name))))})
            towned.add(ahead)
            runs.append([])
        else:
            runs[-1].append(part)
    others = [text for run in runs if run for text in ([", ".join(run)] if _ends_abroad(run) else run)]
    alone = [{"text": score.US_STATES[state], "state": state, "town": []} for state in dict.fromkeys(filter(None, states)) if state not in towned]
    if others and not found and len(alone) == 1 and (reading == "unsure" or "Georgia" in parts) and have():
        return []
    # "Austin, TX (Remote)" and "New York, Remote" can be done from elsewhere, where "Remote, TX" is in Texas.
    if _REMOTE.search(place) and (found or re.search(r"\w\s*,\s*remote\b[^,]*$", place, re.I)):
        others.append("Remote")
    found += alone + [{"text": other} for other in others]
    if len(found) == 1:
        found[0]["text"] = place
    return found


@lru_cache(maxsize=20000)
def towns_beside(location: str) -> list[tuple[str, str]]:
    """Each (town, state) a posting's place names, each town with the state it's written beside and no other, nearest that
    state first. "Madison, AL / Chicago, IL" names no Madison in Illinois, which towns_and_states would guess at."""
    found: list[tuple[str, str]] = []
    for place in map(_undot, _LISTED.split((location or "")[:MAX_READ])):
        coded = _CODED.match(place)
        if coded and coded.group(1) in score.US_STATES:
            # A site's name may follow its town, as in "US-WI-Middleton-Parmenter St", and a dash may be the town's own.
            words = coded.group(2).split("-")
            found += [("-".join(words[:size]).strip(), coded.group(1)) for size in range(len(words), 0, -1)]
            continue
        split = _parts_of(place)
        states: list[str | None] = [None] * len(split)
        for at in range(len(split) - 1, -1, -1):
            # A state's name before a state is a town's: New York, NY and Washington, DC.
            if not (at + 1 < len(split) and states[at + 1] and len(split[at]) > 2):
                states[at] = _state(split[at])
        first = bool(states and states[0])  # "US, WI, Madison" puts each state before its towns.
        for at, state in enumerate(states):
            if not state:
                continue
            step, near = 1 if first else -1, at
            while 0 <= (near := near + step) < len(split) and not states[near]:
                if not re.fullmatch(r"[A-Z]{2}", split[near]):
                    found.append((split[near], state))
    return list(dict.fromkeys(found))


def towns(location: str) -> list[tuple[str, str]]:
    """Each town a place names, as (its name as it's compared, its state or ""): "Madison, Wisconsin | Toronto, ON" gives
    ("madison", "WI") and ("toronto", ""). A town abroad, or one written without its state, is the first part of its
    place. "Remote - US" names none."""
    found: list[tuple[str, str]] = []
    for place in _LISTED.split(location or ""):
        pairs = towns_and_states(place)
        if pairs:
            found.append((_town_name(pairs[0][0]), pairs[0][1]))
            continue
        parts = [_clean(part) for part in _PARTS.split(_ZIP_IN.sub(" ", _undot(place)))]
        parts = [part for part in parts if part and not _COUNTRY.match(part) and not _state(part)]
        if parts and _town_name(parts[0]):
            found.append((_town_name(parts[0]), ""))
    return found


def names_nowhere(location: str) -> bool:
    """Whether a posting's place names nowhere: nothing, or only the words boards put round a place and the US, as
    "Hybrid" and "On-site, United States" do."""
    return len(location) <= MAX_ALONE and not any(map(_said, _LISTED.split(location)))


# A job done from home, which says no more of where than "Hybrid" does. Beside a town it's as often the headquarters.
_FROM_HOME = re.compile(r"\bhome[\s-]+(?:office|based)\b", re.I)


def _said(place: str) -> list[str]:
    """What one place says, in its parts, without the words boards put round one (`_NOT_NAME`, `_FROM_HOME`) and the US."""
    return [part for part in map(_clean, _PARTS.split(_FROM_HOME.sub(" ", _undot(place)))) if part and not _COUNTRY.match(part)]


@lru_cache(maxsize=2)
def _all_names(stamp: FileStamp) -> frozenset[str]:
    """The name of every town on the Census list, in whichever state."""
    return frozenset(name for _state, name in _places(stamp))


def listed_anywhere(town: str) -> bool:
    """Whether the Census list has a town of this name in any state."""
    return _town_name(town) in _all_names(_stamp("place"))


@lru_cache(maxsize=5000)
def towns_alone(location: str) -> tuple[str, ...]:
    """The town each place a posting lists names, as it's compared, when none of them says more than a town, which may
    have the words boards put round one (`_NOT_NAME`) and the US: "Greater Boston", "Boston HQ" and "Boston, United
    States" give ("boston",). () when any says more, as a state, a country or a second town does."""
    found = []
    if len(location) > MAX_ALONE:
        return ()
    for place in _LISTED.split(location):
        if not place.strip():
            continue
        parts = _said(place)
        if len(parts) != 1 or not _town_name(parts[0]):
            return ()
        found.append(_town_name(parts[0]))
    return tuple(dict.fromkeys(found))


def _town_name(town: str) -> str:
    """A town's name as it's compared, with the other names TOWN_NAMES knows it by written as its own."""
    name = normalize(town)
    return TOWN_NAMES.get(name, name)


def same_town(one: str, other: str) -> bool:
    """Whether two places name a town in common. A state written on only one side doesn't tell them apart."""
    theirs = towns(other)
    return any(town == match and (not state or not other_state or state == other_state)
               for town, state in towns(one) for match, other_state in theirs)


def points(town: str, state: str) -> list[tuple[float, float]]:
    """Where a town is, from the kept list: more than one point when a state has two places of that name."""
    key = normalize(town)
    table = _places(_stamp("place"))
    # Run together as well, so "De Forest" finds the Census Bureau's "DeForest".
    return (table.get((state, key)) or table.get((state, key.replace(" ", "")))
            or table.get((state, ALIASES.get((state, key), ""))) or [])


def miles(a: tuple[float, float], b: tuple[float, float]) -> float:
    """The distance between two points on the earth, in miles, as the crow flies."""
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_MILES * math.asin(min(1.0, math.sqrt(h)))


# ---------- Home ----------


def _nearest_state(point: tuple[float, float]) -> str | None:
    """The state of the place nearest a point, for a home written as a ZIP code."""
    towns = _towns(_stamp("place"))
    if not towns:
        return None
    return min(towns, key=lambda town: miles(point, (town[2], town[3])))[0]


@lru_cache(maxsize=8)
def _home(home: str, places_stamp: FileStamp, zips_stamp: FileStamp) -> dict[str, Any] | None:
    home = " ".join(home.split())
    if ZIP.fullmatch(home):
        point = _zips(zips_stamp).get(home)
        if not point:
            return None
        return {"point": point, "state": _nearest_state(point), "label": f"ZIP code {home}"}
    for town, state in towns_and_states(home):
        found = points(town, state)
        if found:
            return {"point": found[0], "state": state, "label": f"{town}, {state}"}
    return None


def home(loc_cfg: dict[str, Any]) -> dict[str, Any] | None:
    """Where home is, as {"point", "state", "label"}, or None when it isn't set or isn't on the lists Pyrite has."""
    raw = str(loc_cfg.get("home") or "").strip()
    if not raw:
        return None
    return _home(raw, _stamp("place"), _stamp("zcta"))


def home_state(loc_cfg: dict[str, Any]) -> str | None:
    """The state you live in, as its abbreviation: read from home as you wrote it when it names one, so it's known
    before the Census list is downloaded."""
    raw = " ".join(str(loc_cfg.get("home") or "").split())
    return _home_state(raw, _stamp("place"), _stamp("zcta")) if raw else None


@lru_cache(maxsize=8)
def _home_state(raw: str, places_stamp: FileStamp, zips_stamp: FileStamp) -> str | None:
    pairs = towns_and_states(raw)
    if pairs:
        return pairs[0][1]
    found = _home(raw, places_stamp, zips_stamp)
    return found["state"] if found else None


def radius(loc_cfg: dict[str, Any]) -> float | None:
    value = loc_cfg.get("radius_miles")
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 < value <= MAX_RADIUS:
        return None
    return float(value)


@lru_cache(maxsize=50000)
def _distance(location: str, home_text: str, places_stamp: FileStamp, zips_stamp: FileStamp) -> float | None:
    found = _home(home_text, places_stamp, zips_stamp)
    if not found:
        return None
    return min((round(miles(found["point"], point), 1) for point in _points_beside(location, places_stamp)), default=None)


def distance(location: str, loc_cfg: dict[str, Any]) -> float | None:
    """How far the nearest place a posting names is from home, in miles, or None when home isn't set or no place it
    names is on the list."""
    raw = " ".join(str(loc_cfg.get("home") or "").split())
    if not raw or not location:
        return None
    return _distance(location, raw, _stamp("place"), _stamp("zcta"))


def within(location: str, loc_cfg: dict[str, Any]) -> bool:
    """Whether a place a posting names is within radius_miles of home."""
    limit = radius(loc_cfg)
    if limit is None:
        return False
    far = distance(location, loc_cfg)
    return far is not None and far <= limit


def at_home(location: str, loc_cfg: dict[str, Any]) -> bool:
    """Whether a posting names the town home is, written as a town and its state, with radius_miles set. That town is
    within any radius, so it counts as local by its name even while miles can't be measured, as before the Census list
    is downloaded. A home written as a ZIP code names no town until the list says where it is."""
    raw = " ".join(str(loc_cfg.get("home") or "").split())
    if not raw or radius(loc_cfg) is None:
        return False
    homes = towns_and_states(raw)
    if not homes:
        return False
    town, state = _town_name(homes[0][0]), homes[0][1]
    return any(_town_name(there) == town and where == state for there, where in towns_and_states(location))


# ---------- A city's area ----------


def area_miles(loc_cfg: dict[str, Any]) -> float:
    """How far past its edge a city you name reaches: area_miles under [location], or AREA_MILES. 0 is the city alone."""
    value = loc_cfg.get("area_miles")
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= MAX_AREA:
        return float(AREA_MILES)
    return float(value)


@lru_cache(maxsize=1024)
def city(place: str) -> tuple[str, str] | None:
    """The town and state a place you name is, as "Madison, WI" is, or None for one that's no single US town: a whole
    state, a town abroad, or one without its state."""
    found = towns_and_states(place)
    return found[0] if found and len(_LISTED.split(place)) == 1 else None


@lru_cache(maxsize=1024)
def _middle(place: str, stamp: FileStamp) -> list[tuple[tuple[float, float], float]]:
    """A city's middle and how far its edge is from it, more than once when a state has two of that name."""
    named = city(place)
    return [(point, _edges(stamp).get(point, 0.0)) for point in points(*named)] if named else []


@lru_cache(maxsize=20000)
def _points_beside(location: str, stamp: FileStamp) -> list[tuple[float, float]]:
    """The point of each town a posting's place names (towns_beside)."""
    return list(dict.fromkeys(point for town, state in towns_beside(location) for point in points(town, state)))


def area(location: str, places: Iterable[str], loc_cfg: dict[str, Any],
         stamp: FileStamp | None = None) -> tuple[str, float] | None:
    """The city among `places` whose area a posting is in, and how many miles it is from the city's middle, or None. The
    nearest city, when it's in the area of more than one."""
    reach = area_miles(loc_cfg)
    if not reach or not location:
        return None
    stamp = stamp or _stamp("place")
    found = _points_beside(location, stamp)
    near = [(far, place) for place in (places if found else ()) for middle, edge in _middle(place, stamp) for point in found
            if (far := miles(middle, point)) - edge <= reach]
    return (min(near)[1], round(min(near)[0], 1)) if near else None


def names_around(places: Iterable[str], loc_cfg: dict[str, Any]) -> dict[str, frozenset[str]]:
    """Each town in the area of a city among `places`, or within the miles set of home, by its name as it's compared, with
    the states it's there in. A town called what a state or a country is isn't here, since on its own it says that. {}
    with no Census list."""
    found = home(loc_cfg)
    reach = radius(loc_cfg)
    return _around(tuple(places), area_miles(loc_cfg), tuple(found["point"]) if found and reach is not None else None, reach or 0.0,
                   _stamp("place"))


@lru_cache(maxsize=16)
def _around(places: tuple[str, ...], reach: float, home_point: tuple[float, float] | None, home_reach: float,
            stamp: FileStamp) -> dict[str, frozenset[str]]:
    middles = [(middle, reach + edge) for place in places for middle, edge in _middle(place, stamp)] if reach else []
    if home_point:
        middles.append((home_point, home_reach))
    found: dict[str, set[str]] = {}
    for state, name, lat, lon in _towns(stamp) if middles else ():
        # A degree of latitude is 69 miles, which leaves out most of the list before the slower measure.
        if any(abs(lat - middle[0]) * 69 <= far + 1 and miles(middle, (lat, lon)) <= far for middle, far in middles):
            town = _town_name(name)
            if not _state(town) and town not in score._BY_NAME:
                found.setdefault(town, set()).add(state)
    return {town: frozenset(states) for town, states in found.items()}


def _cities(cfg: dict[str, Any]) -> list[str]:
    """The cities named in search.toml that have an area: under `places`, and the preferred ones."""
    loc, promote = cfg.get("location"), cfg.get("promote")
    loc = loc if isinstance(loc, dict) else {}
    promoted = promote.get("cities") if isinstance(promote, dict) else None
    named = [*score._plain(loc.get("places")),
             *(str(item.get("name") or "") for item in (promoted if isinstance(promoted, list) else []) if isinstance(item, dict))]
    return [name for name in named if city(name)] if area_miles(loc) else []


def waiting(cfg: dict[str, Any]) -> bool:
    """Whether something in search.toml is measured in miles, from home or from a city you name, and the list that
    measures them isn't here yet, so places are judged by name alone for now."""
    loc = cfg.get("location")
    return unmeasured(loc if isinstance(loc, dict) else {}) or (not have("place") and bool(_cities(cfg)))


def outgrown(cfg: dict[str, Any]) -> bool:
    """Whether a city you name is measured by a list kept before Pyrite kept each place's land, so from its middle and not
    its edge."""
    stamp = _stamp("place")
    return bool(stamp[1]) and not _edges(stamp) and bool(_cities(cfg))


def towns_near(loc_cfg: dict[str, Any], limit: int = TOWNS_SHOWN) -> dict[str, Any] | None:
    """How many other places on the list are within the radius of home, and the nearest few with their miles, or None
    when there's no home or radius to measure from."""
    found, reach = home(loc_cfg), radius(loc_cfg)
    if not found or reach is None:
        return None
    near = []
    for state, name, lat, lon in _towns(_stamp("place")):
        far = miles(found["point"], (lat, lon))
        # The town home is in is at 0 miles, and says nothing.
        if 0.5 <= far <= reach:
            near.append((far, name, state))
    near.sort()
    return {"count": len(near), "towns": [{"name": name, "state": state, "miles": round(far)} for far, name, state in near[:limit]]}


def unmeasured(loc_cfg: dict[str, Any]) -> bool:
    """Whether home and radius_miles are set but a list that measures from them isn't here yet, so places are judged by
    name alone for now."""
    raw = str(loc_cfg.get("home") or "").strip()
    if not raw or radius(loc_cfg) is None:
        return False
    return not have("place") or (ZIP.fullmatch(raw) is not None and not have("zcta"))


def problems(cfg: dict[str, Any]) -> list[str]:
    """What's wrong with home and radius_miles under [location], as search.toml holds them."""
    loc = cfg.get("location")
    if not isinstance(loc, dict):
        return []
    found = []
    raw = loc.get("home")
    if raw is not None and not isinstance(raw, str):
        found.append(f"home under [location] is {raw!r}, which needs to be a town and its state in quotes, as "
                     "\"Madison, WI\", or a ZIP code in quotes, as \"53703\".")
    value = loc.get("radius_miles")
    if value is not None and (isinstance(value, bool) or not isinstance(value, int | float) or not 0 < value <= MAX_RADIUS):
        found.append(f"radius_miles under [location] is {value!r}, which needs to be a number of miles from 1 to {MAX_RADIUS}.")
    value = loc.get("area_miles")
    if value is not None and (isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= MAX_AREA):
        found.append(f"area_miles under [location] is {value!r}, which needs to be a number of miles from 0 to {MAX_AREA}.")
    return found


def ensure_for(cfg: dict[str, Any]) -> str | None:
    """Download the lists that home and the radius, or a city you name, need, if they aren't here yet, before postings
    are judged. Returns why they couldn't be, or None. Nothing is downloaded until one of those is set."""
    loc = cfg.get("location") or {}
    raw = str(loc.get("home") or "").strip()
    from_home = bool(raw) and radius(loc) is not None
    if not from_home and not _cities(cfg):
        return None
    try:
        ensure("place")
        if outgrown(cfg):
            # Best effort: the list that's here still measures, from each city's middle.
            with _lock, contextlib.suppress(Unavailable):
                fetch("place")
        if from_home and ZIP.fullmatch(raw):
            ensure("zcta")
    except Unavailable as err:
        # A network's own reason ends with no full stop, and what's said here is followed by another sentence.
        what = "Distances from home weren't" if from_home else "The towns around the cities you name weren't"
        said = f"{what} measured: {str(err).strip()}"
        return said if said.endswith((".", "!", "?", "…")) else f"{said}."
    return None
