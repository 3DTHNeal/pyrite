"""How Pyrite runs, for the dashboard's Settings tab: which Claude model judges and writes and how hard it thinks,
where replies are read from, how much the morning run does, what the dashboard reminds you of, and the pay that a job
elsewhere is compared with.

Each setting is one key in search.toml, named in SECTIONS with what it may hold. The page draws its forms from that
list, and a save sets those keys and nothing else, so the rest of the file keeps its layout and comments and no key
outside the list can be reached from the browser. The dashboard has no login, so nothing here may let drafts say more:
[guard], the filters and the allowed hosts aren't in the list, and a save that would loosen a check is refused rather
than sent for a code. What a posting must match to rank higher is a separate matter, handled in settings.py.
"""
import hashlib
import json
import sqlite3
import threading
import time
import tomllib
from contextlib import closing
from typing import Any

from . import (
    claude_code,
    confirm,
    deadline,
    discover,
    doctor,
    inbox,
    localtax,
    mail,
    outlook,
    profile,
    relocate,
    sends,
    settings,
    signals,
    store,
    taxes,
    tomledit,
    util,
)
from .secondcopy import SETTING as SECOND_FOLDER

CLAUDE_DEFAULT = "Claude Code's default"
# Claude Code is asked whether it's signed in at most this often, since asking starts it.
CLAUDE_CHECK_SECONDS = 60

_status_lock = threading.Lock()
_claude_seen: tuple[float, dict[str, Any]] | None = None


def _field(where: str, kind: str, label: str, hint: str = "", **more: Any) -> dict[str, Any]:
    """One setting: `where` is its table and key in search.toml, as "run.tailor_per_day".

    `kind` is "model", "choice", "number" or "switch". `default` is what Pyrite uses while the key isn't in the file,
    and `unset` says that in words. A number with `required` can't be left empty on the page: the run's size and the
    reminders are yours to choose, and store.RUN_DEFAULTS only stands in for a line that's missing from the file.
    """
    table, key = where.rsplit(".", 1)
    return {"id": where, "table": table, "key": key, "kind": kind, "label": label, "hint": hint, **more}


def _of_run(key: str, label: str, hint: str = "", **more: Any) -> dict[str, Any]:
    """One of [run]'s numbers that a missing line has a stand-in for."""
    return _field(f"run.{key}", "number", label, hint, required=True, default=store.RUN_DEFAULTS[key], unset=str(store.RUN_DEFAULTS[key]), **more)


def _model(where: str, label: str, hint: str, default: str) -> dict[str, Any]:
    return _field(where, "model", label, hint, default=default, unset=default)


