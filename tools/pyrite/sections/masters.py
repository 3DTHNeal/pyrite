"""Master resume: the master resume and letter, a block at a time, with the fact check run on the draft."""
from datetime import date
from typing import Any

from .. import checks, doctor, factsdoc, profile
from ..steps import Draft, Plan, _list, _one_line, _reader, drafter, view_part, with_contact

# What to do about each thing doctor.master_problems finds, by a word in it. Name and contact puts a contact line in each
# master that lacks one, and Work history writes the sections and the employer headings. The last is for anything else.
MASTER_FIXES = (("differs", "Make its “@ ” line the same as the resume's."),
                ("contact","Fill in Name and contact, and saving it puts the line in."),
                ("Experience", "Work history writes it: add an employer there if it has none, and save."),
                ("Education", "Work history writes it: add an Education line there if it has none, and save."),
                ("Employer", "Work history writes it: add an employer there if it has none, and save."),
                ("' line", "Your name should be the first line. Name and contact changes it."),
                ("", "See “How the documents are written” in docs/documents.md."))


def _body(doc: factsdoc.Doc, start: int, stop: int) -> tuple[int, str]:
    """The text of lines start..stop without the blank lines at the end, and where it ends."""
    end = stop
    while end > start and not doc.bare(end - 1).strip():
        end -= 1
    return end, "\n".join(doc.bare(i) for i in range(start, end))


def master_blocks(text: str, kind: str) -> dict[str, Any]:
    """A master resume or letter as the Master resume section edits it. A resume is its headline and a block of text
    under each heading; the name, contact line and headings themselves are set by other sections. A letter is its
    body: everything after the name and contact lines."""
    doc = factsdoc.Doc(text)
    header = [i for i in range(min(len(doc.lines), 6)) if doc.bare(i).startswith(("# ", "= ", "@ "))]
    headline = next((i for i in header if doc.bare(i).startswith("= ")), None)
    found: dict[str, Any] = {"exists": bool(text), "headline": doc.bare(headline)[2:].strip() if headline is not None else None, "blocks": []}
    if kind == "letter":
        start = header[-1] + 1 if header else 0
        found["body"] = _body(doc, start, len(doc.lines))[1].strip("\n")
        return found
    heads = [i for i in range(len(doc.lines)) if doc.bare(i).lstrip().startswith(("## ", "### ", "#### "))]
    for at, line in enumerate(heads):
        stop = heads[at + 1] if at + 1 < len(heads) else len(doc.lines)
        stripped = doc.bare(line).strip()
        found["blocks"].append({"line": line, "level": len(stripped) - len(stripped.lstrip("#")),
                                "heading": stripped.lstrip("#").strip(), "text": _body(doc, line + 1, stop)[1]})
    return found


def _lines(raw, what: str) -> list[str]:
    if not isinstance(raw, str):
        raise ValueError(f"{what} should be text.")
    text = raw.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    rows = [row.rstrip() for row in text.split("\n")] if text.strip() else []
    for row in rows:
        stripped = row.strip()
        if stripped.startswith("#"):
            raise ValueError("A line starting with # would be a new heading. Headings come from Work history, so change them there.")
        if stripped.startswith(("@ ", "= ")):
            raise ValueError("Lines starting with “@ ” or “= ” are the contact line and the headline, which have their own fields.")
    return rows


def _assay(texts: dict[str, Any], cfg: dict[str, Any], key: str, kind: str) -> dict[str, Any]:
    """What the fact check says about a master as drafted: what would stop a draft made from it, and what only the
    master says, which drafts may use because the master is itself an approved source."""
    guard = {"forbidden": [], "unsupported": [], "disclaimers": [], "approved_sources": [], **cfg.get("guard", {})}
    checked = {**cfg, "guard": guard}
    own = profile.FILES[key]
    source = _reader(texts)
    blocked = checks.blocked_patterns(checked, source)
    approved = list(guard["approved_sources"])
    every = "\n".join(checks.source_body(rel, source(rel)) for rel in approved)
    errors, warnings = checks.check_text(texts[key], kind, checked, every, blocked=blocked)
    if kind == "resume" and guard.get("heading_source") == own:
        more, also = checks.check_resume_structure(texts[key], checked)
        errors, warnings = errors + more, warnings + also
    # First, since every draft copies it from here (#880).
    warnings = checks.overdue_warnings(checks.matchable(checks.printed(texts[key])), "Resume" if kind == "resume" else "Cover letter", date.today()) + warnings
    # What the assay reads from a master before it checks a word of a draft, such as its contact line. Without it every
    # draft fails, so the master doesn't pass here either.
    contact = next((row for row in texts["resume"].splitlines() if row.startswith("@ ")), None) if texts["resume"] else None
    for problem in doctor.master_problems(texts[key], kind, str(cfg.get("candidate", {}).get("name", "")), contact):
        fix = next((fix for word, fix in MASTER_FIXES if word in problem), MASTER_FIXES[-1][1])
        errors.append(f"It has {problem}, so no draft made from it can pass. {fix}")
    only = []
    if own in approved:
        others = "\n".join(checks.source_body(rel, source(rel)) for rel in approved if rel != own)
        found, _ = checks.check_text(texts[key], kind, checked, others, blocked=blocked)
        only = [error.split(". Remove them")[0] for error in found if error not in errors and " not in " in error]
    return {"path": own, "errors": errors, "warnings": warnings, "only_here": only, "is_source": own in approved}


