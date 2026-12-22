### 2026-12-22 A new constant took the name of one already in the module

- **Symptom:** the before-and-after run for #595 showed 12 honest denials, such as "I lack ISO 26262 certification, as I did before", blocked as claims. `test_title_corpus.Lacks` would have failed with it. The modules run for the change hadn't included it, and the change was committed.
- **Cause:** `checks.py` already had a `COMPARED` and a `CHANGED`, and a second assignment at module level replaces the first for every function above it.
- **Rule:** none covers it; proposed: **One name, one meaning.** Search a module for a constant's name before adding it. `test_layers` now fails on a name a module assigns twice, with the four older ones in `checks.py` listed.
- **Also:** `Measure a filter before keeping it` is what caught it. Run it before the commit, not after.
