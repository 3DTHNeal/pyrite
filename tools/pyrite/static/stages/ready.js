"use strict";
// Ready to send: drafts that passed the assay. Nothing in Pyrite submits an application, so this page is a desk for
// doing it yourself on each employer's own site, one at a time. A list down the left has every draft at the stage, and
// clicking one puts it on the desk. The desk starts with the draft to send next, says why it leads, keeps it while the
// page refreshes, whatever becomes of the order, and has everything
// it needs in the order you'd use it: what to settle first, the posting, the files in the format that site takes, the
// checklist, then I applied. The list numbers the drafts that can go in the order to send them, with whatever would
// stop or slow each one. Drafts that can't go as they are, because their files changed after the assay passed them or
// their posting came down, are listed apart, as the to-do list and the key numbers count them, and on the desk each
// has what it needs instead: Check again, or Open posting to see whether it's really gone.

// What in a draft still has your name or contact line from before you changed it, which Check again can't pass, since
// it doesn't change drafts: the "# " line of each, a letter's sign-off, and the "@ " line (#364, #409, #429). Empty
// when nothing has.
function readyStale(job) {
  return [...Object.entries(job.stale_name || {}).map(([file, line]) => `${file} still opens with “${line}”`),
    ...Object.entries(job.stale_sign_off || {}).map(([file, signed]) => `${file} signs off as “${signed}”`),
    ...Object.entries(job.stale_contact || {}).map(([file, line]) => `${file} has the contact line “${line}”`)];
}

// The drafts that can go now, those to check again first, and those whose posting came down.
function readyGroups(jobs) {
  const down = jobs.filter((job) => job.posting_closed_at);
  const up = jobs.filter((job) => !job.posting_closed_at);
  const changed = (job) => (job.changed_since_check || []).length > 0;
  return { send: up.filter((job) => !changed(job)).sort(readyOrder), recheck: up.filter(changed).sort(readyOrder), down };
}

// In the server's order to send them (pipeline.send_order), which the to-do list's Send items and the field report's
// "send first" share: those inside decide_days or just past a floor date first, the one closing soonest first among
// them, so a deadline is never lost behind a better fit. Then postings that look live before those that may not be open, then
// strong fits before good or unjudged ones before stretch, then priority. One whose place is closed to you goes after them all.
const readyPlace = (job) => job.send_place || Number.MAX_SAFE_INTEGER;
const readyOrder = (a, b) => readyPlace(a) - readyPlace(b);

// What the In line list says of its order. Only drafts closing within decide_days go by date, so it says so, rather
// than promising every deadline in order. Without the state's settings yet, it says "soon".
function readyLineNote() {
  const days = state && state.run ? state.run.decide_days : null;
  const within = Number.isFinite(days) ? `within ${days} ${days === 1 ? "day" : "days"}` : "soon";
  const last = state && state.jobs.some((job) => job.send_place && job.out_of_reach) ? " Any closed to where you live go last." : "";
  return `Closing ${within} first, then postings that look live, then strong fits before good and stretch, then by priority.${last} Click one to put it on the desk.`;
}

// When a draft closes, as the reason it's sent first. A floor to come, such as a priority date, isn't when it closes.
function readyDue(job) {
  const days = job.days_to_deadline;
  const on = dayName(job.deadline);
  if (days < 0 && job.deadline_later) return firstDayGone(job);
  if (days < 0) return `it took applications at least until ${on}, so it may close any day`;
  if (job.deadline_firm === false) return `it takes applications at least until ${on}, ${dueText(job.deadline)}, and may close after that`;
  if (days === 0) return `it closes today, ${on}`;
  if (days === 1) return `it closes tomorrow, ${on}`;
  return `it closes ${on}, in ${days} days`;
}

