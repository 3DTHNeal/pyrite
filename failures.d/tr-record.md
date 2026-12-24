### 2026-12-24 one command's guards never reached its twin

- **Symptom:** the systems review found `pyrite worksearch export` writing over any file, the fact bank included, while `pyrite export` refused (#807).
- **Cause:** the checks were written inside the second command instead of somewhere both could call.
- **Rule:** Say it once. It names names, colours and constants, and could name guards too: a check on where something may be written belongs in one function.
