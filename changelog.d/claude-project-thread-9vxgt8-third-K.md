### Changed

- An interview you log by hand under **Work search** for a day before you pressed **Interview** on a job no longer settles the notice that the job's interview has no day on record, since it may be an earlier one. One logged on the day of another job's round there settles nothing but that round. A job you logged one for may be listed again after this update: add the round on it, and an interview that day still counts once.

### Fixed

- Importing a resume says each time it guesses which of two names is the employer and which the title, in many more layouts. "Registered Dental Hygienist" and its dates over "Maple Ridge Family Dental, Sun Prairie, WI" went in the wrong way round with nothing said, and so did any other title Pyrite doesn't know. The guess now goes by an employer's words, a town after the name and how your other jobs are written, so far more of them are right.
- An employer's name that ends in "Inc." or "LLC" is read after "at", as in "Nurse at Contoso, Inc.". The job went under the employer above it.
- A line under volunteer work, education, certificates or the like that says something with its years, such as "12 credits in 2025–2026, including Laser Therapy", is kept as you wrote it. Its years were cut out and put at its end, on your resume too.
- A length of time in words, such as "ten years as a registered nurse", is held to the employer's dates where the role has none of its own. True ones were warned about.
- **Undo** after adding an interview round no longer puts back the day you applied, when you'd just corrected it. The message said the job had moved to Interviewing, which it hadn't.
- **Back a stage** puts a message under **Other mail** that the mistaken move had settled back on To do, as it does a possible reply.
- A job's **Documents** says so while nothing is written for it. It was empty.
