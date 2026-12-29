"""Your applications as a spreadsheet, for the days you choose (#254)."""
import contextlib
import csv
import errno
import io
import threading
import unittest
import unittest.mock as mock
import urllib.error
import urllib.request
from datetime import date, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

import support

from pyrite import cli, export, interviews, server, store, util, worksearch


class Sent(support.Base):
    """A few applications, sent on days of their own, and a prospect that never was."""

    def setUp(self):
        super().setUp()
        self.sent("Acme", "Firmware Engineer", "2026-11-02", "rejected", closed="2026-11-20")
        self.sent("Søren & Müller", "Ingénieur, systèmes", "2026-12-01", "interviewing", interview="2026-12-10", reply="2026-12-05")
        self.sent("Hooli", "Tester", "2026-12-15", "applied")
        self.add(source_id="prospect", company="Never Sent", title="Prospect")
        self.conn.commit()

    def sent(self, company, title, day, status, **dates):
        job = self.add(source_id=f"{company}-{day}", company=company, title=title)
        stamps = {"applied_at": day, "closed_out_at": dates.get("closed"), "interview_at": dates.get("interview"),
                  "response_at": dates.get("reply"), "offer_at": dates.get("offer")}
        self.conn.execute(f"UPDATE jobs SET status = ?, {', '.join(f'{key} = ?' for key in stamps)} WHERE id = ?",
                          (status, *(f"{at}T12:00:00+00:00" if at else None for at in stamps.values()), job))
        return job

    def rows(self, start=None, end=None):
        return list(csv.DictReader(io.StringIO(export.csv_text(self.conn, start, end))))


