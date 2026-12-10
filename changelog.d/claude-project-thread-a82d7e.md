### Added

- Reply detection reads mail that isn't Gmail. With no folder named, IMAP reads the inbox and the folder the server marks as the archive, `IMAP_FOLDER` can name several folders, and Settings › Mail shows the server and folders in use. `docs/mail.md` has the settings for iCloud, Fastmail and Yahoo, and says Outlook.com can't be read.
- Notifications for when the dashboard is closed, each off until turned on under Settings › Dashboard: when a run finishes or fails, with how many drafts are ready and blocked; when mail looks like a reply or a scam; and when a job you're working on closes within two days. Each says how many, never which employer.
- Settings › Daily run sets up, moves and removes the pan and the daily run on a Mac, as launchd agents, and on Linux, as systemd user timers, as it does in Task Scheduler on Windows. A crontab line or unit made by hand that does the same is named and left alone.
- On a Mac, LibreOffice is found inside its app, where its installer puts it, so PDFs no longer need `soffice` on PATH. The Mac and Linux launchers say LibreOffice is needed, and how to get it, before setting up.
- **Stop the dashboard** in the Profile tab's Workspace and backup section, and `pyrite stop`, end the dashboard without hunting for its process.
- **Put back** beside each backup makes it the database again, after copying the database as it is, and restarts the dashboard. `pyrite backup` and `pyrite restore` do the same in a terminal. The pan makes a backup once a day, kept apart from yours so it never pushes one out.
- A guide page, Looking after Pyrite, on stopping, starting at sign-in, backups, moving to another computer, taking your data out, uninstalling, and what to do when a run didn't happen.
