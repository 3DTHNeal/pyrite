"use strict";
// Being tailored: Claude's work queue. A job waits here until the daily run, or Tailor these now, writes its resume and
// letter and the assay passes them. So the page answers what this stage asks of you: what Claude writes next and in
// what order, which drafts failed the fact check and why, and whether any posting closes before its turn comes.
//
// The order is the run's own: the server sends each job's place in the line pipeline.tailor_line() makes, your picks,
// then postings you added, then any closing within decide_days, then strong fits before good, then by priority, with
// stretch fits and low scores after the rest, or why it has none, such as a dealbreaker of yours. There's one list: a
// job is in line as soon as it's here, and what your own rules hold back ends the same list. A run writes the first
// tailor_per_day of that line, so the page lays it out a run at a time. A run stopping at its time limit is the one thing
// it can't foresee, and it says so.

// The daily run's schedule comes from the Settings tab's own endpoint and is kept a while, since it changes only when
// you change it, and asking Task Scheduler takes a few seconds.
const TAILORING_SCHEDULE_FOR = 30 * 60e3;
const tailoringKept = { schedule: { at: 0, value: null } };
// How many of a failed draft's errors show before Show more, so one long list doesn't bury the next draft.
const TAILORING_ERRORS_SHOWN = 4;
const TAILORING_PRIORITY_WHY = "Score plus points for a recent posting and for a preferred city or industry, minus a penalty for each repost. Within a fit, the run takes the higher first.";

// Reads one endpoint at most once per `keepFor` and draws the page again when it answers. Until then, and if it
// fails, this gives what it had, which is null at first: the page then leaves out what it would have said.
function tailoringFetch(kind, path, keepFor, read) {
  const kept = tailoringKept[kind];
  if (Date.now() - kept.at > keepFor) {
    kept.at = Date.now();
    api(path).then((data) => {
      kept.value = read(data);
      if (stageAt === "tailoring") renderStage();
    }).catch(() => { /* The page says less without it. */ });
  }
  return kept.value;
}

// How many drafts a run writes, how many failed tries it gives one, how near a deadline counts as closing soon, the
// score under which a draft goes last, and whether a letter is written too, as the state has them. Null
// for a copy of the page kept from an older Pyrite, which the server's answer replaces in a few seconds.
function tailoringSettings() {
  const run = state && state.run;
  return run ? { perDay: run.tailor_per_day, fixLimit: run.fix_attempts, decideDays: run.decide_days, minScore: run.tailor_min_score,
    letters: run.cover_letters } : null;
}

// When the daily run next starts, as { at, offset } with offset 0 for today and 1 for tomorrow, or { problem } when no
// daily run will start by itself. Null when that can't be known: in the demo, on a system Pyrite can't read the
// schedule of, or until Task Scheduler answers. A task you made by hand that runs the same command counts.
function tailoringNextRun() {
  if (inDemo()) return null;
  const view = tailoringFetch("schedule", "/api/settings/schedule", TAILORING_SCHEDULE_FOR, (data) => data);
  const run = view && view.available ? (view.runs || []).find((r) => r.id === "run") : null;
  if (!run) return null;
  if (run.set && run.disabled) return { problem: "off" };
  const byHand = run.elsewhere || [];
  if (!run.set && !byHand.length) return { problem: "none" };
  const time = run.set ? run.time : (byHand.find((task) => task.time) || {}).time;
  const found = /^(\d{1,2}):(\d{2})$/.exec(time || "");
  if (!found) return null;
  const at = new Date();
  at.setHours(Number(found[1]), Number(found[2]), 0, 0);
  const offset = at > new Date() ? 0 : 1;
  at.setDate(at.getDate() + offset);
  return { at, offset };
}

const tailoringOrdinal = (n) => {
  const tens = n % 100;
  const suffix = tens >= 11 && tens <= 13 ? "th" : { 1: "st", 2: "nd", 3: "rd" }[n % 10] || "th";
  return `${n}${suffix}`;
};
const tailoringRunName = (k) => (k === 1 ? "Next run" : k === 2 ? "The run after" : `${tailoringOrdinal(k)} run`);
const tailoringRunPhrase = (k) => (k === 1 ? "the next run" : k === 2 ? "the run after next" : `the ${tailoringOrdinal(k)} run from now`);

// The day and time of the k-th run from now, once the schedule is known: today at 7:00 AM, or Tue, Dec 9.
function tailoringRunWhen(k, next) {
  if (!next || !next.at) return "";
  if (k === 1) return `${next.offset === 0 ? "today" : "tomorrow"} at ${next.at.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })}`;
  const day = new Date(next.at);
  day.setDate(day.getDate() + k - 1);
  return day.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
}

// The jobs the run leaves out, your picks first and then by priority, as the line would have them.
const tailoringBefore = (a, b) => (b.priority || 0) - (a.priority || 0) || b.rank - a.rank;

