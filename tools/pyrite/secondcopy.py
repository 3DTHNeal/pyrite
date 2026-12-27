"""A copy of each backup in a second folder you name, such as one on another drive: `second_folder` under [backup] in
search.toml, off until it's there.

A copy in data/backups is lost with this computer, so each backup you or the pan makes goes to the second folder too,
with profile/, applications/ and what you decided that's kept in data/ in a zip beside it, which are as hard to replace.
Put back reads the database alone: the zip is for unzipping by hand.

The first is made and kept whatever becomes of the second. The second folder can be missing, full, read-only or on a
drive that has stopped answering, so every touch of it happens on a thread of its own with a limit on how long
anything waits, and a failure is kept in data/second-backup.json, as one plain sentence, until a copy gets there.

Copies go in a folder of this workspace's own inside the one named, with a small marker file that says whose it is.
Only that folder is written to, and only its older copies are ever deleted, so two workspaces can share a second
folder, and copies someone put there by hand are left alone. The folder named is never made: a drive that isn't plugged
in often leaves nothing, or an empty folder, where it goes, and a copy made there would be on this disk after all.
"""
import errno
import json
import os
import re
import shutil
import sqlite3
import threading
import uuid
import zipfile
from collections.abc import Callable, Iterable
from contextlib import closing, suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple

from . import backup, places, store, util

SETTING = "backup.second_folder"
# What this computer knows of the second folder: this workspace's id there, the folder its copies are in, when the
# last one got there and why the last try failed. Beside the database rather than in it, so a Put back leaves it be.
STATE = Path("data") / "second-backup.json"
MARKER = "pyrite-workspace.json"
PREFIX = "pyrite-backups-"
THREAD = "pyrite-second-copy"
# How long a person waits on the second folder, and how long a pan does once it's finished.
SECONDS = 60
PAN_SECONDS = 300
MAX_CHARS = 1000
FULL = {errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)}
# The zip beside a backup is its name with this in place of .db. Fewer are kept than of the backups, since they're larger.
FILES = "-files.zip"
KEEP_FILES = 3
FOLDERS = ("profile", "applications")
# What you decided that's in data/ rather than the database: the warnings you allowed, the gaps you answered, the unsupported
# lines you reviewed, and each profile file as it was before a save. Named one by one, since the rest of data/ is this
# computer's own, can be looked up again or is a login: a test fails for a new file there until it's said which it is (#793).
DECISIONS = ("data/allowed-findings.json", "data/gap-answers.json", "data/unenforced-reviewed.json", "data/history")
# The same in words, for where the zip is named. The Workspace section says it too, and a test holds the two together.
DECIDED = "warnings you allowed, answers to gaps, lines you reviewed and earlier text of your profile files"
# The file a lost disk costs most, so the newest zip that has it is kept, however many without it come after (#693), as is
# the newest with each file you sent (#720).
FACT_BANK = "profile/facts.md"
NO_FACT_BANK = (f"The zip has no fact bank, since {FACT_BANK} is missing or empty here. The last zip that has it, if there "
                "is one, is kept. Put the file back, then back up again.")
# Logins, which have no business on another drive, and what editors, Word and a save leave behind.
LEFT_OUT = re.compile(r".*\.env|.*\.previous\..*|~\$.*|.*\.tmp|.*\.partial.*", re.I | re.S)
REFUSED = {errno.EACCES, errno.EPERM, errno.EROFS}

_lock = threading.Lock()
_going: dict[str, threading.Thread] = {}


class Failed(ValueError):
    """Why the second folder couldn't be used, as one plain sentence or two."""


class Silent(Failed):
    """The second folder didn't answer in time."""


# ---------- The folder named ----------

def config() -> dict[str, Any]:
    """search.toml for the second folder's sake alone, or nothing when it can't be read: a mistake in it is said by
    everything else, and is no reason to stop a backup or a Put back."""
    try:
        return store.read_config(store.CONFIG_PATH)
    except (OSError, ValueError, SystemExit):
        return {}


