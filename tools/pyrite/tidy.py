"""Tidying the applications folder, so what's at the top of it is what's ready to send.

What you sent goes to applications/archive, a draft still being written or blocked to applications/in-progress, and a
draft for a job you passed on or whose posting closed, never sent, to applications/to-delete. There it waits
`delete_after_days`, so Undo pass, Reopen or a posting that comes back still has its draft, and then it's deleted. The
job itself always stays, with its timeline, so the pass still counts and the posting never comes back as new.

`look()` says what there is to do and `run()` does it. Nothing happens by itself until you've looked over the first list
and pressed Tidy now with Tidy by itself ticked, and each board check and Claude run ends with one from then on. No draft
is put in to-delete by itself until a list you pressed it under had drafts to go (`agree`).

What's deleted is only what Pyrite is known to have made, for an application that never went anywhere. Anything that was
ever marked sent, has a reply, an interview or a person on it, or holds a file or a word that may be yours is archived
instead, and says why (`_more_than_a_draft`), until you say it can go (`let_go`). The gaps its notes named are kept for Gaps to answer (gaps.keep_notes).

Safe to stop anywhere. A folder is renamed first and the database told next, in one transaction, and `heal()` finds a
folder whose move wasn't recorded by its name, which no two folders share. One being deleted is renamed out of sight
first, so a stop leaves it either whole, and it goes back, or on record as deleted, and the rest of it goes the next time.
"""
import errno
import json
import os
import re
import shutil
import sqlite3
import stat
from collections import Counter
from contextlib import suppress
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from assay import seal

from . import checks, claude_code, discover, drafthold, drafts, fill, gaps, handedit, inuse, keepdraft, made, pipeline, places, store, tracking, util, words

DAYS = places.DAYS
BY_ITSELF, AFTER_DAYS = "tidy.by_itself", "tidy.delete_after_days"
PUT_THERE, DELETED, KEPT, LET_GO = "draft_to_delete", tracking.DRAFT_DELETED, "draft_kept", "draft_let_go"
EVENTS = (PUT_THERE, DELETED, KEPT, LET_GO)
MOVING = Path("data") / "moving-draft.json"  # The last folder that got a new name as it moved, for heal().
AGREED = "tidy_agreed"  # In meta, so an older database put back only asks again.
GOING = ".going-"  # Before a folder's name in to-delete once its deletion has begun, whole and able to come back.
GONE = ".gone-"  # And once its files are going, so what a stop leaves of them is never taken for the draft.
OVER = ("passed", "closed")
IN_USE = "Something in it is open in another program. Close that, then tidy again."
NOT_WHOLE = "Something in it changed as it was moved, such as a link to a file elsewhere, so it was put back."
FULL = "The disk is full. Make some room, then tidy again."
STUCK = "The computer wouldn't move it, so it's where it was. If that goes on, look at the folder."
BUSY = "The database was busy, so it's left for the next time."
RUNNING = "Pyrite is working on it now, so it's left for the next time."

# What a tidy may delete is only what Pyrite is known to have made. These it writes from the draft and the posting alone.
SHEETS = {fill.SHEET, fill.SHEET_JSON}
NAMED = 25  # How many deleted drafts a check names before it says how many more.
SYSTEM = re.compile(r"\.DS_Store|Thumbs\.db|desktop\.ini|\._.*", re.I)
# Beside the draft, so that you asked to keep it is known however old a database is put back.
KEEP = ".keep"
# What a job was moved to only once it had been sent, whether or not it says when.
AFTER_SENT = tuple(status for status in store.STATUSES if status not in (*tracking.NOT_SENT, *OVER))


def settings(cfg: dict[str, Any]) -> dict[str, Any]:
    """How it's tidied by itself: `by_itself` is None until you've said, by the first tidy from the page. Nothing moves by
    itself until then."""
    table = cfg.get("tidy")
    table = table if isinstance(table, dict) else {}
    days = table.get("delete_after_days", DAYS)
    return {"by_itself": table["by_itself"] if isinstance(table.get("by_itself"), bool) else None, "days": max(DAYS, days)}


