"""Activity tells a day's entries apart by their time, so a run's tries don't read as part of a later rewrite (#611)."""
import re
import unittest
from datetime import UTC, datetime, timedelta

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.
from support import ClaudeRun, OnThePage

from pyrite import store, tracking


class Activity(OnThePage, ClaudeRun):
    def shown(self):
        """Each entry of the job's timeline as the panel shows it, newest first: when, and what."""
        def look(page, dialogs):
            page.wait_for_selector("#drawer .job-number")
            return page.evaluate("""() => [...document.querySelectorAll('#drawer .timeline li')].map((li) =>
                [li.querySelector('time').textContent.replace(/\\s/g, ' '), li.childNodes[1].textContent])""")
        return self.on_page(look, f"#job-{self.job}")

    def at(self, when, kind, detail=""):
        self.conn.execute("INSERT INTO events (job_id, ts, kind, detail) VALUES (?, ?, ?, ?)",
                          (self.job, when.astimezone(UTC).isoformat(timespec="seconds"), kind, detail))

    def test_entries_of_one_day_have_their_time_and_a_day_with_one_doesnt(self):
        self.conn.execute("DELETE FROM events")
        noon = datetime.now().astimezone().replace(month=1, day=8, hour=13, minute=3, second=20, microsecond=0)
        self.at(noon - timedelta(days=1), "found")
        for minutes, kind in ((0, "claude_retry"), (4, "needs_fix"), (95, "refresh_started"), (97, "refresh_done")):
            self.at(noon + timedelta(minutes=minutes), kind)
        when = [said for said, _what in self.shown()]
        self.assertRegex(when[-1], r"^Jan 7$")
        for said, clock in zip(when[:-1], ("2:40", "2:38", "1:07", "1:03"), strict=True):
            self.assertRegex(said, rf"^Jan 8, {clock} ?PM$")

    def test_a_day_given_with_no_time_is_never_shown_as_noon_somewhere(self):
        # An application recorded for an earlier day is stamped noon UTC, since only its day is known.
        self.conn.execute("DELETE FROM events")
        day = datetime.now().astimezone().date() - timedelta(days=3)
        tracking.record_applied(self.conn, self.job, day.isoformat(), "")
        tracking.record_outcome(self.conn, self.job, "responded")
        self.assertEqual(len(self.conn.execute("SELECT 1 FROM events WHERE ts LIKE ?", (f"{day}T12:00:00%",)).fetchall()), 2)
        store.log_event(self.conn, self.job, "found")
        self.assertFalse([said for said, _what in self.shown() if re.search(r"\d:\d\d", said)])


if __name__ == "__main__":
    unittest.main()
