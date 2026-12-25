#!/usr/bin/env python3
"""Refuse to publish anything personal. Reads every commit, not just the current files.

Two layers:

1. Built-in checks need nothing private, so they run in CI too. They look for private
   paths, databases, phone numbers, personal email addresses, private network names
   and addresses, and credentials.
2. A denylist of terms that only you know (employers, internal names, targets). It
   stays in your private workspace, because a public list of secrets would be a leak
   in itself. This layer runs from the pre-push hook on your machine.

Usage:
    python tools/check_public.py                       built-in checks only
    python tools/check_public.py --denylist FILE       both layers
    python tools/check_public.py --no-cache            read every file, even those that passed before

A file that passed is remembered, by its contents and its path, in the clone's git folder,
so the next run reads only what's new. Any change to this file, to the denylist's terms, to
the Python running it or to the reader of PDF pages forgets everything. A file with a
finding is never remembered, so every finding is reported on every run. Commit messages,
tags and branch names are always read.

Findings print the term, so keep this output out of public CI logs: only the built-in
layer runs there. Exit status is 1 if anything is found.
"""
import argparse
import concurrent.futures
import contextlib
import functools
import hashlib
import html
import io
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
import zlib
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import NamedTuple

# Before the definitions below, which an older Python can't read: a privacy check that crashes mustn't look like one that ran.
if sys.version_info < (3, 11):  # noqa: UP036
    sys.exit("This check needs Python 3.11 or newer, and this is {}.{}. On Windows, `py -3 tools/check_public.py` runs the newest "
             "one installed, and elsewhere `python3` may be newer.".format(*sys.version_info[:2]))

SOURCE = Path(__file__).resolve()
REPO = SOURCE.parents[1]
# Where files that passed are remembered: in the clone's git folder, which all its worktrees share and no push sends.
CACHE_NAME = "pyrite-public-check.json"

# Private files belong in the workspace. Anything under example/ is fictional and allowed. Matched in any case, since
# Windows and macOS treat Profile/ and profile/ as one folder, and including a database's journal and backups, and any
# .env file but an example one.
FORBIDDEN_PATH = re.compile(
    r"^(profile|applications|archive|data)/|(^|/)\.pyrite-home$"
    r"|\.(?:db|sqlite3?)(?:-shm|-wal|-journal)?(?:\.bak|\.old|~)?$"
    r"|(^|/)imap\.env(?:\.(?!example$)[^/]+)?$|(^|/)\.env(?:\.(?!example$|sample$|template$)[^/]+)?$",
    re.I,
)
# Binary files can't be read reliably, so only these places may hold them, and only the kinds read below: a .docx's
# text, a PDF's pages and a PNG's metadata. A spreadsheet or an archive there would pass with its insides unread.
BINARY_SUFFIXES = {".pdf", ".docx", ".png", ".jpg", ".jpeg", ".gif", ".zip", ".xlsx", ".pptx", ".db", ".sqlite", ".sqlite3"}
BINARY_ALLOWED = re.compile(r"^(example/applications/|docs/screenshots/|docs/images/|tools/pyrite/static/icons/)")
BINARY_PLACES = "example/applications/, docs/screenshots/, docs/images/ and tools/pyrite/static/icons/"
BINARY_KINDS = {".docx", ".pdf", ".png"}
# A zip's members are read up to this size each. A larger one, or one that won't open, is a finding, not a pass.
MEMBER_LIMIT = 50 * 1024 * 1024
UNREADABLE_ARCHIVE = "archive or document whose contents can't be read here, so nothing vouches for them"

# North American numbers, written with dashes of any length, dots, spaces or a slash after the area code, a separator
# with a space each side, and anything written with a country code. The dashes include the non-breaking hyphen, the
# figure dash and the minus sign a word processor or a paste can leave.
DASHES = "-\u2010\u2011\u2012\u2013\u2014\u2212"  # The ASCII hyphen first, so it can't be read as a range.
# A space goes each side of a separator or neither, since "628 -210 2000" is three numbers, as a PDF's drawing has them.
PHONE = re.compile(rf"(?<![\d.])(?:\(\d{{3}}\)(?:\s?[{DASHES}.]\s?|\s)?|\b\d{{3}}(?:([ ]?)[{DASHES}./]\1| ))"
                   rf"\d{{3}}(?:([ ]?)[{DASHES}.]\2| )\d{{4}}\b")
