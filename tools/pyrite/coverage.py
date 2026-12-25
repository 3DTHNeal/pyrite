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
# A term backed by this many fact lines or fewer is thin, and doesn't count toward the share backed.
THIN = 1
# Thin terms named for each track, the most asked first.
THIN_NAMED = 8
# The most recent postings read for each track. Each is searched with every skill pattern, so this bounds the work.
MAX_POSTINGS = 300

# The last answer, kept until the postings, the fact bank, the patterns or the day change: the Profile tab asks for it
# twice a page, once for the section's summary and once for the section.
_last: tuple[tuple[Any, ...], list[dict[str, Any]]] | None = None


def fact_lines(facts: str) -> list[tuple[str, str]]:
    """Each fact the drafts may use, as (section title, text). Contact, Timeline and the excluded sections aren't facts."""
    doc = factsdoc.Doc(facts)
    return [(section.title, factsdoc.split_id(item.text)[0]) for section in doc.sections() if section.kind == "facts"
            for item in doc.items(section)]


def _patterns(cfg: dict[str, Any]) -> list[re.Pattern[str]]:
    """The skill patterns, each once. One that won't compile, or that matches empty text and so would count as asked
    by every posting and backed by every fact, counts nothing."""
    found: dict[str, re.Pattern[str]] = {}
    for row in cfg.get("scoring", {}).get("keywords", []):
        try:
            pattern = re.compile(str(row[0]), re.I)
        except (re.error, IndexError, TypeError):
            continue  # doctor names a pattern that won't compile.
        if pattern.search("") is None:
            found.setdefault(pattern.pattern, pattern)
    return list(found.values())


def by_track(conn, cfg: dict[str, Any], facts: str, now: datetime | None = None) -> list[dict[str, Any]]:
    """A row a track, in search.toml's order: how many recent postings it has, what they ask for (each skill term with
    how many postings ask and how many fact lines back it, and the sections those lines are in), the share of asks
    backed by more than THIN fact lines, weighted by how many postings ask, and the thin terms."""
    global _last
    since = ((now or datetime.now(UTC)) - timedelta(days=RECENT_DAYS)).strftime("%Y-%m-%dT%H:%M:%S")
    patterns = _patterns(cfg)
    tracks = [str(track.get("name", "")) for track in cfg.get("track", []) if isinstance(track, dict)]
    # Cheap to read, and changed by a new posting, a rescore that moves postings between tracks, or another database.
    stamp = (*conn.execute("SELECT COUNT(*), COUNT(left_out), MAX(id), MAX(last_seen) FROM jobs").fetchone(),
             *(tuple(row) for row in conn.execute("SELECT track, COUNT(*) FROM jobs GROUP BY track")),
             *(row[2] for row in conn.execute("PRAGMA database_list")))
    key = (stamp, since[:10], facts, tuple(p.pattern for p in patterns), tuple(tracks))
    if _last is not None and _last[0] == key:
        return _last[1]
    lines = fact_lines(facts)
    backing = {pattern.pattern: [title for title, text in lines if pattern.search(text)] for pattern in patterns}
    postings: dict[str, list[str]] = {}
    for row in conn.execute("SELECT track, description FROM jobs WHERE track IS NOT NULL AND track != '' "
                            "AND left_out IS NULL AND description IS NOT NULL AND description != '' AND first_seen >= ? ORDER BY id DESC", (since,)):
        texts = postings.setdefault(row["track"], [])
        if len(texts) < MAX_POSTINGS:
            texts.append(row["description"])
    out = []
    for name in tracks:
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
        covered = sum(ask["postings"] for ask in asks if ask["facts"] > THIN)
        out.append({"track": name, "postings": len(texts), "asks": asks,
                    "pct": round(100 * covered / asked) if asked else None,
                    "thin": [ask for ask in asks if ask["facts"] <= THIN][:THIN_NAMED]})
    _last = (key, out)
    return out
