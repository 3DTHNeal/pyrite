"use strict";
// The Work search view, for unemployment benefits: each week against your state's rule, from what Pyrite counts by
// itself and what you log, with the rule and Claude's sourced lookup of it. Pyrite never files anything with the state.
//
// Loads before app.js, and uses its helpers once the page is up.

let workData = null;
let workDrawn = ""; // The tab as the server last sent it and it was drawn, to tell a record that has changed since.
let workFailed = false; // Whether what's said at the top of the tab is that it couldn't be read.
let workOwn = 0; // Changes made on the tab whose own read of it is on its way.
let workReading = null; // The read of the tab on its way, so a later one waits for it and is drawn last.
let workChanging = null; // The activity you're changing, as it was, for when the weeks no longer list it.
let workWatch = null;
// The activity you're changing in the form, or null while it logs a new one, and the one you just took off.
let workEditing = null;
let workRemoved = null;
const workOpen = new Set();
// Whether you've opened the rule's form with Change, once there's a rule and a claim for it to fold to one line (#663).
let workRuleOpen = false;

// `watching` is a look at how a lookup is going. It draws nothing while you're in a date box, whose half-typed date no
// redraw can put back, and looks again later. "record" is a look at whether the record has changed (workFollow), which
// draws nothing when it hasn't, nor while you're in one of the forms or have the tab in hand.
async function readWorkSearch(watching) {
  if (!workData) fill($("worksearch-view"), h("p", { class: "muted" }, "Counting your weeks."));
  const following = watching === "record";
  let waits = false;
  try {
    const fresh = await api("/api/work-search");
    const drawn = JSON.stringify(fresh);
    const at = document.activeElement;
    if (following) waits = drawn !== workDrawn && Boolean(viewInHand() || (at && at.matches("#worksearch-view .work-field :is(input, select, textarea)")));
    else waits = watching && at !== null && at.matches("#worksearch-view input[type=date]");
    if (!waits && !(following && drawn === workDrawn)) {
      workData = fresh;
      workDrawn = drawn;
      renderWorkSearch();
    }
    // What a change you made was answered stays until your next.
    if (!waits && (!following || workFailed)) $("worksearch-error").textContent = "";
    workFailed = workFailed && waits;
  } catch (err) {
    if (!following) {
      $("worksearch-error").textContent = err.message;
      workFailed = true;
    }
  }
  // While the rule is being looked up, look again now and then, until it's done or you've moved to another tab.
  clearTimeout(workWatch);
  const running = workData && workData.research.state === "running";
  if (waits || running) {
    workWatch = setTimeout(() => { if (!$("view-worksearch").hidden) workRead(following && !running ? watching : true); }, 8000);
  }
}

// One read at a time: a change's own waits for one asked for before it, whose answer hasn't the change in it.
async function workRead(watching) {
  while (workReading) await workReading;
  workReading = readWorkSearch(watching);
  try {
    await workReading;
  } finally {
    workReading = null;
  }
}

async function loadWorkSearch() {
  await workRead(false);
}

// The tab left open reads the record again whenever the page reads its state: after a change to a job in its panel, each
// minute, so past midnight too, and when you come back to the window.
function workFollow() {
  if (!$("view-worksearch").hidden && workData && !workOwn) workRead("record");
}

// What's typed in its two forms stays as they're drawn again, as when you come back to the tab or while a rule is looked
// up (#783). An activity you're changing has its own, so it isn't mixed up with one you're logging.
const workLogKey = () => (workEditing ? `work-log-${workEditing}` : "work-log");
function forgetForm(id) {
  drafts.delete(id);
  draftBases.delete(id);
}

// The rule's version as the edit of it began, so one saved elsewhere since isn't silently replaced.
let workRuleFrom = null;

// After a change on the tab, the tab and the rest of the page, since the rail's count and To do's items read the rule
// and the log too.
async function workSearchChanged() {
  workOwn += 1;
  try {
    await Promise.all([loadWorkSearch(), refresh()]);
  } finally {
    workOwn -= 1;
  }
}

