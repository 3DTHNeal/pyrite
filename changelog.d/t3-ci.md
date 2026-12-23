### Added

- `python tools/run_tests.py` runs the test suite in parallel, one process to a module, and fails if it missed any test `python -m unittest discover` would run. Name modules to run only those. CI uses it.

### Fixed

- On a phone, or in a wide font, the last tab of a job's panel no longer runs off the edge and lets the whole panel scroll sideways.
- The Workday autofill no longer gives up a school, a skill or a whole education entry when the employer's search answers just as Pyrite clicks an entry it found. It reads the list again.