# ---------- Where a folder belongs ----------

def _went_somewhere(conn, job, folder: Path) -> str:
    """Why this is more than a draft nobody saw, or "": it was sent, or marked so once, or someone answered."""
    if job["applied_at"]:
        return "You sent it."
    kinds = [*AFTER_SENT, "sent_copy"]
    undone = [f"Undid the move to {words.status_name(status)}%" for status in AFTER_SENT]
    if (store._recorded(job, "sent_files") or store.sent_copies(folder) or store.set_aside(folder) or (folder / store.MADE).exists()
            or conn.execute(f"SELECT 1 FROM events WHERE job_id = ? AND (kind IN ({', '.join('?' * len(kinds))}) OR kind = ? AND "
                            f"({' OR '.join(['detail LIKE ?'] * len(undone))}))",
                            (job["id"], *kinds, tracking.UNDONE, *undone)).fetchone()):
        return "It was marked sent or answered once."
    if (job["status"] not in (*tracking.NOT_SENT, *OVER) or any(job[at] for at in ("response_at", "interview_at", "offer_at"))
            or conn.execute("SELECT 1 FROM rounds WHERE job_id = :id UNION SELECT 1 FROM people WHERE job_id = :id UNION "
                            "SELECT 1 FROM events WHERE job_id = :id AND kind IN (:out, :mail)",
                            {"id": job["id"], "out": store.REACHED_OUT, "mail": store.REPLY_DETECTED}).fetchone()):
        return "It has a reply, an interview or a contact on it."
    return ""


def _passed(job) -> set[str]:
    """The digests of the documents the last pass covered. A verdict that blocked says nothing of who made them."""
    try:
        return set((json.loads(job["check_result"] or "{}").get("checked") or {}).values())
    except (ValueError, TypeError, AttributeError):
        return set()


def _calls(conn, job_id: int) -> list[tuple[float, float]]:
    """When Claude was writing this job's draft, as clock times. It writes the files itself, before its answer ends."""
    ends = [(datetime.fromisoformat(ts).timestamp(), seconds or 0) for ts, seconds in
            conn.execute("SELECT ts, seconds FROM claude_runs WHERE job_id = ? AND kind = 'tailor' AND ok = 1", (job_id,))]
    return [(end - seconds - 1, end) for end, seconds in ends]


def _posting_as_saved(job, path: Path) -> bool:
    text = path.read_text(encoding="utf-8", errors="replace")
    saved = re.search(r"^- \*\*Saved:\*\* (\d{4}-\d\d-\d\d)$", text, re.M)
    return saved is not None and text == pipeline.posting_text(job, saved[1])


def _yours(conn, cfg: dict[str, Any], job, folder: Path) -> tuple[list[str], list[str]]:
    """The files here that Pyrite isn't known to have made as they are now: those of its own that may hold a change of
    yours, and the rest.

    One is Pyrite's when it's exactly what was kept as it was written (made.py). For a job from before that was kept, a
    draft is Claude's when it was last changed while Claude was writing it, a document is Pyrite's when the last pass
    covered it, and the posting when it's as it would be written. Anything that can't be told is taken for yours."""
    text, documents, posting = (made.known(conn, job["id"], part) for part in (made.TEXT, made.DOCUMENTS, made.POSTING))
    calls = _calls(conn, job["id"])
    built = {f"{stem}{ending}" for stem in pipeline.document_names(cfg, job["company"]) for ending in (".docx", ".pdf", ".txt")}
    changed, others = [], []
    for path in sorted(folder.iterdir()):
        name = path.name
        if path.is_symlink() or not path.is_file():
            if path.is_symlink() or not path.is_dir() or any(path.iterdir()):
                others.append(name)
            continue
        digest, at = seal.file_digest(path), path.stat().st_mtime
        if name in keepdraft.TEXT:
            ours = digest in text if text is not None else any(began <= at <= end for began, end in calls)
        elif name.endswith(".previous.md"):
            ours = digest in (text or ())
        elif name == "posting.md":
            ours = digest in posting if posting is not None else _posting_as_saved(job, path)
        elif name in built:
            ours = digest in (documents if documents is not None else _passed(job))
        else:
            if name not in SHEETS and not SYSTEM.fullmatch(name):
                others.append(name)
            continue
        if not ours:
            changed.append(name)
    return changed, others


