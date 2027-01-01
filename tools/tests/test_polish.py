"""Small things from walks of the tools, end to end: the words the dashboard and the commands use, and where they lead.
Each class names the issue its checklist came from."""
import argparse
import ast
import contextlib
import importlib
import io
import json
import os
import tempfile
import threading
import time
import unittest
import unittest.mock as mock
from datetime import date, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

import support
from support import CFG, Base

from pyrite import backup, checks, cli, demo, discover, doctor, interviews, launch, profile, refresh, server, store, tasks, words, worksearch, workspace
from pyrite import score as scoring
from pyrite.sections import history as history_section


class Terminal(io.StringIO):
    def isatty(self):
        return True


class Command(Base):
    """Runs a command the way a person types it, on a terminal or through a pipe."""

    def command(self, *argv, terminal=False):
        out, err = (Terminal() if terminal else io.StringIO()), io.StringIO()
        code: object = 0
        with mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            try:
                cli.main(list(argv))
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue(), err.getvalue()


class Dashboard(unittest.TestCase):
    """The demo's dashboard in a browser, opened once for the class, so each test can ask the page's own functions."""

    page: object = None
    timezone = "America/Chicago"

    @classmethod
    def setUpClass(cls):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise unittest.SkipTest("Playwright isn't installed") from None
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.db = Path(cls.tmp.name) / "t.db"
        cls.conn = store.connect(cls.db)
        demo.load(cls.conn, CFG)
        cls.conn.commit()
        cls.patches = [mock.patch.object(store, "DB_PATH", cls.db),
                       mock.patch.object(server, "update_state", return_value={"available": False, "off": True})]
        for patch in cls.patches:
            patch.start()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=cls.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        cls.pw = sync_playwright().start()
        if not Path(cls.pw.chromium.executable_path).exists():
            cls.tearDownClass()
            raise unittest.SkipTest("Playwright's Chromium isn't installed")
        cls.browser = cls.pw.chromium.launch(headless=True)
        cls.context = cls.browser.new_context(timezone_id=cls.timezone, locale="en-US", viewport={"width": 1440, "height": 900})
        cls.page = cls.context.new_page()
        cls.page.add_init_script(support.COUNT_ASKS)
        cls.errors = []
        cls.page.on("pageerror", lambda err: cls.errors.append(str(err)))
        cls.page.goto(f"{cls.base}/")
        cls.page.wait_for_selector(".rail-stage", state="attached")

    def follow(self, address):
        """Goes to an address as a link would, with nothing said yet, and waits for all the page asks for there."""
        self.page.evaluate("""(address) => {
          document.getElementById("toast").hidden = true;
          if (new URL(address, location).hash === location.hash) return null;
          return new Promise((done) => { addEventListener("hashchange", () => setTimeout(done), { once: true }); location.hash = address; });
        }""", address)
        support.settled(self.page)

    @classmethod
    def tearDownClass(cls):
        for name in ("browser",):
            if getattr(cls, name, None):
                getattr(cls, name).close()
        if getattr(cls, "pw", None):
            cls.pw.stop()
        if getattr(cls, "httpd", None):
            cls.httpd.shutdown()
            cls.httpd.server_close()
        for patch in getattr(cls, "patches", []):
            patch.stop()
        if getattr(cls, "conn", None):
            cls.conn.close()
        cls.tmp.cleanup()

    def js(self, expression, arg=None):
        return self.page.evaluate(expression, arg)

    def job_at(self, status):
        return self.conn.execute("SELECT id FROM jobs WHERE status = ? ORDER BY id LIMIT 1", (status,)).fetchone()[0]

    def open_panel(self, job_id):
        self.page.evaluate("(id) => { location.hash = `#job-${id}`; }", job_id)
        self.page.wait_for_function("(id) => document.querySelector('#drawer .job-number')?.textContent === `Job ${id}`", arg=job_id)

    def tearDown(self):
        self.assertEqual(self.errors, [])


# ---- #204, from a third walk of the tools ----

class PanelWords204(Dashboard):
    def test_the_status_row_uses_the_names_the_rail_and_board_use(self):
        self.open_panel(self.job_at("responded"))
        status = self.js("""() => { const dt = [...document.querySelectorAll('#drawer .facts dt')].find((d) => d.textContent === 'Status');
                                    return dt.nextElementSibling.textContent; }""")
        self.assertEqual(status, "Replied")
        self.assertEqual(self.js("() => ['shortlisted', 'needs_fix', 'ready', 'applied', 'new', 'ghosted'].map(statusName)"),
                         ["Being tailored", "Being tailored", "Ready to send", "Waiting to hear", "Prospect", "Ghosted"])

    def test_the_timeline_says_each_event_in_words(self):
        self.open_panel(self.job_at("responded"))
        kinds = self.js("() => [...document.querySelectorAll('#drawer .timeline li')].map((li) => li.childNodes[1].textContent)")
        self.assertTrue(kinds)
        for said in kinds:
            with self.subTest(said=said):
                self.assertNotIn("_", said)
                self.assertNotIn(said, ("responded", "shortlisted", "ready", "reply detected", "sent copy", "needs fix"))
        self.assertIn("Replied", kinds)
        # One the page has no label for still reads as words.
        self.assertEqual(self.js("() => eventName({ kind: 'something_new' })"), "Something new")


    def test_a_possible_replys_date_is_local_and_the_rest_stays_as_stored(self):
        # This year's, so the date is written without one, as every other date this year is. The browser says which year it
        # is, since for the first hours of January 1 it's still last year in Chicago.
        stored = f"From Pat <pat@example.com> | Subject: Next steps | Date: {self.js('() => new Date().getFullYear()')}-12-08 10:18 UTC"
        self.assertEqual(self.js("(line) => replyDetailShown(line)", stored),
                         "From Pat <pat@example.com> | Subject: Next steps | Date: Dec 8, 4:18 AM")
        # Anything else is shown as it came.
        self.assertEqual(self.js("(line) => replyDetailShown(line)", "Something else"), "Something else")

    def test_the_offer_page_says_how_long_it_took_in_two_sentences(self):
        said = self.js("""() => {
          const day = (n) => new Date(Date.now() - n * 86400000).toISOString();
          const parts = offerProcess({ status: 'offer', applied_at: day(27), offer_at: day(5) });
          return parts.filter(Boolean).map((el) => el.textContent).pop(); }""")
        self.assertEqual(said, "It took 22 days from applying. The offer came 5 days ago.")
        alone = self.js("""() => offerProcess({ status: 'offer', offer_at: new Date().toISOString() })
                               .filter(Boolean).map((el) => el.textContent).pop()""")
        self.assertEqual(alone, "The offer came today.")

    def test_a_week_past_its_rule_says_how_many_and_how_many_were_needed(self):
        # Only a week held to the rule, once the first day of a claim is set, says what it needed (#553).
        line = self.js("""() => [weekLine({ judged: true, count: 5, needed: 4, contacts: 5, contacts_needed: 2, others: 0, others_needed: 1 }),
                                 weekLine({ judged: true, count: 3, needed: 4, contacts: 1, contacts_needed: 2, others: 0, others_needed: 0 }),
                                 weekLine({ judged: false, count: 3, needed: 4, contacts: 1, contacts_needed: 2, others: 0, others_needed: 0 })]""")
        self.assertEqual(line, ["5 activities (4 needed), 5 with employers (2 needed), 0 of 1 not with employers",
                                "3 of 4 activities, 1 of 2 with employers", "3 activities"])

    def test_the_drafter_is_named_only_when_its_older(self):
        current = checks.DRAFTER_VERSION
        said = self.js("""(now) => {
          const say = (job, result) => checkBlock({ status: 'ready', frozen: false, older_drafter: [], ...job, check_result: result })
            .map((el) => el.textContent).join(' ');
          return [say({}, { ok: true, errors: [], warnings: [], drafter: { 'resume.docx': now } }),
                  say({ frozen: true, older_drafter: ['1'] }, { ok: true, errors: [], warnings: [], sent_drafter: { 'resume.docx': '1' } }),
                  say({ frozen: true }, { ok: true, errors: [], warnings: [], sent_drafter: { 'resume.docx': now } })]; }""", current)
        self.assertNotIn("drafter", said[0])
        self.assertIn("Sent with drafter 1. What was sent is the record, so it isn't rebuilt.", said[1])
        self.assertNotIn("drafter", said[2])


