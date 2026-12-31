"""Where you'll work: [location] and [market], with the prospects a change would move."""
import re
import sqlite3
from contextlib import closing
from typing import Any

from .. import dealbreakers, discover, factsdoc, market, nearby, score, store, tomledit, workspace
from ..steps import Draft, _and, _config, _list, _one_line, _pattern, contact_parts, drafter, view_part

MAX_PLACE = 120
# Prospects whose place would count differently are listed up to this many. The counts cover all of them.
MOVES_SHOWN = 12
MARKET_KEYS = ("state", "metro", "country")
# The lists that replace the built-in reading of a remote role's place, which assumes you're in the US.
WHERE_REMOTE_LISTS = ("remote_home", "remote_elsewhere")


def _whole(number: float) -> float | int:
    """A number as anyone would write it: 25, not 25.0."""
    return int(number) if float(number).is_integer() else number


def _where_view(cfg: dict[str, Any]) -> dict[str, Any]:
    """[location] and [market] as Where you'll work edits them. accept_remote and accept_relocation are as the filters
    read them when they're left out: remote taken, relocation not."""
    loc = cfg.get("location") or {}
    chosen = cfg["market"] if isinstance(cfg.get("market"), dict) else {}
    patterns = lambda key: [str(p) for p in loc.get(key) or []]
    return {
        "places": score._plain(loc.get("places")),
        "local": patterns("local"), "local_exact": patterns("local_exact"),
        "accept_remote": bool(loc.get("accept_remote", True)), "accept_relocation": bool(loc.get("accept_relocation", False)),
        "remote_home": patterns("remote_home") if loc.get("remote_home") is not None else None,
        "remote_elsewhere": patterns("remote_elsewhere") if loc.get("remote_elsewhere") is not None else None,
        "market": {key: str(chosen.get(key) or "") for key in MARKET_KEYS},
        "home": str(loc.get("home") or ""), "radius_miles": nearby.radius(loc),
        "area_miles": _whole(nearby.area_miles(loc)), "nearby_any_level": loc.get("nearby_any_level", True) is not False,
        "nearby_any_title": loc.get("nearby_any_title", True) is not False,
        "nearby": _nearby_view(loc),
    }


def _contact_place(facts: str, cfg: dict[str, Any]) -> str | None:
    """The town in your contact line, when an onsite job there wouldn't count as local yet, so Where you'll work can
    offer it. Setup asks for it in Name and contact first, and a job in your own town is the last one to drop."""
    found = factsdoc.Doc(facts).contact()
    parts = contact_parts(found[1])[0] if found else []
    town = next((part["text"] for part in parts if part["kind"] == "place"), "")
    if not town or len(town) > 100 or score.REMOTE.search(town) or not isinstance(cfg.get("location"), dict):
        return None
    try:
        counted = score.place_kind(town, "", cfg) == "local"
    except (KeyError, TypeError, ValueError, re.error):
        return None  # Settings the filters can't use are named on Needs you, and this waits for them.
    return None if counted else town


def _download_failed(loc: dict[str, Any]) -> bool:
    """Whether a download of a list that home and the miles need was tried and failed: here, while the dashboard runs,
    or by a check of the boards, which keeps the time it found the list missing until one is downloaded."""
    zip_home = nearby.ZIP.fullmatch(str(loc.get("home") or "").strip()) is not None
    if nearby.failed("place") or (zip_home and nearby.failed("zcta")):
        return True
    try:
        conn = store.reader()
    except sqlite3.Error:
        return False
    if conn is None:
        return False
    try:
        with closing(conn):
            return store.get_meta(conn, discover.PLACES_MISSING_SINCE) is not None
    except sqlite3.Error:
        return False


def _nearby_view(loc: dict[str, Any]) -> dict[str, Any] | None:
    """Where home is and the towns within the radius, as Where you'll work shows them, from the Census list if it's
    here. Nothing is downloaded for a view. `unmeasured` says home and the miles are both set but a list isn't here,
    and `failed` that a download was tried and failed. Miles copied by `pyrite init` or written by hand are set with
    no download tried: the next check of the boards tries it."""
    if not str(loc.get("home") or "").strip():
        return None
    found = nearby.home(loc)
    if not found:
        unmeasured = nearby.unmeasured(loc)
        return {"found": False, "have_list": nearby.have("place"), "unmeasured": unmeasured,
                "failed": unmeasured and _download_failed(loc)}
    return {"found": True, "label": found["label"], "state": found["state"], "near": nearby.towns_near(loc)}


