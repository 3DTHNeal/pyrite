# What leaves this computer

Pyrite has no server, account or telemetry. It sends nothing to its author. Everything it keeps stays in your workspace on your own computer. Some features do send data to outside services, and this page lists each one so you can decide which to turn on. Every Claude button says what it sends in its question before it starts, after the estimate, in one short sentence where the list below is long, or in the line beside it when it doesn't ask, and so does **Check boards now** when it checks your mail through Gmail, which is a Claude run too.

## What stays on your computer

Your workspace (the folder `PYRITE_HOME` points to) holds:

- your profile: the fact bank, approved terms, run notes, search settings and Workday answer sheet;
- each application's posting, drafts, notes, built documents and autofill log;
- `data/pyrite.db`: jobs, statuses, timelines, the run log, the time, tokens and estimated cost of each Claude run, and, for possible replies and scam warnings, the sender, subject and date of matching mail, and the start of its text for 30 days.
- `data/history/`: the earlier text of each profile file you change on the dashboard, so any save can be put back;
- `data/market/`: the official employment numbers downloaded for the Industries tab, and the research each industry's outlook found;
- `data/culture/`: what the research on each employer you asked about found;
- `data/prices/`: the regional price levels and the list of each metro area's principal cities that **Moving for it** compares with, as downloaded;
- `data/local-taxes.json` and `data/skill-ages.json`: what the local tax and skill-age lookups found;
- `data/places/`: the Census Bureau's list of places, and of ZIP code areas, that measures miles from home, as downloaded.

Your pay now, filing status and housing, which **Moving for it** uses, are settings under `[relocation]` in your workspace's `search.toml`, and go nowhere.

Your browser also keeps a copy of what the dashboard last showed, in its storage for the dashboard's address, so the next load can show it at once while Pyrite works out the latest. Clearing that site's data in the browser removes it. So does opening the dashboard once the browser no longer has the key.

The dashboard listens on localhost only. Nothing on it is reachable from another machine unless you set that up yourself.

## What goes where

