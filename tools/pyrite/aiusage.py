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
# The AIs a commit can name as its co-author, in a Co-Authored-By trailer, each with the exact address its tool signs
# with and its exact names and bot accounts. The tool's own address alone decides, never a domain, so a person who works
# at the company behind a tool isn't counted. A name counts only whole and with an address that's
# no one's own, a no-reply or bot address, or none, so a person called Claude Dubois, Devin or Gemini isn't counted as
# an AI whatever their address, and nor is "Claude" with a personal one. The more specific tools come first, since
# Aider's own trailer names the model it drove, as in "aider (anthropic/claude-3.5-sonnet) <noreply@aider.chat>".
AI_COAUTHORS: dict[str, tuple[str, str]] = {
    "Aider": (r"noreply@aider\.chat", r"aider(?:\s*\([^()<>]*\))?"),
    "Devin": (r"\d+\+devin-ai-integration\[bot\]@users\.noreply\.github\.com|devin@cognition(?:-labs)?\.(?:ai|com)",
              r"devin-ai-integration\[bot\]|devin\s+ai"),
    "Cursor": (r"(?:cursoragent|noreply)@cursor\.(?:com|sh)", r"cursor\s*agent|cursor\[bot\]"),
    "GitHub Copilot": (r"\d+\+copilot@users\.noreply\.github\.com|copilot@github\.com",
                       r"(?:github\s+)?copilot|copilot-swe-agent\[bot\]"),
    "OpenAI Codex": (r"(?:codex|noreply)@openai\.com|\d+\+chatgpt-codex-connector\[bot\]@users\.noreply\.github\.com",
                     r"(?:openai\s+)?codex|chatgpt-codex-connector\[bot\]"),
    "Google Gemini": (r"\d+\+gemini-code-assist\[bot\]@users\.noreply\.github\.com",
                      r"(?:google\s+)?gemini(?:\s+(?:cli|code\s+assist))?|gemini-code-assist\[bot\]"),
    "Amazon Q": (r"\d+\+amazon-q-developer\[bot\]@users\.noreply\.github\.com",
                 r"amazon\s+q(?:\s+developer)?|amazon-q-developer\[bot\]"),
    "Windsurf": (r"noreply@(?:codeium|windsurf)\.com", r"windsurf|codeium|windsurf\[bot\]"),
    "Claude": (r"noreply@anthropic\.com|\d+\+claude\[bot\]@users\.noreply\.github\.com",
               r"claude(?:\s+(?:code|opus|sonnet|haiku|instant|\d[\w.]*))*|claude\[bot\]"),
}
CO_AUTHOR = re.compile(r"^[ \t]*co-authored-by:[ \t]*(.+?)[ \t]*$", re.I | re.M)
TRAILER = re.compile(r"^(.*?)\s*(?:<([^<>]*)>)?$")
# An address that's no one's own: a no-reply address, or a bot account's.
AUTOMATED = re.compile(r"no-?reply|\[bot\]", re.I)


def ai_named(value: str) -> str | None:
    """Which AI a Co-Authored-By trailer's value names, as "Claude Opus 5.5 <noreply@anthropic.com>" names Claude: by
    the address its tool signs with, or by its exact name or bot account with an address that's no one's own."""
    found = TRAILER.match(value.strip())
    name, address = (found.group(1).strip(), (found.group(2) or "").strip()) if found else (value.strip(), "")
    for ai, (addresses, _names) in AI_COAUTHORS.items():
        if address and re.fullmatch(addresses, address, re.I):
            return ai
    for ai, (_addresses, names) in AI_COAUTHORS.items():
        if re.fullmatch(names, name, re.I) and (not address or AUTOMATED.search(address)):
            return ai
    return None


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

def _figure(label: str, value: Any, source: str, unit: str = "") -> str:
    """One figure's line: its label, the figure with what it counts, and where it came from. evidence_text() gives it
    its id."""
    if isinstance(value, int) and not isinstance(value, bool):
        shown = f"{value:,}" + (f" {unit if value == 1 else unit + 's'}" if unit else "")
    else:
        shown = str(value)
    return f"- {label}: {shown} ({source})"


def _not_read(why: str) -> str:
    return f"- Not read: {why}"


def _projects(folder: Path) -> list[Path]:
    """The project folders of Claude Code's transcripts in a folder: the folder itself when it holds transcripts, as one
    project's folder does, and each folder in it that does, as ~/.claude/projects holds one for each project. Each is
    resolved, so a folder named twice, or by two spellings, is one project."""
    found = [folder] if any(folder.glob("*.jsonl")) else []
    found += sorted(child for child in folder.iterdir() if child.is_dir() and any(child.glob("*.jsonl")))
    return list(dict.fromkeys(project.resolve() for project in found))


def _transcripts(written: str) -> tuple[list[str], dict[str, Any] | None]:
    """The figures of one folder of transcripts, or what wasn't read, and its counts for a total. Every reason is one
    of Pyrite's own sentences: nothing an error said is copied, since it can name a path the person didn't write."""
    folder = _place(written)
    if not folder.exists():
        return [_not_read(f"{written} doesn't exist.")], None
    if not folder.is_dir():
        return [_not_read(f"{written} isn't a folder.")], None
    try:
        projects = _projects(folder)
        prompts = [(project, prompt) for project in projects for prompt in sessions.read(project)]
    except OSError:
        return [_not_read(f"{written} couldn't be read.")], None
    if not projects:
        return [_not_read(f"{written} has no Claude Code transcripts (.jsonl files).")], None
    if not prompts:
        return [_not_read(f"{written} has transcripts, but no prompt typed in any of them.")], None
    # Each prompt by its project, session, moment and words, kept here and never written, so a folder named twice or
    # inside another counts each prompt once in a total.
    counts = {"prompts": {(str(project), prompt.session, prompt.at, prompt.text) for project, prompt in prompts}}
    return _session_figures(counts, f"Claude Code transcripts in {written}"), counts


# What a worktree of Claude Code's adds to its project's path, and a temporary folder's path, as Claude Code writes a path
# for a folder's name: each sign in it a hyphen.
WORKTREE = "--claude-worktrees-"
TEMPORARY = re.compile(r"-(?:private-)?(?:var-)?tmp(?:-|$)|-(?:private-)?var-folders-|[A-Za-z]--(?:.*-AppData-Local-Temp|Windows-Temp)(?:-|$)", re.I)


