"use strict";
// Prospects on a map: the jobs of the group on show, a dot for each town, over the outlines of the states. The page asks
// nobody else for any of it: the outlines are a file of Pyrite's own (us-states.json), and the points come from the Census
// list the workspace keeps (mapped.py). The list of towns beside it says the same in words, and is how a keyboard or a
// screen reader gets about: the picture itself is one image to them.
//
// Loads before app.js, and uses its helpers once the page is up.

const MAP_NEAR = "near", MAP_WIDE = "wide";
const EARTH = 3958.8;  // Miles, as nearby.py has it.
const MAP_OUTLINES = "/static/us-states.json";

let prospectsOn = "list";  // How Prospects are shown: "list" or "map".
let mapView = "";  // Near home or the whole country, once you've picked one. Until then the group decides.
let mapTowns = null;  // The towns whose jobs are listed beside the map, by name, or null for the list of towns.
let mapInHand = null;  // Whether jobs you're working on are drawn too, once you've said. Until then, only with no prospects.
let mapShapes = null;  // The outlines, once they've come: each state as rings of [latitude, longitude].
let mapAsked = null;  // The request for them, while it's out.
let mapFailed = false;
let mapWhy = new Map();  // What hides each job on show, by number, while the filtered out are.

function prospectView(view) {
  prospectsOn = view;
  radarKeep({ view });
  mapTowns = null;
  renderRadar();
}

// Another group starts from its own view, with no town picked.
function mapLeft() {
  mapView = "";
  mapTowns = null;
}

// ---- The outlines ----

// TopoJSON's borders: each is steps from the point before it, and a state's ring is borders end to end, ~n backwards.
function shapesFrom(file) {
  const [sx, sy] = file.scale;
  const [tx, ty] = file.translate;
  const borders = file.arcs.map((arc) => {
    let x = 0;
    let y = 0;
    return arc.map(([dx, dy]) => [(y += dy) * sy + ty, (x += dx) * sx + tx]);
  });
  const run = (at) => (at < 0 ? [...borders[~at]].reverse() : borders[at]);
  return Object.values(file.states).map((polygons) => polygons.flatMap((rings) => rings.map((ring) => ring.flatMap((at, n) => run(at).slice(n ? 1 : 0)))));
}

async function mapOutlines() {
  try {
    const answer = await fetch(MAP_OUTLINES);
    if (!answer.ok) throw new Error(String(answer.status));
    mapShapes = shapesFrom(await answer.json());
  } catch (err) {
    mapFailed = true;
  }
  mapAsked = null;
  renderRadar();
}

// ---- Laying the earth flat ----

const RAD = Math.PI / 180;

// Albers' equal-area projection, for a middle and the two latitudes it's true at, in earth radii. North is up, so y is less.
function albers(lat0, lon0, lat1, lat2) {
  const n = (Math.sin(lat1 * RAD) + Math.sin(lat2 * RAD)) / 2;
  const c = Math.cos(lat1 * RAD) ** 2 + 2 * n * Math.sin(lat1 * RAD);
  const rho = (lat) => Math.sqrt(Math.max(0, c - 2 * n * Math.sin(lat * RAD))) / n;
  return ([lat, lon]) => {
    const theta = n * ((((lon - lon0 + 540) % 360) + 360) % 360 - 180) * RAD;
    return [rho(lat) * Math.sin(theta), rho(lat) * Math.cos(theta) - rho(lat0)];
  };
}

// The country as it's usually drawn, with Alaska, smaller than it is, and Hawaii under the southwest.
const LOWER = albers(38.7, -96.6, 29.5, 45.5);
const ALASKA = albers(58.5, -156, 55, 65);
const HAWAII = albers(19.9, -160, 8, 18);
const inAlaska = ([lat, lon]) => lat > 50 && (lon < -129 || lon > 0);
const inHawaii = ([lat, lon]) => lat < 30 && lon < -140 && lat > 15;
// The box the whole of it takes, in earth radii.
const COUNTRY = { left: -0.38, right: 0.38, top: -0.235, bottom: 0.25 };

