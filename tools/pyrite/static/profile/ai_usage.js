"use strict";
// AI usage review: Claude's judgment of how you use AI, every line checked against the evidence Pyrite counted. It's the
// AI's, not yours, so this section only shows it: there's no box to edit it in. Gather evidence counts the evidence again
// from what [ai_usage] in search.toml names, Run again starts the review as a run of its own, and each line has Hide or
// Show, which the server keeps apart from the sealed text. Nothing here sends anything anywhere.

const AI_USAGE_STATES = {
  sealed: ["good", "Sealed, used where a job asks for AI skills"],
  broken: ["bad", "Changed by hand, not used"],
  stale: ["warn", "Out of date, not used"],
  none: ["", "No review yet"],
};

profileStep("ai_usage", {
  readOnly: true,
  render(ctx) {
    const box = h("div", { class: "stack", "aria-live": "polite" });
    const error = h("p", { class: "error", role: "alert" });
    let timer = null;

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
      gather.addEventListener("click", () => send("/api/ai-usage/gather", {}, gather));
      const sources = [...named.transcripts.map((path) => `Transcripts: ${path}`), ...named.repos.map((path) => `Repository: ${path}`)];
      const evidence = data.evidence || {};
      // What the evidence on file was gathered from, by its own headings, as the example's is: [ai_usage] may name
      // nothing now, or something else.
      const onFile = (evidence.sources || []).map((s) => `${s.kind === "repo" ? "Repository" : "Transcripts"}: ${s.path}`);
      return h("section", { class: "panel stack", "aria-label": "The evidence" },
        h("h3", { class: "profile-sub" }, "The evidence"),
        h("p", {}, "Counted by code from what [ai_usage] in search.toml names, and from Pyrite's own Claude runs. No prompt "
          + "text, commit message or file is copied, and no model is involved."),
        sources.length
          ? h("ul", { class: "muted ai-usage-sources" }, sources.map((line) => h("li", {}, line)))
          : h("p", { class: "muted" }, onFile.length
            ? "Nothing is named under [ai_usage] in search.toml now. The evidence on file was gathered from these:"
            : "Nothing is named yet, so only Pyrite's own runs are counted. Add transcripts and repos under [ai_usage] in search.toml."),
        !sources.length && onFile.length ? h("ul", { class: "muted ai-usage-sources" }, onFile.map((line) => h("li", {}, line))) : null,
        evidence.problem ? h("p", { class: "muted" }, evidence.problem)
          : h("p", { class: "muted" }, `Gathered ${(evidence.gathered || "").slice(0, 10)}, in ${evidence.path}.`),
        h("div", { class: "part-actions" }, gather));
    };

    const runPanel = (data) => {
      const running = data.run && data.run.state === "running";
      const why = data.not_ready || (running ? "The review is being written now." : data.refusal || "");
      const go = h("button", { class: "btn primary", type: "button", disabled: !ctx.editable || Boolean(why), title: why || "" },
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
      const [tone, said] = AI_USAGE_STATES[data.status] || ["", data.status];
      return h("section", { class: "panel stack", "aria-label": "The review" },
        h("div", { class: "row" }, h("h3", { class: "profile-sub" }, "The review"), h("span", { class: "spacer" }), pill(tone, said)),
        h("p", {}, "Claude's judgment of the evidence, with no tools and nothing else to read. Every line was checked against "
          + "the evidence by the assay, and a line that never passed was dropped. It's the AI's, so you can hide a line but "
          + "not edit one."),
        data.why ? h("p", { class: data.status === "broken" ? "error" : "muted" }, data.why) : null,
        data.written ? h("small", { class: "muted" }, `Written ${data.written.slice(0, 10)}`
          + (data.dropped ? `, with ${profileCount(data.dropped, "line")} dropped for not passing` : "")
          + (data.over ? `${data.dropped ? " and" : ", with"} ${profileCount(data.over, "line")} over a section's limit left out` : "")
          + ".") : null,
        h("div", { class: "part-actions" }, go, why ? h("span", { class: "muted" }, why) : null),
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
      main: h("div", { class: "stack profile-form" }, box),
      aside: h("div", { class: "panel stack" }, h("h2", {}, "Why you can't edit it"),
        h("p", {}, "The review is the AI's reading of evidence Pyrite counted, so it's worth something only while it stays "
          + "that. Pyrite seals it: a change by hand breaks the seal, and then it isn't used anywhere until it's run again."),
        h("p", { class: "muted" }, "To keep a line you'd rather not use off your documents, hide it.")),
    };
  },
});