class EventNames204(unittest.TestCase):
    def test_each_event_kind_pyrite_writes_has_words(self):
        names = [words.event_name(kind) for kind in ("responded", "shortlisted", "needs_fix", "ready", "reply_detected",
                                                     "sent_copy", "refresh_failed", "something_new")]
        self.assertEqual(names, ["Replied", "Picked to tailor", "Needs a fix", "Ready to send", "Possible reply in your mail",
                                 "Sent copy", "Rewrite failed", "Something new"])
        for status in store.STATUSES:
            self.assertIn(status, words.EVENT_NAMES)

    @staticmethod
    def constant(node, module):
        """A string literal, or a module's constant such as DONE or workday.DONE, as the module sees it."""
        if isinstance(node, ast.Constant):
            return node.value
        names = []
        while isinstance(node, ast.Attribute):
            names.insert(0, node.attr)
            node = node.value
        if not isinstance(node, ast.Name) or not hasattr(module, node.id):
            return None
        found = getattr(module, node.id)
        for name in names:
            found = getattr(found, name, None)
        return found if isinstance(found, str) else None

    def test_every_kind_written_anywhere_has_words(self):
        """Each kind passed to log_event, read from the source, and each run's started, done and failed kinds."""
        root = Path(words.__file__).parent
        kinds = {kind.started for kind in refresh.KINDS.values()} | set(store.STATUSES)
        for path in sorted(root.rglob("*.py")):
            module = importlib.import_module(".".join(("pyrite", *path.relative_to(root).with_suffix("").parts)).removesuffix(".__init__"))
            for name in ("STARTED", "DONE", "FAILED"):
                if isinstance(getattr(module, name, None), str):
                    kinds.add(getattr(module, name))
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) == "log_event":
                    kind = self.constant(node.args[2], module)
                    if kind is not None:  # Otherwise a parameter, such as a run's own started kind, counted above.
                        kinds.add(kind)
        self.assertGreater(len(kinds), 40)
        # A job's timeline leaves out its "seen" marks, so they need no words.
        self.assertEqual(sorted(kinds - set(words.EVENT_NAMES) - {server.SEEN}), [])

    def test_a_rewrite_is_named_for_what_it_rewrote(self):
        self.assertEqual(words.event_name("refresh_letter_started"), "Cover letter rewrite started")
        self.assertNotIn("resume", words.event_name(refresh.DONE))

class Drafter204(unittest.TestCase):
    def test_older_drafters_are_those_not_current(self):
        now = checks.DRAFTER_VERSION
        self.assertEqual(checks.older_drafters({"drafter": {"a.docx": now}}), [])
        self.assertEqual(checks.older_drafters({"drafter": {"a.docx": "1", "b.docx": "2", "c.docx": now}}), ["1", "2"])
        # Once sent, what was sent is the one that counts.
        self.assertEqual(checks.older_drafters({"drafter": {"a.docx": "1"}, "sent_drafter": {"a.docx": now}}), [])
        self.assertEqual(checks.older_drafters(None), [])

    def test_the_verdict_on_a_terminal_names_the_drafter_only_when_its_older(self):
        now = checks.DRAFTER_VERSION
        base = {"ok": True, "errors": [], "warnings": []}
        self.assertNotIn("drafter", words.check({**base, "drafter": {"resume.docx": now}}))
        self.assertNotIn("drafter", words.check({**base, "drafter": {"resume.docx": now}, "sent_drafter": {"resume.docx": now}}))
        self.assertIn("Sent with drafter 1.", words.check({**base, "drafter": {"resume.docx": "1"}, "sent_drafter": {"resume.docx": "1"}}))


class Words204(unittest.TestCase):
    def test_a_week_past_its_rule_on_a_terminal(self):
        week = {"count": 5, "needed": 4, "contacts": 5, "contacts_needed": 2, "others": 0, "others_needed": 1}
        self.assertEqual(worksearch.week_line(week), "5 activities (4 needed), 5 with employers (2 needed), 0 of 1 not with employers")
        self.assertEqual(worksearch.week_line({**week, "count": 4, "contacts": 2}), "4 of 4 activities, 2 of 2 with employers, 0 of 1 not with employers")

    def test_role_types_are_listed_apart_from_commas_in_their_names(self):
        said = profile.roles_summary(["AI systems", "Embedded, controls and simulation", "Engineering leadership", "Other"])
        self.assertEqual(said, "4 role types: AI systems · Embedded, controls and simulation · Engineering leadership…")
        self.assertEqual(profile.roles_summary([]), "No role types yet")


class CommandLine204(Command):
    def test_an_option_is_never_taken_for_a_longer_one_it_starts(self):
        code, out, err = self.command("add", "--company", "Acme", "--title", "Firmware", "--descr", "x")
        self.assertEqual(code, 2)
        self.assertIn("unrecognized arguments: --descr", err)

    def test_add_takes_the_postings_text_in_description(self):
        code, out, err = self.command("add", "--company", "Acme", "--title", "Firmware Engineer", "--description", "Firmware in C++ for robots.")
        self.assertIn(code, (0, None), err)
        row = self.conn.execute("SELECT description FROM jobs WHERE title = 'Firmware Engineer'").fetchone()
        self.assertEqual(row[0], "Firmware in C++ for robots.")

    def test_add_takes_one_description_not_both(self):
        code, _, err = self.command("add", "--company", "Acme", "--title", "Firmware", "--description", "x", "--description-file", "y")
        self.assertEqual(code, 2)
        self.assertIn("not allowed with argument", err)

    def test_status_takes_the_dashboards_names_too(self):
        job = self.add(status="applied", applied_at=store.now())
        self.conn.commit()
        code, out, err = self.command("status", str(job), "replied")
        self.assertIn(code, (0, None), err)
        self.assertEqual(store.get_job(self.conn, job)["status"], "responded")
        code, out, err = self.command("status", str(job), "Waiting")
        self.assertEqual(store.get_job(self.conn, job)["status"], "applied")
        self.command("status", str(job), "Waiting to hear")
        self.assertEqual(store.get_job(self.conn, job)["status"], "applied")

    def test_status_help_lists_both_names(self):
        _, out, _ = self.command("status", "--help")
        for name in ("responded", "replied", "shortlisted", "tailoring", "waiting", "prospect"):
            self.assertIn(name, out)


# ---- #185, from a second walk of the tools ----

class Ages185(unittest.TestCase):
    def test_a_postings_age_says_today_and_yesterday(self):
        today = date(2026, 12, 10)
        said = {}
        for days in (0, 1, 2, 30):
            posted = date.fromordinal(today.toordinal() - days).isoformat()
            reasons = scoring.freshness({"posted_at": posted, "source_key": "manual"}, CFG, today)["freshness_reasons"]
            said[days] = reasons[0].rsplit(" ", 1)[0]
        self.assertEqual(said, {0: "Posted today", 1: "Posted yesterday", 2: "Posted 2 days ago", 30: "Posted 30 days ago"})


class Panel185(Dashboard):
    def test_a_job_applied_without_a_folder_says_pyrite_has_no_copy(self):
        said = self.js("""() => frozenBlock({ frozen: true, applied_at: new Date().toISOString(), app_folder: '',
                                              changed_after_sending: [], sent_files: [], acknowledged_changes: [] }).textContent""")
        self.assertIn("Pyrite has no copy of what was sent", said)
        self.assertNotIn("folder's files", said)
        with_folder = self.js("""() => frozenBlock({ frozen: true, applied_at: new Date().toISOString(), app_folder: 'applications/x',
                                                    changed_after_sending: [], sent_files: [], acknowledged_changes: [] }).textContent""")
        self.assertIn("the folder's files may not match", with_folder)

    def test_interview_prep_is_greyed_with_its_reason_for_a_job_with_no_folder(self):
        button = self.js("""() => { const b = prepButton({ can_prep: true, prep_blocked: 'No folder here.', prep: null });
                                    return [b.disabled, b.title]; }""")
        self.assertEqual(button, [True, "No folder here."])
        self.assertEqual(self.js("() => prepButton({ can_prep: true, prep_blocked: '', prep: null }).title"), self.js("() => demoTitle() || ''"))

    def test_industries_name_each_place_as_its_own(self):
        said = self.js("""() => [industriesPlace({ metro: 'Springfield, IL', state: 'Illinois', us: true }),
                                 industriesPlace({ metro: '', state: 'Illinois', us: true }),
                                 industriesPlace({ metro: '', state: '', us: true }),
                                 industriesPlace({ metro: '', state: '', us: false })]""")
        self.assertEqual(said, [" in Springfield, IL, in Illinois and in the United States", " in Illinois and in the United States",
                                " in the United States", ""])

    def test_the_pipeline_fits_a_laptops_window(self):
        for width in (1280, 1366, 1440, 1536):
            with self.subTest(width=width):
                page = self.context.new_page()
                try:
                    page.set_viewport_size({"width": width, "height": 800})
                    page.goto(f"{self.base}/#pipeline")
                    page.wait_for_selector("#board .column")
                    found = page.evaluate("""() => { const b = document.getElementById('board');
                      const right = b.getBoundingClientRect().right;
                      return { over: b.scrollWidth - b.clientWidth,
                               rows: new Set([...b.querySelectorAll('.column')].map((c) => Math.round(c.getBoundingClientRect().top))).size,
                               clipped: [...b.querySelectorAll('.column h3')].filter((h) => h.scrollWidth > h.clientWidth + 1).length,
                               beyond: [...b.querySelectorAll('.column')].filter((c) => c.getBoundingClientRect().right > right + 1).length }; }""")
                finally:
                    page.close()
                self.assertEqual(found, {"over": 0, "rows": 1, "clipped": 0, "beyond": 0})