function countryAt(width, height) {
  const scale = Math.min(width / (COUNTRY.right - COUNTRY.left), height / (COUNTRY.bottom - COUNTRY.top));
  const middle = [(COUNTRY.left + COUNTRY.right) / 2, (COUNTRY.top + COUNTRY.bottom) / 2];
  const put = ([x, y], size = 1, dx = 0, dy = 0) => [width / 2 + (x * size + dx - middle[0]) * scale, height / 2 + (y * size + dy - middle[1]) * scale];
  return { mile: scale / EARTH, at: (point) => (inAlaska(point) ? put(ALASKA(point), 0.35, -0.307, 0.201)
    : inHawaii(point) ? put(HAWAII(point), 1, -0.205, 0.212) : put(LOWER(point))) };
}

// So many miles each way of home, near enough flat to draw as it is.
function nearAt(home, miles, width, height) {
  const scale = Math.min(width, height) / 2 / miles;
  const degree = EARTH * RAD;
  return { mile: scale, at: ([lat, lon]) => [width / 2 + (lon - home[1]) * Math.cos(home[0] * RAD) * degree * scale, height / 2 - (lat - home[0]) * degree * scale] };
}

const milesFrom = (a, b) => {
  const [lat1, lon1, lat2, lon2] = [a[0], a[1], b[0], b[1]].map((n) => n * RAD);
  const s = Math.sin((lat2 - lat1) / 2) ** 2 + Math.cos(lat1) * Math.cos(lat2) * Math.sin((lon2 - lon1) / 2) ** 2;
  return 2 * EARTH * Math.asin(Math.min(1, Math.sqrt(s)));
};

// How far the near view reaches: past your miles, each city you named and each job in your area, and no farther than is close.
const MAP_LEAST = 20;
const MAP_MOST = 150;
function nearMiles(map) {
  const from = map.home.at;
  const reaches = [map.radius || 0, ...map.cities.map((city) => milesFrom(from, city.at) + city.reach),
    ...state.jobs.filter((job) => groupOf(job) === "local").flatMap((job) => townsOf(job).map((town) => milesFrom(from, town.at)))];
  return Math.min(MAP_MOST, Math.max(MAP_LEAST, ...reaches.filter((miles) => miles <= MAP_MOST)) * 1.12);
}

// ---- The jobs on it ----

// Where a job is drawn: one in your area at the nearest place that makes it so, and one you'd move for at every town.
const townsOf = (job) => (groupOf(job) === "local" ? (job.map || []).slice(0, 1) : job.map || []);
const IN_HAND = ["shortlisted", "needs_fix", "ready", "applied", "responded", "interviewing", "offer"];

function townsFor(jobs) {
  const towns = new Map();
  for (const job of jobs) {
    for (const town of townsOf(job)) {
      if (!towns.has(town.name)) towns.set(town.name, { ...town, jobs: [] });
      towns.get(town.name).jobs.push(job);
    }
  }
  return [...towns.values()].sort((a, b) => b.jobs.length - a.jobs.length || a.name.localeCompare(b.name));
}

const dotSize = (count) => 6 + Math.min(12, 3 * Math.sqrt(count - 1));

// Towns whose dots would lie over one another are one dot, at the one with the most jobs. A dot grows as it takes others
// in, and may then lie over the next, so it goes round again until none do.
function dotsFor(towns, at) {
  let dots = towns.map((town) => {
    const [x, y] = at(town.at);
    return { x, y, towns: [town], jobs: new Set(town.jobs) };
  });
  for (let before = Infinity; dots.length < before;) {
    before = dots.length;
    const kept = [];
    for (const dot of dots) {
      const over = kept.find((other) => Math.hypot(dot.x - other.x, dot.y - other.y) < dotSize(dot.jobs.size) + dotSize(other.jobs.size));
      if (over) {
        over.towns.push(...dot.towns);
        dot.jobs.forEach((job) => over.jobs.add(job));
      } else kept.push(dot);
    }
    dots = kept;
  }
  return dots;
}

const svg = (tag, attrs, ...children) => {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attrs)) if (value !== null && value !== undefined) el.setAttribute(name, value);
  el.append(...children.filter((child) => child !== null && child !== undefined));
  return el;
};

