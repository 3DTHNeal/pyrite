### 2026-12-25 One test's request landed in the next test's database

- **Symptom:** `test_steady_page.test_nor_in_the_lists_of_the_stages_and_to_do` once counted two jobs acted on after one double press, and `test_focus.test_pass_on_a_prospects_row_goes_on_to_the_next_row` once found a row gone. With each request held 0.6 seconds, the first failed 5 times of 5 when run after the test before it.
- **Cause:** the tests' servers left a request still going to finish by itself, so the panel's note that a job was seen, or a second pass, was written once the next test had its own database in place.
- **Rule:** proposed: a server a test starts has answered everything it was sent before the test ends. `support.py` now holds every one to it.

### 2026-12-25 Page tests that passed only while the server answered at once

- **Symptom:** seven tests in `test_focus`, `test_look`, `test_sub_menus` and `test_profile_said` failed every time with answers held back 0.6 seconds.
- **Cause:** each waited a fixed time, 250 to 960 ms, for something the page shows once an answer is in, or pressed a key before the page had its first one.
- **Rule:** proposed: a page test waits for what the page shows, never a fixed time. `test_support` lets no file gain such a wait.
