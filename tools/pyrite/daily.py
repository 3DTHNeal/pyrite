"""The Claude run, driven by code: Claude judges and writes, and this module does everything else.

A posting is untrusted text from the internet, so Claude never gets a shell here. Each posting is judged
by its own run that has no tools at all. Each application is written by a run that can change only that
application's own files. Recording verdicts, making folders, building documents and running the fact
checker all happen in this code, so no instruction in a posting can reach them.
"""
import functools
import json
import re
import subprocess
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any

from . import (
    aiusage,
    allowed,
    calllimit,
    checks,
    claude_code,
    confirm,
    culture,
    dealbreakers,
    discover,
    drafthold,
    findings,
    keepdraft,
    known,
    myroles,
    outcomes,
    prompts,
    recheck,
    refresh,
    runstop,
    skillage,
    stretch,
    whyfailed,
)
from .claude_code import CantGoOn, ClaudeFailed, OutOfTime, find_claude
from .deadline import past
from .pipeline import (
    BOARD_FIELDS,
    JUDGE_SAID,
    JUDGE_TRIES,
    apply_triage,
    document_names,
    ensure_folder,
    finish_job,
    judge_put_back,
    not_put_back,
    polish_undone,
    put_back,
    queue,
    read_first,
    ready_to_send,
    text_read,
    worth_a_look,
)
from .store import NO_TEXT, NO_VERDICT, ROOT, UnreadableFile, get_job, load_config, log_event, now, shorten, unclear_verdicts

FITS = ("strong", "good", "stretch", "skip")
# A first draft and two fixes, as the instructions for a hand-run session allow.
ATTEMPTS = 3
# What the daily run asks Claude for: judging, writing, and looking up how old a skill is when that's on. Its calls are
# told from another run's by these, for the field report and for your limits on a run (#562).
RUN_KINDS = ("triage", "tailor", skillage.KIND)
# The timeline's mark of a try after the first, each one more Claude call.
RETRIED = "retried"
ASK_MINUTES = claude_code.ASK_MINUTES
TIME_LIMIT_MINUTES = 120
TAILORING = ("shortlisted", "needs_fix")
TRIAGE_INSTRUCTIONS = Path(__file__).parent / "triage.md"
# The whole reason is kept, and cards and tables shorten it for themselves. This only stops a runaway reply.
REASON_LIMIT = 2000
UNSAFE_TEXT = re.compile(r"[\s\x00-\x1f\x7f-\x9f]+")


class RunFailed(ClaudeFailed):
    """Claude failed every time it was asked, or the run couldn't go on, so the run failed. `problem` is what the run's
    record keeps: the cause and the step that fits it, for To do and the status line, with the long detail apart (#600)."""

    def __init__(self, problem: dict[str, Any]):
        self.problem = problem
        super().__init__(f"{problem['line']} {problem['next']}" + (f"\n\n{problem['detail']}" if problem["detail"] else ""))


class ProfileChanged(ClaudeFailed):
    """What drafts are judged by changed while Claude was writing. So the run stops rather than check any more of them
    against something it didn't start with.

    `problem` is what the run's record keeps, so the dashboard can name the files and let you say the change was yours.
    `line` is the change in one sentence, for the field report and the timeline."""

    def __init__(self, message: str, job_id: int | None = None, files: list[str] | None = None,
                 confirmed: list[str] | None = None, line: str = ""):
        super().__init__(message)
        self.line = line or message
        self.problem: dict[str, Any] = {"kind": claude_code.PROFILE_CHANGED, "job_id": job_id, "files": list(files or ())}
        if confirmed:
            # Lines that appeared under "Confirmed lines": saying the change was yours asks for the code (#434).
            self.problem["confirmed"] = list(confirmed)


# The profile files whose changes can let drafts say more, by the names confirm.loosening knows them by.
LOOSENING = {"profile/facts.md": "facts", "profile/approved-terms.txt": "terms", "profile/search.toml": "config"}


def parse_verdict(message: str) -> tuple[str, str] | None:
    """The fit and reason from Claude's reply, or None if it didn't give a usable one.

    The reply should be one verdict. One with a second verdict in it, such as one it copied from a posting that wrote
    its own, can't be told from the real one, so it counts as no verdict and the job is judged again next run. Each
    object is read whole, so braces quoted inside a reason don't break it.
    """
    found = _verdicts(message)
    return found[0][:2] if len(found) == 1 else None


def verdict_advice(message: str) -> dict[str, Any] | None:
    """What the one verdict in Claude's reply says of a stretch's gap and the honest material for it, as
    stretch.from_reply keeps it; None for any other fit, or a reply parse_verdict() doesn't take."""
    found = _verdicts(message)
    if len(found) != 1 or found[0][0] != "stretch":
        return None
    return stretch.from_reply(found[0][2])


def _verdicts(message: str) -> list[tuple[str, str, dict[str, Any]]]:
    """Each usable verdict in a reply, as (fit, reason, the whole object)."""
    decoder = json.JSONDecoder()
    text, position = message or "", 0
    found: list[tuple[str, str, dict[str, Any]]] = []
    while (start := text.find("{", position)) != -1:
        try:
            data, end = decoder.raw_decode(text, start)
        except ValueError:
            position = start + 1
            continue
        position = end
        if not isinstance(data, dict):
            continue
        fit, reason = data.get("fit"), data.get("reason")
        if fit in FITS and isinstance(reason, str) and reason.strip():
            found.append((fit, shorten(UNSAFE_TEXT.sub(" ", reason).strip(), REASON_LIMIT), data))
    return found


def markings(marks: dict[str, Any] | None, cfg: dict[str, Any] | None = None) -> str:
    """Pyrite's own read of a listing (known.markings), then how old the skills it asks for are."""
    return known.markings(marks, cfg) + skillage.prompt_section(marks) if marks else ""


def triage_prompt(job, marks: dict[str, Any] | None = None, history: str = "", cfg: dict[str, Any] | None = None) -> str:
    """`history` is what came back from earlier applications, as outcomes.prompt_section words it. `cfg` is search.toml, so
    the markings say where the job is by your settings as they are now."""
    board = {key: job[key] for key in BOARD_FIELDS}
    # Triage runs with no tools, so a posting can't steer it into reading anything: the two files it judges by come with it.
    return (TRIAGE_INSTRUCTIONS.read_text(encoding="utf-8") + claude_code.profile_section(ROOT, claude_code.PROFILE_FILES[:2])
            + history + markings({**marks, "description": job["description"]} if marks else None, cfg) + claude_code.job_line(job) + "\n"
            + claude_code.posting_block(board, job["description"]) + "\n")


