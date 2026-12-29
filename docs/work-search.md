# Work search for unemployment benefits

[All of the guide](README.md) · Inside: [How applications are tracked](inside-tracking.md)

Commands use the Windows path `.venv/Scripts/python.exe`. Elsewhere, it's `.venv/bin/python`.

Most states pay unemployment benefits only to people who look for work each week, and set how many work search activities a week that takes: applications, contacts with employers, job fairs, workshops at a job center. Some ask that a few of them be contacts with employers, and every state asks you to keep a record it can ask to see. The **Work search** tab keeps that record and counts each week against your state's rule.

Pyrite never files anything with the state and never certifies a week for you. You still claim each week with the state yourself, and the state's own pages decide what counts.

## Turning it on and off

Work search is for people claiming benefits, so a new workspace starts with it off: no **Work search** in the rail, no count of the week and nothing about it on the to-do list. **Settings › Work search**, **I'm claiming unemployment benefits**, turns it on, which is `claiming = true` under `[work_search]` in `search.toml`, and off again. Off, nothing you logged is deleted: switch it back on and the record is as you left it. **Go to** still finds the tab while it's off, and the tab says where to turn it on. Saving the first day of a claim or a number a week, as `pyrite worksearch rules --use` does, turns it on too, and `pyrite worksearch` still lists the record, saying it's off.

A workspace made before there was a switch has no `claiming` line, and keeps Work search on, since it may hold a claim's record. Turn it off in Settings if you aren't claiming.

## The rule

The rule is `[work_search]` in `search.toml`, which the tab's **Your state's rule** panel sets. Once a weekly number and the first day of your claim are saved, the panel is one line, and **Change** opens it and the lookup again:

```toml
[work_search]
per_week = 3                  # activities each week
employer_contacts = 1         # how many of those must be contacts with employers
other_activities = 0          # how many must be something else, such as a workshop or a skills test
week_starts = "sunday"        # the day the state's benefit week starts
claiming = true               # whether you're claiming: false hides the tab
claim_start = "2026-11-01"    # the first day of your claim
state = "Wisconsin"           # read from home under [location] when left out
```

Most states that split the week ask only for some contacts with employers, and the rest can be anything, more contacts included. Set `other_activities` only when yours asks for a few that aren't: a week with every activity an application then falls short of it. `employer_contacts` and `other_activities` together can't be more than `per_week`.

Weeks are counted from the week `claim_start` falls in, and activities before that day don't count. Without it, the tab shows the last eight weeks and their counts, but calls none met or short, says nothing of how many more a week needs or of its last day, puts nothing in the rail and nothing on the to-do list, since those may be weeks you weren't claiming. Without `per_week`, the same, and with a `claim_start` in a week still to come, until that week. A new workspace starts with neither set, and the example's numbers are made up.

