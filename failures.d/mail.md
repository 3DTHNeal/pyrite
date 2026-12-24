### 2026-12-24 rejections read as receipts

- **Symptom:** of 28 rejections in common wording, the mail rules dropped 14 as receipts and called 9 responses (#752).
- **Cause:** the rules were a list of phrases with "receipt" and "response" as what was left over, and were never held to a table of whole mails with both sides in it.
- **Rule:** "Phrase family, not phrase", and proposed, "The leftover is unsettled": a heuristic that hides or labels something needs evidence for it, and says it can't tell otherwise.
