"""Which states have more of your work, now and over ten years, for the Outlook view of the map on Prospects.

Two readings of each state for one occupation at a time, never blended, since any weights between them would be made up.
Both come from the projections each state's own labour office makes, which Projections Central gathers into one file:

- Now is how common the work is: its share of the state's jobs against its share of the country's, in the year the
  projections start from. It counts jobs that exist, so it isn't openings. A raw count would only draw a map of where
  people live.
- Long term is the ten-year change in those jobs against the middle state's for the same work. Software grows nearly
  everywhere and typing nowhere, so by the change alone nearly every state would be one shade. The country's own projection
  is no yardstick, since the Bureau of Labor Statistics makes that one another way and it runs lower. Every state projects
  its own way too, so a small difference between two means little.

The BLS's newer counts aren't used, since it turns away any program that doesn't send a person's email address with each
request, and nobody should have to give theirs for a map.

A state is given one of five bands, or none and why: no figure, too few jobs to go by, or for other years than most states'.
One with none is never drawn as the least. Both the map and its words come from this one judgement. A third reading, what the
work pays in each metro area and what that's worth at home, is wages.py's.

The figures come as whole files, the same for everyone, and are read here, so no request says what you do or where. They're
kept in the workspace under data/market/occupations. Your occupations are `occupations` under [market].
"""
import csv
import io
import json
import math
import re
import statistics
import tomllib
from collections import Counter
from collections.abc import Iterable
from typing import Any

from . import market, nearby, prices, publicfile, store, wages
from .score import US_STATES

# Answers with where the newest file is for the next few minutes.
PROJECTIONS = "https://public.projectionscentral.org/projections/file/longterm/csv"
PROJECTIONS_ABOUT = "https://projectionscentral.org/"
ALL_WORK, US = "00-0000", "US"  # Every occupation together, and the whole country among the states.
TABLE, KEY = "market", "occupations"
CODE = re.compile(r"\d\d-\d{4}")
MOST_PICKED = 3
MOST_OFFERED = 5
MOST_FOUND = 20
TOO_FEW = 100  # Jobs in a state, as they're rounded to the nearest ten, so one more or less would move a smaller state a band.
FEWEST_ADDED = 10  # Jobs added a year, under which the rounding hides what openings are made of.
FEWEST_STATES = 45  # An answer with fewer states than this in it is half a file.

# Where one band ends and the next begins, and what each is called.
NOW_CUTS = (0.5, 0.8, 1.25, 1.5)
NOW_SAID = ("Much less common", "Less common", "About the US share", "More common", "Much more common")
LATER_CUTS = (-8.0, -3.0, 3.0, 8.0)  # Points of change past the middle state's.
LATER_SAID = ("Far behind most states", "Behind most states", "About the middle", "Ahead of most states", "Far ahead of most states")

NO_FIGURE = "This state gives no figure for this work."
FEW = "The state counts too few of these jobs to go by."

# ---- Fetching ----

def _projections() -> dict[str, Any]:
    """Each state's own ten-year projection for every occupation it gives one for, from Projections Central's one file."""
    host = PROJECTIONS.split("/")[2]
    try:
        where = json.loads(publicfile.download(PROJECTIONS))["content"]
        if not isinstance(where, str) or not where.startswith("https://"):
            raise ValueError
    except (ValueError, KeyError, TypeError) as err:
        raise publicfile.Unavailable(f"{host} didn't say where its file is.") from err
    body = publicfile.download(where)
    abbr = {name: state for state, name in US_STATES.items()} | {"United States": US}
    years: dict[str, list[int]] = {}
    titles: dict[str, str] = {}
    totals: dict[str, float | None] = {}
    states: dict[str, dict[str, list[Any]]] = {}
    try:
        for row in csv.DictReader(io.StringIO(body.decode("utf-8-sig", errors="replace"))):
            state, code = abbr.get(row["areaname"].strip()), row["code"].strip()
            if state is None or not CODE.fullmatch(code):
                continue
            if code == ALL_WORK:
                totals[state] = publicfile.number(row["base"])
                continue
            titles.setdefault(code, row["name"].strip().removesuffix(" (SOC 2018)"))
            years.setdefault(state, [int(row["baseyear"]), int(row["projyear"])])
            states.setdefault(code, {})[state] = [publicfile.number(row[head]) for head in ("base", "percentchange", "avgannualopenings")]
    except (KeyError, ValueError, AttributeError, csv.Error) as err:
        raise publicfile.Unavailable(f"The file from {host} wasn't the table it should be.") from err
    if len(years) < FEWEST_STATES or not all(totals.get(state) for state in years) or US not in years:
        raise publicfile.Unavailable(f"The file from {host} was missing states, so it wasn't used.")
    for state in _growth_alone(states, years):
        for rows in states.values():
            if state in rows:
                rows[state][2] = None
    # A few states still count by an old list or lump two occupations together, and there's no US share to set those beside.
    states = {code: rows for code, rows in sorted(states.items()) if US in rows}
    titles = {code: titles[code] for code in states}
    return {"years": years, "titles": titles, "totals": totals, "states": states}


