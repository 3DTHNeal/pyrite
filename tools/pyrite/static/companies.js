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
// What a stage's page asks before it logs one. What you type is kept with the sign.
const encouragedAsk = (job) => `Log that ${job.company} turned you down and asked you to keep applying?\n\nThe job moves to Closed, and the company goes under Interested in you. What did they say? (optional)`;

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
let companyLensKept = false;  // Whether that first was chosen from the copy kept from last time, which may be out of date.
let companyAt = "";  // The key of the company on show, which stays while the list moves under it.
let companyLast = null;  // That company as the page last drew it.
let companyReveal = false;  // Whether an address or a link has just asked for one, to bring into view on a narrow window.
let companyAsked = "";  // An address's word for a company, until the state that says which it is.
let companiesAll = false;  // Whether every row of a long list is drawn.
const companyOpened = new Set();  // The folds and long parts opened, by company and part, so a redraw leaves them so.

const companiesOf = () => (state && state.companies) || [];
const companyWord = (c) => c.key.replaceAll(" ", "-");
const companyAddress = (c) => `companies/${encodeURIComponent(companyWord(c))}`;
const companyNamed = (key) => companiesOf().find((c) => c.key === key) || null;

// ---- Which company is on show ----

// What the search and the number sent keep, whichever list is on show.
function companiesMatching() {
  const query = searchText($("company-search").value.trim());
  const sent = Number($("company-sent").value) || 0;
  return companiesOf().filter((c) => c.sent >= sent && (!query || [c.name, ...(c.also || [])].some((name) => searchText(name).includes(query))));
}

function companyRows() {
  const lens = COMPANY_LENSES.find((l) => l.id === companyLens) || COMPANY_LENSES.at(-1);
  return companiesMatching().filter(lens.has)
    .sort(COMPANY_SORTS[$("company-sort").value] || COMPANY_SORTS.sent);
}

// The one on show, though an answer you just gave may have taken it off the list, or the first.
const companyShown = (rows) => companyNamed(companyAt) || companyEmptied() || rows[0] || null;

// One with no job here goes from the lists as its last sign or your tick does. Its page stays while you're on it, so
// what you press next is still about it, and a tick or a sign brings it back.
const companyEmptied = () => (companyLast && companyLast.key === companyAt && !keptAt
  ? { ...companyLast, signs: [], they_want: false, you_said: null, you_want: false, jobs: 0 } : null);

// Coming to the view with no list picked opens the first that has a company in it, so a new user doesn't meet an empty
// one. It isn't chosen again while you're there, or a tick would change the list under you.
function companyLensSettled() {
  if (companyLensPicked && companyLens) return;
  companyLensKept = Boolean(keptAt) || !state.companies;
  companyLens = COMPANY_LENSES.filter((l) => l.id !== "both").find((l) => companiesOf().some(l.has))?.id || "all";
}

function companyLensPick(id) {
  companyLens = id;
  companyLensPicked = true;
  companiesNarrowed();
}

// Picks a company, and widens the list to one that has it when what narrows it leaves it out.
function companyPick(key) {
  companyAt = key;
  companyReveal = true;
  companyLensKept = false;  // The list is this company's now, whatever the server then says of the others.
  const there = () => companyRows().some((c) => c.key === key);
  if (there()) return;
  $("company-search").value = "";
  $("company-sent").value = "0";
  const c = companyNamed(key);
  if (!there()) companyLens = COMPANY_LENSES.find((lens) => c && lens.has(c))?.id || "all";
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
  companyAddressed(c, true);
  // The list stays as drawn, so the keyboard stays on the row that was pressed.
  document.querySelectorAll("#company-list .company-row").forEach((row) => companyMarkRow(row, c.key));
  renderCompany(c);
  announce(`${c.name}, shown beside the list. ${companySaid(c)}.`);
  companyInView();
}

// Stacked on a narrow window, the company is under the list.
function companyInView() {
  companyReveal = false;
  if ($("company-page").getBoundingClientRect().top > window.innerHeight * 0.6) $("company-page").scrollIntoView({ block: "start" });
}

