"""Which drafts still hold an edit you made by hand on the dashboard (#569).

A save keeps a digest of each file it wrote. The draft holds your edit for as long as a file on disk is still what you
saved: a rewrite that was kept changes it, and one the assay blocked, or a Claude run that failed, puts your files back
or never touched them, so they still match. Claude's runs are never counted, since a run can answer and still leave
nothing of its own behind (round 3's adversarial review).
"""
import hashlib
import json

from . import store
from .store import get_meta, set_meta

FILES = {"resume": "resume.md", "letter": "cover-letter.md"}
# The timeline entry a save leaves.
EDITED = "draft_edited"


def _key(job_id: int) -> str:
    return f"hand_edit:{job_id}"


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _next(job_id: int) -> str:
    return f"hand_edit_next:{job_id}"


def expect(conn, job, files: dict[str, bytes]) -> None:
    """Keep what a save is about to put in these files of the job's draft, beside what they were last saved as, since one that's
    cut off can leave either there."""
    left = edited(conn, job)
    if left:
        remember(conn, job, left)  # One cut off before may have left what only it expected.
    set_meta(conn, _next(job["id"]), json.dumps({name: _digest(data) for name, data in files.items()}, sort_keys=True))


def remember(conn, job, names: list[str]) -> None:
    """Keep what these files of the job's draft hold now, as you saved them."""
    folder = store.ROOT / job["app_folder"]
    kept: dict[str, str] = json.loads(get_meta(conn, _key(job["id"])) or "{}")
    for name in names:
        kept[name] = _digest((folder / name).read_bytes())
    set_meta(conn, _key(job["id"]), json.dumps(kept, sort_keys=True))


def edited(conn, job) -> list[str] | None:
    """The files of the job's draft that are still as you saved them on the dashboard, or None where no save kept a
    digest, as one made before this was, which the caller reads the old way."""
    said = [get_meta(conn, key(job["id"])) for key in (_key, _next)]
    if said == [None, None]:
        return None
    kept = [json.loads(each) for each in said if each is not None]
    if not job["app_folder"]:
        return []
    folder = store.ROOT / job["app_folder"]
    found = []
    for name in dict.fromkeys(name for each in kept for name in each):
        try:
            if _digest((folder / name).read_bytes()) in [each.get(name) for each in kept]:
                found.append(name)
        except OSError:
            continue
    return found if found or said[0] is not None else None
