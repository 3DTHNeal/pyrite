"""Notifications for what happens while the dashboard is closed: a run that finished or failed, mail that looks like
a reply or a scam, and a job that closes within two days.

The pan and the daily run happen early in the morning with no window, and what they find waits on the dashboard. Each
of these is off unless chosen under [dashboard] in search.toml, from Settings › Dashboard, and none is ever sent from the
demo. A notification says how many, never which employer or why, so nothing about the search shows on a lock screen.
Windows' toast can't open the page when clicked, so each says to open Pyrite. A notification that fails is dropped:
it never fails the run it reports on.
"""
import functools
from collections.abc import Callable, Sequence
from datetime import date
from typing import Any, TypeVar

from . import deadline, inbox, notify, store

CLOSING_DAYS = 2
# The day the last "closes soon" notification went out, so a second pan that day doesn't repeat it.
CLOSING_META = "notified_closing_on"
# Jobs you've put work into. A prospect no one has looked at yet waits on the to-do list instead.
WORKING_ON = ("shortlisted", "needs_fix", "ready")
OPEN = "Open Pyrite to see them."


F = TypeVar("F", bound=Callable[..., None])


def _quietly(func: F) -> F:
    """Nothing that goes wrong with a notification, or with counting for one, may stop the run it reports on."""
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> None:
        try:
            func(*args, **kwargs)
        except Exception:
            pass
    return wrapper  # type: ignore[return-value]


def enabled(cfg: dict[str, Any], what: str) -> bool:
    """Whether the switch for `what` ("run", "mail" or "closing") is on, and this isn't the demo."""
    return not store.IS_EXAMPLE and (cfg.get("dashboard") or {}).get(f"notify_{what}") is True


def _send(title: str, body: str, line: str, about: Sequence[str] = (), adds: bool = False) -> None:
    notify.send(title, body, line, about, adds)


def _count(number: int, one: str, many: str) -> str:
    return f"{number} {one if number == 1 else many}"


@_quietly
def after_task(conn, cfg: dict[str, Any], kind: str, ok: bool) -> None:
    """After a run: whether it failed or stopped, and after the daily run, how many drafts are ready and blocked."""
    if not enabled(cfg, "run"):
        return
    from .tasks import CLAUDE, LABELS, SWEEP, TAILOR

    # As the health check names them, so its "back to normal" takes the place of the failure told here. A run that finished
    # is about its drafts too, which neither that nor a later failure tells of.
    about = {CLAUDE: ("run",), SWEEP: ("pan",)}.get(kind, ())
    if not ok:
        name = "daily run" if kind == CLAUDE else LABELS.get(kind, "run")
        _send(f"Pyrite: the {name} didn't finish", "It failed or stopped. Open Pyrite to see why.", f"The {name} didn't finish.", about)
        return
    if kind == SWEEP:
        return  # What the pan finds is told by mail_found and closing.
    if kind in (CLAUDE, TAILOR):
        ready = conn.execute("SELECT COUNT(*) FROM jobs WHERE status = 'ready' AND posting_closed_at IS NULL").fetchone()[0]
        blocked = conn.execute("SELECT COUNT(*) FROM jobs WHERE status = 'needs_fix' AND posting_closed_at IS NULL").fetchone()[0]
        name = "daily run" if kind == CLAUDE else "tailoring batch"
        counts = f"{_count(ready, 'draft', 'drafts')} ready to send, {blocked} blocked."
        _send(f"Pyrite: the {name} finished", f"{counts} {OPEN if ready or blocked else ''}".strip(), f"The {name} finished: {counts}", (*about, "finished"))


@_quietly
def mail_found(cfg: dict[str, Any], result: dict[str, Any]) -> None:
    """After a mail check: how many possible replies and scams it found, if any. One that failed partway still tells what
    it found, since the next check won't find it again, and says that it read only part."""
    if not enabled(cfg, "mail"):
        return
    replies, scams = inbox.emails(result.get("found") or []), len(result.get("alerts") or [])
    if not replies and not scams:
        return
    parts = ([_count(replies, "possible reply", "possible replies")] if replies else []) \
        + ([_count(scams, "possible scam", "possible scams")] if scams else [])
    part = "" if result.get("state") == "ok" else ", though only part of it could be read"
    text = f"{' and '.join(parts)} in your mail{part}."
    _send("Pyrite: mail to look at", f"{text} {OPEN}", f"{' and '.join(parts)} in mail{part}.", adds=True)


@_quietly
def closing(conn, cfg: dict[str, Any], today: date | None = None) -> None:
    """Once a day at most: how many jobs you're working on close within two days."""
    if not enabled(cfg, "closing"):
        return
    today = today or date.today()
    if store.get_meta(conn, CLOSING_META) == today.isoformat():
        return
    marks = ", ".join("?" * len(WORKING_ON))
    rows = conn.execute(f"SELECT description, app_folder, location, closes_on, board_closes_on, url FROM jobs WHERE status IN ({marks})"
                        " AND posting_closed_at IS NULL", WORKING_ON).fetchall()
    soon = 0
    for row in rows:
        folder = store.ROOT / row["app_folder"] if row["app_folder"] else None
        # The day the dashboard shows, by a date you set or one its board has moved. A floor, "at least until", isn't when
        # the job closes, so it isn't counted (#460).
        info = deadline.for_stored(dict(row), folder, today, deadline.your_places(cfg))
        days = info["days_to_deadline"]
        soon += days is not None and 0 <= days <= CLOSING_DAYS and bool(info["deadline_firm"])
    if not soon:
        return
    store.set_meta(conn, CLOSING_META, today.isoformat())
    conn.commit()
    text = f"{_count(soon, 'job closes', 'jobs close')} within two days."
    _send("Pyrite: closing soon", f"{text} {OPEN}", text, about=("closing",))
