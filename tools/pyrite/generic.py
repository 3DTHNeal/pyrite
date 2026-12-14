"""Generic resumes: one written for no posting, as when a recruiter asks for a resume without a requisition.

It can lean towards a strength the candidate's own record holds: a section of facts in profile/facts.md, or a track
under Emphasis by track in profile/run-notes.md. Never free text, so a lean can't ask for what the record doesn't say.
Claude writes it the way it writes a tailored draft, able to change only this resume's own files, and the same assay
decides whether it's fit to build. Pyrite writes and checks it; what's done with it is the candidate's call.

Each one gets its own folder under applications/generic/, with a generic.json that this code writes, never Claude:
the lean it took and the assay's last verdict on it.
"""
import json
import re
import subprocess
import time
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from assay import seal

from . import checks, claude_code, confirm, factsdoc, pipeline, store
from .claude_code import ClaudeFailed, find_claude
from .daily import ATTEMPTS, LOOSENING, NotSignedIn, ProfileChanged
from .sections.roles import emphasis_tracks

FOLDER = "applications/generic"
RECORD = "generic.json"
KIND = "generic"  # as claude_runs records it
DRAFTS = ("resume.md", "notes.md")
INSTRUCTIONS = Path(__file__).parent / "generic.md"
# Three tries at most, each one Claude run, with room for the builds between them.
TIME_LIMIT_MINUTES = 60
COMMENTS = re.compile(r"<!--.*?-->", re.DOTALL)
UNKNOWN = "`pyrite generic --list` names the ones there are."
BUILT = (".pdf", ".docx")


def _read(rel: str) -> str:
    path = store.ROOT / rel
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _key(prefix: str, label: str, taken: set[str]) -> str:
    base = f"{prefix}:{pipeline.slug(label) or 'section'}"
    key, n = base, 2
    while key in taken:
        key, n = f"{base}-{n}", n + 1
    taken.add(key)
    return key


def leanings() -> list[dict[str, Any]]:
    """What a generic resume can lean towards, from the candidate's own record, in the order it's written there: each
    section of facts that holds a fact, then each track under Emphasis by track. Each has a key, which stays the same
    while its heading or track name does, its label, where it came from, and its lines: the section's facts, without
    their ids, or the track's guidance."""
    found: list[dict[str, Any]] = []
    taken: set[str] = set()
    doc = factsdoc.Doc(COMMENTS.sub("", _read("profile/facts.md")))
    for section in doc.sections():
        if section.kind != "facts":
            continue  # Contact, Timeline, Confirmed lines and the sections that approve nothing are never a strength.
        lines = [factsdoc.split_id(item.text)[0].strip() for item in doc.items(section)]
        lines = [line for line in lines if line]
        if lines:
            found.append({"key": _key("facts", section.title, taken), "label": section.title.strip(), "source": "facts",
                          "lines": lines})
    for name, text in emphasis_tracks(COMMENTS.sub("", _read("profile/run-notes.md"))):
        found.append({"key": _key("track", name, taken), "label": name, "source": "run-notes", "lines": [text] if text else []})
    return found


def leaning(key: Any) -> dict[str, Any] | None:
    """The lean with this key, or None for no lean at all. Raises ValueError for anything else."""
    if key is None or key == "":
        return None
    if not isinstance(key, str):
        raise ValueError(f"A lean is named by its key. {UNKNOWN}")
    for lean in leanings():
        if lean["key"] == key:
            return lean
    raise ValueError(f"There's no lean “{key[:80]}” in your fact bank or run notes. {UNKNOWN}")


def new_folder(key: str | None) -> str:
    """A new folder for one generic resume, with its record, as a path in the workspace. Raises ValueError for a lean
    that isn't there, before anything is made."""
    lean = leaning(key)
    base = f"{date.today().isoformat()}-{pipeline.slug(lean['label']) if lean else 'general'}"
    parent = store.ROOT / FOLDER
    folder, n = parent / base, 2
    while folder.exists():
        folder, n = parent / f"{base}-{n}", n + 1
    folder.mkdir(parents=True)
    _write_record(folder, {"lean": lean["key"] if lean else None, "label": lean["label"] if lean else None,
                           # To the microsecond, so two made in the same second still list in the order they were made.
                           "created": datetime.now(UTC).isoformat()})
    return folder.relative_to(store.ROOT).as_posix()


