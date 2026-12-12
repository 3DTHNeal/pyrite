### Fixed

- The scheduled Claude run no longer stops with an error, unrecorded, when a pan is writing to the database as it starts to wait for it. It waits on, and a run that can't start still says why on the dashboard (#358).
