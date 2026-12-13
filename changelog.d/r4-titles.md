### Changed

- Ready drafts show as changed until they're checked again, because the assay's rules version moved to 8.

### Security

- A fact-bank or master-resume line no longer approves a title it gives to someone else or names as a goal: "Dana Lee (VP of Engineering)", "Dana Lee - VP of Engineering", "Hired Lin (Staff Engineer)", "VP of Engineering Dana Lee", "Made Dana VP of Engineering", "Appointed Dana Lee Acting Firmware Director", "Acting Firmware Director (Dana Lee, 9 months)", "Objective: VP of Engineering", "Next role: Director of Firmware" and "Director of Firmware (target)" approve nothing, and neither does anything under a heading such as `## References` or `## Career goals`. A term alone on its line, as in `approved-terms.txt`, approves the word but not a title you held, so approving "VP" no longer lets "Served as VP" through.

- Leaving words out of a title you held no longer drops a word that lowers its rank, or its head noun: with "Deputy VP of Engineering" on record, "VP of Engineering" is blocked, and so are "Director of Firmware" for "Assistant Director of Firmware" or "Associate Director of Firmware", "President of Engineering" for "Vice President of Engineering", "Founder" for "Co-Founder", "Firmware Director" for "Acting Firmware Director" and "Firmware Engineering Manager" for "Firmware Engineering Manager Intern". "Acting" and "Interim" are kept too, since the title held for a while isn't the title.

- More titles are checked: "Engineering Leader", "team leader", "Partner at …", "Chairman of …", "chair of …", "Dean of …", "Board Member", "Product Owner", "Senior SWE", and short forms such as "V.P.", "V-P", "S.V.P.", "Dir." and "Asst.", all have to be titles you held.

### Fixed

- Honest lines about other people's titles pass the title check again: "worked alongside product managers", "worked with the billing operations manager", "My manager, the VP of Engineering, asked me to …", "Dana Lee, then VP of Engineering, approved …", "rebuilt the operations manager's report" and "my previous manager, the director of firmware, can speak to my work". So does a plain denial of a title: "not a people manager", "I was never Director of Firmware", "as software lead rather than their manager". A line that says you held the title after all, at another time or in other words, is still read as a claim: "not a manager until 2020", "not just a manager but …", "not the first VP of Engineering" and "not your typical VP of Engineering".
- A word that praises no longer makes a title of its own, so "I am a strong engineer" passes when your record holds an engineer's title, and "a natural leader", "a partner to your product team" and "the industry leader in warehouse robots" name no title.
- A title message quotes the title as you wrote it, "V.P. of Engineering" and "Dir. of Engineering" included and without a possessive's "'s", and gives a fix that applies: a line that reads as a denial is told how to deny the title plainly, never to add it to your fact bank, and a title missing a word your record's title keeps, such as "Deputy", is told the title as your record has it.
- "I was your VP of Engineering", "I am not your typical people manager" and "I was not a bad people manager" are read as claims, not as the reader's title or a denial.
- A line that puts you among the people a title names, as "worked with the other VPs" or "my peer directors", what a denial says you were instead, as "never a people manager, but a director", and taking over a role written in lowercase, as "took over the director's duties" or "filled the director's shoes", are read as claims, while "worked with other teams' directors" names theirs.
- A very long line in a cover letter or an answer is checked in a few seconds, where one of 285,000 characters took over a minute. A title more than 1,000 characters into a clause or sentence is no longer read as the role you're applying for, since a sentence that long can't be read with confidence.
