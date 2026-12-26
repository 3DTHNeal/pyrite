### Changed

- **Update available** says what an update changes in your workspace: your database brought up to date, your prospects scored again, or your ready drafts checked again. It said your workspace isn't touched for every update (#803).

### Fixed

- A bad update no longer leaves Pyrite down. **Update and restart**, and an automatic update, first try the new code beside the one you run: it brings a copy of your database up to date and starts a dashboard on it. When that fails, nothing has changed, Pyrite carries on, and the dialog says why. This starts with the update after the one that brings it (#795).
- When an update needs other packages and they can't be installed, the update is called off and the packages you had are put back. It went on without them, and Pyrite might not have started.
