"""The workspace in use, and copies of the one file in it that can't be regenerated.

data/pyrite.db is everything Pyrite tracks: each job, what happened to it, and the record of what passed the fact
check. The profile files can be written again and the documents built again, but the database can't. So the Profile
tab's Workspace and backup section shows where it is and how it's kept, and can copy it into data/backups.
"""
import json
import os
import re
import shutil
import sqlite3
from contextlib import closing, suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from . import store, util
from .workspace import _git

FOLDER = Path("data") / "backups"
# Copies kept in data/backups. Older ones are deleted as new ones are made. The pan's daily copies, and those Pyrite
# makes itself before a change it can't undo otherwise, such as a Put back or a pan's rescore, are each counted apart,
# so they never push out a copy you made.
KEEP = 10
KEEP_DAILY = 7
KEEP_AUTO = 10
# A copy older than this many days counts as no recent backup.
FRESH_DAYS = 14
# A copy is named for when it was made, in UTC, with a Z to say so. One from before has no Z and is in local time, which
# reads hours off once the computer has changed time zone (#799). Both sit in one folder, so they're told apart and sorted
# by made_at(), never by the text.
NAME = re.compile(r"pyrite-(?P<at>\d{8}-\d{6}-\d{6})(?P<utc>Z?)(?:-(?P<kind>daily|auto))?\.db")
STAMP = "%Y%m%d-%H%M%S-%f"
# A copy dated later than now, give or take a tick of the clock, was made while the clock or the time zone was another. It
# says nothing of how recent it is, so it counts as older than all the rest.
TICK = timedelta(seconds=2)
# How far ahead a copy is dated before it's said to be. A name in local time can be most of a day ahead after a long move.
AHEAD = timedelta(days=1)
# A copy is written as <name>.partial and renamed once it's whole. One older than this was left by a copy that was
# stopped partway, such as by the computer shutting down, and is cleared by the next.
PARTIAL_HOURS = 1
# How long Put back waits on a write that holds the database before it says to try again.
WAIT = 30
# Why the pan's latest daily copy failed, kept until a copy is made, since a pan never fails for it. Beside the
# database rather than among the copies.
DAILY_FAILED = Path("data") / "daily-backup-failed.txt"
# The warnings you allowed (allowed.py), each for a job by its number.
ALLOWED = Path("data") / "allowed-findings.json"


def _folder(root: Path) -> Path:
    return root / FOLDER


def made_at(name: str) -> datetime | None:
    """When a copy was made, by its name, or None for a name that isn't a copy's."""
    if match := NAME.fullmatch(name):
        with suppress(ValueError, OverflowError, OSError):  # Not a date, or one this system can't place.
            at = datetime.strptime(match["at"], STAMP)
            return (at.replace(tzinfo=UTC) if match["utc"] else at).astimezone()
    return None


def _is_past(at: datetime, now: datetime | None) -> bool:
    return at <= (now or datetime.now(UTC)) + TICK


def newest_first(found: list[dict[str, Any]], now: datetime | None = None) -> list[dict[str, Any]]:
    """Copies, as copies() gives them, in order, with any dated ahead of now after the rest."""
    def when(copy: dict[str, Any]) -> tuple[bool, datetime]:
        at = datetime.fromisoformat(copy["at"])
        return _is_past(at, now), at
    return sorted(found, key=when, reverse=True)


def copies(root: Path, now: datetime | None = None) -> list[dict[str, Any]]:
    """The copies in data/backups, newest first, each as {"name", "at", "bytes"}."""
    return copies_in(_folder(root), now)


def copies_in(folder: Path, now: datetime | None = None) -> list[dict[str, Any]]:
    """The copies in a folder of them, as copies() gives them."""
    if not folder.is_dir():
        return []
    found = []
    for path in folder.iterdir():
        at = made_at(path.name)
        if at and path.is_file():
            kind = _kind(path.name)
            found.append({"name": path.name, "at": at.isoformat(), "bytes": path.stat().st_size,
                          "daily": kind == "daily", "auto": kind == "auto"})
    return newest_first(found, now)