// What should stop or slow sending a draft, in the job panel's words: a deadline gone by, signs the posting isn't what
// it seems, what the notes say to settle first, what you've already sent the employer, and a draft that's being
// rewritten or was written before you answered one of its gaps. Each has a short label and a sentence, and `kind`
// marks the deadline and what you've sent there, which the queue shows as the cards do, and the notes' items, which it leaves out. `extra`
// makes a button to go with one.
function readyHolds(job) {
  const holds = [];
  const add = (tone, label, text, kind = "", extra = null) => holds.push({ tone, label, text, kind, extra });
  if (job.kept_copy) add("warn", "Sent already?", job.kept_copy);
  const days = job.days_to_deadline;
  if (days !== null && days !== undefined && days < 0 && job.deadline_firm !== false) {
    const passed = bothDaysGone(job) ? bothDays(job).replace(/\.$/, "") : `The posting's stated deadline, ${dayName(job.deadline)}, has passed`;
    add("bad", "Deadline passed", `${passed}${job.deadline_kept ? "" : job.kept_past ? `. ${job.kept_past.replace(/\.$/, "")}` : ", so the next board check passes on it"}. Check it's still up before you send.`, "deadline");
  }
  if (job.deadline_hint) add("warn", job.deadline_hint.short, job.deadline_hint.text, "deadline");
  if ((job.scam_signs || []).length) {
    add("bad", "Possible scam", `${postingScam(job)} Check it on the company's own site before you apply, or pass on it.`);
  }
  if (job.scam_alert) add("bad", "Possible scam", scamSaid(job, job.company));
  for (const blocker of job.blockers || []) {
    // A label written as the reason's own opening isn't said twice, and one cut short with … is the reason's start.
    const label = blockerLabel(job, blocker);
    if (label === blocker || label.endsWith("…")) add("bad", "Check first", blocker, "blocker");
    else add("bad", label, blocker.startsWith(label) ? blocker.slice(label.length).replace(/^[.:?!]\s*/, "") : blocker, "blocker");
  }
  const same = job.same_title_applied;
  if (same) add("bad", "Same title sent", `You applied for ${same.title} here on ${shortDate(appliedDay(same))}. This may be another listing of the same job.`, "history");
  if (job.over_limit) {
    add("warn", `${job.applied_here} sent here`, `You've sent ${job.company} ${job.applied_here} applications already, and your limit is ${job.company_limit}.`, "history");
  }
  if (job.ghost_risk) {
    add("bad", "Possible ghost", `${capitalized(job.ghost_reason)}. A prompt to look closer, not proof: some companies keep real openings up all year.`);
  }
  if (job.unconfirmed) {
    add("warn", "Listing not rechecked", "The last board check didn't see this listing: its board failed, left your watch list or didn't answer. Check it's still up.");
  }
  if (job.turned_down) add("warn", "Turned you down before", `This employer turned you down ${job.turned_down_reason}. It has already said no to this resume once.`);
  if (job.rework) {
    // As on the to-do list, which leaves Got it out of the demo.
    add("warn", "Rework", `${job.rework} Refresh resume in its panel to rewrite it, or keep it as it is.`, "",
      inDemo() ? null : () => stageAct(job, "Got it", { action: "gap_seen" }, { cls: "btn small", done: `Kept the ${job.company} draft as it is.`,
        title: "Keeps this draft as it is and takes it off the list." }));
  }
  if (job.refresh && job.refresh.state === "running") {
    add("info", "Refreshing resume", "Claude is rewriting this resume. The new one replaces it only if it passes the assay, so wait for it before you send.");
  }
  return holds;
}

// The same, as tags for a line in the queue, without the notes' things to settle, which are on the desk, but for a stated
// minimum they say you don't meet, since that can rule the draft out before you open it (#944). The deadline and
// what you've sent there show as they do on a card: the deadline's own tag, and the history tags, which also count what
// you've sent there below your limit.
function readyHoldPills(job) {
  const rest = readyHolds(job).filter((hold) => !hold.kind).map((hold) => pill(hold.tone, hold.label, hold.text));
  const minimum = job.unmet_minimum ? pill("warn", "Below a stated minimum", `From this job's notes: ${job.unmet_minimum}`) : null;
  return [minimum, worthLookPill(job.worth_a_look), deadlinePill(job), ...outsidePills(job), ...historyPills(job), ...rest].filter(Boolean);
}