PLAN = "signed in to your own Claude plan"
SECTIONS: tuple[dict[str, Any], ...] = (
    {"id": "claude", "label": "Claude", "status": "claude",
     "intro": "Pyrite judges and writes through Claude Code on this computer, " + PLAN + ".",
     "panels": (
         {"title": "Model and effort",
          "hint": "For judging postings, tailoring, Refresh resume and Interview prep. A larger model or more effort "
                  "writes better drafts and uses more of your plan.",
          "fields": (
              _field("claude.model", "model", "Model", "A name or alias Claude Code knows, such as opus or sonnet.",
                     unset=CLAUDE_DEFAULT),
              _field("claude.effort", "choice", "Effort", "How hard it thinks before it answers.",
                     choices=[[effort, effort] for effort in store.EFFORTS], unset=CLAUDE_DEFAULT),
          )},
         {"title": "Models for the smaller jobs",
          "hint": "These copy or look things up, so a smaller model does them well for less.",
          "fields": (
              _model("inbox.model", "Reading mail", "Used when replies are read through Gmail.", mail.DEFAULT_MODEL),
              _model("market.model", "Industry outlooks", "Researches an outlook when you ask for one.", outlook.DEFAULT_MODEL),
              _model("skills.model", "Skill ages", "Used when Look up how long a skill has existed is on, under Daily run.", outlook.DEFAULT_MODEL),
              _model("culture.model", "Employer research", "Researches how an employer works when you ask, from a job's panel.", outlook.DEFAULT_MODEL),
              _model("relocation.model", "Local tax research", "Looks up the local taxes where you live, from Settings › Relocation.",
                     outlook.DEFAULT_MODEL),
              _model("work_search.model", "Work search rules", "Looks up your state's unemployment work search rule, from the Work search tab.",
                     outlook.DEFAULT_MODEL),
          )},
     ),
     "notes": ("Each Claude button says what its run sends before it starts. Help's page docs/privacy.md lists it all: "
               "what every Claude run sends to Anthropic, and what each other feature sends where.",
               "A scheduled run that finds Claude signed out opens the sign-in page by itself, once. When Pyrite itself needs "
               "a look, under Settings › Dashboard › Notifications, turns that off.")},
    {"id": "mail", "label": "Mail", "status": "mail",
     "intro": "Pyrite reads the sender, subject and date of recent mail to spot replies to your applications, "
              "and keeps the start of a match's text for 30 days. It never sends, moves or deletes anything.",
     "panels": (
         {"title": "Reading replies", "hint": "",
          "fields": (
              _field("inbox.source", "choice", "Read mail through",
                     "IMAP uses no AI and needs an app password in a file on this computer. The Gmail connector needs "
                     "Gmail connected in Claude, keeps no password on disk, warns about job scams, and costs one short "
                     "Claude run each time.",
                     choices=[["imap", "IMAP, with an app password"], ["gmail", "The Gmail connector in Claude Code"]],
                     default="imap"),
              _field("inbox.lookback_days", "number", "Days of mail to read", "Only mail since you applied can match.",
                     default=inbox.DEFAULT_LOOKBACK_DAYS, unset=str(inbox.DEFAULT_LOOKBACK_DAYS), min=1, max=90),
          )},
     ),
     "notes": ("Employers whose mail comes from another domain are listed under [inbox.domains] in profile/search.toml. "
               "docs/mail.md covers setting up either way of reading.",)},
    {"id": "run", "label": "Daily run", "status": None,
     "intro": "When the board check and the daily run start, and how much the run does.",
     "panels": (
         {"title": "Each morning", "hint": "",
          "fields": (
              _of_run("triage_per_day", "Postings judged", "The most Claude reads and judges in one run.", min=0, max=200),
              _of_run("tailor_per_day", "Resumes written", "The most it tailors in one run.", min=0, max=50),
              _field("freshness.near_points", "number", "Points for a job in your area",
                     "Added to Priority. The run also judges the best of these early, up to half its postings. 0 turns both off.",
                     default=signals.NEAR_POINTS, unset=str(signals.NEAR_POINTS), min=0, max=100),
              _field("run.fix_attempts", "number", "Tries at a draft",
                     "Failed fact checks before the run stops retrying a draft, until you ask for it again.",
                     default=store.DEFAULT_FIX_ATTEMPTS, unset=str(store.DEFAULT_FIX_ATTEMPTS), min=1, max=20),
              _field("run.cover_letters", "switch", "Write a cover letter with each resume", default=True),
              _field("skills.research", "switch", "Look up how long a skill has existed",
                     "When a posting asks years of a skill Pyrite doesn't know the age of, Claude looks it up on the web, "
                     "keeping only a dated answer with a source.", default=False),
          )},
         {"title": "Limits on Claude calls",
          "hint": "Off unless you set them. A run stops between calls, never halfway through checking a draft, and its "
                  "field report says it stopped and what waits for the next run. They hold the daily run, Run Claude now "
                  "and Tailor these now, scheduled or not. Refresh resume and the other one-job buttons ask you each time, "
                  "so these don't hold them.",
          "fields": (
              _field("run.max_calls", "number", "Stop a run after this many Claude calls",
                     "In one run. 0 is no limit.", default=0, unset="Off: no limit", min=0, max=2000),
              _field("run.max_calls_week", "number", "Skip runs once the last 7 days made this many",
                     "Every Claude call Pyrite started counts, as Settings › Claude's usage does. A run that reaches it "
                     "stops there, and the next is skipped until older calls fall out of the 7 days. 0 is no limit.",
                     default=0, unset="Off: no limit", min=0, max=20000),
          )},
     )},
    {"id": "dashboard", "label": "Dashboard", "status": None,
     "intro": "What the to-do list reminds you of, whether single letters are keys, and whether Pyrite looks for a "
              "newer copy of itself and installs it.",
     "panels": (
         {"title": "Reminders", "hint": "",
          "fields": (
              _of_run("follow_up_days", "Follow up after", "Days after applying.", min=1, max=90),
              _of_run("quiet_days", "Probably ghosted after", "Days after applying with nothing heard.", min=1, max=365),
              _field("run.ghost_after_down_days", "number", "Ghosted once the posting is down",
                     "Days a sent job's posting has been taken down, with nothing heard, before it counts as ghosted. "
                     "0 turns it off.", default=discover.DEFAULT_GHOST_AFTER_DOWN_DAYS,
                     unset=str(discover.DEFAULT_GHOST_AFTER_DOWN_DAYS), min=0, max=365),
              _field("run.decide_days", "number", "Closing soon within",
                     "Days before a deadline. The job goes on the to-do list, the run does it first, and a draft ready to send goes first.",
                     default=deadline.DECIDE_DAYS, unset=str(deadline.DECIDE_DAYS), min=1, max=60),
              _field("dashboard.reach_out", "switch", "Remind me to reach out after applying",
                     "One to-do item, a day to three after you apply, to write to the hiring manager.", default=True),
          )},
         {"title": "Notifications", "hint": "For when the dashboard is closed. Each says how many, never which "
                                             "employer, so nothing about your search shows on a lock screen.",
          "fields": (
              _field("dashboard.notify_run", "switch", "When a run finishes or fails",
                     "After the daily run, how many drafts are ready to send and how many are blocked. After any run "
                     "that failed or stopped, that it did.", default=False),
              _field("dashboard.notify_mail", "switch", "When mail looks like a reply or a scam",
                     "After each mail check that finds one.", default=False),
              _field("dashboard.notify_closing", "switch", "When a job closes within two days",
                     "Jobs you've shortlisted, drafted or are fixing, once a day after the board check.", default=False),
              _field("dashboard.notify_health", "switch", "When Pyrite itself needs a look",
                     "When a scheduled run is overdue or failed, Claude calls keep failing, no job board can be read, "
                     "or the disk is nearly full. Once when it starts and once when it's fixed. It names only the part "
                     "of Pyrite, so it's on unless you turn it off. When a scheduled run finds Claude signed out, it also "
                     "opens the sign-in page, once.", default=True),
          )},
         {"title": "Keys", "hint": "",
          "fields": (
              _field("dashboard.letter_keys", "switch", "Single-letter keys",
                     "J and K to move through a list, T and P to tailor or pass in a job's panel, / to search and ? for "
                     "the list of keys. A screen reader uses letters to move around the page, and one passed through "
                     "by mistake can pass a job, so turn these off if you use one. Ctrl+K, the arrow keys and Esc stay.",
                     default=True),
          )},
         {"title": "Updates", "hint": "",
          "fields": (
              _field("dashboard.check_updates", "switch", "Ask GitHub for a newer Pyrite",
                     "Once an hour. Off, GitHub is never asked: update with git pull instead.", default=True),
              _field("dashboard.auto_update", "switch", "Install updates automatically",
                     "When GitHub has one, the dashboard updates and restarts itself, once no run is going. Off, "
                     "Update available waits for you to click it. Only while Pyrite asks GitHub.", default=False),
          )},
         {"title": "Experiments", "hint": "Things being tried out, off until you turn them on. One may change or go.",
          "fields": (
              _field("dashboard.sized_map", "switch", "Map sized by jobs",
                     "Adds Sized by jobs to the map on Prospects: the country stretched so that a place is as large as the "
                     "jobs there in an industry you pick, with your prospects on it.", default=False),
          )},
     ),
     "notes": ("The port, and the extra names the dashboard answers to, can only be changed under [dashboard] in "
               "profile/search.toml.",)},
    {"id": "work_search", "label": "Work search", "status": None,
     "intro": "Most states pay unemployment benefits only to people who look for work each week and keep a record of it. "
              "The Work search tab keeps that record and counts each week against your state's rule.",
     "panels": (
         {"title": "Unemployment benefits", "hint": "",
          "fields": (
              _field("work_search.claiming", "switch", "I'm claiming unemployment benefits",
                     "Shows the Work search tab, its count in the rail and a to-do item when a week runs short. Off, "
                     "they're hidden and nothing you logged is deleted.", default=True),
          )},
     ),
     "notes": ("docs/work-search.md covers the record, the rule and what counts by itself.",)},
    {"id": "relocation", "label": "Relocation", "status": None,
     "intro": "What a job somewhere else would pay after taxes and local prices, against what you earn now where you "
              "live. It shows on the panel of any job outside your area that names its place.",
     "panels": (
         {"title": "Your pay now", "hint": "Base pay only, here and there. A bonus or equity isn't counted on either side.",
          "fields": (
              _field("relocation.current_pay", "number", "Current or last pay", "A year's base pay, before tax, in dollars.",
                     min=0, max=10_000_000),
              _field("relocation.filing", "choice", "Filing status",
                     "Married counts your pay as the household's only wages.",
                     choices=[list(choice) for choice in relocate.FILING_CHOICES], default="single"),
          )},
         {"title": "Housing", "hint": "",
          "fields": (
              _field("relocation.housing", "choice", "Where you live now",
                     "Which view of prices comes first: renting at market if you rent, all prices if you own.",
                     choices=[list(choice) for choice in relocate.HOUSING_CHOICES], default="rent"),
              _field("relocation.housing_share", "number", "Share of spending on housing",
                     "A percent, for the renting-at-market view.", default=relocate.DEFAULT_HOUSING_SHARE,
                     unset=str(relocate.DEFAULT_HOUSING_SHARE), min=5, max=80),
          )},
     ),
     "notes": ("Home is the metro area, or else the state, under Where you'll work on the Profile tab. Pyrite downloads "
               "the price levels from the Bureau of Economic Analysis the first time it compares, and keeps them in "
               "the workspace.",)},
)
FIELDS: dict[str, dict[str, Any]] = {field["id"]: field for section in SECTIONS for panel in section["panels"] for field in panel["fields"]}
# Named on the Profile tab, under Workspace and backup, so it's in no section here. secondcopy.save() checks it first.
FIELDS[SECOND_FOLDER] = _field(SECOND_FOLDER, "folder", "Second folder")
# As is how the applications folder is tidied, which is set beside what a tidy would do.
FIELDS["tidy.by_itself"] = _field("tidy.by_itself", "switch", "Tidy after each check", default=None)  # None until you say (tidy.settings).


