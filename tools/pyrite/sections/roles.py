"""Roles you want: [[track]], the title lists and [scoring], with a preview from the real scorer."""
import re
import sqlite3
from contextlib import closing
from typing import Any

from .. import dealbreakers, discover, factsdoc, myroles, phrases, runnotes, score, store, tomledit, workspace
from ..steps import MAX_PATTERN, Draft, _config, _list, _one_line, _set_emphasis, drafter, view_part

# The "**Roles so far:**" bullet in run-notes.md, prose about the kinds of role you've gone for.
ROLES_SO_FAR = re.compile(r"(?P<head>(?P<indent>[ \t]*)[-*][ \t]+\*\*Roles so far:?\*\*:?)(?P<text>.*)")
# What [scoring] lists the section edits, as it names them. Each is matched as whole words, in any case.
# The titles most searches leave out, offered on Never these titles as groups to tick. Each pattern is read as whole
# words in any case, as that list's are, and none catches an engineering title: "driver" alone or "server" alone would
# drop a driver developer or a server engineer, so they're named in full. Internships are the ones a blank workspace
# starts with. `examples` are titles each group must catch, for the tests.
TITLE_GROUPS: tuple[dict[str, Any], ...] = (
    {"id": "interns", "label": "Not internships or apprenticeships", "patterns": list(workspace.BLANK_SET[0][2]),
     "examples": ["Software Engineering Intern", "Summer Internship", "Co-op, Firmware", "Electrical Apprentice"]},
    {"id": "sales", "label": "Not sales or marketing",
     "patterns": [r"sales (?:rep\w*|associate|representative|manager|director|executive|development)", r"salesperson\w*",
                  r"account executives?", r"business development", r"marketing (?:manager|specialist|coordinator|director|associate)"],
     "examples": ["Sales Representative", "Enterprise Account Executive", "Marketing Manager", "Business Development Rep",
                  "Salesperson"]},
    {"id": "healthcare", "label": "Not healthcare",
     "patterns": [r"nurses?", r"nursing", r"physicians?", r"pharmacists?", r"pharmacy tech\w*", r"medical assistants?",
                  r"(?:physical|occupational|respiratory|massage) therapists?", r"dental (?:assistant|hygienist)s?",
                  r"caregivers?"],
     "examples": ["Registered Nurses", "Physician Assistant", "Pharmacy Technician", "Physical Therapist"]},
    {"id": "support", "label": "Not customer support",
     "patterns": [r"customer (?:service|support|success) (?:rep\w*|agent|associate|specialist|manager)s?",
                  r"call cent(?:er|re) (?:agent|rep\w*)s?", r"receptionists?"],
     "examples": ["Customer Service Representative", "Customer Success Manager", "Call Center Agent"]},
    {"id": "retail", "label": "Not retail or food service",
     "patterns": [r"cashiers?", r"retail (?:associate|sales|clerk|manager)s?", r"baristas?", r"store manager",
                  r"line cooks?", r"dishwashers?"],
     "examples": ["Retail Associate", "Cashiers", "Barista", "Store Manager", "Line Cooks"]},
    {"id": "driving", "label": "Not driving or warehouse",
     "patterns": [r"(?:truck|delivery|cdl) drivers?", r"cdl", r"warehouse (?:associate|worker|operative|picker|packer)s?",
                  r"forklift", r"couriers? (?:driver|associate)s?"],
     "examples": ["CDL Truck Driver", "Warehouse Associate", "Forklift Operator", "Delivery Drivers"]},
    {"id": "teaching", "label": "Not teaching",
     "patterns": [r"teachers?", r"tutors?", r"professors?", r"teaching assistants?"],
     "examples": ["High School Teacher", "Math Tutor", "Assistant Professor", "Teachers"]},
)
# The two score limits under [run]: under the first a posting isn't stored, and under the second its draft is written
# after the rest.
SCORE_LIMITS = {"min_score": "The least a board check keeps", "tailor_min_score": "Drafts go last under"}
# The limit for a job kept only for a preferred city, which may be left out (score.moving_score).
MOVE_LIMIT = "The least for a job you'd move for"
TITLE_LISTS = {"level_top": "Top-level words", "level_mid": "Senior words", "exclude_titles": "Never these titles"}
MAX_POINTS = 100
# How many prospects the preview names under each heading. Its counts cover every one.
PROSPECTS_SHOWN = 25
# A title no pattern should match. One that does would match any title at all.
NONSENSE_TITLE = "qzxjv"
DROPPED = {"title": "no role type takes its title", "location": "its place is outside your area",
           "not_open": "it says there's no opening", "scam": "it shows a scam's signs",
           "expired": "its closing date has gone by"}


