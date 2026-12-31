"""Prospects your filters stop taking (#815): a rescore leaves them out and never deletes them, says why, and takes them
back once the filters do. It copies the database first and waits for any run, however it's started."""
import contextlib
import io
import json
import tempfile
import unittest
import unittest.mock as mock
from contextlib import closing
from pathlib import Path

import support
from support import Base, Clock, stub_feed

from pyrite import backup, cli, coverage, discover, market, postings, score, server, signals, sources, store, tasks, tracking

DESCRIPTION = "firmware embedded c++ python robot hardware"
CFG = {**support.CFG, "location": {**support.CFG["location"], "nearby_any_title": False}}  # So a title is left out near home too.
NO_REMOTE = {**CFG, "location": {**CFG["location"], "accept_remote": False}}
GREENHOUSE = {**CFG, "watch": {"greenhouse": {"acme": "Acme"}}, "workday": {"queries": [], "max_pages": 1}}


def tables(conn) -> dict[str, int]:
    names = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    return {name: conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] for name in names}


def with_filters(cfg, **location):
    return {**cfg, "location": {**cfg["location"], **location}}


class LeftOut(Base):
    def prospect(self, sid="1", location="Remote - US", **kw):
        job = self.add(**{"source_id": sid, "title": "Principal Firmware Engineer", "location": location, "description": DESCRIPTION, **kw})
        store.record_listing(self.conn, job, "greenhouse:acme", sid, location, None, store.now())
        store.log_event(self.conn, job, "found", "score 81")
        return job

    def job(self, job_id):
        return store.get_job(self.conn, job_id)

    def kinds(self, job_id):
        return [(row["kind"], row["detail"]) for row in self.conn.execute("SELECT kind, detail FROM events WHERE job_id = ? ORDER BY id", (job_id,))]

    def state(self, cfg=CFG):
        self.conn.commit()
        return server.build_state(self.conn, cfg)

    # ---- never deleted, and why ----

    def test_a_rescore_removes_no_row_from_any_table(self):
        job = self.prospect()
        self.prospect("2", "Madison, WI")
        self.conn.execute("INSERT INTO claude_runs (job_id, ts, kind, ok) VALUES (?, ?, 'triage', 0)", (job, store.now()))
        self.conn.execute("INSERT INTO mail_alerts (message_id, ts, job_id) VALUES ('m1', ?, ?)", (store.now(), job))
        # Left out by older filters, in every way a newer scoring reads again.
        for sid, reason, title in (("8", "location", "Principal Firmware Engineer"), ("9", "title", "Principal Firmware Engineer")):
            self.conn.execute("INSERT INTO rejected (source_key, source_id, reason, ts, company, title, location) "
                              "VALUES ('greenhouse:acme', ?, ?, ?, 'Acme', ?, 'Madison, WI')", (sid, reason, store.now(), title))
        for version in (score.VERSION, 0):
            with self.subTest(scored_by=version):
                store.set_meta(self.conn, store.SCORING_VERSION, str(version))
                before = tables(self.conn)
                discover.rescore(self.conn, NO_REMOTE)
                after = tables(self.conn)
                self.assertEqual({name: count for name, count in before.items() if after[name] < count}, {})
        self.assertEqual(self.conn.execute("SELECT job_id FROM claude_runs").fetchone()[0], job)
        self.assertEqual(self.conn.execute("SELECT job_id FROM mail_alerts").fetchone()[0], job)

    def test_what_a_newer_scoring_reads_again_waits_for_the_next_check(self):
        # A rescore by hand first: the next check still reads again what the older scoring left out near home.
        self.conn.execute("INSERT INTO rejected (source_key, source_id, reason, ts, company, title, location) "
                          "VALUES ('greenhouse:acme', '8', 'location', ?, 'Acme', 'Principal Firmware Engineer', 'Madison, WI')", (store.now(),))
        store.set_meta(self.conn, store.SCORING_VERSION, str(score.AREA_VERSION - 1))
        discover.rescore(self.conn, GREENHOUSE)
        self.assertEqual(tables(self.conn)["rejected"], 1)
        with mock.patch.object(sources, "greenhouse_detail", side_effect=lambda board, company, sid: self.posting(sid)):
            stub_feed(None, [self.posting("8")])
            stats = discover.run(self.conn, cfg=GREENHOUSE)
        self.assertEqual(stats["new"], 1)

    def test_one_left_out_as_a_plural_or_in_a_list_of_towns_is_read_again_once_the_scoring_is_newer(self):
        self.plurals_and_lists_left_out_by(score.VERSION, VERSION=score.VERSION + 1, OTHER_TITLE_VERSION=score.VERSION + 1)

    def test_and_so_is_one_left_out_before_this_scoring(self):
        self.plurals_and_lists_left_out_by(15)  # The last that took neither, with the numbers as they are.

    def plurals_and_lists_left_out_by(self, version, **raised):
        cfg = {**GREENHOUSE, "scoring": {**GREENHOUSE["scoring"], "exclude_titles": []}, "track": [{"name": "Jobs", "titles": ["registered nurse"], "needs_level": False}],
               "location": {**GREENHOUSE["location"], "local": [], "places": ["Madison, WI"]}}
        found = [self.posting("7", "Registered Nurses - ICU"), self.posting("8", "Registered Nurse", "Dallas/Madison"),
                 self.posting("9", "Registered Nursery Aide"), self.posting("10", "Registered Nurse", "Dallas, TX")]
        for posting, reason in zip(found, ("title", "location", "title", "location"), strict=True):
            self.conn.execute("INSERT INTO rejected (source_key, source_id, reason, ts, company, title, location) VALUES ('greenhouse:acme', ?, ?, ?, 'Acme', ?, ?)",
                              (posting.source_id, reason, store.now(), posting.title, posting.location))
        store.set_meta(self.conn, store.SCORING_VERSION, str(version))
        store.set_meta(self.conn, discover.LEFT_OUT_VERSION, str(version))
        store.set_meta(self.conn, discover.LEFT_OUT_SETTINGS, score.settings_used(cfg))  # No change to these brings it back.
        with mock.patch.object(sources, "greenhouse_detail", side_effect=lambda board, company, sid: next(p for p in found if p.source_id == sid)), \
                mock.patch.multiple(score, **{"VERSION": score.VERSION, **raised}):
            stub_feed(None, found)
            discover.run(self.conn, cfg=cfg)
        self.assertEqual({row[0] for row in self.conn.execute("SELECT source_id FROM jobs")}, {"7", "8"})

    def posting(self, sid, title="Principal Firmware Engineer", location="Madison, WI", desc=DESCRIPTION):
        return sources.Posting("greenhouse:acme", sid, "Acme", title, location, "", f"https://boards.greenhouse.io/acme/jobs/{sid}", desc)

    def test_one_that_stops_passing_is_passed_over_with_the_reason(self):
        job = self.prospect()
        done = discover.rescore(self.conn, NO_REMOTE)
        self.assertEqual({key: done[key] for key in ("kept", "dropped", "held", "back")}, {"kept": 0, "dropped": 1, "held": 0, "back": 0})
        row = self.job(job)
        self.assertEqual((row["status"], row["left_out"]), ("passed", "location"))
        self.assertEqual(self.kinds(job)[-1], ("left_out", "location"))
        # Asked again with nothing changed, it says nothing twice.
        self.assertEqual(discover.rescore(self.conn, NO_REMOTE)["dropped"], 0)
        self.assertEqual(len(self.kinds(job)), 2)

    def test_it_comes_back_by_itself_and_can_be_left_out_again(self):
        job = self.prospect()
        discover.rescore(self.conn, NO_REMOTE)
        self.assertEqual(discover.rescore(self.conn, CFG)["back"], 1)
        row = self.job(job)
        self.assertEqual((row["status"], row["left_out"], row["closed_out_at"]), ("new", None, None))
        self.assertEqual(self.kinds(job)[-1][0], "let_in")
        # Coming back was Pyrite's doing, so it isn't held as one you acted on.
        self.assertEqual(discover.rescore(self.conn, NO_REMOTE)["dropped"], 1)

    def test_one_whose_posting_came_down_comes_back_closed(self):
        job = self.prospect()
        discover.rescore(self.conn, NO_REMOTE)
        self.conn.execute("UPDATE jobs SET posting_closed_at = ? WHERE id = ?", (store.now(), job))
        discover.rescore(self.conn, CFG)
        self.assertEqual((self.job(job)["status"], self.job(job)["left_out"]), ("closed", None))
        discover._reopen_if_closed(self.conn, self.job(job), store.now())
        self.assertEqual(self.job(job)["status"], "new")

    def test_a_check_still_sees_its_posting_come_down(self):
        clock = Clock(self)
        with mock.patch.object(sources, "greenhouse_detail", side_effect=lambda board, company, sid: self.posting(sid, location="Remote - US")):
            stub_feed(None, [self.posting("1", location="Remote - US")])
            discover.run(self.conn, cfg=GREENHOUSE)
            tight = with_filters(GREENHOUSE, accept_remote=False)
            clock.advance()
            discover.run(self.conn, cfg=tight)
            self.assertEqual(self.job(1)["left_out"], "location")
            clock.advance()
            stub_feed(None, [self.posting("2", title="Staff Controls Engineer", desc="plc ladder controls hardware, another team")])
            stats = discover.run(self.conn, cfg=tight)
        self.assertIsNotNone(self.job(1)["posting_closed_at"])
        self.assertEqual((self.job(1)["status"], stats["closed"]), ("passed", 0))

    def test_what_you_do_with_it_keeps_it_for_good(self):
        def unpass(job):
            server.apply_action(self.conn, job, {"action": "unpass"}, CFG)

        def tailor(job):
            server.apply_action(self.conn, job, {"action": "tailor_next"}, CFG)

        def status(job):
            store.set_status(self.conn, job, "new", "Back in")

        for number, (act, ends) in enumerate(((unpass, "new"), (tailor, "shortlisted"), (status, "new"))):
            with self.subTest(act.__name__):
                job = self.prospect(f"a{number}")
                discover.rescore(self.conn, NO_REMOTE)
                self.assertTrue(server.job_detail(self.conn, job, CFG)["can_unpass"])
                act(job)
                self.assertEqual((self.job(job)["status"], self.job(job)["left_out"]), (ends, None))
                discover.rescore(self.conn, NO_REMOTE)
                self.assertEqual(self.job(job)["status"], ends)

    def test_a_pass_of_yours_stays_a_pass_when_the_filters_change(self):
        job = self.prospect()
        store.set_status(self.conn, job, "passed", "Too far")
        for cfg in (NO_REMOTE, CFG):
            discover.rescore(self.conn, cfg)
            self.assertEqual((self.job(job)["status"], self.job(job)["left_out"]), ("passed", None))

    def test_passing_on_one_that_was_left_out_makes_it_yours(self):
        job = self.prospect()
        discover.rescore(self.conn, NO_REMOTE)
        store.set_status(self.conn, job, "passed", "Not for me")
        discover.rescore(self.conn, CFG)
        self.assertEqual((self.job(job)["status"], self.job(job)["left_out"]), ("passed", None))
        self.assertTrue(server.job_detail(self.conn, job, CFG)["can_unpass"])

    def test_undo_of_tailor_puts_it_back_as_left_out(self):
        job = self.prospect()
        discover.rescore(self.conn, NO_REMOTE)
        before = tracking.before_change(self.conn, job)
        server.apply_action(self.conn, job, {"action": "tailor_next"}, CFG)
        tracking.keep_undo(self.conn, job, before)
        tracking.undo(self.conn, job)
        self.assertEqual((self.job(job)["status"], self.job(job)["left_out"]), ("passed", "location"))
        self.assertEqual(discover.rescore(self.conn, CFG)["back"], 1)

    # ---- what it's called and counted as ----

    def test_no_count_or_label_calls_it_one_you_passed_on(self):
        ours, theirs = self.prospect("1"), self.prospect("2")
        self.conn.execute("INSERT INTO briefings (ts, body, named) VALUES ('2026-01-01T00:00:00+00:00', 'Hello', ?)",
                          (json.dumps({"jobs": {str(theirs): "new"}}),))
        store.set_status(self.conn, ours, "passed", "Too far")
        discover.rescore(self.conn, NO_REMOTE)
        state = self.state()
        self.assertEqual(state["closed"], [{"label": "passed", "count": 1}, {"label": "left out by your filters", "count": 1}])
        self.assertEqual(state["briefing"]["since"], {"passed": 1})
        self.assertEqual([changed["now"] for changed in state["briefing"]["changed"]], ["left out by your filters"])
        by_id = {job["id"]: job for job in state["jobs"]}
        self.assertEqual((by_id[theirs]["left_out"], by_id[theirs]["closing_note"]), ("location", "Left out by your filters: location"))
        self.assertEqual((by_id[ours]["left_out"], by_id[ours]["closing_note"]), (None, "Too far"))

    def test_the_numbers_from_what_your_filters_take_leave_it_out(self):
        self.prospect(track="Embedded", location_kind="local", comp="$150,000 - $180,000")
        self.conn.execute("UPDATE jobs SET track = ?", (CFG["track"][0]["name"],))
        before = (signals.context(self.conn, CFG, tracking.date.today()).local.total(),
                  coverage.by_track(self.conn, CFG, "")[0]["postings"])
        self.assertEqual(before, (1, 1))
        self.conn.execute("UPDATE jobs SET status = 'passed', left_out = 'location'")
        self.assertEqual((signals.context(self.conn, CFG, tracking.date.today()).local.total(),
                          coverage.by_track(self.conn, CFG, "")[0]["postings"]), (0, 0))
        with mock.patch.object(market, "history", side_effect=lambda jobs, *rest: len(jobs)):
            self.assertEqual({row["seen"] for row in market.view(self.conn, {"promote": {"industry": [{"name": "Robotics"}]}})["industries"]}, {0})

    def test_the_boards_count_and_the_profiles_sample_still_have_it(self):
        self.prospect()
        discover.rescore(self.conn, NO_REMOTE)
        self.assertEqual(discover._left_out_of(self.conn, "greenhouse:acme", ["1"], store.now()), {"location": 1})
        found = discover.left_out_sample(self.conn, "location", CFG, NO_REMOTE)
        self.assertEqual((found["total"], found["let_in_count"]), (1, 1))

    def test_rescore_now_is_offered_when_it_would_bring_one_back(self):
        self.prospect()
        discover.rescore(self.conn, NO_REMOTE)
        self.assertEqual(discover.rescore_due(self.conn, NO_REMOTE), {"total": 0, "changed": 0, "dropped": 0, "held": 0})
        self.assertEqual(discover.rescore_due(self.conn, CFG), {"total": 1, "changed": 1, "dropped": 0, "held": 0})

    # ---- a new listing of one ----

    def test_a_new_listing_that_matches_one_is_judged_by_its_own_place(self):
        clock = Clock(self)
        cfg = with_filters(GREENHOUSE, accept_remote=False)
        with mock.patch.object(sources, "greenhouse_detail", side_effect=lambda board, company, sid: self.posting(sid)):
            stub_feed(None, [self.posting("1")])
            discover.run(self.conn, cfg=cfg)
            self.conn.execute("UPDATE jobs SET location = 'Remote - US', location_kind = 'remote'")
            self.conn.execute("UPDATE listings SET location = 'Remote - US'")
            discover.rescore(self.conn, cfg)
            self.assertEqual(self.job(1)["left_out"], "location")
            clock.advance()
            # The same text in a place the filters still leave out changes nothing, and one near home brings it back.
            stub_feed(None, [self.posting("1", location="Remote - US"), self.posting("2", location="Remote - US")])
            discover.run(self.conn, cfg=cfg)
            self.assertEqual(self.job(1)["left_out"], "location")
            clock.advance()
            stub_feed(None, [self.posting("1", location="Remote - US"), self.posting("3")])
            stats = discover.run(self.conn, cfg=cfg)
        row = self.job(1)
        self.assertEqual((row["status"], row["left_out"], row["location"], row["location_kind"]), ("new", None, "Madison, WI", "local"))
        self.assertTrue(row["url"].endswith("/3"))
        self.assertEqual((tables(self.conn)["jobs"], stats["reposted"], row["reposts"]), (1, 0, 0))

    def test_adding_it_yourself_brings_it_back_for_good(self):
        job = self.prospect(url="https://boards.greenhouse.io/acme/jobs/1")
        discover.rescore(self.conn, NO_REMOTE)
        made = postings.add_posting(self.conn, NO_REMOTE, {"company": "Acme", "title": "Principal Firmware Engineer",
                                                           "url": "https://boards.greenhouse.io/acme/jobs/1"})
        self.assertEqual((made["id"], made["status"]), (job, "new"))
        discover.rescore(self.conn, NO_REMOTE)
        self.assertEqual(self.job(job)["status"], "new")
        # Another link to a role that was left out is a posting of its own, as when a rescore dropped the first.
        discover.rescore(self.conn, CFG)
        other = self.prospect("7", title="Staff Firmware Engineer")
        discover.rescore(self.conn, NO_REMOTE)
        made = postings.add_posting(self.conn, NO_REMOTE, {"company": "Acme", "title": "Staff Firmware Engineer", "url": "https://example.com/7"})
        self.assertNotEqual(made["id"], other)


