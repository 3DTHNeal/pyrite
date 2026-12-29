"""Redo a draft on request: Claude rewrites it, and the fact checker decides whether the rewrite stays.

Three kinds, each a button on a draft's panel and a form of `pyrite refresh`: **Refresh resume** rewrites resume.md,
**Refresh cover letter** rewrites cover-letter.md, and **Draft again** writes the resume, the letter and the notes
from the master files, as the daily run first did. Each may carry a line of your own, such as "lead with the test rig",
which goes into the prompt as your instruction, apart from the fenced posting.

The posting is untrusted text from the internet, so this Claude gets no tools at all: no shell, no web access
and nothing that writes. It hands the rewrite back in its closing message, the code writes the draft's own files,
and Claude never runs the checker or the build. A rewrite that doesn't pass is thrown away and the earlier draft
goes back. State lives in the job's events, so no schema change was needed.
"""
import json
import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from . import aiusage, allowed, checks, claude_code, discover, drafthold, findings, keepdraft, known, myroles, prompts, skillage, store, tasks
from .claude_code import ClaudeFailed, NoDocument, find_claude
from .pipeline import (
    NO_JOB,
    NO_POSTING,
    built_now,
    differs,
    document_names,
    finish_job,
    judge_put_back,
    no_posting,
    no_posting_said,
    not_put_back,
    note_no_job,
    polish_undone,
    put_back,
    text_read,
    write_posting,
)
from .store import IS_EXAMPLE, ROOT, get_job, log_event

DRAFT, LETTER, NOTES = "resume.md", "cover-letter.md", "notes.md"
RESUME_KIND, LETTER_KIND, AGAIN_KIND = "resume", "letter", "again"
# The longest line of your own a run takes. It's a steer, not a second set of instructions.
MAX_ASK = 300
ASKED = "You asked: "
MAX_SAID = 1500  # Of what a failed run says.


@dataclass(frozen=True)
class Kind:
    started: str
    usage: str  # How the Claude usage panel counts it.
    label: str  # "Refresh resume", for messages.
    noun: str  # What it rewrites, as in "Claude left the resume as it was."
    required: str
    optional: tuple[str, ...]
    instructions: str


KINDS = {
    RESUME_KIND: Kind("refresh_started", "refresh", "Refresh resume", "the resume", DRAFT, (NOTES,), "refresh_resume.md"),
    LETTER_KIND: Kind("refresh_letter_started", "refresh_letter", "Refresh cover letter", "the cover letter", LETTER, (NOTES,),
                      "refresh_letter.md"),
    AGAIN_KIND: Kind("draft_again_started", "redraft", "Draft again", "the draft", DRAFT, (LETTER, NOTES), "tailor.md"),
}
STARTED = KINDS[RESUME_KIND].started
DONE, FAILED = "refresh_done", "refresh_failed"
STATE_NAMES = {**{kind.started: "running" for kind in KINDS.values()}, DONE: "done", FAILED: "failed"}
# Once you've applied, the documents on file are the ones you sent, so they stay as they are.
REFRESHABLE = ("ready", "needs_fix")
# The copy of each file from before a run, kept in the job's folder while it runs and after.
PREVIOUS_OF = keepdraft.PREVIOUS_OF
PREVIOUS = PREVIOUS_OF[DRAFT]
# Draft again writes the notes from the start too, and they may hold lines you wrote.
PREVIOUS_AGAIN = {**PREVIOUS_OF, NOTES: "notes.previous.md"}
ATTEMPTS = 3
TIME_LIMIT_MINUTES = 20
# Said while one goes, in place of a Stop: three tries at most share that time.
ENDS = f"It ends by itself: Claude gets {TIME_LIMIT_MINUTES} minutes for it in all."
# Claude is never started with less than a minute of the time limit left, but the documents may still be built after
# it: once for the last rewrite, and once more to put the passing one back after a failed polish, each up to five
# minutes. Only past all of that has a run died.
STALE_MINUTES = TIME_LIMIT_MINUTES + 15
# Draft again follows the daily run's own instructions, less what's about tools this run doesn't have, or about writing only
# some of the files, since it hands back every one. Each sentence
# here must be in tailor.md, which a test checks, so a change there can't quietly leave a run told to use tools.
TOOL_SENTENCES = (
    "With no job, write no other file.\n\n",
    "The only reading to do: the Edit and Write tools need a file that already exists to be read once before you change it, "
    "so read a draft file right before you change it.",
    "- Anything already in `{folder}/`, which is an earlier draft to fix\n",
)
AGAIN_OPENING = (
    "# Draft this application again\n\n"
    "The candidate clicked **Draft again**: the draft on file missed, for instance by misreading the posting, so it "
    "isn't given to you. Write every document afresh from the model documents, exactly as the instructions below say "
    "for a first draft. You have no tools: hand each file back in your closing message, as the end of these "
    "instructions says, and Pyrite writes it.\n\n"
)


