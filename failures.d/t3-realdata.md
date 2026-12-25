### 2026-12-24 A commit made before the type check was read

- **Symptom:** the fix for a bracket in a job's title was committed with its tests green, and `python -m mypy` then gave three errors in `checks.py`: the new variable had the name of a function nested in the same one. The commit was amended before anything was pushed.
- **Cause:** the commit ran in the same step as the checks, so their output was read after it.
- **Rule:** Green loop, unbroken. Read the tests, ruff and mypy first, and commit as a step of its own.