const activities = (n) => `${n} ${n === 1 ? "activity" : "activities"}`;
// Every activity a week shows: those counted, and those from before a claim that began in it.
const weekItems = (w) => [...w.before_claim, ...w.activities];
const weekRange = (w) => `${dayName(w.start)} to ${dayName(w.end)}`;

// How a week stands, as a few words: "3 of 5 activities, 1 of 2 with employers, 0 of 1 not with employers". Past what
// the rule asks, "6 of 5" would read as a mistake, so it says "6 activities (5 needed)", as worksearch.week_line does.
function weekLine(w) {
  // Without the first day of a claim, a week is a count: "3 of 3" would call it met, which no week is yet (#553).
  if (!w.judged) return activities(w.count);
  const part = (count, needed, what) => (count > needed ? `${count} ${what} (${needed} needed)` : `${count} of ${needed} ${what}`);
  const done = !w.needed ? activities(w.count) : w.count > w.needed ? `${activities(w.count)} (${w.needed} needed)` : `${w.count} of ${activities(w.needed)}`;
  return done + (w.contacts_needed ? `, ${part(w.contacts, w.contacts_needed, "with employers")}` : "")
    + (w.others_needed ? `, ${part(w.others, w.others_needed, "not with employers")}` : "");
}

// How the rule splits the week's activities: ", 2 of them with employers and 1 not".
function ruleMix(contacts, others) {
  if (contacts && others) return `, ${contacts} of them with employers and ${others} not`;
  if (contacts) return `, ${contacts} of them with employers`;
  return others ? `, ${others} of them not with an employer` : "";
}

function weekPill(w) {
  if (w.current && !w.judged) return pill("info", "This week");
  if (w.current) return pill(w.met ? "good" : "info", w.met ? "Met" : "This week", w.met ? "This week meets the rule already" : `${plural(w.days_left, "day")} left`);
  if (!w.judged) return null;  // Not until the first day of your claim is set.
  return w.met ? pill("good", "Met") : pill("warn", "Short", "Short of what the rule asks. If you did more, log it.");
}

// Until the first day of a claim is set and its week has come, a week is counted but not held to the rule (#553): nothing says how many more
// it needs or that today is its last day, since it may be a week no one claimed, or the search may have no claim at all.
function workTiles(data) {
  const w = data.weeks[0];
  const judged = w.judged;
  const tile = (value, label, sub) => h("div", { class: "kpi" },
    h("span", { class: "value" }, value), h("span", { class: "label" }, label), h("span", { class: "sub" }, sub));
  const early = data.totals.before_claim;
  const unjudged = !w.needed ? "No weekly number set" : data.rule.claim_start ? "Held to the rule once your claim begins" : "Held to the rule once your claim's first day is set";
  return h("div", { class: "info-tiles" },
    tile(judged ? `${w.count} / ${w.needed}` : String(w.count), "Activities this week",
      judged ? (w.short ? `${w.short} more to meet the rule` : w.met ? "Meets the rule" : "Enough, but not of the kinds it asks") : unjudged),
    tile(judged && w.contacts_needed ? `${w.contacts} / ${w.contacts_needed}` : String(w.contacts), "With employers", "Applications, contacts and interviews"),
    judged && w.others_needed ? tile(`${w.others} / ${w.others_needed}`, "Not with employers", "Workshops, tests, posts and the like") : null,
    judged ? tile(dayName(w.end), "Week ends", w.days_left ? `${plural(w.days_left, "day")} left after today` : "Today is the last day") : null,
    tile(String(data.totals.activities), "On record", (data.rule.per_week && data.claim_began
      ? `${plural(data.totals.met, "past week")} met, ${data.totals.short} short` : "In the weeks below") + (early ? `, and ${early} from before your claim` : "")));
}

