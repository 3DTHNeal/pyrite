"use strict";
// Sized by jobs, an experiment on Prospects' map (Settings › Dashboard › Experiments): the country stretched so that each
// place has room for the jobs in an industry, with your prospects where they fall on it. The stretching was done ahead
// (art/map/stretch.py), so here it's only drawn. A file holds each county border once, as steps in whole units, and every
// file holds the same borders, so a point in a county on the real map has a place in the same county on a stretched one.
//
// Loads before app.js, and uses its helpers and map.js's once the page is up.

const MAP_SIZED = "sized";
const SIZED_BY = [["all", "All industries"], ["software", "Software"], ["electronics", "Electronics and chips"], ["manufacturing", "All manufacturing"],
  ["finance", "Finance and insurance"], ["health", "Health care"]];
const SIZED_SOURCE = "https://www.census.gov/programs-surveys/cbp.html";
const SIZED_COAST = 25;  // Kilometres off a drawn shore that a town may be and still be taken for one on it.
const SIZED_OFF = [-1e4, -1e4];  // Where a point that's on no part of it is put: off the picture, so it's counted as not on it.
const SIZED_LEAST = 16;  // Pixels across that Alaska and Hawaii are drawn at least.
const SIZED_NUMBERED = 0.03;  // The least share of the jobs a place has its figure written on it for.
const SIZED_REGIONS = { west: "AK AZ CA CO HI ID MT NM NV OR UT WA WY", midwest: "IA IL IN KS MI MN MO ND NE OH SD WI", northeast: "CT MA ME NH NJ NY PA RI VT" };
const sizedRegion = (abbr) => Object.keys(SIZED_REGIONS).find((region) => SIZED_REGIONS[region].includes(abbr)) || "south";

const sizedFiles = new Map();  // The borders as they are ("ground") and each industry's, once they've come.
const sizedAsked = new Set();  // The ones asked for and not here yet.
const sizedFailed = new Set();  // And the ones that didn't come.
let sizedLay = null;  // Where a point is put on the last one drawn.
let sizedDrawn = { key: "" };  // The land as last drawn, which a change of filter or a pick leaves as it is.

let sizedPressed = "";  // What the place last pressed says of itself.
let sizedTold = false;  // Whether what's counted is open.
let sizedOpened = false;  // Whether the table of figures is open, kept while another industry's file comes.
let sizedBy = "";  // The industry picked, for a look from To do, whose own picks aren't kept (radarKeep).

const sizedOn = () => Boolean(state && state.sized_map) && mapView === MAP_SIZED;
function sizedIndustry() {
  const kept = sizedBy || radarKept().sizedBy;
  return SIZED_BY.some(([id]) => id === kept) ? kept : SIZED_BY[0][0];
}

// ---- The files ----

// Each run of border from its first point and the steps after it to points.
function sizedRead(held) {
  held.lines = held.runs.map((run) => {
    const points = [];
    let [x, y] = [0, 0];
    for (let n = 0; n < run.length; n += 2) points.push([x += run[n], y += run[n + 1]]);
    return points;
  });
  return held;
}

async function sizedFetch(name) {
  sizedAsked.add(name);
  try {
    const answer = await fetch(`/static/jobs/${name}.json`);
    if (!answer.ok) throw new Error(String(answer.status));
    sizedFiles.set(name, sizedRead(await answer.json()));
  } catch (err) {
    sizedFailed.add(name);
  }
  sizedAsked.delete(name);
  // One that comes after another was picked changes nothing on the page.
  if (sizedOn() && sizedNeeds().includes(name)) renderRadar();
}

const sizedNeeds = () => ["ground", sizedIndustry()];

// Whether both files are here. Each that isn't is asked for, and the page is drawn again once it comes.
function sizedReady() {
  const missing = sizedNeeds().filter((name) => !sizedFiles.has(name));
  missing.filter((name) => !sizedAsked.has(name) && !sizedFailed.has(name)).forEach(sizedFetch);
  return !missing.length;
}