def _growth_alone(states: dict[str, dict[str, list[Any]]], years: dict[str, list[int]]) -> list[str]:
    """The states whose openings are only the jobs added each year, with no one replaced, as New York's are. Everyone else's
    run several times that, so theirs can't be said beside them."""
    seen: dict[str, list[bool]] = {}
    for rows in states.values():
        for state, (jobs, change, openings) in rows.items():
            first, last = years[state]
            added = (jobs or 0) * (change or 0) / 100 / max(1, last - first)
            if openings is not None and added >= FEWEST_ADDED:
                seen.setdefault(state, []).append(openings < added * 1.2)
    return [state for state, each in seen.items() if sum(each) > len(each) / 2]


def _whole(held: Any) -> bool:
    """Whether what's kept is what this version keeps, all of it, since a page is judged from it row by row."""
    if not isinstance(held, dict) or not all(isinstance(held.get(key), dict) for key in ("states", "titles", "years", "totals")):
        return False
    number = lambda value: value is None or isinstance(value, int | float) and not isinstance(value, bool)
    rows = [row for states in held["states"].values() for row in (states.values() if isinstance(states, dict) else [None])]
    return (held["states"].keys() <= held["titles"].keys() and all(isinstance(row, list) and len(row) == 3 and all(map(number, row)) for row in rows)
            and all(isinstance(pair, list) and len(pair) == 2 and all(isinstance(year, int) for year in pair) for pair in held["years"].values())
            and US in held["years"] and all(number(held["totals"].get(state)) and held["totals"].get(state) for state in held["years"]))


WORK = publicfile.Kept("work", lambda: _projections(), _whole)


# ---- Judging a state ----

def band(value: float, cuts: tuple[float, ...]) -> int:
    """1 for the least to 5 for the most. A value on a cut is in the band nearer the middle."""
    low, under, over, high = cuts
    return 1 if value < low else 2 if value < under else 3 if value <= over else 4 if value <= high else 5


def _now(row: list[Any] | None, total: float | None, nation: float | None) -> dict[str, Any]:
    """How common the work is in one state, with `total` jobs of every kind, against `nation`, its jobs in every 1,000 across
    the country."""
    if row is None or row[0] is None or not total:
        return {"none": NO_FIGURE}
    per = row[0] / total * 1000
    said: dict[str, Any] = {"jobs": round(row[0]), "per": round(per, 3)}
    if not nation or row[0] < TOO_FEW:
        return {"none": FEW if nation else NO_FIGURE, **said}
    share = round(per / nation, 2)
    at = band(share, NOW_CUTS)
    return {"band": at, "says": NOW_SAID[at - 1], "share": share, **said}


def _later(row: list[Any] | None, years: list[int] | None, usual: list[int], middle: float | None) -> dict[str, Any]:
    if row is None or years is None or row[1] is None:
        return {"none": NO_FIGURE}
    jobs, change, openings = row
    if jobs is None or jobs < TOO_FEW:  # Ten jobs either way would be a tenth of them.
        return {"none": FEW}
    said: dict[str, Any] = {"change": change, "years": years}
    if openings:  # None at all, in work with a hundred jobs or more, is how a state writes that it doesn't say.
        said["openings"] = round(openings)
    if years != usual or middle is None:
        return {"none": f"This state's projection is for {years[0]} to {years[1]}, so it isn't set beside the others.", **said}
    at = band(round(change - middle, 1), LATER_CUTS)
    return {"band": at, "says": LATER_SAID[at - 1], **said}


def _middle(rows: dict[str, list[Any]], years: dict[str, list[int]], usual: list[int]) -> float | None:
    """The middle state's change for one occupation, of those whose projections run between the usual years."""
    changes = [row[1] for state, row in rows.items() if state != US and row[1] is not None and (row[0] or 0) >= TOO_FEW and years.get(state) == usual]
    return round(statistics.median(changes), 1) if changes else None


def _usual(years: dict[str, list[int]]) -> list[int]:
    """The years most states' projections run between."""
    counted = Counter((first, last) for state, (first, last) in years.items() if state != US)
    return list(max((count, years) for years, count in counted.items())[1]) if counted else []


