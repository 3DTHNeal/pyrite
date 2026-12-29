"use strict";
// My roles: for each kind of role, what drafts lead with from your background, and what they use too where a posting
// gives a reason. The picks come from facts.md and go in run-notes.md, and so does a role type's line in your own words,
// under Emphasis by track, which is typed here and nowhere else. A role is one Roles you want has, or one of your own
// that takes a job by the words in its title. Suggest picks has Claude choose from the same list, with no tools: what
// it suggests is only shown, until you take it and save.

// What Suggest picks was asked and answered, kept while you're elsewhere since each run costs, until the page reloads.
// Each is one role's: its name as the card has it now and as it was saved, whether it's running, and what came back.
const myRolesAsked = [];
let myRolesOpen = ""; // The role opened last, so a save, which draws the section again, leaves it open.

profileStep("my_roles", {
  render(ctx) {
    const data = ctx.data.my_roles;
    const memo = ctx.memo;
    const off = !ctx.editable;
    const options = new Map(data.options.map((o) => [o.ref, o]));
    const FOUND = 8;
    const fresh = (name, was) => ({ was, name, titles: [], lead: [], also: [], emphasis: "", gone: [], open: false, removed: false, asked: null });
    const same = (a, b) => a.trim().toLowerCase() === b.trim().toLowerCase();
    if (!memo.form) {
      memo.form = [
        ...data.roles.map((r) => ({ ...fresh(r.name, r.name), emphasis: r.emphasis, titles: [...r.titles], lead: [...r.lead], also: [...r.also], gone: r.gone })),
        ...data.tracks.map((t) => fresh(t.name, null)),
      ];
      memo.leads = { ...data.leads };
      const first = memo.form.find((r) => r.name && r.name === myRolesOpen) || (memo.form.length === 1 ? memo.form[0] : null);
      if (first) first.open = true;
      memo.form.forEach((r) => { r.asked = myRolesAsked.find((a) => same(a.name, r.name) || same(a.was, r.name)) || null; });
    }
    const form = memo.form;
    const leads = memo.leads; // Each role type's line in your own words, by its name.
    let jobs = data.jobs;
    const typeOf = (role) => data.track_names.find((n) => same(n, role.name));
    const isTrack = (role) => Boolean(typeOf(role));
    // The card a role type's line is typed on: its own, or with none, as once that's renamed, the first with its name.
    const lineCard = (type) => {
      const named = form.filter((r) => !r.removed && typeOf(r) === type);
      return named.find((r) => same(r.was === null ? r.name : r.was, type)) || named[0];
    };
    const review = h("div", { class: "profile-review" }, profileReview(null));
    const cards = new Map();
    const send = profileDrafter(ctx, (result, err) => {
      profileShowReview(review, result, err);
      if (result) {
        jobs = result.preview.jobs;
        cards.forEach((card, role) => card.tell(role));
      }
    });
    const changed = (now) => send({ roles: form.filter((r) => !r.removed)
      .map((r) => ({ was: r.was, name: r.name, titles: r.titles, lead: r.lead, also: r.also })), leads }, now);

    const nameOf = (ref) => {
      const option = options.get(ref);
      return !option ? ref : option.kind === "section" ? `All of ${option.text}` : option.text;
    };
    const cut = (text, most = 60) => (text.length > most ? `${text.slice(0, most).trimEnd()}…` : text);

    // One pick in a list, with what moves it, moves it to the other list or takes it off. Focus stays with the pick as it
    // moves, or goes to the search box once it has left the list.
    const pickRow = (role, list, ref, card) => {
      const picks = role[list];
      const at = picks.indexOf(ref);
      const other = list === "lead" ? "also" : "lead";
      const act = (text, label, disabled, run) => h("button", { class: "btn small", type: "button", "aria-label": `${label}: ${cut(nameOf(ref))}`, title: label,
        disabled: off || disabled, onclick: () => { run(); card.redraw(); card.focusPick(list, ref, text); changed(true); } }, text);
      return h("li", {},
        h("span", { class: "my-role-pick" }, nameOf(ref),
          role.gone.includes(ref) ? h("small", { class: "error" }, " Not in your fact bank any more, so drafts skip it. Take it off, or pick what replaced it.") : null),
        h("span", { class: "my-role-acts" },
          list === "lead" ? [
            act("↑", "Move up", at === 0, () => { picks.splice(at, 1); picks.splice(at - 1, 0, ref); }),
            act("↓", "Move down", at === picks.length - 1, () => { picks.splice(at, 1); picks.splice(at + 1, 0, ref); })] : null,
          act(list === "lead" ? "Also use" : "Lead with", list === "lead" ? "Use it too, instead of leading with it" : "Lead with it", false,
            () => { picks.splice(at, 1); role[other].push(ref); }),
          act("✕", "Take off", false, () => { picks.splice(at, 1); })));
    };

    const roleCard = (role) => {
      const card = {};
      const track = role.was === null && isTrack(role) && data.tracks.some((t) => t.name === role.name);
      const said = h("span", { class: "muted my-role-said" });
      const title = h("b", {}, role.name || "New role");
      const takes = h("p", { class: "muted", "aria-live": "polite" });
      const tell = () => {
        const picks = role.lead.length + role.also.length;
        title.textContent = role.name || "New role";
        said.textContent = role.lead.length ? `Leads with ${cut(nameOf(role.lead[0]).replace(/^All of /, "all of "))}${picks > 1 ? `, and ${picks - 1} more` : ""}`
          : picks ? `${profileCount(picks, "pick")}, none leading` : "Nothing picked";
        const found = jobs[role.name.trim()];
        // Unsaid until the server has counted a role with this name.
        const words = !found ? "" : !found.count ? "No open job is one now."
          : `${profileCount(found.count, "open job")}: ${found.named.join(" · ")}${found.count > found.named.length ? " …" : ""}`;
        if (takes.textContent !== words) takes.textContent = words;
      };

      const name = h("input", { type: "text", value: role.name, disabled: off, "aria-label": "Role name", maxlength: 80, placeholder: "Such as Product management" });
      name.addEventListener("input", () => { role.name = name.value; myRolesOpen = role.name.trim(); if (role.asked) role.asked.name = role.name; tell(); hint(); cards.forEach((each) => each.drawLeads()); changed(); });

      const chips = h("div", { class: "profile-chips" });
      const drawTitles = () => fill(chips, role.titles.map((words) => h("span", { class: "profile-chip" }, h("span", {}, words),
        h("button", { type: "button", "aria-label": `Take off ${words}`, title: `Take off ${words}`, disabled: off, onclick: () => {
          role.titles.splice(role.titles.indexOf(words), 1);
          drawTitles();
          changed(true);
        } }, "✕"))));
      const how = h("small", { class: "muted" });
      const hint = () => { how.textContent = isTrack(role)
        ? "It takes every job Pyrite files under this role type. Words here also take any job whose title has them, whatever type it's filed under."
        : "It takes any job whose title has these words, whatever type Pyrite filed it under. Add at least one."; };

      // A role type's line in your own words. A role of your own has none to edit, but what the file says of it shows.
      const ownWords = h("div", {});
      const drawLeads = () => {
        const type = typeOf(role);
        if (type && lineCard(type) !== role) { fill(ownWords); return; }
        const box = type ? h("input", { type: "text", value: leads[type], disabled: off, "aria-label": `What drafts lead with for ${type}`,
          placeholder: "Such as: the evaluation harness and the pilot results lead" }) : null;
        if (box) box.addEventListener("input", () => { leads[type] = box.value; changed(); });
        fill(ownWords, box ? profileField("What drafts lead with", box, "Saved under Emphasis by track in run-notes.md, which the daily run reads.")
          : role.emphasis ? h("p", { class: "muted" }, `Your run notes also say: ${role.emphasis}`) : null);
      };

      const picked = h("div", { class: "stack" });
      const list = (which, label, help) => h("div", { class: "profile-field" }, h("span", {}, label), h("small", { class: "muted" }, help),
        role[which].length ? h(which === "lead" ? "ol" : "ul", { class: "my-role-picks" }, role[which].map((ref) => pickRow(role, which, ref, card)))
          : h("small", { class: "muted" }, "Nothing yet."));
      const add = (ref, which) => {
        ["lead", "also"].forEach((each) => { role[each] = role[each].filter((r) => r !== ref); });
        role[which].push(ref);
      };

      // Everything in the record, narrowed as you type: its sections and credentials until then, since it can hold hundreds of facts.
      const query = h("input", { type: "search", disabled: off, "aria-label": "Find something in your background", placeholder: "Find a fact, a project or a degree" });
      const results = h("ul", { class: "my-role-find" });
      const more = h("small", { class: "muted", "aria-live": "polite" });
      const drawFound = () => {
        const words = query.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
        const taken = new Set([...role.lead, ...role.also]);
        const match = data.options.filter((o) => (words.length
          ? words.every((w) => `${o.group} ${o.text}`.toLowerCase().includes(w)) : o.kind !== "fact"));
        const all = match.filter((o) => !taken.has(o.ref));
        const shown = words.length ? all.slice(0, FOUND) : all;
        fill(results, shown.map((o) => h("li", {},
          h("span", { class: "my-role-pick" }, nameOf(o.ref), o.kind === "fact" ? h("small", { class: "muted" }, ` ${o.group}`) : null),
          h("span", { class: "my-role-acts" }, [["lead", "Lead with"], ["also", "Also use"]].map(([which, label]) =>
            h("button", { class: "btn small", type: "button", disabled: off, "aria-label": `${label}: ${cut(nameOf(o.ref))}`, onclick: () => {
              add(o.ref, which);
              redraw();
              query.focus();
              changed(true);
            } }, label))))));
        more.textContent = words.length && !match.length ? "Nothing in your fact bank has those words."
          : words.length && !all.length ? "You've picked everything that has those words."
          : all.length > shown.length ? `${all.length - shown.length} more. Add a word to narrow it.` : "";
      };
      query.addEventListener("input", drawFound);

      const offered = h("div", { class: "my-role-suggested", tabindex: "-1" });
      const heard = h("p", { class: "visually-hidden", "aria-live": "polite" });
      const drawOffered = () => {
        const asked = role.asked;
        if (!asked) { fill(offered); return; }
        if (asked.running) {
          fill(offered, h("p", { class: "muted" }, "Claude is reading your background. This takes a minute or two…"));
          return;
        }
        if (asked.error) { fill(offered, h("p", { class: "error", role: "alert" }, asked.error)); return; }
        const rows = [...asked.lead.map((p) => ["lead", p]), ...asked.also.map((p) => ["also", p])]
          .filter(([, p]) => !role.lead.includes(p.ref) && !role.also.includes(p.ref));
        const button = (label, p, run) => h("button", { class: "btn small", type: "button", disabled: off,
          "aria-label": `${label}: ${cut(nameOf(p.ref))}`, onclick: () => { run(); offered.focus(); } }, label);
        fill(offered, h("b", {}, rows.length ? "Claude suggests" : asked.none ? "Claude found nothing to suggest for this role." : "No suggestions left."),
          rows.length ? h("ul", { class: "my-role-find" }, rows.map(([which, p]) => h("li", {},
            h("span", { class: "my-role-pick" }, nameOf(p.ref), h("small", { class: "muted my-role-why" }, p.why)),
            h("span", { class: "my-role-acts" },
              button(which === "lead" ? "Lead with" : "Also use", p, () => { add(p.ref, which); redraw(); changed(true); }),
              button("Dismiss", p, () => { asked[which] = asked[which].filter((each) => each !== p); drawOffered(); }))))) : null,
          rows.length > 1 ? h("div", { class: "row" }, h("button", { class: "btn", type: "button", disabled: off, onclick: () => {
            rows.forEach(([which, p]) => add(p.ref, which));
            redraw();
            offered.focus();
            changed(true);
          } }, "Use all of these")) : null);
      };
      const ask = h("button", { class: "btn", type: "button", disabled: off || myRolesAsked.some((a) => a.running), onclick: async () => {
        if (!role.name.trim()) { name.focus(); return; }
        const asked = { name: role.name, was: role.was || role.name, running: true, error: "", lead: [], also: [], none: false };
        if (role.asked) myRolesAsked.splice(myRolesAsked.indexOf(role.asked), 1);
        myRolesAsked.push(asked);
        role.asked = asked;
        cards.forEach((card) => { card.ask.disabled = true; });
        drawOffered();
        offered.focus();
        try {
          const found = await api("/api/profile/suggest-picks", { name: role.name.trim(), titles: role.titles });
          Object.assign(asked, { lead: found.lead, also: found.also, none: !found.lead.length && !found.also.length });
        } catch (err) {
          asked.error = err.message;
        } finally {
          asked.running = false;
        }
        // Drawn on whichever card is on the page now: a save meanwhile draws the section again.
        const box = document.querySelector(".my-roles");
        if (box && box.drawAsked) box.drawAsked(asked);
        if (!box || !box.getClientRects().length) toastInTurn(asked.error ? `My roles got no picks for ${asked.name.trim()}: ${asked.error}` : `My roles has Claude's picks for ${asked.name.trim()}.`);
      } }, "Suggest picks");

      const redraw = () => {
        fill(picked, list("lead", "Lead with", "In this order, wherever the posting has a use for it."),
          list("also", "Also use", "When the posting gives a reason to."));
        drawFound();
        drawOffered();
        tell();
      };
      const remove = h("button", { class: "btn small danger", type: "button", disabled: off, onclick: () => {
        if (role.was === null) form.splice(form.indexOf(role), 1);
        else role.removed = true;
        draw();
        (role.removed ? role.keep : another).focus();
        changed(true);
      } }, "Take this role off");
      const box = h("details", { class: "panel my-role", open: role.open },
        h("summary", {}, title, " ", said),
        h("div", { class: "stack" },
          track ? null : profileField("Role name", name),
          ownWords,
          h("div", { class: "profile-field" }, h("span", {}, "Job titles"), chips,
            profileAdder(ctx, "Words in a job title", "Add", (value) => {
              if (!role.titles.some((t) => t.toLowerCase() === value.toLowerCase())) role.titles.push(value);
              drawTitles();
              changed(true);
            }), how),
          takes, picked,
          h("div", { class: "row" }, ask, h("small", { class: "muted" }, `${spendShort("role_picks")} `, sendsLine("role_picks"))),
          offered, heard,
          h("div", { class: "profile-field" }, h("span", {}, "Add from your background"),
            data.options.length ? [query, results, more]
              : h("small", { class: "muted" }, "Your fact bank has nothing to pick yet. ", h("a", { href: "#profile/achievements" }, "Add facts under Achievements"), ".")),
          track ? null : h("div", { class: "row" }, h("span", { class: "spacer" }), remove)));
      box.addEventListener("toggle", () => { role.open = box.open; if (box.open) myRolesOpen = role.name.trim(); });
      // After a press on a pick: its own row again, or with the button now off, the one beside it.
      const focusPick = (which, ref, text) => {
        const at = role[which].indexOf(ref);
        const row = at < 0 ? null : picked.querySelectorAll(which === "lead" ? "ol > li" : "ul > li")[at];
        const buttons = row ? [...row.querySelectorAll("button:not(:disabled)")] : [];
        (buttons.find((b) => b.textContent === text) || buttons[0] || query).focus();
      };
      Object.assign(card, { tell, ask, drawLeads, drawOffered, offered, heard, name, box, redraw, focusPick });
      drawTitles();
      hint();
      drawLeads();
      redraw();
      cards.set(role, card);
      return box;
    };

    const holder = h("div", { class: "stack my-roles" });
    const draw = () => {
      cards.clear();
      fill(holder, form.map((role) => (role.removed
        ? h("div", { class: "callout" }, h("span", {}, `${role.name || "This role"} will be taken off when you save. `),
          role.keep = h("button", { class: "btn small", type: "button", onclick: () => {
            role.removed = false;
            draw();
            cards.get(role).box.querySelector("summary").focus();
            changed(true);
          } }, "Keep it"))
        : roleCard(role))));
    };
    holder.drawAsked = (asked) => {
      cards.forEach((card, role) => {
        card.ask.disabled = off;
        if (role.asked !== asked) return;
        // Focus goes to the answer only from where the wait left it, never out of something being typed.
        const waiting = document.activeElement === document.body || card.offered.contains(document.activeElement);
        card.drawOffered();
        const many = asked.lead.length + asked.also.length;
        if (!asked.error) card.heard.textContent = many ? `Claude suggests ${profileCount(many, "pick")}.` : "Claude found nothing to suggest.";
        if (waiting && role.open) card.offered.focus({ preventScroll: true });
      });
    };
    draw();
    const another = h("button", { class: "btn", type: "button", disabled: off, onclick: () => {
      const role = form.find((r) => !r.removed && !r.name.trim() && !r.lead.length && !r.also.length && !r.titles.length) || fresh("", null);
      form.forEach((r) => { r.open = false; });
      role.open = true;
      if (!form.includes(role)) form.push(role);
      draw();
      cards.get(role).name.focus();
    } }, "+ Add a role");
    return {
      main: h("div", { class: "stack profile-form" }, holder, h("div", {}, another), review),
      aside: h("div", { class: "panel stack" }, h("h2", {}, "How it works"),
        h("p", {}, "Pick what a hiring manager for that role should see first. A draft for one of its jobs leads with your picks where the posting has a use for them."),
        h("p", {}, "A picked section means all its facts. Pick single facts when only some of it matters."),
        h("p", {}, "A job is one role: the one whose title words it has, the longest if two do, or else its role type's."),
        h("p", { class: "muted" }, "Picks only order what your fact bank already says. They approve nothing, and the fact check is the same.")),
    };
  },
});