def _limit(raw, what: str) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int) or not 0 <= raw <= MAX_POINTS:
        raise ValueError(f"{what} should be a whole number from 0 to {MAX_POINTS}.")
    return raw


def _strings(value) -> list[str]:
    """A list of text from search.toml, or one string written without the brackets, as the scorer reads both."""
    if isinstance(value, str):
        return [value]
    return [str(item) for item in value] if isinstance(value, list) else []


def _ordered(was: list[str], want: list[str]) -> list[str]:
    """A list as edit_list leaves it: the items kept in their old order, then the new ones."""
    return [value for value in was if value in want] + [value for value in want if value not in was]


def _title_pattern(raw, what: str, whole: bool) -> str:
    """A pattern for a title list, refused if it can't be read or would match any title. `whole` is for the [scoring]
    lists, which the scorer wraps to match whole words."""
    pattern = _one_line(raw, what)
    if not pattern:
        raise ValueError(f"{what} can't be empty.")
    if len(pattern) > MAX_PATTERN:
        raise ValueError(f"{what} can be at most {MAX_PATTERN} characters.")
    try:
        compiled = re.compile(rf"\b(?:{pattern})\b" if whole else pattern, re.I)
    except re.error as err:
        raise ValueError(f"{pattern!r} isn't a pattern Pyrite can read ({err}).") from None
    if re.fullmatch(pattern, "") is not None or compiled.search(NONSENSE_TITLE):
        raise ValueError(f"{pattern!r} matches any title at all, so it can't be used here.")
    return pattern


def _plain_title(raw) -> str:
    title = _one_line(raw, "A job title")
    if title and not re.findall(r"[^\s,\-–.()]+", title):
        raise ValueError(f"“{title}” has no words in it to match.")
    return title


def _points(raw, what: str, least: int = 0) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int | float | str):
        raise ValueError(f"{what} should be a whole number.")
    try:
        number = float(raw)
    except ValueError:
        raise ValueError(f"{what} should be a whole number.") from None
    if not number.is_integer() or not least <= number <= MAX_POINTS:
        raise ValueError(f"{what} should be a whole number from {least} to {MAX_POINTS}.")
    return int(number)


def _roles_so_far(text: str) -> dict[str, Any]:
    """The Roles so far bullet in run-notes.md: its line, its text, and how many lines sit under it, which the section
    leaves as they are."""
    doc = factsdoc.Doc(text)
    for index in range(len(doc.lines)):
        match = ROLES_SO_FAR.fullmatch(doc.bare(index))
        if not match:
            continue
        end = index + 1
        while end < len(doc.lines) and doc.bare(end).strip() and \
                len(doc.bare(end)) - len(doc.bare(end).lstrip()) > len(match["indent"]):
            end += 1
        return {"line": index, "text": match["text"].strip(), "more": end - index - 1}
    return {"line": None, "text": "", "more": 0}


def _roles_so_far_set(text: str, want: str) -> tuple[str, int]:
    """run-notes.md with the Roles so far bullet saying `want`, and whether that's a change. The bullet is added above
    Emphasis by track if it isn't there, and emptied rather than taken out, so the daily run still sees where it goes.
    Its text unchanged leaves the file exactly as it was."""
    found = _roles_so_far(text)
    if want == found["text"]:
        return text, 0
    doc = factsdoc.Doc(text)
    if found["line"] is not None:
        match = ROLES_SO_FAR.fullmatch(doc.bare(found["line"]))
        assert match is not None  # It was found by this pattern.
        doc.set_line(found["line"], match["head"] + (f" {want}" if want else ""))
    elif not text.strip():
        return f"# Run notes\n\n- **Roles so far:** {want}\n", 1
    else:
        line = runnotes.emphasis(text)["line"]
        heading = runnotes.BULLET.match(doc.bare(line)) if line is not None else None
        if heading:
            doc.insert(line, [f"{heading['indent']}- **Roles so far:** {want}"])
        else:
            runnotes.append(doc, [f"- **Roles so far:** {want}"])
    return doc.render(), 1


def _track_industry_names(cfg: dict[str, Any]) -> list[str]:
    """The industries a role type can be limited to: the names under [[promote.industry]], which Settings › Cities and
    industries edits. The scorer matches a track's industries to these exactly."""
    found = _table(cfg, "promote").get("industry")
    tables = found if isinstance(found, list) else []
    return list(dict.fromkeys(str(i["name"]) for i in tables if isinstance(i, dict) and i.get("name")))


