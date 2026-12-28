"""Whether GitHub's main has code this copy of Pyrite lacks, and the dashboard's one-click update to it.

Pyrite is run from a git clone, so the latest is GitHub's main: `origin/main` after a fetch. The check only fetches, and
the update only ever moves forward: it fast-forwards main, and switches a copy on another branch to main first only when
everything on that branch is already in GitHub's main. It refuses a copy with edits of its own to tracked files, or with
commits GitHub's main doesn't have, and says why and what to run, rather than merging anything or throwing work away.

Nothing moves until the new code has been tried: it's unpacked elsewhere, and there it brings a copy of the workspace's own
database up to date and starts a dashboard on it (trial.py). When that fails, the code, the packages, the database and the
dashboard that's running are as they were, and the page says why. When git can't finish the move itself, or the computer goes
off partway, halfway.py puts the code right. The dashboard restarts itself afterwards, since a running
server keeps the Python it started with, and the new one brings the workspace's own database up to date. For the same reason,
it notes the commit it started on, so it can tell when something else, such as `git pull`, has moved the code under it, and
offer the restart that picks that up.
"""
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, closing, contextmanager, nullcontext, suppress
from importlib import metadata
from pathlib import Path
from typing import Any

from . import backup, halfway, store
from .store import CODE_ROOT, ROOT

REMOTE, BRANCH = "origin", "main"
LATEST = f"{REMOTE}/{BRANCH}"
# Seconds between fetches. The page asks more often than this, and gets the last answer.
CHECK_EVERY = 3600
GIT_SECONDS = 60
# For git to move the code. A virus scanner can look at every file it writes, and one that's stopped has to be undone.
MOVE_SECONDS = 600
# How long a look for an update waits for a git still running from one that was cut off. The next look tries again.
RECOVER_SECONDS = 5
PIP_SECONDS = 600
# For the new code to bring a copy of the database up to date and start a dashboard on it, as an update is tried.
TRIAL_SECONDS = 180
# How long an update that failed its trial says so, and isn't tried again by itself, unless GitHub's main moves first. What
# was in the way may have been this computer, such as a full disk.
TRIED_SECONDS = 6 * 3600
# The folder a trial keeps its copy of the database in, in the workspace's data/, by how its name starts. It's always deleted
# after. One this old was cut off, as by the power going, since no trial takes as long.
TRIAL, TRIAL_OLD_SECONDS = "update-trial-", 3600
UNPACKED = "pyrite-update-unpacked-"  # The temporary folder the new code is unpacked in, likewise.
# The most commit subjects the dashboard lists. It counts the rest.
MAX_CHANGES = 20
# What an update brings, in words written for whoever runs Pyrite (#803): a file for each pull request, until a release folds
# them into the changelog. The headings are Keep a Changelog's, in its order, as tools/changelog.py has them.
NOTES, NOTES_ABOUT, CHANGELOG = "changelog.d", "changelog.d/README.md", "CHANGELOG.md"
HEADINGS = ("Added", "Changed", "Deprecated", "Removed", "Fixed", "Security")
REQUIREMENTS = "tools/requirements.txt"
# In a workspace's data/ from an update that went on without a package it couldn't install until a dashboard starts with it.
LACKS = "update-lacks-a-package"
# What an update changes in a workspace, by the version in the code that says so: the database is brought up to date, the
# prospects are scored again, and the ready drafts are checked again. The page has words for each (UPDATE_CHANGES).
VERSIONS = (("database", "tools/pyrite/store.py", r"^DB_VERSION = (\d+)$"),
            ("scores", "tools/pyrite/score.py", r"^VERSION = (\d+)"),
            ("drafts", "tools/pyrite/checks.py", r'^CHECKS_VERSION = "(\w+)"'),
            ("drafts", "tools/assay/__init__.py", r'^__version__ = "([^"]+)"'))
