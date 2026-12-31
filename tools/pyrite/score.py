"""Deterministic filtering and ranking. Claude only judges what gets through here."""
import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from functools import lru_cache
from itertools import pairwise
from typing import Any

from . import nearby, phrases, quality
from .util import FileStamp

# Which scoring the postings in a database were scored with. Raise it by one in any change that alters what `evaluate`,
# `quality.rejection` or `discover.gate` returns for a posting already stored: its score, reasons, flags, track, or whether
# it's kept. The next sweep then rescores the prospects nobody has acted on, so none keeps an old score or a reason in old
# words. Changes to `freshness`, `promotion` and `signals` don't need it, since the dashboard works those out afresh on
# every load. A change to search.toml needs nothing here either: `settings_key` notices it.
# The line says why it was last raised, so two branches that both raise it conflict when they merge, rather than sharing
# one number (#831).
VERSION = 19  # 19: near home a posting is kept for its words though no role type takes its title
# The first that keeps a posting naming your town with no state (names_your_town). One left out before it is read again.
TOWN_ALONE_VERSION = 10
# The first that counts a city as its area, keeps a preferred city's postings outside yours, and takes a title with no
# senior word near home. One left out for its title or place before it is read again.
AREA_VERSION = 11
# The first that takes a town around a place of yours, named with no state, as one that may be yours, and a town's state in
# words, or, since 15, every town in a state you list, or, since 16, each town and country a place names, and a plain title's
# plural. The same is read again.
SUBURB_VERSION = 16
# The first that keeps a posting near home whose title no role type takes, and a remote one whose title only lacks a senior
# word, for the words it asks for. The same is read again.
OTHER_TITLE_VERSION = 19

# What each part of a filter score is worth. `reach` works out from these what a posting can score at all.
TITLE_POINTS = 25
LEVEL_POINTS = {"top": 10, "mid": 5}
PLACE_POINTS = {"local": 15, "remote": 10, "unknown": 3}
KEYWORD_CAP = 40
# The share of the most those words can give that keeps a posting near home whose title no role type takes, and a remote
# one whose title only lacks a senior word. Set on 12,000 real postings: 0.3 kept the jobs their titles hid and left out the
# rest of the same offices, and 0.6 the few remote ones that asked for the search's own mix.
OTHER_TITLE_SHARE, NO_LEVEL_SHARE = 0.3, 0.6
# How far over min_score a posting kept only for its preferred city must score, unless relocate_min_score says.
MOVING_MARGIN = 10
# What the points for the keywords under [scoring] say: the posting asks for what you listed. They were "skills", which
# read as skills on your record (#561). A reason stored in the old words is said in these, by said_now().
KEYWORDS_SAID = "asks for what you listed"
_KEYWORDS_WAS = re.compile(r"^skills (?=[+-]?\d+(?::|$))")
# And what a title none of them takes says, from before a [[track]] was called a role type everywhere.
_ROLE_TYPE_WAS = re.compile(r"^(no )track(?= for this title \+0$)")


def said_now(reason: str) -> str:
    """A score reason as this version words it, for one stored by an older one on a job no rescore reaches."""
    return _ROLE_TYPE_WAS.sub(r"\1role type", _KEYWORDS_WAS.sub(f"{KEYWORDS_SAID} ", reason))


# Countries and regions abroad. Their cities are `deadline._TOWNS_ABROAD`, but for Vancouver, which Washington has too.
FOREIGN = re.compile(
    r"\b(canada|canadian|vancouver,?\s*(bc|british)|ontario|(?<!new\s)mexico|brazil|argentina|colombia|"
    r"uk|u\.k\.|united kingdom|england|ireland|germany|france|spain|italy|netherlands|sweden|switzerland|poland|"
    r"romania|czech|israel|india|karnataka|china|taiwan|japan|korea|singapore|malaysia|philippines|"
    r"vietnam|thailand|indonesia|australia|new zealand|emea|apac|latam|europe|asia|"
    r"portugal|denmark|norway|finland|austria|belgium|luxembourg|greece|"
    r"hungary|bulgaria|serbia|croatia|slovakia|slovenia|ukraine|estonia|latvia|lithuania|scotland|"
    r"turkey|uae|united arab emirates|saudi arabia|egypt|south africa|nigeria|kenya|chile|"
    r"costa rica|uruguay|pakistan|bangladesh|sri lanka|hong kong)\b",
    re.I,
)
US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
    "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii",
    "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi",
    "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey",
    "NM": "New Mexico", "NY": "New York", "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma",
    "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
    "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
    "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
}
# A state as boards write it: the abbreviation in capitals, so "in" and "or" stay words, or the name in any case.
_STATE = rf"(?:(?:{'|'.join(US_STATES)})\b|(?i:{'|'.join(sorted(US_STATES.values(), key=len, reverse=True))})\b)"
US_MARKER = re.compile(r"\b(united states|u\.s\.a?\.?|usa|us)\b|\bremote\s*[-,:(]?\s*us\b", re.I)
REMOTE = re.compile(r"\b(remote|work from home|virtual|distributed|anywhere)\b", re.I)
# A remote role open only to one state or area: "Remote - CA", "REMOTE (Texas)", "Remote, MA" or "CA - Remote". Any two
# capitals after "Remote" count, as they always have, since a country code there is no better.
STATE_LIMITED = re.compile(
    rf"(?i:remote)\s*(?:[-–,:]\s*|\(\s*)(?:(?!US\b|USA\b)[A-Z]{{2}}\b|SF\b|(?i:bay area)|{_STATE})|{_STATE}\s*[-–(]\s*(?i:remote)\b"
)
# The same limit with the state first, or after "in": "Connecticut, Remote", "US, WI, Remote" and "Remote in CT" (#907). New
# York and Washington by name may be the cities, so those stay open.
STATE_THEN_REMOTE = re.compile(
    rf"\s*(?:(?:(?:USA?|U\.S\.(?:A\.)?|United States)\s*[-–,:]\s*)?(?!New York\s*,|Washington\s*,)({_STATE})\s*[-–,:]\s*(?i:remote)"
    rf"|(?i:remote)\s+(?i:in|within|from)\s+(?!New York\b|Washington\b)({_STATE})|(?i:remote)\s+({'|'.join(US_STATES)}))\s*")
# A US state just after a foreign place's name makes it the American namesake: Dublin, CA or Peru, Indiana.
STATE_AFTER = re.compile(rf"[\s,(\-–]+({_STATE})")
# Unless that "state" is the country's own code, as in "Vancouver, BC, CA" or "Karnataka, IN". Ontario, CA is the
# Californian city, since boards write the province "ON" or in full.
COUNTRY_CODES = {
    "CA": ("canada", "canadian", "vancouver"),
    "DE": ("germany",),
    "IN": ("india", "karnataka"),
    "IL": ("israel",),
    "CO": ("colombia",),
    "AR": ("argentina",),
    "ID": ("indonesia",),
}
# What boards write for a posting in more than one place, or anywhere in the country, that names none of them.
_SITES = r"(?:locations?|sites?|offices?|cities|places|states)"
MULTI_LOCATION = re.compile(rf"^\s*(?:\d+\s+(?:more\s+)?{_SITES}|(?:multiple|various|several|many)(?:\s+(?:u\.?s\.?|united states))?"
                            rf"(?:\s+{_SITES})?|nation-?wide|country-?wide)\s*$", re.I)
# A board's own words for where the work is done, read one choice at a time: "Remote or hybrid" offers both.
_CHOICE = re.compile(r"\s+or\s+|\s*[/|]\s*", re.I)
_AT_HOME = r"(?:remote(?:ly)?|virtual(?:ly)?|(?:work(?:ing)?|based) (?:from|at) home|wfh|tele-?(?:work|commut)\w*|home[- ]based|distributed|anywhere)"
WORKPLACES = (
    ("onsite", re.compile(rf"\b(?:not?|non|never|without|isn['’]t)\b[\s-]*(?:\w+\s+){{0,2}}{_AT_HOME}\b|"
                          rf"\b{_AT_HOME}(?:\s+(?:work|option|eligible))?\s*[-–:?]?\s*(?:is\s+)?(?:no|not|none)\b|\bineligible\b", re.I)),
    ("hybrid", re.compile(r"\b(?:hybrid|partial(?:ly)?|partly|occasional(?:ly)?|sometimes|(?:\d|one|two|three|four)\s+days?)\b|"
                          r"(?<!\d)\d{1,2}\s?%|"
                          rf"\b(?:on-?\s?site|in[- ]?(?:office|person)|office)\b(?:\s+\w+){{0,2}}\s+with\s+(?:\w+\s+){{0,2}}{_AT_HOME}\b", re.I)),
    ("remote", re.compile(rf"\b{_AT_HOME}\b", re.I)),
    ("onsite", re.compile(r"\b(?:on-?\s?site|in[- ]?(?:office|person)|office)\b", re.I)),
)
# What such a field says besides where the work is, which "no", "occasional" and "10%" belong to: travel, moving, a visa.
_ASIDE = re.compile(
    r"\b(?:(?:no|not|some|any|with|without|and|up|to|about|around|under|occasional(?:ly)?|minimal|limited|light|little|infrequent|regular"
    r"|\d{1,2}(?:\s*[-–]\s*\d{1,2})?\s?%(?:\s+of)?|\w+\s+days?)[\s-]+){1,5}(?:travel(?:l?ing)?|relocation|visas?|sponsorship)\b(?:\s+(?:sponsorship|assistance|required|offered))*"
    r"|\btravel(?:l?ing)?(?:\s+(?:is|required|up|to|about|of|occasional(?:ly)?|sometimes|no))*[\s:]*(?:\d{1,2}(?:\s*[-–]\s*\d{1,2})?\s?%)?"
    r"|\bnot\s+hybrid\b", re.I)


def workplace_kind(said: str) -> str:
    """A board's workplace field as one of remote, hybrid, onsite or "": employers on Workday write their own words in
    it, as "Fully Remote" and "Non-Remote Posting" (#763). The best of the choices it offers, for one that offers more."""
    said = _ASIDE.sub(" ", (said or "")[:nearby.MAX_READ].replace("_", "-"))
    found = [next((kind for kind, words in WORKPLACES if words.search(part)), "") for part in _CHOICE.split(said)]
    return next((kind for kind in ("remote", "hybrid", "onsite") if kind in found), "")


# The country a board files a remote job under, beside a place that names none: "Remote (India)". A no-break space stands before
# it, which reads as any other, and tells it from a place the posting itself gives so, as "Remote (India)" with a plain one.
_BOARD_COUNTRY = re.compile(r"\u00a0\(([^()|;]+)\)$")


def with_country(place: str, country: str) -> str:
    """A remote job's place with the country its board files it under, to be shown."""
    return f"{place}\u00a0({country})"


def split_country(location: str) -> tuple[str, str]:
    """A posting's own place, which is all the filters read, and the country with_country put beside it, or ""."""
    found = _BOARD_COUNTRY.search(location or "")
    return ((location or "")[:found.start()], found[1]) if found else (location or "", "")


# "Boston, MA +2 more", "Boston, MA & New York, NY" and "boston, ma" as places listed the usual way.
_MORE = re.compile(rf"\s*(?:\+|&|\band\b|,)\s*(\d+)\s+(?:more|others?)(?:\s+{_SITES})?\s*(?=$|[|;)])", re.I)
_AND = re.compile(rf"(,\s*{_STATE})\s+(?:&|and)\s+(?=[A-Z])")
_LOWER_CODE = re.compile(r"(?<=[a-z]),\s*([a-z]{2})(?=\s*(?:$|[|;,/]))")


def _as_listed(location: str) -> str:
    """A posting's place with each place it lists apart and its states in capitals, as the filters read them."""
    location = split_country(location)[0]
    if len(location) > nearby.MAX_READ:
        return location  # Nobody lists places at this length, and reading it this way would be slow.
    if location.islower():
        location = _LOWER_CODE.sub(lambda found: f", {found[1].upper()}" if found[1].upper() in US_STATES else found[0], location)
    return _AND.sub(r"\1 | ", _MORE.sub(r" | \1 locations", location))
# Countries a place you list may end in, with the other ways boards write each: its codes, in capitals so "in", "it"
# and "no" stay words, and its own name for itself. A place such as "Berlin, Germany" matches "Berlin", "Berlin, DE"
# and "DE-Berlin" too (plain_pattern).
COUNTRIES = {
    "Germany": ("DE", "DEU", "Deutschland"), "United Kingdom": ("UK", "GB", "GBR", "Great Britain", "England", "Scotland", "Wales"),
    "England": ("UK", "GB", "GBR", "United Kingdom", "Great Britain"), "Scotland": ("UK", "GB", "GBR", "United Kingdom", "Great Britain"),
    "Wales": ("UK", "GB", "GBR", "United Kingdom", "Great Britain"), "Ireland": ("IE", "IRL"), "France": ("FR", "FRA"),
    "Spain": ("ES", "ESP", "España"), "Italy": ("IT", "ITA", "Italia"), "Netherlands": ("NL", "NLD", "Holland"),
    "Belgium": ("BE", "BEL"), "Switzerland": ("CH", "CHE", "Schweiz", "Suisse"), "Austria": ("AT", "AUT", "Österreich"),
    "Poland": ("PL", "POL", "Polska"), "Portugal": ("PT", "PRT"), "Sweden": ("SE", "SWE", "Sverige"),
    "Norway": ("NO", "NOR", "Norge"), "Denmark": ("DK", "DNK", "Danmark"), "Finland": ("FI", "FIN", "Suomi"),
    "Czech Republic": ("CZ", "CZE", "Czechia"), "Czechia": ("CZ", "CZE", "Czech Republic"), "Romania": ("RO", "ROU"),
    "Greece": ("GR", "GRC"), "Hungary": ("HU", "HUN"), "Ukraine": ("UA", "UKR"), "Turkey": ("TR", "TUR", "Türkiye"),
    "Canada": ("CA", "CAN"), "Mexico": ("MX", "MEX", "México"), "Brazil": ("BR", "BRA", "Brasil"), "Argentina": ("AR", "ARG"),
    "Colombia": ("CO", "COL"), "Chile": ("CL", "CHL"), "India": ("IN", "IND"), "Israel": ("IL", "ISR"),
    "Japan": ("JP", "JPN"), "South Korea": ("KR", "KOR", "Korea"), "China": ("CN", "CHN"), "Taiwan": ("TW", "TWN"),
    "Singapore": ("SG", "SGP"), "Australia": ("AU", "AUS"), "New Zealand": ("NZ", "NZL"), "South Africa": ("ZA", "ZAF"),
    "United Arab Emirates": ("AE", "ARE", "UAE"), "Philippines": ("PH", "PHL"), "Indonesia": ("ID", "IDN"),
}
# Canada's provinces as boards write them, which make a bare town Canadian: London, ON is not London, England.
PROVINCES = ("AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT", "Alberta", "British Columbia",
             "Manitoba", "New Brunswick", "Newfoundland", "Nova Scotia", "Ontario", "Quebec", "Québec", "Saskatchewan")
