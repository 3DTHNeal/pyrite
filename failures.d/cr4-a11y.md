### 2026-12-19 A live check answered after its editor saved and spoke last

- **Symptom:** in `test_announce.SaveAndCheck`, about one run in three, the shared live region ended on the editor's first "Resume: passes" instead of the save's verdict. Found by the dev's own adversarial pass, by running the browser test repeatedly.
- **Cause:** an asynchronous check started by the editor could answer after Save and check had closed that editor and announced, and nothing dropped answers from an editor no longer on the page.
- **Rule:** proposed: **Stale answers say nothing.** A request whose answer updates a live region checks, when it answers, that what asked is still on the page; a browser test runs each announcement path at least three times before review.

### 2026-12-19 A stored shape gained a key its test spelled out whole

- **Symptom:** `test_claude_runs.RunClaudeNow` failed in the full suite after the field report kept its headline beside the jobs it names.
- **Cause:** the test compared the whole stored JSON, and the related-modules run before the full suite didn't include it.
- **Rule:** Green loop: grep the tests for the function or stored field a change touches (`save_briefing`, `named`) before choosing the related modules to run.
