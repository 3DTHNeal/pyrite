### Added

- **Help** in the dashboard's rail shows the guide in `docs/`, from the code that's running, so it works offline and matches that code. Each "docs/…" the dashboard names is a link to its page and heading, and the version, commit and latest release's changes are at its foot.
- **?** lists the dashboard's keys, and **Go to** offers them as **Keys**.
- **Start from the resume you have** reads a `.docx`, PDF or `.txt` resume from the dashboard, at the top of setup and on Work history and Master resume while they're empty. It shows what it read, the lines to check and each file's diff, then saves Master resume and fills in an empty Contact line and Timeline as `import-resume --save` does, as one save kept in History. The file isn't kept, and no achievements are written into `facts.md`.
