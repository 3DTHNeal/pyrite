### Fixed

- Pyrite won't open a database that a newer version has already updated, as when two copies of Pyrite share a workspace, and says how to update or go back. When an update landed while the dashboard was open, it says to press **Restart to update**. Before, an older copy opened it without a word and could misread it.
- An update to the database happens all at once or not at all, so one that's cut short leaves your data as it was.