def _track_industries(raws, before: list[str], known: list[str]) -> list[str]:
    """The industries a role type asks for, each spelled as it is under [[promote.industry]]. A name the track already
    has stays even if no industry is called that, so an unchanged role type saves unchanged; the notes point it out."""
    names: list[str] = []
    for value in (_one_line(raw, "An industry") for raw in _list(raws, "Industries")):
        if value and value not in before:
            match = next((name for name in known if name.lower() == value.lower()), None)
            if match is None:
                raise ValueError(f"“{value}” isn't an industry under Settings › Cities and industries. "
                                 + (f"Pick one of {', '.join(known)}, or add it there first." if known
                                    else "Add it there first, then pick it here."))
            value = match
        if value:
            names.append(value)
    return list(dict.fromkeys(names))


def _track_entries(text: str, tracks: list[Any]) -> list[dict[str, str]]:
    """Each [[track]] in search.toml as written: its header line, its keys, and the comment lines just above it, which
    are about it. The first one's comments are about every track, so they aren't its own."""
    headers = [item for item in tomledit.scan(text) if isinstance(item, tomledit.Header)]
    entries: list[dict[str, str]] = []
    for at, header in enumerate(headers):
        if header.name[:1] != ("track",):
            continue
        if header.name != ("track",) or not header.array:
            raise ValueError("search.toml has a table inside [[track]], which this section can't change. Change it in the file.")
        stop = headers[at + 1].start if at + 1 < len(headers) else len(text)
        lines = text[header.end:stop].splitlines(keepends=True)
        keep = len(lines)
        while keep and (not lines[keep - 1].strip() or lines[keep - 1].lstrip().startswith("#")):
            keep -= 1
        entries.append({"header": text[header.start:header.end], "body": "".join(lines[:keep]),
                        "tail": "".join(lines[keep:]), "lead": entries[-1]["tail"] if entries else ""})
    if len(entries) != len(tracks):
        raise ValueError("search.toml's role types aren't each written under a [[track]] line, so this section can't "
                         "change them. Change them in the file.")
    return entries


def _track_body(body: str, old: dict[str, Any] | None, new: dict[str, Any]) -> str:
    """A [[track]]'s keys with the form's changes made a key at a time, read as a file of their own, so comments and
    keys this section doesn't edit stay as they were."""
    was = old or {}
    if new["name"] != was.get("name"):
        body = tomledit.set_value(body, (), "name", new["name"])
    for key, literal in (("titles", False), ("title", True), ("industries", False), ("renamed_from", False)):
        before, want = _strings(was.get(key)), new[key]
        if want == before:
            continue
        if not want:
            body = tomledit.delete_value(body, (), key)
        elif isinstance(was.get(key), list):
            body = tomledit.edit_list(body, (), key, remove=[v for v in before if v not in want],
                                      add=[v for v in want if v not in before], literal=literal)
        else:
            body = tomledit.set_value(body, (), key, want, literal)
    if old is None or new["needs_level"] != bool(was.get("needs_level", False)):
        body = tomledit.set_value(body, (), "needs_level", new["needs_level"])
    if new["local_only"] != bool(was.get("local_only", False)):
        body = tomledit.set_value(body, (), "local_only", True) if new["local_only"] else tomledit.delete_value(body, (), "local_only")
    return body


def _track_form(raws, old_tracks: list[Any], industries: list[str]) -> list[dict[str, Any]]:
    """The role types the form asks for, in order, each checked. A new one left blank is left out. A role type sent
    without `industries` keeps the ones it has; `industries` are the names it may pick from."""
    wanted: list[dict[str, Any]] = []
    seen: set[int] = set()
    names: set[str] = set()
    for raw in _list(raws, "Role types"):
        if not isinstance(raw, dict):
            raise ValueError("A role type should be a name and its job titles.")
        index = raw.get("index")
        if index is not None and (not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(old_tracks)
                                  or not isinstance(old_tracks[index], dict) or index in seen):
            raise ValueError("search.toml's role types have changed since the page read it. Reload and try again.")
        old = old_tracks[index] if index is not None else {}
        name = _one_line(raw.get("name"), "A role type's name")
        titles = list(dict.fromkeys(t for t in (_plain_title(r) for r in _list(raw.get("titles"), "Job titles")) if t))
        before = _strings(old.get("title"))
        patterns = list(dict.fromkeys(
            p if p in before else _title_pattern(p, "A title pattern", whole=False)
            for p in (_one_line(r, "A title pattern") for r in _list(raw.get("patterns"), "Title patterns")) if p))
        if index is None and not name and not titles and not patterns:
            continue
        if not name:
            raise ValueError("Every role type needs a name.")
        if "*" in name:
            raise ValueError(f"“{name}” has a * in it, which run-notes.md would read as formatting.")
        if name.lower() in names:
            raise ValueError(f"There are two role types called “{name}”.")
        if not titles and not patterns:
            raise ValueError(f"{name} needs at least one job title, or it takes no postings at all.")
        had = _strings(old.get("industries"))
        limited = _track_industries(raw["industries"], had, industries) if "industries" in raw else had
        if index is not None:
            seen.add(index)
        names.add(name.lower())
        wanted.append({
            "index": index, "name": name,
            "titles": _ordered(_strings(old.get("titles")), titles), "title": _ordered(before, patterns),
            "industries": _ordered(had, limited),
            "needs_level": bool(raw.get("needs_level", old.get("needs_level", False))),
            "local_only": bool(raw.get("local_only", old.get("local_only", False))),
        })
    for w in wanted:
        # A job already drafted keeps the name its role type had, so that's kept beside the new one for myroles.type_now(),
        # until a role type has it again (#774).
        old = old_tracks[w["index"]] if w["index"] is not None else {}
        had = [*_strings(old.get("renamed_from")), *([str(old["name"])] if old.get("name") else [])]
        w["renamed_from"] = [each for each in dict.fromkeys(had) if each.lower() not in names]
    # Taking off the last one would drop every posting. A new workspace starts with none, which is no change of yours.
    if not wanted and old_tracks:
        raise ValueError("Keep at least one role type. With none, every posting is dropped.")
    return wanted


