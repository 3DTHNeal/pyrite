"use strict";
// Offer: a decision, and then the end of the search. One offer is laid out to decide on, beside the jobs still in play
// elsewhere, since an offer is news worth telling them. Two or more are compared: their terms in one table, their pay
// on one scale, and their cards side by side, each part of one lined up with the same part of the others. The terms are
// what you write down from the offer itself, as the job records only the posting's range: the base pay, any bonus and
// equity, the start date and the day they need your answer by, which becomes the next step.
//
// Accept takes one. It moves to Closed as accepted, and this page then wraps up the search it ended: the applications
// still in play to withdraw from once you've told each employer, the drafts not sent to pass on, and the daily run to
// turn off. Pyrite sends nothing.

// The stages that could still end in an offer, nearest to one first.
const OFFER_PLAY = ["interviewing", "responded", "applied"];
// Drafts that haven't gone out, which taking an offer leaves to pass on.
const OFFER_UNSENT = ["shortlisted", "needs_fix", "ready"];
// The milestones the state dates, in the order they come.
const OFFER_STEPS = [["applied_at", "Applied"], ["response_at", "Replied"], ["interview_at", "Interview"], ["offer_at", "Offer"]];
// What I told them writes in a job's timeline.
const OFFER_TOLD = "Told them about an offer.";
// The drafts the terms' boxes keep what you type in, by term, so a refresh or the job's panel doesn't lose it.
const OFFER_TERM_DRAFTS = { base: "termBase", per: "termPer", bonus: "termBonus", equity: "termEquity", start: "termStart", answer_by: "termAnswer" };

// Two dates in order, soonest first and none last. An ISO date sorts as text, but by code point: localeCompare puts
// punctuation before digits, which would bring the jobs with no date to the top.
const offerByDate = (a, b) => (a === b ? 0 : !a ? 1 : !b ? -1 : a < b ? -1 : 1);

// The day of a job's next step. A round that's over left its own behind, which is no step to come.
const offerStepDay = (job) => (job.step_over ? null : job.next_action_date) || null;

// The day an offer needs you next: its answer-by day or its next step, such as an interview, whichever comes first.
const offerDay = (job) => [offerStepDay(job), job.answer_day].filter(Boolean).sort()[0] || null;

// Offers in the order they need you: the soonest date first, then the oldest offer.
const offerSorted = (jobs) => [...jobs].sort((a, b) => offerByDate(offerDay(a), offerDay(b))
  || offerByDate(a.offer_at, b.offer_at));

// The first date set on any offer.
const offerFirstDate = (jobs) => jobs.map(offerDay).filter(Boolean).sort()[0] || null;

// The first day an offer needs you by, which the jobs still in play are measured against: its answer-by day, or with none
// written down, the step you set yourself. A round with that employer isn't one.
const offerFirstAnswer = (jobs) => jobs.map((job) => job.answer_day || (job.round_step ? null : job.next_action_date))
  .filter(Boolean).sort()[0] || null;

// "a", "a and b", "a, b and c".
const offerList = (items) => (items.length < 2 ? items.join("") : `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`);

// The offer you took, while the search it ended stands. It's no longer at this stage, so it comes from the whole state.
const offerTaken = (ctx) => (ctx.state.taken ? ctx.state.jobs.find((j) => j.id === ctx.state.taken) || null : null);

// Whole calendar days from one moment to another, in this computer's time zone.
function offerDaysBetween(from, to) {
  const [a, b] = [toDate(from), toDate(to)];
  a.setHours(0, 0, 0, 0);
  b.setHours(0, 0, 0, 0);
  return Math.round((b - a) / 86400000);
}

// A year's pay in thousands, as the scale and its labels show it.
function offerK(n, currency = "USD") {
  const k = n >= 1e6 ? `${(n / 1e6).toFixed(1).replace(/\.0$/, "")}M` : `${Math.round(n / 1000)}k`;
  return currency === "USD" ? `$${k}` : `${k} ${currency}`;
}
const offerSpan = (low, high, currency) => (Math.round(low / 1000) === Math.round(high / 1000)
  ? offerK(low, currency) : `${offerK(low, currency)}–${offerK(high, currency)}`);

// How near a date is, in the dashboard's colours: red once it's within two days or past, orange within a week.
function offerDuePill(iso) {
  const days = daysUntil(iso);
  return pill(days <= 2 ? "bad" : days <= 7 ? "warn" : "muted", capitalized(dueText(iso)), dayName(iso));
}

// Moving for it, once the job's record has come and when it could be worked out. Null for a job that isn't a move.
const offerMove = (detail) => (detail && detail.relocation && !detail.relocation.problem ? detail.relocation : null);

// Whether a box of the job's panel holds text that hasn't been saved, which keeps its editor open here too.
const offerDrafted = (job, ...fields) => drafted(job.id, ...fields);

// Opens one part's editor and puts the cursor in it, since the click that opened it was drawn away with the page.
function offerOpenEditor(ctx, job, part, value) {
  (ctx.memo[part] || (ctx.memo[part] = {}))[job.id] = value;
  ctx.redraw();
  const box = $("stage-page").querySelector(`.offer-card[data-offer="${job.id}"] [data-edit="${part}"] :is(input, textarea)`);
  if (box) box.focus();
}

// Closes it again without saving, and puts focus back on the button that opens it.
function offerCloseEditor(ctx, job, part, fields) {
  delete (ctx.memo[part] || {})[job.id];
  forgetDraft(job.id, fields);
  ctx.redraw();
  const button = $("stage-page").querySelector(`.offer-card[data-offer="${job.id}"] [data-open="${part}"]`);
  if (button) button.focus();
}

// Once one part is saved, the page drawn again with it, saying so, and focus on the button that opens it again: the
// nearest thing to the Save that's gone is another part's (#707). Focus you moved on while it saved stays where it is.
async function offerSaved(job, part, save, said) {
  // The Save drawn in place of the one you pressed is the same one to you (#930).
  const at = document.activeElement;
  const again = at.textContent === save.textContent && at.closest(`.offer-card[data-offer="${job.id}"] [data-edit="${part}"] button`);
  const here = focusLost() || at === save || again;
  await refresh();
  announce(said);
  // Gone from the page while it was read again, such as to another tab's button, you stay where you went.
  const button = here && (focusLost() || $("stage-page").contains(document.activeElement)) && $("stage-page").querySelector(`.offer-card[data-offer="${job.id}"] [data-open="${part}"]`);
  if (button) focusPut(button);
}

