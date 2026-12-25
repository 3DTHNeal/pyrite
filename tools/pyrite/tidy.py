"""Tidying the applications folder, so what's at the top of it is what's ready to send.

What you sent goes to applications/archive, a draft still being written or blocked to applications/in-progress, and a
draft for a job you passed on or whose posting closed, never sent, to applications/to-delete. There it waits
`delete_after_days`, so Undo pass, Reopen or a posting that comes back still has its draft, and then it's deleted. The
job itself always stays, with its timeline, so the pass still counts and the posting never comes back as new.

`look()` says what there is to do and `run()` does it. Nothing happens by itself until `by_itself` under [tidy] is on.

What's deleted is only what Pyrite made for an application that never went anywhere. Anything that was ever marked sent,
has a reply, an interview or a person on it, that you edited, or that holds a file Pyrite doesn't write, is archived
instead, and says why (`_more_than_a_draft`). The gaps its notes named are kept for Gaps to answer (gaps.keep_notes).

Safe to stop anywhere. A folder is renamed first and the database told next, in one transaction, and `heal()` finds a
folder whose move wasn't recorded by its name, which no two folders share. One being deleted is renamed out of sight
first, so a stop leaves it either whole, and it goes back, or on record as deleted, and the rest of it goes the next time.
"""
import json
import os
import re
import shutil
import stat
from contextlib import suppress
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from assay import seal

from . import answers, checks, claude_code, drafthold, drafts, fill, gaps, handedit, inuse, outreach, places, prep, store, tracking, util, words, workday

DAYS = places.DAYS
BY_ITSELF, AFTER_DAYS = "tidy.by_itself", "tidy.delete_after_days"
PUT_THERE, DELETED, KEPT = "draft_to_delete", tracking.DRAFT_DELETED, "draft_kept"
EVENTS = (PUT_THERE, DELETED, KEPT)
GOING = ".going-"  # Before a folder's name in to-delete once its deletion has begun.
OVER = ("passed", "closed")
IN_USE = "Something in it is open in another program. Close that, then tidy again."
RUNNING = "Pyrite is working on it now, so it's left for the next time."

# What Pyrite writes in an application's folder, by name. Anything else there is yours.
OURS = {"posting.md", "resume.md", "cover-letter.md", "notes.md", answers.DATA, answers.RECORD, fill.SHEET, fill.SHEET_JSON,
        outreach.DATA, prep.BRIEF, workday.LOG}
OUR_FOLDERS = {checks.SUPERSEDED_FOLDER, "set-aside", ".kept"}
SYSTEM = re.compile(r"\.DS_Store|Thumbs\.db|desktop\.ini|\._.*|.*\.previous\..*|.*\.tmp", re.I)


def settings(cfg: dict[str, Any]) -> dict[str, Any]:
    table = cfg.get("tidy")
    table = table if isinstance(table, dict) else {}
    return {"by_itself": table.get("by_itself") is True, "days": table.get("delete_after_days", DAYS)}


# ---------- Where a folder belongs ----------

def _went_somewhere(conn, job, folder: Path) -> str:
    """Why this is more than a draft nobody saw, or "": it was sent, or marked so once, or someone answered."""
    if job["applied_at"]:
        return "You sent it."
    marked = f"Undid the move to {words.status_name('applied')}"
    if (store._recorded(job, "sent_files") or store.sent_copies(folder) or store.set_aside(folder) or (folder / store.MADE).exists()
            or conn.execute("SELECT 1 FROM events WHERE job_id = ? AND (kind IN ('applied', 'sent_copy') OR kind = ? AND detail LIKE ?)",
                            (job["id"], tracking.UNDONE, f"{marked}%")).fetchone()):
        return "It was marked sent once."
    if (job["status"] not in (*tracking.NOT_SENT, *OVER) or any(job[at] for at in ("response_at", "interview_at", "offer_at"))
            or conn.execute("SELECT 1 FROM rounds WHERE job_id = :id UNION SELECT 1 FROM people WHERE job_id = :id UNION "
                            "SELECT 1 FROM events WHERE job_id = :id AND kind IN (:out, :mail)",
                            {"id": job["id"], "out": store.REACHED_OUT, "mail": store.REPLY_DETECTED}).fetchone()):
        return "It has a reply, an interview or a contact on it."
    return ""


