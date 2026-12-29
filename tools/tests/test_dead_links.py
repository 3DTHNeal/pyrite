"""A posting that's gone: closed by hand without counting as a pass, and by a board check that finds its link dead."""
import io
import json
import sqlite3
import threading
import unittest.mock as mock
import urllib.error
from datetime import timedelta

import support
from support import CFG, Base, Clock, stub_feed

from pyrite import discover, link, net, pagestate, server, sources, store, tracking, words
from test_detail_pane import Browsing

assert support  # imported first, for the throwaway workspace

UNSENT = ("new", "shortlisted", "needs_fix", "ready")
SITE = "https://contoso.wd1.myworkdayjobs.com/en-US/Ext"


def refused(code: int, body: bytes = b"") -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://x.test", code, "No", {}, io.BytesIO(body))  # type: ignore[arg-type]


def said(code: str) -> bytes:
    return json.dumps({"errorCode": code, "httpStatus": 403, "message": "permission denied"}).encode()


def page(url: str) -> net.Response:
    return net.Response(b"<html>A posting</html>", "text/html", "utf-8", mock.Mock(), url)


class WorkdayGone(Base):
    def test_which_answers_mean_a_posting_is_gone(self):
        # Workday answers one an employer took down with a 403 and S22 in its own JSON, and its page then says it doesn't
        # exist. A block or a sign-in wall is a 403 too, with none of that, and says nothing about the posting.
        for name, answer, gone in (
                ("never there", refused(404, said("S21")), True), ("removed", refused(410), True),
                ("taken down", refused(403, said("S22")), True), ("an answer with no posting", {"other": 1}, True),
                ("still up", {"jobPostingInfo": {}}, False),
                ("a block page", refused(403, b"<html>S22 Access denied</html>"), None), ("an empty 403", refused(403), None),
                ("another code", refused(403, said("S99")), None), ("JSON that isn't an object", refused(403, b'["S22"]'), None),
                ("bytes that aren't text", refused(403, b"\xff\xfe\x00"), None),
                ("S22 with another status", refused(500, said("S22")), None), ("sign in", refused(401, said("S22")), None),
                ("busy", refused(429), None), ("a list", ["jobPostingInfo"], None), ("dropped", ConnectionResetError("reset"), None)):
            with self.subTest(name), mock.patch.object(sources, "_request", side_effect=[answer]):
                self.assertIs(sources.is_workday_closed({"tenant": "t", "wd": "wd1", "site": "s"}, "/job/x"), gone)


class LinkAnswer(Base):
    """link.answer, as the original kept by support.py, since no test reaches the web."""

    def ask(self, url, answer):
        with mock.patch.object(net, "fetch", side_effect=[answer]):
            return support.LINK_ANSWER(url)

    def test_only_a_clear_answer_says_a_page_is_gone(self):
        url = "https://jobs.example.com/acme/1"
        for name, answer, found in (
                ("404", refused(404), link.GONE), ("410", refused(410), link.GONE), ("up", page(url), link.UP),
                ("up at the same page with a slash", page(url + "/"), link.UP), ("sent elsewhere", page("https://jobs.example.com/acme"), link.MOVED),
                ("forbidden", refused(403), ""), ("sign in", refused(401), ""), ("busy", refused(429), ""), ("broken", refused(500), ""),
                ("timeout", TimeoutError("slow"), ""), ("no such site", urllib.error.URLError("dns"), ""),
                ("private", net.NotPublic(url), ""), ("not the web", net.NotWeb(url), ""), ("too large", net.TooLarge("big"), "")):
            with self.subTest(name):
                self.assertEqual(self.ask(url, answer), found)

    def test_a_link_that_is_no_link_says_nothing_and_never_raises(self):
        for url in ("", "x", "javascript:alert(1)", "http://", "https://[bad", "https://exa\ud800mple.test/1"):
            with self.subTest(repr(url)), mock.patch("socket.getaddrinfo", side_effect=UnicodeEncodeError("idna", "x", 0, 1, "no")):
                self.assertEqual(support.LINK_ANSWER(url), "")

    def test_a_workday_link_is_asked_of_workday_since_its_page_answers_200_either_way(self):
        for closed, found in ((True, link.GONE), (False, link.UP), (None, "")):
            with mock.patch.object(link, "is_workday_closed", return_value=closed) as asked, mock.patch.object(net, "fetch") as fetched:
                self.assertEqual(support.LINK_ANSWER(f"{SITE}/job/Madison-WI/Engineer_R1"), found)
            asked.assert_called_once_with({"tenant": "contoso", "wd": "wd1", "site": "Ext"}, "/job/Madison-WI/Engineer_R1")
            fetched.assert_not_called()

    def test_a_workday_link_to_its_apply_page_is_asked_about_as_the_posting(self):
        # Workday answers 406 at any address but the posting's own, which would say nothing about it.
        for end in ("/", "/apply", "/apply/applyManually", "?source=x"):
            with self.subTest(end), mock.patch.object(link, "is_workday_closed", return_value=True) as asked:
                support.LINK_ANSWER(f"{SITE}/job/Madison-WI/Engineer_R1{end}")
            self.assertEqual(asked.call_args.args[1], "/job/Madison-WI/Engineer_R1")


