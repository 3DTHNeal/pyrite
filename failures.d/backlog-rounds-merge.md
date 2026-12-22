### 2026-12-22 Node output read in the machine's own encoding

- **Symptom:** `test_job_panel.AppliedQuestion` failed on Windows only, with `'charmap' codec can't decode byte 0x9d`.
- **Cause:** three test helpers ran node with `text=True` and no encoding, and the page's text holds curly quotes.
- **Rule:** proposed: a subprocess read as text names its encoding.
