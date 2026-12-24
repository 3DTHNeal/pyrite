"use strict";
// Interview me: a few questions about one role or kind of work. Claude turns your answers into fact lines, with no
// tools, and the server shows only lines that quote your answers word for word. Each is kept, edited or dropped on its
// own, and the kept ones go through the usual save. Nothing is written until you save.

profileStep("interview", {
  render(ctx) {
    const found = ctx.data.interview || { questions: [], about: [] };
    const memo = profileFactMemo(ctx);
    memo.step = ctx.step.id;
    const off = !ctx.editable;
    const on = (el, type, handler) => { el.addEventListener(type, handler); return el; };
    const review = h("div", { class: "profile-review" }, profileReview(null));
    const send = profileDrafter(ctx, (result, err) => profileShowReview(review, result, err));
    const list = profileSuggestions(ctx, memo, send, off);
    const status = profileFactStatus(memo);
    const about = on(h("input", { type: "text", value: memo.about || found.about[0] || "", list: "profile-interview-about", disabled: off,
      placeholder: "A role, or a kind of work such as hiring", "aria-label": "What the interview is about" }), "input", (e) => { memo.about = e.target.value; });
    if (!memo.about) memo.about = about.value;
    const questions = found.questions.map((q) => profileField(q,
      on(h("textarea", { rows: 3, disabled: off, "aria-label": q }, memo.answers[q] || ""), "input", (e) => { memo.answers[q] = e.target.value; memo.unasked = true; })));
    const go = h("button", { class: "btn primary", type: "button", disabled: off || memo.asking, onclick: () => profileAskForFacts(memo, {
      kind: "interview", about: about.value,
      answers: found.questions.filter((q) => (memo.answers[q] || "").trim()).map((q) => ({ question: q, answer: memo.answers[q] })),
    }, [go], status) }, "Draft facts from my answers");
    return {
      main: h("div", { class: "stack profile-form" },
        h("section", { class: "panel stack", "aria-label": "The interview" },
          profileField("What it's about", about, "One role from your Timeline, or one kind of work."),
          h("datalist", { id: "profile-interview-about" }, found.about.map((a) => h("option", { value: a }))),
          ...questions, h("div", { class: "row" }, go), status),
        list.box, review),
      aside: h("div", { class: "panel stack" }, h("h2", {}, "How it works"),
        h("p", {}, "Answer what you can, in your own words, with numbers where you know them. Skip a question that doesn't fit."),
        h("p", {}, "Each suggestion quotes the words of your answers it rests on. A line that doesn't is left out, and so is one with a number, name or term its quote doesn't have. A line is marked where your words may say you didn't do it, someone else did, or its two numbers go the other way round."),
        h("p", {}, "These checks can miss things, so read each line before you keep it. Edit or drop the rest; nothing is saved until you save."),
        h("p", { class: "muted" }, `${spendShort("fact_interview")} Each run is counted on the Claude usage panel. Your answers aren't kept.`, " ", sendsLine("fact_interview"))),
    };
  },
});