// ---- Where things are ----

// A county's rings in one of the files, from the runs each goes along, ~n backwards.
const sizedRings = (held, county) => sizedFiles.get("ground").rings[county].map((ring) => ring.flatMap((at) => (at < 0 ? [...held.lines[~at]].reverse() : held.lines[at]).slice(0, -1)));
const sizedRingArea = (ring) => ring.reduce((twice, [x, y], n) => {
  const [x2, y2] = ring[(n + 1) % ring.length];
  return twice + x * y2 - x2 * y;
}, 0) / 2;
const sizedArea = (rings) => rings.reduce((sum, ring) => sum + sizedRingArea(ring), 0);
const sizedWithin = (rings, [x, y]) => rings.reduce((inside, ring) => ring.reduce((odd, [x1, y1], n) => {
  const [x2, y2] = ring[(n + 1) % ring.length];
  return (y1 > y) !== (y2 > y) && x < x1 + (y - y1) / (y2 - y1) * (x2 - x1) ? !odd : odd;
}, inside), false);

function sizedBoxes() {
  const ground = sizedFiles.get("ground");
  ground.boxes = ground.boxes || ground.rings.map((_, county) => {
    const points = sizedRings(ground, county).flat();
    return [0, 1].flatMap((axis) => [Math.min(...points.map((point) => point[axis])), Math.max(...points.map((point) => point[axis]))]);
  });
  return ground.boxes;
}

// The same place in a ring that's been bent: its mean value coordinates, which are how much of each corner it is.
function sizedBend(ring, bent, [x, y]) {
  const away = ring.map(([cx, cy]) => [cx - x, cy - y, Math.hypot(cx - x, cy - y)]);
  const half = away.map(([ax, ay, a], n) => {
    const [bx, by, b] = away[(n + 1) % away.length];
    return Math.tan(Math.atan2(ax * by - bx * ay, ax * bx + ay * by) / 2) * (a && b ? 1 : 0);
  });
  const weights = away.map(([, , far], n) => (half[(n + half.length - 1) % half.length] + half[n]) / Math.max(far, 1e-6));
  const all = weights.reduce((sum, weight) => sum + weight, 0);
  return [0, 1].map((axis) => weights.reduce((sum, weight, n) => sum + weight * bent[n][axis], 0) / all);
}

// The nearest point that's inside on the same line across, or on the ring's middle line where it's past its top or bottom.
function sizedInto(ring, [x, y]) {
  const downs = ring.map((point) => point[1]);
  const [top, bottom] = [Math.min(...downs), Math.max(...downs)];
  const line = y > top && y < bottom ? y : (top + bottom) / 2 + 1e-3;
  const cuts = ring.flatMap(([x1, y1], n) => {
    const [x2, y2] = ring[(n + 1) % ring.length];
    return (y1 > line) !== (y2 > line) ? [x1 + (line - y1) / (y2 - y1) * (x2 - x1)] : [];
  }).sort((a, b) => a - b);
  const spans = cuts.flatMap((cut, n) => (n % 2 ? [{ wide: cut - cuts[n - 1], middle: (cuts[n - 1] + cut) / 2 }] : []));
  const room = spans.filter((span) => span.wide > 1);  // A sliver's middle is as good as on its edge.
  const near = (room.length ? room : spans).sort((a, b) => Math.abs(a.middle - x) - Math.abs(b.middle - x))[0];
  return near ? [near.middle, line] : ring[0];
}

