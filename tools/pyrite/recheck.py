"""Drafts checked again on the server (#571), in a worker of its own like any run, so closing the page stops nothing: the
drafts Check all was pressed for, and by itself the ready ones whose pass only an update to the check, a new month, or lines
added to facts.md or approved-terms.txt, took back, and the blocked ones an update to the check may pass as they stand (#895).

A pass is of the sources and the checker it was made with, so any change to facts.md and any newer checker takes it back. A
save on the dashboard that only added lines, a fact or a term you approved, checks the ready drafts again there and then
(pipeline.recheck_after_facts), for as long as a save can wait, and hands over the rest (hand_over). Lines added in a text
editor and an update to the check are found here, as the page asks for its state (by_itself): the text each pass was made
against is kept (pipeline.keep_sources), so whether lines were only added can be told, and the same check is run. So is a
pass given in an earlier month, since a job may have ended since, or a date gone by, that the draft speaks of as it was. An edit
or a removal is yours to look at, as always.

A block stands on a newer checker's word too, and a run pays Claude to write a blocked draft again. So after an update each
blocked draft that is as it was when it was blocked, its files, its posting and the rules, is checked again once, by the
check its button runs, before a run may rewrite it (waiting). One that passes is built and goes to Ready. A run does that
itself when nothing has yet, as with the dashboard closed (before_a_run).

What Pyrite starts by itself builds nothing for a ready draft, takes no turns with a run, and stops for an update, a restart
or Put back (tasks.recheck_aside), to go on afterwards (#813).
"""
import json
import time
from datetime import datetime
from typing import Any, NamedTuple

from assay import seal

from . import checks, drafthold, refresh, store, tasks, update
from .pipeline import ADDED_TO, JUDGED_ON, TERMS_FILE, added_only, check_ready_again, finish_job, keep_sources, posting_digest, source_checked, sources_of
from .store import IS_EXAMPLE
from .words import plural

RECHECKABLE = ("ready", "needs_fix")
MOST = 1000
# How long facts.md must have been left alone first. An editor that saves by itself writes half a line, and finishing it
# would then be an edit to a line that was there, which waits for you.
SETTLED_SECONDS = 60
# How many times a check that Pyrite starts by itself is started when its process keeps ending, as with the computer.
TRIES = 3
NEW_MONTH = "A new month began"


def start(conn, ids: Any) -> int:
    """Check all, for the drafts the page lists. Answers the run's id. Raises ValueError, with why, when it can't start."""
    if (not isinstance(ids, list) or not 0 < len(ids) <= MOST
            or not all(isinstance(job_id, int) and not isinstance(job_id, bool) and job_id > 0 for job_id in ids)):
        raise ValueError("Say which drafts to check, by their job numbers.")
    return tasks.start(conn, tasks.CHECK, json.dumps({"ids": list(dict.fromkeys(ids))}))


class Sources(NamedTuple):
    """The ADDED_TO sources as they are now: each one's text, its hash as a verdict records it, and when it was saved."""
    texts: dict[str, bytes]
    prints: dict[str, str]
    saved: dict[str, float]


def _now() -> Sources:
    """Raises OSError when facts.md isn't there, or a source can't be read."""
    now = Sources({}, {}, {})
    for rel in ADDED_TO:
        path = checks.ROOT / rel
        if rel != checks.FACTS_FILE and not path.exists():
            now.prints[rel] = "missing"
            continue
        now.texts[rel] = path.read_bytes()
        now.prints[rel] = seal.digest(now.texts[rel])
        now.saved[rel] = path.stat().st_mtime
    return now


