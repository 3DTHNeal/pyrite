### 2026-12-22 New names in checks.py took over older ones, again

- **Symptom:** three names written for #615 (`_title_line`, `NAMED_AFTER`, `HELD_AFTER_ALL`) were already in `checks.py`. Every resume check crashed on the first; `mypy` and `test_layers` caught the others. None was committed.
- **Cause:** the module has so many constants that a plain name for a new one is likely taken.
- **Rule:** **One name, one meaning**, as proposed in t1-facts.md. `test_layers` holds it, so run it right after adding a constant there.
