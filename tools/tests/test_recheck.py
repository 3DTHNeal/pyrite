"""Ready drafts checked again on the server (#571): Check all, which finishes with the page closed, and lines added to
facts.md outside the dashboard, which check them by themselves."""
import os
import shutil
import time
import unittest
from pathlib import Path
from unittest import mock

from support import CFG, LETTER_ROLE, RESUME, WORKSPACE, Base

from pyrite import checks, claude_code, drafthold, notices, pipeline, recheck, server, store, tasks
from test_draft_marks import Browser

FACT = "- Hired 4 engineers; 2 promoted"


class Ready(Base):
    """Two ready drafts of the suite's workspace, passed against its facts.md."""

    def setUp(self):
        super().setUp()
        self.db = Path(self.tmp.name) / "t.db"
        self.facts = WORKSPACE / "profile" / "facts.md"
        self.was = self.facts.read_bytes()
        self.addCleanup(self.facts.write_bytes, self.was)
        for patcher in (mock.patch.object(store, "DB_PATH", self.db), mock.patch.object(pipeline, "_build", return_value=""),
                        mock.patch.object(claude_code, "spawn_worker"), mock.patch.object(notices, "_send")):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.spawned = claude_code.spawn_worker
        self.told = notices._send
        self.jobs = [self.draft("Quill Robotics"), self.draft("Halcyon Instruments")]

    def draft(self, company: str) -> int:
        folder = WORKSPACE / "applications" / f"recheck-{company.split()[0].lower()}-{id(self)}"
        folder.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, folder, True)
        (folder / "resume.md").write_text(RESUME, encoding="utf-8")
        (folder / "notes.md").write_text("Notes.\n", encoding="utf-8")
        job = self.add(status="shortlisted", source_id=company, company=company, title=LETTER_ROLE[1], description="A posting.",
                       app_folder=folder.relative_to(WORKSPACE).as_posix())
        self.conn.commit()
        self.assertTrue(pipeline.finish_job(self.conn, CFG, job)["ok"])
        return job

    def folder(self, job: int) -> Path:
        return WORKSPACE / store.get_job(self.conn, job)["app_folder"]

    def edit(self, old: str, new: str, minutes_ago: float = 5) -> None:
        """facts.md changed in a text editor, that long ago, with the line endings it had."""
        text = self.facts.read_bytes().decode()
        eol = "\r\n" if "\r\n" in text else "\n"
        old, new = (part.replace("\n", eol) for part in (old, new))
        self.assertIn(old, text)
        self.facts.write_bytes(text.replace(old, new, 1).encode())
        self.saved(minutes_ago)

    def saved(self, minutes_ago: float) -> None:
        then = time.time() - 60 * minutes_ago
        os.utime(self.facts, (then, then))

    def add_line(self, line: str = "- Ran the bench's weekly review", minutes_ago: float = 5) -> None:
        self.edit(FACT, f"{FACT}\n{line}", minutes_ago)

    def look(self) -> dict:
        """The dashboard's page asking for its state, and the worker it starts, if it does, run to its end."""
        server._state_now()
        for call in self.spawned.call_args_list:
            tasks.run(self.conn, CFG, call.args[1])
        self.spawned.reset_mock()
        return server._state_now()

    def statuses(self) -> list[str]:
        return [store.get_job(self.conn, job)["status"] for job in self.jobs]

    def changed(self) -> list[list[str]]:
        rows = [store.job_dict(store.get_job(self.conn, job)) for job in self.jobs]
        return [checks.sources_changed(CFG, row["check_result"]["checked_sources"]) for row in rows]