// Where a point of the real map, in the files' units, is on a stretched one. Null for one that's in no county or near one.
function sizedMove(held, point) {
  const ground = sizedFiles.get("ground");
  const reach = SIZED_COAST / ground.unit;
  const [x, y] = point;
  const close = sizedBoxes().flatMap(([left, right, top, bottom], county) => (x >= left - reach && x <= right + reach && y >= top - reach && y <= bottom + reach ? [county] : []));
  let nearest = { far: reach, at: null };
  for (const county of close) {
    const rings = sizedRings(ground, county);
    const bent = sizedRings(held, county);
    if (sizedWithin(rings, point)) {
      const on = rings.findIndex((ring) => sizedRingArea(ring) > 0 && sizedWithin([ring], point));
      const moved = sizedBend(rings[on], bent[on], point);
      return sizedWithin([bent[on]], moved) ? moved : sizedInto(bent[on], moved);
    }
    rings.forEach((ring, one) => ring.forEach(([x1, y1], n) => {
      const after = (n + 1) % ring.length;
      const [dx, dy] = [ring[after][0] - x1, ring[after][1] - y1];
      const along = Math.min(1, Math.max(0, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy || 1)));
      const far = Math.hypot(x - x1 - along * dx, y - y1 - along * dy);
      if (far < nearest.far) nearest = { far, at: [0, 1].map((axis) => bent[one][n][axis] + along * (bent[one][after][axis] - bent[one][n][axis])) };
    }));
  }
  return nearest.at;
}

// ---- The places ----

// What an industry's file says of each city area with enough of its jobs to be one, and of the rest of each state.
function sizedPlaces(held) {
  if (held.places) return held.places;
  const ground = sizedFiles.get("ground");
  const placed = held.jobs.reduce((sum, jobs) => sum + jobs, 0);
  const jobsIn = ground.areas.map(() => 0);
  ground.area.forEach((area, county) => { if (area >= 0) jobsIn[area] += held.jobs[county]; });
  const places = new Map();
  held.size = 0;
  held.of = ground.area.map((area, county) => {
    const own = area >= 0 && jobsIn[area] >= held.least * placed;
    const abbr = own ? ground.areas[area][1] : ground.states[county];
    const key = own ? area : abbr;
    if (!places.has(key)) {
      places.set(key, { key, own, abbr, name: own ? ground.areas[area][0] : `The rest of ${state.states[abbr] || abbr}`, jobs: 0, counties: [], sum: [0, 0, 0] });
    }
    const place = places.get(key);
    place.jobs += held.jobs[county];
    place.counties.push(county);
    for (const ring of sizedRings(held, county)) {
      const size = sizedRingArea(ring);
      held.size += size;
      if (size <= 0) continue;
      place.sum[0] += size;
      [0, 1].forEach((axis) => { place.sum[axis + 1] += size * ring.reduce((sum, point) => sum + point[axis], 0) / ring.length; });
    }
    return key;
  });
  // A state none of whose land is another place's is itself, not the rest of itself.
  const shared = new Set(ground.area.flatMap((_, county) => (typeof held.of[county] === "number" ? [ground.states[county]] : [])));
  places.forEach((place) => { if (!place.own && !shared.has(place.abbr)) place.name = state.states[place.abbr] || place.abbr; });
  // Two cities of a name say which state each is in.
  const own = [...places.values()].filter((place) => place.own);
  const named = own.map((place) => place.name);
  own.forEach((place) => { if (named.filter((name) => name === place.name).length > 1) place.name += `, ${place.abbr}`; });
  held.placed = placed;
  held.places = [...places.values()].sort((a, b) => b.jobs - a.jobs);
  return held.places;
}

const sizedShare = (jobs, held) => `${(100 * jobs / held.total).toFixed(1)}%`;

