### 2026-12-24 a short draft blocked by the long one's PDF

- **Symptom:** a systems review found that once a draft's PDF ran over the page limit, every shorter draft after it was blocked for the old PDF's length, on the daily run, both refreshes, **Save and check** and **Check again** (#748).
- **Cause:** the check before a build counted the pages of the PDFs already there. `generic.py` had met this and moved its old documents aside first, with a comment saying why, and no other path was looked at.
- **Rule:** proposed, "Fix the check, not the caller": when one caller works around a shared function, the fault is in the function, so fix it there and look at every other caller.

### 2026-12-24 a converter's exit code taken as proof of a PDF

- **Symptom:** a systems review found a draft could be ready on the PDF of an earlier version: LibreOffice exits 0 when it makes none, and when it can't write over one that's open (#745).
- **Cause:** the build trusted the exit code and never looked for the file it was run to make.
- **Rule:** proposed, "Look for the result, not the exit code": after running another program, check that what it was run to make is there and new.

### 2026-12-24 a document of yours deleted with a rewrite's

- **Symptom:** a review found that a pass to clear warnings, once it failed, took away a `portfolio.pdf` put in the job's folder while it ran (#748).
- **Cause:** what a run had built was told by a file's ending, so anything new that ended in `.pdf` or `.docx` was taken for the run's.
- **Rule:** proposed, "Delete by name": code that removes files removes only those whose exact names it gave.

### 2026-12-24 a marker read in one spelling, and a list read only up to the name

- **Symptom:** a review found "Leave to the candidate" offered as an answer to paste, "First, I managed a team" blocked for First Solar, and "the role at Contoso I held" passing (#744).
- **Cause:** each was tried with the words it was written for: the marker in its own capitals, a name with no ordinary word in it, and a wording with nothing after the name.
- **Rule:** Phrase family, not phrase. Its look-alikes should name two more: another spelling of a marker of our own, and what stands on either side of an allowed wording.