def _is_ours(path: Path) -> bool:
    name = path.name
    if SYSTEM.fullmatch(name):
        return True
    if path.is_symlink():
        return False
    if path.is_dir():
        return name in OUR_FOLDERS
    return name in OURS or bool(path.suffix in (".pdf", ".docx", ".txt") and store.SENT_BUILD.search(path.stem))


def _edited(conn, job, folder: Path) -> bool:
    """Whether you changed the draft yourself: on the dashboard, or in another program since the assay last read it."""
    if drafts.hand_edited(conn, job["id"]):
        return True
    verdict = json.loads(job["check_result"] or "null") or {}
    prints = verdict.get("checked") or (verdict.get("judged_on") or {}).get("files") or {}
    # A document built since, as by a try that failed part way, is no edit, and nor is one that's gone.
    return bool(prints) and any((now := seal.file_digest(folder / name)) and now != prints.get(name) for name in {*prints, "cover-letter.md"})


def _more_than_a_draft(conn, job, folder: Path) -> str:
    """Why the folder of a job that's over is kept rather than deleted, as a sentence, or ""."""
    went = _went_somewhere(conn, job, folder)
    if went:
        return went
    if conn.execute("SELECT 1 FROM events WHERE job_id = ? AND kind = ?", (job["id"], KEPT)).fetchone():
        return "You asked to keep it."
    yours = sorted(path.name for path in folder.iterdir() if not _is_ours(path))
    if yours:
        return f"It has {util.plural(len(yours), 'file')} Pyrite didn't write: {claude_code.some(yours)}."
    return "You edited the draft." if _edited(conn, job, folder) else ""


def _belongs(conn, job, folder: Path) -> tuple[str, str]:
    """The place a job's folder should be in, and why, for one that's archived without being sent."""
    if job["applied_at"]:
        return places.ARCHIVE, ""
    if job["status"] in tracking.NOT_SENT:
        return (places.READY if job["status"] == "ready" else places.IN_PROGRESS), ""
    why = _more_than_a_draft(conn, job, folder)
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


def _claimed(conn) -> dict[str, int]:
    return {str(folder).replace("\\", "/").rstrip("/").lower(): count for folder, count in
            conn.execute("SELECT app_folder, COUNT(*) FROM jobs WHERE app_folder != '' GROUP BY app_folder")}


def busy(conn) -> str:
    """Why nothing can be moved now, or "". A run keeps the path of the folder it's at work in, and one that has Claude
    write was told which others it may not read."""
    going = inuse.going(conn)
    return f"{going}, and it may have a folder in use. Tidy up once it's done." if going else ""


def look(conn, cfg: dict[str, Any], today: date | None = None) -> dict[str, Any]:
    """What a tidy would do now, changing nothing: "moves", each with where "to"; "delete", the drafts whose wait is up;
    "waiting", those in to-delete with the day each goes ("on"); "kept", unsent ones archived, with "why"; and "left",
    ones that stay where they are, with "why"."""
    today, days = today or date.today(), settings(cfg)["days"]
    named, claimed = _your_files(), _claimed(conn)
    found: dict[str, Any] = {"moves": [], "delete": [], "waiting": [], "kept": [], "left": [], "busy": busy(conn), **settings(cfg)}
    for job in conn.execute("SELECT * FROM jobs WHERE app_folder != '' ORDER BY company, title, id").fetchall():
        rel = str(job["app_folder"]).replace("\\", "/").rstrip("/")
        at, folder = places.where(rel), store.ROOT / rel
        if at is None or folder.is_symlink() or not folder.is_dir():
            continue
        row = {"id": job["id"], "company": job["company"], "title": job["title"], "folder": rel, "why": ""}
        to, row["why"] = _belongs(conn, job, folder)
        stays = ("Another job has the same folder." if claimed.get(rel.lower(), 0) > 1 else
                 "profile/search.toml or profile/run-notes.md names it, so it stays where they say." if places.named_in(rel, named) else "")
        if stays:
            if at != to:
                found["left"].append({**row, "why": stays})
            continue
        if to == places.ARCHIVE and row["why"]:
            found["kept"].append(row)
        if at != to:
            found["moves"].append({**row, "to": to})
        elif at == places.LEAVING:
            on = _on(conn, job, days, today)
            due = on is not None and on <= today
            found["delete" if due else "waiting"].append({**row, "on": (on or today + timedelta(days=days)).isoformat(), "since": on is not None})
    return found