// Alaska and Hawaii side by side under the southwest, in the stretched map's own units. They're sized by their jobs alone,
// since they've no neighbors to stay joined to, and `least` is as narrow as either is drawn.
function sizedFar(held, box, least) {
  const ground = sizedFiles.get("ground");
  const unit = EARTH_KM / ground.unit;
  let left = box.left;
  const far = [["AK", "Alaska", ALASKA], ["HI", "Hawaii", HAWAII]].flatMap(([abbr, name, project]) => {
    const shape = (mapShapes || []).find((one) => one.state === abbr);
    if (!shape) return [];
    const rings = shape.rings.map((ring) => ring.map((point) => project(point).map((n) => n * unit)));
    const real = rings.reduce((sum, ring) => sum + Math.abs(sizedRingArea(ring)), 0);
    const whole = rings.flat().map((point) => point[0]);
    const grown = Math.max(least / (Math.max(...whole) - Math.min(...whole)), Math.sqrt(held.size * (1 - held.land) * (held.far[abbr] || 0) / held.placed / real));
    const [across, downs] = [0, 1].map((axis) => rings.flat().map((point) => point[axis] * grown));
    const [x, y, wide, high] = [Math.min(...across), Math.min(...downs), Math.max(...across) - Math.min(...across), Math.max(...downs) - Math.min(...downs)];
    const one = { abbr, name, jobs: held.far[abbr] || 0, project, unit, grown, rings, wide, high, dx: left - x, y };
    left += wide + 0.07 * (box.right - box.left);
    return [one];
  });
  const tall = Math.max(0, ...far.map((one) => one.high));
  // As low as the country goes, or lower where some of it is in the way.
  const over = held.lines.flat().reduce((low, [x, y]) => (x < left ? Math.max(low, y) : low), box.top);
  const top = Math.max(over + 0.03 * (box.bottom - box.top), box.bottom - tall);
  far.forEach((one) => { one.dy = top + tall - one.high - one.y; });
  return { far, bottom: Math.max(box.bottom, top + tall) };
}

// ---- Drawing it ----

