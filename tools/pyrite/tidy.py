"""Tidying the applications folder, so what's at the top of it is what's ready to send.

What you sent goes to applications/archive, a draft still being written or blocked to applications/in-progress, and a
draft for a job you passed on or whose posting closed, never sent, to applications/old-drafts. Nothing is ever deleted: a
job that comes back, by Undo pass, Reopen or its posting, still has its draft, and the next tidy puts it where it goes.

`look()` says what there is to do and `run()` does it. Nothing moves by itself until you've looked over the first list and
pressed Tidy now with Tidy by itself ticked, and each board check and Claude run ends with a tidy from then on.

Safe to stop anywhere. A folder is renamed first and the database told next, in one transaction, and `heal()` finds a
folder whose move wasn't recorded by its name, which no two folders share.
"""
import errno
import json
import os
import re
import sqlite3
from collections import Counter
from contextlib import suppress
from pathlib import Path
from typing import Any

from assay import seal

from . import claude_code, drafthold, fill, inuse, places, store, tracking, util, words

BY_ITSELF = "tidy.by_itself"
MOVING = Path("data") / "moving-draft.json"  # The last folder that got a new name as it moved, for heal().
OVER = ("passed", "closed")
IN_USE = "Something in it is open in another program. Close that, then tidy again."
NOT_WHOLE = "Something in it changed as it was moved, such as a link to a file elsewhere, so it was put back."
FULL = "The disk is full. Make some room, then tidy again."
STUCK = "The computer wouldn't move it, so it's where it was. If that goes on, look at the folder."
BUSY = "The database was busy, so it's left for the next time."
RUNNING = "Pyrite is working on it now, so it's left for the next time."

# Pyrite writes these from the draft and the posting alone, and the computer the others, so a change to one as its folder
# moves is no fault.
SHEETS = {fill.SHEET, fill.SHEET_JSON}
SYSTEM = re.compile(r"\.DS_Store|Thumbs\.db|desktop\.ini|\._.*", re.I)
# What a job was moved to only once it had been sent, whether or not it says when.
AFTER_SENT = tuple(status for status in store.STATUSES if status not in (*tracking.NOT_SENT, *OVER))


def settings(cfg: dict[str, Any]) -> dict[str, Any]:
    """How it's tidied by itself: `by_itself` is None until you've said, by the first tidy from the page. Nothing moves by
    itself until then."""
    table = cfg.get("tidy")
    said = table.get("by_itself") if isinstance(table, dict) else None
    return {"by_itself": said if isinstance(said, bool) else None}


# ---------- Where a folder belongs ----------

def _went_somewhere(conn, job, folder: Path) -> bool:
    """Whether this is more than a draft nobody saw: it was sent, or marked so once, or someone answered."""
    kinds = [*AFTER_SENT, "sent_copy"]
    undone = [f"Undid the move to {words.status_name(status)}%" for status in AFTER_SENT]
    if (job["applied_at"] or store._recorded(job, "sent_files") or store.sent_copies(folder) or store.set_aside(folder) or (folder / store.MADE).exists()
            or conn.execute(f"SELECT 1 FROM events WHERE job_id = ? AND (kind IN ({', '.join('?' * len(kinds))}) OR kind = ? AND "
                            f"({' OR '.join(['detail LIKE ?'] * len(undone))}))",
                            (job["id"], *kinds, tracking.UNDONE, *undone)).fetchone()):
        return True
    return (any(job[at] for at in ("response_at", "interview_at", "offer_at"))
            or conn.execute("SELECT 1 FROM rounds WHERE job_id = :id UNION SELECT 1 FROM people WHERE job_id = :id UNION "
                            "SELECT 1 FROM events WHERE job_id = :id AND kind IN (:out, :mail)",
                            {"id": job["id"], "out": store.REACHED_OUT, "mail": store.REPLY_DETECTED}).fetchone() is not None)


def _belongs(conn, job, folder: Path) -> str:
    """The place a job's folder should be in."""
    if job["applied_at"] or job["status"] not in (*tracking.NOT_SENT, *OVER):
        return places.ARCHIVE
    if job["status"] in tracking.NOT_SENT:
        return places.READY if job["status"] == "ready" else places.IN_PROGRESS
    return places.ARCHIVE if _went_somewhere(conn, job, folder) else places.OLD


def _your_files() -> str:
    """The files of yours that name folders: the settings, whose sources every draft is checked against, and the run
    notes, whose model documents every draft starts from."""
    said = []
    for path in (store.CONFIG_PATH, store.ROOT / claude_code.RUN_NOTES):
        # One that can't be read may name any folder, so nothing is moved on the strength of it.
        said.append(store.source_text(path) if path.exists() else "")
    return "\n".join(said)


def _path(job) -> str:
    return str(job["app_folder"]).replace("\\", "/").rstrip("/")


def _claimed(conn) -> Counter[str]:
    """How many jobs have each folder, however their rows spell it."""
    return Counter(_path(job).lower() for job in conn.execute("SELECT app_folder FROM jobs WHERE app_folder != ''"))


