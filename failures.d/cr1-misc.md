### 2026-12-19 Setup offered Import facts only once Master resume was set

- **Symptom:** after a resume import on a blank workspace, the Profile hub still said **Continue setup: Achievements**. The unit test passed; driving the dashboard on a `--blank` rig workspace showed it.
- **Cause:** the rule keyed on the Master resume section being set, but an imported resume with no cover letter leaves that section needing you, so the case the change was for never met it.
- **Rule:** Pre-review sweep: the empty-input case here is a real first run, not a mocked section state.

### 2026-12-19 The demo's interviews vanished from its work search

- **Symptom:** once interviews were dated by their rounds, the demo's Interviewing and Offer jobs had no rounds, so its Work search counted no interview and listed them as undated. Found in the adversarial pass, before review.
- **Cause:** the demo builds jobs through their statuses only, and the change moved what counts from a status stamp to another table.
- **Rule:** Pre-review sweep, fresh clone: run `pyrite demo` after a change to what a record reads from.
