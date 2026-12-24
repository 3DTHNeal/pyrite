### 2026-12-24 rejections read as receipts

- **Symptom:** of 28 rejections in common wording, the mail rules dropped 14 as receipts and called 9 responses (#752).
- **Cause:** the rules were a list of phrases with "receipt" and "response" as what was left over, and were never held to a table of whole mails with both sides in it.
- **Rule:** "Phrase family, not phrase", and proposed, "The leftover is unsettled": a heuristic that hides or labels something needs evidence for it, and says it can't tell otherwise.

### 2026-12-24 mail left for the next check was never read

- **Symptom:** the review of #776 found that matches past the newest 40 were lost once they were 14 days old: 16 of 56 with checks on days 0, 7 and 8. The tests passed.
- **Cause:** the change made one check's leftovers depend on the next check's search, and the tests' fake mailbox ignored the search's dates and ran every check on one day.
- **Rule:** proposed, "A fake refuses what the real one would": a stand-in for a server honours each argument the code sends it, and work left for later is tested over the days it may take.

### 2026-12-24 invitations read as rejections

- **Symptom:** the review of #752 wrote 18 invitations that brush against a rejection's words. The widened rules called 13 of them rejections, where the old ones called 6.
- **Cause:** the table had 28 rejections and five answers that share their words, so the widening was measured by what it gained and hardly by what it wrongly took.
- **Rule:** "Measure a filter before keeping it": each rule that's widened needs as many cases on the other side.
