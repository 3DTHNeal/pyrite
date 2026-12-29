"""Stop, on a board check, a daily run and a tailoring batch (#790): it ends after the step in hand, says that you stopped it
and what waits, and is no failure. A stopped board check says nothing of the boards it didn't get to."""
import contextlib
import io
import json
import sqlite3
import subprocess
import threading
import unittest
import unittest.mock as mock
import urllib.error
import urllib.request
from contextlib import closing
from datetime import timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

from support import CFG, Base, ClaudeRun, OnThePage

from pyrite import calllimit, claude_code, cli, daily, dashkey, discover, link, mail, notices, refresh, runstop, server, sources, store, tasks
from test_health import NOON, Health
from test_run_stops import Runs

BOARDS = {"greenhouse": {"contoso": "Contoso"}, "lever": {"quillmesh": "Quillmesh"}, "ashby": {"ternbase": "Ternbase"}, "workday": {}}
DESC = "firmware embedded c++ python robot hardware"


def posting(board: str, sid: str, title: str = "Principal Firmware Engineer") -> sources.Posting:
    return sources.Posting(board, sid, board.split(":")[1].title(), title, "Madison, WI", "", f"https://{board.split(':')[1]}.test/{sid}",
                           f"{DESC}, on team {sid} of {board}")


def pressed(conn, kind: str) -> None:
    """Stop, as the dashboard's button asks for it."""
    tasks.stop(conn, tasks.latest(conn)[kind]["id"])


