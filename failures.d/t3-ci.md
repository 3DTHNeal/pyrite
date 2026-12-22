### 2026-12-22 A page test that passed only in this computer's font

- **Symptom:** `test_flags.OnThePage.test_before_you_apply_quotes_what_costs_points_and_nothing_quotes_it_again` failed in CI's browser cell with `False is not true`, and passed on every other computer. It looked like a race on a slow runner.
- **Cause:** the job panel's tabs couldn't wrap. The runner's only font is DejaVu Sans, wider than most, and in it four tabs are 2 px wider than a 390 px screen.
- **Rule:** proposed: a test of what fits stretches the text itself, rather than trusting the font it happens to run in. Pre-review sweep covers the narrow window, and not the font.

### 2026-12-22 The suite outgrew CI's time limit

- **Symptom:** a Windows cell was cancelled at 30 minutes with its tests still passing.
- **Cause:** about 3,900 tests ran in one process, on one of the runner's four cores.
- **Rule:** none needed: `tools/run_tests.py` uses every core, and prints what each module took.

### 2026-12-22 Tests that asked before the server had finished

- **Symptom:** `test_update.Endpoints.test_the_restart_answers_then_stops_the_dashboard` failed under load with `Expected 'restart_soon' to be called once. Called 0 times`.
- **Cause:** the server answers and then restarts, on its own thread, and the test looked as soon as it had the answer. `test_upkeep`'s test of putting back a backup did the same.
- **Rule:** proposed: a test of what happens after an answer waits for it. `support.called_soon` does.
