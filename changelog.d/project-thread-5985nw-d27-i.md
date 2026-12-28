### Changed

- More ways of writing a closing date are read and shown, such as "Applications due January 8, 2027", "Applications are accepted through January 8, 2027", "Open until January 8, 2027" and "Closing date: 1/8/27". None of them leaves out a job or passes on it, since such words can be about something else: once the day has gone by, the job says **May close any day** and isn't moved up for it.
- A remote job shows the country its Lever, Workday, Recruitee or Oracle board files it under, as "Remote (India)", where that isn't the US. It's never left out for that, since boards file jobs open to anyone that way too. Where you can't work in that country, it no longer gets the points of a remote job open to you, unless its text speaks of the US or of working from anywhere.

### Fixed

- A posting that says its deadline was extended counts by the new date, given in the same sentence as the old one or the next. It was left out, or passed on, for the old one.
- A posting that gives a later closing date beside one that has gone by, as "December 20, 2026 for internal candidates and January 31, 2027 for all others", is kept while the later one is still to come, where the two are said together.
- "Closes December 20, 2026 at the earliest", "no earlier than" and "on or after" are read as the first day a posting may close, and never pass on the job.
- "Candidates must submit references by January 15, 2027" isn't read as the closing date.
- "This posting expires 30 days after December 20, 2026" and "Closing date: ongoing (updated 12/01/2026)" are no longer read as closing on the date they name.
- The day after "Applications close Dec 31.", with no year, the job says its deadline has passed. It said the job was still open, and put it first to send.
- Pay with its currency or its period after each figure is read, as in "186,400 USD - 291,300 USD" and "$45 per hour - $60 per hour". Such a posting showed no pay. A stipend or an allowance written so isn't taken for the pay.
- Pay and skills in a posting's table or list are read where they ran into the word before. "Pay range$120,000 - $150,000" and "LanguagesPython" lost the pay and the skill.
- A SmartRecruiters job that's still up is no longer closed when its board's list moves up while it's being read.
- An Ashby job whose pay summary says only "Offers Equity" shows the salary its text gives.
- **Add a posting** no longer mixes two postings when you replace its link. What the first link filled in goes, and what you typed stays.
- **Add a posting** and `pyrite add --url` no longer save another job's text where a page describes several jobs, or where a closed posting's link leads to the company's list of jobs. The page's own job is read, and with none, Pyrite says so. A Greenhouse link that leads on to the company's own page is read from the board.
- A job near you that lists many places shows your own place first. Prospects showed the first three, all of them far away.
