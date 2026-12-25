### 2026-12-24 A posting taken down on Workday was never seen to be gone

- **Symptom:** Travis opened a ready draft's posting and found a dead page. The board checks had asked about it every day.
- **Cause:** Workday answers a posting that was taken down with a 403 and its own code, and only a 404 or a 410 counted as gone. "Couldn't tell" was dropped without a word, so nothing showed that the same posting couldn't be told for weeks.
- **Rule:** proposed: **Count what you couldn't tell.** A check that can answer "don't know" says how often it did, so an answer that never comes is seen.

### 2026-12-24 The first version closed jobs that were listed elsewhere, and closed again ones that were put back

- **Symptom:** adversarial review found 13 faults: a job up under another listing closed for good, one reopened by hand closed again at the next check, a board's short or empty answer read as the posting being back, and one database error ending the check.
- **Cause:** "gone" was kept on the job, read back from the words of its timeline, when it's a fact about one listing.
- **Rule:** Old data, every reader: before adding a state, list every place that sets or clears the ones it touches.

### 2026-12-24 What was left for the next check was left every time

- **Symptom:** the second review found that a slow site's first few links, or a check that ran out of time, kept the same later links from ever being asked, and that a job on a board no longer watched closed while it was still up there.
- **Cause:** the links were asked in the same order each time, and only the listings on watched boards were asked.
- **Rule:** proposed: **Left for next time has to come up next time.** Work cut short by a limit starts somewhere else on the next run, with a test that runs it more than once.
