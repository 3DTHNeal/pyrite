### 2026-12-19 Stretch advice vouched for an unsupported claim

- **Symptom:** round 4's adversarial review ran stretch.advice on the rig: "you managed engineers and hired two", a claim of the fact bank's "People management or hiring", and terms and numbers only the posting holds, were shown under "passed the same fact checks as a prep brief".
- **Cause:** the advice was checked with check_brief, built for private notes, which only warns about terms and allows the posting's numbers, and blocks an Unsupported claim only by the [guard] patterns, never the facts.md lines themselves.
- **Rule:** Fix the subject, not the check: text shown as checked is held to the draft's standard (checks.check_advice), with a phrase-family test of managed, led, hired, ran and built against each Unsupported line.