def _write_record(folder: Path, record: dict[str, Any]) -> None:
    (folder / RECORD).write_text(json.dumps(record, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def _record(folder: Path) -> dict[str, Any] | None:
    try:
        found = json.loads((folder / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) else None


def record_check(rel: str, report: dict[str, Any], pitch: str = "") -> None:
    """Keep the assay's verdict in the folder's record, with the hashes of what it read, so a later change shows."""
    folder = store.ROOT / rel
    record = _record(folder) or {}
    record["check"] = {key: report.get(key) for key in ("ok", "errors", "warnings", "checked")}
    record["check"]["at"] = store.now()
    if pitch:
        record["pitch"] = pitch[:600]
    _write_record(folder, record)


def files(rel: str) -> list[str]:
    """The only files a run may change."""
    return [f"{rel}/{name}" for name in DRAFTS]


def _lean_text(lean: dict[str, Any] | None) -> str:
    if not lean:
        return ("No lean: a balanced resume of the candidate's strongest, most recent work, led by what the record says "
                "most often and most concretely.")
    where = ("the section of `profile/facts.md` it comes from" if lean["source"] == "facts"
             else "what `profile/run-notes.md` says to lead with for this track")
    lines = "\n".join(f"- {line}" for line in lean["lines"])
    return (f"Lean towards: {lean['label']}\n\nLead the headline, the summary, the skills and the order of bullets with "
            f"this strength, still only from the facts. Here is {where}:\n\n{lines}\n\nKeep the rest of the record, "
            "shorter, so the resume still reads as the whole candidate.")


def prompt(rel: str, lean: dict[str, Any] | None, feedback: str = "") -> str:
    names = " and ".join(f"`{path}`" for path in files(rel))
    text = INSTRUCTIONS.read_text(encoding="utf-8").replace("{files}", names).replace("{folder}", rel)
    text = text.replace("{lean}", _lean_text(lean))  # Last, so nothing in the candidate's own words is filled in.
    text += claude_code.files_section(store.ROOT, rel, DRAFTS)
    today = date.today()
    text += f"\nToday is {today:%B} {today.day}, {today.year}.\n"
    if feedback:
        text += f"\nThe fact checker blocked your last draft. Fix the draft:\n{claude_code.quoted(feedback)}\n"
    return text


def _ask(conn, cmd: list[str], text: str, deadline: float) -> str:
    seconds = min(claude_code.ASK_MINUTES * 60, deadline - time.monotonic())
    try:
        return claude_code.ask(conn, None, KIND, cmd, text, store.ROOT, seconds, claude_code.ASK_MINUTES)
    except ClaudeFailed as err:
        if "auth login" in str(err):
            raise NotSignedIn(str(err)) from err
        raise


def _keep(paths: list[Path]) -> dict[Path, bytes]:
    return {path: path.read_bytes() for path in paths if path.exists()}


def _put_back(paths: list[Path], kept: dict[Path, bytes]) -> None:
    for path in paths:
        if path in kept:
            path.write_bytes(kept[path])
        elif path.exists():
            path.unlink()


def _text(data: bytes | None) -> str:
    return (data or b"").decode("utf-8", errors="replace")


def _profile_unchanged(before: dict[str, bytes], paths: list[Path], kept: dict[Path, bytes]) -> None:
    """Raise ProfileChanged, with what the run wrote undone, if anything under profile/ changed while Claude wrote: the
    draft would be checked against a fact bank the run didn't start with. As daily's, with no job to note it on."""
    now_there = claude_code.profile_snapshot(store.ROOT)
    changed = claude_code.profile_changes(before, now_there)
    if not changed:
        return
    _put_back(paths, kept)
    loosens = [phrase for path in changed if path in LOOSENING
               for phrase in confirm.loosening(LOOSENING[path], _text(before.get(path)), _text(now_there.get(path)))]
    loosens += confirm.unblocked({path: _text(before.get(path)) for path in changed},
                                 {path: _text(now_there.get(path)) for path in changed}, loosens)
    said = (f"{claude_code.some(changed)} changed while Claude was writing a generic resume, so the run stopped and its "
            "draft was taken back.")
    if loosens:
        said += f" The change will {claude_code.some(loosens)}."
    said += " If you made this change, say so. If you didn't, look it over before writing another."
    facts = "profile/facts.md"
    added = confirm.added_lines(_text(before.get(facts)), _text(now_there.get(facts))) if facts in changed else []
    raise ProfileChanged(said, None, changed, added)


def finish(cfg: dict[str, Any], rel: str, pitch: str = "") -> dict[str, Any]:
    """Check the drafts and, if they pass, build the resume under the candidate's name alone, then check again with the
    page count. The verdict goes into the folder's record either way."""
    folder = store.ROOT / rel
    report = checks.check_application(folder, cfg, "", "", names=False)
    if report["ok"]:
        paper = cfg.get("documents", {}).get("paper", "letter")
        try:
            # A file a recruiter passes on says nothing about which lean it took, so it's named for the candidate.
            pipeline._build(folder / "resume.md", f"{pipeline.file_prefix(cfg)}_Resume", cfg["candidate"]["name"], paper)
        except subprocess.CalledProcessError as err:
            said = pipeline.BUILD_NOISE.sub("", err.stderr or err.stdout or "").strip()
            report = {**report, "ok": False, "errors": [*report["errors"], f"Build failed: {pipeline.build_said(said)}"]}
        except subprocess.TimeoutExpired:
            report = {**report, "ok": False, "errors": [*report["errors"], "Build failed: making the documents took over "
                                                        f"{pipeline.BUILD_TIMEOUT_SECONDS // 60} minutes, so it was stopped."]}
        else:
            report = checks.check_application(folder, cfg, "", "", names=False)
    record_check(rel, report, pitch)
    return report


def write(conn, cfg: dict[str, Any], key: str | None, claude: str, deadline: float, say=lambda step: None) -> dict[str, Any]:
    """Have Claude write one generic resume and let the assay decide, with up to three tries. Raises ValueError for a
    lean that isn't there, before Claude is asked. Returns the folder, the verdict and what the assay said."""
    lean = leaning(key)
    rel = new_folder(key)
    paths = [store.ROOT / path for path in files(rel)]
    profile = claude_code.profile_snapshot(store.ROOT)
    report: dict[str, Any] = {"ok": False, "errors": [], "warnings": []}
    feedback = ""
    with claude_code.own_folder_only(store.ROOT, rel) as settings:
        cmd = claude_code.command(claude, files(rel), cfg, settings)
        for attempt in range(1, ATTEMPTS + 1):
            if deadline - time.monotonic() < claude_code.MIN_ASK_SECONDS:
                break
            kept = _keep(paths)
            say(f"writing draft {attempt}")
            pitch = _ask(conn, cmd, prompt(rel, lean, feedback), deadline)
            _profile_unchanged(profile, paths, kept)
            say(f"checking draft {attempt}")
            report = finish(cfg, rel, str(pitch).strip())
            if report["ok"] or checks.unfixable(report):
                break
            feedback = "\n".join(f"- {error}" for error in report["errors"])
            unsure = checks.title_warnings(report)
            if unsure:
                feedback += ("\nThese don't block the draft, but each may read as a title the candidate didn't hold. Use a "
                             "title the record holds:\n" + "\n".join(f"- {warning}" for warning in unsure))
    return {"folder": rel, "lean": lean, "ok": bool(report["ok"]), "errors": report.get("errors") or [],
            "warnings": report.get("warnings") or []}


def run(conn, cfg: dict[str, Any], report=lambda text: None, claude: str | None = None, lean: str | None = None) -> str:
    """The Generic resume run, as the dashboard and `pyrite generic` start it. Returns what to show beside it."""
    claude = claude or find_claude()
    if not claude:
        raise ClaudeFailed("Claude Code wasn't found on this PC.")
    chosen = leaning(lean)
    named = f"leaning towards {chosen['label']}" if chosen else "with no lean"
    doing = f"Writing a generic resume {named}"
    report(doing)
    done = write(conn, cfg, lean, claude, time.monotonic() + TIME_LIMIT_MINUTES * 60,
                 lambda step: report(f"{doing}, {step}"))
    if done["ok"]:
        return f"A generic resume {named} passed the assay and was built, in {done['folder']}."
    if done["errors"]:
        return (f"The generic resume {named} was blocked by the assay, so nothing was built: {done['errors'][0]} "
                f"Its draft is in {done['folder']}.")
    return f"Time ran out before Claude could write the generic resume {named}."


def _verdict(folder: Path, record: dict[str, Any] | None) -> str:
    """passed or blocked as the assay last said, or changed when a file it read has changed since, unwritten when
    there's no resume, and unchecked when there's no verdict to go by."""
    if not (folder / "resume.md").is_file():
        return "unwritten"
    check = (record or {}).get("check")
    if not isinstance(check, dict) or not isinstance(check.get("checked"), dict):
        return "unchecked" if not isinstance(check, dict) or check.get("ok") else "blocked"
    if not check.get("ok"):
        return "blocked"
    for name, digest in check["checked"].items():
        path = folder / str(name)
        try:
            if seal.digest(path.read_bytes()) != digest:
                return "changed"
        except OSError:
            return "changed"
    # A document built since is one no check read.
    built = {path.name for path in folder.iterdir() if path.is_file() and path.suffix.lower() in BUILT}
    return "changed" if built - set(check["checked"]) else "passed"


def listing() -> list[dict[str, Any]]:
    """Every generic resume made, newest first: its folder, its lean, the assay's verdict and the documents built."""
    parent = store.ROOT / FOLDER
    if not parent.is_dir():
        return []
    found = []
    for folder in parent.iterdir():
        if not folder.is_dir():
            continue
        record = _record(folder)
        check = (record or {}).get("check") if isinstance((record or {}).get("check"), dict) else {}
        rel = folder.relative_to(store.ROOT).as_posix()
        found.append({
            "folder": rel,
            "lean": (record or {}).get("lean"),
            "label": (record or {}).get("label"),
            "created": str((record or {}).get("created") or ""),
            "verdict": _verdict(folder, record),
            "errors": list(check.get("errors") or []) if isinstance(check, dict) else [],
            "warnings": list(check.get("warnings") or []) if isinstance(check, dict) else [],
            "pitch": str((record or {}).get("pitch") or ""),
            "documents": sorted(f"{rel}/{path.name}" for path in folder.iterdir()
                                if path.is_file() and path.suffix.lower() in BUILT),
        })
    found.sort(key=lambda item: (item["created"], item["folder"]), reverse=True)
    return found
