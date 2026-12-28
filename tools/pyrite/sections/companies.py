"""Companies to watch: [watch.*], [[manual_check]] and [workday] queries, a key at a time."""
import re
import sqlite3
import tomllib
from collections.abc import Container
from contextlib import closing
from typing import Any

from .. import demo, discover, sources, store, tomledit
from ..steps import Draft, _and, _config, _list, _one_line, drafter, view_part

MANUAL_FIELDS = ("name", "url", "why")
# What's left in search.toml when the last company to check by hand is taken off: the form of one, so adding one by
# hand later is easy.
MANUAL_EXAMPLE = ('# [[manual_check]]\n# name = "LinkedIn"\n# url = "https://www.linkedin.com/jobs/"\n'
                  '# why = "Its terms forbid automated collection, so this stays manual"\n')


def _watching(cfg: dict[str, Any]) -> dict[tuple[str, str], Any]:
    """Every watched board under [watch.*], by (kind, key), with its entry as search.toml has it."""
    watch = cfg.get("watch", {})
    found: dict[tuple[str, str], Any] = {}
    for kind in discover.BOARD_KINDS:
        table = watch.get(kind, {}) if isinstance(watch, dict) else {}
        if isinstance(table, dict):
            found.update({(kind, str(key)): spec for key, spec in table.items()})
    return found


def _board_form(kind: str, key: str, spec) -> dict[str, Any]:
    """A watched board as the section's form shows it: a Workday site is a table of name, wd and site, under its tenant, a
    Lever board on Lever's EU site a table of name and eu, and every other board its company's name."""
    if kind == "workday":
        key = sources.workday_tenant(key)
        table = spec if isinstance(spec, dict) else {"name": spec}
        name, wd, site = (table.get(part) for part in ("name", "wd", "site"))
    elif isinstance(spec, dict):
        name, wd, site = spec.get("name"), "", ""
    else:
        name, wd, site = spec, "", ""
    text = lambda value: value if isinstance(value, str) else ""
    return {"kind": kind, "key": key, "name": text(name), "wd": text(wd), "site": text(site),
            "eu": kind == "lever" and discover.lever_eu(spec)}


def _companies_eu(raw: dict[str, Any], kind: str, old) -> bool:
    """Whether the form puts a Lever board on Lever's EU site. A form that doesn't say keeps what the board had."""
    if kind != "lever":
        return False
    eu = raw.get("eu")
    if eu is None:
        return discover.lever_eu(old)
    if not isinstance(eu, bool):
        raise ValueError("Whether a Lever board is on its EU site should be true or false.")
    return eu


def _companies_lever(name: str, eu: bool) -> Any:
    """A Lever board's entry: its company's name, or a table with eu = true for a board on Lever's EU site."""
    return {"name": name, "eu": True} if eu else name


def _companies_pages(cfg: dict[str, Any]) -> Any:
    """[workday] max_pages as search.toml has it, or the number read when it isn't set."""
    workday = cfg.get("workday")
    return workday.get("max_pages", discover.DEFAULT_WORKDAY_PAGES) if isinstance(workday, dict) else discover.DEFAULT_WORKDAY_PAGES


def _companies_max_pages(config: str, cfg: dict[str, Any], raw) -> tuple[str, int]:
    """[workday] max_pages as the form has it, within discover.WORKDAY_PAGES. A number outside them already in the file
    stays while it isn't changed."""
    if raw == _companies_pages(cfg):
        return config, 0
    low, high = discover.WORKDAY_PAGES
    if not isinstance(raw, int) or isinstance(raw, bool) or not low <= raw <= high:
        raise ValueError(f"Pages per Workday search is a whole number from {low} to {high}.")
    return tomledit.set_value(config, "workday", "max_pages", raw), 1


def _manual(cfg: dict[str, Any]) -> list[Any]:
    found = cfg.get("manual_check", [])
    return found if isinstance(found, list) else []


def _manual_form(entry) -> dict[str, str]:
    table = entry if isinstance(entry, dict) else {}
    return {part: table[part] if isinstance(table.get(part), str) else "" for part in MANUAL_FIELDS}


def _queries(cfg: dict[str, Any]) -> list[Any]:
    workday = cfg.get("workday", {})
    found = workday.get("queries", []) if isinstance(workday, dict) else []
    return found if isinstance(found, list) else []


