### Added

- **What leaves this computer** is a page of the guide, so the dashboard's Help shows it: what stays in your workspace, what each feature sends where, and, run by run, what every Claude button sends to Anthropic. Settings › Claude links to it. PRIVACY.md now points there.
- Every question that starts a Claude run says what the run sends to Anthropic before its cost estimate, and each button that starts one without asking, such as a web search or Draft facts from this, says it in the line beside it, with a link to the page. When your workspace is a git repository or holds a CLAUDE.md, the runs that start in it say that Claude Code sends those too.
- Making a workspace says that the dashboard asks GitHub once an hour for a newer Pyrite, what GitHub sees, and asks whether to keep it or turn it off. The answer is written into the workspace's settings, so it's asked once. `pyrite init` says whether the check is on and doesn't ask; `--no-update-check` turns it off from the start.
- **Settings › Daily run › Limits on Claude calls**: stop a run after a number of Claude calls, and skip runs once the last 7 days made a number of calls. Both are off unless you set them. They hold the daily run, Run Claude now, `pyrite run` (with `--anyway` too) and Tailor these now. A run stops between calls, never halfway through checking a draft, and its field report says it stopped and what waits. The question before a run says when a limit would cut it short, and the Judge item says when the week's limit is reached.

### Changed

- `pyrite doctor`'s Updates line says Pyrite asks GitHub once an hour (or the host the code was cloned from, when that isn't GitHub), what GitHub sees, and where to turn it off, or that it never asks when the check is off.

### Fixed

- The privacy page said judging a posting sends only the posting. It also sends your fact bank, your run notes, how your recent applications went, and Pyrite's notes on the posting, such as whether it's rare near you and whether that employer turned you down before.
