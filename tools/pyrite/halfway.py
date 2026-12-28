"""Put the code folder right when git couldn't move all of it to a newer Pyrite: a file was held by another program, git was
stopped, or the computer went off partway.

update.py calls begin() before git moves anything. It leaves a marker in the .git folder, and a copy of this file beside it.
The marker goes once the code is whole again, so one that's still there with nobody holding the lock means an update was cut
off. The next start of Pyrite runs that copy before it imports anything else, since the package may be half old and half new
(tools/pyrite.py, and the launchers in case that file is itself the one missing), and so does the next look for an update.

What was under way decides the end: git moves HEAD last, so the code goes to whichever commit HEAD is at, almost always the
one the update started from. A file is only ever written or deleted when what's in it is the other commit's, byte for byte,
or the beginning of either's, as git leaves one it was cut off writing. Anything else is somebody's own and stays as it is.

A mend that can't be made never keeps Pyrite from starting while its code still loads: it says what it found and starts. It
refuses only code that doesn't load, and says how to get Pyrite again without git.

Standard library only, with nothing imported from Pyrite. at_start(), run by an older or a newer tools/pyrite.py than this one,
and the marker's name and place are a promise to every copy out there.
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import IO, Any

FOLDER, MARKER, FINISH, LOCK, SAID = "pyrite-update", "marker.json", "finish.py", "lock", "cut-off.txt"
GIT_SECONDS = 600
# How long a start waits for an update that another Pyrite is doing now, and for a git still running from one that was cut off.
UPDATE_WAIT, GIT_WAIT = 120, 60
# What git holds while it moves the code, as `git rev-parse --git-path` takes them.
GIT_LOCKS = ("index.lock", "HEAD.lock", "ORIG_HEAD.lock", "refs/heads/main.lock", "config.lock")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
NOWHERE = "0" * 40
LINK = "120000"


# What's true until it's put right, wherever that's said: of files seen to be the other commit's, and with nothing seen.
HALF = "Part of Pyrite's code is the newer one's, and it can't be put right yet."
MAYBE = "Some of Pyrite's code may be the newer one's, and that can't be checked or put right yet."
# For someone who has never used git.
WAY_OUT = ("get Pyrite again into a new folder, as https://github.com/3DTHNeal/pyrite#get-pyrite says, copy the file .pyrite-home into it "
           "if there is one here, and start that one. Your job search isn't kept in this folder, so none of it is lost.")
# Set to the marker a start has tried and gone on without, so that the same start doesn't try and say it all again.
TRIED = "PYRITE_CUT_OFF_TRIED"


class Stuck(Exception):
    """Why the code can't be put right yet, and what to do. `half` is whether part of it is known to be the other commit's, and
    `hopeless` that trying again can't help, since git no longer has what it needs."""

    def __init__(self, why: str, half: bool = False, hopeless: bool = False):
        super().__init__(why)
        self.half, self.hopeless = half, hopeless


def whats_true(err: Exception) -> str:
    """What to say of the code after this kept it from being put right."""
    return HALF if isinstance(err, Stuck) and err.half else MAYBE


def folder(repo: Path) -> Path:
    """Where the marker is kept: in the .git folder, which a linked worktree's .git file names."""
    git = repo / ".git"
    if git.is_file():
        git = repo / git.read_text(encoding="utf-8").partition(":")[2].strip()
    return git / FOLDER


def pending(repo: Path) -> bool:
    """Whether an update has begun to move the code and hasn't finished. held() tells one under way from one cut off."""
    try:
        return (folder(repo) / MARKER).is_file()
    except (OSError, ValueError):
        return False


