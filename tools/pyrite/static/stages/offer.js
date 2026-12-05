"use strict";
// Offer: a decision. One offer is laid out to decide on, beside the jobs still in play elsewhere, since an offer is
// news worth telling them. Two or more stand side by side, each part of one lined up with the same part of the others,
// under one scale of their posted pay. Pyrite records the posting, not the offer: what they offered goes in your notes,
// which this page edits as the job's panel does. The only status for an offer is declining it, and taking one has none,
// so the page says what to do instead rather than pretending.

// The stages that could still end in an offer, nearest to one first.
const OFFER_PLAY = ["interviewing", "responded", "applied"];
// The milestones the state dates, in the order they come.
const OFFER_STEPS = [["applied_at", "Applied"], ["response_at", "Replied"], ["interview_at", "Interview"], ["offer_at", "Offer"]];
// What I told them writes in a job's timeline.
const OFFER_TOLD = "Told them about an offer.";

// Two dates in order, soonest first and none last. An ISO date sorts as text, but by code point: localeCompare puts
// punctuation before digits, which would bring the jobs with no date to the top.
const offerByDate = (a, b) => (a === b ? 0 : !a ? 1 : !b ? -1 : a < b ? -1 : 1);

// Offers in the order they need you: the soonest date first, then the oldest offer.
const offerSorted = (jobs) => [...jobs].sort((a, b) => offerByDate(a.next_action_date, b.next_action_date)
  || offerByDate(a.offer_at, b.offer_at));

// The first date set on any offer, which the jobs still in play are measured against.
const offerFirstDate = (jobs) => jobs.map((j) => j.next_action_date).filter(Boolean).sort()[0] || null;

// "a", "a and b", "a, b and c".
const offerList = (items) => (items.length < 2 ? items.join("") : `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`);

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
const offerDrafted = (job, ...fields) => fields.some((field) => field in (drafts.get(job.id) || {}));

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

// ---- Pay on one scale ----

// A step for the scale's ticks that gives a few round numbers across it.
function offerStep(span) {
  return [5e3, 1e4, 2e4, 25e3, 5e4, 1e5, 2e5, 5e5].find((step) => span / step <= 4) || 1e6;
}

// One offer's row on the scale: its posted range for a year, and the pay a move there would need to break even, from
// the lead view of Moving for it. Null when the posting gave no pay Pyrite could read.
function offerScaleRow(job) {
  if (!job.pay_low && !job.pay_high) return null;
  const currency = job.pay_currency || "USD";
  const lead = currency === "USD" && offerMove(stageDetail(job)) ? offerMove(stageDetail(job)).views[0] : null;
  return { job, currency, low: job.pay_low || job.pay_high, high: job.pay_high || job.pay_low,
    even: lead ? lead.break_even : null, evenView: lead ? lead.label : "" };
}

// Posted pay on one scale, a row for each offer, with the break-even pay marked where a move has one. Each row's
// figures are written beside it, so the bars only show how the ranges sit against each other and the break-even.
// `names` leaves out the names and figures, for one offer's card, which says them already.
function offerScale(rows, { names = true } = {}) {
  const currency = rows[0].currency;
  const values = rows.flatMap((r) => [r.low, r.high, r.even]).filter((v) => typeof v === "number");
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
      // The bars repeat what the figures say, so a screen reader gets the figures alone.
      h("div", { class: "offer-scale-track", "aria-hidden": "true" }, lines(),
        h("span", { class: `offer-scale-range${r.low === r.high ? " point" : ""}`, style: `left:${at(r.low)}%;width:${at(r.high) - at(r.low)}%`,
          title: `${r.job.company}: ${offerSpan(r.low, r.high, currency)} a year, as posted` }),
        r.even ? h("span", { class: "offer-scale-even", style: `left:${at(r.even)}%`,
          title: `${r.job.company}: break-even pay there ${offerK(r.even)}, ${r.evenView.toLowerCase()}` }) : null),
      names ? h("span", { class: "offer-scale-figure" }, h("span", {}, offerSpan(r.low, r.high, currency)),
        r.even ? h("span", { class: "muted" }, `break-even ${offerK(r.even)}`) : null) : null)),
    h("div", { class: "offer-scale-row offer-scale-axis", "aria-hidden": "true" },
      h("div", { class: "offer-scale-ticks" }, ticks.map((t, i) => h("span", {
        class: `offer-scale-tick${i === 0 ? " first" : i === ticks.length - 1 ? " last" : ""}`, style: `left:${at(t)}%` }, offerK(t, currency))))),
    // Each mark beside its words, so a narrow screen never wraps one away from the other.
    h("p", { class: "offer-scale-key muted" },
      h("span", {}, h("span", { class: "offer-key-range", "aria-hidden": "true" }), "The posting's range, a year"),
      rows.some((r) => r.even) ? h("span", {}, h("span", { class: "offer-key-even", "aria-hidden": "true" }), "Break-even pay there, after taxes and prices") : null));
}