# How a switch that isn't true or false is read: as off, but for these two, which only `false` turns off, and these two,
# which are on for anything but 0 or nothing.
ONLY_FALSE = ("dashboard.notify_health", "dashboard.letter_keys")
ANY_VALUE = ("run.cover_letters", "dashboard.reach_out")


def read_as(field: dict[str, Any], value: Any) -> bool:
    """Whether a switch is on for a value in the file, which may not be true or false."""
    if isinstance(value, bool):
        return value
    return field["id"] in ONLY_FALSE or (field["id"] in ANY_VALUE and bool(value))


# The numbers whose readers take anything under 0 for 0, which is off, or not set.
NEVER_UNDER_0 = ("run.max_calls", "run.max_calls_week", "freshness.near_points", "relocation.current_pay")


def warning(field: dict[str, Any], value: Any) -> str:
    """What a setting's value needs to be, when it isn't that and Pyrite goes on all the same, or "". It finishes "… is 7,
    which needs to be ", for store.config_warnings."""
    kind = field["kind"]
    if kind == "switch" and not isinstance(value, bool):
        return f"true or false, written without quotes. Until then it counts as {'on' if read_as(field, value) else 'off'}."
    if kind == "number":
        low, high = field["min"], field["max"]
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            meanwhile = "it counts as 0" if field["id"] in NEVER_UNDER_0 and store._is_number(value) and value < 0 else "Pyrite uses it as written"
            return f"a whole number from {low} to {high}, written without quotes." + (
                "" if store._unusable(field["table"], field["key"], value) else f" Until then {meanwhile}.")
    if kind == "choice" and value not in (values := [choice for choice, _label in field["choices"]]):
        return f"one of {', '.join(values)}. Until then Pyrite uses {field.get('default', CLAUDE_DEFAULT)}."
    if kind == "model" and not (isinstance(value, str) and store.MODEL_NAME.fullmatch(value)):
        return "a model's name, such as \"sonnet\" or \"claude-sonnet-5-5\". Until then each run that uses it fails."
    return ""