def _git(repo: Path, *args: str, given: bytes = b"") -> bytes:
    try:
        done = subprocess.run(["git", *args], cwd=repo, input=given, capture_output=True, timeout=GIT_SECONDS, creationflags=NO_WINDOW,
                              env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except FileNotFoundError:
        raise Stuck("git, which it needs for that, can't be found. Install it from git-scm.com.") from None
    except (OSError, subprocess.TimeoutExpired) as err:
        raise Stuck(f"git couldn't be run: {err}.") from None
    if done.returncode != 0:
        said = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise Stuck(f"git {args[0]} says: {said[0] if said else 'nothing'}")
    return done.stdout


def _lock(file: IO[bytes]) -> bool:
    """Take the lock on this open file, which the system lets go of however its process ends. False when another has it."""
    try:
        if sys.platform == "win32":
            import msvcrt

            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (BlockingIOError, PermissionError):
        return False
    except OSError:
        return True  # A drive that has no locks. Going without one is what every update did before.
    return True


@contextmanager
def held(repo: Path, wait: float = 0) -> Iterator[None]:
    """Hold the one lock on moving this folder's code. Raises Stuck when another Pyrite still has it after `wait` seconds."""
    place = folder(repo)
    place.mkdir(exist_ok=True)
    until = time.monotonic() + wait
    with open(place / LOCK, "a+b") as file:
        while not _lock(file):
            if time.monotonic() >= until:
                raise Stuck("Pyrite's code is being updated right now. Wait a minute for that.")
            time.sleep(0.2)
        try:
            yield
        finally:
            if sys.platform == "win32":
                import msvcrt

                with suppress(OSError):
                    file.seek(0)
                    msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)


def _write(path: Path, data: bytes) -> None:
    """Write a whole file or nothing, on the disk before this returns, as util.write_bytes_atomic does."""
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _index(repo: Path) -> Path:
    """git's index, its list of what's in the code folder."""
    return repo / _git(repo, "rev-parse", "--git-path", "index").decode("utf-8").strip()


def _index_whole(repo: Path, index: Path) -> bool:
    """Whether git's index is there and as git wrote it. git doesn't put it on the disk itself, so the power going can leave it
    empty, or nothing but its length, and git reads one only partly lost with no word of it. It ends in the hash of the rest."""
    try:
        data = index.read_bytes()
    except FileNotFoundError:
        return False
    if any(data[-size:] == hashlib.new(kind, data[:-size]).digest() for kind, size in (("sha1", 20), ("sha256", 32)) if len(data) > size):
        return True
    if data[-20:].strip(b"\0") or not data.startswith(b"DIRC"):
        return False
    with suppress(Stuck):  # git leaves the hash out where it's told to.
        return _git(repo, "config", "--type=bool", "--get", "index.skipHash").strip() == b"true"
    return False


def _mend_index(repo: Path, at: str) -> None:
    """Write git's index again from the commit `at` when it was lost. An update only begins with nothing staged, so it held
    nothing else, and without it no git command here works, or every file counts as deleted."""
    index = _index(repo)
    if _index_whole(repo, index):
        return
    index.unlink(missing_ok=True)
    _git(repo, "read-tree", "-m", at)  # With -m, folders a sparse clone leaves out stay left out.


def _flush(repo: Path, names: list[str]) -> None:
    """Have the system put these files and git's index on the disk, before the marker that says they may not be whole goes."""
    with suppress(Stuck):
        names = [*names, str(_index(repo))]
    for name in names:
        with suppress(OSError):
            if not (repo / name).is_symlink():
                with open(repo / name, "rb+") as file:
                    os.fsync(file.fileno())


def _locks(repo: Path) -> list[Path]:
    """The locks there are now that git takes while it moves the code."""
    args = [part for name in GIT_LOCKS for part in ("--git-path", name)]
    return [path for line in _git(repo, "rev-parse", *args).decode("utf-8").splitlines() if (path := repo / line).exists()]


def begin(repo: Path, old: str, new: str) -> None:
    """Note, before git moves the code from the commit `old` to `new`, that it may not finish. Under held(). Raises Stuck, with
    nothing changed, when git couldn't start: another git has the folder, or a file of your own is where the new code has one."""
    busy = _locks(repo)
    if busy:
        raise Stuck(f"Another git command is using Pyrite's code folder, as {busy[0]} says. Try again once it's done. If none is running, one "
                    "was cut off: delete that file, then try again.")
    changes = _changes(repo, old, new)
    gone = {name.casefold() for name, (_, after) in changes.items() if after is None}
    gone |= {above.as_posix() for name in gone for above in Path(name).parents}
    for name, (before, _) in changes.items():
        # A name that only changes its case is the same file where the system doesn't tell the two apart.
        if before is None and name.casefold() not in gone and os.path.lexists(repo / name):
            raise Stuck(f"The newer Pyrite has a file at {repo / name}, where you have something of your own. Move or rename yours, then try "
                        "again.")
        for above in Path(name).parents if before is None else ():
            path = repo / above
            if above.as_posix().casefold() not in gone and (path.is_symlink() or path.is_file()):
                raise Stuck(f"The newer Pyrite has a folder at {path}, where you have a file of your own. Move or rename yours, then try "
                            "again.")
    place = folder(repo)
    (place / SAID).unlink(missing_ok=True)
    _write(place / FINISH, Path(__file__).read_bytes())
    _write(place / MARKER, json.dumps({"from": old, "to": new}).encode("utf-8"))


