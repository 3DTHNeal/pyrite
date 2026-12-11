"""How the package is layered: the command line and the dashboard are both front ends over the same modules, and
neither reaches into the other."""
import ast
import unittest

from support import CODE_ROOT

PACKAGE = CODE_ROOT / "tools" / "pyrite"


def imports_of(path):
    """The pyrite modules a file imports, by name, from `from . import x` and `from .x import y` alike."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.level == 1:
            if node.module:
                found.add(node.module.split(".")[0])
            else:
                found.update(alias.name for alias in node.names)
    return found


class Layers(unittest.TestCase):
    def test_nothing_in_the_package_imports_the_command_line(self):
        # tools/pyrite.py is the entry point, outside the package. Inside it, the workflow lives in pipeline.py.
        users = sorted(path.name for path in PACKAGE.glob("*.py") if path.name != "cli.py" and "cli" in imports_of(path))
        self.assertEqual(users, [])

    def test_nothing_in_the_package_imports_the_dashboard_server(self):
        # Only the front ends that start it: the command line's serve and the launcher.
        users = sorted(path.name for path in PACKAGE.glob("*.py")
                       if path.name not in ("server.py", "cli.py", "launch.py") and "server" in imports_of(path))
        self.assertEqual(users, [])


if __name__ == "__main__":
    unittest.main()
