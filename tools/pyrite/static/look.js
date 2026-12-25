"use strict";
// The new look for Profile, Settings and Sources, off until you turn it on under Settings › Dashboard › New look. The
// choice is this browser's own, so it's kept here and in no file. This runs in the page's head, before anything is
// drawn, and look.css applies only while it's on. Off, nothing below is called but lookPanel(), the switch. On, the
// pages are drawn as they always are, then rearranged: every control is the one today's look has, moved and never remade.

const LOOK_KEY = "pyrite-look";
const lookSaved = () => {
  try { return localStorage.getItem(LOOK_KEY) === "new"; } catch (err) { return false; }
};
// As the page loaded. The switch loads it again, so one page is never drawn half in each.
const lookOn = lookSaved();
if (lookOn) document.documentElement.dataset.look = "new";

function lookPanel() {
  const box = h("input", { type: "checkbox", checked: lookSaved() });
  const said = h("p", { class: "error", role: "alert" });
  box.addEventListener("change", () => {
    try {
      if (box.checked) localStorage.setItem(LOOK_KEY, "new");
      else localStorage.removeItem(LOOK_KEY);
    } catch (err) {
      box.checked = lookOn;
      said.textContent = "This browser isn't keeping settings for Pyrite, so the look can't change.";
      return;
    }
    location.reload();
  });
  return h("div", { class: "panel new-look" }, h("h2", {}, "New look"),
    h("label", { class: "check" }, box, h("span", {}, "Use the new look (preview)",
      h("span", { class: "muted hint" }, "A new layout for Profile, Settings and Sources, with everything they have now, while it's being tried out. It changes this browser only and none of your files."))),
    said);
}

// ---- Squares ----
// How many asks one square stands for, the same for every role type so they can be compared: one each until the
// longest would pass 100 squares, then a round number.
const LOOK_SQUARES = 100;
const lookAsks = (track) => {
  const of = { two: 0, one: 0, none: 0 };
  for (const ask of track.asks) of[ask.facts > 1 ? "two" : ask.facts ? "one" : "none"] += ask.postings;
  return of;
};
function lookUnit(tracks) {
  // Three over, since each kind keeps a square however few it has.
  const most = Math.max(0, ...tracks.map((track) => { const of = lookAsks(track); return of.two + of.one + of.none; }));
  for (let ten = 1; ; ten *= 10) {
    for (const step of [1, 2, 5]) if (most <= LOOK_SQUARES || most / (step * ten) <= LOOK_SQUARES - 3) return step * ten;
  }
}
// How many squares of each kind. One with any at all has a square, so a gap is never rounded away.
function lookSquares(track, unit) {
  return Object.fromEntries(Object.entries(lookAsks(track)).map(([kind, asks]) => [kind, asks ? Math.max(1, Math.round(asks / unit)) : 0]));
}

// ---- The overview ----

const LOOK_NAMED = 6;  // How many thin terms a role type names, before it says how many more.
const LOOK_SAVES = 3;

function lookCoverage() {
  const found = profileData.coverage || { tracks: [] };
  const tracks = found.tracks.filter((track) => track.asks.length);
  if (!tracks.length) return null;
  const unit = lookUnit(tracks);
  const squares = (track) => {
    const of = lookAsks(track);
    return h("div", { class: "look-squares", role: "img",
      "aria-label": `${of.two} asks with two facts or more, ${of.one} with one, ${of.none} with none` },
    Object.entries(lookSquares(track, unit)).flatMap(([kind, count]) => Array.from({ length: count }, () => h("i", { class: kind }))));
  };
  const named = (label, asks) => (asks.length ? h("p", {}, h("b", {}, `${label}: `),
    asks.slice(0, LOOK_NAMED).map((ask) => ask.term).join(", "), asks.length > LOOK_NAMED ? ` and ${asks.length - LOOK_NAMED} more` : "") : null);
  const key = (kind, text) => h("span", {}, h("i", { class: kind }), text);
  const quiet = found.tracks.filter((track) => !track.asks.length).map((track) => track.track);
  return h("section", { class: "panel look-assay", "aria-label": "What your facts back" },
    h("div", { class: "look-assay-head" }, h("h2", {}, "What your facts back"),
      h("p", { class: "look-key" }, key("two", "2 facts or more"), key("one", "1 fact"), key("none", "none"),
        h("span", {}, `One square is ${unit === 1 ? "an ask" : `${unit.toLocaleString()} asks`}, last ${found.recent_days} days`))),
    tracks.map((track) => h("div", { class: "look-assay-row" },
      h("div", {}, h("b", {}, track.track), h("small", {}, profileCount(track.postings, "posting"))),
      squares(track),
      h("span", { class: `look-share${track.pct < 50 ? " low" : ""}`, title: "Asks your bank has two facts or more for" }, `${track.pct}%`),
      h("div", { class: "look-thin" }, named("No fact", track.asks.filter((ask) => !ask.facts)), named("One fact", track.asks.filter((ask) => ask.facts === 1))))),
    quiet.length ? h("p", { class: "look-quiet" }, `No skills asked for in that time: ${quiet.join(", ")}.`) : null);
}