class Prep185(Base):
    def test_prep_says_why_it_cant_run_on_a_job_with_no_folder(self):
        job = self.add(status="responded", applied_at=store.now())
        detail = server.job_detail(self.conn, job, CFG)
        self.assertTrue(detail["can_prep"])
        self.assertIn("no application folder", detail["prep_blocked"])
        rel = support.MODEL.relative_to(store.ROOT).as_posix()
        other = self.add(source_id="2", status="responded", applied_at=store.now(), app_folder=rel)
        self.assertEqual(server.job_detail(self.conn, other, CFG)["prep_blocked"], "")


class CommandLine185(Command):
    def test_every_option_of_every_command_says_what_it_is(self):
        parser = cli.build_parser()
        sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
        missing = [f"{name} {action.dest}" for name, command in sub.choices.items() if name not in cli.HIDDEN_COMMANDS
                   for action in command._actions if not isinstance(action, argparse._HelpAction) and not action.help]
        self.assertEqual(missing, [])

    def test_the_first_applied_says_what_it_kept_and_when_to_follow_up(self):
        job = self.add(status="ready", title="Firmware Lead")
        self.conn.commit()
        code, out, err = self.command("status", str(job), "applied")
        self.assertIn(code, (0, None), err)
        follow = store.get_job(self.conn, job)["next_action_date"]
        self.assertEqual(out.strip(), f"{job} Acme - Firmware Lead: applied. It has no application folder, so Pyrite has no copy of "
                                      f"what was sent. Follow up on {follow}.")
        code, out, err = self.command("status", str(job), "replied")
        self.assertEqual(out.strip(), f"{job} Acme - Firmware Lead: replied.")

    def test_a_status_takes_the_day_it_happened(self):
        """Each move was dated today, with no way to give the day (#938)."""
        ago = lambda days: date.today() - timedelta(days=days)
        job = self.add(status="ready", title="Firmware Lead", first_seen=support.local_noon(ago(20)))
        other = self.add(source_id="2", status="responded", title="Test Lead", first_seen=support.local_noon(ago(20)),
                         applied_at=support.local_noon(ago(10)), applied_day=ago(10).isoformat(), response_at=support.local_noon(ago(9)))
        self.conn.commit()

        def moved(status, days, *more):
            code, out, err = self.command("status", str(job), *more, status, "--on", ago(days).isoformat())
            self.assertIn(code, (0, None), err)
            return out.strip(), store.get_job(self.conn, job)
        said, row = moved("applied", 9)
        self.assertEqual((store.day_applied(row), row["next_action_date"]), (ago(9), ago(2).isoformat()))
        self.assertTrue(said.endswith(f"no copy of what was sent. Recorded as sent on {ago(9)}. Follow up on {ago(2)}."), said)
        said, row = moved("replied", 9)  # The same day, and after it was sent, so how long it took is known.
        self.assertEqual((store.local_day(row["response_at"]), row["response_at"] > row["applied_at"]), (ago(9), True))
        self.assertEqual(said, f"{job} Acme - Firmware Lead: replied. Recorded on {ago(9)}.")
        self.assertEqual(store.local_day(row["status_changed_at"]), ago(0), "mail from before today was seen by now")
        _, row = moved("rejected", 3, str(other))
        self.assertEqual((store.day_of(row, "closed_out_at"), store.local_day(row["response_at"])), (ago(3), ago(9)))
        self.assertEqual(store.day_of(store.get_job(self.conn, other), "closed_out_at"), ago(3))
        self.assertEqual([store.local_day(event["ts"]) for event in self.conn.execute(
            "SELECT ts FROM events WHERE job_id = ? AND kind IN ('applied', 'responded', 'rejected') ORDER BY id", (job,))], [ago(9), ago(9), ago(3)])
        self.assertIn("The day went with no move, so it wasn't used.", moved("rejected", 1)[0])

        before = [tuple(row) for row in self.conn.execute("SELECT * FROM jobs")]
        for status, day, why in (("withdrawn", ago(-1).isoformat(), "hasn't come yet"), ("withdrawn", "12/20", "YYYY-MM-DD"), ("withdrawn", "", "YYYY-MM-DD"),
                                 ("offer", ago(11).isoformat(), "before the day you applied"), ("applied", ago(4).isoformat(), "already on record as sent")):
            with self.subTest(status, day=day):
                code, _, _ = self.command("status", str(other), str(job), status, "--on", day)
                self.assertIn(why, str(code))
                self.assertEqual([tuple(row) for row in self.conn.execute("SELECT * FROM jobs")], before, "none moves when one can't")
        new = self.add(source_id="3", first_seen=support.local_noon(ago(5)))
        self.conn.commit()
        for status in ("passed", "applied"):
            self.assertIn("Pyrite found this posting on", str(self.command("status", str(new), status, "--on", ago(6).isoformat())[0]))

    def test_a_status_isnt_dated_before_what_the_job_came_to_already(self):
        """`status 1 rejected --on` a day before its reply and its interview closed it before it had either (#938)."""
        ago = lambda days: date.today() - timedelta(days=days)
        sent = {"first_seen": support.local_noon(ago(40)), "applied_at": support.local_noon(ago(38)), "applied_day": ago(38).isoformat()}
        talked = {"response_at": support.local_noon(ago(26)), "interview_at": support.local_noon(ago(25))}
        for number, (had, status, day, why) in enumerate((
                ({"status": "interviewing", **talked}, "rejected", 37, f"is before the reply on record, {ago(26):%b} {ago(26).day}."),
                ({"status": "interviewing", **talked}, "withdrawn", 26, "is before the interview on record"),
                ({"status": "interviewing", **talked}, "offer", 26, "is before the interview on record"),
                ({"status": "offer", **talked, "offer_at": support.local_noon(ago(20))}, "accepted", 21, "is before the offer on record"),
                ({"status": "ghosted", **talked}, "interviewing", 27, "is before the reply on record"),
                ({"status": "interviewing", **talked}, "rejected", 25, ""), ({"status": "interviewing", **talked}, "responded", 30, ""),  # Back a stage, which takes the interview off.
                # A reply with the day it was sent says nothing of when it came.
                ({"status": "responded", "response_at": sent["applied_at"]}, "rejected", 38, ""))):
            with self.subTest(number):
                job = self.add(source_id=f"m{number}", title=f"Lead {number}", **sent, **had)
                other = self.add(source_id=f"o{number}", title=f"Other {number}", status="applied", **sent)
                self.conn.commit()
                code, _, err = self.command("status", *([str(other)] if why else []), str(job), status, "--on", ago(day).isoformat())
                self.assertEqual(store.get_job(self.conn, job)["status"], had["status"] if why else status, err)
                self.assertEqual(store.get_job(self.conn, other)["status"], "applied", "none moves when one can't")
                self.assertIn(why, str(code))

    def test_a_reply_dated_before_the_rejection_of_a_reopened_job_is_the_reply_on_record(self):
        # It said "Recorded on" the day given, and the reply on record stayed the day of the rejection.
        ago = lambda days: date.today() - timedelta(days=days)
        job = self.add(status="applied", first_seen=support.local_noon(ago(40)), applied_at=support.local_noon(ago(38)), applied_day=ago(38).isoformat())
        self.conn.commit()
        for status, day, reply in (("rejected", 10, 10), ("applied", None, 10), ("responded", 12, 12), ("interviewing", 8, 12), ("rejected", 5, 12)):
            code, _, err = self.command("status", str(job), status, *(["--on", ago(day).isoformat()] if day else []))
            self.assertIn(code, (0, None), err)
            self.assertEqual(store.local_day(store.get_job(self.conn, job)["response_at"]), ago(reply), status)
        self.assertEqual(store.local_day(store.get_job(self.conn, job)["interview_at"]), ago(8))

    def test_a_close_isnt_dated_before_an_interview_that_happened(self):
        ago = lambda days: date.today() - timedelta(days=days)
        for number, (written, why) in enumerate(((ago(8), "is before the interview on record"), (ago(30), ""))):
            with self.subTest(number):
                job = self.add(source_id=f"r{number}", title=f"Lead {number}", status="applied", first_seen=support.local_noon(ago(40)),
                               applied_at=support.local_noon(ago(38)), applied_day=ago(38).isoformat())
                interviews.add_round(self.conn, job, {"at": ago(10).isoformat(), "kind": "onsite"})
                self.conn.execute("UPDATE rounds SET created_at = ? WHERE job_id = ?", (support.local_noon(written), job))
                self.conn.commit()
                # One written down before that day was called off by it, and one written since tells of a talk you had.
                self.assertIn(why, str(self.command("status", str(job), "rejected", "--on", ago(20).isoformat())[0]))
                self.assertEqual(store.get_job(self.conn, job)["status"], "applied" if why else "rejected")

    def test_a_day_to_come_says_so_of_what_was_asked(self):
        job = self.add(status="applied", applied_at=support.local_noon(date.today() - timedelta(days=3)))
        self.conn.commit()
        said = str(self.command("status", str(job), "responded", "--on", (date.today() + timedelta(days=2)).isoformat())[0])
        self.assertIn("The day you gave hasn't come yet. Record it once it has.", said)

    def test_queue_on_a_terminal_doesnt_call_a_posting_new_beside_its_age(self):
        said = words._queue_line({"id": 4, "company": "Acme", "title": "Lead", "score": 60, "age_days": 2, "is_new": True, "fit": "good"})
        self.assertEqual(said, "  #4 Acme, Lead. Score 60; posted 2 days ago; fit good.")
        today = words._queue_line({"id": 4, "company": "Acme", "title": "Lead", "score": 60, "age_days": 0})
        self.assertEqual(today, "  #4 Acme, Lead. Score 60; posted today.")
        undated = words._queue_line({"id": 4, "company": "Acme", "title": "Lead", "score": 60, "age_days": None, "is_new": True})
        self.assertEqual(undated, "  #4 Acme, Lead. Score 60; posted recently.")

    def test_job_on_a_terminal_reads_as_words_with_its_timeline(self):
        job = self.add(source_id="one", title="Lead\x1b[2J", location="Madison, WI", url="https://example.com/1",
                       description="Real text.\x1b[2J", score=60, fit="good", fit_reason="Close.", notes="Ask about travel.",
                       next_action="Call back", next_action_date="2026-12-20")
        store.set_status(self.conn, job, "shortlisted", "Triage good: Close.")
        self.conn.commit()
        code, said, err = self.command("job", str(job), terminal=True)
        self.assertNotIn("untrusted_posting", said)
        self.assertNotIn("\x1b", said)
        self.assertTrue(said.startswith(f"Job {job}: Lead[2J at Acme\nMadison, WI\nhttps://example.com/1\n"), said)
        self.assertIn("Being tailored, score 60.", said)
        self.assertIn("Fit good: Close.", said)
        self.assertIn("Next: Call back on 2026-12-20.", said)
        self.assertIn("Notes: Ask about travel.", said)
        self.assertIn("\nReal text.[2J\n", said)
        self.assertRegex(said, r"Timeline:\n  \d{4}-\d{2}-\d{2}  Picked to tailor: Triage good: Close\.")
        # Piped, it's the fenced JSON as before.
        self.assertIn("untrusted_posting", json.loads(self.command("job", str(job))[1]))


