"""Coverage by role: for each track, what its postings ask for and how much of the fact bank backs it. Read only."""
import sqlite3
from contextlib import closing
from typing import Any

from .. import coverage, store
from ..steps import view_part


@view_part("coverage")
def _coverage_view(texts: dict[str, str], cfg: dict[str, Any]) -> dict[str, Any]:
    tracks: list[dict[str, Any]] = []
    try:
        conn = store.reader()
        if conn is not None:
            with closing(conn):
                tracks = coverage.by_track(conn, cfg, texts["facts"])
    except sqlite3.Error:
        tracks = []
    return {"coverage": {"tracks": tracks, "recent_days": coverage.RECENT_DAYS, "thin": coverage.THIN}}
