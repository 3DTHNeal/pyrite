### 2026-12-23 A test gave its own server 5 seconds on a busy machine

- **Symptom:** `test_generic.Dashboard487.test_a_lean_must_be_text` timed out once on CI's Windows cell, with four test processes at a time. It takes 0.04 s here, and passed on the commit before.
- **Cause:** the request waited 5 seconds for a server in the same process, whose first request makes a database on a slow, shared disk.
- **Rule:** a wait that only stops a test hanging is 30 seconds or more. A short one is for a test about time.
