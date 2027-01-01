"use strict";
// The Outlook view of the map: each state shaded by how common your work is there now, by how the state itself expects it to
// change over ten years, or by what the pay there is worth where you live, with your own jobs on top. The server
// judges every state (demand.py), so the shade, the number on it, the list beside it and the words can't disagree. The list is how a keyboard or a screen reader gets about.
//
// Loads after map.js and before app.js, and uses their helpers once the page is up.

const OUTLOOK_STORE = "pyrite-outlook-work";

let outlook = null;  // What the server says, once it has.
let outlookLoads = 0;  // How many times it's been asked for, so an answer older than the last is let go of.
let outlookOut = false;  // Whether one is out.
let outlookFailed = "";
let outlookOver = "now";  // What it's shaded by: "now", "later" or "pay".
let outlookWhole = false;  // Whether a state's every metro area is listed, or its first few.
let outlookState = "";  // The state whose panel is open, by its two letters, or "" for the list.
let outlookMetro = "";  // The metro area pressed for, by its code, marked in its state's list.
let outlookPicking = false;  // Whether the list of occupations is open.
let outlookFound = null;  // What a search of them found, or null before one.
let outlookSearch = "";
let outlookTyping = 0;  // Which search is the last one, so an older answer is let go of.
let outlookChosen = "";  // Which of your occupations is on show, by its code.
try { outlookChosen = localStorage.getItem(OUTLOOK_STORE) || ""; } catch (err) { /* Storage is off, so it's the first. */ }

async function loadOutlook(again) {
  const mine = ++outlookLoads;
  outlookFailed = "";
  outlookOut = true;
  if (again && state) renderRadar();
  let failed = "";
  let said = null;
  try {
    said = await api("/api/demand", again ? { again: true } : undefined);
  } catch (err) {
    failed = err.message;
  }
  if (mine !== outlookLoads) return;
  outlookOut = false;
  if (said) outlook = said;
  else if (outlook) toast(failed);
  else outlookFailed = failed;
  if (state) renderRadar();
}

// Asked for anew each time the view is opened, since a setting or another tab may have changed it. What was there shows meanwhile.
function outlookOpened() {
  if (prospectsOn === ON_OUTLOOK && (outlook || outlookFailed)) loadOutlook();
}

// The occupation on show: the one last chosen, if it's still one of yours.
const outlookWork = () => (outlook && outlook.occupations || []).find((one) => one.code === outlookChosen) || (outlook && outlook.occupations || [])[0] || null;
const outlookPay = (abbr) => ((outlookWork().pay || {}).states || {})[abbr] || {};
const outlookOf = (abbr) => (outlookOver === "pay" ? outlookPay(abbr) : outlookWork().states[abbr][outlookOver]);
// What the shading is in order of: the change, the share, or what the pay is worth at home.
const outlookBy = (figures) => ({ now: figures.share, later: figures.change, pay: figures.worth })[outlookOver];

// ---- Your occupations ----

let outlookKeeping = Promise.resolve();  // The change being saved, which the next one waits for.

// `change` adds one or takes one off what's saved now, so a page left open never undoes what another did.
function outlookKeep(change) {
  outlookKeeping = outlookKeeping.then(async () => {
    try {
      await api("/api/demand/occupations", change);
    } catch (err) {
      toast(err.message);
      return;
    }
    if (change.add) {
      outlookShow(change.add);
      outlookPicking = false;
    }
    outlookFound = null;
    outlookSearch = "";
    await loadOutlook();
    const on = change.add ? $("outlook-change") : document.querySelector("#radar-map .outlook-ask .map-back") || $("outlook-search");
    if (on) on.focus();
  });
}

function outlookShow(code) {
  outlookChosen = code;
  try { localStorage.setItem(OUTLOOK_STORE, code); } catch (err) { /* Kept for this visit only. */ }
}

async function outlookLook(words) {
  outlookSearch = words;
  const mine = ++outlookTyping;
  if (words.trim().length < 2) {
    outlookFound = null;
  } else {
    await new Promise((resolve) => { setTimeout(resolve, 200); });
    if (mine !== outlookTyping) return;
    try {
      const answer = await api(`/api/demand/search?q=${encodeURIComponent(words)}`);
      if (mine !== outlookTyping) return;
      outlookFound = answer;
    } catch (err) {
      if (mine === outlookTyping) toast(err.message);
      return;
    }
  }
  const list = document.querySelector("#outlook-found");
  if (list) fill(list, outlookFoundRows());
}

