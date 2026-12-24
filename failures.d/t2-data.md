### 2026-12-24 a stash popped from another worktree

- **Symptom:** `git stash pop` in one worktree brought in another developer's changes. Theirs was put back by its hash, and mine recovered the same way, with nothing lost.
- **Cause:** every worktree of a clone shares one stash list, and the other developer had stashed between the two commands.
- **Rule:** proposed: never `git stash` in a worktree. To try the code without a change, use a worktree of the base or a copy.

### 2026-12-24 a new workspace taken for a lost one

- **Symptom:** `test_processes_that_open_none_together_make_one` failed once: a `-journal` counted as a sign of a lost database, and another process had one open as it made the new one.
- **Cause:** the sign was tried with nothing else running.
- **Rule:** **Pre-review sweep**, with a second process at the same moment among its inputs.
