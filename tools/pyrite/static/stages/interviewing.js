"use strict";
// The Interviewing stage's page: an agenda and a prep desk. Each job here is a conversation with an employer, and the
// page lists them by the date on their next step, soonest first, so what's coming up reads in order. The soonest one
// opens out into what to read before it: the prep brief, the gaps and claims notes.md says to prepare, the process so
// far and the employer. The others stay folded to their date, step and readiness until you open them, so the page
// never becomes a wall of text; the job's panel still has everything. A step whose date has passed comes first,
// asking what came of it, and jobs with no date come last, asking for one.

// Within this many days of a conversation, having no brief turns from grey to orange.
const INTERVIEWING_SOON = 3;
// The agenda's near group runs this many days ahead. Beyond it is Later.
const INTERVIEWING_NEAR = 7;

// The agenda's groups, in the order the page shows them. Each job falls in one by the date on its next step, or once
// today's round is over, by its hour, in the first.
const INTERVIEWING_GROUPS = [
  { key: "past", title: "Act now", hint: "Each of these has passed. Log what came of it: the next step and its date, or the outcome." },
  { key: "today", title: "Today", hint: "Read the brief and the gaps once more before it starts." },
  { key: "near", title: `Next ${INTERVIEWING_NEAR} days`, hint: "" },
  { key: "later", title: "Later", hint: "" },
  { key: "undated", title: "No date set", hint: "Give each one its next step and a date, so it takes its place above and comes up in To do." },
];

function interviewingWhen(job) {
  const days = daysUntil(job.next_action_date);
  if (days === null) return "undated";
  if (days < 0 || (days === 0 && job.step_over)) return "past";
  if (days === 0) return "today";
  return days <= INTERVIEWING_NEAR ? "near" : "later";
}

// The jobs by group. Dated ones run soonest first. Those with no date put the one that's waited longest first, since
// it's the likeliest to have slipped.
function interviewingGroups(jobs) {
  const groups = Object.fromEntries(INTERVIEWING_GROUPS.map((g) => [g.key, []]));
  jobs.forEach((job) => groups[interviewingWhen(job)].push(job));
  for (const [key, list] of Object.entries(groups)) {
    list.sort(key === "undated"
      ? (a, b) => (a.interview_at || "").localeCompare(b.interview_at || "")
      : (a, b) => a.next_action_date.localeCompare(b.next_action_date));
  }
  return groups;
}

// The conversation that opens out by itself: the soonest still to come, or the only job there is.
function interviewingFirst(jobs, groups) {
  const next = [...groups.today, ...groups.near, ...groups.later][0];
  return next || (jobs.length === 1 ? jobs[0] : null);
}

// With no job at this stage, those at an earlier one with a round to come, or "": To do and their panels have the round.
function interviewingBooked(ctx) {
  const booked = ctx.state.jobs.filter((job) => job.round_ahead && ["applied", "responded"].includes(job.status));
  if (!booked.length) return "";
  if (booked.length > 1) return `${booked.length} jobs at earlier stages have a round booked: ${booked.map((job) => job.company).join(", ")}. Log Interview on each and it comes here.`;
  return `${booked[0].company} has a round booked and is at ${statusName(booked[0].status)}. Log Interview on it and it comes here.`;
}

stagePage("interviewing", {
  lede(ctx) {
    const groups = interviewingGroups(ctx.jobs);
    const said = "Your conversations in date order, with what to read before each.";
    if (groups.past.length) {
      const n = groups.past.length;
      return `${said} ${n === 1 ? "One next step has" : `${n} next steps have`} passed: log what came of ${n === 1 ? "it" : "them"}.`;
    }
    const next = [...groups.today, ...groups.near, ...groups.later][0];
    if (next) {
      const days = daysUntil(next.next_action_date);
      return `${said} Next: ${next.company}, ${days === 0 ? "today" : `${dayName(next.next_action_date)}, ${dueText(next.next_action_date)}`}.`;
    }
    return ctx.jobs.length ? `${said} None has a date yet, so give each its next step.` : said;
  },
  empty: (ctx) => interviewingBooked(ctx) || "No interviews in progress. When an employer asks to talk, log Interview on the job and it comes here.",
  render(ctx) {
    const memo = ctx.memo;
    memo.open = memo.open || {};
    memo.reading = memo.reading || {};
    memo.posting = memo.posting || {};
    memo.briefs = memo.briefs || {};
    const groups = interviewingGroups(ctx.jobs);
    const first = interviewingFirst(ctx.jobs, groups);
    return h("div", { class: "interviewing-page" }, INTERVIEWING_GROUPS.filter((g) => groups[g.key].length).map((g) =>
      stageSection(g.title, g.hint, h("div", { class: "interviewing-list" },
        groups[g.key].map((job) => interviewingEntry(ctx, job, g.key, Boolean(first && first.id === job.id)))))));
  },
});