class Checked(Base):
    """A board check over one board, with `self.links` standing in for what each link answers. Holds no tests of its own."""

    def setUp(self):
        super().setUp()
        self.clock = Clock(self)
        self.enterContext(mock.patch.dict(sources.FEEDS))
        self.cfg = {**CFG, "watch": {"greenhouse": {"acme": "Acme"}, "lever": {}, "ashby": {}, "workday": {}}}
        self.links, self.asked = {}, []

        def answer(url):
            self.asked.append(url)
            found = self.links.get(url, link.UP)
            return found.pop(0) if isinstance(found, list) else found
        self.enterContext(mock.patch.object(link, "answer", side_effect=answer))

    def listed(self, sid="1", title="Principal Firmware Engineer", desc="firmware embedded c++ python robot hardware"):
        return sources.Posting("greenhouse:acme", sid, "Acme", title, "Madison, WI", "", f"https://x.test/{sid}", desc)

    def other(self, sid="9"):
        return self.listed(sid, title="Staff Embedded Engineer", desc=f"embedded firmware c++ python robot hardware other team {sid}")

    def check(self, *postings, days=0):
        self.clock.advance()
        self.clock.offset += timedelta(days=days)
        stub_feed(None, list(postings))
        self.asked.clear()
        return discover.run(conn=self.conn, cfg=self.cfg)

    def job(self, sid="1"):
        return self.conn.execute("SELECT * FROM jobs WHERE source_id = ?", (sid,)).fetchone()

    def act(self, job_id, **body):
        server.apply_action(self.conn, job_id, body, CFG)
        self.conn.commit()

    def lines(self, job_id):
        return [(row["kind"], row["detail"]) for row in
                self.conn.execute("SELECT kind, detail FROM events WHERE job_id = ? ORDER BY id", (job_id,))]


