### Fixed

- The daily run, `pyrite run`, waits for a pan or a tailoring batch that's going, for up to two hours, rather than judging yesterday's postings beside the pan or giving up on the day beside the batch. It also waits a while for today's pan when that looks due, as when both catch up after the computer was asleep. A daily run that can't start shows on the dashboard as failed, with why.
- **Put back** works on a database that isn't in WAL mode, as on some network shares, rather than saying it's busy every time.
- A dashboard run by systemd stays under it after it restarts itself for an update, **Put back** or setup, so `systemctl --user stop` and `restart` reach it again. Copy `tools/pyrite/systemd/pyrite-dashboard.service` again if you copied it before, since the old one's `KillMode=process` is no longer wanted.
- A full disk says the disk is full and to free some space, rather than suggesting the database is damaged and to put back a backup.
- A database another write holds for more than 30 seconds stops a command with a line saying so, rather than a traceback, and a pan or daily run it stops shows on the dashboard as failed, with why.
