### 2026-12-25 backups named in local time, sorted by the text

- **Symptom:** a copy made while the clock was a year ahead stopped the daily backups with health saying Backups ok, and after a move three zones west the copy just made sorted as the older one and wasn't the one sent to the second folder.
- **Cause:** which copy was newest, recent or due to go was read from local time in its name, and nothing asked whether that time had come yet.
- **Rule:** proposed: a time that's kept is in UTC and says so, is compared as a time and never as text, and one later than now is never taken as recent.
