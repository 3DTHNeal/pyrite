"""A board edits its posting (#764): what a job you haven't sent takes from it, what it costs to see, and what a draft written
before it says."""
import dataclasses
import json
import shutil
import unittest
from datetime import date, timedelta
from unittest import mock

from support import BY_TITLE as CFG
from support import LETTER, OnThePage, settled

from pyrite import checks, discover, keepdraft, pipeline, refresh, score, server, sources, store, tracking, words
from test_coming_back import FAR, HOME, REMOTE, SETTINGS, TEXT, TITLE, Boards
from test_keepdraft import BAD, GOOD, Stopping
from test_posting_covered import ASKS, SILENT, SKILL

PAID = f"{TEXT}. You will write drivers. The salary range is $120,000 to $140,000 a year."
RAISED = PAID.replace("$120,000 to $140,000", "$130,000 to $150,000")


class Edits(Boards):
    """A job found on a board that then edits its posting. Holds no tests of its own."""
    KEYS = {"oracle": "acme.fa.us2/CX_1"}

    def found(self, status="new", text=PAID, **kw):
        self.check(self.posting(text=text, **kw))
        if status != "new":
            store.set_status(self.conn, 1, status)
            self.conn.commit()
        return dict(self.job())

    def posting(self, *args, text=TEXT, comp=None, workplace="", **kw):
        made = super().posting(*args, text=text, **kw)
        return dataclasses.replace(made, comp=sources.find_comp(text, made.title) if comp is None else comp, workplace=workplace)

    def changes(self, had):
        return {name for name in had if self.job()[name] != had[name]} - {"last_seen"}

    def light(self, *listed, reads=None, answer=None, board="greenhouse"):
        """A check of a board that lists without the text, which `reads` gives by id, and the ids it was asked for."""
        texts = {posting.source_id: posting for posting in reads or listed}
        with mock.patch.object(sources, f"{board}_detail", side_effect=answer or (lambda ident, company, sid: texts[sid])) as detail:
            self.check(*(dataclasses.replace(each, description="", comp="") for each in listed), board=board,
                       cfg={**SETTINGS, "watch": {board: {self.KEYS.get(board, "acme"): "Acme"}}})
        return [call.args[2] for call in detail.call_args_list]


