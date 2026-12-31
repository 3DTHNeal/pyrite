"""One employer spelled two ways, as "Contoso, Inc." and "Contoso", when Pyrite looks for a posting it already has or an
employer's mail (#769). The name alone joins no two postings: their title and whole text have to agree too, since a wrong
join says nothing and nothing takes it back."""
import copy
import unittest
from datetime import UTC, date, datetime, timedelta
from unittest import mock

from support import BY_TITLE as CFG
from support import Base, Clock

from pyrite import discover, inbox, interviews, mail, pagestate, postings, sources, store, util, words

ROLE = "Principal Firmware Engineer"
TEXT = "Firmware for embedded robots in c++ and python, on hardware you can touch. " * 12
OTHER = "Embedded firmware in c++ for hardware we sell to farms, with python for its tests and robots for the harvest. " * 9
SETTINGS = {**copy.deepcopy(CFG), "watch": {"ashby": {"contoso": "Contoso"}, "lever": {"contoso-jobs": "Contoso, Inc."}}}


EMPTY = "DELETE FROM events; DELETE FROM listings; DELETE FROM jobs; DELETE FROM source_status; DELETE FROM rejected"


class Employers(Base):
    def setUp(self):
        super().setUp()
        self.clock = Clock(self)
        self.enterContext(mock.patch.dict(sources.FEEDS))
        self.cfg = copy.deepcopy(SETTINGS)

    def check(self, ashby=(), lever=()):
        """A board check that finds these on each board, each a (id, place, text) or (id, place, text, title)."""
        def feed(kind, listed):
            return lambda board, name, **_: [sources.Posting(f"{kind}:{board}", sid, name, title[0] if title else ROLE, place, "", f"https://{kind}.test/{sid}", text)
                                             for sid, place, text, *title in listed]
        sources.FEEDS["ashby"], sources.FEEDS["lever"] = feed("ashby", ashby), feed("lever", lever)
        self.clock.advance()
        stats = discover.run(conn=self.conn, cfg=self.cfg)
        self.clock.advance()
        return stats

    def jobs(self):
        return self.conn.execute("SELECT * FROM jobs ORDER BY id").fetchall()

    def said(self, kind=discover.OTHER_SPELLING):
        return [row["detail"] for row in self.conn.execute("SELECT detail FROM events WHERE kind = ? ORDER BY id", (kind,))]