def _why_place(location: str, cfg: dict[str, Any]) -> str:
    """Why a place is judged as it is, in words."""
    loc = cfg["location"]
    place = score.your_place(location, cfg)
    if place:
        return f"It matches “{place}”, one of your places."
    for key, flags in (("local", re.I), ("local_exact", 0)):
        for pattern in loc.get(key) or []:
            try:
                if re.search(pattern, location, flags):
                    return f"It matches the pattern {pattern!r} under {key}."
            except re.error:
                continue
    near = nearby.area(location, score._plain(loc.get("places")), loc)
    if near:
        return f"It's {_miles(near[1])} from “{near[0]}”, one of your places, so it's in its area."
    far, reach = nearby.distance(location, loc), nearby.radius(loc)
    unmeasured = nearby.unmeasured(loc)
    if far is None and nearby.at_home(location, loc):
        return ("It's your home town, which counts as local by name while miles from home can't be measured."
                + (" The Census Bureau's list of places isn't downloaded yet." if unmeasured else ""))
    if far is not None and reach is not None and far <= reach:
        return f"It's {_miles(far)} from home, within your {_miles(reach)}."
    kind = score.classify_location(location, "", cfg)
    cities = score.kept_for_city(location, cfg) if kind == "out" else []
    if cities:
        return (f"It's in or near {_and([f'“{name}”' for name in cities])}, a city you'd move to under Settings › Cities and "
                f"industries, so a job there is kept when it scores at least {score.moving_score(cfg):g}.")
    if kind == "unknown" and not score.REMOTE.search(location) and score.placed(location, "", cfg) != score.FAR:
        return ("It names no place to judge, so it's kept." if score.names_no_town(location, loc) else
                "It names your town but no state, so it's kept as a place Pyrite isn't sure of.")
    if far is not None and reach is not None and not score.REMOTE.search(location):
        beyond = f"It's {_miles(far)} from home, past your {_miles(reach)}, and isn't one of your places"
        return f"{beyond}, but you'll relocate, so it's kept." if loc.get("accept_relocation") else f"{beyond}."
    remote = bool(score.REMOTE.search(location))
    if remote and loc.get("accept_remote", True):
        mine = _where_remote_why(location, loc)
        if mine:
            return mine
    if kind == "remote":
        return "It reads as a remote role open to you."
    if kind == "unknown":
        return "It isn't one of your places, but you'll relocate, so it's kept."
    if remote and loc.get("accept_remote", True):
        return "It reads as a remote role open only somewhere else."
    if remote:
        return "It reads as remote, and you don't take remote roles."
    if unmeasured and nearby.towns_and_states(location):
        return ("Miles from home can't be measured until the Census Bureau's list of places is downloaded, which the next "
                "check of the boards tries again. Until then it's judged by name: it isn't one of your places, and you "
                "won't relocate.")
    return "It isn't one of your places, and you won't relocate."


# Where the setting that decided a tested place is, as its name and the tab it's on: "" is this section.
HERE = ("Where you'll work", "")
CITIES = ("Settings › Cities and industries", "settings/ranking")
REFUSED = ("Settings › Dealbreakers", "settings/dealbreakers")


