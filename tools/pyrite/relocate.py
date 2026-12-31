"""Whether a job somewhere else pays enough to move for: its pay after tax and local prices, against what you earn now
where you live.

Two numbers answer it:

- The break-even: the pay there whose take-home, scaled by the difference in prices, equals your take-home now at
  home. Pay at it, and you'd live as you do now; above it, better.
- What the posting's range is worth in home dollars: the bottom, middle and top of it (from pay.parse), each taken home
  there, scaled back to home prices, and said as the pay at home that would leave as much, before tax like the pay it's
  set beside.

Prices come in two views, from prices.py. All prices compares BEA's all-items price levels, as for someone whose
housing costs track the local market the way BEA's average household's do. Renting at market weighs housing at
`housing_share` of spending (30% unless set), since moving means paying today's rent or today's house prices there,
and the rest at all items with housing taken out. Taxes come from taxes.py, with its assumptions: wages only, the
standard deduction, the main payroll and local taxes.

Base pay only, on both sides. A bonus, equity or a signing bonus isn't counted, whatever the posting says, and
neither is the cost of moving itself. Remote jobs and jobs in your own area aren't compared: they don't ask you to move.
"""
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from . import pay, prices, taxes
from .score import ELSEWHERE, US_STATES

FILING_CHOICES = (("single", "Single"), ("married", "Married, filing jointly"))
HOUSING_CHOICES = (("rent", "I rent"), ("own", "I own"))
DEFAULT_HOUSING_SHARE = 30
# Location kinds that mean moving: kept though outside your area, or kept with no telling where it is.
MOVING_KINDS = (ELSEWHERE, "unknown")
NOT_COUNTED = "Base pay only: a bonus, equity, a signing bonus and the cost of moving aren't counted."


def _table(cfg: dict[str, Any], name: str) -> dict[str, Any]:
    """A section of search.toml, or an empty one when it's written as something else, which store.config_warnings names."""
    held = cfg.get(name)
    return held if isinstance(held, dict) else {}


def _one_of(value: Any, choices: tuple[tuple[str, str], ...]) -> bool:
    return isinstance(value, str) and value in dict(choices)


def settings(cfg: dict[str, Any]) -> dict[str, Any]:
    """[relocation] from search.toml, with its defaults. current_pay is None until it's set."""
    raw = _table(cfg, "relocation")
    current = raw.get("current_pay")
    share = raw.get("housing_share", DEFAULT_HOUSING_SHARE)
    local = raw.get("home_local_taxes")
    return {
        "current_pay": float(current) if isinstance(current, int | float) and not isinstance(current, bool) and current > 0 else None,
        "filing": raw["filing"] if _one_of(raw.get("filing"), FILING_CHOICES) else "single",
        "housing": raw["housing"] if _one_of(raw.get("housing"), HOUSING_CHOICES) else "rent",
        "housing_share": float(share) / 100 if isinstance(share, int | float) and not isinstance(share, bool) and 0 < share < 100
        else DEFAULT_HOUSING_SHARE / 100,
        # None while unset, when the home state's statewide local tax, if it has one, is counted. [] is none at all.
        "home_local_taxes": [key for key in local if isinstance(key, str) and key in taxes.LOCAL] if isinstance(local, list) else None,
        "own_local_taxes": own_taxes(raw),
    }


def own_taxes(raw: dict[str, Any]) -> list[taxes.LocalTax]:
    """Your own local taxes from [relocation] own_local_taxes, leaving out any that can't be used: problems() names them."""
    entries = raw.get("own_local_taxes")
    found = []
    for entry in entries if isinstance(entries, list) else []:
        try:
            found.append(taxes.own_local_tax(entry if isinstance(entry, dict) else {}))
        except ValueError:
            continue
    return found


