"use strict";
// A page for each stage of the Pipeline. The board shows every stage side by side. Each stage under Pipeline in the
// rail opens a page of its own instead, laid out for what that stage asks of you, and the address names it, as
// #pipeline/ready. Each page is its own file in /static/stages/, a script that registers itself with stagePage() and a
// stylesheet of its own, and the server loads every one of them.
//
// Loads before app.js, so it uses app.js's helpers (h, fill, api, pill, stageIcon, openJob, refresh, toast and the
// rest) only once the page is up.

const stagePages = {};

// A stage's page. def.render(ctx) returns its content as a node or a list of nodes, drawn under the page's heading.
// def.lede(ctx), optional, is the line beside the heading: what this stage is and what to do with it, in a few words.
// def.actions(ctx), optional, gives buttons for the heading's right, such as a run that covers the whole stage.
// def.empty, optional, is what the page says when no job is at the stage; without it, render() is called anyway. As a
// function of ctx it may give "", which has render() draw the page all the same, such as Offer's after you take one.
//
// ctx.jobs are the jobs at the stage, in the server's order, and ctx.state the whole state. ctx.memo is the page's
// own object, kept while the page is open, for what you've folded, sorted or picked. ctx.redraw() draws it again.
function stagePage(slug, def) {
  stagePages[slug] = def;
}

// The page on show, by its column's slug, or "" while the board or another view is.
let stageAt = "";
const stageMemos = {};

const stageColumn = (slug) => COLUMNS.find((c) => c.slug === slug) || null;
const stageJobs = (column) => state.jobs.filter((j) => column.statuses.includes(j.status));

// Called by showTab with whatever follows "pipeline/" in the address. Returns the slug on show, or "" for the board.
function stageShow(slug) {
  stageAt = stageColumn(slug) && stagePages[slug] ? slug : "";
  if (stageAt) renderStage();
  return stageAt;
}

// A page is drawn again on every refresh, so a box being typed in waits for the next one rather than losing its text.
function typingIn(root) {
  const el = document.activeElement;
  return Boolean(el && root.contains(el) && /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) && el.type !== "checkbox");
}

let stageDrawn = "";  // The page last drawn, so a box left open on it doesn't hold the next one.
function renderStage(force = false) {
  const root = $("stage-page");
  if (!stageAt || !state || !root || $("view-stage").hidden) return;
  // A reason half typed, or its code, waits too, wherever focus is.
  if (!force && stageDrawn === stageAt && (typingIn(root) || root.querySelector(".reason-form"))) return;
  // The strip of stages stays where you scrolled it, and a stage you come to is in view on it.
  const strip = stageDrawn === stageAt ? root.querySelector(".stage-switcher") : null;
  const stripAt = strip && strip.scrollLeft;
  stageDrawn = stageAt;
  const column = stageColumn(stageAt);
  const def = stagePages[stageAt];
  const memo = stageMemos[stageAt] || (stageMemos[stageAt] = {});
  const ctx = { slug: stageAt, column, jobs: stageJobs(column), state, memo, redraw: () => renderStage(true) };
  const icon = STAGE_ICONS[column.statuses[0]];
  // Scrolling and focus stay where they were: a redraw is the same page with fresher numbers.
  const at = window.scrollY;
  const focused = stageFocusKey(root);
  const empty = !ctx.jobs.length && def.empty ? (typeof def.empty === "function" ? def.empty(ctx) : def.empty) : "";
  fill(root,
    h("div", { class: "view-head stage-head" },
      stageIcon(icon, 48, ctx.jobs.length ? "" : "faded"),
      h("div", { class: "stage-title" },
        h("p", { class: "stage-crumb" }, h("button", { class: "linkish", type: "button", onclick: () => showTab("pipeline") }, "Pipeline"), " ›"),
        h("h2", {}, column.title, h("span", { class: "column-count", title: `${plural(ctx.jobs.length, "job")} at this stage` }, ctx.jobs.length))),
      def.lede ? h("p", { class: "stage-lede" }, def.lede(ctx)) : null,
      def.actions ? h("div", { class: "row stage-actions" }, def.actions(ctx)) : null),
    stageSwitcher(),
    empty ? emptyState(icon, empty, "div", { tabindex: "-1" }) : def.render(ctx));
  const stages = root.querySelector(".stage-switcher");
  const shown = stages.querySelector("[aria-current]");
  stages.scrollLeft = strip ? stripAt : shown.offsetLeft - stages.offsetLeft - (stages.clientWidth - shown.offsetWidth) / 2;
  window.scrollTo(0, at);
  stageRefocus(root, focused);
}

// What had focus on the page: the job it belongs to, if it's inside something marked with one, its words, and which of
// the controls with those words it was, such as the third row's Update status. The same control in the redrawn page
// then takes it back, so J and K, and a Tab through a row's buttons, go on from where they were.
const stageJobOf = (el) => { const holder = el.closest("[data-job]"); return holder ? holder.dataset.job : null; };
const stageLike = (root, tag, text, job) => [...root.querySelectorAll(tag)].filter((el) => el.textContent.trim() === text && stageJobOf(el) === job);

