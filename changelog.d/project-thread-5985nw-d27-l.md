### Fixed

- An update that git couldn't finish, as when a virus scanner or a sync folder has one of Pyrite's files open, puts the code back as it was. It left most of the new code in place, said nothing had changed, and then called it edits of your own.
- An update cut off partway, as by the power going, no longer keeps Pyrite from starting. The code is put right at the next start, or the next time Pyrite looks for an update, and files of your own in the folder are left as they are. Where it can't be put right yet, as when git can't be found, Pyrite says why, and how to get it again without losing anything if it can't start.
- **Save and check** saves the resume and the letter together or not at all, and says which file another program has open, or that the disk is full. It could save one of the two, and cut a resume short on a full disk.
- An edit whose save was cut off partway, as by the power going, still counts as yours, so the daily run doesn't write over it.
- On Windows, pressing **Save and check** on a draft you haven't changed no longer counts as an edit of yours when its file has Windows line endings. A rewrite then asked before replacing it, and the daily run left it alone.
- A job you've already sent can't be passed on, or put in line for a resume, from a page opened before you sent it. Such a page, as in another tab, says the day it was sent and draws the job as it is now. It took the application out of what you're waiting to hear on.
- Moving to another section of Profile or Settings while one is still loading always goes there. Now and then the page put the address back and stayed where it was.
