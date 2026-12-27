"""One application on record as two jobs, as when its link was added twice before an apply page was known for its
posting's own (#866). Every count has it twice: the reply rate, the company's, the export and the work search record.

Whether you applied once or twice is yours to say, so To do and Work search ask, once for each two jobs. One application:
the job that got further is kept, or else the one sent first, and the other's `joined_to` names it. A job with that set is
in no list and no count (store.SENT), and keeps its folder, its sent copy and its timeline. Undo puts back all it changed.
"""
import json
from datetime import date
from itertools import combinations
from typing import Any

from . import discover, interviews, postings, store, util, worksearch

KIND = "Recorded twice"
CANT = "Both have moved on, so Pyrite can't join them."
ANSWERED = "applied_twice:"  # The meta key, with both numbers, of two jobs you said were two applications.


def pairs(conn) -> list[dict[str, Any]]:
    """Each two jobs on record as sent that may be one application, the latest sent first, but for those you've answered.
    They share a link, or an employer, a title and their full text with links that don't name two postings on one site.
    Of three or more alike, one two at a time."""
    rows = conn.execute("SELECT id, company, title, url, status, applied_at, response_at, interview_at, offer_at FROM jobs "
                        f"WHERE {store.SENT} ORDER BY applied_at, id").fetchall()
    links: dict[str, list[Any]] = {}
    roles: dict[tuple[str, str], list[Any]] = {}
    for row in rows:
        if link := postings.same_posting(row["url"] or ""):
            links.setdefault(link, []).append(row)
        roles.setdefault((util.employer_key(row["company"]), discover.norm_title(row["title"])), []).append(row)
    answered = {row[0] for row in conn.execute("SELECT key FROM meta WHERE key LIKE ?", (f"{ANSWERED}%",))}
    talked = interviews.interviewed(conn, booked=True)
    found: dict[tuple[int, int], dict[str, Any]] = {}
    asked: set[int] = set()
    for alike, by_text in [*((group, False) for group in links.values()), *((group, True) for (name, _), group in roles.items() if name)]:
        for one, other in combinations(alike, 2):
            numbers = tuple(sorted((one["id"], other["id"])))
            if (_key(numbers) in answered or asked & {*numbers}
                    or by_text and (postings.another_posting(one["url"] or "", other["url"] or "") or not _same_text(conn, numbers))):
                continue
            asked |= {*numbers}
            found[numbers] = _pair(one, other, talked)
    return sorted(found.values(), key=lambda pair: pair["sent"], reverse=True)


def _key(numbers) -> str:
    return f"{ANSWERED}{numbers[0]}:{numbers[1]}"


def _same_text(conn, numbers) -> bool:
    one, other = (discover._text(store.get_job(conn, number)) for number in numbers)
    return discover._same_text(one, other)


def _pair(one, other, talked: set[int]) -> dict[str, Any]:
    """What's asked of two jobs, the first sent first."""
    def reached(job) -> tuple[bool, ...]:
        return (bool(job["offer_at"]), bool(job["interview_at"]) or job["id"] in talked, bool(job["response_at"]), job["status"] in store.ACTIVE)

    kept, aside = (other, one) if reached(other) > reached(one) else (one, other)
    can_join = not all(any(reached(job)[:2]) for job in (one, other))
    low, high = sorted((one["id"], other["id"]))
    return {"jobs": [low, high], "kept": kept["id"], "aside": aside["id"], "can_join": can_join, "why": "" if can_join else CANT,
            "said": f"{kept['company']}, {kept['title']}: jobs {low} and {high} are the same posting, so it counts as two applications.",
            "sent": other["applied_at"]}


def orders(conn) -> list[dict[str, Any]]:
    """The to-do items, one for each two jobs still to be answered about."""
    return [{"rank": store.TODO_DUE, "kind": KIND, "job_id": pair["kept"], "drawer": "overview", "text": pair["said"],
             "detail": pair["why"], "pair": pair["jobs"], "can_join": pair["can_join"]} for pair in pairs(conn)]


def _numbers(jobs: Any) -> tuple[int, int]:
    if not (isinstance(jobs, list) and len(jobs) == 2 and all(type(job) is int for job in jobs) and jobs[0] != jobs[1]):
        raise ValueError("Say which two jobs.")
    return min(jobs), max(jobs)


