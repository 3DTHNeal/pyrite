"""An update is tried before anything moves (#795): the new code is unpacked elsewhere and started there, on a copy of the
workspace's own database. Here that new code is Pyrite's own, with a commit on top that breaks it."""
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import threading
import time
import unittest
import unittest.mock as mock
import urllib.error
import urllib.request
from contextlib import closing
from pathlib import Path

from support import CODE_ROOT, Base, ClaudeRun, OnThePage, answered

from pyrite import checks, cli, dashkey, launch, score, server, store, trial, update

FAILED = "raise RuntimeError('a step that fails')"


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=Sam Doe", "-c", "user.email=sam@example.com", *args],
                          capture_output=True, text=True, check=True, timeout=60).stdout.strip()


@unittest.skipUnless(shutil.which("git"), "needs git")
class Trials(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tmp = Path(cls.enterClassContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        cls.whole = cls.tmp / "whole.git"
        code = cls.tmp / "code"
        code.mkdir()
        ignore = shutil.ignore_patterns("__pycache__", "tests", ".venv")
        for name in ("tools", "example"):
            shutil.copytree(CODE_ROOT / name, code / name, ignore=ignore)
        git(code, "init", "-q", "-b", "main")
        git(code, "add", "-A")
        git(code, "commit", "-q", "-m", "Pyrite as it is")
        subprocess.run(["git", "clone", "-q", "--bare", str(code), str(cls.whole)], check=True, capture_output=True, timeout=60)

    def setUp(self):
        super().setUp()
        root = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        self.origin, self.upstream, self.copy = root / "origin.git", root / "upstream", root / "copy"
        shutil.copytree(self.whole, self.origin)
        for clone in (self.upstream, self.copy):
            subprocess.run(["git", "clone", "-q", str(self.origin), str(clone)], check=True, capture_output=True, timeout=60)
        self.home = root / "home"
        (self.home / "profile").mkdir(parents=True)
        shutil.copy(store.CONFIG_PATH, self.home / "profile" / "search.toml")
        self.database = self.home / "data" / "pyrite.db"
        with closing(store.connect(self.database)) as conn:
            for n in range(3):
                conn.execute("""INSERT INTO jobs (source_key, source_id, company, title, first_seen, last_seen, status, status_changed_at)
                                VALUES ('greenhouse:acme', ?, 'Acme', 'QA Lead', ?1, ?1, 'new', ?1)""".replace("?1", "'2026-12-01'"), (str(n),))
            conn.commit()
        update.forget()
        self.addCleanup(update.forget)
        self.before = self.state()

    def edit(self, name, old, new, subject="Break it"):
        """A commit on GitHub's main that swaps `old` for `new` in a file."""
        path = self.upstream / name
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1), encoding="utf-8")
        git(self.upstream, "commit", "-qam", subject)
        git(self.upstream, "push", "-q", "origin", "main")

    def migration(self, body):
        """A commit that adds a step to the database's, with `body` as what it does."""
        found = store.DB_VERSION
        self.edit("tools/pyrite/store.py", f"\nDB_VERSION = {found}\n",
                  f"\ndef _added(conn):\n    {body}\n\n\nMIGRATIONS += (({found + 1}, _added),)\nDB_VERSION = {found + 1}\n")

    def state(self):
        """What an update that isn't done must leave as it was: the code, its branch, the database and what's beside it."""
        return (git(self.copy, "rev-parse", "HEAD"), git(self.copy, "rev-parse", "--abbrev-ref", "HEAD"),
                git(self.copy, "status", "--porcelain"), hashlib.sha256(self.database.read_bytes()).hexdigest(),
                sorted(path.relative_to(self.home).as_posix() for path in self.home.rglob("*")))

    def apply(self, **kw):
        return update.apply(self.copy, home=self.home, **kw)

    def refused(self, *words, **kw):
        with self.assertRaises(ValueError) as caught:
            self.apply(**kw)
        said = str(caught.exception)
        for word in (*words, "Nothing was changed"):
            self.assertIn(word, said)
        self.assertEqual(self.state(), self.before)
        return said

    def test_code_that_works_is_moved_to_and_the_database_waits_for_the_restart(self):
        self.edit("tools/pyrite/server.py", '"""', '"""Newer. ', "Say newer")
        self.migration("conn.execute('CREATE TABLE added (x)')")
        self.assertEqual(self.apply()["behind"], 2)
        self.assertEqual(git(self.copy, "rev-parse", "HEAD"), git(self.upstream, "rev-parse", "HEAD"))
        self.assertEqual(self.state()[3:], self.before[3:])

    def test_a_server_that_doesnt_import_changes_nothing(self):
        self.edit("tools/pyrite/server.py", "\nimport ", "\nimport no_such_module\nimport ")
        said = self.refused("no_such_module")
        self.assertNotIn("Traceback", said)

    def test_a_step_that_fails_on_your_database_changes_nothing(self):
        self.migration(FAILED)
        self.refused("a step that fails", "copy of your database")

    def test_a_step_sqlite_refuses_isnt_called_damage(self):
        self.migration("conn.execute('ALTER TABLE nowhere ADD COLUMN x')")
        said = self.refused("no such table: nowhere")
        self.assertNotIn("damaged", said)

    def test_a_step_that_loses_jobs_changes_nothing(self):
        self.migration("conn.execute('DELETE FROM jobs WHERE id = (SELECT min(id) FROM jobs)')")
        self.refused("2 of your 3 jobs")

    def test_a_workspace_whose_data_folder_is_a_link_updates_too(self):
        real = self.home.parent / "elsewhere"
        shutil.move(self.home / "data", real)
        try:
            (self.home / "data").symlink_to(real, target_is_directory=True)
        except OSError:
            self.skipTest("this computer doesn't let this account make a link")
        self.edit("tools/pyrite/server.py", '"""', '"""Newer. ', "Say newer")
        self.assertEqual(self.apply()["behind"], 1)
        self.assertEqual(sorted(path.name for path in real.iterdir()), ["pyrite.db"])

    def test_an_older_copy_that_names_the_folder_otherwise_still_updates(self):
        # The older copy runs its own update.py, so the new code can't count on anything but how it's started.
        self.edit("tools/pyrite/update.py", '"update-trial-"', '"another-name-"')
        self.assertEqual(self.apply()["behind"], 1)

    def test_a_database_from_a_newer_pyrite_is_said_to_be(self):
        with closing(store.connect(self.database)) as conn:
            conn.execute(f"PRAGMA user_version = {store.DB_VERSION + 1}")
        self.before = self.state()
        self.edit("tools/pyrite/server.py", '"""', '"""Newer. ', "Say newer")
        self.assertNotIn(update.TRIAL, self.refused("a Pyrite newer than this one"))

    def test_a_dashboard_that_starts_but_doesnt_answer_changes_nothing(self):
        self.edit("tools/pyrite/server.py", "\n    def do_GET(self", "\n    def do_GETS(self")
        self.refused("didn't answer")

    def test_one_that_never_finishes_is_stopped(self):
        self.edit("tools/pyrite/server.py", "\nimport ", "\nimport time; time.sleep(600)\nimport ")
        with mock.patch.object(update, "TRIAL_SECONDS", 1):
            self.refused("took more than 1 second")

    def test_a_switch_of_branch_is_tried_too(self):
        git(self.copy, "switch", "-qc", "done-work")
        self.before = self.state()
        self.edit("tools/pyrite/server.py", "\nimport ", "\nimport no_such_module\nimport ")
        self.refused("no_such_module", switch=True)

    def test_the_code_moves_to_what_was_tried_and_nothing_newer(self):
        self.edit("tools/pyrite/server.py", '"""', '"""Newer. ', "Say newer")

        @contextlib.contextmanager
        def meanwhile():
            self.edit("tools/pyrite/server.py", '"""', '"""Untried. ', "Say more")
            git(self.copy, "fetch", "-q", "origin", "main")
            yield

        self.refused("moved on", around=meanwhile)

    def test_what_changed_during_the_trial_still_holds_it_back(self):
        self.edit("tools/pyrite/server.py", '"""', '"""Newer. ', "Say newer")

        @contextlib.contextmanager
        def meanwhile():
            with open(self.copy / "tools" / "pyrite.py", "a", encoding="utf-8") as file:
                file.write("# Mine.\n")
            yield

        with self.assertRaisesRegex(ValueError, "edits of your own"):
            self.apply(around=meanwhile)
        self.assertEqual(git(self.copy, "rev-parse", "HEAD"), self.before[0])

    def test_nothing_holds_the_dashboard_while_the_code_is_tried(self):
        # The trial can take a while, and an automatic one goes with nobody watching, so Claude runs and saves go on.
        self.edit("tools/pyrite/server.py", '"""', '"""Newer. ', "Say newer")
        order, real = [], update._try

        @contextlib.contextmanager
        def around():
            order.append("held")
            yield
            order.append("let go")

        def tried(*args):
            real(*args)
            order.append("tried")
            self.assertTrue(update.check(self.copy)["available"])  # A page that asks meanwhile is answered.
            with self.assertRaisesRegex(ValueError, "already going"):
                self.apply()

        with mock.patch.object(update, "_try", tried):
            self.apply(around=around)
        self.assertEqual(order, ["tried", "held", "let go"])

    def pip(self, *fails):
        """Stand in for pip: what each install is given is noted, and the ones numbered in `fails` fail. One aside puts there
        what the new code imports."""
        real, self.installs, self.asides = update._run, [], []

        def run(command, cwd, seconds, env=None):
            if "pip" not in command:
                return real(command, cwd, seconds, env)
            wanted = Path(cwd, command[command.index("-r") + 1]).read_text(encoding="utf-8")
            self.installs.append(("aside" if "--target" in command else "for real", "newer" in wanted))
            code = 1 if len(self.installs) in fails else 0
            if "--target" in command and not code:
                aside = Path(command[command.index("--target") + 1])
                aside.mkdir()
                (aside / "newly_needed.py").write_text("x = 1\n", encoding="utf-8")
                self.asides.append(command)
            return subprocess.CompletedProcess(command, code, "", "ERROR: No matching distribution" if code else "")

        self.enterContext(mock.patch.object(update, "_run", run))
        self.edit(update.REQUIREMENTS, "python-docx", "# newer\npython-docx", "Need newer")

    def needs_it(self):
        self.edit("tools/pyrite/server.py", "\nimport ", "\nimport newly_needed\nimport ", "Use newer")

    def test_new_packages_are_tried_aside_and_installed_once_the_code_works(self):
        self.pip()
        self.needs_it()
        self.assertIn("brought up to date", self.apply()["packages"])
        self.assertEqual(self.installs, [("aside", True), ("for real", True)])
        self.assertIn("--no-user", self.asides[0])  # Where pip is set to use --user, it refuses --target without this.

    def test_when_the_trial_fails_yours_were_never_touched(self):
        self.pip()
        self.migration(FAILED)
        self.refused("a step that fails")
        self.assertEqual(self.installs, [("aside", True)])

    def test_packages_that_cant_be_had_change_nothing_when_the_new_code_needs_them(self):
        self.pip(1)
        self.needs_it()
        said = self.refused("newly_needed", "No matching distribution")
        self.assertNotIn("git pull", said)  # That would move the code to what has just been seen not to work.
        self.assertEqual(self.installs, [("aside", True)])

    def test_packages_that_cant_be_had_dont_keep_an_update_that_works_without_them(self):
        # Pyrite needs none to run, and a Python with no pip can never install any.
        for fails in ((1,), (2,)):  # Neither for the try nor for real, or only the second, as where the system manages Python.
            with self.subTest(fails=fails):
                self.pip(*fails)
                packages = self.apply()["packages"]
                self.assertIn("installing it failed: ERROR: No matching distribution. Run `pip install -r", packages)
                self.assertEqual(self.installs, [("aside", True), ("for real", True)][:fails[0]])
                git(self.copy, "reset", "-q", "--hard", self.before[0])
                self.edit(update.REQUIREMENTS, "# newer\n", "")
                git(self.copy, "fetch", "-q", "origin", "main")

    def test_packages_that_fail_to_install_after_the_trial_change_nothing_when_theyre_needed(self):
        self.pip(2)
        self.needs_it()
        said = self.refused("newly_needed", "No matching distribution", "installed again")
        self.assertEqual(self.installs, [("aside", True), ("for real", True), ("for real", False)])
        self.assertEqual(update.check(self.copy)["tried"], said)  # So an automatic one doesn't go over it all again.

    def test_an_update_git_refuses_puts_the_packages_back(self):
        self.pip()
        real = update._git
        with mock.patch.object(update, "_git", lambda repo, *args, **kw: (_ for _ in ()).throw(update.GitError("no")) if args[0] == "merge"
                               else real(repo, *args)):
            with self.assertRaisesRegex(ValueError, "the code is as it was: no"):
                self.apply()
        self.assertEqual(self.installs[-1], ("for real", False))
        self.assertEqual(self.state(), self.before)

    def test_the_page_says_why_until_githubs_main_moves(self):
        self.edit("tools/pyrite/server.py", "\nimport ", "\nimport no_such_module\nimport ")
        self.assertNotIn("tried", update.check(self.copy, fresh=True))
        said = self.refused("no_such_module")
        self.assertEqual(update.check(self.copy)["tried"], said)
        self.edit("tools/pyrite/server.py", "\nimport no_such_module\n", "\n", "Mend it")
        self.assertNotIn("tried", update.check(self.copy, fresh=True))
        self.assertEqual(self.apply()["behind"], 2)

    def test_a_reason_wears_off_so_an_automatic_update_tries_again(self):
        # What was in the way may have been this computer, such as a full disk.
        self.edit("tools/pyrite/server.py", "\nimport ", "\nimport no_such_module\nimport ")
        self.refused("no_such_module")
        with mock.patch.object(update, "TRIED_SECONDS", 0):
            self.assertNotIn("tried", update.check(self.copy))

    def test_the_dashboard_stays_up_and_says_why(self):
        self.edit("tools/pyrite/server.py", "\nimport ", "\nimport no_such_module\nimport ")
        real, looked = update.apply, update.check
        restarted = mock.Mock()
        httpd = server.make_server(0)
        httpd.restart_soon = restarted
        self.addCleanup(httpd.server_close)
        cfg = {**store.load_config(), "dashboard": {"auto_update": True}}
        with mock.patch.object(update, "apply", lambda **kw: real(self.copy, **{**kw, "home": self.home})), \
                mock.patch.object(update, "check", lambda **kw: looked(self.copy, **kw)), \
                mock.patch.object(server, "IS_EXAMPLE", False), mock.patch.object(update, "moved", return_value=None), answered(httpd):
            threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
            port = httpd.server_address[1]
            request = urllib.request.Request(f"{launch.url(port)}api/update", b"{}", {
                "Content-Type": "application/json", "Cookie": f"{dashkey.COOKIE}={dashkey.get()}"})
            with self.assertRaises(urllib.error.HTTPError) as refused:
                urllib.request.urlopen(request, timeout=120)
            with refused.exception as answer:
                self.assertIn("no_such_module", json.loads(answer.read())["error"])
            self.assertTrue(launch.answering(port))
            # An automatic one says why once, and doesn't try the same code again and again.
            for tries in (0, 1):
                update.forget()
                with contextlib.redirect_stdout(io.StringIO()) as out, \
                        mock.patch.object(update, "_try", side_effect=update._try) as tried:
                    self.assertIsNone(server.auto_update(httpd, cfg))
                    self.assertIn("no_such_module", out.getvalue())
                    self.assertIsNone(server.auto_update(httpd, cfg))
                self.assertEqual(tried.call_count, 1, tries)
        restarted.assert_not_called()
        self.assertEqual(self.state(), self.before)

    def test_a_damaged_or_missing_database_doesnt_keep_the_update_from_you(self):
        # The update may be the way out, and there's nothing whole to try it on.
        self.edit("tools/pyrite/server.py", '"""', '"""Newer. ', "Say newer")
        for name, spoil in (("damaged", lambda: self.database.write_bytes(b"not a database" * 100)), ("missing", self.database.unlink)):
            with self.subTest(name):
                spoil()
                self.apply()
                git(self.copy, "reset", "-q", "--hard", "HEAD~1")

    def test_a_copy_that_cant_be_made_is_said(self):
        self.edit("tools/pyrite/server.py", '"""', '"""Newer. ', "Say newer")
        with mock.patch.object(update, "_copy_of", side_effect=OSError(28, "No space left on device")):
            self.refused("No space left on device")

    def test_code_that_cant_be_unpacked_is_said_and_not_tried_over_and_over(self):
        self.edit("tools/pyrite/server.py", '"""', '"""Newer. ', "Say newer")
        with mock.patch.object(update.zipfile, "ZipFile", side_effect=OSError(28, "No space left on device")):
            with self.assertRaisesRegex(ValueError, "the code is as it was: .*No space left"):
                self.apply()
        self.assertEqual(self.state(), self.before)
        self.assertIn("No space left", update.check(self.copy)["tried"])

    def test_nothing_is_left_of_a_trial_that_was_cut_off(self):
        # The power went, so what tidies up after a trial never ran.
        old, going = self.home / "data" / f"{update.TRIAL}old", self.home / "data" / f"{update.TRIAL}going"
        for folder in (old, going):
            (folder / "data").mkdir(parents=True)
            (folder / "data" / "pyrite.db").write_bytes(b"x")
        hours_ago = time.time() - 2 * 3600
        temp = self.home.parent / "temp"
        code = temp / f"{update.UNPACKED}old"
        code.mkdir(parents=True)
        for folder in (old, code):
            os.utime(folder, (hours_ago, hours_ago))
        with mock.patch.object(tempfile, "gettempdir", return_value=str(temp)):
            update.clear_trials(self.home)
        self.assertEqual((old.exists(), code.exists()), (False, False))
        self.assertTrue(going.exists())  # Another dashboard's, perhaps, still being tried.

    def test_a_drive_that_has_gone_stops_neither_the_dashboard_nor_its_look_for_updates(self):
        with mock.patch.object(Path, "glob", side_effect=OSError(107, "Transport endpoint is not connected")):
            update.clear_trials(self.home)
        with mock.patch.object(tempfile, "gettempdir", side_effect=FileNotFoundError(2, "No usable temporary directory")):
            update.clear_trials(self.home)

    def test_whats_left_goes_as_the_dashboard_starts_and_while_it_runs(self):
        stopped = mock.Mock(restarting=False)
        with mock.patch.object(update, "clear_trials") as cleared, mock.patch("builtins.print"), \
                mock.patch.object(server, "make_server", return_value=stopped), mock.patch.object(update, "remember_start"), \
                mock.patch.object(server, "_auto_updates"), mock.patch.object(server, "IS_EXAMPLE", False):
            server.serve(8790)
        cleared.assert_called_once_with()
        with mock.patch.object(update, "clear_trials") as cleared, mock.patch.object(server, "AUTO_FIRST", 0), \
                mock.patch.object(server, "auto_update", return_value={"to": "bbb"}):
            server._auto_updates("httpd", threading.Event())
        cleared.assert_called_once_with()

    def test_a_workspace_kept_in_git_never_commits_the_copy(self):
        seen = []

        def look(command, cwd, seconds, env=None):
            if "trial" in command:
                git(self.home, "add", "-A")
                seen.extend(git(self.home, "diff", "--cached", "--name-only").splitlines())
                return subprocess.CompletedProcess(command, 0, "", "")
            return real(command, cwd, seconds, env)

        git(self.home, "init", "-q")
        self.edit("tools/pyrite/server.py", '"""', '"""Newer. ', "Say newer")
        real = update._run
        with mock.patch.object(update, "_run", look):
            self.apply()
        self.assertIn("data/pyrite.db", seen)
        self.assertEqual([name for name in seen if update.TRIAL in name], [])

    def test_the_trial_never_reads_or_writes_your_workspace(self):
        given = {}

        def look(command, cwd, seconds, env=None):
            if "trial" in command:
                given.update(env, cwd=str(cwd), mode=stat.S_IMODE(os.stat(env["PYRITE_HOME"]).st_mode))
                return subprocess.CompletedProcess(command, 0, "", "")
            return real(command, cwd, seconds, env)

        self.edit("tools/pyrite/server.py", '"""', '"""Newer. ', "Say newer")
        real = update._run
        with mock.patch.object(update, "_run", look), \
                mock.patch.dict(os.environ, {"PYRITE_HOME": str(self.home), store.HOME_SET_BY_LAUNCH: str(self.home)}):
            self.apply()
        self.assertEqual(Path(given["PYRITE_HOME"]).parent, self.home / "data")
        self.assertNotIn(store.HOME_SET_BY_LAUNCH, given)
        if os.name != "nt":
            self.assertEqual(given["mode"], 0o700)  # It holds a copy of your database.
        self.assertNotEqual(Path(given["cwd"]), self.copy)

    def test_an_update_says_what_it_changes_in_your_workspace(self):
        # #803: "Your workspace isn't touched" was said of every update.
        self.edit("tools/pyrite/server.py", '"""', '"""Newer. ', "Say newer")
        self.assertEqual(update.check(self.copy, fresh=True)["workspace"], [])
        self.edit("tools/pyrite/store.py", f"\nDB_VERSION = {store.DB_VERSION}\n", "\nDB_VERSION = 99\n")
        self.assertEqual(update.check(self.copy, fresh=True)["workspace"], ["database"])
        self.edit("tools/pyrite/score.py", f"\nVERSION = {score.VERSION}", "\nVERSION = 99")
        self.edit("tools/pyrite/checks.py", f'\nCHECKS_VERSION = "{checks.CHECKS_VERSION}"', '\nCHECKS_VERSION = "99"')
        self.assertEqual(update.check(self.copy, fresh=True)["workspace"], ["database", "scores", "drafts"])

    def test_a_newer_assay_checks_the_drafts_again_too(self):
        self.edit("tools/assay/__init__.py", '\n__version__ = "', '\n__version__ = "9')
        self.assertEqual(update.check(self.copy, fresh=True)["workspace"], ["drafts"])

    def test_what_it_changes_is_told_from_the_code_thats_running(self):
        # After a `git pull` with no restart, the folder has the newer version already, and the database doesn't.
        update.remember_start(self.copy)
        self.addCleanup(update._started.pop, str(self.copy), None)
        self.edit("tools/pyrite/store.py", f"\nDB_VERSION = {store.DB_VERSION}\n", "\nDB_VERSION = 99\n")
        git(self.copy, "pull", "-q")
        self.assertEqual(update.moved(self.copy)["workspace"], ["database"])
        self.edit("tools/pyrite/server.py", '"""', '"""Newer. ', "Say newer")
        self.assertEqual(update.check(self.copy, fresh=True)["workspace"], ["database"])

    def test_a_version_that_cant_be_read_counts_as_changed(self):
        self.edit("tools/pyrite/store.py", f"\nDB_VERSION = {store.DB_VERSION}\n", f"\nDB_VERSION: int = {store.DB_VERSION}\n")
        self.assertEqual(update.check(self.copy, fresh=True)["workspace"], ["database"])


