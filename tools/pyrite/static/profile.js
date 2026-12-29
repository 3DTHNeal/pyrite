"use strict";
// The Profile tab: everything Pyrite knows about you and your search, in one place. The hub lists each section with
// its state, what needs you, and every save with the copy it replaced. Each section's editor is its own file in
// /static/profile/, which registers itself with profileStep(). Sections set on the Settings tab point there.
//
// While a new workspace is set up, the same sections are the guided setup: the hub says how far it has got, the rail
// shows it, and each section's footer moves on to the next one.
//
// The server decides what a save may change and which changes need a code. This file only carries the page's edits.
// Loads before app.js, so it uses app.js's helpers (h, fill, api, codePrompt, pill, toast) only once the page is up.

const profileSteps = {};

// A section's editor. def.render(ctx) returns { main, aside } as DOM nodes, aside optional. ctx.data is the profile as
// the server read it, ctx.step that section's entry in the server's list, and ctx.editable is false in the demo.
// ctx.change(changes, count, extra) reports the edited files as { key: whole new text } and how many edits that is, which
// the footer shows and saves; a count of 0 means nothing to save. `extra` goes with the save, such as which gaps it
// answers. After a save or Discard the section is drawn again.
// ctx.memo is the section's own object for its form: it lasts while there are unsaved edits, so drawing the section
// again keeps them, and starts empty after a save or Discard.
// def.readOnly marks a section that only shows what it finds, such as Tools check, so its footer has no Save.
function profileStep(id, def) {
  profileSteps[id] = def;
}

let profileMemo = { step: "" };
// The lines to add as facts when Achievements next opens, as a blocked draft's "Add it to your fact bank" asks (#569):
// each the job's blocked_lines entry, with the section it fits and the facts it disagrees with (#585).
let profileFactsToAdd = [];
// The job they came from and the view it was opened over, as { job, tab }, so the save goes back there (#629).
let profileFactsFrom = null;
// Asks before a save, where the open section has something to ask, and says whether to go on.
let profileSaveAsks = () => true;
// Goes to what a refused save needs, where the open section knows where that is, and says whether it did.
let profileRefused = () => false;
let profileRefusal = null; // Why the latest edits were refused, which the footer says too, since the review may be off the screen (#841).

// For a section with boxes that make one thing between them, such as the achievement builder, whose text is no edit until
// a button adds it (#887). `has()` says whether there's any, `what` names it and `go()` puts you in it. It counts as
// unsaved, so leaving asks. A save asks first, and one with nothing else to save says what to do.
function profilePartway(has, what, go) {
  const asks = profileSaveAsks;
  profileHolding = has;
  profileSaveAsks = () => {
    if (!has() || window.confirm(`${what} isn't added yet, so saving now would lose it. Save without it?`)) return asks();
    go();
    return false;
  };
  profileRefused = () => {
    // Where the preview was refused, as when the file changed elsewhere, that's what stops it, and it's said there.
    if (!has() || $("profile-view").querySelector(".profile-review [role=alert]")) return false;
    toast(`${what} isn't added yet. Add it, or clear it, then save.`);
    go();
    return true;
  };
}

// Reads the profile again from the files, for a section a change elsewhere has left behind. What was typed can't be put
// on the newer version safely, so it asks before that goes (#887).
function profileReload() {
  if ((profilePending || profileTyping()) && !window.confirm("Reload this section? What you typed here and haven't saved will be lost, "
    + "so copy anything you want to keep first.")) return;
  profilePending = null;
  loadProfile();
}

// Sends a section's form to the server, which works out the files as a save would leave them. Returns send(edits),
// which waits for typing to pause; `show(result, error)` gets each answer, and only the latest one counts.
// What a save sends is the latest answer, so profileSettled() waits for the answer to the latest edits first, and says
// whether it came: an edit typed just before Save would otherwise be left out, and its answer would come after the
// save, out of date. Each drawing of a section is a generation of its own, so the answer to a drafter from one drawn
// before, as after Discard or leaving the section, changes nothing.
let profileGeneration = 0;
let profileSettling = null; // Sends the waiting edits at once; resolves true once their answer is in, false if it failed.
let profileDrafting = () => false; // Whether the open section has edits whose answer isn't in yet, or was a refusal.
let profileHolding = () => false; // Whether it's holding back an edit you're partway through.
let profileSending = null; // While a save is on its way, a promise of its being over. The section stays open to edit.
let profileEdits = () => ""; // The open section's latest edits, as text, to tell whether any came after a save's press.
let profileRedraft = () => {}; // Works out again what the section's form would write.
let profileFormData = null; // What the open section's form was made from, which profileData can have moved on from.
let profileStays = () => ""; // Why Save and continue should stay on the open section once it has saved, or "" to go on.
let profileLanded = () => {}; // What the open section does once its save is on file and its form stays on show.
let profileAddBoxes = []; // The boxes on show that add to a list, as profileAdder() makes them.
// The same, or text left in a box that adds to a list, which counts as an edit from the first letter.
const profileTyping = () => profileDrafting() || profileHolding() || profileAddBoxes.some((each) => each.waiting() || each.stuck());
// True while a section draws itself. What it sends then is how it opened, not an edit: some sections ask for a preview
// of themselves as they open, and leaving before that answer comes isn't leaving anything unsaved.
let profileOpening = false;
const profileSettled = () => {
  profileAddLeft();
  return profileSettling ? profileSettling() : Promise.resolve(!profileDrafting());
};

function profileDrafter(ctx, show) {
  const generation = profileGeneration;
  const current = () => generation === profileGeneration;
  let timer = null;
  let sent = 0;
  let refused = false; // Whether the latest edits were refused, so moving on would lose them without a word (#690).
  let waiting = false; // Whether there are edits not sent yet, while the pause after typing runs.
  let latest;
  let opening; // The edits sent as the section opened, as text: the same edits again aren't a change.
  let done = null; // Resolves the promise profileSettled() hands out, once the latest edits have their answer.
  let settled = null;
  let turn = 0;
  const draft = async () => {
    // Worked out during a save, it would be against the files as they were before it. So it waits, with what you type meanwhile.
    const mineToSend = ++turn;
    while (profileSending) await profileSending;
    if (mineToSend !== turn) return;
    if (!current()) {
      if (done) done(false);
      return;
    }
    const edits = latest;
    waiting = false;
    const mine = ++sent;
    let good = false;
    try {
      const result = await api("/api/profile/draft", { step: ctx.step.id, edits, based_on: ctx.data.versions,
        ...(ctx.memo.saved ? { saved: { versions: ctx.memo.saved.versions, count: ctx.memo.saved.count } } : {}) });
      good = true;
      if (mine !== sent || !current()) return;
      profileRefusal = null;
      ctx.change(result.changes, result.count);
      show(result, null);
    } catch (err) {
      if (mine !== sent || !current()) return;
      profileRefusal = err;
      ctx.change({}, 0);
      show(null, err);
    } finally {
      if (mine === sent && !waiting && done) {
        refused = !good;
        done(good);
        done = settled = null;
        if (profileSettling === settle) profileSettling = null;
        // The footer was drawn while this answer was awaited, so it showed Discard and Save. With nothing left
        // waiting, it's drawn again: Skip for now or Continue when there's nothing to save. After a refusal the edits
        // still count as unsaved, so it keeps Save, and a press doesn't move on and leave them behind without a word.
        if (current() && ctx.typing) ctx.typing();
      }
    }
  };
  const settle = () => {
    if (waiting) { clearTimeout(timer); draft(); }
    return settled || Promise.resolve(true);
  };
  const send = (edits, now) => {
    if (!current()) return;
    clearTimeout(timer);
    latest = edits;
    profileEdits = () => JSON.stringify(latest);
    profileRedraft = () => send(latest, true);
    // A section drawn again with edits not saved opens with them, so they're still edits if its first answer refuses them.
    if (profileOpening) opening = profilePending ? null : JSON.stringify(edits);
    waiting = true;
    if (!settled) settled = new Promise((resolve) => { done = resolve; });
    profileSettling = settle;
    profileDrafting = () => current() && (Boolean(settled) || refused) && JSON.stringify(latest) !== opening;
    timer = setTimeout(draft, now ? 0 : 250);
    if (ctx.typing) ctx.typing();
  };
  return send;
}

// Runs `work`, which saves the open section, and then `then` with its answer, with nothing worked out in between.
async function profileWhileSaving(work, then) {
  let over;
  const sending = new Promise((resolve) => { over = resolve; });
  profileSending = sending;
  try {
    let answer;
    try {
      answer = await work();
    } finally {
      profileSending = null;
    }
    await then(answer);
  } finally {
    over();
  }
}

// What the open section holds that isn't in the files: its edits, and what's in boxes that aren't edits yet.
const profileHeld = () => JSON.stringify([profileEdits(), ...profileAddBoxes.map((each) => each.text()), ...profileTexts().map((area) => area.value)]);
const profileStrings = (held) => (typeof held === "string" ? [held] : held && typeof held === "object" ? Object.values(held).flatMap(profileStrings) : []);
// What you typed on Profile that isn't saved and may have no box on show: the open section's edits that its files don't
// have, what Interview me and Import facts hold, and your side of the gaps chat.
function profileWordsHeld() {
  const files = new Set([profileFormData, profileData].flatMap(profileStrings));
  const edits = profilePending || profileTyping() ? profileStrings([JSON.parse(profileEdits() || "null"), (profilePending || {}).extra]) : [];
  const memos = Object.values(profileFactMemos).filter((memo) => memo.asking || memo.unasked);
  const chat = gapChatHeld() ? [...gapChat.messages.filter((m) => m.from === "you").map((m) => m.text), gapChat.typed] : [];
  return [...edits.filter((text) => !files.has(text)), ...memos.flatMap((memo) => [memo.pasted || "", ...Object.values(memo.answers)]), ...chat];
}
// Whether that's more than it was at `held`, taken as a save was pressed. A file open as text isn't in that save at all.
const profileHeldSince = (held) => profileHeld() !== held || profileTexts().some((area) => area.value !== area.defaultValue);

// ---- A box that adds to a list ----
// Text left in one is added when you leave it, or save, as if you'd pressed its button: a first job title or a skill
// was lost without a word (#709). A pattern is never added that way, since it may be half typed: `whole(text)` says
// which text may be, and all of it may when it's left out.
let profilePressed = false; // Whether the mouse, or a finger, is down.
document.addEventListener("pointerdown", () => { profilePressed = true; }, true);
["pointerup", "pointercancel"].forEach((type) => document.addEventListener(type, () => { profilePressed = false; }, true));
// Adding moves the page, so with the mouse it waits for the press to land, and comes before what was pressed acts on it.
document.addEventListener("click", (e) => profileAddLeft(e.target), true);

// Whether text is words and not a pattern, for a box that takes either. "C++ intern" and "engineer (contract)" are words: a
// + or a bracket is a pattern's only beside another of its signs (#724).
const profilePlainWords = (text) => /[\p{L}\p{N}]/u.test(text) && !/[\\^$*?[\]{}|]|[.)]\+/.test(text);
// The same words as a pattern for a list that's matched as whole words, with \b at each end, which a + or a bracket at
// an end would never meet: what's past the last letter is looked for and not taken.
const profileWordsPattern = (text) => {
  if (!profilePlainWords(text) || !/[+()]/.test(text)) return text;
  const [, head, words, tail] = text.match(/^([^\p{L}\p{N}_]*)(.*?)([^\p{L}\p{N}_]*)$/u);
  const plain = (part) => part.replace(/[.+()]/g, "\\$&");
  return `${head && `(?<=${plain(head)})`}${plain(words)}${tail && `(?=${plain(tail)})`}`;
};
// Such a pattern as the words it was made from, and any other as it is.
const profilePatternWords = (pattern) => {
  const words = pattern.replace(/^\(\?<=((?:\\.|[^\\)])+)\)/, "$1").replace(/\(\?=((?:\\.|[^\\)])+)\)$/, "$1").replace(/\\([.+()])/g, "$1");
  return profileWordsPattern(words) === pattern ? words : pattern;
};

