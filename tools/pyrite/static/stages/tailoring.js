"use strict";
// Being tailored: Claude's work queue. A job waits here until the daily run, or Tailor these now, writes its resume and
// letter and the assay passes them. So the page answers what this stage asks of you: what Claude writes next and in
// what order, which drafts failed the fact check and why, and whether any posting closes before its turn comes.
//
// The order is the run's own: the server sends each job's place in the line cli.tailor_line() makes, your picks, then
// any closing within decide_days, then strong fits before good, then by priority, or why it has none. A run takes the
// first tailor_per_day of that line and then leaves out the stretch fits you didn't pick, so one of those near the
// front holds a place it doesn't use, and the page lays out the runs that way. A run stopping at its time limit is the
// one thing it can't foresee, and it says so.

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
// score a job needs before a run writes it unpicked, and whether a letter is written too, as the state has them. Null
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
// daily.run() writes a stretch fit only once you've picked it.
const tailoringWrites = (job) => job.fit !== "stretch" || Boolean(job.priority);

// Why the run leaves a job out, as the server says: its deadline has passed, one of your dealbreakers holds it back,
// or it scores under tailor_min_score. A sent job is never rewritten, whatever its status says, and a stretch fit
// waits until you pick it.
function tailoringLeftWhy(job, settings) {
  if (job.applied_at) return "You've sent this one, so no run rewrites it.";
  if (job.queue_skip === "expired") {
    return `Its deadline, ${dayName(job.deadline)}, has passed, so the next pan passes on it. Pick it if the posting is still open.`;
  }
  if (job.queue_skip === "dealbreaker") {
    const said = (job.dealbreakers || []).map((hit) => hit.label).join("; ");
    return `Your dealbreakers hold it back${said ? `: ${said}` : ""}. Pass on it, or pick it to have it written anyway.`;
  }
  if (job.queue_skip === "score") {
    const bar = settings && settings.minScore !== null && settings.minScore !== undefined ? ` of ${settings.minScore}` : "";
    return `It scores ${job.score}, under the bar${bar} a job you haven't picked must reach before a run writes it (tailor_min_score in search.toml). Pick it to have it written.`;
  }
  return "A stretch fit: the daily run writes one only once you pick it. Tailor these now writes it too.";
}

// The line as the daily run would work through it if nothing new came: which run writes each job, and what it leaves.
// runs: [{ jobs, held, pushed }], where held are the stretch fits that took a place and pushed says whether that put a
// job back a run. stalled: jobs never reached because stretch fits fill every place. left: jobs the run won't write by
// itself, with why. stuck: drafts it has stopped retrying. place: each job in line by id, as { position, run }.
function tailoringLine(jobs, settings) {
  const stuck = new Set(jobs.filter((j) => j.queue_skip === "stuck").map((j) => j.id));
  // The run's own order, by each job's place in it, as the server sends it.
  const taken = jobs.filter((j) => j.queue_place).sort((a, b) => a.queue_place - b.queue_place);
  const perDay = settings ? settings.perDay : null;
  const runs = [];
  let stalled = [];
  if (perDay) {
    let waiting = taken;
    while (waiting.some(tailoringWrites)) {
      const places = waiting.slice(0, perDay);
      const written = places.filter(tailoringWrites);
      if (!written.length) {
        stalled = waiting.filter(tailoringWrites);
        break;
      }
      waiting = waiting.filter((j) => !written.includes(j));
      runs.push({ jobs: written, held: places.filter((j) => !tailoringWrites(j)), pushed: waiting.some(tailoringWrites) });
    }
  } else {
    // Without the day's limit, or with none written a day, the line is one list in the run's order.
    runs.push({ jobs: taken.filter(tailoringWrites), held: [], pushed: false, whole: true });
  }
  const place = new Map();
  let position = 0;
  runs.forEach((run, index) => run.jobs.forEach((job) => {
    position += 1;
    place.set(job.id, { position, run: run.whole ? null : index + 1 });
  }));
  stalled.forEach((job) => {
    position += 1;
    place.set(job.id, { position, run: null, stalled: true });
  });
  const left = jobs.filter((j) => !stuck.has(j.id) && !place.has(j.id)).sort(tailoringBefore)
    .map((job) => ({ job, why: tailoringLeftWhy(job, settings) }));
  return { runs, stalled, left, stuck, place, perDay };
}

