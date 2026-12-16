# Failure log

Each branch logs the failures a rule could have prevented in `failures.d/<branch>.md`, in the shape `.claude/skills/domain/SKILL.md` gives under "Logging a failure". A file per branch keeps pull requests from conflicting, as changelog notes do.

A weekly review reads these files in every project and the week's fix commits, and proposes changes to the domain skill's failure rules in a pull request to the shared template. Entries stay here as the record; the review reads only those newer than its last run.
