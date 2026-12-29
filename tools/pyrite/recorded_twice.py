"""One application on record as two jobs, as when its link was added twice before an apply page was known for its
posting's own (#866). Every count has it twice: the reply rate, the company's, the export and the work search record.

Whether you applied once or twice is yours to say, so To do and Work search ask, once for each two jobs. One application:
the job still open is kept over a closed one, or else the one that got further, or else the one sent first, and the other's
`joined_to` names it. A job with that set is in no list and no count (store.SENT), and keeps its folder, its sent copy and its
timeline. Its reply and its interview count for the one kept, and its rounds and its next step go there, since the job put aside is on
no to-do list. Undo puts back all it changed.
"""
import json
from datetime import date
from itertools import combinations
from typing import Any

from . import discover, interviews, offers, postings, store, util, worksearch

KIND = "Recorded twice"
CANT = "Both have moved on, so Pyrite can't join them."
ANSWERED = "applied_twice:"  # The meta key, with both numbers, of two jobs you said were two applications.
# The stamps the job kept takes from the other, each with the moves that would give it one of its own.
TAKEN = {"response_at": ("responded", "interviewing", "offer", "accepted", "rejected"), "interview_at": ("interviewing",)}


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


def keep_apart(conn, job_id: int, others: list[int]) -> None:
    """Note that a job you added beside others at its link is another opening, so it isn't asked about again once both are sent."""
    for other in others:
        if other != job_id:
            store.set_meta(conn, _key(sorted((job_id, other))), store.now())


def _same_text(conn, numbers) -> bool:
    one, other = (discover._text(store.get_job(conn, number)) for number in numbers)
    return discover._same_text(one, other)


def _pair(one, other, talked: set[int]) -> dict[str, Any]:
    """What's asked of two jobs, the first sent first."""
    def reached(job) -> tuple[bool, ...]:
        return (bool(job["offer_at"]), bool(job["interview_at"]) or job["id"] in talked, bool(job["response_at"]))

    def going(job) -> bool:
        return job["status"] in (*store.ACTIVE, offers.ACCEPTED)  # The offer you took is the application too.

    kept, aside = (other, one) if (going(other), *reached(other)) > (going(one), *reached(one)) else (one, other)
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
    step = _join(conn, pair["aside"], pair["kept"], {name for name, _ in before})
    weeks = worksearch.weeks_changed(conn, cfg, before, today)
    said = [f"Recorded as one application, job {pair['kept']}.", weeks, step]
    return {"said": " ".join(line for line in said if line)}


def _join(conn, aside: int, kept: int, on_record: set[str]) -> str:
    """Make one job a second record of another, and keep what that changed for undo(). Answers what's to say of its next step."""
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
    changed["taken"] = _take(conn, aside, kept)
    changed["ahead"], said = _bring_ahead(conn, aside, kept)
    conn.execute("UPDATE jobs SET joined_to = ? WHERE id = ?", (kept, aside))
    store.log_event(conn, aside, store.RECORDED_TWICE, f"The application is job {kept}.")
    store.log_event(conn, kept, store.RECORDED_TWICE, f"Job {aside} is a second record of this application.")
    changed["events"] = [row[0] for row in conn.execute("SELECT id FROM events WHERE id > ?", (last,))]
    store.set_meta(conn, f"{store.JOINED}{aside}", json.dumps(changed))
    return said


def _step(conn, job_id: int) -> dict[str, Any]:
    """A job's next step as it is, with what interviews.sync_next_step keeps of it."""
    job = store.get_job(conn, job_id)
    return {"step": [job["next_action"], job["next_action_date"]],
            "meta": {key: store.get_meta(conn, key) for key in (f"round_step:{job_id}", f"{interviews.REMINDER}{job_id}")}}


