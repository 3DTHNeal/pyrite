### Changed

- A posting with a scam's signs is no longer left out. It comes in marked **Possible scam**, with the sentence that earned the mark, since most of those on a company's own board are its warning about people who use its name. **The first board check after this update brings in the ones left out before**, if their boards still list them, so expect some new prospects. No run tailors a job marked for more than a word that may be a scam's until you ask for it.
- A job whose closing date has gone by is no longer passed on while its board still lists it. It stays, marked "Deadline … passed", and never leads To do or **Ready to send**. Once its board drops it, it's closed as before. One that no board you watch lists, such as most you add yourself, is passed on as before.

### Fixed

- A posting you paste in that asks you to write to someone on WhatsApp or pay by Zelle, however it words it, is now marked **Possible scam**, hidden by **Only listings that look real**, and named as one to the run that judges it. Such texts got no mark unless they used a few set wordings.
- Pay is read for a posting's own place when "and" joins two places' ranges, as in "$70,000 - $80,000 in Texas and $95,000 - $115,000 in Wisconsin". Where none of the ranges is clearly for its place, as with a "Bay Area" and an "All other locations", it shows the lowest to the highest. Both showed the first range, so **Pay at least** could hide the job.
- What you type under **Add your own** in Settings › Relocation stays while Claude looks up your local taxes, and when you add another tax. It was wiped every five seconds during a lookup. Closing the tab now asks first, and no reload comes by itself, while something is typed there or in **Add a posting**, even with its dialog closed.
- **Pause** under Settings › Daily run now holds a scheduled run that is already waiting for a board check or a tailoring batch. It ran once those ended, and used your Claude plan. `pyrite run --anyway` still goes ahead.
- A posting you added by its link, before the check of its board first met it, no longer comes in again as new once you've passed on it, closed it or heard no, or if you gave it a title of your own. The board's posting at the same link is that job, and its status stays. Where a board gives several openings one link, only the one with your title is.
- A company or title that a page escapes twice, such as `Smith &amp; Sons`, is read as it should be, "Smith & Sons", when you add a posting by its link.
