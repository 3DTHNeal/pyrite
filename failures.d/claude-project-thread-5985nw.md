### 2026-12-25 One test's request landed in the next test's database

- **Symptom:** `test_steady_page.test_nor_in_the_lists_of_the_stages_and_to_do` once counted two jobs acted on after one double press, and `test_focus.test_pass_on_a_prospects_row_goes_on_to_the_next_row` once found a row gone. With each request held 0.6 seconds, the first failed 5 times of 5 when run after the test before it.
- **Cause:** the tests' servers left a request still going to finish by itself, so the panel's note that a job was seen, or a second pass, was written once the next test had its own database in place. Where a helper stood in for the database only while the page was open, it was written to the one every test shares.
- **Rule:** proposed: a server a test starts has answered everything it was sent before it closes, and before what the test stood in for is put back. `support.py` holds servers to the first, and `support.answered()` is for the second.

### 2026-12-25 Page tests that passed only while the server answered at once

- **Symptom:** CI on main, a busy Ubuntu runner: `test_sub_menus.Phone.test_a_section_opened_by_name_on_a_phone_puts_focus_on_the_sections_box` timed out typing in Go to, which hadn't opened. With answers held back 0.6 seconds it failed every time, and eleven more tests failed in `test_focus`, `test_look`, `test_profile_said`, `test_announce`, `test_first_run` and `test_polish`. With only the page's first state held back, three more did, in `test_focus`, `test_first_run` and `test_help`.
- **Cause:** each waited a fixed time, 250 to 960 ms, for something the page shows once an answer is in, or pressed a key or read a count before the page had its first state.
- **Rule:** proposed: a page test waits for what the page shows, never a fixed time. `test_support` lets no file gain such a wait, and `tools/run_tests.py --slow-answers` finds the ones there are.

### 2026-12-25 A save on the Offer page can put focus on another button

- **Symptom:** with answers held back 0.6 seconds, `test_announce.OfferSaves.test_terms_and_notes_say_theyre_saved_and_keep_the_keyboard` pressed Save terms as the page opened, and focus ended on Save notes. Not fixed yet: the test now waits until the page is drawn whole.
- **Cause:** `offerSaved()` in `stages/offer.js` asks whether the button pressed still has focus. When another answer has the page drawn again while the save is out, a new button has it, so focus is taken to have moved on.
- **Rule:** proposed: code that finishes after an answer finds its control again by what it's for, not by the element it began with.