// Where a job still in play stands, in a few words.
const offerWhen = (job) => (job.status === "offer" ? `Offer ${shortDate(jobDay(job, job.offer_at || job.status_changed_at))}`
  : job.status === "interviewing" ? `Interviewing since ${shortDate(jobDay(job, job.interview_at || job.status_changed_at))}`
    : job.status === "responded" ? `Replied ${shortDate(jobDay(job, job.response_at || job.status_changed_at))}` : `Applied ${shortDate(appliedDay(job))}`);

// ---- Pay on one scale ----

// A step for the scale's ticks that gives a few round numbers across it.
function offerStep(span) {
  return [5e3, 1e4, 2e4, 25e3, 5e4, 1e5, 2e5, 5e5].find((step) => span / step <= 4) || 1e6;
}

// One offer's row on the scale: its posted range for a year, their base for a year where you've written it down, and
// the pay a move there would need to break even, from the lead view of Moving for it. Null when it has neither a range
// Pyrite could read nor a base. A base in another currency than the range's is left off the row.
function offerScaleRow(job) {
  const terms = job.offer_terms;
  const posted = Boolean(job.pay_low || job.pay_high);
  const currency = posted ? job.pay_currency || "USD" : terms && terms.base ? terms.currency || "USD" : null;
  const offered = terms && terms.base && (terms.currency || "USD") === currency ? termsYearly(terms) : null;
  if (!posted && !offered) return null;
  const lead = currency === "USD" && offerMove(stageDetail(job)) ? offerMove(stageDetail(job)).views[0] : null;
  return { job, currency, low: posted ? job.pay_low || job.pay_high : null, high: posted ? job.pay_high || job.pay_low : null,
    offered, even: lead ? lead.break_even : null, evenView: lead ? lead.label : "" };
}

// Pay on one scale, a row for each offer: the posted range as a bar, their base as a dot and the break-even pay as a
// line, where each is known. Each row's figures are written beside it, so the marks only show how they sit against each
// other. `names` leaves out the names and figures, for one offer's card, which says them already.
function offerScale(rows, { names = true } = {}) {
  const currency = rows[0].currency;
  const values = rows.flatMap((r) => [r.low, r.high, r.offered, r.even]).filter((v) => typeof v === "number");
  const most = Math.max(...values);
  const step = offerStep(Math.max(most - Math.min(...values), most * 0.1));
  const lo = Math.floor(Math.min(...values) / step) * step;
  const hi = Math.max(Math.ceil(most / step) * step, lo + step);
  const at = (v) => ((v - lo) / (hi - lo)) * 100;
  const ticks = [];
  for (let t = lo; t <= hi; t += step) ticks.push(t);
  const lines = () => ticks.map((t) => h("span", { class: "offer-scale-line", style: `left:${at(t)}%` }));
  return h("div", { class: `offer-scale${names ? "" : " bare"}` },
    rows.map((r) => h("div", { class: "offer-scale-row" },
      names ? h("span", { class: "offer-scale-name" }, r.job.company) : null,
      // The marks repeat what the figures say, so a screen reader gets the figures alone.
      h("div", { class: "offer-scale-track", "aria-hidden": "true" }, lines(),
        r.low !== null ? h("span", { class: `offer-scale-range${r.low === r.high ? " point" : ""}`, style: `left:${at(r.low)}%;width:${at(r.high) - at(r.low)}%`,
          title: `${r.job.company}: ${offerSpan(r.low, r.high, currency)} a year, as posted` }) : null,
        r.even ? h("span", { class: "offer-scale-even", style: `left:${at(r.even)}%`,
          title: `${r.job.company}: break-even pay there ${offerK(r.even)}, ${r.evenView.toLowerCase()}` }) : null,
        r.offered ? h("span", { class: "offer-scale-offer", style: `left:${at(r.offered)}%`,
          title: `${r.job.company}: their base, ${offerK(r.offered, currency)} a year` }) : null),
      names ? h("span", { class: "offer-scale-figure" },
        r.offered ? h("span", {}, `Base ${offerK(r.offered, currency)}`) : null,
        r.low !== null ? h("span", { class: r.offered ? "muted" : "" }, `${r.offered ? "Posted " : ""}${offerSpan(r.low, r.high, currency)}`) : null,
        r.even ? h("span", { class: "muted" }, `break-even ${offerK(r.even)}`) : null) : null)),
    h("div", { class: "offer-scale-row offer-scale-axis", "aria-hidden": "true" },
      h("div", { class: "offer-scale-ticks" }, ticks.map((t, i) => h("span", {
        class: `offer-scale-tick${i === 0 ? " first" : i === ticks.length - 1 ? " last" : ""}`, style: `left:${at(t)}%` }, offerK(t, currency))))),
    // Each mark beside its words, so a narrow screen never wraps one away from the other.
    h("p", { class: "offer-scale-key muted" },
      rows.some((r) => r.low !== null) ? h("span", {}, h("span", { class: "offer-key-range", "aria-hidden": "true" }), "The posting's range, a year") : null,
      rows.some((r) => r.offered) ? h("span", {}, h("span", { class: "offer-key-offer", "aria-hidden": "true" }), "Their base, a year") : null,
      rows.some((r) => r.even) ? h("span", {}, h("span", { class: "offer-key-even", "aria-hidden": "true" }), "Break-even pay there, after taxes and prices") : null));
}

// The scale for several offers, in the currency most of them pay in. Those it can't place are named under it.
function offerPaySection(offers) {
  const rows = offers.map(offerScaleRow).filter(Boolean);
  const counts = {};
  rows.forEach((r) => { counts[r.currency] = (counts[r.currency] || 0) + 1; });
  const currency = Object.keys(counts).sort((a, b) => counts[b] - counts[a])[0];
  const shown = rows.filter((r) => r.currency === currency);
  const left = offers.filter((job) => !shown.some((r) => r.job === job)).map((job) => {
    const paid = job.pay_low || job.pay_high ? job.pay_currency : job.offer_terms && job.offer_terms.base ? job.offer_terms.currency : "";
    return `${job.company} (${paid ? `pays in ${paid}` : "no range given and no base written down"})`;
  });
  const hint = "Each posting's range for a year, their base where you've written it down under Terms, and the break-even pay where a move has one.";
  if (!shown.length) return stageSection("Pay", null, h("p", { class: "muted" }, "None of the postings gave a range Pyrite could read, and no base is written down."));
  return stageSection("Pay", hint, h("div", { class: "panel offer-scale-box" }, offerScale(shown),
    left.length ? h("p", { class: "muted offer-small" }, `Not on the scale: ${offerList(left)}.`) : null));
}