def _write_tracks(text: str, cfg: dict[str, Any], raws) -> tuple[str, int, list[dict[str, Any]], list[str]]:
    """search.toml with [[track]] as the form has it, how many edits that is, the role types wanted, and the names of
    the ones taken out. A track that's unchanged and still next to the one before it is written back exactly as it was."""
    old_tracks = _tracks(cfg)
    wanted = _track_form(raws, old_tracks, _track_industry_names(cfg))
    kept = [w["index"] for w in wanted if w["index"] is not None]
    removed = [str(t.get("name", "")) for i, t in enumerate(old_tracks) if i not in kept and isinstance(t, dict)]
    count = len(removed) + sum(w["index"] is None for w in wanted) + (kept != sorted(kept))
    for w in wanted:
        if w["index"] is None:
            continue
        old = old_tracks[w["index"]]
        count += (w["name"] != old.get("name")) + sum(w[key] != bool(old.get(key, False)) for key in ("needs_level", "local_only"))
        count += sum(len(set(w[key]) ^ set(_strings(old.get(key)))) for key in ("titles", "title", "industries"))
    if not count:
        return text, 0, wanted, removed
    entries = _track_entries(text, old_tracks)
    eol = "\r\n" if "\r\n" in text else "\n"
    pieces, expected = [], []
    previous = None
    for at, w in enumerate(wanted):
        index = w["index"]
        old = old_tracks[index] if index is not None else None
        entry = entries[index] if index is not None else {"header": f"[[track]]{eol}", "body": "", "lead": eol}
        lead = entry["lead"]
        if at == 0:
            lead = lead.lstrip("\r\n")
        elif index is None or previous is None or index != previous + 1:
            lead = lead if lead.startswith(("\n", "\r\n")) else eol + lead
        pieces.append(lead + entry["header"] + _track_body(entry["body"], old, w))
        track = dict(old or {})
        track["name"] = w["name"]
        for key in ("titles", "title", "industries", "renamed_from"):
            if w[key] != _strings(track.get(key)):
                if w[key]:
                    track[key] = w[key]
                else:
                    track.pop(key, None)
        if old is None or w["needs_level"] != bool(track.get("needs_level", False)):
            track["needs_level"] = w["needs_level"]
        if w["local_only"] != bool(track.get("local_only", False)):
            track.pop("local_only", None)
            if w["local_only"]:
                track["local_only"] = True
        expected.append(track)
        previous = index
    return tomledit.replace_table(text, "track", "".join(pieces), expected), count, wanted, removed


def _table(cfg: dict[str, Any], name: str) -> dict[str, Any]:
    found = cfg.get(name)
    return found if isinstance(found, dict) else {}


def _tracks(cfg: dict[str, Any]) -> list[Any]:
    found = cfg.get("track")
    return found if isinstance(found, list) else []


def _with_scoring(cfg: dict[str, Any]) -> dict[str, Any]:
    """A config with every [scoring] list the scorer reads, empty where search.toml has none."""
    return {**cfg, "scoring": {"level_top": [], "level_mid": [], "exclude_titles": [], "keywords": [], "flags": [],
                               **_table(cfg, "scoring")}}


