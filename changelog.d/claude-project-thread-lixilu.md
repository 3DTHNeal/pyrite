### Added

- **Off limits** lists the lines under Unsupported that no pattern blocks, most raised in your applications' notes first. Block each as worded, or stop asking about it, with a reason. Your reason goes into facts.md under the line, as a note the drafter reads and the fact check reads past, and unsent drafts written without it are flagged for rework. The section is done once each line has been looked at, until a new one comes.
- **Gaps to answer** has **Stop asking**, with a reason, for a gap or for the rest of the open questions at once. The reason goes into facts.md under Unsupported as a note for the drafter, unsent drafts that list the gap are flagged for rework, and those gaps are kept with how many applications raise them. Only a gap new to your notes is asked after that. `pyrite gaps answer <name> --dismiss` now takes `--reason`.

### Fixed

- **Off limits** and **Gaps to answer** no longer stay on the to-do list forever: every "no" on a gap used to add a line Off limits then asked you to write a pattern for.
- Postings a board check left out before Pyrite kept their titles are read again once by the next check, so filters widened since, such as a new role type, can let them in. Until now they stayed left out for good. Ones left out for their score stay as they are, since reading them again means fetching each whole posting.
