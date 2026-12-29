"""Companies: the employers who want you and the ones you want, what's new at each and what's been done there. An
employer's interest is only ever what you logged, such as a recruiter who asked you to keep applying after a rejection.
Yours is what you ticked, or else how often you've applied. Neither changes a score or a status."""
import unittest
from datetime import date, timedelta

import support
from support import CFG, local_noon

from pyrite import companies, outcomes, server, signals, store, tracking
from test_draft_marks import Browser

assert support  # imported first, for the throwaway workspace


class Companies(support.Base):
    def act(self, job: int, **body) -> None:
        server.apply_action(self.conn, job, body, CFG)

    def sent(self, company: str, source_id: str, status: str = "applied", days: int = 10, **more) -> int:
        when = local_noon(date.today() - timedelta(days=days))
        return self.add(company=company, source_id=source_id, status=status, applied_at=when, status_changed_at=when, **more)

    def view(self) -> dict[str, dict]:
        return {c["name"]: c for c in server.build_state(self.conn, CFG)["companies"]}

    def job(self, job_id: int) -> dict:
        return next(j for j in server.build_state(self.conn, CFG)["jobs"] if j["id"] == job_id)


class Yours(Companies):
    def test_two_applications_or_a_tick_make_a_company_one_youre_interested_in(self):
        self.sent("Abc", "1")
        self.sent("Abc, Inc.", "2")
        self.sent("Efg", "3")
        ticked = self.add(company="Hij", source_id="4")
        self.add(company="Klm", source_id="5")
        companies.act(self.conn, {"action": "you", "company": "Hij", "value": True})
        found = self.view()
        self.assertEqual({name: (c["sent"], c["you_want"], c["you_said"]) for name, c in found.items()},
                         {"Abc": (2, True, None), "Efg": (1, False, None), "Hij": (0, True, True), "Klm": (0, False, None)})
        self.assertEqual(self.job(ticked)["company_key"], "hij")

    def test_your_own_word_wins_over_the_count_and_can_be_taken_back(self):
        for n in range(3):
            self.sent("Abc", str(n))
        for value, want in ((False, False), (True, True), (None, True)):
            with self.subTest(value=value):
                companies.act(self.conn, {"action": "you", "company": "ABC", "value": value})
                self.assertEqual((self.view()["Abc"]["you_want"], self.view()["Abc"]["you_said"]), (want, value))

    def test_the_most_applied_to_come_first(self):
        for n in range(4):
            self.sent("Efg", f"e{n}")
        for n in range(6):
            self.sent("Abc", f"a{n}")
        self.assertEqual([c["name"] for c in server.build_state(self.conn, CFG)["companies"]], ["Abc", "Efg"])


class LastContact(Companies):
    def test_an_application_counts_on_the_day_it_was_sent(self):
        # Sent in another time zone, where the day was the one before the stamp's here.
        self.conn.execute("UPDATE jobs SET applied_day = ? WHERE id = ?", ((date.today() - timedelta(days=11)).isoformat(), job := self.sent("Nimbus", "1")))
        self.assertEqual(self.view()["Nimbus"]["last"], (date.today() - timedelta(days=11)).isoformat())
        self.assertEqual(server.job_detail(self.conn, job, CFG)["employer"]["last"], (date.today() - timedelta(days=11)).isoformat())
        # An outcome with the application's very stamp has only its day.
        self.conn.execute("UPDATE jobs SET response_at = applied_at WHERE id = ?", (job,))
        self.assertEqual(self.view()["Nimbus"]["last"], (date.today() - timedelta(days=11)).isoformat())

    def test_an_answer_that_closed_a_job_counts_on_the_day_it_closed_there(self):
        closed = local_noon(date.today() - timedelta(days=4))
        job = self.sent("Nimbus", "1", "rejected", response_at=closed, closed_out_at=closed, closed_out_day=(date.today() - timedelta(days=5)).isoformat())
        self.assertEqual(self.view()["Nimbus"]["last"], (date.today() - timedelta(days=5)).isoformat())
        self.assertEqual(server.job_detail(self.conn, job, CFG)["employer"]["last"], (date.today() - timedelta(days=5)).isoformat())


    def test_a_note_logged_later_counts_on_the_day_you_reached_out(self):
        day = lambda ago: (date.today() - timedelta(days=ago)).isoformat()
        job = self.sent("Nimbus", "1", days=40)
        store.log_outreach(self.conn, job, on=day(30), to="Dana")
        self.assertEqual(self.view()["Nimbus"]["last"], day(30))
        self.assertEqual(server.job_detail(self.conn, job, CFG)["employer"]["last"], day(30))
        # The latest day you name, whichever was logged last.
        store.log_outreach(self.conn, job, on=day(12))
        store.log_outreach(self.conn, job, on=day(20))
        self.assertEqual(self.view()["Nimbus"]["last"], day(12))
        # A line that names no day is the day it was logged.
        for detail in (None, "Wrote to Dana"):
            with self.subTest(detail):
                self.conn.execute("DELETE FROM events WHERE kind = ?", (store.REACHED_OUT,))
                self.conn.execute("INSERT INTO events (job_id, ts, kind, detail) VALUES (?, ?, ?, ?)", (job, local_noon(day(3)), store.REACHED_OUT, detail))
                self.assertEqual(self.view()["Nimbus"]["last"], day(3))


