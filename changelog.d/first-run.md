### Added

- **Help** in the dashboard's rail shows the guide in `docs/`, from the code that's running, so it works offline and matches that code. Each "docs/…" the dashboard names is a link to its page and heading, and the version, commit and latest release's changes are at its foot.
- **?** lists the dashboard's keys, and **Go to** offers them as **Keys**.
- **Start from the resume you have** reads a `.docx`, PDF or `.txt` resume from the dashboard, at the top of setup and on Work history and Master resume while they're empty. It shows what it read, the lines to check and each file's diff, then saves Master resume and fills in an empty Contact line and Timeline as `import-resume --save` does, with the contact line in the cover letter too, as one save kept in History. The file isn't kept, and no achievements are written into `facts.md`.

### Changed

- The README says what Pyrite needs first, in one table, and how to get it with git. A copy downloaded as a ZIP can't update, and now the dashboard says so, with what to do: at the foot of Help, which also says when the update check is off or this is the newest Pyrite, and in the Profile tab's Tools check, under Updates.
- **Needs you** and the To do list speak to someone using the dashboard: each finding names the section that fixes it, such as Roles you want or Companies to watch, rather than a table in `search.toml` or a command. `pyrite doctor` still names the files.
- **Where you'll work** offers the town in your contact line, as a place or as home with the towns around it, while onsite jobs there aren't kept.
- **Skills you'd like to use**, in Roles you want, takes skills in plain words, as titles and places are. Each is worth 8 points to a posting that names it, and Being tailored points there when a job is under the score a draft needs.
- **Setup done** lists what makes Pyrite run by itself, the morning runs, reply detection and a backup, each with whether it's done and a button to where it's set. An empty To do in a new search says what happens next rather than "Nothing needs you right now".
- A new page of the guide, [Your first week](docs/first-week.md), goes from the first board check to the first application you send.
