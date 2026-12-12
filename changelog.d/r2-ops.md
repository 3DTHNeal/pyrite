### Fixed

- **Reached out** refuses a day more than five years ago, as the day you applied does, so a mistyped year such as 1900 isn't logged.
- A round's **Save notes** and the next step's **Save** no longer silently replace a change saved since in another tab or window, as the job's notes already didn't: the save is refused and what you typed stays in the box.
- **Workspace and backup** says a git workspace whose data/pyrite.db hasn't been committed yet, as after `pyrite init --git`, isn't committed yet and gives the commit to run, rather than reading as if the repository leaves it out. It says the database is left out only when the folder's .gitignore names it.
- **Put back** on a database not in WAL mode, as on some network shares, can no longer lose a save that lands between the copy it makes first and the put back: the database is held for writing across both, and a save that slips in as the backup takes over stops the put back, with nothing changed, and says to try again.
- While the scheduled daily run waits for a pan or a tailoring batch to finish, or for today's pan to start, the dashboard's status line says the Claude run is waiting, and its details say what for, rather than looking as if it never started.
- A dashboard a systemd unit starts through a script that doesn't `exec` it now starts again in its place after an update or Put back, as one the unit starts directly does, rather than being ended with the unit once the script ends.
- On Linux, a pan, Claude run, tailoring batch or form fill started from a dashboard that the pyrite-dashboard systemd unit runs goes in a systemd scope of its own, so restarting the unit, or the dashboard stopping with an error, no longer ends it halfway. Where systemd can't make one, it starts as before.