// Jobs moved to Interviewing with no round on record. An interview counts on its round's day, so these count nothing
// until the round is added, which beats counting the day the button was pressed, in what may be the wrong week.
function workUndated(data) {
  const jobs = data.undated || [];
  if (!jobs.length) return null;
  return h("div", { class: "callout", id: "work-undated" },
    h("p", {}, jobs.length === 1 ? "An interview with no day on record isn't counted yet." : `${jobs.length} interviews with no day on record aren't counted yet.`,
      " An interview counts on its round's day, once that day has come. Add the round on the job, or log the interview below if you'd rather."),
    h("ul", {}, jobs.map((job) => h("li", {},
      h("button", { class: "linkish", type: "button", title: "Open the job to add its round", onclick: () => openJob(job.job_id) }, `Job ${job.job_id}`),
      ` ${job.employer}${job.position ? `, ${job.position}` : ""}`))));
}

// Rounds set for after the job was rejected or withdrawn or an offer taken, booked by then, so most likely never held (#766).
function workCalledOff(data) {
  const rounds = data.called_off || [];
  if (!rounds.length) return null;
  return h("div", { class: "callout", id: "work-called-off" },
    h("p", {}, `${rounds.length === 1 ? "A round set for after its job closed isn't" : `${rounds.length} rounds set for after their jobs closed aren't`} counted. `
      + "If one was held, take it off the job and add it again."),
    h("ul", {}, rounds.map((round) => h("li", {},
      h("button", { class: "linkish", type: "button", title: "Open the job this round is on", onclick: () => openJob(round.job_id) }, `Job ${round.job_id}`),
      ` ${dayName(round.day)}: ${round.employer}${round.position ? `, ${round.position}` : ""}`))));
}

// Takes an activity off the record, with Undo at the top of the tab.
const workTakeOff = (item, data, title) => h("button", { class: "btn small", type: "button", disabled: !data.editable, title, onclick: async () => {
  try {
    await api("/api/work-search/remove", { id: item.id });
    forgetForm(`work-log-${item.id}`);
    if (workEditing === item.id) workEditing = null;
    workRemoved = item;
    await workSearchChanged();
  } catch (err) {
    $("worksearch-error").textContent = err.message;
  }
} }, "Take off");

// Applications to one posting, tracked as two jobs, so counted twice (#866). Only you know whether you applied twice, and
// what you say settles every count, as it does on To do (#942).
function workTwice(data) {
  const pairs = data.twice || [];
  if (!pairs.length) return null;
  return h("div", { class: "callout", id: "work-twice" }, h("strong", {}, "Recorded twice"),
    pairs.map((pair) => h("div", { class: "work-pair" }, h("p", {}, pair.said, pair.why ? ` ${pair.why}` : ""),
      h("div", { class: "row" }, data.editable ? twiceButtons(pair.jobs, pair.can_join, "btn small") : null,
        pair.jobs.map((id) => h("button", { class: "linkish", type: "button", onclick: () => openJob(id) }, `Open job ${id}`))))));
}

