"use strict";
// Coverage by role: for each track, the skill terms its recent postings ask for, how many fact lines back each, and the
// thin ones. The server counts; nothing here writes. A thin term that's true of you is a fact for Achievements.

profileStep("coverage", {
  readOnly: true,
  render(ctx) {
    const found = ctx.data.coverage || { tracks: [], recent_days: 90, thin: 1 };
    const backed = (ask) => (ask.facts ? `${profileCount(ask.facts, "fact")} in ${ask.sections.join(", ")}` : "no fact");
    const track = (row) => {
      if (!row.postings) {
        return h("section", { class: "panel stack", "aria-label": row.track },
          h("h3", { class: "profile-sub" }, row.track),
          h("p", { class: "muted" }, `No postings for this kind of role in the last ${found.recent_days} days.`));
      }
      const tone = row.pct === null ? "" : row.pct >= 75 ? "good" : row.pct >= 50 ? "" : "warn";
      return h("section", { class: "panel stack", "aria-label": row.track },
        h("div", { class: "row" }, h("h3", { class: "profile-sub" }, row.track), h("span", { class: "spacer" }),
          row.pct === null ? pill("", "no skill terms asked") : pill(tone, `${row.pct}% backed`)),
        h("small", { class: "muted" }, `${profileCount(row.postings, "posting")} in the last ${found.recent_days} days.`),
        row.thin.length ? h("div", { class: "stack" }, h("b", {}, "Thin"),
          h("ul", {}, row.thin.map((ask) => h("li", {}, h("b", {}, ask.term), ` · asked in ${profileCount(ask.postings, "posting")}, ${backed(ask)}`)))) : null,
        row.asks.length ? h("details", {}, h("summary", {}, `Everything asked (${row.asks.length})`),
          h("ul", {}, row.asks.map((ask) => h("li", {}, h("b", {}, ask.term), ` · ${profileCount(ask.postings, "posting")}, ${backed(ask)}`)))) : null);
    };
    return {
      main: h("div", { class: "stack profile-form" },
        h("p", { class: "muted" }, "What each kind of role's postings ask for, read with the skill terms under Roles you want, and how many lines of your fact bank speak to each. The share is weighted by how many postings ask."),
        found.tracks.length ? found.tracks.map(track) : h("p", { class: "muted" }, "No kinds of role yet. Add them under Roles you want.")),
      aside: h("div", { class: "panel stack" }, h("h2", {}, "Filling a thin spot"),
        h("p", {}, `A term backed by ${profileCount(found.thin, "fact")} or none is thin. If you've done it, add a fact under Achievements, in your own words with a number if there is one.`),
        h("p", { class: "muted" }, "If you haven't, leave it: the fact check stops drafts claiming it either way.")),
    };
  },
});