def named(cfg: dict[str, Any]) -> str:
    """The second folder as search.toml names it, or "" for none."""
    table = cfg.get("backup")
    value = table.get("second_folder") if isinstance(table, dict) else None
    return value.strip() if isinstance(value, str) else ""


def problems(cfg: dict[str, Any]) -> list[str]:
    table = cfg.get("backup")
    if table is None:
        return []
    if not isinstance(table, dict):
        return ["[backup] needs to be a table, with second_folder under it."]
    value = table.get("second_folder", "")
    return [] if isinstance(value, str) else [f"second_folder under [backup] is {json.dumps(value, default=str)}, which "
                                              "needs to be a folder's path in quotes."]


def _path(folder: str) -> Path:
    try:
        return Path(folder).expanduser()
    except RuntimeError as err:  # "~someone" on a system that can't say where that is.
        raise Failed(f"{folder} isn't a path Pyrite can read. Give the folder's whole path.") from err


def _holds(outer: Path, inner: Path) -> bool:
    """Whether `inner` is `outer` or anywhere in it, whatever links or letter case either is written with."""
    inner = inner.resolve()
    if outer.resolve() in (inner, *inner.parents):
        return True
    for at in (inner, *inner.parents):
        with suppress(OSError):
            if at.samefile(outer):
                return True
    return False


def _usable(root: Path, folder: str) -> Path:
    """The folder named, once it's one a copy could go in. Touches the disk, so it's only called within _within()."""
    path = _path(folder)
    if not path.is_absolute():
        raise Failed("Give the folder's whole path, such as D:\\Backups or /media/usb.")
    if _holds(root, path):
        raise Failed(f"{folder} is inside your workspace, so it would be lost with it. Name a folder on another drive.")
    if _holds(store.CODE_ROOT, path):
        raise Failed(f"{folder} is inside Pyrite's own folder, which is no place for your data. Name one outside it.")
    if not path.exists():
        raise Failed(f"{folder} isn't there. If it's on a drive, plug it in.")
    if not path.is_dir():
        raise Failed(f"{folder} is a file, not a folder.")
    return path


def _plainly(err: OSError, folder: str) -> str:
    """An error from the disk, in words."""
    if err.errno in FULL:
        return f"{folder} is full."
    if err.errno in REFUSED:
        return f"Pyrite can't write in {folder}."
    if err.errno == errno.ENOENT:
        return f"{folder} went away. If it's on a drive, plug it in."
    return f"{folder} couldn't be used: {err.strerror or type(err).__name__}."


def _within(seconds: float, folder: str, work: Callable[[], Any], note: Callable[..., None] | None = None) -> Any:
    """What `work` returns, on a thread of its own, or Silent if it hasn't answered in time, since a call into a drive
    that has gone can wait for ever. One thread per folder at a time, so a dead drive never gathers more of them.
    `note` keeps what's worth keeping once nothing waits any more: error= as the waiting stops, then, if the answer
    comes after all, what's in it, always in that order."""
    silent = f"{folder} didn't answer within {max(1, round(seconds))} second{'' if round(seconds) <= 1 else 's'}."
    done: dict[str, Any] = {}
    deadline = datetime.now().timestamp() + seconds

    def run() -> None:
        try:
            done["value"] = work()
        except OSError as err:
            done["error"] = Failed(_plainly(err, folder))
        except Exception as err:
            done["error"] = err
        with _lock:
            done["over"] = True
            if done.get("left") and note and "value" in done:
                note(**done["value"])

    with _lock:
        before = _going.get(folder)
    if before is not None and before.is_alive():
        before.join(seconds)
        if before.is_alive():
            raise Silent(silent)
    thread = threading.Thread(target=run, name=THREAD, daemon=True)
    with _lock:
        _going[folder] = thread
    thread.start()
    thread.join(max(0.0, deadline - datetime.now().timestamp()))
    with _lock:
        if not done.get("over"):
            done["left"] = True
            if note:
                note(error=silent)
            raise Silent(silent)
    if "error" in done:
        raise done["error"]
    return done["value"]


