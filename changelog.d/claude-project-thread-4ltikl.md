### Fixed

- A Profile section's **Save and continue** keeps the edit typed just before it. It used to save what the preview last showed, so a fact typed and saved at once was dropped without a word. If that last preview fails, the section stays open and says why, rather than moving on. Leaving a section right after typing asks first, Discard stays discarded, and **Save changes** takes a press before the preview is back.
- When no board could be read, To do says so and offers **Open Sources**, rather than blaming your filters and sending you to Roles you want.
- **Run Claude now** pressed from To do or Profile, when the run can't start, opens the status line's details to say why.
- `pyrite check` on a folder of the fictional example's, as the README's worked example runs it, checks it against the example's fact bank even once you have a workspace of your own, and says so.
- Wording in a new workspace: "Your run notes are still empty", To do no longer says a posting you added by hand came "from the board checks", and every hint to run `pyrite init` says to put your own name in the quotes, and the status line says "1 source", not "1 sources".

### Changed

- A board that can't be reached says what to check, beside urllib's own words, on the Sources tab and from **Test** under Companies to watch.
