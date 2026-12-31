"""What's left to set up. A new workspace starts as a copy of the example, so this looks for what still is one.

Two kinds of finding. The workspace's own (example files left in place, sources that point nowhere)
are cheap file reads, so the dashboard lists them on every refresh. The tools (the PDF maker,
Claude Code, the mail login) take longer to look for, so only `pyrite doctor` checks them.
"""
import importlib.util
import json
import os
import re
import shlex
import shutil
import sqlite3
import sys
import tomllib
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from typing import Any

from assay.factbank import uncommented

from . import discover, factsdoc, inbox, mail, nearby, score, store, tomledit, unenforced, util, workspace
from .checks import listed_terms, signature, signs_as
from .claude_code import find_claude, signed_in
from .office import find_soffice
from .store import (
    DB_PATH,
    EXAMPLE_ROOT,
    IS_EXAMPLE,
    ConfigError,
    UnreadableFile,
    backspaced,
    command_line,
    config_warnings,
    guard_problems,
    parse_config,
    read_config,
    source_text,
)

# The profile files a new workspace copies from the example and must then make its own.
OWN_FILES = ("profile/facts.md", "profile/approved-terms.txt", "profile/run-notes.md", "profile/resume.md", "profile/cover-letter.md")
SETUP_DOCS = 'See "Your workspace" in docs/setup.md.'
# Optional profile files that, left as the example's, would put the fictional candidate's answers into a real application.
OPTIONAL_FILES = {
    "profile/workday-paste.md": "Optional. Type your own Workday answers into it, or delete it: `pyrite fill` copies it into each job's fill sheet.",
}
FORMAT_DOCS = 'See "How the documents are written" in docs/documents.md.'
# Names copied from the docs as they are, rather than a person's.
PLACEHOLDER_NAMES = {"your name", "your full name", "name", "first last", "firstname lastname"}
# Settings in search.toml that describe the fictional candidate rather than how Pyrite works. Left as they are, they
# quietly shape a real search: which places count as local, which roles and industries rank first, which words the
# assay blocks or lets through, what every resume is expected to name, and whose mail counts as a reply.
# Each is (its path in the config, the table it's in as search.toml writes it, its key there, or None for the whole table).
EXAMPLE_SETTINGS = (
    (("location", "local"), "[location]", "local"),
    (("location", "local_exact"), "[location]", "local_exact"),
    (("track",), "[[track]]", None),
    (("promote", "cities"), "[promote]", "cities"),
    (("promote", "industry"), "[[promote.industry]]", None),
    (("guard", "forbidden"), "[guard]", "forbidden"),
    (("guard", "unsupported"), "[guard]", "unsupported"),
    (("guard", "ordinary_words"), "[guard]", "ordinary_words"),
    (("guard", "expected_on_resume"), "[guard]", "expected_on_resume"),
    (("inbox", "domains"), "[inbox.domains]", None),
)
# A line of the example this long is the fictional candidate's own writing, and this many of them left in a file means
# it's still the example's, edited here and there. Shorter lines, such as a term in approved-terms.txt, could be anyone's.
EXAMPLE_LINE_WORDS = 5
EXAMPLE_LINES_LEFT = 3
# The files `pyrite init --blank` writes with headings and comments only, for the person to fill in, with the Profile
# section that starts each. approved-terms.txt may rightly stay empty, so it isn't named.
BLANK_FILES = {"profile/facts.md": "basics", "profile/run-notes.md": None, "profile/resume.md": "masters",
               "profile/cover-letter.md": "masters"}
# run-notes.md is optional, so it names no section, which would hold a required one, and setup, open while it's empty.
# Its finding opens Roles you want instead, which writes its Roles so far.
BLANK_TABS = {"profile/run-notes.md": "profile/roles"}
# What the dashboard calls each profile file, for a finding it shows beside the section that fixes it.
FILE_TITLES = {"profile/facts.md": "your facts", "profile/run-notes.md": "your run notes", "profile/resume.md": "your master resume",
               "profile/cover-letter.md": "your master cover letter", "profile/approved-terms.txt": "your approved terms",
               "profile/search.toml": "your search settings"}
# The titles above that are plural on their own, so one of them still takes "are".
PLURAL_TITLES = {"your run notes", "your approved terms", "your search settings"}
# The Profile section that edits the patterns in each table of search.toml. [promote] is set on the Settings tab, which
# What comes first opens.
PATTERN_STEPS = {"location": "where", "track": "roles", "scoring": "roles", "promote": "priorities"}
PROMOTE_SECTION = {"id": "ranking", "label": "Cities and industries"}  # Of Settings.
# A line that holds nothing yet: a bullet that's only its bold label, such as "- **Who:**", or a bare = or @ marker.
EMPTY_LINE = re.compile(r"[-*][ \t]+\*\*[^*]+\*\*:?|[=@]")


def _are(titles: list[str]) -> str:
    """The verb for a list of FILE_TITLES: "are" for more than one, or for one that's plural, as "your run notes"."""
    return "are" if len(titles) > 1 or titles[0] in PLURAL_TITLES else "is"


def _and(items: list[str]) -> str:
    return ", ".join(items[:-1]) + " and " + items[-1] if len(items) > 1 else "".join(items)


def _first_up(text: str) -> str:
    return text[:1].upper() + text[1:]


def _setting(cfg: dict[str, Any], path: tuple[str, ...]):
    value: object = cfg
    for key in path:
        value = value.get(key) if isinstance(value, dict) else None
    return value


def example_settings_left(cfg: dict[str, Any], example: dict[str, Any]) -> str:
    """The example's settings still in cfg, grouped by table, as "[location] local and local_exact; [[track]]"."""
    tables: dict[str, list[str]] = {}
    for path, table, key in EXAMPLE_SETTINGS:
        mine = _setting(cfg, path)
        if mine and mine == _setting(example, path):
            tables.setdefault(table, []).extend([key] if key else [])
    return "; ".join(f"{table} {_and(keys)}".strip() for table, keys in tables.items())


def _text(path: Path) -> str | None:
    try:
        return util.read_edited(path).replace("\r\n", "\n").strip()
    except (OSError, UnicodeError):
        return None


def _example_config() -> dict[str, Any]:
    with (EXAMPLE_ROOT / "profile" / "search.toml").open("rb") as handle:
        return tomllib.load(handle)