// Why the run leaves a job out, as the server says: its deadline has passed, its posting has a scam's tells, one of your dealbreakers holds it back, you
// edited its draft by hand, or its documents couldn't be built, or its posting holds no job. A sent job is never rewritten, whatever its status says.
function tailoringLeftWhy(job) {
  if (job.applied_at) return "You've sent this one, so no run rewrites it.";
  if (job.queue_skip === "expired") {
    const passed = bothDaysGone(job) ? bothDays(job).replace(/\.$/, "") : `Its deadline, ${dayName(job.deadline)}, has passed`;
    return `${passed}${job.kept_past ? `. ${job.kept_past.replace(/\.$/, "")}` : ", so the next board check passes on it"}. Tailor it anyway if the posting is still open.`;
  }
  if (job.queue_skip === "scam") return "Its posting has a scam's signs, so no run tailors it by itself. Check it on the company's own site, then tailor it anyway or pass.";
  if (job.queue_skip === "dealbreaker") {
    const said = (job.dealbreakers || []).map((hit) => hit.label).join("; ");
    return `Your dealbreakers hold it back${said ? `: ${said}` : ""}. Pass on it, or tailor it anyway.`;
  }
  if (job.queue_skip === "edited") return "You edited this one, so the daily run leaves it to you.";
  if (job.queue_skip === "text") return "Its posting has no text to tailor to. Paste it in with Edit, under More.";
  if (job.queue_skip === "posting") return "No run tries it again until the posting's text changes or you ask.";
  if (job.queue_skip === "check") return "The fact check was updated, so the daily run leaves it until it's been checked again.";
  if (job.queue_skip === "build") {
    return "Its documents couldn't be built, and Claude rewriting the draft can't fix that, so the daily run leaves it to you, even if you picked it. "
      + "Fix what the message says, then Check again. To have Claude rewrite it anyway, use Tailor this one first.";
  }
  return "";
}

// Why better fits go ahead of a job in line, as the server says. Said of the first in line too, since a posting judged in
// the next run can still go ahead of it.
function tailoringLastWhy(job, settings) {
  if (!job.queue_last) return "";
  if (job.queue_last === "stretch") return `A stretch, so better fits go ahead of it${job.fit_reason ? `: ${clip(job.fit_reason, 240)}` : "."}`;
  const mark = settings && settings.minScore ? `, under your mark of ${settings.minScore}` : "";
  return `Scores ${job.score}${mark}, so better fits go ahead of it.`;
}

// Whether a job has Tailor this one first, or Tailor it anyway: not the first in line, nor a pick of yours that has no
// place in it, which has been asked for, nor one with no text to write from. One a later pick went ahead of does.
const tailoringCanGoFirst = (job) => job.queue_skip !== "text" && !firstInLine(job) && (!job.priority || Boolean(job.queue_place));

// The line as the daily run would work through it if nothing new came: which run writes each job, and what it leaves.
// runs: [{ jobs }], one for each run from the next, or a single { jobs, whole } without the day's limit. left: jobs the
// run won't write by itself, with why. stuck: drafts it has stopped retrying. place: each job in line by id, as
// { position, run }. alike: the jobs whose row would read the same as another's.
function tailoringLine(jobs, settings) {
  const stuck = new Set(jobs.filter((j) => j.queue_skip === "stuck").map((j) => j.id));
  // The run's own order, by each job's place in it, as the server sends it. Every place is one a run writes.
  const taken = jobs.filter((j) => j.queue_place).sort((a, b) => a.queue_place - b.queue_place);
  const perDay = settings ? settings.perDay : null;
  const runs = [];
  if (perDay) {
    for (let start = 0; start < taken.length; start += perDay) runs.push({ jobs: taken.slice(start, start + perDay) });
  } else if (taken.length) {
    // Without the day's limit, or with none written a day, the line is one list in the run's order.
    runs.push({ jobs: taken, whole: true });
  }
  const place = new Map();
  runs.forEach((run, index) => run.jobs.forEach((job) => place.set(job.id, { position: job.queue_place, run: run.whole ? null : index + 1 })));
  const left = jobs.filter((j) => !stuck.has(j.id) && !place.has(j.id)).sort(tailoringBefore)
    .map((job) => ({ job, why: tailoringLeftWhy(job) }));
  const reads = (job) => JSON.stringify([job.company, job.title, tailoringWhere(job)]);
  const times = new Map();
  jobs.forEach((job) => times.set(reads(job), (times.get(reads(job)) || 0) + 1));
  return { runs, left, stuck, place, perDay, alike: new Set(jobs.filter((job) => times.get(reads(job)) > 1).map((job) => job.id)) };
}

// The place a row gives.
const tailoringWhere = (job) => (job.location_kind === "remote" ? remoteWhere(job) : job.location ? shortPlace(job.location, job.near_place) : "");

// A date the posting took applications at least until, now past: it's still up, but may close any day. Not a closing date
// with no year that has gone by, which leaves nothing to be in time for.
const tailoringFloorPassed = (job) => job.days_to_deadline < 0 && job.deadline_firm === false && !job.deadline_gone;

