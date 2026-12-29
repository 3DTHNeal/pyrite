### 2026-12-28 a mirror whose stamp named the assay before

- **Symptom:** `test_drillcore_core` failed after the assay was mirrored: `tools/drillcore/mirror.txt` still had the last assay's digest, though the mirror script, and its `--check`, said the copy matched.
- **Cause:** the script upstream compares only a package's own files, so a package that didn't change isn't stamped again when the assay it's mirrored with did.
- **Rule:** Mirror, don't edit. The script has to compare the whole stamp, which is a change to make upstream.

### 2026-12-28 a figure read right was let by for another's sake

- **Symptom:** "Shipped 17.000 robots" passed without a word where the facts have 17,000 crates. It had blocked for its 17 before the assay read "17.000" as 17,000 too.
- **Cause:** what the assay reads by what it says was blanked for the checks after it, so none asked what the 17,000 was of.
- **Rule:** proposed: when one check starts to read what another blocked, compare what blocks before and after with the figure held for something else, and not only with it made up.
