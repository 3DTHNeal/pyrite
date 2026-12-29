"""Postings left out for what they say, as no opening, a scam or too late: kept with their text, listed on Sources with the
sentence that did it, judged again by today's rules, and kept as a prospect with Keep it (#775)."""
import dataclasses
import json
import unittest
import unittest.mock as mock
from datetime import date, timedelta

from support import ClaudeRun, OnThePage, assert_linear, settled

from pyrite import deadline, discover, quality, server, sources, store, tracking, util
from test_coming_back import DAY, HOME, SETTINGS, TEXT, TITLE, Boards

LIGHT = {**SETTINGS, "watch": {"greenhouse": {"acme": "Acme"}}}
POOL = f"{TEXT}. While we don't have an open position at the moment, we're growing our network. Come and say hello."
SCAM = f"{TEXT}. Interviews are conducted over Telegram. Bring a pen."
GONE = date.today() - timedelta(days=3)
LATE = f"{TEXT}. Applications close {GONE:%B %d, %Y}. We answer every one."


class Sentences(unittest.TestCase):
    def test_the_sentence_that_did_it_and_no_more(self):
        self.assertEqual(quality.sentence("not_open", POOL), "While we don't have an open position at the moment, we're growing our network.")
        self.assertEqual(quality.sentence("scam", SCAM), "Interviews are conducted over Telegram.")
        self.assertEqual(deadline.sentence(LATE, date.today()), f"Applications close {GONE:%B %d, %Y}.")
        self.assertEqual(quality.sentence("not_open", TEXT), "")
        self.assertEqual(deadline.sentence(TEXT, date.today()), "")

    def test_each_shape_of_a_sentence(self):
        for text, said in (
                ("interviews are held over Telegram", "interviews are held over Telegram"),
                ("About us\n\n • Interviews are held over Telegram\nBenefits", "Interviews are held over Telegram"),
                ("We're 4.5 stars! Interviews are\u00a0 held\tover Telegram? Yes.", "Interviews are held over Telegram?"),
                ("“Hello.” Interviews are held over Telegram, he said. Bye.", "Interviews are held over Telegram, he said.")):
            with self.subTest(text):
                at = text.lower().index("interviews")
                self.assertEqual(util.sentence_at(text, at, text.index("Telegram") + 8), said)

    def test_a_long_one_is_cut_at_a_word(self):
        said = util.sentence_at(f"{'firmware ' * 90}interviews over Telegram {'robots ' * 90}", 810, 834)
        self.assertRegex(said, r"^…firmware .*interviews over Telegram.* robots…$")
        self.assertLess(len(said), 400)

    def test_a_long_posting_is_quoted_quickly(self):
        # Every line a cue for a date, and no full stop anywhere.
        assert_linear(self, lambda n: deadline.sentence("applications close January 5, 2024 " * n, date.today()), 400)


