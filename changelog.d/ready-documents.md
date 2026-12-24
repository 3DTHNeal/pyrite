### Fixed

- With `facts.md` or another approved source saved in a way Pyrite can't read, such as not as UTF-8, a save on the Profile or Settings tab, confirming a line and approving a term are refused and name the file. Before, the unreadable file counted as an empty one, so a name under **Do not use** could go into another source without a code.
- A draft shortened after its PDF ran too long passes and is built. Before, the old PDF's length blocked it on the daily run, **Refresh resume**, **Refresh cover letter**, **Save and check** and **Check again**, until you deleted that PDF.
- When a pass to clear the assay's warnings fails, the draft that passed is ready again, with its own documents, and the daily run counts a draft as ready only when it is. Before, such a draft could end up blocked by the PDF of the version thrown away.
- A draft put back after a failed rewrite keeps its verdict when nothing it was checked against has changed, with nothing built again, so a PDF you have open no longer gets in the way. If a file can't be put back, or anything else goes wrong, the rewrite ends as failed and says why, instead of the panel going on saying the draft is being rewritten.