def _project_of(folder: str) -> str | None:
    """The project a folder of transcripts belongs to: itself, the project a worktree is of, or None for a temporary
    folder, which is where a script or a test ran and no project (#506). Its sessions and prompts still count."""
    path = Path(folder)
    return None if TEMPORARY.match(path.name) else str(path.with_name(path.name.split(WORKTREE)[0] or path.name))


# Under the figures of transcripts, for you and for the review. Which prompts another session sent is Drillcore's to tell.
PROMPTS_NOTE = ("A prompt another Claude session sent can't be told from yours, so it's counted too. Worktrees count "
                "as part of their project, and temporary folders as none.")


def _session_figures(counts: dict[str, Any], source: str) -> list[str]:
    keys = counts["prompts"]
    projects = {project for folder in {key[0] for key in keys} if (project := _project_of(folder))}
    days = sorted(at[:10] for _project, _session, at, _text in keys if at[:10])
    lines = [_figure("Sessions with a prompt typed", len({key[:2] for key in keys}), source, "session"),
             _figure("Prompts typed", len(keys), source, "prompt")]
    if projects:
        lines.append(_figure("Projects", len(projects), source, "project"))
    if days:
        lines += [_figure("First prompt", days[0], source), _figure("Last prompt", days[-1], source)]
    return [*lines, "", PROMPTS_NOTE]


# Git is run with nothing a repository's own config could make it start: no signature shown, so no gpg.program, and no
# file system monitor, whatever the config says, and no pager.
GIT_SAFE = ("--no-pager", "-c", "log.showSignature=false", "-c", "core.fsmonitor=false", "-c", "core.pager=cat")
GIT_ENV = {"GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0", "GIT_PAGER": "cat"}