// The address names the company on show, or will once an open job's panel closes. One you `picked` is a step of its own,
// so Back goes to the one before it (#742).
function companyAddressed(c, picked = false) {
  const word = c ? encodeURIComponent(companyWord(c)) : "";
  if (picked && !openJobId && location.hash.startsWith("#companies") && location.hash !== `#companies/${word}`) {
    history.pushState(null, "", `#companies/${word}`);
    addressAt = location.hash;
    addressStep = null;
  } else if (openJobId) hashBeforeJob = `#companies${word ? `/${word}` : ""}`;
  else addressSettle("companies", word);
}

// A job opened from a company's page is a step after it, so Back goes to that page. Closing the job puts the company's
// address back in the job's step, and the two steps then have one address, so Back and Forward pass over the second.
const UNDER = "under", OVER = "over";

function companyLeaveFor(hash) {
  history.replaceState(UNDER, "");
  history.pushState(OVER, "", hash);
  addressAt = location.hash;
  addressStep = OVER;
}

window.addEventListener("popstate", () => {
  const [was, at] = [addressStep, addressAt];
  addressStep = history.state;
  if (location.hash !== at) return;
  if (was === OVER && history.state === UNDER) history.back();
  else if (was === UNDER && history.state === OVER) history.forward();
});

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
  all: "No companies yet. They come with the postings the board check finds, or with Add a company.",
};

function renderCompanies() {
  if ($("view-companies").hidden || !state) return;
  if (!companyLens || companyLensKept) companyLensSettled();
  companyFound();
  const all = companiesOf();
  fill($("company-lens"), COMPANY_LENSES.map((lens) => h("button", { type: "button", "data-lens": lens.id, "aria-pressed": String(lens.id === companyLens),
    onclick: () => companyLensPick(lens.id) }, lens.label, " ", h("span", { class: "company-count" }, all.filter(lens.has).length.toLocaleString()))));
  const rows = companyRows();
  const shown = companyShown(rows);
  if (shown && !companyAsked && shown.key !== companyAt) {
    companyAt = shown.key;
    companyAddressed(shown);
  }
  const scrolled = $("company-list").querySelector(".company-rows")?.scrollTop || 0;
  const narrowed = $("company-search").value.trim() || $("company-sent").value !== "0";
  $("company-search").classList.toggle("filtered", Boolean($("company-search").value.trim()));
  $("company-sent").classList.toggle("filtered", $("company-sent").value !== "0");
  const drawn = companiesAll ? rows : rows.slice(0, COMPANIES_SHOWN);
  fill($("company-list"),
    rows.length ? h("ul", { class: "company-rows" }, drawn.map((c) => h("li", {}, companyRow(c, shown))))
      : emptyState("pan", narrowed ? "None match in this list." : COMPANIES_NONE[companyLens]),
    !rows.length && narrowed && companyLens !== "all" && companiesMatching().length
      ? h("button", { class: "btn small", type: "button", onclick: () => companyLensPick("all") }, `See ${companiesMatching().length} under All`) : null,
    drawn.length < rows.length ? h("button", { class: "btn small", type: "button", onclick: () => {
      companiesAll = true;
      renderCompanies();
      $("company-list").querySelectorAll(".company-row")[COMPANIES_SHOWN].focus();
    } }, `Show all ${rows.length}`) : null,
    companyLens === "them" ? companyHeardHint(all) : null);
  if (rows.length) $("company-list").querySelector(".company-rows").scrollTop = scrolled;
  renderCompany(shown);
  if (companyReveal && shown && !companyAsked) companyInView();
}

function companyRow(c, shown) {
  const row = h("button", { class: "company-row", type: "button", "data-key": c.key, onclick: () => companyChoose(c) },
    h("span", { class: "company-name" }, c.name), " ", h("span", { class: "company-marks" }, companyMarks(c)), " ",
    h("span", { class: "company-said" }, companySaid(c)));
  companyMarkRow(row, shown ? shown.key : "");
  return row;
}

