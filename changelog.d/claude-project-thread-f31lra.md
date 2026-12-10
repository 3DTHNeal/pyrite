### Added

- `pyrite add --description "…"` takes the posting's text itself, beside `--description-file`.
- `pyrite status` takes the dashboard's names too: `prospect`, `tailoring`, `waiting` and `replied`, and its help lists them.

### Changed

- A job's panel names its status and each timeline entry as the rail and the board do, such as Replied and Picked to tailor, rather than Pyrite's internal names.
- A possible reply's date shows in your own time, as every other date on the dashboard does.
- The drafter is named only when an older one built a document, so a current draft's panel no longer says "Documents built by drafter 3."
- The Offer page says "It took 22 days from applying. The offer came 5 days ago." in two sentences.
- A work search week past its rule says "5 activities (4 needed)" rather than "5 of 4 activities".
- Roles you want lists its role types apart with " · ", so a role type with commas in its name reads as one.

### Fixed

- A `pyrite` option is no longer taken for a longer one it starts: `--description` was read as `--description-file`.
