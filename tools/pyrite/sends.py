"""What each Claude run sends, and to whom, said before you start one (#542).

Every question that starts a Claude run, and the line beside each button that starts one without asking, says what the
run sends, in these words. Help's "What leaves this computer" page (docs/privacy.md) says the same words, and
test_sends holds each sentence to the prompt its run builds: a file the prompt carries is named, and one it doesn't
carry isn't. So a change to what a prompt carries fails a test until the sentence and the page say so.

A run that starts in the workspace also carries what Claude Code picks up there by itself: the workspace's CLAUDE.md,
if there is one, and, in a git repository, its branch, which files changed and its last few commits. Those are said
only when the workspace has them. Runs that search the web, draft fact lines or write the AI usage review start in an
empty folder of their own, so they carry neither.
"""
import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import skillage

PAGE = "privacy"  # docs/privacy.md, which Help opens as #help/privacy.
TITLE = "What leaves this computer"
LEAD = "Sends to {}, through Claude Code: "
ANTHROPIC = "Anthropic"
# What points Claude Code at another service, in its environment or under `env` in the workspace's own Claude Code settings,
# the only settings file a run reads (claude_code.command). A cloud goes before an address.
BASE_URL = "ANTHROPIC_BASE_URL"
CLOUDS = {"CLAUDE_CODE_USE_BEDROCK": "Amazon Bedrock", "CLAUDE_CODE_USE_VERTEX": "Google Vertex AI", "CLAUDE_CODE_USE_FOUNDRY": "Microsoft Foundry"}

_PROFILE = ("your fact bank, run notes, approved terms and the model documents your run notes name, with your master resume "
            "where none of them is a resume, and your master letter where none is either")
_AI = "your AI usage review's lines when the posting asks for AI skills"
WEB = "It searches the web, so its searches and the pages it opens go to search providers and those sites"
SKILLS = "With skill ages on, the skill names new postings ask years of go to a web search too"

# A daily run's two kinds of call: judging each posting, with no tools, and writing each draft.
MARKINGS = ("Pyrite's notes on it (its deadline and pay, whether it's rare near you, where it is by the places, home and "
            "moves you set, and whether that employer turned you down before)")
JUDGE = (f"each new posting it judges, with {MARKINGS}, your fact bank, your run notes and how "
         "your recent applications went (employer, title, the answer and any gaps their notes named)")
# What every run that writes a job's draft is given with the posting (known.py).
_KNOWN = f"with {MARKINGS} and your other applications to that employer, sent or waiting (title, day sent and answer)"
DRAFT = (f"for each draft it writes, the posting, {_KNOWN}, {_PROFILE}, this job's drafts so far, any employer research you ran, "
         f"and {_AI}. That draft's run can also open the other files in its job's own folder")

# By the key spend.py and the dashboard know each run by.
SENDS: dict[str, str] = {
    "claude": f"{JUDGE}; then, {DRAFT.replace(MARKINGS, 'the same notes on it')}",
    "tailor": DRAFT,
    "refresh": f"the posting, {_KNOWN}, {_PROFILE}, this job's resume and notes, the line you typed for it if any, and {_AI}",
    "refresh_letter": (f"the posting, {_KNOWN}, {_PROFILE}, this job's resume, cover letter and notes, the line you typed for it "
                       f"if any, and {_AI}"),
    "redraft": f"the posting, {_KNOWN}, {_PROFILE}, the line you typed for it if any, {_AI}, and, as it retries, the drafts it wrote",
    "prep": ("the posting, your fact bank, run notes and approved terms, this job's resume, cover letter and notes, and "
             "your notes from earlier interview rounds at this employer"),
    "answers": f"the questions you pasted, the posting, {_PROFILE}, this job's resume, cover letter and notes, and {_AI}",
    "note": ("the posting, and your fact bank's lines about your work. Nothing you recorded on the job goes: not its people, "
             "your interview notes or what you've sent"),
    "generic": (f"{_PROFILE}, the lean you chose, its own drafts so far, and your AI usage review's lines for a lean "
                "towards AI. The run can also open the files in its own folder"),
    "ai_usage": ("the evidence Pyrite counted for it: each figure with the folder or repository it came from, as you "
                 "named it, and never a prompt, a commit message or a file's text"),
    "fact_import": "the text you put in the box, and your fact bank",
    "fact_interview": "what you say the interview is about, your answers, and your fact bank",
    "role_picks": ("the role's name and title words, your fact bank's lines about your work and your education, and up to 5 recent "
                   "postings for that kind of role"),
    "gap_chat": ("the chat so far, the gaps you chose with what your drafts' notes say of them and how you've sized them, your "
                 "fact bank's lines about your work, and what it lists under Unsupported"),
    "outlook": (f"the industry's name and codes, the metro area, state and country you set, the employers you follow in "
                f"it, and the official numbers. {WEB}"),
    "culture": f"the employer's name, the job's title and the posting's link, and nothing about you. {WEB}",
    "localtax": f"the town or county you type, and nothing else about you: not your pay. {WEB}",
    "worksearch": f"your state's name, and nothing else about you. {WEB}",
    # The board check's mail step, with Gmail as the source: a Claude Code run with the Gmail connector (mail.py).
    "mail": ("the names of the companies you've applied to, and of any you listed with their mail domains, the domains "
             "of employers and hiring systems whose mail it may read, the day to search back to, and Gmail's ids of the long "
             "threads it read or missed before. It then reads your recent mail through your Gmail connector, so the sender, "
             "subject, date and text of the mail it reads go to Anthropic too"),
}
# What a question says a run sends, in one short sentence, where the whole of it is long (#574). The estimate is what
# you decide on every time, so it comes first, and these follow it; Help's page and test_sends keep the full list above,
# which the question points to. Each names only what its full sentence names, and ends "and more", so it never reads as
# all of it. The same for the runs on one job (#608). The other runs'
# sentences are short enough to say whole.
BRIEF: dict[str, str] = {
    "claude": ("each posting it judges, with your fact bank, run notes and how your recent applications went; then for "
               "each draft it writes, the posting, your profile files and more"),
    "tailor": "for each draft it writes, the posting, your fact bank and run notes, this job's drafts so far, and more",
    "refresh": "the posting, your fact bank and run notes, this job's resume and notes, the line you typed for it if any, and more",
    "refresh_letter": ("the posting, your fact bank and run notes, this job's resume, cover letter and notes, the line you typed for it "
                       "if any, and more"),
    "redraft": "the posting, your fact bank and run notes, the line you typed for it if any, and more",
    "prep": ("the posting, your fact bank, this job's resume, cover letter and notes, your notes from earlier interview rounds at this "
             "employer, and more"),
    "answers": "the questions you pasted, the posting, your fact bank and run notes, this job's resume, cover letter and notes, and more",
}
# Said only where the run can happen: the mail step runs Claude only with Gmail as the source.
GMAIL_ONLY = frozenset({"mail"})
# The runs that start in the workspace, so Claude Code carries what it finds there. The rest start in an empty folder.
IN_WORKSPACE = frozenset({"claude", "tailor", "refresh", "refresh_letter", "redraft", "prep", "answers", "generic", "mail"})


