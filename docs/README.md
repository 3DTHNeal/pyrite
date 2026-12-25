# The guide

How to set Pyrite up and use it day to day, and how each part of it works inside. The [project README](../README.md) says what Pyrite is and why it's built the way it is. The first three parts are about using it. [How it works](#how-it-works) explains the machinery: what happens at each step, where things are kept, and why. Commands use the Windows path `.venv/Scripts/python.exe`. Elsewhere, it's `.venv/bin/python`. A command written short, as `pyrite open`, here or in what Pyrite says, is `.venv/Scripts/python.exe tools/pyrite.py open`, run in Pyrite's folder.

## Getting started

| Page | What's in it |
|---|---|
| [Words Pyrite uses](words.md) | What each word on the dashboard means, in a sentence: a board check, the assay, a fit, a Score, a Priority and each stage |
| [Setting up](setup.md) | The guided way from `Pyrite.cmd` or its Mac and Linux launchers, making your workspace from the dashboard or with `init`, its files, `doctor`, and the pre-push check for a public fork |
| [Writing the documents](documents.md) | The form a master resume and letter are written in, importing the resume you have, building an application by hand, and a generic resume for no posting |
| [Your first week](first-week.md) | From the first board check to the first application you send: Prospects, Run Claude now, reading a draft and I applied |
| [The dashboard](dashboard.md) | Starting it, what its parts are called, the stage icons, what each colour means, the to-do list, the job panel, keyboard keys, [using it with a screen reader](dashboard.md#using-pyrite-with-a-screen-reader), the buttons that start a run, Help, Settings and updating Pyrite |
| [What leaves this computer](privacy.md) | What stays in your workspace, what each feature sends and to whom, what every Claude run sends to Anthropic, and how to remove everything |

## Day to day

| Page | What's in it |
|---|---|
| [Finding and ranking postings](prospects.md) | Watching companies, going through prospects, miles from home, new listings and ghost jobs, pay and rarity, preferred cities and industries, and the Industries tab |
| [The assay](assay.md) | What the fact check blocks and warns about, what it can miss, and refreshing a draft |
| [Applying and after](applying.md) | Deadlines, researching how an employer works, filling a Workday form, what **I applied** does, reaching out, postings that come down, interview prep, and offers |
| [Work search for unemployment benefits](work-search.md) | The Work search tab, switched on in Settings while you claim: your state's weekly rule and looking it up with Claude, what counts by itself, logging the rest, short weeks on the to-do list, and saving the record as a spreadsheet |
| [The AI usage review](ai-usage.md) | An evidence-based review of how you use AI: what it reads and never copies, its settings, how it's checked, why you can't edit it, hiding a line, and the jobs its fact lines are used for |
| [Checking an agent's drafts](agents.md) | `pyrite mcp`: the assay as an MCP server an agent such as Claude Code calls while it drafts, its four tools, and what it never does |
| [Your profile and facts](profile.md) | The Profile tab's sections, from your name and work history to the roles, places and companies you search for, **Rescore now**, History and **Put back**, the gaps your drafts keep raising, editing your facts as text, and the code a loosening change asks for |

## Running by itself

| Page | What's in it |
|---|---|
| [Scheduling and Claude runs](schedule.md) | The morning board check and the daily run, what the run judges and tailors and in what order, how it's locked down, a run stopped by a change to your profile, and what Claude usage counts |
| [Reply detection](mail.md) | Reading Gmail through the connector, or any mailbox over IMAP, what counts as a reply, and scam warnings |
| [Looking after Pyrite](upkeep.md) | Stopping the dashboard, starting it at sign-in, backups and **Put back**, tidying the applications folder, moving to another computer, taking your data out, uninstalling, and what to do when a run didn't happen or the dashboard won't open |
| [Common commands](commands.md) | `sweep`, `run`, `discover`, `sources`, `rescore`, `queue`, `gaps`, `status` and `refresh`, their JSON output, and where every other command is covered |

## How it works

| Page | What's in it |
|---|---|
| [How it works](how-it-works.md) | Where to start: the idea the pages share and what each one covers |
| [How Pyrite fits together](inside-architecture.md) | Your workspace and the database, the layers of the code, what is plain code and what is Claude, what comes from Drillcore, and one posting's life from board to sent |
| [How postings are found](inside-discovery.md) | Reading each kind of board, limits on every fetch, hidden text, reposts, closed postings, and reading places and dates |
| [How postings are ranked](inside-ranking.md) | The filter score and the priority, what drops a posting and what moves it, ghost jobs, pay, skill age and rescoring |
| [How the fact check works](inside-fact-check.md) | The life of one check, the fact bank, each family of checks and why, confirming a flagged line, the seal and the catch rate |
| [How the AI usage review is checked](inside-ai-usage.md) | Counting the evidence, the review run and each line's check, the seal, hiding without touching it, and using the lines only where a job asks for AI skills |
| [How Claude runs work](inside-claude-runs.md) | What each Claude run may touch, the daily run step by step, fencing a posting, retries, locking and cost |
| [How applications are tracked](inside-tracking.md) | Stages, what **I applied** freezes, applying to the same job twice, interviews, offers and the work search log |
| [How reply detection works](inside-mail.md) | IMAP and Gmail, what is read and kept, matching a message to a job, and the scam rules |
| [How the dashboard is built and guarded](inside-dashboard.md) | The server, each guard and the threat behind it, the key, the to-do list, saving settings and confirmation codes |
| [Keeping an agent honest on hard data](technique.md) | The technique behind the assay as rules you could use on another agent, and how its catch rate is measured |
| [The resume playbook](resume-playbook.md) | The evidence behind how the documents are shaped and written, and what each application system does with an upload |
