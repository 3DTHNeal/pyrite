"""Edit a draft on the dashboard: its resume.md and cover-letter.md in text boxes, checked as you type.

Nothing here decides a verdict. A preview runs the same text checks `pyrite finish` does on the text as it stands in
the boxes, and points at the lines each finding quotes. Saving writes the files and runs `finish`, so a draft is ready
only if what's on disk passes, as with every other way a draft changes. A sent job's documents are a record, so they
can't be edited at all.
"""
import ast
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from assay import seal

from . import aiusage, allowed, blocked, checks, confirmed, drafthold, handedit, keepdraft, myroles, nearfact, refresh, tasks, util
from .daily import TAILORING
from .pipeline import DRAFT_LINE, JUDGED_ON, finish_job, forget_no_job, no_posting, no_posting_said
from .store import IS_EXAMPLE, ROOT, SENT_FOLDER, UnreadableFile, get_job, log_event, places_listed, sent_copies, shorten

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
    return _read(ROOT / job["app_folder"]) if job["app_folder"] else {kind: None for kind in FILES}


def shown(job) -> dict[str, str | None]:
    """The documents a job's panel shows: its draft's, or once it's sent, the copies kept of what went, since the folder's
    may have changed after (#687). With no copy on record, the folder's are all there is."""
    if job["applied_at"] and job["app_folder"] and sent_copies(ROOT / job["app_folder"]):
        return _read(ROOT / job["app_folder"] / SENT_FOLDER)
    kept = keepdraft.standing(job)
    return {**texts(job), **{kind: _text(kept[name]) for kind, name in FILES.items() if name in kept}}


def _text(data: bytes | None) -> str | None:
    return None if data is None else data.decode("utf-8", errors="replace").replace("\r\n", "\n")


def _read(folder: Path) -> dict[str, str | None]:
    return {kind: _text((folder / name).read_bytes() if (folder / name).exists() else None) for kind, name in FILES.items()}


def check_where(found: dict[str, str | None], result: dict[str, Any] | None) -> dict[str, list[dict[str, Any] | None]]:
    """Where each number and term the last verdict lists stands in the documents as they are now, for its errors and
    its warnings in order (#531): checks.flagged_where, from the lines the verdict noted, held to `found`, the documents
    by kind as texts() gives them."""
    documents = {FILES[kind]: text for kind, text in found.items() if text is not None}
    result = result or {}
    return {key: checks.flagged_where(result.get(key) or [], documents, result.get("where")) for key in ("errors", "warnings")}


# A warning that a line says more than your record does, with the line as it quotes it: a win where the sources say
# finalist, or sole credit where they say it was shared (checks.award_errors and count_warnings).
_QUOTE = r"""(?P<quote>'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")"""
RECORD_SAYS = re.compile(rf" in {_QUOTE}(?: \([^)]*\))?, but your sources say ")
# A block for what your fact bank says never to claim: a line under Unsupported, or a term under Do not use.
NEVER_CLAIMED = re.compile(rf" (?:makes an unsupported claim|uses a confidential term): {_QUOTE}")
# A line that only shares words with one under Unsupported, which `rule` is (checks.unsupported_warnings). It may be about
# another thing, "managed schedules" beside "People management", so only you can say, and nothing goes against it.
MAY_BE_RULED_OUT = re.compile(rf" may claim what you've ruled out in {_QUOTE}, but your sources say {_QUOTE.replace('quote', 'rule')} is unsupported\.")


def _quotes(found: re.Match[str] | None, line: str) -> bool:
    """Whether what a finding quotes is in this line of a draft."""
    quoted = nearfact.plain(" ".join(str(ast.literal_eval(found["quote"])).split())) if found else ""
    return bool(quoted) and quoted in " ".join(nearfact.plain(line).split())


def _contradicted(line: str, findings: list[str]) -> str:
    """The finding that says your record goes against this line of a draft, so it's no fact to add, or ""."""
    return next((finding for finding in findings if not MAY_BE_RULED_OUT.search(finding)
                 and _quotes(RECORD_SAYS.search(finding) or NEVER_CLAIMED.search(finding), line)), "")


def _ruled_out(line: str, findings: list[str]) -> str:
    """The line under Unsupported that this line of a draft may claim, by its words alone, or ""."""
    return next((nearfact.plain(str(ast.literal_eval(found["rule"]))).rstrip(".") for finding in findings
                 if (found := MAY_BE_RULED_OUT.search(finding)) and _quotes(found, line)), "")


