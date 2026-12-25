### 2026-12-24 a second reader of facts.md

- **Symptom:** Achievements listed as facts lines the assay excludes, and `confirm.summary()` asked no code when one was taken off.
- **Cause:** `factsdoc` had its own pattern for a heading and none for a comment over several lines, and three callers each worked round it.
- **Rule:** Say it once, decide it once. `test_facts_reader.py` now runs both readers over the same files, made at random too.

### 2026-12-25 six prompts, six sets of rules

- **Symptom:** The refresh runs weren't told how a confirmed line may be used, so they could write drafts the assay then blocked.
- **Cause:** Each prompt had its own copy of the drafting rules, and a rule added to one was never carried to the rest.
- **Rule:** Say it once, decide it once. The rules are in `drafting_rules.md`, and `test_prompts.py` fails when a prompt lacks one.