// A date the posting took applications at least until, now past: it's still up, but may close any day.
const tailoringFloorPassed = (job) => job.days_to_deadline < 0 && job.deadline_firm === false;

// Whether the posting closes before the run that would write it. Without the schedule, the next run is taken to be
// tomorrow, so a deadline is never missed by guessing late. One past its floor date counts as closing today. A job no
// run will write by itself is at risk once it's closing soon, within decide_days, as the to-do list's Closing soon has it.
function tailoringAtRisk(job, at, next, never) {
  const days = job.days_to_deadline;
  if (days === null || days === undefined || (days < 0 && !tailoringFloorPassed(job))) return false;
  if (!at || never || at.stalled) return Boolean(job.decide_soon);
  if (!at.run) return false;
  return (next && next.at ? next.offset + at.run - 1 : at.run) > Math.max(days, 0);
}

// When a posting closes, in words for a list: Mon, Dec 8 (in 3 days), or may close any day.
const tailoringCloses = (job) => (tailoringFloorPassed(job) ? "may close any day" : `${dayName(job.deadline)} (${dueText(job.deadline)})`);

function tailoringRiskWhy(job, at, next) {
  const closes = tailoringFloorPassed(job)
    ? `The posting took applications at least until ${dayName(job.deadline)}, so it may close any day`
    : `The posting closes ${dayName(job.deadline)}, ${dueText(job.deadline)}`;
  if (!at || !at.run) return `${closes}, and the daily run won't write it by itself. Tailor this one first puts it at the front of the line.`;
  const when = tailoringRunWhen(at.run, next);
  return `${closes}, and its turn may not come until ${tailoringRunPhrase(at.run)}${when ? `, ${when}` : ""}. Tailor this one first puts it at the front of the line.`;
}

// A button for one job whose words name the job too, for a screen reader going through many rows of the same buttons.
function tailoringNamed(button, job) {
  button.setAttribute("aria-label", `${button.textContent}: ${job.company}, ${job.title}`);
  return button;
}

const tailoringFirst = (job) => tailoringNamed(stageTriage(job, "tailor_next", "Tailor this one first", "btn small"), job);
const tailoringPass = (job) => tailoringNamed(stageTriage(job, "pass", "Pass", "btn small"), job);
const tailoringRefreshing = (job) => Boolean(job.refresh && job.refresh.state === "running");

// What explains a job's place in line, and what would argue for passing on it before Claude spends a run on it.
function tailoringPills(job, risk) {
  const pills = [risk, deadlinePill(job)];
  if (job.priority) pills.push(pill("info", "Your pick", "You asked for this one first, so it goes ahead of every job you didn't pick"));
  if (job.fit) pills.push(pill(FIT_TONE[job.fit] || "muted", job.fit === "skip" ? "Skip" : `${capitalized(job.fit)} fit`, clip(job.fit_reason, 300)));
  pills.push(dealbreakerPill(job));
  if (job.status === "needs_fix") pills.push(pill("bad", "Failed assay", "The fact check blocked its draft. Failed the fact check says why."));
  if (job.rework) pills.push(pill("warn", "Rework", job.rework));
  if (tailoringRefreshing(job)) pills.push(pill("info", "Refreshing resume"));
  if (job.posting_closed_at) pills.push(pill("bad", "Posting down", `The posting came down around ${shortDate(job.posting_closed_at)}. A run still writes it unless you pass.`));
  if ((job.scam_signs || []).length) pills.push(pill("bad", "Possible scam", `The posting itself: ${job.scam_signs.join("; ").toLowerCase()}. Real employers don't.`));
  if (job.ghost_risk) pills.push(pill("bad", "Possible ghost", `${capitalized(job.ghost_reason)}. A prompt to look closer, not proof.`));
  return [...pills, ...historyPills(job)].filter(Boolean);
}

