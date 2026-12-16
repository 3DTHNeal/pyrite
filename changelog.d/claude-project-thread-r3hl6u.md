### Added

- **Pyrite checks its own health.** Eight checks say whether the scheduled pan and daily run are running on time, whether calls to Claude and the job boards work, whether mail is being read, and whether backups, disk space and the database are sound. A check that warns or fails shows in the dashboard's status pop-up, and each problem is kept as an incident from when it starts until it's fixed. See "Pyrite's own health" in docs/upkeep.md.
- **An alert when Pyrite needs a look**, once when a check first fails and once when it's fixed, naming only the part of Pyrite. The dashboard checks every 15 minutes, and each pan and daily run checks as it ends. **Settings › Notifications › When Pyrite itself needs a look** turns it off.
- **`pyrite health`** prints the checks and exits 0, 1, 2 or 3 for all well, a warning, a failure or couldn't check, so a monitor outside Pyrite can run it. `--deep` adds SQLite's quick check, `--history` lists the latest incidents.
