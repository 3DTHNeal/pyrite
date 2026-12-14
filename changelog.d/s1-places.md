### Changed

- The example's `search.toml` watches no company's board, where it watched a real employer's, since the fictional candidate's companies are made up. A workspace made by `pyrite init` from the example starts with no company to watch, and its setup check says so until you add yours under **Companies to watch**.
- The example's application folders are named as Pyrite names a new one, with up to three words of the company: `example/applications/2026-11-acme-robotics-principal-robotics-software-engineer` and so on.

### Fixed

- With the Gmail connector, mail from an address under a job's **People**, such as an outside recruiter's or a personal one, counts as a possible reply whatever its domain, as it already did with IMAP.
- A firm closing date after a priority date is read as the closing date: "Applications received by January 15 will receive priority consideration. Applications close March 1." closes on March 1, and so do "For full consideration, apply by…" and "Priority deadline: … Final deadline: …" with a later date, so such a job is passed on once the real closing date has gone by.
- "Completed applications should be received by…", "Applications should be submitted before…", a closing date followed by "first round interviews begin…" or "(priority given to internal candidates)", and one that "may close early once filled" or is followed by "Interviews will be held until the role is filled" are firm closing dates again, not floors.
- A date that is only a floor, such as a priority date, shows **Open until at least** on the card and says it's a floor, not a closing date, in the job's panel and the to-do list, where it said **Apply by**.
- A remote role in a city abroad written with a code a US state or territory shares with its country, as "Remote - Hamburg, DE" or "Remote - Bratislava, SK", is read as abroad for its score as for its deadline, rather than as open to you from the US.
- A closing date in numbers on a posting in "Perth, WA" is read day first for someone whose place is "Perth, Australia", as the filters already count it as that place, where it was read the US way since WA is Washington's code too. The same goes for "Chennai, TN" and "Chennai, India".
