"""Update available: telling that GitHub's main is ahead of this copy, the one-click update, and the restart after it."""
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
import unittest.mock as mock
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from support import Base, ClaudeRun, OnThePage, called_soon

from pyrite import dashkey, launch, server, store, tasks, update


@unittest.skipUnless(shutil.which("git"), "needs git")
class Clones(unittest.TestCase):
    """A copy of Pyrite cloned from an "origin", and another clone standing in for whoever pushes to GitHub."""

    def git(self, repo, *args):
        return subprocess.run(["git", "-C", str(repo), "-c", "user.name=Sam Doe", "-c", "user.email=sam@example.com", *args],
                              capture_output=True, text=True, check=True, timeout=60).stdout.strip()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.origin, self.upstream, self.copy = root / "origin.git", root / "upstream", root / "copy"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True, timeout=60)
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.upstream)], check=True, capture_output=True, timeout=60)
        self.git(self.upstream, "symbolic-ref", "HEAD", "refs/heads/main")
        self.push("README.md", "Pyrite.\n", "Start")
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.copy)], check=True, capture_output=True, timeout=60)
        update.forget()
        self.addCleanup(update.forget)
        # What's pushed here is no Pyrite to try. test_update_trial.py tries real ones.
        self.enterContext(mock.patch.object(update, "_try"))

    def push(self, name, text, subject):
        path = self.upstream / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        self.git(self.upstream, "add", name)
        self.git(self.upstream, "commit", "-q", "-m", subject)
        self.git(self.upstream, "push", "-q", "origin", "main")

    def check(self, **kw):
        return update.check(self.copy, fresh=True, **kw)


