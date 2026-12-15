"""AI usage review: Claude's judgment of how you use AI, checked against the evidence Pyrite counted, and what that
evidence is counted from.

The review itself is the AI's, so no form on the Profile tab writes its text, and nothing here touches profile/ai-usage.
The section's drafter changes one thing: the three lists under [ai_usage] in search.toml, transcripts, repos and
authors, which say what Gather evidence reads. It refuses an edit to anything else. What the section does to the review
goes through aiusage, never profile.write: gathering the evidence again, starting the run, and hiding or showing a line,
which is kept apart from the sealed text.
"""
import re
from typing import Any

from .. import aiusage, tomledit
from ..steps import Draft, _config, _list, _one_line, drafter, view_part

# What each list holds, as a refusal names it.
LABELS = {"transcripts": "Transcript folders", "repos": "Repositories", "authors": "Author emails"}
# A path is a line of text, not a document: a few hundred characters is already a long one.
MAX_CHARS = 1000
MAX_EMAIL = 254
# An email address as git records an author's: no name, no angle brackets, nothing that would split a list.
AUTHOR = re.compile(r"[^@\s<>,;\"'()\[\]]+@[^@\s<>,;\"'()\[\]]+\.[^@\s<>,;\"'()\[\]]+")


def _wanted(key: str, value: Any) -> list[str]:
    """A list as the form sends it, trimmed, with blanks and repeats left out, and refused if it can't be one."""
    label = LABELS[key]
    found: list[str] = []
    seen: set[str] = set()
    for raw in _list(value, label, str):
        item = _one_line(raw, f"An entry under {label.lower()}")
        if not item:
            continue
        if key == "authors":
            if len(item) > MAX_EMAIL or not AUTHOR.fullmatch(item):
                raise ValueError(f"“{item}” doesn't look like an email address. Author emails are the addresses your "
                                 "commits are signed with, such as you@example.com, with no name beside them.")
        elif len(item) > MAX_CHARS:
            raise ValueError(f"A path under {label.lower()} can be at most {MAX_CHARS} characters.")
        if _same(key, item) in seen:
            continue
        seen.add(_same(key, item))
        found.append(item)
        # Refused as soon as it's past the most, so a list far longer than any form sends isn't worked through.
        if len(found) > aiusage.MAX_PATHS:
            raise ValueError(f"{label} can name at most {aiusage.MAX_PATHS}, and this names more.")
    return found


def _same(key: str, item: str) -> str:
    """An entry as the page tells it from another: trimmed, and an email whatever its case."""
    return item.strip().casefold() if key == "authors" else item.strip()


def _path_notes(key: str, paths: list[str]) -> list[str]:
    """What's off about the folders and repositories named, found by looking only at what's named: whether each path
    exists and is a folder, and for transcripts whether it, or a folder in it, holds .jsonl files. Nothing is read."""
    notes = []
    for written in paths:
        try:
            place = aiusage._place(written)
            if not place.exists():
                notes.append(f"{written} doesn't exist on this computer, so Gather evidence will say it wasn't read.")
            elif not place.is_dir():
                notes.append(f"{written} isn't a folder, so Gather evidence will say it wasn't read.")
            elif key == "transcripts" and not aiusage._projects(place):
                notes.append(f"{written} holds no Claude Code transcripts (.jsonl files), in it or in a folder in it. "
                             "Claude Code keeps them under ~/.claude/projects.")
        except (OSError, RuntimeError, ValueError):
            notes.append(f"{written} can't be looked in from here.")
    return notes


@drafter("ai_usage")
def _ai_usage(texts: dict[str, Any], cfg: dict[str, Any], edits: dict[str, Any]) -> Draft:
    other = sorted(set(edits) - set(aiusage.SETTING_KEYS))
    if other:
        raise ValueError("Only transcripts, repos and authors under [ai_usage] can be changed here. The review is the AI's, "
                         "so its text can't be edited: hide a line instead, or run it again.")
    section = cfg.get("ai_usage")
    if section is not None and not isinstance(section, dict):
        raise ValueError(aiusage.problems(cfg)[0])
    section = section or {}
    out = dict(texts)
    config = texts["config"]
    named = aiusage.settings(cfg)
    count = 0
    for key in aiusage.SETTING_KEYS:
        if key not in edits:
            continue
        wanted = _wanted(key, edits[key])
        keep = {_same(key, item) for item in wanted}
        # The page opens with each list as the view shows it, and drafts it straight away. A list it sends back as
        # shown is left as written, so what the view can't show (a blank entry, spaces around a path, an email twice in
        # two cases, a setting that isn't a list of text) is never changed by opening the section: problems() below
        # names a setting written wrong instead.
        if keep == {_same(key, item) for item in named[key]}:
            continue
        current = section.get(key)
        if current is not None and not (isinstance(current, list) and all(isinstance(item, str) for item in current)):
            # Written by hand as something other than a list of text, so it's replaced whole, or taken out.
            config = (tomledit.set_value(config, "ai_usage", key, wanted, literal=True) if wanted
                      else tomledit.delete_value(config, "ai_usage", key))
            count += max(len(wanted), 1)
            continue
        before = list(current or [])
        have = {_same(key, item) for item in before}
        remove = [item for item in before if _same(key, item) not in keep]
        add = [item for item in wanted if _same(key, item) not in have]
        if not wanted:
            # Nothing named reads nothing, as no key does, so taking off the last one takes the key.
            config = tomledit.delete_value(config, "ai_usage", key)
        else:
            config = tomledit.edit_list(config, "ai_usage", key, remove=remove, add=add, literal=True)
        count += max(len(remove) + len(add), 1)
    out["config"] = config
    new_cfg = _config(config)
    problems = aiusage.problems(new_cfg)
    if problems:
        raise ValueError(problems[0])
    after = aiusage.settings(new_cfg)
    notes: list[str] = []
    for key in ("transcripts", "repos"):
        if key in edits:
            notes += _path_notes(key, after[key])
    if after != named:
        notes.append("Saving changes what Gather evidence reads, not the evidence on file. Gather evidence once it's saved "
                     "to count from these. New evidence puts a sealed review out of date until it's run again.")
    return Draft(out, count, notes, {"settings": after})


@view_part("ai_usage")
def _ai_usage_view(texts: dict[str, str], cfg: dict[str, Any]) -> dict[str, Any]:
    try:
        found = aiusage.state(cfg)
    except (OSError, ValueError):
        found = {"status": "none", "why": "", "lines": [], "evidence": {"problem": "profile/ai-usage can't be read."}}
    return {"ai_usage": {**found, "settings": aiusage.settings(cfg), "max_paths": aiusage.MAX_PATHS}}
