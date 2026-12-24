"""The domain language is loaded at the start of every session, not only when Claude decides it's relevant, and it's the
shared template's: its folder is a mirror, so an edit made here fails instead of drifting from what every project reads."""
import hashlib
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


class Mirror(unittest.TestCase):
    def test_it_was_not_edited_here(self):
        said = re.findall(r"(?m)^([0-9a-f]{64})  (\S+)$", (SKILL.parent / "mirror.txt").read_text(encoding="utf-8"))
        self.assertEqual([name for _digest, name in said], [SKILL.name])
        # A Windows checkout may write CRLF, so line endings are read as LF before hashing.
        text = SKILL.read_bytes().replace(b"\r\n", b"\n")
        self.assertEqual(hashlib.sha256(text).hexdigest(), said[0][0], "change it in headframe, then copy it here as mirror.txt says")

    def test_nothing_else_is_in_its_folder(self):
        self.assertEqual({path.name for path in SKILL.parent.iterdir()}, {SKILL.name, "mirror.txt"})


class Hook(unittest.TestCase):
    def test_every_session_starts_with_the_skill_loaded(self):
        settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
        commands = [hook["command"] for group in settings["hooks"]["SessionStart"] for hook in group["hooks"]]
        self.assertTrue(any(".claude/skills/domain/SKILL.md" in command for command in commands), commands)


if __name__ == "__main__":
    unittest.main()
