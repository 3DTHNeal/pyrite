### Added

- **My roles**, a new Profile section, sets what drafts prioritize from your background for each kind of role: a degree, a project, a whole section of your facts or a single one. A role of your own, such as product management, takes a job by words in its title, whatever role type Pyrite filed it under ([My roles](docs/profile.md#my-roles)).
- **Suggest picks** on My roles has Claude choose from your fact bank for a role, with a reason for each. Nothing is kept until you take it and save.

### Fixed

- **Emphasis by track** in `run-notes.md` is read when it's a heading of its own, not only a bullet, so Roles you want shows what you wrote there and a generic resume can lean towards it.
- A draft is told which line under **Emphasis by track** is its job's, which it used to guess.
- Stopping Pyrite in the moment it starts a Claude run, as a signal from systemd or launchd can, no longer leaves that run going alone.
