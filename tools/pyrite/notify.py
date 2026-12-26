"""Shows a message in this computer's notification area, with nothing to install.

The dashboard runs without a window of its own, so a notification is the one place it can show something only the
person at this computer sees. Each system has a built-in way to raise one: a toast through Windows PowerShell, AppleScript
on macOS, and notify-send on Linux. The text travels as data, in environment variables or, on Linux, as arguments, and
is never spliced into a script, so nothing in it can run. An argument can be listed by any account on this computer,
so `private` says whether a secret may go in. A failure returns False rather than raising, and the caller offers another
way to get the same information.

On Windows a notification stays on screen until it's closed, since what it tells often happens with nobody there. So that
they don't pile up, there are normally two at most: one alert, which takes the unread ones' lines in with it and closes
them all in one press, and one code. Neither touches the other. When Pyrite can't tell what's unread, it leaves it there.
"""
import base64
import hashlib
import json
import math
import os
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
from collections.abc import Sequence
from contextlib import closing, suppress
from pathlib import Path
from time import monotonic
from typing import Any

from . import store

TIMEOUT_SECONDS = 15
# Set to anything, no notification is shown and `send` says so. The tests set it, and whatever they start inherits it:
# they once put 39 alerts on a real screen each time they ran, each saying that a run had failed.
QUIET = "PYRITE_NO_NOTIFICATIONS"
# Windows only shows toasts from an app it knows. Windows PowerShell's own id is on every copy of Windows 10 and 11.
WINDOWS_APP_ID = "{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe"
# The reminder scenario keeps the toast on screen until it's closed, so a code stays readable while it's typed, but
# Windows only honours it when the toast has a button. The one button is Windows' own dismiss, labelled Close: a
# button called Dismiss reads as turning something down, and closing a notice decides nothing.
WINDOWS_CLOSE_LABEL = "Close"
WINDOWS_CLOSE_ALL_LABEL = "Close all"
# LAST is the tag of the alert the WITH_ text already holds, along with the new one. While that alert is still there, it's
# unread, so the WITH_ text takes its place. Once it's closed, or when Windows can't say, the new one is shown by itself.
# ONLY clears the group first. An old toast is always taken away before the new one is shown: shown under a tag still in
# use, the new one makes no popup. Nor is a toast ever given a time to expire at, which leaves it on screen, out of reach.
WINDOWS_SCRIPT = """
$ErrorActionPreference = 'Stop'
$null = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
$null = [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
$app = $env:PYRITE_NOTIFY_APP
$group = $env:PYRITE_NOTIFY_GROUP
$last = $env:PYRITE_NOTIFY_LAST
$title, $body, $close = $env:PYRITE_NOTIFY_TITLE, $env:PYRITE_NOTIFY_BODY, $env:PYRITE_NOTIFY_CLOSE
$history = [Windows.UI.Notifications.ToastNotificationManager]::History
$unread = $false
if ($last) {
    try { foreach ($toast in $history.GetHistory($app)) { if ($toast.Tag -ceq $last -and $toast.Group -ceq $group) { $unread = $true } } } catch {}
}
if ($unread) { $title, $body, $close = $env:PYRITE_NOTIFY_WITH_TITLE, $env:PYRITE_NOTIFY_WITH_BODY, $env:PYRITE_NOTIFY_WITH_CLOSE }
$title = [Security.SecurityElement]::Escape($title)
$body = [Security.SecurityElement]::Escape($body)
$close = [Security.SecurityElement]::Escape($close)
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$text = "<visual><binding template='ToastGeneric'><text>$title</text><text>$body</text></binding></visual>"
$actions = "<actions><action content='$close' arguments='dismiss' activationType='system'/></actions>"
$xml.LoadXml("<toast scenario='reminder'>$text$actions</toast>")
$new = [Windows.UI.Notifications.ToastNotification]::new($xml)
$new.Tag = $env:PYRITE_NOTIFY_TAG
$new.Group = $group
$notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app)
if ($unread) { try { $history.Remove($last, $group, $app) } catch {} }
if ($env:PYRITE_NOTIFY_ONLY) { try { $history.RemoveGroup($group, $app) } catch {} }
$notifier.Show($new)
if ($unread) { 'with' } else { 'alone' }
"""
WINDOWS_REMOVE = """
$ErrorActionPreference = 'Stop'
$null = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
$history = [Windows.UI.Notifications.ToastNotificationManager]::History
if ($env:PYRITE_NOTIFY_TAG) { $history.Remove($env:PYRITE_NOTIFY_TAG, $env:PYRITE_NOTIFY_GROUP, $env:PYRITE_NOTIFY_APP) }
else { $history.RemoveGroup($env:PYRITE_NOTIFY_GROUP, $env:PYRITE_NOTIFY_APP) }
"""
# A toast shows four rows under its title and cuts off the rest. A row holds at least this many characters of ordinary
# words, as measured on Windows 11.
WINDOWS_ROWS = 4
WINDOWS_ROW = 50
OPEN = "Open Pyrite to see them."
# How long an alert waits for another one being shown, which takes a second or three. It comes out of TIMEOUT_SECONDS, so
# a caller holding the database holds it no longer for this.
NOTE_SECONDS = 5
REMOVING = "pyrite-remove-code"
# osascript's arguments can be listed by any account, so on macOS the text travels in the environment too. The script
# asks a shell for each part: a quoted variable is expanded as data, never run, printf is a builtin, so it starts no
# process whose arguments could be listed, and `do shell script` reads what it prints as UTF-8.
MAC_READ = 'printf %s "$PYRITE_NOTIFY_{}"'
MAC_SCRIPT = "display notification (do shell script \"{}\") with title (do shell script \"{}\")".format(
    MAC_READ.format("BODY").replace('"', '\\"'), MAC_READ.format("TITLE").replace('"', '\\"'))


