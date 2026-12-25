"""Where an application's folder is: `applications/` holds the drafts ready to send, and three folders in it the rest.

Each job's row says where its own folder is (`app_folder`), and tidy.py is all that moves one. This names the places, for
that and for whatever has to find the folders without asking the database.
"""
import json
import re
from pathlib import Path
from typing import Any

from . import util

READY = "applications"
IN_PROGRESS = f"{READY}/in-progress"  # Picked to tailor, being written, or blocked by the assay.
ARCHIVE = f"{READY}/archive"  # What you sent, and an unsent draft that's more than Pyrite's own work.
LEAVING = f"{READY}/to-delete"  # Drafts for jobs that are over and were never sent, until their wait is up.
PLACES = (READY, IN_PROGRESS, ARCHIVE, LEAVING)
# Names in applications/ that are no application's. Generic resumes have no job (generic.py).
NOT_ONE = {place.rpartition("/")[2] for place in PLACES[1:]} | {"generic"}


# How long a draft waits in to-delete at least, and the most it may be set to. A board check goes on asking a closed job's
# link for as long (discover.LINK_ASKED_AGAIN_DAYS), so no draft goes while its job may still come back that way.
DAYS, MOST_DAYS = 14, 365


def problems(cfg: dict[str, Any]) -> list[str]:
    """What's wrong with [tidy] in search.toml, each as a sentence. Read by store, which tidy.py is built on."""
    table = cfg.get("tidy", {})
    if not isinstance(table, dict):
        return ["[tidy] needs to be a table, with by_itself and delete_after_days under it."]
    found = []
    if not isinstance(table.get("by_itself", False), bool):
        found.append(f"by_itself under [tidy] is {json.dumps(table['by_itself'], default=str)}, which needs to be true or false, without quotes.")
    days = table.get("delete_after_days", DAYS)
    if isinstance(days, bool) or not isinstance(days, int) or not DAYS <= days <= MOST_DAYS:
        found.append(f"delete_after_days under [tidy] is {json.dumps(days, default=str)}, which needs to be a whole number from {DAYS} to {MOST_DAYS}.")
    return found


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
    """The name, or the first of name-2, name-3 and on that no folder in these places has, nor any that was deleted had: an
    older database put back may still name that one."""
    found, number, was = name, 2, deleted(root)
    while found in NOT_ONE or found.lower() in was or any((root / place / found).exists() for place in places):
        found, number = f"{name}-{number}", number + 1
    return found


DELETED = Path("data") / "deleted-drafts.txt"


def deleted(root: Path) -> set[str]:
    """The names, in lower case, of the folders a tidy has deleted."""
    try:
        return {line.strip().lower() for line in (root / DELETED).read_text(encoding="utf-8").splitlines() if line.strip()}
    except FileNotFoundError:
        return set()


def add_deleted(root: Path, name: str) -> None:
    (root / DELETED).parent.mkdir(parents=True, exist_ok=True)
    with (root / DELETED).open("a", encoding="utf-8", newline="\n") as file:
        file.write(f"{name}\n")


def take_off_deleted(root: Path, name: str) -> None:
    """Its deletion didn't happen after all."""
    if name.lower() in deleted(root):
        lines = (root / DELETED).read_text(encoding="utf-8").splitlines()
        util.write_atomic(root / DELETED, "".join(f"{line}\n" for line in lines if line.strip().lower() != name.lower()))


def named_in(rel: str, text: str) -> bool:
    """Whether a file of yours names this folder, or anything in it."""
    return re.search(re.escape(rel) + r"(?![\w.-])", re.sub(r"\\+", "/", text), re.I) is not None


# ---------- The gaps kept from a deleted draft's notes, which gaps.py writes and reads ----------

GAPS = Path("data") / "gap-notes"


def gaps_file(root: Path, job_id: int, name: str) -> Path:
    return root / GAPS / f"{job_id}-{name}.md"


def kept_gaps(root: Path) -> list[tuple[Path, int, str]]:
    """Each file of them, with its job's number and the name its folder had."""
    found = [(path, re.fullmatch(r"(\d+)-(.+)", path.stem)) for path in sorted((root / GAPS).glob("*.md"))]
    return [(path, int(match[1]), match[2]) for path, match in found if match]


def drop_gaps(root: Path, job_id: int) -> None:
    for path, whose, _name in kept_gaps(root):
        if whose == job_id:
            path.unlink(missing_ok=True)
