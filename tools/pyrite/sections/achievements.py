"""Achievements: the facts a line at a time, the builder that words one, and the wording rules in run notes."""
import re
from typing import Any

from .. import factsdoc, forms, nearfact, runnotes
from ..steps import Draft, Plan, _fact_notes, _list, _one_line, _section_end, drafter, view_part

WORDING = re.compile(r"(?P<indent>[ \t]*)[-*][ \t]+\*\*Wording:?\*\*:?")
VAGUE = re.compile(r"\b(?:significantly|various|many|several|helped|greatly|substantially|numerous|a lot of)\b", re.I)
LEAD_VERB = re.compile(r"(led|managed|directed|headed)\b", re.I)
LEAD_TITLE = re.compile(r"\b(?:lead|manager|principal|staff|director|head|vp|chief|architect)\b", re.I)
MANAGER_TITLE = re.compile(r"\b(?:manager|director|head|vp|chief)\b", re.I)


def _wording(text: str) -> list[str]:
    """The wording rules in run-notes.md: the "**Wording:**" bullet and the bullets under it."""
    lines = text.splitlines()
    for index, row in enumerate(lines):
        match = WORDING.match(row)
        if not match:
            continue
        rules = [row[match.end():].strip()] if row[match.end():].strip() else []
        for sub in lines[index + 1:]:
            if not sub.strip() or len(sub) - len(sub.lstrip()) <= len(match["indent"]):
                break
            if rules and not factsdoc.BULLET.fullmatch(sub):
                rules[-1] += f" {sub.strip()}"  # The line above, wrapped.
            else:
                rules.append(sub.strip().lstrip("-*").strip())
        return rules
    return []


def _add_wording(text: str, rules: list[str]) -> str:
    """run-notes.md with rules added under its "**Wording:**" bullet, which is added if it isn't there."""
    if not text.strip():
        return "# Run notes\n\n- **Wording:**\n" + "".join(f"  - {rule}\n" for rule in rules)
    doc = factsdoc.Doc(text)
    for index in range(len(doc.lines)):
        match = WORDING.match(doc.bare(index))
        if match:
            end = index + 1
            while end < len(doc.lines) and doc.bare(end).strip() and \
                    len(doc.bare(end)) - len(doc.bare(end).lstrip()) > len(match["indent"]):
                end += 1
            doc.insert(end, [f"{match['indent']}  - {rule}" for rule in rules])
            return doc.render()
    runnotes.append(doc, ["- **Wording:**", *(f"  - {rule}" for rule in rules)])
    return doc.render()


def compose(builder: dict[str, Any]) -> dict[str, Any]:
    """An achievement builder's answers as one fact line, with what's worth a second look before adding it."""
    did = _one_line(builder.get("did"), "What you did").rstrip(".")
    before = _one_line(builder.get("before"), "Before")
    after = _one_line(builder.get("after"), "After")
    where = _one_line(builder.get("where"), "Where it was measured")
    role = _one_line(builder.get("role"), "The role")
    text = did
    if before and after:
        text += f" from {before} to {after}"
    elif after:
        text += f" to {after}"
    if where:
        text += f" {where}"
    flags = []
    if VAGUE.search(text):
        flags.append("Words like “significantly” or “helped” read as filler. Say what changed.")
    if "%" in text and not where:
        flags.append("A percentage with no setting reads as company-wide. Say where it was measured.")
    if did and not re.search(r"\d", text):
        flags.append("No number. That's fine for scope, but a result with a number is stronger.")
    verb = LEAD_VERB.match(did)
    if role and verb:
        if verb.group(1).lower() == "managed" and not MANAGER_TITLE.search(role):
            flags.append(f"“Managed” needs a management title, and {role} isn't one. Say what you built, or who you worked with.")
        elif not LEAD_TITLE.search(role):
            flags.append(f"“{verb.group(1).capitalize()}” on a {role} role can read as a title claim. Say who you led, or what you built.")
    return {"text": text, "flags": flags, "where": where}


