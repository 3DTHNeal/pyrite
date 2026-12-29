### Added

- **Work history** lists a heading that has no job under it, such as a career break's, with **Take it off**. Before, only a text editor could remove one. One with a title and dates is named as a job that's not in your Timeline, for you to add.

### Fixed

- **Start with your resume** and `pyrite import-resume` read a PDF in two columns a column at a time, with the details under "Contact" on the contact line. Before, lines from both were mixed, and a phone number could become an employer. Where the columns can't be told apart, it says so, suggests the .docx and fills in nothing.
- A PDF whose section headings stand to the left of their text is read with its employers, titles and dates.
- A PDF whose columns go on over a second page is read, or refused where its pages can't be matched up. Before, a job on the second page could go under the wrong employer.
- A PDF's bullets that are drawn as shapes, with no mark in its text, are read as bullets where they're set in alike, and a sentence is never read as an employer.
- An employer or a title set in under a job's dates is read as one, not as a bullet, and so is an employer that ends in "Inc." with no town. Bullets with no mark and no full stop stay apart.
- A subheading under a title is no longer read as its employer where one with its own dates is above them both, and it's named, in case it is one. Lines between a title and its first bullet are kept. Before, some were left out without a word.
- A town given as an area, such as "Duluth, MN area", is read as the job's place.
- Under **Import facts**, the lines that were left out stay unfolded after you add one of them. On a busy computer they could fold shut.
