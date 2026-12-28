"""Signing in to Claude from Pyrite (signin.py): when Claude counts as signed out, the one sign-in at a time, the page a
scheduled run opens once, and what's done again after. A stand-in for Claude Code answers throughout: no test may start a
real `auth login`."""
import json
import os
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock as mock
from datetime import UTC, datetime, timedelta
from pathlib import Path

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.
from support import CFG, CODE_ROOT, ClaudeRun, OnThePage

from pyrite import claude_code, doctor, health, interviews, launch, mail, notices, notify, options, server, signin, store, tasks, whyfailed

GMAIL = {**CFG, "inbox": {**CFG.get("inbox", {}), "source": "gmail"}, "dashboard": {**CFG.get("dashboard", {}), "notify_run": True}}
SIGNED_OUT = "Not logged in · Please run /login"


def iso(**ago):
    return (datetime.now(UTC) - timedelta(**ago)).isoformat(timespec="seconds")


def ends(**ahead):
    return (datetime.now(UTC) + timedelta(**ahead)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def status(logged=True, until=None, how="claude.ai", **more):
    return {"loggedIn": logged, "authMethod": how if logged else "none", "apiProvider": "firstParty", "loginExpiresAt": until, **more}


class SignIn(ClaudeRun):
    """A workspace that isn't the demo, whose Claude Code says what `self.says` holds."""

    def setUp(self):
        super().setUp()
        self.real_login = claude_code.login
        self.says, self.sent, self.workers = status(until=ends(days=20)), [], []
        self.asked = 0

        def login(claude):
            self.asked += 1
            claude_code._login_seen = (time.monotonic(), self.says, store.now())
            return self.says
        for target, name, value in ((claude_code, "login", login), (claude_code, "_login_seen", None),
                                    (claude_code, "find_claude", lambda: "/opt/claude"),
                                    # Its own name for it, or the page tells of this computer's Claude Code.
                                    (doctor, "find_claude", lambda: "/opt/claude"), (store, "IS_EXAMPLE", False),
                                    (notify, "send", lambda *a, **kw: self.sent.append(a[0]) or True),
                                    (claude_code, "spawn_worker", lambda *a, cwd: self.workers.append(a) or 1)):
            self.patch(target, name, value)
        quiet = mock.patch.dict(os.environ)
        quiet.start()
        self.addCleanup(quiet.stop)
        os.environ.pop(notify.QUIET, None)

    def patch(self, target, name, value):
        patcher = mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def call(self, ok, said="", ago=0, kind="triage"):
        """One call to Claude, `ago` minutes ago, that worked or was refused with `said`."""
        row = claude_code.record(self.conn, None, kind, {}, 1, ok=ok, said=said)
        self.conn.execute("UPDATE claude_runs SET ts = ? WHERE id = ?", (iso(minutes=ago), row))
        self.conn.commit()

    def mail_failed(self, ago=0, said=None):
        mail._fail(self.conn, said or claude_code.sign_in_help("/opt/claude"))
        self.conn.execute("UPDATE source_status SET last_run = ? WHERE source_key = ?", (iso(minutes=ago), mail.SOURCE_KEY))
        self.conn.commit()

    def run_failed(self, kind=tasks.CLAUDE, said=SIGNED_OUT, day=0):
        at = (datetime.now().astimezone() - timedelta(days=day)).astimezone(UTC).isoformat(timespec="seconds")
        self.conn.execute("INSERT INTO tasks (kind, started_at, updated_at, finished_at, ok, detail, problem) VALUES (?, ?, ?, ?, 0, 'x', ?)",
                          (kind, at, at, at, json.dumps(whyfailed.outcome(said, datetime.now()))))
        self.conn.commit()

    def by_itself(self, cfg=GMAIL, since=None):
        """As a scheduled run that the sign-out stopped ends, or with `since` one that began then and failed for nothing."""
        return signin.by_itself(self.conn, cfg, since or iso(), since is None)

    def out(self):
        return signin.look(self.conn).out

    def token(self):
        return json.loads(store.get_meta(self.conn, signin.WAIT))["token"]


class Wordings(unittest.TestCase):
    def test_every_way_claude_code_says_it_has_no_sign_in_is_read_as_that(self):
        for said in (SIGNED_OUT, "Not logged in · Run /status for details", "Authentication required · Sign in again to continue",
                     "Login expired · Please run /login", "Login expired · Sign in again to continue",
                     "Login reached its time limit · Please run /login",
                     "Failed to authenticate: this login reached its time limit · Sign in again to continue",
                     "Failed to authenticate: OAuth session expired and could not be refreshed",
                     "Failed to authenticate: OAuth token revoked", "API Error: 401 Invalid authentication credentials"):
            with self.subTest(said):
                self.assertEqual(whyfailed.cause(said), "signin")
        for said in (mail.SIGNED_OUT, mail.NO_CONNECTOR, "The run reached its time limit", "I wrote about login flows that expired",
                     "The signing bonus expired"):
            with self.subTest(said):
                self.assertNotEqual(whyfailed.cause(said), "signin")


class SignedOut(SignIn):
    def test_nothing_is_asked_of_claude_code_while_nothing_says_its_signed_out(self):
        self.call(True)
        self.asked = 0
        self.assertFalse(self.out())
        self.assertEqual(self.asked, 0)

    def test_a_refused_call_means_signed_out_even_where_claude_code_says_its_signed_in(self):
        # As seen on 2026-12-26: `auth status` went on saying loggedIn with a sign-in whose end had passed.
        self.call(True, ago=60)
        self.call(False, SIGNED_OUT, ago=5)
        self.assertTrue(self.out())

    def test_another_sign_in_since_is_told_by_its_end(self):
        self.call(False, SIGNED_OUT, ago=5)
        self.says = status(until=ends(days=28))
        claude_code._login_seen = None
        self.assertFalse(self.out())

    def test_a_sign_in_with_no_end_known_counts_once_claude_code_had_said_no(self):
        self.says = status(False)
        self.call(False, SIGNED_OUT, ago=5)
        self.assertTrue(self.out())
        self.says = status()
        claude_code._login_seen = None
        self.assertFalse(self.out())

    def test_a_call_that_works_settles_it(self):
        self.mail_failed(ago=30)
        self.call(False, SIGNED_OUT, ago=20)
        self.call(True, ago=1)
        self.assertFalse(self.out())

    def test_a_sign_in_whose_end_has_passed_isnt_one(self):
        self.assertFalse(claude_code.login_good(status(until=ends(days=-1))))
        self.assertTrue(claude_code.login_good(status(until=ends(days=1))))
        self.assertTrue(claude_code.login_good(status(until=None)))
        self.assertTrue(claude_code.login_good(status(until="soon")))
        self.assertTrue(claude_code.login_good(status(until=ends(days=-1), how="api_key")))
        self.assertFalse(claude_code.login_good(status(False)))

    def test_mail_stopped_by_the_gmail_connector_isnt_a_sign_out(self):
        self.mail_failed(said=mail.SIGNED_OUT)
        self.assertFalse(self.out())

    def test_a_command_pasted_in_a_terminal_is_noticed_within_a_minute(self):
        self.says = status(False)
        self.mail_failed(ago=5)
        self.assertTrue(self.out())
        self.says = status(until=ends(days=28))
        self.assertTrue(self.out(), "Asked again only once a minute.")
        claude_code._login_seen = (time.monotonic() - signin.ASK_SECONDS - 1, status(False), store.now())
        self.assertFalse(self.out())

    def test_an_api_key_offers_no_sign_in(self):
        self.says = {**status(until=None), "authMethod": "api_key"}
        self.call(False, "Invalid API key", ago=5)
        self.assertIsNone(signin.view(self.conn, GMAIL))
        with self.assertRaisesRegex(ValueError, "API key"):
            signin.start(self.conn)

    def test_the_demo_has_none_of_it(self):
        self.call(False, SIGNED_OUT)
        with mock.patch.object(store, "IS_EXAMPLE", True):
            self.assertIsNone(signin.view(self.conn, GMAIL))
            self.assertRaises(ValueError, signin.start, self.conn)
            self.assertFalse(self.by_itself())
        self.assertEqual((self.workers, self.sent), ([], []))


    def test_a_sign_in_here_is_seen_at_once_whatever_was_heard_before(self):
        # The dashboard's own last answer, up to a minute old, had To do go on saying it for that long.
        self.says = status(False)
        self.mail_failed(ago=5)
        self.assertTrue(self.out())
        self.says = status(until=ends(days=28))
        store.set_meta(self.conn, signin.SIGNED_AT, store.now())
        self.assertFalse(self.out())

    def test_renewing_early_takes_the_offer_away(self):
        self.call(True, ago=60)
        self.says = status(until=ends(days=1))
        signin.look(self.conn, fresh=True)
        self.assertTrue(signin.orders(signin.view(self.conn, GMAIL)))
        self.says = status(until=ends(days=28))
        store.set_meta(self.conn, signin.SIGNED_AT, store.now())
        self.assertIsNone(signin.view(self.conn, GMAIL))

    def test_a_run_that_asked_first_and_was_told_no_is_believed_over_an_older_answer(self):
        self.call(True, ago=60)
        store.set_meta(self.conn, signin.SIGNED_AT, iso(minutes=1))
        claude_code._login_seen = (time.monotonic(), status(until=ends(days=28)), iso(seconds=30))
        self.says = status(False)
        self.run_failed(said=claude_code.sign_in_help("/opt/claude"))
        self.assertTrue(self.out())
        state = server.build_state(self.conn, GMAIL)
        self.assertEqual(state["tasks"][tasks.CLAUDE]["problem"]["next"], "Sign in to Claude, under Act now on To do, and it runs again by itself.")

    def test_a_failure_that_says_nothing_of_the_sign_in_changes_nothing(self):
        self.call(False, SIGNED_OUT, ago=5)
        self.call(False, "Unable to connect to API (ENOTFOUND)", ago=1)
        self.assertTrue(self.out())
        self.call(False, "You've hit your session limit · resets 3pm")
        self.assertFalse(self.out(), "Claude knew whose limit it was.")

    def test_claude_code_that_doesnt_answer_is_asked_once_a_minute(self):
        self.call(False, SIGNED_OUT, ago=5)
        claude_code._login_seen = None
        with mock.patch.object(claude_code, "login", self.real_login), \
                mock.patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("claude", 30)) as asked:
            for _ in range(4):
                self.assertTrue(self.out())
        self.assertEqual(asked.call_count, 1)

    def test_claude_code_is_asked_before_the_database_is_held(self):
        other = sqlite3.connect(self.root / "t.db", timeout=0.1)
        self.addCleanup(other.close)

        def slow(claude):
            other.execute("BEGIN IMMEDIATE")
            other.rollback()
            return self.says
        with mock.patch.object(claude_code, "login", slow):
            claude_code.record(self.conn, None, "triage", {}, 1, ok=False, said=SIGNED_OUT)

    def test_someone_who_has_yet_to_use_claude_isnt_told_to(self):
        self.says = status(False)
        signin.look(self.conn, fresh=True)
        found = signin.view(self.conn, GMAIL)
        self.assertEqual((found["out"], found["used"], signin.orders(found)), (True, False, []))
        signin.start(self.conn)
        signin._put(self.conn, self.token(), state=signin.DIDNT, said="Denied")
        self.assertTrue(signin.orders(signin.view(self.conn, GMAIL)), "Once you've pressed the button, To do keeps it for you.")

    def test_claude_code_thats_gone_offers_no_sign_in(self):
        self.mail_failed(ago=5)
        with mock.patch.object(claude_code, "find_claude", lambda: None):
            self.assertIsNone(signin.view(self.conn, GMAIL))

    def test_with_an_api_key_no_words_point_at_a_button_that_isnt_there(self):
        self.says = {"loggedIn": False, "authMethod": "api_key", "apiProvider": "firstParty"}
        self.run_failed(said="Invalid API key")
        self.mail_failed(ago=1)
        state = server.build_state(self.conn, GMAIL)
        self.assertIsNone(state["sign_in"])
        self.assertIn("API key", state["tasks"][tasks.CLAUDE]["problem"]["next"])
        source = next(row for row in state["sources"] if row["source_key"] == mail.SOURCE_KEY)
        self.assertNotIn("sign_in", source)
        self.assertNotIn("The next board check reads it", source["last_error"])


