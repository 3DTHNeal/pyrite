"use strict";
// The Replied stage's page: applications an employer answered with something other than a no, before any interview is
// set. The move is yours, and the risk is letting a reply sit, so the page leads with next steps that have come due,
// then replies with no next step at all, which nothing would ever remind you of, then the rest by date. Each reply
// shows the exchange so far, its next step with a box to change it, and the buttons for what happened. Folded under it
// is what helps you answer well: the gaps notes.md says to prepare for, the fit, the pay, what you sent and what's known
// about the employer. The job's panel still has everything else.

// Where a reply sits on the page: its next step's date has come, it has no date to come due on, or the date is ahead.
// A step with words but no date counts as none, since nothing would ever remind you of it.
function repliedGroup(job) {
  const days = daysUntil(job.next_action_date);
  if (days === null) return "unset";
  return days <= 0 ? "due" : "set";
}

const REPLIED_GROUPS = [
  { key: "due", title: "Due now", edge: "bad",
    hint: "The day you set has come. Do it, then set the next step or log what happened." },
  { key: "unset", title: "No next step", edge: "warn",
    hint: "Write down what you owe them and by when." },
  { key: "set", title: "Coming up", edge: "",
    hint: "Each has a step and a date, and comes back on To do when it's due." },
];

// When they got back to you. A job reopened into this stage may have no reply date of its own, so it falls back to
// when it got here.
const repliedHeard = (job) => job.response_at || job.status_changed_at || "";

// Most pressing first within a group: the longest overdue, the reply that has waited longest, the soonest date.
const repliedOrder = (a, b) => (a.next_action_date || "").localeCompare(b.next_action_date || "")
  || repliedHeard(a).localeCompare(repliedHeard(b));

const repliedGroups = (jobs) => REPLIED_GROUPS
  .map((group) => ({ ...group, jobs: jobs.filter((job) => repliedGroup(job) === group.key).sort(repliedOrder) }))
  .filter((group) => group.jobs.length);

// Whole calendar days from one moment to a later one, as this computer's calendar counts them.
function repliedDaysBetween(from, to) {
  const start = toDate(from);
  const end = toDate(to);
  start.setHours(0, 0, 0, 0);
  end.setHours(0, 0, 0, 0);
  return Math.round((end - start) / 86400000);
}

// What the page keeps between redraws, since it's drawn afresh on every refresh: the folds you opened, the next steps
// you're changing, the outreach forms you opened, and each job's last full record.
function repliedMemo(memo) {
  memo.open = memo.open || {};
  memo.editing = memo.editing || {};
  memo.writing = memo.writing || {};
  return memo;
}

// A fold that stays open or closed across redraws.
function repliedFold(memo, key, cls, summary, ...children) {
  const fold = h("details", { class: cls, open: Boolean(memo.open[key]) }, h("summary", {}, summary), ...children);
  fold.addEventListener("toggle", () => { memo.open[key] = fold.open; });
  return fold;
}

// Whether there's unsaved text in these fields of a job, typed here or in its panel. Its box then stays open to show it.
const repliedDrafted = (id, fields) => fields.some((field) => field in (drafts.get(id) || {}));

const repliedBlock = (title, ...children) => h("div", { class: "replied-block" }, h("h5", {}, title), ...children);

// ---- The exchange so far ----

// A matched email's line in the timeline, as inbox.py writes it: From <sender> | Subject: <subject> | Date: <when>.
// Whoever sent the mail wrote both, so they're only ever shown as text.
function repliedMail(line) {
  const found = /^From (.*?) \| Subject: (.*?) \| Date: /s.exec(line || "");
  if (!found) return { sender: "", name: "", subject: line || "" };
  return { sender: found[1], name: found[1].replace(/\s*<[^>]*>\s*$/, ""), subject: found[2] };
}

// Any status settles the mail matched before it, as the server's possible reply works: it was the reply, or was read.
const REPLIED_SETTLES = new Set(["new", "shortlisted", "needs_fix", "ready", "applied", "responded", "interviewing", "offer",
  "accepted", "rejected", "ghosted", "withdrawn", "passed", "closed"]);

