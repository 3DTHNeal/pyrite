### Changed

- A daily run that did some of its work but lost drafts to a Claude error opens its field report with a marked line, such as "3 of 4 drafts couldn't be written: Claude couldn't be reached.", and the step that fits. **Tailor these now** says it first too. Before, it read as a normal report, with the cause near its end.
- **Judge** on To do says in one short sentence when runs start again after you reach your weekly limit on Claude calls, and where to raise it.

### Fixed

- A daily run or **Tailor these now** leaves alone a draft that **Refresh resume**, **Refresh cover letter** or **Draft again** is rewriting, and its report names it. Before, both could write the same draft, and a run that failed could put the old blocked draft back over a rewrite that had passed.
- **Refresh**, **Edit** and **Check again** wait for a ready draft while a run is still clearing its warnings, and a rewrite no longer writes over a file you changed in a text editor meanwhile.
- The status pop-up lists calls to Claude that failed after a failed daily run, or for one job, such as **Refresh resume**. It left them all out for as long as that run was the latest. Their line says why they failed, rather than always pointing at signing in.