def problems(cfg: dict[str, Any]) -> list[str]:
    """What's wrong under [relocation], each a sentence naming the setting. Numbers are checked with the rest."""
    raw = cfg.get("relocation")
    if not isinstance(raw, dict):
        return []
    found = []
    for key, choices in (("filing", FILING_CHOICES), ("housing", HOUSING_CHOICES)):
        if key in raw and not _one_of(raw[key], choices):
            found.append(f"{key} under [relocation] is {raw[key]!r}, which needs to be one of "
                         f"{', '.join(repr(value) for value, _label in choices)}.")
    share = raw.get("housing_share")
    if isinstance(share, int | float) and not isinstance(share, bool) and not 0 < share < 100:
        found.append(f"housing_share under [relocation] is {share}, which needs to be a percent between 0 and 100, as in 30.")
    local = raw.get("home_local_taxes")
    if local is not None:
        if not isinstance(local, list):
            found.append("home_local_taxes under [relocation] needs to be a list, as in [\"nyc\"].")
        else:
            unknown = [str(key) for key in local if not isinstance(key, str) or key not in taxes.LOCAL]
            if unknown:
                found.append(f"home_local_taxes under [relocation] names {', '.join(map(repr, unknown))}, which Pyrite doesn't know. "
                             "`pyrite relocate --taxes` lists the ones it does.")
    own = raw.get("own_local_taxes")
    if own is not None:
        if not isinstance(own, list):
            found.append('own_local_taxes under [relocation] needs to be a list, as in [{ name = "Transit district tax", rate = 0.5 }].')
        else:
            for at, entry in enumerate(own, 1):
                try:
                    taxes.own_local_tax(entry if isinstance(entry, dict) else {})
                except ValueError as err:
                    found.append(f"own_local_taxes under [relocation], number {at}: {err}.")
    return found


@dataclass(frozen=True)
class Home:
    area: prices.Area
    state: str
    local: tuple[taxes.Local, ...]  # Keys of taxes.LOCAL, then your own.
    pay: float | None
    filing: str
    housing: str
    housing_share: float
    missed: str = ""  # Why it isn't the metro area you named, when that couldn't be used and your state stands in.


def home(cfg: dict[str, Any]) -> Home | str:
    """Where you live and what you earn there, from [market] and [relocation], or a sentence saying what's missing."""
    market = _table(cfg, "market")
    rules = settings(cfg)
    country = str(market.get("country") or "United States").strip().lower()
    if country not in ("us", "usa", "u.s.", "united states", "united states of america"):
        return "The relocation comparison covers the United States only, and [market] country names another."
    state_name = str(market.get("state") or "").strip()
    abbr = prices.state_code(state_name) if state_name else None
    area: prices.Area | None = prices.find_metro(str(market["metro"])) if market.get("metro") else None
    missed = ""
    if market.get("metro") and area is None:
        missed = f"The price levels have no metro area called '{market['metro']}'"
        if abbr is None:
            return f"{missed}. Write it as the BLS does, as in \"Madison, WI\", under [market] (Where you'll work, on the Profile tab)."
        missed += f", so {US_STATES[abbr]}'s average prices stand for home."
    if area is not None and abbr is None:
        abbr = area.states[0]
    if abbr is None:
        return "Set your metro area or state under [market] (Where you'll work, on the Profile tab), so Pyrite knows where home is."
    if area is None:
        area = prices.state(abbr)
    named = rules["home_local_taxes"]
    local = (*(named if named is not None else taxes.local_for(abbr, "")), *rules["own_local_taxes"])
    return Home(area, abbr, local, rules["current_pay"], rules["filing"], rules["housing"], rules["housing_share"], missed)


def _ratios(home_area: prices.Area, there: prices.Area, share: float) -> dict[str, float]:
    weight = prices.about()["housing_weight"]
    housing = there.housing / home_area.housing
    rest = there.without_housing(weight) / home_area.without_housing(weight)
    return {"all": there.all_items / home_area.all_items, "housing": housing, "rent": share * housing + (1 - share) * rest}


def _tax_lines(result: taxes.TakeHome) -> list[dict[str, Any]]:
    return [{"label": label, "amount": round(amount)} for label, amount in result.lines if round(amount)]


NO_PAY = ("Set your current or last pay on the Settings tab, under Relocation, to see what a job there would have to pay to leave "
          "you living as well.")


