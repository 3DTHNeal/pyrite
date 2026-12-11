"""The workspace in use, and copies of the one file in it that can't be regenerated.

data/pyrite.db is everything Pyrite tracks: each job, what happened to it, and the record of what passed the fact
check. The profile files can be written again and the documents built again, but the database can't. So the Profile
tab's Workspace and backup section shows where it is and how it's kept, and can copy it into data/backups.
"""
import os
import re
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from . import store
from .workspace import _git

FOLDER = Path("data") / "backups"
# Copies kept in data/backups. Older ones are deleted as new ones are made. The pan's daily copies are counted apart,
# so they never push out a copy you made.
KEEP = 10
KEEP_DAILY = 7
# A copy older than this many days counts as no recent backup.
FRESH_DAYS = 14
NAME = re.compile(r"pyrite-(\d{8}-\d{6}-\d{6})(-daily)?\.db")
STAMP = "%Y%m%d-%H%M%S-%f"
# A copy is written as <name>.partial and renamed once it's whole. One older than this was left by a copy that was
# stopped partway, such as by the computer shutting down, and is cleared by the next.
PARTIAL_HOURS = 1


def _folder(root: Path) -> Path:
    return root / FOLDER


def copies(root: Path) -> list[dict[str, Any]]:
    """The copies in data/backups, newest first, each as {"name", "at", "bytes"}."""
    folder = _folder(root)
    if not folder.is_dir():
        return []
    found = []
    for path in folder.iterdir():
        match = NAME.fullmatch(path.name)
        if match and path.is_file():
            at = datetime.strptime(match[1], STAMP).astimezone()
            found.append({"name": path.name, "at": at.isoformat(), "bytes": path.stat().st_size, "daily": bool(match[2])})
    return sorted(found, key=lambda copy: copy["at"], reverse=True)


def latest(root: Path) -> datetime | None:
    """When the newest copy in data/backups was made, or None if there isn't one. Reads names only."""
    folder = _folder(root)
    names = sorted(m[1] for m in (NAME.fullmatch(p.name) for p in folder.iterdir()) if m) if folder.is_dir() else []
    return datetime.strptime(names[-1], STAMP).astimezone() if names else None


def is_fresh(root: Path, now: datetime | None = None) -> bool:
    made = latest(root)
    return made is not None and (now or datetime.now(UTC)) - made < timedelta(days=FRESH_DAYS)


def _problem(conn: sqlite3.Connection) -> str:
    """What SQLite's quick check finds wrong with a database, or "" if it's whole."""
    try:
        found = conn.execute("PRAGMA quick_check").fetchone()[0]
    except sqlite3.DatabaseError as err:
        return str(err)
    return "" if found == "ok" else str(found)


def _clear_unfinished(folder: Path) -> None:
    """Delete what copies stopped partway left behind, once they're too old to be one still being made."""
    cutoff = datetime.now().timestamp() - PARTIAL_HOURS * 3600
    for path in folder.glob("pyrite-*.db.partial*"):
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
        except OSError:
            pass  # Gone already, or in use: the next copy tries again.


def make(root: Path, daily: bool = False) -> dict[str, Any]:
    """Copy data/pyrite.db into data/backups, and delete the copies beyond the newest KEEP. Returns the new copy.

    SQLite's own backup copies the database as it stands at one moment, even while a run is writing to it, which
    copying the file wouldn't: a copy taken halfway through a write can't be opened. The copy is written under a
    temporary name and renamed when it's whole, so a failure never leaves a broken copy among the good ones. A copy
    that fails SQLite's quick check is refused before it replaces or deletes anything: a damaged database copied
    each day would push out every good copy of it."""
    if root.resolve() == store.EXAMPLE_ROOT:
        raise ValueError("This is the demo, so there's nothing of yours to back up.")
    database = root / "data" / "pyrite.db"
    if not database.is_file():
        raise ValueError("There's no data/pyrite.db yet, so there's nothing to back up.")
    folder = _folder(root)
    folder.mkdir(parents=True, exist_ok=True)
    _clear_unfinished(folder)
    now = datetime.now()
    suffix = "-daily" if daily else ""
    while (target := folder / f"pyrite-{now.strftime(STAMP)}{suffix}.db").exists():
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
        os.replace(partial, target)
    except sqlite3.Error as err:
        raise ValueError(f"data/pyrite.db couldn't be copied: {err}. Nothing was changed.") from err
    finally:
        partial.unlink(missing_ok=True)
    made = copies(root)
    keep = KEEP_DAILY if daily else KEEP
    for old in [copy for copy in made if copy["daily"] == daily][keep:]:
        for extra in ("", "-wal", "-shm"):
            (folder / (old["name"] + extra)).unlink(missing_ok=True)
    return next(copy for copy in made if copy["name"] == target.name)


# Made by the pan once a day, so a copy exists even if you never click. They're kept with the rest, newest first.
DAILY_HOURS = 20


