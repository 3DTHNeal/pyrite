### 2026-12-24 a short draft blocked by the long one's PDF

- **Symptom:** a systems review found that once a draft's PDF ran over the page limit, every shorter draft after it was blocked for the old PDF's length, on the daily run, both refreshes, **Save and check** and **Check again** (#748).
- **Cause:** the check before a build counted the pages of the PDFs already there. `generic.py` had met this and moved its old documents aside first, with a comment saying why, and no other path was looked at.
- **Rule:** proposed, "Fix the check, not the caller": when one caller works around a shared function, the fault is in the function, so fix it there and look at every other caller.
