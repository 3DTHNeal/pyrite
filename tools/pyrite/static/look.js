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
    // With edits not saved the browser asks before it loads the page again. Still here a moment later, you chose to
    // stay, so the choice goes back too rather than waiting for the next time the page loads.
    const asks = !window.dispatchEvent(new Event("beforeunload", { cancelable: true }));
    location.reload();
    if (asks) {
      setTimeout(() => {
        box.checked = lookOn;
        try {
          if (lookOn) localStorage.setItem(LOOK_KEY, "new");
          else localStorage.removeItem(LOOK_KEY);
        } catch (err) { /* Then nothing was kept to put back. */ }
      }, 1000);
    }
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
      h("span", { class: `look-share${track.pct !== null && track.pct < 50 ? " low" : ""}`, title: "Asks your bank has two facts or more for" }, track.pct === null ? "" : `${track.pct}%`),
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
      head.scrollIntoView({ block: "center" });  // Clear of the top bar, whose height differs by window.
      head.focus({ preventScroll: true });
    } }, "See or put back a save") : null);
}

// Profile's overview once setup is done: what the facts back, with what needs you beside it, over the sections. With
// more needing you than there are role types, the sections go up under those instead, so neither side stands empty.
function lookHub(needs, cards, history) {
  const coverage = lookCoverage();
  const beside = coverage && needs.querySelectorAll(".profile-need").length > coverage.querySelectorAll(".look-assay-row").length;
  return [h("div", { class: `look-top${coverage ? "" : " alone"}` }, coverage ? h("div", { class: "look-left" }, coverage, beside ? cards : null) : null,
    h("div", { class: "look-side" }, needs, lookSaves(history))),
  ...(beside ? [] : cards), (profileData.history || []).length ? history : null];
}

// ---- Rows that open ----

// `el` with everything but its row hidden until its Edit button is pressed. The row's `said` says what `describe` finds
// in it. Whether it's open is remembered by `key`, so a redraw leaves it as it was.
const lookFolds = new WeakMap();
const lookKept = new WeakMap();
function lookFold(el, row, said, describe, name, key, open) {
  const edit = h("button", { class: "btn small look-edit", type: "button" });
  const set = (on) => {
    lookKept.set(key, on);
    el.classList.toggle("look-shut", !on);
    edit.setAttribute("aria-expanded", String(on));
    fill(edit, on ? "Close" : "Edit", h("span", { class: "visually-hidden" }, ` ${name()}`));
  };
  // What's wrong inside is never folded away: it opens by itself when something new is, and stays yours to close.
  const wrong = () => [...el.querySelectorAll(".error")].map((e) => e.textContent).join("");
  let was = wrong();
  // Its row and its button's name follow what's in it, however that changed. Only a change is written, as this is watched.
  const follow = () => {
    const words = describe();
    if (said.textContent !== words) said.textContent = words;
    const called = edit.querySelector(".visually-hidden");
    if (called.textContent !== ` ${name()}`) called.textContent = ` ${name()}`;
    const now = wrong();
    if (now && now !== was) set(true);
    was = now;
  };
  new MutationObserver(follow).observe(el, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ["class"] });
  for (const event of ["input", "change", "click"]) el.addEventListener(event, follow);
  edit.addEventListener("click", () => set(el.classList.contains("look-shut")));
  row.append(edit);
  el.classList.add("look-fold");
  set(lookKept.has(key) ? lookKept.get(key) : open || Boolean(was));
  lookFolds.set(el, set);
  follow();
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
    return [what.join(", ") || "no job titles yet", track.needs_level ? "senior titles" : "any level", ...(track.local_only ? ["only in my area"] : []), industries].join(" · ");
  };
  card.classList.add("look-role");
  row.querySelector(".spacer").replaceWith(said);
  lookFold(card, row, said, describe, () => track.name.trim() || "this role type", track, track.index === null);
  return card;
}

