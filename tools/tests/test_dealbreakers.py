"""Dealbreakers: what you'd rather not apply to. A job with one isn't judged or tailored unless you pick it, the
dashboard says why, and Settings saves them a key at a time and shows what they'd hold back before you save."""
import copy
import tempfile
import tomllib
import unittest
import unittest.mock as mock
from datetime import date
from pathlib import Path

from support import CFG, WORKSPACE_TODOS, Base, ClaudeRun, OnThePage, assert_linear  # Also sets up the throwaway workspace every path points into.

from pyrite import daily, dealbreakers, pagestate, pipeline, profile, score, server, settings, store, words


def with_rules(**rules):
    cfg = copy.deepcopy(CFG)
    cfg["dealbreakers"] = rules
    return cfg


class Rules(unittest.TestCase):
    def check(self, job, **rules):
        return [hit["rule"] for hit in dealbreakers.check(job, with_rules(**rules))]

    def test_a_place_holds_a_job_back_only_when_every_place_it_lists_is_one(self):
        rules = {"places": ["Springfield, IL", "Gary"]}
        for location in ("Springfield, Illinois", "US-IL-Springfield", "Springfield, IL | Gary, IN", "Gary"):
            with self.subTest(location=location):
                self.assertEqual(self.check({"location": location}, **rules), ["places"])
        for location in ("Springfield, IL | Remote - US", "Springfield, MO", "Garyville, LA", "", "2 Locations"):
            with self.subTest(location=location):
                self.assertEqual(self.check({"location": location}, **rules), [])
        hits = dealbreakers.check({"location": "Springfield, IL; Gary, IN"}, with_rules(**rules))
        self.assertEqual(hits[0]["label"], "Place you avoid: Springfield, IL, Gary")

    def test_a_place_is_read_as_where_youll_work_reads_it(self):
        # #427: "Salem, OR" isn't Salem, India. And "Kassel, DE" is in Germany when the posting pays in euros, and in
        # Delaware when it pays in dollars, as its score and deadline read it, unless a place of yours says which.
        with mock.patch.object(dealbreakers.score.nearby, "folder", lambda: Path("/nonexistent-places")):
            rules = {"places": ["Salem, India", "Wilmington, Germany"]}
            for job in ({"location": "Salem, India"}, {"location": "Wilmington, Germany"}):
                with self.subTest(job=job):
                    self.assertEqual(self.check(job, **rules), ["places"])
            for job in ({"location": "Salem, OR"}, {"location": "Wilmington, DE", "description": "Gehalt: 60.000 €"}):
                with self.subTest(job=job):
                    self.assertEqual(self.check(job, **rules), [])
            # "Kassel, Germany" says which Kassel "Kassel, DE" is, as one of your places does, whatever the pay.
            rules = {"places": ["Kassel, Germany"]}
            for job in ({"location": "Kassel, DE", "description": "Gehalt: 60.000 €"},
                        {"location": "Kassel, DE", "url": "https://karriere.example.de/42"},
                        {"location": "Kassel, DE", "description": "Pay: $90,000 - $110,000"}, {"location": "Kassel, DE"}):
                with self.subTest(job=job):
                    self.assertEqual(self.check(job, **rules), ["places"])
            # "Kassel, DE" says nothing of which, so it holds back a posting that writes the same, whatever it pays.
            rules = {"places": ["Kassel, DE"]}
            for job in ({"location": "Kassel, DE", "description": "Gehalt: 60.000 €"}, {"location": "Kassel, DE"},
                        {"location": "Kassel, DE", "description": "Pay: $90,000"}, {"location": "Kassel, Delaware"}):
                with self.subTest(job=job):
                    self.assertEqual(self.check(job, **rules), ["places"])
            self.assertEqual(self.check({"location": "Kassel, Germany"}, **rules), [])
            # A country holds back a town the posting's pay puts there.
            self.assertEqual(self.check({"location": "Kassel, DE", "description": "Gehalt: 60.000 €"}, places=["Germany"]),
                             ["places"])

    def test_an_employer_is_whole_words_of_its_name(self):
        rules = {"companies": ["Spacely"]}
        self.assertEqual(self.check({"company": "Spacely Sprockets, Inc."}, **rules), ["companies"])
        self.assertEqual(self.check({"company": "SPACELY"}, **rules), ["companies"])
        self.assertEqual(self.check({"company": "Spacelyworks"}, **rules), [])

    def test_words_are_whole_and_in_any_case_in_the_title_or_the_posting(self):
        rules = {"words": ["on-call", "commission only"]}
        self.assertEqual(self.check({"title": "Firmware Engineer", "description": "You'll share the On Call rotation."}, **rules), ["words"])
        self.assertEqual(self.check({"title": "Sales Engineer, Commission Only"}, **rules), ["words"])
        self.assertEqual(self.check({"title": "Firmware Engineer", "description": "Commissioning only, never calls."}, **rules), [])
        hits = dealbreakers.check({"title": "On-call engineer"}, with_rules(**rules))
        self.assertEqual(hits, [{"rule": "words", "label": "Says “on-call”"}])
        # The posting's text can come apart from the job, as the dashboard keeps it without.
        self.assertEqual(dealbreakers.check({"title": "Engineer"}, with_rules(**rules), "Pay is commission only.")[0]["rule"], "words")

    def test_ghosts_age_and_pay_each_only_once_set(self):
        job = {"ghost_risk": True, "ghost_reason": "listed for 120 days", "age_days": 120, "pay_high": 100_000, "pay_currency": "USD"}
        self.assertEqual(self.check(job), [])
        self.assertEqual(self.check(job, ghost_jobs=True, older_than_days=90, min_pay=120_000), ["ghost_jobs", "older_than_days", "min_pay"])
        labels = [hit["label"] for hit in dealbreakers.check(job, with_rules(ghost_jobs=True, older_than_days=90, min_pay=120_000))]
        self.assertEqual(labels, ["Possible ghost: listed for 120 days", "Posted 120 days ago, over your 90", "Pays at most $100k, under your $120k"])
        # More than, not as many as. A posting with no date, no pay or pay in another currency is held back by neither.
        self.assertEqual(self.check({"age_days": 90}, older_than_days=90), [])
        self.assertEqual(self.check({"age_days": None}, older_than_days=1), [])
        self.assertEqual(self.check({"pay_high": None}, min_pay=120_000), [])
        self.assertEqual(self.check({"pay_high": 100_000, "pay_currency": "CAD"}, min_pay=120_000), [])

    def test_contract_roles_by_the_title_or_the_postings_own_words(self):
        held = [("Firmware Engineer (Contract)", ""), ("Part-Time Controls Engineer", ""), ("Interim Director of Engineering", ""),
                ("Firmware Engineer", "This is a 6-month contract position."), ("Firmware Engineer", "Employment type: Contract"),
                ("Firmware Engineer", "A contract-to-hire role on our team."), ("Firmware Engineer", "W2 contract only, no C2C.")]
        kept = [("Contract Manager", ""), ("Contracts Engineer", ""), ("Firmware Engineer", "We hire full-time and part-time roles across the company."),
                ("Firmware Engineer", "Experience with government contracts."), ("Firmware Engineer", "Employment type: Full-time"),
                ("Template Engineer", "")]
        for title, text in held:
            with self.subTest(title=title, text=text):
                self.assertEqual(self.check({"title": title, "description": text}, contract=True), ["contract"])
                self.assertEqual(self.check({"title": title, "description": text}), [])
        for title, text in kept:
            with self.subTest(title=title, text=text):
                self.assertEqual(self.check({"title": title, "description": text}, contract=True), [])

    # #817: a contract role in the posting's words, and wordings that share them and aren't one.
    CONTRACT = ("This is a 12-month contract role.", "12-month contract, with a chance to extend.", "Duration: 6 month contract", "Initial 6 month assignment in Madison.",
                "This role is a 9-month engagement.", "Our client offers a 12-month contract.", "This is a 6-month contract with our client in Madison.",
                "This is not a remote role; it is a contract position.", "Not a desk job, but a contract role.", "This is not just a part-time job.",
                "We do not offer benefits for this contract role.", "Relocation is not available for a contract role.", "No visa sponsorship for a contract role.",
                "Please note: this is a temporary position, not a permanent one.", "Not a contract role? It is. This is a contract role.",
                "Contoso Staffing is hiring a contract position.", "Contoso Support is offering a contract position.", "You will support customers in a contract role.",
                "A leading bank has a contract role for you.", "You'll manage a team on a 12-month contract.", "Lead Engineer wanted for a contract position.",
                "This is a fully managed 12-month contract.", "Not a desk job - a contract role.",
                # What's denied there is another thing the job lacks.
                "This job is not remote and is a contract position.", "The job does not include benefits as it is a contract position.",
                "We do not provide benefits for a contract position.", "The job is not remote but a contract position.", "We don't offer benefits because it's a contract role.",
                "We do not offer paid leave with a contract role.", "It does not include benefits as a contract position.", "Relocation is not something we pay for a contract role.",
                "Employment type: Contract", "You'll manage our vendors. This is a 12-month contract.", "Managed services team. 12-month contract.")
    NOT_CONTRACT = ("Not a contract role.", "This is not a part-time position.", "You will manage a 12-month engagement with our customers.",
                    "We're not hiring for a contract role.", "This opening is not for a contract role.", "You are not applying for a temporary position.",
                    "We are not hiring this as a contract role.", "This job is not classed as a temporary position.", "We don't staff this team with a temporary assignment.",
                    "This isn't a contract role.", "This isn’t a temporary position.", "This is not currently a part-time position.", "There is no temporary position here.",
                    "This is a permanent job, not a contract role.", "A permanent job rather than a contract role.", "We are not looking for a contract engagement.",
                    "We never fill this seat with a temporary assignment.", "Not a contract-to-hire role.", "Looking for a contract role? This one is permanent.",
                    "Led a 6-month contract with a supplier.", "You'll lead a 6 month engagement for each customer.", "Experience running a 12-month assignment abroad.",
                    "Negotiate a 24-month contract with each supplier.", "You will oversee a temporary assignment of two technicians.",
                    "You will plan and deliver a complex 12-month engagement.", "Managing a temporary assignment abroad is a plus.", "Your job is to support a 12-month engagement.")
    CONTRACT_TITLES = ("Lead Firmware Engineer - Contract", "Support Engineer - Contract", "Support Technician Part Time", "Staffing Coordinator - Contract",
                       "Managing Editor (Contract)", "Lead a Team - Contract", "Sales Lead, Temporary", "Engineer, not remote - Contract")

    def test_a_posting_that_says_it_isnt_a_contract_role_isnt_held_as_one(self):
        for text in self.CONTRACT:
            with self.subTest(text):
                self.assertEqual(self.check({"title": "Firmware Engineer", "description": f"About us. {text} Apply today."}, contract=True), ["contract"])
        for text in self.NOT_CONTRACT:
            with self.subTest(text):
                self.assertEqual(self.check({"title": "Firmware Engineer", "description": f"About us. {text} Apply today."}, contract=True), [])
        for title in ("Firmware Engineer (not a contract role)", "Firmware Engineer - no contract"):
            with self.subTest(title):
                self.assertEqual(self.check({"title": title}, contract=True), [])
        for title in self.CONTRACT_TITLES:
            with self.subTest(title):
                self.assertEqual(self.check({"title": title}, contract=True), ["contract"])

    def test_a_contract_role_is_held_with_the_sentence_that_says_so(self):
        for title, text, said in (("Firmware Engineer", "We build robots. This is a 12-month contract role.\nApply today.", "This is a 12-month contract role."),
                                  ("Firmware Engineer", "Not a contract role? It is. This is a contract role.", "This is a contract role."),
                                  ("Firmware Engineer (Contract)", "We build robots.", "Contract")):
            with self.subTest(text):
                hits = dealbreakers.check({"title": title, "description": text}, with_rules(contract=True))
                self.assertEqual([hit["label"] for hit in hits], [f"Contract or part-time: “{said}”"])
        long = dealbreakers.check({"title": "", "description": "word " * 100 + "in this contract role " + "word " * 100}, with_rules(contract=True))[0]["label"]
        self.assertIn("this contract role", long)
        self.assertLess(len(long), 220)

    def test_a_long_posting_is_read_quickly_for_a_contract(self):
        for line in ("Not a contract role. ", "You will manage a 12-month engagement ", "not a contract role "):
            with self.subTest(line):
                assert_linear(self, lambda count, line=line: self.check({"title": "Engineer", "description": line * count}, contract=True), 1500)

    def test_a_flag_rules_a_job_out_only_when_you_say_so(self):
        job = {"flags": ["PhD required"]}
        self.assertEqual(self.check(job), [])
        self.assertEqual(self.check(job, flags=["PhD required"]), ["flags"])
        self.assertEqual(self.check(job, flags=["Clearance or citizenship"]), [])

    def test_a_pick_overrides_them(self):
        self.assertTrue(dealbreakers.holds({"dealbreakers": [{"rule": "words", "label": "Says “x”"}], "priority": 0}))
        self.assertFalse(dealbreakers.holds({"dealbreakers": [{"rule": "words", "label": "Says “x”"}], "priority": 1}))
        self.assertFalse(dealbreakers.holds({"dealbreakers": [], "priority": 0}))

    def test_settings_of_the_wrong_kind_are_named_and_hold_nothing_back(self):
        raw = {"places": "Springfield", "ghost_jobs": "yes", "min_pay": "100k", "older_than_days": -1}
        found = dealbreakers.problems({"dealbreakers": raw})
        self.assertEqual(len(found), 4)
        self.assertIn('places = ["Springfield"]', found[0])
        self.assertEqual(dealbreakers.problems({"dealbreakers": "on"})[0][:14], "[dealbreakers]")
        self.assertIn(found[1], store.config_problems({**CFG, "dealbreakers": raw}))
        self.assertEqual(dealbreakers.on({"dealbreakers": {k: v for k, v in raw.items() if k != "places"}}), [])

    def test_a_flag_no_flag_is_called_is_named_by_the_health_check_and_stops_nothing(self):
        # #812: a label changed by hand under [scoring] turned its dealbreaker off, and nothing said so.
        cfg = with_rules(flags=["Clearance", "PhD required", score.ELSEWHERE_FLAG])
        cfg["scoring"] = {**cfg["scoring"], "flags": [["PhD required", "phd", 10], ["Needs clearance", "clearance", 15]]}
        self.assertEqual(dealbreakers.unknown_flags(cfg), ["Clearance"])
        self.assertEqual(dealbreakers.summary(cfg), (True, "Flagged PhD required, Outside your area"))
        self.assertEqual(dealbreakers.summary({**cfg, "dealbreakers": {"flags": ["Clearance"]}})[0], False)
        named = [todo for todo in WORKSPACE_TODOS(store.ROOT, cfg) if "Clearance" in todo["what"]]
        self.assertEqual([(todo["step"], todo["title"]) for todo in named],
                         [("avoid", "Your dealbreaker “Clearance” holds nothing back, since no flag is called that now.")])
        # One stale label can't stop the dashboard, a run or a save of anything else.
        self.assertEqual((dealbreakers.problems(cfg), store.config_problems(cfg)), ([], store.config_problems(CFG)))
        for odd in ({}, {"dealbreakers": "on"}, {"dealbreakers": {"flags": "x"}}, {"dealbreakers": {"flags": []}, "scoring": {"flags": None}}):
            with self.subTest(odd):
                self.assertEqual(dealbreakers.unknown_flags(odd), ["x"] if "x" in str(odd) else [])

    def test_the_example_has_its_own_fictional_ones_on(self):
        self.assertEqual(dealbreakers.on(CFG), ["places", "companies", "words"])

    def test_the_profile_says_what_they_are(self):
        self.assertEqual(dealbreakers.summary(with_rules(places=["A", "B"], ghost_jobs=True, min_pay=120_000)),
                         (True, "2 places, possible ghosts, pay under $120k"))
        self.assertFalse(dealbreakers.summary(with_rules())[0])
        step = next(step for step in profile.STEPS if step["id"] == "avoid")
        self.assertEqual((step["fallback"], step["settings"], step["required"]), ("settings/dealbreakers", "Dealbreakers", False))


