### Fixed

- **Models for the smaller jobs** on the Settings tab now has **Work search rules**, the model that looks up your state's rule. Before, that lookup used Sonnet whatever the others were set to, unless `model` under `[work_search]` was set in the file. The usage table now names those runs too.
- Employer research done in the evening no longer reaches tailoring as researched "-1 days ago". A work search rule used in the evening no longer records tomorrow as the day it was checked.
