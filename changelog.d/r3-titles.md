### Changed

- Ready drafts show as changed until they're checked again, because the assay's rules version moved to 7.

### Security

- A title is checked wherever it stands, in lowercase as in capitals: "director of firmware", "head of firmware", "vp of engineering", "a firmware director", "former engineering director", "ex-CTO" and "Director at Northbridge Robotics" all have to be titles you held. In a draft a title is read as yours unless the line plainly gives it to someone else, so "succeeded", "replaced", "took over from" or "stepped in for the VP of Engineering" claims it, and the message says how to write a title either way.
- A fact-bank line that denies or hedges a title, or goes on to give it to someone else, no longer approves it: "Never VP of Engineering", "Aspiring VP of Engineering", "Staff Engineer on my team built the simulator", "VP of Engineering in 2021 approved the bench budget", "I was Staff Engineer Lin's mentor" and "Was interviewed as Staff Engineer at Globex".
- A promotion that names no one else is read as yours again, so "In 2020 promoted to Staff Engineer", "Within 2 years promoted to Staff Engineer" and "Moved through 3 levels to Staff Engineer" are blocked when your record doesn't hold the title. "Two engineers I hired were promoted to Staff Engineer" still passes.

### Fixed

- More honest fact-bank lines approve your title: "Held the Acting Firmware Director role for 9 months", "For 9 months I was Acting Firmware Director", "During the reorganization I was …", "At Northbridge Robotics I became …", "Acting Firmware Director (interim, 9 months)" and "Acting Firmware Director, a role I held for 9 months".
- Someone else's title followed by what they did passes again, as in "Later, the VP of Engineering asked me to lead 3 robot launches".
- A very long line no longer slows the title check to a crawl or runs it out of memory.
