# Writing the documents

[All of the guide](README.md)

Commands use the Windows path `.venv/Scripts/python.exe`. Elsewhere, it's `.venv/bin/python`.

## How the documents are written

Your master resume and letter, and every draft made from them, are Markdown with a few marks of Pyrite's own, one element per line. The builder turns them into Word documents, and the assay reads them, so a master that strays from this form makes every draft fail:

```text
# Your Name                                         your name, exactly as [candidate] name in search.toml
= Senior Data Engineer | Python and Postgres         optional headline under the name
@ Springfield, IL · you@example.com                  the contact line, items separated by " · "
## Summary                                           a section heading
### Acme Data | Jan 2020 – Oct 2026                  an employer and its dates
#### Senior Data Engineer | Springfield, IL | Jan 2020 – Oct 2026     a role, its place and its dates
- Cut nightly batch time from 6 hours to 2 hours.    a bullet
```

- A resume needs `## Experience` and `## Education`. Every `###` and `####` line in a draft must appear word for word in the master resume, so that's where your employers, titles and dates are set.
- A role with no place leaves its field empty, `#### Shift Lead | | Mar 2019 – Dec 2021`. With the bar left out too, `#### Shift Lead | Mar 2019 – Dec 2021`, it's read the same way, since what's there is only dates.
- A letter opens with the same `# Your Name` and `@` lines as the resume, then the letter as plain paragraphs. The assay takes the first `@` line in your approved sources as the one every document must carry.
- `~ Label` is an italic group label inside a role, and `**bold**` works inside a line.

The example's [resume](../example/profile/resume.md) and [letter](../example/profile/cover-letter.md) show the whole form, and `tools/build_resume.py` describes each mark. `pyrite doctor` says when a master is missing one of the lines the assay needs.

### Starting from the resume you have

In the dashboard, **Start with your resume** sits at the top of setup, and on **Work history** and **Master resume and letter** while they're empty. Pick the resume, and it shows what it read, the lines it wasn't sure of under "Check these lines", and the change to each file. If the name on the resume isn't the one Pyrite has, it asks which goes on your documents, and writes the one you pick everywhere, since every draft must open with it. **Save these** saves it all as one save, kept in History like any other, so **Put back** undoes it. Its achievements don't go into `facts.md` this way, so once it's saved, **Draft fact lines from this resume** offers [Import facts](profile.md#import-facts) with the resume already in its box: Claude suggests fact lines from it, and you keep, edit or drop each one. Nothing goes into `facts.md` until you keep it and save. **Write them by hand** opens Achievements instead. The offer stays on Profile, and on To do under **Finish setup**, across tab changes, reloads and restarts until fact lines are drafted from the resume's text, you choose **Write them by hand**, or **Not now**, which puts it away for good: opening Import facts from it, a run that fails, or drafting from other text leaves it standing; meanwhile Import facts opens with the resume's text in its box, so the file needn't be picked again. Import facts stays on Profile whichever you choose. Until then the text read from the resume is kept in the workspace's `data/resume-offer.json`, which answering the offer deletes. The file is read on this computer and not kept, up to 5 MB. It reads the same way as the command below, and writes the same files as its `--save`, adding the contact line to the cover letter too, and your name where you pick the resume's. It's offered until Work history has an employer and Master resume and letter has something written in it.

From a terminal, `pyrite import-resume <file>` reads a `.docx`, a PDF or a `.txt` resume and prints it in this form, for you to correct. It reads the structure the way a parser would, with no AI: the name and contact line at the top, the section headings, each employer and its roles with their dates, and the bullets. Where a line could be read two ways, such as two names with no job-title word in either, it picks one and says which under "Check:", and a line it couldn't place is kept as it was, never dropped. Dates come out as `Jan 2020 – Present` whatever form they were in, and a role with no place of its own takes its employer's. A date such as 09/01/2012 is read with the month first, and "Check:" says so where nothing else in the resume shows the order. Under an employer named on a line of its own, what follows a title is its team, so "Staff Nurse, Med-Surg" and "Staff Nurse - Intensive Care" each stay one title. "Self-Employed", "Freelance" or "Independent" on a title, with no employer named, makes the job one of your own, under an employer of that name. A line over a job with no place of its own, such as "Field Placement", is a heading where the lines under it name another employer, and "Check:" says so. A section's word inside a job, such as "Key Achievements", stays in that job while another job comes after it. A job whose dates it can't read, such as "Summer 2012", is kept as written under the job above, and its first line is named under "Check:", so you can add it under Work history. A heading of another name that ends in "Experience" and has jobs with dates under it, such as "Clinical Experience", is read as Experience, and two of them become one section. A street address is left off the contact line and named: the town and state stay.