class DeadLinks(Checked):
    def test_every_job_not_sent_closes_and_one_you_sent_stays_open(self):
        # Added by hand, so no board can say whether it's up: the link is all there is to go by.
        jobs = {status: self.add(source_key="manual", source_id=status, status=status, url=f"https://x.test/{status}", app_folder="",
                                 applied_at=store.now() if status == "applied" else None)
                for status in (*UNSENT, "applied", "passed")}
        self.links = {f"https://x.test/{status}": link.GONE for status in jobs}
        stats = self.check(self.other())
        self.assertEqual({status: store.get_job(self.conn, job)["status"] for status, job in jobs.items()},
                         {**dict.fromkeys(UNSENT, "closed"), "applied": "applied", "passed": "passed"})
        self.assertEqual((stats["links_gone"], stats["closed"]), (4, 0))
        self.assertNotIn("https://x.test/applied", self.asked)
        self.assertNotIn("https://x.test/passed", self.asked)
        row = store.get_job(self.conn, jobs["ready"])
        self.assertTrue(row["posting_closed_at"] and row["closed_out_at"])
        self.assertEqual(self.lines(jobs["ready"])[-1], ("posting_down", tracking.LINK_GONE))

    def test_it_closes_only_when_the_link_says_gone_twice(self):
        self.add(source_key="manual", source_id="m", url="https://x.test/m")
        for answers in ([link.GONE, link.UP], [link.GONE, ""], [""], [link.MOVED]):
            self.links["https://x.test/m"] = answers
            self.assertEqual(self.check(self.other())["links_gone"], 0)
        self.assertEqual(self.job("m")["status"], "new")

    def test_a_job_you_put_back_stays_and_is_not_marked_down_any_more(self):
        # You looked, so your word goes over the link's from then on, and undoing that gives the link its word back.
        for action, status in (("reopen", "shortlisted"), ("tailor_next", "shortlisted")):
            for listed in (True, False):
                with self.subTest(action, listed=listed):
                    sid = f"{action}-{listed}"
                    posting = [self.other(sid)] if listed else []
                    if listed:
                        self.check(self.other(), *posting)
                    else:
                        self.add(source_key="manual", source_id=sid, url=f"https://x.test/{sid}")
                    self.links[f"https://x.test/{sid}"] = link.GONE
                    self.check(self.other(), *posting)
                    job = self.job(sid)["id"]
                    self.assertEqual(self.job(sid)["status"], "closed")
                    self.act(job, action=action)
                    for _ in range(3):
                        self.check(self.other(), *posting, days=3)
                    row = self.job(sid)
                    self.assertEqual((row["status"], row["posting_closed_at"], row["reposts"]), (status, None, 0))
                    # Until the link is up again: then a dead one is news.
                    self.links[row["url"]] = link.UP
                    self.check(self.other(), *posting)
                    self.assertEqual(self.job(sid)["status"], status)
                    self.links[row["url"]] = link.GONE
                    self.check(self.other(), *posting)
                    self.assertEqual(self.job(sid)["status"], "closed")
                    self.conn.execute("DELETE FROM events")
                    self.conn.execute("DELETE FROM listings")
                    self.conn.execute("DELETE FROM jobs")
                    self.links.clear()

    def test_one_its_board_dropped_too_stays_where_you_put_it_back(self):
        self.check(self.listed(), self.other())
        self.links["https://x.test/1"] = link.GONE
        self.check(self.listed(), self.other())
        self.check(self.other())
        self.act(self.job()["id"], action="reopen")
        for _ in range(3):
            self.check(self.other(), days=2)
            self.assertEqual(self.job()["status"], "shortlisted")

    def test_undo_of_reopen_closes_it_again_and_it_still_comes_back_with_its_page(self):
        job = self.add(source_key="manual", source_id="m", url="https://x.test/m")
        self.links["https://x.test/m"] = link.GONE
        self.check(self.other())
        self.act(job, action="reopen")
        self.act(job, action="undo")
        self.assertEqual(self.job("m")["status"], "closed")
        self.assertTrue(self.job("m")["posting_closed_at"])
        self.links["https://x.test/m"] = link.UP
        self.check(self.other())
        self.assertEqual((self.job("m")["status"], self.job("m")["posting_closed_at"]), ("new", None))

    def test_undo_of_reopen_after_a_check_does_not_lose_a_job_its_board_lists(self):
        self.check(self.listed(), self.other())
        job = self.job()["id"]
        self.check(self.other())
        self.act(job, action="reopen")
        self.check(self.listed(), self.other())
        with mock.patch.object(tracking, "_moved_since", return_value=False), mock.patch.object(tracking, "_too_long_ago", return_value=False):
            self.act(job, action="undo")
        self.assertEqual(self.job()["status"], "closed")
        self.check(self.listed(), self.other())
        self.assertEqual(self.job()["status"], "new")

    def test_a_job_changed_while_the_links_are_asked_stays_as_you_have_it(self):
        def sent(job):
            store.set_status(self.conn, job, "applied")

        def edited(job):
            self.conn.execute("UPDATE jobs SET url = 'https://x.test/right' WHERE id = ?", (job,))
        for name, change, status in (("sent", sent, "applied"), ("given another link", edited, "new")):
            with self.subTest(name):
                job = self.add(source_key="manual", source_id=name, url="https://x.test/m")

                def asked(urls, deadline, stop, job=job, change=change):
                    change(job)
                    self.conn.commit()
                    return dict.fromkeys(urls, link.GONE)
                with mock.patch.object(discover, "_ask_links", side_effect=asked):
                    self.check(self.other())
                self.assertEqual(self.job(name)["status"], status)

    def test_one_that_cannot_be_saved_costs_the_others_nothing(self):
        for sid in ("a", "b"):
            self.add(source_key="manual", source_id=sid, url=f"https://x.test/{sid}")
            self.links[f"https://x.test/{sid}"] = link.GONE
        marked = tracking.mark_gone

        def mark(conn, job, by, at=""):
            if job["source_id"] == "a":
                raise sqlite3.OperationalError("database is locked")
            marked(conn, job, by, at)
        with mock.patch.object(tracking, "mark_gone", side_effect=mark):
            self.check(self.other())
        self.assertEqual((self.job("a")["status"], self.job("b")["status"]), ("new", "closed"))

    def test_a_check_of_one_board_asks_no_links(self):
        self.add(source_key="manual", source_id="m", url="https://x.test/m")
        self.links["https://x.test/m"] = link.GONE
        stub_feed(None, [self.other()])
        discover.run(conn=self.conn, cfg=self.cfg, only="greenhouse:acme")
        self.assertEqual((self.asked, self.job("m")["status"]), ([], "new"))

    def test_a_posting_found_in_this_check_is_not_asked_about(self):
        self.check(self.listed())
        self.assertEqual(self.asked, [])

    def test_a_board_that_still_lists_a_dead_link_does_not_bring_it_back_each_morning(self):
        self.check(self.listed(), self.other())
        self.links["https://x.test/1"] = link.GONE
        self.check(self.listed(), self.other())
        self.assertEqual(self.job()["status"], "closed")
        lines = self.lines(self.job()["id"])
        for _ in range(3):
            self.check(self.listed(), self.other(), days=3)
        self.assertEqual((self.job()["status"], self.job()["reposts"]), ("closed", 0))
        self.assertEqual(self.lines(self.job()["id"]), lines)

    def test_a_link_that_works_again_puts_the_job_back_where_it_was(self):
        for status in UNSENT:
            with self.subTest(status):
                job = self.add(source_key="manual", source_id=f"m-{status}", url=f"https://x.test/m-{status}")
                if status != "new":
                    store.set_status(self.conn, job, status)
                self.links[f"https://x.test/m-{status}"] = link.GONE
                self.check(self.other())
                self.assertEqual(self.job(f"m-{status}")["status"], "closed")
                self.links[f"https://x.test/m-{status}"] = link.MOVED  # A closed job's page often leads to the whole board.
                self.check(self.other())
                self.assertEqual(self.job(f"m-{status}")["status"], "closed")
                self.links[f"https://x.test/m-{status}"] = link.UP
                self.check(self.other())
                row = self.job(f"m-{status}")
                self.assertEqual((row["status"], row["posting_closed_at"], row["closed_out_at"]), (status, None, None))

    def test_a_link_the_employer_moved_is_followed_rather_than_closed(self):
        # The careers site moved: every link kept from before is dead, and the board lists the same postings at new ones.
        self.check(self.listed(), self.other())
        moved = self.listed()
        moved.url = "https://careers.x.test/1"
        self.links["https://x.test/1"] = link.GONE
        self.check(moved, self.other())
        self.assertEqual((self.job()["status"], self.job()["url"]), ("new", "https://careers.x.test/1"))
        self.links["https://careers.x.test/1"] = link.GONE
        self.check(moved, self.other())
        self.assertEqual(self.job()["status"], "closed")

    def test_a_site_that_never_answers_is_left_after_a_few(self):
        for n in range(10):
            self.add(source_key="manual", source_id=f"m{n}", url=f"https://slow.test/{n}")
            self.links[f"https://slow.test/{n}"] = ""
        self.add(source_key="manual", source_id="m", url="https://x.test/m")
        self.links["https://x.test/m"] = link.GONE
        self.check(self.other())
        self.assertEqual(sum("slow" in url for url in self.asked), discover.LINK_MISSES)
        self.assertEqual(self.job("m")["status"], "closed")

    def test_a_dead_link_its_board_still_lists_is_back_once_it_leads_anywhere(self):
        self.check(self.listed(), self.other())
        self.links["https://x.test/1"] = link.GONE
        self.check(self.listed(), self.other())
        self.check(self.listed(), self.other(), days=30)
        self.assertEqual((self.job()["status"], self.asked.count("https://x.test/1")), ("closed", 2))
        self.links["https://x.test/1"] = link.MOVED
        self.check(self.listed(), self.other())
        self.assertEqual((self.job()["status"], self.job()["reposts"]), ("new", 0))

    def test_an_empty_feed_does_not_make_the_next_one_news(self):
        self.check(self.listed(), self.other())
        self.links["https://x.test/1"] = link.GONE
        self.check(self.listed(), self.other())
        self.check(days=3)
        self.check(self.listed(), self.other(), days=3)
        self.assertEqual((self.job()["status"], self.job()["reposts"]), ("closed", 0))

    def test_a_site_whose_every_link_is_dead_closes_nothing_and_is_named(self):
        postings = [self.other(str(n)) for n in range(discover.WHOLE_SITE)]
        for at, posting in enumerate(postings):
            posting.title = f"Staff Embedded Engineer {'ABC'[at]}"
        self.check(*postings)
        self.links = {posting.url: link.GONE for posting in postings}
        stats = self.check(*postings)
        self.assertEqual((stats["links_gone"], stats["links_doubted"]), (0, ["Acme"]))
        self.assertIn("Every link asked about at Acme says its page is gone, all at once", words.discover(stats, []))
        self.links[postings[0].url] = link.UP
        stats = self.check(*postings)
        self.assertEqual((stats["links_gone"], stats.get("links_doubted")), (discover.WHOLE_SITE - 1, None))

    def test_a_workday_posting_is_asked_about_unless_its_board_just_answered_for_it(self):
        # Its search goes on listing some that Workday itself says were taken down.
        self.cfg["watch"]["workday"] = {"contoso": {"wd": "wd1", "site": "Ext", "name": "Contoso"}}
        self.cfg["workday"] = {"queries": ["x"]}
        for path in ("/job/M/Listed_R1", "/job/M/Unlisted_R2"):
            self.add(source_key="workday:contoso", source_id=path, url=f"{SITE}{path}")
            store.record_listing(self.conn, self.job(path)["id"], "workday:contoso", path, "", None, store.now(), f"{SITE}{path}", "")
            self.links[f"{SITE}{path}"] = link.GONE
        with mock.patch.object(sources, "workday_search", return_value={"/job/M/Listed_R1": {"title": "x"}}), \
                mock.patch.object(sources, "is_workday_closed", return_value=False), \
                mock.patch.object(sources, "workday_near", return_value=({}, True)):
            self.check(self.other())
            self.assertEqual(set(self.asked) - {"https://x.test/9"}, {f"{SITE}/job/M/Listed_R1"})
            self.assertEqual([self.job(path)["status"] for path in ("/job/M/Listed_R1", "/job/M/Unlisted_R2")], ["closed", "new"])
            self.check(self.other())
            self.assertEqual(self.job("/job/M/Listed_R1")["status"], "closed")

    def test_a_check_that_cannot_ask_still_finishes(self):
        self.add(source_key="manual", source_id="m", url="https://x.test/m")
        with mock.patch.object(link, "answer", side_effect=RuntimeError("odd")):
            stats = self.check(self.other())
        self.assertEqual((stats["links_gone"], self.job("m")["status"]), (0, "new"))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM runs WHERE finished_at IS NULL").fetchone()[0], 0)


