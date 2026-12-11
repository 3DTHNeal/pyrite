### Changed

- Ready drafts show as changed until they're checked again, because the assay's rules version moved to 4.
- A job you were tailoring, or one that needs a fix, goes back to where it was when its posting returns after a board left it out, instead of becoming a new prospect again. A job still listed on another board you watch is no longer closed when one board drops it, and a job you closed yourself stays closed if it's posted again.
- While an offer you accepted stands, another offer can't be accepted, in the dashboard or with `pyrite status`: reopen the first one before taking another.
- The copies Pyrite makes itself, before **Put back** and before a pan's rescore, are kept apart from yours, and putting back a copy never deletes it.
- An empty run notes file on To do now opens Roles you want without holding setup open. Once setup is done, To do shows what happens next under any setup items still listed.
- PDFs from LibreOffice now build while LibreOffice is open, and two builds at once no longer get in each other's way.

### Fixed

- Downloading a calendar file for a job whose company or title has accented letters no longer hangs the dashboard.
- **Back up now** and the daily backup refuse a damaged database instead of copying it and deleting your good copies, and Workspace and backup says when the daily copy failed. Unfinished copies left by a stopped backup are cleared.
- **Put back** on a busy database says to try again instead of moving a healthy one aside, and a write made while it waits is no longer lost.
- Removing a job you added no longer hides a later outreach from the work search record.
- The daily run and **Tailor these now** count the postings and name the drafts Claude failed on, with the first error, and put each failure on the job's timeline. A run where every Claude call failed counts as failed, and the tailoring summary counts only drafts Claude wrote. A prospect Claude failed on can still be dropped by a rescore.
- Stopping `pyrite run` or the pan with Ctrl+C, `kill`, systemd or launchd now ends the Claude run it had going and shows the run as stopped at once, instead of blocking the next run for 25 minutes, and a stopped run shows as stopped. A stopped pan ends promptly and no longer holds up the next pan, **Put back** or **Rescore now**. A run that's still going no longer looks dead after a laptop sleeps through it, another program that gets its old process id can't make a dead one look alive, and `nohup pyrite run` keeps running after its terminal closes.
- The systemd dashboard unit keeps the dashboard running when it restarts itself for an update or setup, and the pan unit can find Claude Code for checking mail. A link to `Pyrite.desktop` works, and `Pyrite.cmd` makes a half-installed venv again.
- A posting with no description on Lever, Ashby, Recruitee, Personio, Teamtailor or Workable is judged on its title and place instead of vanishing. One half-filled posting no longer fails its whole board, and a search.toml with no `[workday]` table no longer fails every Workday site.
- Pressing a status button for the status a job already has, such as **I applied** in a second tab, no longer logs it again, moves its follow-up date or cancels Undo. A refused Undo says why.
- Downloaded calendar lines are never over 75 bytes.
- Adding a posting you already track with the same details now opens that job and says so, as a link you already track does.

### Security

- The assay reads notes before citations, as the builder does, so a citation placed inside a note's markers can't hide text that prints. Answers to application questions are saved without notes, and their limit counts what's saved.
- `finish` blocks a cover letter's built documents when `cover-letter.md` has been deleted, instead of passing the old letter as checked.
- A title in a heading is now checked. A cover letter's role headings are held to your record like a resume's, and so are role lines set apart by commas, middle dots or dashes.
- On a Mac or Linux, `pyrite init` makes a workspace folder it creates private to your account, and the code file, `cookies.json` and the fill record are readable only by you. `pyrite doctor` notes, with the `chmod` command, when other accounts can open the workspace. On Linux a confirmation notification only says a code is waiting and gives the full command that shows it; on a Mac the code stays in the notification but no longer goes on a command line.
- The privacy check catches phone numbers written with Unicode dashes and hyphens, `(608)-`, a slash or spaced separators, and addresses at ymail.com, mac.com, msn.com, gmx.com, sbcglobal.net and other free mail providers.