A PDF, or a `.docx` laid out in a table, with your contact details and skills in one column and your jobs in the other is read a column at a time, jobs first, and says so. Dates can be under or beside the title and employer they're for. Dates on a line over them are kept as written and named under "Check:", since they could be the job's above. Whatever is on a job's line is in the result or under "Check:", and a heading, such as "Contact", is never taken for your name.

```bash
.venv/Scripts/python.exe tools/pyrite.py import-resume "My Resume.docx"
```

Add `--save` to write it to `profile/resume.md` instead. The copy it replaces goes in the Profile tab's History, where **Put back** restores it. Where `facts.md` has no contact line or no employers yet, `--save` also fills its Contact line and Timeline from the resume, so they aren't typed twice: **Name and contact** and **Work history** on the Profile tab then open with them. Anything already there is left alone. A role with no dates, or an entry with no title under it, such as a career break, is left out of the Timeline alone, with a line naming it, and the others go in. A title with a comma in it, such as "Postdoctoral Researcher, Robot Perception Lab", goes in whole, as the resume heads the role with it. Where drafts' headings are checked against another file than `profile/resume.md` (`heading_source`), `facts.md` would read that comma as where the place starts, so that role alone is left out, and named, and the others go in. Then check the headings and bullets against the original, and put each claim in `facts.md`: the assay blocks a draft that says anything your sources don't. A PDF needs poppler's `pdftotext`, which Git for Windows includes. A PDF in two columns is read a column at a time: your name, then the details under a heading such as "Contact" as the contact line, then the column with your jobs, then the other. A column that goes on over the next page is read on, and a line that numbers a page is left out. Where Pyrite can't tell which lines belong together, as when the columns touch, there are three, or a later page is laid out another way, it says so and reads nothing: import the .docx it was made from instead. Bullets drawn as shapes have no mark in a PDF's text, so where every job's lines are set in alike, each is read as a bullet, and "Check:" says so. A sentence between two jobs stays under the first, named, and is never read as an employer. A scanned PDF has no text to read, and an old `.doc` needs saving as `.docx` first. From a `.docx` it reads text in tables, content controls, text boxes and the page header and footer too; lines from a text box go at the end, and any text it still couldn't reach is named under "Check:". A `.txt` saved by Notepad as Unicode (UTF-16) is read as such, and one that isn't UTF-8 is read as Windows-1252, which "Check:" says.

## A new application by hand

1. Add the posting with `pyrite add`, or the dashboard's **Add a posting**, then make its folder with `pyrite folder <id>`. That saves the posting and starts `resume.md` and `cover-letter.md` from your masters.
2. Tailor them to the posting using only facts from `profile/facts.md`. Add new confirmed facts there first.
3. Write `notes.md` with the posting link, fit and gaps.
4. `pyrite finish <id>` builds the documents and runs the assay, and marks the job ready only if it passes.

## A generic resume

Sometimes a recruiter asks for a resume with no opening behind it. **Profile › Generic resume** on the dashboard, or `pyrite generic`, has Claude write one from your facts and master resume, with no posting to tailor it to.