// The one resume and one letter to upload, in the format the posting's site takes, as the job panel picks them.
function readyFiles(job) {
  const docs = (job.files || []).filter((file) => /\.(pdf|docx|txt)$/.test(file));
  const kind = uploadKind(job);
  const pick = (name) => docs.find((file) => file.split("/").pop().includes(name) && file.endsWith(kind));
  return { kind, resume: pick("Resume"), letter: pick("Cover_Letter"), all: docs };
}

// Where the posting lives, so you can see it's the employer's own site, or a board's, before you go there.
function readyHost(href) {
  try {
    return new URL(href).host;
  } catch (err) {
    return "";
  }
}

// What you've done on the desk for each draft while the page is open: opened its posting, opened its files, ticked
// its checklist. Kept so a refresh doesn't undo it, but never saved: it's there so nothing is skipped in a hurry.
function readyTrack(memo, key, id) {
  memo[key] = memo[key] || new Map();
  if (!memo[key].has(id)) memo[key].set(id, new Set());
  return memo[key].get(id);
}

// One step on the desk: its number, its name, and Done once you've been through it, in words as well as the mark.
function readyStep(number, title, done, ...body) {
  const said = h("span", { class: "ready-step-done", hidden: !done }, "Done");
  const step = h("li", { class: `ready-step${done ? " done" : ""}` },
    h("span", { class: "ready-step-mark", "aria-hidden": "true" }, String(number)),
    h("div", { class: "ready-step-body" }, h("h5", {}, title, " ", said), ...body));
  step.setDone = (on) => {
    step.classList.toggle("done", on);
    said.hidden = !on;
  };
  return step;
}

// How much of the posting's skill terms the resume uses, as the assay measured it, with what it leaves out. A bar
// shows it against the 60 to 80% to aim for, unless the posting has too few to judge by. The words say
// the same, so the colour is never the only sign.
function readyOverlap(job) {
  const overlap = (job.check_result || {}).overlap;
  if (!overlap || overlap.pct === null || overlap.pct === undefined) return null;
  const pct = overlap.pct;
  const { judged, band } = overlapAdvice(overlap);
  const missing = overlap.missing || [];
  const shown = missing.slice(0, 10);
  const more = missing.length - shown.length;
  return h("div", { class: "ready-overlap" },
    h("div", { class: `ready-meter${band ? " off" : ""}`, "aria-hidden": "true", title: `${pct}%.${judged ? " The marks show 60 to 80%, the share to aim for." : ""}` },
      judged ? h("span", { class: "ready-meter-aim" }) : null, h("span", { class: "ready-meter-bar", style: `width: ${Math.min(Math.max(pct, 0), 100)}%` })),
    h("p", {}, `The assay passed it. The resume uses ${pct}% of the posting's skill terms.${band}`),
    shown.length ? h("p", { class: "ready-missing" }, h("span", { class: "muted" }, "Not on the resume: "),
      shown.map((term) => h("span", { class: "ready-term" }, term)), more ? h("span", { class: "muted" }, ` and ${more} more`) : null) : null);
}