class Init185(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "search"
        (self.folder / "profile").mkdir(parents=True)
        (self.folder / "profile" / "search.toml").write_text("", encoding="utf-8")
        self.pointer = Path(tmp.name) / ".pyrite-home"
        for patch in (mock.patch.object(store, "HOME_POINTER", self.pointer), mock.patch.dict("os.environ", {"PYRITE_HOME": ""})):
            patch.start()
            self.addCleanup(patch.stop)

    def test_a_folder_with_a_profile_offers_use(self):
        with self.assertRaises(workspace.Refused) as refused:
            workspace.create(str(self.folder), "Sam Doe")
        self.assertIn("--use", str(refused.exception))
        self.assertFalse(self.pointer.exists())

    def test_use_never_makes_a_workspace(self):
        with self.assertRaises(workspace.Refused) as refused:
            workspace.create(str(self.folder.parent / "typo"), "Sam Doe", use=True)
        self.assertIn("isn't a workspace", str(refused.exception))
        self.assertFalse((self.folder.parent / "typo").exists())
        self.assertFalse(self.pointer.exists())

    def test_use_points_pyrite_at_a_folder_that_has_a_profile(self):
        told = workspace.create(str(self.folder), "", use=True)
        self.assertEqual(self.pointer.read_text(encoding="utf-8").strip(), str(self.folder.resolve()))
        self.assertIn(f"Pointed Pyrite at it in {self.pointer}.", told)


# ---- #156, from the first walk of the tools ----

class Sources156(Base):
    def test_a_sweep_counts_one_source_as_one(self):
        stats = {"postings": 0, "sources": 1, "new": 0, "failed": 0}
        with mock.patch.object(tasks.discover, "run", return_value=stats), mock.patch.object(tasks, "progress"), \
                mock.patch.object(tasks.mail, "check", return_value={}), mock.patch.object(tasks.mail, "summary", return_value=""):
            said = tasks._sweep(self.conn, CFG, 1)
        self.assertIn("0 postings read across 1 source, 0 new.", said)

    def test_a_boards_failure_is_said_in_plain_words(self):
        said = {code: discover.error_words(f"HTTPError: HTTP Error {code}: Whatever") for code in (404, 410, 403, 429)}
        self.assertIn("address wasn't found", said[404])
        self.assertIn("Companies to watch", said[404])
        self.assertEqual(said[410], said[404])
        self.assertIn("refused", said[403])
        self.assertIn("slow down", said[429])
        self.assertIn("took too long", discover.error_words("TimeoutError: The read operation timed out"))
        self.assertIn("took too long", discover.error_words("URLError: <urlopen error timed out>"))
        self.assertIn("own site had a problem", discover.error_words("HTTPError: HTTP Error 503: Service Unavailable"))
        mend = {error: discover.mended_in_companies("greenhouse", error) for error in (
            "HTTPError: HTTP Error 404: Not Found", "HTTPError: HTTP Error 403: Forbidden", "ValueError: odd feed",
            "HTTPError: HTTP Error 429: Too Many", "HTTPError: HTTP Error 503: Down", "TimeoutError: timed out",
            "URLError: <urlopen error [Errno -2] Name or service not known>")}
        self.assertEqual(list(mend.values()), [True, True, True, False, False, False, False])
        self.assertFalse(discover.mended_in_companies("inbox", "anything"))
        # A connection that failed before the board answered, as a proxy or a firewall makes it, is said in words too.
        for raw in ("URLError: <urlopen error Tunnel connection failed: 403 Forbidden>",
                    "URLError: <urlopen error [Errno -2] Name or service not known>"):
            with self.subTest(raw=raw):
                self.assertIn("couldn't reach the board", discover.error_words(raw))
        for raw in ("ValueError: something odd", ""):
            self.assertEqual(discover.error_words(raw), raw)
        self.assertNotIn("HTTPError", words.sources([{"ok": False, "source": "greenhouse:acme", "company": "Acme",
                                                       "error": "HTTPError: HTTP Error 404: Not Found", "count": 0}]))


class Addresses156(Dashboard):
    def go(self, address):
        self.follow(address)
        return self.js("() => [location.hash, document.getElementById('toast').hidden ? '' : document.getElementById('toast').textContent]")

    def test_the_names_people_would_guess_go_where_they_mean(self):
        self.assertEqual(self.go("#prospects"), ["#radar", ""])
        self.assertEqual(self.go("#work-search"), ["#worksearch", ""])
        # As typed in the address bar, where a space arrives as %20.
        self.assertEqual(self.go("#Work%20search"), ["#worksearch", ""])
        self.assertEqual(self.go("#closed"), ["#archive", ""])
        self.page.wait_for_function("() => document.querySelector('#profile-view .profile-step, #profile-view .profile-hub') !== null || true")
        self.assertEqual(self.go("#profile/name")[0], "#profile/basics")
        self.go("#settings")
        self.page.wait_for_selector("#settings-form .settings-section", state="attached")
        self.assertEqual(self.go("#settings/daily"), ["#settings/run", ""])

    def test_an_address_typed_with_a_space_works_on_opening_the_page_too(self):
        page = self.context.new_page()
        try:
            page.goto(f"{self.base}/#Work%20search")
            page.wait_for_function("() => location.hash === '#worksearch'")
            self.assertTrue(page.evaluate("() => document.getElementById('toast').hidden"))
        finally:
            page.close()

    def test_an_address_naming_nothing_here_says_so(self):
        found = self.go("#nowhere")
        self.assertEqual(found[0], "")
        self.assertIn("nowhere", found[1])
        self.go("#settings")
        self.page.wait_for_selector("#settings-form .settings-section", state="attached")
        found = self.go("#settings/nothing-like-it")
        self.assertEqual(found[0], "#settings")
        self.assertIn("nothing-like-it", found[1])

    def test_a_failing_board_on_sources_links_to_companies_to_watch(self):
        rows = self.js("""() => { state.sources = [
            { source_key: 'greenhouse:acme', company: 'Acme', last_error: 'HTTPError: HTTP Error 403: Forbidden', said: 'Refused.', last_count: 0, last_ok: null, mend_in_companies: true },
            { source_key: 'lever:busy', company: 'Busy', last_error: 'HTTPError: HTTP Error 503: Unavailable', said: 'Down.', last_count: 0, last_ok: null, mend_in_companies: false },
            { source_key: 'lever:globex', company: 'Globex', last_error: '', last_count: 3, last_ok: new Date().toISOString() }];
          renderSources();
          return [...document.querySelectorAll('#sources tbody tr')].map((tr) => [tr.children[2].textContent,
            [...tr.querySelectorAll('button')].map((b) => b.textContent)]); }""")
        self.assertEqual(rows[0], ["greenhouse:acme: Refused.Open Companies to watch", ["Open Companies to watch"]])
        # A board that's down mends itself, so it isn't sent to Companies to watch.
        self.assertEqual(rows[1], ["lever:busy: Down.", []])
        self.assertEqual(rows[2][1], [])
        self.assertEqual(self.js("() => sourceLabel({ source_key: 'greenhouse:acme', company: 'Acme', last_error: 'HTTPError: x', said: 'Refused.' })"),
                         "Acme (Greenhouse): Refused.")

    def test_mail_left_for_the_next_check_is_said_on_sources(self):
        cell = self.js("""() => { const was = state.sources;
          state.sources = [{ source_key: 'inbox:imap', company: 'Email replies', last_error: '', last_count: 90, last_ok: new Date().toISOString(),
                             note: "6 older messages weren't read." }];
          renderSources();
          const note = document.querySelector('#sources tbody .source-help').textContent;
          state.sources = was;
          renderSources();
          return note; }""")
        self.assertEqual(cell, "6 older messages weren't read.")

    def test_the_status_line_names_a_failing_board_in_words_with_one_full_stop(self):
        said = self.js("""() => { const was = [state.sources, state.last_run];
          state.sources = [{ source_key: 'greenhouse:acme', company: 'Acme', last_error: 'URLError: <urlopen error x>',
                             said: 'Pyrite couldn\\'t reach the board. The next board check tries again.' }];
          state.last_run = null;
          renderSweep();
          const text = document.getElementById('sweep').textContent;
          [state.sources, state.last_run] = was;
          renderSweep();
          return text; }""")
        self.assertIn("Acme (Greenhouse): Pyrite couldn't reach the board. The next board check tries again. Open Sources", said)
        self.assertNotIn("..", said)
        self.assertNotIn("URLError", said)

    def test_a_board_failure_reads_the_same_on_sources_as_on_the_status_line(self):
        raw = "URLError: <urlopen error Tunnel connection failed: 403 Forbidden>"
        words_for = discover.error_words(raw)
        found = self.js("""(args) => { const [raw, said] = args; const was = [state.sources, state.last_run];
          state.sources = [{ source_key: 'greenhouse:acme', company: 'Acme', last_error: raw, said, last_count: 0, last_ok: null,
                             unreachable: 'A hint that says the same.', mend_in_companies: false }];
          state.last_run = null;
          renderSweep(); renderSources();
          const row = document.querySelector('#sources tbody tr').children[2].textContent;
          const line = document.getElementById('sweep').textContent;
          [state.sources, state.last_run] = was;
          renderSweep(); renderSources();
          return [row, line]; }""", [raw, words_for])
        self.assertEqual(found[0], f"greenhouse:acme: {words_for}")
        self.assertIn(words_for[:100], found[1])

    def test_a_saved_message_never_covers_setups_buttons(self):
        page = self.context.new_page()
        try:
            page.set_viewport_size({"width": 1024, "height": 700})
            # A slow machine, as CI's can be: the preview a section asks for as it opens takes a while to come back.
            page.route("**/api/profile/draft", lambda route: (time.sleep(0.5), route.continue_()))
            asked = []
            page.on("dialog", lambda dialog: (asked.append(dialog.message), dialog.dismiss()))
            page.goto(f"{self.base}/#profile/basics")
            page.wait_for_selector(".profile-foot button", state="visible")
            # A section asks for a preview of itself as it opens, and leaving before that answer is in asks whether to
            # lose your edits. A headless browser says no, so the page stayed on basics: on CI's slower runners the
            # answer came back after the move, and the wait for History never ended. The move waits for the answer.
            page.wait_for_function("() => profileSettled().then(() => !profileTyping())")
            covered = """() => { const t = document.getElementById('toast').getBoundingClientRect();
              return [...document.querySelectorAll('.profile-foot button')].filter((b) => b.getClientRects().length).filter((b) => {
                const r = b.getBoundingClientRect();
                return r.left < t.right && t.left < r.right && r.top < t.bottom && t.top < r.bottom; }).map((b) => b.textContent); }"""
            page.evaluate("() => toast('Saved. The files as they were before are in History.')")
            page.wait_for_timeout(200)
            hits = page.evaluate(covered)
            # As Save and continue does: the message, then the next section, whose bar can wrap differently.
            page.evaluate("() => { toast('Saved. The files as they were before are in History.'); location.hash = '#profile/history'; }")
            page.wait_for_function("() => location.hash === '#profile/history' && document.querySelector('.profile-foot button') !== null")
            page.wait_for_timeout(300)
            after = page.evaluate(covered)
        finally:
            page.close()
        self.assertEqual(asked, [])
        self.assertEqual(hits, [])
        self.assertEqual(after, [])


class LeavingASection269(Dashboard):
    """Leaving a Profile section asks before losing edits, and only edits: not the preview a section asks for of
    itself as it opens, which a slow machine can still be waiting on when you move on."""

    def leave(self, type_first):
        page = self.context.new_page()
        asked = []
        try:
            page.on("dialog", lambda dialog: (asked.append(dialog.message), dialog.dismiss()))
            # Slow, as a slow machine or a big fact bank makes it, so the move comes before the answer.
            page.route("**/api/profile/draft", lambda route: (time.sleep(1.5), route.continue_()))
            page.goto(f"{self.base}/#profile/basics")
            page.wait_for_selector(".profile-foot button", state="visible")
            if type_first:
                page.locator(".profile-form input[type=text]").first.press_sequentially("x")
            page.evaluate("() => { location.hash = '#profile/history'; }")
            page.wait_for_timeout(300)
            return asked, page.evaluate("location.hash")
        finally:
            page.close()

    def test_leaving_as_the_section_opens_asks_nothing(self):
        self.assertEqual(self.leave(type_first=False), ([], "#profile/history"))

    def test_leaving_with_an_edit_still_asks(self):
        asked, where = self.leave(type_first=True)
        self.assertEqual(len(asked), 1)
        self.assertIn("Leave without saving?", asked[0])
        self.assertEqual(where, "#profile/basics")


class TwoTabs303(Dashboard):
    """A save made from what one tab loaded is refused once another tab has saved over it, and the page says so."""

    def setUp(self):
        self.js("() => { if (openJobId) closeDrawer(); }")

    def other_tab(self, sql, *args):
        self.conn.execute(sql, args)
        self.conn.commit()

    def test_notes_saved_over_another_tabs_are_refused_even_after_the_panel_redraws(self):
        job = self.job_at("applied")
        self.open_panel(job)
        self.js("() => pickDrawerTab('overview')")
        box = self.page.locator("#drawer textarea[aria-label='Your notes']")
        box.fill("Mine")
        self.other_tab("UPDATE jobs SET notes = ? WHERE id = ?", "Another tab's", job)
        # Saving the next step draws the panel again from the newer copy. That copy isn't what your notes started from.
        self.page.locator("#drawer input[aria-label='Next step']").fill("Call back")
        with self.page.expect_response(lambda r: r.url.endswith(f"/api/job/{job}")):
            self.page.locator("#drawer").get_by_role("button", name="Save", exact=True).click()
        self.page.wait_for_function("() => document.querySelector('#drawer textarea[aria-label=\"Your notes\"]')?.value === 'Mine'")
        with self.page.expect_response(lambda r: r.url.endswith("/action")) as answer:
            self.page.locator("#drawer").get_by_role("button", name="Save notes", exact=True).click()
        self.assertEqual(answer.value.status, 409)
        self.page.wait_for_selector("#refresh-error .callout.bad")
        self.assertIn("another tab", self.page.locator("#refresh-error").text_content())
        self.assertEqual(self.page.locator("#drawer textarea[aria-label='Your notes']").input_value(), "Mine")
        self.assertEqual(self.conn.execute("SELECT notes FROM jobs WHERE id = ?", (job,)).fetchone()[0], "Another tab's")

    def test_an_edit_over_another_tabs_is_refused_in_the_form(self):
        job = self.job_at("new")
        self.open_panel(job)
        self.page.locator("#drawer details.more summary").click()
        self.page.locator("#drawer").get_by_role("button", name="Edit", exact=True).click()
        self.page.locator("#drawer .edit-form input[type=date]").fill("2031-01-31")
        self.other_tab("UPDATE jobs SET closes_on = '2031-02-28' WHERE id = ?", job)
        self.page.locator("#drawer .edit-form").get_by_role("button", name="Save changes").click()
        self.page.wait_for_function("() => /another tab/.test(document.querySelector('#drawer .edit-form .error')?.textContent || '')")
        self.assertEqual(self.conn.execute("SELECT closes_on FROM jobs WHERE id = ?", (job,)).fetchone()[0], "2031-02-28")

    def test_offer_terms_saved_over_another_tabs_are_refused_with_a_message(self):
        job = self.job_at("offer")
        self.page.evaluate("() => { location.hash = '#pipeline/offer'; }")
        card = self.page.locator(f".offer-card[data-offer='{job}']")
        card.wait_for()
        opener = card.locator("[data-open=terms]")
        if opener.count():
            opener.click()
        card.locator("input[aria-label^='Bonus from']").fill("A signing bonus")
        self.other_tab("UPDATE jobs SET offer_terms = ? WHERE id = ?", json.dumps({"base": 170000, "per": "year", "currency": "USD"}), job)
        with self.page.expect_response(lambda r: r.url.endswith("/action")) as answer:
            card.get_by_role("button", name="Save terms").click()
        self.assertEqual(answer.value.status, 409)
        self.page.wait_for_function("() => /another tab/.test(document.getElementById('toast').textContent)")
        self.assertEqual(json.loads(self.conn.execute("SELECT offer_terms FROM jobs WHERE id = ?", (job,)).fetchone()[0])["base"], 170000)


class TwoTabs341(Dashboard):
    """The next step and a round's notes refuse a save over another tab's, as the notes do (#303)."""

    def setUp(self):
        self.js("() => { if (openJobId) closeDrawer(); }")

    def other_tab(self, sql, *args):
        self.conn.execute(sql, args)
        self.conn.commit()

    def save(self, button):
        with self.page.expect_response(lambda r: r.url.endswith("/action")) as answer:
            button.click()
        return answer.value.status

    def test_a_next_step_saved_over_another_tabs_is_refused_and_kept_in_the_box(self):
        job = self.job_at("applied")
        self.open_panel(job)
        self.js("() => pickDrawerTab('overview')")
        self.page.locator("#drawer input[aria-label='Next step']").fill("Call B")
        self.other_tab("UPDATE jobs SET next_action = 'Call A', next_action_date = NULL WHERE id = ?", job)
        self.assertEqual(self.save(self.page.locator("#drawer").get_by_role("button", name="Save", exact=True)), 409)
        self.page.wait_for_selector("#refresh-error .callout.bad")
        self.assertIn("another tab", self.page.locator("#refresh-error").text_content())
        self.assertEqual(self.page.locator("#drawer input[aria-label='Next step']").input_value(), "Call B")
        self.assertEqual(self.conn.execute("SELECT next_action FROM jobs WHERE id = ?", (job,)).fetchone()[0], "Call A")

    def test_a_rounds_notes_saved_over_another_tabs_are_refused_and_kept_in_the_box(self):
        job = self.job_at("interviewing")
        round_id = self.conn.execute("INSERT INTO rounds (job_id, at, kind, with_whom, notes, created_at) "
                                     "VALUES (?, '2030-01-02T09:00', 'phone_screen', '', '', '2026-12-01')", (job,)).lastrowid
        self.conn.commit()
        try:
            self.open_panel(job)
            self.js("() => pickDrawerTab('overview')")
            item = self.page.locator(f"#drawer li.round[data-round='{round_id}']")
            item.get_by_role("button", name="How it went").click()
            item.locator("textarea").fill("Mine")
            self.other_tab("UPDATE rounds SET notes = 'Another tab' WHERE id = ?", round_id)
            self.assertEqual(self.save(item.get_by_role("button", name="Save notes")), 409)
            self.page.wait_for_selector("#refresh-error .callout.bad")
            self.assertIn("another tab", self.page.locator("#refresh-error").text_content())
            self.assertEqual(item.locator("textarea").input_value(), "Mine")
            self.assertEqual(self.conn.execute("SELECT notes FROM rounds WHERE id = ?", (round_id,)).fetchone()[0], "Another tab")
        finally:
            self.other_tab("DELETE FROM rounds WHERE id = ?", round_id)


class ScheduledRunWaiting345(Dashboard):
    """A scheduled run waiting its turn shows on the status line and in its details, rather than looking lost."""

    def test_a_waiting_run_says_so_and_stops_saying_so_once_it_goes(self):
        note = {"behind": "tailoring batch", "since": store.now(), "pid": os.getpid(), "pid_started": launch.process_started(os.getpid())}
        self.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (f"waiting:claude:{os.getpid()}", json.dumps(note)))
        self.conn.commit()
        try:
            self.js("() => refresh()")
            self.page.wait_for_function("() => /Claude run waiting/.test(document.getElementById('status-text').textContent)")
            self.assertIn("waits for the tailoring batch to finish", self.page.locator("#runs").text_content())
            # Once its run is going, the run says what it's doing instead.
            task = tasks.begin(self.conn, tasks.CLAUDE)
            self.js("() => refresh()")
            self.page.wait_for_function("() => !/waiting/.test(document.getElementById('status-text').textContent)")
            self.assertNotIn("waits for", self.page.locator("#runs").text_content())
            self.conn.execute("UPDATE tasks SET finished_at = updated_at, ok = 1 WHERE id = ?", (task,))
        finally:
            self.conn.execute("DELETE FROM meta WHERE key LIKE 'waiting:%'")
            self.conn.commit()
            self.js("() => refresh()")