function lookSaves(history) {
  const saves = profileSaves(profileData.history || []);
  return h("section", { class: "panel look-saves", "aria-label": "Last saves" }, h("h2", {}, "Last saves"),
    saves.length ? h("ol", {}, saves.slice(0, LOOK_SAVES).map((save) => h("li", {}, h("time", { datetime: save.at }, profileWhen(save.at)), h("span", {}, save.reason))))
      : h("p", { class: "muted" }, "No saves yet. Every save keeps the files as they were before it."),
    saves.length ? h("button", { class: "btn small look-more", type: "button", onclick: () => {
      const head = history.querySelector("h2");
      head.tabIndex = -1;
      history.scrollIntoView({ block: "start" });
      head.focus({ preventScroll: true });
    } }, "See or put back a save") : null);
}

// Profile's overview once setup is done: what the facts back, with what needs you beside it, over the sections.
function lookHub(needs, cards, history) {
  const coverage = lookCoverage();
  return [h("div", { class: `look-top${coverage ? "" : " alone"}` }, coverage, h("div", { class: "look-side" }, needs, lookSaves(history))),
    ...cards, (profileData.history || []).length ? history : null];
}

// ---- Rows that open ----

// `el` with everything but its row hidden until its Edit button is pressed. `kept` is where whether it's open is
// remembered, by `key`, so a redraw leaves it as it was.
const lookFolds = new WeakMap();
const lookKept = new WeakMap();
function lookFold(el, row, name, key, open) {
  const edit = h("button", { class: "btn small look-edit", type: "button" });
  const set = (on) => {
    lookKept.set(key, on);
    el.classList.toggle("look-shut", !on);
    edit.setAttribute("aria-expanded", String(on));
    fill(edit, on ? "Close" : "Edit", h("span", { class: "visually-hidden" }, ` ${name()}`));
  };
  edit.addEventListener("click", () => set(el.classList.contains("look-shut")));
  row.append(edit);
  el.classList.add("look-fold");
  set(lookKept.has(key) ? lookKept.get(key) : open);
  lookFolds.set(el, set);
}

// Opens whatever `el` is folded away in, such as a box a refused save sends you to.
function lookOpen(el) {
  for (let fold = el.closest(".look-shut"); fold; fold = fold.closest(".look-shut")) lookFolds.get(fold)(true);
}

// A role type on Roles you want, as a numbered row with what it takes in a few words.
function lookRole(card, track) {
  const row = card.querySelector(".row");
  const said = h("span", { class: "look-said" });
  const describe = () => {
    const what = [track.titles.length ? profileCount(track.titles.length, "title") : "", track.patterns.length ? profileCount(track.patterns.length, "pattern") : ""].filter(Boolean);
    const industries = track.industries.length ? track.industries.join(", ") : "any industry";
    said.textContent = [what.join(", ") || "no job titles yet", track.needs_level ? "senior titles" : "any level", ...(track.local_only ? ["only in my area"] : []), industries].join(" · ");
  };
  describe();
  // What's inside changes the role type first, then these run.
  for (const event of ["click", "change", "keyup"]) card.addEventListener(event, describe);
  card.classList.add("look-role");
  row.querySelector(".spacer").replaceWith(said);
  lookFold(card, row, () => track.name.trim() || "this role type", track, track.index === null);
  return card;
}

// A part of a section with its heading as the row, and what it holds now beside it.
function lookPart(part, said) {
  const head = part.querySelector(".profile-sub");
  const now = h("span", { class: "look-said" });
  const row = h("div", { class: "row look-bar" });
  head.replaceWith(row);
  row.append(head, now);
  // Only a change is written, since the observer below watches this too.
  const describe = () => { if (now.textContent !== said()) now.textContent = said(); };
  new MutationObserver(describe).observe(part, { subtree: true, childList: true, attributes: true, attributeFilter: ["class"] });
  part.addEventListener("change", describe);
  setTimeout(describe, 0);  // Once the section has drawn what's in it.
  const memo = profileMemo;
  memo.look = memo.look || {};
  lookFold(part, row, () => head.textContent, memo.look[head.textContent] = memo.look[head.textContent] || {}, false);
}

const lookFew = (names, none) => (names.length > 4 ? `${names.slice(0, 3).join(", ")} and ${names.length - 3} more` : names.join(", ") || none);

