### Changed

- A job's panel is pinned beside the list or board on a screen 1,600 pixels wide or more, such as a 1080p display, so the list stays in view and another click opens the next job in the same panel. On a narrower screen it still opens over the page.
- A job's panel shows the one button for its stage, with **Pass** beside it on a job not yet sent, and the rest under **More**. **Overview**, **Documents**, **Posting** and **Activity** tabs hold what the panel once ran down in one long column, and the tab you're on stays picked as you move from job to job.

### Added

- **Interviews** on a sent job's panel: each round's day, time, kind and who it's with, the next one shown as the job's next step, and notes on how it went, which the next interview prep brief for that employer reads. **People** keeps the recruiter, the hiring manager and others on a job, and reply detection takes mail from their addresses as about that employer. **Calendar** downloads a calendar file for a round or a next step.
- **Pause** under Settings › Daily run holds the scheduled pan and daily run until a day you pick or until you start them again, and the Offer page offers it once you've taken an offer. The status line says while they're paused, and To do says on the day they start again. `pyrite sweep` and `pyrite run` take `--anyway`.
- Ticks on Prospects, with **Tailor these next** and **Pass on these** for the ticked postings and one **Undo** for the lot, and **Pass on all from** an employer under **More** on a job's panel. `pyrite status` takes more than one job number, as in `pyrite status 12 13 15 passed`.
- **Undo** after every status button on a job's panel, as **Pass** has, and **Back a stage** under **More** for a job moved forward by mistake.
- **Edit** under **More** corrects a posting you added, each change logged in its timeline, and adds a closing date or missing pay to a board's posting. **Remove** deletes a posting you added by mistake that has no folder.
- **I applied without a draft**, under **More** on a job you haven't sent, records an application you made another way, such as through a referral or with a resume of your own, on the day you give. It counts toward the reply rate, the follow-up reminder and reply detection, and says no copy of what you sent is on record.
- **Add a posting** has **Already applied**, with the day and what came of it, so an application from before Pyrite goes in from the dashboard as `profile/seed.toml` does.

### Fixed

- `pyrite status` says a job is already at the status you give, instead of logging the move again and resetting its dates, and won't pass a job you sent: `withdrawn` is for that, as on the dashboard.
- `pyrite discover` and `pyrite inbox` are held while the daily runs are paused, as `pyrite sweep` is, and a held pan still makes a backup once a week.
- A job's timeline lists by date, so an application added with an earlier day sits where it happened.
