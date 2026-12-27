### Fixed

- A role with no place no longer loses its dates. Work history writes its heading as `#### Role | | dates`, and one written `#### Role | dates` is read the same way, where the resume showed the employer's dates in place of the role's. Documents built that way before are blocked until **Check again** builds them anew.
- A workspace whose run notes name no model documents gives Claude your master resume and letter to start from. Before, it was told to start from documents it wasn't given.
- A line of your master resume that's set out as a role but heads none now says so when it blocks a draft: add it under Work history if it was a job, or write it as a sentence.
- An email whose reply-to address isn't the employer's is flagged when it lists several addresses too, however the list is written.
