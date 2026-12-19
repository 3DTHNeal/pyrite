### 2026-12-19 A comma rule for the job's own title let a rank through

- **Symptom:** the first cut of #530, which read "the Principal Engineer, AI Developer Tools role" as the job's title by cutting the title at its comma, passed "I already work as a Firmware Engineer, Team Lead." and "I was the Firmware Engineer, Motion Control for 3 years." for an engineer whose record holds Senior Firmware Engineer. Both blocked before. A before-and-after run of 30 lines over 14 titles showed it.
- **Cause:** cutting the title to its first part threw away what the second part claims, a role or rank of its own, and turned a claim of the job's title into a claim of one the record already holds.
- **Rule:** Measure a filter before keeping it. The comma rule now applies only where the second part names no role or rank and the record doesn't hold the first part, and the before-and-after lines are tests.