class BeforeItEnds(SignIn):
    def test_its_offered_in_the_days_before_the_first_day_it_may_end(self):
        self.call(True)
        for days, offered in ((20, False), (6.5, False), (1, True), (5.5, True)):
            with self.subTest(days):
                claude_code._login_seen = (time.monotonic(), status(until=ends(days=days)), store.now())
                found = signin.orders(signin.view(self.conn, GMAIL))
                self.assertEqual(bool(found), offered)
        first = (datetime.now(UTC) + timedelta(days=5.5) - signin.EARLY).astimezone()
        self.assertEqual(found[0]["text"], f"Claude's sign-in may end {first:%A, %b} {first.day}")
        claude_code._login_seen = (time.monotonic(), status(until=ends(days=1)), store.now())
        self.assertEqual(signin.orders(signin.view(self.conn, GMAIL))[0]["text"], "Claude's sign-in may end any day now")

    def test_it_opens_no_page_by_itself(self):
        self.call(True)
        claude_code._login_seen = (time.monotonic(), status(until=ends(days=1)), store.now())
        self.assertFalse(self.by_itself())
        self.assertEqual(self.workers, [])


class ByItself(SignIn):
    def sign_out(self):
        self.call(True, ago=600)
        self.call(False, SIGNED_OUT, ago=1)

    def test_two_runs_that_find_it_open_one_page_and_send_one_notification(self):
        self.sign_out()
        self.assertTrue(self.by_itself())
        self.assertTrue(self.by_itself())
        self.assertEqual((len(self.workers), self.sent), (1, [signin.TITLE]))

    def test_the_next_morning_opens_no_other_page(self):
        self.sign_out()
        self.by_itself()
        signin._put(self.conn, self.token(), state=signin.DIDNT, said=signin.STOPPED)
        self.call(False, SIGNED_OUT)
        self.assertTrue(self.by_itself())
        self.assertEqual((len(self.workers), len(self.sent)), (1, 1))

    def test_the_next_time_its_signed_out_it_opens_again(self):
        self.sign_out()
        self.by_itself()
        store.set_meta(self.conn, signin.OPENED_AT, iso(days=28))
        signin._put(self.conn, self.token(), state=signin.WORKED)
        self.sign_out()
        self.by_itself()
        self.assertEqual(len(self.workers), 2)

    def test_someone_whose_claude_never_worked_gets_only_the_button(self):
        self.call(False, SIGNED_OUT)
        self.assertFalse(self.by_itself())
        self.assertEqual((self.workers, self.sent), ([], []))
        self.assertTrue(signin.orders(signin.view(self.conn, GMAIL)))

    def test_the_notification_switch_turns_off_the_page_too(self):
        self.sign_out()
        off = {**GMAIL, "dashboard": {health.SWITCH: False}}
        self.assertFalse(self.by_itself(off))
        self.assertEqual(self.workers, [])

    def test_a_sign_in_you_started_isnt_taken_over(self):
        self.sign_out()
        signin.start(self.conn)
        mine = self.token()
        self.assertTrue(self.by_itself())
        self.assertEqual((self.token(), len(self.workers), self.sent), (mine, 1, []))

    def test_one_that_couldnt_start_leaves_the_runs_own_notification(self):
        self.sign_out()

        def refuse(*args, cwd):
            raise OSError("no more processes")
        self.patch(claude_code, "spawn_worker", refuse)
        self.assertFalse(self.by_itself())
        self.assertFalse(self.by_itself(), "Nothing opened and nothing was said, so the run still speaks for itself.")
        self.assertEqual(self.sent, [])

    def test_a_notification_that_couldnt_go_leaves_the_runs_own(self):
        self.sign_out()
        self.patch(notify, "send", lambda *a, **kw: False)
        self.assertFalse(self.by_itself())
        self.assertFalse(self.by_itself())
        self.assertEqual(len(self.workers), 1)

    def test_a_sign_in_thats_refused_in_turn_is_said_again(self):
        self.call(True, ago=6000)
        self.call(False, SIGNED_OUT, ago=3000)
        self.by_itself()
        for key, ago in ((signin.OPENED_AT, 2999), (signin.TOLD_AT, 2999), (signin.SIGNED_AT, 2900)):
            store.set_meta(self.conn, key, iso(minutes=ago))
        signin._put(self.conn, self.token(), state=signin.WORKED, at=iso(minutes=2900))
        self.assertFalse(self.out())
        self.call(False, SIGNED_OUT, ago=1)
        self.assertTrue(self.by_itself())
        self.assertEqual((len(self.workers), len(self.sent)), (2, 2))

    def test_a_run_that_failed_for_something_else_says_so_itself(self):
        self.sign_out()
        for _ in range(2):
            with mock.patch.object(tasks, "_sweep", side_effect=RuntimeError("the disk is on fire")):
                tasks.run(self.conn, GMAIL, self.begin(tasks.SWEEP), by_itself=True)
        self.assertEqual((self.workers, self.sent), ([], ["Pyrite: the board check didn't finish"] * 2))

    def test_a_board_check_that_asked_claude_for_nothing_opens_no_page(self):
        self.sign_out()
        with mock.patch.object(tasks, "_sweep", return_value="Read."), mock.patch.object(tasks, "_after_pan"):
            tasks.run(self.conn, CFG, self.begin(tasks.SWEEP), by_itself=True)
        self.assertEqual((self.workers, self.sent), ([], []))

    def begin(self, kind):
        self.conn.execute("INSERT INTO tasks (kind, started_at, updated_at, detail) VALUES (?, ?, ?, 'Starting')", (kind, iso(), iso()))
        self.conn.commit()
        return self.conn.execute("SELECT MAX(id) FROM tasks").fetchone()[0]

    def daily_run(self, by_itself):
        self.call(True, ago=600)
        task = self.begin(tasks.CLAUDE)

        def refused(conn, cfg, report, stop):
            claude_code.record(conn, None, "triage", {}, 1, ok=False, said=SIGNED_OUT)
            err = RuntimeError("x")
            err.problem = whyfailed.outcome(SIGNED_OUT, datetime.now())
            raise err
        with mock.patch("pyrite.daily.run", refused):
            tasks.run(self.conn, GMAIL, task, by_itself=by_itself)

    def test_a_scheduled_run_tells_only_of_the_sign_in(self):
        self.daily_run(True)
        self.assertEqual((len(self.workers), self.sent), (1, [signin.TITLE]))
        self.call(False, SIGNED_OUT)
        self.call(False, SIGNED_OUT)
        health.watch(self.conn, GMAIL)
        self.assertEqual(self.sent, [signin.TITLE])

    def test_a_run_you_pressed_opens_no_page(self):
        self.daily_run(False)
        self.assertEqual(self.workers, [])
        self.assertNotIn(signin.TITLE, self.sent)
        self.assertTrue(self.sent)

    def test_a_board_check_that_couldnt_read_mail_opens_it(self):
        self.call(True, ago=600)
        task = self.begin(tasks.SWEEP)

        def sweep(conn, cfg, task_id, stop):
            self.mail_failed()
            return "Read."
        self.says = status(False)
        with mock.patch.object(tasks, "_sweep", sweep), mock.patch.object(tasks, "_after_pan"):
            self.assertTrue(tasks.run(self.conn, GMAIL, task, by_itself=True))
        self.assertEqual((len(self.workers), self.sent), (1, [signin.TITLE]))


