"use strict";
// AI usage review: Claude's judgment of how you use AI, every line checked against the evidence Pyrite counted. It's the
// AI's, not yours, so this section only shows it: there's no box to edit it in. What you can edit is what the evidence
// is counted from, the transcripts, repos and authors lists under [ai_usage] in search.toml, drafted and saved like any
// other section; the server's drafter changes those three lists and nothing else. Gather evidence counts the evidence
// again from what's saved there, Run again starts the review as a run of its own, Check again holds an out of date one's
// lines to what there is now with no Claude, and each line has Hide or Show, which the server keeps apart from the
// sealed text. Nothing here sends anything anywhere.

const AI_USAGE_STATES = {
  sealed: ["good", "Sealed, used where a job asks for AI skills"],
  broken: ["bad", "Changed by hand, not used"],
  stale: ["warn", "Out of date, not used"],
  none: ["", "No review yet"],
};

// The lists under [ai_usage]: each one's key, its heading, a placeholder, the button that adds to it, and a line of help.
const AI_USAGE_LISTS = [
  ["transcripts", "Claude Code transcripts", "A folder, such as ~/.claude/projects", "Add folder",
    "Usually ~/.claude/projects, where Claude Code keeps a folder of transcripts for each project. One project's folder works too."],
  ["repos", "Git repositories", "A folder, such as ~/code/my-project", "Add repository",
    "Local git checkouts on this computer. Git only reads them: nothing is fetched and nothing in them changes."],
  ["authors", "Author emails", "you@example.com", "Add email",
    "The emails your commits are signed with, so only your own commits count. Left empty, each repository's own user.email decides."],
];

