"""The words Pyrite uses for itself: one name for the board check everywhere it's shown (#557)."""
import ast
import re
import unittest
from pathlib import Path

import support  # noqa: F401  Points Pyrite at a throwaway workspace, before anything from it is imported.

from pyrite import store

PACKAGE = store.CODE_ROOT / "tools" / "pyrite"
PAN = re.compile(r"\bpan(s|ned|ning)?\b", re.I)
# The pan's id in the code and in stored data, which is an icon's too, and what the computer's own scheduler lists it
# as, which a task already set up keeps.
NAMES = {"pan", "Pyrite pan", "pyrite-pan"}


def said_in_python(path: Path) -> list[str]:
    """Every string in a module but its docstrings and the names above, with the parts an f-string says between its values."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = {id(node.body[0].value) for node in ast.walk(tree)
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and node.body and isinstance(node.body[0], ast.Expr)}
    return [node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs and node.value not in NAMES]


def said_on_the_page(path: Path) -> list[str]:
    """Each line of a script or page with its comments, the icon's file and the pan's id taken out."""
    text = re.sub(r"<!--.*?-->", "", path.read_text(encoding="utf-8"), flags=re.S)
    lines = [re.sub(r"(^|\s)//.*", "", line) for line in text.splitlines()]
    return [re.sub(r'"pan"|pan-\d+', "", line) for line in lines]


class OneNameTests(unittest.TestCase):
    maxDiff = None

    def test_nothing_shown_calls_the_board_check_a_pan(self):
        found = []
        for path in sorted(PACKAGE.glob("**/*.py")):
            found += [f"{path.name}: {text.strip()[:120]}" for text in said_in_python(path) if PAN.search(text)]
        for path in sorted([*PACKAGE.glob("static/**/*.js"), *PACKAGE.glob("static/*.html")]):
            found += [f"{path.name}: {line.strip()[:120]}" for line in said_on_the_page(path) if PAN.search(line)]
        self.assertEqual("\n".join(found), "", "Say board check, as the button does.")

    def test_the_guide_says_it_too_but_for_the_table_that_ties_the_two(self):
        # The icon is a gold pan, and the computer's scheduler lists the task as Pyrite pan.
        found = []
        for path in sorted(store.CODE_ROOT.glob("docs/*.md")):
            for line in path.read_text(encoding="utf-8").splitlines():
                told = re.sub(r"`[^`]*`|\*\*Pyrite pan\*\*|[Gg]old pan|Panned from the boards", "", line)
                if PAN.search(told) and not line.startswith("| Check boards now | Pan |"):
                    found.append(f"{path.name}: {line[:120]}")
        self.assertEqual("\n".join(found), "", "Say board check, as the button does.")


if __name__ == "__main__":
    unittest.main()
