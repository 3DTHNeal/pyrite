### Added

- Pyrite reads five more kinds of job board: SmartRecruiters, Recruitee, Personio, Teamtailor and Workable. **Add a company** works each one out from its careers page address, **Test** reads it once, and a pan reads it every morning, under `[watch.smartrecruiters]`, `[watch.recruitee]`, `[watch.personio]`, `[watch.teamtailor]` or `[watch.workable]` in `search.toml`. The README records what each board's terms say about reading its listing. BambooHR, Jobvite and iCIMS stay **Check by hand**.

### Fixed

- The demo's **Companies to watch** lists the same boards as its Sources tab, and Umbrella Instruments' failing board has a last good read from the day it found its posting.
- The Sources tab lists a board you've just added as **Not read yet** until the next board check reads it, rather than leaving it out of the count.
- **Companies to watch** says why a board failed in the same plain words as the Sources tab, not urllib's own.