def checked_by_hand(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """The places to check by hand that you added, without the ones a workspace starts with, which are nobody's choice."""
    given = {(entry["name"], entry.get("url")) for entry in _example_config().get("manual_check", [])}
    found = cfg.get("manual_check")
    return [entry for entry in found if isinstance(entry, dict) and (entry.get("name"), entry.get("url")) not in given] if isinstance(found, list) else []


def _example_lines(text: str) -> list[str]:
    """The lines of an example file that only the fictional candidate would write: whole sentences, not headings or
    one-word terms, which a real person could share with the example by chance."""
    lines = (row.strip() for row in text.splitlines())
    return [row for row in lines if row and not row.startswith("#") and len(row.split()) >= EXAMPLE_LINE_WORDS]


def example_lines_left(root: Path, rel: str) -> list[str]:
    """The example's own lines still in this workspace file, in the example's order. Empty if the file is missing."""
    mine, example = _text(root / rel), _text(EXAMPLE_ROOT / rel)
    if mine is None or example is None:
        return []
    kept = {row.strip() for row in mine.splitlines()}
    return [row for row in _example_lines(example) if row in kept]


def still_example(root: Path) -> list[str]:
    """The profile files that are still the fictional example's: word for word, or edited only here and there.

    Changing one line, such as the note at the top of facts.md that says it's fictional, mustn't count as making a
    file yours while the fictional employers and numbers are still in it. So a file counts as the example's while it
    keeps EXAMPLE_LINES_LEFT of the example's sentences, or all of them where the example has fewer."""
    if root.resolve() == EXAMPLE_ROOT:
        return []
    same = []
    for rel in OWN_FILES:
        mine, example = _text(root / rel), _text(EXAMPLE_ROOT / rel)
        if mine is None or example is None:
            continue
        own_lines = _example_lines(example)
        left = example_lines_left(root, rel)
        if mine == example or (own_lines and len(left) >= min(EXAMPLE_LINES_LEFT, len(own_lines))):
            same.append(rel)
    return same


def still_blank(root: Path) -> list[str]:
    """The profile files with nothing of yours in them yet: only headings, comments, and labels with nothing after
    them, as `pyrite init --blank` writes them."""
    blank = []
    for rel in BLANK_FILES:
        text = _text(root / rel)
        if text is None:
            continue
        lines = (row.strip() for row in uncommented(text).splitlines())
        if not any(row and not row.startswith("#") and not EMPTY_LINE.fullmatch(row) for row in lines):
            blank.append(rel)
    return blank


# The finding that there are no achievements yet, for what stands in for it: an imported resume's own next step.
NO_FACTS = "no-facts"


def not_written_yet(root: Path, cfg: dict[str, Any]) -> dict[str, Any] | None:
    """What a fact bank that's been started still lacks before a draft can be written from it, as a to-do, or None.
    A contact line or one employer makes facts.md no longer blank, but with no achievements Claude has nothing to
    write, and with a blank master resume every draft's employers and dates are blocked. Either way a run would
    spend usage on drafts that can't pass. A file that's still blank or the example's is named elsewhere."""
    example = still_example(root)
    waiting = example + still_blank(root)
    text = _text(root / "profile" / "facts.md")
    if text is None or "profile/facts.md" in waiting:
        return None
    doc = factsdoc.Doc(uncommented(text))
    if not any(item.level == 0 for section in doc.sections() if section.kind == "facts" for item in doc.items(section)):
        return {"what": "profile/facts.md has no achievements yet, so Claude has nothing to write a resume from.",
                "fix": "Add what you did and what came of it, one fact to a line, under Achievements on the Profile tab or "
                       "in the file. Drafts may only claim what's there.", "step": "achievements", "id": NO_FACTS,
                "title": "You have no achievements yet, so Claude has nothing to write a resume from.",
                "detail": "Add what you did and what came of it in Achievements, one to a line. Drafts may only claim what's there."}
    heading = str(cfg.get("guard", {}).get("heading_source", "") or "")
    if heading in example and heading in BLANK_FILES:
        # It isn't empty, so filling it in isn't what to do (#501).
        return {"what": f"{heading} is still the fictional example's, so every draft's employers, titles and dates would be blocked.",
                "fix": "Make Master resume on the Profile tab yours, or have `pyrite import-resume <file>` draft it from the "
                       ".docx, PDF or .txt one you have.", "step": "masters",
                "title": "Your master resume is still the fictional example's, so every draft's employers, titles and dates would be blocked.",
                "detail": "Start from the resume you have in Master resume, or write your own there."}
    if heading and heading in waiting and heading in BLANK_FILES:
        return {"what": f"{heading} is still blank, so every draft's employers, titles and dates would be blocked.",
                "fix": "Fill in Master resume and letter on the Profile tab, or have `pyrite import-resume <file>` draft it from the "
                       ".docx, PDF or .txt one you have.", "step": "masters",
                "title": "Your master resume is empty, so every draft's employers, titles and dates would be blocked.",
                "detail": "Start from the resume you have in Master resume and letter, or fill it in there."}
    return None


NO_COMPANIES_FIX = f'Add each company under {discover.watch_tables()}. See "Adding companies" in docs/prospects.md.'


def _blank_fix(blank: list[str]) -> str:
    """What to do about the profile files still blank, said of one file as one."""
    one = len(blank) == 1
    fix = ("Fill it in: its comments say what goes where." if one
           else "Fill in each, starting with facts.md, whose comments say what goes where." if "profile/facts.md" in blank
           else "Fill in each: their comments say what goes where.")
    fix += f" Claude writes from {'it' if one else 'these files'}, and the assay checks against {'it' if one else 'them'}."
    if {"profile/resume.md", "profile/cover-letter.md"} & set(blank):
        fix += f" For the resume and letter, {FORMAT_DOCS[0].lower()}{FORMAT_DOCS[1:]}"
    if "profile/resume.md" in blank:
        fix += " `pyrite import-resume <file>` drafts the master resume from the .docx, PDF or .txt one you have."
    return fix


# The finding that a profile file can't be read, which To do says apart from what's left to set up.
UNREAD = "unread"
# The folder under data/history that keeps each one's earlier versions, as profile.keep() names them.
KEPT_AS = {"profile/facts.md": "facts", "profile/approved-terms.txt": "terms", "profile/resume.md": "resume",
           "profile/cover-letter.md": "letter", "profile/run-notes.md": "run_notes", "profile/search.toml": "config"}


def unread_todos(root: Path, cfg: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Each profile file and approved source that's there and can't be read, as when an editor saved it in another
    encoding than UTF-8, with what to do and where its earlier copies are (#767). search.toml that can't be read is
    here only when there's no `cfg`: any other trouble in it has words of its own."""
    guard = (cfg or {}).get("guard")
    guard = guard if isinstance(guard, dict) else {}
    named = guard.get("approved_sources")
    judged = [rel for rel in ("profile/facts.md", *(named if isinstance(named, list) else []), guard.get("heading_source"))
              if isinstance(rel, str) and rel]
    todos = []
    for rel in dict.fromkeys([*(["profile/search.toml"] if cfg is None else []), *(rel for rel in KEPT_AS if rel != "profile/search.toml"), *judged]):
        try:
            source_text(root / rel)
        except UnreadableFile as err:
            title, _, fix = str(err).partition(". ")
            if cfg is None or rel in judged:
                fix += " Until then no draft shows as ready to send, and nothing is checked, written or saved to your profile."
            kept = root / "data" / "history" / KEPT_AS.get(rel, "")
            if rel in KEPT_AS and kept.is_dir() and any(kept.iterdir()):
                fix += f" The earlier copies Pyrite kept of it are in data/history/{KEPT_AS[rel]} in your workspace."
            todos.append({"id": UNREAD, "what": f"{title}.", "title": f"{title}.", "fix": fix, "detail": fix, "severity": "bad", "file": rel})
    return todos


def guard_todos(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """Each rule under [guard] that's gone or can't be read, which stops every draft as a file that can't be read does."""
    waits = "Until then no draft shows as ready to send, and nothing is checked or written."
    return [{"id": UNREAD, "what": wrong, "title": wrong, "fix": f"{fix} {waits}", "detail": f"{fix} That's done in a text editor. {waits}",
             "severity": "bad", "file": "profile/search.toml"} for wrong, fix, _ in guard_problems(cfg)]


def _setting_todos(root: Path) -> list[dict[str, Any]]:
    """Settings in search.toml that aren't what they need to be, and that Pyrite goes on with all the same (#800)."""
    from . import options  # Here, since it's built on this module.

    try:
        found = config_warnings(read_config(root / "profile" / "search.toml"))
    except (OSError, ConfigError):
        return []
    sections = {field["id"]: section for section in options.SECTIONS for panel in section["panels"] for field in panel["fields"]}
    todos = []
    for id, said in found:
        section = PROMOTE_SECTION if id in (store.PROMOTE_PATTERNS, store.PROMOTE_CITIES) else sections.get(id)
        place = f"under Settings › {section['label']}, or " if section else ""
        fix = f"{'Change it' if id == store.PROMOTE_CITIES else 'Set it'} {place}in profile/search.toml with a text editor."
        todos.append({"what": said, "title": said, "fix": fix, "detail": fix,
                      **({"tab": f"settings/{section['id']}"} if section else {})})
    return todos


def workspace_todos(root: Path, cfg: dict[str, Any] | None) -> list[dict[str, Any]]:
    """What a workspace still needs before Pyrite can do its job, each as {"what", "fix"}. Empty once it's set up.

    Most also name the Profile section that fixes them as "step". The ones that block every draft, or let a
    confidential name through, add "severity": "bad"."""
    if root.resolve() == EXAMPLE_ROOT:
        return [{"what": "No workspace is set, so this is the fictional example.",
                 "fix": "Run `pyrite init ../my-job-search --name \"Your Name\"`, with your own name, to make yours beside this "
                        "repository, or name another folder "
                        f"outside it. {SETUP_DOCS}", "step": "workspace"}]
    if cfg is None:
        return [{"what": "profile/search.toml is missing.", "fix": f"Copy example/profile/ into your workspace to start. {SETUP_DOCS}", "step": "workspace"}]
    todos: list[dict[str, Any]] = []
    if gone := store.lost(root / "data" / "pyrite.db"):
        todos.append({"what": "Pyrite's database is gone.", "fix": gone, "step": "workspace", "severity": "bad"})
    unread = unread_todos(root, cfg) + guard_todos(cfg)
    todos += unread
    same = still_example(root)
    if same:
        # One finding for all of them, since the fix is the same, with the first named in full so it's easy to find.
        names = [same[0], *(Path(rel).name for rel in same[1:])]
        fix ="Replace each with your own, starting with facts.md. Claude writes from these files, and the assay checks against them."
        # A file that was edited but still reads as the example's would otherwise look like a mistake, so show what's left.
        edited = next((rel for rel in same if _text(root / rel) != _text(EXAMPLE_ROOT / rel)), None)
        if edited:
            fix += f' {edited} has been edited but still has the example\'s lines, such as: {example_lines_left(root, edited)[0]}'
        # Achievements on the Profile tab edits facts.md, as a form and as text, so the to-do item opens it.
        titles = [FILE_TITLES.get(rel, Path(rel).name) for rel in same]
        todos.append({"what": f"{_and(names)} {'is' if len(same) == 1 else 'are'} still the fictional example's.", "fix": fix,
                      "step": "achievements",
                      "title": _first_up(f"{_and(titles)} {_are(titles)} still the fictional example's."),
                      "detail": "Replace them with your own, starting with Achievements. Claude writes from them, and the "
                                "assay checks every draft against them.",
                      **({"tab": "profile/achievements"} if {"profile/facts.md", "profile/approved-terms.txt"} & set(same) else {})})
    blank = still_blank(root)
    if blank:
        names = [blank[0], *(Path(rel).name for rel in blank[1:])]
        # The section that starts the first of them, or with only the optional run notes, the tab that writes them.
        step = next((BLANK_FILES[rel] for rel in blank if BLANK_FILES[rel]), None)
        titles = [FILE_TITLES.get(rel, Path(rel).name) for rel in blank]
        shown: dict[str, Any] = {"title": _first_up(f"{_and(titles)} {_are(titles)} still empty."),
                 "detail": "Optional. Roles you want fills in a line of them." if not step else
                           "Claude writes from them, and the assay checks every draft against them."
                           + (" Or start with the resume you have, in Master resume and letter." if "profile/resume.md" in blank else ""),
                 # Run notes alone are a note, not a step: a finished setup shouldn't say something needs you (#537).
                 **({"step": step} if step else {"tab": BLANK_TABS[blank[0]], "severity": "info"})}
        if {"profile/facts.md", "profile/resume.md"} <= set(blank):
            # Nothing of yours yet, so the one step that fills most of setup is what to do, rather than four files' names
            # (#634). `action` has the page offer the file picker itself.
            shown = {"title": "Start with your resume", "step": "masters", "action": "pick-resume", "card": True,
                     "detail": "Pick a .docx, PDF or .txt file. Pyrite reads it on this computer, with no AI, and fills in "
                               "your contact details, work history and master resume."}
        todos.append({"what": f"{_and(names)} {'is' if len(blank) == 1 else 'are'} still blank.", "fix": _blank_fix(blank), **shown})
    for rel, fix in OPTIONAL_FILES.items():
        mine = _text(root / rel)
        if mine is not None and mine == _text(EXAMPLE_ROOT / rel):
            todos.append({"what": f"{rel} is still the fictional example's.", "fix": fix,
                          "title": "Your Workday answers are still the fictional example's.",
                          "detail": f"They're only in the file {rel}. Type your own in a text editor, or delete it if you "
                                    "don't fill in Workday forms from Pyrite."})
    unwritten = not_written_yet(root, cfg)
    # A blank master resume is named with the blank files above, so only the fact bank's own gap is added here.
    if unwritten and unwritten["step"] == "achievements":
        todos.append(unwritten)
    if not (root / "profile" / "facts.md").exists():
        todos.append({"what": "profile/facts.md is missing.",
                      "fix": "It's the fact bank every resume is checked against. Copy the example's and make it yours.",
                      "step": "achievements", "title": "Your facts are missing.",
                      "detail": "They're what every resume is checked against. Restore them from Workspace and backup, or "
                                "start again with Name and contact."})
    facts = _text(root / "profile" / "facts.md") or ""
    uncitable = factsdoc.without_id_count(facts) if factsdoc.ids_in(facts) else 0
    if uncitable:
        # Ids turn binding on: a number in a draft must cite the fact it's from, and these facts can't be cited.
        todos.append({"what": f"{util.plural(uncitable, 'fact')} in profile/facts.md {'has' if uncitable == 1 else 'have'} no {{#id}}, "
                              "so a draft can't cite them, and a number taken from them blocks.",
                      "fix": "Give every fact an id in Achievements on the Profile tab, or add {#id} at the end of each line.",
                      "step": "achievements",
                      "title": f"{util.plural(uncitable, 'fact')} can't be cited yet.",
                      "detail": "Your facts use ids, so each number in a draft must cite the fact it's from. Give every "
                                "fact an id in Achievements."})
    example = _example_config()
    name = str(cfg.get("candidate", {}).get("name", "")).strip()
    if name == example["candidate"]["name"]:
        todos.append({"what": "[candidate] name in profile/search.toml is still the example's.",
                      "fix": "Set it to your name, as it goes on your documents.", "step": "basics",
                      "title": "Your name is still the example's.", "detail": "Set it in Name and contact, as it goes on your documents."})
    elif name.strip("<>[]").lower() in PLACEHOLDER_NAMES:
        todos.append({"what": f'[candidate] name in profile/search.toml is "{name}", a placeholder.',
                      "fix": "Set it to your name, as it goes on your documents.", "step": "basics",
                      "title": f'Your name is "{name}", a placeholder.', "detail": "Set it in Name and contact, as it goes on your documents."})
    guard = cfg.get("guard", {})
    heading = guard.get("heading_source", "")
    if heading and not (root / heading).exists():
        todos.append({"what": f"heading_source under [guard] in profile/search.toml names {heading}, which isn't in your workspace.",
                      "fix": "Point it at your master resume. Until then the assay blocks every draft.", "step": "masters",
                      "severity": "bad", "title": f"The assay reads your employers and titles from {heading}, which isn't in your workspace.",
                      "detail": "Until that's fixed the assay blocks every draft. Point heading_source under [guard] at your "
                                "master resume in a text editor."})
    for rel in guard.get("approved_sources", []):
        if not (root / rel).exists():
            todos.append({"what": f"approved_sources under [guard] in profile/search.toml names {rel}, which isn't in your workspace.",
                          "fix": "Point it at a file you have, such as your master resume or letter, or remove it.",
                          "step": "masters", "title": f"One of the files drafts may quote, {rel}, isn't in your workspace.",
                          "detail": "Take it out of approved_sources under [guard], or point that at a file you have, in a text editor."})
    named = cfg.get("dashboard", {}).get("allowed_hosts", []) if isinstance(cfg.get("dashboard", {}), dict) else []
    if not isinstance(named, list) or not all(isinstance(name, str) for name in named):
        # A single string would match any piece of it, so the dashboard answers to none of these until it's a list.
        todos.append({"what": "allowed_hosts under [dashboard] in profile/search.toml isn't a list of names, so the dashboard "
                              "ignores it and answers only on this computer.",
                      "fix": "Write it as a list, such as allowed_hosts = ['workstation'], or remove it.",
                      "title": "allowed_hosts isn't a list of names, so the dashboard answers only on this computer.",
                      "detail": "It's changed only in the file, profile/search.toml, on purpose. Write it as a list there, "
                                "such as allowed_hosts = ['workstation'], or remove it."})
        named = []
    hosts = set(named)
    leftover = sorted(hosts & set(example.get("dashboard", {}).get("allowed_hosts", [])))
    if leftover:
        todos.append({"what": f"allowed_hosts under [dashboard] still lists the example's {', '.join(leftover)}.",
                      "fix": "Remove them. The dashboard has no login, so it should answer only to names you use.",
                      "title": f"allowed_hosts still lists the example's {', '.join(leftover)}.",
                      "detail": "It's changed only in the file, profile/search.toml, on purpose: the dashboard has no login, so "
                                "it should answer only to names you use. Remove them there."})
    left = example_settings_left(cfg, example)
    if left:
        todos.append({"what": f"profile/search.toml still has the example's {left}.",
                      "fix": "They describe the fictional candidate: where they live, the roles and industries they want, their "
                             "confidential terms, and what their resume names. Set them for your own search, or empty them.",
                      "step": "roles", "title": "Your search still has some of the fictional example's settings.",
                      "detail": "They describe the fictional candidate: where they live, the roles and industries they want, "
                                "and their confidential terms. Set your own in Roles you want, Where you'll work and Off "
                                "limits, or clear them."})
    # What a blank search.toml leaves empty, and what each stops. An example's copy has both, so it's named above instead.
    if not cfg.get("track"):
        todos.append({"what": "profile/search.toml lists no roles under [[track]], so a board check keeps few postings, if any.",
                      "fix": "Add a [[track]] for each role type you want, with the title words that name it in plain words, "
                             "such as titles = [\"data engineer\"]. A blank search.toml shows the form in a comment where "
                             "they go.", "step": "roles",
                      "title": "You haven't said what roles you want, so a board check keeps few postings, if any.",
                      "detail": "Add each role type in Roles you want, in the words job titles use, such as data engineer."})
    for track, name, spelled in score.unknown_industries(cfg):
        todos.append({"what": f"The role type {track} in profile/search.toml is only for postings in “{name}”, but no "
                              "[[promote.industry]] is called that, so it takes no posting for it.",
                      "fix": f"Write it as “{spelled}”: the names must match exactly, case and all." if spelled else
                             "Pick its industries under Roles you want on the Profile tab, which offers the ones under "
                             "Settings › Cities and industries, or add the industry there.", "step": "roles",
                      "title": f"The role type {track} is only for postings in “{name}”, an industry Pyrite doesn't know, so it takes none.",
                      "detail": "Pick its industries again in Roles you want, which offers the ones Pyrite knows."})
    if workspace.setting_up(root) and not workspace.where_said(cfg, root):
        todos.append({"what": "profile/search.toml doesn't say where you'll work, so a board check drops every onsite posting that names a place.",
                      "fix": "Under [location], name places, such as places = [\"Springfield, IL\"], or set home and "
                             "radius_miles. If you want remote roles only, say so in Where you'll work on the Profile tab.",
                      "step": "where",
                      "title": "You haven't said where you'll work, so onsite jobs in your own town are dropped.",
                      "detail": "Say in Where you'll work whether you want onsite jobs near you, or remote only."})
    if not any(isinstance(board, dict) and board for board in cfg.get("watch", {}).values()) and not checked_by_hand(cfg):
        todos.append({"what": "profile/search.toml watches no companies, so a board check reads no job boards.",
                      "fix": NO_COMPANIES_FIX, "step": "companies",
                      "title": "You aren't watching any companies yet, so a board check reads no job boards.",
                      "detail": "Add each company in Companies to watch. Paste its careers page, and Pyrite finds its job board."})
    if isinstance(cfg.get("location"), dict) and nearby.unmeasured(cfg["location"]):
        todos.append({"what": "home and radius_miles under [location] in profile/search.toml are set, but the Census "
                              "Bureau's list of places that measures miles from home isn't downloaded yet.",
                      "fix": "Each board check tries to download it again. Until then only the towns you name, and your home town, "
                             "count as local. If it keeps failing, check this computer can reach www2.census.gov.",
                      # The section to look in, but not one that waits on you: Pyrite tries again by itself, and setup
                      # would never end on a computer that can't reach the list (#680).
                      "tab": "profile/where",
                      "title": "Miles from home can't be measured yet, so only the towns you name and your home town count "
                               "as local.",
                      "detail": "The Census Bureau's list of places hasn't been downloaded. Each board check tries again, "
                                "and once it's here, the postings left out meanwhile are read again. If it keeps failing, "
                                "check this computer can reach www2.census.gov."})
    elif nearby.waiting(cfg):
        todos.append({"what": "profile/search.toml names a city with its state, but the Census Bureau's list of places that says "
                              "which towns are around it isn't downloaded yet.",
                      "fix": "Each board check tries to download it again. Until then only the city itself counts. If it keeps "
                             "failing, check this computer can reach www2.census.gov.",
                      "tab": "profile/where",
                      "title": "The towns around the cities you name can't be measured yet, so only the cities themselves count.",
                      "detail": "The Census Bureau's list of places hasn't been downloaded. Each board check tries again, "
                                "and once it's here, the postings left out meanwhile are read again. If it keeps failing, "
                                "check this computer can reach www2.census.gov."})
    for problem in discover.watch_problems(cfg):
        todos.append({"what": problem, "fix": 'Until then a board check skips that company and lists it as failing. See "Adding companies" '
                                              "in docs/prospects.md.", "step": "companies",
                      "title": problem.replace("profile/search.toml", "your search settings"),
                      "detail": "Until it's fixed, a board check skips that company and lists it as failing. Fix it in "
                                "Companies to watch, where Test reads its board once."})
    for table, problem in score.bad_patterns(cfg):
        todos.append({"what": problem, "fix": "Until it's fixed, a board check stops before reading any job board. A literal character "
                                              "such as ( or + needs a backslash before it.", "severity": "bad",
                      "step": PATTERN_STEPS[table], "title": problem.replace(" in profile/search.toml", ""),
                      "detail": "Until it's fixed, a board check stops before reading any job board. Fix it in the section "
                                "below. A literal character such as ( or + needs a backslash before it."})
    todos += _score_todos(cfg)
    todos += _flag_todos(cfg)
    todos += _dealbreaker_todos(cfg)
    if not unread:  # These hold the files to each other, which would find fault with the ones that read.
        todos += _master_todos(root, cfg)
        todos += _unguarded_todos(root, cfg)
        todos += _unenforced_todos(root, cfg)
    todos += _setting_todos(root)
    todos += _backspace_todos(root)
    todos += _seed_todos(root)
    todos += _private_todos(root)
    from . import aiusage  # Here, since it reads the checker's rules, and checks is imported above only in part.

    todos += aiusage.doctor_todos(root, cfg)
    return todos


# What Roles you want calls min_score, for a finding that says where to change it.
KEEP_LIMIT_NAME = "The least a board check keeps"


def _score_todos(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """min_score under [run], when no posting, or no plain one, can reach it with the settings as they are. It stops a
    search without saying so, since a posting under it isn't stored. A search.toml with no points for skills yet is where
    it happens, since the example's limit counts on them. tailor_min_score stops nothing: it only says which drafts go last."""
    run = cfg.get("run", {})
    keep = run.get("min_score")
    if not cfg.get("track") or not isinstance(keep, int) or isinstance(keep, bool):
        return []  # No role types yet keeps nothing, and a limit that isn't a number stops a board check: each is named already.
    try:
        plain, best = score.reach(cfg)
    except (TypeError, ValueError):
        return []  # A setting of the wrong kind, which is named as such.
    parts = (f"A title that matches a role type is worth {score.TITLE_POINTS}, a senior word "
             f"{' or '.join(str(points) for points in sorted(score.LEVEL_POINTS.values()))}, a place "
             f"{score.PLACE_POINTS['remote']} if it's remote or {score.PLACE_POINTS['local']} if it's local, and skills "
             f"up to {score.KEYWORD_CAP}.")

    fix = (f"{parts} Add points for the skills you look for, under Advanced in Roles you want on the Profile tab, "
           f"or lower {KEEP_LIMIT_NAME.lower()}, in Score limits, under Advanced there (min_score under [run] in "
           "profile/search.toml).")
    shown = f"{parts} Add the skills you'd like to use under Skills you'd like to use, in Roles you want."
    if best < keep:
        return [{"what": f"No posting can score {keep}, the least a board check keeps (min_score): with your settings the most "
                         f"one can score is {best}. So a board check keeps none.",
                 "fix": fix, "step": "roles", "severity": "bad",
                 "title": f"No posting can score {keep}, the least a board check keeps: with your settings the most one "
                          f"can score is {best}. So a board check keeps none.", "detail": shown}]
    if plain < keep and not cfg.get("scoring", {}).get("keywords"):
        return [{"what": f"A posting with a title and place you asked for scores {plain} when nothing else adds "
                         f"points, under the {keep} a board check keeps (min_score). So it's dropped.",
                 "fix": fix, "step": "roles",
                 "title": f"A posting with a title and place you asked for scores {plain} when nothing else adds "
                          f"points, under the {keep} a board check keeps. So it's dropped.", "detail": shown}]
    return []


# The pattern Pyrite shipped for Clearance or citizenship before it kept its own phrases for it, which misses "U.S.
# persons", green card holders, ITAR and export control (#599).
FORMER_CLEARANCE = r"security clearance|\bts/sci\b|top secret|active clearance|must be (a )?u\.?s\.? citizen"


def _flag_todos(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """The lines to paste over a flag still as an older example had it. search.toml is the user's, so Pyrite never
    rewrites it, and a pattern of their own, or a flag taken out, is left alone."""
    flags = [row for row in (cfg.get("scoring") or {}).get("flags") or [] if isinstance(row, list) and len(row) == 3]
    old = next((row for row in flags if row[1] == FORMER_CLEARANCE), None)
    if not old:
        return []
    lines = [[old[0], "@clearance", old[2]]]
    named = " ".join(str(row[1]) for row in flags)
    more = [row for row in _example_config()["scoring"]["flags"] if row[1] in ("@no-sponsorship", "@sponsors") and row[1] not in named]
    lines += more
    return [{"what": f"{old[0]}, one of the flags under [scoring] in profile/search.toml, has the pattern an older Pyrite "
                     "came with. It misses \"U.S. persons\", green card holders, ITAR and export control.",
             "fix": "To catch those too, put this in place of its line"
                    + (". The rest is new, and marks what a posting says of visa sponsorship at no cost in points" if more else "") + ":\n"
                    + "\n".join(f"{tomledit.dump(line, literal=True)}," for line in lines)
                    + "\nIt marks every posting you have at once. Scores change at the next board check, or with pyrite rescore.", "severity": "info",
             "title": f"Your {old[0]} flag misses “U.S. persons”, green card holders and export control.",
             "detail": "In Roles you want, under Advanced, set its pattern to @clearance."
                       + (" Flags with the patterns @no-sponsorship and @sponsors mark what a posting says of visa "
                          "sponsorship." if more else ""), "step": "roles"}]


def _dealbreaker_todos(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """Each flag made a dealbreaker that no flag is called, as after its label was changed by hand (#812)."""
    from . import dealbreakers  # Here, as aiusage is, since it reads the settings, which import this module.

    return [{"what": f"flags under [dealbreakers] in profile/search.toml has “{flag}”, and no flag under [scoring] is called that, "
                     "so it holds nothing back.",
             "fix": "Write the flag's label there as it is under [scoring] now, or take it out.", "step": "avoid",
             "title": f"Your dealbreaker “{flag}” holds nothing back, since no flag is called that now.",
             "detail": "Tick the flag it should be in Dealbreakers, and save. That takes the old name out."}
            for flag in dealbreakers.unknown_flags(cfg)]


def _unenforced_todos(root: Path, cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """Lines under "Unsupported" that no pattern under [guard] unsupported matches and you haven't whitelisted on Off
    limits. The assay blocks an unsupported claim by pattern, so a draft can make these and pass. Once you've looked at
    a line, blocking it or whitelisting it with a reason, it isn't asked about again."""
    if "profile/facts.md" in still_example(root):
        return []
    loose = unenforced.open_lines(cfg, root, lambda rel: _text(root / rel) or "")
    if not loose:
        return []
    lines = [line if len(line) <= 70 else line[:67].rstrip() + "..." for line, _rel in loose]
    one = len(lines) == 1
    more = f", and {len(lines) - 3} more" if len(lines) > 3 else ""
    return [{"what": f"{loose[0][1]} lists {'a claim' if one else f'{len(lines)} claims'} under \"Unsupported\" that no pattern "
                     f"under [guard] unsupported matches, so a draft can make {'it' if one else 'them'} and pass the assay: "
                     f"{'; '.join(f'“{line}”' for line in lines[:3])}{more}.",
             "fix": "For each, add a pattern to unsupported under [guard] in profile/search.toml that matches how a draft "
                    "would word the claim, such as 'safety[- ]certifi\\w+' for a safety certification, or stop asking "
                    "about it, with a reason, on the dashboard's Profile tab, under Off limits.",
             "title": f"{util.plural(len(lines), 'line')} under Unsupported {'has' if one else 'have'} no pattern blocking "
                      f"{'it' if one else 'them'} and {'is' if one else 'are'} waiting for your review.",
             "detail": "Block each with a pattern, or stop asking about it, with a reason. It stays under "
                       "Unsupported for the drafter, and only a new line is asked about.",
             "step": "offlimits"}]


def _backspace_todos(root: Path) -> list[dict[str, Any]]:
    """Settings with a \\b in double quotes, which TOML reads as a backspace. Pyrite reads each as written (#377), so
    this is only a note: another program reading the file would see the backspace."""
    try:
        where = backspaced(tomllib.loads((root / "profile" / "search.toml").read_text(encoding="utf-8-sig")))
    except (OSError, UnicodeError, tomllib.TOMLDecodeError):
        return []
    if not where:
        return []
    return [{"what": f"{_and(where)} in profile/search.toml {'has' if len(where) == 1 else 'have'} \\b in double quotes, "
                     "which TOML reads as a backspace. Pyrite reads it as the \\b you wrote, which in a pattern is a word boundary.",
             "fix": "Nothing needs to change. To make it plain to anything else that reads the file, write \\\\b inside "
                    "the double quotes, as in \"n't\\\\b\", in a text editor.", "severity": "info",
             **({"step": "offlimits"} if where[0].startswith("[guard]") else {})}]


def master_problems(text: str, kind: str, name: str = "", contact: str | None = None) -> list[str]:
    """What a master resume or letter lacks that the assay needs, as phrases such as "no '@ ' contact line"."""
    lines = [row.strip() for row in text.splitlines()]
    problems = []
    if name and f"# {name}" not in lines:
        problems.append(f"no '# {name}' line")
    if not any(row.startswith("@ ") for row in lines):
        problems.append("no '@ ' contact line")
    elif kind == "letter" and contact and contact not in lines:
        problems.append("a contact line that differs from the resume's")
    signed = signature(text) if kind == "letter" and name else None
    if signed is not None and not signs_as(signed, name):
        problems.append(f"a sign-off signed '{signed}', not '{name}'")
    if kind == "resume":
        problems += [f"no '{heading}' section" for heading in ("## Experience", "## Education")
                     if not any(row.startswith(heading) for row in lines)]
        if not any(row.startswith("### ") for row in lines):
            problems.append("no '### Employer | dates' heading")
    return problems


def other_name(text: str, name: str) -> str:
    """The name a resume or letter opens with, when it isn't `name`, letter for letter, or "". Every draft must open
    with [candidate] name, so one of the two has to change before a draft can pass (#610)."""
    first = next((row[2:].strip() for row in text.splitlines() if row.startswith("# ")), "")
    return first if name and first != name else ""


def unwritten(text: str) -> bool:
    """Whether a master resume or letter holds only its form so far: the name, the contact line, a headline and
    headings, with nothing written under them. It reads as a master and passes the fact check, since an empty document
    claims nothing, and every draft would start from it."""
    rows = (row.strip() for row in uncommented(text).splitlines())
    return not any(row and not row.startswith(("#", "@", "=", "~")) and not EMPTY_LINE.fullmatch(row) for row in rows)


def letters_wanted(cfg: dict[str, Any]) -> bool:
    """Whether a cover letter is written with each resume, which it is unless [run] cover_letters turns it off."""
    return cfg.get("run", {}).get("cover_letters", True) is not False


def _master_todos(root: Path, cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """The master resume and letter, checked for the form the assay reads, and then for anything written in them. A
    master in another form gets past a look at the files and then fails every draft made from it, which is the wrong
    place to find out. One in the right form with nothing under its headings passes, and starts every draft empty."""
    guard = cfg.get("guard", {})
    name = cfg.get("candidate", {}).get("name", "")
    # The assay's contact line is the first one in the approved sources, in the order search.toml lists them.
    contact = next((row.strip() for rel in guard.get("approved_sources", [])
                    for row in (_text(root / rel) or "").splitlines() if row.startswith("@ ")), None)
    todos = []
    same = still_example(root) + still_blank(root)
    for rel, kind in ((guard.get("heading_source", ""), "resume"), ("profile/cover-letter.md", "letter")):
        text = _text(root / rel) if rel else None
        if text is None or text == _text(EXAMPLE_ROOT / rel) or rel in same:
            continue  # Missing, still the example's or still blank, and each is named already.
        problems = master_problems(text, kind, name, contact)
        called = "resume" if kind == "resume" else "cover letter"
        other = other_name(text, name) if f"no '# {name}' line" in problems else ""
        if other:
            # Named apart from the rest, since Name and contact mends it whichever of the two names is right (#610).
            problems.remove(f"no '# {name}' line")
            todos.append({"what": f"{rel} opens with \"{other}\", and [candidate] name in profile/search.toml is \"{name}\", "
                                  f"so no {kind} drafted from it can pass the assay.",
                          "fix": "Make the two the same, letter for letter: the one you want at the top of your documents.",
                          "step": "basics", "severity": "bad",
                          "title": f"Your master {called} opens with “{other}”, but your name here is “{name}”, so no {kind} "
                                   "drafted from it can pass the assay.",
                          "detail": "Put the one you want in Name and contact. Saving it writes it in both."})
        if problems:
            todos.append({"what": f"{rel} has {_and(problems)}, so no {kind} drafted from it can pass the assay.",
                          "fix": f"Every {kind} is checked against it. {FORMAT_DOCS}", "severity": "bad",
                          # The section that writes what's missing, where one section does.
                          "step": "basics" if all("'# " in p or "'@ '" in p for p in problems)
                          else "history" if all("'##" in p for p in problems) else "masters",
                          "title": f"Your master {called} has {_and(problems)}, so "
                                   f"no {kind} drafted from it can pass the assay.",
                          "detail": "Name and contact writes the name and contact line, and Work history the Experience and "
                                    f"Education sections and the employer headings. {FORMAT_DOCS}"})
        elif kind == "resume" and unwritten(text):
            todos.append({"what": f"{rel} has its headings and nothing under them, so every draft starts from an empty resume.",
                          "fix": "Write the summary and each role's bullets under Master resume and letter on the Profile tab, or have "
                                 "`pyrite import-resume <file>` draft it from the .docx, PDF or .txt one you have.",
                          "step": "masters",
                          "title": "Your master resume has its headings and nothing under them, so every draft starts empty.",
                          "detail": "Write the summary and each role's bullets in Master resume and letter, or start from the resume you have there."})
        elif kind == "letter" and unwritten(text) and letters_wanted(cfg):
            todos.append({"what": f"{rel} has no letter after the contact line, so every cover letter starts from nothing.",
                          "fix": "Write it under Master resume and letter on the Profile tab. With cover_letters = false under [run] "
                                 "in profile/search.toml, no letter is written and this isn't needed.",
                          "step": "masters",
                          "title": "Your master cover letter has nothing after the contact line, so every letter starts from nothing.",
                          "detail": "Write it in Master resume and letter. If you don't want cover letters, turn them off under "
                                    "Settings › Daily run, and this isn't needed."})
    return todos


def _unguarded_todos(root: Path, cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """Names under "Do not use" that the assay can't block by name, because your sources also state them as fact.
    Every other name listed there is blocked as it is, with no pattern of its own."""
    if "profile/facts.md" in still_example(root):
        return []
    shared = listed_terms(cfg, lambda rel: _text(root / rel) or "")[1]
    if not shared:
        return []
    terms = [term for term, _rel in shared]
    it = "it" if len(terms) == 1 else "them"
    return [{"what": f"{shared[0][1]} lists {_and(terms)} under \"Do not use\", but your approved sources also state {it} "
                     f"as fact, so the assay can't block {it} by name.",
             "fix": f"If {it} {'is' if len(terms) == 1 else 'are'} confidential, take {it} out of the rest of your sources, or add a "
                    f"pattern to forbidden under [guard] in profile/search.toml, such as '\\b{terms[0]}\\b'. If one is only part "
                    "of an explanation, put it in parentheses.",
             "step": "offlimits", "severity": "bad"}]


def _private_todos(root: Path) -> list[dict[str, Any]]:
    """A workspace other accounts on this computer can open, as a umask can leave one. It holds the database, its
    backups and the kept Workday sign-ins. Windows has no such modes, so there's nothing to check there. It's a note,
    "info", rather than something setup waits on: on a computer with one account it's nothing, and most workspaces
    made before `pyrite init` made them private are open this way."""
    if os.name == "nt":
        return []
    try:
        mode = root.stat().st_mode
    except OSError:
        return []
    if not mode & 0o077:
        return []
    folder = root.resolve()
    command = f"chmod 700 {shlex.quote(str(folder))}"
    return [{"what": f"Other accounts on this computer can open your workspace, {folder}, with your database, its backups "
                     "and your Workday sign-ins in it.",
             "fix": f"Run `{command}`, so only your account can.", "severity": "info",
             "title": "Other accounts on this computer can open your workspace folder.",
             "detail": f"It holds your database, its backups and your Workday sign-ins. If others use this computer, run "
                       f"`{command}` in a terminal, so only your account can."}]


def seed_still_example(root: Path) -> bool:
    """Whether profile/seed.toml is word for word the example's, whose applications belong to the fictional candidate."""
    path = root / "profile" / "seed.toml"
    return root.resolve() != EXAMPLE_ROOT and path.exists() and _text(path) == _text(EXAMPLE_ROOT / "profile" / "seed.toml")


def read_seed(root: Path) -> list[dict[str, str]]:
    """The applications in profile/seed.toml, each with its company and title. ConfigError says what's wrong with the
    file in words that name it, for `pyrite seed` to stop on before any is imported and `pyrite doctor` to list."""
    name = "profile/seed.toml"
    try:
        text = util.read_edited(root / name)
    except UnicodeDecodeError:
        raise ConfigError(f"{name} isn't saved as UTF-8. Save it as UTF-8 and try again.") from None
    except OSError as err:
        raise ConfigError(f"{name} can't be read ({err.strerror or err}).") from None
    raws = parse_config(text, name).get("application", [])
    if not isinstance(raws, list) or not all(isinstance(raw, dict) for raw in raws):
        raise ConfigError(f"{name} needs [[application]], in two pairs of brackets, above each application.")
    found = []
    for at, raw in enumerate(raws, 1):
        for key in ("company", "title"):
            if not isinstance(raw.get(key), str) or not raw[key].strip():
                raise ConfigError(f"Application {at} in {name} has no {key} in quotes, which each one needs.")
        seed = dict(raw)
        if seed.get("applied_on"):
            try:
                seed["applied_on"] = date.fromisoformat(str(seed["applied_on"])).isoformat()
            except ValueError:
                raise ConfigError(f"applied_on for {seed['company']} in {name} is {seed['applied_on']!r}, which needs to be a "
                                  "day, as \"2026-11-02\".") from None
        wrong = next((key for key in ("location", "url", "note", "folder", "pattern") if not isinstance(seed.get(key, ""), str)), None)
        if wrong:
            raise ConfigError(f"{wrong} for {seed['company']} in {name} needs to be text in quotes.")
        found.append(seed)
    return found


def day_to_come(seed: dict[str, str]) -> bool:
    """Whether an application in seed.toml is given a day that hasn't come, which `pyrite seed` leaves out."""
    return seed.get("applied_on", "") > datetime.now().astimezone().date().isoformat()


def _seed_todos(root: Path) -> list[dict[str, Any]]:
    path = root / "profile" / "seed.toml"
    if not path.exists():
        return []
    if seed_still_example(root):
        return [{"what": "profile/seed.toml is still the fictional example's.",
                 "fix": "List the applications you made before Pyrite there, or delete it. `pyrite seed` imports it.",
                 "title": "The applications you made before Pyrite are still the fictional example's.",
                 "detail": "They're only in the file profile/seed.toml. List yours there in a text editor, or delete it."}]
    try:
        seeds = read_seed(root)
    except ConfigError as err:
        fix = "`pyrite seed` imports none of it until it's fixed in a text editor."
        return [{"what": str(err), "fix": fix, "detail": fix}]
    fix = "Put the day right in a text editor. `pyrite seed` skips it until then."
    late = [{"what": f"applied_on for {seed['company']}: {seed['title']} in profile/seed.toml, {seed['applied_on']}, hasn't come yet.",
             "fix": fix, "detail": fix} for seed in seeds if day_to_come(seed)]
    return late + [{"what": f"profile/seed.toml names the folder {seed['folder']}, which isn't in your workspace.",
             "fix": "Fix its path, or remove `folder` from that entry. `pyrite seed` skips it until then.",
             "detail": "Fix its path in a text editor, or remove `folder` from that entry. `pyrite seed` skips it until then."}
            for seed in seeds if seed.get("folder") and not (root / seed["folder"]).is_dir()]


def _word_installed() -> bool:
    # sys.platform rather than os.name, so type checkers on other systems know winreg is never reached there.
    if sys.platform != "win32":
        return False
    import winreg

    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "Word.Application"))
        return True
    except OSError:
        return False


def install_fix(in_venv: bool | None = None) -> str:
    """How to install the requirements: into the venv in use, or, outside one, into a new venv rather than this Python."""
    if in_venv is None:
        in_venv = sys.prefix != sys.base_prefix
    if in_venv:
        return f'Run: "{sys.executable}" -m pip install -r tools/requirements.txt'
    venv_python = r".venv\Scripts\python.exe" if sys.platform == "win32" else ".venv/bin/python"
    return (f'This Python isn\'t a venv, so make one in this folder first: "{sys.executable}" -m venv .venv\n'
            f"Then run {venv_python} -m pip install -r tools/requirements.txt, and use {venv_python} for Pyrite from then on.")


def last_mail_check(source: str) -> tuple[str, str]:
    """When mail was last read without trouble, and why the last check failed, from the Sources tab's record. Each is
    "" if it never happened: a check that worked leaves no error. Read-only."""
    if not DB_PATH.exists():
        return "", ""
    key = "inbox:gmail" if source == "gmail" else inbox.SOURCE_KEY
    try:
        with closing(sqlite3.connect(f"{DB_PATH.as_uri()}?mode=ro", uri=True)) as conn:
            row = conn.execute("SELECT last_ok, last_error FROM source_status WHERE source_key = ?", (key,)).fetchone()
    except sqlite3.Error:
        return "", ""
    return ((row[0] or "").strip(), (row[1] or "").strip()) if row else ("", "")


def last_mail_error(source: str) -> str:
    """Why the last mail check failed, or "" if it worked or never ran."""
    return last_mail_check(source)[1]


def claude_check() -> dict[str, Any]:
    """Whether Claude Code is here and signed in, as {"ok", "what", "fix"}. Asking it takes a second or two."""
    claude = find_claude()
    if not claude:
        return {"ok": False, "what": "Claude Code, which the daily run, Refresh resume and Interview prep use",
                "fix": "Install Claude Code as https://code.claude.com/docs/en/setup says, then run `claude` once in a terminal "
                       "and sign in with your Claude account. Everything else works without it."}
    if not signed_in(claude):
        return {"ok": False, "what": f"Claude Code is at {claude} but isn't signed in", "fix": f"Run once: {claude} auth login"}
    return {"ok": True, "what": f"Claude Code, signed in, at {claude}", "fix": ""}


def imap_place() -> str:
    """The server and folders IMAP reads, never the login: the folders the last good check read, else the ones the
    login file names, else what each check looks for."""
    try:
        creds = inbox.load_credentials(inbox.CREDENTIALS_PATH)
    except (inbox.NotConfigured, inbox.UnsafeCredentials):
        return "mail over IMAP"
    folders = ""
    if DB_PATH.exists():
        try:
            with closing(sqlite3.connect(f"{DB_PATH.as_uri()}?mode=ro", uri=True)) as conn:
                row = conn.execute("SELECT value FROM meta WHERE key = ?", (inbox.FOLDER_META,)).fetchone()
            last = json.loads(row[0]) if row and row[0] else {}
            # Only what was read at this server: after a move to another provider, the old one's folders mean nothing.
            if isinstance(last, dict) and last.get("host") == creds.host:
                folders = str(last.get("folders") or "").strip()
        except (sqlite3.Error, ValueError):
            pass
    if creds.folder:
        folders = ", ".join(inbox.named_folders(creds.folder))
    where = f"the folder{'s' if ',' in folders else ''} {folders}" if folders else "All Mail, or the inbox and archive"
    return f"{where} at {creds.host}"


def mail_check(cfg: dict[str, Any] | None) -> dict[str, Any]:
    """Where replies are read from and whether the last read worked, as {"ok", "what", "fix"}. None means it's
    optional and not set up. A check that failed on the Gmail connector itself also has a "link" to where it's mended."""
    source = (cfg or {}).get("inbox", {}).get("source", "imap")
    last_ok, trouble = last_mail_check(source)
    if trouble:
        mend = mail.connector_help(trouble) if source == mail.SOURCE else None
        if mend:
            return {"ok": False, "what": "Reply detection's last check failed", "link": mend["link"],
                    "fix": f"{trouble}\n{mend['steps']}\nThen try again with `pyrite inbox`."}
        return {"ok": False, "what": "Reply detection's last check failed", "fix": f"{trouble}\nTry again with `pyrite inbox`."}
    if IS_EXAMPLE and last_ok:
        # The demo's replies come from a made-up inbox it lists on the Sources tab, which no login stands behind.
        return {"ok": True, "what": "Reply detection reads the demo's made-up inbox",
                "fix": "In your own workspace, docs/mail.md says how to set it up."}
    if source == "gmail":
        return {"ok": True, "what": "Reply detection reads Gmail through Claude Code", "fix": "Test it with `pyrite inbox`."}
    if inbox.CREDENTIALS_PATH.exists():
        return {"ok": True, "what": f"Reply detection reads {imap_place()}, with the login in {inbox.CREDENTIALS_PATH}",
                "fix": "Test it with `pyrite inbox`."}
    if last_ok and not IS_EXAMPLE:
        # Read before, so it was set up: on another computer, whose login file didn't come with the workspace (#254).
        return {"ok": None, "what": f"Mail was read here before, last on {last_ok[:10]}, but its login file isn't on this computer",
                "fix": f"If this workspace came from another computer, copy {inbox.CREDENTIALS_PATH} from there and keep it private to "
                       "you, or make it again as docs/mail.md says."}
    return {"ok": None, "what": "Reply detection isn't set up", "fix": 'Optional. See docs/mail.md.'}


# What each thing `tool_checks` looks for is for, and what still works without it, for the Profile tab's Tools check.
# `required` ones stop drafts from being built. Claude Code and mail are set up on the Settings tab, which `settings` opens.
TOOLS_ABOUT: dict[str, dict[str, Any]] = {
    "docx": {"name": "python-docx", "required": True,
             "for": "Builds each resume and cover letter as a Word document from its Markdown.",
             "without": "No draft can be built, so none is ever ready to send. Finding and scoring jobs still work."},
    "pdf": {"name": "LibreOffice or Word", "required": True,
            "for": "Turns each Word document into the PDF you send.",
            "without": "No draft can be built, so none is ever ready to send. Finding and scoring jobs still work."},
    "pdftotext": {"name": "pdftotext", "required": False,
                  "for": "Reads each PDF back as an applicant tracking system would, to catch text that comes out garbled.",
                  "without": "That one check is skipped. Everything else works."},
    "notify": {"name": "Notifications", "required": False,
               "for": "Shows the confirmation code a change that lets drafts say more asks for, and the notifications "
                      "turned on under Settings › Dashboard.",
               "without": "Run `pyrite code` in a terminal to see each code instead, and open the dashboard to see what runs found."},
    "claude": {"name": "Claude Code", "required": False, "settings": "settings/claude",
               "for": "Writes the drafts in the daily run, and runs Refresh resume, Interview prep and reading Gmail.",
               "without": "Everything else: finding and scoring jobs, the fact check, building drafts you write, and "
                          "tracking applications."},
    "mail": {"name": "Reply detection", "required": False, "settings": "settings/mail",
             "for": "Points out mail that looks like a reply, an interview or a rejection, on the job and the to-do list. "
                    "You log what it was with the job's buttons.",
             "without": "You mark replies yourself with each job's buttons."},
    "updates": {"name": "Updates", "required": False,
                "for": "Brings in each new version of Pyrite from GitHub with a click, under Update available.",
                "without": "Everything works, but Pyrite stays at this version until you get it again."},
}


LIBREOFFICE_HELP = ("Install LibreOffice from https://www.libreoffice.org/download/, or on a Mac with Homebrew, "
                    "`brew install --cask libreoffice`, or on Debian or Ubuntu, `sudo apt install libreoffice-writer`.")


PDFTOTEXT_HELP = ("Git for Windows includes it. On a Mac with Homebrew, `brew install poppler`, or on Debian or Ubuntu, "
                  "`sudo apt install poppler-utils`.")


def program_checks() -> list[dict[str, Any]]:
    """The programs that build the documents, each as {"id", "ok": True | False | None, "what", "fix"} with what
    TOOLS_ABOUT says of it. None means optional and missing. Each is a quick look, so the Profile tab can ask often."""
    found: list[dict[str, Any]] = []
    has_docx = importlib.util.find_spec("docx") is not None
    found.append({"id": "docx", "ok": has_docx, "what": "python-docx, which builds the documents", "fix": "" if has_docx else install_fix()})
    if find_soffice():
        found.append({"id": "pdf", "ok": True, "what": "LibreOffice, which makes the PDFs", "fix": ""})
    elif _word_installed():
        found.append({"id": "pdf", "ok": True, "what": "Word, which makes the PDFs", "fix": "LibreOffice is used instead when `soffice` is on PATH."})
    else:
        found.append({"id": "pdf", "ok": False, "what": "Something to make PDFs: LibreOffice or Word",
                      "fix": f"{LIBREOFFICE_HELP} Until then `pyrite finish` can't build a draft."})
    found.append({"id": "pdftotext", "ok": True if shutil.which("pdftotext") else None,
                  "what": "poppler's pdftotext, which reads each PDF back as a parser would",
                  "fix": "" if shutil.which("pdftotext") else f"Optional. {PDFTOTEXT_HELP} Without it that step is skipped."})
    return [{**check, **TOOLS_ABOUT[check["id"]]} for check in found]


def program_todos() -> list[dict[str, Any]]:
    """The programs every draft needs that are missing, as to-dos that name the Profile tab's Tools check section."""
    return [{"severity": "bad", "what": f"{check['name']} isn't on this computer, so no draft can be built.",
             "fix": check["fix"], "step": "tools"}
            for check in program_checks() if check["required"] and check["ok"] is False]


def tool_checks(cfg: dict[str, Any] | None, claude: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """The programs Pyrite uses, each as {"id", "ok": True | False | None, "what", "fix"} with what TOOLS_ABOUT says
    of it. None means optional and missing. `claude` is Claude Code's answer if it's been asked already, since asking
    takes a second or two."""
    return [*program_checks(), *notify_check(), {"id": "claude", **(claude or claude_check()), **TOOLS_ABOUT["claude"]},
            {"id": "mail", **mail_check(cfg), **TOOLS_ABOUT["mail"]}, {"id": "updates", **updates_check(cfg), **TOOLS_ABOUT["updates"]}]


def notify_check() -> list[dict[str, Any]]:
    """On Linux, whether notify-send is here to show a confirmation code, which not every desktop has, and on a Mac,
    osascript, with what Pyrite can't confirm: macOS takes a notification whether or not it's allowed to show (#556).
    Windows always has a way, so there's nothing to check there. Optional, since `pyrite code` shows the code too."""
    if sys.platform == "win32":
        return []
    if sys.platform == "darwin":
        code = f"run `{command_line('code')}` in a terminal to see a code"
        if not shutil.which("osascript"):
            return [{"id": "notify", "ok": None, "what": "osascript isn't here, so a confirmation code can't pop up",
                     "fix": f"It comes with macOS, in /usr/bin. Until it's found, {code}.", **TOOLS_ABOUT["notify"]}]
        return [{"id": "notify", "ok": None, "unconfirmed": True,
                 "what": "Notifications go through osascript, and Pyrite can't confirm that this Mac shows them",
                 "fix": "If none pops up, allow them for Script Editor under System Settings › Notifications. Until then, "
                        f"{code}. docs/schedule.md has more under On a Mac.", **TOOLS_ABOUT["notify"]}]
    if shutil.which("notify-send"):
        return [{"id": "notify", "ok": True, "what": "notify-send, which shows confirmation codes", "fix": "", **TOOLS_ABOUT["notify"]}]
    return [{"id": "notify", "ok": None, "what": "notify-send isn't here, so a confirmation code can't pop up",
             "fix": "Optional. Install it with your desktop's notifications package, such as `sudo apt install "
                    f"libnotify-bin`. Until then, run `{command_line('code')}` in a terminal to see a code.",
             **TOOLS_ABOUT["notify"]}]


def schedule_checks() -> list[dict[str, Any]]:
    """Whether each daily run is set up here and will open this workspace with this copy of Pyrite, each as {"id", "ok",
    "what", "fix"}: False for one that never starts or opens something else, as after a move, and None for one that isn't
    set up or can't be confirmed. For `pyrite doctor`: Settings › Daily run shows the same on the dashboard."""
    from . import schedule

    if IS_EXAMPLE:
        return []
    view = schedule.view()
    runs, scheduler = view["runs"], view.get("scheduler") or ""
    again, docs = "Set it up again under Settings › Daily run.", f"{schedule.DOCS} says more."
    if not view["available"]:
        if any(run.get("set") for run in runs):  # Task Scheduler has them, and they'd open another workspace.
            return [{"id": "schedule", "ok": False, "what": view["why_not"], "fix": docs}]
        return [{"id": "schedule", "ok": None, "what": "Whether the daily runs start by themselves here couldn't be confirmed",
                 "fix": view["why_not"]}]
    if not any(run["set"] or run["elsewhere"] for run in runs):
        return [{"id": "schedule", "ok": None, "what": "Nothing starts by itself on this computer: the board check and the daily run aren't scheduled",
                 "fix": "Optional. Set them up under Settings › Daily run."}]
    found = []
    for run in runs:
        name, at = run["label"], f" for {run['time']}" if run.get("time") else ""
        ok: bool | None = False
        fix = f"{again} {docs}"
        if not run["set"]:
            other = run["elsewhere"][0] if run["elsewhere"] else None
            ok = None
            what = (f"{name} is started by {other['name']}, which Pyrite didn't set up, so whether it works couldn't be confirmed"
                    if other else f"{name} isn't scheduled on this computer, so it only runs when you start it")
            fix = docs if other else "Optional. Set it up under Settings › Daily run."
        elif run["other_copy"]:
            what = f"{name} is set up from another copy of Pyrite, so it runs that copy's code rather than this one's"
        elif run.get("other_home"):
            what = f"{name} opens another workspace, {run['other_home']}, rather than this one"
        elif run.get("unconfirmed"):
            ok, what = None, f"{name} is set{at}, but whether {scheduler} has loaded it couldn't be confirmed"
            fix = f"Run `pyrite doctor` in a terminal on this computer's own screen. {docs}"
        elif run["disabled"] and scheduler == "launchd":
            what = f"{name} is set{at}, but launchd hasn't loaded it, so it never starts"
        elif run["disabled"]:
            ok, what, fix = None, f"{name} is set{at} and turned off in {scheduler}", again
        else:
            ok, what, fix = True, f"{name} is set{at} in {scheduler}", ""
        found.append({"id": run["id"], "ok": ok, "what": what, "fix": fix})
    return found


def log_check() -> dict[str, Any]:
    """Where what goes wrong in the dashboard, or in a run it starts, is kept, since neither has a window (#789)."""
    from . import errorlog

    path = errorlog.path()
    return {"ok": True, "what": f"Errors in the dashboard and the runs it starts are kept in {path}", "fix": "" if path.is_file() else "None so far."}


def updates_check(cfg: dict[str, Any] | None = None, repo: Path | None = None) -> dict[str, Any]:
    """Whether this copy can update itself from the dashboard, a git clone with git installed, and whether it asks
    GitHub for a newer version, what that carries, and where it's turned off (#566). Optional."""
    from . import update

    repo = repo or update.CODE_ROOT
    cant = update.why_cant(repo)
    if cant:
        return {"ok": None, "what": "This copy can't update itself", "fix": cant}
    return {"ok": True, **update_check_said(cfg, update.source_name(repo))}


def update_check_said(cfg: dict[str, Any] | None, source: str = "GitHub") -> dict[str, str]:
    """What the hourly check for a newer Pyrite does under these settings, as `what` and `fix`: doctor's Updates line,
    and what making a workspace says once. `check_updates` and `auto_update` are under [dashboard] in search.toml."""
    dashboard = (cfg or {}).get("dashboard") or {}
    where = "Settings › Dashboard › Updates"
    if dashboard.get("check_updates", True) is not True:  # As server.updates_on() reads it.
        return {"what": f"Pyrite never asks {source} for a newer version, since check_updates = false",
                "fix": f"Update with git pull in Pyrite's code folder, or turn the check on under {where}."}
    when = ("while the dashboard runs, open or not, for a newer version, and installs one it finds"
            if dashboard.get("auto_update") is True else "while the dashboard is open, for a newer version")
    return {"what": f"Pyrite asks {source} once an hour, {when}",
            "fix": f"{source} sees your IP address. Nothing about you is sent. To stop it, turn off Ask GitHub for a "
                   f"newer Pyrite under {where}, or set check_updates = false under [dashboard] in profile/search.toml."}
