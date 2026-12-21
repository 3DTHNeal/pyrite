### 2026-12-19 A new warning read each number back to its sentence's start

- **Symptom:** `test_assay_gaps.RoleLines.test_the_readings_of_this_round_take_linear_time_on_a_long_line` failed in the full suite: 144,000 characters took 9.5 times what 36,000 did, after `count_warnings()` was added for #568.
- **Cause:** for each number, the new warning scanned the sentence from its start for the word before it and for a verb of sole credit, which is quadratic on a long line of repeated numbers.
- **Rule:** none covers it; proposed: **Read near, not back.** A heuristic run per match reads a bounded window around it, or a list built once per sentence, never the text from the sentence's start.

### 2026-12-19 The checker's version bumped without sealing the example's review again

- **Symptom:** `test_ai_usage.Example496` failed in the full suite after `CHECKS_VERSION` went to 14 for #508.
- **Cause:** the example's AI usage review records the checker's version, and `tools/seal_example_review.py` wasn't run after the bump.
- **Rule:** none covers it; the comment above `CHECKS_VERSION` could say to run `tools/seal_example_review.py` after a bump, as `docs/inside-ai-usage.md` does.
