"use strict";
// Roles you want: the kinds of role Pyrite keeps from the boards. Each is a [[track]] in search.toml with plain job
// titles, and any patterns written by hand, which stay as they are. [scoring] holds the words that make a title senior,
// the titles never kept, and the points for skills and flags. What drafts lead with for each goes in run-notes.md, as
// does Roles so far, a line of prose about the kinds of role you've gone for. A role type can be limited to some of the
// industries under [[promote.industry]], picked from the names there.
// Every change is scored against your prospects by the real scorer, so the section shows what would be left out first.

profileStep("roles", {
  render(ctx) {
    const data = ctx.data.roles;
    const memo = ctx.memo;
    const off = !ctx.editable;
    const newTrack = () => ({ index: null, name: "", titles: [], patterns: [], needs_level: false, local_only: false, industries: [], emphasis: "", removed: false });
    // Nothing filled in yet, so it isn't sent, and leaving it is no change.
    const blank = (t) => t.index === null && !t.name.trim() && !t.titles.length && !t.patterns.length && !t.needs_level && !t.local_only
      && !t.industries.length && !t.emphasis.trim();
    if (!memo.form) {
      memo.form = {
        tracks: data.tracks.map((t) => ({ index: t.index, name: t.name, titles: [...t.titles], patterns: [...t.patterns],
          needs_level: t.needs_level, local_only: t.local_only, industries: [...t.industries], emphasis: t.emphasis, removed: false })),
        roles_so_far: data.roles_so_far.text,
        level_top: [...data.level_top], level_mid: [...data.level_mid], exclude_titles: [...data.exclude_titles],
        keywords: data.keywords.map((row) => [...row]), flags: data.flags.map((row) => [...row]),
        min_score: data.min_score, tailor_min_score: data.tailor_min_score, relocate_min_score: data.relocate_min_score,
        skills: [], test: "",
      };
    }
    const form = memo.form;
    // With no role type yet, one is open to fill in, so it's the first box in sight (#714).
    if (!off && !form.tracks.length) form.tracks.push(newTrack());
    const original = (index) => data.tracks.find((t) => t.index === index) || { titles: [], patterns: [], industries: [] };
    const review = h("div", { class: "profile-review" }, profileReview(null));
    const prospects = h("div", { class: "stack" });
    const tested = h("div", { "aria-live": "polite" });
    const leftOut = h("div", { class: "stack" });
    let last = null;
    const send = profileDrafter(ctx, (result, err) => {
      profileShowReview(review, result, err);
      showNeeds(Boolean(err));
      if (result) {
        last = result.preview;
        showProspects();
        showTest();
        showBlocked();
        profileLeftOut(leftOut, last.left_out, "title");
      }
    });
    // A role type you're still filling in has no title yet, which the draft refuses, so it waits until you leave it (#690).
    const cards = new Map();
    const needs = new Map(); // What each role type still needs and the boxes for it, as its card has them.
    let held = null;
    const filling = () => form.tracks.find((t) => !t.removed && !(t.name.trim() && (t.titles.length || t.patterns.length))
      && (t.name.trim() || t.titles.length || t.patterns.length) && cards.has(t) && cards.get(t).contains(document.activeElement)) || null;
    const changed = (now) => {
      held = filling();
      if (held) ctx.typing();
      else draft(now);
    };
    // Counted as an edit meanwhile, so the footer's button doesn't grow under the mouse as you press it, and miss (#709).
    profileHolding = () => Boolean(held);
    const lacks = (t) => (t.removed ? null : !t.name.trim() && (t.titles.length || t.patterns.length) ? "name"
      : t.name.trim() && !t.titles.length && !t.patterns.length ? "titles" : null);
    const showNeeds = (refused) => form.tracks.forEach((t) => {
      const card = needs.get(t);
      if (!card) return;
      card.name.textContent = refused && lacks(t) === "name" ? "Add a name." : "";
      card.titles.textContent = refused && lacks(t) === "titles" ? "Add at least one job title." : "";
    });
    profileRefused = () => {
      const track = form.tracks.find((t) => lacks(t) && needs.has(t));
      if (!track) return false;
      const field = needs.get(track).boxes[lacks(track)];
      if (lookOn) lookOpen(field);
      field.scrollIntoView({ block: "center" });
      field.focus({ preventScroll: true });
      return true;
    };
    const draft = (now) => send({
      tracks: form.tracks.filter((t) => !t.removed && !blank(t)).map((t) => ({ index: t.index, name: t.name, titles: t.titles,
        patterns: t.patterns, needs_level: t.needs_level, local_only: t.local_only, industries: t.industries, emphasis: t.emphasis })),
      roles_so_far: form.roles_so_far,
      level_top: form.level_top, level_mid: form.level_mid, exclude_titles: form.exclude_titles,
      keywords: form.keywords, flags: form.flags, skills: form.skills, test: form.test,
      min_score: form.min_score, tailor_min_score: form.tailor_min_score, relocate_min_score: form.relocate_min_score,
    }, now);

    // A list of words or patterns as chips: what's there, what you've added, and what you've taken off, which can be
    // put back. Returns the box and a function that draws it again.
    const chips = (current, before, opts) => {
      const box = h("div", { class: "profile-chips" });
      const draw = () => {
        const shown = [...before, ...current.filter((v) => !before.includes(v))];
        fill(box, shown.length ? shown.map((value) => {
          const isNew = !before.includes(value);
          const going = !current.includes(value);
          const words = opts.plain || opts.pattern ? value : profilePatternWords(value);
          const label = going ? `Keep ${words}` : isNew ? `Don't add ${words}` : `Take off ${words}`;
          return h("span", { class: `profile-chip${opts.pattern ? " pattern" : ""}${isNew ? " new" : ""}${going ? " going" : ""}` },
            h("span", {}, words),
            h("button", { type: "button", "aria-label": label, title: label, disabled: off, onclick: () => {
              if (going) current.push(value);
              else current.splice(current.indexOf(value), 1);
              draw();
              if (opts.onChange) opts.onChange();
              changed(true);
            } }, "✕"));
        }) : h("span", { class: "muted" }, opts.empty));
      };
      draw();
      return [box, draw];
    };
    // Text left in a list's box, where a pattern may go too, is added only when it's words.
    // A chip list with its adder underneath.
    const editable = (current, before, opts) => {
      const [box, draw] = chips(current, before, opts);
      if (opts.redraw) opts.redraw.push(draw);
      return h("div", { class: "stack" }, box, profileAdder(ctx, opts.placeholder, opts.button || "Add", (text) => {
        const value = opts.plain ? text : profileWordsPattern(text);
        if (!current.includes(value)) current.push(value);
        draw();
        if (opts.redraw) opts.redraw.forEach((again) => again());
        changed(true);
      }, { whole: opts.plain ? undefined : profilePlainWords, attrs: opts.attrs }));
    };
    // A label's words and its list. Not a <label>, which passes a click on its text to the first chip's button.
    const listField = (label, ...content) => h("div", { class: "profile-field" }, h("span", {}, label), content);

    // ---- Role types ----
    const list = h("div", { class: "stack" });
    let focusNew = null;
    const trackCard = (track, at, live) => {
      const was = original(track.index);
      if (track.removed) {
        return h("div", { class: "callout" }, h("span", {}, `${track.name || "This role type"} will be taken off when you save. `),
          h("button", { class: "btn small", type: "button", disabled: off, onclick: () => { track.removed = false; drawTracks(); changed(true); } }, "Keep it"));
      }
      const name = h("input", { type: "text", value: track.name, "aria-label": "Role type", placeholder: "A name, such as Data platform",
        class: "profile-employer-name", disabled: off });
      name.addEventListener("input", () => { track.name = name.value; drawLeads(); changed(); });
      if (focusNew === track) setTimeout(() => name.focus());
      const move = (by, label, text) => h("button", { class: "btn small", type: "button", "aria-label": `${label} ${track.name}`, title: label,
        disabled: off || (by < 0 ? live === 0 : live === form.tracks.filter((t) => !t.removed).length - 1), onclick: () => {
          const shown = form.tracks.filter((t) => !t.removed);
          const other = shown[live + by];
          const a = form.tracks.indexOf(track);
          const b = form.tracks.indexOf(other);
          [form.tracks[a], form.tracks[b]] = [form.tracks[b], form.tracks[a]];
          drawTracks();
          changed(true);
        } }, text);
      const remove = h("button", { class: "btn small danger", type: "button", "aria-label": `Take off ${track.name || "this role type"}`,
        title: "Take it off", disabled: off, onclick: () => {
          if (track.index === null) form.tracks.splice(form.tracks.indexOf(track), 1);
          else track.removed = true;
          drawTracks();
          changed(true);
        } }, "✕");
      const level = h("input", { type: "checkbox", checked: track.needs_level, disabled: off });
      level.addEventListener("change", () => { track.needs_level = level.checked; changed(true); });
      const near = h("input", { type: "checkbox", checked: track.local_only, disabled: off });
      near.addEventListener("change", () => { track.local_only = near.checked; changed(true); });
      const hasPatterns = track.patterns.length || was.patterns.length;
      // Picked from the industries under Settings › Cities and industries, the only names the scorer can match.
      const industries = () => {
        const names = data.industry_names;
        if (!names.length && !track.industries.length && !was.industries.length) return null;
        const pick = h("select", { "aria-label": `Add an industry to ${track.name || "this role type"}`, disabled: off });
        const warn = h("div", {});
        // The menu offers the industries not picked yet. A name no industry has, written by hand, can only be taken off.
        const refresh = () => {
          const left = names.filter((n) => !track.industries.includes(n));
          fill(pick, h("option", { value: "" }, !names.length ? "No industries yet" : left.length ? "Add an industry…" : "Every industry is added"),
            left.map((n) => h("option", { value: n }, n)));
          pick.disabled = off || !left.length;
          const unknown = track.industries.filter((n) => !names.includes(n));
          fill(warn, unknown.length ? h("small", { class: "error" }, `${unknown.join(", ")} ${unknown.length === 1 ? "isn't an industry" : "aren't industries"} under Settings › Cities and industries, so this role type takes no posting for ${unknown.length === 1 ? "it" : "them"}.`) : null);
        };
        const [box, draw] = chips(track.industries, track.index === null ? [] : was.industries,
          { empty: "Any industry.", onChange: refresh });
        pick.addEventListener("change", () => {
          if (pick.value && !track.industries.includes(pick.value)) track.industries.push(pick.value);
          draw();
          refresh();
          changed(true);
        });
        refresh();
        return listField("Only in these industries", box, pick, warn,
          h("small", { class: "muted" }, names.length
            ? "With any picked, this role type takes only postings in them, judged as Cities and industries judges them. With none, it takes any."
            : "Add industries under Settings › Cities and industries to pick from them here."));
      };
      // What it still needs once a draft of it was refused, each under the box that answers it (#709).
      const need = { name: h("small", { class: "error", id: `role-${at}-name` }), titles: h("small", { class: "error", id: `role-${at}-titles` }) };
      name.setAttribute("aria-describedby", need.name.id);
      const titles = editable(track.titles, track.index === null ? [] : was.titles, { placeholder: "A job title, such as data engineer",
        empty: "No plain titles yet.", plain: true, attrs: { "aria-describedby": need.titles.id } });
      needs.set(track, { ...need, boxes: { name, titles: titles.querySelector("input") } });
      const card = h("div", { class: "profile-employer" },
        h("div", { class: "row" }, h("small", { class: "muted" }, `${live + 1}.`), name, h("span", { class: "spacer" }),
          move(-1, "Move up", "↑"), move(1, "Move down", "↓"), remove),
        need.name,
        listField("Job titles", titles, need.titles,
          h("small", { class: "muted" }, "Each matches as whole words in any case, anywhere in a posting's title.")),
        hasPatterns ? listField("Patterns", chips(track.patterns, track.index === null ? [] : was.patterns,
          { pattern: true, empty: "No patterns." })[0], h("small", { class: "muted" }, "Written by hand in search.toml. They still match as before.")) : null,
        h("details", { class: "profile-advanced" }, h("summary", {}, "Add a pattern"),
          h("p", { class: "muted" }, "A regular expression, matched against the title in any case. Plain titles above are easier to get right."),
          profileAdder(ctx, "A pattern, such as \\bstaff\\b.*\\bengineer\\b", "Add pattern", (value) => {
            if (!track.patterns.includes(value)) track.patterns.push(value);
            drawTracks();
            changed(true);
          }, { whole: () => false })),
        h("label", { class: "profile-choice" }, level, "Needs a senior title"),
        h("label", { class: "profile-choice", title: "Takes only postings in the area Where you'll work sets, not remote ones or ones you'd move for" },
          near, "Only in my area"),
        industries());
      card.addEventListener("focusout", (e) => {
        // A title left in its box is on its way in, and sends the draft itself.
        const adding = profileAddBoxes.some((each) => card.contains(each.box) && each.waiting());
        if (held === track && !card.contains(e.relatedTarget) && !adding) {
          held = null;
          draft(true);
        }
      });
      cards.set(track, card);
      return lookOn ? lookRole(card, track) : card;
    };
    const drawTracks = () => {
      let live = 0;
      fill(list, form.tracks.map((track, at) => trackCard(track, at, track.removed ? -1 : live++)));
      focusNew = null;
      drawLeads();
    };
    // What drafts for each role type lead with, a box for each that has a name.
    const leads = h("div", { class: "stack" });
    const drawLeads = () => {
      const named = form.tracks.filter((t) => !t.removed && t.name.trim());
      fill(leads, named.length ? named.map((track) => {
        const emphasis = h("input", { type: "text", value: track.emphasis, disabled: off, "aria-label": `What drafts lead with for ${track.name.trim()}`,
          placeholder: "Such as: the evaluation harness and the pilot results lead" });
        emphasis.addEventListener("input", () => { track.emphasis = emphasis.value; changed(); });
        return profileField(track.name, emphasis);
      }) : h("span", { class: "muted" }, "No role types yet."));
    };
    const addTrack = h("button", { class: "btn", type: "button", disabled: off, onclick: () => {
      // One that's still blank is the one you'd be adding.
      focusNew = form.tracks.find(blank) || newTrack();
      if (!form.tracks.includes(focusNew)) form.tracks.push(focusNew);
      drawTracks();
    } }, "+ Add a role type");
    // Prose, not a list, so it's yours to word: it isn't kept in step with the role types' names.
    const sofar = h("textarea", { rows: "2", "aria-label": "Roles so far", disabled: off,
      placeholder: "Such as: staff data engineering and analytics platform roles" });
    sofar.value = form.roles_so_far;
    sofar.addEventListener("input", () => { form.roles_so_far = sofar.value.replace(/\s*[\r\n]+\s*/g, " "); changed(); });
    const more = data.roles_so_far.more;

    // ---- Skill points and flags ----
    const grid = (columns) => `display: grid; grid-template-columns: ${columns}; gap: 6px; align-items: center;`;
    const rowsBox = h("div", { class: "stack" });
    const flagsBox = h("div", { class: "stack" });
    const cell = (row, at, label, attrs) => {
      const el = h("input", { type: attrs.type || "text", value: row[at], "aria-label": label, disabled: off, ...attrs });
      el.addEventListener("input", () => { row[at] = el.value; changed(); });
      return el;
    };
    const points = { type: "number", min: "0", max: "100", step: "1", style: "width: 100%;" };
    const drop = (rows, row, draw, label) => h("button", { class: "btn small danger", type: "button", "aria-label": label, title: label, disabled: off,
      onclick: () => { rows.splice(rows.indexOf(row), 1); draw(); changed(true); } }, "✕");
    const drawRows = () => fill(rowsBox, form.keywords.map((row) => h("div", { style: grid("minmax(0, 1fr) 72px auto") },
      cell(row, 0, "Pattern", {}), cell(row, 1, "Points", points), drop(form.keywords, row, () => { drawRows(); drawSkills(); }, `Remove ${row[0] || "this row"}`))));
    const drawFlags = () => fill(flagsBox, form.flags.map((row) => h("div", { style: grid("minmax(0, 1fr) minmax(0, 1.5fr) 64px auto") },
      cell(row, 0, "Label", {}), cell(row, 1, "Pattern", {}), cell(row, 2, "Points off", { ...points, min: "-100" }),
      drop(form.flags, row, drawFlags, `Remove ${row[0] || "this flag"}`))));

    // ---- Skills, in plain words ----
    // Each is worth data.skill_points to a posting that names it, as a row of Skill points under Advanced. Those
    // written in plain words show here by name, to take off; the rest are patterns, and only Advanced shows them.
    const skillsBox = h("div", { class: "profile-chips" });
    const drawSkills = () => {
      const named = data.skills.filter((s) => form.keywords.some((row) => row[0] === s.pattern));
      const chip = (text, cls, label, onRemove) => h("span", { class: cls }, h("span", {}, text),
        h("button", { type: "button", "aria-label": label, title: label, disabled: off, onclick: onRemove }, "✕"));
      const shown = [
        ...named.map((s) => chip(s.name, "profile-chip", `Take off ${s.name}`, () => {
          form.keywords.splice(form.keywords.findIndex((row) => row[0] === s.pattern), 1);
          drawSkills();
          drawRows();
          changed(true);
        })),
        ...form.skills.map((name) => chip(name, "profile-chip new", `Don't add ${name}`, () => {
          form.skills.splice(form.skills.indexOf(name), 1);
          drawSkills();
          changed(true);
        })),
      ];
      fill(skillsBox, shown.length ? shown : h("span", { class: "muted" }, "None yet."));
    };
    const skillAdder = profileAdder(ctx, "A skill, such as Python or data pipelines", "Add skill", (value) => {
      const kept = data.skills.filter((s) => form.keywords.some((row) => row[0] === s.pattern));
      const taken = data.skills.find((s) => s.name.toLowerCase() === value.toLowerCase() && !kept.includes(s));
      if (taken) {
        // One taken off and added again before saving is put back as it was.
        form.keywords.push([...(data.keywords.find((row) => row[0] === taken.pattern) || [taken.pattern, data.skill_points])]);
        drawRows();
      } else if (![...kept.map((s) => s.name), ...form.skills].some((n) => n.toLowerCase() === value.toLowerCase())) {
        form.skills.push(value);
      }
      drawSkills();
      changed(true);
    });

    // ---- What the prospects would do ----
    function showProspects() {
      const p = last && last.prospects;
      if (!p) return;
      if (p.error) {
        fill(prospects, h("div", { class: "callout bad" }, h("b", {}, p.error)));
        return;
      }
      if (!p.total) {
        fill(prospects, h("p", { class: "muted" }, "No prospects to score yet. Once Pyrite has read the boards, a change here shows what it would do to them."));
        return;
      }
      if (!p.changed) {
        fill(prospects, h("p", { class: "muted" }, `${profileCount(p.total, "prospect")} from the boards. Change something to see how each would score.`));
        return;
      }
      const job = (j) => `${j.company}: ${j.title}`;
      const after = h("p", { class: "muted" }, "After saving, press Rescore now, or the next board check does it.");
      const dropped = p.dropped.length + p.more_dropped;
      fill(prospects,
        h("p", {}, h("b", {}, `Of ${profileCount(p.total, "prospect")}, ${p.kept} would be kept and ${dropped} would no longer pass.`),
          p.held ? ` A rescore leaves the ${p.held} you've acted on as ${p.held === 1 ? "it is" : "they are"}.` : null),
        p.dropped.length ? h("div", { class: "stack" }, h("b", {}, "Would be left out"),
          h("ul", { class: "profile-rules" }, p.dropped.map((j) => h("li", {}, `${job(j)}, because ${j.why}`,
            j.held ? h("span", { class: "muted" }, " (kept, since you've acted on it)")
              : j.already ? h("span", { class: "muted" }, " (the next rescore leaves it out with or without this change)") : null))),
          p.more_dropped ? h("small", { class: "muted" }, `… and ${p.more_dropped} more`) : null) : null,
        p.moved.length ? h("div", { class: "stack" }, h("b", {}, "Would score differently"),
          h("ul", { class: "profile-rules" }, p.moved.map((j) => j.was_dropped
            ? h("li", {}, `${job(j)}: ${j.after} as ${j.track_after}`, h("span", { class: "muted" }, ", where your settings now would leave it out"))
            : h("li", {}, `${job(j)}: ${j.before} → ${j.after}`,
              j.track_after !== j.track_before ? h("span", { class: "muted" }, `, ${j.track_before || "no role type"} → ${j.track_after || "no role type"}`) : null))),
          p.more_moved ? h("small", { class: "muted" }, `… and ${p.more_moved} more`) : null)
          : h("p", { class: "muted" }, "No score that's kept would change."), after);
    }

    // ---- Never these titles: groups to tick, and taking off a pattern that drops a title you want ----
    const excludeDraws = [];
    const groupsBox = h("div", { class: "stack" });
    // The words ticking each group added, so clearing it takes off only those and leaves the ones you had before.
    const tickedIn = {};
    const drawGroups = () => fill(groupsBox, data.title_groups.map((group) => {
      const box = h("input", { type: "checkbox", disabled: off,
        checked: group.patterns.every((p) => form.exclude_titles.includes(p)) });
      box.addEventListener("change", () => {
        if (box.checked) {
          tickedIn[group.id] = group.patterns.filter((p) => !form.exclude_titles.includes(p));
          form.exclude_titles.push(...tickedIn[group.id]);
        } else {
          (tickedIn[group.id] || group.patterns).forEach((p) => { const at = form.exclude_titles.indexOf(p); if (at >= 0) form.exclude_titles.splice(at, 1); });
          delete tickedIn[group.id];
        }
        excludeDraws.forEach((again) => again());
        changed(true);
      });
      return h("label", { class: "check", title: group.patterns.join(", ") }, box, h("span", {}, group.label));
    }));
    excludeDraws.push(drawGroups);
    const takeOff = (pattern) => {
      const at = form.exclude_titles.indexOf(pattern);
      if (at >= 0) form.exclude_titles.splice(at, 1);
      excludeDraws.forEach((again) => again());
      changed(true);
    };
    const takeOffButton = (pattern) => h("button", { class: "btn small", type: "button", disabled: off, onclick: () => takeOff(pattern) },
      `Take ${profilePatternWords(pattern)} off Never these titles`);
    const blockedBox = h("div", { class: "stack", "aria-live": "polite" });
    function showBlocked() {
      const blocked = (last && last.blocked) || [];
      profileFillLive(blockedBox, blocked.map((b) => h("div", { class: "callout stack" },
        h("p", {}, `“${b.title}” has ${profilePatternWords(b.pattern)} in it, which is under Never these titles, so ${b.track} will never take it.`),
        h("div", {}, takeOffButton(b.pattern)))));
    }

    // ---- Score limits: min_score and tailor_min_score under [run] ----
    const limit = (key, label, attrs = {}) => {
      const input = h("input", { type: "number", min: "0", max: "100", step: "1", value: form[key] === null ? "" : String(form[key]), ...attrs, disabled: off, "aria-label": label });
      input.addEventListener("input", () => {
        // Sent as typed, so a value that isn't a whole number from 0 to 100 is refused by the draft, saying so.
        const value = input.value.trim() === "" ? null : Number(input.value);
        form[key] = value === null || Number.isFinite(value) ? value : input.value;
        changed();
      });
      return input;
    };

    // ---- Try a title ----
    const title = h("input", { type: "text", value: form.test, "aria-label": "A job title to try", placeholder: "A job title, such as Staff Data Engineer" });
    title.addEventListener("input", () => { form.test = title.value; changed(); });
    function showTest() {
      const t = last && last.test;
      if (!form.test.trim() || !t) {
        profileFillTried(tested, form.test, h("p", { class: "muted" }, "Type a job title to see which role type would take it, with the changes above."));
        return;
      }
      const level = { top: "a top-level title", mid: "a senior title", "": "neither top-level nor senior" }[t.level];
      profileFillTried(tested, form.test,
        t.excluded ? h("div", { class: "stack" }, h("p", { class: "error" }, `Never kept: it has ${profilePatternWords(t.excluded)}, which is under Never these titles.`),
          h("div", {}, takeOffButton(t.excluded)))
          : t.track ? h("p", { class: "profile-ok" }, `Kept as ${t.track}.`)
          : t.near ? h("p", { class: "profile-ok" }, `Kept as ${t.near} in your area${t.city ? " and your preferred cities" : ""}, and dropped elsewhere.`)
            : h("p", { class: "error" }, "No role type takes it, so a posting with this title is dropped."),
        h("ul", { class: "muted profile-rules" },
          h("li", {}, `It reads as ${level}.`),
          t.tracks.map((m) => h("li", {}, `${m.name} matches it by ${m.plain ? `“${m.plain}”` : `the pattern ${m.pattern}`}`,
            m.why ? `, but ${m.why}.` : "."))));
    }

    const main = h("div", { class: "stack profile-form" },
      h("section", { class: "panel stack", "aria-label": "Role types" },
        h("h3", { class: "profile-sub" }, "Role types"),
        h("small", { class: "muted" }, "A posting's title goes to the first role type that matches it, from the top. A title none of them match is dropped."),
        list, h("div", {}, addTrack)),
      h("section", { class: "panel stack", "aria-label": "Skills you'd like to use" },
        h("h3", { class: "profile-sub" }, "Skills you'd like to use"),
        h("small", { class: "muted" }, `A posting that names one scores ${data.skill_points} more, up to 40 for skills in all, so the jobs that use what you know come first and their drafts are written before the rest. Write each as a posting would, such as Python, Kubernetes or data pipelines.`),
        skillsBox, skillAdder),
      h("section", { class: "panel stack", "aria-label": "Never these titles" },
        h("h3", { class: "profile-sub" }, "Never these titles"),
        h("small", { class: "muted" }, "Tick what to leave out. A title with one of its words is dropped, whatever else it says. The words are under Advanced below."),
        groupsBox),
      h("section", { class: "panel stack", "aria-label": "Try a title" },
        h("h3", { class: "profile-sub" }, "Try a title"), title, tested),
      h("section", { class: "panel stack", "aria-label": "Your prospects" },
        h("h3", { class: "profile-sub" }, "Your prospects with these changes"), prospects, leftOut, profileRescore()),
      // All of it works as it comes, so none of it is between a first job title and Save (#690).
      h("details", { class: "profile-advanced" }, h("summary", {}, "Advanced"),
        h("div", { class: "profile-parts" }, h("div", { class: "profile-pair" },
          h("section", { class: "stack", "aria-label": "Senior titles" },
            h("b", {}, "Senior titles"),
            h("small", { class: "muted" }, "A role type that needs a senior title takes only titles with one of these words, except in your area and your preferred cities (Titles near home in Where you'll work). Top-level words add 10 points, senior ones 5."),
            listField("Top-level words", editable(form.level_top, data.level_top, { placeholder: "Such as principal", empty: "None." })),
            listField("Senior words", editable(form.level_mid, data.level_mid, { placeholder: "Such as senior", empty: "None." }))),
          h("section", { class: "stack", "aria-label": "Words to drop" },
            h("b", {}, "Words to drop"),
            h("small", { class: "muted" }, "What Never these titles goes by: the words ticked there, and any you add. Each is whole words in any case, so intern doesn't catch Internal. Add \\w* to catch endings."),
            editable(form.exclude_titles, data.exclude_titles, { placeholder: "Such as sales", empty: "None.", redraw: excludeDraws, onChange: () => drawGroups() }))),
        h("section", { class: "stack", "aria-label": "Score limits" },
          h("b", {}, "Score limits"),
          h("small", { class: "muted" }, "A posting is scored from 0 to 100. Under the first limit a board check doesn't keep it, and under the second its draft is written after the rest. The third is for a job kept only because it's in a preferred city outside your area. Saved as min_score, tailor_min_score and relocate_min_score under [run] in search.toml."),
          h("div", { class: "profile-pair" },
            profileField("The least a board check keeps", limit("min_score", "The least a board check keeps")),
            profileField("Drafts go last under", limit("tailor_min_score", "Drafts go last under")),
            profileField("The least for a job you'd move for", limit("relocate_min_score", "The least for a job you'd move for",
              { placeholder: `${data.moving_margin} over the first` })))),
        h("section", { class: "stack", "aria-label": "Notes for the daily run" },
          h("b", {}, "What drafts lead with"),
          h("small", { class: "muted" }, "Saved under Emphasis by track in run-notes.md, which the daily run reads."),
          leads,
          profileField("Roles so far", sofar, `Saved as Roles so far in run-notes.md: the kinds of role you've gone for, in your words, which the daily run reads.${more ? ` The ${more === 1 ? "line" : `${more} lines`} under it there stay as they are.` : ""}`)),
        h("section", { class: "stack", "aria-label": "Points and flags" }, h("p", { class: "muted" }, `A posting scores 25 for its role type, up to 10 for seniority, 15 for local or 10 for remote, and the points for each skill pattern it mentions, up to 40 in all. Flags take points off and mark the card; 0 only marks it, and points below 0 add. Below the least a board check keeps, under Score limits, it isn't kept.`),
        h("b", {}, "Skill points"), rowsBox,
        h("div", {}, h("button", { class: "btn small", type: "button", disabled: off, onclick: () => { form.keywords.push(["", ""]); drawRows(); } }, "+ Add a skill")),
        h("b", {}, "Flags"), flagsBox,
        h("div", {}, h("button", { class: "btn small", type: "button", disabled: off, onclick: () => { form.flags.push(["", "", ""]); drawFlags(); } }, "+ Add a flag"))))),
      blockedBox, review);
    drawTracks();
    drawRows();
    drawSkills();
    drawFlags();
    drawGroups();
    showTest();
    changed(true);
    return {
      main,
      focus: !data.tracks.length && form.tracks.length === 1 && blank(form.tracks[0]) ? list.querySelector("input") : null,
      aside: h("div", { class: "panel stack" }, h("h2", {}, "How a title is read"),
        h("p", {}, "A plain title such as “data engineer” matches as whole words in any case, so it takes “Senior Data Engineer, Platform” but not “Data Engineering Manager”."),
        h("p", {}, "Order matters: a title goes to the first role type that takes it, and that decides what its drafts lead with."),
        h("p", { class: "muted" }, "The next board check also reads again the postings left out before that your new settings let in.")),
    };
  },
});
