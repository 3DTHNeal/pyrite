"""My roles: what drafts lead with for each kind of role, picked from your own record or in your own words, kept in
run-notes.md."""
from typing import Any

from .. import myroles, runnotes
from ..steps import Draft, _one_line, drafter, view_part
from .roles import _set_emphasis

# Open jobs named under each role. The count covers every one.
JOBS_NAMED = 3


def _track_names(cfg: dict[str, Any]) -> list[str]:
    found = cfg.get("track")
    return [str(track["name"]) for track in (found if isinstance(found, list) else []) if isinstance(track, dict) and track.get("name")]


def _jobs(roles: list[dict[str, Any]], cfg: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """How many open jobs each role takes, and the newest few. A role type with nothing picked yet has its own."""
    kept = {one["name"].lower() for one in roles}
    every = [*roles, *(myroles.role(name, [], [], []) for name in _track_names(cfg) if name.lower() not in kept)]
    found: dict[str, dict[str, Any]] = {one["name"]: {"count": 0, "named": []} for one in every}
    for job in myroles.open_jobs():
        one = myroles.role_for(job["title"], job["track"], every, cfg)
        if one is None:
            continue
        row = found[one["name"]]
        row["count"] += 1
        if len(row["named"]) < JOBS_NAMED:
            row["named"].append(f"{job['company']}: {job['title']}")
    return found


def _leads(run_notes: str, cfg: dict[str, Any]) -> dict[str, tuple[str, str]]:
    """Each role type's line under Emphasis by track, what its drafts lead with in your own words: the name it's under
    there, which a draft is matched to in any case, and what it says."""
    said = dict(runnotes.emphasis_tracks(run_notes))
    return {name: next(((each, said[each]) for each in sorted(said, key=lambda each: each != name) if each.lower() == name.lower()), (name, ""))
            for name in _track_names(cfg)}


def _set_leads(run_notes: str, cfg: dict[str, Any], raws: Any) -> tuple[str, int]:
    """run-notes.md with the lines the form changed, and how many those are."""
    was = _leads(run_notes, cfg)
    if not isinstance(raws, dict) or not raws.keys() <= was.keys():
        raise ValueError("search.toml's role types have changed since the page read it. Reload and try again.")
    now = {name: _one_line(raw, f"What {name} drafts lead with") for name, raw in raws.items() if raw != was[name][1]}
    starred = next((name for name, said in now.items() if "*" in name and said), None)
    if starred:
        raise ValueError(f"“{starred}” has a * in it, which run-notes.md would read as formatting. Rename it under Roles you want first.")
    return _set_emphasis(run_notes, [(was[name][0], was[name][0], said) for name, said in now.items()], [])


@drafter("my_roles")
def _my_roles(texts: dict[str, Any], cfg: dict[str, Any], edits: dict[str, Any]) -> Draft:
    said = 0
    if "leads" in edits:
        run_notes, said = _set_leads(texts["run_notes"], cfg, edits["leads"])
        texts = {**texts, "run_notes": run_notes}
    was = myroles.read(texts["run_notes"])
    if "roles" not in edits:
        return Draft(dict(texts), said, [], {"jobs": _jobs(was, cfg)})
    tracks = {name.lower() for name in _track_names(cfg)}
    roles = myroles.form(edits["roles"], was, texts["facts"], tracks)
    notes = [f"{one['name']} has no job title words and isn't a role type under Roles you want, so no job is one yet."
             for one in roles if not one["titles"] and one["name"].lower() not in tracks]
    before, now = {one["name"]: one for one in was}, {one["name"] for one in roles}
    gone = before.keys() - now
    # A role renamed is one change, not one added and one taken off.
    moved = {raw["was"] for raw in edits["roles"] if raw.get("was") in gone and str(raw.get("name") or "").strip() in now}
    count = sum(one != before.get(one["name"]) for one in roles) + len(gone) - len(moved)
    return Draft({**texts, "run_notes": myroles.write(texts["run_notes"], roles)}, count + said, notes, {"jobs": _jobs(roles, cfg)})


@view_part("my_roles")
def _my_roles_view(texts: dict[str, str], cfg: dict[str, Any]) -> dict[str, Any]:
    """The roles kept, with each pick as the record names it now, the role types with none yet, and everything there is to
    pick from."""
    roles = myroles.read(texts["run_notes"])
    among = myroles.options(texts["facts"])
    leads = _leads(texts["run_notes"], cfg)
    said = dict(runnotes.emphasis_tracks(texts["run_notes"]))  # For a role of your own, whose line only shows.
    kept = {one["name"].lower() for one in roles}
    shown = []
    for one in roles:
        lead = myroles.current(one["lead"], among)
        also = myroles.current(one["also"], among, but=lead)
        shown.append({"name": one["name"], "titles": one["titles"], "lead": lead, "also": also, "emphasis": said.get(one["name"], ""),
                      "gone": [ref for ref in (*lead, *also) if not myroles.find(ref, among)]})
    return {"my_roles": {
        "roles": shown,
        "tracks": [{"name": name} for name in leads if name.lower() not in kept],
        "track_names": list(leads),
        "leads": {name: text for name, (_, text) in leads.items()},
        "options": [{key: option[key] for key in ("ref", "kind", "group", "text")} for option in among],
        "jobs": _jobs(roles, cfg),
    }}