class TwoBoards(Employers):
    def test_one_title_and_text_on_two_boards_is_one_job_that_names_both(self):
        for order in ("together", "one after the other"):
            with self.subTest(order):
                self.conn.executescript(EMPTY)
                if order != "together":
                    self.check([("g1", "Madison, WI", TEXT)])
                stats = self.check([("g1", "Madison, WI", TEXT)], [("l1", "Madison, WI", TEXT)])
                (job,) = self.jobs()
                self.assertEqual((stats["reposted"], job["reposts"], len(self.said())), (0, 0, 1))
                other = {"Contoso": "Contoso, Inc.", "Contoso, Inc.": "Contoso"}[job["company"]]
                self.assertEqual(self.said(), [f"This job is at {job['company']} here, and a board lists it under {other}"])
                self.assertFalse(discover.acted_on(self.conn, job))
                self.check([("g1", "Madison, WI", TEXT)], [("l1", "Madison, WI", TEXT)])
                self.assertEqual(len(self.said()), 1)
        self.assertIn(discover.OTHER_SPELLING, words.EVENT_NAMES)

    def test_anything_less_is_two_jobs(self):
        for name, (one, two) in {
            "neither has a text": ("", ""), "one has none": (TEXT, ""), "the other has none": ("", TEXT), "another text": (TEXT, OTHER),
            "only its start is the same": (TEXT + " ".join(f"alpha{n}" for n in range(80)), TEXT + " ".join(f"beta{n}" for n in range(80)))}.items():
            with self.subTest(name):
                self.conn.executescript(EMPTY)
                self.check([("g1", "Madison, WI", one)], [("l1", "Madison, WI", two)])
                self.assertEqual((len(self.jobs()), self.said()), (2, []))
        self.conn.executescript(EMPTY)
        self.check([("g1", "Madison, WI", TEXT)], [("l1", "Madison, WI", TEXT, "Staff Firmware Engineer")])
        self.assertEqual(len(self.jobs()), 2)

    def test_two_employers_an_agency_writes_one_text_for_stay_apart(self):
        for one, two in (("Contoso Robotics", "Contoso Health"), ("Contoso", "Fabrikam"), ("C++ Works", "C Works"), ("!!!", "???")):
            with self.subTest(one=one, two=two):
                self.conn.executescript(EMPTY)
                self.cfg["watch"] = {"ashby": {"contoso": one}, "lever": {"contoso-jobs": two}}
                self.check([("g1", "Madison, WI", TEXT)], [("l1", "Madison, WI", TEXT)])
                self.assertEqual(len(self.jobs()), 2)

    def test_a_repost_under_the_other_spelling_is_known_though_edited(self):
        self.check([("g1", "Madison, WI", TEXT)], [("l0", "Madison, WI", OTHER, "Principal Controls Engineer")])
        self.check([("g2", "Madison, WI", OTHER, "Head Gardener")], [("l0", "Madison, WI", OTHER, "Principal Controls Engineer")])
        stats = self.check([("g2", "Madison, WI", OTHER, "Head Gardener")], [("l0", "Madison, WI", OTHER, "Principal Controls Engineer"),
                                                                            ("l1", "Madison, WI", "Now " + TEXT)])
        self.assertEqual((stats["new"], stats["reposted"]), (0, 1))

    def test_a_board_whose_companys_name_you_changed_still_knows_a_repost(self):
        for text in (TEXT, "Now " + TEXT):
            with self.subTest(edited=text != TEXT):
                self.conn.executescript(EMPTY)
                self.cfg = copy.deepcopy(SETTINGS)
                self.check([("g1", "Madison, WI", TEXT)])
                self.cfg["watch"]["ashby"]["contoso"] = "Fabrikam"
                self.check([("g3", "Madison, WI", OTHER, "Head Gardener")])
                stats = self.check([("g2", "Madison, WI", text)])
                self.assertEqual((stats["new"], stats["reposted"], len(self.jobs())), (0, 1, 1))


class Added(Employers):
    def add_one(self, company="Contoso, Inc.", place="Madison, WI", text=TEXT, url="https://jobs.example/1") -> int:
        job = postings.add_manual_job(self.conn, self.cfg, company, ROLE, url, place, text)
        self.conn.commit()
        return job

    def test_the_boards_listing_of_one_you_added_under_the_other_spelling_is_linked_to_it(self):
        job = self.add_one()
        self.assertEqual(self.check([("g1", "Madison, WI", TEXT)])["new"], 0)
        (row,) = self.jobs()
        self.assertEqual((row["id"], row["source_key"], row["company"]), (job, "ashby:contoso", "Contoso, Inc."))
        self.assertEqual(self.said(), ["This job is at Contoso, Inc. here, and a board lists it under Contoso"])

    def test_with_the_same_link_no_text_is_needed(self):
        self.add_one(text="", url="https://ashby.test/g1")
        self.assertEqual((self.check([("g1", "Madison, WI", TEXT)])["new"], len(self.jobs())), (0, 1))

    def test_with_your_own_words_or_none_or_in_another_town_it_isnt(self):
        for name, (text, place) in {"none": ("", "Madison, WI"), "your own": ("Notes from the recruiter's call.", "Madison, WI"),
                                    "another town": (TEXT, "Middleton, WI"), "none and no place": ("", "")}.items():
            with self.subTest(name):
                self.conn.executescript(EMPTY)
                self.add_one(text=text, place=place)
                self.assertEqual((self.check([("g1", "Madison, WI", TEXT)])["new"], len(self.jobs())), (1, 2))

    def test_under_the_same_spelling_its_town_is_enough_as_ever(self):
        self.add_one(company="contoso ", text="")
        self.assertEqual(self.check([("g1", "Madison, WI", TEXT)])["new"], 1)
        self.conn.executescript(EMPTY)
        self.add_one(company="Contoso", text="")
        self.assertEqual(self.check([("g1", "Madison, WI", TEXT)])["new"], 0)

    def test_adding_one_your_filters_left_out_under_the_other_spelling_has_it_met_again(self):
        self.cfg["run"]["min_score"] = 1000
        self.check([("g1", "Madison, WI", TEXT)])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM rejected").fetchone()[0], 1)
        job = self.add_one()
        self.check([("g1", "Madison, WI", TEXT)])
        self.assertEqual([(row["id"], row["source_key"]) for row in self.jobs()], [(job, "ashby:contoso")])

    def test_one_with_no_place_is_the_only_one_listed_only_when_no_other_spelling_lists_it(self):
        self.check([("g1", "Oslo, Norway", TEXT)], [("l1", "Berlin, Germany", TEXT)])
        for name in ("Contoso", "CONTOSO INC"):
            self.assertEqual(discover._listed_as(self.conn, name, ROLE), {("ashby:contoso", "g1"), ("lever:contoso-jobs", "l1")})
        self.assertEqual(discover._listed_as(self.conn, "Contoso Health", ROLE), set())
        self.add_one(place="")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM rejected").fetchone()[0], 2)