// The top of the desk, whatever the draft on it needs: its company and title, the facts that bear on sending it, and
// Open job panel for the rest of its record. The hidden colon keeps company and title apart when read aloud.
function readyHead(job) {
  return h("header", { class: "ready-desk-head" },
    h("div", { class: "ready-desk-title" },
      h("h4", { tabindex: "-1" }, h("span", { class: "ready-desk-co" }, job.company), h("span", { class: "visually-hidden" }, ": "),
        h("span", { class: "ready-desk-ti" }, job.title)),
      h("button", { class: "btn small", type: "button", title: "The notes, the posting's text and the timeline, at the side",
        onclick: () => openJob(job.id, stageOrder().length ? stageOrder() : [job.id]) }, "Open job panel")),
    h("p", { class: "ready-facts" },
      h("span", {}, job.location_kind === "remote" ? remoteWhere(job) : [shortPlace(job.location), milesTag(job)]),
      job.comp ? h("span", { title: job.comp }, shortPay(job.comp)) : null,
      job.age_days !== null && job.age_days !== undefined ? h("span", {}, `Posted ${daysAgo(job.age_days)}`) : null,
      job.ready_at ? h("span", {}, `Ready since ${shortDate(job.ready_at)}`) : null,
      // At the limit it's under Before you apply. Below it, it's worth knowing, as a card says.
      job.applied_here && !job.over_limit
        ? h("span", { title: `Applications already sent to ${job.company}. ${sentLimit(job)}` }, `${job.applied_here} sent here before`) : null),
    h("div", { class: "signals" }, deadlinePill(job), outsidePills(job),
      job.fit ? fitPill(job) : null),
    job.fit_reason ? h("p", { class: "ready-fit" }, clip(job.fit_reason, CARD_REASON)) : null);
}

// What should stop or slow sending it, gathered in one box. Red when something on it could stop you, teal when it's
// only for your information, orange otherwise.
function readyStops(job) {
  const holds = readyHolds(job);
  if (!holds.length) return null;
  const tone = holds.some((hold) => hold.tone === "bad") ? " bad" : holds.every((hold) => hold.tone === "info") ? " info" : "";
  return h("div", { class: `callout${tone} ready-holds` },
    h("strong", {}, "Before you apply"),
    h("ul", {}, holds.map((hold) => h("li", {}, h("b", {}, hold.label), hold.text ? ` ${hold.text}` : "", hold.extra ? [" ", hold.extra()] : null))),
    holds.some((hold) => hold.kind === "blocker") ? h("p", { class: "muted" }, "From this job's notes. Its panel has the full reasoning under Fit and interview notes.") : null);
}

const readyCard = (job, ...children) => h("article", { class: "panel ready-desk", "aria-label": `${job.company}: ${job.title}` }, readyHead(job), ...children);