class Queue(Base):
    def ids(self, jobs):
        return [job["id"] for job in jobs]

    def test_a_dealbreaker_keeps_a_prospect_from_being_judged_unless_you_picked_it(self):
        cfg = with_rules(companies=["Initech"])
        kept = self.add(source_id="1", company="Acme", score=60)
        held = self.add(source_id="2", company="Initech Controls", score=90)
        found = pipeline.queue(self.conn, cfg)
        self.assertEqual((self.ids(found["to_triage"]), found["held"]), ([kept], [held]))
        self.conn.execute("UPDATE jobs SET priority = 1 WHERE id = ?", (held,))
        found = pipeline.queue(self.conn, cfg)
        self.assertEqual((self.ids(found["to_triage"]), found["held"]), ([held, kept], []))

    def test_a_dealbreaker_leaves_a_draft_out_of_the_line_and_being_tailored_says_why(self):
        cfg = with_rules(words=["commission only"])
        good = self.add(source_id="1", status="shortlisted", score=90, fit="good")
        held = self.add(source_id="2", status="shortlisted", score=95, fit="strong", description="Pay is commission only.")
        found = pipeline.queue(self.conn, cfg, limit=100)
        self.assertEqual((self.ids(found["to_tailor"]), found["held"]), ([good], [held]))
        jobs = {job["id"]: job for job in server.build_state(self.conn, cfg)["jobs"]}
        self.assertEqual((jobs[held]["queue_place"], jobs[held]["queue_skip"]), (None, "dealbreaker"))
        self.assertEqual(jobs[held]["dealbreakers"], [{"rule": "words", "label": "Says “commission only”"}])
        # Picked, it goes to the front of the line, with its dealbreakers still on it for the page to show overridden.
        self.conn.execute("UPDATE jobs SET priority = 1 WHERE id = ?", (held,))
        self.assertEqual(self.ids(pipeline.queue(self.conn, cfg, limit=100)["to_tailor"]), [held, good])
        self.assertTrue(server.build_state(self.conn, cfg)["jobs"][0]["dealbreakers"])

    def test_a_stretch_is_in_line_but_not_a_held_one(self):
        cfg = with_rules(companies=["Initech"])
        kept = self.add(source_id="1", status="shortlisted", score=90, fit="stretch")
        held = self.add(source_id="2", company="Initech", status="shortlisted", score=90, fit="stretch")
        found = pipeline.queue(self.conn, cfg, limit=100)
        self.assertEqual((self.ids(found["to_tailor"]), found["held"]), ([kept], [held]))
        jobs = {job["id"]: job for job in server.build_state(self.conn, cfg)["jobs"]}
        self.assertEqual((jobs[kept]["queue_place"], jobs[held]["queue_skip"]), (1, "dealbreaker"))

    def test_a_ready_or_sent_job_is_past_them(self):
        cfg = with_rules(companies=["Acme"])
        ready = self.add(source_id="1", status="ready")
        applied = self.add(source_id="2", status="applied", applied_at=store.now())
        jobs = {job["id"]: job for job in server.build_state(self.conn, cfg)["jobs"]}
        self.assertEqual((jobs[ready]["dealbreakers"], jobs[applied]["dealbreakers"]), ([], []))

    def test_a_held_job_isnt_a_new_listing_on_the_to_do_list(self):
        cfg = with_rules(companies=["Initech"])
        today = date.today().isoformat()
        kept = self.add(source_id="1", company="Acme", posted_at=today)
        held = self.add(source_id="2", company="Initech", posted_at=today)
        state = server.build_state(self.conn, cfg)
        listed = [order["job_id"] for order in state["orders"] if order["kind"] == "New listing"]
        self.assertIn(kept, listed)
        self.assertNotIn(held, listed)
        self.assertEqual(state["dealbreakers_on"], ["companies"])

    def test_pyrite_queue_names_what_they_hold_back(self):
        data = {"hours_since_sweep": None, "failing_sources": [], "to_triage": [], "to_tailor": [], "stopped_retrying": [],
                "held_back": [3, 5]}
        self.assertIn("Held back by your dealbreakers: #3, #5.", words.queue(data))


