### Fixed

- A dashboard left open while its code folder changes, as by a `git pull`, keeps showing the page it started with until it restarts. It used to show the new page over the old code, and some of it didn't work (#247).
- A search too large for the browser to keep no longer opens on an older copy of itself, which could be weeks old, while the latest loads (#818).
