### Fixed

- **Setup done** no longer says Pyrite can draft for you while Claude is signed out or isn't installed. It says what works now and what doesn't yet, with **Sign in to Claude** beside it.
- A generic resume blocked for a title or a win has **This line is honest** on that line, as a job's draft does, with the same code and limits. Confirming it checks the resume again and builds it if it passes, and clears nothing in a job's draft.
- In the chat about your gaps, taking an answer back, as in "No, that was my brother", takes away the card that came of it, with **Undo** beside it, or marks it where it can't tell which you mean.
- The chat about your gaps checks a very long message with no full stops in a second or two, not half a minute.
- Each gap you haven't sized shows the first sentence of the reason it was raised, with the rest folded as before.
- **Import facts** and **Interview me** show the whole sentence beside every line they suggest. A line that adds nothing to its quote but shares few words with it is folded under the list with **Add**, instead of being thrown away.
- **Test a location**, under **Where you'll work**, answers from every setting that reads a place, preferred cities and the places you refuse included, and names the one that decided.
- **What comes first** on the Profile tab no longer says a preferred city changes only the order: one written with its state also keeps the onsite jobs there.
- A value of the wrong type under `[watch]`, `[pay]`, `[candidate]` or `manual_check` in `search.toml` no longer stops the dashboard without saying which. The pages open, and To do and the health check name it and say what to write. While your name can't be read, no draft shows as ready.
- One city listed two ways, such as "Chicago, IL" and "Chicago, Illinois", is named on To do before a save under Settings is refused for it.
- When Claude judges a posting and its reason says you worked somewhere your record doesn't name, or have something you listed as unsupported, the reason is held back and the job says so. The verdict stays, and reasons saved before this are left as they are.
