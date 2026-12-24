"use strict";
// Waiting to hear: the applications you've sent that haven't heard back. Once one is sent, what's left is to read what
// comes back, nudge the ones that have waited long enough, and let go of the ones gone silent. So the page puts the
// ones that need you first, grouped by why, each with the step it needs under it, and then the rest, still waiting,
// oldest first, since the oldest are next to need a nudge. Every row has a bar for its time out, all on one scale with
// a line a week, and a notch where its next step falls, so how long each has waited, and whether it's past its
// follow-up, reads at a glance down the page.
//
// The thresholds behind it (follow_up_days, quiet_days, ghost_after_down_days) live in search.toml and the state
// doesn't carry them, so the page goes by what each job says: its next step's date, and the server's quiet and
// follow_up_due flags.

// Why an application needs you, in the to-do list's order: a possible reply, a follow-up that's due, a posting that came
// down, one gone quiet, then a note to send in the first days. Each has its tag, its tone, how the heading's line counts
// it, and what all of its group have in common, said once over them.
const WAITING_KINDS = {
  reply: { label: "Possible reply", tone: "warn", count: ["possible reply", "possible replies"],
    cause: "Mail that may answer one of these. Read it, then log what it says, or Dismiss a wrong match. Only your buttons change a status." },
  due: { label: "Follow up", tone: "warn", count: ["follow-up due", "follow-ups due"],
    cause: "Their next step's date has come. For a follow-up, send a short note asking where things stand, then log it with I followed up, which moves the reminder on." },
  down: { label: "Posting down", tone: "bad", count: ["posting down", "postings down"],
    cause: "Postings you applied to that came down, so the job may be filled. Mark one ghosted or rejected if you think so, or set a next step to keep it here." },
  quiet: { label: "Gone quiet", tone: "warn", count: ["gone quiet", "gone quiet"],
    cause: "No reply in a long while. Mark each ghosted, or send one last note and log it." },
  reach: { label: "Reach out", tone: "info", count: ["note to send", "notes to send"],
    cause: "Sent in the last few days with no note to the hiring manager logged. Find them, send one short note, then log it with I reached out." },
};

// What each status button sends, and what the toast says once it has gone through.
const WAITING_OUTCOMES = {
  reply: { label: "Got a reply", body: { action: "heard_back", kind: "reply" }, done: (job) => `Logged a reply from ${job.company}. It's under Replied now.` },
  interview: { label: "Interview", body: { action: "heard_back", kind: "interview" }, done: (job) => `${job.company} is under Interviewing now.` },
  rejected: { label: "Rejected", body: { action: "heard_back", kind: "rejected" }, done: (job) => `Logged the rejection from ${job.company}. It's under Closed now.` },
  encouraged: { label: ENCOURAGED_LABEL, title: ENCOURAGED_MEANS, body: { action: "heard_back", kind: "rejected", encouraged: true },
    done: (job) => `Logged the rejection. ${job.company} is under Interested in you on Companies.` },
  ghosted: { label: "Ghosted", body: { action: "status", status: "ghosted" }, done: (job) => `Marked ${job.company} ghosted. Reopen it from Closed if they get in touch.` },
  withdrawn: { label: "Withdraw", body: { action: "status", status: "withdrawn" }, done: (job) => `Withdrew from ${job.company}. It's under Closed now.` },
};

// The shortest and longest the bars' scale goes, in days. Two weeks fits a first week's follow-up with room to see it
// pass. Past ten weeks every application has long gone quiet, so one forgotten for months doesn't squash the rest.
const WAITING_SCALE = [14, 70];

