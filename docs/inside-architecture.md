# How Pyrite fits together

[All of the guide](README.md) · [How it works](how-it-works.md)

Pyrite is a few dozen Python modules, one SQLite database and a folder of text files. This page is the map: where your data lives, what the database holds, how the modules are layered, which steps are plain code and which are Claude's, what comes from Drillcore, and how one posting travels from a job board to an application you send. It ends with the rule that Pyrite advises but never acts for you, and with how the tests are kept off a real job search.

## Two folders: the code and your workspace

The repository holds code and a fictional example. Your profile, applications and database live in a second folder, the workspace, outside it. The split exists because the repository is public, and a `.gitignore` wasn't enough: the first version of the code had personal details in its tests, its config and the dashboard's text. With the data elsewhere, there's nothing personal in the repository for `git add` to pick up.

[`store.py`](../tools/pyrite/store.py) `find_workspace()` decides which folder is the workspace, once, as the module loads. It looks in this order:

1. `PYRITE_HOME`, if it's set. It's made whole once found, for every process this one starts, since the dashboard's workers start in the code folder, where a relative path would name some other folder.
2. `.pyrite-home`, a one-line file in the code folder that git ignores.
3. Neither: the fictional example in `example/`.

A workspace that's named but wrong stops Pyrite with a message rather than carrying on. `_not_a_workspace()` refuses a folder that doesn't exist, one inside the code repository (where its database could be committed and published), and one with neither `profile/search.toml` nor `data/pyrite.db`. That last case matters most: used as it is, the first command would start an empty database there, and an empty database looks exactly like a lost one. Only `init` and help get past a missing workspace, since `init` is how one gets made.

Falling back to `example/` is what lets `pyrite demo` and a fresh clone work with nothing set up. It's also a risk: a forgotten setting could write real documents into the public example. So [`cli.py`](../tools/pyrite/cli.py) `main()` refuses every command in `NEEDS_WORKSPACE` (`discover`, `sweep`, `run`, `finish`, `status`, `backup` and the others that work on a workspace) while `store.IS_EXAMPLE` is true, and says how to make a workspace instead. The only exception is `serve` and `open` when nothing names a workspace at all, so the dashboard can open on making one. The demo is the one command that writes there: it points `PYRITE_HOME` at `example/` on purpose and fills `example/data/pyrite.db` with a fictional search, and git ignores `example/data/`.

`pyrite where` prints the folder in use, alone on stdout so a script can read it, and in the example adds a line on stderr saying no workspace is set. [`workspace.py`](../tools/pyrite/workspace.py) `create()` is what `init` runs, and it refuses a folder inside the repository for the same reason. [Setting up](setup.md) has the pointer file's details and `init`'s options.

## What lives in the workspace

```text
my-job-search/
  profile/         what's true of you and what to look for: facts.md, approved-terms.txt, resume.md,
                   cover-letter.md, run-notes.md, search.toml, and optionally seed.toml and workday-paste.md
  applications/    one folder per job: posting.md, the drafts, notes.md, the built documents, and sent/
                   archive/, in-progress/ and old-drafts/ are where a tidy moves them
  data/pyrite.db   everything Pyrite tracks
  data/backups/    copies of the database
```

The profile is written by you and read by everything. `search.toml` is the settings file, and `facts.md` is the fact bank every draft is checked against, with the master resume, letter and `approved-terms.txt` beside it. [Your profile and facts](profile.md) covers each file.

An application folder is made the first time a job needs one, by [`pipeline.py`](../tools/pyrite/pipeline.py) `ensure_folder()`. Its name is the month, up to three words of the company and up to six of the title, such as `applications/2026-11-acme-robotics-principal-robotics-software-engineer` for Acme Robotics, with `-2`, `-3` added if that's taken there or in the places a tidy moves folders to. It starts with `posting.md`, a copy of the posting, because postings vanish from boards and the drafts have to be read against what was asked.

The database is the one file that can't be regenerated: each job's history, what passed the fact check and what you sent exist only there. That's why `init --git` keeps it in the workspace's repository on purpose, and why it has backups of its own.