def _held(cfg: dict[str, Any], field: dict[str, Any]) -> Any:
    """What the file holds for a setting, or None if the key isn't there."""
    table = cfg.get(field["table"])
    return table.get(field["key"]) if isinstance(table, dict) else None


def _in_use(cfg: dict[str, Any], field: dict[str, Any]) -> Any:
    held = _held(cfg, field)
    return field.get("default") if held is None else held


def _version(cfg: dict[str, Any]) -> str:
    held = {name: _held(cfg, field) for name, field in FIELDS.items()}
    return util.version(held)


def view() -> dict[str, Any]:
    """The sections as the page draws them, each setting with what the file holds now."""
    cfg = tomllib.loads(settings._read())

    def shown(field: dict[str, Any]) -> dict[str, Any]:
        # A switch or a list to pick from always shows a value, so it shows the default while the key is unset.
        value = _held(cfg, field) if field["kind"] in ("model", "number") or "default" not in field else _in_use(cfg, field)
        if field["kind"] == "switch" and value is not None:
            value = read_as(field, value)  # "false" in quotes shows as Pyrite reads it, not as a ticked box.
        return {**{k: v for k, v in field.items() if k not in ("table", "key")}, "value": value}

    service = sends.goes_to(store.ROOT)

    def named(text: str) -> str:
        """The Claude section's words, for Claude Code pointed at another service, which it then names as each Claude button does."""
        return text if service == sends.ANTHROPIC else text.replace(PLAN, f"which sends to {service}").replace(sends.ANTHROPIC, service)

    return {"version": _version(cfg), "editable": not store.IS_EXAMPLE,
            "sections": [{**section, "intro": named(section["intro"]), "notes": [named(note) for note in section.get("notes", ())],
                          "panels": [{**panel, "fields": [shown(field) for field in panel["fields"]]} for panel in section["panels"]]}
                         for section in SECTIONS]}