const outlookPick = (one) => h("li", {}, h("button", { class: "map-town-row", type: "button", onclick: () => outlookKeep({ add: one.code }) }, one.title));

function outlookFoundRows() {
  const held = outlook.occupations.map((one) => one.code);
  if (outlookFound === null) return [];
  const found = outlookFound.found.filter((one) => !held.includes(one.code));
  return found.length ? [outlookFound.near ? h("p", { class: "muted" }, "None has all of those words. The nearest:") : null, h("ul", { class: "map-towns" }, found.map(outlookPick)),
    outlookFound.more ? h("p", { class: "muted" }, `${outlookFound.more} more. Add a word to narrow it.`) : null] : [h("p", { class: "muted" }, "No occupation is close to that. Try another word for the work.")];
}

function outlookAsk() {
  const mine = outlook.occupations;
  if (!mine.length && !outlook.listed) return [h("h3", {}, "Which work to shade by"), h("p", { class: "muted" }, "It's picked from the government's list of occupations, which isn't here yet. The line under the map says why.")];
  const full = mine.length >= outlook.most;
  const box = h("input", { type: "search", id: "outlook-search", autocomplete: "off", placeholder: "Search all occupations", "aria-label": "Search all occupations" });
  box.value = outlookSearch;
  box.addEventListener("input", () => outlookLook(box.value));
  return h("div", { class: "outlook-ask" },
    mine.length ? h("button", { class: "btn small map-back", type: "button", onclick: () => { outlookPicking = false; renderRadar(); $("outlook-change").focus(); } }, "Done") : null,
    h("h3", {}, mine.length ? "Your work" : "Which of these is your work?"),
    mine.length ? h("ul", { class: "map-towns" }, mine.map((one) => h("li", { class: "outlook-mine" }, h("span", {}, one.title), h("button", { class: "btn small", type: "button", "aria-label": `Remove ${one.title}`,
      onclick: () => outlookKeep({ remove: one.code }) }, "Remove"))))
      : h("p", { class: "muted" }, "The map shades states by it."),
    outlook.offered.length ? h("ul", { class: "map-towns" }, outlook.offered.map(outlookPick)) : null,
    full ? h("p", { class: "muted" }, "That's the most the map keeps. Remove one to add another.") : !outlook.listed ? null : [
      h("p", { class: "muted" }, mine.length ? "Add another:" : outlook.offered.length ? "None of these? Search for it." : "None on the list is close to your roles by name. Search for it."),
      box, h("div", { id: "outlook-found", "aria-live": "polite" }, outlookFoundRows())]);
}

// ---- Beside the map ----

const outlookJobs = (towns, abbr) => [...new Set(towns.filter((town) => town.name.endsWith(`, ${abbr}`)).flatMap((town) => town.jobs))];
const outlookYears = (pair) => `${pair[0]} to ${pair[1]}`;
// To two or three figures, as the counts are estimates.
const outlookCount = (n) => (n >= 1000 ? Math.round(n / 100) * 100 : n >= 100 ? Math.round(n / 10) * 10 : n).toLocaleString();
const outlookRate = (n) => (n >= 10 ? Math.round(n).toLocaleString() : n.toPrecision(2));
const upperFirst = (words) => words[0].toUpperCase() + words.slice(1);
const lowerFirst = (words) => words[0].toLowerCase() + words.slice(1);
const outlookSigned = (n) => `${n > 0 ? "+" : n < 0 ? "−" : ""}${Math.abs(n)}%`;
const outlookMoney = (n) => `$${(Math.round(n / 100) * 100).toLocaleString()}`;
const outlookChange = (n) => (Math.abs(n) < 0.05 ? "no change" : `${n > 0 ? "up" : "down"} ${Math.abs(n)}%`);

