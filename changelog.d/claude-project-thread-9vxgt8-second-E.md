### Added

- After an import, Profile and `pyrite import-resume` list each job and each degree as read, and beside them every line that has a date, a length of time, a school or a degree and is in none of them, one by one, so a job or a degree that was missed is there to see.
- The assay warns, and never blocks, on:
  - a letter's or an answer's sentence saying you did something no line of your sources is like;
  - work said as going on now, "I manage a team of 7", once every job on your record has ended, whether or not it names an employer;
  - a length of time in words, "over ten years in dental offices", that your record's dates don't come to, counting only the jobs that were that work where your master resume says which were.

### Changed

- A status your sources give, such as a citizenship or a clearance, backs a draft only for you, for the country it names, up to the level it names and while it hasn't lapsed.
- An answer that says yes without the word, such as "I have used it for years", is worth a look as a "Yes" is.
- An imported resume with no Experience heading takes one in words of your own, such as "Jobs held" or "Where I've worked", when whole jobs are right under it, and "School" the same way for degrees. Dates written "2020-02 to 2023-05" are read.

### Fixed

- Importing a resume keeps a line after a job's bullets, such as "Technologies: Python", in that job, instead of making it the next job's employer. Where two lines of a job name an employer, both are kept and named under **Check these lines**.
