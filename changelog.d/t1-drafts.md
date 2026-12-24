### Fixed

- Stopping a run while Claude writes, by closing the terminal, restarting or a power cut, no longer loses the draft that was there. The earlier draft goes back at once, or the next time you open the job, with its verdict and a line on the timeline. What the run had written is kept in `set-aside/` in the job's folder. A job you've sent, and a draft you've edited since, are left alone. A generic resume whose next try fails keeps the text its verdict is of (#779).
- The pass that clears a draft's warnings can change only the document a warning named. Anything else it changed goes back, and the timeline says so, with how many lines changed in the one it was asked about. The daily run keeps that document's earlier version as `resume.previous.md` or `cover-letter.previous.md` (#862).
