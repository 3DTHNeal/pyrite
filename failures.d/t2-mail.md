### 2026-12-24 A page test read the line from before the reload

- **Symptom:** `test_a_failed_mail_check_says_on_waiting_to_hear_when_mail_was_last_read` passed, then failed once on the same code, showing the text from before the page was reloaded.
- **Cause:** the page first draws the state it kept in the browser, and the test took whichever line it found first.
- **Rule:** proposed: a page test waits for the words it expects, never only for the element that holds them.

### 2026-12-24 Two answers to whether an application got an interview

- **Symptom:** the dashboard counted an interview round held as an interview, while ranking, triage, the spreadsheet and Companies said the application was turned down before one (#768, #722).
- **Cause:** each worked it out for itself, and only one was changed when rounds began to count (#558).
- **Rule:** proposed: one question gets one function, and changing the answer in one place means looking for the others.