def _as_it_is(folder: Path) -> dict[str, str | None]:
    """The digest of everything in a folder that may be yours, by its path there."""
    return {path.relative_to(folder).as_posix(): seal.file_digest(path) for path in folder.rglob("*")
            if path.name not in SHEETS and not SYSTEM.fullmatch(path.name) and (path.is_symlink() or not path.is_dir())}


def _let_go_key(job_id: int) -> str:
    return f"let_go:{job_id}"


def _let_go(conn, job, folder: Path) -> bool:
    """Whether you said this draft can go, and nothing has happened to it since: neither the job nor any of its files."""
    said = json.loads(store.get_meta(conn, _let_go_key(job["id"])) or "null")
    return bool(said) and (job["status_changed_at"] or "") <= said["at"] and _as_it_is(folder) == said["files"]


def _more_than_a_draft(conn, cfg: dict[str, Any], job, folder: Path) -> str:
    """Why the folder of a job that's over is kept rather than deleted, as a sentence, or ""."""
    went = _went_somewhere(conn, job, folder)
    if went:
        return went
    if (folder / KEEP).exists():
        return "You asked to keep it."
    if _let_go(conn, job, folder):
        return ""
    if drafts.hand_edited(conn, job["id"]):
        return "You edited the draft."
    changed, others = _yours(conn, cfg, job, folder)
    if others:
        return f"It holds more than a draft: {claude_code.some(others)}."
    return f"Your own words may be in {claude_code.some(changed)}." if changed else ""


def _belongs(conn, cfg: dict[str, Any], job, folder: Path) -> tuple[str, str]:
    """The place a job's folder should be in, and why, for one that's archived without being sent."""
    if job["applied_at"]:
        return places.ARCHIVE, ""
    if job["status"] in tracking.NOT_SENT:
        return (places.READY if job["status"] == "ready" else places.IN_PROGRESS), ""
    why = _more_than_a_draft(conn, cfg, job, folder)
    return (places.ARCHIVE, why) if why else (places.LEAVING, "")


def _your_files() -> str:
    """The files of yours that name folders: the settings, whose sources every draft is checked against, and the run
    notes, whose model documents every draft starts from."""
    said = []
    for path in (store.CONFIG_PATH, store.ROOT / claude_code.RUN_NOTES):
        # One that can't be read may name any folder, so nothing is moved on the strength of it.
        said.append(store.source_text(path) if path.exists() else "")
    return "\n".join(said)


def _on(conn, job, days: int, today: date) -> date | None:
    """The day a folder in to-delete goes, or None when nothing says when it was put there."""
    put = conn.execute("SELECT MAX(ts) FROM events WHERE job_id = ? AND kind = ?", (job["id"], PUT_THERE)).fetchone()[0]
    if not put:
        return None
    # Brought back and passed on again before a tidy moved it, its wait starts again.
    return max(store.local_day(put), store.local_day(job["status_changed_at"] or put)) + timedelta(days=days)


def _path(job) -> str:
    return str(job["app_folder"]).replace("\\", "/").rstrip("/")


def _still_asked(conn, job, today: date) -> bool:
    """Whether a board check still asks if a closed job's page is back, as discover._check_links does: while its board goes
    on listing it, and for a while after the page went or the board stopped."""
    if job["status"] != "closed":
        return False
    since = today - timedelta(days=discover.LINK_ASKED_AGAIN_DAYS)
    return any(store.local_day(max(row["closed_at"] or "", row["last_seen"])) >= since for row in conn.execute(
        "SELECT closed_at, last_seen, gone_by FROM listings WHERE job_id = ?", (job["id"],)) if row["gone_by"] in discover.GONE_BY)


