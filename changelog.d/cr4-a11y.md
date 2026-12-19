### Added

- **Settings › Dashboard › Single-letter keys**, on unless you turn it off, as with a screen reader, which moves around the page by letters: off, J, K, T, P, / and ? do nothing, and Ctrl+K, the arrows, Enter and Esc stay (#581).
- A button a letter stands for shows it after its name, such as **Retry on the next run** under **More** with its **T**, and **Keys** says for each case which button **T** is, and that it never spends a Claude call (#565).

### Fixed

- While you edit a draft, a screen reader hears one verdict for the whole draft, the draft's own first, such as "Blocked: the resume has 1 problem. Line 6: … The cover letter has no problems.", and only when it changes. A blocked draft is never said to pass. Before, the cover letter's "Passes" was read right after the resume's block (#578).
- **Save and check** puts focus on the verdict and says it in a line, with which document each problem is in; **Add round** says the round it added and puts focus on it, and an empty day says to pick it first, with focus on the day; **Interview prep** says when the brief is written and puts focus on it (#577).
- When a Claude run, a tailoring batch or a board check ends, a screen reader is told what it made, or that it failed and why, once. Focus that was on the run's To do item or button goes to the field report, or to **Ready to send** on the Pipeline, rather than to whatever item took the run's place (#576).
- The status line no longer says "Boards not checked yet" again after every action: it's said only when it changes.
