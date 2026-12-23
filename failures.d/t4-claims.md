### 2026-12-22 Tests that passed only on LF, or only with a browser

- **Symptom:** CI was red on every cell at 6fd9599. On Windows, `test_first_run`, `test_recheck` (two) and `test_run_tests` failed, and `test_prospects_narrow` failed on every cell with no browser with `cannot access local variable 'at'`.
- **Cause:** the tests looked for `\n` in files a Windows checkout ends in `\r\n`, or wrote `\r\n` back as text, which ends each line in `\r\r\n`. The last used a value from inside a subTest that had been skipped.
- **Rule:** proposed: a test that reads or writes the example's files is run once in a clone made with `git -c core.autocrlf=true clone`, and nothing from inside a subTest is used after it. The clone alone isn't enough on Linux, where text isn't written with `\r\n`: two of the four passed there.
