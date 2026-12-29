"""A copy of each backup in a second folder you name, such as one on another drive (#253)."""
import ast
import contextlib
import errno
import io
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
import tomllib
import unittest
import unittest.mock as mock
import zipfile
from contextlib import closing, redirect_stderr, redirect_stdout
from datetime import UTC, datetime, timedelta
from pathlib import Path

import support  # Points PYRITE_HOME at a copy of the example before Pyrite loads.

from pyrite import allowed, backup, cli, gaps, health, options, secondcopy, settings, store, tasks, unenforced
from test_upkeep import EAST, WEST, Workspace, clock_at, zone


class Second(Workspace):
    """A workspace with a search.toml, and a second folder outside it, as on another drive."""

    def setUp(self):
        super().setUp()
        self.config = self.root / "profile" / "search.toml"
        self.config.parent.mkdir()
        self.config.write_bytes((store.EXAMPLE_ROOT / "profile" / "search.toml").read_bytes())
        self.facts = self.config.with_name("facts.md")  # As every workspace has: a zip without one isn't whole (#693).
        self.facts.write_bytes("# Facts\n\nSøren's.\n".encode())
        patcher = mock.patch.object(store, "CONFIG_PATH", self.config)
        patcher.start()
        self.addCleanup(patcher.stop)
        outside = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(outside.cleanup)
        self.drive = Path(outside.name) / "drive"
        self.drive.mkdir()

    def name_it(self, folder=None):
        """Name the folder as the page does."""
        return secondcopy.save({"folder": str(self.drive if folder is None else folder), "version": options.view()["version"]})

    def cfg(self, folder=None):
        return {"backup": {"second_folder": str(folder or self.drive)}}

    def there(self, folder=None):
        return sorted(path.name for path in (folder or self.drive).rglob("pyrite-*.db"))

    def send(self, **kw):
        return secondcopy.send(self.root, self.cfg(), **kw)

    def about(self):
        return secondcopy.about(self.root, self.cfg())


class Copied(Second):
    def test_its_off_until_a_folder_is_named(self):
        backup.make(self.root)
        self.assertEqual(secondcopy.send(self.root, {})["state"], "off")
        self.assertEqual(secondcopy.about(self.root, {})["folder"], "")
        self.assertEqual(self.there(), [])

    def test_a_backup_is_copied_there_whole_and_when_is_said(self):
        made = backup.make(self.root)
        self.assertEqual(self.send()["state"], "copied")
        self.assertEqual(self.there(), [made["name"]])
        copy = next(self.drive.rglob(made["name"]))
        with closing(sqlite3.connect(copy)) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM jobs").fetchone()[0], 1)
        self.assertEqual((self.about()["at"], self.about()["error"]), (made["at"], ""))
        self.assertEqual(self.send()["state"], "copied")  # Already there, so nothing is written again.
        self.assertEqual(self.there(), [made["name"]])

    def test_it_keeps_as_many_there_as_here_each_kind_apart(self):
        daily = backup.make(self.root, "daily")
        self.send()
        with mock.patch.object(backup, "KEEP", 2):
            for _ in range(4):
                backup.make(self.root)
                self.send()
            mine = [copy["name"] for copy in backup.copies(self.root)]
        self.assertEqual(self.there(), sorted(mine))
        self.assertIn(daily["name"], self.there())

    def test_the_copy_just_made_is_the_one_that_goes_whatever_the_dates_say(self):
        """#799: after one dated next year, after a move west, and with the clock behind."""
        now = datetime.now(UTC)
        for before, after in (((WEST, now + timedelta(days=365)), (WEST, now)), ((EAST, now), (WEST, now + timedelta(minutes=5))),
                              ((WEST, now), (WEST, datetime(2020, 1, 1, tzinfo=UTC)))):
            for handed in (True, False):
                with self.subTest(before=before, after=after, handed=handed):
                    with zone(before[0]), clock_at(before[1]):
                        backup.make(self.root)
                        self.send()
                    with zone(after[0]), clock_at(after[1]):
                        made = backup.make(self.root)
                        found = self.send(made=made) if handed else self.send()
                    self.assertEqual(found["state"], "copied")
                    self.assertIn(made["name"], self.there())
                    self.assertEqual(self.about()["at"], made["at"])

    def test_back_up_in_a_terminal_sends_the_copy_it_made(self):
        # The clock was put back a second between the two, so by its date the first is the newer.
        self.name_it()
        now = datetime.now(UTC)
        with clock_at(now):
            backup.make(self.root)
        with clock_at(now - timedelta(seconds=1)), redirect_stdout(io.StringIO()) as said:
            cli.cmd_backup(None)
        (made,) = re.findall(r"pyrite-\S+\.db", said.getvalue().split("Copied it")[0].split("data/backups/")[1])
        self.assertIn(made, self.there())

    def test_older_copies_there_go_by_their_time_and_never_the_one_just_sent(self):
        backup.make(self.root)
        self.send()
        place = next(path for path in self.drive.iterdir() if path.is_dir())
        with mock.patch.object(backup, "KEEP", 2):
            # Named before, in local time: by its text it's the older of the two, and it was made an hour after.
            with zone(WEST), clock_at(datetime(2026, 7, 4, 12, 30, tzinfo=UTC)):
                newer = f"pyrite-{datetime(2026, 7, 4, 12, tzinfo=UTC).astimezone():%Y%m%d-%H%M%S}-000000.db"  # 05:00 there.
                for path in place.glob("pyrite-*.db"):
                    path.rename(place / newer)
                older = "pyrite-20260704-110000-000000Z.db"
                (place / older).write_bytes((place / newer).read_bytes())
                made = backup.make(self.root)
                self.send(made=made)
                self.assertEqual(set(self.there()), {newer, made["name"]})
            with clock_at(datetime(2020, 1, 1, tzinfo=UTC)):
                made = backup.make(self.root)
                self.send(made=made)
                self.assertIn(made["name"], self.there())

    def test_a_newest_copy_dated_ahead_doesnt_keep_health_quiet(self):
        now = datetime.now(UTC)
        with clock_at(now + timedelta(days=365)):
            self.send(made=backup.make(self.root), now=now)
        self.assertRegex(secondcopy.behind(self.root, self.cfg(), now), "ahead of this computer's clock")
        backup.make(self.root)
        self.send()
        self.assertEqual(secondcopy.behind(self.root, self.cfg(), now + timedelta(days=1)), "")

    def test_what_pyrite_copies_before_a_change_stays_here(self):
        mine = backup.make(self.root)
        backup.make(self.root, "auto")
        self.send()
        self.assertEqual(self.there(), [mine["name"]])

    def test_another_workspaces_copies_there_are_never_touched(self):
        others = self.drive / f"pyrite-backups-{self.root.name}"  # The same folder name, as on another computer.
        others.mkdir()
        (others / secondcopy.MARKER).write_text(json.dumps({"id": "someone-else", "workspace": self.root.name}), encoding="utf-8")
        kept = [others / f"pyrite-202001{day:02d}-000000-000000.db" for day in range(1, 29)]
        loose = self.drive / "pyrite-20200101-000000-000000.db"  # And copies someone put there by hand.
        for path in (*kept, loose):
            path.write_bytes(b"theirs")
        for _ in range(3):
            backup.make(self.root)
            self.assertEqual(self.send()["state"], "copied")
        for path in (*kept, loose):
            self.assertEqual(path.read_bytes(), b"theirs")
        self.assertEqual(len(self.there()), len(kept) + 1 + 3)
        self.assertEqual(len([path for path in self.drive.iterdir() if path.is_dir()]), 2)


