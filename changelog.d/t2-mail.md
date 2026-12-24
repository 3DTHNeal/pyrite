### Fixed

- A Gmail check no longer passes as clean when Claude left a message out of its list or stopped before the end of the search. A message left out is recorded as Gmail gave it, with no label, and a search cut short fails the check, so the next one reads the same days again. The sender, subject, date and text shown are Gmail's own, whatever Claude copied.
- After a long pause, a Gmail check reads back to the last one, not only as many days as Settings says. When that's more than one check reads, later checks go on through it, and the Sources tab says so.
- Mail headed "Thank you for applying" is shown as a **Possible reply** when its text says anything a receipt wouldn't, such as "could you call me tomorrow?". It used to be left out for two days after you applied, and again after each new application to the same employer.
- With two applications at one employer, mail whose text names one of them goes on that one alone.
- The work search record counts interviews on applications you added after they had ended, on ghosted ones, and on rounds you add after a rejection. It used to leave them out in silence. A round booked for a day after you were rejected or withdrew is still left out, and the tab now names it. Where only the day you applied is known, **Closed** and the spreadsheet no longer show it as the day the job closed.
- An application with an interview held counts as one everywhere, whether or not you pressed **Interviewing** before the rejection came. Ranking and Claude used to be told the resume was turned down, and the spreadsheet said "Turned down before an interview" beside the interview's day.
- When the last mail check failed, **Waiting to hear** says when mail was last read.