class EveryWayIn(unittest.TestCase):
    """`pyrite rescore`, Rescore now and a board check's own, on a workspace's own database."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root, self.db = Path(tmp.name), Path(tmp.name) / "data" / "pyrite.db"
        for patcher in (mock.patch.object(store, "ROOT", self.root), mock.patch.object(store, "DB_PATH", self.db),
                        mock.patch.object(store, "IS_EXAMPLE", False), mock.patch.object(server, "load_config", return_value=NO_REMOTE),
                        mock.patch.object(discover, "load_config", return_value=NO_REMOTE),
                        mock.patch.object(cli, "load_config", return_value={**NO_REMOTE, "watch": {}}),
                        mock.patch.object(cli, "_held", return_value=False)):
            patcher.start()
            self.addCleanup(patcher.stop)
        with closing(store.connect()) as conn:
            ts = store.now()
            for sid, location in (("1", "Madison, WI"), ("2", "Remote - US")):
                conn.execute("INSERT INTO jobs (source_key, source_id, company, title, location, description, first_seen, last_seen, status, "
                             "status_changed_at) VALUES ('greenhouse:acme', ?, 'Acme', 'Principal Firmware Engineer', ?, ?, ?, ?, 'new', ?)",
                             (sid, location, DESCRIPTION, ts, ts, ts))
            discover.rescore(conn, CFG)

    def command(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        code = 0
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                cli.main(list(argv))
            except SystemExit as stop:
                code = stop.code
        return out.getvalue(), code

    def a_run(self, kind="claude"):
        with closing(store.connect()) as conn:
            return tasks.begin(conn, kind, here=True)

    def statuses(self):
        with closing(store.connect()) as conn:
            return [tuple(row) for row in conn.execute("SELECT status, left_out FROM jobs ORDER BY id")]

    def check(self):
        with closing(store.connect()) as conn:
            return discover.rescore_if_outdated(conn, NO_REMOTE)

    def test_all_three_copy_first_and_remove_nothing(self):
        for name, way in (("rescore", lambda: self.command("rescore")), ("button", lambda: server._rescore_now({})), ("check", self.check)):
            with self.subTest(name):
                with closing(store.connect()) as conn:
                    conn.execute("UPDATE jobs SET status = 'new', left_out = NULL")
                    store.set_meta(conn, store.SCORING_SETTINGS, "others")
                    conn.commit()
                    before = tables(conn)
                copies = len(backup.copies(self.root))
                way()
                self.assertEqual(len(backup.copies(self.root)), copies + 1)
                with closing(store.connect()) as conn:
                    after = tables(conn)
                self.assertEqual({table for table, count in before.items() if after[table] < count}, set())
                self.assertEqual(self.statuses(), [("new", None), ("passed", "location")])

    def test_a_checks_own_copies_first_though_it_leaves_nothing_out(self):
        with closing(store.connect()) as conn:
            store.set_meta(conn, store.SCORING_SETTINGS, "others")
            done = discover.rescore_if_outdated(conn, CFG)
        assert done is not None
        self.assertEqual((done["dropped"], done["backup"]), (0, backup.copies(self.root)[0]["name"]))

    def test_the_command_names_the_copy(self):
        self.assertIn(backup.copies(self.root)[0]["name"] if backup.copies(self.root) else "data/backups/", self.said("rescore"))

    def said(self, *argv):
        with mock.patch.object(cli, "_on_terminal", return_value=True):
            return self.command(*argv)[0]

    def test_no_copy_no_change(self):
        for failure in (ValueError("The copy didn't check out."), PermissionError(13, "Permission denied")):
            with self.subTest(type(failure).__name__), mock.patch.object(backup, "make", side_effect=failure):
                self.assertEqual(list(self.check() or ()), ["put_off"])
                self.assertNotIn(self.command("rescore")[1], (0, None))
                with self.assertRaises(ValueError):
                    server._rescore_now({})
                self.assertEqual(self.statuses(), [("new", None), ("new", None)])
                with closing(store.connect()) as conn:
                    self.assertIsNone(tasks.going(conn))

    def test_the_commands_wait_for_any_run_and_name_it(self):
        for kind, label in (("claude", "Claude run"), ("sweep", "board check"), ("rescore", "rescore")):
            task = self.a_run(kind)
            for command in ("rescore", "discover"):
                with self.subTest(command=command, going=kind), mock.patch.object(discover, "run") as ran:
                    said, code = self.command(command)
                    self.assertIn(f"A {label} is going", str(code))
                    ran.assert_not_called()
            with closing(store.connect()) as conn:
                tasks._finish(conn, task, True, "")
        self.assertEqual((self.statuses(), backup.copies(self.root)), ([("new", None), ("new", None)], []))

    def test_both_show_as_runs_themselves(self):
        going = []

        def look(*args, **kw):
            with closing(store.connect()) as conn:
                going.append(tasks.going(conn))
                going.append(tasks.refusal(conn, tasks.CLAUDE) or "")
            raise KeyboardInterrupt

        with mock.patch.object(discover, "rescore", side_effect=look), mock.patch.object(discover, "run", side_effect=look):
            for command in ("rescore", "discover"):
                with contextlib.suppress(KeyboardInterrupt):
                    self.command(command)
        self.assertEqual((going[0], going[2]), ("rescore", "board check"))
        self.assertIn("rescore is already going", going[1])
        # Stopped, neither is left looking as if it were going.
        with closing(store.connect()) as conn:
            self.assertIsNone(tasks.going(conn))
            self.assertEqual({kind: run["state"] for kind, run in tasks.latest(conn).items()}, {"rescore": "failed", "sweep": "failed"})

    def test_the_page_starts_no_rescore_by_the_run_button(self):
        with closing(store.connect()) as conn, self.assertRaises(ValueError):
            tasks.start(conn, "rescore")


if __name__ == "__main__":
    unittest.main()
