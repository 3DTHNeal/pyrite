"use strict";
// Blocked words: the terms the assay blocked in drafts as "not in your sources", gathered from each job's timeline by
// the server. It's true of me approves the term in approved-terms.txt through the usual save, which asks for a code
// once setup is done. Leave it blocked writes no file the assay reads, so it's sent at once.

profileStep("blocked", {
  render(ctx) {
    const rows = ctx.data.blocked_terms || [];
    const memo = ctx.memo;
    if (!memo.form) memo.form = { approve: [] };
    const form = memo.form;
    const off = !ctx.editable;
    const review = h("div", { class: "profile-review", "aria-live": "polite" }, profileReview(null));
    const error = h("p", { class: "error", role: "alert" });
    const send = profileDrafter(ctx, (result, err) => profileShowReview(review, result, err));
    const changed = () => send({ approve: form.approve }, true);

    const leave = async (action, term, button) => {
      error.textContent = "";
      button.disabled = true;
      try {
        profileData = await api("/api/blocked-terms", { action, term });
        form.approve = form.approve.filter((t) => t !== term);
        toast(action === "leave" ? `“${term}” stays blocked.` : `“${term}” is listed again.`);
        renderProfile();
      } catch (err) {
        error.textContent = err.message;
        button.disabled = false;
      }
    };

    const list = h("div", { class: "stack" });
    const draw = () => fill(list, rows.length ? rows.map((row) => {
      const taking = form.approve.includes(row.term);
      const jobs = row.jobs.map((job) => `${job.company}: ${job.title}`);
      return h("section", { class: `panel stack${taking ? " going" : ""}`, "aria-label": row.term },
        h("div", { class: "row" }, h("h3", { class: "profile-sub" }, row.term), h("span", { class: "spacer" }),
          pill(row.times >= 3 ? "warn" : "", `blocked ${profileCount(row.times, "time")}`)),
        h("small", { class: "muted" }, `In ${jobs.slice(0, 3).join("; ")}${jobs.length > 3 ? ` and ${jobs.length - 3} more` : ""}. Last ${profileWhen(row.last)}.`),
        h("div", { class: "part-actions" },
          h("button", { class: `btn small${taking ? " primary" : ""}`, type: "button", disabled: off, "aria-pressed": String(taking), onclick: () => {
            form.approve = taking ? form.approve.filter((t) => t !== row.term) : [...form.approve, row.term];
            draw();
            changed();
          } }, taking ? "Approving when you save" : "It's true of me"),
          h("button", { class: "btn small", type: "button", disabled: off, onclick: (e) => leave("leave", row.term, e.currentTarget) }, "Leave it blocked")));
    }) : h("p", { class: "muted" }, "Nothing waiting. When the fact check blocks a word in a draft because none of your sources has it, it's listed here."));
    draw();
    changed();

    const left = ctx.data.blocked_left || [];
    const kept = left.length ? h("details", { class: "panel" }, h("summary", {}, `Left blocked (${left.length})`),
      h("ul", { class: "stack" }, left.map((term) => h("li", {}, h("b", {}, term), " ",
        h("button", { class: "btn small", type: "button", disabled: off, onclick: (e) => leave("ask_again", term, e.currentTarget) }, "List it again"))))) : null;

    return {
      main: h("div", { class: "stack profile-form" },
        h("p", { class: "muted" }, "Words the fact check blocked in your resumes because no source has them, the ones blocked most often first."),
        list, error, kept, review),
      aside: h("div", { class: "panel stack" }, h("h2", {}, "Before you approve one"),
        h("p", {}, "An approved word may appear in any later draft, so approve only what you could talk about in an interview."),
        h("p", {}, "Leave it blocked when it isn't true of you. Drafts go on being blocked for it, and it isn't listed here again."),
        h("p", { class: "muted" }, ctx.data.setting_up
          ? "Your workspace is new, so approving needs no code from this computer yet."
          : "Approving asks for a code sent to this computer's notifications. Leaving one blocked needs none.")),
    };
  },
});
