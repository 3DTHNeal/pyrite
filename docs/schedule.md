# Scheduling and Claude runs

[All of the guide](README.md) · Inside: [How Claude runs work](inside-claude-runs.md)

## The schedule

```text
05:15  Board check       reads the job boards, filters and ranks, then checks mail for replies (no AI, no usage cost,
                         except a mail check through Gmail, which is a Claude Code run)
07:00  Daily Claude run  judges new postings, tailors resumes, leaves a field report
any    You               read each draft, apply on the company's site, log what comes back
```

- **The board check** is `pyrite sweep`, which is `pyrite discover` followed by `pyrite inbox`.
- **The daily run** is `pyrite run`, for after the board check. It needs Claude Code installed and signed in. While a board check or a tailoring batch is going, it waits for it to finish, for up to two hours, so it judges this morning's postings and never writes drafts beside the batch. When today's board check looks due and hasn't started, as when both catch up after the computer was asleep, it waits up to 15 minutes for it. While it waits, the dashboard's status line says the Claude run is waiting, and its details say what for. A run that can't start, because it waited too long or Pyrite isn't ready for it, shows on the dashboard as failed, with why.

### Setting them up

Open **Settings › Daily run** on the dashboard. **When it runs** shows each one, whether it's set up and at what time. **Set up** adds it at the time you pick, **Change time** moves it, and **Remove** takes it away. Each asks you to confirm first. No code is needed, since a scheduled run changes no file and lets no draft say more. It works the same on each system, in that system's own scheduler:

| System | Where the runs go | What Pyrite writes |
|---|---|---|
| Windows | Task Scheduler's top folder | Two tasks, **Pyrite pan** and **Pyrite daily run** |
| macOS | launchd, as your user | `~/Library/LaunchAgents/local.pyrite.pan.plist` and `local.pyrite.run.plist` |
| Linux | systemd, as your user | `~/.config/systemd/user/pyrite-pan.timer` and `pyrite-daily-run.timer`, each with the `.service` it starts |

- Pyrite only ever changes those. A task, agent, unit or crontab line made by hand that already runs the same command, such as one that runs `pyrite discover` and `pyrite inbox`, is named under its run and left alone. Keep only one of the two, or the run happens twice. On Linux, a file at one of Pyrite's names that it didn't write is never overwritten.
- Each starts this copy of Pyrite's own Python, with no window, as you, while you're signed in. A run missed while the computer was off or asleep starts once it's back, except on a Mac, where launchd catches up after sleep but not after the Mac was off.
- On a Mac and on Linux, the run is told the workspace the dashboard has open, by its whole path. On Windows a task has no terminal to read `PYRITE_HOME` from, so it finds the workspace from `.pyrite-home` in the code folder, or from a `PYRITE_HOME` saved in your Windows environment variables. If that isn't the workspace the dashboard has open, the section says so and sets nothing up.
- On Linux, a user timer runs only while you're signed in. To have it run while you're signed out, run `loginctl enable-linger` once. Where systemd doesn't answer for your user, as in a container or over SSH, the section says so.
- The runs look for Claude Code in `~/.local/bin`, and on a Mac in Homebrew's folders too. If `which claude` names another folder, set the runs up by hand.

**Checking them.** `pyrite doctor` ends its list with **Scheduled runs**: whether each is set up here, at what time, and whether it opens this workspace with this copy of Pyrite. Moving either folder leaves the runs on the old one, which it says, and **Set up** again puts right.

**On a Mac.** Nothing tests Pyrite on a Mac, so doctor says what it couldn't confirm as well as what's wrong:

- *launchd hasn't loaded it*: the agent's file is there, but it never starts. Set the run up again. `launchctl print gui/$(id -u)/local.pyrite.pan` says what launchd has, and what a run printed is in `~/Library/Logs/Pyrite/`.
- *Whether launchd has loaded it couldn't be confirmed*: launchd didn't say, as over SSH. Run doctor again in Terminal on the Mac itself.
- *Pyrite can't confirm that this Mac shows them*: macOS takes a notification whether or not it's allowed to show, and tells no one. If none pops up, allow them for **Script Editor**, which macOS shows them as, under **System Settings › Notifications**. `pyrite code` shows a confirmation code without one.

