### Changed

- **A push after the first takes a few seconds for the privacy check.** `check_public.py` remembers each file that passed, by its contents and its path, in the clone's git folder, and reads only what's new on the next run. Changing the check, your denylist's terms, Python or the reader of PDF pages forgets everything. A file with a finding is read every time, and so are commit messages, tags and branch names. `--no-cache` reads everything, as CI does.
