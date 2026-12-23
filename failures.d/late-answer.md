### 2026-12-23 an answer that came late opened a panel already closed

- **Symptom:** on main, a browser test found the address at `#job-11` instead of `#pipeline`, once in many runs. Closing a job's panel before its data came let the answer open it again.
- **Cause:** `openJob` drew whatever came back, without asking whether the panel was still wanted, and the tests only closed panels that had loaded.
- **Rule:** proposed, "Late answers are dropped": code that waits for an answer checks that it's still wanted before it draws, and a test holds the answer back.