class Preview(Base):
    def test_it_counts_what_the_rules_on_the_page_would_hold_back(self):
        self.add(source_id="1", company="Initech", score=60)
        self.add(source_id="2", company="Acme", status="shortlisted", score=80, description="A contract-to-hire role.")
        self.add(source_id="3", company="Acme", score=70)
        self.add(source_id="4", company="Initech", status="applied", applied_at=store.now())
        found = dealbreakers.preview(self.conn, CFG, {"companies": ["Initech"], "contract": True})
        self.assertEqual((found["total"], found["prospects"], found["tailoring"], found["of"]), (2, 1, 1, {"prospects": 2, "tailoring": 1}))
        self.assertEqual((found["by_rule"]["companies"], found["by_rule"]["contract"], found["by_rule"]["words"]), (1, 1, 0))
        self.assertEqual([job["company"] for job in found["jobs"]], ["Acme", "Initech"])  # Being tailored first.
        self.assertEqual(found["jobs"][1]["labels"], ["Employer you avoid: Initech"])

    def test_it_reads_the_same_age_and_pay_the_dashboard_does(self):
        self.add(source_id="1", posted_at="2020-01-01", comp="$90,000 - $100,000")
        found = dealbreakers.preview(self.conn, CFG, {"older_than_days": 30, "min_pay": 120_000})
        self.assertEqual((found["by_rule"]["older_than_days"], found["by_rule"]["min_pay"]), (1, 1))

    def test_a_place_whose_code_could_be_a_state_or_a_country_says_how_its_read(self):
        # As Where you'll work says of your places: "Kassel, DE" holds back a posting that writes it so, whatever it
        # pays, and "Kassel, Delaware", but not "Kassel, Germany".
        with mock.patch.object(dealbreakers.score.nearby, "folder", lambda: Path("/nonexistent-places")):
            found = dealbreakers.preview(self.conn, CFG, {"places": ["Kassel, DE", "Hamburg, DE", "Chicago, IL"]})
        notes = " ".join(found["notes"])
        self.assertIn("“Kassel, DE” matches a posting that writes “Kassel, DE” and one in Kassel, Delaware", notes)
        self.assertNotIn("Hamburg", notes)
        self.assertNotIn("Chicago", notes)
        self.assertEqual(dealbreakers.preview(self.conn, CFG, {"places": ["Hamburg, DE"]})["notes"], [])

    def test_it_refuses_what_it_couldnt_save(self):
        with self.assertRaisesRegex(ValueError, "Pay under"):
            dealbreakers.preview(self.conn, CFG, {"min_pay": "lots"})


