### Added

- `pyrite add --description "…"` takes the posting's text itself, beside `--description-file`.
- `pyrite status` takes the dashboard's names too: `prospect`, `tailoring`, `waiting` and `replied`, and its help lists them.

- `pyrite init <folder> --use` points Pyrite at a folder that's already a workspace, as making one does.

- An address people would guess goes where they mean: `#prospects`, `#closed`, `#work-search`, `#settings/daily` and `#profile/name`. One naming nothing on the page says so, rather than showing something else without a word.
- A failing board on Sources links to Profile › Companies to watch, where it's mended.

### Changed

- A board's failure says what it means in plain words, such as "The board's address wasn't found", rather than "HTTPError: HTTP Error 404: Not Found", in the status line, on Sources and in `pyrite sources`. The same for 403, 429, a timeout and the board's own site failing, and only a failure you can mend there links to Companies to watch.
- Work history takes dates as `import-resume` does, such as 3/2020 and March 2020.
- `pyrite init` ends by saying `pyrite open` walks through the same setup on the Profile tab, `pyrite seed` with no `seed.toml` says what goes in one and where the example is, and `doctor` says where Claude Code comes from and how to sign in.
- **Why its priority is** says "Posted today" and "Posted yesterday" rather than "Posted 0 days ago" and "Posted 1 days ago".
- **Interview prep** on a job with no application folder is greyed, saying why, rather than refusing once pressed.
- Pipeline's six columns fit a laptop's window, from 1280 pixels wide, and wrap in a narrower one rather than run off the right edge.
- The Industries tab names each place as its own: "in Springfield, IL, in Illinois and in the United States".
- `pyrite job` on a terminal prints the posting as words, with your notes, its next step and its timeline. Through a pipe or with `--json` it's the fenced JSON as before.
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

- "Saved." after **Save and continue** no longer sits over setup's **Continue** in a window 1024 pixels wide.
- The status line says "read across 1 source", not "1 sources".
- **Workspace and backup** no longer says "PYRITE_HOME names it" right after the dashboard made a workspace: the dashboard set that only for its own restart, and `.pyrite-home` is what names it.
- `pyrite doctor` with one blank profile file speaks of it as one.
- A job marked applied without a folder says Pyrite has no copy of what was sent, rather than that its folder's files may not match.
- A `pyrite` option is no longer taken for a longer one it starts: `--description` was read as `--description-file`. A file named after `--description` is now taken as the posting's text, so name it with `--description-file`.