def done(repo: Path) -> None:
    """git has moved the code: put it on the disk, and take the marker away."""
    marker = json.loads((folder(repo) / MARKER).read_text(encoding="utf-8"))
    with suppress(Stuck):
        _settle(repo, marker["to"], marker["from"])  # git only warns of a file it couldn't delete, and one left would pass for yours.
    _flush(repo, [name for name, (_, after) in _changes(repo, marker["from"], marker["to"]).items() if after])
    _forget(repo)


def _forget(repo: Path) -> None:
    with suppress(OSError):  # One that can't be deleted now goes next time, with nothing left to do then.
        (folder(repo) / MARKER).unlink(missing_ok=True)


Entry = tuple[str, str]  # A file in a commit: its mode, and the id of what's in it.


def _changes(repo: Path, old: str, new: str) -> dict[str, tuple[Entry | None, Entry | None]]:
    """Each file that differs between two commits, as it is in each, or None where it isn't there."""
    said = _git(repo, "diff-tree", "-r", "-z", "--no-renames", "--no-abbrev", "--raw", old, new).decode("utf-8", "surrogateescape").split("\0")
    found = {}
    for about, name in zip(said[::2], said[1::2], strict=False):
        before, after, was, now, _ = about.lstrip(":").split(" ")
        found[name] = (None if was.strip("0") == "" else (before, was), None if now.strip("0") == "" else (after, now))
    return found


def _contents(repo: Path, ids: set[str]) -> dict[str, bytes]:
    """What's in each of these, as the commits hold it."""
    found = {}
    asked = sorted(ids)
    said, at = _git(repo, "cat-file", "--batch", given="".join(f"{each}\n" for each in asked).encode()) if asked else b"", 0
    for each in asked:
        end = said.index(b"\n", at)
        if said[at:end].endswith(b" missing"):
            raise Stuck("git no longer has all of the code it was moving.", hopeless=True)
        size = int(said[at:end].split(b" ")[2])
        found[each] = said[end + 1:end + 1 + size]
        at = end + 1 + size + 1
    return found


def _forms(held: bytes) -> tuple[bytes, bytes]:
    """A file's bytes as a commit holds them, and as git writes them where lines end the way Windows ends them."""
    return held, held.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")


def _is(there: bytes | None, held: bytes | None) -> bool:
    return there is not None and held is not None and there in _forms(held)


def _begun(there: bytes | None, held: bytes | None) -> bool:
    """Whether what's there is the beginning of this file, or its length in nothing, as a file being written is left when git
    or the power goes. It holds nothing the commit doesn't."""
    return there is not None and held is not None and any(form.startswith(there.rstrip(b"\0")) for form in _forms(held))


def _there(path: Path) -> bytes | None:
    """What's in a file now, or None for no file. A link is what it points to, as git keeps one."""
    try:
        if path.is_symlink():
            return os.fsencode(os.readlink(path))
        return None if path.is_dir() else path.read_bytes()
    except (FileNotFoundError, NotADirectoryError):
        return None


def _can_go(repo: Path, name: str) -> bool:
    """Whether a file at this name is the code folder's own, with nothing else there that git would clear out of its way: a
    folder, or a file or a link where one of its folders goes."""
    path = repo / name
    if path.is_dir() and not path.is_symlink():
        return False
    above = [parent for parent in path.parents if repo in parent.parents]
    return all(not os.path.lexists(parent) or (parent.is_dir() and not parent.is_symlink()) for parent in above)


