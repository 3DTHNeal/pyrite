# Your profile and facts

[All of the guide](README.md) · Inside: [How the fact check works](inside-fact-check.md), [How postings are ranked](inside-ranking.md), [How the AI usage review is checked](inside-ai-usage.md)

## Your profile

The **Profile** tab brings together everything Pyrite knows about you and your search. Two of its sections, What comes first and Schedule and mail, are set on the Settings tab, and open it there.

![The Profile tab in demo mode: Needs you, then a card for each section with what it holds and whether it's set, then History](screenshots/profile.png)

- **Setting up** shows while a new workspace is being set up: how many required sections are set, and a button to the next. Until they are, the required sections come first and the others fold under **Optional, any time**, which also has a way to turn on [Work search](work-search.md) if you're claiming unemployment. Each section then has **Save and continue**, **Skip for now** for an optional one, and a way back, and the rail beside it shows the progress. [The guided way](setup.md#the-guided-way) covers it. It ends for good once every required section is set, on the page or in the files, with **Setup done** shown the next time you open Profile until you hide it, for two weeks at most.
- **Needs you** is the workspace's health check: what setup still needs, the same findings as `pyrite doctor`, each with a button to the section that fixes it. It's made again each time the tab opens. Its count is the same as To do's **Finish setup**, so a note that asks for nothing is listed and not counted. While the card above it says the next step with your resume, **Needs you** leaves that one to it. A finding about Cities and industries opens that part of the Settings tab. If `search.toml` can't be read, or holds a setting of the wrong kind, that comes first, naming the line, and the rest of the tab still opens.
- Each section shows what it holds now and when the Profile tab last changed it. **Where this goes** names the files and settings it writes, and how to make the same change by hand.
- **History** lists every save made on the Profile and Settings tabs, newest first. Pick a file to see what putting back its earlier copy would change, then **Put back**. A save that changed several files, such as your name in `search.toml` and the master resume, offers **Put back this whole save** too, so the files don't end up disagreeing. Putting back is a save like any other: the files as they are now are kept too, and a copy that would let drafts say more asks for a code. The latest 50 copies of each file are kept in `data/history/`.
- A section with edits you haven't saved shows how many, with **Discard** and **Save changes**. Leaving it asks first. If a file changed on disk after the tab loaded it, the save is refused and nothing is written.
- The address names the section, as `#profile/achievements`, so a bookmark or reload comes back to it.
- In a section with an editor, every change is worked out by the code a save uses, before you save. **What changes in your files** shows each file's lines as they'd change, **Before you save** says anything worth knowing first, and a change that needs a code says so and why.

## About you

The sections under **About you** say who you are and what drafts may claim. Each has its own heading here, in the order the Profile tab lists them.

### Name and contact

This section sets your name, each part of the contact line and the paper size. A change goes everywhere the name or contact line appears: `[candidate]` and `[documents]` in `search.toml`, Contact in `facts.md`, the `# Name` and `@` lines of `profile/resume.md` and `profile/cover-letter.md`, and the name the letter signs with, on its own line under any closing, such as "Sincerely,", "Many thanks," or "Looking forward to hearing from you,". If the assay reads the contact line from a file outside `profile/`, the section names it, since you change that one yourself. A draft you haven't sent keeps the name it was written with, and the assay holds it to the new one, so saving a new name lists the jobs whose drafts still open with the old one or sign off with it. **Check again** rebuilds the documents but never changes a draft, so change the `# Name` line of each, and a letter's signature, with **Edit** on the job, or **Draft again**; until then the Ready desk and **To do** say which, and offer the job's panel rather than **Check again**, which would only fail and use one of its tries. A new contact line works the same way: saving it lists the jobs whose drafts still have the old `@` line, the assay blocks such a draft once, quoting the line it has and the one it needs, rather than again for the links and numbers in it, and the Ready desk and **To do** offer the job's panel rather than **Check again**. A letter signed with a name other than yours is blocked, after any closing, after a last sentence with no closing, as in "Thank you for your consideration." with the name on its own line under it, and however the name is written: "Sincerely, Dana Lee.", "-- Dana Lee", "dana lee", or after a dash on the closing's line, "Warm regards — Dana Lee", also when that ends the last paragraph, as in "… about the role. Thank you — Dana Lee". Your title after your name and a comma or a dash, as in "Alex Rivera, Principal Firmware Engineer" or "Alex Rivera — Principal Firmware Engineer", is read as a title, held to your record as any is, and your name isn't taken for its employer. Your name with words left out from its first, as "Alex Rivera" for Alex Jordan Rivera, an initial for a word, as "A. Rivera", the start of your first name, as "Alex" for Alexandra, and a suffix such as "Jr." or letters after a comma all count as yours; a word your name doesn't have, such as "Quenby" for Quenby-Hart, doesn't.

![Name and contact, with a field for each part of the contact line and the top of every document beside them](screenshots/profile-basics.png)

### Work history

This section edits employers, roles, titles, places and dates, and lines such as Education. Each change is made to its own line of the Timeline in `facts.md`, so notes after the dates and the way you wrote things stay. The same change is made to the matching `###` and `####` headings in `profile/resume.md`, and an employer's dates follow its roles when they matched them before. An employer you worked at twice has a heading for each time, and a change goes only to the one whose dates and roles match. When they don't show which one it is, the resume is left as it was and a note says so. A role is refused if `facts.md` wouldn't read it back as typed, such as a title with a comma that isn't in your master resume. **On every resume** sets `expected_on_resume`.

![Work history, with an employer's roles, places and dates as fields and the headings drafts must use beside them](screenshots/profile-history.png)

### Import facts

Claude drafts fact lines from a resume or cover letter you already have. Paste it, or pick it as a .docx, PDF or .txt file, which is read to text on this computer as [Start with your resume](#your-profile) reads one. Claude gets only that text, fenced as data, and the names of your fact sections. It runs with no tools at all, from an empty folder outside your workspace, so it can't read or change a file. It must hand back one JSON object in a fixed shape, and an answer of any other shape is refused whole: nothing is shown, and the run counts as failed. Each line it proposes must quote, word for word, the words of your document it rests on, and may say no more than that quote: a number, name or specialist term the quote doesn't have, a quote of under three words, or a line sharing few of its words with its quote, and it's left out. So is a line whose quote isn't in your document, that can't be one line of `facts.md`, or that your facts already have, and the section says how many were.

![Import facts, with a box to paste a resume or letter into and a button to pick a file](screenshots/profile-import-facts.png)

A line can still use its quote's words and turn them round, so three plain rules mark one with "Check this one" and show the whole sentence it's from: where your words may say you didn't do it ("I did not build the test rig myself"), where they may say someone else did ("My manager led the migration"), and where a line's two numbers go the other way round ("from 4 days to 9" for "from 9 days to 4"). They don't catch every wording, and now and then mark an honest line, so read each line before you keep it.

Each suggestion shows its quote. **Keep** it as it is or edited into your own words, under the section you choose, or **Drop** it. The kept lines go through the usual save, with the diff first and History after, each with an id when your facts already use them (see [Binding numbers to facts](assay.md#binding-numbers-to-facts)), and a line that names something on Off limits is pointed out first. Nothing is written until you save, and the document isn't kept. Each run is counted under **Importing facts** on the [Claude usage](schedule.md#claude-usage) panel.

### Achievements

This section edits the themed sections of `facts.md` a fact at a time, keeping any lines under a fact with it, and adds sections before "Do not use". The **achievement builder** turns what you did, the before and after, and where it was measured into one fact line, and points out filler words, a percentage with no setting, and "Led" or "Managed" on a role whose title doesn't support it. Where it was measured is saved under **Wording** in `run-notes.md`, so drafts keep it. A fact that names something on Off limits is pointed out before you save.

![Achievements, with the achievement builder closed above a section of five facts, one to a line](screenshots/profile-achievements.png)

Lines you confirmed as honest from a blocked draft are in `facts.md` under **Confirmed lines** ([The assay](assay.md)). They aren't facts, so this section doesn't list them: **Advanced** shows them with the rest of the file, where you can change one or take it off.

A fact's id, which a draft cites it by (see [Binding numbers to facts](assay.md#binding-numbers-to-facts)), shows beside it as `#id` and stays with it when you change its wording. **Give every fact an id** adds one to each fact that has none, made from its first words, when you save; that turns binding on. Once your facts use ids, a fact you add here gets one too, and **Needs you** names any fact still without one, since a draft can't cite it.

### Interview me

A short interview about one role from your Timeline, or one kind of work such as hiring: six questions on what you built, how big it was, the number that shows it worked, the tools you used yourself, what you led, and what colleagues came to you for. Answer what you can and skip the rest. Claude turns your answers into fact lines in your own words, under the same rules as Import facts: no tools, the fixed JSON shape, and a word-for-word quote from your answers for every line, or it's left out, with the same marks on a line to check. You keep, edit or drop each, and nothing is saved until you save. Your answers aren't kept. Each run is counted under **Interview me** on the Claude usage panel.

![Interview me, with the role it's about and the first three questions](screenshots/profile-interview.png)

### Off limits

This section lists what drafts must never mention and what you haven't done. **Block it** adds a line to "Do not use" or "Unsupported" in `facts.md` and a pattern to `forbidden` or `unsupported` under `[guard]`, written to catch plurals, hyphens and spacing. A capitalized name under "Do not use" is blocked by name even with no pattern, and the section lists those. A name that your sources also state as fact can't be blocked that way, so it's named with a button to add a pattern. **Test a sentence** shows how the assay reads any sentence, including when a denial makes a claim acceptable. **Advanced** shows and edits the patterns themselves. Taking anything off asks for a code. **Not blocked by a pattern** lists the lines under "Unsupported" the assay can't catch: **Block as worded**, or stop asking about them with a reason.

![Off limits, with what drafts must never mention beside what you haven't done, and a tested sentence that would be blocked](screenshots/profile-offlimits.png)

### Skills and terms

This section shows `approved-terms.txt` a term at a time, under the comments that group them. Taking a term off saves straight away; approving one asks for a code.

![Skills and terms, with six approved terms and a box to approve another](screenshots/profile-skills.png)

### Blocked words

When the fact check blocks a resume for a word none of your sources has, each finish logs the words it blocked on that job's timeline, as **The assay blocked terms**, since the daily run's retries replace a draft's latest check result. Checking the same draft again logs nothing new. **Blocked words** gathers them across every draft, a row a word, the one blocked most often first, with the jobs it was blocked in.

![Blocked words with nothing waiting, as in the demo, and what approving a word means beside it](screenshots/profile-blocked.png)

- **It's true of me** adds the word to `approved-terms.txt` through the usual save, which asks for a code, as approving one under Skills and terms does. Only a word the list shows can be approved here.
- **Leave it blocked** stops listing it and changes no file the assay reads, so drafts go on being blocked for it. **Left blocked** lists those, with **List it again**.
- A word leaves the list once your sources have it, whether you approved it or wrote it into `facts.md`. A cover letter's unfamiliar words only warn, so they aren't listed.

### Gaps to answer

You may have done something you never thought to put in `facts.md`, and then every draft for a job that asks for it says you haven't. Each tailored draft's `notes.md` lists its gaps, numbered, under **Gaps to prepare for**. **Gaps to answer** on the Profile tab reads those lists in every application's folder and groups the ones that name the same requirement, most often raised first. No AI is involved in that: gaps are grouped by their words, so each one shows what every application's notes said and you can see a group is one question before you answer it.

![Gaps to answer, with a chip for each size and two requirements in triage that two applications each raised](screenshots/profile-gaps.png)

A new gap waits in **Triage** until you say how big it really is:

| Size | What it means | What it writes in `facts.md` |
|---|---|---|
| **Can talk past** | What you've done is close enough to carry it in an interview | A note for the drafter, and a fact if you give one |
| **Partial gap** | You've done part of it, and part is missing | The same |
| **Complete gap** | You haven't done it | A line under "Unsupported", in the gap's words or yours |
| **Closed** | You've done it | The fact that shows it, or a note naming the one you already have |
| **N/A** | It isn't a real gap, such as a choice about travel | A note. Drafts still can't claim it, and it's no longer counted or asked about |

- The chips above the list choose the size on show, and count what's in it. Nothing you've sized goes away: **Edit** changes it, and **Back to triage** asks about it again.
- To size several at once, select them, choose a size and a note to keep with each, and press **Set**. **Closed** isn't offered there, since each one needs a fact of its own.
- A fact goes in as you write it, in the section you choose, made if it isn't there. Say what you did, where, and a number if there is one. One whose words match a line you already have offers that line, since drafts written before it was added didn't have it.
- A note goes under "Unsupported" as a comment the drafter reads. It approves nothing: the assay reads past it. To have the assay block a complete gap as a claim too, add it on Off limits.
- A new size takes the place of the one before, with its note and any line it put under "Unsupported". Taking that line away asks for a code. A fact it added stays, since it's still true.
- A gap raised by one application is listed only when you ask. A line already under "Unsupported" counts as a complete gap, and one every application's notes call settled isn't listed. Pay is never asked about, since what a job pays is no gap in what you've done.
- Answers go through the usual save, with the diff first and History after. Which gaps you've sized is kept in `data/gap-answers.json`, and only an answer the save really put in `facts.md` counts.
- Each draft you haven't sent whose notes list a gap you size gets a **Rework** item on the to-do list, since it was written without your answer: use **Refresh resume** or **Tailor this one first**, or **Got it** to keep it as it is. One you mark **N/A** with no note flags nothing. Sent applications are records and aren't flagged. Once a gap in triage comes up in three applications or more, the to-do list has a **Gaps to answer** item that opens this section.

#### Work with my agent

**Work with my agent** does the same in a chat, for up to 12 gaps at a time. Your agent, which is Claude Code, asks what you've done, a gap or two at a time, and one message of yours can cover several. When your words settle a gap it proposes a size, with the fact or the note to go with it, and you **Accept**, edit or **Turn down** each one. What you accept joins your unsaved changes, and nothing is written until you save.

Pyrite's own code holds the agent to this, whatever it says:

- It has no tools and never sees your files. It's given the chat, the gaps you chose with what your notes said, and the lines of your fact bank about your work.
- A new fact has to quote your messages word for word, and one with a number, name or term you didn't say is left out. One where your words may say someone else did it, or that you didn't, is marked for you to read.
- It can't close a gap or make it smaller with nothing to show, and can't call one complete or **N/A** unless you said something it can quote.
- What the checks leave out is listed under its message, with why.

These checks can miss things, so read each fact before you accept it. Each message is a Claude run on your plan, counted on the Claude usage panel. The chat isn't saved: it's still there if you look at another tab, and gone once the page reloads.

`pyrite gaps` lists the gaps in triage in a terminal and `pyrite gaps answer` sizes one, as [Common commands](commands.md) shows.

### Coverage by role

For each kind of role under Roles you want, what its postings of the last 90 days ask for and how much of your fact bank speaks to it. What a posting asks for is read with the skill terms under `[scoring]` `keywords`, the patterns that score it, and a fact speaks to a term when its line matches the pattern. Each kind of role reads its 300 most recent postings, and shows the share of what they ask for that two or more fact lines back, weighted by how many postings ask, and its **thin** terms: those asked for that one fact line or none backs, the most asked first. **Everything asked** lists every term with how many postings ask and which sections back it. No AI is involved and nothing is written. A thin term that's true of you is worth a fact under Achievements; one that isn't is better left, since the fact check stops drafts claiming it either way.

![Coverage by role, with the share backed and the thin terms for two kinds of role](screenshots/profile-coverage.png)

### My roles

What drafts should prioritize from your background for each kind of role: a degree, a project, a whole section of your facts or a single one. Every role type under Roles you want has a card, and **+ Add a role** makes one of your own, such as product management. A role of your own takes a job by words in its title, so a product manager's job at an AI company counts as product management even though Pyrite filed it under AI. A job is one role: the one whose title words it has, the longest if it has two roles', or else the one named for its role type. The card says how many open jobs it takes.

Search your background and press **Lead with** or **Also use**. A draft puts what it leads with first, in your order, wherever the posting has a use for it, and uses the rest where the posting gives a reason to. That goes for the daily run, **Tailor these now**, **Refresh resume**, **Refresh cover letter** and **Draft again**. A resume or letter already written stays as it is until one of those writes it again. A pick only points at a fact you've approved, so it adds no claim and the fact check is the same. One whose fact has since been reworded or taken out is marked, and drafts skip it.

**Suggest picks** has Claude choose from the same list, going by the role and up to five of its recent postings. It answers with numbers from your list and a reason for each, so it can't add anything to your background. Nothing is kept until you take a suggestion and save.

The picks are kept under **My roles** in `run-notes.md`. A line of your own under a role there is kept, and a draft for that role is told it. A run that doesn't write a draft isn't given the section. Renaming a role type under Roles you want renames its picks too, but a job already drafted keeps its old role type, so give the role title words if you want its picks there. What you wrote under **Emphasis by track** still counts, and shows on the role's card.

![My roles, with what a product management role leads with and what Claude suggests adding](screenshots/profile-my-roles.png)

### Master resume and letter

This section edits `profile/resume.md` and `profile/cover-letter.md`: the headline, the text under each heading, and the letter's body. The name, contact line and headings come from the sections above and can't be typed here. A master with no contact line fails every draft, so when one lacks it, the section opens with the line from Name and contact put under your name, ready to save, and says so; saving **Name and contact** does the same. Its fact check also fails a master that lacks what the assay needs before it reads a draft, such as that line. Each change runs the fact check on both, and lists what only the master says, such as a number not in `facts.md`. Drafts may use those, because the master is an approved source, so it's worth checking each is true. If `heading_source` names another file, the section says so. Work history writes the resume's headings, so the form can be whole with nothing under it. The section counts as set once the resume has something under its headings and the letter has a body, since every draft starts from them, and **Needs you** says which is missing until then. With `cover_letters = false` under `[run]`, the letter isn't needed.

![Master resume and letter, with the headline, summary and skills as fields and both documents passing the fact check](screenshots/profile-masters.png)

### Generic resume

A resume for no particular posting, as when a recruiter asks for one without a req. Pick what it leans towards, a section of your facts, a track from your run notes or, while it's sealed, your [AI usage review](ai-usage.md), or no lean for a balanced one, and **Write one**. It runs in the background, won't start while another run that has Claude write is going, and is built only if it passes the assay. Each one made is listed with its lean and the assay's verdict, with links to its documents while that verdict is a pass that still holds. [A generic resume](documents.md#a-generic-resume) says how it's written and checked.

![Generic resume, with a choice of what it leans towards and none made yet](screenshots/profile-generic.png)

### AI usage review

An evidence-based review of how you use AI, for the jobs that ask about it. **Gather evidence**, or `pyrite ai-usage gather`, counts how you use AI tools from the Claude Code transcripts and git repositories you name under **What the evidence is counted from**, which sets `[ai_usage]` in `search.toml`, with no model involved and nothing copied but figures. Add or take off a transcripts folder (usually `~/.claude/projects`), a local git checkout, or the emails your commits are signed with, and the preview says which paths don't exist before you save. **Write the review**, or `pyrite ai-usage review`, has Claude judge that evidence, with no tools and nothing else to read, and Pyrite checks every line against it. The review is the AI's, so the section shows it read-only: you can **Hide** a line, and **Show** it again, but not edit one, and a change by hand breaks its seal so it stops counting. While it's sealed, its fact lines count as facts where a job asks for AI skills, or a generic resume leans towards AI, and nowhere else. [The AI usage review](ai-usage.md) covers all of it.

![AI usage review, with the transcripts, repositories and emails its evidence is counted from](screenshots/profile-ai-usage.png)

## Your search

The sections under **Your search** decide which postings Pyrite keeps. Lists in `search.toml` are changed an item at a time, so the other items, their lines and any comments among them stay as they were. On **Roles you want** and **Where you'll work**, what you type in a list's box is added when you leave the box or save, as **Add** does, except a pattern, which waits for its button.

### Roles you want

This section edits the kinds of role Pyrite keeps: each `[[track]]` in `search.toml`, and the `[scoring]` lists that go with them.

![Roles you want, with the first role type's job titles and patterns](screenshots/profile-roles.png)

- A role type has a name, **Job titles** written plainly under `titles`, and **Needs a senior title** (`needs_level`), which is waived [near home](prospects.md#miles-from-home). A plain title matches as whole words in any case, so "data engineer" takes "Senior Data Engineer, Platform" but not "Data Engineering Manager". Patterns written by hand under `title` are shown and kept, and can be taken off; **Add a pattern** adds one. **Only in these industries** (`industries`) limits a role type to postings in the industries you pick, from those under `[[promote.industry]]` that Settings › **Cities and industries** edits, judged as that section judges them. With none, it takes any industry. **Only in my area** (`local_only`) limits it to postings that count as local. A name none of them has is refused, since names are matched exactly and the role type would take nothing for it; one written that way by hand is kept until you take it off, and the section and `pyrite doctor` both point it out.
- A title goes to the first role type that takes it, so the arrows change the order.
- **What drafts lead with** and **Roles so far**, under **Advanced**, are notes for the daily run. The first is each role type's line under **Emphasis by track** in `run-notes.md`, which follows a rename and goes when the role type does. The second is the line of that name above it, which tells the daily run what kinds of role you've gone for. It's prose in your own words, so it's a text box rather than kept in step with the role types' names, and left exactly as it was until you change it.
- **Never these titles** offers groups to tick, such as *Not sales or marketing* or *Not healthcare*: ticking one adds the words it has that the list lacks, and clearing it takes those off again. None of them catches an engineering title, so *Not driving or warehouse* names truck and delivery drivers rather than every driver. **Advanced** holds the rest, which works as it comes: **Senior titles** (`level_top` and `level_mid`), **Words to drop** (`exclude_titles`, the list the ticks add to), **Score limits**, the skill points in `keywords` and the [`flags`](prospects.md#flags), written a row to a line once one changes.
- Each role type is changed a key at a time, so comments and keys the section doesn't edit stay as they were. A list such as `industries` is changed a name at a time, keeping its comment.
- **Score limits**, under **Advanced**, sets `min_score`, `tailor_min_score` and `relocate_min_score` under `[run]`: the least a board check keeps, the score under which a draft is written after the rest, and the least for a job kept only for a [preferred city](prospects.md#preferred-cities-and-industries), 10 over the first when left empty. Each is a whole number from 0 to 100, and **Your prospects** shows what a new keep limit would drop or bring back among the prospects you have. A second limit under the first is pointed out, since no draft would then go last for its score.
- **Try a title** says which role type would take a job title, in your area only or anywhere, or why none does.
- **Your prospects with these changes** scores every prospect that a board found and you haven't moved on, with the scorer `pyrite rescore` uses, and lists the ones that would be dropped and the scores that would change. One you've acted on is marked as kept, since a rescore leaves it. Saving changes `search.toml` only: [Rescore now](#rescore-now) or `pyrite rescore` then scores your prospects again, and the next board check reads again the postings left out before that the new settings let in.
- **Before you save** points out a new title that **Never these titles** would drop, or a title you have that a word you add there would drop, with a button that takes the word that drops it off the list there and then, and **Try a title** offers the same. It also points out a title that an earlier role type takes first. A role type with no name or no titles, two with the same name, taking off every role type, and a pattern that can't be read or would match any title are refused.

### Where you'll work

**Where you'll work** sets which locations count. While a new workspace is set up, it asks whether you want onsite jobs in the town **Name and contact** gives, or in which town with none there, and setup waits for the answer: the towns within 25 miles too, only that town, or remote only. **Home and distance** comes first: where you live, as a town and its state or a ZIP code, and how many miles from it count as local, so every town that close counts without being listed ([Miles from home](prospects.md#miles-from-home)). It shows where it found home and the nearest towns within the miles, as a check that it's the home you meant, and refuses a home the Census Bureau's list doesn't have once that list is here. **Places** are plain names, such as "Springfield, IL" or a whole state, each matched as whole words in any case, and a place ending in a state also matches the state written out or first. A town with its state counts [with its suburbs](prospects.md#miles-from-home), as far as **Miles around a city** says. They go under `places` in `[location]`. Patterns written by hand under `local` and `local_exact` stay as they are, and **Advanced** shows them and adds or removes one at a time. It does the same for `remote_home` and `remote_elsewhere`, which replace the built-in reading of a remote role's place, which assumes you're in the US: a remote role naming one of yours under `remote_home` is open to you, and one naming only those under `remote_elsewhere` isn't. Either one set replaces the built-in lists, so outside the US set both, and the section says when only one is set. Taking off a list's last pattern takes the list out, and the built-in reading is back. **Titles near home** takes a title with no senior word there. Two switches set whether remote roles count and whether you'll relocate for an onsite role elsewhere. A change to your places names any city under Settings › Cities and industries that's outside them and has no state, since it could be any city of that name and its onsite postings are dropped. The hub's card leads with the miles and home, then counts places and patterns apart. **Test a location** judges anything a board might write, such as "Remote - US", with the filters' own code and your settings as drafted, and says why. **Your prospects** counts the postings still new under Prospects, found on the boards, as local, remote, kept or dropped, now and after the change, and lists the ones that would move. They keep their place until a rescore, which [Rescore now](#rescore-now) runs from here. **Area for the Industries tab** sets `state`, `metro` and `country` under `[market]`, and names a state or metro area the BLS doesn't, once Pyrite has its list of them. The model that researches outlooks is on the Settings tab, under Claude.

![Where you'll work, with home and the miles from it, places that count as local, and remote roles ticked](screenshots/profile-where.png)

### Companies to watch

This section edits the job boards Pyrite reads at each board check, `[watch.greenhouse]`, `[watch.lever]`, `[watch.ashby]`, `[watch.smartrecruiters]`, `[watch.recruitee]`, `[watch.personio]`, `[watch.teamtailor]`, `[watch.workable]`, `[watch.oracle]` and `[watch.workday]` in `search.toml`, with the companies you check by hand, what Workday sites are searched for and how many pages of each search are read.

![Companies to watch, with a box for a job board's address and the watched boards under it](screenshots/profile-companies.png)

- **Add a company** takes a careers page address and works out the board from it: `boards.greenhouse.io/<board>` (or `job-boards.greenhouse.io`), `jobs.lever.co/<board>` or Lever's EU site `jobs.eu.lever.co/<board>`, `jobs.ashbyhq.com/<board>`, `careers.smartrecruiters.com/<company>` (or `jobs.smartrecruiters.com`), `<company>.recruitee.com`, `<company>.jobs.personio.de` (or `.com`), `<company>.teamtailor.com`, `apply.workable.com/<company>` (or `<company>.workable.com`), `<company>.fa.<data centre>.oraclecloud.com/hcmUI/CandidateExperience/en/sites/<site>`, or Workday's `<tenant>.<wdN>.myworkdayjobs.com/<site>` or `<wdN>.myworkdaysite.com/recruiting/<tenant>/<site>` (with or without `<tenant>.` in front). The address of one job on the board works too. An Ashby board's name may have spaces, as in `jobs.ashbyhq.com/Acme%20Labs`. Check the company's name it guesses, then **Add to the watchlist**. A Workable job's short link, `apply.workable.com/j/<code>`, doesn't say whose board it is, so it's refused: paste the company's Workable page instead. A Teamtailor careers site on the company's own domain can't be told from its address either; use its `<company>.teamtailor.com` address. A company's own careers page often sends its Apply links to one of these boards, so open a job there and paste where Apply goes. An address on any other site is offered for **Check by hand** instead.
- A Workday careers site on a company's own domain is refused, saying so: its address doesn't say which Workday tenant and server are behind it, and Pyrite never opens a pasted address to find out. A job's Apply link there often goes to a `myworkdayjobs.com` address, which works.
- **Watched boards** lists each board with its company's name and key, a Workday site as its tenant, server (`wd1`, `wd5` and so on) and site, an Oracle one as its address up to `.oraclecloud.com`, a slash and its site, whether a Lever board is on Lever's EU site, and how many postings it listed at the last run, or why it failed. Each is its own line in `search.toml`, changed or taken off on its own, so the comments around it stay. A Lever board on the EU site is written `acme = { name = "Acme", eu = true }` and read from Lever's EU feed. Taking a board off stops it being read from the next run; jobs already found there stay where they are.
- **Test** reads one board once, as `pyrite sources` does, and says whether it answers and how many postings it lists. It saves nothing. It only ever reads that board's own feed on the board's own site, built from the key, never an address sent from the page. A board from a `myworkdaysite.com` address is read from the same tenant's `myworkdayjobs.com` feed.
- **Check by hand** is `[[manual_check]]`: companies and sites with no board Pyrite can read, which the Sources tab lists as a reminder. Each entry is changed where it is, a key at a time, so comments between entries stay. A new one goes after the last, and one taken off goes with its own lines and the comments just above it. Taking off the last one leaves a commented-out example where the list was, and the next one added takes its place.
- **Workday searches** are `queries` under `[workday]`. A Workday site has no full list to read, so Pyrite searches each one for these, and what they find still goes through your filters. Every job a site lists in your area and your preferred cities is read as well, so with no searches, or no `[workday]` table at all, a board check finds only those, and still checks whether the postings it already has are up.
- **Pages per search** is `max_pages` under `[workday]`: how many pages of 20 postings each search reads, from 1 to 10, 2 if it isn't set. Each page is a request to every watched Workday site for every search, so raising it multiplies the requests each run, and a site asked too often may stop answering for a while. A search stops early once a page comes back short.

### Rescore now

**Rescore now** acts on what the previews in Roles you want and Where you'll work show. A save in Where you'll work or Roles you want changes `search.toml`, not the prospects already found. Once a save leaves any of them scored otherwise than your settings would score them now, with another score, role type or place, or dropped, **Your prospects** in either section says how many and offers **Rescore now**. It first copies `data/pyrite.db` into `data/backups/`, as **Back up now** does, then does what `pyrite rescore` does, and says what happened: how many it kept with new scores, which it dropped, and how many you've acted on it kept as they were. It's refused while any run is going, a board check the timer started too, and in the demo. If you'd rather wait, the next board check does the same before it reads the boards, and it too copies the database first when it would drop anything, or leaves the rescore to the board check after if the copy can't be made. The database records the settings its prospects were scored with, and a board check rescores when they've changed, as it does after an update that changes scoring. Only the settings that decide what's kept and its score count: `[location]`, each `[[track]]`, `[scoring]`, the cities and industries under `[promote]`, `min_score` and `relocate_min_score`. Postings left out when they were found aren't prospects, so a rescore can't bring them back. Under **Your prospects**, both sections show a few of the postings a board has listed in the last 30 days that are left out for their titles (in Roles you want) or their places (in Where you'll work), and which of them the change in the form would let in. Saving lets them in: a board check otherwise passes over a posting it left out before, but once the settings that decide what's kept have changed, the next one reads again each posting left out for its title or place that they'd let in now, as it would one it hadn't seen, and the dashboard's status line says how many. A posting left out for its score is read again too when its title and place still pass and the change could raise its score: a lower `min_score`, or any change to what scores it, such as a role type's skills. Its score comes from the whole posting, which isn't kept, so the previews can't show these, and one that still falls short is left out again. Nothing in a terminal is needed. Postings left out before this version have no title kept, so they can't be judged and aren't counted; `pyrite discover --fresh` reads every posting left out again, these included.

## Sections that save nothing

Three sections show what they find and save nothing:

- **Tools check** lists what Pyrite uses on this computer, the same programs `pyrite doctor` checks: python-docx and LibreOffice or Word, which every draft needs, `pdftotext`, Claude Code, reply detection, and whether this copy can update itself, which needs a git clone and git. Each says what it's for, what still works without it, and how to get it. Claude Code and reply detection are set up on the Settings tab, so theirs have a button there. **Check again** asks Claude Code again rather than using its answer from the last minute. A missing program every draft needs goes on **Needs you**.
- **Workspace and backup** names the folder in use and whether `PYRITE_HOME` or `.pyrite-home` chose it. `data/pyrite.db` is the one file there that can't be made again, so **Back up now** copies it into `data/backups/`, whole even while a run is writing to it, and keeps the newest 10 you made. **Put back** beside each copy makes it the database again, after copying the database as it is first, and restarts the dashboard. The board check makes a copy once a day too. The section also says whether the folder is a git repository that keeps the database and when it was last committed, and has **Stop the dashboard** ([Looking after Pyrite](upkeep.md)). A copy on the same computer is lost with it, so name a folder on another drive under **A second folder**, and each backup is copied there too, with `profile/` and `applications/` in a zip ([A second folder](upkeep.md#a-second-folder)). **Your applications** there saves what you've sent as a spreadsheet ([Taking your data out](upkeep.md#taking-your-data-out)). The section shows as set while the newest copy is under two weeks old.
- **What comes first** and **Schedule and mail** are set on the Settings tab, under **Cities and industries** and **Daily run**, and their cards open it there. Daily run also sets up the board check and the daily run, in Task Scheduler on Windows, launchd on a Mac and systemd on Linux. The Schedule and mail card says when each starts, such as *Board check 05:15, daily run 07:00*, or that nothing starts by itself yet, and shows as set once both are scheduled and turned on. It names where replies are read from too, or that reply detection isn't set up, which is optional and so isn't counted. It asks only about the two runs Daily run makes, so a task, timer or crontab line made by hand isn't seen here. Where Pyrite can't reach a scheduler, as on Linux with no systemd for your user, the card says scheduling is done outside Pyrite.

![Tools check, with python-docx, LibreOffice and pdftotext found, and what each is for](screenshots/profile-tools.png)

![Workspace and backup, with the copies on this computer and your applications as a spreadsheet](screenshots/profile-workspace.png)

## Your facts

`profile/facts.md` and `profile/approved-terms.txt` are the two files that say what a resume may claim. The sections under About you edit them a field at a time. For what those forms don't edit, such as the lines at the top of `facts.md`, **Advanced: edit facts.md as text** at the foot of Achievements, and **Advanced: edit approved-terms.txt as text** at the foot of Skills and terms, show the file itself. The fact bank is shown a section at a time. Click **Edit** on a section, change it and **Save**, or use **Add a section**. A save reloads the Profile tab, so the forms show the file as it now is. This was the Facts tab, and an old link to it opens Achievements. Sections named "Do not use" and "Unsupported" are marked **Approves nothing**, because the assay never treats them as a source. **Confirmed lines** is marked **Confirmed by you**: each line there lets that exact line of a draft through, and approves nothing else.

- A save takes effect the next time a draft is checked. Drafts that already passed aren't checked again by themselves.
- The file from before each save is kept in the Profile tab's History, where **Put back** restores it.
- In `approved-terms.txt`, a line starting with `#` is a comment. It approves nothing, so adding one needs no code.
- If the file changed on disk after it was opened, the save is refused and nothing is written.
- To block a term by name, it also has to be listed under `[guard]` in `search.toml`. That can't be done from the dashboard.

Anyone at a browser that holds the dashboard's key can change these two files (see [The dashboard's key](dashboard.md#the-dashboards-key)). It only listens on this machine unless you add names under `allowed_hosts`, written as a list such as `['workstation']`. Anything else there is ignored, and `pyrite doctor` says so. The demo's facts can't be changed.

### Confirming with a code

A save that would let drafts say more than before asks for a code first. As text, that's adding a line to `approved-terms.txt`, adding a line under "Confirmed lines" in `facts.md` ([Confirming a line](assay.md)), taking an item off "Do not use" or "Unsupported", or stating a name that "Do not use" lists, in `facts.md` or a master document, when no pattern under `[guard] forbidden` blocks it: a source that states a name stops it being blocked. Saves that only add a block, or change other facts, go straight through.

1. Save as usual. Instead of saving, the tab shows a box saying what the change would let drafts do, with a space for **Code from the notification** (**Code from the terminal** where the notification doesn't carry it).
2. A notification titled **Pyrite code: 123 456** appears in the corner of the screen. It says to type the code into the dashboard and names what it confirms. On Windows it's labelled Windows PowerShell, the app Pyrite uses to show it, and it stays up until you close it. If it's gone, Windows key + N shows it again. On Linux, the notification only says a code is waiting, since there its text passes through a command line that other accounts on the computer can see. It gives the command to run in a terminal on this computer to see the code and what it confirms, and the box on the dashboard gives it too: this copy's Python and `tools/pyrite.py` by their full paths, followed by `code`, since the launchers put no `pyrite` command on your PATH.
3. Type the code into the box on the dashboard and choose **Confirm**. The change is saved.

The notification can't accept or refuse anything itself: its **Close** button only closes it. Nothing is saved until the code is confirmed on the dashboard, and **Cancel** there puts the form back.

- A code works once, for the change it names, for 2 minutes. Five wrong tries end it and nothing is saved. **Send a new code** replaces it.
- No notification, or Focus Assist hid it? `pyrite code` in a terminal on this computer prints the code waiting and what it's for. The box on the dashboard gives the whole command to type.
- A new workspace, made by the dashboard's setup or `pyrite init`, needs no codes while it's being set up, since nothing in it is yours yet to loosen. **Needs you** says so. Once every required section on the Profile tab is set, codes start, for good: emptying a section afterwards doesn't stop them. A workspace made before this needs codes as it always did. `data/setting-up.json` marks a workspace that's still being set up.
- While `facts.md`, another approved source or `search.toml` can't be read, as when an editor saved it in another encoding than UTF-8, a power cut left NUL characters in it, or it's a link to a drive that isn't connected, every save is refused and names the file, and so is confirming a line or approving a term: Pyrite can't tell what a save would let through without it. Save the file as UTF-8, put back an earlier copy or connect the drive, and try again.
- The server decides what needs a code, by comparing the files before and after, so the page can't skip it. It's not a password: anyone who can see this screen can read the code. It stops a change made from another device, or by something driving the browser, without the person at this computer seeing it named.
- Notifications come from each system's built-in route, with nothing to install: Windows PowerShell's toast, AppleScript on macOS, and `notify-send` on Linux. On Windows and macOS the text reaches it through the environment, which other accounts can't read. `data/confirm-code.json`, which `pyrite code` reads, is made readable only by your account.
