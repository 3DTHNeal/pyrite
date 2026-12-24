"""Ready drafts checked again on the server (#571), in a worker of its own like any run, so closing the page stops
nothing: the drafts Check all was pressed for, and by itself the ones whose pass only an update to the check, or lines added
to facts.md, took back.

A pass is of the fact bank and the checker it was made with, so any change to facts.md and any newer checker takes it back.
A save on the dashboard that only added lines checks the ready drafts again there and then
(pipeline.recheck_after_facts), for as long as a save can wait, and hands over the rest (hand_over). Lines added in a text
editor and an update to the check are found here, as the page asks for its state (by_itself): the text each pass was made
against is kept (pipeline.keep_facts), so whether lines were only added can be told, and the same check is run. An edit or
a removal is yours to look at, as always.

What Pyrite starts by itself builds nothing, takes no turns with a run, and stops for an update, a restart or Put back
(tasks.recheck_aside), to go on afterwards (#813).
"""
import json
import time
from typing import Any

from assay import seal

from . import checks, drafthold, refresh, store, tasks, update
from .pipeline import added_only, check_ready_again, facts_checked, finish_job, keep_facts
from .store import IS_EXAMPLE
from .words import plural

RECHECKABLE = ("ready", "needs_fix")
MOST = 1000
# How long facts.md must have been left alone first. An editor that saves by itself writes half a line, and finishing it
# would then be an edit to a line that was there, which waits for you.
SETTLED_SECONDS = 60
# How many times a check that Pyrite starts by itself is started when its process keeps ending, as with the computer.
TRIES = 3


def start(conn, ids: Any) -> None:
    """Check all, for the drafts the page lists. Raises ValueError, with why, when it can't start."""
    if (not isinstance(ids, list) or not 0 < len(ids) <= MOST
            or not all(isinstance(job_id, int) and not isinstance(job_id, bool) and job_id > 0 for job_id in ids)):
        raise ValueError("Say which drafts to check, by their job numbers.")
    tasks.start(conn, tasks.CHECK, json.dumps({"ids": list(dict.fromkeys(ids))}))


def by_itself(conn, cfg: dict[str, Any], now: float | None = None) -> bool:
    """Start a check of the ready drafts whose pass was current until the check itself was updated, or lines were added to
    facts.md outside the dashboard. Whether one started. Asked each time the page asks for its state, so it reads little
    unless one of those has happened. It's tried once for each version and each such change: one that fails leaves the
    drafts marked, with Check all to press."""
    if IS_EXAMPLE:
        return False
    try:
        text, saved = _facts()
    except OSError:
        return False
    current = seal.digest(text)
    ready = _ready(conn)
    if any(_facts_of(row) == current for row in ready) and facts_checked(conn, current) is None:
        keep_facts(conn, current)  # Passed under a Pyrite that didn't keep it.
        conn.commit()
    behind = [row for row in ready if _behind(row, current)]
    if not behind or _tried(conn, current):
        return False
    if any(_facts_of(row) != current for row in behind) and 0 <= (time.time() if now is None else now) - saved < SETTLED_SECONDS:
        return False
    return _start(conn, cfg, behind, text)


def hand_over(conn, cfg: dict[str, Any]) -> bool:
    """Start a check of the drafts that a save on the dashboard, which only added to facts.md, had no time for."""
    try:
        text, _ = _facts()
    except OSError:
        return False
    return _start(conn, cfg, [row for row in _ready(conn) if _behind(row, seal.digest(text))], text)


def _start(conn, cfg: dict[str, Any], behind: list[Any], text: bytes) -> bool:
    if not any(_checkable(conn, cfg, row, text) and not drafthold.holder(conn, row["id"]) for row in behind):
        return False
    # The code in Pyrite's folder has moved on from the one this dashboard runs, which would judge by the other's rules.
    if update.moved():
        return False
    try:
        tasks.start(conn, tasks.RECHECK, json.dumps(_moment(seal.digest(text))))
    except ValueError:
        return False  # One is going, or an update is, so the next look tries again.
    return True


