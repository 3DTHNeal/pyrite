"use strict";
// Ready to send: drafts that passed the assay. Nothing in Pyrite submits an application, so this page is a desk for
// doing it yourself on each employer's own site, one at a time. The draft to send next sits on the desk with why it
// leads and everything it needs, in the order you'd use it: what to settle first, the posting, the files in the format
// that site takes, the checklist, then I applied. The rest wait beside it in the order to send them, with whatever
// would stop or slow each one. Drafts that can't go as they are, because their files changed after the assay passed
// them or their posting came down, are kept apart, as the to-do list and the key numbers count them.

// The drafts that can go now, those to check again first, and those whose posting came down.
function readyGroups(jobs) {
  const down = jobs.filter((job) => job.posting_closed_at);
  const up = jobs.filter((job) => !job.posting_closed_at);
  const changed = (job) => (job.changed_since_check || []).length > 0;
  return { send: up.filter((job) => !changed(job)).sort(readyOrder), recheck: up.filter(changed).sort(readyOrder), down };
}

// Closing soonest first, among those inside decide_days or just past a floor date, so a deadline is never lost behind a
// better-scored draft. The rest go by priority, as the to-do list's Send items do. A floor date gone by counts as
// today: it may close any day, which is no later than a deadline of today.
function readyOrder(a, b) {
  if (Boolean(a.decide_soon) !== Boolean(b.decide_soon)) return a.decide_soon ? -1 : 1;
  if (a.decide_soon) {
    const days = Math.max(a.days_to_deadline, 0) - Math.max(b.days_to_deadline, 0);
    if (days) return days;
  }
  return b.rank - a.rank;
}

// When a draft closes, as the reason it's sent first.
function readyDue(job) {
  const days = job.days_to_deadline;
  const on = dayName(job.deadline);
  if (days < 0) return `it took applications at least until ${on}, so it may close any day`;
  if (days === 0) return `it closes today, ${on}`;
  if (days === 1) return `it closes tomorrow, ${on}`;
  return `it closes ${on}, in ${days} days`;
}

