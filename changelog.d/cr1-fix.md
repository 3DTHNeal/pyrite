### Fixed

- When two drafts tie in the order to send them, the field report's "send first" and the **Send first** tag on To do now name the same one: the higher score, then the one waiting longer.
- `pyrite demo` no longer hangs when your browser is one that waits for the page, such as a console browser or one set in `BROWSER`: it opens the browser once the dashboard is answering.
- An interview you took off the work search record stays off when you delete or move the round it was named for, or remove its job, rather than coming back under another round's name that day.
- Logging the same interview by hand twice, at one employer on one day, is refused rather than counted twice.
- A draft whose resume is being refreshed is no longer listed under **Send**, counted ready to send or shown as **The assay passed this draft** while the refresh runs, since that pass covers a file the refresh is replacing. It's back once the refresh's own check passes it.
- **This line is honest** on a draft still blocked for another line no longer counts as one of the daily run's tries at it.
- A save on the Profile tab that changes `facts.md` updates To do and the header at once, rather than leaving drafts under **Send** until the next refresh, and one that moves ready drafts to **Blocked** says which.
- After **Save these** imports a resume, the page brings **Draft fact lines from this resume** into view, rather than leaving it above the window.
- **Check again** says what changed after the assay passed a draft, such as `profile/facts.md`, rather than that its files did, and a draft's **Documents** tab says it too, where the verdict goes.
- **Judge** on To do says what stopped the last Claude run, or why **Run Claude now** couldn't start, such as Claude Code not being signed in, rather than offering the button as if nothing had. Its cost now leads, and on a narrow window an item's button goes under its words, so neither is cut off.