// Home's own town first, where it's one of several, as it's the one that says where they are.
const leadTown = (towns) => towns.find((town) => state.map.home && town.name === state.map.home.name) || towns[0];
const townsSaid = (towns) => (towns.length > 2 ? `${leadTown(towns).name} and ${towns.length - 1} more towns` : listed(towns.map((town) => town.name)));

function mapPicture(map, towns, near, reach, width, height) {
  const lay = near ? nearAt(map.home.at, reach, width, height) : countryAt(width, height);
  const inside = ([x, y], edge = 0) => x >= -edge && y >= -edge && x <= width + edge && y <= height + edge;
  const path = (ring) => {
    const points = ring.map((point) => lay.at(point));
    const box = [Math.min(...points.map((p) => p[0])), Math.max(...points.map((p) => p[0])), Math.min(...points.map((p) => p[1])), Math.max(...points.map((p) => p[1]))];
    if (box[1] < 0 || box[0] > width || box[3] < 0 || box[2] > height) return "";
    return `M${points.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join("L")}Z`;
  };
  const states = (mapShapes || []).map((rings) => rings.map(path).join("")).filter(Boolean).map((d) => svg("path", { class: "map-state", d }));
  const circle = (place, miles, cls) => {
    const [cx, cy] = lay.at(place.at);
    return svg("circle", { class: cls, cx: cx.toFixed(1), cy: cy.toFixed(1), r: (miles * lay.mile).toFixed(1) });
  };
  // The areas are only of use close in. Over the whole country they're specks.
  const areas = !near ? [] : [...map.cities.map((city) => circle(city, city.reach, "map-reach")), map.radius ? circle(map.home, map.radius, "map-reach") : null];
  const dots = dotsFor(towns, lay.at).filter((dot) => inside([dot.x, dot.y], 4));
  const taken = [];  // The boxes words have been put in, so none is over another.
  const wide = (text) => text.length * 6.8;
  const fits = (x, y, text) => {
    const box = [x - 2, y - 11, x + wide(text) + 2, y + 4];
    if (box[0] < 0 || box[2] > width || box[1] < 0 || box[3] > height || taken.some((b) => box[0] < b[2] && box[2] > b[0] && box[1] < b[3] && box[3] > b[1])) return false;
    taken.push(box);
    return true;
  };
  dots.forEach((dot) => {
    const size = dotSize(dot.jobs.size);
    taken.push([dot.x - size, dot.y - size, dot.x + size, dot.y + size]);
  });
  // Beside its place, to the right if there's room, else to the left, over it or under it. With room for none, it's left out.
  const words = (x, y, gap, text, cls) => {
    const spot = [[x + gap, y + 4], [x - gap - wide(text), y + 4], [x - wide(text) / 2, y - gap - 2], [x - wide(text) / 2, y + gap + 11]].find(([left, line]) => fits(left, line, text));
    return spot ? svg("text", { class: cls, x: spot[0].toFixed(1), y: spot[1].toFixed(1) }, document.createTextNode(text)) : null;
  };
  const home = map.home && inside(lay.at(map.home.at)) ? lay.at(map.home.at) : null;
  // On its own dot's edge rather than under it, or over its number.
  const over = home && dots.find((dot) => Math.hypot(dot.x - home[0], dot.y - home[1]) < dotSize(dot.jobs.size) + 6);
  if (over) home.splice(0, 2, over.x, over.y - dotSize(over.jobs.size) - 5);
  if (home) taken.push([home[0] - 7, home[1] - 7, home[0] + 7, home[1] + 7]);
  const homeMark = home ? svg("path", { class: "map-home", d: `M${home[0] - 6},${home[1]}l6,-6l6,6v6h-12Z` }, svg("title", {}, document.createTextNode(`Home: ${map.home.name}`))) : null;
  const marks = dots.map((dot) => {
    const jobs = [...dot.jobs];
    const near = jobs.some((job) => groupOf(job) === "local");
    const kind = !near ? "far" : jobs.some((job) => groupOf(job) !== "local") ? "near both" : "near";
    const picked = mapTowns && dot.towns.some((town) => mapTowns.includes(town.name));
    const size = dotSize(jobs.length);
    const mark = svg("g", { class: `map-dot ${kind}${jobs.every((job) => job.status !== "new") ? " held" : ""}${picked ? " on" : ""}`, transform: `translate(${dot.x.toFixed(1)},${dot.y.toFixed(1)})` },
      svg("title", {}, document.createTextNode(`${townsSaid(dot.towns)}: ${plural(jobs.length, "job")}`)),
      svg("circle", { r: Math.max(size, 12), class: "map-press" }), svg("circle", { r: size.toFixed(1) }),
      jobs.length > 1 ? svg("text", { "text-anchor": "middle", dy: "4" }, document.createTextNode(String(jobs.length))) : null);
    mark.addEventListener("click", () => mapPick(dot.towns.map((town) => town.name)));
    return mark;
  });
  // Close in, the outline of a state says little, so the towns with jobs are named, then home, then the larger ones round it.
  const names = !near ? [] : [
    ...dots.map((dot) => words(dot.x, dot.y, dotSize(dot.jobs.size) + 4, `${leadTown(dot.towns).name.replace(/, \w\w$/, "")}${dot.towns.length > 1 ? ` +${dot.towns.length - 1}` : ""}`, "map-name")),
    ...map.towns.slice(0, 40).filter((town) => !dots.some((dot) => dot.towns.some((one) => one.name.startsWith(`${town.name}, `)))).map((town) => {
      const [x, y] = lay.at(town.at);
      return inside([x, y]) ? words(x, y, 4, town.name, "map-town") : null;
    })];
  const drawn = new Set(dots.flatMap((dot) => [...dot.jobs]));
  const picture = svg("svg", { class: "map-picture", viewBox: `0 0 ${width} ${height}`, width, height, role: "img",
    "aria-label": `${near ? `A map of about ${Math.round(reach)} miles round home` : "A map of the United States"}, with ${plural(drawn.size, "job")} in ${plural(new Set(dots.flatMap((dot) => dot.towns.map((town) => town.name))).size, "town")}. The list beside it has every town.` },
  ...states, ...areas, ...names, ...marks, homeMark);
  return { picture, drawn };
}

