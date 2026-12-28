### 2026-12-28 Job alerts shown for the day a job was posted

- **Symptom:** a review ran 40 invented job alerts before and after mail with a time or a date in it began to show: 3 to 6 more of them did, for "Posted Jan 6" and "Week of December 28".
- **Cause:** the change was tested on interviews' details and on numbers that aren't dates, not on the dates an alert has.
- **Rule:** Measure a filter before keeping it. The table now has both.

### 2026-12-28 A payment asked for in plain words got the advice for a genuine check

- **Symptom:** a review sent "Pay a refundable deposit first" from a screening company's address, and To do said to check with the employer, no longer not to pay.
- **Cause:** the check relied on the general signs of a scam, which don't know a deposit, a card or a code, and its tests used only words those signs have.
- **Rule:** Phrase family, not phrase.

### 2026-12-28 Tests of the mail check red after a change to waits

- **Symptom:** `test_inbox` failed in two classes once the wait before a job counts as ghosted went by the day applied.
- **Cause:** a fixture moved the time you applied and not its day, and another ran a page's function without the helper it had begun to use. Only the modules that seemed related were run.
- **Rule:** Green loop, unbroken.