class OnABoardThatSendsTheText(Edits):
    def test_pay_reaches_the_job_and_its_timeline(self):
        self.found()
        self.check(self.posting(text=RAISED))
        self.assertIn("130,000", self.job()["comp"])
        self.assertEqual(self.job()["description"], RAISED)
        self.assertEqual(self.said("posting_changed"), [f"Pay is now {self.job()['comp']}"])
        self.assertEqual(words.EVENT_NAMES["posting_changed"], "The posting changed")
        self.check(self.posting(text=RAISED))
        self.assertEqual(len(self.said("posting_changed")), 1)

    def test_every_status_before_sending_takes_it(self):
        for status in ("shortlisted", "needs_fix", "ready"):
            with self.subTest(status):
                self.conn.executescript("DELETE FROM events; DELETE FROM listings; DELETE FROM jobs; DELETE FROM source_status")
                self.found(status)
                self.check(self.posting(text=RAISED, title=f"Staff {TITLE}"))
                self.assertEqual((self.job()["status"], self.job()["title"], self.job()["description"]), (status, f"Staff {TITLE}", RAISED))
                self.assertEqual(self.said("posting_changed"), [f"Title is now Staff {TITLE}; pay is now {self.job()['comp']}"])

    def test_a_job_you_sent_is_left_alone(self):
        had = self.found("applied")
        self.check(self.posting(text=RAISED, title="Another", location=FAR))
        self.assertEqual((self.changes(had), self.said("posting_changed")), (set(), []))

    def test_spaces_and_marks_alone_are_no_change(self):
        had = self.found()
        self.check(self.posting(text=PAID.replace(". ", ".\n\n  • ").replace(" ", "  "), title=TITLE.replace(" ", "  ")))
        self.assertEqual((self.changes(had), self.said("posting_changed")), (set(), []))

    def test_a_table_an_older_version_ran_together_is_read_again_and_is_no_news(self):
        # The print kept of the text goes with the reading it was of, so the update that keeps one finds none.
        table = "<table><tr><td>Level</td><td>3</td><td>$120,000 - $150,000</td></tr><tr><td>Languages</td><td>Python</td></tr></table>"
        now_ = sources.html_to_text(table)
        for status, folder, text in (("new", None, now_), ("ready", "applications/2026-11-acme", "Level3$120,000 - $150,000\n\nLanguagesPython")):
            with self.subTest(status):
                self.conn.executescript("DELETE FROM events; DELETE FROM listings; DELETE FROM jobs; DELETE FROM source_status")
                self.found(text="Level3$120,000 - $150,000\n\nLanguagesPython", comp="")
                self.conn.execute("UPDATE jobs SET status = ?, app_folder = ?", (status, folder))
                self.conn.execute("UPDATE listings SET listed_text = NULL")
                self.conn.commit()
                self.check(self.posting(text=now_))
                self.assertEqual((self.job()["description"], self.said("posting_changed")), (text, []))
        self.assertEqual(sources.find_comp(now_), "$120,000 - $150,000")

    def test_a_country_an_older_version_left_out_is_no_news(self):
        self.found(location="Remote", workplace="remote")
        self.check(self.posting(text=PAID, location=score.with_country("Remote", "India"), workplace="remote"))
        self.assertEqual((score.split_country(self.job()["location"]), self.job()["left_out"], self.said("posting_changed")), (("Remote", "India"), None, []))

    def test_pay_that_only_pyrite_reads_otherwise_is_no_news(self):
        self.found()
        self.conn.execute("UPDATE jobs SET comp = 'as an older version read it'")
        self.check(self.posting(text=PAID))
        self.assertEqual(self.said("posting_changed"), [])

    def test_pay_the_board_gives_apart_from_the_text(self):
        self.found(text=TEXT, comp="$100,000 to $120,000")
        self.check(self.posting(text=TEXT, comp="$110,000 to $130,000"))
        self.assertEqual((self.job()["comp"], self.said("posting_changed")), ("$110,000 to $130,000", ["Pay is now $110,000 to $130,000"]))

    def test_a_text_reworded_beside_its_pay_is_said_too(self):
        self.found()
        self.check(self.posting(text=RAISED.replace("drivers", "bootloaders")))
        self.assertEqual(self.said("posting_changed"), [f"Pay is now {self.job()['comp']}; its text was edited"])

    def test_it_is_scored_again(self):
        had = self.found(text="Firmware work.")
        self.check(self.posting(text=PAID))
        self.assertGreater(self.job()["score"], had["score"])
        self.assertEqual(self.job()["dedupe_key"], discover.dedupe_key(TITLE, PAID))

    def test_one_that_no_longer_passes_is_left_out_unless_you_acted_on_it(self):
        self.found()
        self.check(self.posting(text=PAID, location=FAR))
        self.assertEqual((self.job()["status"], self.job()["left_out"], self.said("posting_changed")), ("passed", "location", [f"Place is now {FAR}"]))
        # And comes back once the board has it near you again.
        self.check(self.posting(text=PAID))
        self.assertEqual((self.job()["status"], self.job()["left_out"]), ("new", None))
        self.conn.execute("UPDATE jobs SET notes = 'Ask Jordan Ellis'")
        self.conn.commit()
        self.check(self.posting(text=PAID, location=FAR))
        self.assertEqual((self.job()["status"], self.job()["left_out"], self.job()["location"]), ("new", None, FAR))

    def test_a_hybrid_that_becomes_remote(self):
        self.found(location=HOME, workplace="hybrid")
        self.check(self.posting(text=PAID, location=REMOTE, workplace="remote"))
        self.assertEqual((self.job()["workplace"], self.job()["location_kind"]), ("remote", "remote"))
        self.assertEqual(self.said("posting_changed"), [f"Place is now {REMOTE}"])
        self.assertEqual(self.conn.execute("SELECT location, workplace FROM listings").fetchone()[:], (REMOTE, "remote"))

    def test_a_workplace_an_older_version_kept_in_the_boards_words_is_no_change(self):
        self.found(location=REMOTE, workplace="remote")
        self.conn.execute("UPDATE listings SET workplace = 'Fully Remote'")
        self.conn.commit()
        self.check(self.posting(text=PAID, location=REMOTE, workplace="remote"))
        self.assertEqual(self.said("posting_changed"), [])

    def test_an_edit_made_before_an_older_version_kept_the_list_shows_too(self):
        self.found()
        self.conn.execute("UPDATE listings SET " + ", ".join(f"{name} = NULL" for name, _ in store.CHOICES_AND_LISTINGS["listings"]))
        self.conn.commit()
        # Only how an older version read it, as far as anyone knows, so nothing is said of the wording.
        self.check(self.posting(text=RAISED.replace("drivers", "bootloaders")))
        self.assertEqual((self.said("posting_changed"), "bootloaders" in self.job()["description"]), ([f"Pay is now {self.job()['comp']}"], True))

    def test_a_text_the_board_failed_to_send_takes_nothing(self):
        had = self.found()
        self.check(self.posting(text=""))
        self.assertEqual((self.changes(had), self.said("posting_changed")), (set(), []))

    def test_what_you_wrote_in_stays(self):
        self.found(text=TEXT)
        tracking.edit(self.conn, 1, {"comp": "$1 a year"}, CFG)
        self.check(self.posting(text=PAID))
        self.assertEqual((self.job()["comp"], self.job()["description"]), ("$1 a year", PAID))

    def test_a_job_you_added_keeps_your_words_and_the_board_its_own(self):
        job = self.add(source_key="manual", source_id="mine", company="Acme", title=TITLE, location=HOME, description=f"My own words. {PAID}",
                       url="https://lever.test/1")
        self.conn.commit()
        self.check(self.posting(text=PAID))
        self.assertEqual(self.job(job)["source_key"], "lever:acme")
        closes = date.today() + timedelta(days=30)
        self.check(self.posting(text=f"{RAISED} Applications close on {closes:%B} {closes.day}, {closes.year}.", title=f"Staff {TITLE}"))
        now = self.job(job)
        self.assertTrue(now["description"].startswith("My own words"))
        self.assertIn("130,000", now["board_text"])
        self.assertEqual(now["board_closes_on"], closes.isoformat())
        self.assertEqual(len(self.said("posting_changed", job)), 1)

    def test_a_deadline_the_board_says_it_extended_keeps_the_job(self):
        # The new text names both dates, and the old one was read, so the job was passed on, or never stored.
        spelled = lambda day: f"{day:%B} {day.day}, {day.year}"
        old, new = date.today() + timedelta(days=2), date.today() + timedelta(days=30)
        self.found(text=f"{PAID} Application deadline: {spelled(old)}.")
        self.check(self.posting(text=f"{PAID} Application deadline extended from {spelled(old)} to {spelled(new)}."))
        self.assertEqual(self.said("closing_moved"), [f"The board moved it from {old:%b} {old.day} to {new:%b} {new.day}"])
        discover.settle_expired(self.conn, old + timedelta(days=1), SETTINGS)
        self.assertEqual(self.job()["status"], "new")
        gone = date.today() - timedelta(days=7)
        self.check(self.posting(text=f"{PAID} You will also write tests. Application deadline: {spelled(gone)} (extended to {spelled(new)}).",
                                title=f"Lead {TITLE}", sid="2"), self.posting(text=f"{PAID} Application deadline extended from {spelled(old)} to {spelled(new)}."))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 2)

    def test_a_day_put_off_and_put_off_again_keeps_the_job(self):
        # Its notes held the first day, which had gone by, and nothing said that the board had taken it off.
        spelled = lambda days: (lambda day: f"{day:%B} {day.day}, {day.year}")(date.today() + timedelta(days=days))
        put_off = f"{PAID} Application deadline: {spelled(-4)}. We'll take applications until {spelled(9)}."
        folder = store.ROOT / "applications" / "put-off"
        folder.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, folder)
        (folder / "notes.md").write_text(f"# Notes\n\n**Deadline:** {date.today() - timedelta(days=4)}\n", encoding="utf-8")
        self.found(text=put_off, status="shortlisted")
        self.conn.execute("UPDATE jobs SET app_folder = 'applications/put-off'")
        self.conn.commit()
        first = date.today() - timedelta(days=4)
        for text in (f"We'll take applications until {spelled(33)}.", "Applications are read on a rolling basis."):
            with self.subTest(text):
                self.conn.execute("UPDATE jobs SET description = ?, board_text = NULL, board_closes_on = NULL, status = 'shortlisted'", (put_off,))
                self.conn.execute("UPDATE listings SET listed_text = ?", (discover._print(put_off),))
                self.conn.commit()
                self.check(self.posting(text=f"{PAID} {text}"))
                self.assertEqual((self.job()["status"], self.job()["board_closes_on"]), ("shortlisted", ""))
                self.assertIn(f"{first:%b} {first.day}", self.said("closing_moved")[-1])

    def test_the_closing_date_says_so_once_and_yours_wins(self):
        first, then = date.today() + timedelta(days=9), date.today() + timedelta(days=40)
        closing = lambda day: f"{PAID} Applications close on {day:%B} {day.day}, {day.year}."
        self.found(text=closing(first))
        self.check(self.posting(text=closing(then)))
        self.assertEqual(self.said("closing_moved"), [f"The board moved it from {first:%b} {first.day} to {then:%b} {then.day}"])
        self.assertEqual((self.job()["board_closes_on"], self.said("posting_changed")), (then.isoformat(), []))
        self.conn.execute("UPDATE jobs SET closes_on = '2030-01-01'")
        self.conn.commit()
        self.check(self.posting(text=closing(first)))
        self.assertEqual((self.job()["closes_on"], len(self.said("closing_moved"))), ("2030-01-01", 1))

    def test_it_is_no_act_of_yours(self):
        self.found()
        self.check(self.posting(text=RAISED))
        self.assertFalse(discover.acted_on(self.conn, self.job()))
        self.assertIn("posting_changed", discover.UNPROMPTED_EVENTS)

    def test_a_listing_the_job_does_not_follow_changes_only_its_own_place(self):
        cfg = {**SETTINGS, "watch": {"lever": {"acme": "Acme"}, "ashby": {"acme": "Acme"}}}
        other = lambda **kw: {"ashby": [self.posting("9", board="ashby", **{"text": PAID, "location": REMOTE, **kw})]}
        self.check(self.posting(text=PAID), cfg=cfg, also=other())
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM listings WHERE job_id = 1").fetchone()[0], 2)
        had = dict(self.job())
        self.check(self.posting(text=PAID), cfg=cfg, also=other(text=RAISED, location=FAR))
        self.assertEqual((self.changes(had), self.said("posting_changed")), (set(), []))
        self.assertEqual({row[0] for row in self.conn.execute("SELECT location FROM listings WHERE job_id = 1")}, {HOME, FAR})
        # The one it follows is taken as ever.
        self.check(self.posting(text=RAISED), cfg=cfg, also=other(text=RAISED, location=FAR))
        self.assertEqual((self.job()["description"], len(self.said("posting_changed"))), (RAISED, 1))


