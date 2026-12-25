"""What must hold over a whole search, whatever is in it: the invented one in realistic.py, read, moved and scored again.

Examples live in the other modules. A rule here is asked of every job, and a fault it finds gets an example there."""
import csv
import email
import io
import json
import random
import re
import tempfile
import threading
import unittest
import unittest.mock as mock
import urllib.request
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

from support import assert_linear

import realistic  # Also sets up the throwaway workspace every path points into.
from pyrite import (
    answers,
    checks,
    deadline,
    discover,
    export,
    gaps,
    inbox,
    interviews,
    mailtext,
    manages,
    market,
    pay,
    prices,
    quality,
    score,
    server,
    skillage,
    sources,
    store,
    tracking,
    worksearch,
)

CLOSED = ("passed", "closed", "rejected", "ghosted", "withdrawn")
# To do's kinds that ask about one job at a time, and what a job must be for each.
STANDS = {
    "Send": lambda job: job["status"] == "ready" and not job["posting_closed_at"] and not job["changed_since_check"],
    "Check again": lambda job: job["status"] in ("ready", "needs_fix"),
    "Blocked": lambda job: job["status"] == "needs_fix",
    "New listing": lambda job: job["status"] == "new" and not job["posting_closed_at"],
    "Follow up": lambda job: job["applied_at"] and job["status"] in store.ACTIVE,
    "Gone quiet": lambda job: job["applied_at"] and job["status"] in store.ACTIVE,
    "Possible reply": lambda job: job["applied_at"],
    "Closing soon": lambda job: job["status"] in ("new", "shortlisted", "needs_fix", "ready"),
}


class Pile(unittest.TestCase):
    """A copy of the invented search, with Pyrite pointed at it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = realistic.workspace(Path(tmp.name) / "search")
        self.cfg = self.enterContext(realistic.at(self.root))
        self.conn = store.connect()
        self.addCleanup(self.conn.close)

    def jobs(self, where="1"):
        return [dict(row) for row in self.conn.execute(f"SELECT * FROM jobs WHERE {where} ORDER BY id")]

    def tables(self):
        """Every row of every table, to compare a workspace before and after."""
        names = [row[0] for row in self.conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
        return {name: [tuple(row) for row in self.conn.execute(f"SELECT * FROM {name}")] for name in names}


class TheSearchItself(Pile):
    def test_it_holds_the_shapes_that_broke_things(self):
        jobs = self.jobs()
        self.assertGreater(len(jobs), 200)
        words = "\n".join(job["description"] for job in jobs)
        sizes = sorted(len(job["description"]) for job in jobs)
        self.assertGreater(sizes[-1], 10_000)
        self.assertEqual(sizes[0], 0)
        self.assertGreater(sizes[len(sizes) // 2], 3_000)
        for char in "’–—•\u202f\u2011®…§é":
            self.assertIn(char, words, f"U+{ord(char):04X}")
        locations = [job["location"] for job in jobs]
        self.assertGreater(max(map(len, locations)), 300)
        self.assertTrue({"", "Remote", "Paris"} <= set(locations))  # Hamburg and Haifa are only abroad, so they're left out (#881).
        self.assertTrue({"Hamburg", "Haifa"} <= {row[0] for row in self.conn.execute("SELECT location FROM rejected WHERE reason = 'location'")})
        self.assertTrue(any(place.count(" | ") > 3 for place in locations) and any(place.count(";") > 1 for place in locations))
        self.assertGreater(sum(not job["workplace"] for job in jobs), len(jobs) / 2)
        self.assertGreater(len({re.sub(r"[\d,.]+", "9", job["comp"]) for job in jobs}), 9)
        self.assertLess(set(store.ACTIVE) | set(CLOSED), {job["status"] for job in jobs} | {"accepted"})
        self.assertTrue(any(job["reposts"] for job in jobs) and any(job["redates"] for job in jobs))
        self.assertTrue(any(job["posting_closed_at"] and job["applied_at"] for job in jobs))
        self.assertGreater(self.conn.execute("SELECT COUNT(*) FROM listings").fetchone()[0], len(jobs))
        self.assertTrue(any(tries > 1 for tries in store.fix_attempts(self.conn).values()))
        clocks = {row[0][11:13] for row in self.conn.execute("SELECT ts FROM events")}
        self.assertTrue({"23", "00"} & clocks)
        with self.subTest("the last board check began one day and ended the next"):
            begun, ended = (datetime.fromisoformat(stamp).astimezone().date() for stamp in self.conn.execute(
                "SELECT started_at, finished_at FROM runs ORDER BY id DESC LIMIT 1").fetchone())
            self.assertEqual(ended - begun, timedelta(days=1))

    def test_the_same_day_makes_the_same_search(self):
        posts = [realistic._posts(random.Random(realistic.SEED), date(2026, 3, 9)) for _ in range(2)]
        self.assertEqual(*posts)

    def test_every_address_in_it_is_made_up(self):
        """Mail goes to and from .example, and links to it or to a board whose name says it's an example."""
        for job in self.jobs("url != ''"):
            address = re.match(r"https://([^/]+)/([^/?]*)", job["url"])
            self.assertTrue(address and (address[1].endswith(".example") or "example" in address[1] or
                                         address[1] in ("jobs.lever.co", "jobs.ashbyhq.com") and address[2].endswith("example")), job["url"])
        people = "\n".join(str(row[0]) for row in self.conn.execute("SELECT detail FROM events UNION SELECT excerpt FROM reply_mail"))
        self.assertFalse([found for found in re.findall(r"@[\w.-]+", people) if not found.endswith((".example", "example.com"))])