def by_itself(conn, cfg: dict[str, Any], now: float | None = None) -> bool:
    """Start a check of the ready drafts whose pass was current until the check itself was updated, the month turned, or lines were added to
    facts.md or approved-terms.txt outside the dashboard, and of the blocked drafts the update may pass. Whether one started.
    Asked each time the page asks for its state, so it reads little unless one of those has happened. It's tried once for
    each version, month and such change: one that fails leaves the drafts marked, with Check all to press."""
    if IS_EXAMPLE:
        return False
    try:
        sources = _now()
    except OSError:
        return False
    drafts = _drafts(conn)
    passed = {rel: digest for rel, digest in sources.prints.items() if any(_sources(row).get(rel) == digest for row in drafts)}
    if any(rel in sources.texts and source_checked(conn, rel, digest) is None for rel, digest in passed.items()):
        keep_sources(conn, passed)  # Judged under a Pyrite that didn't keep it.
        conn.commit()
    behind = [row for row in drafts if _behind(row, sources)]
    if not behind or _tried(conn, sources) or _being_edited(behind, sources, now):
        return False
    return _start(conn, cfg, behind, sources)


def _being_edited(behind: list[Any], sources: Sources, now: float | None = None) -> bool:
    """Whether a source these drafts would be checked against was saved so lately that it may be half written."""
    since = time.time() if now is None else now
    return any(0 <= since - sources.saved.get(rel, 0) < SETTLED_SECONDS for row in behind for rel in _changed(row, sources))


def before_a_run(conn, cfg: dict[str, Any], say) -> None:
    """The same check in a run's own process, before it takes its line, when an update left it blocked drafts it mayn't
    write yet, or a new month ready ones it wouldn't count as ready: with the dashboard closed nothing else would check them. It
    asks Claude nothing. What it can't check now stays out of the line, and the run's report names it."""
    if IS_EXAMPLE or update.moved():
        return
    held = waiting(conn, cfg)
    try:
        sources = _now()
        if not held and (_tried(conn, sources) or not any(_months_old(row) and _checkable(conn, cfg, row, sources) for row in _drafts(conn))):
            return
        if _being_edited([row for row in _drafts(conn) if _behind(row, sources)], sources):
            return
        task_id = tasks.begin(conn, tasks.RECHECK, json.dumps(_moment(sources)), here=True)
    except (OSError, tasks.Refused):
        return  # One is going, or something needs it out of the way.
    say(f"{'The fact check was updated' if held else NEW_MONTH}, so checking your drafts again first")
    tasks.run(conn, cfg, task_id)
    # This process goes on with the run, so its number would hold off whatever waits for the check to end.
    conn.execute("UPDATE tasks SET pid = NULL, pid_started = NULL WHERE id = ?", (task_id,))
    conn.commit()


def hand_over(conn, cfg: dict[str, Any]) -> bool:
    """Start a check of the drafts that a save on the dashboard, which only added a fact or a term, had no time for."""
    try:
        sources = _now()
    except OSError:
        return False
    return _start(conn, cfg, [row for row in _drafts(conn) if _behind(row, sources)], sources)


def waiting(conn, cfg: dict[str, Any]) -> set[int]:
    """The blocked drafts that an update to the check may pass as they stand, until they've been checked again. No run
    writes one anew meanwhile, which would pay Claude for a draft with nothing wrong (#895). None once the check has had its
    turn, whatever came of it."""
    if IS_EXAMPLE:
        return set()
    blocked = [row for row in _drafts(conn) if row["status"] == "needs_fix"]
    try:
        sources = _now() if blocked else Sources({}, {}, {})
    except OSError:
        return set()
    behind = [row for row in blocked if _behind(row, sources)]
    if not behind or _tried(conn, sources):
        return set()
    return {row["id"] for row in behind if _checkable(conn, cfg, row, sources)}


def _start(conn, cfg: dict[str, Any], behind: list[Any], sources: Sources) -> bool:
    if not any(_checkable(conn, cfg, row, sources) and not _busy(conn, row) for row in behind):
        return False
    # The code in Pyrite's folder has moved on from the one this dashboard runs, which would judge by the other's rules.
    if update.moved():
        return False
    try:
        tasks.start(conn, tasks.RECHECK, json.dumps(_moment(sources)))
    except ValueError:
        return False  # One is going, or an update is, so the next look tries again.
    return True


def _busy(conn, row) -> bool:
    """Whether something is writing or judging a draft now, whose own verdict comes when it's done."""
    return bool(drafthold.holder(conn, row["id"]) or (row["status"] == "needs_fix" and refresh.rewriting(conn, row["id"])))