class WhoseTextItIs(Edits):
    """A notice about recruitment fraud is an employer's own only in text its board sent. A posting pasted in can carry the same
    notice and ask in words no list has, and stays pasted once Pyrite links it to a board's listing."""
    NOTICE = "If anyone claiming to be from Acme asks you to pay a processing fee, please report it."
    PASTED = f"Battery test instruments, and a coordinator who writes to you. {NOTICE} Interviews are held in the chat app Dana sends you."
    # Nearly all the board's own words, so Pyrite takes the two for one text.
    NEARLY = f"{PAID} The team is small and works closely with the lab, the plant and its suppliers on each new board. {NOTICE}"

    def signs(self, job=1):
        """What Prospects, To do, the panel and a run's queue each have of it, which is one answer."""
        state = server.build_state(self.conn, SETTINGS)
        shown = next(each for each in state["jobs"] if each["id"] == job).get("scam_signs", [])
        ranked = pipeline._ranker(self.conn, SETTINGS, discover.last_full_sweep(self.conn))(self.job(job))["scam_signs"]
        self.assertEqual(server.job_detail(self.conn, job, SETTINGS)["scam_signs"], shown)
        self.assertEqual(list(ranked), list(shown))
        self.assertEqual(any(order.get("job_id") == job and order["kind"] == "Possible scam" for order in state["orders"]), bool(shown))
        return bool(shown)

    def pasted(self, text):
        job = self.add(source_key="manual", source_id="mine", company="Acme", title=TITLE, location=HOME, description=text, url="https://acme-careers.example/77")
        self.conn.commit()
        return job

    def test_a_pasted_copy_keeps_its_mark_once_linked(self):
        for text, listed in ((self.PASTED, PAID), (self.NEARLY, self.NEARLY.replace(self.NOTICE, "")), (self.PASTED, "")):
            with self.subTest(text[:30], listed=listed[:30]):
                self.conn.executescript("DELETE FROM events; DELETE FROM listings; DELETE FROM jobs; DELETE FROM source_status")
                job = self.pasted(text)
                self.assertTrue(self.signs(job))
                for _ in range(2):
                    self.check(self.posting(text=listed))
                    self.assertEqual((self.job(job)["source_key"], self.job(job)["description"], self.signs(job)), ("lever:acme", text, True))
                # As an older version left the row, before it kept a print of what the board says or the board's text apart.
                self.conn.execute("UPDATE listings SET listed_text = NULL")
                self.conn.execute("UPDATE jobs SET board_text = NULL")
                self.assertTrue(self.signs(job))
                done = discover.rescore(self.conn, SETTINGS)
                self.assertEqual((done["held"], done["kept"], self.job(job)["status"], self.signs(job)), (0, 1, "new", True))
                # With neither kept, a check takes the board's text in the pasted one's place, and the mark goes only with that.
                self.check(self.posting(text=listed))
                self.assertEqual((self.job(job)["description"], self.signs(job)), (listed, False) if listed else (text, True))

    def test_the_boards_own_text_has_no_mark(self):
        self.found(text=f"{PAID} {self.NOTICE}")
        self.assertFalse(self.signs())
        self.conn.execute("UPDATE listings SET listed_text = NULL")
        self.assertFalse(self.signs())
        self.check(self.posting(text=f"{RAISED} {self.NOTICE}"))
        self.assertEqual((self.job()["description"], self.signs()), (f"{RAISED} {self.NOTICE}", False))
        self.assertEqual(discover.rescore(self.conn, SETTINGS)["kept"], 1)

    def test_a_scam_on_a_board_has_its_mark_whoever_wrote_it(self):
        self.found()
        self.conn.execute("UPDATE jobs SET description = ?", (f"{PAID} You must pay a processing fee.",))
        self.assertTrue(self.signs())

    def test_a_pasted_text_the_board_has_word_for_word_is_the_boards(self):
        text = f"{PAID} {self.NOTICE}"
        job = self.pasted(text)
        self.assertTrue(self.signs(job))
        self.check(self.posting(text=text))
        self.assertFalse(self.signs(job))
        # And it takes the board's next version, which is the board's too.
        self.check(self.posting(text=f"{RAISED} {self.NOTICE}"))
        self.assertEqual((self.job(job)["description"], self.signs(job)), (f"{RAISED} {self.NOTICE}", False))

    def test_a_job_added_with_no_text_has_the_boards(self):
        job = self.pasted("")
        self.check(self.posting(text=f"{PAID} {self.NOTICE}"))
        self.assertEqual((self.job(job)["description"], self.signs(job)), (f"{PAID} {self.NOTICE}", False))

    def test_text_you_paste_into_a_boards_posting_is_yours_until_the_board_gives_its_own(self):
        self.light(self.posting(), answer=OSError("no answer"))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 0)
        self.found(text="")
        tracking.edit(self.conn, 1, {"description": self.PASTED}, SETTINGS)
        self.conn.commit()
        self.assertTrue(self.signs())
        self.check(self.posting(text=f"{PAID} {self.NOTICE}"))
        self.assertEqual((self.job()["description"], self.signs()), (self.PASTED, True))
        # Taken out again, the board's fills it.
        tracking.edit(self.conn, 1, {"description": ""}, SETTINGS)
        self.conn.execute("UPDATE listings SET read_at = NULL, listed_text = NULL")
        discover._take_text(self.conn, "lever:acme", "1", self.posting(text=f"{PAID} {self.NOTICE}"), SETTINGS, store.now())
        self.assertEqual((self.job()["description"], self.signs()), (f"{PAID} {self.NOTICE}", False))

    def test_one_left_out_as_a_scam_before_comes_back_marked(self):
        self.found(text="")
        self.conn.execute("UPDATE jobs SET left_out = 'scam', status = 'passed'")
        tracking.edit(self.conn, 1, {"description": f"{PAID} {self.NOTICE}"}, SETTINGS)
        self.assertEqual((discover.rescore(self.conn, SETTINGS)["back"], self.signs()), (1, True))
        self.assertEqual(discover.left_out_for_wording(self.conn, SETTINGS), [])


