"""What the documentation says comes from Drillcore, held to the code: the modules the guide lists are the ones Pyrite
imports, the version it gives is the copy's, and the README's probe figures are the probe's. CI's lint job runs this
module too, since the test job skips a pull request that only edits a page."""
import ast
import re
import unittest

from support import CODE_ROOT

import assay
import test_assay_probe as probe

GUIDE = CODE_ROOT / "docs"
MIRRORS = ("assay", "drillcore")


def imported() -> set[str]:
    """Each module of the two mirrored packages that Pyrite's own code imports, as `assay.numbers`."""
    found = set()
    for path in (CODE_ROOT / "tools" / "pyrite").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                found |= {alias.name for alias in node.names if alias.name.split(".")[0] in MIRRORS}
            elif isinstance(node, ast.ImportFrom) and not node.level and node.module and node.module.split(".")[0] in MIRRORS:
                package, _, module = node.module.partition(".")
                found |= {f"{package}.{module}"} if module else {f"{package}.{alias.name}" for alias in node.names}
    return found - {"assay.__version__"}


class WhatComesFromDrillcore(unittest.TestCase):
    def test_the_guide_lists_the_modules_pyrite_imports(self):
        text = (GUIDE / "inside-architecture.md").read_text(encoding="utf-8")
        self.assertIn("\n## What comes from Drillcore\n", text)
        part = text.split("\n## What comes from Drillcore\n")[1].split("\n## ")[0]
        listed = {name for row in re.findall(r"(?m)^\| (`.+?) \|", part) for name in re.findall(r"`([^`]+)`", row)}
        self.assertEqual(listed, imported(), "correct the table under What comes from Drillcore in docs/inside-architecture.md")

    def test_the_fact_check_page_gives_the_version_of_the_copy(self):
        text = (GUIDE / "inside-fact-check.md").read_text(encoding="utf-8")
        self.assertIn(f"records the version ({assay.__version__})", text, "a new mirror changes the version this page gives")


class TheProbeInTheReadme(unittest.TestCase):
    def test_the_readme_gives_the_probes_figures(self):
        promised = [(name, lines) for name, gate, lines in probe.PROBES if gate in ("both", "resume")]
        limits = [(name, lines) for name, gate, lines in probe.PROBES if gate == "limit"]
        total = sum(len(lines) for _name, lines in promised)
        text = (CODE_ROOT / "README.md").read_text(encoding="utf-8")
        said = next(row for row in text.splitlines() if row.startswith("**The gate is measured, not asserted.**"))
        self.assertIn(f"adds {total} fabricated lines", said)
        self.assertIn(f"The first run stopped {sum(first for _name, lines in promised for _line, first in lines)} ", said)
        self.assertIn(f"the assay stops {sum(probe.STOPPED[name] for name, _lines in promised)} now", said)
        self.assertIn(f"Another {sum(len(lines) for _name, lines in limits)} lines", said)
        self.assertEqual(sum(probe.STOPPED[name] for name, _lines in limits), 0, "the README says every one gets through")


if __name__ == "__main__":
    unittest.main()