def compare(place: prices.Found, comp: str, cfg: dict[str, Any], here: Home | None = None) -> dict[str, Any]:
    """The comparison for a job at `place` paying `comp` (a posting's pay text), as the job's panel and the command
    show it. With no current pay set, it's what the job's own pay is worth at home and nothing set against yours, and
    ValueError when there's no such pay either."""
    here = here or _home_or_raise(cfg)
    local = taxes.local_for(place.state, place.city)
    ratios = _ratios(here.area, place.area, here.housing_share)
    found = pay.parse(comp or "")
    in_dollars = found is not None and found.currency == "USD"
    if here.pay is None and not in_dollars:
        raise ValueError(NO_PAY)
    now = taxes.take_home(here.pay, here.state, here.filing, here.local) if here.pay else None
    same = taxes.take_home(here.pay, place.state, here.filing, local) if here.pay else None
    points = [("Bottom", found.low), ("Middle", found.middle), ("Top", found.high)] if found and in_dollars else []
    if found and found.high == found.low:
        points = [("Stated pay", found.low)]
    views = []
    for view, label in (("all", "All prices"), ("rent", f"Renting at market ({here.housing_share:.0%} on housing)")):
        ratio = ratios[view]
        break_even = round(taxes.solve_wages(now.net * ratio, place.state, here.filing, local), -2) if now else None
        shown = []
        for name, amount in points:
            net = taxes.take_home(amount, place.state, here.filing, local).net
            worth = taxes.solve_wages(net / ratio, here.state, here.filing, here.local)
            shown.append({"label": name, "pay": round(amount), "net": round(net), "worth": round(worth),
                          "change": round(worth / here.pay - 1, 3) if here.pay else None})
        views.append({"id": view, "label": label, "ratio": round(ratio, 4), "break_even": break_even, "points": shown})
    lead = _lead(here)
    views.sort(key=lambda v: v["id"] != lead)
    return {
        "home": {"name": here.area.name, "state": here.state, "pay": round(here.pay) if here.pay else None,
                 "net": round(now.net) if now else None, "taxes": _tax_lines(now) if now else [], "local": [taxes.resolve(item).name for item in here.local]},
        "there": {"name": place.area.name, "kind": place.area.kind, "state": place.state, "said": place.said,
                  "places": place.places, "local": [taxes.resolve(item).name for item in local],
                  "same_pay_net": round(same.net) if same else None, "same_pay_taxes": _tax_lines(same) if same else []},
        "prices": {"all": round(ratios["all"], 4), "housing": round(ratios["housing"], 4)},
        "views": views,
        "lead": lead,
        "range": {"low": round(found.low), "high": round(found.high), "currency": found.currency} if found else None,
        "summary": _summary(here, place, views[0], found, in_dollars),
        "notes": _notes(here, place, found, in_dollars),
        "about": prices.about(),
    }


def _lead(here: Home) -> str:
    """The view that leads for them: renters pay market rents wherever they go, and owners are compared on all prices."""
    return "rent" if here.housing == "rent" else "all"


def worth_at_home(here: Home, area: prices.Area, state: str, city: str, amount: float) -> float:
    """The pay at home that would leave you living as well as `amount` does in `city`, `state`, at `area`'s prices."""
    net = taxes.take_home(amount, state, here.filing, taxes.local_for(state, city)).net
    return taxes.solve_wages(net / _ratios(here.area, area, here.housing_share)[_lead(here)], here.state, here.filing, here.local)


def matching(here: Home, area: prices.Area, state: str, city: str) -> int:
    """The pay there, to the nearest thousand, that would leave you living as you do now: the break-even of `compare`."""
    assert here.pay is not None
    now = taxes.take_home(here.pay, here.state, here.filing, here.local).net
    needed = now * _ratios(here.area, area, here.housing_share)[_lead(here)]
    return round(taxes.solve_wages(needed, state, here.filing, taxes.local_for(state, city)) / 1000) * 1000


def _home_or_raise(cfg: dict[str, Any]) -> Home:
    found = home(cfg)
    if isinstance(found, str):
        raise ValueError(found)
    return found


def _money(amount: float) -> str:
    return pay.money(amount)


def _summary(here: Home, place: prices.Found, lead: dict[str, Any], found: pay.Range | None, in_dollars: bool) -> str:
    view = "renting at market" if lead["id"] == "rent" else "on all prices"
    middle = next((p for p in lead["points"] if p["label"] in ("Middle", "Stated pay")), None)
    which = "Its stated pay" if middle and middle["label"] == "Stated pay" else "The middle of its range"
    worth = f"{which}, {_money(middle['pay'])}, is worth {_money(middle['worth'])} at home" if middle else ""
    if here.pay is None:
        return f"{worth} ({view}). Set your current or last pay under Relocation, on the Settings tab, to see how that compares."
    said = f"To live as well in {place.area.name} as on your {_money(here.pay)} at home, you'd need about {_money(lead['break_even'])} ({view})."
    if not found:
        return f"{said} The posting gives no pay range to set against it."
    if not in_dollars:
        return f"{said} Its range is in {found.currency}, which isn't compared."
    if not middle:
        return said
    change = middle["change"]
    how = f"{abs(change):.0%} {'more' if change > 0 else 'less'} than your own pay" if abs(change) >= 0.005 else "about your own pay"
    return f"{said} {worth}: {how}."