stagePage("waiting", {
  lede(ctx) {
    if (!ctx.jobs.length) return "Applications you've sent that haven't heard back.";
    const { groups } = waitingSplit(ctx);
    const parts = Object.entries(groups).filter(([, jobs]) => jobs.length)
      .map(([kind, jobs]) => `${jobs.length} ${WAITING_KINDS[kind].count[jobs.length === 1 ? 0 : 1]}`);
    const needs = Object.values(groups).reduce((sum, jobs) => sum + jobs.length, 0);
    if (needs) return `Out of your hands. ${needs} ${needs === 1 ? "needs" : "need"} you now: ${listed(parts)}.`;
    const next = ctx.jobs.filter((j) => j.next_action_date).sort((a, b) => a.next_action_date.localeCompare(b.next_action_date))[0];
    if (!next) return "Out of your hands. Nothing needs you now.";
    return `Out of your hands. Nothing needs you until ${dayName(next.next_action_date)}, when ${next.company} is due ${next.next_action === "Follow up" ? "a follow-up" : "its next step"}.`;
  },
  // A board check also reads the mail, which is where a reply turns up, and finds postings that came down. With nothing
  // sent, there's nothing for it to find here.
  actions(ctx) {
    if (!ctx.jobs.length) return [];
    const task = (ctx.state.tasks || {}).sweep;
    const busy = Boolean(task && task.state === "running");
    const why = notReady("sweep") || (ctx.state.demo ? DEMO_NO_RUNS : "");
    return [h("button", { class: "btn", type: "button", disabled: busy || Boolean(why),
      title: why || "Reads your mail for replies, and the boards for postings that came down, as the morning check does. Uses no AI.",
      onclick: () => startRun("sweep") }, busy ? "Checking…" : "Check mail and boards")];
  },
  empty: "Nothing is waiting to hear back. A job comes here when you click I applied on it under Ready to send.",
  render(ctx) {
    const { groups, rest, reachOn } = waitingSplit(ctx);
    const scale = waitingScale(ctx.jobs);
    const needs = Object.entries(groups).filter(([, jobs]) => jobs.length);
    const median = ctx.state.stats && ctx.state.stats.median_days_to_reply;
    const replies = median === null || median === undefined ? "" : ` Replies so far have come a median of ${plural(Math.round(median), "day")} after applying.`;
    return h("div", { class: "waiting-page" },
      h("div", { class: "waiting-meta" }, waitingMailLine(ctx.state), waitingLegend()),
      needs.length ? stageSection("Needs you", "Most urgent first, and the oldest first within each.",
        waitingTable(scale, needs.flatMap(([kind, jobs]) => [waitingGroupHead(kind, jobs.length),
          ...jobs.map((job) => waitingRow(ctx, job, scale, kind, reachOn))]))) : null,
      rest.length ? stageSection(needs.length ? "Still waiting" : "Waiting",
        `Nothing to do on these until their next step comes, oldest first.${replies}`,
        waitingTable(scale, rest.map((job) => waitingRow(ctx, job, scale, "", reachOn)))) : null);
  },
});

// ---- Sorting them out ----

// A sent application whose posting came down and that you haven't updated since: no reply, decision or next step of
// your own. The daily pan marks these ghosted after a while, as discover.waiting_on_gone has it.
const waitingGone = (job) => Boolean(job.posting_closed_at) && ["", "Follow up"].includes(job.next_action || "");

// Why a job needs you, apart from mail: the same order the to-do list goes by, so each job is in one group only. ""
// when it's simply waiting. `reachOn` says whether the to-do list reminds you to reach out at all.
function waitingState(job, reachOn) {
  if (waitingGone(job)) return "down";
  if (job.quiet) return "quiet";
  if (job.follow_up_due) return "due";
  const days = job.days_since_applied;
  if (reachOn && !job.reached_out && days >= 1 && days <= 3) return "reach";
  return "";
}

// The jobs that need you, by why, and the rest, each oldest first. A possible reply comes first whatever else is true.
function waitingSplit(ctx) {
  // `reach_out = false` in search.toml turns the reminder off, and the state says so only by leaving its item off the
  // to-do list. An application in its first days always makes one otherwise.
  const reachOn = (ctx.state.orders || []).some((o) => o.kind === "Reach out");
  const groups = Object.fromEntries(Object.keys(WAITING_KINDS).map((kind) => [kind, []]));
  const rest = [];
  const oldest = [...ctx.jobs].sort((a, b) => (a.applied_at || "").localeCompare(b.applied_at || ""));
  for (const job of oldest) {
    const kind = job.possible_reply ? "reply" : waitingState(job, reachOn);
    (kind ? groups[kind] : rest).push(job);
  }
  return { groups, rest, reachOn };
}