def _settle(repo: Path, at: str, other: str) -> tuple[int, list[str]]:
    """Make the code folder the commit `at`'s wherever it's now the commit `other`'s, or half written. How many files that took,
    and those left alone for holding something else. Raises Stuck when a file couldn't be written or deleted."""
    changes = _changes(repo, other, at)
    contents = _contents(repo, {entry[1] for pair in changes.values() for entry in pair if entry})
    _set_index(repo, at, {name: after for name, (_, after) in changes.items()})
    left, stuck, mended = [], [], 0
    for name, (before, after) in changes.items():
        if after is not None or before is None:
            continue
        path = repo / name
        try:
            there = _there(path) if _can_go(repo, name) else None
            if there is not None:
                if not (_is(there, contents[before[1]]) or _begun(there, contents[before[1]])):
                    left.append(name)
                    continue
                path.unlink()
                mended += 1
        except OSError as err:
            stuck.append((name, str(err)))
            continue
        with suppress(OSError):  # The first that isn't empty stops it, and only an empty one can go.
            for above in path.parents:
                if repo not in above.parents:
                    break
                if above.is_dir():
                    above.rmdir()
    write = []
    for name, (before, after) in changes.items():
        if after is None:
            continue
        want, had = contents[after[1]], contents[before[1]] if before else None
        try:
            there = _there(repo / name)
        except OSError as err:
            stuck.append((name, str(err)))
            continue
        if _is(there, want):
            # Its bytes are right. Whether it may be run is the only other thing a commit keeps.
            if os.name == "nt" or after[0] == LINK or os.access(repo / name, os.X_OK) == (after[0] == "100755"):
                continue
        elif not (there is None or _is(there, had) or _begun(there, want) or _begun(there, had)):
            left.append(name)
            continue
        if _can_go(repo, name):
            write.append(name)
        else:
            stuck.append((name, "something else is in its place"))
    said = ""
    if write:
        try:
            _git(repo, "checkout-index", "-f", "-z", "--stdin", given="\0".join([*write, ""]).encode("utf-8", "surrogateescape"))
        except Stuck as err:
            said = str(err)
        for name in write:
            try:
                whole = _is(_there(repo / name), contents[(changes[name][1] or ("", ""))[1]])
            except OSError:
                whole = False
            if whole:
                mended += 1
            else:
                stuck.append((name, said or "git didn't write it"))
        _flush(repo, write)
    if stuck:
        name, why = stuck[0]
        more = f" and {len(stuck) - 1} more" if len(stuck) > 1 else ""
        raise Stuck(f"{repo / name}{more} couldn't be put right ({why.rstrip('.')}). Close whatever has it open, such as an editor, a sync "
                    "folder or a virus scanner, or restart the computer.", half=True)
    return mended, left


def _set_index(repo: Path, at: str, want: dict[str, Entry | None]) -> None:
    """Have git's index hold the commit `at`'s entry for each of these files, when it doesn't. No other entry is touched."""
    said = _git(repo, "diff-index", "--cached", "--no-renames", "--name-only", "-z", at)
    wrong = [name for name in said.decode("utf-8", "surrogateescape").split("\0") if name in want]
    # Those that go come first, since a file can be where a folder was.
    lines = [f"{mode} {held}\t{name}\0" for name in sorted(wrong, key=lambda each: want[each] is not None)
             for mode, held in [want[name] or ("0", NOWHERE)]]
    if lines:
        _git(repo, "update-index", "--add", "--replace", "-z", "--index-info", given="".join(lines).encode("utf-8", "surrogateescape"))


def _output(command: list[str]) -> str | None:
    try:
        done = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=60, stdin=subprocess.DEVNULL,
                              creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout


