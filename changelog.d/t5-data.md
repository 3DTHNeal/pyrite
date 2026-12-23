### Added

- A second folder's newest zip with your fact bank in it is never deleted, nor the newest with what you sent for each job. When a file, a folder, `profile/facts.md` or what you sent is missing from the zip, the **Workspace and backup** section says so and gives the day of the last whole one, and Pyrite's own health warns after two weeks without one.
- `pyrite export` never writes over a file that's there, or into your workspace's own folders.
- When an updated Pyrite has to change its database, it first copies it into `data/backups/`, so there's always one to go back to. If the copy can't be made, the database is left as it is and Pyrite says why.

### Fixed

- The **Work search** spreadsheet, like the one of your applications, can't run an employer's text as a formula where a spreadsheet splits the file at semicolons.
