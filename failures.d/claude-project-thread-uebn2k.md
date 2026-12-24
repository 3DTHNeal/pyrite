### 2026-12-23 a section importing another

- **Symptom:** `test_steps` failed the full run: `my_roles.py imports from sections.roles`.
- **Cause:** My roles needed what Roles you want reads from the run notes, and that reader sat in a section rather than in the core.
- **Rule:** Imports only run downward: what two sections share moves to the core (now `emphasis.py`) before the second uses it.

### 2026-12-23 a second writer of the same file

- **Symptom:** review round 1: a wording rule saved from Achievements landed inside My roles' last role, and went when that role was taken off.
- **Cause:** a section that must be last in `run-notes.md` was added, and only one of the two places that append to the file was changed.
- **Rule:** Find every writer of a file before changing its shape, and give them one way to add to it (now `runnotes.append()`).

### 2026-12-23 a second reading of what's excluded

- **Symptom:** review round 1: a line under a "Do not use" heading with a subheading of its own could be picked to lead a draft.
- **Cause:** the fact bank's excluded sections were read by a second rule, narrower than the assay's.
- **Rule:** Say it once: what a draft may claim is read with the assay's own `split_sections`, and a test holds each option to `claimable()`.

### 2026-12-23 state keyed by a name being edited

- **Symptom:** QA round 1: renaming a role lost the suggestions a Claude run had just paid for, and an unnamed role said a run was going.
- **Cause:** answers were kept under the role's name as typed, and "nothing running" was the empty name.
- **Rule:** Proposed: key what an async answer belongs to by the thing itself, never by a field the person can edit meanwhile.

### 2026-12-23 a stop between starting a process and holding it

- **Symptom:** CI on Ubuntu 3.11: `test_a_terminated_run_ends_the_claude_it_started` failed with "The stand-in Claude's child was left running."
- **Cause:** the signal came after Claude had started and before `Popen` returned, so the exception it raised skipped the code that ends the run.
- **Rule:** Proposed: a signal handler that raises must hold its exception while a child process is being started.