class ThePages(Pile):
    def test_every_page_and_panel_builds(self):
        for module, refusal in ((market, market.Unavailable("Offline.")), (prices, prices.Unavailable("Offline."))):
            self.enterContext(mock.patch.object(module, "_download", side_effect=refusal))
        httpd = server.make_server(0)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (httpd.shutdown(), httpd.server_close(), thread.join()))

        def get(path):
            with urllib.request.urlopen(f"http://127.0.0.1:{httpd.server_address[1]}{path}", timeout=120) as answer:
                return answer.read()
        for page in ("state", "settings", "facts", "profile", "profile/workspace", "profile/rescore", "industries", "work-search",
                     "generic", "ai-usage", "settings/pause", "applications.csv"):
            with self.subTest(page):
                self.assertTrue(get(f"/api/{page}"))
        jobs = self.jobs()
        # One of each status and board at least, and every one past being a prospect.
        kinds = {(job["status"], job["source_key"].partition(":")[0]): job for job in jobs}
        shown = {job["id"]: job for job in [*kinds.values(), *(job for job in jobs if job["applied_at"] or job["app_folder"])]}
        for number, job in shown.items():
            with self.subTest("panel", company=job["company"], title=job["title"]):
                panel = json.loads(get(f"/api/job/{number}"))
                self.assertEqual((panel["id"], panel["description"]), (number, job["description"]))

    def test_the_counts_agree_with_the_lists_they_count(self):
        state = server.build_state(self.conn, self.cfg)
        jobs, orders, stats = {job["id"]: job for job in state["jobs"]}, state["orders"], state["stats"]
        self.assertEqual(sorted(jobs), [job["id"] for job in self.jobs()])
        status = Counter(job["status"] for job in jobs.values())
        stage = {part["stage"]: part["count"] for part in state["funnel"]}
        closed = {part["label"]: part["count"] for part in state["closed"]}
        self.assertEqual(sum(stage.values()) + sum(closed.values()), len(jobs))
        self.assertEqual((stats["to_triage"], stats["awaiting"], stats["applied"]),
                         (status["new"], status["applied"], sum(bool(job["applied_at"]) for job in jobs.values())))
        self.assertEqual(stats["heard"], stats["replied"] + stats["rejected"])
        by_kind = Counter(order["kind"] for order in orders)
        self.assertEqual(stats["to_send"], by_kind["Send"])
        self.assertEqual(stats["ready"], by_kind["Send"] + stats["ready_recheck"] + stats["ready_rewriting"])
        self.assertEqual(stats["follow_ups"], by_kind["Follow up"])
        self.assertEqual(sorted(job["send_place"] for job in jobs.values() if job.get("send_place")), list(range(1, stats["ready"] + 1)))
        first = [order["job_id"] for order in orders if order["kind"] == "Send"]
        self.assertEqual(first, sorted(first, key=lambda number: jobs[number]["send_place"]))
        companies = state["companies"]
        self.assertEqual(sum(company["sent"] for company in companies), stats["applied"])
        self.assertEqual(sum(company["new"] for company in companies), sum(job["status"] == "new" and not job["posting_closed_at"] for job in jobs.values()))
        for order in orders:
            holds = STANDS.get(order["kind"])
            if holds and order.get("job_id"):
                with self.subTest(order["kind"], company=jobs[order["job_id"]]["company"]):
                    self.assertTrue(holds(jobs[order["job_id"]]))
        # A possible reply has an item for each email, however many a job has.
        twice = [key for key, count in Counter((order["kind"], order.get("reply") or order.get("job_id")) for order in orders
                                               if order.get("reply") or order.get("job_id")).items() if count > 1]
        self.assertEqual(twice, [])

    def test_building_a_page_changes_nothing(self):
        before = self.tables()
        server.build_state(self.conn, self.cfg)
        worksearch.view(self.conn, self.cfg)
        gaps.view(self.conn)
        self.assertEqual(self.tables(), before)

    def test_each_day_on_the_work_search_record_is_the_day_it_was_here(self):
        """A job applied to at 11 at night, or in the hour that comes twice, counts on that day, here and in the export."""
        sent = {job["id"]: datetime.fromisoformat(job["applied_at"]).astimezone().date().isoformat() for job in self.jobs("applied_at IS NOT NULL")}
        found = [item for item in worksearch.activities(self.conn) if str(item.get("id", "")).startswith("applied-")]
        self.assertEqual({item["id"].partition("-")[2]: str(item["day"]) for item in found}, {str(number): day for number, day in sent.items()})

    def test_the_export_opens_and_has_every_application(self):
        rows = list(csv.DictReader(io.StringIO(export.csv_text(self.conn))))
        sent = self.jobs("applied_at IS NOT NULL")
        self.assertEqual(sorted((row["Employer"], row["Position"]) for row in rows),
                         sorted((job["company"], " ".join(job["title"].split())) for job in sent))
        self.assertTrue(all("\n" not in value and "\r" not in value for row in rows for value in row.values()))