def _kind(name: str) -> str:
    """Who made a copy, by its name: "" for you, "daily" for the pan's daily one, "auto" for Pyrite before a change."""
    match = NAME.fullmatch(name)
    return (match["kind"] or "") if match else ""


def latest(root: Path, now: datetime | None = None) -> datetime | None:
    """When the newest copy in data/backups was made, or None if there isn't one. One dated ahead of now doesn't count.
    Reads names only."""
    folder = _folder(root)
    made = [at for path in folder.iterdir() if (at := made_at(path.name))] if folder.is_dir() else []
    return max((at for at in made if _is_past(at, now)), default=None)


def dated_ahead(root: Path, now: datetime | None = None) -> dict[str, Any] | None:
    """The copy in data/backups dated furthest ahead of now, or None."""
    return next((copy for copy in copies(root, now) if not _is_past(datetime.fromisoformat(copy["at"]), now)), None)


def is_fresh(root: Path, now: datetime | None = None) -> bool:
    made = latest(root, now)
    return made is not None and (now or datetime.now(UTC)) - made < timedelta(days=FRESH_DAYS)


def _problem(conn: sqlite3.Connection) -> str:
    """What SQLite's quick check finds wrong with a database, or "" if it's whole."""
    try:
        found = conn.execute("PRAGMA quick_check").fetchone()[0]
    except sqlite3.DatabaseError as err:
        return str(err)
    return "" if found == "ok" else str(found)


def clear_unfinished(folder: Path) -> None:
    """Delete what copies stopped partway left behind, once they're too old to be one still being made."""
    cutoff = datetime.now().timestamp() - PARTIAL_HOURS * 3600
    for path in folder.glob("pyrite-*.partial*"):
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
        except OSError:
            pass  # Gone already, or in use: the next copy tries again.


# Where two copies of one database differ with nothing in it changed: the journal mode, and the counts SQLite moves when
# it writes a file or copies over one.
_HEADER = 100
_NOT_CONTENT = ((18, 20), (24, 28), (40, 44), (92, 100))


def _same(one: Path, other: Path) -> bool:
    """Whether two copies hold the same database, page for page."""
    if one.stat().st_size != other.stat().st_size:
        return False
    with open(one, "rb") as first, open(other, "rb") as second:
        heads = [bytearray(file.read(_HEADER)) for file in (first, second)]
        for head in heads:
            for start, end in _NOT_CONTENT:
                head[start:end] = bytes(end - start)
        if heads[0] != heads[1]:
            return False
        while piece := first.read(1 << 20):
            if piece != second.read(1 << 20):
                return False
    return True


def _held(path: Path) -> set[str] | None:
    """What a copy has of what can't be made again: any "jobs", and any you "sent". None for one that can't be read."""
    try:
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro&immutable=1", uri=True)) as conn:
            return {what for what, where in (("jobs", ""), ("sent", "WHERE applied_at IS NOT NULL"))
                    if conn.execute(f"SELECT 1 FROM jobs {where} LIMIT 1").fetchone()}
    except (sqlite3.Error, OSError):
        return None


def given_way(folder: Path, names: list[str], most: int) -> list[str]:
    """Which of a folder's copies, by name and newest first, go now that there are more than `most`. Never one with jobs, or
    with any you sent, for a newest that has none, as after a database was lost and started over (#753)."""
    old = names[most:]
    if not old or (new := _held(folder / names[0])) == {"jobs", "sent"}:
        return old
    return [name for name in old if (held := _held(folder / name)) is not None and held <= (new or set())]