class Failures(Second):
    """The copy here is made whatever becomes of the second, and what went wrong is said once, plainly."""

    def failed(self, said, **kw):
        before = len(backup.copies(self.root))
        backup.make(self.root)
        found = self.send(**kw)
        self.assertEqual(found["state"], "failed")
        self.assertRegex(found["said"], said)
        self.assertEqual(len(backup.copies(self.root)), before + 1)
        self.assertEqual(self.about()["error"], found["said"])
        self.assertNotRegex(found["said"], r"Errno|Traceback|WinError")
        return found

    def test_a_missing_folder_is_named_and_never_made(self):
        self.drive.rmdir()
        self.failed(r"isn't there\. If it's on a drive, plug it in")
        self.assertFalse(self.drive.exists())

    def test_a_file_in_its_place(self):
        self.drive.rmdir()
        self.drive.write_text("x", encoding="utf-8")
        self.failed("a file, not a folder")

    def test_a_full_drive_keeps_the_copies_it_has_and_leaves_no_half_copy(self):
        backup.make(self.root)
        self.send()
        had = self.there()

        def full(source, target, *args, **kw):
            Path(target).write_bytes(b"half")
            raise OSError(errno.ENOSPC, "No space left on device")
        with mock.patch.object(secondcopy.shutil, "copyfile", full):
            self.failed("is full")
        self.assertEqual(self.there(), had)
        self.assertEqual(list(self.drive.rglob("*.partial*")), [])

    def test_a_read_only_drive(self):
        real = os.mkdir
        for code in (errno.EROFS, errno.EACCES, errno.EPERM):
            def refuse(path, *args, code=code, **kw):
                if Path(path).parent == self.drive:
                    raise OSError(code, "no")
                return real(path, *args, **kw)
            with self.subTest(code=code), mock.patch.object(secondcopy.os, "mkdir", refuse):
                self.failed("can't write in")

    def test_a_drive_too_full_to_begin_on_gathers_no_empty_folders(self):
        real = Path.write_text

        def full(path, *args, **kw):
            if path.name == secondcopy.MARKER:
                raise OSError(errno.ENOSPC, "No space left on device")
            return real(path, *args, **kw)
        with mock.patch.object(Path, "write_text", full):
            for _ in range(3):
                self.failed("is full")
        self.assertEqual(list(self.drive.iterdir()), [])

    def test_a_drive_that_never_answers_holds_nothing_up(self):
        stuck, freed = threading.Event(), threading.Event()
        real = secondcopy.shutil.copyfile

        def hang(*args, **kw):
            stuck.set()
            freed.wait(20)
            return real(*args, **kw)
        with mock.patch.object(secondcopy.shutil, "copyfile", hang):
            self.failed("didn't answer", wait=0.2)
            self.assertTrue(stuck.is_set())
            self.assertEqual(self.send(wait=0.1)["state"], "failed")  # And no second one is started behind it.
            self.assertEqual(sum(thread.name == secondcopy.THREAD for thread in threading.enumerate()), 1)
            freed.set()
            for thread in threading.enumerate():
                if thread.name == secondcopy.THREAD:
                    thread.join(20)
        self.assertEqual(self.about()["error"], "")  # It got there in the end, and says so.
        self.assertTrue(self.there())

    def test_a_drive_that_comes_and_goes(self):
        backup.make(self.root)
        self.send()
        away = self.drive.with_name("unplugged")
        self.drive.rename(away)
        self.failed("isn't there")
        self.drive.mkdir()  # An empty folder where the drive goes, as a mount point is left: not the drive.
        self.failed("aren't in .* any more")
        self.assertEqual(list(self.drive.iterdir()), [])
        self.drive.rmdir()
        away.rename(self.drive)
        self.assertEqual(self.send()["state"], "copied")
        self.assertEqual(self.about()["error"], "")
        self.assertIn(backup.copies(self.root)[0]["name"], self.there())
        # Moved for good: saving the folder again starts over there.
        self.drive.rename(away)
        self.drive.mkdir()
        self.name_it()
        self.assertEqual(self.send()["state"], "copied")

    def test_a_folder_inside_the_workspace_named_by_hand_in_the_file(self):
        inside = self.root / "copies"
        inside.mkdir()
        backup.make(self.root)
        found = secondcopy.send(self.root, self.cfg(inside))
        self.assertEqual(found["state"], "failed")
        self.assertIn("inside your workspace", found["said"])
        self.assertEqual(list(inside.iterdir()), [])

    def test_a_pan_is_over_before_the_second_copy_and_never_fails_for_it(self):
        self.drive.rmdir()
        order = []
        with (mock.patch.object(tasks, "_watch", side_effect=lambda *a: order.append("pan over")),
              mock.patch.object(secondcopy, "send", side_effect=lambda *a, **kw: order.append("second"))):
            tasks._after_pan(None, {})
        self.assertEqual(order, ["pan over", "second"])
        with mock.patch.object(tasks, "_watch"):
            tasks._after_pan(None, self.cfg())
        self.assertEqual(len(backup.copies(self.root)), 1)
        self.assertIn("isn't there", self.about()["error"])

    def test_a_search_toml_with_a_mistake_in_it_stops_no_backup_or_put_back(self):
        self.config.write_text("[run\n", encoding="utf-8")
        self.assertEqual(secondcopy.config(), {})
        self.assertEqual(secondcopy.about(self.root)["folder"], "")

    def test_state_that_cant_be_read_or_written_stops_nothing(self):
        backup.make(self.root)
        (self.root / secondcopy.STATE).write_text("not json", encoding="utf-8")
        self.assertEqual(self.send()["state"], "copied")
        with mock.patch.object(secondcopy.util, "write_atomic", side_effect=PermissionError("no")):
            backup.make(self.root)
            self.assertIn(self.send()["state"], ("copied", "failed"))


