### Fixed

- **Sources** says when postings that fit your search couldn't be read, how many and which, instead of calling the board **Working** and finding nothing. A board that has never given the text of one that fits is **Failing**, and `pyrite health` says so after three days, not that the board wasn't read. The board check's summary and **Companies to watch** say the same (#758).
- **Sources** says **Listing nothing since** a day for a board that used to list postings and has stopped, from the second day, since the company may have moved its jobs. A board that has never listed one says to check its address, and so do **Test** and `pyrite sources`. The line at the top counts every board that lists nothing. Neither is an alert, and no job closes for it (#772).
- Half an emoji in one posting no longer keeps every other posting on its board from being saved, and a posting that can't be saved is named. A check's count of new jobs no longer includes ones it couldn't save (#819).
- Invisible characters in a Lever posting's headings, or in a posting you paste, no longer reach Claude (#819).
- Changing which of a company's Workday sites you watch no longer closes every job found on the old one (#796).
- `pyrite health` and the status pop-up no longer say every job board was read in the last three days when nobody had tried them, and no longer count a board you stopped watching (#821).