def make(root: Path, kind: str = "", spare: str = "", updating: bool = False) -> dict[str, Any]:
    """Copy data/pyrite.db into data/backups, and delete the copies of the same kind beyond the newest it keeps: KEEP of
    yours, KEEP_DAILY of the pan's daily ones ("daily"), KEEP_AUTO of those Pyrite makes before a change ("auto").
    `spare` names a copy that's never deleted, such as the one being put back. Returns the new copy.

    `updating` is for the copy before an update changes the database, which any connection can ask for: when a copy that's
    there already is the same, as after a Put back or a change that failed, that one is returned and no other is made, and
    none is ever deleted for it.

    SQLite's own backup copies the database as it stands at one moment, even while a run is writing to it, which
    copying the file wouldn't: a copy taken halfway through a write can't be opened. The copy is written under a
    temporary name and renamed when it's whole, so a failure never leaves a broken copy among the good ones. A copy
    that fails SQLite's quick check is refused before it replaces or deletes anything: a damaged database copied
    each day would push out every good copy of it."""
    if root.resolve() == store.EXAMPLE_ROOT:
        raise ValueError("This is the demo, so there's nothing of yours to back up.")
    database = root / "data" / "pyrite.db"
    if gone := store.lost(database):
        raise ValueError(gone)
    if not database.is_file():
        raise ValueError("There's no data/pyrite.db yet, so there's nothing to back up.")
    folder = _folder(root)
    folder.mkdir(parents=True, exist_ok=True)
    clear_unfinished(folder)
    now = datetime.now(UTC)
    suffix = f"-{kind}" if kind else ""
    while (target := folder / f"pyrite-{now.strftime(STAMP)}Z{suffix}.db").exists():
        now += timedelta(microseconds=1)
    partial = target.with_name(target.name + ".partial")
    try:
        with closing(sqlite3.connect(database, timeout=30)) as source, closing(sqlite3.connect(partial)) as copy:
            source.backup(copy)
            # A copy in its own journal mode, so reading it later leaves no -wal or -shm file beside it.
            copy.execute("PRAGMA journal_mode=DELETE")
            problem = _problem(copy)
        if problem:
            raise ValueError(f"data/pyrite.db is damaged, so no copy was made and none were deleted. SQLite's check says: "
                             f"{problem}. Put back a copy from before it was damaged.")
        if updating:
            for there in copies(root):
                if _same(partial, folder / there["name"]):
                    return there
        util.replace(partial, target)
        util.flush_folder(folder)
    except sqlite3.Error as err:
        raise ValueError(f"data/pyrite.db couldn't be copied: {err}. Nothing was changed.") from err
    finally:
        for extra in ("", "-journal"):  # SQLite leaves its own beside a copy that a full disk stopped.
            partial.with_name(partial.name + extra).unlink(missing_ok=True)
    (root / DAILY_FAILED).unlink(missing_ok=True)
    made = copies(root)
    if updating:
        return next(copy for copy in made if copy["name"] == target.name)
    keep = {"daily": KEEP_DAILY, "auto": KEEP_AUTO}.get(kind, KEEP)
    # The one just made is the newest whatever its date says, as where the clock is behind, so it never goes.
    others = [copy["name"] for copy in made if _kind(copy["name"]) == kind and copy["name"] not in (target.name, spare)]
    for old in given_way(folder, [target.name, *others], keep):
        for extra in ("", "-wal", "-shm"):
            (folder / (old + extra)).unlink(missing_ok=True)
    return next(copy for copy in made if copy["name"] == target.name)


# Made by the pan once a day, so a copy exists even if you never click. They're kept with the rest, newest first.
DAILY_HOURS = 20


def daily(root: Path, now: datetime | None = None) -> bool:
    """Make a copy if the newest is a day old or there's none, as the pan does. Whether one was made."""
    moment = (now or datetime.now()).astimezone()
    made = latest(root, moment)
    if made is not None and moment - made < timedelta(hours=DAILY_HOURS):
        return False
    try:
        make(root, "daily")
    except (OSError, ValueError, sqlite3.Error) as err:
        # One that's missing is said wherever it's opened, and this would outlast it: Put back makes no copy then.
        if root.resolve() != store.EXAMPLE_ROOT and not store.lost(root / "data" / "pyrite.db"):
            with suppress(OSError):
                (root / DAILY_FAILED).write_text(str(err), encoding="utf-8")
        raise
    return True


