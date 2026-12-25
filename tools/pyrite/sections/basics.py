"""Name and contact: the name and contact line, everywhere they appear."""
import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

from .. import factsdoc, places, profile, store, tomledit
from ..checks import signature, signs_as
from ..steps import Draft, _keep_end, _list, _one_line, _written, contact_parts, drafter, view_part, with_contact

SEP_CHARS = re.compile(r"[·|•]")


def contact_source(cfg: dict[str, Any]) -> tuple[str, str] | None:
    """The file the fact check takes the contact line from, and that line: the first "@ " line in the approved
    sources, in the order search.toml lists them."""
    for rel in cfg.get("guard", {}).get("approved_sources", []):
        path = store.ROOT / rel
        if path.is_file():
            for row in path.read_text(encoding="utf-8").splitlines():
                if row.startswith("@ "):
                    return rel, row[2:].strip()
    return None


@drafter("basics")
def _basics(texts: dict[str, Any], cfg: dict[str, Any], edits: dict[str, Any]) -> Draft:
    out = dict(texts)
    notes: list[str] = []
    old_name = str(cfg.get("candidate", {}).get("name", "")).strip()
    name = _one_line(edits.get("name", old_name), "Your name")
    if not name:
        raise ValueError("Your name can't be empty: every resume and letter opens with it.")
    old_paper = cfg.get("documents", {}).get("paper")
    paper = edits.get("paper", old_paper or "letter")
    if paper not in ("letter", "a4"):
        raise ValueError("Paper size is US Letter or A4.")
    doc = factsdoc.Doc(texts["facts"])
    found = doc.contact()
    old_contact = found[1] if found else ""
    _, sep = contact_parts(old_contact)
    contact = old_contact
    if "contact" in edits:
        kept = []
        for part in _list(edits["contact"], "The contact line"):
            text = _one_line(part, "A contact detail")
            if SEP_CHARS.search(text):
                raise ValueError(f"“{text}” has a ·, | or • in it, which would split it in two on the contact line.")
            if text:
                kept.append(text)
        contact = sep.join(kept)
        if not contact:
            raise ValueError("Add at least one way to reach you. It goes under your name on every resume and letter.")

    config = texts["config"]
    if name != old_name:
        config = tomledit.set_value(config, "candidate", "name", name)
    if paper != (old_paper or "letter"):
        config = tomledit.set_value(config, "documents", "paper", paper)
    out["config"] = config

    if contact != old_contact:
        if found:
            doc.set_line(found[0], contact)
        elif contact_section := doc.section("contact"):
            doc.insert(doc.row_of(contact_section.start).end, [contact])
        else:
            sections = doc.sections()
            doc.insert(sections[0].start if sections else len(doc.lines), ["## Contact", contact, ""])
        out["facts"] = doc.render()

    added = 0
    for key in ("resume", "letter"):
        if not texts[key]:
            continue
        lines = texts[key].splitlines(keepends=True)
        path = profile.FILES[key]
        at = next((i for i, row in enumerate(lines) if row.strip() == f"# {old_name}"), None)
        # One headed with another name, as a resume with your middle initial is, can't pass a draft until the two
        # agree, so its first heading takes yours (#610).
        other = next((i for i, row in enumerate(lines[:6]) if row.startswith("# ") and row[2:].strip()), None) if at is None else None
        if other is not None:
            headed = lines[other][2:].strip()
            if headed != name:
                lines[other] = _keep_end(lines[other], f"# {name}")
                notes.append(f"{path} opens with “{headed}”, so saving changes that to “{name}”.")
                added += name == old_name
        if name != old_name:
            if at is None and other is None:
                notes.append(f"{path} has no “# {old_name}” line, so its name wasn't changed. Its first line should be “# {name}”.")
            elif at is not None:
                lines[at] = _keep_end(lines[at], f"# {name}")
            # A letter signs with the name too, on a line of its own after its sign-off, whatever that is (#387, #409).
            if key == "letter" and old_name:
                signed = [i for i, row in enumerate(lines) if row.strip().strip("*_ ") in (old_name, f"{old_name}.")]
                for i in signed:
                    lines[i] = _keep_end(lines[i], lines[i].replace(old_name, name, 1))
                if signed:
                    notes.append(f"{path} signs off with your name, so its sign-off changes to “{name}” too.")
                elif (now := signature("".join(lines))) is not None and not signs_as(now, name):
                    notes.append(f"{path} signs off as “{now}”, which this section doesn't change. "
                                 f"Sign it “{name}”, or every letter drafted from it is blocked.")
        at = next((i for i, row in enumerate(lines) if row.startswith("@ ")), None)
        if at is not None:
            if contact != old_contact:
                lines[at] = _keep_end(lines[at], f"@ {contact}")
        elif contact:
            # A blank workspace's master starts with only its name, so the line goes in here, or nothing could.
            with_it = with_contact("".join(lines), contact)
            if with_it is None:
                notes.append(f"{path} has no “# {name}” line to put your contact line under, so it wasn't changed. "
                             f"Add “# {name}” and then “@ {contact}” at its top.")
            else:
                lines = with_it.splitlines(keepends=True)
                notes.append(f"{path} has no contact line yet, so saving puts “@ {contact}” under your name.")
                added += 1
        out[key] = "".join(lines)

    source = contact_source(cfg)
    if contact != old_contact and source and not _written(source[0]):
        notes.append(f"The fact check takes the contact line from {source[0]}, which this section doesn't change. "
                      "Change its “@ ” line to match, or drafts will still be checked against the old one.")
    heading = str(cfg.get("guard", {}).get("heading_source", "") or "")
    if name != old_name and heading and not _written(heading):
        notes.append(f"Your master resume, {heading}, opens with your name. This section doesn't change it, so change "
                     f"“# {old_name}” there too.")
    if name != old_name and old_name:
        stale = _with_old_name(old_name, name)
        if stale:
            notes.append(f"{len(stale)} draft{'s' if len(stale) != 1 else ''} you haven't sent still open with “# {old_name}” "
                         f"or sign off as “{old_name}”: {', '.join(stale[:5])}{' and more' if len(stale) > 5 else ''}. The "
                         f"fact check holds each to “{name}”, and Check again doesn't change your drafts, so change the "
                         "“# ” line, and a letter's sign-off, with Edit on the job, or Draft again.")
    if contact != old_contact:
        stale, had = _with_other_contact(contact)
        if stale:
            which = f"still have “@ {old_contact}”" if had == {f"@ {old_contact}"} else f"have a contact line other than “@ {contact}”"
            notes.append(f"{len(stale)} draft{'s' if len(stale) != 1 else ''} you haven't sent {which}: "
                         f"{', '.join(stale[:5])}{' and more' if len(stale) > 5 else ''}. The fact check holds each to the "
                         "new one, and Check again doesn't change your drafts, so change the “@ ” line with Edit on the "
                         "job, or Draft again.")
    count = (name != old_name) + (contact != old_contact) + (paper != (old_paper or "letter")) + added
    return Draft(out, count, notes, {"name": name, "contact": contact, "paper": paper})