# An alert: its title, body and line, and the `about` and `adds` that `send` was given.
Alert = dict[str, Any]

_code_lock = threading.Lock()
_code_sent = False  # By this process.
_removals: dict[str, threading.Timer] = {}


def _group(what: str) -> str:
    """This workspace's own, so another's alerts are never taken for its. Windows once allowed only 16 characters."""
    return f"{what}-{hashlib.sha256(str(store.ROOT).encode('utf-8', 'surrogatepass')).hexdigest()[:8]}"


def _windows(script: str, **said: str) -> tuple[list[str], dict[str, str]] | None:
    # Windows PowerShell 5.1, not pwsh: only 5.1 can load the Windows notification classes this way.
    exe = shutil.which("powershell.exe")
    if not exe:
        return None
    parts = {"app": WINDOWS_APP_ID, "tag": "", "last": "", "only": "", **said}
    env = {**os.environ, **{f"PYRITE_NOTIFY_{name.upper()}": value for name, value in parts.items()}}
    return [exe, "-NoProfile", "-NonInteractive", "-EncodedCommand", base64.b64encode(script.encode("utf-16-le")).decode()], env


def decoded(command: list[str]) -> str:
    """The script in a command `_windows` made."""
    return base64.b64decode(command[-1]).decode("utf-16-le")


def _command(title: str, body: str) -> tuple[list[str], dict[str, str]] | None:
    env = dict(os.environ)
    if sys.platform == "darwin":
        exe = shutil.which("osascript")
        env.update(PYRITE_NOTIFY_TITLE=title, PYRITE_NOTIFY_BODY=body)
        return ([exe, "-e", MAC_SCRIPT], env) if exe else None
    exe = shutil.which("notify-send")
    # "--" ends the options, so a message that starts with a dash is still a message.
    return ([exe, "--app-name=Pyrite", "--urgency=critical", "--", title, body], env) if exe else None


def private() -> bool:
    """Whether the text reaches the notification without passing through a command line, which any account on this
    computer can list. On Windows and macOS it travels in the environment, which only this account can read.
    notify-send takes it as arguments, so a secret mustn't go in a notification on Linux."""
    return sys.platform in ("win32", "darwin")