// Adds what's in every box but the one `target` is in.
function profileAddLeft(target) {
  profileAddBoxes = profileAddBoxes.filter((each) => each.box.isConnected);
  profileAddBoxes.filter((each) => !target || !each.box.contains(target)).forEach((each) => each.left());
}

// Whether a pattern left in its box keeps you here, which it says beside the box (#724).
function profilePatternLeft() {
  const left = profileAddBoxes.find((each) => each.stuck());
  if (left) left.show();
  return Boolean(left);
}

function profileAdder(ctx, label, button, add, { whole = () => true, attrs = {} } = {}) {
  const off = !ctx.editable;
  const field = h("input", { type: "text", placeholder: label, "aria-label": label, disabled: off, ...attrs });
  const put = () => {
    const value = field.value.trim();
    field.value = "";
    add(value);
  };
  const go = () => {
    if (!field.value.trim()) return;
    put();
    field.focus();
  };
  const box = h("div", { class: "profile-add" }, field, h("button", { class: "btn", type: "button", disabled: off, onclick: go }, button));
  const waiting = () => box.isConnected && Boolean(field.value.trim()) && whole(field.value.trim());
  const left = () => { if (waiting()) put(); };
  // What reads as a pattern isn't added by itself, so it would go with the page.
  const stuck = () => box.isConnected && Boolean(field.value.trim()) && !whole(field.value.trim());
  const show = () => {
    for (let fold = field.closest("details"); fold; fold = fold.parentElement.closest("details")) fold.open = true;
    if (lookOn) lookOpen(field);
    field.scrollIntoView({ block: "center" });
    field.focus({ preventScroll: true });
    toast(`“${field.value.trim()}” reads as a pattern, so it isn't added until you press ${button}. Press it, or clear the box.`);
  };
  field.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); go(); } });
  field.addEventListener("input", () => ctx.typing());
  box.addEventListener("focusout", () => {
    // Its button is still in the box, and so is the box when another window comes to the front.
    if (!profilePressed) setTimeout(() => { if (!box.contains(document.activeElement)) left(); });
  });
  profileAddBoxes.push({ box, waiting, left, stuck, show, text: () => (box.isConnected ? field.value.trim() : "") });
  return box;
}

// What a draft would do: why it can't, anything to know first, whether saving needs a code, and each file's diff.
function profileReview(result, err) {
  if (err) {
    return h("div", { class: "callout bad", role: "alert" }, h("b", {}, err.message),
      err.status === 409 ? h("p", {}, h("button", { class: "btn small", type: "button", onclick: profileReload }, "Reload")) : null);
  }
  if (!result || !result.count) return h("p", { class: "muted" }, "No changes yet. What you change is shown here before you save it.");
  return h("div", { class: "stack" },
    result.notes.length ? h("div", { class: "callout info" }, h("b", {}, "Before you save"),
      h("ul", {}, result.notes.map((note) => h("li", {}, withCode(note))))) : null,
    result.code.length ? h("div", { class: "callout" }, h("b", {}, "Saving asks for a code from this computer, because it will:"),
      h("ul", {}, result.code.map((change) => h("li", {}, change)))) : null,
    h("details", { class: "profile-changes" },
      h("summary", {}, `What changes in your files: ${result.diffs.map((d) => d.path.split("/").pop()).join(", ")}`),
      result.diffs.map((d) => h("div", {}, h("p", { class: "profile-file" }, d.path), profileDiff(d.lines, d.cut)))));
}

// A press that can't save says why in the review, which may be off the screen.
function profileShowRefusal() {
  if (profileRefused()) return;
  const why = $("profile-view").querySelector(".profile-review [role=alert]");
  if (why) why.scrollIntoView({ block: "center" });
}

// Fills a live region, unless it says so already: drawn again with every answer, it would be read out each time (#715).
function profileFillLive(el, ...children) {
  const next = h("div", {}, children);
  if (next.innerHTML !== el.innerHTML) el.replaceChildren(...next.childNodes);
}

// The same for the answer about something typed to try, which is said again for something else though the words match.
function profileFillTried(el, about, ...children) {
  if (el.dataset.about !== about) fill(el);
  el.dataset.about = about;
  profileFillLive(el, ...children);
}

// Draws a draft's review into `box`, keeping the file changes open if you had opened them.
function profileShowReview(box, result, err) {
  // Still nothing to save, so what's there stays.
  if (!err && !(result && result.count) && box.firstChild && box.textContent === profileReview(null).textContent) return;
  const was = box.querySelector(".profile-changes");
  fill(box, profileReview(result, err));
  const now = box.querySelector(".profile-changes");
  if (was && was.open && now) now.open = true;
}

// What the filters left out of the boards' postings for their titles or places, as Roles you want and Where you'll work
// show it: a few of them, and which the change in the form would let in. `left` is the draft's preview.left_out, or
// null when there's no database to read. Saving doesn't bring a posting back: only reading the boards again does.
function profileLeftOut(box, left, what) {
  if (!left) {
    fill(box);
    return;
  }
  const named = (row) => h("li", {}, `${row.company}: ${row.title}`, row.location ? h("span", { class: "muted" }, ` (${row.location})`) : null);
  if (!left.total) {
    fill(box, h("p", { class: "muted" }, `Nothing the boards have listed in the last 30 days is left out for its ${what}.`));
    return;
  }
  const more = (count, shown) => (count > shown ? h("small", { class: "muted" }, `… and ${count - shown} more`) : null);
  fill(box,
    left.let_in_count ? h("div", { class: "callout good stack" },
      h("b", {}, `These changes would let in ${profileCount(left.let_in_count, "posting")} left out for ${left.let_in_count === 1 ? "its" : "their"} ${what}:`),
      h("ul", {}, left.let_in.map(named)), more(left.let_in_count, left.let_in.length),
      h("small", { class: "muted" }, "Once you save, the boards' next check reads them again, as it does a posting it hasn't seen.")) : null,
    h("details", {}, h("summary", {}, `Listed in the last 30 days and left out for their ${what}s: ${left.total}`),
      h("ul", { class: "muted" }, left.sample.map(named)), more(left.total, left.sample.length)));
}

// Advanced: edit as text. facts.md (under Achievements) or approved-terms.txt (under Skills and terms) as the file
// itself, a "## " section at a time, for what the section's form doesn't edit, such as the lines at the top of
// facts.md. It was the Facts tab. It loads the file when opened, saves through /api/facts with a code where a save would
// let drafts say more, and reloads the Profile tab after a save, since the section's form was read from the file before.
const APPROVES_NOTHING = /^## (do not use|unsupported)/i;
// Lines you confirmed as honest from a blocked draft (#417): each lets that one line through, and is no source.
const CONFIRMED_LINES = /^## confirmed[- ]lines?\b/i;
// Whether a part of a file is open to edit as text, so the page neither refreshes under it nor closes without asking.
function profileTextOpen() { return Boolean(document.querySelector(".facts-editing")); }
const profileTexts = () => [...document.querySelectorAll(".facts-editing .facts-area")];

