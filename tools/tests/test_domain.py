"""The domain language is loaded at the start of every session, not only when Claude decides it's relevant."""
import json
import re
import unittest

from support import CODE_ROOT

SKILL = CODE_ROOT / ".claude" / "skills" / "domain" / "SKILL.md"
SETTINGS = CODE_ROOT / ".claude" / "settings.json"


class Skill(unittest.TestCase):
    def test_the_skill_has_a_name_and_a_description(self):
        text = SKILL.read_text(encoding="utf-8")
        front = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
        assert front, "SKILL.md has no front matter"
        self.assertRegex(front[1], r"(?m)^name: domain$")
        self.assertRegex(front[1], r"(?m)^description: \S")

    def test_it_says_where_failures_are_logged(self):
        self.assertIn("failures.d/<branch>.md", SKILL.read_text(encoding="utf-8"))
        self.assertTrue((CODE_ROOT / "failures.d" / "README.md").is_file())

    def test_claude_md_points_to_it(self):
        self.assertIn(".claude/skills/domain/SKILL.md", (CODE_ROOT / "CLAUDE.md").read_text(encoding="utf-8"))


class Hook(unittest.TestCase):
    def test_every_session_starts_with_the_skill_loaded(self):
        settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
        commands = [hook["command"] for group in settings["hooks"]["SessionStart"] for hook in group["hooks"]]
        self.assertTrue(any(".claude/skills/domain/SKILL.md" in command for command in commands), commands)


if __name__ == "__main__":
    unittest.main()