// The rule the weeks are counted against, as you can set it by hand.
function workRulePanel(data) {
  const r = data.rule;
  const saved = r.per_week !== null && Boolean(r.claim_start);
  const fold = (open) => {
    workRuleOpen = open;
    renderWorkSearch();
    (open ? $("work-rule-panel").querySelector("select:enabled, button:enabled") : $("work-rule-change"))?.focus();
  };
  // Open while a lookup runs, and after it for what it found.
  const looking = data.research.state === "running";
  if (looking) workRuleOpen = true;
  if (saved && !workRuleOpen && !drafts.has("work-rule")) return workRuleLine(data, () => fold(true));
  const off = !data.editable;
  const error = h("p", { class: "error", role: "alert" });
  const number = (value, label) => h("input", { type: "number", min: "0", max: "30", step: "1", inputmode: "numeric", value: value ?? "", disabled: off, "aria-label": label });
  const state = h("select", { disabled: off, "aria-label": "State" },
    h("option", { value: "" }, "Not set"), data.states.map((name) => h("option", { value: name, selected: name === r.state }, name)));
  const perWeek = number(r.per_week, "Activities a week");
  const contacts = number(r.employer_contacts || null, "Contacts with employers a week");
  const others = number(r.other_activities || null, "Activities not with employers a week");
  const starts = h("select", { disabled: off, "aria-label": "The week starts on" },
    data.weekdays.map((day) => h("option", { value: day, selected: day === r.week_starts }, capitalized(day))));
  const claim = h("input", { type: "date", value: r.claim_start || "", disabled: off, "aria-label": "The first day of your claim" });
  dayDone(claim);
  const field = (label, input, hint) => h("label", { class: "work-field" }, h("span", { class: "work-label" }, label), input, hint ? h("span", { class: "muted hint" }, hint) : null);
  const boxes = { state, perWeek, contacts, others, starts, claim };
  const save = h("button", { class: "btn primary", type: "button", disabled: off, title: off ? "The demo can't save the rule" : null, onclick: async () => {
    save.disabled = true;
    error.textContent = "";
    const whole = (input) => (input.value.trim() === "" ? "" : Number(input.value));
    try {
      const rule = { state: state.value, per_week: whole(perWeek), employer_contacts: whole(contacts), other_activities: whole(others),
        week_starts: starts.value, claim_start: claim.value };
      await pressOnce("work-rule", rule, async () => {
        // What's typed since began from the rule as this save left it.
        workRuleFrom = (await saveDrafts("work-rule", Object.keys(boxes), () => api("/api/work-search/rule", { version: workRuleFrom, ...rule }))).version;
        workRuleOpen = false;
        await workSearchChanged();
      });
      if (!drafts.has("work-rule")) $("work-rule-change")?.focus();
    } catch (err) {
      save.disabled = false;
      if (err.status !== 409) {
        error.textContent = err.message;
        return;
      }
      // Changed elsewhere since: the rule as it is now is drawn over what you typed, which a second save would put in.
      workRuleFrom = null;
      await workSearchChanged();
      $("worksearch-error").textContent = "Your state's rule was changed somewhere else, so nothing was saved. The rule as it is now is shown, with what you typed still in the boxes. Save again to use yours, or Cancel to keep it.";
      $("worksearch-error").scrollIntoView({ block: "nearest" });
    }
  } }, "Save the rule");
  keepForm("work-rule", boxes);
  const typed = drafts.has("work-rule");
  if (saved && !workRuleOpen && !typed) return workRuleLine(data, () => fold(true)); // Saved as typed since, elsewhere.
  if (workRuleFrom === null || !typed) workRuleFrom = data.version;
  const from = { home: "from home under Where you'll work", market: "from the area under Where you'll work", work_search: "" }[r.state_from] || "";
  const source = r.source && safeHref(r.source);
  return h("div", { class: "panel", id: "work-rule-panel" },
    h("h2", {}, "Your state's rule"),
    r.per_week === null
      ? h("p", {}, "No weekly number is set yet, so the weeks below aren't counted against one. Set it here, or look up your state's with Claude.")
      : h("p", {}, h("strong", {}, `${activities(r.per_week)} a week`), ruleMix(r.employer_contacts, r.other_activities),
        `, in weeks that start on ${capitalized(r.week_starts)}`, r.state ? ` in ${r.state}` : "", ".",
        source ? [" From ", h("a", { href: source, target: "_blank", rel: "noopener noreferrer" }, "the state's page"),
          r.checked ? `, looked up ${shortDate(r.checked)}` : "", "."] : ""),
    workFoundElse(data),
    h("p", { class: "muted" }, data.claim_began ? `Counting from the first day of your claim, ${shortDate(r.claim_start)}.`
      : r.claim_start ? `Your claim begins ${shortDate(r.claim_start)}. No week before it is held to the rule.`
      : "Set the first day of your claim, and the weeks are counted from it, with a to-do item when one is running short."),
    h("div", { class: "work-form" },
      field("State", state, from ? `Now ${r.state}, ${from}` : null),
      field("Activities a week", perWeek),
      field("With employers", contacts, "How many must be contacts with employers. Blank if none in particular."),
      field("Not with employers", others, "How many must be something else, such as a workshop or a skills test. Blank if the rest can be anything."),
      field("Week starts on", starts),
      field("First day of your claim", claim)),
    h("div", { class: "part-actions" }, save, (saved && !looking) || typed ? h("button", { class: "btn", type: "button", onclick: () => { forgetForm("work-rule"); fold(false); } }, "Cancel") : null), error,
    workResearch(data));
}

