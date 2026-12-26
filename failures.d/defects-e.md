### 2026-12-25 one unreadable file, read by each page in its own way

- **Symptom:** a single byte that wasn't UTF-8 in `facts.md` took down To do and every job page with a blocked or ready draft, after several readers of the same file had been mended one at a time.
- **Cause:** each fix covered the reader that was reported. No test opened every page, for a job at every stage, with each file damaged, so the readers behind a ready draft and a stretch were found only by one that did.
- **Rule:** proposed: a fix for a file that can't be read is tested by damaging each such file in turn and opening every page, with a job at every stage, not by calling the reader that failed.
