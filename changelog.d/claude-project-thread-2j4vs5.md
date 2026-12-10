### Added

- **Edit** on a draft's panel opens its `resume.md` and `cover-letter.md` in text boxes, with the fact check run as you type and each blocked line listed where it is. **Save and check** rebuilds the documents and checks them again. The panel also shows the draft's text, to read against the posting. A sent job's draft stays read-only.
- **Refresh cover letter** and **Draft again** beside **Refresh resume**, and `pyrite refresh <id> --letter` and `--again`. Draft again writes the resume, letter and notes afresh from your master files. Each is kept only if it passes the assay, and each is counted on the Claude usage panel under its own name.
- Each rewrite takes an optional line of your own, such as "lead with the test rig", typed beside the buttons or given with `pyrite refresh --ask`.
- **Application questions** on a draft's panel, and `pyrite answers <id>`: paste a form's own questions, with their limits, and Claude drafts an answer to each, shown only once it passes the assay and its limit. The answers are kept in `answers.md`, frozen with the documents when you apply, listed on the fill sheet, and typed by autofill only into a question worded the same way.
- Each number in a draft can be bound to the fact it comes from. Give each fact in `profile/facts.md` an id at the end of its line, such as `{#hil-bench}`, and every sentence of a resume or letter that uses a number then has to cite the fact, as `[#hil-bench]`: a real number on the wrong claim, such as a team of 212 when 212 is your test count, is blocked. Citations never print. With no ids, nothing changes. Claude's drafts cite them.
- **Give every fact an id** in Achievements on the Profile tab gives each fact an id made from its first words. Each fact's id shows beside it and stays through an edit, a fact you add gets one once your facts use ids, and **Needs you** and `pyrite doctor` name any fact still without one.

### Changed

- The assay is mirrored at 1.7.0 (from 1.3.0). It now stops a confidential name respelled with digits and `212 K` read as 212 thousand, so a draft that passed before can be blocked; a ready draft shows **Changed since checked** until it's checked again. The probe now stops all 97 fabricated lines in the classes it promises.

### Fixed

- A job's timeline names a cover letter rewrite, Draft again, an edit by hand and drafting answers to a form's questions in words, and a rewrite that passed reads "Rewrite kept" rather than "Rewrote the resume" whichever document it was.