class NoAnswer(OnThePage, ClaudeRun):
    def test_an_update_that_never_answered_is_told_from_one_refused(self):
        def look(page, _dialogs):
            def pressed(update, alive):
                """What the dialog says, and whether it can check again, once Update and restart got this answer."""
                page.route("**/api/update", update)
                page.route("**/api/alive", alive)
                page.evaluate("""(info) => { const box = document.getElementById("update-dialog"); if (box.open) box.close();
                                             showUpdate(info); box.showModal(); }""", Dialog.INFO)
                page.locator("#update-go").click()
                page.wait_for_function("() => document.getElementById('update-error').textContent")
                page.unroute("**/api/update")
                page.unroute("**/api/alive")
                return page.locator("#update-error").text_content(), page.locator("#update-recheck").is_visible()

            def drop(route):
                route.abort()

            def up(route):
                route.fulfill(json={"server": "x"})

            said, again = pressed(drop, drop)
            self.assertIn("The dashboard stopped before it said how the update went. Run `pyrite open`", said)
            self.assertFalse(again)
            self.assertEqual(pressed(drop, up), ("The dashboard didn't say how the update went. Check again to see.", True))
            self.assertEqual(pressed(lambda route: route.fulfill(status=400, json={"error": "Up to date."}), drop), ("Up to date.", True))
            self.assertEqual(pressed(lambda route: route.fulfill(status=500, body="x"), drop), ("The server gave no usable answer (500).", True))
        self.on_page(look)


