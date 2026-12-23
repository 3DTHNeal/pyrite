### Added

- **Edit time** on an interview round moves it to another day or time and keeps its notes. The timeline says from when to when.

### Fixed

- A job's open panel follows its draft: when a check that ran by itself blocks it, the panel says so within a minute, and keeps what you're typing. It went on saying **Ready to send**.
- **I applied** records nothing when the draft was blocked, or its check found something new, after the page showed it to you. It says so and shows you the new verdict.
- If `sent/` already holds a copy that isn't the draft, as after you put an older database back, or after a crash, **I applied** asks which you sent. It kept the older copy as what you sent, and said nothing. The one that gives way goes into `sent-set-aside-<date>/`, and the timeline says so. `pyrite status <id> applied` and `pyrite sent <id>` take `--keep draft` or `--keep sent`. What's kept is one or the other, never some of each.
- A sent job says when `sent/` isn't the copy that was recorded, and puts the recorded files back if they're still in its folder.
- `pyrite sent <id>` no longer records a folder that changed after you applied as what you sent.
- **Check again** treats a draft with an old `sent/` in its folder as a draft, not as the record of an application.
- If the database was busy or the disk full just as a check ended, that draft said it was being checked until the dashboard restarted. It's let go at the next look.
- A run that finds `search.toml` can't be read is recorded as failed, with why, so the next run starts. It left itself going for most of an hour. The same goes for one killed as it starts from a terminal or a schedule.
- **Remove** on an interview round offers **Undo**, which brings back the round, your notes on it, its place in the work search record and the next step. One press used to delete the notes for good.
- **Activity** shows the time of each entry on a day with more than one, so a run's tries don't read as part of a later rewrite.
