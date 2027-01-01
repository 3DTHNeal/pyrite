"use strict";
// Prospects by place: the groups at the head of the page, and the limits each keeps for itself, so a list that misses
// nothing near home sits beside a strict one of jobs you'd move for. app.js draws the table (renderRadar) from what this
// says is in each group, and map.js the map.
//
// Loads before app.js, and uses its helpers once the page is up.

// In the order they're listed, by the server's word for where a job is. `means` is for its button, and for a group with none.
const PROSPECT_GROUPS = [
  { id: "local", name: "In your area", more: "in your area", miles: true, means: "In a place you listed, or within your miles of home, as Where you'll work has them" },
  { id: "elsewhere", name: "Would mean a move", more: "that would mean a move", miles: true, means: "On-site somewhere else, kept for a preferred city or industry, or because you'd relocate" },
  { id: "remote", name: "Remote", more: "remote", means: "Done from home, wherever that is" },
  { id: "unknown", name: "Place unclear", more: "with no clear place", means: "The posting doesn't say where, or names a town that could be in several states" },
];
const groupNamed = (id) => PROSPECT_GROUPS.find((group) => group.id === id);
// A job with no word for its place, as an old one may have, is as unclear as one that says so.
const groupOf = (job) => (groupNamed(job.location_kind) ? job.location_kind : "unknown");

// The limits a group keeps for itself, by the box that sets each.
const GROUP_LIMITS = ["radar-min-score", "radar-min-priority", "radar-min-pay", "radar-max-miles"];
const hasLimit = (group, id) => id !== "radar-max-miles" || Boolean(group.miles);
const noLimits = () => Object.fromEntries(PROSPECT_GROUPS.map((group) => [group.id, {}]));

let prospectGroup = "";  // The group on show, or "" for all of them.
let groupLimits = noLimits();  // What each group's limits say, as typed, by group and box.
let closeOnly = true;  // Whether Would mean a move lists its close matches alone.
let prospectsAside = null;  // What you were searching for, while a link from To do has your own filters set aside for its look.

// ---- What this browser keeps ----

let radarMemory = null;  // What's kept, once this browser won't store it, for as long as the page is open.

function radarKept() {
  if (radarMemory) return radarMemory;
  try {
    const kept = JSON.parse(localStorage.getItem(RADAR_STORE) || "{}");
    return kept && typeof kept === "object" && !Array.isArray(kept) ? kept : {};
  } catch (err) {
    return {};
  }
}

// Storage can be switched off, so a failed write only means the filters won't be remembered past this page. With your own
// filters set aside, what you set is for that look alone: only the order it's in is kept.
function radarKeep(change) {
  if (prospectsAside !== null && !("radar-sort" in change)) return;
  const was = radarKept();
  // Limits from before there were groups go to every group, and the place filter is the group, whatever is kept first.
  const kept = { ...was, limits: limitsKept(was), group: groupKept(was), ...change };
  [...GROUP_LIMITS, "radar-place"].forEach((id) => { delete kept[id]; });
  try {
    localStorage.setItem(RADAR_STORE, JSON.stringify(kept));
  } catch (err) {
    radarMemory = kept;
  }
}

function groupKept(kept) {
  const group = "group" in kept ? kept.group : kept["radar-place"];
  return groupNamed(group) ? group : "";
}

// The limits kept, by group. One set before there were groups held everywhere, so it goes to each that has it.
function limitsKept(kept) {
  const found = noLimits();
  const from = kept.limits && typeof kept.limits === "object" ? kept.limits : null;
  for (const group of PROSPECT_GROUPS) {
    const own = from ? from[group.id] || {} : kept;
    for (const id of GROUP_LIMITS) if (hasLimit(group, id) && typeof own[id] === "string" && own[id].trim()) found[group.id][id] = own[id];
  }
  return found;
}

function restoreProspects() {
  const kept = radarKept();
  prospectGroup = groupKept(kept);
  groupLimits = limitsKept(kept);
  closeOnly = kept.closeOnly !== false;
  prospectsAside = null;
  prospectsOn = ["map", ON_OUTLOOK].includes(kept.view) ? kept.view : "list";
  outlookOver = ["later", "pay"].includes(kept.shade) ? kept.shade : "now";
  sizedBy = "";
  fillLimitBoxes();
}

// ---- Moving between groups ----

// The boxes in the Filters fold show the limits of the group on show, and only those it can have.
function fillLimitBoxes() {
  const group = groupNamed(prospectGroup);
  const own = groupLimits[prospectGroup] || {};
  for (const id of GROUP_LIMITS) {
    $(id).value = own[id] || "";
    $(id).closest("label").hidden = !group || !hasLimit(group, id);
  }
  $("radar-close").checked = closeOnly;
  $("radar-by-group").hidden = Boolean(group);
  nameClear();
}

