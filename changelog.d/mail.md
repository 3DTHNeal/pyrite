### Fixed

- **Possible reply** no longer drops ordinary rejections as application receipts, or marks them **Looks like a response**. "We have filled this position", "we won't be moving forward" and "your application was not selected" now read as rejections, and mail that only thanks you for applying is shown with no mark. So is mail that has a rejection's words but also asks you to talk or offers you the job. Mail in a receipt's words is left out only within two days of when you applied, so you may see a few more late automatic messages.
- Mail that another employer sends through Personio is no longer shown as a reply to an application whose posting is on Personio.
- The IMAP mail check reads the newest matching messages first and each one only once. With more than 40, it read the 40 oldest at every check and never the newest. The Sources tab now says how many are left for later checks, however long ago they came, and a check of a large mailbox is several times faster.
- From the second IMAP mail check on this version, one that comes after a break of more than two weeks reads everything since the last, where it read only the last 14 days.