// One job in a list: its place in line if it has one, what it is, why it's there, and Tailor this one first and Pass.
// A draft the run has stopped retrying isn't a row: its card under Failed the fact check has its buttons.
function tailoringRow(job, { at = null, risk = null, why = null } = {}) {
  const where = job.location_kind === "remote" ? "Remote" : job.location ? shortPlace(job.location) : "";
  return h("li", { class: `tailoring-item${at ? "" : " loose"}` },
    at ? h("span", { class: "tailoring-place", title: `${tailoringOrdinal(at.position)} in line` }, String(at.position)) : null,
    stageOpen(job, { class: "tailoring-open" }, h("span", { class: "tailoring-co" }, job.company), h("span", { class: "tailoring-ti" }, job.title)),
    h("div", { class: "tailoring-meta" }, tailoringPills(job, risk), where ? h("span", {}, where) : null,
      h("span", { class: "score", title: TAILORING_PRIORITY_WHY }, `Priority ${job.rank}`)),
    why ? h("div", { class: "tailoring-why" }, why) : null,
    h("div", { class: "row tailoring-acts" }, job.priority ? null : tailoringFirst(job), tailoringPass(job)));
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

function tailoringLineSection(line, settings, next, risky) {
  const decide = settings && settings.decideDays !== null ? `within ${plural(settings.decideDays, "day")}` : "soon";
  const pace = line.perDay ? ` It writes up to ${line.perDay} a run, and postings it judges that morning join the line by the same rules, so a later place can slip.` : "";
  const hint = `The daily run's order: your picks, then any closing ${decide}, then strong fits before good, then by priority.${pace}`;
  const row = (job) => {
    const at = line.place.get(job.id);
    return tailoringRow(job, { at, risk: risky.has(job.id) ? pill("bad", "Closes before its turn", tailoringRiskWhy(job, at, next)) : null });
  };
  // A stretch fit that holds a place keeps it run after run, so it's said once, under the first run it costs a draft.
  const told = new Set();
  const groups = line.runs.filter((run) => run.jobs.length).map((run, index) => {
    const k = index + 1;
    const when = run.whole ? "" : tailoringRunWhen(k, next);
    const held = run.pushed ? run.held.filter((job) => !told.has(job.id)) : [];
    held.forEach((job) => told.add(job.id));
    const one = held.length === 1;
    return h("div", { class: "tailoring-run" },
      run.whole ? null : h("h4", {}, tailoringRunName(k), when ? h("span", { class: "muted" }, when) : null,
        h("span", { class: "muted" }, plural(run.jobs.length, "draft"))),
      h("ol", { class: "tailoring-line", start: String(line.place.get(run.jobs[0].id).position) }, run.jobs.map(row)),
      held.length ? h("p", { class: "muted tailoring-note" },
        `From this run on, ${one ? "one" : held.length} of each run's ${line.perDay} places ${one ? "goes" : "go"} to `
        + `${held.map((job) => job.company).join(", ")}, ${one ? "a stretch fit" : "stretch fits"} you haven't picked, which the run then leaves `
        + `unwritten. Pick or pass on ${one ? "it" : "them"} to give the place back.`) : null);
  });
  if (line.stalled.length) {
    groups.push(h("div", { class: "tailoring-run" },
      h("h4", {}, "Not reached"),
      h("p", { class: "muted tailoring-note" }, "Stretch fits you haven't picked hold every place a run has, and it leaves them unwritten, so these wait until you pick or pass on those."),
      h("ol", { class: "tailoring-line", start: String(line.place.get(line.stalled[0].id).position) }, line.stalled.map(row))));
  }
  return stageSection("In line", hint,
    groups.length ? groups : h("p", { class: "muted" }, "Nothing here is in line for the daily run: every job waits on you."),
    h("p", { class: "muted tailoring-foot" }, "A run also stops after two hours, leaving the rest for the next. ",
      tailoringToSettings(), " sets how many a run writes."),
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

function tailoringFixCard(job, ctx, line, settings, next) {
  const detail = stageDetail(job);
  const limit = (detail && detail.fix_limit) || (settings && settings.fixLimit) || null;
  const tries = job.fix_attempts || 0;
  const stuck = line.stuck.has(job.id);
  const at = line.place.get(job.id);
  const result = job.check_result || {};
  const errors = result.errors || [];
  const warnings = result.warnings || [];
  const memo = ctx.memo;
  const allErrors = memo.allErrors || (memo.allErrors = new Set());
  const openWarnings = memo.openWarnings || (memo.openWarnings = new Set());

  let said;
  if (tailoringRefreshing(job)) said = "Claude is rewriting this resume now. The draft stays as it is unless the new one passes the assay.";
  else if (stuck) {
    said = `It has failed the fact check ${plural(tries, "time")}, so the daily run has stopped retrying it. Fix the draft yourself and check it again, `
      + `or use Tailor this one first for another ${limit} tries at the front of the line.`;
  } else {
    const used = limit ? `Used ${tries} of the ${limit} tries the daily run gives it.` : `Failed the fact check ${plural(tries, "time")}.`;
    const left = line.left.find((entry) => entry.job.id === job.id);
    const then = at ? (at.run ? ` ${capitalized(tailoringRunPhrase(at.run))} tries again, ${tailoringOrdinal(at.position)} in line.`
      : ` It's ${tailoringOrdinal(at.position)} in line to try again.`) : left ? ` ${left.why}` : "";
    said = used + then;
  }
  const refreshFailed = job.refresh && job.refresh.state === "failed"
    ? h("p", { class: "callout bad" }, `Refresh resume failed ${ago(job.refresh.at)}: ${job.refresh.detail}`) : null;

  const shown = allErrors.has(job.id) ? errors : errors.slice(0, TAILORING_ERRORS_SHOWN);
  const findings = errors.length ? [
    h("p", { class: "tailoring-found" }, `What the assay found: ${plural(errors.length, "problem")}`),
    h("ul", { class: "tailoring-errors" }, shown.map((error) => h("li", {}, error))),
    errors.length > TAILORING_ERRORS_SHOWN
      ? tailoringToggle(allErrors, job.id, "errors", allErrors.has(job.id) ? "Show fewer" : `Show ${errors.length - TAILORING_ERRORS_SHOWN} more`) : null,
  ] : [h("p", { class: "muted" }, "The assay's findings aren't on record. Check again reads them afresh.")];
  const warned = warnings.length ? [
    tailoringToggle(openWarnings, job.id, "warnings", `${openWarnings.has(job.id) ? "Hide" : "Show"} ${plural(warnings.length, "warning")}, which don't block it`),
    openWarnings.has(job.id) ? h("ul", { class: "tailoring-warnings" }, warnings.map((warning) => h("li", {}, warning))) : null,
  ] : [];
  const overlap = result.overlap && result.overlap.pct !== null && result.overlap.pct !== undefined
    ? h("p", { class: "muted" }, `The resume uses ${result.overlap.pct}% of the posting's skill terms.`,
      (result.overlap.missing || []).length ? ` Not on it: ${result.overlap.missing.join(", ")}.` : "") : null;

  // The draft's own files, to read what failed and to fix it by hand. A letter is linked only when a finding is about it.
  const letter = [...errors, ...warnings].some((text) => /^Cover letter/.test(text));
  const files = job.app_folder ? ["resume.md", letter ? "cover-letter.md" : null].filter(Boolean)
    .map((name) => h("a", { href: fileHref(`${job.app_folder}/${name}`), target: "_blank", rel: "noopener" }, name)) : [];
  const byHand = files.length ? h("p", { class: "tailoring-hand" }, "To fix it yourself, edit ",
    files.flatMap((link, index) => (index ? [" and ", link] : [link])), ` in ${job.app_folder}, then Check again.`) : null;

  return h("article", { class: `panel tailoring-fix${stuck ? " stuck" : ""}` },
    h("h4", {}, stageOpen(job, { class: "tailoring-open" }, h("span", { class: "tailoring-co" }, job.company), h("span", { class: "tailoring-ti" }, job.title))),
    h("div", { class: "tailoring-meta" },
      stuck ? pill("bad", "Stopped retrying", `Failed ${plural(tries, "time")}. The daily run leaves it until you ask for it again.`)
        : limit ? pill("muted", `${tries} of ${limit} tries used`, "Failed fact checks since you last asked for it. The daily run stops retrying at the limit.") : null,
      deadlinePill(job),
      job.priority ? pill("info", "Your pick", "You asked for this one first") : null,
      job.rework ? pill("warn", "Rework", job.rework) : null,
      tailoringRefreshing(job) ? pill("info", "Refreshing resume") : null),
    h("p", {}, said),
    job.rework ? h("p", { class: "callout" }, job.rework) : null,
    refreshFailed,
    findings,
    warned,
    overlap,
    byHand,
    h("div", { class: "row" }, tailoringRefresh(job, detail), tailoringRecheck(job, detail),
      !job.priority || stuck ? tailoringFirst(job) : null, tailoringPass(job)));
}

// Refresh resume, sent from here rather than the panel's button, which opens the panel and reports into it.
function tailoringRefresh(job, detail) {
  if (detail && !detail.can_refresh) return null;
  const busy = tailoringRefreshing(job);
  const button = stageAct(job, busy ? "Refreshing resume…" : "Refresh resume", { action: "refresh_resume" }, {
    cls: "btn small", done: `Claude is rewriting the resume for ${job.company}. It replaces the draft only if it passes.`,
    ask: "Have Claude rewrite this resume from the posting and your fact bank?\n\nIt takes a few minutes and uses your Claude plan. The new version only replaces this one if it passes the assay.",
    title: inDemo() ? DEMO_NO_RUNS : "Claude rewrites the resume now, told what the assay found, up to three tries. Uses your Claude plan." });
  button.disabled = busy || inDemo() || !detail;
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
      toast(now && now.status === "ready" ? `${job.company} passed the assay. It's under Ready to send now.`
        : `${job.company} still fails the assay. What it found is up to date.`);
    } }, "Check again");
  return tailoringNamed(button, job);
}

