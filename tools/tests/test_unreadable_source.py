"""An approved source that's there and can't be read is never taken for an empty one (#838): "Do not use" is absolute, so
while facts.md or any other source can't be read, nothing on the page can save, confirm or approve anything unseen."""
import contextlib
import io
import json
import re
import shutil
import unittest
import unittest.mock as mock
from pathlib import Path

import support
from support import CFG, WORKSPACE

from pyrite import aiusage, backup, checks, claude_code, cli, confirm, demo, doctor, pagestate, pipeline, profile, refresh, server, store, stretch, tasks
from test_confirm_line import HONEST, Dashboard

SOURCES = CFG["guard"]["approved_sources"]
KEYS = {path: key for key, path in profile.FILES.items()}
PROFILE = WORKSPACE / "profile"
# The five files of text a profile is, by the name each one's earlier copies are kept under.
FIVE = {profile.FILES[key]: key for key in ("facts", "terms", "resume", "letter", "run_notes")}
# A word facts.md lists under "Do not use" in these tests, and no pattern under [guard] forbidden matches.
SECRET = "Nightjar"
# Each way a file can stop being UTF-8 text, from what it held.
DAMAGE = {
    "one Windows-1252 byte": lambda data: data + b"\x96\n",
    "UTF-16": lambda data: data.decode("utf-8").encode("utf-16"),
    "cut inside a character": lambda data: data + "–".encode()[:2],
    # What a power cut can leave: the file's length, with none of its text or not the last of it. NUL is valid UTF-8.
    "all NULs": lambda data: b"\0" * len(data),
    "NULs at the end": lambda data: data[:-40] + b"\0" * 40,
    "UTF-16 with no mark": lambda data: data.decode("utf-8").encode("ascii", "ignore").decode().encode("utf-16-le"),
}


