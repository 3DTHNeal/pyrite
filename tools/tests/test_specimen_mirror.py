"""design/specimen is a mirror of the Specimen design system: its files match the hashes mirror.txt pins, so an edit made
here fails instead of drifting from the source every project reads."""
import hashlib
import json
import re
import unittest

from support import CODE_ROOT

MIRROR = CODE_ROOT / "design" / "specimen"


def pins() -> dict[str, str]:
    text = (MIRROR / "mirror.txt").read_text(encoding="utf-8")
    return {name: digest for digest, name in re.findall(r"(?m)^([0-9a-f]{64})  (\S+)$", text)}


class Mirror(unittest.TestCase):
    def test_every_file_is_pinned_and_nothing_else_is_here(self):
        present = {path.name for path in MIRROR.iterdir()} - {"mirror.txt"}
        self.assertEqual(present, set(pins()))

    def test_no_file_was_edited_here(self):
        for name, digest in pins().items():
            with self.subTest(name):
                # A Windows checkout may write CRLF, so line endings are read as LF before hashing.
                data = (MIRROR / name).read_bytes().replace(b"\r\n", b"\n")
                self.assertEqual(hashlib.sha256(data).hexdigest(), digest, f"edit Specimen, not {name}")

    def test_the_tokens_are_json(self):
        json.loads((MIRROR / "tokens.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