def agreed(conn) -> bool:
    """Whether you've said yes to a list with drafts to go, so later ones may go by themselves."""
    return bool(store.get_meta(conn, AGREED))


def agree(conn) -> None:
    store.set_meta(conn, AGREED, store.now())
    conn.commit()


def _claimed(conn) -> Counter[str]:
    """How many jobs have each folder, however their rows spell it."""
    return Counter(_path(job).lower() for job in conn.execute("SELECT app_folder FROM jobs WHERE app_folder != ''"))


def busy(conn, but: int | None = None) -> str:
    """Why nothing can be moved now, or "". A run keeps the path of the folder it's at work in, and one that has Claude
    write was told which others it may not read. `but` is a job whose draft this holds itself."""
    going = inuse.going(conn, but)
    return f"{going}, and it may have a folder in use. Tidy up once it's done." if going else ""


def look(conn, cfg: dict[str, Any], today: date | None = None) -> dict[str, Any]:
    """What a tidy would do now, changing nothing: "moves", each with where "to"; "delete", the drafts whose wait is up;
    "waiting", those in to-delete with the day each goes ("on"); "kept", unsent ones archived, with "why"; and "left",
    ones that stay where they are, with "why"."""
    today, days = today or date.today(), settings(cfg)["days"]
    named, claimed = _your_files(), _claimed(conn)
    found: dict[str, Any] = {"moves": [], "delete": [], "waiting": [], "kept": [], "left": [], "busy": busy(conn), "agreed": agreed(conn),
                             **settings(cfg)}
    for job in conn.execute("SELECT * FROM jobs WHERE app_folder != '' ORDER BY company, title, id").fetchall():
        rel = _path(job)
        at, folder = places.where(rel), store.ROOT / rel
        if at is None or folder.is_symlink() or not folder.is_dir():
            continue
        row = {"id": job["id"], "company": job["company"], "title": job["title"], "folder": rel, "why": ""}
        to, row["why"] = _belongs(conn, cfg, job, folder)
        stays = ("Another job has the same folder." if claimed[rel.lower()] > 1 else
                 "profile/search.toml or profile/run-notes.md names it, so it stays where they say." if places.named_in(rel, named) else "")
        if stays:
            if at != to:
                found["left"].append({**row, "why": stays})
            continue
        if to == places.ARCHIVE and row["why"]:
            found["kept"].append({**row, "may_go": not _went_somewhere(conn, job, folder), "asked": (folder / KEEP).exists()})
        if at != to:
            found["moves"].append({**row, "to": to})
        elif at == places.LEAVING:
            on = _on(conn, job, days, today)
            asked = _still_asked(conn, job, today)
            due = on is not None and on <= today and not asked
            row["why"] = "Pyrite still checks whether its posting is back." if asked and on is not None and on <= today else ""
            found["delete" if due else "waiting"].append({**row, "on": (on or today + timedelta(days=days)).isoformat(), "since": on is not None})
    return found


# ---------- Moving and deleting ----------

def _record_move(conn, job, rel: str, to: str) -> None:
    files = [path.replace("\\", "/") for path in json.loads(job["files"] or "[]")]
    files = [to + path[len(rel):] if path.startswith(f"{rel}/") else path for path in files]
    conn.execute("UPDATE jobs SET app_folder = ?, files = ? WHERE id = ?", (to, json.dumps(files), job["id"]))


def _said_there(conn, job_id: int) -> None:
    store.log_event(conn, job_id, PUT_THERE, "The job is over and this was never sent, so its draft waits to be deleted. "
                                             "Undo pass or Reopen brings it back.")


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
        if place == places.LEAVING:
            _said_there(conn, job["id"])
        conn.commit()
    except BaseException:
        conn.rollback()
        _put_back(old, new)
        raise
    _fix_sheet(old, new)


def _record_deleted(conn, job, folder: Path) -> None:
    posting = job["description"] or checks.saved_posting(folder)
    conn.execute("UPDATE jobs SET app_folder = '', files = '[]', check_result = '', undo = NULL, description = ? WHERE id = ?", (posting, job["id"]))
    conn.execute("DELETE FROM meta WHERE key IN (?, ?, ?)", (handedit._key(job["id"]), made.key(job["id"]), _let_go_key(job["id"])))
    store.log_event(conn, job["id"], DELETED, "Its draft was deleted, since the job was over and it was never sent. The job stays here.")


