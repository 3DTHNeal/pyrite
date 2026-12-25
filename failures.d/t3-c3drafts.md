### 2026-12-24 a second reader of facts.md

- **Symptom:** Achievements listed as facts lines the assay excludes, and `confirm.summary()` asked no code when one was taken off.
- **Cause:** `factsdoc` had its own pattern for a heading and none for a comment over several lines, and three callers each worked round it.
- **Rule:** Say it once, decide it once. `test_facts_reader.py` now runs both readers over the same files, made at random too.
