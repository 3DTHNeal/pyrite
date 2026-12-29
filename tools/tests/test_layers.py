"""How the package is layered: the command line and the dashboard are both front ends over the same modules, and
neither reaches into the other."""
import ast
import unittest

from support import CODE_ROOT

PACKAGE = CODE_ROOT / "tools" / "pyrite"


def modules():
    """Every Python file in the package, subpackages such as sections/ included, as (its path from the package, its
    path)."""
    return sorted((path.relative_to(PACKAGE).as_posix(), path) for path in PACKAGE.rglob("*.py")
                  if "__pycache__" not in path.parts)


def imports_of(source, where=""):
    """The pyrite modules a file imports, by the name of the package's own module or subpackage: relative (`from . import
    x`, `from .x import y`, and `from .. import x` in a subpackage) and absolute (`from pyrite import x`, `from pyrite.x
    import y`, `import pyrite.x`) alike. Takes a path or the source itself. `where` is the file's path from the package,
    such as "sections/basics.py", which says what its relative imports are relative to."""
    text = source if isinstance(source, str) else source.read_text(encoding="utf-8")
    package = where.split("/")[:-1]  # The subpackages the file is in: [] for the package itself, ["sections"] below.
    found = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.ImportFrom):
            if node.level:
                if node.level - 1 > len(package):
                    continue  # Above the package, so none of its own.
                parts = package[:len(package) - (node.level - 1)] + (node.module.split(".") if node.module else [])
            elif node.module and (node.module == "pyrite" or node.module.startswith("pyrite.")):
                parts = node.module.split(".")[1:]
            else:
                continue
            if parts:
                found.add(parts[0])
            else:
                found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.Import):
            found.update(alias.name.split(".")[1] for alias in node.names if alias.name.startswith("pyrite."))
    return found


# The package's own entry point for `python -m pyrite`: it is a front end, so it may start the command line.
ENTRY_POINTS = ("__main__.py",)


class Layers(unittest.TestCase):
    def test_no_module_gives_one_constant_two_values(self):
        """A constant given again further down a long file changes what everything above it reads, with nothing to see at either place."""
        for where, path in modules():
            names = [target.id for node in ast.parse(path.read_text(encoding="utf-8")).body if isinstance(node, (ast.Assign, ast.AnnAssign))
                     for target in (node.targets if isinstance(node, ast.Assign) else [node.target]) if isinstance(target, ast.Name)]
            with self.subTest(where):
                self.assertEqual(sorted({name for name in names if names.count(name) > 1}), [])

    def test_absolute_imports_count_as_well_as_relative_ones(self):
        for source in ("from .cli import main", "from . import cli", "from pyrite.cli import main",
                       "from pyrite import cli", "import pyrite.cli", "import pyrite.cli as c",
                       "def f():\n    from pyrite.cli import main\n"):
            with self.subTest(source=source):
                self.assertIn("cli", imports_of(source))
        for source in ("import pyrite", "from pyrites.cli import main", "from .clip import x", "import cli"):
            with self.subTest(source=source):
                self.assertNotIn("cli", imports_of(source))

    def test_a_subpackages_imports_count_from_two_dots_up(self):
        # #467: only one dot was read, so `from .. import server` in sections/ went unnoticed.
        for source in ("from .. import server", "from ..server import Handler", "from ..server.x import y",
                       "def f():\n    from .. import cli, server\n"):
            with self.subTest(source=source):
                self.assertIn("server", imports_of(source, "sections/zz_planted.py"))
        # One dot in a subpackage is its own modules, and more dots than it's deep are outside the package.
        for source in ("from . import server", "from .server import Handler", "from ... import server"):
            with self.subTest(source=source):
                self.assertNotIn("server", imports_of(source, "sections/zz_planted.py"))
        self.assertEqual(imports_of("from . import basics", "sections/zz_planted.py"), {"sections"})
        self.assertNotIn("server", imports_of("from .. import server", "store.py"))

    def test_every_file_is_read_subpackages_too(self):
        names = [name for name, _path in modules()]
        self.assertIn("sections/basics.py", names)
        self.assertIn("sections/__init__.py", names)
        self.assertIn("cli.py", names)
        self.assertIn("checks", imports_of(PACKAGE / "sections" / "basics.py", "sections/basics.py"))

    def test_nothing_in_the_package_imports_the_command_line(self):
        # tools/pyrite.py is the entry point, outside the package. Inside it, the workflow lives in pipeline.py.
        users = [name for name, path in modules() if name not in ("cli.py", *ENTRY_POINTS) and "cli" in imports_of(path, name)]
        self.assertEqual(users, [])

    def test_nothing_in_the_package_imports_the_dashboard_server(self):
        # Only the front ends that start it: the command line's serve and the launcher.
        users = [name for name, path in modules()
                 if name not in ("server.py", "cli.py", "launch.py", *ENTRY_POINTS) and "server" in imports_of(path, name)]
        self.assertEqual(users, [])

    def test_the_pages_state_is_worked_out_below_the_server_and_for_it_alone(self):
        # #239: it was most of server.py. The server answers with it, and nothing it's worked out from reaches back up.
        users = [name for name, path in modules() if "pagestate" in imports_of(path, name)]
        self.assertEqual(users, ["server.py"])
        self.assertLessEqual({"store", "pipeline"}, imports_of(PACKAGE / "pagestate.py", "pagestate.py"))
        self.assertTrue({"server", "cli"}.isdisjoint(imports_of(PACKAGE / "pagestate.py", "pagestate.py")))

    def test_the_reading_of_titles_imports_nothing_of_pyrites(self):
        # checks.judged_in() points checks.ROOT at another workspace, so a reader that held one of its own would judge a
        # draft of the example's by the wrong facts.
        self.assertEqual(imports_of(PACKAGE / "titles.py", "titles.py"), set())

    def test_a_module_gives_a_name_one_meaning(self):
        # A second constant of the same name takes over from the first in every function above it, without a word: one for
        # #595 turned honest denials into claims, a thousand lines away.
        found = set()
        for name, path in modules():
            seen = set()
            for node in ast.parse(path.read_text(encoding="utf-8")).body:
                if isinstance(node, (ast.Import, ast.ImportFrom)):  # One it takes from another module has a meaning already.
                    seen |= {alias.asname or alias.name for alias in node.names}
                targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
                named = [target.id for target in targets if isinstance(target, ast.Name)]
                if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                    named.append(node.name)
                found |= {(name, each) for each in named if each in seen}
                seen |= set(named)
        self.assertEqual(found, set())


if __name__ == "__main__":
    unittest.main()