**By hand instead.** On Windows, make a daily task in Task Scheduler that starts `.venv\Scripts\pythonw.exe` with the arguments `tools\pyrite.py sweep` (or `run`), starting in the Pyrite folder. On Linux, `tools/pyrite/systemd/` has a service and a timer for each: `pyrite-sweep` for the board check at 5:15 and `pyrite-run` for the daily run at 7:00. They expect Pyrite in `~/pyrite`, so change `WorkingDirectory` and `ExecStart` if it's elsewhere, and add Claude Code's folder to the `PATH` line if `which claude` names another. Copy them to `~/.config/systemd/user/`, then run `systemctl --user daemon-reload` and `systemctl --user enable --now pyrite-sweep.timer pyrite-run.timer`. Anywhere, `cron` can start the same two commands from the Pyrite folder, such as `15 5 * * * cd ~/pyrite && .venv/bin/python tools/pyrite.py sweep`.

How much the run does, and which model does it, are set under **Settings** on the dashboard, in **Daily run** and **Claude**, or in `search.toml`: `triage_per_day` and `tailor_per_day` under `[run]`, and `model` and `effort` under `[claude]`. Without a `[claude]` line, Claude Code uses its own default for it.

```toml
[claude]
model = "opus"   # a name or alias Claude Code knows
effort = "high"  # low, medium, high, xhigh or max
```

## Pausing the daily runs

**Pause** under Settings › Daily run holds the board check and the daily run, such as once you've taken an offer or over a holiday, so they don't read the boards or use your Claude plan. Give the day to start again, or leave it empty to pause until you press **Start them again**. While they're paused, `pyrite sweep`, `pyrite run`, `pyrite discover` and `pyrite inbox` say so and do nothing, which is what a scheduled task, timer or cron job runs into, so nothing about the schedule itself changes. A `pyrite run` already waiting its turn asks again when that comes, and holds too. A held board check still makes a backup once a week, so a long pause doesn't leave you without a recent copy or push out the ones from before it. `--anyway` runs one once from a terminal, and the dashboard's own run buttons still work. The status line at the top says the runs are paused, and till when, and on the day a pause runs out **Runs back on** on To do says they start again. The Offer page offers it once you've taken an offer.

## What the daily run judges and tailors

Two scores under `[run]` in `search.toml` go by a posting's score. A posting the board check scores under `min_score` isn't stored at all, so it never reaches Prospects. A judged posting that scores under `tailor_min_score` is tailored after the rest, unless you picked it or added it. Neither is on the Settings tab: both are under **Score limits** in Roles you want.

Both limits count on points for skills. A title that matches a role type is worth 25, a senior word 5 or 10, a place 10 if it's remote or 15 if it's local, and the skills under `keywords` in `[scoring]` up to 40. A blank workspace has no skill points yet, so its two limits start at 25: raise them once you've added yours under **Advanced** in Roles you want. `pyrite doctor` and **Needs you** on the Profile tab say when `min_score` is out of reach of every posting with your settings as they are, and when a plain match falls under it because nothing else adds points.

**Judging.** The run reads up to `triage_per_day` new postings and gives each a fit verdict, with one sentence of why, which shows as **Fit** on the job's panel and on its card:

| Verdict | Means | What happens |
|---|---|---|
| **Strong** | It would plausibly clear a recruiter screen: the core of the job matches your record | Moves to Being tailored |
| **Good** | Most of the job matches, with a gap you can address | Moves to Being tailored |
| **Stretch** | A real shot, with one significant gap | Moves to Being tailored, after the better fits |
| **Skip** | Wrong level or field, a hard requirement you can't meet, a location that doesn't work, or a posting that asks for what a scam does | Passed, with the reason on its timeline. **Undo pass** puts it back |

