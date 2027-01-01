"""Stretch the country so that each place has room for its jobs, for Sized by jobs on Prospects' map.

It needs numpy, scipy, shapely, pillow, pyshp and openpyxl, which Pyrite itself doesn't, and a folder holding these, unzipped:

    https://www2.census.gov/programs-surveys/cbp/datasets/2023/cbp23co.zip, cbp23st.zip and cbp23us.zip
    https://www2.census.gov/geo/tiger/GENZ2023/shp/cb_2023_us_county_5m.zip
    https://www2.census.gov/programs-surveys/metro-micro/geographies/reference-files/2023/delineation-files/list1_2023.xlsx

    python art/map/stretch.py <that folder>

Writes tools/pyrite/static/jobs/: ground.json, the counties of the lower 48 where they really are, and a file for each
industry with the same borders stretched and the jobs in each county. All of it is the Census Bureau's and in the public
domain: County Business Patterns 2023, the cartographic boundaries of 2023 and the metropolitan areas of July 2023.

The stretching is the flow-based way of Gastner, Seguy and More (2018, doi:10.1073/pnas.1712674115): density flows from where
it's high to where it's low until it's level, and carries the borders along, so neighbours stay neighbours. Each county
with enough of an industry's jobs is sized by its own, so the desert in a city's outer county doesn't swell with its
downtown. Land alone keeps FLOOR of the picture, or the borders would close up where there are no jobs.

Every file is written from one run, since the points a border keeps are the ones it needs in any of them.
"""
import collections
import csv
import json
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import openpyxl
import shapefile
import shapely
from PIL import Image, ImageDraw
from scipy.fft import dctn, idctn
from scipy.ndimage import gaussian_filter, map_coordinates
from shapely.geometry import shape

TARGET = Path(__file__).resolve().parents[2] / "tools" / "pyrite" / "static" / "jobs"
YEAR = 2023
FLOOR = .08  # The share of the picture land has whatever its jobs.
AREA_LEAST = .002  # A city area is one of its own with this share of the jobs, and the rest of its state otherwise.
COUNTY_LEAST = .004  # And a county in one is sized by its own jobs with this share.
UNIT = 1  # Kilometres to a step in the files.
KEEP = 2.0  # A border may stray this many kilometres from the one it was made from.
# Each industry's rows in County Business Patterns, which gives 2023 in the 2017 codes of NAICS, and what they're of. views/sizedmap.js names them.
INDUSTRIES = {
    "all": (("------",), "employers of every kind but farms, railroads, households and most of government"),
    "software": (("5112//", "5415//", "5182//", "51913/"),
                 "software publishers, computer systems design, data processing and hosting, and websites and search"),
    "electronics": (("334///",), "makers of computers, chips, instruments and other electronics"),
    "manufacturing": (("31----",), "makers of anything, electronics among them"),
    "finance": (("52----",), "banks, insurers, brokers and funds"),
    "health": (("62----",), "hospitals, doctors, care homes, child care and social services"),
}
STATES = {
    "01": "AL", "02": "AK", "04": "AZ", "05": "AR", "06": "CA", "08": "CO", "09": "CT", "10": "DE", "11": "DC", "12": "FL",
    "13": "GA", "15": "HI", "16": "ID", "17": "IL", "18": "IN", "19": "IA", "20": "KS", "21": "KY", "22": "LA", "23": "ME",
    "24": "MD", "25": "MA", "26": "MI", "27": "MN", "28": "MS", "29": "MO", "30": "MT", "31": "NE", "32": "NV", "33": "NH",
    "34": "NJ", "35": "NM", "36": "NY", "37": "NC", "38": "ND", "39": "OH", "40": "OK", "41": "OR", "42": "PA", "44": "RI",
    "45": "SC", "46": "SD", "47": "TN", "48": "TX", "49": "UT", "50": "VT", "51": "VA", "53": "WA", "54": "WV", "55": "WI",
    "56": "WY",
}
FAR = ("02", "15")  # Alaska and Hawaii, which the page draws to one side.
# What a city area is called, where its first city isn't what people call it. By the Bureau's number for it.
CALLED = {"488": "San Francisco Bay Area", "548": "Washington and Baltimore", "450": "Raleigh and Durham", "147": "Boise", "545": "Virginia Beach and Norfolk"}