// A press on a state, on the map or in the list. A press on a town's dot is map.js's.
function outlookGo(abbr, metro = "") {
  const was = outlookState;
  outlookState = abbr;
  outlookMetro = metro;
  outlookWhole = Boolean(metro) && outlookWork().pay.metros[abbr].findIndex((one) => one.code === metro) >= OUTLOOK_FEW;
  outlookPicking = false;
  mapTowns = null;
  renderRadar();
  const on = abbr ? document.querySelector("#radar-map .map-back") : document.querySelector(`#radar-map .outlook-row[data-state="${was}"]`);
  if (on) on.focus();
  if (abbr && matchMedia("(max-width: 900px)").matches) document.querySelector("#radar-map .map-side").scrollIntoView({ block: "start" });
  const at = document.querySelector("#radar-map .outlook-metros .picked");
  if (at) at.scrollIntoView({ block: "nearest" });
}

// Which state the list or the picture has the pointer or the keyboard on, outlined on the picture.
// It's a line of its own over all of them, since a state's own edge is half under its neighbours'.
function outlookPoint(abbr) {
  const line = document.querySelector("#radar-map .map-outline");
  const shape = line && document.querySelector(`#radar-map .map-state[data-state="${abbr || outlookState}"]`);
  if (shape) line.setAttribute("d", shape.getAttribute("d"));
  else if (line) line.removeAttribute("d");
}

function outlookRow(abbr) {
  const figures = outlookOf(abbr);
  // What the list is in order of, and nothing where that's not to be gone by.
  const figure = !figures.band ? "" : { now: `${figures.share} times`, later: outlookSigned(figures.change), pay: outlookMoney(figures.worth) }[outlookOver];
  const row = h("button", { class: "map-town-row outlook-row", type: "button", "data-state": abbr, onclick: () => outlookGo(abbr) },
    h("span", {}, outlook.names[abbr], abbr === outlook.home ? h("span", { class: "muted" }, " (home)") : null), h("span", { class: "count" }, figure));
  ["mouseenter", "focus"].forEach((on) => row.addEventListener(on, () => outlookPoint(abbr)));
  ["mouseleave", "blur"].forEach((off) => row.addEventListener(off, () => outlookPoint("")));
  return h("li", {}, row);
}

function outlookList() {
  if (outlookOver === "pay" && outlookWork().pay.none) return h("p", { class: "muted" }, outlookWork().pay.none);
  const by = (abbr) => outlookBy(outlookOf(abbr));
  const states = Object.keys(outlook.names).sort((a, b) => (by(b) ?? -1e9) - (by(a) ?? -1e9) || outlook.names[a].localeCompare(outlook.names[b]));
  const words = outlook.bands[outlookOver];
  const bands = [5, 4, 3, 2, 1].map((n) => [words[n - 1], states.filter((abbr) => outlookOf(abbr).band === n), n]);
  bands.push(["No figure to go by", states.filter((abbr) => !outlookOf(abbr).band), 0]);
  return [outlookOver === "pay" ? outlookBest() : null, bands.filter(([, some]) => some.length).map(([says, some, n]) => [
    h("h3", { class: "outlook-band" }, h("span", { class: `shade s${n}`, "aria-hidden": "true" }, n ? String(n) : ""), says), h("ul", { class: "map-towns" }, some.map(outlookRow))])];
}

const OUTLOOK_FEW = 6;  // A state's metro areas listed before the rest are asked for.
const OUTLOOK_LARGE = 500000;  // People. A small area's average rests on few jobs, so it isn't held up as one of the best.
const OUTLOOK_FROM = { 2: "Its pay is counted with the areas next to it.", 3: "Its pay is the state's figure, as there's none for the area." };
const outlookPaid = (one) => `${one.top ? "at least " : ""}${outlookMoney(one.pay)}`;

// The large metro areas where the pay goes furthest, over the states, since a state's average hides them. Only those with a
// figure of their own, since a borrowed one looks best wherever prices are low, and each by the state most of its people are in.
function outlookBest() {
  const large = Object.entries(outlookWork().pay.metros).flatMap(([abbr, some]) => some.filter((one) => one.people >= OUTLOOK_LARGE && one.level === 1 && one.most === abbr).map((one) => ({ ...one, abbr })));
  const best = large.sort((a, b) => b.worth - a.worth).slice(0, OUTLOOK_FEW);
  return best.length ? [h("h3", { class: "outlook-band" }, "Large metro areas where it goes furthest"), h("ul", { class: "map-towns" }, best.map((one) => h("li", {},
    h("button", { class: "map-town-row outlook-best", type: "button", onclick: () => outlookGo(one.abbr, one.code) },
      h("span", { class: `shade s${one.band}`, "aria-hidden": "true" }, String(one.band)), h("span", {}, one.name), h("span", { class: "count" }, outlookMoney(one.worth))))))] : null;
}