class RefreshFailed(ClaudeFailed):
    pass


class ChangedOnDisk(RefreshFailed):
    """A file of the draft changed outside Pyrite while Claude wrote, as in a text editor. It's newer than anything this
    run has, so it stays (#616)."""


MOVED_ON = "You moved this job on during the run, so the draft stays as it was."
# What a cover letter's findings start with, so a letter refresh is judged on the letter (#573).
LETTER_LABEL = checks.DRAFT_LABELS[LETTER]
# Said after a letter refresh on a draft its resume still blocks: the new letter is kept, and what fixes the rest.
STILL_BLOCKED = ("The cover letter passes the assay's checks of the letter, but the draft is still blocked for its "
                 "resume: Refresh resume or Edit the draft fixes that.")
# Said when a letter refresh fails: its tries aren't the daily run's (#573).
NOT_COUNTED = "A failed Refresh cover letter doesn't count against the daily run's tries at this job."


def resume_findings(report: dict[str, Any] | None, kind: str = "errors") -> list[str]:
    """The findings of a check that are the resume's, which no letter refresh can clear (#573): by the document the
    check found them in, as check_application records it (r4 adversarial 2). A verdict from before it did is read by
    the findings' label."""
    report = report or {}
    documents = report.get("documents")
    if isinstance(documents, dict):
        return list((documents.get(DRAFT) or {}).get(kind) or [])
    label = checks.DRAFT_LABELS[DRAFT]
    return [error for error in report.get(kind) or [] if error.startswith(label)]


def resume_blocks(job) -> bool:
    """Whether a blocked draft's verdict has findings of the resume's, which no letter refresh can clear (#573)."""
    return job["status"] == "needs_fix" and bool(resume_findings(_verdict(job)))


def _verdict(job) -> dict[str, Any]:
    result = job["check_result"]
    if isinstance(result, str):
        try:
            result = json.loads(result)
        except ValueError:
            return {}
    return result if isinstance(result, dict) else {}


def letter_findings(report: dict[str, Any]) -> list[str]:
    """The findings of a check that a letter refresh can clear: all but the resume's. A letter's PDF that runs too long,
    or a build that fails, is the new letter's to fix, since the resume was built before and hasn't changed."""
    theirs = set(resume_findings(report))
    return [error for error in report.get("errors") or [] if error not in theirs]


def only_resume_blocks(report: dict[str, Any] | None) -> bool:
    """Whether a verdict blocks a draft for its resume and nothing else, as after a letter refresh it can't clear."""
    report = report or {}
    return not report.get("ok") and bool(report.get("errors")) and not letter_findings(report)


def _which(started_kind: str) -> str:
    return next(name for name, kind in KINDS.items() if kind.started == started_kind)


def left_as_it_was(which: str) -> str:
    """What a run that changed nothing says."""
    return f"Claude left {KINDS[which].noun} as it was."


def states(conn) -> dict[int, dict[str, Any]]:
    """Each job's latest refresh of any kind, by job id, with `which` naming the kind of the run it was and
    `unchanged` saying it finished and changed nothing."""
    died = "The run stopped without finishing. Check the draft: the files from before it started are kept as *.previous.md in its folder."
    found = claude_code.latest(conn, STATE_NAMES, STALE_MINUTES, died)
    # Once its worker has the draft, its process says whether it's going, not the clock: a laptop may have slept (#616).
    for job_id, note in drafthold.notes(conn, drafthold.REWRITE).items():
        run = found.get(job_id)
        if run and note["since"] >= run["at"] and (run["state"] == "running" or run["detail"] == died):
            run.update({"state": "running", "detail": ""} if note["going"] else {"state": "failed", "detail": died})
    starts = tuple(kind.started for kind in KINDS.values())
    rows = conn.execute(
        f"""SELECT job_id, kind FROM events WHERE id IN (
                SELECT MAX(id) FROM events WHERE kind IN ({", ".join("?" * len(starts))}) GROUP BY job_id)""", starts).fetchall()
    for row in rows:
        if row["job_id"] in found:
            run, which = found[row["job_id"]], _which(row["kind"])
            run.update(which=which, unchanged=run["state"] == "done" and run["detail"] == left_as_it_was(which),
                       ends=ENDS if run["state"] == "running" else "")
    return found


