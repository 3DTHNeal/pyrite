### 2026-12-26 A silenced alert hid a different failure

- **Symptom:** while Claude was signed out, a scheduled run that failed for another reason sent no notification of its own.
- **Cause:** the code that keeps two notifications from saying the same thing asked whether Claude was signed out, not whether this run had failed for that.
- **Rule:** silence an alert only for the cause the other alert named, and only once that one was really sent.

### 2026-12-26 A finished program looked as if it were still waiting

- **Symptom:** the sign-in had been approved and the page went on saying to approve it.
- **Cause:** the wait read the program's output to its end, and a browser it had opened still held that output open.
- **Rule:** to learn whether a program has ended, ask for its process, not its output. Send the output of one that opens other programs to a file.