class Afterwards(SignIn):
    def test_mail_and_todays_run_are_done_again(self):
        self.mail_failed(ago=30)
        self.run_failed()
        self.assertEqual(signin.stopped(self.conn), ["mail", "run"])

        def check(conn, cfg):
            conn.execute("UPDATE source_status SET last_error = NULL")
            return {"state": "ok"}
        with mock.patch.object(mail, "check", side_effect=check) as read, mock.patch.object(tasks, "start") as started, \
                mock.patch.object(notices, "mail_found"):
            signin.again(self.conn, GMAIL)
        read.assert_called_once()
        started.assert_called_once_with(self.conn, tasks.CLAUDE)

    def test_a_mail_check_that_breaks_still_leaves_the_run_to_start(self):
        self.mail_failed(ago=30)
        self.run_failed()
        with mock.patch.object(mail, "check", side_effect=RuntimeError("odd")), mock.patch.object(tasks, "start") as started:
            signin.again(self.conn, GMAIL)
        started.assert_called_once()

    def test_a_run_from_another_day_paused_or_failed_for_something_else_isnt(self):
        self.run_failed(day=1)
        self.assertEqual(signin.stopped(self.conn), [])
        self.run_failed(said="API Error: 529 overloaded")
        self.assertEqual(signin.stopped(self.conn), [])
        self.run_failed()
        self.assertEqual(signin.stopped(self.conn), ["run"])
        with mock.patch.object(interviews, "paused", return_value={"until": None}):
            self.assertEqual(signin.stopped(self.conn), [])

    def test_a_batch_you_pressed_isnt(self):
        self.run_failed(kind=tasks.TAILOR)
        self.assertEqual(signin.stopped(self.conn), [])

    def test_the_health_check_is_well_again_once_youve_signed_in(self):
        self.call(True, ago=9)
        for _ in range(3):
            self.call(False, SIGNED_OUT, ago=5)
        check = lambda: next(c for c in health.report(self.conn, GMAIL)["checks"] if c["id"] == "claude")
        self.assertEqual(check()["state"], health.FAIL)
        store.set_meta(self.conn, signin.SIGNED_AT, store.now())
        self.assertEqual(check()["state"], health.OK)


