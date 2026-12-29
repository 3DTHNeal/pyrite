"""Generic resumes: one written for no posting, as when a recruiter asks for a resume without a requisition.

It can lean towards a strength the candidate's own record holds: a section of facts in profile/facts.md, a track under
Emphasis by track in profile/run-notes.md, or the AI usage review while it's sealed. Never free text, so a lean can't
ask for what the record doesn't say. A lean towards AI, the review itself or one whose name uses a term of
aiusage.AI_TERMS, is what lets the review's fact lines into a generic resume, as a posting asking for AI skills does.
Claude writes it the way it writes a tailored draft, able to change only this resume's own files, and the same assay
decides whether it's fit to build. Pyrite writes and checks it; what's done with it is the candidate's call.

Each one gets its own folder under applications/generic/, with a generic.json that this code writes, never Claude:
the lean it took and the assay's last verdict on it.
"""
import json
import re
import shutil
import subprocess
import time
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from assay import seal

from . import aiusage, allowed, checks, claude_code, confirm, confirmed, drafts, factsdoc, findings, keepdraft, pipeline, prompts, runnotes, store
from .claude_code import ClaudeFailed, find_claude
from .daily import ATTEMPTS, LOOSENING, ProfileChanged

FOLDER = "applications/generic"
RECORD = "generic.json"
KIND = "generic"  # as claude_runs records it
DRAFTS = ("resume.md", "notes.md")
# Three tries at most, each one Claude run, with room for the builds between them.
TIME_LIMIT_MINUTES = 60
COMMENTS = re.compile(r"<!--.*?-->", re.DOTALL)
UNKNOWN = "Profile › Generic resume lists the ones there are, as `pyrite generic --list` does."
# What the build makes from resume.md: the documents and the .txt for paste boxes.
BUILT = (".pdf", ".docx", ".txt")
# Long enough to say what the lean is, short enough that the path stays well inside Windows' 260 characters.
SLUG_CHARS = 40
# The lean towards the AI usage review, offered while it's sealed with a fact line to show.
AI_LEAN = "ai-usage:review"


def _slug(label: str, empty: str) -> str:
    return pipeline.slug(label)[:SLUG_CHARS].strip("-") or empty


def _read(rel: str) -> str:
    path = store.ROOT / rel
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _key(prefix: str, label: str, taken: set[str]) -> str:
    base = f"{prefix}:{_slug(label, 'section')}"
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
    # Contact, Timeline, Confirmed lines and the sections that approve nothing are never a strength.
    for title, items in factsdoc.Doc(_read("profile/facts.md")).themes():
        lines = [text for item in items if (text := factsdoc.split_id(item.text)[0].strip())]
        if lines:
            found.append({"key": _key("facts", title, taken), "label": title, "source": "facts", "lines": lines})
    for name, text in runnotes.emphasis_tracks(COMMENTS.sub("", _read("profile/run-notes.md"))):
        found.append({"key": _key("track", name, taken), "label": name, "source": "run-notes", "lines": [text] if text else []})
    review = aiusage.fact_lines(root=store.ROOT)
    if review:
        found.append({"key": AI_LEAN, "label": "AI usage review", "source": "ai-usage", "lines": review})
    return found


def leans_to_ai(key: Any, label: Any) -> bool:
    """Whether a lean is towards AI, so the AI usage review's fact lines are called for: the review itself, or a lean
    whose name uses a term of aiusage.AI_TERMS, as a section of facts called "AI-assisted development" does. Only the
    name counts, never its lines, so a section that mentions a model once isn't a lean towards AI."""
    return key == AI_LEAN or (isinstance(label, str) and aiusage.called_for(label))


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
    base = f"{date.today().isoformat()}-{_slug(lean['label'], 'lean') if lean else 'general'}"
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


def _judged(folder: Path) -> str:
    """The last verdict in a generic resume's record, as text, which another replaces."""
    return json.dumps((_record(folder) or {}).get("check") or {}, sort_keys=True)


def folder_leans_to_ai(folder: Path) -> bool | None:
    """Whether a generic resume's folder leans towards AI, by its lean as it was when the folder was made, as finish()
    reads it: None for a folder that isn't a generic resume's."""
    record = _record(folder)
    return None if record is None else leans_to_ai(record.get("lean"), record.get("label"))


def _built_files(folder: Path) -> list[Path]:
    return sorted(path for path in folder.iterdir() if path.is_file() and path.suffix.lower() in BUILT)


