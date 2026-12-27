### 2026-12-26 A verdict kept off a ready draft was lost when the refused text stayed

- **Symptom:** review found a draft whose rewrite the check had blocked shown as ready, with the earlier pass, after its `resume.md` was changed in a text editor during the next try. While that try ran, the panel showed the blocked text as the ready draft.
- **Cause:** keeping a blocked try's verdict off the job assumed every run ends by passing or by putting the earlier draft back, but a run that finds your change does neither, and what shows the draft went on reading the folder.
- **Rule:** proposed: a change that stops recording something lists every way the work can end, and every reader of what's no longer recorded, each with a test.
