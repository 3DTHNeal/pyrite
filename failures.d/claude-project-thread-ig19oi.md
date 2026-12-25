### 2026-12-24 One gap's answer was read as another's, then removed with it

- **Symptom:** the review of gap sizes sized "Zig" and saw "Haskell" sized with it, since a third application's "Zig and Haskell" shares words with both. Sizing Haskell then deleted Zig's note from facts.md.
- **Cause:** answers are matched by words so a new wording keeps its answer, and nothing said that an answer given to a gap still listed is only that one's. It hid a question before; once answers replaced one another, it lost data.
- **Rule:** When a loose match starts to write or delete, not only read, test it with two records that both match.

### 2026-12-24 The page said Saved and an answer was dropped

- **Symptom:** with a gap renamed by a run while the page was open, or two gaps of one name, Save said Saved, left a note in facts.md and recorded nothing.
- **Cause:** record() keeps only what the file holds and skipped the rest without a word, and notes were keyed by a label two gaps could share.
- **Rule:** A save refuses whole or keeps everything. Nothing on the way may skip an entry without saying so.

### 2026-12-24 A fact joined from two sentences passed as your own words

- **Symptom:** "We had 40 warehouse robots on the floor. I tested 3 of them." gave the proposal "Tested 40 warehouse robots", unmarked. A new section's title wasn't checked at all, though the assay reads headings as facts.
- **Cause:** each quote was checked for being there, and the fact against all the quotes together, never against one thing said.
- **Rule:** Trace every word that could reach the assay's sources, headings included, and test a rail with true words put together falsely.

### 2026-12-24 A box cut what was pasted without saying so

- **Symptom:** QA pasted 4,500 characters into the chat and 4,000 were kept.
- **Cause:** maxlength drops the rest in silence, where the server's own check says how long it can be.
- **Rule:** No maxlength on a box for a person's own words: take it all and say when it's too long.

### 2026-12-24 A wish was taken for a deed

- **Symptom:** in a review, someone told the gaps chat "I wish I had run X" and it gave the fact "Ran X", unmarked, which Accept all would take.
- **Cause:** the check looked for words that deny, and anything it had no word for counted as done.
- **Rule:** Where a wrong yes does harm, ask what shows a thing was done, not only what shows it wasn't, and test it with wordings the patterns weren't written from. Patterns that passed 506 wordings of their own let 44 of 122 new ones through, so the step that matters stays the person's.
