### Added

- Two flags for people who need a work visa: **No visa sponsorship** marks a posting that says it won't sponsor one, in the many ways employers word it, and **Says it sponsors** marks one that says it does. Both cost no points until you give them some, and either can be a dealbreaker. Pyrite only marks what a posting says: it never answers a work-authorization question for you. A workspace you already have can paste them in: Flags in the guide to finding and ranking postings has the lines.
- A flag's points can be below 0, which adds them to the Score, and a flag at 0 or below isn't coloured as a warning.
- Prospects shows each posting's flags under Signals.
- A flag quotes the sentence of the posting it's from: on its mark, under Posting and Why it ranks here in the job's panel, and in the Dealbreakers preview.

### Fixed

- Why it ranks here no longer marks a keyword your fact bank holds in the singular or the plural, such as "controls" where it says "motor control". One it still can't find now says "not found as written in your fact bank". The Score's points don't change.
- The Clearance or citizenship flag also catches "U.S. persons", green card holders, U.S. citizenship, ITAR and export-controlled work, and no longer marks a posting that says a clearance isn't required. Its pattern is now `@clearance`, a name for wordings Pyrite keeps. A workspace you already have keeps its own `search.toml`: `pyrite doctor` shows the line to paste.
