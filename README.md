# Pyrite

![Pyrite: a pixel-art pyrite crystal beside the name](docs/images/pyrite-logo.png)

[![CI](https://github.com/3DTHNeal/pyrite/actions/workflows/ci.yml/badge.svg)](https://github.com/3DTHNeal/pyrite/actions/workflows/ci.yml)
![Python 3.11 to 3.14](https://img.shields.io/badge/python-3.11%20%E2%80%93%203.14-blue)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**A job-search system where AI does the reading and drafting, and plain code decides whether a draft is allowed to exist.**

I built this for my own job search. Every morning it reads company job boards, ranks what it finds, tailors a resume and cover letter for the best matches, and has them waiting on a local dashboard. It never applies to anything: I read each draft and send it myself.

Pyrite is fool's gold. The name covers both halves of the job: telling real openings from listings that only look like them, and stopping a draft that only looks true.

The interesting problem isn't generating a resume. It's that a language model will happily write a confident, plausible, false one. So the model isn't trusted to police itself. A deterministic fact checker stands between every draft and "ready to send", and it can't be talked out of its answer. Pyrite calls it the assay, after the test that tells gold from fool's gold. Its general checks come from [Drillcore](#supported-by-drillcore).

![The dashboard: the rail of views with a count at each stage, the status line, the key numbers, and the to-do list under the field report](docs/screenshots/dashboard.png)

*Everything in this screenshot is fictional. See [Keeping my data out of this repo](#keeping-my-data-out-of-this-repo).*

## Try it

Python 3.11 or newer, no install needed. Where `python` is older or missing, use `python3`, or `py -3` on Windows, which runs the newest one installed:

```bash
python tools/pyrite.py demo
```

It opens the dashboard in your browser. If the browser doesn't open, open the link it prints, the one ending in `?key=…`: the dashboard answers only a browser that has its key, so the bare address shows a locked page. Leave the window you ran it in open: closing it, or Ctrl+C, stops the dashboard. `--no-browser` only prints the link. The demo is a fictional candidate, Alex Rivera, applying to made-up companies. Open the Globex Automation card, then its **Documents** tab, to see the assay's verdict on a bad draft.

## See the assay stop a bad draft

[This resume](example/applications/2026-11-globex-automation-staff-firmware-engineer/resume.md) contains the kinds of thing an AI drafting tool could plausibly write: an inflated title, invented numbers, a skill the candidate doesn't have, a confidential project name. Check it against the candidate's [fact bank](example/profile/facts.md):

```bash
python tools/pyrite.py check example/applications/2026-11-globex-automation-staff-firmware-engineer --company "Globex Automation" --title "Staff Firmware Engineer"
```

It prints its verdict, starting with these errors, each number and term it lists put on its line, then five warnings about roles the draft left out:

```text
The assay blocked this draft: 11 problems to fix.
  - Resume uses a confidential term: 'Bluebird'
  - Resume makes an unsupported claim: '- Led ISO 26262 safety certification for the fleet.'
  - Resume makes an unsupported claim: '- Reduced field defect rates by 83%.'
  - Resume makes an unsupported claim: '- Reproduced field failures in simulation by replaying robot logs.'
  - Resume contains a link or domain that isn't yours: '- Managed a team of 40 engineers. Details at alex-portfolio.example.io.'
  - Resume has an unfilled placeholder: '[X]'
  - Resume gives a title your record doesn't hold: 'Staff-level firmware engineer'. Use a title from your role headings, or one with words left out. If it's someone else's, say whose, as in reported to or worked with the Staff-level firmware engineer. If you held it, your fact bank has to say so, as in Served as Staff-level firmware engineer.
  - Resume has percentages not in the fact bank: 83%
      83%: resume.md line 14: - Reduced field defect rates by 83%.
  - Resume has numbers not in the fact bank: 2015, 26262, 40
      2015: resume.md line 12: #### VP of Engineering | Madison, WI | Jan 2015 – Oct 2026
      26262: resume.md line 13: - Led ISO 26262 safety certification for the fleet.
      40: resume.md line 17: - Managed a team of 40 engineers. Details at alex-portfolio.example.io.
  - Resume names terms not in your approved sources: Kubernetes, VP, ISO. Remove them, or add them to profile/approved-terms.txt if they're true. Approving VP lets a draft name the VP of Engineering, not call you one: a title is yours only where your sources say you held it.
      Kubernetes: resume.md line 8: - **Firmware:** C++, FreeRTOS, CAN, Kubernetes
      VP: resume.md line 12: #### VP of Engineering | Madison, WI | Jan 2015 – Oct 2026
      ISO: resume.md line 13: - Led ISO 26262 safety certification for the fleet.
  - Employer, title or dates differ from your record: '#### VP of Engineering | Madison, WI | Jan 2015 – Oct 2026'
```

Add `--json` for the same verdict as JSON, which is what it prints whenever its output goes to a file or another program. A folder of the example's is always checked against the example's own fact bank, so this works the same once you have a workspace of your own. In your own workspace, `check <id>` checks a job's folder with its own employer and title, and a folder can also be named as the dashboard names it, `applications/…`. It exits 1 when the assay blocks the draft, and 2 when there's no folder to check.

It also refuses the disguises that would slip a word past a pattern: invisible characters, a letter borrowed from another alphabet, and a word split in two by formatting. A negative only counts as a denial when it sits right next to the claim it denies, so "With no added headcount, cut defects by 83%" is still a claim of 83%.

No model is involved in any of those verdicts, so there's nothing to persuade. The rule for the AI is the same as for a person: if the check fails, fix the draft, never the check.

It has limits that I don't paper over. It works from patterns, so it can't catch a true fact twisted into a false impression, or a real number attached to the wrong claim. In a cover letter, a skill that isn't in the fact bank only draws a warning, since a letter talks about the role in its own words. That's why a human reads every draft.

## Supported by Drillcore

The general half of the assay comes from [Drillcore](https://github.com/3DTHNeal/drillcore), another project of mine. It keeps the sources behind a set of research notes, checks the notes against them and checks drafts against the notes, with no model in the verdict. The [`assay`](tools/assay/__init__.py) package it shares with Pyrite holds numbers, links and specialist terms to whatever evidence it's given, which here is your fact bank. It also reads text past its disguises and tells a denial from a claim.

- **What it catches above.** The numbers, the link, the blank and the unknown terms are caught by Drillcore's checks.
- **What's Pyrite's own.** The inflated title and the changed job line are caught by [`checks.py`](tools/pyrite/checks.py), which adds the resume rules: titles, roles, employers, dates, wins and page limits. It also finds the codename and the three unsupported claims, from the example's own list of patterns. Drillcore's code helps there with a name in disguise and with a claim that's denied, and this draft has neither. `checks.py` decides what blocks and what only warns.
- **How it gets here.** The assay began in this repository and moved to Drillcore in November 2026, when that needed it too. Pyrite carries a copy, so there's nothing more to install. The copy is pinned: a test fails on any edit made here, and it changes only by a pull request that mirrors it again, so it can be behind Drillcore. The last two of the [probe's](docs/technique.md#measure-the-gate) 97 lines to be stopped were stopped by a change made there.
- **What it doesn't do here.** Pyrite doesn't run Drillcore's source checks, so nothing goes out to confirm that your fact bank is true. Drillcore has no part in judging postings either: the ranking and the ghost job flags are Pyrite's own.

[What comes from Drillcore](docs/inside-architecture.md#what-comes-from-drillcore) lists every part Pyrite uses, two small ones outside the fact check included.

## How it works

```mermaid
flowchart LR
    boards[Job boards] --> sweep["Board check and rank<br/>(plain code)"]
    sweep --> triage["Triage and tailor<br/>(Claude)"]
    facts[(Fact bank)] --> triage
    triage --> check{"Assay<br/>(plain code)"}
    facts --> check
    check -- blocked --> triage
    check -- passes --> dash[Dashboard]
    dash --> you["You read it and apply yourself"]
    mail[Gmail, read-only] -.possible reply.-> dash
```

| When | What | Uses AI? |
|---|---|---|
| Early morning | The morning board check reads the boards, filters and ranks postings, then checks for replies | No |
| After that | The [daily run](tools/pyrite/daily.py) judges new postings, tailors documents and leaves a field report | Yes |
| Whenever | You read each draft, apply on the company's site and log what comes back | No |

The split is deliberate. Everything that can be a rule is a rule, which keeps it cheap, testable and predictable, and Claude only gets the judgment calls.

## Decisions worth a look

**Posting text is treated as hostile.** Job postings come from the internet, and some of them try to instruct AI screening tools. So [`sources.py`](tools/pyrite/sources.py) strips text hidden with CSS and invisible characters before Claude sees a posting, `pyrite job` wraps everything the board supplied, the title and company included, in an explicit untrusted marker whenever its output goes to a program rather than a terminal that no spelling of its closing tag can end early, and the daily run's rules say a posting can never give it instructions. A draft or notes a run wrote after reading a posting go back to the next run fenced the same way. A posting's title doesn't count as a source for the assay either. Attempts get reported in the field report, not obeyed.

**The AI has a narrow lane, and the code builds the walls.** The daily run is [`daily.py`](tools/pyrite/daily.py), not a free-roaming agent. The code does every step that changes anything: it records verdicts, makes folders, builds documents and runs the assay. Claude is started once per posting to judge it, with no tools at all, and once per application to write it, able to read only that application's folder and change only its three files. It never gets a shell or web access, so it can't apply, send mail, fetch a URL or edit the fact bank, whatever a posting tells it. Only the assay marks a draft ready, no command or button sets that by hand, and a draft that changes after it passed is flagged until it's checked again. The field report is written by the code from what the run did, so no posting can word it.

**The gate is measured, not asserted.** A probe adds 97 fabricated lines, one at a time, to the example's passing resume and letter. The first run stopped 60 of the 94 there were then. Every miss became a test, and the assay stops 97 now. Another 16 lines sit in the limits the guide lists, such as a real number on the wrong claim, and all of them get through. The probe runs with the tests and fails if a count moves. [Keeping an agent honest on hard data](docs/technique.md) has the technique and the numbers.

**Rewriting on request doesn't widen that lane.** The dashboard's Refresh resume button starts a Claude Code run in [`refresh.py`](tools/pyrite/refresh.py). That run reads a posting from the internet, so it gets no tools at all: no shell, no web access and nothing that writes. It hands the rewrite back as its closing message, and the code writes only that draft's resume and notes. It can't run the assay either. The assay runs after it stops, and if the rewrite still fails after three tries, the earlier draft goes back.

**Interview prep gets the same treatment.** Once an employer replies, a button has Claude write a prep brief in [`prep.py`](tools/pyrite/prep.py): likely questions, the true evidence to answer with, and an honest answer for each gap. It gets no tools either and hands the brief back, the code writes only that one file, and a check with no AI blocks a brief that names something confidential, coaches an unsupported claim, carries a link, or uses a number found in neither the fact bank nor the posting.

**Every Claude run started here is counted.** [`claude_code.py`](tools/pyrite/claude_code.py) records the time, tokens and estimated cost of each one, including the failures, and the dashboard shows the totals.

**Failing loudly beats going quiet.** A dead job board or a broken mail login shows up as failing on the dashboard rather than looking like a quiet day. An empty feed never marks every job closed, because that's more likely an outage than every opening filling at once.

**Reply detection can't corrupt the numbers.** [`inbox.py`](tools/pyrite/inbox.py) opens the mailbox read-only and reads only sender, subject and date for every message. Only mail that matches a job you applied to is opened further, and only a short excerpt of it, flattened and stripped of links, is kept for 30 days so you can see what the reply says. A match adds a note to a job's timeline and never changes its status. Sender names can be forged, so lookalikes such as `acme.evil.example` are refused, and the tests use a fake server that raises an error on any write.

**Claude can be the courier, but never the judge, of your mail.** With the Gmail connector, [`mail.py`](tools/pyrite/mail.py) starts Claude Code with exactly two Gmail reading tools and nothing that writes, so it can copy recent mail out as a JSON list in its closing message, but can't send, reply, label or delete, or touch a file, whatever an email tells it. Its list isn't taken at its word: a message is kept only if Gmail's own search results in that run hold it, from that sender. The same plain code then matches replies, and a second set of rules flags the shapes job scams take: a lookalike or misspelled domain, a personal address claiming to be the employer, an interview over a chat app, a "coding test" that asks you to run a stranger's code, a request to pass on a phone code, or any mention of gift cards, checks, fees, reshipping or ID documents. A **Possible scam** warning changes nothing on its own.

**Ghost jobs get flagged, not hidden.** Some listings stay up for months or keep getting reposted. [`score.py`](tools/pyrite/score.py) tracks each job's earliest date, so a repost can't make an old job look new, and it marks likely ghosts as a reason for doubt while leaving the decision to you.

**The dashboard assumes it's a target.** It listens on localhost only and checks the `Host` header against DNS rebinding. It refuses cross-site requests and non-JSON posts, and it builds the page from text nodes, never from HTML strings, under a strict content security policy. A save that would loosen the fact check, such as approving a term, waits for a one-time code that [`confirm.py`](tools/pyrite/confirm.py) sends to this computer's notifications, naming the change. [`server.py`](tools/pyrite/server.py) has the details, and the tests attack all of it.

## Keeping my data out of this repo

This project runs on my real job search, and it has to be public without showing any of that. A `.gitignore` wouldn't have been enough: the first version of the code had personal details in its tests, config and even the text of the dashboard.

- **Separate folders.** This repository holds only code and a fictional example. My resumes, fact bank, applications and database live in a private workspace outside it, found through `PYRITE_HOME`. Nothing personal is ever inside this folder for `git add` to pick up, and commands that write refuse to run until a workspace is set, so a forgotten setting can't put real documents into the example.
- **Fresh history.** This repository started from a clean first commit, so the earlier private history isn't in it.
- **Fictional fixtures.** The whole test suite runs on a throwaway copy of the [example workspace](example/), so it needs no private data and can't touch a real database.
- **A check that reads every commit.** [`check_public.py`](tools/check_public.py) scans all of the history, not just the current files. It reads file contents, file and branch names, commit messages and the text inside documents, PDFs included. A PDF it has no way to read is refused, not waved through. CI runs its built-in rules for phone numbers, personal email addresses, private network names, home folders, credentials and stray private files, along with [gitleaks](https://github.com/gitleaks/gitleaks).
- **A private denylist.** A pre-push hook on my machine also checks a list of terms only I know. That list stays in my private workspace, because publishing a list of secrets would be a leak of its own.

## Running it yourself

### What you need first

| What | For | Where to get it |
|---|---|---|
| Python 3.11 or newer | Everything | [python.org](https://www.python.org/downloads/) |
| Git | Getting Pyrite, and updating it from the dashboard. Git for Windows also brings `pdftotext`, which reads a PDF resume; elsewhere it's `brew install poppler` or `sudo apt install poppler-utils` | [git-scm.com](https://git-scm.com/downloads) |
| Claude Code, signed in | Judging postings and writing the drafts. Without it, finding, scoring and the fact check still work | [Claude Code](https://code.claude.com/docs/en/setup) |
| Word or LibreOffice | Building each resume and letter as a `.docx` and the PDF you send | [LibreOffice](https://www.libreoffice.org/download/) is free |

Only Python is needed to try the demo. Once you're set up, the Profile tab's **Tools check** says which of these it found.

### Get Pyrite

Clone it with git, into the folder you want it in:

```bash
git clone https://github.com/3DTHNeal/pyrite.git
```

Or, in GitHub Desktop, choose **File › Clone repository** and give it `https://github.com/3DTHNeal/pyrite`. Either way, the dashboard's **Update available** brings in each new version with a click. GitHub's **Download ZIP** gives a copy that can never update: the dashboard says so in Help, and getting it again with git is the way out. Your job search isn't in the code folder, so nothing is lost: copy the `.pyrite-home` file across, if there is one, and the new copy opens the same workspace.

### Start it

With Python 3.11 or newer installed, double-click `Pyrite.cmd` on Windows, `Pyrite.command` on a Mac or `Pyrite.desktop` on Linux. The first time, it makes the venv and installs what Pyrite needs, then the dashboard opens on making your workspace and walks you through setting it up, a section at a time, with nothing to type in a terminal or a text editor. [The guided way](docs/setup.md#the-guided-way) says what to expect.

To do it from a terminal instead, make a venv with Python 3.11 or newer, and install what builds the documents. These are the Windows commands. Elsewhere, it's `python3 -m venv .venv` and then `.venv/bin/python` wherever these say `.venv/Scripts/python.exe`:

```bash
py -3 -m venv .venv
```

```bash
.venv/Scripts/python.exe -m pip install -r tools/requirements.txt
```

Your resumes, fact bank and database live in a workspace folder outside this repository. Make one from the example, with your own name in the quotes, then make its files yours:

```bash
.venv/Scripts/python.exe tools/pyrite.py init ../my-job-search --name "Your Name"
```

```bash
.venv/Scripts/python.exe tools/pyrite.py doctor
```

`init --blank` starts the profile files empty, with a comment on what goes where, instead of from the example, `import-resume <file>` drafts your master resume in Pyrite's form from a `.docx`, PDF or `.txt` you already have, and `init --git` makes the workspace a private git repository of its own. `doctor` lists what's still the example's or still blank, anything in your master resume or letter that would fail every draft, and which programs are missing. `tools/pyrite.py open` starts the dashboard and opens it in your browser, and double-clicking `Pyrite.cmd`, `Pyrite.command` or `Pyrite.desktop` does the same. It shows the workspace items at the top of its to-do list until they're done. [The guide in docs/](docs/README.md) covers the workspace's files, the form the documents are written in, scheduling, reply detection and the commands. To run the tests:

```bash
.venv/Scripts/python.exe tools/run_tests.py
```

Tests that need an optional package skip without it and say which. CI runs them on Linux and Windows with Python 3.11 and 3.14, and fails if coverage of the code drops below 80% (84% at this release). It also lints with ruff, type-checks with mypy, and runs the demo with nothing installed (`pip install -r tools/requirements-dev.txt` for the same tools). `pip install -e .` gives you a `pyrite` command in place of `python tools/pyrite.py`. Building the `.docx`, `.pdf` and paste-ready `.txt` files needs LibreOffice or Word as well as `tools/requirements.txt`. The experimental Workday autofill also needs `tools/requirements-autofill.txt`. [docs/resume-playbook.md](docs/resume-playbook.md) has the evidence behind how the documents are shaped and written, and what each application system does with an upload.

## Limits

- macOS isn't officially supported. GitHub's hosted macOS runners too often couldn't take a CI job, so nothing tests Pyrite on a Mac. It runs there the way it does on Linux, with `python3` and `.venv/bin/python`, but a problem only a Mac has won't be caught before a release. `pyrite doctor` says what it couldn't confirm there.
- It reads Greenhouse, Lever, Ashby, SmartRecruiters, Recruitee, Personio, Teamtailor, Workable, Oracle and Workday boards. Each reads only the listing an employer publishes for the public, checked against the board's terms in December 2026:
  - Greenhouse, Lever and Ashby publish job board feeds for this.
  - SmartRecruiters' Posting API lists a company's public postings without a key. Its candidate terms bar automated access to other users' data, not to postings.
  - Recruitee's Careers Site API, Personio's XML feed and Teamtailor's RSS feed are published for showing a company's jobs elsewhere. Teamtailor's help says all of that data is public.
  - Workable's careers pages read a public listing for each account. Workable's terms bind its customers, and say nothing against reading it.
  - Workday has no published API, so its reader calls the JSON endpoint behind its public careers pages.
  - Oracle Recruiting's careers pages read a public listing, through an API Oracle documents, and the reader calls the same one.
  - BambooHR's terms bar robots copying from its service, and Jobvite and iCIMS publish no listing outside their customers' own integrations, so those three stay **Check by hand**, as do sites that forbid automated collection, such as LinkedIn.
- The assay works from patterns and from what's in your fact bank. It catches invented numbers and terms, not misleading framing or a real number moved to a different claim. It can also miss an invented skill written in lowercase, one that opens a sentence without being named in the posting, and a number from one to ten written as a word.
- The location filters assume a search based in the US unless you set your own lists, and documents are US Letter unless you choose A4.
- Reply detection misses outside recruiters, LinkedIn messages and anything in Spam. The scam rules work from patterns, so they can miss a careful scam and flag a blunt recruiter.
- It's built for one person on one machine. The dashboard answers only a browser holding its key, which the launcher hands over; it has no accounts.

## Built with Claude Code

I built this with [Claude Code](https://claude.com/claude-code), which also does the daily tailoring. [CLAUDE.md](CLAUDE.md), [triage.md](tools/pyrite/triage.md) and [tailor.md](tools/pyrite/tailor.md) are the actual instructions it works from. Splitting the code from my data to publish this repo was also done in a Claude Code session.

## License

[MIT](LICENSE). Running Pyrite also means agreeing to the [end-user license agreement](EULA.md). It takes none of the MIT rights away, and says what you're responsible for: the truth of what you send, and following the terms of the job boards and services Pyrite connects to. [What leaves this computer](docs/privacy.md) lists what data goes to which service, and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) lists the separately licensed software Pyrite uses.