class APlaceAnOlderVersionWroteOtherwise(Edits):
    """An Ashby job's country was written after its last office, and is now after its first, whose it is. That's no edit."""
    WAS, NOW = "London | Madison (United Kingdom)", "London (United Kingdom) | Madison"
    NEAR = {**SETTINGS, "watch": {"ashby": {"acme": "Acme"}}, "location": {**SETTINGS["location"], "home": "", "places": [HOME], "local": [], "local_exact": []}}

    def look(self, **kw):
        return self.check(self.posting(board="ashby", **{"text": PAID, "location": self.NOW, "workplace": "onsite", **kw}), board="ashby", cfg=self.NEAR)

    def older(self, status="new", left_out=None):
        """The job as the older version kept it, with a score no rescore gives."""
        self.look()
        self.conn.execute("UPDATE jobs SET location = ?, score = 7, status = ?, left_out = ?", (self.WAS, status, left_out))
        self.conn.execute("UPDATE listings SET location = ?, listed_location = ?", (self.WAS, self.WAS))
        self.conn.commit()

    def test_it_says_nothing_and_scores_nothing(self):
        for status in ("new", "ready", "shortlisted"):
            with self.subTest(status):
                self.conn.executescript("DELETE FROM events; DELETE FROM listings; DELETE FROM jobs; DELETE FROM source_status")
                self.older(status)
                before = [tuple(row) for row in self.conn.execute("SELECT kind, detail FROM events ORDER BY id")]
                self.look()
                self.assertEqual((self.job()["location"], self.job()["score"], self.job()["status"]), (self.NOW, 7, status))
                self.assertEqual(self.conn.execute("SELECT location, listed_location FROM listings").fetchone()[:], (self.NOW, self.NOW))
                self.assertEqual([tuple(row) for row in self.conn.execute("SELECT kind, detail FROM events ORDER BY id")], before)

    def test_an_edit_beside_it_is_still_said(self):
        self.older()
        self.look(title=f"Staff {TITLE}")
        self.assertEqual((self.said("posting_changed"), self.job()["location"]), ([f"Title is now Staff {TITLE}"], self.NOW))
        self.look(title=f"Staff {TITLE}", location="London (United Kingdom) | Madison | Austin")
        self.assertEqual(self.said("posting_changed")[1:], ["Place is now London (United Kingdom) | Madison | Austin, onsite"])

    def test_one_left_out_for_it_is_a_prospect(self):
        self.older("passed", "location")
        self.look()
        self.assertEqual((self.job()["left_out"], self.job()["status"]), (None, "new"))
        # And one that never became a job.
        self.conn.executescript("DELETE FROM events; DELETE FROM listings; DELETE FROM jobs")
        self.conn.execute("INSERT INTO rejected (source_key, source_id, reason, ts, company, title, location, workplace) VALUES ('ashby:acme', '1', 'location', ?, 'Acme', ?, ?, 'onsite')",
                          (store.now(), TITLE, self.WAS))
        self.conn.commit()
        self.assertEqual((self.look()["new"], self.left_out()), (1, {}))


