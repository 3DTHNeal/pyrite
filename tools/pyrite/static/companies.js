"use strict";
// The Companies view: the employers interested in you and the ones you're interested in, in one list with one way to
// narrow it, and beside it what's new at the one you pick and what's been done there. A job's panel shows the same
// block about its own company, so either can be said wherever you are. What counts as interest is companies.py's.
//
// Loads before app.js, and uses its helpers once the page is up.

// A rejection that came with "keep applying": the job closes as any rejection does, and the company is logged as
// interested in you.
const ENCOURAGED_LABEL = "Rejected, but encouraged";
const ENCOURAGED_MEANS = "They said no to this one and asked you to keep applying. The job closes, and the company goes under Interested in you.";

const COMPANY_LENSES = [
  { id: "them", label: "Interested in you", has: (c) => c.they_want },
  { id: "you", label: "You're interested in", has: (c) => c.you_want },
  { id: "both", label: "Mutual", has: (c) => c.they_want && c.you_want },
  { id: "all", label: "All", has: () => true },
];
const byCompanyName = (a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: "base" });
const COMPANY_SORTS = {
  sent: (a, b) => b.sent - a.sent || b.new - a.new || byCompanyName(a, b),
  new: (a, b) => b.unseen - a.unseen || b.new - a.new || b.sent - a.sent || byCompanyName(a, b),
  last: (a, b) => (b.last || "").localeCompare(a.last || "") || b.sent - a.sent || byCompanyName(a, b),
  name: byCompanyName,
};
const COMPANIES_SHOWN = 100;  // Rows drawn before "Show all": a wide watch list brings hundreds of employers.
const COMPANY_JOBS_SHOWN = 10;  // Jobs in one part of a company's page before "Show all".

let companyLens = "";  // The list on show. Until you pick one, the first that has a company in it.
let companyLensPicked = false;
let companyAt = "";  // The key of the company you picked. Empty shows the first in the list.
let companyAsked = "";  // An address's word for a company, until the state that says which it is.
let companiesAll = false;  // Whether every row of a long list is drawn.
const companyOpened = new Set();  // The folds and long parts opened, by company and part, so a redraw leaves them so.

const companiesOf = () => (state && state.companies) || [];
const companyWord = (c) => c.key.replaceAll(" ", "-");
const companyAddress = (c) => `companies/${encodeURIComponent(companyWord(c))}`;
const companyNamed = (key) => companiesOf().find((c) => c.key === key) || null;

// ---- Which company is on show ----

function companyRows() {
  const query = searchText($("company-search").value.trim());
  const sent = Number($("company-sent").value) || 0;
  const lens = COMPANY_LENSES.find((l) => l.id === companyLens) || COMPANY_LENSES.at(-1);
  return companiesOf().filter((c) => lens.has(c) && c.sent >= sent && (!query || searchText(c.name).includes(query)))
    .sort(COMPANY_SORTS[$("company-sort").value] || COMPANY_SORTS.sent);
}

// The one you picked, though an answer you just gave may have taken it off the list, or the first.
const companyShown = (rows) => companyNamed(companyAt) || rows[0] || null;

// Coming to the view with no list picked opens the first that has a company in it, so a new user doesn't meet an empty
// one. It isn't chosen again while you're there, or a tick would change the list under you.
function companyLensSettled() {
  if (companyLensPicked && companyLens) return;
  companyLens = COMPANY_LENSES.filter((l) => l.id !== "both").find((l) => companiesOf().some(l.has))?.id || "all";
}

// Picks a company, and widens the list to one that has it when what narrows it leaves it out.
function companyPick(key) {
  companyAt = key;
  if (companyRows().some((c) => c.key === key)) return;
  $("company-search").value = "";
  $("company-sent").value = "0";
  if (!companyRows().some((c) => c.key === key)) companyLens = "all";
  companiesAll = companiesAll || companyRows().findIndex((c) => c.key === key) >= COMPANIES_SHOWN;
}

// The view as showTab() opens it, at a company when the address names one. Answers the address's word for it.
function companiesShow(word, arriving) {
  companyAsked = word || "";
  if (!companyAsked) companyAt = "";
  if (state && arriving) companyLensSettled();
  renderCompanies();
  const c = companyNamed(companyAt);
  return encodeURIComponent(companyAsked || (c ? companyWord(c) : ""));
}