// The exchange with the employer, oldest first, from the job's timeline: when you applied, the mail matched to it, the
// reply you logged and each note you logged sending. Mail you dismissed is left out, and so is mail not dealt with
// yet, which the page shows on its own with its text.
function repliedThread(detail) {
  const entries = [];
  let pending = [];
  for (const event of [...(detail.events || [])].reverse()) {
    if (event.kind === "reply_detected") {
      const entry = { ts: event.ts, them: true, line: event.detail, mail: repliedMail(event.detail) };
      pending.push(entry);
      entries.push(entry);
    } else if (event.kind === "reply_dismissed") {
      // One that names no message settles them all, as store.open_replies has it.
      const named = entries.filter((entry) => entry.line && entry.line === event.detail);
      (named.length ? named : pending).forEach((entry) => { entry.dropped = true; });
      pending = pending.filter((entry) => !entry.dropped);
    } else if (event.kind === "reached_out") {
      entries.push({ ts: event.ts, them: false, wrote: event.detail || "" });
    } else if (REPLIED_SETTLES.has(event.kind) && !event.settles_nothing) {
      const afterMail = pending.length > 0;
      pending = [];
      if (event.kind === "applied") entries.push({ ts: event.ts, them: false, applied: true, note: event.detail || "" });
      // Logging the reply after its mail only repeats the mail, unless you wrote a note with it.
      if (event.kind === "responded" && (!afterMail || event.detail)) {
        entries.push({ ts: event.ts, them: !afterMail, logged: true, afterMail, note: event.detail || "" });
      }
    }
  }
  pending.forEach((entry) => { entry.dropped = true; });
  return entries.filter((entry) => !entry.dropped);
}

// One line of the exchange: when, who, and what was said. Reaching out is logged as "On Dec 1, to Sam Lee. A note.",
// and the day in it is the one you gave, which can be before the day you logged it.
function repliedEntry(entry) {
  let day = shortDate(entry.ts);
  let who;
  let said = "";
  if (entry.applied) {
    who = "You applied";
    said = entry.note;
  } else if (entry.mail) {
    who = h("span", { title: entry.mail.sender || null }, `${entry.mail.name || "They"} wrote`);
    said = entry.mail.subject ? `“${entry.mail.subject}”` : "";
  } else if (entry.logged) {
    who = entry.afterMail ? "Your note on it" : "They got back to you";
    said = entry.note;
  } else {
    const found = /^On ([A-Z][a-z]{2} \d{1,2})([\s\S]*)$/.exec(entry.wrote);
    if (found) day = found[1];
    const rest = (found ? found[2] : entry.wrote).trim();
    who = "You reached out";
    said = rest.startsWith(", to ") ? `To ${rest.slice(5)}` : rest.replace(/^\.\s*/, "");
  }
  return h("li", { class: `replied-entry ${entry.them ? "them" : "you"}` },
    h("time", { datetime: entry.ts }, day),
    h("div", {}, h("span", { class: "replied-who" }, who), said ? h("span", { class: "replied-said" }, said) : null));
}

const REPLIED_SHOWN = 6;

function repliedExchange(detail) {
  if (!detail) return repliedBlock("So far", h("p", { class: "muted" }, "Reading the timeline…"));
  const thread = repliedThread(detail);
  const shown = thread.slice(-REPLIED_SHOWN);
  const earlier = thread.length - shown.length;
  return repliedBlock("So far",
    shown.length ? h("ol", { class: "replied-thread" }, shown.map(repliedEntry)) : h("p", { class: "muted" }, "Nothing in the timeline about it."),
    earlier ? h("p", { class: "muted replied-earlier" }, `${plural(earlier, "earlier one")} in the job's timeline.`) : null);
}

// Mail matched to the job since you logged the reply. A status change or Dismiss settles it, as in the job's panel.
function repliedNewMail(ctx, job) {
  const reply = job.possible_reply;
  if (!reply) return null;
  const mail = repliedMail(reply.detail);
  const looks = REPLY_LOOKS[reply.kind];
  const more = reply.count > 1 ? ` One of ${reply.count} messages: Dismiss shows the next.` : "";
  return h("div", { class: "callout replied-mail" },
    h("strong", {}, `New mail since the reply${looks ? `, which ${looks}` : ""}`),
    h("p", { class: "reply-detail" }, mail.subject),
    mail.sender ? h("p", { class: "muted" }, `From ${mail.sender}`) : null,
    reply.excerpt ? repliedFold(ctx.memo, `mail-${job.id}`, "replied-mail-text", "Read its text",
      h("p", { class: "muted mail-note" }, MAIL_TEXT_NOTE), mailText(reply.excerpt)) : null,
    h("p", { class: "muted" }, `An automatic match${looks ? " on the sender and company" : ""}, which changes nothing by itself.${looks ? "" : " Check the address it's from."}${more}`),
    h("div", { class: "row" },
      reply.kind === "rejection" ? [repliedRejected(job, "Log the rejection", "btn small primary"), repliedEncouraged(job, "btn small")]
        : !reply.kind && reply.interviewed ? [stageAct(job, "Log the reply", { action: "heard_back", kind: "reply", note: "" }, {
          cls: "btn small primary", done: `Logged the reply from ${job.company}.` }), repliedRejected(job, "Log the rejection", "btn small")] : null,
      stageAct(job, "Dismiss", dismissReply(job), { cls: "btn small", title: "It isn't about this job, or there's nothing in it to act on",
        done: `Dismissed. The mail stays in ${job.company}'s timeline.` })));
}

