"""A draft as it was before Claude writes it, kept on disk until the run has decided what stays (#779), and what a pass to
clear warnings may change (#862).

The daily run, a rewrite and a generic resume each write inside `writing()`. It copies the text first, into KEPT in the
draft's own folder, with a record of whose it is. Whatever ends the block without a decision, a stop or an error, puts
the text back at once. A run that's killed can't, so its record stays, and the next thing to claim the draft
(drafthold.holding) or open it (`mend`) puts the text back then, with a line on its timeline.

Nothing here writes over something newer: not a job you've sent, a draft you've saved in the editor since, a draft that
has passed as it stands, or a file changed after the run could have written it. What is replaced goes to SET_ASIDE.
Only the text is kept. Documents a stop caught half moved show as changed since checked, and Check again builds them.

Everything it leaves in a draft's folder is in a folder of its own, under a `.previous.` name, which no check, fill
sheet, sent copy or backup reads.
"""
import contextlib
import json
import os
import sqlite3
import sys
import uuid
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from assay import seal

from . import checks, claude_code, drafthold, handedit, launch, pipeline, store, util
from .claude_code import ClaudeFailed

KEPT = ".kept"
RECORD = "kept.previous.json"
SET_ASIDE = "set-aside"
TEXT = ("resume.md", "cover-letter.md", "notes.md")
# The copy the draft editor and a rewrite keep of each file from before a change, to compare.
PREVIOUS_OF = {"resume.md": "resume.previous.md", "cover-letter.md": "cover-letter.previous.md"}
# A file changed later than this after the last call began isn't Claude's, whose call is cut off sooner: it's yours.
CALL_ENDS = timedelta(minutes=claude_code.ASK_MINUTES + 1)
Said = tuple[tuple[str, str], ...]


def _bytes(path: Path) -> bytes | None:
    return path.read_bytes() if path.exists() else None


def _digest(data: bytes | None) -> str | None:
    return None if data is None else seal.digest(data)


def _copy(folder: Path, digest: str) -> Path:
    return folder / KEPT / f"{digest[:24]}.previous.md"


