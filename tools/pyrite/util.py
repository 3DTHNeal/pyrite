"""Small helpers that many modules need and none owns."""
import errno
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
import time
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

# How many postings a cache of what was read from each one's text keeps. More than any workspace holds: a page reads them
# all in the same order each time, so a cache one short of them all would have dropped each just before it's asked (#791).
PER_POSTING = 20000
# A file as it was last seen, as a cache's key: its path, when it last changed and its size.
FileStamp = tuple[str, float, int]


def version(value: Any) -> str:
    """A short fingerprint of what a page was shown, so a save based on something since changed can be refused. Text is
    fingerprinted as it is; anything else as JSON with its keys in order, so the same content always matches."""
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


# A start noted more than this many minutes ahead was noted while the clock was wrong. Less is two clocks a little apart.
AHEAD_MINUTES = 5


def time_is_up(started: str, minutes: float) -> bool:
    """Whether a run that started then is over, for one that no process says is still there: longer ago than `minutes`, or so
    far ahead that it would otherwise count as going until that day came (#906)."""
    return not -AHEAD_MINUTES <= (datetime.now(UTC) - datetime.fromisoformat(started)).total_seconds() / 60 <= minutes


def slept() -> float:
    """The seconds this computer has been asleep since it was started, for every process alike, or 0 where it can't say. Each
    system keeps two clocks that nobody sets, one of which stops while it sleeps."""
    try:
        if sys.platform == "win32":
            import ctypes

            kernel32, awake = ctypes.windll.kernel32, ctypes.c_ulonglong()
            kernel32.GetTickCount64.restype = ctypes.c_ulonglong
            if not kernel32.QueryUnbiasedInterruptTime(ctypes.byref(awake)):  # In tenths of a microsecond.
                return 0.0
            return max(0.0, kernel32.GetTickCount64() / 1000 - awake.value / 10_000_000)
        if sys.platform == "darwin":
            return max(0.0, time.clock_gettime(time.CLOCK_MONOTONIC) - time.clock_gettime(time.CLOCK_UPTIME_RAW))
        return max(0.0, time.clock_gettime(time.CLOCK_BOOTTIME) - time.clock_gettime(time.CLOCK_MONOTONIC))
    except (AttributeError, OSError):
        return 0.0


def plural(count: int, one: str, many: str = "") -> str:
    """'1 source', '2 sources', or with `many`, '2 companies'."""
    return f"{count} {one if count == 1 else many or one + 's'}"


LEGAL_SUFFIXES = {"inc", "incorporated", "corp", "corporation", "llc", "ltd", "co", "company"}
# The ones that are words too, as in "Co-Star Group" and "The Company Store".
_WORDS_TOO = {"co", "company"}
# The countries an employer names its own branch by, "Contoso Co. Canada", before which those are still a suffix.
_BRANCHES = {"usa", "us", "uk", "canada", "mexico", "brazil", "ireland", "germany", "france", "italy", "spain", "netherlands", "poland", "india",
             "china", "japan", "singapore", "australia"}
_SPACED_DASH = re.compile("\\s[-\u2010-\u2015\u2212]+\\s")
# A run of these that leads a word or joins two, and so isn't part of a name, as it is in "C++".
_LOOSE_SIGNS = re.compile(r"(?<!\S)[+#]+|(?<![+#])[+#]++(?=\S)")


