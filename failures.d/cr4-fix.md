### 2026-12-19 Stretch advice vouched for an unsupported claim

- **Symptom:** round 4's adversarial review ran stretch.advice on the rig: "you managed engineers and hired two", a claim of the fact bank's "People management or hiring", and terms and numbers only the posting holds, were shown under "passed the same fact checks as a prep brief".
- **Cause:** the advice was checked with check_brief, built for private notes, which only warns about terms and allows the posting's numbers, and blocks an Unsupported claim only by the [guard] patterns, never the facts.md lines themselves.
- **Rule:** Fix the subject, not the check: text shown as checked is held to the draft's standard (checks.check_advice), with a phrase-family test of managed, led, hired, ran and built against each Unsupported line.

### 2026-12-19 A letter refresh took a ready draft out of Ready and blamed the resume

- **Symptom:** round 4's adversarial review ran `pyrite refresh --letter` on a ready draft whose new letter built to 3 pages: one call, no retry, the draft blocked, "still blocked for its resume" said, and a daily-run try counted. QA saw Save and check count a try the same way.
- **Cause:** the refresh told a letter's findings from the resume's by their "Cover letter" prefix, and a PDF's page finding opens with the file's name; and fix_attempts counted the block that took a passing draft out of Ready, which no run wrote.
- **Rule:** Say it once: the check records which document each finding is about (`documents`), and everything that needs to know reads that, not the wording.
