"""tools/drillcore is Drillcore's own package, kept upstream and mirrored here as the assay is, so Pyrite can use its
checks without a second install. Its own tests are upstream. These check that the copy is the one mirrored, that it
loads here with nothing set up for it, and that what Pyrite uses of it works."""
import hashlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from support import CODE_ROOT

PACKAGE = CODE_ROOT / "tools" / "drillcore"
ASSAY = CODE_ROOT / "tools" / "assay"
SESSIONS = Path(__file__).parent / "fixtures" / "sessions"


def recorded(folder: Path) -> dict[str, str]:
    lines = (folder / "mirror.txt").read_text(encoding="utf-8").splitlines()
    return dict(line.split(" ", 1) for line in lines if line and not line.startswith("#"))


class IsAMirror(unittest.TestCase):
    """The script upstream copies the package whole, its static folder too, and writes mirror.txt. An edit made here
    would be lost at the next mirror, so it fails: carry the change upstream, then mirror it back."""

    def test_the_files_are_the_ones_mirrored(self):
        found = [path for path in PACKAGE.rglob("*") if path.is_file() and "__pycache__" not in path.relative_to(PACKAGE).parts
                 and path.suffix != ".pyc" and path.relative_to(PACKAGE).as_posix() != "mirror.txt"]
        self.assertGreater(len(found), 20)
        whole = hashlib.sha256()
        for path in sorted(found, key=lambda path: path.relative_to(PACKAGE).as_posix()):
            name = path.relative_to(PACKAGE).as_posix()
            whole.update(name.encode() + b"\0" + path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
        self.assertEqual(whole.hexdigest(), recorded(PACKAGE)["sha256"],
                         "tools/drillcore was changed here. It's a mirror: make the change upstream and mirror it again.")

    def test_the_version_is_the_one_mirrored(self):
        import drillcore
        self.assertEqual(recorded(PACKAGE)["version"], drillcore.__version__)


class LoadsHere(unittest.TestCase):
    """Importing any of it reads no workspace, writes nothing and needs no setting of its own, and its assay is the one
    beside it, mirrored from the same upstream commit."""

    def test_every_module_imports_with_nothing_set_up(self):
        modules = sorted(f"drillcore.{path.stem}" for path in PACKAGE.glob("*.py") if path.stem != "__init__")
        script = ("import importlib, sys\n"
                  f"for name in {modules!r}:\n"
                  "    importlib.import_module(name)\n"
                  "import assay\n"
                  "sys.stdout.write(assay.__file__)\n")
        with tempfile.TemporaryDirectory() as scratch:
            env = {key: value for key, value in os.environ.items() if not key.startswith(("DRILLCORE", "PYRITE"))}
            env.update(HOME=scratch, USERPROFILE=scratch, PYTHONPATH=str(CODE_ROOT / "tools"), PYTHONDONTWRITEBYTECODE="1")
            done = subprocess.run([sys.executable, "-c", script], cwd=scratch, env=env, capture_output=True, text=True,
                                  timeout=120, check=False)
            self.assertEqual((done.returncode, done.stderr), (0, ""))
            self.assertEqual(Path(done.stdout).resolve(), (ASSAY / "__init__.py").resolve())
            self.assertEqual(list(Path(scratch).iterdir()), [])

    def test_the_assay_is_the_one_it_was_mirrored_with(self):
        # The script upstream mirrors both packages from one commit and records the assay's digest in this package's
        # stamp, so the assay drillcore was written against is the one here, not an older or newer copy.
        self.assertEqual(recorded(PACKAGE)["assay"], recorded(ASSAY)["sha256"])


class ReadsSessions(unittest.TestCase):
    """`sessions` reads the prompts a person typed from Claude Code's transcripts. The fixture is fictional."""

    def test_the_prompts_a_person_typed(self):
        from drillcore import sessions
        found = sessions.read(SESSIONS)
        self.assertEqual([(prompt.session, prompt.text) for prompt in found], [
            ("a-first-session", "Tailor the resume for the Acme Robotics posting."),  # The reminder in front is the app's.
            ("a-first-session", "Keep it to one page."),  # Typed while the assistant was busy.
            ("a-first-session", "Now draft the cover letter."),  # Kept once, though the resumed session copies it.
            ("b-resumed-session", "Check the letter against the fact bank."),
        ])
        self.assertEqual(found[-1].at, "2026-03-03T14:30:00.000Z")


if __name__ == "__main__":
    unittest.main()