def _source_status() -> dict[str, dict[str, Any]]:
    """How each board answered at the last run, from the Sources tab's record, by source key."""
    try:
        with closing(store.connect()) as conn:
            rows = conn.execute("SELECT * FROM source_status").fetchall()
    except sqlite3.Error:
        return {}
    return {row["source_key"]: {"count": row["last_count"], "error": row["last_error"] or "", "ok_at": row["last_ok"] or row["listed_at"],
                                "run_at": row["last_run"], **discover.board_verdict(row)} for row in rows}


def _companies_view(cfg: dict[str, Any]) -> dict[str, Any]:
    """The watched boards, the companies checked by hand and the Workday searches, as the section's form reads them."""
    status = _source_status()
    cfg = demo.watching(cfg)

    def ran(kind: str, key: str) -> dict[str, Any] | None:
        """A board's last run, with what it means when its feed said there's no board there, as the Sources tab says it."""
        last = status.get(f"{kind}:{key}")
        return last and {**last, "gone": discover.gone_hint(kind, last["error"], bool(last["ok_at"])),
                         "said": discover.error_words(last["error"])}

    boards = [{**_board_form(kind, key, spec), "was": f"{kind}:{key}", "problem": discover.watch_problem(kind, key, spec),
               "status": ran(kind, key)} for (kind, key), spec in _watching(cfg).items()]
    return {
        "boards": boards,
        "manual": [{**_manual_form(entry), "at": at} for at, entry in enumerate(_manual(cfg))],
        "queries": [query for query in _queries(cfg) if isinstance(query, str)],
        "kinds": discover.BOARD_KINDS,
        "max_pages": _companies_pages(cfg),
        "pages_range": list(discover.WORKDAY_PAGES),
    }


def _workday_key(tenant: str, site: str, old: str, taken: Container[str]) -> str:
    """The key one Workday site is written under (#796). A company's first has the tenant alone and keeps it whatever its
    site becomes. Another has "tenant/Site", so with its site changed it's another board. `old` is the key it had, or ""."""
    was, another, named = old.partition("/")
    if was == tenant and (not another or named.casefold() == site.casefold()):
        return old
    return f"{tenant}/{site}" if was == tenant or tenant in taken else tenant


def _boards(config: str, cfg: dict[str, Any], raws) -> tuple[str, int, list[str], dict[tuple[str, str], Any]]:
    """[watch.*] as the form has it: each board added, changed, renamed or taken off a key at a time. Returns the new
    text, how many boards changed, what to know, and every board as search.toml will read afterwards."""
    current = _watching(cfg)
    kept: set[tuple[str, str]] = set()
    sites: set[tuple[str, str]] = set()  # Each Workday site met, by its tenant and name.
    # Each board wanted, by (kind, key): its entry, the board it was, and whether it changed.
    wanted: dict[tuple[str, str], tuple[Any, tuple[str, str] | None, bool]] = {}
    for raw in _list(raws, "Companies"):
        if not isinstance(raw, dict):
            raise ValueError("A company should be a board and a name.")
        was = raw.get("was")
        old_id: tuple[str, str] | None = None
        if was is not None:
            parts = was.split(":", 1) if isinstance(was, str) else []
            old_id = (parts[0], parts[1]) if len(parts) == 2 else None
            if old_id not in current:
                raise ValueError("A company has changed in search.toml since the page read it. Reload and try again.")
            if old_id in kept:
                raise ValueError(f"{old_id[1]} is listed twice.")
            kept.add(old_id)
        kind = raw.get("kind")
        if not isinstance(kind, str) or kind not in discover.BOARD_KINDS:
            raise ValueError(discover.board_problem(str(kind), ""))
        form: dict[str, Any] = {"kind": kind, "key": _one_line(raw.get("key"), "A board"), "name": _one_line(raw.get("name"), "A company's name"),
                "wd": _one_line(raw.get("wd"), "A Workday server") if kind == "workday" else "",
                "site": _one_line(raw.get("site"), "A Workday site") if kind == "workday" else "",
                "eu": _companies_eu(raw, kind, current.get(old_id) if old_id else None)}
        if old_id is None and not any(form[part] for part in ("key", "name", "wd", "site")):
            continue  # A row just added and not yet typed in.
        ident = (kind, form["key"])
        if kind == "workday":
            twice = (form["key"], form["site"].casefold())
            if twice in sites:
                raise ValueError(f"{form['key']}/{form['site']} is listed twice under Workday.")
            sites.add(twice)
            # One taken off in the same save still has its key, or its jobs would be the new site's.
            ident = (kind, _workday_key(form["key"], form["site"], old_id[1] if old_id and old_id[0] == kind else "",
                                        {key for of, key in (*current, *wanted) if of == kind}))
        if ident in wanted:
            raise ValueError(f"{form['key']} is listed twice under {discover.BOARD_KINDS[kind]}.")
        if old_id == ident and _board_form(kind, ident[1], current[ident]) == form:
            wanted[ident] = (current[ident], old_id, False)
            continue
        problem = discover.board_problem(kind, form["key"], form["wd"], form["site"])
        if problem:
            raise ValueError(problem)
        if not form["name"]:
            raise ValueError(f"Name the company whose {discover.BOARD_KINDS[kind]} board is {form['key']}.")
        old = current.get(old_id) if old_id else None
        spec: Any = form["name"]
        if kind == "workday":
            # Anything else its table holds stays as it was.
            spec = {**(old if isinstance(old, dict) else {}), "name": form["name"], "wd": form["wd"], "site": form["site"]}
        elif kind == "lever":
            spec = _companies_lever(form["name"], form["eu"])
        wanted[ident] = (spec, old_id, True)

    gone = [ident for ident in current if ident not in kept]
    moved = [old_id for ident, (_, old_id, _) in wanted.items() if old_id is not None and old_id != ident]
    for kind, key in gone + moved:
        config = tomledit.delete_value(config, ("watch", kind), key)
    count = len(gone)
    for (kind, key), (spec, _, changed) in wanted.items():
        if changed:
            config = tomledit.set_value(config, ("watch", kind), key, spec)
            count += 1
    expected = {ident: spec for ident, (spec, _, _) in wanted.items()}
    notes = []
    if gone:
        names = [_board_form(kind, key, current[(kind, key)])["name"] or key for kind, key in gone]
        notes.append(f"Pyrite stops reading {_and(names)}'s board{'s' if len(gone) > 1 else ''} from the next run. "
                     "Jobs it already found there stay where they are.")
    return config, count, notes, expected