INTERNATIONAL_PHONE = re.compile(r"(?<![\w+])\+\d[\d ().-]{7,18}\d\b")
# Ten digits run together are a phone number only where something says so: a ten-digit order or build number isn't.
BARE_PHONE = re.compile(r"\b(?:phone|tel|telephone|mobile|cell|call|text|sms|fax|whatsapp)\b[^\d\n]{0,25}(?<![\d.+-])(1?\d{10})(?!\d)",
                        re.I)
UNREADABLE_PDF = "PDF whose pages can't be read here, so nothing vouches for them. Install poppler's pdftotext, or pypdf"
PDF_UTF16_STRING = re.compile(rb"\(\xfe\xff((?:[^()\\]|\\.)*)\)")
PDF_UTF16_HEX = re.compile(rb"<\s*FEFF([0-9A-Fa-f\s]+)>")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})")
# Free mail and home internet providers, known by the start of the domain, and those named with a generic word, such as
# mail.com, only as the whole domain, so mail.example.com isn't one. Every domain in pyrite.inbox's FREE_MAIL is here.
PERSONAL_EMAIL_DOMAIN = re.compile(
    r"^(?:(gmail|googlemail|outlook|hotmail|live|msn|yahoo|ymail|rocketmail|icloud|me|mac|proton|protonmail|pm|aol"
    r"|fastmail|gmx|hushmail|tutanota|tuta|yandex|zoho|zohomail|comcast)\."
    r"|(mail\.com|mail\.ru|inbox\.com|web\.de|(att|sbcglobal|bellsouth|verizon|cox|charter|earthlink|optonline)\.net)$)", re.I)
# Made-up addresses that tests wrote at gmx.com and ymail.com before those were checked. They're in the history for good,
# so they're known one by one. A new test builds its address at run time instead, such as "jo@" + "gmx.com".
FICTIONAL_EMAIL = {"contoso.hr@gmx.com", "contoso.hr@ymail.com", "contoso.recruiting@gmx.com", "dan.fabrikam@gmx.com",
                   "jo.recruiting@gmx.com", "jo@gmx.com", "other@gmx.com"}
TAILNET = re.compile(r"\b[a-z0-9-]+\.(tail[0-9a-f]{4,}|[a-z0-9-]+)\.ts\.net\b", re.I)
SAFE_TAILNET = re.compile(r"example-tailnet\.ts\.net$", re.I)
CGNAT_IP = re.compile(r"\b100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}\b")
# Windows doesn't care how "Users" is written, so neither does this. The Unix forms keep their case, since a web
# address such as api.example.com/users/name isn't a home folder.
USER_PATH = re.compile(r"(?:[A-Za-z]:[\\/]+(?i:users)[\\/]+|/home/|/Users/)([A-Za-z0-9._-]+)")
SAFE_USER = {"you", "me", "user", "username", "name", "example", "runner", "alex", "public"}
SECRET = re.compile(
    r"sk-ant-[A-Za-z0-9_-]{8,}|\bsk-(?:proj|svcacct|admin)-[A-Za-z0-9_-]{16,}|\bsk-[A-Za-z0-9]{40,}"
    r"|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|glpat-[A-Za-z0-9_-]{20,}"
    r"|xox[baprs]-[A-Za-z0-9-]{10,}|hooks\.slack\.com/services/[A-Za-z0-9_/-]{10,}"
    r"|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|\b[rs]k_live_[0-9A-Za-z]{16,}"
    r"|\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"  # a JSON web token
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
)
# A secret written as a setting: `password = "..."`, `IMAP_TOKEN: ...`, `aws_secret_access_key=...`. The value has to
# look like one, with letters and digits, so code that passes a variable along (`token = cfg.token`) isn't one.
# A match starts only where a name does. Any match from inside a name would match from its start too, so this finds
# the same, without retrying the pattern from every letter of every word, which took most of a scan's time.
ASSIGNED_SECRET = re.compile(
    r"(?<![\w.-])[\w.-]*(?:password|passwd|passphrase|secret|token|api_?key|access_?key)[\w.-]*[\"']?\s*[=:]\s*"
    r"(?P<quote>[\"']?)(?P<value>[^\s\"'`<>{}()\[\],;]{8,})(?P=quote)", re.I)