def busy(conn, but: int | None = None) -> str:
    """Why nothing can be moved now, or "". A run keeps the path of the folder it's at work in, and one that has Claude
    write was told which others it may not read. `but` is a job whose draft this holds itself."""
    going = inuse.going(conn, but)
    return f"{going}, and it may have a folder in use. Tidy up once it's done." if going else ""


def look(conn, cfg: dict[str, Any]) -> dict[str, Any]:
    """What a tidy would do now, changing nothing: "moves", each with where "to", and "left", the folders that stay where
    they are, with "why"."""
    named, claimed = _your_files(), _claimed(conn)
    found: dict[str, Any] = {"moves": [], "left": [], "busy": busy(conn), **settings(cfg)}
    for job in conn.execute("SELECT * FROM jobs WHERE app_folder != '' ORDER BY company, title, id").fetchall():
        rel = _path(job)
        at, folder = places.where(rel), store.ROOT / rel
        if at is None or folder.is_symlink() or not folder.is_dir():
            continue
        to = _belongs(conn, job, folder)
        if at == to:
            continue
        row = {"id": job["id"], "company": job["company"], "title": job["title"], "folder": rel, "to": to, "why": ""}
        stays = ("Another job has the same folder." if claimed[rel.lower()] > 1 else
                 "profile/search.toml or profile/run-notes.md names it, so it stays where they say." if places.named_in(rel, named) else "")
        found["left" if stays else "moves"].append({**row, "why": stays})
    return found


# ---------- Moving ----------

def _as_it_is(folder: Path) -> dict[str, str | None]:
    """The digest of every file in a folder, by its path there."""
    return {path.relative_to(folder).as_posix(): seal.file_digest(path) for path in folder.rglob("*")
            if path.name not in SHEETS and not SYSTEM.fullmatch(path.name) and (path.is_symlink() or not path.is_dir())}


def _record_move(conn, job, rel: str, to: str) -> None:
    files = [path.replace("\\", "/") for path in json.loads(job["files"] or "[]")]
    files = [to + path[len(rel):] if path.startswith(f"{rel}/") else path for path in files]
    conn.execute("UPDATE jobs SET app_folder = ?, files = ? WHERE id = ?", (to, json.dumps(files), job["id"]))


def _put_back(old: Path, new: Path) -> None:
    os.rename(new, old)