def record_check(rel: str, report: dict[str, Any], pitch: str = "") -> None:
    """Keep the assay's verdict in the folder's record, with the hashes of what it read and the sources and rules it
    judged against, so a later change to either shows. A pass also keeps the hash of each document built with it,
    such as the paste-box .txt, which the check itself doesn't read."""
    folder = store.ROOT / rel
    record = _record(folder) or {}
    record["check"] = {key: report.get(key) for key in ("ok", "errors", "warnings", "checked", "checked_sources")}
    record["check"]["at"] = store.now()
    record["check"]["built"] = {path.name: seal.digest(path.read_bytes()) for path in _built_files(folder)} if report.get("ok") else {}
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
    if lean["source"] == "ai-usage":
        return ("Lean towards: AI usage review\n\nLead the headline, the summary, the skills and the order of bullets "
                "with how the candidate uses AI tools, from the lines of their AI usage review given below and the facts. "
                "Keep the rest of the record, shorter, so the resume still reads as the whole candidate.")
    where = ("the section of `profile/facts.md` it comes from" if lean["source"] == "facts"
             else "what `profile/run-notes.md` says to lead with for this role type")
    lines = "\n".join(f"- {line}" for line in lean["lines"])
    return (f"Lean towards: {lean['label']}\n\nLead the headline, the summary, the skills and the order of bullets with "
            f"this strength, still only from the facts. Here is {where}:\n\n{lines}\n\nKeep the rest of the record, "
            "shorter, so the resume still reads as the whole candidate.")


def prompt(rel: str, lean: dict[str, Any] | None, feedback: str = "", cfg: dict[str, Any] | None = None) -> str:
    names = " and ".join(f"`{path}`" for path in files(rel))
    text = prompts.fill("generic.md", files=names, folder=rel, lean=_lean_text(lean))
    text += claude_code.files_section(store.ROOT, rel, DRAFTS)
    # The AI usage review's fact lines, only for a lean towards AI: there's no posting to ask for them.
    towards_ai = lean is not None and leans_to_ai(lean["key"], lean["label"])
    text += aiusage.prompt_section(cfg, [], lean=towards_ai, root=store.ROOT)
    today = date.today()
    text += f"\nToday is {today:%B} {today.day}, {today.year}.\n"
    if feedback:
        text += f"\nThe fact checker blocked your last draft. Fix the draft:\n{claude_code.quoted(feedback)}\n"
    return text


def _ask(conn, cmd: list[str], text: str, deadline: float) -> str:
    seconds = min(claude_code.ASK_MINUTES * 60, deadline - time.monotonic())
    return claude_code.ask(conn, None, KIND, cmd, text, store.ROOT, seconds, claude_code.ASK_MINUTES)


def _text(data: bytes | None) -> str:
    return (data or b"").decode("utf-8", errors="replace")


def _profile_unchanged(before: dict[str, bytes | None], paths: list[Path], kept: dict[Path, bytes]) -> None:
    """Raise ProfileChanged, with what the run wrote undone, if what the draft is judged by changed while Claude wrote: it
    would be checked against a fact bank the run didn't start with. As daily's, with no job to note it on."""
    now_there = claude_code.profile_snapshot(store.ROOT, like=before)
    changed = claude_code.profile_changes(before, now_there)
    if not changed:
        return
    refused = pipeline.put_back(paths, kept)
    loosens = [phrase for path in changed if path in LOOSENING
               for phrase in confirm.loosening(LOOSENING[path], _text(before.get(path)), _text(now_there.get(path)))]
    unread = ""
    try:
        loosens += confirm.unblocked({path: _text(before.get(path)) for path in changed},
                                     {path: _text(now_there.get(path)) for path in changed}, loosens)
    except store.UnreadableFile as err:
        unread = f" {err}"  # What it stops blocking can't be told without that file, so say so (#838).
    said = (f"{claude_code.some(changed)} changed while Claude was writing a generic resume, so the run stopped and its "
            f"draft was taken back.{pipeline.not_put_back(refused)}")
    if loosens:
        said += f" The change will {claude_code.some(loosens)}."
    said += unread
    said += " If you made this change, say so. If you didn't, look it over before writing another."
    facts = "profile/facts.md"
    added = confirm.added_lines(_text(before.get(facts)), _text(now_there.get(facts))) if facts in changed else []
    raise ProfileChanged(said, None, changed, added)


