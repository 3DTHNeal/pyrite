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
        self.assertTrue(self.job(ticked)["you_want"])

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

    def test_pressed_twice_it_is_logged_once(self):
        job = self.sent("Nimbus", "1")
        for _ in range(2):
            self.act(job, action="heard_back", kind="rejected", encouraged=True)
        self.assertEqual(len(self.view()["Nimbus"]["signs"]), 1)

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
                     {"action": "sign", "company": "N" * 201, "kind": "recruiter"}, {"action": "you", "company": "Nimbus", "value": "yes"},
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

    def test_names_in_another_script_arent_one_company(self):
        self.assertNotEqual(outcomes.company_key("株式会社青空"), outcomes.company_key("Яндекс"))
        self.assertEqual(outcomes.company_key("Acme, Inc."), outcomes.company_key("ACME"))
        self.assertEqual(outcomes.company_key(" ., "), "")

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
            page.click("#drawer .more-menu button:text-is('Rejected, but encouraged')")
            page.wait_for_selector("#drawer .company-signs li")
            said = page.inner_text("#drawer .company-interest")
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

    def test_the_stage_pages_offer_it_too(self):
        sent = self.add(company="Orbital", source_id="o", status="applied", applied_at=local_noon(date.today() - timedelta(days=2)))
        self.conn.commit()

        def look(page, dialogs):
            page.evaluate("location.hash = '#pipeline/interviewing'")
            page.click("#stage-page button:text-is('Rejected, but encouraged')")
            page.evaluate("location.hash = '#pipeline/waiting'")
            page.click("#stage-page button:text-is('Update status')")
            page.click("#stage-page button:text-is('Rejected, but encouraged')")
            page.wait_for_function("() => (state.companies.find((c) => c.name === 'Orbital') || {}).they_want")
            return dialogs
        dialogs = self.page(look)
        self.assertIn("asked you to keep applying", dialogs[0])
        # Interviewing asks first, and was told no.
        self.assertEqual([store.get_job(self.conn, job)["status"] for job in (self.live, sent)], ["interviewing", "rejected"])
        self.assertEqual(companies.encouraged(self.conn), {sent})


if __name__ == "__main__":
    unittest.main()
