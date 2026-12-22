### 2026-12-22 A refusal was marked as an offer

- **Symptom:** review of #598 found "We will not be able to sponsor visas for this role" marked **Says it sponsors**, and 8 more of 24 refusals (#613).
- **Cause:** the family's table had refusals only right beside the verb, so the pattern's lookbehinds covered those and no others.
- **Rule:** Phrase family, not phrase. For a flag that is good news, its "must not" half needs the no before, after and far from the verb, a condition, a question and a sentence that says both; a lookbehind can't hold those, so the sentence is read instead.