def _judged(location: str, cfg: dict[str, Any]) -> dict[str, Any]:
    """What becomes of a job in a place by every setting that reads one (#760): the kind the filters give it, whether it's
    kept and as what, the setting that decided, with the tab it's on, and why, in words. The filters come first, as they do
    for a posting: one they leave out never reaches your dealbreakers."""
    kind = score.place_kind(location, "", cfg)
    remote = bool(score.REMOTE.search(location))
    moving = bool(cfg["location"].get("accept_relocation")) and (
        score.placed(location, "", cfg) == score.FAR if kind == score.ELSEWHERE else kind == "unknown" and remote)
    refused = next((hit for hit in dealbreakers.check({"location": location, "flags": [score.ELSEWHERE_FLAG] if kind == score.ELSEWHERE else []}, cfg)
                    if hit["rule"] in ("places", "flags")), None)
    why = [_why_place(location, cfg)]
    if kind == "out":
        said, by = ("Left out: it isn't in your area" if not remote else "Left out: you don't take remote roles"
                    if not cfg["location"].get("accept_remote", True) else "Left out: it's remote only somewhere else"), HERE
        if refused:
            why.append(f"{REFUSED[0]} refuses it too.")
    elif refused:
        said, by = ("Left out: you refuse this place" if refused["rule"] == "places" else "Left out: you refuse jobs outside your area"), REFUSED
        why = [f"{refused['label']}. A job there stays under Prospects, marked Dealbreaker, and isn't judged or drafted unless you pick it."]
    elif moving:
        said, by = "Kept, as a job you'd relocate for", HERE
    elif kind == score.ELSEWHERE:
        said, by = "Kept, as a job you'd relocate for, in a city you prefer", CITIES
    else:
        said, by = {"local": "Kept, as a job in your area", "remote": "Kept, as a remote role"}.get(
            kind, "Kept, as a place Pyrite isn't sure of"), HERE
    if not (refused and kind != "out"):
        why += _preferred_why(location, kind, cfg)
    return {"kind": kind, "said": said, "setting": by[0], "tab": by[1], "why": " ".join(why)}


def _preferred_why(location: str, kind: str, cfg: dict[str, Any]) -> list[str]:
    """What your preferred cities and industries do for a job in a place, where they do anything."""
    points, names, _, _ = score.promotion({"location": location}, cfg)
    if kind != "out":
        return [f"A job there gets {points:+g} Priority for “{names[0]}”, a city you prefer."] if names and points else []
    said = []
    vague = [score._city_name(city) for city in score.preferred_cities(location, cfg) if not score._city_said(city)]
    if vague:
        said.append(f"You prefer “{vague[0]}” under {CITIES[0]}, but with no state it could be any city of that name, so it keeps nothing.")
    anywhere = [str(each.get("name")) for each in score._tables(score._table(cfg.get("promote")).get("industry")) if each.get("anywhere") is True]
    if anywhere and (not score._abroad(score.read_place(location, "", "", cfg), cfg["location"]) or score.may_be_abroad(location, cfg)):
        said.append(f"A job plainly in {' or '.join(f'“{name}”' for name in anywhere)} is kept all the same, as {CITIES[0]} keeps "
                    f"{'that industry' if len(anywhere) == 1 else 'those industries'} anywhere.")
    return said


def _miles(value: float) -> str:
    return f"{value:g} {'mile' if value == 1 else 'miles'}" if value < 10 else f"{round(value)} miles"


def _where_remote_why(location: str, loc: dict[str, Any]) -> str | None:
    """Why a remote role is open to you or not by your own remote_home and remote_elsewhere, or None when neither is
    set and the built-in lists judge it."""
    home, elsewhere = loc.get("remote_home"), loc.get("remote_elsewhere")
    if home is None and elsewhere is None:
        return None
    for key, said in (("remote_home", "so it's a remote role open to you"),
                      ("remote_elsewhere", "and nothing under remote_home, so it's open only somewhere else")):
        for pattern in loc.get(key) or []:
            try:
                if re.search(pattern, location, re.I):
                    return f"It matches the pattern {pattern!r} under {key}, {said}."
            except re.error:
                continue
    return "It matches nothing under remote_home or remote_elsewhere, so it's taken as a remote role open to you."


def _where_remote_notes(where: dict[str, Any]) -> list[str]:
    """What's off when one remote list is set without the other. Either replaces the built-in lists, so the one left
    empty matches nothing rather than falling back to them."""
    home, elsewhere = where["remote_home"], where["remote_elsewhere"]
    if not where["accept_remote"] or (home is None and elsewhere is None) or bool(home) == bool(elsewhere):
        return []
    if home:
        return ["remote_home is set and remote_elsewhere isn't. Either list replaces the built-in reading of a remote "
                "role's place, so with nothing under remote_elsewhere, no remote role is dropped for where it's open. "
                "Add the places that aren't open to you there."]
    return ["remote_elsewhere is set and remote_home isn't. Either list replaces the built-in reading of a remote "
            "role's place, so a remote role naming one of these is dropped even when it also names a place open to "
            "you. Add the places that are open to you under remote_home."]


