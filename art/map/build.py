"""Trim the outlines of the states that the map on Prospects is drawn from.

    npm pack us-atlas@3.0.1
    tar xzf us-atlas-3.0.1.tgz package/states-10m.json
    python art/map/build.py package/states-10m.json

Writes tools/pyrite/static/us-states.json: the Census Bureau's cartographic boundaries, as us-atlas redistributes them, with
the fifty states and Washington, DC, and without the territories, the names and the outline of the whole country. Each
border is there once, as steps from the point before it in whole units of `scale`, which views/map.js adds up.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / "tools" / "pyrite" / "static" / "us-states.json"
ABOUT = ("State outlines from the U.S. Census Bureau's cartographic boundary files, 2017, in the public domain, as redistributed by "
         "us-atlas 3.0.1 (https://github.com/topojson/us-atlas), Copyright 2013-2019 Michael Bostock, under the ISC License: "
         "see THIRD_PARTY_NOTICES.md. Trimmed by art/map/build.py.")
TERRITORIES = {"60", "66", "69", "72", "78"}


def trimmed(atlas: dict) -> dict:
    """The states' polygons with only the borders they use, numbered afresh. A border run backwards is ~ its number, as
    TopoJSON has it."""
    numbers: dict[int, int] = {}

    def renumbered(ring: list[int]) -> list[int]:
        return [~numbers.setdefault(~at, len(numbers)) if at < 0 else numbers.setdefault(at, len(numbers)) for at in ring]

    states = {}
    for state in sorted(atlas["objects"]["states"]["geometries"], key=lambda one: one["id"]):
        if state["id"] not in TERRITORIES:
            polygons = [state["arcs"]] if state["type"] == "Polygon" else state["arcs"]
            states[state["id"]] = [[renumbered(ring) for ring in polygon] for polygon in polygons]
    return {"about": ABOUT, "scale": atlas["transform"]["scale"], "translate": atlas["transform"]["translate"],
            "arcs": [atlas["arcs"][at] for at in numbers], "states": states}


if __name__ == "__main__":
    found = trimmed(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    TARGET.write_bytes((json.dumps(found, separators=(",", ":")) + "\n").encode())
    print(f"Wrote {len(found['states'])} states, {TARGET.stat().st_size:,} bytes, to {TARGET.relative_to(ROOT).as_posix()}.")