# The codes of a country's own states, Länder, provinces or cantons, as boards write them after a town. Many are another
# country's code too, or a US state's: "Gurugram, HR" is Haryana, not Croatia, "Munich, BY" Bavaria, not Belarus, and
# "Chennai, TN" Tamil Nadu, not Tennessee. After a town in that country, such a code doesn't say it's somewhere else.
REGIONS = {
    "India": "AN AP AR AS BR CH CG CT DD DL DN GA GJ HP HR JH JK KA KL LA LD MH ML MN MP MZ NL OD OR PB PY RJ SK TG TN "
             "TR TS UK UP UT WB",
    "Germany": "BW BY BE BB HB HH HE MV NI NW RP SL SN ST SH TH",
    "Brazil": "AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO",
    "Italy": "AG AL AN AO AP AQ AR AT AV BA BG BI BL BN BO BR BS BT BZ CA CB CE CH CL CN CO CR CS CT CZ EN FC FE FG FI FM "
             "FR GE GO GR IM IS KR LC LE LI LO LT LU MB MC ME MI MN MO MS MT NA NO NU OR PA PC PD PE PG PI PN PO PR PT PU "
             "PV PZ RA RC RE RG RI RM RN RO SA SI SO SP SR SS SU SV TA TE TN TO TP TR TS TV UD VA VB VC VE VI VR VT VV",
    "Spain": "AN AR AS CN CB CL CM CT CE EX GA IB RI MD ML MC NC PV VC AB AL AV BA BI BU CA CC CO CR CS CU GC GI GR GU HU "
             "LE LO LU MA MU NA OR PM PO SA SE SG SO SS TE TF TO VA VI ZA",
    "Switzerland": "ZH BE LU UR SZ OW NW GL ZG FR SO BS BL SH AR AI SG GR AG TG TI VD VS NE GE JU",
    "Netherlands": "NH ZH UT GE GD NB LI OV FL FR GR DR ZE",
    "Austria": "ST",
    "Australia": "NSW VIC QLD WA SA TAS ACT NT",
    "Mexico": "CDMX DF NL BC BCS QR JAL QRO SLP GTO AGS YUC CHIH SON COAH TAM VER PUE MEX EDOMEX",
    "Canada": " ".join(code for code in PROVINCES if code.isupper()),
}
# Italy's and Spain's province codes are seldom written after a town, and many are US states' too, so there the state
# wins: "Valencia, CA" is the Californian town, not Valencia in the province of Cádiz. After a town, `_town_abroad` holds
# every country's codes that are US states' to the same rule.
_REGIONS_OF = {country: frozenset(code for code in codes.split() if country not in ("Italy", "Spain") or code not in US_STATES)
               for country, codes in REGIONS.items()}
# Each country COUNTRIES lists, by its codes and its other names: "UK" and "GB" are the United Kingdom, "Deutschland"
# is Germany.
_BY_CODE: dict[str, str] = {}
_BY_NAME = {name.lower(): name for name in COUNTRIES}
for _name, _others in COUNTRIES.items():
    for _other in _others:
        if _other.isupper():
            _BY_CODE.setdefault(_other, _name)
        else:
            _BY_NAME.setdefault(_other.lower(), _name)


@dataclass
class Verdict:
    keep: bool
    reason: str = ""
    score: int = 0
    track: str = ""
    location_kind: str = ""
    reasons: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)


def parse_date(value) -> date | None:
    """The day a date or timestamp falls on here. A timestamp is turned to this computer's time zone first: a posting
    published at 00:00 UTC on the 7th went up on the 6th anywhere in the Americas, where today is the 6th too."""
    text = str(value or "").strip()
    try:
        if len(text) > 10:
            moment = datetime.fromisoformat(text)
            return moment.astimezone().date() if moment.tzinfo else moment.date()
        return date.fromisoformat(text)
    except ValueError:
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None


def _named(name: str) -> str:
    """A pattern for a plain name as a whole word, so "Acme" doesn't catch "Acmeville"."""
    return rf"(?<!\w){re.escape(name)}(?!\w)"


@lru_cache(maxsize=1024)
def _compiles(pattern: str) -> bool:
    """Whether a pattern under [promote] can be read. One that can't is passed over, since it only orders what you see.
    store.promote_compiles() leaves it out of the settings and names it."""
    try:
        re.compile(pattern)
    except re.error:
        return False
    return True


@lru_cache(maxsize=20000)
def _mentions(terms: tuple[str, ...], text: str) -> int:
    """Cached because the dashboard ranks every job on every refresh, and descriptions rarely change."""
    # Most postings name none of an industry's terms, and one read of the text says so.
    if not _any(terms, text):
        return 0
    return sum(len(re.findall(term, text, re.I)) for term in terms)


def _in_industry(industry: dict[str, Any], job: dict[str, Any], mentions_needed: int) -> bool:
    """Postings have no industry field, so this judges from the employer and the text.

    A passing mention isn't enough: "customers in automotive and aerospace" doesn't make
    an automotive job, and neither does a degree list. A term in the employer's name or
    the title is.
    """
    company, title = job.get("company") or "", job.get("title") or ""
    if _any([_named(name) for name in industry.get("companies", [])], company):
        return True
    terms = [term for term in industry.get("terms", []) if _compiles(term)]
    if _any(terms, f"{company}\n{title}"):
        return True
    return _mentions(tuple(terms), job.get("description") or "") >= mentions_needed