function companyFound() {
  if (!companyAsked) return;
  const key = searchText(companyAsked).replaceAll("-", " ").trim();
  const found = companiesOf().find((c) => companyWord(c) === companyAsked)
    || companiesOf().find((c) => searchText(c.key) === key || searchText(c.name) === key);
  // The copy kept from last time may not have it yet, so only the server's own state can say there's none.
  if (!found && keptAt) return;
  if (found) companyPick(found.key);
  else {
    addressMissed(companyAsked, "Companies");
    companyAt = "";
  }
  companyAsked = "";
  if (found) addressSettle("companies", encodeURIComponent(companyWord(found)));
}

function companyChoose(c) {
  companyAt = c.key;
  if (!openJobId) history.replaceState(null, "", `#${companyAddress(c)}`);
  else hashBeforeJob = `#${companyAddress(c)}`;
  // The list stays as drawn, so the keyboard stays on the row that was pressed.
  document.querySelectorAll("#company-list .company-row").forEach((row) => companyMarkRow(row, c.key));
  renderCompany(c);
  // Stacked on a narrow window, what was asked for is under the list.
  const at = $("company-page").getBoundingClientRect().top;
  if (at > window.innerHeight - 160) $("company-page").scrollIntoView({ block: "start" });
}

function companyMarkRow(row, key) {
  if (row.dataset.key === key) row.setAttribute("aria-current", "true");
  else row.removeAttribute("aria-current");
}

// ---- The list ----

const companySaid = (c) => [c.sent ? `${c.sent} sent` : "Nothing sent", c.interviews ? plural(c.interviews, "interview") : "",
  c.in_play ? `${c.in_play} in play` : "", c.new && !c.unseen ? `${c.new} open` : ""].filter(Boolean).join(" · ");

// The interest the list on show doesn't already say.
function companyMarks(c) {
  const marks = [];
  if (c.unseen) marks.push(pill("good", `${c.unseen} new`, `${plural(c.unseen, "posting")} here you haven't looked at yet`));
  if (c.they_want && companyLens !== "them" && companyLens !== "both") marks.push(pill("info", "Interested in you"));
  if (c.you_want && companyLens !== "you" && companyLens !== "both") marks.push(pill("muted", "You're interested"));
  return marks;
}

const COMPANIES_NONE = {
  them: "No company has been logged as interested in you. When a recruiter gets in touch, or a rejection comes with “keep applying”, log it on the job's panel or with Add a company.",
  you: "Nothing here yet. Tick “I'm interested” on a job's panel, or apply to a company twice, and it's listed here.",
  both: "No company is on both lists yet.",
  all: "No companies yet. They come with the postings the board check finds.",
};

function renderCompanies() {
  if ($("view-companies").hidden || !state) return;
  if (!companyLens) companyLensSettled();
  companyFound();
  const all = companiesOf();
  fill($("company-lens"), COMPANY_LENSES.map((lens) => h("button", { type: "button", "data-lens": lens.id, "aria-pressed": String(lens.id === companyLens),
    onclick: () => {
      companyLens = lens.id;
      companyLensPicked = true;
      companiesNarrowed();
    } }, lens.label, " ", h("span", { class: "company-count" }, all.filter(lens.has).length.toLocaleString()))));
  const rows = companyRows();
  const shown = companyShown(rows);
  const narrowed = $("company-search").value.trim() || $("company-sent").value !== "0";
  $("company-search").classList.toggle("filtered", Boolean($("company-search").value.trim()));
  $("company-sent").classList.toggle("filtered", $("company-sent").value !== "0");
  const drawn = companiesAll ? rows : rows.slice(0, COMPANIES_SHOWN);
  fill($("company-list"),
    rows.length ? h("ul", { class: "company-rows" }, drawn.map((c) => h("li", {}, companyRow(c, shown))))
      : emptyState("pan", narrowed ? "None match." : COMPANIES_NONE[companyLens]),
    drawn.length < rows.length ? h("button", { class: "btn small", type: "button", onclick: () => { companiesAll = true; renderCompanies(); } }, `Show all ${rows.length}`) : null,
    companyLens === "them" ? companyHeardHint(all) : null);
  renderCompany(shown);
}

function companyRow(c, shown) {
  const row = h("button", { class: "company-row", type: "button", "data-key": c.key, onclick: () => companyChoose(c) },
    h("span", { class: "company-name" }, c.name), " ", h("span", { class: "company-marks" }, companyMarks(c)), " ",
    h("span", { class: "company-said" }, companySaid(c)));
  companyMarkRow(row, shown ? shown.key : "");
  return row;
}