# A git run by the dashboard has no terminal to ask for a sign-in in, so it must fail rather than wait for one. A
# console program started from pythonw would otherwise open a window of its own.
NO_PROMPT = {"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# Schemes git fetches over with nothing to say the code came from where it claims. Anyone on the network could hand
# over code of their own, and the update would run it, so a copy cloned over one of these is never updated from here.
PLAIN = ("http://", "git://")


class GitError(Exception):
    pass


_updating = threading.Lock()  # One update at a time.
_lock = threading.Lock()  # No check while the code moves, and one at a time. Not held while the new code is tried.
_failed: dict[str, tuple[str, str, float]] = {}  # The last update that failed its trial, by code folder: (its commit, why, when).
_fetched: dict[str, Any] = {}  # The last fetch of GitHub's main, by code folder: (when, why it failed or None).
_started: dict[str, tuple[str, str]] = {}  # The commit checked out when this dashboard started, by code folder: (whole, short).


def _run(command: list[str], cwd: Path, seconds: int, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=seconds, env={**(os.environ if env is None else env), **NO_PROMPT}, stdin=subprocess.DEVNULL,
                          creationflags=NO_WINDOW)


def _last_line(done: subprocess.CompletedProcess[str]) -> str:
    """What a command that failed said last, which is where git, pip and a traceback each say why."""
    said = (done.stderr or done.stdout).strip().splitlines()
    return said[-1].strip() if said else ""


def _git(repo: Path, *args: str, seconds: int = GIT_SECONDS) -> str:
    try:
        done = _run(["git", *args], repo, seconds)
    except subprocess.TimeoutExpired:
        raise GitError(f"git {args[0]} took more than {seconds} seconds.") from None
    except OSError as err:
        raise GitError(f"git couldn't be run: {err}") from None
    if done.returncode != 0:
        raise GitError(_last_line(done) or f"git {args[0]} failed.")
    return done.stdout.strip()


def _commits(n: int) -> str:
    return f"{n} commit{'s' if n != 1 else ''}"


def why_not(repo: Path, branch: str | None, edited: bool, ahead: int, ours: int, demo: bool) -> str | None:
    """Why this copy can't be moved forward from the dashboard, in words that say what to run instead.

    `branch` is the one checked out, None for none (a detached HEAD). `ahead` counts its commits GitHub's main lacks,
    and `ours` those of this copy's own main."""
    if demo:
        return f"This is the demo. Run `git pull` in {repo} and start the demo again to get the latest."
    on_main = branch == BRANCH
    where = f" is on the branch {branch}" if branch else " isn't on a branch"
    if edited:
        place = "" if on_main else f"{where}, not {BRANCH}, and" if branch else f"{where}, and"
        return (f"Pyrite's code folder, {repo},{place} has edits of your own to files it tracks, so it isn't updated "
                "from here, since that could lose them. Commit or stash them, then check again.")
    if ahead and not on_main:
        has = f"which has {_commits(ahead)}" if branch else f"and has {_commits(ahead)}"
        instead = (f"To run {BRANCH} instead, run `git switch {BRANCH}` there, then check again. To stay on {branch}, run "
                   f"`git merge {LATEST}` there, then restart the dashboard." if branch else
                   f"To keep {'it' if ahead == 1 else 'them'}, run `git branch <name>` there. Then run "
                   f"`git switch {BRANCH}`, and check again.")
        return (f"Pyrite's code folder, {repo},{where}, {has} GitHub's {BRANCH} doesn't, so it isn't updated from here. "
                f"{instead}")
    if ours:
        pull = "`git pull`" if on_main else f"`git switch {BRANCH}` and then `git pull`"
        return (f"This copy's {BRANCH} has {_commits(ours)} GitHub's doesn't, so it can't just move forward. Run {pull} "
                f"in {repo} to merge them.")
    return None


def _own_main(repo: Path) -> bool:
    """Whether this copy has a main branch of its own. A clone made at another branch, or at a commit, has none."""
    return bool(_git(repo, "for-each-ref", f"refs/heads/{BRANCH}"))


def why_cant(repo: Path = CODE_ROOT) -> str | None:
    """Why this copy can never be updated from the dashboard, or None if it can. Only the folder is read: GitHub isn't
    asked, so this is quick enough for the Tools check."""
    if not shutil.which("git"):
        return ("git isn't installed, so Pyrite can't tell whether it's up to date or update itself. Install it from "
                "git-scm.com, then restart the dashboard.")
    if not (repo / ".git").exists():
        return ("This copy of Pyrite was downloaded rather than cloned with git, so it can't tell whether it's up to "
                "date or update itself. Get it again with git, as Get Pyrite in the README says. Your workspace is a "
                "folder of its own, so nothing in it is lost: copy .pyrite-home into the new copy, if there is one.")
    try:
        # get-url applies any url.insteadOf rewrite, so this is the address the fetch really uses.
        if _git(repo, "remote", "get-url", REMOTE).lower().startswith(PLAIN):
            return (f"Pyrite's code folder fetches from {REMOTE} over an unencrypted connection, so it isn't updated "
                    "from here. Point it at an https:// or SSH address with `git remote set-url`.")
    except GitError as err:
        return f"Couldn't read where this copy of Pyrite comes from: {err}"
    return None


def source_name(repo: Path = CODE_ROOT) -> str:
    """Who a check for a newer Pyrite asks, as a person would name it: "GitHub", or the host this copy was cloned from
    when that's somewhere else. "GitHub" when the address can't be read, as the setting calls it."""
    try:
        address = _git(repo, "remote", "get-url", REMOTE)
    except GitError:
        return "GitHub"
    found = re.match(r"(?:[a-z][a-z0-9+.-]*://)?(?:[^@/]+@)?([^/:]+)[:/]", address.strip(), re.I)
    host = found.group(1).lower() if found else ""
    if not host or host == "github.com" or host.endswith(".github.com") or "." not in host:
        return "GitHub"
    return host


def _version_at(repo: Path, commit: str, file: str, pattern: str) -> str | None:
    try:
        found = re.search(pattern, _git(repo, "show", f"{commit}:{file}"), re.M)
    except GitError:
        return None
    return found[1] if found else None


def _workspace_changes(repo: Path, to: str) -> list[str]:
    """What moving to the commit `to` changes in the workspace, as VERSIONS names it, against the code this dashboard runs, since the folder
    may have moved on under it. A version that can't be read there any more counts as changed, since nothing says it isn't."""
    base = _started.get(str(repo), ("HEAD", ""))[0]
    changed = set(_git(repo, "diff", "--name-only", base, to, "--", *(file for _, file, _ in VERSIONS)).splitlines())
    return list(dict.fromkeys(name for name, file, pattern in VERSIONS if file in changed
                              and _version_at(repo, base, file, pattern) != _version_at(repo, to, file, pattern)))


def _entries(repo: Path, commit: str) -> dict[tuple[str, str], None]:
    """Every entry in a commit's notes and changelog, as (heading, text), in order. It takes one git, not one for each file."""
    try:
        # Whatever a person's own git settings add to each line is turned off.
        said = _git(repo, "grep", "--no-color", "--no-line-number", "--no-column", "--full-name", "-z", "-I", "-e", "", commit, "--",
                    NOTES, CHANGELOG, f":(exclude){NOTES_ABOUT}")
    except GitError:
        return {}  # It has neither, or this git can't say. The commits are listed then.
    found: list[list[str]] = []
    file, heading = "", ""
    for line in said.splitlines():
        where, _, text = line.partition("\0")
        if where != file or text.startswith("#"):
            file, heading = where, text[4:].strip() if text.startswith("### ") else ""
        elif heading in HEADINGS and text.startswith("- "):
            found.append([heading, text[2:].strip()])
        elif heading in HEADINGS and text.startswith(" ") and text.strip() and found:
            found[-1][1] += f" {text.strip()}"
    return dict.fromkeys((heading, text) for heading, text in found)


# The first sentence: up to a stop that's followed by the start of another.
_SENTENCE = re.compile(r"""[.!?]["”’')*]*(?=\s+["“‘'(*`]*[A-Z0-9])""")


def _headline(entry: str) -> str:
    """What an entry says first, as plain text: the bold words that lead it when they're a sentence, else its first sentence. A
    name alone in bold, such as a button's, says nothing of what changed."""
    lead = re.match(r"\*\*([^*]+[.!?])\*\*", entry)
    said = lead[1] if lead else entry
    said = re.sub(r"\s*\((?:#\d+(?:,\s*|\s+and\s+)?)+\)", "", said)  # The number of a pull request or an issue.
    said = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", said)
    end = _SENTENCE.search(said)
    return re.sub(r"\*\*|`", "", said[:end.end()] if end else said).strip()


def _notes(repo: Path, to: str) -> list[dict[str, Any]]:
    """What the notes say that the commit `to` has and this copy doesn't, under each heading. An entry this copy has as a note
    and that one has in its changelog, since a release folded it in, isn't new."""
    here = _entries(repo, "HEAD")
    new = [entry for entry in _entries(repo, to) if entry not in here]
    said = {heading: list(dict.fromkeys(_headline(text) for each, text in new if each == heading)) for heading in HEADINGS}
    return [{"heading": heading, "entries": entries} for heading, entries in said.items() if entries]


def _look(repo: Path, demo: bool, fresh: bool) -> dict[str, Any]:
    """Compare this copy with GitHub's main, fetching that first if `fresh` or the last fetch is an hour old."""
    cant = why_cant(repo)
    if cant:
        return {"available": False, "error": cant}
    half = ""
    try:
        halfway.recover(repo, wait=RECOVER_SECONDS)  # An update that was cut off, before its files are taken for edits of yours.
    except (halfway.Stuck, OSError) as err:
        half = f"{err} Then check again. If it keeps saying this, {halfway.WAY_OUT}"
        if isinstance(err, halfway.Stuck) and err.hopeless:
            halfway.give_up(repo)  # The code loads, as this is running.
    try:
        when, failed = _fetched.get(str(repo), (None, None))
        if fresh or when is None or time.monotonic() - when >= CHECK_EVERY:
            try:
                _git(repo, "fetch", "--quiet", "--no-tags", REMOTE, BRANCH)
                failed = None
            except GitError as err:
                if fresh and when is not None and failed is None:
                    raise  # Said now, and what the last one found still stands, so the offer isn't lost for an hour.
                failed = str(err)
            _fetched[str(repo)] = (time.monotonic(), failed)
        if failed:
            raise GitError(failed)
        behind = int(_git(repo, "rev-list", "--count", f"HEAD..{LATEST}"))
        ahead = int(_git(repo, "rev-list", "--count", f"{LATEST}..HEAD"))
        found: dict[str, Any] = {"available": behind > 0, "behind": behind, "current": _git(repo, "rev-parse", "--short", "HEAD")}
        if behind:
            # A merge says nothing about the code, so only the commits it brought in are listed. The list is empty when
            # GitHub's main is ahead only by merging what this copy already has.
            subjects = _git(repo, "log", "--no-merges", "--format=%s", f"-n{MAX_CHANGES + 1}", f"HEAD..{LATEST}")
            found["changes"] = subjects.splitlines()
            found["notes"] = _notes(repo, LATEST)
            found["latest"] = _git(repo, "rev-parse", "--short", LATEST)
            name = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
            branch = found["branch"] = None if name == "HEAD" else name
            edited = bool(_git(repo, "status", "--porcelain", "--untracked-files=no"))
            if branch == BRANCH:
                ours = ahead
            else:
                ours = int(_git(repo, "rev-list", "--count", f"{LATEST}..refs/heads/{BRANCH}")) if _own_main(repo) else 0
            found["why_not"] = half or why_not(repo, branch, edited, ahead, ours, demo)
            # Off main with nothing in the way, everything checked out is already in GitHub's main, so switching to
            # main and moving that forward leaves nothing behind.
            found["switch"] = branch != BRANCH and found["why_not"] is None
            found["workspace"] = _workspace_changes(repo, LATEST)
            commit, why, at = _failed.get(str(repo), ("", "", 0.0))
            if why and commit == _git(repo, "rev-parse", LATEST) and time.monotonic() - at < TRIED_SECONDS:
                found["tried"] = why
            elif said := halfway.cut_off(repo):
                found["cut_off"] = said
        return found
    except GitError as err:
        return {"available": False, "error": f"Couldn't check GitHub for a newer Pyrite: {err}"}


def check(repo: Path = CODE_ROOT, demo: bool = False, fresh: bool = False) -> dict[str, Any]:
    """Whether GitHub's main is ahead of this copy. GitHub is asked at most once an hour unless `fresh`, but this copy
    is read again every time, so the answer follows a branch switched or an edit stashed since the last one.

    `available` says there's something to update to, `behind` how many commits, `changes` the subjects of up to
    MAX_CHANGES + 1 of them that aren't merges (the page counts past MAX_CHANGES), `branch` the one checked out, or None
    for none, `notes` what the changelog says is new, by heading, `why_not` why the dashboard can't do the update, and
    `switch` that the update would switch this copy to main first. `workspace` lists what it changes there, as VERSIONS
    names it, `tried` is why this same update didn't work when it was last tried, if it was, and `cut_off` what's to say of
    one that was cut off, which can just be done again. `error` is why nothing
    could be told."""
    with _lock:
        found = _look(repo, demo, fresh)
        return _look(repo, demo, False) if fresh and found.get("error") else found


def forget() -> None:
    """Drop the last fetch, so the next check asks GitHub, and what the last trial said."""
    with _lock:
        _fetched.clear()
        _failed.clear()


def remember_start(repo: Path = CODE_ROOT) -> None:
    """Note the commit checked out now as the code this dashboard runs, so moved() can tell when the folder changes
    under it. serve() calls it before anything else. A folder that isn't a clone, or that git can't read, leaves nothing
    noted."""
    _started.pop(str(repo), None)
    if not (repo / ".git").exists():
        return
    try:
        _started[str(repo)] = (_git(repo, "rev-parse", "HEAD"), _git(repo, "rev-parse", "--short", "HEAD"))
    except GitError:
        pass


def started(repo: Path = CODE_ROOT) -> str | None:
    """The short commit remember_start() noted as the code this dashboard runs, or None if it noted none."""
    noted = _started.get(str(repo))
    return noted[1] if noted else None


def moved(repo: Path = CODE_ROOT) -> dict[str, Any] | None:
    """The commit this dashboard started on and the one checked out now, `from` and `to`, when they differ, or None. A
    restart onto it changes what `workspace` lists there, as VERSIONS names it.

    A running dashboard keeps the Python and the page it started with, so after a `git pull`, a scheduled update or
    another branch checked out in the code folder, it runs the old code until it restarts.
    Only the folder is read: GitHub isn't asked."""
    started = _started.get(str(repo))
    if not started:
        return None
    try:
        if _git(repo, "rev-parse", "HEAD") == started[0]:
            return None
        return {"from": started[1], "to": _git(repo, "rev-parse", "--short", "HEAD"),
                "workspace": _workspace_changes(repo, "HEAD")}
    except GitError:
        return None


def going() -> bool:
    """Whether an update is being tried or done."""
    return _updating.locked()


def _offered(repo: Path, demo: bool, switch: bool, fresh: bool) -> dict[str, Any]:
    """The update there is to do now. Raises ValueError, with why, when there's none or it can't be done safely."""
    found = _look(repo, demo, fresh)
    if found.get("error"):
        raise ValueError(found["error"])
    if not found["available"]:
        raise ValueError("Pyrite is already up to date.")
    if found.get("why_not"):
        raise ValueError(found["why_not"])
    if found["switch"] and not switch:
        raise ValueError(f"Pyrite's code folder isn't on {BRANCH} any more, so updating it now means switching it to "
                         f"{BRANCH}. Open Update available again to see what that does.")
    return found


def apply(repo: Path = CODE_ROOT, home: Path = ROOT, demo: bool = False, python: str = sys.executable, switch: bool = False,
          around: Callable[[], AbstractContextManager[None]] = nullcontext) -> dict[str, Any]:
    """Try GitHub's main on a copy of the workspace `home`'s database, then move this copy forward to it, and install the
    packages again if tools/requirements.txt changed. Packages that can't be installed, as where Python has no pip, don't
    stop an update that works without them, since Pyrite needs none to run.

    A copy on main is fast-forwarded. One on another branch, or on none, with nothing GitHub's main lacks is switched
    to main, which is moved forward first, but only when `switch` says whoever asked was told so. The branch it was on
    is kept. `around` is held just while the code moves, after GitHub has answered and the trial has passed, and raises
    ValueError to stop it.

    Raises ValueError, with why, when there's nothing to update to, it can't be done safely, or the new code didn't work.
    Nothing has changed then. Returns what changed: the commits it moved from and to, how many, whether it switched and the
    branch it was on, and what was done about the packages, if they changed."""
    if not _updating.acquire(blocking=False):
        raise ValueError("An update is already going. Try again in a moment.")
    target = ""
    try:
        with _lock:
            _offered(repo, demo, switch, fresh=True)
            target = _git(repo, "rev-parse", LATEST)
            packages = bool(_git(repo, "diff", "--name-only", "HEAD", target, "--", REQUIREMENTS))
        with _unpacked(repo, target) as code:
            try:
                aside, missing = _tried_with(code, home, python) if packages else (None, "")
                if not packages:
                    _try(code, home, python)
            except ValueError as err:
                _failed[str(repo)] = (target, str(err), time.monotonic())
                raise
            with around(), _lock:
                found = _offered(repo, demo, switch, fresh=False)  # Again, as an edit or a `git pull` may have come meanwhile.
                if _git(repo, "rev-parse", LATEST) != target:
                    raise ValueError("GitHub's main moved on while the update was being tried, so what was tried isn't the "
                                     "newest any more. Nothing was changed. Try again.")
                try:
                    if aside and (missing := _install(python, code)):
                        _try(code, home, python, missing=missing)  # As it will start, without them.
                    done = _move(repo, found, target)
                except ValueError as err:
                    said = f"{err} {_put_back(repo, python)}" if aside else str(err)
                    _failed[str(repo)] = (target, said, time.monotonic())
                    raise ValueError(said) from None
                if packages:
                    _note_lacks(home, bool(missing))
                    done["packages"] = (f"{REQUIREMENTS} changed, and installing it failed: {missing} Run `pip install -r {REQUIREMENTS}`."
                                        if missing else f"{REQUIREMENTS} changed, so the packages were brought up to date.")
                return done
    except (GitError, OSError, zipfile.BadZipFile) as err:
        said = f"The update didn't go through, and the code is as it was: {err}"
        if target:
            _failed[str(repo)] = (target, said, time.monotonic())
        raise ValueError(said) from err
    finally:
        _updating.release()


def _move(repo: Path, found: dict[str, Any], target: str) -> dict[str, Any]:
    """Move this copy to the commit that was tried. Raises ValueError when git can't, with the code put back as it was, or with
    why it couldn't be: the next look or start tries that again (halfway.py)."""
    # A file of yours where the new code has one stops the move, even one git is told to ignore. How far it has got would hide
    # why it failed, and git ends partway when nobody is there to hear it.
    how = ("--quiet", "--no-progress", "--no-overwrite-ignore")
    try:
        with halfway.held(repo):
            halfway.begin(repo, _git(repo, "rev-parse", "HEAD"), target)
            try:
                if not found["switch"]:
                    _git(repo, "merge", "--ff-only", *how, target, seconds=MOVE_SECONDS)
                elif _own_main(repo):
                    # Main moves forward before it's checked out, so a step git refuses leaves the code as it was.
                    _git(repo, "fetch", "--quiet", "--no-tags", ".", f"refs/remotes/{LATEST}:refs/heads/{BRANCH}")
                    _git(repo, "checkout", *how, BRANCH, seconds=MOVE_SECONDS)
                else:
                    _git(repo, "checkout", *how, "-b", BRANCH, "--track", LATEST, seconds=MOVE_SECONDS)
            except GitError as err:
                try:
                    moved = halfway.finish(repo)["moved"]
                except (halfway.Stuck, OSError) as stuck:
                    raise ValueError(f"The update didn't go through: {err} {halfway.whats_true(stuck)} {stuck} Then try again.") from None
                if not moved:  # git can finish and still end badly, as when a hook of your own fails.
                    raise
            else:
                halfway.done(repo)
            moved_to = _git(repo, "rev-parse", "--short", "HEAD")
    except (GitError, halfway.Stuck) as err:
        raise ValueError(f"The update didn't go through, and the code is as it was: {err}") from None
    return {"from": found["current"], "to": moved_to, "behind": found["behind"], "switched": found["switch"], "branch": found["branch"],
            "packages": None}


def _console(python: str) -> str:
    """The Python whose output can be read. The dashboard runs in pythonw on Windows, which has none."""
    path = Path(python)
    beside = path.with_name("python.exe")
    return str(beside) if path.name.lower() == "pythonw.exe" and beside.exists() else python


def _install(python: str, code: Path, aside: Path | None = None) -> str:
    """Install the packages `code` asks for with the Python running Pyrite, or into the folder `aside`, where only a trial
    looks for them. Why it failed, or ""."""
    where = ["--no-user", "--target", str(aside)] if aside else []  # pip refuses the two together, where it's set to use --user.
    try:
        done = _run([_console(python), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", *where, "-r", REQUIREMENTS],
                    code, PIP_SECONDS)
    except subprocess.TimeoutExpired:
        return f"it took more than {PIP_SECONDS // 60} minutes."
    except OSError as err:
        return f"{err}."
    if done.returncode != 0:
        # pip can end on a hint, so the last line that says it's an error is the reason.
        errors = [line.strip() for line in done.stderr.splitlines() if line.lower().startswith("error:")]
        return f"{(errors[-1] if errors else _last_line(done) or 'pip gave no reason').rstrip('.')}."
    return ""


_lacks: dict[str, bool] = {}  # Whether this dashboard started without a package its code asks for, by workspace.


def _note_lacks(home: Path, lacks: bool) -> None:
    """Keep, for the dashboard that starts next, whether an update went on without a package. Never raises: the code has moved."""
    _lacks.pop(str(home), None)
    with suppress(OSError):
        if lacks:
            (home / "data" / LACKS).write_text("", encoding="utf-8")
        else:
            (home / "data" / LACKS).unlink(missing_ok=True)


def lacks(repo: Path = CODE_ROOT, home: Path = ROOT) -> bool:
    """Whether an update went on without a package it couldn't install, and this dashboard started without it still (#938).
    Read once, since a package installed while it runs is there for it only from its next start."""
    if str(home) not in _lacks:
        _lacks[str(home)] = (home / "data" / LACKS).exists() and not _all_there(repo)
        if not _lacks[str(home)]:
            _note_lacks(home, False)
    return _lacks.get(str(home), False)


def _all_there(repo: Path) -> bool:
    """Whether this Python has every package tools/requirements.txt asks for, in a version it takes."""
    try:
        lines = (repo / REQUIREMENTS).read_text(encoding="utf-8").splitlines()
    except OSError:
        return True
    for line in lines:
        asked = re.match(r"([A-Za-z0-9][\w.-]*)([^;#]*)", line.strip())
        if not asked:
            continue
        try:
            have = _release(metadata.version(asked[1]))
        except metadata.PackageNotFoundError:
            return False
        for how, version in re.findall(r"(>=|<=|==|<|>)\s*([\d.]+)", asked[2]):
            want = _release(version)
            if not {">=": have >= want, "<=": have <= want, "==": have == want, "<": have < want, ">": have > want}[how]:
                return False
    return True


def _release(version: str) -> tuple[int, ...]:
    """A version as numbers that compare, with 1.2 the same as 1.2.0."""
    numbers = [int(part) for part in re.match(r"[\d.]*", version)[0].split(".") if part]  # type: ignore[index]
    while numbers and not numbers[-1]:
        numbers.pop()
    return tuple(numbers)


def _put_back(repo: Path, python: str) -> str:
    """Install what the code that stays asks for again, and what to say of it."""
    failed = _install(python, repo)
    return (f"Installing the packages this one asks for again failed too: {failed} Run `pip install -r {REQUIREMENTS}` in {repo}, with "
            "the Python that runs Pyrite." if failed else "The packages this one asks for were installed again.")


@contextmanager
def _unpacked(repo: Path, commit: str) -> Iterator[Path]:
    """The code of a commit, in a temporary folder of its own, deleted after."""
    folder = Path(tempfile.mkdtemp(prefix=UNPACKED))
    try:
        packed, code = folder / "code.zip", folder / "code"
        # Without the tests, which are most of it and nothing the code reads.
        _git(repo, "archive", "--format=zip", f"--output={packed}", commit, "--", ".", ":(exclude)tools/tests")
        with zipfile.ZipFile(packed) as archive:
            archive.extractall(code)
        packed.unlink()
        yield code
    finally:
        _delete(folder)


def _delete(folder: Path) -> None:
    """Delete a folder, waiting a little for a process that has just ended to let go of its files, as Windows needs."""
    for _ in range(20):
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            return
        time.sleep(0.25)


def clear_trials(home: Path = ROOT) -> None:
    """Delete what a trial that was cut off left: a copy of this workspace's database in it, and the code that was unpacked.
    One still going, as in another dashboard, is left alone. Never raises, since the dashboard starts with it."""
    for place, name in ((lambda: home / "data", TRIAL), (lambda: Path(tempfile.gettempdir()), UNPACKED)):
        with suppress(OSError):  # A folder that can't be read, as on a drive that has gone, or one deleted meanwhile.
            for left in place().glob(f"{name}*"):
                if time.time() - left.stat().st_mtime > TRIAL_OLD_SECONDS:
                    shutil.rmtree(left, ignore_errors=True)


def _copy_of(database: Path, copy: Path) -> int:
    """Copy a workspace's database for a trial, and count its jobs. No copy is kept of one that's damaged, or made of one that
    isn't there: the trial then goes without, since the update may be the way out of that and has nothing to lose."""
    if not database.is_file() or not database.stat().st_size:
        return 0
    try:
        with closing(sqlite3.connect(database, timeout=30)) as source, closing(sqlite3.connect(copy)) as target:
            source.backup(target)
            damaged = bool(backup._problem(target))
            if not damaged and target.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'jobs'").fetchone():
                return int(target.execute("SELECT count(*) FROM jobs").fetchone()[0])
    except sqlite3.DatabaseError as err:
        if not store.damaged(err):
            raise
        damaged = True
    if damaged:
        copy.unlink(missing_ok=True)
    return 0


def trial_command(code: Path, python: str, jobs: int) -> list[str]:
    """How the new code at `code` is started to be tried. The copy being updated runs this and the new code answers it, so a
    `pyrite trial` that takes anything else would keep every older copy from updating."""
    return [_console(python), str(code / "tools" / "pyrite.py"), "trial", str(jobs)]


def _tried_with(code: Path, home: Path, python: str) -> tuple[Path | None, str]:
    """Try the new code with the packages it asks for, in a folder beside it. That folder, or None and why they couldn't be
    installed, once it has worked without them."""
    aside = code.parent / "packages"
    missing = _install(python, code, aside)
    _try(code, home, python, None if missing else aside, missing)
    return (None if missing else aside), missing


def _try(code: Path, home: Path, python: str, packages: Path | None = None, missing: str = "") -> None:
    """Have the new code at `code` bring a copy of the workspace `home`'s database up to date and start a dashboard on it, with
    the `packages` in that folder, if any. `missing` is why those it asks for aren't there. Raises ValueError, with why, when
    any of that fails. The copy stays in the workspace, since it's as private as the original, and is deleted whatever
    happens."""
    clear_trials(home)
    said = "The newer Pyrite was tried on a copy of your database first, and"
    carries_on = "Nothing was changed, and this one carries on."
    folder = None
    try:
        (home / "data").mkdir(parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix=TRIAL, dir=home / "data"))  # Only you can read it, as mkdtemp makes one.
        (folder / ".gitignore").write_text("*\n", encoding="utf-8")  # A workspace may be kept in git, with its database.
        (folder / "data").mkdir()
        (folder / "profile").mkdir()
        settings = home / "profile" / "search.toml"
        (folder / "profile" / "search.toml").write_bytes(settings.read_bytes() if settings.is_file() else b"")
        jobs = _copy_of(home / "data" / "pyrite.db", folder / "data" / "pyrite.db")
        env = {name: value for name, value in os.environ.items() if name != store.HOME_SET_BY_LAUNCH}
        env["PYRITE_HOME"] = str(folder)
        if packages:
            env["PYTHONPATH"] = os.pathsep.join(filter(None, (str(packages), env.get("PYTHONPATH"))))
        try:
            done = _run(trial_command(code, python, jobs), code, TRIAL_SECONDS, env)
        except subprocess.TimeoutExpired:
            raise ValueError(f"{said} took more than {TRIAL_SECONDS} seconds to start. {carries_on} Try again when this computer is "
                             "less busy.") from None
        if done.returncode != 0:
            why = (_last_line(done) or f"It ended with code {done.returncode}").rstrip(".")
            also = f" It asks for packages that couldn't be installed, which may be why: {missing}" if missing else ""
            raise ValueError(f"{said} it didn't work. {carries_on} There's nothing you need to do: once a fix is out, it's offered here. "
                             f"What went wrong: {why}.{also}")
    except (OSError, sqlite3.Error) as err:
        raise ValueError(f"{said} that couldn't be done: {err}. {carries_on}") from err
    finally:
        if folder:
            _delete(folder)
