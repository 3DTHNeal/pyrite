"""The AI usage review: evidence of how you use AI, counted by code, and Claude's judgment of it, which Pyrite owns.

Skill with AI is something more and more jobs ask about, so Pyrite can give anyone an evidence-based review of how they
use it, with lines fit to use as facts. It comes in two steps, each its own file under profile/ai-usage/:

- **The evidence** (`evidence.md`) is counted by this module from what you name under [ai_usage] in search.toml, and
  from Pyrite's own record of its Claude runs. Nothing else is read: no folder or repository is looked in unless you name
  it. Claude Code's transcripts give sessions, prompts typed, projects and dates, read with Drillcore's `sessions`; a git
  repository gives commits, the ones with an AI named as co-author, and dates, read with `git log`, which only reads
  and never reaches the network. No prompt text, commit message or file content is copied: each line is one figure and
  the folder or repository it came from, as you wrote it. No model is involved.
- **The review** (`review.md`) is Claude's judgment of that evidence, written by `aiusage_review` and checked line by
  line against it with the assay. It's the AI's, not yours, so it's sealed: an edit by hand breaks the seal, and from
  then on it isn't used as a source and `pyrite doctor` and the fact check say why. You can hide a line, which keeps it
  off everything, and show it again. Which lines are hidden is kept apart, in `hidden.json`, so hiding never touches
  the sealed text.

Both seals are in `seal.json`, written only here. A seal is a hash, so it shows that a file changed, not who changed it:
it keeps a review from being edited by accident or in passing, and says so, rather than proving anything to a stranger.
"""
import json
import os
import re
import sqlite3
import subprocess
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

from assay import seal
from drillcore import sessions

from . import store, util

FOLDER = "profile/ai-usage"
EVIDENCE, REVIEW, SEAL, HIDDEN = "evidence.md", "review.md", "seal.json", "hidden.json"
SETTING_KEYS = ("transcripts", "repos", "authors")
MAX_PATHS = 50
GIT_SECONDS = 60
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
PYRITE_SOURCE = "Pyrite's record of its Claude runs"
ALL_FOLDERS = "Claude Code transcripts, all folders named"
ALL_REPOS = "git log, all repositories named"
# The AIs a commit can name as its co-author, in a Co-Authored-By trailer, each with what names it there: its name or
# the address its tool signs with. Only these count, so a person called Devin or Claudette isn't counted as an AI.
AI_COAUTHORS = {
    "Claude": r"\bclaude\b|@anthropic\.com\b",
    "GitHub Copilot": r"\bcopilot\b",
    "Cursor": r"\bcursor\s*agent\b|@cursor\.(?:com|sh)\b",
    "OpenAI Codex": r"\bcodex\b|@openai\.com\b",
    "Google Gemini": r"\bgemini\b",
    "Aider": r"\baider\b",
    "Devin": r"\bdevin-ai-integration\b|@cognition\.ai\b",
    "Amazon Q": r"\bamazon\s+q\b",
    "Windsurf": r"\bwindsurf\b|\bcodeium\b",
}
CO_AUTHOR = re.compile(r"^[ \t]*co-authored-by:[ \t]*(.+?)[ \t]*$", re.I | re.M)


def ai_named(value: str) -> str | None:
    """Which AI a Co-Authored-By trailer's value names, as "Claude Opus 5.5 <noreply@anthropic.com>" names Claude."""
    return next((name for name, pattern in AI_COAUTHORS.items() if re.search(pattern, value, re.I)), None)


# ---------- Settings ----------

def settings(cfg: dict[str, Any]) -> dict[str, list[str]]:
    """What [ai_usage] names: transcript folders, repositories, and the author emails whose commits count. Nothing
    by default, so nothing is read until you name it."""
    section = cfg.get("ai_usage")
    section = section if isinstance(section, dict) else {}
    return {key: [item for item in section.get(key) or [] if isinstance(item, str) and item.strip()]
            if isinstance(section.get(key), list) else [] for key in SETTING_KEYS}


