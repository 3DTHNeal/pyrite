"use strict";
// Where you'll work: the places that count as local, whether remote roles and relocation do, and the area the
// Industries tab looks up, from [location] and [market] in search.toml. Places are plain names; the patterns written
// by hand under local and local_exact stay, and Advanced shows and edits them, with the remote_home and
// remote_elsewhere lists that replace the built-in reading of a remote role's place. Every draft judges a location you type,
// and the prospects already found, with the filters' own code and the settings as drafted.

profileStep("where", {
  render(ctx) {
    const data = ctx.data.where;
    const memo = ctx.memo;
    if (!memo.form) {
      memo.form = {
        places: [...data.places], local: [...data.local], local_exact: [...data.local_exact],
        remote_home: [...(data.remote_home || [])], remote_elsewhere: [...(data.remote_elsewhere || [])],
        accept_remote: data.accept_remote, accept_relocation: data.accept_relocation,
        market: { ...data.market }, test: "", home: data.home || "", radius_miles: data.radius_miles ?? "",
        area_miles: data.area_miles, nearby_any_level: data.nearby_any_level, nearby_any_title: data.nearby_any_title,
      };
    }
    const form = memo.form;
    const off = !ctx.editable;
    const KINDS = {
      local: ["good", "local"], remote: ["good", "remote"], unknown: ["", "kept, place unknown"],
      elsewhere: ["", "kept, outside your area"], out: ["bad", "dropped"],
    };
    const kindPill = (kind) => pill(...(KINDS[kind] || ["", kind]));
    const review = h("div", { class: "profile-review" }, profileReview(null));
    const tested = h("div", { class: "stack", "aria-live": "polite" });
    const testedUnmeasured = h("div", {});
    const counted = h("div", {});
    const around = h("div", { "aria-live": "polite" });
    const leftOut = h("div", { class: "stack" });
    let last = null;
    let refused = "";
    const send = profileDrafter(ctx, (result, err) => {
      profileShowReview(review, result, err);
      refused = err ? err.message : "";
      if (result) {
        // Remote only is how a new workspace starts, so the answer is saved though it may change no file.
        if (memo.remoteOnly) ctx.change(result.changes, Math.max(result.count, 1), { remote_only: true });
        last = result.preview;
        showTest();
        showProspects();
        profileLeftOut(leftOut, last.left_out, "place");
        showAround();
        linkPromoted(result);
      }
    });
    profileLanded = () => { memo.remoteOnly = false; };
    const changed = (now, test = form.test) => send({
      places: form.places, local: form.local, local_exact: form.local_exact,
      remote_home: form.remote_home, remote_elsewhere: form.remote_elsewhere,
      accept_remote: form.accept_remote, accept_relocation: form.accept_relocation, market: form.market, test,
      home: form.home, radius_miles: form.radius_miles === "" ? null : Number(form.radius_miles),
      area_miles: form.area_miles === "" ? null : Number(form.area_miles), nearby_any_level: form.nearby_any_level, nearby_any_title: form.nearby_any_title,
    }, now);

    const chip = (text, attrs, onRemove, label) => h("span", attrs, h("span", {}, text),
      h("button", { type: "button", "aria-label": label, title: label, disabled: off, onclick: onRemove }, "✕"));
    // What's saved shows with a cross to take it off, struck through until you save; what you've added shows dashed.
    const chips = (box, saved, wanted, attrs, empty) => {
      const kept = saved.map((value) => {
        const going = !wanted.includes(value);
        return chip(value, { class: `${attrs}${going ? " going" : ""}` }, () => {
          if (going) wanted.push(value);
          else wanted.splice(wanted.indexOf(value), 1);
          draw();
          changed(true);
        }, going ? `Keep ${value}` : `Take off ${value}`);
      });
      const added = wanted.filter((value) => !saved.includes(value)).map((value) => chip(value, { class: `${attrs} new` }, () => {
        wanted.splice(wanted.indexOf(value), 1);
        draw();
        changed(true);
      }, `Don't add ${value}`));
      fill(box, kept.length || added.length ? [...kept, ...added] : h("span", { class: "muted" }, empty));
    };
    const placesBox = h("div", { class: "profile-chips" });
    const localBox = h("div", { class: "profile-chips" });
    const exactBox = h("div", { class: "profile-chips" });
    const homeBox = h("div", { class: "profile-chips" });
    const elsewhereBox = h("div", { class: "profile-chips" });
    const draw = () => {
      chips(placesBox, data.places, form.places, "profile-chip", "No places yet.");
      chips(localBox, data.local, form.local, "profile-chip pattern", "No patterns.");
      chips(exactBox, data.local_exact, form.local_exact, "profile-chip pattern", "No patterns.");
      chips(homeBox, data.remote_home || [], form.remote_home, "profile-chip pattern", "Not set.");
      chips(elsewhereBox, data.remote_elsewhere || [], form.remote_elsewhere, "profile-chip pattern", "Not set.");
    };

    // A promoted city that isn't one of your places is named in the notes; this links to where it's set.
    function linkPromoted(result) {
      const callout = review.querySelector(".callout.info");
      if (!callout || !result.count || !(result.preview.promoted_out || []).length) return;
      callout.append(h("p", {}, h("a", { href: "#settings/ranking" }, "Settings › Cities and industries")));
    }

    const adder = (placeholder, button, list) => profileAdder(ctx, placeholder, button, (value) => {
      if (!list.some((item) => item.toLowerCase() === value.toLowerCase())) list.push(value);
      draw();
      changed(true);
    }, { whole: () => list === form.places });

    const toggle = (key, label) => {
      const box = h("input", { type: "checkbox", checked: form[key], disabled: off });
      box.addEventListener("change", () => { form[key] = box.checked; changed(true); });
      return h("label", { class: "profile-choice" }, box, label);
    };

    const location = h("input", { type: "text", value: form.test, "aria-label": "A location to test",
      placeholder: "A location as a job board writes it" });
    location.addEventListener("input", () => { form.test = location.value; changed(); });
    function showTest() {
      const test = last && last.test;
      fill(testedUnmeasured, test && test.unmeasured && form.test.trim()
        ? h("small", { class: "muted" }, "The towns around the cities you name can't be measured until the Census Bureau's list of places is downloaded, which the next check of the boards tries again. Until then only the city itself counts.") : null);
      if (!form.test.trim() || !test) {
        profileFillTried(tested, form.test, h("p", { class: "muted" }, "Type a location to see how the filters would judge it."));
        return;
      }
      profileFillTried(tested, form.test,
        h("p", {}, h("b", {}, test.said), " (", test.tab ? h("a", { href: `#${test.tab}` }, test.setting) : test.setting, ")."),
        test.was.said !== test.said || test.was.setting !== test.setting
          ? h("p", { class: "muted" }, `Before this change: ${test.was.said} (${test.was.setting}).`) : null,
        h("p", { class: "muted" }, test.why));
    }
    const examples = ["Remote - US", "Springfield, IL", "Remote - Germany", "Chicago, IL", "Middleton, Wisconsin"];

    function showProspects() {
      const found = last && last.prospects;
      if (!found) {
        fill(counted, h("p", { class: "muted" }, `No prospects to count yet.${state?.last_run ? "" : " Once Pyrite has read the boards, this shows how each change moves them."}`));
        return;
      }
      if (!found.total) {
        fill(counted, h("p", { class: "muted" }, "No prospects right now."));
        return;
      }
      const order = ["local", "remote", "unknown", "elsewhere", "out"];
      const rows = order.filter((kind) => found.now[kind] || found.after[kind]).map((kind) => h("tr", {},
        h("td", {}, kindPill(kind)),
        h("td", { class: "num" }, String(found.now[kind])),
        h("td", { class: "num" }, found.now[kind] === found.after[kind] ? String(found.after[kind]) : h("b", {}, String(found.after[kind])))));
      fill(counted,
        h("div", { class: "table-wrap" }, h("table", { class: "grid" },
          h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Place"), h("th", { scope: "col", class: "num" }, "Now"),
            h("th", { scope: "col", class: "num" }, "After"))),
          h("tbody", {}, rows))),
        found.moved ? h("div", { class: "stack" },
          h("small", { class: "muted" }, `${profileCount(found.moved, "prospect")} would count differently${found.moved > found.moves.length ? `, the first ${found.moves.length} shown` : ""}:`),
          h("ul", { class: "profile-rules" }, found.moves.map((move) => h("li", {},
            `${move.company}: ${move.title}`, h("span", { class: "muted" }, ` (${move.location || "no place"}) `),
            kindPill(move.now), " → ", kindPill(move.after)))))
          : h("small", { class: "muted" }, `All ${profileCount(found.total, "prospect")} count the same as now.`));
    }

    // Home and the miles from it that count as local, with the nearest towns the Census list has, as a check that
    // it found the home you meant.
    const homeInput = h("input", { type: "text", value: form.home, placeholder: "Springfield, IL or a ZIP code", maxlength: "100",
      autocomplete: "off", disabled: off, "aria-label": "Home" });
    homeInput.addEventListener("input", () => { form.home = homeInput.value; changed(); });
    const milesInput = h("input", { type: "number", min: "1", max: "250", step: "1", inputmode: "numeric", value: form.radius_miles,
      placeholder: "25", disabled: off, "aria-label": "Miles from home" });
    milesInput.addEventListener("input", () => { form.radius_miles = milesInput.value.trim(); changed(); });
    const areaInput = h("input", { type: "number", min: "0", max: "100", step: "1", inputmode: "numeric", value: form.area_miles,
      disabled: off, "aria-label": "Miles around a city" });
    areaInput.addEventListener("input", () => { form.area_miles = areaInput.value.trim(); changed(); });
    // The town in Name and contact, offered while an onsite job there wouldn't count as local, so the jobs nearest you
    // aren't the ones dropped. It's taken as a place, or as home with the miles around it.
    const townOffer = h("div", { "aria-live": data.ask ? null : "polite" });
    const town = data.contact_place;
    // Setup's question (#680). Each answer sets the form, has the server judge a job in that town with it, saves, and
    // goes on. One that wouldn't keep that job is undone and says why, so no answer looks taken that isn't.
    const answer = async (asked, where, near) => {
      const was = { places: [...form.places], home: form.home, radius_miles: form.radius_miles, accept_remote: form.accept_remote };
      if (!where) {
        form.accept_remote = true;
        memo.remoteOnly = true;
      } else if (near) Object.assign(form, { home: where, radius_miles: "25" });
      else form.places.push(where);
      const buttons = asked.querySelectorAll("button");
      const pressed = document.activeElement;
      buttons.forEach((b) => { b.disabled = true; });
      changed(true, where || form.test);
      const good = await profileSettled();
      if (!asked.isConnected) return;
      if (good && (!where || (last.test && last.test.after === "local"))) {
        ctx.onward();
        return;
      }
      form.places.splice(0, form.places.length, ...was.places);
      Object.assign(form, { home: was.home, radius_miles: was.radius_miles, accept_remote: was.accept_remote });
      memo.remoteOnly = false;
      buttons.forEach((b) => { b.disabled = false; });
      pressed.focus();
      asked.querySelector("[role=alert]").textContent = refused || (near
        ? `Pyrite can't measure miles from “${where}”. Write a US town and its state, or press the button for that place only.`
        : `Pyrite can't match a posting to “${where}”. Write a town and its state.`);
      changed(true);
    };
    const ask = () => {
      const field = town ? null : h("input", { type: "text", maxlength: "100", autocomplete: "off", disabled: off,
        "aria-label": "Town and state", placeholder: "Springfield, IL" });
      const short = town ? town.split(",")[0] : "";
      const box = h("section", { class: "callout info stack profile-where-ask", "aria-label": "Onsite jobs" });
      const go = (near) => {
        const where = town || field.value.trim();
        if (where && !/^[\d\s-]+$/.test(where)) {
          answer(box, where, near);
          return;
        }
        box.querySelector("[role=alert]").textContent = "Write a town and its state first, such as Springfield, IL.";
        field.focus();
      };
      if (field) field.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); go(true); } });
      const button = (text, press, first) => h("button", { class: `btn${first ? " primary" : ""}`, type: "button", disabled: off, onclick: press }, text);
      return fill(box,
        h("b", {}, town ? `Do you want onsite jobs in ${town}?` : "Where do you want onsite jobs?"), field,
        h("div", { class: "row" },
          !town || data.measurable ? button(town ? "Yes, and towns nearby" : "There, and towns nearby", () => go(true), true) : null,
          button(town ? `Only ${short}` : "Only there", () => go(false), town && !data.measurable),
          button("No, remote only", () => answer(box, "", false))),
        h("small", { class: "muted" }, "Nearby is within 25 miles. You can change any of this later."),
        h("p", { class: "error", role: "alert" }));
    };
    const drawTownOffer = () => {
      if (data.ask) {
        const said = form.places.length || form.local.length || form.local_exact.length || form.home.trim() || form.accept_relocation;
        if (said) fill(townOffer);
        else if (!townOffer.firstChild) fill(townOffer, ask());
        return;
      }
      const taken = !town || form.places.some((p) => p.toLowerCase() === town.toLowerCase()) || form.home.trim();
      fill(townOffer, taken ? null : h("div", { class: "callout info stack profile-town" },
        h("b", {}, `Onsite jobs in ${town}, where Name and contact says you live, aren't kept yet.`),
        h("div", { class: "row" },
          h("button", { class: "btn primary small", type: "button", disabled: off, onclick: () => {
            form.places.push(town);
            draw();
            drawTownOffer();
            changed(true);
          } }, `Add ${town} as a place`),
          h("button", { class: "btn small", type: "button", disabled: off, onclick: () => {
            form.home = town;
            homeInput.value = town;
            if (form.radius_miles === "") {
              form.radius_miles = "25";
              milesInput.value = "25";
            }
            drawTownOffer();
            changed(true);
          } }, "Make it home, with the towns around it"))));
    };
    homeInput.addEventListener("input", drawTownOffer);

    function showAround() {
      const near = last && last.where ? last.where.nearby : data.nearby;
      const reach = last && last.where ? last.where.radius_miles : data.radius_miles;
      if (!form.home.trim()) {
        profileFillLive(around, h("small", { class: "muted" }, "Set where you live and how many miles count, and every town that close counts as local, without listing each one."));
        return;
      }
      if (!near || !near.found) {
        // With the miles set too, the list is downloaded when you set them here or at the next check of the boards. Only
        // a try that failed says so: miles copied by init or written by hand haven't been tried yet.
        profileFillLive(around, h("small", { class: "muted" }, near && near.unmeasured && near.failed
          ? "Pyrite finds home on the Census Bureau's list of places, which couldn't be downloaded. The next check of the boards tries again."
          : near && near.unmeasured
            ? "Pyrite finds home on the Census Bureau's list of places, which the next check of the boards downloads."
            : near && near.have_list === false
              ? "Pyrite finds home on the Census Bureau's list of places, which it downloads once you set the miles too."
              : "Pyrite can't find this on the Census Bureau's list of places yet."));
        return;
      }
      const towns = near.near ? near.near.towns : [];
      profileFillLive(around,
        h("p", {}, "Home is ", h("b", {}, near.label), "."),
        reach && near.near ? h("p", { class: "muted" }, `${profileCount(near.near.count, "other place")} on the Census list ${near.near.count === 1 ? "is" : "are"} within ${reach} miles of home`,
          towns.length ? [", nearest first: ", towns.map((t) => `${t.name} (${t.miles} mi)`).join(", "), near.near.count > towns.length ? ", and more." : "."] : ".")
          : h("small", { class: "muted" }, "Set how many miles count."));
    }

    const marketField = (key, label, placeholder, help) => {
      const input = h("input", { type: "text", value: form.market[key], placeholder, disabled: off });
      input.addEventListener("input", () => { form.market[key] = input.value; changed(); });
      return profileField(label, input, help);
    };

    const main = h("div", { class: "stack profile-form" },
      townOffer,
      h("section", { class: "panel stack", "aria-label": "Home and distance" },
        h("h3", { class: "profile-sub" }, "Home and distance"),
        h("small", { class: "muted" }, "A posting counts as local when a town it names is within this many miles of home, in a straight line. Home is a town and its state, or a ZIP code. It stays on this computer: the Census Bureau's list of places is downloaded once, and the miles are worked out here."),
        h("div", { class: "profile-grid" }, profileField("Home", homeInput), profileField("Miles from home", milesInput, "Up to 250.")),
        around),
      h("section", { class: "panel stack", "aria-label": "Your places" },
        h("h3", { class: "profile-sub" }, "Places that count as local too"),
        h("small", { class: "muted" }, "Write each as you would: a town, a city and state, or a whole state. Each word is matched whole in any case, so “Springfield, IL” also matches “springfield il” and “Springfield, Illinois”, but not Springfield, Missouri. One with its state counts with the towns around it. For all of New York or Washington state, write NY or WA: the name alone is the city."),
        placesBox,
        adder("A place, such as Springfield, IL", "Add place", form.places),
        profileField("Miles around a city", areaInput, "How far past the city's edge its area reaches, for these and for your preferred cities. 0 is the city alone."),
        data.local.length || data.local_exact.length ? h("small", { class: "muted" },
          `Your search also has ${profileCount(data.local.length + data.local_exact.length, "pattern")} written by hand, under Advanced below.`) : null),
      h("section", { class: "panel stack", "aria-label": "Titles near home" },
        h("h3", { class: "profile-sub" }, "Titles near home"),
        toggle("nearby_any_level", "Take titles with no senior word in my area and my preferred cities"),
        h("small", { class: "muted" }, "Fewer jobs come up there, and one worth a look may not say its level. Everywhere else, a role type that needs a senior title still does, unless a remote role asks for most of the skills you'd like to use."),
        toggle("nearby_any_title", "Keep any other title in my area that asks for enough of the skills I'd like to use"),
        h("small", { class: "muted" }, "Pick those skills in Roles you want. These jobs are listed as Other titles near you, and score less than the same job with a title of yours. The titles you never want stay out.")),
      h("section", { class: "panel stack", "aria-label": "Remote and relocation" },
        h("h3", { class: "profile-sub" }, "Anywhere else"),
        h("div", { class: "row" },
          toggle("accept_remote", "Remote roles count"),
          toggle("accept_relocation", "I'll relocate for an onsite role")),
        h("small", { class: "muted" }, "Remote roles open only to another state or country are dropped either way. Without relocation, an onsite role outside your places is dropped before you see it, except in your preferred cities: one there is kept when it scores well, and ranks low until it's judged a strong fit.")),
      h("section", { class: "panel stack", "aria-label": "Area for the Industries tab" },
        h("h3", { class: "profile-sub" }, "Area for the Industries tab"),
        h("small", { class: "muted" }, "Where the Industries tab looks up official employment numbers. Use the names the BLS uses. Either can be left empty. This doesn't change which jobs are kept."),
        h("div", { class: "profile-grid" },
          marketField("state", "State", "Illinois", "Its full name."),
          marketField("metro", "Metro area", "Springfield, IL", "As the BLS names it."),
          marketField("country", "Country", "United States", "Elsewhere, the tab shows what Pyrite has seen instead.")),
        h("div", { class: "row" },
          h("button", { class: "btn small", type: "button", onclick: () => showTab("settings/claude") }, "Model for industry outlooks, on Settings"),
          h("button", { class: "btn small", type: "button", onclick: () => showTab("settings/ranking") }, "Cities to see first, on Settings"))),
      h("details", { class: "profile-advanced" }, h("summary", {}, "Advanced: location patterns"),
        h("p", { class: "muted" }, "Regular expressions written by hand. A location that matches any of them counts as local, as a place does. Those under local ignore case; those under local_exact don't, so “, WI\\b” matches a state code and not a word."),
        h("div", { class: "stack" }, h("b", {}, "local under [location]"), localBox,
          adder("A pattern, such as springfield[\\s,]*il\\b", "Add pattern", form.local)),
        h("div", { class: "stack" }, h("b", {}, "local_exact under [location]"), exactBox,
          adder("A pattern, such as , IL\\b", "Add pattern", form.local_exact)),
        h("p", { class: "muted" }, "Remote roles are read with built-in lists that assume you're in the US, so “Remote - US” is open to you and “Remote - Germany” isn't. Elsewhere, set both of these and they replace those lists: a remote role naming one under remote_home is open to you, and one naming only those under remote_elsewhere isn't. Taking off the last pattern of one takes the list away."),
        h("div", { class: "stack" }, h("b", {}, "Remote open to you: remote_home under [location]"), homeBox,
          adder("A pattern, such as \\buk\\b", "Add pattern", form.remote_home)),
        h("div", { class: "stack" }, h("b", {}, "Remote open elsewhere: remote_elsewhere under [location]"), elsewhereBox,
          adder("A pattern, such as united states", "Add pattern", form.remote_elsewhere))),
      review);
    // What the form above does is beside it, so it shows as you change it.
    const aside = [
      h("section", { class: "panel stack", "aria-label": "Test a location" },
        h("h3", { class: "profile-sub" }, "Test a location"), location,
        h("div", { class: "row" }, examples.map((text) => h("button", { class: "btn small", type: "button", onclick: () => {
          location.value = text;
          form.test = text;
          changed(true);
        } }, text))),
        tested, testedUnmeasured),
      h("section", { class: "panel stack", "aria-label": "Your prospects" },
        h("h3", { class: "profile-sub" }, "Your prospects"),
        h("small", { class: "muted" }, "The postings from the boards still new under Prospects, judged by place with these settings."),
        counted, leftOut, profileRescore())];
    draw();
    drawTownOffer();
    showTest();
    showProspects();
    showAround();
    changed(true);
    return { main, aside };
  },
});