Your own picks come first, then postings you added, then those whose deadline is within `decide_days`. Next come the best ones in your area, up to half of `triage_per_day`, so a morning full of fresh remote postings doesn't push them out. Half is the least they get, not the most. Places they don't need go to postings that name only your town, with no state, since that may be yours, and then to the rest, in Priority order. A job outside your area goes ahead for its deadline only of others outside it, and the one or two with the best scores are judged each run while any wait, so a really good one is found within days. The field report says how many of the ones it judged were in your area. Set **Points for a job in your area** to 0 under Settings › Daily run (`near_points` under `[freshness]`) and none are kept, though the report still counts them. A posting whose firm deadline has gone by, that's **Too low to bother** on pay, or that has one of your [dealbreakers](prospects.md#dealbreakers), isn't judged unless you picked it. Nor is one Claude can't judge, with no text or with two answers that held no clear verdict: it waits under **Your call** on To do, and the field report names it. The report counts what your dealbreakers held back and names the newest three, each with why and a link to the job.

**Tailoring.** The run then writes up to `tailor_per_day` drafts from Being tailored: your picks first, then postings you added, then the ones closing within `decide_days`, then strong before good or not yet judged, then by Priority. A stretch fit you haven't picked, or a posting that scores under `tailor_min_score`, goes after all of those, so it takes one of the day's drafts only when they leave one. A draft that has failed the assay `fix_attempts` times is left alone until you ask for it again, and one with a dealbreaker or marked **Possible scam** for more than a word that may be one's until you pick it. So is a draft whose documents couldn't be built, such as a PDF that didn't read back whole, even one you picked, since Claude rewriting it can't fix that: fix what the message says and **Check again**, or use **Tailor this one first** after the failure to have it rewritten anyway.

**Your pick.** **Tailor this one first** on a job (**Tailor it anyway** on one held back), or **T** in its panel, marks it as yours. It shows **Your pick** on its card. The next run judges and writes it ahead of everything else, an earlier pick included, whatever its score, pay, verdict, dealbreakers or failed tries. Adding a posting yourself isn't picking it: it shows **Added by you**, and a run judges and writes it after your picks and ahead of the boards' postings, whatever its score, pay or deadline, but a stretch fit still goes after the better ones, and a dealbreaker holds it back until you pick it. `pyrite queue` lists what the next run will work on, in this order.

**When Claude fails.** A posting or draft that Claude stops on with an error, such as when it's overloaded, is left for the next run, and its timeline keeps what Claude said. The field report counts and names them. When a run did some of its work and lost the rest, one marked line opens the report, such as "3 of 4 drafts couldn't be written: Claude couldn't be reached. Check your internet connection, then run it again.", and **Tailor these now** says it first too. A run in which every call to Claude failed counts as a failed run, and so does a **Tailor these now** that Claude failed on every time, so the status line, the notification and `pyrite run` say it failed.

A failed run's field report opens with one marked line, such as "The run failed at 7:00 AM: Claude was overloaded. Nothing was lost.", and a next step that fits the cause: run it again later when Claude was overloaded, sign in under Act now on To do when Claude Code isn't signed in, or wait until your plan's limit lifts, with when if Claude said. What the run did, and what Claude said, is folded under it. **Judge** on To do and the status line give the cause and the step only. A draft Claude had begun to change when it failed goes back as it was. A run that finds Claude Code signed out stops there, and its report counts what it did before.

**When time runs out.** A run takes two hours at most. Its field report then opens with how many postings and drafts wait for the next run, and a draft blocked on one try has the rest of its tries then.