def _facts() -> tuple[bytes, float]:
    """facts.md, and when it was saved."""
    path = checks.ROOT / checks.FACTS_FILE
    return path.read_bytes(), path.stat().st_mtime


def _moment(current: str) -> dict[str, str]:
    """What a check of the ready drafts is of: the fact bank, by its hash, and the checker."""
    return {"facts": current, "checker": checks.CHECKER_VERSION}


def _tried(conn, current: str) -> bool:
    """Whether the ready drafts were checked by themselves for this fact bank and checker already, to the end, or can't be:
    one that was stopped, had drafts left or was in a copy of the database put back is started again."""
    rows = conn.execute("SELECT args, finished_at, ok, detail, cleared_at FROM tasks WHERE kind = ? ORDER BY id DESC LIMIT ?",
                        (tasks.RECHECK, TRIES)).fetchall()
    asked = [_asked(row["args"]) for row in rows]
    same = [{key: found.get(key) for key in ("facts", "checker")} == _moment(current) for found in asked]
    if not rows or not same[0] or rows[0]["cleared_at"]:
        return False
    last, left = rows[0], asked[0].get("left")
    if last["ok"]:
        return not left
    if last["finished_at"] and last["detail"] != tasks.CHECK_STOPPED and not left:
        return True  # It failed, and said why.
    return len(rows) == TRIES and all(same) and not any(row["ok"] for row in rows)


def _ready(conn) -> list[Any]:
    """The ready drafts with a pass that says what it was made against, as `jobs` has them."""
    rows = conn.execute("SELECT * FROM jobs WHERE status = 'ready' AND applied_at IS NULL AND app_folder IS NOT NULL "
                        "AND check_result != ''").fetchall()
    return [row for row in rows if (verdict := json.loads(row["check_result"])).get("ok") and verdict.get("checked") and _facts_of(row)]


def _sources(row) -> dict[str, Any]:
    return json.loads(row["check_result"]).get("checked_sources") or {}


def _facts_of(row) -> str | None:
    """The hash of the fact bank a draft's pass was made against."""
    return _sources(row).get(checks.FACTS_FILE)


def _behind(row, current: str) -> bool:
    return _facts_of(row) != current or _sources(row).get(checks.CHECKER_KEY) != checks.CHECKER_VERSION


def _checkable(conn, cfg: dict[str, Any], row, text: bytes) -> bool:
    """Whether a newer checker and lines added to facts.md are all that has changed since a draft passed: not its own files,
    another source, a rule, or a line that was in facts.md. The rest are yours to look at."""
    was = _facts_of(row)
    if was != seal.digest(text) and ((before := facts_checked(conn, was or "")) is None or not added_only(before, text)):
        return False
    folder = store.ROOT / row["app_folder"]
    return folder.is_dir() and not checks.changed_since(folder, json.loads(row["check_result"])["checked"]) \
        and set(checks.sources_changed(cfg, _sources(row))) <= {checks.FACTS_FILE, checks.CHECKER_KEY}


def _asked(args: str | None) -> dict[str, Any]:
    try:
        found = json.loads(args or "null")
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def run(conn, cfg: dict[str, Any], say, args: str | None) -> str:
    """The worker's part of Check all. `say` puts a line on the page as it goes. Returns what came of it, for the page."""
    checked, failed, busy = 0, [], []
    ids = _asked(args).get("ids") or []
    for at, job_id in enumerate(ids, 1):
        say(f"Checking {at} of {len(ids)}…" if len(ids) > 1 else "Checking…")
        job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not job or job["status"] not in RECHECKABLE or job["applied_at"] or not job["app_folder"]:
            continue  # Sent, passed or removed since it was asked for.
        try:
            with drafthold.holding(conn, job_id, drafthold.CHECK, lambda job_id=job_id:  # type: ignore[misc]
                                   refresh.rewriting(conn, job_id) or refresh.run_writing(conn, job_id, "Check it again")):
                report = finish_job(conn, cfg, job_id)
        except drafthold.Held:
            busy.append(job["company"])
            continue
        checked += 1
        if not report["ok"]:
            failed.append(job["company"])
    return _said_of_all(checked, failed, busy)


