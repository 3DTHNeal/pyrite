### 2026-12-23 A list in an old layout was never refreshed

- **Symptom:** the adversarial review showed a workspace that already had the Census list never got the new city edges, so the people the change was for would have seen no difference. A test asserted that outcome as right.
- **Cause:** a new column was read from a downloaded file that is only fetched when it's missing.
- **Rule:** proposed, *old copies count*: when a kept file gains a field, test the change on a workspace that has the old file, and say how it gets the new one.

### 2026-12-23 A second source's failure threw away the first's results

- **Symptom:** the review showed one failed page of the new Workday sweep lost every posting the searches had found on that site.
- **Cause:** the new requests were added inside the same `try` as the ones already there.
- **Rule:** proposed, *an addition fails alone*: a new request beside one that works must have its own failure, tested with the old result still coming through, and be said where the run is reported.

### 2026-12-23 Whole judged by rows and not by things

- **Symptom:** the review showed an Oracle board that sent the same postings twice was marked as read whole, which closes the tracked jobs it didn't send.
- **Cause:** the count of rows received was compared with the board's total, not the count of different postings.
- **Rule:** proposed, *count what you kept*: whatever closes or deletes on absence compares distinct ids with the total.

### 2026-12-24 A class named for one thing styled another

- **Symptom:** functional QA found the help text on every Settings section floating over the fields and buttons, so **Add a city** and **Save** couldn't be clicked in a workspace with no cities.
- **Cause:** the word tooltip added a bare `.hint` rule with `position: fixed`, and `hint` was already the class of every help line.
- **Rule:** proposed, *one name, one style*: before adding a bare class to the shared stylesheet, search the scripts for it, and style a single element by its id.

### 2026-12-24 Unsaved work that read as saved

- **Symptom:** functional QA found a typed city said "Adds 10 to 2 prospects" before it was saved, nothing marked it once you left Settings, and one typed while a save was out was called saved.
- **Cause:** feedback was worded as fact whatever the file held, and a save's answer cleared edits made after it was sent.
- **Rule:** proposed, *say what's on disk*: an unsaved edit says so where it is and where you go next, and a save clears only the edits it sent.

### 2026-12-24 A longer answer broke what a screen reader hears

- **Symptom:** CI's browser tests failed after a push: the place test's new reason was over the length a live region may say, and was read out again when a place was added.
- **Cause:** the reason went into a live region, and only the section's own tests were run after the change, not `test_profile_said`.
- **Rule:** proposed, *a live region is an interface*: after changing words shown in one, run the test that listens to that page.