class Files(Second):
    """profile/ and applications/ go with each backup, in one zip beside it."""

    def setUp(self):
        super().setUp()
        self.draft = self.root / "applications" / "2026-12-acme" / "resume.md"
        self.draft.parent.mkdir(parents=True)
        self.draft.write_text("# Alex\n", encoding="utf-8")

    def zips(self):
        return sorted(self.drive.rglob("*.zip"))

    def inside(self, path):
        with zipfile.ZipFile(path) as found:
            return found.namelist()

    def test_both_folders_are_in_it_whole(self):
        made = backup.make(self.root)
        self.send()
        (path,) = self.zips()
        self.assertEqual(path.name, made["name"].replace(".db", "-files.zip"))
        with zipfile.ZipFile(path) as found:
            self.assertIsNone(found.testzip())
            self.assertEqual(set(found.namelist()), {"profile/search.toml", "profile/facts.md", "applications/2026-12-acme/resume.md"})
            self.assertEqual(found.read("profile/facts.md").decode("utf-8"), "# Facts\n\nSøren's.\n")

    def test_logins_leftovers_and_links_out_of_the_workspace_stay_out(self):
        for name in ("imap.env", ".env", "search.previous.toml", "~$resume.docx", "x.tmp"):
            (self.root / "profile" / name).write_text("secret", encoding="utf-8")
        outside = self.drive.parent / "outside.txt"
        outside.write_text("not yours to take", encoding="utf-8")
        with contextlib.suppress(OSError):  # Windows makes links only for some accounts.
            (self.root / "profile" / "link.txt").symlink_to(outside)
        backup.make(self.root)
        self.send()
        with zipfile.ZipFile(self.zips()[0]) as found:
            self.assertEqual(sorted(found.namelist()), ["applications/2026-12-acme/resume.md", "profile/facts.md", "profile/search.toml"])

    def decide(self):
        """One of each thing you decide on the dashboard that's kept in data/ and not in the database."""
        allowed.allow(1, "It runs long.", "fine for this one")
        gaps._save_answers([{"id": "robotics", "answer": "dismissed", "keys": [["robotics"]], "at": store.now()}])
        unenforced._path().write_text(json.dumps({"whitelisted": [{"line": "No sales work", "reason": "rarely asked", "at": store.now()}]}), encoding="utf-8")
        kept = self.root / "data" / "history" / "facts" / "20261201T070000000000Z.md"
        kept.parent.mkdir(parents=True)
        kept.write_text("# Facts, before\n", encoding="utf-8")

    def test_what_you_decided_is_in_it_and_comes_back_in_a_new_workspace(self):
        """#793."""
        self.decide()
        for name in ("confirm-code.json", "second-backup.json", "browser/Cookies", "market/wages.csv", "imap.env", "history/.env"):
            path = self.root / "data" / name
            path.parent.mkdir(exist_ok=True)
            path.write_text("stays here", encoding="utf-8")
        backup.make(self.root)
        self.assertEqual(self.send()["state"], "copied")
        self.assertEqual({name for name in self.inside(self.zips()[0]) if name.startswith("data/")},
                         {"data/allowed-findings.json", "data/gap-answers.json", "data/unenforced-reviewed.json",
                          "data/history/facts/20261201T070000000000Z.md"})
        new = self.drive.parent / "new-workspace"
        with zipfile.ZipFile(self.zips()[0]) as found:
            found.extractall(new)
        with mock.patch.object(store, "ROOT", new):
            self.assertEqual(allowed.sort_out({"warnings": ["It runs long."]}, 1)["warnings"], [])
            self.assertEqual([(row["id"], row["answer"]) for row in gaps.answers()], [("robotics", "dismissed")])
            self.assertEqual([row["line"] for row in unenforced.whitelisted()], ["No sales work"])

    def test_a_decision_that_cant_be_read_is_named(self):
        self.decide()
        real = Path.read_bytes

        def locked(path):
            if path.name == "allowed-findings.json":
                raise PermissionError(errno.EACCES, "in use")
            return real(path)
        backup.make(self.root)
        with mock.patch.object(Path, "read_bytes", locked):
            self.assertIn("missing data/allowed-findings.json, which couldn't be read", self.send()["said"])

    def test_a_zip_with_decisions_and_one_without_take_each_others_place(self):
        """An older Pyrite's zip has none, and neither has one from a workspace where none is made yet."""
        backup.make(self.root)
        for gone in (False, True):
            with self.subTest(gone=gone):
                if gone:
                    for name in ("allowed-findings.json", "gap-answers.json", "unenforced-reviewed.json"):
                        (self.root / "data" / name).unlink()
                else:
                    self.send()
                    self.decide()
                self.name_it()  # Forgets which zip was whole, so the same backup's is made again.
                self.assertEqual(self.send()["state"], "copied")
                (path,) = self.zips()
                self.assertEqual("data/allowed-findings.json" in self.inside(path), not gone)

    # What else Pyrite writes in data/, and why the zip hasn't got it. The browser profile and the code never go in.
    STAYS = {
        "pyrite.db": "it's beside the zip, copied whole", "backups": "copies of the database",
        "daily-backup-failed.txt": "this computer's own", "second-backup.json": "this computer's own",
        "browser": "your sign-ins to Workday sites", "confirm-code.json": "a code that lasts minutes",
        "moving-draft.json": "a tidy that's under way", "resume-offer.json": "a question you haven't answered yet",
        "setting-up.json": "a setup that's under way", "setup-done.json": "worked out again from the profile",
        "market": "downloaded or looked up again", "places": "downloaded again", "prices": "downloaded again",
        "culture": "looked up again", "local-taxes.json": "looked up again", "skill-ages.json": "looked up again",
        "work-search-rules.json": "looked up again", "stop-{}-{}.tmp": "a stop asked of one run, over with it",
        "update-lacks-a-package": "this computer's own",
    }

    def test_everything_written_in_data_is_in_the_zip_or_listed_as_left_out(self):
        found = {}
        for source in sorted((store.CODE_ROOT / "tools" / "pyrite").glob("*.py")):
            tree = ast.parse(source.read_text(encoding="utf-8"))
            constants = {node.targets[0].id: node.value.value for node in tree.body if isinstance(node, ast.Assign)
                         and isinstance(node.targets[0], ast.Name) and isinstance(node.value, ast.Constant)}
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and (named := re.fullmatch(r"data/([\w-][\w.-]*)(/\S*)?", node.value)):
                    found[named[1]] = source.name
                elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div) and re.search(r"(/ 'data'|^Path\('data'\))$", ast.unparse(node.left)):
                    # A name for each run, such as NAME.format(task), is listed as it's written, with its {}.
                    pattern = node.right.func.value if isinstance(node.right, ast.Call) and isinstance(node.right.func, ast.Attribute) and node.right.func.attr == "format" else node.right
                    name = pattern.value if isinstance(pattern, ast.Constant) else constants.get(ast.unparse(pattern))
                    self.assertIsInstance(name, str, f"{source.name}:{node.lineno} names a file in data/ in a way this can't read")
                    found[name] = source.name
        packed = {name.removeprefix("data/") for name in secondcopy.DECISIONS}
        self.assertEqual(packed & set(self.STAYS), set())
        self.assertEqual({name: source for name, source in found.items() if name not in packed | set(self.STAYS)}, {},
                         "Add it to secondcopy.DECISIONS if it holds what someone decided, or to STAYS with why not.")
        self.assertEqual((packed | set(self.STAYS)) - set(found), set(), "Nothing writes these any more")

    def test_what_you_decided_is_said_wherever_the_zip_is(self):
        self.assertIn(secondcopy.DECIDED, (Path(secondcopy.__file__).parent / "static" / "profile" / "workspace.js").read_text(encoding="utf-8"))
        with mock.patch.object(secondcopy, "_bring", return_value={"error": ""}), mock.patch.object(secondcopy, "_begun", return_value={}), \
                mock.patch.object(secondcopy, "_keep"):
            said = secondcopy.send(self.root, {"backup": {"second_folder": "/x"}}, made={"name": "x"})
        self.assertIn(secondcopy.DECIDED, said["said"])

    def test_both_pages_name_what_is_in_it(self):
        for page in ("upkeep.md", "privacy.md"):
            text = (store.CODE_ROOT / "docs" / page).read_text(encoding="utf-8")
            for name in secondcopy.DECISIONS:
                with self.subTest(page=page, name=name):
                    self.assertIn(f"`{name}", text)

    def test_the_newest_zips_are_kept_by_their_time_not_their_names_text(self):
        backup.make(self.root)
        self.send()
        (first,) = self.zips()
        with zone(WEST):
            older = [f"pyrite-20260704-{hour}0000-000000Z-files.zip" for hour in (10, 11)]
            # Named before, in local time: 05:00 there.
            newer = f"pyrite-{datetime(2026, 7, 4, 12, tzinfo=UTC).astimezone():%Y%m%d-%H%M%S}-000000-files.zip"
            for name in (*older, newer):
                (first.parent / name).write_bytes(first.read_bytes())
            first.unlink()
            with clock_at(datetime(2026, 7, 4, 12, 30, tzinfo=UTC)):
                made = backup.make(self.root)
                self.send(made=made)
        self.assertEqual({path.name for path in self.zips()}, {older[1], newer, made["name"][:-3] + "-files.zip"})

    def test_the_newest_few_are_kept(self):
        for _ in range(secondcopy.KEEP_FILES + 2):
            made = backup.make(self.root)
            self.send()
        self.assertEqual(len(self.zips()), secondcopy.KEEP_FILES)
        self.assertTrue(self.zips()[-1].name.startswith(made["name"][:-3]))

    def test_a_file_that_cant_be_read_is_named_and_the_rest_go(self):
        real = Path.read_bytes

        def locked(path):
            if path == self.draft:
                raise PermissionError(errno.EACCES, "in use")
            return real(path)
        backup.make(self.root)
        with mock.patch.object(Path, "read_bytes", locked):
            found = self.send()
        self.assertEqual(found["state"], "failed")
        self.assertIn("applications/2026-12-acme/resume.md", found["said"])
        self.assertNotIn("can't write", found["said"])
        with zipfile.ZipFile(self.zips()[0]) as zipped:
            self.assertIn("profile/facts.md", zipped.namelist())
        self.assertTrue(self.about()["at"])
        self.assertEqual(self.send()["state"], "copied")  # Tried again, whole this time.
        with zipfile.ZipFile(self.zips()[0]) as zipped:
            self.assertIn("applications/2026-12-acme/resume.md", zipped.namelist())

    def test_a_drive_that_fills_up_on_the_zip_keeps_the_database_copy(self):
        backup.make(self.root)
        with mock.patch.object(secondcopy.zipfile, "ZipFile", side_effect=OSError(errno.ENOSPC, "full")):
            self.assertIn("is full", self.send()["said"])
        self.assertEqual(len(self.there()), 1)
        self.assertTrue(self.about()["at"])
        self.assertEqual((self.zips(), list(self.drive.rglob("*.partial*"))), ([], []))


    def test_a_folder_that_cant_be_listed_is_named_as_a_file_is(self):
        # Even root can list anything, so the refusal is put in, as Windows gives it.
        real, shut = os.scandir, self.draft.parent

        def scan(path="."):
            if Path(path) == shut:
                raise PermissionError(errno.EACCES, "Access is denied", str(path))
            return real(path)
        backup.make(self.root)
        with mock.patch.object(secondcopy.os, "scandir", scan):
            found = self.send()
        self.assertEqual(found["state"], "failed")
        self.assertIn("missing applications/2026-12-acme/, which couldn't be read", found["said"])
        self.assertEqual(self.about()["whole"], "")
        self.assertEqual(self.send()["state"], "copied")  # Tried again, whole this time.
        self.assertIn("applications/2026-12-acme/resume.md", self.inside(self.zips()[0]))
        self.assertTrue(self.about()["whole"])

    @unittest.skipUnless(sys.platform == "linux", "Only Linux keeps a name that isn't text")
    def test_a_name_that_isnt_text_costs_its_own_file_and_no_other(self):
        with open(os.fsencode(self.draft.parent) + b"/caf\xe9.txt", "w", encoding="utf-8"):
            pass
        backup.make(self.root)
        self.assertRegex(self.send()["said"], r"missing applications/2026-12-acme/caf.\.txt")
        self.assertIn("applications/2026-12-acme/resume.md", self.inside(self.zips()[0]))
        self.assertTrue(self.about()["error"])

    def test_a_workspace_with_no_applications_yet_is_whole(self):
        self.draft.unlink()
        self.draft.parent.rmdir()
        self.draft.parent.parent.rmdir()
        backup.make(self.root)
        self.assertEqual(self.send()["state"], "copied")

    def test_a_zip_with_no_fact_bank_is_said_and_never_pushes_out_the_last_that_has_it(self):
        def gone():
            self.facts.unlink()

        def emptied():
            self.facts.write_bytes(b"")

        def folder_gone():
            for path in self.facts.parent.iterdir():
                path.unlink()
            self.facts.parent.rmdir()
        for lose in (gone, emptied, folder_gone):
            with self.subTest(lose.__name__):
                self.facts.write_bytes(b"# Facts\n")
                backup.make(self.root)
                self.assertEqual(self.send()["state"], "copied")
                whole, day = self.zips()[-1], self.about()["whole"]
                lose()
                for _ in range(secondcopy.KEEP_FILES + 2):
                    backup.make(self.root)
                    found = self.send()
                    self.assertEqual(found["state"], "failed")
                    self.assertRegex(found["said"], r"no fact bank.*profile/facts\.md is missing or empty")
                self.assertIn(whole, self.zips())
                self.assertEqual(self.about()["whole"], day)
                self.assertEqual(len(self.zips()), secondcopy.KEEP_FILES + 1)
                self.assertIn("applications/2026-12-acme/resume.md", self.inside(self.zips()[-1]))  # What there is still goes.
        # Once it's back, the next is whole, and the old one can go.
        self.facts.parent.mkdir()
        self.facts.write_bytes(b"# Facts\n")
        for _ in range(secondcopy.KEEP_FILES):
            backup.make(self.root)
            self.assertEqual(self.send()["state"], "copied")
        self.assertEqual(len(self.zips()), secondcopy.KEEP_FILES)
        self.assertNotIn(whole, self.zips())

    def applied(self, *names):
        """Jobs on record as sent, each with a copy of its resume in its folder's sent/."""
        with closing(store.connect(self.db)) as conn:
            for name in names:
                sent = self.root / "applications" / name / "sent"
                sent.mkdir(parents=True)
                (sent / "resume.md").write_text(name, encoding="utf-8")
                conn.execute("INSERT INTO jobs (source_key, source_id, company, title, first_seen, last_seen, status, status_changed_at, "
                             "app_folder, applied_at, sent_files) VALUES ('t', ?, 'Acme', 'Engineer', '', '', 'applied', '', ?, '2026-12-01', ?)",
                             (name, f"applications/{name}", json.dumps({"resume.md": "print"})))
            conn.commit()

    def test_a_zip_without_what_you_sent_says_so_and_never_pushes_out_the_last_that_has_it(self):
        """#720: applications/, or one sent job's folder in it, gone from the workspace."""
        self.applied("2026-12-quill", "2026-12-kestrel")
        apps, away = self.root / "applications", self.drive.parent / "away"
        for gone, said in ((apps, r"what you sent for 2 jobs, in applications/2026-12-kestrel/ and 1 more"),
                           (apps / "2026-12-quill", r"what you sent for 1 job, in applications/2026-12-quill/, "),
                           (apps / "2026-12-quill" / "sent" / "resume.md", r"what you sent for 1 job, in applications/2026-12-quill/, ")):
            with self.subTest(gone.name):
                backup.make(self.root)
                self.assertEqual(self.send()["state"], "copied")
                whole, day = self.zips()[-1], self.about()["whole"]
                gone.rename(away)
                self.name_it()  # Forgets which zip was whole, so the zips themselves have to say.
                for _ in range(secondcopy.KEEP_FILES + 2):
                    backup.make(self.root)
                    found = self.send()
                    self.assertEqual(found["state"], "failed")
                    self.assertRegex(found["said"], said)
                self.assertIn(whole, self.zips())
                self.assertEqual(len(self.zips()), secondcopy.KEEP_FILES + 1)
                self.assertNotEqual(self.about()["whole"], self.about()["at"], day)
                away.rename(gone)
                for _ in range(secondcopy.KEEP_FILES):
                    backup.make(self.root)
                    self.assertEqual(self.send()["state"], "copied")
                self.assertNotIn(whole, self.zips())

    def test_what_you_meant_to_be_gone_is_never_said_again_and_the_rest_still_is(self):
        """#734: a sent job's folder deleted on purpose, or an empty file among what was sent, was said with every backup."""
        self.applied("2026-12-quill", "2026-12-kestrel", "2026-12-tern")
        backup.make(self.root)
        self.assertEqual(self.send()["state"], "copied")
        whole, = self.zips()
        (self.root / "applications/2026-12-quill/sent/resume.md").unlink()
        (self.root / "applications/2026-12-kestrel/sent/resume.md").write_bytes(b"")
        backup.make(self.root)
        self.assertIn("what you sent for 2 jobs", self.send()["said"])
        kestrel, quill = self.about()["gone"]
        self.assertEqual((kestrel["folder"], quill["folder"]), ("applications/2026-12-kestrel", "applications/2026-12-quill"))
        secondcopy.meant_to_be_gone(self.root, **quill)
        self.assertEqual(self.about()["gone"], [kestrel])
        self.assertIn("what you sent for 1 job, in applications/2026-12-kestrel/", self.send()["said"])
        with self.assertRaisesRegex(ValueError, "settled already"):
            secondcopy.meant_to_be_gone(self.root, **quill)
        secondcopy.meant_to_be_gone(self.root, **kestrel)
        for _ in range(secondcopy.KEEP_FILES + 1):
            backup.make(self.root)
            self.assertEqual(self.send()["state"], "copied")
            self.assertEqual(self.about()["whole"], self.about()["at"])
        self.assertIn(whole, self.zips(), "the last zip that has them stays")
        self.name_it("")
        self.name_it()  # Naming the folder again asks nothing twice, and nor does a tidy that moves it.
        self.assertEqual(self.send()["state"], "copied")
        shutil.rmtree(self.root / "applications/2026-12-tern")
        backup.make(self.root)
        self.assertIn("in applications/2026-12-tern/", self.send()["said"])

    def test_the_last_zip_with_applications_in_it_is_kept_though_nothing_was_sent(self):
        backup.make(self.root)
        self.send()
        (last,) = self.zips()
        self.draft.unlink()
        for _ in range(secondcopy.KEEP_FILES + 2):
            backup.make(self.root)
            self.send()
        self.assertIn(last, self.zips())
        self.assertEqual(len(self.zips()), secondcopy.KEEP_FILES + 1)

    def test_each_thing_gone_keeps_the_newest_zip_that_has_it(self):
        self.applied("2026-12-quill", "2026-12-kestrel")
        backup.make(self.root)
        self.send()
        (both,) = self.zips()
        (self.root / "applications/2026-12-quill/sent/resume.md").unlink()
        backup.make(self.root)
        self.send()
        with_facts = self.zips()[-1]
        self.facts.unlink()
        for _ in range(secondcopy.KEEP_FILES + 2):
            backup.make(self.root)
            found = self.send()
        self.assertRegex(found["said"], "no fact bank.*what you sent for 1 job")
        self.assertEqual(self.zips()[:2], [both, with_facts])
        self.assertEqual(len(self.zips()), secondcopy.KEEP_FILES + 2)

    def test_the_same_backup_sent_again_without_what_you_sent_leaves_its_whole_zip(self):
        self.applied("2026-12-quill")
        backup.make(self.root)
        self.send()
        (self.root / "applications/2026-12-quill/sent/resume.md").unlink()
        self.name_it()
        self.assertIn("what you sent", self.send()["said"])
        self.assertIn("applications/2026-12-quill/sent/resume.md", self.inside(self.zips()[0]))

    def test_a_record_that_cant_be_read_stops_no_zip(self):
        self.applied("2026-12-quill")
        with closing(store.connect(self.db)) as conn:
            conn.execute("UPDATE jobs SET sent_files = '[1'")
            conn.commit()
        backup.make(self.root)
        self.assertEqual(self.send()["state"], "copied")
        with mock.patch.object(secondcopy.sqlite3, "connect", side_effect=sqlite3.OperationalError("locked")):
            self.assertEqual(secondcopy._sent_files(self.db), {})

    def test_the_last_whole_zip_is_kept_while_the_ones_after_it_miss_a_file(self):
        backup.make(self.root)
        self.send()
        (whole,) = self.zips()
        real = Path.read_bytes

        def locked(path):
            if path == self.draft:
                raise PermissionError(errno.EACCES, "in use")
            return real(path)
        with mock.patch.object(Path, "read_bytes", locked):
            for _ in range(secondcopy.KEEP_FILES + 1):
                backup.make(self.root)
                self.assertEqual(self.send()["state"], "failed")
        self.assertIn(whole, self.zips())

    def test_the_same_backup_sent_again_without_a_fact_bank_leaves_its_whole_zip(self):
        backup.make(self.root)
        self.send()
        self.facts.unlink()
        self.name_it()  # Saving the folder again starts over there, so what was whole isn't known any more.
        self.assertIn("no fact bank", self.send()["said"])
        self.assertIn("profile/facts.md", self.inside(self.zips()[0]))

    def test_a_zip_there_that_cant_be_opened_counts_for_nothing(self):
        backup.make(self.root)
        self.send()
        (whole,) = self.zips()
        self.facts.unlink()
        for _ in range(secondcopy.KEEP_FILES + 1):
            backup.make(self.root)
            self.send()
            self.zips()[-1].write_bytes(b"not a zip")
        self.assertIn(whole, self.zips())

    def test_the_zips_day_is_kept_apart_from_the_databases(self):
        first = backup.make(self.root)
        self.send()
        second = backup.make(self.root)
        with mock.patch.object(secondcopy.zipfile, "ZipFile", side_effect=OSError(errno.ENOSPC, "full")):
            self.assertIn("The zip wasn't made.", self.send()["said"])
        self.assertEqual((self.about()["at"], self.about()["whole"]), (second["at"], first["at"]))