def tailor_files(folder: str, cfg: dict[str, Any]) -> list[str]:
    """The only files a tailoring run may change."""
    names = ["resume.md", "notes.md"] + (["cover-letter.md"] if cfg["run"].get("cover_letters", True) else [])
    return [f"{folder}/{name}" for name in names]


def tailor_prompt(job, folder: str, cfg: dict[str, Any], feedback: str = "", polish: str = "", about: str = "") -> str:
    """`about` is what Pyrite knows of the job and its employer, as known.prompt_section words it."""
    letters = cfg["run"].get("cover_letters", True)
    files = " and ".join(f"`{path}`" for path in tailor_files(folder, cfg))
    text = prompts.fill("tailor.md", letter_section=prompts.letter_section(letters), files=files, folder=folder)
    today = date.today()
    text += claude_code.files_section(ROOT, folder, tuple(path.rsplit("/", 1)[1] for path in tailor_files(folder, cfg)))
    text += claude_code.job_line(job) + f"Today is {today:%B} {today.day}, {today.year}.\n"
    text += about + skillage.prompt_section(skillage.signals(job["description"] or "", today))
    text += culture.tailor_section(job["company"] or "", today)
    text += myroles.prompt_section(job, ROOT, cfg)
    # The AI usage review's fact lines, only when the job asks for AI skills: otherwise they aren't a source for it.
    posting = checks.posting_text(job, ROOT / folder)
    text += aiusage.prompt_section(cfg, aiusage.asked_for(f"{job['title']}\n{posting}"), root=ROOT)
    if feedback:
        text += f"\nThe fact checker blocked your last draft. Fix the draft:\n{claude_code.quoted(feedback)}\n"
    if polish:
        text += f"\n{checks.POLISH_ASK}\n{claude_code.quoted(polish)}\n"
    return text


def _ask(conn, job_id: int, kind: str, cmd: list[str], text: str, deadline: float) -> str:
    seconds = min(ASK_MINUTES * 60, deadline - time.monotonic())
    try:
        return claude_code.ask(conn, job_id, kind, cmd, text, ROOT, seconds, ASK_MINUTES)
    except ClaudeFailed as err:
        if seconds < ASK_MINUTES * 60 and isinstance(err.__cause__, subprocess.TimeoutExpired):
            raise OutOfTime("The run's time was up before Claude finished.") from err  # The run's clock, not a slow Claude.
        raise


def judge(conn, job_id: int, claude: str, deadline: float, marks: dict[str, Any] | None = None, cfg: dict[str, Any] | None = None,
          history: str = "") -> str | None:
    """Have Claude judge one posting, and record the verdict here. Returns the fit, or None if it couldn't be judged.

    `marks` is the posting as the queue ranked it, whose ghost and scam markings go to Claude with it. `cfg` is
    search.toml, for the model and effort it names. `history` is what came back from earlier applications."""
    job = get_job(conn, job_id)
    if job["status"] != "new" or not job["description"].strip():
        return None  # Moved on meanwhile, or nothing to read. An empty posting is left for you.
    reply = _ask(conn, job_id, "triage", claude_code.command(claude, [], cfg), triage_prompt(job, marks, history, cfg), deadline)
    verdict = parse_verdict(reply)
    if not verdict:
        claude_code.mark_failed(conn, reply)
    if get_job(conn, job_id)["status"] != "new":
        return None
    if not verdict:
        last = unclear_verdicts(conn).get(job_id, 0) + 1 >= JUDGE_TRIES
        log_event(conn, job_id, NO_VERDICT, JUDGE_SAID["verdict"] if last else
                  "Claude's answer held no single verdict, so this posting wasn't judged. The next run asks again.")
        conn.commit()
        return None
    apply_triage(conn, job_id, *verdict, verdict_advice(reply), stretch.reason_held(job, verdict[1], cfg or load_config()))
    conn.commit()
    return verdict[0]


def _moved(conn, job_id: int, *stages: str) -> bool:
    """Whether you've moved a job on, or sent it, since the run drew up its list of those at `stages`. It's in none of the
    run's counts then: not judged or written by it, nor left over."""
    job = get_job(conn, job_id)
    return job["status"] not in stages or bool(job["applied_at"])


def _keep(files: list[Path]) -> dict[Path, bytes]:
    return {path: path.read_bytes() for path in files if path.exists()}


def _undo(conn, cfg: dict[str, Any], job_id: int, files: list[Path], kept: dict[Path, bytes], judged: str | None) -> None:
    """Take back what a run wrote and nothing judged. `judged` is the job's verdict as the run last saw it: with another
    since, a draft that passed as it is now is newer than the run's copy, so it stays (#616), and any other is judged
    again once the copy is back, since that verdict may be of text that's gone."""
    there = _keep(files)
    if there == kept:
        return
    job = get_job(conn, job_id)
    if job["check_result"] == judged:
        put_back(files, kept)
        return
    verdict = json.loads(job["check_result"] or "{}")
    if verdict.get("ok") and not checks.changed_since(files[0].parent, verdict.get("checked") or {}):
        return
    put_back(files, kept)
    if job["status"] in ("ready", *TAILORING) and not job["applied_at"]:
        finish_job(conn, cfg, job_id, count_try=False)


def _text(data: bytes | None) -> str:
    return (data or b"").decode("utf-8", errors="replace")


def _profile_unchanged(conn, job_id: int, profile: dict[str, bytes | None], files: list[Path], kept: dict[Path, bytes]) -> None:
    """Raise ProfileChanged, with what this run wrote undone, if what the draft is judged by changed since `profile`.

    The message names the files and what the change lets drafts say that they couldn't before, so you can tell your own
    edit from one you didn't make. The job's timeline keeps it too."""
    now_there = claude_code.profile_snapshot(ROOT, like=profile)
    changed = claude_code.profile_changes(profile, now_there)
    if not changed:
        return
    refused = put_back(files, kept)
    loosens = [phrase for path in changed if path in LOOSENING
               for phrase in confirm.loosening(LOOSENING[path], _text(profile.get(path)), _text(now_there.get(path)))]
    # And any "Do not use" name the change as a whole stops blocking, from whichever files it touched (#272).
    unread = ""
    try:
        loosens += confirm.unblocked({path: _text(profile.get(path)) for path in changed},
                                     {path: _text(now_there.get(path)) for path in changed}, loosens)
    except UnreadableFile as err:
        unread = f" {err}"  # What it stops blocking can't be told without that file, so say so (#838).
    company = get_job(conn, job_id)["company"]
    files_said = claude_code.some(changed)
    line = f"{files_said} changed while Claude was writing the {company} draft, so the run stopped and that draft went back as it was."
    said = f"{line}{not_put_back(refused)}"
    if loosens:
        said += f" The change will {claude_code.some(loosens)}."
    said += unread
    said += " If you made this change, say so. If you didn't, look it over before tailoring again."
    log_event(conn, job_id, claude_code.PROFILE_CHANGED,
              f"{files_said} changed while Claude was writing this draft, so the run stopped "
              + (f"and the draft isn't back as it was.{not_put_back(refused)}" if refused else "and the draft went back as it was."))
    conn.commit()
    facts = "profile/facts.md"
    added = confirm.added_lines(_text(profile.get(facts)), _text(now_there.get(facts))) if facts in changed else []
    raise ProfileChanged(said, job_id, changed, added, line)


