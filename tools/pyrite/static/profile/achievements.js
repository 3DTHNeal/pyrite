"use strict";
// Achievements: the themed sections of facts.md, a fact at a time, and a builder that turns what you did into one fact
// line. Drafts may only claim what's here. Where a result was measured is saved as a wording rule in run-notes.md, which
// drafts are asked to keep.

// As many blocked lines as are added at once: a draft with more needs rewriting more than a fact for each.
const BLOCKED_LINES_ADDED = 10;
let factClashIds = 0;

// Puts the blocked lines waiting in profileFactsToAdd into the form, and returns the note that says what was added and
// where, and what wasn't, with the items it's about in the order the page shows them. The first gets focus, and the note
// goes right above it, so both are in view.
function addBlockedLines(form) {
  const offered = profileFactsToAdd.filter((line) => !line.against);
  const lines = offered.slice(0, BLOCKED_LINES_ADDED);
  const into = [];
  const about = new Set();
  let already = 0;
  for (const line of lines) {
    const has = form.sections.flatMap((s) => s.items).find((item) => item.text === line.text);
    if (has) {
      already += 1;
      about.add(has);
      continue;
    }
    let section = form.sections.find((s) => s.title === line.section) || form.sections[0];
    if (!section) {
      section = { line: null, title: "Achievements", items: [], under: {} };
      form.sections.push(section);
    }
    const item = { line: null, text: line.text, blocked: true, clash: line.facts };
    const beside = section.items.findIndex((other) => line.facts.includes(other.text));
    section.items.splice(beside < 0 ? section.items.length : beside + 1, 0, item);
    into.push(section.title || "a new section");
    about.add(item);
  }
  const added = into.length;
  const said = [];
  if (added) {
    said.push(`${added === 1 ? "The line from the blocked draft is" : `${added} lines from the blocked draft are`} added, under ${listed([...new Set(into)])}. `
      + `Change ${added === 1 ? "it" : "each"} to say only what's true. Nothing is saved until you press Save.`);
  }
  if (already) {
    said.push(`${already === 1 ? (added ? "1 more line is" : "The line from the blocked draft is") : `${already} lines are`} in your fact bank already. Go back to the job to check the draft against it.`);
  }
  const places = (left) => [...new Set(left.map((line) => line.file))].map((file) => {
    const at = left.filter((line) => line.file === file).map((line) => line.line);
    return `${file}, ${at.length === 1 ? "line" : "lines"} ${listed(at)}`;
  }).join("; ");
  const left = offered.slice(BLOCKED_LINES_ADDED);
  if (left.length) said.push(`Not added: ${places(left)}.`);
  const against = profileFactsToAdd.filter((line) => line.against);
  if (against.length) said.push(`Not added, since your fact bank says otherwise: ${places(against)}.`);
  return { note: h("div", { class: "callout info", role: "status" }, said.join(" ")),
    items: form.sections.flatMap((s) => s.items).filter((item) => about.has(item)) };
}