// Whether the posting closes before the run that would write it. Without the schedule, the next run is taken to be
// tomorrow, so a deadline is never missed by guessing late. One past its floor date counts as closing today. A job no
// run will write by itself is at risk once it's closing soon, within decide_days, as the to-do list's Closing soon has it.
function tailoringAtRisk(job, at, next, never) {
  const days = job.days_to_deadline;
  if (days === null || days === undefined || (days < 0 && !tailoringFloorPassed(job))) return false;
  if (!at || never) return Boolean(job.decide_soon);
  if (!at.run) return false;
  return (next && next.at ? next.offset + at.run - 1 : at.run) > Math.max(days, 0);
}

// When a posting closes, in words for a list: Mon, Dec 8 (in 3 days), open until at least Mon, Dec 8 (in 3 days) for a
// floor to come, or may close any day.
const tailoringCloses = (job) => (tailoringFloorPassed(job) ? "may close any day"
  : `${job.deadline_firm === false ? "open until at least " : ""}${dayName(job.deadline)} (${dueText(job.deadline)})`);

function tailoringRiskWhy(job, at, next) {
  const closes = tailoringFloorPassed(job) && job.deadline_later ? capitalized(firstDayGone(job)) : tailoringFloorPassed(job)
    ? `The posting took applications at least until ${dayName(job.deadline)}, so it may close any day`
    : job.deadline_firm === false
      ? `The posting takes applications at least until ${dayName(job.deadline)}, ${dueText(job.deadline)}, and may close after that`
      : `The posting closes ${dayName(job.deadline)}, ${dueText(job.deadline)}`;
  const way = job.queue_place && !tailoringCanGoFirst(job) ? "Tailor these now writes it now." : `${tailorFirstLabel(job)} puts it at the front of the line.`;
  if (!at || !at.run) return `${closes}, and the daily run won't write it by itself. ${way}`;
  const when = tailoringRunWhen(at.run, next);
  return `${closes}, and its turn may not come until ${tailoringRunPhrase(at.run)}${when ? `, ${when}` : ""}. ${way}`;
}

// The pill on a job whose posting may close before it's written, `when` being "its turn" or "it's written". A floor to
// come, such as a priority date, isn't a closing date, so its pill says the date passes first, and isn't red (#474).
const tailoringFloorToCome = (job) => job.deadline_firm === false && !tailoringFloorPassed(job);
function tailoringRiskPill(job, at, next, when) {
  if (tailoringFloorToCome(job)) return pill("warn", `Date passes before ${when}`, tailoringRiskWhy(job, at, next));
  return pill(tailoringFloorPassed(job) ? "warn" : "bad", `${tailoringFloorPassed(job) ? "May close" : "Closes"} before ${when}`,
    tailoringRiskWhy(job, at, next));
}

// A button for one job whose words name the job too, for a screen reader going through many rows of the same buttons.
function tailoringNamed(button, job) {
  button.setAttribute("aria-label", `${button.textContent}: ${job.company}, ${job.title}`);
  return button;
}

const tailoringFirst = (job) => tailoringNamed(stageTriage(job, "tailor_next", tailorFirstLabel(job), "btn small"), job);
const tailoringPass = (job) => tailoringNamed(stageTriage(job, "pass", "Pass", "btn small"), job);
const tailoringRefreshing = (job) => Boolean(job.refresh && job.refresh.state === "running");
const tailoringRewriting = (job) => pill("info", rewriteOf(job).running.replace("…", ""));

// What explains a job's place in line, and what would argue for passing on it before Claude spends a run on it.
function tailoringPills(job, risk) {
  const pills = [risk, deadlinePill(job)];
  if (job.priority) pills.push(pill("info", "Your pick", "You asked for this one first, so it goes ahead of every job you didn't pick"));
  else pills.push(addedPill(job));
  if (job.fit) pills.push(fitPill(job, clip(job.fit_reason, 300)));
  pills.push(dealbreakerPill(job));
  if (job.status === "needs_fix") pills.push(pill("bad", "Blocked", "The fact check blocked its draft. Failed the fact check says why."));
  if (job.rework) pills.push(pill("warn", "Rework", job.rework));
  if (tailoringRefreshing(job)) pills.push(tailoringRewriting(job));
  if (job.posting_closed_at) pills.push(pill("bad", "Posting down", `The posting came down around ${shortDate(job.posting_closed_at)}. A run still writes it unless you pass.`));
  if ((job.scam_signs || []).length) pills.push(pill("bad", "Possible scam", `The posting itself: ${job.scam_signs.join("; ").toLowerCase()}. Real employers don't.`));
  if (job.ghost_risk) pills.push(pill("bad", "Possible ghost", `${capitalized(job.ghost_reason)}. A prompt to look closer, not proof.`));
  return [...pills, ...historyPills(job)].filter(Boolean);
}