// A state's metro areas, the largest first, as those are the ones most people would weigh up.
function outlookMetros(abbr) {
  const all = outlookWork().pay && outlookWork().pay.metros[abbr];
  const left = (outlookWork().pay && outlookWork().pay.left || {})[abbr];
  const without = left ? h("p", { class: "muted" }, `Left out: ${listed(left)}, as the price levels don't cover ${left.length === 1 ? "it" : "them"}.`) : null;
  if (!all) return without;
  const some = outlookWhole ? all : all.slice(0, OUTLOOK_FEW);
  return [h("h3", {}, "Its metro areas, largest first"),
    h("ul", { class: "outlook-metros", tabindex: "-1" }, some.map((one) => h("li", { "data-metro": one.code, class: one.code === outlookMetro ? "picked" : null },
      h("span", { class: `shade s${one.band || 0}`, title: one.band ? outlook.bands.pay[one.band - 1] : "No figure to go by" }, one.band ? String(one.band) : ""),
      h("div", {}, h("strong", {}, one.name), one.home ? h("span", { class: "muted" }, " (home)") : null,
        h("p", {}, one.home || !one.band ? `Averages ${outlookPaid(one)}.${one.band ? "" : " The wage files give no more than that, so it isn't ranked."}` : `Averages ${outlookPaid(one)}, worth ${outlookMoney(one.worth)}${one.top ? " or more" : ""} where you live.`,
          one.matches ? ` You'd need about ${outlookMoney(one.matches)} to live as well as on your own pay.` : "",
          one.side ? h("span", { class: "muted" }, ` With the taxes on this side of the state line, where ${one.side < 1 ? "under 1" : one.side}% of its people live.`) : null, OUTLOOK_FROM[one.level] ? h("span", { class: "muted" }, ` ${OUTLOOK_FROM[one.level]}`) : null))))),
    some.length < all.length ? h("button", { class: "btn small", type: "button", id: "outlook-whole", onclick: () => { outlookWhole = true; renderRadar(); document.querySelector(".outlook-metros").focus(); } }, `Show all ${all.length}`) : null,
    without,
    outlook.pay.mine ? null : h("p", { class: "muted" }, "Set your current or last pay to see what you'd need in each to live as well. ", inWords("Open Relocation", () => showTab("settings/relocation")))];
}

