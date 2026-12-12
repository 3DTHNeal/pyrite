### Fixed

- **Put back** works on a database that isn't in WAL mode, as on some network shares, rather than saying it's busy every time.
- A dashboard run by systemd stays under it after it restarts itself for an update, **Put back** or setup, so `systemctl --user stop` and `restart` reach it again. Copy `tools/pyrite/systemd/pyrite-dashboard.service` again if you copied it before, since the old one's `KillMode=process` is no longer wanted.