def _moment(sources: Sources) -> dict[str, str]:
    """What a check is of: the sources, by their hashes, the checker and the month."""
    return {"facts": sources.prints[checks.FACTS_FILE], "terms": sources.prints[TERMS_FILE], "checker": checks.CHECKER_VERSION, "month": checks.this_month()}


def _tried(conn, sources: Sources) -> bool:
    """Whether the drafts were checked by themselves for these sources and this checker already, to the end, or can't be:
    one that was stopped, had drafts left or was in a copy of the database put back is started again."""
    rows = conn.execute("SELECT args, finished_at, ok, detail, cleared_at FROM tasks WHERE kind = ? ORDER BY id DESC LIMIT ?",
                        (tasks.RECHECK, TRIES)).fetchall()
    asked, moment = [_asked(row["args"]) for row in rows], _moment(sources)
    same = [{key: found.get(key) for key in moment} == moment for found in asked]
    if not rows or not same[0] or rows[0]["cleared_at"]:
        return False
    last, left = rows[0], asked[0].get("left")
    if last["ok"]:
        return not left
    if last["finished_at"] and last["detail"] != tasks.CHECK_STOPPED and not left:
        return True  # It failed, and said why.
    return len(rows) == TRIES and all(same) and not any(row["ok"] for row in rows)


def _verdict(row) -> dict[str, Any]:
    found = json.loads(row["check_result"])
    return found if isinstance(found, dict) else {}


def _drafts(conn) -> list[Any]:
    """The ready drafts with a pass that says what it was made against, and the blocked ones, as `jobs` has them."""
    rows = conn.execute("SELECT * FROM jobs WHERE status IN ('ready', 'needs_fix') AND applied_at IS NULL "
                        "AND app_folder IS NOT NULL AND app_folder != '' AND check_result != ''").fetchall()
    return [row for row in rows if (verdict := _verdict(row)) and bool(verdict.get("ok")) == (row["status"] == "ready")
            and (row["status"] == "needs_fix" or (verdict.get("checked") and sources_of(verdict).get(checks.FACTS_FILE)))]


def _sources(row) -> dict[str, Any]:
    return sources_of(_verdict(row))


def _changed(row, sources: Sources) -> list[str]:
    """Which of the ADDED_TO sources aren't the ones a draft's verdict was given against, where it says."""
    was = _sources(row)
    return [rel for rel, digest in sources.prints.items() if rel in was and was[rel] != digest]


def _older_check(row) -> bool:
    return _sources(row).get(checks.CHECKER_KEY) != checks.CHECKER_VERSION


def _months_old(row) -> bool:
    """Whether a ready draft's pass was given in another month."""
    return row["status"] == "ready" and _sources(row).get(checks.MONTH_KEY) != checks.this_month()


def _behind(row, sources: Sources) -> bool:
    """Whether a draft's verdict is one a check by itself is for. A pass is taken back by a newer checker, a new month and any
    change to a source. A block stands until there's a newer checker: what you add is no reason to look at every blocked draft."""
    return _older_check(row) or _months_old(row) or (row["status"] == "ready" and bool(_changed(row, sources)))


def _checkable(conn, cfg: dict[str, Any], row, sources: Sources) -> bool:
    """Whether a newer checker, a new month and lines added to facts.md or approved-terms.txt are all that has changed since a draft's
    verdict: not its own files, another source, a rule, or a line that was there. The rest are yours to look at. Nor its
    posting, for a blocked one, whose verdict the run that follows would give afresh."""
    folder, verdict = store.ROOT / row["app_folder"], _verdict(row)
    if not folder.is_dir():
        return False
    if row["status"] == "ready":
        files = verdict["checked"]
    elif JUDGED_ON not in verdict:
        return _untouched(conn, cfg, row, verdict.get("checked_at"))
    else:
        files = verdict[JUDGED_ON]["files"]
        if verdict[JUDGED_ON]["posting"] != posting_digest(row):
            return False
    was = _sources(row)
    for rel in _changed(row, sources):
        before = None if was[rel] == "missing" else source_checked(conn, rel, was[rel])
        if (before is None and was[rel] != "missing") or not added_only(before, sources.texts.get(rel)):
            return False
    if checks.posting_changed(folder, verdict if row["status"] == "ready" else verdict[JUDGED_ON]):
        return False
    return not checks.changed_since(folder, files) and set(checks.sources_changed(cfg, was)) <= {*ADDED_TO, *checks.OF_THE_CHECK}