def try_title(title: str, cfg: dict[str, Any]) -> dict[str, Any]:
    """How the scorer reads one job title: the role type it goes to, if any, and why each one that matches its words
    does or doesn't take it."""
    cfg = _with_scoring(cfg)
    excluded = next((p for p in _strings(cfg["scoring"]["exclude_titles"]) if re.search(rf"\b(?:{p})\b", title, re.I)), None)
    seniority = score.level(title, cfg)
    matched = score.match_track(title, cfg, {"company": "", "description": ""})
    near = score.match_track(title, cfg, {"company": "", "description": ""}, place=score.NEAR)
    try:
        other = not near and score.other_title(title, cfg)
    except re.error:  # A pattern that can't be read is named beside it, and this still says what the rest make of a title.
        other = False
    any_level = _table(cfg, "location").get("nearby_any_level", True) is not False
    tracks = []
    for track in _tracks(cfg):
        if not isinstance(track, dict):
            continue
        plain = next((words for words in _strings(track.get("titles")) if re.search(score.title_pattern(words), title, re.I)), None)
        pattern = None if plain else next((p for p in _strings(track.get("title")) if re.search(p, title, re.I)), None)
        if plain is None and pattern is None:
            continue
        why = ("only for postings in your area" if track.get("local_only")
               else f"it has no senior word, which this role type needs{' outside your area' if any_level else ''}"
               if track.get("needs_level") and not seniority
               else f"only for postings in {', '.join(map(str, track['industries']))}" if track.get("industries") else "")
        tracks.append({"name": str(track.get("name", "")), "plain": plain, "pattern": pattern, "why": why})
    return {"title": title, "excluded": excluded, "level": seniority, "tracks": tracks,
            "track": matched[0] if matched and not excluded else None,
            # What takes it in your area, where a title needn't say it's senior.
            "near": near[0] if near and not excluded else None,
            # Whether your preferred cities take it too: a role type for your area alone doesn't.
            "city": bool(not excluded and score.match_track(title, cfg, {"company": "", "description": ""}, place=score.CITY)),
            # Whether a remote one is taken too, when it asks for enough (score.NO_LEVEL_SHARE).
            "remote": bool(not excluded and not matched and _table(cfg, "location").get("accept_remote", True)
                           and score.match_track(title, cfg, {"company": "", "description": ""}, place=score.CITY)),
            # And whether one none of them takes may still be kept there, for what its posting asks for.
            "other": other}


def _prospects(before: dict[str, Any], cfg: dict[str, Any], changed: bool) -> dict[str, Any]:
    """What a rescore with `cfg` would do to the prospects, each one a board found that's still new, scored as
    `pyrite rescore` scores it, by its best listing, and compared with how the settings `before` score it. One that `before` would leave
    out too is marked `already`, since the next rescore leaves it out either way. Read from the database without changing it."""
    found: dict[str, Any] = {"total": 0, "changed": changed, "kept": 0, "held": 0, "dropped": [], "moved": [],
                             "more_dropped": 0, "more_moved": 0}
    path = store.DB_PATH
    if not path.is_file():
        return found
    min_score = (cfg.get("run") or {}).get("min_score", 0)
    try:
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM jobs WHERE status = 'new' AND source_key NOT IN ('seed', 'manual') "
                                "ORDER BY score DESC").fetchall()
            found["total"] = len(rows)
            if not changed:
                return found
            old, new = _with_scoring(before), _with_scoring(cfg)
            listed_before, listed_after = discover._at_best(conn, old), discover._at_best(conn, new)
            for row in rows:
                # Against the settings as they are, not the stored score, so what's shown is what this change does.
                was, was_reason = discover.judge(conn, listed_before(row), old)
                verdict, reason = discover.judge(conn, listed_after(row), new)
                named = {"id": row["id"], "company": row["company"], "title": row["title"], "before": was.score,
                         "track_before": was.track}
                if reason:
                    held = discover.acted_on(conn, row)
                    found["held"] += held
                    why = DROPPED.get(reason, reason.replace("_", " "))
                    if reason == "score":
                        why = f"it would score {verdict.score}, under " + (
                            f"min_score {min_score}" if verdict.score < min_score
                            else f"the {score.moving_score(new):g} a job you'd move for needs")
                    found["dropped"].append({**named, "why": why, "held": held, "already": bool(was_reason)})
                    continue
                found["kept"] += 1
                if verdict.score != was.score or verdict.track != was.track:
                    found["moved"].append({**named, "after": verdict.score, "track_after": verdict.track,
                                           "was_dropped": bool(was_reason)})
    except sqlite3.Error as err:
        return {**found, "error": f"Pyrite couldn't read your prospects ({err})."}
    except (KeyError, TypeError, ValueError, re.error) as err:
        return {**found, "error": f"Pyrite couldn't score your prospects with these settings ({err})."}
    found["moved"].sort(key=lambda job: -abs(job["after"] - (job["before"] or 0)))
    for key, more in (("dropped", "more_dropped"), ("moved", "more_moved")):
        found[more] = max(0, len(found[key]) - PROSPECTS_SHOWN)
        found[key] = found[key][:PROSPECTS_SHOWN]
    return found


