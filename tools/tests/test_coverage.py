"""Coverage by kind of role: for each track, how much of the fact bank speaks to what its postings ask for."""
import unittest.mock as mock
from contextlib import closing

import support
from support import CFG, Base

from pyrite import coverage, profile, store

FACTS = """# Facts

## Robotics and firmware
- Motor-control firmware in C++ for a fleet of robots
- Simulation of drive and wheel slip in Python

## Leadership
- Managed a team of 7 firmware engineers

## Do not use
- Firmware at Hooli
"""


class ByTrack(Base):
    def setUp(self):
        super().setUp()
        posts = {
            "Embedded, controls and simulation": [
                "Embedded firmware in C++ with hardware-in-the-loop tests.",
                "Firmware and HIL rigs. Python a plus. Calibration of sensors.",
                "Embedded C++ and calibration.",
            ],
            "AI systems": ["Build LLM agents in Python."],
        }
        for track, texts in posts.items():
            for n, text in enumerate(texts):
                self.add(source_id=f"{track}{n}", track=track, description=text)
        self.add(source_id="none", track=None, description="Embedded firmware.")
        self.add(source_id="blank", track="AI systems", description="")
        self.conn.commit()

    def report(self, facts=FACTS):
        return {row["track"]: row for row in coverage.by_track(self.conn, CFG, facts)}

    def test_each_track_counts_its_postings_and_what_they_ask(self):
        found = self.report()
        embedded = found["Embedded, controls and simulation"]
        self.assertEqual(embedded["postings"], 3)
        asks = {ask["term"].lower(): ask for ask in embedded["asks"]}
        self.assertEqual(asks["firmware"]["postings"], 2)
        self.assertEqual(asks["firmware"]["facts"], 2, "Do not use approves nothing, so its line isn't counted")
        self.assertEqual(asks["firmware"]["sections"], ["Robotics and firmware", "Leadership"])
        self.assertEqual(asks["calibration"]["facts"], 0)
        self.assertEqual(found["AI systems"]["postings"], 1, "a posting with no text asks nothing")

    def test_most_asked_first_and_the_share_covered_is_weighted_by_postings(self):
        embedded = self.report()["Embedded, controls and simulation"]
        counts = [ask["postings"] for ask in embedded["asks"]]
        self.assertEqual(counts, sorted(counts, reverse=True))
        asked = sum(counts)
        covered = sum(ask["postings"] for ask in embedded["asks"] if ask["facts"] > coverage.THIN)
        self.assertEqual(embedded["pct"], round(100 * covered / asked))

    def test_thin_names_what_is_asked_and_backed_by_one_fact_or_none(self):
        thin = [ask["term"].lower() for ask in self.report()["Embedded, controls and simulation"]["thin"]]
        self.assertIn("calibration", thin)
        self.assertTrue({"hardware-in-the-loop", "hil"} & set(thin), thin)
        self.assertIn("c++", thin, "one fact line is thin")
        self.assertNotIn("firmware", thin)

    def test_a_track_with_no_postings_yet_is_listed_with_nothing_asked(self):
        found = self.report()
        self.assertEqual(found["Engineering leadership"]["postings"], 0)
        self.assertIsNone(found["Engineering leadership"]["pct"])
        self.assertEqual(list(found), [track["name"] for track in CFG["track"]])

    def test_a_thin_term_never_counts_as_backed_and_odd_patterns_count_nothing(self):
        cfg = {**CFG, "scoring": {**CFG["scoring"], "keywords": [["firmware", 1], ["firmware", 2], ["x?", 1], ["c\\+\\+", 1], ["(", 1]]}}
        rows = {row["track"]: row for row in coverage.by_track(self.conn, cfg, FACTS)}
        embedded = rows["Embedded, controls and simulation"]
        self.assertEqual(sorted(ask["term"].lower() for ask in embedded["asks"]), ["c++", "firmware"])
        # firmware (2 postings, 2 facts) is backed; C++ (2 postings, 1 fact) is thin, so not.
        self.assertEqual(embedded["pct"], 50)
        self.assertEqual([ask["term"] for ask in embedded["thin"]], ["C++"])

    def test_the_answer_is_reused_until_a_posting_or_the_facts_change(self):
        first = coverage.by_track(self.conn, CFG, FACTS)
        self.assertIs(coverage.by_track(self.conn, CFG, FACTS), first)
        self.assertIsNot(coverage.by_track(self.conn, CFG, FACTS + "- Calibration of 40 sensors\n"), first)
        self.add(source_id="later", track="AI systems", description="Python.")
        second = coverage.by_track(self.conn, CFG, FACTS)
        self.assertIsNot(second, first)
        self.conn.execute("UPDATE jobs SET track = 'AI systems' WHERE source_id = 'Embedded, controls and simulation0'")
        self.assertIsNot(coverage.by_track(self.conn, CFG, FACTS), second, "a rescore that moves a posting counts")

    def test_only_recent_postings_count(self):
        self.conn.execute("UPDATE jobs SET first_seen = '2000-01-01T00:00:00Z' WHERE source_id LIKE 'AI systems%'")
        self.assertEqual(self.report()["AI systems"]["postings"], 0)


class Section(support.ProfileSection):
    def test_the_view_gives_coverage_and_the_section_reads_only(self):
        patcher = mock.patch.object(store, "DB_PATH", self.root / "data" / "pyrite.db")
        patcher.start()
        self.addCleanup(patcher.stop)
        with closing(store.connect()) as conn:
            conn.execute("INSERT INTO jobs (source_key, source_id, company, title, first_seen, last_seen, status, "
                         "status_changed_at, track, description) VALUES ('k', '1', 'Acme', 'Lead', ?, ?, 'new', 'x', "
                         "'AI systems', 'LLM agents in Python')", (store.now(), store.now()))
            conn.commit()
        self.load()
        rows = {row["track"]: row for row in self.view["coverage"]["tracks"]}
        self.assertEqual(rows["AI systems"]["postings"], 1)
        step = next(step for step in profile.STEPS if step["id"] == "coverage")
        self.assertEqual(step["files"], ())


if __name__ == "__main__":
    import unittest

    unittest.main()