// A draft to send, with everything it needs within reach.
function readyDesk(ctx, job) {
  const href = safeHref(job.url);
  const files = readyFiles(job);
  const opened = readyTrack(ctx.memo, "opened", job.id);
  const fetched = readyTrack(ctx.memo, "fetched", job.id);
  const ticks = readyTrack(ctx.memo, "ticks", job.id);
  // Only a Workday posting needs the whole record, for its fill sheet.
  const detail = files.kind === ".docx" ? stageDetail(job) : null;

  // The brass button is always the next thing to do: Open posting until you have, then I applied.
  const postingOpened = opened.has(job.url);
  const applied = stageApplied(job, postingOpened ? "btn primary" : "btn", () => readyNext(ctx, job));
  const openPosting = href ? h("a", { class: `btn${postingOpened ? "" : " primary"}`, href, target: "_blank", rel: "noopener noreferrer",
    onclick: () => {
      opened.add(job.url);
      openPosting.classList.remove("primary");
      applied.classList.add("primary");
      postingStep.setDone(true);
    } }, "Open posting") : null;
  const postingStep = readyStep(1, "Open the posting", postingOpened,
    h("p", {}, href ? `It's on ${readyHost(href)}. Apply there: Pyrite never submits anything.`
      : "No link on file for this posting. Find it on the employer's own site, and apply there."),
    h("div", { class: "row" }, openPosting, readyGoneButton(ctx, job)));

  const wanted = [files.resume, files.letter].filter(Boolean);
  const fileButton = (file, label) => {
    const link = fileLink(file, label);
    link.addEventListener("click", () => {
      fetched.add(file);
      if (wanted.every((f) => fetched.has(f))) filesStep.setDone(true);
    });
    return link;
  };
  const sheet = detail && detail.fill_sheet ? fileLink(detail.fill_sheet, "Fill sheet") : null;
  const makeSheet = detail && detail.can_fill && !sheet ? stageAct(job, "Make fill sheet", { action: "fill_sheet" }, {
    title: "Types out every field of Workday's form, with this resume's role text",
    done: () => {
      ctx.memo.sheetMade = job.id;
      return "Fill sheet made.";
    } }) : null;
  // The sheet takes the button's place, and its focus, unless you've gone on to something else.
  if (sheet && ctx.memo.sheetMade === job.id) {
    ctx.memo.sheetMade = null;
    const on = document.activeElement;
    if (focusLost() || on.closest(".ready-desk")) queueMicrotask(() => sheet.focus());
  }
  const all = files.all.length > wanted.length ? h("details", { class: "more-files", open: ctx.memo.allFiles === job.id },
    h("summary", {}, `All files (${files.all.length})`), h("div", { class: "row" }, files.all.map((file) => fileLink(file)))) : null;
  if (all) all.addEventListener("toggle", () => { ctx.memo.allFiles = all.open ? job.id : null; });
  const filesStep = readyStep(2, "Upload these", wanted.length > 0 && wanted.every((file) => fetched.has(file)),
    h("p", {}, wanted.length ? (files.kind === ".docx" ? "Word files, since Workday garbles a PDF's line breaks." : "PDFs, which look the same to every reader.")
      : `No ${files.kind} resume in its folder. Its panel lists every file there.`),
    wanted.length || sheet || makeSheet ? h("div", { class: "row" },
      files.resume ? fileButton(files.resume, `Resume (${files.kind})`) : null,
      files.letter ? fileButton(files.letter, `Cover letter (${files.kind})`) : null, sheet, makeSheet) : null,
    sheet ? h("p", { class: "muted" }, "The fill sheet has Workday's form typed out, with this resume's role text, to paste from.") : null,
    all);

  const items = ["Read it through: you'll be asked about every line.", ...(ctx.state.before_send || [])];
  const allTicked = () => items.every((_, i) => ticks.has(i));
  const checkStep = readyStep(3, "Before you send", allTicked(),
    readyOverlap(job),
    worthALook(job, (job.check_where || {}).warnings),
    h("ul", { class: "ready-checklist" }, items.map((item, i) => {
      const box = h("input", { type: "checkbox", checked: ticks.has(i) });
      box.addEventListener("change", () => {
        if (box.checked) ticks.add(i);
        else ticks.delete(i);
        checkStep.setDone(allTicked());
      });
      return h("li", {}, h("label", {}, box, h("span", {}, item)));
    })));

  const recordStep = readyStep(4, "Submit it there, then record it", false,
    h("p", {}, "Once you've clicked Submit on their site. I applied keeps a read-only copy of what was sent, freezes the folder and sets a follow-up reminder."),
    postingChanged(job),
    h("div", { class: "row" }, applied, readyPass(ctx, job)));

  return readyCard(job, readyStops(job), h("ol", { class: "ready-steps" }, postingStep, filesStep, checkStep, recordStep));
}

// Why the draft on the desk is the one to send next, or where it stands in line if you picked another.
function readyWhy(ctx, job, send) {
  if (job.id !== send[0].id) {
    // What put it there, against the one just ahead (#548), as its panel says.
    return [`Number ${send.indexOf(job) + 1} in line, which puts ${send[0].company} first. ${job.send_why ? `${job.send_why} ` : ""}`,
      h("button", { class: "linkish ready-back", type: "button", onclick: () => readyChoose(ctx, send[0]) }, `Back to ${send[0].company}`)];
  }
  if (send.length === 1) return job.decide_soon ? `The only draft that can go now, and ${readyDue(job)}.` : "The only draft that can go now.";
  if (job.decide_soon) return `First because ${readyDue(job)}.`;
  // What decided it, against the second in line, in the server's words (#548), so the page never gives a reason of its own.
  return `First in line. ${job.send_why || ""}`.trim();
}

// The demo doesn't rebuild documents, so its buttons say so up front rather than being pressed and refused.
const READY_DEMO_CHECK = "The demo doesn't rebuild documents.";

