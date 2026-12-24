"""The two rules versions say why they were last raised, on the line itself (#831). Two branches that each raise one then
write different lines, and git stops the second merge, where the same number twice would merge as one version and leave
the second branch's rules unread on drafts and prospects stamped with it."""
import re
import unittest

from support import CODE_ROOT  # Points Pyrite at a throwaway workspace before it loads.

from pyrite import checks, score

# The number again in the reason, so raising one and leaving the other fails, and then three words or more of why.
SAID = re.compile(r"""(\w+) = "?(\d+)"?  # \2: \w\S*(?: \S+){2,}""")


def raised(line: str) -> tuple[str, str] | None:
    """The version's name and number, where its line gives a reason for that number."""
    said = SAID.fullmatch(line)
    return (said[1], said[2]) if said else None


class RuleVersions(unittest.TestCase):
    def test_each_says_why_it_was_raised_on_its_own_line(self):
        for name, now, path in (("CHECKS_VERSION", checks.CHECKS_VERSION, "checks.py"), ("VERSION", score.VERSION, "score.py")):
            with self.subTest(name):
                lines = re.findall(rf"(?m)^{name} = .*$", (CODE_ROOT / "tools" / "pyrite" / path).read_text(encoding="utf-8"))
                self.assertEqual([raised(line) for line in lines], [(name, str(now))],
                                 f"Say why on the line, as `{name} = 19  # 19: a letter may state a meeting's length`.")

    def test_which_lines_say_why(self):
        cases = [
            ('CHECKS_VERSION = "19"  # 19: a letter may state a meeting\'s length', True),
            ("VERSION = 11  # 11: a town alone is kept", True),
            ("VERSION = 11", False),
            ("VERSION = 11  #", False),
            ("VERSION = 11  # 11:", False),
            ("VERSION = 11  # 11: raised", False),
            ("VERSION = 11  # a town alone is kept", False),
            ("VERSION = 11  # 10: a town alone is kept", False),  # Raised, with the last one's reason left.
            ("VERSION = 11  # 1: a town alone is kept", False),
        ]
        for line, says in cases:
            with self.subTest(line):
                self.assertEqual(raised(line) is not None, says)


if __name__ == "__main__":
    unittest.main()