// Its row and its card are marked with the job, so focus stays with it when the line moves (#741).
//
// One job in the list: its place in line if it has one, what it is, why it's there, and Tailor this one first and Pass.
// The first in line has nothing to go ahead of, so it has Pass alone. A blocked draft's buttons are on its card under
// Failed the fact check, once (#661).
// One whose words are another's too says when it was posted, which tells two openings apart (#884).
function tailoringRow(job, { at = null, risk = null, why = null, alike = false } = {}) {
  const posted = alike && (job.first_posted_at || job.posted_at);
  const where = [tailoringWhere(job), posted ? `posted ${shortDate(posted)}` : ""].filter(Boolean).join(" · ");
  return h("li", { class: `tailoring-item${at ? "" : " loose"}`, "data-job": String(job.id) },
    at ? h("span", { class: "tailoring-place", title: `${tailoringOrdinal(at.position)} in line` }, String(at.position)) : null,
    stageOpen(job, { class: "tailoring-open" }, h("span", { class: "tailoring-co" }, job.company), h("span", { class: "tailoring-ti" }, job.title)),
    h("div", { class: "tailoring-meta" }, tailoringPills(job, risk), where ? h("span", {}, where) : null,
      h("span", { class: "score", title: TAILORING_PRIORITY_WHY }, `Priority ${job.rank}`)),
    why ? h("div", { class: "tailoring-why" }, why) : null,
    job.status === "needs_fix" ? null : h("div", { class: "row tailoring-acts" }, tailoringCanGoFirst(job) ? tailoringFirst(job) : null, tailoringPass(job)));
}

// ---- The line ----

// Where the run's limit and its schedule are set, and where your dealbreakers are.
const tailoringToSettings = () => h("button", { class: "linkish tailoring-link", type: "button", onclick: () => showTab("settings/run") }, "Settings › Daily run");
const tailoringToDealbreakers = () => toDealbreakers("linkish tailoring-link");

// What your dealbreakers keep from this page: prospects the run won't judge, so they never come here. Picks don't count,
// since a pick overrides them. None, when no dealbreaker is set, says where to set some.
function tailoringHeldNote() {
  const held = state.jobs.filter((job) => job.status === "new" && (job.dealbreakers || []).length && !job.priority).length;
  if (held) {
    return h("p", { class: "muted tailoring-foot" }, `Your dealbreakers keep ${plural(held, "prospect")} from being judged, so ${held === 1 ? "it doesn't" : "they don't"} come here. `,
      tailoringToDealbreakers(), " says which and why.");
  }
  if ((state.dealbreakers_on || []).length) return null;
  return h("p", { class: "muted tailoring-foot" }, tailoringToDealbreakers(), " keeps places, employers and kinds of posting you'd rather skip, such as possible ghosts or old listings, from being judged or written.");
}

// The end of the list: what no run writes by itself, since a dealbreaker of yours holds it back or its deadline has
// passed. A blocked draft has its card under Failed the fact check, which says why, so it isn't listed twice (#628).
function tailoringHeldGroup(line, risky, next) {
  const left = line.left.filter(({ job }) => job.status !== "needs_fix");
  if (!left.length) return null;
  return h("div", { class: "tailoring-run" },
    h("h4", {}, "Held back", h("span", { class: "muted" }, plural(left.length, "job"))),
    h("ul", { class: "tailoring-line" }, left.map(({ job, why }) => tailoringRow(job, { alike: line.alike.has(job.id),
      risk: risky.has(job.id) ? tailoringRiskPill(job, null, next, "it's written") : null, why: why || null }))),
    left.some(({ job }) => job.queue_skip === "dealbreaker")
      ? h("p", { class: "muted tailoring-foot" }, tailoringToDealbreakers(), " sets what holds a job back.") : null);
}

function tailoringLineSection(line, settings, next, risky) {
  const decide = settings && settings.decideDays !== null ? `within ${plural(settings.decideDays, "day")}` : "soon";
  const pace = line.perDay ? ` It writes up to ${line.perDay} a run, and postings it judges that morning join the line by the same rules, so a place can slip.` : "";
  const hint = `The daily run's order: your picks, then postings you added, then any closing ${decide}, then strong fits before good, then by priority. Stretch fits and low scores go after all of those.${pace}`;
  const row = (job) => {
    const at = line.place.get(job.id);
    return tailoringRow(job, { at, alike: line.alike.has(job.id), risk: risky.has(job.id) ? tailoringRiskPill(job, at, next, "its turn") : null,
      why: tailoringLastWhy(job, settings) || null });
  };
  const groups = line.runs.map((run, index) => {
    const k = index + 1;
    const when = run.whole ? "" : tailoringRunWhen(k, next);
    return h("div", { class: "tailoring-run" },
      run.whole ? null : h("h4", {}, tailoringRunName(k), when ? h("span", { class: "muted" }, when) : null,
        h("span", { class: "muted" }, plural(run.jobs.length, "draft"))),
      h("ol", { class: "tailoring-line", start: String(line.place.get(run.jobs[0].id).position) }, run.jobs.map(row)));
  });
  return stageSection("In line", hint,
    groups.length ? groups : h("p", { class: "muted" }, "Nothing here is in line for the daily run. Each job says what it waits for."),
    groups.length ? h("p", { class: "muted tailoring-foot" }, "A run also stops after two hours, leaving the rest for the next. ",
      tailoringToSettings(), " sets how many a run writes.") : null,
    tailoringHeldGroup(line, risky, next),
    tailoringHeldNote());
}

