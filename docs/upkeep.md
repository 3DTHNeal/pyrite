# Looking after Pyrite

[All of the guide](README.md) · Inside: [How the dashboard is built and guarded](inside-dashboard.md)

Commands use the Windows path `.venv/Scripts/python.exe`. Elsewhere, it's `.venv/bin/python`. A command written short, as `pyrite open`, here or in what Pyrite says, is `.venv/Scripts/python.exe tools/pyrite.py open`, run in Pyrite's folder.

## Stopping the dashboard

`Pyrite.cmd`, the Mac and Linux launchers and `pyrite open` start the dashboard with no window, and it runs until the computer restarts. To stop it, use **Stop the dashboard** in the Profile tab's **Workspace and backup** section, or run:

```bash
.venv/Scripts/python.exe tools/pyrite.py stop
```

Either one stops only Pyrite's own dashboard. If another program holds the port, it says so and closes nothing. A run that's going keeps going, and the scheduled runs still start.

## Starting it when you sign in

On Windows, put a shortcut to `.venv\Scripts\pythonw.exe tools\pyrite.py serve` in your Startup folder (Win+R, then `shell:startup`), with Pyrite's folder as its working directory. On Linux, copy `tools/pyrite/systemd/pyrite-dashboard.service` to `~/.config/systemd/user/` and run `systemctl --user enable --now pyrite-dashboard.service`. A run started from a dashboard the unit runs goes in a systemd scope of its own, so restarting the unit doesn't stop it halfway. On a Mac, add `Pyrite.command` under System Settings › General › Login Items. Settings can't set this up yet.

## Backups, and putting one back

`data/pyrite.db` holds every job, what happened to it and what passed the fact check, and it can't be made again. **Back up now**, in the Profile tab's **Workspace and backup** section, copies it into `data/backups/`, whole even while a run is writing. The board check also makes a copy once a day, and Pyrite makes one itself before a change it can't otherwise undo: before Put back, before a rescore, a board check's or one you ask for, and before an updated Pyrite changes the database to match. If that last copy can't be made, as on a full disk, the database isn't changed, and Pyrite says why and doesn't open until it can. Pyrite keeps the newest 10 you made, the newest 7 daily ones and the newest 10 it made itself, each counted apart, so its own copies never push out yours, and putting a copy back never deletes that copy. A database that fails SQLite's own check isn't copied at all, so a damaged one never pushes out a good copy: Back up now says so, and when it's the board check's daily copy that fails, the **Workspace and backup** section says so until a copy is made. That's the time to put one back. A copy with no jobs, or none you sent, never pushes out one that has them.

A copy is named for when it was made, in UTC with a `Z` after it, such as `pyrite-20261210-071500-000000Z.db`, so a move to another time zone or a change of the clock never puts an older copy first. The lists give that time in yours. Copies made before the names had a `Z` keep their names, are read as this computer's local time and work as they did. An older Pyrite doesn't see the new names, so if a second computer or a second copy of Pyrite uses the same workspace or backup folder, update it too. A copy dated ahead of this computer's clock, made while the clock was wrong, is listed last and never counts as a recent one: the day's copy is still made.

**Put back**, beside each copy, makes that copy the database again. It copies the database as it is first, so you can undo it the same way, refuses while a run is going or waiting its turn, a draft is being rewritten or checked, or Claude is at work on anything else, naming it, and restarts the dashboard on the copy. A database so damaged it won't open, or that fails SQLite's own check, is moved aside, as `data/pyrite-broken-….db`, and the copy takes its place in one step, so if the computer stops partway, one of the two is still there. One that's only busy with a write, or that another program has open, is left as it is, and Put back says to try again, or to close that program first. A copy made by a newer Pyrite than this one isn't put back until you update. In a terminal:

```bash
.venv/Scripts/python.exe tools/pyrite.py backup              # make a copy
.venv/Scripts/python.exe tools/pyrite.py restore             # list the copies
.venv/Scripts/python.exe tools/pyrite.py restore <name>      # put one back
```

