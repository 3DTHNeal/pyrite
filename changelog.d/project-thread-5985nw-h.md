### Changed

- **It was one application**, on a posting recorded twice, always keeps the job that's still open, even when the closed one had an answer. The one kept takes the day of the other's first reply, so your reply rate doesn't lose it, and **Undo** puts it back (#942).
- **I applied** asks which day you sent it when Pyrite already kept a copy that's this draft: the day that copy was made, today, or another. It recorded the copy's day before, also for one you sent today (#734).

### Added

- When the zip in your second folder is missing what you sent for a job, **It's meant to be gone** in **Workspace and backup** settles it for that folder, for one you deleted on purpose. The last zip that has it stays (#734).
- `pyrite status` takes `--on YYYY-MM-DD`, for an application, a reply or a close you record late. It dated each today (#938).

### Fixed

- With Claude Code pointed at another service, such as Amazon Bedrock or a gateway of your own, each Claude button names that service. It said "Sends to Anthropic".
- After a lost disk, a new job no longer has a warning allowed that you allowed for another job which had its number (#938).
