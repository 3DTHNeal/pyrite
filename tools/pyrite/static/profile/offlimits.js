"use strict";
// Off limits: what drafts must never mention, and what you haven't done. Each is a line in facts.md, which tells the
// drafter, and a pattern under [guard]. The fact check reads both: a capitalized name under Do not use is blocked by
// name even with no pattern. Blocking a term writes both. Taking anything off lets drafts say more, so saving that
// asks for a code from this computer once the workspace is set up.

profileStep("offlimits", {
  render(ctx) {
    const data = ctx.data;
    const lists = data.off_limits_lists;
    const memo = ctx.memo;
    const blank = () => ({ add: [], drop_items: [], drop_patterns: [], add_patterns: [] });
    if (!memo.form) memo.form = { never: blank(), nottrue: blank(), test: "" };
    const form = memo.form;
    const off = !ctx.editable;
    const review = h("div", { class: "profile-review", "aria-live": "polite" }, profileReview(null));
    const tested = h("div", { "aria-live": "polite" });
    const byName = h("div");
    let last = null;
    const send = profileDrafter(ctx, (result, err) => {
      profileShowReview(review, result, err);
      if (result) {
        last = result.preview;
        showTest();
        showByName(result.preview.by_name);
      }
    });
    const changed = (now) => send({ never: form.never, nottrue: form.nottrue, test: form.test }, now);
    const toggle = (array, value) => {
      const at = array.indexOf(value);
      if (at >= 0) array.splice(at, 1);
      else array.push(value);
      draw();
      changed(true);
    };

    const KINDS = {
      never: { title: "Never mention", tone: "bad", pill: "blocked always", key: "forbidden",
        help: "Internal project names, customers, unreleased products. Blocked even in a sentence that denies them.",
        placeholder: "A name to block" },
      nottrue: { title: "Haven't done (yet)", tone: "warn", pill: "blocked as a claim", key: "unsupported",
        help: "Things postings ask for that you can't claim. A draft may still say you haven't done them.",
        placeholder: "A skill or claim to block" },
    };
    const panels = {};
    const advanced = {};
    let renderReview = null;  // Set once the review panel is built; draw() redraws it so its buttons follow the form.
    const chip = (text, attrs, onRemove, label) => h("span", attrs, h("span", {}, text),
      h("button", { type: "button", "aria-label": label, title: label, disabled: off, onclick: onRemove }, "✕"));

    const draw = () => {
      if (renderReview) renderReview();
      for (const kind of Object.keys(KINDS)) {
        const k = KINDS[kind];
        const change = form[kind];
        const items = lists[kind].items.map((item) => {
          const going = change.drop_items.includes(item.line);
          return chip(item.text, { class: `profile-chip ${kind}${going ? " going" : ""}` },
            () => toggle(change.drop_items, item.line), going ? `Keep ${item.text}` : `Take off ${item.text}`);
        });
        const adding = change.add.map((term) => chip(term, { class: `profile-chip ${kind} new` },
          () => toggle(change.add, term), `Don't add ${term}`));
        fill(panels[kind], items.length || adding.length ? [...items, ...adding] : h("span", { class: "muted" }, "Nothing listed yet."));
        const patterns = lists[kind].patterns.map((pattern) => {
          const going = change.drop_patterns.includes(pattern);
          return chip(pattern, { class: `profile-chip pattern${going ? " going" : ""}` },
            () => toggle(change.drop_patterns, pattern), going ? `Keep ${pattern}` : `Remove the pattern ${pattern}`);
        });
        const extra = change.add_patterns.map((pattern) => chip(pattern, { class: "profile-chip pattern new" },
          () => toggle(change.add_patterns, pattern), `Don't add ${pattern}`));
        fill(advanced[kind], patterns.length || extra.length ? [...patterns, ...extra] : h("span", { class: "muted" }, "No patterns."));
      }
    };

    const adder = (placeholder, button, onAdd) => {
      const field = h("input", { type: "text", placeholder, "aria-label": placeholder, disabled: off });
      const go = () => {
        const value = field.value.trim();
        if (!value) return;
        onAdd(value);
        field.value = "";
        field.focus();
      };
      field.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); go(); } });
      return h("div", { class: "profile-add" }, field, h("button", { class: "btn", type: "button", disabled: off, onclick: go }, button));
    };

    const panel = (kind) => {
      const k = KINDS[kind];
      panels[kind] = h("div", { class: "profile-chips" });
      return h("section", { class: "panel stack", "aria-label": k.title },
        h("div", { class: "row" }, h("h3", { class: "profile-sub" }, k.title), h("span", { class: "spacer" }), pill(k.tone, k.pill)),
        h("small", { class: "muted" }, k.help),
        panels[kind],
        adder(k.placeholder, "Block it", (term) => {
          if (!form[kind].add.includes(term)) form[kind].add.push(term);
          draw();
          changed(true);
        }));
    };

    const advancedPanel = (kind) => {
      advanced[kind] = h("div", { class: "profile-chips" });
      return h("div", { class: "stack" }, h("b", {}, `${KINDS[kind].title}: ${KINDS[kind].key} under [guard]`), advanced[kind],
        adder("A pattern, such as \\bOsprey\\b", "Add pattern", (pattern) => {
          if (!form[kind].add_patterns.includes(pattern)) form[kind].add_patterns.push(pattern);
          draw();
          changed(true);
        }));
    };

    // Names under Do not use with no pattern of their own. The fact check blocks them by name, except any your sources
    // also state as fact, which it can't block without failing every draft that states it.
    function showByName(found) {
      const blocked = (found && found.blocked) || [];
      const shared = (found && found.shared) || [];
      fill(byName,
        shared.length ? h("div", { class: "callout bad" },
          h("b", {}, `Listed under Do not use, but your sources also state ${shared.length === 1 ? "it" : "them"}, so nothing blocks ${shared.length === 1 ? "it" : "them"}: ${shared.join(", ")}`),
          h("p", {}, "If it's confidential, take it out of the rest of your sources, or block it here to add a pattern for it."),
          h("div", { class: "row" }, shared.map((term) => h("button", { class: "btn small", type: "button", disabled: off, onclick: () => {
            if (!form.never.add.includes(term)) form.never.add.push(term);
            draw();
            changed(true);
          } }, `Block ${term}`)))) : null,
        blocked.length ? h("div", { class: "callout info" },
          h("b", {}, `Blocked by name from your Do not use lines: ${blocked.join(", ")}`),
          h("p", {}, "The fact check blocks each capitalized name under Do not use, so these need no pattern of their own. If one is only part of an explanation, put it in parentheses there.")) : null);
    }

    const sentence = h("input", { type: "text", value: form.test, "aria-label": "A sentence to test",
      placeholder: "Type anything a draft might say" });
    sentence.addEventListener("input", () => { form.test = sentence.value; changed(); });
    function showTest() {
      const test = last && last.test;
      if (!form.test.trim() || !test) {
        fill(tested, h("p", { class: "muted" }, "Type a sentence to see it as the fact check does."));
        return;
      }
      const parts = [];
      let at = 0;
      for (const hit of test.hits) {
        if (hit.start < at) continue;
        parts.push(test.text.slice(at, hit.start));
        parts.push(h("mark", { class: `profile-hit ${hit.kind}`, title: hit.pattern }, test.text.slice(hit.start, hit.end)));
        at = hit.end;
      }
      parts.push(test.text.slice(at));
      const said = { never: "is never to be mentioned", claim: "is claimed here, and you haven't done it", denied: "is allowed here: the sentence says you haven't done it" };
      fill(tested,
        h("p", { class: "profile-testline" }, parts),
        h("p", { class: test.blocked ? "error" : "profile-ok" }, test.blocked ? "A draft with this sentence would be blocked." : "This sentence would pass these checks."),
        test.hits.length ? h("ul", { class: "muted" }, [...new Set(test.hits.map((hit) => `“${test.text.slice(hit.start, hit.end)}” ${said[hit.kind]}.`))].map((line) => h("li", {}, line))) : null);
    }
    const examples = [
      ["A denial", "I have not worked under ISO 26262, but I built the bench it would need."],
      ["A clean line", "Cut boot time from 42 s to 9 s across the fleet."],
    ];

    // Lines under Unsupported that no pattern blocks, most raised in your applications' notes first. Each is blocked as
    // worded, which adds a pattern on Save, or whitelisted with a reason, which is kept here for reference and changes no
    // file the fact check reads. Once each has been looked at, the section is done until a new line comes.
    const unenforced = lists.unenforced || [];
    if (!memo.review) memo.review = { ticked: [], reason: "" };
    const picks = memo.review;
    const reviewError = h("p", { class: "error", role: "alert" });
    const reviewOf = async (body, button, said) => {
      reviewError.textContent = "";
      button.disabled = true;
      try {
        profileData = await api("/api/offlimits/review", body);
        picks.ticked = [];
        toast(said);
        renderProfile();
      } catch (err) {
        reviewError.textContent = err.message;
        button.disabled = false;
      }
    };
    const reviewPanel = () => {
      if (!unenforced.length) return null;
      const waiting = unenforced.filter((row) => row.state === "open");
      // A line queued to be blocked on Save needs no whitelisting too.
      const unqueued = waiting.filter((row) => !form.nottrue.add.includes(row.line));
      const done = unenforced.filter((row) => row.state === "whitelisted");
      picks.ticked = picks.ticked.filter((line) => waiting.some((row) => row.line === line));
      const mentions = (row) => pill(row.mentions >= 3 ? "warn" : "", row.mentions ? profileCount(row.mentions, "application") : "not in any notes");
      const reason = h("input", { type: "text", value: picks.reason, disabled: off, maxlength: 300,
        placeholder: "Why, such as: drafts read it from facts.md, and it's too vague for a pattern", "aria-label": "Why to stop asking about them" });
      const whitelistTicked = h("button", { class: "btn small", type: "button", disabled: off || !picks.ticked.length }, `Stop asking about ticked (${picks.ticked.length})`);
      reason.addEventListener("input", () => { picks.reason = reason.value; });
      whitelistTicked.addEventListener("click", (e) => reviewOf({ action: "whitelist", lines: picks.ticked, reason: picks.reason }, e.currentTarget,
        `Won't ask again about ${profileCount(picks.ticked.length, "line")}. Your reason is kept with each.`));
      const rows = waiting.map((row) => {
        const box = h("input", { type: "checkbox", checked: picks.ticked.includes(row.line), disabled: off, "aria-label": `Tick ${row.line}` });
        box.addEventListener("change", () => {
          picks.ticked = box.checked ? [...picks.ticked, row.line] : picks.ticked.filter((line) => line !== row.line);
          whitelistTicked.disabled = off || !picks.ticked.length;
          whitelistTicked.textContent = `Stop asking about ticked (${picks.ticked.length})`;
        });
        const adding = form.nottrue.add.includes(row.line);
        return h("li", { class: "row" }, box, h("span", {}, row.line), " ", mentions(row), h("span", { class: "spacer" }),
          h("button", { class: "btn small", type: "button", disabled: off || adding, title: "Adds a pattern for these words when you save",
            onclick: () => { form.nottrue.add.push(row.line); draw(); changed(true); } }, adding ? "Blocked on save" : "Block as worded"));
      });
      return h("section", { class: "panel stack", "aria-label": "Not blocked by a pattern" },
        h("div", { class: "row" }, h("h3", { class: "profile-sub" }, "Not blocked by a pattern"), h("span", { class: "spacer" }),
          waiting.length ? pill("warn", `${waiting.length} to review`) : pill("good", "reviewed")),
        h("small", { class: "muted" }, "Lines under Haven't done that the fact check can't catch, since no pattern matches them. Drafts are still told "
          + "not to claim them. Most raised in your applications' notes first. A reason you give goes into facts.md under the line, as a note the "
          + "drafter reads, and your unsent drafts written without it are flagged for rework."),
        waiting.length ? h("ul", { class: "stack" }, rows) : h("p", { class: "muted" }, "Every line has been looked at. A new one will be asked about here."),
        waiting.length ? h("div", { class: "stack" }, profileField("Reason, kept with each line", reason),
          h("div", { class: "row" }, whitelistTicked,
            h("button", { class: "btn small", type: "button", disabled: off || !unqueued.length, onclick: (e) => reviewOf({ action: "whitelist", lines: unqueued.map((row) => row.line), reason: picks.reason },
              e.currentTarget, `Won't ask again about ${profileCount(unqueued.length, "line")}. Your reason is kept with each.`) },
            !unqueued.length ? "All queued to block" : unqueued.length < waiting.length ? `Stop asking about the other ${unqueued.length}` : `Stop asking about all ${waiting.length}`))) : null,
        reviewError,
        done.length ? h("details", {}, h("summary", {}, `Not asked again (${done.length})`),
          h("ul", { class: "stack" }, done.map((row) => h("li", {}, h("b", {}, row.line), " ", mentions(row),
            h("span", { class: "muted" }, ` · ${String(row.at || "").slice(0, 10)}: ${row.reason}`), " ",
            h("button", { class: "btn small", type: "button", disabled: off, onclick: (e) => reviewOf({ action: "forget", line: row.line }, e.currentTarget,
              "It'll be asked about again.") }, "Ask again"))))) : null);
    };
    const reviewBox = h("div");
    renderReview = () => fill(reviewBox, reviewPanel());
    renderReview();

    const main = h("div", { class: "stack profile-form" },
      byName,
      reviewBox,
      h("div", { class: "profile-pair" }, panel("never"), panel("nottrue")),
      h("small", { class: "muted" }, data.setting_up
        ? "Blocking takes effect when you save. Your workspace is new, so taking something off needs no code yet. Once setup is done, it asks for one from this computer, because it lets drafts say more."
        : "Blocking takes effect when you save. Taking something off lets drafts say more, so saving that asks for a code from this computer."),
      h("section", { class: "panel stack", "aria-label": "Test a sentence" },
        h("h3", { class: "profile-sub" }, "Test a sentence"), sentence,
        h("div", { class: "row" }, examples.map(([label, text]) => h("button", { class: "btn small", type: "button", onclick: () => {
          sentence.value = text;
          form.test = text;
          changed(true);
        } }, label))),
        tested),
      h("details", { class: "profile-advanced" }, h("summary", {}, "Advanced: the patterns the fact check uses"),
        h("p", { class: "muted" }, "Blocking a term above writes a pattern that also catches plurals, hyphens and spacing. Patterns are regular expressions, matched without regard to case."),
        advancedPanel("never"), advancedPanel("nottrue")),
      review);
    draw();
    showByName(lists.by_name);
    showTest();
    changed(true);
    return { main };
  },
});
