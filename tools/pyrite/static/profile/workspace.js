"use strict";
// Workspace and backup: the private folder in use, how it was chosen, and how data/pyrite.db is kept. The database is the
// one file in it that can't be made again, so this section can copy it into data/backups, and each copy goes to a second
// folder too, if you name one. It tidies the applications folder too (tidy.py). That name and how it tidies are all it saves.

// 999,600 bytes would round to 1000 KB, so megabytes start where the rounding reaches them.
const profileSize = (bytes) => (bytes >= 999.5e3 ? `${(bytes / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1e3))} KB`);
const profileDay = (iso) => new Date(iso).toLocaleString(undefined, { year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

const WENT_WRONG = "The last copy there went wrong.";

profileStep("workspace", {
  readOnly: true,
  render() {
    const box = h("div", { class: "stack" }, h("p", { class: "muted" }, "Loading…"));

    let version = null; // Of the settings, as last read. Two panels here save some, so a save of one must not refuse the other.

    const gitPanel = (about) => {
      const git = about.git;
      const commands = h("pre", { class: "profile-commands" },
        `git -C "${about.folder}" add -A\ngit -C "${about.folder}" commit -m "Back up my job search"`);
      let said;
      if (git.inside) {
        said = h("div", { class: "callout bad" }, h("b", {}, `This folder is inside the git repository at ${git.inside}.`),
          h("p", {}, "That repository must never commit it. If it's ever shared or public, move your workspace out of it."));
      } else if (!git.repo) {
        said = h("p", {}, "This folder isn't a git repository. ", h("code", {}, "pyrite init --git"),
          " on it makes one that keeps data/pyrite.db as its backup, and changes nothing else.");
      } else if (!git.tracked && git.ignored) {
        said = h("p", {}, "This folder is a git repository, but its .gitignore leaves data/pyrite.db out, so the repository doesn't back it up. "
          + "Copies made here, or your own, are its backup.");
      } else if (!git.tracked) {
        said = h("div", { class: "stack" },
          h("p", {}, "This folder is a git repository, but data/pyrite.db isn't committed yet, so the repository doesn't back it up until it is. "
            + "Commit when nothing is running, with no board check, Claude run or save under way, so the copy is whole:"),
          commands);
      } else {
        said = h("div", { class: "stack" },
          h("p", {}, "This folder is a git repository that keeps data/pyrite.db. ",
            git.committed ? `It was last committed ${profileDay(git.committed)}.` : "It hasn't been committed yet."),
          git.changed ? h("p", {}, "It has changed since. Commit when nothing is running, with no board check, Claude run or save under way, so the copy is whole:") : null,
          git.changed ? commands : null);
      }
      return h("section", { class: "panel stack", "aria-label": "Git" },
        h("h3", { class: "profile-sub" }, "Git"),
        said,
        git.repo && git.remote ? h("p", { class: "muted" }, "It has a remote. Keep that repository private: everything in this folder is yours.") : null);
    };

    const copiesPanel = (about) => {
      const kept = about.backups;
      const error = h("p", { class: "error", role: "alert" });
      const make = h("button", { class: "btn primary", type: "button", disabled: about.demo || !about.database.exists },
        about.demo ? "Backing up is off in the demo" : "Back up now");
      make.addEventListener("click", async () => {
        make.disabled = true;
        error.textContent = "";
        try {
          const done = await api("/api/profile/backup", {});
          toast(`Copied data/pyrite.db to ${kept.folder}/${done.made.name}.`);
          draw(done, Boolean(done.second.folder));
          // Asked for by itself, so a slow drive holds up nothing that's done already.
          if (done.second.folder) {
            const sent = await api("/api/profile/backup/second", {}).catch(() => done);
            draw(sent);
            if (sent.second.error) announce(`${WENT_WRONG} ${sent.second.error}`);
          }
          if (box.isConnected) await profileReread();
        } catch (err) {
          error.textContent = err.message;
          make.disabled = false;
        }
      });
      return h("section", { class: "panel stack", "aria-label": "Copies" },
        h("h3", { class: "profile-sub" }, "Copies on this computer"),
        about.database.exists
          ? h("p", {}, `data/pyrite.db is ${profileSize(about.database.bytes)}, last changed ${profileDay(about.database.changed)}. `
            + "It holds every job, what happened to it and what passed the fact check, and it can't be made again from anything else.")
          : h("p", { class: "muted" }, about.database.lost || "There's no data/pyrite.db yet. The first board check or dashboard start makes it."),
        kept.copies.length
          ? h("ol", { class: "profile-copies" }, kept.copies.map((copy) => h("li", {},
            h("time", { datetime: copy.at }, profileDay(copy.at)), h("span", { class: "muted" }, ` · ${profileSize(copy.bytes)}${copy.daily ? " · made by the board check" : copy.auto ? " · made by Pyrite before a change" : ""} · ${kept.folder}/${copy.name} `),
            about.demo ? null : putBack(copy, error))))
          : h("p", { class: "empty" }, `No copies in ${kept.folder} yet.`),
        h("div", { class: "part-actions" }, make,
          h("span", { class: "muted" }, `Pyrite keeps the newest ${kept.keep} you made, the board check's newest ${kept.keep_daily}, and the newest ${kept.keep_auto} it made before a change. It's safe while a run is going.`)),
        error,
        h("p", { class: "muted" }, "Put back copies the database as it is first, so it can be undone the same way. "
          + "It's refused while a run is going, and restarts the dashboard. In a terminal, pyrite backup and pyrite restore do the same."));
    };

    // The second folder: which it is, when a copy last got there, and what's in it. The folder itself is only looked at
    // when asked, since its drive may be away.
    let typed = null; // What's in the box and not saved, kept as the section is drawn again.
    const secondPanel = (about, copying) => {
      const second = about.second;
      const error = h("p", { class: "error", role: "alert" });
      const list = h("div", { class: "stack" });
      const field = h("input", { type: "text", value: typed ?? second.folder, "aria-label": "Second folder", spellcheck: "false",
        autocomplete: "off", placeholder: "Off. Give a folder's whole path", disabled: copying });
      field.addEventListener("input", () => { typed = field.value; });
      const save = h("button", { class: "btn", type: "button", disabled: copying }, "Save");
      const send = async () => {
        if (save.disabled) return;
        save.disabled = true;
        error.textContent = "";
        try {
          const done = await api("/api/profile/backup/folder", { folder: field.value, version });
          typed = null;
          toast(done.second.folder ? "Saved the second folder." : "Backups stay on this computer.");
          draw(done);
          box.querySelector("[aria-label='Second folder']").focus();
        } catch (err) {
          error.textContent = err.message;
          save.disabled = false;
        }
      };
      save.addEventListener("click", send);
      field.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); send(); } });
      const look = h("button", { class: "btn small", type: "button", disabled: copying }, "Show what's there");
      look.addEventListener("click", async () => {
        look.disabled = true;
        error.textContent = "";
        try {
          const { copies } = await api("/api/profile/backup/there", {});
          fill(list, copies.length
            ? h("ol", { class: "profile-copies" }, copies.map((copy) => h("li", {},
              h("time", { datetime: copy.at }, profileDay(copy.at)), h("span", { class: "muted" },
                ` · ${profileSize(copy.bytes)}${copy.mine ? "" : ` · from ${copy.workspace}`} · ${copy.name} `), putBack(copy, error))))
            : h("p", { class: "empty" }, "No backups there."));
          announce(copies.length ? `${profileCount(copies.length, "backup")} there.` : "No backups there.");
        } catch (err) {
          error.textContent = err.message;
        }
        look.disabled = false;
      });
      return h("section", { class: "panel stack", "aria-label": "A second folder" },
        h("h3", { class: "profile-sub" }, "A second folder"),
        h("p", {}, "A copy on this computer is lost with it. Name a folder on another drive and each backup goes there too, with profile/ and applications/ in a zip. "
          + "In a synced folder, your data leaves this computer."),
        h("div", { class: "profile-add" }, field, save),
        error,
        !second.folder ? null : h("div", { class: "part-actions" }, h("span", { class: "muted" }, copying ? "Copying there…"
          : !second.at ? "No copy there yet." : `The newest copy there is from ${profileDay(second.at)}.`
            + (second.whole === second.at ? "" : second.whole ? ` The last whole zip is from ${profileDay(second.whole)}.`
              : " It has no whole zip yet.")), look),
        second.error && !copying ? h("div", { class: "callout bad" }, h("b", {}, `${WENT_WRONG} `), second.error) : null,
        list);
    };

    // Put back: the database becomes the copy, after a copy of it as it is now. The dashboard restarts, so the page reloads.
    const putBack = (copy, error) => {
      const button = h("button", { class: "btn small", type: "button" }, "Put back");
      button.addEventListener("click", async () => {
        if (!window.confirm(`Put back the copy from ${profileDay(copy.at)}? Everything since then leaves the database, `
          + "after a copy of it as it is now is made, so you can put that back to undo this.")) return;
        button.disabled = true;
        error.textContent = "";
        try {
          const done = await api("/api/profile/restore", { name: copy.name });
          if (!done.restarting) {
            toast(`Put back ${copy.name}. Stop the dashboard and start it again to see it everywhere.`);
            draw(done);
            return;
          }
          toast(`Put back ${copy.name}. The dashboard is starting again…`);
          await waitForRestart(done.server, `${copy.name} was put back`, "#profile/workspace");
        } catch (err) {
          error.textContent = err.message;
          button.disabled = false;
        }
      });
      return button;
    };

    // Your applications as a spreadsheet, for the days chosen, by the day each was sent. Empty is every one.
    const exportPanel = () => {
      const error = h("p", { class: "error", role: "alert" });
      const from = h("input", { type: "date" });
      const to = h("input", { type: "date" });
      const save = h("a", { class: "btn", href: "/api/applications.csv", download: "" }, "Save as a spreadsheet");
      save.addEventListener("click", (e) => {
        const wrong = from.value && to.value && from.value > to.value;
        error.textContent = wrong ? "The first day is after the last." : "";
        if (wrong) e.preventDefault();
        save.href = `/api/applications.csv?from=${from.value}&to=${to.value}`;
      });
      return h("section", { class: "panel stack", "aria-label": "Your applications" },
        h("h3", { class: "profile-sub" }, "Your applications"),
        h("p", {}, "Every one you sent, with its dates, status and outcome. Leave the days empty for all."),
        h("div", { class: "part-actions" }, h("label", {}, "Sent from ", from), h("label", {}, "to ", to), save),
        error);
    };

    // The applications folder: what a tidy would do now, in full, before anything is touched. Nothing is deleted that this
    // page didn't show, since Tidy now sends the drafts it names.
    const tidyPanel = () => {
      const panel = h("section", { class: "panel stack tidy", "aria-label": "Applications folder", tabindex: "-1" });
      const heading = () => h("h3", { class: "profile-sub" }, "Your applications folder");
      const day = (iso) => new Date(`${iso}T12:00`).toLocaleDateString(undefined, { month: "long", day: "numeric" });
      const open = new Set(); // The lists you opened, kept as the panel is drawn again.
      let shown = false; // Whether the first list was opened for you, so it stays shut once you shut it.
      let unsaved = null; // Settings changed and not saved, kept the same way.

      const show = (found, refused = "") => {
        version = found.version;
        if (found.demo) {
          fill(panel, heading(), h("p", { class: "muted" }, "In your own workspace, this tidies applications/. It's off in the demo."));
          return;
        }
        const error = h("p", { class: "error", role: "alert" });
        if (refused) setTimeout(() => { error.textContent = refused; }); // Once it's on the page, so it's read out.
        const buttons = [];
        // Every button here changes the folder, so one at a time.
        const act = (button, body, before = () => true) => {
          buttons.push(button);
          button.addEventListener("click", async () => {
            if (!before()) return;
            buttons.forEach((each) => { each.disabled = true; });
            error.textContent = "";
            try {
              const { action } = body();
              const now = await api("/api/profile/tidy", body());
              if (action === "settings") unsaved = now.by_itself === null && unsaved ? { by_itself: unsaved.by_itself } : null;
              show(now);
              panel.focus();
              toast(now.said || { settings: "Saved.", keep: "Kept. The next tidy archives it.", let_go: "The next tidy sets that aside to be deleted.",
                delete: "Nothing was deleted: that job has moved on since this page was read." }[action] || "Nothing was moved or deleted.");
            } catch (err) {
              // The list may be why it was refused, so it's read again.
              const now = await api("/api/profile/tidy").catch(() => null);
              if (now) show(now, err.message);
              else {
                error.textContent = err.message;
                buttons.forEach((each) => { each.disabled = Boolean(found.busy) && each.dataset.waits === "yes"; });
              }
            }
          });
          return button;
        };
        const waits = { "data-waits": "yes", disabled: Boolean(found.busy) };
        const { ready, in_progress: progress, archive, leaving } = found.places;
        const named = (row) => h("span", {}, h("b", {}, row.company), ` · ${row.title}`);
        const list = (key, title, rows, extra = () => null) => {
          if (!rows.length) return null;
          const box = h("details", { open: open.has(key) }, h("summary", {}, title),
            h("ul", { class: "tidy-list" }, rows.map((row) => h("li", {}, named(row), extra(row)))));
          box.addEventListener("toggle", () => (box.open ? open.add(key) : open.delete(key)));
          return box;
        };
        const why = (row) => (row.why ? h("small", { class: "muted" }, row.why) : null);
        const sure = (rows) => window.confirm(`Delete ${rows.length === 1 ? `the draft for ${rows[0].company}: ${rows[0].title}` : profileCount(rows.length, "draft")} for good? `
          + `The ${rows.length === 1 ? "job stays" : "jobs stay"} in Closed.`);
        const kept = (row) => h("span", { class: "tidy-row" }, why(row), row.may_go
          ? act(h("button", { class: "btn small", type: "button", "aria-label": `Let it be deleted: ${row.company}, ${row.title}` }, "Let it be deleted"),
            () => ({ action: "let_go", ids: [row.id] })) : null);
        const mayGo = found.kept.filter((row) => row.may_go && !row.asked);
        const to = (place) => found.moves.filter((row) => row.to === place);
        const going = to(leaving);
        // The first list of drafts to go is shown whole, and Tidy now under it is your yes to it and, with the box ticked, to
        // later ones going by themselves.
        const first = found.by_itself === null && going.length + found.delete.length > 0;
        if (first && !shown) ["going", "delete", "waiting"].forEach((key) => open.add(key));
        shown = first;
        const waiting = (row) => {
          const keep = h("button", { class: "btn small", type: "button", "aria-label": `Keep: ${row.company}, ${row.title}` }, "Keep");
          const now = h("button", { class: "btn small", type: "button", "aria-label": `Delete now: ${row.company}, ${row.title}`, ...waits }, "Delete now");
          return h("span", { class: "tidy-row" }, h("small", { class: "muted" }, found.delete.includes(row) ? `Its wait ended ${day(row.on)}` : row.why || `Can be deleted from ${day(row.on)}`),
            act(keep, () => ({ action: "keep", id: row.id })),
            act(now, () => ({ action: "delete", id: row.id }), () => sure([row])));
        };
        const tidy = act(h("button", { class: "btn primary", type: "button", ...waits }, "Tidy now"),
          () => ({ action: "tidy", delete: found.delete.map((row) => row.id), version, by_itself: first ? itself.checked : null }), () => !found.delete.length || sure(found.delete));
        const some = found.moves.length + found.delete.length;
        const days = h("input", { type: "number", min: 14, max: 365, step: 1, value: unsaved?.days ?? found.days, "aria-label": "Days before a draft is deleted" });
        const itself = h("input", { type: "checkbox", checked: unsaved?.by_itself ?? found.by_itself ?? first });
        const byItself = " Tidy by itself after each board check and Claude run";
        // Until you've said, Save is of the days alone: only Tidy now under the first list is a yes to it.
        const typed = () => ({ by_itself: found.by_itself === null ? null : itself.checked, days: settingsNumber(days) });
        days.addEventListener("input", () => { unsaved = { ...unsaved, days: days.value }; });
        itself.addEventListener("input", () => { unsaved = { ...unsaved, by_itself: itself.checked }; });
        const save = act(h("button", { class: "btn", type: "button" }, "Save"), () => ({ action: "settings", version, ...typed() }));
        fill(panel, heading(),
          h("p", {}, "Only drafts ready to send stay at the top of ", h("code", {}, `${ready}/`), ". Drafts being written or blocked go to ",
            h("code", {}, `${progress}/`), ", and what you sent goes to ", h("code", {}, `${archive}/`),
            ". If you passed on a job or its posting closed and you never applied, its draft waits in ",
            h("code", {}, `${leaving}/`), ` for ${profileCount(found.days, "day")}. The first tidy after that deletes it. The job itself stays.`),
          found.by_itself === null ? h("p", {}, "What you sent is archived by itself after each board check. No draft is set aside or deleted until you've looked over ",
            "the first list of them here and pressed Tidy now. After that, with ", h("b", {}, "Tidy by itself"),
            " ticked, later ones go once their wait is over, and the board check names them.") : null,
          some ? h("p", {}, "Tidying now would do this:") : h("p", { class: "empty" }, "It's tidy. Nothing to move or delete."),
          list("archive", `Archive ${profileCount(to(archive).length, "application")}`, to(archive), why),
          list("progress", `Move ${profileCount(to(progress).length, "unfinished draft")} to in-progress`, to(progress)),
          list("ready", `Move ${profileCount(to(ready).length, "ready draft")} back to the top`, to(ready)),
          list("going", `Set ${profileCount(going.length, "draft")} aside to be deleted, after ${profileCount(found.days, "day")}`, going),
          list("delete", `Delete ${profileCount(found.delete.length, "draft")} whose wait is over`, found.delete, waiting),
          some ? h("div", { class: "part-actions" }, first ? h("label", { class: "check" }, itself, byItself) : null, tidy) : null,
          found.busy ? h("p", { class: "muted" }, found.busy) : null,
          error,
          list("waiting", `${profileCount(found.waiting.length, "draft")} waiting to be deleted`, found.waiting, waiting),
          list("kept", `${profileCount(found.kept.length, "draft")} never sent, kept rather than deleted`, found.kept, kept),
          mayGo.length > 1 ? h("div", { class: "part-actions" }, act(h("button", { class: "btn small", type: "button" }, `Let ${mayGo.length} be deleted`),
            () => ({ action: "let_go", ids: mayGo.map((row) => row.id) }),
            () => window.confirm(`Let ${profileCount(mayGo.length, "draft")} be deleted? They may hold words of yours. The next tidy puts them with the others that wait.`))) : null,
          list("left", `${profileCount(found.left.length, "folder")} left where ${found.left.length === 1 ? "it is" : "they are"}`, found.left, why),
          h("div", { class: "part-actions" },
            found.by_itself === null ? null : h("label", { class: "check" }, itself, byItself),
            h("label", {}, "Delete after ", days, " days"), save));
        // Once the run ends, the buttons it held come back, unless you're in the middle of something here.
        const again = () => setTimeout(() => {
          if (!panel.isConnected) return;
          if (panel.contains(document.activeElement)) again();
          else api("/api/profile/tidy").then((now) => { if (panel.isConnected && !panel.contains(document.activeElement)) show(now); else again(); }, again);
        }, 10000);
        if (found.busy) again();
      };
      fill(panel, heading(), h("p", { class: "muted" }, "Loading…"));
      api("/api/profile/tidy").then(show, (err) => fill(panel, heading(), h("p", { class: "error", role: "alert" }, err.message)));
      return panel;
    };

    // The dashboard runs with no window, so this is the way to end it without a terminal.
    const stopPanel = (about) => {
      const error = h("p", { class: "error", role: "alert" });
      const button = h("button", { class: "btn", type: "button", disabled: about.demo }, "Stop the dashboard");
      button.addEventListener("click", async () => {
        if (!window.confirm("Stop the dashboard? This page stops working until you start Pyrite again. A run that's "
          + "going keeps going, and the scheduled runs still start.")) return;
        button.disabled = true;
        try {
          await api("/api/quit", {});
          fill(box, h("section", { class: "panel stack" }, h("h3", { class: "profile-sub" }, "The dashboard has stopped"),
            h("p", {}, "Start it again with Pyrite's launcher, or pyrite open in a terminal. You can close this tab.")));
        } catch (err) {
          error.textContent = err.message;
          button.disabled = false;
        }
      });
      return h("section", { class: "panel stack", "aria-label": "Stop" },
        h("h3", { class: "profile-sub" }, "Stopping the dashboard"),
        h("p", {}, "The dashboard runs with no window until the computer restarts. Stop it here before moving or putting "
          + "back files by hand. In a terminal, pyrite stop does the same."),
        h("div", { class: "part-actions" }, button), error);
    };

    // Made once, so a backup, which draws the rest again, leaves what you opened or typed in it.
    let tidied = null;
    const draw = (about, copying = false) => {
      version = about.version;
      tidied ??= tidyPanel();
      fill(box,
        h("section", { class: "panel stack", "aria-label": "Folder in use" },
          h("h3", { class: "profile-sub" }, "Folder in use"),
          h("p", {}, h("code", { class: "profile-path" }, about.folder)),
          h("p", { class: "muted" }, about.demo
            ? "This is the fictional example that comes with Pyrite. Point PYRITE_HOME at your own workspace to use yours."
            : `${about.chosen_by} names it. Pyrite's code is in ${about.code}, which never holds anything of yours.`)),
        copiesPanel(about),
        about.demo ? null : secondPanel(about, copying),
        tidied,
        exportPanel(),
        about.demo ? null : gitPanel(about),
        about.demo ? null : stopPanel(about));
    };

    api("/api/profile/workspace").then(draw, (err) => fill(box, h("p", { class: "error", role: "alert" }, err.message)));
    return { main: h("div", { class: "stack profile-form" }, box) };
  },
});
