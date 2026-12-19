### 2026-12-19 Two callers of one sort named different drafts on a tie

- **Symptom:** with two ready drafts of the same fit and score, the field report's "send first" and To do's **Send first** tag named different drafts. Found by round 1's adversarial review with two tied drafts in a test.
- **Cause:** `send_order()` left ties in input order, and its two callers read the jobs table in different orders.
- **Rule:** proposed: **Total order.** A sort that more than one caller relies on to agree breaks every tie on a unique key, and a test feeds it the same items in two orders.

### 2026-12-19 The demo's browser waited for a server that waited for it

- **Symptom:** `pyrite demo` with `BROWSER` set to a command that waits for the page hung until the browser gave up. Found by round 1's adversarial review.
- **Cause:** the browser was opened on the serving thread before `serve_forever()`, and Python's generic browser waits for its command to exit.
- **Rule:** Pre-review sweep: try a change to how something starts with the slowest environment it supports, here a console browser.

### 2026-12-19 A taken-off interview came back under another round's name

- **Symptom:** an interview taken off the work search record counted again once the round it was named for was deleted; two jobs at one employer on one day counted twice; a round later today counted from midnight. Found by round 1's adversarial review and QA.
- **Cause:** the activity's name came from one round, its grouping from the job rather than the employer the docs named, and "has happened" was checked by day only.
- **Rule:** proposed: **Delete never resurrects.** For a record the user certifies, a test deletes, moves and removes each thing a note is keyed on and checks the record is unchanged.

### 2026-12-19 Confirming a line spent the daily run's retries

- **Symptom:** each **This line is honest** on a draft still blocked for another line added a failed try. Found by round 1's adversarial review.
- **Cause:** the new automatic check reused `finish_job()`, which logs a `needs_fix` status event that `fix_attempts()` counts.
- **Rule:** proposed: when a new path reuses a function with a side effect someone counts, the test asserts the count too.

### 2026-12-19 A Profile save changed what was ready without the page saying so

- **Symptom:** after a save that edited or added to `facts.md`, To do kept drafts under **Send** for up to a minute, and an addition that moved drafts to Blocked said nothing. Found by round 1's QA and adversarial review.
- **Cause:** the server answered with `rechecked`, but only the confirm-line path read it, and nothing reloaded the state.
- **Rule:** Pre-review sweep: after a change to what a save does on the server, drive the save in the dashboard and look at every count it can move.

### 2026-12-19 The import offer drawn above the window

- **Symptom:** after **Save these**, the offer to draft fact lines was above the viewport, so the user saw **Open Achievements**, the path it replaced. Found by round 1's QA.
- **Cause:** the page kept the long preview's scroll position, and the unit test only checked the text was on the page.
- **Rule:** Pre-review sweep: check that what a change offers is in view at the size someone uses, not only that it's drawn.

### 2026-12-19 Docs said Send lists five after another branch made it list every draft

- **Symptom:** docs/dashboard.md, docs/inside-dashboard.md and a changelog note said Send lists five. Found by round 1's adversarial review after the merge.
- **Cause:** two branches changed the same behaviour, and the merge kept one's prose and the other's code.
- **Rule:** proposed: after merging branches that touch one feature, grep the docs and notes for each number and name the feature had.