// ---- One conversation ----

function interviewingEntry(ctx, job, when, opensFirst) {
  const memo = ctx.memo;
  const open = job.id in memo.open ? memo.open[job.id] : opensFirst;
  const detail = stageDetail(job);
  const dossierId = `interviewing-dossier-${job.id}`;
  // Redrawing replaces the button, so focus goes to its replacement rather than back to the top of the page.
  const toggle = h("button", { class: "btn small interviewing-toggle", type: "button", "data-toggle": String(job.id),
    "aria-expanded": String(open), "aria-controls": open ? dossierId : null, onclick: () => {
      memo.open[job.id] = !open;
      ctx.redraw();
      const again = document.querySelector(`.interviewing-toggle[data-toggle="${job.id}"]`);
      if (again) again.focus();
    } }, open ? "Hide prep" : "Show prep");
  // A step whose date has passed, or one with no date, needs its next step or outcome now, so those stay in view
  // even folded. One still to come shows them only when opened.
  const after = open || when === "past" || when === "undated";
  return h("article", { class: `interviewing-entry ${when}${open ? " open" : ""}`, "aria-label": `${job.company}: ${job.title}` },
    h("div", { class: "interviewing-head" },
      interviewingTile(job.next_action_date, when),
      h("div", { class: "interviewing-what" },
        h("h4", {}, job.next_action || (job.next_action_date ? "Next step" : "No next step yet")),
        h("p", { class: "interviewing-who" }, stageOpen(job, { class: "linkish", title: "Open the job's panel" },
          job.company, h("span", { class: "interviewing-role" }, ` · ${job.title}`))),
        h("p", { class: "muted interviewing-meta" }, interviewingMeta(job, when))),
      h("div", { class: "interviewing-side" }, interviewingPills(job, detail, when), toggle)),
    replyStrip(job),
    open ? interviewingDossier(ctx, job, detail, dossierId) : null,
    after ? interviewingAfter(job, detail, when) : null);
}

// A leaf off a desk calendar: the weekday, the day and the month. The line beside it says the same in words, so
// it's hidden from screen readers. With no date, it's a blank leaf.
function interviewingTile(iso, when) {
  if (!iso) {
    return h("div", { class: "interviewing-tile undated", "aria-hidden": "true" },
      h("span", { class: "interviewing-tile-wk" }, " "), h("span", { class: "interviewing-tile-day" }, "–"),
      h("span", { class: "interviewing-tile-mon" }, " "));
  }
  const day = toDate(iso);
  return h("div", { class: `interviewing-tile ${when}`, "aria-hidden": "true" },
    h("span", { class: "interviewing-tile-wk" }, day.toLocaleDateString(undefined, { weekday: "short" })),
    h("span", { class: "interviewing-tile-day" }, String(day.getDate())),
    h("span", { class: "interviewing-tile-mon" }, day.toLocaleDateString(undefined, { month: "short" })));
}

// When it is, and how long the whole process has run.
function interviewingMeta(job, when) {
  const parts = [];
  if (job.next_action_date) {
    parts.push(dayName(job.next_action_date), h("strong", { class: when === "past" ? "interviewing-late" : "" }, dueText(job.next_action_date)));
  } else if (job.interview_at) {
    parts.push(`Interviewing since ${shortDate(jobDay(job, job.interview_at))}`);
  }
  if (job.days_since_applied !== null && job.days_since_applied !== undefined) {
    parts.push(`${plural(job.days_since_applied, "day")} since you applied`);
  }
  return parts.flatMap((part, i) => (i ? [" · ", part] : [part]));
}