// ---- Beside it ----

function mapPick(names) {
  mapTowns = names;
  renderRadar();
  const back = document.querySelector("#radar-map .map-back");
  if (!back) return;
  back.focus();
  // Under the picture, what was pressed for would open past the bottom of a short window.
  if (matchMedia("(max-width: 900px)").matches) back.closest(".map-side").scrollIntoView({ block: "start" });
}

function mapBack() {
  const was = mapTowns ? mapTowns[0] : "";
  mapTowns = null;
  renderRadar();
  const rows = [...document.querySelectorAll("#radar-map .map-town-row")];
  (rows.find((row) => row.dataset.town === was) || rows[0] || $("radar-map")).focus();
}

function mapJob(job, ids) {
  const act = (label, action) => h("button", { class: "btn small", type: "button", "aria-label": `${label} ${job.company}: ${job.title}`, onclick: (e) => {
    const button = e.currentTarget;
    button.disabled = true;
    triage(job, action, false).finally(() => { button.disabled = false; });
  } }, label);
  const fresh = job.status === "new";
  // Which of several towns it's in, where a dot stands for more than one.
  const town = mapTowns && mapTowns.length > 1 ? listed(townsOf(job).map((one) => one.name).filter((name) => mapTowns.includes(name)).slice(0, 3)) : "";
  // What its row says against it, a likely scam or ghost among them, since Tailor is right under it.
  const warnings = fresh ? [...(mapWhy.get(job.id) || []).map((why) => pill("warn", why.label, why.detail)), ...urgentPills(job), ...flagPills(job, (job.flags || []).filter((flag) => flag !== OUTSIDE)),
    ...freshnessPills(job, false).filter((mark) => mark.matches(".warn, .bad"))] : [];
  return h("li", { "data-id": job.id },
    h("button", { class: "linkish", type: "button", onclick: () => openJob(job.id, ids, fresh) }, job.title),
    h("span", { class: "muted" }, [job.company, town, shortPay(job.comp), job.miles === null || job.miles === undefined ? "" : milesAway(job.miles),
      fresh ? "" : (COLUMNS.find((stage) => stage.statuses.includes(job.status)) || {}).title].filter(Boolean).join(" · ")),
    fresh ? moveLine(job) : null,
    warnings.length ? h("span", { class: "signals" }, warnings) : null,
    fresh ? h("span", { class: "row" }, act("Tailor", "tailor_next"), act("Pass", "pass")) : null);
}

