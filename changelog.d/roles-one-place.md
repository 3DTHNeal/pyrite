### Changed

- **My roles** is the one place that edits what drafts lead with. The box **What drafts lead with** has moved there from **Advanced** on **Roles you want**, onto each role type's card. It saves to the same line of `run-notes.md`, and what you wrote is as it was. **Roles you want** and **Generic resume** link to it.
- The first line of **Roles you want** says it decides which postings are kept, and that of **My roles** says it only steers drafts.

### Added

- A job's panel names the **My roles** entry its resume was written with. It says nothing where that isn't known, as for a resume written before this update.

### Fixed

- Renaming a role type keeps its picks for the jobs already drafted under the old name, where a rewrite of one got none unless the role had title words. A role type renamed before this update isn't known by its old name. To add it, write `renamed_from = ["Its old name"]` under its `[[track]]` in `search.toml`.
- Renaming a role type, or taking it off, does the same to its line under **Emphasis by track** in `run-notes.md` when the line's name is written in another case. The line was left behind, unseen. A rename to a name that has a line there already is refused, where one of the two went unread.