def albers(points: np.ndarray) -> np.ndarray:
    """Kilometres across and down on the projection views/map.js draws the lower 48 with (LOWER)."""
    lat0, lon0, lat1, lat2 = np.radians([38.7, -96.6, 29.5, 45.5])
    n = (np.sin(lat1) + np.sin(lat2)) / 2
    c = np.cos(lat1) ** 2 + 2 * n * np.sin(lat1)
    lon, lat = np.radians(points[:, 0]), np.radians(points[:, 1])
    rho, rho0 = np.sqrt(c - 2 * n * np.sin(lat)) / n, np.sqrt(c - 2 * n * np.sin(lat0)) / n
    return 6371 * np.c_[rho * np.sin(n * (lon - lon0)), rho * np.cos(n * (lon - lon0)) - rho0]


# ---- The figures ----

def counted(folder: Path) -> tuple[dict[str, dict[str, int]], dict[str, dict[str, int]], dict[str, int]]:
    """Each industry's jobs by county, by state and in the country. A county row ending in 999 is jobs whose county isn't known."""
    of = {code: name for name, (codes, _) in INDUSTRIES.items() for code in codes}
    counties: dict[str, dict[str, int]] = {name: collections.Counter() for name in INDUSTRIES}
    states: dict[str, dict[str, int]] = {name: collections.Counter() for name in INDUSTRIES}
    country: dict[str, int] = collections.Counter()
    for file, whole in (("cbp23co.txt", None), ("cbp23st.txt", "-"), ("cbp23us.txt", "-")):
        with open(folder / file, encoding="latin-1", newline="") as rows:
            for row in csv.DictReader(rows):
                name = of.get(row["naics"])
                if name is None or (whole and row["lfo"] != whole):
                    continue
                if file == "cbp23co.txt":
                    if row["fipscty"] != "999":
                        counties[name][row["fipstate"] + row["fipscty"]] += int(row["emp"])
                elif file == "cbp23st.txt":
                    states[name][row["fipstate"]] += int(row["emp"])
                else:
                    country[name] += int(row["emp"])
    return counties, states, country


def city_areas(folder: Path) -> tuple[dict[str, str], dict[str, str]]:
    """Each county's city area: the combined statistical area, or the metropolitan or micropolitan one where it's in none."""
    area, name = {}, {}
    for row in list(openpyxl.load_workbook(folder / "list1_2023.xlsx").active.iter_rows(values_only=True))[3:]:
        if row[0] and row[9]:
            code = row[2] or row[0]
            area[row[9] + row[10]] = code
            name[code] = CALLED.get(code) or re.split(r"--|-|/|,", row[6] or row[3])[0].strip()
    return area, name


# ---- The borders ----