def goes_to(root: Path | None = None) -> str:
    """Who a run's prompt goes to: Anthropic, or the service Claude Code is pointed at. `root` is the workspace, for a run
    that starts in it."""
    env: dict[str, Any] = dict(os.environ)
    if root:
        try:
            found = json.loads((root / ".claude" / "settings.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError, RecursionError):
            found = None
        own = found.get("env") if isinstance(found, dict) else None
        env.update(own if isinstance(own, dict) else {})
    for name, service in CLOUDS.items():
        if str(env.get(name) or "").strip().lower() in ("1", "true", "yes", "on"):
            return service
    address = str(env.get(BASE_URL) or "").strip()
    if not address:
        return ANTHROPIC
    try:  # The host alone: an address can carry a key.
        parts = urlsplit(address)
        host, port = parts.hostname, parts.port
    except ValueError:
        host = port = None
    if not host:
        return f"the address in {BASE_URL}"
    return ANTHROPIC if host == "anthropic.com" or host.endswith(".anthropic.com") else f"{host}:{port}" if port else host


def _in_git(root: Path) -> bool:
    return any((folder / ".git").exists() for folder in (root, *root.parents))


def picked_up(root: Path) -> str:
    """What Claude Code carries from the workspace by itself, as a sentence, or "" when there's nothing."""
    parts = []
    if (root / "CLAUDE.md").is_file():
        parts.append("your workspace's CLAUDE.md")
    if _in_git(root):
        parts.append("its git branch, which files changed and its last few commit messages, which can name employers")
    return f"It starts in your workspace, so Claude Code also sends {' and '.join(parts)}." if parts else ""


def view(cfg: dict[str, Any], root: Path) -> dict[str, str]:
    """Each run's sentence, by its key, for this workspace and its settings."""
    return _said(cfg, root, SENDS)


def brief(cfg: dict[str, Any], root: Path) -> dict[str, str]:
    """The same, as a question says it: BRIEF's short sentence where there is one, with the notes that are true only
    now, such as the git note in a repository, kept whole."""
    return _said(cfg, root, {**SENDS, **BRIEF})


def _said(cfg: dict[str, Any], root: Path, sentences: dict[str, str]) -> dict[str, str]:
    extra = picked_up(root)
    ours, anywhere = goes_to(root), goes_to()
    found = {}
    gmail = cfg.get("inbox", {}).get("source") == "gmail"
    for key, words in sentences.items():
        if key in GMAIL_ONLY and not gmail:
            continue
        who = ours if key in IN_WORKSPACE else anywhere
        said = f"{LEAD.format(who)}{words.replace(ANTHROPIC, who)}."
        if key == "claude" and skillage.enabled(cfg):
            said += f" {SKILLS}."
        if key in IN_WORKSPACE and extra:
            said += f" {extra}"
        found[key] = said
    return found
