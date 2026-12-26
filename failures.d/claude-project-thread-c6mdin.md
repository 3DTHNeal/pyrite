### 2026-12-26 A silenced alert hid a different failure

- **Symptom:** while Claude was signed out, a scheduled run that failed for another reason sent no notification of its own.
- **Cause:** the code that keeps two notifications from saying the same thing asked whether Claude was signed out, not whether this run had failed for that.
- **Rule:** silence an alert only for the cause the other alert named, and only once that one was really sent.

### 2026-12-26 A finished program looked as if it were still waiting

- **Symptom:** the sign-in had been approved and the page went on saying to approve it.
- **Cause:** the wait read the program's output to its end, and a browser it had opened still held that output open.
- **Rule:** to learn whether a program has ended, ask for its process, not its output. Send the output of one that opens other programs to a file.

### 2026-12-26 A test passed only where Claude Code was installed

- **Symptom:** the full suite passed here, and CI, which has no Claude Code, failed on a signed-out run's next step.
- **Cause:** the test asked the computer's own Claude Code, and with none the page blamed an API key.
- **Rule:** a test whose words depend on an installed program stands in for it, both there and missing. Run the modules that touch it once with it off PATH before a push.