def _clean(field: dict[str, Any], raw: Any) -> Any:
    """What the page sent for one setting, as the value to write, or None to take the key out. Raises ValueError,
    naming the setting, for anything it can't hold."""
    label, kind = field["label"], field["kind"]
    empty = raw is None or raw == ""
    if kind == "switch":
        if not isinstance(raw, bool):
            raise ValueError(f"{label} is either on or off.")
        return raw
    if kind == "number":
        if empty:
            if field.get("required"):
                raise ValueError(f"{label} needs a number.")
            return None
        low, high = field["min"], field["max"]
        if isinstance(raw, bool) or not isinstance(raw, int) or not low <= raw <= high:
            raise ValueError(f"{label} must be a whole number from {low} to {high}.")
        return raw
    if kind == "choice":
        if empty and "default" not in field:
            return None
        if raw not in [value for value, _label in field["choices"]]:
            raise ValueError(f"{label}: that isn't one of the choices.")
        return raw
    if empty:
        return None
    if kind == "folder":
        if not isinstance(raw, str):
            raise ValueError(f"{label} needs a folder's path.")
        return raw
    if not isinstance(raw, str) or not store.MODEL_NAME.fullmatch(raw.strip()):
        raise ValueError(f"{label}: that isn't a model's name. Use one such as sonnet or claude-sonnet-5-5.")
    return raw.strip()