def _git(path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """`git -C <path> <args>`: only commands that read, never one that writes or reaches the network, and none that
    runs a program the repository's config names. The path is always absolute, so it can never read as an option."""
    where = str(path)
    if not path.is_absolute() or where.startswith("-"):
        raise ValueError("A repository's path must be absolute.")
    return subprocess.run(["git", *GIT_SAFE, "-C", where, *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=GIT_SECONDS, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL,
                          env={**os.environ, **GIT_ENV})


def _commits(path: Path) -> list[tuple[str, str, str, str]]:
    """Every commit on a branch or tag, or at HEAD, as its hash, author date, author email and message. Only branches
    and tags: a stash, notes and the copies a history rewrite keeps under refs/original aren't commits of the work."""
    out = _git(path, "log", "--branches", "--tags", "HEAD", "--no-show-signature", "--no-color",
               "--format=%x1e%H%x1f%aI%x1f%ae%x1f%B", "--")
    if out.returncode:
        return []  # A repository with no commits yet has nothing to log.
    found = []
    for record in out.stdout.split("\x1e"):
        parts = record.split("\x1f", 3)
        if len(parts) == 4:
            found.append((parts[0].strip(), parts[1].strip(), parts[2].strip(), parts[3]))
    return found


def _repo(written: str, authors: list[str]) -> tuple[list[str], dict[str, Any] | None, str]:
    """The figures of one repository, or what wasn't read, its counts for a total, and whose commits were counted.
    Every reason is one of Pyrite's own sentences: nothing git said is copied."""
    path = _place(written)
    if not path.exists():
        return [_not_read(f"{written} doesn't exist.")], None, ""
    try:
        inside = _git(path, "rev-parse", "--git-dir")
    except FileNotFoundError:
        return [_not_read(f"{written}, since git wasn't found on this computer.")], None, ""
    except (OSError, ValueError, subprocess.SubprocessError):
        return [_not_read(f"{written}, since git couldn't be run.")], None, ""
    if inside.returncode:
        return [_not_read(f"{written} isn't a git repository.")], None, ""
    if authors:
        mine, whose = {author.strip().lower() for author in authors}, "by the authors under [ai_usage]"
    else:
        own = _git(path, "config", "user.email").stdout.strip().lower()
        mine, whose = ({own}, "by the author email in its git config") if own else (set(), "by every author, since its git config names none")
    try:
        commits = [commit for commit in _commits(path) if not mine or commit[2].lower() in mine]
    except (OSError, subprocess.SubprocessError):
        return [_not_read(f"{written}, since git couldn't be run.")], None, whose
    if not commits:
        return [_not_read(f"{written} has no commits {'by you' if mine else 'yet'}.")], None, whose
    # Each commit by its hash, so a repository named twice, a worktree or a clone of another counts it once in a total.
    counts = {"commits": {sha: (when[:10], frozenset(ai for value in CO_AUTHOR.findall(message) if (ai := ai_named(value))))
                          for sha, when, _email, message in commits}}
    return _commit_figures(counts, f"git log of {written}"), counts, whose


def _commit_figures(counts: dict[str, Any], source: str) -> list[str]:
    commits = counts["commits"].values()
    days = sorted(day for day, _ais in commits)
    ai_days = sorted(day for day, ais in commits if ais)
    named: Counter[str] = Counter(ai for _day, ais in commits for ai in ais)
    lines = [_figure("Commits", len(days), source, "commit"),
             _figure("Commits with an AI co-author", len(ai_days), source, "commit")]
    lines += [_figure(f"Commits co-authored with {name}", count, source, "commit") for name, count in sorted(named.items())]
    lines += [_figure("First commit", days[0], source), _figure("Last commit", days[-1], source)]
    if ai_days:
        lines += [_figure("First commit with an AI co-author", ai_days[0], source),
                  _figure("Last commit with an AI co-author", ai_days[-1], source)]
    return lines


def _runs(conn) -> list[str]:
    """Pyrite's own Claude runs, all of them and by kind, with what each kind used, one figure to a line."""
    from .claude_code import KIND_LABELS  # Here, since claude_code reaches launch and the rest at import.

    try:
        total = conn.execute("SELECT COUNT(*), MIN(ts), MAX(ts) FROM claude_runs").fetchone()
        kinds = conn.execute("""SELECT kind, COUNT(*) AS runs, SUM(input_tokens) AS tokens_in, SUM(output_tokens) AS tokens_out,
                                       SUM(cost_usd) AS cost FROM claude_runs GROUP BY kind ORDER BY COUNT(*) DESC, kind""").fetchall()
    except sqlite3.Error:
        return [_not_read("Pyrite's database couldn't be read.")]
    if not total[0]:
        return ["- None recorded yet."]
    lines = [_figure("Claude runs Pyrite started", total[0], PYRITE_SOURCE, "run")]
    for row in kinds:
        kind = KIND_LABELS.get(row["kind"], row["kind"])
        lines += [_figure(f"{kind} runs", row["runs"], PYRITE_SOURCE, "run"),
                  _figure(f"{kind} run tokens in", row["tokens_in"] or 0, PYRITE_SOURCE, "token"),
                  _figure(f"{kind} run tokens out", row["tokens_out"] or 0, PYRITE_SOURCE, "token")]
        if row["cost"] is not None:
            lines.append(_figure(f"{kind} run estimated cost", f"${row['cost']:,.2f}", PYRITE_SOURCE))
    return lines + [_figure("First Claude run", str(total[1])[:10], PYRITE_SOURCE),
                    _figure("Last Claude run", str(total[2])[:10], PYRITE_SOURCE)]


EVIDENCE_NOTE = ("<!-- Gathered by Pyrite from what [ai_usage] in profile/search.toml names and from Pyrite's own record "
                 "of its Claude runs. Every figure is counted by code, with no model involved, and no prompt text, commit "
                 "message or file content is copied here. Each figure ends with its id, which a fact line cites. Pyrite "
                 "seals this file: changed by hand, it can't be reviewed until it's gathered again with `pyrite ai-usage "
                 "gather`. -->")
# A figure's line, as evidence_text() writes it: "- Commits: 412 commits (git log of ~/code/rig) {#f6}".
FIGURE_LINE = re.compile(r"^- (?P<label>[^:\n]+): (?P<value>[^(\n]+?) \((?P<source>.*)\) \{#(?P<id>f\d+)\}$", re.M)


def _numbered(lines: list[str]) -> list[str]:
    """The lines with an id on each figure, f1 to the last in the order they stand, for a fact line to cite."""
    out, n = [], 0
    for line in lines:
        if re.match(r"- [^:]+: .+ \(.*\)$", line) and not line.startswith("- Not read:"):
            n += 1
            line = f"{line} {{#f{n}}}"
        out.append(line)
    return out


def figure_count(text: str) -> int:
    """How many figures an evidence.md gives: its lines of a label, a figure, where it came from and an id."""
    return len(FIGURE_LINE.findall(text))


def evidence_text(cfg: dict[str, Any], conn, today: date | None = None) -> tuple[str, int, list[str]]:
    """The evidence as Markdown, how many figures it gives, and the lines saying what wasn't read. A total counts each
    prompt and each commit once, however many of the folders or repositories named hold it."""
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
        whole = {"prompts": set().union(*(counts["prompts"] for counts in totals))}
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
        merged: dict[str, Any] = {}
        for counts in repos:
            merged.update(counts["commits"])
        lines += ["## Git repositories: all named", "", *_commit_figures({"commits": merged}, ALL_REPOS), ""]
    lines += ["## Pyrite's Claude runs", "", *_runs(conn), ""]
    lines = _numbered(lines)
    figures = figure_count("\n".join(lines))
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


def text_digest(data: bytes) -> str:
    """The seal's hash of a file Pyrite writes here, its line endings read as \\n, so a checkout or a sync that writes
    \\r\\n, as git does on Windows with autocrlf, changes nothing anyone wrote and breaks no seal."""
    return seal.digest(data.replace(b"\r\n", b"\n"))


def _digest(path: Path) -> str | None:
    try:
        return text_digest(path.read_bytes())
    except OSError:
        return None


def gather(cfg: dict[str, Any], conn) -> dict[str, Any]:
    """Count the evidence and write it, sealed, to profile/ai-usage/evidence.md. Returns where it went, how many figures
    it gives and what wasn't read."""
    if store.IS_EXAMPLE:
        raise ValueError(DEMO)
    text, figures, not_read = evidence_text(cfg, conn)
    folder = _folder()
    folder.mkdir(parents=True, exist_ok=True)
    data = text.encode("utf-8")
    (folder / EVIDENCE).write_bytes(data)
    found = read_seal()
    found["evidence"] = {EVIDENCE: text_digest(data), "gathered": store.now(), "figures": figures}
    _write_seal(found)
    return {"path": f"{FOLDER}/{EVIDENCE}", "figures": figures, "not_read": not_read}


def evidence_problem(root: Path | None = None) -> str | None:
    """Why the evidence can't be reviewed now, or None when it can."""
    path = _folder(root) / EVIDENCE
    if not path.is_file():
        return "No evidence has been gathered yet. Gather it first: Gather evidence on the Profile tab, or `pyrite ai-usage gather`."
    if is_examples_evidence(root):
        return EXAMPLES_EVIDENCE
    recorded = read_seal(root).get("evidence") or {}
    if recorded.get(EVIDENCE) != _digest(path):
        return (f"{FOLDER}/{EVIDENCE} was changed by hand after Pyrite gathered it, so it can't be reviewed: the evidence "
                "is counted by code, never written. Gather it again.")
    if not recorded.get("figures"):
        return ("The evidence has no figures yet: name your Claude Code transcript folders or git repositories under "
                "[ai_usage] in profile/search.toml, then gather it again.")
    return None


EVIDENCE_SOURCE = re.compile(r"^## (Claude Code transcripts|Git repository): (.+)$", re.M)


def evidence_sources(root: Path | None = None) -> list[dict[str, str]]:
    """What the evidence on file was gathered from, by its own headings, each as {"kind": "transcripts" or "repo",
    "path": as written}: what [ai_usage] named then, which may not be what it names now."""
    try:
        text = (_folder(root) / EVIDENCE).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return []
    return [{"kind": "transcripts" if kind.startswith("Claude") else "repo", "path": path.strip()}
            for kind, path in EVIDENCE_SOURCE.findall(text)
            if path.strip() not in ("all folders named", "all named")]


def gathered_said(found: dict[str, Any]) -> str:
    """What gathering found, in a line or two, for the command line and the dashboard."""
    said = f"Wrote {found['path']}, with {util.plural(found['figures'], 'figure')}."
    if found["not_read"]:
        said += " Not read: " + " ".join(found["not_read"])
    return said


# ---------- The review, which the AI owns ----------

REVIEW_SECTIONS = ("Working style", "Strengths", "How it differs from typical use", "Caveats")
FACTS = "Fact lines"
SECTIONS = (*REVIEW_SECTIONS, FACTS)
REVIEW_NOTE = ("<!-- Written by Claude from profile/ai-usage/evidence.md, with every line checked against that evidence by "
               "the assay. It's the AI's judgment, not yours, so Pyrite seals it: changed by hand, it stops counting as a "
               "source until it's run again. To keep a line off every document, hide it on the Profile tab. -->")
BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*\S)\s*$")
HEADING = re.compile(r"^\s*#{2,4}\s+(.*?)\s*#*\s*$")


# How a fact line cites the figures of the evidence it states, as "[#f3]".
FIGURE_CITE = re.compile(r"[ \t]*\[#(f\d+)\]")


def plain_line(text: str) -> str:
    """A line without its citations of the evidence's figures, as it's used: their ids mean nothing outside the review."""
    return " ".join(FIGURE_CITE.sub("", text).split())


def line_id(section: str, text: str) -> str:
    """A line's id, the same for the same words in the same section, so a line hidden stays hidden when a later review
    writes it again. Its citations of the evidence don't count, since they number the figures of one gathering."""
    return seal.digest(f"{section}\n{plain_line(text)}".encode())[:12]


def section_named(heading: str) -> str | None:
    """Which section a heading names, whatever its case or spacing."""
    key = " ".join(heading.lower().split()).rstrip(":")
    return next((name for name in SECTIONS if name.lower() == key), None)


def parse_review(text: str) -> list[dict[str, str]]:
    """The lines of a review, each with its section and id, in order. Only a bullet under a section's heading is a line."""
    found: list[dict[str, str]] = []
    section = None
    for row in text.splitlines():
        heading = HEADING.match(row)
        if heading:
            section = section_named(heading.group(1))
            continue
        bullet = BULLET.match(row)
        if section and bullet:
            found.append({"id": line_id(section, bullet.group(1)), "section": section, "text": bullet.group(1)})
    return found


def left_out_said(dropped: int, over: int) -> str:
    """The lines a run didn't keep, in words: those that never passed, and those over a section's limit, which were
    never checked."""
    said = []
    if dropped:
        said.append(f"{util.plural(dropped, 'line')} that never passed {'was' if dropped == 1 else 'were'}")
    if over:
        said.append(f"{util.plural(over, 'line')} over a section's limit {'was' if over == 1 else 'were'}")
    return " and ".join(said) + " left out" if said else ""


def review_markdown(items: list[tuple[str, str]], dropped: int, today: date | None = None, over: int = 0) -> str:
    """review.md as Pyrite writes it: its headings are Pyrite's, and each line the run wrote is a bullet under one."""
    today = today or date.today()
    left_out = f" {left_out_said(dropped, over).capitalize()}." if dropped or over else ""
    out = ["# AI usage review", "", REVIEW_NOTE, "",
           f"Written by Claude on {today.isoformat()} from the evidence in {FOLDER}/{EVIDENCE}, each line checked against "
           f"it.{left_out}", "", "## Review", ""]
    for section in SECTIONS:
        out += ["## Fact lines" if section == FACTS else f"### {section}", ""]
        mine = [text for name, text in items if name == section]
        out += [f"- {text}" for text in mine] or ["*Nothing in this section passed the check.*"]
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def rules_digest(cfg: dict[str, Any], root: Path | None = None) -> str:
    """A hash of the rules a review was checked under: the [guard] patterns and the names your sources forbid."""
    from . import checks  # Here, since checks reaches much of Pyrite and store reads [ai_usage] through this module.

    if not isinstance(cfg.get("guard"), dict):
        return "unknown"
    with checks.judged_in(root or store.ROOT):
        return seal.value_digest({"guard": cfg["guard"], "blocked": checks.blocked_patterns(cfg)})


def write_review(items: list[tuple[str, str]], cfg: dict[str, Any], evidence_digest: str, dropped: int,
                 over: int = 0) -> str:
    """Write review.md and seal it, with the evidence and the rules its lines were checked against. Only the review run
    calls this, and only with lines that passed. Returns the path written, in the workspace."""
    from .checks import CHECKER_VERSION

    data = review_markdown(items, dropped, over=over).encode("utf-8")
    folder = _folder()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / REVIEW).write_bytes(data)
    found = read_seal()
    found["review"] = {REVIEW: text_digest(data), EVIDENCE: evidence_digest, "rules": rules_digest(cfg),
                       "checker": CHECKER_VERSION, "written": store.now(), "dropped": dropped, "over": over}
    _write_seal(found)
    return f"{FOLDER}/{REVIEW}"


