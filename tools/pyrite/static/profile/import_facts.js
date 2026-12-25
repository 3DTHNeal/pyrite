"use strict";
// Import facts: Claude drafts fact lines from a resume or letter you already have, with no tools, and the server shows
// only lines that quote your document word for word. Each is kept, edited or dropped on its own, and the kept ones go
// through the usual save, with its diff and History. Nothing is written until you save.

profileStep("import_facts", {
  render(ctx) {
    const memo = profileFactMemo(ctx);
    memo.step = ctx.step.id;
    const off = !ctx.editable;
    const review = h("div", { class: "profile-review" }, profileReview(null));
    const send = profileDrafter(ctx, (result, err) => profileShowReview(review, result, err));
    const list = profileSuggestions(ctx, memo, send, off);
    const status = profileFactStatus(memo);
    const pasted = h("textarea", { rows: 8, disabled: off, placeholder: "Paste a resume or cover letter here", "aria-label": "A resume or letter to import" });
    // While the offer to draft fact lines from a resume you imported stands, its text is here, so the file needn't be
    // picked again (#550). Lines drafted from that text answer the offer; nothing short of that does, so a run that
    // fails, or other text in the box, leaves it standing (r4 adversarial 5).
    const offer = ctx.data.resume_offer;
    if (!memo.pasted && offer && !off) memo.pasted = offer.text;
    if (memo.pasted) pasted.value = memo.pasted;
    pasted.addEventListener("input", () => { memo.pasted = pasted.value; memo.unasked = true; });
    if (memo.focusBox) {
      // Come from the offer: the box with the resume in it is where you start.
      memo.focusBox = false;
      setTimeout(() => pasted.focus(), 0);
    }
    const ask = (body) => profileAskForFacts(memo, { kind: "import", ...body }, [go, pick], status);
    const draft = async () => {
      const text = pasted.value;
      const drafted = await ask({ text });
      const standing = profileData.resume_offer;
      if (drafted && offer && standing && text === offer.text && standing.text === offer.text) {
        api("/api/profile/resume-offer", { answer: "draft" }).then((data) => {
          profileData.resume_offer = data.resume_offer;
          refresh();
        }, () => {});
      }
    };
    const go = h("button", { class: "btn primary", type: "button", disabled: off || memo.asking, onclick: draft }, "Draft facts from this");
    const refuse = (why) => {
      status.className = "error profile-asked";
      status.textContent = why;
      status.focus();
    };
    const picker = h("input", { type: "file", accept: ".docx,.pdf,.txt,.md", hidden: true });
    const pick = h("button", { class: "btn", type: "button", disabled: off || memo.asking, onclick: () => picker.click() }, "Pick a file…");
    picker.addEventListener("change", () => {
      const file = picker.files && picker.files[0];
      picker.value = "";
      if (!file) return;
      if (file.size > PROFILE_IMPORT_MAX) {
        refuse(`${file.name} is too big: the most Pyrite reads is ${PROFILE_IMPORT_MAX / 1_000_000} MB.`);
        return;
      }
      const reader = new FileReader();
      reader.onerror = () => refuse(`${file.name} couldn't be read from this computer.`);
      reader.onload = () => ask({ name: file.name, data: String(reader.result).replace(/^data:[^,]*,/, "") });
      reader.readAsDataURL(file);
    });
    return {
      main: h("div", { class: "stack profile-form" },
        h("section", { class: "panel stack", "aria-label": "What to import" },
          h("p", { class: "muted" }, "Paste a resume or letter you wrote, or pick it as a .docx, PDF or .txt file. Claude reads only that, with no tools, and suggests lines for your fact bank."),
          pasted, h("div", { class: "row" }, go, pick, picker), status),
        list.box, review),
      aside: h("div", { class: "panel stack" }, h("h2", {}, "How it works"),
        h("p", {}, "Each suggestion quotes the words of your document it rests on. A line that doesn't is left out, and so is one with a number, name or term its quote doesn't have. A line is marked where your words may say you didn't do it, someone else did, or its two numbers go the other way round."),
        h("p", {}, "These checks can miss things, so read each line. Keep what you could back up in an interview, edit it into your own words, and drop the rest. Nothing is saved until you save."),
        h("p", { class: "muted" }, `${spendShort("fact_import")} Each run is counted on the Claude usage panel. The document isn't kept.`, " ", sendsLine("fact_import"))),
    };
  },
});