// What needs you, then whether you're ready: the brief and how many gaps notes.md lists.
function interviewingPills(job, detail, when) {
  const pills = [];
  if (when === "past") pills.push(pill("bad", "Act now", "It has passed. Log what came of it: the next step, or the outcome."));
  if (when === "today") pills.push(pill("bad", "Act now", "It's today. To do lists it under Act now, or under How it went once a round on it is over."));
  if (job.possible_reply) pills.push(pill("warn", "Possible reply", replyDetailShown(job.possible_reply.detail)));
  if (job.scam_alert) pills.push(pill("bad", "Possible scam", scamSaid(job)));
  pills.push(interviewingBriefPill(job, detail));
  const gaps = detail ? interviewingGapLabels(detail.notes_md) : [];
  if (gaps.length) pills.push(pill("info", plural(gaps.length, "gap"), `To prepare for, from notes.md:\n- ${gaps.join("\n- ")}`));
  return pills.filter(Boolean);
}

function interviewingBriefPill(job, detail) {
  const run = job.prep;
  if (run && run.state === "running") return pill("info", "Writing brief", `Claude started the interview prep brief ${ago(run.at)}`);
  if (detail ? detail.prep_file : run && run.state === "done") return pill("good", "Brief ready", "The interview prep brief passed the assay");
  // Until the job's record comes, whether there's a brief isn't known, so say nothing rather than "No brief".
  if (!detail) return null;
  if (run && run.state === "failed") return pill("warn", "Brief failed", run.detail || "The last interview prep didn't pass");
  // Orange only when there's something to do about it: with no resume in the job's folder, there's nothing to write a brief from.
  const days = daysUntil(job.next_action_date);
  const soon = !detail.prep_blocked && days !== null && days >= 0 && days <= INTERVIEWING_SOON;
  return pill(soon ? "warn" : "muted", "No brief yet", soon ? "It's coming up soon and there's no interview prep brief for it" : "No interview prep brief for it yet");
}

// ---- The prep desk ----

function interviewingDossier(ctx, job, detail, id) {
  return h("div", { class: "interviewing-dossier", id },
    interviewingToHand(ctx, job, detail),
    h("div", { class: "interviewing-cols" },
      h("div", { class: "interviewing-col" }, interviewingBrief(ctx, job, detail), interviewingNotes(job, detail)),
      h("div", { class: "interviewing-col" }, interviewingStory(job, detail), interviewingEmployer(job, detail), interviewingOwnNotes(job))));
}

const interviewingBlock = (title, ...children) => h("div", { class: "interviewing-block" }, h("h5", {}, title), ...children);

// The posting and what you sent them, which is what they'll have read before they talk to you. A posting often comes
// down once interviews start, so its text as Pyrite saved it is a click away too.
function interviewingToHand(ctx, job, detail) {
  const href = safeHref(job.url);
  const sent = job.sent_files || [];
  const pick = (pattern) => [".pdf", ".docx", ".md"]
    .map((kind) => sent.find((file) => pattern.test(file.split("/").pop()) && file.toLowerCase().endsWith(kind))).find(Boolean);
  const resume = pick(/resume/i);
  const letter = pick(/cover[-_ ]?letter/i);
  const showing = Boolean(ctx.memo.posting[job.id]);
  const text = detail && detail.description;
  const postingId = `interviewing-posting-${job.id}`;
  const toggle = text ? h("button", { class: "btn interviewing-posting-toggle", type: "button", "data-posting": String(job.id),
    "aria-expanded": String(showing), "aria-controls": showing ? postingId : null, onclick: () => {
      ctx.memo.posting[job.id] = !showing;
      ctx.redraw();
      const again = document.querySelector(`.interviewing-posting-toggle[data-posting="${job.id}"]`);
      if (again) again.focus();
    } }, showing ? "Hide the posting's text" : "The posting's text") : null;
  return h("div", { class: "stack" },
    h("div", { class: "row interviewing-hand" },
      href ? h("a", { class: "btn", href, target: "_blank", rel: "noopener noreferrer" }, "Open posting") : null,
      toggle,
      resume ? fileLink(resume, "Resume you sent") : null,
      letter ? fileLink(letter, "Letter you sent") : null,
      // Not a second stageOpen: J and K stop once on each job, at its name.
      h("button", { class: "btn", type: "button", onclick: () => openJob(job.id, stageOrder()) }, "Open the job")),
    showing && text ? h("div", { class: "prose interviewing-posting", id: postingId, tabindex: "0", role: "region",
      "aria-label": `The posting's text for ${job.company}` }, text) : null,
    job.posting_closed_at ? h("p", { class: "muted" }, `The posting came down around ${shortDate(job.posting_closed_at)}. Its text above is the copy Pyrite saved.`) : null);
}

