"""The daily runs, for Settings › Daily run: whether each is set up, and setting one up, moving it to another time or
taking it away. Windows Task Scheduler on Windows, a launchd agent on a Mac, and a systemd user timer on Linux.

Pyrite only ever touches what it names here: two tasks in Task Scheduler's top folder, two agents in
~/Library/LaunchAgents, or two timers in ~/.config/systemd/user, each with the service it starts. A task, agent, unit or
crontab line someone made by hand that runs the same command is found and shown, so the page can say it's there instead
of setting up a second one, but it's never changed. A systemd file at one of Pyrite's names that Pyrite didn't write
is never overwritten either. A system with none of these schedules the runs itself, as docs/schedule.md describes.

The PowerShell scripts are fixed text. What changes between calls, such as the time and the paths, reaches them as
environment variables, so nothing the page sends is ever read as part of a script.
"""
import base64
import json
import os
import plistlib
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import closing, suppress
from datetime import datetime
from pathlib import Path
from typing import Any

from . import store

# PowerShell starts in a second or two, but a busy machine's Task Scheduler can take a while to answer.
TIMEOUT_SECONDS = 60
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
WINDOWS = sys.platform == "win32"
TIME = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")
DOCS = "docs/schedule.md"

# Each run Pyrite can set up. `name` is the task's name in Task Scheduler, and `same` finds a task made by hand that
# already runs the same command, from what it starts. `does` is also written into the scheduler, where it stays when mail is
# read another way, so whether the mail check uses Claude is the page's to say.
RUNS: tuple[dict[str, Any], ...] = (
    {"id": "pan", "name": "Pyrite pan", "unit": "pyrite-pan", "label": "The board check", "command": "sweep", "default": "05:15",
     "does": "Reads the job boards, then checks mail for replies.",
     "same": re.compile(r"pyrite(?:\.py|\.exe)?\W+(?:sweep|discover|inbox)\b", re.I)},
    {"id": "run", "name": "Pyrite daily run", "unit": "pyrite-daily-run", "label": "The daily run", "command": "run", "default": "07:00",
     "does": "Judges new postings and tailors the best with Claude, as much as this page allows. Set it for after "
             "the board check.",
     "same": re.compile(r"pyrite(?:\.py|\.exe)?\W+run\b", re.I)},
)
BY_ID = {run["id"]: run for run in RUNS}

# What Task Scheduler holds for any task that starts Pyrite, as JSON.
QUERY = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$found = @(Get-ScheduledTask | ForEach-Object {
  $task = $_
  $starts = @($task.Actions | ForEach-Object { ("$($_.Execute) $($_.Arguments)").Trim() } | Where-Object { $_ })
  if (($starts -join ' ') -match 'pyrite') {
    [pscustomobject]@{
      path = $task.TaskPath; name = $task.TaskName; state = [string]$task.State; starts = $starts
      at = @($task.Triggers | ForEach-Object { [string]$_.StartBoundary })
    }
  }
})
ConvertTo-Json -InputObject $found -Depth 4 -Compress
"""
# Made again whole, so a change of time also brings the command up to date with this copy of Pyrite. It runs as you,
# while you're signed in, with no window. One missed while the computer was off or asleep starts once it's back.
REGISTER = r"""
$ErrorActionPreference = 'Stop'
$action = New-ScheduledTaskAction -Execute $env:PYRITE_TASK_EXE -Argument $env:PYRITE_TASK_ARGS -WorkingDirectory $env:PYRITE_TASK_DIR
$at = [datetime]::ParseExact($env:PYRITE_TASK_AT, 'HH:mm', $null)
$trigger = New-ScheduledTaskTrigger -Daily -At $at
# The cmdlet writes the start in UTC, which keeps the run at the same UTC hour, an hour off local time half the year.
# A start with no zone follows this computer's clock instead.
$trigger.StartBoundary = $at.ToString('s')
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
  -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 12)
Register-ScheduledTask -TaskName $env:PYRITE_TASK_NAME -TaskPath '\' -Action $action -Trigger $trigger -Settings $settings `
  -Description $env:PYRITE_TASK_ABOUT -Force | Out-Null