def _time_left(deadline: float) -> bool:
    return deadline - time.monotonic() >= claude_code.MIN_ASK_SECONDS


def tailor(conn, cfg: dict[str, Any], job_id: int, claude: str, deadline: float, say=lambda step: None,
           budget: calllimit.Budget | None = None) -> bool:
    """Have Claude write one application, and let the fact checker decide. Returns whether it's ready.

    The draft is the run's own until this returns: raises drafthold.Held, having touched nothing, when a rewrite you
    started has it (#616), and OutOfTime when the run's time is up with a try left to make. `say` hears each step before it starts, so a long job keeps showing signs of life on the
    dashboard. The run may read only its own job's folder. `budget` is what the run may still spend under your limits, which it asks before
    each draft: a second or third try it doesn't allow isn't made, so a draft stops as the assay last left it."""
    with drafthold.holding(conn, job_id, drafthold.RUN, lambda: refresh.rewriting(conn, job_id)):
        folder = ensure_folder(conn, job_id)  # Once it's held, since a tidy moves only a folder that nothing holds.
        with claude_code.own_folder_only(ROOT, folder) as settings:
            cmd = claude_code.command(claude, tailor_files(folder, cfg), cfg, settings)
            return _tailor(conn, cfg, job_id, folder, cmd, deadline, say, budget)


def _tailor(conn, cfg: dict[str, Any], job_id: int, folder: str, cmd: list[str], deadline: float, say,
            budget: calllimit.Budget | None = None) -> bool:
    files = [ROOT / path for path in tailor_files(folder, cfg)]
    row = get_job(conn, job_id)
    # A whole draft is written from the posting as it is today, put back with the draft where a try fails (#764).
    anew = discover.posting_is_old(conn, row)
    if anew:
        files.append(ROOT / folder / checks.POSTING_FILE)
    ai = checks.review_called_for(row["title"], checks.posting_text(row, ROOT / folder))
    profile = claude_code.profile_snapshot(ROOT, ai)
    about, feedback = known.prompt_section(conn, cfg, row, folder), ""
    for attempt in range(1, ATTEMPTS + 1):
        job = get_job(conn, job_id)
        if job["status"] not in TAILORING or job["applied_at"]:
            return False  # You moved it on or sent it, so it's left as it is.
        if not _time_left(deadline):
            if attempt > 1:
                log_event(conn, job_id, LIMIT_CUT, f"The run's time was up before try {attempt} of {ATTEMPTS}, so the next run "
                                                   "tries this draft again.")
                conn.commit()
            raise OutOfTime("The run's time was up before Claude could be asked again.")
        # The run asked before it began this draft. A Stop since then counts as made during its first try, or the run would
        # say it tailored one it never began.
        if attempt > 1 and budget is not None and not budget.allows():
            # Checked and blocked, it waits for the next run's try, which costs you nothing more to ask for.
            budget.cut += 1
            log_event(conn, job_id, LIMIT_CUT, f"{'You' if budget.by_you else 'Your limit on Claude calls'} stopped the run "
                                               f"before try {attempt} of {ATTEMPTS}, so the next run tries this draft again.")
            conn.commit()
            return False
        if attempt > 1:
            # Each try is a Claude call of its own, so the timeline says this one was another (#555).
            log_event(conn, job_id, RETRIED, f"Try {attempt} of {ATTEMPTS}: Claude was asked to fix what the assay blocked, "
                                             "one more Claude call.")
            conn.commit()
        say(f"writing draft {attempt}")
        # The draft from before this try stays on disk until the try is judged, so a stop at any point loses nothing (#779).
        there = any(path.exists() for path in files if path.name != checks.POSTING_FILE)
        stopped = (TAILOR_FAILED, "The run stopped before it finished writing this draft, so "
                                  + ("the draft is back as it was." if there else "nothing it wrote was kept as the draft."))
        with keepdraft.writing(conn, ROOT / folder, [path.name for path in files], job_id=job_id, settles=True, said=(stopped,)) as keep:
            kept = keep.was
            if anew:
                keepdraft.new_posting(conn, ROOT / folder, job)
            led_by = myroles.told(job, ROOT, cfg)[1]
            try:
                _ask(conn, job_id, "tailor", cmd, tailor_prompt(job, folder, cfg, feedback, about=about), deadline)
            except ClaudeFailed:
                _undo(conn, cfg, job_id, files, kept, job["check_result"])  # Half written, so a failed try loses nothing (#600).
                raise
            keepdraft.writes(ROOT / folder)
            _profile_unchanged(conn, job_id, profile, files, kept)
            if get_job(conn, job_id)["status"] not in TAILORING:
                _undo(conn, cfg, job_id, files, kept, job["check_result"])  # You moved it on while Claude wrote.
                return False
            say(f"checking draft {attempt}")
            # What you allowed on an earlier draft is no reason to write the line again.
            report = allowed.of_job(finish_job(conn, cfg, job_id, read=text_read(job)), job)
        written = _keep(files).get(files[0])
        myroles.wrote(conn, job_id, led_by, kept.get(files[0]), written)
        discover.drafted_anew(conn, job_id)
        conn.commit()
        if report["ok"]:
            polish(conn, cfg, job_id, folder, cmd, report, deadline, profile, say, budget)
            myroles.wrote(conn, job_id, led_by, written, _keep(files).get(files[0]))
            conn.commit()
            # A polish that failed puts this draft back, which is ready again unless its documents couldn't be (#748).
            return get_job(conn, job_id)["status"] != "needs_fix"
        if checks.unfixable(report):
            return False  # Not something a rewrite can fix, such as a failed build.
        feedback = findings.feedback(report)
    return False