def _roles_view(cfg: dict[str, Any], texts: dict[str, str]) -> dict[str, Any]:
    """The role types and [scoring] lists as the section edits them, with the Roles so far line from run-notes.md, and
    the industries a role type can be limited to."""
    scoring = _table(cfg, "scoring")
    tracks = []
    for index, track in enumerate(_tracks(cfg)):
        if isinstance(track, dict):
            tracks.append({"index": index, "name": str(track.get("name", "")), "titles": _strings(track.get("titles")),
                           "patterns": _strings(track.get("title")), "needs_level": bool(track.get("needs_level")),
                           "local_only": bool(track.get("local_only")),
                           "industries": _strings(track.get("industries"))})
    return {
        "tracks": tracks,
        **{key: _strings(scoring.get(key)) for key in TITLE_LISTS},
        "title_groups": [{"id": group["id"], "label": group["label"], "patterns": group["patterns"],
                          "on": all(p in _strings(scoring.get("exclude_titles")) for p in group["patterns"])}
                         for group in TITLE_GROUPS],
        "keywords": [list(row) for row in scoring.get("keywords", []) if isinstance(row, list)],
        "skills": [{"name": skill, "pattern": str(row[0])} for row in scoring.get("keywords", [])
                   if isinstance(row, list) and row and (skill := _skill_name(str(row[0])))],
        "skill_points": SKILL_POINTS,
        "flags": [list(row) for row in scoring.get("flags", []) if isinstance(row, list)],
        "min_score": (cfg.get("run") or {}).get("min_score", 0),
        "tailor_min_score": (cfg.get("run") or {}).get("tailor_min_score", 0),
        "relocate_min_score": (cfg.get("run") or {}).get("relocate_min_score"),
        "moving_margin": score.MOVING_MARGIN,
        "industry_names": _track_industry_names(cfg),
        "roles_so_far": _roles_so_far(texts["run_notes"]),
    }


# The points a skill added in plain words is worth. Five or six of them reach score.KEYWORD_CAP.
SKILL_POINTS = 8


def _skill_name(pattern: str) -> str | None:
    """The plain words a skill's pattern was made from, as score.plain_pattern makes it, or None for one written by hand."""
    inner = re.fullmatch(r"\(\?<!\\w\)(.*)\(\?!\\w\)", pattern)
    if not inner:
        return None
    words = [re.sub(r"\\(.)", r"\1", word) for word in inner.group(1).split(score._BETWEEN)]
    name = " ".join(words)
    return name if score.plain_pattern(name) == pattern else None


def _rows(raws, what: str, labeled: bool, old: list[Any]) -> list[list[Any]]:
    """Skill points ([pattern, points]) or flags ([label, pattern, points]) from the form. A row left blank is left out."""
    rows: list[list[Any]] = []
    known = {str(row[1 if labeled else 0]) for row in old if isinstance(row, list) and len(row) > (1 if labeled else 0)}
    for raw in _list(raws, what):
        if not isinstance(raw, list) or len(raw) != (3 if labeled else 2):
            raise ValueError(f"Each of {what.lower()} should be {'a label, ' if labeled else ''}a pattern and its points.")
        label = _one_line(raw[0], "A flag's label") if labeled else ""
        pattern = _one_line(raw[1 if labeled else 0], "A pattern")
        points = raw[-1]
        if not label and not pattern and points in (None, ""):
            continue
        if labeled and not label:
            raise ValueError("Every flag needs a label: it's what the card shows.")
        if not pattern:
            raise ValueError(f"{'“' + label + '”' if label else 'A row'} needs a pattern.")
        if labeled and phrases.unknown(pattern):
            raise ValueError(f"Pyrite keeps no phrases called {pattern}. It has {', '.join(f'@{name}' for name in phrases.FAMILIES)}.")
        if pattern not in known:
            pattern = _title_pattern(pattern, "A pattern", whole=False)
        number = _points(points, f"The points for {label or pattern!r}", -MAX_POINTS if labeled else 0)
        rows.append([label, pattern, number] if labeled else [pattern, number])
    return rows


def _set_rows(text: str, key: str, rows: list[list[Any]]) -> str:
    """search.toml with a [scoring] list of rows set, one row to a line, so a later change to one row changes one line.
    A list packed several rows to a line by hand is set out that way the first time it changes."""
    pair = next((item for item in tomledit.scan(text) if isinstance(item, tomledit.Pair) and item.table == ("scoring",)
                 and item.key == (key,) and not item.array), None)
    if pair is None:
        return tomledit.set_value(text, "scoring", key, rows, literal=True)
    eol = "\r\n" if "\r\n" in text else "\n"
    new = text[:pair.value_start] + tomledit.dump(rows, literal=True, layout="lines", eol=eol) + text[pair.value_end:]
    expected = _config(text)
    expected["scoring"][key] = rows
    if _config(new) != expected:
        raise ValueError(f"Changing {key} would have changed something else in search.toml, so nothing was changed.")
    return new