// Companies that turned you down after an interview and have nothing logged. That isn't taken as interest, but it's the
// likeliest place for a word you haven't logged yet.
function companyHeardHint(all) {
  const heard = all.filter((c) => c.interviews && !c.they_want
    && state.jobs.some((j) => j.company_key === c.key && j.status === "rejected" && j.interview_at)).sort(COMPANY_SORTS.last);
  if (!heard.length) return null;
  return h("p", { class: "muted company-hint" }, "Turned you down after an interview, with nothing logged: ",
    heard.slice(0, 5).map((c, i) => [i ? ", " : "", h("button", { class: "linkish", type: "button", onclick: () => companyGo(c.key) }, c.name)]),
    heard.length > 5 ? ` and ${heard.length - 5} more` : "", ". If one asked you to keep applying, open it and add a sign.");
}

// A search or a filter picks for you again, unless what you had picked is still in the list.
function companiesNarrowed() {
  companiesAll = false;
  if (companyAt && !companyRows().some((c) => c.key === companyAt)) {
    companyAt = "";
    companyAddressed(null);
  }
  renderCompanies();
}

// To a company's page, from anywhere.
function companyGo(key) {
  const c = companyNamed(key);
  if (!c) return;
  if (!$("view-companies").hidden) companyAddressed(c, true);
  showTab(`companies/${companyWord(c)}`);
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

const jobOutcome = (job) => (job.encouraged && job.status === "rejected" ? "Rejected, but encouraged" : job.left_out ? "Left out" : CLOSED_LABELS[job.status]);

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
    h("button", { class: "linkish", type: "button", onclick: () => companyToWatch(c) }, "Companies to watch"), ".");
}

// Opens Companies to watch with its name, and the board a posting of its is on, filled in (#827). Which addresses are a
// board's is the server's to say, so the form tries one from each site its postings are on, the latest first.
const WATCH_TRIES = 8;
function companyToWatch(c) {
  const sites = new Map();
  for (const job of state.jobs.filter((j) => j.company_key === c.key && safeHref(j.url)).sort((a, b) => (b.first_seen || "").localeCompare(a.first_seen || ""))) {
    const site = job.url.split("/", 3).join("/").toLowerCase();
    if (!sites.has(site)) sites.set(site, job.url);
  }
  profileToWatch = { name: c.name, urls: [...sites.values()].slice(0, WATCH_TRIES) };
  profileGo("companies");
}

function renderCompany(c) {
  const root = $("company-page");
  companyLast = c;
  renderTitle();
  if (!c) return void fill(root);
  const parts = companyParts(c);
  const goneKey = `${c.key}|gone`;
  const gone = h("details", { class: "company-gone", open: companyOpened.has(goneKey) }, h("summary", {}, `Passed${parts.gone.some((job) => job.left_out) ? ", left out" : ""} or taken down (${parts.gone.length})`));
  const drawGone = () => { if (gone.open && gone.children.length === 1) gone.append(goneList()); };
  const goneList = () => h("ul", { class: "company-jobs" }, parts.gone.map((job) => companyJob(job, parts.gone.map((j) => j.id),
    [job.status === "new" ? "Posting came down" : jobOutcome(job), shortDate(jobDay(job, job.closed_out_at || job.posting_closed_at || job.status_changed_at)), clip(closingNote(job), TABLE_REASON)])));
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
    // One of symbols alone has nothing kept about it (companies.listed_as).
    /[\p{L}\p{N}]/u.test(c.name) ? companyInterest(c) : null,
    companyPart(c, "fresh", "What's new", parts.fresh, (job) => [job.seen ? null : pill("good", "Not looked at"), job.fit ? fitPill(job) : null, deadlinePill(job),
      shortPlace(job.location, job.near_place), job.age_days === null || job.age_days === undefined ? "" : `posted ${daysAgo(job.age_days)}`], "Nothing open that you haven't acted on."),
    companyWatched(c),
    companyPart(c, "play", "In play", parts.play, (job) => [job.status === "needs_fix" ? "Blocked by the fact check" : statusName(job.status),
      job.applied_at ? `applied ${shortDate(appliedDay(job))}` : "", job.next_action ? clip(`next: ${job.next_action}${job.next_action_date ? `, ${shortDate(job.next_action_date)}` : ""}`, TABLE_REASON) : ""]),
    companyPart(c, "before", "Applied before", parts.before, (job) => [h("span", { class: "company-outcome" }, jobOutcome(job)), `applied ${shortDate(appliedDay(job))}`,
      job.interview_at ? "interviewed" : "", job.closed_out_at && closedOn(job) ? `closed ${closedOn(job)}` : "", clip(closingNote(job), TABLE_REASON)]),
    parts.gone.length ? gone : null));
  markOpenJob();
}

