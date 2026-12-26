### Added

- **Sign in to Claude** is a button now. When Claude Code is signed out, To do says so under Act now, and one press opens Claude's approval page in your browser, with nothing to paste in a terminal. It's also on the status line, the Sources tab and under **Settings › Claude**.
- A scheduled run that finds Claude signed out opens that page by itself, once, and sends one notification. **When Pyrite itself needs a look**, under **Settings › Dashboard**, turns it off.
- Once you've signed in, Pyrite checks mail again and starts today's daily run again, if the sign-out had stopped them.
- To do says ahead of time which day Claude's sign-in may end, so you can renew it before a run is lost.

### Fixed

- A Claude sign-in that had reached its time limit was taken for a good one until a call failed, and some of Claude Code's wordings for it were shown as an unknown error.