// ---- Failed drafts ----

// Shows or hides more of one draft's findings. The page is drawn again for it, so the button it draws in its place
// takes the focus back, and a keyboard stays where it was.
function tailoringToggle(set, id, kind, label) {
  const shown = set.has(id);
  const key = `${kind}-${id}`;
  return h("button", { class: "linkish tailoring-more", type: "button", "aria-expanded": String(shown), "data-toggle": key, onclick: () => {
    if (shown) set.delete(id);
    else set.add(id);
    renderStage(true);
    const again = document.querySelector(`#stage-page [data-toggle="${key}"]`);
    if (again) again.focus({ preventScroll: true });
  } }, label);
}

// A blocked draft no run will touch, since it's stopped retrying, or the draft is yours to finish.
const tailoringYours = (job) => ["stuck", "edited", "build", "text", "posting"].includes(job.queue_skip);

function tailoringFixCard(job, ctx, line, settings, next) {
  const detail = stageDetail(job);
  const limit = (detail && detail.fix_limit) || (settings && settings.fixLimit) || null;
  const tries = job.fix_attempts || 0;
  const stuck = line.stuck.has(job.id);
  const edited = job.queue_skip === "edited";
  const yours = tailoringYours(job);
  const at = line.place.get(job.id);
  const result = job.check_result || {};
  const errors = result.errors || [];
  const warnings = result.warnings || [];
  // Its whole record, once it's in and of the same check, has the verdict by line, as the job's panel shows it (#661).
  const same = detail && String(((detail.check_result || {}).errors || [])) === String(errors);
  const box = same && detail.blocked_box;
  const where = { warnings: [], ...((same && detail.check_where) || job.check_where || {}) };
  const memo = ctx.memo;
  const allErrors = memo.allErrors || (memo.allErrors = new Set());
  const openWarnings = memo.openWarnings || (memo.openWarnings = new Set());

  let said;
  if (tailoringRefreshing(job)) said = `Claude is rewriting this ${rewriteOf(job).noun} now. The draft stays as it is unless the new one passes the assay.`;
  else if (stuck) {
    said = `It has failed the fact check ${plural(tries, "time")}, so the daily run has stopped retrying it. Fix the draft yourself and check it again, `
      + `or use Tailor this one first for another ${limit} tries at the front of the line.`;
  } else if (edited) said = tailoringLeftWhy(job);
  else {
    const used = !tries ? "" : limit ? `Tried ${plural(tries, "time")} of ${limit}.` : `Failed the fact check ${plural(tries, "time")}.`;
    const left = line.left.find((entry) => entry.job.id === job.id);
    const then = at && runHeld("claude") ? "" : at ? (at.run ? ` ${capitalized(tailoringRunPhrase(at.run))} tries again.`
      : " It's in line to try again.") : left && left.why ? ` ${left.why}` : "";
    said = (used + then).trim();
  }
  const refreshFailed = job.refresh && job.refresh.state === "failed"
    ? h("div", { class: "callout bad" }, detailLines(`${rewriteOf(job).label} failed ${ago(job.refresh.at)}: ${job.refresh.detail}`)) : null;

  // Each line once, with every reason after it, then the findings about no one line. Until its record is in, the findings
  // as they are.
  const found = box ? [...box.lines.map((line) => () => blockedLine(line)), ...box.other.map((finding) => () => h("li", {}, finding))]
    : errors.map((error) => () => h("li", {}, error));
  const shown = allErrors.has(job.id) ? found : found.slice(0, TAILORING_ERRORS_SHOWN);
  const findings = errors.length ? [
    shown.length ? h("ul", { class: "blocked-lines tailoring-errors" }, shown.map((item) => item())) : null,
    found.length > TAILORING_ERRORS_SHOWN
      ? tailoringToggle(allErrors, job.id, "errors", allErrors.has(job.id) ? "Show fewer" : `Show ${found.length - TAILORING_ERRORS_SHOWN} more`) : null,
  ] : [h("p", { class: "muted" }, "The assay's findings aren't on record. Check again reads them afresh.")];
  const warned = warnings.length ? [
    tailoringToggle(openWarnings, job.id, "warnings", `${openWarnings.has(job.id) ? "Hide" : "Show"} ${plural(warnings.length, "warning")}, which ${warnings.length === 1 ? "doesn't" : "don't"} block it`),
    openWarnings.has(job.id) ? h("ul", { class: "tailoring-warnings" }, warnings.map((warning, i) => h("li", {}, warning, flaggedLines(where.warnings[i])))) : null,
  ] : [];
  const overlap = result.overlap && result.overlap.pct !== null && result.overlap.pct !== undefined
    ? h("p", { class: "muted" }, `The resume uses ${result.overlap.pct}% of the posting's skill terms.`,
      (result.overlap.missing || []).length ? ` Not on it: ${result.overlap.missing.join(", ")}.` : "") : null;

  // Edit the draft fixes it here, and the run then knows the edit is yours. Where the panel can't edit, as in the demo,
  // the draft's own files are linked instead, a letter only when a finding is about it.
  const letter = [...errors, ...warnings].some((text) => /^Cover letter/.test(text));
  const files = job.app_folder ? ["resume.md", letter ? "cover-letter.md" : null].filter(Boolean)
    .map((name) => h("a", { href: fileHref(`${job.app_folder}/${name}`), target: "_blank", rel: "noopener" }, name)) : [];
  // A converter that failed or hung is no fault of the draft, so editing it is no fix.
  const byHand = job.build_trouble === "converter"
    ? h("p", { class: "tailoring-hand" }, "The documents couldn't be made, which isn't the draft's fault, so editing the draft won't fix it. "
      + "Close this job's documents and any LibreOffice or Word window that's open, make sure it starts on its own, then Check again.")
    : files.length && detail && !detail.can_edit && !tailoringRefreshing(job) && !rewriteWaits(job) ? h("p", { class: "tailoring-hand" }, "To fix it yourself, edit ",
      files.flatMap((link, index) => (index ? [" and ", link] : [link])), ` in ${job.app_folder}, then Check again.`) : null;

  // Every finding is on a line it offers to confirm, so the question is whether that line is true, which costs nothing,
  // before a rewrite that costs Claude calls (#433). The panel has the lines and their buttons.
  // With other findings beside it, the line is only counted here, since the list leaves it to the panel (#532).
  const toConfirm = box && (detail.confirm_covers || []).some(Boolean) ? blockedLines(detail) : 0;
  const confirmOnly = job.blocked_fix === "confirm" || toConfirm ? h("p", { class: "callout" },
    job.blocked_fix === "confirm"
      ? "Every finding here is on a line you could confirm as honest, if it's true as written where it sits. Look at it before you spend a refresh: "
      : `${plural(toConfirm, "line")} ${toConfirm === 1 ? "is" : "are"} blocked for ${blockedFor(toConfirmLines(detail))}. `,
    h("button", { class: "btn small", type: "button", onclick: () => openJob(job.id).then(() => BLOCKED_FIX.confirm.run(job)) },
      toConfirm > 1 ? "See the lines to confirm" : "See the line to confirm")) : null;
  return h("article", { class: `panel tailoring-fix${yours ? " yours" : ""}`, "data-job": String(job.id) },
    h("h4", {}, stageOpen(job, { class: "tailoring-open" }, h("span", { class: "tailoring-co" }, job.company), h("span", { class: "tailoring-ti" }, job.title))),
    h("div", { class: "tailoring-meta" },
      tailoringRefreshing(job) ? null : pill(stuck ? "bad" : yours ? "warn" : "muted", tailorNext(job)),
      deadlinePill(job),
      job.priority ? pill("info", "Your pick", "You asked for this one first") : addedPill(job),
      job.rework ? pill("warn", "Rework", job.rework) : null,
      tailoringRefreshing(job) ? tailoringRewriting(job) : null),
    h("p", {}, said),
    job.rework ? h("p", { class: "callout" }, job.rework) : null,
    refreshFailed,
    confirmOnly,
    findings,
    warned,
    overlap,
    byHand,
    // Refresh would throw your edit away, so it goes last on one, and no place in line has the run write over it (#569).
    h("div", { class: "row" }, edited
      ? [tailoringEdit(job, detail), tailoringRecheck(job, detail), tailoringPass(job), tailoringRefresh(job, detail)]
      : [tailoringRefresh(job, detail), tailoringEdit(job, detail), tailoringRecheck(job, detail),
        stuck || ["build", "posting"].includes(job.queue_skip) || tailoringCanGoFirst(job) ? tailoringFirst(job) : null, tailoringPass(job)]));
}