// Clear takes off what's in the fold, which in All is only what the groups share, so there it says so.
function nameClear() {
  $("radar-limits-clear").textContent = prospectGroup ? "Clear" : radarNarrow.matches ? "Clear these" : "Clear hidden places";
}

function pickGroup(id) {
  prospectGroup = groupNamed(id) ? id : "";
  radarOut = false;
  radarKeep({ group: prospectGroup });
  mapLeft();
  fillLimitBoxes();
  renderRadar();
}

// A box of the group's own, typed in.
function limitTyped(id) {
  if (!prospectGroup) return;
  groupLimits[prospectGroup] = { ...groupLimits[prospectGroup], [id]: $(id).value };
  keepLimit(prospectGroup, id);
  renderRadar();
}

// One box at a time, so another tab's limits aren't written over.
function keepLimit(group, id) {
  const limits = limitsKept(radarKept());
  limits[group][id] = groupLimits[group][id] || "";
  radarKeep({ limits });
}

function setCloseOnly(on) {
  closeOnly = on;
  radarKeep({ closeOnly: on });
  fillLimitBoxes();
  renderRadar();
}

// ---- What's in each group ----

// Whether the server has said which jobs are close matches. Until it does, there's no such limit to set.
const judgesMoves = () => state.jobs.some((job) => job.status === "new" && job.move);

function groupLimitsOf(group) {
  const own = groupLimits[group.id];
  const pay = payFigure(own["radar-min-pay"] || "");
  const miles = asWhole(own["radar-max-miles"] || "");
  return { score: asWhole(own["radar-min-score"] || ""), priority: asWhole(own["radar-min-priority"] || ""), pay: Number.isNaN(pay) ? null : pay,
    miles: miles !== null && miles > 0 ? miles : null, close: group.id === "elsewhere" && closeOnly && prospectsAside === null && judgesMoves(), places: [] };
}

// Each group with its jobs: `all` it has, `fits` what the shared filters leave of them, and of those the ones its limits
// let through, `rows`, and hide, `out`, with `why` for each by number. `keeps` is the shared filters.
function prospectGroups(prospects, keeps, places, sort) {
  const by = new Map(PROSPECT_GROUPS.map((group) => [group.id, []]));
  prospects.forEach((job) => by.get(groupOf(job)).push(job));
  return PROSPECT_GROUPS.map((group) => {
    const all = by.get(group.id);
    const limits = { ...groupLimitsOf(group), places };
    const fits = all.filter(keeps).sort(sort);
    const why = new Map(fits.map((job) => [job.id, limitReasons(job, limits)]));
    return { ...group, all, fits, limits, why, rows: fits.filter((job) => !why.get(job.id).length), out: fits.filter((job) => why.get(job.id).length) };
  });
}

// Why a job you'd move for isn't a close match, as limitReasons() gives each reason. The server says why (job.move).
function moveReasons(job) {
  if (!job.move || job.move.close) return [];
  const against = job.move.against || [];
  return against.length ? against : [{ label: "Not a close match", detail: "It matches less of what you asked for than the close ones do." }];
}

const EMPLOYER_SAYS = { helps: "Offers help with a move.", local_only: "Wants people who live there already.", silent: "Doesn't say if it helps with a move." };
// The line under a far job's title: what makes it a close match, and what its posting says of moving.
function moveLine(job) {
  if (!job.move) return null;
  const { close, why = [], employer } = job.move;
  // A close match's own reasons say so when its employer helps.
  const says = employer && !(close && why.length && employer.says === "helps") && EMPLOYER_SAYS[employer.says];
  const words = [close ? `Close match${why.length ? `: ${why.join(", ")}` : ""}.` : "", says || ""].filter(Boolean).join(" ");
  return words ? h("span", { class: "move-line", title: (employer && employer.quote && `“${employer.quote}”`) || null }, words) : null;
}

// ---- Drawing ----

// Every job of a group, or every job there is, once something the server says of them has changed under the page.
const prospectsAnew = () => { fillLimitBoxes(); renderRadar(); };

function renderGroups(groups) {
  const total = groups.reduce((sum, group) => sum + group.rows.length, 0);
  const lenses = [{ id: "", name: "All", means: "Every group, one under another", count: total }, ...groups.map((group) => ({ ...group, count: group.rows.length }))];
  fill($("radar-groups"), lenses.map((lens) => h("button", { type: "button", "aria-pressed": String(lens.id === prospectGroup), title: lens.means, onclick: () => pickGroup(lens.id) },
    lens.name, " ", h("span", { class: "count" }, lens.count))));
  const box = $("radar-group");
  fill(box, lenses.map((lens) => h("option", { value: lens.id }, `${lens.name} (${lens.count})`)));
  box.value = prospectGroup;
  const named = groupNamed(prospectGroup);
  $("radar-limits-for").textContent = named ? ` for ${named.name}` : "";
  $("radar-close-label").hidden = prospectGroup !== "elsewhere" || prospectsAside !== null || !judgesMoves();
}