def daily_failed(root: Path) -> str:
    """Why the pan's latest daily copy failed, or "" if it didn't, or a copy has been made since."""
    try:
        return (root / DAILY_FAILED).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _busy(err: sqlite3.Error) -> bool:
    """Whether SQLite said the database is in use, rather than wrong: worth trying again, and never a reason to move it."""
    return store.busy(err)


def _is_pyrite_database(path: Path) -> bool:
    """Whether a file opens as SQLite, passes a quick check and has Pyrite's jobs table. A file that's busy raises
    sqlite3.OperationalError instead, since being in use says nothing about whether it's whole."""
    try:
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=WAIT)) as conn:
            found = conn.execute("PRAGMA quick_check").fetchone()[0]
            if found != "ok":
                return False
            return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'jobs'").fetchone() is not None
    except sqlite3.Error as err:
        if _busy(err):
            raise
        return False


# What SQLite keeps beside a database it has open. One left by another database would be read into the copy put back. The
# first is the one Windows refuses to move while anything has the database open.
BESIDE = ("-shm", "-wal", "-journal")


def _swap_in(database: Path, chosen: sqlite3.Connection) -> str:
    """Put the chosen copy where a database that won't open is, and say what that one is called now, with the files SQLite
    kept beside it (#824). Where one is missing, "": only what SQLite kept beside it is set aside (#753).

    The copy is written whole beside it first and takes its name in one step, once the damaged one is kept under a name of
    its own, so stopped anywhere, one of the two is in place. A step that fails puts back what was moved."""
    stamp = datetime.now().strftime(STAMP)
    fresh, aside = database.with_name(f"pyrite-{stamp}.db.partial"), database.with_name(f"pyrite-broken-{stamp}.db")
    moved: list[tuple[Path, Path]] = []
    there_is = database.is_file()
    clear_unfinished(database.parent)
    try:
        with closing(sqlite3.connect(fresh)) as target:
            chosen.backup(target)
            target.execute("PRAGMA journal_mode=DELETE")  # So all of it is in the one file that's moved.
        if there_is:
            _keep_too(database, aside)
        for extra in BESIDE:
            here, there = database.with_name(database.name + extra), aside.with_name(aside.name + extra)
            if here.exists():
                util.replace(here, there)
                moved.append((there, here))
        util.replace(fresh, database)
    except BaseException as err:
        if fresh.exists() or not database.exists():  # Otherwise the copy is in place, and only the stop came after.
            with suppress(OSError):
                for there, here in reversed(moved):
                    util.replace(there, here)
                aside.unlink(missing_ok=True)
        if isinstance(err, PermissionError):
            raise ValueError("data/pyrite.db is in use by another program, so nothing was put back. Close that program and "
                             "try again.") from err
        raise
    finally:
        for extra in ("", "-journal"):
            with suppress(OSError):
                fresh.with_name(fresh.name + extra).unlink(missing_ok=True)
    util.flush_folder(database.parent)
    return aside.name if there_is else ""


def _keep_too(database: Path, aside: Path) -> None:
    """The damaged database under a second name, on the disk before the first is given up. A copy, or where it can't be read
    through or there's no room for one, a second name for the same file."""
    try:
        shutil.copyfile(database, aside)
        util.flush_file(aside)
    except PermissionError:
        raise
    except OSError:
        aside.unlink(missing_ok=True)
        os.link(database, aside)