class Rows(Sent):
    def test_each_application_with_its_dates_status_and_outcome_oldest_first(self):
        rows = self.rows()
        self.assertEqual([row["Employer"] for row in rows], ["Acme", "Søren & Müller", "Hooli"])
        self.assertEqual({key: rows[0][key] for key in ("Applied", "Status", "Outcome", "Closed", "First interview")},
                         {"Applied": "2026-11-02", "Status": "Rejected", "Outcome": "Turned down before an interview",
                          "Closed": "2026-11-20", "First interview": ""})
        # The day it moved to Interviewing is when you pressed the button, not the interview's, so it isn't given (#713).
        self.assertEqual({key: rows[1][key] for key in ("Position", "Reply recorded", "First interview", "Outcome")},
                         {"Position": "Ingénieur, systèmes", "Reply recorded": "2026-12-05", "First interview": "", "Outcome": ""})
        self.assertEqual(rows[2]["Outcome"], "")

    def test_the_first_interview_is_the_earliest_round_on_record(self):
        jobs = {row["company"]: row["id"] for row in self.conn.execute("SELECT id, company FROM jobs")}
        for day in ("2026-12-22T09:30", "2026-12-09", "2026-12-09T23:45"):  # Written here as it was here, so never moved to UTC.
            interviews.add_round(self.conn, jobs["Søren & Müller"], {"at": day, "kind": "phone_screen"})
        interviews.add_round(self.conn, jobs["Hooli"], {"at": "2026-12-20T23:30", "kind": "technical"})
        rows = {row["Employer"]: row["First interview"] for row in self.rows()}
        self.assertEqual(rows, {"Acme": "", "Søren & Müller": "2026-12-09", "Hooli": "2026-12-20"})

    def test_a_round_held_before_a_no_says_after_an_interview(self):
        # #722: the phone screen was on record beside "Turned down before an interview", without the Interview button.
        for kind, held, outcome in (("phone_screen", "2026-11-10", "Turned down after an interview"),
                                    ("take_home", "", "Turned down before an interview")):
            with self.subTest(kind):
                self.conn.execute("DELETE FROM rounds")
                job = self.conn.execute("SELECT id FROM jobs WHERE company = 'Acme'").fetchone()[0]
                interviews.add_round(self.conn, job, {"at": "2026-11-10", "kind": kind})
                self.assertEqual({key: self.rows()[0][key] for key in ("Outcome", "First interview")}, {"Outcome": outcome, "First interview": held})

    def test_an_earlier_application_doesnt_give_its_day_as_the_day_it_closed(self):
        self.conn.execute("UPDATE jobs SET closed_out_at = applied_at WHERE company = 'Acme'")
        self.assertEqual(self.rows()[0]["Closed"], "")

    def test_what_came_with_the_application_is_on_its_day_wherever_its_saved(self):
        # Sent, answered and closed where the day was the one after the stamp's here, recorded in one go or a second apart.
        stamp, days = "2026-12-10T12:00:00+00:00", {}
        here = store.local_day(stamp)
        for number, (status, second) in enumerate((("offer", 0), ("offer", 1), ("rejected", 1))):
            with self.subTest(status=status, second=second):
                job = self.sent(f"Trip {number}", "Engineer", "2026-12-10", status)
                after = stamp.replace("00+", f"0{second}+")
                there = (here + timedelta(days=1)).isoformat()
                self.conn.execute("UPDATE jobs SET applied_day = ?, response_at = ?, offer_at = ? WHERE id = ?",
                                  (there, after, after if status == "offer" else None, job))
                if status == "rejected":
                    self.conn.execute("UPDATE jobs SET closed_out_at = ?, closed_out_day = ? WHERE id = ?", (after, there, job))
                days = next(row for row in self.rows() if row["Employer"] == f"Trip {number}")
                self.assertEqual([days[key] for key in ("Applied", "Reply recorded", "Offer", "Closed")],
                                 [there, there, there if status == "offer" else "", there if status == "rejected" else ""])

    def test_the_day_it_closed_is_the_one_kept_and_so_is_a_rejections_reply(self):
        job = self.conn.execute("SELECT id FROM jobs WHERE company = 'Acme'").fetchone()[0]
        here = store.local_day("2026-11-20T12:00:00+00:00")
        kept = (here - timedelta(days=1)).isoformat()
        self.conn.execute("UPDATE jobs SET closed_out_day = ?, response_at = closed_out_at WHERE id = ?", (kept, job))
        self.assertEqual([self.rows()[0][key] for key in ("Applied", "Reply recorded", "Closed")], ["2026-11-02", kept, kept])
        # A day left behind by an earlier closing isn't this one's: no two time zones are more than a day apart.
        self.conn.execute("UPDATE jobs SET closed_out_day = '2026-11-05' WHERE id = ?", (job,))
        self.assertEqual([self.rows()[0][key] for key in ("Reply recorded", "Closed")], [here.isoformat()] * 2)

    def test_a_date_that_cant_be_read_is_left_empty(self):
        self.conn.execute("UPDATE jobs SET response_at = 'soon', offer_at = '2026-11-12' WHERE company = 'Acme'")
        self.assertEqual([self.rows()[0][key] for key in ("Reply recorded", "Offer", "Closed")], ["", "2026-11-12", "2026-11-20"])

    def test_the_days_chosen_count_both_ends_by_the_day_applied(self):
        for start, end, found in (("2026-12-01", "2026-12-15", 2), ("2026-12-02", None, 1), (None, "2026-12-01", 2),
                                  ("2026-11-03", "2026-11-30", 0)):
            with self.subTest(start=start, end=end):
                self.assertEqual(len(self.rows(*(date.fromisoformat(day) if day else None for day in (start, end)))), found)

    def test_an_evening_application_is_on_the_day_it_was_here(self):
        job = self.sent("Late", "Engineer", "2026-12-20", "applied")
        self.conn.execute("UPDATE jobs SET applied_at = ? WHERE id = ?", ("2026-12-21T03:30:00+00:00", job))
        from pyrite import score
        self.assertEqual(self.rows()[-1]["Applied"], score.parse_date("2026-12-21T03:30:00+00:00").isoformat())

    def test_what_came_of_each(self):
        cases = (("rejected", {"interview": "2026-12-10"}, "Turned down after an interview"), ("ghosted", {}, "No reply"),
                 ("ghosted", {"reply": "2026-12-05"}, "Nothing more after a reply"),
                 ("ghosted", {"interview": "2026-12-10"}, "Nothing more after an interview"),
                 ("accepted", {"offer": "2026-12-12"}, "Took the offer"), ("withdrawn", {}, "You withdrew"),
                 ("withdrawn", {"offer": "2026-12-12"}, "You withdrew after an offer"),
                 ("rejected", {"offer": "2026-12-12"}, "Turned down after an offer"),
                 ("closed", {}, "The posting closed"), ("passed", {}, "You passed on it"), ("offer", {"offer": "2026-12-12"}, ""))
        for number, (status, dates, said) in enumerate(cases):
            with self.subTest(status=status, dates=dates):
                self.sent(f"Case {number}", "Engineer", "2026-12-16", status, **dates)
                self.assertEqual(self.rows()[-1]["Outcome"], said)

    def test_every_status_has_an_outcome_or_is_still_open(self):
        for status in store.STATUSES:
            with self.subTest(status=status):
                self.assertEqual(bool(export.outcome({"status": status, "interview_at": None, "offer_at": None, "response_at": None}, False)),
                                 status not in store.ACTIVE)

    def test_text_that_would_run_as_a_formula_is_made_harmless(self):
        nasty = ("=HYPERLINK(\"http://x.example\",\"Click\")", "+1", "-2+3", "@SUM(A1)", "\t=1+1", " =1+1", "\n=1+1", "＝1+1", "＠x")
        for number, text in enumerate(nasty):
            self.sent(text, text, f"2026-12-{16 + number:02d}", "applied")
        for row in self.rows()[3:]:
            for key in ("Employer", "Position"):
                with self.subTest(cell=row[key]):
                    self.assertTrue(row[key].startswith("'"), row[key])
        for text in ("Acme", "3M", "AT&T", "O'Neil = Sons", "", "2026-12-01"):
            self.assertEqual(util.sheet_cell(text), text)
        self.assertEqual(worksearch._cell("@x"), "'@x")  # The work search record is held to the same.

    def test_no_cell_runs_where_a_spreadsheet_splits_at_semicolons(self):
        # As Excel does over much of Europe: a quote partway through a cell means nothing there, so a comma's quoting
        # doesn't hold, and a line break ends the row (#699).
        nasty = ("Engineer;=1+2;", "a;+1", "a;-2", "a;@SUM(A1)", "a; =1", "a;\t=1", "a;;=1", "a;\u00a0=1", "a;＝1", 'a;"=1"', 'a;""=1',
                 "a, b;=1", 'Engineer;=HYPERLINK("http://x.example";"open")', "a\n=1+1", "a\r\n=1+1", "a;\n=1", 'a\n"=1', "=1;=1")
        for text in nasty:
            out = io.StringIO()
            csv.writer(out).writerows([[util.sheet_cell(value) for value in row] for row in ((text, "x"), ("x", text, "y, z"), (text, text))])
            for mark in ";,":
                with self.subTest(text=text, split_at=mark):
                    cells = [cell for row in csv.reader(io.StringIO(out.getvalue(), newline=""), delimiter=mark) for cell in row]
                    self.assertEqual([cell for cell in cells if cell.strip().startswith(tuple("=+-@＝＋－＠"))], [])
        for text in ("Acme; Tools", "R&D; C++; C#", "9;5", "a; b=c", "O'Neil;", ";", "Met Sam\nand Alex", "a;'x'"):
            self.assertEqual(util.sheet_cell(text), text)
        self.assertEqual(util.sheet_cell("Engineer;=1+2;"), "Engineer;'=1+2;")

    def test_a_very_long_cell_is_quick(self):
        for start, piece, end in (("", ";", ""), ("", "\n", "x"), ("", '; "', ""), (";", " ", "x")):
            def read(size, start=start, piece=piece, end=end):
                util.sheet_cell(start + piece * (size // len(piece)) + end)
            with self.subTest(piece=piece):
                support.assert_linear(self, read, 50_000)

    def test_a_name_over_two_lines_is_one_line(self):
        self.sent("Two\r\nLines  Inc", "Engineer", "2026-12-20", "applied")
        self.assertEqual(self.rows()[-1]["Employer"], "Two Lines Inc")


class SavedFile:
    """What holds for any command that saves a spreadsheet: `verb` is the command, and each is held to all of these (#807)."""
    verb = ()

    def command(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(cli, "_open_db", side_effect=lambda: store.connect(Path(self.tmp.name) / "t.db")):
            try:
                cli.main([*self.verb, *argv])
            except SystemExit as stop:
                return stop.code, out.getvalue(), err.getvalue()
        return 0, out.getvalue(), err.getvalue()

    def test_it_writes_a_file_excel_reads_as_utf_8(self):
        path = Path(self.tmp.name) / "saved.csv"
        code, out, _ = self.command(str(path))
        self.assertEqual(code, 0)
        self.assertIn(str(path), out)
        data = path.read_bytes()
        self.assertTrue(data.startswith(b"\xef\xbb\xbf"))  # Without it, Excel reads Søren as SÃ¸ren.
        self.assertIn("Søren & Müller", data.decode("utf-8-sig"))
        self.assertIn(b"\r\n", data)
        self.assertNotIn(b"\r\r\n", data)

    def test_your_home_folder_can_be_written_as_a_tilde(self):
        with mock.patch.dict("os.environ", {"HOME": self.tmp.name, "USERPROFILE": self.tmp.name}):
            self.assertEqual(self.command("~/home.csv")[0], 0)
        self.assertTrue((Path(self.tmp.name) / "home.csv").is_file())

    def test_a_file_thats_there_is_never_written_over(self):
        there = Path(self.tmp.name) / "mine.csv"
        there.write_bytes(b"my notes")
        folder = Path(self.tmp.name) / "folder"
        folder.mkdir()
        for path, said in ((there, "is there already"), (folder, "is a folder")):
            with self.subTest(path=path.name):
                code, out, _ = self.command(str(path))
                self.assertIn(str(path), str(code))
                self.assertIn(said, str(code))
                self.assertIn("another name", str(code))
                self.assertEqual(out, "")
        self.assertEqual(there.read_bytes(), b"my notes")
        self.assertEqual(list(folder.iterdir()), [])

    def test_nothing_is_added_to_the_workspaces_own_folders(self):
        seed, facts = store.ROOT / "profile" / "search.toml", store.ROOT / "profile" / "facts.md"
        text, fact_bank = seed.read_bytes(), facts.read_bytes()
        for path in (seed, facts, store.ROOT / "profile" / "seed.csv", store.ROOT / "data" / "x.csv", store.ROOT / "applications" / "a" / "x.csv",
                     store.ROOT / "profile" / ".." / "data" / "x.csv"):
            with self.subTest(path=path):
                code, _, _ = self.command(str(path))
                self.assertRegex(str(code), "is in your workspace's (profile|data|applications) folder|is there already")
        self.assertEqual((seed.read_bytes(), facts.read_bytes()), (text, fact_bank))
        self.assertFalse((store.ROOT / "profile" / "seed.csv").exists() or (store.ROOT / "data" / "x.csv").exists())

    def test_one_that_stops_partway_leaves_no_file_in_the_way_of_the_next_try(self):
        path = Path(self.tmp.name) / "full.csv"

        class Full(io.FileIO):
            def write(self, data):
                raise OSError(errno.ENOSPC, "No space left on device")

        real = Path.open

        def full(self, mode="r", *args, encoding=None, newline=None, **kw):
            # As a full disk does it: the writes are held, and closing the file is what fails.
            if mode != "x":
                return real(self, mode, *args, encoding=encoding, newline=newline, **kw)
            return io.TextIOWrapper(io.BufferedWriter(Full(self, mode)), encoding=encoding, newline=newline)
        with mock.patch.object(Path, "open", full):
            self.assertIn("couldn't be written: No space left", str(self.command(str(path))[0]))
        self.assertFalse(path.exists())
        self.assertEqual(self.command(str(path))[0], 0)

    def test_a_place_it_cant_go_is_refused(self):
        inside = store.CODE_ROOT / "my-record.csv"
        for path, said in ((inside, "Pyrite's own folder"), (Path(self.tmp.name) / "no" / "x.csv", "couldn't be written"),
                           (Path(self.tmp.name) / ("x" * 400), "couldn't be written")):
            with self.subTest(path=path):
                code, _, err = self.command(str(path))
                self.assertNotIn(code, (0, None))
                self.assertIn(said, f"{code}{err}")
        self.assertFalse(inside.exists())


class Applications(SavedFile, Sent):
    verb = ("export",)

    def test_only_the_days_chosen(self):
        path = Path(self.tmp.name) / "sent.csv"
        self.assertIn("Saved 2 applications to", self.command(str(path), "--from", "2026-12-01")[1])
        self.assertEqual(path.read_bytes().count(b"\r\n"), 3)
        for argv, said in ((["--from", "12/01/2026"], "YYYY-MM-DD"), (["--from", "2026-12-02", "--to", "2026-12-01"], "after")):
            with self.subTest(argv=argv):
                self.assertIn(said, str(self.command(str(path.with_name("x.csv")), *argv)[0]))
        self.assertFalse(path.with_name("x.csv").exists())


class WorkSearch(SavedFile, Sent):
    verb = ("worksearch", "export")

    def setUp(self):
        super().setUp()
        self.sent("Søren & Müller", "Tester", date.today().isoformat(), "applied")
        self.conn.commit()

    def test_with_no_file_named_its_printed(self):
        code, out, _ = self.command()
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("Week,Date,Activity"))


class Dashboard(Sent, support.OnThePage):
    def setUp(self):
        super().setUp()
        self.root = Path(self.tmp.name)

    def get(self, query):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        try:
            with mock.patch.object(server, "connect", lambda: store.connect(self.root / "t.db")):
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{httpd.server_address[1]}/api/applications.csv{query}", timeout=10) as resp:
                        return resp.status, resp.headers, resp.read()
                except urllib.error.HTTPError as err:
                    with err:
                        return err.code, err.headers, err.read()
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_the_download(self):
        status, headers, body = self.get("?from=2026-12-01&to=")
        self.assertEqual(status, 200)
        self.assertRegex(headers["Content-Disposition"], r'attachment; filename="applications-\d{4}-\d{2}-\d{2}\.csv"')
        self.assertTrue(body.startswith(b"\xef\xbb\xbf"))
        self.assertEqual(body.count(b"\r\n"), 3)
        self.assertEqual(self.get("?from=nonsense")[0], 400)
        self.assertEqual(self.get("?from=2026-12-02&to=2026-12-01")[0], 400)

    def test_the_button_saves_the_days_chosen(self):
        def look(page, dialogs):
            panel = page.locator("section[aria-label='Your applications']")
            panel.locator("input").first.fill("2026-12-01")
            with page.expect_download() as waiting:
                panel.get_by_text("Save as a spreadsheet").click()
            text = Path(waiting.value.path()).read_text(encoding="utf-8-sig")
            panel.locator("input").last.fill("2026-11-01")
            panel.get_by_text("Save as a spreadsheet").click()
            panel.locator(".error", has_text="after").wait_for()
            return text
        with mock.patch.object(server, "connect", lambda *a, **k: store.connect(self.root / "t.db")):
            text = self.on_page(look, "#profile/workspace")
        self.assertIn("Hooli", text)
        self.assertNotIn("Acme", text)

    def test_a_day_typed_in_part_is_refused_and_one_cleared_saves_every_application(self):
        def look(page, dialogs):
            panel = page.locator("section[aria-label='Your applications']")
            box, save, said = panel.locator("input").first, panel.get_by_text("Save as a spreadsheet"), []
            box.focus()
            page.keyboard.type("12")  # The month, with no day or year.
            saved: list[str] = []
            page.on("download", lambda download: saved.append(download.url))
            save.click()
            panel.locator(".error", has_text="Finish the first day").wait_for()
            said.append(panel.locator(".error").inner_text())
            box.focus()
            page.keyboard.press("Backspace")
            page.wait_for_function("(box) => !box.validity.badInput", arg=box.element_handle())
            with page.expect_download() as waiting:
                save.click()
            return said, Path(waiting.value.path()).read_text(encoding="utf-8-sig"), panel.locator(".error").inner_text(), saved
        with mock.patch.object(server, "connect", lambda *a, **k: store.connect(self.root / "t.db")):
            said, text, after, saved = self.on_page(look, "#profile/workspace")
        self.assertEqual((said, after, len(saved)), (["Finish the first day, or clear it."], "", 1))
        self.assertIn("Acme", text)


if __name__ == "__main__":
    unittest.main()