def _table(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


@lru_cache(maxsize=1024)
def _city_pattern(name: str, _places: FileStamp) -> str:
    """A preferred city's name as a pattern: with its state, written any way a board writes the two, as a place of yours
    is, and without one, the name as a whole word."""
    return plain_pattern(name, place=True) if _qualified(name) else _named(name)


def _city_name(item: dict[str, Any]) -> str:
    """What a preferred city is called: its name, or its pattern when that's all search.toml gives it (#900)."""
    return str(item.get("name") or item.get("match"))


def _city_said(item: dict[str, Any]) -> bool:
    """Whether a preferred city says which one of its name it is: by its state, its country, or a pattern."""
    name = str(item.get("name") or "")
    return bool(item.get("match") or nearby.city(name) or (name and _qualified(name)))


def preferred_cities(location: str, cfg: dict[str, Any], sure: bool = False, description: str = "",
                     link: str = "") -> list[dict[str, Any]]:
    """The cities under [promote] a posting's place is in, or is in the area of (nearby.area), or may be, as "Chicago" may
    be "Chicago, IL" (_only_your_town). `sure` leaves out one that doesn't say which city of its name it is."""
    found: list[dict[str, Any]] = []
    if not location:
        return found
    loc_cfg, stamp = _table(cfg.get("location")), nearby._stamp("place")
    for item in _tables(_table(cfg.get("promote")).get("cities")):
        name = str(item.get("name") or "")
        if not (name or item.get("match")) or (sure and not _city_said(item)):
            continue
        if (_names_city(item, location, stamp)
                or (nearby.city(name) and (nearby.area(location, (name,), loc_cfg, stamp)
                                           or lists_your_town(location, (name,), description, link)))):
            found.append(item)
    return found


def _names_city(item: dict[str, Any], location: str, stamp: tuple[str, float, int]) -> bool:
    """Whether a posting's place names this preferred city itself, rather than somewhere near it."""
    match, name = item.get("match"), str(item.get("name") or "")
    if match and _compiles(match):
        return bool(re.search(match, location, re.I))
    return bool(name and re.search(_city_pattern(name, stamp), location, re.I))


def _city_that_counts(cities: list[dict[str, Any]], location: str, cfg: dict[str, Any]) -> dict[str, Any]:
    """Of the preferred cities with a posting's points, the one to name (#864): one its place names, then the nearest,
    then the first on your list."""
    if len(cities) == 1:
        return cities[0]
    loc_cfg, stamp = _table(cfg.get("location")), nearby._stamp("place")

    def key(item: dict[str, Any]) -> tuple[bool, float]:
        name = str(item.get("name") or "")
        near = nearby.area(location, (name,), loc_cfg, stamp) if nearby.city(name) else None
        return not (_names_city(item, location, stamp) or lists_your_town(location, (name,))), near[1] if near else math.inf
    return min(cities, key=key)


def promotion(job: dict[str, Any], cfg: dict[str, Any]) -> tuple[int, list[str], list[str], list[str]]:
    """Priority points for the cities and industries you named under [promote].

    Returns (points, the names that count, reasons, the other cities it's in the area of). Each list counts once, at its
    best match, so a posting naming five preferred cities doesn't outrank one naming the right one.
    """
    rules = cfg.get("promote") or {}
    points, names, reasons, too = 0, [], [], []

    location = job.get("location") or ""
    cities = preferred_cities(location, cfg)
    if cities:
        given = [c.get("points", rules.get("city_points", 0)) for c in cities]
        gained = max(given)
        points += gained
        one = _city_that_counts([c for c, its in zip(cities, given, strict=True) if its == gained], location, cfg)
        names.append(_city_name(one))
        too = [_city_name(c) for c in cities if c is not one]
        reasons.append(f"Preferred city {_city_name(one)} {gained:+d}")

    needed = rules.get("mentions_needed", 3)
    industries = [i for i in rules.get("industry", []) if _in_industry(i, job, needed)]
    if industries:
        gained = max(i.get("points", rules.get("industry_points", 0)) for i in industries)
        points += gained
        names += [i["name"] for i in industries]
        reasons.append(f"Preferred industry {', '.join(i['name'] for i in industries)} {gained:+d}")

    return points, names, reasons, too


def freshness(job: dict[str, Any], cfg: dict[str, Any], today: date, swept_at: str | None = None) -> dict[str, Any]:
    """How new a listing is, how often it has come back, whether it's a real opening, and the priority that gives it.

    This only orders what you see. Whether a posting is kept stays with the filter score.
    Pass the whole row, since preferred industries are judged from the description. `swept_at`
    is when the latest full sweep started: a listing it didn't see is one nobody has confirmed is up.
    """
    rules = cfg["freshness"]
    # The earliest date on record, so a repost can't make an old job look new.
    first = parse_date(job.get("first_posted_at") or job.get("posted_at"))
    from_board = job.get("source_key") not in (None, "", "seed", "manual")
    # A board can move a date forward without Pyrite seeing it happen, but the job was up when the sweep first found it.
    # That's a floor only: with no date at all, the day it was found says nothing about how new it is.
    seen = parse_date(job.get("first_seen")) if from_board else None
    if first and seen and seen < first:
        first = seen
    age = max((today - first).days, 0) if first else None
    known_for = max((today - seen).days, 0) if seen else None
    reposts, redates = job.get("reposts") or 0, job.get("redates") or 0
    changes = reposts + redates

    reasons = []
    points = 0
    if age is not None:
        points = next((p for limit, p in rules["age_points"] if age <= limit), rules["older_points"])
        when = "today" if age == 0 else "yesterday" if age == 1 else f"{age} days ago"
        reasons.append(f"Posted {when} {points:+d}")
    penalty = min(reposts * rules["repost_penalty"] + redates * rules["redate_penalty"], rules["max_penalty"])
    if penalty:
        reasons.append(f"Reposted {reposts}, re-dated {redates} -{penalty}")
    promoted_points, promoted, promoted_reasons, promoted_too = promotion(job, cfg)
    reasons += promoted_reasons

    ghost = []
    if age is not None and age >= rules["ghost_age_days"]:
        ghost.append(f"listed for {age} days")
    elif age is None and known_for is not None and known_for >= rules["ghost_age_days"]:
        ghost.append(f"listed for at least {known_for} days")
    if changes >= rules["ghost_repost_count"]:
        ghost.append(f"reposted or re-dated {changes} times")
    elif changes and age is not None and age >= rules["ghost_age_if_reposted"]:
        ghost.append(f"reposted or re-dated after {age} days")
    # In the posting's own words. The sweep drops postings that say there's no opening; these are ones it kept or you added.
    description = job.get("description") or ""
    ghost += [said for said in (quality.not_an_opening(job.get("title") or "", description), quality.evergreen(description)) if said]
    unconfirmed = bool(from_board and swept_at and not job.get("posting_closed_at") and (job.get("last_seen") or "") < swept_at)

    return {
        "age_days": age,
        "rank": (job.get("score") or 0) + points - penalty + promoted_points,
        "promoted": promoted,
        # The other preferred cities it's in the area of, which Settings counts it under. No row names them.
        "promoted_too": promoted_too,
        "is_new": age is not None and age <= rules["new_days"] and not changes and not ghost and not unconfirmed,
        # The latest full sweep didn't see it: its board failed, left the watch list, or Workday's search left it out unanswered.
        "unconfirmed": unconfirmed,
        "ghost_risk": bool(ghost),
        "ghost_reason": ", ".join(ghost),
        # Workday adds -1, -2 and so on to a link when a requisition has more than one posting. A hint, so it costs no points.
        "may_be_repost": not changes and (job.get("source_key") or "").startswith("workday:")
        and bool(re.search(r"_[^_/]*\d-\d{1,2}$", job.get("source_id") or "")),
        "freshness_reasons": reasons,
    }


# A group number or name would point at another pattern's group once they're joined, and a flag such as (?i) must open
# the whole pattern, so patterns with any of these are read one at a time.
_UNJOINABLE = re.compile(r"\\\d|\(\?P[=<]|\(\?<\w|\(\?[a-zA-Z]+\)")


@lru_cache(maxsize=1024)
def _either(patterns: tuple[str, ...], flags: int) -> re.Pattern[str] | None:
    """The patterns joined into one, so a text is read once rather than once for each, or None if they can't be."""
    if any(_UNJOINABLE.search(p) for p in patterns):
        return None
    try:
        return re.compile("|".join(f"(?:{p})" for p in patterns), flags)
    except re.error:
        return None


def _any(patterns, text, flags=re.I):
    patterns = tuple(patterns)
    if not patterns:
        return False
    joined = _either(patterns, flags)
    if joined is None:
        return any(re.search(p, text, flags) for p in patterns)
    return joined.search(text) is not None


# What may come between plain words: spaces, commas, hyphens, periods and parentheses, so "St. Louis" matches
# "St Louis" and "Madison, WI" matches "Madison (WI)".
_BETWEEN = r"[\s,\-–.()]+"


def _words(words: list[str]) -> str:
    return _BETWEEN.join(re.escape(word) for word in words)


def _state_at_end(words: list[str]) -> tuple[list[str], str] | None:
    """The words before a US state that ends a place, such as "Madison, WI" or "Raleigh, North Carolina", and the
    state as its abbreviation. None when the place doesn't end in a state, or is only a state."""
    names = {name.lower(): abbr for abbr, name in US_STATES.items()}
    for size in (3, 2, 1):
        if len(words) > size:
            tail = " ".join(words[-size:])
            abbr = tail.upper() if size == 1 and tail.upper() in US_STATES else names.get(tail.lower())
            if abbr:
                return words[:-size], abbr
    return None


def regions(country: str) -> frozenset[str]:
    """The codes of a country's own regions (REGIONS), by its name as COUNTRIES has it or by one of its codes."""
    return _REGIONS_OF.get(_BY_CODE.get(country, country), frozenset())


def plain_pattern(phrase: str, place: bool = False) -> str:
    """A pattern for words written plainly, such as "Springfield, IL" or "data engineer": each word whole, in any case,
    with any spaces, commas, hyphens, periods or parentheses between them. So "springfield il" and "Springfield,IL"
    match the first, and "Big Data Engineer" the second, but "Springfielder" and "data engineering" don't.

    A `place` that ends in a US state matches it written either way and on either side, so "Madison, WI" also matches
    "Madison, Wisconsin, United States" and "US-WI-Madison". One that ends in a country, by its name or its code
    (COUNTRIES, or any country's two-letter code), matches with the country written any of its ways, on either side,
    or left out, so "Berlin, Germany" also matches "Berlin, DE", "DE-Berlin" and "Berlin", and "London, UK" matches
    "London, England, United Kingdom". The town alone doesn't match where a US state, Canadian province or other
    country follows it, as in "Berlin, NH" or "London, ON", unless that code is one of the country's own regions, as HR
    is Haryana's in "Gurugram, HR".

    A code that is a US state's and a country's too, as DE, is read as `place_code` says: "Hamburg, DE" is in Germany
    and "Wilmington, DE" in Delaware."""
    phrase = str(phrase)
    if not place:
        return _plain_pattern(phrase, place)
    # The Census list's time is part of the answer, as a town it has in a state is that state's (_town_abroad).
    return _plain_pattern(phrase, place, place_code(phrase)[0], nearby._stamp("place"))


def _place_words(phrase: str) -> list[str]:
    return re.findall(r"[^\s,\-–.()]+", phrase)


def place_code(phrase: str) -> tuple[str, str]:
    """How a place you list that ends in a code both a US state and a country have, as "Hamburg, DE", is read:
    ("country", the country) or ("state", the state's name), with ("unsure", the state's name) when nothing says which,
    which is read as the state, as it always was. ("", "") for any other place. It's the reading `deadline` gives a
    posting's place, with nothing but the place to go on: a town Pyrite knows abroad, a town the Census list has in the
    state, a region's code before it. A town the list, once it's here, has nothing of in the state is ("either", the
    state's name), which matches both: the list has no neighbourhoods or areas, such as "Bay Area, CA", and dropping
    the postings in a place you listed is worse than keeping some from its namesake."""
    words = _place_words(phrase)
    if len(words) < 2 or words[-1] not in COUNTRY_CODES:
        return "", ""
    return _place_code(phrase, words[-1], nearby._stamp("place"))


@lru_cache(maxsize=1024)
def _place_code(phrase: str, code: str, _places: FileStamp) -> tuple[str, str]:
    from . import deadline  # Imported here, as it imports this module.
    found = deadline.state_or_country(code, phrase, stamp=_places)
    if found and (deadline._known_abroad(code, phrase) or deadline._region_between(phrase, code)):
        return "country", _BY_CODE[code]
    return ("either" if found else "state" if found is False else "unsure"), US_STATES[code]


# A state before a town is the town's only when no other town comes before the state: "WI - Madison" and "US, WI, Madison",
# but not "Cleveland, OH, Columbus, GA", which names no Columbus, OH (#762). So a state just after a word that isn't one
# boards put there is that word's, however the two are set apart.
_BEFORE_STATE = ("US", "USA", "U.S.", "States", "America", "Remote", "Hybrid", "site", "Office")
_STATE_FIRST = "".join("(?:" + "|".join([rf"(?<![\w.]{sep})", *(rf"(?<=\b{re.escape(word)}{sep})" for word in _BEFORE_STATE)]) + ")"
                       for sep in (r",\s", ",", r"\s", r"\s[-–]\s", "[-–]", r"\s\(", r"\s/\s", "/"))


@lru_cache(maxsize=4096)
def _plain_pattern(phrase: str, place: bool, reading: str = "", _places: FileStamp = ("", 0.0, 0)) -> str:
    words = _place_words(phrase)
    if not words:
        return r"(?!)"
    split = _state_at_end(words) if place and reading != "country" else None
    if not split:
        country = _country_at_end(words) if place else None
        if country:
            town, name = country
            pattern = _town_abroad(town, name)
            # NL, PE, NU, SK and YT are a Canadian province's or territory's too, so either reading counts.
            if words[-1] in PROVINCES and name != "Canada":
                pattern = rf"(?:{pattern})|(?:{_town_abroad(town, 'Canada')})"
            return pattern
        return rf"(?<!\w){_words(words)}(?!\w)"
    town, abbr = split
    state = rf"(?:{re.escape(abbr)}|{_words(US_STATES[abbr].split())})"
    pattern = rf"(?<!\w)(?:{_words(town)}{_BETWEEN}{state}|{_STATE_FIRST}{state}{_BETWEEN}{_words(town)})(?!\w)"
    if reading == "either":
        pattern = rf"(?:{pattern})|(?:{_town_abroad(town, _BY_CODE[abbr])})"
    return pattern


def _country_at_end(words: list[str]) -> tuple[list[str], str] | None:
    """The words before a country that ends a place, such as "Berlin, Germany", "Berlin, Deutschland" or "London,
    UK", and the country as COUNTRIES names it. A country's two-letter code that COUNTRIES doesn't list, as EE in
    "Tallinn, EE", is the code itself. None when the place doesn't end in one, or is only a country. A code that is a
    US state's, a US territory's or a Canadian province's alone isn't a country's here."""
    from . import deadline  # Its list of every country's code. Imported here, as it imports this module.
    for size in (3, 2, 1):
        if len(words) > size and (name := _BY_NAME.get(" ".join(words[-size:]).lower())):
            return words[:-size], name
    code = words[-1]
    if len(words) > 1 and code.isupper():
        if code in _BY_CODE:
            return words[:-1], _BY_CODE[code]
        if (code in deadline._COUNTRY_CODES and code not in US_STATES and code not in deadline._MONTH_FIRST_CODES
                and code not in ("US", "EU")):
            return words[:-1], code
    return None


def country_of(said: str) -> str:
    """The country COUNTRIES lists by one of its codes, in capitals, or its names: "India" for "IN". "" for one it doesn't."""
    return _BY_CODE.get(said) or _BY_NAME.get(said.lower(), "")


def _country_name(name: str) -> str:
    """A country's code in capitals only, or a name in any case, as a pattern."""
    return rf"(?-i:{re.escape(name)})" if name.isupper() else _words(re.findall(r"[^\s,\-–.()]+", name))


# Where one place in a list ends and the next begins, for what follows a town: "Valencia | Porto, Portugal" or
# "Valencia or Porto, Portugal" doesn't put Valencia in Portugal.
_SAME_PLACE = r"(?:(?!\s(?:or|and)\s)[^|;/\n])*?"
# Regions rather than countries, which say nothing against a town: "Valencia (Remote - EMEA)".
_REGIONS = r"(?:latin america|south america|central america|latam|europe|emea|eu|america)(?!\w)"


def _town_abroad(town: list[str], country: str) -> str:
    """plain_pattern's pattern for a town and the country after it, as COUNTRIES names it or as a bare code. The town
    alone matches unless another country follows it in the same place: right after it as a code ("Valencia, VE"), or
    anywhere after it by name ("Valencia, Carabobo, Venezuela"), whether or not COUNTRIES lists that country. Its own
    country after it wins over both, as in "Valencia, VC, Spain", and so does a code that is one of its own regions
    (REGIONS), as in "Gurugram, HR". A region's code that is a US state's too, as OR in "Salem, OR", is the state
    where Pyrite or the Census list knows the town there (`deadline.in_us`), unless the country follows it, as in
    "Salem, OR, India". Elsewhere it's the region, as WA is in "Perth, WA" and TN in "Chennai, TN". A country known only
    by its code has no name here to tell from the rest, so another country's name after the town doesn't rule it out."""
    from . import deadline  # Its list of every country's code and name. Imported here, as it imports this module.
    own = (country, *COUNTRIES.get(country, ()))
    mine = regions(country)
    mine = frozenset(code for code in mine if code not in US_STATES or not deadline.in_us(" ".join(town), code))
    either = "|".join(_country_name(name) for name in own)
    others = [name for name in COUNTRIES if name not in own and not set(COUNTRIES[name]) & set(own)]
    codes = sorted(code for code in deadline._COUNTRY_CODES if code not in own and code not in mine)
    # Codes in capitals only, even where the pattern is read in any case, so "Berlin or Munich" isn't Berlin, Oregon.
    beyond = [*map(_country_name, (*(state for state in US_STATES if state not in mine), *US_STATES.values(), "USA", "US",
                                   "United States", "U.S.A.", "U.S.")),
              *map(_country_name, others), *map(_country_name, codes),
              *(map(_country_name, [p for p in PROVINCES if p not in mine]) if country != "Canada" else ())]
    # Every country by name, less the regions and the town's own country, read in any case.
    world = deadline._COUNTRY_NAME.pattern.replace("(?P<month>", "(?:")
    named = rf"(?<!\w)(?!(?:{either})(?!\w)|{_REGIONS})(?i:{world})"
    elsewhere = rf"(?!{_SAME_PLACE}{named})" if country in COUNTRIES else ""
    alone = (rf"{_words(town)}(?:(?={_SAME_PLACE}(?<!\w)(?:{either})(?!\w))"
             rf"|(?!{_BETWEEN}(?:{'|'.join(beyond)})(?!\w)){elsewhere})")
    # "Remote, UK" is no town: "Remote" alone is a remote role anywhere, which the remote rules judge.
    if REMOTE.fullmatch(" ".join(town)):
        alone = "(?!)"
    return rf"(?<!\w)(?:{_words(town)}{_BETWEEN}(?:{either})|(?:{either}){_BETWEEN}{_words(town)}|{alone})(?!\w)"


def _plain(value) -> list[str]:
    """A list of plain phrases from search.toml, tolerating one phrase written without the brackets."""
    return [value] if isinstance(value, str) else [str(item) for item in value or []]


def local_patterns(loc_cfg: dict[str, Any]) -> list[str]:
    """[location]'s patterns under `local`, and its plain place names under `places`, as patterns."""
    return list(loc_cfg.get("local", [])) + [plain_pattern(place, place=True) for place in _plain(loc_cfg.get("places"))]


def title_patterns(track: dict[str, Any]) -> list[str]:
    """A [[track]]'s patterns under `title`, and its plain job-title words under `titles`, as patterns."""
    return list(track.get("title", [])) + [title_pattern(words) for words in _plain(track.get("titles"))]


# What a title's level is written as, after the job: "Software Engineer II", "Technician 3".
_TITLE_LEVEL = re.compile(r"[IVX]+|\d+", re.I)


@lru_cache(maxsize=4096)
def title_pattern(phrase: str) -> str:
    """plain_pattern for a role type's job title, with the job as one or many: "registered nurse" matches "Registered
    Nurses - ICU" too, and "director of nursing" matches "Directors of Nursing". Only what lets a posting in is read
    this widely. What leaves one out, such as a title you never want or a dealbreaker, is matched as you wrote it."""
    words = _place_words(str(phrase))
    if not words:
        return r"(?!)"
    job = len(words) - 1
    while job and _TITLE_LEVEL.fullmatch(words[job]):
        job -= 1
    jobs = {job, *(at - 1 for at, word in enumerate(words) if at and word.lower() == "of")}
    return rf"(?<!\w){_BETWEEN.join(_one_or_many(word) if at in jobs else re.escape(word) for at, word in enumerate(words))}(?!\w)"


def _one_or_many(word: str) -> str:
    """A pattern for a noun and its plural, whichever it's written as."""
    if len(word) < 2 or not word.isalpha():
        return re.escape(word)
    one = re.escape(word)
    for ending, less, more in (("[^aeiou]ies", 3, "(?:y|ies)"), ("(?:ch|sh|ss|x|z)es", 2, "(?:es)?"), ("men", 3, "m[ae]n"),
                               ("man", 3, "m[ae]n"), ("person", 6, "(?:persons?|people)"), ("[^aeiou]y", 1, "(?:y|ies)"),
                               ("(?:ch|sh|ss|x|z)", 0, "(?:es)?"), ("(?:us|is|ics)", 0, "")):
        if re.search(rf"{ending}$", word, re.I):
            return one[:len(one) - less] + more
    if word[-1] in "sS":
        return one[:-1] + "s?" if len(word) > 4 else one
    return one + "s?"


# Where one place ends and the next begins inside a place a posting lists between "|" or ";": " or ", or a slash with
# spaces round it, as in "Chicago, IL or Hamburg, DE" and "Austin, TX / Hamburg, DE". Not "and", which is in names such
# as "Trinidad and Tobago", nor a slash with no spaces, as in "Toronto/ON".
_PLACE_SPLIT = re.compile(r"\s+or\s+|\s+/\s+", re.I)
_US_STATE = re.compile(rf"(?<![A-Za-z]){_STATE}")


def _foreign(text: str) -> bool:
    """Whether a place is outside the US. A foreign name with a US state after it is an American town of that name. The
    cities abroad are the deadline's, by name, as "Hamburg" and "Lyon" are (`deadline.city_abroad`), and by a code a US
    state or territory shares with their country, as "Hamburg, DE" and "Bratislava, SK" are (`deadline.town_abroad`)."""
    from . import deadline  # Imported here, as it imports this module.
    for found in FOREIGN.finditer(text):
        state = STATE_AFTER.match(text, found.end())
        if not state:
            return True
        abbr = state.group(1) if state.group(1) in US_STATES else ""
        if abbr and found.group(0).lower().split(",")[0] in COUNTRY_CODES.get(abbr, ()):
            return True
    return deadline.city_abroad(text) or deadline.town_abroad(text)


def _all_foreign(text: str) -> bool:
    """Whether a place a posting lists is outside the US (_foreign). One that lists more, joined by "or" or a slash
    (_PLACE_SPLIT), is open from the US when one of them names a US state and isn't abroad, as "Chicago, IL" in "Hamburg,
    Germany or Chicago, IL". One the lists don't know, as Vancouver in "Toronto or Vancouver", leaves it abroad."""
    if not _foreign(text):
        return False
    return not any(_US_STATE.search(part) and not _foreign(part) for part in _PLACE_SPLIT.split(text))


def _open_from_home(place: str, home_state: str | None) -> bool:
    """Whether a remote role open only to one state is open to you, because it's the state you live in."""
    if not home_state:
        return False
    return bool(re.search(rf"(?<![A-Za-z]){home_state}(?![A-Za-z])", place)
                or re.search(rf"\b{US_STATES[home_state]}\b", place, re.I))


def _state_closed(place: str, loc_cfg: dict[str, Any]) -> bool:
    """Whether one place is remote only in a state written before it, or after "in" (STATE_THEN_REMOTE), that isn't yours.
    It's open while Pyrite doesn't know which are: where you live, or without that, where the places you list are."""
    found = STATE_THEN_REMOTE.fullmatch(place)
    if not found:
        return False
    home = nearby.home_state(loc_cfg)
    states = {home} if home else {state for towns in _your_towns(_your_places(loc_cfg)).values() for _, state in towns}
    return bool(states) and nearby._state(found[1] or found[2] or found[3]) not in states


def read_place(location: str, description: str = "", link: str = "", cfg: dict[str, Any] | None = None,
               states: bool = False, yours: tuple[str, ...] | None = None) -> str:
    """A posting's place as the filters judge it: each code a US state shares with a country that the posting's pay
    (`description`), its `link` or the places you list say is the country's written as the country, as its deadline
    reads it (`deadline.written_out`). "Kassel, DE" paying in euros is "Kassel, Germany". With `states`, one read as the
    state, as where nothing says, is written as the state: "Kassel, Delaware". `yours` are the places read as yours,
    [location]'s places when left out."""
    return _readings(location, description, link, cfg, yours)[states]


def _readings(location: str, description: str = "", link: str = "", cfg: dict[str, Any] | None = None,
              yours: tuple[str, ...] | None = None, stamp: FileStamp | None = None) -> tuple[str, str]:
    """read_place's place, without and with `states`."""
    from . import deadline  # Imported here, as it imports this module.
    location = _as_listed(location or "")
    if yours is None:
        yours = tuple(_plain(((cfg or {}).get("location") or {}).get("places")))
    return deadline.readings(location, description or "", link or "", yours, stamp)


@lru_cache(maxsize=1024)
def _qualified(place: str) -> bool:
    """Whether a place you list ends in a state or a country after a town, as "Salem, India" does and "Salem" doesn't."""
    words = _place_words(place)
    return len(words) > 1 and bool(_state_at_end(words) or _country_at_end(words))


# A place you list that is a whole state: "Ohio", "OH", "US-OH", "State of Ohio" or "Ohio, USA". New York and Washington by name
# are the cities unless "State" is with them.
_WHOLE_STATE = re.compile(
    r"(?:(?:US|USA|United States)[\s,\-–]+)?(?:(?:all\s+of|anywhere\s+in)\s+)?(?:(?P<of>(?:the\s+)?(?:whole\s+)?state\s+of)\s+)?"
    rf"(?:(?P<code>{'|'.join(US_STATES)})|(?P<name>{'|'.join(US_STATES.values())})(?P<said>\s+state)?)(?:\s*\(whole state\))?"
    r"(?:[\s,\-–]+(?:US|USA|United States(?: of America)?))?", re.I)
# What reads as a US state and isn't one: a state of Mexico, and the country with its towns.
_NO_US_STATE = {"CA": re.compile(r"\bbaja california\b", re.I),
                "GA": re.compile(r"\b(?:tbilisi|batumi|kutaisi|rustavi|zugdidi)\b|\brepublic of georgia\b|\bgeorgia\s*\(country\)", re.I)}
# The codes that are words too. In a place all in capitals, one counts only set apart: not in "WORK IN OFFICE".
_WORD_CODES = frozenset(("IN", "OR", "ME", "OK", "HI", "LA"))
# Where one place in a list ends and the next begins, with a slash or a line between them too: "Austin, TX / Dayton, OH".
_LISTED_APART = re.compile(r"[|;\n•·]|\s+(?:or|and|&|/)\s+")


@lru_cache(maxsize=1024)
def whole_state(place: str) -> str:
    """The code of the state a place you list is the whole of, as "Ohio" and "OH" are Ohio's, or ""."""
    found = _WHOLE_STATE.fullmatch(" ".join(place.replace(".", "").split()))
    if not found:
        return ""
    if found["code"]:
        return found["code"].upper()
    name = found["name"].lower()
    return "" if name in ("new york", "washington") and not (found["of"] or found["said"]) else nearby._state_names()[name]


@lru_cache(maxsize=20000)
def _in_state(states: str, code: str, _places: FileStamp) -> bool:
    """Whether a posting lists a place in a US state, given as read_place reads it with `states`, so "Bengaluru, IN" is in
    India by now."""
    return any(_piece_in_state(piece, code) for piece in _LISTED_APART.split(states[:nearby.MAX_READ]) if piece.strip())


def _piece_in_state(piece: str, code: str) -> bool:
    """Whether one place is in a state: where a town's state, or a state alone, is read so (nearby.places_named), where its
    code stands in it, or where its name does and no other state is named. "Central Ohio" is in Ohio. "Ohio City, TX" isn't,
    nor is "Charleston, West Virginia" in Virginia."""
    from . import deadline  # Imported here, as it imports this module.
    if code in _NO_US_STATE and _NO_US_STATE[code].search(piece):
        return False
    if (region := _regions_abroad(code)) and region.search(piece):
        return False
    named = nearby.places_named(piece)
    here = [each["town"] for each in named if each.get("state") == code]
    # A city Pyrite knows abroad before a region's code there, as in "Chennai, TN".
    away = [towns for towns in here if any(deadline._codes_abroad(code, town) and not deadline.in_us(town, code) for town in towns)]
    if here:
        return len(away) < len(here)
    others = any(each.get("state") for each in named)
    # Beside another state, only a code set apart is one: not in "VA Hospital, Dayton, OH".
    before, after = ((r"(?:^|[,(/–-])\s*", r"(?=\s*(?:$|[,)/–-]))") if others or (code in _WORD_CODES and piece.isupper())
                     else (r"(?<!\w)", r"(?!\w)"))
    if re.search(f"{before}{code}{after}", piece):
        return not _foreign(piece)
    return not others and re.search(rf"(?<!\w)(?<!\bwest ){_words(US_STATES[code].split())}(?!\w)", piece, re.I) is not None


@lru_cache(maxsize=len(US_STATES))
def _regions_abroad(code: str) -> re.Pattern[str] | None:
    """What says a state's code is a region's abroad: the region's country beside it, as in "Perth, WA, Australia" and
    "BR-SC-Joinville", or for one that is also its country's, a region of it, as in "CA-ON-Toronto"."""
    ways = [rf"^\s*{code}-(?:{'|'.join(sorted(regions(code) - US_STATES.keys()))})-"] if regions(code) else []
    for country, codes in _REGIONS_OF.items():
        if code in codes:
            names = "|".join(_country_name(name) for name in (country, *COUNTRIES[country]) if name not in US_STATES)
            ways.append(rf"(?<!\w){code}[\s,()\d–-]+(?:{names})(?!\w)|(?<!\w)(?:{names})[\s,()–-]+{code}(?!\w)")
    return re.compile("|".join(ways)) if ways else None


def place_matchers(places: tuple[str, ...], stamp: FileStamp | None = None,
                   whole_states: bool = False) -> tuple[tuple[str, re.Pattern[str], str], ...]:
    """Each place you list with its pattern and what a posting's place is matched against: "read", the place with each
    code a US state shares with a country read as the country written out (read_place), for plain words, so a
    refused "Illinois" matches "Chicago, Illinois" but not "Chicago, IL"; "states",
    the place with every such code written out, for a place of yours that ends in a state or a country, so "Salem, IN",
    which the Census list has in Indiana, isn't your "Salem, India"; or "either", that or the place as the posting
    writes it, for a place of yours that ends in such a code with nothing to say which it means (place_code), as
    "Kassel, DE" before the Census list, which matches a posting's "Kassel, DE" whatever that pays. With `whole_states`, as
    where you'll work is read, a state you list is matched as every place in it (whole_state), by its code here."""
    return _place_matchers(tuple(places), stamp or nearby._stamp("place"), whole_states)


@lru_cache(maxsize=256)
def _place_matchers(places: tuple[str, ...], _places: FileStamp, whole_states: bool) -> tuple[tuple[str, re.Pattern[str], str], ...]:
    found = []
    for place in places:
        mode = ("either" if place_code(place)[0] == "unsure" else "states") if _qualified(place) else "read"
        if whole_states:
            mode = whole_state(place) or mode
        found.append((place, re.compile(plain_pattern(place, place=True), re.I), mode))
    return tuple(found)


def matched_place(matchers: tuple[tuple[str, re.Pattern[str], str], ...], raw: str, read: str, states: str,
                  stamp: FileStamp | None = None) -> str | None:
    """The first place of `place_matchers` that a posting's place matches, given as it's written (`raw`) and read
    (read_place, without and with `states`), or None."""
    for place, pattern, mode in matchers:
        if mode in US_STATES:
            if _in_state(states, mode, stamp or nearby._stamp("place")):
                return place
        elif pattern.search(read if mode == "read" else states) or (mode == "either" and pattern.search(raw)):
            return place
    return None


def code_notes(places: list[str]) -> list[str]:
    """What a place you list ending in a code that is a US state's and a country's too, as "Kassel, DE", matches when
    nothing says which it means (place_code): a posting that writes it the same way, whatever that pays, and the town in
    the state, but not the town in the country. A city Pyrite knows abroad, or a town Pyrite knows in the state or the
    Census list has there, as Chicago in "Chicago, IL", says which, and needs no note. CA after a town is left alone,
    since Canada's towns are written with their province."""
    notes = []
    for place in places:
        reading, state = place_code(place)
        words = _place_words(place)
        if reading not in ("unsure", "either") or words[-1] == "CA":
            continue
        town = " ".join(words[:-1])
        country = _BY_CODE[words[-1]]
        if reading == "unsure":
            notes.append(f"“{place}” matches a posting that writes “{place}” and one in {town}, {state}, since nothing "
                         f"says it's in {country}. If you mean {country}, write “{town}, {country}”, and write "
                         f"“{town}, {state}” to stop this note.")
        else:
            notes.append(f"“{place}” counts as {town} in {country} and in {state}, since the Census Bureau's list has no "
                         f"{town} in {state}. Write “{town}, {country}” or “{town}, {state}” to say which.")
    return notes


def your_place(location: str, cfg: dict[str, Any], description: str = "", link: str = "") -> str | None:
    """The first place you list that a posting's place matches, as classify_location matches them (place_matchers),
    or None."""
    matchers = place_matchers(tuple(_plain((cfg.get("location") or {}).get("places"))), whole_states=True)
    if not matchers:
        return None
    raw = split_country(location)[0]
    return matched_place(matchers, raw, *_readings(raw, description, link, cfg))


@lru_cache(maxsize=1024)
def _your_towns(places: tuple[str, ...]) -> dict[str, list[tuple[str, str]]]:
    """Each town in these places that has its state with it, by its name as it's compared: as written, and the state."""
    found: dict[str, list[tuple[str, str]]] = {}
    for place in places:
        for town, state in nearby.towns_and_states(place)[:1]:
            found.setdefault(nearby._town_name(town), []).append((town, state))
    return found


def names_your_town(location: str, loc_cfg: dict[str, Any], description: str = "", link: str = "", workplace: str = "") -> bool:
    """Whether a posting's place is only your town, or one in your area by the Census list, with no state, as "Boston" or
    "Boston HQ" is when "Boston, MA" is a place of yours, or your home with miles set. It could be another Boston, so it's
    no more than a place Pyrite isn't sure of, and not even that where something says it's another: the posting's pay or
    link, as in `deadline.state_or_country`; the town written with another state in the posting, and never with yours
    (_states_said); or, for a town better known abroad, as Dublin is to someone in Dublin, OH, anything that says it's there
    (`deadline.says_abroad`). A remote role (`workplace`, or its place) isn't in your town whatever it names."""
    if REMOTE.search(location) or workplace_kind(workplace) == "remote":
        return False
    return _only_your_town(location, _your_places(loc_cfg), description, link, nearby.names_around(_plain(loc_cfg.get("places")), loc_cfg))


def _your_places(loc_cfg: dict[str, Any]) -> tuple[str, ...]:
    """The places you list, and your home with miles set."""
    home = [str(loc_cfg["home"])] if loc_cfg.get("home") and nearby.radius(loc_cfg) is not None else []
    return (*_plain(loc_cfg.get("places")), *home)


def lists_your_town(location: str, places: tuple[str, ...], description: str = "", link: str = "",
                    around: dict[str, frozenset[str]] | None = None) -> bool:
    """Whether one of the places a posting lists, read alone, is only a town of `places` with no state, as "Boston | Atlanta |
    Denver (United States)" has your Denver (#763), or of the towns `around` them (nearby.names_around). Enough to keep it,
    and less than names_your_town says of its place. The rest of the list may say it's another country's (_listed_abroad)."""
    listed = [each for place in nearby._LISTED.split(location[:nearby.MAX_READ]) if place.strip()
              for each in ([place] if _only_your_town(place, places, description, link, around) else _apart(place, nearby._stamp("place")))]
    yours = [place for place in listed if _only_your_town(place, places, description, link, around)]
    return bool(yours) and not _listed_abroad(yours, [place for place in listed if place not in yours], places)


# What else stands between two towns a posting lists, and the places with an "and" in their own name.
_ALSO_LISTED = re.compile(r"\s*/\s*|\s+(?:and|&)\s+", re.I)
_ONE_NAME = re.compile(r"\b(?:trinidad\s+(?:and|&)\s+tobago|antigua\s+(?:and|&)\s+barbuda|bosnia\s+(?:and|&)\s+herzegovina)\b", re.I)


@lru_cache(maxsize=20000)
def _apart(place: str, _places: FileStamp) -> tuple[str, ...]:
    """The towns in one place a posting lists, as "Dallas/Madison", "Dallas and Madison" and "Austin, Madison, New York City
    (United States)" have several, or the place as it is. "Madison, Alabama" and "Madison/Ontario" are one, and so is
    "Madison, New York", which has a Madison. A town with no state takes a later one's where that state has it too, as in
    "Madison and Huntsville, AL"."""
    from . import deadline  # Imported here, as it imports this module.
    pieces = [place] if _ONE_NAME.search(place) else [piece for piece in _ALSO_LISTED.split(place) if piece.strip()]
    alone = [said[0] if len(said := nearby._said(piece)) == 1 else "" for piece in pieces]
    if len(pieces) > 1 and (any(_is_area(said) for said in alone if said) or any(one and two and _of_a_country(one, two) for one, two in pairwise(alone))):
        return (place,)
    found = [each for piece in pieces for each in _by_commas(piece)]
    later: list[str] = []
    for at in range(len(found) - 1, -1, -1):
        states = [state for _town, state in nearby.towns_beside(found[at])]
        if not states and (theirs := next((state for state in later for town in nearby.towns_alone(found[at]) if deadline.in_us(town, state)), None)):
            found[at] = f"{found[at]}, {theirs}"
        later += states
    return tuple(found)


def _is_area(part: str) -> bool:
    """Whether a part of a place is a state, a province or a country, and not a town. New York and Washington may be either."""
    return ((nearby._state(part) is not None and part.lower() not in ("new york", "washington"))
            or part in PROVINCES or part.lower() in _BY_NAME or part in _BY_CODE or FOREIGN.fullmatch(part) is not None)


# Counties and states abroad that share their names with US towns, after a town they have: "Boston, Lincolnshire". One that
# is as well known as a US city, as Norfolk and Durham are, isn't here.
_REGIONS_ABROAD = frozenset(("berkshire", "cheshire", "cumbria", "hampshire", "lancashire", "lincolnshire", "northumberland", "surrey", "sussex",
                             "wiltshire", "yorkshire", "queensland", "tasmania", "victoria"))


def _of_a_country(town: str, after: str) -> bool:
    """Whether the name after a town is the country or the region abroad that it's in, though a US town has that name too, as in
    "Lima, Peru" and "Melbourne, Victoria". Chicago and Lincolnshire, and Houston and Victoria, are two towns of one state."""
    from . import deadline  # Imported here, as it imports this module.
    if deadline._COUNTRY_NAME.fullmatch(after) or after.lower() in ("russia", "cuba"):
        return True
    return after.lower() in _REGIONS_ABROAD and (nearby.normalize(town), after.lower()) not in (("chicago", "lincolnshire"), ("houston", "victoria"))


def _by_commas(piece: str) -> list[str]:
    """The towns commas join in a place, where each part is a town Pyrite knows, or the place as it is."""
    from . import deadline  # Imported here, as it imports this module.
    towns = [said for part in piece.split(",") if (said := nearby._said(part))]
    if len(towns) < 2 or any(len(said) > 1 or _is_area(said[0]) for said in towns):
        return [piece]
    for at, (town,) in enumerate(towns):
        state = nearby._state(town)
        # "Boston, New York" is two cities, as _states_said reads it, and "Madison, New York" is one, in New York, as is anything
        # the country follows.
        if at and state and (not nearby.have() or deadline.in_us(towns[at - 1][0], state) or (at == len(towns) - 1 and US_MARKER.search(piece))):
            return [piece]
        if at and _of_a_country(towns[at - 1][0], town):
            return [piece]
        if not (state or nearby.listed_anywhere(town) or deadline.known_abroad(nearby._town_name(town))
                or any(deadline._known_us(town, code) for code in deadline._TOWNS_US)):
            return [piece]
    return [town for (town,) in towns]


def _listed_abroad(yours: list[str], others: list[str], places: tuple[str, ...]) -> bool:
    """Whether a list of places with towns of yours that have no state, `yours`, is abroad by the `others` in it. Beside a place
    or a country abroad, a town better known there isn't yours, as in "Dublin | Ireland" and "Dublin | London", nor is one
    that's only near you, as Ottawa is to Findlay, OH, when the list names a country abroad and nowhere in the US, as
    "Ottawa | Canada | Toronto" does, or it's the one place that isn't abroad. A town you list yourself is kept then, as
    in "Boston | London" and "Boston | Canada", since an employer can have an office in each."""
    from . import deadline  # Imported here, as it imports this module.
    abroad = [_foreign(place) or _is_country(place) for place in others]
    towns = {town for place in yours for town in nearby.towns_alone(place)}
    if any(abroad) and all(map(deadline.known_abroad, towns)):
        return True
    if not towns.isdisjoint(_your_towns(places)):
        return False
    if any(map(_is_country, others)) and not any(US_MARKER.search(place) or (_US_STATE.search(place) and not _foreign(place)) for place in others):
        return True
    return bool(others) and all(abroad) and len(towns) == 1


def _is_country(place: str) -> bool:
    """Whether a place is only a country abroad, by a name or a code that isn't a US state's (COUNTRIES)."""
    said = nearby._said(place)
    return len(said) == 1 and (said[0].lower() in _BY_NAME or (said[0] in _BY_CODE and said[0] not in US_STATES))


def _only_your_town(location: str, places: tuple[str, ...], description: str = "", link: str = "",
                    around: dict[str, frozenset[str]] | None = None) -> bool:
    """names_your_town, of the places given, and of the towns `around` them by name, each with its states. With no `around`,
    as for a preferred city, a town better known abroad is left as abroad."""
    from . import deadline  # Imported here, as it imports this module.
    yours = _your_towns(places)
    a_place_of_yours, around = around is not None, around or {}
    towns = nearby.towns_alone(location) if yours or around else ()
    if not towns or any(town not in yours and town not in around for town in towns):
        return False
    if FOREIGN.search(location) or (not a_place_of_yours and any(map(deadline.known_abroad, towns))):
        return False
    pays = deadline._pay_currencies(description)
    if pays and "USD" not in pays:
        return False
    named = 0
    for town in towns:
        written = yours.get(town, [])
        states = frozenset(state for _, state in written) | around.get(town, frozenset())
        said, mine = _states_said(tuple(dict.fromkeys([name for name, _ in written] or [town])), states, description, nearby._stamp("place"))
        abroad = deadline.known_abroad(town)
        if not mine and (said or (abroad and deadline.says_abroad(abroad, description, link))):
            return False
        named += mine
    # Its own words, or pay in dollars, over its link: an employer abroad has offices here.
    return bool(pays) or named == len(towns) or deadline.link_country(link) in (None, "US")


# What follows a state's name when it's only the next in a list of places, as in "Boston, Texas, and California", and not
# when that next one has its own state, as in "Portland, Oregon and Seattle, Washington".
_LIST_GOES_ON = (rf"(?!\s*(?:,\s*(?:and\s+|or\s+|&\s*)?|(?:and|or|&)\s+|/\s*)(?!(?:USA?|U\.S\.|United States)\b)[A-Z]"
                 rf"(?![\w .'’-]{{0,30}},\s*{_STATE}))")
_STATE_NAMES = "|".join(sorted((name for name in US_STATES.values()), key=len, reverse=True))
_PROVINCE_NAMES = "|".join(sorted((name for name in PROVINCES if not name.isupper()), key=len, reverse=True))
_PROVINCE_CODES = "|".join(code for code in PROVINCES if code.isupper())
_NOT_A_SCHOOL = r"(?!\s+(?:University|State|Tech|Institute|College|Medical|Street|St|Avenue|Ave|Road)\b)"
# A state or a province right after a town: its code after a comma, either in brackets, its name after a comma or a space,
# and its code after a space. There a code that is a word too, as OR and IN are, counts only before a small letter or a
# stop, so "Portland OR Boston" is two towns, and none counts before what makes it a degree, as in "Boston MS in Physics".
_STATE_SAID = re.compile(
    rf"\s{{0,3}},\s{{0,3}}(?:(?P<code>{'|'.join(US_STATES)})\b|(?P<abroad>(?!ON[\s-]+[A-Z])(?:{_PROVINCE_CODES})\b)"
    rf"|(?P<name>{_STATE_NAMES})\b{_NOT_A_SCHOOL}{_LIST_GOES_ON}|(?P<province>{_PROVINCE_NAMES})\b{_NOT_A_SCHOOL}{_LIST_GOES_ON})"
    rf"|\s{{0,3}}[(\[]\s?(?:(?P<code2>{'|'.join(US_STATES)})|(?P<name2>{_STATE_NAMES})|(?P<abroad2>{_PROVINCE_CODES}|{_PROVINCE_NAMES}))\s?[)\]]"
    rf"|[ \t\xa0](?:(?P<word>IN|OR|ME|OK|HI|LA|DC|ID)\b(?!\s+[A-Z\d])(?!\s*[:#])"
    rf"|(?P<code3>(?!(?:IN|OR|ME|OK|HI|LA|DC|ID)\b)(?:{'|'.join(US_STATES)}))\b(?!\s+(?:in|or|and|degree|systems?)\b|/|-(?!based\b)\w)"
    rf"|(?P<name3>(?!New York|Washington)(?:{_STATE_NAMES}))\b{_NOT_A_SCHOOL}{_LIST_GOES_ON}|(?P<abroad3>BC|British Columbia)\b)")
_STATE_CODES = {name: code for code, name in US_STATES.items()}


@lru_cache(maxsize=256)
def _states_said(names: tuple[str, ...], yours: frozenset[str], description: str, _places: FileStamp) -> tuple[bool, bool]:
    """Whether a posting writes a town with another state or a Canadian province after it, in words or as a code, and
    whether it ever writes it with one of `yours`. A name that only follows the town in a list of places isn't its own."""
    from . import deadline  # Imported here, as it imports this module.
    other = mine = False
    own = re.compile(rf"[\s,(\[]{{1,5}}(?:{'|'.join(f'{code}|(?i:{US_STATES[code]})' for code in sorted(yours))})\b")
    for town in re.finditer(rf"(?<!\w)(?i:{'|'.join(_words(_place_words(name)) for name in names)})(?!\w)", description):
        if own.match(description, town.end()):
            mine = True
            continue
        found = _STATE_SAID.match(description, town.end())
        if not found:
            continue
        said = found.groupdict()
        listed = bool(re.search(r",\s*$", description[max(0, town.start() - 3):town.start()]))
        name = said["name"] or said["province"] or said["name3"]
        # "Boston, New York" is as often two cities, unless there's a town of that name in the state, and "New York,
        # Texas" two states.
        if name and (listed or town[0].title() in _STATE_CODES
                     or (name in ("New York", "Washington") and not deadline.in_us(town[0], _STATE_CODES[name]))):
            continue
        if town[0].isupper() and len(town[0]) > 2 and (said["word"] or said["code3"] or said["abroad"]):
            continue  # In a line of capitals, "PORTLAND OR BOSTON" says nothing.
        other = True
    return other, mine


def maybe_local(kind: str, location: str, cfg: dict[str, Any], description: str = "", link: str = "", workplace: str = "") -> bool:
    """Whether a posting Pyrite isn't sure is in your area may be, by what it says of its place: only your town, with no
    state, no town at all, as "2 Locations", "Hybrid" and an empty place don't, or your own state. `kind` is its
    classify_location kind. One kept only since you'd relocate names somewhere else, so it isn't, and nor is a remote one."""
    if kind != "unknown" or REMOTE.search(location) or workplace_kind(workplace) == "remote":
        return False
    loc_cfg = _table(cfg.get("location"))
    return (bool(MULTI_LOCATION.match(location)) or nearby.names_nowhere(location) or names_no_town(location, loc_cfg)
            or names_your_town(location, loc_cfg, description, link))


def names_no_town(location: str, loc_cfg: dict[str, Any]) -> bool:
    """Whether a posting's place leaves open where it is: it says nothing, or one of the places it lists is only a count
    or "Multiple Locations", your own country, or your own state. "Multiple Locations, Germany" says enough (#763)."""
    if len(location) > nearby.MAX_READ:
        return False
    yours = _your_places(loc_cfg)
    states = {state for towns in _your_towns(yours).values() for _, state in towns}
    countries = {found[1] for place in yours if (words := _place_words(place)) and (found := _country_at_end(words))}
    # Someone whose places are all abroad doesn't live in the US, which `_said` leaves out as saying nothing.
    away = bool(countries) and not states
    places = [place for place in nearby._LISTED.split(location) if place.strip()]
    said = [nearby._said(place) for place in places]
    if not any(said):
        return not (away and US_MARKER.search(location))
    if any(_whole_countries(place, countries, away) for place in places):
        return True
    return any(all(MULTI_LOCATION.match(part) or nearby._state(part) in states or _BY_NAME.get(part.lower()) in countries for part in parts)
               and (bool(parts) or (not away and bool(US_MARKER.search(place)))) for place, parts in zip(places, said, strict=True))


def _whole_countries(place: str, countries: set[str], away: bool) -> bool:
    """Whether one place a posting lists is the US and other countries and no more, as "US/Canada" is, or North America. For
    someone whose places are all abroad (`away`), only where one of the `countries` they're in is among them."""
    parts = [part for part in map(nearby._clean, re.split(rf"{nearby._PARTS.pattern}|{_ALSO_LISTED.pattern}", nearby._undot(place), flags=re.I)) if part]
    others = [part for part in parts if not nearby._COUNTRY.match(part)]
    if [part.lower() for part in others] == ["north america"]:
        return not away or not countries.isdisjoint({"Canada", "Mexico"})
    named = {_BY_NAME.get(part.lower()) or (_BY_CODE.get(part) if part not in US_STATES else None) for part in others}
    # "Peru, United States" is as likely the town in Illinois.
    a_town = any(nearby.listed_anywhere(part) for part in others if part.lower() not in ("canada", "mexico"))
    if not others or len(others) == len(parts) or None in named or a_town:
        return False
    return not away or not countries.isdisjoint(named)


def _home_abroad(loc_cfg: dict[str, Any]) -> list[tuple[str, ...]]:
    """The names of each country your places are in, or none when one of them is in the US, whose remote roles the built-in
    reading is for."""
    yours = _your_places(loc_cfg)
    if any(towns for towns in _your_towns(yours).values()):
        return []
    countries = {found[1] for place in yours if (words := _place_words(place)) and (found := _country_at_end(words))}
    return [(country, *(name for name in COUNTRIES[country] if not name.isupper() or name == "UK")) for country in sorted(countries)]


def _onsite(location: str) -> str:
    """The places a posting lists, less those that are only remote in a state, as "US, WI, Remote" is."""
    return "|".join(place for place in nearby._LISTED.split(location)
                    if not (REMOTE.search(place) and _US_STATE.search(place) and not nearby.towns_beside(place)))


def classify_location(location: str, workplace: str, cfg: dict[str, Any], description: str = "", link: str = "") -> str:
    """Return local, remote, unknown or out. A code a US state shares with a country is read by the posting's pay
    (`description`) and `link` (read_place). Your own patterns match the place as the posting writes it or as it's read."""
    kind = placed(location, workplace, cfg, description, link)
    return kind if kind != FAR else "unknown" if cfg["location"].get("accept_relocation") else "out"


def placed(location: str, workplace: str, cfg: dict[str, Any], description: str = "", link: str = "") -> str:
    """classify_location's answer before whether you'd relocate comes into it: FAR for an onsite job in a town or a country
    that isn't yours, so each is one you'd move for, whichever setting keeps it (#763)."""
    loc_cfg = cfg["location"]
    raw = split_country(location)[0]
    stamp = nearby._stamp("place")
    text, states = _readings(raw, description, link, cfg, stamp=stamp)
    seen = (raw, text) if text != raw else (raw,)

    def yours(raw: str, text: str, states: str) -> bool:
        return bool(matched_place(place_matchers(tuple(_plain(loc_cfg.get("places"))), stamp, whole_states=True), raw, text, states, stamp)
                    or any(_any(loc_cfg.get("local", []), each) or _any(loc_cfg.get("local_exact", []), each, flags=0)
                           for each in dict.fromkeys((raw, text))))
    in_yours = yours(raw, text, states)
    # Offices far away and "WI, Remote" is a remote role open in your state, not one near home (#762).
    remote_there = (in_yours and loc_cfg.get("accept_remote", True) and bool(REMOTE.search(raw)) and bool(onsite := _onsite(raw))
                    and not yours(onsite, _onsite(text), _onsite(states)))
    if in_yours and not remote_there:
        return "local"
    # In the area of a city you name, by the same list.
    if nearby.area(text, _plain(loc_cfg.get("places")), loc_cfg, stamp):
        return "local"
    # Within radius_miles of home, by the Census Bureau's list of places, once it's downloaded. Home itself is within any
    # radius, so it counts by name before then.
    if nearby.within(text, loc_cfg) or nearby.at_home(text, loc_cfg):
        return "local"
    if remote_there:
        return "remote"

    is_remote = workplace_kind(workplace) == "remote" or bool(REMOTE.search(text))
    if is_remote and loc_cfg.get("accept_remote", True):
        home, elsewhere = loc_cfg.get("remote_home"), loc_cfg.get("remote_elsewhere")
        if home is not None or elsewhere is not None:
            # Your own lists replace the built-in ones, which assume you're in the US.
            if any(_any(home or [], each) for each in seen):
                return "remote"
            return "out" if any(_any(elsewhere or [], each) for each in seen) else "remote"
        listed = [place for place in re.split(r"[|;]", text) if place.strip()]
        if any(re.search(rf"\b(?:{'|'.join(map(re.escape, names))})\b", place) for names in _home_abroad(loc_cfg) for place in listed):
            return "remote"  # Your own country, when none of your places is in the US.
        if US_MARKER.search(text) and not all(_state_closed(place, loc_cfg) for place in listed):
            return "remote"
        # Out only when every place it names is: "San Francisco | Toronto" or "Chicago, IL or Hamburg, DE" is open from
        # the US city. A bare "Remote"
        # names no place, so "Remote | Toronto" is still Toronto's.
        places = [place for place in listed if REMOTE.sub("", place).strip(" -–,:()/")]
        # One open only to the state you live in is open to you, once home under [location] says which that is. "Remote -
        # CA or NY" is open only to those states, so the limit is read on the whole of a place, and abroad on each part.
        state = nearby.home_state(loc_cfg)
        return "out" if places and all(
            _all_foreign(place) or _state_closed(place, loc_cfg)
            or (STATE_LIMITED.search(place) and not _open_from_home(place, state)) for place in places) else "remote"

    if not text.strip() or MULTI_LOCATION.match(text):
        return "unknown"
    if is_remote:
        return "unknown" if loc_cfg.get("accept_relocation") else "out"
    return "unknown" if names_no_town(text, loc_cfg) or lists_your_town(
        _as_listed(raw), _your_places(loc_cfg), description, link, nearby.names_around(_plain(loc_cfg.get("places")), loc_cfg)) else FAR


SHOWN_PLACES = 3  # How many of a posting's places a row of the dashboard shows (shortPlace in app.js).


def near_place(location: str, kind: str, cfg: dict[str, Any]) -> str:
    """The place that makes a job local, as its posting writes it, or the nearest to home of several, for a page that shows
    only the first few. "" when it lists no more than those, and for a job that isn't local."""
    if kind != "local" or len(places := list(dict.fromkeys(filter(None, map(str.strip, re.split(r"[|;]", location or "")))))) <= SHOWN_PLACES:
        return ""
    loc_cfg = _table(cfg.get("location"))
    near = [place for place in places if placed(place, "", cfg) == "local"]
    if len(near) < 2 or not loc_cfg.get("home"):
        return near[0] if near else ""
    away = {place: nearby.distance(place, loc_cfg) for place in near}
    return min(near, key=lambda place: float("inf") if (far := away[place]) is None else far)


@lru_cache(maxsize=20000)
def _near_alone(place: str, loc: str, _places: FileStamp, _zips: FileStamp) -> bool:
    """Whether one place a posting lists is in your area by itself, by the settings under [location] (`loc`, as JSON).
    Kept, since postings list the same places over and over, and each refresh measures every posting (#851)."""
    return placed(place, "", {"location": json.loads(loc)}) == "local"


def miles(location: str, kind: str, cfg: dict[str, Any]) -> float | None:
    """How far a job is from home, or None for one with nothing to measure, as a remote one. A local job is as far as the
    nearest of its places that make it local, so a posting also open far away never shows those miles (#762)."""
    if kind == "remote":
        return None
    loc_cfg = _table(cfg.get("location"))
    location = _as_listed((location or "")[:nearby.MAX_READ])
    places = nearby._LISTED.split(location)
    if kind == "local" and len(places) > 1 and loc_cfg.get("home"):
        read = json.dumps(loc_cfg, sort_keys=True, default=str), nearby._stamp("place"), nearby._stamp("zcta")
        near = [place for place in places if _near_alone(place, *read)]
        if near:
            return min((far for place in near if (far := nearby.distance(place, loc_cfg)) is not None), default=None)
    return nearby.distance(location, loc_cfg)


def _in_any_industry(names: list[str], job: dict[str, Any], cfg: dict[str, Any]) -> bool:
    """Whether the job is in one of the named [[promote.industry]] entries."""
    rules = cfg.get("promote", {})
    needed = rules.get("mentions_needed", 3)
    return any(_in_industry(i, job, needed) for i in rules.get("industry", []) if i["name"] in names)


def unknown_industries(cfg: dict[str, Any]) -> list[tuple[str, str, str | None]]:
    """Each industry a [[track]] names that no [[promote.industry]] is called, as (the track, the name, and the
    industry it differs from only in case, if one does). Names are matched exactly, so a track takes no posting for
    such a name, and one that names no other takes nothing at all."""
    names = [str(i.get("name", "")) for i in _tables((cfg.get("promote") or {}).get("industry"))]
    found = []
    for track in _tables(cfg.get("track")):
        wanted = track.get("industries")
        for name in map(str, [wanted] if isinstance(wanted, str) else wanted if isinstance(wanted, list) else []):
            if name not in names:
                found.append((str(track.get("name", "?")), name, next((n for n in names if n.lower() == name.lower()), None)))
    return found


ELSEWHERE_FLAG = "Outside your area"
# With it on one an industry keeps whose town is in the US and abroad (may_be_abroad).
MAYBE_ABROAD_FLAG = "May be abroad"
# An onsite job in a town or a country that isn't yours, before what keeps it (placed).
FAR = "far"


def _abroad(location: str, loc_cfg: dict[str, Any]) -> bool:
    """Whether every place a posting names is in another country, by the lists that decide it for a remote role."""
    home, elsewhere = loc_cfg.get("remote_home"), loc_cfg.get("remote_elsewhere")
    if home is not None or elsewhere is not None:
        return not _any(home or [], location) and _any(elsewhere or [], location)
    places = [place for place in re.split(r"[|;]", location) if place.strip()]
    return bool(places) and all(_all_foreign(place) for place in places)


def kept_anywhere(company: str, title: str, location: str, cfg: dict[str, Any], description: str = "",
                  link: str = "") -> list[str]:
    """The industries marked `anywhere = true` that a posting is plainly in, which keep it wherever in your country
    the job is. A job abroad stays dropped, its place read as classify_location reads it.

    Plainly means its employer is listed or a term is in the employer's name or the title. Mentions in the description
    don't count here: moving is a lot to ask of a passing mention, and a board's listing has no description to read
    until the posting is already worth fetching.

    A town alone that is as well known in the US as abroad, as "Dublin" is, is kept, and marked (may_be_abroad).
    """
    if _abroad(read_place(location or "", description, link, cfg), cfg["location"]) and not may_be_abroad(location, cfg, description, link):
        return []
    job = {"company": company, "title": title, "description": ""}
    return [i["name"] for i in (cfg.get("promote") or {}).get("industry", [])
            if i.get("anywhere") is True and _in_industry(i, job, 1)]


def may_be_abroad(location: str, cfg: dict[str, Any], description: str = "", link: str = "") -> bool:
    """Whether a posting's place reads as abroad only by a town the US has too (`deadline._TOWNS_BOTH`), as "Dublin" and
    "Paris Office" do, with no pay or link in another country, nor the right to work in that one asked for, to say it's
    there. Your own lists of what's abroad decide
    without it."""
    from . import deadline  # Imported here, as it imports this module.
    loc_cfg = _table(cfg.get("location"))
    if loc_cfg.get("remote_home") is not None or loc_cfg.get("remote_elsewhere") is not None:
        return False
    text = read_place(location or "", description, link, cfg)
    towns = nearby.towns_alone(text)
    return (not deadline._TOWNS_BOTH.isdisjoint(towns) and _abroad(text, loc_cfg) and not _paid_or_linked_abroad(description, link)
            and ("USD" in deadline._pay_currencies(description) or not any(deadline.asks_to_work_abroad(town, description) for town in towns)))


def _paid_or_linked_abroad(description: str, link: str) -> bool:
    """Whether a posting pays only in another country's money, or pays in none and its link is another country's."""
    from . import deadline  # Imported here, as it imports this module.
    pays = deadline._pay_currencies(description)
    return "USD" not in pays if pays else deadline.link_country(link) not in (None, "US")


def kept_for_city(location: str, cfg: dict[str, Any], description: str = "", link: str = "", workplace: str = "") -> list[str]:
    """The preferred cities that keep a posting outside your area: the ones it's in the area of, each named with its state
    or country, or by a pattern. You'd move there for the right job, so it's marked as outside your area and held to more
    (moving_score). Its place is read as classify_location reads it. A remote role isn't kept when you take none, and a
    place abroad is kept only for a city that is abroad, whatever a pattern matches."""
    text = read_place(location or "", description, link, cfg)
    loc_cfg = _table(cfg.get("location"))
    if not loc_cfg.get("accept_remote", True) and (workplace_kind(workplace) == "remote" or REMOTE.search(text)):
        return []
    cities = preferred_cities(text, cfg, sure=True, description=description, link=link)
    if cities and _abroad(text, loc_cfg):
        cities = [item for item in cities if _foreign(str(item.get("name") or ""))]
    return [_city_name(item) for item in cities]


def whereabouts(kind: str, location: str, cfg: dict[str, Any], cities: list[str], description: str = "", link: str = "",
                workplace: str = "") -> str:
    """Where a posting is, as match_track takes it, from its classify_location kind and the preferred cities that keep it.
    Your own town with no state is as near as can be told."""
    if kind == "local" or (kind == "unknown" and names_your_town(location or "", _table(cfg.get("location")), description, link, workplace)):
        return NEAR
    return CITY if cities else ""


def has_area(cfg: dict[str, Any]) -> bool:
    """Whether search.toml says anywhere you'd work: a place, a pattern or a home of your own, or a preferred city."""
    loc_cfg = _table(cfg.get("location"))
    return bool(any(loc_cfg.get(key) for key in ("places", "local", "local_exact"))
                or (loc_cfg.get("home") and nearby.radius(loc_cfg) is not None)
                or any(map(_city_said, _tables(_table(cfg.get("promote")).get("cities")))))


def moving_score(cfg: dict[str, Any]) -> float:
    """The least a posting kept only for its preferred city must score: relocate_min_score under [run], or a little over
    min_score."""
    run = _table(cfg.get("run"))
    value = run.get("relocate_min_score")
    return value if value is not None else (run.get("min_score") or 0) + MOVING_MARGIN


# Where a posting is, as match_track takes it: in your area, in a preferred city's outside it, or not known until the
# whole posting is read. "" is anywhere else.
NEAR, CITY, ANY = "near", "city", "any"


def _scoring(cfg: dict[str, Any], key: str) -> list[Any]:
    """One of the lists under [scoring], empty when it isn't there, which store.scoring_missing() names."""
    return _table(cfg.get("scoring")).get(key) or []


def level(title: str, cfg: dict[str, Any]) -> str:
    """How senior a title reads: "top" for a level_top word, "mid" for a level_mid one, or "" for neither."""
    # Grouped, so a pattern with alternatives such as "principal|staff" is whole words too, not "Principality".
    if _any([rf"\b(?:{p})\b" for p in _scoring(cfg, "level_top")], title or ""):
        return "top"
    return "mid" if _any([rf"\b(?:{p})\b\.?" for p in _scoring(cfg, "level_mid")], title or "") else ""


def asks_for(text: str, cfg: dict[str, Any]) -> tuple[list[str], int, int]:
    """The words under [scoring] a posting asks for, as it says them, the points they give, uncapped, and the most the
    score would count."""
    hits, points, most = [], 0, 0
    for pattern, weight in _scoring(cfg, "keywords"):
        most += max(weight, 0)
        found = re.search(pattern, text, re.I)
        if found:
            points += weight
            hits.append(_matched_words(found))
    return hits, points, min(most, KEYWORD_CAP)


def other_title(title: str, cfg: dict[str, Any], description: str | None = None) -> bool:
    """Whether a posting near home whose title none of your role types takes is kept for what it asks for. With no
    description, whether it could be, so its text is worth fetching. A title you never want never is, nor one with no
    senior word where you ask for it even near home, and nearby_any_title = false under [location] keeps none."""
    loc_cfg = _table(cfg.get("location"))
    if (loc_cfg.get("nearby_any_title", True) is False or (loc_cfg.get("nearby_any_level", True) is False and not level(title, cfg))
            or _any([rf"\b(?:{p})\b" for p in _scoring(cfg, "exclude_titles")], title)):
        return False
    if description is None:
        return any(weight > 0 for _pattern, weight in _scoring(cfg, "keywords"))
    _, points, most = asks_for(f"{title}\n{description}", cfg)
    return most > 0 and points >= most * OTHER_TITLE_SHARE


def match_track(title: str, cfg: dict[str, Any], job: dict[str, Any] | None = None, industry_unknown: bool = False,
                place: str = "") -> tuple[str, int] | None:
    """Return (track name, seniority points) for an eligible title, else None.

    A track with `industries` applies only to postings in one of those industries, judged
    the way promotion judges them: from the employer, the title and the description. `job`
    carries the employer and description; without it, such a track is skipped. With
    `industry_unknown`, as for a listing whose description hasn't been fetched yet, such a
    track counts as matching, so the description is fetched and the industry judged from it.

    `place` is where the posting is: NEAR, CITY, ANY or "". A track that needs a senior word doesn't need one in your
    area or in a preferred city's, unless nearby_any_level under [location] is false: fewer jobs come up there, and one
    worth a look may not say its level. A track with `local_only` takes only postings in your area.
    """
    if _any([rf"\b(?:{p})\b" for p in _scoring(cfg, "exclude_titles")], title):
        return None
    seniority = level(title, cfg)
    top, mid = seniority == "top", seniority == "mid"
    level_points = LEVEL_POINTS.get(seniority, 0)
    any_level = bool(place) and _table(cfg.get("location")).get("nearby_any_level", True) is not False
    # The tracks that take the title as it is come first, so one that needs a senior word doesn't take it from them.
    waived = None
    for track in cfg.get("track", []):  # A blank search.toml has none yet.
        if _any(title_patterns(track), title):
            short = track.get("needs_level") and not (top or mid)
            if short and (not any_level or waived):
                continue
            if track.get("local_only") and place not in (NEAR, ANY):
                continue
            if (track.get("industries") and not industry_unknown
                    and not (job and _in_any_industry(track["industries"], {**job, "title": title}, cfg))):
                continue
            if not short:
                return track["name"], level_points
            waived = track["name"], level_points
    return waived


def _tables(value) -> list[dict[str, Any]]:
    """The tables in a list from search.toml, passing over anything else written there."""
    return [item for item in value or [] if isinstance(item, dict)]


def _setting_patterns(cfg: dict[str, Any]) -> list[tuple[str, str, str]]:
    """Every pattern search.toml gives the filters and the ranking, as (its table, where it's set, the pattern as it's
    used)."""
    loc, scoring, promote = cfg.get("location") or {}, cfg.get("scoring") or {}, cfg.get("promote") or {}
    found = [("location", f"{key} under [location]", p) for key in ("local", "local_exact", "remote_home", "remote_elsewhere")
             for p in loc.get(key) or []]
    for track in _tables(cfg.get("track")):
        found += [("track", f"title under the [[track]] named {track.get('name', '?')}", p) for p in track.get("title") or []]
    found += [("scoring", f"{key} under [scoring]", rf"\b(?:{p})\b") for key in ("exclude_titles", "level_top", "level_mid")
              for p in scoring.get(key) or []]
    found += [("scoring", "keywords under [scoring]", entry[0]) for entry in scoring.get("keywords") or [] if entry]
    found += [("scoring", "flags under [scoring]", phrases.expand(str(entry[1]))) for entry in scoring.get("flags") or [] if len(entry) > 1]
    found += [("promote", "cities under [promote]", city["match"]) for city in _tables(promote.get("cities")) if city.get("match")]
    for industry in _tables(promote.get("industry")):
        found += [("promote", f"terms of the [[promote.industry]] named {industry.get('name', '?')}", p)
                  for p in industry.get("terms") or []]
    return found


def bad_patterns(cfg: dict[str, Any]) -> list[tuple[str, str]]:
    """Each pattern in search.toml that isn't a valid regular expression, as (its table, such as "location", and a
    sentence naming its setting)."""
    problems = [("scoring", f"flags under [scoring] in profile/search.toml has '{entry[1]}', and Pyrite keeps no phrases by that "
                            f"name. It has {', '.join(f'@{name}' for name in phrases.FAMILIES)}.")
                for entry in (cfg.get("scoring") or {}).get("flags") or [] if len(entry) > 1 and phrases.unknown(str(entry[1]))]
    for table, where, pattern in _setting_patterns(cfg):
        try:
            re.compile(str(pattern))
        except re.error as err:
            shown = re.sub(r"^\\b\(\?:(.*)\)\\b$", r"\1", str(pattern))
            problems.append((table, f"{where} in profile/search.toml has '{shown}', which isn't a valid pattern ({err})."))
    return problems


def pattern_problems(cfg: dict[str, Any]) -> list[str]:
    """Each pattern in search.toml that isn't a valid regular expression, naming its setting. One bad pattern would
    otherwise stop every posting from being judged, and look like every job board failing."""
    return [problem for _table, problem in bad_patterns(cfg)]


def _matched_words(found: re.Match[str]) -> str:
    """The words a keyword matched, widened to whole words, as the score reason shows them.

    Showing the posting's own words rather than the pattern keeps a bad match visible:
    "pid" found inside "rapid" reads as "rapid", which is easy to spot and fix in the pattern.
    """
    text, start, end = found.string, found.start(), found.end()
    while start > 0 and text[start - 1].isalnum():
        start -= 1
    while end < len(text) and text[end].isalnum():
        end += 1
    return " ".join(text[start:end].split()).lower()[:40]


# The longest a flag's quote runs, before it's cut around the words that matched.
QUOTE_LIMIT = 160
_SENTENCE_END = re.compile(r"\n|" + phrases.SENTENCE_STOP)
_LIST_MARK = re.compile(r"^[\s\-*•·–—]+")


def _sentence(found: re.Match[str]) -> str:
    """The sentence a match is in, on one line, cut around the match when it's longer than QUOTE_LIMIT."""
    text, room = found.string, QUOTE_LIMIT * 4
    before, after = text[max(0, found.start() - room):found.start()], text[found.end():found.end() + room]
    ends = [end.end() for end in _SENTENCE_END.finditer(before + found.group(0)[:1]) if end.end() <= len(before)]
    start, stop = ends[-1] if ends else 0, _SENTENCE_END.search(after)
    lead = _LIST_MARK.sub("", " ".join(before[start:].split()) + (" " if before[-1:].isspace() else ""))
    said = " ".join(found.group(0).split())
    tail = (" " if after[:1].isspace() else "") + " ".join(after[:stop.end() if stop else None].split())
    if len(lead) + len(said) + len(tail) <= QUOTE_LIMIT:
        return (lead + said + tail).strip()
    each = max(0, QUOTE_LIMIT - len(said)) // 2
    if len(lead) > each:
        lead = "…" + lead[len(lead) - each:].partition(" ")[2]
    if len(tail) > each:
        tail = tail[:each].rpartition(" ")[0] + "…"
    return (lead + said[:QUOTE_LIMIT] + tail).strip()


# How many postings' flags are kept once read, by the posting's words and the flags' patterns: a load of the dashboard asks
# about every posting, and a changed one, or a changed pattern, isn't the one kept.
FLAGS_KEPT = 10_000
_flags_read: dict[tuple[tuple[tuple[str, str], ...], bytes], dict[str, str | None]] = {}


def _flags_in(title: str | None, description: str | None, cfg: dict[str, Any]) -> dict[str, str | None]:
    """Each flag a posting has as your settings stand now, by label, with the sentence it's from. None is a pattern that
    won't compile, which says nothing either way: doctor names it."""
    rows = tuple((str(entry[0]), str(entry[1])) for entry in (cfg.get("scoring") or {}).get("flags") or [] if len(entry) > 1)
    body = f"{title or ''}\n{description or ''}"
    key = (rows, hashlib.blake2b(body.encode("utf-8", "surrogatepass"), digest_size=16).digest())
    kept = _flags_read.get(key)
    if kept is not None:
        return kept
    read: dict[str, str | None] = {}
    for label, pattern in rows:
        if read.get(label) is not None:
            continue
        try:
            found = phrases.search(pattern, body)
        except re.error:
            read[label] = None
            continue
        if found:
            read[label] = _sentence(found) if found.group(0).strip() else ""
    if len(_flags_read) >= FLAGS_KEPT:
        _flags_read.clear()
    _flags_read[key] = read
    return read


def flags_now(stored: list[str], title: str | None, description: str | None, cfg: dict[str, Any]) -> list[str]:
    """A job's flags as your settings stand now, whatever they were when it was scored, so a flag you add marks and holds
    back the postings already here (#621). Its score waits for a rescore. `stored` is what it was scored with: Outside
    your area and May be abroad stay from it, and so does a flag the posting can't be read for, with no text kept or a broken pattern."""
    if not (description or "").strip():
        return stored
    found = _flags_in(title, description, cfg)
    return [label for label in (ELSEWHERE_FLAG, MAYBE_ABROAD_FLAG) if label in stored] + [
        label for label, quote in found.items() if quote is not None or label in stored]


def flag_quotes(labels: list[str], title: str | None, description: str | None, cfg: dict[str, Any]) -> dict[str, str]:
    """The sentence each of a job's flags is from, by its label, read from the posting as it is now. A flag the settings
    no longer have, or no longer find there, has none."""
    if not labels:
        return {}
    return {label: quote for label, quote in _flags_in(title, description, cfg).items() if quote and label in labels}


def flag_points(labels: list[str], cfg: dict[str, Any]) -> dict[str, float]:
    """The points each of a job's flags takes off, by its label: 0 for a mark alone, below 0 for one that adds."""
    return {entry[0]: entry[2] for entry in (cfg.get("scoring") or {}).get("flags") or [] if entry[0] in labels}


def quoted_reasons(reasons: list[str], quotes: dict[str, str]) -> list[str]:
    """The Score's reasons with each flag's quote after its points, and nothing else changed."""
    said = {label.lower(): quote for label, quote in quotes.items()}
    out = []
    for reason in reasons:
        label = re.sub(r" [+-]\d+(?:\.\d+)?$", "", reason) if isinstance(reason, str) else ""
        out.append(f"{reason}: “{said[label]}”" if label != reason and label in said else reason)
    return out


# The location kind of a posting kept though it's outside your area: one in an industry kept anywhere, or one you added.
ELSEWHERE = "elsewhere"
# The track shown for a posting you added whose title matches none of yours.
ADDED_TRACK = "Added by you"
# And one kept near home for what it asks for, which stands with your role types on Prospects.
OTHER_TRACK = "Other titles near you"


def place_kind(location: str, workplace: str, cfg: dict[str, Any], company: str = "", title: str = "",
               description: str = "", link: str = "") -> str:
    """local, remote, unknown or out, as the filters judge a posting's place, or elsewhere for one kept outside your
    area because you'd relocate, or it's in a preferred city or an industry kept anywhere."""
    kind = placed(location, workplace, cfg, description, link)
    if kind == FAR:
        kind = ELSEWHERE if cfg["location"].get("accept_relocation") else "out"
    if kind == "out" and (kept_for_city(location, cfg, description, link, workplace)
                          or (company and kept_anywhere(company, title, location, cfg, description, link))):
        return ELSEWHERE
    return kind


# What in a posting speaks of the US, or of anyone anywhere, whatever country its board files it under. Any mention counts, in
# capitals but not in a heading such as "ABOUT US": the US, a state by name, a US time zone, or what only a US employer
# offers or asks.
_SPEAKS_OF_US = re.compile(
    r"(?<!ABOUT )(?<!JOIN )(?<!CONTACT )(?<!WITH )(?<!WHY )(?<!FOLLOW )(?<!TELL )(?<!LIKE )(?<!FIND )\bUS\b|\bUSD\b|(?<![\w.])U\.\s?S\b"
    r"|\b(?:EST|EDT|CST|CDT|MST|MDT|PST|PDT|ET|PT)\b|\d\s?(?i:[ap]\.?m\.?)?\s?\(?(?:CT|MT)\b|\bthe States\b|\bN?AMER\b"
    r"|\b(?i:USA|us-based|United States|North America|the Americas"
    r"|(?:Eastern|Central|Mountain|Pacific)\s+(?:Standard\s+|Daylight\s+)?(?:Time(?:\s?zones?)?|hours)"
    r"|(?:50|fifty|all) states|401\s?\(?k\b|W-?2\b|E-?Verify|H-?1B|green card"
    r"|worldwide|globally|remote\W{1,4}(?:global|international)|all over the world|anywhere|everywhere|wherever"
    r"|any (?:country|location|time ?zone)|all (?:locations|time ?zones)|no (?:location|geographic) (?:requirements?|restrictions?)"
    r"|location[- ](?:agnostic|independent)|hir\w+[^.\n]{0,40}\bcountries|(?:in|within|across) the us)\b"
    r"|\b(?<!Latin )(?<!South )(?<!Central )American?s?\b"
    rf"|\b(?:{'|'.join(map(re.escape, US_STATES.values()))})\b")
# A state's code after a town, or beside pay as "CA: $150,000" has it.
_STATE_CODE = re.compile(rf"(?<=, )(?P<town>{'|'.join(US_STATES)})\b|\b(?:{'|'.join(US_STATES)})\b[^.\n$\w]{{0,6}}\$\s?\d")


def _open_past(country: str, text: str) -> bool:
    """Whether a posting's text speaks of the US or of anyone anywhere, so its board's country may not be the only one.
    "Bengaluru, IN" isn't Indiana. "San Jose, CA" is California."""
    return (_SPEAKS_OF_US.search(text) is not None
            or any(found["town"] in (None, "CA") or country_of(found["town"]) != country for found in _STATE_CODE.finditer(text)))


def _filed_abroad(location: str, workplace: str, title: str, description: str, cfg: dict[str, Any]) -> str:
    """The country a board files a remote job under (`with_country`), where a place that said so itself would be closed to you by
    your settings and nothing in the posting speaks of the US. "" otherwise."""
    place, country = split_country(location)
    away = bool(country) and placed(f"{place} ({country})", workplace, cfg) == "out"
    return country if away and not _open_past(country, f"{title}\n{description}") else ""


def evaluate(title: str, location: str, workplace: str, description: str, cfg: dict[str, Any], company: str = "",
             added: bool = False, link: str = "") -> Verdict:
    """Whether a posting passes the filters, and its score with the reasons for it.

    `added` is for a posting you added yourself, which is never refused. A title no track matches and a place outside
    your area each score nothing and say so, where a board's posting would be dropped, and `min_score` isn't applied.
    The rest is scored as usual, so the score still says how the posting compares. `link`, the posting's address, can
    say which country a code a US state shares with one names, as the description's pay can (read_place).
    """
    job = {"company": company, "description": description}
    # A title you never want, and with no other title taken near home one no role type takes, is left out before its place is read.
    if not added and not match_track(title, cfg, job, place=ANY) and not other_title(title, cfg):
        return Verdict(False, "title")
    kind = placed(location, workplace, cfg, description, link)
    # You said you'd relocate, so an onsite job anywhere is kept, as one you'd move for.
    moving = kind == FAR and bool(cfg["location"].get("accept_relocation"))
    kind = "out" if kind == FAR else kind
    cities = kept_for_city(location, cfg, description, link, workplace) if kind in ("out", "unknown") else []
    where = whereabouts(kind, location, cfg, cities, description, link, workplace)
    matched = match_track(title, cfg, job, place=where)
    # As a city you'd move to waives the senior word, but not a role type's place.
    if not matched and kind == "remote" and (waived := match_track(title, cfg, job, place=CITY)):
        _, points, most = asks_for(f"{title}\n{description}", cfg)
        matched = waived if most > 0 and points >= most * NO_LEVEL_SHARE else None
    other = not matched and not added
    if other and not (where == NEAR and other_title(title, cfg, description)):
        return Verdict(False, "title")
    track, level_points = matched or ("", LEVEL_POINTS.get(level(title, cfg), 0))

    anywhere = kept_anywhere(company, title, location, cfg, description, link) if kind == "out" else []
    if kind == "out" and not anywhere and not cities and not moving and not added:
        return Verdict(False, "location", track=track)
    least = cfg["run"]["min_score"]
    if kind == "out" and cities and not anywhere and not moving:
        least = max(least, moving_score(cfg))

    reasons = [f"{track} title +{TITLE_POINTS}" if track else f"no role type for this title{', kept near home for what it asks for' if other else ''} +0"]
    score = TITLE_POINTS if track else 0
    withheld = 0
    if level_points:
        score += level_points
        reasons.append(f"seniority +{level_points}")
    elif track and any(each.get("needs_level") for each in _tables(cfg.get("track")) if each.get("name") == track):
        reasons.append(f"no senior word, taken for {'what it asks for' if kind == 'remote' else 'its place'} +0")

    if kind == "out":
        # Kept for its industry or its city, or because you added it, with nothing for the place, so a local or remote
        # role of the same kind still ranks above it.
        kind = ELSEWHERE
        kept_for = [*anywhere, *cities]
        # Where you'd relocate, a far job has what an unclear place has, as it always did, so marking it drops none.
        location_points = PLACE_POINTS["unknown"] if moving else 0
        score += location_points
        said = f", kept for {', '.join(kept_for)}" if kept_for else ", kept since you'd relocate" if moving else ""
        reasons.append(f"outside your area{said} +{location_points}")
    elif kind == "remote" and (country := _filed_abroad(location, workplace, title, description, cfg)):
        # Its board may file a job open to you under another country, so it has an unclear place's points and is never left out for it.
        location_points = PLACE_POINTS["unknown"]
        withheld = PLACE_POINTS["remote"] - location_points
        score += location_points
        reasons.append(f"remote, in {country} by its board +{location_points}")
    else:
        location_points = PLACE_POINTS[kind]
        score += location_points
        reasons.append(f"{kind} +{location_points}")

    body = f"{title}\n{description}"
    hits, points, _ = asks_for(body, cfg)
    keyword_points = min(points, KEYWORD_CAP)
    score += keyword_points
    if hits:
        reasons.append(f"{KEYWORDS_SAID} +{keyword_points}: " + ", ".join(hits[:8]))

    flags = [ELSEWHERE_FLAG] if kind == ELSEWHERE else []
    if anywhere and may_be_abroad(location, cfg, description, link):
        flags.append(MAYBE_ABROAD_FLAG)
    for label, pattern, penalty in _scoring(cfg, "flags"):
        if phrases.search(pattern, body):
            flags.append(label)
            score -= penalty
            reasons.append(f"{label.lower()} {f'-{penalty}' if penalty > 0 else f'+{-penalty}'}")

    # One kept for its words is held to your least score as if its title were one of yours, or none would ever pass.
    short = max(0, score + (TITLE_POINTS if other else 0)) < least - withheld
    score = max(0, min(100, score))
    if short and not added:
        return Verdict(False, "score", score=score, track=track, location_kind=kind)
    return Verdict(True, "", score, OTHER_TRACK if other else track, kind, reasons, flags)


def reach(cfg: dict[str, Any]) -> tuple[int, int]:
    """The least and the most a posting with a title and place you asked for can score, before any flag takes points
    off, as (a plain match, the best match). A flag with points below 0 adds them to the best.

    A plain match has no skill in it, no senior word unless every role type needs one, and the place worth fewest
    points among those you take. The best has a top-level title, your best place and every skill. `doctor` holds
    these against min_score, since a limit nothing can reach stops a search without saying so.
    """
    scoring, location = cfg.get("scoring") or {}, cfg.get("location") or {}
    places = [PLACE_POINTS["local"]] if any(location.get(key) for key in ("places", "local", "local_exact")) else []
    places += [PLACE_POINTS["remote"]] if location.get("accept_remote", True) else []
    places = places or [PLACE_POINTS["unknown"]]
    levels = [LEVEL_POINTS[kind] for kind in ("top", "mid") if scoring.get(f"level_{kind}")]
    tracks = [track for track in cfg.get("track") or [] if isinstance(track, dict)]
    needs_level = bool(tracks) and all(track.get("needs_level") for track in tracks)
    skills = sum(weight for _pattern, weight in scoring.get("keywords") or [] if weight > 0)
    liked = sum(-entry[2] for entry in scoring.get("flags") or [] if entry[2] < 0)
    return (TITLE_POINTS + min(places) + (min(levels) if needs_level and levels else 0),
            min(100, TITLE_POINTS + max(places) + max(levels, default=0) + min(KEYWORD_CAP, skills) + liked))


def settings_key(cfg: dict[str, Any]) -> str:
    """A short fingerprint of the search.toml settings `evaluate` reads: the places, the role types, [scoring], the
    industries and cities that let a role type or a place through, and the least a posting must score. The database keeps
    the one its prospects were scored with, so the next sweep rescores them after any of these change. Settings that only
    order what you see, such as [freshness] or the points for a city, aren't in it, so changing them drops nothing. Nor is
    the Census list that measures miles, except while it's missing: then places are judged by name alone, so the next
    sweep after it arrives rescores them with their miles."""
    return hashlib.sha256(settings_used(cfg).encode()).hexdigest()[:16]


def settings_used(cfg: dict[str, Any]) -> str:
    """The settings settings_key fingerprints, written out as JSON, so what a posting was judged with can be read back
    (settings_judged) to tell what a change lets in."""
    promote = cfg.get("promote") or {}
    used = {"location": cfg.get("location"), "scoring": cfg.get("scoring"), "track": cfg.get("track"),
            "industry": promote.get("industry"), "mentions_needed": promote.get("mentions_needed"),
            # What a preferred city keeps, and not its points, which only order what you see.
            "cities": [{key: item[key] for key in ("name", "match") if item.get(key)} for item in _tables(promote.get("cities"))],
            "min_score": (cfg.get("run") or {}).get("min_score"),
            "relocate_min_score": (cfg.get("run") or {}).get("relocate_min_score")}
    if nearby.waiting(cfg):
        used["unmeasured"] = True
    if nearby.outgrown(cfg):
        used["no_edges"] = True
    return json.dumps(used, sort_keys=True, default=str)


def settings_judged(used: str | None) -> dict[str, Any] | None:
    """A config holding the settings settings_used wrote, as much of one as judging a posting's title and place needs,
    or None when they can't be read back, or were written while the Census list was missing, or was one without
    each place's land: miles, or a city's edge, weren't measured then, and judging with them now would measure them."""
    try:
        was = json.loads(used or "")
    except ValueError:
        return None
    if not isinstance(was, dict) or was.get("unmeasured") or was.get("no_edges"):
        return None
    promote = {key: was[key] for key in ("industry", "mentions_needed", "cities") if was.get(key) is not None}
    run = {key: was[key] for key in ("min_score", "relocate_min_score") if was.get(key) is not None}
    return {"location": was.get("location") or {}, "scoring": was.get("scoring") or {}, "track": was.get("track") or [],
            "promote": promote, "run": run}