class Theirs(Companies):
    def test_rejected_but_encouraged_closes_the_job_and_marks_the_company(self):
        job = self.sent("Nimbus", "1", "interviewing", interview_at=local_noon(date.today() - timedelta(days=3)))
        self.act(job, action="heard_back", kind="rejected", encouraged=True, note="The recruiter said to keep applying")
        found, row = self.view()["Nimbus"], self.job(job)
        self.assertEqual((row["status"], row["encouraged"], row["they_want"]), ("rejected", True, True))
        self.assertEqual([(s["kind"], s["note"], s["day"], s["job_id"]) for s in found["signs"]],
                         [("encouraged", "The recruiter said to keep applying", date.today().isoformat(), job)])
        self.assertEqual((found["they_want"], found["interviews"], found["sent"]), (True, 1, 1))

    def test_a_plain_rejection_says_nothing_of_interest(self):
        job = self.sent("Nimbus", "1")
        self.act(job, action="heard_back", kind="rejected")
        self.assertEqual((self.view()["Nimbus"]["they_want"], self.job(job)["encouraged"]), (False, False))

    def test_only_a_rejection_can_be_encouraged(self):
        job = self.sent("Nimbus", "1")
        for body in ({"kind": "offer", "encouraged": True}, {"kind": "rejected", "encouraged": "yes"}):
            with self.subTest(body), self.assertRaises(ValueError):
                self.act(job, action="heard_back", **body)
        self.assertEqual(self.job(job)["status"], "applied")

    def test_undo_takes_the_encouragement_back_with_the_rejection_and_nothing_else(self):
        job = self.sent("Nimbus", "1")
        companies.act(self.conn, {"action": "sign", "company": "Nimbus", "kind": "recruiter", "job": job})
        self.act(job, action="heard_back", kind="rejected", encouraged=True)
        companies.act(self.conn, {"action": "sign", "company": "Nimbus", "kind": "invited", "job": job})
        tracking.undo(self.conn, job)
        self.assertEqual(self.job(job)["status"], "applied")
        self.assertEqual(sorted(s["kind"] for s in self.view()["Nimbus"]["signs"]), ["invited", "recruiter"])

    def test_undo_takes_it_back_when_the_rejection_was_logged_first(self):
        job = self.sent("Nimbus", "1")
        self.act(job, action="heard_back", kind="rejected")
        self.act(job, action="heard_back", kind="rejected", encouraged=True)
        sign = self.view()["Nimbus"]["signs"][0]["id"]
        tracking.undo(self.conn, job)
        self.assertFalse(self.view()["Nimbus"]["they_want"])
        with self.assertRaisesRegex(ValueError, "undone"):
            companies.act(self.conn, {"action": "restore_sign", "id": sign})

    def test_a_later_plain_rejection_isnt_an_encouraging_one(self):
        job = self.sent("Nimbus", "1")
        self.act(job, action="heard_back", kind="rejected", encouraged=True)
        self.act(job, action="reopen")
        self.act(job, action="heard_back", kind="rejected")
        self.assertEqual((self.job(job)["encouraged"], self.view()["Nimbus"]["they_want"]), (False, True))

    def test_a_long_name_from_a_board_can_be_encouraged_too(self):
        job = self.sent("Nimbus " * 60, "1")
        self.act(job, action="heard_back", kind="rejected", encouraged=True)
        self.assertTrue(self.job(job)["encouraged"])

    def test_triage_hears_that_they_asked_for_more(self):
        self.act(self.sent("Nimbus", "1"), action="heard_back", kind="rejected", encouraged=True)
        self.act(self.sent("Orbital", "2"), action="heard_back", kind="rejected")
        said = outcomes.prompt_section(outcomes.history(self.conn, support.WORKSPACE, date.today()))
        self.assertEqual(said.count("asked for another application"), 1)

    def test_pressed_twice_it_is_logged_once(self):
        job = self.sent("Nimbus", "1")
        for _ in range(2):
            self.act(job, action="heard_back", kind="rejected", encouraged=True)
        self.assertEqual(len(self.view()["Nimbus"]["signs"]), 1)

    def test_the_same_sign_logged_again_is_one_sign(self):
        said = {"action": "sign", "company": "Nimbus", "kind": "recruiter", "note": "Dana called"}
        self.assertEqual(companies.act(self.conn, said)["id"], companies.act(self.conn, {**said, "company": "Nimbus, Inc."})["id"])
        companies.act(self.conn, {**said, "note": "Dana called back"})
        self.assertEqual(len(self.view()["Nimbus"]["signs"]), 2)

    def test_a_sign_can_be_logged_at_any_time_and_taken_off_and_put_back(self):
        self.add(company="Nimbus", source_id="1")
        day = (date.today() - timedelta(days=4)).isoformat()
        sign = companies.act(self.conn, {"action": "sign", "company": "nimbus inc", "kind": "recruiter", "day": day, "note": " Dana called "})["id"]
        self.assertEqual([(s["day"], s["note"], s["label"]) for s in self.view()["Nimbus"]["signs"]],
                         [(day, "Dana called", companies.SIGNS["recruiter"])])
        companies.act(self.conn, {"action": "remove_sign", "id": sign})
        self.assertFalse(self.view()["Nimbus"]["they_want"])
        companies.act(self.conn, {"action": "restore_sign", "id": sign})
        self.assertTrue(self.view()["Nimbus"]["they_want"])

    def test_a_company_with_no_posting_here_is_kept_while_either_of_you_is_interested(self):
        sign = companies.act(self.conn, {"action": "sign", "company": "Nimbus", "kind": "recruiter"})["id"]
        companies.act(self.conn, {"action": "you", "company": "Orbital", "value": True})
        self.assertEqual(set(self.view()), {"Nimbus", "Orbital"})
        companies.act(self.conn, {"action": "remove_sign", "id": sign})
        companies.act(self.conn, {"action": "you", "company": "Orbital", "value": None})
        self.assertEqual(self.view(), {})

    def test_what_cant_be_logged_is_refused(self):
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        for body in ({"action": "sign", "company": "", "kind": "recruiter"}, {"action": "sign", "company": " ., ", "kind": "recruiter"},
                     {"action": "sign", "company": "Nimbus", "kind": "psychic"}, {"action": "sign", "company": "Nimbus", "kind": ["x"]},
                     {"action": "sign", "company": "Nimbus", "kind": "recruiter", "day": tomorrow},
                     {"action": "sign", "company": "Nimbus", "kind": "recruiter", "day": "soon"},
                     {"action": "sign", "company": "Nimbus", "kind": "recruiter", "note": "x" * 2001},
                     {"action": "sign", "company": "Nimbus", "kind": "recruiter", "job": 999},
                     {"action": "you", "company": "Nimbus", "value": "yes"},
                     {"action": "you", "company": 7, "value": True}, {"action": "remove_sign", "id": 999}, {"action": "remove_sign", "id": True},
                     {"action": "elope", "company": "Nimbus"}):
            with self.subTest(body), self.assertRaises(ValueError):
                companies.act(self.conn, body)
        self.assertEqual(self.view(), {})


