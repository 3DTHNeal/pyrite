### Changed

- After an update to the fact check, each blocked draft that hasn't changed since is checked again once by itself, with no Claude call. One that passes is built and goes to Ready to send, and To do says how many came back. The daily run leaves those drafts until then, so it doesn't pay to rewrite one with nothing wrong.

### Fixed

- Approving a term from a draft no longer waits for every ready draft to be checked: the rest follow by themselves, as after a new fact. Lines you only added to `approved-terms.txt` elsewhere check your ready drafts by themselves too.
- A fact saved just after an update checks your ready drafts at once, rather than about a minute later.
