### Fixed

- A role with no place no longer loses its dates. Work history writes its heading as `#### Role | | dates`, and one written `#### Role | dates` is read the same way, where the resume showed the employer's dates in place of the role's. Drafts with that mistake are blocked until **Check again** builds their documents anew.
- In a workspace whose run notes name no documents to start from, Claude starts from your master resume and letter. It was told to start from documents it wasn't given.
- When a line of your master resume looks like a role but has no job under it, the block says so and what to do: add it under Work history if it was a job, or write it as a sentence.
- An email whose reply-to address isn't the employer's is flagged when it lists several addresses too, however the list is written.