// Edit the draft, in the job's panel with focus in its editor. The record is read afresh, so the edit starts from the
// draft as it is now. A converter that failed is no fault of the draft, so there it isn't offered.
function tailoringEdit(job, detail) {
  if (!detail || !detail.can_edit || job.build_trouble === "converter") return null;
  return tailoringNamed(h("button", { class: "btn small", type: "button", title: BLOCKED_FIX.edit.title,
    onclick: async () => {
      if (await openJob(job.id, stageOrder())) BLOCKED_FIX.edit.run(await api(`/api/job/${job.id}`).catch(() => detail));
    } }, BLOCKED_FIX.edit.label()), job);
}

// Refresh resume, or Refresh cover letter when only the letter is blocked (#654), sent from here rather than the panel's
// button, which opens the panel and reports into it.
function tailoringRefresh(job, detail) {
  if (detail && !detail.can_refresh) return null;
  const busy = tailoringRefreshing(job);
  const waits = rewriteWaits(job);
  const kind = busy ? rewriteOf(job) : REWRITES[(detail && detail.rewrite_fix) || "resume"];
  // It leaves the letter as it is, so while that's blocked too, no new resume could pass (#734).
  if (!busy && kind === REWRITES.resume && detail && detail.letter_blocks) return null;
  const button = stageAct(job, busy ? kind.running : kind.label, { action: kind.action }, {
    cls: "btn small", done: `Claude is rewriting the ${kind.noun} for ${job.company}. It replaces the draft only if it passes.`,
    ask: `${kind.question}${spendLead(kind.spend)}${editsLost(detail || job)}\n\n${kind.kept}${spendSaid(kind.spend)}${sendsSaid(kind.spend)}`,
    title: inDemo() ? DEMO_NO_RUNS : waits || `Claude rewrites the ${kind.noun} now, told what the assay found, up to three tries. Uses your Claude plan.`,
    off: busy || inDemo() || !detail || Boolean(waits) });
  return tailoringNamed(button, job);
}

