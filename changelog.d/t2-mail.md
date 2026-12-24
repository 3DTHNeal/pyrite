### Fixed

- A Gmail check no longer passes as clean when Claude left a message out of its list or stopped before the end of the search. A message left out is recorded as Gmail gave it, with no label, and a search cut short fails the check, so the next one reads the same days again. The sender, subject, date and text shown are Gmail's own, whatever Claude copied.
- After a long pause, a Gmail check reads back to the last one, not only as many days as Settings says. When that's more than one check reads, later checks go on through it, and the Sources tab says so.
- When the last mail check failed, **Waiting to hear** says when mail was last read.