class SlowAndBroken(Checked):
    """Sites that are slow, down or half there."""

    def test_time_running_out_never_stops_a_dead_link_from_being_asked_twice(self):
        for n in range(700):
            self.add(source_key="manual", source_id=f"slow{n}", url=f"https://slow.test/{n}", company=f"Slow {n}")
        self.add(source_key="manual", source_id="m", url="https://x.test/m")
        self.links["https://x.test/m"] = link.GONE
        ticks = {"at": 0.0}
        answer, begun = link.answer, threading.Event()

        def slow(url):
            if "slow" in url:
                begun.wait(30)  # Two sites are asked side by side, so ten minutes never go by on one before the other's first.
                ticks["at"] += 1
            else:
                begun.set()
            return answer(url)
        with mock.patch.object(link, "answer", side_effect=slow), mock.patch.object(net, "clock", side_effect=lambda: ticks["at"]):
            for _ in range(4):
                ticks["at"] = 0
                begun.clear()
                self.check(self.other())
        self.assertEqual(self.job("m")["status"], "closed")

    def test_links_that_never_answer_do_not_hide_the_ones_after_them_for_good(self):
        for n in range(3):
            self.add(source_key="manual", source_id=f"m{n}", url=f"https://x.test/m{n}")
            self.links[f"https://x.test/m{n}"] = ""
        self.add(source_key="manual", source_id="last", url="https://x.test/last")
        self.links["https://x.test/last"] = link.GONE
        for _ in range(12):
            self.check(self.other())
        self.assertEqual(self.job("last")["status"], "closed")

    def test_a_site_that_is_down_with_its_board_closes_nothing(self):
        postings = [sources.Posting("greenhouse:acme", str(n), "Acme", f"Staff Embedded Engineer {'ABC'[n]}", "Madison, WI", "", f"https://x.test/{n}",
                                    f"embedded firmware c++ python robot hardware other team {n}") for n in range(3)]
        self.check(*postings)
        self.links = {posting.url: link.GONE for posting in postings}
        self.assertEqual((self.check()["links_gone"], self.job("0")["status"]), (0, "new"))

    def test_dead_links_on_a_board_that_stays_empty_are_believed_in_time(self):
        postings = [self.other(str(n)) for n in range(3)]
        for at, posting in enumerate(postings):
            posting.title = f"Staff Embedded Engineer {'ABC'[at]}"
        self.check(*postings)
        self.links = {posting.url: link.GONE for posting in postings}
        self.check(days=3)
        self.assertEqual(self.job("0")["status"], "new")
        self.check(days=15)
        self.assertEqual([self.job(str(n))["status"] for n in range(3)], ["closed"] * 3)

    def test_two_other_dead_pages_do_not_stand_for_the_whole_board_for_good(self):
        others = [sources.Posting("greenhouse:acme", f"7{n}", "Acme", "Barista", "Madison, WI", "", f"https://x.test/7{n}", "coffee") for n in range(8)]
        self.links = {"https://x.test/1": link.GONE, "https://x.test/70": link.GONE, "https://x.test/71": link.GONE}
        for _ in range(12):
            self.check(self.listed(), *others)
        self.assertEqual(self.job()["status"], "closed")

    def test_another_posting_on_the_board_tells_a_dead_page_from_a_dead_site(self):
        self.check(self.listed())
        other = sources.Posting("greenhouse:acme", "77", "Acme", "Barista", "Madison, WI", "", "https://x.test/77", "coffee")
        self.links = {"https://x.test/1": link.GONE, "https://x.test/77": link.GONE}
        stats = self.check(self.listed(), other)
        self.assertEqual((stats["links_gone"], stats["links_doubted"], self.job()["status"]), (0, ["Acme"], "new"))
        self.links["https://x.test/77"] = link.UP
        self.assertEqual((self.check(self.listed(), other)["links_gone"], self.job()["status"]), (1, "closed"))