class ABoardCheck(Base):
    """Three boards, each with a job, read once in full. `lists` is what each gives at the next look, and `during` runs as
    one is asked for."""

    def setUp(self):
        super().setUp()
        self.lists = {board: [posting(board, "1"), posting(board, "2", "Staff Embedded Engineer")]
                      for board in ("greenhouse:contoso", "lever:quillmesh", "ashby:ternbase")}
        self.during, self.release = {}, threading.Event()
        self.addCleanup(self.release.set)

        def feed(kind):
            def read(board, company):
                self.during.get(kind, lambda: None)()
                return self.lists[f"{kind}:{board}"]
            return read
        self.mail = mock.Mock(return_value={"state": "not_configured", "message": "No credentials."})
        self.sent = []
        for patcher in (mock.patch.dict(sources.FEEDS, {kind: feed(kind) for kind in ("greenhouse", "lever", "ashby")}),
                        mock.patch.object(discover, "BOARDS_AT_ONCE", 1), mock.patch.object(link, "answer", return_value=link.UP),
                        mock.patch.object(mail, "check", self.mail), mock.patch.object(tasks, "_after_pan"),
                        mock.patch.object(notices, "_send", side_effect=lambda *said, **_kw: self.sent.append(said[0]))):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.cfg = {**CFG, "watch": BOARDS, "dashboard": {**CFG.get("dashboard", {}), "notify_run": True}}
        self.check()
        self.full = discover.last_full_sweep(self.conn)
        self.conn.execute("UPDATE listings SET last_seen = '2026-01-01T00:00:00+00:00', first_seen = '2026-01-01T00:00:00+00:00'")
        self.conn.execute("UPDATE jobs SET last_seen = '2026-01-01T00:00:00+00:00', first_seen = '2026-01-01T00:00:00+00:00'")
        self.conn.commit()

    def check(self):
        self.assertTrue(tasks.run(self.conn, self.cfg, tasks.begin(self.conn, tasks.SWEEP)))
        return tasks.latest(self.conn)[tasks.SWEEP]

    def stops(self) -> None:
        with closing(store.connect(Path(self.tmp.name) / "t.db")) as conn:
            pressed(conn, tasks.SWEEP)

    def failing(self) -> dict[str, str]:
        return {row["source_key"]: row["last_error"] for row in self.conn.execute("SELECT * FROM source_status WHERE last_error != ''")}

    def closed(self) -> list[str]:
        return [f"{row['source_key']} {row['source_id']}" for row in self.conn.execute(
            "SELECT * FROM jobs WHERE status IN ('closed', 'passed') OR posting_closed_at IS NOT NULL ORDER BY source_key")]

    def test_it_ends_at_once_with_the_boards_it_didnt_get_to_as_they_were(self):
        # Contoso has taken a posting down. Quillmesh is being read when Stop is pressed, and never answers. Ternbase waits.
        self.lists["greenhouse:contoso"] = self.lists["greenhouse:contoso"][:1] + [posting("greenhouse:contoso", "3", "Lead Firmware Engineer")]
        self.during["lever"] = lambda: (self.stops(), self.release.wait(60))
        before = {row["source_key"]: dict(row) for row in self.conn.execute("SELECT * FROM source_status")}
        last = self.check()
        self.assertEqual((last["state"], last["by_you"], last["stopped"], last["problem"]), ("done", True, False, {"kind": runstop.KIND}))
        self.assertEqual(last["detail"], "You stopped this run, with 1 of 3 boards read: 2 postings, 1 new. The next check reads them all. "
                                         "Your mail wasn't checked.")
        self.assertEqual((self.failing(), self.closed()), ({}, []))
        after = {row["source_key"]: dict(row) for row in self.conn.execute("SELECT * FROM source_status")}
        self.assertEqual({key: row for key, row in after.items() if key != "greenhouse:contoso"},
                         {key: row for key, row in before.items() if key != "greenhouse:contoso"})
        self.assertEqual(discover.last_full_sweep(self.conn)["id"], self.full["id"])
        self.assertEqual(self.mail.call_count, 1)  # The full check's.
        self.assertEqual(self.sent, [])
        self.assertIsNone(tasks.going(self.conn))
        # The next one reads every board, and closes what Contoso took down.
        self.during.clear()
        self.assertFalse(self.check()["by_you"])
        self.assertEqual(self.closed(), ["greenhouse:contoso 2"])
        self.assertGreater(discover.last_full_sweep(self.conn)["id"], self.full["id"])

    def test_one_with_every_board_read_but_its_links_unasked_closes_nothing(self):
        self.lists["greenhouse:contoso"] = self.lists["greenhouse:contoso"][:1]

        def answer(url):
            self.stops()
            return link.GONE
        with mock.patch.object(link, "answer", side_effect=answer):
            last = self.check()
        self.assertTrue(last["by_you"])
        self.assertIn("with 3 of 3 boards read", last["detail"])
        self.assertEqual((self.failing(), self.closed()), ({}, []))
        self.assertEqual(discover.last_full_sweep(self.conn)["id"], self.full["id"])
        self.check()
        self.assertEqual(self.closed(), ["greenhouse:contoso 2"])

    def test_one_stopped_before_its_mail_marks_nothing_ghosted(self):
        real = discover.run

        def read(**kw):
            stats = real(**kw)
            self.stops()
            return stats
        with mock.patch.object(discover, "run", side_effect=read), mock.patch.object(discover, "settle_gone") as gone:
            last = self.check()
        gone.assert_not_called()
        self.assertEqual(self.mail.call_count, 1)
        self.assertTrue(last["by_you"])
        self.assertTrue(last["detail"].startswith("You stopped this run once the boards were read. Your mail wasn't checked. 6 postings read"))
        self.assertGreater(discover.last_full_sweep(self.conn)["id"], self.full["id"])  # Every board was read.

    def test_a_listing_that_may_be_a_repost_is_left_to_the_next_check(self):
        # Quillmesh lists Ternbase's job, which only Ternbase can say is still up there.
        same = self.lists["ashby:ternbase"][0]
        self.conn.execute("DELETE FROM listings WHERE source_key = 'greenhouse:contoso'")
        self.conn.execute("DELETE FROM events WHERE job_id IN (SELECT id FROM jobs WHERE source_key = 'greenhouse:contoso')")
        self.conn.execute("DELETE FROM jobs WHERE source_key = 'greenhouse:contoso'")
        self.conn.commit()
        again = sources.Posting("greenhouse:contoso", "9", same.company, same.title, same.location, "", "https://contoso.test/9", same.description)
        self.lists["greenhouse:contoso"] = [again]
        self.during["lever"] = self.stops
        self.assertTrue(self.check()["by_you"])
        self.assertIsNone(self.conn.execute("SELECT 1 FROM listings WHERE source_id = '9'").fetchone())
        self.during.clear()
        self.check()
        job = self.conn.execute("SELECT jobs.* FROM jobs JOIN listings ON listings.job_id = jobs.id WHERE listings.source_id = '9'").fetchone()
        self.assertEqual(job["source_key"], "ashby:ternbase")
        self.assertIsNone(self.conn.execute("SELECT 1 FROM events WHERE job_id = ? AND kind = 'reposted'", (job["id"],)).fetchone())  # Listed twice.

    def test_pyrite_discover_stops_too_and_says_so(self):
        self.during["lever"] = self.stops
        out = io.StringIO()
        with mock.patch.object(cli, "load_config", return_value=self.cfg), mock.patch.object(cli, "_open_db", lambda: store.connect(Path(self.tmp.name) / "t.db")), \
                mock.patch.object(discover, "settle_gone") as gone, contextlib.redirect_stdout(out):
            cli.main(["discover", "--json"])
        gone.assert_not_called()
        self.assertTrue(json.loads(out.getvalue())["stopped"])
        self.assertTrue(tasks.latest(self.conn)[tasks.SWEEP]["by_you"])