// Companies that interviewed you and have nothing logged. An interview isn't taken as interest, but it's the likeliest
// place for a word you haven't logged yet.
function companyHeardHint(all) {
  const heard = all.filter((c) => c.interviews && !c.they_want).sort(COMPANY_SORTS.last);
  if (!heard.length) return null;
  return h("p", { class: "muted company-hint" }, "Interviewed you, with nothing logged: ",
    heard.slice(0, 5).map((c, i) => [i ? ", " : "", h("button", { class: "linkish", type: "button", onclick: () => companyGo(c.key) }, c.name)]),
    heard.length > 5 ? ` and ${heard.length - 5} more` : "", ". If one asked you to keep applying, open it and add a sign.");
}

// A search or a filter picks for you again, unless what you had picked is still in the list.
function companiesNarrowed() {
  companiesAll = false;
  if (companyAt && !companyRows().some((c) => c.key === companyAt)) {
    companyAt = "";
    addressSettle("companies", "");
  }
  renderCompanies();
}

// To a company's page, from anywhere.
function companyGo(key) {
  const c = companyNamed(key);
  if (c) showTab(`companies/${companyWord(c)}`);
}

// ---- One company ----

// Its jobs, each in one part: what's open to you, what you're waiting on, what you applied to before, and the rest.
function companyParts(c) {
  const parts = { fresh: [], play: [], before: [], gone: [] };
  for (const job of state.jobs) {
    if (job.company_key !== c.key) continue;
    if (CLOSED_LABELS[job.status]) parts[job.applied_at ? "before" : "gone"].push(job);
    else if (job.status !== "new" || job.applied_at) parts.play.push(job);
    else parts[job.posting_closed_at ? "gone" : "fresh"].push(job);
  }
  const closed = (job) => job.closed_out_at || job.status_changed_at || "";
  parts.fresh.sort((a, b) => Number(a.seen) - Number(b.seen) || b.rank - a.rank);
  parts.play.sort((a, b) => ACTIVE.indexOf(b.status) - ACTIVE.indexOf(a.status) || b.rank - a.rank);
  parts.before.sort((a, b) => b.applied_at.localeCompare(a.applied_at));
  parts.gone.sort((a, b) => closed(b).localeCompare(closed(a)));
  return parts;
}

const jobOutcome = (job) => (job.encouraged && job.status === "rejected" ? "Rejected, but encouraged" : CLOSED_LABELS[job.status]);

function companyJob(job, ids, bits) {
  return h("li", { class: `company-job${job.status === "new" && !job.seen && !job.posting_closed_at ? " unseen" : ""}`, "data-id": job.id },
    h("button", { class: "linkish", type: "button", onclick: () => openJob(job.id, ids) }, job.title), " ",
    h("span", { class: "company-job-said" }, bits.filter(Boolean).map((bit, i) => [i && !bit.nodeType ? " · " : " ", bit])));
}

function companyPart(c, name, title, jobs, bits, none = "") {
  if (!jobs.length && !none) return null;
  const ids = jobs.map((j) => j.id);
  const open = `${c.key}|${name}`;
  const drawn = companyOpened.has(open) ? jobs : jobs.slice(0, COMPANY_JOBS_SHOWN);
  return h("section", { class: "company-part", "aria-label": title },
    h("h4", {}, title, " ", h("span", { class: "company-count" }, jobs.length || "")),
    jobs.length ? h("ul", { class: "company-jobs" }, drawn.map((job) => companyJob(job, ids, bits(job)))) : h("p", { class: "muted" }, none),
    drawn.length < jobs.length ? h("button", { class: "btn small", type: "button", onclick: () => { companyOpened.add(open); renderCompany(c); } }, `Show all ${jobs.length}`) : null);
}

// Whether anything new here would show up by itself.
function companyWatched(c) {
  if (c.watched) return "";
  const page = safeHref(c.by_hand);
  if (page) return h("p", { class: "muted" }, "Its postings don't come by themselves. You check ", h("a", { href: page, target: "_blank", rel: "noopener" }, "its careers page"), " by hand.");
  return h("p", { class: "muted" }, "Its own job board isn't watched, so a new posting may not show up here. Add it under ",
    h("button", { class: "linkish", type: "button", onclick: () => profileGo("companies") }, "Companies to watch"), ".");
}