function tailoringFailedSection(ctx, line, settings, next) {
  const failed = ctx.jobs.filter((j) => j.status === "needs_fix");
  if (!failed.length) return null;
  // Stopped first, since only you can move those, then in the order the run will try them again.
  const order = (job) => (line.stuck.has(job.id) ? 0 : line.place.has(job.id) ? line.place.get(job.id).position : Infinity);
  failed.sort((a, b) => order(a) - order(b));
  const limit = settings && settings.fixLimit;
  return stageSection("Failed the fact check",
    `The assay blocked these drafts. The daily run tries each again, up to ${limit ? `${limit} failed tries` : "a limit"}, then leaves it to you.`,
    h("div", { class: "tailoring-fixes" }, failed.map((job) => tailoringFixCard(job, ctx, line, settings, next))));
}

function tailoringLeftSection(line, risky, next) {
  if (!line.left.length) return null;
  const held = line.left.some(({ job }) => job.queue_skip === "dealbreaker");
  return stageSection("Left to you", "The daily run doesn't write these by itself.",
    h("ul", { class: "tailoring-line" }, line.left.map(({ job, why }) => tailoringRow(job, {
      risk: risky.has(job.id) ? pill("bad", "Closes before it's written", tailoringRiskWhy(job, null, next)) : null,
      why: [h("p", {}, why), job.fit === "stretch" && job.fit_reason ? h("p", { class: "muted" }, clip(job.fit_reason, 240)) : null],
    }))),
    held ? h("p", { class: "muted tailoring-foot" }, tailoringToDealbreakers(), " sets what holds a job back.") : null);
}