class ARunOfClaudes(Runs):
    """Three postings to judge, and Stop pressed while Claude is asked."""

    def stops_at(self, kind: str, n: int, which: str, drafts=None) -> None:
        self.claude_says(lambda asked, count: pressed(self.conn, which) if (asked, count) == (kind, n) else None, drafts)

    def go(self, kind: str = tasks.CLAUDE):
        self.conn.commit()
        with mock.patch.object(daily, "find_claude", return_value="claude"), mock.patch.object(notices, "_send") as sent:
            self.assertTrue(tasks.run(self.conn, {**self.cfg, "dashboard": {"notify_run": True}}, tasks.begin(self.conn, kind)))
        self.sent = sent.call_count
        return tasks.latest(self.conn)[kind]

    def test_it_ends_after_the_posting_in_hand_and_says_what_waits(self):
        self.stops_at("triage", 1, tasks.CLAUDE)
        last = self.go()
        self.assertEqual((last["state"], last["by_you"], self.sent), ("done", True, 0))
        self.assertEqual(self.asked, ["triage"])
        self.assertTrue(last["detail"].startswith("You stopped this run. 2 postings to judge and 1 draft wait for the next one. Judged 1 new posting:"),
                        last["detail"])
        self.assertNotIn("limit", last["detail"])
        self.assertIn("You stopped this run", self.report()[1]["said"])
        # The next one has nothing to do with it, and does the rest.
        self.claude_says()
        last = self.go()
        self.assertFalse(last["by_you"])
        self.assertEqual((self.asked.count("triage"), self.asked.count("tailor")), (3, 3))

    def test_a_draft_blocked_on_a_try_is_left_as_judged_and_tried_again_by_the_next(self):
        self.stops_at("tailor", 1, tasks.CLAUDE, [f"{self.draft}\n- Ran 77 rigs.\n"] * 9)
        last = self.go()
        self.assertIn("You stopped this run. 3 drafts wait for the next one.", last["detail"])
        self.assertEqual(self.asked.count("tailor"), 1)
        job = store.get_job(self.conn, self.postings[0])
        self.assertEqual(job["status"], "needs_fix")
        self.assertEqual((self.root / job["app_folder"] / "resume.md").read_text(encoding="utf-8"), f"{self.draft}\n- Ran 77 rigs.\n")
        self.assertIn("You stopped the run before try 2 of 3, so the next run tries this draft again.",
                      [row["detail"] for row in self.conn.execute("SELECT detail FROM events WHERE job_id = ?", (job["id"],))])

    def test_a_batch_does_too(self):
        self.conn.execute("UPDATE jobs SET status = 'shortlisted', fit = 'strong' WHERE status = 'new'")
        self.stops_at("tailor", 1, tasks.TAILOR)
        last = self.go(tasks.TAILOR)
        self.assertEqual((last["state"], last["by_you"], self.sent), ("done", True, 0))
        self.assertTrue(last["detail"].startswith("You stopped this run. 2 drafts wait for the next one. Tailored 1 of 3 waiting drafts: 1 ready."), last["detail"])

    def test_a_batch_stopped_between_tries_counts_that_draft_once(self):
        self.conn.execute("UPDATE jobs SET status = 'shortlisted', fit = 'strong' WHERE status = 'new'")
        bad = [f"{self.draft}\n- Ran 77 rigs.\n"] * 9
        self.stops_at("tailor", 1, tasks.TAILOR, bad)
        name = store.get_job(self.conn, self.postings[0])
        said = f"1 blocked on a try, with the next try left for the next run ({name['company']} ({name['title']}))."
        self.assertTrue(self.go(tasks.TAILOR)["detail"].startswith(f"You stopped this run. 3 drafts wait for the next one. Tailored 0 of 3 waiting drafts: {said}"),
                        tasks.latest(self.conn)[tasks.TAILOR]["detail"])

    def test_one_you_passed_on_as_the_batch_stopped_waits_for_nothing(self):
        self.conn.execute("UPDATE jobs SET status = 'shortlisted', fit = 'strong' WHERE status = 'new'")
        real = daily.tailor

        def passed_after(conn, cfg, job_id, *rest):
            done = real(conn, cfg, job_id, *rest)
            store.set_status(conn, job_id, "passed")
            return done
        self.stops_at("tailor", 1, tasks.TAILOR, [f"{self.draft}\n- Ran 77 rigs.\n"] * 9)
        with mock.patch.object(daily, "tailor", side_effect=passed_after):
            last = self.go(tasks.TAILOR)
        self.assertTrue(last["detail"].startswith("You stopped this run. 2 drafts wait for the next one. Tailored 0 of 2 waiting drafts."), last["detail"])

    def test_one_pressed_as_a_draft_is_set_up_counts_as_made_during_it(self):
        """Between the batch's look and the draft's own first one, it was counted as tailored and never begun."""
        self.conn.execute("UPDATE jobs SET status = 'shortlisted', fit = 'strong' WHERE status = 'new'")
        real = daily.ensure_folder
        presses = ((tasks.TAILOR, "You stopped this run. 2 drafts wait for the next one. Tailored 1 of 3 waiting drafts: 1 ready."),
                   (tasks.CLAUDE, "You stopped this run. 1 draft waits for the next one."))
        for written, (kind, said) in enumerate(presses, start=1):
            with self.subTest(kind):
                self.claude_says()

                def set_up(conn, job_id, kind=kind):
                    folder = real(conn, job_id)
                    pressed(self.conn, kind)
                    return folder
                with mock.patch.object(daily, "ensure_folder", side_effect=set_up):
                    last = self.go(kind)
                self.assertTrue(last["detail"].startswith(said), last["detail"])
                self.assertEqual(self.asked.count("tailor"), written)

    def test_one_that_claude_had_failed_once_by_then_is_no_failure_and_still_says_so(self):
        def fails(cmd, input=None, **kw):
            pressed(self.conn, tasks.CLAUDE)
            return subprocess.CompletedProcess(cmd, 1, stdout="API Error: 529 overloaded", stderr="")
        with mock.patch.object(claude_code, "run_process", side_effect=fails):
            last = self.go()
        self.assertEqual((last["state"], last["by_you"]), ("done", True))
        self.assertIn("1 posting couldn't be judged: Claude was overloaded.", last["detail"])
        self.assertIn("You stopped this run. 2 postings to judge wait for the next one.", last["detail"])

    def test_one_asked_at_its_last_step_finishes_as_ever(self):
        self.cfg["run"]["tailor_per_day"] = 0
        self.stops_at("triage", 3, tasks.CLAUDE)
        last = self.go()
        self.assertFalse(last["by_you"])
        self.assertNotIn("You stopped", last["detail"])


