### 2026-12-24 raising one cache left the next one too small

- **Symptom:** with room for more jobs in the pay cache alone, a dashboard of 6,000 jobs still took 24 seconds a refresh (found by timing it, #791).
- **Cause:** three more caches, read by the same loop over every job, had their own limit of 5,000, and a cache smaller than the loop that reads it keeps nothing.
- **Rule:** proposed, "One limit for one loop": caches filled by the same scan share one named size, tested past the largest count expected.

### 2026-12-24 test postings had no text, so no test saw what no text does

- **Symptom:** once a posting with no text left the judging line, tests about order and scoring failed for having none (#808).
- **Cause:** the shared fixture added postings with an empty description, which boards rarely send, so the odd case was every test's normal one and the fault in it went unseen.
- **Rule:** proposed, "Fixtures are ordinary": a shared fixture looks like the common case, and a test that wants the odd one says so.

### 2026-12-24 text pasted where To do asked for it didn't get the posting judged

- **Symptom:** review pasted a blank posting's text in with Edit, as **Your call** asks, and it kept the score of a posting with none, so the next run left it behind 20 others (#808).
- **Cause:** the tests held that Edit took the text and that the posting could be judged, never that a run with a full line would reach it, though the note for review said it might not.
- **Rule:** Pre-review sweep: after a change to what a save does, drive it to the end the page promises.