class Named(Second):
    def test_naming_one_writes_one_line_and_emptying_it_takes_it_out(self):
        before = tomllib.loads(self.config.read_text(encoding="utf-8"))
        self.name_it()
        now = tomllib.loads(self.config.read_text(encoding="utf-8"))
        self.assertEqual(now.pop("backup"), {"second_folder": str(self.drive)})
        self.assertEqual(now, {key: value for key, value in before.items() if key != "backup"})
        self.name_it("")
        self.assertEqual(secondcopy.named(store.load_config()), "")

    def test_what_naming_one_refuses(self):
        inside, own = self.root / "data", self.drive / "pyrite-backups-x"
        own.mkdir()
        (own / secondcopy.MARKER).write_text('{"id": "x"}', encoding="utf-8")
        link = self.drive / "link"
        cases = [("backups", "whole path"), (str(self.drive / "nothing"), "isn't there"), (str(self.root), "inside your workspace"),
                 (str(inside), "inside your workspace"), (str(store.CODE_ROOT / "docs"), "Pyrite's own folder"),
                 (str(own), "Name the folder it's in"), ("x\ny", "one line"), (["a"], "path"), ("/" + "a" * 2000, "long")]
        try:
            link.symlink_to(inside, target_is_directory=True)
            cases.append((str(link), "inside your workspace"))
        except OSError:
            pass  # Windows makes links only for some accounts.
        text = self.config.read_bytes()
        for folder, said in cases:
            with self.subTest(folder=str(folder)[:60]), self.assertRaisesRegex(ValueError, said):
                secondcopy.save({"folder": folder, "version": options.view()["version"]})
        self.assertEqual(self.config.read_bytes(), text)

    def test_a_path_pasted_with_quotes_or_a_tilde(self):
        self.name_it(f'"{self.drive}"')
        self.assertEqual(secondcopy.named(store.load_config()), str(self.drive))
        with mock.patch.dict(os.environ, {"HOME": str(self.drive.parent), "USERPROFILE": str(self.drive.parent)}):
            self.name_it("~/drive")
            backup.make(self.root)
            self.assertEqual(secondcopy.send(self.root, store.load_config())["state"], "copied")

    def test_a_stale_form_is_refused(self):
        version = options.view()["version"]
        self.name_it()
        with self.assertRaises(settings.Conflict):
            secondcopy.save({"folder": "", "version": version})

    def test_the_file_must_name_it_as_text(self):
        self.assertIn("second_folder under [backup]", " ".join(store.config_problems({"backup": {"second_folder": 3}})))
        self.assertIn("[backup]", " ".join(store.config_problems({"backup": "D:/"})))
        self.assertEqual(secondcopy.named({"backup": "D:/"}), "")

    def test_its_not_on_the_settings_tab(self):
        shown = {field["id"] for section in options.SECTIONS for panel in section["panels"] for field in panel["fields"]}
        self.assertNotIn("backup.second_folder", shown)

    def test_the_demo_saves_none(self):
        with mock.patch.object(store, "IS_EXAMPLE", True), self.assertRaisesRegex(ValueError, "demo"):
            self.name_it()