// ---- Time ----

// Whole calendar days since a job was sent, as the bars draw it. The next step's date is a calendar day, so the bar
// counts the same way and a notch a week after applying sits on the week's line.
const waitingDaysOut = (job) => Math.max(-daysUntil(job.applied_at), 0);

// How many days after applying its next step falls, or null without a date.
const waitingStepDay = (job) => (job.next_action_date ? waitingDaysOut(job) + daysUntil(job.next_action_date) : null);

// One scale for every bar on the page, in whole weeks, long enough for the oldest application and the furthest next step.
function waitingScale(jobs) {
  const longest = Math.max(0, ...jobs.map((job) => Math.max(waitingDaysOut(job), waitingStepDay(job) || 0)));
  const [least, most] = WAITING_SCALE;
  return Math.min(Math.max(Math.ceil((longest + 1) / 7) * 7, least), most);
}

// A job's time out: a bar from the day it was sent to today, a notch where its next step falls, and the part past that
// notch in orange once the step is due. A red notch marks the day its posting came down. The words beside it say all
// of this too, so the bar is left out for a screen reader.
function waitingStrip(job, scale) {
  const at = (days) => (Math.min(Math.max(days, 0), scale) / scale) * 100;
  const out = waitingDaysOut(job);
  const parts = [h("span", { class: "waiting-bar", style: `width: ${at(out)}%` })];
  const step = waitingStepDay(job);
  if (step !== null) {
    if (job.follow_up_due) {
      const from = Math.min(step, out);
      parts.push(h("span", { class: "waiting-over", style: `left: ${at(from)}%; width: ${at(out) - at(from)}%` }));
    }
    parts.push(h("span", { class: "waiting-mark", style: `left: ${at(step)}%` }));
  }
  if (job.posting_closed_at) parts.push(h("span", { class: "waiting-mark down", style: `left: ${at(out + daysUntil(job.posting_closed_at))}%` }));
  return h("span", { class: "waiting-strip", "aria-hidden": "true", style: `--week: ${(7 / scale) * 100}%` }, parts);
}

// How long it has been out, in the server's days, which the to-do list and the board say too.
function waitingAge(days) {
  if (!days) return "Today";
  return plural(days, "day");
}

// ---- What the page is built from ----

// What the mail says about this stage: whether it's being read, so a reply would show here, and when it last was.
function waitingMailLine(state) {
  const mail = (state.sources || []).filter(isMail);
  if (!mail.length) {
    return h("p", { class: "waiting-mail-line" }, "Pyrite isn't reading your mail, so log each reply with the buttons here. ",
      h("button", { class: "linkish", type: "button", onclick: () => showTab("settings/mail") }, "Set up mail"));
  }
  const read = mail.map((source) => source.last_ok).filter(Boolean).sort().at(-1);
  if (mail.some((source) => source.last_error)) {
    return h("p", { class: "waiting-mail-line bad" },
      read ? `The last mail check failed. Mail was last read ${ago(read)}, so a newer reply may be missing here. `
        : "The last mail check failed, and no mail has been read yet. ",
      h("button", { class: "linkish", type: "button", onclick: () => showTab("sources") }, "Open Sources"));
  }
  return h("p", { class: "waiting-mail-line" }, read
    ? `Mail read ${ago(read)}. Mail that looks like a reply shows here.`
    : "Mail hasn't been read yet. Mail that looks like a reply will show here.");
}

// What the bars' marks mean, once for the page.
function waitingLegend() {
  const key = (swatch, words) => h("span", { class: "waiting-key" }, h("span", { class: `waiting-swatch ${swatch}`, "aria-hidden": "true" }), words);
  return h("p", { class: "waiting-legend" },
    key("bar", "Time since you applied, a line a week"), key("mark", "Next step"), key("over", "Past the next step"), key("down", "Posting came down"));
}