class Updating(Clones):
    def test_a_copy_matching_github_has_nothing_to_update(self):
        found = self.check()
        self.assertFalse(found["available"])
        self.assertEqual(found["behind"], 0)
        self.assertNotIn("error", found)

    def test_new_commits_on_github_are_counted_and_named(self):
        self.push("tools/a.py", "a = 1\n", "Add a")
        self.push("tools/b.py", "b = 1\n", "Add b")
        found = self.check()
        self.assertTrue(found["available"])
        self.assertEqual(found["behind"], 2)
        self.assertEqual(found["changes"], ["Add b", "Add a"])
        self.assertIsNone(found["why_not"])

    def test_whats_new_is_what_the_notes_say_that_this_copy_hasnt_got(self):
        # #803: commit subjects say nothing to whoever runs Pyrite. These are written for them.
        had = "### Fixed\n\n- A posting with no pay is read (#12).\n"
        self.push("changelog.d/had.md", had, "One this copy has")
        self.push("CHANGELOG.md", "# Changelog\n\n## [Unreleased]\n\n## [0.1.0] - 2026-11-02\n\n### Added\n\n- The first.\n", "Release")
        self.git(self.copy, "pull", "-q")
        self.push("changelog.d/had.md", had + "- **I applied** asks which day.\n", "More")
        self.push("changelog.d/README.md", "### Added\n\n- Not a note.\n", "About")
        self.push("changelog.d/later.md", """\
### Fixed

- **A figure in brackets is read.** It wasn't (#13, #14).

### Added

- **Stop** ends a run after the step it's on ([how](docs/dashboard.md)). "Contoso" ran on.
  No draft is left half written.
- `pyrite status` takes `--on 2026-12-01`, as "e.g. yesterday" can't be told
""", "Later")
        # A release folds the first note into the changelog, where this copy has never seen it.
        self.git(self.upstream, "rm", "-q", "changelog.d/had.md")
        self.push("CHANGELOG.md", "# Changelog\n\n## [Unreleased]\n\n## [0.2.0] - 2026-12-09\n\nA summary.\n\n" + had
                  + "- **I applied** asks which day.\n\n## [0.1.0] - 2026-11-02\n\n### Added\n\n- The first.\n", "Release")
        found = self.check()
        self.assertEqual(found["notes"], [
            {"heading": "Added", "entries": ["Stop ends a run after the step it's on (how).", 'pyrite status takes --on 2026-12-01, as "e.g. yesterday" can\'t be told']},
            {"heading": "Fixed", "entries": ["I applied asks which day.", "A figure in brackets is read."]}])
        self.assertEqual(len(found["changes"]), 4)

    def test_an_update_with_no_notes_has_its_commits(self):
        self.push("tools/a.py", "### Added\n\n- Not a note.\n", "Add a")
        for setting in ("grep.lineNumber", "grep.column"):  # A person's own, which would put more on each line.
            self.git(self.copy, "config", setting, "true")
        found = self.check()
        self.assertEqual((found["notes"], found["changes"]), ([], ["Add a"]))
        self.push("changelog.d/a.md", "### Added\n\n- A note.\n", "Note a")
        self.assertEqual(self.check()["notes"], [{"heading": "Added", "entries": ["A note."]}])

    def test_the_update_fast_forwards_to_github(self):
        self.push("tools/a.py", "a = 1\n", "Add a")
        before = self.git(self.copy, "rev-parse", "--short", "HEAD")
        done = update.apply(self.copy)
        self.assertEqual(done["from"], before)
        self.assertEqual(self.git(self.copy, "rev-parse", "HEAD"), self.git(self.upstream, "rev-parse", "HEAD"))
        self.assertEqual((done["behind"], done["packages"]), (1, None))
        self.assertTrue((self.copy / "tools" / "a.py").exists())
        self.assertFalse(self.check()["available"])

    def test_changed_requirements_are_installed_with_the_python_running_pyrite(self):
        self.push(update.REQUIREMENTS, "requests\n", "Need requests")
        real, installs = update._run, []

        def run(command, cwd, seconds):
            if command[0] != "the-python":
                return real(command, cwd, seconds)
            installs.append(command)
            return subprocess.CompletedProcess(command, 0, "", "")

        with mock.patch.object(update, "_run", side_effect=run):
            done = update.apply(self.copy, python="the-python")
        self.assertEqual(installs[1:], [["the-python", "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                                     "-r", update.REQUIREMENTS]])
        self.assertIn("brought up to date", done["packages"])

    def test_a_failed_install_is_said_with_what_to_run(self):
        failed = subprocess.CompletedProcess([], 1, "", "ERROR: No matching distribution found for requests")
        with mock.patch.object(update, "_run", return_value=failed):
            said = update._install(self.copy, "python")
        self.assertEqual(said, "ERROR: No matching distribution found for requests.")
        with mock.patch.object(update, "_run", return_value=failed):
            self.assertIn("pip install -r tools/requirements.txt", update._put_back(self.copy, "python"))

    def assert_refused(self, *words):
        """The check says why with all of `words`, and the update, even one told it may switch, changes nothing."""
        head, branch = self.git(self.copy, "rev-parse", "HEAD"), self.git(self.copy, "rev-parse", "--abbrev-ref", "HEAD")
        found = self.check()
        self.assertFalse(found["switch"])
        with self.assertRaises(ValueError) as caught:
            update.apply(self.copy, switch=True)
        for said in (found["why_not"], str(caught.exception)):
            for each in words:
                self.assertIn(each, said)
        self.assertEqual(self.git(self.copy, "rev-parse", "HEAD"), head)
        self.assertEqual(self.git(self.copy, "rev-parse", "--abbrev-ref", "HEAD"), branch)

    def commit(self, name="mine.txt"):
        (self.copy / name).write_text("Mine.\n", encoding="utf-8")
        self.git(self.copy, "add", name)
        self.git(self.copy, "commit", "-q", "-m", "Mine")

    def assert_on_latest_main(self):
        self.assertEqual(self.git(self.copy, "rev-parse", "--abbrev-ref", "HEAD"), "main")
        self.assertEqual(self.git(self.copy, "rev-parse", "HEAD"), self.git(self.upstream, "rev-parse", "HEAD"))

    def test_a_branch_with_nothing_of_its_own_is_switched_to_main(self):
        self.push("tools/a.py", "a = 1\n", "Add a")
        self.git(self.copy, "checkout", "-q", "-b", "my-change")
        found = self.check()
        self.assertEqual((found["branch"], found["switch"], found["why_not"]), ("my-change", True, None))
        done = update.apply(self.copy, switch=True)
        self.assert_on_latest_main()
        self.assertEqual((done["switched"], done["branch"], done["behind"]), (True, "my-change", 1))
        self.assertTrue((self.copy / "tools" / "a.py").exists())
        # The branch is kept.
        self.git(self.copy, "rev-parse", "--verify", "refs/heads/my-change")
        self.assertFalse(self.check()["available"])

    def test_a_branch_github_merged_is_switched_to_main_and_its_merge_isnt_listed(self):
        # The branch a pull request came from, left checked out after GitHub merged it.
        self.git(self.copy, "checkout", "-q", "-b", "my-change")
        self.commit()
        self.git(self.copy, "push", "-q", "origin", "my-change")
        self.git(self.upstream, "fetch", "-q", "origin", "my-change")
        self.git(self.upstream, "merge", "-q", "--no-ff", "-m", "Merge pull request #1", "origin/my-change")
        self.git(self.upstream, "push", "-q", "origin", "main")
        found = self.check()
        self.assertEqual((found["behind"], found["changes"], found["switch"]), (1, [], True))
        update.apply(self.copy, switch=True)
        self.assert_on_latest_main()

    def test_the_switch_waits_to_be_asked_for(self):
        self.push("tools/a.py", "a = 1\n", "Add a")
        self.git(self.copy, "checkout", "-q", "-b", "my-change")
        with self.assertRaisesRegex(ValueError, "isn't on main any more"):
            update.apply(self.copy)
        self.assertEqual(self.git(self.copy, "rev-parse", "--abbrev-ref", "HEAD"), "my-change")

    def test_a_copy_already_on_main_ignores_being_told_it_may_switch(self):
        self.push("tools/a.py", "a = 1\n", "Add a")
        self.assertFalse(self.check()["switch"])
        done = update.apply(self.copy, switch=True)
        self.assertEqual((done["switched"], done["branch"]), (False, "main"))
        self.assert_on_latest_main()

    def test_a_branch_with_commits_of_its_own_is_left_alone_and_told_what_to_run(self):
        self.push("tools/a.py", "a = 1\n", "Add a")
        self.git(self.copy, "checkout", "-q", "-b", "my-change")
        self.commit()
        self.assert_refused("on the branch my-change, which has 1 commit GitHub's main doesn't", str(self.copy),
                            "`git switch main`", "`git merge origin/main`")

    def test_a_copy_on_no_branch_is_switched_to_main(self):
        self.push("tools/a.py", "a = 1\n", "Add a")
        self.git(self.copy, "checkout", "-q", "--detach")
        found = self.check()
        self.assertEqual((found["branch"], found["switch"]), (None, True))
        done = update.apply(self.copy, switch=True)
        self.assertEqual((done["switched"], done["branch"]), (True, None))
        self.assert_on_latest_main()

    def test_commits_on_no_branch_are_left_alone(self):
        self.push("tools/a.py", "a = 1\n", "Add a")
        self.git(self.copy, "checkout", "-q", "--detach")
        self.commit()
        self.assert_refused("isn't on a branch, and has 1 commit GitHub's main doesn't", "`git branch <name>`")

    def test_edits_on_another_branch_are_never_risked(self):
        self.push("tools/a.py", "a = 1\n", "Add a")
        self.git(self.copy, "checkout", "-q", "-b", "my-change")
        (self.copy / "README.md").write_text("Mine.\n", encoding="utf-8")
        self.assert_refused("is on the branch my-change, not main, and has edits of your own")
        self.assertEqual((self.copy / "README.md").read_text(encoding="utf-8"), "Mine.\n")

    def test_a_main_with_commits_of_its_own_isnt_switched_to(self):
        self.commit()
        self.git(self.copy, "checkout", "-q", "-b", "my-change", "origin/main")
        self.push("tools/a.py", "a = 1\n", "Add a")
        self.assert_refused("This copy's main has 1 commit GitHub's doesn't", "`git switch main` and then `git pull`")

    def test_a_copy_with_no_main_of_its_own_gets_one(self):
        self.git(self.copy, "checkout", "-q", "-b", "my-change")
        self.git(self.copy, "branch", "-q", "-D", "main")
        self.push("tools/a.py", "a = 1\n", "Add a")
        self.assertTrue(self.check()["switch"])
        update.apply(self.copy, switch=True)
        self.assert_on_latest_main()
        self.assertEqual(self.git(self.copy, "rev-parse", "--abbrev-ref", "main@{upstream}"), "origin/main")

    def test_a_switch_git_refuses_leaves_the_code_as_it_was(self):
        self.push("tools/a.py", "a = 1\n", "Add a")
        self.git(self.copy, "checkout", "-q", "-b", "my-change")
        # An untracked file where main has a tracked one, which git won't overwrite.
        (self.copy / "tools").mkdir()
        (self.copy / "tools" / "a.py").write_text("mine = 1\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "the code is as it was"):
            update.apply(self.copy, switch=True)
        self.assertEqual(self.git(self.copy, "rev-parse", "--abbrev-ref", "HEAD"), "my-change")
        self.assertEqual((self.copy / "tools" / "a.py").read_text(encoding="utf-8"), "mine = 1\n")

    def test_edits_to_tracked_files_are_never_risked(self):
        self.push("tools/a.py", "a = 1\n", "Add a")
        (self.copy / "README.md").write_text("Mine.\n", encoding="utf-8")
        self.assert_refused("has edits of your own")
        self.assertEqual((self.copy / "README.md").read_text(encoding="utf-8"), "Mine.\n")

    def test_an_untracked_file_doesnt_stop_it(self):
        self.push("tools/a.py", "a = 1\n", "Add a")
        (self.copy / "notes.txt").write_text("Scratch.\n", encoding="utf-8")
        update.apply(self.copy)
        self.assertTrue((self.copy / "notes.txt").exists())

    def test_local_commits_github_lacks_are_left_for_git_pull(self):
        self.push("tools/a.py", "a = 1\n", "Add a")
        self.commit()
        self.assert_refused("This copy's main has 1 commit GitHub's doesn't", f"Run `git pull` in {self.copy}")

    def test_the_demo_says_how_to_update_itself(self):
        self.push("tools/a.py", "a = 1\n", "Add a")
        self.assertIn("This is the demo", self.check(demo=True)["why_not"])

    def test_nothing_to_update_to_is_refused(self):
        with self.assertRaisesRegex(ValueError, "already up to date"):
            update.apply(self.copy)

    def fetches(self, git):
        return [call.args[1:] for call in git.call_args_list if call.args[1] == "fetch"]

    def test_github_is_asked_once_an_hour_at_most(self):
        with mock.patch.object(update, "_git", wraps=update._git) as git:
            update.check(self.copy)
            update.check(self.copy)
            self.assertEqual(len(self.fetches(git)), 1)
            update.check(self.copy, fresh=True)
            self.assertEqual(len(self.fetches(git)), 2)
            with mock.patch.object(update.time, "monotonic", return_value=update.time.monotonic() + update.CHECK_EVERY):
                update.check(self.copy)
            self.assertEqual(len(self.fetches(git)), 3)

    def test_this_copy_is_read_again_every_time_without_asking_github(self):
        # Whoever is told to switch to main and check again shouldn't get the hour-old answer.
        self.push("tools/a.py", "a = 1\n", "Add a")
        self.git(self.copy, "checkout", "-q", "-b", "my-change")
        self.commit()
        self.assertIn("on the branch my-change", self.check()["why_not"])
        self.git(self.copy, "checkout", "-q", "main")
        with mock.patch.object(update, "_git", wraps=update._git) as git:
            found = update.check(self.copy)
        self.assertEqual((found["available"], found["branch"], found["why_not"]), (True, "main", None))
        self.assertEqual(self.fetches(git), [])

    def test_a_fetch_that_failed_isnt_tried_again_within_the_hour(self):
        self.git(self.copy, "remote", "set-url", "origin", str(self.origin.parent / "gone.git"))
        with mock.patch.object(update, "_git", wraps=update._git) as git:
            self.assertIn("Couldn't check GitHub", update.check(self.copy)["error"])
            self.assertIn("Couldn't check GitHub", update.check(self.copy)["error"])
        self.assertEqual(len(self.fetches(git)), 1)

    def test_looking_again_with_github_unreachable_keeps_what_was_found(self):
        self.push("tools/a.py", "a = 1\n", "Add a")
        self.assertTrue(self.check()["available"])
        self.git(self.copy, "remote", "set-url", "origin", str(self.origin.parent / "gone.git"))
        self.assertTrue(self.check()["available"])
        self.assertTrue(update.check(self.copy)["available"])
        with self.assertRaisesRegex(ValueError, "Couldn't check GitHub"):
            update.apply(self.copy)  # Doing it needs GitHub.
        self.assertTrue(update.check(self.copy)["available"])

    def test_the_reason_an_install_failed_is_the_error_and_not_the_hint_after_it(self):
        said = "error: externally-managed-environment\n\n× This environment is externally managed\nhint: See PEP 668 for the specification."
        with mock.patch.object(update, "_run", return_value=subprocess.CompletedProcess([], 1, "", said)):
            self.assertEqual(update._install("python", self.copy), "error: externally-managed-environment.")

    def test_an_unreachable_github_is_an_error_not_a_crash(self):
        self.git(self.copy, "remote", "set-url", "origin", str(self.origin.parent / "gone.git"))
        found = self.check()
        self.assertFalse(found["available"])
        self.assertIn("Couldn't check GitHub", found["error"])

    def test_a_copy_cloned_over_an_unencrypted_address_is_never_updated(self):
        self.push("tools/a.py", "a = 1\n", "Add a")
        for address in ("http://example.invalid/pyrite.git", "GIT://example.invalid/pyrite.git"):
            with self.subTest(address=address):
                self.git(self.copy, "remote", "set-url", "origin", address)
                with mock.patch.object(update, "_git", wraps=update._git) as git:
                    found = self.check()
                self.assertFalse(found["available"])
                self.assertIn("unencrypted", found["error"])
                self.assertNotIn("fetch", [call.args[1] for call in git.call_args_list])
                with self.assertRaisesRegex(ValueError, "unencrypted"):
                    update.apply(self.copy)

    def test_an_insteadof_rewrite_to_an_unencrypted_address_counts(self):
        self.git(self.copy, "remote", "set-url", "origin", "https://example.invalid/pyrite.git")
        self.git(self.copy, "config", "url.http://example.invalid/.insteadOf", "https://example.invalid/")
        self.assertIn("unencrypted", self.check()["error"])

    def test_a_folder_that_isnt_a_clone_says_so_and_what_to_do(self):
        with tempfile.TemporaryDirectory() as folder:
            found = update.check(Path(folder), fresh=True)
            said = update.why_cant(Path(folder))
        self.assertFalse(found["available"])
        self.assertEqual(found["error"], said)
        self.assertIn("downloaded rather than cloned with git", said)
        self.assertIn("Get Pyrite", said)
        self.assertIn("Your workspace is a folder of its own", said)

    def test_a_clone_can_update(self):
        self.assertIsNone(update.why_cant(self.copy))

    def test_without_git_nothing_can_be_told(self):
        with mock.patch.object(update.shutil, "which", return_value=None):
            self.assertIn("git isn't installed", update.why_cant(self.copy))
            self.assertIn("git isn't installed", self.check()["error"])

    def test_why_it_cant_never_asks_github(self):
        self.git(self.copy, "remote", "set-url", "origin", "http://example.invalid/pyrite.git")
        with mock.patch.object(update, "_git", wraps=update._git) as git:
            self.assertIn("unencrypted", update.why_cant(self.copy))
        self.assertEqual(self.fetches(git), [])

    def test_the_tools_check_says_whether_pyrite_can_update_itself(self):
        from pyrite import doctor
        with mock.patch.object(update, "why_cant", return_value=None), \
                mock.patch.object(doctor, "claude_check", return_value={"ok": True, "what": "Claude Code", "fix": ""}):
            found = next(t for t in doctor.tool_checks({}) if t["id"] == "updates")
        self.assertTrue(found["ok"])
        with mock.patch.object(update, "why_cant", return_value="This copy was downloaded rather than cloned with git."), \
                mock.patch.object(doctor, "claude_check", return_value={"ok": True, "what": "Claude Code", "fix": ""}):
            found = next(t for t in doctor.tool_checks({}) if t["id"] == "updates")
        self.assertIsNone(found["ok"])
        self.assertIn("downloaded rather than cloned", found["fix"])
        self.assertTrue(found["for"] and found["without"])

    def test_doctor_says_pyrite_asks_github_and_how_to_turn_it_off(self):
        # #566: an outbound request said where you'd look, with what it carries and where it's turned off.
        from pyrite import doctor
        with mock.patch.object(update, "why_cant", return_value=None):
            on = doctor.updates_check({})
            told = doctor.updates_check({"dashboard": {"check_updates": True}})
            auto = doctor.updates_check({"dashboard": {"auto_update": True}})
            off = doctor.updates_check({"dashboard": {"check_updates": False, "auto_update": True}})
        self.assertEqual(on, told)
        self.assertTrue(on["ok"])
        self.assertIn("asks GitHub once an hour", on["what"])
        self.assertIn("while the dashboard is open", on["what"])
        for words in ("GitHub sees your IP address", "Nothing about you is sent", "Settings › Dashboard › Updates",
                      "check_updates = false"):
            self.assertIn(words, on["fix"])
        self.assertIn("installs", auto["what"])
        self.assertIn("open or not", auto["what"])
        self.assertTrue(off["ok"])
        self.assertIn("never asks GitHub", off["what"])
        self.assertIn("git pull", off["fix"])
        self.assertIn("Settings › Dashboard › Updates", off["fix"])
        # Without a clone nothing is asked either way, so it says only why it can't update.
        with mock.patch.object(update, "why_cant", return_value="This copy was downloaded rather than cloned with git."):
            self.assertNotIn("once an hour", doctor.updates_check({})["what"])

    def test_doctor_names_where_the_code_comes_from_when_it_isnt_github(self):
        from pyrite import doctor
        self.git(self.copy, "remote", "set-url", "origin", "https://git.example.org/me/pyrite.git")
        with mock.patch.object(update, "why_cant", return_value=None), mock.patch.object(update, "CODE_ROOT", self.copy), \
                mock.patch.object(doctor, "CODE_ROOT", self.copy, create=True):
            said = doctor.updates_check({}, self.copy)
        self.assertIn("asks git.example.org once an hour", said["what"])
        self.git(self.copy, "remote", "set-url", "origin", "git@github.com:someone/pyrite.git")
        with mock.patch.object(update, "why_cant", return_value=None):
            self.assertIn("asks GitHub once an hour", doctor.updates_check({}, self.copy)["what"])

    def test_code_moved_under_the_dashboard_is_told_from_the_folder_alone(self):
        self.addCleanup(update._started.clear)
        before = self.git(self.copy, "rev-parse", "--short", "HEAD")
        update.remember_start(self.copy)
        self.assertIsNone(update.moved(self.copy))
        # A git pull, as a scheduled update of the folder would run, with the dashboard still up.
        self.push("tools/a.py", "a = 1\n", "Add a")
        self.git(self.copy, "pull", "-q")
        with mock.patch.object(update, "_git", wraps=update._git) as git:
            found = update.moved(self.copy)
        self.assertEqual(found, {"from": before, "to": self.git(self.copy, "rev-parse", "--short", "HEAD"), "workspace": []})
        self.assertEqual(self.fetches(git), [])
        # Back on the commit it started on, nothing has moved.
        self.git(self.copy, "checkout", "-q", "--detach", before)
        self.assertIsNone(update.moved(self.copy))

    def test_a_dashboard_whose_start_wasnt_noted_never_says_its_code_moved(self):
        self.addCleanup(update._started.clear)
        self.assertIsNone(update.moved(self.copy))
        with tempfile.TemporaryDirectory() as folder:
            update.remember_start(Path(folder))
            self.assertIsNone(update.moved(Path(folder)))

    def test_the_commit_a_dashboard_started_on_stays_what_it_was_when_the_folder_moves(self):
        self.addCleanup(update._started.clear)
        self.assertIsNone(update.started(self.copy))
        before = self.git(self.copy, "rev-parse", "--short", "HEAD")
        update.remember_start(self.copy)
        self.push("tools/a.py", "a = 1\n", "Add a")
        self.git(self.copy, "pull", "-q")
        self.assertEqual(update.started(self.copy), before)


class Going(Base):
    def test_a_run_going_is_named_and_a_finished_one_isnt(self):
        self.assertIsNone(tasks.going(self.conn))
        task = tasks.begin(self.conn, tasks.SWEEP)
        self.assertEqual(tasks.going(self.conn), "board check")
        tasks._finish(self.conn, task, True, "Done")
        self.assertIsNone(tasks.going(self.conn))


class Endpoints(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def call(self, path, body=None):
        headers = {"Content-Type": "application/json"} if body is not None else {}
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", headers=headers,
                                         data=None if body is None else json.dumps(body).encode())
        try:
            with urllib.request.urlopen(request, timeout=30) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as err:
            with err:
                return err.code, json.loads(err.read())

    BEHIND = {"available": True, "behind": 2, "changes": ["Add b", "Add a"], "current": "aaa", "latest": "bbb", "why_not": None}

    def test_the_page_hears_whether_an_update_is_waiting(self):
        with mock.patch.object(update, "check", return_value=dict(self.BEHIND)), \
                mock.patch.object(tasks, "going", return_value=None):
            status, found = self.call("/api/update")
        self.assertEqual((status, found["behind"], found["why_not"]), (200, 2, None))

    def test_check_updates_false_never_asks_github(self):
        cfg = {**store.load_config(), "dashboard": {"check_updates": False}}
        with mock.patch.object(update, "check") as check, mock.patch.object(update, "moved", return_value=None):
            self.assertEqual(server.update_state(cfg), {"available": False, "off": True, "moved": None})
        check.assert_not_called()

    def test_the_demo_never_asks_github_even_when_told_to_update(self):
        # #587: with no workspace yet the page is the demo's, and GitHub was asked behind the question about asking it.
        asked = []
        with mock.patch.object(server, "IS_EXAMPLE", True), \
                mock.patch.object(update, "_git", side_effect=lambda repo, *args: asked.append(args[0]) or ""):
            status, found = self.call("/api/update")
            refused, said = self.call("/api/update", {})
        self.assertEqual((status, found["available"], found["demo"]), (200, False, True))
        self.assertEqual(refused, 400)
        self.assertIn("This is the demo", said["error"])
        self.assertNotIn("fetch", asked)

    UP_TO_DATE = {"available": False, "behind": 0, "current": "bbb"}
    MOVED = {"from": "aaa", "to": "bbb"}

    def test_code_moved_under_the_dashboard_offers_a_restart(self):
        with mock.patch.object(update, "check", return_value=dict(self.UP_TO_DATE)), \
                mock.patch.object(update, "moved", side_effect=lambda: dict(self.MOVED)):
            status, found = self.call("/api/update")
        self.assertEqual((status, found["available"]), (200, False))
        self.assertEqual(found["moved"], {**self.MOVED, "why_not": None})

    def test_check_updates_false_still_offers_the_restart(self):
        # The restart reads only the code folder, so turning off asking GitHub leaves it.
        cfg = {**store.load_config(), "dashboard": {"check_updates": False}}
        with mock.patch.object(update, "check") as check, \
                mock.patch.object(update, "moved", side_effect=lambda: dict(self.MOVED)):
            found = server.update_state(cfg)
        check.assert_not_called()
        self.assertEqual(found["moved"], {**self.MOVED, "why_not": None})

    def test_the_restart_answers_then_stops_the_dashboard(self):
        with mock.patch.object(update, "moved", side_effect=lambda: dict(self.MOVED)):
            # A plain server can't restart itself, so the page is told to restart it.
            self.assertEqual(self.call("/api/restart", {}),
                             (200, {**self.MOVED, "restarting": False, "server": server.SERVER_ID}))
            with mock.patch.object(self.httpd, "restart_soon", create=True) as restart:
                status, said = self.call("/api/restart", {})
                called_soon(restart)
        self.assertEqual((status, said["to"], said["restarting"]), (200, "bbb", True))
        restart.assert_called_once_with()

    def test_nothing_moved_is_no_reason_to_restart(self):
        with mock.patch.object(update, "moved", return_value=None), \
                mock.patch.object(self.httpd, "restart_soon", create=True) as restart:
            status, said = self.call("/api/restart", {})
        restart.assert_not_called()
        self.assertEqual(status, 400)
        self.assertIn("nothing to restart for", said["error"])

    def test_the_demo_says_how_to_restart_itself(self):
        # A restart starts `pyrite serve`, not the demo, so the demo is started again by hand.
        with mock.patch.object(server, "IS_EXAMPLE", True), \
                mock.patch.object(update, "check", return_value=dict(self.UP_TO_DATE)), \
                mock.patch.object(update, "moved", side_effect=lambda: dict(self.MOVED)):
            _, found = self.call("/api/update")
            with mock.patch.object(self.httpd, "restart_soon", create=True) as restart:
                status, said = self.call("/api/restart", {})
        self.assertIn("This is the demo", found["moved"]["why_not"])
        restart.assert_not_called()
        self.assertEqual(status, 400)
        self.assertIn("start the demo again", said["error"])

    def test_check_updates_false_refuses_the_update_too(self):
        cfg = {**store.load_config(), "dashboard": {"check_updates": False}}
        with mock.patch.object(server, "load_config", return_value=cfg), \
                mock.patch.object(update, "apply") as apply:
            status, said = self.call("/api/update", {})
        apply.assert_not_called()
        self.assertEqual(status, 400)
        self.assertIn("check_updates = false", said["error"])

    def test_a_run_going_holds_the_update_back(self):
        with mock.patch.object(update, "check", return_value=dict(self.BEHIND)), \
                mock.patch.object(tasks, "going", return_value="Claude run"):
            _, found = self.call("/api/update")
            self.assertIn("A Claude run is going", found["why_not"])
            with mock.patch.object(update, "apply") as apply:
                status, said = self.call("/api/update", {})
            apply.assert_not_called()
        self.assertEqual(status, 400)
        self.assertIn("A Claude run is going", said["error"])

    def test_the_update_says_what_changed_and_a_refusal_says_why(self):
        done = {"from": "aaa", "to": "bbb", "behind": 2, "packages": None}
        with mock.patch.object(update, "apply", return_value=done):
            status, said = self.call("/api/update", {})
        # A plain server can't restart itself, so the page is told to restart it.
        self.assertEqual((status, said["to"], said["restarting"], said["server"]), (200, "bbb", False, server.SERVER_ID))
        with mock.patch.object(update, "apply", side_effect=ValueError("Pyrite is already up to date.")):
            self.assertEqual(self.call("/api/update", {}), (400, {"error": "Pyrite is already up to date."}))

    def test_the_update_switches_branch_only_when_the_page_says_it_offered_that(self):
        done = {"from": "aaa", "to": "bbb", "behind": 2, "switched": True, "branch": "my-change", "packages": None}
        for body, switch in (({}, False), ({"switch": True}, True), ({"switch": "yes"}, False)):
            with self.subTest(body=body), mock.patch.object(update, "apply", return_value=done) as apply:
                self.call("/api/update", body)
                self.assertEqual(apply.call_args.kwargs["switch"], switch)

    def test_alive_names_this_server_and_its_workspace_by_a_mark(self):
        # #823: so `pyrite open` can tell it has another workspace. Anyone on the port can ask, so it's never the path.
        status, said = self.call("/api/alive")
        self.assertEqual((status, said), (200, {"server": server.SERVER_ID, "workspace": dashkey.mark(store.ROOT)}))
        self.assertRegex(said["workspace"], r"^[0-9a-f]{16,}$")
        self.assertNotEqual(said["workspace"], dashkey.mark(store.ROOT.parent))
        old = said["workspace"]
        with mock.patch.object(dashkey, "PATH", Path(self.enterContext(tempfile.TemporaryDirectory())) / "dashboard-key"):
            self.assertNotEqual(dashkey.mark(store.ROOT), old)  # Another key makes another mark, so a path can't be guessed from it.

    def test_the_page_can_have_github_asked_now(self):
        with mock.patch.object(update, "check", return_value={"available": False}) as check:
            for path, fresh in (("/api/update", False), ("/api/update?fresh=1", True)):
                self.call(path)
                self.assertEqual(check.call_args.kwargs, {"fresh": fresh})

    def test_alive_says_an_update_is_going(self):
        # `pyrite open` on another workspace stops this dashboard unless something is going here.
        with mock.patch.object(server, "_going", return_value=None), mock.patch.object(update, "going", return_value=True):
            self.assertIn("An update is going", self.call("/api/alive?going=1")[1]["going"])

    def test_alive_says_whats_going_when_asked(self):
        for going, said in ((None, None), ("A sweep is going.", "A sweep is going.")):
            with mock.patch.object(server, "_going", return_value=going):
                self.assertEqual(self.call("/api/alive?going=1")[1]["going"], said)
        with mock.patch.object(server, "_going", side_effect=ValueError("The database is busy.")):
            self.assertEqual(self.call("/api/alive?going=1")[1]["going"], "The database is busy.")

    def test_the_state_names_this_server_and_the_code_it_started_on(self):
        # So a page can tell the dashboard restarted under it, and whether on other code.
        with mock.patch.object(server.STATE, "get", return_value={"jobs": []}), \
                mock.patch.object(update, "started", return_value="aaa1111"):
            status, found = self.call("/api/state")
        self.assertEqual(status, 200)
        self.assertEqual(found, {"jobs": [], "server": server.SERVER_ID, "code": "aaa1111"})


class AutoUpdate(unittest.TestCase):
    """Install updates automatically: the dashboard doing what Update and restart does, without the click."""

    BEHIND = {"available": True, "behind": 2, "changes": ["Add b", "Add a"], "current": "aaa", "latest": "bbb", "branch": "main",
              "why_not": None, "switch": False}
    DONE = {"from": "aaa", "to": "bbb", "behind": 2, "switched": False, "branch": "main", "packages": None}

    def cfg(self, **dashboard):
        return {**store.load_config(), "dashboard": dashboard}

    def look(self, cfg, found=None, going=None, done=None):
        """One look with GitHub's main as `found`, the run going as `going`, and what the update did as `done`, or the
        error it raised. The update and the restart are mocks, to be asked what was called."""
        self.httpd = mock.Mock()
        with mock.patch.object(update, "check", return_value=dict(found or self.BEHIND)) as self.checked, \
                mock.patch.object(update, "moved", return_value=None), \
                mock.patch.object(tasks, "going", return_value=going), \
                mock.patch.object(update, "apply", side_effect=done if isinstance(done, Exception) else None,
                                  return_value=done or dict(self.DONE)) as self.applied, \
                mock.patch("builtins.print"):
            return server.auto_update(self.httpd, cfg)

    def test_its_off_unless_turned_on(self):
        self.assertFalse(server.auto_updates_on(store.load_config()))
        for cfg in (store.load_config(), self.cfg(), self.cfg(auto_update=False), self.cfg(auto_update="yes")):
            with self.subTest(cfg=cfg.get("dashboard")):
                self.assertIsNone(self.look(cfg))
                self.checked.assert_not_called()
                self.applied.assert_not_called()

    def test_check_updates_false_turns_it_off_too(self):
        # That promises GitHub is never asked, whatever else is set.
        self.assertIsNone(self.look(self.cfg(check_updates=False, auto_update=True)))
        self.checked.assert_not_called()
        self.applied.assert_not_called()

    def test_an_update_that_can_be_done_is_installed_and_the_dashboard_restarts_on_it(self):
        self.assertEqual(self.look(self.cfg(auto_update=True)), self.DONE)
        # Only ever as the button does it, never switching branch.
        self.applied.assert_called_once_with(switch=False, around=server._code_moves)
        self.httpd.restart_soon.assert_called_once_with()

    def test_one_that_was_cut_off_is_done_again(self):
        self.assertEqual(self.look(self.cfg(auto_update=True), {**self.BEHIND, "cut_off": "The last update was cut off partway."}), self.DONE)

    def test_it_holds_back_wherever_the_dialog_would_say_why_or_ask_first(self):
        held = {
            "nothing to update to": {"found": {"available": False, "behind": 0, "current": "aaa"}},
            "edits of your own": {"found": {**self.BEHIND, "why_not": "Pyrite's code folder has edits of your own."}},
            "a run going": {"going": "Claude run"},
            "a switch to main": {"found": {**self.BEHIND, "branch": "done-work", "switch": True}},
            "GitHub unreachable": {"found": {"available": False, "error": "Couldn't check GitHub for a newer Pyrite."}},
        }
        for why, kw in held.items():
            with self.subTest(why=why):
                self.assertIsNone(self.look(self.cfg(auto_update=True), **kw))
                self.applied.assert_not_called()
                self.httpd.restart_soon.assert_not_called()

    def test_an_update_refused_after_the_look_waits_for_the_next(self):
        refused = ValueError("An update or a check is already going. Try again in a moment.")
        self.assertIsNone(self.look(self.cfg(auto_update=True), done=refused))
        self.httpd.restart_soon.assert_not_called()

    def test_the_demo_never_updates_itself(self):
        with mock.patch.object(server, "IS_EXAMPLE", True):
            self.assertIsNone(self.look(self.cfg(auto_update=True)))
        self.checked.assert_not_called()
        self.applied.assert_not_called()

    def loop(self, configs, looks):
        """Run the loop with no waits, reading search.toml as `configs` and each look doing `looks`, until it ends."""
        stop = threading.Event()
        with mock.patch.object(server, "AUTO_FIRST", 0), mock.patch.object(server, "AUTO_EVERY", 0), \
                mock.patch.object(server, "load_config", side_effect=configs) as read, \
                mock.patch.object(server, "auto_update", side_effect=looks) as looked, \
                mock.patch.object(server.traceback, "print_exc") as printed:
            server._auto_updates("httpd", stop)
        return read, looked, printed

    def test_the_setting_is_read_afresh_for_each_look_until_an_update_is_installed(self):
        off, on = self.cfg(), self.cfg(auto_update=True)
        read, looked, printed = self.loop([off, on, on], [None, None, dict(self.DONE)])
        self.assertEqual(read.call_count, 3)
        self.assertEqual([call.args for call in looked.call_args_list], [("httpd", off), ("httpd", on), ("httpd", on)])
        printed.assert_not_called()

    def test_a_search_toml_that_doesnt_read_is_waited_out(self):
        on = self.cfg(auto_update=True)
        broken = [store.ConfigError("profile/search.toml: bad"), SystemExit("There's no search.toml."), OSError("gone"), on]
        _read, looked, _printed = self.loop(broken, [dict(self.DONE)])
        looked.assert_called_once_with("httpd", on)

    def test_a_look_that_breaks_is_tried_again_at_the_next(self):
        on = self.cfg(auto_update=True)
        _read, looked, printed = self.loop([on, on], [RuntimeError("boom"), dict(self.DONE)])
        self.assertEqual(looked.call_count, 2)
        printed.assert_called_once_with()

    def test_the_loop_ends_with_the_dashboard(self):
        stop = threading.Event()
        stop.set()
        with mock.patch.object(server, "auto_update") as looked:
            server._auto_updates("httpd", stop)
        looked.assert_not_called()


class LacksAPackage(Clones):
    """An update that went on without a package it couldn't install says so until a dashboard starts with it (#938)."""

    def setUp(self):
        super().setUp()
        self.home = self.copy.parent / "workspace"
        (self.home / "data").mkdir(parents=True)

    def updated(self, why="", asks="contoso-paper>=1.2,<2"):
        self.push(update.REQUIREMENTS, f"# What the documents need\n{asks}\n", "Ask for a package")
        with mock.patch.object(update, "_install", return_value=why):
            update.apply(self.copy, self.home)

    def starts(self, have=None):
        """What a dashboard that has just started says, with this version of the package there, or none."""
        update._lacks.clear()
        self.addCleanup(update._lacks.clear)
        found = {"return_value": have} if have else {"side_effect": update.metadata.PackageNotFoundError}
        with mock.patch.object(update.metadata, "version", **found):
            return update.lacks(self.copy, self.home)

    def test_its_said_until_a_dashboard_starts_with_the_package(self):
        self.updated(why="pip isn't there.")
        self.assertTrue(self.starts())
        self.assertTrue(self.starts("1.1.9"))
        self.assertTrue(self.starts("2.0"))
        self.assertFalse(self.starts("1.2"))
        self.assertFalse(self.starts(), "It's over once one has started with it.")

    def test_one_installed_while_the_dashboard_runs_is_there_from_its_next_start(self):
        self.updated(why="pip isn't there.")
        self.assertTrue(self.starts())
        with mock.patch.object(update.metadata, "version", return_value="1.2.0"):
            self.assertTrue(update.lacks(self.copy, self.home))
        self.assertFalse(self.starts("1.2.0"))

    def test_an_update_that_installed_it_or_a_computer_that_never_had_it_says_nothing(self):
        self.assertFalse(self.starts())
        self.updated()
        self.assertFalse(self.starts())
        self.updated(why="No network.", asks="contoso-paper>=1.3")
        self.updated(asks="contoso-paper>=1.4")
        self.assertFalse(self.starts())

    def test_the_page_hears_of_it_with_updates_on_or_off(self):
        for cfg in ({}, {"dashboard": {"check_updates": False}}):
            for lacks in (True, False):
                with self.subTest(cfg=cfg, lacks=lacks), mock.patch.object(update, "lacks", return_value=lacks), \
                        mock.patch.object(update, "moved", return_value=None), mock.patch.object(update, "check", return_value={"available": False}):
                    self.assertEqual(server.update_state(cfg).get("lacks", False), lacks)


class OnTheDashboard(OnThePage, ClaudeRun):
    BEHIND = {**AutoUpdate.BEHIND, "workspace": [], "moved": None}

    def opened(self, page, **info):
        page.route("**/api/update*", lambda route: route.fulfill(json={**self.BEHIND, **info}))
        page.evaluate("checkUpdate()")
        page.click("#update-open")
        page.wait_for_function("() => !document.getElementById('update-go').disabled")

    def test_whats_new_shows_twenty_lines_and_the_rest_when_asked(self):
        notes = [{"heading": "Added", "entries": [f"Thing {n}." for n in range(12)]},
                 {"heading": "Fixed", "entries": ["<b>Fault</b> 0 <img src=x>", *(f"Fault {n}." for n in range(1, 22))]}]

        def look(page, _dialogs):
            self.opened(page, notes=notes)
            first = page.locator("#update-changes li").all_inner_texts()
            headings = page.locator("#update-changes h3").all_inner_texts()
            page.focus("#update-changes button")
            self.assertEqual(page.inner_text("#update-changes button"), "and 14 more")
            page.keyboard.press("Enter")
            page.wait_for_function("() => document.activeElement.textContent === 'Fault 8.'")
            page.evaluate("showUpdate(updateInfo)")  # As when the code folder has been read again.
            return first, headings, page.locator("#update-changes li").all_inner_texts(), page.evaluate("document.activeElement.textContent")
        first, headings, every, focus = self.on_page(look)
        said = [entry for each in notes for entry in each["entries"]]
        self.assertEqual((first, headings, every), (said[:20], ["Added", "Fixed"], said))
        self.assertEqual(focus, "Fault 8.")

    def test_one_with_no_notes_lists_its_commits(self):
        def look(page, _dialogs):
            self.opened(page, notes=[])
            return page.locator("#update-changes li").all_inner_texts(), page.locator("#update-changes button").count()
        self.assertEqual(self.on_page(look), (["Add b", "Add a"], 0))

    def test_one_that_was_cut_off_is_said_beside_the_button_that_does_it_again(self):
        said = "The last update was cut off partway, so Pyrite's code was put back as it was before it."

        def look(page, _dialogs):
            self.opened(page, notes=[], cut_off=said)
            first = page.inner_text("#update-error"), page.inner_text("#update-go")
            page.evaluate("(why) => showUpdate({ ...updateInfo, why_not: why })", "A Claude run is going.")
            return first, page.inner_text("#update-note")
        self.assertEqual(self.on_page(look), ((said, "Try again"), "A Claude run is going."))

    def test_a_package_it_couldnt_install_is_under_the_status_line_and_counted(self):
        def look(page, _dialogs):
            page.wait_for_function("() => document.getElementById('status-text').textContent.includes('Boards')")
            before = page.locator("#status-pop .alert").count()
            page.route("**/api/update*", lambda route: route.fulfill(json={"available": False, "off": True, "moved": None, "lacks": True}))
            page.evaluate("checkUpdate()")
            page.wait_for_function("(n) => document.getElementById('status-text').textContent.includes(`${n} problem`)", arg=before + 1)
            page.click("#status")
            return page.inner_text("#update-lacks")
        self.assertEqual(self.on_page(look), "Pyrite was updated, but a package it needs couldn't be installed. "
                         "Run `pip install -r tools/requirements.txt`, then restart the dashboard.")


class Restart(unittest.TestCase):
    def test_the_dashboard_stops_serving_and_marks_itself_for_a_restart(self):
        httpd = server.make_server(0)
        serving = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05})
        serving.start()
        try:
            httpd.restart_soon()
            serving.join(timeout=5)
            self.assertFalse(serving.is_alive())
            self.assertTrue(httpd.restarting)
        finally:
            httpd.server_close()

    def test_serve_starts_a_new_dashboard_once_an_update_stopped_this_one(self):
        stopped = mock.Mock(restarting=True)
        with mock.patch.object(server, "make_server", return_value=stopped), \
                mock.patch.object(launch, "restart", return_value=True) as restart, \
                mock.patch.object(update, "remember_start") as remember, \
                mock.patch("builtins.print"):
            server.serve(8790)
        stopped.server_close.assert_called_once()
        restart.assert_called_once_with(8790, None)
        # The code it started on, so it can tell when the folder moves under it.
        remember.assert_called_once_with()

    def test_under_systemd_the_dashboard_replaces_itself_rather_than_starting_another(self):
        # A separate process would be outside the unit: `systemctl --user stop` couldn't reach it (#314).
        stopped = mock.Mock(restarting=True, restart_home=None, restart_reason="")
        with mock.patch.object(server, "make_server", return_value=stopped), \
                mock.patch.object(launch, "restart") as restart, \
                mock.patch.object(launch.os, "execve", side_effect=SystemExit(0)) as execve, \
                mock.patch.object(launch.os, "chdir"), \
                mock.patch.object(launch.sys, "platform", "linux"), \
                mock.patch.dict("os.environ", {"INVOCATION_ID": "0123abcd", "SYSTEMD_EXEC_PID": str(os.getpid())}), \
                mock.patch.object(update, "remember_start"), \
                mock.patch("builtins.print"):
            with self.assertRaises(SystemExit):
                server.serve(8790)
        stopped.server_close.assert_called_once()
        restart.assert_not_called()
        program, args, env = execve.call_args.args
        self.assertEqual(program, launch.sys.executable)
        self.assertEqual(args[-3:], ["serve", "--port", "8790"])
        self.assertEqual(env["INVOCATION_ID"], "0123abcd")

    def test_under_systemd_a_replacement_that_cant_start_fails_the_unit_so_systemd_starts_it_again(self):
        stopped = mock.Mock(restarting=True, restart_home=None, restart_reason="")
        with mock.patch.object(server, "make_server", return_value=stopped), \
                mock.patch.object(launch, "restart") as restart, \
                mock.patch.object(launch.os, "execve", side_effect=FileNotFoundError("no such file")), \
                mock.patch.object(launch.os, "chdir"), \
                mock.patch.object(launch.sys, "platform", "linux"), \
                mock.patch.dict("os.environ", {"INVOCATION_ID": "0123abcd", "SYSTEMD_EXEC_PID": str(os.getpid())}), \
                mock.patch.object(update, "remember_start"), \
                mock.patch("builtins.print"):
            with self.assertRaises(SystemExit) as stop:
                server.serve(8790)
        self.assertEqual(stop.exception.code, 1)
        restart.assert_not_called()

    def test_on_windows_the_dashboard_starts_another_as_before_whatever_the_environment(self):
        stopped = mock.Mock(restarting=True, restart_home=None, restart_reason="")
        with mock.patch.object(server, "make_server", return_value=stopped), \
                mock.patch.object(launch, "restart", return_value=True) as restart, \
                mock.patch.object(launch.os, "execve") as execve, \
                mock.patch.object(launch.sys, "platform", "win32"), \
                mock.patch.dict("os.environ", {"INVOCATION_ID": "0123abcd", "SYSTEMD_EXEC_PID": str(os.getpid())}), \
                mock.patch.object(update, "remember_start"), \
                mock.patch("builtins.print"):
            server.serve(8790)
        restart.assert_called_once_with(8790, None)
        execve.assert_not_called()

    def test_only_the_process_systemd_started_counts_as_under_systemd(self):
        # A dashboard run by hand from a terminal a unit started, as GNOME's is, has INVOCATION_ID too, and goes on
        # starting a separate dashboard that outlives the terminal.
        with mock.patch.object(launch.sys, "platform", "linux"):
            with mock.patch.dict("os.environ", {"INVOCATION_ID": "0123abcd", "SYSTEMD_EXEC_PID": str(os.getpid() + 1)}):
                self.assertFalse(launch.supervised())
            with mock.patch.dict("os.environ", {"INVOCATION_ID": "0123abcd", "SYSTEMD_EXEC_PID": str(os.getpid())}):
                self.assertTrue(launch.supervised())
            with mock.patch.dict("os.environ", {"SYSTEMD_EXEC_PID": str(os.getpid())}, clear=True):
                self.assertFalse(launch.supervised())

    def test_a_dashboard_a_units_wrapper_script_started_counts_while_it_writes_to_the_journal(self):
        # A script in ExecStart that runs `pyrite serve` without exec: a separate dashboard would end with the unit once
        # the script ends (#345). Its errors still go to the unit's journal, unlike a terminal's.
        stream = os.fstat(2)
        here = {"INVOCATION_ID": "0123abcd", "SYSTEMD_EXEC_PID": str(os.getpid() + 1)}
        with mock.patch.object(launch.sys, "platform", "linux"):
            with mock.patch.dict("os.environ", {**here, "JOURNAL_STREAM": f"{stream.st_dev}:{stream.st_ino}"}):
                self.assertTrue(launch.supervised())
            for other in (f"{stream.st_dev}:{stream.st_ino + 1}", "", "nonsense", "1:2:3"):
                with self.subTest(other), mock.patch.dict("os.environ", {**here, "JOURNAL_STREAM": other}):
                    self.assertFalse(launch.supervised())
            with mock.patch.dict("os.environ", {"JOURNAL_STREAM": f"{stream.st_dev}:{stream.st_ino}"}, clear=True):
                self.assertFalse(launch.supervised())

    def test_serve_looks_for_updates_to_install_until_it_stops(self):
        stopped = mock.Mock(restarting=False)
        seen = []
        with mock.patch.object(server, "make_server", return_value=stopped), \
                mock.patch.object(server, "IS_EXAMPLE", False), \
                mock.patch.object(server, "_auto_updates", side_effect=lambda httpd, stop: seen.append((httpd, stop))) as looks, \
                mock.patch.object(update, "remember_start"), \
                mock.patch("builtins.print"):
            server.serve(8790)
            for thread in threading.enumerate():
                if thread.name == "pyrite-auto-update":
                    thread.join(timeout=5)
        looks.assert_called_once()
        httpd, stop = seen[0]
        self.assertIs(httpd, stopped)
        self.assertTrue(stop.is_set())

    def test_the_demo_never_looks(self):
        stopped = mock.Mock(restarting=False)
        with mock.patch.object(server, "make_server", return_value=stopped), \
                mock.patch.object(server, "IS_EXAMPLE", True), \
                mock.patch.object(server, "_auto_updates") as looks, \
                mock.patch.object(update, "remember_start"), \
                mock.patch("builtins.print"):
            server.serve(8790)
        looks.assert_not_called()

    def test_a_port_still_held_is_tried_again(self):
        gone, up = mock.Mock(), mock.Mock()
        gone.poll.return_value, up.poll.return_value = 1, None
        with mock.patch.object(launch, "start", side_effect=[gone, up]) as start, \
                mock.patch.object(launch, "answering", side_effect=[True]), \
                mock.patch.object(launch.time, "sleep"):
            self.assertTrue(launch.restart(8790))
        self.assertEqual(start.call_count, 2)


if __name__ == "__main__":
    unittest.main()
