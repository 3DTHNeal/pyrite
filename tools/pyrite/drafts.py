"""Edit a draft on the dashboard: its resume.md and cover-letter.md in text boxes, checked as you type.

Nothing here decides a verdict. A preview runs the same text checks `pyrite finish` does on the text as it stands in
the boxes, and points at the lines each finding quotes. Saving writes the files and runs `finish`, so a draft is ready
only if what's on disk passes, as with every other way a draft changes. A sent job's documents are a record, so they
can't be edited at all.
"""
import ast
import hashlib
import re
from typing import Any

from . import checks, confirmed, handedit, nearfact, refresh, tasks
from .daily import TAILORING
from .pipeline import DRAFT_LINE, finish_job
from .store import IS_EXAMPLE, ROOT, get_job, log_event

FILES = {"resume": "resume.md", "letter": "cover-letter.md"}
# The copy kept of each file from before a save, as Refresh resume keeps resume.previous.md.
PREVIOUS = {"resume": "resume.previous.md", "letter": "cover-letter.previous.md"}
EDITABLE = ("ready", "needs_fix")
EDITED = handedit.EDITED
# A two-page resume is a few thousand characters. Anything near this was pasted into the wrong box.
MAX_DOCUMENT = 100_000


def texts(job) -> dict[str, str | None]:
    """The draft's documents as they are on disk, by kind, with None for one that isn't there. Line endings are shown
    as plain newlines, since a file written on Windows has CRLFs and a text box gives back newlines."""
    found: dict[str, str | None] = {kind: None for kind in FILES}
    if not job["app_folder"]:
        return found
    for kind, name in FILES.items():
        path = ROOT / job["app_folder"] / name
        if path.exists():
            found[kind] = path.read_bytes().decode("utf-8", errors="replace").replace("\r\n", "\n")
    return found


def check_where(found: dict[str, str | None], result: dict[str, Any] | None) -> dict[str, list[dict[str, Any] | None]]:
    """Where each number and term the last verdict lists stands in the documents as they are now, for its errors and
    its warnings in order (#531): checks.flagged_where, from the lines the verdict noted, held to `found`, the documents
    by kind as texts() gives them."""
    documents = {FILES[kind]: text for kind, text in found.items() if text is not None}
    result = result or {}
    return {key: checks.flagged_where(result.get(key) or [], documents, result.get("where")) for key in ("errors", "warnings")}


# A warning that a line says more than your record does, with the line as it quotes it: a win where the sources say
# finalist, or sole credit where they say it was shared (checks.award_warnings and count_warnings).
_QUOTE = r"""(?P<quote>'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")"""
RECORD_SAYS = re.compile(rf" in {_QUOTE}(?: \([^)]*\))?, but your sources say ")
# A block for what your fact bank says never to claim: a line under Unsupported, or a term under Do not use.
NEVER_CLAIMED = re.compile(rf" (?:makes an unsupported claim|uses a confidential term): {_QUOTE}")


def _contradicted(line: str, findings: list[str]) -> str:
    """The finding that says your record goes against this line of a draft, so it's no fact to add, or ""."""
    said = " ".join(nearfact.plain(line).split())
    for finding in findings:
        found = RECORD_SAYS.search(finding) or NEVER_CLAIMED.search(finding)
        quoted = nearfact.plain(" ".join(str(ast.literal_eval(found["quote"])).split())) if found else ""
        if quoted and quoted in said:
            return finding
    return ""


def _claim(line: str, values: set[str]) -> str:
    """What a blocked line says, as a fact line would: without its bullet, notes and markup, and of a paragraph only the
    sentences that hold what it was blocked for."""
    text = nearfact.plain(line)
    sentences = checks._sentences(text)
    held = [part.strip() for part in sentences if any(value in part or value in nearfact.values(part) for value in values)]
    return " ".join(held) if 0 < len(held) < len(sentences) else text


