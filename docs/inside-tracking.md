# How applications are tracked

[All of the guide](README.md) · [How it works](how-it-works.md)

Once a posting is in Pyrite it's a job, and the job keeps the record of what happens to it. This page explains how that record is kept: the stages and who may move a job between them, what **I applied** freezes, how a posting added twice is told apart from a second application, why a job's number is never reused, and how deadlines, interviews, offers, the numbers and the work search log read from the same record. The rule behind all of it: Pyrite records and advises, and you act. It never applies, never writes to an employer, and never decides for you that something happened. [Applying and after](applying.md) and [Work search for unemployment benefits](work-search.md) explain the buttons; this page is about what they do underneath.

## What's stored where

Everything lives in the workspace's `data/pyrite.db`, a SQLite file, and in each application's folder under `applications/`. [`store.py`](../tools/pyrite/store.py) holds the schema in `SCHEMA`.

| Where | What it holds |
|---|---|
| `jobs` | One row per job: the posting as the board gave it, the score, the status, a date stamp for each milestone (`ready_at`, `applied_at`, `response_at`, `interview_at`, `offer_at`, `closed_out_at`), the day you applied and the day it closed as they were where you were (`applied_day`, `closed_out_day`), which the page and the spreadsheet show for anything stamped with either, such as a reply recorded as the application was (`jobDay()` in `app.js`, `companies.day_came()`), the next step and its date, your notes, a closing date you set (`closes_on`), the offer's terms (`offer_terms`) and the fingerprints of what was sent (`sent_files`) |
| `events` | The timeline: one line per thing that happened, with its time, a kind and a detail |
| `rounds`, `people` | Interview rounds and the people on a job ([`interviews.py`](../tools/pyrite/interviews.py)) |
| `work_search`, `work_search_off` | Work search activities you logged, and the ones Pyrite counted that you took off the record |
| `applications/<folder>/`, or `<folder>/` in `archive/`, `in-progress/` or `old-drafts/` there | The saved posting, the drafts, the built documents and, once sent, `sent/` |

## The stages, and who can move a job

`store.STATUSES` lists every status, in the order a search goes:

| Status | The dashboard calls it | |
|---|---|---|
| `new` | Prospect | open |
| `shortlisted`, `needs_fix` | Being tailored | open |
| `ready` | Ready to send | open |
| `applied` | Waiting to hear | open |
| `responded`, `interviewing`, `offer` | Replied, Interviewing, Offer | open |
| `accepted` | Accepted | closed, the one good ending |
| `rejected`, `ghosted`, `withdrawn`, `passed`, `closed` | as named ("posting closed" for `closed`) | closed |

`store.ACTIVE` is the open ones. Moving to any other stamps `closed_out_at` and clears the next step.

