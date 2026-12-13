### Fixed

- **Ready to send** says its line puts the drafts closing within `decide_days` first, then the rest by priority, as it always ordered them, instead of promising every deadline soonest first.
- **Where you'll work** no longer says the Census list of places couldn't be downloaded before any download was tried, as with home and miles copied by `pyrite init`. It says the next check of the boards downloads it, and says it failed only once a try has.
- Pay followed by working hours, as in "55,000 - 65,000 GBP 37.5 hours per week" or "40 hours per week, £55,000 - £65,000", is read as a year's pay again, not a week's. A range followed by a bonus figure, as in "55,000 - 65,000 GBP 5,000 bonus", is read as the range, where the bonus was taken for the pay or nothing was read.