It can **lean towards** a strength your record already holds, so that strength leads the headline, the summary, the skills and the order of bullets while the rest of your record stays, shorter. The choices are each section of facts in `profile/facts.md` that holds a fact, such as Leadership, and each role type under **Emphasis by track** in `profile/run-notes.md`, which [My roles](profile.md#my-roles) edits. Contact, Timeline, Confirmed lines, Do not use and Unsupported are never offered, and there's no box to type a lean of your own, so a lean can't ask for something the record doesn't say. With no lean, the resume is balanced.

```bash
.venv/Scripts/python.exe tools/pyrite.py generic --list
.venv/Scripts/python.exe tools/pyrite.py generic --lean facts:leadership
```

`--list` names each lean by its key and lists the generic resumes made so far with the assay's verdict on each. Leave `--lean` out for a balanced one. While your [AI usage review](ai-usage.md) is sealed, `ai-usage:review` leans towards it. A lean towards AI, that one or one whose name asks for AI skills as a posting would, such as a section of facts called "AI-assisted development", gets the review's fact lines and has them count as facts; any other lean doesn't.

Each one gets a folder of its own under `applications/generic/`, named for the day and the lean, such as `2026-12-14-leadership`. Claude may change only that folder's `resume.md` and `notes.md`, and can read nothing else in your applications. The assay checks it as it checks any draft, with up to three tries, and only a draft that passes is built, as `Your_Name_Resume`: the file says nothing about which lean it took, since a recruiter may pass it on. The notes say what it leads with and the questions worth asking whoever wants it, since their answers are what a tailored version would need. A change under `profile/` while Claude writes stops the run and takes its draft back, as for the daily run, and Profile › Generic resume asks whether the change was yours. A run that stops before any draft is kept leaves no folder behind. Only one run that has Claude write goes at a time, so it won't start while the daily run or **Tailor these now** is going, and they won't start while it is. It isn't tied to any job, so it changes nothing on your pipeline, gaps or work search log. Pyrite doesn't send it anywhere: what you do with it is up to you.

The folder's `generic.json` keeps the lean and the assay's last verdict, which Pyrite writes, never Claude. A resume or built document changed after that verdict, or a change to your fact bank, your `[guard]` rules or the assay since, lists it as **Changed since it was checked**, and the dashboard stops linking its documents. One that passed has what's worth a look listed under it, as a job's draft does. After editing one by hand, `pyrite generic --finish applications/generic/<folder>` checks it again, builds it if it passes and records the new verdict. Documents built from an earlier draft move into its `superseded/` folder rather than being deleted.

A blocked one lists each line you could confirm as honest, with **This line is honest** under it and the same code and limits as in a job's draft ([The assay](assay.md)). Confirming one checks the resume again, and builds it if it passes. It clears that line in a generic resume only: the same line in a job's draft is asked about there.

To build a document without the assay, run the builder yourself, and confirm a resume is two pages:

```bash
.venv/Scripts/python.exe tools/build_resume.py path/to/resume.md --name Your_Name_Resume_Acme --author "Your Name"
```

Cover letters use the same script with `--letter`, and should fit on one page. To build a resume and its letter together, add `--letter-source path/to/cover-letter.md --letter-name Your_Name_Cover_Letter_Acme`: Word's first PDF export in a process takes most of a minute and every later one a moment, so the pair shares one session, which is what `pyrite finish` and the daily run do.

Each build makes three files: the `.docx`, the `.pdf` and a `.txt` for the paste boxes on application sites and LinkedIn. They're made in a folder of their own beside the draft, `pyrite-building-` and some letters, and moved into place together once every one is there. So a build that fails to make a PDF, or can't replace one you have open, says so and leaves the documents from before as they were. The documents are shaped for the parsers behind applicant tracking systems (one column, standard section names, real bullet characters, nothing in headers or footers), and after the PDF is made its text is read back the way a parser reads it. The build fails if the name, a contact detail, a heading or a date range didn't survive, or if the export produced ligatures that a keyword search can't match. That read-back needs poppler's `pdftotext`, which Git for Windows includes, `brew install poppler` adds on a Mac and `sudo apt install poppler-utils` on Debian or Ubuntu; without it the step is skipped. `docs/resume-playbook.md` has the evidence behind the format and the writing rules, and the table of what each application system does with an upload.

The builder and its writing rules together are the drafter, and they carry a version number (`DRAFTER_VERSION` in `tools/pyrite/checks.py`). Every file built is stamped with it, in the Word document's Version and Keywords properties and the PDF's Keywords, so you can tell which rules a document was written under. `pyrite check` reports the version behind each `.docx` in a folder and warns when it isn't the current one; the dashboard shows the same under the assay result. A folder with a `sent/` copy only says which drafter the sent documents came from, since what was sent is the record and rebuilding it would make the folder differ from what the company has. The playbook's "Drafter versions" table says what changed in each.