# ---------- What's kept about it here ----------

class Gone(NamedTuple):
    """A job you've sent, and its folder, whose copy of what you sent may be missing here."""
    job: int
    folder: str

    @property
    def named(self) -> str:
        """What's kept of one you said is meant to be gone (#734). By both, since a new application can take a folder's
        name, and not by the folder's place, which a tidy changes."""
        return f"{self.job}:{self.folder.rpartition('/')[2]}"


def _state(root: Path) -> dict[str, Any]:
    try:
        found = json.loads((root / STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _keep(root: Path, **changed: Any) -> None:
    """Note something about the second folder. Never raises: what's noted is only for saying how it went."""
    with suppress(OSError):
        util.write_atomic(root / STATE, json.dumps({**_state(root), **changed}, indent=1, ensure_ascii=False) + "\n")


def _begun(root: Path, folder: str, now: datetime) -> dict[str, Any]:
    """The state for the folder named now. Another folder than last time starts over, with the same id and what you said is
    meant to be gone."""
    state = _state(root)
    if state.get("folder") != folder or not state.get("id"):
        state = {"id": state.get("id") or uuid.uuid4().hex, "folder": folder, "since": now.isoformat(), "place": "",
                 "name": "", "at": "", "whole": "", "whole_zip": "", "error": "", "gone": [], "meant": state.get("meant") or []}
        with suppress(OSError):
            util.write_atomic(root / STATE, json.dumps(state, indent=1, ensure_ascii=False) + "\n")
    return state


def has_one(root: Path) -> bool:
    """Whether a copy of this workspace's database ever reached a second folder, by what's kept here."""
    return bool(_state(root).get("at"))


def about(root: Path, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """What the Workspace section shows of the second folder: which it is, when the newest copy there was made, when the
    newest with a whole zip was, why the last try failed, if it did, and the folders it missed what you sent in. Reads only
    what's kept here, never the folder, which may not answer."""
    folder = named(config() if cfg is None else cfg)
    state = _state(root) if folder else {}
    if state.get("folder") != folder:
        state = {}
    return {"folder": folder, "at": str(state.get("at") or ""), "whole": str(state.get("whole") or ""),
            "error": str(state.get("error") or ""),
            "gone": [{"job": job, "folder": folder} for job, folder in state.get("gone") or []] if state.get("error") else []}


def meant_to_be_gone(root: Path, job: Any, folder: Any) -> None:
    """You deleted what you sent for a job on purpose, so no zip is said to miss it again. The last zip that has it stays."""
    state = _state(root)
    found = next((Gone(*entry) for entry in state.get("gone") or [] if entry == [job, folder]), None)
    if found is None:
        raise ValueError("That was settled already, or it's back. Back up again to see.")
    _keep(root, gone=[entry for entry in state["gone"] if entry != [job, folder]],
          meant=sorted({*(state.get("meant") or []), found.named}))


def behind(root: Path, cfg: dict[str, Any], now: datetime) -> str:
    """What to say once no copy, or none with a whole zip, has reached the second folder for backup.FRESH_DAYS, or ""
    while there's nothing to: a drive you plug in now and then isn't a fault each day it's away."""
    folder = named(cfg)
    state = _state(root)
    if not folder or state.get("folder") != folder:
        return ""
    try:
        last, whole = (datetime.fromisoformat(state.get(key) or state["since"]) for key in ("at", "whole"))
    except (KeyError, TypeError, ValueError):
        return ""
    why = f" {state['error']}" if state.get("error") else ""
    for at, what in ((last, "newest backup"), (whole, "last whole zip of profile/ and applications/")):
        if at - now > backup.AHEAD:  # Made while the clock was ahead, so it says nothing of how long ago.
            return f"The {what} in your second folder is dated {at:%b} {at.day}, {at.year}, ahead of this computer's clock.{why}"
    limit = timedelta(days=backup.FRESH_DAYS)
    if now - last > limit:
        return (f"The newest backup in your second folder is from {last:%b} {last.day}.{why}" if state.get("at")
                else f"No backup has reached your second folder.{why}")
    if now - whole > limit:
        return (f"The last whole zip of profile/ and applications/ in your second folder is from {whole:%b} {whole.day}.{why}"
                if state.get("whole") else f"Your second folder has no whole zip of profile/ and applications/.{why}")
    return ""


# ---------- Copying there ----------

def _is_ours(place: Path, own: str) -> bool:
    return bool(own) and _marker(place).get("id") == own


def _marker(place: Path) -> dict[str, Any]:
    try:
        found = json.loads((place / MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _place(root: Path, path: Path, state: dict[str, Any]) -> Path:
    """This workspace's own folder in the second folder, made the first time. One it had before that isn't there now
    means the folder is an empty stand-in for a drive that's away, or was cleared, so nothing is made in it."""
    if state["place"]:
        place = path / state["place"]
        if not _is_ours(place, state["id"]):
            raise Failed(f"This workspace's backups aren't in {state['folder']} any more. If it's on a drive, plug it "
                         "in. If you moved them, save the folder again.")
        return place
    name = PREFIX + (re.sub(r"[^A-Za-z0-9_-]+", "-", root.resolve().name).strip("-")[:40] or "workspace")
    for number in range(1, 1000):
        place = path / (name if number == 1 else f"{name}-{number}")
        if _is_ours(place, state["id"]):
            return place
        try:
            os.mkdir(place, 0o700)
        except FileExistsError:
            if not place.is_dir() or any(place.iterdir()):
                continue  # Another workspace's of the same name, or anything else: never written to.
        try:
            (place / MARKER).write_text(json.dumps({"id": state["id"], "workspace": root.resolve().name}) + "\n", encoding="utf-8")
        except OSError:  # As on a full drive. Left there, it would look like another's, and each try would make one more.
            with suppress(OSError):
                (place / MARKER).unlink(missing_ok=True)
                place.rmdir()
            raise
        return place
    raise Failed(f"{state['folder']} holds too many folders named {name}.")


def _copy(source: Path, target: Path) -> None:
    """One file, whole or not at all: under a name of its own first, and on the disk before it takes the real one."""
    partial = target.with_name(f"{target.name}.partial-{uuid.uuid4().hex[:8]}")
    try:
        shutil.copyfile(source, partial)
        with open(partial, "r+b") as file:
            os.fsync(file.fileno())
        if partial.stat().st_size != source.stat().st_size:
            raise Failed(f"The copy in {target.parent} came out short, so it wasn't kept.")
        os.replace(partial, target)
    finally:
        with suppress(OSError):
            partial.unlink(missing_ok=True)


def _sent_files(database: Path, root: Path | None = None) -> dict[str, Gone]:
    """The copies kept of what was sent, as a backup has them on record: each file's path, with its job and folder. None
    when it can't be read, since a zip is made whatever the record says. A folder that was tidied into another place since
    the backup is given as it is now."""
    root = root or store.ROOT
    now = {path.name: path.relative_to(root).as_posix() for path in places.folders(root)}
    found: dict[str, Gone] = {}
    try:
        with closing(sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro&immutable=1", uri=True)) as conn:
            for job, folder, files in conn.execute("SELECT id, app_folder, sent_files FROM jobs WHERE app_folder LIKE 'applications/%' AND sent_files != ''"):
                if places.where(folder) and not (root / folder).is_dir():
                    folder = now.get(folder.rpartition("/")[2], folder)
                with suppress(ValueError):
                    names = json.loads(files)
                    found.update((f"{folder}/{store.SENT_FOLDER}/{name}", Gone(job, folder)) for name in (names if isinstance(names, dict) else ())
                                 if not LEFT_OUT.fullmatch(name))
    except (sqlite3.Error, OSError):
        return {}
    return found


def _kept(packed: zipfile.ZipFile, sent: Iterable[str]) -> set[str]:
    """What a zip has of the things that can't be made again: the fact bank, each of the `sent` files, and anything of
    applications/ at all."""
    names = {info.filename for info in packed.infolist() if info.file_size}
    return ({FACT_BANK, *sent} & names) | ({"applications/"} if any(name.startswith("applications/") for name in names) else set())


def _kept_in(path: Path, sent: Iterable[str]) -> set[str]:
    """The same of a zip there. One that isn't a whole zip has nothing."""
    try:
        with zipfile.ZipFile(path) as packed:
            return _kept(packed, sent)
    except (zipfile.BadZipFile, FileNotFoundError):
        return set()


def _pack(root: Path, target: Path, sent: dict[str, Gone], meant: Iterable[str] = ()) -> tuple[str, list[Gone]]:
    """profile/, applications/ and DECISIONS in one zip, or none at all. Returns what's missing from it, as a sentence, or ""
    when it's whole: a file or folder that couldn't be read, such as one another program has locked, the fact bank, or one of
    the `sent` files, with the jobs those are of. One you `meant` to be gone isn't missing. One never takes the place of one
    that has any of those it doesn't. A link is passed over, since it may lead out of the workspace."""
    partial = target.with_name(f"{target.name}.partial-{uuid.uuid4().hex[:8]}")
    unread: list[str] = []

    def shut(err: OSError) -> None:
        if not isinstance(err, FileNotFoundError):  # No applications/ yet, or a folder gone since its parent was listed.
            name = Path(err.filename).relative_to(root).as_posix() + "/" if err.filename else "part of a folder"
            unread.append(name.encode(errors="replace").decode())
    try:
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as packed:
            for top in (*FOLDERS, *DECISIONS):
                at = root / top
                for folder, inner, names in [(str(at.parent), [], [at.name])] if at.is_file() else os.walk(at, onerror=shut):
                    inner[:] = sorted(name for name in inner if name != ".git")
                    for name in sorted(names):
                        path = Path(folder) / name
                        if LEFT_OUT.fullmatch(name) or path.is_symlink():
                            continue
                        rel = path.relative_to(root).as_posix()
                        try:
                            rel.encode()
                            info, data = zipfile.ZipInfo.from_file(path, rel, strict_timestamps=False), path.read_bytes()
                        except FileNotFoundError:
                            continue  # Gone since the folder was listed, as a run's own working files go.
                        except (OSError, UnicodeError):  # Or a name that isn't text, which a zip can't hold.
                            unread.append(rel.encode(errors="replace").decode())
                            continue
                        packed.writestr(info, data, zipfile.ZIP_DEFLATED)
            kept = _kept(packed, sent)
        if not target.is_file() or _kept_in(target, sent) <= kept:
            os.replace(partial, target)
    finally:
        with suppress(OSError):
            partial.unlink(missing_ok=True)
    if unread:
        more = f" and {len(unread) - 1} more" if len(unread) > 1 else ""
        return (f"The zip there is missing {unread[0]}{more}, which couldn't be read. If it's open in another program, close "
                "it, then back up again."), []
    gone = sorted({of for path, of in sent.items() if path not in kept and of.named not in meant}, key=lambda of: (of.folder, of.job))
    more = f" and {len(gone) - 1} more" if len(gone) > 1 else ""
    no_sent = (f"The zip doesn't have what you sent for {len(gone)} job{'' if len(gone) == 1 else 's'}, in {gone[0].folder}/{more}, since it's "
               "missing or empty here. The last zip that has it, if there is one, is kept. Put it back, then back up again.") if gone else ""
    return " ".join(filter(None, ["" if FACT_BANK in kept else NO_FACT_BANK, no_sent])), gone


def _clear_zips(place: Path, newest: str, whole: str, sent: dict[str, Gone]) -> None:
    """Delete the zips beyond the newest few, counting `newest`, the one just made, first whatever its date says. Never the
    newest that has the fact bank, any one of the `sent` files or anything of applications/ (#720), nor `whole`, the last
    that had everything. Nothing is deleted when one can't be read now, since it may be the only one that has it."""
    dated = backup.newest_first([{"path": path, "at": at.isoformat()} for path in place.glob(f"pyrite-*{FILES}")
                                 if (at := backup.made_at(path.name.removesuffix(FILES) + ".db"))])
    zips = sorted((found["path"] for found in dated), key=lambda path: path.name != newest)
    if len(zips) <= KEEP_FILES:
        return
    with suppress(OSError):
        had: set[str] = set()
        spare = []
        for path in zips:
            kept = _kept_in(path, sent)
            if kept - had:
                spare.append(path)
                had |= kept
        for old in zips[KEEP_FILES:]:
            if old not in spare and old.name != whole:
                with suppress(OSError):
                    old.unlink()


def _bring(root: Path, state: dict[str, Any], newest: dict[str, Any]) -> dict[str, Any]:
    """Copy the newest backup to this workspace's folder there, unless it has it, with the zip of the files beside it,
    then delete the older ones beyond what's kept. Nothing is deleted before the new one is whole."""
    path = _usable(root, state["folder"])
    place = _place(root, path, state)
    backup.clear_unfinished(place)
    target = place / newest["name"]
    if not target.is_file():
        _copy(root / backup.FOLDER / newest["name"], target)
    found = backup.copies_in(place)
    for daily, most in ((False, backup.KEEP), (True, backup.KEEP_DAILY)):
        names = [copy["name"] for copy in found if copy["daily"] == daily and not copy["auto"]]
        names.sort(key=lambda name: name != newest["name"])  # The one just sent is the newest, whatever its date says.
        for old in backup.given_way(place, names, most):
            with suppress(OSError):
                (place / old).unlink()
    done = {"place": place.name, "name": newest["name"], "at": newest["at"]}
    _keep(root, **done)  # Before the files, so a database that got there counts whatever becomes of them.
    files, missing = target.with_name(target.stem + FILES), ""
    gone: list[Gone] = []
    sent = _sent_files(root / backup.FOLDER / newest["name"], root)
    if not files.is_file() or state.get("whole_zip") != files.name:
        try:
            missing, gone = _pack(root, files, sent, state.get("meant") or ())
        except OSError as err:
            raise Failed(f"The zip wasn't made. {_plainly(err, state['folder'])}") from err
    whole = {"whole": newest["at"], "whole_zip": files.name} if not missing else {}
    _clear_zips(place, files.name, whole.get("whole_zip") or state.get("whole_zip") or "", sent)
    return {**done, **whole, "error": missing, "gone": [[*of] for of in gone]}


def send(root: Path, cfg: dict[str, Any], wait: float = SECONDS, now: datetime | None = None,
         made: dict[str, Any] | None = None) -> dict[str, Any]:
    """Copy the newest backup, or the one just `made`, to the second folder: {"state": "off", "nothing" (there's no backup
    yet), "copied" or "failed", "said"}. Never raises, since the backup here has been made already, and never waits longer than `wait`.
    The copies Pyrite makes before a change of its own stay here: they're for undoing it, not for a lost disk."""
    folder = named(cfg)
    if not folder or root.resolve() == store.EXAMPLE_ROOT:
        return {"state": "off", "said": ""}
    try:
        state = _begun(root, folder, now or datetime.now(UTC))
        newest = made or next((copy for copy in backup.copies(root, now) if not copy["auto"]), None)
        if newest is None:
            return {"state": "nothing", "said": f"The next backup is copied to {folder} too."}
        found = _within(wait, folder, lambda: _bring(root, state, newest), note=lambda **value: _keep(root, **value))
        _keep(root, **found)
        if found["error"]:
            return {"state": "failed", "said": found["error"]}
        return {"state": "copied", "said": f"Copied it to {folder} too, with profile/, applications/ and what you decided in a zip: {DECIDED}."}
    except Silent as err:
        return {"state": "failed", "said": str(err)}
    except Exception as err:
        said = str(err) if isinstance(err, Failed) else f"{folder} couldn't be used: {err}"
        _keep(root, error=said)
        return {"state": "failed", "said": said}


# ---------- Naming it ----------

def _wanted(root: Path, raw: Any) -> str:
    """The folder as the page sent it, once it can be used, or ValueError saying what's wrong with it."""
    if not isinstance(raw, str):
        raise ValueError("Give the folder's path as text.")
    text = raw.strip()
    if len(text) > 1 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()  # As Windows' Copy as path gives it.
    if not text:
        return ""
    if re.search(r"[\x00-\x1f\x7f]", text):
        raise ValueError("A folder's path is one line.")
    if len(text) > MAX_CHARS:
        raise ValueError(f"That path is too long: it can be at most {MAX_CHARS} characters.")

    def look() -> None:
        path = _usable(root, text)
        if (path / MARKER).is_file():
            raise Failed(f"{text} is one workspace's own backups. Name the folder it's in.")
    _within(SECONDS, text, look)
    return text


def save(body: dict[str, Any]) -> dict[str, Any]:
    """Name the second folder, or none with "", in search.toml. Saving the one named already starts over there."""
    from . import options  # Here, since it reaches much of Pyrite and this is reached early.

    if store.IS_EXAMPLE:
        raise ValueError("This is the demo, so there's nothing of yours to back up.")
    folder = _wanted(store.ROOT, body.get("folder"))
    saved = options.save({"version": body.get("version"), "values": {SETTING: folder}},
                         where="under Workspace and backup")
    _keep(store.ROOT, folder="")  # The next copy begins again there, looking for this workspace's own folder first.
    return saved


# ---------- Putting one back ----------

def _look(root: Path, folder: str) -> list[dict[str, Any]]:
    path = _usable(root, folder)
    own = _state(root).get("id")
    found = []
    for place in path.iterdir():
        marker = _marker(place) if place.name.startswith(PREFIX) else {}
        if marker:
            found += [{**copy, "workspace": str(marker.get("workspace") or place.name), "mine": marker.get("id") == own,
                       "place": place.name} for copy in backup.copies_in(place)]
    return sorted(backup.newest_first(found), key=lambda copy: not copy["mine"])


def there(cfg: dict[str, Any], root: Path | None = None, wait: float = SECONDS) -> list[dict[str, Any]]:
    """Every workspace's backups in the second folder, this one's first, newest first, each as backup.copies() gives
    it with the workspace it's from. After a lost disk, the old workspace's are another's to the new one."""
    root = root or store.ROOT
    folder = named(cfg)
    return _within(wait, folder, lambda: _look(root, folder)) if folder else []


def fetch(root: Path, cfg: dict[str, Any], name: Any, wait: float = SECONDS) -> None:
    """Copy a backup that's only in the second folder into data/backups, so backup.restore() can put it back. Does
    nothing for one that's here already, or a name that isn't a backup's, which restore() refuses itself."""
    folder = named(cfg)
    if not folder or not isinstance(name, str) or not backup.NAME.fullmatch(name) or (root / backup.FOLDER / name).is_file():
        return

    def bring() -> None:
        found = next((copy for copy in _look(root, folder) if copy["name"] == name), None)
        if found:
            (root / backup.FOLDER).mkdir(parents=True, exist_ok=True)
            _copy(_path(folder) / found["place"] / name, root / backup.FOLDER / name)
    _within(wait, folder, bring)