// ---- Terms side by side ----

// What a term's cell says, with how near the answer-by date is.
function offerTermCell(job, key) {
  const said = termText(job.offer_terms, key);
  if (!said) return h("td", { class: "muted" }, "Not written down");
  return h("td", {}, said, key === "answer_by" ? [" ", offerDuePill(job.offer_terms.answer_by)] : null);
}

// Their terms in one table, an offer to a column, so each term reads across them all, with the posted range under.
function offerCompare(offers) {
  const written = offers.filter((job) => job.offer_terms).length;
  const hint = written === offers.length ? null : written
    ? "Each one's terms are written under Terms on its card below. Those with none show as not written down."
    : "None of them has its terms written down yet. Write each one's under Terms on its card below.";
  const posted = (job) => (job.pay_low || job.pay_high
    ? h("td", {}, `${offerSpan(job.pay_low || job.pay_high, job.pay_high || job.pay_low, job.pay_currency || "USD")} a year`)
    : h("td", { class: "muted" }, "Not given"));
  return stageSection("Terms", hint, h("div", { class: "table-wrap offer-compare-wrap" },
    h("table", { class: "grid offer-compare", "aria-label": "The offers' terms side by side" },
      h("thead", {}, h("tr", {}, h("td", {}), offers.map((job) => h("th", { scope: "col" },
        stageOpen(job, { class: "offer-play-name", title: "Open its panel" }, h("span", { class: "offer-co" }, job.company), h("span", { class: "offer-ti" }, job.title)))))),
      h("tbody", {},
        TERM_LABELS.map(([key, label]) => h("tr", {}, h("th", { scope: "row" }, label), offers.map((job) => offerTermCell(job, key)))),
        h("tr", {}, h("th", { scope: "row" }, "Posted range"), offers.map(posted))))));
}

// ---- One offer ----

// One offer as a card: who, the date, its terms, your notes, what the posting paid and what a move does to it, the fit,
// the employer, how it went, and taking or declining it. Every card has the same parts in the same order, so side by
// side they line up part for part.
function offerCard(job, ctx, { level = "h3", solo = false } = {}) {
  const detail = stageDetail(job);
  return h("article", { class: `panel offer-card${solo ? " solo" : ""}`, "data-offer": String(job.id) },
    offerHead(job, level),
    offerPart("Next step", "next", offerNext(job, ctx)),
    offerPart("Terms", "terms", offerTerms(job, ctx)),
    offerPart("Your notes", "notes", offerNotes(job, ctx)),
    offerPart("Pay, as posted", "", offerPay(job, detail, solo)),
    offerPart("Fit", "", offerFit(job)),
    offerPart("Employer", "", offerEmployer(job, detail, ctx)),
    offerPart("How it went", "", offerProcess(job)),
    h("div", { class: "offer-part offer-foot" }, offerAccept(job, ctx), offerDecline(job, ctx)));
}

const offerPart = (label, edit, ...body) => h("div", { class: "offer-part", "data-edit": edit || null },
  h("p", { class: "offer-label" }, label), h("div", { class: "offer-body" }, ...body));

function offerHead(job, level) {
  const where = job.location_kind === "local" ? (job.miles !== null && job.miles !== undefined ? `Local, ${milesAway(job.miles)}` : "Local")
    : job.location_kind === "remote" ? "Remote" : job.location_kind === "elsewhere" ? "Outside your area" : "";
  const flags = [
    job.status === "accepted" ? pill("good", `Accepted ${shortDate(jobDay(job, job.closed_out_at || job.status_changed_at))}`, job.closing_note || null) : null,
    job.possible_reply ? pill("warn", "Possible reply", "Mail that may be about this job") : null,
    job.scam_alert ? pill("bad", "Possible scam", scamSaid(job)) : null,
  ].filter(Boolean);
  return h("header", { class: "offer-head" },
    h(level, { class: "offer-title" }, stageOpen(job, { class: "offer-name", title: "Open its panel" },
      h("span", { class: "offer-co" }, job.company), h("span", { class: "offer-ti" }, job.title))),
    h("p", { class: "offer-where muted" }, shortPlace(job.location), where ? ` · ${where}` : ""),
    flags.length ? h("div", { class: "row" }, flags) : null,
    replyStrip(job));
}

// The date you set as the next step, which To do raises from a week before, and under Act now on the day. Without one, the editor shows
// at once, since an offer with no date is the thing to fix first.
function offerNext(job, ctx) {
  const open = ctx.memo.next || (ctx.memo.next = {});
  const saved = `${job.next_action || ""}|${job.next_action_date || ""}`;
  // An editor closes itself once what it opened on has been saved over: that's how its Save says it's done.
  if (open[job.id] !== undefined && open[job.id] !== saved) delete open[job.id];
  const day = offerStepDay(job);
  const editing = !day || open[job.id] !== undefined || offerDrafted(job, "nextText", "nextDate");
  const shown = day
    ? [h("p", { class: "offer-date" }, dayName(job.next_action_date), offerDuePill(job.next_action_date)),
      h("p", {}, job.next_action || "No step written down")]
    : h("p", { class: "callout" }, "No date yet. Write the day they need your answer by under Terms, or set a step of your own here, and To do lists it from a week before.");
  if (!editing) {
    return [shown, h("button", { class: "linkish offer-change", type: "button", "data-open": "next",
      onclick: () => offerOpenEditor(ctx, job, "next", saved) }, "Change")];
  }
  const detail = stageDetail(job);
  return [shown, detail ? mailRead(job.id, detail.mail_read) : null, stageNextStep(job, { placeholder: "e.g. Answer the offer" }),
    day ? h("button", { class: "linkish offer-change", type: "button",
      onclick: () => offerCloseEditor(ctx, job, "next", ["nextText", "nextDate"]) }, "Cancel") : null];
}