function renderCompany(c) {
  const root = $("company-page");
  if (!c) return void fill(root);
  const parts = companyParts(c);
  const goneKey = `${c.key}|gone`;
  const gone = h("details", { class: "company-gone", open: companyOpened.has(goneKey) }, h("summary", {}, `Passed or taken down (${parts.gone.length})`));
  const drawGone = () => { if (gone.open && gone.children.length === 1) gone.append(goneList()); };
  const goneList = () => h("ul", { class: "company-jobs" }, parts.gone.map((job) => companyJob(job, parts.gone.map((j) => j.id),
    [job.status === "new" ? "Posting came down" : CLOSED_LABELS[job.status], shortDate(job.closed_out_at || job.posting_closed_at || job.status_changed_at), clip(closingNote(job), TABLE_REASON)])));
  gone.addEventListener("toggle", () => {
    if (gone.open) companyOpened.add(goneKey);
    else companyOpened.delete(goneKey);
    drawGone();
  });
  drawGone();
  const said = [c.sent ? plural(c.sent, "application") : "No applications yet", c.interviews ? plural(c.interviews, "interview") : "",
    c.last ? `last contact ${shortDate(c.last)}` : ""].filter(Boolean).join(", ");
  fill(root, h("article", { class: "company-detail panel", "data-key": c.key },
    h("header", {}, h("h3", { tabindex: "-1" }, c.name), h("p", { class: "muted" }, `${said}.`)),
    companyInterest(c),
    companyPart(c, "fresh", "What's new", parts.fresh, (job) => [job.seen ? null : pill("good", "Not looked at"), job.fit ? fitPill(job) : null, deadlinePill(job),
      shortPlace(job.location), job.age_days === null || job.age_days === undefined ? "" : `posted ${daysAgo(job.age_days)}`], "Nothing open that you haven't acted on."),
    companyWatched(c),
    companyPart(c, "play", "In play", parts.play, (job) => [job.status === "needs_fix" ? "Blocked by the fact check" : statusName(job.status),
      job.applied_at ? `applied ${shortDate(job.applied_at)}` : "", job.next_action ? clip(`next: ${job.next_action}${job.next_action_date ? `, ${shortDate(job.next_action_date)}` : ""}`, TABLE_REASON) : ""]),
    companyPart(c, "before", "Applied before", parts.before, (job) => [h("span", { class: "company-outcome" }, jobOutcome(job)), `applied ${shortDate(job.applied_at)}`,
      job.interview_at ? "interviewed" : "", job.closed_out_at ? `closed ${shortDate(job.closed_out_at)}` : "", clip(closingNote(job), TABLE_REASON)]),
    parts.gone.length ? gone : null));
  markOpenJob();
}

// ---- Interest, yours and theirs ----

// Says one thing about a company. The page, and an open job's panel, are drawn again from what the server then says.
// `saves` are the draft fields it stores, dropped once it's through and before the redraw that would bring them back.
async function companySay(body, draft = "", saves = []) {
  const answer = await api("/api/company", body);
  forgetDraft(draft, saves);
  await refresh();
  if (openJobId) await openJob(openJobId);
  return answer;
}

// Your tick and their signs, as a job's panel and the Companies view both have them. `job` is the one the panel is for.
function companyInterest(c, job = null) {
  const why = h("p", { class: "muted company-why" }, c.you_said === null && c.you_want ? `Ticked because you've sent ${plural(c.sent, "application")} here. Untick it if you aren't.` : "");
  const tick = h("input", { type: "checkbox" });
  tick.checked = c.you_want;
  tick.addEventListener("change", async () => {
    if (!job) companyAt = c.key;
    tick.disabled = true;
    try {
      await companySay({ action: "you", company: c.name, value: tick.checked });
      announce(tick.checked ? `${c.name} is on your list.` : `${c.name} is off your list.`);
    } catch (err) {
      tick.checked = !tick.checked;
      tick.disabled = false;
      toast(`${c.name}: ${err.message}`);
    }
  });
  return h("div", { class: "company-interest" },
    job ? h("h3", {}, "The company") : null,
    h("label", { class: "company-tick" }, tick, h("span", {}, "I'm interested in this company")), why,
    c.signs.length ? [h("p", { class: "company-them" }, pill("info", "Interested in you")), h("ul", { class: "company-signs" }, c.signs.map((sign) => companySign(c, sign, job)))]
      : h("p", { class: "muted" }, "No sign logged that they're interested in you."),
    companySignForm(c, job),
    job ? h("p", {}, h("a", { href: `#${companyAddress(c)}` }, c.jobs > 1 ? `See all ${c.jobs} jobs at ${c.name}` : `See ${c.name} under Companies`)) : null);
}

function companySign(c, sign, job) {
  const from = sign.job_id && (!job || job.id !== sign.job_id) ? state.jobs.find((j) => j.id === sign.job_id) : null;
  const remove = h("button", { class: "btn small", type: "button", "aria-label": `Remove: ${sign.label}, ${shortDate(sign.day)}`, onclick: async () => {
    remove.disabled = true;
    if (!job) companyAt = c.key;
    try {
      await companySay({ action: "remove_sign", id: sign.id });
      toast(`${c.name}: took off “${sign.label}”.`, () => api("/api/company", { action: "restore_sign", id: sign.id }));
    } catch (err) {
      remove.disabled = false;
      toast(`${c.name}: ${err.message}`);
    }
  } }, "Remove");
  return h("li", {}, h("div", {}, h("strong", {}, sign.label), " ", h("span", { class: "muted" }, shortDate(sign.day),
    from ? [" · ", h("button", { class: "linkish", type: "button", onclick: () => openJob(from.id) }, from.title)] : null),
  sign.note ? h("p", { class: "company-note" }, sign.note) : null), remove);
}

