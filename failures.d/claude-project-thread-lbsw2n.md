### 2026-12-24 An edit kept across views was refused and then taken for none

- **Symptom:** adversarial review of the sub menu change: an edit in a Profile section, kept while something was saved on Settings, was refused on the way back, and the footer offered Continue as if there were nothing to lose.
- **Cause:** a section drawn again took its restored edits as how it opened, so a refusal of them didn't count as unsaved.
- **Rule:** Pre-review sweep: drive a save in the real surface after a change to what leaving a page does.

### 2026-12-24 Notes beside a form squeezed it next to a pinned panel

- **Symptom:** adversarial review measured a form 186 pixels wide at a 1600 pixel window with a job's panel pinned.
- **Cause:** the rule that puts the notes under the form read the window's width, not the section's.
- **Rule:** proposed: **Measure the box, not the window.** A layout that shares the window with a panel decides by its own width, with a container query.