class AddedInAnEditor(Ready):
    def test_lines_added_outside_the_dashboard_check_the_ready_drafts_again(self):
        self.add_line()
        state = self.look()
        self.assertEqual(self.changed(), [[], []])
        self.assertEqual([order["kind"] for order in state["orders"] if order.get("job_id") in self.jobs], ["Send", "Send"])
        self.assertEqual(state["tasks"][tasks.CHECK]["detail"],
                         "You added to your fact bank, so your 2 ready drafts were checked again: both still pass.")

    def test_one_the_addition_blocks_is_named(self):
        self.edit("## Contact\n", "## Contact\n@ Chicago, IL · (555) 010-9999 · alex@example.com\n")
        state = self.look()
        self.assertEqual(self.statuses(), ["needs_fix", "needs_fix"])
        said = state["tasks"][tasks.CHECK]["detail"]
        self.assertIn("2 ready drafts were checked again", said)
        self.assertIn("Quill Robotics and Halcyon Instruments no longer pass, so they're under Blocked.", said)

    def test_any_other_edit_still_asks(self):
        for name, old, new in (("edited", FACT, "- Hired 5 engineers; 2 promoted"), ("removed", FACT + "\n", ""),
                               ("edited and added", FACT, "- Hired 5 engineers; 2 promoted\n- Ran the bench's weekly review")):
            with self.subTest(name):
                self.facts.write_bytes(self.was)
                self.edit(old, new)
                state = self.look()
                self.assertEqual(self.changed(), [[checks.FACTS_FILE]] * 2)
                self.assertNotIn(tasks.CHECK, state["tasks"])

    def test_it_waits_until_the_file_has_been_left_alone(self):
        # An editor that saves by itself writes half a line, which would be taken for the line you added.
        self.add_line(minutes_ago=0.1)
        self.look()
        self.assertEqual(self.changed(), [[checks.FACTS_FILE]] * 2)
        self.saved(minutes_ago=2)
        self.look()
        self.assertEqual(self.changed(), [[], []])

    def test_an_editors_byte_order_mark_and_line_ends_are_no_edit(self):
        text = self.was.decode().replace("\r\n", "\n").replace(FACT, f"{FACT}\n- Ran the bench's weekly review", 1)
        self.facts.write_bytes(b"\xef\xbb\xbf" + text.replace("\n", "\r\n").encode())
        self.saved(5)
        self.look()
        self.assertEqual(self.changed(), [[], []])

    def test_a_draft_changed_too_is_left_for_you(self):
        with open(self.folder(self.jobs[0]) / "resume.md", "a", encoding="utf-8") as resume:
            resume.write("\n")
        self.add_line()
        state = self.look()
        self.assertEqual(self.changed(), [[checks.FACTS_FILE], []])
        self.assertIn("your ready draft was checked again: it still passes.", state["tasks"][tasks.CHECK]["detail"])

    def test_with_every_draft_changed_too_nothing_starts(self):
        for job in self.jobs:
            with open(self.folder(job) / "resume.md", "a", encoding="utf-8") as resume:
                resume.write("\n")
        self.add_line()
        self.assertNotIn(tasks.CHECK, self.look()["tasks"])

    def test_a_pass_from_before_this_is_remembered_once_the_dashboard_sees_it(self):
        self.conn.execute("DELETE FROM meta WHERE key LIKE ?", (pipeline.FACTS_CHECKED + "%",))
        self.conn.commit()
        self.look()
        self.add_line()
        self.look()
        self.assertEqual(self.changed(), [[], []])

    def test_one_never_seen_asks_as_before(self):
        self.conn.execute("DELETE FROM meta WHERE key LIKE ?", (pipeline.FACTS_CHECKED + "%",))
        self.conn.commit()
        self.add_line()
        self.look()
        self.assertEqual(self.changed(), [[checks.FACTS_FILE]] * 2)

    def test_only_the_fact_banks_still_vouched_for_are_kept(self):
        for number in range(4):
            self.add_line(f"- Ran review {'abcd'[number]} of the bench")
            self.look()
        kept = self.conn.execute("SELECT key FROM meta WHERE key LIKE ?", (pipeline.FACTS_CHECKED + "%",)).fetchall()
        self.assertEqual(len(kept), 1)

    def test_a_check_that_fails_isnt_started_again_and_again(self):
        self.add_line()
        with mock.patch.object(checks, "check_application", side_effect=RuntimeError("no")):
            self.look()
        self.assertEqual(server._state_now()["tasks"][tasks.CHECK]["state"], "failed")
        self.spawned.assert_not_called()
        self.assertEqual(self.changed(), [[checks.FACTS_FILE]] * 2)

    def test_it_waits_for_a_run_that_writes_drafts(self):
        self.add_line()
        run = self.conn.execute("INSERT INTO tasks (kind, started_at, updated_at) VALUES (?, ?, ?)",
                                (tasks.CLAUDE, store.now(), store.now())).lastrowid
        self.conn.commit()
        self.look()
        self.assertEqual(self.changed(), [[checks.FACTS_FILE]] * 2)
        self.conn.execute("UPDATE tasks SET finished_at = ?, ok = 1 WHERE id = ?", (store.now(), run))
        self.conn.commit()
        self.look()
        self.assertEqual(self.changed(), [[], []])

    def test_trouble_with_it_never_costs_the_page_its_state(self):
        with mock.patch.object(recheck, "after_an_outside_edit", side_effect=RuntimeError("no")), \
                mock.patch.object(server.traceback, "print_exc") as said:
            self.assertTrue(server._state_now()["jobs"])
        said.assert_called_once()

    def test_the_demo_checks_nothing(self):
        self.add_line()
        with mock.patch.object(recheck, "IS_EXAMPLE", True):
            self.assertFalse(recheck.after_an_outside_edit(self.conn, CFG))
        self.spawned.assert_not_called()


