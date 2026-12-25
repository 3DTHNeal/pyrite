### 2026-12-25 A rule about deleted drafts was read from an empty column

- **Symptom:** the full test suite failed in three modules. Jobs that never had a folder came back as shortlisted when a pass was undone.
- **Cause:** "its draft was deleted" was told from an empty `app_folder`, which also means there never was one.
- **Rule:** Old data, every reader: record that a thing happened, and don't infer it from a value that's missing for other reasons too.
