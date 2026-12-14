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
    const box = h("div", { class: "stack", "aria-live": "polite" }, h("p", { class: "muted" }, "Loading…"));
    let timer = null;

    const load = () => api("/api/generic").then(draw, (err) => fill(box, h("p", { class: "error", role: "alert" }, err.message)));

    const startPanel = (data) => {
      const error = h("p", { class: "error", role: "alert" });
      const choose = h("select", { "aria-label": "Lean towards" },
        h("option", { value: "" }, "No lean: a balanced resume"),
        data.leanings.map((lean) => h("option", { value: lean.key },
          `${lean.label} (${lean.source === "facts" ? "facts" : "run notes"})`)));
      const shown = h("ul", { class: "muted generic-lines" });
      const showLines = () => {
        const lean = data.leanings.find((l) => l.key === choose.value);
        fill(shown, lean ? lean.lines.slice(0, 6).map((line) => h("li", {}, line)) : []);
      };
      choose.addEventListener("change", showLines);
      const running = data.run && data.run.state === "running";
      const why = data.not_ready || (running ? "A generic resume is being written now." : "");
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
        profileField("Lean towards", choose, "A section of your facts or a track from your run notes leads the top third. "
          + "The rest of your record stays, shorter."),
        shown,
        h("div", { class: "part-actions" }, go, why ? h("span", { class: "muted" }, why) : null),
        data.run ? h("p", { class: data.run.state === "failed" ? "error" : "muted" }, data.run.detail || "") : null,
        error);
    };

    const madePanel = (data) => h("section", { class: "panel stack", "aria-label": "Made so far" },
      h("h3", { class: "profile-sub" }, "Made so far"),
      data.made.length
        ? h("ol", { class: "generic-made" }, data.made.map((item) => {
          const [tone, said] = GENERIC_VERDICTS[item.verdict] || ["", item.verdict];
          return h("li", { class: "stack" },
            h("div", { class: "row" }, h("b", {}, item.label || "No lean"), pill(tone, said),
              h("span", { class: "spacer" }), h("small", { class: "muted" }, item.folder)),
            item.pitch ? h("p", {}, item.pitch) : null,
            item.verdict === "blocked" && item.errors.length ? h("ul", { class: "error" }, item.errors.slice(0, 3).map((e) => h("li", {}, e))) : null,
            item.documents.length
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