// What should stop or slow sending a draft, in the job panel's words: a deadline gone by, signs the posting isn't what
// it seems, what the notes say to settle first, what you've already sent the employer, and a draft that's being
// rewritten or was written before you answered one of its gaps. Each has a short label and a sentence, and `kind`
// marks the deadline, the notes' items and what you've sent there, which the queue shows as the cards do. `extra`
// makes a button to go with one.
function readyHolds(job) {
  const holds = [];
  const add = (tone, label, text, kind = "", extra = null) => holds.push({ tone, label, text, kind, extra });
  const days = job.days_to_deadline;
  if (days !== null && days !== undefined && days < 0 && job.deadline_firm !== false) {
    add("bad", "Deadline passed", `The posting's stated deadline, ${dayName(job.deadline)}, has passed, so the next pan passes on it. Check it's still up before you send.`, "deadline");
  }
  if ((job.scam_signs || []).length) {
    add("bad", "Possible scam", `The posting itself: ${job.scam_signs.join("; ").toLowerCase()}. Real employers don't. Check it on the company's own site before you apply, or pass on it.`);
  }
  if (job.scam_alert) add("bad", "Possible scam", `Mail naming ${job.company} looked like a scam: ${job.scam_alert.reasons.join("; ")}.`);
  for (const blocker of job.blockers || []) {
    // A label written as the reason's own opening isn't said twice, and one cut short with … is the reason's start.
    const label = blockerLabel(job, blocker);
    if (label === blocker || label.endsWith("…")) add("bad", "Check first", blocker, "blocker");
    else add("bad", label, blocker.startsWith(label) ? blocker.slice(label.length).replace(/^[.:?!]\s*/, "") : blocker, "blocker");
  }
  const same = job.same_title_applied;
  if (same) add("bad", "Same title sent", `You applied for ${same.title} here on ${shortDate(same.applied_at)}. This may be another listing of the same job.`, "history");
  if (job.applied_here >= job.company_limit) {
    add("warn", `${job.applied_here} sent here`, `You've sent ${job.company} ${job.applied_here} applications already, and your limit is ${job.company_limit}.`, "history");
  }
  if (job.ghost_risk) {
    add("bad", "Possible ghost", `${capitalized(job.ghost_reason)}. A prompt to look closer, not proof: some companies keep real openings up all year.`);
  }
  if (job.unconfirmed) {
    add("warn", "Not rechecked", "The last pan didn't see this listing: its board failed, left your watch list or didn't answer. Check it's still up.");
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

// The same, as tags for a line in the queue. The deadline, the notes' things to settle and what you've sent there show
// as they do on a card: the deadline's own tag, one Check first tag for all of the notes' items, and the history tags,
// which also count what you've sent there below your limit.
function readyHoldPills(job) {
  const rest = readyHolds(job).filter((hold) => !hold.kind).map((hold) => pill(hold.tone, hold.label, hold.text));
  return [deadlinePill(job), blockerPill(job), ...historyPills(job), ...rest].filter(Boolean);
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
// shows it against the 60 to 80% to aim for. The words say the same, so the colour is never the only sign.
function readyOverlap(job) {
  const overlap = (job.check_result || {}).overlap;
  if (!overlap || overlap.pct === null || overlap.pct === undefined) return null;
  const pct = overlap.pct;
  const band = pct > 85 ? " That's high enough to read as copied from the posting, which screeners now mark down: aim for 60 to 80%."
    : pct < 40 ? " Below about 40%, a filter on skills may not pick it up." : "";
  const missing = overlap.missing || [];
  const shown = missing.slice(0, 10);
  const more = missing.length - shown.length;
  return h("div", { class: "ready-overlap" },
    h("div", { class: `ready-meter${band ? " off" : ""}`, "aria-hidden": "true", title: `${pct}%. The marks show 60 to 80%, the share to aim for.` },
      h("span", { class: "ready-meter-aim" }), h("span", { class: "ready-meter-bar", style: `width: ${Math.min(Math.max(pct, 0), 100)}%` })),
    h("p", {}, `The assay passed it. The resume uses ${pct}% of the posting's skill terms.${band}`),
    shown.length ? h("p", { class: "ready-missing" }, h("span", { class: "muted" }, "Not on the resume: "),
      shown.map((term) => h("span", { class: "ready-term" }, term)), more ? h("span", { class: "muted" }, ` and ${more} more`) : null) : null);
}

// A job's company and title, as the button that opens its panel. The hidden colon keeps the two apart when read aloud.
function readyName(job, cls, title) {
  return stageOpen(job, { class: cls, title }, h("span", { class: `${cls}-co` }, job.company), h("span", { class: "visually-hidden" }, ": "),
    h("span", { class: `${cls}-ti` }, job.title));
}

// The draft to send next, with everything it needs within reach.
function readyDesk(ctx, job, why) {
  const href = safeHref(job.url);
  const files = readyFiles(job);
  const opened = readyTrack(ctx.memo, "opened", job.id);
  const fetched = readyTrack(ctx.memo, "fetched", job.id);
  const ticks = readyTrack(ctx.memo, "ticks", job.id);
  // Only a Workday posting needs the whole record, for its fill sheet.
  const detail = files.kind === ".docx" ? stageDetail(job) : null;
  const holds = readyHolds(job);

  // The brass button is always the next thing to do: Open posting until you have, then I applied.
  const postingOpened = opened.has(job.url);
  const applied = stageApplied(job, postingOpened ? "btn primary" : "btn");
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
    openPosting ? h("div", { class: "row" }, openPosting) : null);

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
  const workday = files.kind !== ".docx" ? null
    : sheet ? "The fill sheet has Workday's form typed out, with this resume's role text, to paste from."
      : "For Workday's form, its panel has Make fill sheet, which types out every field with this resume's role text.";
  const all = files.all.length > wanted.length ? h("details", { class: "more-files", open: ctx.memo.allFiles === job.id },
    h("summary", {}, `All files (${files.all.length})`), h("div", { class: "row" }, files.all.map((file) => fileLink(file)))) : null;
  if (all) all.addEventListener("toggle", () => { ctx.memo.allFiles = all.open ? job.id : null; });
  const filesStep = readyStep(2, "Upload these", wanted.length > 0 && wanted.every((file) => fetched.has(file)),
    h("p", {}, wanted.length ? (files.kind === ".docx" ? "Word files, since Workday garbles a PDF's line breaks." : "PDFs, which look the same to every reader.")
      : `No ${files.kind} resume in its folder. Its panel lists every file there.`),
    wanted.length || sheet ? h("div", { class: "row" },
      files.resume ? fileButton(files.resume, `Resume (${files.kind})`) : null,
      files.letter ? fileButton(files.letter, `Cover letter (${files.kind})`) : null, sheet) : null,
    workday ? h("p", { class: "muted" }, workday) : null,
    all);

  const items = ["Read it through: you'll be asked about every line.", ...(ctx.state.before_send || [])];
  const allTicked = () => items.every((_, i) => ticks.has(i));
  const warnings = (job.check_result && job.check_result.warnings) || [];
  const checkStep = readyStep(3, "Before you send", allTicked(),
    readyOverlap(job),
    warnings.length ? h("div", { class: "callout" }, h("strong", {}, "Worth a look"), h("ul", {}, warnings.map((w) => h("li", {}, w)))) : null,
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
    h("div", { class: "row" }, applied, stageTriage(job, "pass", "Pass")));

  const head = h("header", { class: "ready-desk-head" },
    h("h4", {}, readyName(job, "ready-desk-open", "Open its panel: the notes, the posting's text and the timeline")),
    h("p", { class: "ready-facts" },
      h("span", {}, job.location_kind === "remote" ? "Remote" : [shortPlace(job.location), milesTag(job)]),
      job.comp ? h("span", { title: job.comp }, shortPay(job.comp)) : null,
      job.age_days !== null && job.age_days !== undefined ? h("span", {}, `Posted ${daysAgo(job.age_days)}`) : null,
      job.ready_at ? h("span", {}, `Ready since ${shortDate(job.ready_at)}`) : null,
      // At the limit it's under Before you apply. Below it, it's worth knowing, as a card says.
      job.applied_here && job.applied_here < job.company_limit
        ? h("span", { title: `Applications already sent to ${job.company}. Your limit is ${job.company_limit} at a time.` }, `${job.applied_here} sent here before`) : null),
    h("div", { class: "signals" }, deadlinePill(job),
      job.fit ? pill(FIT_TONE[job.fit] || "muted", job.fit === "skip" ? "Skip" : `${capitalized(job.fit)} fit`, "Claude's read of the fit, when it judged the posting") : null),
    job.fit_reason ? h("p", { class: "ready-fit" }, clip(job.fit_reason, CARD_REASON)) : null);

  // Red when something on it could stop you, teal when it's only for your information, orange otherwise.
  const tone = holds.some((hold) => hold.tone === "bad") ? " bad" : holds.every((hold) => hold.tone === "info") ? " info" : "";
  const stops = holds.length ? h("div", { class: `callout${tone} ready-holds` },
    h("strong", {}, "Before you apply"),
    h("ul", {}, holds.map((hold) => h("li", {}, h("b", {}, hold.label), hold.text ? ` ${hold.text}` : "", hold.extra ? [" ", hold.extra()] : null))),
    holds.some((hold) => hold.kind === "blocker") ? h("p", { class: "muted" }, "From this job's notes. Its panel has the full reasoning under Fit and interview notes.") : null) : null;

  return stageSection("Send next", why,
    h("article", { class: "panel ready-desk", "aria-label": `${job.company}: ${job.title}` }, head, stops,
      h("ol", { class: "ready-steps" }, postingStep, filesStep, checkStep, recordStep)));
}

// Why the draft on the desk is the one to send next.
function readyWhy(ctx, job, send) {
  if (job.id !== send[0].id) {
    return [`You picked this one. The suggested order puts ${send[0].company} first. `,
      h("button", { class: "linkish ready-back", type: "button", onclick: () => { ctx.memo.picked = null; ctx.redraw(); } }, "Back to that order")];
  }
  if (send.length === 1) return job.decide_soon ? `The only draft that can go now, and ${readyDue(job)}.` : "The only draft that can go now.";
  if (job.decide_soon) return `First because ${readyDue(job)}.`;
  return "First on priority: none of the others closes soon.";
}

// Each draft waiting its turn, numbered by its place in the order to send them.
function readyRow(ctx, job, position) {
  const facts = [job.fit && job.fit !== "skip" ? `${capitalized(job.fit)} fit` : "", job.location_kind === "remote" ? "Remote" : shortPlace(job.location),
    job.age_days !== null && job.age_days !== undefined ? `posted ${daysAgo(job.age_days)}` : ""].filter(Boolean);
  const pills = readyHoldPills(job);
  const pick = () => {
    ctx.memo.picked = job.id;
    ctx.redraw();
    // Focus goes to the draft now on the desk, so the keyboard carries on from there, and the desk comes into view.
    const desk = $("stage-page").querySelector(".ready-desk .stage-open");
    if (desk) {
      desk.focus({ preventScroll: true });
      desk.closest(".stage-section").scrollIntoView({ block: "start" });
    }
  };
  return h("li", { class: "ready-row" },
    h("span", { class: "ready-pos", title: `Number ${position} in the order to send them` }, String(position)),
    h("div", { class: "ready-row-main" },
      readyName(job, "ready-row-open", "Open its panel"),
      pills.length ? h("div", { class: "signals" }, pills) : null,
      h("div", { class: "ready-row-foot" }, h("span", { class: "ready-row-facts muted" }, facts.join(" · ")),
        h("button", { class: "btn small", type: "button", "aria-label": `Send ${job.company} next`, onclick: pick }, "Send this one next"))));
}

// The buttons in a queue's cards all say the same, so each names its job for a screen reader.
function readyNamed(button, label) {
  button.setAttribute("aria-label", label);
  return button;
}

// Checking again rebuilds the documents, which takes up to a minute each, so it goes one at a time and says how far
// it's got. The page shows that from the memo, so a refresh while it runs keeps saying so.
async function readyRecheck(ctx, ids) {
  for (const [at, id] of ids.entries()) {
    ctx.memo.checking = { ids, at };
    ctx.redraw();
    try {
      await api(`/api/job/${id}/action`, { action: "recheck" });
    } catch (err) {
      const job = ctx.state.jobs.find((j) => j.id === id);
      toast(`Couldn't check ${job ? job.company : "a draft"} again: ${err.message}`);
      break;
    }
  }
  ctx.memo.checking = null;
  await refresh();
}

// The demo doesn't rebuild documents, so its buttons say so up front rather than being pressed and refused.
const READY_DEMO_CHECK = "The demo doesn't rebuild documents.";

function readyCheckButton(ctx, ids, label, cls = "btn small") {
  const checking = ctx.memo.checking;
  const mine = checking && (ids.length > 1 ? checking.ids.length > 1 : checking.ids[checking.at] === ids[0]);
  const progress = checking && checking.ids.length > 1 ? `Checking ${checking.at + 1} of ${checking.ids.length}…` : "Checking…";
  return h("button", { class: cls, type: "button", disabled: Boolean(checking) || inDemo(),
    title: inDemo() ? READY_DEMO_CHECK : "Rebuilds the documents and runs the assay again. Takes up to a minute each.",
    onclick: () => readyRecheck(ctx, ids) }, mine ? progress : label);
}

// A draft whose files changed after the assay passed it: the pass no longer covers what you'd send.
function readyRecheckRow(ctx, job) {
  return h("li", { class: "ready-row ready-row-plain" },
    h("div", { class: "ready-row-main" },
      readyName(job, "ready-row-open", "Open its panel"),
      h("div", { class: "signals" }, pill("bad", "Changed since checked", "Its files changed after the assay passed it"), deadlinePill(job), blockerPill(job)),
      h("div", { class: "ready-row-foot" }, h("span", { class: "ready-row-facts muted" }, `Changed: ${job.changed_since_check.join(", ")}`),
        readyNamed(readyCheckButton(ctx, [job.id], "Check again"), `Check ${job.company} again`))));
}

// A draft whose posting came down. It can't be sent, and it comes back into line if the posting does.
function readyDownRow(job) {
  const href = safeHref(job.url);
  return h("li", { class: "ready-row ready-row-plain" },
    h("div", { class: "ready-row-main" },
      readyName(job, "ready-row-open", "Open its panel"),
      h("div", { class: "signals" }, pill("bad", "Posting down", "No longer listed on the company's site")),
      h("div", { class: "ready-row-foot" }, h("span", { class: "ready-row-facts muted" }, `Came down around ${shortDate(job.posting_closed_at)}.`),
        h("span", { class: "row" },
          href ? h("a", { class: "btn small", href, target: "_blank", rel: "noopener noreferrer", title: "See whether it's really gone",
            "aria-label": `Open the ${job.company} posting` }, "Open posting") : null,
          readyNamed(stageTriage(job, "pass", "Pass", "btn small"), `Pass on ${job.company}`)))));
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

  // Several to check again get one button for all of them, as the to-do list has.
  actions(ctx) {
    const { recheck } = readyGroups(ctx.jobs);
    return recheck.length > 1 ? [readyCheckButton(ctx, recheck.map((job) => job.id), `Check all ${recheck.length} again`, "btn")] : [];
  },

  empty: "Nothing to send. A draft comes here once it passes the assay.",

  render(ctx) {
    const { send, recheck, down } = readyGroups(ctx.jobs);
    // A pick that has been sent or passed is forgotten, so it doesn't jump the line if it ever comes back.
    if (!send.some((job) => job.id === ctx.memo.picked)) ctx.memo.picked = null;
    const desk = send.find((job) => job.id === ctx.memo.picked) || send[0];
    const main = desk ? readyDesk(ctx, desk, readyWhy(ctx, desk, send))
      : stageSection("Send next", null, h("div", { class: "panel ready-desk ready-desk-none" },
        emptyState("streak", recheck.length ? "Nothing can go as it is. Check the drafts under Check again first, and each comes back here once it passes."
          : "Nothing can go now: every posting here has come down.")));
    const line = send.filter((job) => job !== desk);
    const aside = [
      recheck.length ? stageSection("Check again first", "Their files changed after the assay passed them, so the pass no longer covers what you'd send.",
        h("ul", { class: "ready-list" }, recheck.map((job) => readyRecheckRow(ctx, job)))) : null,
      line.length ? stageSection("Next in line", "Closing soonest first, then by priority.",
        h("ol", { class: "ready-list" }, line.map((job) => readyRow(ctx, job, send.indexOf(job) + 1)))) : null,
      down.length ? stageSection("Posting down", "These can't be sent. If a posting comes back, the next pan puts its draft back in line. Pass moves one to Closed.",
        h("ul", { class: "ready-list" }, down.map(readyDownRow))) : null,
    ].filter(Boolean);
    return h("div", { class: "ready-wrap" }, h("div", { class: `ready-page${aside.length ? "" : " alone"}` },
      h("div", { class: "ready-main" }, main),
      aside.length ? h("div", { class: "ready-aside" }, aside) : null));
  },
});