"""
UNREGISTER = r"""
$ErrorActionPreference = 'Stop'
Unregister-ScheduledTask -TaskName $env:PYRITE_TASK_NAME -TaskPath '\' -Confirm:$false
"""


class ScheduleError(ValueError):
    """The scheduler couldn't be asked, or refused. With Task Scheduler nothing was changed; with launchd or systemd a
    file may be written but not loaded, which the section then shows as turned off. `code` is what the tool stopped
    with, or None when it never answered."""

    def __init__(self, said: str, code: int | None = None):
        super().__init__(said)
        self.code = code


def _powershell(script: str, env: dict[str, str] | None = None) -> str:
    """Run a fixed script with no window, and hand back what it printed. Raises ScheduleError when it fails."""
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    try:
        done = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
            capture_output=True, timeout=TIMEOUT_SECONDS, env={**os.environ, **(env or {})}, creationflags=NO_WINDOW,
            stdin=subprocess.DEVNULL)
    except FileNotFoundError as err:
        raise ScheduleError("Windows PowerShell isn't on this computer, so Pyrite can't reach Task Scheduler.") from err
    except subprocess.TimeoutExpired as err:
        raise ScheduleError(f"Task Scheduler didn't answer within {TIMEOUT_SECONDS} seconds. Try again in a moment.") from err
    out = done.stdout.decode("utf-8", "replace")
    if done.returncode:
        said = [line.strip() for line in done.stderr.decode("utf-8", "replace").splitlines() if line.strip()]
        raise ScheduleError(f"Task Scheduler refused: {said[0] if said else f'it stopped with code {done.returncode}'}")
    return out


def _time(boundary: str) -> str | None:
    """The HH:MM a trigger starts at here, from its StartBoundary: 2026-11-05T05:15:00 is local time already, and one
    with a zone, such as 2026-11-05T13:15:00Z or 05:15:00-08:00, is moved into this computer's."""
    try:
        start = datetime.fromisoformat((boundary or "").replace("Z", "+00:00"))
    except ValueError:
        match = re.search(r"T(\d\d):(\d\d)", boundary or "")
        return f"{match[1]}:{match[2]}" if match else None
    if start.tzinfo is not None:
        start = start.astimezone()
    return start.strftime("%H:%M")


def _found() -> list[dict[str, Any]]:
    out = _powershell(QUERY).strip()
    try:
        tasks = json.loads(out) if out else []
    except ValueError as err:
        raise ScheduleError("Task Scheduler's answer couldn't be read.") from err
    if isinstance(tasks, dict):  # One task comes back on its own, not in a list.
        tasks = [tasks]
    return [task for task in tasks if isinstance(task, dict)]