# ---------- Moving and deleting ----------

def _record_move(conn, job, rel: str, to: str) -> None:
    files = [to + path[len(rel):] if path.startswith(f"{rel}/") else path for path in json.loads(job["files"] or "[]")]
    conn.execute("UPDATE jobs SET app_folder = ?, files = ? WHERE id = ?", (to, json.dumps(files), job["id"]))


def _said_there(conn, job_id: int, days: int) -> None:
    day = store.local_day(store.now()) + timedelta(days=days)
    store.log_event(conn, job_id, PUT_THERE, f"The job is over and this was never sent, so its draft goes on {day:%B} {day.day}. "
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


def _move(conn, job, rel: str, place: str, days: int) -> None:
    old = store.ROOT / rel
    (store.ROOT / place).mkdir(parents=True, exist_ok=True)
    # Free everywhere but where it is, so heal() can always tell a folder by its name.
    others = tuple(each for each in places.PLACES if each != places.where(rel))
    to = f"{place}/{places.free_name(store.ROOT, old.name, others)}"
    new = store.ROOT / to
    os.rename(old, new)
    try:
        _record_move(conn, job, rel, to)
        if place == places.LEAVING:
            _said_there(conn, job["id"], days)
        conn.commit()
    except BaseException:
        conn.rollback()
        _put_back(old, new)
        raise
    _fix_sheet(old, new)


def _record_deleted(conn, job, folder: Path) -> None:
    posting = job["description"] or checks.saved_posting(folder)
    conn.execute("UPDATE jobs SET app_folder = '', files = '[]', check_result = '', undo = NULL, description = ? WHERE id = ?", (posting, job["id"]))
    conn.execute("DELETE FROM meta WHERE key = ?", (handedit._key(job["id"]),))
    store.log_event(conn, job["id"], DELETED, "Its draft was deleted, since the job was over and it was never sent. The job stays here.")


def _remove(folder: Path) -> None:
    """Delete a folder for good. What's open in another program goes the next time."""
    def writable(function, path, _err):
        with suppress(OSError):
            os.chmod(path, stat.S_IREAD | stat.S_IWRITE | stat.S_IEXEC)
            function(path)
    shutil.rmtree(folder, onerror=writable)


def _delete(conn, job, rel: str) -> None:
    old = store.ROOT / rel
    going = old.with_name(GOING + old.name)
    gaps.keep_notes(store.ROOT, job["id"], old)  # First: kept twice they count once, and lost they're gone.
    os.rename(old, going)
    try:
        _record_deleted(conn, job, going)
        conn.commit()
    except BaseException:
        conn.rollback()
        _put_back(old, going)
        places.drop_gaps(store.ROOT, job["id"])
        raise
    _remove(going)


def heal(conn) -> int:
    """Put right what a tidy that was stopped, or an older database put back, left: a job whose folder isn't where its row
    says is given the one with its name in another place, unless another job has that. Returns how many were. Then what a
    deletion left goes."""
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")  # So it never takes a move another tidy is half way through for one that was stopped.
    claimed, moved = _claimed(conn), []
    for job in conn.execute("SELECT * FROM jobs WHERE app_folder != ''").fetchall():
        rel = str(job["app_folder"]).replace("\\", "/").rstrip("/")
        at = places.where(rel)
        if at is None or (store.ROOT / rel).exists():
            continue
        name = rel.rpartition("/")[2]
        going = store.ROOT / places.LEAVING / f"{GOING}{name}"
        if going.is_dir():
            with suppress(OSError):  # Open in another program, it goes back the next time.
                os.rename(going, going.with_name(name))
        there = [f"{place}/{name}" for place in places.PLACES if (store.ROOT / place / name).is_dir()]
        there = [path for path in there if path.lower() not in claimed]
        if len(there) != 1:
            continue
        _record_move(conn, job, rel, there[0])
        moved.append((store.ROOT / rel, store.ROOT / there[0]))
    leaving = store.ROOT / places.LEAVING
    named = {str(path).lower() for path in (store.ROOT / f"{places.LEAVING}/{GOING}{rel.rpartition('/')[2]}" for rel in _claimed(conn))}
    left = [path for path in leaving.glob(f"{GOING}*") if str(path).lower() not in named] if leaving.is_dir() else []
    conn.commit()
    for old, new in moved:
        _fix_sheet(old, new)
    for path in left:
        _remove(path)
    return len(moved)


def run(conn, cfg: dict[str, Any], today: date | None = None, delete: list[int] | None = None, move: bool = True) -> dict[str, Any]:
    """Do what look() says, a folder at a time. `delete` names the drafts in to-delete to delete, waited or not, as the
    page showed them; without it, those whose wait is up. Without `move`, nothing else is touched. Returns the rows "moved", "deleted" and "skipped", with why.
    Raises ValueError, having done nothing, in the demo and while a run is going."""
    if store.IS_EXAMPLE:
        raise ValueError("This is the demo, so there's nothing of yours to tidy.")
    conn.commit()
    why = busy(conn)
    if why:
        raise ValueError(why)
    heal(conn)
    found, days = look(conn, cfg, today), settings(cfg)["days"]
    going = found["delete"] if delete is None else [row for row in [*found["delete"], *found["waiting"]] if row["id"] in delete]
    done: dict[str, Any] = {"moved": [], "deleted": [], "skipped": []}
    for row in [*found["waiting"], *found["delete"]]:
        if not row["since"] and row not in going:  # Nothing says when it was put there, so its wait starts now.
            _said_there(conn, row["id"], days)
            conn.commit()
    for row in [*(found["moves"] if move else ()), *going]:
        to = row.get("to", "")
        try:
            with drafthold.holding(conn, row["id"], drafthold.CHECK):
                conn.execute("BEGIN IMMEDIATE")  # So nothing moves the job between this look at it and the record.
                job = store.get_job(conn, row["id"])
                folder = store.ROOT / row["folder"]
                if job["app_folder"] != row["folder"] or _belongs(conn, job, folder)[0] != (to or places.LEAVING):
                    conn.rollback()  # You moved it on since.
                    continue
                if to:
                    _move(conn, job, row["folder"], to, days)
                else:
                    _delete(conn, job, row["folder"])
        except drafthold.Held:
            done["skipped"].append({**row, "why": RUNNING})
        except OSError:
            conn.rollback()
            done["skipped"].append({**row, "why": IN_USE})
        else:
            done["moved" if to else "deleted"].append(row)
    return done


def keep(conn, job_id: int) -> None:
    """Keep a draft that's waiting to be deleted: the next tidy archives it."""
    job = store.get_job(conn, job_id)
    if places.where(job["app_folder"] or "") != places.LEAVING:
        raise ValueError("Only a draft that's waiting to be deleted can be kept. This one isn't.")
    store.log_event(conn, job_id, KEPT, "You asked to keep this draft.")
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
    if done["skipped"]:
        text += f" {util.plural(len(done['skipped']), 'folder')} left for the next time, being in use."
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


def after_check(conn, cfg: dict[str, Any]) -> str:
    """The tidy a board check ends with, once you've turned it on. It never fails the check. Returns what to say of it."""
    if not settings(cfg)["by_itself"] or store.IS_EXAMPLE or busy(conn):
        return ""
    try:
        return said(run(conn, cfg))
    except Exception as err:
        conn.rollback()
        return f"The applications folder couldn't be tidied: {err}"