def polish(conn, cfg: dict[str, Any], job_id: int, folder: str, cmd: list[str], report: dict[str, Any], deadline: float, profile: dict[str, bytes | None],
           say=lambda step: None, budget: calllimit.Budget | None = None) -> None:
    """One more pass over a draft that passed with warnings a rewrite can clear, such as a letter naming unapproved
    terms or a resume that copies the posting's skill terms. Unless that pass passes the assay, the passing draft goes
    back: when it fails, when it adds a title warning the draft didn't have (adv-warnings), when Claude does, when you
    move the job on meanwhile, and when anything else goes wrong."""
    asks = checks.polish_requests(report, letter=cfg["run"].get("cover_letters", True))
    if not asks or not _time_left(deadline) or (budget is not None and not budget.allows()):
        return  # A draft that passed keeps its warnings rather than spend a call past your limit clearing them.
    was = get_job(conn, job_id)
    try:
        with keepdraft.writing(conn, ROOT / folder, [Path(path).name for path in tailor_files(folder, cfg)], job_id=job_id,
                               documents=document_names(cfg, was["company"]),
                               said=(keepdraft.stopped_clearing("draft"),)) as keep:
            _polish(conn, cfg, job_id, folder, cmd, report, deadline, profile, asks, was, keep, say)
    except keepdraft.CantKeep:
        return  # What passed can't be kept to put back, so it stays as it is, warnings and all.


def _polish(conn, cfg: dict[str, Any], job_id: int, folder: str, cmd: list[str], report: dict[str, Any], deadline: float,
            profile: dict[str, bytes | None], asks: list[str], was, keep: keepdraft.Kept, say) -> None:
    failure: Exception | None = None
    added: list[str] = []
    try:
        job = get_job(conn, job_id)
        text = tailor_prompt(job, folder, cfg, polish=findings.requests(asks), about=known.prompt_section(conn, cfg, job, folder))
        say("clearing the assay's warnings")
        _ask(conn, job_id, "tailor", cmd, text, deadline)
        keepdraft.writes(ROOT / folder)
        _profile_unchanged(conn, job_id, profile, keep.files, keep.was)
        if get_job(conn, job_id)["status"] == "ready":
            others = keep.only(keepdraft.asked_of(report, asks))  # It was told to change nothing else (#862).
            say("checking the cleared draft")
            checked = allowed.of_job(finish_job(conn, cfg, job_id), job)
            # A pass that only polishes adds no title to check: one it adds puts the passing draft back (adv-warnings).
            added, lost = checks.title_changes(report, checked) if checked["ok"] else ([], [])
            if checked["ok"] and not added:
                log_event(conn, job_id, "polished", keep.cleared(checks.polish_kept(asks, lost), others, copies=True))
                conn.commit()
                return
    except Exception as err:  # Whatever it was, the draft that passed goes back first.
        failure = err
    refused = keep.put_back()
    if isinstance(failure, ProfileChanged):
        raise failure
    if get_job(conn, job_id)["status"] in ("ready", "needs_fix"):
        say("putting the passing draft back")
        back = judge_put_back(conn, cfg, job_id, was)
        why = "added a title to check" if added else "failed it instead"
        log_event(conn, job_id, "polished", polish_undone(why, "draft", back, refused))
    else:
        # A sent job's folder is a record of what went, which is the draft that passed, so nothing is rebuilt.
        log_event(conn, job_id, "polished", "You moved this job on during a pass to clear the assay's warnings, "
                  + (f"and the draft that passed isn't back as it was.{not_put_back(refused)}" if refused
                     else "so the draft that passed is back as it was."))
    conn.commit()
    if failure is not None and (isinstance(failure, CantGoOn) or not isinstance(failure, ClaudeFailed)):
        raise failure


def _count(number: int, one: str, many: str | None = None) -> str:
    return f"{number} {one if number == 1 else many or one + 's'}"


TRIAGE_FAILED, TAILOR_FAILED = "triage_failed", "tailor_failed"
# A draft blocked on a try, whose next try your limit on Claude calls (#562), the run's time (#780) or your Stop (#790) left for
# the next run.
LIMIT_CUT = "limit_cut"


def _claude_failed(conn, job_id: int, kind: str, err: ClaudeFailed, errors: list[str]) -> None:
    """Keep a Claude run that failed on its job's timeline, and its error for the run's summary."""
    what = "this posting wasn't judged" if kind == TRIAGE_FAILED else "this draft wasn't finished"
    log_event(conn, job_id, kind, f"Claude failed, so {what}: {err}"[:1000])
    conn.commit()
    errors.append(str(err))


def first_failure(errors: list[str]) -> str:
    """What Claude said the first time, as a sentence that ends before the next one starts."""
    if not errors:
        return ""
    said = errors[0].rstrip()
    return f"The first failure: {said}{'' if said.endswith(('.', '!', '?')) else '.'}"


def _lost(drafts: int, of_drafts: int, postings: int, of_postings: int, errors: list[str]) -> dict[str, str] | None:
    """What Claude's failures cost a run that isn't a failed one: its drafts, or with none lost, its postings."""
    if drafts and errors:
        return whyfailed.lost(drafts, of_drafts, "draft", "written", errors[-drafts:])  # Judged first, so the last are theirs.
    return whyfailed.lost(postings, of_postings, "posting", "judged", errors) if postings and errors else None


def _unsaid(errors: list[str], lost: dict[str, str] | None) -> list[str]:
    """The errors the report still has to quote: none once its first line says the cause, unless no cause was known."""
    return [] if lost and lost["cause"] != "other" else errors


def _failed(message: str, detail: str, worked: bool, name: str = "The run") -> RunFailed:
    """The failure of a whole run, for what Claude said, with what the run did as its detail."""
    problem = {**whyfailed.outcome(message, datetime.fromisoformat(now()).astimezone(), worked, name), "detail": detail}
    return RunFailed(problem)