const MAP_LISTED = 300;  // More at once would take a second or more to draw.
const mapList = (jobs, ids) => [h("ul", { class: "map-jobs" }, jobs.slice(0, MAP_LISTED).map((job) => mapJob(job, ids))),
  jobs.length > MAP_LISTED ? h("p", { class: "muted map-cut" }, `The first ${MAP_LISTED} of ${jobs.length}. Search, or filter them, for the rest.`) : null];

// `none` is what to say when there are no towns.
function mapSide(towns, none) {
  if (!mapTowns) {
    return [h("h3", {}, towns.length ? plural(towns.length, "town") : "No towns"), towns.length ? null : h("p", { class: "muted" }, none),
      h("ul", { class: "map-towns" }, towns.map((town) => h("li", {}, h("button", { class: "map-town-row", type: "button", "data-town": town.name, onclick: () => mapPick([town.name]) },
        h("span", {}, town.name), h("span", { class: "count" }, town.jobs.length)))))];
  }
  const picked = towns.filter((town) => mapTowns.includes(town.name));
  const jobs = [...new Set(picked.flatMap((town) => town.jobs))];
  const ids = jobs.map((job) => job.id);
  return [h("button", { class: "btn small map-back", type: "button", onclick: mapBack }, "All towns"),
    h("h3", {}, picked.length ? townsSaid(picked) : listed(mapTowns.slice(0, 1))),
    jobs.length ? mapList(jobs, ids) : h("p", { class: "muted" }, "Nothing left here.")];
}

// The jobs that aren't on the picture, by why, each a press from being read. With those that are, they're the whole group.
function mapRest(jobs, drawn, near) {
  const left = jobs.filter((job) => !drawn.has(job));
  if (!left.length) return null;
  const why = (job) => (townsOf(job).length ? "far" : groupOf(job) === "remote" ? "remote" : groupOf(job) === "unknown" ? "unclear" : "lost");
  const words = { far: near ? "farther than this view" : "outside the states", remote: "remote", unclear: "with no clear place", lost: "in a town Pyrite couldn't find" };
  const by = Object.keys(words).map((key) => [key, left.filter((job) => why(job) === key)]).filter(([, some]) => some.length);
  const ids = by.flatMap(([, some]) => some.map((job) => job.id));
  return h("details", { class: "map-rest" }, h("summary", {}, `${left.length} not on the map: ${by.map(([key, some]) => `${some.length} ${words[key]}`).join(", ")}`),
    mapList(by.flatMap(([, some]) => some), ids));
}

// ---- Drawing it ----

function mapSaid(words, ...more) {
  fill($("radar-map"), h("p", { class: "map-none" }, words, " ", ...more));
}

