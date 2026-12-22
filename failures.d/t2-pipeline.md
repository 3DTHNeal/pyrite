### 2026-12-22 A page test read the state before it was in

- **Symptom:** `test_help`'s test of Go to failed once in a loaded run with "Cannot read properties of null (reading 'funnel')", and passed alone.
- **Cause:** it called a function that reads `state` as soon as Help had drawn, and Help draws without waiting for the state.
- **Rule:** none covers it; proposed: **Wait for what you read.** A page test waits for the thing its next line uses, not for something else that usually comes later.
