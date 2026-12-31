"""Where each job is, for the map on Prospects, and what of the map is your own: home, the miles round it and the cities
you named, each with how far it reaches.

Points come from the Census Bureau's list of places that nearby.py keeps, so nothing is looked up and nothing says where
you're looking. A job in your area is drawn at the place that makes it so, by the rule its miles are measured by
(score.miles). One you'd move for is drawn at every town it lists. A remote job is drawn nowhere, even where its posting
names a town, and nor is one whose place isn't a town on the list.
"""
import json
import re
from functools import lru_cache
from typing import Any

from . import nearby, score
from .util import FileStamp

# As many of a posting's towns as are drawn, and of the towns named round home. Enough for either to be read.
MOST = 60
_ANY_OF = re.compile(r"^\s*any of:\s*", re.IGNORECASE)  # Before a list of places from a board, and part of none.
# How far round home towns are named, in miles: past what any setting reaches (nearby.MAX_RADIUS) nothing is drawn close.
NAMED_WITHIN = nearby.MAX_RADIUS


def _loc(cfg: dict[str, Any]) -> dict[str, Any]:
    loc = cfg.get("location")
    return loc if isinstance(loc, dict) else {}


def _rounded(point: tuple[float, float]) -> list[float]:
    """A point to a hundredth of a degree, under a mile: a town is drawn as a dot, and the page has one for every job."""
    return [round(point[0], 2), round(point[1], 2)]


def drawn(location: str | None, kind: str | None, cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """The towns a job is drawn at, as {"name", "at"}, nearest home first: for one in your area, only those that make it so."""
    if kind not in ("local", score.ELSEWHERE) or not location:
        return []
    return [{"name": name, "at": list(at)} for name, at in _drawn(
        location[:nearby.MAX_READ], kind, json.dumps(_loc(cfg), sort_keys=True, default=str), nearby._stamp("place"), nearby._stamp("zcta"))]


@lru_cache(maxsize=20000)
def _drawn(location: str, kind: str, loc: str, _places: FileStamp, _zips: FileStamp) -> tuple[tuple[str, tuple[float, ...]], ...]:
    loc_cfg = json.loads(loc)
    listed = nearby._LISTED.split(score._as_listed(_ANY_OF.sub("", location)))
    if kind == "local" and len(listed) > 1:
        listed = [place for place in listed if score._near_alone(place, loc, _places, _zips)] or listed
    towns = [town for place in listed for town in nearby.towns_beside(place)]
    if kind == "local" and len(towns) > 1:  # Places written as one, as "Janesville, WI / Rockford, IL" is, are told apart by town.
        towns = [(town, state) for town, state in towns if score._near_alone(f"{town}, {state}", loc, _places, _zips)] or towns
    home = nearby.home(loc_cfg)
    found: dict[str, tuple[float, tuple[float, float]]] = {}
    for town, state in towns:
        for point in nearby.points(town, state):
            name = nearby.town_shown(state, point) or f"{town}, {state}"
            far = nearby.miles(home["point"], point) if home else 0.0
            if name not in found or far < found[name][0]:
                found[name] = (far, point)
    # In the order listed where nothing is measured, since the sort keeps that for equals.
    nearest = sorted(found.items(), key=lambda one: one[1][0])[:MOST]
    return tuple((name, tuple(_rounded(point))) for name, (_, point) in nearest)


def nearest_first(places: tuple[dict[str, Any], ...], cfg: dict[str, Any]) -> tuple[dict[str, Any], ...]:
    """The places a posting lists (nearby.places_named), nearest home first, then those with nothing to measure as listed,
    so the few a row has room for are the ones that matter."""
    home = nearby.home(_loc(cfg)) if len(places) > 1 else None
    if not home:
        return places

    def far(place: dict[str, Any]) -> float:
        points = [point for town in place.get("town", ()) for point in nearby.points(town, place["state"])]
        return min((nearby.miles(home["point"], point) for point in points), default=float("inf"))
    return tuple(sorted(places, key=far))


def about(cfg: dict[str, Any]) -> dict[str, Any]:
    """What the map draws besides the jobs: `home`, the `radius` round it in miles, the `cities` you named with how far
    each reaches, and the larger `towns` round home, to tell one part of it from another. `measured` is whether the
    Census list is here to draw any of it from."""
    loc_cfg = _loc(cfg)
    home, reach = nearby.home(loc_cfg), nearby.area_miles(loc_cfg)
    stamp = nearby._stamp("place")
    cities = [{"name": name, "at": _rounded(middle), "reach": round(reach + edge, 1)} for name in score._plain(loc_cfg.get("places"))
              for middle, edge in nearby._middle(name, stamp)[:1]] if reach else []
    return {"measured": nearby.have("place"), "home": {"name": home["label"], "at": _rounded(home["point"])} if home else None,
            "radius": nearby.radius(loc_cfg) if home else None, "cities": cities,
            "towns": [{"name": name, "at": _rounded(point)} for name, point in _towns_round(tuple(home["point"]), stamp)] if home else []}


@lru_cache(maxsize=4)
def _towns_round(home: tuple[float, float], stamp: FileStamp) -> tuple[tuple[str, tuple[float, float]], ...]:
    """The towns round home with the most land, largest first, which is as near as the Census list comes to the best known."""
    edges = nearby._edges(stamp)
    near = [(-edges.get((lat, lon), 0.0), name, (lat, lon)) for _state, name, lat, lon in nearby._towns(stamp)
            if abs(lat - home[0]) * 69 <= NAMED_WITHIN and nearby.miles(home, (lat, lon)) <= NAMED_WITHIN]
    return tuple((name, point) for _, name, point in sorted(near)[:MOST * 2])