class ScoringAgain(Pile):
    def test_a_rescore_loses_no_job_and_leaves_what_you_acted_on_alone(self):
        before = {job["id"]: job for job in self.jobs()}
        cfg = {**self.cfg, "run": {**self.cfg["run"], "min_score": 45}, "scoring": {**self.cfg["scoring"], "keywords": [["firmware", 1], ["machine learning", 2]]}}
        done = discover.rescore(self.conn, cfg)
        after = {job["id"]: job for job in self.jobs()}
        self.assertEqual(sorted(after), sorted(before))
        self.assertTrue(done["dropped"])  # Or this shows nothing.
        self.assertGreater(sum(after[number]["score"] != job["score"] for number, job in before.items()), 50)
        self.assertEqual({number: job for number, job in after.items() if before[number]["status"] != "new"},
                         {number: job for number, job in before.items() if job["status"] != "new"})
        self.assertEqual(sum(job["left_out"] is not None for job in after.values()), done["dropped"])
        with self.subTest("the settings put back bring each one back"):
            discover.rescore(self.conn, self.cfg)
            back = {job["id"]: (job["status"], job["score"], job["left_out"]) for job in self.jobs()}
            self.assertEqual(back, {number: (job["status"], job["score"], job["left_out"]) for number, job in before.items()})

    def test_a_second_rescore_changes_nothing(self):
        discover.rescore(self.conn, self.cfg)
        before = self.tables()
        due = discover.rescore_due(self.conn, self.cfg)
        self.assertEqual((due["changed"], due["dropped"]), (0, 0))
        discover.rescore(self.conn, self.cfg)
        self.assertEqual(self.tables(), before)

    def test_the_same_boards_read_again_add_nothing(self):
        """A check of boards that haven't changed finds no new job, repost or closing."""
        day = datetime.now().astimezone().date()
        boards = realistic.Boards(day, realistic._posts(random.Random(realistic.SEED), day), now=len(realistic.SWEEPS) - 1)
        before = [(job["id"], job["status"], job["reposts"], job["posting_closed_at"]) for job in self.jobs()]
        with realistic.read_by(boards):
            stats = discover.run(self.conn, cfg=self.cfg)
        self.assertEqual((stats["new"], stats["reposted"], stats["closed"]), (0, 0, 0))
        self.assertEqual([(job["id"], job["status"], job["reposts"], job["posting_closed_at"]) for job in self.jobs()], before)