def answer(conn, cfg: dict[str, Any], jobs: Any, one: bool, today: date | None = None) -> dict[str, Any]:
    """Whether two jobs were one application. Answers what was done, in words."""
    numbers = _numbers(jobs)
    pair = next((pair for pair in pairs(conn) if tuple(pair["jobs"]) == numbers), None)
    if pair is None:
        raise ValueError("That was answered already, or one of the two has changed since.")
    if not one:
        store.set_meta(conn, _key(numbers), store.now())
        return {"said": "Kept as two applications. You won't be asked again."}
    if not pair["can_join"]:
        raise ValueError(pair["why"])
    today = today or date.today()
    before = worksearch.on_record(conn, today)
    _join(conn, pair["aside"], pair["kept"], {name for name, _ in before})
    weeks = worksearch.weeks_changed(conn, cfg, before, today)
    return {"said": f"Recorded as one application, job {pair['kept']}.{f' {weeks}' if weeks else ''}"}


def _join(conn, aside: int, kept: int, on_record: set[str]) -> None:
    """Make one job a second record of another, and keep what that changed for undo()."""
    last = conn.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0]
    changed: dict[str, Any] = {"undo": {}, "off": []}
    # An Undo of I applied would take back the one application left, and one on the job put aside would move it.
    for job in (aside, kept):
        changed["undo"][str(job)] = store.get_job(conn, job)["undo"]
        conn.execute("UPDATE jobs SET undo = NULL WHERE id = ?", (job,))
    # The one you left on the work search record may be the one put aside, so the one kept goes back on in its place.
    if f"applied-{aside}" in on_record and f"applied-{kept}" not in on_record:
        off = conn.execute(f"SELECT activity, day, removed_at FROM {worksearch.TAKEN_OFF_TABLE} WHERE activity = ?", (f"applied-{kept}",)).fetchall()
        changed["off"] = [list(row) for row in off]
        conn.execute(f"DELETE FROM {worksearch.TAKEN_OFF_TABLE} WHERE activity = ?", (f"applied-{kept}",))
    # Mail that may be a reply waits on the job that's kept.
    had = {row[0] for row in conn.execute("SELECT detail FROM events WHERE job_id = ? AND kind = ?", (kept, store.REPLY_DETECTED))}
    for message in store.open_replies(conn).get(aside, []):
        if message["detail"] not in had:
            conn.execute("INSERT INTO events (job_id, ts, kind, detail) SELECT ?, ts, kind, detail FROM events "
                         "WHERE job_id = ? AND kind = ? AND detail = ? ORDER BY id DESC LIMIT 1", (kept, aside, store.REPLY_DETECTED, message["detail"]))
    conn.execute("UPDATE jobs SET joined_to = ? WHERE id = ?", (kept, aside))
    store.log_event(conn, aside, store.RECORDED_TWICE, f"The application is job {kept}.")
    store.log_event(conn, kept, store.RECORDED_TWICE, f"Job {aside} is a second record of this application.")
    changed["events"] = [row[0] for row in conn.execute("SELECT id FROM events WHERE id > ?", (last,))]
    store.set_meta(conn, f"{store.JOINED}{aside}", json.dumps(changed))


def undo(conn, jobs: Any) -> None:
    """Take back either answer about two jobs, whenever it was given, so it's asked again."""
    numbers = _numbers(jobs)
    aside = next((job for job, other in (numbers, numbers[::-1]) if store.get_job(conn, job)["joined_to"] == other), None)
    if aside is None:
        if not conn.execute("DELETE FROM meta WHERE key = ?", (_key(numbers),)).rowcount:
            raise ValueError("That was undone already.")
        return
    changed = json.loads(store.get_meta(conn, f"{store.JOINED}{aside}") or "{}")
    conn.execute("UPDATE jobs SET joined_to = NULL WHERE id = ?", (aside,))
    conn.executemany("DELETE FROM events WHERE id = ?", [(number,) for number in changed.get("events", [])])
    conn.executemany(f"INSERT OR IGNORE INTO {worksearch.TAKEN_OFF_TABLE} (activity, day, removed_at) VALUES (?, ?, ?)", changed.get("off", []))
    # Only where nothing has given the job another change to undo since.
    conn.executemany("UPDATE jobs SET undo = ? WHERE id = ? AND undo IS NULL", [(kept, int(job)) for job, kept in changed.get("undo", {}).items()])
    conn.execute("DELETE FROM meta WHERE key = ?", (f"{store.JOINED}{aside}",))
