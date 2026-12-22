### Changed

- A daily run that failed says so in one line at the top of its field report, such as "The run failed at 7:00 AM: Claude was overloaded. Nothing was lost.", with a next step that fits the cause: run it again later, sign in, or wait for your plan's limit to lift. The long detail is folded under it, and To do, the status line and `pyrite run` lead with the cause instead of repeating the paragraph.

### Fixed

- A daily run that finds Claude Code signed out leaves a field report, with what it did before that, rather than leaving yesterday's at the top. An expired sign-in or a rejected key counts as signed out too, and the Claude calls check no longer points at signing in when Claude was overloaded.
- A blocked draft Claude had begun to rewrite when it failed goes back as it was, rather than staying half written.
- **Refresh resume**, **Refresh cover letter** and **Draft again** no longer start on a blocked draft while the daily run or **Tailor these now** is going, when the two could write over each other. They say so first, as **Edit** does.