### A second folder

A copy on this computer is lost with it. Under **A second folder** in the same section, name one on another drive, such as a USB stick, and each backup you or the board check makes is copied there too, with a zip beside it of what else can't be made again: `profile/`, `applications/`, the warnings you allowed (`data/allowed-findings.json`), the gaps you answered (`data/gap-answers.json`), the unsupported lines you reviewed (`data/unenforced-reviewed.json`) and your profile files as they were before each save (`data/history/`). It's off until you name one, which sets `second_folder` under `[backup]` in `search.toml`. A synced folder, such as a cloud drive's, works as well, and then your data leaves this computer.

- The copies go in a folder of their own there, `pyrite-backups-` and your workspace's name. It keeps as many backups as `data/backups/` does, less the ones Pyrite makes before a change, and the newest 3 zips. The newest zip with your fact bank in it is never deleted, however many without it come after, and neither is the newest with the files of any job you sent, or with anything of `applications/`. A zip leaves out any `.env` file, since that holds a login, the `*.previous.*` copies a save keeps, and the rest of `data/`: autofill's browser profile, the dashboard's code and what can be downloaded or looked up again. Nothing else in the folder is touched, so two workspaces can share it.
- The section says when the newest copy there was made, and why the last try failed: the folder isn't there, is full, can't be written to, or didn't answer. It also names a file or folder the zip had to leave out, says when `profile/facts.md`, or what you sent for a job, wasn't there to put in it, and gives the day of the last whole zip. If you deleted what you sent for a job on purpose, **It's meant to be gone** beside its folder settles it: that one isn't named again, and the last zip that has it stays. The backup on this computer is made either way. The next backup tries again, and [Pyrite's own health](#pyrites-own-health) warns once nothing has got there for two weeks, or no whole zip has.
- When a drive is unplugged, some systems leave an empty folder where it goes. If your earlier copies aren't in it, Pyrite writes nothing there and says so. If you did move them, save the folder again to start over.
- **Show what's there** lists its copies with **Put back**, and so does `pyrite restore`. After a lost disk, make a new workspace, name the same folder, and put the old workspace's newest copy back. Put back restores the database alone: stop the dashboard, unzip the newest `pyrite-…-files.zip` that has `profile/facts.md` and `applications/` in it into the new workspace, over its `profile/`, `applications/` and `data/`, and start it again. The zip has no database, so it doesn't touch the one you put back. One made by an older Pyrite has nothing for `data/`.

Without a second folder, the backup is the database alone: the rest is kept only by committing to a workspace made with `pyrite init --git`, or by copying the whole workspace folder.

## Tidying the applications folder

`applications/` gets a folder for every job you tailor for. **Your applications folder**, in the Profile tab's **Workspace and backup** section, puts each where it belongs, so what's left at the top is what's ready to send:

| Where | What's in it |
|---|---|
| `applications/` | Drafts ready to send |
| `applications/in-progress/` | Drafts still being written, or blocked by the fact check |
| `applications/archive/` | What you sent |
| `applications/old-drafts/` | Drafts for jobs you passed on or whose posting closed, never sent |

Nothing is ever deleted. If **Undo pass**, **Reopen** or a posting that's listed again brings a job back, it still has its draft, and the next tidy puts that where it goes.

- Nothing moves until you've looked over the first list and pressed **Tidy now**. If **Tidy by itself** is ticked beside the button, as it is unless you untick it, each board check and Claude run tidies from then on, and its summary says what it moved. It sets `by_itself` under `[tidy]` in `search.toml`, which isn't there until you've said.
- A passed or closed job you once marked as sent, even if you undid it, or that has a reply, an interview or a contact on it, goes to the archive with what you sent.
- A folder that `profile/search.toml` or `profile/run-notes.md` names, as a source for the fact check or a model to write from, stays where it is, and the list says so. So does one that two jobs share, and any that belongs to no job.
- It waits while a run is going. If it's stopped halfway, or an older database is put back, Pyrite finds each folder again before the next run or tidy, or as the dashboard starts.
- To write a draft by hand, start with `pyrite folder <id>`. It puts the folder where it belongs before it prints the path, so a tidy doesn't move it while you write.

```bash
.venv/Scripts/python.exe tools/pyrite.py tidy        # say what it would do
.venv/Scripts/python.exe tools/pyrite.py tidy --go   # do it
```

## Moving to another computer

1. Stop the dashboard and wait for any run to finish.
2. Copy the whole workspace folder, the one `pyrite where` names, to the new computer.
3. Get Pyrite on the new computer as [Setting up](setup.md) says, and point it at the copied folder: open Pyrite, name that folder in **Make your workspace** and press **Use that workspace**. By hand, put its path in `.pyrite-home` in Pyrite's folder, or set `PYRITE_HOME`.
4. If reply detection uses IMAP, copy `~/.config/pyrite/imap.env` too, and keep it private to you. If it uses the Gmail connector, sign in to Claude Code on the new computer.
5. Set up the runs again under **Settings › Daily run**, and take them away on the old computer.
6. Workday autofill signs in with a browser profile of its own, which doesn't move. Sign in again the first time it asks.
7. Run `pyrite doctor`, which says what's still missing: LibreOffice or Claude Code, the IMAP login file, or a run that isn't set up here or still opens the old folder. It can't tell whether autofill's sign-ins came along.

## Taking your data out

**Your applications**, in the Profile tab's **Workspace and backup** section, saves every application you sent as a spreadsheet: the employer, position and place, the days it was sent, a reply was recorded, its first interview round was on, and it was offered and closed, its status, what came of it, and its link. Give a first or last day to take only those sent then. In a terminal:

```bash
.venv/Scripts/python.exe tools/pyrite.py export ~/applications.csv --from 2026-01-01 --to 2026-06-30
```

It makes a new file, and never writes over one that's there. It's a CSV file, which Excel, LibreOffice and Google Sheets open with accented names as written. A cell that starts with `=`, `+`, `-` or `@` gets an apostrophe before it, so an employer's text can't run as a formula. So does text after a semicolon or a line break, since a spreadsheet set up for a decimal comma splits the file there. Your resumes and letters are files already, under `applications/`.

The **Work search** tab saves the applications, contacts and interviews of each week as a spreadsheet, for your own records or the log an unemployment office asks for ([Work search](work-search.md)). The database itself is SQLite, which any SQLite tool can open: work on a copy from `data/backups/`, not the live file.

## Uninstalling

This is the whole list of what Pyrite keeps outside its own folder, so work through all of it before you pass a computer on. To remove Pyrite:

- The scheduled runs: **Remove** under **Settings › Daily run** for each, before anything else. They're tasks in Task Scheduler on Windows, files in `~/Library/LaunchAgents/` on a Mac and in `~/.config/systemd/user/` on Linux.
- Anything set up to start at sign-in, as above.
- The dashboard's key, `~/.config/pyrite/dashboard-key`, which every install makes.
- The log of errors beside it, `~/.config/pyrite/errors.log`, if there is one.
- The IMAP login file, `~/.config/pyrite/imap.env`, if there is one. Revoke its app password with your mail provider too.
- On a Mac, run logs in `~/Library/Logs/Pyrite/`.
- What your browser keeps: a copy of what the dashboard last showed, and its key. Clear the site data for the dashboard's address, `127.0.0.1`, in each browser you opened it in.
- Pyrite's own folder, with its `.venv`.

Your job search is yours, and nothing in it is needed to remove Pyrite, so keep these unless you mean to delete it too:

- The workspace folder, which `pyrite where` names, with your profile, drafts, database and its backups.
- The backups in your second folder, and in any you named before it: the `pyrite-backups-…` folder there has copies of the database, and zips of your profile and applications. In a synced folder, such as a cloud drive's, what you delete also stays in that service's trash or version history until you clear it there.
- Any spreadsheet you saved somewhere else.

## When something breaks

The dashboard, the runs it starts, and the scheduled runs on Windows have no window to say an error in, so what goes wrong is kept in one small log, `~/.config/pyrite/errors.log`. The dashboard's message names it, and so does `pyrite doctor`. It holds when each error was, its type and where in the code it happened, and what it said only when those are Pyrite's own words. It never holds the dashboard's key, or anything from a posting, your mail or your profile, so it can go with a bug report; read it first all the same. The oldest errors go once it reaches 200 KB, and no backup takes it.

## Pyrite's own health

Pyrite watches job boards and Claude, and it watches itself too. Nine checks say whether each part is working:

| Check | Fails or warns when |
|---|---|
| Board check, Daily run | The latest one failed, or it's overdue: three hours past the time **Settings › Daily run** set it for, with no start since. A run just set up, or moved to another time, is judged from its next time on, and so is one Pyrite finds already scheduled. A run waiting its turn isn't overdue, and neither is one a pause held back. For a run Pyrite didn't set up, or with no scheduler Pyrite can ask, a run that started on three of the last seven days counts as daily. A pause turns both off. A run you stopped, or a scheduled task turned off, warns. So does a run going now that has said nothing for longer than any of its steps takes: the warning comes at a second look, ten minutes or more after the first, and gives the process to end if it's stuck, or restarting the computer ends it too. Time the computer slept counts for neither. Pyrite never ends it itself. One still going when the next was to start warns too, until it ends. |
| Runs on one job | An interview prep, draft answers, facts for a first note or a rewrite has gone on past its time limit and its process is still there, so every update waits for it. Each such run gets a second look of its own, ten minutes or more after the first, and time the computer slept doesn't count. The warning gives the command that ends it if it's stuck, or restarting the computer ends it too. The line names the run and not the employer; **Update and restart** names both. |
| Claude calls | The last call to Claude failed (a warning), or the last three did (a failure), within three days. |
| Job boards | A board you watch, still tried, hasn't been read for three days (a warning), or none has (a failure). One that hasn't been tried in that time is said to be, and isn't a fault of the board's. |
| Mail | Reply detection is set up and hasn't read mail for two days. |
| Backups | There's none, the newest is over three days old (eight while paused), the board check's daily copy failed, nothing has reached your second folder for two weeks, or a copy is dated more than a day ahead of this computer's clock. |
| Disk | Under 1 GB is free where the workspace is (a warning), or under 256 MB (a failure). |
| Database | SQLite's quick check finds damage. It reads the whole file, so only `pyrite health --deep` runs it. |

A check that warns or fails shows in the status pop-up at the top of the dashboard. A failure counts as a problem on the status line, and so does a run that may be stuck. Each problem is kept as an incident, from when a check first goes wrong until it's right again, so `pyrite health --history` says how often each part broke and for how long.

**Alerts.** When a check first fails, a notification says which part of Pyrite needs a look, and when it's fixed, one more says so. An overdue run is told only once it has stayed overdue for ten minutes, since a computer that wakes after a run's time starts the run itself. Never again for the same incident, never for a warning, not when a pause or a schedule taken away turns a check off, and never naming an employer or why. A scheduled run that can't use the database can keep no incident, so each one tells you. A run failure that **When a run finishes or fails** already announced isn't announced twice. **When Pyrite itself needs a look**, in the Notifications panel of **Settings › Dashboard**, turns them off; it's on unless you do.

**What checks.** The dashboard checks every 15 minutes while it runs, and each board check and daily run checks as it ends, so each notices when the other stops. Nothing inside Pyrite is running when the dashboard is closed and both scheduled runs have stopped, so then nothing can notice: the dashboard says so as soon as it opens. To watch from outside, have any scheduler run

```bash
.venv/Scripts/python.exe tools/pyrite.py health
```

It prints each check and exits 0 when all is well, 1 for a warning, 2 for a failure and 3 when it couldn't check at all. `--json` prints the report as JSON, `--deep` adds the database check and `--history` lists the latest incidents. Like the rest of Pyrite, the checks only record and advise: none retries, repairs or changes anything.

## When something goes wrong

**This morning's run didn't happen.** The board check and the daily run have no window. Open the dashboard first: a run that failed says why on the To do list, and **Settings › Daily run** says whether each is set up and turned on. If the run never started at all:

- Windows: open Task Scheduler, find **Pyrite pan** or **Pyrite daily run** in the top folder, and read **Last Run Result** and the **History** tab.
- Mac: read `~/Library/Logs/Pyrite/pan.log` or `run.log`.
- Linux: run `journalctl --user -u pyrite-pan` or `-u pyrite-daily-run`. A timer runs only while you're signed in unless `loginctl enable-linger` was run once.

The computer must be on at the time. A run missed while it was asleep starts when it wakes, and on Windows and Linux one missed while it was off starts once it's back.

**The dashboard won't open.** `pyrite open` replaces a dashboard that holds its port but has stopped answering, and says when it does: "The dashboard on port 8787 stopped answering, so it's being replaced." It replaces one that has another workspace open too, as after you edit `.pyrite-home`, unless a run is going there: it then says so and stops nothing. If it says the port is in use by another program, close that program, or set `port` under `[dashboard]` in `profile/search.toml`. If it starts and stops at once, it runs again in the window so you can read why.

**It says its database is missing, empty or damaged.** The dashboard still opens, on the Profile tab's **Workspace and backup** section: press **Put back** beside the newest copy. Nothing is changed until you do. With no copy listed, look in the second folder if you named one, then for the file itself, in the recycle bin or in what an antivirus set aside. Pyrite never starts an empty database where there was one, since each day's copy of it would push out a good one. To start over on purpose, make a new workspace, or move `data/backups/` and the `applications/` folders with a `sent/` in them somewhere else first.

**It says the last update was cut off.** Something keeps Pyrite's code from being made whole, and the message says what: another program has one of its files open, or git can't be found. Pyrite starts all the same if its code loads, and tries again at the next start. If it doesn't start, close what has the file open, or restart the computer, then start Pyrite again. If it keeps saying so, get Pyrite again into a new folder, as [Get Pyrite](../README.md#get-pyrite) says, copy the file `.pyrite-home` across if there is one, and start that one. Your job search isn't in the code folder, so none of it is lost.

**It says a newer Pyrite has used this database.** Two copies of Pyrite share the workspace, or this one went back to older code. Update this copy, or put back a backup from before the update. Nothing in the database was changed.

**No draft gets a PDF.** On Windows, Word may be waiting on a dialog nobody can see, such as a sign-in or a licence prompt: open Word once, deal with it, and close it. Pyrite stops a conversion that hangs. On a Mac or Linux, install LibreOffice, as [Setting up](setup.md) says. The Profile tab's **Tools** check says which one it found.

**It says a document couldn't be replaced.** On Windows, a PDF or Word document you have open can't be written over. Close it, then press **Check again** on the draft. Until then the documents from before stay as they were, and the draft isn't ready.

**The daily run says Claude Code isn't signed in.** Press **Sign in to Claude** under Act now on To do, and approve the page that opens. [Signing in to Claude](schedule.md#signing-in-to-claude) says what happens then. If the page doesn't open, run `claude auth login` once in a terminal, as you.

**Reply detection stopped.** The Sources tab names **Email replies** as failing, with why. For IMAP, an app password revoked or changed is the usual cause, and [Reply detection](mail.md) has the fix for each way of reading.
