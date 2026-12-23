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
