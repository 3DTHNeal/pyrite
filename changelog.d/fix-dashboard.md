### Fixed

- **Save notes**, on a job's panel or the **Offer** page, **Save terms** and **Edit** no longer silently replace a change saved since in another tab or window. The save is refused, nothing is lost, and the dashboard says what happened: what you typed stays in the box to copy before you reload.
- **Save notes**, **Save** on the next step and any other button on a job's panel no longer empty a half-filled **Add a round**, **Add a person** or a round's **How it went**.
- Employer research, the work search rule lookup and the local tax lookup say a failure in their own words, not as "Claude's answer had no outlook in it".
- **I applied without a draft** and **Add a posting** refuse a day applied more than five years ago, such as a mistyped 1900, which showed as "No reply in 46365 days".
- The searches on **Prospects**, **Closed**, **Go to** and local taxes ignore accents, so "creme" finds Crème.
- An address naming no stage, such as `#pipeline/nope`, or no job, such as `#job-99999`, says there's nothing by that name rather than falling back without a word.
- A very long word in a job's company or title no longer pushes its panel's **Close** button out of sight.
