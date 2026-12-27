"use strict";
// Gaps to answer: requirements the drafts keep calling gaps, from the numbered "Gaps to prepare for" lists in each
// application's notes, grouped by the server with no AI. A new one waits in triage. Each answer says how big the gap
// still is, or that it's no real gap, and one list holds them all, filtered by size, so nothing you've settled goes out
// of reach. You can size them by hand, one or many at a time, or work through them with your agent (gap_chat.js): both
// fill the same answers, which go through the usual save, with its diff and History. What's recorded as answered follows
// what the save actually put in facts.md. Only putting one back in triage is sent at once.

// How the section is being looked at. It outlives a save, which draws the section again, and lasts until the page reloads.
const gapLook = { mode: "hand", filter: "triage", once: false, picked: new Set(), size: "", note: "" };
const GAP_NEW_SECTION = "\u0000new";

// The states in the order they're shown: triage, the sizes that are still gaps, then what's settled.
const gapStates = (found) => {
  const settled = ["yes", "dismissed"];
  return [{ id: "triage", label: "Triage", help: "New gaps, which nobody has sized yet." }, ...found.sizes.filter((s) => !settled.includes(s.id)), ...found.sizes.filter((s) => settled.includes(s.id))];
};
const gapLabel = (found, id) => (gapStates(found).find((s) => s.id === id) || { label: id }).label;

// An answer as the form holds it. `how` says what shows it: a fact you write, a line facts.md already has, or nothing.
function gapAnswer(ctx, group, size, more) {
  const titles = gapFactSections(ctx);
  const before = group.answer || {};
  const line = group.fact || "";
  return { answer: size, how: line ? "line" : size === "yes" ? "new" : "none", fact: line, text: "", section: titles[0] || GAP_NEW_SECTION, newSection: "",
    lack: before.answer === "no" ? (before.lines || [])[0] || group.name : group.unsupported || group.name, note: before.answer === size ? before.reason || "" : "", ...more };
}

const gapFactSections = (ctx) => ctx.data.sections.filter((s) => s.kind === "facts").map((s) => s.title);