def _highest(root: Path) -> int:
    """The highest number any job here has or had, by the database as it is and the warnings you allowed, which outlast it.
    Of a database that's gone or damaged, whatever can still be read counts. One that's busy raises, as elsewhere."""
    asked = ("SELECT MAX(id) FROM jobs", f"SELECT CAST(value AS INTEGER) FROM meta WHERE key = '{store.REMOVED_HIGH}'")
    numbers: list[Any] = []
    for sql in asked:
        try:
            with closing(sqlite3.connect(f"{(root / 'data' / 'pyrite.db').resolve().as_uri()}?mode=ro", uri=True, timeout=WAIT)) as conn:
                numbers += [row[0] for row in conn.execute(sql)]
        except sqlite3.Error as err:
            if _busy(err):
                raise
    with suppress(OSError, ValueError):
        found = json.loads((root / ALLOWED).read_text(encoding="utf-8-sig"))
        rows = found.get("allowed") if isinstance(found, dict) else None
        numbers += [row.get("job") for row in (rows if isinstance(rows, list) else []) if isinstance(row, dict)]
    # Past 2**53 is no job's number, but a file or a page that's damaged, and the page couldn't hold it.
    return max((number for number in numbers if type(number) is int and 0 < number < 2 ** 53), default=0)


def _never_reused(chosen: sqlite3.Connection, highest: int) -> None:
    """Give the chosen copy, in memory, the highest number a job had, so the next job added gets one that's never been used:
    a warning you allowed, a calendar file or a link may still name the old one (#806)."""
    if highest <= (chosen.execute("SELECT MAX(id) FROM jobs").fetchone()[0] or 0):
        return
    chosen.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")  # As store.SCHEMA has it.
    had = chosen.execute("SELECT CAST(value AS INTEGER) FROM meta WHERE key = ?", (store.REMOVED_HIGH,)).fetchone()
    if not had or highest > (had[0] or 0):
        store.set_meta(chosen, store.REMOVED_HIGH, str(highest))
    chosen.commit()


def restore(root: Path, name: str) -> dict[str, Any]:
    """Put a copy from data/backups back as data/pyrite.db: {"restored": name, "saved_first": the copy made first, or
    None where there was none that opens, "set_aside": where a database that wouldn't open went, or ""}.

    Only a copy in data/backups, by its own name. Refused while a run or a rewrite is going, since it would write over what
    that writes. The database as it stands is copied first, so putting one back can itself be undone. The chosen copy is read
    before that, so the copy made first can't push it out. SQLite's backup writes it into the open database, under its
    lock, so the dashboard and anything else with it open see it at once.

    A file that isn't a whole Pyrite database, because it won't open or fails SQLite's check, is what a backup is for,
    so that one is moved aside, with its -wal and -shm files, and the copy takes its place (_swap_in). One that's only
    busy or in use, or that Pyrite can't use for another reason, such as being read-only, is left as it is, and nothing
    is put back."""
    if root.resolve() == store.EXAMPLE_ROOT:
        raise ValueError("This is the demo, so there's nothing of yours to put back.")
    if not NAME.fullmatch(name or ""):
        raise ValueError("Name one of the copies in data/backups, such as pyrite-20261210-071500-000000Z.db.")
    copy = _folder(root) / name
    if not copy.is_file():
        raise ValueError(f"There's no {name} in {FOLDER.as_posix()}.")
    from . import drafthold, tasks  # Here, as in _put_back.

    database = root / "data" / "pyrite.db"
    chosen = sqlite3.connect(":memory:")
    try:
        if not _is_pyrite_database(copy):
            raise ValueError(f"{name} can't be put back: it isn't a whole Pyrite database. Nothing was changed.")
        with closing(sqlite3.connect(f"{copy.resolve().as_uri()}?mode=ro", uri=True)) as source:
            source.backup(chosen)
        if store.version(chosen) > store.DB_VERSION:
            raise ValueError(f"{name} is from a newer Pyrite than this one, which couldn't read it. Update Pyrite, then "
                             "put it back. Nothing was changed.")
        # A copy made while the dashboard checked a draft says it still does, for as long as the dashboard is up (#652).
        drafthold.forget(chosen, drafthold.CHECK)
        tasks.end_all(chosen)  # So does one made while a run went, as the one before a board check's rescore is.
        if not database.is_file() or not _is_pyrite_database(database):
            _never_reused(chosen, _highest(root))
            return {"restored": name, "saved_first": None, "set_aside": _swap_in(database, chosen)}
        with closing(store.connect(database, newer_ok=True)) as conn, tasks.recheck_aside(conn):  # Newer, as in _put_back.
            return {"restored": name, "saved_first": _put_back(root, name, chosen), "set_aside": ""}
    except store.Unusable as err:
        raise ValueError(str(err)) from err
    except (sqlite3.Error, OSError) as err:
        if isinstance(err, sqlite3.Error) and _busy(err):
            raise ValueError("data/pyrite.db is busy with a write, so nothing was put back. Try again in a minute.") from err
        raise ValueError(f"{name} couldn't be put back: {err}. Nothing was changed.") from err
    finally:
        chosen.close()