// Check again, for a draft you've fixed by hand. It says how it went, since the job leaves this page if it passes.
function tailoringRecheck(job, detail) {
  if (!inDemo() && detail && !detail.can_recheck) return null;
  const button = h("button", { class: "btn small", type: "button", disabled: inDemo() || !detail || tailoringRefreshing(job),
    title: inDemo() ? "Not in the demo, which doesn't rebuild documents." : "Run the fact check again on the files as they are now, once you've edited them.",
    onclick: async () => {
      button.disabled = true;
      try {
        await api(`/api/job/${job.id}/action`, { action: "recheck" });
      } catch (err) {
        button.disabled = false;
        toast(`${job.company}: ${err.message}`);
        return;
      }
      await refresh();
      const now = state.jobs.find((j) => j.id === job.id);
      toastInTurn(now && now.status === "ready" ? `${job.company} passed the assay. It's under Ready to send now.`
        : `${job.company} still fails the assay. What it found is up to date.`);
    } }, "Check again");
  return tailoringNamed(button, job);
}

function tailoringFailedSection(ctx, line, settings, next) {
  const failed = ctx.jobs.filter((j) => j.status === "needs_fix");
  if (!failed.length) return null;
  // First those only you can move, then in the order the run will try them again.
  const order = (job) => (tailoringYours(job) ? 0 : line.place.has(job.id) ? line.place.get(job.id).position : Infinity);
  failed.sort((a, b) => order(a) - order(b));
  const limit = settings && settings.fixLimit;
  return stageSection("Failed the fact check",
    // The run's own tries are said only while it has one of these to try (#628).
    `The assay blocked these drafts.${failed.some((job) => line.place.has(job.id)) ? ` The daily run tries one up to ${limit || "a set number of"} times, then leaves it to you.` : ""}`,
    h("div", { class: "tailoring-fixes" }, failed.map((job) => tailoringFixCard(job, ctx, line, settings, next))));
}

// ---- Above the line: what's running, and what stops the line moving ----

// What you can do about the postings closing soon: only what one of them offers.
function tailoringClosingWays(closing) {
  const can = closing.filter(tailoringCanGoFirst);
  const ways = [can.some((job) => tailorFirstLabel(job) === "Tailor this one first") ? "Tailor this one first puts a job at the front of the line" : "",
    can.some((job) => tailorFirstLabel(job) === "Tailor it anyway") ? "Tailor it anyway has one that's held back written" : "",
    closing.some((job) => job.queue_place) ? "Tailor these now writes the line now" : ""].filter(Boolean);
  return ways.length ? `${ways.join(", ")}, or pass on any you've cooled on.` : "Pass on any you've cooled on.";
}

function tailoringNotices(ctx, line, settings, next, risky) {
  const notices = [];
  const tasks = state.tasks || {};
  for (const kind of ["tailor", "claude"]) {
    const task = tasks[kind];
    if (task && task.state === "running") {
      notices.push(h("div", { class: "callout info" }, h("strong", {}, `${RUNS[kind].name}, started ${ago(task.started_at)}`), h("p", {}, runDoing(kind))));
    }
  }
  const toSettings = tailoringToSettings();
  const limited = runHeld("claude");
  if (limited) notices.push(h("div", { class: "callout" }, h("strong", {}, "Held by your limit"), h("p", {}, limited)));
  if (!inDemo() && notReady("claude")) {
    notices.push(h("div", { class: "callout" }, h("strong", {}, "Claude can't write drafts in this workspace yet"), h("p", {}, notReady("claude"))));
  } else if (next && next.problem) {
    notices.push(h("div", { class: "callout" },
      h("strong", {}, next.problem === "off" ? "The daily run is turned off" : "No daily run is scheduled"),
      h("p", {}, next.problem === "off" ? "Its scheduled task is turned off, so " : "So ",
        "nothing here is written until you use Tailor these now, or set a time for the daily run under ", toSettings, ".")));
  } else if (line.perDay === 0) {
    notices.push(h("div", { class: "callout" }, h("strong", {}, "The daily run writes no drafts"),
      h("p", {}, "Resumes written is 0 under ", toSettings, ", so nothing here is written until you raise it or use Tailor these now.")));
  }
  const closing = ctx.jobs.filter((job) => risky.has(job.id)).sort((a, b) => Math.max(a.days_to_deadline, 0) - Math.max(b.days_to_deadline, 0));
  if (closing.length) {
    notices.push(h("div", { class: "callout bad" },
      h("strong", {}, closing.every(tailoringFloorToCome)
        ? `${closing.length === 1 ? "A posting's date" : `${closing.length} postings' dates`} to apply by may pass before ${closing.length === 1 ? "its draft is" : "their drafts are"} written`
        : `${closing.length === 1 ? "A posting" : `${closing.length} postings`} may close before ${closing.length === 1 ? "its draft is" : "their drafts are"} written`),
      h("p", {}, closing.map((job) => `${job.company}, ${tailoringCloses(job)}`).join("; "), "."),
      h("p", {}, tailoringClosingWays(closing))));
  }
  return notices;
}