Nearly every move goes through `store.set_status()`; the exception is a board check closing a prospect whose posting has gone, and reopening it, which write the status directly. `set_status()` writes the status, stamps each milestone the job has now reached (only the first time, so a second click doesn't move the date) and writes a timeline line. What differs is who may call it, and for what:

| Who | What they can set |
|---|---|
| You, on the dashboard | applied, passed, ghosted, withdrawn (`server.USER_STATUSES`); **Got a reply**, **Interview**, **Offer**, **Rejected** on a job you sent (`server.HEARD_BACK`), or **Rejected, but encouraged**, the same status with a sign logged on the company (`companies.encourage()`); **Accept this offer**, **Reopen**, **Undo pass**, **Back a stage**, **Tailor this one first**; and `closed` with **Posting is gone** on a job you haven't sent (`tracking.posting_gone()`) |
| You, at a terminal | `pyrite status`, any status but the assay's two (`cli.SETTABLE`) |
| The assay | `ready` and `needs_fix`, through `pipeline.finish_job()`. These are `store.CHECKER_ONLY`, so Ready always means the draft on disk passed |
| A triage verdict | `new` to `shortlisted`, or `passed` for a skip, in `pipeline.apply_triage()`, which refuses any job ever sent |
| A board check | `closed` for any job not yet sent whose posting is gone (a `posting_down` line says so); `passed` for an unsent job whose firm deadline has gone by and that no board you watch lists, or whose closing date you set (the daily run checks that too); `ghosted` for a sent job whose posting has been down long enough |
| Mail | nothing |

The last row is deliberate: a match only adds a `reply_detected` line to the job's timeline, since a sender can be forged and a match can be wrong, and a false rejection would quietly close an application and bend the reply rate. Any status change or a dismissal settles the flag (`store.possible_replies()`). One logged with the button on an email, or over a waiting one that reads as what's logged, takes the email's own time (`store.reply_sent()`, #909). `status_changed_at` stays at the press, since mail is read from there on. [How reply detection works](inside-mail.md) has the matching.

### Moving back

Three things move a job backwards, each narrower than the last:

- **Undo** ([`tracking.py`](../tools/pyrite/tracking.py) `undo()`) takes back the last status button within `UNDO_MINUTES` (10), if nothing has moved the job since. The page names the move it takes back, by what the press answered (`keep_undo()`), so another window's later one stays. A press that moved nothing answers null and offers no Undo, and an undo that names null is refused, while one that names nothing, from an older page or a script, takes back the last. The panel offers **Undo I applied** for as long as that holds (`undo_takes_applied()`). It restores every field `before_change()` saved and deletes the timeline lines the button wrote, so the move leaves no trace in the numbers or the work search log. A round added right after **Interview** goes with it, and the message with Undo names both, unless you've changed the round since or added another (`add_round()`, `undo_takes_round()`, #867). Undo of **I applied** leaves `sent/` as it was before the press. It commits first and deletes the copies after (#701), since until then they may be the only copy of what you sent; one a stop leaves behind has nothing on record, as [below](#when-sent-and-the-database-disagree). It's refused once the job has rounds or people.
- **Back a stage** (`back_a_stage()`) works only from Replied, Interviewing or Offer, and goes to the stage the timeline says came before.
- **Reopen** (`server._reopen_target()`) brings a closed job back: a sent job to Waiting to hear, one that was an offer when it closed, taken or not, to Offer, a draft to Ready only if the assay's last pass still covers the files on disk.

Going back to an earlier open stage clears the stamps it undoes (`store.undone_milestones()`): if Interviewing was a misclick, there was no interview to count. Reopening a closed job keeps what it reached, since that did happen.

## The timeline

A job's `events` are its history in plain words, shown newest first. A status move writes a line whose kind is the status; everything else has its own kind, such as `sent_copy`, `reached_out`, `reply_detected` or `posting_down`, named for the page in `words.EVENT_NAMES`. The detail says why: a triage reason, the assay's errors, or your note.

Lines are added, not rewritten, except that Undo removes the lines of the move it takes back and an application recorded for an earlier day has its line dated that day. The timeline is also data: Undo pass reads the status before the pass, a board check tells its own ghosting from yours by the line's opening words, and failed fact checks are counted as `needs_fix` lines since you last asked for the job.

## What "I applied" does

You send the application yourself, on the employer's site, then press **I applied**. What it keeps has to be the draft you saw pass, so the first time, before anything is recorded (#645):

- It's refused while anything is writing or building the draft (`refresh.unsettled()`): a rewrite, a run, or a check. So is a draft a stopped run left half written, until Check again puts the earlier one back. The question is asked inside a write transaction that lasts until the copy is recorded (`drafthold.free()`), so nothing can start on the draft in between. `pyrite status <id> applied` asks the same.
- The page sends which files the pass it showed you covered, by hash. If a file or a source has changed since, other than one the question named, nothing is recorded and it says which (`server._as_seen()`). It also sends the verdict it showed (`verdict`, from `pagestate._verdict_key()`), so a draft a check has blocked since, or found something new in, is refused too. An open panel follows on the page's next look (`look()` in `app.js`), keeping what you're typing and where.

Then `set_status(..., "applied")`:

1. Stamps `applied_at` with the day given (`tracking.day_sent()`), or else now, and keeps that day here in `applied_day`, which every page shows (`appliedDay()` in `app.js`), moves the timeline line to it and sets the next step to **Follow up**, `follow_up_days` under `[run]` later.
2. Calls `store.freeze_sent()`, which copies what went to the employer into the folder's `sent/`: `resume.md`, `cover-letter.md` and `answers.md` (`SENT_SOURCES`) and the built `_Resume_` and `_Cover_Letter_` documents (`SENT_BUILD`), nothing else. The copies go into a staging folder moved into place only once every file is in it, so a copy that fails half way, as when Word holds a lock, can't leave a partial `sent/`: it says which document couldn't be copied, and nothing is recorded. Each copy is made read-only and its SHA-256 fingerprint goes into `sent_files`, and a `sent_copy` line says how many were kept.

From then on the job is frozen: `finish_job()` won't rebuild it, or move it for a verdict that was still being reached when it was sent, triage and the run's `queue()` leave it alone whatever its status says, and neither the dashboard nor `pyrite status` will refresh its draft, autofill for it, or put it back among prospects. `store.sent_changes()` compares the folder against the fingerprints, and the panel says **Changed after sending** when they differ; **Got it** records the folder as it is now in `sent_ack`, so the warning returns only if it changes again. Picking **The copy in sent/** as what you sent does the same (#703), since the draft in the folder is then known not to be it.

Documents become a record the moment they leave: if Globex calls in three weeks, you need the resume they're holding, not one a later run rewrote. So `applied_at` is permanent: a job that has one stays sent, and **Reopen** puts it back to Waiting to hear, never earlier. A second application to the same company is a new job with its own folder.

### When `sent/` and the database disagree

The database holds the fingerprints of what was sent and `sent/` holds the files, so a stop between the two, Undo, an older database put back or a file changed by hand can part them. One rule in `store.freeze_sent()` settles every case (#670, #673, #694):

- **What the database has on record is what was sent.** When `sent/` isn't that, `store.sent_drift()` says so on the job's Documents tab, with a button that puts the files back from wherever ones with those fingerprints still are: `sent/`, the folder or a copy set aside. If they're nowhere, only you can say that what's there now is what you sent.
- **With nothing on record, a copy in `sent/` may be what you sent, whoever made it**: after an older database is put back, or a stop as **I applied** was being recorded, only you know (#694). To do, the Ready to send page and the job all say it's there and from which day (`store.kept_copy()`), so you don't apply twice. When it's the same as the draft, the page asks only the day: the copy's own, which it sends as no day at all, today or another (#734). When it isn't, **I applied** raises `store.WhichSent` and the page asks which you sent, as `--keep draft` or `--keep sent` says on the command line. When Pyrite's own copy is what's recorded, the day on record is the one its files give, not today (`_kept_at()`, #721), and the question says which. A copy made by hand can keep the day it was written, so that one is recorded as sent today, as the draft is.
- **Pyrite knows its own copies.** `.sent-by-pyrite.json` (`store.MADE`) lists the fingerprint of every file Pyrite has put in `sent/`. It's written before the copy takes its place and only ever added to, so a stop can't leave a copy it doesn't know. It's how the job says "Pyrite kept a copy", and how one recorded as applied to without a draft doesn't show Pyrite's old copy as what went.
- **What's kept is one draft, whole.** The copy that gives way is moved to `sent-set-aside-<date>/`, never deleted, and the timeline names the folder. Undo moves it back.

An unsent job's old `sent/` doesn't make its folder a record: a check judges it as the draft it is (`checks.check_application()`'s `sent`).

### Applications made outside Pyrite

A day before today also has the next mail check read back to it (`store.read_mail_back()`, no more than `MAIL_BACK_DAYS`), since the checks made meanwhile had nothing on record to match a reply to (#770). A day before `first_seen` is refused unless the request says `anyway`, which the page sends once you've said so. **Edit** puts the day right with `tracking.move_day_applied()`: every stamp that was only that day moves with it, such as the closing day of an earlier application, along with the timeline line and a follow-up still at its own date, and Undo puts them all back.

**I applied without a draft** and the Add a posting form's **Already applied** go through `tracking.record_applied()`. It takes the day you give, no more than `OLDEST_YEARS` (5) back, stamped at noon UTC, which falls on that calendar day across the US. It doesn't freeze the folder, since whatever draft is there isn't what you sent. An outcome added with it (`record_outcome()`) is dated the day it was sent, the only day on record, so an interview from months ago doesn't land on this week's work search log.

## One posting, one application (issue #315)

Adding a posting you already have, with **Already applied** ticked, could mean you applied again, or that you're telling Pyrite about the application it has. The rule settled in #315 is that it's a new application in only two cases:

1. **The job was deleted entirely and added again.** Nothing of the old one is left.
2. **The application is the same, but the posting is new.** The employer put the role up again under another link, and you sent to that one.

Anything else is the one application on record, most often one you closed in Pyrite, as **Withdrawn**, while it was still live with the employer, who has now got in touch.

The code reaches each case through how it recognizes a posting. [`postings.py`](../tools/pyrite/postings.py) `tracked_posting()` compares company, title and link, after `same_posting()` strips what a shared link picks up on the way (`utm_` tags, `?gh_src=`, Workday's `?source=` and locale, #365 and #391) from the link while keeping any parameter that names the posting. Without a link, the same company, title, place and text is the same posting.

- **Case 1** goes through `tracking.remove()`, which deletes only a job you added that has no folder; any other job stays on record. Once it's gone the link is tracked nowhere, so adding it again makes a new job with its own application.
- **Case 2**: a different link isn't the same posting. `tracked_by_role()` sees the same company, however its name is spelled, and title, and raises `SameRole`, the form asks whether it's the same job listed twice or another opening, and **Add it anyway** makes a second job and a second application. Another company or title at the same link is asked about the same way (`may_be_tracked()`).
- **Otherwise** `add_posting()` hands the existing job to `tracking.readd_applied()`:

| The job you have | What happens | Answer |
|---|---|---|
| Never sent | The application is recorded on it | `recorded` |
| Sent, then closed in any other way, such as withdrawn, ghosted or posting closed | That application is put back, at the outcome given or Waiting to hear, keeping the day it was sent; anything it reached is dated that day | `moved` |
| Still open, an offer you took, already at that outcome, or rejected | Left as it is | `kept` |

The rejection case is #371: a rejection came from the employer, not from closing the job in Pyrite, so re-adding doesn't overturn it, and the toast says to change it on the job if it's wrong. `recorded` and `moved` can be undone from the toast, with the same `before_change()` and `keep_undo()` a status button uses.

It matters because the reply rate divides by applications, and one application counted twice skews every number after it.

Two jobs on record for one posting are found by [`recorded_twice.py`](../tools/pyrite/recorded_twice.py) `pairs()`: both sent, with one link by `postings.same_posting()`, or one employer, title and full text with links that don't name two postings on one site. To do and Work search both ask from it, and nothing is joined until you answer (#942). `answer()` keeps the job still open over a closed one, gives it the other's first reply and interview, its rounds, and its next step where it has none of its own, sets `joined_to` on the job put aside, and keeps in `meta`, as `joined:12`, what `undo()` needs to put it all back. Two you say were two applications are kept there too, as `applied_twice:12:40`.

Every count and list asks for applications as `store.SENT`, which leaves out a job with `joined_to` set, and a test holds the condition to `store.py`. `store.EVER_SENT` has both, for what's kept whichever it is: folders and backups. `store.application_of()` gives the job that is the application, for a link or a role met again. `set_status()` and the page's actions refuse the other. When the job that was kept is removed, `store.forget_job()` makes the other the application again.

## Job numbers are never reused

`jobs.id` isn't `AUTOINCREMENT`, so SQLite alone would give the next job the number of one just deleted from the top. Jobs are deleted in one place, `tracking.remove()`, which goes through `store.forget_job()`, which keeps the highest number ever removed in `meta` as `removed_job_high`. A board check, Add a posting and `pyrite seed` all take a new job's id from `store.NEW_JOB_ID`, an SQL expression for one past both the highest job and the highest ever removed.

Things outside the row still name a job by number: the work search record's `applied-12`, a link, a note. A reused number would point those at another job, so a new posting could inherit an activity you took off the record. The expression is worked out inside the `INSERT` itself, so a board check and the dashboard adding at the same moment can't take the same number.

## When a posting comes down after you applied

Each board check looks at which postings each board still lists. Once none of a job's listings is up, `discover._close()` stamps `posting_closed_at` and logs `posting_down`, but changes the status only of a job you haven't sent (`CLOSED_BY_SWEEP`: new, shortlisted, needs_fix, ready). A sent application keeps its status: the employer stopped advertising, not reading. An empty feed closes nothing, since that's more likely an outage.

`settle_gone()` marks a sent application **ghosted** once its posting is down and `ghost_after_down_days` under `[run]` (`DEFAULT_GHOST_AFTER_DOWN_DAYS`, 14; 0 turns it off) have gone by since the last thing that happened, and only while `waiting_on_gone()` holds: still Waiting to hear, with no next step of your own. `ghosting()` works out that day and what it's counted from, for To do, Waiting to hear and the board check alike. Flagged mail you haven't dealt with holds it back too, since it may be the reply. The line starts "The posting came down", which is how `store.ghosted_by_board_check()` knows the board check made that call. If the posting returns, `_reopen_if_closed()` puts a job the board check ghosted back to Waiting to hear and one it closed back where it was. A job you marked ghosted yourself is never touched.

## Deadlines

Boards have no closing-date field, so [`deadline.py`](../tools/pyrite/deadline.py) `for_job()` works one out, in this order: a closing date you set on the panel (`closes_on`, always firm), else the `**Deadline:**` line a tailoring run wrote in `notes.md` after reading the whole posting, else the posting's own words. A deadline is firm unless it's worded as a floor, as in "accepted at least until", which says how long a posting stays up rather than when it comes down. [Applying and after](applying.md#deadlines-and-what-to-check-before-applying) lists the phrasings.

Deadlines matter only before you send. `discover.settle_expired()` passes on an unsent job once its firm deadline has gone by, unless a board you watch still lists it and the date isn't one you set, and only once: after **Undo pass**, the `Passed automatically` line tells it to leave the job alone. `discover.gate()` keeps a board check from storing a posting already expired. A floor that has passed shows **May close any day** for `FLOOR_GRACE_DAYS` (14) and never passes on a job. Neither does a closing date with no year (`deadline_gone`), which shows as passed, nor one in words that may be about something else (`deadline_unsure`), which shows **May close any day** and isn't moved up for it.

## Interview rounds, people and calendar files

Rounds and people go only on a sent application (`interviews._sent()`).

A round has a day, an optional time, a kind from `interviews.KINDS` and who it's with. `sync_next_step()` makes the next round to come the job's next step. It replaces only the automatic **Follow up** or a step a round set (remembered in `meta` as `round_step:<id>`), never one you wrote, and clears a round's step when a change to the rounds leaves none to come. As the hours go by, `move_on()` puts the next round in place of one that's over, each time the dashboard reads its state (`offers.move_steps_on()`), so the second of two in a day follows the first. With none ahead nothing clears it, so on an application still waiting to hear it then stands for the follow-up it replaced (`pagestate._chase()`, `store.log_outreach()`). `earlier_rounds_text()` gives your **How it went** notes from every round at that employer, however its name is spelled, to the next interview prep brief there.

People are the recruiter, the hiring manager and anyone else on the job. `add_person()` refuses an address at an applicant tracker or job board, since those send for many employers. `addresses()` hands the rest to reply detection over IMAP, so mail from an outside recruiter's own address counts as about this employer. The Gmail path doesn't pass them on yet ([How reply detection works](inside-mail.md#how-a-message-is-matched-to-a-job)).

**Calendar** (`interviews.calendar()`) builds an `.ics` file: a round with a time is a `ROUND_MINUTES` (60) event at its local time, and anything else, such as a dated next step, is all day. Pyrite doesn't touch your calendar; it hands you a file to open in it.

## Offers and Accepted

**Offer** moves the job to `offer`. The terms come later from the employer, so [`offers.py`](../tools/pyrite/offers.py) `save()` keeps what you write down as JSON in `offer_terms`, checked by `clean()`: a base by the year or the hour (a year's base under `FLOOR`, 1,000, is refused as an hourly rate in the wrong box, and so is one whose comma doesn't part thousands, such as 98,50), bonus and equity in your words, a start date and an answer-by date. `follow_answer()` makes the answer-by date the next step, **Answer the offer**, unless you wrote one or a round is ahead. `step_again()` works it out afresh when you clear your own step or the job is open again.

**Accept this offer** (`accept()`) moves the job to `accepted` and changes nothing else, and refuses while another accepted offer stands (`taken_now()`). It doesn't withdraw your other applications, because withdrawing is something you tell each employer. The Offer page and a **Wrap up** to-do item (`offers.orders()`) list what's still open, and `wrap_up()` records it once you've told them: every application in play to withdrawn, or every unsent draft to passed. Applying anywhere after accepting starts a new search (`standing()`).

## Outcomes and the numbers

The key numbers come from the stamps, worked out each time the dashboard loads in `pagestate.build_state()`. The **response rate** is jobs with `response_at` or an interview, over jobs with `applied_at`, and a rejection stamps `response_at`, since it's still hearing back. The **reply rate** counts only replies, interviews and offers: a rejection isn't progress, and ghosted applications sit beside it, never inside it. An interview is one held or booked, as `interviews.interviewed()` counts them, so a round you add to a job still waiting to hear counts as a reply. **Median days to reply** runs from the day you applied to the day of `response_at`, in calendar days as **Replied** counts them, and leaves out an earlier application, whose reply is stamped with the day it was sent (`interviews.reply_known()`). The funnel counts each job once, at its stage now.

The stamps, not the status, carry the history: a job that interviewed and was then rejected keeps its `interview_at` and still counts as an interview. So does a job with an interview round held, whether or not you pressed **Interviewing**: `interviews.interviewed()` is the one answer to whether an application got you an interview, for the numbers, the Companies and Industries tabs, the spreadsheet, ranking and triage. A take-home test isn't one, and nor is a round called off when the job closed. Your applications' spreadsheet says one ended *after an interview* only where a round was held, or where none is on record (`interviews.none_held()`). That's why going back a stage clears stamps and reopening doesn't.

Outcomes feed ranking too: [`outcomes.py`](../tools/pyrite/outcomes.py) reads a rejection before any interview as the resume not clearing a screen, lowers another opening at that employer, and tells triage which applications were turned down that way and which got replies. [How postings are ranked](inside-ranking.md) has the numbers.

## The work search log

Most US states ask people claiming unemployment benefits for a weekly record of their search. [`worksearch.py`](../tools/pyrite/worksearch.py) builds it mostly from what the jobs already hold.

**The rule** is `[work_search]` in `search.toml`, read by `rule()`: `per_week`, `employer_contacts`, `other_activities`, `week_starts` and `claim_start`. Claude can look the rule up, but `vet()` keeps only what cites a page the run opened or its searches listed, and nothing reaches `search.toml` until you click **Use this rule**. `found_else()` says where the last lookup of the same state differs from the rule set, leaving out what it couldn't tell.

**What counts by itself** comes from `_from_jobs()`: an application on its `applied_day`, with the posting's link and its status as the result, or **Offer, declined** when you withdrew with an offer on record (`_result()`); a contact with an employer for each **Reached out** line, on the day the note names, with its year, to who it names, or with its words as the note when it names no one; an interview for each day an employer had rounds, on that day, once it has come, and for a round with a time today once that time has (`_round_activities()`). It's the record the user certifies to the state, so it's dated by what happened, not by a button, and by the day it was where you were then, since a stamp in UTC falls on another day in another time zone (`store.day_of()`): moving a job to **Interviewing** adds nothing by itself, and a job there with no round is listed by `undated()` so its day can be added. An interview you logged by hand at that employer, on any day since you applied, settles one such job (`_settled()`): the one of the position it gives, or with none, the one moved nearest that day. Rounds at one employer on one day are one interview, whichever of its jobs they're for and however its name is spelled (`interviews.employer_key()`, which is `util.company_key()`, and from `interviews.one_name_from()` on, the day this version first ran on the database, kept once in `meta` by the step to version 5, so an earlier week, which may be certified, stays as it was counted; a new database has none, and every day is by the one name), a **Take-home** round is a skills test, a round set for after you were rejected, withdrew or took an offer, and on the job by then, never happened, and an interview or skills test you logged on the same day at the same employer takes the round's place rather than counting twice; a second interview logged at one employer on one day is refused. `interviews.round_state()` is the one rule for which rounds were held, here, in every count and in a company's last contact (#766). It reads each ending and reopening from the job's timeline, so a round that fell while the job was closed stays called off after **Reopen** or any later status, and one since then counts. It goes by the round's own time and the moment of the closing, or by the day alone where either has no time: a closing given only a day is stamped at noon (`store.noon()`). A closing stamped with the day applied is an earlier application's, added after it had ended, so its day isn't known and it calls nothing off; ghosted is a guess, so nor does that. `called_off()` names the rounds left out. An application is named for its job (`applied-12`), an interview for its day's first round (`round-7`), and a contact for its timeline line, so changing the job changes the record. For what the job can't undo, such as an application marked sent by mistake, **Take off** writes the name and the day to `work_search_off`, so a later activity of the same name on another day still counts. When the day an application was sent is put right, or that's undone, `redated()` takes the note to the new day, so one off the record stays off. A day's interview taken off is noted under each of its rounds' names. `interviews.off_with()` says which rounds a note takes off: those under the same spelling of the employer's name, and any added since. One that was there already under another spelling was an interview of its own when the note was made, so it stays on. `interviews.release_rounds()` moves the note to the rounds it covers when the round it's under is deleted, moved to another day or removed with its job, so the day never comes back under another round's name. Activities you log go in `work_search`, and one taken off keeps its row with `removed_at` so it can come back.

`logged_too()` is the other half of the note `add()` gives: whether a job's application, or its last **Reached out** note, is one you logged by hand on that day at that employer. `after_action()` puts it in the answer to the press that recorded it, and the page says it once.

`weeks()` judges a week met or short only once `per_week` and `claim_start` are both set and the claim's first week has come, since earlier weeks may be ones you weren't claiming. `reminders()` adds a to-do item when this week is short with `REMIND_DAYS` (2) or fewer left, and for two days after a week that ended short. Pyrite never files anything with the state or certifies a week: it keeps the record, and you claim.

## Filling the form, never sending it

[`fill.py`](../tools/pyrite/fill.py) builds a `fill-sheet.md` from your profile and the tailored resume, and [`workday.py`](../tools/pyrite/workday.py), experimental and off unless `search.toml` turns it on, types it into a Workday form while you watch. Both refuse a sent job, and autofill refuses a draft the assay hasn't passed as it stands (`workday.refusal()`). The only footer button autofill presses is one that saves, continues or goes to the next page: `is_safe_button()` refuses any label matching `COMMITS` (submit, apply, send, agree, accept, consent, certify, acknowledge, sign, authorize). No code path submits. You review each page, click Submit, and then press **I applied**.

## A worked example

Alex Rivera, the fictional candidate in `example/`, follows one posting from first sight to an offer. Call it job 42.

1. **Nov 4.** A board check finds *Staff Firmware Engineer* at Globex Automation and stores it as `new`. Say the posting closes on Nov 20: a firm deadline, shown as **Apply by Nov 20**.
2. **Nov 5.** Triage calls it a strong fit (`shortlisted`). Tailoring writes the folder, `finish_job()` builds the documents and the assay passes them (`ready`).
3. **Nov 9.** Alex applies on Globex's site and presses **I applied**. `applied_at` is stamped, **Follow up** is set for Nov 16, `sent/` gets read-only copies of the resume, the letter and their built documents, and the work search log gains `applied-42`. The deadline no longer matters.
4. **Nov 11.** Alex writes to the hiring manager and logs **Reached out**. The follow-up moves to Nov 18, a week after the last contact, and the log gains a contact with an employer.
5. **Nov 17.** The inbox check spots mail from Globex and adds a `reply_detected` line; the status stays. Alex reads it, an invitation, and presses **Interview**: `response_at` and `interview_at` are stamped and **Follow up** goes. Nothing joins the work search log yet: no interview has happened.
6. Alex adds a **Technical** round on Dec 2 at 10:00 with the firmware team, and the recruiter, Jordan Lee, at an address on example.com. The round becomes the next step, **Calendar** gives an `.ics` file, and over IMAP Jordan's mail now counts as about Globex. On Dec 2 the round joins the work search log, in that week.
7. **Dec 3.** Alex writes **How it went**. No round is left to come, so the round's step clears, and the notes will reach the next prep brief for Globex.
8. **Dec 10.** Alex presses **Offer** and writes down a base of `158000` a year, answer by Dec 18, which becomes the next step **Answer the offer**.
9. **Dec 15.** Alex presses **Accept this offer**: job 42 is `accepted`, and its work search result reads **Hired**. An Acme Robotics application is still Waiting to hear, so **Wrap up** stays on the to-do list until Alex tells Acme and presses **Withdraw** beside it.

Had Globex taken the posting down after step 3 with nothing heard, a board check would have marked job 42 ghosted 14 days later, and put it back if the posting returned. If Acme called after all and Alex re-added its posting as **Already applied**, `readd_applied()` would put that one withdrawn application back rather than count a second.