def _task_workspace() -> Path | None:
    """The workspace a task started by Task Scheduler would open: PYRITE_HOME as saved in Windows for this user or
    the whole computer, else what .pyrite-home names. A PYRITE_HOME set only in a terminal reaches no task."""
    # sys.platform rather than WINDOWS, so type checkers on other systems know winreg is never reached there.
    if sys.platform == "win32":
        import winreg

        places = ((winreg.HKEY_CURRENT_USER, "Environment"),
                  (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"))
        for hive, key in places:
            try:
                with winreg.OpenKey(hive, key) as opened:
                    value, _kind = winreg.QueryValueEx(opened, "PYRITE_HOME")
            except OSError:
                continue
            if isinstance(value, str) and value.strip():
                return store._resolve(os.path.expandvars(value.strip()), store.CODE_ROOT)
    return store.pointer_target()


def _command(run: dict[str, Any]) -> tuple[str, str]:
    """The program a task starts and its arguments: this copy of Pyrite's Python, with no window when there's one."""
    python = Path(sys.executable)
    windowless = python.with_name("pythonw.exe")
    exe = windowless if windowless.exists() else python
    return str(exe), f'"{store.CODE_ROOT / "tools" / "pyrite.py"}" {run["command"]}'


def _system() -> str:
    """The scheduler Pyrite sets runs up in here: "windows", "launchd" or "systemd", or "" for none it can reach."""
    if WINDOWS:
        return "windows"
    if sys.platform == "darwin" and shutil.which("launchctl"):
        return "launchd"
    if sys.platform.startswith("linux") and shutil.which("systemctl"):
        return "systemd"
    return ""


SCHEDULERS = {"windows": "Task Scheduler", "launchd": "launchd", "systemd": "systemd"}
# What the page says under the runs, for each scheduler.
NOTES = {
    "windows": "Each runs as you, while you're signed in to Windows, with no window. A run missed while the computer was "
               "off or asleep starts once it's back. Pyrite changes only these two tasks.",
    "launchd": "Each runs as you, while you're signed in to this Mac, with no window. A run missed while the Mac was asleep "
               "starts when it wakes; one missed while it was off doesn't. Pyrite changes only its own two agents, in "
               "~/Library/LaunchAgents.",
    "systemd": "Each runs as you with no window, while you're signed in, unless `loginctl enable-linger` lets your timers "
               "run signed out too. A run missed while the computer was off or asleep starts once it's back. Pyrite "
               "changes only its own two timers, in ~/.config/systemd/user.",
}


def why_not() -> str:
    """Why the runs can't be set up from here, or "" when they can."""
    system = _system()
    if not system:
        return ("Pyrite sets up the daily runs in Task Scheduler, launchd or systemd, and this computer has none it can "
                f"reach. {DOCS} says how to schedule them another way.")
    if store.IS_EXAMPLE:
        return "This is the demo, so it sets up no runs. Point PYRITE_HOME at your own workspace to set them up."
    if system == "systemd":
        try:
            _systemctl("show-environment")
        except ScheduleError:
            return ("systemd here doesn't answer for your user, as in a container or over SSH with no session of your "
                    f"own, so Pyrite can't set up a timer. {DOCS} says how to schedule the runs another way.")
        return ""
    if system == "launchd":
        return ""
    found = _task_workspace()
    if found != store.ROOT:
        opens = f"would open {found}" if found else "would find no workspace"
        return (f"A run started by Task Scheduler {opens}, not this one, since this dashboard's workspace comes from a "
                f"PYRITE_HOME set only where it was started. Put {store.ROOT} in the .pyrite-home file in {store.CODE_ROOT}, "
                "or save PYRITE_HOME in your Windows user environment variables, then Check again.")
    return ""


def view() -> dict[str, Any]:
    """Each run: whether Pyrite's own task is set up, at what time, and any task made by hand that does the same."""
    runs = [{key: value for key, value in run.items() if key != "same"} for run in RUNS]
    system = _system()
    about = {"scheduler": SCHEDULERS.get(system, ""), "note": NOTES.get(system, "")}
    if system in ("launchd", "systemd"):
        reason = why_not()
        if reason:
            return {"available": False, "why_not": reason, "runs": runs, **about}
        try:
            found = _unix_view(system)
        except ScheduleError as err:
            return {"available": False, "why_not": str(err), "runs": runs, "error": True, **about}
        for shown in runs:
            shown.update(found[shown["id"]])
        return {"available": True, "why_not": "", "runs": runs, **about}
    if not WINDOWS:
        return {"available": False, "why_not": why_not(), "runs": runs, **about}
    try:
        tasks = _found()
    except ScheduleError as err:
        return {"available": False, "why_not": str(err), "runs": runs, "error": True, **about}
    for shown, run in zip(runs, RUNS, strict=True):
        ours = next((task for task in tasks if task.get("path") == "\\" and str(task.get("name", "")).lower() == run["name"].lower()), None)
        times = [time for time in (_time(at) for at in (ours or {}).get("at") or []) if time]
        starts = " ".join((ours or {}).get("starts") or [])
        shown.update({
            "set": ours is not None,
            "time": times[0] if times else None,
            "disabled": bool(ours and ours.get("state") == "Disabled"),
            # Set up from another copy of Pyrite, so it runs that copy's code rather than this one's.
            "other_copy": bool(ours and str(store.CODE_ROOT).lower() not in starts.lower()),
            "elsewhere": [{"name": f"{task.get('path', '')}{task.get('name', '')}".lstrip("\\"),
                           "time": next((t for t in (_time(at) for at in task.get("at") or []) if t), None)}
                          for task in tasks if task is not ours and run["same"].search(" ".join(task.get("starts") or []))],
        })
    reason = why_not()
    return {"available": not reason, "why_not": reason, "runs": runs, **about}


# How many times this process has changed a run. An answer about the runs that was asked for before a change is never used
# after it, here or in health.py.
changes = 0


def change(body: dict[str, Any]) -> dict[str, Any]:
    """Set up one run at a time of day, or take it away: {"run": "pan", "action": "set", "time": "05:15"}, or
    "remove". Only ever Pyrite's own task by its own name."""
    global changes
    reason = why_not()
    if reason:
        raise ValueError(reason)
    run = BY_ID.get(str(body.get("run") or ""))
    if run is None:
        raise ValueError("Say which run: the board check or the daily run.")
    action = body.get("action")
    at = str(body.get("time") or "")
    if action == "set" and not TIME.fullmatch(at):
        raise ValueError("Give a time of day as HH:MM, such as 05:15.")
    if action not in ("set", "remove"):
        raise ValueError("Say whether to set the run up or remove it.")
    try:
        _change(run, at if action == "set" else "")
    finally:
        changes += 1  # One that failed may have changed something before it did.
        _own.clear()
    try:
        with closing(store.connect()) as conn:
            note_seen(conn, run["id"], at if action == "set" else "", store.now())
            conn.commit()
    except (sqlite3.Error, store.Unusable):
        pass  # Without it, health.py goes by when it first sees the run at this time.
    return view()


def _change(run: dict[str, Any], at: str) -> None:
    """Set the run up at `at`, or with "", take it away."""
    system = _system()
    if system == "launchd":
        _launchd_set(run, at) if at else _launchd_remove(run)
    elif system == "systemd":
        _systemd_set(run, at) if at else _systemd_remove(run)
    elif at:
        exe, args = _command(run)
        _powershell(REGISTER, {"PYRITE_TASK_NAME": run["name"], "PYRITE_TASK_EXE": exe, "PYRITE_TASK_ARGS": args,
                               "PYRITE_TASK_DIR": str(store.CODE_ROOT), "PYRITE_TASK_AT": at,
                               "PYRITE_TASK_ABOUT": f"{run['does']} Set up from Pyrite's Settings tab."})
    else:
        _powershell(UNREGISTER, {"PYRITE_TASK_NAME": run["name"]})


# Since when each run has been set for the time it's set for: when Settings set or moved it, or when health.py first saw it at
# that time. A run isn't overdue for a time of day that had passed before then (#784).
SEEN = "schedule_seen:"


def note_seen(conn, run_id: str, at: str, when: str) -> None:
    """Note that a run is set for `at` as of `when`, or with "", that it starts by itself no more. The caller commits."""
    store.set_meta(conn, f"{SEEN}{run_id}", json.dumps({"time": at, "since": when}))


def seen_since(conn, run_id: str, at: str) -> str | None:
    """Since when a run has been set for `at`, or None when it was last known to be set for another time, or never seen."""
    try:
        note = json.loads(store.get_meta(conn, f"{SEEN}{run_id}") or "null")
        return str(note["since"]) if note and note["time"] == at else None
    except (ValueError, TypeError, KeyError):
        return None


# How long own_tasks keeps an answer. The Profile tab asks each time it opens, and while a new workspace is being set
# up the rail asks with every refresh.
OWN_TASKS_SECONDS = 60
_own: dict[str, Any] = {}
# A task's own switch, which is under Settings in its XML. Each trigger has an Enabled of its own, further up.
_SWITCH = re.compile(r"<Settings>.*?<Enabled>\s*(true|false)\s*</Enabled>", re.S | re.I)
_START = re.compile(r"<StartBoundary>\s*([^<\s]+)\s*</StartBoundary>", re.I)


def _own_task(name: str) -> dict[str, Any] | None:
    """One task in Task Scheduler's top folder, by name: its time of day and whether it's turned off, or None when
    there's none by that name. Raises OSError or TimeoutExpired when schtasks can't be asked."""
    done = subprocess.run(["schtasks.exe", "/Query", "/TN", f"\\{name}", "/XML"], capture_output=True, timeout=15,
                          creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
    if done.returncode:
        return None
    # The XML's first line says UTF-16, but schtasks writes it a byte to a character, in the console's encoding. Both
    # are read, in case a version writes what it says. Only the tags are looked at, and those are ASCII either way.
    xml = done.stdout.decode("utf-16" if b"\x00" in done.stdout else "utf-8", "replace")
    start, switch = _START.search(xml), _SWITCH.search(xml)
    return {"time": _time(start[1]) if start else None, "disabled": bool(switch and switch[1].lower() == "false")}


def own_tasks() -> dict[str, dict[str, Any] | None] | None:
    """Pyrite's own two tasks, asked for by name: for each run, None when it isn't set up, else its time of day and
    whether it's turned off. None when there's no scheduler to ask, or it couldn't be asked.

    `view` has PowerShell list every task, to find ones made by hand too, which takes two or three seconds. This asks
    schtasks about one task at a time, or launchctl or systemctl about one run, which takes a small part of that, so the
    Profile tab can say whether the runs are scheduled each time it opens. An answer is kept for a minute, and forgotten
    when `change` changes a run."""
    system = _system()
    if not system:
        return None
    if _own and _own.get("changes") == changes and time.monotonic() - _own["at"] < OWN_TASKS_SECONDS:
        return _own["tasks"]
    asked = changes
    tasks: dict[str, dict[str, Any] | None] | None = None
    if system == "windows":
        with suppress(OSError, subprocess.TimeoutExpired):
            tasks = {run["id"]: _own_task(run["name"]) for run in RUNS}
    elif system != "systemd" or not why_not():  # Else systemd doesn't answer for this user, so they're scheduled some other way, if at all.
        tasks = {run["id"]: _unix_own(system, run) for run in RUNS}
    _own.update(at=time.monotonic(), tasks=tasks, changes=asked)
    return tasks


# ---- launchd and systemd ----

LAUNCHD_PREFIX = "local.pyrite."
# A key launchd ignores, in each agent Pyrite writes. A file at one of its names without it was put there by hand.
LAUNCHD_MARK = "SetUpByPyrite"
# What `launchctl print` stops with for an agent that isn't loaded. Any other code, such as 125 over SSH, where there's
# no session to look in, says nothing about whether it is.
LAUNCHD_NOT_LOADED = 113
# How long launchd gets to let go of an agent before the new one is loaded in its place.
BOOTOUT_SECONDS = 5
# The first line of each systemd file Pyrite writes. A file at one of its names without it was put there by hand.
SYSTEMD_MARK = "# Set up from Pyrite's Settings › Daily run, which changes or removes this file. Edit it there."
# A user service's PATH leaves out ~/.local/bin, where Claude Code's installer puts it, and Homebrew's folders.
UNIX_PATH = ":".join((str(Path.home() / ".local" / "bin"), "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"))
_CRON_TIME = re.compile(r"^\s*(\d{1,2})\s+(\d{1,2})\s+\*\s+\*\s+\S+\s")
_ON_CALENDAR = re.compile(r"^\s*OnCalendar\s*=\s*(?:\S+\s+)?(\d{1,2}):(\d{2})", re.M)
_HOME_LINE = re.compile(r'^Environment="PYRITE_HOME=(.*)"$', re.M)
_EXEC_START = re.compile(r"^\s*ExecStart\s*=\s*(.+)$", re.M)


def _unit_dir() -> Path:
    """Where this system keeps a user's own agents or units."""
    if _system() == "launchd":
        return Path.home() / "Library" / "LaunchAgents"
    config = os.environ.get("XDG_CONFIG_HOME", "").strip()
    return (Path(config) if config else Path.home() / ".config") / "systemd" / "user"


def _tool(command: list[str]) -> str:
    """Run launchctl, systemctl or crontab, and hand back what it printed. Raises ScheduleError when it fails."""
    try:
        done = subprocess.run(command, capture_output=True, timeout=TIMEOUT_SECONDS, stdin=subprocess.DEVNULL)
    except FileNotFoundError as err:
        raise ScheduleError(f"{command[0]} isn't on this computer, so Pyrite can't reach it.") from err
    except subprocess.TimeoutExpired as err:
        raise ScheduleError(f"{command[0]} didn't answer within {TIMEOUT_SECONDS} seconds. Try again in a moment.") from err
    if done.returncode:
        said = [line.strip() for line in (done.stderr or b"").decode("utf-8", "replace").splitlines() if line.strip()]
        raise ScheduleError(f"{command[0]} refused: {said[0] if said else f'it stopped with code {done.returncode}'}", done.returncode)
    return (done.stdout or b"").decode("utf-8", "replace")


def _systemctl(*args: str) -> str:
    return _tool(["systemctl", "--user", *args])


def _gui() -> str:
    """This user's launchd domain. Only a Mac reaches it, where os.getuid exists."""
    return f"gui/{os.getuid()}"  # type: ignore[attr-defined,unused-ignore]


def _launchctl(*args: str) -> str:
    return _tool(["launchctl", *args])


def _program() -> list[str]:
    """This copy of Pyrite's Python and its entry point."""
    return [sys.executable, str(store.CODE_ROOT / "tools" / "pyrite.py")]


def _crontab(run: dict[str, Any]) -> list[dict[str, Any]]:
    """crontab lines that run the same command. A crontab that can't be read, or isn't there, has none."""
    try:
        text = _tool(["crontab", "-l"])
    except ScheduleError:
        return []
    found = []
    for line in text.splitlines():
        if line.lstrip().startswith("#") or not run["same"].search(line):
            continue
        when = _CRON_TIME.match(line)
        found.append({"name": "crontab", "time": f"{int(when[2]):02d}:{int(when[1]):02d}" if when else None})
    return found


def _write(path: Path, data: bytes) -> None:
    """Write a file whole: under a temporary name first, then renamed, so a failure never leaves half of one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".partial")
    partial.write_bytes(data)
    os.replace(partial, path)


# launchd

def _agent(run: dict[str, Any]) -> Path:
    return _unit_dir() / f"{LAUNCHD_PREFIX}{run['id']}.plist"


def _read_plist(path: Path) -> dict[str, Any] | None:
    try:
        found = plistlib.loads(path.read_bytes())
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None
    return found if isinstance(found, dict) else None


def _plist_time(agent: dict[str, Any]) -> str | None:
    when = agent.get("StartCalendarInterval")
    when = when[0] if isinstance(when, list) and when else when
    if isinstance(when, dict) and isinstance(when.get("Hour"), int) and isinstance(when.get("Minute"), int):
        return f"{when['Hour']:02d}:{when['Minute']:02d}"
    return None


def _other_home(named: Any) -> str:
    """The workspace a run opens, when that isn't this one, as after either was moved, or "" when it is."""
    if not isinstance(named, str) or not named.strip():
        return ""
    return "" if Path(named).resolve() == store.ROOT.resolve() else named


def _launchd_view(run: dict[str, Any]) -> dict[str, Any]:
    found = _read_plist(_agent(run))
    ours = found if found and found.get(LAUNCHD_MARK) is True else None
    loaded, unconfirmed = True, False
    if ours is not None:
        try:
            _launchctl("print", f"{_gui()}/{LAUNCHD_PREFIX}{run['id']}")
        except ScheduleError as err:
            loaded, unconfirmed = False, err.code != LAUNCHD_NOT_LOADED
    elsewhere = []
    folder = _unit_dir()
    for path in sorted(folder.glob("*.plist")) if folder.is_dir() else []:
        agent = _read_plist(path)
        if path == _agent(run) and agent and agent.get(LAUNCHD_MARK) is True:
            continue  # Pyrite's own for this run. The other run's has another command, so it never matches.
        program = " ".join(str(arg) for arg in (agent or {}).get("ProgramArguments") or [])
        if agent and run["same"].search(program):
            elsewhere.append({"name": path.name, "time": _plist_time(agent)})
    starts = " ".join(str(arg) for arg in (ours or {}).get("ProgramArguments") or [])
    return {"set": ours is not None, "time": _plist_time(ours) if ours else None, "disabled": ours is not None and not loaded,
            "unconfirmed": unconfirmed, "other_home": _other_home(((ours or {}).get("EnvironmentVariables") or {}).get("PYRITE_HOME")),
            "other_copy": bool(ours and str(store.CODE_ROOT) not in starts), "elsewhere": elsewhere + _crontab(run)}


def _launchd_set(run: dict[str, Any], at: str) -> None:
    hour, minute = (int(part) for part in at.split(":"))
    label = f"{LAUNCHD_PREFIX}{run['id']}"
    agent = {
        "Label": label,
        "ProgramArguments": [*_program(), run["command"]],
        "WorkingDirectory": str(store.CODE_ROOT),
        # The workspace by its whole path, so the run opens this one whatever .pyrite-home says later.
        "EnvironmentVariables": {"PYRITE_HOME": str(store.ROOT), "PATH": UNIX_PATH},
        "StartCalendarInterval": {"Hour": hour, "Minute": minute},
        # launchd keeps no output of its own, so a run that dies before it can say why on the dashboard says it here.
        "StandardOutPath": str(Path.home() / "Library" / "Logs" / "Pyrite" / f"{run['id']}.log"),
        "StandardErrorPath": str(Path.home() / "Library" / "Logs" / "Pyrite" / f"{run['id']}.log"),
        "ProcessType": "Background",
        "LowPriorityIO": True,
        LAUNCHD_MARK: True,
    }
    path = _agent(run)
    _refuse_hand_made_agent(path)
    domain = _gui()
    _launchd_unload(f"{domain}/{label}")
    (Path.home() / "Library" / "Logs" / "Pyrite").mkdir(parents=True, exist_ok=True)
    _write(path, plistlib.dumps(agent))
    try:
        _launchctl("bootstrap", domain, str(path))
    except ScheduleError:
        # launchd can still be letting go of the old one. Once more, after a moment, before saying it failed.
        time.sleep(1)
        _launchctl("bootstrap", domain, str(path))


def _refuse_hand_made_agent(path: Path) -> None:
    found = _read_plist(path) if path.exists() else None
    if path.exists() and not (found and found.get(LAUNCHD_MARK) is True):
        raise ValueError(f"{path} is already there and wasn't set up by Pyrite, so it's left alone. Remove or rename it, "
                         "then set the run up here.")


def _launchd_unload(target: str) -> None:
    """Unload an agent if it's loaded, and wait until launchd has let it go, which it does after bootout returns."""
    try:
        _launchctl("print", target)
    except ScheduleError:
        return  # Not loaded.
    _launchctl("bootout", target)
    deadline = time.monotonic() + BOOTOUT_SECONDS
    while time.monotonic() < deadline:
        try:
            _launchctl("print", target)
        except ScheduleError:
            return
        time.sleep(0.25)


def _launchd_remove(run: dict[str, Any]) -> None:
    _refuse_hand_made_agent(_agent(run))
    # A failure here stops before the file goes, so an agent launchd still holds is never left without one.
    _launchd_unload(f"{_gui()}/{LAUNCHD_PREFIX}{run['id']}")
    _agent(run).unlink(missing_ok=True)


# systemd

def _quote(text: str, command: bool = True) -> str:
    """A value as systemd reads it back exactly: in double quotes, with its specifiers escaped, and in ExecStart its
    variables too. Environment= expands no variables, so a $ there stays as it is."""
    if any(char in text for char in "\n\r\0"):
        raise ScheduleError("A path Pyrite would write into the timer has a line break in it, so it can't be set up.")
    escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    return f'"{escaped.replace("$", "$$") if command else escaped}"'


def _unit_files(run: dict[str, Any]) -> tuple[Path, Path]:
    folder = _unit_dir()
    return folder / f"{run['unit']}.service", folder / f"{run['unit']}.timer"


def _ours(path: Path) -> bool | None:
    """Whether a unit file is Pyrite's own: True, False for one put there by hand, None when there's none."""
    try:
        return path.read_text(encoding="utf-8").startswith(SYSTEMD_MARK)
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError):
        return False


def _timer_time(path: Path) -> str | None:
    try:
        found = _ON_CALENDAR.search(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError):
        return None
    return f"{int(found[1]):02d}:{found[2]}" if found else None


def _systemd_view(run: dict[str, Any]) -> dict[str, Any]:
    service, timer = _unit_files(run)
    ours = _ours(timer) is True
    enabled = False
    if ours:
        try:
            _systemctl("is-enabled", timer.name)
            enabled = True
        except ScheduleError:
            pass
    elsewhere = []
    folder = _unit_dir()
    for path in sorted(folder.glob("*.service")) if folder.is_dir() else []:
        if path == service or _ours(path):
            continue
        try:
            starts = " ".join(_EXEC_START.findall(path.read_text(encoding="utf-8")))
        except (OSError, UnicodeError):
            continue
        if run["same"].search(starts):
            elsewhere.append({"name": path.name, "time": _timer_time(path.with_suffix(".timer"))})
    try:
        written = service.read_text(encoding="utf-8") if ours else ""
    except (OSError, UnicodeError):
        written = ""
    starts, home = " ".join(_EXEC_START.findall(written)), _HOME_LINE.search(written)
    return {"set": ours, "time": _timer_time(timer) if ours else None, "disabled": ours and not enabled,
            "other_copy": bool(ours and str(store.CODE_ROOT) not in starts.replace("\\\\", "\\")),
            "other_home": _other_home(re.sub(r"\\(.)", r"\1", home[1]).replace("%%", "%") if home else ""),
            "elsewhere": elsewhere + _crontab(run)}


def _systemd_set(run: dict[str, Any], at: str) -> None:
    service, timer = _unit_files(run)
    for path in (service, timer):
        if _ours(path) is False:
            raise ValueError(f"{path} is already there and wasn't set up by Pyrite, so it's left alone. Remove or rename "
                             "it, then set the run up here.")
    command = " ".join(_quote(part) for part in _program())
    service_text = "\n".join((
        SYSTEMD_MARK,
        "[Unit]",
        f"Description=Pyrite: {run['label'].lower()}. {run['does']}",
        "After=network-online.target",
        "",
        "[Service]",
        "Type=oneshot",
        f"WorkingDirectory={str(store.CODE_ROOT).replace('%', '%%')}",
        f"Environment={_quote('PYRITE_HOME=' + str(store.ROOT), command=False)}",
        f"Environment={_quote('PATH=' + UNIX_PATH, command=False)}",
        f"ExecStart={command} {run['command']}",
        "Nice=10",
        "",
    ))
    timer_text = "\n".join((
        SYSTEMD_MARK,
        "[Unit]",
        f"Description=Start Pyrite's {run['label'].lower().removeprefix('the ')} each day",
        "",
        "[Timer]",
        f"OnCalendar=*-*-* {at}:00",
        # Started once it's back, when the computer was off or asleep at the time.
        "Persistent=true",
        "",
        "[Install]",
        "WantedBy=timers.target",
        "",
    ))
    _write(service, service_text.encode("utf-8"))
    _write(timer, timer_text.encode("utf-8"))
    _systemctl("daemon-reload")
    _systemctl("enable", "--now", timer.name)


def _systemd_remove(run: dict[str, Any]) -> None:
    service, timer = _unit_files(run)
    if _ours(timer) is None and _ours(service) is None:
        return
    if _ours(timer) is False or _ours(service) is False:
        raise ValueError(f"{timer.name} wasn't set up by Pyrite, so it's left alone.")
    try:
        _systemctl("is-enabled", timer.name)
        enabled = True
    except ScheduleError:
        enabled = False  # Not enabled, so there are only the files to take away.
    if enabled:
        # A failure here stops before the files go, so a timer systemd still runs is never left without them.
        _systemctl("disable", "--now", timer.name)
    timer.unlink(missing_ok=True)
    service.unlink(missing_ok=True)
    _systemctl("daemon-reload")


def _unix_view(system: str) -> dict[str, dict[str, Any]]:
    look = _launchd_view if system == "launchd" else _systemd_view
    return {run["id"]: look(run) for run in RUNS}


def _unix_own(system: str, run: dict[str, Any]) -> dict[str, Any] | None:
    """One run from its file, and whether it's turned off, which only launchd's or systemd's own word says: with no answer
    from either, it isn't."""
    if system == "launchd":
        agent = _read_plist(_agent(run))
        if not agent or agent.get(LAUNCHD_MARK) is not True:
            return None
        at, ask = _plist_time(agent), lambda: _launchctl("print", f"{_gui()}/{LAUNCHD_PREFIX}{run['id']}")
    else:
        _service, timer = _unit_files(run)
        if not _ours(timer):
            return None
        at, ask = _timer_time(timer), lambda: _systemctl("is-enabled", timer.name)
    try:
        ask()
        off = False
    except ScheduleError as err:
        off = err.code == LAUNCHD_NOT_LOADED if system == "launchd" else err.code is not None
    return {"time": at, "disabled": off}