def _unsent_drafts() -> Iterator[tuple[Path, dict[str, str]]]:
    """Each application folder you haven't sent from, with the text of its resume and letter. A sent draft is a record
    of what went, so it's left out, as is one that's waiting to be deleted."""
    known = store.sent_folders()
    for folder in places.folders(store.ROOT):
        if places.where(folder.relative_to(store.ROOT).as_posix()) == places.LEAVING or store.holds_record(folder, known):
            continue
        rows = {}
        for draft in ("resume.md", "cover-letter.md"):
            try:
                rows[draft] = (folder / draft).read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
        yield folder, rows


def _with_old_name(old_name: str, name: str) -> list[str]:
    """The drafts you haven't sent that open with "# old_name" or whose letter signs off with it, by job, as in "Lumen
    Grove: Senior Data Engineer", or by folder for one no job has."""
    found = []
    for folder, rows in _unsent_drafts():
        opens = any(row.strip() == f"# {old_name}" for text in rows.values() for row in text.splitlines())
        signed = signature(rows.get("cover-letter.md", ""))
        if opens or (signed is not None and signs_as(signed, old_name) and not signs_as(signed, name)):
            found.append(folder)
    return [label for label in _job_names(found).values()]


def _with_other_contact(contact: str) -> tuple[list[str], set[str]]:
    """The drafts you haven't sent whose contact line isn't "@ contact", by job as _with_old_name names them, and the
    contact lines they have instead (#429)."""
    found, lines = [], set()
    for folder, rows in _unsent_drafts():
        had = {row.strip() for text in rows.values() for row in text.splitlines() if row.startswith("@ ")}
        if had - {f"@ {contact}"}:
            found.append(folder)
            lines |= had - {f"@ {contact}"}
    return list(_job_names(found).values()), lines


def _job_names(folders: list[Path]) -> dict[Path, str]:
    """Each folder's job as "Company: Title", or the folder's name where no job has it."""
    names = {folder: folder.name for folder in folders}
    conn = store.reader() if folders else None
    if conn is None:
        return names
    with closing(conn):
        try:
            rows = conn.execute("SELECT app_folder, company, title FROM jobs WHERE app_folder IS NOT NULL AND app_folder != ''").fetchall()
        except sqlite3.Error:
            return names
    by_folder = {(store.ROOT / row["app_folder"]).resolve(): f"{row['company']}: {row['title']}" for row in rows}
    return {folder: by_folder.get(folder.resolve(), folder.name) for folder in folders}


@view_part("basics")
def _basics_view(texts: dict[str, str], cfg: dict[str, Any]) -> dict[str, Any]:
    """The contact line in parts, the masters' own lines, and where the check reads it."""
    found = factsdoc.Doc(texts["facts"]).contact()
    parts, sep = contact_parts(found[1] if found else "")
    source = contact_source(cfg)
    masters = {}
    for key in ("resume", "letter"):
        lines = [row.strip() for row in texts[key].splitlines()]
        masters[key] = {"path": profile.FILES[key], "exists": bool(texts[key]),
                        "contact": next((row[2:].strip() for row in lines if row.startswith("@ ")), None)}
    return {"contact_parts": {"parts": parts, "sep": sep, "masters": masters,
                              "checked_in": source[0] if source else None, "checked_line": source[1] if source else None}}
