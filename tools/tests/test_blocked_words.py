"""Blocked words: each term the assay blocks as "not in your sources" is logged when it's blocked, and the Profile tab
gathers them across drafts so each can be approved or left blocked."""
import json
import unittest.mock as mock
from contextlib import closing

import support
from support import CFG, ClaudeRun

from pyrite import blocked, checks, pipeline, profile, server, steps, store
from pyrite.sections import blocked as blocked_section

INVENTED = "- Ran Kubernetes clusters on Zephyrine controllers."


class Logged(ClaudeRun):
    """The assay's verdict names the terms it blocked, and finishing a draft logs them, so a retry can't hide them."""

    def write(self, extra: str) -> None:
        resume = self.draft.replace("- Cut motion-controller boot time from 42 s to 9 s.",
                                    f"- Cut motion-controller boot time from 42 s to 9 s.\n{extra}")
        (self.folder / "resume.md").write_text(resume, encoding="utf-8")

    def test_the_report_names_each_blocked_term_once(self):
        self.write(INVENTED)
        report = checks.check_application(self.folder, CFG, "Acme", "Staff Firmware Engineer", "A posting.")
        self.assertFalse(report["ok"])
        self.assertEqual(report["blocked_terms"], ["Kubernetes", "Zephyrine"])

    def test_a_clean_draft_names_none(self):
        report = checks.check_application(self.folder, CFG, "Acme", "Staff Firmware Engineer", "A posting.")
        self.assertEqual(report.get("blocked_terms", []), [])

    def test_a_letters_terms_only_warn_so_they_are_not_blocked(self):
        (self.folder / "cover-letter.md").write_text(support.LETTER.replace("Dear", "Dear Kubernetes", 1), encoding="utf-8")
        report = checks.check_application(self.folder, CFG, "Acme", "Staff Firmware Engineer", "A posting.")
        self.assertNotIn("Kubernetes", report.get("blocked_terms", []))

    def test_checking_the_same_draft_again_logs_nothing_new(self):
        self.write(INVENTED)
        pipeline.finish_job(self.conn, CFG, self.job)
        pipeline.finish_job(self.conn, CFG, self.job)
        count = self.conn.execute("SELECT COUNT(*) FROM events WHERE kind = ?", (blocked.EVENT,)).fetchone()[0]
        self.assertEqual(count, 1)

    def test_each_finish_logs_an_event_even_when_the_next_check_overwrites_the_result(self):
        self.write(INVENTED)
        pipeline.finish_job(self.conn, CFG, self.job)
        self.write("- Ran Kubernetes clusters.")
        pipeline.finish_job(self.conn, CFG, self.job)
        (self.folder / "resume.md").write_text(self.draft, encoding="utf-8")
        self.assertTrue(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
        logged = [row["detail"] for row in self.conn.execute(
            "SELECT detail FROM events WHERE job_id = ? AND kind = ? ORDER BY id", (self.job, blocked.EVENT))]
        self.assertEqual(logged, ["Kubernetes, Zephyrine", "Kubernetes"])
        self.assertEqual(json.loads(store.get_job(self.conn, self.job)["check_result"]).get("blocked_terms", []), [])


class Inbox(ClaudeRun):
    """The terms gathered across drafts, a row a term, until it's approved, left blocked, or the sources gain it."""

    def setUp(self):
        super().setUp()
        self.other = self.add(company="Globex", title="Firmware Lead", source_id="2")
        for job, terms in ((self.job, "Kubernetes, Zephyrine"), (self.job, "Kubernetes"), (self.other, "kubernetes")):
            store.log_event(self.conn, job, blocked.EVENT, terms)
        self.conn.commit()

    def rows(self):
        return {row["term"]: row for row in blocked.inbox(self.conn, CFG)}

    def inbox(self):
        return blocked.inbox(self.conn, CFG)

    def test_terms_are_grouped_across_drafts_case_aside_most_drafts_first(self):
        rows = self.inbox()
        self.assertEqual([row["term"] for row in rows], ["Kubernetes", "Zephyrine"])
        self.assertEqual(rows[0]["times"], 3)
        self.assertEqual([(job["id"], job["company"]) for job in rows[0]["jobs"]], [(self.other, "Globex"), (self.job, "Acme")])
        self.assertEqual(rows[1]["times"], 1)
        self.assertTrue(rows[0]["last"])

    def test_a_term_the_sources_now_hold_leaves_the_inbox(self):
        with open(self.root / "profile" / "approved-terms.txt", "a", encoding="utf-8") as terms:
            terms.write("\nKubernetes\n")
        self.assertEqual(list(self.rows()), ["Zephyrine"])

    def test_leave_it_blocked_hides_it_until_asked_again(self):
        blocked.leave(self.conn, "kubernetes")
        self.assertEqual(list(self.rows()), ["Zephyrine"])
        self.assertEqual(blocked.left(self.conn), ["kubernetes"])
        blocked.ask_again(self.conn, "Kubernetes")
        self.assertIn("Kubernetes", self.rows())
        with self.assertRaises(ValueError):
            blocked.leave(self.conn, "")

    def test_a_term_blocked_again_after_it_was_left_stays_hidden(self):
        blocked.leave(self.conn, "Zephyrine")
        store.log_event(self.conn, self.other, blocked.EVENT, "Zephyrine")
        self.assertNotIn("Zephyrine", self.rows())

    def test_event_names_reads_well_on_the_timeline(self):
        from pyrite import words

        self.assertEqual(words.event_name(blocked.EVENT), "The assay blocked terms")


class Section(support.ProfileSection):
    """The Profile tab's Blocked words section: It's true of me approves the term, with a code, as Skills and terms does."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(store, "DB_PATH", self.root / "data" / "pyrite.db")
        patcher.start()
        self.addCleanup(patcher.stop)
        with closing(store.connect()) as conn:
            job = conn.execute("INSERT INTO jobs (source_key, source_id, company, title, first_seen, last_seen, status, "
                               "status_changed_at) VALUES ('k', '1', 'Acme', 'Lead', 'x', 'x', 'new', 'x')").lastrowid
            store.log_event(conn, job, blocked.EVENT, "Kubernetes")
            conn.commit()
        self.load()

    def test_the_section_reads_without_waiting_on_a_writer_and_with_no_database(self):
        with closing(store.connect()) as writer:
            writer.execute("BEGIN IMMEDIATE")  # A run writing, as the daily run may be.
            writer.execute("UPDATE meta SET value = value")
            self.load()
            self.assertEqual([row["term"] for row in self.view["blocked_terms"]], ["Kubernetes"])
            writer.rollback()
        missing = self.root / "data" / "none.db"
        with mock.patch.object(store, "DB_PATH", missing):
            self.assertIsNone(store.reader())
            self.assertEqual(blocked_section._read(support.CFG), ([], []))
            self.assertFalse(missing.exists(), "reading makes no database")
            self.load()
            self.assertEqual(self.view["blocked_terms"], [])
            self.assertEqual({row["postings"] for row in self.view["coverage"]["tracks"]}, {0})

    def test_the_view_lists_the_inbox(self):
        self.assertEqual([row["term"] for row in self.view["blocked_terms"]], ["Kubernetes"])

    def test_its_true_of_me_appends_the_term_and_needs_a_code(self):
        result = self.draft("blocked", {"approve": ["Kubernetes"]})
        self.assertTrue(support.lf(result, "terms").endswith("Kubernetes\n"))
        self.assertEqual(result["code"], ["approve “Kubernetes” for every draft"])
        self.save(result)
        self.assertEqual(self.view["blocked_terms"], [])

    def test_only_a_term_in_the_inbox_can_be_approved_here(self):
        with self.assertRaises(ValueError):
            self.draft("blocked", {"approve": ["Rust"]})

    def test_leave_it_blocked_from_the_dashboard(self):
        page = server._blocked_term({"term": "Kubernetes", "action": "leave"})
        self.assertEqual((page["blocked_terms"], page["blocked_left"]), ([], ["kubernetes"]))
        server._blocked_term({"term": "Kubernetes", "action": "ask_again"})
        self.assertEqual([row["term"] for row in steps.view()["blocked_terms"]], ["Kubernetes"])
        with self.assertRaises(ValueError):
            server._blocked_term({"term": "Kubernetes", "action": "shout"})

    def test_the_section_is_listed_after_skills(self):
        ids = [step["id"] for step in profile.STEPS]
        self.assertEqual(ids[ids.index("skills") + 1], "blocked")


if __name__ == "__main__":
    import unittest

    unittest.main()