def request(conn, job_id: int) -> tuple[str, str]:
    """What the latest run on this job was asked to do: its kind and your line, if you gave one."""
    starts = tuple(kind.started for kind in KINDS.values())
    row = conn.execute(f"SELECT kind, detail FROM events WHERE job_id = ? AND kind IN ({', '.join('?' * len(starts))}) "
                       "ORDER BY id DESC LIMIT 1", (job_id, *starts)).fetchone()
    if not row:
        return RESUME_KIND, ""
    detail = row["detail"] or ""
    return _which(row["kind"]), detail[len(ASKED):] if detail.startswith(ASKED) else ""


def clean_ask(ask: Any) -> str:
    """Your line for the run, on one line. Refused rather than cut short when it's too long."""
    if ask is None:
        return ""
    if not isinstance(ask, str):
        raise ValueError("What you'd like changed should be text.")
    ask = " ".join(ask.split())
    if len(ask) > MAX_ASK:
        raise ValueError(f"What you'd like changed can be at most {MAX_ASK} characters, and that's {len(ask)}. Say it in a line.")
    return ask


# The runs that write drafts of their own, as a refusal names each.
RUNS = {tasks.CLAUDE: "daily run", tasks.TAILOR: "tailoring batch"}


def _run_going(conn) -> str | None:
    latest = tasks.latest(conn)
    return next((name for kind, name in RUNS.items() if latest.get(kind, {}).get("state") == "running"), None)


def run_writing(conn, job_id: int, then: str) -> str | None:
    """Why nothing else may write or judge this draft: a run has it now, even one that's ready, whose warnings it's
    clearing (#616), or a check is building it (#645). `then` is what to do once it's done: "Rewrite it"."""
    by = drafthold.holder(conn, job_id)
    if by == drafthold.CHECK:
        return f"This draft is being checked now. {then} once that's done."
    if by != drafthold.RUN:
        return None
    return f"The {_run_going(conn) or 'daily run'} is writing this draft now. {then} once that run is done."


def waits(conn, job) -> str | None:
    """Why a rewrite waits for a run that's going: it's writing this draft, or, for a blocked draft, may get to it, so
    the two would write over each other (#261). drafts.refusal holds Edit back the same way, and the page asks nothing
    meanwhile (static/app.js, rewriteWaits)."""
    held = run_writing(conn, job["id"], "Rewrite it")
    if held or job["status"] != "needs_fix":
        return held
    name = _run_going(conn)
    return f"The {name} may be rewriting this draft now. Rewrite it once that run is done." if name else None


REWRITING = "This draft is already being rewritten."


def rewriting(conn, job_id: int) -> str | None:
    """Why a run leaves this draft alone: a rewrite you started has it, or has claimed it and is about to (#616)."""
    going = (states(conn).get(job_id) or {}).get("state") == "running" or drafthold.holder(conn, job_id) == drafthold.REWRITE
    return REWRITING if going else None


def going(conn, but: int | None = None) -> str | None:
    """What is writing or checking a draft now, naming the draft, or None: putting an older database back would take
    the hold off it, and what it writes would be thrown away (#652). `but` is a job whose hold is the asker's own."""
    for job_id, run in states(conn).items():
        if run["state"] == "running":
            return f"{KINDS[run['which']].label} is rewriting {_draft(conn, job_id)}"
    for by, says in ((drafthold.REWRITE, "A rewrite is writing {}"), (drafthold.RUN, "A run is writing {}"),
                     (drafthold.CHECK, "{} is being checked")):
        for job_id, note in drafthold.notes(conn, by).items():
            if note["going"] and job_id != but:
                said = says.format(_draft(conn, job_id))
                return said[0].upper() + said[1:]
    return None


