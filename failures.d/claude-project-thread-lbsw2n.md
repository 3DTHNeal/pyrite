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