@lru_cache(maxsize=20000)
def company_key(name: str | None) -> str:
    """An employer's name without its legal suffix, case, accents or punctuation, so "Acme, Inc." and "ACME" are one
    employer, and so are "Nestlé" and "Nestle". Letters of every script count, or "北京科技 Group" and "上海集团 Group"
    would both be "group", and so do the signs of "C++" and "C#". "Co" and "Company" are a suffix only at the end of the
    name, or of what a comma, a bracket or a spaced dash sets apart, or before a country that ends it, as in "Acme Co.
    Canada", and the others anywhere but first, as in "Acme Inc. USA". Empty only for a name with no letters or digits.

    What you say about a company is stored under this (companies.py), so changing it needs a migration."""
    # The accents of European scripts come off. Other scripts' marks, such as the one that makes カ into ガ, are letters'
    # own, so they're put back together and kept.
    bare = re.sub("[\u0300-\u036f]", "", unicodedata.normalize("NFKD", (name or "").casefold()))
    letters = "".join(c if c.isalnum() or c in "+#" or unicodedata.category(c).startswith("M") else "\n" if c in ",;:|/()[]" else " "
                      for c in _SPACED_DASH.sub(", ", unicodedata.normalize("NFKC", bare)))
    parts = [part.split() for part in _LOOSE_SIGNS.sub(" ", letters).split("\n")]
    words = [word for part in parts for word in part]
    if LEGAL_SUFFIXES.issuperset(words):
        return " ".join(words)
    kept: list[str] = []
    for part in parts:
        end = len(part)
        while end and part[end - 1] in LEGAL_SUFFIXES:
            end -= 1
        if end > 2 and part[end - 1] in _BRANCHES and part[end - 2] in _WORDS_TOO:
            end -= 2
        for at, word in enumerate(part):
            if not kept or word not in LEGAL_SUFFIXES:
                kept.append(word)
            elif at < end and word in _WORDS_TOO:
                kept.append("company")
    return " ".join(kept)


def employer_key(name: str | None) -> str:
    """What two spellings of one employer's name share: company_key, or for a name with no letters or digits, the name."""
    return company_key(name) or " ".join((name or "").split()).casefold()


def dedupe_key(title: str, description: str) -> str:
    """A posting's fingerprint, from its title and how its text starts, which often appears once per city. Its employer's name
    isn't in it, since one employer's is spelled several ways, so whatever finds two alike compares the employers too
    (discover._exact_twin). Stored with each job, so changing it needs a migration."""
    norm = re.sub(r"\W+", " ", f"{title}|{description[:600]}").lower()
    return hashlib.sha1(norm.encode(), usedforsecurity=False).hexdigest()


# What starts a formula in a spreadsheet, the full-width forms some versions of Excel read the same way included.
_FORMULA = tuple("=+-@＝＋－＠")


_SENTENCE_BREAK = re.compile(r"[.!?](?=[\s\"”’')]|$)|\n")


def sentence_at(text: str, start: int, end: int, most: int = 160) -> str:
    """The sentence of `text` around the words from `start` to `end`, to quote: on one line, and cut with "…" where it runs
    on for more than `most` characters either side of them. No more of the text than that is read."""
    low, high = max(0, start - most), min(len(text), end + most)
    opened = [found.end() for found in _SENTENCE_BREAK.finditer(text, low, start)]
    closed = _SENTENCE_BREAK.search(text, max(start, end - 1), high)
    said = " ".join(text[opened[-1] if opened else low:closed.end() if closed else high].split()).lstrip("\"”’')•*- ")
    if low and not opened:
        said = "…" + said.partition(" ")[2]
    if high < len(text) and not closed:
        said = said.rpartition(" ")[0].rstrip(" ,;:") + "…"
    return said


def sheet_cell(value: Any) -> str:
    """A cell a spreadsheet won't run as a formula. An employer's or a page's text can start with =, +, - or @. Where a
    comma is the decimal point, Excel splits a CSV file at semicolons instead, and a line break ends its row there, so
    what follows either is held to the same (#699)."""
    text = str(value or "")
    first, *rest = re.split(r"([;\r\n])", text)
    if text[:1] in ("\t", "\r", "\n") or text.lstrip().startswith(_FORMULA):
        first = f"'{first}"
    # A quote is passed over, since one that starts a cell is read as quoting it.
    return first + "".join(f"'{part}" if part.replace('"', "").lstrip().startswith(_FORMULA) else part for part in rest)


class Busy(PermissionError):
    """The file couldn't be replaced because something else has it open, as Windows refuses while a reader has it."""


def read_edited(path: Path) -> str:
    """The text of a file you edit, with its own line endings, so a save doesn't rewrite every line. A byte-order mark,
    which Windows PowerShell 5.1 writes, is skipped, since TOML can't read one. Each line is ended once: a program that
    reads \\r\\n and writes it back as text on Windows leaves \\r\\r\\n, which every editor shows as an ordinary line and
    TOML refuses. The stray \\r reads as part of that line's end, and goes with the next save."""
    with open(path, encoding="utf-8-sig", newline="") as handle:
        text = handle.read()
    return re.sub(r"\r+\n|\r", lambda end: "\r\n" if "\n" in end.group() else "\n", text) if "\r" in text else text


