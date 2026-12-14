### Added

- **Off limits** lists the lines under Unsupported that no pattern blocks, most raised in your applications' notes first. Block each as worded, or whitelist it with a reason. Whitelisted lines are kept, with their reasons, and the section is done once each has been looked at, until a new line comes.
- **Gaps to answer** whitelists a gap with a reason, or every open question at once with one reason. Whitelisted gaps are kept with how many applications raise them and why, and only a gap new to your notes is asked after that. `pyrite gaps answer <name> --dismiss` now takes `--reason`.

### Fixed

- **Off limits** and **Gaps to answer** no longer stay on the to-do list forever: every "no" on a gap used to add a line Off limits then asked you to write a pattern for.
- Postings a board check left out before Pyrite kept their titles are read again once by the next check, so filters widened since, such as a new role type, can let them in. Until now they stayed left out for good.