// The same rule on one line, so what you use each week comes first.
function workRuleLine(data, change) {
  const r = data.rule;
  const ends = data.weekdays[(data.weekdays.indexOf(r.week_starts) + 6) % 7];
  return h("section", { class: "panel", "aria-label": "Your state's rule" }, h("p", { id: "work-rule-line" },
    h("strong", {}, `${activities(r.per_week)} a week`), ruleMix(r.employer_contacts, r.other_activities),
    `, ${capitalized(r.week_starts)} to ${capitalized(ends)}${r.state ? `, ${r.state}` : ""}. Claim ${data.claim_began ? "began" : "begins"} ${shortDate(r.claim_start)}. `,
    h("button", { id: "work-rule-change", class: "linkish", type: "button", "aria-label": "Change your state's rule", onclick: change }, "Change")), workFoundElse(data));
}

// What the last lookup found where it isn't the rule set, folded or open, until the two agree (#943).
const workFoundElse = (data) => (data.found_else ? h("p", { id: "work-rule-else" }, data.found_else) : null);

// Claude's lookup of the rule, with every point linked to the page it came from.
function workResearch(data) {
  const o = data.research;
  const running = o.state === "running";
  const report = o.report;
  const wanted = data.rule.state;
  const error = h("p", { class: "error", role: "alert" });
  const start = h("button", { class: "btn", type: "button", disabled: running || !wanted || inDemo(), title: inDemo() ? DEMO_NO_RUNS : !wanted ? "Pick your state first" : null,
    onclick: async () => {
      start.disabled = true;
      try {
        await api("/api/work-search/research", { state: wanted });
        await workSearchChanged();
      } catch (err) {
        error.textContent = err.message;
        start.disabled = false;
      }
    } }, running ? "Looking up…" : `Look up ${wanted || "your state"}'s rule with Claude`);
  let line;
  if (running) line = `Searching the web for ${o.for}'s rule, started ${ago(o.started_at)}. This takes a few minutes.`;
  else if (o.state === "failed") line = h("span", { class: "alert" }, `The last try didn't finish: ${o.detail}${report ? " What's below is from the one before it." : ""}`);
  else if (report) line = `Looked up for ${report.state} ${ago(report.generated_at)}. Open the sources before you rely on it.`;
  else line = `Claude reads your state's unemployment pages and brings back the weekly rule, with every point linked to its source. It uses your Claude plan for a few minutes, and is told only the state's name. ${spendShort("worksearch")}`;
  if (!running && !report && o.state !== "failed") line = [line, " ", sendsLine("worksearch")];
  const sources = report ? new Map(report.sources.map((s) => [s.n, s])) : new Map();
  const cite = (n) => {
    const source = sources.get(n);
    const href = source && safeHref(source.url);
    return href ? h("a", { class: "cite", href, target: "_blank", rel: "noopener noreferrer", title: source.title }, `[${n}]`) : null;
  };
  const found = report && report.rule;
  const use = found && found.sources.length ? h("button", { class: "btn primary", type: "button", disabled: !data.editable, onclick: async () => {
    use.disabled = true;
    try {
      // As worksearch.use_found has it: what the lookup couldn't tell isn't sent, so yours stays, and with no number a week
      // no source is named.
      const told = { per_week: "perWeek", employer_contacts: "contacts", other_activities: "others", week_starts: "starts" };
      const gives = Object.keys(told).filter((key) => found[key] !== null && found[key] !== undefined);
      const rule = { version: data.version, state: report.state };
      for (const key of gives) rule[key] = key === "per_week" ? found[key] : found[key] || "";
      if (gives.includes("per_week")) {
        const first = sources.get(found.sources[0]);
        Object.assign(rule, { source: first ? first.url : "", checked: localDay(toDate(report.generated_at)) });  // The day here.
      }
      await api("/api/work-search/rule", rule);
      // The first day of your claim is yours to set, so one you've typed stays to be saved, and so does what wasn't told.
      forgetDraft("work-rule", ["state", ...gives.map((key) => told[key])]);
      workRuleFrom = null;
      await workSearchChanged();
    } catch (err) {
      error.textContent = err.message;
      use.disabled = false;
    }
  } }, "Use this rule") : null;
  const ruleLine = found && found.sources.length ? h("p", { class: "work-found" },
    h("strong", {}, found.per_week === null ? "No set number a week" : `${activities(found.per_week)} a week`),
    ruleMix(found.employer_contacts, found.other_activities),
    found.week_starts ? `, weeks starting ${capitalized(found.week_starts)}` : "", ". ", found.sources.map(cite), " ", use, data.found_stays ? ` ${data.found_stays}` : "")
    : report ? h("p", { class: "muted" }, "No weekly number came with a source Claude had opened, so none was kept. The points below may say why.") : null;
  return h("div", { class: "outlook" },
    h("h3", { class: "info-heading" }, "Look it up"),
    h("div", { class: "outlook-head" }, start, h("span", { class: "muted" }, line)),
    error,
    report ? [
      ruleLine,
      report.sections.map((section) => [h("h4", {}, section.heading),
        h("ul", {}, section.points.map((point) => h("li", {}, point.text, " ", point.sources.map(cite))))]),
      h("details", { class: "outlook-sources" }, h("summary", {}, `Sources (${report.sources.length})`),
        h("ol", {}, report.sources.map((s) => h("li", { value: String(s.n) },
          safeHref(s.url) ? h("a", { href: safeHref(s.url), target: "_blank", rel: "noopener noreferrer" }, s.title) : s.title,
          [s.publisher, s.date].filter(Boolean).length ? h("span", { class: "muted" }, ` · ${[s.publisher, s.date].filter(Boolean).join(", ")}`) : null)))),
      h("p", { class: "info-note" }, "Written by Claude from a web search. Pyrite kept only what cites a page that search came across. It can't tell whether a page says what a point claims, and rules change, so check the state's own page, and ask the state if anything is unclear."),
    ] : null);
}