def git_runs(repo: Path, locked: bool) -> bool:
    """Whether a git command is running in this folder. Where the system doesn't say which folder one is in, as Windows
    doesn't, any that's running counts, but only while this folder is `locked` as git has it. git's own file watcher never
    does, nor one that an editor keeps to read files with, since they run for good and hold nothing. Nor does a program that
    only has git in its name, such as gitui: the git that moves code is called git."""
    inside = repo.resolve()
    idle = ("fsmonitor--daemon", "cat-file")
    if Path("/proc/self/cwd").exists():
        for process in Path("/proc").glob("[0-9]*"):
            with suppress(OSError):  # It has ended, or it's someone else's.
                if (process / "comm").read_text(encoding="utf-8", errors="replace").strip() == "git" \
                        and not any(each.encode() in (process / "cmdline").read_bytes() for each in idle):
                    at = Path(os.readlink(process / "cwd"))
                    if at == inside or inside in at.parents:
                        return True
        return False
    if not locked:
        return False
    if sys.platform == "win32":
        said = _output(["powershell", "-NoProfile", "-Command",
                        "Get-CimInstance Win32_Process -Filter \"Name='git.exe'\" | ForEach-Object { 'git ' + $_.CommandLine }; 'asked'"])
        if said is None or "asked" not in said:
            said = _output(["tasklist", "/FI", "IMAGENAME eq git.exe", "/FO", "CSV", "/NH"]) or ""
            return "git.exe" in said.lower()
        return any(line.startswith("git ") and not any(each in line for each in idle) for line in said.splitlines())
    for line in (_output(["ps", "-axo", "pid=,comm="]) or "").splitlines():
        pid, _, name = line.strip().partition(" ")
        if os.path.basename(name.strip()) == "git" and not any(each in (_output(["ps", "-o", "command=", "-p", pid]) or each) for each in idle):
            where = [Path(each[1:]) for each in (_output(["lsof", "-a", "-p", pid, "-d", "cwd", "-Fn"]) or "").splitlines() if each.startswith("n")]
            if not where or where[0] == inside or inside in where[0].parents:
                return True
    return False


def finish(repo: Path, wait: float = GIT_WAIT) -> dict[str, Any]:
    """Put the code right after an update git didn't finish, under held(). `moved` is whether it's the new code now, `mended`
    how many files it took, and `left` those that hold neither commit's code and weren't touched. Raises Stuck, with the
    marker kept so that this is tried again, when it can't be done yet."""
    try:
        marker = json.loads((folder(repo) / MARKER).read_text(encoding="utf-8"))
        old, new = str(marker["from"]), str(marker["to"])
    except FileNotFoundError:
        return {"moved": False, "mended": 0, "left": []}
    except (ValueError, KeyError, TypeError):
        _forget(repo)  # It's on the disk whole before anything moves, so with one that isn't, nothing did.
        return {"moved": False, "mended": 0, "left": []}
    # A git that outlived the Pyrite that started it is still at it, and may yet finish.
    until = time.monotonic() + wait
    while git_runs(repo, locked=bool(_locks(repo))):
        if time.monotonic() >= until:
            raise Stuck("A git command is still running. Wait for it to end, or close it.")
        time.sleep(0.2)
    # There were none when the marker was written, and git makes none while one is there, so these are the cut-off git's.
    for left in _locks(repo):
        left.unlink(missing_ok=True)
    head = _git(repo, "rev-parse", "HEAD").decode("ascii").strip()
    if head not in (old, new):
        _forget(repo)  # Someone has moved the folder to other code since, by hand.
        return {"moved": False, "mended": 0, "left": []}
    for commit in (old, new):
        try:
            _git(repo, "cat-file", "-e", f"{commit}^{{tree}}")
        except Stuck:
            raise Stuck("git no longer has all of the code it was moving.", hopeless=True) from None
    _mend_index(repo, head)
    mended, others = _settle(repo, head, old if head == new else new)
    _flush(repo, [])
    _forget(repo)
    return {"moved": head == new, "mended": mended, "left": others}


def recover(repo: Path, wait: float = GIT_WAIT, update_wait: float = 0) -> str:
    """Put the code right if an update of it was cut off, and what to say of that, which the next look for an update says too.
    "" when there was nothing to do. Raises Stuck, with why and what to do, when it can't be done yet."""
    if not pending(repo):
        return ""
    with held(repo, update_wait):
        if not pending(repo):
            return ""  # It wasn't cut off: another Pyrite was doing it, and has finished.
        try:
            found = finish(repo, wait)
        except Exception as err:  # Whatever it is, the marker stays, and what calls this can still start Pyrite.
            hopeless = isinstance(err, Stuck) and err.hopeless
            raise Stuck(f"The last update was cut off partway. {whats_true(err)} {err}", hopeless=hopeless) from None
        said = ""
        if found["mended"] or found["left"]:
            said = "The last update was cut off partway, so " + (
                "the rest of it was put in place." if found["moved"] else "Pyrite's code was put back as it was before it.")
            if found["left"]:
                more = f" and {len(found['left']) - 1} more" if len(found["left"]) > 1 else ""
                said += f" {found['left'][0]}{more} had been changed since, and {'were' if more else 'was'} left alone."
            if not found["moved"]:
                with suppress(OSError):
                    _write(folder(repo) / SAID, said.encode("utf-8"))
        return said