// ---- Above the line: what's running, and what stops the line moving ----

function tailoringNotices(ctx, line, settings, next, risky) {
  const notices = [];
  const tasks = state.tasks || {};
  for (const kind of ["tailor", "claude"]) {
    const task = tasks[kind];
    if (task && task.state === "running") {
      notices.push(h("div", { class: "callout info" }, h("strong", {}, `${RUNS[kind].name}, started ${ago(task.started_at)}`), h("p", {}, task.detail)));
    }
  }
  const toSettings = tailoringToSettings();
  if (!inDemo() && notReady("claude")) {
    notices.push(h("div", { class: "callout" }, h("strong", {}, "Claude can't write drafts in this workspace yet"), h("p", {}, notReady("claude"))));
  } else if (next && next.problem) {
    notices.push(h("div", { class: "callout" },
      h("strong", {}, next.problem === "off" ? "The daily run is turned off" : "No daily run is scheduled"),
      h("p", {}, next.problem === "off" ? "Its task is disabled in Task Scheduler, so " : "So ",
        "nothing here is written until you use Tailor these now, or set a time for the daily run under ", toSettings, ".")));
  } else if (line.perDay === 0) {
    notices.push(h("div", { class: "callout" }, h("strong", {}, "The daily run writes no drafts"),
      h("p", {}, "Resumes written is 0 under ", toSettings, ", so nothing here is written until you raise it or use Tailor these now.")));
  }
  const closing = ctx.jobs.filter((job) => risky.has(job.id)).sort((a, b) => Math.max(a.days_to_deadline, 0) - Math.max(b.days_to_deadline, 0));
  if (closing.length) {
    notices.push(h("div", { class: "callout bad" },
      h("strong", {}, `${closing.length === 1 ? "A posting" : `${closing.length} postings`} may close before ${closing.length === 1 ? "its draft is" : "their drafts are"} written`),
      h("p", {}, closing.map((job) => `${job.company}, ${tailoringCloses(job)}`).join("; "), "."),
      h("p", {}, "Tailor this one first puts a job at the front of the line, Tailor these now writes the line now, or pass on any you've cooled on.")));
  }
  return notices;
}