class PutBack(Second):
    def test_after_a_lost_disk_a_new_workspace_can_put_one_back(self):
        old = backup.make(self.root)
        self.send()
        with closing(store.connect()) as conn:
            self.add(conn, "2")
            conn.commit()
        for path in (self.root / backup.FOLDER).iterdir():
            path.unlink()
        (self.root / secondcopy.STATE).unlink()  # Another workspace, as far as anything here says.
        found = secondcopy.there(self.cfg())
        self.assertEqual([(copy["name"], copy["workspace"]) for copy in found], [(old["name"], self.root.name)])
        secondcopy.fetch(self.root, self.cfg(), old["name"])
        done = backup.restore(self.root, old["name"])
        self.assertEqual((done["restored"], self.ids()), (old["name"], ["1"]))

    def test_only_a_copys_own_name_is_fetched(self):
        backup.make(self.root)
        self.send()
        (self.drive / "secret.db").write_bytes(b"x")
        for name in ("../secret.db", "secret.db", "", None):
            with self.subTest(name=name):
                secondcopy.fetch(self.root, self.cfg(), name)  # Left to backup.restore() to refuse.
        self.assertEqual(len(list((self.root / backup.FOLDER).iterdir())), 1)

    def test_a_folder_that_isnt_there_says_so(self):
        self.drive.rmdir()
        with self.assertRaisesRegex(ValueError, "isn't there"):
            secondcopy.there(self.cfg())