def _check_models(cleaned: dict[str, Any], current: dict[str, Any]) -> None:
    """Refuse a model Claude Code doesn't know, naming the setting, before it's saved. A typo would otherwise be found
    only when every run of the next morning failed on it. Only a name that changes is asked about."""
    for name, value in cleaned.items():
        field = FIELDS[name]
        if field["kind"] != "model" or value is None or value == _in_use(current, field):
            continue
        with closing(store.connect()) as conn:
            problem = claude_code.model_problem(value, conn)
        if problem:
            raise ValueError(f"{field['label']}: {problem} Check its spelling, or use an alias such as opus or sonnet. "
                             "Nothing was saved.")


def save(body: dict[str, Any], where: str = "on the Settings tab") -> dict[str, Any]:
    """Set the settings named in `values`, each by its id, and leave every other line of search.toml as it was. `where`
    is where the save was made, for History."""
    if store.IS_EXAMPLE:
        raise ValueError("This is the demo, so settings can't be saved. Point PYRITE_HOME at your own workspace to change them.")
    values = body.get("values")
    if not isinstance(values, dict) or not values:
        raise ValueError("Nothing to save.")
    cleaned = {}
    for name, raw in values.items():
        field = FIELDS.get(name)
        if field is None:
            raise ValueError(f"{name} isn't a setting this tab can change.")
        cleaned[name] = _clean(field, raw)
    # Before the lock, since asking takes a few seconds. The version check below still catches a change meanwhile.
    _check_models(cleaned, tomllib.loads(settings._read()))
    with settings._lock:
        text = settings._read()
        current = tomllib.loads(text)
        if body.get("version") != _version(current):
            raise settings.Conflict("These settings changed after you opened them, so nothing was saved. Reload the page to see the latest.")
        updated = text
        for name, value in cleaned.items():
            field = FIELDS[name]
            if value is None:
                updated = tomledit.delete_value(updated, field["table"], field["key"])
            elif value != _in_use(current, field):
                updated = tomledit.set_value(updated, field["table"], field["key"], value)
        if updated == text:
            return view()
        # Nothing in SECTIONS loosens the fact check or names a host. This holds that to be true of what's written.
        if confirm.file_only("config", text, updated) or confirm.loosening("config", text, updated):
            raise ValueError("That would loosen a check on what drafts may say, which this tab never does. Nothing was saved.")
        problems = store.config_problems(tomllib.loads(updated))
        if problems:
            raise ValueError(f"{problems[0]} Nothing was saved.")
        profile.keep({"config": text}, f"Changed {where}")
        settings._write(store.CONFIG_PATH, updated)
    return view()


# The local taxes you pay at home, which Settings › Relocation edits as lists rather than single values.
LOCAL_KEYS = ("home_local_taxes", "own_local_taxes")
MAX_OWN_TAXES = 20


def _local_version(cfg: dict[str, Any]) -> str:
    raw = cfg.get("relocation") if isinstance(cfg.get("relocation"), dict) else {}
    held = {key: (raw or {}).get(key) for key in LOCAL_KEYS}
    return hashlib.sha256(json.dumps(held, sort_keys=True, default=str).encode()).hexdigest()[:16]


def local_taxes_view() -> dict[str, Any]:
    """Your local taxes at home, Pyrite's table to pick from, and the last lookup with Claude, for Settings › Relocation."""
    cfg = tomllib.loads(settings._read())
    return {**relocate.local_view(cfg), "version": _local_version(cfg), "editable": not store.IS_EXAMPLE,
            "research": localtax.status()}


def _own_entries(raw: Any) -> list[dict[str, Any]]:
    """Your own local taxes as the page sent them, as they'll be written, or ValueError naming the one that's wrong."""
    if not isinstance(raw, list) or len(raw) > MAX_OWN_TAXES:
        raise ValueError(f"Your own local taxes need to be a list of at most {MAX_OWN_TAXES}.")
    entries = []
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("Each of your own local taxes needs a name and a rate.")
        entry: dict[str, Any] = {"name": " ".join(str(item.get("name") or "").split())}
        for key in ("rate", "over", "over_married"):
            value = item.get(key)
            if value not in (None, ""):
                entry[key] = value
        if "over_married" in entry and entry["over_married"] == entry.get("over", 0):
            del entry["over_married"]  # The same as single's, which is what it is when left out.
        entry["base"] = item.get("base") or "wages"
        try:
            taxes.own_local_tax(entry)
        except ValueError as err:
            raise ValueError(f"Your own local tax {err}.") from err
        entries.append(entry)
    return entries