class ElsewhereToo(Checked):
    """A job listed in more than one place closes only when none of them is up."""

    def setUp(self):
        super().setUp()
        self.cfg["watch"]["greenhouse"]["beta"] = "Acme"
        self.beta = []

    def check(self, *postings, days=0):
        self.clock.advance()
        self.clock.offset += timedelta(days=days)
        self.asked.clear()
        boards = {"acme": list(postings), "beta": list(self.beta)}
        with mock.patch.dict(sources.FEEDS, {"greenhouse": lambda ident, company, *_: boards[ident]}):
            return discover.run(conn=self.conn, cfg=self.cfg)

    def there(self, sid="b1"):
        return sources.Posting("greenhouse:beta", sid, "Acme", "Principal Firmware Engineer", "Madison, WI", "", f"https://beta.test/{sid}",
                               "firmware embedded c++ python robot hardware")

    def one(self):
        rows = self.conn.execute("SELECT * FROM jobs WHERE title LIKE 'Principal%'").fetchall()
        self.assertEqual(len(rows), 1)
        return rows[0]

    def both(self, status="ready"):
        self.beta = [self.there(), self.other("b9")]
        self.check(self.listed(), self.other())
        store.set_status(self.conn, self.one()["id"], status)
        self.conn.commit()

    def test_it_follows_a_listing_that_is_still_up(self):
        self.both()
        dead, up = self.one()["url"], ({"https://x.test/1", "https://beta.test/b1"} - {self.one()["url"]}).pop()
        self.links[dead] = link.GONE
        stats = self.check(self.listed(), self.other())
        self.assertEqual((self.one()["status"], self.one()["url"], stats["links_gone"], stats["drafts_closed"]), ("ready", up, 0, []))
        self.check(self.listed(), self.other())
        self.assertEqual((self.one()["status"], self.one()["url"]), ("ready", up))

    def test_it_closes_when_every_listing_has_a_dead_link(self):
        self.both()
        self.links = {"https://x.test/1": link.GONE, "https://beta.test/b1": link.GONE}
        stats = self.check(self.listed(), self.other())
        self.assertEqual((self.one()["status"], stats["links_gone"]), ("closed", 1))

    def test_one_you_said_is_gone_comes_back_where_it_is_still_up(self):
        self.both("shortlisted")
        dead = self.one()["url"]
        self.act(self.one()["id"], action="posting_gone")
        self.links[dead] = link.GONE
        self.check(self.listed(), self.other(), days=3)
        self.assertEqual((self.one()["status"], self.one()["reposts"]), ("shortlisted", 0))
        self.assertNotEqual(self.one()["url"], dead)

    def test_a_listing_on_a_board_no_longer_watched_is_asked_about_too(self):
        self.both()
        job, dead = self.one()["id"], self.one()["url"]
        up = ({"https://x.test/1", "https://beta.test/b1"} - {dead}).pop()
        watched = "beta" if "beta" in dead else "acme"
        self.cfg["watch"]["greenhouse"] = {watched: "Acme"}
        self.links[dead] = link.GONE
        for _ in range(3):
            self.check(self.listed(), self.other(), days=1)
            self.assertEqual((self.one()["id"], self.one()["status"], self.one()["url"]), (job, "ready", up))
        self.links[up] = link.GONE
        self.check(self.listed(), self.other(), days=1)
        self.assertEqual(self.one()["status"], "closed")
        self.links[up] = link.UP
        self.check(self.listed(), self.other(), days=1)
        self.assertEqual(self.one()["status"], "ready")

    def test_one_you_added_is_matched_to_a_board_that_lists_it_after_its_own_link_died(self):
        self.cfg["watch"]["greenhouse"].pop("beta")
        self.check(self.listed(), self.other())
        for table in ("events", "listings", "jobs"):
            self.conn.execute(f"DELETE FROM {table}")
        job = self.add(source_key="manual", source_id="m", title="Principal Firmware Engineer", location="Madison, WI", url="https://agg.test/m",
                       description="firmware embedded c++ python robot hardware")
        store.set_status(self.conn, job, "ready")
        self.conn.commit()
        self.links["https://agg.test/m"] = link.GONE
        self.check(self.other())
        self.assertEqual(self.one()["status"], "closed")
        self.check(self.listed(), self.other())
        self.assertEqual((self.one()["id"], self.one()["status"], self.one()["url"]), (job, "ready", "https://x.test/1"))

    def test_a_job_you_put_back_stays_with_another_listing_down(self):
        self.both("shortlisted")
        job, dead = self.one()["id"], self.one()["url"]
        self.cfg["watch"]["greenhouse"] = {"acme" if "beta" in dead else "beta": "Acme"}
        self.links = {"https://x.test/1": link.GONE, "https://beta.test/b1": link.GONE}
        self.beta = [self.other("b9")]
        self.check(self.other())
        self.assertEqual(self.one()["status"], "closed")
        self.act(job, action="reopen")
        for _ in range(3):
            self.check(self.other(), days=2)
            self.assertEqual((self.one()["status"], self.one()["posting_closed_at"]), ("shortlisted", None))

    def test_saying_both_its_listings_are_gone_settles_it_while_both_pages_still_answer(self):
        self.both()
        job = self.one()["id"]
        self.act(job, action="posting_gone")
        self.check(self.listed(), self.other())
        self.assertEqual(self.one()["status"], "ready")
        self.act(job, action="posting_gone")
        lines = self.lines(job)
        for _ in range(3):
            stats = self.check(self.listed(), self.other())
            self.assertEqual((self.one()["status"], stats["closed"], stats["links_gone"], self.lines(job)), ("closed", 0, 0, lines))

    def test_a_link_back_up_on_a_board_no_longer_watched_brings_the_job_back_in_one_check(self):
        self.both()
        job = self.one()["id"]
        self.cfg["watch"]["greenhouse"] = {"acme": "Acme"}
        self.conn.execute("UPDATE jobs SET source_key = 'greenhouse:acme', source_id = '1', url = 'https://x.test/1' WHERE id = ?", (job,))
        self.links["https://beta.test/b1"] = link.GONE
        self.conn.execute("UPDATE listings SET gone_by = 'link', closed_at = ? WHERE source_key = 'greenhouse:beta' AND source_id = 'b1'", (store.now(),))
        self.conn.commit()
        self.check(self.other())
        self.assertEqual(self.one()["status"], "closed")
        self.links["https://beta.test/b1"] = link.UP
        stats = self.check(self.other(), days=1)
        self.assertEqual((self.one()["status"], self.one()["url"], stats["closed"], stats["links_gone"]), ("ready", "https://beta.test/b1", 0, 0))

    def test_another_opening_under_an_old_title_is_a_job_of_its_own(self):
        self.cfg["watch"]["greenhouse"].pop("beta")
        self.check(self.other())
        old = self.add(source_key="manual", source_id="m", title="Principal Firmware Engineer", location="Madison, WI", url="https://agg.test/m",
                       description="firmware for pumps and valves, written in assembly on a night shift", status="ready")
        self.links["https://agg.test/m"] = link.GONE
        self.check(self.other())
        self.check(self.listed(), self.other(), days=400)
        rows = self.conn.execute("SELECT id, status FROM jobs WHERE title LIKE 'Principal%' ORDER BY id").fetchall()
        self.assertEqual([row["status"] for row in rows], ["closed", "new"])
        self.assertEqual(rows[0]["id"], old)

    def test_one_put_back_and_then_found_on_a_board_goes_by_the_board(self):
        for status in ("shortlisted", "applied"):
            with self.subTest(status):
                for table in ("events", "listings", "jobs"):
                    self.conn.execute(f"DELETE FROM {table}")
                self.cfg["watch"]["greenhouse"].pop("beta", None)
                self.check(self.other())
                job = self.add(source_key="manual", source_id="m", title="Principal Firmware Engineer", location="Madison, WI",
                               url="https://agg.test/m", description="firmware embedded c++ python robot hardware")
                self.links["https://agg.test/m"] = link.GONE
                self.check(self.other())
                self.act(job, action="reopen")
                self.check(self.listed(), self.other())
                store.set_status(self.conn, job, status)
                self.conn.commit()
                self.check(self.other(), days=1)
                self.assertTrue(self.one()["posting_closed_at"])
                self.assertEqual(self.one()["status"], "applied" if status == "applied" else "closed")

    def test_a_job_closed_for_its_page_is_back_when_its_employer_moves_boards(self):
        self.cfg["watch"]["greenhouse"].pop("beta")
        self.check(self.listed(), self.other())
        self.links["https://x.test/1"] = link.GONE
        self.check(self.listed(), self.other())
        self.assertEqual(self.one()["status"], "closed")
        self.cfg["watch"]["greenhouse"]["beta"] = "Acme"
        self.beta = [self.there(), self.other("b9")]
        self.check(self.listed(), self.other())
        self.assertEqual((self.one()["status"], self.one()["url"]), ("new", "https://beta.test/b1"))