function renderProspectMap(groups, why, shared) {
  mapWhy = why;
  const on = prospectsOn === "map";
  document.querySelectorAll("#radar-views button").forEach((button) => button.setAttribute("aria-pressed", String(button.dataset.prospects === prospectsOn)));
  const box = $("radar-map");
  const bulk = $("radar-bulk");
  box.hidden = !on;
  $("radar").parentElement.hidden = on;
  if (on) bulk.hidden = true;
  if (!on || $("view-radar").hidden) return;
  const map = state.map;
  if (!map) return mapSaid("The map comes with the next restart of Pyrite.");
  // With no prospects left there are no groups to pick from, so one picked before doesn't hold.
  const fresh = state.jobs.some((job) => job.status === "new");
  const inGroup = (id) => !fresh || !prospectGroup || id === prospectGroup;
  const prospects = groups.filter((group) => inGroup(group.id)).flatMap((group) => (radarOut ? group.out : group.rows));
  const anyHeld = state.jobs.filter((job) => IN_HAND.includes(job.status) && inGroup(groupOf(job)));
  const held = fresh ? anyHeld.filter(shared) : anyHeld;  // Nor are there filters to change.
  const withHeld = anyHeld.length > 0 && (mapInHand === null ? !fresh : mapInHand);
  const jobs = withHeld ? [...prospects, ...held] : prospects;
  const setPlaces = inWords("Where you'll work", () => showTab("profile/where"));
  if (!map.measured) {
    return mapSaid("The map needs the Census Bureau's list of towns, which isn't here yet. Pyrite downloads it once home, or a city with its state, is set under", setPlaces, " or at the next board check.");
  }
  if (!mapShapes && !mapFailed) {
    mapAsked = mapAsked || mapOutlines();
    if (!box.childElementCount) mapSaid("Drawing the map.");
    return;
  }
  // Your area opens close in, if anything in it is close. So do the jobs in hand alone, where most of them are.
  const close = jobs.filter((job) => map.home && townsOf(job).some((town) => milesFrom(map.home.at, town.at) <= MAP_MOST)).length;
  const near = Boolean(map.home) && (mapView ? mapView === MAP_NEAR : (fresh ? prospectGroup === "local" && close > 0 : close > jobs.length / 2));
  const towns = townsFor(jobs);
  // The frame first, so the picture is drawn to the room there is: its words are then the size of the page's.
  const frame = h("div", { class: "map-frame" });
  const none = jobs.length ? "None of these is in a town on the map. The line under it says why." : fresh ? "Your filters leave no posting to draw."
    : anyHeld.length ? "Tick Jobs in hand to see the ones you're working on." : "No job is in play. New postings and the ones you're working on are drawn here.";
  const side = h("div", { class: "map-side" }, mapSide(towns, none));
  const view = (id, label) => h("button", { type: "button", "aria-pressed": String((id === MAP_NEAR) === near), onclick: () => { mapView = id; renderRadar(); } }, label);
  const hand = anyHeld.length ? h("label", { class: "map-held" }, h("input", { type: "checkbox", id: "map-in-hand" }), ` Jobs in hand${fresh ? " too" : ""} (${held.length})`) : null;
  if (hand) {
    hand.querySelector("input").checked = withHeld;
    hand.querySelector("input").addEventListener("change", (e) => { mapInHand = e.target.checked; renderRadar(); });
  }
  const bar = h("div", { class: "map-bar" }, map.home ? h("div", { class: "prospect-lens", role: "group", "aria-label": "How much of the map" }, view(MAP_NEAR, "Near home"), view(MAP_WIDE, "Whole country"))
    : h("span", { class: "muted" }, "Set home under ", setPlaces, " to see the towns round it."), hand,
  h("span", { class: "map-key muted" }, h("span", { class: "map-swatch near" }), "In your area ", h("span", { class: "map-swatch far" }), "Would mean a move",
    near ? [h("span", { class: "map-swatch reach" }), "Within your miles"] : null));
  // What's open and how far down the page is, since taking the old one out shortens the page.
  const opened = Boolean(box.querySelector(".map-rest[open]"));
  const page = window.scrollY;
  const scrolled = box.querySelector(".map-side") ? box.querySelector(".map-side").scrollTop : 0;
  fill(box, bar, h("div", { class: "map-body" }, frame, side));
  const width = Math.max(240, Math.floor(frame.clientWidth));
  const height = Math.round(Math.min(near ? width * 0.8 : width * 0.62, Math.max(280, window.innerHeight - 340)));
  side.style.setProperty("--map-height", `${height + 2}px`);
  const { picture, drawn } = mapPicture(map, towns, near, near ? nearMiles(map) : 0, width, height);
  frame.append(picture, mapFailed ? h("p", { class: "muted" }, "The states' outlines didn't load. Reload the page to try again.") : "");
  const rest = mapRest(jobs, drawn, near);
  if (rest) {
    rest.open = opened;
    box.append(rest);
  }
  if (window.scrollY !== page) window.scrollTo(window.scrollX, page);
  side.scrollTop = scrolled;
}