STAND_IN = """#!{python}
import json, os, pathlib, sys, time
here = pathlib.Path(__file__).parent
if sys.argv[1:] == ["auth", "status"]:
    print((here / "status").read_text())
elif sys.argv[1:] == ["auth", "login"]:
    (here / "logins").open("a").write(str(os.getpid()) + "\\n")
    print("Opening browser to sign in…\\nIf the browser didn't open, visit:\\nhttps://example.test/oauth?x=1\\nPaste code here if prompted > ", end="", flush=True)
    while not (here / "answer").exists():
        time.sleep(0.05)
    said = (here / "answer").read_text()
    if said:
        print(said, file=sys.stderr)
        sys.exit(1)
    (here / "status").write_text((here / "next").read_text())
"""


@unittest.skipIf(os.name == "nt", "The stand-in is a script a Unix shell starts.")
class Worker(SignIn):
    """The worker itself, against a stand-in program that waits for its answer as Claude Code does."""

    def setUp(self):
        super().setUp()
        self.bin = Path(tempfile.mkdtemp(dir=self.tmp.name))
        self.claude_path = self.bin / "claude"
        self.claude_path.write_text(STAND_IN.format(python=sys.executable), encoding="utf-8")
        self.claude_path.chmod(self.claude_path.stat().st_mode | stat.S_IXUSR)
        (self.bin / "next").write_text(json.dumps(status(until=ends(days=28), email="a@example.test")), encoding="utf-8")
        self.set(status(False))
        self.patch(claude_code, "find_claude", lambda: str(self.claude_path))
        self.patch(claude_code, "login", self.ask)
        self.patch(store, "DB_PATH", self.root / "t.db")
        self.patch(signin, "ANSWER_SECONDS", 0.05)
        self.waits = []

    def tearDown(self):
        self.answer("Couldn't log in: over")
        for worker in self.waits:
            worker.join(20)
        super().tearDown()

    def set(self, said):
        (self.bin / "status").write_text(json.dumps(said), encoding="utf-8")

    def ask(self, claude):
        found = json.loads(subprocess.run([claude, "auth", "status"], capture_output=True, text=True).stdout)
        claude_code._login_seen = (time.monotonic(), found, store.now())
        return found

    def answer(self, said=""):
        (self.bin / "answer").write_text(said, encoding="utf-8")

    def logins(self):
        path = self.bin / "logins"
        return path.read_text().split() if path.exists() else []

    def begin(self):
        """Start one and run its worker in a thread. Returns the thread, once the page is open."""
        signin.start(self.conn)
        before = len(self.logins())
        worker = threading.Thread(target=signin.run, args=(self.workers[-1][1],))
        worker.start()
        self.waits.append(worker)
        until = time.monotonic() + 15
        while len(self.logins()) == before and time.monotonic() < until:
            time.sleep(0.02)
        self.assertEqual(len(self.logins()), before + 1)
        return worker

    def view(self):
        return signin.view(self.conn, GMAIL)

    def test_approval_clears_it_and_starts_what_was_stopped(self):
        self.mail_failed(ago=5)
        worker = self.begin()
        self.assertEqual(self.view()["state"], "waiting")
        self.answer()
        worker.join(20)
        found = self.view()
        self.assertEqual((found["out"], found["state"], found["again"], found["account"]), (False, "done", ["mail"], "a@example.test"))
        self.assertEqual(signin.orders(found), [])
        self.assertEqual(self.workers[-1], (signin.COMMAND, "again"))

    def test_a_refusal_says_why_and_leaves_it_signed_out(self):
        self.mail_failed(ago=5)
        worker = self.begin()
        self.answer("Couldn't log in: No authorization code received")
        worker.join(20)
        found = self.view()
        self.assertEqual((found["out"], found["state"], found["said"]), (True, "failed", "the page wasn't approved"))
        self.assertTrue(found["command"].endswith("auth login"))

    def test_a_second_press_ends_the_first_wait(self):
        first = self.begin()
        second = self.begin()
        first.join(20)
        self.assertFalse(first.is_alive())
        old, new = self.logins()
        self.assertIsNone(launch.process_started(int(old)))
        self.assertIsNotNone(launch.process_started(int(new)))
        self.assertEqual(self.view()["state"], "waiting")
        self.answer()
        second.join(20)
        self.assertEqual(self.view()["state"], "done")

    def test_signing_in_some_other_way_ends_the_wait(self):
        self.patch(signin, "OTHER_WAY_SECONDS", 0)
        self.mail_failed(ago=5)
        worker = self.begin()
        self.set(status(until=ends(days=28)))
        worker.join(20)
        self.assertEqual((self.view()["state"], self.view()["out"]), ("done", False))
        self.assertIsNone(launch.process_started(int(self.logins()[0])))

    def with_a_browser(self):
        """The stand-in opens a browser of its own first, which stays open and holds whatever output it was given."""
        told = STAND_IN.format(python=sys.executable).replace('    (here / "logins")', """    import subprocess
    (here / "browser").write_text(str(subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"]).pid))
    (here / "logins")""")
        self.claude_path.write_text(told, encoding="utf-8")

    def end_browser(self):
        pid = int((self.bin / "browser").read_text())
        going = launch.process_started(pid) is not None
        os.kill(pid, 9)
        return going

    def test_approval_is_seen_while_the_browser_it_opened_stays_open(self):
        self.with_a_browser()
        self.mail_failed(ago=5)
        worker = self.begin()
        self.answer()
        worker.join(10)
        self.assertFalse(worker.is_alive())
        self.assertEqual(self.view()["state"], "done")
        self.assertTrue(self.end_browser())

    def test_opening_the_page_again_leaves_the_browser_open(self):
        self.with_a_browser()
        first = self.begin()
        pid = int((self.bin / "browser").read_text())
        self.begin()
        first.join(20)
        self.assertIsNotNone(launch.process_started(pid))
        os.kill(pid, 9)
        self.end_browser()

    def test_an_update_during_the_wait_still_starts_what_was_stopped(self):
        self.mail_failed(ago=5)
        worker = self.begin()
        with mock.patch.object(signin, "stopped", side_effect=ImportError("new files under old code")):
            self.answer()
            worker.join(20)
        self.assertEqual((self.view()["state"], self.workers[-1]), ("done", (signin.COMMAND, "again")))

    def test_a_sign_in_elsewhere_is_seen_when_only_claude_code_had_said_no(self):
        self.patch(signin, "OTHER_WAY_SECONDS", 0)
        claude_code._login_seen = None
        worker = self.begin()
        self.set(status(until=ends(days=28)))
        worker.join(20)
        self.assertEqual(self.view()["state"], "done")

    def test_a_wait_that_ran_out_offers_another(self):
        self.mail_failed(ago=5)
        worker = self.begin()
        self.patch(signin, "LIMIT", timedelta(0))  # Only once the page is open, which takes a busy computer a while.
        worker.join(20)
        self.patch(signin, "LIMIT", timedelta(hours=24))
        self.assertEqual((self.view()["state"], self.view()["said"], self.view()["stopped"]), ("failed", signin.STOPPED, True))

    def test_a_worker_thats_gone_is_never_said_to_wait(self):
        self.mail_failed(ago=5)
        signin.start(self.conn)
        gone = subprocess.Popen([sys.executable, "-c", ""])
        gone.wait()
        signin._put(self.conn, self.token(), pid=gone.pid, pid_started="long ago")
        self.assertEqual((self.view()["state"], self.view()["said"]), ("failed", signin.STOPPED))

    def test_an_old_failure_says_nothing_of_a_new_sign_out(self):
        self.mail_failed(ago=5)
        signin.start(self.conn)
        signin._put(self.conn, self.token(), state=signin.DIDNT, said="Denied", at=iso(days=28))
        self.assertEqual((self.view()["state"], self.view()["said"]), ("", ""))


