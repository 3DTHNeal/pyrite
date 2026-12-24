"""The dashboard with thousands of jobs in the workspace: nothing it has read once is read again on the next load (#791)."""
from datetime import date
from pathlib import Path
from unittest import mock

from support import CFG, Base  # Also sets up the throwaway workspace every path points into.

from pyrite import nearby, server, signals


class ManyJobs(Base):
    def fill(self, count, **kw):
        for number in range(count):
            self.add(source_id=str(number), company=f"Company {number}", track="Embedded", location="Madison, WI",
                     location_kind="local", description=f"Role {number}. Pay: $120,000 - $150,000 per year.", **kw)
        self.conn.commit()

    def test_a_second_pass_over_thousands_of_jobs_reads_no_pay_again(self):
        self.fill(2500)
        signals._find_comp.cache_clear()
        self.addCleanup(signals._find_comp.cache_clear)
        today = date.today()
        signals.context(self.conn, CFG, today)
        read = signals._find_comp.cache_info().misses
        self.assertEqual(read, 2500)  # Each posting's text differs, so the first pass reads them all.
        signals.context(self.conn, CFG, today)
        self.assertEqual(signals._find_comp.cache_info().misses, read)

    def looks_at_the_list(self, ask):
        """How many times `ask` asks the disk about the Census list's file."""
        looks, stat = [], Path.stat

        def counted(path, **kw):
            looks.append(path)
            return stat(path, **kw)
        with mock.patch.object(Path, "stat", counted):
            ask()
        return looks.count(nearby.path("place"))

    def test_one_build_looks_at_the_census_lists_file_once(self):
        self.fill(3)
        job = self.conn.execute("SELECT MAX(id) FROM jobs").fetchone()[0]
        for name, ask in (("state", lambda: server.build_state(self.conn, CFG)),
                          ("panel", lambda: server.job_detail(self.conn, job, CFG))):
            with self.subTest(name):
                self.assertEqual(self.looks_at_the_list(ask), 1)
                self.assertEqual(self.looks_at_the_list(ask), 1)  # The next build looks for itself: the list may be new.

    def test_a_look_is_kept_only_while_it_lasts_and_ends_when_the_build_fails(self):
        with self.assertRaises(ZeroDivisionError), nearby.one_look():
            before = nearby._stamp("place")
            with nearby.one_look(), mock.patch.object(nearby, "path", return_value=Path("elsewhere")):
                self.assertEqual(nearby._stamp("place"), before)
            self.assertEqual(self.looks_at_the_list(lambda: nearby._stamp("place")), 0)
            raise ZeroDivisionError
        self.assertEqual(self.looks_at_the_list(lambda: nearby._stamp("place")), 1)
