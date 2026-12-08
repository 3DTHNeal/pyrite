### Added

- **Take off** on an activity Pyrite counted for the Work search tab, such as an application marked sent by mistake, takes it off the record and leaves the job as it is, with **Undo** to put it back. The job's timeline says both. `pyrite worksearch` names each one with its job, as `[job 12, applied-12]`, and `pyrite worksearch remove applied-12` takes it off.

### Fixed

- Moving a job back to an earlier stage, such as from Interviewing to Waiting to hear after a wrong click, takes off the interview, offer or reply it undoes. Before, the work search record kept an interview that never happened, and the key numbers counted it. A closed job you reopen keeps what it reached before it closed.
- Days since you applied, and how long a job has been at its stage, are counted in calendar days where you are, as the dates beside them are. An application sent in the evening read a day short, as "Applied Nov 28 · 9 days" on Dec 8. The countdown to a gone posting counting as ghosted, and when it does, are counted the same way.
- The day a posting came down, in the note when it counts as ghosted, and the day you applied for the same title before are the days where you are, not in UTC.
