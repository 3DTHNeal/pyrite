### Fixed

- A draft that names the job's own town or the United States is held to your facts again unless it only says you live near it, are moving or travelling there, or can be. "I ran a plant in Duluth" and "I am licensed in Minnesota" need a source; "I live an hour from Duluth" doesn't (#871, #872).
- A draft may name any place its job is listed in, so a job that moves to another of its listings doesn't cost an honest answer its pass (#749).
- **Worth a look** no longer warns about "Dear Hiring Manager", "your hiring team" or "trained new hires" when your facts list hiring as unsupported (#869), or about "I used Azure DevOps" beside a fact that says you used it (#870).
- "Won Best Paper; the hackathon came second" is no longer blocked as claiming both wins (#840).
- When you choose the draft over another copy in `sent/`, the copy kept no longer holds an answer an older version drafted to a legal question (#896).
- After an update to the fact check, `pyrite run` checks the blocked drafts again before it writes any, with no Claude call, so it works with the dashboard closed. The field report names any still waiting, and `pyrite queue` says which will be checked (#895).
