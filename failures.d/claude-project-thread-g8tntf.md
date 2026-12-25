### 2026-12-25 A rule about deleted drafts was read from an empty column

- **Symptom:** the full test suite failed in three modules. Jobs that never had a folder came back as shortlisted when a pass was undone.
- **Cause:** "its draft was deleted" was told from an empty `app_folder`, which also means there never was one.
- **Rule:** Old data, every reader: record that a thing happened, and don't infer it from a value that's missing for other reasons too.

### 2026-12-25 A tidy could delete a draft the person wrote

- **Symptom:** adversarial review found that a resume written by hand, or edited outside the dashboard and then checked, was taken for Claude's and deleted once its job was passed on. 16 more findings, four of them serious.
- **Cause:** the rule looked for signs of the person's work and deleted what showed none, so every way of working it didn't know of lost something.
- **Rule:** proposed: **Delete only what you can prove is yours to delete.** List what the program made, and take everything else for the person's.

### 2026-12-25 "Written by Claude" was recorded for text that held the person's

- **Symptom:** the second review added a line to notes.md outside the dashboard. The next run changed another line, and the whole file then counted as Claude's.
- **Cause:** the record was of the file after a run, with nothing kept of whose the text it started from was.
- **Rule:** the same as above. Proof of who made something has to cover what it was made from.