function readyCheckButton(ids, label, cls = "btn small") {
  const checking = checkingNow();
  return h("button", { class: cls, type: "button", disabled: Boolean(checking) || inDemo(),
    title: inDemo() ? READY_DEMO_CHECK : "Rebuilds the documents and runs the assay again. Takes up to a minute each.",
    onclick: () => recheckAll(ids) }, checking || label);
}

// A draft whose files changed after the assay passed it: the pass no longer covers what you'd send, so it goes back
// in line only once it's checked again.
// A draft that still opens with your name from before you changed it can't pass, since checking again doesn't change
// the drafts, so it says what will (#364).
function readyRecheckDesk(ctx, job) {
  const stale = readyStale(job);
  const said = stale.length
    ? `${stale.join(", and ")}, not as Name and contact has it now, so Check again can't pass it: it rebuilds the documents but doesn't change your drafts. Change ${stale.length > 1 ? "each" : "that line"} on the job's panel with Edit, or Draft again, and then check it again.`
    : "Check again rebuilds the documents and runs the assay over them, and once it passes, the draft goes back in line.";
  // Checking it again as it is could only fail, and a failed check counts as one of its tries, so the desk opens the
  // job's panel instead, where Edit is.
  const act = stale.length ? stageOpen(job, { class: "btn primary" }, "Open job panel") : readyCheckButton([job.id], "Check again", "btn primary");
  return readyCard(job, readyStops(job), h("div", { class: "callout bad ready-held" },
    h("strong", {}, "Changed since the assay passed it"),
    h("p", {}, `${job.changed_said} That pass no longer covers what you'd send. ${said}`),
    h("div", { class: "row" }, act, readyPass(ctx, job))));
}

// A draft whose posting came down. It can't be sent, and it comes back into line if the posting does.
function readyDownDesk(ctx, job) {
  const href = safeHref(job.url);
  return readyCard(job, h("div", { class: "callout bad ready-held" },
    h("strong", {}, "The posting came down"),
    h("p", {}, `It was no longer listed around ${shortDate(job.posting_closed_at)}, so this draft can't be sent. If the posting comes back, the next board check puts the draft back in line. Posting is gone moves it to Closed without passing on it.`),
    h("div", { class: "row" },
      href ? h("a", { class: "btn", href, target: "_blank", rel: "noopener noreferrer", title: "See whether it's really gone" }, "Open posting") : null,
      readyGoneButton(ctx, job),
      readyPass(ctx, job))));
}

// Puts a draft on the desk. Beside the list, the desk starts at its top if you'd scrolled past that. Above it, on a
// narrow screen, the desk comes back into view. Focus stays on the list, so J and K go on from there.
function readyChoose(ctx, job) {
  Object.assign(ctx.memo, { picked: job.id, gone: null });
  ctx.redraw();
  readyShowDesk();
}

function readyShowDesk() {
  const desk = $("stage-page").querySelector(".ready-main > .stage-section");
  if (!desk) return;
  const top = desk.getBoundingClientRect().top;
  if (top < 0 || top > window.innerHeight * 0.6) desk.scrollIntoView({ block: "start" });
}

// Once `job` has left the desk, sent or passed, the next draft is shown from its name, with focus there, rather than at
// the step the last one had reached, where a second press would have recorded an application nobody made (#876). It
// keeps the desk while the new state comes, and Undo puts `job` back on it.
function readyNext(ctx, job) {
  // A page not drawn since, as you'd gone elsewhere by the time it was recorded, starts with the first in line.
  const drawn = ctx.memo.desk && ctx.memo.desk.id !== job.id;
  Object.assign(ctx.memo, { left: { id: job.id, at: changesMade }, gone: null, picked: drawn ? ctx.memo.desk.id : null });
  readyFromName(ctx);
}

// Shows the draft now on the desk from its name, with focus there, or on the line that says there's none left. Focus
// you've moved elsewhere meanwhile, such as to a job's panel, stays there, over a desk that's at the name all the same.
function readyFromName(ctx) {
  const root = $("stage-page");
  if (stageAt !== ctx.slug) return;
  readyShowDesk();
  if (!(focusLost() || root.contains(document.activeElement))) return;
  const next = root.querySelector(".ready-desk-title h4, .empty-state");
  if (next) next.focus();
}

