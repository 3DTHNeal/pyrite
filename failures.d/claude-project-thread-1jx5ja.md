### 2026-12-19 MCP server died on a lone surrogate

- **Symptom:** adversarial review and QA: a request whose id or text held `\ud800` ended `pyrite mcp` with a UnicodeEncodeError, and no reply was sent.
- **Cause:** replies were encoded as UTF-8 with `ensure_ascii=False`, and `json.loads` accepts a lone surrogate that UTF-8 can't encode.
- **Rule:** Pre-review sweep: the sweep's "very long input" should include malformed Unicode for anything that echoes input back.

### 2026-12-19 Size limit set by guess, not measured

- **Symptom:** adversarial review: a 200,000-character draft took about 4 minutes in `check_draft`, against a comment saying the limit was far under that.
- **Cause:** the limit was chosen from typical sizes without timing the worst case; the assay's link reading grows with the square of the length.
- **Rule:** Measure a filter before keeping it, extended to limits: time the worst input at the limit before writing it down.

### 2026-12-19 A test that passed with the guard removed

- **Symptom:** adversarial review: the test that a tool's print never reaches the protocol stream still passed with the stdout redirect turned off.
- **Cause:** the test caught the print in a stream of its own rather than the one replies are written to.
- **Rule:** proposed, "Break it to prove it": a test of a guard is run once with the guard removed, and must fail.

### 2026-12-19 Setup command in the docs didn't run

- **Symptom:** QA: `claude mcp add -e PYRITE_HOME=… pyrite -- …`, as docs/agents.md had it, failed with "Invalid environment variable format".
- **Cause:** the command was written from memory of another tool's flags and never run.
- **Rule:** Generated figures, extended to commands: a command a page tells someone to run is one that was run.

### 2026-12-19 Health command test failed once the calendar moved on

- **Symptom:** CI on PR 545, test (ubuntu-latest, 3.11): `test_health.Command.test_the_real_command_keeps_incidents_and_exits_two_for_a_failure` found a "pan" incident where it expected "disk". The same test passed on main on Dec 16 and fails on main now.
- **Cause:** the test recorded runs as of a fixed NOON, while `pyrite health` judged them against the real clock, so three days later the pan read as overdue.
- **Rule:** Injected clock: the test now passes NOON to the report the command makes.

### 2026-12-19 A test pinned to one Python's JSON depth limit

- **Symptom:** CI test (ubuntu-latest, 3.14): the deep-nesting test got -32600 where it expected -32700.
- **Cause:** Python 3.14's json reads 100,000 nested lists that 3.13 refuses, so the message arrives as a batch instead of a parse error; both are correct.
- **Rule:** proposed, "Run the matrix before review": a test of parser or platform limits runs on every Python version CI runs before it's pushed.
