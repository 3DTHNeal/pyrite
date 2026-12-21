### Changed

- **The daily run leaves a blocked draft you edited by hand to you.** It no longer rewrites it from your fact bank, which would have thrown your edit away: the field report names it under "Left to you", and **Tailor these now** skips it too and says so. To do's Blocked item says why. Use **Refresh resume** yourself when you'd rather it were written again. Edits saved before this version aren't recognized and are treated as before (#569).
- **Edit the draft** opens the draft's editor in view, with the cursor in it, rather than a Documents tab you had to scroll (#569).
- The Judge item on To do no longer offers **Run Claude now** when your limit on Claude calls means a run would judge nothing; it says the limit is reached and that a run makes calls again once older ones fall out of the last 7 days, or you raise it (#562).
- The interview count in To do's header and on Overview counts every job with a round booked, not only those you moved to Interviewing, so it agrees with **Upcoming**.

### Fixed

- A field report no longer says "No new postings to judge" or "Nothing was waiting" when your limit on Claude calls held postings or drafts back, and a blocked draft whose next try the limit cut says the next run tries it, rather than nothing (#562).
- **What leaves this computer** lists every contact Pyrite makes: the Census Bureau's list of places, downloaded once to measure miles from home, the site a posting's link points to when you add a posting by its link, and the boards Check boards now and Workday searches read. **Check boards now** with Gmail as your mail source says on the button and beside it that it reads your mail through Claude Code, and what that sends to Anthropic; it no longer says it uses no AI. The page is linked by its name from Settings and the Claude notes, and **Go to** finds it.
- A title warning's advice never offers the job's own title as one your record holds.
- The warning about a number your sources give only for something else, and about shared credit, quotes each source sentence once, without cutting a number in half, and counts credit as shared only where the sharing is said of that number (#568).
- Importing a resume keeps a title's closing bracket, as in "Research Engineer (Robotics)", and a title written with its lab under the employer's line, as "Postdoctoral Researcher, Robot Perception Lab", is kept whole (#567).
- An interview prep brief you ask for from a job's Documents opens there, unfolded, rather than staying folded below.
- To do's **Check again** says what changed since the drafts passed may be the assay itself, after an update, and not only a draft or your fact bank.