// The interview prep brief: read it here, write it, or see that it's being written.
function interviewingBrief(ctx, job, detail) {
  const run = job.prep;
  if (run && run.state === "running") {
    // Focus waits here while it's written, where Write the brief was, and then moves to Read the brief (r4 QA 1).
    return interviewingBlock("Prep brief", h("p", { class: "interviewing-writing", "data-writing": String(job.id), tabindex: "-1" },
      `Claude is writing it, started ${ago(run.at)}. It takes a few minutes, and it shows here once it passes the assay.`));
  }
  if (!detail) return interviewingBlock("Prep brief", h("p", { class: "muted" }, "Loading…"));
  const failed = run && run.state === "failed"
    ? h("div", { class: "callout bad" }, h("strong", {}, `The last try failed, ${ago(run.at)}`),
      (run.detail || "").split("\n").filter(Boolean).map((line) => h("p", {}, line))) : null;
  const file = detail.prep_file;
  if (!file) {
    return interviewingBlock("Prep brief", failed,
      h("p", {}, "What they're likely to ask and the true evidence to answer with, each gap with an honest answer, and questions to ask them. Claude writes it from the posting, the resume you sent, your notes and your fact bank."),
      interviewingPrepButton(job, detail, false));
  }
  const reading = Boolean(ctx.memo.reading[job.id]);
  const briefId = `interviewing-brief-${job.id}`;
  const read = h("button", { class: "btn primary interviewing-read", type: "button", "data-read": String(job.id),
    "aria-expanded": String(reading), "aria-controls": reading ? briefId : null, onclick: () => {
      ctx.memo.reading[job.id] = !reading;
      ctx.redraw();
      const again = document.querySelector(`.interviewing-read[data-read="${job.id}"]`);
      if (again) again.focus();
    } }, reading ? "Hide the brief" : "Read the brief");
  const written = run && run.state === "done" ? `Written ${ago(run.at)}. ` : "";
  return interviewingBlock("Prep brief", failed,
    h("p", { class: "muted" }, `${written}Read it against what you remember: the assay catches invented numbers and terms, not a true fact framed misleadingly.`),
    h("div", { class: "row" }, read, fileLink(file, "Open the file"), interviewingPrepButton(job, detail, true)),
    reading ? interviewingBriefText(ctx, job, file, briefId) : null);
}

// Write the brief, or write it again. The demo runs no Claude, and with no resume in the job's folder there's nothing to
// work from, so the button says which up front rather than being pressed and refused.
function interviewingPrepButton(job, detail, again) {
  const why = inDemo() ? DEMO_NO_RUNS : detail.prep_blocked || null;
  const kept = again ? "The new brief replaces this one only if it passes the assay." : "The brief is kept only if it passes the assay.";
  const button = stageAct(job, again ? "Write it again" : "Write the brief", { action: "interview_prep" }, {
    cls: again ? "btn" : "btn primary",
    ask: `Have Claude write an interview prep brief for ${job.company} from the posting, your resume and your fact bank?${spendLead("prep")}\n\n${kept}${spendSaid("prep")}${sendsSaid("prep")}`,
    done: `Claude is writing the brief for ${job.company}. It shows here when it's done.`,
    focus: `.interviewing-writing[data-writing="${job.id}"]`,
    title: why, off: Boolean(why),
  });
  if (again) return button;
  return h("div", { class: "row" }, button, h("span", { class: "muted interviewing-why" }, why || "Uses your Claude plan for a few minutes."));
}