# ---- Your occupations ----

def _codes(cfg: dict[str, Any]) -> list[str]:
    """Every occupation in search.toml, as codes, past anything there that isn't one."""
    section = cfg.get(TABLE)
    held = section.get(KEY) if isinstance(section, dict) else None
    codes = [code.strip() for code in held if isinstance(code, str)] if isinstance(held, list) else []
    return [code for code in dict.fromkeys(codes) if CODE.fullmatch(code)]


def picked(cfg: dict[str, Any]) -> list[str]:
    """The occupations the map is shaded by."""
    return _codes(cfg)[:MOST_PICKED]


# Words that say how senior someone is, or nothing, in a title.
_PASSED = {"and", "of", "the", "or", "for", "in", "to", "all", "other", "senior", "sr", "junior", "jr", "principal", "staff", "lead", "associate",
           "i", "ii", "iii", "iv", "v", "level", "remote"}


# Titles employers use that the list of occupations doesn't, with where the federal list of job titles counts them, nearest
# first. The most words matched wins, so "software engineering manager" isn't read as a software engineer.
_KNOWN_AS = {
    ("software engineer", "firmware engineer", "embedded engineer", "backend engineer", "back end engineer", "full stack engineer",
     "full stack developer", "devops engineer", "platform engineer", "mobile developer"): ("15-1252",),
    ("frontend engineer", "front end engineer", "front end developer", "frontend developer"): ("15-1254", "15-1252"),
    ("machine learning engineer", "ml engineer", "ai engineer", "artificial intelligence", "ai scientist",
     "applied scientist", "research scientist"): ("15-2051", "15-1221", "15-1252"),
    ("ai architect", "ai systems architect", "software architect", "solutions architect", "systems architect"): ("15-1252", "15-1211", "15-1299"),
    ("data engineer",): ("15-1243", "15-1252", "15-2051"),
    ("data analyst", "analytics manager"): ("15-2051",),
    ("site reliability engineer", "system administrator", "network engineer"): ("15-1244", "15-1241"),
    ("security engineer", "security analyst", "cybersecurity"): ("15-1212",),
    ("test engineer", "qa engineer", "quality assurance engineer"): ("15-1253", "17-2112"),
    ("systems engineer",): ("15-1211", "15-1299", "17-2199"),
    ("ux designer", "ui designer", "product designer"): ("15-1255",),
    ("it manager", "software engineering manager", "software development manager", "software manager",
     "data science manager", "chief technology officer", "director software"): ("11-3021",),
    ("engineering manager", "director engineering", "head engineering", "vp engineering", "engineering director", "r d manager"): ("11-9041", "11-3021"),
    ("program manager", "project manager", "scrum master", "program management", "project management"): ("13-1082",),
    ("product manager", "product owner", "product management"): ("11-2021", "13-1082"),
    ("operations manager", "plant manager"): ("11-1021", "11-3051"),
    ("quality engineer", "manufacturing engineer", "process engineer", "production engineer", "reliability engineer", "continuous improvement"): ("17-2112",),
    ("controls engineer", "automation engineer", "robotics engineer", "mechatronics engineer", "instrumentation engineer"): ("17-2199", "17-2071", "17-2141"),
    ("hardware engineer",): ("17-2061", "17-2072"),
    ("supply chain manager", "logistics manager"): ("11-3071",),
    ("supply chain analyst", "supply chain"): ("13-1081",),
    ("buyer", "procurement specialist"): ("13-1020",),
    ("recruiter", "hr generalist", "talent acquisition"): ("13-1071",),
    ("business analyst", "management consultant"): ("13-1111", "15-1211"),
    ("account executive", "account manager"): ("41-3091",),
    ("customer success",): ("43-4051", "41-3091"),
    ("help desk", "it support"): ("15-1232",),
    ("office manager", "administrative assistant"): ("43-6014",),
    ("rn", "nurse"): ("29-1141",),
    ("lpn", "lvn"): ("29-2061",),
    ("cna", "nurse aide"): ("31-1131",),
    ("caregiver", "home health aide", "personal care aide"): ("31-1120", "39-9011"),
    ("teacher",): ("25-2021", "25-2022", "25-2031", "25-2052", "25-2058"),
    ("truck driver", "cdl", "trucker"): ("53-3032",),
    ("delivery driver",): ("53-3033",),
    ("warehouse", "warehouse worker", "order picker", "forklift"): ("53-7065", "53-7062", "43-5071"),
    ("hvac", "hvac technician"): ("49-9021",),
    ("secretary",): ("43-6014", "43-6011"),
    ("barista",): ("35-3023",),
    ("janitor", "custodian"): ("37-2011",),
    ("mechanic", "auto mechanic", "car mechanic"): ("49-3023",),
    ("bookkeeper",): ("43-3031",),
    ("server", "waitress", "waiter"): ("35-3031",),
}


