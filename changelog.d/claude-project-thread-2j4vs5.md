### Added

- **Edit** on a draft's panel opens its `resume.md` and `cover-letter.md` in text boxes, with the fact check run as you type and each blocked line listed where it is. **Save and check** rebuilds the documents and checks them again. The panel also shows the draft's text, to read against the posting. A sent job's draft stays read-only.
- **Refresh cover letter** and **Draft again** beside **Refresh resume**, and `pyrite refresh <id> --letter` and `--again`. Draft again writes the resume, letter and notes afresh from your master files. Each is kept only if it passes the assay, and each is counted on the Claude usage panel under its own name.
- Each rewrite takes an optional line of your own, such as "lead with the test rig", typed beside the buttons or given with `pyrite refresh --ask`.
- **Application questions** on a draft's panel, and `pyrite answers <id>`: paste a form's own questions, with their limits, and Claude drafts an answer to each, shown only once it passes the assay and its limit. The answers are kept in `answers.md`, frozen with the documents when you apply, listed on the fill sheet, and typed by autofill only into a question worded the same way.