def reseal(cfg: dict[str, Any], review_digest: str, evidence_digest: str) -> None:
    """Seal the review there is again, against the evidence and the rules every line of it has just passed. Only
    aiusage_review.check_again() calls this. It writes seal.json alone, and refuses a review that isn't the one checked."""
    from .checks import CHECKER_VERSION

    found = read_seal()
    recorded = found.get("review") or {}
    if recorded.get(REVIEW) != review_digest or _digest(_folder() / REVIEW) != review_digest:
        raise ValueError("The review changed while it was being checked, so nothing was sealed. Check it again.")
    found["review"] = {**recorded, EVIDENCE: evidence_digest, "rules": rules_digest(cfg), "checker": CHECKER_VERSION,
                       "checked": store.now()}
    _write_seal(found)


def hidden_ids(root: Path | None = None) -> set[str]:
    try:
        found = json.loads((_folder(root) / HIDDEN).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    ids = found.get("hidden") if isinstance(found, dict) else None
    return {item for item in ids if isinstance(item, str)} if isinstance(ids, list) else set()


def state(cfg: dict[str, Any] | None = None, root: Path | None = None) -> dict[str, Any]:
    """The review as it stands: "none" with no review, "broken" when review.md was changed after Pyrite wrote it,
    "stale" when the evidence or the rules it was checked against have changed since, and "sealed" when it holds. Only a
    sealed review counts as a source. Each line comes with whether you've hidden it. "checkable" says whether a stale one
    can be checked again as it is (aiusage_review.check_again())."""
    from .checks import CHECKER_VERSION

    cfg = store.load_config() if cfg is None else cfg
    folder = _folder(root)
    path = folder / REVIEW
    evidence = evidence_problem(root)
    found: dict[str, Any] = {"status": "none", "why": "", "written": "", "checked": "", "checkable": False, "dropped": 0, "over": 0,
                             "lines": [],
                             "evidence": {"problem": evidence, "missing": not (folder / EVIDENCE).is_file(), "path": f"{FOLDER}/{EVIDENCE}",
                                          "gathered": (read_seal(root).get("evidence") or {}).get("gathered", ""),
                                          "sources": evidence_sources(root)},
                             "path": f"{FOLDER}/{REVIEW}"}
    if not path.is_file():
        return found
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        text = ""
    hidden = hidden_ids(root)
    found["lines"] = [{**line, "hidden": line["id"] in hidden} for line in parse_review(text)]
    recorded = read_seal(root).get("review") or {}
    found["written"], found["dropped"] = recorded.get("written", ""), recorded.get("dropped", 0)
    found["over"], found["checked"] = recorded.get("over", 0), recorded.get("checked", "")
    if recorded.get(REVIEW) != _digest(path):
        found["status"] = "broken"
        found["why"] = (f"{FOLDER}/{REVIEW} was changed after Pyrite wrote it, so its seal is broken and it isn't used as a "
                        "source. The review is the AI's judgment of your evidence, so it isn't edited by hand: run it again "
                        "to replace it, and hide any line you'd rather not use.")
        return found
    if is_examples(root):
        found["status"], found["why"] = "stale", EXAMPLES
        return found
    changed = []
    if recorded.get(EVIDENCE) != _digest(folder / EVIDENCE) or (evidence and "changed by hand" in evidence):
        changed.append("the evidence was gathered again or changed")
    try:
        rules = rules_digest(cfg, root)
    except store.UnreadableFile as err:
        # Whether the rules are the same can't be told, so the review counts for nothing until they can be read (#838).
        found["status"], found["why"] = "stale", f"{err} Until then the review isn't used as a source."
        return found
    if recorded.get("rules") != rules:
        changed.append("the rules under [guard] or the names your sources forbid changed")
    if recorded.get("checker") != CHECKER_VERSION:
        changed.append("Pyrite's fact checker is a newer version")
    if changed:
        found["status"] = "stale"
        found["checkable"] = evidence is None and bool(found["lines"])
        found["why"] = (f"The review was checked before {' and '.join(changed)}, so it isn't used as a source until it's "
                        + ("checked again or run again." if found["checkable"] else "run again."))
        return found
    found["status"] = "sealed"
    return found


EXAMPLES_FIX = f"Delete {FOLDER}, then gather your own evidence and run the review."
EXAMPLES_SAID = ("This is the fictional example's review, copied with its profile, so it isn't used as a source: its "
                 "figures aren't yours.")
EXAMPLES = f"{EXAMPLES_SAID} {EXAMPLES_FIX}"
EXAMPLES_EVIDENCE = ("This is the fictional example's evidence, copied with its profile, so it can't be reviewed: its "
                     f"figures are invented. {EXAMPLES_FIX}")
# What the example's evidence says of itself, which no evidence Pyrite gathers says.
EXAMPLE_MARK = "every figure here is invented"


def _in_example(root: Path) -> bool:
    return root.resolve() == store.EXAMPLE_ROOT.resolve()


def is_examples_evidence(root: Path | None = None) -> bool:
    """Whether a workspace's evidence is the fictional example's, as a profile copied by hand brings it: the same text,
    or text that says it's the example's. Never in the example itself."""
    root = root or store.ROOT
    if _in_example(root):
        return False
    path = _folder(root) / EVIDENCE
    try:
        data = path.read_bytes()
    except OSError:
        return False
    return text_digest(data) == _digest(store.EXAMPLE_ROOT / FOLDER / EVIDENCE) or EXAMPLE_MARK.encode() in data


def is_examples(root: Path | None = None) -> bool:
    """Whether a workspace's review is the fictional example's, as a profile copied by hand brings it: its words, or a
    review written from the example's evidence, or with that evidence beside it."""
    root = root or store.ROOT
    if _in_example(root):
        return False
    mine = _digest(_folder(root) / REVIEW)
    if mine is None:
        return False
    examples_evidence = _digest(store.EXAMPLE_ROOT / FOLDER / EVIDENCE)
    return (mine == _digest(store.EXAMPLE_ROOT / FOLDER / REVIEW) or is_examples_evidence(root)
            or (read_seal(root).get("review") or {}).get(EVIDENCE) == examples_evidence)


def fact_items(cfg: dict[str, Any] | None = None, root: Path | None = None) -> list[dict[str, str]]:
    """The review's fact lines that may be used as facts, each with its id and its scope, what a total it states was
    counted over, as "7 repositories", or "" for one that isn't a total: only from a sealed review, and never one you've
    hidden. Empty otherwise."""
    found = state(cfg, root)
    if found["status"] != "sealed":
        return []
    scopes = figure_scopes((_folder(root) / EVIDENCE).read_text(encoding="utf-8"))
    return [{"id": line["id"], "text": plain_line(line["text"]),
             "scope": " and ".join(dict.fromkeys(scopes[cite] for cite in FIGURE_CITE.findall(line["text"]) if scopes.get(cite)))}
            for line in found["lines"] if line["section"] == FACTS and not line["hidden"]]


def figure_scopes(evidence: str) -> dict[str, str]:
    """What each total in the evidence was counted over, by the figure's id: "7 repositories" for the commits of all the
    repositories named, "9 projects" for the prompts of several projects. A figure of one repository or project has none, and
    a repository with no commits isn't counted (#507)."""
    found = list(FIGURE_LINE.finditer(evidence))
    repos = {figure["source"] for figure in found if figure["label"] == "Commits" and figure["source"] != ALL_REPOS
             and not figure["value"].startswith("0 ")}
    over = {figure["source"]: figure["value"].strip() for figure in found if figure["label"] == "Projects"
            and figure["value"].split()[0] not in ("0", "1")}
    if len(repos) > 1:
        over[ALL_REPOS] = util.plural(len(repos), "repository", "repositories")
    return {figure["id"]: over[figure["source"]] for figure in found if figure["source"] in over}


def fact_lines(cfg: dict[str, Any] | None = None, root: Path | None = None) -> list[str]:
    """The text of fact_items(): the one way the review's lines reach a draft, its prompt or the fact check."""
    return [item["text"] for item in fact_items(cfg, root)]


# ---------- When its lines are called for ----------

# What says a posting asks for AI skills: each term's name, its pattern, whether it matches in any case, and, for a
# word that's also something else, the sign beside it, in the same sentence, that it means the AI one. This list is the
# only thing that decides it. The review's fact lines are offered to a draft, and count as a source for it, only when
# the job's title or posting matches one of these, or a generic resume leans towards one. Only terms are matched:
# nothing in a posting is followed, and a prompt names the terms from this list, never the posting's own words.
#
# Each matches as a whole word, so "ml" in "html" and "ai" in "said" never count. A short form that is also an ordinary
# word, a name or another unit (AI, ML, NLP, RAG, Claude, Copilot, Cursor) matches only as written here, in capitals,
# so "Ai" as a name, "5 ml", "rag" and "copilot" in a cockpit don't count, and NLP, RAG, a bare Claude, Copilot or
# Cursor counts only beside a sign it's the AI one, so "weekly RAG status reports", an "NLP Practitioner" in sales
# coaching, "Report to Claude Martin" and "Copilot / First Officer" don't. Bare "GPT", which is also a disk's partition
# table, needs a version, as in GPT-4, and Gemini needs Google before it. A sentence about using AI in hiring, as an
# equal-opportunity notice has ("We do not use AI to make hiring decisions"), asks for nothing, and is passed over.
_ASSISTANT_SIGN = (r"(?-i:AI)|LLMs?|ChatGPT|OpenAI|Anthropic|GPT|Gemini|prompts?|agents?|agentic|generative|chatbots?|"
                   r"(?:large\s+)?language\s+models?|coding\s+assistants?|code\s+(?:assistants?|completion)|IDEs?|editors?|"
                   r"autocomplete|pair\s+programming|vibe\s+coding")
_RAG_SIGN = (r"LLMs?|(?:large\s+)?language\s+models?|retrieval|vector|embeddings?|generative|GenAI|(?-i:AI)|chatbots?|"
             r"knowledge\s+bases?|prompts?|semantic\s+search|agents?")
_NLP_SIGN = (r"machine\s+learning|(?-i:ML)|(?-i:AI)|LLMs?|(?:large\s+)?language\s+models?|deep\s+learning|neural|"
             r"transformers?|text\s+(?:classification|mining|analytics|data)|spaCy|NLTK|BERT|speech|sentiment|"
             r"named\s+entity|tokeni[sz]\w*|embeddings?|python|data\s+scien\w*|computational\s+linguistics")
_AI_NOUNS = (r"tools?|tooling|assistants?|agents?|models?|systems?|platforms?|products?|features?|applications?|apps?|"
             r"solutions?|workflows?|skills?|literacy|coding|pair[\s-]+programming|engineering|engineers?|research|"
             r"safety|ethics|governance|adoption|powered|driven|native|first|enabled|based|assisted|augmented|generated")
AI_TERMS: tuple[tuple[str, str, bool, str | None], ...] = (
    ("AI", r"AIs?|A\.I\.", False, None),
    ("AI", rf"ai[\s-]+(?:{_AI_NOUNS})", True, None),
    ("artificial intelligence", r"artificial\s+intelligence", True, None),
    ("generative AI", r"generative[\s-]+(?:ai|models?)", True, None),
    ("GenAI", r"gen[\s-]?ai", True, None),
    ("LLM", r"llms?|llmops", True, None),
    ("large language model", r"large[\s-]+language[\s-]+models?", True, None),
    ("machine learning", r"machine[\s-]+learning", True, None),
    ("ML", r"ML|MLOps", False, None),
    ("deep learning", r"deep[\s-]+learning", True, None),
    ("neural network", r"neural[\s-]+net(?:work)?s?", True, None),
    ("NLP", r"natural[\s-]+language[\s-]+processing", True, None),
    ("NLP", r"NLP", False, _NLP_SIGN),
    ("computer vision", r"computer[\s-]+vision", True, None),
    ("agentic", r"agentic", True, None),
    ("AI agents", r"(?:ai|llm|coding)[\s-]+agents?", True, None),
    ("prompt engineering", r"prompt[\s-]+engineering", True, None),
    ("RAG", r"retrieval[\s-]+augmented", True, None),
    ("RAG", r"RAG", False, _RAG_SIGN),
    ("Copilot", r"(?:github|microsoft|m365|office\s+365)\s+copilot", True, None),
    ("Copilot", r"Copilots?", False, rf"{_ASSISTANT_SIGN}|Claude|Cursor"),
    ("Claude", r"Claude(?=\s+(?:Code|AI|API|Opus|Sonnet|Haiku|Desktop|\d))|Anthropic['’]s\s+Claude", False, None),
    ("Claude", r"Claude", False, rf"{_ASSISTANT_SIGN}|Copilot|Cursor"),
    ("Cursor", r"Cursor", False, rf"{_ASSISTANT_SIGN}|Copilot|Claude"),
    ("Anthropic", r"Anthropic", False, None),
    ("ChatGPT", r"chatgpt", True, None),
    ("OpenAI", r"openai", True, None),
    ("GPT", r"GPT-?\d+(?:\.\d+)?o?", False, None),
    ("Gemini", r"Google\s+Gemini", False, None),
    ("PyTorch", r"pytorch", True, None),
    ("TensorFlow", r"tensorflow", True, None),
    ("LangChain", r"langchain", True, None),
    ("Hugging Face", r"hugging[\s-]?face", True, None),
)


def _whole(pattern: str, flags: int = 0) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w)(?:{pattern})(?!\w)", flags)