PLACEHOLDER = re.compile(r"(?:your|my|the|some|example|dummy|fake|placeholder|changeme|redacted|x+|\*+)\b|https?:", re.I)
# A Gmail app password as Google shows it: four groups of four letters. The start of the alphabet is the usual stand-in.
APP_PASSWORD = re.compile(r"password\w*[\"']?\s*[=:]\s*[\"']?(?!abcd efgh ijkl mnop)[a-z]{4} [a-z]{4} [a-z]{4} [a-z]{4}\b", re.I)
# Something every match of a pattern contains, which the regular expression engine finds far faster than the pattern,
# since most of these start with a character it can skip ahead to. A text without it can't hold a match, so the pattern
# isn't run there. The findings are the same, in under half the time over a history's tens of megabytes of text.
MUST_CONTAIN = {
    PHONE: re.compile(rf"\d{{3}}(?:([ ]?)[{DASHES}.]\1| )\d{{4}}"),
    INTERNATIONAL_PHONE: re.compile(r"\+\d"),
    BARE_PHONE: re.compile(r"\d{10}"),
    EMAIL: re.compile(r"@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"),
    TAILNET: re.compile(r"\.ts\.net", re.I),
    CGNAT_IP: re.compile(r"100\."),
    USER_PATH: re.compile(r"[\\/](?:(?i:users)[\\/]|home/)"),
    SECRET: re.compile(r"sk-|gh[pousr]_|github_pat_|glpat-|xox[baprs]-|hooks\.slack\.com/services/|AKIA|AIza|k_live_|eyJ|-----BEGIN "),
    ASSIGNED_SECRET: re.compile(r"password|passwd|passphrase|secret|token|api_?key|access_?key", re.I),
}


def matches(pattern: re.Pattern[str], text: str) -> Iterator[re.Match[str]]:
    """`pattern.finditer(text)`, skipped where MUST_CONTAIN says there can't be a match."""
    need = MUST_CONTAIN.get(pattern)
    return iter(()) if need is not None and not need.search(text) else pattern.finditer(text)


def builtin_findings(text: str) -> list[str]:
    """Personal data recognizable without knowing whose it is."""
    found = []
    for match in matches(PHONE, text):
        digits = re.sub(r"\D", "", match.group(0))
        # 555 as the area code or the exchange marks a number as made up. Elsewhere in a number it means nothing.
        if "555" not in (digits[:3], digits[3:6]):
            found.append(f"phone number {match.group(0)}")
    for match in matches(INTERNATIONAL_PHONE, text):
        digits = re.sub(r"\D", "", match.group(0))
        if len(digits) == 11 and digits.startswith("1"):
            # A North American number with its country code. Written "+1 312-867-5309", it was judged above; written
            # "+13128675309" or "+1.312.867.5309", it wasn't, and the same 555 rule settles it.
            if not PHONE.search(match.group(0)) and "555" not in (digits[1:4], digits[4:7]):
                found.append(f"phone number {match.group(0)}")
        elif 9 <= len(digits) <= 15:
            found.append(f"phone number {match.group(0)}")
    for match in matches(BARE_PHONE, text):
        digits = match.group(1)[-10:]
        if "555" not in (digits[:3], digits[3:6]):
            found.append(f"phone number {match.group(1)}")
    for match in matches(EMAIL, text):
        domain = match.group(1)
        if PERSONAL_EMAIL_DOMAIN.match(domain) and match.group(0).lower() not in FICTIONAL_EMAIL:
            found.append(f"personal email address {match.group(0)}")
    for match in matches(TAILNET, text):
        if not SAFE_TAILNET.search(match.group(0)):
            found.append(f"private network name {match.group(0)}")
    found += [f"private network address {m.group(0)}" for m in matches(CGNAT_IP, text)]
    for match in matches(USER_PATH, text):
        if match.group(1).lower() not in SAFE_USER and not match.group(1).startswith("<"):
            found.append(f"home folder path {match.group(0)}")
    found += [f"credential {m.group(0)[:12]}..." for m in matches(SECRET, text)]
    for match in matches(ASSIGNED_SECRET, text):
        # Judged as it reads, so the digits of an escape such as ä in a test's made-up password don't count.
        value = re.sub(r"\\(?:u[0-9A-Fa-f]{4}|x[0-9A-Fa-f]{2}|.)", "", match.group("value"))
        if re.search(r"[A-Za-z]", value) and re.search(r"\d", value) and not PLACEHOLDER.match(value):
            found.append(f"credential {match.group(0)[:20]}...")
    found += [f"credential {m.group(0)[:20]}..." for m in APP_PASSWORD.finditer(text)]
    return found


def load_denylist(path: Path) -> list[re.Pattern[str]]:
    """One case-insensitive regular expression per line. Blank lines and # comments are skipped."""
    patterns = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            patterns.append(re.compile(line, re.I))
    if not patterns:
        raise SystemExit(f"The denylist {path} is empty, so it would prove nothing.")
    return patterns


def denylist_findings(text: str, denylist: list[re.Pattern[str]]) -> list[str]:
    return [f"denylisted term {m.group(0)!r}" for pattern in denylist for m in [pattern.search(text)] if m]