profileStep("ai_usage", {
  render(ctx) {
    const box = h("div", { class: "stack", "aria-live": "polite" });
    const error = h("p", { class: "error", role: "alert" });
    let timer = null;
    const settingsPanel = aiUsageSettings(ctx);

    const load = () => api("/api/ai-usage").then(draw, (err) => { error.textContent = err.message; });

    const send = async (path, body, button) => {
      error.textContent = "";
      if (button) button.disabled = true;
      try {
        const data = await api(path, body);
        if (data.said) toast(data.said);
        draw(data);
      } catch (err) {
        error.textContent = err.message;
        if (button) button.disabled = false;
      }
    };

    const evidencePanel = (data) => {
      const named = data.settings || { transcripts: [], repos: [] };
      const gather = h("button", { class: "btn", type: "button", disabled: !ctx.editable }, "Gather evidence");
      // Said beside the button, since the section's own error line is at the foot of a long page.
      const waitNote = h("span", { class: "error", role: "alert" });
      gather.addEventListener("click", () => {
        // Gathering reads search.toml as saved, so lists changed above and not saved yet would be passed over, and so
        // would an edit whose preview isn't back yet.
        if (profilePending || profileTyping()) {
          waitNote.textContent = "Save or discard your changes to what's named first: Gather evidence reads what's saved.";
          return;
        }
        waitNote.textContent = "";
        send("/api/ai-usage/gather", {}, gather);
      });
      const sources = [...named.transcripts.map((path) => `Transcripts: ${path}`), ...named.repos.map((path) => `Repository: ${path}`)];
      const evidence = data.evidence || {};
      // What the evidence on file was gathered from, by its own headings, as the example's is: [ai_usage] may name
      // nothing now, or something else.
      const onFile = (evidence.sources || []).map((s) => `${s.kind === "repo" ? "Repository" : "Transcripts"}: ${s.path}`);
      return h("section", { class: "panel stack", "aria-label": "The evidence" },
        h("h3", { class: "profile-sub" }, "The evidence"),
        h("p", {}, "Counted by code from what's named above, and from Pyrite's own Claude runs. No prompt "
          + "text, commit message or file is copied, and no model is involved."),
        sources.length
          ? h("ul", { class: "muted ai-usage-sources" }, sources.map((line) => h("li", {}, line)))
          : h("p", { class: "muted" }, onFile.length
            ? "Nothing is named above now. The evidence on file was gathered from these:"
            : "Nothing is named yet, so only Pyrite's own runs are counted. Name transcripts and repositories above, and save."),
        !sources.length && onFile.length ? h("ul", { class: "muted ai-usage-sources" }, onFile.map((line) => h("li", {}, line))) : null,
        // With none yet, the button says what to do.
        evidence.missing ? null : evidence.problem ? h("p", { class: "muted" }, evidence.problem)
          : h("p", { class: "muted" }, `Gathered ${(evidence.gathered || "").slice(0, 10)}, in ${evidence.path}.`),
        h("div", { class: "part-actions" }, gather, waitNote));
    };

    const runPanel = (data) => {
      const running = data.run && data.run.state === "running";
      const why = (data.evidence && data.evidence.missing ? "Gather the evidence first." : data.not_ready) || (running ? "The review is being written now." : data.refusal || "");
      const go = h("button", { class: data.checkable ? "btn" : "btn primary", type: "button", disabled: !ctx.editable || Boolean(why), title: why || "" },
        data.status === "none" ? "Write the review" : "Run again");
      go.addEventListener("click", async () => {
        go.disabled = true;
        error.textContent = "";
        try {
          await api("/api/run", { kind: "ai_usage" });
          toast("Writing the AI usage review. It takes a few minutes, and shows here when it's done.");
          load();
        } catch (err) {
          error.textContent = err.message;
          go.disabled = false;
        }
      });
      // An out of date review can be checked as it stands, for free, so that comes before running it again.
      const check = data.checkable ? h("button", { class: "btn primary", type: "button", disabled: !ctx.editable || running,
        onclick: () => send("/api/ai-usage/check", {}, check) }, "Check again") : null;
      const failed = data.checked_again && !data.checked_again.sealed ? data.checked_again : null;
      const [tone, said] = AI_USAGE_STATES[data.status] || ["", data.status];
      return h("section", { class: "panel stack", "aria-label": "The review" },
        h("div", { class: "row" }, h("h3", { class: "profile-sub" }, "The review"), h("span", { class: "spacer" }), pill(tone, said)),
        h("p", {}, "Claude's judgment of the evidence, with nothing else to read. The assay checked every line, and dropped any "
          + "that never passed."),
        data.why ? h("p", { class: data.status === "broken" ? "error" : "muted" }, data.why) : null,
        data.written ? h("small", { class: "muted" }, `Written ${data.written.slice(0, 10)}`
          + (data.checked ? `, checked again ${data.checked.slice(0, 10)}` : "")
          + (data.dropped ? `, with ${profileCount(data.dropped, "line")} dropped for not passing` : "")
          + (data.over ? `${data.dropped ? " and" : ", with"} ${profileCount(data.over, "line")} over a section's limit left out` : "")
          + ".") : null,
        h("div", { class: "part-actions" }, check, go, h("span", { class: "muted" }, check ? "Check again uses no Claude. " : null,
          why || [`${check ? "Run again uses" : "Uses"} your Claude plan. ${spendShort("ai_usage")}`, " ", sendsLine("ai_usage")])),
        failed ? h("div", { class: "callout bad ai-usage-failed", role: "alert" }, h("b", {}, failed.said),
          h("ul", { class: "ai-usage-lines" }, failed.failed.map((line) => h("li", {}, h("div", {}, line.text),
            line.errors.map((why) => h("div", { class: "muted" }, why)))))) : null,
        data.run ? h("p", { class: data.run.state === "failed" ? "error" : "muted" }, data.run.detail || "") : null);
    };

    const linesPanel = (data) => {
      const sections = [];
      for (const line of data.lines || []) {
        let group = sections.find((s) => s.name === line.section);
        if (!group) sections.push(group = { name: line.section, lines: [] });
        group.lines.push(line);
      }
      if (!sections.length) return null;
      const item = (line) => {
        const toggle = h("button", { class: "btn small", type: "button", disabled: !ctx.editable,
          "aria-label": `${line.hidden ? "Show" : "Hide"}: ${line.text}` }, line.hidden ? "Show" : "Hide");
        toggle.addEventListener("click", () => send("/api/ai-usage/line", { id: line.id, hidden: !line.hidden }, toggle));
        return h("li", { class: line.hidden ? "row ai-usage-hidden" : "row" },
          h("span", { class: "ai-usage-text" }, line.text), line.hidden ? pill("", "Hidden") : null, toggle);
      };
      return h("section", { class: "panel stack", "aria-label": "Its lines" },
        sections.map((group) => h("div", { class: "stack" },
          h("b", {}, group.name),
          group.name === "Fact lines"
            ? h("p", { class: "muted" }, "Short statements fit for a resume. While the review is sealed, they count as facts "
              + "where a posting asks for AI skills, or a generic resume leans towards AI, and nowhere else. A hidden one is "
              + "kept off every document.")
            : null,
          h("ul", { class: "ai-usage-lines" }, group.lines.map(item)))));
    };

    const draw = (data) => {
      fill(box, evidencePanel(data), runPanel(data), linesPanel(data), error);
      clearTimeout(timer);
      // While the review is being written, look again now and then, for as long as this section is on the page.
      if (data.run && data.run.state === "running") timer = setTimeout(() => { if (box.isConnected) load(); }, 4000);
    };

    draw({ ...ctx.data.ai_usage, run: null, not_ready: null, refusal: null });
    load();
    return {
      main: h("div", { class: "stack profile-form" }, settingsPanel, box),
      aside: h("div", { class: "panel stack" }, h("h2", {}, "Why you can't edit it"),
        h("p", {}, "The review is the AI's reading of evidence Pyrite counted, so it's worth something only while it stays "
          + "that. Pyrite seals it: a change by hand breaks the seal, and then it isn't used anywhere until it's run again."),
        h("p", { class: "muted" }, "To keep a line you'd rather not use off your documents, hide it."),
        h("p", { class: "muted" }, "What you choose is what the evidence is counted from. Saving that changes nothing in "
          + "the review: only gathering the evidence again, and running the review, does.")),
    };
  },
});

