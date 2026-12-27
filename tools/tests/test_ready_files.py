"""What the Ready to send desk hands you, and taking I applied back: the fill sheet for a Workday form, a download named
for its job when an employer has two drafts, and Undo on the job's panel for as long as the server takes it."""
import json
import re
import shutil
import threading
import unittest
import unittest.mock as mock
import urllib.request
from contextlib import closing
from datetime import UTC, datetime, timedelta
from http.server import ThreadingHTTPServer

import support

import test_announce
from pyrite import fill, interviews, pipeline, server, store, tracking

RESUME, LETTER = "Jordan_Ellis_Resume_Brightwater_Motion.docx", "Jordan_Ellis_Cover_Letter_Brightwater_Motion.pdf"
WORKDAY = "https://brightwater.wd1.myworkdayjobs.com/Careers/job/Madison/Engineer_R-1"


class OnTheDesk(test_announce.InTheBrowser):
    def setUp(self):
        super().setUp()
        paste = support.WORKSPACE / fill.PASTE_SHEET
        self.paste = paste
        self.addCleanup(paste.write_bytes, paste.read_bytes())
        (self.folder / RESUME).write_bytes(b"PK")
        patcher = mock.patch.object(server, "IS_EXAMPLE", False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def step(self, page):
        """The desk's step for the files, once the job's record is in."""
        page.wait_for_selector(".ready-steps")
        support.settled(page)
        return page.locator(".ready-steps > li").nth(1).inner_text()

    def test_a_workday_job_has_make_fill_sheet_itself_then_the_sheet(self):
        job = self.job(url=WORKDAY)
        (self.folder / "resume.md").write_text(support.RESUME, encoding="utf-8")
        self.assertTrue(pipeline.finish_job(self.conn, support.CFG, job)["ok"])
        self.conn.commit()

        def look(page):
            before = self.step(page)
            page.click(".ready-desk button:text-is('Make fill sheet')")
            page.wait_for_selector(".ready-desk a:text-is('Fill sheet'):focus")
            return before, self.step(page), page.locator(".ready-desk button:text-is('Make fill sheet')").count()
        before, after, left = self.browse(look, "#pipeline/ready")
        self.assertNotIn("panel has", before)
        self.assertIn("The fill sheet has Workday's form typed out", after)
        self.assertEqual(left, 0)
        self.assertTrue((self.folder / fill.SHEET).exists())

    def test_nothing_is_said_of_a_fill_sheet_that_cant_be_made(self):
        self.paste.unlink()
        self.job("ready", url=WORKDAY)
        (self.folder / "resume.md").write_text(support.RESUME, encoding="utf-8")
        self.assertNotIn("fill sheet", self.browse(self.step, "#pipeline/ready").lower())


class TwoDraftsForOneEmployer(support.Base):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(store, "DB_PATH", support.Path(self.tmp.name) / "t.db")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def drafted(self, title, status="ready"):
        rel = f"applications/two-{id(self)}-{title.lower().replace(' ', '-')}-{len(self.conn.execute('SELECT id FROM jobs').fetchall())}"
        folder = store.ROOT / rel
        folder.mkdir()
        self.addCleanup(shutil.rmtree, folder, True)
        for name in (RESUME, LETTER, "resume.md"):
            (folder / name).write_bytes(b"x")
        job = self.add(source_id=rel, company="Brightwater Motion", title=title, status=status, app_folder=rel)
        self.conn.commit()
        return job, rel

    def saved(self, rel, name=RESUME):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.httpd.server_address[1]}/files/{rel}/{name}") as res:
            said = res.headers["Content-Disposition"]
        plain, whole = re.fullmatch(r"inline; filename=\"(.*)\"; filename\*=UTF-8''(.*)", said).groups()
        self.assertEqual(plain, whole)
        return plain

    def test_each_is_saved_with_its_title_while_both_wait(self):
        _, one = self.drafted("Controls Engineer")
        self.assertEqual(self.saved(one), RESUME)
        other, two = self.drafted("Firmware Lead (Motion)")
        self.assertEqual(self.saved(one), "Jordan_Ellis_Resume_Brightwater_Motion_Controls_Engineer.docx")
        self.assertEqual(self.saved(two), "Jordan_Ellis_Resume_Brightwater_Motion_Firmware_Lead_Motion.docx")
        self.assertEqual(self.saved(two, LETTER), "Jordan_Ellis_Cover_Letter_Brightwater_Motion_Firmware_Lead_Motion.pdf")
        self.assertEqual(self.saved(two, "resume.md"), "resume.md")
        self.assertTrue((store.ROOT / two / RESUME).exists())
        self.conn.execute("UPDATE jobs SET status = 'passed' WHERE id = ?", (other,))
        self.conn.commit()
        self.assertEqual((self.saved(one), self.saved(two)), (RESUME, RESUME))

    def test_two_with_one_title_are_told_apart_by_number(self):
        (a, one), (b, two) = self.drafted("Controls Engineer"), self.drafted("Controls Engineer")
        self.assertEqual([self.saved(one), self.saved(two)],
                         [f"Jordan_Ellis_Resume_Brightwater_Motion_Controls_Engineer_{job}.docx" for job in (a, b)])

    def test_a_file_is_served_under_its_own_name_when_the_database_cant_be_read(self):
        _, one = self.drafted("Controls Engineer")
        self.drafted("Firmware Lead")
        with mock.patch.object(server, "connect", side_effect=store.Unusable("damaged")):
            self.assertEqual(self.saved(one), RESUME)


