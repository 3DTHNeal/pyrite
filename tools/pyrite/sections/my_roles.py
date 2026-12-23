"""My roles: what drafts lead with for each kind of role, picked from your own record and kept in run-notes.md."""
from typing import Any

from .. import emphasis, myroles
from ..steps import Draft, drafter, view_part

# Open jobs named under each role. The count covers every one.
JOBS_NAMED = 3


def _track_names(cfg: dict[str, Any]) -> list[str]:
    found = cfg.get("track")
    return [str(track["name"]) for track in (found if isinstance(found, list) else []) if isinstance(track, dict) and track.get("name")]


def _jobs(roles: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """How many open jobs each role takes, and the newest few."""
    found: dict[str, dict[str, Any]] = {one["name"]: {"count": 0, "named": []} for one in roles}
    for job in myroles.open_jobs():
        one = myroles.role_for(job["title"], job["track"], roles)
        if one is None:
            continue
        row = found[one["name"]]
        row["count"] += 1
        if len(row["named"]) < JOBS_NAMED:
            row["named"].append(f"{job['company']}: {job['title']}")
    return found


@drafter("my_roles")
def _my_roles(texts: dict[str, Any], cfg: dict[str, Any], edits: dict[str, Any]) -> Draft:
    was = myroles.read(texts["run_notes"])
    roles = myroles.form(edits.get("roles", []), was, texts["facts"])
    tracks = {name.lower() for name in _track_names(cfg)}
    notes = [f"{one['name']} has no job title words and isn't a role type under Roles you want, so no job is one yet."
             for one in roles if not one["titles"] and one["name"].lower() not in tracks]
    before = {one["name"]: one for one in was}
    count = sum(one != before.get(one["name"]) for one in roles) + len(before.keys() - {one["name"] for one in roles})
    return Draft({**texts, "run_notes": myroles.write(texts["run_notes"], roles)}, count, notes, {"jobs": _jobs(roles)})


@view_part("my_roles")
def _my_roles_view(texts: dict[str, str], cfg: dict[str, Any]) -> dict[str, Any]:
    """The roles kept, the role types with none yet, and everything there is to pick from."""
    roles = myroles.read(texts["run_notes"])
    among = myroles.options(texts["facts"])
    said = dict(emphasis.tracks(texts["run_notes"]))
    kept = {one["name"].lower() for one in roles}
    return {"my_roles": {
        "roles": [{key: one[key] for key in ("name", "titles", "lead", "also")}
                  | {"emphasis": said.get(one["name"], ""), "gone": [ref for ref in (*one["lead"], *one["also"]) if not myroles.find(ref, among)]}
                  for one in roles],
        "tracks": [{"name": name, "emphasis": said.get(name, "")} for name in _track_names(cfg) if name.lower() not in kept],
        "track_names": _track_names(cfg),
        "options": [{key: option[key] for key in ("ref", "kind", "group", "text")} for option in among],
        "jobs": _jobs(roles),
    }}
