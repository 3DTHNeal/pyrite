"""Coverage by kind of role: for each track, how much of the fact bank speaks to what its postings ask for.

What a posting asks for is read with the skill terms under [scoring] keywords, the same patterns that score it, and a
fact speaks to one when its line matches the pattern. Nothing here is AI and nothing is written: it counts. A term
many postings ask for that one fact or none backs is thin, and a fact about it, if it's true, helps every draft for
that kind of role.
"""
import re
from datetime import UTC, datetime, timedelta
from typing import Any

from . import factsdoc
from .checks import term_label

# Postings first seen within this many days count, so the picture follows what the boards ask for now.
RECENT_DAYS = 90
# A term backed by this many fact lines or fewer is thin.
THIN = 1
# Thin terms named for each track, the most asked first.
THIN_NAMED = 8


def fact_lines(facts: str) -> list[tuple[str, str]]:
    """Each fact the drafts may use, as (section title, text). Contact, Timeline and the excluded sections aren't facts."""
    doc = factsdoc.Doc(facts)
    return [(section.title, item.text) for section in doc.sections() if section.kind == "facts" for item in doc.items(section)]


def _patterns(cfg: dict[str, Any]) -> list[re.Pattern[str]]:
    found = []
    for row in cfg.get("scoring", {}).get("keywords", []):
        try:
            found.append(re.compile(str(row[0]), re.I))
        except (re.error, IndexError, TypeError):
            continue  # doctor names a pattern that won't compile; here it just counts nothing.
    return found


def by_track(conn, cfg: dict[str, Any], facts: str, now: datetime | None = None) -> list[dict[str, Any]]:
    """A row a track, in search.toml's order: how many recent postings it has, what they ask for (each skill term with
    how many postings ask and how many fact lines back it, and the sections those lines are in), the share of asks
    the fact bank backs, weighted by how many postings ask, and the thin terms."""
    since = ((now or datetime.now(UTC)) - timedelta(days=RECENT_DAYS)).strftime("%Y-%m-%dT%H:%M:%S")
    patterns = _patterns(cfg)
    lines = fact_lines(facts)
    backing = {pattern.pattern: [title for title, text in lines if pattern.search(text)] for pattern in patterns}
    postings: dict[str, list[str]] = {}
    for row in conn.execute("SELECT track, description FROM jobs WHERE track IS NOT NULL AND track != '' "
                            "AND description IS NOT NULL AND description != '' AND first_seen >= ?", (since,)):
        postings.setdefault(row["track"], []).append(row["description"])
    out = []
    for track in cfg.get("track", []):
        name = str(track.get("name", "")) if isinstance(track, dict) else ""
        if not name:
            continue
        texts = postings.get(name, [])
        asks: list[dict[str, Any]] = []
        for pattern in patterns:
            found = [hit for text in texts if (hit := pattern.search(text))]
            if not found:
                continue
            titles = backing[pattern.pattern]
            asks.append({"term": term_label(found[0]), "postings": len(found), "facts": len(titles),
                         "sections": list(dict.fromkeys(titles))})
        asks.sort(key=lambda ask: (-ask["postings"], ask["facts"], ask["term"].lower()))
        asked = sum(ask["postings"] for ask in asks)
        covered = sum(ask["postings"] for ask in asks if ask["facts"])
        out.append({"track": name, "postings": len(texts), "asks": asks,
                    "pct": round(100 * covered / asked) if asked else None,
                    "thin": [ask for ask in asks if ask["facts"] <= THIN][:THIN_NAMED]})
    return out