// The brief itself, drawn from its Markdown. It's fetched the first time it's opened and kept while the page is, and
// fetched again once a newer brief is written.
function interviewingBriefText(ctx, job, file, id) {
  const key = `${file}@${job.prep ? job.prep.at : ""}`;
  const box = h("div", { class: "prose markdown interviewing-brief-text", id, "data-brief": String(job.id), tabindex: "0", role: "region",
    "aria-label": `Interview prep brief for ${job.company}` });
  const show = (entry, into) => fill(into, entry.text !== undefined ? markdown(interviewingDemote(entry.text)) : h("p", { class: "error" }, entry.error));
  const kept = ctx.memo.briefs[key];
  if (kept && (kept.text !== undefined || kept.error)) return show(kept, box);
  box.append(h("p", { class: "muted" }, "Loading the brief…"));
  if (!kept) {
    const entry = {};
    ctx.memo.briefs[key] = entry;
    fetch(fileHref(file))
      .then((res) => {
        if (!res.ok) throw new Error(`The brief couldn't be read (${res.status}). Open the file instead.`);
        return res.text();
      })
      .then((text) => { entry.text = text; })
      .catch((err) => { entry.error = err.message; })
      .finally(() => {
        // Only the box: drawing the whole page again would take the caret out of a next step being typed.
        const now = document.querySelector(`.interviewing-brief-text[data-brief="${job.id}"]`);
        if (now) show(entry, now);
      });
  }
  return box;
}