def _bring_ahead(conn, aside: int, kept: int) -> tuple[dict[str, Any], str]:
    """Give the job kept the other's rounds, with their notes, and the next step you wrote on it where the one kept has none
    of its own. Answers what _take_ahead_back() needs, and what to say of a step that stays behind."""
    ours, theirs = store.get_job(conn, kept), store.get_job(conn, aside)
    before = _step(conn, kept)
    moved = [row["id"] for row in interviews.rounds(conn, aside)]
    of_rounds = {interviews.label(row) for row in interviews.rounds(conn, aside)} | {store.get_meta(conn, f"round_step:{aside}")}
    conn.execute("UPDATE rounds SET job_id = ? WHERE job_id = ?", (kept, aside))
    step, day = theirs["next_action"] or "", theirs["next_action_date"]
    said = ""
    if step and day and step != "Follow up" and step not in of_rounds and theirs["status"] in store.ACTIVE:
        if ours["status"] in store.ACTIVE and (ours["next_action"] or "") in ("", "Follow up"):
            conn.execute("UPDATE jobs SET next_action = ?, next_action_date = ? WHERE id = ?", (step, day, kept))
        elif [step, day] != before["step"]:
            said = f"Job {aside}'s next step stays on it, since job {kept} has its own: {step.rstrip('.')}, {interviews._day_words(day)}."
    if moved:
        interviews.sync_next_step(conn, kept)
    return {"rounds": moved, "before": before, "after": _step(conn, kept)}, said


def _take_ahead_back(conn, aside: int, kept: int, ahead: dict[str, Any]) -> None:
    """Give the job put aside its rounds back, as they are now, and the one kept the next step it had, unless that has changed
    since. A round added to the one kept, or taken off it, stays so."""
    if not ahead:
        return
    holds = store.application_of(conn, kept)
    labels = []
    for number in ahead["rounds"]:
        row = conn.execute("SELECT * FROM rounds WHERE id = ? AND job_id IN (?, ?)", (number, kept, holds)).fetchone()
        if row:
            labels.append(interviews.label(row))
            conn.execute("UPDATE rounds SET job_id = ? WHERE id = ?", (aside, number))
    if _step(conn, kept) == ahead["after"]:
        conn.execute("UPDATE jobs SET next_action = ?, next_action_date = ? WHERE id = ?", (*ahead["before"]["step"], kept))
        for key, value in ahead["before"]["meta"].items():
            if value is None:
                conn.execute("DELETE FROM meta WHERE key = ?", (key,))
            else:
                store.set_meta(conn, key, value)
    for job_id in {kept, holds} if labels else ():
        interviews.sync_next_step(conn, job_id, gone=labels)
    if labels:
        interviews.sync_next_step(conn, aside)


def removing(conn, kept: int) -> None:
    """Give each second record of a job that's about to be removed its rounds back, so they don't go with it."""
    for (aside,) in conn.execute("SELECT id FROM jobs WHERE joined_to = ?", (kept,)).fetchall():
        changed = json.loads(store.get_meta(conn, f"{store.JOINED}{aside}") or "{}")
        _take_ahead_back(conn, aside, kept, changed.get("ahead", {}))


def asides(conn, kept: int) -> dict[int, int]:
    """The second record that each line of the kept job's timeline is about, by the line's number, so the page can open it."""
    found = {}
    for (aside,) in conn.execute("SELECT id FROM jobs WHERE joined_to = ?", (kept,)):
        changed = json.loads(store.get_meta(conn, f"{store.JOINED}{aside}") or "{}")
        found.update(dict.fromkeys(changed.get("events", []), aside))
    return found