class Asking(ClaudeRun):
    """What asks a run to stop: a file for that run, so a database it holds is no hindrance, and no other run takes it."""

    def test_only_the_run_it_names_is_asked(self):
        sweep, claude = tasks.begin(self.conn, tasks.SWEEP), tasks.begin(self.conn, tasks.CLAUDE)
        tasks.stop(self.conn, sweep)
        tasks.stop(self.conn, claude)  # Which leaves the first one's alone.
        said = tasks.latest(self.conn)
        self.assertEqual([(said[kind]["stopping"], said[kind]["stoppable"]) for kind in (tasks.SWEEP, tasks.CLAUDE)], [(tasks.STOPPING, False)] * 2)
        self.assertIn("up to 15 minutes", tasks.STOPPING)
        # One that ended before it could look leaves its file, which stops no later run, and goes with the next.
        for task in (sweep, claude):
            tasks._finish(self.conn, task, True, "Done.")
        self.assertEqual(len(list((self.root / "data").glob("stop-*"))), 2)
        again = tasks.begin(self.conn, tasks.CLAUDE)
        self.assertTrue(tasks.latest(self.conn)[tasks.CLAUDE]["stoppable"])
        self.assertTrue(calllimit.Budget(self.conn, CFG, ("tailor",), tasks._stop_of(self.conn, again)).allows())
        tasks.stop(self.conn, again)
        self.assertEqual(len(list((self.root / "data").glob("stop-*"))), 1)
        # A copy of the database put back counts its runs from an earlier number.
        self.assertNotEqual(runstop.path(again, "2026-12-20T07:00:00+00:00"), runstop.path(again, "2026-12-27T07:00:00+00:00"))

    def test_a_run_with_no_stop_or_that_has_ended_isnt_asked(self):
        check = tasks.begin(self.conn, tasks.CHECK)
        self.assertFalse(tasks.latest(self.conn)[tasks.CHECK]["stoppable"])
        for task in (check, 999, None, "1", True):
            with self.subTest(task), self.assertRaisesRegex(ValueError, "That run has ended already"):
                tasks.stop(self.conn, task)

    def test_one_that_cant_be_asked_says_so_and_that_it_goes_on(self):
        task = tasks.begin(self.conn, tasks.SWEEP)
        with mock.patch.object(Path, "touch", side_effect=PermissionError(13, "Permission denied")), \
                self.assertRaisesRegex(ValueError, "^The run couldn't be asked to stop: Permission denied. It goes on.$"):
            tasks.stop(self.conn, task)

    def test_a_rewrite_has_none_and_says_that_it_ends_by_itself(self):
        refresh.begin(self.conn, self.job)
        self.assertEqual(refresh.states(self.conn)[self.job]["ends"], "It ends by itself: Claude gets 20 minutes for it in all.")

    def test_its_taken_while_the_run_holds_the_database_and_search_toml_cant_be_read(self):
        task = tasks.begin(self.conn, tasks.SWEEP)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        ask = urllib.request.Request(f"http://127.0.0.1:{httpd.server_address[1]}/api/run/stop", json.dumps({"id": task}).encode(),
                                     {"Content-Type": "application/json", "Cookie": f"{dashkey.COOKIE}={dashkey.get()}"})
        with mock.patch.object(store, "DB_PATH", self.root / "t.db"), closing(sqlite3.connect(self.root / "t.db")) as run, \
                mock.patch.object(server, "load_config", side_effect=store.ConfigError("search.toml can't be read")):
            run.execute("BEGIN IMMEDIATE")
            with urllib.request.urlopen(ask, timeout=20) as said:
                self.assertEqual(said.status, 202)
            run.rollback()
            self.assertEqual(tasks.latest(self.conn)[tasks.SWEEP]["stopping"], tasks.STOPPING)
            tasks._finish(self.conn, task, True, "Done.")
            with self.assertRaises(urllib.error.HTTPError) as late:
                urllib.request.urlopen(ask, timeout=20)
        with late.exception as err:
            self.assertEqual((err.code, json.loads(err.read())["error"]), (400, "That run has ended already."))