def _notes(here: Home, place: prices.Found, found: pay.Range | None, in_dollars: bool) -> list[str]:
    about = prices.about()
    notes = [NOT_COUNTED, "What pay is worth at home is before tax too: the pay where you live that would leave you as much to live on."]
    if here.missed:
        notes.append(here.missed)
    if place.area.kind == "state":
        notes.append(f"{place.said} isn't one of a metro area's principal cities, so {place.area.name}'s average prices are used, "
                     "which run high for a small town.")
    if place.places > 1:
        notes.append(f"The posting names more than one place. This is for {place.said}.")
    if here.housing == "own":
        notes.append("You own your home, so All prices leads. If your housing costs are well under today's market, as with an "
                     "older mortgage, moving would cost you more than either view shows.")
    if found and not in_dollars:
        notes.append(f"The range is in {found.currency}, so it isn't turned into home dollars.")
    notes.append(f"Taxes: {here.filing} filer, wages only, the standard deduction, {taxes.FEDERAL_YEAR} federal tables and each "
                 "state's latest. Local taxes beyond the main ones are left out.")
    notes.append(f"Prices: BEA Regional Price Parities for {about['year']}, released {about['released']}. Housing is measured "
                 "from rents.")
    return notes


def for_job(job: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any] | None:
    """The comparison for a job's panel, or None for a job that doesn't ask you to move: remote, in your area, or with
    no place named. When it can't be worked out, {"problem": a sentence}."""
    if job.get("location_kind") not in MOVING_KINDS or not (job.get("location") or "").strip():
        return None
    try:
        return _for_job(job, cfg)
    except prices.Unavailable as err:
        return {"problem": f"Pyrite couldn't get BEA's price levels, which it downloads the first time: {err}"}


def _for_job(job: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any] | None:
    here = home(cfg)
    if isinstance(here, str):
        return {"problem": here}
    place = prices.find(job["location"])
    if place is None:
        return {"problem": f"Pyrite couldn't tell where \"{job['location']}\" is, so it can't compare pay there with yours."}
    if place.area.code == here.area.code:
        return None  # In your own area after all, so there's nothing to move for.
    try:
        return compare(place, job.get("comp") or "", cfg, here)
    except ValueError as err:
        return {"problem": str(err), "there": {"name": place.area.name}}


def pay_at_home(job: dict[str, Any], here: Home | str) -> dict[str, Any] | None:
    """What a job's own listed pay would be worth where you live, by `worth_at_home`, as {"low", "high"}, for its row beside
    the pay as posted, with the `place` it's for when it names more than one, and `up_to` for a pay with no bottom. None
    when it asks for no move, gives no pay in dollars, or can't be placed."""
    if isinstance(here, str) or job.get("location_kind") != ELSEWHERE:
        return None
    found, place = pay.parse(job.get("comp") or ""), prices.find(job.get("location") or "")
    if found is None or found.currency != "USD" or found.implausible or place is None or place.area.code == here.area.code:
        return None
    weight = prices.about()["housing_weight"]
    low, high = (round(_worth(here, place.area, place.state, place.city, amount, weight)) for amount in (found.low, found.high))
    return {"low": low, "high": high, **({"place": place.said} if place.places > 1 else {}),
            **({"up_to": True} if re.match(r"\s*up to\b", job.get("comp") or "", re.I) else {})}


# The page asks this of every far prospect each time it's drawn, and most of the answers are the last ones.
@lru_cache(maxsize=4096)
def _worth(here: Home, area: prices.Area, state: str, city: str, amount: float, weight: float) -> float:
    """`worth_at_home`, kept. `weight` is housing's share of the price levels, which goes with them and isn't in an Area."""
    return worth_at_home(here, area, state, city, amount)


