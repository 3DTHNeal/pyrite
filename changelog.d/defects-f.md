### Fixed

- Claude's one-line reason for a fit is no longer shown when it claims something your facts list as unsupported, gives a number that's in neither your facts nor the posting, names something under "Do not use" or has a link. The fit stays, and in the reason's place it says "Claude's reason was held back: it says something your facts don't." The same goes for a job's timeline, the note on a skipped job, the field report, `pyrite job` and reasons from earlier runs. A tool only the posting names isn't caught yet (#873).
