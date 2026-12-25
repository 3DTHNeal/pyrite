# Contributing

Pyrite is a personal project. I run it on my own job search and share it so others can read it and run their own copy. A fork is the expected way to change it for yourself.

- **Never post real data.** No resumes, fact banks, mail, postings you applied to or `pyrite.db`, in an issue, a pull request or a screenshot. Show the problem on the example workspace instead: `python tools/pyrite.py demo`.
- **Bugs** are welcome with steps that reproduce them on the example workspace.
- **Ideas** are welcome too, but I may not get to them.
- **Questions** go to [Discussions](https://github.com/3DTHNeal/pyrite/discussions), so issues stay for bugs.
- **Pull requests:** open an issue first for anything bigger than a small fix, so neither of us spends time on a change I won't take. Before opening one, run what CI runs: the tests, lint, type check and the privacy check. A fix to the assay comes with a test of the draft it now catches. The general checks in `tools/assay` are a mirror of a package kept in [Drillcore](https://github.com/3DTHNeal/drillcore), as is Drillcore's own package in `tools/drillcore`, and a test fails when either is edited here. For a change to one of them, open an issue here, or an issue or pull request there: it's made in Drillcore, then mirrored back. A change to how postings are scored or filtered (`evaluate` in `tools/pyrite/score.py`, or `rejection` in `quality.py`) raises `VERSION` in `score.py` by one, so the next pan rescores the prospects people already have instead of leaving them with old scores and reasons.

  Use the venv from the README's setup, with Python 3.11 or newer. These are the Windows paths, and elsewhere it's `.venv/bin/python`:

  ```bash
  .venv/Scripts/python.exe -m pip install -r tools/requirements.txt -r tools/requirements-dev.txt
  .venv/Scripts/python.exe tools/run_tests.py
  .venv/Scripts/python.exe -m ruff check tools
  .venv/Scripts/python.exe -m mypy
  .venv/Scripts/python.exe tools/check_public.py
  ```

  `tools/run_tests.py` runs every test `python -m unittest discover -s tools/tests` would, one process to a module, and fails if any was missed. Name modules to run only those (`tools/run_tests.py test_todo test_flags`), and `-j 2` holds it to two processes. Each module's files, ports and workspace have to be its own, since another may be running beside it. A failed test runs once more by itself at the end, and the run says whether it failed again. The run fails either way: look for the fault before you call the test flaky. `discover` itself still works, in one process and over twice the time.

  A test can also pass only because nothing else was running, or because the page had its answers at once. Before a push, run the modules you added or changed the hard way, then the whole suite:

  ```bash
  .venv/Scripts/python.exe tools/run_tests.py --need-browser --repeat 5 -j 12 --slow-answers 0.6 test_todo test_flags
  .venv/Scripts/python.exe tools/run_tests.py --need-browser
  ```

  The first runs each module five times, more at once than most computers have cores, with every answer to a page 0.6 seconds late, and says how many of the five each test failed. `--need-browser` fails a run that skipped the page's tests for want of Playwright (`tools/requirements-autofill.txt`) or its Chromium. On Linux or macOS, `--as-windows` runs what you've committed with Windows' line endings and a temporary folder that's a link, though only CI has Windows' clock and file locks. When a page test fails with slow answers, ask first whether the page is at fault: it may have lost what was typed, or done something twice.

  To see a change against a search the size of a real one, make the invented one the tests use, a few hundred messy postings with the drafts, mail and rounds that follow, in an empty folder outside the repository. Then set `PYRITE_HOME` to that folder and run `tools/pyrite.py serve`:

  ```bash
  .venv/Scripts/python.exe tools/tests/realistic.py ../pretend-search
  ```

  Nothing in it may come from a real search. The rule is at the top of `tools/tests/realistic_words.py`.

  Without `tools/requirements.txt` the tests that build documents skip. To have lint, the type check and the privacy check run before every push, turn on the hook once per clone. It blocks a push that CI's lint job would fail, and leaves the tests to you, since they take minutes:

  ```bash
  git config core.hooksPath .githooks
  ```

  The hook uses this checkout's venv, or the main checkout's from a `git worktree`. To use another Python, set `git config pyrite.python /path/to/python`.

  On the dashboard, use the colour variables at the top of `tools/pyrite/static/style.css` rather than new colours. Each has a light and a dark value, every text colour clears 4.5:1 on every surface, and a colour means the same thing everywhere (see the colour table in [docs/dashboard.md](docs/dashboard.md)). Icons are drawn by `art/icons/build.py`, never edited by hand: change the script and run it again. Show a change to the page in both themes and at phone width. When it makes a picture in `docs/screenshots/` out of date, take it again from the demo with `art/screenshots/take.py`, and look at it before committing it.

  A change to `Pyrite.cmd`, setup or the Profile tab gets the fresh-clone test too, which is how a new person meets Pyrite. On Windows, with Python 3.11 or newer installed, no `PYRITE_HOME` set and no other Pyrite dashboard running, clone the repository into a new folder and double-click `Pyrite.cmd`. It should make the venv, open the dashboard on **Make your workspace**, and, with a fictional name and a blank workspace, go through **Setting up** on the Profile tab to a master resume that passes the fact check under **Master resume and letter**, all without opening a terminal or a text editor. Afterwards, delete the clone and the workspace it made.

  The tests are split by area (`test_assay.py`, `test_discovery.py`, `test_dashboard.py` and so on), and `tools/tests/support.py` sets up the throwaway workspace they share. It also gives each test five minutes: one that runs longer, such as one waiting on a thread that never finishes, prints every thread's stack and stops the run as failed. Set `PYRITE_TEST_LIMIT` to other seconds, or to 0 while you pause in a debugger. Note what changed in a file of its own under `changelog.d/`, not in CHANGELOG.md itself, as [changelog.d/README.md](changelog.d/README.md) shows, so pull requests never conflict over the changelog.

- **Security problems** go through [SECURITY.md](SECURITY.md), not an issue.
- **Conduct:** the [code of conduct](CODE_OF_CONDUCT.md) covers how we treat each other here, and how to report someone who doesn't.

Contributions are licensed under the [MIT License](LICENSE), as section 10 of the [EULA](EULA.md) says.
