### Changed

- After an update to the fact check, each blocked draft that hasn't changed since is checked again once by itself, with no Claude call. One that passes is built and goes to Ready to send, and To do says how many came back. The daily run leaves those drafts until then, so it doesn't pay to rewrite one with nothing wrong.
- More of a form's questions are left for you to answer, never drafted: consent to a background check or drug test, that your answers are true, how a job ended, relatives who work there, conflicts of interest, debarment and bankruptcy, however they're worded. A question about a system you built that checks work eligibility is drafted again.

### Fixed

- The copy kept when you press **I applied**, or run `pyrite status <job> applied`, no longer holds an answer an older version drafted to a legal question. It says the question was left to you, as the panel did.
- Approving a term from a draft no longer waits for every ready draft to be checked: the rest follow by themselves, as after a new fact. Lines you only added to `approved-terms.txt` elsewhere check your ready drafts by themselves too.
- A fact saved just after an update checks your ready drafts at once, rather than about a minute later.
