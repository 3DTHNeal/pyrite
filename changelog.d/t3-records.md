### Changed

- **Being tailored** quotes each blocked line once, with every reason after it, as the job's panel does, and says each job's buttons and tries once.

### Fixed

- **Being tailored** offers **Refresh cover letter** on a draft blocked only for its letter, as the job's panel does. It offered **Refresh resume**, which couldn't clear it.

- **I applied** keeps exactly the draft you saw pass as what you sent. While Claude is rewriting the draft, a run is writing it or a check is building it, it says so and records nothing. Before, `sent/` could end up with a line nothing had checked, or a new resume beside the old documents.
- **I applied** also stops when the draft changed after the page showed it to you, and names the file. `pyrite status <id> applied` says when the last pass doesn't cover what it kept.
- A job you've recorded as sent never goes back to **Blocked** or **Ready** when a check that was still going ends.
- If Pyrite stops half way through keeping a sent copy, the next **I applied** keeps the draft as it is then, rather than the copy from before. A document that can't be copied, such as one open in Word, is named.
- **Put back** and `pyrite restore` wait while a draft is being rewritten or checked, and say which. Before, a run could take the same draft and the rewrite was thrown away.
- A master resume that's still the fictional example's is said as that before a run, not as blank.
- **Refresh resume** and `pyrite refresh` on a job with no draft yet, or one you closed, say what to press, not that it was sent.
- A generic resume run that kept no draft says so, rather than naming a folder it deleted.
- A pass that only clears warnings keeps its em dash fix in a sentence that names a title to check. It was thrown away each time, as if it had added the title. If such a pass ends a title warning, the timeline names the title.
- **Refresh resume** says on the timeline what its pass to clear warnings did, as the daily run does.
- **Edit** marks only the line that claims a title, not every line that names it.
- On a blocked draft, each document's count of more blocked lines comes right after its own lines.
