"use strict";
// Companies to watch: the job boards Pyrite reads every morning, under [watch.*] in search.toml, the companies with no
// board it can read, which you check by hand, and what it searches Workday sites for and how many pages of each search
// it reads. A pasted careers page address is read on the server as the board it names. Test reads one board once, as
// `pyrite sources` does, and saves nothing.

profileStep("companies", {
  render(ctx) {
    const data = ctx.data.companies;
    const kinds = data.kinds;
    const memo = ctx.memo;
    if (!memo.form) {
      memo.form = {
        boards: data.boards.map((b) => ({ was: b.was, kind: b.kind, key: b.key, name: b.name, wd: b.wd, site: b.site, eu: b.eu, going: false })),
        manual: data.manual.map((m) => ({ at: m.at, name: m.name, url: m.url, why: m.why })),
        queries: [...data.queries],
        max_pages: data.max_pages,
        paste: "",
      };
      memo.tests = {};
      memo.pasteName = "";
    }
    const form = memo.form;
    // One you came to watch: its name, and the addresses of its postings still to try as its board. Nothing is added until
    // you add it, or kept until you save.
    if (profileToWatch) {
      const [first = "", ...urls] = profileToWatch.urls;
      memo.wanted = { name: profileToWatch.name, urls, trying: first };
      memo.pasteName = profileToWatch.name;
      form.paste = first;
      profileToWatch = null;
    }
    const off = !ctx.editable;
    const known = Object.fromEntries(data.boards.map((b) => [b.was, b]));
    const review = h("div", { class: "profile-review" }, profileReview(null));
    const pasted = h("div", { class: "stack", "aria-live": "polite" });
    let lastPasted = null;
    const send = profileDrafter(ctx, (result, err) => {
      profileShowReview(review, result, err);
      if (result) {
        const now = result.preview.pasted || null;
        const wanted = memo.wanted;
        if (wanted && now && !now.ok && wanted.trying && form.paste === wanted.trying) {  // Not on a board Pyrite reads.
          form.paste = wanted.trying = wanted.urls.shift() || "";
          pasteField.value = form.paste;
          lastPasted = null;
          if (form.paste) return void changed(true);
          return void showPasted();
        }
        if (now && now.ok && (!lastPasted || lastPasted.key !== now.key || lastPasted.kind !== now.kind || lastPasted.site !== now.site)) memo.pasteName = wanted ? wanted.name : now.name;
        lastPasted = now;
        showPasted();
      }
    });
    const edits = () => ({
      boards: form.boards.filter((b) => !b.going).map(({ was, kind, key, name, wd, site, eu }) => ({ was, kind, key, name, wd, site, eu })),
      manual: form.manual, queries: form.queries, max_pages: form.max_pages, paste: form.paste,
    });
    const changed = (now) => send(edits(), now);

    const input = (value, label, onInput, attrs = {}) => {
      const el = h("input", { type: "text", value, "aria-label": label, title: label, disabled: off, ...attrs });
      el.addEventListener("input", () => { onInput(el.value.trim()); changed(); });
      return el;
    };
    const boardId = (b) => [b.kind, b.key, b.wd, b.site, b.eu ? "eu" : ""].join(":");
    const where = (b) => (b.kind === "workday" ? `${b.key}.${b.wd}.myworkdayjobs.com/${b.site}`
      : `${kinds[b.kind]}${b.eu ? " EU" : ""} board ${b.key}`);

    // ---- Test: one board, once, as `pyrite sources` reads it ----
    const testLine = (b) => {
      const test = memo.tests[boardId(b)];
      if (!test) return null;
      if (test.busy) return h("small", { class: "muted" }, "Testing…");
      if (test.error) return h("small", { class: "error" }, test.error);
      return test.ok
        ? h("small", {}, pill("good", "Answers"), ` ${profileCount(test.count, "posting")} listed right now.${test.hint ? ` ${test.hint}` : ""}`)
        : h("small", {}, pill("bad", "Didn't answer"), ` ${test.hint || test.reason}`);
    };
    const testButton = (b, redraw) => h("button", { class: "btn small", type: "button", onclick: async () => {
      const id = boardId(b);
      memo.tests[id] = { busy: true };
      redraw();
      try {
        const found = await api("/api/profile/test-board", { kind: b.kind, key: b.key, wd: b.wd || "", site: b.site || "", name: b.name || "", eu: Boolean(b.eu) });
        memo.tests[id] = { ok: found.ok, count: found.count, reason: found.error, hint: found.hint };
      } catch (err) {
        memo.tests[id] = { error: err.message };
      }
      redraw();
    } }, "Test");

    // ---- Add a company from its careers page ----
    // Reading an address and testing a board save nothing, so the demo does both too.
    const pasteField = h("input", { type: "text", value: form.paste, "aria-label": "A careers page address",
      placeholder: "boards.greenhouse.io/acme, or a job's page on any of these boards" });
    pasteField.addEventListener("input", () => { form.paste = pasteField.value; changed(); });
    function showPasted() {
      const found = form.paste.trim() ? lastPasted : null;
      if (!found) {
        const wanted = memo.wanted && !form.paste.trim() ? memo.wanted : null;
        const name = wanted && h("input", { type: "text", value: wanted.name, "aria-label": "The company's name" });
        if (name) name.addEventListener("input", () => { wanted.name = name.value; });
        fill(pasted, h("small", { class: "muted" }, `Paste the address of ${wanted ? `${wanted.name}'s` : "a company's"} job board, or of one job on it. Pyrite works out which board it is.`),
          name && profileField("Company name", name));
        return;
      }
      if (!found.ok) {
        fill(pasted, h("div", { class: "callout info" }, h("p", {}, found.error),
          /\.[a-z]{2,}/i.test(found.url) ? h("div", { class: "row" }, h("button", { class: "btn small", type: "button", disabled: off, onclick: () => {
            form.manual.push({ at: null, name: memo.wanted ? memo.wanted.name : "", url: found.url, why: "" });
            form.paste = "";
            pasteField.value = "";
            memo.wanted = null;
            focusManual = form.manual[form.manual.length - 1];
            drawManual();
            changed(true);
          } }, "Add it under Check by hand")) : null));
        return;
      }
      const board = { kind: found.kind, key: found.key, wd: found.wd || "", site: found.site || "", eu: Boolean(found.eu), name: memo.pasteName };
      // A company can have several Workday sites, each a board of its own.
      const already = form.boards.find((b) => !b.going && b.kind === board.kind && b.key === board.key
        && (b.kind !== "workday" || b.site.toLowerCase() === board.site.toLowerCase()));
      const name = h("input", { type: "text", value: memo.pasteName, "aria-label": "The company's name" });
      name.addEventListener("input", () => { memo.pasteName = name.value; board.name = name.value.trim(); });
      const result = h("div");
      const redraw = () => fill(result, testLine(board));
      const add = h("button", { class: "btn primary", type: "button", disabled: off || Boolean(already), onclick: () => {
        board.name = memo.pasteName.trim();
        if (!board.name) { name.focus(); return; }
        form.boards.unshift({ was: null, ...board, going: false });
        form.paste = "";
        pasteField.value = "";
        lastPasted = null;
        memo.wanted = null;
        draw();
        showPasted();
        changed(true);
        pasteField.focus();
      } }, "Add to the watchlist");
      name.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); add.click(); } });
      fill(pasted, h("div", { class: "profile-board-found" },
        h("div", { class: "row" }, pill("info", kinds[board.kind]), h("b", {}, where(board))),
        profileField("Company name", name),
        already ? h("small", { class: "muted" }, `Watched already, as ${already.name || already.key}.`) : null,
        h("div", { class: "row" }, add, testButton(board, redraw)),
        result));
      redraw();
    }

    // ---- The boards watched now ----
    const list = h("div", { class: "stack" });
    const heading = h("h3", { class: "profile-sub" });
    function draw() {
      const shown = form.boards.filter((b) => !b.going).length;
      heading.textContent = `Watched boards (${shown})`;
      drawPagesCost();
      if (!form.boards.length) {
        fill(list, h("p", { class: "muted" }, "No boards yet. Paste a company's careers page above to add one."));
        return;
      }
      fill(list, form.boards.map((b, at) => {
        const row = h("div", { class: `profile-board ${b.kind}${b.going ? " going" : ""}${b.was ? "" : " new"}` });
        const result = h("div");
        const redraw = () => fill(result, testLine(b));
        const was = b.was ? known[b.was] : null;
        const same = was && was.kind === b.kind && was.key === b.key && was.wd === b.wd && was.site === b.site && was.eu === Boolean(b.eu);
        // A board whose feed said there's no board there also says what that means, as the Sources tab does.
        const status = same && was.status
          ? (was.status.error ? [h("small", { class: "error" }, `Failing at the last run: ${was.status.said || was.status.error}`),
            was.status.gone ? h("small", {}, `${was.status.gone} Change the board, or stop watching it with ✕.`) : null]
            : h("small", { class: "muted" }, `${profileCount(was.status.count || 0, "posting")} at the last run.`,
              was.status.state === "quiet" ? ` ${was.status.state_said}.` : "", was.status.about ? ` ${was.status.about}` : ""))
          : null;
        const keyInputs = b.kind === "workday"
          ? [input(b.key, "Workday tenant", (v) => { b.key = v; }, { placeholder: "tenant", disabled: off || b.going }),
            input(b.wd, "Workday server, such as wd1", (v) => { b.wd = v; }, { placeholder: "wd1", class: "short", disabled: off || b.going }),
            input(b.site, "Workday site", (v) => { b.site = v; }, { placeholder: "site", disabled: off || b.going })]
          : [input(b.key, `${kinds[b.kind]} board`, (v) => { b.key = v; }, { placeholder: b.kind === "oracle" ? "acme.fa.us2/CX_1" : "board", disabled: off || b.going })];
        if (b.kind === "lever") {
          // A board on Lever's EU site, jobs.eu.lever.co, is read from Lever's EU feed.
          const eu = h("input", { type: "checkbox", checked: Boolean(b.eu), disabled: off || b.going });
          eu.addEventListener("change", () => { b.eu = eu.checked; changed(true); redraw(); });
          keyInputs.push(h("label", { class: "profile-choice", title: "On Lever's EU site, jobs.eu.lever.co" }, eu, "EU site"));
        }
        const which = `${b.name || b.key}${b.kind === "workday" && b.site ? `, ${b.site}` : ""}`;  // One company can have several sites.
        const label = b.going ? `Keep ${which}` : `Stop watching ${which}`;
        fill(row,
          h("span", { class: "profile-board-kind" }, kinds[b.kind]),
          input(b.name, "Company name", (v) => { b.name = v; }, { placeholder: "Company name", disabled: off || b.going }),
          h("div", { class: "profile-board-key" }, keyInputs),
          h("div", { class: "row-actions" }, testButton(b, redraw),
            h("button", { class: "btn small danger", type: "button", "aria-label": label, title: label, disabled: off, onclick: () => {
              if (b.was) b.going = !b.going;
              else form.boards.splice(at, 1);
              draw();
              changed(true);
            } }, b.going ? "↺" : "✕")),
          h("div", { class: "profile-board-note" },
            b.going ? h("small", { class: "muted" }, "Stops being read when you save.") : null,
            was && was.problem && !b.going ? h("small", { class: "error" }, was.problem) : null,
            b.going ? null : status, result));
        redraw();
        return row;
      }));
    }

    // ---- Companies checked by hand ----
    const manualList = h("div", { class: "stack" });
    let focusManual = null;
    function drawManual() {
      fill(manualList, form.manual.length ? form.manual.map((m, at) => {
        const name = input(m.name, "Company or site", (v) => { m.name = v; }, { placeholder: "Company or site" });
        if (focusManual === m) setTimeout(() => name.focus());
        return h("div", { class: "profile-manual" }, name,
          input(m.url, "Its careers page", (v) => { m.url = v; }, { placeholder: "https://…" }),
          input(m.why, "Why it's checked by hand", (v) => { m.why = v; }, { placeholder: "Why by hand" }),
          h("button", { class: "btn small danger", type: "button", "aria-label": `Remove ${m.name || "this one"}`, title: `Remove ${m.name || "this one"}`,
            disabled: off, onclick: () => { form.manual.splice(at, 1); drawManual(); changed(true); } }, "✕"));
      }) : h("p", { class: "muted" }, "None."));
      focusManual = null;
    }

    // ---- What Workday sites are searched for ----
    const chips = h("div", { class: "profile-chips" });
    function drawQueries() {
      fill(chips, form.queries.length ? form.queries.map((query) => h("span", { class: "profile-chip" }, h("span", {}, query),
        h("button", { type: "button", "aria-label": `Stop searching for ${query}`, title: `Stop searching for ${query}`, disabled: off, onclick: () => {
          form.queries = form.queries.filter((q) => q !== query);
          drawQueries();
          changed(true);
        } }, "✕"))) : h("span", { class: "muted" }, "No searches, so Workday sites give only the jobs near you."));
      drawPagesCost();
    }
    const queryAdder = profileAdder(ctx, "A search, such as firmware engineer", "Add", (query) => {
      if (!form.queries.includes(query)) form.queries.push(query);
      drawQueries();
      changed(true);
    }, { attrs: { "aria-label": "A Workday search" } });

    // ---- How many pages each Workday search reads ----
    const [fewest, most] = data.pages_range;
    const pagesField = h("input", { type: "number", min: String(fewest), max: String(most), step: "1", class: "short",
      value: String(form.max_pages), "aria-label": "Pages per Workday search", disabled: off });
    const pagesCost = h("small", { class: "muted", "aria-live": "polite" });
    function drawPagesCost() {
      const sites = form.boards.filter((b) => !b.going && b.kind === "workday").length;
      const pages = Number.isInteger(form.max_pages) ? form.max_pages : 0;
      fill(pagesCost, `Each page is 20 postings, and a request to every watched Workday site for every search: with ${profileCount(sites, "site")} `
        + `and ${profileCount(form.queries.length, "search", "searches")}, up to ${sites * form.queries.length * pages} requests each run. `
        + `A search stops early once a page comes back short. From ${fewest} to ${most}.`);
    }
    pagesField.addEventListener("input", () => {
      const value = Number(pagesField.value);
      form.max_pages = pagesField.value.trim() && Number.isInteger(value) ? value : pagesField.value;
      drawPagesCost();
      changed();
    });

    draw();
    drawManual();
    drawQueries();
    showPasted();
    changed(true);
    profilePartway(() => !off && Boolean(form.paste.trim()) && !(memo.wanted && form.paste === memo.wanted.trying), "The company you pasted", () => pasteField.focus());
    return {
      main: h("div", { class: "stack profile-form" },
        h("section", { class: "panel stack", "aria-label": "Add a company" },
          h("h3", { class: "profile-sub" }, "Add a company"),
          pasteField, pasted),
        h("section", { class: "panel stack", "aria-label": "Watched boards" },
          heading,
          h("small", { class: "muted" }, "Read at each board check. A Workday site is its tenant, server and site, from its address: tenant.wd1.myworkdayjobs.com/site. An Oracle one is its address up to .oraclecloud.com, a slash, and the part after /sites/: acme.fa.us2/CX_1."),
          list),
        h("section", { class: "panel stack", "aria-label": "Check by hand" },
          h("h3", { class: "profile-sub" }, "Check by hand"),
          h("small", { class: "muted" }, "Companies and sites with no board Pyrite can read, such as one whose terms forbid it. The Sources tab lists them as a reminder."),
          manualList,
          h("div", {}, h("button", { class: "btn small", type: "button", disabled: off, onclick: () => {
            form.manual.push({ at: null, name: "", url: "", why: "" });
            focusManual = form.manual[form.manual.length - 1];
            drawManual();
          } }, "+ Add one"))),
        h("section", { class: "panel stack", "aria-label": "Workday searches" },
          h("h3", { class: "profile-sub" }, "Workday searches"),
          h("small", { class: "muted" }, "Pyrite reads every job a Workday site lists in your area and your preferred cities. For the rest it searches each site for these, since there's no full list to read. What they find still goes through the filters in Roles you want."),
          chips,
          queryAdder,
          profileField("Pages per search", pagesField),
          pagesCost),
        review),
      aside: h("div", { class: "panel stack" }, h("h2", {}, "Finding a company's board"),
        h("p", {}, `Pyrite reads ${Object.keys(kinds).length} kinds of job board. Their addresses look like these:`),
        h("ul", { class: "profile-hosts" }, ["boards.greenhouse.io/acme", "jobs.lever.co/acme, or jobs.eu.lever.co/acme", "jobs.ashbyhq.com/acme",
          "careers.smartrecruiters.com/acme", "acme.recruitee.com", "acme.jobs.personio.de", "acme.teamtailor.com", "apply.workable.com/acme",
          "acme.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1",
          "acme.wd1.myworkdayjobs.com/External", "wd1.myworkdaysite.com/recruiting/acme/External"]
          .map((host) => h("li", {}, host))),
        h("p", {}, "A company's own careers page often hands its jobs to one of these. Open a job there and paste where its Apply button goes."),
        h("p", { class: "muted" }, "Test reads the board once, as ", h("code", {}, "pyrite sources"), " does, and says how many postings it lists. It saves nothing. A board that fails at a run is shown on the Sources tab.")),
    };
  },
});
