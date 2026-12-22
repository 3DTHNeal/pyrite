### Added

- **Go to** (Ctrl+K) finds every panel on Settings, such as Pause, Notifications or Local taxes at home, and every page of the guide. With nothing typed it lists only the views and actions (#664).

### Changed

- A flag you made a dealbreaker is said once on a job's Overview: **Before you apply** and **Held back by your dealbreakers** are one box, the dealbreakers first. Settings › Dealbreakers no longer shows the flags' count under whichever flag came last (#665).
- **Whitelist**, on Gaps to answer, Off limits and in `pyrite gaps`, is now **Stop asking**, since it approves nothing: drafts still can't claim it (#657).
- Work search opens on **Log an activity** and your weeks: once the rule and the first day of your claim are saved, the rule is one line with **Change** (#663).
- Blocked words, Coverage by role, AI usage review, Settings › Claude and Industries no longer say a thing twice, or in the words of the settings file (#666).

### Fixed

- **No visa sponsorship** marks many more ways of refusing, such as "We cannot consider candidates who need visa sponsorship" and "This role does not come with visa sponsorship", so the dealbreaker holds those jobs back. **Says it sponsors** is no longer given when the next sentence takes the offer back ("In the US we do not"), and no longer lost to a "not" about something else ("This role is not remote") (#648).
- The AI usage evidence counts a worktree as part of its project and no longer counts temporary folders as projects, so nine projects aren't shown as a hundred. Press **Gather evidence**, then **Run again**, to correct a review you have (#506).
- A blocked title's advice offers "say it as the work you did, as in …" only when the example reads as English, so no more "Tech work of a 6-person team" (#605).
- Sources no longer lists which Claude runs count, a list that had gone out of date. Every run Pyrite starts does (#655).