class Edges304(Dashboard):
    """Rough edges from the full QA pass of 2026-12-11."""

    def setUp(self):
        self.js("() => { if (openJobId) closeDrawer(); document.getElementById('toast').hidden = true; }")

    def go(self, address):
        self.follow(address)
        return self.js("() => [location.hash, document.getElementById('toast').hidden ? '' : document.getElementById('toast').textContent]")

    def test_saving_notes_keeps_a_half_filled_add_a_round(self):
        job = self.job_at("interviewing")
        self.open_panel(job)
        self.js("() => pickDrawerTab('overview')")
        self.page.locator("#drawer details.add-round summary").click()
        self.page.locator("#drawer input[aria-label=\"Round's day\"]").fill(f"{date.today().year + 1}-03-04")
        self.page.locator("#drawer input[aria-label=\"Round's time (optional)\"]").fill("14:30")
        kind = self.page.locator("#drawer select[aria-label='Kind of round']")
        picked = kind.locator("option").nth(1).get_attribute("value")
        kind.select_option(picked)
        self.page.locator("#drawer input[aria-label=\"Who it's with\"]").fill("The hiring manager")
        self.page.locator("#drawer textarea[aria-label='Your notes']").fill("Bring the demo board")
        with self.page.expect_response(lambda r: r.url.endswith(f"/api/job/{job}")):
            self.page.locator("#drawer").get_by_role("button", name="Save notes", exact=True).click()
        self.page.wait_for_function("() => document.querySelector('#drawer .part-status')?.textContent === ''")
        kept = self.js("""() => [document.querySelector('#drawer details.add-round').open,
          ...["Round's day", "Round's time (optional)", "Kind of round", "Who it's with"].map((label) =>
            document.querySelector(`#drawer [aria-label="${label}"]`).value)]""")
        self.assertEqual(kept, [True, f"{date.today().year + 1}-03-04", "14:30", picked, "The hiring manager"])
        # Once the round is added, the form starts empty again.
        with self.page.expect_response(lambda r: r.url.endswith(f"/api/job/{job}")):
            self.page.locator("#drawer").get_by_role("button", name="Add round").click()
        box = "(label) => document.querySelector(`#drawer [aria-label=\"${label}\"]`).value"
        self.page.wait_for_function(f"(label) => ({box})(label) === ''", arg="Round's day")
        self.assertEqual(self.js(box, "Who it's with"), "")
        self.conn.execute("DELETE FROM rounds WHERE job_id = ?", (job,))
        self.conn.commit()

    def test_searches_ignore_accents_and_case(self):
        found = self.js("""() => {
          const prospect = state.jobs.find((j) => j.status === 'new');
          const closed = state.jobs.find((j) => CLOSED_LABELS[j.status]);
          const was = [prospect.company, closed.company];
          prospect.company = 'Crème Robotics';
          closed.company = 'Societe Fictive';
          const rows = (box, query, render, table) => { $(box).value = query; render();
            return [...document.querySelectorAll(`#${table} tr[data-id]`)].map((tr) => Number(tr.dataset.id)); };
          const seen = [rows('radar-search', 'creme', renderRadar, 'radar').includes(prospect.id),
                        rows('radar-search', 'CRÈME', renderRadar, 'radar').includes(prospect.id),
                        rows('archive-search', 'société', renderArchive, 'archive').includes(closed.id)];
          $('radar-search').value = ''; $('archive-search').value = '';
          [prospect.company, closed.company] = was;
          renderRadar(); renderArchive();
          return [...seen,
            paletteMatch([{ kind: 'Job', label: 'Crème Robotics: Firmware Lead', where: 'Prospect' }], 'creme').length,
            paletteMatch([{ kind: 'Job', label: 'Ångström Instruments', where: 'Prospect' }], 'angs').length,
            matchesLocal({ key: 'x', name: 'Cañon Vista city tax', state_name: '', where: '', note: '', state: '' }, localWords('canon vista'))]; }""")
        self.assertEqual(found, [True, True, True, 1, 1, True])

    def test_an_address_naming_no_stage_or_no_job_says_so(self):
        found = self.go("#pipeline/nope")
        self.assertEqual(found[0], "#pipeline")
        self.assertIn("nope", found[1])
        self.assertEqual(self.go("#pipeline/ready"), ["#pipeline/ready", ""])
        self.go("#todo")
        found = self.go("#job-99999")
        self.assertNotIn("job-99999", found[0])
        self.assertIn("99999", found[1])

    def test_a_long_word_in_a_name_never_pushes_close_off_the_panel(self):
        job = self.job_at("new")
        title, company = self.conn.execute("SELECT title, company FROM jobs WHERE id = ?", (job,)).fetchone()
        self.conn.execute("UPDATE jobs SET title = ?, company = ? WHERE id = ?", ("W" * 200, "M" * 200, job))
        self.conn.commit()
        try:
            for width in (1440, 375):
                with self.subTest(width=width):
                    self.page.set_viewport_size({"width": width, "height": 900})
                    self.open_panel(job)
                    edges = self.js("""() => { const d = document.getElementById('drawer').getBoundingClientRect();
                      const close = [...document.querySelectorAll('#drawer .drawer-head button')].find((b) => b.textContent === 'Close');
                      const c = close.getBoundingClientRect();
                      return [c.right <= d.right + 1 && c.left >= d.left - 1, c.right <= window.innerWidth + 1]; }""")
                    self.js("() => closeDrawer()")
                    self.assertEqual(edges, [True, True])
        finally:
            self.page.set_viewport_size({"width": 1440, "height": 900})
            self.conn.execute("UPDATE jobs SET title = ?, company = ? WHERE id = ?", (title, company, job))
            self.conn.commit()


