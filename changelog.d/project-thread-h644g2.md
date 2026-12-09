### Changed

- **The assay checks job titles.** A title in a resume or letter has to be one you held, or one with words left out, so "Senior Principal Firmware Engineer" is blocked even when each word is in your sources. To head your resume with a title you didn't hold, list it under `headline_titles` in `[guard]`.
- **The company you're applying to no longer approves its own name.** A resume names it only where your sources do. A letter names it in its greeting, opening and closing, and is warned for naming it elsewhere.
- **A pass records which assay gave it.** After this update, every ready draft shows **Changed since checked** once, since an older assay passed it. **Check again** clears it.

### Added

- The assay's probe reports a false-alarm rate beside its catch rate: honest restatements and the example's passing drafts, blocked or not.