def _claim(line: str, values: set[str], quotes: list[str] | None = None) -> str:
    """What a blocked line says, as a fact line would: without its bullet, notes and markup, and of a paragraph only the
    sentences that hold what it was blocked for, or that a finding quotes."""
    text = nearfact.plain(line)
    sentences = checks._sentences(text)
    held = [part.strip() for part in sentences if any(value in part or value in nearfact.values(part) for value in values)
            or any(quote and (quote in part or part.strip()[:60] in quote) for quote in quotes or [])]
    return " ".join(held) if 0 < len(held) < len(sentences) else text


def _raised(result: dict[str, Any]) -> list[str]:
    """Every finding of a check, without the way to Edit. What you allowed is among them: it still says what your record
    holds, so it goes on keeping its line from being offered as a fact."""
    raised = [*(result.get("warnings") or []), *(row["finding"] for row in result.get("allowed") or []), *(result.get("errors") or [])]
    return [finding.replace(checks.ELSEWHERE, "") for finding in raised]


def terms_asked(result: dict[str, Any] | None) -> list[str]:
    """The terms a draft's findings ask about that you could approve from its panel. One only on lines your record goes
    against, such as the ISO of a claim under Unsupported, isn't: the line is to change, whatever the term (#603)."""
    findings = _raised(result or {})
    return [term for term, lines in blocked.asked(result).items() if not lines or any(not _contradicted(line, findings) for line in lines)]


def blocked_lines(job, facts: str) -> list[dict[str, Any]]:
    """The lines of a blocked draft that hold a number or a term your sources don't, each once and in order, as {"file",
    "line", "text", "section": the section of your fact bank it fits, "facts": the facts there about the same thing with
    another number, "against": the finding that says your record goes against it, or "", "ruled_out": a line under
    Unsupported it only shares words with, or ""}, for Add it to your fact bank (#585, #603). Each number in
    job["check_where"] whose fact is found gains it, as "fact" (#584). It only points."""
    if job["status"] != "needs_fix" or job["applied_at"]:
        return []
    bank = nearfact.facts(facts)
    result = job["check_result"] or {}
    findings = _raised(result)
    found: dict[tuple[str, int], dict[str, Any]] = {}
    for at in job["check_where"]["errors"]:
        for value in at["values"] if at else ():
            for line in value["lines"]:
                entry = found.setdefault((at["file"], line["line"]), {"text": line["text"], "values": set(), "facts": []})
                entry["values"].add(value["value"])
                fact = nearfact.nearest(line["text"], value["value"], bank)
                if fact is None:
                    continue
                entry["facts"].append(fact)
                value.setdefault("fact", {"text": fact["text"], "says": fact["says"]})
    order = list(FILES.values())
    return [{"file": file, "line": number, "text": _claim(entry["text"], entry["values"]),
             # Beside the fact it disagrees with, or where its words are most at home.
             "section": entry["facts"][0]["section"] if entry["facts"] else nearfact.section_for(entry["text"], bank),
             "facts": list(dict.fromkeys(fact["text"] for fact in entry["facts"])),
             "against": (against := _contradicted(entry["text"], findings)),
             "ruled_out": "" if against else _ruled_out(entry["text"], findings)}
            for (file, number), entry in sorted(found.items(), key=lambda item: (order.index(item[0][0]), item[0][1]))]


# A finding that quotes the line it's about, up to the quote and after it.
_QUOTING = re.compile(rf"^(?P<before>.*?)(?::| in)? {_QUOTE}(?P<after>.*)$", re.S)
UNSUPPORTED_CLAIM = re.compile(r"^(?:Resume|Cover letter) makes an unsupported claim$")
# A contact line that isn't yours (checks.contact_error): what it says once the line it reads is said above it, up to the
# approved line (#706). And what a finding can't end on without what it quotes, as "signs off as" can't.
CONTACT_LINE = re.compile(r"contact line doesn't match the approved one\. It reads$")
CONTACT_NOTE = "It isn't the contact line you've approved. If it's from before you changed it, change it to "
NEEDS_QUOTE = re.compile(r" (?:reads|as|prints)$")
# Shorter than this, what a finding quotes is a word or two of a line, and says which, so the finding keeps it.
WHOLE_LINE = 30