// A list of rows in a box, under a row naming its columns, with the bars' weeks along the top. That row only shows
// where the columns sit side by side, and every row says the same in words, so it's left out for a screen reader.
function waitingTable(scale, rows) {
  const weeks = scale / 7;
  const step = weeks > 5 ? 2 : 1;
  const ticks = [];
  for (let week = 0; week <= weeks; week += step) {
    ticks.push(h("span", { style: `left: ${(week / weeks) * 100}%` }, week ? `${week}w` : "0"));
  }
  return h("div", { class: "waiting-table" },
    h("div", { class: "waiting-head", "aria-hidden": "true" },
      h("span", {}, "Application"),
      h("span", { class: "waiting-time" }, h("span", { class: "waiting-axis" }, ticks), h("span", { class: "waiting-age" }, "Out")),
      h("span", {}, "Next step"), h("span", {})),
    h("ul", { class: "waiting-list" }, rows));
}

// The heading over one group of what needs you: its tag, how many, and what they have in common.
function waitingGroupHead(kind, count) {
  const def = WAITING_KINDS[kind];
  return h("li", { class: "waiting-group" },
    h("h4", {}, h("span", { class: `waiting-tag ${def.tone}` }, def.label, h("span", { class: "waiting-tag-count" }, String(count)))),
    h("p", { class: "muted" }, def.cause));
}

// The next step and when, which Follow up goes by: set when you applied, and moved on by a note you log or a step of your own.
function waitingNext(job) {
  if (!job.next_action_date) {
    return h("span", { class: "waiting-next" }, h("span", { class: "waiting-next-what" }, job.next_action ? clip(job.next_action, 60) : "None set"),
      h("span", { class: "waiting-next-when" }, "No date"));
  }
  const what = job.next_action === "Follow up" || !job.next_action ? "Follow up" : job.next_action;
  return h("span", { class: `waiting-next${job.follow_up_due ? " due" : ""}`, title: what },
    h("span", { class: "waiting-next-what" }, what),
    h("span", { class: "waiting-next-when" }, `${shortDate(job.next_action_date)}, ${dueText(job.next_action_date)}`));
}

// What else is true of a job, beyond the group it's in: a warning about it, and a note you've logged.
function waitingPills(job, kind, state) {
  const pills = [];
  if (job.scam_alert) pills.push(pill("bad", "Possible scam", `Mail naming this company looked like a scam: ${job.scam_alert.reasons.join("; ")}`));
  if ((job.changed_after_sending || []).length) pills.push(pill("bad", "Changed after sending", `${noLongerMatch(job.changed_after_sending)} the sent copy`));
  if (job.posting_closed_at && kind !== "down") pills.push(pill("bad", "Posting down", `The posting came down ${dueText(job.posting_closed_at)}.`));
  if (state && state !== kind && state !== "down") pills.push(pill(WAITING_KINDS[state].tone, WAITING_KINDS[state].label));
  if (job.reached_out) pills.push(pill("info", "Reached out", "You've logged a note to them. The job's timeline has each one."));
  return pills;
}

// Which of a page's folds are open, by job: the status buttons, the next step editor and the mail. Kept in the page's
// memo, so a redraw shows them as you left them.
function waitingOpen(ctx, name) {
  const open = ctx.memo.open || (ctx.memo.open = {});
  return open[name] || (open[name] = new Set());
}

// A button that shows or hides a part of a row in place, without drawing the page again, so focus stays on it.
function waitingToggle(ctx, job, name, label, part, cls = "btn small") {
  const open = waitingOpen(ctx, name);
  part.id = `waiting-${name}-${job.id}`;
  part.hidden = !open.has(job.id);
  const button = h("button", { class: cls, type: "button", "aria-expanded": String(open.has(job.id)), "aria-controls": part.id }, label);
  button.addEventListener("click", () => {
    const now = !open.has(job.id);
    if (now) open.add(job.id);
    else open.delete(job.id);
    part.hidden = !now;
    button.setAttribute("aria-expanded", String(now));
  });
  return button;
}