// ---- Interest, yours and theirs ----

// Says one thing about a company. The page, and an open job's panel, are drawn again from what the server then says.
// `saves` are the draft fields it stores, dropped once it's through and before the redraw that would bring them back. The
// form they're in stays open on what you've typed since.
async function companySay(body, draft = "", saves = []) {
  const answer = await saveDrafts(draft, saves, () => api("/api/company", body));
  if (!drafted(draft, ...saves)) SIGN_FORMS.forEach((name) => forgetFold(draft, name));
  await refresh();
  if (openJobId) await redrawKeeping(openJobId);
  return answer;
}

// The company's name atop a job's panel, as the way to everything there.
const companyLink = (job) => (job.employer ? h("a", { href: `#${companyAddress(job.employer)}`,
  title: job.employer.jobs > 1 ? `See all ${job.employer.jobs} jobs here, under Companies` : "See it under Companies" }, job.company) : job.company);

// Your tick and their signs, as a job's panel and the Companies view both have them. `job` is the one the panel is for.
function companyInterest(c, job = null) {
  // One the count ticked raises nothing in Priority until you say so yourself.
  const why = c.you_said === null && c.you_want ? h("p", { class: "muted company-why" }, `Ticked because you've sent ${plural(c.sent, "application")} here. Untick it if you aren't, or `,
    h("button", { class: "linkish", type: "button", onclick: async () => {
      await companyTicked(c, true, tick);
      const box = $(job ? "drawer" : "company-page").querySelector(".company-tick input");
      if (box) box.focus({ preventScroll: true });
    } }, "say so yourself"), " to raise its openings in Priority.") : null;
  const tick = h("input", { type: "checkbox" });
  tick.checked = c.you_want;
  tick.addEventListener("change", () => companyTicked(c, tick.checked, tick));
  const yours = h("label", { class: "company-tick" }, tick, h("span", {}, "I'm interested in this company"));
  const theirs = c.signs.length ? [h("p", { class: "company-them" }, pill(c.lately ? "info" : "muted", "Interested in you"),
    c.lately ? null : h("span", { class: "muted" }, " Over a year ago, so it no longer changes Priority.")),
    h("ul", { class: "company-signs" }, c.signs.map((sign) => companySign(c, sign, job)))] : null;
  // A panel has a lot to say, so there it takes one line until there's more to it. The company's name atop the panel
  // leads to its page.
  if (job) {
    return h("div", { class: "company-interest" },
      h("h3", { class: "visually-hidden" }, "The company"),
      h("div", { class: "company-line" }, yours, theirs ? null : companySignForm(c, job)), why, theirs, theirs ? companySignForm(c, job) : null);
  }
  return h("div", { class: "company-interest" }, yours, why,
    theirs || h("p", { class: "muted" }, "No sign logged that they're interested in you."), companySignForm(c, job));
}

// Unticking leaves a no on record only where the count alone would list the company. Elsewhere it takes your tick back,
// so one pressed by mistake doesn't keep the company off the list for good.
async function companyTicked(c, yes, tick) {
  tick.disabled = true;
  try {
    await companySay({ action: "you", company: c.name, value: yes || (c.often ? false : null) });
    announce(yes ? `${c.name} is under You're interested in.` : `${c.name} is off You're interested in.`);
  } catch (err) {
    tick.checked = c.you_want;
    tick.disabled = false;
    toast(`${c.name}: ${err.message}`);
  }
}