const companySignBoxes = (kind) => ({
  kind: fill(h("select", { "aria-label": "What they did" }), Object.entries((state && state.company_signs) || {}).map(([id, label]) =>
    h("option", { value: id, selected: id === kind }, label))),
  day: h("input", { type: "date", max: localToday(), "aria-label": "The day they did", value: localToday() }),
  note: h("input", { placeholder: "Who, or what they said (optional)", "aria-label": "Note on the sign", maxlength: String(LIMITS.note) }),
});

// What you type is kept through a redraw, as the panel's other boxes are.
function companySignForm(c, job) {
  const id = `company:${c.key}`;
  const turned = job ? job.status === "rejected" : companyParts(c).before.some((j) => j.status === "rejected");
  const boxes = companySignBoxes(turned && !c.they_want ? "encouraged" : "recruiter");
  const begun = keepForm(id, boxes);
  const error = h("p", { class: "error", role: "alert" });
  const add = h("button", { class: "btn small primary", type: "button", onclick: async () => {
    add.disabled = true;
    error.textContent = "";
    if (!job) companyAt = c.key;
    try {
      const body = { action: "sign", company: c.name, kind: boxes.kind.value, day: boxes.day.value, note: boxes.note.value, job: job ? job.id : null };
      await companySay(body, id, Object.keys(boxes));
      announce(`Logged. ${c.name} is under Interested in you.`);
    } catch (err) {
      add.disabled = false;
      error.textContent = err.message;
    }
  } }, "Add");
  return h("details", { class: "add-person", open: begun }, h("summary", {}, c.signs.length ? "Add another sign" : "They're interested in me"),
    h("div", { class: "stack" }, h("div", { class: "row" }, boxes.kind, boxes.day), boxes.note, h("div", { class: "row" }, add), error));
}

// ---- A company with no posting here ----

function companyAddForm() {
  const box = $("company-add-box");
  const opener = $("company-add");
  const close = () => {
    fill(box);
    opener.setAttribute("aria-expanded", "false");
  };
  if (box.firstChild) {
    close();
    return;
  }
  const name = h("input", { type: "text", maxlength: "200", required: true, autocomplete: "off", list: "company-names", placeholder: "The company's name", "aria-label": "The company's name" });
  const boxes = companySignBoxes("recruiter");
  const theirs = h("div", { class: "stack" }, h("div", { class: "row" }, boxes.kind, boxes.day), boxes.note);
  const pick = (value, label, checked) => {
    const input = h("input", { type: "radio", name: "company-add-who", value, checked });
    input.addEventListener("change", () => { theirs.hidden = value === "you"; });
    return h("label", { class: "choice" }, input, h("span", {}, label));
  };
  const error = h("p", { class: "error", role: "alert" });
  const add = h("button", { class: "btn primary", type: "submit" }, "Add");
  const form = h("form", { id: "company-add-form", class: "panel stack" }, name,
    h("datalist", { id: "company-names" }, companiesOf().map((c) => h("option", { value: c.name }))),
    h("div", { class: "row", role: "radiogroup", "aria-label": "Who's interested" }, pick("them", "They're interested in me", companyLens !== "you"), pick("you", "I'm interested in them", companyLens === "you")),
    theirs, h("div", { class: "row" }, add, h("button", { class: "btn", type: "button", onclick: () => { close(); opener.focus(); } }, "Cancel")), error);
  theirs.hidden = companyLens === "you";
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const mine = form.querySelector("input[value=you]").checked;
    add.disabled = true;
    error.textContent = "";
    try {
      const { key } = await companySay(mine ? { action: "you", company: name.value, value: true }
        : { action: "sign", company: name.value, kind: boxes.kind.value, day: boxes.day.value, note: boxes.note.value });
      close();
      companyPick(key);
      const c = companyNamed(key);
      if (c) companyChoose(c);
      renderCompanies();
      const title = $("company-page").querySelector("h3");
      if (title) title.focus();
    } catch (err) {
      add.disabled = false;
      error.textContent = err.message;
    }
  });
  fill(box, form);
  opener.setAttribute("aria-expanded", "true");
  name.focus();
}