function tailoringBatchButton() {
  const tasks = state.tasks || {};
  const busy = Boolean(tasks.tailor && tasks.tailor.state === "running");
  const claude = Boolean(tasks.claude && tasks.claude.state === "running");
  const why = state.demo ? DEMO_NO_RUNS : notReady("tailor")
    || (claude ? `${RUNS.claude.name} is going, and both write drafts, so this waits for it.` : "");
  return h("button", { class: "btn primary", type: "button", disabled: busy || Boolean(why),
    title: why || "Have Claude write everything in line now, and the stretch fits, without waiting for the daily run or its limit. Drafts it has stopped retrying are left alone. Uses your Claude plan.",
    onclick: () => startRun("tailor") }, busy ? RUNS.tailor.busy : RUNS.tailor.idle);
}

stagePage("tailoring", {
  lede(ctx) {
    const settings = tailoringSettings();
    const what = settings && !settings.letters ? "a resume" : "a resume and cover letter";
    const pace = settings && settings.perDay ? `, up to ${settings.perDay} each daily run` : "";
    if (inDemo()) return `Claude writes ${what} for each, in the order below. The demo runs nothing, so the line stays as it is.`;
    const stuck = tailoringLine(ctx.jobs, settings).stuck.size;
    if (!stuck) return `Claude writes ${what} for each, in the order below${pace}. Put one first, pass on any you've cooled on, or write them all now.`;
    // The drafts the run gave up on can sit below a long line on a narrow screen, so this goes to the first of them.
    const jump = () => {
      const first = document.querySelector(".tailoring-fix.stuck .tailoring-open");
      if (!first) return;
      first.scrollIntoView({ block: "center" });
      first.focus({ preventScroll: true });
    };
    return [`Claude writes ${what} for each, in the order below${pace}. `,
      h("button", { class: "linkish tailoring-jump", type: "button", onclick: jump }, `${plural(stuck, "failed draft")} ${stuck === 1 ? "needs" : "need"} you`),
      ": the run has stopped retrying."];
  },
  actions(ctx) {
    const tasks = state.tasks || {};
    return ctx.jobs.length || (tasks.tailor && tasks.tailor.state === "running") ? [tailoringBatchButton()] : [];
  },
  empty: "Nothing is waiting to be written. A prospect comes here when Claude judges it a fit, or when you pick it with Tailor a resume next.",
  render(ctx) {
    const settings = tailoringSettings();
    const next = tailoringNextRun();
    const line = tailoringLine(ctx.jobs, settings);
    // Nothing writes these by itself when no daily run starts, when it writes none a day, or when Claude can't run.
    const never = Boolean((next && next.problem) || line.perDay === 0 || (!inDemo() && notReady("claude")));
    const risky = new Set(ctx.jobs.filter((job) => tailoringAtRisk(job, line.place.get(job.id), next, never)).map((job) => job.id));
    const side = [tailoringFailedSection(ctx, line, settings, next), tailoringLeftSection(line, risky, next)].filter(Boolean);
    const notices = tailoringNotices(ctx, line, settings, next, risky);
    return h("div", { class: "tailoring-page" },
      notices.length ? h("div", { class: "tailoring-notices" }, notices) : null,
      h("div", { class: `tailoring-body${side.length ? " with-side" : ""}` },
        h("div", { class: "tailoring-main" }, tailoringLineSection(line, settings, next, risky)),
        side.length ? h("div", { class: "tailoring-side" }, side) : null));
  },
});
