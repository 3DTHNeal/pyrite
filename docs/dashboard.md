# The dashboard

[All of the guide](README.md) · Inside: [How the dashboard is built and guarded](inside-dashboard.md)

`tools/pyrite.py serve` runs it at <http://127.0.0.1:8787>. It only listens on this machine. `tools/pyrite.py open` opens it in your browser, or says how to get in where there's no browser to open, starting it in the background first if it isn't running, and replacing it if it holds the port but has stopped answering. If another program holds the port, it says so and closes nothing.

On Windows, double-click `Pyrite.cmd`, which runs `open`, and on a Mac `Pyrite.command`, or on Linux `Pyrite.desktop`, which do the same.

To start it at login, put a shortcut to `.venv\Scripts\pythonw.exe tools\pyrite.py serve` in your Startup folder, with this folder as its working directory, or on Linux use `tools/pyrite/systemd/pyrite-dashboard.service`.

Commands use the Windows path `.venv/Scripts/python.exe`. Elsewhere, it's `.venv/bin/python`. A command written short, as `pyrite open`, here or in what Pyrite says, is `.venv/Scripts/python.exe tools/pyrite.py open`, run in Pyrite's folder.

To stop it, `pyrite stop`, or **Stop the dashboard** on the Profile tab. [Looking after Pyrite](upkeep.md) covers stopping, backups, moving and troubleshooting.

### The dashboard's key

Only a browser that holds Pyrite's key gets anything from the dashboard. Without it, the page loads but says how to get the key, and nothing is shown or changed. A browser that had the key and lost it keeps nothing either: the page drops what it had drawn and the copy in its storage as soon as the key is refused, and only what you typed and hadn't saved stays, in the notice, for you to copy. That keeps out other programs and other people's accounts on this computer, and any web page a research run is steered to.

The launchers and `pyrite open` hand your browser the key the first time they open the page, and the browser keeps it for about a year, so a bookmark to <http://127.0.0.1:8787> works after that. `pyrite serve` prints the link with the key in it. `pyrite demo` prints its link too, and opens it in your browser unless you add `--no-browser`; the locked page reminds you to open that link if you started the demo.

For a phone or another computer that reaches the dashboard by a name under `allowed_hosts`, run `pyrite key` here. Open the link it prints once on that device, with the name it reaches this computer by in place of `127.0.0.1`. Keep that link to yourself, because whoever has it can use the dashboard. If it gets out, `pyrite key --new` makes a new key, and every browser then needs the launcher or the new link again. The key is kept in `~/.config/pyrite/dashboard-key`, outside your workspace, so no Claude run can read it.

To use another port, such as for a second copy of Pyrite with its own workspace, set it under `[dashboard]` in `search.toml`. `serve`, `open`, the launchers and the systemd unit all use it, and `serve --port` overrides it for one run:

```toml
[dashboard]
port = 8790
```

A rail down the left names every view: **To do** first, then **Pipeline** with each of its stages under it, **Prospects**, **Companies**, **Closed**, **Industries** and **Work search**, once it's on ([Turning it on and off](work-search.md#turning-it-on-and-off)), then the **Setup** views, **Profile**, **Sources** and **Settings**, and last **Help** ([Help](#help)).

Each shows a count where one helps, such as how many things need you beside To do, **Pipeline** opens the board with every stage side by side, and a stage under it opens that stage's own page ([The stage pages](#the-stage-pages)). To do also has the key numbers on one line beside its name, each with its detail in a tooltip.

On a narrow screen the rail becomes a strip of views across the top. When a window is too narrow for every column, Prospects moves Role type, then Signals, then Posted under each title, as many as it takes to fit, so the Tailor and Pass buttons at the right never cover them. Role type moves too when long titles are short of room.

