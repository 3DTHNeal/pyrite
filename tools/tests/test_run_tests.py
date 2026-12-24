"""The parallel test runner, tools/run_tests.py: it runs what discover would, once each, and anything else fails it.

Each test here writes a small suite of its own and runs the runner on it, workers included."""
import ast
import contextlib
import io
import re
import shlex
import subprocess
import sys
import tempfile
import textwrap
import unittest
import unittest.mock as mock
from collections.abc import Callable
from pathlib import Path

from support import CODE_ROOT  # Points Pyrite at a throwaway workspace before it loads.

import run_tests

PASSES = """\
import unittest

class Passes(unittest.TestCase):
    def test_one(self): pass
    def test_two(self): pass
    def test_three(self): pass
"""
IN_A_WORKER = 'if "--worker" in __import__("sys").argv:'


class Runner(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def write(self, name: str, code: str) -> None:
        path = self.folder / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(textwrap.dedent(code), encoding="utf-8")

    def ran(self, *args: str, split: dict[str, int] | None = None) -> tuple[int, str]:
        """The runner's exit code on the suite in `folder`, and all it printed."""
        out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8", newline="\n", write_through=True)  # On Windows too.
        with (mock.patch.object(run_tests, "TESTS", self.folder), mock.patch.object(run_tests, "SPLIT", split or {}),
              contextlib.redirect_stdout(out)):
            code = run_tests.main(["-j", "2", *args])
        return code, out.buffer.getvalue().decode("utf-8", "replace")  # type: ignore[attr-defined]


class SameTests(Runner):
    """It runs what discover would, and says so when it can't."""

    def test_every_test_runs_once_and_a_split_module_in_parts(self):
        self.write("test_a.py", PASSES)
        self.write("test_b.py", PASSES)
        code, said = self.ran(split={"test_a": 2})
        self.assertEqual(code, 0, said)
        self.assertRegex(said, r"(?m)^ok +test_a 1/2 +2 tests")
        self.assertRegex(said, r"(?m)^ok +test_a 2/2 +1 test\b")
        self.assertIn("Ran 6 tests, every one discover finds", said)

    def test_a_split_wider_than_the_module_makes_no_empty_part(self):
        self.write("test_a.py", PASSES)
        code, said = self.ran(split={"test_a": 8})
        self.assertEqual(code, 0, said)
        self.assertIn("test_a 3/3", said)

    def test_a_class_two_modules_hold_runs_in_both_as_discover_runs_it(self):
        self.write("test_a.py", PASSES)
        self.write("test_b.py", "from test_a import Passes\n")
        code, said = self.ran()
        self.assertEqual(code, 0, said)
        self.assertIn("Ran 6 tests", said)

    def test_a_test_only_discover_finds_fails_the_run(self):
        self.write("test_a.py", PASSES)
        self.write("deeper/__init__.py", "")
        self.write("deeper/test_b.py", PASSES)
        code, said = self.ran()
        self.assertEqual(code, 1)
        self.assertIn("deeper.test_b.Passes.test_one", said)
        self.assertIn("discover finds 6 tests", said)

    def test_a_test_missing_from_its_worker_fails_the_run(self):
        self.write("test_a.py", f"{PASSES}\n{IN_A_WORKER}\n    del Passes.test_two\n")
        code, said = self.ran()
        self.assertEqual(code, 1)
        self.assertIn("test_a.Passes.test_two", said)

    def test_named_modules_run_alone(self):
        self.write("test_a.py", PASSES)
        self.write("test_b.py", PASSES)
        code, said = self.ran("test_b")
        self.assertEqual(code, 0, said)
        self.assertIn("Ran 3 tests", said)
        self.assertNotIn("test_a", said)
        code, said = self.ran("test_c")
        self.assertEqual(code, 2)
        self.assertIn("test_c", said)

    def test_the_modules_split_here_are_in_the_suite(self):
        self.assertEqual([name for name in run_tests.SPLIT if not (CODE_ROOT / "tools" / "tests" / f"{name}.py").exists()], [])


class Failures(Runner):
    """Whatever goes wrong in a worker fails the run and is shown, and the other modules still run."""

    def failed(self, code: str, *args: str) -> str:
        self.write("test_a.py", PASSES)
        self.write("test_bad.py", code)
        exit_code, said = self.ran(*args)
        self.assertEqual(exit_code, 1, said)
        self.assertRegex(said, r"(?m)^ok +test_a ")
        self.assertRegex(said, r"(?m)^FAILED +test_bad\b")
        return said

    def test_a_failing_test_is_shown_with_its_output(self):
        said = self.failed("""
            import unittest
            class Bad(unittest.TestCase):
                def test_wrong(self):
                    print("printed on the way")
                    self.assertEqual(41, 42)
        """)
        self.assertIn("printed on the way", said)
        self.assertIn("AssertionError: 41 != 42", said)
        self.assertIn("test_bad.Bad.test_wrong", said.rsplit("Ran ", 1)[1])  # Named again at the end.

    def test_a_worker_that_dies_partway_fails_even_when_it_exits_as_passed(self):
        for status in (0, 13):  # Two lengths, or Python would take the first one's bytecode for the second's.
            with self.subTest(status=status):
                said = self.failed(f"""
                    import os, unittest
                    class Bad(unittest.TestCase):
                        def test_dies(self): os._exit({status})
                """)
                self.assertIn(f"exit code {status}", said)

    def test_one_that_fails_as_it_ends_fails(self):
        """As support does for a file left open."""
        said = self.failed(f"import atexit, os\n{PASSES}\n{IN_A_WORKER}\n"
                           '    atexit.register(lambda: (os.write(1, b"left open"), os._exit(1)))\n')
        self.assertIn("left open", said)

    def test_a_module_that_runs_nothing_fails(self):
        self.assertIn("no tests", self.failed("import unittest\n"))

    def test_a_module_that_doesnt_import_is_shown(self):
        self.assertIn("No module named 'nothing_here'", self.failed("import nothing_here\n"))

    def test_a_class_that_cant_set_up_fails(self):
        said = self.failed("""
            import unittest
            class Bad(unittest.TestCase):
                @classmethod
                def setUpClass(cls): raise ValueError("no set up")
                def test_never(self): pass
        """)
        self.assertIn("no set up", said)

    def test_a_worker_that_never_ends_is_stopped(self):
        with mock.patch.object(run_tests, "WORKER_LIMIT_SECONDS", 3):
            said = self.failed("""
                import time, unittest
                class Bad(unittest.TestCase):
                    def test_waits(self):
                        print("waiting", flush=True)
                        time.sleep(60)
            """)
        self.assertIn("stopped after 3 seconds", said)
        self.assertIn("waiting", said)


class TriedAgain(Runner):
    """#832: each failed test runs once more by itself, to say whether it repeats. The run fails either way."""

    def tried(self, code: str, *args: str, split: dict[str, int] | None = None) -> list[str]:
        """What the run said of each second try."""
        self.write("test_bad.py", code)
        exit_code, said = self.ran(*args, split=split)
        self.assertEqual(exit_code, 1, said)
        self.assertRegex(said.rstrip().splitlines()[-1], r"^FAILED: \d+ of \d+ processes")
        self.assertEqual(said.count("Each failed test again, by itself"), 1 if "  by itself: " in said else 0)
        return re.findall(r"(?m)^  by itself: (.+)$", said)

    def test_whether_each_failure_repeats_is_said_and_the_run_still_fails(self):
        first = f"open({str(self.folder / 'been')!r}, 'x')"  # Only the first process to make the file gets to.
        cases = {
            "one that repeats": ("def test_x(self): self.fail()", ["failed again, test_bad.Bad.test_x"]),
            "one that doesn't": (f"""def test_x(self):
                    try: {first}
                    except FileExistsError: return
                    self.fail()""", ["passed, test_bad.Bad.test_x"]),
            "one that fails only after another": ("""seen = []
                def test_a(self): self.seen.append(1)
                def test_b(self): self.assertEqual(self.seen, [])""", ["passed, test_bad.Bad.test_b"]),
            "two parts of one test": ("""def test_x(self):
                    for n in range(2):
                        with self.subTest(n=n): self.fail()""", ["failed again, test_bad.Bad.test_x"]),
            "one that should have failed": ("""@unittest.expectedFailure
                def test_x(self): pass""", ["failed again, test_bad.Bad.test_x"]),
            "one that skips": (f"""def test_x(self):
                    try: {first}
                    except FileExistsError: self.skipTest("been")
                    self.fail()""", ["was skipped, test_bad.Bad.test_x"]),
            "one that takes its process with it": (f"""def test_x(self):
                    try: {first}
                    except FileExistsError: __import__("os")._exit(0)
                    self.fail()""", ["failed again, test_bad.Bad.test_x"]),
            "a class that can't set up": ("""@classmethod
                def setUpClass(cls): raise ValueError
                def test_x(self): pass
                def test_y(self): pass""", ["failed again, setUpClass (test_bad.Bad)"]),
        }
        for name, (body, said) in cases.items():
            with self.subTest(name):
                (self.folder / "been").unlink(missing_ok=True)
                self.assertEqual(self.tried(f"""
            import unittest
            class Bad(unittest.TestCase):
                {body}
                """), said)

    def test_one_in_a_split_module_and_one_that_doesnt_import(self):
        self.assertEqual(self.tried(PASSES.replace("test_two(self): pass", "test_two(self): self.fail()"), split={"test_bad": 3}),
                         ["failed again, test_bad.Passes.test_two"])
        self.assertEqual(self.tried("import nothing_here\n"), ["failed again, unittest.loader._FailedTest.test_bad"])

    def test_a_process_that_died_names_no_test_to_try(self):
        self.assertEqual(self.tried("import os, unittest\nclass Bad(unittest.TestCase):\n    def test_x(self): os._exit(3)\n"), [])

    def test_the_second_tries_have_a_time_limit_and_say_what_they_left(self):
        slow = """
            import time, unittest
            class Bad(unittest.TestCase):
                def test_a(self): self.fail()
                def test_b(self): self.fail()
            if "--again" in __import__("sys").argv: time.sleep(60)
        """
        with mock.patch.object(run_tests, "AGAIN_LIMIT_SECONDS", 2):
            self.assertEqual(self.tried(slow), ["stopped when the time for this ran out, test_bad.Bad.test_a", "not tried, test_bad.Bad.test_b"])


class Skips(Runner):
    def test_a_skip_is_counted_with_its_reason_a_whole_class_too(self):
        self.write("test_a.py", PASSES)
        self.write("test_b.py", """
            import unittest
            class Whole(unittest.TestCase):
                @classmethod
                def setUpClass(cls): raise unittest.SkipTest("no browser")
                def test_one(self): pass
                def test_two(self): pass
            class Single(unittest.TestCase):
                @unittest.skip("not on this computer")
                def test_one(self): pass
        """)
        code, said = self.ran()
        self.assertEqual(code, 0, said)
        self.assertIn("Ran 6 tests, every one discover finds", said)
        self.assertRegex(said, r"(?m)^ +2 skipped: no browser$")
        self.assertRegex(said, r"(?m)^ +1 skipped: not on this computer$")


class Coverage(Runner):
    def test_the_workers_data_ends_as_one_file(self):
        try:
            import coverage
        except ImportError:
            self.skipTest("coverage isn't installed")
        self.write("test_a.py", PASSES)
        data = self.folder / ".coverage"
        with mock.patch.dict("os.environ", {"COVERAGE_FILE": str(data)}):
            code, said = self.ran("--coverage", split={"test_a": 2})
            self.assertEqual(code, 0, said)
            data.unlink()
            self.write("test_bad.py", "import nothing_here\n")  # A failed run's data is kept too.
            code, said = self.ran("--coverage", split={"test_a": 2})
            self.assertEqual(code, 1, said)
        measured = coverage.CoverageData(str(data))
        measured.read()
        self.assertIn(str(CODE_ROOT / "tools" / "run_tests.py"), measured.measured_files())
        self.assertEqual([path.name for path in self.folder.glob(".coverage*")], [".coverage"])


def read_from(code: str, pages: set[str]) -> set[str]:
    """Which of the repository's `pages` a module names, as a path from the repository's root or a search under one. It
    follows names given a path or a run of names, and can't tell what a function was handed."""
    tree = ast.parse(code)
    given: dict[str, list[ast.expr]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    given.setdefault(target.id, []).append(node.value)
        elif isinstance(node, ast.For) and isinstance(node.target, ast.Name) and isinstance(node.iter, (ast.Tuple, ast.List)):
            given.setdefault(node.target.id, []).extend(node.iter.elts)

    def values(node: ast.expr, of: Callable[[ast.expr, int], set[str]], depth: int) -> set[str]:
        """What a name was given, each read by `of`. The depth ends a name given itself."""
        return {found for value in given.get(node.id, []) for found in of(value, depth + 1)} if isinstance(node, ast.Name) and depth < 5 else set()

    def words(node: ast.expr, depth: int = 0) -> set[str]:
        if isinstance(node, ast.Constant):
            return {node.value} if isinstance(node.value, str) else set()
        if isinstance(node, ast.JoinedStr):
            return {"".join(str(part.value) if isinstance(part, ast.Constant) else "*" for part in node.values)}
        return values(node, words, depth)

    def paths(node: ast.expr, depth: int = 0) -> set[str]:
        named = ast.unparse(node)
        if named.split(".")[-1] == "CODE_ROOT" or named == "Path(__file__).resolve().parents[2]":
            return {""}
        if named in ("guide.DOCS", "guide.CHANGELOG"):
            return {"docs" if named == "guide.DOCS" else "CHANGELOG.md"}
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            return {f"{base}/{word}".lstrip("/") for base in paths(node.left, depth) for word in words(node.right, depth)}
        if isinstance(node, ast.Attribute) and node.attr == "parent":
            return {base.rpartition("/")[0] for base in paths(node.value, depth)}
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("glob", "rglob") and node.args:
            deep = "**/" if node.func.attr == "rglob" else ""
            return {f"{base}/{deep}{word}".lstrip("/") for base in paths(node.func.value, depth) for word in words(node.args[0], depth)}
        return values(node, paths, depth)

    named = {path for node in ast.walk(tree) if isinstance(node, ast.expr) for path in paths(node)}
    shapes = [re.escape(path).replace(r"\*\*/", "(?:.*/)?").replace(r"\*", "[^/]*") for path in named]
    return {page for page in pages if any(re.fullmatch(shape, page) for shape in shapes)}


class InCI(unittest.TestCase):
    def test_ci_runs_the_suite_through_it(self):
        ci = (CODE_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"run: python -m (?:unittest|coverage run).*", ci), [])
        self.assertEqual(re.findall(r"run: python tools/(run_tests\.py.*)", ci), ["run_tests.py", "run_tests.py --coverage"])

    def test_editing_a_page_the_tests_read_runs_them_again(self):
        """#834: CI skips tests whose key already passed, so the key covers every Markdown file a test module reads."""
        if not (CODE_ROOT / ".git").exists():
            self.skipTest("not a git checkout")

        def tracked(*specs: str) -> set[str]:
            return set(subprocess.run(["git", "ls-files", "-z", "--", *specs], cwd=CODE_ROOT, capture_output=True, check=True,
                                      timeout=60).stdout.decode("utf-8").split("\0")) - {""}

        ci = (CODE_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        key = re.findall(r"git ls-files -s -- ([^;|}]+)", ci)
        self.assertTrue(key)
        keyed = {path for specs in key for path in tracked(*shlex.split(specs))}
        notes = {path for path in keyed if path.startswith(("changelog.d/", "failures.d/"))}
        self.assertLessEqual(notes, {"changelog.d/README.md", "failures.d/README.md"})  # A note alone still passes in seconds.
        left_out = {path for path in tracked("*.md") if path not in keyed}
        for module in sorted((CODE_ROOT / "tools" / "tests").glob("*.py")):
            with self.subTest(module.name):
                self.assertEqual(sorted(read_from(module.read_text(encoding="utf-8"), left_out)), [], "CI's key leaves these out")

    def test_what_a_module_reads_from_the_repository(self):
        pages = {"README.md", "docs/a.md", "docs/b.md", "docs/deep/c.md", "failures.d/x.md"}
        cases = [
            ('(CODE_ROOT / "docs" / "a.md").read_text()', {"docs/a.md"}),
            ('(store.CODE_ROOT / "docs/a.md").read_text()', {"docs/a.md"}),
            ('(Path(__file__).resolve().parents[2] / "README.md").read_text()', {"README.md"}),
            ('HERE = Path(__file__).resolve().parents[2]\nPAGES = HERE / "docs"\ndef f(): (PAGES / "b.md").read_text()', {"docs/b.md"}),
            ('GUIDE = guide.DOCS\n[GUIDE.parent / "README.md"]', {"README.md"}),
            ('(CODE_ROOT / "docs" / f"{sends.PAGE}.md").read_text()', {"docs/a.md", "docs/b.md"}),
            ('CODE_ROOT.glob("docs/*.md")', {"docs/a.md", "docs/b.md"}),
            ('(CODE_ROOT / "docs").rglob("*")', {"docs/a.md", "docs/b.md", "docs/deep/c.md"}),
            ('for folder in ("example", "docs"):\n    (CODE_ROOT / folder).rglob("*.md")', {"docs/a.md", "docs/b.md", "docs/deep/c.md"}),
            ('(self.root / "docs" / "a.md").write_text("")', set()),
            ('(CODE_ROOT / "docs" / name).read_text()', set()),
            ('"See docs/a.md."', set()),
        ]
        for code, read in cases:
            with self.subTest(code):
                self.assertEqual(read_from(code, pages), read)


if __name__ == "__main__":
    sys.exit(unittest.main())