class LeftOutThenEdited(Edits):
    """A posting the filters left out, whose title, place or workplace the employer then changes."""
    OTHER_TITLE, BAKER = f"Senior {TITLE}", "Head Baker"

    def left(self):
        row = self.conn.execute("SELECT left_out FROM source_status").fetchone()
        return self.left_out(), json.loads(row["left_out"])

    def test_one_edited_to_what_you_asked_for_is_a_prospect(self):
        for board in ("lever", "greenhouse"):
            with self.subTest(board):
                self.conn.executescript("DELETE FROM events; DELETE FROM listings; DELETE FROM jobs; DELETE FROM rejected; DELETE FROM source_status")
                was = [self.posting("1", FAR, board=board), self.posting("2", title=self.BAKER, board=board), self.posting("3", FAR, board=board, workplace="onsite")]
                now_ = [dataclasses.replace(was[0], location=HOME), dataclasses.replace(was[1], title=self.OTHER_TITLE, description="Kiln firmware embedded c++ python robot hardware"),
                        dataclasses.replace(was[2], location=REMOTE, workplace="remote", description="Loom firmware embedded c++ python robot hardware")]
                look = (lambda *listed: self.check(*listed)) if board == "lever" else (lambda *listed: self.light(*listed))
                look(*was)
                self.assertEqual(self.left(), ({"1": "location", "2": "title", "3": "location"}, {"location": 2, "title": 2}))
                asked = look(*now_)
                self.assertEqual(self.left(), ({}, {"title": 1}))
                self.assertEqual(sorted(row["source_id"] for row in self.conn.execute("SELECT source_id FROM jobs WHERE status = 'new'")), ["1", "2", "3"])
                if board == "greenhouse":
                    self.assertEqual((asked, look(*now_)), (["1", "2", "3"], []))

    def test_one_that_hasnt_changed_isnt_read_again(self):
        # The board's list names no town, and the posting itself one too far, so it's read once and left out for that.
        for place, reason, least in ((FAR, "location", 0), (HOME, "score", 1000)):
            with self.subTest(reason), mock.patch.dict(SETTINGS["run"], min_score=least):
                self.conn.executescript("DELETE FROM events; DELETE FROM listings; DELETE FROM jobs; DELETE FROM rejected; DELETE FROM source_status")
                read = self.posting(location=place, board="greenhouse")
                listed = dataclasses.replace(read, location="3 Locations")
                self.assertEqual(self.light(listed, reads=[read]), ["1"])
                self.assertEqual(self.left_out(), {"1": reason})
                for _ in range(2):
                    self.assertEqual(self.light(dataclasses.replace(listed, title=f" {listed.title.replace(' ', '  ')}"), reads=[read]), [])
                # The list says something else now, so it's asked for, once.
                moved = dataclasses.replace(listed, location="4 Locations")
                self.assertEqual((self.light(moved, reads=[read]), self.light(moved, reads=[read]), self.left_out()), (["1"], [], {"1": reason}))

    def test_one_that_couldnt_be_read_is_asked_for_again(self):
        was = self.posting("1", FAR, board="greenhouse")
        self.light(was)
        now_ = dataclasses.replace(was, location=HOME)
        self.assertEqual((self.light(now_, answer=TimeoutError("timed out")), self.left_out()), (["1"], {"1": "location"}))
        self.assertEqual((self.light(now_), self.left_out(), self.job()["status"]), (["1"], {}, "new"))

    def test_an_edit_to_another_you_dont_want_stays_out_by_what_it_says_now(self):
        self.check(self.posting("1", FAR))
        self.check(self.posting("1", HOME, title=self.BAKER))
        self.assertEqual(self.left_out(), {"1": "title"})
        self.assertEqual(self.conn.execute("SELECT title, location FROM rejected WHERE source_id = '1'").fetchone()[:], (self.BAKER, HOME))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 0)

    def test_rows_an_older_version_left(self):
        # One from before titles were kept says nothing to tell a change by. One with other words than the list's may have been read
        # whole, so it's asked for once, and so many at each check. What one left out for its score had listed was never kept.
        listed = [self.posting(str(sid), HOME, board="greenhouse", text=f"Roses {sid}.", title=TITLE) for sid in range(1, 5)]
        for sid, reason, title, place in (("1", "score", TITLE, "Madison"), ("2", "location", TITLE, FAR), ("3", "location", TITLE, FAR), ("4", "location", TITLE, FAR)):
            self.conn.execute("INSERT INTO rejected (source_key, source_id, reason, ts, company, title, location, workplace) VALUES ('greenhouse:acme', ?, ?, ?, 'Acme', ?, ?, '')",
                              (sid, reason, store.now(), title, place))
        self.conn.execute("INSERT INTO rejected (source_key, source_id, reason, ts) VALUES ('greenhouse:acme', '5', 'score', ?)", (store.now(),))
        store.set_meta(self.conn, discover.LEFT_OUT_SETTINGS, score.settings_used(SETTINGS))
        store.set_meta(self.conn, discover.PLACES_AGAIN, "done")
        listed += [self.posting("5", HOME, board="greenhouse")]
        away = [dataclasses.replace(each, location=FAR) for each in listed]
        with mock.patch.object(discover, "TEXTS_A_DAY", 2):
            self.assertEqual([self.light(*listed, reads=away) for _ in range(3)], [["2", "3"], ["4"], []])