class Mail(Employers):
    def setUp(self):
        super().setUp()
        self.job = self.add(company="Contoso, Inc.", status="applied", applied_at=store.now(), url="")
        self.other = self.add(company="Contoso", source_id="2", title="Controls Lead", status="applied", applied_at=store.now(), url="")
        self.health = self.add(company="Contoso Health", source_id="3", status="applied", applied_at=store.now(), url="")
        self.conn.commit()

    def domains(self, listed=None):
        cfg = {**CFG, "inbox": {"domains": listed or {}}}
        return inbox.all_domains(inbox.tracked_jobs(self.conn), cfg, interviews.addresses(self.conn))

    def test_a_domain_listed_for_either_spelling_is_the_employers(self):
        for listed in ("Contoso", "contoso, inc.", "CONTOSO INC"):
            with self.subTest(listed):
                self.assertEqual(self.domains({listed: ["mail.ctso.example"]}),
                                 {self.job: {"ctso.example"}, self.other: {"ctso.example"}, self.health: set()})
        both = self.domains({"Contoso": ["ctso.example"], "Contoso, Inc.": ["ctso-hr.example"]})
        self.assertEqual(both[self.job], {"ctso.example", "ctso-hr.example"})

    def test_a_persons_address_saved_under_one_is_known_for_the_other(self):
        interviews.add_person(self.conn, self.job, {"name": "Dana", "role": "recruiter", "email": "dana@talentfirm.example"})
        found = self.domains()
        self.assertEqual((found[self.job], found[self.other], found[self.health]), ({"dana@talentfirm.example"}, {"dana@talentfirm.example"}, set()))
        item = mail.Item(name="Dana", local="dana", domain="talentfirm.example", subject="Next steps: Controls Lead",
                         date=datetime.now(UTC) + timedelta(minutes=5), message_id="m1")
        self.assertIn(self.other, [row["job_id"] for row in mail.ingest(self.conn, CFG, [item])["found"]])

    def test_an_email_that_may_be_about_two_jobs_there_names_one_employer(self):
        first, second = ({"id": n, "company": company, "title": "Tester", "interviewed": False} for n, company in ((1, "Contoso"), (2, "Contoso, Inc.")))
        message = {"detail": "2026-12-20: Next steps", "also": [second], "kind": "", "excerpt": ""}
        (order,) = pagestate._reply_orders({1: {"job": first, "waiting": [message], "to_do": True}}, date(2027, 1, 5))
        self.assertEqual(order["text"], "Contoso, Inc.: may be about 2 jobs")


class Quick(Employers):
    def test_a_check_compares_each_name_once_for_a_posting_not_each_job(self):
        def compared(jobs):
            self.conn.executescript(EMPTY)
            for n in range(jobs):
                self.add(source_id=str(n), company=f"Employer {n % 5}", title=f"Role {n}")
            self.check()
            with mock.patch.object(discover, "employer_key", wraps=util.employer_key) as asked:
                self.check([(f"g{n}", "Madison, WI", TEXT, "Head Gardener") for n in range(10)])
            return asked.call_count
        self.assertEqual(compared(200), compared(20))


if __name__ == "__main__":
    unittest.main()