// ---- The next step ----

function repliedNext(ctx, job, group) {
  const memo = ctx.memo;
  // Change opens the box for the step as it was then, so once a new one is saved, the box closes.
  const saved = `${job.next_action || ""}|${job.next_action_date || ""}`;
  const editing = group === "unset" || memo.editing[job.id] === saved || repliedDrafted(job.id, ["nextText", "nextDate"]);
  const step = (job.next_action || "").trim();
  const days = daysUntil(job.next_action_date);
  const parts = [h("h5", {}, "Next step")];
  if (group === "unset") {
    parts.push(h("p", { class: "replied-none" }, step ? "This has no date, so it never comes due. Give it one." : "None yet. What do you owe them, and by when?"));
  } else if (!editing) {
    // While it's being changed, the box shows the step instead.
    const when = days < 0 ? `${plural(-days, "day")} overdue` : days === 0 ? "due today" : days === 1 ? "tomorrow" : `in ${days} days`;
    const tone = days <= 0 ? " bad" : days === 1 ? " warn" : "";
    parts.push(h("p", { class: "replied-step" }, step || "A date, with no step written"),
      h("p", { class: `replied-when${tone}` }, `${dayName(job.next_action_date)} · ${when}`));
  }
  const card = () => document.querySelector(`#stage-page .replied-card[data-replied="${job.id}"]`);
  if (editing) {
    // Cancel throws away what was typed, here and in the job's panel, which share it.
    const cancel = group === "unset" ? [] : [h("button", { class: "btn small", type: "button", onclick: () => {
      delete memo.editing[job.id];
      forgetDraft(job.id, ["nextText", "nextDate"]);
      ctx.redraw();
      const change = card() && card().querySelector(".replied-change");
      if (change) change.focus();
    } }, "Cancel")];
    parts.push(stageNextStep(job, { placeholder: "e.g. Send the recruiter times for a call", extra: cancel }));
  } else {
    parts.push(h("div", { class: "row" }, h("button", { class: "btn small replied-change", type: "button", onclick: () => {
      memo.editing[job.id] = saved;
      ctx.redraw();
      const box = card() && card().querySelector(".stage-next input");
      if (box) box.focus();
    } }, group === "due" ? "Set the next one" : "Change")));
  }
  return h("div", { class: "replied-next" }, parts);
}

// ---- Before you answer ----

