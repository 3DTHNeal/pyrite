### Added

- `pyrite add --description "…"` takes the posting's text itself, beside `--description-file`.
- `pyrite status` takes the dashboard's names too: `prospect`, `tailoring`, `waiting` and `replied`, and its help lists them.

- `pyrite init <folder> --use` points Pyrite at a folder that's already a workspace, as making one does.

### Changed

- **Why its priority is** says "Posted today" and "Posted yesterday" rather than "Posted 0 days ago" and "Posted 1 days ago".
- **Interview prep** on a job with no application folder is greyed, saying why, rather than refusing once pressed.
- Pipeline's six columns fit a laptop's window, from 1280 pixels wide, and wrap in a narrower one rather than run off the right edge.
- The Industries tab names each place as its own: "in Springfield, IL, in Illinois and in the United States".
- `pyrite job` on a terminal prints the posting as words, with its notes, next step and timeline. Through a pipe or with `--json` it's the fenced JSON as before.
- `pyrite status <id> applied` says whether it kept a copy of what was sent, and when to follow up.
- `pyrite queue` on a terminal no longer ends a line with "new", which read as the status.
- `pyrite help` explains `triage --fit` and `--reason`, `status`'s status and `--note`, and `demo --port`.
- A job's panel names its status and each timeline entry as the rail and the board do, such as Replied and Picked to tailor, rather than Pyrite's internal names.
- A possible reply's date shows in your own time, as every other date on the dashboard does.
- The drafter is named only when an older one built a document, so a current draft's panel no longer says "Documents built by drafter 3."
- The Offer page says "It took 22 days from applying. The offer came 5 days ago." in two sentences.
- A work search week past its rule says "5 activities (4 needed)" rather than "5 of 4 activities".
- Roles you want lists its role types apart with " · ", so a role type with commas in its name reads as one.

### Fixed

- A job marked applied without a folder says Pyrite has no copy of what was sent, rather than that its folder's files may not match.
- A `pyrite` option is no longer taken for a longer one it starts: `--description` was read as `--description-file`.