def _where_promoted_out(cfg: dict[str, Any]) -> list[str]:
    """The cities under [promote] that an onsite posting is dropped from: the ones outside your area written with no state,
    which could be any city of that name (score.kept_for_city)."""
    cities = (cfg.get("promote") or {}).get("cities") or []
    names = [str(city.get("name") or "").strip() for city in cities
             if isinstance(city, dict) and not score._city_said(city)]
    return [name for name in dict.fromkeys(names) if name and score.place_kind(name, "", cfg) == "out"]


def _where_promoted_note(names: list[str]) -> str:
    if len(names) == 1:
        return (f"{names[0]} is promoted under Settings › Cities and industries with no state, so it could be any city of "
                "that name, and its onsite postings are dropped. Write it with its state there, as “Madison, WI”.")
    return (f"{_and(names)} are promoted under Settings › Cities and industries with no state, so each could be any city of "
            "that name, and their onsite postings are dropped. Write each with its state there, as “Madison, WI”.")


def _by_best_listing(conn, cfg: dict[str, Any], rows: list[Any]) -> list[Any]:
    """Each prospect where its best listing has it by these settings, as a rescore judges it, or as it is with settings
    that nothing can be scored by."""
    try:
        return list(map(discover._at_best(conn, cfg), rows))
    except (KeyError, TypeError, ValueError, re.error):
        return rows