profileStep("achievements", {
  render(ctx) {
    const data = ctx.data;
    const memo = ctx.memo;
    if (!memo.form) {
      memo.form = {
        sections: data.sections.filter((s) => s.kind === "facts").map((s) => ({
          line: s.line, title: s.title,
          // A fact's id, which a draft cites it by, is kept by the server through an edit and only shown here.
          items: s.items.filter((i) => i.level === 0).map((i) => ({ line: i.line, text: i.text, id: i.id || "" })),
          // Lines under a fact stay with it. They're shown, not edited here.
          under: Object.fromEntries(s.items.filter((i) => i.level === 0).map((i) => [i.line,
            s.items.filter((c) => c.level > 0 && c.line > i.line && !s.items.some((p) => p.level === 0 && p.line > i.line && p.line < c.line)).map((c) => c.text)])),
        })),
        wording: [],
        giveIds: false,
        builder: { role: "", did: "", before: "", after: "", where: "", section: 0 },
      };
    }
    const form = memo.form;
    const off = !ctx.editable;
    const review = h("div", { class: "profile-review" }, profileReview(null));
    const built = h("div", { "aria-live": "polite" });
    const rules = h("ul", { class: "profile-rules" });
    let composed = null;
    const send = profileDrafter(ctx, (result, err) => {
      profileShowReview(review, result, err);
      if (result) {
        const clashes = result.preview.clashes || [];
        everyItem().forEach((item) => {
          if (item.blocked) item.clash = (clashes.find((found) => found.text === item.text.trim()) || {}).facts || [];
        });
        markClashes();
        composed = result.preview.builder;
        showBuilt();
        fill(rules, result.preview.wording.length ? result.preview.wording.map((rule) => h("li", {}, rule))
          : h("li", { class: "muted" }, "No wording rules yet."));
      }
    });
    const changed = (now) => send({
      sections: form.sections.map((s) => ({ line: s.line, title: s.title, items: s.items.map((i) => ({ line: i.line, text: i.text, blocked: i.blocked })) })),
      wording: form.wording.map((w) => ({ keep: w.keep, fact: w.item.text })),
      builder: form.builder,
      ids: form.giveIds,
    }, now);

    const list = h("div", { class: "stack" });
    let focus = null;
    // Lines from a blocked draft, sent here to be made facts (#569, #585): each in the section it fits, beside a fact it
    // disagrees with, with focus on the first, for you to make true and save. Nothing is saved from here.
    let added = null;
    if (profileFactsToAdd.length && !off) {
      added = addBlockedLines(form);
      focus = added.items[0] || null;
      memo.from = profileFactsFrom;
    }
    profileFactsToAdd = [];
    profileFactsFrom = null;
    // Each line from a blocked draft that gives another number for something a fact does, with those facts, as they stand
    // in the form: the preview says which, so changing either line takes the mark off (#629).
    const everyItem = () => form.sections.flatMap((s) => s.items);
    const clashing = () => {
      const held = new Set(form.sections.flatMap((s) => [...s.items.map((i) => i.text.trim()), ...Object.values(s.under).flat()]));
      return everyItem().map((item) => ({ item, rivals: (item.clash || []).filter((text) => held.has(text) && text !== item.text.trim()) }))
        .filter(({ rivals }) => rivals.length);
    };
    // Each without its own full stop, since the sentence it's quoted in has one.
    const quoted = (texts) => texts.map((text) => `“${text.replace(/[.\s]+$/, "")}”`).join(" and ");
    // Both are marked, and the new one says so (#585).
    const markClashes = () => {
      const found = clashing();
      const disputed = new Set(found.flatMap(({ rivals }) => rivals));
      everyItem().filter((item) => item.row).forEach((item) => {
        const own = found.find((clash) => clash.item === item);
        item.row.classList.toggle("clash", Boolean(own) || disputed.has(item.text.trim()));
        if (!item.note) return;
        item.note.hidden = !own;
        item.note.textContent = own ? `Your facts also say ${quoted(own.rivals)}. If they measure the same thing, keep only the true one.` : "";
      });
    };
    // Either number would pass in every later draft, so a save that keeps both asks first (#629).
    profileSaveAsks = () => {
      const found = clashing();
      if (!found.length || window.confirm(`Your fact bank would say both ${found.map(({ item, rivals }) => quoted([...rivals, item.text.trim()])).join(", and both ")}. `
        + `Drafts could then use either. Save ${found.length > 1 ? "them all" : "both"}?`)) return true;
      found[0].item.box.focus();
      return false;
    };
    const draw = () => {
      fill(list, form.sections.map((section, si) => {
        const title = h("input", { type: "text", value: section.title, "aria-label": "Section title", class: "profile-employer-name", disabled: off });
        title.addEventListener("input", () => { section.title = title.value; changed(); });
        if (focus === section) setTimeout(() => title.focus());
        return h("section", { class: "profile-employer", "aria-label": section.title || "New section" },
          h("div", { class: "row" }, title, h("span", { class: "spacer" }),
            h("button", { class: "btn small", type: "button", disabled: off, onclick: () => {
              const item = { line: null, text: "" };
              section.items.push(item);
              focus = item;
              draw();
            } }, "+ Add a fact"),
            h("button", { class: "btn small danger", type: "button", disabled: off, title: `Remove ${section.title || "this section"}`,
              "aria-label": `Remove ${section.title || "this section"} and its facts`, onclick: () => {
                form.sections.splice(si, 1);
                draw();
                changed(true);
              } }, "✕")),
          section.items.length ? section.items.map((item, ii) => {
            const input = lineBox(item.text, { "aria-label": "Fact", disabled: off }, (text) => { item.text = text; changed(); });
            item.box = input;
            if (focus === item) setTimeout(() => input.focus());
            const under = item.line !== null ? section.under[item.line] || [] : [];
            item.note = item.blocked ? h("p", { class: "profile-fact-clash", id: `fact-clash-${++factClashIds}`, hidden: true }) : null;
            if (item.note) input.setAttribute("aria-describedby", item.note.id);
            item.row = h("div", { class: "profile-fact" },
              h("div", { class: "profile-add" }, input,
                h("button", { class: "btn small danger", type: "button", disabled: off, title: "Remove this fact", "aria-label": `Remove ${item.text}`, onclick: () => {
                  section.items.splice(ii, 1);
                  form.wording = form.wording.filter((w) => w.item !== item);
                  draw();
                  changed(true);
                } }, "✕")),
              item.note,
              item.id ? h("small", { class: "profile-fact-id" }, "Drafts cite it as ", h("code", {}, `[#${item.id}]`)) : null,
              under.length ? h("ul", { class: "muted profile-under" }, under.map((text) => h("li", {}, text))) : null);
            return [added && added.items[0] === item ? added.note : null, item.row];
          }) : h("p", { class: "muted" }, "No facts here yet."));
      }));
      markClashes();
      fill(target, form.sections.map((s, i) => h("option", { value: i, selected: i === form.builder.section }, s.title || "New section")));
      focus = null;
    };

    // The achievement builder.
    const b = form.builder;
    const roles = data.timeline.employers.flatMap((e) => e.roles.map((r) => `${r.title}, ${e.name}`));
    const roleSelect = h("select", { "aria-label": "Which role", disabled: off },
      h("option", { value: "" }, "Choose a role"), roles.map((r) => h("option", { value: r, selected: b.role === r }, r)));
    roleSelect.addEventListener("change", () => { b.role = roleSelect.value; changed(); });
    const target = h("select", { "aria-label": "Which section it goes in", disabled: off });
    target.addEventListener("change", () => { b.section = Number(target.value); });
    const field = (key, label, help, placeholder) => {
      const input = h("input", { type: "text", value: b[key], placeholder: placeholder || "", disabled: off });
      input.addEventListener("input", () => { b[key] = input.value; changed(); });
      return profileField(label, input, help);
    };
    const inputs = {};
    function showBuilt() {
      if (!composed || !composed.text) {
        profileFillLive(built, h("p", { class: "muted" }, "The fact line appears here as you type."));
        return;
      }
      const add = h("button", { class: "btn primary", type: "button", disabled: off || !form.sections.length, onclick: () => {
        const section = form.sections[b.section] || form.sections[0];
        const item = { line: null, text: composed.text };
        section.items.push(item);
        if (composed.where) form.wording.push({ keep: composed.where, item });
        Object.assign(b, { did: "", before: "", after: "", where: "" });
        for (const [key, input] of Object.entries(inputs)) input.value = b[key];
        composed = null;
        draw();
        changed(true);
      } }, "Add to the fact bank");
      profileFillLive(built, h("div", { class: `callout ${composed.flags.length ? "" : "good"}` },
        h("b", {}, composed.text),
        composed.flags.length ? h("ul", {}, composed.flags.map((flag) => h("li", {}, flag))) : null,
        composed.where ? h("p", { class: "muted" }, `Saved with it as a wording rule: drafts are asked to keep “${composed.where}”.`) : null),
      h("div", { class: "row" }, add, h("span", { class: "muted" }, "It's added below, and saved when you save.")));
    }
    const builderFields = [
      ["did", "What you did", "Start with a verb, such as Cut, Built or Shipped. Leave the result for the next fields.", "Cut nightly regression time"],
      ["before", "Before", null, "6 hours"],
      ["after", "After", null, "50 minutes"],
      ["where", "Where or how it was measured", "Such as “on the test rig” or “in a pilot of 8 engineers”. Drafts are asked to keep it.", "on the shared CI farm"],
    ].map(([key, label, help, placeholder]) => {
      const node = field(key, label, help, placeholder);
      inputs[key] = node.querySelector("input");
      return node;
    });
    const builder = h("details", { class: "panel profile-builder", open: !form.sections.some((s) => s.items.length) },
      h("summary", {}, h("b", {}, "Add one with the achievement builder")),
      h("div", { class: "stack" },
        h("div", { class: "profile-grid" }, profileField("Which role", roleSelect), profileField("Which section", target)),
        builderFields[0], h("div", { class: "profile-grid" }, builderFields[1], builderFields[2]), builderFields[3],
        built));

    // Fact ids bind each number in a draft to the fact it comes from. Once facts.md uses any, every fact needs one.
    const ids = data.fact_ids || { used: false, missing: 0 };
    const idsBox = h("div");
    const drawIds = () => {
      if (!ids.missing) return fill(idsBox);
      const toggle = h("button", { class: `btn small${ids.used ? " primary" : ""}`, type: "button", disabled: off, onclick: () => {
        form.giveIds = !form.giveIds;
        drawIds();
        changed(true);
      } }, form.giveIds ? "Undo" : "Give every fact an id");
      const say = form.giveIds
        ? `${ids.missing === 1 ? "1 fact gets" : `${ids.missing} facts get`} an id when you save.`
        : ids.used
          ? `${ids.missing === 1 ? "1 fact has" : `${ids.missing} facts have`} no id, so a draft can't cite ${ids.missing === 1 ? "it" : "them"}, and a number taken from ${ids.missing === 1 ? "it" : "them"} blocks.`
          : "Give your facts ids, and each number in a draft must cite the fact it comes from, so a number can't drift to the wrong claim.";
      fill(idsBox, h("div", { class: `callout${ids.used ? "" : " info"} row` }, h("span", {}, say), h("span", { class: "spacer" }), toggle));
    };

    profilePartway(() => !off && Object.keys(inputs).some((key) => b[key].trim()), "The fact in the achievement builder", () => {
      builder.open = true;
      (builder.querySelector(".btn.primary:enabled") || Object.values(inputs).find((input) => !input.value.trim()) || inputs.did).focus();
    });

    draw();
    drawIds();
    showBuilt();
    changed(true);
    return {
      main: h("div", { class: "stack profile-form" },
        h("p", { class: "muted" }, "Numbers stay as measured. One fact to a line, grouped however suits you. Do not use and Unsupported are under Off limits."),
        added && !added.items.length ? added.note : null,
        idsBox,
        builder,
        list,
        h("div", {}, h("button", { class: "btn", type: "button", disabled: off, onclick: () => {
          const section = { line: null, title: "", items: [], under: {} };
          form.sections.push(section);
          focus = section;
          draw();
        } }, "+ Add a section")),
        review,
        profileTextEditor("facts")),
      aside: h("div", { class: "panel stack" }, h("h2", {}, "Wording rules"),
        h("p", { class: "muted" }, "From run-notes.md. Drafts are asked to keep this wording when they use these facts."), rules),
    };
  },
});