// The brief's headings sit under this page's own, so each drops two levels: the brief's title isn't a heading of the page.
const interviewingDemote = (text) => String(text).replace(/^(#{1,6})(?=\s)/gm, "##$1");

// ---- From notes.md ----

// The part of notes.md under the first heading whose words match, up to the next heading at its level or above.
function interviewingNotesPart(md, pattern) {
  const lines = String(md || "").replace(/\r\n?/g, "\n").split("\n");
  const start = lines.findIndex((line) => /^#{1,6}\s/.test(line) && pattern.test(line));
  if (start < 0) return "";
  const level = lines[start].match(/^#+/)[0].length;
  const part = [];
  for (const line of lines.slice(start + 1)) {
    const heading = line.match(/^(#{1,6})\s/);
    if (heading && heading[1].length <= level) break;
    part.push(line);
  }
  return part.join("\n").trim();
}

const INTERVIEWING_GAPS = /\bgaps?\b/i;
const INTERVIEWING_CAREFUL = /\bcareful(ly)?\b|\bcautions?\b/i;

// Each gap's short bold label, as tailoring writes it at the start of the item, or the item's opening words.
function interviewingGapLabels(md) {
  return interviewingNotesPart(md, INTERVIEWING_GAPS).split("\n")
    .map((line) => line.match(/^([-*+]|\d+[.)])\s+(.*)$/))
    .filter(Boolean)
    .map(([, , item]) => {
      const bold = item.match(/^\*\*(.+?)\*\*/);
      return (bold ? bold[1] : clip(item.replace(/[*_`]/g, ""), 60)).replace(/[.:]$/, "");
    });
}

// The gaps to prepare for and the claims to word carefully: the two lists of notes.md that matter in the room.
function interviewingNotes(job, detail) {
  if (!detail) return null;
  if (!detail.notes_md) {
    return h("p", { class: "muted" }, job.app_folder
      ? "This job's notes.md is empty, so there are no gaps or cautions to show."
      : "This job has no notes.md, so there are no gaps or cautions to show. Tailoring writes one with each draft.");
  }
  const gaps = interviewingNotesPart(detail.notes_md, INTERVIEWING_GAPS);
  const careful = interviewingNotesPart(detail.notes_md, INTERVIEWING_CAREFUL);
  if (!gaps && !careful) return h("p", { class: "muted" }, "notes.md lists no gaps or claims to word carefully. All of it is in the job's panel.");
  return [
    gaps ? interviewingBlock("Gaps to prepare for", h("div", { class: "markdown interviewing-notes" }, markdown(gaps))) : null,
    careful ? interviewingBlock("Claims to word carefully", h("div", { class: "markdown interviewing-notes" }, markdown(careful))) : null,
  ];
}

// ---- How it's gone ----

// The process so far, oldest first: applying, hearing back, each earlier step you set and each note you sent, then
// today and the step to come, with the days between them.
function interviewingStory(job, detail) {
  const today = localToday();
  const items = [];
  const together = job.response_at && job.interview_at && shortDate(jobDay(job, job.response_at)) === shortDate(jobDay(job, job.interview_at));
  if (job.applied_at) items.push({ at: appliedDay(job), text: "Applied" });
  if (job.response_at && !together) items.push({ at: jobDay(job, job.response_at), text: "Heard back" });
  if (job.interview_at) items.push({ at: jobDay(job, job.interview_at), text: "Asked to interview" });
  // Each step you set before this one, on the day it was for. A step set again keeps only its latest date.
  const seen = new Set([job.next_action || ""]);
  for (const event of detail ? detail.events : []) {
    if (event.kind === "reached_out") items.push({ at: event.ts, text: "Reached out", note: event.detail });
    if (event.kind !== "next_action") continue;
    const [, text, on] = (event.detail || "").match(/^(.*?)(?:\s+(\d{4}-\d{2}-\d{2}))?$/) || [];
    if (!text || !on || text === "Follow up" || seen.has(text) || on > today) continue;
    seen.add(text);
    items.push({ at: on, text });
  }
  const days = daysUntil(job.next_action_date);
  if (days !== 0) items.push({ at: today, text: "Today", now: true });
  if (job.next_action_date) {
    const text = job.next_action || "Next step";
    items.push({ at: job.next_action_date, text: interviewingWhen(job) === "past" ? text : `Next: ${text}`, next: true });
  }
  // By day, and on one day, what happened before today's marker and the step to come after it.
  const rank = (item) => (item.next ? 2 : item.now ? 1 : 0);
  items.sort((a, b) => daysUntil(a.at) - daysUntil(b.at) || rank(a) - rank(b) || toDate(a.at) - toDate(b.at));
  // A long process keeps its start and its latest steps.
  const shown = items.length > 8 ? [items[0], ...items.slice(-7)] : items;
  return interviewingBlock("So far",
    h("ol", { class: "interviewing-story" }, shown.map((item, i) => {
      const before = i ? daysUntil(item.at) - daysUntil(shown[i - 1].at) : 0;
      return h("li", { class: item.next ? "next" : item.now ? "now" : "" },
        h("time", { datetime: item.at.slice(0, 10) }, shortDate(item.at)),
        h("span", {}, h("span", { class: "interviewing-step" }, item.text),
          before > 0 ? h("span", { class: "interviewing-days" }, ` ${plural(before, "day")} later`) : null,
          item.note ? h("span", { class: "interviewing-step-note" }, item.note) : null));
    })),
    items.length > shown.length ? h("p", { class: "muted" }, `${plural(items.length - shown.length, "earlier step")} in the job's timeline.`) : null);
}

// What the web says about how the employer works, cut to its summary. The job's panel has every heading and source.
function interviewingEmployer(job, detail) {
  if (!detail) return null;
  const c = detail.culture;
  const links = (detail.culture_links || []).filter((link) => safeHref(link.url));
  if (!c && !links.length) return null;
  const report = c && c.report;
  const parts = [];
  if (c && c.state === "running") {
    parts.push(h("p", {}, `Claude is researching ${job.company}, started ${ago(c.started_at)}. It takes a few minutes.`));
  } else if (c && c.state === "failed") {
    parts.push(h("p", { class: "error" }, `The last research didn't finish: ${c.detail}`));
  }
  if (report && report.sections.length) {
    const sources = new Map(report.sources.map((s) => [s.n, s]));
    const cite = (n) => {
      const source = sources.get(n);
      const href = source && safeHref(source.url);
      return href ? h("a", { class: "cite", href, target: "_blank", rel: "noopener noreferrer", title: source.title }, `[${n}]`) : null;
    };
    const summary = report.sections.find((s) => /in short/i.test(s.heading)) || report.sections[0];
    parts.push(h("ul", { class: "interviewing-points" }, summary.points.slice(0, 4).map((point) => h("li", {}, point.text, " ", point.sources.map(cite)))),
      h("p", { class: "muted" }, `Researched ${ago(report.generated_at)}${c.stale ? ", so it may be out of date" : ""}. Every heading and source is under Employer in the job's panel.`));
  } else if (c && c.state !== "running") {
    parts.push(h("p", {}, "Not researched yet. Claude can search the web for how it works: its process, performance reviews, layoffs and labor record, each point with its source."),
      interviewingResearchButton(job));
  }
  if (links.length) {
    parts.push(h("p", { class: "muted" }, "Read reviews yourself: ",
      links.flatMap((link, i) => [i ? " · " : "", h("a", { href: safeHref(link.url), target: "_blank", rel: "noopener noreferrer" }, link.name)])));
  }
  return interviewingBlock("The employer", parts);
}

function interviewingResearchButton(job) {
  const button = h("button", { class: "btn", type: "button", disabled: inDemo(), onclick: async () => {
    button.disabled = true;
    try {
      await api(`/api/job/${job.id}/culture`, {});
    } catch (err) {
      button.disabled = false;
      toast(`${job.company}: ${err.message}`);
      return;
    }
    toast(`Claude is researching ${job.company}. It takes a few minutes.`);
    await refresh();
  } }, "Research with Claude");
  return h("div", { class: "row" }, button, h("span", { class: "muted interviewing-why" }, inDemo() ? DEMO_NO_RUNS : "Uses your Claude plan for a few minutes."));
}

// Your own notes on the job, such as who you're meeting. Edited in the job's panel.
function interviewingOwnNotes(job) {
  if (!job.notes) return null;
  const long = job.notes.length > 600;
  return interviewingBlock("Your notes", h("p", { class: "interviewing-own" }, clip(job.notes, 600)),
    h("p", { class: "muted" }, long ? "The rest, and editing them, is in the job's panel." : "Edit them in the job's panel."));
}

// ---- After it ----

// The next step, set in place, and the outcome. A past date asks for one or the other.
function interviewingAfter(job, detail, when) {
  return h("div", { class: "interviewing-after" },
    h("div", { class: "interviewing-block" }, h("h5", {}, when === "past" ? "What's next" : "Next step"),
      detail ? mailRead(job.id, detail.mail_read) : null, stageNextStep(job, { placeholder: "e.g. Second interview with the team lead" })),
    h("div", { class: "interviewing-block" }, h("h5", {}, "Outcome"), h("div", { class: "row" }, interviewingOutcomes(job))));
}

// Each moves the job out of Interviewing, so each asks first, and offers Undo after.
function interviewingOutcomes(job) {
  return [
    stageAct(job, "Offer", { action: "heard_back", kind: "offer", note: "" },
      { ask: `Log an offer from ${job.company}?\n\nThe job moves to Offer.`, done: `Logged the offer from ${stageNamed(job)}. It's under Offer now.` }),
    stageAct(job, "Rejected", { action: "heard_back", kind: "rejected", note: "" },
      { ask: `Log that ${job.company} turned you down?\n\nThe job moves to Closed.`, done: `Logged the rejection from ${stageNamed(job)}. It's under Closed now.` }),
    stageAct(job, ENCOURAGED_LABEL, { action: "heard_back", kind: "rejected", encouraged: true, note: "" },
      { title: ENCOURAGED_MEANS, askNote: encouragedAsk(job),
        done: `Logged the rejection. ${stageNamed(job)} is under Interested in you on Companies.` }),
    stageAct(job, "Withdraw", { action: "status", status: "withdrawn", note: "" },
      { ask: `Withdraw from ${job.company}?\n\nThe job moves to Closed.`, done: `Withdrew from ${stageNamed(job)}. It's under Closed now.` }),
  ];
}