def daily(root: Path, now: datetime | None = None) -> bool:
    """Make a copy if the newest is a day old or there's none, as the pan does. Whether one was made."""
    made = latest(root)
    moment = (now or datetime.now()).astimezone()
    if made is not None and moment - made < timedelta(hours=DAILY_HOURS):
        return False
    make(root, daily=True)
    return True


def _is_pyrite_database(path: Path) -> bool:
    """Whether a file opens as SQLite, passes a quick check and has Pyrite's jobs table."""
    try:
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as conn:
            if _problem(conn):
                return False
            return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'jobs'").fetchone() is not None
    except sqlite3.Error:
        return False


def _set_aside(database: Path) -> Path:
    """Move a database that won't open out of the way, with its -wal and -shm files, and say where it went."""
    aside = database.with_name(f"pyrite-broken-{datetime.now().strftime(STAMP)}.db")
    for extra in ("", "-wal", "-shm"):
        here = database.with_name(database.name + extra)
        if here.exists():
            os.replace(here, aside.with_name(aside.name + extra))
    return aside


def restore(root: Path, name: str) -> dict[str, Any]:
    """Put a copy from data/backups back as data/pyrite.db: {"restored": name, "saved_first": the copy made first, or
    None, "set_aside": where a database that wouldn't open went, or ""}.

    Only a copy in data/backups, by its own name. Refused while a run is going, since it would write over what the run
    writes. The database as it stands is copied first, so putting one back can itself be undone. The chosen copy is read
    before that, so the copy made first can't push it out. SQLite's backup writes it into the open database, under its
    lock, so the dashboard and anything else with it open see it at once.

    A database that won't open at all is what a backup is for, so that one is moved aside, with its -wal and -shm files,
    and the copy takes its place."""
    if root.resolve() == store.EXAMPLE_ROOT:
        raise ValueError("This is the demo, so there's nothing of yours to put back.")
    if not NAME.fullmatch(name or ""):
        raise ValueError("Name one of the copies in data/backups, such as pyrite-20261210-071500-000000.db.")
    copy = _folder(root) / name
    if not copy.is_file():
        raise ValueError(f"There's no {name} in {FOLDER.as_posix()}.")
    if not _is_pyrite_database(copy):
        raise ValueError(f"{name} can't be put back: it isn't a whole Pyrite database. Nothing was changed.")
    from . import tasks  # Here, since tasks reaches much of Pyrite and backup is reached early.

    database = root / "data" / "pyrite.db"
    chosen = sqlite3.connect(":memory:")
    try:
        with closing(sqlite3.connect(f"{copy.resolve().as_uri()}?mode=ro", uri=True)) as source:
            source.backup(chosen)
        try:
            with closing(store.connect(database)) as conn:
                running = tasks.going(conn)
        except sqlite3.DatabaseError:
            aside = _set_aside(database)
            with closing(sqlite3.connect(database)) as target:
                chosen.backup(target)
            return {"restored": name, "saved_first": None, "set_aside": aside.name}
        if running:
            raise ValueError(f"The {running} is going, so nothing was put back. Try again once it has finished.")
        saved = make(root)
        with closing(store.connect(database)) as conn:
            running = tasks.going(conn)  # Asked again, in case one started while the copy was made.
        if running:
            raise ValueError(f"The {running} started, so nothing was put back. Try again once it has finished.")
        try:
            with closing(sqlite3.connect(database, timeout=30)) as target:
                chosen.backup(target)
        except sqlite3.Error as err:
            raise ValueError(f"{name} couldn't be put back: {err}. The database is as it was, and {saved['name']} has it too.") from err
    finally:
        chosen.close()
    return {"restored": name, "saved_first": saved, "set_aside": ""}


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
        return {"repo": False, "inside": "", "tracked": False, "changed": False, "committed": "", "remote": False}
    outer = Path(top.stdout.strip()).resolve() if top.returncode == 0 and top.stdout.strip() else None
    if outer != root.resolve():
        # A repository further up, such as this code's own, which must never commit the workspace.
        return {"repo": False, "inside": str(outer or ""), "tracked": False, "changed": False, "committed": "", "remote": False}
    tracked = _git(root, "ls-files", "--error-unmatch", "data/pyrite.db").returncode == 0
    changed = bool(_git(root, "status", "--porcelain", "--", "data/pyrite.db").stdout.strip()) if tracked else False
    committed = _git(root, "log", "-1", "--format=%cI", "--", "data/pyrite.db").stdout.strip() if tracked else ""
    remote = bool(_git(root, "remote").stdout.strip())
    return {"repo": True, "inside": "", "tracked": tracked, "changed": changed, "committed": committed, "remote": remote}


def about(root: Path) -> dict[str, Any]:
    """What the Workspace and backup section shows: the folder in use and what named it, whether it's a git
    repository and keeps the database, the database's size and age, and the copies in data/backups."""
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
        },
        "backups": {"folder": FOLDER.as_posix(), "keep": KEEP, "keep_daily": KEEP_DAILY, "fresh_days": FRESH_DAYS, "copies": copies(root)},
    }
