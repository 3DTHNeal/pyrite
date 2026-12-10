"""Blocked words: the terms the assay blocked in drafts, each to approve or leave blocked."""
import sqlite3
from contextlib import closing
from typing import Any

from .. import blocked, store
from ..steps import Draft, _list, drafter, view_part


def _read(cfg: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """The inbox, and the words left blocked."""
    try:
        conn = store.reader()
        if conn is None:
            return [], []
        with closing(conn):
            return blocked.inbox(conn, cfg), blocked.left(conn)
    except sqlite3.Error:
        return [], []


def _inbox(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    return _read(cfg)[0]


@drafter("blocked")
def _approve(texts: dict[str, Any], cfg: dict[str, Any], edits: dict[str, Any]) -> Draft:
    """It's true of me: the term goes into approved-terms.txt, as Skills and terms adds one. Only a term the inbox
    lists can be approved here, so this section can't be used to approve anything else."""
    listed = {row["term"].lower(): row["term"] for row in _inbox(cfg)}
    terms = []
    for raw in _list(edits.get("approve"), "Terms to approve", str):
        term = listed.get(raw.strip().lower())
        if term is None:
            raise ValueError(f"“{raw.strip()}” isn't in the blocked words any more. Reload the Profile tab to see the latest.")
        terms.append(term)
    return Draft({**texts, "terms": blocked.approve(texts["terms"], terms)}, len(terms), [], {})


@view_part("blocked")
def _blocked_view(texts: dict[str, str], cfg: dict[str, Any]) -> dict[str, Any]:
    rows, left = _read(cfg)
    return {"blocked_terms": rows, "blocked_left": left}
