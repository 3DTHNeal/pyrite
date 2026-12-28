### Added

- The fact check warns when a letter or an answer claims a tie to the job's town that none of your sources gives, such as "I grew up near Dayton" or "I have friends in Dayton", and quotes the sentence. Saying you live near it or would move there still passes without a word.
- **Ready to send** says **Not judged** on a draft Claude never judged, and **Below a stated minimum** on one whose notes say your record is under a minimum the posting states, before you open it.

### Changed

- A cover letter says you'd move only when your settings under **Where you'll work** say so. It says it once for a job you'd move to, naming the preferred city, and says nothing of moving for one in your area, remote or in a place that isn't clear. For a far job none of your settings asks for, the letter keeps quiet and the notes carry a **Check before applying** line. It went by whichever general line in your run notes the draft leaned on.
- `pyrite job <id> --json` gives where the job is by your settings, and what a letter says of moving.
- Several postings with no text to judge are one item on **To do**, which opens Prospects on them. Each was an item of its own. **No text to judge**, under Show on Prospects, lists them any time.
- The dashboard refreshes faster with many postings that each list several places: with 2,500 of them, in less than half the time.

### Fixed

- Once you've pasted in the text of a posting that had no job in it, your own edit of its draft can make it ready with **Save and check**. Only **Tailor this one first** could, which writes over the edit.
- The field report counts the postings in your area also when **Points for a job in your area** is 0.
