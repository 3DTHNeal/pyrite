### Changed

- **The pre-push privacy check takes seconds, not minutes.** `check_public.py` reads the whole history through one git process instead of starting git for every commit and every file, which cost a fifth of a second each on Windows. It shares the reading of files among your processor's cores, and runs each built-in pattern only on text holding something every match of it contains. On a four-core laptop, a history that took 12 minutes now takes about 20 seconds for the built-in checks, and 45 with a denylist of about fifty terms, since each term reads every version of every file once.

### Fixed

- `check_public.py` reads a blob or a tree that a tag points at directly, outside any commit, and reads the whole history even when the branch you're on has no commits yet. It used to skip both.
