"""Skills and terms: the approved terms, a line per group."""
import re
from typing import Any

from .. import confirm
from ..steps import Draft, _keep_end, _list, _one_line, drafter, view_part

TERM_SPLIT = re.compile(r"([\s,;]+)")


def _term_lines(text: str) -> list[dict[str, Any]]:
    """approved-terms.txt as groups: each comment block, and the terms on the lines after it."""
    groups: list[dict[str, Any]] = [{"note": "", "terms": []}]
    for index, row in enumerate(text.splitlines()):
        stripped = row.strip()
        if stripped.startswith("#"):
            note = stripped.lstrip("#").strip()
            if groups[-1]["terms"] or not groups[-1]["note"]:
                if groups[-1]["terms"] or groups[-1]["note"]:
                    groups.append({"note": "", "terms": []})
                groups[-1]["note"] = note
            else:
                groups[-1]["note"] += " " + note
            continue
        for word in (w for w in re.split(r"[\s,;]+", stripped) if w):
            groups[-1]["terms"].append({"line": index, "term": word})
    return [group for group in groups if group["terms"]]


@drafter("skills")
def _skills(texts: dict[str, Any], cfg: dict[str, Any], edits: dict[str, Any]) -> Draft:
    out = dict(texts)
    text = texts["terms"]
    lines = text.splitlines(keepends=True)
    eol = "\r\n" if "\r\n" in text else "\n"
    count = 0
    notes: list[str] = []
    drops: dict[int, list[str]] = {}
    for raw in _list(edits.get("drop"), "Terms to remove"):
        line, term = (raw.get("line"), raw.get("term")) if isinstance(raw, dict) else (None, None)
        if not isinstance(line, int) or not 0 <= line < len(lines) or lines[line].lstrip().startswith("#") \
                or term not in re.split(r"[\s,;]+", lines[line].strip()):
            raise ValueError("approved-terms.txt has changed since the page read it. Reload and try again.")
        drops.setdefault(line, []).append(term)
    for line in sorted(drops, reverse=True):
        pieces = TERM_SPLIT.split(lines[line].rstrip("\r\n"))
        for term in drops[line]:
            at = next(i for i in range(0, len(pieces), 2) if pieces[i] == term)
            # The term goes with the separator after it, or before it if it's last.
            if at + 1 < len(pieces):
                del pieces[at:at + 2]
            else:
                del pieces[max(at - 1, 0):at + 1]
            count += 1
        rest = "".join(pieces)
        if rest.strip():
            lines[line] = _keep_end(lines[line], rest)
        else:
            del lines[line]
    approved = confirm._terms(text)
    added = []
    for raw in _list(edits.get("add"), "Terms to approve"):
        term = _one_line(raw, "A term")
        if not term:
            continue
        if term.startswith("#"):
            raise ValueError("A term can't start with #: that line would be read as a comment.")
        words = [w for w in re.split(r"[\s,;]+", term) if w]
        if all(word in approved for word in words):
            notes.append(f"“{term}” is approved already.")
            continue
        if len(words) > 1:
            notes.append(f"Drafts read approved-terms.txt a word at a time, so “{term}” approves "
                         f"{', '.join(f'“{w}”' for w in words)} each on its own.")
        added.append(term)
        count += 1
    if added:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += eol
        lines += [term + eol for term in added]
    out["terms"] = "".join(lines)
    return Draft(out, count, notes, {"groups": _term_lines(out["terms"])})


@view_part("skills")
def _skills_view(texts: dict[str, str], cfg: dict[str, Any]) -> dict[str, Any]:
    return {"term_groups": _term_lines(texts["terms"])}