def _untouched(conn, cfg: dict[str, Any], row, checked_at: str | None) -> bool:
    """For a block from before a verdict kept what it was given on: whether nothing it read has been saved since, by when
    each file was, and the job's own details weren't edited. Anything unsure counts as changed."""
    if not checked_at:
        return False
    folder, guard = store.ROOT / row["app_folder"], cfg["guard"]
    drafts = [folder / name for name in checks.DRAFT_LABELS]
    sources = [checks.ROOT / rel for rel in dict.fromkeys([*guard["approved_sources"], guard["heading_source"], "profile/search.toml"])]
    built = [path for path in folder.iterdir() if path.is_file() and checks._built(path)]
    try:
        then = datetime.fromisoformat(checked_at).timestamp()
        # `checked_at` is to the second, so a file saved in that same second was there to be read.
        if not drafts[0].is_file() or any(path.exists() and int(path.stat().st_mtime) > then for path in (*drafts, *built, *sources)):
            return False
    except (OSError, ValueError):
        return False
    return not conn.execute("SELECT 1 FROM events WHERE job_id = ? AND kind = 'edited' AND ts > ?", (row["id"], checked_at)).fetchone()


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
            busy.append(job)
            continue
        checked += 1
        if not report["ok"]:
            failed.append(job)
    return _said_of_all(checked, _named(failed), _named(busy))


class Outcome:
    """What a check started by itself has found so far."""

    def __init__(self) -> None:
        self.checked, self.left, self.left_ready = 0, 0, 0
        self.dropped: list[Any] = []
        self.back: list[Any] = []  # Blocked drafts that pass now.
        self.still_blocked = 0
        self.updated = False
        self.added: set[str] = set()


def run_by_itself(conn, cfg: dict[str, Any], say, task_id: int) -> str:
    """The worker's part of a check Pyrite started by itself: each draft in turn, the ready ones first, until something
    needs it out of the way, which leaves the rest to the next. One that can't be checked costs the others nothing."""
    found = Outcome()
    trouble: dict[str, Exception] = {}
    tried: set[int] = set()
    say("Checking…")
    while todo := _still_to_check(conn, cfg, tried):
        for at, row in enumerate(todo, 1):
            if tasks.held_aside(conn):
                break
            if _busy(conn, row):
                continue
            if len(todo) > 1:
                say(f"Checking {at} of {len(todo)}…")
            tried.add(row["id"])
            blocked = row["status"] == "needs_fix"
            try:
                changed = _changed(row, _now())
                report = _blocked_again(conn, cfg, row) if blocked else check_ready_again(conn, cfg, row)
            except drafthold.Held:
                tried.discard(row["id"])  # Taken in that moment, so it's left for the next.
                continue
            except Exception as err:
                conn.rollback()
                trouble[row["company"]] = err
                continue
            if report is None:
                continue
            found.updated |= _older_check(row)
            found.added |= set(changed)
            if blocked:
                found.still_blocked += not report["ok"]
                found.back += [row] if report["ok"] else []
                continue
            found.checked += 1
            if not report["ok"]:
                found.dropped.append(row)
        else:
            if any(row["id"] in tried for row in todo):
                continue  # Once more, for a line added meanwhile.
        break
    rest = _still_to_check(conn, cfg, tried)
    found.left, found.left_ready = len(rest), sum(row["status"] == "ready" for row in rest)
    if rest:
        args = conn.execute("SELECT args FROM tasks WHERE id = ?", (task_id,)).fetchone()["args"]
        conn.execute("UPDATE tasks SET args = ? WHERE id = ?", (json.dumps({**_asked(args), "left": len(rest)}), task_id))
        conn.commit()
    said = _said_by_itself(found)
    if trouble:
        raise ValueError(f"{said} {_names(list(trouble))} couldn't be checked: {next(iter(trouble.values()))}")
    return said