// The offer's terms as you wrote them down, which the job's panel shows too. Without any, the editor shows at once, as
// the notes' does. While a box holds unsaved text, here or in a redraw, the editor stays open.
function offerTerms(job, ctx) {
  const open = ctx.memo.terms || (ctx.memo.terms = {});
  const terms = job.offer_terms;
  const saved = JSON.stringify(terms || null);
  if (open[job.id] !== undefined && open[job.id] !== saved) delete open[job.id];
  const editing = !terms || open[job.id] !== undefined || offerDrafted(job, ...Object.values(OFFER_TERM_DRAFTS));
  const shown = terms ? h("dl", { class: "offer-terms" }, TERM_LABELS.flatMap(([key, label]) => [h("dt", {}, label),
    h("dd", { class: terms[key] ? null : "muted" }, termText(terms, key) || "Not written down")])) : null;
  if (!editing) {
    return [shown, h("button", { class: "linkish offer-change", type: "button", "data-open": "terms",
      onclick: () => offerOpenEditor(ctx, job, "terms", saved) }, "Change")];
  }
  return [shown, offerTermsForm(job, ctx)];
}

// The boxes for an offer's terms. The base is in the currency the posting pays in, or your [pay] currency.
function offerTermsForm(job, ctx) {
  const terms = job.offer_terms || {};
  const currency = terms.currency || job.pay_currency || ctx.state.pay_currency || "USD";
  const status = h("span", { class: "muted part-status", role: "status" });
  const els = {
    base: h("input", { inputmode: "decimal", autocomplete: "off", placeholder: "e.g. 158,000", "aria-label": `Base pay from ${job.company}, in ${currency}` }),
    per: h("select", { "aria-label": `Base pay from ${job.company}, per` }, h("option", { value: "year" }, "a year"), h("option", { value: "hour" }, "an hour")),
    bonus: h("input", { maxlength: String(LIMITS.bonus), placeholder: "e.g. 10% annual target, $15,000 to sign", "aria-label": `Bonus from ${job.company}` }),
    equity: h("input", { maxlength: String(LIMITS.equity), placeholder: "e.g. 4,000 RSUs over 4 years, or none", "aria-label": `Equity from ${job.company}` }),
    start: h("input", { type: "date", "aria-label": `Start date at ${job.company}` }),
    answer_by: h("input", { type: "date", "aria-label": `Day ${job.company} needs your answer by` }),
  };
  const was = { base: terms.base ? String(terms.base) : "", per: terms.per || "year", bonus: terms.bonus || "", equity: terms.equity || "",
    start: terms.start || "", answer_by: terms.answer_by || "" };
  const fields = Object.values(OFFER_TERM_DRAFTS);
  Object.entries(els).forEach(([key, el]) => keepDraft(job.id, OFFER_TERM_DRAFTS[key], el, was[key]));
  // The terms as they were when you began changing them, which the save sends so it can't replace another tab's.
  let filed = job.offer_terms || null;
  const unsaved = () => holdBase(job.id, "terms", filed, drafted(job.id, ...fields));
  Object.values(els).forEach((el) => ["input", DRAFT_MOVED].forEach((type) => el.addEventListener(type, unsaved)));
  unsaved();
  sayUnsaved(status, job.id, Object.fromEntries(Object.entries(els).map(([key, el]) => [OFFER_TERM_DRAFTS[key], el])));
  const save = h("button", { class: "btn small", type: "button", onclick: () => {
    const sent = { ...Object.fromEntries(Object.entries(els).map(([key, el]) => [key, el.value.trim()])), currency };
    return stageSave(job, save, fields, { action: "offer_terms", terms: sent, was: () => draftBase(job.id, "terms", filed) }, async () => {
      filed = sent;
      moveBase(job.id, "terms", sent);
      delete (ctx.memo.terms || {})[job.id];
      await offerSaved(job, "terms", save, "Terms saved.");
    });
  } }, "Save terms");
  const field = (label, ...controls) => h("div", { class: "offer-field" }, h("span", { class: "offer-field-label" }, label), h("div", { class: "row" }, ...controls));
  return h("div", { class: "offer-terms-form" },
    job.offer_terms ? null : h("p", { class: "muted" }, "Write them as they put them. The answer-by date becomes the next step, unless you've set one of your own."),
    h("div", { class: "offer-fields" },
      field(`Base pay, ${currency}`, els.base, els.per), field("Bonus", els.bonus), field("Equity", els.equity),
      field("Start date", els.start), field("Answer by", els.answer_by)),
    h("div", { class: "row" }, save,
      job.offer_terms ? h("button", { class: "btn small", type: "button",
        onclick: () => offerCloseEditor(ctx, job, "terms", [...fields, "terms"]) }, "Cancel") : null,
      status));
}

// Your notes, the job's own, as its panel has them: what the terms leave out. What you type here is the panel's unsaved
// text too, until you save it in either.
function offerNotes(job, ctx) {
  const open = ctx.memo.notes || (ctx.memo.notes = {});
  const editing = !job.notes || open[job.id] || offerDrafted(job, "notes");
  if (!editing) {
    return [h("p", { class: "offer-notes" }, clip(job.notes, 700)),
      h("button", { class: "linkish offer-change", type: "button", "data-open": "notes",
        onclick: () => offerOpenEditor(ctx, job, "notes", true) }, "Edit")];
  }
  const status = h("span", { class: "muted part-status", role: "status" });
  const box = h("textarea", { rows: 5, "aria-label": `Your notes on the offer from ${job.company}`, maxlength: String(LIMITS.notes),
    placeholder: "Title, benefits, time off, where you'd work, and anything else they said" });
  keepDraft(job.id, "notes", box, job.notes || "", status);
  const save = h("button", { class: "btn small", type: "button", onclick: () => stageSave(job, save, ["notes"],
    { action: "note", notes: box.value, was: () => boxBase(job.id, "notes", box) }, async () => {
      delete open[job.id];
      await offerSaved(job, "notes", save, "Notes saved.");
    }) }, "Save notes");
  return [job.notes ? null : h("p", { class: "muted" }, "The figures go under Terms. Anything else they offered goes here."),
    box,
    h("div", { class: "row" }, save,
      job.notes ? h("button", { class: "btn small", type: "button", onclick: () => offerCloseEditor(ctx, job, "notes", ["notes"]) }, "Cancel") : null,
      status)];
}