# Names that mean something else beside another word, as in "data warehouse engineer" and "server administrator".
_ALONE = {"warehouse", "server", "mechanic", "hvac"}


def _stem(word: str) -> str:
    """'engineering', 'engineers' and 'engineer' as one, as the start of each."""
    if word.endswith(("y", "ies")) and len(word) > 5:
        return word.removesuffix("ies").removesuffix("y")  # "secretary" and "secretaries".
    for end in ("ing", "s"):
        if word.endswith(end) and len(word) > len(end) + 3:
            word = word.removesuffix(end)
    return word.removesuffix("e")


def _words(title: str) -> frozenset[str]:
    title = re.split(r",?\s*\bexcept\b", title.lower())[0]
    return frozenset(_stem(word) for word in re.findall(r"[a-z]+", title) if word not in _PASSED)


def _is_known(words: frozenset[str]) -> bool:
    """Whether these are the whole of a title in _KNOWN_AS."""
    return any(words == _words(name) for names in _KNOWN_AS for name in names)


def _known_as(words: frozenset[str]) -> tuple[str, ...]:
    """The occupations a title employers use is counted under, by the longest one of _KNOWN_AS that's all in `words`."""
    fits = [(len(own), codes) for names, codes in _KNOWN_AS.items() for name in names
            if (own := _words(name)) and (own == words if name in _ALONE else own <= words)]
    return max(fits, key=lambda fit: fit[0])[1] if fits else ()


def _titles() -> tuple[dict[str, str], str]:
    """Every occupation's name by its code, and why the list isn't here, if it isn't."""
    held, why = WORK.get()
    return (held["titles"] if held else {}), why


def suggest(roles: Iterable[str]) -> list[dict[str, str]]:
    """Up to five occupations nearest the roles given: those a title is known to be counted under, then by the words they
    share. A word counts for more the fewer occupations have it, so "engineer" alone brings none. The first role's nearest comes first."""
    names, _why = _titles()
    titles = {code: _words(title) for code, title in names.items()}
    seen = Counter(word for words in titles.values() for word in words)
    weigh = lambda words: sum(math.log(1 + len(titles) / max(1, seen[word])) for word in words)
    ranked = []
    for words in dict.fromkeys(_words(role) for role in roles):
        if not words:
            continue
        ahead = -2.0 if _is_known(words) else -0.9  # A title with every word of the role comes before a guess at part of it.
        near = [(ahead + n / 100, names[code], code) for n, code in enumerate(_known_as(words)) if code in names]
        by_name = {code for _nearness, _title, code in near}
        for code, own in titles.items():
            shared = weigh(words & own)
            if code not in by_name and shared and shared >= 0.6 * weigh(words) and shared >= 0.5 * weigh(own):
                near.append((-shared * 2 / (weigh(words) + weigh(own)), names[code], code))
        ranked.append(sorted(near))
    offered: dict[str, str] = {}
    for turn in range(MOST_OFFERED):  # The nearest to each role, then the next nearest to each.
        for near in ranked:
            if turn < len(near):
                offered.setdefault(near[turn][2], near[turn][1])
    return [{"code": code, "title": title} for code, title in offered.items()][:MOST_OFFERED]


def search(words: str) -> dict[str, Any]:
    """Occupations whose names have every word asked for, or one that starts with it: "nursing" finds nurses. Those the words
    are an employer's title for come first, and `more` is how many aren't listed. With none, the nearest by the words they
    share, as `near`. Raises publicfile.Unavailable when there's no list to search."""
    asked = [_stem(word) for word in re.findall(r"[a-z]+", words.lower())]
    if not asked:
        return {"found": []}
    names, why = _titles()
    if not names:
        raise publicfile.Unavailable(why)
    known = [code for code in _known_as(_words(words)) if code in names]
    # Before the titles that have the words when they're the title and no more, and after them when there's another word too.
    first = _is_known(_words(words))
    place = {code: at - len(known) if first else at + 1 for at, code in enumerate(known)}
    found = [(place.get(code, 0), title.lower().find(asked[0]), title, code) for code, title in names.items()
             if code in place or all(re.search(rf"\b{word}", title.lower()) for word in asked)]
    if len(found) > len(known) or known and len(asked) == 1:
        shown = [{"code": code, "title": title} for *_, title, code in sorted(found)[:MOST_FOUND]]
        return {"found": shown, **({"more": len(found) - len(shown)} if len(found) > len(shown) else {})}
    return {"found": suggest([words]), "near": True}