def _fix_sheet(old: Path, new: Path) -> None:
    """The fill sheet's data names its documents by their whole path, which autofill uploads them by."""
    sheet = new / fill.SHEET_JSON
    with suppress(OSError, ValueError):
        data = json.loads(sheet.read_text(encoding="utf-8"))
        files = data.get("files") if isinstance(data, dict) else None
        if isinstance(files, dict):
            data["files"] = {key: str(new / Path(path).name) if Path(path).parent == old else path for key, path in files.items()}
            util.write_atomic(sheet, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def _meant() -> dict[str, str]:
    try:
        found = json.loads((store.ROOT / MOVING).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(old): str(new) for old, new in found.items()} if isinstance(found, dict) else {}


class NotWhole(OSError):
    """A folder isn't after a move what it was before."""


def _move(conn, job, rel: str, place: str) -> None:
    old = store.ROOT / rel
    (store.ROOT / place).mkdir(parents=True, exist_ok=True)
    # Free everywhere but where it is, so heal() can always tell a folder by its name.
    others = tuple(each for each in places.PLACES if each != places.where(rel))
    to = f"{place}/{places.free_name(store.ROOT, old.name, others)}"
    new = store.ROOT / to
    if new.name != old.name:
        util.write_atomic(store.ROOT / MOVING, json.dumps({rel: to}))
    was = _as_it_is(old)  # With sent/, which is what the database has a record of.
    os.rename(old, new)
    try:
        if _as_it_is(new) != was:
            raise NotWhole(rel)
        _record_move(conn, job, rel, to)
        conn.commit()
    except BaseException:
        conn.rollback()
        _put_back(old, new)
        raise
    _fix_sheet(old, new)


def heal(conn) -> int:
    """Put right what a tidy that was stopped, or an older database put back, left: a job whose folder isn't where its row
    says is given the one with its name in another place, unless another job has that. Returns how many were found."""
    if not (store.ROOT / places.READY).is_dir():
        return 0  # Its drive isn't there, or it's half copied, so nothing can be told from what's missing.
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")  # So it never takes a move another tidy is half way through for one that was stopped.
    claimed, moved = _claimed(conn), []
    meant = _meant()  # The ones on their way to a new name, since the old one was taken there.
    for job in conn.execute("SELECT * FROM jobs WHERE app_folder != ''").fetchall():
        rel = _path(job)
        if places.where(rel) is None or (store.ROOT / rel).exists():
            continue
        name = rel.rpartition("/")[2]
        found = [f"{place}/{name}" for place in places.PLACES if (store.ROOT / place / name).is_dir()]
        there = [meant[rel]] if (store.ROOT / meant.get(rel, "-")).is_dir() else [path for path in found if path.lower() not in claimed]
        if len(there) != 1:
            continue
        _record_move(conn, job, rel, there[0])
        moved.append((store.ROOT / rel, store.ROOT / there[0]))
    conn.commit()
    for old, new in moved:
        _fix_sheet(old, new)
    return len(moved)


def _trouble(err: OSError | sqlite3.OperationalError) -> str:
    """Why a folder was left where it was, in words."""
    if isinstance(err, NotWhole):
        return NOT_WHOLE
    if getattr(err, "errno", None) in (errno.ENOSPC, errno.EDQUOT) or store.disk_full(err):
        return FULL
    if isinstance(err, PermissionError):  # As Windows says it of a folder with a file open in it.
        return IN_USE
    return BUSY if re.search("locked|busy", str(err), re.I) and not isinstance(err, OSError) else STUCK


def run(conn, cfg: dict[str, Any]) -> dict[str, Any]:
    """Do what look() says, a folder at a time. Returns the rows "moved" and "skipped", with why. Raises ValueError, having
    done nothing, in the demo and while a run is going."""
    if store.IS_EXAMPLE:
        raise ValueError("This is the demo, so there's nothing of yours to tidy.")
    conn.commit()
    why = busy(conn)
    if why:
        raise ValueError(why)
    heal(conn)
    done: dict[str, Any] = {"moved": [], "skipped": []}
    for row in look(conn, cfg)["moves"]:
        try:
            with drafthold.holding(conn, row["id"], drafthold.CHECK):
                conn.execute("BEGIN IMMEDIATE")  # So nothing moves the job between this look at it and the record.
                job = store.get_job(conn, row["id"])
                if busy(conn, job["id"]):
                    conn.rollback()  # Started since, and what it's at work in may be any of them.
                    done["skipped"].append({**row, "why": RUNNING})
                    continue
                if _path(job) != row["folder"] or _belongs(conn, job, store.ROOT / row["folder"]) != row["to"]:
                    conn.rollback()  # You moved it on since.
                    continue
                _move(conn, job, row["folder"], row["to"])
        except drafthold.Held:
            done["skipped"].append({**row, "why": RUNNING})
        except (OSError, sqlite3.OperationalError) as err:
            conn.rollback()
            done["skipped"].append({**row, "why": _trouble(err)})
        else:
            done["moved"].append(row)
    return done


def said(done: dict[str, Any]) -> str:
    """What a tidy did, in a sentence or two, or "" for nothing."""
    counts = Counter(row["to"] for row in done["moved"])
    parts = [text for place, text in (
        (places.ARCHIVE, f"{util.plural(counts[places.ARCHIVE], 'application')} archived"),
        (places.IN_PROGRESS, f"{util.plural(counts[places.IN_PROGRESS], 'draft')} moved to in-progress"),
        (places.READY, f"{util.plural(counts[places.READY], 'draft')} moved back to ready"),
        (places.OLD, f"{util.plural(counts[places.OLD], 'old draft')} moved aside")) if counts[place]]
    text = f"Tidied applications: {', '.join(parts)}." if parts else ""
    reasons = {NOT_WHOLE: "since something inside changed as it moved", FULL: "since the disk is full", STUCK: "since the computer wouldn't move it"}
    for why, count in Counter(reasons.get(row["why"], "being in use") for row in done["skipped"]).items():
        text += f" {util.plural(count, 'folder')} left for the next time, {why}."
    return text.strip()


def would(found: dict[str, Any]) -> str:
    """What look() found, as lines to read in a terminal."""
    lines = []
    for title, rows in (*((title, [row for row in found["moves"] if row["to"] == place]) for title, place in (
            ("Archive", places.ARCHIVE), ("Move to in-progress", places.IN_PROGRESS), ("Move back to the top, ready to send", places.READY),
            ("Move aside to old-drafts", places.OLD))), ("Left where it is", found["left"])):
        if rows:
            lines += [f"{title}:", *(f"  {row['id']}  {row['company']}: {row['title']}{' - ' + row['why'] if row['why'] else ''}" for row in rows)]
    if found["moves"]:
        lines.append(found["busy"] or "Nothing has changed yet. `pyrite tidy --go` does it.")
    else:
        lines.append("It's tidy. Nothing to move.")
    return "\n".join(lines)


def after_check(conn) -> str:
    """The tidy a board check ends with, once you've said it may. It never fails the check. Returns what to say of it.
    The settings are read now, since you may have changed them during a run that took hours."""
    try:
        cfg = store.load_config()
        by_itself = settings(cfg)["by_itself"]
        if by_itself is False or store.IS_EXAMPLE or busy(conn):
            return ""
        if by_itself:
            return said(run(conn, cfg))
        moves = len(look(conn, cfg)["moves"])
        return (f"{util.plural(moves, 'application folder')} can be tidied. Look over the list in Profile, under Workspace and backup, "
                "and press Tidy now.") if moves else ""
    except Exception as err:
        conn.rollback()
        return f"The applications folder couldn't be tidied: {err}"