def blocked_lines(job, facts: str) -> list[dict[str, Any]]:
    """The lines of a blocked draft that hold a number or a term your sources don't, each once and in order, as {"file",
    "line", "text", "section": the section of your fact bank it fits, "facts": the facts there about the same thing with
    another number, "against": the finding that says your record goes against it, or ""}, for Add it to your fact bank
    (#585, #603). Each number in job["check_where"] whose fact is found gains it, as "fact" (#584). It only points."""
    if job["status"] != "needs_fix" or job["applied_at"]:
        return []
    bank = nearfact.facts(facts)
    result = job["check_result"] or {}
    findings = [finding.replace(checks.ELSEWHERE, "") for finding in [*(result.get("warnings") or []), *(result.get("errors") or [])]]
    found: dict[tuple[str, int], dict[str, Any]] = {}
    for at in job["check_where"]["errors"]:
        for value in at["values"] if at else ():
            for line in value["lines"]:
                entry = found.setdefault((at["file"], line["line"]), {"text": line["text"], "values": set(), "facts": []})
                entry["values"].add(value["value"])
                fact = nearfact.nearest(line["text"], value["value"], bank)
                if fact is None:
                    continue
                if fact["close"]:
                    entry["facts"].append(fact)
                if "fact" not in value or (fact["close"] and not value["fact"]["close"]):
                    value["fact"] = {"text": fact["text"], "close": fact["close"]}
    order = list(FILES.values())
    return [{"file": file, "line": number, "text": _claim(entry["text"], entry["values"]),
             # Beside the fact it disagrees with, or where its words are most at home.
             "section": entry["facts"][0]["section"] if entry["facts"] else nearfact.section_for(entry["text"], bank),
             "facts": list(dict.fromkeys(fact["text"] for fact in entry["facts"])),
             "against": _contradicted(entry["text"], findings)}
            for (file, number), entry in sorted(found.items(), key=lambda item: (order.index(item[0][0]), item[0][1]))]


def blocked_fix(job) -> str:
    """What fixes a blocked draft now, read from its last verdict, so its main button and To do's Blocked item name that
    rather than a run that would most likely be blocked again (#533): "recheck" when no rewrite of the text can fix what
    blocked it, such as a converter that failed or a document under an older name, so the fix is outside the draft and
    Check again follows it; "confirm" when it was blocked only for titles and roles, which a line confirmed as honest can
    clear, if it's true; "letter" when only the cover letter was blocked; otherwise "resume". A build that failed on a
    line of a draft is that draft's to fix, as the daily run reads it (#428)."""
    result = job["check_result"] or {}
    errors = result.get("errors") or []
    if result.get("old_names") or any(error.startswith("Build failed") and not DRAFT_LINE.match(error) for error in errors):
        return "recheck"
    if errors and set(errors) <= set(result.get("title_role") or []):
        return "confirm"
    # Which document each finding is about, by where the check found it, so a letter's PDF too long is the letter's
    # (r4 adversarial 2). A verdict from before the check said so is read by the findings' label.
    documents = result.get("documents")
    if isinstance(documents, dict):
        theirs = set((documents.get(FILES["letter"]) or {}).get("errors") or [])
        if errors and all(error in theirs or error.startswith(f"Build failed: {FILES['letter']}: ") for error in errors):
            return "letter"
        return "resume"
    letter = (f"{checks.DRAFT_LABELS[FILES['letter']]} ", f"Build failed: {FILES['letter']}: ")
    if errors and all(error.startswith(letter) for error in errors):
        return "letter"
    return "resume"


# The Claude runs that write a draft's files: the daily run's tailoring and polishing, and each rewrite.
WRITERS = ("tailor", *(kind.usage for kind in refresh.KINDS.values()))


def hand_edited(conn, job_id: int) -> bool:
    """Whether the draft still holds an edit you made on the dashboard, so a rewrite, which starts again from the
    posting and the fact bank, would throw the edit away (#569): a file is still as you saved it (handedit). A save
    made before saves kept a digest is read by time, against the last Claude run that could have written the draft."""
    edited = conn.execute("SELECT MAX(ts) FROM events WHERE job_id = ? AND kind = ?", (job_id, EDITED)).fetchone()[0]
    if not edited:
        return False
    kept = handedit.edited(conn, get_job(conn, job_id))
    if kept is not None:
        return bool(kept)
    wrote = conn.execute(f"SELECT MAX(ts) FROM claude_runs WHERE job_id = ? AND ok = 1 AND kind IN ({', '.join('?' * len(WRITERS))})",
                         (job_id, *WRITERS)).fetchone()[0]
    return wrote is None or edited >= wrote