function outlookPanel(abbr, towns) {
  const work = outlookWork();
  const { now, later } = work.states[abbr] || {};
  const line = (label, ...words) => h("p", {}, h("strong", {}, `${label}: `), ...words);
  const lines = [];
  if (now) {
    const count = now.jobs === undefined ? "" : ` About ${outlookCount(now.jobs)} jobs in ${outlook.sources.now.years[0]}, ${outlookRate(now.per)} in every 1,000.${work.us.per === undefined ? "" : ` US: ${outlookRate(work.us.per)}.`}`;
    lines.push(line("Now", now.band ? `${lowerFirst(now.says)}${now.band === 3 ? "" : " than across the US"}.` : now.none, count));
  }
  const pays = outlookPay(abbr);
  const whole = outlook.pay.whole_state;
  if (pays.band) {
    const mine = whole && abbr === outlook.home;
    lines.push(line("Pay", `averages ${outlookMoney(pays.pay)} in its metro areas`, mine ? `, and ${outlookMoney(work.pay.home)} at the state's average prices, which is what the others are set against.`
      : `, worth ${outlookMoney(pays.worth)} where you live. ${whole ? `Your own state's comes to ${outlookMoney(work.pay.home)}.` : `At home this work averages ${outlookMoney(work.pay.home)}.`}`,
      pays.borrowed ? " Most of that rests on figures for wider areas, so it says less of this state than others' do." : "",
      pays.without ? ` It leaves out ${listed(pays.without)}, where the wage files say only that it's $239,200 or more.` : ""));
  } else if (outlook.pay.needs) lines.push(line("Pay", outlook.pay.needs));
  else if (work.pay && work.pay.none || pays.none) lines.push(line("Pay", work.pay.none || pays.none));
  if (later && later.change !== undefined) {
    lines.push(line("Long term", later.band ? `${lowerFirst(later.says)}. ` : "", `${later.band ? upperFirst(outlookChange(later.change)) : outlookChange(later.change)}, ${outlookYears(later.years)}${later.openings === undefined ? "" : `, about ${outlookCount(later.openings)} openings a year, counting people replaced`}.`,
      later.none ? ` ${later.none}` : ""));
  } else if (later && later.none !== (now && now.none)) lines.push(line("Long term", later.none));
  // The one the map is shaded by comes first.
  const first = { now: "Now", later: "Long term", pay: "Pay" }[outlookOver];
  lines.sort((a, b) => b.textContent.startsWith(first) - a.textContent.startsWith(first));
  const jobs = outlookJobs(towns, abbr);
  // Those the search, the group, the filters or the box leave off the map.
  const hidden = state.jobs.filter((job) => (job.status === "new" || IN_HAND.includes(job.status)) && !jobs.includes(job) && townsOf(job).some((town) => town.name.endsWith(`, ${abbr}`))).length;
  const notClose = mapNotClose.filter((job) => townsOf(job).some((town) => town.name.endsWith(`, ${abbr}`))).length;
  const others = hidden - notClose;
  const none = !state.map.measured ? "Pyrite can't place your jobs until it has the Census Bureau's list of towns, which comes with the next board check."
    : hidden ? "" : "None. Pyrite sees only the boards you watch.";
  return [h("button", { class: "btn small map-back", type: "button", onclick: () => outlookGo("") }, "All states"),
    h("h3", {}, outlook.names[abbr], abbr === outlook.home ? h("span", { class: "muted" }, " (home)") : null), h("div", { class: "outlook-says" }, lines),
    outlookOver === "pay" ? outlookMetros(abbr) : null,
    h("h3", {}, `Your jobs here: ${jobs.length}`), jobs.length ? mapList(jobs, jobs.map((job) => job.id)) : null, none && !jobs.length ? h("p", { class: "muted" }, none) : null,
    mapClose(notClose, " here"),
    others > 0 ? h("p", { class: "muted" }, `${others} ${notClose || jobs.length ? "more " : ""}${others === 1 ? "isn't" : "aren't"} on the map, by your search, group, filters or Jobs in hand.`) : null];
}

function outlookSide(towns) {
  if (mapTowns) return mapSide(towns, "");
  if (outlookPicking || !outlookWork()) return outlookAsk();
  if (outlookState) return outlookPanel(outlookState, towns);
  if (outlookOver === "pay" && outlook.pay.needs) return h("p", { class: "muted" }, outlook.pay.needs, " ", inWords("Open Where you'll work", () => showTab(outlook.pay.tab)));
  return outlook.sources[outlookOver] ? outlookList() : h("p", { class: "muted" }, "There are no figures to shade by. The line under the map says why.");
}

// ---- On the map ----

// What a state is drawn as: its class, its number, and what a pointer over it is told. Null while there's nothing to shade by.
function outlookShade() {
  if (!outlookWork() || !outlook.sources[outlookOver]) return null;
  return (abbr) => {
    const { band, says } = outlookOf(abbr);
    return { cls: `s${band || 0}`, band, says: `${outlook.names[abbr]}: ${lowerFirst(says || "No figure to go by")}`, press: () => outlookGo(abbr) };
  };
}

