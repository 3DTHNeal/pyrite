### 2026-12-19 A mypy error committed behind a pipe

- **Symptom:** the #531 commit went in with `words.py: Value of type "dict[str, Any] | None" is not indexable`, found by the next `python -m mypy` run and amended before anything else built on it.
- **Cause:** the commit was chained after `mypy | tail -1`, whose exit status is `tail`'s, so the failing check didn't stop the commit.
- **Rule:** Green loop. Proposed addition: chain the loop's checks on their own exit status, never through a pipe.

### 2026-12-19 README's check output had drifted from the real one

- **Symptom:** the README's sample of `pyrite check` on the example's Globex draft gave shorter title and terms findings than the command prints now, seen when #531 changed that output and the sample was regenerated.
- **Cause:** the sample was typed in once and nothing holds it to the command's output, so later wording changes to the findings left it behind.
- **Rule:** Generated figures. The sample is output, so `test_blocked_draft.ReadmeSample` now holds it to what `check` prints.
