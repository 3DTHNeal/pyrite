### Changed

- Ready drafts show as changed until they're checked again, because the assay's rules version moved to 4.
- A job you were tailoring, or one that needs a fix, goes back to where it was when its posting returns after a board left it out, instead of becoming a new prospect again. A job still listed on another board you watch is no longer closed when one board drops it, and a job you closed yourself stays closed if it's posted again.
- While an offer you accepted stands, another offer can't be accepted: reopen the first one before taking another.
- The copies Pyrite makes itself, before **Put back** and before a pan's rescore, are kept apart from yours, and putting back a copy never deletes it.
- An empty run notes file on To do now opens Roles you want. Once setup is done, To do shows what happens next under any setup items still listed.
- PDFs from LibreOffice now build while LibreOffice is open, and two builds at once no longer get in each other's way.

### Fixed

- Downloading a calendar file for a job whose company or title has accented letters no longer hangs the dashboard.
- **Back up now** and the daily backup refuse a damaged database instead of copying it and deleting your good copies, and unfinished copies left by a stopped backup are cleared.
- **Put back** on a busy database says to try again instead of moving a healthy one aside, and a write made while it waits is no longer lost.
- Removing a job you added no longer hides a later outreach from the work search record.
- The daily run and **Tailor these now** name the postings and drafts Claude failed on, with the first error, and put each failure on the job's timeline. A run where every Claude call failed counts as failed.
- Stopping `pyrite run` or the pan with Ctrl+C, `kill`, systemd or launchd now ends the Claude run it had going and shows the run as stopped at once, instead of blocking the next run for 25 minutes. A run that's still going no longer looks dead after a laptop sleeps through it.
- The systemd dashboard unit keeps the dashboard running when it restarts itself for an update or setup, and the pan unit can find Claude Code for checking mail. A link to `Pyrite.desktop` works, and `Pyrite.cmd` makes a half-installed venv again.
- A posting with no description on Lever, Ashby, Recruitee, Personio, Teamtailor or Workable is judged on its title and place instead of vanishing. One half-filled posting no longer fails its whole board, and a search.toml with no `[workday]` table no longer fails every Workday site.
- Pressing a status button for the status a job already has, such as **I applied** in a second tab, no longer logs it again or moves its follow-up date.
- Adding a posting you already track with the same details now opens that job and says so, as a link you already track does.

### Security

- The assay reads notes before citations, as the builder does, so a citation placed inside a note's markers can't hide text that prints. Answers to application questions are saved without notes, and their limit counts what's saved.
- `finish` blocks a cover letter's built documents when `cover-letter.md` has been deleted, instead of passing the old letter as checked.
- A title in a heading is now checked. A cover letter's role headings are held to your record like a resume's, and so are role lines set apart by commas, middle dots or dashes.
- On a Mac or Linux, `pyrite init` makes the workspace private to your account, and the code file, `cookies.json` and the fill record are readable only by you. `pyrite doctor` warns when other accounts can open the workspace. A confirmation notification there only says a code is waiting; `pyrite code` shows it.
- The privacy check catches phone numbers written with en dashes, `(608)-` or a slash, and addresses at ymail.com, mac.com, msn.com, gmx.com, sbcglobal.net and other free mail providers.
