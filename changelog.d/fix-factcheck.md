### Changed

- Ready drafts show as changed until they're checked again, because the assay's rules version moved to 5.

### Fixed

- A letter's sentence such as "As Senior Firmware Engineer, 2017, I wrote motor-control firmware." is no longer blocked as a role line.

### Security

- A title your sources give someone else, such as "2 promoted to Staff Engineer" or "reported to VP of Engineering", no longer approves that title on your resume or letter. A title counts as yours where your sources claim it: opening a line, or after "as", "was", "became" or "promoted to".
- The numbers in a sentence the assay reads as a denial are still checked: each has to be in your fact bank, or in the line under "Unsupported" it denies, and once your facts have ids, a fact's number in a denial needs a citation. A misread denial such as "Never reproduced fewer than 400 field failures" no longer hides its number.
- Once your facts have ids, a number from 1900 to 2100 needs no citation only where it stands as a year, such as "in 2017" or "2017 – 2020". "Ran 2017 automated tests" needs one.
- The job's title from the board is set aside only on a resume's `=` headline, as the guide says, so its words in a bullet need a source like any others. A level after a title, such as the III of "Principal Firmware Engineer III", is checked as part of it.
- A role line is held to your record whatever order its parts come in and however they're set apart: employer first, "Title at Employer (dates)", dates written "Aug 2012 to Jun 2017", a slash, semicolon, colon, tab, other dashes or a full-width bar, or no dates at all. A title named beside an employer in a sentence has to be one you held there.
- `finish` blocks a built document left under an older name, after the company's name or yours changed, instead of sealing it into the pass unchecked.