// The same as the server takes it. A fact typed that facts.md already has is that line, not a new one.
function gapSent(ctx, id, a) {
  const takes = !["no", "dismissed"].includes(a.answer);
  const typed = takes && a.how === "new" ? a.text : "";
  const have = typed.trim() ? ctx.data.sections.filter((s) => s.kind === "facts").flatMap((s) => s.items.map((i) => i.text.replace(/\s*\{#[\w-]+\}\s*$/, "")))
    .find((line) => line === typed.trim()) : "";
  return { id, answer: a.answer,
    text: a.answer === "no" ? a.lack : have ? "" : typed,
    section: a.section === GAP_NEW_SECTION ? a.newSection : a.section,
    note: a.answer === "yes" || a.answer === "no" ? "" : a.note,
    fact: takes && a.how === "line" ? a.fact : have || "" };
}

// The boxes for one answer: its size, and what that size needs. `changed(now)` is told of each edit, `redraw` when the
// size changes what else is on show, and `clear` takes the answer back. Opened on an answer to change, it's no edit
// until something in it changes: `same` says so.
function gapEditor(ctx, group, a, { changed: tell, redraw, clear, done }) {
  const changed = (now) => { a.same = false; tell(now); };
  const found = ctx.data.gaps;
  const off = !ctx.editable;
  const about = (what) => `${what}: ${group.label}`;
  // h() wires only onclick, and the page's content security policy refuses inline handlers, so the rest are added here.
  const on = (el, type, handler) => { el.addEventListener(type, handler); return el; };
  const typed = (key, attrs) => lineBox(a[key], { disabled: off, ...attrs }, (text) => {
    a[key] = text;
    changed();
  });
  const picked = (options, now, label, take) => on(h("select", { disabled: off, "aria-label": label },
    options.map(([value, text]) => h("option", { value, selected: value === now }, text))), "change", (e) => take(e.target.value));

  const size = found.sizes.find((s) => s.id === a.answer);
  const parts = [profileField("How big the gap is", picked(found.sizes.map((s) => [s.id, s.label]), a.answer, about("How big the gap is"), (value) => {
    // What's missing isn't why it's no gap, so each keeps its own words.
    if ((value === "dismissed") !== (a.answer === "dismissed")) [a.note, a.other] = [a.other || "", a.note];
    a.answer = value;
    if (a.from) a.from.saved = value; // The proposal it came from is saved once this is.
    if (value === "yes" && a.how === "none") a.how = "new";
    changed(true);
    redraw();
  }), size.help)];
  if (a.answer === "no") {
    parts.push(profileField("What you haven't done", typed("lack", { "aria-label": about("What you haven't done") }),
      "Added under Unsupported in facts.md, the list of what drafts can't claim. To have the assay block it as a claim too, add it on Off limits."));
  } else if (a.answer !== "dismissed") {
    const lines = [...new Set([a.fact, group.fact, group.hint].filter(Boolean))];
    const how = [...lines.map((line, n) => [`line${n}`, `Already in your facts: ${line}`]), ["new", "A fact I'll write"],
      ...(a.answer === "yes" ? [] : [["none", "Nothing to add"]])];
    parts.push(profileField(a.answer === "yes" ? "What shows it" : "What you have done", picked(how, a.how === "line" ? `line${lines.indexOf(a.fact)}` : a.how,
      about("What shows it"), (value) => {
        a.how = value.startsWith("line") ? "line" : value;
        if (a.how === "line") a.fact = lines[Number(value.slice(4))];
        changed(true);
        redraw();
      })));
    if (a.how === "new") {
      const custom = typed("newSection", { placeholder: "New section's title", hidden: a.section !== GAP_NEW_SECTION, "aria-label": about("New section's title") });
      parts.push(profileField("The fact, as a draft could use it", typed("text", { placeholder: "What you did, where, and a number if there is one",
        "aria-label": about("What you did") }), "Only what you could back up in an interview. It's added to facts.md as you write it."),
      profileField("Section of facts.md", picked([...gapFactSections(ctx).map((title) => [title, title]), [GAP_NEW_SECTION, "A new section…"]], a.section,
        about("Section of facts.md"), (value) => {
          a.section = value;
          custom.hidden = value !== GAP_NEW_SECTION;
          changed(true);
        })), custom);
    }
  }
  if (!["yes", "no"].includes(a.answer)) {
    const na = a.answer === "dismissed";
    parts.push(profileField(na ? "Why it isn't one" : "What's still missing", typed("note", { "aria-label": about(na ? "Why it isn't one" : "What's still missing"),
      placeholder: na ? "Such as: a decision, not a skill" : "Such as: not in a shipped product yet" }),
    "Optional. Kept in facts.md as a note the drafter reads, which approves nothing."));
  }
  return h("div", { class: "stack gap-editor" }, parts,
    h("div", { class: "row" }, done ? h("button", { class: "btn small", type: "button", onclick: done }, "Done") : null,
      h("button", { class: "btn small", type: "button", onclick: clear }, done ? "Undo" : "Leave it as it was")));
}

profileStep("gaps", {
  render(ctx) {
    const found = ctx.data.gaps || { groups: [], applications: 0, ask_from: 2, sizes: [] };
    const memo = ctx.memo;
    if (!memo.form) memo.form = { answers: {} };
    const form = memo.form;
    const off = !ctx.editable;
    const review = h("div", { class: "profile-review" }, profileReview(null));
    const error = h("p", { class: "error", role: "alert" });
    const on = (el, type, handler) => { el.addEventListener(type, handler); return el; };

    const wanted = () => Object.entries(form.answers).filter(([, a]) => !a.same).map(([id, a]) => gapSent(ctx, id, a));
    const send = profileDrafter(ctx, (result, err) => {
      profileShowReview(review, result, err);
      if (!result) return;
      ctx.change(result.changes, result.count, { answers: wanted().filter((sent) => form.answers[sent.id].onFile !== JSON.stringify(sent)) });
      // With nothing to save yet, such as a gap closed with no fact, what it waits for is still said.
      if (!result.count && result.notes.length) {
        fill(review, h("div", { class: "callout info" }, h("b", {}, "Nothing to save yet"), h("ul", {}, result.notes.map((note) => h("li", {}, withCode(note))))));
      }
    });
    const changed = (now) => send({ answers: wanted() }, now);
    // An answer that's been saved is on file, and isn't recorded twice, unless it's changed after that.
    const isUnsaved = (id) => Boolean(form.answers[id] && !form.answers[id].same && form.answers[id].onFile !== JSON.stringify(gapSent(ctx, id, form.answers[id])));
    const unsavedMarks = new Map();
    profileStays = () => (gapChatWaits() ? "Saved. You're still on Gaps to answer, since your chat isn't finished." : "");
    profileLanded = ({ answers = [] }) => {
      answers.forEach((sent) => { if (form.answers[sent.id]) form.answers[sent.id].onFile = JSON.stringify(sent); });
      unsavedMarks.forEach((mark, id) => { mark.hidden = !isUnsaved(id); });
    };

    // Only the gaps on show here: one its own notes call settled was never a question.
    const groups = found.groups.filter((g) => g.size !== "known");
    const rare = (g) => g.size === "triage" && g.count < found.ask_from;
    const ids = new Set(groups.map((g) => g.id));
    [...gapLook.picked].forEach((id) => { if (!ids.has(id)) gapLook.picked.delete(id); });

    // Back in triage takes the answer's note out of facts.md, which changes nothing the assay approves, so it doesn't wait for Save.
    const reopen = async (group, button) => {
      error.textContent = "";
      button.disabled = true;
      try {
        profileData = await api("/api/gaps", { action: "forget", id: group.id });
        delete form.answers[group.id];
        toast("Back in triage.");
        renderProfile();
      } catch (err) {
        error.textContent = err.message;
        button.disabled = false;
      }
    };

    const members = (group) => h("details", { class: "gap-notes" },
      h("summary", {}, `What the notes said (${profileCount(group.count, "application")})`),
      h("ul", {}, group.members.map((m) => h("li", {},
        h("b", {}, m.title), " ", m.sent ? pill("", "sent") : null, m.kind === "silent" ? pill("info", "not in your facts") : null,
        h("p", { class: "muted" }, m.text)))));

    const pick = (group) => {
      if (off) return null;
      const box = h("input", { type: "checkbox", "aria-label": `Select ${group.label}` });
      box.checked = gapLook.picked.has(group.id);
      return on(box, "change", () => {
        if (box.checked) gapLook.picked.add(group.id);
        else gapLook.picked.delete(group.id);
        drawBulk();
      });
    };

    // What an answer kept, on one line.
    const kept = (group) => {
      const answer = group.answer;
      if (!answer) return "Under Unsupported in your facts, the list of what drafts can't claim";
      return [String(answer.at).slice(0, 10), (answer.lines || []).length ? `“${answer.lines[0]}”` : "", answer.reason || ""].filter(Boolean).join(" · ");
    };

    const row = (group) => {
      const box = h("section", { class: "gap-row", "aria-label": group.label });
      const draw = (land) => {
        const a = form.answers[group.id];
        const unsaved = pill("info", "not saved yet");
        unsaved.hidden = !isUnsaved(group.id);
        unsavedMarks.set(group.id, unsaved);
        const silent = group.kinds.silent || 0;
        const triage = group.size === "triage";
        const clear = () => {
          delete form.answers[group.id];
          changed(true);
          draw("select, button");
        };
        const folded = Boolean(a && a.folded);
        const open = () => {
          form.answers[group.id] = gapAnswer(ctx, group, group.size, { same: true });
          draw("select");
        };
        const choose = on(h("select", { disabled: off, "aria-label": `How big the gap is: ${group.label}` },
          h("option", { value: "" }, gapLabel(found, "triage")), found.sizes.map((s) => h("option", { value: s.id }, s.label))), "change", (e) => {
          form.answers[group.id] = gapAnswer(ctx, group, e.target.value);
          changed(true);
          draw("select");
        });
        fill(box,
          h("div", { class: "row gap-head" }, pick(group), h("h3", { class: "profile-sub" }, group.label),
            pill(group.count >= 3 && triage ? "warn" : "", profileCount(group.count, "application")),
            group.raised_again ? pill("warn", "raised again since", "Notes written after your answer call it a gap again.") : null,
            unsaved, h("span", { class: "spacer" }),
            a ? null : triage ? choose : h("button", { class: "btn small", type: "button", disabled: off, "aria-label": `Edit ${group.label}`, onclick: open }, "Edit"),
            // A complete gap's line stays under Unsupported, so it can't go back until Edit says something else.
            a || triage || !group.answer || group.size === "no" ? null : h("button", { class: "btn small", type: "button", disabled: off, "aria-label": `Back to triage: ${group.label}`,
              onclick: (e) => reopen(group, e.currentTarget) }, "Back to triage")),
          triage ? null : h("p", { class: "muted gap-kept" }, kept(group)),
          triage && group.why ? h("p", { class: "gap-why" }, group.why) : null,
          triage && silent ? h("small", { class: "muted" }, `In ${silent} of them the notes only say your facts don't mention it, so you may have done it.`) : null,
          triage && group.hint ? h("small", {}, h("b", {}, "Your facts may already cover this: "), group.hint) : null,
          folded ? h("div", { class: "row" }, h("span", {}, "To ", h("b", {}, gapLabel(found, a.answer)), a.note ? `: ${a.note}` : ""),
            h("button", { class: "btn small", type: "button", "aria-label": `Edit ${group.label}`, onclick: () => { a.folded = false; draw("select"); } }, "Edit"),
            h("button", { class: "btn small", type: "button", "aria-label": `Leave ${group.label} as it was`, onclick: clear }, "Undo")) : null,
          a && !folded ? gapEditor(ctx, group, a, { changed: (now) => { unsaved.hidden = !isUnsaved(group.id); changed(now); }, redraw: () => draw("select"), clear }) : null,
          triage || a ? members(group) : null);
        const next = land && box.querySelector(land);
        if (next) next.focus({ preventScroll: true });
      };
      draw();
      return box;
    };

    // ---- the list ----
    const chips = h("div", { class: "chip-row", role: "group", "aria-label": "Show gaps that are" });
    const meaning = h("p", { class: "muted gap-meaning" }); // What the size on show means, in plain words.
    const bulk = h("div", { class: "gap-bulk" });
    const list = h("div", { class: "gap-list" });
    const inFilter = () => groups.filter((g) => g.size === gapLook.filter);
    const shown = () => inFilter().filter((g) => gapLook.once || !rare(g));

    const drawChips = () => fill(chips, gapStates(found).map((state) => {
      const count = groups.filter((g) => g.size === state.id && !rare(g)).length;
      if (!count && state.id !== gapLook.filter && state.id !== "triage") return null;
      return h("button", { class: "chip", type: "button", "data-size": state.id, "aria-pressed": String(state.id === gapLook.filter), onclick: () => {
        gapLook.filter = state.id;
        gapLook.picked.clear();
        drawAll();
        chips.querySelector("[aria-pressed=true]").focus();
      } }, state.label, h("span", { class: "chip-count" }, String(count)));
    }));

    // Several at once. Closed isn't offered, since each one needs a fact of its own.
    const drawBulk = () => {
      const rows = shown();
      const chosen = rows.filter((g) => gapLook.picked.has(g.id));
      if (off || !rows.length) { fill(bulk); return; }
      const all = h("input", { type: "checkbox" });
      all.checked = chosen.length === rows.length;
      all.indeterminate = Boolean(chosen.length) && !all.checked;
      on(all, "change", () => {
        rows.forEach((g) => (all.checked ? gapLook.picked.add(g.id) : gapLook.picked.delete(g.id)));
        drawBulk();
        drawList();
        const again = bulk.querySelector("input");
        if (again) again.focus();
      });
      const sizes = found.sizes.filter((s) => s.id !== "yes");
      const size = on(h("select", { "aria-label": "Set the selected gaps to" }, h("option", { value: "" }, "Set them to…"),
        sizes.map((s) => h("option", { value: s.id, selected: s.id === gapLook.size }, s.label))), "change", (e) => { gapLook.size = e.target.value; go.disabled = !gapLook.size; });
      const note = on(h("input", { type: "text", value: gapLook.note, maxlength: 300, placeholder: "A note to keep with each (optional)",
        "aria-label": "A note to keep with each" }), "input", (e) => { gapLook.note = e.target.value; });
      const go = h("button", { class: "btn small", type: "button", disabled: !gapLook.size, onclick: () => {
        chosen.forEach((g) => {
          const had = form.answers[g.id];
          if (had && had.from) had.from.saved = gapLook.size;
          const note = gapLook.note.trim() ? { note: gapLook.note.trim() } : {};
          form.answers[g.id] = had ? { ...had, same: false, folded: true, answer: gapLook.size, ...note }
            : gapAnswer(ctx, g, gapLook.size, { folded: true, ...note });
        });
        gapLook.picked.clear();
        gapLook.size = gapLook.note = "";
        changed(true);
        drawAll();
        toast(`${profileCount(chosen.length, "gap")} changed. Save to keep ${chosen.length === 1 ? "it" : "them"}.`);
      } }, "Set");
      fill(bulk, h("label", { class: "row" }, all, chosen.length ? `${chosen.length} selected` : `Select all ${rows.length}`),
        chosen.length ? [size, note, go, h("button", { class: "btn small", type: "button", onclick: () => {
          if (gapChat.started) toast("Here's the chat you have going. Start a new one to work on the gaps you selected.");
          else {
            gapChat.gaps = [];
            if (chosen.length > GAP_CHAT_MOST) toast(`One chat takes up to ${GAP_CHAT_MOST} gaps, so it has the first ${GAP_CHAT_MOST} of the ${chosen.length} you selected.`);
          }
          gapLook.mode = "agent";
          renderMode();
        } }, "Work on these with my agent")] : null);
    };

    const drawList = () => {
      const rows = shown();
      const once = inFilter().filter(rare).length;
      const none = gapLook.filter !== "triage" ? "None of your gaps are this size now."
        : !found.applications ? "No application has notes yet. Each tailored draft lists its gaps there, and the ones that recur show up here."
        : once ? "No new gap has come up in more than one application." : "No new gaps to size. A gap new to your notes will show up here.";
      fill(list, rows.length ? rows.map(row) : h("p", { class: "muted" }, none),
        once ? h("div", {}, h("button", { class: "btn small gap-once", type: "button", "aria-expanded": String(gapLook.once), onclick: () => {
          gapLook.once = !gapLook.once;
          drawBulk();
          drawList();
          list.querySelector(".gap-once").focus();
        } }, gapLook.once ? "Hide the gaps raised once" : `Show ${profileCount(once, "gap")} raised by one application`)) : null);
    };
    const drawAll = () => { drawChips(); meaning.textContent = gapStates(found).find((s) => s.id === gapLook.filter).help; drawBulk(); drawList(); };

    // ---- the two ways to work ----
    const modes = h("div", { class: "chip-row", role: "group", "aria-label": "How to work on them" });
    const body = h("div", { class: "stack" });
    const renderMode = () => {
      const mode = (id, label) => h("button", { class: "chip", type: "button", "data-mode": id, "aria-pressed": String(gapLook.mode === id), onclick: () => {
        gapLook.mode = id;
        renderMode();
        modes.querySelector("[aria-pressed=true]").focus();
      } }, label);
      fill(modes, mode("hand", "By hand"), mode("agent", "Work with my agent"));
      if (gapLook.mode === "agent") fill(body, gapChatPanel(ctx, { form, groups, changed }));
      else {
        drawAll();
        fill(body, chips, meaning, bulk, list);
      }
    };
    renderMode();

    changed(true);
    return {
      main: h("div", { class: "stack profile-form" },
        h("p", { class: "muted" }, `From the “Gaps to prepare for” lists in ${profileCount(found.applications, "application")}' notes, most often raised first. `
          + "Gaps are grouped by their wording, and each shows what the notes said, so check a group is one question before you answer it."),
        modes, body, error, review),
      aside: h("div", { class: "panel stack" }, h("h2", {}, "The sizes"),
        h("dl", { class: "gap-sizes" }, h("div", {}, h("dt", {}, gapLabel(found, "triage")), h("dd", {}, "New. Say how big each one really is, or that it isn't a gap.")),
          gapStates(found).slice(1).map((s) => h("div", {}, h("dt", {}, s.label), h("dd", {}, s.help)))),
        h("p", { class: "muted" }, "Drafts you haven't sent that list the gap are flagged on the to-do list for rework. Sent applications are records and stay as they are.")),
    };
  },
});