def _draft(conn, job_id: int) -> str:
    row = conn.execute("SELECT company FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return f"the {row['company']} draft" if row else "a draft"


def unsettled(conn, job, then: str = "Press I applied") -> str | None:
    """Why this draft can't be kept as what was sent now: something is writing or building it, so what's in the folder
    isn't what passed (#645). One already sent has its record, so nothing holds it."""
    if job["applied_at"]:
        return None
    if rewriting(conn, job["id"]):
        return f"Claude is rewriting this draft. {then} once it's done."
    held = run_writing(conn, job["id"], then)
    if held or not keepdraft.waiting(job):
        return held
    return (f"A run that stopped left this draft half written. Check again, or `pyrite finish {job['id']}`, puts the earlier "
            f"one back. {then} after that.")


def refusal(conn, job, which: str = RESUME_KIND) -> str | None:
    """Why this job's draft can't have this kind of run right now, if there's a reason."""
    if IS_EXAMPLE:
        # A real run would spend the visitor's Claude usage and overwrite the deliberately bad sample draft.
        return "The demo doesn't run Claude. In your own workspace, this rewrites the draft and re-runs the assay."
    folder = ROOT / job["app_folder"] if job["app_folder"] else None
    drafted = bool(folder and (folder / DRAFT).exists())
    if not job["applied_at"]:  # Nothing was sent, so the reason is where the job is, and what to press (#500).
        if job["left_out"]:
            return "Your filters left this job out. Use Undo pass first."
        if job["status"] == "passed":
            return "You passed on this job. Use Undo pass or Reopen first."
        if job["status"] not in store.ACTIVE:
            return "This job is closed. Use Reopen first."
        if job["status"] == "new" or not drafted:
            return f"There's no draft to rewrite yet. Use {'Tailor a resume next' if job['status'] == 'new' else 'Tailor this one first'}."
        if job["status"] == "shortlisted":
            return f"The assay hasn't checked this draft yet. Run `pyrite finish {job['id']}` first."
    if job["status"] not in REFRESHABLE or job["applied_at"]:
        return "Only a draft you haven't sent can be rewritten, so the documents on file stay the ones you sent."
    if why := no_posting(job):
        return no_posting_said(why, _verdict(job))  # No rewrite could be ready to send.
    if which == LETTER_KIND and folder and not (folder / LETTER).exists():
        return "This draft has no cover letter to refresh. Draft again writes one, if cover letters are on."
    return rewriting(conn, job["id"]) or waits(conn, job)


def begin(conn, job_id: int, which: str = RESUME_KIND, ask: str = "") -> None:
    """Claim the job, so a double click can't start two rewrites of one file. Your line goes on the started event,
    where the worker reads it."""
    if which not in KINDS:
        raise ValueError(f"Unknown kind of rewrite {which!r}.")
    ask = clean_ask(ask)
    keepdraft.mend(conn, job_id)  # Now, or the line saying an earlier one was killed would come after this one's start and read as this one's (#898).
    claude_code.claim(conn, job_id, lambda c, job: refusal(c, job, which), KINDS[which].started, f"{ASKED}{ask}" if ask else "")


def start(conn, job_id: int, which: str = RESUME_KIND, ask: Any = None) -> None:
    """The dashboard button: check it can work, then run in the background so the page doesn't wait."""
    ask = clean_ask(ask)
    if which not in KINDS:
        raise ValueError(f"Unknown kind of rewrite {which!r}.")
    claude_code.start_run(conn, job_id, "refresh", refusal=lambda c, job: refusal(c, job, which),
                          begin=lambda c, i: begin(c, i, which, ask), failed=FAILED, find=find_claude, cwd=ROOT,
                          cannot="the draft can't be rewritten", name=KINDS[which].label)


def command(claude: str, cfg: dict[str, Any] | None = None) -> list[str]:
    """No tools: everything Claude needs is in the prompt, and the rewrite comes back in its closing message."""
    return claude_code.command(claude, [], cfg)


def letters_on(cfg: dict[str, Any] | None) -> bool:
    return bool(((cfg or {}).get("run") or {}).get("cover_letters", True))


def wanted(which: str, cfg: dict[str, Any] | None) -> tuple[str, ...]:
    """The files this run must hand back. Draft again writes every document a first draft has."""
    if which == AGAIN_KIND:
        return (DRAFT, LETTER, NOTES) if letters_on(cfg) else (DRAFT, NOTES)
    return (KINDS[which].required,)


def changes(which: str, cfg: dict[str, Any] | None) -> tuple[str, ...]:
    """Every file this run may change, and so has to put back if it fails."""
    kind = KINDS[which]
    names = (kind.required, *kind.optional)
    return tuple(name for name in names if name != LETTER or which != AGAIN_KIND or letters_on(cfg))


def _again_text(folder: str, cfg: dict[str, Any] | None) -> str:
    text = prompts.template("tailor.md")
    for sentence in TOOL_SENTENCES:
        text = text.replace(sentence, "")
    files = " and ".join(f"`{folder}/{name}`" for name in wanted(AGAIN_KIND, cfg))
    return AGAIN_OPENING + prompts.fill("tailor.md", text, letter_section=prompts.letter_section(letters_on(cfg)), files=files, folder=folder)


def _your_line(ask: str) -> str:
    return ("\n## What the candidate asked for\n\n"
            "The candidate typed this line when starting the run. Follow it as far as the hard rules allow. If it asks for "
            "something they forbid, such as a claim the fact bank doesn't support, don't do it, and say so in your closing sentence.\n\n"
            f"> {ask}\n")


def prompt(job, folder: str, feedback: str = "", polish: str = "", missing: str = "", which: str = RESUME_KIND,
           ask: str = "", cfg: dict[str, Any] | None = None, about: str = "") -> str:
    """The instructions and the files. `about` is what Pyrite knows of the job and its employer, as known.prompt_section
    words it. `feedback` is what blocked the last draft checked, and `missing` why the answer after it couldn't be used.
    With both, the last try is told both (#874)."""
    kind = KINDS[which]
    if which == AGAIN_KIND:
        text = _again_text(folder, cfg)
        # The draft on file is what missed, so the first try isn't given it: only the masters, the posting and the
        # profile. A retry or a polish works on what the last try wrote, so it's given that.
        text += claude_code.files_section(ROOT, folder, (DRAFT, LETTER, NOTES) if feedback or polish else ())
        today = date.today()
        text += claude_code.job_line(job) + f"Today is {today:%B} {today.day}, {today.year}.\n"
    else:
        text = prompts.fill(kind.instructions, folder=folder)
        given = (DRAFT, LETTER, NOTES) if which == LETTER_KIND else (DRAFT, NOTES)
        text += claude_code.files_section(ROOT, folder, given)
        today = date.today()
        text += claude_code.job_line(job) + f"Today is {today:%B} {today.day}, {today.year}.\n"
    text += about + skillage.prompt_section(skillage.signals(job["description"] or "", today))
    text += myroles.prompt_section(job, ROOT, cfg)
    # The AI usage review's fact lines, only when the job asks for AI skills: otherwise they aren't a source for it.
    posting = checks.posting_text(job, ROOT / folder)
    text += aiusage.prompt_section(cfg, aiusage.asked_for(f"{job['title']}\n{posting}"), root=ROOT)
    if ask:
        text += _your_line(ask)
    if missing:
        text += f"\nYour last answer couldn't be used:\n- {missing}\n"
    if feedback:
        text += f"\nThe fact checker blocked your last draft. Fix the draft:\n{claude_code.quoted(feedback)}\n"
    if polish:
        text += f"\n{checks.POLISH_ASK}\n{claude_code.quoted(polish)}\n"
    if which == AGAIN_KIND:
        rest = [name for name in wanted(AGAIN_KIND, cfg) if name != DRAFT]
        also = ("Hand back " + " and ".join(f"`{name}`" for name in rest)
                + " the same way, whole, each in a block of its own. All of them are needed.\n\n")
        return text + claude_code.hand_back(DRAFT).replace("Outside the blocks,", also + "Outside the blocks,")
    return text + claude_code.hand_back(kind.required, kind.optional)


def _on_disk(folder: Path, names: Iterable[str]) -> dict[str, bytes | None]:
    return {name: (folder / name).read_bytes() if (folder / name).exists() else None for name in names}


def _ask(conn, cfg, job_id: int, folder: str, claude: str, text: str, deadline: float, which: str, left: dict[str, bytes | None]) -> str:
    """One run, its rewrite saved in the folder. Returns Claude's sentence for the dashboard.

    An answer missing a document it had to hand back counts as a failed run and raises NoDocument, leaving the files
    as they were. So does moving the job on while Claude wrote, since the documents on file are then the ones you sent.
    `left` is each file as this run last left it: Claude has no tools here, so one that differs was changed by you.
    """
    kind = KINDS[which]
    answer = claude_code.ask(conn, job_id, kind.usage, command(claude, cfg), text, ROOT, deadline - time.monotonic(), TIME_LIMIT_MINUTES)
    try:
        found, summary = claude_code.documents(answer, kind.required, tuple(name for name in changes(which, cfg) if name != kind.required))
        # The notes are yours, not the employer's, so a draft handed back without them is still checked (#874).
        missing = [name for name in wanted(which, cfg) if name not in found and name != NOTES]
        if missing:
            said = " ".join(answer.split())
            raise NoDocument(f"Claude didn't hand back {' or '.join(missing)}, so nothing was saved. Its answer began: {said[:160]}")
    except NoDocument:
        claude_code.mark_failed(conn, answer)
        raise
    job = get_job(conn, job_id)
    if job["status"] not in REFRESHABLE or job["applied_at"]:
        raise RefreshFailed(MOVED_ON)
    _same_as_left(folder, left)
    keepdraft.writes(ROOT / folder, found)
    claude_code.save_documents(ROOT / folder, found)
    left.update(_on_disk(ROOT / folder, left))
    return summary


def _same_as_left(folder: str, left: dict[str, bytes | None]) -> None:
    changed = [name for name, was in _on_disk(ROOT / folder, left).items() if was != left[name]]
    if changed:
        raise ChangedOnDisk(f"{' and '.join(changed)} changed on disk while Claude was writing, so your version was kept "
                            "and the rewrite wasn't. Check again judges the draft as it is now.")


def _judge(conn, cfg, job_id: int, folder: str, which: str, judged: list[dict[str, Any]], read: str) -> dict[str, Any]:
    """The check of a try or a pass to clear warnings, added to `judged` as it would go on record."""
    # A letter refresh's tries are yours, not the daily run's, so a failed one counts none of them (#573).
    # Nor is a draft that was ready blocked by one: it's as it was until the run ends.
    report = finish_job(conn, cfg, job_id, count_try=which != LETTER_KIND, undecided=True, read=read)
    judged.append(report)
    keepdraft.tried(ROOT / folder, report)
    return allowed.of_job(report, get_job(conn, job_id))


def _polish(conn, cfg, job_id: int, folder: str, claude: str, report: dict[str, Any], deadline: float, which: str, ask: str,
            left: dict[str, bytes | None], judged: list[dict[str, Any]]) -> None:
    """One more pass over a rewrite that passed with warnings it can clear. Only the warnings about what this run
    writes are asked about. If the pass fails the assay, or adds a title warning the rewrite didn't have (adv-warnings),
    the rewrite that passed goes back. The timeline says which, as the daily run's does (#484)."""
    asks = checks.polish_requests(report, letter=which != RESUME_KIND)
    if which == LETTER_KIND:
        # Only the letter's own, by the document each was found in: the resume's are for another run.
        theirs = set(resume_findings(report, "warnings"))
        asks = [item for item in asks if item in report.get("warnings", []) and item not in theirs]
    if not asks or deadline - time.monotonic() < claude_code.MIN_ASK_SECONDS:
        return
    was = get_job(conn, job_id)
    try:
        with keepdraft.writing(conn, ROOT / folder, changes(which, cfg), job_id=job_id, tools=False, documents=document_names(cfg, was["company"]),
                               said=(keepdraft.stopped_clearing("rewrite"),), ended=((DONE, f"Rewrote {KINDS[which].noun}."),)) as keep:
            _polish_kept(conn, cfg, job_id, folder, claude, report, deadline, which, ask, left, asks, was, keep, judged)
    except keepdraft.CantKeep:
        return  # What passed can't be kept to put back, so it stays as it is, warnings and all.


def _polish_kept(conn, cfg, job_id: int, folder: str, claude: str, report: dict[str, Any], deadline: float, which: str, ask: str,
                 left: dict[str, bytes | None], asks: list[str], was, keep: keepdraft.Kept, judged: list[dict[str, Any]]) -> None:
    why = "wasn't kept"
    try:
        job = get_job(conn, job_id)
        text = prompt(job, folder, polish=findings.requests(asks), which=which, ask=ask, cfg=cfg, about=known.prompt_section(conn, cfg, job, folder))
        _ask(conn, cfg, job_id, folder, claude, text, deadline, which, left)
        others = keep.only(keepdraft.asked_of(report, asks))  # It was told to change nothing else (#862).
        left.update(_on_disk(ROOT / folder, left))
        checked = _judge(conn, cfg, job_id, folder, which, judged, text_read(job))
        added, lost = checks.title_changes(report, checked)
        if checked["ok"] and not added:
            log_event(conn, job_id, "polished", keep.cleared(checks.polish_kept(asks, lost), others, copies=False))
            conn.commit()
            return
        why = "added a title to check" if checked["ok"] else "failed it instead"
    except ChangedOnDisk:
        raise
    except ClaudeFailed:
        pass  # Moving the job on meanwhile lands here too, before anything was saved.
    _same_as_left(folder, left)
    refused = keep.put_back()
    left.update(_on_disk(ROOT / folder, left))
    job = get_job(conn, job_id)
    if job["status"] in REFRESHABLE and not job["applied_at"]:
        # A sent job's folder is a record, so it isn't rebuilt. The draft put back was judged before, so it's no try.
        back = judge_put_back(conn, cfg, job_id, was)
        judged.append(back)
        # So the block of the pass thrown away isn't counted as a try of the rewrite that's back (#524).
        log_event(conn, job_id, "polished", polish_undone(why, "rewrite", back, refused))
        conn.commit()


def _rewrite(conn, cfg, job_id: int, folder: str, claude: str, which: str, ask: str, left: dict[str, bytes | None],
             judged: list[dict[str, Any]]) -> str:
    """The tries. Returns Claude's sentence for the one that passed. `judged` gets the check of each."""
    deadline = time.monotonic() + TIME_LIMIT_MINUTES * 60
    # Whether the resume blocked the draft before this run, so a letter refresh that leaves only its findings keeps the
    # new letter. A resume that blocks only now, for a change to your sources since its pass, isn't the letter's doing,
    # and a ready draft isn't left blocked by a letter refresh (r4 adversarial 2).
    job = get_job(conn, job_id)
    resume_blocked, about = resume_blocks(job), known.prompt_section(conn, cfg, job, folder)
    feedback, last_said, lacked = "", "", ""
    missing: NoDocument | None = None
    before = left.get(DRAFT)
    for _ in range(ATTEMPTS):
        job = get_job(conn, job_id)
        led_by = myroles.told(job, ROOT, cfg)[1]
        text = prompt(job, folder, feedback, missing=lacked if missing else "", which=which, ask=ask, cfg=cfg, about=about)
        try:
            summary = _ask(conn, cfg, job_id, folder, claude, text, deadline, which, left)
        except NoDocument as err:
            missing = err
            names = wanted(which, cfg)
            had = f"no {names[0]} block" if len(names) == 1 else f"not all of {', '.join(names)}, each in a block of its own"
            lacked = f"Your answer had {had}, so nothing was saved. Hand back the whole of each, as the end of these instructions says."
            continue
        missing = None
        report = _judge(conn, cfg, job_id, folder, which, judged, text_read(job))
        if get_job(conn, job_id)["applied_at"]:
            raise RefreshFailed(MOVED_ON)  # Recorded as sent while it was built, so there's nothing left to rewrite.
        if report["ok"]:
            _polish(conn, cfg, job_id, folder, claude, report, deadline, which, ask, left, judged)
            myroles.wrote(conn, job_id, led_by, before, left.get(DRAFT))  # A letter's run has no resume in `left`.
            return summary
        if checks.unfixable(report):
            raise RefreshFailed("; ".join(report["errors"]))
        errors = report["errors"]
        if which == LETTER_KIND:
            # Judged on the letter: once it has no finding of its own, what's left is the resume's, which another try at
            # the letter can't clear, so the new letter stays and the run says what does. Its own findings are
            # everything else, whatever their wording, such as its PDF running too long or a build that failed.
            errors = letter_findings(report)
            if not errors:
                if resume_blocked:
                    return summary
                raise RefreshFailed("The new cover letter passes the assay's checks of the letter, but the resume no longer "
                                    "passes, which a new letter can't fix: " + "; ".join(resume_findings(report)))
        feedback, last_said = findings.feedback(report, errors), findings.listed(errors, report)
    if missing:
        raise RefreshFailed(f"{missing} It was asked {ATTEMPTS} times.")
    raise RefreshFailed(f"The rewrite didn't pass the assay after {ATTEMPTS} tries:\n{last_said}")


def run(conn, cfg, job_id: int, claude: str | None = None) -> bool:
    """Do the rewrite the latest start asked for, holding the draft until it's judged. On any failure the earlier draft
    and its documents go back. Returns whether it worked."""
    try:
        with drafthold.holding(conn, job_id, drafthold.REWRITE, lambda: run_writing(conn, job_id, "Rewrite it")):
            return _run(conn, cfg, job_id, claude)
    except drafthold.Held as err:
        log_event(conn, job_id, FAILED, str(err))
        conn.commit()
        return False
    except Exception as err:  # Whatever it was, the panel must stop saying the draft is being rewritten (#748).
        conn.rollback()
        log_event(conn, job_id, FAILED, f"The run stopped on an error: {err}. Look the draft over, then check it again."[:1500])
        conn.commit()
        return False


def _failed(became: str, why: str) -> str:
    """What a failed run says: what became of the draft, then why, a line each, since what blocked a rewrite can be long and
    is what's cut short."""
    why = why.strip()
    said = f"{became}\n{why}{'' if why.endswith(('.', '!', '?')) else '.'}" if why else became
    return said if len(said) <= MAX_SAID else f"{said[:MAX_SAID - 1].rstrip()}…"


def _run(conn, cfg, job_id: int, claude: str | None) -> bool:
    which, ask = request(conn, job_id)
    job = get_job(conn, job_id)
    folder = ROOT / job["app_folder"]
    write_posting(folder, job, overwrite=False)
    # A whole new draft is written from the posting as it is today (#764). A resume or a letter alone goes with the other, which
    # was written from the posting as it was.
    anew = which == AGAIN_KIND and discover.posting_is_old(conn, job)
    with keepdraft.writing(conn, folder, (*changes(which, cfg), *([checks.POSTING_FILE] if anew else [])), job_id=job_id, tools=False,
                           documents=document_names(cfg, job["company"]),
                           ended=((FAILED, "The run stopped before it finished, so the draft is as it was before it."),)) as keep:
        if anew:
            keepdraft.new_posting(conn, folder, job)
            keepdraft.writes(folder)
        done = _run_kept(conn, cfg, job_id, claude, which, ask, job, keep)
        if done and anew:
            discover.drafted_anew(conn, job_id)
            conn.commit()
        return done


def _run_kept(conn, cfg, job_id: int, claude: str | None, which: str, ask: str, job, keep: keepdraft.Kept) -> bool:
    kind, folder = KINDS[which], job["app_folder"]
    files, kept = keep.files, keep.was
    left = _on_disk(ROOT / folder, changes(which, cfg))
    # The copies from before this run, kept while it runs. A run that fails puts back the copies that were there
    # before it, so an earlier version kept there, such as the one before your own edit, isn't lost.
    copied = PREVIOUS_AGAIN if which == AGAIN_KIND else PREVIOUS_OF
    previous = {path.parent / copied[path.name]: content for path, content in kept.items() if path.name in copied}
    earlier = {path: path.read_bytes() if path.exists() else None for path in previous}
    judged: list[dict[str, Any]] = []
    try:
        store.refuse_unread(cfg)  # The check would refuse what comes back (#850).
        if NOTES in changes(which, cfg):
            store.source_text(ROOT / folder / NOTES)  # Read with characters lost, it would be written back without them (#811).
        for path, content in previous.items():
            path.write_bytes(content)
        claude = claude or find_claude()
        if not claude:
            raise RefreshFailed("Claude Code wasn't found on this PC.")
        summary = _rewrite(conn, cfg, job_id, folder, claude, which, ask, left, judged)
    except Exception as err:  # Anything uncaught here would leave the dashboard saying "refreshing" for 25 minutes.
        rewritten = any(differs(path, kept.get(path)) for path in [*files, *built_now(ROOT / folder)])
        conn.rollback()
        was, job = job, get_job(conn, job_id)
        if job["applied_at"]:
            # Sent meanwhile: the folder is now the record of what went, whatever it holds, so nothing is put back.
            log_event(conn, job_id, FAILED, _failed("You sent this application during the run, so its folder was left as it was.", str(err)))
            conn.commit()
            return False
        try:
            _same_as_left(folder, left)
        except ChangedOnDisk as changed:
            # Newer than the draft from before the run, so nothing is put back over it (#616). It's what you made of the last
            # try, so a block of that is the draft's now.
            keepdraft.stands(conn, job_id, ROOT / folder, judged[-1] if judged else None)
            log_event(conn, job_id, FAILED, _failed(str(changed), "" if isinstance(err, ChangedOnDisk) else str(err)))
            conn.commit()
            return False
        refused = [name for name in keep.put_back() if name in left]
        copies = [copied[name] for name in refused if name in copied]
        if copies:
            # The only copies of the earlier draft now, so they stay.
            detail = f"{not_put_back(refused).lstrip()} The earlier version is in {' and '.join(copies)}, in its folder."
        else:
            put_back(list(earlier), {path: content for path, content in earlier.items() if content is not None})
            detail = f"The earlier draft is still in place.{not_put_back(refused)}"
        if which == LETTER_KIND:
            detail += f" {NOT_COUNTED}"
        try:
            # The draft that's back was judged before the run, so checking it again is no try at it. One that was ready is
            # judged again too when a try left the files as they were and was blocked, as for a source changed since.
            # What a try found of the posting is as true of the draft that's back: with no job in it, that isn't ready either.
            no_job = bool(judged) and judged[-1].get(NO_POSTING) in ("posting", "changed")
            if (rewritten or no_job or (judged and was["status"] == "ready")) and job["status"] in REFRESHABLE:
                if no_job:
                    note_no_job(ROOT / folder, judged[-1])
                back = judge_put_back(conn, cfg, job_id, was, judged[-1][NO_JOB]["text"] if no_job else "")
                if was["status"] == "ready" and not back["ok"]:
                    detail += " It isn't ready any more" + ("." if no_job else f": {'; '.join(back['errors'])}")
        except Exception as rebuild:
            detail += f" Its documents couldn't be rebuilt: {rebuild}"
        log_event(conn, job_id, FAILED, _failed(detail, str(err)))
        conn.commit()
        return False
    unchanged = all(path.exists() and path.read_bytes() == kept.get(path) for path in files if path.name in changes(which, cfg) and path.name != NOTES)
    said = left_as_it_was(which) if unchanged else summary[:500] or f"Rewrote {kind.noun}."
    after = get_job(conn, job_id)
    if which == LETTER_KIND and after["status"] == "needs_fix" and only_resume_blocks(_verdict(after)):
        said = f"{said.rstrip()} {STILL_BLOCKED}"
    log_event(conn, job_id, DONE, said)
    conn.commit()
    return True