class Server156(Base):
    def test_sources_carry_their_failure_in_words(self):
        state = mock.patch.object(discover, "watched_status", return_value=[
            {"source_key": "greenhouse:acme", "company": "Acme", "last_error": "HTTPError: HTTP Error 429: Too Many", "last_ok": None,
             "listed_at": None, "last_count": 0, "left_out_json": ""}])
        with state, mock.patch.object(discover, "left_out", return_value={}):
            rows = server.build_state(self.conn, CFG)["sources"]
        self.assertIn("slow down", rows[0]["said"])


class Home156(unittest.TestCase):
    def test_a_dashboard_restarted_on_a_workspace_names_its_pointer_not_its_own_variable(self):
        env = {"PYRITE_HOME": "/somewhere", launch.SET_BY_LAUNCH: "/somewhere"}
        with mock.patch.dict("os.environ", env), mock.patch.object(store, "IS_EXAMPLE", False):
            self.assertEqual(store.home_from_env(), "")
            self.assertEqual(backup._chosen_by(), store.HOME_POINTER.name)
        # One you set yourself is still yours, even in a dashboard that restarted.
        with mock.patch.dict("os.environ", {"PYRITE_HOME": "/mine", launch.SET_BY_LAUNCH: "/somewhere"}), \
                mock.patch.object(store, "IS_EXAMPLE", False):
            self.assertEqual(store.home_from_env(), "/mine")
            self.assertEqual(backup._chosen_by(), "PYRITE_HOME")

    def test_a_restart_marks_the_variable_it_sets_and_keeps_yours(self):
        captured = {}
        with mock.patch.object(launch.subprocess, "Popen", side_effect=lambda *a, **kw: captured.update(kw["env"])), \
                mock.patch.dict("os.environ", {"PYRITE_HOME": ""}), mock.patch.object(launch, "NEEDS_SETUP", False):
            launch.start(8787, Path("/new/workspace"))
        self.assertEqual(captured["PYRITE_HOME"], str(Path("/new/workspace")))
        self.assertEqual(captured[launch.SET_BY_LAUNCH], captured["PYRITE_HOME"])
        captured.clear()
        with mock.patch.object(launch.subprocess, "Popen", side_effect=lambda *a, **kw: captured.update(kw["env"])), \
                mock.patch.dict("os.environ", {"PYRITE_HOME": "/mine"}), mock.patch.object(launch, "NEEDS_SETUP", False):
            launch.start(8787)
        self.assertNotIn(launch.SET_BY_LAUNCH, captured)