// Log an activity Pyrite can't see, or change one you logged.
function workLogPanel(data) {
  const off = !data.editable;
  // One the weeks no longer list, as one from before a claim's new first day, stays open with what you typed.
  const editing = workEditing && (data.weeks.flatMap(weekItems).find((a) => a.id === workEditing) || workChanging);
  const item = editing || { day: localToday(), kind: "application", employer: "", position: "", method: "", contact: "", result: "", note: "" };
  const error = h("p", { class: "error", role: "alert" });
  const said = h("p", { class: "muted", "aria-live": "polite" });
  const text = (value, label, max, attrs = {}) => h("input", { type: "text", value, maxlength: String(max), disabled: off, "aria-label": label, ...attrs });
  const day = dayDone(h("input", { type: "date", value: item.day, disabled: off, "aria-label": "When" }), !editing);
  const kind = h("select", { disabled: off, "aria-label": "What you did" },
    data.kinds.map((k) => h("option", { value: k.id, selected: k.id === item.kind }, k.label)));
  const employer = text(item.employer, "Employer or event", 150);
  const position = text(item.position, "Position", 150);
  const method = text(item.method, "How", 40, { list: "work-methods" });
  const contact = text(item.contact, "Contact", 300, { placeholder: "A name, an address, a phone number or a link" });
  const result = text(item.result, "Result", 200, { placeholder: "e.g. Waiting to hear" });
  const note = h("textarea", { rows: "2", maxlength: "1000", disabled: off, "aria-label": "Notes" }, item.note);
  const key = editing ? workLogKey() : "work-log";
  const boxes = { day, kind, employer, position, method, contact, result, note };
  keepForm(key, boxes);
  const field = (label, input) => h("label", { class: "work-field" }, h("span", { class: "work-label" }, label), input);
  const submit = h("button", { class: "btn primary", type: "submit", disabled: off, title: off ? "The demo can't log activities" : null }, editing ? "Save changes" : "Log it");
  const save = async (e) => {
    e.preventDefault();
    submit.disabled = true;
    error.textContent = "";
    try {
      const item = { id: editing ? editing.id : null, day: day.value, kind: kind.value, employer: employer.value, position: position.value,
        method: method.value, contact: contact.value, result: result.value, note: note.value };
      const answer = await pressOnce(key, item, async () => {
        const logged = await saveDrafts(key, Object.keys(boxes), () => api("/api/work-search/log", item));
        // It stays open on what you've typed since, for that activity or the next.
        if (workLogKey() === key && !drafts.has(key)) workEditing = null;
        await workSearchChanged();
        return logged;
      });
      if (form.isConnected) {  // It's saved, but the list couldn't be read again, which says so above.
        renderWorkSearch();
        $("worksearch-error").textContent += " What you just saved is on the record, though it isn't shown yet.";
      }
      if (answer.note) $("worksearch-error").textContent = answer.note;
    } catch (err) {
      error.textContent = err.message;
      submit.disabled = false;
    }
  };
  // A listener, not an onsubmit attribute: h() turns only onclick into one, and the page's policy blocks inline handlers.
  const form = h("form", { class: "work-log" },
  h("datalist", { id: "work-methods" }, data.methods.map((m) => h("option", { value: m }))),
  h("div", { class: "work-form" }, field("When", day), field("What you did", kind), field("Employer or event", employer),
    field("Position", position), field("How", method), field("Contact", contact), field("Result", result)),
  field("Notes", note),
  h("div", { class: "part-actions" }, submit, editing ? h("button", { class: "btn", type: "button", onclick: () => { forgetForm(key); workEditing = null; renderWorkSearch(); } }, "Cancel") : null),
  error, said);
  form.addEventListener("submit", save);
  return h("div", { class: "panel", id: "work-log-panel" },
    h("h2", {}, editing ? "Change an activity" : "Log an activity"),
    h("p", { class: "muted" }, "For what Pyrite can't see: an application made in person or on a site it doesn't watch, a call to an employer, a skills test, a job fair, a workshop at a job center, a post on a professional site. Applications you mark I applied, notes you log with Reached out and interview rounds, once their day has come, count by themselves."),
    form);
}