def _remove(folder: Path) -> None:
    """Delete a folder for good. What's open in another program goes the next time."""
    gone = folder.with_name(GONE + folder.name.removeprefix(GOING).removeprefix(GONE))
    if gone != folder:
        try:
            os.rename(folder, gone)
        except OSError:
            return
    def writable(function, path, _err):
        with suppress(OSError):
            os.chmod(path, stat.S_IREAD | stat.S_IWRITE | stat.S_IEXEC)
            function(path)
    shutil.rmtree(gone, onerror=writable)


def _delete(conn, job, rel: str) -> None:
    old = store.ROOT / rel
    going = old.with_name(GOING + old.name)
    renamed = False
    try:
        # First, so a stop loses neither. heal() drops the ones of a draft that's still here.
        gaps.keep_notes(store.ROOT, job["id"], old)
        places.add_deleted(store.ROOT, old.name)
        os.rename(old, going)
        renamed = True
        _record_deleted(conn, job, going)
        conn.commit()
    except BaseException:
        conn.rollback()
        if renamed:
            _put_back(old, going)
        places.drop_gaps(store.ROOT, job["id"])
        places.take_off_deleted(store.ROOT, old.name)
        raise
    _remove(going)


def heal(conn) -> int:
    """Put right what a tidy that was stopped, or an older database put back, left: a job whose folder isn't where its row
    says is given the one with its name in another place, unless another job has that, or is told its draft was deleted.
    Returns how many were found. Then what a deletion left goes."""
    if not (store.ROOT / places.READY).is_dir():
        return 0  # Its drive isn't there, or it's half copied, so nothing can be told from what's missing.
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")  # So it never takes a move another tidy is half way through for one that was stopped.
    claimed, moved, deleted = _claimed(conn), [], places.deleted(store.ROOT)
    meant = _meant()  # The ones on their way to a new name, since the old one was taken there.
    noted = {job_id for _path, job_id, _name in places.kept_gaps(store.ROOT)}
    for job in conn.execute("SELECT * FROM jobs WHERE app_folder != ''").fetchall():
        rel = _path(job)
        at = places.where(rel)
        if at is None:
            continue
        name = rel.rpartition("/")[2]
        going = store.ROOT / places.LEAVING / f"{GOING}{name}"
        if going.is_dir() and not (store.ROOT / rel).exists():
            with suppress(OSError):  # Open in another program, it goes back the next time.
                os.rename(going, going.with_name(name))
        if going.is_dir() or (store.ROOT / rel).exists():
            if job["id"] in noted:
                places.drop_gaps(store.ROOT, job["id"])  # Kept as its draft was about to go, which it didn't.
            if name.lower() in deleted:
                places.take_off_deleted(store.ROOT, name)
            continue
        found = [f"{place}/{name}" for place in places.PLACES if (store.ROOT / place / name).is_dir()]
        there = [meant[rel]] if (store.ROOT / meant.get(rel, "-")).is_dir() else [path for path in found if path.lower() not in claimed]
        if not found and not there and name.lower() in deleted and not _went_somewhere(conn, job, store.ROOT / rel):
            _record_deleted(conn, job, store.ROOT / rel)  # The database is older than the day it was deleted.
            if tracking.stands(conn, store.get_job(conn, job["id"]), job["status"]) != job["status"]:
                store.set_status(conn, job["id"], "shortlisted")
        if len(there) != 1:
            continue
        _record_move(conn, job, rel, there[0])
        moved.append((store.ROOT / rel, store.ROOT / there[0]))
    leaving = store.ROOT / places.LEAVING
    named = {str(path).lower() for path in (store.ROOT / f"{places.LEAVING}/{GOING}{rel.rpartition('/')[2]}" for rel in _claimed(conn))}
    left = [path for path in leaving.glob(f"{GOING}*") if str(path).lower() not in named] + list(leaving.glob(f"{GONE}*")) if leaving.is_dir() else []
    conn.commit()
    for old, new in moved:
        _fix_sheet(old, new)
    for path in left:
        _remove(path)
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