def _dealbreakers_follow(text: str, cfg: dict[str, Any], was: list[Any], now: list[Any]) -> tuple[str, list[str]]:
    """search.toml with each flag made a dealbreaker called what its row is called now, since [dealbreakers] knows it by its
    label (#812), and a note for each whose row was taken off, which then holds nothing back."""
    ruled_out = list(dealbreakers.rules(cfg)["flags"])
    called = dealbreakers.flags_renamed(ruled_out, was, now)
    if called != ruled_out and set(called) != set(ruled_out):
        text = tomledit.edit_list(text, dealbreakers.TABLE, "flags", remove=[f for f in _strings(_table(cfg, dealbreakers.TABLE).get("flags"))
                                                                             if f.strip() not in called], add=called)
    had, have = ({str(row[0]).strip() for row in rows} for rows in (was, now))
    return text, [f"“{flag}” is one of your dealbreakers, and no flag is called that now, so it holds nothing back. Settings › "
                  "Dealbreakers has the flags you can tick." for flag in called if flag in had - have]


def _emphasis_follows(text: str, names: list[str], renames: dict[str, str], removed: list[str]) -> tuple[str, int]:
    """run-notes.md with the line under Emphasis by track of each role type in `names` following its rename, or taken out
    with it. What it says is My roles' to edit. A line that's there under the new name would hide the one renamed onto it,
    so that's refused."""
    lines = [name for name, _ in runnotes.emphasis_tracks(text)]
    under = runnotes.lines_for([*(name for name in names if name not in removed), *removed], lines)
    moves = {line: renames[name] for name, line in under.items() if name in renames}
    gone = [line for name, line in under.items() if name in removed]
    for line, new in moves.items():
        taken = next((each for each in lines if each not in moves and each not in gone and each.lower() == new.lower()
                      and (each == new or new.lower() != line.lower())), None)
        if taken:
            raise ValueError(f"run-notes.md has a line for “{taken}” under Emphasis by track already, beside the one for “{line}”. "
                             "Take one out in the file first, or use another name.")
    return _set_emphasis(text, [(line, new, None) for line, new in moves.items()], gone)


