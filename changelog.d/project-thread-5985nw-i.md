### Fixed

- A posting that says its deadline was extended, in the same sentence as the old date or the one after it, is no longer left out, or passed on, for the old date. The new one counts.
- A posting that gives a later closing date beside one that has gone by, as "December 20, 2026 for internal candidates and January 31, 2027 for all others" or "Round 2 closes on January 31, 2027", is kept while that one is still to come.
- "Closes December 20, 2026 at the earliest", "no earlier than" and "on or after" are read as the first day a posting may close, and never pass on the job.
- "Candidates must submit references by January 15, 2027" isn't read as the closing date.
- "Expires 30 days after December 20, 2026", "Our offices will close on December 24, 2026" and "Closing date: ongoing (updated 12/01/2026)" are no longer read as the posting's closing date.
- The day after "Applications close Dec 31.", with no year, the job says its deadline has passed. It said the job was still open, and put it first to send.
- Pay with its currency or its period after each figure is read, as in "186,400 USD - 291,300 USD" and "$45 per hour - $60 per hour". Such a posting showed no pay. A stipend or an allowance written so isn't taken for the pay.
- Words in a posting's table or list of terms are kept apart. "Pay range$120,000 - $150,000" and "LanguagesPython" lost the pay and the skill.
- A remote job that its Lever, Workday, Recruitee or Oracle board files under one country abroad says so, as "Remote (India)", and your places are judged by that. It counted as open to you. It's left as it was where anything in its text speaks of the US, such as a state, a US time zone or pay in USD, or of working from anywhere.
- A SmartRecruiters job that's still up is no longer closed when its board's list moves up while it's being read.
- An Ashby job whose pay summary says only "Offers Equity" shows the salary its text gives.
- **Add a posting** no longer mixes two postings when you replace its link. What the first link filled in goes, and what you typed stays.
- **Add a posting** and `pyrite add --url` no longer save another job's text where a page describes several jobs, or where a closed posting's link leads to the company's list of jobs. The page's own job is read, and with none, Pyrite says so. A Greenhouse link that leads on to the company's own page is read from the board.
- A job near you that lists many places shows your own place first. Prospects showed the first three, all of them far away.

### Changed

- More ways of writing a closing date are read: "Applications due January 8, 2027", "Applications are accepted through January 8, 2027" and "Closing date: 1/8/27". The first two pass on a job only where they're plainly about it, so "Grant applications are accepted through…" doesn't. "Open until January 8, 2027" by itself is shown, and never passes on a job.