function stageFocusKey(root) {
  const el = document.activeElement;
  if (!el || el === root || !root.contains(el)) return null;
  const key = { job: stageJobOf(el), tag: el.tagName, text: el.textContent.trim() };
  return { ...key, nth: stageLike(root, key.tag, key.text, key.job).indexOf(el) };
}

// The same control if it's still there, else the button that opens the same job, else nothing: the job may have left.
function stageRefocus(root, key) {
  if (!key) return;
  const like = stageLike(root, key.tag, key.text, key.job);
  const target = like[key.nth] || (key.job ? root.querySelector(`.stage-open[data-job="${key.job}"]`) : null);
  if (target) target.focus({ preventScroll: true });
}

// The other stages, for a narrow screen, where the rail has no room to list them.
function stageSwitcher() {
  return h("nav", { class: "stage-switcher", "aria-label": "Stages" }, COLUMNS.map((col) => {
    const count = stageJobs(col).length;
    return h("button", { type: "button", class: count ? "" : "none", "aria-current": col.slug === stageAt ? "page" : null,
      onclick: () => showTab(`pipeline/${col.slug}`) }, stageIcon(STAGE_ICONS[col.statuses[0]], 24), h("span", {}, col.title),
    h("span", { class: "rail-count" }, count.toLocaleString()));
  }));
}

// ---- What a page builds with ----

// A button that opens a job's panel. J and K walk these in the order the page shows them, and the panel's Previous and
// Next follow the same order. Tailor and Pass don't move on to the next job from here: the panel stays on this one.
function stageOpen(job, attrs = {}, ...children) {
  return h("button", { type: "button", ...attrs, class: `stage-open${attrs.class ? ` ${attrs.class}` : ""}`, "data-job": String(job.id),
    onclick: () => openJob(job.id, stageOrder()) }, ...children);
}

// The jobs the page shows, each once, in the order it shows them.
const stageOrder = () => [...new Set([...$("stage-page").querySelectorAll(".stage-open[data-job]")].map((el) => Number(el.dataset.job)))];

// A button that sends one action for a job, as the panel's buttons do, without opening it. `done` is what the toast
// says afterwards, and `ask` a question to confirm first, or a function that asks it and answers what to add to `body`, or
// null for no. The button is off until the page has what the press did, however often it's drawn meanwhile, or while `off`.
// `focus` is what to put focus on once the page is drawn again, since the button may be gone from under it, with `done`
// said to a screen reader as well as shown. It may be a function asked for it at the press, with the button, which may
// answer another that puts it there. `left` is called as soon as a move has taken the job off the page. One that moves
// the job offers Undo, as the panel's do (#877), and so does one given `undo`, which answers how from what the server
// answered, as `done` may too. Interview goes on to ask its day, in the job's panel.
function stageAct(job, label, body, { cls = "btn", done = "", ask = "", title = null, focus = "", left = null, askNote = "", off = false, undo = null } = {}) {
  const press = async (event) => {
    const at = event.currentTarget;
    const more = typeof ask === "function" ? await ask() : !ask || window.confirm(ask) ? {} : null;
    if (!more) return;
    const note = askNote ? window.prompt(askNote, "") : "";
    if (note === null) return;
    const moves = movesTo(job, body);
    const next = typeof focus === "function" ? focus(at) : focus;
    let refused = null;
    await pressOnce(job.id, body, async () => {
      let answer;
      try {
        answer = await jobAction(job.id, askNote ? { ...body, note: note.trim() } : { ...body, ...more }, job.status);
      } catch (err) {
        refused = err;
        return;
      }
      // Those on show stay off: the page isn't drawn while you type on it, and until it is it can't show what this did.
      pressButtons(job.id, body).forEach((button) => { button.off = true; });
      const said = (typeof done === "function" ? done(answer) : done) + (done ? replyStays(job, body) : "");
      // Said by announce() below where focus moves on.
      if (said) toast(said, moves ? () => undoMove(job.id) : undo ? undo(answer) : undefined, !next || asksRoundDay(body));
      if (left) left();
      if (asksRoundDay(body)) {
        await thenRefresh(async () => {
          await askRoundDay(job.id);
          return true;
        });
        return;
      }
      await refresh();
      if (next) {
        if (said) announce(said);
        if (typeof next === "function") next();
        else focusWhenDrawn(next);
      }
    });
    if (!refused) return;
    toast(refusedFor(job, refused.message));
    if (refused.status) await shownBehind(job);
  };
  return pressButton(h("button", { class: cls, type: "button", title, onclick: press }, label), job.id, body, off);
}

// After a refusal, which may be since the page was behind: where the job is now. The page isn't drawn while you type on it, so its
// buttons are told too, for one pressed again.
async function shownBehind(job) {
  await refresh();
  const now = state.jobs.find((j) => j.id === job.id);
  if (now) job.status = now.status;
}