def _manual_entries(text: str, count: int) -> list[dict[str, str]]:
    """Each [[manual_check]] in search.toml as written: its header line, its keys, the comment and blank lines after
    its keys (`tail`), and those just above its header (`lead`, the one before's tail), which are about it."""
    headers = [item for item in tomledit.scan(text) if isinstance(item, tomledit.Header)]
    entries: list[dict[str, str]] = []
    for at, header in enumerate(headers):
        if header.name[:1] != ("manual_check",):
            continue
        if header.name != ("manual_check",) or not header.array:
            raise ValueError("search.toml has a table inside [[manual_check]], which this section can't change. "
                             "Change it in the file.")
        stop = headers[at + 1].start if at + 1 < len(headers) else len(text)
        lines = text[header.end:stop].splitlines(keepends=True)
        keep = len(lines)
        while keep and (not lines[keep - 1].strip() or lines[keep - 1].lstrip().startswith("#")):
            keep -= 1
        entries.append({"header": text[header.start:header.end], "body": "".join(lines[:keep]),
                        "tail": "".join(lines[keep:]), "lead": entries[-1]["tail"] if entries else ""})
    if len(entries) != count:
        raise ValueError("search.toml's companies to check by hand aren't each written under a [[manual_check]] line, so "
                         "this section can't change them. Change them in the file.")
    return entries


def _manual_body(body: str, old: dict[str, Any], new: dict[str, Any]) -> str:
    """One [[manual_check]]'s keys with the form's changes made a key at a time, read as a file of its own, so its
    comments and any key the form doesn't show stay as they were."""
    for part in MANUAL_FIELDS:
        if new.get(part) == old.get(part):
            continue
        body = (tomledit.set_value(body, (), part, new[part]) if part in new else tomledit.delete_value(body, (), part))
    return body


def _manual_new(entry: dict[str, Any], eol: str) -> str:
    return f"[[manual_check]]{eol}" + "".join(f"{tomledit.key_text(part)} = {tomledit.dump(value)}{eol}"
                                              for part, value in entry.items())