def _put_back(root: Path, name: str, chosen: sqlite3.Connection) -> dict[str, Any]:
    """Write the chosen copy into data/pyrite.db, after a copy of it as it is, and return that copy.

    SQLite's backup holds the database for writing from its first page until the copy is whole, so in WAL mode the copy
    saved first is taken once it's held: no write can land after the one and before the other, where it would be in
    neither. Outside WAL mode, as where a network share can't have it, the backup holds the database whole, so nothing
    could read it then: the copy is made just before the backup starts instead, once no run is going (#313), with the
    write lock held from before the copy until the backup is about to take it (#344). A write that lands as the one
    lets go and the other takes hold moves the file's change counter, so the backup stops then, before it has changed
    anything. A write that's still going holds it off for WAIT seconds, and then the backup is given up, rather than
    waiting for ever, as SQLite's backup otherwise would."""
    from . import inuse  # Here, since it reaches much of Pyrite and backup is reached early.

    database = root / "data" / "pyrite.db"
    with closing(store.connect(database, newer_ok=True)) as conn:  # Going back is one way out of a newer one (#246).
        busy = inuse.going(conn)
        wal = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower() == "wal"
    if busy:
        raise ValueError(f"{busy}, so nothing was put back. Try again once it's done.")
    saved: dict[str, Any] = {}
    started: list[bool] = []
    counted: list[int] = []

    def going_now() -> None:
        with closing(sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True, timeout=WAIT)) as conn:
            conn.row_factory = sqlite3.Row
            busy = inuse.going(conn)  # Asked again, in case one started since.
        if busy:
            raise ValueError(f"{busy}, so nothing was put back. Try again once it's done.")

    def held(status: int, remaining: int, pages: int) -> None:
        if started:
            return
        if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise sqlite3.OperationalError("database is locked")
        started.append(True)
        if not wal:
            # The copy was made before the backup started. Its first page is only in memory yet, so the file still has
            # the change counter of the last write to it: moved since, a write landed after the copy, and stopping here
            # leaves the database as it is, with that write in it.
            if _change_counter(database) != counted[0]:
                raise ValueError("A save landed just as the copy was being put back, so nothing was put back. Try again.")
            return
        # The first page is written, and not yet seen by anything else, so the database is held from here. A Pyrite
        # database has more than one page, so this is always before the last.
        going_now()
        if _highest(root) > highest:
            raise ValueError("A job was added just as the copy was being put back, so nothing was put back. Try again.")
        saved.update(make(root, "auto", spare=name))

    if not wal:
        # Held for writing, which still lets the copy be read, so no write lands between the copy and the backup.
        with closing(sqlite3.connect(database, timeout=WAIT, isolation_level=None)) as lock:
            lock.execute("BEGIN IMMEDIATE")
            counted.append(_change_counter(database))
            saved.update(make(root, "auto", spare=name))
            going_now()
    highest = _highest(root)
    _never_reused(chosen, highest)
    try:
        with closing(sqlite3.connect(database, timeout=WAIT)) as target:
            chosen.backup(target, pages=1, progress=held)
    except sqlite3.Error as err:
        if saved and not _busy(err):
            raise ValueError(f"{name} couldn't be put back: {err}. The database is as it was, and {saved['name']} has it too.") from err
        raise
    return saved