def save(add: object = None, remove: object = None) -> list[str]:
    """Add one occupation to those the map is shaded by, or take one off, in search.toml as it is now. One change at a
    time, so a page that's been open a while never undoes what another did since."""
    from . import confirm, profile, settings, tomledit  # Here, since they load much of Pyrite and only a save needs them.

    if store.IS_EXAMPLE:
        raise ValueError("This is the demo, so its occupations can't be changed. Point PYRITE_HOME at your own workspace to pick yours.")
    code = add if remove is None else remove
    if (add is None) == (remove is None) or not isinstance(code, str) or not CODE.fullmatch(code):
        raise ValueError("Pick an occupation from the list.")
    if add is not None:
        names, why = _titles()
        if not names:
            raise ValueError(f"The list of occupations isn't here, so nothing was saved. {why}")
        if code not in names:
            raise ValueError("That occupation isn't on the list. Pick one from the list.")
    with settings._lock:
        text = settings._read()
        cfg = tomllib.loads(text)
        codes = _codes(cfg)
        if (add is None) != (code in codes):
            return codes[:MOST_PICKED]  # It's how they want it already.
        if add is not None and len(codes) >= MOST_PICKED:
            raise ValueError(f"The map keeps up to {MOST_PICKED} occupations. Take one off first.")
        section = cfg.get(TABLE)
        if isinstance(section, dict) and isinstance(section.get(KEY), list):
            gone = [one for one in section[KEY] if isinstance(one, str) and one.strip() == remove]
            updated = tomledit.edit_list(text, TABLE, KEY, remove=gone, add=[code] if add is not None else [])
        else:
            updated = tomledit.set_value(text, TABLE, KEY, [code])
        if confirm.file_only("config", text, updated) or confirm.loosening("config", text, updated):
            raise ValueError("That would loosen a check on what drafts may say, which this never does. Nothing was saved.")
        if problems := store.config_problems(tomllib.loads(updated)):
            raise ValueError(f"{problems[0]} Nothing was saved.")
        profile.keep({"config": text}, "Changed the map's occupations")
        settings._write(store.CONFIG_PATH, updated)
    return picked(tomllib.loads(updated))


# ---- For the page ----

def _home(cfg: dict[str, Any]) -> str | None:
    location, area = cfg.get("location"), cfg.get(TABLE)
    named = str(area.get("state") or "") if isinstance(area, dict) else ""
    return (prices.state_code(named) if named else None) or (nearby.home_state(location) if isinstance(location, dict) else None)


def view(cfg: dict[str, Any], roles: Iterable[str], again: bool = False) -> dict[str, Any]:
    """Everything the Outlook view shows, for each occupation picked, or what to pick from. `again` is Try again."""
    if not market.is_us(cfg):
        return {"us": False}
    work, why = WORK.get(again)
    codes = picked(cfg)
    names = work["titles"] if work else {}
    known = [code for code in codes if not names or code in names]
    years, totals = (work["years"], work["totals"]) if work else ({}, {})
    usual = _usual(years)
    if again:
        prices.try_again()
    paid = wages.view(cfg, known, again, names) if known else {}
    shown = []
    source = {"years": usual, "url": PROJECTIONS_ABOUT} if work else None
    for code in known:
        rows = work["states"].get(code, {}) if work else {}
        middle = _middle(rows, years, usual)
        country = _now(rows.get(US), totals.get(US), None)
        shown.append({
            "code": code, "title": names.get(code, code), "middle": middle, "us": country,
            "states": {state: {"now": _now(rows.get(state), totals.get(state), country.get("per")),
                               "later": _later(rows.get(state), years.get(state), usual, middle)} if work else {} for state in US_STATES},
            "pay": paid["works"].get(code),
        })
    return {
        "us": True, "home": paid.get("state") or _home(cfg), "names": US_STATES, "occupations": shown, "most": MOST_PICKED,
        "gone": [code for code in codes if code not in known],
        "offered": [] if known else suggest(roles),
        "listed": bool(names),
        "bands": {"now": list(NOW_SAID), "later": list(LATER_SAID), "pay": list(wages.SAID)},
        "sources": {"now": source, "later": source, "pay": paid.get("source")},
        "failed": {"work": why, "pay": paid.get("failed", "")},
        # Where pay is scaled to, or what to set for that and where.
        "pay": {key: paid[key] for key in ("home", "mine", "needs", "tab", "missed", "whole_state", "for") if paid.get(key)},
    }