| Feature | Sent to | What's sent |
|---|---|---|
| Morning board check, and **Check boards now** | Each job board you list | Ordinary requests for public job feeds, and for a Workday site, the searches you set for it under **Companies to watch**. The board sees your IP address and Pyrite's user agent. Nothing else about you is sent. |
| Morning board check | The site each job you haven't sent links to | A request for that one page, or for a Workday link its public data, to see whether the posting is still up. The site sees your IP address and Pyrite's user agent. Only a public address is asked for. |
| Morning board check, and a change to how far from home you'd travel | The US Census Bureau (www2.census.gov) | A request for the Census Bureau's list of places (its Gazetteer file), and of ZIP code areas when you gave a ZIP code, which measures miles from home and from the cities you name. It's asked for when the list isn't in your workspace yet, or is an old copy without the size of each place, and kept in `data/places/`. Nothing about you, not even your home town, is sent. The Census Bureau sees your IP address and Pyrite's user agent. |
| Adding a posting by its link | The site the link points to | A request for that one page, as a browser's would be, so the site sees your IP address and Pyrite's user agent. Only a public address is asked for. Pasting the posting's text instead sends nothing. |
| Claude runs: judging, drafting, refreshes, interview prep, answers, notes, generic resumes, fact lines, picks for My roles, the chat about gaps and the AI usage review | Anthropic, through Claude Code | What each run sends is in [Each Claude run](#each-claude-run) below. Anthropic's terms and privacy policy apply, under your own account. |
| Gmail connector | Google and Anthropic, through Claude Code | Claude reads recent mail through your connected Gmail account and returns the sender, subject, date and a short snippet of each, and a little of the text of mail about hiring that comes from somewhere other than a known employer, applicant tracking system or job board, for the scam check. It's told the names of the companies you've applied to or listed under `[inbox.domains]`, so it knows which mail to read further. Pyrite stores only the matches. It runs with each board check, the scheduled one and **Check boards now**, once you choose Gmail under Settings › Mail, and starts in your workspace, as [Where a run starts](#where-a-run-starts) says. What it sends to Anthropic is in [Each Claude run](#each-claude-run). |
| IMAP reply detection | Your mail provider | Your credentials, to sign in read-only. Message headers (sender, subject, date) are requested for recent mail, and the start of a message's text only when it matches a job you applied to. A short excerpt of a match, without its links, is kept for 30 days. |
| Industries tab, official numbers | The US Bureau of Labor Statistics (data.bls.gov) | Requests for its public employment tables. The area codes asked for show the metro area and state you set under `[market]`. The BLS sees your IP address and Pyrite's user agent. |
| Industries tab, outlook | Anthropic, through Claude Code, with web search and web fetch | See [Each Claude run](#each-claude-run). |
| Employer research | Anthropic, through Claude Code, with web search and web fetch | See [Each Claude run](#each-claude-run). The review links on the job's panel open a DuckDuckGo search, or the NLRB's case search, for the employer's name, and only when you click one. |
| Moving for it, price levels | The US Bureau of Economic Analysis (apps.bea.gov) and the Census Bureau (www2.census.gov) | Requests for their public files, once and then when a copy is over 60 days old. Nothing about you, not even the places compared, is sent. They see your IP address and Pyrite's user agent. |
| Local taxes at home, lookup | Anthropic, through Claude Code, with web search and web fetch | See [Each Claude run](#each-claude-run). |
| Skill-age research | Anthropic, through Claude Code, with web search and web fetch | The skill names postings ask years of, as the postings wrote them. Nothing about you. Claude's searches and the pages it opens go to search providers and those sites. It's part of the daily run, and only with **Look up how long a skill has existed** on under Settings › Daily run. |
| Workday autofill | The employer's Workday site | What your answer sheet and tailored documents say, typed into a browser window you watch. Nothing is submitted. |
| Update available | GitHub, or wherever Pyrite's code folder was cloned from | A `git fetch` of `main`, once an hour while the dashboard is open, and the code itself when you click **Update and restart**. With **Install updates automatically** on, the fetch is once an hour while the dashboard runs, open or not, and the code comes without a click. GitHub sees your IP address. Nothing about you is sent. The demo never asks, nor does a dashboard with no workspace yet. **Ask GitHub for a newer Pyrite** under Settings › Dashboard › Updates, or `check_updates = false` under `[dashboard]`, turns it off. The dashboard's Make your workspace asks which you want; `pyrite init` says which is on, and `--no-update-check` turns it off from the start; and `pyrite doctor` says which is on. |
| A second backup folder, if you name one | That folder | A copy of `data/pyrite.db` with each backup, and, in a zip, of everything in `profile/` and `applications/`, the warnings you allowed and why (`data/allowed-findings.json`), your answers to gaps (`data/gap-answers.json`), the unsupported lines you reviewed (`data/unenforced-reviewed.json`) and the earlier text of your profile files (`data/history/`), less any `.env` file. On a USB drive or another disk it stays with you. In a synced folder, such as a cloud drive's, it goes to whoever runs that service, under your account with them. |
| Building `.docx` and `.pdf` | LibreOffice or Word on your computer | Nothing leaves your computer. |

## Each Claude run

Each of these goes to Anthropic, through Claude Code signed in to your own account. If you've pointed Claude Code at another service, with `ANTHROPIC_BASE_URL` or for Amazon Bedrock, Google Vertex AI or Microsoft Foundry, in Pyrite's environment or in your workspace's `.claude/settings.json`, it goes there instead, and the sentence names that. The button that starts it says so first, in these words or, where they're long, in short.

| Run | What it sends |
|---|---|
| **Run Claude now**, and the daily run | Each new posting it judges, with Pyrite's notes on it (its deadline and pay, whether it's rare near you, where it is by the places, home and moves you set, and whether that employer turned you down before), your fact bank, your run notes and how your recent applications went (employer, title, the answer and any gaps their notes named); then, for each draft it writes, the posting, with the same notes on it and your other applications to that employer, sent or waiting (title, day sent and answer), your fact bank, run notes, approved terms and the model documents your run notes name, with your master resume where none of them is a resume, and your master letter where none is either, this job's drafts so far, any employer research you ran, and your AI usage review's lines when the posting asks for AI skills. That draft's run can also open the other files in its job's own folder. With skill ages on, the skill names new postings ask years of go to a web search too. |
| **Tailor these now** | For each draft it writes, the posting, with Pyrite's notes on it (its deadline and pay, whether it's rare near you, where it is by the places, home and moves you set, and whether that employer turned you down before) and your other applications to that employer, sent or waiting (title, day sent and answer), your fact bank, run notes, approved terms and the model documents your run notes name, with your master resume where none of them is a resume, and your master letter where none is either, this job's drafts so far, any employer research you ran, and your AI usage review's lines when the posting asks for AI skills. That draft's run can also open the other files in its job's own folder. |
| **Refresh resume** | The posting, with Pyrite's notes on it (its deadline and pay, whether it's rare near you, where it is by the places, home and moves you set, and whether that employer turned you down before) and your other applications to that employer, sent or waiting (title, day sent and answer), your fact bank, run notes, approved terms and the model documents your run notes name, with your master resume where none of them is a resume, and your master letter where none is either, this job's resume and notes, the line you typed for it if any, and your AI usage review's lines when the posting asks for AI skills. |
| **Refresh cover letter** | The posting, with Pyrite's notes on it (its deadline and pay, whether it's rare near you, where it is by the places, home and moves you set, and whether that employer turned you down before) and your other applications to that employer, sent or waiting (title, day sent and answer), your fact bank, run notes, approved terms and the model documents your run notes name, with your master resume where none of them is a resume, and your master letter where none is either, this job's resume, cover letter and notes, the line you typed for it if any, and your AI usage review's lines when the posting asks for AI skills. |
| **Draft again** | The posting, with Pyrite's notes on it (its deadline and pay, whether it's rare near you, where it is by the places, home and moves you set, and whether that employer turned you down before) and your other applications to that employer, sent or waiting (title, day sent and answer), your fact bank, run notes, approved terms and the model documents your run notes name, with your master resume where none of them is a resume, and your master letter where none is either, the line you typed for it if any, your AI usage review's lines when the posting asks for AI skills, and, as it retries, the drafts it wrote. |
| **Interview prep** | The posting, your fact bank, run notes and approved terms, this job's resume, cover letter and notes, and your notes from earlier interview rounds at this employer. |
| **Draft answers** | The questions you pasted, the posting, your fact bank, run notes, approved terms and the model documents your run notes name, with your master resume where none of them is a resume, and your master letter where none is either, this job's resume, cover letter and notes, and your AI usage review's lines when the posting asks for AI skills. |
| **Add facts that fit**, on a first note under **Reaching out** | The posting, and your fact bank's lines about your work. Nothing you recorded on the job goes: not its people, your interview notes or what you've sent. |
| Generic resume, **Write one** | Your fact bank, run notes, approved terms and the model documents your run notes name, with your master resume where none of them is a resume, and your master letter where none is either, the lean you chose, its own drafts so far, and your AI usage review's lines for a lean towards AI. The run can also open the files in its own folder. |
| AI usage review, **Write the review** | The evidence Pyrite counted for it: each figure with the folder or repository it came from, as you named it, and never a prompt, a commit message or a file's text. |
| **Check boards now**, and the morning board check, with Gmail as your mail | The names of the companies you've applied to, and of any you listed with their mail domains, the domains of employers and hiring systems whose mail it may read, the day to search back to, and Gmail's ids of the long threads it read or missed before. It then reads your recent mail through your Gmail connector, so the sender, subject, date and text of the mail it reads go to Anthropic too. |
| Import facts, **Draft facts from this** | The text you put in the box, and your fact bank. |
| Interview, **Draft facts from my answers** | What you say the interview is about, your answers, and your fact bank. |
| My roles, **Suggest picks** | The role's name and title words, your fact bank's lines about your work and your education, and up to 5 recent postings for that kind of role. |
| Gaps to answer, **Send** in the chat | The chat so far, the gaps you chose with what your drafts' notes say of them and how you've sized them, your fact bank's lines about your work, and what it lists under Unsupported. |
| An industry's outlook, **Research with Claude** | The industry's name and codes, the metro area, state and country you set, the employers you follow in it, and the official numbers. It searches the web, so its searches and the pages it opens go to search providers and those sites. |
| Employer research, **Research with Claude** | The employer's name, the job's title and the posting's link, and nothing about you. It searches the web, so its searches and the pages it opens go to search providers and those sites. |
| Local taxes, **Look up with Claude** | The town or county you type, and nothing else about you: not your pay. It searches the web, so its searches and the pages it opens go to search providers and those sites. |
| Work search, **Look up your state's rule with Claude** | Your state's name, and nothing else about you. It searches the web, so its searches and the pages it opens go to search providers and those sites. |

