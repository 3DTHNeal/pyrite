"""The lines under "Unsupported" that no pattern blocks, as a list you review once rather than a warning that never ends.

The assay blocks an unsupported claim by pattern alone, so a line with no pattern under [guard] unsupported is a rule
only the drafter is told: a draft can make the claim and pass the fact check. A "no" on Gaps to answer adds such a line,
so the list grows with every honest answer, and writing a pattern for each is more than most of them need.

So each line is listed with how many applications' notes raise it as a gap, most first, and you either block it with a
pattern on Off limits or whitelist it with a reason. A whitelisted line stays under Unsupported, where the drafter still
reads it, and your reason goes under it as a note the drafter reads too (reviewnotes), so it's evidence about you. The
unsent drafts that list it as a gap are flagged for rework, since they were written without the reason. Once every line
has been looked at, Off limits is done, and it asks again only for a line that's new. The fact check reads facts.md
without its comments, so nothing it approves or blocks changes. Which lines you've whitelisted is kept in
data/unenforced-reviewed.json, beside the gap answers.
"""
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import checks, forms, gaps, reviewnotes, settings, store

FILE = "unenforced-reviewed.json"
MAX_REASON = 300


def key(line: str) -> str:
    """A line as the whitelist matches it: case and spacing don't make it another line."""
    return re.sub(r"\s+", " ", line).strip().casefold()


def _path(root: Path | None = None) -> Path:
    return (root or store.ROOT) / "data" / FILE


