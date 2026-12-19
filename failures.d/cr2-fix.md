### 2026-12-19 The line locator read the draft differently from the check

- **Symptom:** round 2's adversarial review found a flagged 14 located on a letter's date line, a flagged 12 on the contact line and on a denial's supported line, and the term Go on a "go-to" line, all lines the check had set aside or never flagged.
- **Cause:** the locator searched the raw rows for each value afresh, case-insensitively, instead of using the view of the draft the check judged, which drops the contact line, a letter's date, the company, requisitions and denials and reads terms by their capitals.
- **Rule:** Say it once. A pointer to what a check found is taken from the check's own reading, recorded when it runs, never worked out again a second way.

### 2026-12-19 "Passed on the 2nd try" on drafts that passed first time

- **Symptom:** round 2's adversarial review and QA saw the retry note on a draft whose only block was a thrown-away polish pass, or a recheck after it had passed, and naming one of four findings.
- **Cause:** every needs_fix event since the previous pass was counted as a try, though a polish that was put back and a recheck of a passing draft write no new draft.
- **Rule:** Phrase family, not phrase, applied to event histories: the test now lists the histories that must count tries and those that mustn't.

### 2026-12-19 To do and the job's main button named different fixes

- **Symptom:** a draft blocked only for a title whose line the panel refuses to confirm read "confirm it" on To do while its main button said Refresh resume.
- **Cause:** To do chose its words with drafts.blocked_fix from the verdict alone, and the panel with drafts.panel_fix, which also reads the lines it can offer.
- **Rule:** Say it once. To do now takes the panel's own choice, drafts.fix_now.