class ReadyDrafts(Checked):
    def ready(self):
        self.check(self.listed(), self.other())
        job = self.job()["id"]
        store.set_status(self.conn, job, "ready")
        self.conn.commit()
        return job

    def test_a_ready_draft_the_board_dropped_closes_is_named_and_comes_back_ready(self):
        job = self.ready()
        stats = self.check(self.other())
        self.assertEqual((self.job()["status"], stats["closed"]), ("closed", 1))
        self.assertIn(f"Closed with a draft ready, since the posting is gone: #{job} Acme, Principal Firmware Engineer.", words.discover(stats, []))
        self.check(self.listed(), self.other())
        self.assertEqual((self.job()["status"], self.job()["posting_closed_at"]), ("ready", None))

    def test_to_do_names_a_ready_draft_that_closed_for_a_few_days(self):
        job = self.ready()
        self.check(self.other())
        drafts = [order for order in server.build_state(self.conn, CFG)["orders"] if order["kind"] == "Draft closed"]
        self.assertEqual([(order["job_id"], order["own"]) for order in drafts], [(job, "Its posting is gone.")])
        self.assertIn("Draft closed", pagestate.INBOX_CAUSES)
        self.conn.execute("UPDATE jobs SET closed_out_at = '2020-01-01T00:00:00+00:00' WHERE id = ?", (job,))
        self.assertNotIn("Draft closed", [order["kind"] for order in server.build_state(self.conn, CFG)["orders"]])

    def test_a_draft_whose_check_failed_while_it_was_closed_comes_back_blocked(self):
        job = self.ready()
        self.check(self.other())
        self.conn.execute("UPDATE jobs SET check_result = ? WHERE id = ?", (json.dumps({"ok": False, "errors": ["x"]}), job))
        self.conn.commit()
        self.check(self.listed(), self.other())
        self.assertEqual(self.job()["status"], "needs_fix")

    def test_one_left_ready_by_an_older_version_closes_and_one_you_reopened_does_not(self):
        job = self.ready()
        self.conn.execute("UPDATE jobs SET posting_closed_at = ? WHERE id = ?", (store.now(), job))
        store.log_event(self.conn, job, "posting_down", "No longer listed on the company's site")
        self.conn.commit()
        self.check(self.other())
        self.assertEqual(self.job()["status"], "closed")
        self.clock.advance()
        store.set_status(self.conn, job, "ready", "Reopened")
        self.conn.commit()
        self.check(self.other())
        self.assertEqual(self.job()["status"], "ready")