def run_by_itself(conn, cfg: dict[str, Any], say, task_id: int) -> str:
    """The worker's part of a check Pyrite started by itself: each draft in turn, until something needs it out of the way,
    which leaves the rest to the next. One that can't be checked costs the others nothing."""
    checked, dropped, updated = 0, [], False
    trouble: dict[str, Exception] = {}
    tried: set[int] = set()
    say("Checking…")
    while todo := _still_to_check(conn, cfg, tried):
        for at, row in enumerate(todo, 1):
            if tasks.held_aside(conn):
                break
            if drafthold.holder(conn, row["id"]):
                continue
            if len(todo) > 1:
                say(f"Checking {at} of {len(todo)}…")
            tried.add(row["id"])
            try:
                report = check_ready_again(conn, cfg, row)
            except Exception as err:
                conn.rollback()
                trouble[row["company"]] = err
                continue
            if report is None:
                continue
            checked += 1
            updated |= _sources(row).get(checks.CHECKER_KEY) != checks.CHECKER_VERSION
            if not report["ok"]:
                dropped.append(row["company"])
        else:
            if any(row["id"] in tried for row in todo):
                continue  # Once more, for a line added meanwhile.
        break
    left = len(_still_to_check(conn, cfg, tried))
    if left:
        args = conn.execute("SELECT args FROM tasks WHERE id = ?", (task_id,)).fetchone()["args"]
        conn.execute("UPDATE tasks SET args = ? WHERE id = ?", (json.dumps({**_asked(args), "left": left}), task_id))
        conn.commit()
    said = _said_by_itself(checked, dropped, updated, left)
    if trouble:
        raise ValueError(f"{said} {_names(list(trouble))} couldn't be checked: {next(iter(trouble.values()))}")
    return said


def _still_to_check(conn, cfg: dict[str, Any], tried: set[int]) -> list[Any]:
    try:
        text, _ = _facts()
    except OSError:
        return []
    current = seal.digest(text)
    return [row for row in _ready(conn) if row["id"] not in tried and _behind(row, current) and _checkable(conn, cfg, row, text)]


def _names(names: list[str]) -> str:
    if len(names) > 3:
        return f"{len(names)} of them"
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _blocked(names: list[str], one_does: str, more_do: str) -> str:
    if not names:
        return ""
    does = f"{one_does}, so it's" if len(names) == 1 else f"{more_do}, so they're"
    return f" {_names(names)} {does} under Blocked."


def _said_of_all(checked: int, failed: list[str], busy: list[str]) -> str:
    """What came of Check all, whose drafts may have been blocked already."""
    passed = checked - len(failed)
    if not checked:
        said = "No draft was checked again."
    else:
        said = f"{plural(checked, 'draft')} {'was' if checked == 1 else 'were'} checked again"
        if not failed:
            said += f": {'it passes' if checked == 1 else 'both pass' if checked == 2 else 'all pass'}."
        else:
            said += f": {passed} {'passes' if passed == 1 else 'pass'}." if passed else "."
    said += _blocked(failed, "doesn't pass", "don't pass")
    if busy:
        said += f" {_names(busy)} {'is' if len(busy) == 1 else 'are'} already being worked on."
    return said


def _said_by_itself(checked: int, dropped: list[str], updated: bool, left: int) -> str:
    """What came of an update to the check, or of lines added to facts.md, for drafts that all passed until then."""
    if not checked:
        return f"{plural(left, 'ready draft')} {'is' if left == 1 else 'are'} still to be checked again." if left else "No draft was checked again."
    said = "The fact check was updated" if updated else "You added to your fact bank"
    said += ", so your " + ("ready draft was checked again" if checked == 1 else f"{checked} ready drafts were checked again")
    if dropped:
        said += f".{_blocked(dropped, 'no longer passes', 'no longer pass')}"
    else:
        said += f": {'it still passes' if checked == 1 else 'both still pass' if checked == 2 else 'all still pass'}."
    return said + (f" {left} more {'follows' if left == 1 else 'follow'}." if left else "")
