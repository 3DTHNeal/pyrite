"""Small helpers that many modules need and none owns."""
import hashlib
import json
import os
import re
import stat
import tempfile
import time
from datetime import datetime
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


def plural(count: int, one: str, many: str = "") -> str:
    """'1 source', '2 sources', or with `many`, '2 companies'."""
    return f"{count} {one if count == 1 else many or one + 's'}"


# What starts a formula in a spreadsheet, the full-width forms some versions of Excel read the same way included.
_FORMULA = tuple("=+-@＝＋－＠")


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


def write_bytes_atomic(path: Path, data: bytes) -> None:
    """Write a whole file or nothing: to a temporary file of its own beside it, flushed to the disk, then moved over it in
    one step, so a power cut leaves the one or the other too (#824). A reader never sees half a file, and two writers at
    once never share a temporary name, so one never moves the other's. The move is replace()'s, which raises Busy when
    something keeps the file open. The file keeps its permissions; a new one gets what an ordinary write would give it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.chmod(temporary, _mode_for(path))
        replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    flush_folder(path.parent)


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
