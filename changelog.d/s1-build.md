### Fixed

- A job you picked, such as with **Tailor** in Prospects, whose documents couldn't be built is no longer handed back to Claude by each daily run until it stops retrying. It waits for you, as any other such draft does, until you fix the cause and **Check again**, or press **Tailor this one first** after the failure to have it rewritten anyway. When the PDF converter failed, **Being tailored** says so rather than sending you to edit `resume.md`.
- A long build error about a line of the draft, such as a role line with four parts, keeps the name of the file it's about, so the daily run still has Claude fix it rather than leaving it to you as a failure no rewrite can fix. A long message from the PDF converter keeps its first words and its last.