def briefing(judged: dict[str, Any], unjudged: int, ready: list[str], blocked: list[str], failing: list[str],
             send_first: tuple[str, str, bool, int] | None, not_judged: int = 0, not_written: list[str] | None = None,
             errors: list[str] | None = None, unsure: list[str] | None = None, held: int = 0,
             edited: list[str] | None = None, held_back: int = 0, retrying: list[str] | None = None,
             not_tried: int = 0, rewriting: list[str] | None = None, dealbroken: str = "", unclear: list[str] | None = None,
             yours: list[str] | None = None, near: int = 0, not_reached: int = 0,
             unchecked: list[str] | None = None) -> str:
    """The morning briefing, written from what the run did. No model writes it, so no posting can word it.

    `send_first` is the draft to send first of every one that can go, as (its name, its fit reason, whether an earlier
    run wrote it, how many things worth a look it has, #602), so it names the top of To do's Send list, or None when
    nothing can go (#526). `not_judged` is how
    many of the `unjudged` Claude failed on, and `not_written` the drafts it failed on, with `errors` what it said each
    time. `unsure` are the ready drafts with a title warning to read before sending. `held` is how many drafts your
    limit on Claude calls left for the next run, which the run's first sentence counts (#562), and `held_back` how many
    postings it left unjudged, so neither "No new postings" nor "Nothing was waiting" is said beside it. `edited` are
    the blocked drafts the run left alone since you edited them by hand (#569), and `retrying` those blocked on a try
    whose next try was left for the next run, which needn't be fixed by hand. `rewriting` are those a rewrite you
    started had when their turn came (#616). `not_tried` is how many drafts were
    in line when the run had to stop, so it doesn't say nothing was. `dealbroken` is what your dealbreakers held back,
    as dealbreakers.held_said() puts it (#606). `unclear` are the postings Claude gave no clear verdict on that the next
    run asks about again, and `yours` the prospects no run can judge, which are left to you (#808). `near` is how many
    of those it judged are in your area, whichever place each took in the line (#756, #851). `not_reached` is how many drafts the run's time, or a change to your profile, left for the next run
    (#780), which the first sentence counts. `unchecked` are the blocked drafts still to be checked again after an update
    to the fact check, which the run left alone (#895)."""
    parts = []
    total = sum(judged.values())
    if total:
        parts.append(f"Judged {_count(total, 'new posting')}: {judged['strong']} strong, {judged['good']} good, "
                     f"{judged['stretch']} a stretch and {judged['skip']} skipped.")
        if near:
            parts.append(f"Of those, {near} {'was' if near == 1 else 'were'} in your area.")
    elif not unjudged and not held_back:
        parts.append("No new postings to judge.")
    if unjudged:
        why = ", since Claude failed," if not_judged == unjudged else f" ({not_judged} since Claude failed)" if not_judged else ""
        parts.append(f"{_count(unjudged, 'posting')} couldn't be judged{why} and {'is' if unjudged == 1 else 'are'} still on the radar.")
    if unclear:
        parts.append(f"Claude gave no clear verdict on {claude_code.some(unclear)}, so the next run asks again.")
    if yours:
        parts.append(f"Left to you to judge, since Claude can't: {claude_code.some(yours)}. To do says why.")
    parts.append(dealbroken)
    send = ""
    if send_first:
        name, reason, earlier, warned = send_first
        send = (f"Send {name} first{' ' if warned else ''}{read_first(warned)}{', a draft from an earlier run that is still waiting' if earlier else ''}."
                + (f" {reason}" if reason else ""))
    if ready:
        parts.append(f"{_count(len(ready), 'resume is', 'resumes are')} ready: {', '.join(ready)}.")
        parts.append(send)
        if unsure:
            parts.append(f"Before sending {', '.join(unsure)}, read the title the assay asks you to check under Worth a look.")
    if blocked:
        parts.append(f"Blocked by the assay: {', '.join(blocked)}.")
    if retrying:
        parts.append(f"Blocked on a try, with the next try left for the next run: {', '.join(retrying)}.")
    if not_written:
        parts.append(f"Couldn't tailor {', '.join(not_written)}, since Claude failed.")
    if edited:
        parts.append(f"Left to you, since you edited {'it' if len(edited) == 1 else 'them'} by hand and a rewrite would "
                     f"write over your edit: {', '.join(edited)}.")
    if rewriting:
        parts.append(left_to_rewrites(rewriting))
    if unchecked:
        parts.append(left_unchecked(unchecked))
    if not (unchecked or ready or blocked or retrying or not_written or held or held_back or edited or not_tried or rewriting or not_reached):
        parts.append("Nothing was waiting to be tailored.")
    if not ready:
        parts.append(send)  # Still the morning's first thing to do, though this run wrote none of them.
    if failing:
        parts.append(f"{_count(len(failing), 'source is', 'sources are')} failing: {', '.join(failing)}.")
    if errors:
        parts.append(first_failure(errors))
    return " ".join(part for part in parts if part)


def left_to_rewrites(names: list[str]) -> str:
    """What a run says of the drafts it left alone since a rewrite or a check you started had them (#616)."""
    return f"Left alone while you rewrite or check {'it' if len(names) == 1 else 'them'}: {', '.join(names)}."


def left_unchecked(names: list[str]) -> str:
    """What a run says of the blocked drafts it left alone since the updated fact check hasn't read them yet (#895)."""
    return f"Left alone until the updated fact check has read {'it' if len(names) == 1 else 'them'} again: {', '.join(names)}."


def headline(judged: int, ready: int, blocked: int, not_written: int, why: str = "", rewriting: int = 0) -> str:
    """The field report's result in a few words, for the dashboard to say when the run ends (#576): "judged 6 postings,
    3 drafts ready, 1 blocked by the assay". `why` is what stopped it before it was done, said first, as the report does, and `rewriting` how many it left to rewrites you started. Each part only when it's there."""
    parts = [f"judged {_count(judged, 'posting')}"] if judged else []
    drafts = [f"{_count(ready, 'draft')} ready"] if ready else []
    if blocked:
        drafts.append(f"{blocked} blocked by the assay" if drafts else f"{_count(blocked, 'draft')} blocked by the assay")
    if not_written:
        drafts.append(f"{not_written} not written, since Claude failed" if drafts
                      else f"{_count(not_written, 'draft')} not written, since Claude failed")
    if rewriting:
        drafts.append(f"{_count(rewriting, 'draft')} left to your rewrite{'' if rewriting == 1 else 's'}")
    parts += drafts or (["no drafts written"] if judged else [])
    if not parts:
        return why or "nothing new to judge or tailor"
    return f"{why}; {', '.join(parts)}" if why else ", ".join(parts)


def _run_time() -> str:
    """How long a whole run may take, in words."""
    hours, minutes = divmod(TIME_LIMIT_MINUTES, 60)
    return _count(TIME_LIMIT_MINUTES, "minute") if minutes else _count(hours, "hour")


def _named(job: Any) -> str:
    return f"{job['company']} ({job['title']})"