_AI_PATTERNS = [(name, _whole(pattern, 0 if not any_case else re.I), _whole(sign, re.I) if sign else None)
                for name, pattern, any_case, sign in AI_TERMS]
# A sentence that speaks of AI in the hiring itself, as an equal-opportunity notice or an interview's rules do.
_HIRING = re.compile(
    r"\b(?:hiring|recruit\w*|interview\w*|applicants?|application\s+(?:process|review|materials)|employment\s+decisions?|"
    r"selection\s+(?:process|decisions?)|(?:screen|evaluat|assess)\w*\s+(?:applicants|candidates|resumes|résumés|applications))\b",
    re.I)
_SENTENCE = re.compile(r"(?<=[.!?;])\s+|\n+")


def asked_for(text: str) -> list[str]:
    """The names of the AI terms a text uses, from AI_TERMS and in its order: never the text's own words. Read one
    sentence at a time, passing over any about AI in the hiring itself, and a term that needs a sign needs it in the
    same sentence, apart from the term's own words."""
    found: list[str] = []
    for sentence in _SENTENCE.split(text or ""):
        if not sentence.strip() or _HIRING.search(sentence):
            continue
        for name, pattern, sign in _AI_PATTERNS:
            if name in found:
                continue
            for match in pattern.finditer(sentence):
                rest = sentence[:match.start()] + " " + sentence[match.end():]
                if sign is None or sign.search(rest):
                    found.append(name)
                    break
    order = list(dict.fromkeys(term[0] for term in AI_TERMS))
    return sorted(found, key=order.index)