def whitelisted(root: Path | None = None) -> list[dict[str, Any]]:
    """Every whitelisted line, oldest first. A file that won't read counts as none, so the lines are asked about again
    rather than passed over."""
    try:
        found = json.loads(_path(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rows = found.get("whitelisted") if isinstance(found, dict) else None
    return [row for row in rows or [] if isinstance(row, dict) and isinstance(row.get("line"), str) and row.get("reason")]


def _save(rows: list[dict[str, Any]], root: Path | None = None) -> None:
    path = _path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    settings._write(path, json.dumps({"whitelisted": rows}, indent=2, ensure_ascii=False) + "\n")


def _config(root: Path) -> dict[str, Any]:
    try:
        return store.read_config(root / "profile" / "search.toml")
    except (OSError, ValueError, SystemExit):
        return {}


def loose(cfg: dict[str, Any], root: Path, read: Callable[[str], str] | None = None) -> list[tuple[str, str]]:
    """The lines under Unsupported no pattern blocks, each with the file that lists it, as `checks` finds them."""
    def text(rel: str) -> str:
        try:
            return (root / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            return ""
    return checks.unenforced_claims(cfg, read or text)


def open_lines(cfg: dict[str, Any], root: Path, read: Callable[[str], str] | None = None) -> list[tuple[str, str]]:
    """The lines no pattern blocks that aren't whitelisted: what Off limits still asks you to look at."""
    done = {key(row["line"]) for row in whitelisted(root)}
    return [(line, rel) for line, rel in loose(cfg, root, read) if key(line) not in done]


def reviewed_count(cfg: dict[str, Any], root: Path | None = None) -> int:
    """How many of the lines no pattern blocks are whitelisted, without reading any application's notes."""
    root = root or store.ROOT
    done = {key(row["line"]) for row in whitelisted(root)}
    return len({key(line) for line, _rel in loose(cfg, root)} & done)


def _mentions(lines: list[str], root: Path) -> dict[str, list[str]]:
    """For each line, the application folders whose notes list a gap naming the same requirement, by the words Gaps to
    answer groups by."""
    found, _folders = gaps.read_all(root)
    out = {}
    for line in lines:
        words = gaps.tokens(line)
        out[line] = list(dict.fromkeys(gap.folder for gap in found if gaps.same(words, gap.tokens)))
    return out


def review(root: Path | None = None, cfg: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Every line under Unsupported no pattern blocks, whitelisted or not, most mentioned in applications' notes first,
    for Off limits to show and keep for reference."""
    root = root or store.ROOT
    cfg = cfg if cfg is not None else _config(root)
    rows = {key(row["line"]): row for row in whitelisted(root)}
    lines = list({key(line): (line, rel) for line, rel in reversed(loose(cfg, root))}.values())[::-1]
    mentions = _mentions([line for line, _rel in lines], root)
    out: list[dict[str, Any]] = []
    for line, rel in lines:
        row = rows.get(key(line))
        out.append({"line": line, "file": rel, "mentions": len(mentions[line]), "folders": mentions[line],
                    "state": "whitelisted" if row else "open",
                    "reason": row["reason"] if row else None, "at": row.get("at") if row else None})
    out.sort(key=lambda row: (-int(row["mentions"]), str(row["line"]).casefold()))
    return out


def _reason(value: object) -> str:
    text = forms.one_line(value if isinstance(value, str) else "", "The reason")
    if not text:
        raise ValueError("Say why, in a few words: the reason is kept with each line for reference.")
    if len(text) > MAX_REASON:
        raise ValueError(f"The reason is over {MAX_REASON} characters. Keep it to a line.")
    return text


def _write_facts(change, reason: str) -> None:
    """Rewrite facts.md with `change` applied, kept in History under Off limits, when it changes anything."""
    from . import profile  # Here, since profile reads this module for Off limits' summary.

    before = profile.read("facts")
    after = change(before)
    if after != before:
        # Based on the text read here, so a save made in between is refused rather than overwritten.
        profile.write({"facts": after}, {"facts": profile.version(before)}, reason, "offlimits")


def _flag(conn, made: list[dict[str, Any]], root: Path) -> list[int]:
    """Flag the unsent drafts whose notes list a gap naming a whitelisted line, since they were written without your
    reason, the way an answer on Gaps to answer flags them."""
    found = gaps.view(conn, root)
    # Each group once, however many of the lines name it, so a draft isn't told the same thing twice.
    groups = {group["id"]: (group, row) for row in made for group in found["groups"]
              if any(gaps.same(gaps.tokens(row["line"]), gaps.tokens(member["name"])) for member in group["members"])}
    flagged: list[int] = []
    for group, row in groups.values():
        flagged += gaps.flag(conn, group, {"answer": "dismissed", "reason": row["reason"]})
    return list(dict.fromkeys(flagged))


def whitelist(lines: object, reason: object, root: Path | None = None, cfg: dict[str, Any] | None = None,
              conn=None) -> list[dict[str, Any]]:
    """Whitelist lines no pattern blocks, each with the reason, so Off limits stops asking about them. The reason goes
    into facts.md under the line, as a note the drafter reads and the fact check reads past, and with `conn`, the unsent
    drafts that list the line as a gap are flagged for rework, since they were written without it. Only a line that's
    listed now and has no pattern can be whitelisted: anything else means the page is out of date."""
    if store.IS_EXAMPLE:
        raise ValueError("This is the demo, so its lists can't be reviewed.")
    root = root or store.ROOT
    why = _reason(reason)
    wanted = [line for line in lines if isinstance(line, str)] if isinstance(lines, list) else []
    if not wanted:
        raise ValueError("Choose the lines to stop asking about.")
    current = {key(line): line for line, _rel in loose(cfg if cfg is not None else _config(root), root)}
    if any(key(line) not in current for line in wanted):
        raise ValueError("A line has changed, or a pattern blocks it now, since the page read it. Reload and try again.")
    keys = list(dict.fromkeys(key(line) for line in wanted))
    made = [{"line": current[k], "reason": why, "at": store.now()} for k in keys]

    def noted(facts: str) -> str:
        for row in made:
            facts = reviewnotes.with_line_note(facts, row["line"], why)
        return facts
    _write_facts(noted, f"Off limits: stopped asking about {len(made)} line{'' if len(made) == 1 else 's'} with a reason")
    rows = [row for row in whitelisted(root) if key(row["line"]) not in set(keys)] + made
    _save(rows, root)
    if conn is not None:
        _flag(conn, made, root)
    return made


def forget(line: str, root: Path | None = None) -> bool:
    """Ask about a whitelisted line again, taking its reason out of facts.md. False when it wasn't whitelisted."""
    if store.IS_EXAMPLE:
        raise ValueError("This is the demo, so its lists can't be reviewed.")
    rows = whitelisted(root)
    left = [row for row in rows if key(row["line"]) != key(line)]
    if len(left) == len(rows):
        return False
    _write_facts(lambda facts: reviewnotes.without_line_note(facts, line), "Off limits: asked about a line again")
    _save(left, root)
    return True
