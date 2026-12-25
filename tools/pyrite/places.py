"""Where an application's folder is: `applications/` holds the drafts ready to send, and three folders in it the rest.

Each job's row says where its own folder is (`app_folder`), and tidy.py is all that moves one. This names the places, for
that and for whatever has to find the folders without asking the database.
"""
import json
import re
from pathlib import Path
from typing import Any

READY = "applications"
IN_PROGRESS = f"{READY}/in-progress"  # Picked to tailor, being written, or blocked by the assay.
ARCHIVE = f"{READY}/archive"  # What you sent, or someone answered.
OLD = f"{READY}/old-drafts"  # Drafts for jobs that are over and were never sent.
PLACES = (READY, IN_PROGRESS, ARCHIVE, OLD)
# Names in applications/ that are no application's. Generic resumes have no job (generic.py).
NOT_ONE = {place.rpartition("/")[2] for place in PLACES[1:]} | {"generic"}


def problems(cfg: dict[str, Any]) -> list[str]:
    """What's wrong with [tidy] in search.toml, each as a sentence. Read by store, which tidy.py is built on."""
    table = cfg.get("tidy", {})
    if not isinstance(table, dict):
        return ["[tidy] needs to be a table, with by_itself under it."]
    if not isinstance(table.get("by_itself", False), bool):
        return [f"by_itself under [tidy] is {json.dumps(table['by_itself'], default=str)}, which needs to be true or false, without quotes."]
    return []


def where(rel: str) -> str | None:
    """Which place an application's folder is in, or None for one somewhere else, which you put there."""
    place, _, name = (rel or "").replace("\\", "/").rstrip("/").rpartition("/")
    return place if place in PLACES and name not in ("", ".", "..") and not (place == READY and name in NOT_ONE) else None


def as_first_made(rel: str) -> str:
    """The path a folder was made at, whatever place it's in now, for what was worked out from it before it moved."""
    return f"{READY}/{rel.rpartition('/')[2]}" if where(rel) else rel


def folders(root: Path) -> list[Path]:
    """Every application's folder, in every place."""
    found = []
    for place in PLACES:
        base = root / place
        if base.is_dir():
            found += [path for path in base.iterdir() if not path.name.startswith(".") and where(f"{place}/{path.name}") and path.is_dir()]
    return sorted(found)


def free_name(root: Path, name: str, places: tuple[str, ...] = PLACES) -> str:
    """The name, or the first of name-2, name-3 and on that no folder in these places has."""
    found, number = name, 2
    while found in NOT_ONE or any((root / place / found).exists() for place in places):
        found, number = f"{name}-{number}", number + 1
    return found


def named_in(rel: str, text: str) -> bool:
    """Whether a file of yours names this folder, or anything in it, by its path or its name alone. A full stop after it
    may only end the sentence."""
    return re.search(r"(?<![\w-])" + re.escape(rel.rpartition("/")[2]) + r"(?![\w-]|\.\w)", text, re.I) is not None
