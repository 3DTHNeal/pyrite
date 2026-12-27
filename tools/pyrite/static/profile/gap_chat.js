"use strict";
// Gaps to answer › Work with my agent: a chat about several gaps at once. The agent asks, and proposes how big each gap
// still is; gapchat.py checks every proposal against your own words before it's shown. Taking one only fills the same
// answers the form does, so nothing is written until you save. The chat is kept nowhere: it outlives leaving the
// section, since each turn costs, and lasts until the page reloads.

const GAP_CHAT_MOST = 12; // gapchat.MAX_GAPS
const GAP_CHAT_START = 5;
const GAP_CHAT_LONGEST = 4000; // gapchat.MAX_MESSAGE
const gapChatNew = () => ({ gaps: [], started: false, messages: [], asking: false, error: "", typed: "", draw: null });
let gapChat = gapChatNew();

// Where a proposal stands. One you took goes back to waiting if the edits were discarded, and is saved once the gap's
// answer is newer than the one it had.
function gapProposalState(p, form, group) {
  if (p.state !== "kept") return p.state;
  if (form.answers[p.gap] && form.answers[p.gap].from === p) return "kept";
  const answer = group && group.answer;
  if (answer && answer.answer === p.saved && answer.at !== p.before) return "saved";
  return form.answers[p.gap] ? "old" : "waiting";
}

const gapChatDecided = () => gapChat.messages.flatMap((m) => m.proposals || []).filter((p) => ["kept", "dropped"].includes(p.state))
  .map((p) => ({ gap: p.gap, size: p.size, text: p.text || p.fact || "", state: p.state }));

// Whether you're in the middle of the chat: something typed and not sent, an answer on its way, or a card you haven't decided on.
const gapChatWaits = () => Boolean(gapChat.typed.trim() || gapChat.asking
  || gapChat.messages.some((m) => (m.proposals || []).some((p) => p.state === "waiting"
    && ((profileData && profileData.gaps) || { groups: [] }).groups.some((g) => g.id === p.gap))));
// Whether a reload would lose any of it: it holds until each gap in the chat has a card you've decided on.
const gapChatHeld = () => gapChatWaits() || Boolean(gapChat.messages.length
  && !gapChat.gaps.every((id) => gapChatDecided().some((p) => p.gap === id)));

// One turn. `said` is your message, or "" to have the agent open. The answer lands in whatever drawing of the chat is
// on show by then, and one to a chat you've since closed is dropped.
async function gapChatTurn(said) {
  const chat = gapChat;
  chat.asking = true;
  chat.error = "";
  chat.started = true;
  if (said) chat.messages.push({ from: "you", text: said });
  chat.draw();
  let answered = false;
  // The cards this message may take back: those waiting for you, and those you've accepted and not saved.
  const cards = chat.messages.flatMap((m) => m.proposals || []).filter((p) => ["waiting", "kept"].includes(p.state)).slice(-48);
  try {
    const turn = await api("/api/gaps/chat", { gaps: chat.gaps, decided: gapChatDecided(),
      cards: cards.map((p) => ({ text: p.text, quotes: p.quotes, kept: p.state === "kept" })), messages: chat.messages.map(({ from, text }) => ({ from, text })) });
    if (chat !== gapChat) return;
    const proposals = turn.proposals.map((p) => ({ ...p, state: "waiting" }));
    // A later word on a gap takes the place of one you hadn't decided on.
    const again = new Set(proposals.map((p) => p.gap));
    chat.messages.flatMap((m) => m.proposals || []).forEach((p) => { if (p.state === "waiting" && again.has(p.gap)) p.state = "old"; });
    turn.taken_back.forEach(({ card, gone, warning }) => {
      const p = cards[card];
      if (gone && p.state === "waiting") p.state = "gone";
      else if (["waiting", "kept"].includes(p.state)) p.warning = warning;
    });
    chat.messages.push({ from: "agent", text: turn.message, proposals, left_out: turn.left_out });
    answered = true;
  } catch (err) {
    if (chat !== gapChat) return;
    chat.error = err.message;
    // What you wrote goes back in the box, so it can be sent again.
    if (said) {
      chat.messages.pop();
      chat.typed = chat.typed.trim() ? `${said}\n\n${chat.typed}` : said;
    } else if (!chat.messages.length) chat.started = false;
  } finally {
    chat.asking = false;
  }
  if (chat.draw(true)) return;
  toastInTurn(answered ? "Your agent answered, on Profile › Gaps to answer." : "Your agent couldn't answer. Profile › Gaps to answer says why.");
}

