### 2026-12-22 A failure put old files over a newer pass

- **Symptom:** round 1's adversarial review of #600 (#616): a daily run started while Refresh resume was going, the refresh passed, the run failed, and the job said ready over the old blocked resume.
- **Cause:** the restore wrote back what the run had read at its start without asking whether anything had changed since, and the guard between the two runs looked only one way.
- **Rule:** none covers it; proposed: **Hold before you read, look before you restore.** Whatever may write a file takes it before reading it, in one transaction every other writer asks, and a restore first checks that nothing newer is there.

### 2026-12-22 Page tests that read the code instead of running it

- **Symptom:** three of round 1's page fixes could be taken out and their tests still passed, 94 of 94 (#620).
- **Cause:** the tests looked for names in `app.js`, which stay there when the behaviour is gone.
- **Rule:** none covers it; proposed: **See the test fail.** A test of a page opens the page and acts, and is run once with the fix taken out.

### 2026-12-22 An undo test that passed before the undo landed

- **Symptom:** `test_detail_pane.ManyProspects.test_tick_pass_and_undo_the_lot` failed in the full suite and passed alone.
- **Cause:** it waited for rows to come back that hadn't left the page yet, so on a busy machine it read the database before Undo reached it.
- **Rule:** none covers it; proposed: **Wait for the change, not the state.** A test that waits for something to return first waits for it to go.