**Stopping a run.** Ctrl+C on `pyrite run`, or a stop from systemd, launchd or `kill`, ends the Claude run it has going as well, and the run shows as stopped at once, so the next one can start. A board check stopped partway keeps the boards it had saved, and doesn't count as a full look at them. A run started with `nohup` still goes on after its terminal closes. A run whose process is gone without a word, as after a restart, shows as stopped as soon as Pyrite sees its process has gone, even if another program has since been given the same process number, and one whose process is still going shows as running however long it has been quiet, as when a laptop slept through it.

## Signing in to Claude

A sign-in to Claude Code lasts a few weeks, however much you use it, and then ends. Until you sign in again, no mail is read through Claude and nothing is judged or written.

**To do** then says **Claude is signed out** under Act now, with **Sign in to Claude**. The same button is on the status line, on the mail row of the Sources tab and under **Settings › Claude**, which is where to find it before you've used Claude here. It opens Claude's own approval page in the browser of the computer Pyrite runs on. Approve it there, and nothing needs typing: Pyrite sees no password, only whether it worked. **Open the page again** starts afresh if you closed it.

**A scheduled run** that finds Claude signed out opens that page by itself and sends one notification, if the sign-out is what stopped it or its mail check. The page waits for up to a day, so one opened early in the morning can be approved when you get there. It's opened once for each time Claude is signed out, only if Claude has worked here before, and never for a run you started. **When Pyrite itself needs a look**, under **Settings › Dashboard › Notifications**, turns off both the page and the notification.

**Once you've approved it**, Pyrite does again what the sign-out stopped: it checks mail, and starts today's daily run if that failed for it, under the limits it always has. A run from another day or a tailoring batch isn't started again, and nothing is while the daily runs are paused.

**Before it ends**, To do says which day it may, from three days ahead, so you can sign in again before a run is lost. Claude Code gives the last day a sign-in can end and may end it up to three days sooner, so Pyrite goes by the earliest.

In a terminal, `claude auth login` does the same, and the dashboard notices within a minute. None of this shows where Claude Code uses an API key or another provider, since signing in wouldn't change that.

## Locking down the daily run

`pyrite run` is the daily run with its limits built in. The code does every step that changes anything: it records each verdict, makes each folder, builds the documents and runs the assay. Claude is started once per posting to judge it, with no tools at all, and once per application to write it, able to read only that application's folder and change only its `resume.md`, `cover-letter.md` and `notes.md`. It never gets a shell or web access, so an instruction hidden in a posting has nothing to reach, and a posting can't have it read another application's notes and name in a letter the other companies you're talking to. A judging reply that holds two verdicts counts as none, rather than taking the last, which a posting could write for Claude to copy. Your fact bank and the rest of `profile/`, the database and the workspace's `.claude/` settings are denied outright, so even a workspace `.claude/settings.json` that allowed more couldn't open them to a run, and if anything drafts are judged by changes while one is written, the run puts that draft back and stops. Judging gets Pyrite's own possible-ghost and scam-sign markings for each posting, outside the posting's fence. The run says what it's doing before every Claude call and every build, so a long job never looks stopped while it works. Its instructions are `tools/pyrite/triage.md` and `tools/pyrite/tailor.md`, and the field report is written by the code from what the run did.

A writing run gets everything it needs in its prompt: `profile/facts.md`, `profile/run-notes.md`, `profile/approved-terms.txt`, the model documents the run notes name in backticks (a folder means its `resume.md`, `cover-letter.md` and `notes.md`; a file path means that file; with none named, your master resume and letter; with no resume among them, your master resume too), the job's `posting.md` and any draft already in its folder. That saves the six or seven turns a run used to spend reading them, each of which re-sent the whole conversation. The posting goes in fenced as job-board data, as it is everywhere else, and so does anything a run wrote after reading a posting: a draft, its notes, an interview brief, and the fact checker's findings that quote them. They go back to the next run as data, never in Pyrite's own voice. A fence can't be closed from inside, however its closing tag is spelled: with attributes, a zero-width space, fullwidth brackets or `&lt;`. **Refresh resume** gets the same.

### When your profile changes during a run

