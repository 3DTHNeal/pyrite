### Added

- **Your applications folder**, under Workspace and backup in Profile, tidies `applications/` so only drafts ready to send stay at the top. What you sent goes to `archive/`, and drafts still being written or blocked go to `in-progress/`. It lists everything it would do first.
- The draft of a job you passed on, or whose posting closed, and that you never sent waits in `to-delete/` for at least 14 days, then it's deleted. The job stays under Closed, and coming back before then brings the draft with it. A draft you wrote or edited, or that Pyrite can't tell it made, is archived instead, until you say it can go.
- Nothing moves until you've looked over the first list and pressed **Tidy now**. After that it tidies by itself after each board check and Claude run, and names the drafts it deleted. You can turn that off, or make the wait longer than 14 days.
- `pyrite tidy` says what a tidy would do, and `pyrite tidy --go` does it.
