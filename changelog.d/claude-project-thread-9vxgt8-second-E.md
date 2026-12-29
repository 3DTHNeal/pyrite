### Added

- After an import, Profile and `pyrite import-resume` list each job, its title and its employer named as such, and each degree as read, and beside them every line that has a date, a length of time, a school or a degree and is in none of them, one by one, so a job or a degree that was missed is there to see. What's in sections of volunteer work, licences, certificates, awards and projects is listed apart, not as a missed job.
- The assay warns, and never blocks, on:
  - a letter's or an answer's sentence saying you did work with a paper, an award, an app, a client or the like that Pyrite can't find on your record, which it names;
  - work said as going on now, "I manage a team of 7", once every job on your record has ended, whether or not it names an employer, where it's leading people at work or the kind of work on your record;
  - a length of time in words, "over ten years in dental offices", that your record's dates don't come to, counting only the jobs that were that work where your master resume says which were.

### Changed

- A status your sources give, such as a citizenship or a clearance, backs a draft only for you, for the country it names, up to the level it names and while it hasn't lapsed.
- An answer that says yes without the word, such as "I have used it for years", is worth a look as a "Yes" is, where the question is one yes can answer.
- An imported resume with no Experience heading takes one in words of your own, such as "Jobs held" or "Where I've worked", when whole jobs are right under it, and "School" the same way for degrees. Dates written "2020-02 to 2023-05" are read, and so are a form's "From: June 2022 To: Present".

### Fixed

- Importing a resume keeps a line after a job's bullets, such as "Technologies: Python" or "Supervisor: Dana Lee", in that job, instead of making it the next job's employer. Where two lines of a job name an employer, both are kept and named under **Check these lines**.
