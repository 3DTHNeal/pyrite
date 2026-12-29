"""Work history: each employer and role in facts.md, and the headings the master resume writes for them."""
import re
from collections import Counter
from collections.abc import Callable
from typing import Any

from .. import factsdoc, profile, tomledit
from ..steps import Draft, Plan, Unreadable, _heads, _list, _one_line, _section_end, _value, _written, drafter, view_part
from ..util import plural

# A role that starts more than this many months after the one before it ends is noted as a gap.
GAP_MONTHS = 3


def _date(raw, what: str, present: bool) -> tuple[str, str]:
    """A typed date as its value ("2023-01", "2023" or "" for the present) and the text a line writes for it."""
    text = _one_line(raw, what)
    if not text or text.lower() in ("present", "now"):
        if not present:
            raise ValueError(f"{what} needs a date, such as Jan 2023.")
        return "", "Present"
    from ..resumeimport import _when  # Here, since resumeimport reads this module's patterns.

    try:
        if re.fullmatch(r"\d{4}-\d{2}", text):
            return text, factsdoc.month_text(text)
        # The forms import-resume takes, such as 3/2020 or March 2020, written as Mar 2020 first.
        when = _when(text)
        if when == "Present":  # "current" or "today", which it reads as the present too.
            if not present:
                raise ValueError(f"{what} needs a date, such as Jan 2023.")
            return "", "Present"
        value = factsdoc.month_value(when[:1].upper() + when[1:])
    except factsdoc.FactsError:
        raise ValueError(f"“{text}” isn't a date. Write it as Jan 2023, 1/2023 or 2023, and leave To empty for Present.") from None
    return value, factsdoc.month_text(value) if len(value) == 7 else value


def _months(value: str, end: bool = False) -> int:
    """A date value as a count of months, for comparing. The present is later than any date."""
    if not value:
        return 10 ** 6
    return int(value[:4]) * 12 + (int(value[5:7]) - 1 if len(value) == 7 else (11 if end else 0))


def _role(raw) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("A role should be a title, place and dates.")
    title = _one_line(raw.get("title"), "A title")
    if not title:
        raise ValueError("Every role needs a title.")
    place = _one_line(raw.get("place"), "A place")
    start = _date(raw.get("start"), f"{title}'s From", present=False)
    end = _date(raw.get("end"), f"{title}'s To", present=True)
    if _months(end[0], True) < _months(start[0]):
        raise ValueError(f"{title} ends before it starts.")
    line = raw.get("line")
    return {"line": line if isinstance(line, int) else None, "title": title, "place": place, "start": start, "end": end}


def _span(roles: list[tuple[str, str]]) -> tuple[str, str]:
    """The first start and last end of some roles' (start, end) values."""
    return min((r[0] for r in roles), key=_months), max((r[1] for r in roles), key=lambda v: _months(v, True))


def _role_line(indent: str, role: dict[str, Any], sep: str, old: factsdoc.Role | None = None) -> str:
    start = old.start if old and _value(old.start) == role["start"][0] else role["start"][1]
    end = old.end if old and _value(old.end) == role["end"][0] else role["end"][1]
    note = f" {old.note}" if old and old.note else ""
    head = ", ".join(part for part in (role["title"], role["place"]) if part)
    return f"{indent}- {head}, {start}{sep}{end}{note}"


