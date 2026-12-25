"""Tests for the check that stands between private data and the public repository."""
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import check_public as cp
from pyrite import inbox

DENY = [re.compile("Bluebird", re.I)]
EXAMPLE_PDF = (Path(__file__).resolve().parents[2] / "example" / "applications"
               / "2026-11-acme-robotics-principal-robotics-software-engineer" / "Alex_Rivera_Resume_Acme_Robotics.pdf")


class Builtin(unittest.TestCase):
    def assertFound(self, text, words):
        self.assertTrue(any(words in f for f in cp.builtin_findings(text)), cp.builtin_findings(text))

    def test_real_looking_phone_is_found_and_fictional_one_is_not(self):
        self.assertFound("call (312) 867-5309", "phone")
        self.assertFound("call 312-867-5309", "phone")
        self.assertEqual(cp.builtin_findings("call (555) 010-0142"), [])

    def test_phone_numbers_with_spaces_or_a_country_code_are_found(self):
        for number in ("312 867 5309", "(312) 867 5309", "+1 312 867 5309", "+44 20 7946 0958", "+49 (30) 901820"):
            with self.subTest(number):
                self.assertFound(f"call {number} today", "phone")
        self.assertEqual(len(cp.builtin_findings("call +1 312-867-5309")), 1)

    def test_only_a_555_area_code_or_exchange_marks_a_number_as_fictional(self):
        self.assertEqual(cp.builtin_findings("call 312-555-0142 or (555) 010-0142"), [])
        self.assertFound("call 312-867-5550", "phone")

    def test_ordinary_numbers_are_not_phone_numbers(self):
        self.assertEqual(cp.builtin_findings("score +15, about 1,400 robots, 2026-11-06, build 3.14.159, +250 lines"), [])

    def test_personal_email_is_found_and_example_address_is_not(self):
        self.assertFound("write to someone@gmail.com", "personal email")
        self.assertEqual(cp.builtin_findings("alex.rivera@example.com, sam@contoso.com"), [])

    def test_private_network_details_are_found(self):
        self.assertFound("box.tailabc123.ts.net", "private network name")
        self.assertFound("100.68.1.2", "private network address")
        self.assertEqual(cp.builtin_findings("workstation.example-tailnet.ts.net and 8.8.8.8"), [])

    def test_home_folder_is_found(self):
        self.assertFound(r"C:\Users\somebody\project", "home folder")
        self.assertFound("/home/somebody/project", "home folder")

    def test_credentials_are_found(self):
        self.assertFound("key sk-ant-api03-abcdefgh", "credential")
        self.assertFound("ghp_" + "a" * 30, "credential")

    def test_phone_numbers_written_without_separators_are_found(self):
        for text in ("+13128675309", "+1.312.867.5309", "call 3128675309 today", "Phone: 13128675309", "mobile | 3128675309"):
            with self.subTest(text):
                self.assertFound(text, "phone")
        # 555 still marks one as made up, and ten digits with nothing saying they're a phone number are just a number.
        self.assertEqual(cp.builtin_findings("+15550100142, +1.555.010.0142, | Phone number | 5550100142 |, order 3128675309"), [])

    def test_a_home_folder_in_any_case_is_found_but_a_web_address_is_not(self):
        self.assertFound(r"c:\users\somebody\Downloads", "home folder")
        self.assertFound("C:/USERS/somebody/AppData", "home folder")
        self.assertEqual(cp.builtin_findings("https://api.example.com/users/somebody"), [])

    def test_more_kinds_of_credentials_are_found(self):
        for text in ("github_pat_" + "A1b2" * 10, "OPENAI_API_KEY=sk-proj-" + "a1B2" * 8, "AIza" + "x1Y2z3" * 5 + "abcde",
                     "sk_live_" + "4eC39HqLyjWDarjtT1zdp7dc", "https://hooks.slack.com/services/T000/B000/" + "x" * 24,
                     "aws_secret_access_key = wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "password = 'Hunter2Hunter2!'",
                     "IMAP_PASSWORD=qwer tyui opas dfgh",
                     # Joined at run time, so gitleaks doesn't take the sample token for a real one.
                     "eyJhbGciOiJIUzI1NiJ9" + ".eyJzdWIiOiIxMjM0NTY3ODkwIn0" + ".dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"):
            with self.subTest(text[:20]):
                self.assertFound(text, "credential")
        # Code that passes a secret along, a type, and the usual stand-ins aren't secrets.
        self.assertEqual(cp.builtin_findings("token = cfg.token\npassword: str\nIMAP_PASSWORD=abcd efgh ijkl mnop\n"
                                             "password = os.environ['IMAP_PASSWORD']\napi_key = your_api_key_here\n"
                                             "token_url: https://oauth2.example.com/token\n"), [])

    def test_more_personal_email_domains_are_found(self):
        for address in ("someone@fastmail.com", "someone@comcast.net", "someone@pm.me", "someone@GMAIL.COM"):
            with self.subTest(address):
                self.assertFound(address, "personal email")

    def test_phone_numbers_with_other_separators_are_found(self):
        for number in ("(608)-867-5309", "608–867–5309", "608/867-5309", "(608) — 867-5309"):
            with self.subTest(number):
                self.assertFound(f"call {number} today", "phone")
        self.assertEqual(cp.builtin_findings("call (608)-555-0142 or 608–555–0142"), [])

    def test_phone_numbers_with_unicode_dashes_or_spaced_separators_are_found(self):
        # A non-breaking hyphen, a figure dash or a minus sign, as a word processor or a paste can leave them, and
        # separators with spaces around them (#301).
        for number in ("608\u2011867\u20115309", "608\u2012867\u20125309", "608\u2212867\u22125309", "608 - 867 - 5309",
                       "608 / 867-5309", "(608) 867 \u2013 5309", "608 \u2014 867 \u2014 5309"):
            with self.subTest(number):
                self.assertFound(f"call {number} today", "phone")
        self.assertEqual(cp.builtin_findings("call 608\u2011555\u20110142 or 608 - 555 - 0142"), [])

    def test_every_free_mail_domain_pyrite_knows_is_a_personal_one(self):
        for address in ("someone@ymail.com", "someone@mac.com", "someone@msn.com", "someone@gmx.com", "someone@sbcglobal.net",
                        *(f"someone@{domain}" for domain in inbox.FREE_MAIL)):
            with self.subTest(address):
                self.assertFound(address, "personal email")
        # The made-up addresses tests wrote before these domains were checked are known one by one, and only those.
        self.assertEqual(cp.builtin_findings("Contoso HR <contoso.recruiting@gmx.com>, jo@gmx.com"), [])
        self.assertFound("write to jo.doe@gmx.com", "personal email")
        # A generic word is personal only as the whole domain, not as the start of a company's own.
        self.assertEqual(cp.builtin_findings("someone@mail.example.com, someone@web.example.org, someone@inbox.example.net"), [])

    def test_every_match_holds_what_the_quick_check_looks_for(self):
        # A text without what MUST_CONTAIN names skips the pattern, so that has to be inside every match the pattern makes.
        samples = ["call (312) 867-5309 or 312.867.5309, (608)-867-5309, 608–867–5309, 608/867-5309",
                   "608\u2011867\u20115309, 608\u2012867\u20125309, 608\u2212867\u22125309, 608 - 867 - 5309, 608 / 867-5309",
                   "+44 20 7946 0958, +49 (30) 901820, +1.312.867.5309",
                   "Phone: 13128675309, mobile | 3128675309", "someone@GMAIL.COM, a.b+c@mail.example.co.uk",
                   "box.tailabc123.ts.net, HOST.corp.TS.NET", "100.68.1.2, 100.127.255.1", r"C:\Users\somebody, c://USERS//x",
                   "/home/x, /Users/x", "sk-ant-api03-abcdefgh, sk-proj-" + "a1B2" * 8 + ", sk-" + "a" * 40,
                   "ghp_" + "a" * 30 + ", github_pat_" + "A1b2" * 10 + ", glpat-" + "x" * 20 + ", xoxb-1234567890",
                   "https://hooks.slack.com/services/T000/B000/" + "x" * 24 + ", AKIA" + "A" * 16 + ", AIza" + "x" * 35,
                   "rk_live_" + "a" * 16 + ", -----BEGIN RSA PRIVATE KEY-----",
                   "eyJhbGciOiJIUzI1NiJ9" + ".eyJzdWIiOiIxMjM0NTY3ODkwIn0" + ".dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U",
                   "aws_secret_access_key = wJalrXUtnFEMI/K7MDENG, password = 'Hunter2Hunter2!', API.KEY: x1y2z3w4v5",
                   "\u017fecret_token=abc12345xyz, PassPhrase : \"q1w2e3r4t5\""]
        for pattern, need in cp.MUST_CONTAIN.items():
            found = [m.group(0) for text in samples for m in pattern.finditer(text)]
            with self.subTest(pattern.pattern[:30]):
                self.assertTrue(found)
                self.assertEqual([m for m in found if not need.search(m)], [])