def png_metadata(blob: bytes) -> str:
    """A PNG's text and EXIF chunks. Its pixels are compressed noise that can spell anything by chance."""
    parts, position = [], 8
    while position + 8 <= len(blob):
        length = int.from_bytes(blob[position:position + 4], "big")
        kind = blob[position + 4:position + 8]
        if kind in (b"tEXt", b"iTXt", b"eXIf"):
            data = blob[position + 8:position + 8 + length]
            # EXIF's Windows fields, such as XPAuthor, hold UTF-16 text, which reads as letters and NULs byte by byte.
            parts += [data.decode("latin-1"), utf16_text(data)]
        elif kind == b"zTXt":
            try:
                compressed = blob[position + 8:position + 8 + length].split(b"\0", 1)[1][1:]
                parts.append(zlib.decompress(compressed).decode("latin-1"))
            except (IndexError, zlib.error):
                parts.append("unreadable")
        position += length + 12
    return "\n".join(parts)


@functools.lru_cache(maxsize=1)
def _pdftotext() -> str | None:
    """poppler's pdftotext, from PATH or from beside git: Git for Windows ships it, though not on PATH outside Git Bash."""
    found = shutil.which("pdftotext")
    if found:
        return found
    try:
        exec_path = Path(subprocess.run(["git", "--exec-path"], capture_output=True, text=True, check=True).stdout.strip())
    except (OSError, subprocess.CalledProcessError):
        return None
    candidate = exec_path.parents[1] / "bin" / "pdftotext.exe"
    return str(candidate) if candidate.exists() else None


def pdf_text(blob: bytes) -> str | None:
    """The words on a PDF's pages, or None if nothing here can read them.

    A PDF stores its text as glyph codes, so inflating its streams finds nothing readable.
    This needs a real reader: pypdf if it's installed, and otherwise pdftotext.
    """
    try:
        import pypdf
    except ImportError:
        pypdf = None
    if pypdf:
        try:
            return "\n".join(page.extract_text() or "" for page in pypdf.PdfReader(io.BytesIO(blob)).pages)
        except Exception:
            return None
    tool = _pdftotext()
    if not tool:
        return None
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "blob.pdf"
        source.write_bytes(blob)
        try:
            out = subprocess.run([tool, "-enc", "UTF-8", str(source), "-"], capture_output=True, timeout=120)
        except (OSError, subprocess.SubprocessError):
            return None
    return out.stdout.decode("utf-8", "replace") if out.returncode == 0 else None