// Their base against the posting's range, once both are known in one currency, in whole thousands.
function offerAgainstPosted(job) {
  const terms = job.offer_terms;
  const yearly = termsYearly(terms);
  const currency = job.pay_currency || "USD";
  if (!yearly || !(job.pay_low || job.pay_high) || (terms.currency || "USD") !== currency) return null;
  const [low, high] = [job.pay_low || job.pay_high, job.pay_high || job.pay_low];
  const [over, under] = [Math.round((yearly - high) / 1000), Math.round((low - yearly) / 1000)];
  const said = over > 0 ? `${offerK(over * 1000, currency)} above the top of the posted range`
    : under > 0 ? `${offerK(under * 1000, currency)} below the bottom of the posted range` : "inside the posted range";
  return h("p", {}, `Their base, ${offerK(yearly, currency)} a year, is ${said}.`);
}

// The posting's pay as it gave it, and as a year's when it gave it by the hour, week or month, which is how the scale
// and Moving for it count it. Then their base against it, where you've written one down.
function offerPay(job, detail, solo) {
  const short = shortPay(job.comp);
  const read = Boolean(job.pay_low || job.pay_high);
  const per = /\/(hr|wk|mo)/.test(short);
  const year = read ? offerSpan(job.pay_low || job.pay_high, job.pay_high || job.pay_low, job.pay_currency || "USD") : "";
  const row = solo ? offerScaleRow(job) : null;
  return [
    job.comp ? h("p", { class: read ? "offer-figure" : "", title: job.comp }, read ? short : clip(short, 160),
      read ? h("span", { class: "muted" }, per ? ` · about ${year} a year` : " a year") : null)
      : h("p", { class: "muted" }, "The posting gave no pay."),
    offerAgainstPosted(job),
    offerMoving(job, detail),
    // One offer's own scale, once there's more on it than the range: their base, or a move's break-even.
    row && row.low !== null && (row.offered || row.even) ? offerScale([row], { names: false }) : null,
  ];
}

// Moving for it, cut to what bears on the decision: the break-even and what the range is worth at home. The job's
// panel has both views of prices and the taxes on each side.
function offerMoving(job, detail) {
  if (job.location_kind === "local" || job.location_kind === "remote") return null;
  if (!detail) return h("p", { class: "muted" }, "Working out what it's worth there…");
  const r = detail.relocation;
  if (!r) return null;
  if (r.problem) {
    return h("p", { class: "muted" }, r.problem, r.there ? [" ", h("button", { class: "linkish offer-change", type: "button",
      onclick: () => showTab("settings/relocation") }, "Open Settings › Relocation")] : null);
  }
  const lead = r.views[0];
  return h("div", { class: "offer-move" },
    h("p", {}, r.summary, r.home.pay ? null : [" ", h("button", { class: "linkish offer-change", type: "button", onclick: () => showTab("settings/relocation") }, "Open Settings › Relocation")]),
    lead.points.length > 1 && r.home.pay ? h("p", { class: "muted" }, `Against your own pay, in home dollars: ${lead.points
      .map((p) => `${p.label.toLowerCase()} ${signedPercent(p.change)}`).join(", ")}.`) : null,
    h("p", { class: "muted offer-small" }, "The posting's range only. Both views of prices, and the taxes, are under Moving for it on its panel."));
}

function offerFit(job) {
  if (!job.fit) return h("p", { class: "muted" }, "Not judged.");
  return h("p", {}, fitPill(job), " ",
    job.fit_reason ? h("span", { title: job.fit_reason.length > 240 ? job.fit_reason : null }, clip(job.fit_reason, 240)) : null);
}

// What the research on the employer found, in short, with the rest a click away and every point linked to its source.
// Without research, the button to start it and the review sites to read yourself.
function offerEmployer(job, detail, ctx) {
  if (!detail) return h("p", { class: "muted" }, "Loading…");
  const c = detail.culture;
  const links = (detail.culture_links || []).filter((link) => safeHref(link.url));
  const report = c && c.report;
  const running = Boolean(c && c.state === "running");
  const sources = report ? new Map(report.sources.map((s) => [s.n, s])) : new Map();
  const cite = (n) => {
    const source = sources.get(n);
    const href = source && safeHref(source.url);
    return href ? h("a", { class: "cite", href, target: "_blank", rel: "noopener noreferrer", title: source.title }, `[${n}]`) : null;
  };
  const points = (section) => h("ul", {}, section.points.map((point) => h("li", {}, point.text, point.sources.map(cite))));
  const said = running ? `Claude is researching it, started ${ago(c.started_at)}.`
    : c && c.state === "failed" ? `The last try didn't finish: ${c.detail}`
      : report ? `Researched ${ago(report.generated_at)}${c.stale ? ", so it may be out of date" : ""}. Open a source before relying on a point.`
        : c ? "Not researched yet." : "Nothing on file for this employer.";
  const start = c ? h("button", { class: "btn small", type: "button", disabled: running || inDemo(), title: demoTitle(), onclick: async () => {
    start.disabled = true;
    try {
      await api(`/api/job/${job.id}/culture`, {});
    } catch (err) {
      start.disabled = false;
      toast(`${job.company}: ${err.message}`);
      return;
    }
    toast(`Researching ${job.company}. It takes a few minutes.`);
    await refresh();
  } }, running ? "Researching…" : report ? "Research again" : "Research with Claude") : null;
  const [first, ...rest] = report ? report.sections : [];
  const open = ctx.memo.research || (ctx.memo.research = {});
  const more = rest.length ? h("details", { open: open[job.id] ? true : null }, h("summary", {}, `More: ${rest.map((s) => s.heading).join(" · ")}`),
    rest.map((section) => [h("p", { class: "offer-sub" }, section.heading), points(section)])) : null;
  if (more) more.addEventListener("toggle", () => { open[job.id] = more.open; });
  const none = report ? report.nothing_found || [] : [];
  return h("div", { class: "offer-research" },
    h("p", { class: c && c.state === "failed" ? "error" : "muted" }, said),
    first ? [h("p", { class: "offer-sub" }, first.heading), points(first)] : null,
    more,
    none.length ? h("p", { class: "muted offer-small" }, `Found nothing on ${offerList(none.map((s) => s.toLowerCase()))}, which means nothing turned up, not that the record is clean.`) : null,
    start ? h("div", { class: "row" }, start) : null,
    links.length ? h("p", { class: "muted offer-small" }, "Reviews: ",
      links.flatMap((link, i) => [i ? " · " : "", h("a", { href: safeHref(link.url), target: "_blank", rel: "noopener noreferrer" }, link.name)])) : null);
}

