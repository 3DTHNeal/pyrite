"""Shows a message in this computer's notification area, with nothing to install.

The dashboard runs without a window of its own, so a notification is the one place it can show something only the
person at this computer sees. Each system has a built-in way to raise one: a toast through Windows PowerShell, AppleScript
on macOS, and notify-send on Linux. The text travels as data, in environment variables or, on Linux, as arguments, and
is never spliced into a script, so nothing in it can run. An argument can be listed by any account on this computer,
so `private` says whether a secret may go in. A failure returns False rather than raising, and the caller offers another
way to get the same information.
"""
import base64
import os
import shutil
import subprocess
import sys

TIMEOUT_SECONDS = 15
# Windows only shows toasts from an app it knows. Windows PowerShell's own id is on every copy of Windows 10 and 11.
WINDOWS_APP_ID = "{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe"
# The reminder scenario keeps the toast on screen until it's closed, so a code stays readable while it's typed, but
# Windows only honours it when the toast has a button. The one button is Windows' own dismiss, labelled Close: a
# button called Dismiss reads as turning something down, and closing a notice decides nothing.
WINDOWS_CLOSE_LABEL = "Close"
WINDOWS_SCRIPT = """
$ErrorActionPreference = 'Stop'
$null = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
$null = [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
$title = [Security.SecurityElement]::Escape($env:PYRITE_NOTIFY_TITLE)
$body = [Security.SecurityElement]::Escape($env:PYRITE_NOTIFY_BODY)
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$text = "<visual><binding template='ToastGeneric'><text>$title</text><text>$body</text></binding></visual>"
$close = [Security.SecurityElement]::Escape($env:PYRITE_NOTIFY_CLOSE)
$actions = "<actions><action content='$close' arguments='dismiss' activationType='system'/></actions>"
$xml.LoadXml("<toast scenario='reminder'>$text$actions</toast>")
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:PYRITE_NOTIFY_APP).Show([Windows.UI.Notifications.ToastNotification]::new($xml))
"""
# osascript's arguments can be listed by any account, so on macOS the text travels in the environment too. The script
# asks a shell for each part: a quoted variable is expanded as data, never run, printf is a builtin, so it starts no
# process whose arguments could be listed, and `do shell script` reads what it prints as UTF-8.
MAC_READ = 'printf %s "$PYRITE_NOTIFY_{}"'
MAC_SCRIPT = "display notification (do shell script \"{}\") with title (do shell script \"{}\")".format(
    MAC_READ.format("BODY").replace('"', '\\"'), MAC_READ.format("TITLE").replace('"', '\\"'))


def _command(title: str, body: str) -> tuple[list[str], dict[str, str]] | None:
    env = dict(os.environ)
    if sys.platform == "win32":
        # Windows PowerShell 5.1, not pwsh: only 5.1 can load the Windows notification classes this way.
        exe = shutil.which("powershell.exe")
        if not exe:
            return None
        env.update(PYRITE_NOTIFY_TITLE=title, PYRITE_NOTIFY_BODY=body, PYRITE_NOTIFY_APP=WINDOWS_APP_ID,
                   PYRITE_NOTIFY_CLOSE=WINDOWS_CLOSE_LABEL)
        encoded = base64.b64encode(WINDOWS_SCRIPT.encode("utf-16-le")).decode()
        return [exe, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded], env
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


def send(title: str, body: str) -> bool:
    """Show a notification. True if the system took it, which doesn't promise anyone saw it."""
    found = _command(title, body)
    if not found:
        return False
    command, env = found
    try:
        result = subprocess.run(command, env=env, capture_output=True, stdin=subprocess.DEVNULL, timeout=TIMEOUT_SECONDS,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0