def panel_fix(job) -> str | None:
    """The fix a blocked draft's panel names on its main button, from blocked_fix() and what the panel can do: "confirm"
    when every finding is one a line it offers to confirm would clear (#417), so the question is whether that line is
    true; "edit" when the fix is a rewrite but none can run here, or the draft was edited by hand since Claude wrote it,
    which a rewrite would throw away (#569); None for a draft that isn't blocked, or that has nothing to fix with, which
    keeps Tailor this one first."""
    if job["status"] != "needs_fix" or job["applied_at"] or not job["app_folder"]:
        return None
    errors = {error.replace(checks.ELSEWHERE, "") for error in (job["check_result"] or {}).get("errors") or []}
    offered = [entry for lines in (job.get("confirmable") or {}).values() for entry in lines
               if not entry.get("refused") and not entry.get("later")]
    if errors and offered and errors <= {error for entry in offered for error in entry["errors"]}:
        return "confirm"
    fix = blocked_fix(job)
    if fix == "confirm":
        # Blocked for titles and roles only, but for no line the panel offers, such as a bare title: a rewrite, then.
        fix = "resume" if refresh.resume_findings(job["check_result"]) else "letter"
    if fix == "letter" and not job.get("can_refresh_letter"):
        fix = "resume"
    if fix in ("resume", "letter") and job.get("hand_edited") and job.get("can_edit"):
        return "edit"
    if fix == "resume" and not job.get("can_refresh"):
        return "edit" if job.get("can_edit") else None
    return fix


def fix_now(conn, job, cfg: dict[str, Any]) -> str | None:
    """panel_fix() for a job as the dashboard's state has it, so To do names the fix the job's main button does (#533):
    what the panel reads to choose it, worked out as the panel works it out. The lines it could confirm are read only
    when the verdict could be cleared by one, since that checks the draft again."""
    if job["status"] != "needs_fix" or job["applied_at"] or not job["app_folder"]:
        return None
    can_refresh = job["status"] in refresh.REFRESHABLE and not job["applied_at"]
    view = {**job, "can_refresh": can_refresh, "can_edit": refusal(conn, job) is None, "hand_edited": hand_edited(conn, job["id"]),
            "can_refresh_letter": can_refresh and texts(job)["letter"] is not None, "confirmable": {}}
    if blocked_fix(job) == "confirm":
        view["confirmable"] = _confirmable_now(conn, job, cfg)
    return panel_fix(view)


# The lines each blocked job's panel would offer to confirm, by job, with what they were read from, since reading them
# checks the draft again and the dashboard's state is built every minute, and every few seconds while a run goes.
_OFFERED: dict[int, tuple[tuple[Any, ...], dict[str, list[dict[str, Any]]]]] = {}


