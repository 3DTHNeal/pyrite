### 2026-12-23 A check that was made kinder and let false lines by

- **Symptom:** a review comparing verdicts with main found "Cut customer wait from 42 seconds to 9 seconds" (#718) and a win said beside a bronze medal (#719) passing with no warning. Both were warned about before.
- **Cause:** the changes that stopped a warning on true lines were measured on the corpus, which holds few false lines of that kind, and not on false lines written beside each true one.
- **Rule:** Measure a filter before keeping it. Proposed addition: for a fact check, the matches it loses are measured on false lines too, against main, not only on the corpus.