After each draft, a run looks at what drafts are judged by: your approved sources, such as `facts.md`, `approved-terms.txt` and your resume, the rules under `[guard]` and your name in `search.toml`, and `run-notes.md` apart from My roles. If any changed while Claude was writing, the run puts that draft back as it was and stops, since the draft was written against facts that no longer hold. Its field report, or the status line for **Tailor these now**, says what it did first and how many drafts wait for the next run. Saving any other setting, or a new file in the folder, doesn't stop it. The status line at the top says which files changed and, for `facts.md`, `approved-terms.txt` or `search.toml`, what the change lets drafts say that they couldn't before. The job's timeline keeps it too.

An edit of your own on the Profile tab is the usual cause, so the status line offers two answers:

- **I made this change** clears the warning. The job's timeline keeps that you said so.
- **I made it, run Claude again** (or **I made it, tailor again** after a tailoring batch) clears it and starts the same run again. It waits while the other writing run is going.

Neither changes a file: what drafts may say is decided by the files under `profile/`, and a change that loosened them asked for its code when it was saved. A line that appeared under **Confirmed lines** in `facts.md` is the exception, since only the dashboard writes one, after its code: unless the dashboard wrote it during the run, or it's been taken off since, either answer first asks for the same code ([Confirming with a code](profile.md#confirming-with-a-code)), which is what shows you confirmed it rather than an agent. If you didn't make the change, look at the Profile tab's History before starting another run. To avoid it, leave those files alone while a run or tailoring batch is going.

## The older way

The older way is a Claude Code session of your own following `tools/pyrite/daily_run.md`. That session has a shell, so its rules are only instructions, and its limits are yours to set. If you use it, give it permissions that:

- allow the `pyrite` commands it needs: `queue`, `discover`, `job`, `triage`, `folder`, `finish` and `brief`
- allow edits only under `applications/` in your workspace
- deny edits to `profile/`, `data/` and this repository, and deny web access

Either way, the code holds two lines by itself. Only `pyrite finish` can mark a draft ready, and a draft changed after it passed is flagged on the dashboard.

## Claude usage

The **Sources** tab shows what the Claude runs Pyrite started have used: Claude calls, time, tokens and cost, for the last 7 days and all time, and for each kind of run. Each time Pyrite asks Claude is one call, so a daily run makes one for each posting it judges and each try at a draft. `pyrite usage` prints the same numbers. **Settings › Claude** shows the last 7 days and all time with a button to the table, the status pop-up at the top has the last 7 days in a line, and **Go to** (Ctrl+K) finds it as **Claude usage**.

### Before and after a run

