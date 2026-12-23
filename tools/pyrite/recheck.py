"""Ready drafts checked again on the server (#571), in a worker of its own like any run, so closing the page stops
nothing: the drafts Check all was pressed for, and by itself the ones a change to facts.md made outside the dashboard
only added to.

A pass is of the fact bank it read, so any change to facts.md takes it back. A save on the dashboard that only added
lines checks the ready drafts again there and then (pipeline.recheck_after_facts). One made in a text editor is found
here, as the page asks for its state: the text each pass was made against is kept (pipeline.keep_facts), so whether
lines were only added can be told, and the same check is run. An edit or a removal is yours to look at, as always.
"""
import json
import time
from typing import Any

from assay import seal

from . import checks, drafthold, refresh, store, tasks
from .pipeline import added_only, facts_checked, finish_job, keep_facts, recheck_after_facts
from .store import IS_EXAMPLE
from .words import plural

RECHECKABLE = ("ready", "needs_fix")
MOST = 1000
# How long facts.md must have been left alone first. An editor that saves by itself writes half a line, and finishing it
# would then be an edit to a line that was there, which waits for you.
SETTLED_SECONDS = 60


def start(conn, ids: Any) -> None:
    """Check all, for the drafts the page lists. Raises ValueError, with why, when it can't start."""
    if (not isinstance(ids, list) or not 0 < len(ids) <= MOST
            or not all(isinstance(job_id, int) and not isinstance(job_id, bool) and job_id > 0 for job_id in ids)):
        raise ValueError("Say which drafts to check, by their job numbers.")
    tasks.start(conn, tasks.CHECK, json.dumps({"ids": list(dict.fromkeys(ids))}))


def after_an_outside_edit(conn, cfg: dict[str, Any], now: float | None = None) -> bool:
    """Start a check of the ready drafts whose pass was current until lines were added to facts.md outside the dashboard.
    Whether one started. Asked each time the page asks for its state, so it reads little unless facts.md has changed.
    It's tried once for each such change: one that fails leaves the drafts marked, with Check all to press."""
    if IS_EXAMPLE:
        return False
    path = checks.ROOT / checks.FACTS_FILE
    try:
        text, saved = path.read_bytes(), path.stat().st_mtime
    except OSError:
        return False
    current = seal.digest(text)
    vouched = _vouched(conn)
    if current in vouched and facts_checked(conn, current) is None:
        keep_facts(conn, current)  # Passed under a Pyrite that didn't keep it.
        conn.commit()
    if not _added_to(conn, cfg, vouched, text, current):
        return False
    if 0 <= (time.time() if now is None else now) - saved < SETTLED_SECONDS:
        return False
    last = conn.execute("SELECT args FROM tasks WHERE kind = ? ORDER BY id DESC LIMIT 1", (tasks.CHECK,)).fetchone()
    if last and _asked(last["args"]).get("facts") == current:
        return False
    try:
        tasks.start(conn, tasks.CHECK, json.dumps({"facts": current}))
    except ValueError:
        return False  # A run is writing drafts, so the next look tries again.
    return True


def _vouched(conn) -> dict[str, list[dict[str, Any]]]:
    """The verdicts of the ready drafts, by the hash of the fact bank each passed against, with each one's folder."""
    found: dict[str, list[dict[str, Any]]] = {}
    for folder, result in conn.execute("SELECT app_folder, check_result FROM jobs WHERE status = 'ready' AND applied_at IS NULL "
                                       "AND app_folder IS NOT NULL AND check_result != ''"):
        verdict = json.loads(result)
        facts = (verdict.get("checked_sources") or {}).get(checks.FACTS_FILE)
        if verdict.get("ok") and verdict.get("checked") and facts:
            found.setdefault(facts, []).append({**verdict, "folder": store.ROOT / folder})
    return found


def _added_to(conn, cfg: dict[str, Any], vouched: dict[str, list[dict[str, Any]]], text: bytes, current: str) -> list[bytes]:
    """The fact banks ready drafts passed against that facts.md is now with lines added, for the drafts nothing else has
    changed for: not their own files, another source, a rule or the checker. The rest are yours to look at."""
    found = []
    for digest, verdicts in vouched.items():
        before = facts_checked(conn, digest) if digest != current else None
        if before is not None and added_only(before, text) and any(
                verdict["folder"].is_dir() and not checks.changed_since(verdict["folder"], verdict["checked"])
                and checks.sources_changed(cfg, verdict["checked_sources"]) == [checks.FACTS_FILE] for verdict in verdicts):
            found.append(before)
    return found


def _asked(args: str | None) -> dict[str, Any]:
    try:
        found = json.loads(args or "null")
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def run(conn, cfg: dict[str, Any], say, args: str | None) -> str:
    """The worker's part. `say` puts a line on the page as it goes. Returns what came of it, for the page."""
    asked = _asked(args)
    if "facts" in asked:
        return _against_added_lines(conn, cfg, say)
    checked, failed, busy = 0, [], []
    ids = asked.get("ids") or []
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


def _against_added_lines(conn, cfg: dict[str, Any], say) -> str:
    say("Checking…")
    try:
        text = (checks.ROOT / checks.FACTS_FILE).read_bytes()
    except OSError:
        text = b""
    checked, dropped = 0, []
    for before in _added_to(conn, cfg, _vouched(conn), text, seal.digest(text)):
        found = recheck_after_facts(conn, cfg, before) or {"checked": 0, "dropped": []}
        checked += found["checked"]
        dropped += [store.get_job(conn, job_id)["company"] for job_id in found["dropped"]]
    return _said_of_added(checked, dropped)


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


def _said_of_added(checked: int, dropped: list[str]) -> str:
    """What came of lines added to facts.md, whose drafts all passed until then."""
    if not checked:
        return "No draft was checked again."
    said = "You added to your fact bank, so your "
    said += "ready draft was checked again" if checked == 1 else f"{checked} ready drafts were checked again"
    if not dropped:
        return f"{said}: {'it still passes' if checked == 1 else 'both still pass' if checked == 2 else 'all still pass'}."
    return f"{said}.{_blocked(dropped, 'no longer passes', 'no longer pass')}"