def _set_aside(folder: Path) -> None:
    """Move documents built from an earlier draft into superseded/, before this one is checked: the check counts the
    pages of any PDF there, and an old one too long would block every draft after it. Kept, never deleted."""
    built = _built_files(folder)
    if not built:
        return
    aside = folder / checks.SUPERSEDED_FOLDER
    aside.mkdir(exist_ok=True)
    for path in built:
        path.replace(aside / path.name)


def finish(cfg: dict[str, Any], rel: str, pitch: str = "") -> dict[str, Any]:
    """Check the drafts and, if they pass, build the resume under the candidate's name alone, then check again with the
    page count. The verdict goes into the folder's record either way."""
    folder = store.ROOT / rel
    _set_aside(folder)
    ai = bool(folder_leans_to_ai(folder))  # As the lean was when the folder was made.
    report = checks.check_application(folder, cfg, "", "", names=False, ai=ai, generic=True)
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
            report = pipeline.edited_since(report, checks.check_application(folder, cfg, "", "", names=False, ai=ai, generic=True))
    record_check(rel, report, pitch)
    return report


def write(conn, cfg: dict[str, Any], key: str | None, claude: str, deadline: float, say=lambda step: None) -> dict[str, Any]:
    """Have Claude write one generic resume and let the assay decide, with up to three tries. Raises ValueError for a
    lean that isn't there, before Claude is asked. Returns the folder, the verdict and what the assay said."""
    lean = leaning(key)
    rel = new_folder(key)
    try:
        return _write(conn, cfg, lean, rel, claude, deadline, say)
    finally:
        # A run that stopped before any draft was kept leaves nothing to list.
        if not (store.ROOT / rel / "resume.md").exists():
            shutil.rmtree(store.ROOT / rel, ignore_errors=True)


def _write(conn, cfg: dict[str, Any], lean: dict[str, Any] | None, rel: str, claude: str, deadline: float, say) -> dict[str, Any]:
    folder, paths = store.ROOT / rel, [store.ROOT / path for path in files(rel)]
    profile = claude_code.profile_snapshot(store.ROOT, ai=bool(folder_leans_to_ai(folder)))
    report: dict[str, Any] = {"ok": False, "errors": [], "warnings": []}
    feedback = ""
    with claude_code.own_folder_only(store.ROOT, rel) as settings:
        cmd = claude_code.command(claude, files(rel), cfg, settings)
        for attempt in range(1, ATTEMPTS + 1):
            if deadline - time.monotonic() < claude_code.MIN_ASK_SECONDS:
                break
            say(f"writing draft {attempt}")
            # The text the last verdict is of stays on disk until this try has one of its own (#779).
            with keepdraft.writing(conn, folder, DRAFTS, verdict=lambda: _judged(folder), settles=True) as keep:
                try:
                    pitch = _ask(conn, cmd, prompt(rel, lean, feedback, cfg), deadline)
                except ClaudeFailed:
                    keep.put_back()
                    raise
                keepdraft.writes(folder)
                _profile_unchanged(profile, paths, keep.was)
                say(f"checking draft {attempt}")
                report = finish(cfg, rel, str(pitch).strip())
            if report["ok"] or checks.unfixable(report):
                break
            feedback = findings.feedback(report)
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
        first = done["errors"][0].rstrip()
        first += "" if first.endswith((".", "!", "?")) else "."
        # A run that wrote no resume had its folder taken away again (#499).
        kept = f"Its draft is in {done['folder']}." if (store.ROOT / done["folder"] / "resume.md").exists() else "No draft was kept."
        return f"The generic resume {named} was blocked by the assay, so nothing was built: {first} {kept}"
    return f"Time ran out before Claude could write the generic resume {named}."