class Dates156(unittest.TestCase):
    def test_work_history_takes_the_dates_import_resume_does(self):
        for typed, value in (("3/2020", "2020-03"), ("03/2020", "2020-03"), ("March 2020", "2020-03"), ("mar 2020", "2020-03"),
                             ("Mar 2020", "2020-03"), ("2020-03", "2020-03"), ("2020", "2020")):
            with self.subTest(typed=typed):
                self.assertEqual(history_section._date(typed, "From", False)[0], value)
        with self.assertRaises(ValueError):
            history_section._date("13/2020", "From", False)
        # Words for the present are the present, and only where a date may be left open.
        for word in ("current", "today", "Present."):
            with self.subTest(word=word):
                self.assertEqual(history_section._date(word, "To", True), ("", "Present"))
                with self.assertRaises(ValueError):
                    history_section._date(word, "From", False)


class CommandLine156(Command):
    def test_doctor_speaks_of_one_blank_file_as_one(self):
        fix = doctor._blank_fix(["profile/run-notes.md"])
        self.assertTrue(fix.startswith("Fill it in: its comments say what goes where. Claude writes from it,"), fix)
        self.assertNotIn("facts.md", fix)
        self.assertNotIn("For the resume and letter", fix)
        fix = doctor._blank_fix(["profile/facts.md", "profile/resume.md"])
        self.assertIn("Fill in each, starting with facts.md", fix)
        self.assertIn("For the resume and letter", fix)
        self.assertIn("import-resume", fix)

    def test_doctor_says_where_claude_code_comes_from(self):
        with mock.patch.object(doctor, "find_claude", return_value=None):
            fix = doctor.claude_check()["fix"]
        self.assertIn("https://code.claude.com/docs/en/setup", fix)
        self.assertIn("sign in", fix)

    def test_seed_with_no_file_says_what_goes_in_it(self):
        with mock.patch.object(cli, "ROOT", Path(self.tmp.name)):
            code, out, err = self.command("seed")
        self.assertIn("example/profile/seed.toml", str(code))

    def test_init_points_at_the_dashboards_setup_too(self):
        told = "\n".join(workspace_told())
        self.assertIn("pyrite open", told)


# ---- #426, a floor shown as a deadline ----