def _by_dates(parsed: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The employers with each new one before the first of the others that ended, or then started, earlier. Those already in the
    Timeline stay in its order, and so does a Timeline with none in it yet."""
    if all(entry["old"] is None for entry in parsed):
        return parsed

    def newest(entry: dict[str, Any]) -> tuple[int, int]:
        start, end = _span([(role["start"][0], role["end"][0]) for role in entry["roles"]])
        return _months(end, True), _months(start)
    out = [entry for entry in parsed if entry["old"] is not None]
    for entry in parsed:
        if entry["old"] is None:
            out.insert(next((at for at, other in enumerate(out) if newest(other) < newest(entry)), len(out)), entry)
    return out


def _span_text(roles: list[dict[str, Any]]) -> tuple[str, str]:
    first = min(roles, key=lambda r: _months(r["start"][0]))
    last = max(roles, key=lambda r: _months(r["end"][0], True))
    return first["start"][1], last["end"][1]


@drafter("history")
def _history(texts: dict[str, Any], cfg: dict[str, Any], edits: dict[str, Any]) -> Draft:
    out = dict(texts)
    notes: list[str] = []
    titles = profile.known_titles(cfg)
    doc = factsdoc.Doc(texts["facts"])
    want = [entry for entry in _list(edits.get("employers"), "Employers")]
    want_other = edits.get("other")
    if not doc.section("timeline") and (want or want_other):
        sections = [s for s in doc.sections() if s.kind != "contact"]
        doc.insert(sections[0].start if sections else len(doc.lines), ["## Timeline", ""])
    section = doc.section("timeline")
    employers, labeled, unread = doc.timeline(titles)
    items = {item.line: item for item in doc.items(section)} if section else {}
    sep = factsdoc.date_separator("".join(doc.lines[section.start:section.end])) if section else " – "
    plan = Plan()
    count = 0
    known = {e.line: e for e in employers}
    kept: set[int] = set()
    # For the master resume: each employer as it was and as it will be.
    moves: list[dict[str, Any]] = []
    last_employer_end = max((items[e.line].end for e in employers), default=None)
    labeled_end = max((items[entry.line].end for entry in labeled), default=None)
    end_of_section = _section_end(doc, section) if section else len(doc.lines)
    taken = _taken(edits.get("taken"), [head for head in _jobless(texts, cfg) if not head["job"]]) if edits.get("taken") else []
    count += len(taken)

    parsed: list[dict[str, Any]] = []
    for entry in want:
        if not isinstance(entry, dict):
            raise ValueError("An employer should be a name and roles.")
        name = _one_line(entry.get("name"), "An employer's name")
        # A row just added and not yet typed in is left out rather than refused.
        raws = [raw for raw in _list(entry.get("roles"), "Roles")
                if not (isinstance(raw, dict) and raw.get("line") is None and not any(
                    str(raw.get(k) or "").strip() for k in ("title", "place", "start", "end")))]
        if not name and not raws and entry.get("line") is None:
            continue
        if not name:
            raise ValueError("Every employer needs a name.")
        roles = [_role(raw) for raw in raws]
        if not roles:
            raise ValueError(f"{name} needs at least one role. To take {name} off, remove the employer.")
        line = entry.get("line")
        old = known.get(line) if isinstance(line, int) else None
        if isinstance(line, int) and old is None:
            raise ValueError("An employer has moved in facts.md since the page read it. Reload and try again.")
        if old is not None:
            if old.line in kept:
                raise ValueError(f"{name} is listed twice.")
            kept.add(old.line)
        parsed.append({"old": old, "name": name, "roles": roles})
    parsed = _by_dates(parsed)

    for index, entry in enumerate(parsed):
        old, name, roles = entry["old"], entry["name"], entry["roles"]
        move: dict[str, Any] = {"old": old, "name": name, "roles": [], "removed": []}
        moves.append(move)
        if old is None:
            count += 1 + len(roles)
            if len(roles) == 1:
                role = roles[0]
                head = ", ".join(part for part in (role["title"], role["place"]) if part)
                block = [f"- **{name},** {head}, {role['start'][1]}{sep}{role['end'][1]}"]
            else:
                start, end = _span_text(roles)
                block = [f"- **{name}, {start}{sep}{end}**", *(_role_line("  ", role, sep) for role in roles)]
            move["roles"] = [{"old": None, "new": role} for role in roles]
            after = next((p["old"].line for p in parsed[index + 1:] if p["old"] is not None), None)
            at = after if after is not None else last_employer_end if last_employer_end is not None else \
                min(entry.line for entry in labeled) if labeled else end_of_section
            plan.insert(at, block)
            continue

        by_line = {r.line: r for r in old.roles}
        for role in roles:
            if role["line"] is not None and role["line"] not in by_line:
                raise ValueError(f"A role at {old.name} has moved in facts.md since the page read it. Reload and try again.")
        old_values = [(_value(r.start), _value(r.end)) for r in old.roles]
        new_values = [(r["start"][0], r["end"][0]) for r in roles]
        renamed = name != old.name
        count += renamed

        if old.single and not (len(roles) == 1 and roles[0]["line"] == old.line):
            # One role becomes several, or a different one: written out as an employer with its roles under it.
            prefix = doc.bare(old.line)[:doc.bare(old.line).index("**")]
            indent = prefix[:len(prefix) - len(prefix.lstrip())] + "  "
            start, end = _span_text(roles)
            block = [f"{prefix}**{name}, {start}{sep}{end}**"]
            for role in roles:
                was = by_line.get(role["line"])
                block.append(_role_line(indent, role, sep, was))
                move["roles"].append({"old": was, "new": role})
                count += was is None or _role_changed(was, role)
            move["removed"] = [r for r in old.roles if r.line not in {role["line"] for role in roles}]
            count += len(move["removed"])
            plan.delete(old.line, old.line + 1)
            plan.insert(old.line, block)
            continue

        if old.single:
            role, was = roles[0], old.roles[0]
            text = factsdoc.role_text(was, *_role_changes(was, role))
            if renamed:
                text = factsdoc.employer_text(text, name=name)
            if text != doc.bare(old.line):
                plan.set(old.line, text)
            count += _role_changed(was, role)
            move["roles"].append({"old": was, "new": role})
            continue

        # An employer with its roles under it. With none that reads, its dates came from no role, and stay as they are.
        span_start = span_end = None
        if old_values and (_value(old.start), _value(old.end)) == _span(old_values) and _span(new_values) != _span(old_values):
            start, end = _span_text(roles)
            span_start = start if _span(new_values)[0] != _span(old_values)[0] else None
            span_end = end if _span(new_values)[1] != _span(old_values)[1] else None
        if renamed or span_start or span_end:
            plan.set(old.line, factsdoc.employer_text(doc.bare(old.line), name if renamed else None, span_start, span_end))
        bullet = factsdoc.BULLET.fullmatch(doc.bare(old.roles[0].line)) if old.roles else None
        indent = bullet["indent"] if bullet else "  "
        wanted = {role["line"] for role in roles if role["line"] is not None}
        for was in old.roles:
            if was.line not in wanted:
                plan.delete(was.line, items[was.line].end)
                move["removed"].append(was)
                count += 1
        for at, role in enumerate(roles):
            was = by_line.get(role["line"])
            move["roles"].append({"old": was, "new": role})
            if was is not None:
                if _role_changed(was, role):
                    plan.set(was.line, factsdoc.role_text(was, *_role_changes(was, role)))
                    count += 1
                continue
            following = next((r["line"] for r in roles[at + 1:] if r["line"] is not None), None)
            plan.insert(following if following is not None else items[old.line].end, [_role_line(indent, role, sep)])
            count += 1

    removed = [e for e in employers if e.line not in kept]
    for employer in removed:
        plan.delete(employer.line, items[employer.line].end)
        count += 1

    if want_other is not None:
        seen: set[int] = set()
        labeled_by_line = {entry.line: entry for entry in labeled}
        for raw in _list(want_other, "Other lines"):
            if not isinstance(raw, dict):
                raise ValueError("An education or certification line should be a label and text.")
            label = _one_line(raw.get("label"), "A label").rstrip(":")
            text = _one_line(raw.get("text"), "A line's text")
            if not label and not text and not isinstance(raw.get("line"), int):
                continue
            if not label or not text:
                raise ValueError("Education and certification lines need a label, such as Education, and the text.")
            line = raw.get("line")
            if isinstance(line, int):
                old_line = labeled_by_line.get(line)
                if old_line is None:
                    raise ValueError("A line in the Timeline has moved since the page read it. Reload and try again.")
                seen.add(line)
                if (label, text) != (old_line.label, old_line.text):
                    whole = items[line].text
                    bold = factsdoc.BOLD.search(whole)
                    assert bold is not None  # A labeled line is one that starts with a bold label.
                    plan.change(doc.said(items[line], f"{whole[:bold.start()]}**{label}:** {text}"))
                    count += 1
            else:
                at = labeled_end if labeled_end is not None else last_employer_end if last_employer_end is not None else end_of_section
                plan.insert(at, [f"- **{label}:** {text}"])
                count += 1
        for old_line in labeled:
            if old_line.line not in seen:
                plan.delete(old_line.line, items[old_line.line].end)
                count += 1

    for jobless in taken:
        if jobless["file"] == "facts":
            plan.change(doc.without(jobless["rows"]))
    plan.apply(doc)
    out["facts"] = doc.render()
    # Read back by the master resume's titles as `texts` has it: a resume being imported, not saved yet, heads its
    # roles with the titles it brings, comma and all (#567).
    after_employers, after_labeled, _ = factsdoc.Doc(out["facts"]).timeline(profile.known_titles(cfg, out))
    _read_back(parsed, after_employers)

    config = texts["config"]
    if "expected" in edits:
        expected = []
        for raw in _list(edits["expected"], "What every resume should include"):
            text = _one_line(raw.get("text") if isinstance(raw, dict) else None, "What a resume should include")
            label = _one_line(raw.get("label"), "Its label") if isinstance(raw, dict) else ""
            if text:
                expected.append({"text": text, "label": label or text})
        before = [{"text": str(i.get("text", "")), "label": str(i.get("label", ""))}
                  for i in cfg.get("guard", {}).get("expected_on_resume", []) if isinstance(i, dict)]
        if expected != before:
            config = tomledit.set_value(config, "guard", "expected_on_resume", expected)
            count += len({(e["text"], e["label"]) for e in expected} ^ {(e["text"], e["label"]) for e in before}) or 1
    out["config"] = config

    heading = str(cfg.get("guard", {}).get("heading_source", "") or "")
    # Roles that are new or changed, by the employer's name as it will be.
    touched = [(m["name"], r["new"]) for m in moves for r in m["roles"]
               if m["old"] is None or m["name"] != m["old"].name or r["old"] is None or _role_changed(r["old"], r["new"])]
    if texts["resume"]:
        resume = texts["resume"]
        off = [jobless for jobless in taken if jobless["file"] == "resume"]
        if off:
            master, going = factsdoc.Doc(resume), Plan()
            for jobless in off:
                going.change(master.without(jobless["rows"]))
            going.apply(master)
            resume = master.render()
        if heading == profile.FILES["resume"]:
            # No draft passes without these sections, and headings can't be typed in Master resume and letter, so a resume
            # that lacks one gets it here, with what the Timeline has for it, whether or not anything else changes.
            over = _over_the_jobs(resume, {name for m in moves for name in (m["name"], m["old"].name if m["old"] else "")})
            if moves and over is not None and not _has(resume, "## Experience"):
                # The jobs are there, under a heading of its own words or none.
                resume = _headed_experience(resume, over)
                notes.append(f"The jobs in {profile.FILES['resume']} aren't under a heading that says ## Experience, which every draft "
                             "needs, so saving puts them under one.")
            elif moves and (not _has(resume, "## Experience") or not _has(resume, "### ")):
                if over is None:
                    moves = [{**m, "old": None, "roles": [{"old": None, "new": r["new"]} for r in m["roles"]]} for m in moves]
                resume = _with_section(resume, "Experience", [], before="Education")
                notes.append(f"{profile.FILES['resume']} lacks the Experience section or the employer headings every draft needs, "
                             "so saving writes them from here.")
            education = [entry.text for entry in after_labeled if entry.label.lower() == "education"]
            if education and not _has(resume, "## Education"):
                resume = _with_section(resume, "Education", [f"- {text}" for text in education])
                notes.append(f"{profile.FILES['resume']} has no Education section, which every draft needs, so saving writes it from here.")
        if touched or removed or any(m["removed"] or m["old"] is None for m in moves):
            resume, resume_notes = _sync_headings(resume, moves, removed)
            notes += resume_notes
        out["resume"] = resume
        count = count or int(resume != texts["resume"])
    if (touched or removed or any(m["removed"] for m in moves)) and heading and not _written(heading):
        notes.append(f"Every draft's employers, titles and dates are checked against {heading}, which this section "
                     "doesn't change. Change its ### and #### headings to match, or drafts that use the new ones will be blocked.")
    for employer, role in touched:
        for pattern in cfg.get("guard", {}).get("forbidden", []):
            if re.search(pattern, f"{employer} {role['title']} {role['place']}", re.I):
                notes.append(f"“{role['title']}” at {employer} matches the never-mention pattern {pattern!r}, "
                             "so any draft that shows that role will be blocked.")
    preview_heads = None
    if heading == profile.FILES["resume"] and out["resume"]:
        preview_heads = [row.strip() for row in out["resume"].splitlines() if row.strip().startswith(("### ", "#### "))]
    return Draft(out, count, notes, {
        "headings": preview_heads,
        "timeline": [{"name": e.name, "start": e.start, "end": e.end,
                      "roles": [{"title": r.title, "place": r.place, "start": r.start, "end": r.end} for r in e.roles]}
                     for e in after_employers],
        "other": [{"label": entry.label, "text": entry.text} for entry in after_labeled],
        "gaps": _gaps(after_employers),
    })


def _role_changes(was: factsdoc.Role, role: dict[str, Any]) -> tuple[str | None, str | None, str | None, str | None]:
    """set_role's arguments: only what differs from the line as it is."""
    return (role["title"] if role["title"] != was.title else None,
            role["place"] if role["place"] != was.place else None,
            role["start"][1] if role["start"][0] != _value(was.start) else None,
            role["end"][1] if role["end"][0] != _value(was.end) else None)


def _role_changed(was: factsdoc.Role, role: dict[str, Any]) -> bool:
    return any(change is not None for change in _role_changes(was, role))


def _read_back(parsed: list[dict[str, Any]], after: list[factsdoc.Employer]) -> None:
    """Refuse a change that facts.md wouldn't read back as it was typed, such as a title with a comma in it that the
    master resume doesn't head a role with, naming every role it wouldn't."""
    got = {(e.name, r.title, r.place, _value(r.start), _value(r.end)) for e in after for r in e.roles}
    wrong = [(entry["name"], role["title"]) for entry in parsed for role in entry["roles"]
             if (entry["name"], role["title"], role["place"], role["start"][0], role["end"][0]) not in got]
    if wrong:
        raise Unreadable(wrong)


def _gaps(employers: list[factsdoc.Employer]) -> list[str]:
    roles = sorted(((_value(r.start), _value(r.end), r.title) for e in employers for r in e.roles), key=lambda r: _months(r[0]))
    found = []
    latest = None
    for start, end, title in roles:
        if latest is not None and latest < 10 ** 6:
            gap = _months(start) - latest - 1
            if gap > GAP_MONTHS:
                found.append(f"A {gap}-month gap before {title}. That's fine: drafts don't try to hide it.")
        latest = max(latest or 0, _months(end, True))
    return found


def _jobless(texts: dict[str, Any], cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """The ### headings with no job under them, such as a career break's, each by its file, its line and its words, with
    the `rows` it goes with. In the master resume, one among the jobs that has no #### heading under it and names no
    employer or title of the Timeline's. In the Timeline, one with no employer under it, and no labeled line unless
    after words of its own. `job` says whether it reads as a job all the same, with a title and dates, which only the
    Timeline lacks."""
    from ..resumeimport import KNOWN, reads_as_a_job  # Here, since resumeimport reads this module's patterns.

    facts, resume = factsdoc.Doc(texts["facts"]), factsdoc.Doc(texts["resume"])
    employers, labeled, _ = facts.timeline(profile.known_titles(cfg, texts))
    found: list[dict[str, Any]] = []

    def add(key: str, doc: factsdoc.Doc, row: factsdoc.Row, rows: list[factsdoc.Row]) -> None:
        heading = factsdoc.HEADING.match(row.text)
        assert heading is not None  # Only a heading's row is given.
        found.append({"file": key, "line": row.at(heading.start(1))[0], "text": heading[2].strip(), "rows": rows,
                      "job": reads_as_a_job([heading[2], *(below.text for below in rows[1:] if below.text.strip())])})

    known = {name.casefold() for name in (*(e.name for e in employers), *(r.title for e in employers for r in e.roles))}
    over = _over_the_jobs(texts["resume"], {e.name for e in employers})
    jobs = True  # Those above every ## heading are among the jobs too.
    for row in resume.rows():
        heading = factsdoc.HEADING.match(row.text)
        if heading and len(heading[1]) <= 2:
            title = " ".join(heading[2].rstrip(": ").lower().replace("&", "and").split())
            jobs = len(heading[1]) == 1 or row.start == over or KNOWN.get(title) == "Experience" or title.startswith("experience")
        elif heading and len(heading[1]) == 3 and jobs:
            rows = resume.under(row)
            named = {part.strip().casefold() for part in heading[2].split("|")}
            if not named & known and not any(re.match(r"\s*####\s", below.text) for below in rows):
                add("resume", resume, row, rows)

    section = facts.section("timeline")
    read = {*(entry.line for entry in employers), *(entry.line for entry in labeled)}
    for row in facts.rows() if section else []:
        heading = factsdoc.HEADING.match(row.text)
        if section and heading and len(heading[1]) == 3 and section.start < row.start < section.end:
            # A labeled line after a heading's own words, such as Education's at the Timeline's end, isn't under it.
            rows = [below for below in facts.under(row, ends={entry.line for entry in labeled}) if below.end <= section.end]
            if not any(below.start <= line < below.end for below in rows for line in read):
                add("facts", facts, row, rows)
    return found


def _taken(raw, jobless: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The headings of `jobless` that the page takes off, each named by its file, its line and its words."""
    taken: list[dict[str, Any]] = []
    for named in _list(raw, "Headings to take off"):
        one = next((head for head in jobless if isinstance(named, dict)
                    and all(head[part] == named.get(part) for part in ("file", "line", "text"))), None)
        if one is None:
            raise ValueError("A heading to take off has moved since the page read it. Reload and try again.")
        if one not in taken:
            taken.append(one)
    return taken


def _block_end(doc: factsdoc.Doc, start: int, stop) -> int:
    """Where a heading's block ends: the next line that `stop` matches, less any blank lines before it."""
    end = start + 1
    while end < len(doc.lines) and not stop(doc.bare(end).strip()):
        end += 1
    while end > start + 1 and not doc.bare(end - 1).strip():
        end -= 1
    return end


def _dates_part(head: dict[str, Any], start: str | None, end: str | None) -> str:
    part, dates = head["parts"][-1], head["dates"]
    for (a, b), new in sorted(((dates.span("start"), start), (dates.span("end"), end)), reverse=True):
        if new is not None:
            part = part[:a] + new + part[b:]
    return part


def _apart(a: tuple[str, str] | None, b: tuple[str, str] | None) -> bool:
    """Whether two spans of dates are known and never overlap."""
    return a is not None and b is not None and (_months(a[1], True) < _months(b[0]) or _months(b[1], True) < _months(a[0]))


def _stint(key: int, roles: list[tuple[str, str, str]], dates: tuple[str, str] | None = None) -> dict[str, Any]:
    """An employer, or a ### heading, as what tells it from another of its name: its dates, and its roles' titles and
    dates. Without dates of its own, as import-resume writes a heading, it has its roles'."""
    dated = [(start, end) for _, start, end in roles if start is not None]
    return {"key": key, "roles": set(roles), "titles": {role[0] for role in roles}, "span": dates or (_span(dated) if dated else None)}


def _pair_stints(stints: list[dict[str, Any]], heads: list[dict[str, Any]]) -> tuple[dict[int, int], set[int]]:
    """Which of `heads`, all of one employer's name, is each of its stints', by their keys, and the stints that could be
    more than one's or share theirs (#761). The surest sign is read first: the same dates or a role in common, then a
    title, then dates that overlap, then being the only one left, unless both have titles and share none (#850). Where a
    sign points at two, it settles nothing, and dates that never overlap rule a heading out."""
    signs = (lambda a, b: a["span"] == b["span"] is not None or any(role[1] is not None for role in a["roles"] & b["roles"]),
             lambda a, b: bool(a["titles"] & b["titles"]),
             lambda a, b: a["span"] is not None and b["span"] is not None,
             lambda a, b: not (a["titles"] and b["titles"]))  # A title they share has paired them above.
    pairs: dict[int, int] = {}
    left, free = list(stints), list(heads)

    def surest() -> tuple[dict[str, Any], dict[str, Any]] | None:
        for sign in signs:
            fits = [(a, b) for a in left for b in free if not _apart(a["span"], b["span"]) and sign(a, b)]
            seen_a, seen_b = Counter(a["key"] for a, _ in fits), Counter(b["key"] for _, b in fits)
            for a, b in fits:
                if seen_a[a["key"]] == seen_b[b["key"]] == 1:
                    return a, b
        return None

    while found := surest():
        pairs[found[0]["key"]] = found[1]["key"]
        left.remove(found[0])
        free.remove(found[1])
    return pairs, {a["key"] for a in left if any(not _apart(a["span"], b["span"]) for b in free)}


def _has(text: str, start: str) -> bool:
    """Whether a line of the resume starts so, as the fact check looks for a section or an employer's heading."""
    return any(row.strip().startswith(start) for row in text.splitlines())


def _with_section(text: str, name: str, rows: list[str], before: str = "") -> str:
    """The resume with a `## name` section of these rows, before the section `before` or else at the end, unless it has one."""
    if _has(text, f"## {name}"):
        return text
    doc = factsdoc.Doc(text)
    at = next((i for i in range(len(doc.lines)) if before and doc.bare(i).strip().startswith(f"## {before}")), None)
    if at is not None:
        doc.insert(at, [f"## {name}", *rows, ""])
    else:
        blank = [""] if doc.lines and doc.bare(len(doc.lines) - 1).strip() else []
        doc.insert(len(doc.lines), [*blank, f"## {name}", *rows])
    return doc.render()


def _over_the_jobs(text: str, employers: set[str]) -> int | None:
    """The line of the ## heading that the resume's jobs are under, or of the first job where none is over it but another
    section's. None when the resume heads no job: it has no ### heading, or only those of a section such as Projects."""
    from ..resumeimport import KNOWN, OTHER_SECTIONS  # Here, since resumeimport reads this module's patterns.

    doc = factsdoc.Doc(text)
    found: list[tuple[int, int]] = []  # How surely each line is the one, surest first, and the line.
    over: int | None = None
    title, empty = "", True
    for index in range(len(doc.lines)):
        row = doc.bare(index).strip()
        if row.startswith("## "):
            over, title, empty = index, " ".join(row[3:].rstrip(": ").lower().replace("&", "and").split()), True
        elif row.startswith("### "):
            named = re.split(r"\s*\|\s*", row[4:].strip())[0] in employers
            another = over is None or KNOWN.get(title, "Experience") != "Experience" or title in OTHER_SECTIONS
            if named or not another:
                rank = 3 if another else 0 if named else 1 if title in KNOWN else 2
                found.append((rank, index if over is None or (another and not empty) else over))
            empty = False
        elif row:
            empty = False
    return min(found)[1] if found else None


def _headed_experience(text: str, at: int) -> str:
    """The resume with the ## heading at this line renamed "## Experience", or with one put over the job there."""
    doc = factsdoc.Doc(text)
    if doc.bare(at).strip().startswith("### "):
        doc.insert(at, ["## Experience"])
    else:
        doc.lines[at] = "## Experience" + doc.lines[at][len(doc.bare(at)):]
    return doc.render()


def _loose_jobs(doc: factsdoc.Doc, start: int, end: int) -> list[tuple[int, int]]:
    """The first and last line of each few lines from `start` to `end` that could name a job that no heading does, right above what
    was done there: neither headings, bullets nor sentences."""
    from ..resumeimport import BULLET_MARK, _says_what  # Here, since resumeimport reads this module's patterns.

    found: list[tuple[int, int]] = []
    first: int | None = None
    for index in range(start, end + 1):
        row = doc.bare(index).strip() if index < end else ""
        if row and len(row) <= 80 and not row.startswith("#") and not BULLET_MARK.match(row) and not _says_what(row):
            first = index if first is None else first
            continue
        if first is not None and row and not row.startswith("#") and index - first <= 4:
            found.append((first, index))
        first = None
    return found


def _names_job(doc: factsdoc.Doc, run: tuple[int, int], role: dict[str, Any], employer: str = "") -> bool:
    """Whether a few loose lines name this role, at `employer` where that isn't said above them, and no year it isn't dated by."""
    said = _plain(" ".join(doc.bare(index) for index in range(*run)))
    years = set(re.findall(r" (\d{4})(?= )", said))
    dated = {value[:4] for value, _ in (role["start"], role["end"]) if value}
    return (_plain(role["title"]) in said and _plain(employer) in said) and (not years or years == dated)


def _plain(text: str) -> str:
    return " ".join(["", *re.findall(r"[^\W_]+", text.casefold()), ""])


def _left_of(doc: factsdoc.Doc, run: tuple[int, int], heads: list[str]) -> list[str]:
    """What some loose lines say that their job's new headings don't, such as its town, less its dates."""
    from ..resumeimport import _dates, _fields  # Here, since resumeimport reads this module's patterns.

    said = set(_plain(" ".join(heads)).split())
    rows = [[part for part in _fields(_dates(doc.bare(index))[1]) if not set(_plain(part).split()) <= said] for index in range(*run)]
    return [", ".join(row) for row in rows if row]


def _over_an_employer(row: str) -> bool:
    return row.startswith(("### ", "## ", "# "))


def _role_heads(doc: factsdoc.Doc, heads: list[dict[str, Any]], employer: dict[str, Any]) -> list[dict[str, Any]]:
    end = _block_end(doc, employer["line"], _over_an_employer)
    return [h for h in heads if h["level"] == 4 and employer["line"] < h["line"] < end]


def _find_role(doc: factsdoc.Doc, heads: list[dict[str, Any]], employer: dict[str, Any], role: factsdoc.Role) -> dict[str, Any] | None:
    """The heading a role of the Timeline's has under its employer's."""
    under = _role_heads(doc, heads, employer)
    exact = [h for h in under if h["parts"][0] == role.title and h["start"] == _value(role.start) and h["end"] == _value(role.end)]
    if exact:
        return exact[0]
    named = [h for h in under if h["parts"][0] == role.title]
    return named[0] if len(named) == 1 else None


def _own_heads(doc: factsdoc.Doc, heads: list[dict[str, Any]], moves: list[dict[str, Any]],
               removed: list[factsdoc.Employer]) -> tuple[dict[str, list[dict[str, Any]]], dict[int, dict[str, Any]], set[int]]:
    """Each employer's own heading, by id() of the Employer, or of the move that adds one, with the headings of each name and the
    employers that can't be told apart. One worked at twice has two of the same name, told apart by their dates and roles.
    Those in the Timeline already take theirs first, and one new to it may have what's left."""
    named: dict[str, list[dict[str, Any]]] = {}
    for h in heads:
        if h["level"] == 3:
            named.setdefault(h["parts"][0], []).append(_stint(
                h["line"], [(r["parts"][0], r["start"], r["end"]) for r in _role_heads(doc, heads, h)], (h["start"], h["end"]) if h["dates"] else None))
    by_line = {h["line"]: h for h in heads}
    settled = [*removed, *(move["old"] for move in moves if move["old"] is not None)]
    own: dict[int, dict[str, Any]] = {}
    unclear: set[int] = set()
    for name, headings in named.items():
        old_stints = [_stint(id(e), [(r.title, _value(r.start), _value(r.end)) for r in e.roles], (_value(e.start), _value(e.end)))
                      for e in settled if e.name == name]
        pairs, unsure = _pair_stints(old_stints, headings)
        new_stints = [_stint(id(m), [(r["new"]["title"], r["new"]["start"][0], r["new"]["end"][0]) for r in m["roles"]])
                      for m in moves if m["old"] is None and m["name"] == name]
        if unsure:
            unsure |= {stint["key"] for stint in new_stints}
        else:
            more, unsure = _pair_stints(new_stints, [h for h in headings if h["key"] not in pairs.values()])
            pairs |= more
        own |= {key: by_line[line] for key, line in pairs.items()}
        unclear |= unsure
    return named, own, unclear


def _under(doc: factsdoc.Doc, head: dict[str, Any], stop: Callable[[str], bool]) -> list[str]:
    """The lines under a heading that go with it, and no other heading."""
    rows = (doc.bare(index) for index in range(head["line"] + 1, _block_end(doc, head["line"], stop)))
    return [row for row in rows if row.strip() and not row.strip().startswith("#")]


def _is_heading(row: str) -> bool:
    return row.startswith("#")


def _resume_lines(texts: dict[str, Any], cfg: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """What taking an employer or a role off takes out of the master resume with its heading: the lines under it, by the
    line each has in facts.md."""
    doc = factsdoc.Doc(texts["resume"])
    heads = _heads(doc)
    employers = factsdoc.Doc(texts["facts"]).timeline(profile.known_titles(cfg, texts))[0]
    _, own, _ = _own_heads(doc, heads, [], employers)
    found: dict[str, dict[str, Any]] = {}
    for employer in employers:
        head = own.get(id(employer))
        if head:
            roles = {str(role.line): _find_role(doc, heads, head, role) for role in employer.roles}
            found[str(employer.line)] = {"all": _under(doc, head, _over_an_employer),
                                         "roles": {line: _under(doc, role, _is_heading) for line, role in roles.items() if role}}
    return found


def _carried(doc: factsdoc.Doc, heads: list[dict[str, Any]], own: dict[int, dict[str, Any]], moves: list[dict[str, Any]],
             removed: list[factsdoc.Employer], notes: list[str]) -> dict[int, tuple[list[str], str]]:
    """What was done in each role taken off that's added again with the same dates, under another employer or title, with the note
    that says so: it goes with the role, by id() of the new one. Of two with the same dates, each goes with the one of its title."""
    gone = [(role, under) for employer, roles in [*((e, e.roles) for e in removed), *((m["old"], m["removed"]) for m in moves if m["old"] is not None)]
            if (head := own.get(id(employer))) for role in roles
            if (at := _find_role(doc, heads, head, role)) and (under := _under(doc, at, _is_heading))]
    added = [(move["name"], pair["new"]) for move in moves for pair in move["roles"] if pair["old"] is None]
    carried: dict[int, tuple[list[str], str]] = {}
    for was, under in gone:
        dates = (_value(was.start), _value(was.end))
        dated = fits = [(name, new) for name, new in added if (new["start"][0], new["end"][0]) == dates]
        if len(fits) > 1 or sum((_value(other.start), _value(other.end)) == dates for other, _ in gone) > 1:
            fits = [(name, new) for name, new in fits if new["title"].casefold() == was.title.casefold()]
        if len(fits) == 1 and id(fits[0][1]) not in carried:
            name, new = fits[0]
            carried[id(new)] = under, (f"Kept {plural(len(under), 'line')} from “{was.title}” under “{new['title']}” at {name}, which has the same "
                                       "dates. If it's another job, take them out of your master resume.")
        elif dated:
            notes.append(f"More than one role has the dates of “{was.title}”, so the {plural(len(under), 'line')} under it went with it. If it was "
                         "one you added, put them back under it in your master resume.")
    return carried


def _sync_headings(text: str, moves: list[dict[str, Any]], removed: list[factsdoc.Employer]) -> tuple[str, list[str]]:
    """profile/resume.md with its headings changed to match the Timeline: renamed, re-dated, added and removed."""
    from ..resumeimport import _role_line  # Here, since resumeimport reads this module's patterns.

    doc = factsdoc.Doc(text)
    heads = _heads(doc)
    sep = next((h["dates"]["sep"] for h in heads if h["dates"]), " – ")
    plan = Plan()
    notes: list[str] = []
    path = profile.FILES["resume"]

    def new_role_head(role: dict[str, Any]) -> str:
        return _role_line(role["title"], role["place"], f"{role['start'][1]}{sep}{role['end'][1]}")

    def fields(head: str) -> list[str]:
        return [part.strip() for part in head.split("|") if part.strip()]

    named, own, unclear = _own_heads(doc, heads, moves, removed)
    carried = _carried(doc, heads, own, moves, removed, notes)

    def with_lines(role: dict[str, Any]) -> list[str]:
        under, note = carried.pop(id(role), ([], ""))
        if note:
            notes.append(note)
        return [new_role_head(role), *under]

    def which(name: str, start: str, end: str) -> str:
        """An employer as a note names it: with its dates where the resume has a heading of that name that isn't its."""
        return f"{name}, {start} – {end}" if name in named else name

    def cant_tell(employer: str) -> str:
        return (f"{path} doesn't show which ### heading is {employer}, so nothing was changed there. "
                "Make this change in your master resume yourself.")

    for employer in removed:
        head = own.get(id(employer))
        label = which(employer.name, employer.start, employer.end)
        if head:
            plan.delete(head["line"], _block_end(doc, head["line"], _over_an_employer))
        elif id(employer) in unclear:
            notes.append(cant_tell(label))
        else:
            notes.append(f"{path} has no ### heading for {label}, so nothing was removed there.")

    experience = next((i for i in range(len(doc.lines)) if doc.bare(i).strip().startswith("## Experience")), None)
    last = _block_end(doc, experience, lambda row: row.startswith(("## ", "# "))) if experience is not None else 0
    # A job that an import couldn't read is there as it was written: its dates, title and employer, over its bullets. Its headings
    # go where those lines are, so what was done there is under them.
    loose = _loose_jobs(doc, experience + 1, last) if experience is not None else []

    def in_place(roles: list[dict[str, Any]], start: int, end: int, employer: str = "") -> list[tuple[dict[str, Any], tuple[int, int]]]:
        """Each role that some loose lines between `start` and `end` name, with those lines, down the page."""
        found = [(role, runs[0]) for role in roles for runs in [[run for run in loose if start <= run[0] < end and _names_job(doc, run, role, employer)]]
                 if len(runs) == 1]
        times = Counter(run for _, run in found)
        return sorted(((role, run) for role, run in found if times[run] == 1), key=lambda pair: pair[1])

    def put(run: tuple[int, int], block: list[str]) -> None:
        plan.delete(*run)
        plan.insert(run[0], [*block, *_left_of(doc, run, [row for row in block if _is_heading(row)])])
        loose.remove(run)

    def add_roles(employer: dict[str, Any], roles: list[dict[str, Any]]) -> None:
        """Head these roles under an employer's heading: over the loose lines that name one, else, where no role is headed there
        yet, the first goes over what was done there, and the rest after it."""
        end = _block_end(doc, employer["line"], _over_an_employer)
        placed = in_place(roles, employer["line"], end)
        for role, run in placed:
            put(run, with_lines(role))
        rest = [role for role in roles if role not in [role for role, _ in placed]]
        if rest and not placed and not _role_heads(doc, heads, employer):
            plan.insert(employer["line"] + 1, with_lines(rest.pop(0)))
        if rest:
            plan.insert(end, [row for role in rest for row in with_lines(role)])
    for index, move in enumerate(moves):
        old, roles = move["old"], move["roles"]
        if old is None:
            # New to the Timeline, but the resume may name it already, as one drafted by `import-resume` does before
            # any work history is typed in. Its heading is kept, and only the roles under it are brought into line.
            if id(move) in unclear:
                notes.append(cant_tell(which(move["name"], *_span_text([r["new"] for r in roles]))))
                continue
            mine = own.get(id(move))
            if mine is not None:
                under = _role_heads(doc, heads, mine)
                new: list[dict[str, Any]] = []
                for pair in roles:
                    role = pair["new"]
                    titled = [h for h in under if h["parts"][0] == role["title"]]
                    same = [h for h in titled if (h["start"], h["end"]) == (role["start"][0], role["end"][0])]
                    found = same[0] if same else titled[0] if len(titled) == 1 else None
                    if found is None:
                        new.append(role)
                    # An empty field, as in "Title | | dates", is how a heading with no place may be written.
                    # So is one an earlier version wrote, "Title | dates", which drafts may hold as it is.
                    elif fields(" | ".join(found["parts"])) != fields(new_role_head(role)[5:]):
                        plan.set(found["line"], found["prefix"] + new_role_head(role)[5:])
                add_roles(mine, new)
                continue
            start, end = _span_text([r["new"] for r in roles])
            block = [f"### {move['name']} | {start}{sep}{end}", *(row for r in roles for row in with_lines(r["new"]))]
            placed = in_place([r["new"] for r in roles], 0, last, move["name"])
            if placed:
                others = [role for r in roles if (role := r["new"]) not in [role for role, _ in placed]]
                runs = {run for _, run in placed}
                between = [h["line"] for h in heads] + [run[0] for run in loose if run not in runs]
                # Named again, with the dates it had there, where another job is between two of its own.
                over = [sum(at < run[0] for at in between) for _, run in placed]
                for stretch in ([pair for pair, n in zip(placed, over, strict=True) if n == above_it] for above_it in sorted(set(over))):
                    start, end = _span_text([*others, *(role for role, _ in stretch)])
                    above = [f"### {move['name']} | {start}{sep}{end}", *(row for role in others for row in with_lines(role))]
                    for role, run in stretch:
                        put(run, [*above, *with_lines(role)])
                        above, others = [], []
                continue
            after = next((own[id(m["old"])] for m in moves[index + 1:] if id(m["old"]) in own), None)
            if after:
                plan.insert(after["line"], block)
            elif experience is not None:
                # The only job there is over what's there, unless some of that names another.
                only = len(moves) == 1 and not loose and not any(experience < h["line"] < last for h in heads)
                plan.insert(experience + 1 if only else last, block)
            else:
                notes.append(f"{path} has no ## Experience section, so {move['name']} wasn't added there.")
            continue
        if move["name"] == old.name and not move["removed"] and not any(
                r["old"] is None or _role_changed(r["old"], r["new"]) for r in roles):
            continue
        head = own.get(id(old))
        if head is None:
            label = which(old.name, old.start, old.end)
            notes.append(cant_tell(label) if id(old) in unclear else
                         f"{path} has no ### heading for {label}, so its headings weren't changed. Add them in your master resume.")
            continue
        parts = list(head["parts"])
        if move["name"] != old.name:
            parts[0] = move["name"]
        before_span = _span([(_value(r.start), _value(r.end)) for r in old.roles]) if old.roles else None
        after_span = _span([(r["new"]["start"][0], r["new"]["end"][0]) for r in roles])
        if before_span and head["dates"] and (head["start"], head["end"]) == before_span and after_span != before_span:
            start, end = _span_text([r["new"] for r in roles])
            parts[-1] = _dates_part(head, start if after_span[0] != before_span[0] else None,
                                    end if after_span[1] != before_span[1] else None)
        if parts != head["parts"]:
            plan.set(head["line"], head["prefix"] + " | ".join(parts))
        for was in move["removed"]:
            found = _find_role(doc, heads, head, was)
            if found:
                plan.delete(found["line"], _block_end(doc, found["line"], _is_heading))
            else:
                notes.append(f"{path} has no #### heading for {was.title} at {old.name}, so nothing was removed there.")
        added: list[dict[str, Any]] = []
        for at, pair in enumerate(roles):
            was, role = pair["old"], pair["new"]
            if was is None:
                if not _role_heads(doc, heads, head) or in_place([role], head["line"], _block_end(doc, head["line"], _over_an_employer)):
                    added.append(role)
                    continue
                following = next((_find_role(doc, heads, head, p["old"]) for p in roles[at + 1:] if p["old"] is not None
                                  and _find_role(doc, heads, head, p["old"])), None)
                plan.insert(following["line"] if following else _block_end(doc, head["line"], _over_an_employer), with_lines(role))
                continue
            if not _role_changed(was, role):
                continue
            found = _find_role(doc, heads, head, was)
            if found is None:
                notes.append(f"{path} has no #### heading for {was.title} at {old.name}, so it wasn't changed there.")
                continue
            new_title, new_place, new_start, new_end = _role_changes(was, role)
            parts = list(found["parts"])
            if new_title is not None:
                parts[0] = new_title
            if new_place is not None:
                if len(parts) >= 3:
                    parts[1] = new_place
                elif new_place:
                    parts.insert(1, new_place)
            if found["dates"] and (new_start is not None or new_end is not None):
                parts[-1] = _dates_part(found, new_start, new_end)
            plan.set(found["line"], found["prefix"] + " | ".join(parts).replace("|  |", "| |"))
        add_roles(head, added)
    plan.apply(doc)
    return doc.render(), notes


@view_part("history")
def _history_view(texts: dict[str, str], cfg: dict[str, Any]) -> dict[str, Any]:
    """Where the resume's headings are checked from, the lines every resume should include, what each job has under its
    heading in the master resume, the headings with no job under them, and those that read as a job the Timeline lacks."""
    guard = cfg.get("guard", {})
    heading = str(guard.get("heading_source", "") or "")
    heads = [(head["job"], {part: head[part] for part in ("file", "line", "text")}) for head in _jobless(texts, cfg)]
    return {"heading_source": {"path": heading, "written": _written(heading)},
            "expected": [{"text": str(item.get("text", "")), "label": str(item.get("label", ""))}
                         for item in guard.get("expected_on_resume", []) if isinstance(item, dict)],
            "resume_lines": _resume_lines(texts, cfg), "jobless": [head for job, head in heads if not job], "unlisted": [head for job, head in heads if job]}
