"""Ready drafts checked again on the server (#571): Check all, which finishes with the page closed, and lines added to
facts.md outside the dashboard, which check them by themselves."""
import contextlib
import json
import os
import shutil
import time
import unittest
from pathlib import Path
from unittest import mock

import support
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
        return store.ROOT / store.get_job(self.conn, job)["app_folder"]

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
        self.assertEqual(state["tasks"][tasks.RECHECK]["detail"],
                         "You added to your fact bank, so your 2 ready drafts were checked again: both still pass.")

    def test_one_the_addition_blocks_is_named(self):
        self.edit("## Contact\n", "## Contact\n@ Chicago, IL · (555) 010-9999 · alex@example.com\n")
        state = self.look()
        self.assertEqual(self.statuses(), ["needs_fix", "needs_fix"])
        said = state["tasks"][tasks.RECHECK]["detail"]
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
                self.assertNotIn(tasks.RECHECK, state["tasks"])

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
        self.assertIn("your ready draft was checked again: it still passes.", state["tasks"][tasks.RECHECK]["detail"])

    def test_with_every_draft_changed_too_nothing_starts(self):
        for job in self.jobs:
            with open(self.folder(job) / "resume.md", "a", encoding="utf-8") as resume:
                resume.write("\n")
        self.add_line()
        self.assertNotIn(tasks.RECHECK, self.look()["tasks"])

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
        self.assertEqual(server._state_now()["tasks"][tasks.RECHECK]["state"], "failed")
        self.spawned.assert_not_called()
        self.assertEqual(self.changed(), [[checks.FACTS_FILE]] * 2)

    def test_it_doesnt_wait_for_a_run_that_writes_drafts(self):
        self.add_line()
        tasks.begin(self.conn, tasks.CLAUDE)
        self.look()
        self.assertEqual(self.changed(), [[], []])

    def test_trouble_with_it_never_costs_the_page_its_state(self):
        with mock.patch.object(recheck, "by_itself", side_effect=RuntimeError("no")), \
                mock.patch.object(server.traceback, "print_exc") as said:
            self.assertTrue(server._state_now()["jobs"])
        said.assert_called_once()

    def test_the_demo_checks_nothing(self):
        self.add_line()
        with mock.patch.object(recheck, "IS_EXAMPLE", True):
            self.assertFalse(recheck.by_itself(self.conn, CFG))
        self.spawned.assert_not_called()


def a_newer_checker(version: str = "99"):
    """The checker as an update leaves it: another version, which every pass so far is older than."""
    return mock.patch.object(checks, "CHECKER_VERSION", f"9.9.9 + pyrite {version}")