class OnABoardThatListsWithoutIt(Edits):
    def test_it_asks_only_when_the_list_moved(self):
        for board in sources.DETAILS:
            with self.subTest(board):
                self.conn.executescript("DELETE FROM events; DELETE FROM listings; DELETE FROM jobs; DELETE FROM source_status")
                first = dataclasses.replace(self.posting(text=PAID, board=board), posted_at="2026-01-05")
                self.assertEqual(self.light(first, board=board), ["1"])
                self.assertEqual(self.light(first, board=board), [])
                # An edit of the text alone can't be seen from the list.
                edited = dataclasses.replace(first, description=RAISED, comp=sources.find_comp(RAISED))
                self.assertEqual((self.light(first, reads=[edited], board=board), self.said("posting_changed")), ([], []))
                moved = dataclasses.replace(edited, posted_at="2026-01-20")
                self.assertEqual(self.light(moved, board=board), ["1"])
                self.assertEqual(self.said("posting_changed"), [f"Pay is now {edited.comp}"])
                self.assertEqual(self.light(moved, board=board), [])

    def test_a_title_or_a_place_that_moved(self):
        first = self.posting(text=PAID, board="greenhouse")
        self.light(first)
        self.light(first)
        for change in ({"title": f"Staff {TITLE}"}, {"location": REMOTE}):
            first = dataclasses.replace(first, **change)
            self.assertEqual(self.light(first), ["1"])
        self.assertEqual(self.said("posting_changed"), [f"Title is now Staff {TITLE}", f"Place is now {REMOTE}"])

    def test_one_that_cannot_be_read_is_asked_about_again(self):
        first = self.posting(text=PAID, board="greenhouse")
        self.light(first)
        moved = dataclasses.replace(first, title=f"Staff {TITLE}")
        self.assertEqual(self.light(moved, answer=TimeoutError("timed out")), ["1"])
        self.assertEqual((self.job()["title"], self.light(moved)), (TITLE, ["1"]))
        self.assertEqual(self.job()["title"], f"Staff {TITLE}")

    def test_a_list_not_kept_yet_is_noted_and_nothing_is_asked(self):
        first = self.posting(text=PAID, board="greenhouse")
        self.light(first)
        self.conn.execute("UPDATE listings SET " + ", ".join(f"{name} = NULL" for name, _ in store.CHOICES_AND_LISTINGS["listings"]))
        self.conn.commit()
        moved = dataclasses.replace(first, title=f"Staff {TITLE}")
        self.assertEqual(self.light(moved), [])
        self.assertEqual(self.conn.execute("SELECT listed_title FROM listings").fetchone()[0], f"Staff {TITLE}")

    def test_a_list_that_words_a_place_otherwise_than_the_posting_is_compared_with_itself(self):
        read = self.posting(text=PAID, board="greenhouse")
        listed = dataclasses.replace(read, location="3 Locations")
        self.light(listed, reads=[read])
        self.assertEqual((self.light(listed, reads=[read]), self.job()["location"]), ([], HOME))

    def test_a_job_you_sent_or_passed_on_is_never_asked_about(self):
        first = self.posting(text=PAID, board="greenhouse")
        self.light(first)
        moved = dataclasses.replace(first, title=f"Staff {TITLE}")
        for status in ("passed", "applied"):
            store.set_status(self.conn, 1, status)
            self.conn.commit()
            self.assertEqual(self.light(moved), [])
        # Put back, it's read as it is now.
        self.conn.execute("UPDATE jobs SET status = 'new', applied_at = NULL")
        self.conn.commit()
        self.assertEqual(self.light(moved), ["1"])

    def test_workday_says_how_long_ago_and_that_alone_is_no_move(self):
        spec = ("workday", "acme", {"name": "Acme", "wd": "wd1", "site": "External"})
        cfg = {**SETTINGS, "watch": {}, "location": {}, "workday": {"queries": ["firmware"]}}
        day = lambda ago: (date.today() - timedelta(days=ago)).isoformat()
        was = {**discover._as_listed(TITLE, "3 Locations", "", day(5)), "listed_text": None}
        for hit, asked in (({}, []), ({"postedOn": "Posted 6 Days Ago"}, []), ({"postedOn": "Posted 30+ Days Ago"}, []),
                           ({"postedOn": "Posted Today"}, ["/job/A_1"]), ({"locationsText": "4 Locations"}, ["/job/A_1"]), ({"title": "Another"}, ["/job/A_1"])):
            with self.subTest(hit), mock.patch.object(sources, "workday_search", return_value={"/job/A_1": {
                    "title": TITLE, "locationsText": "3 Locations", "postedOn": "Posted 5 Days Ago", **hit}}), \
                    mock.patch.object(sources, "workday_near", return_value=({}, True)), \
                    mock.patch.object(sources, "workday_detail", side_effect=lambda spec, company, path: path):
                found = discover._fetch_one(spec, cfg, {"/job/A_1"}, set(), float("inf"), {}, followed={"/job/A_1": was})
                self.assertEqual((found["error"], list(found["edits"])), ("", asked))

class Drafted(Stopping):
    """A draft written from posting.md, whose board then edits the posting. Holds no tests of its own."""
    NEW = "A posting. You will write bootloaders."

    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE jobs SET source_key = 'lever:acme', source_id = '1', url = 'https://lever.test/1' WHERE id = ?", (self.job,))
        store.record_listing(self.conn, self.job, "lever:acme", "1", self.row()["location"], None, store.now(), "https://lever.test/1", self.row()["workplace"])
        self.conn.execute("UPDATE listings SET listed_text = ?", (discover._print(self.row()["description"]),))
        self.posting = self.folder / "posting.md"
        pipeline.write_posting(self.folder, self.row())
        self.was = self.posting.read_bytes()

    def edit(self, text=NEW, **kw):
        job = self.row()
        posting = sources.Posting("lever:acme", "1", job["company"], job["title"], job["location"], job["workplace"], job["url"], text, job["comp"])
        discover._take_edit(self.conn, "lever:acme", "1", dataclasses.replace(posting, **kw), SETTINGS, False)
        self.conn.commit()

    @staticmethod
    def whole(draft):
        """A draft as Draft again hands it back, with the letter and the notes."""
        return f'{draft}</document>\n\n<document name="cover-letter.md">\n{LETTER}</document>\n\n<document name="notes.md">\nnew notes\n'

    def changed(self):
        found = discover.changed_since_drafted(self.conn, self.row())
        return found and found["what"]