def save_local_taxes(body: dict[str, Any]) -> dict[str, Any]:
    """Set home_local_taxes (null takes it out, so the home state's statewide one counts again) and own_local_taxes
    under [relocation], and leave every other line of search.toml as it was."""
    if store.IS_EXAMPLE:
        raise ValueError("This is the demo, so local taxes can't be saved. Point PYRITE_HOME at your own workspace to set yours.")
    named = body.get("home_local_taxes")
    if named is not None and (not isinstance(named, list) or any(key not in taxes.LOCAL for key in named)):
        raise ValueError("That names a local tax Pyrite doesn't know.")
    named = list(dict.fromkeys(named)) if named is not None else None
    own = _own_entries(body.get("own_local_taxes") or [])
    with settings._lock:
        text = settings._read()
        current = tomllib.loads(text)
        if body.get("version") != _local_version(current):
            raise settings.Conflict("Your local taxes changed after you opened them, so nothing was saved. Reload Settings to see the latest.")
        updated = (tomledit.delete_value(text, "relocation", "home_local_taxes") if named is None
                   else tomledit.set_value(text, "relocation", "home_local_taxes", named))
        updated = (tomledit.set_value(updated, "relocation", "own_local_taxes", own) if own
                   else tomledit.delete_value(updated, "relocation", "own_local_taxes"))
        if updated == text:
            return local_taxes_view()
        if confirm.file_only("config", text, updated) or confirm.loosening("config", text, updated):
            raise ValueError("That would loosen a check on what drafts may say, which this tab never does. Nothing was saved.")
        problems = store.config_problems(tomllib.loads(updated))
        if problems:
            raise ValueError(f"{problems[0]} Nothing was saved.")
        profile.keep({"config": text}, "Changed local taxes on the Settings tab")
        settings._write(store.CONFIG_PATH, updated)
    return local_taxes_view()


def research_local_taxes(body: dict[str, Any]) -> dict[str, Any]:
    """Start a lookup of the local taxes where you live, with Claude, in the background."""
    localtax.start(str(body.get("place") or ""))
    return local_taxes_view()


def claude_status(fresh: bool = False) -> dict[str, Any]:
    """Whether Claude Code is here and signed in, as {"ok", "what", "fix"}. The answer is kept for a minute unless
    `fresh` asks again, since asking takes a second or two."""
    global _claude_seen
    with _status_lock:
        if fresh or _claude_seen is None or time.monotonic() - _claude_seen[0] > CLAUDE_CHECK_SECONDS:
            _claude_seen = (time.monotonic(), doctor.claude_check())
        return _claude_seen[1]


def status(cfg: dict[str, Any], fresh: bool = False) -> dict[str, Any]:
    """Whether Claude Code is signed in and the mail reader is working, for the top of their sections, each as
    {"ok", "what", "fix"}. Claude Code's answer is kept for a minute unless `fresh` asks again."""
    source = str((cfg.get("inbox") or {}).get("source", "imap"))
    from . import signin  # Here, since it reaches the runs, and they reach most of the package.

    claude = claude_status(fresh)
    try:
        with closing(store.connect()) as conn:
            sign_in = signin.view(conn, cfg)
    except (sqlite3.Error, store.Unusable):  # What's asked here doesn't rest on the database.
        sign_in = None
    if sign_in and sign_in["out"]:  # Which Claude Code itself may not say: it goes on showing one that's refused as good.
        claude = {"ok": False, "what": "Claude is signed out", "fix": f"Or run this in a terminal: {sign_in['command']}"}
    return {"claude": {**claude, "sign_in": sign_in}, "mail": {**doctor.mail_check(cfg), "last_ok": doctor.last_mail_check(source)[0]}}