def _say_no_text(conn, yours: list[dict[str, Any]]) -> None:
    """Put on the timeline of each prospect with no text, once, that Claude can't judge it and what to do about it (#808)."""
    said = {row[0] for row in conn.execute("SELECT DISTINCT job_id FROM events WHERE kind = ?", (NO_TEXT,))}
    for job in yours:
        if job["judge_skip"] == "text" and job["id"] not in said:
            log_event(conn, job["id"], NO_TEXT, JUDGE_SAID["text"])
    conn.commit()


def _research_skills(conn, cfg: dict[str, Any], waiting: list[dict[str, Any]], claude: str, report) -> list[dict[str, Any]] | None:
    """Date the skills these postings ask years of that the table doesn't know, and queue again with what was learned.
    Returns None when there was nothing to look up. A failed lookup costs only itself: the run goes on without it."""
    phrases = skillage.waiting_to_research(conn, waiting)
    if not phrases:
        return None
    report(f"Looking up how long {_count(len(phrases), 'skill')} in the new postings have existed")
    try:
        skillage.research(conn, cfg, phrases, claude)
    except ClaudeFailed as err:
        if whyfailed.stops(str(err), other_model=True):
            raise CantGoOn(str(err)) from err
        report(f"Couldn't look up the skills' ages: {err}")
        return None
    return queue(conn, cfg)["to_triage"]