def problems(cfg: dict[str, Any]) -> list[str]:
    """What's wrong with [ai_usage] as search.toml holds it, each as a sentence naming the setting."""
    section = cfg.get("ai_usage")
    if section is None:
        return []
    if not isinstance(section, dict):
        return ["ai_usage needs to be a table, under its own [ai_usage] heading."]
    found = []
    for key in SETTING_KEYS:
        value = section.get(key)
        if value is None:
            continue
        if not (isinstance(value, list) and all(isinstance(item, str) for item in value)):
            shown = json.dumps(value, ensure_ascii=False, default=str)
            found.append(f"{key} under [ai_usage] is {shown}, which needs to be a list of paths in brackets, such as "
                         f"{key} = ['~/.claude/projects']." if key != "authors" else
                         f"authors under [ai_usage] is {shown}, which needs to be a list of emails in brackets, such as "
                         "authors = ['you@example.com'].")
        elif len(value) > MAX_PATHS:
            found.append(f"{key} under [ai_usage] names {len(value)}, and it can name at most {MAX_PATHS}.")
    return found


def _place(written: str) -> Path:
    """A path as you wrote it, with ~ for your home folder, and a relative one read from the workspace."""
    path = Path(os.path.expanduser(written.strip()))
    return path if path.is_absolute() else store.ROOT / path


# ---------- The evidence ----------

def _figure(label: str, value: Any, source: str) -> str:
    shown = f"{value:,}" if isinstance(value, int) and not isinstance(value, bool) else str(value)
    return f"- {label}: {shown} ({source})"


def _not_read(why: str) -> str:
    return f"- Not read: {why}"


def _projects(folder: Path) -> list[Path]:
    """The project folders of Claude Code's transcripts in a folder: the folder itself when it holds transcripts, as one
    project's folder does, and each folder in it that does, as ~/.claude/projects holds one for each project."""
    found = [folder] if any(folder.glob("*.jsonl")) else []
    return found + sorted(child for child in folder.iterdir() if child.is_dir() and any(child.glob("*.jsonl")))


def _transcripts(written: str) -> tuple[list[str], dict[str, Any] | None]:
    """The figures of one folder of transcripts, or what wasn't read, and its counts for a total."""
    folder = _place(written)
    if not folder.exists():
        return [_not_read(f"{written} doesn't exist.")], None
    if not folder.is_dir():
        return [_not_read(f"{written} isn't a folder.")], None
    try:
        projects = _projects(folder)
    except OSError as err:
        return [_not_read(f"{written} couldn't be read ({err.strerror or err}).")], None
    if not projects:
        return [_not_read(f"{written} has no Claude Code transcripts (.jsonl files).")], None
    prompts = [(project, prompt) for project in projects for prompt in sessions.read(project)]
    if not prompts:
        return [_not_read(f"{written} has transcripts, but no prompt typed in any of them.")], None
    counts = {"sessions": {(str(project), prompt.session) for project, prompt in prompts}, "prompts": len(prompts),
              "projects": {str(project) for project, _ in prompts},
              "days": sorted(prompt.at[:10] for _, prompt in prompts if prompt.at[:10])}
    return _session_figures(counts, f"Claude Code transcripts in {written}"), counts


def _session_figures(counts: dict[str, Any], source: str) -> list[str]:
    lines = [_figure("Sessions with a prompt typed", len(counts["sessions"]), source),
             _figure("Prompts typed", counts["prompts"], source),
             _figure("Projects", len(counts["projects"]), source)]
    if counts["days"]:
        lines += [_figure("First prompt", counts["days"][0], source), _figure("Last prompt", counts["days"][-1], source)]
    return lines


def _git(path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """`git -C <path> <args>`: only commands that read, never one that writes or reaches the network."""
    return subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=GIT_SECONDS, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)


def _commits(path: Path) -> list[tuple[str, str, str]]:
    """Every commit on any branch or tag, stashes left out, as its author date, author email and message."""
    out = _git(path, "log", "--exclude=refs/stash", "--all", "--no-color", "--format=%x1e%aI%x1f%ae%x1f%B")
    if out.returncode:
        return []  # A repository with no commits yet has nothing to log.
    found = []
    for record in out.stdout.split("\x1e"):
        parts = record.split("\x1f", 2)
        if len(parts) == 3:
            found.append((parts[0].strip(), parts[1].strip(), parts[2]))
    return found


