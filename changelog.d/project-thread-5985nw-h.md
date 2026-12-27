### Changed

- **It was one application**, on a posting recorded twice, always keeps the job that's still open, even when the closed one had an answer. The one kept takes the day of the other's first reply, so your reply rate doesn't lose it, and **Undo** puts it back (#942).
- **I applied** asks which day you sent it when Pyrite already kept a copy that's this draft: the day that copy was made, today, or another. It recorded the copy's day before, also for one you sent today (#734).

- The setup window and **Finish setup** open with what Pyrite does for you, and Prospects says what **Tailor** and **Pass** do (#730, #733).
- **Companies to watch**, opened from a company's page, has the company's name and its job board's address filled in, where one of its postings gives it (#827).
- On **Companies**, your browser's Back goes to the company you had open before, rather than straight out (#742).
- [The assay](docs/assay.md), the guide's page on the fact check, is short sections with one rule to a line, and lists the title claims the check still reads wrongly, so you know what to look for in a draft (#735, #478, #479, #480, #481, #483).

### Added

- When the zip in your second folder is missing what you sent for a job, **It's meant to be gone** in **Workspace and backup** settles it for that folder, for one you deleted on purpose. The last zip that has it stays (#734).
- `pyrite status` takes `--on YYYY-MM-DD`, for an application, a reply or a close you record late. It dated each today (#938).

### Fixed

- With Claude Code pointed at another service, such as Amazon Bedrock or a gateway of your own, each Claude button names that service. It said "Sends to Anthropic".
- On a phone, what a preferred city matches and its **Remove** are in reach, under its name, rather than off the side of the table (#841).
- After a lost disk, a new job no longer has a warning allowed that you allowed for another job which had its number (#938).