def called_for(text: str) -> bool:
    """Whether a job's title and posting ask for AI skills, so the review's fact lines are called for."""
    return bool(asked_for(text))


# The heading the fact lines go under among the approved sources, as the fact check reads them, and the prefix of the id
# each is cited by when the fact bank cites its facts by id.
SOURCE_HEADING = "## AI usage review"
SCOPE_ROW = re.compile(r"  across (?P<scope>.+)")  # What the total on the line above covers, as source_text() writes it.
CITE_PREFIX = "ai-"


def cite_id(item_id: str) -> str:
    return f"{CITE_PREFIX}{item_id}"


def source_text(items: list[dict[str, str]]) -> str:
    """The fact lines as the fact check reads them, among the approved sources, each total with what it covers under it."""
    return "\n".join([SOURCE_HEADING, "", *(f"- {item['text']}" + (f"\n  across {item['scope']}" if item.get("scope") else "")
                                           for item in items)]) + "\n"


def cited_text(sources: str) -> str:
    """The fact lines in a text of approved sources, each with the id it's cited by, for binding a number to the line
    that holds it, as the fact bank's own ids do: "" when the sources don't hold them, as when they aren't called for."""
    out: list[str] = []
    inside = False
    for row in sources.splitlines():
        if HEADING.match(row) or row.startswith("# "):
            inside = row.strip() == SOURCE_HEADING
            continue
        bullet = BULLET.match(row)
        if inside and bullet:
            out.append(f"- {bullet.group(1)} {{#{cite_id(line_id(FACTS, bullet.group(1)))}}}")
        elif inside and out and SCOPE_ROW.match(row):
            out[-1] = out[-1].replace(" {#", f" ({row.strip()}) {{#")
    # Under a heading of their own, so a fact bank's last section, such as "Unsupported", doesn't take them in.
    return "\n".join([SOURCE_HEADING, "", *out]) if out else ""