class NoRealSignIn(ClaudeRun):
    def test_nothing_the_tests_start_can_sign_in(self):
        # Whatever a test starts inherits it, as the notifications' own test holds.
        self.assertTrue(os.environ.get(notify.QUIET))
        with mock.patch.object(store, "IS_EXAMPLE", False), mock.patch.object(claude_code, "spawn_worker") as spawned:
            with self.assertRaisesRegex(ValueError, "turned off"):
                signin.start(self.conn)
        spawned.assert_not_called()

    def test_the_worker_refuses_too(self):
        out = subprocess.run([sys.executable, str(CODE_ROOT / "tools" / "pyrite.py"), "sign-in", "x", "--worker"], capture_output=True, text=True,
                             timeout=60)
        self.assertNotEqual(out.returncode, 0)
        with mock.patch.object(subprocess, "Popen") as started:
            self.assertFalse(signin.run("x"))
        started.assert_not_called()


class OnTheDashboard(OnThePage, SignIn):
    def test_the_button_on_to_do_waits_with_you_and_says_when_its_done(self):
        self.says = status(False)
        self.mail_failed(ago=5)

        def look(page, dialogs):
            item = "#orders li:has-text('Claude is signed out')"
            page.wait_for_selector(item)
            said = page.text_content(item)
            page.click(f"{item} button.sign-in")
            page.wait_for_selector(f"{item} >> text=Approve the page that opened in your browser.")
            again = page.text_content(f"{item} button.sign-in")
            self.says = status(until=ends(days=28))
            claude_code._login_seen = None
            signin._put(self.conn, self.token(), state=signin.WORKED, at=store.now(), again=["mail"], account="")
            page.evaluate("refresh()")
            page.wait_for_selector("#toast:has-text('Signed in to Claude. Checking mail again.')")
            return said, again, page.locator(item).count()
        said, again, left = self.on_page(look, cfg=GMAIL)
        self.assertIn("Sign in, so Pyrite can read mail, judge postings and write drafts.", said)
        self.assertNotIn("auth login", said)
        self.assertEqual((again, left), ("Open the page again", 0))

    def test_every_place_it_shows_has_the_button_and_the_command_only_where_its_wanted(self):
        self.says = status(False)
        self.mail_failed(ago=5)

        def look(page, dialogs):
            page.wait_for_selector("#orders button.sign-in")
            page.click("#status")
            pop = page.text_content("#health"), page.locator("#health button.sign-in").count()
            page.evaluate("toggleStatus(false); showTab('sources')")
            page.wait_for_selector("#view-sources button.sign-in")
            source = page.text_content("#view-sources tr:has(button.sign-in)")
            page.evaluate("location.hash = '#settings/claude'")
            page.wait_for_selector(".connection button.sign-in")
            return pop, source, page.text_content(".connection:has(button.sign-in)")
        with mock.patch.object(options, "_claude_seen", None):
            (pop, buttons), source, connection = self.on_page(look, cfg=GMAIL)
        self.assertIn("Claude is signed out.", pop)
        self.assertEqual(buttons, 1)
        self.assertIn("no mail was read", source)
        self.assertNotIn("auth login", pop + source)
        self.assertIn("auth login", connection)

    def setup_done(self, look):
        """What the page says as setup ends, and what `look` finds after."""
        def ended(page, dialogs):
            page.evaluate("location.hash = '#profile'")
            page.wait_for_selector(".profile-top")
            page.evaluate("() => { profileDone = true; renderProfile(); }")
            page.wait_for_function("() => { const says = document.querySelector('.profile-setup.done'); return says && !says.textContent.includes('Checking whether'); }")
            return page.text_content(".profile-setup.done"), look(page)
        with mock.patch.object(options, "_claude_seen", None):
            return self.on_page(ended, cfg=GMAIL)

    def test_setup_ends_by_saying_what_needs_a_sign_in_and_offers_it(self):
        self.says = status(False)  # Someone who has never used Claude in Pyrite, so nothing else on the page says so.

        def look(page):
            button = ".profile-setup.done button.sign-in"
            if not page.locator(button).count():
                return None
            page.focus(button)
            page.keyboard.press("Enter")
            page.wait_for_selector(".profile-setup.done >> text=Approve the page that opened in your browser.")
            kept = page.evaluate("(button) => document.activeElement.matches(button)", button)
            self.says = status(until=ends(days=28))
            signin._put(self.conn, self.token(), state=signin.WORKED, at=store.now(), again=[], account="")
            claude_code._login_seen = None
            page.evaluate("refresh()")
            page.wait_for_selector(".profile-setup.done >> text=Pyrite can find, rank and draft for you now.")
            return kept, page.locator(button).count()
        said, pressed = self.setup_done(look)
        self.assertNotIn("draft for you now", said)
        self.assertIn("Pyrite can find and rank jobs for you now. It can't judge postings or write drafts until you sign in to Claude.", said)
        self.assertEqual(pressed, (True, 0))

    def test_setup_ends_by_saying_how_to_get_claude_code_when_it_isnt_here(self):
        self.patch(claude_code, "find_claude", lambda: None)
        self.patch(doctor, "find_claude", lambda: None)
        said, buttons = self.setup_done(lambda page: page.locator(".profile-setup.done button.sign-in").count())
        self.assertNotIn("draft for you now", said)
        self.assertIn("It can't judge postings or write drafts until Claude Code works on this computer.", said)
        self.assertIn("Install Claude Code", said)
        self.assertEqual(buttons, 0)

    def test_setup_ends_ready_when_claude_is_signed_in(self):
        said, buttons = self.setup_done(lambda page: page.locator(".profile-setup.done button.sign-in").count())
        self.assertIn("Pyrite can find, rank and draft for you now.", said)
        self.assertEqual(buttons, 0)

    def test_the_keyboards_place_stays_on_the_button(self):
        self.says = status(False)
        self.mail_failed(ago=5)

        def look(page, dialogs):
            on = {}

            def press(where):
                self.conn.execute("DELETE FROM meta WHERE key = ?", (signin.WAIT,))
                self.conn.commit()
                page.evaluate("refresh()")
                page.wait_for_selector(f"{where} button.sign-in:text-is('Sign in to Claude')")
                page.focus(f"{where} button.sign-in")
                page.keyboard.press("Enter")
                page.wait_for_selector(f"{where} >> text=Approve the page that opened in your browser.")
                page.evaluate("refresh()")  # Once more, so the place is kept through a redraw as well.
                on[where] = page.evaluate("(where) => document.activeElement.matches(where + ' button.sign-in')", where)
            press("#orders")
            page.click("#status")
            press("#health")
            page.evaluate("toggleStatus(false); showTab('sources')")
            press("#view-sources")
            page.evaluate("location.hash = '#settings/claude'")
            page.wait_for_selector(".connection button.sign-in")
            press(".connection")
            return on
        with mock.patch.object(options, "_claude_seen", None):
            on = self.on_page(look, cfg=GMAIL)
        self.assertEqual([where for where, kept in on.items() if not kept], [], on)

    def test_what_a_refused_run_said_goes_once_youre_signed_in(self):
        self.says = status(False)
        self.call(True, ago=60)
        self.call(False, SIGNED_OUT, ago=5)

        def look(page, dialogs):
            page.wait_for_selector("#orders button.sign-in")
            page.evaluate("""() => { document.body.append(h("div", { id: "refresh-error" })); claudeRefused = "Claude is signed out."; panelRefused("Couldn't start it", "Claude is signed out. Sign in to Claude, then try again.");
                              toast("Acme: Claude is signed out. Sign in to Claude, then try again."); return refresh(); }""")
            button = page.locator("#toast button.sign-in").count()
            said = page.text_content("#refresh-error")
            self.says = status(until=ends(days=28))
            store.set_meta(self.conn, signin.SIGNED_AT, store.now())
            self.conn.commit()
            page.evaluate("refresh()")
            page.wait_for_function("() => !claudeRefused")
            return button, said, page.text_content("#refresh-error"), page.locator("#toast:visible").count()
        button, said, after, toast = self.on_page(look, cfg=GMAIL)
        self.assertEqual((button, bool(said), after, toast), (1, True, "", 0))

    def test_the_item_keeps_its_width_beside_a_long_reason(self):
        self.says = status(False)
        self.mail_failed(ago=5)
        signin.start(self.conn)
        signin._put(self.conn, self.token(), state=signin.DIDNT, said="Authorization was denied " * 6)

        def look(page, dialogs):
            item = "#orders li:has(button.sign-in)"
            page.wait_for_selector(item)
            sizes = {}
            for width in (1280, 800, 390):
                page.set_viewport_size({"width": width, "height": 800})
                sizes[width] = page.evaluate("(item) => document.querySelector(item + ' .what').getBoundingClientRect().width", item)
            return sizes
        for width, room in self.on_page(look, cfg=GMAIL).items():
            self.assertGreater(room, 150, width)

    def test_a_button_thats_refused_offers_it_there(self):
        def look(page, dialogs):
            page.evaluate("api('/api/gap-chat', {}).catch((err) => { window.refusal = err.message; })")
            page.wait_for_selector("#toast button.sign-in")
            return page.evaluate("window.refusal")
        with mock.patch.dict(server.PROFILE_WRITES, {"/api/gap-chat": mock.Mock(side_effect=ValueError(claude_code.sign_in_help("/opt/claude")))}):
            said = self.on_page(look, cfg=GMAIL)
        self.assertEqual(said, "Claude is signed out. Sign in to Claude, then try again.")


if __name__ == "__main__":
    unittest.main()