// The milestones from applying to the offer, and to taking it, and how long it took, which says something about how
// they decide.
function offerProcess(job) {
  const steps = [...OFFER_STEPS, ...(job.status === "accepted" ? [["closed_out_at", "Accepted"]] : [])].filter(([key]) => job[key]);
  const took = job.applied_at && job.offer_at ? offerDaysBetween(appliedDay(job), jobDay(job, job.offer_at)) : null;
  const said = [took !== null ? `It took ${plural(took, "day")} from applying.` : "",
    job.offer_at ? `The offer came ${dueText(jobDay(job, job.offer_at))}.` : ""].filter(Boolean).join(" ");
  return [
    steps.length ? h("ol", { class: "offer-steps" }, steps.map(([key, label]) => h("li", {},
      h("span", {}, label), h("time", { datetime: jobDay(job, job[key]) }, shortDate(jobDay(job, job[key])))))) : null,
    said ? h("p", { class: "muted" }, said) : null,
  ];
}

// Taking it: the job moves to Closed as accepted, with your note in its timeline, and this page turns to wrapping up
// the search. It's folded away so it can't be pressed in passing, and asks first, as the job's panel does.
function offerAccept(job, ctx) {
  const open = ctx.memo.accept || (ctx.memo.accept = {});
  const note = h("input", { "aria-label": `A note on taking the offer from ${job.company}`, maxlength: String(LIMITS.note),
    placeholder: "What you agreed, for its timeline (optional)" });
  keepDraft(job.id, "acceptNote", note, "");
  const go = h("button", { class: "btn primary", type: "button", onclick: () => window.confirm(acceptQuestion(job))
    && stageSave(job, go, ["acceptNote"], { action: "accept", note: note.value.trim() }, async () => {
      toast(`Took the offer from ${stageNamed(job)}. This page now lists what's left to wrap up.${replyStays(job, { action: "accept" })}`, undoOf(job.id));
      await refresh();
    }) }, "Accept");
  const fold = h("details", { class: "offer-decline offer-accept", open: open[job.id] || offerDrafted(job, "acceptNote") },
    h("summary", {}, "Accept this offer"),
    h("div", { class: "offer-decline-form" }, note, go));
  fold.addEventListener("toggle", () => { open[job.id] = fold.open; });
  return fold;
}

// Declining moves the job to Closed as withdrawn, with your note as the reason. It's folded away so it can't be
// pressed in passing, and asks first. The note is the panel's note for an update.
function offerDecline(job, ctx) {
  const open = ctx.memo.decline || (ctx.memo.decline = {});
  const note = h("input", { "aria-label": `Why you're declining the offer from ${job.company}`, maxlength: String(LIMITS.note),
    placeholder: "Why, for the Closed tab (optional)" });
  keepDraft(job.id, "update", note, "");
  const go = h("button", { class: "btn danger", type: "button", onclick: () => {
    const why = note.value.trim();
    if (!window.confirm(`Decline the offer from ${job.company}?\n\nThe job moves to Closed as withdrawn${why ? ", with your note" : ""}.`)) return;
    stageSave(job, go, ["update"], { action: "status", status: "withdrawn", note: why }, async () => {
      toast(`Declined the offer from ${stageNamed(job)}. It's under Closed now.${replyStays(job, { action: "status" })}`, undoOf(job.id));
      await refresh();
    });
  } }, "Decline");
  const fold = h("details", { class: "offer-decline", open: open[job.id] || offerDrafted(job, "update") },
    h("summary", {}, "Decline this offer"),
    h("div", { class: "offer-decline-form" }, note, go));
  fold.addEventListener("toggle", () => { open[job.id] = fold.open; });
  return fold;
}

// ---- Still in play ----

// One job that could still turn into an offer: where it stands, its next step, and whether you've told it about yours.
// `look` fetches its record to see whether you've told it since the offer came, which only matters once it's shown.
function offerPlayRow(job, first, since, look) {
  const late = first && offerStepDay(job) > first;
  // The timeline is newest first, so the first in it is the latest. Another note to them, such as a thank-you, isn't this news.
  const detail = look && job.reached_out && since ? stageDetail(job) : null;
  const last = detail ? detail.events.find((e) => e.kind === "reached_out" && (e.detail || "").endsWith(OFFER_TOLD)) : null;
  const told = last && last.ts >= since ? last : null;
  const act = told ? pill("info", `Told them ${shortDate(told.ts)}`, told.detail || null)
    : job.applied_at ? stageAct(job, "I told them", { action: "reached_out", date: "", to: "", note: OFFER_TOLD }, {
      cls: "btn small", done: `Logged in the timeline of ${job.company}.`,
      title: "Logs in its timeline that you told them about your offer today. Pyrite sends nothing." }) : null;
  return h("li", { class: "offer-play-row", "data-job": String(job.id) },
    stageIcon(STAGE_ICONS[job.status], 24),
    h("div", { class: "offer-play-main" },
      stageOpen(job, { class: "offer-play-name" }, h("span", { class: "offer-co" }, job.company), h("span", { class: "offer-ti" }, job.title)),
      h("p", { class: "offer-play-meta" }, h("span", {}, offerWhen(job)),
        offerStepDay(job) ? h("span", {}, `Next: ${job.next_action || "next step"}, ${shortDate(job.next_action_date)}`) : null,
        stepDuePill(job),
        late ? pill("warn", `After ${shortDate(first)}`, `This comes after ${dayName(first)}, the first day an offer needs you by. Ask whether they can move sooner.`) : null)),
    act ? h("div", { class: "offer-play-act" }, act) : null);
}