def text(result: dict[str, Any]) -> str:
    """The comparison as lines for a terminal."""
    if "problem" in result:
        return str(result["problem"])
    home_, there = result["home"], result["there"]
    lines = [result["summary"], ""]
    if home_["pay"]:
        lines.append(f"Home: {home_['name']}, {_money(home_['pay'])}, taking home {_money(home_['net'])} a year.")
        lines.append(f"There: {there['name']}. The same pay there would take home {_money(there['same_pay_net'])}.")
    else:
        lines += [f"Home: {home_['name']}.", f"There: {there['name']}."]
    if there["local"]:
        lines.append(f"Local taxes there: {', '.join(there['local'])}.")
    lines.append(f"Prices there: {result['prices']['all'] - 1:+.1%} on everything, {result['prices']['housing'] - 1:+.1%} on housing.")
    for view in result["views"]:
        lines.append("")
        lines.append(f"{view['label']}: break-even pay {_money(view['break_even'])}" if view["break_even"] else f"{view['label']}:")
        for point in view["points"]:
            against = "" if point["change"] is None else f" ({point['change']:+.0%})"
            lines.append(f"  {point['label']} {_money(point['pay'])}: takes home {_money(point['net'])}, worth "
                         f"{_money(point['worth'])} at home{against}")
    lines.append("")
    lines += [f"- {note}" for note in result["notes"]]
    return "\n".join(lines)


def known_tax(key: str) -> dict[str, Any]:
    """One of Pyrite's own local taxes, as the Settings tab and `pyrite relocate --taxes` list it."""
    tax = taxes.LOCAL[key]
    where = ("anywhere in the state, unless a city's own applies" if tax.statewide
             else f"in {', '.join(tax.places)}" if tax.places else "")
    return {"key": key, "name": tax.name, "state": tax.state, "state_name": US_STATES.get(tax.state, tax.state),
            "year": tax.year, "rate": taxes.describe(tax), "where": where, "note": tax.note}


def own_entry(tax: taxes.LocalTax, entry: dict[str, Any]) -> dict[str, Any]:
    """One of your own local taxes, as search.toml has it and in words."""
    return {**{k: entry[k] for k in ("name", "rate", "over", "over_married", "base") if k in entry}, "said": taxes.describe(tax)}


def local_view(cfg: dict[str, Any]) -> dict[str, Any]:
    """Your local taxes at home and Pyrite's table to pick from, for the Settings tab."""
    raw = _table(cfg, "relocation")
    rules = settings(cfg)
    market = _table(cfg, "market")
    state_name = str(market.get("state") or "").strip()
    abbr = prices.state_code(state_name) if state_name else None
    named = rules["home_local_taxes"]
    entries = [entry for entry in raw.get("own_local_taxes") or [] if isinstance(entry, dict)] \
        if isinstance(raw.get("own_local_taxes"), list) else []
    own = []
    for entry in entries:
        try:
            own.append(own_entry(taxes.own_local_tax(entry), entry))
        except ValueError:
            continue
    return {
        "named": named, "own": own, "unset": named is None,
        # While none are named, the home state's statewide one counts, so the page says which that is.
        "default": taxes.local_for(abbr, "") if abbr and named is None else [],
        "home": {"metro": market.get("metro") or "", "state": state_name},
        "table": [known_tax(key) for key in sorted(taxes.LOCAL, key=lambda k: (taxes.LOCAL[k].state, k))],
        "bases": taxes.OWN_BASES, "max_rate": taxes.OWN_MAX_RATE,
    }


def local_taxes_text(words: str = "") -> str:
    """The local taxes Pyrite knows that match `words`, or all of them, for choosing home_local_taxes."""
    keys = taxes.search_local(words)
    if not keys:
        return (f"Pyrite's table has no local tax matching \"{words}\". If you pay one, add it yourself under "
                "[relocation] own_local_taxes, or have Claude look it up: `pyrite relocate --research-taxes \"City, ST\"`.")
    lead = "Local income taxes Pyrite knows" + (f", matching \"{words}\"" if words else "")
    lines = [f"{lead}. Name the ones you pay at home under [relocation] home_local_taxes:", ""]
    for key in sorted(keys, key=lambda k: (taxes.LOCAL[k].state, k)):
        tax = known_tax(key)
        where = f" Charged {tax['where']}." if tax["where"] else ""
        lines.append(f"  {key:<14} {tax['state_name']}: {tax['name']}, {tax['rate']} ({tax['year']}).{where}")
    lines += ["", "One that isn't here, such as a district's, goes under own_local_taxes as a rate over a threshold:",
              '  own_local_taxes = [{ name = "Transit district tax", rate = 0.5, over = 0, base = "wages" }]',
              "`pyrite relocate --research-taxes \"City, ST\"` has Claude look up the ones where you live, with sources."]
    return "\n".join(lines)