Pyrite advises and you decide: it says what a run is likely to spend, and never stops one or changes a limit for it unless you set [a limit on Claude calls](#your-limits-on-claude-calls) yourself.

- **Before.** Every button that starts a Claude run says, in the question it asks first and straight after the question itself, about how many Claude calls it makes, worked out from what's waiting and your limits: "About 6 to 26 Claude calls: 6 postings to judge, up to 5 drafts at up to 4 calls each." Up to 4, since a draft gets a first try, up to two fixes when the assay blocks it, and one pass to clear warnings. A limit of yours that would stop the run is said with it. Under what the run does, what the last run of the same kind used ("Last time: 14 Claude calls, under a minute, about 112k tokens"), or "No earlier run to go by" when there's none, and the last 7 days. A run on one job, such as **Refresh resume**, says only the last 7 days. **Tailor these now** with no run of its own goes by the drafting part of the last daily run ("The last run's drafting: …"), or says "No earlier Tailor these now to go by". Buttons that start without a question, such as a web search, say it in a line beside them. The **Judge** item on To do leads with the range too. Last, each question says what the run sends to Anthropic: in one short sentence where the full list is long, with any note true only now, such as the git note, and a pointer to [What leaves this computer](privacy.md#each-claude-run), which has the full list.
- **Under the limits.** **Settings › Daily run** says the most calls a run can make with the numbers you've typed, saved or not: every posting it may judge, every draft at its every try, and the skill look-up when that's on. Most runs make fewer.
- **After.** The field report ends with what the run's own calls used and the last 7 days' ("Used 14 Claude calls, under a minute, about 112k tokens; in the last 7 days, …"), and **Tailor these now** says the same beside its result. A draft that's tried again has **Asked Claude again** on its timeline, since each try is a call of its own.

These are estimates. A call's size depends on the posting and on what the assay finds, and a run you started at the same time as another, such as a **Refresh resume** while the daily run goes, is counted to its own kind.

- **Counted:** every Claude run Pyrite starts, including runs that failed: the daily run's judging and tailoring (`pyrite run`, **Run Claude now** and **Tailor these now**), Refresh resume, Refresh cover letter, Draft again, Application questions, the notes under Reaching out, Interview prep, checking mail through the Gmail connector, industry outlooks, employer research, skill-age research, Import facts and Interview me on the Profile tab, and the AI usage review. An industry outlook none of whose points cited a page Claude found counts as failed.
- **Not counted:** a Claude Code session of your own, such as the older way of running the daily run from `tools/pyrite/daily_run.md`, since Pyrite doesn't start it.
- **Cost** is Claude Code's own estimate at API prices. On a Claude plan it isn't a bill. Claude Code reports it only when a run ends, so a run stopped for running out of time has no cost: its tokens are counted from the messages it printed, and the cost shows with a **+**, since it leaves that run out.

### Your limits on Claude calls

Two limits under **Settings › Daily run › Limits on Claude calls**, both off (0) until you set them, and never set by Pyrite. They're `max_calls` and `max_calls_week` under `[run]` in `search.toml`.

- **Stop a run after this many Claude calls** ends a run once it has made that many.
- **Skip runs once the last 7 days made this many** skips a run when the last 7 days have already made that many Claude calls, counting every kind Pyrite started, as **Settings › Claude** counts them, except those that never reached the model because your plan's limit or credit was used up, Claude Code wasn't signed in or couldn't start, or the model isn't one it knows. A run that reaches it on the way stops there too. Older calls fall out of the 7 days, so runs start again on their own.

They hold the daily run, whether the schedule, **Run Claude now** or `pyrite run` started it, and **Tailor these now**. `pyrite run --anyway` runs while the daily runs are paused, and still keeps to them. **Refresh resume** and the other buttons for one job ask you every time, so the limits don't hold them, though their calls count towards the week's.

**Stop** on [the dashboard](dashboard.md) ends a run the same way. A run asks before each call, never in the middle of one, so it stops between steps: a draft it wrote has been checked, and one that passed keeps its warnings rather than spend a call clearing them. The field report then starts with why and what waits: "Stopped at 20 Claude calls, your limit for a run; 3 postings to judge and 2 drafts wait for the next run." A skipped run says "Skipped: the last 7 days made 52 Claude calls, over your limit of 50 a week, so this run made none", and what waits. A draft the assay blocked on a try, whose next try the limit left for the next run, is named apart from the drafts that are simply blocked, and its timeline says so, since the next run tries it again without a Refresh. Before you start a run, its question says when a limit would cut it short ("Your limit stops it at 20 Claude calls"). Once the week's limit is reached, To do's **Judge** item says so and offers no **Run Claude now**, since the run would make none.

While the week's limit holds, the field report, **Judge** and the status line say about when it lifts, such as "until about Tue Dec 22": the day enough calls are over 7 days old for a run to make one. A run on one job started meanwhile counts too, so it can put that off. **Run Claude now** and **Tailor these now** then read "(limit reached)", and pressing one says why instead of asking.

The question of a run on one job, which the limits don't hold, says when it's past your weekly limit, or could take you past it: "You're past your weekly limit of 15 (17 so far); this one-job run isn't held by it." `pyrite doctor` has a line for the limits, "4 a run, 15 a week", or the most calls a run can make when none is set.