Each run is also given Pyrite's own instructions for it, which hold nothing about you. A run sends nothing else of your workspace: a writing run is denied every read outside its own job's folder, and the database, sent applications, Workday answer sheets and your privacy terms are denied to every run.

### Where a run starts

The daily run, **Tailor these now**, the refreshes, **Draft again**, **Interview prep**, **Draft answers**, generic resumes and the Gmail check start in your workspace. Claude Code then sends, by itself, what it picks up there: a `CLAUDE.md` in the workspace, if you put one there, and, when the workspace is a git repository (as `pyrite init --git` makes it), its branch, which files changed and its last few commit messages. Application folders are named after the employer, so those can name the employers you've applied to. The question before each of these runs says so when your workspace has either. The web searches, fact lines, the chat about gaps, the notes under **Reaching out** and the AI usage review start in an empty folder of their own, so they carry neither.

### Claude Code itself

Claude Code is Anthropic's program, run on your computer under your own sign-in. What it reports about itself, such as usage and error reports, follows its own settings, which Pyrite doesn't change. Anthropic's documentation for Claude Code says what those are and how to turn them off.

## Other people's information

Recruiter and employer mail can include other people's names and email addresses. Pyrite stores only the sender, subject and date, and for 30 days the start of the text, of mail that looks like a reply to one of your applications, or that a scam rule flagged, and uses it only to show you that timeline. An application's receipts, and an employer's mail from before you last updated the job, leave their sender, subject and date there too, and none of their text. Delete what you don't want kept. Your notes on a job's interviews, with who each was with, go to Anthropic when you have an interview brief written. The people you add to a job, and their email addresses, never do. If someone asks you to remove their details, remove the rows from your database.

## Your choices

- Each outside service is optional. Without Claude Code, the board check, dashboard and assay still work. Without mail settings, no mailbox is read.
- To remove everything, go through both lists under [Uninstalling](upkeep.md#uninstalling), which name each thing Pyrite keeps outside its own folder: your workspace, a second backup folder, the dashboard's key and your browser's copy among them. Then sign out of Claude Code and revoke any Gmail connector or app password you set up for Pyrite.
- Your IMAP credentials live in `~/.config/pyrite/imap.env`, never in this repository or the workspace. Pyrite refuses that file until only your account can read it.

## Questions

Open an issue on this repository. Don't put personal details in it.