def run(conn, cfg: dict[str, Any], report=lambda text: None, claude: str | None = None, stop: runstop.Asked = runstop.never) -> str:
    """Judge the new postings, tailor the best, and leave a briefing. Returns the briefing. `stop` says whether you've
    stopped it (#790), and is asked before each Claude call."""
    claude = claude or find_claude()
    if not claude:
        missing = _failed("Claude Code wasn't found on this PC.", "", worked=False)
        save_briefing(conn, str(missing), {}, None, failed=missing.problem)
        raise missing
    began = now()  # The field report ends with what the run's own calls used since (#555).
    deadline = time.monotonic() + TIME_LIMIT_MINUTES * 60
    budget = calllimit.Budget(conn, cfg, RUN_KINDS, stop)
    judged, unjudged, near = dict.fromkeys(FITS, 0), 0, 0
    # The Claude runs that failed, by what each said, and how many jobs Claude got through without failing.
    errors: list[str] = []
    not_judged, worked = 0, 0

    # Nothing past its deadline is worth a judgement or a draft. The sweep passes on these too; this catches a day's turn.
    passed = discover.settle_expired(conn, cfg=cfg)
    if passed:
        report(f"Passed on {_count(len(passed), 'posting')} whose deadline has gone by.")
    keepdraft.mend_all(conn)  # Before the queue reads where each draft stands.
    recheck.before_a_run(conn, cfg, report)
    found = queue(conn, cfg)
    waiting = found["to_triage"]
    _say_no_text(conn, found["yours"])
    tries = unclear_verdicts(conn)
    skipped = budget.skipped()
    if skipped:
        # The last 7 days already made as many calls as you allow in a week, so this run makes none (#562).
        text = calllimit.skipped_said(skipped, len(waiting), len(found["to_tailor"]), calllimit.until(conn, cfg))
        if found["unchecked"]:
            text += f" {left_unchecked([_named(get_job(conn, job_id)) for job_id in found['unchecked']])}"
        conn.execute("INSERT INTO briefings (ts, body) VALUES (?, ?)", (now(), text))
        conn.commit()
        return text
    # What no later call gets past either, such as a lost sign-in (#600) or a plan's limit (#781), so the run asks no more.
    halted: CantGoOn | None = None
    if skillage.enabled(cfg) and budget.allows():
        try:
            waiting = _research_skills(conn, cfg, waiting, claude, report) or waiting
        except CantGoOn as err:
            halted = err
    # Read once for the whole run: the answers don't change while it judges.
    history = outcomes.prompt_section(outcomes.history(conn, ROOT, date.today(), outcomes.settings(cfg)[1]))
    held_back = 0  # Postings your limit left for the next run, which aren't ones Claude couldn't judge.
    unasked = 0  # Postings after what halted it, which wait for the next run.
    moved = 0  # Postings you've passed or taken up yourself since.
    late, late_drafts = 0, 0  # Postings and drafts the run's time left for the next run, which aren't either (#780).
    for index, job in enumerate(waiting, start=1):
        if _moved(conn, job["id"], "new"):
            moved += 1
            continue
        if halted:
            unasked += 1
            continue
        if not _time_left(deadline):
            late += 1
            continue
        if not budget.allows():
            held_back += 1
            continue
        report(f"Judging posting {index} of {len(waiting)}: {job['company']}")
        try:
            fit = judge(conn, job["id"], claude, deadline, job, cfg, history)
        except CantGoOn as err:
            halted, fit, failed_on = err, None, 1
        except OutOfTime:
            if _moved(conn, job["id"], "new"):
                moved += 1
            else:
                late += 1
            continue
        except ClaudeFailed as err:
            _claude_failed(conn, job["id"], TRIAGE_FAILED, err, errors)
            fit, failed_on = None, 1
        else:
            worked += 1
            failed_on = 0
        if fit:
            judged[fit] += 1
            near += job["location_kind"] == "local"
        elif _moved(conn, job["id"], "new"):
            moved += 1
        else:
            unjudged += 1
            not_judged += failed_on

    # Asked again, since judging has just shortlisted more.
    found = queue(conn, cfg)
    drafts = found["to_tailor"]
    again = unclear_verdicts(conn)
    left = {job["id"] for job in found["yours"]}
    unclear = [_named(job) for job in waiting if again.get(job["id"], 0) > tries.get(job["id"], 0) and job["id"] not in left]
    ready: list[str] = []
    blocked: list[str] = []
    not_written: list[str] = []
    retrying: list[str] = []  # Blocked, with a try left for the next run.
    rewriting: list[str] = []  # Left alone, since a rewrite you started had them.
    unsure: list[str] = []
    written: set[int] = set()
    tried: list[int] = []  # Each job the report names as ready, blocked or not written.
    not_reached = 0
    stopped: ProfileChanged | UnreadableFile | None = None  # What drafts are judged by changed, or can't be read.
    waits = 0  # The drafts that left.
    for index, job in enumerate(drafts, start=1):
        if _moved(conn, job["id"], *TAILORING):
            continue
        if halted:
            waits += 1
            continue
        if not _time_left(deadline):
            late_drafts += 1
            continue
        if not budget.allows():
            not_reached += 1
            continue
        tried.append(job["id"])
        name = f"{job['company']} ({job['title']})"
        doing = f"Tailoring {index} of {len(drafts)}: {job['company']}"
        report(doing)
        cut, before = budget.cut, get_job(conn, job["id"])["check_result"]
        try:
            done = tailor(conn, cfg, job["id"], claude, deadline, lambda step, doing=doing: report(f"{doing}, {step}"), budget)
        except (ProfileChanged, UnreadableFile) as err:
            stopped = err
            if get_job(conn, job["id"])["status"] == "ready":  # Else changed after it passed, while its warnings were cleared.
                written.add(job["id"])
                ready.append(name)
            else:
                tried.pop()
            waits = sum(not _moved(conn, left_over["id"], *TAILORING) for left_over in drafts[index - 1:])
            break
        except OutOfTime:
            if _moved(conn, job["id"], *TAILORING):
                tried.pop()
                continue
            late_drafts += 1
            after = get_job(conn, job["id"])
            if after["check_result"] != before:  # Blocked on a try of this run's, which the next run tries again.
                worked += 1
                retrying.append(name)
            else:
                tried.pop()
            continue
        except drafthold.Held:
            rewriting.append(name)
            continue
        except CantGoOn as err:
            halted = err
            if get_job(conn, job["id"])["status"] != "ready":  # Else it halted after it passed, while its warnings were cleared.
                if _moved(conn, job["id"], *TAILORING):
                    tried.pop()
                else:
                    not_written.append(name)
                continue
            done = True
        except ClaudeFailed as err:
            _claude_failed(conn, job["id"], TAILOR_FAILED, err, errors)
            if _moved(conn, job["id"], *TAILORING):
                tried.pop()
            else:
                not_written.append(name)
            continue
        worked += 1
        if _moved(conn, job["id"], *TAILORING, *(("ready",) if done else ())):
            tried.pop()
        elif done:
            written.add(job["id"])
            ready.append(name)
            if checks.title_warnings(allowed.of_job(json.loads(get_job(conn, job["id"])["check_result"] or "{}"), job)):
                unsure.append(name)
        elif get_job(conn, job["id"])["status"] == "needs_fix":
            (retrying if budget.cut > cut else blocked).append(name)

    # Picked from every draft that can go, by the order To do lists them in, so a strong draft from yesterday still
    # leads a stretch written today, and the report and the list name the same one.
    # Never one whose closing date has gone by.
    can_go = [job for job in ready_to_send(conn, cfg) if not past(job)]
    first = (f"{can_go[0]['company']} ({can_go[0]['title']})", can_go[0]["fit_reason"] or "", can_go[0]["id"] not in written,
             worth_a_look(can_go[0])) if can_go else None
    # Some of the work, but not all of it: what Claude's failures cost opens the report, marked (#622).
    # One you stopped hadn't had its last try, so what Claude failed on until then is only what it cost.
    failing_all = bool(halted or (errors and not worked and not budget.by_you))
    lost = None if failing_all else _lost(len(not_written), len(ready) + len(blocked) + len(retrying) + len(not_written),
                                          not_judged, len(waiting) - held_back - unasked - moved, errors)
    edited = [f"{job['company']} ({job['title']})" for job in map(functools.partial(get_job, conn), found["edited"])]
    held = dealbreakers.held_said([{**dict(get_job(conn, job_id)), "dealbreakers": why} for job_id, why in found["why_held"].items()])
    text = briefing(judged, unjudged, ready, blocked, [row["company"] for row in found["failing"]], first,
                    not_judged, not_written, _unsaid(errors, lost), unsure, not_reached + budget.cut, edited, held_back + late + unasked, retrying,
                    len(drafts) if halted else 0, rewriting, held["line"] if held else "", unclear, [_named(job) for job in found["yours"]], near,
                    late_drafts + waits, [_named(get_job(conn, job_id)) for job_id in found["unchecked"]])
    if budget.why:
        # First, so the morning's report says at once that your limit, or you, and not a failure ended it (#562, #790).
        text = f"{budget.said(cfg, held_back, not_reached + budget.cut)} {text}"
    up = f"Stopped after {_run_time()}, the longest a run may take" if late or late_drafts else ""
    if up:
        text = f"{calllimit.stopped(up, late, late_drafts)} {text}"
    if halted and (unasked or waits):
        text = f"{calllimit.wait_said(unasked, waits)} {text}"
    if stopped:
        why = stopped.line if isinstance(stopped, ProfileChanged) else str(stopped)
        text = f"{calllimit.stopped(why.rstrip('.'), 0, waits)} {text}"
    from . import spend  # Here, since spend reads this module's limits.

    text = f"{text} {spend.run_said(conn, began)}"
    named = {job_id: get_job(conn, job_id)["status"] for job_id in tried}
    if can_go:
        named[can_go[0]["id"]] = "ready"
    said = headline(sum(judged.values()), len(ready), len(blocked) + len(retrying), len(not_written),
                    "stopped partway" if stopped else up or budget.why, len(rewriting))
    failed: RunFailed | None = None
    if failing_all:
        # Every Claude run failed, or no more could work, so the run failed too. It says why first, in a line, with the
        # step that fits, and all the above after it as the detail (#600).
        failed = _failed(str(halted or errors[0]), text, bool(worked))
        text = str(failed)
    if lost:
        lost["detail"] = text
        text = f"{lost['line']} {lost['next']}\n\n{text}"
    save_briefing(conn, text, named, can_go[0]["id"] if can_go else None, said, failed.problem if failed else None, lost, held)
    if stopped:
        raise stopped
    if failed:
        raise failed
    return text


def save_briefing(conn, text: str, named: dict[int, str], first: int | None, said: str = "",
                  failed: dict[str, Any] | None = None, lost: dict[str, str] | None = None,
                  held: dict[str, Any] | None = None) -> None:
    """Keep a field report with the jobs it names, each at the status it had, and the draft it says to send first, so
    the page can tell when it's out of date: a job it names has moved, or To do's Send first is another (#547). `said`
    is its result in a few words, from headline(), which the page says when the run ends (#576), and `failed` a failed
    run's cause, next step and detail apart, which the page leads with and folds (#600). `lost` is what
    Claude's failures cost a run that did the rest, in the same parts, which the page marks (#622). `held` is
    what your dealbreakers held back, whose jobs the page links (#606)."""
    kept = json.dumps({"first": first, "jobs": {str(job_id): status for job_id, status in named.items()},
                       **({"said": said} if said else {}), **({"failed": failed} if failed else {}), **({"lost": lost} if lost else {}), **({"held": held} if held else {})})
    conn.execute("INSERT INTO briefings (ts, body, named) VALUES (?, ?, ?)", (now(), text, kept))
    conn.commit()


