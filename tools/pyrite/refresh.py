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
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from . import aiusage, checks, claude_code, store
from .claude_code import ClaudeFailed, NoDocument, find_claude
from .pipeline import finish_job, write_posting
from .store import IS_EXAMPLE, ROOT, get_job, log_event

DRAFT, LETTER, NOTES = "resume.md", "cover-letter.md", "notes.md"
RESUME_KIND, LETTER_KIND, AGAIN_KIND = "resume", "letter", "again"
# The longest line of your own a run takes. It's a steer, not a second set of instructions.
MAX_ASK = 300
ASKED = "You asked: "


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
PREVIOUS_OF = {DRAFT: "resume.previous.md", LETTER: "cover-letter.previous.md"}
PREVIOUS = PREVIOUS_OF[DRAFT]
ATTEMPTS = 3
TIME_LIMIT_MINUTES = 20
# Claude is never started with less than a minute of the time limit left, but the documents may still be built after
# it: once for the last rewrite, and once more to put the passing one back after a failed polish, each up to five
# minutes. Only past all of that has a run died.
STALE_MINUTES = TIME_LIMIT_MINUTES + 15
HERE = Path(__file__).parent
INSTRUCTIONS = HERE / KINDS[RESUME_KIND].instructions
# Draft again follows the daily run's own instructions, less what's about tools this run doesn't have. Each sentence
# here must be in tailor.md, which a test checks, so a change there can't quietly leave a run told to use tools.
TOOL_SENTENCES = (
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


MOVED_ON = "You moved this job on during the run, so the draft stays as it was."
# What a cover letter's findings start with, so a letter refresh is judged on the letter (#573).
LETTER_LABEL = checks.DRAFT_LABELS[LETTER]
# Said after a letter refresh on a draft its resume still blocks: the new letter is kept, and what fixes the rest.
STILL_BLOCKED = ("The cover letter passes the assay's checks of the letter, but the draft is still blocked for its "
                 "resume: Refresh resume or Edit the draft fixes that.")
# Said when a letter refresh fails: its tries aren't the daily run's (#573).
NOT_COUNTED = "A failed Refresh cover letter doesn't count against the daily run's tries at this job."


def resume_blocks(job) -> bool:
    """Whether a blocked draft's verdict has findings of the resume's, which no letter refresh can clear (#573)."""
    if job["status"] != "needs_fix":
        return False
    label = checks.DRAFT_LABELS[DRAFT]
    return any(error.startswith(label) for error in (job["check_result"] or {}).get("errors") or [])


def letter_findings(report: dict[str, Any]) -> list[str]:
    """The findings of a check that are the cover letter's own, which a letter refresh can clear."""
    return [error for error in report.get("errors") or [] if error.startswith(LETTER_LABEL)]


def _which(started_kind: str) -> str:
    return next(name for name, kind in KINDS.items() if kind.started == started_kind)


def states(conn) -> dict[int, dict[str, Any]]:
    """Each job's latest refresh of any kind, by job id, with `which` naming the kind of the run it was."""
    died = "The run stopped without finishing. Check the draft: the files from before it started are kept as *.previous.md in its folder."
    found = claude_code.latest(conn, STATE_NAMES, STALE_MINUTES, died)
    starts = tuple(kind.started for kind in KINDS.values())
    rows = conn.execute(
        f"""SELECT job_id, kind FROM events WHERE id IN (
                SELECT MAX(id) FROM events WHERE kind IN ({", ".join("?" * len(starts))}) GROUP BY job_id)""", starts).fetchall()
    for row in rows:
        if row["job_id"] in found:
            found[row["job_id"]]["which"] = _which(row["kind"])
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


def refusal(conn, job, which: str = RESUME_KIND) -> str | None:
    """Why this job's draft can't have this kind of run right now, if there's a reason."""
    if IS_EXAMPLE:
        # A real run would spend the visitor's Claude usage and overwrite the deliberately bad sample draft.
        return "The demo doesn't run Claude. In your own workspace, this rewrites the draft and re-runs the assay."
    if job["status"] not in REFRESHABLE or job["applied_at"]:
        return "Only a draft you haven't sent can be rewritten, so the documents on file stay the ones you sent."
    folder = ROOT / job["app_folder"] if job["app_folder"] else None
    if not folder or not (folder / DRAFT).exists():
        return "There's no draft to rewrite yet. Use Tailor this one first."
    if which == LETTER_KIND and not (folder / LETTER).exists():
        return "This draft has no cover letter to refresh. Draft again writes one, if cover letters are on."
    if states(conn).get(job["id"], {}).get("state") == "running":
        return "This draft is already being rewritten."
    return None


def begin(conn, job_id: int, which: str = RESUME_KIND, ask: str = "") -> None:
    """Claim the job, so a double click can't start two rewrites of one file. Your line goes on the started event,
    where the worker reads it."""
    if which not in KINDS:
        raise ValueError(f"Unknown kind of rewrite {which!r}.")
    ask = clean_ask(ask)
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
    from .daily import LETTER_SECTION  # The daily run imports this module's neighbours, so this waits until needed.

    text = (HERE / "tailor.md").read_text(encoding="utf-8")
    for sentence in TOOL_SENTENCES:
        text = text.replace(sentence, "")
    files = " and ".join(f"`{folder}/{name}`" for name in wanted(AGAIN_KIND, cfg))
    text = text.replace("{letter_section}", LETTER_SECTION if letters_on(cfg) else "").replace("{files}", files)
    return AGAIN_OPENING + text.replace("{folder}", folder)


def _your_line(ask: str) -> str:
    return ("\n## What the candidate asked for\n\n"
            "The candidate typed this line when starting the run. Follow it as far as the hard rules allow. If it asks for "
            "something they forbid, such as a claim the fact bank doesn't support, don't do it, and say so in your closing sentence.\n\n"
            f"> {ask}\n")


def prompt(job, folder: str, feedback: str = "", polish: str = "", unusable: bool = False, which: str = RESUME_KIND,
           ask: str = "", cfg: dict[str, Any] | None = None) -> str:
    """The instructions and the files. `feedback` is the checker's errors, or with `unusable`, why the last answer was no use."""
    kind = KINDS[which]
    if which == AGAIN_KIND:
        text = _again_text(folder, cfg)
        # The draft on file is what missed, so the first try isn't given it: only the masters, the posting and the
        # profile. A retry or a polish works on what the last try wrote, so it's given that.
        text += claude_code.files_section(ROOT, folder, (DRAFT, LETTER, NOTES) if feedback or polish else ())
        today = date.today()
        text += claude_code.job_line(job) + f"Today is {today:%B} {today.day}, {today.year}.\n"
    else:
        text = (HERE / kind.instructions).read_text(encoding="utf-8").replace("{folder}", folder)
        given = (DRAFT, LETTER, NOTES) if which == LETTER_KIND else (DRAFT, NOTES)
        text += claude_code.files_section(ROOT, folder, given)
        today = date.today()
        text += claude_code.job_line(job) + f"Today is {today:%B} {today.day}, {today.year}.\n"
    # The AI usage review's fact lines, only when the job asks for AI skills: otherwise they aren't a source for it.
    posting = job["description"] or checks.saved_posting(ROOT / folder)
    text += aiusage.prompt_section(cfg, aiusage.asked_for(f"{job['title']}\n{posting}"), root=ROOT)
    if ask:
        text += _your_line(ask)
    if feedback:
        heading = "Your last answer couldn't be used:" if unusable else "The fact checker blocked your last draft. Fix the draft:"
        text += f"\n{heading}\n{feedback if unusable else claude_code.quoted(feedback)}\n"
    if polish:
        text += f"\n{checks.POLISH_ASK}\n{claude_code.quoted(polish)}\n"
    if which == AGAIN_KIND:
        rest = [name for name in wanted(AGAIN_KIND, cfg) if name != DRAFT]
        also = ("Hand back " + " and ".join(f"`{name}`" for name in rest)
                + " the same way, whole, each in a block of its own. All of them are needed.\n\n")
        return text + claude_code.hand_back(DRAFT).replace("Outside the blocks,", also + "Outside the blocks,")
    return text + claude_code.hand_back(kind.required, kind.optional)


def _ask(conn, cfg, job_id: int, folder: str, claude: str, text: str, deadline: float, which: str) -> str:
    """One run, its rewrite saved in the folder. Returns Claude's sentence for the dashboard.

    An answer missing a document it had to hand back counts as a failed run and raises NoDocument, leaving the files
    as they were. So does moving the job on while Claude wrote, since the documents on file are then the ones you sent.
    """
    kind = KINDS[which]
    answer = claude_code.ask(conn, job_id, kind.usage, command(claude, cfg), text, ROOT, deadline - time.monotonic(), TIME_LIMIT_MINUTES)
    try:
        found, summary = claude_code.documents(answer, kind.required, tuple(name for name in changes(which, cfg) if name != kind.required))
        missing = [name for name in wanted(which, cfg) if name not in found]
        if missing:
            said = " ".join(answer.split())
            raise NoDocument(f"Claude didn't hand back {' or '.join(missing)}, so nothing was saved. Its answer began: {said[:160]}")
    except NoDocument:
        claude_code.mark_failed(conn, answer)
        raise
    job = get_job(conn, job_id)
    if job["status"] not in REFRESHABLE or job["applied_at"]:
        raise RefreshFailed(MOVED_ON)
    claude_code.save_documents(ROOT / folder, found)
    return summary


def _polish(conn, cfg, job_id: int, folder: str, claude: str, report: dict[str, Any], deadline: float, which: str, ask: str) -> None:
    """One more pass over a rewrite that passed with warnings it can clear. Only the warnings about what this run
    writes are asked about. If the pass fails the assay, or adds a title warning the rewrite didn't have (adv-warnings),
    the rewrite that passed goes back."""
    asks = checks.polish_requests(report, letter=which != RESUME_KIND)
    if which == LETTER_KIND:
        asks = [item for item in asks if item.startswith("Cover letter")]
    if not asks or deadline - time.monotonic() < claude_code.MIN_ASK_SECONDS:
        return
    files = [ROOT / folder / name for name in changes(which, cfg)]
    kept = {path: path.read_bytes() for path in files if path.exists()}
    try:
        text = prompt(get_job(conn, job_id), folder, polish="\n".join(f"- {item}" for item in asks), which=which, ask=ask, cfg=cfg)
        _ask(conn, cfg, job_id, folder, claude, text, deadline, which)
        checked = finish_job(conn, cfg, job_id, count_try=which != LETTER_KIND)
        if checked["ok"] and not set(checks.title_warnings(checked)) - set(checks.title_warnings(report)):
            return
    except ClaudeFailed:
        pass  # Moving the job on meanwhile lands here too, before anything was saved.
    _put_back(files, kept)
    job = get_job(conn, job_id)
    if job["status"] in REFRESHABLE and not job["applied_at"]:
        # A sent job's folder is a record, so it isn't rebuilt. The draft put back was judged before, so it's no try.
        finish_job(conn, cfg, job_id, count_try=False)
        # So the block of the pass thrown away isn't counted as a try of the rewrite that's back (#524).
        log_event(conn, job_id, "polished", f"A pass to clear the assay's warnings wasn't kept, so the rewrite {store.PUT_BACK}.")
        conn.commit()


def _rewrite(conn, cfg, job_id: int, folder: str, claude: str, which: str, ask: str) -> str:
    deadline = time.monotonic() + TIME_LIMIT_MINUTES * 60
    feedback = ""
    missing: NoDocument | None = None
    for _ in range(ATTEMPTS):
        job = get_job(conn, job_id)
        text = prompt(job, folder, feedback, unusable=missing is not None, which=which, ask=ask, cfg=cfg)
        try:
            summary = _ask(conn, cfg, job_id, folder, claude, text, deadline, which)
        except NoDocument as err:
            missing = err
            names = wanted(which, cfg)
            lacked = f"no {names[0]} block" if len(names) == 1 else f"not all of {', '.join(names)}, each in a block of its own"
            feedback = f"- Your answer had {lacked}, so nothing was saved. Hand back the whole of each, as the end of these instructions says."
            continue
        missing = None
        # A letter refresh's tries are yours, not the daily run's, so a failed one counts none of them (#573).
        report = finish_job(conn, cfg, job_id, count_try=which != LETTER_KIND)
        if report["ok"]:
            _polish(conn, cfg, job_id, folder, claude, report, deadline, which, ask)
            return summary
        if checks.unfixable(report):
            raise RefreshFailed("; ".join(report["errors"]))
        errors = report["errors"]
        if which == LETTER_KIND:
            # Judged on the letter: once it has no finding of its own, what's left is the resume's, which another try at
            # the letter can't clear, so the new letter stays and the run says what does.
            errors = letter_findings(report)
            if not errors:
                return summary
        feedback = "\n".join(f"- {error}" for error in errors)
        unsure = checks.title_warnings(report)
        if unsure:  # A title warning doesn't block, but a rewrite is a chance to say whose it is (adv-warnings).
            feedback += ("\nThese don't block the draft, but each may read as a title the candidate didn't hold. Use a "
                         "title the record holds, or say plainly whose it is:\n" + "\n".join(f"- {warning}" for warning in unsure))
    if missing:
        raise RefreshFailed(f"{missing} It was asked {ATTEMPTS} times.")
    raise RefreshFailed(f"The rewrite didn't pass the assay after {ATTEMPTS} tries: {feedback}")


def _put_back(files: list[Path], kept: dict[Path, bytes]) -> None:
    """The files as they were before, with any file the run added taken away again."""
    for path in files:
        if path in kept:
            path.write_bytes(kept[path])
        elif path.exists():
            path.unlink()


def run(conn, cfg, job_id: int, claude: str | None = None) -> bool:
    """Do the rewrite the latest start asked for. On any failure the earlier draft and its documents go back. Returns
    whether it worked."""
    which, ask = request(conn, job_id)
    kind = KINDS[which]
    job = get_job(conn, job_id)
    write_posting(ROOT / job["app_folder"], job, overwrite=False)
    folder = job["app_folder"]
    files = [ROOT / folder / name for name in changes(which, cfg)]
    kept = {path: path.read_bytes() for path in files if path.exists()}
    # The copies from before this run, kept while it runs. A run that fails puts back the copies that were there
    # before it, so an earlier version kept there, such as the one before your own edit, isn't lost.
    previous = {path.parent / PREVIOUS_OF[path.name]: content for path, content in kept.items() if path.name in PREVIOUS_OF}
    earlier = {path: path.read_bytes() if path.exists() else None for path in previous}
    for path, content in previous.items():
        path.write_bytes(content)
    try:
        claude = claude or find_claude()
        if not claude:
            raise RefreshFailed("Claude Code wasn't found on this PC.")
        summary = _rewrite(conn, cfg, job_id, folder, claude, which, ask)
    except Exception as err:  # Anything uncaught here would leave the dashboard saying "refreshing" for 25 minutes.
        rewritten = any(not path.exists() or path.read_bytes() != kept[path] for path in kept) or any(
            path.exists() for path in files if path not in kept)
        conn.rollback()
        job = get_job(conn, job_id)
        if job["applied_at"]:
            # Sent meanwhile: the folder is now the record of what went, whatever it holds, so nothing is put back.
            log_event(conn, job_id, FAILED, f"{err} You sent this application during the run, so its folder was left as it was."[:1500])
            conn.commit()
            return False
        _put_back(files, kept)
        for path, content in earlier.items():
            if content is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(content)
        said = str(err).rstrip()
        detail = f"{said}{'' if said.endswith(('.', '!', '?')) else '.'} The earlier draft is still in place."
        if which == LETTER_KIND:
            detail += f" {NOT_COUNTED}"
        try:
            if rewritten and job["status"] in REFRESHABLE:
                # The draft that's back was judged before the run, so checking it again is no try at it.
                finish_job(conn, cfg, job_id, count_try=False)
        except Exception as rebuild:
            detail += f" Its documents couldn't be rebuilt: {rebuild}"
        log_event(conn, job_id, FAILED, detail[:1500])
        conn.commit()
        return False
    unchanged = all(path.exists() and path.read_bytes() == kept.get(path) for path in files if path.name != NOTES)
    said = f"Claude left {kind.noun} as it was." if unchanged else summary[:500] or f"Rewrote {kind.noun}."
    if which == LETTER_KIND and get_job(conn, job_id)["status"] == "needs_fix":
        said = f"{said.rstrip()} {STILL_BLOCKED}"
    log_event(conn, job_id, DONE, said)
    conn.commit()
    return True
