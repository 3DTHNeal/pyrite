### Changed

- A daily run that did some of its work but lost drafts to a Claude error opens its field report with a marked line, such as "3 of 4 drafts couldn't be written: Claude couldn't be reached.", and the step that fits. **Tailor these now** says it first too. Before, it read as a normal report, with the cause near its end.

### Fixed

- **Refresh**, **Edit** and **Check again** wait for a ready draft while a run is still clearing its warnings, and a rewrite no longer writes over a file you changed in a text editor meanwhile.