class Said(Second):
    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                cli.main(list(args))
            except SystemExit as stop:
                return stop.code, out.getvalue(), err.getvalue()
        return 0, out.getvalue(), err.getvalue()

    def test_in_a_terminal(self):
        self.name_it()
        code, out, err = self.run_cli("backup")
        self.assertEqual((code, err), (0, ""))
        self.assertIn(str(self.drive), out)
        name = backup.copies(self.root)[0]["name"]
        (self.root / backup.FOLDER / name).unlink()
        self.assertIn(name, self.run_cli("restore")[1])
        self.assertIn(self.run_cli("restore", name)[0], (0, None))
        self.assertTrue((self.root / backup.FOLDER / name).is_file())

    def test_a_failure_is_said_once_and_the_backup_still_counts(self):
        self.name_it()
        self.drive.rmdir()
        code, out, err = self.run_cli("backup")
        self.assertEqual(code, 0)
        self.assertIn("Copied data/pyrite.db to", out)
        self.assertEqual((out + err).count("isn't there"), 1)

    def test_health_says_so_only_once_its_been_two_weeks(self):
        # A drive you plug in now and then isn't a fault each day it's away.
        backup.make(self.root)
        now = datetime.now(UTC)
        self.send(now=now)
        self.assertEqual(health._backup(self.root, now, None, self.cfg())["state"], health.OK)
        self.drive.rename(self.drive.with_name("away"))
        self.assertEqual(self.send(now=now + timedelta(days=1))["state"], "failed")
        self.assertEqual(health._backup(self.root, now + timedelta(days=1), None, self.cfg())["state"], health.OK)
        late = now + timedelta(days=backup.FRESH_DAYS + 1)
        with mock.patch.object(backup, "latest", return_value=late):
            found = health._backup(self.root, late, None, self.cfg())
            self.assertEqual((found["state"], found["cause"]), (health.WARN, "second"))
            self.assertIn("second folder", found["detail"])
            self.assertEqual(health._backup(self.root, late, None, {})["state"], health.OK)


    def test_health_says_its_the_zip_once_none_has_been_whole_for_two_weeks(self):
        full = mock.patch.object(secondcopy.zipfile, "ZipFile", side_effect=OSError(errno.ENOSPC, "full"))
        start = datetime.now(UTC)

        def on(day):
            """That day's backup, sent, and what health says of it."""
            now = start + timedelta(days=day)

            class Clock(datetime):
                @classmethod
                def now(cls, tz=None):
                    return now.astimezone(tz) if tz else now.astimezone().replace(tzinfo=None)
            with mock.patch.object(backup, "datetime", Clock):
                backup.make(self.root, "daily")
            self.send(now=now)
            return health._backup(self.root, now, None, self.cfg())
        for had_one in (False, True):
            with self.subTest(had_one=had_one):
                if had_one:
                    start += timedelta(days=30)
                    self.assertEqual(on(0)["state"], health.OK)
                with full:
                    for day in range(1 if had_one else 0, backup.FRESH_DAYS + 1):
                        self.assertEqual(on(day)["state"], health.OK, day)
                    found = on(backup.FRESH_DAYS + 1)
                self.assertEqual((found["state"], found["cause"]), (health.WARN, "second"))
                self.assertRegex(found["detail"], rf"whole zip of profile/ and applications/{f'.*is from {start.astimezone():%b} {start.astimezone().day}' if had_one else ''}")
                self.assertIn("is full", found["detail"])
        self.assertEqual(on(backup.FRESH_DAYS + 2)["state"], health.OK)


