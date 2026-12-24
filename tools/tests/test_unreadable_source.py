"""An approved source that's there and can't be read is never taken for an empty one (#838): "Do not use" is absolute, so
while facts.md or any other source can't be read, nothing on the page can save, confirm or approve anything unseen."""
import json
import unittest
import unittest.mock as mock

from support import CFG, WORKSPACE

from pyrite import aiusage, checks, claude_code, confirm, pipeline, profile, store, tasks
from test_confirm_line import HONEST, Dashboard

SOURCES = CFG["guard"]["approved_sources"]
KEYS = {path: key for key, path in profile.FILES.items()}
PROFILE = WORKSPACE / "profile"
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


if __name__ == "__main__":
    unittest.main()
