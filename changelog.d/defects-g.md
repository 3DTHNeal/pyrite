### Added

- What goes wrong in the dashboard, or in a run it starts, is kept in one small log, `~/.config/pyrite/errors.log`, with the error's type and its place in the code. The dashboard's message names it, and so does `pyrite doctor`. It never holds the dashboard's key or anything from a posting, your mail or your profile, stays under 200 KB and goes in no backup. The message used to name a window that wasn't there (#789).

### Changed

- Once you've sent an application, a change that lets drafts say more asks for a code even with some of Profile's required sections still unset. Setup's progress still shows, and setting up a new workspace still needs no code (#788).

### Fixed

- A run you've just set up under **Settings › Daily run**, or moved to another time, is no longer called overdue for a time that had passed before you set it. It's judged from its next time, and a run that never starts goes overdue then (#784).
- On a Mac or Linux, a scheduled run turned off outside Pyrite shows as turned off, as on Windows, and sends no notification that it's overdue (#821).
- A run noted while the computer's clock was ahead no longer counts as going until that day comes, which held up updates and new drafts. A clock put back while research on the web or `pyrite discover` runs no longer makes it look stopped, so neither is started twice, and no research is paid for twice (#906).
- When Claude Code can't be started, it's tried once more after a few seconds before the day's run ends. A Claude that answered, or failed, isn't asked again for it (#906).
- A scheduled run that's turned off and has never run says it hasn't run yet, where `pyrite health` said "Last ran never."
- The health warning about a run that has gone quiet says that restarting the computer ends it too, and no longer names Autofill, which has no process Pyrite could name (#915).
- `pyrite open` starts the dashboard again on the workspace in use when the one that's up has another open. With a run going there, it says so and stops nothing. **Make your workspace** makes nothing once a workspace has been named, as by `pyrite init` in a terminal (#823).
- The timeline no longer says a draft is back as it was when one of its files, open in another program, couldn't be put back (#850).
- `pyrite answers` shows what blocked each answer, and says so where Claude gave none (#850).
- The notification about jobs closing soon goes by the same closing day as the dashboard when a board has moved it.