class LeftOut(Boards):
    """What a board check keeps of them, and what it makes of them later."""

    def kept(self):
        return [dict(row) for row in self.conn.execute("SELECT * FROM rejected WHERE reason IN ('not_open', 'scam', 'expired') ORDER BY source_id")]

    def older(self, *found, **kw):
        """A check by an older version, which left a posting with a scam's tells out."""
        rule = quality.rejection
        with mock.patch.object(quality, "rejection", lambda title, text: rule(title, text) or ("scam" if quality.scam_signs(text, True) else "")):
            return self.check(*found, **kw)

    def listed(self, cfg=SETTINGS):
        return discover.left_out_for_wording(self.conn, cfg)

    def keep(self, sid="1", cfg=SETTINGS, board="lever"):
        answer = discover.keep_anyway(self.conn, cfg, f"{board}:acme", sid)
        self.conn.commit()
        return answer

    def test_each_keeps_its_text_its_first_day_and_the_sentence(self):
        found = [dataclasses.replace(self.posting(sid, text=text), comp="$150,000", posted_at="2026-12-01")
                 for sid, text in (("1", POOL), ("2", SCAM), ("3", LATE))]
        self.older(*found, self.posting("4", location="Oslo, Norway"))
        first = self.kept()
        self.assertEqual([(row["reason"], row["sentence"]) for row in first],
                         [("not_open", quality.sentence("not_open", POOL)), ("scam", "Interviews are conducted over Telegram."),
                          ("expired", f"Applications close {GONE:%B %d, %Y}.")])
        self.assertEqual([(row["description"], row["url"], row["comp"], row["posted_at"]) for row in first],
                         [(posting.description, posting.url, "$150,000", "2026-12-01") for posting in found])
        for _ in range(2):  # Judged again every time, and read again with --fresh.
            self.clock.advance(DAY)
            self.older(*found, fresh=True)
        self.assertEqual([row["first_seen"] for row in self.kept()], [row["ts"] for row in first])
        self.assertEqual(self.conn.execute("SELECT description, sentence FROM rejected WHERE source_id = 'other'").fetchall()[0][:], (None, None))

    def test_a_changed_rule_judges_them_again_and_asks_the_board_for_nothing(self):
        light = self.posting(text="", board="greenhouse")
        whole = self.posting(text=POOL, board="greenhouse")
        with mock.patch.object(sources, "greenhouse_detail", return_value=whole) as detail:
            self.check(light, cfg=LIGHT, board="greenhouse")
            first = self.kept()[0]["first_seen"]
            self.clock.advance(DAY)
            self.assertEqual(self.check(light, cfg=LIGHT, board="greenhouse")["new"], 0)
            self.clock.advance(DAY)
            with mock.patch.object(quality, "rejection", return_value=""):
                self.assertEqual(self.check(light, cfg=LIGHT, board="greenhouse")["new"], 1)
        self.assertEqual(detail.call_count, 1)
        self.assertEqual((self.kept(), self.job()["description"], self.job()["first_seen"]), ([], POOL, first))

    def test_one_no_longer_listed_stays_out(self):
        self.check(self.posting(text=POOL))
        with mock.patch.object(quality, "rejection", return_value=""):
            self.assertEqual(self.check()["new"], 0)
        self.assertEqual(len(self.kept()), 1)

    def test_a_later_closing_date_on_the_board_brings_it_back(self):
        self.check(self.posting(text=LATE))
        self.clock.advance(DAY)
        later = LATE.replace(f"{GONE:%B %d, %Y}", f"{date.today() + timedelta(days=30):%B %d, %Y}")
        self.assertEqual(self.check(self.posting(text=later))["new"], 1)
        self.assertEqual(self.job()["description"], later)

    def test_they_go_once_no_board_has_listed_them_for_90_days(self):
        self.check(self.posting("1", text=POOL), self.posting("2", text=POOL, title="Senior Controls Engineer"))
        self.clock.advance(80 * DAY)
        self.check(self.posting("2", text=POOL, title="Senior Controls Engineer"))
        self.assertEqual([row["source_id"] for row in self.kept()], ["1", "2"])
        self.clock.advance(11 * DAY)
        self.check(self.posting("2", text=POOL, title="Senior Controls Engineer"))
        self.assertEqual([row["source_id"] for row in self.kept()], ["2"])

    def test_one_from_before_its_text_was_kept_is_listed_once_it_has_been_read(self):
        self.conn.execute("INSERT INTO rejected (source_key, source_id, reason, ts, company, title, location, workplace) "
                          "VALUES ('lever:acme', '1', 'not_open', '2026-12-01T00:00:00+00:00', 'Acme', ?, ?, '')", (TITLE, HOME))
        self.assertEqual(self.listed(), [])
        self.check(self.posting(text=POOL))
        self.assertEqual([(entry["first"], entry["sentence"]) for entry in self.listed()],
                         [("2026-12-01T00:00:00+00:00", quality.sentence("not_open", POOL))])

    def test_kept_it_is_scored_as_any_other_and_no_rule_takes_it_again(self):
        plain = discover.scoring.evaluate(TITLE, HOME, "", SCAM, SETTINGS, "Acme")
        for sid, text in (("1", POOL), ("2", SCAM), ("3", LATE)):
            with self.subTest(sid):
                self.conn.executescript("DELETE FROM rejected; DELETE FROM events; DELETE FROM listings; DELETE FROM jobs")
                posting = self.posting(sid, text=text)
                self.older(posting)
                reason, first = self.kept()[0]["reason"], self.kept()[0]["first_seen"]
                self.clock.advance(DAY)
                number = self.keep(sid)
                self.assertEqual((number["already"], self.listed()), (False, []))
                job = self.job(number["id"])
                self.assertEqual((job["status"], job["kept_anyway"], job["left_out"], job["first_seen"], job["description"]),
                                 ("new", reason, None, first, text))
                self.assertEqual((job["score"], job["track"]), (plain.score, plain.track))
                for again in (lambda posting=posting: self.check(posting), lambda: discover.rescore(self.conn, SETTINGS),
                              lambda: discover.settle_expired(self.conn, cfg=SETTINGS)):
                    again()
                    self.assertEqual((self.job(number["id"])["status"], self.kept()), ("new", []))
                self.assertEqual(discover.rescore(self.conn, SETTINGS)["held"], 0)

    def test_a_scam_kept_keeps_its_mark(self):
        self.older(self.posting(text=SCAM))
        number = self.keep()["id"]
        state = server.build_state(self.conn, SETTINGS)
        self.assertEqual(next(job for job in state["jobs"] if job["id"] == number)["scam_signs"], ["Wants you to talk over a chat app"])
        self.assertIn("Possible scam", [order["kind"] for order in state["orders"] if order["job_id"] == number])

    def test_one_left_out_as_a_scam_before_comes_in_marked_at_the_next_check(self):
        first = dataclasses.replace(self.posting(text=SCAM), posted_at="2026-12-01")
        gone = self.posting("2", text=SCAM, title="Senior Controls Engineer")
        self.older(first, gone)
        self.assertEqual([entry["reason"] for entry in self.listed()], ["scam", "scam"])
        self.clock.advance(DAY)
        stats = self.check(first)
        self.assertEqual((stats["new"], self.listed()), (1, []))  # Nor does Sources still list the one its board has taken down.
        job = self.job()
        self.assertEqual((job["status"], job["left_out"], discover.scam_signs(self.conn, job)), ("new", None, ["Wants you to talk over a chat app"]))
        self.clock.advance(DAY)
        self.assertEqual(self.check(first)["new"], 0)

    def test_so_does_a_prospect_an_older_rescore_left_out_but_none_you_passed_on(self):
        for left, status, back in (("scam", "new", 1), (None, "passed", 0)):
            with self.subTest(left_out=left):
                self.conn.executescript("DELETE FROM rejected; DELETE FROM events; DELETE FROM listings; DELETE FROM jobs")
                self.check(self.posting(text=SCAM))
                self.conn.execute("UPDATE jobs SET status = 'passed', left_out = ?", (left,))
                self.assertEqual((discover.rescore(self.conn, SETTINGS)["back"], self.job()["status"]), (back, status))

    def test_a_closing_date_you_set_still_passes_on_one_you_kept(self):
        self.check(self.posting(text=LATE))
        number = self.keep()["id"]
        self.conn.execute("UPDATE jobs SET closes_on = ? WHERE id = ?", (GONE.isoformat(), number))
        self.assertEqual(discover.settle_expired(self.conn, cfg=SETTINGS), [number])

    def test_undo_leaves_it_out_again_and_it_can_be_kept_again(self):
        for text in (POOL, LATE):
            with self.subTest(text[-20:]):
                self.conn.executescript("DELETE FROM rejected; DELETE FROM events; DELETE FROM listings; DELETE FROM jobs")
                self.check(self.posting(text=text))
                before = self.listed()
                number = self.keep()["id"]
                tracking.undo(self.conn, number)
                self.conn.commit()
                job = self.job(number)
                self.assertEqual((job["status"], job["kept_anyway"], job["left_out"]), ("passed", None, before[0]["reason"]))
                self.assertEqual([{**entry, "job": None} for entry in self.listed()], before)
                self.check(self.posting(text=text))
                discover.rescore(self.conn, SETTINGS)
                self.assertEqual(self.job(number)["left_out"], before[0]["reason"])
                self.assertEqual(self.keep(), {"id": number, "already": False})
                self.assertEqual(self.job(number)["status"], "new")

    def test_a_prospect_a_later_rule_left_out_is_listed_and_kept_too(self):
        self.check(self.posting())
        self.conn.execute("UPDATE jobs SET description = ?", (POOL,))
        discover.rescore(self.conn, SETTINGS)
        entry, = self.listed()
        self.assertEqual((entry["job"], entry["reason"], entry["sentence"]), (1, "not_open", quality.sentence("not_open", POOL)))
        self.assertEqual(self.keep(), {"id": 1, "already": False})
        discover.rescore(self.conn, SETTINGS)
        self.assertEqual(self.job()["status"], "new")

    def test_one_your_filters_would_not_take_now_stays_once_you_keep_it(self):
        self.check(self.posting(text=POOL))
        moved = {**SETTINGS, "location": {**SETTINGS["location"], "places": ["Denver, CO"], "local": [], "local_exact": [], "home": "",
                                          "accept_remote": False}}
        number = self.keep(cfg=moved)["id"]
        discover.rescore(self.conn, moved)
        self.assertEqual(self.job(number)["status"], "new")

    def test_a_job_you_have_already_is_said_to_be_one(self):
        self.check(self.posting("1", text=POOL))
        self.conn.execute("INSERT INTO jobs (source_key, source_id, dedupe_key, company, title, location, url, description, first_seen, last_seen, "
                          "status) VALUES ('ashby:acme', '9', ?, 'Acme, Inc.', ?, ?, '', ?, ?, ?, 'applied')",
                          (util.dedupe_key(TITLE, POOL), TITLE, HOME, POOL, store.now(), store.now()))
        self.assertEqual(self.keep(), {"id": 1, "already": True})
        self.assertEqual((self.job()["status"], self.job()["kept_anyway"], self.listed()), ("applied", None, []))

    def test_listed_again_under_another_number_it_is_the_job_you_kept(self):
        self.check(self.posting("1", text=POOL))
        number = self.keep()["id"]
        self.clock.advance(DAY)
        self.check(self.posting("2", text=POOL))
        self.assertEqual((self.job(number)["source_id"], self.job(number)["status"], self.kept()), ("2", "new", []))

    def test_one_that_went_meanwhile_says_so(self):
        with self.assertRaisesRegex(ValueError, "isn't among the ones left out any more"):
            self.keep("77")

    def test_a_title_that_names_no_job_has_no_sentence(self):
        self.check(self.posting(title=f"{TITLE}, General Application"))
        entry, = self.listed()
        self.assertEqual((entry["reason"], entry["sentence"]), ("not_open", ""))

    def test_the_page_is_sent_no_text_of_theirs_but_the_sentence(self):
        self.check(self.posting(text=f"{POOL} <img src=x>"))
        sent = json.dumps(server.build_state(self.conn, SETTINGS)["left_out_for_wording"])
        self.assertNotIn("Come and say hello", sent)