function profileTextEditor(key) {
  const box = h("div", { class: "stack facts-tab" });
  const details = h("details", { class: "profile-advanced" },
    h("summary", {}, `Advanced: edit ${key === "facts" ? "facts.md" : "approved-terms.txt"} as text`), box);
  let facts = null;
  let behind = false; // Whether the section above was read from the file before a save from here.
  // The top of the file, then one piece per "## " heading. Joined back together they are the file.
  const pieces = (file) => (file.key === "facts" ? file.text.split(/^(?=## )/m) : [file.text]);
  const saved = (data) => {
    facts = data;
    if (!data.facts_changed) refresh();
    // Something typed in the form above and not worked out yet would go with it. It says itself that the file changed.
    if (profileTyping()) {
      draw();
      toast("Saved. Reload this section to see it in the form above.");
    } else loadProfile();
  };

  function editor(from, initial, rebuild) {
    let file = from; // The version it's saved over: the one it opened, or its own last save.
    box.querySelectorAll(".facts-edit").forEach((button) => { button.disabled = true; });
    const area = h("textarea", { class: "facts-area", rows: String(Math.min(28, Math.max(5, initial.split("\n").length + 2))) });
    area.defaultValue = area.value = initial;
    const error = h("p", { class: "error", role: "alert" });
    const save = h("button", { class: "btn primary", type: "button", onclick: async () => {
      error.textContent = "";
      const sent = area.value;
      const body = { file: file.key, version: file.version, text: rebuild(sent) };
      // What you typed after the press isn't in it, so the box stays, to be saved over this one.
      const landed = (data) => {
        if (area.value === sent) return saved(data);
        facts = data;
        file = data.files.find((f) => f.key === key);
        behind = true;
        area.defaultValue = sent;
        area.readOnly = save.disabled = false;
        editing.querySelectorAll(".code-prompt").forEach((el) => el.remove());
        if (!data.facts_changed) refresh();
        toast(PROFILE_SAVED_REST);
      };
      save.disabled = true;
      try {
        landed(await api("/api/facts", body));
      } catch (err) {
        if (err.status !== 428) {
          save.disabled = false;
          error.textContent = err.message;
          return;
        }
        // Approving a term or unlisting a "Do not use" item: confirm with the code before it's saved.
        area.readOnly = true;
        const prompt = codePrompt(err.data,
          async (requestId, code) => landed(await api("/api/facts", { ...body, request_id: requestId, code })),
          () => { prompt.remove(); save.disabled = false; area.readOnly = false; area.focus(); });
        editing.append(prompt);
      }
    } }, "Save");
    const cancel = h("button", { class: "btn", type: "button", onclick: () => (behind ? saved(facts) : draw()) }, "Cancel");
    const editing = h("div", { class: "facts-editing" }, area, h("div", { class: "part-actions" }, save, cancel), error);
    setTimeout(() => area.focus(), 0);
    return editing;
  }

  function section(file, all, index) {
    const piece = all[index];
    const heading = (piece.match(/^## (.*)$/m) || [])[1];
    const text = (heading ? piece.replace(/^## .*\n?/, "") : piece).trim();
    const body = h("div", { class: "prose facts-text" }, text || "Nothing here yet.");
    const edit = h("button", { class: "btn facts-edit", type: "button", onclick: () => {
      body.replaceWith(editor(file, piece.trimEnd(), (changed) => {
        const next = [...all];
        next[index] = changed.trim() ? `${changed.trimEnd()}\n\n` : "";
        return next.join("");
      }));
    } }, "Edit");
    return h("div", { class: "facts-section" },
      h("div", { class: "facts-head" },
        file.key === "facts" ? h("h3", {}, heading || "Top of the file") : null,
        APPROVES_NOTHING.test(piece) ? pill("warn", "Approves nothing", "The assay never treats this section as a source. To block one of these by name, it also has to be listed under [guard] in profile/search.toml.") : null,
        CONFIRMED_LINES.test(piece) ? pill("info", "Confirmed by you", "Lines you confirmed as honest on a blocked draft. Each lets that exact line through the title, role and win checks, and approves nothing else: its numbers, terms and citations are checked as on any line. Taking one off blocks it again; adding one here asks for a code.") : null,
        facts.editable ? edit : null),
      body);
  }

  function draw() {
    const file = facts.files.find((f) => f.key === key);
    const all = pieces(file);
    const panel = h("div", { class: "facts-file stack" },
      h("p", { class: "muted" }, facts.editable
        ? `${file.path} as it is, for what the form above doesn't edit. History on the Profile tab keeps the version before each save, so it can be put back.`
        : "This is the demo's fictional candidate, so it can't be changed here."));
    all.forEach((piece, index) => { if (piece.trim() || all.length === 1) panel.append(section(file, all, index)); });
    if (file.key === "facts" && facts.editable) {
      const add = h("button", { class: "btn facts-edit", type: "button", onclick: () => {
        add.replaceWith(editor(file, "## New section\n- ", (changed) => `${file.text.trimEnd()}\n\n${changed.trimEnd()}\n`));
      } }, "Add a section");
      panel.append(h("div", {}, add));
    }
    fill(box, panel);
  }

  details.addEventListener("toggle", async () => {
    if (!details.open || facts) return;
    fill(box, h("p", { class: "muted" }, "Loading…"));
    try {
      facts = await api("/api/facts");
      draw();
    } catch (err) {
      fill(box, h("p", { class: "error", role: "alert" }, err.message));
    }
  });
  return details;
}

// A labelled form field. `input` can be any control; `help` is a line under it.
function profileField(label, input, help) {
  return h("label", { class: "profile-field" }, h("span", {}, label), input, help ? h("small", { class: "muted" }, help) : null);
}

// Whether two lines are the same words, whatever their case, spacing and last full stop.
const profileSameWords = (a, b) => a.trim().replace(/\s+/g, " ").replace(/\.$/, "").toLowerCase()
  === b.trim().replace(/\s+/g, " ").replace(/\.$/, "").toLowerCase();

// Fact lines Claude suggested, for Import facts and Interview me: each kept, edited or dropped on its own, with the
// passage it quotes, and the section it goes in. `memo.suggested` holds them and `memo.kept` what's kept, keyed by
// index, so drawing the section again keeps the choices. `send` previews the kept ones as a save would write them.
function profileSuggestions(ctx, memo, send, off) {
  const titles = ctx.data.sections.filter((s) => s.kind === "facts").map((s) => s.title);
  const on = (el, type, handler) => { el.addEventListener(type, handler); return el; };
  const wanted = () => Object.values(memo.kept).filter((k) => k.text.trim() && k.section.trim())
    .map((k) => ({ text: k.text, section: k.section }));
  const changed = (now) => send({ accept: wanted() }, now);
  const box = h("div", { class: "stack profile-suggestions" });
  box.inert = Boolean(memo.asking); // A run's lines take the place of these, and of any kept meanwhile.
  const draw = () => {
    const found = memo.suggested;
    if (!found) { fill(box); return; }
    const dropped = found.dropped ? h("small", { class: "muted" },
      `${profileCount(found.dropped, "line")} Claude offered ${found.dropped === 1 ? "was" : "were"} left out: one that doesn't quote your text word for word, says more than its quote (a number, name or term it doesn't have), or that your fact bank has already isn't shown.`) : null;
    // What to read a line against: the sentence it rests on, whether or not something in it is marked.
    const source = (s, text) => (s.warning ? h("div", { class: "callout" }, h("b", {}, s.warning), h("p", {}, `From: “${s.quote}”`))
      // Said only where it differs from the line, which would otherwise read twice (#681).
      : profileSameWords(s.quote, text) ? null : h("small", { class: "muted" }, `From: “${s.quote}”`));
    // Lines that say nothing their quote doesn't, in other words. More often than not they're true, so each can be added (#847).
    const loose = found.loose || [];
    const others = loose.length ? on(h("details", { class: "profile-loose", open: found.looseOpen },
      h("summary", {}, loose.length === 1 ? "1 left out: it shares few words with what you said" : `${loose.length} left out: they share few words with what you said`),
      h("div", { class: "stack" }, loose.map((s, i) => h("section", { class: "panel stack", "aria-label": s.text }, h("p", {}, s.text), source(s, s.text),
        h("div", { class: "part-actions" }, h("button", { class: "btn small", type: "button", disabled: off, "aria-label": `Add: ${s.text}`, onclick: () => {
          loose.splice(i, 1);
          found.looseOpen = true;  // This button is in it. The browser may not have said yet that it opened.
          memo.kept[found.suggestions.push(s) - 1] = { text: s.text, section: s.section || titles[0] || "" };
          draw();
          changed(true);
          const added = [...box.querySelectorAll(":scope > .going")].pop().querySelector("textarea, input");
          added.focus();
        } }, "Add")))))), "toggle", (e) => { found.looseOpen = e.target.open; }) : null;
    const many = found.suggestions.length;
    const head = h("h3", { class: "profile-sub profile-suggested", tabindex: "-1" }, many ? `${profileCount(many, "line")} to look at` : "No lines to suggest from that");
    fill(box, head, dropped, ...found.suggestions.map((s, i) => {
      const kept = memo.kept[i];
      const quote = source(s, kept ? kept.text : s.text);
      if (!kept) {
        return h("section", { class: "panel stack", "aria-label": s.text }, h("p", {}, s.text), quote,
          h("div", { class: "part-actions" },
            h("button", { class: "btn small primary", type: "button", disabled: off, onclick: () => {
              memo.kept[i] = { text: s.text, section: s.section || titles[0] || "" };
              draw();
              changed(true);
            } }, "Keep"),
            h("button", { class: "btn small", type: "button", disabled: off, onclick: () => {
              found.suggestions.splice(i, 1);
              const shifted = {};
              Object.entries(memo.kept).forEach(([k, v]) => { const n = Number(k); if (n !== i) shifted[n > i ? n - 1 : n] = v; });
              memo.kept = shifted;
              draw();
              changed(true);
            } }, "Drop")));
      }
      const text = lineBox(kept.text, { "aria-label": "The fact, as you'd keep it", disabled: off }, (value) => { kept.text = value; changed(); });
      const section = on(h("input", { type: "text", value: kept.section, disabled: off, list: "profile-fact-sections", "aria-label": "Section of facts.md" }),
        "input", (e) => { kept.section = e.target.value; changed(); });
      return h("section", { class: "panel stack going", "aria-label": s.text },
        profileField("The fact, as you'd keep it", text, "Only what you could back up in an interview."), quote,
        profileField("Section of facts.md", section, "One of yours, or a new title."),
        h("div", { class: "part-actions" }, h("button", { class: "btn small", type: "button", disabled: off, onclick: () => {
          delete memo.kept[i];
          draw();
          changed(true);
        } }, "Don't keep")));
    }), others, h("datalist", { id: "profile-fact-sections" }, titles.map((t) => h("option", { value: t }))));
  };
  draw();
  changed(true);
  return { box, draw, changed };
}

// The line under Import facts' and Interview me's button: what a run is doing, or why it failed. The focus is put on it,
// so it's read then, and it isn't a live region too, which would say it twice.
const profileFactStatus = (memo) => h("p", { class: memo.said ? "error profile-asked" : "muted profile-asked", tabindex: "-1" },
  memo.asking ? "Claude is reading it. This takes a minute or two…" : memo.said || "");

// What Import facts and Interview me hold between drawings, by section: the suggestions, which are kept, the text or
// answers typed, a run going and its error. It outlives leaving the section, since each run costs, and lasts until
// the page reloads. After a save or Discard nothing is pending: lines now in facts.md leave the list, and the rest go
// back to unkept.
const profileFactMemos = {};
// Whether Interview me or Import facts holds text Claude hasn't drafted from, or a chat about your gaps isn't finished: only
// the page has either.
const profileAnswersHeld = () => gapChatHeld() || Object.values(profileFactMemos).some((memo) => memo.asking
  || (memo.unasked && [memo.pasted || "", ...Object.values(memo.answers)].some((text) => text.trim())));
function profileFactMemo(ctx) {
  const memo = profileFactMemos[ctx.step.id] || (profileFactMemos[ctx.step.id] = { kept: {}, answers: {} });
  if (!profilePending && Object.keys(memo.kept).length && memo.suggested) {
    const have = new Set(ctx.data.sections.flatMap((s) => s.items.map((i) => i.text.trim().toLowerCase())));
    const saved = new Set(Object.entries(memo.kept).filter(([, k]) => have.has(k.text.trim().toLowerCase())).map(([i]) => Number(i)));
    memo.suggested.suggestions = memo.suggested.suggestions.filter((_, i) => !saved.has(i));
    memo.kept = {};
  }
  return memo;
}

// Asks Claude for fact lines, for Import facts and Interview me. The run takes a minute or two, and nothing is saved.
// The section is drawn again with the answer, if it's still open, so the preview starts from no lines kept.
async function profileAskForFacts(memo, body, buttons, status) {
  if (Object.keys(memo.kept).length) { // The new lines replace these.
    toast("Save the lines you've kept first, or press Don't keep on them. New lines take the place of these.");
    return false;
  }
  buttons.forEach((b) => { b.disabled = true; });
  memo.asking = true;
  const unasked = memo.unasked;
  if (!body.data) memo.unasked = false; // Until you type more while it runs. A file's run doesn't read what you typed.
  memo.said = "";
  const waiting = profileFactStatus(memo);
  status.replaceWith(waiting);
  waiting.focus(); // The button it was on is greyed, which would drop it to the page (#681).
  let drafted = false;
  const shown = $("profile-view").querySelector(".profile-suggestions");
  if (shown) shown.inert = true;
  try {
    memo.suggested = await api("/api/profile/suggest-facts", body);
    memo.kept = {};
    drafted = true;
  } catch (err) {
    memo.unasked ||= unasked;
    memo.said = memo.suggested ? `${err.message} The suggestions below are from the run before.` : err.message;
  } finally {
    memo.asking = false;
  }
  // Where the run ended is where you go on: the lines, or why there are none. Left meanwhile, it's said where you are.
  const many = drafted ? memo.suggested.suggestions.length : 0;
  if (profileMemo.step === memo.step && profileAt === memo.step && !$("view-profile").hidden) {
    renderProfile();
    const land = $("profile-view").querySelector(drafted ? ".profile-suggested" : ".profile-asked");
    if (land) {
      land.focus({ preventScroll: true });
      land.scrollIntoView({ block: "start" });
    }
  } else {
    const label = (profileSection(memo.step) || {}).label;
    toast(!drafted ? `${label} has no lines for you: open it to see why.`
      : many ? `${label} has ${profileCount(many, "line")} to look at.` : `${label} found no lines to suggest.`);
  }
  // Whether Claude's lines came back, so what waits on them, such as the import's offer, knows.
  return drafted;
}

// Rescore now, for Roles you want and Where you'll work: once a save leaves prospects scored by settings that have
// changed since, it says how many would move and offers to score them again as `pyrite rescore` does, backing up the
// database first. It goes by the settings as saved, so a change waiting to be saved doesn't count yet.
function profileRescore() {
  const box = h("div", { class: "stack" });
  const draw = (state, done) => {
    const due = state.due;
    if (due.error) {
      fill(box, h("div", { class: "callout bad" }, h("b", {}, due.error)));
      return;
    }
    const said = done ? h("div", { class: "callout good" }, done.said.split("\n").map((line) => h("p", {}, line)),
      h("p", { class: "muted" }, `The database as it was before is in ${done.backup.folder}/${done.backup.name}.`)) : null;
    if (!due.changed && !due.dropped) {
      fill(box, said);
      return;
    }
    const error = h("p", { class: "error", role: "alert" });
    const go = h("button", { class: "btn primary", type: "button", disabled: Boolean(state.why_not) }, "Rescore now");
    go.addEventListener("click", async () => {
      go.disabled = true;
      error.textContent = "";
      try {
        const result = await api("/api/profile/rescore", {});
        toast(`Rescored your prospects. The database as it was before is in ${result.backup.folder}.`);
        draw(result, result);
        refresh();  // Prospects has the old scores until the page reads its state again.
      } catch (err) {
        error.textContent = err.message;
        go.disabled = false;
      }
    });
    const moves = [due.changed ? `${due.changed} would score differently` : "", due.dropped ? `${due.dropped} would be left out` : ""];
    fill(box, said, h("div", { class: "callout info stack" },
      h("b", {}, `Your prospects were scored before your latest settings. Of ${profileCount(due.total, "prospect")}, ${moves.filter(Boolean).join(" and ")}.`),
      due.held ? h("p", {}, `${profileCount(due.held, "prospect")} you've acted on would be kept as ${due.held === 1 ? "it is" : "they are"}.`) : null,
      h("div", { class: "part-actions" }, go, h("span", { class: "muted" }, state.why_not || "It backs up data/pyrite.db first, as Back up now does.")),
      error,
      h("p", { class: "muted" }, "Or leave them: the next board check scores them again first.",
        state.last_pan ? ` The latest one started ${profileWhen(state.last_pan)}.` : "")));
  };
  api("/api/profile/rescore").then((state) => draw(state, null), (err) => fill(box, h("p", { class: "error", role: "alert" }, err.message)));
  return box;
}

let profileData = null;
let profileAt = ""; // "" for the hub, or the open section's id.
let profilePending = null; // { changes, count } while the open section has edits that aren't saved.
let profileError = "";
const PROFILE_HISTORY_SHOWN = 15;
const PROFILE_STATUS = {
  set: ["good", "set"],
  attention: ["warn", "needs you"],
  not_set: ["", "not set"],
  unknown: ["", "not checked"],
};
const PROFILE_TABS = { facts: "Facts", settings: "Settings" };

// Setup is a guided path through these same sections while a new workspace is being set up. Its progress comes from
// the server, which reads it from the files, so there's nothing here to keep in step.
let profileDone = false; // Setup has finished, so the hub says so until you hide it.
let profileJustDone = false; // The press that finished it is taking you there, so the focus goes to the line that says so.
let profileDoneAt = ""; // When it finished, as the server says, which hiding it remembers in this browser.
const PROFILE_DONE_SEEN = "pyrite-setup-done-seen";
const profileGuiding = () => Boolean(profileData && profileData.guide && profileData.guide.active);

// Setup done is said whenever the server says setup finished, which it does for a while after, so it's said even when
// no page saw it end, as when the last sections were finished in the files (#374). Once hidden here, it isn't again.
function profileAnnounce(guide) {
  if (!guide || !guide.finished) return;
  const at = guide.finished_at || "";
  let seen = null;
  try { seen = localStorage.getItem(PROFILE_DONE_SEEN); } catch (err) { /* Then it's said until hidden on this page. */ }
  if (at && seen === at) return;
  profileDone = true;
  profileDoneAt = at;
}

function profileDoneSeen() {
  profileDone = false;
  if (!profileDoneAt) return;
  try { localStorage.setItem(PROFILE_DONE_SEEN, profileDoneAt); } catch (err) { /* Then it isn't remembered. */ }
}

// Every answer the server gives with the profile in it comes through here, which notices setup finishing: either the
// answer says it finished, or the one before said setup was going and this one doesn't.
function profileTake(data) {
  const was = profileGuiding();
  profileData = data;
  profileAnnounce(data.guide);
  if (data.guide && was && !data.guide.active && !data.guide.finished) profileDone = true;
  profileRailCount(data.guide);
}

// The same for the answer to a save, which also changes what To do lists, so the dashboard's state is read again now and
// not at its next look (#676). api() already did when facts.md changed.
function profileSaved(data) {
  profileTake(data);
  if (!data.facts_changed) refresh();
}

// The app rail's Profile count: how many required sections are set while setup is going, and nothing after. A save
// here updates it at once, rather than at the dashboard's next refresh.
function profileRailCount(guide) {
  const el = document.getElementById("count-profile");
  if (!el) return;
  const going = guide && guide.active ? guide : null;
  el.textContent = going ? `${going.set}/${going.required}` : "";
  el.className = `rail-count${going ? " hot" : ""}`;
  el.title = going ? `Setup: ${going.set} of ${profileCount(going.required, "required section")} set` : "";
}

const profileSection = (id) => (profileData ? profileData.steps.find((s) => s.id === id) : null);
// Setup's way through: the required section before this one, and the next one not set yet, going round to any left
// behind. The optional ones are open to you any time, and none is on the way to a first draft (#537).
const profileBefore = (step) => profileData.steps.slice(0, profileData.steps.findIndex((s) => s.id === step.id))
  .filter((s) => s.required).pop() || null;
const profileNext = (step) => {
  const at = profileData.steps.findIndex((s) => s.id === step.id);
  return [...profileData.steps.slice(at + 1), ...profileData.steps.slice(0, at)].find((s) => s.required && s.status !== "set") || null;
};
const profileCount = (count, one, many) => `${count} ${count === 1 ? one : many || `${one}s`}`;
const profileWhen = (iso) => new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

// Reads the profile and draws it. The section on show is drawn over once the answer's in, so nothing can be typed into it
// until then, and of several reads only the last one draws: an earlier one's answer would leave a form to be drawn over too.
let profileLoads = 0;
async function loadProfile() {
  const load = profileLoads += 1;
  const shown = $("profile-view").querySelector(".profile-work"); // Not its heading, which Go to gives the focus.
  if (shown) shown.inert = true;
  let data = null;
  let error = "";
  try {
    data = await api("/api/profile");
  } catch (err) {
    error = err.message;
  }
  if (load !== profileLoads) return;
  if (data) profileTake(data);
  profileError = error;
  renderProfile();
}

// Reads the profile again after something done in the open section that draws itself, such as a backup, and shows it in
// the list of sections, without drawing the section again under the keyboard (#715).
async function profileReread() {
  const at = profileAt;
  let data;
  try {
    data = await api("/api/profile");
  } catch (err) {
    return; // The next look says so.
  }
  if (profileAt !== at) return; // Left meanwhile, and read again on the way.
  profileTake(data);
  profileRailAgain();
}

// Draws the list of sections again, unless the keyboard is in it.
function profileRailAgain() {
  const rail = $("profile-view").querySelector(".profile-rail");
  if (rail && profileSection(profileAt) && !rail.contains(document.activeElement)) {
    const at = rail.scrollTop;
    const next = profileRail(profileSection(profileAt));
    rail.replaceWith(next);
    profileRailKeep(next, at);
  }
}

// A list drawn again starts at its top, which on a short window hides the last sections, the open one among them. So it
// goes back to where it was, and then only as far as the open one needs. scrollIntoView could move the page as well.
function profileRailKeep(rail, at) {
  rail.scrollTop = at;
  const open = rail.querySelector(".current");
  if (!open || !open.offsetParent) return;
  const list = rail.getBoundingClientRect();
  const box = open.getBoundingClientRect();
  // The list can run past the window's foot until the page scrolls and it sticks.
  const foot = Math.min(list.bottom, window.innerHeight);
  if (box.top < list.top) rail.scrollTop -= list.top - box.top + 8;
  else if (box.bottom > foot) rail.scrollTop += box.bottom - foot + 8;
}

// Asks before the open section's edits are lost, and says whether to go on. Once left, nothing of them is kept.
function profileLeave() {
  if (profileSending) {
    toast("Still saving this section. Try again in a moment.");
    return false;
  }
  if (!profilePending && !profileTyping()) return true;
  const lost = profilePending ? `${profileCount(profilePending.count, "change")} to this section` : "What you changed in this section";
  if (!window.confirm(`Leave without saving? ${lost} will be lost.`)) return false;
  profilePending = null;
  profileMemo = { step: "" };
  profileDrafting = () => false;
  profileHolding = () => false;
  profileAddBoxes = [];
  return true;
}

// Called by showTab with whatever follows "profile/" in the address. Returns the section that's open afterwards, which
// is the one already open when you choose to keep unsaved edits.
function profileShow(at) {
  // Before the first load the section can't be looked up yet, so it's taken on trust until renderProfile draws it.
  const target = !profileData ? at : profileFind(at, false);
  if (target !== profileAt && !profileLeave()) return profileAt;
  // Said once you've left, so keeping your edits isn't told it went to the overview.
  if (profileData && at && !target) addressMissed(at, "Profile's overview");
  const moved = target !== profileAt;
  profileAt = target;
  // Back on a section with an edit whose answer isn't in yet, it's left as it stands: reading it again would drop the edit.
  // So is one being saved, which the save draws again.
  // Lines sent here from a job are for the next drawing, so those are drawn now.
  if (!moved && (profileSending || (profileTyping() && !profileFactsToAdd.length))) return profileAt;
  if (!profilePending) {
    if (moved || !$("profile-view").childElementCount) profileOpens();
    loadProfile();
  } else renderProfile();
  if (moved) window.scrollTo(0, 0);
  return profileAt;
}

// What's shown from the press until the profile is read: the section you're going to, marked in the list and saying it's
// loading, rather than the one you've left. Before the first read of it, the page says only that it's loading.
function profileOpens() {
  const root = $("profile-view");
  if (!root) return;
  profileForget();
  const step = profileData ? profileSection(profileAt) : null;
  const loading = h("p", { class: "muted" }, "Loading…");
  if (step) {
    profileFrame(root, step);
    root.querySelector(".profile-stage-head").append(loading);
  } else fill(root, loading);
}

// The section an address names, by its id or by the name people would guess, as #profile/name for Name and contact.
// "" for the hub, saying so when the address named a section there isn't.
function profileFind(at, say = true) {
  if (!at || profileSection(at)) return at || "";
  const found = addressMatch(at, profileData.steps.map((s) => ({ id: s.id, label: s.label })));
  if (!found && say) addressMissed(at, "Profile's overview");
  return found ? found.id : "";
}

// The company a link to Companies to watch is about, { name, urls }, until that section takes it.
let profileToWatch = null;

function profileGo(at) {
  location.hash = at ? `#profile/${at}` : "#profile";
}

function renderProfile() {
  const root = $("profile-view");
  if (!root) return;
  $("profile-error").textContent = profileError;
  if (!profileData) {
    fill(root, h("p", { class: "muted" }, profileError ? "" : "Loading…"));
    return;
  }
  const step = profileSection(profileFind(profileAt));
  if (step) {
    profileAt = step.id;
    renderProfileStep(root, step);
  } else {
    profileAt = "";
    renderProfileHub(root);
  }
  addressSettle("profile", profileAt);
  // A message shown as this section replaced the last one keeps clear of this one's buttons, which may wrap differently.
  if (!$("toast").hidden) toastClear();
}

// ---- The hub ----

// An optional section you haven't used is "optional", not "not set", which reads as something left undone (#537).
const profileStatus = (step) => (step.status === "not_set" && !step.required ? ["", "optional"]
  : PROFILE_STATUS[step.status] || ["", step.status]);

// A label only where something is out of the ordinary, so the one that needs you isn't one of twenty. The rest are said
// to a screen reader, and an optional section not used yet is drawn fainter. While setting up, each says how it stands.
function profileStatusPill(step) {
  const [tone, label] = profileStatus(step);
  if (!profileGuiding() && (label === "set" || label === "optional")) return h("span", { class: "visually-hidden" }, `, ${label}`);
  return pill(step.status === "not_set" ? "warn" : tone, label);
}

// `carded` says the resume's card is on show above, which says and does the same as its item here (#689).
function profileNeeds(carded) {
  const items = profileData.needs.filter((item) => !(carded && item.card));
  const list = items.length ? items.map((item) => {
    // `tab` is where an optional one is written, without that section waiting on it.
    const step = profileSection(item.step || String(item.tab || "").replace(/^profile\//, ""));
    const here = item.action === "pick-resume";
    return h("li", { class: `profile-need ${item.severity}` },
      h("span", { class: "visually-hidden" }, item.severity === "bad" ? "Important: " : ""),
      h("div", {}, h("b", {}, item.title), h("small", {}, withCode(item.detail))),
      here ? h("button", { class: "btn small", type: "button", onclick: profilePickResume }, "Pick a resume…")
      : step ? h("button", { class: `btn small${item.severity === "bad" ? " primary" : ""}`, type: "button", onclick: () => profileOpen(step) },
        profileOpenLabel(step)) : null);
  }) : [h("li", { class: "profile-need info" }, h("div", {}, h("b", {}, items.length < profileData.needs.length ? "Nothing else needs you." : "Nothing needs you."),
    h("small", {}, "Pyrite lists things here when setup isn't finished or a file can't be read as it should.")))];
  // A note asks for nothing, so it's listed and not counted, as To do doesn't (#537). A list of notes alone says so,
  // rather than being headed as none.
  const asks = items.filter((item) => item.severity !== "info").length;
  const title = asks || !items.length ? `Needs you · ${asks}` : "Worth knowing";
  return h("section", { class: "panel profile-needs", "aria-label": title.split(" · ")[0] },
    h("h2", {}, title), h("ul", {}, list),
    h("p", { class: "muted profile-needs-note" }, "The same health check as ", h("code", {}, "pyrite doctor"),
      ", made again each time this tab opens."));
}

// A section set on the Settings tab for good says so, since its button leaves this tab.
const profileInSettings = (step) => Boolean(step.settings && !profileSteps[step.id]);

function profileOpenLabel(step) {
  return profileInSettings(step) ? `Open ${step.settings} in Settings` : `Open ${step.label}`;
}

// A section set on the Settings tab for good opens it there, as a link would. The rest open here.
function profileOpen(step) {
  if (!profileInSettings(step)) profileGo(step.id);
  // A save there writes the same file, which would refuse edits left open here, so it asks as any other section does.
  // By the address, so Back returns to where you were.
  else if (profileLeave()) location.hash = `#${step.fallback}`;
}

// Until the required sections are set, they come first, and the rest fold away until you want them (#537).
let profileOptionalOpen = false;
function profileCards() {
  if (!profileGuiding()) return [profileGroups(profileData.steps)];
  const more = h("details", { class: "profile-optional", open: profileOptionalOpen }, h("summary", {}, "Optional, any time"),
    h("div", { class: "stack" }, profileGroups(profileData.steps.filter((step) => !step.required)),
      profileData.work_search_on === false ? h("p", {}, "Claiming unemployment? ",
        inWords("Turn on Work search", () => showTab("settings/work_search"))) : null));
  more.addEventListener("toggle", () => { profileOptionalOpen = more.open; });
  return [profileGroups(profileData.steps.filter((step) => step.required)), more];
}

function profileGroups(steps) {
  const groups = [];
  for (const step of steps) {
    let group = groups.find((g) => g.name === step.group);
    if (!group) groups.push(group = { name: step.group, steps: [] });
    group.steps.push(step);
  }
  return h("div", { class: "profile-groups" }, groups.map((group) => h("section", { class: "profile-group", "aria-label": group.name },
    h("h3", {}, group.name),
    h("div", { class: "profile-cards" }, group.steps.map((step) => h("button", {
      class: `profile-card ${step.status}`, type: "button", "data-section": step.id, onclick: () => profileOpen(step),
      title: step.changed ? `Changed ${profileWhen(step.changed)}` : null,
    },
    h("span", { class: "top" }, h("b", {}, step.label), profileInSettings(step) ? h("small", {}, "in Settings") : null, profileStatusPill(step)),
    h("span", { class: "sum" }, step.summary)))))));
}

// Several files saved together share a stamp, so they show as one save.
function profileSaves(entries) {
  const saves = [];
  for (const entry of entries) {
    const last = saves[saves.length - 1];
    if (last && last.stamp === entry.stamp) last.files.push(entry);
    else saves.push({ stamp: entry.stamp, at: entry.at, reason: entry.reason, files: [entry] });
  }
  return saves;
}

function profileDiff(lines, cut) {
  // Each line is its own block, so it needs no line break of its own.
  return h("pre", { class: "profile-diff" }, lines.map((line) => h("span", {
    class: line.startsWith("+") ? "add" : line.startsWith("-") ? "del" : line.startsWith("@@") ? "hunk" : "",
  }, line || " ")), cut ? h("span", { class: "hunk" }, `… and ${profileCount(cut, "more line")}`) : null);
}

// What putting back one file's earlier copy would change, and the button that does it. A save that changed other files
// too says so, and offers to put the whole save back, since one file alone can leave the others out of step with it.
async function profileShowKept(entry, box, save) {
  fill(box, h("p", { class: "muted" }, "Loading…"));
  let kept;
  try {
    kept = await api(`/api/profile/kept?key=${encodeURIComponent(entry.key)}&stamp=${encodeURIComponent(entry.stamp)}`);
  } catch (err) {
    fill(box, h("p", { class: "error", role: "alert" }, err.message));
    return;
  }
  const error = h("p", { class: "error", role: "alert" });
  const put = h("button", { class: "btn small", type: "button", disabled: !profileData.editable || kept.same }, `Put back ${entry.path}`);
  const actions = h("div", { class: "part-actions" }, put,
    kept.same ? h("span", { class: "muted" }, "The file is already the same as this copy.")
      : h("span", { class: "muted" }, profileData.editable ? `Lines marked + come back and lines marked − go.${kept.unread ? " What can't be read in the file now shows as \uFFFD." : ""} The file as it is now is kept in History too.`
        : "Putting back is off in the demo."));
  put.addEventListener("click", () => profilePutBack({ key: entry.key, stamp: entry.stamp }, entry.path, put, actions, error));
  const others = save.files.filter((file) => file.key !== entry.key);
  let whole = null;
  if (others.length) {
    const names = others.map((file) => file.path.split("/").pop()).join(", ");
    const all = save.files.every((file) => file.kept);
    const button = h("button", { class: "btn small", type: "button", disabled: !profileData.editable || !all }, "Put back this whole save");
    whole = h("div", { class: "callout" },
      h("p", {}, `This save also changed ${names}. Putting back ${entry.path.split("/").pop()} alone leaves ${others.length > 1 ? "those" : "that"} as ${others.length > 1 ? "they are" : "it is"} now, which can leave your files disagreeing, such as a name changed back in one but not the other.`),
      h("div", { class: "part-actions" }, button, all ? null : h("span", { class: "muted" }, "Not every file from this save is still kept.")));
    button.addEventListener("click", () => profilePutBack({ stamp: entry.stamp, whole: true }, "this save's files", button, whole, error));
  }
  fill(box, kept.same ? null : profileDiff(kept.diff, kept.cut), actions, whole, error);
}

// `what` is what's being put back, by its copy's stamp and either one file's key or the whole save.
async function profilePutBack(what, named, button, actions, error) {
  error.textContent = "";
  const body = { ...what, based_on: profileData.versions };
  const done = (data) => {
    profileSaved(data);
    toast(`Put back ${named}. What ${what.whole ? "they" : "it"} replaced is in History.`);
    renderProfile();
  };
  button.disabled = true;
  try {
    done(await api("/api/profile/put-back", body));
  } catch (err) {
    if (err.status !== 428) {
      error.textContent = err.message;
      button.disabled = false;
      if (err.status === 409) actions.append(h("button", { class: "btn small", type: "button", onclick: loadProfile }, "Reload"));
      return;
    }
    // The copy would loosen a check, such as an older terms file with a term since removed.
    const prompt = codePrompt(err.data,
      async (requestId, code) => done(await api("/api/profile/put-back", { ...body, request_id: requestId, code })),
      () => { prompt.remove(); button.disabled = false; });
    actions.after(prompt);
  }
}

function profileHistory() {
  const saves = profileSaves(profileData.history || []);
  const shown = saves.slice(0, PROFILE_HISTORY_SHOWN);
  const rows = shown.map((save) => {
    const box = h("div", { class: "profile-kept" });
    return h("li", {},
      h("div", { class: "profile-save" },
        h("time", { datetime: save.at }, profileWhen(save.at)),
        h("span", {}, save.reason),
        h("span", { class: "files" }, save.files.map((entry) => entry.kept
          ? h("button", { class: "btn small", type: "button", "aria-expanded": "false", onclick: (e) => {
            const open = e.currentTarget.getAttribute("aria-expanded") === "true";
            box.querySelectorAll(":scope > *").forEach((el) => el.remove());
            box.closest("li").querySelectorAll(".files .btn").forEach((b) => b.setAttribute("aria-expanded", "false"));
            if (!open) {
              e.currentTarget.setAttribute("aria-expanded", "true");
              profileShowKept(entry, box, save);
            }
          } }, entry.path.split("/").pop())
          : h("span", { class: "muted", title: "Only the latest copies of each file are kept." }, `${entry.path.split("/").pop()} (not kept)`)))),
      box);
  });
  return h("section", { class: "panel profile-history", "aria-label": "History" },
    h("h2", {}, "History"),
    h("p", { class: "muted" }, "Every save keeps the files as they were before it. Pick a file to see what putting it back would change."),
    rows.length ? h("ol", {}, rows) : h("p", { class: "empty" }, "No saves yet."),
    saves.length > shown.length ? h("p", { class: "muted" }, `${profileCount(saves.length - shown.length, "older save")} not shown.`) : null);
}

// How many required sections are set, as a bar. The numbers are in the text beside it too.
function profileProgress(guide) {
  const share = guide.required ? Math.round((guide.set / guide.required) * 100) : 100;
  return h("div", {
    class: "profile-progress", role: "progressbar", "aria-label": "Required sections set",
    "aria-valuemin": "0", "aria-valuemax": String(guide.required), "aria-valuenow": String(guide.set),
  }, h("i", { style: `width: ${share}%` }));
}

const profileProgressLine = (guide) => `${guide.set} of ${profileCount(guide.required, "required section")} set`;

// What makes Pyrite run by itself, none of which setup requires: the morning runs, reply detection and a backup, each
// with whether it's done and a button to where it's set.
function profileByItself() {
  const items = profileData.by_itself || [];
  if (!items.length) return null;
  const left = items.filter((item) => !item.done).length;
  return h("div", { class: "stack profile-by-itself" },
    h("b", {}, left ? `To have Pyrite run by itself, ${left === items.length ? "set up these three" : `${profileCount(left, "thing")} left`}:` : "Pyrite runs by itself:"),
    h("ul", { class: "profile-rules" }, items.map((item) => h("li", { class: "row" },
      pill(item.done ? "good" : "warn", item.done ? "Done" : "Not yet"),
      h("span", {}, h("b", {}, item.title), h("span", { class: "muted" }, ` · ${item.said}`)),
      item.done ? null : h("button", { class: "btn small", type: "button", onclick: () => { profileDoneSeen(); location.hash = `#${item.open}`; } }, "Set it up")))));
}

// What Pyrite can do for you once setup is done. Finding and ranking need no Claude. Judging and drafting do, so whether
// it's signed in is asked first, and signed out it has the button that signs in.
let profileClaude = null;  // What was last heard, so a redraw starts from it.
let profileClaudeBox = null;
let profileClaudeAt = "";
function profileCanDo() {
  profileClaudeBox = h("div", { class: "profile-can-do", role: "status" });
  drawProfileCanDo("");
  loadProfileCanDo();
  return profileClaudeBox;
}

function drawProfileCanDo(error) {
  const claude = profileClaude;
  if (claude && claude.ok && !error) {
    fill(profileClaudeBox, h("p", {}, "Pyrite can find, rank and draft for you now."));
    return;
  }
  const signIn = !error && claude && claude.sign_in;
  const rest = error ? `Whether it can draft too couldn't be checked: ${error}`
    : !claude ? "Checking whether it can draft too…"
      : signIn ? "It can't judge postings or write drafts until you sign in to Claude."
        : "It can't judge postings or write drafts until Claude Code works on this computer.";
  fillKeepingSignIn(profileClaudeBox, h("p", {}, `Pyrite can find and rank jobs for you now. ${rest}`),
    signIn ? signInControl(claude.sign_in) : null,
    !error && claude && !signIn && claude.fix ? h("p", { class: "muted" }, withCode(claude.fix)) : null);
}

async function loadProfileCanDo(fresh = false) {
  const box = profileClaudeBox;
  let error = "";
  try {
    const found = (await api(`/api/settings/status${fresh ? "?fresh=1" : ""}`)).claude;
    if (box !== profileClaudeBox) return;
    profileClaude = found;
  } catch (err) {
    if (box !== profileClaudeBox) return;
    error = err.message;
  }
  drawProfileCanDo(error);
}

// Called at each look at the dashboard: asked again once a sign-in begins or ends, by whichever way.
function profileCanDoMoved() {
  const now = signInNow();
  const at = now ? `${now.out} ${now.state}` : "";
  if (at === profileClaudeAt) return;
  profileClaudeAt = at;
  if (profileClaudeBox && profileClaudeBox.isConnected) loadProfileCanDo(!(now && now.out));
}

// While a new workspace is set up, the hub opens on where setup has got to and the section to do next. Once it's
// done, it says so once, with the first board check a button away.
function profileSetupPanel() {
  const guide = profileData.guide;
  if (profileDone) {
    const blocked = typeof state !== "undefined" && state && state.not_ready ? state.not_ready.sweep : null;
    return h("section", { class: "panel profile-setup done", "aria-label": "Setup" },
      h("div", { class: "profile-setup-head" }, pill("good", "Setup done"), h("h2", {}, "Every required section is set")),
      profileCanDo(),
      h("p", {}, "Everything you set up stays here on Profile, which is also where Pyrite asks when it needs a decision. From here on, a change that lets drafts say more asks for a code sent to "
        + "this computer's notifications."),
      profileByItself(),
      h("div", { class: "row" },
        h("button", { class: "btn primary", type: "button", disabled: Boolean(blocked), title: blocked || null,
          onclick: () => { profileDoneSeen(); startRun("sweep"); showTab("todo"); } }, "Check the boards now"),
        h("button", { class: "btn", type: "button", onclick: () => { profileDoneSeen(); showTab("todo"); } }, "Open To do"),
        h("button", { class: "btn", type: "button", onclick: () => { profileDoneSeen(); renderProfile(); } }, "Hide")),
      blocked ? h("p", { class: "muted" }, blocked) : null);
  }
  if (!profileGuiding()) return null;
  // Usually the next required section. With a resume in and no achievements, Import facts comes first, as it drafts
  // them from that resume, and Achievements stays a button away for anyone who'd rather write them.
  const next = profileSection(guide.first || guide.next) || profileData.steps.find((s) => s.status !== "set");
  // The card above has the page's one gold button while there's a resume to pick or to draft facts from (#634).
  const offered = Boolean(profileData.resume_offer);
  const picking = !offered && Boolean(profileData.import_offered);
  const instead = guide.first && guide.next && guide.first !== guide.next ? profileSection(guide.next) : null;
  return h("section", { class: "panel profile-setup", "aria-label": "Setup" },
    h("div", { class: "profile-setup-head" }, h("h2", {}, "Setting up"), h("span", { class: "muted" }, profileProgressLine(guide))),
    profileProgress(guide),
    h("p", {}, "Leave whenever you like, and carry on later."),
    next && !offered ? h("div", { class: "row" }, h("button", { class: `btn${picking ? "" : " primary"}`, type: "button", onclick: () => profileGo(next.id) },
      picking ? `By hand instead: ${next.label}` : `Continue setup: ${next.label}`),
      instead ? h("button", { class: "btn", type: "button", onclick: () => profileGo(instead.id) }, `${instead.label} by hand`) : null) : null);
}

function renderProfileHub(root) {
  // What to do next goes first: Setup done once it is, else the resume to pick or to draft facts from, then the progress.
  const setup = profileSetupPanel();
  const resume = profileImportedOffer(null) || (profileGuiding() && profileData.editable && profileData.import_offered ? profileImporter() : null);
  fill(root,
    h("div", { class: "profile-top" },
      h("div", {}, h("h2", {}, "Profile"),
        h("p", { class: "muted" }, profileData.editable
          ? "Everything Pyrite knows about you and your search. Changes apply to the next draft and the next board check."
          : "Everything Pyrite knows about the demo's fictional candidate. Saving is off in the demo."))),
    ...(profileDone ? [setup, resume] : [resume, setup]),
    ...(lookOn && !profileGuiding() ? lookHub(profileNeeds(Boolean(resume)), profileCards(), profileHistory())
      : [profileNeeds(Boolean(resume)), ...profileCards(), profileHistory()]));
  if (profileJustDone && setup) {
    const head = setup.querySelector("h2");
    head.tabIndex = -1;
    head.focus();
  }
  profileJustDone = false;
}

// ---- One section ----

function profileRail(current) {
  const select = h("select", { class: "profile-rail-select", "aria-label": "Section" },
    h("option", { value: "" }, "← Profile"),
    profileData.steps.map((step) => h("option", { value: step.id, selected: step.id === current.id }, `${step.group}: ${step.label}${profileInSettings(step) ? " (in Settings)" : ""}`)));
  select.addEventListener("change", () => {
    // Asked here, since the address answers later: put back before then, the box would have a second press start from the
    // section you've just left (#930).
    if (profileLeave()) profileGo(select.value);
    else select.value = profileAt;
  });
  const groups = [];
  for (const step of profileData.steps) {
    if (!groups.length || groups[groups.length - 1].name !== step.group) groups.push({ name: step.group, steps: [] });
    groups[groups.length - 1].steps.push(step);
  }
  // While setting up, the rail shows how far setup has got and which sections can wait.
  const guiding = profileGuiding();
  return h("nav", { class: "profile-rail", "aria-label": guiding ? "Setup sections" : "Profile sections" },
    h("button", { class: "btn small profile-back", type: "button", onclick: () => profileGo("") }, "← Profile"),
    guiding ? h("div", { class: "profile-rail-progress" }, h("small", {}, profileProgressLine(profileData.guide)), profileProgress(profileData.guide)) : null,
    select,
    groups.map((group) => h("div", { class: "profile-rail-group" },
      h("p", {}, group.name),
      h("ol", {}, group.steps.map((step) => h("li", {}, h("button", {
        class: `profile-rail-step ${step.status}${step.id === current.id ? " current" : ""}`, type: "button", "data-section": step.id,
        // One set on the Settings tab opens there, as its card on the overview does, rather than a page that only points there.
        "aria-current": step.id === current.id ? "step" : null, onclick: () => profileOpen(step),
      }, h("span", { class: "dot", "aria-hidden": "true" }), h("span", {}, step.label),
      profileInSettings(step) ? h("span", { class: "opt in-settings" }, h("span", { class: "visually-hidden" }, ", "), "in Settings") :
      guiding && !step.required ? h("span", { class: "opt" }, "optional") : null,
      guiding && profileStatus(step)[1] === "optional" ? null
        : h("span", { class: "visually-hidden" }, `, ${profileStatus(step)[1]}`))))))));
}

// A section whose editor isn't built yet: what it holds now, and where to change it until then.
function profileFallback(step) {
  // A fallback may name a section of its tab, as settings/ranking does.
  const tab = PROFILE_TABS[String(step.fallback || "").split("/")[0]];
  if (step.settings) {
    // Set on the Settings tab for good, so it's a way there rather than a section waiting for its editor.
    return h("div", { class: "stack profile-fallback" },
      h("p", {}, h("b", {}, "Now: "), step.summary),
      h("p", {}, withCode(step.meanwhile)),
      h("div", {}, h("button", { class: "btn primary", type: "button", onclick: () => showTab(step.fallback) },
        `Open ${step.settings} on the Settings tab`)));
  }
  return h("div", { class: "stack profile-fallback" },
    h("p", {}, h("b", {}, "Now: "), step.summary),
    h("div", { class: "callout info" }, h("b", {}, "This section's editor isn't built yet."), h("p", {}, withCode(step.meanwhile))),
    tab ? h("div", {}, h("button", { class: "btn", type: "button", onclick: () => showTab(step.fallback) }, `Open the ${tab} tab`)) : null);
}

// The job whose blocked lines this section was opened to add, while it's open for them.
const profileFrom = (step) => (profileMemo.step === step.id && profileMemo.from) || null;

function profileBackToJob(from, saved = false) {
  showTab(from.tab.replace(/^#/, ""));
  backToVerdict(from.job, saved);
}

function profileFoot(step, built) {
  if (profileGuiding()) return profileSetupFoot(step, built);
  const foot = h("div", { class: "profile-foot" });
  const status = h("span", { class: "profile-dirty", "aria-live": "polite" });
  const error = h("p", { class: "error", role: "alert" });
  const why = profileFootWhy();
  const back = h("button", { class: "btn", type: "button", onclick: () => profileGo("") }, "← Profile");
  const discard = h("button", { class: "btn", type: "button", onclick: () => { profilePending = null; renderProfile(); } }, "Discard");
  const save = h("button", { class: "btn primary", type: "button" });
  const update = () => {
    const count = profilePending ? profilePending.count : 0;
    // Typed and not worked out yet, or refused: either way it isn't saved, and isn't no changes.
    const typing = (!count || profileSending) && profileTyping();
    // While the count is on its way the words stay, so a screen reader hears one message for a press, not two (#715).
    if (profileSending || !(typing && profileSettling)) profileFillLive(status, profileSending ? "Saving…" : count ? profileCount(count, "unsaved change") : typing ? "Unsaved changes" : built ? "No changes" : "Nothing to save here");
    status.classList.toggle("dirty", Boolean(count) || typing);
    const from = profileFrom(step);
    discard.hidden = !count && !typing;
    discard.disabled = profileSending; // What's sent can't be called back.
    save.textContent = from ? (count || typing ? "Save and go back to the job" : "Go back to the job")
      : profileData.editable ? "Save changes" : "Saving is off in the demo";
    // Edits whose preview isn't back yet can be saved too: the save waits for it.
    // While one is out, only for what came since, which waits its turn.
    save.disabled = !(count || typing || from) || !profileData.editable || Boolean(profileSending && !typing);
    why.update();
  };
  save.addEventListener("click", () => {
    const from = profileFrom(step);
    if (from && !profilePending && !profileTyping()) profileBackToJob(from);
    else profileSave(step, foot, save, error);
  });
  foot.update = update;
  update();
  fill(foot, h("div", { class: "row" }, back, h("span", { class: "spacer" }), status, built ? discard : null, built ? save : null), why.box, error);
  return foot;
}

// The footer while setting up: back to the required section before, and one button on to the next one that saves first
// when there's something to save. An optional section not set yet can be skipped. A required one can be left too, since
// setup comes back to it, but it can't be finished without it.
function profileSetupFoot(step, built) {
  const foot = h("div", { class: "profile-foot" });
  const status = h("span", { class: "profile-dirty", "aria-live": "polite" });
  const error = h("p", { class: "error", role: "alert" });
  const why = profileFootWhy();
  const before = profileBefore(step);
  const after = profileNext(step);
  // Asked again once pressed, since a save may have set the next one too, as a name typed once does.
  const onward = () => {
    profileJustDone = profileDone;
    return (profileFrom(step) ? profileBackToJob(profileFrom(step)) : profileGo(profileDone || !profileNext(step) ? "" : profileNext(step).id));
  };
  const back = h("button", { class: "btn", type: "button", onclick: () => profileGo(before ? before.id : "") },
    before ? `← ${before.label}` : "← Profile");
  const discard = h("button", { class: "btn", type: "button", onclick: () => { profilePending = null; renderProfile(); } }, "Discard");
  const go = h("button", { class: "btn primary", type: "button" });
  const update = () => {
    const count = profilePending ? profilePending.count : 0;
    const typing = (!count || profileSending) && profileTyping();
    const skip = !step.required && step.status !== "set";
    if (profileSending || !(typing && profileSettling)) profileFillLive(status, profileSending ? "Saving…" : count ? profileCount(count, "unsaved change") : typing ? "Unsaved changes"
      : step.id === "masters" && profileData.letter_unwritten && !profileData.resume_unwritten ? "Still to write: the cover letter."
        : step.required && step.status !== "set" ? "Required: setup comes back to this until it's set." : "");
    status.classList.toggle("dirty", Boolean(count) || typing);
    discard.hidden = !count && !typing;
    discard.disabled = profileSending; // What's sent can't be called back.
    go.textContent = profileFrom(step) ? (count || typing ? "Save and go back to the job" : "Go back to the job")
      : count || typing ? (profileData.editable ? (after ? "Save and continue" : "Save and finish") : "Saving is off in the demo")
      : skip ? "Skip for now" : after || step.status !== "set" ? "Continue" : "Finish";
    go.classList.toggle("primary", Boolean(count || typing) || !skip);
    go.disabled = (Boolean(count || typing) && !profileData.editable) || Boolean(profileSending && !typing);
    why.update();
  };
  go.addEventListener("click", async () => {
    go.disabled = true;
    const answered = await profileSettled();
    if (!foot.isConnected) return;
    update();
    if (profilePatternLeft()) return;
    // The preview of the latest edits failed, and says why above: moving on would lose them without a word.
    if (!answered) {
      profileShowRefusal();
      return;
    }
    // Boxes half filled in, with nothing else to save, say what to do with them.
    if (!profilePending && profileHolding() && profileRefused()) return;
    if (profilePending) profileSave(step, foot, go, error, onward);
    else onward();
  });
  foot.update = update;
  foot.onward = () => go.click();
  update();
  fill(foot, h("div", { class: "row" }, back, h("span", { class: "spacer" }), status, built ? discard : null, go), why.box, error);
  return foot;
}

// A file changed after the section opened, and the way to read it again.
const profileConflict = (said) => h("div", { class: "callout profile-conflict" },
  h("b", {}, said), " ",
  h("button", { class: "btn small", type: "button", onclick: profileReload }, "Reload"));

// Why the edits can't be saved as they are, in the footer. The review below the form reads it out, so this doesn't.
function profileFootWhy() {
  const box = h("div", { class: "profile-foot-why", hidden: true });
  let said = null;
  const update = () => {
    if (profileRefusal === said) return;
    said = profileRefusal;
    box.hidden = !said;
    // One a save was refused with says the same.
    if (said && said.status === 409 && box.parentElement) box.parentElement.querySelectorAll(":scope > .profile-conflict").forEach((el) => el.remove());
    fill(box, !said ? null : said.status === 409 ? profileConflict(said.message) : h("p", { class: "error" }, said.message));
  };
  return { box, update };
}

const PROFILE_SAVED = "Saved. The files as they were before are in History.";
const PROFILE_SAVED_REST = "Saved. What you've changed since you pressed Save isn't saved yet.";

// `then` runs after a save instead of drawing the section again, as Save and continue moves on to the next one.
async function profileSave(step, foot, button, error, then) {
  // Taken at once, so a second press while the preview comes back doesn't send the save twice.
  if (button.disabled) return;
  button.disabled = true;
  const answered = await profileSettled();
  while (profileSending) await profileSending;
  if (!foot.isConnected) return;
  if (profilePatternLeft()) {
    foot.update();
    return;
  }
  if (!answered || !profilePending) {
    foot.update();
    if (!answered || profileHolding()) profileShowRefusal();
    return;
  }
  if (!profileSaveAsks()) {
    foot.update();
    return;
  }
  error.textContent = "";
  foot.querySelectorAll(".code-prompt, .profile-conflict").forEach((el) => el.remove());
  const { extra, changes, count } = profilePending;
  // The files the form was made from, and each it has saved since as that save left it. profileData can have been read
  // again after another tab changed one, which these changes don't have in them.
  const made = profileMemo.saved || { data: profileFormData, versions: {}, count: 0 };
  const body = {
    ...extra, changes, based_on: { ...made.data.versions, ...made.versions }, step: step.id,
    reason: `${step.label}: ${profileCount(count, "change")}`,
  };
  const from = profileFrom(step);
  // The save covers what the section held here. It stays open to edit, and what comes after is an unsaved change.
  const sent = profileHeld();
  const memo = profileMemo;
  const saved = (data) => {
    const rest = profileHeldSince(sent);
    profileSaved(data);
    profilePending = null;
    // Gone to another view meanwhile, you stay there.
    const away = $("view-profile").hidden;
    const stays = then ? profileStays() : "";
    const onward = stays ? null : then;
    // The form was made from the files before this save, and what it holds is worked out from those (steps.draft). With
    // nothing more to save, it stays only while you're typing in it.
    const work = $("profile-view").querySelector(".profile-work");
    if (work && profileMemo === memo && (rest || (typingIn(work) && !away && !from && !onward))) {
      memo.saved = { data: made.data, versions: { ...made.versions, ...data.written }, count: made.count + count };
      Object.assign(step, profileSection(step.id));
      profileLanded(extra);
      profileRailAgain();
      if (!profileSettling) profileRedraft();
      $("profile-view").querySelector(".profile-foot").update();
      toast(rest ? PROFILE_SAVED_REST : stays || PROFILE_SAVED);
      return;
    }
    // Going back to a job checks its draft, and says both once it has (#662).
    if (!from || away) toast((!away && stays) || PROFILE_SAVED);
    if (away) renderProfile();
    else if (from) profileBackToJob(from, true);
    else if (onward) onward();
    else renderProfile();
  };
  const send = async (more) => {
    try {
      await profileWhileSaving(() => {
        foot.update();
        button.disabled = true;
        return api("/api/profile", { ...body, ...more });
      }, saved);
    } catch (err) {
      if (foot.isConnected) {
        foot.update();
        button.disabled = Boolean(foot.edited); // Off while a code is asked for.
      }
      throw err;
    }
  };
  const since = "What you've changed since the press isn't in what was sent. Save again to send it all.";
  try {
    await send();
  } catch (err) {
    if ($("view-profile").hidden) toast(`${step.label} isn't saved yet. Open it on Profile to see why.`);
    if (err.status === 428 && profileHeldSince(sent)) {
      // A code confirms what it was asked for, and there's more now.
      error.textContent = `Nothing is saved yet: it needs a code. ${since}`;
    } else if (err.status === 428) {
      // It loosens a check: the edits stay as they are until the code confirms them.
      const prompt = codePrompt(err.data, async (requestId, code) => {
        try {
          await send({ request_id: requestId, code });
        } catch (refused) {
          if (!profileHeldSince(sent)) throw refused;
          drop();
          error.textContent = `${refused.message} ${since}`;
        }
      }, () => { prompt.remove(); foot.edited = null; button.disabled = false; });
      const drop = () => { prompt.remove(); foot.edited = null; foot.update(); };
      button.disabled = true;
      foot.append(prompt);
      // The code confirms what was sent, so an edit made since takes it away, to be asked for again with that in it. One
      // made while the code is being checked waits for the answer.
      foot.edited = () => { if (!profileSending) drop(); };
    } else if (err.status === 409) {
      foot.append(profileConflict(err.message));
    } else error.textContent = err.message;
  }
}

// ---- One line of text that reads whole ----
// A fact or a headline is one line in its file and often longer than its box, whose hidden end was usually the number
// (#656). So it's a text area as tall as its words, wrapped, that takes no line break: Enter does nothing, as in the
// one-line box it replaces, and a pasted break is a space.
const lineBoxFit = (el) => {
  el.style.height = "auto";
  el.style.height = `${el.scrollHeight + el.offsetHeight - el.clientHeight}px`;
};

// Fitted when it's first laid out and whenever its width changes, such as the window's.
const lineBoxWidths = new WeakMap();
const lineBoxes = new ResizeObserver((entries) => entries.forEach(({ target }) => {
  if (!target.isConnected) lineBoxes.unobserve(target);
  else if (target.offsetWidth && lineBoxWidths.get(target) !== target.offsetWidth) {
    lineBoxWidths.set(target, target.offsetWidth);
    lineBoxFit(target);
  }
}));

// `onInput` is given its text at each edit.
function lineBox(value, attrs, onInput) {
  const el = h("textarea", { ...attrs, class: "line-box", rows: "1" });
  el.value = value;
  el.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) e.preventDefault(); });
  el.addEventListener("input", () => {
    if (/[\r\n]/.test(el.value)) {
      const flat = (text) => text.replace(/[\r\n]+/g, " ");
      const at = flat(el.value.slice(0, el.selectionEnd)).length;
      el.value = flat(el.value);
      el.setSelectionRange(at, at);
    }
    lineBoxFit(el);
    onInput(el.value);
  });
  lineBoxes.observe(el);
  return el;
}

// Start with your resume: a .docx, PDF or .txt resume read on this computer, with no AI, into Name and contact,
// Work history and Master resume. It shows what it read, with the lines it wasn't sure of, and each file's diff, and
// saves only when you say so, as one save that History keeps. It writes no achievements into facts.md.
const PROFILE_IMPORT_MAX = 5_000_000;  // As server.py's MAX_RESUME.
const PROFILE_IMPORT_TYPES = ".docx,.pdf,.txt";
const PROFILE_IMPORTS = ["history", "masters"];  // The sections that offer it while they're empty.

// Only while there's nothing to start from: Work history with no employer, or a master resume with nothing written.
const profileImportOffered = (step) => profileData.editable && PROFILE_IMPORTS.includes(step.id)
  && (step.id === "history" ? !profileData.timeline.employers.length : Boolean(profileData.resume_unwritten));

// Pick a resume… pressed somewhere else, as on To do: the same file picker, then Profile, whose card reads the file.
// The picker stays in the page, since To do is drawn again under it once a minute.
let profilePicked = null;
let profilePicker = null;
function profilePickResume() {
  if (!profilePicker) {
    profilePicker = h("input", { type: "file", accept: PROFILE_IMPORT_TYPES, hidden: true });
    profilePicker.addEventListener("change", () => {
      profilePicked = profilePicker.files[0] || null;
      profilePicker.value = "";
      if (profilePicked) showTab("profile");
    });
    document.body.append(profilePicker);
  }
  profilePicker.click();
}

// What was read, to hold against the resume: each job, each degree, and each line with a date or a school that's in neither.
function profileListed({ jobs, schools, left, other }) {
  const list = (rows) => h("ul", {}, rows.map((row) => h("li", {}, row)));
  return h("div", { class: "profile-import-listed" },
    h("div", {},
      h("b", {}, jobs.length ? `${profileCount(jobs.length, "job")} read` : "No jobs read"), list(jobs),
      h("b", {}, schools.length ? "Education read" : "No education read"), list(schools),
      other.length ? [h("b", {}, "In other sections, not read as jobs"), list(other)] : null),
    left.length ? h("div", { class: "callout warn" }, h("b", {}, "Not read as a job or a degree"),
      h("p", {}, "Each has a date, a length of time, a school or a degree. If one is a job or a degree that was missed, add it under Work history after saving."), list(left)) : null);
}

function profileImporter() {
  const box = h("section", { class: "panel profile-import", "aria-label": "Start with your resume" });
  const picker = h("input", { type: "file", accept: PROFILE_IMPORT_TYPES, hidden: true });
  const start = () => fill(box,
    h("h3", {}, "Start with your resume"),
    h("p", { class: "muted" }, "Pick a .docx, PDF or .txt file. Pyrite reads it on this computer, with no AI, and shows "
      + "what it found before anything is saved. The file isn't kept."),
    h("div", { class: "row" }, h("button", { class: "btn primary", type: "button", onclick: () => picker.click() }, "Pick a resume…")),
    picker);
  // Drawn again over what had the focus, so the focus goes to its button rather than the top of the page.
  const again = () => {
    start();
    box.querySelector("button").focus();
  };
  const failed = (message) => {
    again();
    box.append(h("p", { class: "error", role: "alert" }, message));
  };
  const open = (file) => {
    if (file.size > PROFILE_IMPORT_MAX) {
      failed(`${file.name} is too big to be a resume: the most Pyrite reads is ${PROFILE_IMPORT_MAX / 1_000_000} MB.`);
      return;
    }
    // What it would write is worked out from the files as they are now, and saved over those and no others.
    const { versions } = profileData;
    fill(box, h("p", { class: "muted" }, `Reading ${file.name}…`));
    const reader = new FileReader();
    reader.onerror = () => failed(`${file.name} couldn't be read from this computer.`);
    reader.onload = async () => {
      const data = String(reader.result).replace(/^data:[^,]*,/, "");
      try {
        const found = await api("/api/profile/import-resume", { name: file.name, data, based_on: versions });
        show({ ...found, versions });
      } catch (err) {
        failed(err.message);
      }
    };
    reader.readAsDataURL(file);
  };
  picker.addEventListener("change", () => {
    const file = picker.files && picker.files[0];
    picker.value = "";
    if (file) open(file);
  });
  // The preview is a page of its own, so it isn't read out: one line says what was read, and the focus goes to its heading.
  const show = (read) => {
    draw(read, read.names.length ? read.names[0] : { ...read, text: read.read.text });
    const rows = (read.read.text.split(/^## /m).find((part) => part.startsWith("Experience")) || "").split("\n");
    const many = (mark, what) => profileCount(rows.filter((row) => row.startsWith(mark)).length, what);
    const left = read.read.listed.left.length;
    announce(`Read ${read.read.file}: ${many("#### ", "job")}, ${many("- ", "bullet")}. ${left ? `${profileCount(left, "line")} with a date or a school ${
      left === 1 ? "isn't" : "aren't"} in a job or a degree. ` : ""}Review it below.`);
    box.querySelector("h3").focus();
  };
  // Which name goes on your documents, when the resume's isn't the one Pyrite has: every draft must open with it, so
  // saving writes the one picked everywhere (#610).
  const askName = (read, found) => (!read.names.length ? null : h("fieldset", { class: "profile-import-name" },
    h("legend", {}, "Which name goes on your documents?"),
    read.names.map((choice) => {
      const radio = h("input", { type: "radio", name: "import-name", checked: choice === found });
      radio.addEventListener("change", () => {
        draw(read, choice);
        box.querySelector("fieldset input:checked").focus();
      });
      return h("label", { class: "profile-choice" }, radio, h("span", {}, choice.name, " ",
        h("small", { class: "muted" }, choice.whose === "resume" ? "as on the resume" : "as Pyrite has it")));
    })));
  // `read` is the server's answer, and `found` what a save would write: with the name picked, where there's a choice.
  const draw = ({ read, names, versions }, found) => {
    const error = h("p", { class: "error", role: "alert" });
    const save = h("button", { class: "btn primary", type: "button", disabled: !found.count }, "Save these");
    const actions = h("div", { class: "row" }, save, h("button", { class: "btn", type: "button", onclick: again }, "Not now"));
    // The resume's claims aren't facts yet, so the next thing offered is drafting them from it (#529). The server keeps
    // the offer, with the text read, once the save goes through, so it lasts until you answer it (#550).
    const body = { changes: found.changes, based_on: versions, step: "masters", reason: `Imported from ${read.file}`,
      imported: { file: read.file, text: found.text.replace(/^[=@] /gm, "") } };
    let sent = "";
    const saved = (data) => {
      const rest = profileHeldSince(sent);
      profileSaved(data);
      profilePending = null;
      // What you've typed in the section since stays on show, where it says the files changed under it.
      if (rest) {
        toast("Saved the import. What you've typed here since isn't saved: copy it, then reload the section.");
        if (!profileSettling) profileRedraft();
        return;
      }
      toast(PROFILE_SAVED);
      renderProfile();
      profileShowImported();
    };
    const send = (more) => profileWhileSaving(() => api("/api/profile", { ...body, ...more }), saved);
    save.addEventListener("click", async () => {
      // Saving draws the section again, as any save does, so edits not yet saved there would go.
      if (profilePending && !window.confirm(`Save the import? ${profileCount(profilePending.count, "unsaved change")} to this section will be lost.`)) return;
      save.disabled = true;
      error.textContent = "";
      box.querySelectorAll(".code-prompt").forEach((el) => el.remove());
      sent = profileHeld();
      try {
        await send();
      } catch (err) {
        if (err.status === 428) {
          const prompt = codePrompt(err.data, (requestId, code) => send({ request_id: requestId, code }),
            () => { prompt.remove(); save.disabled = false; });
          box.append(prompt);
        } else {
          error.textContent = err.message;
          save.disabled = false;
        }
      }
    });
    fill(box,
      h("h3", { tabindex: "-1" }, `What Pyrite read from ${read.file}`),
      askName({ read, names, versions }, found),
      profileListed(read.listed),
      h("div", { class: "prose markdown profile-import-read" }, resumeDrawn(found.text, { below: 2 })),
      read.notes.length ? h("div", { class: "callout warn" }, h("b", {}, "Check these lines, which it wasn't sure of"),
        h("ul", {}, read.notes.map((note) => h("li", {}, note)))) : null,
      found.count ? h("p", {}, "Saving makes it your master resume, and fills in Name and contact and Work history where "
        + "they're empty. Turning its achievements into facts comes next.")
        : h("p", { class: "muted" }, "Your files already say all of this, so there's nothing to save."),
      profileReview(found, null),
      actions, error);
  };
  start();
  if (profilePicked) {
    const file = profilePicked;
    profilePicked = null;
    open(file);
  }
  return box;
}

// After Save these: the resume is in, but its claims aren't facts yet, and drafts may only claim facts. Import facts
// drafts lines from the same resume, which beats retyping each one on Achievements, and still leaves every line to you.
// The server keeps the offer, as profileData.resume_offer, { file, text }, until you answer it, so a tab change or a
// reload doesn't lose it (#550), and To do lists it under Finish setup meanwhile.
function profileImportedOffer(step) {
  const done = profileData.resume_offer;
  // On the hub, and the sections the import is offered on or leads to: elsewhere it would follow you round the tab.
  if (!done || !profileData.editable || (step && !["history", "masters", "achievements"].includes(step.id))) return null;
  const go = async (answer, at) => {
    try {
      profileSaved(await api("/api/profile/resume-offer", { answer }));
    } catch (err) {
      toast(err.message);
      return;
    }
    if (at) {
      profileGo(at);
      return;
    }
    renderProfile();
    // The offer's gone from under the focus, so it's said, and focus goes to the page's heading rather than nowhere.
    announce(`Put away. Import facts, under Profile, still drafts fact lines from ${done.file} whenever you want.`);
    const head = $("profile-view").querySelector("h1, h2");
    if (head) {
      head.tabIndex = -1;
      head.focus();
    }
  };
  // Drafting doesn't answer the offer: Import facts opens with the resume in its box, and the offer stands until lines
  // are drafted from it, so a run that fails, or leaving first, loses nothing (r4 adversarial 5, QA 7).
  const draft = () => {
    const memo = (profileFactMemos.import_facts ||= { kept: {}, answers: {} });
    memo.pasted = done.text;
    memo.focusBox = true;
    profileGo("import_facts");
  };
  return h("section", { class: "panel profile-imported", "aria-label": "Next: your achievements" },
    h("h3", {}, `${done.file} is saved. Next, your achievements`),
    h("p", {}, "Drafts may only claim what's in your facts, and the resume's achievements aren't there yet. Draft fact lines "
      + "from this resume: Claude reads it, with no tools, and suggests lines; you keep, edit or drop each one. "
      + "Nothing goes into facts.md until you keep it and save."),
    h("div", { class: "row" },
      h("button", { class: "btn primary", type: "button", onclick: draft }, "Draft fact lines from this resume"),
      h("button", { class: "btn", type: "button", onclick: () => go("hand", "achievements") }, "Write them by hand"),
      h("button", { class: "btn", type: "button", onclick: () => go("not_now", "") }, "Not now")),
    h("p", { class: "muted" }, `Drafting: ${spendShort("fact_import") || "One Claude call."} It's counted on the Claude usage panel. The resume is put in the box on Import facts for you to start it.`, " ", sendsLine("fact_import")));
}

// The offer, brought into view once it's drawn: the page was scrolled down the preview to Save these, which would leave
// it above the window, with Open Achievements, the path it replaces, in sight instead. Its first button takes the focus.
function profileShowImported() {
  const offer = document.querySelector(".profile-imported");
  if (!offer) return;
  offer.scrollIntoView({ block: "start" });
  const first = offer.querySelector("button");
  if (first) first.focus({ preventScroll: true });
}

// Whatever the section drawn last still sends or answers from here on changes nothing.
function profileForget() {
  profileGeneration += 1;
  profileSettling = null;
  profileDrafting = () => false;
  profileHolding = () => false;
  profileAddBoxes = [];
  profileSaveAsks = () => true;
  profileRefused = () => false;
  profileRefusal = null;
  profileEdits = () => "";
  profileRedraft = () => {};
  profileLanded = () => {};
  profileStays = () => "";
}

// A section's page: the list of sections beside its name, and what's under the name. Returns its heading, and whether
// the box of sections had the focus, which it keeps as an arrow key in it changes the section, so the next one goes on
// from there (#683).
function profileFrame(root, step, ...body) {
  const heading = h("h2", { tabindex: "-1" }, step.label);
  const inBox = Boolean(document.activeElement && document.activeElement.matches(".profile-rail-select"));
  const list = root.querySelector(".profile-rail");
  const listAt = list ? list.scrollTop : 0;
  fill(root, h("div", { class: "profile-step" },
    profileRail(step),
    h("div", { class: "profile-stage" },
      h("header", { class: "profile-stage-head" },
        profileGuiding() ? h("p", { class: "eyebrow" }, `Setup · ${step.group} · ${step.required ? "required" : "optional"}`) : null,
        heading, h("p", { class: "muted" }, step.why)),
      ...body)));
  profileRailKeep(root.querySelector(".profile-rail"), listAt);
  if (inBox) root.querySelector(".profile-rail-select").focus({ preventScroll: true });
  return { heading, inBox };
}

function renderProfileStep(root, step) {
  const def = profileSteps[step.id];
  profileForget();
  // A section that only shows what it finds, such as Tools check, has nothing to save.
  const foot = profileFoot(step, Boolean(def) && !def.readOnly);
  let drawn = { main: profileFallback(step) };
  if (def) {
    if (!profilePending || profileMemo.step !== step.id) profileMemo = { step: step.id };
    const ctx = {
      // A form with edits left after a save goes on from the files it was made from.
      data: profileMemo.saved ? profileMemo.saved.data : profileData, step, editable: profileData.editable, memo: profileMemo,
      change(changes, count, extra) {
        profilePending = count ? { changes, count, extra: extra || {} } : null;
        foot.update();
      },
      typing() {
        if (foot.edited) foot.edited();
        foot.update();
      },
      // Save and continue, for an answer in the section that does the same (#680).
      onward() { if (foot.onward) foot.onward(); },
    };
    profileFormData = ctx.data;
    profileOpening = true;
    try {
      drawn = def.render(ctx);
      if (lookOn) lookStep(step, drawn);
    } catch (err) {
      drawn = { main: h("p", { class: "error", role: "alert" }, `This section couldn't be shown: ${err.message}`) };
    } finally {
      profileOpening = false;
    }
  }
  // A section without its own editor already says how to change it by hand, so only the others add that here.
  const byHand = def && step.meanwhile ? h("p", { class: "muted" }, withCode(step.meanwhile)) : null;
  const { heading, inBox } = profileFrame(root, step,
    h("div", { class: `profile-work${drawn.aside ? "" : " wide"}` },
      h("div", { class: "profile-main" }, profileImportedOffer(step), profileImportOffered(step) ? profileImporter() : null, drawn.main),
      drawn.aside ? h("aside", { class: "profile-aside" }, drawn.aside) : null),
    step.writes.length || byHand ? h("details", { class: "profile-writes" }, h("summary", {}, "Where this goes"),
      step.writes.length ? h("ul", {}, step.writes.map((line) => h("li", {}, line))) : null, byHand) : null,
    foot);
  // Any other way to a new section gives its heading focus, so a screen reader announces where you are.
  // One with a single thing left to fill in starts there instead.
  if (!inBox && (document.activeElement === document.body || root.contains(document.activeElement) || !document.activeElement)) {
    if (drawn.focus) drawn.focus.focus();
    else heading.focus({ preventScroll: true });
  }
}
