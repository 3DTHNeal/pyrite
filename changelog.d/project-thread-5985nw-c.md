### Added

- **Stop** ends a board check, a Claude run or a tailoring batch once the step it's on is done. It's beside the run's progress in the status pop-up, on Being tailored and on To do's Judge item. The run says that you stopped it and what waits for the next one, no draft is left half written, and it isn't counted as a failure. A board check you stop closes no job and calls no board it didn't get to failing (#790).

### Changed

- The status line counts a run that may be stuck as a problem, also while a board check or Claude run shows there as going (#915).
- **Update available** lists what's new in words written for you, under Added, Changed and Fixed, in place of what each commit says. It shows 20, and the rest when you ask (#803).
- While Claude rewrites a draft, its panel says that the rewrite ends by itself, and how long Claude gets for it (#790).

### Fixed

- When Pyrite doesn't answer, a save says that it may not be saved and to look again once Pyrite is back, wherever you press it. Most buttons said "Failed to fetch" (#938).
- The time your computer slept no longer counts toward calling a run stuck, and each run on one job gets a second look of its own before it's named (#915).
- An update that went on without a package it couldn't install says so under the status line, with the command to run, until the dashboard starts with it. After an automatic update nothing on the page did (#938).
- On Windows, a scheduled run that ends before it can open your database leaves its error in `~/.config/pyrite/errors.log`. No task has to be set up again (#789).
- On Windows, `pyrite open` and `pyrite stop` work when Pyrite's folder has a letter such as ü in its path (#789).