On a phone's width each posting is a block instead: its title, then company, place and pay, its marks, and its Priority beside **Tailor** and **Pass**. Search stays on top there, over a box with the groups by place, Sort and **Filters**, which holds the rest, with how many are set. A short window, such as a laptop's at 200% zoom, keeps the filters there too. **How these work**, among the filters, says what each limit keeps and what Priority, **Tailor** and **Pass** are. [Prospects by place](prospects.md#prospects-by-place) and [The map](prospects.md#the-map) say what the groups and **Map** show.

The bar along the top holds one line of status, **Go to**, **Add a posting**, and **Update available** when there is one, or **Restart to update** when the code has changed since the dashboard started ([Updating Pyrite](#updating-pyrite)). The status line says what's running, or when the boards were last read and how many problems there are, such as a failing source, a run that failed or one that may be stuck.

When the page loads, it shows at once what it showed last time in this browser, and the status line says **Loading the latest** and how old that copy is, until the dashboard has worked out the page anew. That takes a few seconds after a restart. The copy is kept in the browser's storage for the dashboard's address, for one workspace at a time, and clearing that site's data removes it. A search too large for that storage, at about 1,000 jobs, isn't kept.

Click the status line for the whole story and the two run buttons. It names each failing source, up to three, with what went wrong, and **Open Sources** goes to the rest.

It also says how many of the postings the boards list your filters leave out, and why, such as *1,100 by title, 60 by location and 20 below the score floor*, since "0 new" alone reads the same on a quiet day as when every title misses your role types.

After a change to your filters, it says how many postings left out before were read again because the change lets them in, and after an update that mended one of Pyrite's own rules, how many were read again for that. While the Census list that measures miles from home couldn't be downloaded, it says that places were judged by name alone.

The Sources tab says the same for each board, in plain text rather than grey when a board's postings are all left out.

**Go to**, a magnifier on a narrower screen, or Ctrl+K (⌘K on a Mac) from anywhere, finds a job, a view, a section of Profile, a setting, a page of this guide or one of the top bar's actions by a few letters of its name, and goes there. Each word you type has to start a word of the name, or of where it is: `firm` finds every firmware job, `cit ind` finds Settings › Cities and industries, and a stage or status such as `applied` finds the jobs at it.

Jobs most worth your time come first. A setting opens at its own panel, so `pause` goes to **Pause** on Settings › Daily run. With nothing typed, it lists the views and actions. A run that can't start now, such as in the demo, isn't offered.

The dashboard labels its parts in plain words, and [Words Pyrite uses](words.md) says what each means. Rest the mouse on a job's fit, or move to its card with the keyboard, and one line says what that fit is, with Claude's reason. The word **assay** in a draft's verdict says its own, and opens that page. The code and these docs sometimes use the prospector's name each started with:

| On the dashboard | Also called | What it is |
|---|---|---|
| To do | Sluice | Today's to-do list: what needs you, most urgent first |
| Field report | | The summary each Claude run leaves at the top of the to-do list, ending with what the run's Claude calls used |
| The stages under Pipeline | Yield | How many jobs are at each stage now, each counted once. Closed has its own count below |
| Pipeline | Claims | Jobs you're working: being tailored, ready, applied and beyond |
| Ready to send | Nuggets | Drafts that passed the assay and are ready to send |
| Prospects | | New postings you haven't judged yet |
| Companies | | The employers interested in you and the ones you're interested in, with what's new and what's been done at each ([Companies](#companies)) |
| Closed | Tailings | Jobs that are closed out: an offer you took, passed, rejected, ghosted or taken down, and prospects [your filters left out](profile.md#rescore-now), which **Left out by your filters** shows apart. Each shows when it closed and the note you gave then, and the tab can be searched and filtered by outcome |
| Sources | Veins | The job boards Pyrite reads, whether each is working, any posting that fits whose text couldn't be read, a board that has stopped listing any, and how many of each one's postings your filters leave out. Under the table, [the ones left out for what they say](prospects.md#left-out-for-what-the-posting-says), with **Keep it**. At the bottom, **Claude usage**: what Pyrite's Claude calls have used, for the last 7 days, all time and each kind of run |
| Check boards now | Pan | Reading the boards and checking mail. The command is `pyrite sweep` |
| Fact check | Assay | The checker that decides whether a draft is ready |

The icons follow the same metaphor, reading each stage as a step in a fire assay. Each one appears beside its stage in the rail, at the head of its Pipeline column and at the top of the job panel, and a large faded one fills a view with nothing in it, such as an empty Closed tab. A stage with no jobs greys its icon out.

![The stage icons: a gold pan, an anvil, a streak plate, a furnace, a crucible, a balance, a cupel and a tarnished crystal](images/icon-set.png)

| Icon | Stage | Why |
|---|---|---|
| Gold pan | Prospects | Panned from the boards and not judged yet |
| Anvil | Being tailored | The resume and letter are being forged |
| Streak test | Ready to send | Passed the test that tells gold from fool's gold: pyrite's streak is greenish black |
| Furnace | Waiting to hear | In the fire, out of your hands |
| Crucible | Replied | Something is melting |
| Assay balance | Interviewing | Being weighed. The small gold bead outweighs the big crystal, as it would: gold is nearly four times as dense |
| Cupel and prill | Offer | The bead of real gold left at the end of an assay |
| Tarnished crystal | Closed | Fool's gold, set aside |

The crystal beside the name glints now and then, and throws sparks while a run is going: pyrite's name comes from the Greek for fire, because it sparks when struck against steel. With reduced motion turned on in your system, it holds still. `art/icons/build.py` draws every icon and the pixel wordmark, and its README says how.

The colours mean the same thing everywhere, on the to-do list's tags, on cards and in Prospects:

| Colour | Means | For example |
|---|---|---|
| Brass | Something to act on | The main button, the view you're on, the count of things to do, a key number that needs you |
| Red | It stops you or is urgent | **Blocked**, **Possible ghost**, a deadline within two days |
| Orange | Worth acting on soon | **Follow up**, **Upcoming**, **Work search**, **Recorded twice**, **Possible reply**, **Rework**, **Reposted** once, a deadline within `decide_days`, **Has a date that's passed**, a [flag](prospects.md#flags) that costs points or is a dealbreaker |
| Teal | Information | **New listing**, **Your call**, **Reach out**, **How it went**, **Gaps to answer**, **Your pick**, a preferred city or industry, **Rare near you** |
| Green | Good news | **Send**, **New**, a strong or good fit |
| Grey | For reference | A deadline still weeks away, **May be a repost**, **Added by you**, a flag at 0 points |

The page follows your system's light or dark setting.

Two buttons, under the status line at the top, start a run without waiting for the schedule:

- **Check boards now** reads the job boards and checks mail, as the scheduled board check does. Reading the boards uses no AI. With Gmail as your mail, the mail check is a Claude Code run that reads your mail through the Gmail connector, which uses your Claude plan, and the line beside the button says what it sends. [Scheduling and Claude runs](schedule.md) sets both up to run by themselves.
- **Run Claude now** judges the new postings and tailors the best, as the daily run does. It uses your Claude plan, so it asks first. The question leads with about how many Claude calls it would make, and whether a limit you set would stop it, then says what the run does, what the last run used and the last 7 days' ([Before and after a run](schedule.md#before-and-after-a-run)), and last, in one sentence, what it sends to Anthropic, with Help's [What leaves this computer](privacy.md#each-claude-run) for the full list. While postings wait to be judged, the **Judge** item on To do has the same button.

A third, **Tailor these now**, sits in the **Being tailored** column of the Pipeline board and at the top of that stage's page. It has Claude write every draft in the daily run's line, without judging new postings and without the daily run's limit, and its result shows under the status line at the top. It uses your Claude plan, so it asks first, and the question says how many drafts it would write. Like the daily run, it leaves alone a posting whose deadline has passed or that one of your dealbreakers holds back, unless you picked it, and a draft that has used up its fix attempts; **Tailor this one first** on that job gives it another go.

Every other Claude button, such as **Refresh resume** or **Interview prep**, asks the same way, its estimate first and what its run sends last, and one that starts without asking, such as a web search, says both in the line beside it.

The status pop-up ends with the last 7 days of Claude calls and **See Claude usage**, which opens the table on the **Sources** tab.

A run goes on in the background, shows its progress in the status line while the crystal beside the name throws sparks, and refuses to start while one of its kind is already going. The Claude run and the tailoring batch also refuse to start while the other is going, since both write drafts. The demo starts none of them.

**Stop** sits beside the progress of a board check, a Claude run or a tailoring batch: in the status pop-up, on **Being tailored** and on To do's **Judge** item. The run ends once the step it's on is done, and a step with Claude can take up to 15 minutes.

- No draft is left half written. The run says that you stopped it and what waits, and the next one picks that up.
- A board check you stop keeps what it read, closes no job, and says nothing of the boards it didn't get to.
- It isn't counted as a failed run, and nothing starts it again but you or the next day's schedule.
- A rewrite of one draft has no Stop: it ends by itself, with 20 minutes for Claude in all.

When the tailoring batch ends, the page says how many drafts are ready to send and how many are blocked, by name when there's only one, and Being tailored, once empty, has **Ready to send**.

A run that stopped because a file under `profile/` changed while it wrote offers **I made this change** in the status line: [When your profile changes during a run](schedule.md#when-your-profile-changes-during-a-run) says what it does.

## The to-do list

**To do** lists what needs you, most urgent first, and each item opens its job, at the tab its row below names and otherwise at Overview.

What can't wait leads. In order:

1. A possible scam or reply, an interview today or tomorrow, an interview's or offer's next step, and anything closing within two days.
2. The drafts to send, the morning's main action.
3. The rest of the week's interviews, and offers to answer, under **Upcoming**, the rounds just over under **How it went**, and the jobs that heard back with nothing dated under **Set a day**.
4. Blocked drafts, which one edit can make ready to send today, and what else closes within `decide_days`.
5. The postings waiting to be judged.
6. What setup still needs.
7. What's due, such as a follow-up.
8. What else needs fixing or a decision.
9. What can wait, in the order of the table below.

The key numbers beside its name each have a tooltip: **ready to send** counts what To do lists under **Send**, drafts whose pass still covers them and whose posting is still up, and its tooltip says how many of them have something worth a look, how many more to check again and how many more came down.

The Pipeline board still has every job at its stage.

The number beside **To do** in the rail, and in the browser tab's title, which names the view too, counts what needs a decision now.

Once Pyrite has written a draft, what **Finish setup** still lists is told apart: a grey dot beside the number, whose tooltip says how many setup items there are, rather than part of it. Before the first draft, finishing setup is what there is to do, so it's counted in the number.

| Item | When it shows |
|---|---|
| **Possible scam** | A posting you haven't sent has a scam's tells, with the sentence, or mail about hiring has them ([Reply detection](mail.md)) |
| **Possible reply** | Mail that looks like a reply to an application, marked as a likely rejection or response, with **Read its text** to see its start. Each email is listed once, with every job it may be about, and **Dismiss** settles it on all the jobs named. A job opens at Overview, where the mail and its other buttons are. Only your buttons change its status. Until you log what it says or dismiss it, the job isn't also listed under **Follow up**, **Posting down**, **Gone quiet** or **Reach out**, since the mail may be the answer |
| **Act now** | An interview round is today and hasn't started yet, with its time and where its prep brief is. Or you're interviewing or have an offer, and the date on a **Next step** of your own has come. Or a file under `profile/` can't be read, which leads the list and opens Profile, where it says what to do ([Profile](profile.md)) |
| **Send** | A draft passed the assay as it is now and its posting is still up. Every one, in [the order to send them](#the-order-to-send-them). One that passed with warnings is tagged **Worth a look** with how many. It opens the job at Documents, on the draft, with the posting and the files to upload at its end |
| **Check again** | A ready draft's files, or the sources and rules it was checked against, changed after the assay passed it ([The assay](assay.md)) |
| **Upcoming** | An interview round in the next 7 days, with its day and time, kind and who it's with. It opens the job's **Documents** at its interview prep brief, unfolded, once one is written, and otherwise at **Interview prep**, which has one written, even for a job still waiting to hear. Or a **Next step** of your own in the next 7 days on a job that heard back, unless a round that week covers the job. Or the day an offer needs your answer by, whatever else is booked: it's first on the list the day before, then under **Act now** until you answer |
| **Set a day** | A job that heard back has nothing dated to come: a reply with no next step, an interview with no day, an offer with no day to answer by, or a round that's over with no next one. An interview opens **Add a round** with the day in focus, an offer opens at its terms, and a reply at **Next step**. **Read their email** has the text of the mail you logged it from, which may say the day. Once you've taken an offer, **Wrap up** covers these |
| **How it went** | An interview round is over, today or in the last two days, and has no notes yet. It opens the job at the round, whose **How it went** keeps what was asked and how it went for the next prep brief |
| **Blocked** | The draft failed the assay. It says what to do first, then why, and opens the job at Documents. [A blocked draft](#a-blocked-draft-on-to-do) has the rest |
| **Closing soon** | A prospect or a job being tailored closes within `decide_days`: tailor it or pass ([Deadlines](applying.md#deadlines-and-what-to-check-before-applying)) |
| **Judge** | Prospects has postings a Claude run would judge, as one item counting them. With more than a run takes, it says how many it judges and which go first: near deadlines and jobs in your area, so not quite the order of Prospects, which it opens. **Run Claude now** beside it starts a run as the status line's button does, asking first, since it uses your Claude plan. [While a run is going](#judge-while-a-run-is-going) it stays where it was |
| **Your call** | A prospect Claude can't judge: it has no text, or Claude answered twice without one clear verdict. Runs leave it to you, so it takes no other posting's place. With no text, paste it in with **Edit**, under **More**, which scores it again, or **Pass**: there's nothing to tailor to until then. Several with no text are one item, which opens Prospects on them (**No text to judge**, under Show). With text, read it yourself and use **Tailor a resume next** or **Pass** |
| **Finish setup** | Something in your workspace is still the example's or blank, the same findings as `pyrite doctor`. Or the boards list postings and your search has never kept one, with why they're left out. Or you imported a resume and haven't yet drafted fact lines from it, written them by hand or said **Not now** ([Starting from the resume you have](documents.md#starting-from-the-resume-you-have)): it opens Import facts with the resume in its box |
| **Wrap up** | You took an offer, and applications are still in play or drafts haven't been sent. It opens the Offer page ([When an offer comes](applying.md#when-an-offer-comes)) |
| **Follow up** | You applied or heard back, and the date on its **Next step** has come, 7 days after applying unless you changed it (`follow_up_days`). Not while an interview is ahead: it's back once that has passed with nothing written of it |
| **Work search** | This week's [work search](work-search.md) is short of your state's rule in its last two days, or last week ended short, in the first two days of the next |
| **Recorded twice** | Two jobs you've sent are the same posting, so every count has two applications ([Recorded twice](#recorded-twice)) |
| **Posting down** | The posting of a job you sent came down, with when it will count as ghosted |
| **Draft closed** | A board check found the posting of a draft ready to send gone, so it moved the draft to Closed. It's named here for three days. It comes back by itself if the posting does, or use **Reopen** |
| **Rework** | A draft you haven't sent was written before you answered one of its gaps, or something its notes ask you to check. One that's ready has this as a mark on its **Send** or **Check again** item instead, with **Got it** beside it, so it's listed and counted once |
| **Gone quiet** | Nothing heard `quiet_days` after applying, or after an interview you wrote up, and no interview ahead: mark it ghosted, or send one last note |
| **New listing** | The three best postings from the last 7 days with no repost on record |
| **Reach out** | Applications one to three days old with no note to the hiring manager logged, as one item |
| **Gaps to answer** | A requirement has come up as a gap in three applications or more |
| **Other mail** | Mail since you applied that may be about an application, by its sender and subject ([Reply detection](mail.md)). However much there is, it adds one to the number beside To do |

### Recorded twice

One posting can end up on record as two jobs you've sent, such as one a board listed and one you added by another link to it. Pyrite names two that share a link, or the same employer, title and full text, and asks which it was. Two numbered postings on one site, such as one for each city, aren't asked about.

- **It was one application** keeps the one still open. Of two still open, or two closed, it keeps the one that got further, or else the one you sent first. The day of the other's first reply or interview goes to the one kept, so your reply rate still has it. The other leaves the lists and every count: the numbers, the company's page, the spreadsheet and [Work search](work-search.md). It keeps its folder, its sent copy and its timeline, which says which job is the application. If a past week of your work search record changes, the message names it.
- **I applied twice** leaves both as they are, and you aren't asked again.

The rounds of the job put aside go to the one kept, with their notes, and so does its next step where the one kept has none of its own. When it has, the message says what stayed behind.

When both have reached an interview or an offer, only **I applied twice** is offered. **Undo** in the message puts everything back, and so does **Undo** on the panel of the job that was put aside, whenever you like. That job is in no list: its number in the kept job's timeline, under **Activity**, opens it.

### The order to send them

In every list of them, a deadline within 5 days (**Settings › Dashboard › Closing soon within**, `decide_days`) goes first, soonest first, then postings that look live, before any marked **Possible ghost** or not seen by the last full board check, then strong fits before good and stretch, then by Priority. A draft Claude never judged goes with the good fits. One closing later than that waits its turn, and its line gives the date.

A draft whose place your settings read as closed to you, such as “Remote - TX” when you live in Wisconsin, goes after all of those, however soon it closes. The place is read afresh each time, so this holds for a draft written before the posting or your settings changed. Any draft outside your area, that one or one you'd move for, is marked **Outside your area** on To do, on its card, in Ready to send and in its panel, with the place as the posting gives it. With **I'll relocate for an onsite role** on under Where you'll work, the mark shows and the order doesn't change.

The first is tagged **Send first**, the draft the field report names. When it has warnings, both say to read them first, as **(read its 1 thing worth a look first)**, and its place stays, since a warning can be a false alarm.

A draft that passed with warnings is tagged **Worth a look** on its Pipeline card and in the Ready to send list too, and the group says how many have something worth a look. It can still be sent, after you've read them.

With two or more, each after the first says what put it behind the one just before it, in one sentence:

- a closer deadline
- a posting that may not be open
- a better fit
- a higher priority
- a higher Score
- a longer wait

When a lower Score goes first, it names the point that weighed most, as **After Quill Robotics: Robotics is an industry you prefer (priority 80 to 75)**. The sentence is shown whole. On a phone it's cut to two lines, and **Full reason** under it opens the rest.

### A blocked draft on To do

It says what to do first, the step the job's main button takes, then why:

- **Refresh resume: 2 lines aren't in your facts**
- **Edit 1 line: 5 isn't in your facts, which say 3**, for a draft you edited by hand since Claude wrote it
- **Confirm or change 1 line: it gives you the title 'Deputy head'**, when the panel offers that line to confirm

It adds when the daily run won't try again: it has stopped retrying, its documents couldn't be built, or a rewrite would write over your edit.

When its posting closes within `decide_days` it says so first, and within two days it leads the list like anything else that closes that soon.

### Judge while a run is going

It says when the run started and what it's doing now, such as **Judging posting 2 of 6**, with no button, and keyboard focus stays on it after you press **Run Claude now**. When the run ends, it gives way to what the run made.

Where Claude can't run yet, it says why after **Finish setup**, with no button. After a run that failed, such as one Claude Code wasn't signed in for, it says what stopped it, to fix before pressing the button again. The demo has no button either.

Two or more items of one kind share a heading: the tag with how many there are, and what they have in common, said once. Each item under it keeps only its own words, such as when its posting closes. Click the heading to fold the group into one line naming its companies, and again to open it.

A group of more than three starts folded, except **Send**, which lists every draft ready to send and starts open with up to five of them, and one you fold or open stays that way in this browser. A group of **Check again** items has a button beside its heading that checks them all, such as **Check all 3 again**.

The tag colours follow the table above.

The field report from the last Claude run sits at the top. It names jobs as they stood when the run ended, so it folds away under a line saying it's out of date once you've applied or passed on anything since, once a job it names has moved on, such as a blocked draft that **Refresh resume** fixed, or once **Send first** on To do is a different draft from the one it names, which that line then names, with what to read before you send it.

That line counts the applications first recorded as sent since, whatever day you sent them, and the jobs you passed on. A job Pyrite passed on by itself, since its closing date has gone by or a run judged it a skip, is said apart.

When a run ends while the page is open, a screen reader is told what it made, as "Claude run finished: judged 6 postings, 3 drafts ready, 1 blocked by the assay", or that it failed and why, and focus that was on the run's item or button goes to the field report.

A run that failed leads its field report with one marked line, when and why, and the next step, with what it did folded under it ([When Claude fails](schedule.md#what-the-daily-run-judges-and-tailors)).

A run that lost only some of its work to Claude has such a line over the rest of its report.

## The stage pages

**Pipeline** in the rail opens the board, with every stage side by side. Each stage under it opens a page of its own instead, laid out for what that stage asks of you, and the address names it, such as `#pipeline/ready`.

The heading has the stage's icon, its count, a line on what it holds and any button that covers the whole stage, and **Pipeline ›** above it goes back to the board. A job's name opens its panel, whose **J** and **K** then follow the page's order, as **J** and **K** walk the page itself with no panel open.

On a narrow screen a strip of the stages runs under the heading. The page is drawn again each time the dashboard refreshes, keeping where you'd scrolled, and a box you're typing in waits for the next refresh rather than losing its text. On every view, a refresh waits while text you've selected is on it, and leaves the folds you opened open.

### The Pipeline board

Each card under **Being tailored** says what happens to it next, and the column counts them:

| On the card | What happens next |
|---|---|
| **Next run** | The next daily run writes it, as the line stands now |
| **Later run** | It's in line, past the number of drafts one run writes |
| **In line** | It has a place, but the daily run is set to write no drafts |
| **Held by your limit** | Your [limit on Claude calls](schedule.md#your-limits-on-claude-calls) would stop a run before it writes one |
| **Held back** | One of your dealbreakers or a scam's signs keep it from being written: **Tailor it anyway** has it written |
| **Left to you** | You edited the draft by hand, or its documents couldn't be built |
| **Stopped retrying** | It used up its tries at the fact check |
| **Being rewritten** | A refresh is running |
| **Deadline passed** | Its closing date has gone by, so no run writes it unless you pick it. It stays while its board still lists it |

### Being tailored

It lists what Claude writes next.

**In line** numbers the jobs in the order the daily run takes them: your picks, then postings you added, then any closing within `decide_days`, then strong fits before good, then by Priority. One Claude never judged goes with the good fits, as it does once it's written. One outside your area goes ahead for its deadline only of others outside it. Stretch fits and postings that score under `tailor_min_score` go after all of those, and each says so. A job is in line as soon as Claude judges it worth a try, with nothing for you to press.

One whose posting has no text isn't, even when you picked it, and nor is one whose last draft found no job in the posting, such as a saved careers page with only its menus: its draft is blocked, not ready. Paste the posting's text in with **Edit**, under **More**, then ask for it again. A draft whose posting was found to hold no job stays blocked until it's written again from the new text.

**In line** groups them by the run that would reach each, **Next run** first, with its day and time once the daily run is scheduled, as things stand now: postings the run judges that morning join the line by the same rules. Under the line, a note says how many prospects your dealbreakers keep from being judged.

**Failed the fact check** has each draft the assay blocked, with each line it blocked and what for, how many of its `fix_attempts` it has used, **Refresh resume** (**Refresh cover letter** when only the letter is blocked, and neither when both are), **Edit the draft** (or, when the PDF converter failed, what to do about that instead) and **Check again**. Its place **In line** has no buttons of its own.

One you edited by hand is yours to finish, since a run would write over the edit, so it has **Edit the draft** first and **Refresh resume** last. Those no run will touch, since it's stopped retrying them or they're yours to finish, come first.

One whose every finding is on a line you could confirm as honest says so first, with **See the line to confirm**, which opens it in the job's panel, so you can settle that before you spend a refresh.

**Held back** ends the same list with what no run writes by itself: jobs your [dealbreakers](prospects.md#dealbreakers) hold back, postings with a scam's signs and postings whose deadline has passed, each with why. **Tailor it anyway** has one written.

A posting that may close before its turn is named at the top, and its pill says **Closes before its turn**; one whose date is only a floor to come, such as a priority date, says **Date passes before its turn** instead, since the posting may stay open after it. Each job has **Pass** beside it, and **Tailor this one first** unless it's first already.

### Ready to send

A desk for applying one draft at a time on the employer's own site, with every draft at the stage listed beside it.

**In line** numbers the drafts that can go, in the order to send them: those closing within `decide_days` first, soonest first, then postings that look live, then strong fits before good and stretch, then by priority, then by score. One whose closing date has gone by goes after those. One Claude never judged goes with the good fits, and its line says **Not judged**. One whose notes say your record is under a minimum the posting states is marked **Below a stated minimum**. Any whose place is closed to you go last.

A draft whose resume is being refreshed waits at the end until its new verdict is in. The column on the Pipeline board, the **Send** items on To do and the field report's "send first" go by the same order.

Drafts whose files or fact bank changed after the assay passed them are listed under **Check again first**, and those whose posting came down under **Posting down**. Click any of them to put it on the desk; the list stays in view as you scroll the desk, and **J**, **K** and **Enter** do the same from the keyboard.

The desk starts with the first in line, under **Send next**, and says why it leads, or where a draft you picked stands in line and what put it after the one ahead, with a link back to the first. It keeps the draft on it while the page refreshes, even when another becomes first. If that draft stops being ready without you, such as one sent in another window, the page says which it was and what it is now, and shows the next from its name.

On the Pipeline board, a card in line to send shows its **Priority** beside its **Score** when the two differ, and its tooltip has the points between them and what they decided.

Above its steps, **Before you apply** gathers what should stop or slow it, such as the notes' things to settle, a possible scam or ghost job, or a job you may already have sent there. The steps run in order: **Open posting**, the resume and cover letter in the format that site takes (Word for Workday, with its fill sheet or **Make fill sheet**, and PDF elsewhere), the **Before you send** checklist with the share of the posting's skill terms the resume uses, then **I applied** or **Pass**. Either puts the next draft on the desk, shown from its name, and **Undo** brings the last one back to it.

Where the board has edited the posting since the draft was written, a line above **I applied** says when and what, with **Draft again** beside it. So does **Before you send** in the job's panel.

A draft to check again has **Check again** on the desk instead, and one whose posting came down has **Open posting**, to see whether it's really gone, **Posting is gone** and **Pass**. **Open job panel** on the desk opens the job's panel at the side, for its notes, the posting's text and the timeline.

### Waiting to hear

It lists the applications you've sent that haven't heard back, and puts the ones that need you first, grouped as on the to-do list: **Possible reply**, with the start of the mail to read, then **Follow up**, **Posting down**, **Gone quiet** and **Reach out**, each with the button for its step. One with an interview ahead isn't chased, so it's among the rest.

**I followed up**, **I reached out** and **I sent a last note** log a note sent today, as **Reached out** in the job's panel does, which moves the follow-up reminder on.

The rest wait below, oldest first. Each row has a bar from the day you applied to today, with a line each week and a notch where its next step falls. The bar turns orange past the notch once the step is due, and a red notch marks when the posting came down.

**Update status** on any row opens **Got a reply**, **Interview**, **Rejected**, **Ghosted** and **Withdraw**. **Interview**, here, on Replied or in the panel, records the move at once, then opens **Add a round** to ask the day, which may be past. **Not yet** leaves it to To do's **Set a day**, and **Undo** takes back the move and the round together. **Check mail and boards** at the top looks for replies and postings that came down now.

### Replied

It holds each application an employer answered with something other than a no, until an interview is set. It lists **Due now** first, next steps whose day has come, then **No next step**, replies with no dated step to remind you of, then **Coming up** by date.

Each reply shows when they got back to you and how long after you applied, the exchange so far from its timeline, each email with its text to unfold, and any mail that came after, with its text and **Dismiss**. The next step is set or changed in place, **Log outreach** records what you sent, and **Interview**, **Offer**, **Rejected** and **Withdraw** move the job on.

**Before you answer** unfolds the gaps to prepare for and claims to word carefully from `notes.md`, the fit, the pay, the documents you sent, interview prep and the short version of the employer research.

### Interviewing

It lists your conversations by the date on each one's **Next step**, soonest first, under **Today**, **Next 7 days** and **Later**. A step whose date has passed, or a round whose hour has come today, comes first under **Act now**, with its next step and the outcome buttons, **Offer**, **Rejected** and **Withdraw**, ready to log what came of it. A job with no date comes last under **No date set**, asking for one.

Each card shows whether its interview prep brief is written and how many gaps its notes list, and the soonest opens into what to read before it: the brief, shown on the page with **Read the brief** or written with **Write the brief**, the notes' **Gaps to prepare for** and **Claims to word carefully**, the posting and what you sent, the process so far with the days between each step, and the employer research. **Show prep** opens any other card the same way.

Each outcome asks first, since none can be moved back to Interviewing from the dashboard.

### Offer

A page for deciding. One offer gets a card with its **Next step** date, the offer's **Terms**, **Your notes**, the posting's pay with **Moving for it** cut to the break-even and what the range is worth at home, its fit, the employer research, and how long it took from applying to the offer.

**Terms** holds what the employer offered, which the posting can't say: the base pay, a year or an hour, the bonus, equity, start date and the day they need your answer by, which becomes the next step. **Your notes** keeps anything else they said, and the card edits both as the panel does.

The posting's scale marks their base against the posted range, and says whether it's inside it or how far out.

Beside the card, **Still in play** lists the jobs interviewing, replied and waiting, marks any whose next step comes after the first day an offer needs your answer by, and **I told them** logs in a job's timeline that you told it about the offer, which its row then says; Pyrite sends nothing.

Two or more offers start with **Terms**, a table of each one's terms side by side with its posted range, then **Pay**, one scale of their posted ranges with each base and each move's break-even marked, then their cards side by side with their parts lined up.

**Accept this offer** at the foot of a card moves it to Closed as accepted, and **Decline this offer** as withdrawn, each with your note.

Once you've accepted one, the page shows the offer you took, with its terms and notes, any mail from that employer to read ([Reply detection](mail.md)) and **Reopen as an offer** if it falls through, and beside it what's still open: the applications still in play and the drafts not sent, to withdraw from or pass on once you've told each employer, one at a time or all at once, and a link to turn off the daily run ([When an offer comes](applying.md#when-an-offer-comes)).

## Companies

**Companies** is for the question a list of postings can't answer: what's new at the companies that matter, and what have I already done there? One switch at the top picks the list:

- **Interested in you**: companies you've logged a sign from. Pyrite never guesses this one.
- **You're interested in**: companies you ticked, and any you've sent two or more applications to.
- **Mutual**: both.
- **All**: every company with a job in Pyrite, passed and closed ones included.

The list starts with the companies you've applied to most. Search it by name, keep only those you've sent a number of applications to, or sort by what's new, by last contact or by name. Beside **Companies** in the rail is how many postings you haven't looked at yet at companies one of you is interested in.

Pick a company and its page shows every job Pyrite has from it, under **What's new**, **In play** and **Applied before**, which says how each ended. Postings you passed on, your filters left out or that came down are folded at the bottom. It also says when the company's own job board isn't watched, since then a new posting there may not show up: its link to [Companies to watch](profile.md#companies-to-watch) fills in the company's name, and the board one of its postings is on where Pyrite can read it. The page has an address of its own, such as `#companies/acme`, to bookmark, and your browser's Back goes to the company you had open before.

### When a company is interested in you

A rejection isn't always the end: a recruiter may ask you to apply again. Log it when it happens or any time after:

- **Rejected, but encouraged** closes the job as **Rejected** does and logs that the company asked you to keep applying. It's under **More** on the job's panel, where the note you add goes with it, and on the Waiting to hear, Replied and Interviewing pages, which ask what they said. **Undo**, on the message that follows, takes back both.
- **They're interested in me**, on any job's panel and on the company's page, logs a sign on a day you pick: they encouraged you to keep applying, a recruiter got in touch, they suggested a job to you, someone there is referring you, or another sign, with a note if you like.
- **Add a company**, on the Companies view, is for one with no posting here yet.

For a year after a sign, the company's other openings gain `interest_points` in Priority and show **Interested in you**, and your limit on applications to one company doesn't warn you there. They also lose nothing for a rejection that the sign came with or after; one that comes days later counts as any does. An older sign still lists the company but changes nothing else. **Remove** takes a sign off, with **Undo**.

### When you're interested in a company

Tick **I'm interested in this company** on any job's panel or on the company's page. Its openings gain `interest_points` in Priority too. Without a tick, a company counts once you've sent it two applications, and its box shows ticked and says why. Applying often adds nothing to Priority by itself, since that would push you towards wherever you've already applied most, so **say so yourself** there turns it into your own tick. Untick a company you've applied to often and it stays off the list.

Neither kind of interest changes a job's score, its fit or its status, or lets a draft claim more.

## The job panel

Clicking a job anywhere opens its panel at the side. On a screen 1,600 pixels wide or more, such as a 1080p display, the panel is pinned beside the list or board instead of covering it: the list stays live, so clicking another job opens it in the same panel, and **Close** or **Esc** gives the room back. On a narrower screen it opens over the page, which waits behind it until it closes.

The header has its stage icon and its number, which the `pyrite` commands take, and the address ends in `#job-` and that number while it's open.

![A job's panel pinned beside the Pipeline board in demo mode, on its Overview tab with the next step and an interview](screenshots/job-panel.png)

Under the header is the one button for the job's stage, such as **Tailor this one first**, **I applied**, **Got a reply**, **Offer**, **Accept** or **Reopen**, with an optional note to go with the change.

On a draft the assay blocked, it's what fixes the draft now, as its verdict reads:

- **Review the blocked line** when it was blocked only for a line you could confirm as honest, which opens Documents at that line;
- **Refresh cover letter** when only the letter was blocked;
- **Check again** when what blocked it isn't in the draft's text, such as a build that failed;
- **Edit the draft** when you've edited it by hand since Claude wrote it, which a rewrite would throw away, or when the resume and the letter are both blocked, since **Refresh resume** doesn't change the letter;
- **Refresh resume** otherwise, which asks first, takes the line typed under Documents if there is one, and keeps the resume now as `resume.previous.md`.

**Retry on the next run**, under **More**, puts it first in line for the next daily run instead, with a fresh set of tries.

A job you haven't sent keeps **Pass** beside it, as Prospects' rows do. The rest for that stage, such as **Interview**, **Rejected**, **Rejected, but encouraged**, **Ghosted** or **Withdraw**, are under **More**.

**Posting is gone**, beside **Open posting** on a job you haven't sent, closes it when its link is dead or says the job is closed. It isn't a pass: the job goes to Closed as **Posting closed**, keeps its draft, and comes back where it was if the posting does. One you added yourself may have no board to say so, so press **Reopen** on it. A note typed first is kept with it. A board check does the same by itself for a link the site says is gone ([Dead links](prospects.md#dead-links)).

A job you haven't sent also has **I applied without a draft** there, for one you applied to another way, such as through a referral or with a resume of your own: it asks for the day you applied and records it as sent from then, as `pyrite status <id> applied` does, but says no copy of what you sent is on record and leaves the folder's draft as it is.

Every status button, in the panel or on a stage's page, offers **Undo** for ten seconds after, as **Pass** does, which puts the job back as it was, its dates and reminder included, and takes the change out of its timeline, the reply rate and the work search record. The timeline keeps one **Undone** line in its place, saying what was put back. A press that changed nothing, since another window had done the same first, offers no Undo. **I applied** can be taken back for ten minutes, by **Undo I applied** under **More** on the job's panel.

Undo holds only while nothing else has changed the job; a press that changes nothing, such as **I applied** in a second tab after the first, leaves it as it was. An Undo that no longer holds says why in its place.

A button pressed on a page that's behind, since another window has moved the job on meanwhile, takes nothing back. One that would move the job back a stage, open it again after it closed, or close it another way, such as **Ghosted** on one that's rejected, is refused, and the page then shows the job where it is. One that moves a job on, such as **Rejected** on one that's still going, goes through.

What a run says as it ends waits until the message with **Undo** has had its time.

A double-click, or Enter held down, acts on the job it was pressed on and never on the one that takes its place.

After that, **Back a stage** under **More**, on a job that has heard back, moves it to the stage it came from, such as Waiting to hear for one marked Interviewing by mistake. An email that move had settled waits on To do again. A closed job has **Reopen**.

**Edit** under **More** corrects a posting you added: its company, title, location, link, description, pay and closing date, each change a line in its timeline. The company is what reply detection and the count of applications to an employer go by, so a typo there is worth putting right.

A board's posting takes only what the board left out: a closing date, and pay or its text when the posting gave none. Any application you sent has the day you applied there too: changing it moves its line in the timeline, its follow-up reminder and its week on the work search record, and **Undo** puts it back. A closing date you set wins over the posting's own words and the notes' **Deadline:** line, and a firm one that passes moves a job you haven't sent to Closed, as a posting's would.

**Remove**, on a posting you added that has no folder, such as one added twice or added as applied by mistake, deletes it, its timeline and its rounds and people after you confirm. One with a folder holds drafts, or the record of what you sent, so it stays: pass on it or withdraw instead.

**Score** measures how well the posting matches what you asked for in `search.toml`: its title, level, place and your own skill words, out of 100. **Fit** is Claude's read of your record against the posting, so a posting can score high on your asks and still be a stretch for your record, and neither overrides the other.

**Priority** is the Score plus or minus points for how new the posting is, being in your area, your preferred cities and industries, and what Pyrite reads in it, such as pay and reposts; Prospects sorts by it, and drafts ready to send go by fit, then by it ([How postings are ranked](inside-ranking.md)).

Four tabs hold the rest: Overview, Documents, Posting and Activity. The one you were on stays picked as you move to the next job, and the arrow keys move along the tabs.

### Overview

In the order you'd apply:

- **Before you apply**, when there's something to settle, such as a scam's signs in its posting, a deadline or what the posting says that costs it points, a note if the posting came down or may be a ghost job, and what dealbreakers it has. When those are all flags, one red box, **Held back by your dealbreakers**, says both.
- What came back.
- The posting's link and the files to upload, and **Fill Workday form** where it applies ([Applying and after](applying.md)). Once you've applied, the files are the copies kept of what you sent.
- Files changed since the assay passed them, a draft the run has stopped retrying, and **Before you send**.
- **The offer**, for an offer or the one you took.
- The facts: status, which on a blocked draft is **Blocked by the fact check** and opens Documents, location, pay, role type, whether it's an individual contributor's or a manager's, the [My roles](profile.md#my-roles) entry its resume was written with, where that's known, fit and its reason, and when it was found, posted, reposted, applied, heard back and got an offer.
- **What this stretch is missing**, for a stretch: what the posting asks for that your fact bank doesn't hold, any line of your **Unsupported** list it touches, up to three lines of your fact bank to lead with, word for word, and, until it's sent, whether it's worth the try, from the run that judged it.

A quoted line shows only while it's in `facts.md` exactly as written, outside **Do not use**, **Unsupported** and **Confirmed lines**, and Claude's own sentences show only if they pass what a draft is held to: no term or number your fact bank doesn't hold, a term only the posting uses only where the sentence denies it, and nothing a line under **Unsupported** names unless it's denied.

A note says which was held back, the gap or whether it's worth the try. A quoted line to lead with is a fact line under a heading, never the file's opening or a role with its dates. A stretch judged before this has none until it's judged again.

Claude's one-line reason is checked once, as the verdict is saved. When it says you worked somewhere your record doesn't name, or have something a line under **Unsupported** names, the job says "Claude's reason was held back: it says something your facts don't." and the verdict stands. It's a short check, for those two alone, so read a reason as Claude's opinion.

- **Why it ranks here**, until it's sent: the Score and the points behind it, then the keywords you listed that your fact bank doesn't hold, in the singular or the plural, as **not found as written in your fact bank: manage a team**, which changes none of its points, the Priority and the points it adds or takes off, and, for a draft in line to send, what put it at its place. **What these mean** opens what each number measures.

When Score and Fit fall far apart, a high Score with a stretch or a skip, or a Score under `tailor_min_score` with a strong fit, it says so first, with Claude's reason. A high Score here is one in the upper half of the scores from there to 100, 78 or more with `tailor_min_score` at 55.

- **The company**: your tick, **I'm interested in this company**, and the signs you've logged that it's interested in you. The company's name at the top of the panel leads to everything there ([Companies](#companies)).
- **Next step**, a line and a date of your own: the date is what **Follow up** and **Act now** go by, and a rescore keeps a job that has one.
- **Interviews** and **People**, once it's sent ([Interviews and the people on a job](applying.md#interviews-and-the-people-on-a-job)).
- **Reaching out**, with the first note, follow-up or thank-you the application is due, written and ready to copy ([After you apply](applying.md#after-you-apply)).
- **Your notes**, free text kept in the database and saved with **Save notes**, which keeps the job through a rescore too.

A note or next step you haven't saved says **Not saved yet**, and stays in its box if you close the panel and come back, until the page is reloaded. So does what you've typed in the **Edit** form, until you save or cancel it.

### Documents

The document you're on is open, and what the moment doesn't ask for is folded.

Once you've applied, it opens with **What you sent on** that day: **Resume** and **Cover letter** in the form that went, every kept file under **All files** when there are more, and the text of both.

Before that, the assay's result comes first:

- On a draft ready to send whose pass still covers it, **The assay passed this draft**, or **Passed, with 2 things worth a look** when it has warnings, and when it was checked. It names any line that passed because you confirmed it.
- Once a draft, your fact bank or the assay itself has changed since, **Changed since the assay passed it** with **Check again**.
- On a blocked draft, each blocked line once, with where it is and everything it's blocked for after it (never a line the check set aside, such as the contact line or a letter's date), up to four and the rest folded. Then any finding that's about no one line, or why its line can't be said for certain, such as the draft having changed since, and, under a number or term, [the honest ways past it](#a-blocked-number-or-term).

Each finding under **Worth a look** has **Allow**, which asks for your reason and stops asking about it. **Allowed by you**, folded under them, lists each with its reason and **Stop allowing**. A term a finding asks about can be approved there too, with **Approve** and its name ([The assay](assay.md)).

A draft that passed after the assay blocked a try at it says which try passed and what the first was blocked for, every finding of it with the rest folded. A draft blocked again after it had passed, or a pass to clear its warnings that was thrown away, counts no try. Nor does one that passed because you had it rewritten.

A rewrite that ends with its note still on screen puts you on the verdict, or on why it failed. Once passed, one line under it says which file keeps the version before. If you've gone on to something else, you stay there.

For a draft blocked for a title, a role or a win, each line that's the cause has **This line is honest** right under it. For a line that gives a title your record doesn't hold, first comes the title it calls you and that you can say it as the work instead, with **Edit the draft** before **This line is honest**, whose question names that title and your record's titles. For a line that claims a win your record calls less, such as finalist, both quote your record's line.

**What it's blocked for** is folded, and what confirming does is in three points. Confirming asks for a code and adds the line to `facts.md` under **Confirmed lines**, past the title, role and win checks only, then checks the draft again by itself and says what that found. A line that can't be confirmed says why ([The assay](assay.md)).

The rest, in order:

- **Rewrite or prepare**, folded, and after the draft and the questions on one that's ready to send: a line of your own for Claude, such as "lead with the test rig", **Refresh resume** (not while the letter is blocked), **Refresh cover letter**, **Draft again**, **Interview prep** and **Make fill sheet**, where each applies ([Refreshing a draft](assay.md#refreshing-a-draft)).
- **The draft**: the text of `resume.md`, open, and of `cover-letter.md`, which is the open one when only it was blocked, to read against the posting without opening the PDF. One that passed, or that you sent, is drawn as it reads, with its headings and bullets, and shown whole. One with something to fix shows the file as written, since what was found names its lines.
- **Read it? Apply on the employer's site**, under a draft that's ready to send: what a stretch is missing and the **Before you send** list, then **Open posting** and the resume and cover letter to upload, all as on Overview.
- **Application questions**, for the longer questions a form asks, which Claude can draft answers to ([Application questions](applying.md#application-questions)). It's folded until you've pasted one.
- **Interview prep**, once a brief is written: the brief, folded under a line that says when it was written, with what the assay asks you to look at and **Open the file**. One you asked for here shows unfolded, where the run's note was.
- **Fit and interview notes**, folded: the job's `notes.md` as tailoring wrote it, with its headings, lists, tables and links drawn as such.

**Edit**, or the main button's **Edit the draft**, opens both documents in text boxes, in view with the cursor in the first, where the fact check runs as you type and each line it blocks is listed with a **Line** button that selects it in the box. A screen reader hears the verdict on the whole draft, each document by name, once each time it changes.

**Save and check** keeps your edit whatever the verdict, keeps the file from before as `resume.previous.md` or `cover-letter.previous.md`, then rebuilds the documents and checks them again, as **Check again** does, then puts focus on the verdict and says it in a line. If a file can't be written, as when Word has it open or the disk is full, nothing is saved and it says which. Neither what you sent nor a draft Claude is rewriting can be edited.

#### A blocked number or term

Under a blocked number, the panel quotes the fact it most likely contradicts, as in **Your facts say:** "Mentored 3 junior firmware engineers", and only when both lines plainly measure the same thing. Otherwise it quotes nothing.

The ways past a blocked number or term depend on who wrote the line. On a draft Claude wrote and you haven't edited, **Refresh resume** comes first, since the line is most likely Claude's invention. Then comes **Add it to your fact bank**, if it's true.

**True, but still blocked?** opens on what to do about a sum, a rounded figure or a new word. On a draft you edited, the panel names the rewrite that would throw your edit away, of the document that's blocked.

**Add it to your fact bank** opens Profile › Achievements with each blocked line written in as a fact, up to ten, in the section it shares the most words with, for you to make true and save. A line that gives another number for something your facts already count goes beside that fact, with both marked, and saving the two asks once whether you mean it, since a draft could then use either.

**Save and go back to the job** checks the draft again by itself, which uses none of the daily run's tries, and opens the job at the verdict.

A line your record goes against isn't offered to your fact bank: a win your sources call a finalist, a credit they say was shared, or anything under Do not use or Unsupported. The panel says why instead. A line that only shares words with one under Unsupported can be about something else, as "Managed schedules" is beside "People management", so it keeps the button and the panel names what your facts rule out.

### Posting

Tags such as **New** or **Reposted**, then:

- **Flagged**, each [flag](prospects.md#flags) with the words in the posting that raised it.
- **What Pyrite read into it**: pay against similar roles, rarity and asks nobody could meet ([Pay, rarity and asks nobody could meet](prospects.md#pay-rarity-and-asks-nobody-could-meet)).
- **Moving for it**, for a job outside your area ([Moving for a job](#moving-for-a-job)).
- **Employer**, the research on how the employer works ([How the employer works](applying.md#how-the-employer-works)).
- The posting's own text.

### Activity

The job's **Timeline**, every change of status, run, check and note, with the time on days that have more than one. A possible reply's line has **Read its text** while its text is kept, 30 days.

## Moving for a job

A job outside your area that names its place gets **Moving for it** on its panel: what it would take to live there as you do now, and what its pay range is worth back home. Remote jobs and jobs in your own area don't get it, since they don't ask you to move.

It needs where you live, which is the metro area or state under **Where you'll work** on the Profile tab, and your current or last pay, set under **Settings › Relocation**. Until your pay is set, it says what the job's pay is worth at home and has nothing to compare it with. If the price levels don't have your metro area, your state's average prices stand in, and a note says so.

It shows two numbers, each in two views of prices:

- **Break-even pay**: the pay there whose take-home, after the difference in prices, buys what your take-home buys now. Paid that, you'd live as you do; paid more, better.
- **The range in home dollars**: the bottom, middle and top of the posting's range, each as the pay at home, before tax, that would leave you as much to live on after taxes and prices, with how far it is above or below your own pay. A posting with no range gets the break-even alone.

The two views of prices:

- **All prices** compares the Bureau of Economic Analysis's all-items price levels, its Regional Price Parities. Housing is about a sixth of that index, as it is for the average household.
- **Renting at market** weighs housing at your share of spending, 30% unless you set another, since moving means paying today's rent or today's house prices there. Everything else is compared at all prices with housing taken out.

If you rent, Renting at market comes first. If you own, All prices does, with a note: a paid-down mortgage or an old low rate can make your housing cost well under the market, and then moving costs more than either view shows.

Only base pay counts, on both sides. A bonus, equity, a signing bonus and the cost of the move itself aren't counted, whatever the posting says.

Taxes are worked out the same way in both places: federal income tax, Social Security and Medicare, the state's income tax, the state's payroll taxes on employees (disability and paid leave insurance, Oregon's transit tax), and the local income taxes that matter most, such as New York City's, Philadelphia's or a Maryland county's. It assumes wages are your only income and you take the standard deduction. Married means a joint return with your pay as the household's only wages. Each table's year is written beside it in `tools/pyrite/taxes.py`, along with what each state leaves out. It's an estimate to decide whether a job is worth a closer look, not tax advice.

A posting's place is read as a city and state. A city that's one of a metro area's principal cities, as the government lists them, gets that metro's prices, so a job in a suburb named in that list finds its metro. Anywhere else gets the state's average, which runs a little high for a small town. When the posting names more than one place, the first in a metro area is used, and the panel says which.

### Local taxes at home

Your local taxes at home can't be told from a metro area, so you name them, under **Local taxes at home** on **Settings › Relocation**. Until you do, a state's statewide one counts, as in Maryland, Indiana and Pennsylvania. The panel has three ways to find yours:

- **Search Pyrite's table** of the city and county income taxes that matter most, by a city, county or state, and **Add** the ones you pay. A job elsewhere comes under the same table, by the city its posting names.
- **Add your own**: a name, a rate, the income it starts above, and whether it's charged on your wages or your state taxable income. A school district's or a transit or housing district's tax, whose boundary no city's name follows, goes here. A tax with two rates is two entries: the second is what it adds over its own threshold.
- **Look up where you live** has Claude search the web for the city, county and district taxes where you live, from the town or county you type. Like employer research, it gets nothing else about you, and every tax it proposes must cite a page the run actually found and read as a rate Pyrite can use. Nothing is saved until you click **Add** beside one, so open its source first. It uses your Claude plan for a few minutes, with the model set under **Models for the smaller jobs**.

In `search.toml` they're two lists under `[relocation]`:

```toml
[relocation]
current_pay = 150000
filing = "single"        # or "married"
housing = "rent"         # or "own"
housing_share = 30       # percent of spending
home_local_taxes = ["nyc"]
own_local_taxes = [
  { name = "Transit district tax", rate = 0.5, base = "wages" },
  { name = "Housing services tax", rate = 1.0, over = 125000, over_married = 200000, base = "taxable" },
]
```

From a terminal, `pyrite relocate --taxes` lists Pyrite's table, `pyrite relocate --taxes ohio` the ones matching a word, and `pyrite relocate --research-taxes "City, ST"` runs the lookup and prints each tax it found as a line to paste.

### The command and the price levels

`pyrite relocate <id>` prints the same comparison for a job, and `pyrite relocate --where "City, ST" --pay "$165k-$215k"` for any place and pay.

The price levels don't ship with Pyrite. The first comparison downloads them from BEA, and each metro area's principal cities from the Census Bureau, about 200 KB in all, and keeps them in the workspace's `data/prices/rpp.json`. Without a network the first time, the panel says it couldn't get them, and Pyrite tries again within the hour. BEA publishes a new year each December, so a copy over 60 days old is looked for anew, and kept if the download fails. `pyrite relocate --refresh-prices` downloads them again now.

## Help

**Help**, at the foot of the rail, shows this guide: every page of `docs/`, read from the code the dashboard is running, so it matches that code and needs no network. The address names the page and a heading on it, as `#help/prospects/adding-companies`, and a link between pages stays in Help. On a narrow window the pages are in one box, **Page**. Wherever the dashboard names a page, such as "See docs/mail.md", that's a link to it. Under the pages is the version running, the commit it started on, and what came in the latest release.

## Keys

| Key | Where | Does |
|---|---|---|
| **Ctrl+K**, or **⌘K** on a Mac | Anywhere | Opens **Go to**, or closes it. In it, **↑** and **↓** choose and **Enter** goes |
| **?** | Anywhere but a text box | Lists these keys. **Go to** offers them too, as **Keys** |
| **/** | Anywhere but a text box | Opens Prospects with its search box ready to type in |
| **J** and **K** | To do, the Pipeline board, a stage's page, Prospects or Closed, with no panel open | Moves down and up the list, or on Prospects' map, the towns or jobs beside it. **Enter** opens the one you're on. A folded group's items are skipped |
| **J** and **K** | A job's panel | The next and previous job in the list you opened it from |
| **T** | The panel of a job you haven't sent a draft for | Puts it in line for the next run: **Tailor a resume next** on a prospect, **Tailor this one first** on one further back in line, **Tailor it anyway** on one held back, and **Retry on the next run**, under **More**, on a blocked draft, whose main button is its fix. It never spends a Claude call: the next run, or **Tailor these now**, writes the draft. The button it stands for shows a **T** |
| **P** | The panel of a job you haven't sent a draft for | **Pass**, with **Undo** for ten seconds. After **T** or **P**, a panel opened from Prospects or To do moves on to the next job. Opened from anywhere else, such as the Pipeline, it stays on this one |
| **←** and **→** | A panel's tabs, once one has focus | The next and previous tab. **Home** and **End** go to the first and last |
| **Esc** | A panel, or the status line's details | Closes it |
| **Enter** | The box for a confirmation code | Confirms |

**J**, **K**, **T**, **P**, **/** and **?** are single letters, which a screen reader uses to move around the page: **P** for the next paragraph, **K** for the next link, **T** for a table. Where the screen reader passes a letter through, in its focus mode or in the job's panel, one pressed by mistake can pass a job or put it in line. **Settings › Dashboard › Single-letter keys** turns them all off; **Ctrl+K**, the arrows, **Enter** and **Esc** stay, and **Keys** in Help still lists them. It's on until you turn it off, and is `letter_keys` under `[dashboard]` in `search.toml`.

The first **Tab** on the page offers **Skip to main content**, past the rail. Closing a job's panel or a box puts focus back on what opened it. If that has moved, as a card does after **I applied**, focus goes to the card where it is now, and if it's gone, to the view's heading. A list drawn again while you're on it keeps your place.

## Using Pyrite with a screen reader

- **Finding your place.** The page's title names the view and how many things need you, as *To do (6) · Pyrite*. The rail is a navigation landmark called **Views**, and the view itself is the main one. Its name is a level 2 heading, and the Pipeline board's stages and the parts of a job's panel are level 3.
- **Getting there fast.** **Go to** (Ctrl+K, or ⌘K on a Mac) is the quickest way to a job, a view, a setting or a page of this guide: type a few letters, choose with **↑** and **↓**, and press **Enter**. The first **Tab** on the page offers **Skip to main content**.
- **A job's panel** is a dialog, and focus goes into it. Its four tabs move with the arrow keys, the fact check's verdict is a heading on Documents, and **Esc** closes the panel and puts you back where you were.
- **What's read out by itself.** That a run, a rewrite, an interview brief or a note has finished or failed, the verdict each time a draft is checked, and what a button just did. You can go on to something else while Claude works.
- **Single letters.** J, K, T, P, / and ? are shortcuts here, and may clash with your screen reader's own. **Settings › Dashboard › Single-letter keys** turns them off, and [Keys](#keys) says what each does.

## Settings

**Settings** is how Pyrite runs. Its sections are listed down the side, or in one box on a narrow window, and the address keeps the section you're on, as `#settings/mail`:

| Section | What it sets | In `search.toml` |
|---|---|---|
| **Claude** | Which model judges postings and writes drafts, and how hard it thinks. The models for the smaller jobs: reading mail, industry outlooks, skill ages, employer research, local tax research and your state's work search rule | `[claude]` `model` and `effort`; `model` under `[inbox]`, `[market]`, `[skills]`, `[culture]`, `[relocation]` and `[work_search]` |
| **Mail** | Whether replies are read over IMAP or through the Gmail connector, and how many days back | `[inbox]` `source` and `lookback_days` |
| **Daily run** | When the board check and the daily run start, in Task Scheduler, launchd or systemd. How many postings are judged and resumes written each morning, how much being in your area counts, how many tries a draft gets, whether a cover letter is written, whether Claude looks up how long a skill has existed, and your limits on Claude calls | The scheduler, for when. `[run]` `triage_per_day`, `tailor_per_day`, `fix_attempts` and `cover_letters`; `[freshness]` `near_points`; `[skills]` `research` |
| **Dashboard** | When the to-do list reminds you to follow up, calls an application ghosted (after days with nothing heard, or once its posting has been down a while) or a deadline close, whether it reminds you to reach out, which [notifications](#notifications) it sends, whether single letters are [keys](#keys), whether it asks GitHub for updates, whether it installs them automatically, and which experiments are on, [a map sized by jobs](prospects.md#sized-by-jobs-an-experiment) for now. [New look](#new-look) is there too, kept in your browser | `[run]` `follow_up_days`, `quiet_days`, `ghost_after_down_days` and `decide_days`; `[dashboard]` `reach_out`, `notify_run`, `notify_mail`, `notify_closing`, `notify_health`, `letter_keys`, `check_updates`, `auto_update` and `sized_map` |
| **Work search** | Whether you're claiming unemployment benefits, which shows the [Work search](work-search.md) tab. A new workspace starts with it off | `[work_search]` `claiming` |
| **Relocation** | Your current or last pay, filing status, whether you rent or own, your share of spending on housing, and your local taxes at home, for [Moving for a job](#moving-for-a-job) | `[relocation]` `current_pay`, `filing`, `housing`, `housing_share`, `home_local_taxes` and `own_local_taxes` |
| **Cities and industries** | The places and industries to see first. [Preferred cities and industries](prospects.md#preferred-cities-and-industries) covers it | `[promote]` |
| **Dealbreakers** | What you'd rather not apply to: places, employers, words, possible ghost jobs, old postings, low pay, contract roles and flags. A job with one isn't judged or tailored unless you pick it. [Dealbreakers](prospects.md#dealbreakers) covers it | `[dealbreakers]` |

Claude and Mail open with a **Connection** panel: whether Claude Code is on this computer and signed in, and where replies are read from, whether the last read worked and when. **Check again** asks Claude Code afresh, which takes a second or two. Where Claude is signed out, or soon will be, **Sign in to Claude** is there too ([Signing in to Claude](schedule.md#signing-in-to-claude)).

Claude has a **Claude usage** panel under its Connection: the last 7 days' and all time's Claude calls, time and tokens, and **Open the table on Sources** for each kind of run ([Claude usage](schedule.md#claude-usage)).

Daily run opens with **When it runs**, which sets the board check and the daily run up in Windows Task Scheduler, moves them to another time or removes them, each after you confirm. [Setting them up](schedule.md#setting-them-up) says what it makes and what it leaves alone.

Under its limits, **What a run can spend** says the most Claude calls a run can make with the numbers as you type them, before you save: the postings it may judge, plus the resumes it may write at up to four calls each, plus one skill look-up when that's on. It's an estimate to choose the limits by, and the last run's calls are beside it.

**Limits on Claude calls** holds two of your own, both off until you set them: **Stop a run after this many Claude calls**, and **Skip runs once the last 7 days made this many**. Pyrite never sets them itself. [Your limits on Claude calls](schedule.md#your-limits-on-claude-calls) says what each does. When a limit you've typed is under the most a run can make, **What a run can spend** says where it stops.

Each panel has its own **Save**, which writes only the settings you changed in that panel. A setting is one key in `search.toml`: the save sets that key where it is, or adds it to its table, and every other line and comment stays as it was. Emptying a box takes the key out, so Pyrite's default applies again, and the box names that default. The file from before each save is kept in the Profile tab's History, where **Put back** restores it.

The model and effort apply to judging, tailoring, Refresh resume and Interview prep. Left empty, Claude Code uses its own default for each, and your own Claude Code settings don't decide it, since a run reads only the workspace's. A model is a name or alias Claude Code knows, such as `opus`, `sonnet` or `claude-sonnet-5-5`.

A name other than one of Claude Code's aliases (`opus`, `sonnet`, `haiku`, `opusplan` and `default`) is checked when you save it, with one turn that has no tools and a one-word prompt, since only a request to the model says whether it exists and your plan may use it.

A name Claude Code doesn't know is refused there, rather than failing every run of the next morning, and that turn is counted with the rest of the Claude usage. A run that still fails on its model says to change it here.

### New look

**Settings › Dashboard › New look** is a preview of another layout for Profile, Settings and Sources. It's off until you tick **Use the new look (preview)**, and unticking it brings the usual one back. Your browser keeps the choice, so it changes no file, and another browser or computer stays as it was. The page loads again as you switch, and asks first if you have edits not saved. In it:

- **Profile** opens with **What your facts back** once setup is done: for each role type, a square for each time a posting in the last 90 days asked for a skill, filled where your fact bank has two facts or more for it, half filled for one and empty for none. With many postings a square stands for several asks, and the line above says how many. The number beside it is the share with two facts or more, as **Coverage by role** has it.
- A Profile section and a Settings section are each one sheet, with the list of sections beside it. On **Roles you want**, each role type is a row that says what it takes, and **Edit** opens it.
- **Sources** has a column for what each filter left out and one for what none of them did.

Everything the usual pages have is there under the same names.

### Notifications

The board check and the daily run happen with no window, so what they find waits until you open the dashboard. Under **Settings › Dashboard**, **Notifications** has four switches. The first three are off until you turn them on:

- **When a run finishes or fails**: after the daily run or a tailoring batch, how many drafts are ready to send and how many are blocked, and after any run that failed or stopped, that it did.
- **When mail looks like a reply or a scam**: after a mail check that finds one, how many of each.
- **When a job closes within two days**: once a day, after the board check, how many jobs you've shortlisted, drafted or are fixing close that soon.
- **When Pyrite itself needs a look**: when a scheduled run is overdue or failed, calls to Claude keep failing, no job board can be read or the disk is nearly full, once when it starts and once when it's fixed. When a scheduled run finds Claude signed out, it also opens [the sign-in page](schedule.md#signing-in-to-claude), once. It names only the part of Pyrite, so it's on until you turn it off. [Pyrite's own health](upkeep.md#pyrites-own-health) has the checks.

Each says how many and never which employer or why, so nothing about your search shows on a lock screen. A click doesn't open the page, so open Pyrite yourself. They're shown the way the confirmation code is: a toast on Windows, Notification Center on a Mac, and `notify-send` on Linux, which the Profile tab's **Tools** check looks for. On Windows an alert stays up until you close it, and they don't pile up: a new one takes in what you haven't closed, such as **Pyrite: 3 alerts**, and **Close all** closes them together. Closing one settles nothing: what it told of is still in Pyrite. The demo never sends one.

Nothing in Settings can let drafts say more. The patterns under `[guard]`, the filters, the port and the names under `allowed_hosts` aren't there, because anyone at a browser that holds the dashboard's key could change them. The demo can't save settings.

## Updating Pyrite

This needs a copy cloned with git, as [Get Pyrite](../README.md#get-pyrite) says, and git installed. A copy downloaded as a ZIP, or one without git, never shows **Update available**: the foot of **Help** and the Profile tab's **Tools check** say why, and what to do. The foot of Help also says when the check is off, and when this is the newest Pyrite on GitHub.

Once an hour while the page is open, the dashboard fetches GitHub's `main` into Pyrite's code folder and compares it with the copy you're running. When GitHub's is ahead, an **Update available** button appears at the top, beside **Add a posting**.

It lists what's new since your copy, from the changelog's notes: the first sentence of each, under Added, Changed and Fixed, 20 at first and the rest behind **and 14 more**. An update with no notes lists what its commits say, leaving out merges.

**Update and restart** tries the new code first, then moves the code forward to match, runs `pip install -r tools/requirements.txt` with the Python running Pyrite if that file changed, and restarts the dashboard so it runs the new code. The page reloads on its own once the new one answers.

The dialog says what the update changes in your workspace, if anything:

- your database brought up to date, once a copy of it is kept in `data/backups/`,
- your prospects scored again,
- your ready drafts checked again.

The try is what keeps a bad update from taking Pyrite down. The new code is unpacked in a temporary folder. There it brings a copy of your database up to date, with every job still in it, and starts a dashboard on it. When any of that fails, or takes more than three minutes, nothing has moved: the dashboard, its code, its packages and your database are as they were. The dialog says why until GitHub's `main` moves on or six hours have passed.

The copy stays in your workspace's `data/` while it's used, and is deleted either way. A database that's damaged or missing doesn't hold an update up, since the update may be the way out. Nor do packages that can't be installed, as where Python has no pip, when the new code works without them: the page then says what to run, and the status line counts it as a problem until a dashboard starts with the package.

It only ever moves forward, so it never merges or throws work away. A code folder on another branch, with every commit of that branch already in GitHub's `main`, such as the branch of a pull request that has since been merged, gets **Switch to main and update** instead: it switches the folder to `main` first and keeps the branch.

If git can't write one of the files, as when an editor, a sync folder or a virus scanner has it open, the code is put back as it was, and the dialog says which file. If the update is cut off partway, as by the power going, Pyrite puts the code right when it next starts or next looks for an update, and says so. When it can't yet, it says why, and [When something goes wrong](upkeep.md#when-something-goes-wrong) says what to do.

Any file of yours in the folder is left as it is, and an update that brings a file or a folder where you have a file of your own doesn't begin.

It does nothing when the code folder has edits of your own to files git tracks, or commits GitHub's `main` doesn't. It says which, and the git commands to run in the folder, and **Check again** reads the folder again once you have.

It also waits while a board check, Claude run or tailoring batch is going, since those run the code being replaced. A board check the schedule started counts too. In the demo it says how to update instead.

A code folder cloned from an `http://` or `git://` address is never checked or updated from here, since anyone on the network could swap in code of their own: point it at an `https://` or SSH address with `git remote set-url`.

A dashboard started with `pyrite serve` in a terminal stops there and comes back in the background, as `pyrite open` would start it. GitHub sees your IP address when it's asked, and nothing about you is sent. The demo never asks it, nor does a dashboard with no workspace yet. Making a workspace asks whether to keep the check, and `pyrite doctor` says under Programs whether it's on and where to turn it off. To never ask GitHub, turn off **Ask GitHub for a newer Pyrite** under Settings › Dashboard › Updates, or set this, and update with `git pull` when you choose:

```toml
[dashboard]
check_updates = false
```

To have Pyrite update itself, turn on **Install updates automatically** under Settings › Dashboard, which sets `auto_update = true` under `[dashboard]`. It's off unless you turn it on. The dashboard then asks GitHub once an hour while it runs, whether the page is open or not, and when `main` is ahead it does what **Update and restart** does, without the click: within ten minutes, once nothing is going: no run, no scheduled run waiting its turn, no rewrite or other Claude work, and no web research. The button, a restart, **Put back** and **Rescore now** wait for the same things, and say which one is in the way.

It holds back wherever the dialog would say why the update can't be done, for as long as the dialog says why the last try failed, and when the update would switch the code folder from another branch to `main`, which the dialog asks you about first. `check_updates = false` turns it off too, and the demo never does it. Write both without quotes: a value that isn't `true` or `false`, such as `"false"`, counts as off, and `pyrite doctor` says so.

When the dashboard restarts under an open page, whether it updated itself or was started again some other way, the page reloads onto it at its next refresh, within a minute, and says so when the code changed. It waits while you have changes you haven't saved, text typed in a form or a dialog open, so nothing you've typed is lost.

A running dashboard keeps the code and the page it started with. So when the code folder changes under it, by `git pull`, a scheduled job of your own that pulls, or another branch checked out, the dashboard runs the old code until it restarts. The button at the top then reads **Restart to update**, and **Restart** starts the dashboard again on the code in the folder. When GitHub's `main` is ahead as well, the update is offered instead, since it restarts the dashboard too. This reads only the folder, so it works with `check_updates = false` too. The demo says to start it again instead.