def _about(finding: str, documents: dict[str, str]) -> tuple[str, int, str] | None:
    """The one line of a draft a finding quotes, as (its file, its number, the line), or None when it quotes none, or
    could be about more than one."""
    label = next((label for label in checks.DRAFT_LABELS.values() if finding.startswith(f"{label} ")), None)
    if not _QUOTING.match(finding):
        return None
    found = [(file, mark["line"], text.split("\n")[mark["line"] - 1]) for file, text in documents.items()
             if label in (None, checks.DRAFT_LABELS[file]) for mark in checks.locate(text, [finding])]
    return found[0] if len(found) == 1 else None


def _shorter(finding: str, line: str) -> tuple[str, str, str]:
    """A finding as said under the line it's about, as (a reason in a few words, or "", what else it says, the part of the
    line it quotes), without quoting the line again."""
    found = _QUOTING.match(finding)
    quote = nearfact.plain(str(ast.literal_eval(found["quote"]))) if found else ""
    if found is None or len(quote) < WHOLE_LINE or quote not in nearfact.plain(line):
        return "", finding, quote
    after = found["after"].strip(" .")
    if UNSUPPORTED_CLAIM.match(found["before"]):
        return "an unsupported claim", f"{after}." if after else "", quote
    if CONTACT_LINE.search(found["before"]) and "change it to " in after:
        approved = after.partition("change it to ")[2]
        mine = approved.replace(checks.ELSEWHERE.strip(), "with Edit, or Draft again")
        return "", f"{CONTACT_NOTE}{mine}.", quote
    if NEEDS_QUOTE.search(found["before"]):
        return "", finding, quote
    return "", f"{found['before']}{found['after'] if found['after'][:1] in ('.', ',') else f' {after}'}".strip(), quote


# As much of a line as the box quotes: a letter's sentence can run on, and the number it's blocked for must be in it.
QUOTED_MOST = 240


