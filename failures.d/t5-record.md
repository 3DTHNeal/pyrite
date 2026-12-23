### 2026-12-23 a copy with no record was taken for one never sent

- **Symptom:** with an older database put back, To do said to send an application already sent, and I applied recorded the new draft as what went (#694, found in review).
- **Cause:** round 4's rule read "Pyrite made this copy and nothing recorded it" as "it was never sent", when a database put back leaves the same thing on disk.
- **Rule:** proposed, "Absence isn't an answer": when a missing record has more than one cause, say what's there and ask.

### 2026-12-23 files deleted before the record that they're not needed was saved

- **Symptom:** Undo of I applied, stopped before its commit, left a job on record as sent with the only copy gone (#701, found in review).
- **Cause:** the delete came before the commit, and the tests stopped it only after both or neither.
- **Rule:** proposed, "Delete last": commit, then delete, and test it by stopping at every line.