[`places.py`](../tools/pyrite/places.py) says where in `applications/` a folder can be, and every reader that goes through the folders asks it. [`tidy.py`](../tools/pyrite/tidy.py) does the moving, and nothing deletes one. `look()` decides and changes nothing, and `run()` does what `look()` found, one folder at a time:

1. It takes the job's draft hold, so nothing is writing the folder, starts a write transaction, so nothing moves the job meanwhile, and asks again whether a run has begun.
2. It renames the folder, checks that every file in it, `sent/` included, has the digest it had before, then records `app_folder` and `files` in that transaction. If either fails, the folder is renamed back.

`heal()` puts right a tidy that was stopped, or an older database put back. Folder names are unique across all the places, so a job whose folder isn't where its row says is found by its name, or by the new names `data/moving-draft.json` keeps for one that had to be renamed. It runs before each run and tidy, once a copy is put back, and as the dashboard starts.

## The database

[`store.py`](../tools/pyrite/store.py) holds the schema as one `SCHEMA` string and opens the database through `connect()`, which turns on WAL mode and foreign keys, waits up to `BUSY_SECONDS` (30) for another process's write, and refuses up front a file it can't write to, rather than failing halfway through a command. It never makes an empty database where there was one (#753): `lost()` looks for a copy in `data/backups/` or on record in the second folder, one Put back set aside, a `-wal` left without its database, or a job's `sent/`, and raises `Unusable`. Pages that only show data use `reader()`, which opens it read-only and so never waits on a run that's writing.

### The tables

| Table | What it holds |
|---|---|
| `jobs` | One row per job: what the board supplied, its score and reasons, Claude's verdict (`fit`, `fit_reason`), its `status`, its application folder, the last fact check result, and the dates it reached each stage. `kept_anyway` is the reason its wording would have it left out that you overruled, `joined_to` the job it's a second record of, and `reason_held` why Claude's reason isn't shown |
| `events` | Each job's timeline: every status change, note, possible reply and outreach, with when |
| `listings` | Every board listing of a job. One opening can be listed on several boards or in several places, and each listing points at the one job. `listed_title`, `listed_location`, `listed_workplace`, `listed_date` and `listed_comp` are the board's list's own words for it at the last check, where the posting itself says them another way, and `listed_text` a hash of the posting's text, to tell when a board has edited it. `said` has a hash of each version the timeline has a line for, so one a board shows by turns is said once |
| `rejected` | Postings the filters left out, with the reason, so the next board check skips them and the Profile tab can say what a change would let in. One left out for its wording keeps what a job would: `description`, `url`, `comp`, `posted_at` and `first_seen`, with the `sentence` that left it out, until no board has listed it for 90 days. `discover --fresh` forgets the rest and reads these again |
| `source_status` | Each board's last read: when, whether it worked, the error if not, how many postings. The mail check reports here too |
| `runs` | Each board check, with its counts |
| `briefings` | The field report each daily run leaves |
| `claude_runs` | Every Claude Code run Pyrite started, failures included: time, tokens and estimated cost |
| `tasks` | Runs started from a button or the command line, with their progress, so the dashboard can show them |
| `mail_alerts`, `reply_mail` | Scam warnings, and what a possible reply looked like |
| `work_search`, `work_search_off` | Work search activities you logged, and ones you took off the record |
| `companies`, `company_signs` | What you've said about an employer, by its name's key (`outcomes.company_key()`): your tick, and each sign that it's interested in you, with the day, a note, the job it came with and the rejection it was logged by, which Undo goes by. A sign you take off keeps its row, so it can be put back |
| `rounds`, `people` | Interview rounds and the people on a job |
| `meta` | Small values: which scoring version the prospects have, the settings they were scored with, the highest number a removed job had, which run holds a draft, what a posting changed since a draft was written from it, the first day two spellings of an employer are one on the work search record |

The status list is in `STATUSES`, from `new` through `accepted` and the closed ones, and `set_status()` is the one function that moves a job, stamping the dates it reaches (`ready_at`, `applied_at`, `response_at` and so on) and logging the move as an event. [How a job is tracked](inside-tracking.md) follows those stamps, Undo and the sent copies.

### Schema changes

The database keeps its version in `PRAGMA user_version`. `MIGRATIONS` in `store.py` lists the steps that bring it up to date, each a function numbered by the version it brings the database to, and `DB_VERSION` is the last one. Every `connect()` reads the version. An up-to-date database is only opened. One that's behind takes the steps it hasn't had in one transaction under `BEGIN IMMEDIATE`, so a step that fails, or a computer that stops, leaves it as it was, and of two processes that open it at once, one does the work. First, with the database held, `_copy_first()` copies it into `data/backups/` (#702). If the copy can't be made, no step runs and `Unusable` says why. A copy there that's the same already, as after a Put back or a step that failed, counts, so a dashboard that asks every few seconds never fills the folder. A new database, the demo's and a file outside a workspace's `data/` have none. The look stays in `connect()`, not only at start, because **Put back** can place an older database under an open dashboard.

Version 0 is a new file, or a database from before versions were kept. The first step serves both: it runs `SCHEMA`, whose `CREATE TABLE IF NOT EXISTS` makes any table that's missing, then adds the columns an older one lacks. Every later change is a step of its own at the end of the list, never an edit to `SCHEMA` or to a step people have run. `test_migrations.py` takes databases that older releases made through all of it.

A database newer than the code is refused before anything in it changes (`Newer`), since this code could misread it. The message says to update, or to put back a backup from before. If the code in Pyrite's folder is new enough, as when an update landed under an open dashboard, it says to press **Restart to update** instead. Updating, restarting and Put back work on a newer database too, since they're the ways out. `serve()` starts whatever is wrong with the database (#797), without touching it: `/api/state` answers with why, and `put_back` in that answer has the page open on Workspace and backup. A release from before versions were kept can't tell, and opens it.

Scoring is versioned separately, through `scoring_version` in `meta` (`_stamp_scoring()`), so a change to how postings are scored rescores the prospects on the next board check.

### Why a job's number is never reused

`jobs.id` is a plain `INTEGER PRIMARY KEY`, not `AUTOINCREMENT`, so SQLite would give the next job the number of one deleted from the top. Jobs do get deleted: a posting you added and then removed, and until 2026-12-24 a prospect a rescore dropped. But a job's number is named in places the database doesn't control: the work search record calls an application `applied-12`, and a link or a note can say job 12. A new job taking 12 would inherit all of that.

So [`store.py`](../tools/pyrite/store.py) `forget_job()` records the highest number ever removed in `meta` as `removed_job_high`, and every insert into `jobs` takes its id from `NEW_JOB_ID`, an expression that picks one past both the highest id there is and that number. It's worked out inside the `INSERT` rather than read first and written after, so a board check and the dashboard adding a job at the same moment can't pick the same one. `test_tracking.py` holds both.

**Put back** would take both of those numbers back with the database, while what names a job outside it stays, such as `data/allowed-findings.json`. So `backup.restore()` first gives the copy, in memory, the highest number the database it replaces has or had, or the highest in that file, as `removed_job_high`. The backup file itself isn't changed. `test_upkeep.py` holds that.

### Backups

[`backup.py`](../tools/pyrite/backup.py) copies the database into `data/backups/`. Three kinds are kept and counted apart, so none pushes out another: up to `KEEP` (10) you made, `KEEP_DAILY` (7) the board check makes when the newest copy is at least `DAILY_HOURS` (20) old, and `KEEP_AUTO` (10) Pyrite makes itself before a change it couldn't otherwise undo, such as a Put back or an update's change to the database. A name gives the time in UTC with a `Z`; one without is from before and in local time, so `made_at()` reads both and everything sorts by what it returns, never by the text. A copy dated ahead of now sorts after the rest and doesn't count as recent, and the one just made is never the one that goes. `make()` uses SQLite's own backup, which copies a consistent moment even while a run is writing, and refuses a copy that fails SQLite's quick check, since a damaged database copied every day would push out every good copy. `given_way()` decides which older copies go, here and in the second folder: never one with jobs, or with any you sent, for a newest that has none. `restore()` refuses while a run is going and copies the database as it stands first, so a restore can be undone. A damaged database is replaced by `_swap_in()`: the copy is written beside it, the damaged one is kept under another name with SQLite's own files, and the copy takes the name in one step. A missing one is put back the same way. Whatever a copy says was going when it was made, a run or a check of a draft, is ended in it first (`tasks.end_all()`, `drafthold.forget()`), so nothing is shown as failed or told of. [`secondcopy.py`](../tools/pyrite/secondcopy.py) copies the newest to the second folder, if one is named, with a zip of `profile/`, `applications/` and the files of `data/` that hold what someone decided (`DECISIONS`, by name, so a new file there has to be put on it or on the test's list of what stays), after the first is made: on a thread with a time limit, since a drive that has gone can hold a call for ever, and never raising. The day of the last whole zip is kept apart from the database copy's, so health can tell one from the other, and the newest zip holding `profile/facts.md`, each file the database has on record as sent, or anything of `applications/`, is never pushed out. It writes only in a folder whose marker file holds this workspace's id, kept with how the last try went in `data/second-backup.json`. [Looking after Pyrite](upkeep.md) has the buttons.

## The layers

```text
   tools/pyrite.py          the entry point
          |
   cli.py      server.py    two front ends: the command line and the dashboard
      |            |
      |      pagestate.py   what the dashboard's page shows, worked out for server.py alone
       \        /
      pipeline.py           the workflow both drive
          |
   discover, score, checks, daily, inbox, tracking, ...   the feature modules
          |
       store.py             the database and the workspace
       net.py               the only way the code reads the web
```

[`cli.py`](../tools/pyrite/cli.py) parses arguments and prints, and [`server.py`](../tools/pyrite/server.py) serves the dashboard, with what its page shows from [`pagestate.py`](../tools/pyrite/pagestate.py) `build_state()`. The workflow lives in [`pipeline.py`](../tools/pyrite/pipeline.py), which has what a run works on next (`queue()`, `tailor_line()`), recording a verdict (`apply_triage()`), making a job's folder (`ensure_folder()`, `write_posting()`), and building and checking its documents (`finish_job()`). The command line and the dashboard call the same functions, so **Run Claude now** and `pyrite run`, or the check behind a button and `pyrite finish`, can't drift apart. Runs started from either go through [`tasks.py`](../tools/pyrite/tasks.py), one of each kind at a time, each in its own process.

It wasn't always so. An adversarial review found that the server, the daily run, refresh and prep imported `finish_job`, `queue`, the tailoring line and the folder code from `cli.py`, so the dashboard depended on the command line and anything that loaded the server loaded argparse with it (issue #238). That code moved to `pipeline.py`, and adding a posting moved from `server.py` to [`postings.py`](../tools/pyrite/postings.py). [`test_layers.py`](../tools/tests/test_layers.py) now fails if any module in the package or its subpackages, such as `sections/`, imports `cli` (the entry point, `__main__.py`, aside), or if any but `cli.py` and `launch.py` imports `server`, whether as `from . import`, `from .. import` in a subpackage or `from pyrite import`. The same review raised issue #239 against `server.py` itself, which held the page's state beside its transport and routing. That moved to `pagestate.py`, which never imports `server.py` and which only `server.py` imports, and the same tests hold it there. The routes and the job actions are still in `server.py`.

### One door to the web

[`net.py`](../tools/pyrite/net.py) `fetch()` is the only way Pyrite's code downloads anything: board feeds in [`sources.py`](../tools/pyrite/sources.py), a link you paste in [`link.py`](../tools/pyrite/link.py), and the official data files the pay and distance features read. It came out of the same review. Five modules each had their own copy of urlopen-and-unzip (#243), none limited what a gzip answer unzipped to (#232), and the link reader's check against private addresses could be beaten by DNS rebinding (#233). So `fetch()` holds four rules for every caller: nothing is read past a limit the caller names, unzipped size included; every request carries the same `USER_AGENT`; and with `public_only`, for an address someone typed, the connection goes only to an address checked at the moment of connecting, with every redirect held to the same rule. The fourth came from #820: the whole answer, its headers and redirects included, has `WITHIN` (300) seconds, since a timeout for each read never ends a site that sends a byte now and then. Past it, `fetch()` raises `TooSlow`, which a board isn't asked again after. Reading mail over IMAP has a limit of its own by the same means (`inbox.Mailbox`, `WITHIN_SECONDS`, ten minutes).

`test_net.py`'s `OneWayToTheWeb` keeps it that way: it fails if any module but `net.py` calls `urlopen` or `build_opener` (`launch.py` may, to ask the dashboard on this computer whether it's up), unzips with `gzip` or `zlib`, or names a User-Agent of its own.

## Plain code, and the calls left to Claude

Everything that can be a rule is a rule. Rules are free to run, so reading and ranking the job boards each morning uses no Claude at all; they can be tested; and they give the same answer every time, which matters most for the fact check, since a model can't vouch for a model. Claude gets the steps that need reading and judgment.

| Plain code | Claude |
|---|---|
| Reading the boards, stripping hidden text, filtering, scoring, spotting reposts and ghost jobs ([`discover.py`](../tools/pyrite/discover.py), [`score.py`](../tools/pyrite/score.py)) | Judging whether a posting fits: `strong`, `good`, `stretch` or `skip`, with a reason |
| Choosing what a run works on, in what order, and how many ([`pipeline.py`](../tools/pyrite/pipeline.py) `queue()`) | Writing the tailored resume, letter and notes |
| Recording verdicts, making folders, building `.docx` and `.pdf` files | Rewriting a draft you asked to refresh, a prep brief, answers to an application's questions |
| The fact check, and every status change it makes ([`checks.py`](../tools/pyrite/checks.py) and the [assay](../tools/assay/)) | Research you ask for on the web: how an employer works, an industry's outlook, local taxes |
| Matching mail to applications, flagging scam patterns ([`inbox.py`](../tools/pyrite/inbox.py), [`mail.py`](../tools/pyrite/mail.py)) | Copying recent mail out of Gmail, where the connector is used instead of IMAP |
| The field report, written from what the run did | |

The line is drawn by what each run can touch, not only by what it's asked. [`daily.py`](../tools/pyrite/daily.py) drives the daily run as code, and starts Claude through [`claude_code.py`](../tools/pyrite/claude_code.py) `command()`. A run that judges a posting gets no tools at all, so everything it needs is in its prompt. A run that writes an application can edit only that job's `resume.md`, `notes.md` and `cover-letter.md`, and can read nothing outside that job's folder. No run that reads a posting's text gets a shell or the web, and the research runs that do search the web get no shell and nothing that writes. Claude's reply is data too: `parse_verdict()` accepts exactly one verdict, so a posting that writes a fake verdict of its own leaves the job unjudged rather than shortlisted. [Inside a Claude run](inside-claude-runs.md) has the rest.

## What comes from Drillcore

[Drillcore](https://github.com/3DTHNeal/drillcore) is a tool by the same author. It keeps the sources behind a set of research notes, checks the notes against them, and checks drafts against the notes. Pyrite carries a copy of both its packages, so there's nothing more to install, and uses part of each:

| Module | What Pyrite uses it for |
|---|---|
| `assay.text` | Reading a draft and its sources past look-alike letters, invisible characters and formatting, and finding unfilled blanks |
| `assay.factbank` | Reading `facts.md`: its sections, fact ids and comments, and what approves nothing |
| `assay.numbers` | Holding numbers, percentages and multiples to the fact bank at their scale |
| `assay.names` | Seeing a confidential name that's split, joined or respelled. `checks.py` looks for the names and blocks them |
| `assay.claims` | Telling a denial from a claim, and saying what one sentence names for `explain_sentence`. In a draft, `checks.py` finds the unsupported claims, and adds denials of its own |
| `assay.links` | Finding addresses your sources don't write |
| `assay.terms` | Finding specialist terms your sources don't use, and ones borrowed from the posting |
| `assay.binding` | Holding each number to the fact its sentence cites, once your facts have ids |
| `assay.seal` | The hashes that tie a pass to the exact draft, sources and rules |
| `drillcore.sessions` | Reading the prompts typed in Claude Code's transcripts, which the [AI usage review](inside-ai-usage.md#counting-the-evidence) counts |
| `drillcore.codedocs`, `drillcore.codefacts` | `check_docs` in [`pyrite mcp`](agents.md#the-tools), which holds documentation to Python code |

The rules are Pyrite's. [`checks.py`](../tools/pyrite/checks.py) calls the assay's functions, adds what's particular to a resume (titles, roles, employers, dates, wins, page limits and a letter's requisition number), and decides what blocks and what warns. [`titles.py`](../tools/pyrite/titles.py) reads the titles and roles for it.

**What it doesn't use.** `assay.titles`, since `checks.py` and `titles.py` have a stricter check of their own, and the rest of `tools/drillcore`, which is there because the package is copied whole. So Pyrite never runs Drillcore's commands: nothing fetches a source or checks your fact bank against one. Drillcore has no part in ranking postings or flagging ghost jobs either.

**How a copy changes.** The assay began in Pyrite and moved to Drillcore in November 2026, when that needed it too. A change to either package is made there, and a script there copies both here from one commit, to go in by a pull request. A copy can be behind Drillcore until then. `tools/assay/mirror.txt` and `tools/drillcore/mirror.txt` give the version and digest of each, and a test fails on any edit made here. Drillcore's rule, which no test holds, is to raise the assay's version when a verdict could change. A draft passed under another version is then marked as one the assay may judge differently now.

## A posting's life

Here is one posting, start to finish. Say Acme Robotics, a company Alex Rivera's `search.toml` watches, lists a Principal Robotics Software Engineer opening on its job board.

1. **The board check reads the board.** At 05:15, `pyrite sweep` runs [`discover.py`](../tools/pyrite/discover.py) `run()`. It fetches Acme's feed through `net.py`, strips hidden text with `sources.py`, passes over listings it already has or rejected before, and filters and scores the rest with [`score.py`](../tools/pyrite/score.py) `evaluate()`. The opening clears `min_score` and becomes a `new` job. Had it fallen short, it would have gone into `rejected` with why. [How postings are found](inside-discovery.md) and [How postings are ranked](inside-ranking.md).
2. **The board check reads mail and makes a backup.** The same sweep runs the inbox check and the daily database copy. Nothing about this posting yet.
3. **The daily run picks it.** At 07:00, `pyrite run` asks `queue()` what to judge: your own picks first, then postings whose deadline is close, then the best in your area, up to half the places, then the one or two best-scoring outside it, then the best by rank, up to `triage_per_day`. Postings that pay too little or trip one of your dealbreakers are held back.
4. **Claude judges it.** `daily.judge()` sends the posting, fenced as untrusted, to a run with no tools. It answers `good`, with a reason. `apply_triage()` records that and moves the job to `shortlisted`. A `skip` would have moved it to `passed`.
5. **Claude writes the draft.** `ensure_folder()` makes `applications/2026-11-acme-robotics-principal-robotics-software-engineer/` with `posting.md` in it, and a writing run drafts the resume, letter and notes there.
6. **The assay decides.** `pipeline.finish_job()` checks the text first, so nothing confidential is ever built into a `.docx`, then builds the documents and checks again with page counts. A pass moves the job to `ready`. A block moves it to `needs_fix`, and the errors go back to Claude for another try, up to three in a run and `fix_attempts` (6 unless you set it) across runs. [How the fact check works](inside-fact-check.md).
7. **You read it.** The dashboard shows it under Ready to send. You read the draft, change what you want (a change after it passed is flagged until it's checked again), and apply on Acme's own site. [How the dashboard works](inside-dashboard.md).
8. **You say you applied.** **I applied** calls `set_status()` with `applied`, which stamps `applied_at`, sets a follow-up date, and has `freeze_sent()` copy the documents into the folder's `sent/`, read-only, with their fingerprints recorded. It's refused while anything is still writing or building the draft, so `sent/` holds what you saw pass. From then on `finish_job()` refuses to rebuild them: what Acme has is the record.
9. **Mail comes back.** A later board check's inbox check finds a message from Acme's domain that matches the application. It logs a `reply_detected` event on the job's timeline, and the dashboard asks you about it. You confirm it, and the job moves to `responded`. [How reply detection works](inside-mail.md).
10. **The posting comes down.** When a board check reads Acme's whole feed and the listing is gone, it sets `posting_closed_at` and logs that it's no longer listed. An empty feed never closes anything, since that's more likely an outage than every opening filling at once. Until you've applied, a board check also asks the posting's own link, and a page the site says is gone closes the job too. [How a job is tracked](inside-tracking.md).

## Monitor and advise: you act

Pyrite reads, ranks, drafts, checks and reminds. It never applies, never sends anything to anyone, and never decides on your behalf what happened. That's a design rule, and it's enforced in code rather than left to instructions:

- **Nothing submits an application.** [`fill.py`](../tools/pyrite/fill.py) makes a sheet you copy from, and [`workday.py`](../tools/pyrite/workday.py) types answers into a Workday form while you watch. Its `is_safe_button()` presses only a button that saves, continues or goes next, and refuses any whose label matches `COMMITS` (submit, apply, send, agree, accept, consent, sign and the like). There's no code path that submits.
- **Nothing sends mail.** IMAP mailboxes are opened read-only, so nothing is even marked read, and the tests' fake server raises an error on any write. Through the Gmail connector, Claude gets three reading tools and nothing that writes.
- **Mail never changes a status.** A possible reply is an event on the timeline, `reply_detected`, and a scam warning is a row in `mail_alerts` that never touches a job. Only your confirmation moves a job to `responded`, so a false match can't touch your response rate.
- **Only the assay marks a draft ready.** `ready` and `needs_fix` are in `store.CHECKER_ONLY`, which neither `pyrite status` nor the dashboard's status buttons will set. `finish_job()` sets them from a verdict, and Reopen puts a job back to `ready` only when the assay's last verdict was a pass and nothing has changed since (`server.py` `_reopen_target()`).
- **No Claude run can reach out.** None gets a shell or a tool that sends, and none that reads a posting's text gets the web. Even the instructions for running the daily routine in a Claude Code session of your own, [`daily_run.md`](../tools/pyrite/daily_run.md), open their hard rules with "Never apply, submit, email or contact anyone."

The reason is responsibility. Your name goes on what's sent, so you read it and send it. A tool that acted for you would be acting on text from the internet, and some postings are written to instruct AI screening tools.

## How the tests stay off your data

Every test module imports [`tools/tests/support.py`](../tools/tests/support.py) before anything from `pyrite`. That order is the whole trick. `store.ROOT`, `DB_PATH` and `CONFIG_PATH` are worked out once, when `store.py` loads, so `support.py` copies `example/` (without its `data/`) into a temporary folder and sets `PYRITE_HOME` to the copy first. After that, every path in Pyrite points at the copy, whatever workspace the computer normally uses, and no test can read or change a real job search. A copy rather than `example/` itself, because the tests write, and writing into the example is exactly what the command line refuses.

On top of that copy, `support.py`:

- adds a few lines of the Census Bureau's place lists and makes that download refuse, as it does the price lists' and the BLS's;
- refuses every address outside this computer, whatever proxy it's set to use, and fails the run with the address and the test that tried it, since code that shrugs off a failed download would hide the try;
- keeps the dashboard's key in a throwaway folder, and stands in for what would ask this computer's scheduler or Claude Code, or treat the copy as an unfinished workspace, keeping each original for its own tests;
- gives each test in its `Base` class a fresh database in a temporary folder, through the same `store.connect()` the code uses;
- fails the run if any file, socket or database is left open, and gives each test a time limit (`PYRITE_TEST_LIMIT`, 300 seconds unless set), past which every thread's stack is printed, so a hung test names itself.

[`realistic.py`](../tools/tests/realistic.py) invents a whole search, a few hundred postings as messy as real ones and what somebody did about them, and `test_realistic.py` checks what must hold over all of it. `CONTRIBUTING.md` says how to make one to look at.

Other tests use fakes for the rest of the world: a local web server for `net.py` and a fake IMAP server that refuses writes. `test_assay_core.py` fails if the mirrored [`tools/assay`](../tools/assay/) package is edited here rather than in Drillcore, and `test_drillcore_core.py` does the same for the mirrored [`tools/drillcore`](../tools/drillcore/), which is tested in its own repository and left out of coverage here. CI runs the suite on Linux and Windows, and fails if coverage drops below the `fail_under` floor in `pyproject.toml` (86%).
