### Fixed

- A posting that says "Open until filled" before its date, or gives the date for the best consideration, is no longer taken for closed once that day goes by. A job already passed on for such a date stays under Closed until you undo it: look for "Passed automatically".
- A closing date a posting gives only to internal applicants, current employees, an internship it isn't, or a referral bonus no longer closes the job, and nor does the same date in a draft's notes.
- A posting your filters left out is judged again once the employer changes its title, place or workplace. The first check after the update may bring in more prospects than usual for it.
- A job on an Ashby board that's open in an office abroad and in your town is no longer left out as abroad.
- A posting in several towns is kept when one of them is yours, also when a comma, a slash or "and" is between them. So is one in "US/Canada", "North America" or "US - Home Office".
- Adding a posting at a link you already have, with another company or title, asks whether it's the same job. It was taken for the first one, so an application to one employer could be recorded on another's job, and a careers page with every opening on it could only be added once. **Add it anyway**, or `pyrite add --anyway`, adds it.
- A job on two sites of one Workday company that moves its posted date once is counted as re-dated once, not marked as a possible ghost.
- An employer's notice about recruitment fraud, such as "If anyone claiming to be from Contoso asks you to pay a processing fee, please report it", no longer leaves the postings of a board you watch out as a scam. Ones left out for it come back at the next board check. A posting whose text you paste in with such a notice is still marked **Possible scam**, also once it's matched to a board's listing that says anything else, since a scam can copy one.
- A role type's plain job title takes its plural, and the other way round: `registered nurse` takes "Registered Nurses - ICU". Titles you never want are still matched as written.
- Where a posting gives a pay range for each place, the one for its own place is read, or else the lowest to the highest. The first was, so **Pay at least** could hide a job that pays enough where you are.
- One posting a board sends with an empty or broken field no longer stops the rest of that board from being read. **Sources** counts and names it as not read.