class TheTrial(Base):
    """What the new code does when an older Pyrite tries it. That one starts it as `pyrite trial <jobs>`, so that stays."""

    def test_the_command_stays_as_older_copies_start_it(self):
        self.assertEqual(cli.build_parser().parse_args(["trial", "3"]).jobs, 3)
        self.assertIn("trial", cli.HIDDEN_COMMANDS)
        self.assertEqual(update.trial_command(Path("code"), "python", 3)[1:], [str(Path("code", "tools", "pyrite.py")), "trial", "3"])

    def test_it_never_runs_on_the_example(self):
        self.assertIn("trial", cli.NEEDS_WORKSPACE)

    def test_the_python_whose_output_can_be_read_is_used_on_windows(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        windowless = str(folder / "pythonw.exe")
        self.assertEqual(update._console(windowless), windowless)
        (folder / "python.exe").touch()
        self.assertEqual(update.trial_command(Path("code"), windowless, 3)[0], str(folder / "python.exe"))

    def test_a_damaged_copy_is_never_passed(self):
        with mock.patch.object(trial.backup, "_problem", return_value="row 3 missing from index"):
            with self.assertRaises(SystemExit) as stop:
                trial.run(0, server.make_server)
        self.assertIn("row 3 missing", str(stop.exception))


class Dialog(OnThePage, ClaudeRun):
    INFO = {"available": True, "behind": 1, "changes": ["Add a"], "current": "aaa", "latest": "bbb", "branch": "main", "why_not": None,
            "switch": False, "workspace": [], "moved": None}

    def test_it_says_what_the_update_does_and_why_the_last_try_failed(self):
        def look(page, _dialogs):
            def said(**info):
                page.evaluate("(info) => showUpdate(info)", {**self.INFO, **info})
                return page.evaluate("""() => ["update-note", "update-error", "update-go"].map((id) => document.getElementById(id).textContent)""")
            note, error, go = said()
            self.assertIn("on a copy of your database first", note)
            self.assertTrue(note.endswith("Your workspace isn't touched."), note)
            self.assertEqual((error, go), ("", "Update and restart"))
            for changes, words in ((["database"], "In your workspace, it brings your database up to date, once a copy of it is kept."),
                                   (["database", "scores", "drafts"], "once a copy of it is kept, scores your prospects again and checks your "
                                                                      "ready drafts again.")):
                note = said(workspace=changes)[0]
                self.assertTrue(note.endswith(words), note)
                self.assertNotIn("isn't touched", note)
            self.assertEqual(said(tried="It didn't work.")[1:], ["It didn't work.", "Try again"])
            self.assertEqual(said()[1], "")
            self.assertEqual(said(tried="It didn't work.", why_not="A sweep is going.")[:2], ["A sweep is going.", ""])
            note, _, go = said(switch=True, branch="done-work")
            self.assertIn("it switches the folder to main, moves its code forward to match", note)
            self.assertIn("The branch done-work is kept.", note)
            self.assertEqual(go, "Switch to main and update")
            # Looking again after one that didn't work asks GitHub now, since what matters is whether a fix is out.
            asked = page.evaluate("""async (info) => {
              const asked = [], real = window.api;
              window.api = (path) => { asked.push(path); return Promise.resolve(info); };
              for (const tried of ["", "It didn't work."]) { updateInfo = { ...info, tried }; await openUpdate(); }
              window.api = real;
              return asked;
            }""", self.INFO)
            self.assertEqual(asked, ["/api/update", "/api/update?fresh=1"])
            page.evaluate("(moved) => showRestart({ moved })", {"from": "aaa", "to": "bbb", "workspace": ["database"]})
            self.assertIn("it brings your database up to date", page.locator("#update-note").text_content())
        self.on_page(look)

    def test_the_words_for_the_workspace_are_the_ones_the_server_uses(self):
        page = (CODE_ROOT / "tools" / "pyrite" / "static" / "app.js").read_text(encoding="utf-8")
        found = re.search(r"const UPDATE_CHANGES = \{(.*?)\};", page, re.S)
        self.assertEqual(re.findall(r"^\s*(\w+):", found[1], re.M), list(dict.fromkeys(name for name, *_ in update.VERSIONS)))


if __name__ == "__main__":
    unittest.main()