class Told(Companies):
    """What the interest changes elsewhere: priority, and the warnings an encouraging employer makes wrong."""

    def read(self, job: int) -> dict:
        row = dict(store.get_job(self.conn, job))
        return signals.read(row, CFG, signals.context(self.conn, CFG, date.today()), None)

    def test_an_employer_that_wants_you_back_costs_nothing_for_having_said_no(self):
        self.sent("Nimbus", "1", "rejected")
        again = self.add(company="Nimbus, Inc.", source_id="2")
        before = self.read(again)
        self.assertTrue(before["turned_down"])
        companies.act(self.conn, {"action": "sign", "company": "Nimbus", "kind": "encouraged"})
        after = self.read(again)
        self.assertFalse(after["turned_down"])
        self.assertEqual(after["signal_points"] - before["signal_points"], 10 + companies.INTEREST_POINTS)
        self.assertIn(f"Interested in you +{companies.INTEREST_POINTS}", after["signal_reasons"])

    def test_a_tick_adds_the_same_and_applying_often_adds_nothing(self):
        for n in range(3):
            self.sent("Abc", f"a{n}")
        often, ticked = self.add(company="Abc", source_id="new"), self.add(company="Hij", source_id="h")
        companies.act(self.conn, {"action": "you", "company": "Hij", "value": True})
        self.assertEqual([reason for reason in self.read(often)["signal_reasons"] if "nterested" in reason], [])
        self.assertIn(f"You're interested in them +{companies.INTEREST_POINTS}", self.read(ticked)["signal_reasons"])

    def test_interest_points_can_be_changed_and_must_be_a_number(self):
        job = self.add(company="Hij", source_id="h")
        companies.act(self.conn, {"action": "you", "company": "Hij", "value": True})
        cfg = {**CFG, "freshness": {**CFG["freshness"], "interest_points": 0}}
        found = signals.read(dict(store.get_job(self.conn, job)), cfg, signals.context(self.conn, cfg, date.today()), None)
        self.assertEqual([reason for reason in found["signal_reasons"] if "nterested" in reason], [])
        wrong = {**CFG, "freshness": {**CFG["freshness"], "interest_points": "ten"}}
        self.assertTrue(any("interest_points" in said for said in store.config_problems(wrong)))

    def test_the_limit_on_applications_doesnt_warn_where_they_asked_for_more(self):
        for n in range(3):
            self.sent("Nimbus", str(n))
        again = self.add(company="Nimbus", source_id="new")
        self.assertTrue(self.job(again)["over_limit"])
        companies.act(self.conn, {"action": "sign", "company": "Nimbus", "kind": "invited"})
        self.assertFalse(self.job(again)["over_limit"])


    def test_a_sign_doesnt_answer_for_a_rejection_after_it(self):
        old = (date.today() - timedelta(days=60)).isoformat()
        companies.act(self.conn, {"action": "sign", "company": "Nimbus", "kind": "recruiter", "day": old})
        self.sent("Nimbus", "1", "rejected")
        self.assertTrue(self.read(self.add(company="Nimbus", source_id="new"))["turned_down"])

    def test_a_sign_from_years_ago_is_kept_but_says_nothing_about_now(self):
        for n in range(3):
            self.sent("Nimbus", str(n))
        new = self.add(company="Nimbus", source_id="new")
        for days, now in ((companies.SIGN_LASTS + 1, False), (companies.SIGN_LASTS - 1, True)):
            with self.subTest(days=days):
                companies.act(self.conn, {"action": "sign", "company": "Nimbus", "kind": "recruiter",
                                          "day": (date.today() - timedelta(days=days)).isoformat()})
                row = self.job(new)
                self.assertEqual((self.view()["Nimbus"]["they_want"], row["they_want"], row["over_limit"]), (True, now, not now))
                self.assertEqual(any("Interested in you" in said for said in self.read(new)["signal_reasons"]), now)