@drafter("roles")
def _roles(texts: dict[str, Any], cfg: dict[str, Any], edits: dict[str, Any]) -> Draft:
    out = dict(texts)
    notes: list[str] = []
    count = 0
    config = texts["config"]
    scoring = _table(cfg, "scoring")
    wanted: list[dict[str, Any]] = []
    if "tracks" in edits:
        config, count, wanted, removed = _write_tracks(config, cfg, edits["tracks"])
        old_names = {i: str(t.get("name", "")) for i, t in enumerate(_tracks(cfg)) if isinstance(t, dict)}
        renames = {old_names[w["index"]]: w["name"] for w in wanted if w["index"] is not None and old_names[w["index"]] not in ("", w["name"])}
        # Two role types of one name, as only a hand can write, share a line, so it stays while one of them does.
        staying = {old_names[w["index"]] for w in wanted if w["index"] is not None and old_names[w["index"]] == w["name"]}
        moves = {old: new for old, new in renames.items() if old not in staying}
        out["run_notes"], said = _emphasis_follows(texts["run_notes"], list(dict.fromkeys(old_names.values())), moves,
                                                   [name for name in removed if name not in staying])
        out["run_notes"], clash = myroles.renamed(out["run_notes"], renames)
        notes += clash
        count += said
    if "roles_so_far" in edits:
        out["run_notes"], said = _roles_so_far_set(out["run_notes"], _one_line(edits["roles_so_far"], "Roles so far"))
        count += said
    for key, label in TITLE_LISTS.items():
        if key not in edits:
            continue
        was = _strings(scoring.get(key))
        want = list(dict.fromkeys(
            value if value in was else _title_pattern(value, f"A word in {label}", whole=True)
            for value in (_one_line(raw, f"A word in {label}") for raw in _list(edits[key], label)) if value))
        if _ordered(was, want) != was:
            config = tomledit.edit_list(config, "scoring", key, remove=[v for v in was if v not in want],
                                        add=[v for v in want if v not in was], literal=True)
            count += len(set(was) ^ set(want))
    if "skills" in edits:
        # Skills in plain words, each a row of SKILL_POINTS, added to the rows the form has or, without them, the file's.
        base = edits["keywords"] if "keywords" in edits else [list(r) for r in scoring.get("keywords", []) if isinstance(r, list)]
        have = {str(row[0]).lower() for row in _list(base, "Skill points") if isinstance(row, list) and row}
        extra = []
        for raw in _list(edits["skills"], "Skills"):
            phrase = _one_line(raw, "A skill")
            if not phrase:
                continue
            if not re.findall(r"[^\s,\-–.()]+", phrase):
                raise ValueError(f"“{phrase}” has no words in it to match.")
            pattern = score.plain_pattern(phrase)
            if pattern.lower() not in have:  # Matched in any case, so Kubernetes and kubernetes are one skill.
                have.add(pattern.lower())
                extra.append([pattern, SKILL_POINTS])
        edits = {**edits, "keywords": [*base, *extra]}
    for key, label, labeled in (("keywords", "Skill points", False), ("flags", "Flags", True)):
        if key not in edits:
            continue
        old_rows = [list(row) for row in scoring.get(key, []) if isinstance(row, list)]
        rows = _rows(edits[key], label, labeled, old_rows)
        if rows != old_rows:
            config = _set_rows(config, key, rows)
            count += len({tuple(r) for r in rows} ^ {tuple(r) for r in old_rows}) or 1
            if key == "flags":
                config, followed = _dealbreakers_follow(config, cfg, old_rows, rows)
                notes += followed
    run = _table(cfg, "run")
    for key, label in SCORE_LIMITS.items():
        # A limit sent back as the file holds it is left alone, though the field wouldn't take it, such as 40.5.
        if key in edits and edits[key] != run.get(key):
            limit = _limit(edits[key], label)
            if limit != run.get(key):
                config = tomledit.set_value(config, "run", key, limit)
                count += 1
    if "relocate_min_score" in edits and edits["relocate_min_score"] != run.get("relocate_min_score"):
        # Left empty, it's worked out from min_score again.
        config = (tomledit.delete_value(config, "run", "relocate_min_score") if edits["relocate_min_score"] is None
                  else tomledit.set_value(config, "run", "relocate_min_score", _limit(edits["relocate_min_score"], MOVE_LIMIT)))
        count += 1
    out["config"] = config
    changed = config != texts["config"]
    new_cfg = _config(config) if changed else cfg

    # Worth knowing before saving: a new title the filters will never let through, or one an earlier role type takes.
    excludes = _strings(_with_scoring(new_cfg)["scoring"]["exclude_titles"])
    added = [p for p in excludes if p not in _strings(_with_scoring(cfg)["scoring"]["exclude_titles"])]
    blocked_titles = []
    for at, w in enumerate(wanted):
        old = _tracks(cfg)[w["index"]] if w["index"] is not None else {}
        for title in w["titles"]:
            # A new title against every word, and a title you had against the words added, such as by a group ticked.
            new = title not in _strings(old.get("titles"))
            blocked = next((p for p in (excludes if new else added) if re.search(rf"\b(?:{p})\b", title, re.I)), None)
            if not new and not blocked:
                continue
            earlier = next((e["name"] for e in wanted[:at] if (not e["needs_level"] or w["needs_level"]) and (not e["local_only"] or w["local_only"])
                            and any(re.search(p, title, re.I) for p in score.title_patterns(e))), None)
            if blocked:
                # The page shows these beside a button that takes the pattern off, rather than as a note.
                blocked_titles.append({"title": title, "pattern": blocked, "track": w["name"]})
            elif earlier:
                notes.append(f"{earlier} takes “{title}” first, since a title goes to the first role type that matches it.")
    for track, name, same in score.unknown_industries(new_cfg):
        notes.append(f"“{name}” isn't an industry under Settings › Cities and industries"
                     f"{f', which has “{same}”' if same else ''}, so {track} takes no posting for it.")
    new_run = _table(new_cfg, "run")
    keep, write = new_run.get("min_score"), new_run.get("tailor_min_score")
    if isinstance(keep, int) and isinstance(write, int) and write < keep:
        notes.append(f"Drafts go last under {write}, which is under the {keep} a board check keeps, so no draft goes "
                     "last for its score.")
    levels = _with_scoring(new_cfg)["scoring"]
    if any(w["needs_level"] for w in wanted) and not levels["level_top"] and not levels["level_mid"]:
        notes.append("A role type that needs a senior title takes nothing while there are no top-level or senior words.")
    test = _one_line(edits.get("test"), "The title to try")
    return Draft(out, count, notes, {
        "test": try_title(test, new_cfg) if test else None,
        "prospects": _prospects(cfg, new_cfg, changed),
        "blocked": blocked_titles,
        "left_out": discover.left_out_preview("title", _with_scoring(new_cfg), _with_scoring(cfg)),
    })


@view_part("roles")
def _roles_part(texts: dict[str, str], cfg: dict[str, Any]) -> dict[str, Any]:
    return {"roles": _roles_view(cfg, texts)}