// The jobs still in play as a list, the nearest to an offer shown and the applications waiting folded, since there can
// be dozens. A folded group's rows are only drawn while it's open: a closed fold's buttons can still take focus in
// Chromium, and J and K would walk into them unseen. `row` draws each job.
function offerPlayList(ctx, jobs, row) {
  const soonest = (a, b) => offerByDate(offerStepDay(a), offerStepDay(b));
  const near = ["offer", "interviewing", "responded"].flatMap((status) => jobs.filter((j) => j.status === status).sort(soonest));
  // Waiting oldest first, as the board has them, since those have waited longest for news.
  const waiting = jobs.filter((j) => j.status === "applied").sort((a, b) => offerByDate(a.applied_at, b.applied_at));
  const fold = waiting.length ? h("details", { class: "offer-wait", open: ctx.memo.waitOpen ? true : null },
    h("summary", {}, `${plural(waiting.length, "application")} waiting to hear`),
    ctx.memo.waitOpen ? h("ul", { class: "offer-play" }, waiting.map(row)) : null) : null;
  if (fold) {
    fold.addEventListener("toggle", () => {
      // A fold drawn open fires this too, so only a change of yours draws the page again.
      if (Boolean(ctx.memo.waitOpen) === fold.open) return;
      ctx.memo.waitOpen = fold.open;
      ctx.redraw();
      const summary = $("stage-page").querySelector(".offer-wait summary");
      if (summary) summary.focus();
    });
  }
  return [near.length ? h("ul", { class: "offer-play" }, near.map(row)) : null, fold];
}

// How many are at each stage, as "2 interviewing, 1 replied and 4 waiting to hear".
const offerCounts = (jobs) => offerList([["offer", "with an offer"], ["interviewing", "interviewing"], ["responded", "replied"], ["applied", "waiting to hear"]]
  .map(([status, word]) => [jobs.filter((j) => j.status === status).length, word]).filter(([count]) => count).map(([count, word]) => `${count} ${word}`));

function offerInPlay(ctx, offers) {
  const jobs = ctx.state.jobs.filter((j) => OFFER_PLAY.includes(j.status));
  if (!jobs.length) {
    return stageSection("Still in play", null, h("p", { class: "muted" }, "Nothing else is in play: no application is waiting to hear, replied or interviewing."));
  }
  const first = offerFirstAnswer(offers);
  // The latest one's day: each offer is news of its own to tell.
  const since = offers.map((j) => j.offer_at || j.status_changed_at).filter(Boolean).sort().pop() || null;
  return stageSection("Still in play",
    `${capitalized(offerCounts(jobs))}. An offer is news to tell them: ask where they stand and whether they can decide sooner. Pyrite sends nothing: once you've told one, I told them logs it in its timeline.`,
    h("div", { class: "panel offer-play-box" }, offerPlayList(ctx, jobs, (job) => offerPlayRow(job, first, since, true))));
}

// What Pyrite does with each answer.
const offerAnswers = () => stageSection("When you answer", null, h("ul", { class: "offer-answers" },
  h("li", {}, h("strong", {}, "Taking it. "), "Accept this offer, at the foot of its card, moves it to Closed as accepted. This page then lists the jobs still in play, to withdraw from once you've told each employer, and the drafts not sent."),
  h("li", {}, h("strong", {}, "Asking for more. "), "Note what you asked for, and make the day they'll answer the next step."),
  h("li", {}, h("strong", {}, "Declining it. "), "Decline this offer, at the foot of its card, moves it to Closed as withdrawn, with your note as the reason.")));

// ---- After you take one ----

// The offer you took, with what you agreed: its terms and your notes, still editable, and how it went. Reopen puts it
// back to an offer, if it fell through.
function offerTakenCard(job, ctx) {
  const reopen = stageAct(job, "Reopen as an offer", { action: "reopen", note: "" }, { cls: "btn small",
    ask: `Put the offer from ${job.company} back to Offer?\n\nAnything you withdrew from or passed on since stays closed: reopen each from its panel.`,
    done: `${stageNamed(job)} is back at Offer.` });
  return h("article", { class: "panel offer-card solo offer-taken", "data-offer": String(job.id) },
    offerHead(job, "h3"),
    offerPart("Terms", "terms", offerTerms(job, ctx)),
    offerPart("Your notes", "notes", offerNotes(job, ctx)),
    offerPart("How it went", "", offerProcess(job)),
    h("div", { class: "offer-part offer-foot" }, h("div", { class: "row" }, reopen,
      h("span", { class: "muted offer-small" }, "If it fell through, this puts it back among your offers."))));
}

// One job to close now that you've taken an offer: where it stands, and the button that records closing it.
function offerWrapRow(job, note) {
  const offer = job.status === "offer";
  const close = stageAct(job, offer ? "Decline" : "Withdraw", { action: "status", status: "withdrawn", note }, { cls: "btn small",
    ask: `Record that you ${offer ? "declined the offer from" : "withdrew from"} ${job.company}?\n\nPyrite tells them nothing, so tell them yourself first. Reopen it from Closed if you change your mind.`,
    done: `${stageNamed(job)} is under Closed now, as withdrawn.` });
  return h("li", { class: "offer-play-row", "data-job": String(job.id) },
    stageIcon(STAGE_ICONS[job.status], 24),
    h("div", { class: "offer-play-main" },
      stageOpen(job, { class: "offer-play-name" }, h("span", { class: "offer-co" }, job.company), h("span", { class: "offer-ti" }, job.title)),
      h("p", { class: "offer-play-meta" }, h("span", {}, offerWhen(job)),
        offerStepDay(job) ? h("span", {}, `Next: ${job.next_action || "next step"}, ${shortDate(job.next_action_date)}`) : null)),
    h("div", { class: "offer-play-act" }, close));
}