// Which draft is on the desk, of `all` that are ready. The one on show stays until you pick another or it's no longer
// ready, so a refresh changes the list beside it and never what you're sending. One you sent or passed gives way to the
// first in line, and comes back if you undo that. One gone any other way, as another window or a board check does it, is
// named with where it went, for as long as the draft shown in its place is on the desk.
function readyOnDesk(ctx, all) {
  const memo = ctx.memo;
  const was = memo.desk;
  if (memo.picked && !all.some((job) => job.id === memo.picked)) {
    memo.picked = null;
    // What you do here moves the job in the state the page already has. Anything else comes with a new one.
    if (memo.state === ctx.state) Object.assign(memo, { left: { id: was.id, at: changesMade }, gone: null });
    else {
      memo.gone = { id: was.id, said: readyGone(ctx, was) };
      announce(memo.gone.said);
    }
    queueMicrotask(() => readyFromName(ctx));  // Once it's drawn.
  }
  // Undo is a change of yours made since. Another window's reopening isn't, and leaves the desk as it is.
  const back = memo.left && changesMade > memo.left.at && all.find((job) => job.id === memo.left.id);
  if (back) Object.assign(memo, { picked: back.id, left: null });
  if (memo.gone && all.some((job) => job.id === memo.gone.id)) memo.gone = null;
  const desk = all.find((job) => job.id === memo.picked) || all[0] || null;
  Object.assign(memo, { desk, state: ctx.state });
  // The copy kept from last time shows a draft, but today's state picks the one to start with.
  if (desk && !keptAt) memo.picked = desk.id;
  return desk;
}

// Which draft left the desk by itself, and where it is now.
function readyGone(ctx, was) {
  const job = ctx.state.jobs.find((each) => each.id === was.id);
  // One passed on with no reason given has its fit's as its note, which isn't why.
  const note = job && job.closing_note && job.closing_note !== was.fit_reason ? `: ${clip(job.closing_note, CARD_REASON)}` : "";
  const now = !job ? "It's no longer in Pyrite" : `It's now ${jobStatus(job)}${job.status === "needs_fix" ? ", blocked by the assay" : note}`;
  return `${was.company}: ${was.title} left the desk. ${now}${/[.!?…]$/.test(now) ? "" : "."}`;
}

const readyGoneButton = (ctx, job) => postingGoneButton(job, () => triage(job, "gone", false, "", () => readyNext(ctx, job)));

const readyPass = (ctx, job) => stageTriage(job, "pass", "Pass", "btn", () => readyNext(ctx, job));

// A draft in the list, as one button that puts it on the desk. Numbered by its place in line if it can go now, with
// what would stop or slow it, or why it can't go.
function readyPick(ctx, job, { position = 0, on = false, pills = [] } = {}) {
  const facts = [!job.fit ? "Not judged" : job.fit !== "skip" ? `${capitalized(job.fit)} fit` : "", job.location_kind === "remote" ? remoteWhere(job) : shortPlace(job.location),
    job.age_days !== null && job.age_days !== undefined ? `posted ${daysAgo(job.age_days)}` : ""].filter(Boolean);
  return h("li", {}, h("button", { type: "button", class: `stage-open ready-pick${on ? " on" : ""}${position ? "" : " plain"}`, "data-job": String(job.id),
    "aria-current": on ? "true" : null, title: on ? "On the desk" : "Put it on the desk", onclick: () => readyChoose(ctx, job) },
  position ? h("span", { class: "ready-pos", title: `Number ${position} in the order to send them` }, String(position)) : null,
  h("span", { class: "ready-pick-main" },
    h("span", { class: "ready-pick-co" }, job.company), h("span", { class: "visually-hidden" }, ": "),
    h("span", { class: "ready-pick-ti" }, job.title),
    facts.length ? h("span", { class: "ready-pick-facts" }, facts.join(" · ")) : null,
    pills.filter(Boolean).length ? h("span", { class: "signals" }, pills) : null)));
}

