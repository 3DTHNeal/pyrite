### 2026-12-28 a figure compared with every other of its line

- **Symptom:** `test_figures_read` timed a long line of "4O" at nine times for four times the text.
- **Cause:** `figures.unread()` held each figure against each the assay reads, which were few until assay 1.11 read more forms.
- **Rule:** Read near, not back.

### 2026-12-28 a mirror whose stamp named the assay before

- **Symptom:** `test_drillcore_core` failed after the assay was mirrored: `tools/drillcore/mirror.txt` still had the last assay's digest, though the mirror script, and its `--check`, said the copy matched.
- **Cause:** the script upstream compares only a package's own files, so a package that didn't change isn't stamped again when the assay it's mirrored with did.
- **Rule:** Mirror, don't edit. The script has to compare the whole stamp, which is a change to make upstream.

### 2026-12-28 a figure read right was let by for another's sake

- **Symptom:** "Hired 6O engineers", with a letter for its zero, passed without a word where the facts have 60 logged runs. It had blocked before the assay read "6O" as 60.
- **Cause:** what the assay reads by what it says was blanked for the checks after it, so none asked what the 60 was of, and the letter O was no term any more.
- **Rule:** proposed: when one check starts to read what another blocked, compare what blocks before and after with the figure held for something else, and not only with it made up.
