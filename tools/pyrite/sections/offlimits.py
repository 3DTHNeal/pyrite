"""Off limits: what's never to be named, and what's not true, with the patterns that block them."""
import re
from collections.abc import Callable
from typing import Any

from assay import factbank
from assay.names import term_pattern

from .. import checks, factsdoc, profile, store, tomledit, unenforced
from ..steps import Draft, Plan, _list, _one_line, _pattern, _reader, _section_end, drafter, view_part

DO_NOT_USE_TITLE = "Do not use"
UNSUPPORTED_TITLE = "Unsupported, so don't claim without new evidence"


def _excluded(doc: factsdoc.Doc, kind: str) -> factsdoc.Section | None:
    """The fact bank's Do not use section (never) or its Unsupported one (nottrue)."""
    for section in doc.sections():
        if section.kind != "excluded":
            continue
        is_never = bool(factbank.DO_NOT_USE_SECTION.match(section.title))
        if is_never == (kind == "never"):
            return section
    return None


def _by_name(cfg: dict[str, Any], read: Callable[[str], str]) -> dict[str, Any]:
    """The names under "Do not use" that the assay blocks with no pattern of their own, and the ones it can't block
    that way because your sources also state them."""
    blocked, shared = checks.listed_terms(cfg, read)
    return {"blocked": [term for term, _pattern, _rel in blocked], "shared": [term for term, _rel in shared]}


@drafter("offlimits")
def _offlimits(texts: dict[str, Any], cfg: dict[str, Any], edits: dict[str, Any]) -> Draft:
    out = dict(texts)
    notes: list[str] = []
    guard = cfg.get("guard", {})
    name = str(cfg.get("candidate", {}).get("name", ""))
    doc = factsdoc.Doc(texts["facts"])
    plan = Plan()
    config = texts["config"]
    lists = {}
    adds: dict[str, list[str]] = {}
    count = 0
    for kind, key in (("never", "forbidden"), ("nottrue", "unsupported")):
        change = edits.get(kind) or {}
        if not isinstance(change, dict):
            raise ValueError("Nothing to change.")
        section = _excluded(doc, kind)
        items = {item.line: item for item in doc.items(section)} if section else {}
        for line in _list(change.get("drop_items"), "Items to remove", int):
            if line not in items:
                raise ValueError("A line in facts.md has moved since the page read it. Reload and try again.")
            plan.delete(line, items[line].end)
            count += 1
        drop = set(_list(change.get("drop_patterns"), "Patterns to remove", str))
        patterns = [p for p in guard.get(key, []) if p not in drop]
        count += len(guard.get(key, [])) - len(patterns)
        remaining = [item.text for line, item in items.items() if line not in set(change.get("drop_items") or [])]
        adds[kind] = []
        for raw in _list(change.get("add"), "Terms to block"):
            term = _one_line(raw, "A term")
            if not term:
                continue
            made = term_pattern(term)
            listed = any(re.search(made, text, re.I) for text in remaining + adds[kind])
            blocked = any(re.search(p, term, re.I) for p in patterns)
            if listed and blocked:
                notes.append(f"“{term}” is blocked already.")
                continue
            if not listed:
                adds[kind].append(term)
            if not blocked:
                patterns.append(made)
            count += 1
        for raw in _list(change.get("add_patterns"), "Patterns to add"):
            pattern = _pattern(raw)
            if pattern not in patterns:
                patterns.append(pattern)
                count += 1
        if key == "forbidden":
            for pattern in patterns:
                if name and pattern not in guard.get(key, []) and re.search(pattern, name, re.I):
                    raise ValueError(f"{pattern!r} matches your own name, so every draft would be blocked.")
        if patterns != guard.get(key, []):
            config = tomledit.edit_list(config, "guard", key, remove=drop,
                                        add=[p for p in patterns if p not in guard.get(key, [])], literal=True)
        lists[key] = patterns
        if section and adds[kind]:
            found = doc.items(section)
            at = max((item.end for item in found), default=_section_end(doc, section))
            plan.insert(at, [f"- {term}" for term in adds[kind]])
    plan.apply(doc)
    for kind, title in (("never", DO_NOT_USE_TITLE), ("nottrue", UNSUPPORTED_TITLE)):
        if adds[kind] and not _excluded(doc, kind):
            doc.add_section(title, adds[kind])
    out["facts"] = doc.render()
    out["config"] = config

    titles = profile.known_titles(cfg)
    for employer in factsdoc.Doc(out["facts"]).timeline(titles)[0]:
        for pattern in lists["forbidden"]:
            if pattern not in guard.get("forbidden", []) and re.search(pattern, employer.name, re.I):
                notes.append(f"{pattern!r} matches {employer.name}, an employer in your work history, so every draft "
                             "that names it will be blocked.")
    new_guard = {**guard, "forbidden": lists["forbidden"], "unsupported": lists["unsupported"]}
    test = _one_line(edits.get("test"), "The sentence to test")
    return Draft(out, count, notes, {
        "test": checks.explain(test, checks.with_listed(new_guard, cfg, _reader(out))) if test else None,
        "by_name": _by_name({**cfg, "guard": new_guard}, _reader(out)),
        "patterns": {"never": lists["forbidden"], "nottrue": lists["unsupported"]},
    })


@view_part("offlimits")
def _offlimits_view(texts: dict[str, str], cfg: dict[str, Any]) -> dict[str, Any]:
    """The off-limits lists with their patterns, and the names listed by name only."""
    doc = factsdoc.Doc(texts["facts"])
    guard = cfg.get("guard", {})
    lists = {}
    for kind, key in (("never", "forbidden"), ("nottrue", "unsupported")):
        section = _excluded(doc, kind)
        lists[kind] = {
            "section": section.title if section else None,
            "items": [{"line": item.line, "text": item.text} for item in doc.items(section)] if section else [],
            "patterns": list(guard.get(key, [])),
        }
    return {"off_limits_lists": {**lists, "by_name": _by_name(cfg, _reader(texts)),
                                 "unenforced": unenforced.review(store.ROOT, cfg)}}
