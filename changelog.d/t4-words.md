### Added

- **Words Pyrite uses**, first in Help, says what each word on the dashboard means in one sentence: board check, assay, strong, good and stretch fit, Score, Priority and each stage. A job's fit says its meaning on hover, and when its card has the keyboard, and so does **assay** in a draft's verdict (#572).
- **Make your workspace** offers **Use that workspace** for a folder that already holds one, such as one copied from another computer, and says what's wrong with a folder or a name without terminal commands (#306).
- **Using Pyrite with a screen reader**, on the dashboard's page of the guide and in Help, says how to get around, what's read out by itself and how to turn the letter keys off (#592).

### Changed

- Reading the job boards is called a **board check** everywhere: `pyrite doctor`, Settings, Prospects, the status line, notifications and the guide said "pan" for the same thing (#557).
- On a phone, Prospects starts with Search, then Sort beside one **Filters** fold that holds the rest and counts what's set, so the first job is near the top (#691).

### Fixed

- Help's tables no longer split a word in two on a narrow window (#572).
- A certification or degree with a dash in its name, such as "Architect – Associate", keeps it when a resume is imported, rather than turning it into a comma (#306).
- `pyrite open` no longer says Pyrite is open where there was no browser to open. It says so, and that `pyrite key` prints the link. Where `pdftotext` is missing, the hint has the Mac and Linux way to get it too (#306).
- An arrow key in Help's Page box, or in Profile's Section box, on a narrow window changes the page and stays in the box, so the next press goes on from there (#683).
