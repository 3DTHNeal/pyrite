"""An update git couldn't finish: the code is put right by the Pyrite that began it, by the next look for an update, or by the
next start, and nothing of the person's own in the folder is lost."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.
from support import CODE_ROOT

from pyrite import halfway, update
from test_update import Clones

MAIN = "from .other import WORD\n\n\ndef run():\n    print('ran', WORD)\n"


@unittest.skipUnless(shutil.which("git"), "needs git")
class Halfway(Clones):
    """`old` and `new` are what git holds of each file before the update and after it. The package's two files don't work with one
    another's other version."""
    OLD = {"README.md": "Pyrite.\n", "tools/pyrite/__init__.py": "", "tools/pyrite/__main__.py": MAIN,
           "tools/pyrite/other.py": "WORD = 'old'\n", "tools/pyrite/same.py": "same = 1\n", "docs/goes.md": "Goes.\n", "swap": "A file.\n",
           "long.md": "An old line.\n" * 40}
    NEW = {**OLD, "tools/pyrite/__main__.py": MAIN.replace("WORD", "NAME"), "tools/pyrite/other.py": "NAME = 'new'\n",
           "tools/pyrite/added.py": "added = 1\n" * 50, "deep/er/added.md": "Added.\n", "swap/in.md": "In a folder.\n",
           "long.md": "A new line!\n" * 40}
    del NEW["docs/goes.md"], NEW["swap"]

    def setUp(self):
        super().setUp()
        both = {"tools/pyrite.py": (CODE_ROOT / "tools" / "pyrite.py").read_text(encoding="utf-8"), ".gitignore": "*.db\n",
                "tools/pyrite/halfway.py": (CODE_ROOT / "tools" / "pyrite" / "halfway.py").read_text(encoding="utf-8")}
        self.commit_all({**self.OLD, **both}, "Old")
        self.git(self.copy, "pull", "-q")
        self.commit_all({**self.NEW, **both}, "New")
        self.git(self.copy, "fetch", "-q", "origin", "main")
        self.old, self.new = (self.git(self.copy, "rev-parse", at) for at in ("HEAD", "origin/main"))
        self.mine = {"notes.txt": "Mine.\n", "docs/mine.md": "Mine too.\n", "tools/pyrite/mine.db": "And ignored.\n"}
        self.put(self.mine)
        # Other tests run git at the same time, and where the system can't say in which folder, theirs would count.
        self.runs = self.enterContext(mock.patch.object(halfway, "git_runs", return_value=False))
        self.before = self.files()
        self.after = {name: text for name, text in {**self.before, **self.NEW}.items() if name not in ("docs/goes.md", "swap")}

    def commit_all(self, files, subject):
        for name in self.git(self.upstream, "ls-files").splitlines():
            (self.upstream / name).unlink()
        for folder in ("docs", "swap"):
            shutil.rmtree(self.upstream / folder, ignore_errors=True)
        self.put(files, self.upstream)
        self.git(self.upstream, "add", "-A")
        self.git(self.upstream, "commit", "-q", "-m", subject)
        self.git(self.upstream, "push", "-q", "origin", "main")

    def put(self, files, folder=None):
        for name, text in files.items():
            path = (folder or self.copy) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")

    def files(self):
        """Every file in the code folder but git's own, read as git holds it, whatever its lines end in."""
        found = {path.relative_to(self.copy): path for path in self.copy.rglob("*") if path.is_file()}
        return {name.as_posix(): path.read_text(encoding="utf-8") for name, path in found.items() if not {".git", "__pycache__"} & set(name.parts)}

    def cut(self):
        """What git leaves when it's stopped with some of the files written: one it was still writing, and its lock."""
        for name in ("docs/goes.md", "swap"):
            (self.copy / name).unlink()
        (self.copy / "swap").mkdir()  # Made for swap/in.md, which never came.
        self.put({name: self.NEW[name] for name in ("tools/pyrite/__main__.py", "deep/er/added.md")})
        self.put({"tools/pyrite/added.py": self.NEW["tools/pyrite/added.py"][:77], "long.md": self.NEW["long.md"][:99]})
        (self.copy / ".git" / "index.lock").write_bytes(b"DIRC")

    def assert_as_it_was(self):
        self.assertEqual(self.files(), self.before)
        self.assertEqual(self.git(self.copy, "status", "--porcelain", "--untracked-files=no"), "")
        self.assertFalse((self.copy / ".git" / "index.lock").exists())
        self.assertFalse(halfway.pending(self.copy))

    def failing(self):
        """git as it is but for the merge, which stops partway."""
        real = update._git

        def git(repo, *args, **kw):
            if args[0] != "merge":
                return real(repo, *args, **kw)
            self.cut()
            raise update.GitError("unable to unlink old 'tools/pyrite/other.py'")
        return mock.patch.object(update, "_git", git)

    def begun(self):
        with halfway.held(self.copy):
            halfway.begin(self.copy, self.old, self.new)
        self.cut()

    def start(self, **env):
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", **env}
        return subprocess.run([sys.executable, str(self.copy / "tools" / "pyrite.py")], cwd=self.copy.parent, env=env, capture_output=True,
                              text=True, timeout=120)

    def test_when_git_fails_the_code_really_is_as_it_was(self):
        with self.failing(), self.assertRaisesRegex(ValueError, "the code is as it was: unable to unlink"):
            update.apply(self.copy)
        self.assert_as_it_was()
        update.apply(self.copy)  # And the update can still be done.
        self.assertEqual(self.files(), self.after)

    def test_a_start_after_a_cut_off_update_puts_the_code_right_before_it_loads(self):
        self.begun()
        (self.copy / ".git" / "index.lock").unlink()
        done = self.start()
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "ran old"), done.stderr)
        self.assertIn("The last update was cut off partway, so Pyrite's code was put back as it was before it.", done.stderr)
        self.assert_as_it_was()
        self.assertEqual(self.start().stderr, "")

    def test_a_look_after_a_cut_off_update_offers_it_again_and_says_so(self):
        self.begun()
        found = self.check()
        self.assertEqual((found["available"], found["why_not"], found.get("tried")), (True, None, None))
        self.assertIn("put back as it was before it", found["cut_off"])
        self.assert_as_it_was()
        update.apply(self.copy)
        self.assertEqual(halfway.cut_off(self.copy), "")

    def test_one_cut_off_after_git_moved_head_is_finished(self):
        self.begun()
        (self.copy / ".git" / "index.lock").unlink()
        self.git(self.copy, "update-ref", "HEAD", self.new)
        self.assertIn("the rest of it was put in place", halfway.recover(self.copy))
        self.assertEqual(self.files(), self.after)
        self.assertEqual(self.git(self.copy, "status", "--porcelain", "--untracked-files=no"), "")

    def test_git_that_finished_and_still_ended_badly_has_updated(self):
        real = update._git

        def git(repo, *args, **kw):
            said = real(repo, *args, **kw)
            if args[0] == "merge":
                raise update.GitError("a hook failed")
            return said
        with mock.patch.object(update, "_git", git):
            self.assertEqual(update.apply(self.copy)["behind"], 1)
        self.assertEqual(self.git(self.copy, "rev-parse", "HEAD"), self.new)

    def test_what_you_changed_since_is_never_touched(self):
        self.begun()
        yours = {"long.md": "My own words.\n", "deep/er/added.md": "Added. And more of mine.\n", "tools/pyrite/same.py": "same = 2\n",
                 "deep/mine.md": "Here too.\n"}
        self.put(yours)
        self.assertIn("deep/er/added.md and 1 more had been changed since, and were left alone", halfway.recover(self.copy))
        self.assertEqual(self.files(), {**self.before, **yours})
        self.assertFalse(halfway.pending(self.copy))

    def test_something_of_yours_where_a_file_was_is_kept_and_named(self):
        self.begun()
        self.put({"swap/mine.md": "In the folder it made.\n"})
        with self.assertRaisesRegex(halfway.Stuck, r"swap couldn't be put right \(something else is in its place\)"):
            halfway.recover(self.copy)
        self.assertEqual((self.copy / "swap" / "mine.md").read_text(encoding="utf-8"), "In the folder it made.\n")
        (self.copy / "swap" / "mine.md").unlink()
        halfway.recover(self.copy)
        self.assert_as_it_was()

    def test_a_file_that_cant_be_written_is_named_never_called_your_edit_and_tried_again(self):
        real = halfway._git

        def git(repo, *args, given=b""):
            if args[0] == "checkout-index":
                raise halfway.Stuck("git checkout-index says: error: unable to unlink old 'long.md'")
            return real(repo, *args, given=given)
        with mock.patch.object(halfway, "_git", git):
            with self.failing(), self.assertRaises(ValueError) as caught:
                update.apply(self.copy)
            self.assertIn("Part of Pyrite's code is the newer one's, and it can't be put right yet", str(caught.exception))
            self.assertNotIn("as it was", str(caught.exception))
            found = self.check()
            self.assertIn("unable to unlink old 'long.md'", found["why_not"])
            self.assertNotIn("edits of your own", found["why_not"])
            with self.assertRaisesRegex(SystemExit, "Then start Pyrite again") as refused:  # Half of each doesn't load.
                halfway.at_start(self.copy)
            self.assertIn("get Pyrite again into a new folder", str(refused.exception))
        self.assertIsNone(self.check()["why_not"])
        self.assert_as_it_was()

    def test_an_index_the_power_cut_off_is_written_again(self):
        # Every start stopped at "index file smaller than expected", though every file was whole.
        index = self.copy / ".git" / "index"
        for what in ("zeros", "empty", "gone", "its end lost"):
            for moved in (True, False):
                with self.subTest(index=what, moved=moved):
                    self.git(self.copy, "reset", "-q", "--hard", self.old)
                    self.put(self.mine)
                    with halfway.held(self.copy):
                        halfway.begin(self.copy, self.old, self.new)
                    if moved:
                        self.git(self.copy, "merge", "-q", "--ff-only", self.new)
                    else:
                        self.cut()
                        (self.copy / ".git" / "index.lock").unlink()
                    held = index.read_bytes()
                    index.unlink()
                    if what != "gone":
                        index.write_bytes({"zeros": b"\0" * len(held), "empty": b"", "its end lost": held[:60] + b"\0" * (len(held) - 60)}[what])
                    done = self.start()
                    self.assertEqual(done.returncode, 0, done.stderr)
                    self.assertEqual(self.files(), self.after if moved else self.before)
                    self.assertEqual(self.git(self.copy, "status", "--porcelain", "--untracked-files=no"), "")
                    self.assertFalse(halfway.pending(self.copy))

    def test_code_that_loads_starts_when_it_cant_be_put_right(self):
        # What can't be done here is told apart from what keeps Pyrite from running, which only code that doesn't load does.
        nowhere = {"PATH": str(self.copy.parent / "nothing-here")}
        for what, env, said in (("no git", nowhere, "Some of Pyrite's code may be the newer one's"),
                                ("a folder in the way", {}, "Part of Pyrite's code is the newer one's")):
            with self.subTest(what):
                with halfway.held(self.copy):
                    halfway.begin(self.copy, self.old, self.new)
                if not env:
                    main = self.copy / "tools" / "pyrite" / "__main__.py"
                    old = main.read_bytes()  # As git wrote it, whatever its lines end in.
                    self.cut()
                    main.write_bytes(old)
                    self.put({"swap/mine.md": "Mine.\n"})
                done = self.start(**env)
                self.assertEqual((done.returncode, done.stdout.strip()), (0, "ran old"), done.stderr)
                self.assertEqual(done.stderr.count("The last update was cut off partway"), 1, done.stderr)
                self.assertIn(said, done.stderr)
                self.assertIn("Pyrite is starting all the same", done.stderr)
                self.assertIn("get Pyrite again into a new folder", done.stderr)
                self.assertTrue(halfway.pending(self.copy))  # The next start may be able to.
                if not env:
                    shutil.rmtree(self.copy / "swap")
                self.assertEqual(self.start().returncode, 0)
                self.assert_as_it_was()

    def test_what_git_no_longer_has_is_given_up_once_the_code_loads(self):
        with halfway.held(self.copy):
            halfway.begin(self.copy, self.old, self.new)
        marker = halfway.folder(self.copy) / halfway.MARKER
        marker.write_text(marker.read_text(encoding="utf-8").replace(self.new, "1" * 40), encoding="utf-8")
        done = self.start()
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "ran old"), done.stderr)
        self.assertIn("git no longer has all of the code it was moving", done.stderr)
        self.assertFalse(halfway.pending(self.copy))
        self.assertEqual(self.start().stderr, "")

    def test_code_that_doesnt_load_says_how_to_get_pyrite_again(self):
        with halfway.held(self.copy):
            halfway.begin(self.copy, self.old, self.new)
        self.cut()
        for _again in range(2):
            done = self.start(PATH=str(self.copy.parent / "nothing-here"))
            self.assertEqual((done.returncode, done.stdout), (1, ""))
            self.assertIn("git, which it needs for that, can't be found", done.stderr)
            self.assertIn("get Pyrite again into a new folder, as https://", done.stderr)
        self.assertEqual(self.start().stdout.strip(), "ran old")

    def test_the_launchers_step_leaves_code_that_loads_to_the_start(self):
        with halfway.held(self.copy):
            halfway.begin(self.copy, self.old, self.new)
        env = {**os.environ, "PATH": str(self.copy.parent / "nothing-here")}
        step = [sys.executable, str(self.copy / ".git" / "pyrite-update" / "finish.py"), str(self.copy)]
        done = subprocess.run(step, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.put({"tools/pyrite.py": "import os\n\ndef mend("})
        done = subprocess.run(step, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 1)
        self.assertIn("get Pyrite again", done.stderr)

    def test_a_refusal_with_no_window_is_in_the_log_of_what_broke(self):
        from pyrite import errorlog
        with mock.patch.object(errorlog, "path", return_value=self.copy.parent / "errors.log"), mock.patch.object(sys, "stderr", None), \
                self.assertRaises(SystemExit):
            halfway._refuse("Why.")
        self.assertIn("Pyrite didn't start: an update was cut off", (self.copy.parent / "errors.log").read_text(encoding="utf-8"))

    def test_a_file_of_yours_where_the_new_code_has_a_folder_is_named(self):
        # What it said was git's last line, "Aborting".
        for name in ("deep", "deep/er"):
            with self.subTest(name):
                self.put({name: "Mine.\n"})
                with self.assertRaisesRegex(ValueError, f"The newer Pyrite has a folder at .*{re.escape(str(Path(name)))}, where you have a file of your own"):
                    update.apply(self.copy)
                self.assertEqual((self.copy / name).read_text(encoding="utf-8"), "Mine.\n")
                self.assertFalse(halfway.pending(self.copy))
                (self.copy / name).unlink()
        shutil.rmtree(self.copy / "deep")
        update.apply(self.copy)  # "swap", a file of Pyrite's own that becomes a folder, isn't yours.
        self.assertEqual(self.files(), self.after)

    def test_a_file_of_yours_where_the_new_code_has_one_stops_it_before_it_begins(self):
        for name, text in (("deep/er/added.md", "Mine.\n"), ("deep/er/added.md", self.NEW["deep/er/added.md"]), ("tools/pyrite/added.py", "")):
            with self.subTest(name=name, text=text):
                self.put({name: text})
                here = self.files()
                with self.assertRaisesRegex(ValueError, "the code is as it was: The newer Pyrite has a file at .*where you have something"):
                    update.apply(self.copy)
                self.assertEqual(self.files(), here)
                self.assertFalse(halfway.pending(self.copy))
                (self.copy / name).unlink()

    def test_a_file_of_yours_that_git_ignores_stops_it_too(self):
        self.put({"tools/pyrite/mine.db": "Pyrite's.\n"}, self.upstream)
        self.git(self.upstream, "add", "-f", "tools/pyrite/mine.db")
        self.git(self.upstream, "commit", "-qm", "A file git ignores here")
        self.git(self.upstream, "push", "-q", "origin", "main")
        with self.assertRaisesRegex(ValueError, "mine.db, where you have something of your own"):
            update.apply(self.copy)
        self.assertEqual(self.files(), self.before)

    def test_a_lock_that_was_there_already_is_never_deleted(self):
        lock = self.copy / ".git" / "index.lock"
        lock.write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "Another git command is using Pyrite's code folder"):
            update.apply(self.copy)
        self.assertTrue(lock.exists())
        self.assertEqual(self.files(), self.before)

    def test_while_git_still_runs_nothing_is_touched(self):
        self.begun()
        self.runs.return_value = True
        here = self.files()
        with self.assertRaisesRegex(halfway.Stuck, "A git command is still running"):
            halfway.recover(self.copy, wait=0)
        self.assertEqual(self.files(), here)
        self.assertTrue((self.copy / ".git" / "index.lock").exists())
        self.assertTrue(halfway.pending(self.copy))

    def test_an_update_that_another_pyrite_is_doing_now_is_left_to_it(self):
        self.begun()
        here = self.files()
        with halfway.held(self.copy), self.assertRaisesRegex(halfway.Stuck, "is being updated right now"):
            halfway.recover(self.copy)
        self.assertEqual(self.files(), here)

    def test_a_folder_moved_on_by_hand_since_is_left_as_it_is(self):
        self.begun()
        (self.copy / ".git" / "index.lock").unlink()
        self.git(self.copy, "add", "-A")
        self.git(self.copy, "commit", "-qm", "Mine")
        here = self.files()
        self.assertEqual(halfway.recover(self.copy), "")
        self.assertEqual(self.files(), here)
        self.assertFalse(halfway.pending(self.copy))

    def test_a_linked_worktree_keeps_its_marker_in_its_own_folder_of_git(self):
        linked = self.copy.parent / "linked"
        self.git(self.copy, "worktree", "add", "-q", "--detach", str(linked), self.old)
        self.copy = linked
        with halfway.held(linked):
            halfway.begin(linked, self.old, self.new)
        self.put({"tools/pyrite/__main__.py": self.NEW["tools/pyrite/__main__.py"]})
        done = self.start()
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "ran old"), done.stderr)