function outlookLegend() {
  const { years } = outlook.sources[outlookOver];
  const middle = outlookWork().middle;
  const paid = outlookOver === "pay" && outlookWork().pay;
  const title = paid ? `What the pay is worth ${outlook.pay.whole_state ? `at ${outlook.pay.home}'s average prices` : `in ${outlook.pay.home}`}${paid.home ? `, against ${outlookMoney(paid.home)} there` : ""}` : outlookOver === "later" ? `Change in jobs, ${outlookYears(years)}, against the middle state's${middle === null ? "" : ` (${outlookSigned(middle)})`}` : `Jobs in this work in ${years[0]}, against the US share`;
  const key = (n, says) => h("li", {}, h("span", { class: `shade s${n}`, "aria-hidden": "true" }, n ? String(n) : ""), says);
  return h("div", { class: "outlook-legend" }, h("strong", {}, title), h("ul", {}, outlook.bands[outlookOver].map((says, at) => key(at + 1, says)), key(0, "No figure to go by")));
}

function outlookSources() {
  const { later: source, pay } = outlook.sources;
  const link = (url, words) => (safeHref(url) ? h("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, words) : words);
  const failed = [["the states' figures", outlook.failed.work, source], ["what the work pays, or the prices to scale it by", outlook.failed.pay, pay]].filter(([, why]) => why);
  return h("div", { class: "outlook-from muted" },
    failed.map(([what, why, held]) => h("p", { class: "alert" }, `Couldn't get ${what}${held ? " anew, so these are the last ones read" : ""}. ${why} `)),
    failed.length ? h("button", { class: "btn small", type: "button", id: "outlook-again", disabled: outlookOut, onclick: () => loadOutlook(true) }, outlookOut ? "Trying…" : "Try again") : null,
    source ? h("p", {}, "From ", link(source.url, "each state's own projections"), `, ${outlookYears(source.years)}, the newest there are. Now is jobs that existed in ${source.years[0]}, not openings. `,
      "States count in their own ways, so small differences mean little, and cities can differ widely from their state. ") : null,
    pay ? h("p", {}, "Pay is the average in each metro area from the ", link(pay.url, "Labor Department's wage files"), ` for ${pay.period}, which are the newest and come from a survey of the year before. It's base pay, and someone senior earns more than the average in either place. `,
      `What it's worth is after taxes and prices, for ${outlook.pay.for || "a single person who rents"}. `, inWords("Change that under Relocation", () => showTab("settings/relocation"))) : null,
    pay && outlook.pay.missed ? h("p", {}, `${outlook.pay.missed} `, inWords("Open Where you'll work", () => showTab("profile/where"))) : null,
    pay && outlookWork() && (outlookWork().pay || {}).home_level ? h("p", {}, "There's no figure for your own metro area alone, so home's is for a wider one, and everything here is set against that.") : null,
    outlookOver === "pay" && pay ? h("p", {}, "About the same is within 5% of home. Much more or much less is past 15%.") : outlookOver === "now" && source ? h("p", {}, "About the US share is from 0.8 to 1.25 times it. Much more common is past 1.5 times, and much less is under half.")
      : source ? h("p", {}, "About the middle is within 3 points of the middle state's change. Far ahead or behind is past 8.") : null,
    outlook.gone.length ? h("p", {}, `${listed(outlook.gone)} in your settings isn't on the list of occupations any more.`) : null);
}

// The controls over the picture that only this view has.
function outlookBar() {
  if (!outlook || !outlookWork()) return [];
  const over = (id, label) => h("button", { type: "button", "aria-pressed": String(id === outlookOver), onclick: () => { outlookOver = id; radarKeep({ shade: id }); renderRadar(); } }, label);
  const work = h("select", { id: "outlook-work", "aria-label": "Which work to shade by" }, outlook.occupations.map((one) => h("option", { value: one.code }, one.title)));
  work.value = outlookWork().code;
  work.addEventListener("change", () => { outlookShow(work.value); renderRadar(); });
  return [h("div", { class: "prospect-lens", role: "group", "aria-label": "What to shade by" }, over("now", "Now"), over("later", "Long term"), over("pay", "Pay")),
    h("span", { class: "outlook-work" }, outlook.occupations.length > 1 ? work : h("span", {}, outlookWork().title),
      h("button", { class: "btn small", type: "button", id: "outlook-change", "aria-label": "Change your work", onclick: () => {
        outlookPicking = true;
        mapTowns = null;
        renderRadar();
        document.querySelector("#radar-map .outlook-ask button").focus();
      } }, "Change"))];
}

// Whether there's something to draw yet: what to say instead, or "" once there is.
function outlookWaits() {
  if (outlook && outlook.us === false) return ["The outlook covers the United States only, and Area for the Industries tab names another country."];
  if (outlook) return null;
  if (outlookFailed) return [`${outlookFailed} `, h("button", { class: "linkish", type: "button", onclick: () => loadOutlook() }, "Try again")];
  if (!outlookOut) loadOutlook();
  return ["Getting each state's figures. The first time takes a minute or so."];
}