class WhatsThere(Companies):
    def test_every_job_is_counted_once_where_it_stands(self):
        new = self.add(company="Nimbus", source_id="1")
        self.add(company="Nimbus", source_id="2", posting_closed_at=store.now())
        self.add(company="Nimbus", source_id="3", status="passed")
        self.sent("Nimbus", "4", "rejected")
        self.sent("Nimbus", "5")
        self.add(company="Nimbus", source_id="6", status="shortlisted")
        found = self.view()["Nimbus"]
        self.assertEqual([found[key] for key in ("jobs", "new", "unseen", "in_play", "sent")], [6, 1, 1, 2, 2])
        self.act(new, action="seen")
        self.assertEqual((self.view()["Nimbus"]["new"], self.view()["Nimbus"]["unseen"]), (1, 0))

    def test_whether_its_board_is_watched_is_said(self):
        self.add(company="Nimbus", source_id="1")
        self.assertFalse(self.view()["Nimbus"]["watched"])
        rows = companies.view(self.conn, [], [{"source_key": "greenhouse:nimbus", "company": "Nimbus Inc"},
                                              {"source_key": "inbox:imap", "company": "Email replies"}], [])
        self.assertEqual(rows, [])
        jobs = server.build_state(self.conn, CFG)["jobs"]
        self.assertTrue(companies.view(self.conn, jobs, [{"source_key": "greenhouse:nimbus", "company": "Nimbus Inc"}], [])[0]["watched"])
        by_hand = companies.view(self.conn, jobs, [], [{"name": "NIMBUS", "url": "https://nimbus.example/jobs"}])[0]
        self.assertEqual((by_hand["watched"], by_hand["by_hand"]), (False, "https://nimbus.example/jobs"))

    def test_a_name_is_one_company_however_its_written_and_never_two(self):
        same = [("Acme, Inc.", "ACME"), ("Nestlé", "Nestle"), ("Société Générale", "Societe Generale"), ("Straße AG", "Strasse AG"),
                ("AT&T", "at&t corp"), ("Ａｃｍｅ", "Acme"), ("The Co", "the co."),
                # A suffix at the end, whatever follows it there, and one that no name has as a word of its own.
                ("Contoso Co., Ltd.", "Contoso"), ("Contoso Company, LLC", "Contoso Co"), ("Contoso, Inc. (US)", "Contoso (US)"),
                ("Contoso Co. (Remote)", "Contoso Company, Remote"), ("Contoso Inc. USA", "Contoso USA"), ("Contoso & Co.", "Contoso & Company"),
                ("Contoso Corp. of America", "Contoso Corporation of America"), ("Contoso Co. of Ohio", "Contoso Company of Ohio"),
                # A dash with a space each side is read as a comma is.
                ("Procter & Gamble Co. - US", "Procter & Gamble - US"), ("Contoso Company – Parks", "Contoso, Parks"),
                ("Contoso Inc. — Ternbase", "Contoso — Ternbase"), ("Contoso - Tern", "Contoso-Tern"),
                # A country of the employer's own after it.
                ("Ford Motor Co. Canada", "Ford Motor Canada"), ("Ford Motor Company Canada, Ltd.", "Ford Motor Canada"),
                ("Contoso Co. USA (Remote)", "Contoso USA (Remote)"), ("Contoso & Company Germany", "Contoso Germany"),
                # A plus or a hash that joins two words, or leads one, says nothing.
                ("Quill + Tern", "Quill & Tern"), ("Quill+Tern", "Quill-Tern"), ("#1 Tern", "1 Tern"), ("C＋＋ Labs", "C++ Labs")]
        apart = [("株式会社青空", "Яндекс"), ("北京科技 Group", "上海集团 Group"), ("Éclair", "Clair Inc"), ("Zoë Labs", "Zo Labs"),
                 ("ガス Tech", "カス Tech"), ("काम Labs", "कम Labs"), ("Acme Robotics", "Acme"),
                 ("Co-Star Group", "Star Group"), ("The Company Store", "The Store"), ("Inc Magazine", "Magazine Inc"), ("Tern Co-op", "Tern Op"),
                 ("Star Company Group", "Star Group"), ("Company Canada", "Canada"), ("Tern Co Canada Parks", "Tern Canada Parks"),
                 ("C++ Inc", "C# LLC"), ("C++ Inc", "C Inc"), ("C# LLC", "C LLC"), ("Tern+", "Tern")]
        for one, other in same:
            with self.subTest(same=(one, other)):
                self.assertEqual(outcomes.company_key(one), outcomes.company_key(other))
        for one, other in apart:
            with self.subTest(apart=(one, other)):
                self.assertNotEqual(outcomes.company_key(one), outcomes.company_key(other))
        self.assertEqual(outcomes.company_key(" ., "), "")

    def test_a_name_of_symbols_alone_is_a_company_too(self):
        """It has no key to match on, so its jobs were under no company, not even All (#742)."""
        dots, dashes = self.sent("...", "1"), self.add(company="- -", source_id="2")
        found = self.view()
        self.assertEqual({name: (c["jobs"], c["sent"]) for name, c in found.items()}, {"...": (1, 1), "- -": (1, 0)})
        self.assertEqual([self.job(dots)["company_key"], self.job(dashes)["company_key"]], [found["..."]["key"], found["- -"]["key"]])
        self.assertEqual((self.job(dots)["they_want"], self.job(dots)["over_limit"]), (False, False))

    def test_every_way_its_postings_write_a_name_is_kept_for_the_search(self):
        for n, name in enumerate(("Nimbus", "Nimbus", "Nimbus, Inc.")):
            self.add(company=name, source_id=str(n))
        self.assertEqual(self.view()["Nimbus"]["also"], ["Nimbus, Inc."])

    def test_the_last_contact_is_something_that_passed_between_you(self):
        ago = lambda days: (date.today() - timedelta(days=days)).isoformat()
        job = self.sent("Nimbus", "1", "ghosted", days=90)
        self.conn.execute("UPDATE jobs SET closed_out_at = ? WHERE id = ?", (store.now(), job))
        self.assertEqual(self.view()["Nimbus"]["last"], ago(90))  # Giving up on them isn't hearing from them.
        self.conn.execute("INSERT INTO rounds (job_id, at, kind, created_at) VALUES (?, ?, 'phone', ?), (?, ?, 'phone', ?)",
                          (job, f"{ago(40)}T10:00", store.now(), job, f"{ago(-5)}T10:00", store.now()))
        self.assertEqual(self.view()["Nimbus"]["last"], ago(40))  # Not a round still to come.
        store.log_event(self.conn, job, store.REACHED_OUT, "Wrote to Dana")
        self.assertEqual((self.view()["Nimbus"]["last"], server.job_detail(self.conn, job, CFG)["employer"]["last"]), (ago(0), ago(0)))

    def test_a_corrected_name_takes_its_interest_along(self):
        job = self.add(company="Nimbuss", source_id="1", source_key="manual")
        companies.act(self.conn, {"action": "sign", "company": "Nimbuss", "kind": "recruiter", "job": job})
        companies.act(self.conn, {"action": "you", "company": "Nimbuss", "value": True})
        tracking.edit(self.conn, job, {"company": "Nimbus"}, CFG)
        found = self.view()
        self.assertEqual(list(found), ["Nimbus"])
        self.assertEqual((found["Nimbus"]["they_want"], found["Nimbus"]["you_said"]), (True, True))

    def test_a_corrected_name_leaves_it_where_other_jobs_have_the_old_one(self):
        job = self.add(company="Nimbus", source_id="1", source_key="manual")
        self.add(company="Nimbus", source_id="2")
        companies.act(self.conn, {"action": "sign", "company": "Nimbus", "kind": "recruiter"})
        tracking.edit(self.conn, job, {"company": "Orbital"}, CFG)
        self.assertEqual({name: c["they_want"] for name, c in self.view().items()}, {"Nimbus": True, "Orbital": False})

    def test_a_corrected_name_takes_the_jobs_own_signs_along(self):
        job = self.sent("Nimbus", "1", source_key="manual")
        self.sent("Nimbus", "2")
        self.act(job, action="heard_back", kind="rejected", encouraged=True)
        companies.act(self.conn, {"action": "sign", "company": "Nimbus", "kind": "recruiter"})
        tracking.edit(self.conn, job, {"company": "Orbital"}, CFG)
        self.assertEqual({name: [s["kind"] for s in c["signs"]] for name, c in self.view().items()},
                         {"Nimbus": ["recruiter"], "Orbital": ["encouraged"]})

    def test_removing_a_job_keeps_the_sign_it_was_logged_on(self):
        job = self.add(company="Nimbus", source_id="1", source_key="manual")
        companies.act(self.conn, {"action": "sign", "company": "Nimbus", "kind": "recruiter", "job": job})
        tracking.remove(self.conn, job)
        self.assertEqual([s["job_id"] for s in self.view()["Nimbus"]["signs"]], [None])

    def test_the_jobs_panel_has_its_company(self):
        job = self.sent("Nimbus", "1")
        companies.act(self.conn, {"action": "sign", "company": "Nimbus", "kind": "recruiter"})
        found = server.job_detail(self.conn, job, CFG)["employer"]
        self.assertEqual((found["key"], found["sent"], found["they_want"], found["you_want"], found["jobs"]), ("nimbus", 1, True, False, 1))