stagePage("ready", {
  // The heading counts every draft at the stage. When some can't go as they are, this says how many can, as the key
  // number for ready to send does.
  lede(ctx) {
    const said = "Send each on the employer's own site, then record it here with I applied. Pyrite never submits anything.";
    const { send, recheck, down } = readyGroups(ctx.jobs);
    if (!recheck.length && !down.length) return said;
    const held = [recheck.length ? `${recheck.length} ${recheck.length === 1 ? "needs" : "need"} checking again` : "",
      down.length ? `${plural(down.length, "posting")} ${down.length === 1 ? "has" : "have"} come down` : ""].filter(Boolean);
    if (!send.length) return `${said} None can go now: ${held.join(" and ")}.`;
    const parts = [`${send.length} can go now`, ...held];
    return `${said} ${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}.`;
  },

  // Several to check again get one button for all of them, as the to-do list has, leaving out any that still has your
  // old name, which checking again can't pass (#383).
  actions(ctx) {
    const able = readyGroups(ctx.jobs).recheck.filter((job) => !readyStale(job).length);
    return able.length > 1 ? [readyCheckButton(able.map((job) => job.id), `Check all ${able.length} again`, "btn")] : [];
  },

  empty(ctx) {
    readyOnDesk(ctx, []);
    return `${ctx.memo.gone ? `${ctx.memo.gone.said} ` : ""}Nothing to send. A draft comes here once it passes the assay.`;
  },

  // Every draft at the stage is in the list beside the desk, and clicking one puts it on the desk: those that can go in
  // the order to send them, then those to check again first, then those whose posting came down. The desk starts with
  // the first that can go, and keeps it (readyOnDesk). Its own panel opens from the desk's Open job panel.
  render(ctx) {
    const { send, recheck, down } = readyGroups(ctx.jobs);
    const all = [...send, ...recheck, ...down];
    const desk = readyOnDesk(ctx, all);
    const main = send.includes(desk) ? stageSection("Send next", readyWhy(ctx, desk, send), readyDesk(ctx, desk))
      : recheck.includes(desk) ? stageSection("Check this one again", send.length ? null : "Nothing can go as it is. Each draft goes back in line once it passes.", readyRecheckDesk(ctx, desk))
        : stageSection("Its posting came down", send.length || recheck.length ? null : "Nothing can go now: every posting here has come down.", readyDownDesk(ctx, desk));
    const pick = (job, extra) => readyPick(ctx, job, { on: job === desk, ...extra });
    const list = all.length < 2 ? [] : [
      send.length ? stageSection("In line", readyLineNote(),
        h("ol", { class: "ready-list" }, send.map((job, i) => pick(job, { position: i + 1, pills: readyHoldPills(job) })))) : null,
      recheck.length ? stageSection("Check again first", "What the assay read changed after it passed them, a draft, your fact bank or the assay itself after an update.",
        h("ul", { class: "ready-list" }, recheck.map((job) => pick(job, { pills: [pill("bad", "Changed since checked", job.changed_said), deadlinePill(job)] })))) : null,
      down.length ? stageSection("Posting down", "These can't be sent.",
        h("ul", { class: "ready-list" }, down.map((job) => pick(job, { pills: [pill("bad", "Posting down", `No longer listed around ${shortDate(job.posting_closed_at)}`)] })))) : null,
    ].filter(Boolean);
    // The desk first, as the narrow layout shows it. Beside the list, the stylesheet puts it on the right.
    if (ctx.memo.gone) main.querySelector(".ready-desk").before(h("p", { class: "callout ready-gone" }, ctx.memo.gone.said));
    return h("div", { class: "ready-wrap" }, h("div", { class: `ready-page${list.length ? "" : " alone"}` },
      h("div", { class: "ready-main" }, main),
      list.length ? h("div", { class: "ready-picker", role: "group", "aria-label": "Drafts at this stage" }, list) : null));
  },
});