def _read(folder: Path) -> dict[str, Any] | None:
    try:
        found = json.loads((folder / KEPT / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) and isinstance(found.get("files"), dict) else None


def _write(folder: Path, record: dict[str, Any]) -> None:
    util.write_atomic(folder / KEPT / RECORD, json.dumps(record, indent=1))


def _settle(folder: Path) -> None:
    """The run has decided, so its copy goes. The record goes first: without one, a copy is nothing to put back. One that
    can't be taken out, as while a scanner reads it on Windows, is emptied, which says the same."""
    place = folder / KEPT
    if not place.is_dir():
        return
    try:
        (place / RECORD).unlink(missing_ok=True)
    except OSError:
        with contextlib.suppress(OSError):
            (place / RECORD).write_text("null", encoding="utf-8")
    with contextlib.suppress(OSError):
        for path in place.iterdir():
            path.unlink(missing_ok=True)
        place.rmdir()


def writes(folder: Path, found: dict[str, str] | None = None) -> None:
    """Note what a run is about to write, or with nothing given, what its Claude has just written, so a file that's
    neither that nor the copy is known to be yours."""
    record = _read(folder)
    if record:
        now = ({name: _digest(text.encode("utf-8")) for name, text in found.items()} if found is not None
               else {name: _digest(_bytes(folder / name)) for name in record["names"]})
        wrote = record["wrote"] or {}
        _write(folder, {**record, "wrote": {**wrote, **{name: [*wrote.get(name, []), digest] for name, digest in now.items()}}})


def new_posting(conn, folder: Path, job) -> None:
    """Save the posting as it is now, for the whole draft about to be written from it (#764). The draft is held to what posting.md
    said too, until one passes (checks.POSTING_BEFORE), and the file itself is set aside, since it may hold a line you wrote."""
    path = folder / checks.POSTING_FILE
    data, saved = _bytes(path), checks.saved_posting(folder)
    if data and saved.split() != (job["description"] or "").split():
        before = checks.posting_before(folder)
        if saved and saved not in before:
            util.write_atomic(folder / checks.POSTING_BEFORE, f"{before}\n\n{saved}\n".lstrip())
        if _aside(folder, path.name, data):
            store.log_event(conn, job["id"], "posting_changed", "The draft is written from the posting as it is now. The copy of the posting in "
                                                                f"the job's folder, posting.md, said something else, so it's in {SET_ASIDE}/ there.")
            conn.commit()
    pipeline.write_posting(folder, job)


def tried(folder: Path, report: dict[str, Any]) -> None:
    """Note the check of a run's latest try, whose block is kept off a ready draft while the run goes on
    (pipeline.finish_job's `undecided`), for a run that's killed and leaves that try in place."""
    record = _read(folder)
    if record:
        _write(folder, {**record, "blocked": None if report["ok"] else report})


def stands(conn, job_id: int, folder: Path, report: dict[str, Any] | None) -> None:
    """A run on a ready draft is over and the text it leaves is a try the check blocked, as when you changed it since, so
    the block goes on record after all: the pass was the earlier draft's."""
    if report and not report["ok"] and store.get_job(conn, job_id)["status"] == "ready":
        pipeline._keep_verdict(conn, job_id, folder, report, count_try=False)


class CantKeep(ClaudeFailed):
    """The draft couldn't be copied first, so Claude wasn't asked to write it."""


def stopped_clearing(what: str) -> tuple[str, str]:
    """The timeline's line for a pass to clear warnings that stopped part way, `what` being the draft or the rewrite."""
    return "polished", f"The run stopped during a pass to clear the assay's warnings, so the {what} {store.PUT_BACK}."


class Kept:
    """The files a run may change, as they were before it: the text, on disk too, and the documents built from it."""

    def __init__(self, folder: Path, names: tuple[str, ...], documents: tuple[str, ...], files: list[Path],
                 was: dict[Path, bytes], key: str) -> None:
        self.folder, self.names, self.documents, self.files, self.was = folder, names, documents, files, was
        self.key = key  # The record's own, which says whether the one on disk is still this one's.
        self.refused: list[str] = []

    def put_back(self) -> list[str]:
        """Everything as it was, as pipeline.put_back() has it. Returns the names of the files that couldn't be."""
        refused = pipeline.put_back(self.files, self.was, self.documents)
        self.refused = [name for name in refused if name in self.names]
        return refused

    def left(self) -> list[str]:
        """The text files that aren't as they were."""
        return [name for name in self.names if pipeline.differs(self.folder / name, self.was.get(self.folder / name))]

    def only(self, asked: Iterable[str]) -> list[str]:
        """Hold a pass to clear warnings to the files its warnings named (#862): any other it changed or added goes back
        as it was. Returns those. Raises ClaudeFailed when one can't, so the whole pass is thrown away."""
        others = [name for name in self.left() if name not in set(asked)]
        for name in others:
            path = self.folder / name
            try:
                pipeline._restore(path, self.was.get(path))
            except OSError as err:
                raise ClaudeFailed(f"{name} changed when nothing asked for it, and couldn't be put back: {err}") from err
        return others

    def cleared(self, said_first: str, others: list[str], copies: bool) -> str:
        """`said_first`, then what a pass that was kept changed, for the timeline: how many lines in each file, and which went back. With
        `copies`, each changed file's earlier version is kept where the draft editor keeps its own, to compare."""
        said, where = [], []
        for name in self.left():
            path = self.folder / name
            before = self.was.get(path)
            count = lines_changed(before, _bytes(path))
            said.append(f"{util.plural(count, 'line')} in {name}")
            if copies and before is not None and name in PREVIOUS_OF:
                with contextlib.suppress(OSError):
                    util.write_bytes_atomic(self.folder / PREVIOUS_OF[name], before)
                    where.append(PREVIOUS_OF[name])
        text = f" It changed {' and '.join(said)}." if said else ""
        if where:
            text += f" The version before is in {' and '.join(where)}."
        if others:
            text += f" It also changed {' and '.join(others)}, which no warning named, so {'that' if len(others) == 1 else 'those'} went back as before."
        return f"{said_first.rstrip('. ')}.{text}" if text else said_first


def lines_changed(before: bytes | None, after: bytes | None) -> int:
    """How many lines differ between two versions of a file: one reworded counts once, as does one added or taken out."""
    old, new = ((data or b"").decode("utf-8", errors="replace").splitlines() for data in (before, after))
    return sum(max(end_a - a, end_b - b) for tag, a, end_a, b, end_b in
               SequenceMatcher(None, old, new, autojunk=False).get_opcodes() if tag != "equal")


def asked_of(report: dict[str, Any], asks: list[str]) -> set[str]:
    """The files these requests to clear warnings name: the document the check found each in, or by its label for a
    verdict from before it said, or for the resume's share of the posting's terms. One that names neither may be either's."""
    documents = report.get("documents") if isinstance(report.get("documents"), dict) else {}
    named: set[str] = set()
    for ask in asks:
        theirs = {name for name in checks.DRAFT_LABELS if ask in ((documents or {}).get(name) or {}).get("warnings", [])}
        theirs = theirs or {name for name, label in checks.DRAFT_LABELS.items() if ask.startswith((f"{label} ", f"The {label.lower()} "))}
        named |= theirs or set(checks.DRAFT_LABELS)
    return named


def _of_job(conn, job_id: int) -> Callable[[], str]:
    """What gives a job's verdict, as its row has it now."""
    return lambda: store.get_job(conn, job_id)["check_result"] or ""


def _keep(conn, folder: Path, names: tuple[str, ...], verdict: str, job_id: int | None, settles: bool, tools: bool, documents: tuple[str, ...],
          said: Said, ended: Said) -> Kept:
    files, was = pipeline.keep_draft(folder, names) if documents else ([folder / name for name in names], {})
    was = was or {path: data for path in files if (data := _bytes(path)) is not None}
    digests = {path.name: seal.digest(data) for path, data in was.items() if path.name in names}
    for path, data in was.items():
        if path.name in names:
            util.write_bytes_atomic(_copy(folder, digests[path.name]), data)
    job = store.get_job(conn, job_id) if job_id is not None else None
    pid, key = os.getpid(), uuid.uuid4().hex
    _write(folder, {
        "key": key, "pid": pid, "pid_started": launch.process_started(pid), "since": store.now(), "claude": None,
        "names": list(names), "files": digests,
        # What the run knows it wrote. None while Claude, with tools of its own, may have written anything.
        "wrote": None if tools else {}, "until": (datetime.now(UTC) + CALL_ENDS).isoformat(),
        "verdict": verdict, "settles": settles, "judged_by": {key: job[key] for key in pipeline.JUDGED_BY} if job else {},
        "event": conn.execute("SELECT MAX(id) FROM events").fetchone()[0] or 0 if job else 0,
        "said": said, "ended": ended, "mending": []})
    # Written only now: until the new record stands, the one from an earlier step still has its copies.
    keep = {_copy(folder, digest).name for digest in digests.values()} | {RECORD}
    with contextlib.suppress(OSError):
        for path in (folder / KEPT).iterdir():
            if path.name not in keep:
                path.unlink(missing_ok=True)
    return Kept(folder, names, documents, files, was, key)


@contextmanager
def writing(conn, folder: Path, names: Iterable[str], *, job_id: int | None = None, verdict: Callable[[], str] | None = None,
            settles: bool = False, tools: bool = True, documents: tuple[str, ...] = (), said: Said = (), ended: Said = ()) -> Iterator[Kept]:
    """Keep the draft's text on disk while the block has Claude write it. The caller holds the draft.

    A block that ends, or raises ClaudeFailed, has decided what stays. Anything else, such as a signal, hasn't, so the
    draft goes back as it was. `names` are the files the run may change, and `documents` the names its builds take, which
    go back with them while the run is there to do it. `verdict` gives a generic resume's verdict, where a job's is on
    its row, and a later one is told by it: with `settles`, one means the run judged what it wrote and that stays, as for a try at a blocked draft.
    `tools` is whether Claude writes the files itself. `said` are the timeline's lines, each a kind and its words, for a
    draft that went back, and `ended` those for a run that stopped, whether or not it had changed anything.

    Raises CantKeep, having written nothing of the draft, when it can't be kept."""
    verdict = verdict or (_of_job(conn, job_id) if job_id is not None else lambda: "")
    try:
        kept = _keep(conn, folder, tuple(names), verdict(), job_id, settles, tools, documents, said, ended)
    except OSError as err:
        raise CantKeep(f"The draft on file couldn't be copied first, so Claude wasn't asked to write it: {err}") from err

    def started(pid: int) -> None:
        record = _read(folder)
        if record:
            _write(folder, {**record, "claude": {"pid": pid, "pid_started": launch.process_started(pid), "since": store.now()},
                            "until": (datetime.now(UTC) + CALL_ENDS).isoformat()})
    claude_code.on_start.append(started)
    try:
        yield kept
    except ClaudeFailed:
        if not kept.refused and not (settles and verdict() == (_read(folder) or {}).get("verdict") and kept.left()):
            _settle(folder)
        raise
    except BaseException:
        with contextlib.suppress(Exception):
            if conn is not None:
                conn.rollback()
            _mend(conn, folder, job_id, verdict, kept)
        raise
    else:
        if not kept.refused:
            _settle(folder)
    finally:
        claude_code.on_start.remove(started)


def _settled(record: dict[str, Any], verdict: str) -> bool:
    """Whether this verdict is the run's own, on what it wrote, which settles a run that settles by one: another than the
    draft had, and made since the copy was. An older one, or one that doesn't say when, came with a copy of the database
    that was put back. Every time is store.now()'s, in UTC to the second, so as text they sort by when they were."""
    if not record["settles"] or verdict == record["verdict"]:
        return False
    found = json.loads(verdict or "{}")
    return (found.get("checked_at") or found.get("at") or "") >= record["since"]  # A job's, or a generic resume's.


def waiting(job) -> bool:
    """Whether a run that stopped left this draft's text as neither the earlier draft nor one it finished."""
    folder = store.ROOT / job["app_folder"] if job["app_folder"] else None
    record = _read(folder) if folder else None
    if folder is None or not record or job["applied_at"]:
        return False
    if _settled(record, job["check_result"] or ""):
        return False
    return any(pipeline.differs(folder / name, None) if record["files"].get(name) is None
               else seal.file_digest(folder / name) != record["files"][name] for name in record["names"])


def standing(job) -> dict[str, bytes | None]:
    """The text a ready draft's pass is of, by file and None for one it hasn't, while a run on it has a try or a pass to
    clear warnings on disk in its place. Empty when the folder's own files are the ones to show."""
    if job["status"] != "ready" or job["applied_at"] or not job["app_folder"]:
        return {}
    folder = store.ROOT / job["app_folder"]
    record = _read(folder)
    if not record or (job["check_result"] or "") != record["verdict"]:
        return {}
    digests = {name: record["files"].get(name) for name in record["names"]}
    try:
        return {name: _copy(folder, digest).read_bytes() if digest else None for name, digest in digests.items()}
    except OSError:
        return {}  # The run has just decided, so its copies went and what's in the folder stands.


def _left_in(conn, job_id: int) -> Path | None:
    """The folder of an unsent draft with a run's record still in it, or None."""
    row = conn.execute("SELECT app_folder, applied_at FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if not row or not row["app_folder"] or row["applied_at"]:
        return None
    folder = store.ROOT / row["app_folder"]
    return folder if _read(folder) else None


def claimed(conn, job_id: int) -> None:
    """Called by drafthold as each claim on a draft is made, before anything reads it: whatever had it is over, so what
    it left undecided goes back first. Raises drafthold.Held when it can't yet."""
    folder = _left_in(conn, job_id)
    if folder is None:
        return
    try:
        _mend(conn, folder, job_id, _of_job(conn, job_id))
    except OSError as err:
        raise drafthold.Held("A run that stopped left this draft half written, and the earlier one couldn't be put back. "
                             "Close any program that has it open, then try again.") from err


def mend(conn, job_id: int) -> bool:
    """Put back what a run that was killed left of this draft, as its panel opens. Nothing for one that's being written,
    and what can't be done now is done the next time. Returns whether nothing is left to put back."""
    if _left_in(conn, job_id) is None:
        return True
    if drafthold.holder(conn, job_id):
        return False
    # The claim is what puts it back.
    with contextlib.suppress(drafthold.Held, sqlite3.OperationalError), drafthold.holding(conn, job_id, drafthold.CHECK):
        pass
    return _left_in(conn, job_id) is None


def mend_all(conn) -> None:
    """mend() for every unsent draft, before a list says where each stands (#898): a run killed while it cleared warnings may
    have left the draft that passed reading as blocked. It looks for one file for each, and one that can't be put back now,
    or whose database is busy, waits for the next time."""
    marks = ", ".join("?" * len(store.ACTIVE))
    for job_id, folder in conn.execute(f"SELECT id, app_folder FROM jobs WHERE applied_at IS NULL AND app_folder != '' AND status IN ({marks})",
                                       tuple(store.ACTIVE)).fetchall():
        if (store.ROOT / folder / KEPT / RECORD).is_file():
            try:
                mend(conn, job_id)
            except Exception as err:  # One record that can't be read mustn't stop the day's run, today or tomorrow.
                conn.rollback()
                print(f"What a stopped run left of the draft in {folder} couldn't be settled: {type(err).__name__}: {err}", file=sys.stderr)


def mend_generic(folder: Path, verdict: str) -> None:
    """mend() for a generic resume, which has no job: its run is told by its process."""
    record = _read(folder)
    if record and not drafthold._going(record):
        with contextlib.suppress(OSError):
            _mend(None, folder, None, lambda: verdict)


def _yours(folder: Path, record: dict[str, Any], names: list[str]) -> bool:
    """Whether one of these files was changed since the run could have written it, as in a text editor. The run's own
    writes are known, but for those of a Claude with tools that was still going: those are told by when they were made."""
    for name in names:
        data = _bytes(folder / name)
        if record["wrote"] is not None:
            if _digest(data) not in record["wrote"].get(name, []):
                return True
        elif data is not None and datetime.fromtimestamp((folder / name).stat().st_mtime, UTC) > datetime.fromisoformat(record["until"]):
            return True
    return False


def _aside(folder: Path, name: str, data: bytes) -> bool:
    """Keep a copy of a file about to be written over. Whether it wasn't there already."""
    place, stem = folder / SET_ASIDE, Path(name).stem
    target, number = place / f"{stem}.previous.md", 2
    while target.exists():
        if target.read_bytes() == data:
            return False
        target, number = place / f"{stem} ({number}).previous.md", number + 1
    util.write_bytes_atomic(target, data)
    return True


def _passes_now(folder: Path, verdict: str) -> bool:
    result = json.loads(verdict or "{}")
    return bool(result.get("ok") and result.get("checked")) and not checks.changed_since(folder, result["checked"])


def _mend(conn, folder: Path, job_id: int | None, verdict: Callable[[], str], kept: Kept | None = None) -> None:
    """Put back the text a run left undecided, with its verdict, and say so. Safe to stop anywhere and do again. Raises
    OSError when a file can't be put back, with the record left for the next time."""
    record = _read(folder)
    if not record:
        return
    job = store.get_job(conn, job_id) if job_id is not None else None
    if job and job["applied_at"]:
        return  # The folder is the record of what was sent.
    claude = record.get("claude")
    # Killed outright, a run leaves its Claude going on alone, still writing.
    if kept is None and claude and claude.get("pid_started") and not claude_code.end_left(claude["pid"], claude["pid_started"]):
        raise OSError("Claude is still going")
    now = verdict()
    judged = now != record["verdict"]
    edited = job and conn.execute("SELECT 1 FROM events WHERE job_id = ? AND kind = ? AND id > ?",
                                  (job_id, handedit.EDITED, record["event"])).fetchone()
    if edited or (judged and (_settled(record, now) or _passes_now(folder, now))):
        _settle(folder)
        return
    differ = [name for name in record["names"] if _digest(_bytes(folder / name)) != record["files"].get(name)]
    copies = {name: _bytes(_copy(folder, digest)) for name in differ if (digest := record["files"].get(name))}
    whole = all(_digest(data) == record["files"][name] for name, data in copies.items())
    said, ended = ([tuple(line) for line in record[key]] for key in ("said", "ended"))
    kind = (ended or said or [("tailor_failed", "")])[0][0]
    if differ and _yours(folder, record, differ):
        for name, data in copies.items():
            if data is not None:
                _aside(folder, name, data)
        it = "it" if len(differ) == 1 else "them"
        there = f" The earlier version is in {SET_ASIDE}/ in its folder." if copies else ""
        # Told by the clock, which goes on while the computer sleeps, so it can be the run's own after all (#898).
        unsure = (f" If you didn't change {it}, the run did, as it can once the computer has slept, and may have left {it} half "
                  "written.") if record["wrote"] is None else ""
        if job:  # As a save on the dashboard is kept, so the run that comes next leaves it to you too.
            handedit.remember(conn, job, [name for name in differ if (folder / name).is_file()])
            stands(conn, job["id"], folder, record.get("blocked"))
        _log(conn, job_id, [(kind, f"{' and '.join(differ)} changed after a run on this draft stopped, so your version stays.{unsure}{there}")])
        _settle(folder)
        return
    if not whole:
        if job:
            stands(conn, job["id"], folder, record.get("blocked"))
        _log(conn, job_id, [(kind, "The run stopped while it was writing this draft, and the copy kept from before it can't be read, "
                                   "so look the draft over.")])
        _settle(folder)
        return
    if differ:
        record = {**record, "mending": sorted({*record["mending"], *differ})}
        _write(folder, record)  # So one stopped here still says what went back.
    for name in differ:
        data = _bytes(folder / name)
        if data is not None:
            _aside(folder, name, data)
        pipeline._restore(folder / name, copies.get(name))
    # The record on disk may be of a pass inside this block, stopped as it began: what stands then is what it copied, not this.
    if kept is not None and kept.key == record.get("key"):
        kept.put_back()
    if judged and job:
        _verdict_back(conn, job, folder, record)
    lines = [*(said if record["mending"] else []), *ended]
    if lines and any((folder / SET_ASIDE / f"{Path(name).stem}.previous.md").exists() for name in record["mending"]):
        lines[0] = (lines[0][0], f"{lines[0][1]} What the run had written is in {SET_ASIDE}/ in its folder.")
    _log(conn, job_id, lines)
    _settle(folder)


def _verdict_back(conn, job, folder: Path, record: dict[str, Any]) -> None:
    """The verdict the text that's back was given, in place of one on text that's gone. It vouches only for the files it
    hashed, so documents built since show as changed since checked."""
    report = json.loads(record["verdict"] or "{}")
    if not report:
        return
    if any(job[key] != was for key, was in record["judged_by"].items()):
        report = {key: value for key, value in report.items() if key not in ("checked", "checked_sources")}
    pipeline._keep_verdict(conn, job["id"], folder, report, count_try=False)


def _log(conn, job_id: int | None, lines: Iterable[tuple[str, ...]]) -> None:
    if conn is None or job_id is None:
        return
    for kind, detail in lines:
        store.log_event(conn, job_id, kind, detail)
    conn.commit()