def _repo(written: str, authors: list[str]) -> tuple[list[str], dict[str, Any] | None, str]:
    """The figures of one repository, or what wasn't read, its counts for a total, and whose commits were counted."""
    path = _place(written)
    if not path.exists():
        return [_not_read(f"{written} doesn't exist.")], None, ""
    try:
        inside = _git(path, "rev-parse", "--git-dir")
    except FileNotFoundError:
        return [_not_read(f"{written}, since git wasn't found on this computer.")], None, ""
    except (OSError, subprocess.SubprocessError) as err:
        return [_not_read(f"{written}, since git couldn't be run ({err}).")], None, ""
    if inside.returncode:
        said = (inside.stderr.strip().splitlines() or [""])[0]
        extra = "" if not said or "not a git repository" in said.lower() else f" Git said: {said[:200]}"
        return [_not_read(f"{written} isn't a git repository.{extra}")], None, ""
    if authors:
        mine, whose = {author.strip().lower() for author in authors}, "by the authors under [ai_usage]"
    else:
        own = _git(path, "config", "user.email").stdout.strip().lower()
        mine, whose = ({own}, "by the author email in its git config") if own else (set(), "by every author, since its git config names none")
    try:
        commits = [commit for commit in _commits(path) if not mine or commit[1].lower() in mine]
    except (OSError, subprocess.SubprocessError) as err:
        return [_not_read(f"{written}, since git couldn't be run ({err}).")], None, whose
    if not commits:
        return [_not_read(f"{written} has no commits {'by you' if mine else 'yet'}.")], None, whose
    days = sorted(commit[0][:10] for commit in commits)
    with_ai: list[str] = []
    named: Counter[str] = Counter()
    for when, _email, message in commits:
        ais = {ai for value in CO_AUTHOR.findall(message) if (ai := ai_named(value))}
        if ais:
            with_ai.append(when[:10])
            named.update(ais)
    counts = {"commits": len(commits), "with_ai": len(with_ai), "named": named, "days": days, "ai_days": sorted(with_ai)}
    return _commit_figures(counts, f"git log of {written}"), counts, whose


def _commit_figures(counts: dict[str, Any], source: str) -> list[str]:
    lines = [_figure("Commits", counts["commits"], source), _figure("Commits with an AI co-author", counts["with_ai"], source)]
    lines += [_figure(f"Commits co-authored with {name}", count, source) for name, count in sorted(counts["named"].items())]
    lines += [_figure("First commit", counts["days"][0], source), _figure("Last commit", counts["days"][-1], source)]
    if counts["ai_days"]:
        lines += [_figure("First commit with an AI co-author", counts["ai_days"][0], source),
                  _figure("Last commit with an AI co-author", counts["ai_days"][-1], source)]
    return lines


def _runs(conn) -> list[str]:
    """Pyrite's own Claude runs, all of them and by kind, with what each kind used."""
    from .claude_code import KIND_LABELS  # Here, since claude_code reaches launch and the rest at import.

    try:
        total = conn.execute("SELECT COUNT(*), MIN(ts), MAX(ts) FROM claude_runs").fetchone()
        kinds = conn.execute("""SELECT kind, COUNT(*) AS runs, SUM(input_tokens) AS tokens_in, SUM(output_tokens) AS tokens_out,
                                       SUM(cost_usd) AS cost FROM claude_runs GROUP BY kind ORDER BY COUNT(*) DESC, kind""").fetchall()
    except sqlite3.Error as err:
        return [_not_read(f"Pyrite's database couldn't be read ({err}).")]
    if not total[0]:
        return ["- None recorded yet."]
    lines = [_figure("Claude runs Pyrite started", total[0], PYRITE_SOURCE)]
    for row in kinds:
        cost = f"${row['cost']:,.2f} estimated cost" if row["cost"] is not None else "no cost recorded"
        lines.append(f"- {KIND_LABELS.get(row['kind'], row['kind'])} runs: {row['runs']:,}, with {row['tokens_in'] or 0:,} "
                     f"tokens in, {row['tokens_out'] or 0:,} out and {cost} ({PYRITE_SOURCE})")
    return lines + [_figure("First Claude run", str(total[1])[:10], PYRITE_SOURCE),
                    _figure("Last Claude run", str(total[2])[:10], PYRITE_SOURCE)]


EVIDENCE_NOTE = ("<!-- Gathered by Pyrite from what [ai_usage] in profile/search.toml names and from Pyrite's own record "
                 "of its Claude runs. Every figure is counted by code, with no model involved, and no prompt text, commit "
                 "message or file content is copied here. Pyrite seals this file: changed by hand, it can't be reviewed "
                 "until it's gathered again with `pyrite ai-usage gather`. -->")