function workRow(item, data) {
  const off = !data.editable;
  const small = (label, onclick, title) => h("button", { class: "btn small", type: "button", disabled: off, title, onclick }, label);
  const takeOff = (title) => workTakeOff(item, data, title);
  const job = item.source === "pyrite"
    ? h("button", { class: "linkish", type: "button", title: "Open the job this comes from", onclick: () => openJob(item.job_id) }, `Job ${item.job_id}`)
    : null;
  // One of Pyrite's own comes from its job, and the job is the place to put a status right. Take off is for what
  // the job can't undo, such as an application marked sent by mistake.
  const from = job
    ? (off ? job : h("span", { class: "row-actions-inline" }, job,
      takeOff("Take it off the record, such as an application marked sent by mistake. The job stays as it is. You can put it back")))
    : off ? h("span", { class: "muted", title: "Logged on this tab" }, "You")
    : h("span", { class: "row-actions-inline" },
      small("Change", () => {
        if (workEditing && workEditing !== item.id && drafts.has(workLogKey())) {
          if (!window.confirm("Change this one instead? What you typed for the other activity and haven't saved will be lost.")) return;
          forgetForm(workLogKey());
        }
        workEditing = item.id;
        workChanging = item;
        renderWorkSearch();
        $("work-log-panel").scrollIntoView({ block: "start" });
      }),
      takeOff("Take it off the record. You can put it back"));
  const link = safeHref(item.contact);
  return h("tr", { "data-key": item.id },
    h("td", { class: "nowrap" }, dayName(item.day)),
    h("td", {}, item.label, item.with_employer ? null : h("span", { class: "muted", title: "Not a contact with an employer" }, " ·")),
    h("td", {}, clamped(item.employer)),
    h("td", {}, clamped(item.position)),
    h("td", {}, item.method),
    h("td", {}, link ? h("a", { href: link, target: "_blank", rel: "noopener noreferrer", title: link }, "Posting") : clamped(item.contact)),
    h("td", {}, item.result, item.note ? h("span", { class: "muted", title: item.note }, item.result ? " · note" : "Note") : null),
    h("td", { class: "nowrap" }, from));
}