SEARCH = """# Top of the file
[run]
min_score = 40  # keep this comment

[scoring]
flags = [
  ['PhD required', 'ph\\\\.?d', 10],
]

[dashboard]
allowed_hosts = ['tower']
"""


class Saving(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "search.toml"
        self.path.write_text(SEARCH, encoding="utf-8", newline="\n")
        for patcher in (mock.patch.object(store, "CONFIG_PATH", self.path), mock.patch.object(store, "ROOT", Path(self.tmp.name))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def body(self, version=None, **values):
        form = {"places": [], "companies": [], "words": [], "ghost_jobs": False, "contract": False, "older_than_days": None,
                "min_pay": None, "flags": [], **values}
        return {"version": version or dealbreakers.view()["version"], "dealbreakers": form}

    def text(self):
        return self.path.read_text(encoding="utf-8")

    def test_the_first_save_adds_the_table_with_what_its_for_and_only_what_is_on(self):
        dealbreakers.save(self.body(places=["Springfield, IL"], ghost_jobs=True, older_than_days=45))
        self.assertTrue(self.text().startswith(SEARCH.rstrip()))
        self.assertIn("# What you'd rather not apply to.", self.text())
        self.assertEqual(tomllib.loads(self.text())["dealbreakers"], {"places": ["Springfield, IL"], "ghost_jobs": True, "older_than_days": 45})
        kept = [entry["reason"] for entry in profile.history() if entry["key"] == "config"]
        self.assertEqual(kept, ["Changed dealbreakers on the Settings tab"])

    def test_turning_one_off_takes_its_line_out_and_leaves_the_rest(self):
        dealbreakers.save(self.body(places=["Gary"], older_than_days=45, flags=["PhD required"]))
        dealbreakers.save(self.body(places=[], older_than_days=None, flags=["PhD required"]))
        self.assertEqual(tomllib.loads(self.text())["dealbreakers"], {"places": [], "flags": ["PhD required"]})
        self.assertIn("min_score = 40  # keep this comment", self.text())

    def test_nothing_on_writes_nothing(self):
        dealbreakers.save(self.body())
        self.assertEqual(self.text(), SEARCH)

    def test_a_commented_out_example_becomes_the_setting_in_its_place(self):
        self.path.write_text(SEARCH + "\n[dealbreakers]\nghost_jobs = false\n# older_than_days = 45  # posted more than this\ncontract = false\n",
                             encoding="utf-8", newline="\n")
        dealbreakers.save(self.body(older_than_days=30))
        self.assertIn("ghost_jobs = false\nolder_than_days = 30", self.text())

    def test_the_same_entry_in_another_case_is_kept_once(self):
        dealbreakers.save(self.body(places=["Gary", "gary", "  Gary  "], words=["on   call"]))
        found = tomllib.loads(self.text())["dealbreakers"]
        self.assertEqual((found["places"], found["words"]), (["Gary"], ["on call"]))

    def test_a_stale_form_or_a_value_it_cant_hold_saves_nothing(self):
        with self.assertRaises(settings.Conflict):
            dealbreakers.save(self.body(version="stale", ghost_jobs=True))
        for values, said in (({"flags": ["Clearance"]}, "isn't one of the flags"), ({"places": ["--"]}, "no letters"),
                             ({"older_than_days": 5000}, "Posted more than"), ({"min_pay": 1.5}, "Pay under"),
                             ({"ghost_jobs": "yes"}, "on or off"), ({"words": "on-call"}, "must be a list")):
            with self.subTest(values=values), self.assertRaisesRegex(ValueError, said):
                dealbreakers.save(self.body(**values))
        self.assertEqual(self.text(), SEARCH)

    def test_the_demo_cant_save(self):
        with mock.patch.object(store, "IS_EXAMPLE", True), self.assertRaisesRegex(ValueError, "demo"):
            dealbreakers.save(self.body(ghost_jobs=True))
        self.assertEqual(self.text(), SEARCH)

    def test_the_settings_page_has_them_and_the_server_saves_them(self):
        page = server._settings_page()
        self.assertEqual((page["dealbreakers"]["flags"], page["dealbreakers"]["values"]["places"]), (["PhD required"], []))
        self.assertIs(server.PROFILE_WRITES["/api/settings/dealbreakers"], server._save_dealbreakers)
        self.assertIs(server.PROFILE_WRITES["/api/settings/dealbreakers/preview"], server._preview_dealbreakers)
        page = server._save_dealbreakers(self.body(contract=True))
        self.assertTrue(page["dealbreakers"]["values"]["contract"])
        self.assertIn(("Dealbreakers", "Settings", "settings/dealbreakers"), [(place["label"], place["where"], place["tab"]) for place in pagestate._places()])


class FieldReport(OnThePage, ClaudeRun):
    """The daily run's report says what your dealbreakers held back, with each one's job a press away (#606)."""
    CFG = with_rules(words=["unable to sponsor"], contract=True)

    def hold(self, name: str, **fields) -> int:
        job = self.add(source_id=name, company=name,
                       **{"title": "Controls Engineer", "description": "We are unable to sponsor visas.", **fields})
        self.conn.commit()
        return job

    def report(self) -> str:
        return daily.run(self.conn, self.CFG, claude="claude")

    def test_one_held_back_is_named_with_why(self):
        self.hold("Tern Logistics Robotics")
        self.assertIn(" Held back 1 by your dealbreakers: Tern Logistics Robotics (says “unable to sponsor”). ", self.report())

    def test_several_are_counted_and_the_newest_three_named(self):
        self.hold("Halcyon Instruments", status="shortlisted")
        for name in ("Quill Robotics", "Kestrel Controls"):
            self.hold(name)
        self.hold("Tern Logistics Robotics", title="Contract Controls Engineer", description="A posting.")
        said = "Held back 4 by your dealbreakers: Tern Logistics Robotics (contract or part-time: “Contract”), Kestrel Controls (says “unable to sponsor”), " \
               "Quill Robotics (says “unable to sponsor”) and 1 more."
        self.assertIn(said, self.report())

    def test_none_held_back_says_nothing_of_them(self):
        self.hold("Tern Logistics Robotics", priority=1, status="passed")
        self.assertNotIn("dealbreaker", self.report())

    def test_each_named_opens_its_job(self):
        jobs = [self.hold(name) for name in ("Quill Robotics", "Tern Logistics Robotics")]
        report = self.report()

        def look(page, dialogs):
            links = page.locator("#briefing button.linkish")
            names = links.all_inner_texts()
            text = page.inner_text("#briefing")
            links.first.focus()
            page.evaluate("refresh()")  # Drawn again as it is every minute, and focus stays.
            kept = page.evaluate("document.activeElement.textContent")
            links.first.click()
            page.wait_for_selector("#drawer:not([hidden])")
            return names, text, kept, page.evaluate("openJobId")
        names, text, kept, opened = self.on_page(look, cfg=self.CFG)
        self.assertEqual((names, kept, opened), (["Tern Logistics Robotics", "Quill Robotics"], "Tern Logistics Robotics", jobs[1]))
        self.assertIn(report, text)


if __name__ == "__main__":
    unittest.main()