class ReadingEachOne(Pile):
    def test_every_place_reads_without_raising_and_the_same_twice(self):
        rejected = [(row["location"] or "", row["workplace"] or "") for row in self.conn.execute("SELECT * FROM rejected")]
        for place, workplace in sorted({(job["location"], job["workplace"]) for job in self.jobs()} | set(rejected)):
            with self.subTest(place[:60], workplace=workplace):
                kind = score.classify_location(place, workplace, self.cfg)
                self.assertIn(kind, ("local", "remote", "unknown", "out"))
                self.assertEqual(score.classify_location(place, workplace, self.cfg), kind)

    def test_a_town_is_the_same_town_however_its_board_writes_it(self):
        """Every way the invented boards write one of home's towns is local."""
        ways = {place for job in self.jobs() for place in job["location"].split(" | ") if re.search("madison|middleton|verona|waunakee|fitchburg", place, re.I)}
        self.assertGreater(len(ways), 12)
        self.assertEqual([place for place in sorted(ways) if score.classify_location(place, "", self.cfg) != "local"], [])

    def test_pay_reads_as_a_range_the_right_way_round(self):
        read = {job["comp"]: pay.parse(job["comp"]) for job in self.jobs("comp GLOB '*[0-9]*'")}
        self.assertGreater(len(read), 100)
        for written, found in read.items():
            with self.subTest(written):
                self.assertIsNotNone(found)
                self.assertLessEqual(found.low, found.high)

    def test_a_letter_naming_any_job_here_isnt_blocked_for_its_name(self):
        """Every company and title, however it's written, goes through the fact check whole."""
        found_in = checks._read_sources(self.cfg)
        letter = (self.root / "profile" / "cover-letter.md").read_text(encoding="utf-8")
        for job in self.jobs():
            named = letter.replace("your company", job["company"]).replace("the Principal Drives Engineer", f"the {' '.join(job['title'].split())}")
            errors, _ = checks.check_text(named, "letter", self.cfg, found_in, job["company"], job["title"], location=job["location"])
            with self.subTest(company=job["company"], title=job["title"]):
                self.assertEqual(errors, [])

    def test_no_check_on_a_posting_takes_work_that_outgrows_its_length(self):
        texts = "\n\n".join(dict.fromkeys(job["description"] for job in self.jobs()))
        today = date(2026, 6, 1)
        readers = {
            "pay": sources.find_comp, "deadline": lambda text: deadline.in_posting(text, today), "scam": quality.scam_signs, "evergreen": quality.evergreen,
            "opening": lambda text: quality.not_an_opening("Staff Engineer", text), "skills": lambda text: skillage.asks(text, today),
            "manages": lambda text: manages.read("Staff Engineer", text), "html": sources.html_to_text,
            "score": lambda text: score.evaluate("Staff Firmware Engineer", "Madison, WI", "", text, self.cfg, "Quill"),
            "place": lambda text: score.classify_location("Springfield", "", self.cfg, text),
        }
        shapes = {"as written": texts, "with no line breaks": " ".join(texts.split()), "with no sentence ends": re.sub(r"[.!?:]", "", texts)}
        for (name, read), (shape, text) in ((reader, shape) for reader in readers.items() for shape in shapes.items()):
            with self.subTest(name, shape=shape):
                # The same words again and again, or a stretch that names more pay takes longer for that alone.
                part = text[:5_000]
                assert_linear(self, lambda size, read=read, part=part: read((part * (size // len(part) + 1))[:size]), len(part))


class Mail(Pile):
    def messages(self):
        """Each kind of message about each application, a few minutes apart, as a mailbox holds them."""
        jobs = self.jobs("applied_at IS NOT NULL AND status IN ('applied', 'responded', 'interviewing') AND source_key != 'manual'")
        now = datetime.now().astimezone().replace(microsecond=0) - timedelta(hours=3)
        return [realistic.letter(job, kind, now + timedelta(minutes=number), as_html=number % 2 == 0)
                for number, (job, kind) in enumerate((job, kind) for job in jobs for kind in realistic.MAIL)]

    def test_mail_read_twice_is_recorded_once(self):
        raws = self.messages()
        self.assertTrue(realistic.record_mail(self.conn, self.cfg, raws))
        before = self.tables()
        self.assertEqual(realistic.record_mail(self.conn, self.cfg, raws + raws[::-1]), [])
        self.assertEqual(self.tables(), before)
        lines = Counter((row["job_id"], row["detail"]) for row in self.conn.execute("SELECT job_id, detail FROM events WHERE kind = ?", (store.REPLY_DETECTED,)))
        self.assertEqual([line for line, count in lines.items() if count > 1], [])

    def test_mail_goes_only_to_the_employer_it_came_from(self):
        """Quill's mail isn't Quill Robotics', nor Northwind's Northwind Fabrication's."""
        found = realistic.record_mail(self.conn, self.cfg, self.messages())
        domains = {row[0]: "ladle-people.example" if row[0] == "Ladle" else row[3] for row in realistic.EMPLOYERS}
        self.assertEqual([one for one in found if not one["sender"].endswith(f"@{domains[one['company']]}")], [])

    def test_a_rejection_is_never_taken_from_a_quote_or_from_hidden_text(self):
        for kind, (_, _, subject, _) in realistic.MAIL.items():
            for as_html in (False, True):
                raw = realistic.letter({"company": "Quill", "title": "Staff Firmware Engineer"}, kind, datetime.now().astimezone(), as_html)
                with self.subTest(kind, as_html=as_html):
                    said = mailtext.reply_kind(subject, inbox.text_of(raw))
                    self.assertEqual(said == mailtext.REJECTION, kind == "rejection")
                    if kind in ("invite", "forwarded"):
                        sender = email.message_from_bytes(raw)["From"].rpartition("<")[2].rstrip(">")
                        text = inbox.text_of(raw, subject, inbox.colleague(sender))
                        self.assertEqual(mailtext.reply_kind(subject, text), mailtext.RESPONSE)


class TakingItBack(Pile):
    def test_an_undo_restores_the_row_exactly(self):
        """Every status button, on every job it can be pressed on: Undo leaves the row, its files and its timeline as they were."""
        presses = {"new": [("status", {"status": "passed"}), ("tailor_next", {})], "shortlisted": [("status", {"status": "passed"})],
                   "ready": [("status", {"status": "applied"}), ("status", {"status": "passed"})], "needs_fix": [("status", {"status": "passed"})],
                   "applied": [("heard_back", {"kind": kind}) for kind in server.HEARD_BACK] + [("status", {"status": "ghosted"}), ("heard_back", {"kind": "rejected", "encouraged": True})],
                   "responded": [("heard_back", {"kind": "interview"}), ("status", {"status": "withdrawn"})], "interviewing": [("heard_back", {"kind": "offer"})],
                   "offer": [("accept", {})], "passed": [("unpass", {}), ("tailor_next", {})], "rejected": [("reopen", {})], "ghosted": [("reopen", {})], "closed": [("tailor_next", {})]}

        # Pyrite's list of its own copies is only ever added to, and an older version's answer that only you can give stays withheld (#896).
        kept = (store.MADE, answers.RECORD, answers.DATA)

        def held(number):
            row = dict(store.get_job(self.conn, number))
            del row["undo"]  # The note Undo reads, which it uses up.
            folder = self.root / row["app_folder"] if row["app_folder"] else None
            files = {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob("*")
                     if path.is_file() and path.name not in kept} if folder else {}
            events = [tuple(event) for event in self.conn.execute("SELECT * FROM events WHERE job_id = ? AND kind != ? ORDER BY id", (number, tracking.UNDONE))]
            signs = [tuple(sign) for sign in self.conn.execute("SELECT * FROM company_signs WHERE job_id = ?", (number,))]
            return row, files, events, signs
        pressed = Counter()
        for status, buttons in presses.items():
            for job in self.jobs(f"status = '{status}'")[:9]:
                for action, body in buttons:
                    before = held(job["id"])
                    with self.subTest(action, was=status, company=job["company"], **body):
                        try:
                            server.apply_action(self.conn, job["id"], {"action": action, **body}, self.cfg)
                        except ValueError:
                            self.conn.rollback()  # One this job can't take, such as Undo pass on one judged Skip while new.
                            self.assertEqual(held(job["id"]), before)
                            continue
                        self.assertNotEqual(held(job["id"])[0], before[0])
                        server.apply_action(self.conn, job["id"], {"action": "undo"}, self.cfg)
                        self.conn.commit()
                        self.assertEqual(held(job["id"]), before)
                        pressed[status] += 1
        self.assertEqual(set(pressed), set(presses))

    def test_a_round_taken_off_and_put_back_is_the_same_round(self):
        for row in self.conn.execute("SELECT * FROM rounds").fetchall():
            before = dict(row), store.get_job(self.conn, row["job_id"])["next_action_date"]
            interviews.delete_round(self.conn, row["job_id"], row["id"])
            interviews.undo_round(self.conn, row["job_id"], row["id"])
            after = self.conn.execute("SELECT * FROM rounds WHERE id = ?", (row["id"],)).fetchone()
            self.assertEqual((dict(after), store.get_job(self.conn, row["job_id"])["next_action_date"]), before)


class LookingAtOne(unittest.TestCase):
    def test_the_script_makes_one_only_where_nothing_is(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            folder = Path(tmp) / "pretend"
            for where, refused in ((folder, ""), (folder, "isn't empty"), (store.CODE_ROOT / "pretend", "inside the repository")):
                with self.subTest(refused or "made"), mock.patch("sys.argv", ["realistic.py", str(where)]), mock.patch("builtins.print"):
                    if refused:
                        with self.assertRaisesRegex(SystemExit, refused):
                            realistic.main()
                    else:
                        realistic.main()
            self.assertTrue((folder / "data" / "pyrite.db").is_file())


if __name__ == "__main__":
    unittest.main()