// A part of a section with its heading as the row, and what it holds now beside it.
function lookPart(part, describe, open) {
  const head = part.querySelector(".profile-sub");
  const now = h("span", { class: "look-said" });
  const row = h("div", { class: "row look-bar" });
  head.replaceWith(row);
  row.append(head, now);
  const memo = profileMemo;
  memo.look = memo.look || {};
  lookFold(part, row, now, describe, () => head.textContent, memo.look[head.textContent] = memo.look[head.textContent] || {}, open);
}

const lookFew = (names, none) => (names.length > 4 ? `${names.slice(0, 3).join(", ")} and ${names.length - 3} more` : names.join(", ") || none);

// A Profile section, as its editor drew it: `drawn.main` and `drawn.aside`.
function lookStep(step, drawn) {
  if (step.id !== "roles") return;
  const part = (name) => drawn.main.querySelector(`:scope > section[aria-label="${name}"]`);
  const skills = part("Skills you'd like to use"), never = part("Never these titles"), title = part("Try a title");
  // With none yet it's open, so its box is in sight, as an empty role type's is.
  const has = () => [...skills.querySelectorAll(".profile-chip > span")].map((el) => el.textContent);
  if (skills) lookPart(skills, () => lookFew(has(), "None yet"), !has().length);
  if (never) lookPart(never, () => lookFew([...never.querySelectorAll("label:has(input:checked)")].map((el) => el.textContent.trim()), "None ticked"), false);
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
// Not "kept": one whose own page couldn't be read yet is neither left out nor on Prospects.
const LOOK_PASSED = "Not left out";

// What each board's check read, what each filter left out, and what none of them did, in columns. `rows` are the table's, in order.
function lookSources(rows) {
  const table = $("sources");
  const counted = (row) => !row.unread && !row.last_error && row.left_out_by;
  const others = (row) => row.left_out - LOOK_LEFT_OUT.reduce((sum, [reason]) => sum + (row.left_out_by[reason] || 0), 0);
  const passed = (row) => Math.max(0, row.last_count - row.left_out);
  const other = rows.some((row) => counted(row) && others(row));
  const names = [...LOOK_LEFT_OUT.map(([, name]) => name), ...(other ? ["Other"] : []), LOOK_PASSED];
  const cell = (tag, name, said, more = "") => h(tag, { class: `num${more}`, "data-name": tag === "td" ? name : null }, said);
  const heads = table.querySelector("thead tr").children;
  heads[3].replaceWith(cell("th", "", "Read"), ...names.map((name) => cell("th", "", name)));
  [...table.querySelectorAll("tbody tr")].forEach((tr, at) => {
    const row = rows[at];
    const figure = (n) => (n ? n.toLocaleString() : "·");
    const kept = passed(row);
    // The columns say it all, but for a board that's all left out, or a reason with no column of its own.
    if (counted(row) && kept && !others(row)) tr.querySelector(".left-out")?.classList.add("look-told");
    const said = counted(row) ? [...LOOK_LEFT_OUT.map(([reason]) => figure(row.left_out_by[reason])), ...(other ? [figure(others(row))] : []), kept.toLocaleString()] : names.map(() => "");
    tr.children[3].replaceWith(cell("td", "Read", row.unread ? "" : row.last_count.toLocaleString()),
      ...names.map((name, i) => cell("td", name, said[i], name === LOOK_PASSED ? ` look-kept${kept || !counted(row) ? "" : " none"}` : "")));
  });
  const read = rows.filter((row) => !row.unread);
  if (!read.length) return;
  const kept = rows.filter(counted);
  const sum = (of) => kept.reduce((total, row) => total + of(row), 0).toLocaleString();
  const stat = (n, text) => h("span", { class: "stat" }, h("b", {}, n), ` ${text}`);
  $("source-summary").classList.add("stat-line");
  fill($("source-summary"), stat(read.filter((row) => !row.last_error).length, `of ${read.length} working`),
    rows.length > read.length ? stat(rows.length - read.length, "not read yet") : null,
    kept.length ? [stat(sum((row) => row.last_count), "postings read"), stat(sum(passed), "not left out by your filters")] : null);
}