// What's still open after taking an offer: the applications still in play, the drafts not sent, and the daily run.
function offerWrapUp(ctx, taken) {
  const others = ctx.state.jobs.filter((j) => j.id !== taken.id);
  const play = others.filter((j) => j.status === "offer" || OFFER_PLAY.includes(j.status));
  const unsent = others.filter((j) => OFFER_UNSENT.includes(j.status));
  const note = `Took the offer from ${taken.company}.`;
  const unread = play.filter((j) => j.possible_reply).length;
  const all = play.length > 1 ? stageAct(taken, `Withdraw from all ${play.length}`, { action: "wrap_up", which: "applications" }, { cls: "btn",
    ask: `Record that you withdrew from all ${play.length} still in play?\n\nEach moves to Closed as withdrawn, with a note that you took the offer from ${taken.company}. Pyrite tells none of them: tell each employer yourself first.${
      unread ? `\n\n${unread} of them ${unread === 1 ? "has" : "have"} mail you haven't read, and this takes it off To do.` : ""}`,
    done: `Withdrew from ${plural(play.length, "job")}. They're under Closed now.` }) : null;
  const names = unsent.length <= 4 ? offerList(unsent.map((j) => j.company))
    : `${unsent.slice(0, 3).map((j) => j.company).join(", ")} and ${unsent.length - 3} more`;
  return [
    // It may take the offer back, or move the start.
    taken.possible_reply ? h("div", { class: "callout" }, h("strong", {}, `Read the mail from ${taken.company} first`),
      h("p", {}, "If the offer fell through, use Reopen as an offer instead, and withdraw from nothing.")) : null,
    stageSection("Still in play",
      play.length ? `${capitalized(offerCounts(play))}. Withdrawing is something you tell each employer. Once you have, record it here, one at a time or all at once. Pyrite sends nothing.` : null,
      play.length ? h("div", { class: "panel offer-play-box" }, offerPlayList(ctx, play, (job) => offerWrapRow(job, note)), all ? h("div", { class: "row offer-wrap-all" }, all) : null)
        : h("p", { class: "muted" }, "Nothing else is in play: every application you sent is closed.")),
    unsent.length ? stageSection("Drafts not sent",
      `${plural(unsent.length, "draft")} ${unsent.length === 1 ? "hasn't" : "haven't"} gone out: ${names}. Passing on them stops the daily run writing or fixing them, and Undo pass on a job's panel puts it back.`,
      h("div", { class: "row" }, stageAct(taken, unsent.length === 1 ? "Pass on it" : `Pass on all ${unsent.length}`, { action: "wrap_up", which: "drafts" }, { cls: "btn",
        ask: `Pass on ${unsent.length === 1 ? "the draft" : `all ${unsent.length} drafts`} not sent?\n\nEach moves to Closed as passed, with a note that you took the offer from ${taken.company}.`,
        done: `Passed on ${plural(unsent.length, "draft")}.` }))) : null,
    stageSection("The daily run", null,
      h("p", { class: "muted" }, ctx.state.paused ? "The daily runs are paused, so they don't read the boards or tailor anything on your Claude plan."
        : "If it's scheduled, it still reads the boards each morning and tailors the best new postings, on your Claude plan. Pause it once you're done looking."),
      h("div", { class: "row" }, h("button", { class: "btn", type: "button", onclick: () => showTab("settings/run") },
        ctx.state.paused ? "Open Settings › Daily run" : "Pause the daily runs"))),
  ];
}

stagePage("offer", {
  lede(ctx) {
    const taken = offerTaken(ctx);
    if (taken) {
      const start = taken.offer_terms && taken.offer_terms.start;
      const open = ctx.state.jobs.some((j) => j.id !== taken.id && (j.status === "offer" || OFFER_PLAY.includes(j.status) || OFFER_UNSENT.includes(j.status)));
      return `You took the offer from ${taken.company}${start ? `, starting ${dayName(start)}` : ""}. ${open ? "Wrap up what's still open." : "Nothing else is open."}`;
    }
    const offers = offerSorted(ctx.jobs);
    if (!offers.length) return "Where an offer comes to be weighed and answered.";
    const first = offerFirstDate(offers);
    const others = ctx.state.jobs.some((j) => OFFER_PLAY.includes(j.status));
    if (offers.length === 1) {
      const todo = [first ? "" : "set the day they need an answer by", offers[0].offer_terms ? "" : "write down its terms", "weigh it",
        others ? "tell the others still in play" : ""];
      return `An offer from ${offers[0].company}${first ? `, with ${offerStepDay(offers[0]) === first ? "its next step" : "your answer due"} ${dueText(first)}` : ""}. ${capitalized(offerList(todo.filter(Boolean)))}.`;
    }
    return first ? `${offers.length} offers to weigh side by side. The first date is ${dayName(first)}, ${dueText(first)}.`
      : `${offers.length} offers to weigh side by side. Set the day each needs an answer by.`;
  },
  empty(ctx) {
    // Once you've taken one, the page wraps up the search instead.
    if (offerTaken(ctx)) return "";
    const count = (status) => ctx.state.jobs.filter((j) => j.status === status).length;
    const [talking, replied] = [count("interviewing"), count("responded")];
    const near = [talking ? `${plural(talking, "job")} ${talking === 1 ? "is" : "are"} interviewing` : "",
      replied ? `${plural(replied, "job")} ${replied === 1 ? "has" : "have"} replied` : ""].filter(Boolean);
    return `No offers yet.${near.length ? ` ${capitalized(offerList(near))}.` : ""} When one comes, log it with Offer on the job's panel, and it's weighed here.`;
  },
  render(ctx) {
    const taken = offerTaken(ctx);
    if (taken) {
      return h("div", { class: "offer-split" },
        h("div", { class: "offer-split-main" }, offerTakenCard(taken, ctx)),
        h("div", { class: "offer-split-side" }, offerWrapUp(ctx, taken)));
    }
    const offers = offerSorted(ctx.jobs);
    if (offers.length === 1) {
      return h("div", { class: "offer-split" },
        h("div", { class: "offer-split-main" }, offerCard(offers[0], ctx, { solo: true })),
        h("div", { class: "offer-split-side" }, offerInPlay(ctx, offers), offerAnswers()));
    }
    return [
      offerCompare(offers),
      offerPaySection(offers),
      stageSection("Side by side", null, h("div", { class: "offer-cards" }, offers.map((job) => offerCard(job, ctx, { level: "h4" })))),
      h("div", { class: "offer-split offer-after" },
        h("div", { class: "offer-split-main" }, offerInPlay(ctx, offers)),
        h("div", { class: "offer-split-side" }, offerAnswers())),
    ];
  },
});