class SaidGone(Checked):
    """The dashboard's Posting is gone."""

    def test_it_closes_without_a_pass_and_undo_puts_it_back_as_it_was(self):
        for status in UNSENT:
            with self.subTest(status):
                job = self.add(source_id=f"s-{status}", status=status, next_action="Ask Sam", next_action_date="2030-01-02")
                discover.score_returned(self.conn, job, CFG)  # As its board's check had it, since one back in Prospects is scored again.
                before = dict(store.get_job(self.conn, job))
                self.act(job, action="posting_gone", note="404")
                row = store.get_job(self.conn, job)
                self.assertEqual(row["status"], "closed")
                self.assertTrue(row["posting_closed_at"] and row["closed_out_at"])
                self.assertEqual(self.lines(job), [("closed", f"{tracking.SAID_GONE} 404")])
                self.assertEqual(server.build_state(self.conn, CFG)["closed"], [{"label": "posting closed", "count": 1}])
                self.act(job, action="undo")
                self.assertEqual({**dict(store.get_job(self.conn, job)), "undo": None}, {**before, "undo": None})
                self.assertEqual([kind for kind, _ in self.lines(job)], ["undone"])
                self.conn.execute("DELETE FROM events")
                self.conn.execute("DELETE FROM jobs")

    def test_undo_of_another_button_leaves_a_posting_that_came_down_since_marked(self):
        job = self.add()
        self.act(job, action="status", status="passed")
        self.conn.execute("UPDATE jobs SET posting_closed_at = ? WHERE id = ?", (store.now(), job))
        self.act(job, action="undo")
        self.assertTrue(store.get_job(self.conn, job)["posting_closed_at"])

    def test_it_is_refused_for_a_job_you_sent_or_closed_and_a_second_press_changes_nothing(self):
        for status, sent in (("applied", True), ("interviewing", True), ("passed", False), ("closed", False)):
            job = self.add(source_id=status, status=status, applied_at=store.now() if sent else None)
            with self.subTest(status), self.assertRaises(ValueError):
                self.act(job, action="posting_gone")
            self.assertEqual((store.get_job(self.conn, job)["status"], self.lines(job)), (status, []))
        job = self.add(source_id="twice")
        self.act(job, action="posting_gone")
        lines = self.lines(job)
        self.act(job, action="posting_gone")
        self.assertEqual(self.lines(job), lines)

    def test_it_stays_closed_while_the_board_still_lists_it(self):
        self.check(self.listed(), self.other())
        self.act(self.job()["id"], action="posting_gone")
        for _ in range(3):
            self.check(self.listed(), self.other(), days=3)
        self.assertEqual((self.job()["status"], self.job()["reposts"]), ("closed", 0))

    def test_a_pass_after_it_came_back_can_still_be_undone(self):
        self.check(self.listed(), self.other())
        job = self.job()["id"]
        self.act(job, action="posting_gone")
        self.check(self.other())
        self.check(self.listed(), self.other())
        self.act(job, action="status", status="passed")
        self.act(job, action="unpass")
        self.assertEqual(self.job()["status"], "new")

    def test_one_missing_from_a_single_check_is_not_back(self):
        self.check(self.listed(), self.other())
        job = self.job()["id"]
        self.act(job, action="posting_gone")
        self.check(self.listed(), self.other(), days=5)
        lines = self.lines(job)
        self.check(self.other(), days=1)
        self.check(self.listed(), self.other(), days=1)
        self.assertEqual((self.job()["status"], self.job()["reposts"], self.lines(job)), ("closed", 0, lines))

    def test_undo_after_a_check_found_the_link_dead_too_leaves_nothing_behind(self):
        job = self.add(source_key="manual", source_id="m", url="https://x.test/m")
        self.act(job, action="posting_gone")
        self.links["https://x.test/m"] = link.GONE
        self.check(self.other())
        self.act(job, action="undo")
        self.links["https://x.test/m"] = link.UP
        self.check(self.other())
        self.assertEqual((self.job("m")["status"], self.job("m")["posting_closed_at"]), ("new", None))

    def test_undo_leaves_nothing_behind_on_a_job_you_added(self):
        job = self.add(source_key="manual", source_id="m", url="https://x.test/m")
        self.act(job, action="posting_gone")
        self.act(job, action="undo")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM listings").fetchone()[0], 0)

    def test_it_comes_back_once_the_board_drops_it_and_lists_it_again(self):
        self.check(self.listed(), self.other())
        job = self.job()["id"]
        store.set_status(self.conn, job, "shortlisted")
        self.act(job, action="posting_gone")
        self.check(self.listed(), self.other())
        self.check(self.other(), days=3)
        self.assertEqual(self.job()["status"], "closed")
        self.check(self.listed(), self.other(), days=3)
        self.assertEqual((self.job()["status"], self.job()["posting_closed_at"], self.job()["reposts"]), ("shortlisted", None, 1))

    def test_it_comes_back_under_a_new_listing_even_while_the_dead_one_is_still_listed(self):
        self.check(self.listed(), self.other())
        job = self.job()["id"]
        self.act(job, action="posting_gone")
        self.check(self.listed(), self.listed("2"), self.other())
        row = store.get_job(self.conn, job)
        self.assertEqual((row["status"], row["source_id"], row["url"], row["reposts"]), ("new", "2", "https://x.test/2", 1))

    def test_a_pass_and_a_job_you_closed_yourself_still_stay_closed_when_posted_again(self):
        for status in ("passed", "closed"):
            with self.subTest(status):
                self.check(self.listed(), self.other())
                store.set_status(self.conn, self.job()["id"], status, "Not for me")
                self.conn.commit()
                self.check(self.other(), days=3)
                self.check(self.listed(), self.other(), days=3)
                self.assertEqual(self.job()["status"], status)
                for table in ("events", "listings", "jobs"):
                    self.conn.execute(f"DELETE FROM {table}")