def _take(conn, aside: int, kept: int) -> dict[str, list[str | None]]:
    """Give the job kept the other's first reply and interview, unless its own came earlier, so no count loses one. Answers
    what each stamp was and is now."""
    ours, theirs = store.get_job(conn, kept), store.get_job(conn, aside)
    came: dict[str, str | None] = {"interview_at": theirs["interview_at"], "response_at": theirs["response_at"]}
    if not came["interview_at"] and (day := interviews.interview_days(conn).get(aside)):
        came["interview_at"] = store.noon(date.fromisoformat(day))
    if came["response_at"] and not interviews.reply_known(theirs):
        came["response_at"] = ours["response_at"] or ours["applied_at"]  # One whose day isn't on record says nothing of when.
    taken = {}
    for stamp, at in came.items():
        had = ours[stamp] if stamp != "response_at" or interviews.reply_known(ours) else None
        if at and at != ours[stamp] and (not had or at < had):
            taken[stamp] = [ours[stamp], at]
            conn.execute(f"UPDATE jobs SET {stamp} = ? WHERE id = ?", (at, kept))
    return taken


def _give_back(conn, kept: int, taken: dict[str, list[str | None]], since: int) -> None:
    """Take from the job kept what _take() gave it: it has what it had, or else what it came to itself after `since`."""
    for stamp, (had, given) in taken.items():
        conn.execute(f"UPDATE jobs SET {stamp} = ? WHERE id = ? AND {stamp} = ?", (had or _came_since(conn, kept, stamp, since), kept, given))


def _came_since(conn, kept: int, stamp: str, since: int) -> str | None:
    marks = ", ".join("?" * len(TAKEN[stamp]))
    return conn.execute(f"SELECT MIN(ts) FROM events WHERE job_id = ? AND id > ? AND kind IN ({marks})", (kept, since, *TAKEN[stamp])).fetchone()[0]


def own_stamp(conn, job, stamp: str) -> str | None:
    """A job's reply, interview or offer as it came to it itself. One its second record gave it may have come before it was
    sent, so its own days aren't held to that."""
    at = job[stamp]
    given = []
    for row in conn.execute("SELECT id FROM jobs WHERE joined_to = ?", (job["id"],)):
        changed = json.loads(store.get_meta(conn, f"{store.JOINED}{row[0]}") or "{}")
        if stamp in changed.get("taken", {}):
            given.append((*changed["taken"][stamp], max(changed.get("events", []), default=0)))
    # What one gave may stand over what another did, so it's taken off one at a time.
    while found := next((one for one in given if one[1] == at), None):
        given.remove(found)
        at = found[0] or _came_since(conn, job["id"], stamp, found[2])
    return at


def undo(conn, jobs: Any) -> None:
    """Take back either answer about two jobs, whenever it was given, so it's asked again."""
    numbers = _numbers(jobs)
    aside = next((job for job, other in (numbers, numbers[::-1]) if store.get_job(conn, job)["joined_to"] == other), None)
    if aside is None:
        if not conn.execute("DELETE FROM meta WHERE key = ?", (_key(numbers),)).rowcount:
            raise ValueError("That was undone already.")
        return
    changed = json.loads(store.get_meta(conn, f"{store.JOINED}{aside}") or "{}")
    kept = store.get_job(conn, aside)["joined_to"]
    conn.execute("UPDATE jobs SET joined_to = NULL WHERE id = ?", (aside,))
    _give_back(conn, kept, changed.get("taken", {}), max(changed.get("events", []), default=0))
    _take_ahead_back(conn, aside, kept, changed.get("ahead", {}))
    conn.executemany("DELETE FROM events WHERE id = ?", [(number,) for number in changed.get("events", [])])
    if off := changed.get("off"):
        # Off the record again, on the day it has now, which may have been put right since.
        conn.execute(f"INSERT OR IGNORE INTO {worksearch.TAKEN_OFF_TABLE} (activity, day, removed_at) VALUES (?, ?, ?)",
                     (off[0][0], store.day_applied(store.get_job(conn, kept)).isoformat(), max(at for _, _, at in off)))
    # Only where nothing has given the job another change to undo since.
    conn.executemany("UPDATE jobs SET undo = ? WHERE id = ? AND undo IS NULL", [(before, int(job)) for job, before in changed.get("undo", {}).items()])
    conn.execute("DELETE FROM meta WHERE key = ?", (f"{store.JOINED}{aside}",))