def _cut(text: str, about: list[str]) -> str:
    """A long line cut to the part around the first of what it's blocked for."""
    if len(text) <= QUOTED_MOST:
        return text
    at = min((text.find(value) for value in about if value in text), default=0)
    start = max(0, min(at - QUOTED_MOST // 2, len(text) - QUOTED_MOST))
    piece = text[start:start + QUOTED_MOST]
    piece = "…" + piece.partition(" ")[2] if start else piece
    return piece if start + QUOTED_MOST >= len(text) else piece.rpartition(" ")[0] + "…"


def blocked_box(job) -> dict[str, Any]:
    """What blocked a draft, by the line it's about, so its panel says each line once with every reason after it (#625):
    "lines", in order, each {"file", "line", "text", "reasons": the "claims" and "values", numbers and terms, "notes": what else a
    finding says of it, "facts": as in blocked_lines(), "record": what your sources say instead, if they do}; and
    "other", the findings that are about no one line, as they are. A finding a line to confirm would clear is in neither,
    since the panel says it with that line (#564). It only arranges the verdict: every other finding is in it."""
    if job["status"] != "needs_fix" or job["applied_at"]:
        return {"lines": [], "other": []}
    documents = {FILES[kind]: text for kind, text in (job["draft_text"] or {}).items() if text is not None}
    held = {(line["file"], line["line"]): line for line in job["blocked_lines"]}
    lines: dict[tuple[str, int], dict[str, Any]] = {}
    other: list[str] = []

    def entry(file: str, number: int, text: str) -> dict[str, Any]:
        return lines.setdefault((file, number), {"text": text, "claims": [], "values": [], "notes": [], "quotes": []})
    errors = (job["check_result"] or {}).get("errors") or []
    for finding, at, covered in zip(errors, job["check_where"]["errors"], job["confirm_covers"], strict=True):
        if covered:
            continue
        for value in at["values"] if at else ():
            for line in value["lines"]:
                values = entry(at["file"], line["line"], line["text"])["values"]
                if value["value"] not in values:
                    values.append(value["value"])
        if at:
            if at["unplaced"] and at["values"]:
                other.append(f"{', '.join(at['unplaced'])} in {at['file']}: {at['why']}.")
            elif at["unplaced"]:
                other.append(f"{finding.rstrip('.')}. {at['why'][:1].upper()}{at['why'][1:]}.")
            continue
        about = _about(finding, documents)
        if about is None:
            other.append(finding)
            continue
        line = entry(*about)
        reason, note, quote = _shorter(finding, about[2])
        line["quotes"].append(quote)
        if reason and reason not in line["claims"]:
            line["claims"].append(reason)
        if note:
            line["notes"].append(note)
    order = list(FILES.values())
    found = []
    for (file, number), line in sorted(lines.items(), key=lambda item: (order.index(item[0][0]), item[0][1])):
        fact = held.get((file, number)) or {"facts": [], "against": ""}
        says = RECORD_SAYS.search(fact["against"])
        found.append({"file": file, "line": number, "text": _cut(_claim(line["text"], set(line["values"]), line["quotes"]), line["values"]),
                      "reasons": [*line["claims"], *line["values"]], "claims": line["claims"], "values": line["values"],
                      "notes": line["notes"], "facts": fact["facts"],
                      "record": f"Your sources say {fact['against'][says.end():]}" if says else ""})
    return {"lines": found, "other": other}


def blocked_fix(job) -> str:
    """What fixes a blocked draft now, read from its last verdict, so its main button and To do's Blocked item name that
    rather than a run that would most likely be blocked again (#533): "recheck" when no rewrite of the text can fix what
    blocked it, such as a converter that failed or a document under an older name, so the fix is outside the draft and
    Check again follows it; "confirm" when it was blocked only for titles, roles and wins, which a line confirmed as honest can
    clear, if it's true; "letter" when only the cover letter was blocked; otherwise "resume". A build that failed on a
    line of a draft is that draft's to fix, as the daily run reads it (#428)."""
    result = job["check_result"] or {}
    errors = result.get("errors") or []
    if result.get("old_names") or any(error.startswith("Build failed") and not DRAFT_LINE.match(error) for error in errors):
        return "recheck"
    if errors and set(errors) <= set(result.get("title_role") or []):
        return "confirm"
    return "letter" if errors and letter_errors(result) == errors else "resume"


def letter_errors(result: dict[str, Any] | None) -> list[str]:
    """The findings that block a draft for its letter, which Refresh resume leaves as it is, so none of its tries could
    pass (#734): by where the check found each, so a letter's PDF too long is the letter's (r4 adversarial 2). A verdict
    from before the check said so is read by the findings' label."""
    result = result or {}
    documents, built = result.get("documents"), f"Build failed: {FILES['letter']}: "
    theirs = set((documents.get(FILES["letter"]) or {}).get("errors") or []) if isinstance(documents, dict) else None
    label = f"{checks.DRAFT_LABELS[FILES['letter']]} "
    return [error for error in result.get("errors") or [] if error.startswith(built) or (error.startswith(label) if theirs is None else error in theirs)]


# The Claude runs that write a draft's files: the daily run's tailoring and polishing, and each rewrite.
WRITERS = ("tailor", *(kind.usage for kind in refresh.KINDS.values()))


def hand_edited(conn, job_id: int) -> bool:
    """Whether the draft still holds an edit of yours, so a rewrite, which starts again from the posting and the fact
    bank, would throw the edit away (#569): a file is still as you saved it on the dashboard, or as you left it after a
    run was stopped (handedit). A save made before saves kept a digest is read by time, against the last Claude run that
    could have written the draft."""
    kept = handedit.edited(conn, get_job(conn, job_id))
    if kept is not None:
        return bool(kept)
    edited = conn.execute("SELECT MAX(ts) FROM events WHERE job_id = ? AND kind = ?", (job_id, EDITED)).fetchone()[0]
    if not edited:
        return False
    wrote = conn.execute(f"SELECT MAX(ts) FROM claude_runs WHERE job_id = ? AND ok = 1 AND kind IN ({', '.join('?' * len(WRITERS))})",
                         (job_id, *WRITERS)).fetchone()[0]
    return wrote is None or edited >= wrote


def rewrites_your_edit(conn, job) -> list[str]:
    """The blocked documents, by kind, that still hold an edit of yours, so the panel names the rewrite that would throw
    it away and not the other's (#624). A save from before saves kept a digest doesn't say which it was, so both count."""
    if job["status"] != "needs_fix" or not job["hand_edited"]:
        return []
    documents = (job["check_result"] or {}).get("documents") or {}
    edited = handedit.edited(conn, job)
    return [kind for kind, file in FILES.items() if (documents.get(file) or {}).get("errors") and (edited is None or file in edited)]


def rewrite_fix(job) -> str:
    """Which rewrite could clear a blocked draft, "resume" or "letter", for its buttons on every page (#624, #654): the
    letter's when only the letter was blocked and there's one to rewrite, and otherwise the resume's."""
    fix = blocked_fix(job)
    letters = fix == "letter" or (fix == "confirm" and not refresh.resume_findings(job["check_result"]))
    return "letter" if letters and job.get("can_refresh_letter") else "resume"


def panel_fix(job) -> str | None:
    """The fix a blocked draft's panel names on its main button, from blocked_fix() and what the panel can do: "confirm"
    when every finding is one a line it offers to confirm would clear (#417), so the question is whether that line is
    true; "edit" when the fix is a rewrite but none can run here, or the draft was edited by hand since Claude wrote it,
    which a rewrite would throw away (#569), or its letter is blocked too, which Refresh resume
    leaves as it is, so its three tries would all fail (#725, #734); None for a draft that isn't blocked, that has nothing to fix
    with, or whose posting holds no job (pipeline.no_posting), which keeps Tailor this one first."""
    if job["status"] != "needs_fix" or job["applied_at"] or not job["app_folder"] or job.get("no_posting"):
        return None
    errors = {error.replace(checks.ELSEWHERE, "") for error in (job["check_result"] or {}).get("errors") or []}
    offered = [entry for lines in (job.get("confirmable") or {}).values() for entry in lines
               if not entry.get("refused") and not entry.get("later")]
    if errors and offered and errors <= {error for entry in offered for error in entry["errors"]}:
        return "confirm"
    fix = blocked_fix(job)
    if fix != "recheck":
        # One blocked for titles, roles and wins only, but for no line the panel offers, such as a bare title, is a rewrite's.
        fix = rewrite_fix(job)
    if fix in ("resume", "letter") and job.get("hand_edited") and job.get("can_edit"):
        return "edit"
    if fix == "resume" and job.get("can_edit") and letter_errors(job["check_result"]):
        return "edit"
    if fix == "resume" and not job.get("can_refresh"):
        return "edit" if job.get("can_edit") else None
    return fix


# What To do says of a blocked draft for each fix, before why (#636). {lines} is how many it's about.
STEPS = {"resume": "Refresh resume", "letter": "Refresh cover letter", "edit": "Edit {lines}", "confirm": "Confirm or change {lines}",
         "recheck": "Fix this, then Check again", None: "Tailor this one first"}
NOT_IN = "aren't in your facts"
# What a finding about a title, an employer or its dates says, which is a line your facts don't back too.
YOUR_RECORD = "your record"
# As much of a finding as To do gives, since its line is cut short on a phone and the panel has it whole.
STEP_WHY = 120


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"


def _confirm_why(offered: list[dict[str, Any]]) -> str:
    """Why the lines the panel offers to confirm are blocked: the titles they give, that a role isn't on record, or
    what the record calls a win they claim."""
    wins = [win["called"] for entry in offered for win in entry["wins"]]
    titles = list(dict.fromkeys(title for entry in offered for title in entry["titles"]))
    one = len(offered) == 1
    if one and titles:
        return f"it gives you the title{'' if len(titles) == 1 else 's'} {' and '.join(repr(title) for title in titles[:2])}."
    if wins and one:
        return f"it claims a win, but your record says {wins[0]}."
    if wins:
        every = not titles and all(len(entry["errors"]) == len(entry["wins"]) for entry in offered)
        return f"they {'claim wins' if every else 'give titles, roles or wins'} your record doesn't hold."
    return f"{'it names a role' if one else 'they give titles or roles'} your record doesn't hold."


def _box_why(box: dict[str, Any], facts: dict[tuple[str, int], str]) -> str:
    """Why a draft is blocked, in a few words, from its panel's box: the numbers and terms of its one line, or how many
    lines, or the finding itself when it's about no line. `facts` holds the number your facts give instead, by line."""
    lines, others = box["lines"], len(box["other"])
    if len(lines) > 1:
        missing = all(line["values"] and not line["claims"] and not line["notes"] for line in lines)
        why = f"{len(lines)} lines {NOT_IN if missing else 'are blocked'}."
    elif lines:
        line = lines[0]
        values = line["values"]
        if len(values) == 1:
            says = facts.get((line["file"], line["line"]), "")
            why = f"{values[0]} isn't in your facts{f', which say {says}' if says else ''}."
        elif values:
            why = f"{', '.join(values[:-1])} and {values[-1]} {NOT_IN}." if len(values) < 5 else f"{len(values)} things in it {NOT_IN}."
        else:
            why = "it makes an unsupported claim." if line["claims"] else shorten(line["notes"][0], STEP_WHY)
    elif box["other"]:
        why, others = shorten(box["other"][0], STEP_WHY), others - 1
    else:
        return ""
    if why[-1:] not in ".?!…":
        why += "."
    return f"{why} {_count(others, 'other problem')}." if others else why


def step_now(conn, job, cfg: dict[str, Any], fix: str | None, facts: str) -> str:
    """To do's words for a blocked draft: what to do first, in the words of its main button, then why (#636). It counts
    the lines as the panel's box does (#625, #686), without the lines it could confirm unless confirming is the fix."""
    if job.get("no_posting"):
        return no_posting_said(job["no_posting"], job["check_result"])  # What to do and why, in one.
    if fix == "confirm":
        offered = [entry for entries in confirmable_now(conn, job, cfg).values() for entry in entries
                   if not entry.get("refused") and not entry.get("later")]
        return f"{STEPS[fix].format(lines=_count(len(offered), 'line'))}: {_confirm_why(offered)}"
    view = {**job, "draft_text": texts(job), "confirm_covers": [None] * len((job["check_result"] or {}).get("errors") or [])}
    view["check_where"] = check_where(view["draft_text"], job["check_result"])
    view["blocked_lines"] = blocked_lines(view, facts)
    says = {(at["file"], line["line"]): value["fact"]["says"] for at in view["check_where"]["errors"] if at
            for value in at["values"] if value.get("fact") for line in value["lines"]}
    box = blocked_box(view)
    if fix == "edit" and len(box["lines"]) > 1:
        # Said once: "Edit 2 lines: 2 lines are blocked" says nothing twice (#705).
        unbacked = all(line["values"] or line["claims"] or any(YOUR_RECORD in note for note in line["notes"]) for line in box["lines"])
        others = f" {_count(len(box['other']), 'other problem')}." if box["other"] else ""
        whose = "your facts don't back" if unbacked else "the assay blocked"
        return f"{STEPS[fix].format(lines=_count(len(box['lines']), 'line'))} {whose}.{others}"
    lines = _count(len(box["lines"]), "line") if box["lines"] else "the draft"
    why = _box_why(box, says)
    return f"{STEPS[fix].format(lines=lines)}{f': {why}' if why else '.'}"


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
        view["confirmable"] = confirmable_now(conn, job, cfg)
    return panel_fix(view)


# The lines each blocked job's panel would offer to confirm, by job, with what they were read from, since reading them
# checks the draft again and the dashboard's state is built every minute, and every few seconds while a run goes.
_OFFERED: dict[int, tuple[tuple[Any, ...], dict[str, list[dict[str, Any]]]]] = {}


def stamps(cfg: dict[str, Any], files: list[Path], root: Path) -> tuple[Any, ...]:
    """When each of these files, and each a check is judged by, last changed: the sources, the facts and the AI usage review."""
    guard = cfg["guard"]
    files = [*files, *(root / rel for rel in guard["approved_sources"]), root / str(guard.get("heading_source") or ""), root / checks.FACTS_FILE,
             *(root / aiusage.FOLDER / name for name in (aiusage.REVIEW, aiusage.EVIDENCE, aiusage.SEAL, aiusage.HIDDEN))]

    def stamp(path):
        try:
            found = path.stat()
        except OSError:
            return None
        return found.st_mtime_ns, found.st_size
    return tuple(stamp(path) for path in files)


def confirmable_now(conn, job, cfg: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """confirmable(), read again only when something it reads has changed since: the job, its draft or posting, the
    settings, a source, the facts, or the AI usage review. The state and the job's panel both ask here (#792)."""
    row = get_job(conn, job["id"])
    files = [ROOT / (row["app_folder"] or "") / name for name in (*FILES.values(), "posting.md")]
    read = [row[name] for name in ("status", "applied_at", "app_folder", "company", "title", "description", "source_key", "source_id")]
    key = (str(ROOT), seal.value_digest([read, row["check_result"], cfg]), *stamps(cfg, files, ROOT))
    kept = _OFFERED.get(job["id"])
    if kept is None or kept[0] != key:
        try:
            kept = (key, confirmable(row, cfg))
        except UnreadableFile:
            return {}  # Confirming a line is refused too while a source can't be read, so none is offered, and none kept.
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


SENT = "Only a draft you haven't sent can be edited. Once sent, its documents are the record of what went out."


def refusal(conn, job) -> str | None:
    """Why this draft can't be edited now, if there's a reason."""
    if IS_EXAMPLE:
        return "The demo doesn't change drafts. In your own workspace, this saves your edit and checks it again."
    if job["applied_at"] or job["status"] not in EDITABLE:
        return SENT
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
    posting = checks.posting_text(job, ROOT / job["app_folder"])
    called = checks.review_called_for(job["title"], posting)
    sources, heading_source, _ = checks._sealed_sources(cfg, ai=called)
    where: dict[str, Any] = {}
    titles_at: dict[str, set[int]] = {}
    found = checks.check_drafts({FILES[kind]: text for kind, text in documents.items()}, cfg, sources, heading_source,
                                job["company"], job["title"], posting, job["source_key"], job["source_id"], where_out=where,
                                titles_at=titles_at, location=places_listed(conn, job),
                                written_from=checks.written_from(job, ROOT / job["app_folder"]))
    if not called:
        for kind, text in documents.items():
            found[FILES[kind]][1].extend(checks.review_use_warnings({checks.DRAFT_LABELS[FILES[kind]]: text}, cfg))
    result: dict[str, Any] = {}

    def here(said: list[str]) -> list[str]:
        """The findings without the way to Edit, since you're in it already (#383)."""
        return [error.replace(checks.ELSEWHERE, "") for error in said]

    for kind, text in documents.items():
        errors, warnings = found[FILES[kind]]
        lines = [{**mark, "errors": here(mark["errors"])} for mark in checks.locate(text, errors, where, titles_at)]
        result[kind] = {"errors": here(errors), "warnings": allowed.of_job({"warnings": warnings}, job)["warnings"], "lines": lines}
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
    posting = checks.posting_text(job, ROOT / job["app_folder"])
    sources, heading_source, _ = checks._sealed_sources(cfg, held, ai=checks.review_called_for(job["title"], posting))
    found = checks.confirmable({FILES[kind]: text for kind, text in documents.items()}, cfg, sources, heading_source,
                               job["company"], job["title"], posting, job["source_key"], job["source_id"],
                               frozenset(held), written_from=checks.written_from(job, ROOT / job["app_folder"]))
    # Each line with the titles it gives that the record doesn't hold, and what the record calls each win it claims, so
    # confirming it names them (#580).
    return {kind: [{**entry, "titles": checks.titles_claimed(entry["errors"]), "wins": checks.wins_claimed(entry["errors"])}
                   for entry in found[name]]
            for kind, name in FILES.items() if name in found}


def confirmed_in(job, cfg: dict[str, Any]) -> list[str]:
    """The lines you confirmed as honest that a draft ready to send holds, where each was confirmed, as the check reads
    them, so I applied's question names them (#596). A line of facts.md's this draft doesn't have isn't one. While facts.md
    can't be read there are none to name, and the draft isn't one to send (#767)."""
    if job["status"] != "ready" or job["applied_at"] or not job["app_folder"]:
        return []
    try:
        held = checks.confirmed_lines(cfg)
    except UnreadableFile:
        return []
    found: list[str] = []
    for kind, text in texts(job).items() if held else ():
        rows = checks.COMMENT.sub("", text or "").split("\n")
        spots = confirmed.places("\n".join(rows), kind)
        found += [confirmed.stored(row) for row, spot in zip(rows, spots, strict=True) if confirmed.covers(held, confirmed.key(row), spot)]
    return list(dict.fromkeys(found))


def save(conn, cfg: dict[str, Any], job_id: int, body: dict[str, Any]) -> dict[str, Any]:
    """Write your edit and check the draft again, as `pyrite finish` does. The edit stays on file whatever the verdict,
    since it's your own: a blocked one shows as blocked, with what to fix. The file from before is kept beside it."""
    # Held until it's judged, so a rewrite started from another tab waits and then sees the edit, and I applied never
    # keeps it before its documents are built (#645).
    with drafthold.holding(conn, job_id, drafthold.CHECK, lambda: refusal(conn, get_job(conn, job_id))):
        return _save(conn, cfg, job_id, body)


def _save(conn, cfg: dict[str, Any], job_id: int, body: dict[str, Any]) -> dict[str, Any]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        job = get_job(conn, job_id)
        if job["applied_at"]:
            raise ValueError(SENT)  # Recorded as sent without a draft, which no hold keeps back.
        given = _given(job, body)
        if not given:
            raise ValueError("Nothing to save: send the resume, the cover letter or both.")
        base = body.get("base")
        if isinstance(base, dict):
            now = hashes(texts(job))
            wanted = hashes(dict(given))  # What's there may be this very save, cut off before it could answer.
            moved = [FILES[kind] for kind in given if isinstance(base.get(kind), str) and now.get(kind) not in (base[kind], wanted[kind])]
            if moved:
                raise ValueError(f"{' and '.join(moved)} changed since you opened the editor, for instance by a refresh, so "
                                 "your edit wasn't saved over it. Copy what you need from the box, then Cancel and edit again.")
        files, changed = _to_write(job, given)
        if files:
            # Known for yours before it's on the disk, so a save the power cuts off halfway leaves nothing a run would write over.
            handedit.expect(conn, job, {path.name: data for path, data in files.items() if path.name in changed})
            conn.commit()
            conn.execute("BEGIN IMMEDIATE")
            if get_job(conn, job_id)["applied_at"]:
                raise ValueError(SENT)
        resume = ROOT / job["app_folder"] / FILES["resume"]
        before = resume.read_bytes() if resume in files and resume.exists() else None
        with util.written_together(files):
            if changed:
                myroles.edited(conn, job_id, before, files.get(resume))
                log_event(conn, job_id, EDITED, f"You edited {' and '.join(changed)} on the dashboard.")
                handedit.remember(conn, job, changed)
            if no_posting(job) == "changed" and (changed or hand_edited(conn, job_id)) and forget_no_job(ROOT / job["app_folder"]):
                # The draft was written for a page with no job. This one is yours, for the text you pasted in since (#944).
                log_event(conn, job_id, EDITED, "Your edit is for the posting's text as it is now, so the line that said it holds no job is "
                          "out of the notes.")
            conn.commit()
    except OSError as err:
        conn.rollback()
        if err.errno in util.DISK_FULL:
            raise ValueError("The disk is full, so nothing was saved. Free some space on it, then press Save and check again.") from err
        name = Path(err.filename).name if isinstance(err.filename, str) else "The draft"
        raise ValueError(f"{name} couldn't be written, so nothing was saved. Close it if it's open in another program, then press Save and "
                         f"check again. ({err.strerror or err})") from err
    except Exception:
        conn.rollback()
        raise
    # Your edit is no try at the draft, so a block uses none of the daily run's tries, which leaves an edited draft to you.
    report = finish_job(conn, cfg, job_id, count_try=False)
    conn.commit()
    return {**report, "draft_hash": hashes(texts(get_job(conn, job_id)))}


def _to_write(job, given: dict[str, str]) -> tuple[dict[Path, bytes], list[str]]:
    """The files a save writes, each with what it will hold, the copy kept from before it first, and the names of the
    documents that are yours after it. One that reads the same already is yours too when it isn't what Pyrite last checked: a
    save that was cut off had written it, or you did, in another program."""
    folder = ROOT / job["app_folder"]
    verdict = json.loads(job["check_result"] or "null") or {}
    checked = verdict.get("checked") or (verdict.get(JUDGED_ON) or {}).get("files") or {}
    files: dict[Path, bytes] = {}
    changed = []
    for kind, text in given.items():
        path = folder / FILES[kind]
        before = path.read_bytes()
        # A file written on Windows can end its lines with CRLF, which the box never gives back: on its own that's no edit.
        if before.replace(b"\r\n", b"\n") != text.encode("utf-8"):
            files[folder / PREVIOUS[kind]], files[path] = before, text.encode("utf-8")
        elif checked.get(FILES[kind], seal.digest(before)) == seal.digest(before):
            continue
        changed.append(FILES[kind])
    return files, changed