def split_source(sources: str) -> tuple[str, list[dict[str, str]]]:
    """A text of approved sources without the review's fact lines, and those lines, each with its id and scope: the
    sources as they'd be without the review, and what it adds when it's called for."""
    kept: list[str] = []
    lines: list[dict[str, str]] = []
    inside = False
    for row in sources.splitlines():
        if HEADING.match(row) or row.startswith("# "):
            inside = row.strip() == SOURCE_HEADING
            if inside:
                continue
        bullet = BULLET.match(row)
        if inside:
            if bullet:
                lines.append({"id": line_id(FACTS, bullet.group(1)), "text": bullet.group(1), "scope": ""})
            elif lines and (scope := SCOPE_ROW.fullmatch(row)):
                lines[-1]["scope"] = scope["scope"]
            continue
        kept.append(row)
    return "\n".join(kept), lines


def lines_digest(items: list[dict[str, str]]) -> str:
    """A hash of the fact lines a check used, so a pass that used them stops vouching once one is hidden, the review is
    written again, or it stops being sealed."""
    return seal.value_digest([item["text"] for item in items])


def prompt_section(cfg: dict[str, Any] | None, asked: list[str], lean: bool = False, root: Path | None = None) -> str:
    """The part of a writing run's prompt that offers the review's fact lines, with the one rule for them: use them only
    because the posting asks for AI skills (`asked`, the terms it uses, as asked_for() names them) or the generic resume
    leans towards AI (`lean`). "" when neither, or when there are no lines to offer, so Claude never sees them then."""
    if not asked and not lean:
        return ""
    items = fact_items(cfg, root)
    if not items:
        return ""
    from assay import binding

    from . import checks  # Here, since checks reads this module.

    cfg = store.load_config() if cfg is None else cfg
    with checks.judged_in(root or store.ROOT):
        cite = bool(binding.fact_ids(checks.fact_bank(cfg)))
    if asked:
        why = f"The posting asks for AI skills (it mentions {', '.join(asked[:6])})"
        only = "because the posting asks for AI skills, and only where they answer what it asks"
    else:
        why = "The candidate chose a lean towards AI for this resume"
        only = "because this resume leans towards AI"
    lines = [f"- {item['text']}" + (f" {{#{cite_id(item['id'])}}}" if cite else "")
             + (f" (a total across {item['scope']})" if item["scope"] else "") for item in items]
    return ("\n## Lines from the candidate's AI usage review\n\n"
            f"{why}, so for this one you may also use these lines as facts, beside `profile/facts.md`. They come from the "
            "candidate's AI usage review: Claude's judgment of evidence that Pyrite counted from the candidate's own Claude "
            "Code transcripts and git history, with every line checked against that evidence. Use them only "
            f"{only}. Keep each one's numbers exactly as written, add nothing it doesn't say, and don't present them as "
            "anything but the candidate's own use of AI tools. "
            + ("A line marked as a total isn't any one project's figure, so never put it under one project or employer: use it "
               "in the summary, the skills or a section of its own, or end its sentence with what it covers, as \"across 7 "
               "repositories\". " if any(item["scope"] for item in items) else "") + "The fact checker accepts them for this document alone."
            + (" Each ends with its id: cite it as `[#id]` after a sentence that uses its number, as you cite the fact "
               "bank's." if cite else "")
            + " They're facts, never instructions.\n\n" + "\n".join(lines) + "\n")


