### 2026-12-24 A finding per match quoted its whole line each time

- **Symptom:** the first cut of #840 took quadratic time on a long line of wins. A new row in the module's long-line table showed it.
- **Cause:** a sentence that used to give one finding now gives one for each thing won, and each built its quotation from the whole sentence.
- **Rule:** Read near, not back: it holds for what a message quotes too, so build it once a line.