The state is the one you set, or else the state of home under `[location]` ([Miles from home](prospects.md#miles-from-home)), or else the state under `[market]`.

### Looking it up

The button that looks it up, such as **Look up Wisconsin's rule with Claude**, has Claude find your state's rule on the web: how many activities a week, how many must be with employers and how many must not, the day the benefit week starts, and short points on what counts, what records to keep, registering with the state's job bank, and who doesn't have to search. Like the Industries tab's outlook and the local tax lookup, it's a Claude run with web search and fetch and nothing else, started in an empty folder rather than your workspace. Nothing about you goes in but the state's name. Plain code then keeps only the points, and the rule, that cite a page the run opened or its searches listed, so a number from memory is dropped. That can't prove a page says what Claude read in it, so open the sources before relying on it. It uses Sonnet unless **Work search rules** under **Models for the smaller jobs** in Settings › Claude names another, which is `model` under `[work_search]`, and takes a few minutes. The tab checks back while it runs.

Nothing it finds is saved to `search.toml` until you click **Use this rule**, which sets `per_week`, `employer_contacts`, `other_activities`, `week_starts` and the state, with `source` and `checked` saying where and when it came from. Some states set the number by area or by claimant, and some count differently in the first weeks: when the lookup finds no single number, it says so. What it couldn't tell stays as you had it, and the line beside the button names it, such as *It doesn't give the week's first day, so yours stays: Monday.* Once you change the rule by hand, or the number a week is still your own, the panel no longer names the state's page as its source.

When the last lookup for your state found something other than the rule you've set, a line beside the rule says so, with both, until they agree. Your rule isn't changed: open the lookup's sources, then use its rule or keep yours.

## What counts by itself

Pyrite counts these from what it already has, so you don't log them twice:

- **An application**: a job you marked **I applied**, on the day you applied, as it was where you sent it, with its posting's link as where you applied. One you added yourself has no way of applying recorded, so fill that in on the state's form. Its result is where the job stands: one you turned down after an offer says **Offer, declined**, since a state may ask whether you refused work.
- **A contact with an employer**: each note you logged with **Reached out**, on the day it names, and to whoever you wrote it to. With no one named, what you wrote is its note.
- **An interview**: each round you added on a job, on the round's day, once it has come: a round with a time later today counts once that time has come. A round still to come isn't counted, so a week is never credited with an interview that hasn't happened. Rounds at one employer on the same day are one interview, even for two of its jobs, or with its name spelled two ways, as *Contoso, Inc.* and *Contoso*: both names are then shown. Days from before you updated to the version that does this stay as they were counted, a second spelling as a second interview, since you may have certified those weeks: if one is a copy, take it off. A workspace that was new with it has no such days. A **Take-home** round counts as a skills test, not an interview. A round set for after the job closed, such as one later on the day you withdrew, or after you took an offer, never happened, so it isn't counted, even once the job is open again.

Moving a job to **Interviewing** doesn't count as an interview by itself: the day you pressed the button isn't the day you interviewed. A job there with no round is listed at the top of the tab, so you can open it and add the round with its day. Until you do, it isn't counted. Logging the interview here does as well, on the day you pressed **Interview** or a later one. One you log for an earlier day counts, but leaves the job listed, since it may be another interview, and one on the day of a round takes that round's place and settles no other job there. A round booked before you were rejected, withdrew or took an offer, for a time after it, isn't counted, and the tab names it. It stays so when you **Reopen** the job. Where only the day the job closed is on record, or the round has no time, a round that day counts. If it was held, take it off the job and add it again.

Each shows the job it came from, and opens it. To change one, change the job: taking a round off takes its interview off the record, and **Edit** under **More** changes the day you applied. One you took off stays off on its new day. **Undo** of **I applied** forgets that, so pressed again, the application counts. For what the job can't undo, such as an application marked sent by mistake, **Take off** beside it takes it off the record and leaves the job as it is. **Undo** puts it back, and the job's timeline says both. Two applications to one posting, tracked as two jobs, are named at the top of the tab, since they count as two, with **It was one application** and **I applied twice**. Either answer [settles it everywhere](dashboard.md#recorded-twice), and names any past week it changes here, since you may have claimed that week. Logging an application or a contact Pyrite already counts, at the same employer on the same day, says so, so you can take the copy off, and so does changing one you logged to match. The other way round too: recording an application, moving its day or logging **Reached out** says so once when you've logged the same here, though either may be a second one, so both count until you take one off. Logging an interview or skills test Pyrite counted from a round, at the same employer on the same day, says so too, and yours is counted in its place, with what you wrote, rather than both. Logging a second interview at one employer on a day you've already logged one is refused: change the first instead. Taking a day's interview off keeps it off whichever of that day's rounds you later delete or move.

## Logging the rest

**Log an activity** records what happened outside Pyrite: an application made in person, a call, a skills test or take-home assignment, a job fair, a workshop at the job center, a networking event, a post on a professional site, an update to your resume or a profile, a search of job listings. Each has the day, which is today unless you pick another, what you did, the employer or event, the position, how you made contact, who you contacted and how to reach them, what came of it and a note. The state asks who you contacted, so an application, a contact or an interview needs the employer. Anything else needs its name somewhere, such as the job fair's, or a note saying what it was.

An application, a contact and an interview count as contacts with employers. Everything else counts as not with an employer, a skills test or take-home included, though it's done for one, since the states that ask for a few activities of another kind tend to count it among those. If yours counts it as a contact with the employer, log it as a contact.

The tab reads the record again each minute while it's open, and after a change to a job, so it keeps up with the day. While you're in one of its forms, that waits.

**Change** edits one you logged, and **Take off** takes it off the record, with **Undo** to put it back. Taken off, it's kept, so `pyrite worksearch undo` can put it back later too.

## Weeks

Each week shows how many activities it has against the rule, and how many with employers and not when the rule asks for some, such as *4 of 5 activities, 3 with employers (2 needed), 1 of 1 not with employers*. Past what the rule asks, it gives the count and what was needed. A week that meets the rule is marked met, and one that ended without meeting it is marked short. The week your claim begins in counts from that day: what you did earlier that week is listed under it as not counted. The rail shows this week's count beside **Work search** once a rule and a claim are set and the claim's first week has come.

Two to-do items keep a short week from slipping by:

| Item | When it shows |
|---|---|
| **Work search** | This week is short of the rule and ends in two days or less. It says what it still needs |
| **Work search** | Last week ended short, for the first two days of the next, when most states ask you to claim it. Log anything you did that Pyrite doesn't know |

## Saving the record

**Save as a spreadsheet** downloads every week's activities, back to the first on record, oldest first, as a CSV file a spreadsheet opens. That includes weeks the tab doesn't show, from before your claim or longer ago than the last eight weeks, since a state can ask about an earlier claim. If the state wants only this claim, delete the rows before it. For each activity it has the week, the day, what you did, the employer or event, the position, how, the contact, the result, your note, and whether Pyrite counted it from a job or you logged it. Copy it onto the state's form, or keep it as your record. A cell that starts with `=`, `+`, `-` or `@` is written with a `'` first, so a spreadsheet shows it as text rather than running it, and so is text after a semicolon or a line break, where some spreadsheets start a new cell.

## The command

```bash
.venv/Scripts/python.exe tools/pyrite.py worksearch
```

lists the rule and the last four weeks, with each activity and its number, then any posting counted as two applications, and any job in Interviewing with no round, whose interview isn't counted until its day is, and any round set for after its job closed. `--weeks 8` lists more.

```bash
.venv/Scripts/python.exe tools/pyrite.py worksearch log --kind job_fair --employer "County job fair" --how "In person"
```

logs an activity, today unless `--day` gives another. `--kind` is one of `application`, `contact` (the default), `interview`, `assessment` (a skills test or take-home), `job_fair`, `workshop`, `networking`, `post` (on a professional site), `resume` (a resume or profile updated), `listings` (job listings searched), `job_center` and `other`. `--position`, `--how`, `--contact`, `--result` and `--note` fill in the rest. `worksearch remove 3` takes activity 3 off, and `worksearch undo 3` puts it back. One Pyrite counted is named in the list with its job, as `[job 12, applied-12]`, and `worksearch remove applied-12` takes it off by that name.

```bash
.venv/Scripts/python.exe tools/pyrite.py worksearch export record.csv
```

saves the record as a spreadsheet in a new file, or prints it with no file named. As `pyrite export` does, it never writes over a file that's there, since last week's may have your notes in it, or into Pyrite's folder or your workspace's own. Give each week's file its own name, such as `record-2026-12-05.csv`.

```bash
.venv/Scripts/python.exe tools/pyrite.py worksearch rules Wisconsin
```

looks the rule up as the tab's button does, for the state named or else the one Pyrite reads from your settings, and prints what it found with its sources. `worksearch rules --use` then saves it under `[work_search]`, as **Use this rule** does.

The demo shows a few made-up activities and logs nothing.