@functools.lru_cache(maxsize=1)
def pdf_reader() -> str:
    """The reader `pdf_text` uses, named closely enough that another version of it gets another name: another one can
    read a PDF's pages differently. pypdf by its version and place, and pdftotext by its place, size, time and version."""
    try:
        import pypdf
    except ImportError:
        pypdf = None
    if pypdf:
        return f"pypdf {pypdf.__version__} at {pypdf.__file__}"
    tool = _pdftotext()
    if not tool:
        return "nothing, so every PDF is a finding"
    try:
        stat = Path(tool).stat()
        version = subprocess.run([tool, "-v"], capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
    except (OSError, subprocess.SubprocessError) as err:
        # Unnamed, it's named differently every time, so nothing read with it is ever taken on trust.
        return f"pdftotext at {tool}, which can't be told apart from another: {err} {os.urandom(16).hex()}"
    said = (version.stdout + version.stderr).decode("utf-8", "replace").strip()
    return f"pdftotext at {tool}, {stat.st_size} bytes, modified {stat.st_mtime_ns}: {said}"


def pdf_metadata(blob: bytes) -> str:
    """A PDF's author, title and the like, which Word writes as UTF-16 and a plain read can't see."""
    parts = []
    for match in PDF_UTF16_STRING.finditer(blob):
        raw = re.sub(rb"\\([0-7]{1,3})", lambda m: bytes([int(m.group(1), 8) & 0xFF]), match.group(1))
        parts.append(re.sub(rb"\\(.)", rb"\1", raw, flags=re.S).decode("utf-16-be", "replace"))
    for match in PDF_UTF16_HEX.finditer(blob):
        digits = re.sub(rb"\s", b"", match.group(1))
        parts.append(bytes.fromhex(digits[:len(digits) // 4 * 4].decode()).decode("utf-16-be", "replace"))
    return "\n".join(parts)


def looks_binary(blob: bytes) -> bool:
    """The test git itself uses: text has no NUL bytes near its start."""
    return b"\0" in blob[:8000]


def utf16_text(data: bytes) -> str:
    """Runs of UTF-16 text in either byte order, at any offset: a name in EXIF or a Windows field."""
    runs = [m.group(0).decode("utf-16-le") for m in re.finditer(rb"(?:[\x20-\x7e]\x00){3,}", data)]
    runs += [m.group(0).decode("utf-16-be") for m in re.finditer(rb"(?:\x00[\x20-\x7e]){3,}", data)]
    return "\n".join(runs)


def xml_text(xml: str) -> str:
    """The words in a document's XML as a reader sees them.

    Word splits a paragraph into runs wherever the formatting changes, even inside a word, and writes characters as
    entities such as `&#105;`. So the text of each paragraph is joined up with its entities read, and the whole part
    is given again with a space for every tag, so words in neighboring cells aren't run together either.
    """
    paragraphs = re.split(r"</(?:w:p|a:p|text:p|text:h|si|row)>", xml)
    joined = [html.unescape(re.sub(r"<[^>]+>", "", paragraph)) for paragraph in paragraphs]
    return "\n".join(joined) + "\n" + html.unescape(re.sub(r"<[^>]+>", " ", xml))


def archive_text(blob: bytes, depth: int = 0) -> tuple[list[str], list[str]]:
    """The text of every member of a zip, a .docx, .xlsx or .pptx among them, and of zips inside it. Also what
    couldn't be read, since a member nobody read is one nobody checked."""
    parts: list[str] = []
    problems: list[str] = []
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as archive:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                if info.file_size > MEMBER_LIMIT:
                    problems.append(f"{UNREADABLE_ARCHIVE}: {info.filename} is too large to read")
                    continue
                data = archive.read(info)
                text = data.decode("utf-8", "replace")
                parts.append(text)
                if data.startswith(b"PK\x03\x04"):
                    if depth < 3:
                        inner, trouble = archive_text(data, depth + 1)
                        parts += inner
                        problems += trouble
                    else:
                        problems.append(f"{UNREADABLE_ARCHIVE}: {info.filename} is nested too deep to read")
                elif text.lstrip().startswith("<"):
                    parts.append(xml_text(text))
    except (zipfile.BadZipFile, zipfile.LargeZipFile, NotImplementedError, RuntimeError, OSError, EOFError, zlib.error) as err:
        problems.append(f"{UNREADABLE_ARCHIVE} ({type(err).__name__})")
    return parts, problems


def is_archive(path: str, blob: bytes) -> bool:
    return blob.startswith(b"PK\x03\x04") or Path(path).suffix.lower() in (".docx", ".xlsx", ".pptx", ".zip")


def readable_text(path: str, blob: bytes) -> str:
    """The text of a blob, including what's inside documents, since a .docx is a zip and a PDF deflates its streams.

    What a screenshot shows can't be read this way, so look at every image before committing it.
    """
    suffix = Path(path).suffix.lower()
    if suffix == ".png":
        return png_metadata(blob)
    parts = [blob.decode("utf-8", "replace")]
    if is_archive(path, blob):
        parts += archive_text(blob)[0]
    elif suffix == ".pdf":
        for stream in re.findall(rb"stream\r?\n(.*?)\r?\nendstream", blob, re.S):
            try:
                parts.append(zlib.decompress(stream).decode("latin-1"))
            except zlib.error:
                pass
        parts.append(pdf_metadata(blob))
    return "\n".join(parts)


def scan_blob(path: str, blob: bytes, denylist: list[re.Pattern[str]]) -> list[str]:
    found = []
    if FORBIDDEN_PATH.search(path):
        found.append("private path")
    suffix = Path(path).suffix.lower()
    # By content as well as by name, so a database or an archive under some other extension doesn't pass as text.
    binary = suffix in BINARY_SUFFIXES or looks_binary(blob) or blob.startswith(b"PK\x03\x04")
    if binary and not BINARY_ALLOWED.search(path):
        found.append(f"binary file outside {BINARY_PLACES}")
    elif binary and suffix not in BINARY_KINDS:
        found.append(f"binary file of a kind this doesn't read ({suffix or 'no extension'}): only .docx, .pdf and .png may go there")
    if is_archive(path, blob):
        found += archive_text(blob)[1]
    text = readable_text(path, blob)
    if suffix == ".pdf":
        pages = pdf_text(blob)
        if pages is None:
            found.append(UNREADABLE_PDF)
        else:
            # Once as laid out, and once on one line, so a name broken across lines is still found.
            text += "\n" + pages + "\n" + re.sub(r"\s+", " ", pages)
    # This file and its tests name these patterns in order to catch them.
    if path not in ("tools/check_public.py", "tools/tests/test_check_public.py"):
        found += builtin_findings(text)
        found += [f"{finding}, in the file's path" for finding in builtin_findings(path)]
    found += denylist_findings(text, denylist)
    # A folder named after an employer publishes the name as surely as a file that mentions it.
    found += [f"{finding}, in the file's path" for finding in denylist_findings(path, denylist)]
    return found


def ref_findings(names: list[str], denylist: list[re.Pattern[str]]) -> list[str]:
    """Branch and tag names are published with a push, like everything else."""
    text = "\n".join(names)
    return [f"branch or tag name: {finding}" for finding in builtin_findings(text) + denylist_findings(text, denylist)]


def _git(*args: str, data: bytes | None = None) -> bytes:
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, check=True, input=data).stdout


GITLINK = "160000"
SUBMODULE = "submodule, whose files are in another repository this doesn't read, so nothing vouches for them"
# What a tree entry's mode says it is, as git reads it: the file-type bits alone.
TYPE_BITS, TREE_BITS, GITLINK_BITS = 0o170000, 0o040000, 0o160000

ObjectReader = Callable[[str], tuple[str, bytes]]
# Blobs go to the scanning processes in batches of about this many bytes. Below PARALLEL_BYTES in all, starting the
# processes costs more than it saves, so one process reads everything.
BATCH_BYTES = 512 * 1024
PARALLEL_BYTES = 4 * 1024 * 1024


@contextlib.contextmanager
def object_reader() -> Iterator[ObjectReader]:
    """Reads objects, each as its type and its bytes, through one `git cat-file --batch` for the whole scan.

    Starting git once per object costs a fifth of a second on Windows, which made a few thousand objects take minutes.
    An object git can't read stops the check rather than passing unread.
    """
    with subprocess.Popen(["git", "-C", str(REPO), "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
        requests, replies = process.stdin, process.stdout
        assert requests is not None and replies is not None

        def read(object_id: str) -> tuple[str, bytes]:
            requests.write(object_id.encode("ascii") + b"\n")
            requests.flush()
            header = replies.readline().split()
            # "<id> missing" or "<id> ambiguous" instead of "<id> <type> <size>".
            if len(header) != 3:
                raise RuntimeError(f"git can't read object {object_id}, so nothing vouches for it")
            size = int(header[2])
            data = replies.read(size + 1)
            if len(data) != size + 1:
                raise RuntimeError(f"git stopped partway through object {object_id}, so nothing vouches for it")
            return header[1].decode("ascii"), data[:size]

        try:
            yield read
        finally:
            requests.close()


def tree_items(data: bytes, id_size: int) -> Iterator[tuple[int, bytes, str]]:
    """A tree object's entries as git stores them, each `<octal mode> <name>\\0<raw id>`, as mode, name and hex id."""
    position = 0
    while position < len(data):
        space = data.index(b" ", position)
        end = data.index(b"\0", space)
        yield int(data[position:space], 8), data[space + 1:end], data[end + 1:end + 1 + id_size].hex()
        position = end + 1 + id_size


class History(NamedTuple):
    blobs: dict[str, set[str]]  # each blob id, to every path it has had
    gitlinks: set[str]  # the path of each submodule
    tags: list[str]  # each annotated tag's text: its tagger's name and address, and its message


def history(read: ObjectReader) -> History:
    """Everything ever committed, plus what's staged: every blob with every path it has had, submodules, and tag text.

    Every path, because the same content can sit at an allowed path in one commit and a private one in another.
    `git rev-list --all --objects` names everything the refs reach, but each object only once, so every commit's tree
    is read here as `git ls-tree -r` would list it, with each tree read once for each place it sits. Anything else the
    refs reach is read too: annotated tags, and a tree or blob a tag points at directly.
    A submodule is a commit id, not a blob, so its path goes into `gitlinks` instead.
    """
    blobs: dict[str, set[str]] = {}
    gitlinks: set[str] = set()
    tags: list[str] = []
    entries: dict[str, list[tuple[int, bytes, str]]] = {}
    walked: set[tuple[str, bytes]] = set()

    def walk(root: str) -> None:
        pending = [(root, b"")]
        while pending:
            tree_id, prefix = pending.pop()
            if (tree_id, prefix) in walked:
                continue
            walked.add((tree_id, prefix))
            if tree_id not in entries:
                kind, data = read(tree_id)
                if kind != "tree":
                    raise RuntimeError(f"{tree_id} should be a tree and is a {kind}")
                entries[tree_id] = list(tree_items(data, len(tree_id) // 2))
            for mode, name, object_id in entries[tree_id]:
                path = prefix + name
                if mode & TYPE_BITS == TREE_BITS:
                    pending.append((object_id, path + b"/"))
                elif mode & TYPE_BITS == GITLINK_BITS:
                    gitlinks.add(path.decode("utf-8", "replace"))
                else:
                    blobs.setdefault(object_id, set()).add(path.decode("utf-8", "replace"))

    # A tag can point straight at a blob, which has no path, and rev-list names such a blob before the trees it may
    # also sit in. So it's held until every tree has been read, and named by its id only if no tree holds it.
    pathless: list[str] = []
    for object_id in _git("rev-list", "--all", "--objects", "--no-object-names").decode("ascii").split():
        if object_id in blobs or object_id in entries:
            continue
        kind, data = read(object_id)
        if kind == "commit":
            first = data.split(b"\n", 1)[0].decode("ascii")
            if not first.startswith("tree "):
                raise RuntimeError(f"commit {object_id} names no tree")
            walk(first.removeprefix("tree "))
        elif kind == "tree":
            walk(object_id)
        elif kind == "tag":
            tags.append(data.decode("utf-8", "replace"))
        elif kind == "blob":
            pathless.append(object_id)
        else:
            raise RuntimeError(f"{object_id} is a {kind}, which this doesn't know how to read")
    for object_id in pathless:
        if object_id not in blobs:
            blobs[object_id] = {f"blob {object_id}, which a ref points at outside any tree"}
    for line in _git("ls-files", "-s", "-z").decode("utf-8", "replace").split("\0"):
        if line:
            meta, path = line.split("\t", 1)
            mode, object_id = meta.split()[:2]
            if mode == GITLINK:
                gitlinks.add(path)
            else:
                blobs.setdefault(object_id, set()).add(path)
    return History(blobs, gitlinks, tags)


Batch = list[tuple[str, bytes, list[str]]]  # blobs, each with its id and every path it's to be read at
Finding = tuple[str, str, str]  # the blob's id, the path it was read at, and what was found


def scan_batch(batch: Batch, denylist: list[re.Pattern[str]]) -> set[Finding]:
    return {(blob_id, path, finding) for blob_id, blob, paths in batch for path in paths
            for finding in scan_blob(path, blob, denylist)}


def blob_batches(read: ObjectReader, blobs: dict[str, set[str]]) -> list[Batch]:
    """Every blob's bytes, in batches of about BATCH_BYTES, largest first so no process is left with a big one at the end."""
    batches: list[Batch] = [[]]
    size = 0
    for blob_id, paths in blobs.items():
        kind, blob = read(blob_id)
        if kind != "blob":
            raise RuntimeError(f"{blob_id}, at {sorted(paths)[0]}, should be a blob and is a {kind}")
        if size >= BATCH_BYTES:
            batches.append([])
            size = 0
        batches[-1].append((blob_id, blob, sorted(paths)))
        size += len(blob)
    return sorted(batches, key=lambda batch: -sum(len(blob) for _, blob, _ in batch))


def scan_blobs(batches: list[Batch], denylist: list[re.Pattern[str]]) -> set[Finding]:
    """Findings for every blob at every path it has had.

    A history yields tens of megabytes of text, and the patterns read all of it, so the batches are shared among one
    process per core. Each blob is read the same way in any process, so the findings are the same either way.
    """
    found: set[Finding] = set()
    workers = min(os.cpu_count() or 1, len(batches))
    if workers < 2 or sum(len(blob) for batch in batches for _, blob, _ in batch) < PARALLEL_BYTES:
        for batch in batches:
            found |= scan_batch(batch, denylist)
        return found
    with concurrent.futures.ProcessPoolExecutor(workers) as pool:
        for result in pool.map(scan_batch, batches, itertools.repeat(denylist)):
            found |= result
    return found


def cache_key(denylist: list[re.Pattern[str]]) -> str:
    """Everything a file's verdict depends on besides its contents and its path: the rules in this file, the denylist's
    terms, the Python that runs them, whose regular expressions, zip reader and Unicode tables do part of the work, and
    the reader of a PDF's pages. A file's contents can't change under its blob id, since the id is a hash of them."""
    rules = [hashlib.sha256(SOURCE.read_bytes()).hexdigest(), [[p.pattern, p.flags] for p in denylist], sys.version, pdf_reader()]
    return hashlib.sha256(json.dumps(rules).encode("utf-8")).hexdigest()


def cache_file() -> Path:
    """The clone's git folder, which every worktree of it shares, holds what passed. `REPO /` keeps an absolute path."""
    return REPO / _git("rev-parse", "--git-common-dir").decode("utf-8").strip() / CACHE_NAME


def load_cache(file: Path, key: str) -> dict[str, set[str]]:
    """Each blob, to the paths an earlier run found it clean at, under these same rules.

    A cache that can't be read, holds anything but what `save_cache` writes, or was written under other rules vouches
    for nothing.
    """
    try:
        data = json.loads(file.read_bytes())
    except (OSError, ValueError, RecursionError):
        return {}
    clean = data.get("clean") if isinstance(data, dict) and data.get("key") == key else None
    if not isinstance(clean, dict) or not all(
            isinstance(paths, list) and all(isinstance(path, str) for path in paths) for paths in clean.values()):
        return {}
    return {blob_id: set(paths) for blob_id, paths in clean.items()}


def save_cache(file: Path, key: str, clean: dict[str, list[str]]) -> None:
    """Written whole beside the cache and then put in its place, so a run reads the old cache or the new one, never part
    of one. A cache that can't be saved costs the next run time, and nothing else."""
    text = json.dumps({"key": key, "clean": clean}, separators=(",", ":"))
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=file.parent, prefix=f"{file.name}.", suffix=".tmp",
                                         delete=False) as out:
            temporary = Path(out.name)
            out.write(text)
        os.replace(temporary, file)
    except OSError as err:
        print(f"The files that passed couldn't be remembered for next time, so the next run reads them again: {err}",
              file=sys.stderr)
        if temporary is not None:
            with contextlib.suppress(OSError):
                temporary.unlink()


class Scan(NamedTuple):
    problems: list[str]
    files: int  # each version of each file at each path it has had: every pair of a blob and a path
    remembered: int  # of those, the ones an earlier run found clean under the same rules, so not read again


def scan_repository(denylist: list[re.Pattern[str]], cache: bool = False) -> Scan:
    """Everything a push publishes. With `cache`, a blob at a path that passed these same rules before isn't read again,
    and every one that passes now is remembered, but never one with a finding."""
    key = cache_key(denylist) if cache else ""
    store = cache_file() if cache else None
    known = load_cache(store, key) if store else {}
    with object_reader() as read:
        published = history(read)
        unread = {blob_id: paths - known.get(blob_id, set()) for blob_id, paths in published.blobs.items()}
        batches = blob_batches(read, {blob_id: paths for blob_id, paths in unread.items() if paths})
    found = scan_blobs(batches, denylist)
    if store:
        dirty = {(blob_id, path) for blob_id, path, _ in found}
        clean = {blob_id: sorted(path for path in paths if (blob_id, path) not in dirty)
                 for blob_id, paths in published.blobs.items()}
        save_cache(store, key, {blob_id: paths for blob_id, paths in clean.items() if paths})
    problems = sorted({f"{path}: {finding}" for _, path, finding in found} | {f"{path}: {SUBMODULE}" for path in published.gitlinks})
    # Commit messages, identities and the names of branches and tags are published too, and so are annotated tags.
    # All of them, even when HEAD is a branch with no commits yet. They're a small part of the reading, so they're never
    # remembered.
    log = _git("log", "--all", "--format=%h %an <%ae> %cn <%ce>%n%B").decode("utf-8", "replace")
    problems += [f"commit log: {finding}" for finding in builtin_findings(log) + denylist_findings(log, denylist)]
    for text in published.tags:
        name = re.search(r"^tag (.*)$", text, re.M)
        problems += [f"tag {name.group(1) if name else '?'}: {finding}"
                     for finding in builtin_findings(text) + denylist_findings(text, denylist)]
    refs = _git("for-each-ref", "--format=%(refname)").decode("utf-8", "replace").split()
    problems += ref_findings(refs, denylist)
    files = sum(len(paths) for paths in published.blobs.values())
    return Scan(problems, files, files - sum(len(paths) for paths in unread.values()))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--denylist", type=Path, help="your private list of terms that must never be published")
    parser.add_argument("--no-cache", action="store_true",
                        help="read every file again, even those that passed these same checks before, and remember nothing")
    args = parser.parse_args()

    denylist = load_denylist(args.denylist) if args.denylist else []
    scan = scan_repository(denylist, cache=not args.no_cache)
    for problem in scan.problems:
        print(problem)
    scope = f"built-in checks and {len(denylist)} denylist terms" if denylist else "built-in checks only"
    if scan.problems:
        print()
    if scan.remembered:
        print(f"Read {scan.files - scan.remembered:,} of {scan.files:,} file versions. The rest passed these same checks "
              "before, and --no-cache reads them too.")
    if scan.problems:
        print(f"BLOCKED: {len(scan.problems)} problem(s) found ({scope}).")
        return 1
    print(f"Clean: every commit and the staged files pass ({scope}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