BATCH_NAME = "The tailoring batch"
BATCH_LIMIT = 1000  # a batch takes everything that's waiting, not the daily share


def tailor_batch(conn, cfg: dict[str, Any], report=lambda text: None, claude: str | None = None, stop: runstop.Asked = runstop.never) -> str:
    """Write every draft in line under Being tailored, and say how it went.

    The Tailor these now button. It judges nothing and leaves no briefing: the drafts land as ready
    or needs_fix like any other, and the summary returned is what the dashboard shows beside the button.
    """
    claude = claude or find_claude()
    if not claude:
        raise _failed("Claude Code wasn't found on this PC.", "", worked=False, name=BATCH_NAME)
    began = now()
    deadline = time.monotonic() + TIME_LIMIT_MINUTES * 60
    budget = calllimit.Budget(conn, cfg, ("tailor",), stop)
    keepdraft.mend_all(conn)
    recheck.before_a_run(conn, cfg, report)
    found = queue(conn, cfg, limit=BATCH_LIMIT)
    drafts = found["to_tailor"]
    stuck, edited = len(found["stuck"]), len(found["edited"])
    skipped = f" {stuck} stuck draft{'s' if stuck != 1 else ''} left alone: open one to fix it now, or use Retry on the next run on it." if stuck else ""
    if edited:
        skipped += (f" {edited} blocked draft{'s' if edited != 1 else ''} you edited by hand left alone, so your edit isn't "
                    "written over: open one to finish it, or use Refresh resume on it.")
    if found["unchecked"]:
        skipped += f" {left_unchecked([_named(get_job(conn, job_id)) for job_id in found['unchecked']])}"
    if not drafts:
        return "Nothing is waiting to be tailored." + skipped
    ready, blocked, not_written, rewriting, left = [], [], [], [], 0
    retrying: list[str] = []  # Drafts stopped after a blocked try, which wait for the next run, so aren't tailored yet.
    held_back = 0  # Drafts your limit left for the next run.
    waits = 0  # Drafts after what halted the batch.
    moved = 0  # Jobs you've passed, sent or finished yourself since.
    errors: list[str] = []
    halted: CantGoOn | None = None
    stopped: ProfileChanged | UnreadableFile | None = None  # What drafts are judged by changed, or can't be read.
    for index, job in enumerate(drafts, start=1):
        if _moved(conn, job["id"], *TAILORING):
            moved += 1
            continue
        if halted or stopped:
            waits += 1
            continue
        if not budget.allows():
            held_back += 1
            continue
        if not _time_left(deadline):
            left += 1
            continue
        name = f"{job['company']} ({job['title']})"
        doing = f"Tailoring {index} of {len(drafts)}: {job['company']}"
        report(doing)
        cut = budget.cut
        try:
            done = tailor(conn, cfg, job["id"], claude, deadline, lambda step, doing=doing: report(f"{doing}, {step}"), budget)
        except (ProfileChanged, UnreadableFile) as err:
            stopped = err
            if get_job(conn, job["id"])["status"] == "ready":  # Else changed after it passed, while its warnings were cleared.
                ready.append(name)
            elif _moved(conn, job["id"], *TAILORING):
                moved += 1
            else:
                waits += 1
            continue
        except OutOfTime:
            if _moved(conn, job["id"], *TAILORING):
                moved += 1
            else:
                left += 1
            continue
        except drafthold.Held:
            rewriting.append(name)
            continue
        except CantGoOn as err:
            halted = err
            if get_job(conn, job["id"])["status"] != "ready":  # Else it halted after it passed, while its warnings were cleared.
                if _moved(conn, job["id"], *TAILORING):
                    moved += 1
                else:
                    not_written.append(name)
                continue
            done = True
        except ClaudeFailed as err:
            _claude_failed(conn, job["id"], TAILOR_FAILED, err, errors)
            if _moved(conn, job["id"], *TAILORING):
                moved += 1
            else:
                not_written.append(name)
            continue
        if _moved(conn, job["id"], *TAILORING, *(("ready",) if done else ())):
            moved += 1
        elif done:
            ready.append(name)
        elif get_job(conn, job["id"])["status"] == "needs_fix":
            if budget.cut > cut:
                retrying.append(name)
            else:
                blocked.append(name)
    # Only drafts Claude wrote count as tailored. "0 ready" is said only when there's nothing else to say.
    parts = [f"{len(ready)} ready"] if ready or not (blocked or retrying or not_written or left or held_back or rewriting) else []
    if blocked:
        parts.append(f"{len(blocked)} blocked by the assay ({', '.join(blocked)})")
    if retrying:
        parts.append(f"{len(retrying)} blocked on a try, with the next try left for the next run ({', '.join(retrying)})")
    if not_written:
        parts.append(f"{len(not_written)} not written since Claude failed ({', '.join(not_written)})")
    if left:
        parts.append(f"{left} not reached before the time limit")
    if waits:
        parts.append(f"{waits} {'waits' if waits == 1 else 'wait'} for the next run")
    from . import spend  # Here, since spend reads this module's limits.

    cut_short = f"{budget.said(cfg, 0, held_back + len(retrying))} " if budget.why else ""
    waiting = len(drafts) - moved
    asked = waiting - left - held_back - waits - len(rewriting)
    tailored = asked - len(not_written) - len(retrying)
    if rewriting:
        skipped = f" {left_to_rewrites(rewriting)}{skipped}"
    failing_all = bool(halted or (not_written and len(not_written) == asked and not budget.by_you))
    lost = None if failing_all else _lost(len(not_written), asked, 0, 0, errors)
    errors_said = first_failure(_unsaid(errors, lost))
    tally = f"Tailored {tailored} of {_count(waiting, 'waiting draft')}{': ' if parts else ''}{', '.join(parts)}." if waiting else "Nothing is waiting to be tailored."
    said = ((f"{lost['line']} {lost['next']} " if lost else "") + cut_short + tally + (f" {errors_said}" if errors_said else "") + skipped
            + f" {spend.run_said(conn, began, ('tailor',))}")
    if stopped:
        # Still the change's own error, which the dashboard offers a way past, with what was done before it.
        stopped.args = (f"{stopped} {said}",)
        raise stopped
    if failing_all:
        # Claude failed on every draft it was asked for, or no more could work, so the batch failed too.
        raise _failed(str(halted or errors[0]), said, bool(tailored), BATCH_NAME)
    return said