// The scale for several offers, in the currency most of them pay in. Those it can't place are named under it.
function offerPaySection(offers) {
  const rows = offers.map(offerScaleRow).filter(Boolean);
  const counts = {};
  rows.forEach((r) => { counts[r.currency] = (counts[r.currency] || 0) + 1; });
  const currency = Object.keys(counts).sort((a, b) => counts[b] - counts[a])[0];
  const shown = rows.filter((r) => r.currency === currency);
  const left = offers.filter((job) => !shown.some((r) => r.job === job))
    .map((job) => `${job.company} (${job.pay_low || job.pay_high ? `pays in ${job.pay_currency}` : "no range given"})`);
  const hint = "Each posting's range for a year. What they actually offered is in your notes on each, since Pyrite keeps only the posting.";
  if (!shown.length) return stageSection("Pay, as posted", null, h("p", { class: "muted" }, "None of the postings gave a range Pyrite could read."));
  return stageSection("Pay, as posted", hint, h("div", { class: "panel offer-scale-box" }, offerScale(shown),
    left.length ? h("p", { class: "muted offer-small" }, `Not on the scale: ${offerList(left)}.`) : null));
}

// ---- One offer ----

// One offer as a card: who, the date, your notes on its terms, what the posting paid and what a move does to it, the
// fit, the employer, how it went, and declining. Every card has the same parts in the same order, so side by side
// they line up part for part.
function offerCard(job, ctx, { level = "h3", solo = false } = {}) {
  const detail = stageDetail(job);
  return h("article", { class: `panel offer-card${solo ? " solo" : ""}`, "data-offer": String(job.id) },
    offerHead(job, level),
    offerPart("Next step", "next", offerNext(job, ctx)),
    offerPart("Your notes", "notes", offerNotes(job, ctx)),
    offerPart("Pay, as posted", "", offerPay(job, detail, solo)),
    offerPart("Fit", "", offerFit(job)),
    offerPart("Employer", "", offerEmployer(job, detail, ctx)),
    offerPart("How it went", "", offerProcess(job)),
    h("div", { class: "offer-part offer-foot" }, offerDecline(job, ctx)));
}

const offerPart = (label, edit, ...body) => h("div", { class: "offer-part", "data-edit": edit || null },
  h("p", { class: "offer-label" }, label), h("div", { class: "offer-body" }, ...body));

function offerHead(job, level) {
  const where = job.location_kind === "local" ? (job.miles !== null && job.miles !== undefined ? `Local, ${milesAway(job.miles)}` : "Local")
    : job.location_kind === "remote" ? "Remote" : job.location_kind === "elsewhere" ? "Outside your area" : "";
  const flags = [
    job.possible_reply ? pill("warn", "Possible reply", "Mail that may be about this job. Open its panel to read it.") : null,
    job.scam_alert ? pill("bad", "Possible scam", `Mail naming this company looked like a scam: ${job.scam_alert.reasons.join("; ")}`) : null,
  ].filter(Boolean);
  return h("header", { class: "offer-head" },
    h(level, { class: "offer-title" }, stageOpen(job, { class: "offer-name", title: "Open its panel" },
      h("span", { class: "offer-co" }, job.company), h("span", { class: "offer-ti" }, job.title))),
    h("p", { class: "offer-where muted" }, shortPlace(job.location), where ? ` · ${where}` : ""),
    flags.length ? h("div", { class: "row" }, flags) : null);
}