const waitingOutcome = (job, key, cls = "btn small") => stageAct(job, WAITING_OUTCOMES[key].label, WAITING_OUTCOMES[key].body,
  { cls, done: WAITING_OUTCOMES[key].done(job), title: WAITING_OUTCOMES[key].title || null, undo: ["interview", "encouraged"].includes(key),
    askNote: key === "encouraged" ? encouragedAsk(job) : "" });

// Logs a note sent today, as Reached out in the job's panel does, but in one click. While the reminder is the automatic
// one, it moves on to count from today. The panel also logs who it went to and what it said.
function waitingReached(job, label, note, done, cls = "btn small") {
  return stageAct(job, label, { action: "reached_out", date: "", to: "", note }, { cls, done,
    title: "Logs a note you sent today in the job's timeline, and moves the follow-up reminder on. The job's panel also logs who it went to and what you said." });
}

// A possible reply: what it looks like, who it's from, and the start of its text, which its sender wrote, so it's text only.
function waitingReply(ctx, job) {
  const reply = job.possible_reply;
  const looks = REPLY_LOOKS[reply.kind];
  const shut = waitingOpen(ctx, "mail-shut");
  const more = reply.count > 1 ? ` One of ${reply.count} messages: Dismiss shows the next.` : "";
  const text = reply.excerpt ? h("details", { class: "waiting-mail", open: !shut.has(job.id) },
    h("summary", {}, "Read its text"), h("p", { class: "muted mail-note" }, MAIL_TEXT_NOTE), mailText(reply.excerpt)) : null;
  if (text) text.addEventListener("toggle", () => (text.open ? shut.delete(job.id) : shut.add(job.id)));
  return [h("p", { class: "waiting-says" }, h("strong", {}, looks ? `${capitalized(looks)}.` : "A possible reply."),
    ` An automatic match on the sender and company, which changes nothing by itself.${more}`),
  h("p", { class: "reply-detail" }, replyDetailShown(reply.detail)), text];
}

// What one group asks of a job: its own words, and the buttons for the step it needs. Returns the words, the buttons,
// which status buttons they already cover, so the fold of status buttons doesn't offer them twice, and the folds they
// open, for the row to put under them.
function waitingStep(ctx, job, kind) {
  const result = waitingStepFor(ctx, job, kind);
  return { says: [], buttons: [], covers: [], folds: [], ...result };
}

