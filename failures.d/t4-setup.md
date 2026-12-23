### 2026-12-23 A shortcut past a page skipped the question it asked

- **Symptom:** #680, a round 3 UX finding: once Save and continue went only to sections not set yet, a new workspace never saw Where you'll work, setup said it was done, and every onsite posting in the person's own town was dropped.
- **Cause:** the section counted as set because of a default, not an answer, which nobody noticed while setup still walked through every section.
- **Rule:** proposed, "Default isn't an answer": before a flow skips what's already set, check what sets it, and test the outcome for the person skipping, not only the route.

### 2026-12-23 A fourth step folded away the first

- **Symptom:** adding a step to a new workspace's To do took its group from three items to four, which folds it, so Start with your resume was hidden. `test_first_run` had a test for it, but only the tests named for the change were run; the walk found it.
- **Cause:** the change was tested by its own tests before the module's others.
- **Rule:** Green loop. Run the whole of a module whose data a change adds to, not only the tests written for it.