class OnThePage(Browsing):
    """The button on the dashboard, beside the link that shows the posting is gone."""

    GONE = "button:text-is('Posting is gone')"

    def test_the_panel_closes_it_with_the_note_typed_and_undo_puts_it_back(self):
        job = self.job_at("ready")

        def look(browser, base):
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"{base}/#job-{job}")
            page.wait_for_selector("#drawer:not([hidden]) .job-number")
            page.fill("#drawer .job-actions input", "404 on their site")
            page.click(f"#drawer {self.GONE}")
            closed = self.until(page, [job], "closed")
            note = self.conn.execute("SELECT detail FROM events WHERE job_id = ? AND kind = 'closed'", (job,)).fetchone()[0]
            page.wait_for_selector("#toast:has-text(\"It isn't counted as a pass.\")")
            page.click("#toast button:text-is('Undo')")
            return closed, note, self.until(page, [job], "ready")

        self.assertEqual(self.browse(look), (["closed"], f"{tracking.SAID_GONE} 404 on their site", ["ready"]))

    def test_it_is_offered_only_on_a_job_you_have_not_sent(self):
        jobs = {status: self.job_at(status) for status in ("new", "needs_fix", "ready", "applied", "interviewing", "passed")}

        def look(browser, base):
            shown = {}
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            for status, job in jobs.items():
                page.goto(f"{base}/#job-{job}")
                page.wait_for_function("(id) => document.querySelector('#drawer .job-number')?.textContent === `Job ${id}`", arg=job)
                shown[status] = page.locator(f"#drawer {self.GONE}").count()
            return shown

        self.assertEqual(self.browse(look), {"new": 1, "needs_fix": 1, "ready": 1, "applied": 0, "interviewing": 0, "passed": 0})

    def test_it_says_a_job_you_added_waits_for_you_to_reopen_it(self):
        # No board lists it, so nothing says its posting is back while its link never went down (#922).
        jobs = {"found": self.job_at("new"), "added": self.job_at("shortlisted")}
        self.conn.execute("UPDATE jobs SET source_key = 'manual' WHERE id = ?", (jobs["added"],))
        self.conn.commit()

        def look(browser, base):
            said = {}
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            for name, job in jobs.items():
                page.goto(f"{base}/#job-{job}")
                page.wait_for_function("(id) => document.querySelector('#drawer .job-number')?.textContent === `Job ${id}`", arg=job)
                title = page.locator(f"#drawer {self.GONE}").get_attribute("title")
                said[name] = "comes back if the posting does" in title, "Reopen" in title
            return said

        self.assertEqual(self.browse(look), {"found": (True, False), "added": (False, True)})

    def test_the_ready_desk_has_it_beside_open_posting(self):
        def look(browser, base):
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"{base}/#pipeline/ready")
            page.wait_for_selector(f"#stage-page {self.GONE}")
            before = self.conn.execute("SELECT COUNT(*) FROM jobs WHERE status = 'ready'").fetchone()[0]
            page.locator(f"#stage-page {self.GONE}").first.click()
            page.wait_for_selector("#toast:has-text(\"It isn't counted as a pass.\")")
            return before - self.conn.execute("SELECT COUNT(*) FROM jobs WHERE status = 'ready'").fetchone()[0]

        self.assertEqual(self.browse(look), 1)
