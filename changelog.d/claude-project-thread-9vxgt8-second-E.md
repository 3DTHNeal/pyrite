### Added

- After an import, Profile and `pyrite import-resume` list each job and each degree as read, and beside them every line that has a date, a school or a degree and is in none of them, one by one, so a job or a degree that was missed is there to see.

### Changed

- An imported resume with no Experience heading takes one in words of your own, such as "Jobs held" or "Where I've worked", when whole jobs are right under it, and "School" the same way for degrees. Dates written "2020-02 to 2023-05" are read.

### Fixed

- Importing a resume keeps a line after a job's bullets, such as "Technologies: Python", in that job, instead of making it the next job's employer. Where two lines of a job name an employer, both are kept and named under **Check these lines**.
