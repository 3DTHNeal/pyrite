### 2026-12-22 Node output read in the machine's own encoding

- **Symptom:** `test_job_panel.AppliedQuestion` failed on Windows only, with `'charmap' codec can't decode byte 0x9d`.
- **Cause:** three test helpers ran node with `text=True` and no encoding, and the page's text holds curly quotes.
- **Rule:** proposed: a subprocess read as text names its encoding.

### 2026-12-23 A function removed on one branch and called on another

- **Symptom:** after round 4's merge, **I applied** was refused with nothing said, and three `test_sent_record` tests failed on `verdictSaid is not defined`.
- **Cause:** one branch removed the function while another still called it, git saw no conflict, and nothing read the names in the page's scripts.
- **Rule:** green loop, after every merge and before review. `test_page_names` now holds every call to a function that exists.