def _manual_replaced(text: str, start: int, end: int, block: str, expected: list[Any]) -> str | None:
    """The text with text[start:end] replaced by `block`, if it then reads as before with [[manual_check]] as
    `expected`, or None."""
    new = text[:start] + block + text[end:]
    try:
        before, after = tomllib.loads(text), tomllib.loads(new)
    except tomllib.TOMLDecodeError:
        return None
    got = after.pop("manual_check", None)
    before.pop("manual_check", None)
    return new if got == expected and before == after else None


def _manual_in_place_of_example(text: str, block: str, expected: list[Any]) -> str | None:
    """The text with the commented-out [[manual_check]] left when the last one was taken off turned into `block`, so a
    list emptied and filled again stays where it was. None if there's no such example."""
    lines = text.splitlines(keepends=True)
    for at, line in enumerate(lines):
        if not re.fullmatch(r"\s*#\s*\[\[\s*manual_check\s*\]\]\s*", line):
            continue
        stop = at + 1
        while stop < len(lines) and re.match(r"\s*#\s*[A-Za-z0-9_-]+\s*=", lines[stop]):
            stop += 1
        start = len("".join(lines[:at]))
        found = _manual_replaced(text, start, start + len("".join(lines[at:stop])), block, expected)
        if found is not None:
            return found
    return None


def _manual_write(config: str, old: list[Any], wanted: list[tuple[int | None, dict[str, Any]]]) -> str:
    """search.toml with [[manual_check]] as `wanted`, each (where it was in the list, or None for a new one, and its
    table). An entry that's unchanged and still next to the one before it is written back exactly as it was, a changed
    one is changed a key at a time, a new one goes after the last, and one taken off goes with its own lines: its keys
    and the comments just above it."""
    expected = [entry for _, entry in wanted]
    eol = "\r\n" if "\r\n" in config else "\n"
    if not wanted:
        return tomledit.replace_table(config, "manual_check", MANUAL_EXAMPLE)
    if not old:
        block = eol.join(_manual_new(entry, eol) for entry in expected)
        placed = _manual_in_place_of_example(config, block, expected)
        return placed if placed is not None else tomledit.replace_table(config, "manual_check", block, expected)
    entries = _manual_entries(config, len(old))
    pieces: list[str] = []
    previous: int | None = None
    for at, (index, entry) in enumerate(wanted):
        if index is None:
            if pieces and not pieces[-1].endswith("\n"):
                pieces[-1] += eol
            pieces.append(eol + _manual_new(entry, eol))
            continue
        written = entries[index]
        lead = written["lead"]
        if at == 0:
            lead = lead.lstrip("\r\n")
        elif previous is None or index != previous + 1:
            lead = lead if lead.startswith(("\n", "\r\n")) else eol + lead
        pieces.append(lead + written["header"] + _manual_body(written["body"], old[index], entry))
        previous = index
    if pieces[0].startswith(("\n", "\r\n")):  # Every entry before a new first one was taken off.
        pieces[0] = pieces[0].lstrip("\r\n")
    return tomledit.replace_table(config, "manual_check", "".join(pieces), expected)


def _manual_checks(config: str, cfg: dict[str, Any], raws) -> tuple[str, int]:
    """[[manual_check]] as the form has it, changed an entry at a time, so comments between entries stay with them.
    A new one goes after the last."""
    old = _manual(cfg)
    kept: list[tuple[int, dict[str, Any]]] = []
    added: list[tuple[None, dict[str, Any]]] = []
    seen: set[int] = set()
    for raw in _list(raws, "Companies to check by hand"):
        if not isinstance(raw, dict):
            raise ValueError("A company to check by hand should be a name, a link and why.")
        fields = {part: _one_line(raw.get(part), f"A company's {part}") for part in MANUAL_FIELDS}
        at = raw.get("at")
        if at is None and not any(fields.values()):
            continue
        if at is not None:
            if not isinstance(at, int) or isinstance(at, bool) or not 0 <= at < len(old) or at in seen:
                raise ValueError("The companies to check by hand have changed in search.toml since the page read them. "
                                 "Reload and try again.")
            seen.add(at)
            if _manual_form(old[at]) == fields:
                kept.append((at, old[at]))
                continue
        if not fields["name"]:
            raise ValueError("Every company to check by hand needs a name.")
        url = fields["url"]
        if url and not re.match(r"https?://", url, re.I):
            # Another scheme, such as mailto: or javascript:, but not a host and its port.
            if re.match(r"[a-z][a-z0-9+.-]*:(?!\d)", url, re.I):
                raise ValueError(f"“{url}” isn't a web address. It should start with https://.")
            fields["url"] = "https://" + url
        entry = dict(old[at]) if at is not None and isinstance(old[at], dict) else {}
        for part, value in fields.items():
            if value:
                entry[part] = value
            else:
                entry.pop(part, None)
        if at is None:
            added.append((None, entry))
        else:
            kept.append((at, entry))
    wanted: list[tuple[int | None, dict[str, Any]]] = [*kept, *added]
    new = [entry for _, entry in wanted]
    if new == old:
        return config, 0
    changed = len(added) + (len(old) - len(kept)) + sum(entry != old[at] for at, entry in kept)
    changed += [at for at, _ in kept] != sorted(at for at, _ in kept)
    return _manual_write(config, old, wanted), max(changed, 1)