class AReadyDraft(Drafted):
    def test_it_stays_ready_and_says_what_changed(self):
        self.pass_it()
        self.edit(comp="$130,000 to $150,000")
        self.assertReady()
        self.assertEqual(self.posting.read_bytes(), self.was)
        self.assertEqual(self.open()["posting_changed"]["what"], ["pay", "text"])
        listed = next(job for job in server.build_state(self.conn, CFG)["jobs"] if job["id"] == self.job)
        self.assertEqual((listed["posting_changed"]["what"], listed["hand_edited"]), (["pay", "text"], False))
        self.assertEqual([job["id"] for job in pipeline.ready_to_send(self.conn, CFG)], [self.job])
        # A second edit adds to it.
        self.edit(comp="$130,000 to $150,000", location="Denver, CO")
        self.assertEqual(self.changed(), ["place", "pay", "text"])

    def test_draft_again_writes_from_the_posting_as_it_is(self):
        self.pass_it()
        self.edit()
        for which in (refresh.RESUME_KIND, refresh.AGAIN_KIND):
            with self.subTest(which):
                refresh.begin(self.conn, self.job, which)
                self.claude(self.draft + GOOD if which == refresh.RESUME_KIND else self.whole(self.draft))
                self.assertTrue(refresh.run(self.conn, CFG, self.job, claude="claude"), self.said())
                again = which == refresh.AGAIN_KIND
                self.assertEqual(self.NEW in self.prompts[0], again)
                self.assertEqual((self.NEW in self.posting.read_text(encoding="utf-8"), self.changed()), (again, None if again else ["text"]))
                self.assertReady()

    def test_so_does_one_whose_text_an_older_version_may_have_read_otherwise(self):
        self.conn.execute("UPDATE listings SET listed_text = NULL")
        self.pass_it()
        self.edit()
        self.assertIsNone(self.changed())
        refresh.begin(self.conn, self.job, refresh.AGAIN_KIND)
        self.claude(self.whole(self.draft))
        self.assertTrue(refresh.run(self.conn, CFG, self.job, claude="claude"))
        self.assertIn(self.NEW, self.prompts[0])

    def test_one_that_fails_puts_the_posting_back_with_the_draft(self):
        self.pass_it()
        self.edit()
        refresh.begin(self.conn, self.job, refresh.AGAIN_KIND)
        self.claude(*[self.whole(self.draft + BAD)] * refresh.ATTEMPTS)
        self.assertFalse(refresh.run(self.conn, CFG, self.job, claude="claude"))
        self.assertEqual((self.posting.read_bytes(), self.changed()), (self.was, ["text"]))
        self.assertReady(self.draft)

    def test_so_does_one_that_is_stopped_or_killed(self):
        for killed in (False, True):
            for step in ("claude", "check", "verdict"):
                with self.subTest(step=step, killed=killed):
                    self.tearDown()
                    self.doCleanups()
                    self.setUp()
                    self.pass_it()
                    self.edit()
                    refresh.begin(self.conn, self.job, refresh.AGAIN_KIND)
                    self.does = lambda: refresh.run(self.conn, CFG, self.job, claude="claude")
                    self.runs(step, 1, self.whole(self.draft + BAD), killed=killed)
                    self.open()
                    self.assertEqual((self.posting.read_bytes(), self.changed()), (self.was, ["text"]))
                    self.assertReady(self.draft)
                    self.assertSettled()

    def test_the_daily_run_writes_a_blocked_one_from_it_too(self):
        self.blocked_first()
        self.edit()
        prompts = []
        self.resume.write_text(self.draft, encoding="utf-8")

        def ask(conn, job_id, kind, cmd, prompt, deadline):
            prompts.append(self.posting.read_text(encoding="utf-8"))
            self.resume.write_text(self.draft + GOOD, encoding="utf-8")
        with mock.patch("pyrite.daily._ask", side_effect=ask):
            self.assertTrue(self.tailor())
        self.assertIn(self.NEW, prompts[0])
        self.assertIsNone(self.changed())
        self.assertReady()


class PutBackAsItWas(Drafted):
    """A board that takes its edit back, or shows two versions by turns."""

    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE jobs SET comp = '$120,000 to $140,000', location = 'Madison, WI' WHERE id = ?", (self.job,))
        self.conn.execute("UPDATE listings SET location = 'Madison, WI'")

    def test_a_posting_back_as_the_draft_was_written_from_it_says_nothing(self):
        self.pass_it()
        text = self.row()["description"]
        had = {"comp": self.row()["comp"], "location": self.row()["location"], "title": self.row()["title"]}
        for edit, what in (({"comp": "$130,000 to $150,000"}, ["pay"]), ({"location": "Denver, CO"}, ["place"]), ({"title": "Staff Engineer"}, ["title"]),
                           ({"text": self.NEW}, ["text"]), ({"text": self.NEW, "comp": "$1 to $2", "title": "Lead Engineer"}, ["title", "pay", "text"])):
            with self.subTest(edit):
                self.edit(**{"text": text, **edit})
                self.assertEqual(self.changed(), what)
                self.edit(text=text, **had)
                self.assertIsNone(self.changed())
                self.assertFalse(discover.posting_is_old(self.conn, self.row()))
        # With part of it back, the rest is still said.
        self.edit(comp="$130,000 to $150,000")
        self.edit(comp=had["comp"])
        self.assertEqual(self.changed(), ["text"])

    def test_two_versions_shown_by_turns_are_each_said_once(self):
        self.pass_it()
        text, comp = self.row()["description"], self.row()["comp"]
        few, many = (f"{text} {said}" for said in ("Be one of the first 25 applicants.", "Over 100 applicants."))
        said = lambda: [row[0] for row in self.conn.execute("SELECT detail FROM events WHERE kind = 'posting_changed' ORDER BY id")]
        for _ in range(3):
            self.edit(text=few)
            self.edit(text=many)
        self.assertEqual(said(), ["Its text was edited"] * 2)
        self.assertEqual(self.row()["description"], many)  # The job has the latest, said or not.
        for _ in range(3):
            self.edit(text=many, comp="$130,000 to $150,000")
            self.edit(text=many, comp="$140,000 to $160,000")
        self.assertEqual(said()[2:], ["Pay is now $130,000 to $150,000", "Pay is now $140,000 to $160,000"])
        self.edit(text=many, comp="$150,000 to $170,000")  # And a third is news.
        self.assertEqual(len(said()), 5)
        self.assertNotEqual(self.row()["comp"], comp)


