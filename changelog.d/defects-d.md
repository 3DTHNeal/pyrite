### Fixed

- A posting you add after your filters had left it out is linked to its board's listing at the next check, so Pyrite says when it comes down. It was never linked before if the board had been read first. It's told by its link or its place, or with no place given, by being the only listing with that company and title. Where there's more than one, the form says the place is needed for that, and adding it later under **Edit** will do. A rescore keeps it, whatever your filters think (#771).
- A job that comes back to Prospects, by **Undo pass**, **Undo**, adding it again or its posting going back up, is scored by your settings of today and not the ones from before it left. One you brought back stays. One its board brought back is left out if your filters no longer take it. A rescore now gives new scores to the ones it keeps because you acted on them, too (#809).
- A job isn't passed on for a deadline its board has since moved or taken off. A check reads today's posting first, the new date shows on the job, and its timeline says it moved. The same goes for a date in a draft's notes that has gone by while the posting gives a later one. If the posting can't be read, or comes with no text, the job waits for the next check. A closing date you set still wins (#764).
- Postings dropped as no opening, a scam or past their date before Pyrite's rules for those words were mended are read again once, up to 100 a day (#775).
- Towns around yours that a posting names with no state, left out before an update let them in, are read again at the next check.
- Ten rescores no longer push out the backups you made yourself: the copy each one makes counts as one of Pyrite's own (#911).
- A job on two boards comes down when one takes it down and the other hasn't been readable for `ghost_after_down_days`, so one you sent can count as ghosted. The days count from the first check that couldn't read it, so one failed read after weeks without a check changes nothing (#911).
- The previews in **Roles you want** and **Where you'll work** judge a job by the best of its listings, as a rescore does, and say it would be left out, not dropped (#911).
- After an update, a board check says how many scores changed, not how many prospects there are, and says nothing when none did (#911).
- A board check that couldn't copy the database before scoring your prospects again says so, and why, in its summary, and leaves every score as it was, with nothing left out (#906).
- A repost that couldn't be saved is no longer counted in a check's summary.
- A job stored as hybrid because its board says "Remote; not hybrid" is read as remote from the first board check after you update, and one left out for that comes back.
