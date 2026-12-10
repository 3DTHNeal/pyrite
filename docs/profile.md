# Your profile and facts

[All of the guide](README.md)

## Your profile

The **Profile** tab brings together everything Pyrite knows about you and your search. Two of its sections, What comes first and Schedule and mail, are set on the Settings tab, and open it there.

- **Setting up** shows while a new workspace is being set up: how many required sections are set, and a button to the next. Each section then has **Save and continue**, **Skip for now** for an optional one, and a way back, and the rail beside it shows the progress. [The guided way](setup.md#the-guided-way) covers it. It ends for good once every required section is set, with **Setup done** shown once.
- **Needs you** is the workspace's health check: what setup still needs, the same findings as `pyrite doctor`, each with a button to the section that fixes it. It's made again each time the tab opens. A finding about Cities and industries opens that part of the Settings tab. If `search.toml` can't be read, or holds a setting of the wrong kind, that comes first, naming the line, and the rest of the tab still opens.
- Each section shows what it holds now and when the Profile tab last changed it. **Where this goes** names the files and settings it writes, and how to make the same change by hand.
- **History** lists every save made on the Profile, Facts and Settings tabs, newest first. Pick a file to see what putting back its earlier copy would change, then **Put back**. A save that changed several files, such as your name in `search.toml` and the master resume, offers **Put back this whole save** too, so the files don't end up disagreeing. Putting back is a save like any other: the files as they are now are kept too, and a copy that would let drafts say more asks for a code. The latest 50 copies of each file are kept in `data/history/`.
- A section with edits you haven't saved shows how many, with **Discard** and **Save changes**. Leaving it asks first. If a file changed on disk after the tab loaded it, the save is refused and nothing is written.
- The address names the section, as `#profile/achievements`, so a bookmark or reload comes back to it.
- In a section with an editor, every change is worked out by the code a save uses, before you save. **What changes in your files** shows each file's lines as they'd change, **Before you save** says anything worth knowing first, and a change that needs a code says so and why.

## About you

The sections under **About you** say who you are and what drafts may claim. Each has its own heading here, in the order the Profile tab lists them.

### Name and contact

This section sets your name, each part of the contact line and the paper size. A change goes everywhere the name or contact line appears: `[candidate]` and `[documents]` in `search.toml`, Contact in `facts.md`, and the `# Name` and `@` lines of `profile/resume.md` and `profile/cover-letter.md`. If the assay reads the contact line from a file outside `profile/`, the section names it, since you change that one yourself.

### Work history

This section edits employers, roles, titles, places and dates, and lines such as Education. Each change is made to its own line of the Timeline in `facts.md`, so notes after the dates and the way you wrote things stay. The same change is made to the matching `###` and `####` headings in `profile/resume.md`, and an employer's dates follow its roles when they matched them before. A role is refused if `facts.md` wouldn't read it back as typed, such as a title with a comma that isn't in your master resume. **On every resume** sets `expected_on_resume`.

### Achievements

This section edits the themed sections of `facts.md` a fact at a time, keeping any lines under a fact with it, and adds sections before "Do not use". The **achievement builder** turns what you did, the before and after, and where it was measured into one fact line, and points out filler words, a percentage with no setting, and "Led" or "Managed" on a role whose title doesn't support it. Where it was measured is saved under **Wording** in `run-notes.md`, so drafts keep it. A fact that names something on Off limits is pointed out before you save.

### Off limits

This section lists what drafts must never mention and what you haven't done. **Block it** adds a line to "Do not use" or "Unsupported" in `facts.md` and a pattern to `forbidden` or `unsupported` under `[guard]`, written to catch plurals, hyphens and spacing. A capitalized name under "Do not use" is blocked by name even with no pattern, and the section lists those. A name that your sources also state as fact can't be blocked that way, so it's named with a button to add a pattern. **Test a sentence** shows how the assay reads any sentence, including when a denial makes a claim acceptable. **Advanced** shows and edits the patterns themselves. Taking anything off asks for a code.

### Skills and terms

This section shows `approved-terms.txt` a term at a time, under the comments that group them. Taking a term off saves straight away; approving one asks for a code.

### Gaps to answer

You may have done something you never thought to put in `facts.md`, and then every draft for a job that asks for it says you haven't. Each tailored draft's `notes.md` lists its gaps, numbered, under **Gaps to prepare for**. **Gaps to answer** on the Profile tab reads those lists in every application's folder, groups the ones that name the same requirement, and asks about the ones that keep coming up, most often raised first. No AI is involved: gaps are grouped by their words, so each question shows what every application's notes said and you can see a group is one question before you answer it.

- **Yes, I've done this** asks for the fact in your own words and the section of `facts.md` it goes in, made if it isn't there. Write what you did, where, and a number if there is one, since a vague yes can't become a bullet. It's added as the Achievements section adds a fact, and a fact that names something on Off limits is pointed out first.
- **No, I haven't** adds a line under "Unsupported" in `facts.md`, in the gap's words or yours, so drafts stop guessing and say so plainly. That only tightens the check, so it needs no code. To have the assay block it as a claim too, add it on Off limits.
- **Doesn't apply** is for a gap that's a decision rather than a fact, such as travel, or one your facts already cover. It stops asking and changes no file. **Not now** leaves it.
- A gap raised by one application is listed only when you ask. One that's already under "Unsupported", or that every application's notes call settled, isn't asked. One whose words match a line in your facts says so, since drafts written before that line was added didn't have it.
- Answers go through the usual save, with the diff first and History after, and a save that takes anything off "Do not use" or "Unsupported" still asks for a code. Which questions you've answered is kept in `data/gap-answers.json`, and only an answer whose line the save really added counts. **Answered** lists them, with **Ask again**, which leaves `facts.md` as it is.
- Each draft you haven't sent whose notes list a gap you answer gets a **Rework** item on the to-do list, since it was written without your answer: use **Refresh resume** or **Tailor this one first**, or **Got it** to keep it as it is. The item goes once its resume is rewritten after the answer. Sent applications are records and aren't flagged. Once a gap comes up in three applications or more, the to-do list has a **Gaps to answer** item that opens this section.

`pyrite gaps` lists the same questions in a terminal and `pyrite gaps answer` answers one, as [Common commands](commands.md) shows.

### Master resume

This section edits `profile/resume.md` and `profile/cover-letter.md`: the headline, the text under each heading, and the letter's body. The name, contact line and headings come from the sections above and can't be typed here. A master with no contact line fails every draft, so when one lacks it, the section opens with the line from Name and contact put under your name, ready to save, and says so; saving **Name and contact** does the same. Its fact check also fails a master that lacks what the assay needs before it reads a draft, such as that line. Each change runs the fact check on both, and lists what only the master says, such as a number not in `facts.md`. Drafts may use those, because the master is an approved source, so it's worth checking each is true. If `heading_source` names another file, the section says so. Work history writes the resume's headings, so the form can be whole with nothing under it. The section counts as set once the resume has something under its headings and the letter has a body, since every draft starts from them, and **Needs you** says which is missing until then. With `cover_letters = false` under `[run]`, the letter isn't needed.

## Your search

The sections under **Your search** decide which postings Pyrite keeps. Lists in `search.toml` are changed an item at a time, so the other items, their lines and any comments among them stay as they were.

### Roles you want

This section edits the kinds of role Pyrite keeps: each `[[track]]` in `search.toml`, and the `[scoring]` lists that go with them.

- A role type has a name, **Job titles** written plainly under `titles`, and **Needs a senior title** (`needs_level`). A plain title matches as whole words in any case, so "data engineer" takes "Senior Data Engineer, Platform" but not "Data Engineering Manager". Patterns written by hand under `title` are shown and kept, and can be taken off; **Add a pattern** adds one. **Only in these industries** (`industries`) limits a role type to postings in the industries you pick, from those under `[[promote.industry]]` that Settings › **Cities and industries** edits, judged as that section judges them. With none, it takes any industry. A name none of them has is refused, since names are matched exactly and the role type would take nothing for it; one written that way by hand is kept until you take it off, and the section and `pyrite doctor` both point it out.
- A title goes to the first role type that takes it, so the arrows change the order. **What drafts lead with** is the role type's line under **Emphasis by track** in `run-notes.md`, which follows a rename and goes when the role type does. **Roles so far** is the line of that name above it, which tells the daily run what kinds of role you've gone for. It's prose in your own words, so it's a text box rather than kept in step with the role types' names, and left exactly as it was until you change it.
- **Senior titles** edits `level_top` and `level_mid`, and **Never these titles** edits `exclude_titles`. Under it, **Common ones to leave out** offers groups to tick, such as *Not sales or marketing* or *Not healthcare*: ticking one adds its words to the list, and clearing it takes them off. None of them catches an engineering title, so *Not driving or warehouse* names truck and delivery drivers rather than every driver. **Advanced** edits the skill points in `keywords` and the `flags`, written a row to a line once one changes.
- Each role type is changed a key at a time, so comments and keys the section doesn't edit stay as they were. A list such as `industries` is changed a name at a time, keeping its comment.
- **Try a title** says which role type would take a job title, or why none does.
- **Your prospects with these changes** scores every prospect that a board found and you haven't moved on, with the scorer `pyrite rescore` uses, and lists the ones that would be dropped and the scores that would change. One you've acted on is marked as kept, since a rescore leaves it. Saving changes `search.toml` only: [Rescore now](#rescore-now) or `pyrite rescore` then scores your prospects again, and `pyrite discover --fresh` looks again at postings dropped before.
- **Before you save** points out a new title that **Never these titles** would drop, with a button that takes the word that drops it off the list there and then, and **Try a title** offers the same. It also points out a title that an earlier role type takes first. A role type with no name or no titles, two with the same name, taking off every role type, and a pattern that can't be read or would match any title are refused.

### Where you'll work

**Where you'll work** sets which locations count. **Home and distance** comes first: where you live, as a town and its state or a ZIP code, and how many miles from it count as local, so every town that close counts without being listed ([Miles from home](prospects.md#miles-from-home)). It shows where it found home and the nearest towns within the miles, as a check that it's the home you meant, and refuses a home the Census Bureau's list doesn't have once that list is here. **Places** are plain names, such as "Springfield, IL" or a whole state, each matched as whole words in any case, and a place ending in a state also matches the state written out or first. They go under `places` in `[location]`. Patterns written by hand under `local` and `local_exact` stay as they are, and **Advanced** shows them and adds or removes one at a time. It does the same for `remote_home` and `remote_elsewhere`, which replace the built-in reading of a remote role's place, which assumes you're in the US: a remote role naming one of yours under `remote_home` is open to you, and one naming only those under `remote_elsewhere` isn't. Either one set replaces the built-in lists, so outside the US set both, and the section says when only one is set. Taking off a list's last pattern takes the list out, and the built-in reading is back. Two switches set whether remote roles count and whether you'll relocate for an onsite role elsewhere. A change to your places that leaves a city promoted under Settings › Cities and industries outside them names that city, since its onsite postings are dropped before promotion counts. The hub's card leads with the miles and home, then counts places and patterns apart. **Test a location** judges anything a board might write, such as "Remote - US", with the filters' own code and your settings as drafted, and says why. **Your prospects** counts the postings still new under Prospects, found on the boards, as local, remote, kept or dropped, now and after the change, and lists the ones that would move. They keep their place until a rescore, which [Rescore now](#rescore-now) runs from here. **Area for the Industries tab** sets `state`, `metro` and `country` under `[market]`, and names a state or metro area the BLS doesn't, once Pyrite has its list of them. The model that researches outlooks is on the Settings tab, under Claude.

### Companies to watch

This section edits the job boards Pyrite reads every morning, `[watch.greenhouse]`, `[watch.lever]`, `[watch.ashby]` and `[watch.workday]` in `search.toml`, with the companies you check by hand, what Workday sites are searched for and how many pages of each search are read.

- **Add a company** takes a careers page address and works out the board from it: `boards.greenhouse.io/<board>` (or `job-boards.greenhouse.io`), `jobs.lever.co/<board>` or Lever's EU site `jobs.eu.lever.co/<board>`, `jobs.ashbyhq.com/<board>`, or Workday's `<tenant>.<wdN>.myworkdayjobs.com/<site>` or `<wdN>.myworkdaysite.com/recruiting/<tenant>/<site>` (with or without `<tenant>.` in front). The address of one job on the board works too. An Ashby board's name may have spaces, as in `jobs.ashbyhq.com/Acme%20Labs`. Check the company's name it guesses, then **Add to the watchlist**. A company's own careers page often sends its Apply links to one of these boards, so open a job there and paste where Apply goes. An address on any other site is offered for **Check by hand** instead.
- A Workday careers site on a company's own domain is refused, saying so: its address doesn't say which Workday tenant and server are behind it, and Pyrite never opens a pasted address to find out. A job's Apply link there often goes to a `myworkdayjobs.com` address, which works.
- **Watched boards** lists each board with its company's name and key, a Workday site as its tenant, server (`wd1`, `wd5` and so on) and site, whether a Lever board is on Lever's EU site, and how many postings it listed at the last run, or why it failed. Each is its own line in `search.toml`, changed or taken off on its own, so the comments around it stay. A Lever board on the EU site is written `acme = { name = "Acme", eu = true }` and read from Lever's EU feed. Taking a board off stops it being read from the next run; jobs already found there stay where they are.
- **Test** reads one board once, as `pyrite sources` does, and says whether it answers and how many postings it lists. It saves nothing. It only ever reads that board's own feed on Greenhouse, Lever, Ashby or Workday, built from the key, never an address sent from the page. A board from a `myworkdaysite.com` address is read from the same tenant's `myworkdayjobs.com` feed.
- **Check by hand** is `[[manual_check]]`: companies and sites with no board Pyrite can read, which the Sources tab lists as a reminder. Each entry is changed where it is, a key at a time, so comments between entries stay. A new one goes after the last, and one taken off goes with its own lines and the comments just above it. Taking off the last one leaves a commented-out example where the list was, and the next one added takes its place.
- **Workday searches** are `queries` under `[workday]`. A Workday site has no full list to read, so Pyrite searches each one for these, and what they find still goes through your filters.
- **Pages per search** is `max_pages` under `[workday]`: how many pages of 20 postings each search reads, from 1 to 10, 2 if it isn't set. Each page is a request to every watched Workday site for every search, so raising it multiplies the requests each run, and a site asked too often may stop answering for a while. A search stops early once a page comes back short.

### Rescore now

**Rescore now** acts on what the previews in Roles you want and Where you'll work show. A save in Where you'll work or Roles you want changes `search.toml`, not the prospects already found. Once a save leaves any of them scored otherwise than your settings would score them now, with another score, role type or place, or dropped, **Your prospects** in either section says how many and offers **Rescore now**. It first copies `data/pyrite.db` into `data/backups/`, as **Back up now** does, then does what `pyrite rescore` does, and says what happened: how many it kept with new scores, which it dropped, and how many you've acted on it kept as they were. It's refused while any run is going, a pan the timer started too, and in the demo. If you'd rather wait, the next pan does the same before it reads the boards, and it too copies the database first when it would drop anything, or leaves the rescore to the pan after if the copy can't be made. The database records the settings its prospects were scored with, and a pan rescores when they've changed, as it does after an update that changes scoring. Only the settings that decide what's kept and its score count: `[location]`, each `[[track]]`, `[scoring]`, the industries under `[promote]` and `min_score`. Postings left out when they were found aren't prospects, so a rescore can't bring them back. Under **Your prospects**, both sections show a few of the postings the boards listed in the last 30 days that were left out for their titles (in Roles you want) or their places (in Where you'll work), and which of them the change in the form would let in. Saving doesn't bring those back by itself, since a board check passes over a posting it left out before: `pyrite discover --fresh` reads the boards again for them. Postings left out before this version have no title kept, so they aren't counted.

## Sections that save nothing

Three sections show what they find and save nothing:

- **Tools check** lists what Pyrite uses on this computer, the same programs `pyrite doctor` checks: python-docx and LibreOffice or Word, which every draft needs, `pdftotext`, Claude Code, reply detection, and whether this copy can update itself, which needs a git clone and git. Each says what it's for, what still works without it, and how to get it. Claude Code and reply detection are set up on the Settings tab, so theirs have a button there. **Check again** asks Claude Code again rather than using its answer from the last minute. A missing program every draft needs goes on **Needs you**.
- **Workspace and backup** names the folder in use and whether `PYRITE_HOME` or `.pyrite-home` chose it. `data/pyrite.db` is the one file there that can't be made again, so **Back up now** copies it into `data/backups/`, whole even while a run is writing to it, and keeps the newest 10. The section also says whether the folder is a git repository that keeps the database, when it was last committed, and how to put a copy back. A copy on the same computer is lost with it, so copy `data/backups/` somewhere else from time to time. The section shows as set while the newest copy is under two weeks old.
- **What comes first** and **Schedule and mail** are set on the Settings tab, under **Cities and industries** and **Daily run**, and their cards open it there. On Windows, Daily run also sets up the pan and the daily run in Task Scheduler. The Schedule and mail card says when each starts, such as *Pan 05:15, daily run 07:00*, or that nothing starts by itself yet, and shows as set once both are scheduled and turned on. It names where replies are read from too, or that reply detection isn't set up, which is optional and so isn't counted. It asks only about the two tasks Daily run makes, so a task made by hand isn't seen here. On macOS and Linux, where the runs are scheduled outside Pyrite, the card says so.

## Your facts

The **Facts** tab shows `profile/facts.md` and `profile/approved-terms.txt`, the two files that say what a resume may claim. The fact bank is shown a section at a time. Click **Edit** on a section, change it and **Save**, or use **Add a section**. Sections named "Do not use" and "Unsupported" are marked **Approves nothing**, because the assay never treats them as a source.

- A save takes effect the next time a draft is checked. Drafts that already passed aren't checked again by themselves.
- The file from before each save is kept in the Profile tab's History, where **Put back** restores it.
- In `approved-terms.txt`, a line starting with `#` is a comment. It approves nothing, so adding one needs no code.
- If the file changed on disk after the tab loaded it, the save is refused and nothing is written.
- To block a term by name, it also has to be listed under `[guard]` in `search.toml`. That can't be done from the dashboard.

The dashboard has no login, so anyone who can open it can change these two files. It only listens on this machine unless you add names under `allowed_hosts`, written as a list such as `['workstation']`. Anything else there is ignored, and `pyrite doctor` says so. The demo's facts can't be changed.

### Confirming with a code

A save that would let drafts say more than before asks for a code first. On the Facts tab that's adding a line to `approved-terms.txt`, or taking an item off "Do not use" or "Unsupported". Saves that only add a block, or change facts, go straight through.

1. Save as usual. Instead of saving, the tab shows a box saying what the change would let drafts do, with a space for **Code from the notification**.
2. A notification titled **Pyrite code: 123 456** appears in the corner of the screen. It says to type the code into the dashboard and names what it confirms. On Windows it's labelled Windows PowerShell, the app Pyrite uses to show it, and it stays up until you close it. If it's gone, Windows key + N shows it again.
3. Type the code into the box on the dashboard and choose **Confirm**. The change is saved.

The notification can't accept or refuse anything itself: its **Close** button only closes it. Nothing is saved until the code is confirmed on the dashboard, and **Cancel** there puts the form back.

- A code works once, for the change it names, for 2 minutes. Five wrong tries end it and nothing is saved. **Send a new code** replaces it.
- No notification, or Focus Assist hid it? `pyrite code` in a terminal on this computer prints the code waiting and what it's for.
- A new workspace, made by the dashboard's setup or `pyrite init`, needs no codes while it's being set up, since nothing in it is yours yet to loosen. **Needs you** says so. Once every required section on the Profile tab is set, codes start, for good: emptying a section afterwards doesn't stop them. A workspace made before this needs codes as it always did. `data/setting-up.json` marks a workspace that's still being set up.
- The server decides what needs a code, by comparing the files before and after, so the page can't skip it. It's not a password: anyone who can see this screen can read the code. It stops a change made from another device, or by something driving the browser, without the person at this computer seeing it named.
- Notifications come from each system's built-in route, with nothing to install: Windows PowerShell's toast, AppleScript on macOS, and `notify-send` on Linux.