function workWeek(week, data) {
  const key = week.start;
  const open = workOpen.has(key) || (!workOpen.size && week.current) || Boolean(workEditing && weekItems(week).some((a) => a.id === workEditing));
  const early = week.before_claim.length > 0;
  const table = (items) => h("div", { class: "table-wrap" }, h("table", { class: "grid" },
    h("thead", {}, h("tr", {}, ["When", "Activity", "Employer or event", "Position", "How", "Contact", "Result", "From"].map((c) => h("th", {}, c)))),
    h("tbody", {}, items.map((item) => workRow(item, data)))));
  const root = h("details", { class: "panel work-week", open },
    h("summary", {}, h("span", { class: "industry-name" }, weekRange(week)), h("span", { class: "muted" }, weekLine(week)), weekPill(week)),
    week.activities.length ? table(week.activities)
      : h("p", { class: "muted" }, early ? "Nothing counted this week." : week.current ? "Nothing yet this week." : "Nothing on record this week."),
    early ? [h("p", { class: "muted" }, `Not counted, from before the first day of your claim, ${shortDate(data.rule.claim_start)}:`), table(week.before_claim)] : null);
  root.addEventListener("toggle", () => { if (root.open) workOpen.add(key); else workOpen.delete(key); });
  return root;
}

// Work search switched off (#553), as a new workspace starts: what it's for and where to turn it on. Nothing logged was
// deleted, so it's all here again once it's on.
function workOff() {
  return h("div", { class: "settings-intro" },
    h("p", {}, "Work search is off. It keeps the weekly record most states ask of people claiming unemployment benefits, and counts each week against the state's rule."),
    h("p", { class: "muted" }, "If you're claiming, turn it on in Settings. Anything logged before it was switched off is kept."),
    h("button", { class: "btn primary", type: "button", onclick: () => showTab("settings/work_search") }, "Open Settings › Work search"));
}

function renderWorkSearch() {
  const data = workData;
  if (data.on === false) return fill($("worksearch-view"), workOff());
  const had = document.activeElement && document.activeElement.closest("#worksearch-view .work-field") ? document.activeElement : null;
  const caret = had && had.matches("input[type=text], textarea") ? [had.selectionStart, had.selectionEnd] : null;
  const undo = workRemoved ? h("p", { class: "info-note" }, `Took off “${workRemoved.label}” on ${dayName(workRemoved.day)}. `,
    h("button", { class: "btn small", type: "button", onclick: async () => {
      try {
        await api("/api/work-search/remove", { id: workRemoved.id, undo: true });
        workRemoved = null;
        await workSearchChanged();
      } catch (err) {
        $("worksearch-error").textContent = err.message;
      }
    } }, "Undo")) : null;
  fill($("worksearch-view"),
    h("div", { class: "settings-intro" },
      h("p", { class: "muted" }, "Pyrite counts what it already knows and you log the rest. It never files anything with the state."),
      h("a", { class: "btn", href: "/api/work-search.csv", download: "" }, "Save as a spreadsheet")),
    undo,
    workTiles(data),
    workTwice(data),
    workUndated(data),
    workCalledOff(data),
    workRulePanel(data),
    workLogPanel(data),
    // One week alone is the one your claim begins in, a day still to come or not.
    h("h3", { class: "info-heading" }, data.claim_began || data.weeks.length === 1 ? "Each week of your claim" : "The last few weeks"),
    data.weeks.map((week) => workWeek(week, data)));
  // Drawn again while you're typing, you go on where you were.
  const same = had && $("worksearch-view").querySelector(`${had.tagName.toLowerCase()}[aria-label="${CSS.escape(had.getAttribute("aria-label"))}"]`);
  if (same) {
    same.focus({ preventScroll: true });
    if (caret) same.setSelectionRange(...caret);
  }
}