// The land, drawn once for an industry and a size, and where a point of the real map goes on it.
function sizedGround(width, height) {
  const ground = sizedFiles.get("ground");
  const by = sizedIndustry();
  const held = sizedFiles.get(by);
  const key = `${by} ${width} ${height} ${Boolean(mapShapes)}`;
  if (sizedDrawn.key === key) return sizedDrawn;
  const places = sizedPlaces(held);
  const box = { left: Infinity, right: -Infinity, top: Infinity, bottom: -Infinity };
  held.lines.forEach((line) => line.forEach(([x, y]) => {
    box.left = Math.min(box.left, x);
    box.right = Math.max(box.right, x);
    box.top = Math.min(box.top, y);
    box.bottom = Math.max(box.bottom, y);
  }));
  const { far, bottom } = sizedFar(held, box, SIZED_LEAST * (box.right - box.left) / width);
  const room = 14;
  const under = 30;  // For Alaska's and Hawaii's names.
  const scale = Math.min((width - 2 * room) / (box.right - box.left), (height - room - under) / (bottom - box.top));
  const put = ([x, y]) => [width / 2 + (x - (box.left + box.right) / 2) * scale, (height + room - under) / 2 + (y - (box.top + bottom) / 2) * scale];
  const line = (points, end = "") => `M${points.map((point) => put(point).map((n) => n.toFixed(1)).join(",")).join("L")}${end}`;
  // The rest of a state has more than this, since some counties' jobs aren't published. Alaska's and Hawaii's are the whole state's.
  const shape = (cls, name, jobs, d) => {
    const says = cls === "sized-rest" ? `${name}: ${jobs.toLocaleString("en-US")} jobs in the counties with a figure` : `${name}: ${jobs.toLocaleString("en-US")} jobs, ${sizedShare(jobs, held)} of the country's`;
    const land = svg("path", { class: cls, "data-area": name, d }, svg("title", {}, document.createTextNode(says)));
    land.addEventListener("click", () => {  // A finger has no hover to read the title by.
      sizedPressed = says;
      const line = document.querySelector("#radar-map .sized-pressed");
      if (line) fill(line, sizedFigure());
    });
    return land;
  };
  const land = places.map((place) => shape(place.own ? `sized-area ${sizedRegion(place.abbr)}` : "sized-rest", place.name, place.jobs,
    place.counties.flatMap((county) => sizedRings(held, county).map((ring) => line(ring, "Z"))).join("")));
  const farPut = (one, [x, y]) => put([x * one.grown + one.dx, y * one.grown + one.dy]);
  const beside = far.map((one) => shape("sized-far", one.name, one.jobs, one.rings.map((ring) => `M${ring.map((point) => farPut(one, point).map((n) => n.toFixed(1)).join(",")).join("L")}Z`).join("")));
  // Each run of border by what's on either side of it: the sea, another state, another place, or the same one.
  const sides = held.lines.map(() => []);
  ground.rings.forEach((rings, county) => rings.forEach((ring) => ring.forEach((at) => sides[at < 0 ? ~at : at].push(county))));
  const borders = { county: [], place: [], state: [] };
  sides.forEach(([one, other], n) => borders[other === undefined || ground.states[one] !== ground.states[other] ? "state" : held.of[one] !== held.of[other] ? "place" : "county"].push(line(held.lines[n])));
  const edges = Object.entries(borders).map(([kind, some]) => svg("path", { class: `sized-border ${kind}`, d: some.join("") }));
  const moved = new Map();
  const at = (point) => {
    const named = point.join();
    if (!moved.has(named)) {
      const one = far.find((each) => each.abbr === (inAlaska(point) ? "AK" : inHawaii(point) ? "HI" : ""));
      const to = one || inAlaska(point) || inHawaii(point) ? null : sizedMove(held, LOWER(point).map((n) => n * EARTH_KM / ground.unit));
      moved.set(named, one ? farPut(one, one.project(point).map((n) => n * one.unit)) : to ? put(to) : SIZED_OFF);
    }
    return [...moved.get(named)];  // Its own copy, since the home mark is moved off a dot it would lie on.
  };
  // The largest first, each on its own place or not at all: `fits` says whether there's room left.
  const named = [...places.filter((place) => place.own).map((place) => {
    const [x, y] = put([place.sum[1] / place.sum[0], place.sum[2] / place.sum[0]]);
    const reach = Math.sqrt(place.sum[0]) * scale / 4;
    const steps = [0, -1, 1, -2, 2];
    const spots = steps.flatMap((down) => steps.map((across) => [across, down])).sort((a, b) => Math.hypot(...a) - Math.hypot(...b));
    return { name: place.name, jobs: place.jobs, spots: spots.map(([across, down]) => [x + across * reach, y + down * reach]) };
  }), ...far.map((one, n) => ({ name: one.name, jobs: 0, spots: [[farPut(one, [(Math.min(...one.rings.flat().map((p) => p[0])) + Math.max(...one.rings.flat().map((p) => p[0]))) / 2, 0])[0] + n * 14, farPut(one, [0, Math.max(...one.rings.flat().map((p) => p[1]))])[1] + 14]] }))];
  const names = (fits, wide) => {
    let figures = true;
    return named.map(({ name, jobs, spots }) => {
      const figure = jobs.toLocaleString("en-US");
      const wider = figure.length > name.length ? figure : name;
      // Once a place has no room for its figure no smaller one has its own, or the largest figure shown would pass for the largest.
      const numbered = figures && jobs >= SIZED_NUMBERED * held.total && spots.find(([x, y]) => fits(x - wide(wider) / 2, y + 4, wider, 2));
      figures = Boolean(numbered);
      const spot = numbered || spots.find(([x, y]) => fits(x - wide(name) / 2, y + 4, name));
      if (!spot) return null;
      const text = (words, cls, y) => svg("text", { class: cls, x: spot[0].toFixed(1), y: y.toFixed(1), "text-anchor": "middle" }, document.createTextNode(words));
      return svg("g", {}, text(name, "sized-name", spot[1] + 4), numbered ? text(figure, "sized-name figure", spot[1] + 18) : null);
    });
  };
  sizedLay = { mile: 0, at };
  sizedDrawn = { key, lay: sizedLay, land: [...land, ...edges, ...beside], names };
  return sizedDrawn;
}

