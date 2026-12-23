### 2026-12-23 A test gave its own server 5 seconds on a busy machine

- **Symptom:** `test_generic.Dashboard487.test_a_lean_must_be_text` timed out once on CI's Windows cell, with four test processes at a time. It takes 0.04 s here, and passed on the commit before.
- **Cause:** the request waited 5 seconds for a server in the same process, whose first request makes a database on a slow, shared disk.
- **Rule:** a wait that only stops a test hanging is 30 seconds or more. A short one is for a test about time.

### 2026-12-23 A flaky test was a page fault seen only on a slow machine

- **Symptom:** `test_detail_pane.PuttingItRight.test_a_status_clicked_by_mistake_has_undo_and_a_way_back` failed once in round 1's suite, passed alone, and failed again on CI: the More menu it had opened was shut.
- **Cause:** Undo drew the job panel twice, once in its own callback and once in `toast()`. The second drawing could land after you'd opened the menu.
- **Rule:** when a browser test fails now and then, count what the page asks for and draws after the step before it, and test that count, before calling the test flaky.