class HeldToWhatItSaid(Drafted):
    """A draft blocked for a skill copied from its posting, whose board then takes the skill out (#782)."""
    COPIED = f"\n- {SKILL} modules for the test bench.\n"

    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE jobs SET description = ?, status = 'shortlisted' WHERE id = ?", (ASKS, self.job))
        self.conn.execute("UPDATE listings SET listed_text = ?", (discover._print(ASKS),))
        pipeline.write_posting(self.folder, self.row())
        self.resume.write_text(self.draft + self.COPIED, encoding="utf-8")
        self.assertBlocked(self.finish())
        self.edit(text=SILENT)

    def finish(self):
        return pipeline.finish_job(self.conn, CFG, self.job)

    def assertBlocked(self, report):
        self.assertTrue(any("repeats terms from the posting" in error and SKILL in error for error in report["errors"]), report["errors"])
        self.assertEqual(self.row()["status"], "needs_fix")

    def daily(self, *drafts):
        """The daily run, whose Claude writes each draft in turn, and what each prompt had of the posting."""
        left, seen = list(drafts), []

        def ask(conn, job_id, kind, cmd, prompt, deadline):
            seen.append(prompt.split("posting.md`\n\n<untrusted_posting>", 1)[1].split("</untrusted_posting>")[0])
            self.resume.write_text(left.pop(0) if len(left) > 1 else left[0], encoding="utf-8")
        with mock.patch("pyrite.daily._ask", side_effect=ask):
            return self.tailor(), seen

    def test_the_daily_run_that_keeps_the_skill_is_blocked_at_every_check_after(self):
        done, seen = self.daily(self.draft + self.COPIED)
        self.assertFalse(done)
        self.assertEqual(len(seen), 3)
        self.assertTrue(all(SILENT in said and SKILL not in said for said in seen), seen)  # Written from the posting as it is.
        self.assertBlocked(self.row_report())
        self.assertBlocked(self.finish())
        done, _ = self.daily(self.draft + self.COPIED)  # Nor does the next run's.
        self.assertFalse(done)
        self.edit(text=f"{SILENT} And tests.")
        self.daily(self.draft + self.COPIED)
        self.assertBlocked(self.finish())

    def row_report(self):
        return server.job_dict(self.row())["check_result"]

    def test_a_draft_that_passes_both_needs_the_old_text_no_more(self):
        done, _ = self.daily(self.draft + self.COPIED, self.draft + GOOD)
        self.assertTrue(done)
        self.assertReady()
        self.assertEqual(checks.written_from(self.row(), self.folder), "")
        self.assertFalse((self.folder / checks.POSTING_BEFORE).exists())
        self.assertIsNone(self.changed())

    def test_draft_again(self):
        refresh.begin(self.conn, self.job, refresh.AGAIN_KIND)
        self.claude(*[self.whole(self.draft + self.COPIED)] * refresh.ATTEMPTS)
        self.assertFalse(refresh.run(self.conn, CFG, self.job, claude="claude"))
        self.assertBlocked(self.finish())
        refresh.begin(self.conn, self.job, refresh.AGAIN_KIND)
        self.claude(self.whole(self.draft))
        self.assertTrue(refresh.run(self.conn, CFG, self.job, claude="claude"), self.said())
        self.assertReady()
        self.assertFalse((self.folder / checks.POSTING_BEFORE).exists())


class YourOwnLineInIt(Drafted):
    """posting.md with a line you added in an editor."""
    MINE = "\nThe recruiter said they also want bench work.\n"

    def setUp(self):
        super().setUp()
        self.pass_it()

    def again(self):
        refresh.begin(self.conn, self.job, refresh.AGAIN_KIND)
        self.claude(self.whole(self.draft))
        self.assertTrue(refresh.run(self.conn, CFG, self.job, claude="claude"), self.said())
        return self.prompts[0]

    def add_line(self):
        self.posting.write_bytes(self.posting.read_bytes() + self.MINE.encode())

    def test_it_stays_and_goes_in_the_prompt(self):
        self.add_line()
        self.assertIn(self.MINE.strip(), self.again())
        self.assertIn(self.MINE.encode(), self.posting.read_bytes())

    def test_once_the_board_edits_the_posting_your_copy_is_set_aside_and_said(self):
        for name, steps in (("before the edit", (self.add_line, self.edit)), ("after it", (self.edit, self.add_line))):
            with self.subTest(name):
                self.tearDown()
                self.doCleanups()
                self.setUp()
                for step in steps:
                    step()
                self.assertIn(self.NEW, self.again())
                kept = self.folder / keepdraft.SET_ASIDE / "posting.previous.md"
                self.assertIn(self.MINE.encode(), kept.read_bytes())
                told = [row[0] for row in self.conn.execute("SELECT detail FROM events WHERE kind = 'posting_changed'")]
                self.assertTrue(any("posting.md, said something else, so it's in set-aside/ there." in line for line in told), told)


class OnThePageItself(Drafted, OnThePage):
    def test_the_line_and_draft_again_on_the_desk_and_the_panel(self):
        self.pass_it()
        self.edit(comp="$130,000 to $150,000")

        def look(page, dialogs):
            page.wait_for_selector(".ready-desk .posting-changed")
            said = [page.inner_text(".ready-desk .posting-changed")]
            page.click(".ready-desk button:text-is('Open job panel')")
            page.wait_for_selector("#drawer .posting-changed")
            said.append(page.inner_text("#drawer .posting-changed"))
            page.click("#drawer .posting-changed button")
            settled(page)
            return said, dialogs
        said, dialogs = self.on_page(look, "#pipeline/ready")
        for line in said:
            self.assertRegex(line, r"^The posting changed on \w+ \d+, after this was written: pay and text\. Draft again$")
        self.assertEqual(self.started, [refresh.AGAIN_KIND])
        self.assertIn("Have Claude write this draft again", dialogs[0])


if __name__ == "__main__":
    unittest.main()
