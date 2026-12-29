### 2026-12-29 Seed command committed before the type check

- **Symptom:** `python -m mypy` found 4 errors in `cmd_seed`, one name used for a tuple and then for text, after the commit was made.
- **Cause:** the commit followed the modules' tests, and mypy and ruff ran only afterwards.
- **Rule:** Green loop, unbroken.

### 2026-12-29 An import's note named what was read right

- **Symptom:** 123 of 1,528 made-up resumes gained the note "Read ... as part of the job under it" for the next job's own employer, seen by comparing every reading before and after.
- **Cause:** the note was written when the line was met, before the next lines showed whose it was.
- **Rule:** Measure a filter before keeping it. The note now waits until every job is read.
