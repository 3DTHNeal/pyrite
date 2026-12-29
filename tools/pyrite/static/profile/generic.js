"use strict";
// Generic resume: a resume for no posting, as when a recruiter asks for one without a req. It can lean towards a strength
// from your own record, a section of facts or a track under Emphasis by track, never free text. Write one starts a run
// of its own, which takes turns with the other runs that write, and the same assay as any draft decides whether it's
// built. Each one made is listed with its lean, the assay's verdict and its documents. Nothing here sends anything.

const GENERIC_VERDICTS = {
  passed: ["good", "Passed the assay"],
  blocked: ["bad", "Blocked by the assay"],
  changed: ["warn", "Changed since it was checked"],
  unchecked: ["", "Not checked"],
  unwritten: ["", "Not written"],
};
const genericHref = (file) => `/files/${file.split("/").map(encodeURIComponent).join("/")}`;

profileStep("generic", {
  readOnly: true,
  render(ctx) {
    const box = h("div", { class: "stack" }, h("p", { class: "muted" }, "Loading…"));
    let timer = null;

    const load = () => api("/api/generic").then(draw, (err) => fill(box, h("p", { class: "error", role: "alert" }, err.message)));

    const startPanel = (data) => {
      const error = h("p", { class: "error", role: "alert" });
      const choose = h("select", { "aria-label": "Lean towards" },
        h("option", { value: "" }, "No lean: a balanced resume"),
        data.leanings.map((lean) => h("option", { value: lean.key },
          `${lean.label} (${{ facts: "facts", "ai-usage": "its fact lines" }[lean.source] || "run notes"})`)));
      const shown = h("ul", { class: "muted generic-lines", hidden: true });
      const showLines = () => {
        const lean = data.leanings.find((l) => l.key === choose.value);
        fill(shown, lean ? lean.lines.slice(0, 6).map((line) => h("li", {}, line)) : []);
        shown.hidden = !lean || !lean.lines.length;
      };
      choose.addEventListener("change", showLines);
      const running = data.run && data.run.state === "running";
      const why = data.not_ready || (running ? "A generic resume is being written now." : data.refusal || "");
      const go = h("button", { class: "btn primary", type: "button", disabled: !ctx.editable || Boolean(why), title: why || "" },
        "Write one");
      go.addEventListener("click", async () => {
        go.disabled = true;
        error.textContent = "";
        try {
          await api("/api/run", { kind: "generic", lean: choose.value });
          toast("Writing a generic resume. It takes a few minutes, and it's listed here when it's done.");
          load();
        } catch (err) {
          error.textContent = err.message;
          go.disabled = false;
        }
      });
      return h("section", { class: "panel stack", "aria-label": "Write one" },
        h("h3", { class: "profile-sub" }, "Write one"),
        h("p", {}, "For a recruiter or anyone who asks for a resume without a posting. Claude writes it from your facts "
          + "and master resume, and the assay checks it as it checks every draft. It's built only if it passes."),
        profileField("Lean towards", choose, "A section of your facts or a role type from your run notes leads the top third. "
          + "The rest of your record stays, shorter."),
        h("small", { class: "muted" }, "What a role type's drafts lead with is on ", h("a", { href: "#profile/my_roles" }, "My roles"), "."),
        shown,
        h("div", { class: "part-actions" }, go, h("span", { class: "muted" }, why || [`Uses your Claude plan. ${spendShort("generic")}`, " ", sendsLine("generic")])),
        data.run ? h("p", { class: data.run.state === "failed" ? "error" : "muted" }, data.run.detail || "") : null,
        changeAnswers(data, error),
        error);
    };

    // A run stopped by a change under profile/ asks whether the change was yours, as the status line does for the daily
    // run. Write again starts it with the same lean. A line under Confirmed lines needs the code first.
    const changeAnswers = (data, error) => {
      const run = data.run;
      if (!run || run.state !== "failed" || !run.problem || run.problem.kind !== "profile_changed") return null;
      const box = h("div", { class: "stack" });
      const answer = async (retry) => {
        error.textContent = "";
        const send = (requestId, code) => api("/api/run/accept", { id: run.id, retry, request_id: requestId, code });
        try {
          await send(null, null);
          load();
        } catch (err) {
          if (err.status === 428) {
            fill(box, codePrompt(err.data, async (requestId, code) => { await send(requestId, code); load(); }, () => load()));
            return;
          }
          error.textContent = err.message;
        }
      };
      fill(box, h("div", { class: "row" },
        h("button", { class: "btn small", type: "button", disabled: !ctx.editable, onclick: () => answer(false) }, "I made this change"),
        h("button", { class: "btn small", type: "button", disabled: !ctx.editable || Boolean(data.not_ready || data.refusal),
          title: data.not_ready || data.refusal || "Clear this warning and write it again, with the same lean.",
          onclick: () => answer(true) }, "I made it, write again")));
      return box;
    };

    // The lines of a blocked one that are yours to confirm, with the button and the code a job's draft has (#839).
    const honestLines = (data, item) => confirmLinesBlock({
      id: item.folder, generic: true, status: "needs_fix", confirmable: { resume: item.confirmable },
      facts_version: data.facts_version, record_titles: data.record_titles, confirm_needs_code: data.confirm_needs_code,
      confirmed: async (done) => {
        const found = done.check.ok ? "It passes the assay now, and its documents are built." : "It's still blocked.";
        if (done.check.ok) confirmedLines.delete(item.folder);
        await load();
        const row = [...box.querySelectorAll(".generic-made > li")].find((li) => li.dataset.folder === item.folder);
        const to = row && (row.querySelector(".confirm-done") || row);
        if (to) to.focus();
        announce(`Confirmed. ${found}`);
      },
    });

    const madePanel = (data) => h("section", { class: "panel stack", "aria-label": "Made so far" },
      h("h3", { class: "profile-sub" }, "Made so far"),
      data.made.length
        ? h("ol", { class: "generic-made" }, data.made.map((item) => {
          const [tone, said] = GENERIC_VERDICTS[item.verdict] || ["", item.verdict];
          return h("li", { class: "stack", tabindex: "-1", "data-folder": item.folder },
            h("div", { class: "row" }, h("b", {}, item.label || "No lean"), pill(tone, said),
              h("span", { class: "spacer" }), h("small", { class: "muted" }, item.folder)),
            item.pitch ? h("p", {}, item.pitch) : null,
            item.verdict === "blocked" && item.errors.length ? h("ul", { class: "error" }, item.errors.slice(0, 3).map((e) => h("li", {}, e))) : null,
            item.verdict === "blocked" ? honestLines(data, item) : null,
            item.verdict === "passed" && item.warnings.length
              ? h("div", { class: "callout" }, h("strong", {}, "Worth a look"), h("ul", {}, item.warnings.map((w) => h("li", {}, w)))) : null,
            item.why ? h("p", { class: "muted" }, `${item.why} pyrite generic --finish ${item.folder} checks it again and builds it if it passes.`) : null,
            // Only documents a pass vouches for are offered. One that changed since is named, not linked.
            item.documents.length && item.verdict === "passed"
              ? h("div", { class: "row" }, item.documents.map((file) => h("a", { href: genericHref(file), target: "_blank", rel: "noopener" },
                file.split("/").pop())))
              : null);
        }))
        : h("p", { class: "empty" }, "None yet. Each one goes in a folder of its own under applications/generic/."));

    const draw = (data) => {
      fill(box, startPanel(data), madePanel(data));
      clearTimeout(timer);
      // While one is being written, look again now and then, for as long as this section is on the page.
      if (data.run && data.run.state === "running") timer = setTimeout(() => { if (box.isConnected) load(); }, 4000);
    };

    load();
    return { main: h("div", { class: "stack profile-form" }, box) };
  },
});