@drafter("masters")
def _masters(texts: dict[str, Any], cfg: dict[str, Any], edits: dict[str, Any]) -> Draft:
    out = dict(texts)
    count = 0
    resume = edits.get("resume")
    if isinstance(resume, dict):
        if not texts["resume"]:
            raise ValueError("There's no profile/resume.md to change yet.")
        doc = factsdoc.Doc(texts["resume"])
        shown = master_blocks(texts["resume"], "resume")
        plan = Plan()
        if "headline" in resume:
            headline = _one_line(resume["headline"], "The headline")
            if headline != (shown["headline"] or ""):
                top = range(min(len(doc.lines), 6))
                line = next((i for i in top if doc.bare(i).startswith("= ")), None)
                name = next((i for i in top if doc.bare(i).startswith("# ")), None)
                if line is not None:
                    if headline:
                        plan.set(line, f"= {headline}")
                    else:
                        plan.delete(line, line + 1)
                elif name is not None:
                    plan.insert(name + 1, [f"= {headline}"])
                else:
                    raise ValueError("profile/resume.md has no “# Name” line for the headline to go under.")
                count += 1
        blocks = {block["line"]: block for block in shown["blocks"]}
        heads = sorted(blocks)
        for raw in _list(resume.get("blocks"), "Blocks"):
            line = raw.get("line") if isinstance(raw, dict) else None
            if not isinstance(line, int) or line not in blocks:
                raise ValueError("profile/resume.md has changed since the page read it. Reload and try again.")
            rows = _lines(raw.get("text"), "A block")
            if "\n".join(rows) == blocks[line]["text"]:
                continue
            following = next((h for h in heads if h > line), len(doc.lines))
            end, _ = _body(doc, line + 1, following)
            plan.delete(line + 1, end)
            plan.insert(line + 1, rows)
            count += 1
        plan.apply(doc)
        out["resume"] = doc.render()
    letter = edits.get("letter")
    if isinstance(letter, dict) and "body" in letter:
        if not texts["letter"]:
            raise ValueError("There's no profile/cover-letter.md to change yet.")
        rows = _lines(letter["body"], "The letter")
        if "\n".join(rows) != master_blocks(texts["letter"], "letter")["body"]:
            doc = factsdoc.Doc(texts["letter"])
            header = [i for i in range(min(len(doc.lines), 6)) if doc.bare(i).startswith(("# ", "= ", "@ "))]
            start = header[-1] + 1 if header else 0
            first = start
            while first < len(doc.lines) and not doc.bare(first).strip():
                first += 1
            end, _ = _body(doc, first, len(doc.lines))
            plan = Plan()
            plan.delete(first, end)
            plan.insert(first, rows if first > start or not header else ["", *rows])
            plan.apply(doc)
            out["letter"] = doc.render()
            count += 1
    # A master with no contact line fails every draft made from it, and these fields can't hold one, so the line from
    # Name and contact goes in with the next save. This one opens with it to save, since the page drafts as it opens.
    notes = []
    found = factsdoc.Doc(texts["facts"]).contact() if texts["facts"] else None
    contact = found[1] if found else ""
    for key in ("resume", "letter"):
        with_it = with_contact(out[key], contact) if out[key] else None
        if with_it is not None:
            out[key] = with_it
            count += 1
            notes.append(f"{profile.FILES[key]} has no contact line yet, so saving puts “@ {contact}” from Name and "
                         "contact under your name.")
    preview = {key: _assay(out, cfg, key, kind) for key, kind in (("resume", "resume"), ("letter", "letter"))
               if out[key] and cfg.get("candidate", {}).get("name")}
    # An empty one passes, since it claims nothing, so the page says it isn't written rather than that it passes (#682).
    for key, found_in in preview.items():
        found_in["unwritten"] = doctor.unwritten(out[key]) and (key != "letter" or doctor.letters_wanted(cfg))
    return Draft(out, count, notes, preview)


@view_part("masters")
def _masters_view(texts: dict[str, str], cfg: dict[str, Any]) -> dict[str, Any]:
    return {"master_blocks": {"resume": master_blocks(texts["resume"], "resume"),
                              "letter": master_blocks(texts["letter"], "letter")},
            "letter_unwritten": bool(texts["letter"]) and doctor.letters_wanted(cfg) and doctor.unwritten(texts["letter"])}