// What the evidence is counted from: the three lists under [ai_usage], each with what's saved, a cross to take one off,
// and a box to add one. Every change is drafted by the server, which says what a save would write and which paths
// named don't exist, and is saved with the footer's Save like any other section.
function aiUsageSettings(ctx) {
  const saved = (ctx.data.ai_usage && ctx.data.ai_usage.settings) || { transcripts: [], repos: [], authors: [] };
  const most = (ctx.data.ai_usage && ctx.data.ai_usage.max_paths) || 50;
  const memo = ctx.memo;
  if (!memo.form) memo.form = { transcripts: [...saved.transcripts], repos: [...saved.repos], authors: [...saved.authors] };
  const form = memo.form;
  const off = !ctx.editable;
  const review = h("div", { class: "profile-review", "aria-live": "polite" }, profileReview(null));
  const send = profileDrafter(ctx, (result, err) => profileShowReview(review, result, err));
  const changed = () => send({ transcripts: form.transcripts, repos: form.repos, authors: form.authors }, true);

  const chip = (text, attrs, onRemove, label) => h("span", attrs, h("span", {}, text),
    h("button", { type: "button", "aria-label": label, title: label, disabled: off, onclick: onRemove }, "✕"));
  // What's saved shows with a cross to take it off, struck through until you save; what you've added shows dashed.
  // The list is drawn again after each cross, so the button pressed is gone: focus goes to the same chip's new button,
  // or to the list's box for adding one when the chip went with it, rather than back to the top of the page.
  const refocus = (key, value) => {
    const same = [...boxes[key].querySelectorAll("button")]
      .find((b) => [`Keep ${value}`, `Take off ${value}`].includes(b.getAttribute("aria-label")));
    (same || fields[key]).focus();
  };
  const chips = (key, before, wanted, empty) => {
    const kept = before.map((value) => {
      const going = !wanted.includes(value);
      return chip(value, { class: `profile-chip pattern${going ? " going" : ""}` }, () => {
        if (going) wanted.push(value);
        else wanted.splice(wanted.indexOf(value), 1);
        draw();
        refocus(key, value);
        changed();
      }, going ? `Keep ${value}` : `Take off ${value}`);
    });
    const added = wanted.filter((value) => !before.includes(value)).map((value) => chip(value, { class: "profile-chip pattern new" }, () => {
      wanted.splice(wanted.indexOf(value), 1);
      draw();
      refocus(key, value);
      changed();
    }, `Don't add ${value}`));
    fill(boxes[key], kept.length || added.length ? [...kept, ...added] : h("span", { class: "muted" }, empty));
  };
  const adder = (key, placeholder, button) => {
    const list = form[key];
    const field = fields[key] = h("input", { type: key === "authors" ? "email" : "text", placeholder, "aria-label": placeholder, disabled: off,
      spellcheck: "false", autocomplete: "off" });
    const go = () => {
      const value = field.value.trim();
      if (!value) return;
      const same = key === "authors" ? (item) => item.toLowerCase() === value.toLowerCase() : (item) => item === value;
      if (!list.some(same)) list.push(value);
      field.value = "";
      field.focus();
      draw();
      changed();
    };
    field.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); go(); } });
    return h("div", { class: "profile-add" }, field, h("button", { class: "btn", type: "button", disabled: off, onclick: go }, button));
  };

  const boxes = {};
  const fields = {};
  const lists = AI_USAGE_LISTS.map(([key, label, placeholder, button, help]) => {
    boxes[key] = h("div", { class: "profile-chips" });
    return h("div", { class: "stack" },
      h("b", {}, label),
      h("small", { class: "muted" }, help),
      boxes[key],
      adder(key, placeholder, button));
  });
  const draw = () => {
    for (const [key] of AI_USAGE_LISTS) chips(key, saved[key], form[key], key === "authors" ? "None, so each repository's own user.email decides." : "None named.");
  };
  draw();
  changed();
  return h("section", { class: "panel stack", "aria-label": "What the evidence is counted from" },
    h("h3", { class: "profile-sub" }, "What the evidence is counted from"),
    h("p", { class: "muted" }, `Nothing is read unless it's named here. A path may start with ~ for your home folder, and a `
      + `relative one is read from your workspace. Each list names at most ${most}. Gather evidence reads what's saved.`),
    lists,
    review);
}
