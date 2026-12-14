"""How the package is layered: the command line and the dashboard are both front ends over the same modules, and
neither reaches into the other."""
import ast
import unittest

from support import CODE_ROOT

PACKAGE = CODE_ROOT / "tools" / "pyrite"


def imports_of(source):
    """The pyrite modules a file imports, by name: relative (`from . import x`, `from .x import y`) and absolute
    (`from pyrite import x`, `from pyrite.x import y`, `import pyrite.x`) alike. Takes a path or the source itself."""
    text = source if isinstance(source, str) else source.read_text(encoding="utf-8")
    found = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.ImportFrom):
            if node.level == 1:
                module = node.module
            elif node.level == 0 and node.module and (node.module == "pyrite" or node.module.startswith("pyrite.")):
                module = node.module.partition(".")[2] or None
            else:
                continue
            if module:
                found.add(module.split(".")[0])
            else:
                found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.Import):
            found.update(alias.name.split(".")[1] for alias in node.names if alias.name.startswith("pyrite."))
    return found


# The package's own entry point for `python -m pyrite`: it is a front end, so it may start the command line.
ENTRY_POINTS = ("__main__.py",)


class Layers(unittest.TestCase):
    def test_absolute_imports_count_as_well_as_relative_ones(self):
        for source in ("from .cli import main", "from . import cli", "from pyrite.cli import main",
                       "from pyrite import cli", "import pyrite.cli", "import pyrite.cli as c",
                       "def f():\n    from pyrite.cli import main\n"):
            with self.subTest(source=source):
                self.assertIn("cli", imports_of(source))
        for source in ("import pyrite", "from pyrites.cli import main", "from .clip import x", "import cli"):
            with self.subTest(source=source):
                self.assertNotIn("cli", imports_of(source))

    def test_nothing_in_the_package_imports_the_command_line(self):
        # tools/pyrite.py is the entry point, outside the package. Inside it, the workflow lives in pipeline.py.
        users = sorted(path.name for path in PACKAGE.glob("*.py") if path.name not in ("cli.py", *ENTRY_POINTS) and "cli" in imports_of(path))
        self.assertEqual(users, [])

    def test_nothing_in_the_package_imports_the_dashboard_server(self):
        # Only the front ends that start it: the command line's serve and the launcher.
        users = sorted(path.name for path in PACKAGE.glob("*.py")
                       if path.name not in ("server.py", "cli.py", "launch.py", *ENTRY_POINTS) and "server" in imports_of(path))
        self.assertEqual(users, [])


if __name__ == "__main__":
    unittest.main()
