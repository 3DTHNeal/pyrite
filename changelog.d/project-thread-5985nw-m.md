### Fixed

- A role with no place no longer loses its dates. Work history writes its heading as `#### Role | | dates`, and one written `#### Role | dates` is read the same way, where the resume showed the employer's dates in place of the role's. Documents built that way before are blocked until **Check again** builds them anew.
- A workspace whose run notes name no model documents gives Claude your master resume and letter to start from. Before, it was told to start from documents it wasn't given.
- A line of your master resume that's set out as a role but heads none now says so when it blocks a draft: add it under Work history if it was a job, or write it as a sentence.
- An email whose reply-to address isn't the employer's is flagged when it lists several addresses too, however the list is written.
- **Draft again**, and the daily run on a blocked draft, still block a skill copied from the posting once the board has taken it out of the posting. The new draft was checked only against the new posting.
- A posting that's back to what it was when your draft was written no longer counts as changed, and one that a board shows in two versions by turns has a line on the timeline for each, not one at every check.
- A line you wrote in a job's `posting.md` stays there for **Draft again**. Where the board has edited the posting too, your copy is kept in the job's `set-aside` folder, and the timeline says so.