// A Profile section, as its editor drew it: `drawn.main` and `drawn.aside`.
function lookStep(step, drawn) {
  if (step.id !== "roles") return;
  const part = (name) => drawn.main.querySelector(`:scope > section[aria-label="${name}"]`);
  const skills = part("Skills you'd like to use"), never = part("Never these titles"), title = part("Try a title");
  if (skills) lookPart(skills, () => lookFew([...skills.querySelectorAll(".profile-chip > span")].map((el) => el.textContent), "None yet"));
  if (never) lookPart(never, () => lookFew([...never.querySelectorAll("label:has(input:checked)")].map((el) => el.textContent.trim()), "None ticked"));
  if (title) drawn.aside = [title, drawn.aside];
}

// ---- Settings ----

const LOOK_GROUPS = [["Runs", ["claude", "mail", "run"]], ["Ranking", ["ranking", "dealbreakers", "relocation"]], ["Pages", ["dashboard", "work_search"]]];

// The sections listed in groups, each one's name over it, and each panel as a row: what it's for, then its controls.
function lookSettings(root) {
  const nav = root.querySelector(".subnav");
  if (!nav) return;
  const buttons = new Map([...nav.children].map((button) => [button.dataset.section, button]));
  for (const [name, ids] of LOOK_GROUPS) {
    const here = ids.filter((id) => buttons.has(id)).map((id) => buttons.get(id));
    if (here.length) nav.append(h("p", { class: "look-group" }, name), ...here);
    ids.forEach((id) => buttons.delete(id));
  }
  nav.append(...buttons.values());  // One added since goes last, rather than nowhere.
  for (const section of root.querySelectorAll(".settings-section")) {
    const button = nav.querySelector(`[data-section="${section.dataset.section}"]`);
    section.prepend(h("h2", { class: "look-title" }, button.textContent));
    for (const panel of section.querySelectorAll(".panel")) {
      const [head, ...rest] = panel.children;
      if (!head || head.tagName !== "H2") continue;
      const why = h("div", { class: "look-why" });
      const controls = h("div", { class: "look-controls" });
      panel.append(why, controls);
      why.append(head);
      let telling = true;
      for (const el of rest) {
        telling = telling && el.matches("p.muted");
        (telling ? why : controls).append(el);
      }
      panel.classList.add("look-row");
    }
  }
}

// ---- Sources ----

const LOOK_LEFT_OUT = [["title", "By title"], ["location", "By place"], ["score", "By score"]];

// What each board's check read, what each filter left out, and what's kept, in columns. `rows` are the table's, in order.
function lookSources(rows) {
  const table = $("sources");
  const counted = (row) => !row.unread && !row.last_error && row.left_out_by;
  const others = (row) => row.left_out - LOOK_LEFT_OUT.reduce((sum, [reason]) => sum + (row.left_out_by[reason] || 0), 0);
  const other = rows.some((row) => counted(row) && others(row));
  const names = [...LOOK_LEFT_OUT.map(([, name]) => name), ...(other ? ["Other"] : []), "Kept"];
  const cell = (tag, name, said, more = "") => h(tag, { class: `num${more}`, "data-name": tag === "td" ? name : null }, said);
  const heads = table.querySelector("thead tr").children;
  heads[3].replaceWith(cell("th", "", "Read"), ...names.map((name) => cell("th", "", name)));
  [...table.querySelectorAll("tbody tr")].forEach((tr, at) => {
    const row = rows[at];
    const figure = (n) => (n ? n.toLocaleString() : "·");
    const kept = row.last_count - row.left_out;
    const said = counted(row) ? [...LOOK_LEFT_OUT.map(([reason]) => figure(row.left_out_by[reason])), ...(other ? [figure(others(row))] : []), kept.toLocaleString()] : names.map(() => "");
    if (counted(row) && others(row)) tr.title = `Left out ${row.left_out_why}.`;
    tr.children[3].replaceWith(cell("td", "Read", row.unread ? "" : row.last_count.toLocaleString()),
      ...names.map((name, i) => cell("td", name, said[i], name === "Kept" ? ` look-kept${kept || !counted(row) ? "" : " none"}` : "")));
  });
  const read = rows.filter((row) => !row.unread);
  if (!read.length) return;
  const kept = rows.filter(counted);
  const sum = (of) => kept.reduce((total, row) => total + of(row), 0).toLocaleString();
  const stat = (n, text) => h("span", { class: "stat" }, h("b", {}, n), ` ${text}`);
  $("source-summary").classList.add("stat-line");
  fill($("source-summary"), stat(read.filter((row) => !row.last_error).length, `of ${read.length} working`),
    rows.length > read.length ? stat(rows.length - read.length, "not read yet") : null,
    kept.length ? [stat(sum((row) => row.last_count), "postings read"), stat(sum((row) => row.last_count - row.left_out), "kept by your filters")] : null);
}