def evidence_text(cfg: dict[str, Any], conn, today: date | None = None) -> tuple[str, int, list[str]]:
    """The evidence as Markdown, how many figures it gives, and the lines saying what wasn't read."""
    named = settings(cfg)
    today = today or date.today()
    lines = ["# AI usage evidence", "", EVIDENCE_NOTE, "", f"Gathered on {today.isoformat()}.", ""]
    if not named["transcripts"]:
        lines += ["## Claude Code transcripts", "", "- No transcript folders are named under [ai_usage] transcripts, so none were read.", ""]
    totals: list[dict[str, Any]] = []
    for written in named["transcripts"]:
        found, counts = _transcripts(written)
        lines += [f"## Claude Code transcripts: {written}", "", *found, ""]
        if counts:
            totals.append(counts)
    if len(totals) > 1:
        whole = {"sessions": set().union(*(c["sessions"] for c in totals)), "prompts": sum(c["prompts"] for c in totals),
                 "projects": set().union(*(c["projects"] for c in totals)), "days": sorted(d for c in totals for d in c["days"])}
        lines += ["## Claude Code transcripts: all folders named", "", *_session_figures(whole, ALL_FOLDERS), ""]
    if not named["repos"]:
        lines += ["## Git repositories", "", "- No repositories are named under [ai_usage] repos, so none were read.", ""]
    repos: list[dict[str, Any]] = []
    for written in named["repos"]:
        found, counts, whose = _repo(written, named["authors"])
        lines += [f"## Git repository: {written}", ""] + ([f"Commits counted are {whose}.", ""] if counts else []) + [*found, ""]
        if counts:
            repos.append(counts)
    if len(repos) > 1:
        named_ais: Counter[str] = Counter()
        for counts in repos:
            named_ais.update(counts["named"])
        whole = {"commits": sum(c["commits"] for c in repos), "with_ai": sum(c["with_ai"] for c in repos), "named": named_ais,
                 "days": sorted(d for c in repos for d in c["days"]), "ai_days": sorted(d for c in repos for d in c["ai_days"])}
        lines += ["## Git repositories: all named", "", *_commit_figures(whole, ALL_REPOS), ""]
    lines += ["## Pyrite's Claude runs", "", *_runs(conn), ""]
    figures = sum(1 for line in lines if re.match(r"- [^:]+: .+ \(", line) and not line.startswith("- Not read:"))
    not_read = [line[len("- Not read: "):] for line in lines if line.startswith("- Not read: ")]
    return "\n".join(lines).rstrip() + "\n", figures, not_read


def _folder(root: Path | None = None) -> Path:
    return (root or store.ROOT) / FOLDER


def read_seal(root: Path | None = None) -> dict[str, Any]:
    try:
        found = json.loads((_folder(root) / SEAL).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _write_seal(found: dict[str, Any]) -> None:
    folder = _folder()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / SEAL).write_text(json.dumps(found, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def _digest(path: Path) -> str | None:
    return seal.file_digest(path)


def gather(cfg: dict[str, Any], conn) -> dict[str, Any]:
    """Count the evidence and write it, sealed, to profile/ai-usage/evidence.md. Returns where it went, how many figures
    it gives and what wasn't read."""
    text, figures, not_read = evidence_text(cfg, conn)
    folder = _folder()
    folder.mkdir(parents=True, exist_ok=True)
    data = text.encode("utf-8")
    (folder / EVIDENCE).write_bytes(data)
    found = read_seal()
    found["evidence"] = {EVIDENCE: seal.digest(data), "gathered": store.now(), "figures": figures}
    _write_seal(found)
    return {"path": f"{FOLDER}/{EVIDENCE}", "figures": figures, "not_read": not_read}


def evidence_problem(root: Path | None = None) -> str | None:
    """Why the evidence can't be reviewed now, or None when it can."""
    path = _folder(root) / EVIDENCE
    if not path.is_file():
        return "No evidence has been gathered yet. Gather it first: Gather evidence on the Profile tab, or `pyrite ai-usage gather`."
    recorded = read_seal(root).get("evidence") or {}
    if recorded.get(EVIDENCE) != _digest(path):
        return (f"{FOLDER}/{EVIDENCE} was changed by hand after Pyrite gathered it, so it can't be reviewed: the evidence "
                "is counted by code, never written. Gather it again.")
    if not recorded.get("figures"):
        return ("The evidence has no figures yet: name your Claude Code transcript folders or git repositories under "
                "[ai_usage] in profile/search.toml, then gather it again.")
    return None


def gathered_said(found: dict[str, Any]) -> str:
    """What gathering found, in a line or two, for the command line and the dashboard."""
    said = f"Wrote {found['path']}, with {util.plural(found['figures'], 'figure')}."
    if found["not_read"]:
        said += " Not read: " + " ".join(found["not_read"])
    return said