def _fact_text(raw) -> str:
    text = _one_line(raw, "A fact")
    return re.sub(r"^[-*]\s+", "", text).strip()


def _still_said(before: str, after: str, facts: list[str]) -> None:
    """Refuse a save that would leave a fact on the form other than as it says there or where drafts can't claim it, or
    change what's off limits, as taking out a heading can when a list that approves nothing is right above."""
    was, now = factsdoc.Doc(before), factsdoc.Doc(after)
    said = {factsdoc.split_id(item.text)[0] for section in now.sections() if section.kind == "facts" for item in now.items(section)}
    if any(text not in said for text in facts) or was.off_limits() != now.off_limits():
        raise ValueError("That would change what the lines around it in facts.md count as, so nothing was changed. "
                         "Make this change in the file itself.")


@drafter("achievements")
def _achievements(texts: dict[str, Any], cfg: dict[str, Any], edits: dict[str, Any]) -> Draft:
    out = dict(texts)
    notes: list[str] = []
    count = 0
    doc = factsdoc.Doc(texts["facts"])
    sections = {s.start: s for s in doc.sections() if s.kind == "facts"}
    titles = {s.title.lower() for s in doc.sections()}
    plan = Plan()
    added: list[tuple[str, list[str]]] = []
    touched: list[str] = []
    blocked: list[str] = []
    # Ids a draft cites facts by (#210). Once the bank uses any, a new fact gets one, so it can be cited too.
    taken = factsdoc.ids_in(texts["facts"])
    using = bool(taken)
    wanted_facts: list[str] = []

    def with_id(text: str) -> str:
        wording, typed = factsdoc.split_id(text)
        if typed:
            taken.add(typed)
            return text
        return f"{wording} {{#{factsdoc.new_id(wording, taken)}}}" if using else text

    # Give every fact an id, which turns binding on: each number in a draft must then cite the fact it's from.
    using = using or bool(edits.get("ids"))
    if "sections" in edits:
        seen: set[int] = set()
        for raw in _list(edits["sections"], "Sections"):
            if not isinstance(raw, dict):
                raise ValueError("A section should be a title and facts.")
            title = _one_line(raw.get("title"), "A section's title").lstrip("#").strip()
            line = raw.get("line")
            section = sections.get(line) if isinstance(line, int) else None
            shown = {item.line: factsdoc.split_id(item.text)[0] for item in doc.items(section)} if section else {}
            facts = []
            for item in _list(raw.get("items"), "Facts"):
                if not isinstance(item, dict):
                    raise ValueError("A fact should be its text.")
                if item.get("line") is not None and shown.get(item["line"]) == item.get("text"):
                    facts.append((item["line"], shown[item["line"]]))
                    continue  # As it was, whatever it holds.
                text = forms.outside_comments(_fact_text(item.get("text")), "A fact")
                if not text:
                    if item.get("line") is None:
                        continue
                    raise ValueError("A fact can't be empty. Remove it instead.")
                facts.append((item.get("line"), text))
                if item.get("blocked") is True:
                    blocked.append(factsdoc.split_id(text)[0])
            wanted_facts += [factsdoc.split_id(text)[0] for _, text in facts]
            if not title and not (section and not section.title):
                if line is None and not facts:
                    continue
                raise ValueError("Every section needs a title.")
            if section is None or title != section.title:
                forms.outside_comments(title, "A section's title")
            kind = factsdoc.Section(title, 0, 0).kind
            if kind != "facts":
                what = {"excluded": "list of what drafts may not claim", "confirmed": "list of lines you confirmed"}.get(kind, f"{kind} section")
                raise ValueError(f"“{title}” would read as a {what}, not one of facts. Choose another title.")
            if not isinstance(line, int):
                if title.lower() in titles:
                    raise ValueError(f"There's a section called “{title}” already.")
                titles.add(title.lower())
                added.append((title, [with_id(text) for _, text in facts]))
                touched += [factsdoc.split_id(text)[0] for _, text in facts]
                count += 1 + len(facts)
                continue
            if section is None:
                raise ValueError("A section has moved in facts.md since the page read it. Reload and try again.")
            seen.add(line)
            if title != section.title:
                plan.change(doc.retitled(section, title))
                count += 1
            every = doc.items(section)
            items = {item.line: item for item in every if item.level == 0}
            wanted = {at for at, _ in facts if at is not None}
            for existing, item in items.items():
                if existing not in wanted:
                    plan.remove(doc, item.line, item.end)
                    count += 1
            for index, (at, text) in enumerate(facts):
                if at is not None:
                    if at not in items:
                        raise ValueError("A fact has moved in facts.md since the page read it. Reload and try again.")
                    was, kept = factsdoc.split_id(items[at].text)
                    if text != was:
                        # The page shows a fact without its id, so an edit keeps the id unless it types another.
                        typed = factsdoc.split_id(text)[1]
                        plan.change(doc.said(items[at], text if typed or not kept else f"{text} {{#{kept}}}"))
                        touched.append(factsdoc.split_id(text)[0])
                        count += 1
                    continue
                following = next((x for x, _ in facts[index + 1:] if x is not None), None)
                where = items[following].own[0].start if following in items else \
                    doc.below(every) if every else _section_end(doc, section)
                plan.insert(where, [f"- {with_id(text)}"])
                touched.append(factsdoc.split_id(text)[0])
                count += 1
        for start, section in sections.items():
            if start not in seen:
                plan.remove(doc, section.start, section.end)
                count += 1
    plan.apply(doc)
    for title, new_facts in added:
        doc.add_section(title, new_facts)
    if edits.get("ids"):
        ids = Plan()
        for section in doc.sections():
            if section.kind != "facts":
                continue
            for item in doc.items(section):
                if factsdoc.uncited(item):
                    # On one line first, if it's wrapped: the assay reads an id by line.
                    wording, had = factsdoc.split_id(item.text)
                    ids.change(doc.said(item, f"{wording} {{#{had or factsdoc.new_id(wording, taken)}}}"))
                    count += 1
        ids.apply(doc)
    out["facts"] = doc.render()
    if out["facts"] != texts["facts"]:
        _still_said(texts["facts"], out["facts"], wanted_facts)

    rules = []
    for raw in _list(edits.get("wording"), "Wording rules"):
        keep = _one_line(raw.get("keep") if isinstance(raw, dict) else None, "The wording to keep")
        fact = _fact_text(raw.get("fact") if isinstance(raw, dict) else None)
        if keep and fact in touched:
            short = fact if len(fact) <= 60 else fact[:57].rstrip() + "…"
            rules.append(f"Keep “{keep}” with “{short}”.")
    if rules:
        out["run_notes"] = _add_wording(texts["run_notes"], rules)
        count += len(rules)

    notes += _fact_notes(texts, cfg, touched)
    # What a line sent here from a blocked draft disagrees with in the bank as it would be saved (#629).
    bank = nearfact.facts(out["facts"]) if blocked else []
    clashes = [{"text": text, "facts": found} for text in dict.fromkeys(blocked) if (found := nearfact.clashes(text, bank, blocked))]
    builder = edits.get("builder")
    return Draft(out, count, notes, {
        "builder": compose(builder) if isinstance(builder, dict) else None,
        "wording": _wording(out["run_notes"]),
        "clashes": clashes,
    })


@view_part("achievements")
def _achievements_view(texts: dict[str, str], cfg: dict[str, Any]) -> dict[str, Any]:
    # Whether drafts must cite facts by id, and how many facts couldn't be cited yet.
    return {"wording": _wording(texts["run_notes"]),
            "fact_ids": {"used": bool(factsdoc.ids_in(texts["facts"])), "missing": factsdoc.without_id_count(texts["facts"])}}