class ANewMonth(Ready):
    """A pass given in an earlier month says nothing until it has been given again: a job may be over by now."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(checks, "this_month", return_value="2099-01")
        self.month = patcher.start()
        self.addCleanup(patcher.stop)

    def said(self) -> str:
        return tasks.latest(self.conn)[tasks.RECHECK]["detail"]

    def ready(self, state):
        return [(job["changed_said"], job["changed_since_check"]) for job in state["jobs"] if job["id"] in self.jobs]

    def test_its_pass_is_taken_back_and_given_again_by_itself_once(self):
        before = server._state_now()
        self.assertEqual(self.ready(before), [("The assay passed this in an earlier month.", [checks.MONTH_KEY])] * 2)
        self.assertEqual([(order["kind"], order["detail"].partition(" month. ")[2]) for order in before["orders"] if order.get("job_id") in self.jobs],
                         [("Check again", "Check it again before you send it.")] * 2)
        with mock.patch.object(pipeline, "_build", side_effect=AssertionError("built")):
            after = self.look()
        self.assertEqual(self.ready(after), [("", [])] * 2)
        self.assertEqual([order["kind"] for order in after["orders"] if order.get("job_id") in self.jobs], ["Send", "Send"])
        self.assertEqual(self.said(), "A new month began, so your 2 ready drafts were checked again: both still pass.")
        server._state_now()
        self.spawned.assert_not_called()
        self.month.return_value = "2099-02"
        self.look()
        self.assertEqual(self.changed(), [[], []])

    def test_what_is_true_no_more_is_said(self):
        self.assertEqual([warning for warning in self.warnings() if "you still work at" in warning], [])
        real = checks.check_text

        def later(*args, **kwargs):
            errors, warnings = real(*args, **kwargs)
            return errors, [*warnings, "Resume says you still work at Contoso."]
        with mock.patch.object(checks, "check_text", side_effect=later):
            self.look()
        self.assertTrue(any("you still work at" in warning for warning in self.warnings()))

    def warnings(self) -> list[str]:
        return json.loads(store.get_job(self.conn, self.jobs[0])["check_result"])["warnings"]

    def test_one_you_changed_yourself_stays_marked_and_a_failed_check_leaves_it_to_you(self):
        with open(self.folder(self.jobs[0]) / "resume.md", "a", encoding="utf-8") as resume:
            resume.write("\n")
        self.look()
        self.assertEqual(self.changed(), [[checks.MONTH_KEY], []])
        self.assertIn("in an earlier month", checks.not_covered(self.folder(self.jobs[0]), CFG, store.get_job(self.conn, self.jobs[0])["check_result"], None))

    def test_a_run_with_the_dashboard_closed_checks_them_first(self):
        said: list[str] = []
        self.assertEqual(pipeline.ready_to_send(self.conn, CFG), [])
        recheck.before_a_run(self.conn, CFG, said.append)
        self.assertIn("A new month began, so checking your drafts again first", said)
        self.assertEqual({job["id"] for job in pipeline.ready_to_send(self.conn, CFG)}, set(self.jobs))
        said.clear()
        recheck.before_a_run(self.conn, CFG, said.append)
        self.assertEqual(said, [])

    def test_a_line_added_the_same_month_is_checked_with_it(self):
        before = self.facts.read_bytes()
        self.add_line()
        self.assertEqual(pipeline.recheck_after_facts(self.conn, CFG, before), {"checked": 2, "dropped": []})
        self.assertEqual(self.changed(), [[], []])

    def test_a_blocked_draft_isnt_looked_at_again_for_it(self):
        self.conn.execute("UPDATE jobs SET status = 'needs_fix', check_result = replace(check_result, '\"ok\": true', '\"ok\": false')")
        self.conn.commit()
        self.assertFalse(recheck.by_itself(self.conn, CFG))

    def test_a_pass_from_before_months_were_kept_is_checked_again_and_the_demos_never_is(self):
        self.month.side_effect = None
        kept = {name: value for name, value in checks.source_fingerprints(CFG).items() if name != checks.MONTH_KEY}
        self.assertEqual(checks.sources_changed(CFG, kept), [checks.MONTH_KEY])
        with mock.patch.object(checks, "IS_EXAMPLE", True):
            self.assertEqual(checks.sources_changed(CFG, kept), [])
            self.assertEqual(checks.sources_changed(CFG, {**kept, checks.MONTH_KEY: "2098-12"}), [])


class ANewerChecker(Ready):
    """An update to the check itself (#813)."""

    def setUp(self):
        super().setUp()
        patcher = a_newer_checker()
        patcher.start()
        self.addCleanup(patcher.stop)

    def said(self) -> str:
        return tasks.latest(self.conn)[tasks.RECHECK]["detail"]

    def test_ready_drafts_that_still_pass_are_ready_again_with_nothing_built(self):
        self.assertEqual(self.changed(), [[checks.CHECKER_KEY]] * 2)
        with mock.patch.object(pipeline, "_build", side_effect=AssertionError("built")):
            state = self.look()
        self.assertEqual(self.changed(), [[], []])
        self.assertEqual([order["kind"] for order in state["orders"] if order.get("job_id") in self.jobs], ["Send", "Send"])
        self.assertEqual(self.said(), "The fact check was updated, so your 2 ready drafts were checked again: both still pass.")
        self.told.assert_not_called()

    def test_one_that_no_longer_passes_is_blocked_and_named(self):
        real = checks.check_application

        def stricter(folder, *args, **kwargs):
            report = real(folder, *args, **kwargs)
            return {**report, "ok": False, "errors": ["No."]} if folder == self.folder(self.jobs[0]) else report
        with mock.patch.object(checks, "check_application", side_effect=stricter):
            self.look()
        self.assertEqual(self.statuses(), ["needs_fix", "ready"])
        self.assertEqual(self.said(), "The fact check was updated, so your 2 ready drafts were checked again. Quill Robotics no longer "
                                      "passes, so it's under Blocked.")

    def test_what_you_changed_yourself_stays_marked(self):
        with open(self.folder(self.jobs[0]) / "resume.md", "a", encoding="utf-8") as resume:
            resume.write("\n")
        self.look()
        self.assertEqual(self.changed(), [[checks.CHECKER_KEY], []])
        self.assertTrue(checks.not_covered(self.folder(self.jobs[0]), CFG, store.get_job(self.conn, self.jobs[0])["check_result"], None))

    def test_after_an_edit_to_facts_every_draft_stays_marked(self):
        self.edit(FACT, "- Hired 5 engineers; 2 promoted")
        state = self.look()
        self.assertEqual(self.changed(), [[checks.FACTS_FILE, checks.CHECKER_KEY]] * 2)
        self.assertNotIn(tasks.RECHECK, state["tasks"])

    def test_an_update_and_lines_added_at_once(self):
        self.add_line()
        self.look()
        self.assertEqual(self.changed(), [[], []])

    def test_its_tried_once_for_each_version(self):
        with mock.patch.object(checks, "check_application", side_effect=RuntimeError("no")):
            self.look()
        self.assertEqual(server._state_now()["tasks"][tasks.RECHECK]["state"], "failed")
        self.spawned.assert_not_called()
        with a_newer_checker("100"):
            self.look()
            self.assertEqual(self.changed(), [[], []])

    def test_one_draft_that_cant_be_checked_doesnt_cost_the_rest_theirs(self):
        real = checks.check_application

        def unreadable(folder, *args, **kwargs):
            if folder == self.folder(self.jobs[0]):
                raise PermissionError(13, "in use")
            return real(folder, *args, **kwargs)
        with mock.patch.object(checks, "check_application", side_effect=unreadable):
            self.look()
        self.assertEqual(self.changed(), [[checks.CHECKER_KEY], []])
        self.assertIn("Quill Robotics couldn't be checked", self.said())
        self.assertEqual(tasks.latest(self.conn)[tasks.RECHECK]["state"], "failed")

    def test_one_that_cant_be_checked_beside_one_left_isnt_tried_without_end(self):
        with mock.patch.object(checks, "check_application", side_effect=PermissionError(13, "in use")), \
                drafthold.holding(self.conn, self.jobs[1], drafthold.RUN):
            for _ in range(recheck.TRIES):
                server._state_now()
                self.spawned.assert_called_once()
                tasks.run(self.conn, CFG, self.spawned.call_args.args[1])
                self.spawned.reset_mock()
            server._state_now()
            self.spawned.assert_not_called()

    def test_one_whose_process_ended_is_tried_again_but_not_for_ever(self):
        for _ in range(recheck.TRIES):
            server._state_now()
            self.spawned.assert_called_once()
            self.spawned.reset_mock()
            self.conn.execute("UPDATE tasks SET pid = '999999', pid_started = 'another boot' WHERE kind = ?", (tasks.RECHECK,))
            self.conn.commit()
        server._state_now()
        self.spawned.assert_not_called()

    def test_one_in_a_copy_put_back_is_started_again(self):
        server._state_now()
        self.spawned.reset_mock()
        tasks.end_all(self.conn)  # As Put back leaves it.
        self.look()
        self.assertEqual(self.changed(), [[], []])

    def test_it_and_the_runs_dont_wait_for_each_other(self):
        for kind in (tasks.CLAUDE, tasks.TAILOR, tasks.SWEEP):
            with self.subTest(kind):
                run = tasks.begin(self.conn, kind)
                self.assertIsNone(tasks.refusal(self.conn, tasks.RECHECK))
                tasks._finish(self.conn, run, True, "")
        tasks.begin(self.conn, tasks.RECHECK)
        for kind in (tasks.CLAUDE, tasks.TAILOR, tasks.SWEEP, tasks.CHECK):
            self.assertIsNone(tasks.refusal(self.conn, kind))
        self.assertIsNone(tasks.in_the_way(self.conn, tasks.CLAUDE))
        self.assertIsNone(tasks.going(self.conn))

    def test_a_draft_a_run_has_is_left_to_it_and_checked_after(self):
        with drafthold.holding(self.conn, self.jobs[0], drafthold.RUN):
            self.look()
            self.assertEqual(self.changed(), [[checks.CHECKER_KEY], []])
            server._state_now()
            self.spawned.assert_not_called()  # Not again and again while the run has it.
        self.look()
        self.assertEqual(self.changed(), [[], []])

    def test_a_verdict_given_meanwhile_stands(self):
        real = checks.check_application

        def meanwhile(*args, **kwargs):
            report = real(*args, **kwargs)
            self.conn.execute("UPDATE jobs SET status = 'applied', applied_at = ? WHERE id = ?", (store.now(), self.jobs[0]))
            self.conn.commit()
            return report
        before = store.get_job(self.conn, self.jobs[0])["check_result"]
        with mock.patch.object(checks, "check_application", side_effect=meanwhile):
            self.look()
        self.assertEqual(store.get_job(self.conn, self.jobs[0])["check_result"], before)

    def test_a_dashboard_whose_code_was_updated_under_it_leaves_it_to_the_next(self):
        with mock.patch.object(recheck.update, "moved", return_value={"from": "a", "to": "b"}):
            server._state_now()
        self.spawned.assert_not_called()


class GivingWay(Ready):
    """Update, a restart and Put back don't wait for it: it stops, and goes on afterwards (#813)."""

    def setUp(self):
        super().setUp()
        patcher = a_newer_checker()
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_stopped_partway_it_ends_as_done_says_how_many_follow_and_checks_them_after(self):
        real = checks.check_application
        with contextlib.ExitStack() as aside:
            def one(*args, **kwargs):
                report = real(*args, **kwargs)
                aside.enter_context(tasks.recheck_aside(self.conn))  # Update pressed while the first is checked.
                return report
            with mock.patch.object(checks, "check_application", side_effect=one):
                self.look()
            run = tasks.latest(self.conn)[tasks.RECHECK]
            self.assertEqual((run["state"], run["detail"]), (
                "done", "The fact check was updated, so your ready draft was checked again: it still passes. 1 more follows."))
            self.spawned.assert_not_called()  # Nothing starts while it's held off.
            self.assertIsNotNone(tasks.refusal(self.conn, tasks.RECHECK))
        self.look()
        self.assertEqual(self.changed(), [[], []])

    def test_what_asked_goes_on_once_the_process_has_gone(self):
        server._state_now()
        row = "UPDATE tasks SET pid = '4242', pid_started = 'then' WHERE kind = ?"
        self.conn.execute(row, (tasks.RECHECK,))
        self.conn.commit()
        running = iter([True] * 5)
        with mock.patch.object(tasks.launch, "process_started", side_effect=lambda pid: "then" if pid != 4242 or next(running, False) else None), \
                mock.patch.object(tasks.time, "sleep"), tasks.recheck_aside(self.conn):
            self.assertIsNone(next(running, None))  # Asked until it had gone.

    def test_one_that_wont_stop_is_said_rather_than_waited_for_without_end(self):
        server._state_now()
        with mock.patch.object(tasks, "ASIDE_SECONDS", 0.05), self.assertRaisesRegex(ValueError, "still being checked"), \
                tasks.recheck_aside(self.conn):
            self.fail("went on beside it")
        self.assertFalse(self.conn.execute("SELECT 1 FROM meta WHERE key LIKE ?", (tasks.ASIDE + "%",)).fetchone())

    def test_a_note_left_by_a_process_that_ended_holds_nothing_off(self):
        with mock.patch.object(tasks.launch, "process_started", return_value="another boot"):
            note = tasks.recheck_aside(self.conn)
            note.__enter__()
        self.assertIsNone(tasks.refusal(self.conn, tasks.RECHECK))

    def test_update_and_restart_go_on_with_one_going(self):
        tasks.begin(self.conn, tasks.RECHECK)
        self.assertIsNone(server._going())
        did = []

        @contextlib.contextmanager
        def aside(conn):
            did.append("stopped")
            yield
            did.append("over")

        def apply(switch, around):
            with around():
                did.append("updated")
            return {"from": "a", "to": "b", "packages": ""}
        page = mock.Mock(server=mock.Mock(restart_soon=lambda: did.append("restarted")))
        with mock.patch.object(tasks, "recheck_aside", aside), mock.patch.object(server, "IS_EXAMPLE", False), \
                mock.patch.object(server.update, "apply", apply), \
                mock.patch.object(server.update, "moved", return_value={"from": "a", "to": "b"}), \
                mock.patch.object(server, "update_state", return_value={"available": True}), mock.patch("builtins.print"):
            server.Handler._update(page, {}, False)
            self.assertEqual(did, ["stopped", "updated", "over", "restarted"])
            did.clear()
            server.Handler._restart(page)
            self.assertEqual(did, ["stopped", "over", "restarted"])
            did.clear()
            server.auto_update(page.server, {"dashboard": {"auto_update": True}})
            self.assertEqual(did, ["stopped", "updated", "over", "restarted"])


class ASaveHandsOverTheRest(Ready):
    def save(self, line: str = "- Ran the bench's weekly review") -> dict | None:
        self.add_line(line, minutes_ago=0)
        return server.recheck_ready(self.was)

    def test_a_save_checks_for_a_moment_and_the_worker_does_the_rest(self):
        with mock.patch.object(server, "SAVE_SECONDS", 0):
            found = self.save()
        self.assertEqual(found, {"checked": 1, "dropped": [], "left": 1})
        self.assertEqual(sorted(map(len, self.changed())), [0, 1])
        self.spawned.assert_called_once()
        tasks.run(self.conn, CFG, self.spawned.call_args.args[1])
        self.assertEqual(self.changed(), [[], []])
        self.assertEqual(tasks.latest(self.conn)[tasks.RECHECK]["detail"],
                         "You added to your fact bank, so your ready draft was checked again: it still passes.")

    def test_a_save_that_finishes_starts_nothing(self):
        self.assertEqual(self.save(), {"checked": 2, "dropped": []})
        self.spawned.assert_not_called()

    def test_a_worker_that_cant_start_costs_the_save_nothing(self):
        self.spawned.side_effect = OSError("no")
        with mock.patch.object(server, "SAVE_SECONDS", 0):
            self.assertEqual(self.save()["left"], 1)


class ASaveJustAfterAnUpdate(Ready):
    """A fact added on the dashboard before the drafts have been checked for the newer checker (#900)."""

    def setUp(self):
        super().setUp()
        patcher = a_newer_checker()
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_drafts_are_checked_with_the_save_rather_than_a_minute_later(self):
        self.add_line(minutes_ago=0)
        self.assertEqual(server.recheck_ready(self.was), {"checked": 2, "dropped": []})
        self.assertEqual(self.changed(), [[], []])

    def test_what_the_save_had_no_time_for_is_handed_over(self):
        self.add_line(minutes_ago=0)
        with mock.patch.object(server, "SAVE_SECONDS", 0):
            self.assertEqual(server.recheck_ready(self.was), {"checked": 1, "dropped": [], "left": 1})
        self.spawned.assert_called_once()
        tasks.run(self.conn, CFG, self.spawned.call_args.args[1])
        self.assertEqual(self.changed(), [[], []])

    def test_one_with_another_source_changed_too_is_still_left_to_you(self):
        resume = WORKSPACE / "profile" / "resume.md"
        self.addCleanup(resume.write_bytes, resume.read_bytes())
        resume.write_bytes(resume.read_bytes() + b"\n")
        self.add_line(minutes_ago=0)
        self.assertEqual(server.recheck_ready(self.was), {"checked": 0, "dropped": []})


class ATermApproved(Ready):
    """approved-terms.txt, which a term approved from a draft's panel only adds to (#900)."""

    def setUp(self):
        super().setUp()
        self.terms = WORKSPACE / "profile" / "approved-terms.txt"
        self.terms_were = self.terms.read_bytes()
        self.addCleanup(self.terms.write_bytes, self.terms_were)

    def write_terms(self, data: bytes, minutes_ago: float = 5) -> None:
        self.terms.write_bytes(data)
        then = time.time() - 60 * minutes_ago
        os.utime(self.terms, (then, then))

    def approve(self) -> dict:
        """Kubernetes approved from the first draft's panel, with that draft blocked for it and the code already given."""
        third = self.draft("Lakeside Controls")
        with open(self.folder(third) / "resume.md", "a", encoding="utf-8") as resume:
            resume.write("\n- Deployed on Kubernetes.\n")
        self.assertFalse(pipeline.finish_job(self.conn, CFG, third)["ok"])
        with mock.patch.object(server.confirm, "require"):
            return server._approve_term({"job": third, "term": "Kubernetes", "reason": "Ran it for 2 years, daily."})

    def test_the_page_waits_for_a_moment_and_the_worker_does_the_rest(self):
        with mock.patch.object(server, "SAVE_SECONDS", 0):
            data = self.approve()
        self.assertEqual((data["check"]["ok"], data["rechecked"]), (True, {"checked": 1, "dropped": [], "left": 1}))
        self.assertEqual(sorted(map(len, self.changed())), [0, 1])
        self.spawned.assert_called_once()
        tasks.run(self.conn, CFG, self.spawned.call_args.args[1])
        self.assertEqual(self.changed(), [[], []])
        self.assertEqual(tasks.latest(self.conn)[tasks.RECHECK]["detail"],
                         "You added to your approved terms, so your ready draft was checked again: it still passes.")

    def test_one_that_finishes_starts_nothing(self):
        self.assertEqual(self.approve()["rechecked"], {"checked": 2, "dropped": []})
        self.spawned.assert_not_called()

    def test_one_stopped_partway_goes_on_after(self):
        with mock.patch.object(server, "SAVE_SECONDS", 0):
            self.approve()
        with mock.patch.object(tasks, "_recheck_there", return_value=False), tasks.recheck_aside(self.conn):
            tasks.run(self.conn, CFG, self.spawned.call_args.args[1])
        self.assertEqual(sorted(map(len, self.changed())), [0, 1])
        self.spawned.reset_mock()
        self.write_terms(self.terms.read_bytes())  # Left alone for as long as any file is.
        self.look()
        self.assertEqual(self.changed(), [[], []])

    def test_a_term_changed_or_taken_out_still_asks(self):
        first, rest = self.terms_were.split(b"\n", 1)
        for name, data in (("taken out", rest), ("changed", b"Zig\n" + rest), ("gone", None)):
            with self.subTest(name):
                self.terms.unlink() if data is None else self.write_terms(data)
                self.assertNotIn(tasks.RECHECK, self.look()["tasks"])
                self.assertEqual(self.changed(), [[pipeline.TERMS_FILE]] * 2)
                self.write_terms(self.terms_were)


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

    def test_a_check_over_before_the_page_looks_again_still_says_how_it_went(self):
        # The page said only the end of a run it had seen going, and a check of two drafts can be over before that.
        def look(page, dialogs):
            page.evaluate("location.hash = '#pipeline/ready'")
            held = support.Held(page, "**/api/state")
            with page.expect_response("**/api/run"):
                page.click("#stage-page button:text-is('Check all 2 again')")
            held.out()
            self.worked()
            held.go()
            page.wait_for_selector("#toast:visible", timeout=5000)
            said = page.inner_text("#toast")
            page.evaluate("() => { document.getElementById('toast').hidden = true; }")
            self.draw(page)
            return said, page.is_visible("#toast")  # Said once.
        self.assertEqual(self.page(look), ("2 drafts were checked again: both pass.", False))

    def test_another_tabs_check_isnt_taken_for_yours(self):
        def look(page, dialogs):
            page.evaluate("location.hash = '#pipeline/ready'")
            support.settled(page)
            state = support.Held(page, "**/api/state")
            page.evaluate("() => { window.told = []; const was = toastInTurn; toastInTurn = (said, ...more) => { window.told.push(said); was(said, ...more); }; }")
            # A look that was out before the press, with a check in it that another tab ran to its end.
            other = self.conn.execute("INSERT INTO tasks (kind, started_at, updated_at, finished_at, ok, detail) VALUES (?, ?, ?, ?, 1, 'Theirs.')",
                                      (tasks.CHECK, store.now(), store.now(), store.now())).lastrowid
            self.conn.commit()
            run = support.Held(page, "**/api/run")
            page.evaluate("() => { refresh(); }")
            state.out()
            page.click("#stage-page button:text-is('Check all 2 again')")
            run.out()
            state.go()
            page.wait_for_function("(id) => state.tasks.check && state.tasks.check.id === id", arg=other)
            state.open, state.waiting = False, []
            run.go()
            state.out()
            self.worked()
            state.go()
            support.settled(page)
            return page.evaluate("() => window.told")
        self.assertEqual(self.page(look), ["2 drafts were checked again: both pass."])

    def test_a_check_started_from_the_kept_copy_says_how_it_went(self):
        # Drawn from what the page kept, before its first answer, there was no look to compare with.
        def look(page, dialogs):
            page.evaluate("location.hash = '#pipeline/ready'")
            support.settled(page)
            state = support.Held(page, "**/api/state")
            page.reload()
            with page.expect_response("**/api/run"):
                page.click("#stage-page button:text-is('Check all 2 again')")
            self.worked()
            state.go()
            page.wait_for_selector("#toast:visible", timeout=5000)
            return page.inner_text("#toast")
        self.assertEqual(self.page(look), "2 drafts were checked again: both pass.")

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