class OnThePage(Browser):
    """The Companies view, and what a job's panel says and asks of its company."""

    def setUp(self):
        super().setUp()
        when = local_noon(date.today() - timedelta(days=20))
        self.live = self.add(company="Nimbus", source_id="1", title="Platform Lead", status="interviewing", applied_at=when, interview_at=when)
        self.new = self.add(company="Nimbus", source_id="2", title="Data Lead")
        self.old = self.add(company="Nimbus", source_id="3", title="Old Role", status="passed", closed_out_at=when)
        for n in range(3):
            self.add(company="Abc", source_id=f"a{n}", title=f"Role {n}", status="rejected", applied_at=when, closed_out_at=when)
        self.add(company="Klm", source_id="k", title="Nothing yet")
        self.conn.commit()

    def rows(self, page) -> list[str]:
        return page.locator(".company-row .company-name").all_inner_texts()

    def test_rejected_but_encouraged_from_the_panel_puts_it_under_interested_in_you(self):
        def look(page, dialogs):
            self.drawer(page, self.live, "Overview")
            page.click("#drawer details.more > summary")
            before = page.evaluate("stateDrawn")
            page.click("#drawer .more-menu button:text-is('Rejected, but encouraged')")
            page.wait_for_selector("#drawer .company-signs li")
            said = page.inner_text("#drawer .company-interest")
            # The panel is drawn again before the rest of the page, whose list is read next.
            page.wait_for_function("(before) => stateDrawn > before", arg=before)
            page.click("#drawer button:text-is('Close')")
            page.evaluate("location.hash = '#companies'")
            page.wait_for_selector("#view-companies:not([hidden]) .company-detail")
            return said, page.locator(".company-lens [aria-pressed=true]").inner_text(), self.rows(page), page.inner_text(".company-detail")
        said, lens, rows, detail = self.page(look)
        self.assertIn("Encouraged you to keep applying", said)
        self.assertIn("Interested in you", lens)
        self.assertEqual(rows, ["Nimbus"])
        for part in ("Data Lead", "Platform Lead", "Rejected, but encouraged"):
            self.assertIn(part, detail)
        self.assertNotIn("Old Role", detail)  # Folded away until asked for.

    def test_the_tick_on_a_job_is_its_companys(self):
        def look(page, dialogs):
            self.drawer(page, self.new, "Overview")
            page.check("#drawer .company-interest input[type=checkbox]")
            page.wait_for_function("() => state.companies.some((c) => c.name === 'Nimbus' && c.you_said === true)")
            page.click("#drawer button:text-is('Close')")
            page.evaluate("location.hash = '#companies'")
            page.wait_for_selector(".company-detail")
            page.click(".company-lens [data-lens=you]")
            return self.rows(page)
        self.assertEqual(sorted(self.page(look)), ["Abc", "Nimbus"])

    def test_the_list_narrows_by_name_and_by_how_many_were_sent(self):
        def look(page, dialogs):
            page.evaluate("location.hash = '#companies'")
            page.wait_for_selector(".company-detail")
            page.click(".company-lens button:has-text('All')")
            found = [self.rows(page)]
            page.fill("#company-search", "klm")
            found.append(self.rows(page))
            page.fill("#company-search", "")
            page.select_option("#company-sent", "3")
            found.append(self.rows(page))
            return found
        self.assertEqual(self.page(look), [["Abc", "Nimbus", "Klm"], ["Klm"], ["Abc"]])

    def test_the_address_opens_a_company_and_a_company_can_be_added(self):
        def look(page, dialogs):
            page.evaluate("location.hash = '#companies/abc'")
            page.reload()
            page.wait_for_selector(".company-detail")
            named = page.inner_text(".company-detail h3")
            page.click("#company-add")
            page.fill("#company-add-form input[type=text]", "<b>Orbital</b>")
            page.check("#company-add-form input[value=you]")
            page.click("#company-add-form button[type=submit]")
            page.wait_for_selector(".company-detail h3:has-text('Orbital')")
            return named, page.inner_text(".company-detail h3"), page.evaluate("location.hash")
        self.assertEqual(self.page(look), ("Abc", "<b>Orbital</b>", "#companies/b-orbital-b"))

    def test_a_sign_is_logged_removed_and_put_back_on_the_companys_page(self):
        def look(page, dialogs):
            page.evaluate("location.hash = '#companies/klm'")
            page.wait_for_selector(".company-detail h3:text-is('Klm')")
            page.click(".company-detail .company-interest summary")
            page.fill(".company-detail [aria-label='Note on the sign']", "<i>Dana</i> called")
            page.evaluate("renderCompanies()")  # As the page's own look at the server does, which keeps what's typed.
            page.click(".company-detail .company-interest button:text-is('Add')")
            page.wait_for_selector(".company-detail .company-signs li")
            said = [page.inner_text(".company-detail .company-signs li strong"), page.inner_text(".company-detail .company-note")]
            page.click(".company-detail .company-signs button:has-text('Remove')")
            page.wait_for_selector(".company-detail .company-signs", state="detached")
            page.click("#toast button")
            page.wait_for_selector(".company-detail .company-signs li")
            return said, page.inner_text(".company-detail h3"), page.evaluate("drafts.size")
        self.assertEqual(self.page(look), ([companies.SIGNS["recruiter"], "<i>Dana</i> called"], "Klm", 0))

    def test_unticking_takes_it_off_the_list_and_leaves_its_page_up(self):
        def look(page, dialogs):
            page.evaluate("location.hash = '#companies'")
            page.wait_for_selector(".company-detail h3:text-is('Abc')")  # Three applications, so it's ticked already.
            why = page.inner_text(".company-detail .company-why")
            page.uncheck(".company-detail .company-tick input")
            page.wait_for_function("() => state.companies.some((c) => c.name === 'Abc' && c.you_said === false)")
            return why, self.rows(page), page.inner_text(".company-detail h3")
        why, rows, shown = self.page(look)
        self.assertIn("3 applications", why)
        self.assertEqual((rows, shown), ([], "Abc"))

    def test_the_company_on_show_stays_while_the_list_moves_under_it(self):
        for name in ("Abc", "Klm"):
            companies.act(self.conn, {"action": "you", "company": name, "value": True})
            for n in range(3):
                self.add(company=name, source_id=f"{name}-new-{n}", title=f"New {n}")
        self.conn.commit()

        def look(page, dialogs):
            page.evaluate("location.hash = '#companies'")
            page.wait_for_selector(".company-detail")
            page.select_option("#company-sort", "new")
            shown = page.inner_text(".company-detail h3")
            page.click(".company-detail .company-job.unseen button")
            page.wait_for_selector("#drawer:not([hidden])")
            page.wait_for_function("() => document.querySelectorAll('.company-detail .company-job.unseen').length === 2")
            return shown, page.inner_text(".company-detail h3")
        shown, still = self.page(look)
        self.assertEqual(shown, still)

    def test_a_company_with_nothing_left_stays_on_show_until_you_leave_it(self):
        companies.act(self.conn, {"action": "sign", "company": "Orbital", "kind": "recruiter"})
        companies.act(self.conn, {"action": "sign", "company": "Nimbus", "kind": "recruiter"})
        self.conn.commit()

        def look(page, dialogs):
            page.evaluate("location.hash = '#companies/orbital'")
            page.wait_for_selector(".company-detail h3:text-is('Orbital')")
            page.focus(".company-detail .company-signs button")
            page.keyboard.press("Enter")
            page.wait_for_function("() => !state.companies.some((c) => c.name === 'Orbital')")
            page.wait_for_timeout(200)
            left = page.inner_text(".company-detail h3"), page.is_checked(".company-tick input")
            page.click("#toast button")
            page.wait_for_function("() => state.companies.some((c) => c.name === 'Orbital')")
            page.wait_for_timeout(200)
            back = page.inner_text(".company-detail h3"), page.locator(".company-detail .company-signs li").count()
            page.click(".company-row:has-text('Nimbus')")
            return left, back, page.inner_text(".company-detail h3")
        self.assertEqual(self.page(look), (("Orbital", False), ("Orbital", 1), "Nimbus"))

    def test_a_reload_opens_a_list_that_has_the_company(self):
        def look(page, dialogs):
            page.evaluate("location.hash = '#companies/klm'")
            page.reload()
            page.wait_for_function("() => !keptAt && document.querySelector('.company-detail h3')?.textContent === 'Klm'")
            return page.locator(".company-row[aria-current] .company-name").all_inner_texts(), page.title()
        rows, title = self.page(look)
        self.assertEqual(rows, ["Klm"])
        self.assertIn("Klm", title)

    def test_a_search_that_finds_none_here_says_where_there_are_some(self):
        def look(page, dialogs):
            page.evaluate("location.hash = '#companies'")
            page.wait_for_selector(".company-detail")
            page.fill("#company-search", "klm")
            page.click("#company-list button:has-text('1 under All')")
            return self.rows(page), page.input_value("#company-search")
        self.assertEqual(self.page(look), (["Klm"], "klm"))

    def test_back_goes_to_the_company_you_had_open_before_then_out(self):
        def look(page, dialogs):
            shown = "(name) => { const at = document.querySelector('#view-companies:not([hidden]) .company-detail h3'); return at && at.textContent === name; }"
            page.evaluate("location.hash = '#prospects'")
            page.evaluate("location.hash = '#companies/klm'")
            page.wait_for_function(shown, arg="Klm")
            page.click(".company-lens button:has-text('All')")
            for name in ("Abc", "Nimbus"):
                page.click(f"#company-list .company-row:has-text('{name}')")
                page.wait_for_function(shown, arg=name)
            page.click("#company-list .company-row:has-text('Nimbus')")  # Pressed again, it's no step of its own.
            page.evaluate("companyGo('klm')")
            page.wait_for_function(shown, arg="Klm")
            seen = []
            for name in ("Nimbus", "Abc", "Klm"):
                page.go_back()
                page.wait_for_function(shown, arg=name)
                seen.append(page.evaluate("location.hash"))
            page.go_back()
            page.wait_for_selector("#view-prospects:not([hidden]), #view-radar:not([hidden])")
            page.go_forward()
            page.wait_for_function(shown, arg="Klm")
            return seen
        self.assertEqual(self.page(look), ["#companies/nimbus", "#companies/abc", "#companies/klm"])

    def test_back_from_a_job_goes_to_the_company_it_was_opened_from(self):
        """The job's address took the place of its company's, so Back went to the company before that one (#742)."""
        for title, source_id in (("Fitter", "k1"), ("Welder", "k2")):
            self.add(company="Klm", source_id=source_id, title=title)
        self.conn.commit()

        def look(page, dialogs):
            shown = "(name) => { const at = document.querySelector('#view-companies:not([hidden]) .company-detail h3'); return !openJobId && at && at.textContent === name; }"
            page.evaluate("location.hash = '#prospects'")
            page.evaluate("location.hash = '#companies/abc'")
            page.wait_for_function(shown, arg="Abc")
            page.click(".company-lens button:has-text('All')")
            page.click("#company-list .company-row:has-text('Klm')")
            page.wait_for_function(shown, arg="Klm")

            def job(name):
                page.click(f".company-detail .company-job button:text-is('{name}')")
                page.wait_for_function("(name) => openJobId && document.querySelector('#drawer h2').textContent.includes(name)", arg=name)
            job("Fitter")
            page.go_back()
            page.wait_for_function(shown, arg="Klm")
            seen = [page.evaluate("location.hash"), page.is_hidden("#drawer")]
            page.go_forward()
            page.wait_for_function("() => openJobId !== null")
            page.go_back()
            page.wait_for_function(shown, arg="Klm")
            # Closed instead, however many were opened, and one Back is still one company back.
            for name in ("Fitter", "Welder"):
                job(name)
                page.keyboard.press("Escape")
                page.wait_for_function(shown, arg="Klm")
            seen.append(page.evaluate("location.hash"))
            page.go_back()
            page.wait_for_function(shown, arg="Abc")
            page.go_forward()
            page.wait_for_function(shown, arg="Klm")
            page.go_back()
            page.wait_for_function(shown, arg="Abc")
            page.go_back()
            page.wait_for_selector("#view-radar:not([hidden])")
            return seen
        self.assertEqual(self.page(look), ["#companies/klm", True, "#companies/klm"])

    def watched(self, name: str, *urls: str):
        """What Companies to watch opens with from `name`'s page, whose postings are at `urls`, and what it asked to save."""
        for n, url in enumerate(urls):
            self.add(company=name, source_id=f"w{n}", title=f"Watched {n}", url=url)
        self.conn.commit()

        def look(page, dialogs):
            page.evaluate("(name) => { location.hash = `#companies/${name.toLowerCase()}`; }", name)
            page.click(".company-detail button:text-is('Companies to watch')")
            page.wait_for_selector("#profile-view input[aria-label=\"The company's name\"]")
            shown = page.input_value("#profile-view input[aria-label=\"The company's name\"]")
            told = page.inner_text("#profile-view section[aria-label='Add a company']")
            address = page.input_value("#profile-view section[aria-label='Add a company'] input >> nth=0")
            before = page.evaluate("Boolean(profilePending)")
            page.evaluate("location.hash = '#todo'")  # Nothing you typed is there to lose, so nothing is asked.
            return shown, told, address, before, list(dialogs)
        return self.page(look)

    def test_companies_to_watch_opens_on_the_company_you_came_from(self):
        shown, told, address, pending, asked = self.watched("Quillmesh", "https://www.linkedin.com/jobs/view/1", "https://boards.greenhouse.io/quillmesh/jobs/4001")
        self.assertEqual((shown, address), ("Quillmesh", "https://boards.greenhouse.io/quillmesh/jobs/4001"))
        self.assertIn("Greenhouse", told)
        self.assertEqual((pending, asked), (False, []))

    def test_with_no_board_among_its_postings_it_has_the_name_and_asks_for_the_address(self):
        shown, told, address, pending, asked = self.watched("Quillmesh", "https://www.linkedin.com/jobs/view/1", "https://jobs.example.com/2")
        self.assertEqual((shown, address), ("Quillmesh", ""))
        self.assertIn("Paste the address of Quillmesh's job board", told)
        self.assertEqual((pending, asked), (False, []))

    def test_on_a_phone_an_address_brings_the_company_into_view(self):
        def look(page, dialogs):
            page.evaluate("location.hash = '#companies/klm'")
            page.wait_for_selector(".company-detail h3:text-is('Klm')")
            page.wait_for_timeout(300)
            return page.evaluate("""() => { const at = document.querySelector('.company-detail h3').getBoundingClientRect();
                const over = document.elementFromPoint(at.left + 5, at.top + 5);
                return at.top >= 0 && at.bottom < innerHeight && over === document.querySelector('.company-detail h3'); }""")
        self.assertTrue(self.page(look, width=390, height=600))

    def test_a_redraw_keeps_the_keyboard_and_the_lists_place(self):
        for n in range(40):
            self.add(company=f"Firm {n:02}", source_id=f"f{n}")
        self.conn.commit()

        def look(page, dialogs):
            page.evaluate("location.hash = '#companies'")
            page.wait_for_selector(".company-detail")
            page.click(".company-lens [data-lens=all]")
            page.locator(".company-row", has_text="Firm 30").focus()
            page.keyboard.press("Enter")
            at = page.evaluate("document.querySelector('.company-rows').scrollTop")
            page.evaluate("look()")
            page.wait_for_timeout(300)
            return at, page.evaluate("[document.querySelector('.company-rows').scrollTop, document.activeElement.dataset.key]")
        at, (after, focused) = self.page(look)
        self.assertGreater(at, 0)
        self.assertEqual((after, focused), (at, "firm 30"))

    def test_a_sign_is_added_once_and_what_you_type_since_waits(self):
        def look(page, dialogs):
            page.evaluate("location.hash = '#companies/abc'")
            page.wait_for_selector(".company-detail h3:text-is('Abc')")
            page.click(".company-detail .add-sign summary")
            page.evaluate("window.asked = 0; const send = api; api = async (path, body) => { if (path !== '/api/company') return send(path, body); asked += 1; "
                          "await new Promise((go) => { window.go = go; }); return send(path, body); }; null")
            note, add = ".company-detail .add-sign input[aria-label='Note on the sign']", ".company-detail .add-sign button:text-is('Add')"
            page.fill(note, "First call")
            page.click(add)
            page.wait_for_function("() => window.go")
            page.evaluate("renderCompanies()")  # As a refresh does.
            off = page.locator(add).is_disabled()
            page.locator(add).evaluate("(el) => { el.disabled = false; el.click(); }")
            page.fill(note, "Second call")
            page.evaluate("go()")
            page.wait_for_selector(".company-signs li:has-text('First call')")
            page.wait_for_function("(at) => !document.querySelector(at).closest('.stack').querySelector('button').disabled", arg=note)
            return off, page.evaluate("asked"), page.input_value(note), page.locator(".company-signs li").count()
        self.assertEqual(self.page(look), (True, 1, "Second call", 1))

    def test_a_company_typed_while_another_is_added_waits(self):
        def look(page, dialogs):
            page.evaluate("location.hash = '#companies'")
            page.click("#company-add")
            page.check("#company-add-form input[value=them]")
            name, note = "#company-add-form input[aria-label=\"The company's name\"]", "#company-add-form input[aria-label='Note on the sign']"
            page.evaluate("const send = api; api = async (path, body) => { if (path === '/api/company') await new Promise((go) => { window.go = go; }); return send(path, body); }; null")
            page.fill(name, "Contoso")
            page.fill(note, "Met at a fair")
            page.click("#company-add-form button:text-is('Add')")
            page.wait_for_function("() => window.go")
            page.fill(name, "Quillmesh")
            page.evaluate("go()")
            page.wait_for_selector("#toast:has-text('Added Contoso')")
            return page.input_value(name), page.input_value(note), [c for c in page.evaluate("state.companies.map((c) => c.name)") if c in ("Contoso", "Quillmesh")]
        self.assertEqual(self.page(look), ("Quillmesh", "", ["Contoso"]))

    def test_your_word_can_be_given_taken_back_and_confirmed(self):
        def look(page, dialogs):
            said = "(name) => state.companies.find((c) => c.name === name).you_said"
            settled = "([name, want]) => state.companies.find((c) => c.name === name).you_said === want && !document.querySelector('.company-tick input').disabled"
            page.evaluate("location.hash = '#companies/klm'")
            page.wait_for_selector(".company-detail h3:text-is('Klm')")
            page.check(".company-detail .company-tick input")
            page.wait_for_function(settled, arg=["Klm", True])
            page.uncheck(".company-detail .company-tick input")
            page.wait_for_function(settled, arg=["Klm", None])
            found = [page.evaluate(said, "Klm")]
            page.evaluate("location.hash = '#companies/abc'")
            page.wait_for_selector(".company-detail h3:text-is('Abc')")
            page.click(".company-detail .company-why button")  # Ticked by the count: yes, really.
            page.wait_for_function(settled, arg=["Abc", True])
            return found, page.evaluate(said, "Abc")
        self.assertEqual(self.page(look), ([None], True))

    def test_a_tick_beside_an_open_panel_keeps_its_edit_form(self):
        def look(page, dialogs):
            self.drawer(page, self.new, "Overview")
            page.click("#drawer details.more > summary")
            page.click("#drawer .more-menu button:text-is('Edit')")
            page.fill("#drawer .edit-form input >> nth=0", "Half typed")
            page.click("#drawer .company-tick input")
            page.wait_for_function("() => state.companies.some((c) => c.name === 'Nimbus' && c.you_said === true)")
            page.wait_for_timeout(300)
            return page.input_value("#drawer .edit-form input >> nth=0")
        self.assertEqual(self.page(look), "Half typed")

    def test_what_youve_begun_can_be_cancelled_and_holds_a_restart_until_then(self):
        def look(page, dialogs):
            page.evaluate("location.hash = '#companies/klm'")
            page.wait_for_selector(".company-detail h3:text-is('Klm')")
            sizes = []
            page.click(".company-detail .company-interest summary")
            page.fill(".company-detail [aria-label='Note on the sign']", "Dana")
            sizes.append(page.evaluate("drafts.size"))
            page.click(".company-detail .company-interest button:text-is('Cancel')")
            sizes.append(page.evaluate("drafts.size"))
            page.click("#company-add")
            page.fill("#company-add-form input[type=text]", "Orbital")
            sizes.append(page.evaluate("drafts.size"))
            page.click("#company-add-form button:text-is('Cancel')")
            sizes.append(page.evaluate("drafts.size"))
            return sizes
        self.assertEqual(self.page(look), [1, 0, 1, 0])

    def test_closed_finds_an_encouraging_rejection_by_its_words(self):
        self.sentback = self.add(company="Orbital", source_id="o", status="rejected", applied_at=store.now(), closed_out_at=store.now())
        companies.act(self.conn, {"action": "sign", "company": "Orbital", "kind": "encouraged", "job": self.sentback})
        self.conn.commit()

        def look(page, dialogs):
            page.evaluate("location.hash = '#archive'")
            page.fill("#archive-search", "encouraged")
            return page.locator("#archive tbody tr").all_inner_texts()
        rows = self.page(look)
        self.assertEqual(len(rows), 1)
        self.assertIn("Orbital", rows[0])

    def test_closed_filters_by_an_encouraging_rejection(self):
        """Its search found them, and its filter didn't have them (#742). One is still among the rejected."""
        encouraging, _plain = (self.add(company=company, source_id=company, status="rejected", applied_at=store.now(), closed_out_at=store.now())
                               for company in ("Pemberton Rail", "Alder Robotics"))
        companies.act(self.conn, {"action": "sign", "company": "Pemberton Rail", "kind": "encouraged", "job": encouraging})
        self.conn.commit()

        def look(page, dialogs):
            page.evaluate("location.hash = '#archive'")
            found = {}
            for label in ("Rejected", "Rejected, but encouraged", "Withdrew"):
                page.select_option("#archive-outcome", label=label, timeout=2000)
                found[label] = sorted(page.locator("#archive tbody tr[data-id] td:nth-child(2)").all_inner_texts())
            return found
        self.assertEqual(self.page(look), {"Rejected": ["Abc", "Abc", "Abc", "Alder Robotics", "Pemberton Rail"],
                                           "Rejected, but encouraged": ["Pemberton Rail"], "Withdrew": []})

    def test_a_company_of_symbols_opens_and_offers_nothing_it_cant_keep(self):
        self.add(company="...", source_id="dots", status="applied", applied_at=store.now())
        self.conn.commit()

        def look(page, dialogs):
            page.evaluate("location.hash = '#companies'")
            page.click("#company-lens button[data-lens=all]")
            page.click("#company-list .company-row:has-text('...')")
            page.wait_for_selector("#company-page h3:text-is('...')")
            return page.locator("#company-page .company-job").count(), page.locator("#company-page .company-interest").count()
        self.assertEqual(self.page(look), (1, 0))

    def test_the_stage_pages_offer_it_too(self):
        sent = self.add(company="Orbital", source_id="o", status="applied", applied_at=local_noon(date.today() - timedelta(days=2)))
        self.conn.commit()

        def look(page, dialogs):
            page.evaluate("location.hash = '#pipeline/interviewing'")
            page.click("#stage-page button:text-is('Rejected, but encouraged')")
            page.evaluate("window.prompt = () => 'Dana said so'")
            page.evaluate("location.hash = '#pipeline/waiting'")
            page.click("#stage-page button:text-is('Update status')")
            page.click("#stage-page button:text-is('Rejected, but encouraged')")
            page.wait_for_function("() => (state.companies.find((c) => c.name === 'Orbital') || {}).they_want")
            page.click("#toast button:text-is('Undo')")
            page.wait_for_function("() => !(state.companies.find((c) => c.name === 'Orbital') || {}).they_want")
            page.click("#stage-page button:text-is('Rejected, but encouraged')")
            page.wait_for_function("() => (state.companies.find((c) => c.name === 'Orbital') || {}).they_want")
            return dialogs
        dialogs = self.page(look)
        self.assertIn("asked you to keep applying", dialogs[0])
        # Interviewing asks first, and was told no.
        self.assertEqual([store.get_job(self.conn, job)["status"] for job in (self.live, sent)], ["interviewing", "rejected"])
        self.assertEqual(companies.encouraged(self.conn), {sent})
        self.assertEqual([s["note"] for s in companies.said(self.conn)["orbital"]["signs"]], ["Dana said so"])


if __name__ == "__main__":
    unittest.main()