function tailoringBatchButton() {
  const tasks = state.tasks || {};
  const busy = Boolean(tasks.tailor && tasks.tailor.state === "running");
  const why = tailorWhy();
  const held = busy || why ? "" : runHeld("tailor");
  return h("button", { class: "btn primary", type: "button", disabled: busy || Boolean(why), "aria-disabled": held ? "true" : null,
    title: why || held || `Have Claude write ${tailorNowSaid()}. Uses your Claude plan.`,
    onclick: () => startRun("tailor") }, busy ? RUNS.tailor.busy : `${RUNS.tailor.idle}${held ? LIMIT_REACHED : ""}`);
}

stagePage("tailoring", {
  lede(ctx) {
    const settings = tailoringSettings();
    const what = settings && !settings.letters ? "a resume" : "a resume and cover letter";
    const pace = settings && settings.perDay ? `, up to ${settings.perDay} each daily run` : "";
    if (inDemo()) return `Claude writes ${what} for each job in line. The demo runs nothing, so the line stays as it is.`;
    const yours = ctx.jobs.filter((job) => job.status === "needs_fix" && tailoringYours(job)).length;
    const first = ctx.jobs.some((job) => job.queue_place && tailoringCanGoFirst(job));
    const ways = !ctx.jobs.length ? "" : first ? " Put one first, pass on any you've cooled on, or write the line now."
      : " Pass on any you've cooled on, or write the line now.";
    if (!yours) return `Claude writes ${what} for each job in line${pace}.${ways}`;
    // The drafts no run will touch can sit below a long line on a narrow screen, so this goes to the first of them.
    const jump = () => {
      const first = document.querySelector(".tailoring-fix.yours .tailoring-open");
      if (!first) return;
      first.scrollIntoView({ block: "center" });
      first.focus({ preventScroll: true });
    };
    return [`Claude writes ${what} for each job in line${pace}. `,
      h("button", { class: "linkish tailoring-jump", type: "button", onclick: jump }, `${plural(yours, "blocked draft")} ${yours === 1 ? "needs" : "need"} you`), "."];
  },
  actions(ctx) {
    const tasks = state.tasks || {};
    return ctx.jobs.length || (tasks.tailor && tasks.tailor.state === "running") ? [tailoringBatchButton()] : [];
  },
  empty() {
    const ready = stageJobs(stageColumn("ready")).length;
    if (!ready) return "Nothing is waiting to be written. A prospect comes here when Claude judges it a fit, or when you pick it with Tailor a resume next.";
    return h("div", { class: "stack" }, h("p", {}, h("strong", {}, "Nothing left to write."), ` ${plural(ready, "draft")} ${ready === 1 ? "is" : "are"} ready.`),
      h("p", {}, h("button", { class: "btn primary to-ready", type: "button", onclick: () => showTab("pipeline/ready") }, "Ready to send")));
  },
  render(ctx) {
    const settings = tailoringSettings();
    const next = tailoringNextRun();
    const line = tailoringLine(ctx.jobs, settings);
    // Nothing writes these by itself when no daily run starts, when it writes none a day, or when Claude can't run.
    const never = Boolean((next && next.problem) || line.perDay === 0 || (!inDemo() && notReady("claude")));
    const risky = new Set(ctx.jobs.filter((job) => tailoringAtRisk(job, line.place.get(job.id), next, never)).map((job) => job.id));
    const failed = tailoringFailedSection(ctx, line, settings, next);
    const notices = tailoringNotices(ctx, line, settings, next, risky);
    return h("div", { class: "tailoring-page" },
      notices.length ? h("div", { class: "tailoring-notices" }, notices) : null,
      h("div", { class: `tailoring-body${failed ? " with-side" : ""}` },
        h("div", { class: "tailoring-main" }, tailoringLineSection(line, settings, next, risky)),
        failed ? h("div", { class: "tailoring-side" }, failed) : null));
  },
});