// The date you set as the next step, which is when To do raises it under Act now. Without one, the editor shows
// at once, since an offer with no date is the thing to fix first.
function offerNext(job, ctx) {
  const open = ctx.memo.next || (ctx.memo.next = {});
  const saved = `${job.next_action || ""}|${job.next_action_date || ""}`;
  // An editor closes itself once what it opened on has been saved over: that's how its Save says it's done.
  if (open[job.id] !== undefined && open[job.id] !== saved) delete open[job.id];
  const editing = !job.next_action_date || open[job.id] !== undefined || offerDrafted(job, "nextText", "nextDate");
  const shown = job.next_action_date
    ? [h("p", { class: "offer-date" }, dayName(job.next_action_date), offerDuePill(job.next_action_date)),
      h("p", {}, job.next_action || "No step written down")]
    : h("p", { class: "callout" }, "No date yet. Set the day they need your answer by, and To do lists it under Act now when it comes.");
  if (!editing) {
    return [shown, h("button", { class: "linkish offer-change", type: "button", "data-open": "next",
      onclick: () => offerOpenEditor(ctx, job, "next", saved) }, "Change")];
  }
  return [shown, stageNextStep(job, { placeholder: "e.g. Answer the offer" }),
    job.next_action_date ? h("button", { class: "linkish offer-change", type: "button",
      onclick: () => offerCloseEditor(ctx, job, "next", ["nextText", "nextDate"]) }, "Cancel") : null];
}

// Your notes, the job's own, as its panel has them: the one place the offer's terms can go. What you type here is the
// panel's unsaved text too, until you save it in either.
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
    placeholder: "Base pay, bonus, equity, start date, title, benefits, time off, where you'd work, and when they need an answer" });
  keepDraft(job.id, "notes", box, job.notes || "", status);
  const save = h("button", { class: "btn small", type: "button", onclick: async () => {
    save.disabled = true;
    try {
      await api(`/api/job/${job.id}/action`, { action: "note", notes: box.value });
    } catch (err) {
      save.disabled = false;
      toast(`${job.company}: ${err.message}`);
      return;
    }
    forgetDraft(job.id, ["notes"]);
    delete open[job.id];
    await refresh();
  } }, "Save notes");
  return [job.notes ? null : h("p", { class: "muted" }, "Pyrite keeps the posting's range, not the offer. Write what they offered here, as they put it."),
    box,
    h("div", { class: "row" }, save,
      job.notes ? h("button", { class: "btn small", type: "button", onclick: () => offerCloseEditor(ctx, job, "notes", ["notes"]) }, "Cancel") : null,
      status)];
}

// The posting's pay as it gave it, and as a year's when it gave it by the hour, week or month, which is how the scale
// and Moving for it count it.
function offerPay(job, detail, solo) {
  const short = shortPay(job.comp);
  const read = Boolean(job.pay_low || job.pay_high);
  const per = /\/(hr|wk|mo)/.test(short);
  const year = read ? offerSpan(job.pay_low || job.pay_high, job.pay_high || job.pay_low, job.pay_currency || "USD") : "";
  return [
    job.comp ? h("p", { class: read ? "offer-figure" : "", title: job.comp }, read ? short : clip(short, 160),
      read ? h("span", { class: "muted" }, per ? ` · about ${year} a year` : " a year") : null)
      : h("p", { class: "muted" }, "The posting gave no pay."),
    offerMoving(job, detail, solo),
  ];
}

// Moving for it, cut to what bears on the decision: the break-even and what the range is worth at home. The job's
// panel has both views of prices and the taxes on each side.
function offerMoving(job, detail, solo) {
  if (job.location_kind === "local" || job.location_kind === "remote") return null;
  if (!detail) return h("p", { class: "muted" }, "Working out what it's worth there…");
  const r = detail.relocation;
  if (!r) return null;
  if (r.problem) {
    return h("p", { class: "muted" }, r.problem, r.there ? [" ", h("button", { class: "linkish offer-change", type: "button",
      onclick: () => showTab("settings/relocation") }, "Open Settings › Relocation")] : null);
  }
  const lead = r.views[0];
  const row = offerScaleRow(job);
  return h("div", { class: "offer-move" },
    h("p", {}, r.summary),
    lead.points.length > 1 ? h("p", { class: "muted" }, `Against your take-home now, in home dollars: ${lead.points
      .map((p) => `${p.label.toLowerCase()} ${signedPercent(p.change)}`).join(", ")}.`) : null,
    solo && row && row.even ? offerScale([row], { names: false }) : null,
    h("p", { class: "muted offer-small" }, "Base pay only. Both views of prices, and the taxes, are under Moving for it on its panel."));
}

