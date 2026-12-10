### Added

- **A launcher for macOS and Linux.** Double-click `Pyrite.command` on a Mac or `Pyrite.desktop` on Linux, or run `./Pyrite.sh`: as `Pyrite.cmd` does on Windows, the first start makes the venv and installs what Pyrite needs, then the dashboard opens on making your workspace, with the same messages when Python is missing or too old.
- `tools/pyrite/systemd/` has `pyrite-run.service` and `pyrite-run.timer` for the daily run at 7:00, beside the pan's, and `docs/schedule.md` says how to turn both on.
- On Linux, `doctor` and the Tools check say when `notify-send` is missing, so a confirmation code can't pop up, and that `pyrite code` shows it instead.

### Fixed

- Importing a resume puts its Education and Certifications lines in the fact bank's Timeline with its roles, so the degree's words are no longer listed as terms "not in your approved sources".
- A setup section with nothing changed offers **Skip for now** or **Continue** once its preview is in, rather than **Discard** and **Save and continue**.
- Work history's role rows stack beside the preview at window widths from 1100 to about 1370 pixels, rather than running under it and hiding the first role's ✕.
- The Tools check no longer says reply detection "moves each job on": it points out mail that looks like a reply, and you log what it was with the job's buttons.
- The pre-push privacy and lint check runs on macOS and Linux. It wasn't marked executable, so git skipped it there without a word.