// One filter that's on and has no box in view, with a press to take it off. Focus goes on to the next, or to the fold.
// `whose` is the group it's under in All, where several may have the same one.
function chip(label, off, whose = "") {
  return h("button", { class: "limit-chip", type: "button", title: "Take this filter off", "aria-label": `${label}${whose ? ` for ${whose}` : ""}: take this filter off`, onclick: (e) => {
    const all = [...document.querySelectorAll("#view-radar .limit-chip")];
    const at = all.indexOf(e.currentTarget);
    off();
    const left = [...document.querySelectorAll("#view-radar .limit-chip")];
    (left[Math.min(at, left.length - 1)] || $("radar-limits").querySelector("summary")).focus();
  } }, label);
}

const limitsOn = (group) => group.limits.close || Object.values(LIMIT_SAID).some((id) => group.limits[id] !== null);
const LIMIT_SAID = { "radar-min-score": "score", "radar-min-priority": "priority", "radar-min-pay": "pay", "radar-max-miles": "miles" };
function limitChips(group) {
  const { limits } = group;
  const whose = prospectGroup ? "" : group.name;
  const said = { score: `Score ${limits.score}+`, priority: `Priority ${limits.priority}+`, pay: `Pay ${limits.pay === null ? "" : briefPay(limits.pay)}+`, miles: `Within ${limits.miles} mi` };
  const off = (id) => () => {
    delete groupLimits[group.id][id];
    keepLimit(group.id, id);
    fillLimitBoxes();
    renderRadar();
  };
  return [...GROUP_LIMITS.filter((id) => limits[LIMIT_SAID[id]] !== null).map((id) => chip(said[LIMIT_SAID[id]], off(id), whose)),
    limits.close ? chip("Close matches only", () => setCloseOnly(false), whose) : null].filter(Boolean);
}

// The heading over a group in All: its name and how many, the limits it has on, and the way to set them.
function groupHead(group, columns) {
  const hidden = group.out.length;
  return h("tr", { class: "place-head" }, h("th", { colspan: columns, scope: "rowgroup" }, h("div", {},
    h("h3", {}, group.name), h("span", { class: "muted" }, `${radarOut ? hidden : group.rows.length}${hidden && !radarOut ? `, ${hidden} more filtered out` : ""}`),
    limitChips(group),
    h("button", { class: "btn small", type: "button", "aria-label": `Filters for ${group.name}`, onclick: () => {
      pickGroup(group.id);
      $("radar-limits").open = true;
      $("radar-limits").querySelector("summary").focus();
    } }, "Filters"))));
}

// What a group with nothing to list says.
function groupEmpty(group) {
  if (group.id === "elsewhere" && group.limits.close && group.out.length) {
    return `No close matches now. ${plural(group.out.length, "other")} would mean a move.`;
  }
  if (group.out.length) return "Your filters hide every posting here.";
  return group.all.length ? "No prospects match." : `Nothing here now. ${group.means}.`;
}

// ---- The far jobs past Prospects ----

// Claude judges a job as it leaves Prospects, so the best far ones are soon somewhere else. This says how many and where.
function renderInHand() {
  const box = $("radar-in-hand");
  const jobs = prospectGroup === "elsewhere" && state.jobs.some((job) => job.status === "new") ? state.jobs.filter((job) => groupOf(job) === "elsewhere" && !job.applied_at && ["shortlisted", "needs_fix", "ready"].includes(job.status)) : [];
  box.hidden = !jobs.length;
  if (!jobs.length) return;
  const ready = jobs.filter((job) => job.status === "ready").length;
  const where = [jobs.length - ready ? `${jobs.length - ready} being tailored` : "", ready ? `${ready} ready to send` : ""].filter(Boolean);
  const ids = jobs.map((job) => job.id);
  fill(box, h("summary", {}, `${jobs.length} more in hand: ${where.join(", ")}`),
    h("ul", {}, jobs.sort((a, b) => b.rank - a.rank).map((job) => h("li", {}, h("button", { class: "linkish", type: "button", onclick: () => openJob(job.id, ids) }, `${job.company}: ${job.title}`),
      h("span", { class: "muted" }, ` ${[job.fit ? `Claude says ${job.fit === "stretch" ? "a stretch" : `${job.fit} fit`}` : "", shortPlace(job.location, job.near_place)].filter(Boolean).join(" · ")}`)))));
}
