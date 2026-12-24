# How it works

[All of the guide](README.md)

The rest of the guide says how to use Pyrite. These pages say how it works inside: what happens to a posting or a draft at each step, where things are stored, and why each part was built the way it is. Read them when you want to trust a verdict rather than take it on faith, when something surprised you, or when you want to change the code.

One idea runs through all of them. Pyrite watches and advises, and you act. It reads boards, ranks what it finds, drafts and checks documents, and notices replies, but it never applies, sends or contacts anyone, and nothing it reads from outside can change a job's status by itself. Each page shows where the code holds that line.

| Page | What's in it |
|---|---|
| [How Pyrite fits together](inside-architecture.md) | The code folder and your workspace, the database and why job numbers are never reused, the layers and the one door to the web, which steps are plain code and which are left to Claude, what comes from Drillcore, and one posting's life from board to sent |
| [How postings are found](inside-discovery.md) | The morning board check's order, how each kind of job board is read, what every fetch is limited to, stripping text a posting hides, telling one job from its reposts, when a posting counts as closed, and how places and dates are read |
| [How postings are ranked](inside-ranking.md) | The filter score and the priority and why they're separate, what drops a posting and what only moves it, ghost jobs, reading and comparing pay, skill age, what Claude's triage adds, and when scores are worked out again |
| [How the fact check works](inside-fact-check.md) | The life of one check, how the text is read past disguises, how the fact bank is parsed, each family of checks and why it's shaped that way, why the rules stay strict and you can confirm a flagged line instead, the seal, and how the catch rate is measured |
| [How the AI usage review is checked](inside-ai-usage.md) | How the evidence is counted with no model, how each line of Claude's review is held to it, the seal and why a line can be hidden but not edited, and how its fact lines become a source only where a job asks for AI skills |
| [How Claude runs work](inside-claude-runs.md) | Every kind of Claude run and what it may touch, the daily run step by step, how a posting is fenced off, retries against the assay, locking, pausing, time limits and what each run costs |
| [How applications are tracked](inside-tracking.md) | Stages and who can move a job, what **I applied** freezes, the rule for applying to the same job twice, postings that come down, deadlines, interviews, offers, the numbers, the work search log, and autofill that never submits |
| [How reply detection works](inside-mail.md) | IMAP and the Gmail connector, what is read and what is kept, how Claude's list is checked, how a message is matched to a job, why a match changes nothing, and the scam rules |
| [How the dashboard is built and guarded](inside-dashboard.md) | The server and the page, the threat model and each guard against it, the key, the to-do list, how settings are saved without losing your comments, confirmation codes, Help and updates |

Two older pages go deeper on one part each. [Keeping an agent honest on hard data](technique.md) sets out the technique behind the assay and how its catch rate is measured, and [the assay](assay.md) lists every rule the fact check applies.

Each page names the module and function behind each mechanism, so you can read the code beside it. Where a page and the code disagree, the code is right, and the page is a bug worth reporting.