def _verdict(folder: Path, record: dict[str, Any] | None, cfg: dict[str, Any] | None) -> tuple[str, str]:
    """The verdict and why: passed or blocked as the assay last said, changed when a file it read or a document built
    with it has changed since, or the fact bank, rules or assay it was judged by have, unwritten when there's no
    resume, and unchecked when there's no verdict to go by."""
    if not (folder / "resume.md").is_file():
        return "unwritten", ""
    check = (record or {}).get("check")
    if not isinstance(check, dict) or not isinstance(check.get("checked"), dict):
        return ("unchecked", "") if not isinstance(check, dict) or check.get("ok") else ("blocked", "")
    if not check.get("ok"):
        return "blocked", ""
    built = check.get("built")
    covered = {**(built if isinstance(built, dict) else {}), **check["checked"]}
    # A document built since, under any name, is one no check vouched for.
    names = set(covered) | {path.name for path in _built_files(folder)}
    changed = sorted(name for name in names if seal.file_digest(folder / str(name)) != covered.get(name))
    if changed:
        return "changed", f"{', '.join(changed)} changed after the assay passed it."
    if cfg is not None:
        # A month gone by is left out, since nothing checks these again by itself.
        sources = [name for name in checks.sources_changed(cfg, check.get("checked_sources")) if name != checks.MONTH_KEY]
        if checks.CHECKER_KEY in sources:
            return "changed", "The assay was updated after it passed this, and may judge it differently now."
        if sources:
            return "changed", f"{', '.join(sources)} changed after the assay passed this."
    return "passed", ""


def _config() -> dict[str, Any] | None:
    try:
        return store.read_config(store.ROOT / "profile" / "search.toml")
    except (OSError, ValueError):  # ConfigError is a ValueError. Then the listing can't say whether the rules changed.
        return None


def listing(cfg: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Every generic resume made, newest first: its folder, its lean, the assay's verdict and why, what in it is worth a look
    and you haven't allowed everywhere, and the documents built. `cfg` is search.toml, read here when not given, which says whether
    the fact bank or rules changed since."""
    parent = store.ROOT / FOLDER
    if not parent.is_dir():
        return []
    cfg = cfg if cfg is not None else _config()
    found = []
    for folder in parent.iterdir():
        if not folder.is_dir():
            continue
        keepdraft.mend_generic(folder, _judged(folder))  # A run that was killed may have left it half written.
        record = _record(folder)
        check = (record or {}).get("check") if isinstance((record or {}).get("check"), dict) else {}
        rel = folder.relative_to(store.ROOT).as_posix()
        verdict, why = _verdict(folder, record, cfg)
        found.append({
            "folder": rel,
            "lean": (record or {}).get("lean"),
            "label": (record or {}).get("label"),
            "created": str((record or {}).get("created") or ""),
            "verdict": verdict,
            "why": why,
            "errors": list(check.get("errors") or []) if isinstance(check, dict) else [],
            "warnings": (allowed.sort_out({"warnings": list(check.get("warnings") or [])}, None)["warnings"]
                         if isinstance(check, dict) else []),
            "pitch": str((record or {}).get("pitch") or ""),
            "documents": [f"{rel}/{path.name}" for path in _built_files(folder) if path.suffix.lower() != ".txt"],
        })
    found.sort(key=lambda item: (item["created"], item["folder"]), reverse=True)
    return found


# The lines each blocked one offers to confirm, by folder, with what they were read from, as drafts keeps a job's.
_OFFERED: dict[str, tuple[tuple[Any, ...], list[dict[str, Any]]]] = {}


def confirmable(rel: str, cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """The lines of a generic resume you could confirm as honest, as drafts.confirmable() finds a job's (#839). Only one
    the last check blocked has any. Each one's place says it's a generic resume's, so confirming it clears no job's
    draft. Read again only when something it's read from has changed, since that checks the resume a line at a time."""
    folder = store.ROOT / rel
    check = (_record(folder) or {}).get("check")
    resume = folder / "resume.md"
    if not isinstance(check, dict) or check.get("ok") or not resume.is_file():
        return []
    key = (str(store.ROOT), seal.value_digest([check, cfg]), *drafts.stamps(cfg, [resume], store.ROOT))
    kept = _OFFERED.get(rel)
    if kept and kept[0] == key:
        return kept[1]
    held: set[str] = set()
    try:
        text = resume.read_text(encoding="utf-8")
        sources, heading_source, _ = checks._sealed_sources(cfg, held, ai=bool(folder_leans_to_ai(folder)))
    except (OSError, UnicodeDecodeError, store.UnreadableFile):
        return []  # The check says which, and nothing can be confirmed against it.
    found = checks.confirmable({"resume.md": text}, cfg, sources, heading_source, "", "",
                               confirmed=frozenset(confirmed.in_generic(held))).get("resume.md", [])
    lines = [{**entry, "where": confirmed.GENERIC + entry["where"], "titles": checks.titles_claimed(entry["errors"]),
              "wins": checks.wins_claimed(entry["errors"])} for entry in found]
    _OFFERED[rel] = (key, lines)
    return lines
