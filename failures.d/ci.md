### 2026-12-23 A browser test wrote the page's state and read it back in two calls

- **Symptom:** `test_first_run.FirstRun.test_to_do_says_when_no_board_could_be_read_rather_than_blaming_the_filters` failed on main with `'kept no postings' not found`, on a tree that had just passed.
- **Cause:** its second open of the page drew the kept state first, and the server's answer landed after the test had replaced `state` and before it read To do. The page asked once and drew each answer once, so the fault was the test's.
- **Rule:** proposed: a browser test gives the page its state through the server, so any answer draws the same, rather than writing the page's `state`.

### 2026-12-23 The shared rules here were a week behind the template's

- **Symptom:** the failure review of December 20 changed the domain skill in headframe, and every session here went on loading the copy from December 16.
- **Cause:** the copy had no record of what it was a copy of, and the review's steps don't end with copying it to each project.
- **Rule:** Mirror, don't edit, covers an edit made here, and now a test does. Proposed: a review that changes a mirrored file opens the pull request in each project that holds a copy.

### 2026-12-24 A browser test counted a line the page also says to a screen reader

- **Symptom:** `test_second_copy.Page.test_back_up_now_says_once_when_the_second_copy_failed` failed now and then with `2 != 1`, 1 run in 12 or more on a busy computer.
- **Cause:** it counted the words in the whole body, and `#said` repeats them for a screen reader 150 ms later, so the count hung on when it read.
- **Rule:** proposed: a browser test waits for the last thing an action does before it counts what's there.
