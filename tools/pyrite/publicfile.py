"""A public file that's the same for everyone, fetched whole, boiled down to what Pyrite uses and kept in the workspace.

The first one asked for is waited for. After that nobody waits: an old copy is shown while a newer one is looked for, a
failure is said beside the copy there is, and it's an hour before the same thing is tried again unless someone asks.
"""
import http.client
import json
import threading
import time
import urllib.error
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import net, store, util

RECHECK_DAYS = 30
RETRY_SECONDS = 3600


class Unavailable(Exception):
    """The file couldn't be had, with the reason in words."""


class Missing(Unavailable):
    """There's no such file, which is how a year not out yet looks."""


def download(url: str) -> bytes:
    host = url.split("/")[2]
    try:
        return net.fetch(url, max_bytes=net.MAX_DATA_FILE, timeout=60).body
    except urllib.error.HTTPError as err:
        err.close()
        raise (Missing if err.code == 404 else Unavailable)(f"{host} answered {err.code}.") from err
    except (OSError, http.client.HTTPException) as err:  # The second for an answer cut short.
        raise Unavailable(f"Couldn't reach {host}: {getattr(err, 'reason', err)}") from err


def number(text: str) -> float | None:
    """A cell's number, or None where there isn't one."""
    try:
        found = float(text.replace(",", ""))
    except ValueError:
        return None
    return found if abs(found) < float("inf") else None


class Kept:
    """One such file. `build` fetches it and gives what to keep, or raises Unavailable, and `whole` is whether what's on the
    disk is what this version keeps, all of it, since a page reads it row by row."""

    def __init__(self, name: str, build: Callable[[], dict[str, Any]], whole: Callable[[Any], bool]) -> None:
        self.name, self.build, self.whole = name, build, whole
        self.fetching = threading.Lock()  # Held for as long as the file takes to come, and only by whoever fetches it.
        self.held: dict[str, Any] | None = None
        self.failed: tuple[float, str] | None = None

    def path(self) -> Path:
        return store.ROOT / "data" / "market" / "occupations" / f"{self.name}.json"

    def forget(self) -> None:
        """Drop what's held in memory. The file stays."""
        self.held = self.failed = None

    def old(self) -> bool:
        try:
            return time.time() - self.path().stat().st_mtime > RECHECK_DAYS * 86400
        except OSError:
            return True

    def _read(self) -> dict[str, Any] | None:
        try:
            held = json.loads(self.path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return held if self.whole(held) else None

    def _refresh(self) -> None:
        """Fetch it and keep it, or note why it couldn't be had. The caller holds the lock."""
        try:
            self.held = self.build()
        except Unavailable as err:
            self.failed = (time.monotonic(), str(err))
            return
        self.failed = None
        try:
            util.write_atomic(self.path(), json.dumps(self.held, separators=(",", ":")))
        except OSError as err:  # Good until Pyrite stops, and asked for again then.
            self.failed = (time.monotonic(), f"The figures came, and couldn't be kept: {err.strerror or err}.")

    def _behind(self) -> None:
        """Look for a newer one while the page shows the one there is."""
        if not self.fetching.acquire(blocking=False):
            return  # It's being done.

        def look() -> None:
            try:
                self._refresh()
            finally:
                self.fetching.release()
        threading.Thread(target=look, daemon=True).start()

    def get(self, again: bool = False) -> tuple[dict[str, Any] | None, str]:
        """What it holds, and what went wrong the last time it was asked for, if it did. `again` is Try again: what failed is
        asked for now."""
        if self.held is None:
            self.held = self._read()
        failed = self.failed
        waiting = failed is not None and time.monotonic() - failed[0] < RETRY_SECONDS
        if self.held is None or (again and failed):
            if again or not waiting:
                with self.fetching:
                    if self.failed is failed and (self.held is None or again):  # Otherwise whoever had the lock has the answer.
                        self._refresh()
        elif self.old() and not waiting:
            self._behind()
        return self.held, self.failed[1] if self.failed else ""