def _confirmable_now(conn, job, cfg: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """confirmable(), read again only when the verdict, the drafts or a source has changed since it was last read."""
    files = [ROOT / job["app_folder"] / name for name in FILES.values()]
    files += [ROOT / rel for rel in cfg["guard"]["approved_sources"]] + [ROOT / str(cfg["guard"].get("heading_source") or "")]

    def stamp(path):
        try:
            found = path.stat()
        except OSError:
            return None
        return found.st_mtime_ns, found.st_size
    key = (str(ROOT), str((job["check_result"] or {}).get("checked_at")), job["company"], job["title"],
           *(stamp(path) for path in files))
    kept = _OFFERED.get(job["id"])
    if kept is None or kept[0] != key:
        kept = (key, confirmable(get_job(conn, job["id"]), cfg))
        _OFFERED[job["id"]] = kept
    return kept[1]


def covered_by(job) -> list[dict[str, Any] | None]:
    """For each error of the last verdict, in order, the line the panel offers to confirm that would clear it, as
    {"kind", "line", "text": as it would be stored}, or None, so the verdict can point to that line rather than say its finding twice (#532)."""
    lines: dict[str, dict[str, Any]] = {}
    for kind, entries in (job.get("confirmable") or {}).items():
        for entry in entries:
            if entry.get("refused") or entry.get("later"):
                continue
            for error in entry["errors"]:
                lines.setdefault(error, {"kind": kind, "line": entry["line"], "text": entry["stored"]})
    return [lines.get(error.replace(checks.ELSEWHERE, "")) for error in (job["check_result"] or {}).get("errors") or []]


def hashes(found: dict[str, str | None]) -> dict[str, str]:
    """A digest of each document as the page was given it, so a save can tell that the file changed under the edit."""
    return {kind: hashlib.sha256(text.encode("utf-8")).hexdigest() for kind, text in found.items() if text is not None}


def refusal(conn, job) -> str | None:
    """Why this draft can't be edited now, if there's a reason."""
    if IS_EXAMPLE:
        return "The demo doesn't change drafts. In your own workspace, this saves your edit and checks it again."
    if job["applied_at"] or job["status"] not in EDITABLE:
        return "Only a draft you haven't sent can be edited. Once sent, its documents are the record of what went out."
    if not job["app_folder"] or not (ROOT / job["app_folder"] / FILES["resume"]).exists():
        return "There's no draft to edit yet. Use Tailor this one first."
    if refresh.rewriting(conn, job["id"]):
        return "Claude is rewriting this draft (a refresh is running), so it can't be edited until that's done."
    held = refresh.run_writing(conn, job["id"], "Edit it")
    if held:
        return held
    running = [kind for kind, run in tasks.latest(conn).items() if kind in tasks.FROM_FACTS and run["state"] == "running"]
    if running and job["status"] in TAILORING:
        return "The daily run may be rewriting this draft now. Edit it once that run is done."
    return None


def _given(job, body: dict[str, Any]) -> dict[str, str]:
    """The documents in the request, by kind. Only a document the draft already has can be given."""
    given = {}
    on_file = texts(job)
    for kind, name in FILES.items():
        value = body.get(kind)
        if value is None:
            continue
        if not isinstance(value, str):
            raise ValueError(f"{name} should be text.")
        if len(value) > MAX_DOCUMENT:
            raise ValueError(f"{name} can be at most {MAX_DOCUMENT:,} characters, and that's {len(value):,}, so nothing was saved.")
        if on_file[kind] is None:
            raise ValueError("This draft has no cover letter to edit." if kind == "letter" else "This draft has no resume to edit.")
        given[kind] = value.replace("\r\n", "\n")
    return given


def preview(conn, cfg: dict[str, Any], job_id: int, body: dict[str, Any]) -> dict[str, Any]:
    """What the assay's text checks find in the documents as they stand in the boxes, with the lines each finding
    quotes. A document not in the request is judged as it is on disk. Writes nothing.

    The page limits and the build are left to saving, since they need the documents built."""
    job = get_job(conn, job_id)
    if not job["app_folder"]:
        raise ValueError("There's no draft to check yet.")
    documents = {kind: text for kind, text in texts(job).items() if text is not None}
    documents.update(_given(job, body))
    posting = job["description"] or checks.saved_posting(ROOT / job["app_folder"])
    called = checks.review_called_for(job["title"], posting)
    sources, heading_source, _ = checks._sealed_sources(cfg, ai=called)
    where: dict[str, Any] = {}
    found = checks.check_drafts({FILES[kind]: text for kind, text in documents.items()}, cfg, sources, heading_source,
                                job["company"], job["title"], posting, job["source_key"], job["source_id"], where_out=where)
    if not called:
        for kind, text in documents.items():
            found[FILES[kind]][1].extend(checks.review_use_warnings({checks.DRAFT_LABELS[FILES[kind]]: text}, cfg))
    result: dict[str, Any] = {}

    def here(said: list[str]) -> list[str]:
        """The findings without the way to Edit, since you're in it already (#383)."""
        return [error.replace(checks.ELSEWHERE, "") for error in said]

    for kind, text in documents.items():
        errors, warnings = found[FILES[kind]]
        lines = [{**mark, "errors": here(mark["errors"])} for mark in checks.locate(text, errors, where)]
        result[kind] = {"errors": here(errors), "warnings": warnings, "lines": lines}
    return result


# A job's timeline entry for a line you confirmed as honest (#417).
CONFIRMED = "line_confirmed"


def confirmable(job, cfg: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """The lines of a blocked draft you could confirm as honest, by kind, as checks.confirmable finds them in the
    documents on disk. Only a draft you haven't sent, which the last check blocked, has any."""
    if job["applied_at"] or job["status"] != "needs_fix" or not job["app_folder"]:
        return {}
    documents = {kind: text for kind, text in texts(job).items() if text is not None}
    if not documents:
        return {}
    held: set[str] = set()
    posting = job["description"] or checks.saved_posting(ROOT / job["app_folder"])
    sources, heading_source, _ = checks._sealed_sources(cfg, held, ai=checks.review_called_for(job["title"], posting))
    found = checks.confirmable({FILES[kind]: text for kind, text in documents.items()}, cfg, sources, heading_source,
                               job["company"], job["title"], posting, job["source_key"], job["source_id"],
                               frozenset(held))
    # Each line with the titles it gives that the record doesn't hold, so confirming it names them (#580).
    return {kind: [{**entry, "titles": checks.titles_claimed(entry["errors"])} for entry in found[name]]
            for kind, name in FILES.items() if name in found}


def confirmed_in(job, cfg: dict[str, Any]) -> list[str]:
    """The lines you confirmed as honest that a draft ready to send holds, where each was confirmed, as the check reads
    them, so I applied's question names them (#596). A line of facts.md's this draft doesn't have isn't one."""
    if job["status"] != "ready" or job["applied_at"] or not job["app_folder"]:
        return []
    held = checks.confirmed_lines(cfg)
    found: list[str] = []
    for kind, text in texts(job).items() if held else ():
        rows = checks.COMMENT.sub("", text or "").split("\n")
        spots = confirmed.places("\n".join(rows), kind)
        found += [confirmed.stored(row) for row, spot in zip(rows, spots, strict=True) if confirmed.covers(held, confirmed.key(row), spot)]
    return list(dict.fromkeys(found))


def save(conn, cfg: dict[str, Any], job_id: int, body: dict[str, Any]) -> dict[str, Any]:
    """Write your edit and check the draft again, as `pyrite finish` does. The edit stays on file whatever the verdict,
    since it's your own: a blocked one shows as blocked, with what to fix. The file from before is kept beside it."""
    # Claimed as a refresh is, so a rewrite started from another tab waits until the edit is on disk and then sees it.
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        job = get_job(conn, job_id)
        problem = refusal(conn, job)
        if problem:
            raise ValueError(problem)
        given = _given(job, body)
        if not given:
            raise ValueError("Nothing to save: send the resume, the cover letter or both.")
        base = body.get("base")
        if isinstance(base, dict):
            now = hashes(texts(job))
            moved = [FILES[kind] for kind in given if isinstance(base.get(kind), str) and base[kind] != now.get(kind)]
            if moved:
                raise ValueError(f"{' and '.join(moved)} changed since you opened the editor, for instance by a refresh, so "
                                 "your edit wasn't saved over it. Copy what you need from the box, then Cancel and edit again.")
        changed = _write(job, given)
        if changed:
            log_event(conn, job_id, EDITED, f"You edited {' and '.join(changed)} on the dashboard.")
            handedit.remember(conn, job, changed)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    # Your edit is no try at the draft, so a block uses none of the daily run's tries, which leaves an edited draft to you.
    report = finish_job(conn, cfg, job_id, count_try=False)
    conn.commit()
    return report


def _write(job, given: dict[str, str]) -> list[str]:
    folder = ROOT / job["app_folder"]
    changed = []
    for kind, text in given.items():
        path = folder / FILES[kind]
        before = path.read_bytes()
        if before == text.encode("utf-8"):
            continue
        (folder / PREVIOUS[kind]).write_bytes(before)
        path.write_text(text, encoding="utf-8", newline="\n")
        changed.append(FILES[kind])
    return changed