def _run(found: tuple[list[str], dict[str, str]] | None, seconds: float = TIMEOUT_SECONDS) -> str | None:
    """What the command said, or None if it couldn't run or failed. Every notification starts here."""
    if not found or os.environ.get(QUIET):
        return None
    command, env = found
    try:
        result = subprocess.run(command, env=env, capture_output=True, stdin=subprocess.DEVNULL, timeout=seconds,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    return bytes(result.stdout or b"").decode("ascii", "replace").strip() if result.returncode == 0 else None


# ---- one alert that collects the unread ones, on Windows ----

def note_path() -> Path:
    """What the last alert held, so the next can take it in. It's this computer's own and matters only until that alert is
    closed, so it isn't kept in the workspace."""
    return Path(tempfile.gettempdir()) / f"pyrite-{_group('alerts')}.db"


def _together(new: Alert, earlier: Sequence[Alert]) -> list[Alert]:
    """The new alert and the unread ones it takes in, newest first. One goes once newer ones have told of everything it
    was about, as a recovery does of the failure before it, or when the same line comes again, unless each is news of its own."""
    kept = [new]
    for old in earlier:
        left = [name for name in old["about"] if name not in new["about"]]
        if (left or not old["about"]) and (new["adds"] or old["line"] != new["line"]):
            kept.append({**old, "about": left})
    return kept


def _text(alerts: list[Alert]) -> dict[str, str]:
    """What a notification of these says. As many lines as fit, newest first, and how many more there are."""
    if len(alerts) == 1:
        return {"title": alerts[0]["title"], "body": alerts[0]["body"], "close": WINDOWS_CLOSE_LABEL}
    shown: list[str] = []
    room = WINDOWS_ROWS - 1  # The last row says what to open.
    for alert in alerts:
        room -= math.ceil(len(alert["line"]) / WINDOWS_ROW)
        if shown and room < 0:
            break
        shown.append(alert["line"])
    more = len(alerts) - len(shown)
    return {"title": f"Pyrite: {len(alerts)} alerts", "close": WINDOWS_CLOSE_ALL_LABEL,
            "body": "\n".join([*shown, f"And {more} more. {OPEN}" if more else OPEN])}


def _noted(text: Any) -> list[Alert]:
    """The alerts a note holds, or none when it holds anything else."""
    try:
        alerts = json.loads(text)
    except (TypeError, ValueError):
        return []
    good = isinstance(alerts, list) and all(isinstance(a, dict) and all(isinstance(a.get(part), str) for part in ("title", "body", "line"))
                                            and isinstance(a.get("about"), list) and all(isinstance(x, str) for x in a["about"])
                                            for a in alerts)
    return alerts if good else []


def _collect(new: Alert) -> bool:
    """Show an alert in place of the one before, holding what that held if it's still unread. The note of what it held is
    locked meanwhile, so two at the same moment, from the dashboard and a run, both end up in one. When the note can't be
    used, the alert is shown by itself, and whatever is there is left."""
    begun = monotonic()

    def show(last: str = "", earlier: Sequence[Alert] = ()) -> tuple[str, list[Alert]] | None:
        """Show it, with the earlier ones if `last`, which held them, is still unread. Its tag and what it holds."""
        tag, both = secrets.token_hex(8), _together(new, earlier)
        said = _run(_windows(WINDOWS_SCRIPT, group=_group("alerts"), tag=tag, last=last, **_text([new]),
                             **{f"with_{part}": text for part, text in _text(both).items()}),
                    TIMEOUT_SECONDS - (monotonic() - begun))
        return None if said is None else (tag, both if said == "with" else [new])

    shown = None
    for _ in range(2):  # Once more after a damaged note is thrown away.
        try:
            with closing(sqlite3.connect(note_path(), timeout=NOTE_SECONDS, isolation_level=None)) as conn:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute("CREATE TABLE IF NOT EXISTS last (tag TEXT, alerts TEXT)")
                tag, alerts = conn.execute("SELECT tag, alerts FROM last").fetchone() or ("", "")
                earlier = _noted(alerts)
                shown = show(str(tag) if earlier else "", earlier)
                if shown:
                    conn.execute("DELETE FROM last")
                    conn.execute("INSERT INTO last VALUES (?, ?)", (shown[0], json.dumps(shown[1])))
                    conn.execute("COMMIT")
                return shown is not None
        except (sqlite3.OperationalError, OSError):
            break  # Held by another for too long, or nowhere to keep it.
        except sqlite3.DatabaseError:
            if shown:
                break
            with suppress(OSError):
                note_path().unlink()
    return shown is not None or show() is not None


def send(title: str, body: str, line: str, about: Sequence[str] = (), adds: bool = False) -> bool:
    """Show an alert. True if the system took it, which doesn't promise anyone saw it. `line` says it in one sentence, for
    when it's one of several. `about` names what it gives the latest on, so that it takes the place of an unread one about
    the same, and `adds` says that the same line again is more news, not the same."""
    if os.environ.get(QUIET):
        return False
    if sys.platform == "win32":
        return _collect({"title": title, "body": body, "line": line, "about": list(about), "adds": adds})
    return _run(_command(title, body)) is not None


def take_back(about: str) -> None:
    """Take an alert that's settled off the screen, when all it says is `about` that. One that says more stays, since what
    it shows can't be changed without popping it up again. Never raises."""
    if sys.platform != "win32" or os.environ.get(QUIET) or not note_path().exists():
        return
    with suppress(sqlite3.Error, OSError), closing(sqlite3.connect(note_path(), timeout=NOTE_SECONDS, isolation_level=None)) as conn:
        conn.execute("BEGIN IMMEDIATE")
        tag, alerts = conn.execute("SELECT tag, alerts FROM last").fetchone() or ("", "")
        held = _noted(alerts)
        if held and all(alert["about"] == [about] for alert in held) \
                and _run(_windows(WINDOWS_REMOVE, group=_group("alerts"), tag=str(tag))) is not None:
            conn.execute("DELETE FROM last")
        conn.execute("COMMIT")


# ---- one code at a time ----

def send_code(title: str, body: str, code_id: str) -> bool:
    """Show a code, in place of any before it, which stopped working when this one was made. True as for `send`."""
    global _code_sent
    if sys.platform != "win32":
        return _run(_command(title, body)) is not None
    with _code_lock:
        _code_sent = True
        return _run(_windows(WINDOWS_SCRIPT, group=_group("code"), tag=code_id, only="1", title=title, body=body,
                             close=WINDOWS_CLOSE_LABEL)) is not None


def remove_code(code_id: str, after: float = 0) -> None:
    """Take a code that no longer works off the screen, now or in `after` seconds, without waiting for it. Only that code
    goes, never a newer one. Never raises: what becomes of a notification mustn't stop a code being used or refused."""
    if sys.platform != "win32" or os.environ.get(QUIET):
        return

    def remove() -> None:
        _removals.pop(code_id, None)
        _run(_windows(WINDOWS_REMOVE, group=_group("code"), tag=code_id))

    if waiting := _removals.pop(code_id, None):
        waiting.cancel()
    timer = threading.Timer(after, remove)
    timer.name, timer.daemon = REMOVING, True
    _removals[code_id] = timer
    try:
        timer.start()
    except RuntimeError:  # No thread to be had.
        _removals.pop(code_id, None)


def remove_old_codes() -> None:
    """As the dashboard starts: take away a code left by one that stopped, which no longer works. Never one sent since."""
    def remove() -> None:
        with _code_lock:
            if not _code_sent:
                _run(_windows(WINDOWS_REMOVE, group=_group("code")))

    if sys.platform == "win32" and not os.environ.get(QUIET):
        with suppress(RuntimeError):
            threading.Thread(target=remove, name=REMOVING, daemon=True).start()