class Damaged(Dashboard):
    def setUp(self):
        super().setUp()
        for path in PROFILE.iterdir():
            if path.is_file() and path.name != "facts.md":  # The base class puts facts.md back.
                self.addCleanup(path.write_bytes, path.read_bytes())
        facts = PROFILE / "facts.md"
        text = facts.read_text(encoding="utf-8")
        self.assertIn("## Do not use", text)
        facts.write_text(text.replace("## Do not use\n", f"## Do not use\n\n- {SECRET}\n", 1), encoding="utf-8", newline="")
        self.terms = {"job": self.job, "term": "Zigbee", "reason": "I used it"}
        draft = self.folder / "resume.md"
        draft.write_text(draft.read_text(encoding="utf-8").replace(HONEST, f"{HONEST}\n- Ran Zigbee networks on the bench.", 1), encoding="utf-8")
        self.assertFalse(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
        self.conn.commit()

    def held(self):
        """Everything a save could change: the profile's files, its history and the draft's status and verdict."""
        history = profile._history_dir()
        return ({path.name: path.read_bytes() for path in PROFILE.iterdir() if path.is_file()},
                sorted(path.name for path in history.rglob("*")) if history.exists() else [],
                tuple(store.get_job(self.conn, self.job))[:], self.titles[:])

    def refused(self, path, body, source):
        before = self.held()
        status, data = self.call(path, body)
        self.assertEqual(status, 400, data)
        self.assertIn(source, data["error"])
        self.assertRegex(data["error"], "UTF-8|can't be read")
        self.assertEqual(self.held(), before)
        self.assertIsNone(confirm._pending)


class EverySaveIsRefused(Damaged):
    def damaged(self, damage=DAMAGE["one Windows-1252 byte"]):
        """Each approved source, damaged in turn and mended after."""
        for source in SOURCES:
            path = WORKSPACE / source
            good = path.read_bytes()
            path.write_bytes(damage(good))
            try:
                yield source
            finally:
                path.write_bytes(good)

    def test_saving_any_other_profile_file(self):
        texts = {key: profile.read(key) for key in profile.FILES}
        for source in self.damaged():
            for key, text in texts.items():
                if KEYS[source] == key:
                    continue
                with self.subTest(source=source, saving=key):
                    self.refused("/api/profile", {"changes": {key: f"{text}\n# {SECRET}\n"}, "reason": "",
                                                  "based_on": {key: profile.version(text)}}, source)

    def test_each_kind_of_damage(self):
        text = profile.read("resume")
        for name, damage in DAMAGE.items():
            for source in self.damaged(damage):
                if source == profile.FILES["resume"]:
                    continue
                with self.subTest(damage=name, source=source):
                    self.refused("/api/profile", {"changes": {"resume": f"{text}\n- Ran {SECRET}.\n"}, "reason": "",
                                                  "based_on": {"resume": profile.version(text)}}, source)

    def test_the_facts_tab_the_settings_and_a_note_on_a_gap(self):
        terms = profile.read("terms")
        for source in self.damaged():
            with self.subTest(source=source, saving="as text"):
                self.refused("/api/facts", {"file": "terms", "text": terms + "Zigbee\n", "version": profile.version(terms)}, source)
            if source != profile.FILES["facts"]:
                with self.subTest(source=source, saving="a note in facts.md"), self.assertRaisesRegex(ValueError, source):
                    text = profile.read("facts")
                    profile.write({"facts": text + "\n<!-- a note -->\n"}, {"facts": profile.version(text)}, "A note")
            with self.subTest(source=source, saving="settings"), self.assertRaisesRegex(ValueError, source):
                profile.keep({"config": profile.read("config")}, "Changed on the Settings tab")

    def test_confirming_a_line(self):
        body = self.body()
        for source in self.damaged():
            with self.subTest(source=source):
                self.refused("/api/facts/confirm-line", body, source)

    def test_approving_a_term(self):
        for source in self.damaged():
            with self.subTest(source=source):
                self.refused("/api/blocked-terms/approve", self.terms, source)

    def test_a_new_workspace_that_asks_for_no_code_is_refused_too(self):
        text = profile.read("resume")
        with mock.patch.object(confirm.workspace, "setting_up", return_value=True):
            for source in self.damaged():
                if source != profile.FILES["resume"]:
                    with self.subTest(source=source):
                        self.refused("/api/profile", {"changes": {"resume": f"{text}\n- Ran {SECRET}.\n"}, "reason": "",
                                                      "based_on": {"resume": profile.version(text)}}, source)

    def test_no_reader_answers_an_empty_text(self):
        for source in self.damaged():
            for name, read in (("confirm", confirm._read), ("checks", checks._source_text)):
                with self.subTest(source=source, reader=name), self.assertRaisesRegex(store.UnreadableFile, source):
                    read(source)
            with self.subTest(source=source, reader="the check itself"), self.assertRaisesRegex(store.UnreadableFile, source):
                checks._sealed_sources(CFG)

    def test_a_draft_isnt_judged_or_changed(self):
        for source in self.damaged():
            with self.subTest(source=source):
                self.refused(f"/api/job/{self.job}/action", {"action": "recheck"}, source)


class WhatStillWorks(Damaged):
    def test_with_every_source_readable_the_name_asks_for_a_code_and_the_rest_saves(self):
        text = profile.read("resume")
        based_on = {"resume": profile.version(text)}
        status, data = self.call("/api/profile", {"changes": {"resume": f"{text}\n- Ran {SECRET}.\n"}, "based_on": based_on})
        self.assertEqual(status, 428)
        self.assertIn(SECRET, " ".join(data["changes"]))
        status, data = self.call("/api/profile", {"changes": {"resume": f"{text}\n- Ran the bench.\n"}, "based_on": based_on})
        self.assertEqual(status, 200, data)

    def test_a_source_that_isnt_there_is_still_no_source(self):
        (PROFILE / "cover-letter.md").unlink()
        self.assertEqual((confirm._read("profile/cover-letter.md"), checks._source_text("profile/cover-letter.md")), ("", ""))
        text = profile.read("resume")
        status, data = self.call("/api/profile", {"changes": {"resume": f"{text}\n- Ran the bench.\n"},
                                                  "based_on": {"resume": profile.version(text)}})
        self.assertEqual(status, 200, data)

    def test_a_byte_order_mark_and_windows_line_ends_read(self):
        for name in ("facts.md", "resume.md", "cover-letter.md"):
            path = PROFILE / name
            path.write_bytes(b"\xef\xbb\xbf" + path.read_text(encoding="utf-8").replace("\n", "\r\n").encode())
        text = profile.read("run_notes")
        status, data = self.call("/api/profile", {"changes": {"run_notes": f"{text}\nMore.\n"},
                                                  "based_on": {"run_notes": profile.version(text)}})
        self.assertEqual(status, 200, data)


class OtherWaysToMissASource(Damaged):
    def test_a_broken_search_toml_doesnt_hide_the_sources_it_names(self):
        config, text = PROFILE / "search.toml", profile.read("resume")
        good = config.read_bytes()
        config.write_bytes(good + b"\nbroken = \n")
        self.addCleanup(config.write_bytes, good)
        with self.assertRaisesRegex(store.UnreadableFile, "search.toml"):
            confirm.require({"resume": f"{text}\n- Ran {SECRET}.\n"}, {"resume": text}, {"resume": profile.version(text)})
        # Mending it is a save of search.toml itself.
        confirm.refuse_unreadable({"config": good.decode()})

    def test_a_folder_where_a_source_should_be_isnt_an_empty_file(self):
        path = PROFILE / "cover-letter.md"
        path.unlink()
        path.mkdir()
        self.addCleanup(lambda: path.is_dir() and path.rmdir())
        with self.assertRaisesRegex(store.UnreadableFile, "cover-letter.md"):
            confirm.refuse_unreadable({"resume": ""})
        path.rmdir()

    def test_a_link_to_a_drive_thats_away_isnt_an_empty_file(self):
        body, text = self.body(), profile.read("resume")
        for source in SOURCES:
            path = WORKSPACE / source
            good = path.read_bytes()
            path.unlink()
            try:
                try:
                    path.symlink_to(self.folder / "away" / path.name)
                except OSError as err:
                    self.skipTest(f"No links here: {err}")
                for name, read in (("confirm", confirm._read), ("checks", checks._source_text), ("the page", lambda rel: profile.read(KEYS[rel]))):
                    with self.subTest(source=source, reader=name), self.assertRaisesRegex(store.UnreadableFile, source):
                        read(source)
                with self.subTest(source=source, reader="the check itself"), self.assertRaisesRegex(store.UnreadableFile, source):
                    checks._sealed_sources(CFG)
                with self.subTest(source=source, saving="a line confirmed"):
                    self.refused("/api/facts/confirm-line", body, source)
                if source != profile.FILES["resume"]:
                    with self.subTest(source=source, saving="resume"):
                        self.refused("/api/profile", {"changes": {"resume": f"{text}\n- Ran {SECRET}.\n"}, "reason": "",
                                                      "based_on": {"resume": profile.version(text)}}, source)
            finally:
                path.unlink()
                path.write_bytes(good)

    def test_a_folder_linked_to_a_drive_thats_away_isnt_an_empty_one(self):
        linked = PROFILE / "linked"
        try:
            linked.symlink_to(self.folder / "away", target_is_directory=True)
        except OSError as err:
            self.skipTest(f"No links here: {err}")
        self.addCleanup(linked.unlink)
        with self.assertRaisesRegex(store.UnreadableFile, "facts.md"):
            store.source_text(linked / "facts.md")
        self.assertEqual(store.source_text(PROFILE / "never" / "facts.md"), "")

    def test_saying_a_stopped_runs_change_was_yours_doesnt_skip_its_code(self):
        ts = store.now()
        problem = {"kind": claude_code.PROFILE_CHANGED, "job_id": self.job, "files": ["profile/facts.md"], "confirmed": ["Firmware lead"]}
        task = self.conn.execute("INSERT INTO tasks (kind, started_at, updated_at, finished_at, ok, detail, problem) "
                                 "VALUES ('claude', ?, ?, ?, 0, 'Stopped.', ?)", (ts, ts, ts, json.dumps(problem))).lastrowid
        self.conn.commit()
        facts = PROFILE / "facts.md"
        facts.write_bytes(facts.read_bytes() + b"\x96")
        with self.assertRaisesRegex(store.UnreadableFile, "facts.md"):
            tasks.accept_profile_change(self.conn, task)
        self.assertIsNone(self.conn.execute("SELECT cleared_at FROM tasks WHERE id = ?", (task,)).fetchone()[0])

    def test_the_contact_line_isnt_taken_from_a_later_source(self):
        # facts.md comes first and holds the line, so with it unreadable no draft is told its own is out of date.
        self.assertIsNotNone(checks.approved_contact(CFG))
        facts = PROFILE / "facts.md"
        facts.write_bytes(facts.read_bytes() + b"\x96")
        self.assertIsNone(checks.approved_contact(CFG))

    def test_an_ai_usage_review_counts_for_nothing_and_says_why(self):
        folder = WORKSPACE / aiusage.FOLDER
        if not (folder / aiusage.REVIEW).is_file():
            self.skipTest("The example has no review")
        facts = PROFILE / "facts.md"
        facts.write_bytes(facts.read_bytes() + b"\x96")
        with mock.patch.object(aiusage, "is_examples", return_value=False):
            found = aiusage.state(CFG)
        self.assertEqual(found["status"], "stale")
        self.assertIn("facts.md", found["why"])


class Opens(Damaged):
    """A draft that's ready beside the blocked one, with the dashboard answering."""

    def setUp(self):
        super().setUp()
        folder = WORKSPACE / "applications" / f"ready-{id(self)}"
        folder.mkdir()
        self.addCleanup(shutil.rmtree, folder, True)
        (folder / "resume.md").write_text(support.RESUME, encoding="utf-8")
        (folder / "cover-letter.md").write_text(support.LETTER, encoding="utf-8")
        self.ready = self.add(source_id="ready", status="needs_fix", app_folder=folder.relative_to(WORKSPACE).as_posix(),
                              company=support.LETTER_ROLE[0], title=support.LETTER_ROLE[1], description="A posting.")
        self.conn.commit()
        result = pipeline.finish_job(self.conn, CFG, self.ready)
        self.assertTrue(result["ok"], result)
        self.conn.commit()
        # The suite's stand-in finds nothing left to set up, and a real workspace's findings are what's tested here.
        patcher = mock.patch.object(doctor, "workspace_todos", support.WORKSPACE_TODOS)
        patcher.start()
        self.addCleanup(patcher.stop)

    def damaged(self, damage=DAMAGE["one Windows-1252 byte"], files=tuple(FIVE)):
        for rel in files:
            path = WORKSPACE / rel
            good = path.read_bytes()
            path.write_bytes(damage(good))
            try:
                yield rel
            finally:
                path.write_bytes(good)

    def state(self):
        status, data = self.call("/api/state")
        self.assertEqual(status, 200, data)
        return data

    def kinds(self, state, job):
        return [order["kind"] for order in state["orders"] if order["job_id"] == job]

    def doctor(self):
        """What `pyrite doctor` prints of the workspace, on one line for each finding."""
        out = io.StringIO()
        with (contextlib.redirect_stdout(out), mock.patch.object(doctor, "tool_checks", return_value=[]),
              mock.patch.object(doctor, "schedule_checks", return_value=[]), contextlib.suppress(SystemExit)):
            cli.cmd_doctor(None)
        return " ".join(out.getvalue().split()).replace("TO DO ", "TO DO  ")


class WhatStillOpens(Opens):
    """With one of the profile's files unreadable the dashboard still opens, says which, and takes nothing for empty (#767)."""

    def test_with_every_file_readable_the_draft_is_one_to_send(self):
        state = self.state()
        self.assertEqual(self.kinds(state, self.ready), ["Send"])
        self.assertFalse([order for order in state["orders"] if "can't be read" in order["text"]])

    def test_every_page_opens_but_what_edits_that_file(self):
        pages = ("/api/state", f"/api/job/{self.job}", f"/api/job/{self.ready}", "/api/profile", "/api/profile/workspace", "/api/settings",
                 "/api/profile/tools", "/api/help")
        for name, damage in DAMAGE.items():
            for rel in self.damaged(damage):
                for page in pages:
                    with self.subTest(damage=name, file=rel, page=page):
                        status, data = self.call(page)
                        self.assertEqual(status, 200, data)

    def test_so_does_a_job_at_every_stage(self):
        for table in ("events", "jobs"):
            self.conn.execute(f"DELETE FROM {table}")
        demo.load(self.conn, CFG)
        self.conn.commit()
        jobs = self.conn.execute("SELECT id, status FROM jobs").fetchall()
        self.assertGreater(len({job["status"] for job in jobs}), 8)
        read = {job["id"]: server.job_detail(self.conn, job["id"], CFG)["score_reasons"] for job in jobs}
        self.assertTrue([said for reasons in read.values() for said in reasons if stretch.NOT_HELD in said])
        for rel in self.damaged():
            server.build_state(self.conn, CFG)
            for job in jobs:
                with self.subTest(file=rel, stage=job["status"], job=job["id"]):
                    said = server.job_detail(self.conn, job["id"], CFG)
                    # With no fact bank to look in, no keyword is said to be missing from it.
                    if rel == "profile/facts.md":
                        self.assertFalse([reason for reason in said["score_reasons"] if stretch.NOT_HELD in reason])

    def test_one_item_names_the_file_and_what_to_do(self):
        for rel in self.damaged():
            with self.subTest(rel):
                said = [order for order in self.state()["orders"] if "can't be read" in f"{order['text']} {order.get('detail')}"]
                self.assertEqual([(order["kind"], order["job_id"], order["tab"]) for order in said], [("Act now", None, "profile")], said)
                self.assertIn(rel, said[0]["text"])
                self.assertIn("Save it as UTF-8", said[0]["detail"])

    def test_two_of_them_are_still_one_item(self):
        for one in self.damaged(files=("profile/facts.md",)):
            for other in self.damaged(files=("profile/run-notes.md",)):
                said = [order["text"] for order in self.state()["orders"] if "can't be read" in order["text"]]
                self.assertEqual(said, [f"{one} and {other} can't be read."])

    def test_no_draft_is_one_to_send_and_the_pass_stays_on_file(self):
        before = tuple(store.get_job(self.conn, self.ready))
        for source in self.damaged(files=SOURCES):
            with self.subTest(source):
                state = self.state()
                self.assertEqual(self.kinds(state, self.ready), ["Check again"])
                self.assertFalse([order for order in state["orders"] if order["kind"] == "Send"])
                self.assertIn(source, self.call(f"/api/job/{self.ready}")[1]["changed_since_check"])
        self.assertEqual(tuple(store.get_job(self.conn, self.ready)), before)
        self.assertEqual(self.kinds(self.state(), self.ready), ["Send"])

    def test_nor_one_that_passed_before_its_sources_were_recorded(self):
        result = json.loads(store.get_job(self.conn, self.ready)["check_result"])
        for gone in ("checked_sources", "checked"):
            result.pop(gone)
            self.conn.execute("UPDATE jobs SET check_result = ? WHERE id = ?", (json.dumps(result), self.ready))
            self.conn.commit()
            for source in self.damaged(files=("profile/facts.md",)):
                with self.subTest(without=gone, source=source):
                    self.assertEqual(self.kinds(self.state(), self.ready), ["Check again"])

    def test_gaps_to_answer_is_left_out_not_empty(self):
        item = {"rank": 9, "kind": "Gaps to answer", "job_id": None, "text": "One", "detail": ""}
        with mock.patch.object(pagestate, "_gaps_order", return_value=[item]):
            self.assertIn(item["kind"], [order["kind"] for order in self.state()["orders"]])
            for _rel in self.damaged(files=("profile/facts.md",)):
                self.assertNotIn(item["kind"], [order["kind"] for order in self.state()["orders"]])
                with self.assertRaisesRegex(store.UnreadableFile, "facts.md"):
                    server.gaps.view(self.conn, WORKSPACE)

    def test_a_blocked_drafts_lines_offer_nothing_to_confirm(self):
        self.assertTrue(self.call(f"/api/job/{self.job}")[1]["confirmable"])
        for source in self.damaged(files=SOURCES):
            with self.subTest(source):
                job = self.call(f"/api/job/{self.job}")[1]
                self.assertEqual(job["confirmable"], {})
                if source == "profile/facts.md":
                    self.assertEqual(job["blocked_lines"], [])
        self.assertTrue(self.call(f"/api/job/{self.job}")[1]["confirmable"])

    def test_profile_says_which_file_and_keeps_workspace_open(self):
        for rel in self.damaged():
            with self.subTest(rel):
                shown = self.call("/api/profile")[1]
                self.assertTrue(shown["unread"])
                self.assertEqual([need["title"] for need in shown["needs"]], [f"{rel} can't be read, since it isn't saved as UTF-8 text."])
                self.assertEqual([step["id"] for step in shown["steps"]], ["tools", "workspace"])
                self.assertNotIn("facts", shown)

    def test_with_search_toml_unreadable_profile_and_workspace_still_open(self):
        for name, damage in DAMAGE.items():
            for rel in self.damaged(damage, ("profile/search.toml",)):
                with self.subTest(name):
                    status, shown = self.call("/api/profile")
                    self.assertEqual((status, shown.get("unread")), (200, True), shown)
                    self.assertIn(rel, shown["needs"][0]["title"])
                    self.assertEqual(self.call("/api/profile/workspace")[0], 200)

    def test_put_back_works_throughout(self):
        for rel in self.damaged(files=(*FIVE, "profile/search.toml")):
            with self.subTest(rel), mock.patch.object(server.secondcopy, "fetch"), \
                    mock.patch.object(backup, "restore", return_value={"restored": "Monday's copy"}) as restored:
                status, data = self.call("/api/profile/restore", {"name": "pyrite-20261210-071500-000000Z.db"})
                self.assertEqual((status, data["restored"]), (200, "Monday's copy"), data)
                restored.assert_called_once()

    def test_doctor_names_each_one_and_where_its_copies_are(self):
        for rel, key in FIVE.items():
            kept = WORKSPACE / "data" / "history" / key
            self.assertFalse(kept.exists())
            for _rel in self.damaged(files=(rel,)):
                with self.subTest(rel):
                    self.assertNotIn("data/history", self.doctor())
                    kept.mkdir(parents=True)
                    self.addCleanup(shutil.rmtree, WORKSPACE / "data" / "history", True)
                    (kept / "20261210T071500Z.md").write_text("An earlier copy.\n", encoding="utf-8")
                    said = self.doctor()
                    self.assertIn(f"TO DO  {rel} can't be read, since it isn't saved as UTF-8 text.", said)
                    self.assertIn("Save it as UTF-8", said)
                    self.assertIn(f"data/history/{key}", said)
        self.assertNotIn("can't be read", self.doctor())

    def test_every_run_that_rests_on_the_facts_is_refused_and_says_why(self):
        with (mock.patch.object(tasks, "_facts_still_example", return_value=False), mock.patch.object(tasks, "IS_EXAMPLE", False),
              mock.patch.object(doctor, "still_blank", return_value=[]), mock.patch.object(doctor, "not_written_yet", return_value=None)):
            for kind in tasks.FROM_FACTS:
                self.assertIsNone(tasks.not_ready(kind))
            for source in self.damaged(files=SOURCES):
                for kind in tasks.FROM_FACTS:
                    with self.subTest(source=source, kind=kind):
                        self.assertIn(f"{source} can't be read", tasks.not_ready(kind) or "")

    def test_a_rewrite_is_refused_before_claude_is_looked_for(self):
        for source in self.damaged(files=SOURCES):
            find, begin = mock.Mock(return_value="claude"), mock.Mock()
            with self.subTest(source), self.assertRaisesRegex(store.UnreadableFile, source):
                claude_code.start_run(self.conn, self.ready, "refresh", refusal=lambda conn, job: None, begin=begin, failed="failed", find=find,
                                      cwd=WORKSPACE, cannot="the draft can't be rewritten", name="Refresh")
            find.assert_not_called()
            begin.assert_not_called()


class RulesThatDontRead(Opens):
    """A rule under [guard] in search.toml that's gone, or a pattern that can't be read, stops no page, and no draft passes
    without it."""
    PATH = PROFILE / "search.toml"
    # Each setting, what's written in its place, and a word of what's said of it.
    BROKEN = (("approved_sources", "", "isn't there"), ("approved_sources", "approved_sources = 'profile/facts.md'", "list"),
              ("unsupported", "", "isn't there"), ("unsupported", "unsupported = ['ISO (26262']", "ISO (26262"),
              ("heading_source", "", "isn't there"), ("heading_source", "heading_source = 3", "3"),
              ("forbidden", "forbidden = ['Blue(bird']", "Blue(bird"), ("forbidden", "forbidden = 'Bluebird'", "list"),
              ("disclaimers", "disclaimers = ['no(t']", "no(t"))

    def broken(self, rows=BROKEN):
        good = self.PATH.read_text(encoding="utf-8")
        head, guard, rest = re.split(r"(?m)^(\[guard\]\n(?:(?!\[).*\n)*)", good, maxsplit=1)
        for key, written, said in rows:
            now, count = re.subn(rf"(?ms)^{key} = (?:\[.*?\]|'[^'\n]*')\n", lambda _m, written=written: f"{written}\n", guard, count=1)
            self.assertEqual(count, 1, key)
            self.PATH.write_text(head + now + rest, encoding="utf-8", newline="")
            try:
                yield key, said
            finally:
                self.PATH.write_text(good, encoding="utf-8", newline="")

    def test_every_page_opens_and_names_the_setting(self):
        pages = ("/api/state", f"/api/job/{self.job}", f"/api/job/{self.ready}", "/api/profile", "/api/profile/workspace", "/api/settings",
                 "/api/profile/tools", "/api/help")
        for key, said in self.broken():
            for page in pages:
                with self.subTest(key=key, said=said, page=page):
                    status, data = self.call(page)
                    self.assertEqual(status, 200, data)
                    if page in ("/api/state", "/api/profile"):
                        shown = [item for item in data["orders" if page == "/api/state" else "needs"]
                                 if f"{key} under [guard]" in f"{item.get('text')} {item.get('title')}"]
                        self.assertEqual(len(shown), 1, shown)
                        self.assertIn(said, f"{shown[0].get('text')} {shown[0].get('title')}")

    def test_no_draft_is_ready_or_becomes_so(self):
        before = tuple(store.get_job(self.conn, self.ready))
        for key, said in self.broken():
            with self.subTest(key=key, said=said):
                state = self.state()
                self.assertEqual(self.kinds(state, self.ready), ["Check again"])
                self.assertFalse([order for order in state["orders"] if order["kind"] == "Send"])
                self.assertIn("profile/search.toml", self.call(f"/api/job/{self.ready}")[1]["changed_since_check"])
                for job in (self.ready, self.job):
                    status, data = self.call(f"/api/job/{job}/action", {"action": "recheck"})
                    self.assertEqual(status, 400, data)
                    self.assertIn(f"{key} under [guard]", data["error"])
                self.assertIn(f"{key} under [guard]", tasks.not_ready(tasks.CLAUDE) or "")
                self.assertIn(f"{key} under [guard]", self.doctor())
        self.assertEqual(tuple(store.get_job(self.conn, self.ready)), before)
        self.assertEqual(self.kinds(self.state(), self.ready), ["Send"])

    def test_with_no_guard_heading_at_all(self):
        good = self.PATH.read_text(encoding="utf-8")
        self.addCleanup(self.PATH.write_text, good, encoding="utf-8", newline="")
        self.PATH.write_text(re.sub(r"(?m)^\[guard\]\n(?:(?!\[).*\n)*", "", good), encoding="utf-8", newline="")
        self.assertEqual(self.kinds(self.state(), self.ready), ["Check again"])
        self.assertIn("[guard]", " ".join(order["text"] for order in self.state()["orders"]))

    def test_a_save_on_profile_says_which_pattern_stops_it(self):
        text = profile.read("facts")
        for key, said in self.broken([row for row in self.BROKEN if "(" in row[1]]):
            with self.subTest(key=key, said=said):
                status, data = self.call("/api/profile/draft", {"step": "skills", "edits": {"add": ["Zigbee"], "drop": []},
                                                                "based_on": profile.versions()})
                self.assertEqual(status, 400, data)
                self.assertIn(f"{key} under [guard]", data["error"])
        self.assertEqual(profile.read("facts"), text)


class TheWayBack(Opens):
    """While one of the profile's files can't be read, History opens the copy it kept of it and puts it back."""

    def setUp(self):
        super().setUp()
        self.good = {key: (PROFILE / Path(rel).name).read_bytes() for rel, key in {**FIVE, "profile/search.toml": "config"}.items()}
        for key, raw in self.good.items():
            profile.keep({key: raw.decode("utf-8")}, "Changed by hand")

    def entry(self, shown, key):
        return next(entry for entry in shown["history"] if entry["key"] == key and entry["reason"] == "Changed by hand")

    def put_back(self, rel, key):
        path, broken = WORKSPACE / rel, (WORKSPACE / rel).read_bytes()
        status, shown = self.call("/api/profile")
        self.assertEqual((status, shown.get("unread")), (200, True), shown)
        entry = self.entry(shown, key)
        status, kept = self.call(f"/api/profile/kept?key={key}&stamp={entry['stamp']}")
        self.assertEqual((status, kept.get("same"), kept.get("unread")), (200, False, True), kept)
        self.assertTrue(kept["diff"])
        self.assertNotIn("\0", "".join(kept["diff"]))
        body = {"key": key, "stamp": entry["stamp"], "based_on": shown["versions"]}
        confirm._asked.clear()  # Only so many are sent in ten minutes.
        # What it held can't be told, so neither can what the copy would let drafts say that it didn't.
        status, asked = self.call("/api/profile/put-back", body)
        self.assertEqual(status, 428, asked)
        self.assertIn(f"{path.name}, which can't be read", asked["changes"][0])
        self.assertEqual(path.read_bytes(), broken)
        status, data = self.call("/api/profile/put-back", {**body, "request_id": asked["request_id"], "code": self.code()})
        self.assertEqual(status, 200, data)
        self.assertEqual(path.read_bytes(), self.good[key])
        # What it replaced is kept as it was, byte for byte, and says so where it's opened.
        stamp = data["history"][0]["stamp"]
        self.assertEqual((profile._history_dir() / key / f"{stamp}{path.suffix}").read_bytes(), broken)
        status, said = self.call(f"/api/profile/kept?key={key}&stamp={stamp}")
        self.assertEqual(status, 404, said)
        self.assertIn("can't be read", said["error"])
        return data

    def test_each_file_and_each_way_to_break_one(self):
        for name, damage in DAMAGE.items():
            for rel in self.damaged(damage, ("profile/facts.md",)):
                with self.subTest(name):
                    self.assertNotIn("unread", self.put_back(rel, "facts"))
        for rel in self.damaged(files=(*FIVE, "profile/search.toml")):
            with self.subTest(rel):
                self.assertNotIn("unread", self.put_back(rel, {**FIVE, "profile/search.toml": "config"}[rel]))

    def test_two_at_once_go_back_one_at_a_time(self):
        for facts in self.damaged(files=("profile/facts.md",)):
            for terms in self.damaged(files=("profile/approved-terms.txt",)):
                self.assertTrue(self.put_back(facts, "facts")["unread"])
                self.assertNotIn("unread", self.put_back(terms, "terms"))

    def test_what_the_save_loosens_in_a_file_that_reads_is_named_too(self):
        # A whole save put back holds search.toml as well, and its rules can be told apart from today's.
        config = self.good["config"].decode("utf-8")
        looser = re.sub(r"(?ms)^unsupported = \[.*?^\]", "unsupported = []", config)
        self.assertNotEqual(looser, config)
        changes = {"facts": self.good["facts"].decode("utf-8"), "config": looser}
        current = {"facts": "\ufffd", "config": config}
        named = confirm.summary({"config": looser}, current)  # facts.md itself still reads here.
        self.assertTrue(named)
        with self.assertRaises(confirm.CodeNeeded) as needed:
            confirm.require(changes, current, {}, unread=("facts",))
        changed = needed.exception.payload["changes"]
        self.assertIn("facts.md, which can't be read", changed[0])
        self.assertEqual(changed[1:], named)

    def test_a_form_from_before_it_changed_is_refused(self):
        for rel in self.damaged(files=("profile/facts.md",)):
            shown = self.call("/api/profile")[1]
            (WORKSPACE / rel).write_bytes(b"Other words.\x96\n")
            status, data = self.call("/api/profile/put-back", {"key": "facts", "stamp": self.entry(shown, "facts")["stamp"], "based_on": shown["versions"]})
            self.assertEqual(status, 409, data)
            self.assertEqual(self.titles, [])

    def test_a_copy_goes_back_over_search_toml_with_a_rule_that_doesnt_read(self):
        path = PROFILE / "search.toml"
        path.write_bytes(self.good["config"].replace(b"forbidden = [", b"forbidden = ['Blue(bird', ", 1))
        shown = self.call("/api/profile")[1]
        body = {"key": "config", "stamp": self.entry(shown, "config")["stamp"], "based_on": shown["versions"]}
        status, asked = self.call("/api/profile/put-back", body)
        self.assertEqual(status, 428, asked)
        status, data = self.call("/api/profile/put-back", {**body, "request_id": asked["request_id"], "code": self.code()})
        self.assertEqual((status, path.read_bytes()), (200, self.good["config"]), data)


class TheReadyPanel(support.ClaudeRun, support.OnThePage):
    """A ready draft's panel says it isn't one to send while a file it was judged by can't be read, as To do does."""

    def test_it_asks_for_a_check_and_i_applied_isnt_first(self):
        checked = checks.check_application(self.folder, CFG, "Acme", "Staff Firmware Engineer")
        self.conn.execute("UPDATE jobs SET check_result = ? WHERE id = ?", (json.dumps({**checked, "ok": True}), self.job))

        def look(page, _dialogs):
            page.wait_for_selector("#drawer:not([hidden]) .job-number")
            return page.evaluate("""() => ({
                status: [...document.querySelectorAll("#drawer dt")].find((el) => el.textContent === "Status").nextElementSibling.textContent,
                first: document.querySelector("#drawer .job-actions .row > .btn").textContent,
                gold: [...document.querySelectorAll("#drawer .job-actions .btn.primary")].map((el) => el.textContent),
                more: [...document.querySelectorAll("#drawer .job-actions .more-menu .btn")].map((el) => el.textContent),
                said: document.querySelector("#drawer").textContent})""")
        seen = self.on_page(look, f"#job-{self.job}")
        self.assertEqual((seen["status"], seen["first"], seen["gold"]), ("Ready to send", "I applied", ["I applied"]))
        facts = self.root / "profile" / "facts.md"
        facts.write_bytes(facts.read_bytes() + b"\x96\n")
        seen = self.on_page(look, f"#job-{self.job}")
        self.assertEqual((seen["status"], seen["first"], seen["gold"]), ("Check again before you send it", "Pass", []))
        self.assertIn("I applied", seen["more"])
        self.assertIn("profile/facts.md can't be read, since it isn't saved as UTF-8 text", seen["said"])
        self.assertNotIn("facts.md changed after the assay passed it", seen["said"])


class NoCallToClaude(support.ClaudeRun):
    """Refresh resume stops before the call when what comes back couldn't be judged (#850), or saved without loss (#811)."""

    def stopped(self, rel, which=refresh.RESUME_KIND):
        path = self.root / rel
        path.write_bytes(path.read_bytes() + b"\x96\n")
        before = {file.name: file.read_bytes() for file in self.folder.iterdir() if file.is_file()}
        self.claude(self.draft + "\n- Wrote more.\n")
        refresh.begin(self.conn, self.job, which)
        self.assertFalse(refresh.run(self.conn, CFG, self.job, claude="claude"))
        self.assertEqual(self.prompts, [], "Claude was asked")
        found = refresh.states(self.conn)[self.job]
        self.assertEqual(found["state"], "failed")
        self.assertIn(f"{rel} can't be read", found["detail"])
        self.assertEqual({name: (self.folder / name).read_bytes() for name in before}, before)

    def test_with_the_fact_bank_unreadable(self):
        self.stopped("profile/facts.md")

    def test_with_another_source_unreadable(self):
        self.stopped("profile/approved-terms.txt")

    def test_draft_again_with_notes_it_would_write_over(self):
        self.stopped(f"{self.rel}/notes.md", refresh.AGAIN_KIND)


class NotesThatDontRead(Damaged):
    def test_they_show_as_far_as_they_read_and_are_marked(self):
        notes = self.folder / "notes.md"
        rel = notes.relative_to(WORKSPACE).as_posix()
        for name, damage in DAMAGE.items():
            with self.subTest(name):
                notes.write_bytes(damage(b"Led the bench work.\n" * 5))
                before = notes.read_bytes()
                status, job = self.call(f"/api/job/{self.job}")
                self.assertEqual(status, 200, job)
                self.assertIn(rel, job["notes_unread"])
                self.assertNotIn("\0", job["notes_md"])
                if name == "one Windows-1252 byte":
                    self.assertEqual(job["notes_md"], "Led the bench work.\n" * 5 + "\ufffd\n")
                self.assertEqual(notes.read_bytes(), before)
        notes.write_text("Led the bench work.\n", encoding="utf-8")
        job = self.call(f"/api/job/{self.job}")[1]
        self.assertEqual((job["notes_md"], job["notes_unread"]), ("Led the bench work.\n", ""))


if __name__ == "__main__":
    unittest.main()