def _place_prospects(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any] | None:
    """How the prospects found on the boards count now and would count with the draft, each by its best listing, from the
    database read-only, or None when there isn't one to read."""
    if not store.DB_PATH.is_file():
        return None
    try:
        with closing(sqlite3.connect(f"{store.DB_PATH.as_uri()}?mode=ro", uri=True)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM jobs WHERE status = 'new' AND source_key NOT IN ('seed', 'manual')").fetchall()
            listed = list(zip(_by_best_listing(conn, before, rows), _by_best_listing(conn, after, rows), strict=True))
    except sqlite3.Error:
        return None
    kinds = ("local", "remote", "unknown", score.ELSEWHERE, "out")
    now = dict.fromkeys(kinds, 0)
    then = dict.fromkeys(kinds, 0)
    moves = []
    for old, new in listed:
        was, will = (score.place_kind(job["location"] or "", job["workplace"] or "", cfg, job["company"] or "", job["title"] or "",
                                      job["description"] or "", job["url"] or "") for job, cfg in ((old, before), (new, after)))
        now[was] += 1
        then[will] += 1
        if was != will:
            moves.append({"company": new["company"], "title": new["title"], "location": new["location"] or "", "now": was, "after": will})
    moves.sort(key=lambda move: (move["after"] != "out", move["company"] or "", move["title"] or ""))
    return {"total": len(rows), "now": now, "after": then, "moved": len(moves), "moves": moves[:MOVES_SHOWN]}


def _market_notes(chosen: dict[str, str]) -> list[str]:
    """What the Industries tab would say is wrong with [market], judged against the BLS's list of areas when Pyrite
    has a recent copy of it. Nothing is downloaded for a draft."""
    if (chosen["country"] or "United States").strip().lower() not in market.US_NAMES:
        return ["The official employment numbers cover the United States only, so the Industries tab shows what Pyrite "
                "has seen and the researched outlook instead."] if chosen["state"] or chosen["metro"] else []
    if not (chosen["state"] or chosen["metro"]) or not market._fresh(market.cache_dir() / "area_titles.csv", market.TITLES_DAYS):
        return []
    try:
        titles = market.area_titles()
    except market.Unavailable:
        return []
    notes = []
    for key, finder in (("metro", market.find_metro), ("state", market.find_state)):
        if chosen[key]:
            try:
                finder(titles, chosen[key])
            except ValueError as err:
                notes.append(str(err))
    return notes


@drafter("where")
def _where(texts: dict[str, Any], cfg: dict[str, Any], edits: dict[str, Any]) -> Draft:
    out = dict(texts)
    config = texts["config"]
    shown = _where_view(cfg)
    loc = cfg.get("location") or {}
    notes: list[str] = []
    count = 0

    if "places" in edits:
        places: list[str] = []
        for raw in _list(edits["places"], "Places"):
            place = _one_line(raw, "A place")
            if not place:
                continue
            if len(place) > MAX_PLACE:
                raise ValueError(f"A place can be at most {MAX_PLACE} characters.")
            if score.plain_pattern(place, place=True) == r"(?!)":
                raise ValueError(f"“{place}” has no words in it to match a posting's location.")
            if place.casefold() not in {p.casefold() for p in places}:
                places.append(place)
        before = shown["places"]
        if set(places) != set(before):
            if isinstance(loc.get("places"), str):  # One place written without the brackets becomes a list.
                config = tomledit.set_value(config, "location", "places", places)
            else:
                config = tomledit.edit_list(config, "location", "places", remove=[p for p in before if p not in places],
                                            add=[p for p in places if p not in before])
            count += len(set(places) ^ set(before))

    for key in ("local", "local_exact", *WHERE_REMOTE_LISTS):
        if key not in edits:
            continue
        before = shown[key] or []
        wanted = [_pattern(raw) if raw not in before else raw for raw in _list(edits[key], f"The patterns under {key}", str)]
        wanted = list(dict.fromkeys(wanted))
        if set(wanted) != set(before):
            if not wanted and key in WHERE_REMOTE_LISTS:
                # An empty list would still replace the built-in one, so taking off the last pattern takes the key.
                config = tomledit.delete_value(config, "location", key)
            else:
                config = tomledit.edit_list(config, "location", key, remove=[p for p in before if p not in wanted],
                                            add=[p for p in wanted if p not in before], literal=True)
            count += len(set(wanted) ^ set(before))

    for key in ("accept_remote", "accept_relocation", "nearby_any_level", "nearby_any_title"):
        if key not in edits:
            continue
        value = edits[key]
        if not isinstance(value, bool):
            raise ValueError(f"{key} is on or off.")
        if value != shown[key]:
            config = tomledit.set_value(config, "location", key, value)
            count += 1

    distance_changed = False
    if "home" in edits:
        home = _one_line(edits["home"], "Home")
        if len(home) > MAX_PLACE:
            raise ValueError(f"Home can be at most {MAX_PLACE} characters.")
        if home != shown["home"]:
            config = tomledit.set_value(config, "location", "home", home) if home else tomledit.delete_value(config, "location", "home")
            count += 1
            distance_changed = True
    if "radius_miles" in edits:
        reach = edits["radius_miles"]
        if reach in (None, ""):
            reach = None
        elif isinstance(reach, bool) or not isinstance(reach, int | float) or not 1 <= reach <= nearby.MAX_RADIUS:
            raise ValueError(f"Miles from home must be a number from 1 to {nearby.MAX_RADIUS}.")
        elif float(reach).is_integer():
            reach = _whole(reach)
        if reach != shown["radius_miles"]:
            config = (tomledit.set_value(config, "location", "radius_miles", reach) if reach is not None
                      else tomledit.delete_value(config, "location", "radius_miles"))
            count += 1
            distance_changed = True

    if "area_miles" in edits:
        wide = edits["area_miles"]
        if isinstance(wide, bool) or not isinstance(wide, int | float) or not 0 <= wide <= nearby.MAX_AREA:
            raise ValueError(f"Miles around a city must be a number from 0 to {nearby.MAX_AREA}.")
        if wide != shown["area_miles"]:
            config = tomledit.set_value(config, "location", "area_miles", _whole(wide))
            count += 1

    chosen = dict(shown["market"])
    if "market" in edits:
        wanted_market = edits["market"]
        if not isinstance(wanted_market, dict):
            raise ValueError("The area for the Industries tab should be a state, a metro area and a country.")
        for key in MARKET_KEYS:
            if key not in wanted_market:
                continue
            value = _one_line(wanted_market[key], f"The {key}")
            if len(value) > MAX_PLACE:
                raise ValueError(f"The {key} can be at most {MAX_PLACE} characters.")
            if value == shown["market"][key]:
                continue
            config = tomledit.set_value(config, "market", key, value) if value else tomledit.delete_value(config, "market", key)
            chosen[key] = value
            count += 1
    out["config"] = config

    new_cfg = _config(config)
    new_cfg["location"] = new_cfg.get("location") or {}
    old_cfg = {**cfg, "location": loc}
    # The Census list that distances are measured with, downloaded the first time you set both home and a radius, or name a
    # city with its state. One that just failed for a city is left to the next check, rather than waited on again with every
    # change to the draft.
    unmeasured = None
    named = nearby.waiting(new_cfg) and not nearby.waiting(old_cfg)
    if named and not distance_changed and nearby.failed("place"):
        unmeasured = "The Census Bureau's list of places couldn't be downloaded."
    elif named or distance_changed:
        unmeasured = nearby.ensure_for(new_cfg)
    if unmeasured:
        notes.append(f"{unmeasured} Places are judged by name alone until it's downloaded, which the next check of the "
                     "boards tries again.")
    after = _where_view(new_cfg)
    if after["home"] and after["nearby"] and not after["nearby"]["found"] and after["nearby"]["have_list"]:
        raise ValueError(f"Pyrite can't find “{after['home']}” on the Census Bureau's list of places. Write it as a town "
                         "and its state, as “Madison, WI”, or as a ZIP code.")
    if after["home"] and after["radius_miles"] is None:
        notes.append("Home is set with no miles, so nothing counts as local for being near it. Set how many miles count.")
    if after["radius_miles"] is not None and not after["home"]:
        notes.append("Miles from home are set with no home to measure from, so they count for nothing yet.")
    if not after["places"] and not after["local"] and not after["local_exact"] and not after["accept_remote"] \
            and not after["accept_relocation"] and not (after["home"] and after["radius_miles"]):
        notes.append("With no places, no remote roles and no relocation, every posting that names a place is dropped.")
    filters_changed = any(after[key] != shown[key] for key in ("places", "local", "local_exact", "accept_remote",
                                                               "accept_relocation", "home", "radius_miles", "area_miles", "nearby_any_level",
                                                               "nearby_any_title",
                                                               *WHERE_REMOTE_LISTS))
    prospects = _place_prospects(old_cfg, new_cfg)
    if filters_changed and prospects and prospects["moved"]:
        notes.append("Prospects already found keep their place and score until they're scored again: by Rescore now "
                     "under Your prospects once you've saved, or else by the next board check. Either "
                     "leaves out the ones that no longer pass, unless you've acted on them, as `pyrite rescore` does. "
                     "The next check of the boards also reads again the postings left out before that these settings "
                     "let in.")
    notes += _where_remote_notes(after)
    if "places" in edits:
        notes += score.code_notes(after["places"])
    # Named when the edit changes which onsite places count, so a change to remote roles or the area doesn't repeat it.
    onsite_changed = any(after[key] != shown[key] for key in ("places", "local", "local_exact", "accept_relocation", "home",
                                                              "radius_miles", "area_miles"))
    promoted_out = _where_promoted_out(new_cfg) if onsite_changed else []
    if promoted_out:
        notes.append(_where_promoted_note(promoted_out))
    if chosen != shown["market"]:
        notes += _market_notes(chosen)

    test = _one_line(edits.get("test"), "The location to test")
    tested = None
    if test:
        was, will = _judged(test, old_cfg), _judged(test, new_cfg)
        tested = {"location": test, "now": was["kind"], "after": will["kind"], **{key: will[key] for key in ("said", "setting", "tab", "why")},
                  "was": {key: was[key] for key in ("said", "setting")},
                  # Beside why and not in it, so adding a first city doesn't have the answer read out again.
                  "unmeasured": will["kind"] == "out" and bool(nearby.towns_and_states(test))
                  and nearby.waiting(new_cfg) and not nearby.unmeasured(new_cfg["location"])}
    return Draft(out, count, notes, {"test": tested, "prospects": prospects, "where": after, "promoted_out": promoted_out,
                                     "left_out": discover.left_out_preview("location", new_cfg, old_cfg)})


@view_part("where")
def _where_part(texts: dict[str, str], cfg: dict[str, Any]) -> dict[str, Any]:
    town = _contact_place(texts["facts"], cfg)
    # Whether setup still has to ask where you'll work, and whether miles can be measured from that town: only a US town
    # and its state can be (#680).
    return {"where": {**_where_view(cfg), "contact_place": town, "ask": workspace.setting_up() and not workspace.where_said(cfg),
                      "measurable": bool(town and nearby.towns_and_states(town))}}