@unittest.skipUnless(shutil.which("git") and Path("/proc/self/cwd").exists(), "needs git, and a system that says what runs where")
class WhatRuns(unittest.TestCase):
    """Which programs in the folder are a git that could still be moving the code."""

    def running(self, name, *args):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        subprocess.run(["git", "init", "-q", str(folder / "code")], check=True)
        program = shutil.which("git") if name == "git" else shutil.copy(shutil.which("sleep"), folder / name)
        process = subprocess.Popen([str(program), *args], cwd=folder / "code", stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
        self.addCleanup(process.wait)
        self.addCleanup(process.stdin.close)
        self.addCleanup(process.kill)
        while process.poll() is None and not Path(f"/proc/{process.pid}/cmdline").read_bytes():
            os.sched_yield()  # A program just started has its name a moment before its arguments.
        return halfway.git_runs(folder / "code", locked=True)

    def test_only_git_itself_counts_and_not_one_kept_to_read_with(self):
        # A start waited a minute for gitui to end, then stopped.
        self.assertFalse(self.running("gitui", "60"))
        self.assertFalse(self.running("git-cola", "60"))
        self.assertFalse(self.running("git", "cat-file", "--batch"))
        self.assertTrue(self.running("git", "hash-object", "--stdin"))


class WhatsPyrites(unittest.TestCase):
    """Which bytes are a commit's own, or what git leaves of them when it's cut off, and which could be somebody's."""
    HELD = b"One line.\nAnother line.\n"

    def test_a_file_is_told_by_its_bytes(self):
        held, dos = self.HELD, self.HELD.replace(b"\n", b"\r\n")
        cases = {
            "as the commit has it": (held, True, True), "with Windows' line ends": (dos, True, True),
            "cut off": (held[:12], False, True), "cut off, with Windows' line ends": (dos[:10], False, True),
            "made and not written": (b"", False, True), "its length in nothing": (b"\0" * len(held), False, True),
            "cut off, then nothing": (held[:9] + b"\0" * 15, False, True),
            "more at the end": (held + b"Mine.\n", False, False), "a word changed": (held.replace(b"line", b"Line"), False, False),
            "the end of it": (held[5:], False, False), "line ends of both kinds": (held[:10] + dos[11:], False, False),
            "no file": (None, False, False),
        }
        for what, (there, whole, begun) in cases.items():
            with self.subTest(what=what):
                self.assertEqual((halfway._is(there, held), halfway._begun(there, held)), (whole, begun))
        self.assertEqual((halfway._is(held, None), halfway._begun(b"", None)), (False, False))


if __name__ == "__main__":
    unittest.main()