class WhatHealthSays(Health):
    def stopped(self, started) -> None:
        self.conn.execute("UPDATE tasks SET problem = ? WHERE id = ?", (json.dumps({"kind": runstop.KIND}), self.task(tasks.CLAUDE, started)))
        self.conn.commit()

    def test_its_no_fault_nor_overdue_that_day_and_the_next_days_run_is_still_missed(self):
        self.task(tasks.SWEEP, NOON.replace(hour=5, minute=20))
        self.stopped(NOON.replace(hour=7, minute=5))
        found = self.check("run")
        self.assertEqual((found["state"], found["detail"]), ("ok", "You stopped the last daily run today at 07:10."))
        self.assertEqual(self.check("run", NOON + timedelta(days=1))["cause"], "overdue")

    def test_one_after_a_failure_someone_was_told_of_isnt_told_as_back_to_normal(self):
        self.task(tasks.SWEEP, NOON.replace(hour=5, minute=20))
        self.task(tasks.CLAUDE, NOON.replace(hour=7, minute=5), ok=False, detail="Overloaded")
        self.watch()
        self.assertEqual(len(self.sent), 1)
        self.stopped(NOON.replace(hour=11, minute=5))
        self.watch()
        self.assertEqual(len(self.sent), 1)


class OnTheDashboard(OnThePage, ClaudeRun):
    """The button itself, by keyboard, beside the progress."""

    def going(self, kind: str) -> int:
        task = tasks.begin(self.conn, kind, here=True)
        tasks.progress(self.conn, task, "Tailoring 1 of 3: Contoso")
        return task

    def test_stop_is_beside_the_progress_and_pressed_says_how_long_it_can_take(self):
        self.conn.execute("UPDATE jobs SET status = 'shortlisted'")
        task = self.going(tasks.TAILOR)

        def look(page, _dialogs):
            for where, opened in (("#runs", "#status"), ("#stage-page", None)):
                if opened:
                    page.click(opened)
                page.wait_for_selector(f"{where} button[aria-label='Stop, Tailoring batch']")
            page.focus("#runs button:text-is('Stop')")
            page.keyboard.press("Enter")
            page.wait_for_function("(said) => document.activeElement.matches('#runs .run-stopping') && document.activeElement.textContent === said",
                                   arg=tasks.STOPPING)
            left = page.locator("button:text-is('Stop')").count()
            stage = page.inner_text("#stage-page .tailoring-notices")
            self.conn.execute("UPDATE tasks SET problem = ? WHERE id = ?", (json.dumps({"kind": runstop.KIND}), task))
            tasks._finish(self.conn, task, True, "You stopped this run. 3 drafts wait for the next one.", {"kind": runstop.KIND})
            page.evaluate("refresh()")
            page.wait_for_function("() => /Tailoring batch stopped .*You stopped this run\\. 3 drafts wait/.test(document.getElementById('runs').textContent)")
            page.wait_for_function("() => /^Tailoring batch stopped: You stopped this run/.test(document.getElementById('said').textContent)")
            return left, stage, page.locator("#status-pop .alert").count()
        left, stage, alerts = self.on_page(look, "#pipeline/tailoring")
        self.assertEqual((left, alerts), (0, 0))
        self.assertIn(f"Tailoring 1 of 3: Contoso. {tasks.STOPPING}", stage)
        self.assertFalse(runstop.path(task, "").exists())

    def test_the_judge_item_has_one_while_the_daily_run_goes(self):
        self.going(tasks.CLAUDE)

        def look(page, _dialogs):
            page.focus("#orders li[data-key^='Judge|'] button:text-is('Stop')")
            page.keyboard.press("Enter")
            page.wait_for_function("(said) => document.querySelector(\"#orders li[data-key^='Judge|']\").textContent.includes(said)", arg=tasks.STOPPING)
            page.wait_for_function("() => document.activeElement.closest('#orders')")  # So the keyboard keeps its place.
            return page.locator("#orders button:text-is('Stop')").count()
        self.assertEqual(self.on_page(look), 0)

    def test_a_check_of_drafts_has_none(self):
        self.going(tasks.CHECK)

        def look(page, _dialogs):
            page.click("#status")
            page.wait_for_selector("#runs:has-text('Check of your drafts, started')")
            return page.locator("#runs button").count()
        self.assertEqual(self.on_page(look), 0)


if __name__ == "__main__":
    unittest.main()