def ring_area(points: np.ndarray) -> float:
    x, y = points[:, 0], points[:, 1]
    return .5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def borders(folder: Path, step: float = 14) -> tuple[list[str], list[str], np.ndarray, list[list[list[int]]]]:
    """The lower 48's counties as rings of numbered points that neighbours share, one at least each `step` km, since
    only the points are carried and a long straight border has to be able to bend."""
    held = {}
    for one in shapefile.Reader(str(next(folder.glob("**/cb_2023_us_county_5m.shp")))).iterShapeRecords():
        state = one.record["STATEFP"]
        if state in STATES and state not in FAR:
            held[one.record["GEOID"]] = (one.record["NAMELSAD"], shapely.transform(shape(one.shape.__geo_interface__), albers))
    codes = sorted(held)
    numbers: dict[tuple[float, float], int] = {}
    counties = []
    for whole in shapely.coverage_simplify([held[code][1] for code in codes], 1.3):
        rings = []
        for piece in getattr(whole, "geoms", [whole]):
            for line, sign in [(piece.exterior, 1), *((hole, -1) for hole in piece.interiors)]:
                points = np.round(np.array(line.coords), 2)
                ring = []
                for a, b in zip(points[:-1], points[1:], strict=True):
                    low, high = (a, b) if tuple(a) < tuple(b) else (b, a)  # The same points whichever side it's met from.
                    more = int(np.hypot(*(b - a)) // step)
                    between = [low + (high - low) * n / (more + 1) for n in range(1, more + 1)]
                    for point in [a, *(between if low is a else between[::-1])]:
                        ring.append(numbers.setdefault((round(float(point[0]), 2), round(float(point[1]), 2)), len(numbers)))
                rings.append(ring if (ring_area(np.array([points[0], *points[1:]])[:-1]) > 0) == (sign > 0) else ring[::-1])
        counties.append(rings)
    return codes, [held[code][0] for code in codes], np.array(list(numbers), float), counties


def areas(points: np.ndarray, counties: list[list[list[int]]]) -> np.ndarray:
    return np.array([sum(ring_area(points[ring]) for ring in rings) for rings in counties])


# ---- The stretching ----

ACROSS, DOWN = 1152, 768


def stretched(points: np.ndarray, counties: list[list[list[int]]], group: np.ndarray, jobs: np.ndarray) -> np.ndarray:
    """The points, moved so that each group of counties has room by its jobs, over FLOOR by its land."""
    count = len(jobs)
    land = np.bincount(group, areas(points, counties), count)
    want = land.sum() * ((1 - FLOOR) * jobs / jobs.sum() + FLOOR * land / land.sum())
    cell = np.ptp(points[:, 0]) * 1.5 / ACROSS
    corner = (points.min(0) + points.max(0)) / 2 - np.array([ACROSS, DOWN]) * cell / 2
    want, at = want / cell ** 2, (points - corner) / cell
    wave = -((np.pi * np.arange(ACROSS) / ACROSS)[None] ** 2 + (np.pi * np.arange(DOWN) / DOWN)[:, None] ** 2)
    wave[0, 0] = 1
    large = jobs >= .0005 * jobs.sum()
    best, kept = np.inf, at
    for turn in range(40):
        each = areas(at, counties)
        have = np.bincount(group, each, count)
        off = float(np.abs(have / want - 1)[large].max())
        if off < best:
            best, kept = off, at
        if off < .012:
            break
        # How dense it still is, cell by cell, smoothed less each turn.
        picture = Image.new("I", (ACROSS, DOWN), 0)
        draw = ImageDraw.Draw(picture)
        for county in np.argsort(-each):
            for ring in counties[county]:
                if ring_area(at[ring]) > 0:
                    draw.polygon([tuple(point) for point in at[ring]], fill=int(group[county] + 1))
        cells = np.asarray(picture)
        seen = np.bincount(cells.ravel(), minlength=count + 1)[1:]
        dense = np.r_[1., np.where(seen > 0, want / np.maximum(np.maximum(have, seen * .5), .3), 0)][cells]
        for missed in np.where(seen == 0)[0]:
            x, y = at[counties[int(np.argmax(group == missed))][0]].mean(0).astype(int)
            dense[y % DOWN, x % ACROSS] += want[missed]
        dense = gaussian_filter(dense, max(.6, 16 * .85 ** turn), mode="nearest")
        dense = np.maximum(dense, .02 * dense.mean())
        level = dense.mean()
        down, across = np.gradient(idctn(dctn(dense - level, type=2) / wave, type=2))

        def speed(where: np.ndarray, time: float, dense=dense, level=level, down=down, across=across) -> np.ndarray:
            x, y, thick = (map_coordinates(one, [where[:, 1] - .5, where[:, 0] - .5], order=1, mode="nearest") for one in (across, down, dense))
            return np.c_[x, y] / ((1 - time) * thick + time * level)[:, None]
        time, step = 0., .02
        while time < 1:
            step = min(step, 1 - time)
            first = speed(at, time)
            second = speed(at + first * step / 2, time + step / 2)
            strays = float(np.abs(second - first).max()) * step
            if strays > .15 and step > 1e-4:
                step *= max(.3, .8 * (.15 / strays) ** .5)
                continue
            at = at + second * step
            time += step
            step *= min(2., .9 * (.15 / max(strays, 1e-6)) ** .5)
    return kept * cell + corner


def stretch(task: tuple) -> np.ndarray:
    """One industry's, on a scale where the country has its own area."""
    points, counties, codes, area, jobs = task
    total = sum(jobs.get(code, 0) for code in codes)
    held = collections.Counter()
    for code in codes:
        held[area.get(code)] += jobs.get(code, 0)

    def grouped(code: str) -> str:
        if not area.get(code) or held[area[code]] < AREA_LEAST * total:
            return f"rest {code[:2]}"
        if not jobs.get(code):
            return f"none {code[:2]}"
        return code if jobs[code] >= COUNTY_LEAST * total else f"less {area[code]}"

    groups = [grouped(code) for code in codes]
    named = sorted(set(groups))
    group = np.array([named.index(one) for one in groups])
    return stretched(points, counties, group, np.bincount(group, [jobs.get(code, 0) for code in codes], len(named)).astype(float))


# ---- Writing it ----

def shared(counties: list[list[list[int]]], count: int) -> tuple[list[list[int]], list[list[list[int]]]]:
    """The rings as runs of points that each border is in once, and each ring as the runs it goes along, ~n backwards."""
    beside = [set() for _ in range(count)]
    for rings in counties:
        for ring in rings:
            for before, here, after in zip([ring[-1], *ring], ring, [*ring[1:], ring[0]], strict=False):
                beside[here].update((before, after))
    corner = [len(near) != 2 for near in beside]
    runs: list[list[int]] = []
    found: dict[tuple[int, ...], int] = {}
    out = []
    for rings in counties:
        mine = []
        for ring in rings:
            ends = [n for n, here in enumerate(ring) if corner[here]] or [0]  # An island has no corner, so it's one run.
            steps = []
            for start, stop in zip(ends, [*ends[1:], ends[0] + len(ring)], strict=True):
                run = [ring[n % len(ring)] for n in range(start, stop + 1)]
                # A ring that's one run starts wherever it was met, so the same one met again starts at its least point.
                if len(ends) == 1:
                    least = run.index(min(run))
                    run = [*run[least:-1], *run[:least], run[least]]
                key, back = tuple(run), tuple(run[::-1])
                if back in found:
                    steps.append(~found[back])
                else:
                    steps.append(found.setdefault(key, len(runs)))
                    if found[key] == len(runs):
                        runs.append(run)
            mine.append(steps)
        out.append(mine)
    return runs, out


def thinned(run: list[int], spaces: list[np.ndarray]) -> list[int]:
    """The points of a run that it needs to stay within KEEP of itself in every one of the pictures."""
    if len(run) < 3:
        return run
    lines = np.stack([space[run] for space in spaces])  # picture, point, x and y
    keep = {0, len(run) - 1}
    if run[0] == run[-1]:  # Closed, so it has no chord to measure from until it's split in three.
        keep.update((len(run) // 3, 2 * len(run) // 3))
    todo = list(zip(sorted(keep)[:-1], sorted(keep)[1:], strict=True))
    while todo:
        a, b = todo.pop()
        if b - a < 2:
            continue
        start, chord = lines[:, a, None], lines[:, b, None] - lines[:, a, None]
        along = np.clip(((lines[:, a + 1:b] - start) * chord).sum(2) / np.maximum((chord ** 2).sum(2), 1e-9), 0, 1)
        away = np.hypot(*np.moveaxis(lines[:, a + 1:b] - start - along[..., None] * chord, 2, 0)).max(0)
        if away.max() > KEEP:
            middle = a + 1 + int(away.argmax())
            keep.add(middle)
            todo += [(a, middle), (middle, b)]
    return [run[n] for n in sorted(keep)]


def steps(run: list[int], where: np.ndarray) -> list[int]:
    """A run as its first point and each step after it, one flat list, in UNITs."""
    points = np.round(where[run] / UNIT).astype(int)
    return np.r_[points[:1], np.diff(points, axis=0)].ravel().tolist()


def write(name: str, held: dict) -> None:
    (TARGET / f"{name}.json").write_bytes((json.dumps(held, separators=(",", ":"), ensure_ascii=False) + "\n").encode())
    print(f"Wrote {name}.json, {(TARGET / f'{name}.json').stat().st_size:,} bytes.")


def main(folder: Path) -> None:
    by_county, by_state, country = counted(folder)
    area, name = city_areas(folder)
    codes, names, points, counties = borders(folder)
    with ProcessPoolExecutor() as pool:
        places = dict(zip(INDUSTRIES, pool.map(stretch, [(points, counties, codes, area, by_county[one]) for one in INDUSTRIES]), strict=True))
    runs, rings = shared(counties, len(points))
    runs = [thinned(run, [points, *places.values()]) for run in runs]
    about = ("From the U.S. Census Bureau, in the public domain: County Business Patterns 2023, cartographic boundary files of 2023 and the metropolitan "
             "areas of July 2023. Made by art/map/stretch.py.")
    # Each city area by the state most of its jobs are in, for its name and its colour.
    most: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for code, jobs in by_county["all"].items():
        if code in area:
            most[area[code]][STATES[code[:2]]] += jobs
    used = sorted({area[code] for code in codes if code in area})
    TARGET.mkdir(exist_ok=True)
    write("ground", {"about": about, "year": YEAR, "unit": UNIT, "states": [STATES[code[:2]] for code in codes], "counties": names,
                     "areas": [[name[one], most[one].most_common(1)[0][0] if most[one] else ""] for one in used],
                     "area": [used.index(area[code]) if code in area else -1 for code in codes],
                     "rings": rings, "runs": [steps(run, points) for run in runs]})
    for one, (_, counts) in INDUSTRIES.items():
        write(one, {"counts": counts, "total": country[one], "least": AREA_LEAST, "land": FLOOR, "jobs": [by_county[one].get(code, 0) for code in codes],
                    "far": {STATES[code]: by_state[one].get(code, 0) for code in FAR},
                    "runs": [steps(run, places[one]) for run in runs]})


if __name__ == "__main__":
    main(Path(sys.argv[1]))
