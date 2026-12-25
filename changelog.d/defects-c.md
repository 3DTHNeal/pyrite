### Changed

- Backups are named in UTC, with a `Z` after the time, such as `pyrite-20261210-071500-000000Z.db`. Copies you have keep their names and can still be put back. An older Pyrite doesn't see the new ones, so update any second computer that shares your workspace or your second backup folder.
- The zip beside each backup in your second folder also has the warnings you allowed, your answers to gaps, the unsupported lines you reviewed and the earlier versions of your profile files, so they come back after a lost disk. If that folder is a synced one, they leave this computer with the rest.

### Fixed

- The day's backup is still made after a copy was dated ahead by a clock that was wrong, and Pyrite's own health names that copy. Moving to a time zone further west, or the clock going back in autumn, no longer makes an older backup look like the newest, and the copy you just made is always the one that goes to your second folder.
- With the clock behind, **Back up now** no longer deletes the copy it has just made.
- After **Put back**, a posting you add never gets the number of a job that was added since that backup, so it can't inherit the warnings you allowed on that job.
- The guide's [Uninstalling](docs/upkeep.md#uninstalling) now lists everything Pyrite keeps outside its own folder, with the second backup folder, the dashboard's key and your browser's copy, which it left out.