const sizedFigure = () => sizedPressed || `The figure under a name is the jobs people had there, not openings. Press a place for its own.`;
const sizedLabel = () => SIZED_BY.find(([id]) => id === sizedIndustry())[1];

// Which industry, beside the views.
function sizedPicker() {
  const pick = h("select", { id: "sized-by" }, SIZED_BY.map(([id, label]) => h("option", { value: id }, label)));
  pick.value = sizedIndustry();
  pick.addEventListener("change", () => {
    sizedBy = pick.value;
    sizedPressed = "";
    radarKeep({ sizedBy });
    sizedFailed.clear();
    renderRadar();
  });
  return h("label", { class: "sized-pick" }, "Size places by ", pick);
}

// In place of the picture until the files come, or when they don't.
function sizedWaits(height) {
  const failed = sizedNeeds().some((name) => sizedFailed.has(name));
  return h("p", { class: "map-none sized-waits", style: `min-height: ${height}px` }, failed ? "The map sized by jobs didn't load. " : "Drawing the map.",
    failed ? h("button", { class: "btn small", type: "button", onclick: () => { sizedFailed.clear(); renderRadar(); } }, "Try again") : null);
}

// What the picture can't say of itself: what size is, what it isn't, and what's left out.
function sizedSays(opened) {
  const ground = sizedFiles.get("ground");
  const held = sizedFiles.get(sizedIndustry());
  const missing = held.total - held.placed - Object.values(held.far).reduce((sum, jobs) => sum + jobs, 0);
  const count = (n) => n.toLocaleString("en-US");
  const areas = sizedPlaces(held).filter((place) => place.own);
  const places = h("details", { class: "sized-places" }, h("summary", {}, `The ${areas.length} largest city areas, in figures`),
    h("div", { class: "table-wrap" }, h("table", { class: "grid", "aria-label": `Jobs by city area: ${sizedLabel()}` }, h("thead", {}, h("tr", {}, ["City area", "Jobs", "Of the country's"].map((name) => h("th", { scope: "col" }, name)))),
      h("tbody", {}, areas.map((place) => h("tr", {}, h("td", {}, place.name), h("td", {}, count(place.jobs)), h("td", {}, sizedShare(place.jobs, held))))))));
  places.open = opened;
  const share = missing / held.total < 0.01 ? "under 1%" : `${Math.round(100 * missing / held.total)}%`;
  const key = [["west", "West"], ["midwest", "Midwest"], ["south", "South"], ["northeast", "Northeast"], ["rest", "Outside the largest cities"]];
  const about = h("details", { class: "sized-about" }, h("summary", {}, "What's counted, and what isn't"),
    h("p", {}, `Counted: everyone at ${held.counts}. A city is its whole commuting region, which can cross into other states.`),
    h("p", {}, `Not counted: anyone who works for themselves, and ${count(missing)} jobs (${share}) the Census Bureau gives no county for.`),
    h("p", {}, `How exact: a city's size is within about a tenth of what its jobs call for. Land by itself gets ${Math.round(100 * held.land)}% of the picture, and Alaska and Hawaii are never drawn too small to see.`),
    h("p", {}, "From ", h("a", { href: SIZED_SOURCE, target: "_blank", rel: "noopener noreferrer" }, `the Census Bureau's County Business Patterns, ${ground.year}`), ". It comes with Pyrite, so nothing is looked up."));
  about.open = sizedTold;
  about.addEventListener("toggle", () => { sizedTold = about.open; });
  return h("div", { class: "sized-says" },
    h("p", { class: "sized-pressed" }, sizedFigure()),
    h("ul", { class: "sized-key", "aria-label": "Colors" }, key.map(([region, name]) => h("li", {}, h("span", { class: `sized-swatch ${region}` }), name))),
    h("p", {}, `An experiment. Places where more people had jobs in March ${ground.year} are drawn larger, and the rest small, not left out. Neighbors stay neighbors, but distances mean nothing here.`),
    about, places);
}