@drafter("companies")
def _companies(texts: dict[str, Any], cfg: dict[str, Any], edits: dict[str, Any]) -> Draft:
    """The boards Pyrite reads each morning, the companies you check by hand, and what it searches Workday sites for
    and how many pages of each search it reads.
    A pasted careers page address is read as the board it names, for the page to offer to add."""
    out = dict(texts)
    config = texts["config"]
    notes: list[str] = []
    count = 0
    cfg = demo.watching(cfg)
    watched = _watching(cfg)
    if "boards" in edits:
        config, changed, said, watched = _boards(config, cfg, edits["boards"])
        count += changed
        notes += said
    if "manual" in edits:
        config, changed = _manual_checks(config, cfg, edits["manual"])
        count += changed
    queries = [query for query in _queries(cfg) if isinstance(query, str)]
    if "queries" in edits:
        old = _queries(cfg)
        if not all(isinstance(query, str) for query in old):
            raise ValueError("[workday] queries in search.toml isn't a list of text, so change it in the file itself.")
        queries = list(dict.fromkeys(query for query in (_one_line(raw, "A Workday search")
                                                         for raw in _list(edits["queries"], "Workday searches", str)) if query))
        remove, add = [query for query in old if query not in queries], [query for query in queries if query not in old]
        if remove or add:
            config = tomledit.edit_list(config, "workday", "queries", remove=remove, add=add, literal=True)
            count += len(remove) + len(add)
    if "max_pages" in edits:
        before = _companies_pages(cfg)
        config, changed = _companies_max_pages(config, cfg, edits["max_pages"])
        count += changed
        if changed and (not isinstance(before, int) or edits["max_pages"] > before):
            sites = sum(kind == "workday" for kind, _ in watched)
            notes.append(f"Each page is a request to every watched Workday site, for every Workday search: with "
                         f"{sites} site{'' if sites == 1 else 's'} and {len(queries)} search{'' if len(queries) == 1 else 'es'}, "
                         f"up to {sites * len(queries) * edits['max_pages']} requests each run, before the postings "
                         "themselves are read. A site that's asked too often may stop answering for a while.")
    # tomledit changes a key it finds and passes over one it doesn't, such as a company written as a table of its own.
    if store.IS_EXAMPLE and watched != _watching(cfg):
        # The demo's boards aren't in its search.toml, and the demo saves nothing, so they're shown as they are.
        raise ValueError("This is the demo, so the fictional candidate's profile can't be changed.")
    if not store.IS_EXAMPLE and _watching(_config(config)) != watched:
        raise ValueError("search.toml writes [watch] in a way this section can't change a key at a time, such as a "
                         "company as a table of its own, so nothing was changed. Change it in the file itself.")
    if config != texts["config"] and any(kind == "workday" for kind, _ in watched) and not queries:
        notes.append("Workday sites are searched for each of the Workday searches, so with none, Pyrite finds "
                     "only their jobs in your area and your preferred cities.")
    out["config"] = config
    preview: dict[str, Any] = {"watched": len(watched)}
    paste = edits.get("paste")
    if isinstance(paste, str) and paste.strip():
        text = _one_line(paste.strip(), "The address")
        try:
            preview["pasted"] = {"ok": True, **discover.board_from_url(text)}
        except ValueError as err:
            preview["pasted"] = {"ok": False, "error": str(err), "url": text}
    return Draft(out, count, notes, preview)


@view_part("companies")
def _companies_part(texts: dict[str, str], cfg: dict[str, Any]) -> dict[str, Any]:
    return {"companies": _companies_view(cfg)}