function waitingStepFor(ctx, job, kind) {
  const folds = [];
  // A next step of your own, which keeps a job whose posting came down from counting as ghosted, and replaces the
  // automatic follow-up. Its text is shared with the job's panel until you save it in either.
  const step = (label, hint = "") => {
    const part = h("div", { class: "waiting-step" }, hint ? h("p", { class: "muted" }, hint) : null,
      stageNextStep(job, { placeholder: "e.g. Ask the recruiter whether it's filled" }));
    folds.push(part);
    return waitingToggle(ctx, job, "step", label, part);
  };
  switch (kind) {
    case "reply": {
      const dismiss = stageAct(job, "Dismiss", dismissReply(job), { cls: "btn small", done: `Dismissed the mail match for ${job.company}.`,
        title: "It isn't a reply to this application. Takes it off this list; the timeline keeps it." });
      if (job.possible_reply.kind === "rejection") {
        return { says: waitingReply(ctx, job), buttons: [stageAct(job, "Log the rejection", WAITING_OUTCOMES.rejected.body,
          { cls: "btn small primary", done: WAITING_OUTCOMES.rejected.done(job) }), waitingOutcome(job, "encouraged"), waitingOutcome(job, "reply"), dismiss], covers: ["rejected", "encouraged", "reply"] };
      }
      if (job.possible_reply.kind === "response") {
        return { says: waitingReply(ctx, job), buttons: [stageAct(job, "Log the reply", WAITING_OUTCOMES.reply.body,
          { cls: "btn small primary", done: WAITING_OUTCOMES.reply.done(job) }), waitingOutcome(job, "interview"), dismiss], covers: ["reply", "interview"] };
      }
      return { says: waitingReply(ctx, job), buttons: [waitingOutcome(job, "reply", "btn small primary"), waitingOutcome(job, "rejected"), dismiss], covers: ["reply", "rejected"] };
    }
    case "due":
      // A next step you wrote yourself: it's yours to do, then to change.
      if (job.next_action && job.next_action !== "Follow up") {
        return { says: [h("p", { class: "waiting-says" }, `Your next step: ${job.next_action}`)], buttons: [step("Change next step")], folds };
      }
      return { buttons: [waitingReached(job, "I followed up", "Followed up.",
        `Logged your follow-up to ${job.company}. The next reminder counts from today.`, "btn small primary")] };
    case "down": {
      // The server's words say when it will count as ghosted, from ghost_after_down_days, which the state doesn't carry.
      const order = (ctx.state.orders || []).find((o) => o.kind === "Posting down" && o.job_id === job.id);
      return { says: [h("p", { class: "waiting-says" }, order ? order.detail : `The posting came down ${dueText(job.posting_closed_at)} and you haven't heard.`)],
        buttons: [waitingOutcome(job, "ghosted"), waitingOutcome(job, "rejected"),
          step("Set a next step", "Write a step of your own in place of Follow up, which alone doesn't keep it here.")],
        covers: ["ghosted", "rejected"], folds };
    }
    // Whether you've nudged them already is what decides between the two.
    case "quiet":
      return { says: [h("p", { class: "waiting-says" }, `No reply in ${plural(job.days_since_applied, "day")}, `
        + (job.reached_out ? "though you've logged a note to them." : "and no note to them logged."))], covers: ["ghosted"],
        buttons: [waitingOutcome(job, "ghosted", "btn small primary"), waitingReached(job, "I sent a last note", "One last note.", `Logged your last note to ${job.company}.`)] };
    case "reach":
      return { buttons: [waitingReached(job, "I reached out", "", `Logged your note to ${job.company}. Its follow-up reminder counts from today.`, "btn small primary")] };
    default:
      return {};
  }
}

// One application: what it is and when it went, its bar, its next step, and Update status, which opens every status
// button. A job that needs you also says why and has the step it needs under it.
function waitingRow(ctx, job, scale, kind, reachOn) {
  const state = waitingState(job, reachOn);
  const { says, buttons, covers, folds } = waitingStep(ctx, job, kind);
  const outcomes = Object.keys(WAITING_OUTCOMES).filter((key) => !covers.includes(key)).map((key) => waitingOutcome(job, key));
  const statusPart = h("div", { class: "row waiting-status" }, outcomes);
  const update = waitingToggle(ctx, job, "status", "Update status", statusPart);
  return h("li", { class: `waiting-row${kind ? ` needs ${WAITING_KINDS[kind].tone}` : ""}` },
    h("div", { class: "waiting-line" },
      h("div", { class: "waiting-who" },
        stageOpen(job, { class: "waiting-open" }, h("span", { class: "waiting-co" }, job.company), " ", h("span", { class: "waiting-ti" }, job.title)),
        h("span", { class: "waiting-sub" }, h("span", {}, `Applied ${shortDate(job.applied_at)}`), waitingPills(job, kind, state))),
      h("div", { class: "waiting-time", title: `Applied ${dayName(job.applied_at)}` },
        waitingStrip(job, scale), h("span", { class: "waiting-age" }, waitingAge(job.days_since_applied))),
      waitingNext(job),
      h("div", { class: "waiting-tools" }, update)),
    kind ? h("div", { class: "waiting-body" }, says, buttons.length ? h("div", { class: "row" }, buttons) : null) : null,
    folds, statusPart);
}
