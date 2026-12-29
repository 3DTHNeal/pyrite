### Added

- The fact check warns of a share or a multiple said roughly that none of your sources give: "by more than half", "by nearly half", "by about a third", "to a third", "three times faster". Before, these passed without a word, though "by half" blocks.
- The fact check warns of a line that says you still work somewhere your record has you leaving, as "I currently lead firmware at ..." or "I have worked there since 2012".
- The fact check warns of a line under Education whose degree, field, school, year or honors isn't your master resume's, and of a master's degree, a doctorate, honors or a security clearance that none of your sources names. Ready drafts are checked again after the update, so some may gain one of these warnings. None of them blocks.

### Fixed

- A line that names an employer without its Inc. or Ltd and goes on in a capital, such as "at Oak Logistics, where I built", "in C++" or "in Madison", is no longer blocked as an employer you never had. A longer name, such as "Oak Logistics Europe" or "Oak Logistics & Freight", still is.
- A sentence that gives a role at an employer its own dates, such as "In my role at Oak Logistics from 2020 to 2023", passes when your record has one role there with those dates.
- An answer you wrote or changed in `answers.md` stays there, word for word, when you add a question or draft the rest. Where Pyrite can't tell which question it answers, the file is kept as `answers.previous.md` and the result says so.
- A blocked line that only shares a word with one under Unsupported, such as "Managed schedules with 9 teams" beside "People management", keeps **Add it to your fact bank**. The panel names what your facts rule out, so you can say whether it's about something else.
- An imported resume keeps the whole of a title such as "Staff Nurse - Intensive Care" or "Warehouse Lead – Night Shift" under its employer's dates, and a letter that gives that title word for word, at that employer, passes the fact check. Whatever else is on a job's line and isn't in the result is named under "Check these lines".
- An imported job line such as "Charge Nurse, Telemetry at Maumee Valley Medical Center" gives that employer, with Telemetry in the title.
- An imported contact line loses its labels, such as "Phone:", "Email:" and "Tel."
- A `.docx` resume laid out in two columns is read as its PDF is: your name, then your jobs, then the other column. A heading such as "Contact" is never taken for your name.
- **Work history** puts an employer you add in by its dates, and puts its headings in the master resume over the bullets they're for, not under them.
- An imported resume with dates over a job's title says under "Check these lines" which job it gave those dates to, since they may be the next one's.
- A line your facts have word for word, such as "Lifted up to 50 lbs. for 10-hour shifts", no longer gets a warning that they give its amount only for something else.
- **Draft again** also keeps the notes from before, as `notes.previous.md`, and its question says so.
- A thank-you note for an interview recorded as with "Zoom", "Phone", "Onsite", "TBD", "Unknown" or "Human Resources" no longer greets that as a person. It opens "Hello," or greets the one person recorded in that role.