def run(conn, cfg: dict[str, Any], today: date | None = None, delete: list[int] | None = None, move: bool = True,
        aside: bool = True) -> dict[str, Any]:
    """Do what look() says, a folder at a time. `delete` names the drafts in to-delete to delete, waited or not, as the
    page showed them; without it, those whose wait is up. Without `move`, nothing else is touched, and without `aside`, no
    draft is put in to-delete. Returns the rows "moved", "deleted" and "skipped", with why. Raises ValueError, having done
    nothing, in the demo and while a run is going."""
    if store.IS_EXAMPLE:
        raise ValueError("This is the demo, so there's nothing of yours to tidy.")
    conn.commit()
    why = busy(conn)
    if why:
        raise ValueError(why)
    heal(conn)
    found = look(conn, cfg, today)
    # With the rest, only what's due goes: a wait that began again since the page was read isn't up. Alone, it's Delete now.
    could = found["delete"] if move else [*found["delete"], *found["waiting"]]
    going = could if delete is None else [row for row in could if row["id"] in delete]
    done: dict[str, Any] = {"moved": [], "deleted": [], "skipped": []}
    for row in [*found["waiting"], *found["delete"]]:
        if not row["since"] and row not in going:  # Nothing says when it was put there, so its wait starts now.
            _said_there(conn, row["id"])
            conn.commit()
    for row in [*(row for row in found["moves"] if move and (aside or row["to"] != places.LEAVING)), *going]:
        to = row.get("to", "")
        try:
            with drafthold.holding(conn, row["id"], drafthold.CHECK):
                conn.execute("BEGIN IMMEDIATE")  # So nothing moves the job between this look at it and the record.
                job = store.get_job(conn, row["id"])
                folder = store.ROOT / row["folder"]
                if busy(conn, job["id"]):
                    conn.rollback()  # Started since, and what it's at work in may be any of them.
                    done["skipped"].append({**row, "why": RUNNING})
                    continue
                if _path(job) != row["folder"] or _belongs(conn, cfg, job, folder)[0] != (to or places.LEAVING):
                    conn.rollback()  # You moved it on since.
                    continue
                if to:
                    _move(conn, job, row["folder"], to)
                else:
                    _delete(conn, job, row["folder"])
        except drafthold.Held:
            done["skipped"].append({**row, "why": RUNNING})
        except (OSError, sqlite3.OperationalError) as err:
            conn.rollback()
            done["skipped"].append({**row, "why": _trouble(err)})
        else:
            done["moved" if to else "deleted"].append(row)
    return done


def keep(conn, job_id: int) -> None:
    """Keep a draft that's waiting to be deleted: the next tidy archives it."""
    job = store.get_job(conn, job_id)
    if not job["app_folder"]:
        raise ValueError("That draft has been deleted already, so it can't be kept.")
    if places.where(_path(job)) != places.LEAVING:
        raise ValueError("Only a draft that's waiting to be deleted can be kept. This one isn't.")
    (store.ROOT / _path(job) / KEEP).write_text("You asked Pyrite to keep this draft.\n", encoding="utf-8")
    store.log_event(conn, job_id, KEPT, "You asked to keep this draft.")
    conn.commit()


def let_go(conn, job_id: int) -> None:
    """Take a draft that's kept because it may hold work of yours for one that can go: the next tidy puts it in to-delete,
    with the same wait as any other. Never one that was sent or answered."""
    job = store.get_job(conn, job_id)
    folder = store.ROOT / _path(job)
    if job["status"] not in OVER or not places.where(_path(job)) or not folder.is_dir() or _went_somewhere(conn, job, folder):
        raise ValueError("Only a draft for a job that's over and was never sent can be deleted. This one is kept.")
    (folder / KEEP).unlink(missing_ok=True)
    store.set_meta(conn, _let_go_key(job_id), json.dumps({"at": store.now(), "files": _as_it_is(folder)}))
    store.log_event(conn, job_id, LET_GO, "You said this draft can be deleted.")
    conn.commit()


