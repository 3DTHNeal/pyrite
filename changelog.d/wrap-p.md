### Added

- **Work history** lists a heading that has no job under it, such as a career break's, with **Take it off**. Before, only a text editor could remove one.

### Fixed

- **Start with your resume** and `pyrite import-resume` read a PDF in two columns a column at a time, with the details under "Contact" on the contact line. Before, lines from both were mixed, and a phone number could become an employer. Where the columns can't be told apart, it says so, suggests the .docx and fills in nothing.
- A PDF whose section headings stand to the left of their text is read with its employers, titles and dates.