def _mode_for(path: Path) -> int:
    """The permissions a rewritten file keeps, or for a new one what an ordinary write would give it."""
    try:
        return stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        umask = os.umask(0)
        os.umask(umask)
        return 0o666 & ~umask


def replace(new: Path | str, path: Path) -> None:
    """Move a file over another in one step. Windows refuses while something is reading the one there, which mostly lasts
    a moment, so it's tried for a second before Busy is raised."""
    for attempt in range(10):
        try:
            os.replace(new, path)
            return
        except PermissionError as err:
            if attempt == 9:
                raise Busy(*err.args) from err
            time.sleep(0.1)


def flush_file(path: Path) -> None:
    """See a file onto the disk before anything counts on it: after a power cut, some systems keep a file's new name with
    nothing in it, or none of what was just written."""
    with open(path, "r+b") as file:
        os.fsync(file.fileno())


def flush_folder(folder: Path) -> None:
    """The same for the names in a folder, where the system allows. Windows has no such call, and sees to it itself."""
    try:
        handle = os.open(folder, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(handle)
    except OSError:
        pass
    finally:
        os.close(handle)


def write_atomic(path: Path, text: str) -> None:
    """Write a whole text file or nothing, as write_bytes_atomic does."""
    write_bytes_atomic(path, text.encode("utf-8"))


def _beside(path: Path, data: bytes) -> Path:
    """A temporary file of its own beside `path`, on the disk whole, with the permissions the file there has."""
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.chmod(temporary, _mode_for(path))
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    return Path(temporary)


def write_bytes_atomic(path: Path, data: bytes) -> None:
    """Write a whole file or nothing: to a temporary file of its own beside it, flushed to the disk, then moved over it in
    one step, so a power cut leaves the one or the other too (#824). A reader never sees half a file, and two writers at
    once never share a temporary name, so one never moves the other's. The move is replace()'s, which raises Busy when
    something keeps the file open. The file keeps its permissions; a new one gets what an ordinary write would give it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = _beside(path, data)
    try:
        replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    flush_folder(path.parent)


# What a write says on a full disk, or once this account has used up its share of one.
DISK_FULL = {errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)}


@contextmanager
def written_together(files: dict[Path, bytes]) -> Iterator[None]:
    """Write these files in this order, all of them or none, around what records it: when one can't be written, or what's inside
    this fails, those already changed go back to what they held. Each is on the disk beside its place before the first one
    changes, with a copy of what's there now, so a full disk stops this early and putting back needs no room. Raises OSError,
    which names the file."""
    new, old, moved = {}, {}, []
    try:
        for path, data in files.items():
            try:
                new[path] = _beside(path, data)
                if path.exists():
                    old[path] = _beside(path, path.read_bytes())
            except OSError as err:
                err.filename, err.filename2 = str(path), None
                raise
        for path in files:
            try:
                replace(new[path], path)
            except OSError as err:
                err.filename, err.filename2 = str(path), None
                raise
            moved.append(path)
        for folder in {path.parent for path in files}:
            flush_folder(folder)
        yield
    except BaseException:
        for path in reversed(moved):
            with suppress(OSError):
                if path in old:
                    replace(old[path], path)
                else:
                    path.unlink()
        raise
    finally:
        for temporary in (*new.values(), *old.values()):
            with suppress(OSError):
                temporary.unlink(missing_ok=True)


_METRO_SUFFIX = re.compile(r"\s+(msa|micro\s?sa|metropolitan statistical area|\(metropolitan statistical area\))$")


def plain_metro_name(name: str) -> str:
    """A metro area's name as the BLS, BEA and Census lists can all be matched on: lower case, single-spaced, and
    without the 'MSA' or 'Metropolitan Statistical Area' each list writes after it in its own way."""
    return _METRO_SUFFIX.sub("", " ".join(name.lower().split()))


def clock(at: datetime) -> str:
    """"7:00 AM", for a time on this computer's clock."""
    return at.strftime("%I:%M %p").lstrip("0")


def day(at: datetime) -> str:
    """"Tue Dec 22". strftime has no day of the month without its zero that works on every system."""
    return f"{at:%a %b} {at.day}"