class OnSources(OnThePage, ClaudeRun):
    def left_out(self):
        for sid, title, reason, sentence in (("1", "Firmware Engineer", "not_open", "If there are no current openings, join <b>us</b>."),
                                             ("2", "Controls Engineer", "scam", "Interviews are held over Telegram.")):
            posting = sources.Posting("lever:contoso", sid, "Contoso", title, HOME, "", f"https://jobs.test/{sid}", f"{TEXT}. {sentence}")
            discover._leave_worded(self.conn, posting, "lever:contoso", store.now(), reason, sentence)

    def test_each_is_named_with_its_sentence_and_kept_and_undone_by_keyboard(self):
        self.left_out()

        def look(page, _dialogs):
            box = "#left-out-wording"
            page.wait_for_selector(f"{box} summary")
            folded = (page.inner_text(f"{box} summary"), page.is_visible(f"{box} ul"))
            page.focus(f"{box} summary")
            page.keyboard.press("Enter")
            lines = page.locator(f"{box} li > div").all_inner_texts()
            links = page.locator(f"{box} li a").evaluate_all("all => all.map((a) => a.href)")
            page.focus(f"{box} button[aria-label='Keep it: Firmware Engineer, Contoso']")
            page.keyboard.press("Enter")
            page.wait_for_selector("#toast:not([hidden])")
            settled(page)
            after = (page.inner_text(f"{box} summary"), page.inner_text("#toast span"), page.evaluate("document.activeElement.ariaLabel"))
            page.click("#toast button")
            page.wait_for_function("() => document.querySelector('#left-out-wording summary').textContent.endsWith('(2)')")
            settled(page)
            return folded, lines, links, after, page.locator(f"{box} li b").count()

        folded, lines, links, after, drawn = self.on_page(look, "#sources")
        self.assertEqual(folded, ("Left out for what the posting says (2)", False))
        self.assertEqual(sorted(lines), ["Controls Engineer, Contoso: reads as a scam. “Interviews are held over Telegram.”",
                                         "Firmware Engineer, Contoso: reads as no opening. “If there are no current openings, join <b>us</b>.”"])
        self.assertEqual((sorted(links), drawn), (["https://jobs.test/1", "https://jobs.test/2"], 0))
        self.assertEqual(after, ("Left out for what the posting says (1)", "Contoso: Firmware Engineer is now among your prospects.",
                                 "Keep it: Controls Engineer, Contoso"))

    def test_with_none_there_is_no_list(self):
        self.assertFalse(self.on_page(lambda page, _: page.is_visible("#left-out-wording"), "#sources"))


if __name__ == "__main__":
    unittest.main()
