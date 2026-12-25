### 2026-12-24 a stash popped from another worktree

- **Symptom:** `git stash pop` in one worktree brought in another developer's changes. Theirs was put back by its hash, and mine recovered the same way, with nothing lost.
- **Cause:** every worktree of a clone shares one stash list, and the other developer had stashed between the two commands.
- **Rule:** proposed: never `git stash` in a worktree. To try the code without a change, use a worktree of the base or a copy.

### 2026-12-24 a new workspace taken for a lost one

- **Symptom:** `test_processes_that_open_none_together_make_one` failed once: a `-journal` counted as a sign of a lost database, and another process had one open as it made the new one.
- **Cause:** the sign was tried with nothing else running.
- **Rule:** **Pre-review sweep**, with a second process at the same moment among its inputs.

### 2026-12-24 a sent folder left by one test, read by another as a lost database

- **Symptom:** nine of `test_dashboard`'s security tests answered 500 after the lost database check went in. Run alone they passed.
- **Cause:** a demo test leaves a sent copy in the suite's workspace, which has no database of its own, and that's a sign of a lost one. The module wasn't among those run before the commit.
- **Rule:** after a change to `store.connect()`, run every module that opens the workspace's own database, `test_dashboard` first.