class UndoIApplied(test_announce.InTheBrowser):
    def offered(self, job):
        with closing(store.connect()) as conn:
            return server.job_detail(conn, job, self.cfg)["can_unsend"]

    def aged(self, job, minutes):
        kept = json.loads(store.get_job(self.conn, job)["undo"])
        kept["at"] = (datetime.now(UTC) - timedelta(minutes=minutes)).isoformat(timespec="seconds")
        self.conn.execute("UPDATE jobs SET undo = ? WHERE id = ?", (json.dumps(kept), job))
        self.conn.commit()

    def applied(self):
        job = self.drafted()
        server.apply_action(self.conn, job, {"action": "status", "status": "applied"}, self.cfg)
        self.conn.commit()
        return job

    def test_the_panel_offers_it_after_the_message_has_gone(self):
        job = self.applied()

        def look(page):
            self.open_panel(page, "Overview")
            page.click("#drawer .job-actions summary:text-is('More')")
            page.click("#drawer .more-menu button:text-is('Undo I applied')")
            page.wait_for_selector("#drawer .job-actions button:text-is('I applied')")
            page.wait_for_selector("#toast:not([hidden])")
            support.settled(page)
            return page.inner_text("#toast"), page.locator("#drawer button:text-is('Undo I applied')").count()
        said, left = self.browse(look, f"#job-{job}")
        self.assertEqual((said, left), (f"Undone: {support.LETTER_ROLE[0]}: {support.LETTER_ROLE[1]} isn't recorded as sent.", 0))
        self.assertEqual((store.get_job(self.conn, job)["status"], store.get_job(self.conn, job)["applied_at"]), ("ready", None))
        self.assertFalse((self.folder / store.SENT_FOLDER).exists())

    def test_a_refusal_names_only_a_button_the_job_has_and_the_panel_drops_it(self):
        job = self.applied()

        def look(page):
            self.open_panel(page, "Overview")
            page.click("#drawer .job-actions summary:text-is('More')")
            self.aged(job, tracking.UNDO_MINUTES + 1)
            page.click("#drawer .more-menu button:text-is('Undo I applied')")
            page.wait_for_selector("#refresh-error .callout")
            support.settled(page)
            return page.inner_text("#refresh-error p"), page.locator("#drawer button:text-is('Undo I applied')").count()
        self.assertEqual(self.browse(look, f"#job-{job}"), ("That was too long ago to undo.", 0))
        for status, names in (("applied", ""), ("responded", " Use Back a stage to move it."), ("offer", " Use Back a stage to move it."),
                              ("rejected", " Use Reopen to move it."), ("ghosted", " Use Reopen to move it."), ("ready", "")):
            with self.subTest(status):
                self.conn.execute("UPDATE jobs SET status = ?, undo = NULL WHERE id = ?", (status, job))
                with self.assertRaises(ValueError) as refused:
                    tracking.undo(self.conn, job)
                self.assertEqual(str(refused.exception), f"Nothing to undo on this job.{names}")

    def test_its_offered_only_while_the_server_takes_it(self):
        job = self.applied()
        self.assertTrue(self.offered(job))
        self.aged(job, tracking.UNDO_MINUTES + 1)
        self.assertFalse(self.offered(job))
        self.aged(job, 1)
        self.assertTrue(self.offered(job))
        interviews.add_person(self.conn, job, {"name": "Sam Lee"})
        self.conn.commit()
        self.assertFalse(self.offered(job))
        with self.assertRaisesRegex(ValueError, "can't be unsent"):
            tracking.undo(self.conn, job)

    def test_no_other_move_offers_it(self):
        job = self.applied()
        server.apply_action(self.conn, job, {"action": "status", "status": "ghosted"}, self.cfg)
        self.conn.commit()
        self.assertFalse(self.offered(job))
        other = self.add(source_id="other", status="ready")
        self.conn.commit()
        self.assertFalse(self.offered(other))


if __name__ == "__main__":
    unittest.main()