function gapChatPanel(ctx, { form, groups, changed }) {
  const found = ctx.data.gaps;
  const off = !ctx.editable;
  const byId = new Map(groups.map((g) => [g.id, g]));
  const on = (el, type, handler) => { el.addEventListener(type, handler); return el; };
  const root = h("div", { class: "stack gap-chat" });
  gapChat.gaps = gapChat.gaps.filter((id) => byId.has(id));
  const cost = () => h("p", { class: "muted" }, `Each message uses your Claude plan. ${spendShort("gap_chat")} `, sendsLine("gap_chat"));

  // ---- choosing ----
  const chooser = () => {
    const triage = groups.filter((g) => g.size === "triage" && g.count >= found.ask_from);
    const once = groups.filter((g) => g.size === "triage" && g.count < found.ask_from);
    const sized = groups.filter((g) => g.size !== "triage" && g.size !== "dismissed" && g.size !== "yes");
    // What you'd selected in the list, or the ones that come up most.
    if (!gapChat.gaps.length) {
      gapChat.gaps = (gapLook.picked.size ? groups.filter((g) => gapLook.picked.has(g.id)).slice(0, GAP_CHAT_MOST)
        : ([triage, once, sized].find((some) => some.length) || []).slice(0, GAP_CHAT_START)).map((g) => g.id);
    }
    const said = h("p", { class: "muted", "aria-live": "polite" });
    const go = h("button", { class: "btn primary", type: "button", onclick: () => {
      gapChatTurn("");
      const box = root.querySelector("textarea");
      if (box) box.focus();
    } }, "Start");
    const count = () => {
      const full = gapChat.gaps.length >= GAP_CHAT_MOST;
      said.textContent = `${gapChat.gaps.length} of up to ${GAP_CHAT_MOST} chosen.${full ? " Untick one to choose another." : ""}`;
      // Closed over ones you've chosen, a fold says so.
      root.querySelectorAll(".gap-choose details").forEach((fold) => {
        const chosen = fold.querySelectorAll("input:checked").length;
        fold.querySelector(".gap-fold-chosen").textContent = chosen ? `, ${chosen} chosen` : "";
      });
      go.disabled = off || gapChat.asking || !gapChat.gaps.length;
      root.querySelectorAll(".gap-choose input").forEach((box) => { box.disabled = off || (!box.checked && gapChat.gaps.length >= GAP_CHAT_MOST); });
    };
    const box = (g) => {
      const input = h("input", { type: "checkbox", disabled: off });
      input.checked = gapChat.gaps.includes(g.id);
      on(input, "change", () => {
        gapChat.gaps = input.checked ? [...gapChat.gaps, g.id] : gapChat.gaps.filter((id) => id !== g.id);
        count();
      });
      return h("label", { class: "gap-choice" }, input, h("span", {}, g.label, " ", h("small", { class: "muted" },
        `${g.size === "triage" ? "" : `${gapLabel(found, g.size)}, `}${profileCount(g.count, "application")}`)));
    };
    const picked = (those) => those.some((g) => gapChat.gaps.includes(g.id));
    const others = groups.filter((g) => !triage.includes(g) && !once.includes(g) && !sized.includes(g) && gapChat.gaps.includes(g.id));
    fill(root,
      h("p", {}, "Your agent asks what you've really done, then proposes how big each gap still is. You take, edit or turn down each one, and nothing is saved until you save."),
      groups.length ? h("fieldset", { class: "gap-choose" }, h("legend", {}, "Which gaps to work on"), said,
        [...triage, ...others].map(box),
        once.length ? h("details", { class: "gap-choose-once", open: picked(once) }, h("summary", {}, `Raised by only one application (${once.length})`, h("span", { class: "gap-fold-chosen" })), once.map(box)) : null,
        sized.length ? h("details", { open: !(triage.length || once.length) || picked(sized) }, h("summary", {}, `Gaps you've already sized (${sized.length})`, h("span", { class: "gap-fold-chosen" })), sized.map(box)) : null)
        : h("p", { class: "muted" }, "There are no gaps to work on yet."),
      h("div", { class: "row" }, go),
      off ? h("p", { class: "muted" }, "The demo doesn't run Claude. In your own workspace, this works through your gaps with you.") : cost(),
      h("p", { class: "error", role: "alert", tabindex: "-1" }, gapChat.error));
    count();
  };

  // ---- a proposal ----
  const take = (p) => {
    const group = byId.get(p.gap);
    const titles = gapFactSections(ctx);
    const home = titles.find((title) => title.toLowerCase() === p.section.toLowerCase());
    p.replaced = form.answers[p.gap] || null;
    p.before = group.answer ? group.answer.at : "";
    p.saved = p.size;
    p.state = "kept";
    p.editing = false;
    form.answers[p.gap] = gapAnswer(ctx, group, p.size, { from: p, note: p.note, ...(p.fact ? { how: "line", fact: p.fact }
      : p.text && p.size !== "no" ? { how: "new", text: p.text, section: home || (p.section ? GAP_NEW_SECTION : titles[0] || GAP_NEW_SECTION), newSection: home ? "" : p.section } : {}),
    ...(p.size === "no" && p.text ? { lack: p.text } : {}) });
  };
  const untake = (p) => {
    if (p.replaced) form.answers[p.gap] = p.replaced;
    else delete form.answers[p.gap];
    p.state = "waiting";
    p.editing = false;
  };

  const proposal = (p) => {
    const group = byId.get(p.gap);
    const box = h("section", { class: "gap-proposal", "aria-label": `Proposed for ${group ? group.label : p.gap}` });
    let was = "";
    let looks = "";
    const draw = (land) => {
      const state = group ? gapProposalState(p, form, group) : "old";
      // An answer coming in doesn't take the box you're typing in from under you, and a card it leaves as it was isn't
      // drawn again, which a screen reader would read out.
      if (!land && state === "kept" && was === state && box.contains(document.activeElement)) return;
      const looking = JSON.stringify([state, p.warning, p.editing, form.answers[p.gap] && gapSent(ctx, p.gap, form.answers[p.gap])]);
      if (!land && looks === looking) return;
      was = state;
      looks = looking;
      if (state === "waiting") p.state = "waiting";
      const button = (label, act, cls = "btn small") => h("button", { class: cls, type: "button", "aria-label": `${label}: ${group.label}`,
        onclick: (e) => { if (e.detail < 2) act(); } }, label); // A double click's second press would land on what the first one drew.
      const decide = (act) => () => { act(); changed(true); drawProposals(); draw("button, select"); };
      const a = form.answers[p.gap];
      // Once taken, it reads as what a save would write, with any edit of yours in it.
      const now = state === "kept" ? { size: a.answer, ...gapSent(ctx, p.gap, a) } : p;
      const fact = now.text || now.fact;
      fill(box,
        h("div", { class: "row" }, h("b", {}, group ? group.label : p.gap), pill("info", gapLabel(found, now.size)),
          state === "kept" ? pill("warn", "not saved yet") : state === "saved" ? pill("good", "saved") : state === "dropped" ? pill("", "turned down")
            : state === "gone" ? pill("", "taken back") : state === "old" ? pill("", "replaced") : null),
        state !== "kept" || !p.editing ? [
          fact ? h("p", {}, `${now.size === "no" ? "Listed as something drafts can't claim (Unsupported)" : now.fact ? "Already in your facts" : `New fact, under ${now.section || gapFactSections(ctx)[0] || "a new section"}`}: `, h("b", {}, fact)) : null,
          now.note ? h("p", {}, "Note for the drafter: ", now.note) : null,
          p.quotes.length ? h("p", { class: "muted" }, "From your words: ", p.quotes.map((q) => `“${q}”`).join(" ")) : null,
          p.warning ? h("p", { class: "callout warn" }, p.warning) : null] : null,
        state === "waiting" ? h("div", { class: "row" },
          button("Accept", decide(() => take(p)), "btn small primary"),
          button("Turn down", decide(() => { p.state = "dropped"; })),
          a ? h("small", { class: "muted" }, "Accepting takes the place of your unsaved answer.") : null) : null,
        ["dropped", "gone"].includes(state) && group ? h("div", {}, button("Undo", decide(() => { p.state = "waiting"; }))) : null,
        state === "kept" && !p.editing ? h("div", { class: "row" }, button("Edit", () => { p.editing = true; draw("select"); }), button("Undo", decide(() => untake(p)))) : null,
        state === "kept" && p.editing ? gapEditor(ctx, group, a, { changed, redraw: () => draw("select"),
          clear: decide(() => untake(p)), done: () => { p.editing = false; draw("button"); } }) : null);
      const next = land && box.querySelector(land);
      if (next) next.focus({ preventScroll: true });
    };
    draw();
    return { el: box, draw };
  };

  // ---- the chat ----
  let drawn = new Map(); // Each message already in the log, so an answer adds to it and is read out on its own.
  const cards = [];
  const drawProposals = () => { cards.forEach((card) => card.draw()); drawEveryone(); };
  const everyone = h("div", { class: "gap-every" });
  const waiting = () => gapChat.messages.flatMap((m) => m.proposals || []).filter((p) => p.state === "waiting" && byId.has(p.gap) && !form.answers[p.gap]);
  // A new fact is a claim drafts can make of you, and no check reads every wish or denial, so each is taken by itself.
  const claims = (p) => Boolean(p.text) && p.size !== "no";
  const open = () => waiting().filter((p) => !p.warning && !claims(p));
  const drawEveryone = () => {
    const those = open();
    const facts = waiting().filter(claims).length;
    fill(everyone, facts > 1 || (facts && those.length) ? h("p", { class: "muted" }, "Accept each new fact by itself, once you've read it against your words: drafts can claim it.") : null,
      those.length > 1 ? h("button", { class: "btn small", type: "button", onclick: () => {
      open().forEach(take);
      changed(true);
      drawProposals();
      const box = root.querySelector("textarea");
      if (box) box.focus();
    } }, `Accept all ${those.length}`) : null);
  };
  const message = (m) => h("div", { class: `gap-said ${m.from}` },
    h("b", {}, m.from === "you" ? "You" : "Your agent"),
    h("p", {}, m.text),
    (m.proposals || []).map((p) => {
      const card = proposal(p);
      cards.push(card);
      return card.el;
    }),
    (m.left_out || []).length ? h("details", { class: "gap-left", open: !(m.proposals || []).length }, h("summary", {}, `${profileCount(m.left_out.length, "proposal")} left out by Pyrite's checks`),
      h("ul", {}, m.left_out.map((left) => h("li", {}, h("b", {}, left.label), left.text ? `, “${left.text}”: ` : ": ", left.why)))) : null);

  let parts = null;
  const chatting = () => {
    const log = h("div", { class: "gap-log", role: "log", "aria-label": "The chat with your agent" });
    const status = h("p", { class: "muted", role: "status" });
    const failed = h("p", { class: "error", role: "alert" });
    const box = h("textarea", { rows: 3, "aria-label": "Your message", placeholder: "What you've done, in your own words. One message can cover several gaps." });
    box.value = gapChat.typed;
    const submit = () => {
      const said = box.value.trim();
      if (!said || gapChat.asking) return;
      if (said.length > GAP_CHAT_LONGEST) {
        failed.textContent = `A message can be up to ${GAP_CHAT_LONGEST.toLocaleString()} characters, and this is ${said.length.toLocaleString()}. Send it in parts.`;
        return;
      }
      gapChat.typed = box.value = "";
      box.focus(); // Send is about to be disabled, which would drop the focus.
      gapChatTurn(said);
    };
    const go = h("button", { class: "btn primary", type: "button", onclick: submit }, "Send");
    on(box, "input", () => { gapChat.typed = box.value; go.disabled = gapChat.asking || !box.value.trim(); });
    on(box, "keydown", (e) => {
      if (e.key !== "Enter" || !(e.ctrlKey || e.metaKey) || e.isComposing) return;
      e.preventDefault();
      submit();
    });
    const again = h("button", { class: "btn", type: "button", onclick: () => {
      if (gapChat.messages.length && !window.confirm("Start a new chat? This one isn't kept. Anything you've accepted stays in your unsaved changes.")) return;
      const draw = gapChat.draw;
      gapChat = gapChatNew();
      gapChat.draw = draw;
      parts = null;
      gapChat.draw();
      const first = root.querySelector("input, button");
      if (first) first.focus();
    } }, "Start a new chat");
    drawn = new Map();
    cards.length = 0;
    parts = { log, status, failed, box, go };
    fill(root, h("p", { class: "muted" }, "Working on: ", gapChat.gaps.map((id) => (byId.get(id) || { label: id }).label).join(", ")),
      log, status, everyone, failed, box, h("div", { class: "row" }, go, again, h("small", { class: "muted" }, "Ctrl+Enter sends. The chat isn't kept once the page reloads.")), cost());
  };

  // Draws the chat as it is now, and says whether it's on show to be seen. `answered` is once a turn has ended.
  const draw = (answered) => {
    if (answered && !root.isConnected) return false;
    if (!gapChat.started) {
      parts = null;
      chooser();
      if (answered && gapChat.error) root.querySelector(".error").focus();
      return root.isConnected && !$("view-profile").hidden;
    }
    if (!parts) chatting();
    [...drawn].forEach(([m, el]) => { if (!gapChat.messages.includes(m)) { el.remove(); drawn.delete(m); } });
    let last = null;
    gapChat.messages.forEach((m) => {
      if (drawn.has(m)) return;
      last = message(m);
      drawn.set(m, last);
      parts.log.append(last);
    });
    drawProposals();
    parts.status.textContent = gapChat.asking ? "Your agent is answering. This can take a minute…" : "";
    parts.failed.textContent = gapChat.error;
    if (parts.box.value !== gapChat.typed) parts.box.value = gapChat.typed;
    parts.go.disabled = gapChat.asking || !parts.box.value.trim();
    if (last && root.isConnected) {
      // Your box and what's new above it, or the start of what's new where both don't fit.
      parts.box.scrollIntoView({ block: "nearest" });
      if (last.getBoundingClientRect().top < 72) last.scrollIntoView({ block: "start" });
    }
    return root.isConnected && !$("view-profile").hidden;
  };
  gapChat.draw = draw;
  draw();
  return root;
}