function companySign(c, sign, job) {
  const from = sign.job_id && (!job || job.id !== sign.job_id) ? state.jobs.find((j) => j.id === sign.job_id) : null;
  const remove = h("button", { class: "btn small", type: "button", "aria-label": `Remove: ${sign.label}, ${shortDate(sign.day)}`, onclick: async () => {
    remove.disabled = true;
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
  day: dayDone(h("input", { type: "date", "aria-label": "The day they did", value: localToday() }), true),
  note: h("input", { placeholder: "Who, or what they said (optional)", "aria-label": "Note on the sign", maxlength: String(LIMITS.note) }),
});

// The form's folds, on the company's page and in a job's panel.
const SIGN_FORMS = ["sign", "sign in a panel"];

// What you type is kept through a redraw, as the panel's other boxes are, and the form stays open.
function companySignForm(c, job) {
  const id = `company:${c.key}`;
  // The same first choice wherever the form is, since what's typed in one is in the other.
  const turned = companyParts(c).before.some((j) => j.status === "rejected");
  const boxes = companySignBoxes(turned && !c.they_want ? "encouraged" : "recruiter");
  const begun = keepForm(id, boxes);
  const error = h("p", { class: "error", role: "alert" });
  const add = pressButton(h("button", { class: "btn small primary", type: "button", onclick: async () => {
    error.textContent = "";
    try {
      const body = { action: "sign", company: c.name, kind: boxes.kind.value, day: boxes.day.value, note: boxes.note.value, job: job ? job.id : null };
      if (await pressOnce(id, "sign", () => companySay(body, id, Object.keys(boxes)))) announce(`Logged. ${c.name} is under Interested in you.`);
    } catch (err) {
      error.textContent = err.message;
    }
  } }, "Add"), id, "sign");
  boxes.note.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) add.click(); });
  const cancel = h("button", { class: "btn small", type: "button", onclick: () => {
    forgetDraft(id, Object.keys(boxes));
    SIGN_FORMS.forEach((name) => forgetFold(id, name));
    const fresh = companySignForm(c, job);
    fold.replaceWith(fresh);
    fresh.querySelector("summary").focus();
  } }, "Cancel");
  const fold = keptFold(id, SIGN_FORMS[job ? 1 : 0], { class: "add-sign", open: begun }, c.signs.length ? "Add another sign" : "They're interested in me",
    h("div", { class: "stack" }, h("div", { class: "row" }, boxes.kind, boxes.day), boxes.note, h("div", { class: "row" }, add, cancel), error));
  return fold;
}

// ---- A company with no posting here ----

function companyAddForm() {
  const box = $("company-add-box");
  const opener = $("company-add");
  const close = () => {
    forgetDraft("company-add", ["name", "kind", "day", "note"]);
    fill(box);
    opener.setAttribute("aria-expanded", "false");
  };
  if (box.firstChild) {
    close();
    return;
  }
  const name = h("input", { type: "text", maxlength: "200", required: true, autocomplete: "off", list: "company-names", placeholder: "The company's name", "aria-label": "The company's name" });
  const boxes = companySignBoxes("recruiter");
  // Kept as a panel's boxes are, so a restart onto newer code waits for them.
  const kept = { name, ...boxes };
  keepForm("company-add", kept);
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
    const sent = name.value.trim();
    add.disabled = true;
    error.textContent = "";
    try {
      const { key } = await companySay(mine ? { action: "you", company: name.value, value: true }
        : { action: "sign", company: name.value, kind: boxes.kind.value, day: boxes.day.value, note: boxes.note.value }, "company-add", Object.keys(kept));
      if (drafts.has("company-add")) {  // Another one, typed since.
        add.disabled = false;
        toast(`Added ${sent}. What you've typed since isn't added yet.`);
        return;
      }
      close();
      companyPick(key);
      renderCompanies();
      companyAddressed(companyNamed(key));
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