// A Save of a page's own, for what's in the boxes of `fields`. It's off while it's out, and the boxes never are, so what's
// typed meanwhile stays unsaved. `then` runs once it's on file, up to the page having it. Answers whether it went through.
async function stageSave(job, button, fields, body, then = refresh) {
  if (button.disabled) return;
  button.disabled = true;
  let saved = false;
  await pressOnce(job.id, body, async () => {
    try {
      await saveDrafts(job.id, fields, () => jobAction(job.id, body, job.status));
    } catch (err) {
      toast(refusedFor(job, err.message));
      if (err.status === 409) await shownBehind(job);
      return;
    }
    saved = true;
    await then();
  });
  // Still the one on show, where the page isn't drawn under what you're typing. One that logged something waits for
  // something new in its boxes, which are empty again.
  button.disabled = saved && fields.every((field) => SENT_BOXES.test(field)) && !drafted(job.id, ...fields);
  if (button.disabled) fields.forEach((field) => draftBoxes(job.id, field).forEach((box) => box.addEventListener("input", () => { button.disabled = false; }, { once: true })));
}

// An application as a message names it: its employer, and its title too where you've sent more than one there (#877).
function stageNamed(job) {
  const at = (name) => name.trim().toLowerCase();
  const others = state.jobs.some((j) => j.id !== job.id && j.applied_at && at(j.company) === at(job.company));
  return others ? `${job.company} (${job.title})` : job.company;
}

// I applied, which freezes the folder as the record of what was sent, so it asks first, in the panel's own words.
function stageApplied(job, cls = "btn primary", left = null) {
  return stageAct(job, "I applied", appliedAction(job, ""), { cls, left, ask: () => askApplied(job), done: `Applied to ${stageNamed(job)}. The follow-up reminder is set.` });
}

// Tailor this one first, or Pass, with the toast and its Undo, as Prospects has them.
function stageTriage(job, action, label, cls = "btn", left = null) {
  return h("button", { class: cls, type: "button", onclick: () => triage(job, action, false, "", left) }, label);
}

// The next step: a line and a date of your own, which Follow up and Act now go by. What you type is kept with the
// job's panel's, so it's the same unsaved text in both until you save it in either. `extra` are buttons of the page's
// own to go after Save, such as a Cancel.
function stageNextStep(job, { placeholder = "e.g. Phone screen with the hiring manager", extra = [] } = {}) {
  const status = h("span", { class: "muted part-status", role: "status" });
  const text = h("input", { placeholder, "aria-label": `Next step for ${job.company}`, maxlength: String(LIMITS.nextStep) });
  keepDraft(job.id, "nextText", text, job.next_action || "");
  const day = h("input", { type: "date", "aria-label": `Next step date for ${job.company}` });
  keepDraft(job.id, "nextDate", day, job.next_action_date || "");
  sayUnsaved(status, job.id, { nextText: text, nextDate: day });
  const save = h("button", { class: "btn small", type: "button", onclick: () => stageSave(job, save, ["nextText", "nextDate"],
    { action: "next_action", text: text.value, date: day.value, was: () => nextStepBase(job.id, text, day) }) }, "Save");
  return h("div", { class: "stage-next" }, text, h("div", { class: "row" }, day, save, ...extra, status));
}

// A job's whole record, as its panel has it: the timeline, notes.md, the prep brief, Moving for it and the rest, which
// the state left out to stay small. Fetched again for each new state, and the page is drawn again when it comes. Until
// then the record from before stands in, so a refresh doesn't blank what the page showed. Null only the first time.
const stageDetailCache = new Map();

function stageDetail(job) {
  const kept = stageDetailCache.get(job.id);
  if (kept && kept.state === state) return kept.detail;
  const entry = { state, detail: kept ? kept.detail : null };
  stageDetailCache.set(job.id, entry);
  api(`/api/job/${job.id}`).then((detail) => {
    entry.detail = detail;
    if (stageDetailCache.get(job.id) === entry && stageAt) renderStage();
  }).catch(() => { /* The page shows what the state has. */ });
  return entry.detail;
}

// Whole days from today to a date, negative once it's past. Null without one.
function daysUntil(iso) {
  if (!iso) return null;
  const day = toDate(iso);
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  day.setHours(0, 0, 0, 0);
  return Math.round((day - today) / 86400000);
}

// A date as it's due: today, tomorrow, in 3 days, 2 days ago.
function dueText(iso) {
  const days = daysUntil(iso);
  if (days === null) return "";
  if (days === 0) return "today";
  if (days === 1) return "tomorrow";
  if (days === -1) return "yesterday";
  return days > 0 ? `in ${days} days` : `${-days} days ago`;
}

// A part of a page under a small heading, with an optional line saying what it holds.
function stageSection(title, hint, ...children) {
  return h("section", { class: "stage-section" }, h("h3", {}, title), hint ? h("p", { class: "muted stage-hint" }, hint) : null, ...children);
}
