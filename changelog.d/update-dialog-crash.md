### Added

- **Restart to update** appears at the top of the dashboard when Pyrite's code folder has changed since the dashboard started, such as after a `git pull`, and its **Restart** starts the dashboard again on that code. A running dashboard keeps the code it started with while its pages come from the folder, so until it restarts some of them may not work. It reads only the folder, so it shows with `check_updates = false` too.

### Fixed

- **Update available** no longer stays up for an update that something else has already made, only to say Pyrite is up to date once you open it. It offers the restart that runs the new code instead.
- When the dashboard doesn't answer while the Update dialog checks again, the dialog keeps its update button off and offers **Check again**, rather than a button that can't work.