def cut_off(repo: Path) -> str:
    """What recover() said of the last update, when it put the old code back, until another update begins. "" for nothing."""
    try:
        return (folder(repo) / SAID).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return ""


def give_up(repo: Path) -> None:
    """Take the marker away, for an update that trying again can't help, once it's known that the code loads."""
    _forget(repo)


# Imports what a start does. Python's exit code says whether it could. A package of someone else's that isn't there is said by
# the start itself, and so is a workspace that isn't.
LOADS = """
import importlib, importlib.util, sys
from pathlib import Path
tools = Path(sys.argv[1])
sys.path.insert(0, str(tools))
compile((tools / "pyrite.py").read_bytes(), "pyrite.py", "exec")
for name in ("pyrite.__main__", "pyrite.cli", "pyrite.server"):
    try:
        if importlib.util.find_spec(name):
            importlib.import_module(name)
    except ModuleNotFoundError as err:
        if (err.name or "").split(".")[0] in ("pyrite", "assay", "drillcore"):
            raise
    except SystemExit:
        pass
"""


def _loads(repo: Path) -> bool:
    """Whether Pyrite's code can be imported as it is now, tried in a Python of its own."""
    env = {**os.environ, "PYRITE_WORKSPACE_MAY_BE_MISSING": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    try:
        return subprocess.run([sys.executable, "-c", LOADS, str(repo / "tools")], cwd=repo, env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=120, creationflags=NO_WINDOW).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return True  # Nothing says it can't.


def _marked(repo: Path) -> str:
    """Which marker is there, or "" for none."""
    try:
        return str((folder(repo) / MARKER).stat().st_mtime_ns)
    except (OSError, ValueError):
        return ""


def _refuse(why: str) -> None:
    """End the program, with why. Under pythonw, which has nowhere to say it, the log of what broke says that it did."""
    said = f"{why} Then start Pyrite again. If it keeps saying this, {WAY_OUT}"
    if sys.stderr is None and "pyrite.__main__" not in sys.modules:  # Pyrite's own start logs what ended it.
        with suppress(Exception):
            sys.path.insert(0, str(Path(sys.argv[0]).resolve().parent))
            from pyrite import errorlog

            errorlog.note(SystemExit(said), "Pyrite didn't start: an update was cut off, and the code left doesn't load")
    sys.exit(said)


def at_start(repo: Path) -> None:
    """recover(), as Pyrite starts, before anything else of it is imported. When that can't be done, Pyrite starts all the same if
    its code loads, and the program ends, with why and a way out, if it doesn't."""
    if os.environ.get(TRIED, "") == _marked(repo) != "":
        return  # Earlier in this same start.
    try:
        said = recover(repo, update_wait=UPDATE_WAIT)
    except Exception as err:
        if not _loads(repo):
            _refuse(str(err))
        said = f"{err} Pyrite is starting all the same, since its code loads"
        if isinstance(err, Stuck) and err.hopeless:
            give_up(repo)
            said += "."
        else:
            os.environ[TRIED] = _marked(repo)
            said += ", and tries that again at its next start."
        said += f" If something in it doesn't work, {WAY_OUT}"
    if said and sys.stderr:
        print(said, file=sys.stderr, flush=True)


def at_launch(repo: Path) -> None:
    """at_start(), as the launchers run it before tools/pyrite.py, which may be the file that isn't whole. When the code loads,
    what's left to try, to wait for and to say is that one's."""
    try:
        said = recover(repo, wait=0, update_wait=UPDATE_WAIT)
    except Exception:
        if not _loads(repo):
            at_start(repo)
        return
    if said and sys.stderr:
        print(said, file=sys.stderr, flush=True)


if __name__ == "__main__":
    at_launch(Path(sys.argv[1]).resolve())