def _blocked_again(conn, cfg: dict[str, Any], row) -> dict[str, Any] | None:
    """Check a blocked draft again as its Check again button does, and build it if it passes, but as no try at it: one that
    still fails keeps its count. None when it isn't as `row` read it, or has been changed since it was blocked, once it's
    held and what a run that was killed left of it is back. Raises drafthold.Held when something else has it."""
    job_id = row["id"]
    with drafthold.holding(conn, job_id, drafthold.CHECK, lambda: refresh.rewriting(conn, job_id)):
        now = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        sources = _now()
        if not now or (now["status"], now["check_result"], now["applied_at"]) != (row["status"], row["check_result"], None) \
                or not _checkable(conn, cfg, now, sources):
            return None
        added = f", you added to your {_added_to(set(_changed(now, sources)))}" if _changed(now, sources) else ""
        return finish_job(conn, cfg, job_id, count_try=False,
                          passed=f"The fact check was updated{added}, and this draft passes now. {store.AS_IT_STOOD}")


def _still_to_check(conn, cfg: dict[str, Any], tried: set[int]) -> list[Any]:
    try:
        sources = _now()
    except OSError:
        return []
    rows = [row for row in _drafts(conn) if row["id"] not in tried and _behind(row, sources) and _checkable(conn, cfg, row, sources)]
    return sorted(rows, key=lambda row: row["status"] != "ready")


def _named(rows: list[Any]) -> list[str]:
    """Each draft by its employer, and by its title too where more than one here is that employer's (#877)."""
    at = [row["company"].strip().casefold() for row in rows]
    return [f"{row['company']} ({row['title']})" if at.count(name) > 1 else row["company"] for row, name in zip(rows, at, strict=True)]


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


def _added_to(sources: set[str]) -> str:
    return " and ".join(name for rel, name in ((checks.FACTS_FILE, "fact bank"), (TERMS_FILE, "approved terms")) if rel in sources)


def _said_by_itself(found: Outcome) -> str:
    """What came of an update to the check, or of lines added to a source, for the ready drafts, which all passed until
    then, and for the blocked ones, which an update alone may let through."""
    checked, back, dropped = found.checked, _named(found.back), _named(found.dropped)
    said = "The fact check was updated" if found.updated else f"You added to your {_added_to(found.added)}" if found.added else NEW_MONTH
    if checked:
        said += ", so your " + ("ready draft was checked again" if checked == 1 else f"{checked} ready drafts were checked again")
        if dropped:
            said += f".{_blocked(dropped, 'no longer passes', 'no longer pass')}"
        else:
            said += f": {'it still passes' if checked == 1 else 'both still pass' if checked == 2 else 'all still pass'}."
        if back:
            said += f" {plural(len(back), 'blocked draft')} {_now_ready(back)}"
    elif back:
        said += f", and {plural(len(back), 'blocked draft')} {_now_ready(back)}"
    elif found.still_blocked:
        said += ", so your " + ("blocked draft was checked again. It's" if found.still_blocked == 1 else
                                f"{found.still_blocked} blocked drafts were checked again. They're") + " still blocked."
    elif found.left:
        drafts = plural(found.left, "ready draft" if found.left_ready == found.left else "draft")
        return f"{drafts} {'is' if found.left == 1 else 'are'} still to be checked again."
    else:
        return "No draft was checked again."
    return said + (f" {found.left} more {'follows' if found.left == 1 else 'follow'}." if found.left else "")


def _now_ready(names: list[str]) -> str:
    which = f": {_names(names)}" if len(names) <= 3 else ""
    return f"{'passes' if len(names) == 1 else 'pass'} now and {'is' if len(names) == 1 else 'are'} under Ready to send{which}."
