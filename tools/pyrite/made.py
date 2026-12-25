"""What Pyrite is known to have made in each job's folder, so a tidy can tell it from what may hold your own words.

A digest of each file is kept as it's written: a draft's text when Claude writes it (keepdraft), a document when it's
built (pipeline.finish_job), and posting.md when it's saved (pipeline.ensure_folder). Only a file that's still exactly
one of those is Pyrite's. A job from before this was kept has none, which known() says with None.
"""
import json
from collections.abc import Iterable

from . import store

TEXT, DOCUMENTS, POSTING = "text", "documents", "posting"


def key(job_id: int) -> str:
    return f"made:{job_id}"


def known(conn, job_id: int, part: str) -> set[str] | None:
    """The digest of everything of this part that Pyrite made for the job, or None where that wasn't kept."""
    found = json.loads(store.get_meta(conn, key(job_id)) or "{}").get(part)
    return None if found is None else set(found)


def add(conn, job_id: int, part: str, digests: Iterable[str]) -> None:
    """Keep these too. With none, it's still kept that there were none, so nothing older is guessed at. The caller commits."""
    kept = json.loads(store.get_meta(conn, key(job_id)) or "{}")
    kept[part] = sorted({*kept.get(part, ()), *digests})
    store.set_meta(conn, key(job_id), json.dumps(kept, sort_keys=True))