class Floor426(Dashboard):
    def test_a_floor_to_come_says_open_until_at_least_not_apply_by(self):
        said = self.js("""() => {
          const day = new Date(Date.now() + 3 * 86400000).toISOString().slice(0, 10);
          const job = { status: 'new', deadline: day, days_to_deadline: 3, deadline_firm: false, decide_soon: true };
          const shown = deadlinePill(job);
          const block = beforeApplyBlock(job);
          const firm = deadlinePill({ ...job, deadline_firm: true });
          return [shown.textContent, shown.title, block.textContent, block.className, firm.textContent, shortDate(day)]; }""")
        label, why, block, tone, firm, on = said
        self.assertEqual(label, f"Open until at least {on}")
        self.assertIn("a floor, not a closing date", why)
        self.assertNotIn("as its deadline", why)
        self.assertIn("at least until", block)
        self.assertNotIn("Apply by", block)
        self.assertEqual(firm, f"Apply by {on}")
        # Within two days, a floor isn't urgent the way a closing date is.
        soon = self.js("""() => beforeApplyBlock({ status: 'new', deadline: new Date(Date.now() + 86400000).toISOString().slice(0, 10),
                                                  days_to_deadline: 1, deadline_firm: false }).className""")
        self.assertEqual(soon, "callout")
        self.assertEqual(tone, "callout")

    def test_a_closing_date_with_no_year_gone_by_isnt_called_a_floor(self):
        # The day after "Applications close Dec 31." the pill said the job was still open.
        pill, why, block, floor, line, floor_line = self.js("""() => {
          const day = new Date(Date.now() - 86400000).toISOString().slice(0, 10);
          const job = { status: 'ready', deadline: day, days_to_deadline: -1, deadline_firm: false, deadline_gone: true, decide_soon: false };
          const shown = deadlinePill(job), floor = { ...job, deadline_gone: false, decide_soon: true };
          return [shown.textContent, shown.title, beforeApplyBlock(job).textContent, deadlinePill(floor).textContent,
                  tailoringAtRisk(job, { run: 2 }, null, false), tailoringAtRisk(floor, { run: 2 }, null, false)]; }""")
        self.assertRegex(pill, r"^Deadline \w+ \d+(, \d{4})? passed$")
        self.assertNotIn("still open", why)
        self.assertIn("has passed", block)
        self.assertNotIn("at least until", block)
        self.assertEqual((floor, line, floor_line), ("May close any day", False, True))

    def test_one_past_its_date_its_board_still_lists_says_so_everywhere(self):
        listed = "Its board still lists it, so Pyrite didn't pass on it."
        places = lambda kept: self.js("""(kept) => {
          const day = new Date(Date.now() - 6 * 86400000).toISOString().slice(0, 10);
          const job = { status: 'ready', deadline: day, days_to_deadline: -6, deadline_firm: true, decide_soon: false, queue_skip: "expired", kept_past: kept };
          const pill = deadlinePill(job);
          return [pill.textContent, pill.title, beforeApplyBlock(job).textContent, tailoringLeftWhy(job), readyHolds(job).find((hold) => hold.kind === "deadline").text]; }""", kept)
        pill, *said = places(listed)
        self.assertRegex(pill, r"^Deadline \w+ \d+(, \d{4})? passed$")
        for told in said:
            self.assertIn(listed.rstrip("."), told)
            self.assertNotIn("next board check passes", told)
        # On no board you watch, the next check does pass on it.
        pill, tip, _, left, hold = places("")
        for told in (tip, left, hold):
            self.assertIn("next board check passes on it", told)

    def test_a_remote_job_s_row_gives_the_country_its_board_files_it_under(self):
        rows = self.js("""(places) => places.map((location) => { const job = { status: 'new', location, location_kind: 'remote', days_since_applied: null };
          return [remoteWhere(job), tailoringWhere(job), shortPlace(location)].map((said) => said.replace(/\\s/g, ' ')); })""",
                       [scoring.with_country("Remote", "India"), "Remote", "Remote - US | Austin, TX"])
        self.assertEqual(rows, [["Remote (India)"] * 3, ["Remote"] * 3, ["Remote", "Remote", "Remote - US | Austin, TX"]])

    def test_a_day_gone_by_that_may_not_be_the_closing_date_says_it_may_close_any_day(self):
        pill, tone, why, block, risk = self.js("""() => {
          const day = new Date(Date.now() - 86400000).toISOString().slice(0, 10);
          const job = { status: 'ready', deadline: day, days_to_deadline: -1, deadline_firm: false, deadline_gone: true, deadline_unsure: true, decide_soon: false };
          const shown = deadlinePill(job);
          return [shown.textContent, shown.className, shown.title, beforeApplyBlock(job).textContent, tailoringAtRisk(job, { run: 2 }, null, false)]; }""")
        self.assertEqual((pill, tone, risk), ("May close any day", "pill muted", False))
        for said in (why, block):
            self.assertIn("takes applications until", said)
            self.assertIn("may close any day", said)


class PutOff(Dashboard):
    """#951: a posting that leaves its closing date up and says it takes applications until a later day."""
    def said(self, first, later, **more):
        """What each place says of a job whose days are `first` and `later` days from today."""
        return self.js("""([first, later, more]) => {
          const iso = (days) => { const day = new Date(); day.setDate(day.getDate() + days); return `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, "0")}-${String(day.getDate()).padStart(2, "0")}`; };
          const job = { status: 'ready', deadline: iso(first), days_to_deadline: first, deadline_firm: true, deadline_gone: false, deadline_unsure: false,
                        deadline_later: iso(later), deadline_later_days: later, deadline_put_off: false, decide_soon: false, queue_skip: "expired", ...more };
          const pill = deadlinePill(job), at = { run: 2 };
          const swap = (said, day, name) => [dayName(day), shortDate(day)].reduce((now, one) => now.replace(new RegExp(`${one}(?![0-9])`, "g"), name), said);
          const place = (said) => swap(swap(said, job.deadline, "FIRST"), job.deadline_later, "LATER");
          return Object.fromEntries(Object.entries({ pill: pill.textContent, tip: pill.title, panel: beforeApplyBlock(job).querySelector("li").textContent,
            due: readyDue(job), holds: (readyHolds(job).find((hold) => hold.kind === "deadline") || { text: "" }).text, left: tailoringLeftWhy(job),
            closes: tailoringCloses(job), risk: tailoringRiskWhy(job, at, null).split(", and its turn")[0] }).map(([where, said]) => [where, place(said)]));
        }""", [first, later, more])

    ALSO = "it also says it takes applications until LATER"
    BOTH = "The posting took applications until FIRST, then until LATER, and both have passed."

    def test_once_the_first_day_has_gone_by_both_are_said_in_one_sentence(self):
        said = self.said(-8, 11, deadline_firm=False, deadline_put_off=True, decide_soon=True)
        self.assertEqual(said["pill"], "May close any day")
        self.assertEqual(said["panel"], f"Its deadline was FIRST, and {self.ALSO}.")
        self.assertEqual(said["tip"], f"Its deadline was FIRST, and {self.ALSO}.")
        self.assertEqual(said["due"], f"its deadline was FIRST, and {self.ALSO}")
        self.assertEqual(said["risk"], f"Its deadline was FIRST, and {self.ALSO}")
        for where in said.values():
            self.assertNotIn("floor", where)

    def test_a_floor_gone_by_is_still_no_deadline(self):
        said = self.said(-8, 11, deadline_firm=False, decide_soon=True)
        self.assertEqual(said["panel"], f"It took applications at least until FIRST, and {self.ALSO}.")

    def test_once_both_have_gone_by_no_place_speaks_of_a_day_to_come(self):
        for more, tip in (({}, f"{self.BOTH} The next board check passes on it for that. Undo the pass if it's still up."),
                          ({"deadline_kept": True}, f"{self.BOTH} You kept it anyway, so no board check passes on it."),
                          ({"deadline_firm": False, "deadline_gone": True}, f"{self.BOTH} No board check passes on it for that. Check it's still up."),
                          ({"deadline_firm": False, "deadline_gone": True, "deadline_unsure": True}, f"{self.BOTH} No board check passes on it for that. Check it's still up.")):
            with self.subTest(more):
                said = self.said(-27, -13, **more)
                self.assertEqual((said["pill"], said["tip"]), ("Deadline LATER passed", tip))
                self.assertEqual(said["panel"], f"{self.BOTH} Check it's still up before you spend time on it.")
                if not more.get("deadline_gone"):
                    self.assertIn("FIRST, then until LATER", said["holds"])
                self.assertIn("FIRST, then until LATER", said["left"])
                for where, words in said.items():
                    if where != "closes" and where != "risk" and where != "due":
                        self.assertNotIn("takes applications until", words)
                        self.assertNotIn("any day", words)

    def test_before_the_first_day_each_says_the_later_one_too(self):
        said = self.said(8, 19)
        self.assertEqual((said["pill"], said["panel"]), ("Apply by FIRST", "Apply by FIRST, in 8 days. It also says it takes applications until LATER."))
        self.assertIn("until LATER", said["tip"])


def workspace_told():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, \
            mock.patch.object(store, "HOME_POINTER", Path(tmp) / ".pyrite-home"), mock.patch.dict("os.environ", {"PYRITE_HOME": ""}):
        return workspace.create(str(Path(tmp) / "search"), "Sam Doe")


if __name__ == "__main__":
    unittest.main()
