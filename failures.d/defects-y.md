### 2026-12-25 A past week's interview count could still change after an update

- **Symptom:** the work-search log counted two spellings of an employer as one interview from a day written in the code, so for anyone who updated later than that day, weeks already counted, and perhaps certified, came out with fewer (#769).
- **Cause:** the day the change was made was taken for the day it reaches each workspace, and the tests ran on the day it was written.
- **Rule:** Say it once, decide it once. Proposed: a rule that starts on "the day of the update" reads that day from the database, where the step that brings the update records it, and is never a date in the code.