// The parts of notes.md to read before you talk to them. Tailoring writes the gaps to prepare for and the claims to
// word carefully under headings of their own; anything else in the file stays in the job's panel.
function repliedNoteParts(text) {
  return String(text || "").replace(/\r\n?/g, "\n").split(/^(?=## )/m)
    .map((part) => part.match(/^## +(.*?)\s*#*\s*(?:\n|$)([\s\S]*)$/))
    .filter((found) => found && /gap|careful|prepare|interview|question/i.test(found[1]) && found[2].trim())
    .map(([, heading, body]) => ({ heading, body }));
}

const repliedLower = (text) => text.charAt(0).toLowerCase() + text.slice(1);

// The documents they read: the ones in the form you uploaded, Word for Workday and PDF elsewhere, else whatever was kept.
function repliedSentFiles(job) {
  const sent = job.sent_files || [];
  const kind = uploadKind(job);
  const built = sent.filter((file) => file.endsWith(kind));
  const docs = built.length ? built : sent.filter((file) => /\.(pdf|docx)$/i.test(file));
  return docs.length ? docs : sent;
}

function repliedFileLabel(file) {
  const name = file.split("/").pop();
  const what = /cover/i.test(name) ? "Cover letter" : /resume/i.test(name) ? "Resume" : name;
  const ext = (name.match(/\.(\w+)$/) || [])[1];
  return what === name || !ext ? name : `${what} ${ext.toUpperCase()}`;
}

function repliedSent(job, detail) {
  const files = repliedSentFiles(job);
  const href = safeHref(job.url);
  const posting = href ? h("a", { class: "btn small", href, target: "_blank", rel: "noopener noreferrer",
    title: job.posting_closed_at ? `The listing came down around ${shortDate(job.posting_closed_at)}, so this may not open. The job's panel keeps its text.` : null },
  "The posting") : null;
  const prepFile = detail && detail.prep_file ? fileLink(detail.prep_file, "Interview prep brief", "btn small") : null;
  const links = [...files.map((file) => fileLink(file, repliedFileLabel(file), "btn small")), prepFile, posting].filter(Boolean);
  return repliedBlock("What you sent",
    files.length ? null : h("p", { class: "muted" }, "No copy of what you sent is on file."),
    links.length ? h("div", { class: "row" }, links) : null,
    repliedPrepRun(job, detail));
}

// Interview prep, which Claude writes from the posting, your resume and your fact bank. Starting it asks first, as
// the job's panel does, since it uses your Claude plan.
function repliedPrepRun(job, detail) {
  if (!detail || !detail.can_prep) return null;
  const running = Boolean(job.prep && job.prep.state === "running");
  const kept = detail.prep_file ? "The new brief replaces this one only if it passes the assay." : "The brief is kept only if it passes the assay.";
  const button = stageAct(job, running ? "Writing interview prep…" : detail.prep_file ? "Redo interview prep" : "Interview prep",
    { action: "interview_prep" }, { cls: "btn small", title: demoTitle(),
      ask: `Have Claude write an interview prep brief from the posting, your resume and your fact bank?${spendLead("prep")}\n\n${kept}${spendSaid("prep")}${sendsSaid("prep")}`,
      done: `Claude is writing the interview prep for ${job.company}.` });
  button.disabled = running || inDemo() || Boolean(detail.prep_blocked);
  if (detail.prep_blocked) button.title = detail.prep_blocked;
  const failed = job.prep && job.prep.state === "failed" ? h("p", { class: "muted" }, `The last try failed ${ago(job.prep.at)}. The job's panel says why.`) : null;
  return h("div", { class: "replied-prep-run" },
    detail.prep_file ? null : h("p", { class: "muted" }, "A prep brief for the call, written by Claude from the posting, your resume and your fact bank."),
    failed, h("div", { class: "row" }, button));
}

// What the research run found about how the employer works, its short version only, each point linked to its source.
// The job's panel has the whole report and the button to run it again.
function repliedEmployer(detail) {
  if (!detail) return null;
  const c = detail.culture;
  const report = c && c.report;
  const brief = report && (report.sections.find((section) => section.heading === "In short") || report.sections[0]);
  if (brief) {
    const sources = new Map((report.sources || []).map((source) => [source.n, source]));
    const cite = (n) => {
      const source = sources.get(n);
      const href = source && safeHref(source.url);
      return href ? h("a", { class: "cite", href, target: "_blank", rel: "noopener noreferrer", title: source.title }, `[${n}]`) : null;
    };
    return repliedBlock("The employer, in short",
      h("ul", { class: "replied-points" }, brief.points.map((point) => h("li", {}, point.text, (point.sources || []).map(cite)))),
      h("p", { class: "muted" }, `Written by Claude from a web search, ${ago(report.generated_at)}${c.stale ? ", so it may be out of date" : ""}. `
        + "Open a source before relying on a point. The job's panel has the rest."));
  }
  const links = (detail.culture_links || []).filter((link) => safeHref(link.url));
  if (!links.length) return null;
  return repliedBlock("The employer",
    h("p", { class: "muted" }, "Not researched yet: the job's panel can have Claude do it. Or read reviews yourself: ",
      links.flatMap((link, i) => [i ? " · " : "", h("a", { href: safeHref(link.url), target: "_blank", rel: "noopener noreferrer" }, link.name)])));
}

function repliedPrep(ctx, job, detail) {
  const notes = detail ? repliedNoteParts(detail.notes_md) : [];
  const own = (job.notes || "").trim();
  const pay = (job.comp || "").trim();
  const short = shortPay(pay);
  const facts = [
    job.fit ? repliedBlock("Fit", h("p", {}, fitPill(job),
      job.fit_reason ? [" ", job.fit_reason] : null)) : null,
    repliedBlock("Pay", pay ? h("p", { class: "replied-pay" }, short) : h("p", { class: "muted" }, "The posting gives none. They may ask what you expect, so have a number ready."),
      pay && short !== pay ? h("p", { class: "muted" }, pay) : null),
    repliedBlock("Where", h("p", {}, shortPlace(job.location), milesTag(job))),
    repliedSent(job, detail),
  ];
  const employer = repliedEmployer(detail);
  const reading = [
    own ? repliedBlock("Your notes", h("p", { class: "replied-own" }, clip(own, 600))) : null,
    ...notes.map((part) => repliedBlock(part.heading, h("div", { class: "markdown replied-notes" }, markdown(part.body)))),
    employer,
  ].filter(Boolean);
  const named = [own ? "your notes" : "", ...notes.map((part) => repliedLower(part.heading)), job.fit ? "fit" : "", "pay", "what you sent",
    employer ? "the employer" : ""].filter(Boolean);
  return repliedFold(ctx.memo, `prep-${job.id}`, "replied-prep",
    ["Before you answer", h("span", { class: "replied-prep-what" }, `: ${listed(named)}`)],
    h("div", { class: `replied-prep-grid${reading.length ? "" : " single"}` },
      h("div", { class: "replied-facts" }, facts),
      reading.length ? h("div", { class: "replied-reading" }, reading) : null));
}

// ---- What happened, and reaching out ----

const repliedEncouraged = (job, cls) => stageAct(job, ENCOURAGED_LABEL, { action: "heard_back", kind: "rejected", encouraged: true, note: "" }, {
  cls, title: ENCOURAGED_MEANS, askNote: encouragedAsk(job),
  done: `Logged the rejection. ${stageNamed(job)} is under Interested in you on Companies.` });

const repliedRejected = (job, label, cls) => stageAct(job, label, { action: "heard_back", kind: "rejected", note: "" }, {
  cls, ask: `Log that ${job.company} turned you down?\n\nIt moves to Closed, and still counts as hearing back.`,
  done: `${stageNamed(job)} moved to Closed as rejected.` });

function repliedFoot(ctx, job) {
  const heard = (kind) => ({ action: "heard_back", kind, note: "" });
  const writing = ctx.memo.writing[job.id] || repliedDrafted(job.id, ["outreachDay", "outreachTo", "outreachNote"]);
  return h("div", { class: "replied-foot" },
    h("div", { class: "row replied-moves", role: "group", "aria-label": `What happened with ${job.company}` },
      h("span", { class: "replied-label", "aria-hidden": "true" }, "What happened"),
      stageAct(job, "Interview", heard("interview"), { cls: "btn primary", title: "An interview is set. Moves it to Interviewing, next step and all.",
        done: `${stageNamed(job)} moved to Interviewing.` }),
      stageAct(job, "Offer", heard("offer"), { title: "They made an offer. Moves it to Offer.", done: `${stageNamed(job)} moved to Offer.` }),
      repliedRejected(job, "Rejected", "btn"),
      repliedEncouraged(job, "btn"),
      stageAct(job, "Withdraw", { action: "status", status: "withdrawn", note: "" }, {
        ask: `Withdraw from ${job.company}: ${job.title}?\n\nIt moves to Closed. Pyrite doesn't write to anyone, so tell them yourself.`,
        done: `${stageNamed(job)} moved to Closed as withdrawn.` })),
    // The form takes this button's place while it's open, and Cancel brings it back.
    writing ? null : h("button", { class: "btn small replied-write", type: "button",
      title: "Note a message you sent them, such as your answer to this reply",
      onclick: () => {
        ctx.memo.writing[job.id] = true;
        ctx.redraw();
        const box = document.querySelector(`#stage-page .replied-card[data-replied="${job.id}"] .replied-outreach input`);
        if (box) box.focus();
      } }, "Log outreach"));
}

// A message you sent them, logged as the job panel's Reaching out does, with the same unsaved text. It goes in the
// timeline, and so into the exchange above.
function repliedOutreach(ctx, job) {
  const fields = ["outreachDay", "outreachTo", "outreachNote"];
  if (!ctx.memo.writing[job.id] && !repliedDrafted(job.id, fields)) return null;
  const today = localToday();
  const to = h("input", { placeholder: "Who, such as the recruiter (optional)", "aria-label": `Who you wrote to at ${job.company}`, maxlength: "120" });
  keepDraft(job.id, "outreachTo", to, "");
  const note = h("input", { placeholder: "What you sent or asked (optional)", "aria-label": `What you sent ${job.company}`, maxlength: String(LIMITS.note) });
  keepDraft(job.id, "outreachNote", note, "");
  const day = h("input", { type: "date", max: today, "aria-label": `Day you wrote to ${job.company}` });
  keepDraft(job.id, "outreachDay", day, today);
  const close = () => {
    delete ctx.memo.writing[job.id];
    forgetDraft(job.id, fields);
  };
  const send = h("button", { class: "btn small", type: "button", onclick: async () => {
    send.disabled = true;
    try {
      await api(`/api/job/${job.id}/action`, { action: "reached_out", date: day.value, to: to.value, note: note.value });
    } catch (err) {
      send.disabled = false;
      toast(`${job.company}: ${err.message}`);
      return;
    }
    close();
    toast(`Logged in ${job.company}'s timeline.`);
    await refresh();
  } }, "Reached out");
  const cancel = h("button", { class: "btn small", type: "button", onclick: () => {
    close();
    ctx.redraw();
    const open = document.querySelector(`#stage-page .replied-card[data-replied="${job.id}"] .replied-write`);
    if (open) open.focus();
  } }, "Cancel");
  return h("div", { class: "replied-outreach" },
    h("h5", {}, "Log outreach"),
    h("p", { class: "muted" }, "A message you sent them, such as your answer to this reply. It goes in the job's timeline."),
    h("div", { class: "replied-outreach-fields" }, to, note),
    h("div", { class: "row" }, day, send, cancel));
}

// ---- The page ----

function repliedHead(job) {
  const heard = repliedHeard(job);
  const took = job.applied_at && heard ? repliedDaysBetween(job.applied_at, heard) : null;
  const after = took === null ? "" : took <= 0 ? ", the day you applied" : `, ${plural(took, "day")} after you applied`;
  const pills = [
    job.possible_reply ? pill("warn", "New mail", "Mail matched to this job since you logged the reply. It's below.") : null,
    job.posting_closed_at ? pill("info", "Posting down", `The listing came down around ${shortDate(job.posting_closed_at)}. They wrote back, so the role may still be open: ask.`) : null,
  ].filter(Boolean);
  return h("div", { class: "replied-head" },
    h("h4", { class: "replied-title" }, stageOpen(job, { class: "replied-open", title: "Open the job's panel" },
      h("span", { class: "replied-co" }, job.company), h("span", { class: "replied-ti" }, job.title))),
    pills.length ? h("div", { class: "signals" }, pills) : null,
    heard ? h("p", { class: "replied-meta" }, `Heard back ${shortDate(heard)}${after}`, h("span", { class: "muted" }, ` · ${dueText(heard)}`)) : null);
}

function repliedCard(ctx, job, group) {
  const detail = stageDetail(job);
  return h("div", { class: `replied-card${group.edge ? ` ${group.edge}` : ""}`, "data-replied": String(job.id) },
    repliedHead(job),
    h("div", { class: "replied-body" },
      // The exchange reads oldest first, so new mail comes last, after what it answers.
      h("div", { class: "replied-story" }, repliedExchange(detail), repliedNewMail(ctx, job)),
      repliedNext(ctx, job, group.key)),
    repliedPrep(ctx, job, detail),
    repliedFoot(ctx, job),
    repliedOutreach(ctx, job));
}

stagePage("replied", {
  lede(ctx) {
    const due = ctx.jobs.filter((job) => repliedGroup(job) === "due").length;
    const unset = ctx.jobs.filter((job) => repliedGroup(job) === "unset").length;
    if (!ctx.jobs.length) return "Where a reply that isn't a no waits for your answer, until an interview is set.";
    if (due) return `They wrote back, so it's your move. ${due === 1 ? "One next step is due: do it" : `${due} next steps are due: do them`}, then set the next one or log what happened.`;
    if (unset) return `They wrote back, so it's your move. ${unset === 1 ? "One has" : `${unset} have`} no next step: write down what you owe them and by when.`;
    return "They wrote back, and each has a next step with a date. Log the interview once it's booked.";
  },
  empty: "No replies to answer. When an employer writes back about an application, Got a reply on that job brings it here.",
  render(ctx) {
    repliedMemo(ctx.memo);
    return h("div", { class: "replied" }, repliedGroups(ctx.jobs).map((group) => stageSection(
      [group.title, h("span", { class: "column-count" }, group.jobs.length)], group.hint,
      h("div", { class: "replied-list" }, group.jobs.map((job) => repliedCard(ctx, job, group))))));
  },
});