def _change_counter(database: Path) -> int:
    """The database file's change counter, which a write outside WAL mode moves as it commits. Read from the file's
    header, since SQLite itself can't read a database that a backup into it holds."""
    with open(database, "rb") as file:
        return int.from_bytes(file.read(28)[24:28], "big")


def _chosen_by() -> str:
    """What named the workspace in use: PYRITE_HOME, .pyrite-home, or nothing, for the demo."""
    if store.IS_EXAMPLE:
        return ""
    if store.home_from_env():
        return "PYRITE_HOME"
    return store.HOME_POINTER.name


def _git_state(root: Path) -> dict[str, Any]:
    """Whether the workspace is a git repository of its own, and whether data/pyrite.db is kept in it.

    git missing, or a folder that isn't a repository, reads as not one."""
    try:
        top = _git(root, "rev-parse", "--show-toplevel")
    except (OSError, ValueError):
        return {"repo": False, "inside": "", "tracked": False, "ignored": False, "changed": False, "committed": "",
                "remote": False}
    outer = Path(top.stdout.strip()).resolve() if top.returncode == 0 and top.stdout.strip() else None
    if outer != root.resolve():
        # A repository further up, such as this code's own, which must never commit the workspace.
        return {"repo": False, "inside": str(outer or ""), "tracked": False, "ignored": False, "changed": False, "committed": "",
                "remote": False}
    tracked = _git(root, "ls-files", "--error-unmatch", "data/pyrite.db").returncode == 0
    # Not kept yet, as before the first commit after init --git, or left out by a .gitignore that names it (#342).
    ignored = not tracked and _git(root, "check-ignore", "-q", "data/pyrite.db").returncode == 0
    changed = bool(_git(root, "status", "--porcelain", "--", "data/pyrite.db").stdout.strip()) if tracked else False
    committed = _git(root, "log", "-1", "--format=%cI", "--", "data/pyrite.db").stdout.strip() if tracked else ""
    remote = bool(_git(root, "remote").stdout.strip())
    return {"repo": True, "inside": "", "tracked": tracked, "ignored": ignored, "changed": changed, "committed": committed,
            "remote": remote}


def about(root: Path) -> dict[str, Any]:
    """What the Workspace and backup section shows: the folder in use and what named it, whether it's a git
    repository and keeps the database, the database's size and age, the copies in data/backups, and the second folder."""
    from . import secondcopy  # Here, since it's built on this module.

    database = root / "data" / "pyrite.db"
    stat = database.stat() if database.is_file() else None
    return {
        "folder": str(root),
        "code": str(store.CODE_ROOT),
        "demo": store.IS_EXAMPLE,
        "chosen_by": _chosen_by(),
        "git": _git_state(root),
        "database": {
            "path": "data/pyrite.db", "exists": stat is not None, "bytes": stat.st_size if stat else 0,
            "changed": datetime.fromtimestamp(stat.st_mtime, UTC).isoformat() if stat else "",
            # What's said wherever a lost one is opened, or "" where there never was one (#753).
            "lost": "" if stat else store.lost(database),
        },
        "backups": {"folder": FOLDER.as_posix(), "keep": KEEP, "keep_daily": KEEP_DAILY, "keep_auto": KEEP_AUTO,
                    "fresh_days": FRESH_DAYS, "copies": copies(root)},
        "second": secondcopy.about(root),
    }
