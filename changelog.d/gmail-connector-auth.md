### Fixed

- When the Gmail connector's sign-in runs out after Claude Code has started, the mail check now says the connector needs signing in again and where to reconnect it. It used to say Claude "didn't hand back a usable list", with the real reason buried in Claude's own words. Such a check never counts as a good one now, even when Claude answers with an empty list, so it can't move the next check's start date past mail it never read.
