### Changed

- **This line is honest** now checks the draft again by itself once the line is in `facts.md`, with the full assay: the blocked verdict goes away only if the draft passes, and otherwise it's blocked for what's left, with one **Check again** button rather than two. Your other ready drafts are checked again with the line too, so they stay under **Send** instead of all moving to **Check again**, and the panel says how many were checked.
- A save on the dashboard that only adds lines to `facts.md`, such as a new fact, checks each ready draft again the same way, quietly: one stays ready only by passing against the fact bank as it is now, and one that no longer passes goes back to blocked. An edit or a removal in `facts.md`, a change made outside the dashboard, and a change to any other source or `[guard]` rule still mark ready drafts **Changed since checked**, as before.
- **ready to send** at the top of To do counts what To do lists under **Send**, so a draft to check again is no longer counted as ready, and **Send** lists every ready draft rather than the first five, folded when there are many.

### Fixed

- A draft that passed the assay now says so on its panel, under Documents, where a blocked one shows what blocked it: **The assay passed this draft**, with when it was checked, while its files and sources are as they were then.