def said(done: dict[str, Any]) -> str:
    """What a tidy did, in a sentence or two, or "" for nothing."""
    counts = {place: sum(row["to"] == place for row in done["moved"]) for place in places.PLACES}
    parts = [text for count, text in (
        (counts[places.ARCHIVE], f"{util.plural(counts[places.ARCHIVE], 'application')} archived"),
        (counts[places.IN_PROGRESS], f"{util.plural(counts[places.IN_PROGRESS], 'draft')} moved to in-progress"),
        (counts[places.READY], f"{util.plural(counts[places.READY], 'draft')} moved back to ready"),
        (counts[places.LEAVING], f"{util.plural(counts[places.LEAVING], 'draft')} set to be deleted"),
        (len(done["deleted"]), f"{util.plural(len(done['deleted']), 'draft')} deleted")) if count]
    text = f"Tidied applications: {', '.join(parts)}." if parts else ""
    if done["deleted"]:
        text += f" Deleted: {claude_code.some([row['title'] + ' at ' + row['company'] for row in done['deleted']], NAMED)}."
    reasons = {NOT_WHOLE: "since something inside changed as it moved", FULL: "since the disk is full", STUCK: "since the computer wouldn't move it"}
    left = Counter(reasons.get(row["why"], "being in use") for row in done["skipped"])
    for why, count in left.items():
        text += f" {util.plural(count, 'folder')} left for the next time, {why}."
    return text.strip()


def would(found: dict[str, Any]) -> str:
    """What look() found, as lines to read in a terminal."""
    groups = [("Archive", [row for row in found["moves"] if row["to"] == places.ARCHIVE]),
              ("Move to in-progress", [row for row in found["moves"] if row["to"] == places.IN_PROGRESS]),
              ("Move back to the top, ready to send", [row for row in found["moves"] if row["to"] == places.READY]),
              (f"Set to be deleted in {util.plural(found['days'], 'day')}", [row for row in found["moves"] if row["to"] == places.LEAVING]),
              ("Delete for good", found["delete"]), ("Waiting to be deleted", found["waiting"]), ("Left where it is", found["left"])]
    lines = []
    for title, rows in groups:
        if rows:
            lines += [f"{title}:", *(f"  {row['id']}  {row['company']}: {row['title']}{' (' + row['on'] + ')' if row.get('on') else ''}"
                                     f"{' - ' + row['why'] if row['why'] else ''}" for row in rows)]
    if found["moves"] or found["delete"]:
        lines.append(found["busy"] or "Nothing has changed yet. `pyrite tidy --go` does it.")
    else:
        lines.append("It's tidy. Nothing to move or delete.")
    return "\n".join(lines)


def after_check(conn) -> str:
    """The tidy a board check ends with, unless you've turned it off. It never fails the check. Returns what to say of it.
    The settings are read now, since you may have changed them during a run that took hours."""
    try:
        cfg = store.load_config()
        by_itself = settings(cfg)["by_itself"]
        if by_itself is False or store.IS_EXAMPLE or busy(conn):
            return ""
        if by_itself and agreed(conn):
            return said(run(conn, cfg))
        text = said(run(conn, cfg, delete=[], aside=False)) if by_itself else ""
        found = look(conn, cfg)
        going = len(found["delete"]) + sum(row["to"] == places.LEAVING for row in found["moves"])
        waits = (f"{util.plural(going, 'draft')} for jobs that are over can be cleared away" if by_itself and going else
                 f"{util.plural(len(found['moves']) + len(found['delete']), 'application folder')} can be tidied"
                 if not by_itself and (found["moves"] or found["delete"]) else "")
        return f"{text} {waits}. Look over the list in Profile, under Workspace and backup, and press Tidy now.".strip() if waits else text
    except Exception as err:
        conn.rollback()
        return f"The applications folder couldn't be tidied: {err}"
