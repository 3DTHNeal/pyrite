### Fixed

- The scheduled Claude run no longer stops with an error, unrecorded, when a pan is writing to the database as it starts to wait for it. It waits on, and a run that can't start still says why on the dashboard (#358).
- **Add a posting** sees a link already tracked as the same posting when it carries a tracking parameter, such as `?gh_src=`, `utm_source=` or `lever-source`, or is on job-boards.greenhouse.io rather than boards.greenhouse.io. With **Already applied** ticked, such a link now puts back the job's one application rather than letting **Add it anyway** record a second (#365).
- **Add a posting** with **Already applied** ticked, for a job the employer turned down, keeps the rejection rather than putting it back to **Waiting to hear**, and the toast says the rejection stands. Change it with the job's own buttons if it's wrong (#371).
- The Profile tab's **Off limits** card counts the lines its section lists under **Never mention** and **Not true**, rather than only the patterns under `[guard]`, so a "Do not use" list with no pattern of its own no longer reads as "0 never mentioned" (#373).
