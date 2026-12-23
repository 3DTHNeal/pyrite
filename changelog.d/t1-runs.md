### Added

- `pyrite run --estimate` says about how many Claude calls a daily run would make now, as **Run Claude now** does before it asks, and runs nothing. On a terminal, `pyrite run` says it before it starts.

### Changed

- A daily run that failed says so in one line at the top of its field report, such as "The run failed at 7:00 AM: Claude was overloaded. Nothing was lost.", with a next step that fits the cause: run it again later, sign in, or wait for your plan's limit to lift. The long detail is folded under it, and To do, the status line and `pyrite run` lead with the cause instead of repeating the paragraph.

- Your weekly limit on Claude calls is said where you're about to go past it. The question of a run on one job, such as **Interview prep**, says when it's past the limit or could pass it. While the limit holds, the field report, To do and the status line say about when it lifts ("until about Tue Dec 22") and where to raise it, and **Run Claude now** and **Tailor these now** read "(limit reached)" and say why when pressed, rather than asking a question. `pyrite doctor` has a line for the limits.

### Fixed

- A daily run that finds Claude Code signed out leaves a field report, with what it did before that, rather than leaving yesterday's at the top. An expired sign-in or a rejected key counts as signed out too, and the Claude calls check no longer points at signing in when Claude was overloaded.
- A blocked draft Claude had begun to rewrite when it failed goes back as it was, rather than staying half written.
- A rewrite of one draft and a run no longer write over each other. **Refresh resume**, **Refresh cover letter** and **Draft again** don't start on a blocked draft while the daily run or **Tailor these now** is going, and say so first, as **Edit** does. A run leaves alone a draft one of them is rewriting, and its report names it.
