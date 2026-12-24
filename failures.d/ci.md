### 2026-12-23 A browser test wrote the page's state and read it back in two calls

- **Symptom:** `test_first_run.FirstRun.test_to_do_says_when_no_board_could_be_read_rather_than_blaming_the_filters` failed on main with `'kept no postings' not found`, on a tree that had just passed.
- **Cause:** its second open of the page drew the kept state first, and the server's answer landed after the test had replaced `state` and before it read To do. The page asked once and drew each answer once, so the fault was the test's.
- **Rule:** proposed: a browser test gives the page its state through the server, so any answer draws the same, rather than writing the page's `state`.