class Page(Second, support.OnThePage):
    """The Workspace and backup section, in a browser."""

    def setUp(self):
        super().setUp()
        self.conn = store.connect()
        self.addCleanup(self.conn.close)

    def panel(self, page):
        return page.locator("section[aria-label='A second folder']")

    def test_naming_a_folder_copies_the_newest_backup_there_and_says_when(self):
        made = backup.make(self.root)

        def look(page, dialogs):
            panel = self.panel(page)
            panel.locator("input").fill(str(self.drive))
            panel.locator("button", has_text="Save").click()
            panel.get_by_text("The newest copy there is from").wait_for()
            panel.locator("button", has_text="Show what's there").click()
            panel.locator("li").wait_for()
            return panel.locator("li").all_inner_texts()
        items = self.on_page(look, "#profile/workspace")
        self.assertEqual(len(items), 1)
        self.assertIn(made["name"], items[0])
        self.assertEqual(self.there(), [made["name"]])

    def test_back_up_now_says_once_when_the_second_copy_failed(self):
        self.name_it()
        self.drive.rmdir()

        def look(page, dialogs):
            page.locator("button", has_text="Back up now").click()
            self.panel(page).get_by_text("isn't there").wait_for()
            # A moment later it's repeated for screen readers, outside what's on the page, which isn't said twice.
            page.locator("#said", has_text="isn't there").wait_for(state="attached")
            seen = "\n".join(page.locator("body > :not(#said, script)").all_inner_texts())
            return seen, page.locator("section[aria-label='Copies'] li").count()
        text, copies = self.on_page(look, "#profile/workspace")
        self.assertEqual(copies, 1)
        self.assertEqual(text.count("isn't there"), 1)

    def test_the_day_of_the_last_whole_zip_is_given_when_the_newest_copy_has_none(self):
        self.name_it()

        def look(page, dialogs):
            with page.expect_response("**/api/profile/backup/second"):
                page.locator("button", has_text="Back up now").click()
            self.panel(page).get_by_text("The newest copy there is from").wait_for()  # Not while it's still copying.
            return self.panel(page).inner_text()
        full = mock.patch.object(secondcopy.zipfile, "ZipFile", side_effect=OSError(errno.ENOSPC, "full"))
        with full:
            self.assertIn("It has no whole zip yet.", self.on_page(look, "#profile/workspace"))
        self.assertNotIn("whole zip", self.on_page(look, "#profile/workspace"))
        with full:
            self.assertIn("The last whole zip is from", self.on_page(look, "#profile/workspace"))

    def test_one_deleted_on_purpose_is_settled_with_one_key(self):
        Files.applied(self, "2026-12-quill", "2026-12-kestrel")
        self.name_it()
        shutil.rmtree(self.root / "applications")

        def look(page, dialogs):
            page.set_viewport_size({"width": 390, "height": 844})
            page.locator("button", has_text="Back up now").click()
            panel = self.panel(page)
            button = panel.get_by_role("button", name="It's meant to be gone: applications/2026-12-kestrel")
            button.focus()
            page.keyboard.press("Enter")
            button.wait_for(state="detached")
            left = panel.locator(".callout").inner_text(), page.evaluate("() => document.activeElement.getAttribute('aria-label')")
            fits = page.evaluate("() => document.body.scrollWidth <= innerWidth")
            page.keyboard.press("Enter")
            panel.locator(".callout").wait_for(state="detached")
            return left, fits, page.evaluate("() => document.activeElement.getAttribute('aria-label')")
        (said, focus), fits, last = self.on_page(look, "#profile/workspace")
        self.assertIn("what you sent for 1 job, in applications/2026-12-quill/", said)
        self.assertEqual((focus, fits, last), ("It's meant to be gone: applications/2026-12-quill", True, "Second folder"))

    def test_a_refusal_is_said_beside_the_box_and_what_was_typed_stays(self):
        def look(page, dialogs):
            panel = self.panel(page)
            panel.locator("input").fill("backups")
            panel.locator("input").press("Enter")
            panel.locator(".error", has_text="whole path").wait_for()
            return panel.locator("input").input_value()
        self.assertEqual(self.on_page(look, "#profile/workspace"), "backups")

    def test_put_back_works_from_a_copy_thats_only_there(self):
        self.name_it()
        made = backup.make(self.root)
        self.send()
        (self.root / backup.FOLDER / made["name"]).unlink()

        def look(page, dialogs):
            self.panel(page).locator("button", has_text="Show what's there").click()
            self.panel(page).locator("button", has_text="Put back").click()
            page.locator(".toast", has_text="Put back").wait_for()
            return dialogs
        asked, = self.on_page(look, "#profile/workspace")
        self.assertRegex(asked, r"^Put back the copy from .*\? Everything since then leaves the database, after a copy of it as it is now is made")
        self.assertTrue((self.root / backup.FOLDER / made["name"]).is_file())

    def test_with_no_database_put_back_promises_no_copy_of_it(self):
        backup.make(self.root)

        def look(page, dialogs):
            def gone(route):
                about = route.fetch().json()
                route.fulfill(json={**about, "database": {**about["database"], "exists": False}})
            page.route("**/api/profile/workspace", gone)
            page.reload()
            copies = page.locator("section[aria-label='Copies']")
            copies.locator("text=no data/pyrite.db").wait_for()
            copies.locator("button", has_text="Put back").first.click()
            return dialogs, copies.inner_text()
        (asked,), shown = self.on_page(look, "#profile/workspace", accept=False)
        self.assertTrue(asked.endswith("? There's no data/pyrite.db now, so no copy of it is made first."), asked)
        self.assertNotIn("copies the database as it is first", shown)
        self.assertIn("Put back is refused while a run is going", shown)


if __name__ == "__main__":
    unittest.main()