class CheckAll(Ready):
    def start(self, ids) -> int:
        """Check all pressed. Returns the worker's run, which goes on whatever the page does."""
        self.spawned.reset_mock()
        recheck.start(self.conn, ids)
        self.spawned.assert_called_once()
        return self.spawned.call_args.args[1]

    def test_it_runs_in_a_worker_of_its_own_and_checks_every_draft(self):
        self.edit(FACT, "- Hired 5 engineers; 2 promoted")
        self.assertTrue(tasks.run(self.conn, CFG, self.start(self.jobs)))
        self.assertEqual(self.changed(), [[], []])
        self.assertEqual(tasks.latest(self.conn)[tasks.CHECK]["detail"], "2 drafts were checked again: both pass.")
        self.told.assert_not_called()  # You pressed it, and the page says how it went.

    def test_it_says_how_far_it_has_got(self):
        run, said = self.start(self.jobs), []
        finish = recheck.finish_job

        def seen(*args, **kwargs):
            said.append(tasks.latest(self.conn)[tasks.CHECK]["detail"])
            return finish(*args, **kwargs)
        with mock.patch.object(recheck, "finish_job", side_effect=seen):
            tasks.run(self.conn, CFG, run)
        self.assertEqual(said, ["Checking 1 of 2…", "Checking 2 of 2…"])

    def test_one_that_fails_is_named_and_the_rest_go_on(self):
        with open(self.folder(self.jobs[0]) / "resume.md", "a", encoding="utf-8") as resume:
            resume.write("\n- Shipped 99 boards on Kubernetes.\n")
        tasks.run(self.conn, CFG, self.start(self.jobs))
        self.assertEqual(self.statuses(), ["needs_fix", "ready"])
        self.assertEqual(tasks.latest(self.conn)[tasks.CHECK]["detail"],
                         "2 drafts were checked again: 1 passes. Quill Robotics doesn't pass, so it's under Blocked.")

    def test_one_being_rewritten_sent_or_gone_is_passed_over(self):
        self.conn.execute("UPDATE jobs SET status = 'applied', applied_at = ? WHERE id = ?", (store.now(), self.jobs[1]))
        self.conn.commit()
        before = store.get_job(self.conn, self.jobs[0])["check_result"]
        run = self.start([*self.jobs, 999])
        with drafthold.holding(self.conn, self.jobs[0], drafthold.REWRITE):
            self.assertTrue(tasks.run(self.conn, CFG, run))
        self.assertEqual(store.get_job(self.conn, self.jobs[0])["check_result"], before)
        self.assertEqual(tasks.latest(self.conn)[tasks.CHECK]["detail"],
                         "No draft was checked again. Quill Robotics is already being worked on.")

    def test_it_and_a_run_that_writes_drafts_take_turns(self):
        self.start(self.jobs)
        self.assertEqual(tasks.in_the_way(self.conn, tasks.CLAUDE), tasks.LABELS[tasks.CHECK])
        for kind in (tasks.CLAUDE, tasks.TAILOR, tasks.CHECK):
            with self.subTest(kind):
                self.assertIn("already going", tasks.refusal(self.conn, kind) or "")
        self.assertIsNone(tasks.refusal(self.conn, tasks.SWEEP))
        self.conn.execute("UPDATE tasks SET kind = ?", (tasks.TAILOR,))
        self.assertEqual(tasks.refusal(self.conn, tasks.CHECK), "A tailoring batch is already going. Check these again once it's done.")

    def test_only_drafts_numbers_are_taken(self):
        for ids in (None, [], "1", [True], ["1"], [0], [1] * 1001):
            with self.subTest(ids=str(ids)[:20]), self.assertRaises(ValueError):
                recheck.start(self.conn, ids)
        self.spawned.assert_not_called()

    def test_a_stopped_check_says_nothing_of_claude(self):
        run = self.start(self.jobs)
        with mock.patch.object(recheck, "finish_job", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            tasks.run(self.conn, CFG, run)
        found = tasks.latest(self.conn)[tasks.CHECK]
        self.assertTrue(found["stopped"])
        self.assertNotIn("Claude", found["detail"])
        self.assertIsNone(drafthold.holder(self.conn, self.jobs[1]))


class Page(Ready, Browser):
    """The dashboard's own page, in a browser."""

    def setUp(self):
        super().setUp()
        self.edit(FACT, "- Hired 5 engineers; 2 promoted")

    def draw(self, page) -> None:
        page.evaluate("refresh()")

    def worked(self) -> None:
        tasks.run(self.conn, CFG, self.spawned.call_args.args[1])

    def test_check_all_goes_on_with_the_page_closed_and_says_how_it_went(self):
        with open(self.folder(self.jobs[0]) / "resume.md", "a", encoding="utf-8") as resume:
            resume.write("\n- Shipped 99 boards on Kubernetes.\n")

        def look(page, dialogs):
            with page.expect_response("**/api/run"):
                page.click("#orders button:text-is('Check all 2 again')")
            page.wait_for_selector("#orders .group-head button:text-is('Checking…')")
            self.spawned.assert_called_once()
            address, browser = page.url, page.context.browser
            page.close()
            # The page is gone, and the worker is at the first draft.
            tasks.progress(self.conn, self.spawned.call_args.args[1], "Checking 1 of 2…")
            page = browser.new_page()
            page.goto(address)
            again = page.locator("#orders .group-head button:text-is('Checking 1 of 2…')")
            again.wait_for()
            self.assertTrue(again.is_disabled())
            self.assertFalse(page.is_visible("#check-said"))
            self.worked()
            self.draw(page)
            page.wait_for_selector("#check-said:visible")
            page.wait_for_function("() => document.getElementById('said').textContent")
            return page.inner_text("#check-said"), page.text_content("#said"), page.locator("#orders button:has-text('Check')").count()
        said = "2 drafts were checked again: 1 passes. Quill Robotics doesn't pass, so it's under Blocked."
        self.assertEqual(self.page(look), (said, said, 0))
        self.assertEqual(self.statuses(), ["needs_fix", "ready"])

    def test_the_ready_page_starts_the_same_check(self):
        def look(page, dialogs):
            page.evaluate("location.hash = '#pipeline/ready'")
            with page.expect_response("**/api/run"):
                page.click("#stage-page button:text-is('Check all 2 again')")
            page.wait_for_selector("#stage-page button:text-is('Checking…')")
            self.worked()
            self.draw(page)
            page.wait_for_selector("#toast:visible")
            return page.inner_text("#toast"), page.locator("#stage-page button:has-text('Check')").count()
        self.assertEqual(self.page(look), ("2 drafts were checked again: both pass.", 0))

    def test_a_check_that_cant_start_says_why(self):
        self.conn.execute("INSERT INTO tasks (kind, started_at, updated_at) VALUES (?, ?, ?)", (tasks.TAILOR, store.now(), store.now()))
        self.conn.commit()

        def look(page, dialogs):
            page.click("#orders button:text-is('Check all 2 again')")
            page.wait_for_selector("#toast:visible")
            return page.inner_text("#toast"), page.locator("#orders button:text-is('Check all 2 again')").is_enabled()
        self.assertEqual(self.page(look), ("A tailoring batch is already going. Check these again once it's done.", True))

    def test_what_an_old_check_said_isnt_kept_on_show(self):
        self.conn.execute("INSERT INTO tasks (kind, started_at, updated_at, finished_at, ok, detail) VALUES (?, ?, ?, ?, 1, 'Old.')",
                          (tasks.CHECK, *["2026-01-01T00:00:00+00:00"] * 3))
        self.conn.commit()

        def look(page, dialogs):
            return page.is_visible("#check-said")
        self.assertFalse(self.page(look))


if __name__ == "__main__":
    unittest.main()
