### 2026-12-24 An edit kept across views was refused and then taken for none

- **Symptom:** adversarial review of the sub menu change: an edit in a Profile section, kept while something was saved on Settings, was refused on the way back, and the footer offered Continue as if there were nothing to lose.
- **Cause:** a section drawn again took its restored edits as how it opened, so a refusal of them didn't count as unsaved.
- **Rule:** Pre-review sweep: drive a save in the real surface after a change to what leaving a page does.

### 2026-12-24 Notes beside a form squeezed it next to a pinned panel

- **Symptom:** adversarial review measured a form 186 pixels wide at a 1600 pixel window with a job's panel pinned.
- **Cause:** the rule that puts the notes under the form read the window's width, not the section's.
- **Rule:** proposed: **Measure the box, not the window.** A layout that shares the window with a panel decides by its own width, with a container query.

### 2026-12-24 The footer said two things for one press

- **Symptom:** `test_profile_said` failed in CI: a screen reader heard "Unsaved changes" and then "1 unsaved change" after one Keep.
- **Cause:** the new words for an edit not saved were put in a live region while the count was still being worked out, and the pull request was opened before the full run had reached that test.
- **Rule:** Pre-review sweep: finish the full run before opening a pull request, and run the live region tests after a change to what a footer says.

### 2026-12-24 A test of a title's lines passed only on fonts as narrow as the ones here

- **Symptom:** `test_prospects_narrow` failed on one of four CI runners: a title meant to take two lines took three there.
- **Cause:** the test counted on how wide a font draws 32 letters.
- **Rule:** proposed: **Hold a layout test to what no font changes.** Two words can't take three lines, and a measured line count can be asserted beside what follows from it.

### 2026-12-24 Main went red over tests that time the computer

- **Symptom:** three of main's runs failed on one job each: `test_flags` took "1.0 not less than 1.0" seconds, `test_town_alone` 45 milliseconds against 39, and `test_areas` downloaded a list twice. Each passed by itself.
- **Cause:** the first two held a read to seconds, or to a few milliseconds of ordinary time, on a runner doing other work. The third was in the code: a kept list was known by its time alone, and Windows gave two writes a moment apart the same one.
- **Rule:** proposed: **Time the growth, not the seconds.** A test that something is read quickly compares the processor time of two sizes (`support.assert_linear`) and is itself tried on a quadratic function. And what a cache knows a file by includes its size.

### 2026-12-24 The first fix of Hide places hid postings the old one kept

- **Symptom:** adversarial review: with the first fix, "Texas" hid "Austin, TX / Remote" and "Austin, TX and Denver, CO".
- **Cause:** a part of a place that no state was read from was dropped, so what was left looked like all of it.
- **Rule:** proposed: **What isn't read is said, not dropped.** A filter that hides counts a part it can't read as a reason to keep, and its tests list the ways that part is written.

### 2026-12-24 Typed text was dropped in seven places, each by a form that kept its own

- **Symptom:** a review and then a sweep: the achievement builder, a pasted company, two boxes that add to a list, Interview me, a posting's Edit form and both Work search forms lost what was typed on a redraw, a restart or a save.
- **Cause:** the page already had ways to keep text (`keepDraft`, `keepForm`, `profileAdder`), and each of these forms was written without one, which nothing checked.
- **Rule:** proposed: **Typed text has an owner.** A box you type in is kept or counted as unsaved by the shared helper, and a test types in it, draws the page again and looks for the text.

### 2026-12-24 A save dropped the edit made while it was on its way

- **Symptom:** the product owner's cycle: text typed in a Profile section between pressing Save and the answer was gone.
- **Cause:** the answer draws the section again from the files, and only the button was off meanwhile.
- **Rule:** proposed: **What an answer will replace takes no edits until it's in.** Test each save with a slow answer.

### 2026-12-24 A test split a file on Unix line endings and failed on Windows

- **Symptom:** seven tests of typed text failed in CI on Windows only, each before it reached the page.
- **Cause:** the set-up looked for a heading and a bare newline, and a Windows checkout writes the example with its own line endings.
- **Rule:** proposed: **Run new tests once on the example with Windows line endings.** It takes a minute in a spare worktree, and a red job takes twenty.