function offerFit(job) {
  if (!job.fit) return h("p", { class: "muted" }, "Not judged.");
  return h("p", {}, pill(FIT_TONE[job.fit] || "muted", job.fit === "skip" ? "Skip" : `${capitalized(job.fit)} fit`), " ",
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

// The milestones from applying to the offer, and how long it took, which says something about how they decide.
function offerProcess(job) {
  const steps = OFFER_STEPS.filter(([key]) => job[key]);
  const took = job.applied_at && job.offer_at ? offerDaysBetween(job.applied_at, job.offer_at) : null;
  const said = [took !== null ? `${plural(took, "day")} from applying to the offer` : "",
    job.offer_at ? `the offer came ${dueText(job.offer_at)}` : ""].filter(Boolean).join(", ");
  return [
    steps.length ? h("ol", { class: "offer-steps" }, steps.map(([key, label]) => h("li", {},
      h("span", {}, label), h("time", { datetime: job[key] }, shortDate(job[key]))))) : null,
    said ? h("p", { class: "muted" }, `${capitalized(said)}.`) : null,
  ];
}

// Declining is the one status an offer has: it moves the job to Closed as withdrawn, with your note as the reason.
// It's folded away so it can't be pressed in passing, and asks first. The note is the panel's note for an update.
function offerDecline(job, ctx) {
  const open = ctx.memo.decline || (ctx.memo.decline = {});
  const note = h("input", { "aria-label": `Why you're declining the offer from ${job.company}`, maxlength: String(LIMITS.note),
    placeholder: "Why, for the Closed tab (optional)" });
  keepDraft(job.id, "update", note, "");
  const go = h("button", { class: "btn danger", type: "button", onclick: async () => {
    const why = note.value.trim();
    if (!window.confirm(`Decline the offer from ${job.company}?\n\nThe job moves to Closed as withdrawn${why ? ", with your note" : ""}.`)) return;
    go.disabled = true;
    try {
      await api(`/api/job/${job.id}/action`, { action: "status", status: "withdrawn", note: why });
    } catch (err) {
      go.disabled = false;
      toast(`${job.company}: ${err.message}`);
      return;
    }
    forgetDraft(job.id, ["update"]);
    toast(`Declined the offer from ${job.company}. It's under Closed now.`);
    await refresh();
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
  const when = job.status === "interviewing" ? `Interviewing since ${shortDate(job.interview_at || job.status_changed_at)}`
    : job.status === "responded" ? `Replied ${shortDate(job.response_at || job.status_changed_at)}` : `Applied ${shortDate(job.applied_at)}`;
  const late = first && job.next_action_date && job.next_action_date > first;
  // The timeline is newest first, so the first reach-out in it is the latest.
  const detail = look && job.reached_out && since ? stageDetail(job) : null;
  const last = detail ? detail.events.find((e) => e.kind === "reached_out") : null;
  const told = last && last.ts >= since ? last : null;
  const act = told ? pill("info", `Told them ${shortDate(told.ts)}`, told.detail || null)
    : job.applied_at ? stageAct(job, "I told them", { action: "reached_out", date: localToday(), to: "", note: OFFER_TOLD }, {
      cls: "btn small", done: `Logged in the timeline of ${job.company}.`,
      title: "Logs in its timeline that you told them about your offer today. Pyrite sends nothing." }) : null;
  return h("li", { class: "offer-play-row" },
    stageIcon(STAGE_ICONS[job.status], 24),
    h("div", { class: "offer-play-main" },
      stageOpen(job, { class: "offer-play-name" }, h("span", { class: "offer-co" }, job.company), h("span", { class: "offer-ti" }, job.title)),
      h("p", { class: "offer-play-meta" }, h("span", {}, when),
        job.next_action_date ? h("span", {}, `Next: ${job.next_action || "next step"}, ${shortDate(job.next_action_date)}`) : null,
        job.follow_up_due ? pill("warn", job.next_action === "Follow up" ? "Follow up" : "Next step due", "Its date has come") : null,
        late ? pill("warn", `After ${shortDate(first)}`, `This comes after ${dayName(first)}, the first date on your offers. Ask whether they can move sooner.`) : null)),
    act ? h("div", { class: "offer-play-act" }, act) : null);
}

function offerInPlay(ctx, offers) {
  const jobs = ctx.state.jobs.filter((j) => OFFER_PLAY.includes(j.status));
  const soonest = (a, b) => offerByDate(a.next_action_date, b.next_action_date);
  const interviewing = jobs.filter((j) => j.status === "interviewing").sort(soonest);
  const replied = jobs.filter((j) => j.status === "responded").sort(soonest);
  // Waiting oldest first, as the board has them, since those have waited longest for news.
  const waiting = jobs.filter((j) => j.status === "applied").sort((a, b) => offerByDate(a.applied_at, b.applied_at));
  if (!jobs.length) {
    return stageSection("Still in play", null, h("p", { class: "muted" }, "Nothing else is in play: no application is waiting to hear, replied or interviewing."));
  }
  const first = offerFirstDate(offers);
  const since = offers.map((j) => j.offer_at || j.status_changed_at).filter(Boolean).sort()[0] || null;
  const counts = [[interviewing, "interviewing"], [replied, "replied"], [waiting, "waiting to hear"]]
    .filter(([list]) => list.length).map(([list, word]) => `${list.length} ${word}`);
  const near = [...interviewing, ...replied];
  // The applications still waiting are folded, since there can be dozens. Their rows are only drawn while the fold is
  // open: a closed fold's buttons can still take focus in Chromium, and J and K would walk into them unseen.
  const fold = waiting.length ? h("details", { class: "offer-wait", open: ctx.memo.waitOpen ? true : null },
    h("summary", {}, `${plural(waiting.length, "application")} waiting to hear`),
    ctx.memo.waitOpen ? h("ul", { class: "offer-play" }, waiting.map((job) => offerPlayRow(job, first, since, true))) : null) : null;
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
  return stageSection("Still in play",
    `${capitalized(offerList(counts))}. An offer is news to tell them: ask where they stand and whether they can decide sooner. Pyrite sends nothing: once you've told one, I told them logs it in its timeline.`,
    h("div", { class: "panel offer-play-box" },
      near.length ? h("ul", { class: "offer-play" }, near.map((job) => offerPlayRow(job, first, since, true))) : null,
      fold));
}

// What Pyrite does with each answer, since it has a status for only one of them.
const offerAnswers = () => stageSection("When you answer", null, h("ul", { class: "offer-answers" },
  h("li", {}, h("strong", {}, "Taking it. "), "Pyrite has no status for an offer you accept, so the job stays here. Write what you agreed in its notes, then withdraw from the jobs still in play, each from its panel."),
  h("li", {}, h("strong", {}, "Asking for more. "), "Note what you asked for, and make the day they'll answer the next step."),
  h("li", {}, h("strong", {}, "Declining it. "), "Decline this offer, at the foot of its card, moves it to Closed as withdrawn, with your note as the reason.")));

stagePage("offer", {
  lede(ctx) {
    const offers = offerSorted(ctx.jobs);
    if (!offers.length) return "Where an offer comes to be weighed and answered.";
    const first = offerFirstDate(offers);
    const others = ctx.state.jobs.some((j) => OFFER_PLAY.includes(j.status));
    if (offers.length === 1) {
      const todo = [first ? "" : "set the day they need an answer by", "write down its terms", "weigh it", others ? "tell the others still in play" : ""];
      return `An offer from ${offers[0].company}${first ? `, with its next step ${dueText(first)}` : ""}. ${capitalized(offerList(todo.filter(Boolean)))}.`;
    }
    return first ? `${offers.length} offers to weigh side by side. The first date is ${dayName(first)}, ${dueText(first)}.`
      : `${offers.length} offers to weigh side by side. Set the day each needs an answer by.`;
  },
  empty(ctx) {
    const count = (status) => ctx.state.jobs.filter((j) => j.status === status).length;
    const [talking, replied] = [count("interviewing"), count("responded")];
    const near = [talking ? `${plural(talking, "job")} ${talking === 1 ? "is" : "are"} interviewing` : "",
      replied ? `${plural(replied, "job")} ${replied === 1 ? "has" : "have"} replied` : ""].filter(Boolean);
    return `No offers yet.${near.length ? ` ${capitalized(offerList(near))}.` : ""} When one comes, log it with Offer on the job's panel, and it's weighed here.`;
  },
  render(ctx) {
    const offers = offerSorted(ctx.jobs);
    if (offers.length === 1) {
      return h("div", { class: "offer-split" },
        h("div", { class: "offer-split-main" }, offerCard(offers[0], ctx, { solo: true })),
        h("div", { class: "offer-split-side" }, offerInPlay(ctx, offers), offerAnswers()));
    }
    return [
      offerPaySection(offers),
      stageSection("Side by side", null, h("div", { class: "offer-cards" }, offers.map((job) => offerCard(job, ctx, { level: "h4" })))),
      h("div", { class: "offer-split offer-after" },
        h("div", { class: "offer-split-main" }, offerInPlay(ctx, offers)),
        h("div", { class: "offer-split-side" }, offerAnswers())),
    ];
  },
});