class Blobs(unittest.TestCase):
    def scan(self, path, blob=b"", deny=DENY):
        return cp.scan_blob(path, blob, deny)

    def test_private_paths_are_refused_even_when_empty(self):
        for path in ("profile/facts.md", "applications/x/resume.md", "archive/a.pdf", "data/pyrite.db",
                     "tools/copy.db", ".pyrite-home", "somewhere/imap.env", "Profile/facts.md", "DATA/pyrite.db", ".env.local",
                     "tools/imap.env.bak", "backup/pyrite.db-journal", "backup/pyrite.sqlite3", "backup/pyrite.db.bak"):
            with self.subTest(path):
                self.assertIn("private path", self.scan(path))
        for path in ("tools/pyrite/imap.env.example", ".env.example", "tools/pyrite/static/profile/basics.js"):
            with self.subTest(path):
                self.assertNotIn("private path", self.scan(path))

    def test_example_workspace_is_allowed(self):
        self.assertEqual(self.scan("example/profile/facts.md", b"Alex Rivera"), [])
        self.assertEqual(self.scan("example/applications/a/resume.md", b"Alex Rivera"), [])

    def test_stray_documents_are_refused(self):
        self.assertTrue(self.scan("resume.pdf", b"%PDF"))
        self.assertTrue(self.scan("tools/resume.docx", b"x"))

    def test_denylist_terms_are_found_in_any_case(self):
        self.assertTrue(self.scan("tools/a.py", b"the BLUEBIRD project"))
        self.assertEqual(self.scan("tools/a.py", b"nothing to see"), [])

    def test_text_inside_a_docx_is_read(self):
        import io
        import zipfile
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("docProps/core.xml", "<creator>Bluebird</creator>")
        self.assertTrue(self.scan("example/applications/a/x.docx", buffer.getvalue()))

    def test_text_inside_a_pdf_stream_is_read(self):
        import zlib
        blob = b"%PDF-1.7\nstream\n" + zlib.compress(b"Bluebird") + b"\nendstream\n"
        self.assertTrue(self.scan("example/applications/a/x.pdf", blob))

    def test_a_denylisted_name_in_a_path_is_found(self):
        found = self.scan("example/applications/2026-11-bluebird-staff-engineer/notes.md", b"fit notes")
        self.assertTrue(any("in the file's path" in f for f in found), found)
        self.assertEqual(self.scan("example/applications/2026-11-acme-staff-engineer/notes.md", b"fit notes"), [])

    def test_branch_and_tag_names_are_checked(self):
        self.assertTrue(cp.ref_findings(["refs/heads/main", "refs/heads/bluebird-application"], DENY))
        self.assertEqual(cp.ref_findings(["refs/heads/main", "refs/tags/v1"], DENY), [])

    def test_binary_content_is_refused_whatever_its_extension(self):
        for path in ("backup/search.sqlite3", "notes/export.doc", "tools/readme.txt"):
            with self.subTest(path):
                self.assertTrue(any("binary file" in f for f in self.scan(path, b"SQLite format 3\x00" + bytes(range(200)))))
        self.assertEqual(self.scan("tools/readme.txt", "plain text, with an é".encode()), [])

    def test_pdf_author_written_as_utf16_is_read(self):
        literal = b"%PDF-1.7\n<< /Author (\xfe\xff" + "Bluebird (team)".encode("utf-16-be").replace(b"(", b"\\(").replace(b")", b"\\)") + b") >>"
        hexed = b"%PDF-1.7\n<< /Author <FEFF" + "Bluebird".encode("utf-16-be").hex().upper().encode() + b"> >>"
        for blob in (literal, hexed):
            self.assertIn("Bluebird", cp.pdf_metadata(blob))

    @unittest.skipUnless(cp.pdf_text((EXAMPLE_PDF).read_bytes()), "needs pypdf or poppler's pdftotext")
    def test_words_on_a_pdf_page_are_read(self):
        blob = EXAMPLE_PDF.read_bytes()
        self.assertEqual(self.scan("example/applications/a/x.pdf", blob), [])
        found = self.scan("example/applications/a/x.pdf", blob, [re.compile("Northbridge Robotics", re.I)])
        self.assertTrue(any("denylisted" in f for f in found), found)

    def test_a_pdf_nothing_can_read_is_refused(self):
        from unittest import mock
        with mock.patch.object(cp, "pdf_text", return_value=None):
            found = self.scan("example/applications/a/x.pdf", EXAMPLE_PDF.read_bytes())
        self.assertIn(cp.UNREADABLE_PDF, found)

    @staticmethod
    def png(kind, data):
        chunk = len(data).to_bytes(4, "big") + kind + data + b"\0\0\0\0"
        return b"\x89PNG\r\n\x1a\n" + chunk

    def test_png_pixels_are_not_mistaken_for_text(self):
        self.assertEqual(self.scan("docs/screenshots/a.png", self.png(b"IDAT", b"bluebird")), [])

    def test_png_metadata_is_read(self):
        self.assertTrue(self.scan("docs/screenshots/a.png", self.png(b"tEXt", b"Author\0Bluebird")))

    def test_icons_and_doc_images_may_be_pngs_but_nothing_else_binary(self):
        for folder in ("tools/pyrite/static/icons/", "docs/images/"):
            with self.subTest(folder):
                self.assertEqual(self.scan(folder + "mark.png", self.png(b"IDAT", b"bluebird")), [])
                self.assertTrue(self.scan(folder + "mark.png", self.png(b"tEXt", b"Author\0Bluebird")))
                self.assertTrue(any("of a kind this doesn't read" in f for f in self.scan(folder + "favicon.ico", b"\0\0\1\0")))
        self.assertTrue(any("binary file outside" in f for f in self.scan("tools/pyrite/static/mark.png", self.png(b"IDAT", b""))))

    def test_compressed_png_metadata_is_read(self):
        import zlib
        self.assertTrue(self.scan("docs/screenshots/a.png", self.png(b"zTXt", b"Author\0\0" + zlib.compress(b"Bluebird"))))

    def test_documents_are_read_as_a_reader_sees_them(self):
        # A name split across runs, as Word does where the formatting changes, and one written with entities.
        split = self.docx('<w:p><w:r><w:t>Blue</w:t></w:r><w:r><w:rPr><w:b/></w:rPr><w:t>bird</w:t></w:r></w:p>')
        self.assertTrue(any("denylisted" in f for f in self.scan("example/applications/a/x.docx", split)))
        entities = self.docx("<w:p><w:r><w:t>Blue&#98;ir&#x64; call 312&#45;867-5309</w:t></w:r></w:p>")
        found = self.scan("example/applications/a/x.docx", entities)
        self.assertTrue(any("denylisted" in f for f in found), found)
        self.assertTrue(any("phone number" in f for f in found), found)
        self.assertEqual(self.scan("example/applications/a/x.docx", self.docx("<w:p><w:r><w:t>Alex Rivera</w:t></w:r></w:p>")), [])

    def test_only_documents_and_screenshots_this_reads_are_allowed(self):
        import io
        import zipfile
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("xl/sharedStrings.xml", "<sst><si><t>Bluebird</t></si></sst>")
        for path in ("example/applications/a/tracker.xlsx", "example/applications/a/sent.zip", "docs/screenshots/deck.pptx",
                     "docs/screenshots/a.jpg"):
            with self.subTest(path):
                found = self.scan(path, buffer.getvalue())
                self.assertTrue(any("of a kind this doesn't read" in f for f in found), found)
        # A zip's members are read wherever it is, so what's inside is named too.
        self.assertTrue(any("denylisted" in f for f in self.scan("example/applications/a/tracker.xlsx", buffer.getvalue())))
        found = self.scan("example/applications/a/x.docx", b"PK\x03\x04 not really a document")
        self.assertTrue(any(cp.UNREADABLE_ARCHIVE in f for f in found), found)

    def test_utf16_text_in_png_metadata_is_read(self):
        exif = b"MM\0*" + "XPAuthor Bluebird".encode("utf-16-le")
        self.assertTrue(self.scan("docs/screenshots/a.png", self.png(b"eXIf", exif)))
        self.assertTrue(self.scan("docs/screenshots/a.png", self.png(b"eXIf", b"\0" + "Bluebird".encode("utf-16-le"))))

    @staticmethod
    def docx(body):
        import io
        import zipfile
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("[Content_Types].xml", "<Types/>")
            archive.writestr("word/document.xml", f'<w:document xmlns:w="w"><w:body>{body}</w:body></w:document>')
        return buffer.getvalue()

    def test_empty_denylist_file_is_refused(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "deny.txt"
            path.write_text("# only a comment\n", encoding="utf-8")
            with self.assertRaises(SystemExit):
                cp.load_denylist(path)


class PdfReader(unittest.TestCase):
    """The reader of PDF pages is part of what a remembered verdict depends on, so another version of it is another name."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tool = Path(tmp.name) / "pdftotext.exe"
        self.tool.write_bytes(b"poppler")

    def name(self, said=b"pdftotext version 24.02.0\n", fails=False):
        answer = subprocess.CompletedProcess([], 0, b"", said)
        run = mock.patch.object(cp.subprocess, "run", side_effect=OSError("gone")) if fails else \
            mock.patch.object(cp.subprocess, "run", return_value=answer)
        with mock.patch.dict(sys.modules, {"pypdf": None}), mock.patch.object(cp, "_pdftotext", return_value=str(self.tool)), run:
            return cp.pdf_reader.__wrapped__()

    def test_pdftotext_is_named_by_its_place_size_time_and_version(self):
        first = self.name()
        self.assertIn("pdftotext version 24.02.0", first)
        self.assertEqual(self.name(), first)
        self.assertNotEqual(self.name(said=b"pdftotext version 25.01.0\n"), first)
        modified = self.tool.stat().st_mtime_ns
        os.utime(self.tool, ns=(modified, modified + 10**9))
        self.assertNotEqual(self.name(), first)
        os.utime(self.tool, ns=(modified, modified))
        self.tool.write_bytes(b"poppler, newer")
        os.utime(self.tool, ns=(modified, modified))
        self.assertNotEqual(self.name(), first)

    def test_a_reader_that_cannot_be_named_is_never_the_same_twice(self):
        self.assertNotEqual(self.name(fails=True), self.name(fails=True))

    def test_pypdf_is_named_by_its_version(self):
        fake = mock.Mock(__version__="9.9.9", __file__="/somewhere/pypdf/__init__.py")
        with mock.patch.dict(sys.modules, {"pypdf": fake}):
            self.assertEqual(cp.pdf_reader.__wrapped__(), "pypdf 9.9.9 at /somewhere/pypdf/__init__.py")


@unittest.skipUnless(shutil.which("git"), "needs git")
class GitRepository(unittest.TestCase):
    """A throwaway repository with one commit, which the check reads in place of this one."""

    def git(self, *args, input=None):
        return subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=Sam Doe", "-c", "user.email=sam@example.com", *args],
                              capture_output=True, text=True, encoding="utf-8", check=True, timeout=60, input=input).stdout.strip()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        self.git("init", "-q")
        (self.repo / "README.md").write_text("A project.\n", encoding="utf-8")
        self.git("add", "README.md")
        self.git("commit", "-q", "-m", "Start")
        patcher = mock.patch.object(cp, "REPO", self.repo)
        patcher.start()
        self.addCleanup(patcher.stop)

    def commit(self, files, message="Change"):
        for path, text in files.items():
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            if isinstance(text, bytes):
                (self.repo / path).write_bytes(text)
            else:
                (self.repo / path).write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)


class Repository(GitRepository):
    """What a push publishes besides the files: a submodule, and the tags with their messages."""

    def test_a_clean_repository_passes(self):
        self.assertEqual(cp.scan_repository([]).problems, [])

    def test_a_submodule_is_named_rather_than_crashing_the_check(self):
        commit = self.git("rev-parse", "HEAD")
        self.git("update-index", "--add", "--cacheinfo", f"160000,{commit},vendor/lib")
        self.assertEqual(cp.scan_repository([]).problems, [f"vendor/lib: {cp.SUBMODULE}"])
        self.git("commit", "-q", "-m", "Add a submodule")
        self.assertEqual(cp.scan_repository([]).problems, [f"vendor/lib: {cp.SUBMODULE}"])

    def test_an_annotated_tags_message_and_tagger_are_checked(self):
        self.git("tag", "-a", "v1", "-m", "Release. Questions to 312-867-5309.")
        self.git("tag", "v2")  # A lightweight tag has no message of its own.
        found = cp.scan_repository([re.compile("Sam Doe")]).problems
        self.assertIn("tag v1: phone number 312-867-5309", found)
        self.assertIn("tag v1: denylisted term 'Sam Doe'", found)

    def test_every_path_of_every_commit_is_read_as_git_lists_it(self):
        self.commit({"docs/a.md": "one\n", "tools/x/b.py": "two\n"})
        self.git("checkout", "-q", "-b", "side")
        self.commit({"tools/x/c.py": "three\n", "tools/naïve café.md": "four\n"})
        self.git("checkout", "-q", "-")
        self.git("mv", "docs", "guide")
        self.commit({"guide/a.md": "one, changed\n"}, "Rename")
        self.git("merge", "-q", "--no-ff", "side", "-m", "Merge")
        # The same tree at the root of one commit and inside another: each place gives its files their own paths.
        root = self.git("rev-parse", "HEAD^{tree}")
        outer = self.git("mktree", "-z", input=f"040000 tree {root}\twrap\0")
        self.git("update-ref", "refs/heads/wrapped", self.git("commit-tree", outer, "-p", "HEAD", "-m", "Wrap"))
        (self.repo / "staged.txt").write_text("staged\n", encoding="utf-8")
        self.git("add", "staged.txt")
        expected: dict[str, set[str]] = {}
        for commit in self.git("rev-list", "--all").split():
            for line in self.git("-c", "core.quotePath=false", "ls-tree", "-r", commit).splitlines():
                meta, path = line.split("\t", 1)
                expected.setdefault(meta.split()[2], set()).add(path)
        for line in self.git("-c", "core.quotePath=false", "ls-files", "-s").splitlines():
            meta, path = line.split("\t", 1)
            expected.setdefault(meta.split()[1], set()).add(path)
        with cp.object_reader() as read:
            self.assertEqual(cp.history(read).blobs, expected)
        self.assertIn("wrap/tools/naïve café.md", {path for paths in expected.values() for path in paths})

    def test_a_tag_on_a_blob_or_a_tree_is_read(self):
        blob = self.git("hash-object", "-w", "--stdin", input="Call 312-867-5309.\n")
        self.git("tag", "loose", blob)
        inner = self.git("hash-object", "-w", "--stdin", input="Notes.\n")
        tree = self.git("mktree", "-z", input=f"100644 blob {inner}\tfacts.md\0")
        self.git("tag", "-a", "folder", self.git("mktree", "-z", input=f"040000 tree {tree}\tprofile\0"), "-m", "A folder")
        found = cp.scan_repository([]).problems
        self.assertIn(f"blob {blob}, which a ref points at outside any tree: phone number 312-867-5309", found)
        self.assertIn("profile/facts.md: private path", found)

    def test_history_is_read_on_a_branch_with_no_commits_yet(self):
        self.commit({"notes.txt": "Call 312-867-5309.\n"})
        self.git("checkout", "-q", "--orphan", "fresh")
        self.git("rm", "-rq", "--cached", ".")
        self.assertIn("notes.txt: phone number 312-867-5309", cp.scan_repository([]).problems)

    def test_an_object_git_cannot_read_stops_the_check(self):
        with cp.object_reader() as read, self.assertRaises(RuntimeError):
            read("0" * 40)

    def test_scanning_in_several_processes_finds_the_same(self):
        self.commit({f"notes/{n}.txt": f"Call 312-867-{5300 + n}.\nBluebird\n" for n in range(6)})
        self.commit({"docs/x.zip": "not text\0", "profile/a.md": "private\n"})
        alone = cp.scan_repository([re.compile("bluebird", re.I)]).problems
        with mock.patch.object(cp, "PARALLEL_BYTES", 0), mock.patch.object(cp, "BATCH_BYTES", 1):
            together = cp.scan_repository([re.compile("bluebird", re.I)]).problems
        self.assertEqual(together, alone)
        self.assertEqual(len([f for f in alone if "phone number" in f]), 6)


class Cache(GitRepository):
    """A file that passed is remembered, and read again only once the rules change. One with a finding never is."""

    def setUp(self):
        super().setUp()
        self.store = self.repo / ".git" / cp.CACHE_NAME
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def scan(self, denylist=()):
        """The check's result with the cache, and the paths it read files at."""
        with mock.patch.object(cp, "scan_blob", wraps=cp.scan_blob) as spy:
            scan = cp.scan_repository(list(denylist), cache=True)
        return scan, sorted(call.args[0] for call in spy.call_args_list)

    def remembered(self):
        return {path for paths in json.loads(self.store.read_text(encoding="utf-8"))["clean"].values() for path in paths}

    def test_a_second_run_reads_only_what_is_new(self):
        self.commit({"docs/a.md": "one\n", "tools/b.py": "two\n"})
        first, read = self.scan()
        self.assertEqual(read, ["README.md", "docs/a.md", "tools/b.py"])
        self.assertEqual(first, cp.scan_repository([]))
        self.assertEqual(self.scan()[1], [])
        self.commit({"docs/c.md": "three\n"})
        self.git("mv", "tools/b.py", "tools/moved.py")  # The same contents at a path they haven't been read at.
        second, read = self.scan()
        self.assertEqual(read, ["docs/c.md", "tools/moved.py"])
        self.assertEqual((second.problems, second.files, second.remembered), ([], 5, 3))

    def test_a_finding_is_reported_on_every_run(self):
        self.commit({"notes.txt": "Call 312-867-5309.\n", "profile/a.md": "private\n", "docs/a.md": "fine\n",
                     "docs/b.md": "Bluebird\n"})
        self.git("tag", "-a", "v1", "-m", "Questions to 312-867-5309.")
        everything = cp.scan_repository(DENY).problems
        self.assertEqual(len(everything), 4)
        first, read = self.scan(DENY)
        self.assertEqual(first.problems, everything)
        second, read = self.scan(DENY)
        self.assertEqual(second.problems, everything)
        self.assertEqual(read, ["docs/b.md", "notes.txt", "profile/a.md"])
        self.assertEqual(self.remembered(), {"README.md", "docs/a.md"})

    def test_any_change_to_the_rules_forgets_everything(self):
        terms = self.folder / "denylist.txt"
        terms.write_text("# Terms\nBluebird\n", encoding="utf-8")
        before = cp.load_denylist(terms)
        key = cp.cache_key(before)
        edited = self.folder / "check_public.py"
        edited.write_bytes(cp.SOURCE.read_bytes() + b"\n# One more rule.\n")
        changes = [
            ("this file's source", before, mock.patch.object(cp, "SOURCE", edited)),
            ("the Python", before, mock.patch.object(sys, "version", sys.version + " and another")),
            ("the PDF reader", before, mock.patch.object(cp, "pdf_reader", return_value="pypdf 0.0.1 at elsewhere")),
            ("a term",[*before, re.compile("Robin", re.I)], contextlib.nullcontext()),
            ("a term's flags", [re.compile("Bluebird")], contextlib.nullcontext()),
            ("no denylist", [], contextlib.nullcontext()),
        ]
        for change, denylist, patch in changes:
            with self.subTest(change), patch:
                self.assertNotEqual(cp.cache_key(denylist), key)
        terms.write_text("# Terms, with a comment that changes nothing\nBluebird\n", encoding="utf-8")
        self.assertEqual(cp.cache_key(cp.load_denylist(terms)), key)
        # And under another key, every file is read again.
        self.commit({"docs/a.md": "one\n"})
        self.scan(before)
        self.assertEqual(self.scan(before)[1], [])
        with mock.patch.object(cp, "SOURCE", edited):
            self.assertEqual(self.scan(before)[1], ["README.md", "docs/a.md"])
        terms.write_text("# Terms\nBluebird\nRobin\n", encoding="utf-8")
        self.assertEqual(self.scan(cp.load_denylist(terms))[1], ["README.md", "docs/a.md"])

    def test_a_cache_that_cannot_be_trusted_vouches_for_nothing(self):
        self.commit({"notes.txt": "Call 312-867-5309.\n"})
        readme, notes = self.git("rev-parse", "HEAD:README.md"), self.git("rev-parse", "HEAD:notes.txt")
        key = cp.cache_key([])
        claim = {readme: ["README.md"], notes: ["notes.txt"]}  # The file with a phone number in it, passed.
        # Whole and under these rules, the claim would be believed: the cache is trusted as far as .git/ is.
        self.store.write_text(json.dumps({"key": key, "clean": claim}), encoding="utf-8")
        self.assertEqual(cp.load_cache(self.store, key), {readme: {"README.md"}, notes: {"notes.txt"}})
        broken = {
            "not JSON": b"{not json",
            "cut short": json.dumps({"key": key, "clean": claim})[:-3].encode(),
            "other rules": json.dumps({"key": "0" * 64, "clean": claim}).encode(),
            "no key": json.dumps({"clean": claim}).encode(),
            "a list": json.dumps([key, claim]).encode(),
            "paths as text": json.dumps({"key": key, "clean": {readme: "README.md", notes: "notes.txt"}}).encode(),
            "a path as a number": json.dumps({"key": key, "clean": {readme: [1], notes: ["notes.txt"]}}).encode(),
            "not text": b"\xff\xfe\x00",
            "nested too deep": b"[" * 100_000,
        }
        for name, data in broken.items():
            with self.subTest(name):
                self.store.write_bytes(data)
                self.assertEqual(cp.load_cache(self.store, key), {})
        with self.subTest("cut short, in a scan"):
            self.store.write_bytes(broken["cut short"])
            scan, read = self.scan()
            self.assertEqual(read, ["README.md", "notes.txt"])
            self.assertEqual(scan.problems, ["notes.txt: phone number 312-867-5309"])
        with self.subTest("a folder in its place"):
            self.store.unlink()
            self.store.mkdir()
            with mock.patch("sys.stderr", new_callable=io.StringIO) as err:
                scan, read = self.scan()
            self.assertEqual(read, ["README.md", "notes.txt"])
            self.assertEqual(scan.problems, ["notes.txt: phone number 312-867-5309"])
            self.assertIn("couldn't be remembered", err.getvalue())

    def test_a_pdf_is_read_again_once_another_reader_would_read_it(self):
        self.commit({"example/applications/a.pdf": b"%PDF-1.4\n%%EOF\n"})
        with mock.patch.object(cp, "pdf_text", return_value="Words on the page."), \
                mock.patch.object(cp, "pdf_reader", return_value="pypdf 1.0 at here"):
            self.scan()
            self.assertEqual(self.scan()[1], [])
            with mock.patch.object(cp, "pdf_reader", return_value="pypdf 1.1 at here"):
                self.assertEqual(self.scan()[1], ["README.md", "example/applications/a.pdf"])
        # One that nothing here can read is a finding, so it's read every time.
        with mock.patch.object(cp, "pdf_text", return_value=None):
            self.scan()
            scan, read = self.scan()
        self.assertEqual((scan.problems, read), ([f"example/applications/a.pdf: {cp.UNREADABLE_PDF}"], ["example/applications/a.pdf"]))

    def test_every_worktree_of_a_clone_shares_one_cache(self):
        self.scan()
        other = self.folder / "other"
        self.git("worktree", "add", "-q", str(other))
        with mock.patch.object(cp, "REPO", other):
            self.assertTrue(cp.cache_file().samefile(self.store))
            self.assertEqual(self.scan()[1], [])

    def test_a_cache_that_cannot_be_saved_leaves_the_last_one_whole(self):
        self.scan()
        before = self.store.read_bytes()
        self.commit({"docs/a.md": "one\n"})
        with mock.patch.object(cp.os, "replace", side_effect=OSError("in use")), \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            scan, read = self.scan()
        self.assertEqual((scan.problems, read), ([], ["docs/a.md"]))
        self.assertIn("in use", err.getvalue())
        self.assertEqual(self.store.read_bytes(), before)
        self.assertEqual([path.name for path in self.store.parent.glob(f"{cp.CACHE_NAME}*")], [cp.CACHE_NAME])
        self.assertEqual(self.scan()[1], ["docs/a.md"])

    def test_no_cache_reads_everything_and_remembers_nothing(self):
        def run(*args):
            with mock.patch.object(sys, "argv", ["check_public.py", *args]), \
                    mock.patch("sys.stdout", new_callable=io.StringIO) as out:
                self.assertEqual(cp.main(), 0)
            return out.getvalue()

        self.assertNotIn("Read ", run("--no-cache"))
        self.assertFalse(self.store.exists())
        self.assertNotIn("Read ", run())
        self.assertIn("Read 0 of 1 file versions.", run())
        self.assertNotIn("Read ", run("--no-cache"))


if __name__ == "__main__":
    unittest.main()