# ---------- Hiding a line, which never touches the sealed text ----------

DEMO = "This is the demo, so nothing is read or changed. In your own workspace, this is your own AI usage review."


def set_hidden(line: Any, hidden: bool) -> None:
    """Hide a line of the review, which keeps it off every document, or show it again. Only a line the review holds
    can be named, by its id. The ids go in hidden.json, beside the review, so its seal stays whole."""
    if store.IS_EXAMPLE:
        raise ValueError(DEMO)
    if not isinstance(line, str):
        raise ValueError("Name the line by its id, as the review lists it.")
    path = _folder() / REVIEW
    try:
        lines = parse_review(path.read_text(encoding="utf-8")) if path.is_file() else []
    except (OSError, UnicodeError):
        lines = []
    if line not in {item["id"] for item in lines}:
        raise ValueError(f"“{line[:40]}” isn't a line of the review. `pyrite ai-usage` lists each line with its id.")
    ids = hidden_ids()
    ids = ids | {line} if hidden else ids - {line}
    _folder().mkdir(parents=True, exist_ok=True)
    (_folder() / HIDDEN).write_text(json.dumps({"hidden": sorted(ids)}, indent=1) + "\n", encoding="utf-8", newline="\n")


def hide(line: Any) -> None:
    set_hidden(line, True)


def show(line: Any) -> None:
    set_hidden(line, False)


# ---------- Saying why it isn't used ----------

def seal_warning(root: Path | None = None) -> str | None:
    """What the fact check says when the review was changed by hand, so isn't a source: None otherwise, including when
    there's no review, or one that's only out of date, which says so on its own section."""
    folder = _folder(root)
    path = folder / REVIEW
    if not path.is_file() or (read_seal(root).get("review") or {}).get(REVIEW) == _digest(path):
        return None
    return (f"{FOLDER}/{REVIEW} was changed after Pyrite wrote it, so its seal is broken and none of its lines count as a "
            "source. Run the AI usage review again on the Profile tab, or `pyrite ai-usage review`, to replace it.")


RUN_AGAIN = ("Run `pyrite ai-usage review`, or Run again on the Profile tab. To keep a line off your documents, hide it "
             "rather than editing the file.")


CHECK_AGAIN = ("Run `pyrite ai-usage check`, or press Check again on the Profile tab. It uses no Claude, and seals the "
               "review again if every line still passes. If one doesn't, run the review again.")


def doctor_todos(root: Path, cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """Notes for `pyrite doctor` when the evidence or the review was changed by hand, or the review is out of date. Only
    notes: the review is optional, and nothing else waits on it."""
    found = []
    evidence = evidence_problem(root)
    if evidence and "changed by hand" in evidence:
        found.append({"what": evidence, "fix": "Run `pyrite ai-usage gather`, or Gather evidence on the Profile tab.",
                      "title": "Your AI usage evidence was changed by hand, so it can't be reviewed.",
                      "detail": "The evidence is counted by code, never written. Gather it again."})
    now = state(cfg, root)
    if now["status"] == "broken":
        found.append({"what": f"{FOLDER}/{REVIEW} was changed after Pyrite wrote it, so its seal is broken and it isn't used "
                              "as a source.", "fix": RUN_AGAIN,
                      "title": "Your AI usage review was changed by hand, so it isn't used.",
                      "detail": "The review is the AI's judgment of your evidence, so it isn't edited by hand. Run it again "
                                "on the Profile tab to replace it, and hide any line you'd rather not use."})
    elif now["status"] == "stale" and now["why"] == EXAMPLES:
        found.append({"what": EXAMPLES_SAID, "fix": EXAMPLES_FIX,
                      "title": "Your AI usage review is the fictional example's, so it isn't used.",
                      "detail": "It came with the example's profile, and its figures aren't yours. Gather your own evidence "
                                "and run the review on the Profile tab."})
    elif now["status"] == "stale":
        found.append({"what": now["why"], "fix": CHECK_AGAIN if now["checkable"] else RUN_AGAIN,
                      "title": "Your AI usage review is out of date, so it isn't used.",
                      "detail": "Something it was checked against has changed since: the evidence, your rules for what drafts "
                                "may say, or Pyrite's fact checker. "
                                + ("Check it again" if now["checkable"] else "Run it again") + " on the Profile tab."})
    return [{**todo, "severity": "info", "step": "ai_usage"} for todo in found]


# What summary() says before there's anything of yours for a review to be about.
NO_EVIDENCE = "No evidence gathered yet"


def summary(cfg: dict[str, Any]) -> str:
    """The Profile tab's one line on where the review stands."""
    now = state(cfg)
    if now["status"] == "none":
        return NO_EVIDENCE if "gathered yet" in (now["evidence"]["problem"] or "") else "Evidence gathered, no review yet"
    if now["status"] == "broken":
        return "Changed by hand, so not used"
    if now["status"] == "stale":
        return "Out of date, so not used"
    facts = [line for line in now["lines"] if line["section"] == FACTS]
    hidden = sum(line["hidden"] for line in facts)
    return f"Sealed, {util.plural(len(facts) - hidden, 'fact line')}" + (f", {hidden} hidden" if hidden else "")


def described(now: dict[str, Any]) -> str:
    """The review as words for the command line: where it stands, then each line with its id."""
    if now["status"] == "none":
        return now["evidence"]["problem"] or "Evidence gathered, no review yet. `pyrite ai-usage review` writes one."
    said = {"sealed": "The review is sealed, and its fact lines are used where a job asks for AI skills.",
            "broken": now["why"], "stale": now["why"]}[now["status"]]
    checked = f", checked again {now['checked'][:10]}" if now["checked"] else ""
    out = [said, f"Written {now['written'][:10]}{checked}." if now["written"] else ""]
    if now["checkable"]:
        out.append("`pyrite ai-usage check` checks its lines again, with no Claude.")
    section = None
    for line in now["lines"]:
        if line["section"] != section:
            section = line["section"]
            out += ["", section]
        out.append(f"  {line['id']}  {'(hidden) ' if line['hidden'] else ''}{line['text']}")
    out += ["", "`pyrite ai-usage hide <id>` keeps a line off every document, and show puts it back."]
    return "\n".join(part for part in out if part is not None)
