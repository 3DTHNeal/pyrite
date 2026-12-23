"""Making a new workspace, for `pyrite init` and for the dashboard's first-run setup."""
import contextlib
import json
import os
import re
import shutil
import subprocess
import tomllib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from . import score, store, tomledit

# The dashboard runs under pythonw, with no console of its own, so a console program it starts would open a window
# of its own unless told not to.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# A real folder rather than <folder>, which a shell reads as redirection when it's copied as it is.
INIT_EXAMPLE = 'pyrite init ../my-job-search --name "Your Name"'
# How a message offers it: `init` refuses the placeholder, so a hint copied as it stands would fail without this.
INIT_YOURS = f"`{INIT_EXAMPLE}`, with your own name in the quotes,"
# Copied from the example by `pyrite init`, and changed on the way. Each line is checked to be in the example's
# search.toml, so a change there that would leave one behind fails the tests rather than a new user's setup.
INIT_EXAMPLE_NAME = 'name = "Alex Rivera"'
INIT_EXAMPLE_HOSTS = "allowed_hosts = ['workstation', 'workstation.example-tailnet.ts.net']"
# The top of search.toml, which in the example says it's the example's and in a new workspace would say so wrongly.
INIT_EXAMPLE_HEADER = (
    ("# What Pyrite looks for. This is the fictional candidate's search: yours lives in",
     "# What Pyrite looks for. This began as a copy of the fictional candidate's search, so make"),
    ("# your own workspace. Run `pyrite discover --fresh` after changing filters so previously",
     "# it yours: `pyrite doctor` lists what's left. Run `pyrite discover --fresh` after changing filters so previously"),
)
# The master resume and letter carry the name too, as the `# Name` line the assay reads and the letter's signature.
INIT_NAMED_FILES = ("resume.md", "cover-letter.md")
# Its applications are the fictional candidate's, so a new workspace starts with none. Its AI usage review is the
# fictional candidate's too, and sealed, so it would count as a source: a new workspace gathers and reviews its own.
INIT_SKIP = ("seed.toml", "ai-usage")
# Made with a new workspace and deleted once its required Profile sections are all set. While it's there, changes
# need no code, since there's nothing of the person's yet to loosen. See setting_up().
SETTING_UP = "data/setting-up.json"
# Made when setup ends, with when, so the Profile tab says setup is done even when the page that would have seen it end
# wasn't open, as when the last sections were finished in the files (#374). Said for SETUP_DONE_DAYS at most.
SETUP_DONE = "data/setup-done.json"
SETUP_DONE_DAYS = 14

# `pyrite init --blank` writes these profile files, with headings and comments on what goes where and nothing of the
# fictional candidate's. Their `# Your Name` lines get the name. search.toml is made from the example's, below.
BLANK = Path(__file__).parent / "blank"
BLANK_NAME = "Your Name"
# Settings in the example's search.toml that describe the fictional candidate, emptied in a blank one. The rest are
# how Pyrite works, such as how much a run does each morning, and are kept as they are.
# `places` isn't in the example, so it's added: plain place names are what someone starting out wants to write.
BLANK_EMPTIED = (
    ("location", "local"), ("location", "local_exact"), ("location", "places"), ("promote", "cities"), ("scoring", "keywords"),
    ("guard", "forbidden"), ("guard", "unsupported"), ("guard", "ordinary_words"), ("guard", "expected_on_resume"),
    ("workday", "queries"), ("dashboard", "allowed_hosts"),
    ("dealbreakers", "places"), ("dealbreakers", "companies"), ("dealbreakers", "words"),
)
BLANK_DROPPED = (("market", "state"), ("market", "metro"))
# Settings a blank search.toml starts with a value of its own for. The example leaves out the titles one engineering
# search doesn't want, among them designers, analysts, nurses and recruiters, which would drop someone else's own
# profession. A blank one starts with the few that hold for nearly any search, and Roles you want adds the rest.
BLANK_SET = (
    ("scoring", "exclude_titles", ["interns?", "internship", "co-?op", r"apprentice\w*"]),
)
# The least a blank search.toml keeps a posting at, and writes a draft at. The example's limits count on points for
# skills, which a blank one has none of yet: a title and place that match score no more than 50 between them, so its 55
# for a draft could never be reached, and its 40 dropped a remote posting with exactly the title asked for.
BLANK_MIN_SCORE = score.TITLE_POINTS
# Tables whose every key is the example's: whose mail comes from where, and the companies it watches.
BLANK_CLEARED = ("inbox.domains", "watch.greenhouse", "watch.lever", "watch.ashby", "watch.workday")
# Lists of tables, each replaced by a comment showing the form of one.
BLANK_TABLES = {
    "promote.industry": "# [[promote.industry]]\n# name = \"Healthcare\"\n# terms = ['\\bhealth ?care\\b', '\\bhospitals?\\b']\n",
    "track": "# [[track]]\n# name = \"Data engineering\"\n# titles = [\"data engineer\", \"analytics engineer\"]\n"
             "# needs_level = true\n",
}
# Lines in the example that would describe the fictional candidate, and what a blank search.toml says instead: mostly
# comments, and the settings whose own comment has to change with them. None leaves the line out. Each is checked to
# be in the example, as INIT_EXAMPLE_HEADER is.
BLANK_COMMENTS = (
    ("min_score = 40       # below this a posting isn't stored at all",
     f"min_score = {BLANK_MIN_SCORE}       # below this a posting isn't stored at all"),
    ("tailor_min_score = 55",
     f"tailor_min_score = {BLANK_MIN_SCORE}  # below this the daily run writes no draft, unless you pick the job yourself\n"
     f"# With no points for skills yet, a posting scores {score.TITLE_POINTS} for a title that matches a role type, up to "
     f"{max(score.LEVEL_POINTS.values())} more for a\n"
     f"# senior word and up to {max(score.PLACE_POINTS.values())} for its place. Both limits start at {BLANK_MIN_SCORE}, "
     "so every match is kept and can be drafted.\n"
     f"# Once keywords under [scoring] has points for your skills, which add up to {score.KEYWORD_CAP}, raise them."),
    ("current_pay = 150000    # a year's base pay now, before tax",
     "# current_pay = 150000  # a year's base pay now, before tax. Moving for it asks for yours until it's set"),
    ("# What Pyrite looks for. This is the fictional candidate's search: yours lives in",
     "# What Pyrite looks for. The settings that describe you start empty: fill them in, and `pyrite doctor`"),
    ("# your own workspace. Run `pyrite discover --fresh` after changing filters so previously",
     "# lists what's left. Run `pyrite discover --fresh` after changing filters so previously"),
    ('# "Madison, WI". Either can be left out. The official numbers cover the United States only, so',
     '# "Springfield, IL". Either can be left out. The official numbers cover the United States only, so'),
    ("# dropped: to accept a city at all, add it under [location] too. These towns already pass",
     "# dropped: to accept a city at all, add it under [location] too."),
    ('# as "local", because [location] accepts anywhere in Wisconsin.', None),
    ("# Either or both will do. Madison is tied to Wisconsin here, so Madison, Alabama isn't local.",
     "# Either or both will do."),
    ('home = "Madison, WI"', '# home = "Springfield, IL"'),
    ("radius_miles = 25", "# radius_miles = 25"),
    # The fictional candidate's work search numbers are made up, and a real state's would be wrong anywhere else.
    ("# here are only for the fictional candidate: look up your own state's on the tab, or with `pyrite worksearch rules`,",
     "# here start unset: look up your own state's on the tab, or with `pyrite worksearch rules`,"),
    ("per_week = 4                  # activities each week",
     "# per_week = 3                # activities each week"),
    ("employer_contacts = 0         # how many of those must be contacts with employers, if your state says",
     "# employer_contacts = 0       # how many of those must be contacts with employers, if your state says"),
    ('# state = "Wisconsin"         # read from home under [location] when left out',
     '# state = "Illinois"          # read from home under [location] when left out'),
)

# What `pyrite init --git` keeps out of the workspace's repository. pyrite.db isn't among it: it can't be regenerated,
# so the repository is its backup.
GITIGNORE = """\
# Written by `pyrite init --git`. This workspace is private, so keep its repository private too.

# data/pyrite.db is kept on purpose: it's everything Pyrite tracks, and it can't be regenerated.
# These are SQLite's working files beside it, which hold changes in progress.
data/*.db-wal
data/*.db-shm
data/*.db-journal
# Copies of it the Profile tab's Workspace and backup section makes. The repository keeps its history already.
data/backups/
# How the last copy to your second backup folder went, which is this computer's own.
data/second-backup.json
# The code the dashboard is waiting for, which lasts 2 minutes.
data/confirm-code.json
# The browser profile `pyrite autofill` uses, which holds your sign-ins to Workday sites.
data/browser/
# Official employment numbers from the BLS, downloaded again whenever they're missing.
data/market/*.csv
data/market/qcew/
*.tmp
# The copy a save keeps of the file from before it, such as resume.previous.md and search.previous.toml.
*.previous.*
# Word's lock files, left beside a document while it's open.
~$*

# The built .docx, .pdf and .txt files are kept. Pyrite checks them against the draft that passed and the copy that
# was sent, and a rebuild, on another computer or with another version of Word, never comes out byte for byte the same.
"""


class Refused(ValueError):
    """Nothing was made, and the message says why, in a terminal's words. `page` says it for Setup's form, which has no
    commands or flags, and `workspace` is the folder when it's one already, which the form offers to use (#306)."""

    def __init__(self, message: str, page: str = "", workspace: Path | None = None):
        super().__init__(message)
        self.page = page or message
        self.workspace = workspace


def _named(text: str, old: str, name: str) -> str:
    """Only whole lines that are the name, so the rest of a file stays as it was."""
    return re.sub(rf"^(# )?{re.escape(old)}$", lambda m: f"{m.group(1) or ''}{name}", text, flags=re.M)


def _setting(cfg: dict[str, Any], table: str) -> dict[str, Any]:
    for part in table.split("."):
        cfg = cfg.get(part, {}) if isinstance(cfg, dict) else {}
    return cfg if isinstance(cfg, dict) else {}


def blank_config(text: str, name: str) -> str:
    """The example's search.toml with every setting that describes the fictional candidate emptied or started afresh,
    and the name set. Most changes go through tomledit, which proves each changed nothing else and keeps every comment
    explaining a setting, so a blank search.toml stays in step with the example's as that changes. The few settings
    whose comment changes too are whole lines in BLANK_COMMENTS, each checked to be in the example."""
    for table, block in BLANK_TABLES.items():
        text = tomledit.replace_table(text, table, block)
    for table, key in BLANK_EMPTIED:
        text = tomledit.set_value(text, table, key, [])
    for table, key in BLANK_DROPPED:
        text = tomledit.delete_value(text, table, key)
    for table, key, value in BLANK_SET:
        text = tomledit.set_value(text, table, key, value, literal=True)
    for table in BLANK_CLEARED:
        for key in list(_setting(tomllib.loads(text), table)):
            text = tomledit.delete_value(text, table, key)
    text = tomledit.set_value(text, "candidate", "name", name)
    lines = text.split("\n")
    for old, new in BLANK_COMMENTS:
        at = lines.index(old)
        if new is None:
            del lines[at]
        else:
            lines[at] = new
    return "\n".join(lines)


def setting_up(root: Path | None = None) -> bool:
    """Whether the workspace is new and still being set up, so a change to it needs no code from this computer: there's
    nothing of yours in it yet for a change to loosen. Only a workspace this file made starts that way, and it ends for
    good once every required Profile section is set, so an existing workspace is never treated as new."""
    return (root or store.ROOT).joinpath(SETTING_UP).is_file() and not store.IS_EXAMPLE


def remote_only_said(root: Path | None = None) -> bool:
    """Whether setup was told you want remote roles only. That changes no setting, since remote alone is how a new
    workspace starts, so it's kept with setup's own marker and goes with it (#680)."""
    try:
        said = json.loads((root or store.ROOT).joinpath(SETTING_UP).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(said, dict) and said.get("remote_only") is True


def say_remote_only(root: Path | None = None) -> None:
    """Keep that answer, so setup doesn't ask again. Refused once setup is over, when nothing asks."""
    if not setting_up(root):
        raise ValueError("Setup is done here, so there's nothing to answer. Change it under Where you'll work.")
    marker = (root or store.ROOT).joinpath(SETTING_UP)
    try:
        said = json.loads(marker.read_text(encoding="utf-8"))
    except ValueError:
        said = {}
    marker.write_text(json.dumps({**(said if isinstance(said, dict) else {}), "remote_only": True}) + "\n", encoding="utf-8")


def where_said(cfg: dict[str, Any], root: Path | None = None) -> bool:
    """Whether search.toml, or an answer given in setup, says where you'll work. Taking remote roles is only an answer
    once you've said that's all you want: a blank workspace starts that way, and every onsite job in your own town was
    dropped without a word (#680). A workspace whose setup is done isn't asked."""
    loc = cfg.get("location")
    loc = loc if isinstance(loc, dict) else {}
    reach = loc.get("radius_miles")
    miles = str(loc.get("home") or "").strip() and isinstance(reach, int | float) and not isinstance(reach, bool)
    if loc.get("places") or loc.get("local") or loc.get("local_exact") or miles or loc.get("accept_relocation"):
        return True
    return bool(loc.get("accept_remote", True)) and (not setting_up(root) or remote_only_said(root))


def finish_setup(root: Path | None = None) -> None:
    """Setup is done: from now on, a change that loosens a check needs a code."""
    root = root or store.ROOT
    with contextlib.suppress(OSError):  # Only for saying so. Setup ends whether or not this is written.
        root.joinpath(SETUP_DONE).write_text(json.dumps({"at": store.now()}) + "\n", encoding="utf-8")
    root.joinpath(SETTING_UP).unlink(missing_ok=True)


def setup_finished_at(root: Path | None = None) -> str | None:
    """When setup ended here, in the last SETUP_DONE_DAYS, or None: never, longer ago, or in the demo."""
    if store.IS_EXAMPLE:
        return None
    try:
        at = str(json.loads((root or store.ROOT).joinpath(SETUP_DONE).read_text(encoding="utf-8"))["at"])
        when = datetime.fromisoformat(at)
    except (OSError, ValueError, TypeError, KeyError):
        return None
    when = when if when.tzinfo else when.replace(tzinfo=UTC)
    return at if datetime.now(UTC) - when <= timedelta(days=SETUP_DONE_DAYS) else None


def _start_setup(folder: Path) -> None:
    marker = folder / SETTING_UP
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(json.dumps({"started": store.now()}) + "\n", encoding="utf-8")


def _make_blank(profile: Path, name: str) -> None:
    config = blank_config((store.EXAMPLE_ROOT / "profile" / "search.toml").read_text(encoding="utf-8"), name)
    profile.mkdir(parents=True)
    for source in sorted(BLANK.iterdir()):
        if source.is_file():
            text = source.read_text(encoding="utf-8")
            (profile / source.name).write_text(_named(text, BLANK_NAME, name) if source.name in INIT_NAMED_FILES else text,
                                               encoding="utf-8")
    (profile / "search.toml").write_text(config, encoding="utf-8")


def _copy_example(profile: Path, name: str) -> None:
    shutil.copytree(store.EXAMPLE_ROOT / "profile", profile, ignore=shutil.ignore_patterns(*INIT_SKIP, "*.previous.*"))
    config = profile / "search.toml"
    text = config.read_text(encoding="utf-8")
    text = text.replace(INIT_EXAMPLE_NAME, f"name = {json.dumps(name, ensure_ascii=False)}", 1)
    # The dashboard has no login, so it answers to no names but localhost until you add one.
    text = text.replace(INIT_EXAMPLE_HOSTS, "allowed_hosts = []", 1)
    for old, new in INIT_EXAMPLE_HEADER:
        text = text.replace(old, new, 1)
    config.write_text(text, encoding="utf-8")
    # Only the name, so the rest of each file stays the example's for `pyrite doctor` to point out.
    example_name = INIT_EXAMPLE_NAME.split('"')[1]
    for file in INIT_NAMED_FILES:
        path = profile / file
        path.write_text(_named(path.read_text(encoding="utf-8"), example_name, name), encoding="utf-8")


def _not_claiming(config: Path) -> None:
    """A new workspace starts with Work search off (#553): plenty of people search while employed, and a tab counting
    them against a weekly quota assumes otherwise. Settings, Work search turns it on. A workspace made before this has
    no such line, and keeps it on (worksearch.on)."""
    text = config.read_text(encoding="utf-8")
    config.write_text(tomledit.set_value(text, "work_search", "claiming", False), encoding="utf-8")


def _git(folder: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, timeout=60, creationflags=NO_WINDOW)


def set_up_git(folder: Path) -> list[str]:
    """Make the workspace a git repository of its own, with a .gitignore. It never adds a remote or pushes, since
    everything in it is private. Returns what to tell the person."""
    told = []
    outer = _git(folder, "rev-parse", "--show-toplevel")
    inside = Path(outer.stdout.strip()).resolve() if outer.returncode == 0 and outer.stdout.strip() else None
    if inside == folder:
        told.append(f"{folder} is a git repository already, so it was left as it is.")
    else:
        made = _git(folder, "init", "--quiet")
        if made.returncode:
            return [f"git couldn't make {folder} a repository: {(made.stderr or made.stdout).strip()}"]
        told.append("Made it a git repository of its own. It has no remote, and Pyrite never adds one or pushes.")
        if inside:
            told.append(f"It's inside the repository at {inside}, which must never commit it. If that one is ever shared "
                        "or public, move the workspace out of it.")
    ignore = folder / ".gitignore"
    if ignore.exists():
        told.append(f"{ignore} was there already, so it was left alone. Pyrite's suggestion leaves out SQLite's -wal and -shm "
                    "files, the *.previous.* backups, data/browser/ and Word's ~$ lock files.")
    else:
        ignore.write_text(GITIGNORE, encoding="utf-8")
        told.append("Wrote a .gitignore that leaves out what shouldn't be kept, such as SQLite's working files, the "
                    "backups a save makes and the browser profile autofill signs in with.")
    told.append("data/pyrite.db goes in the repository on purpose. It's everything Pyrite tracks and it can't be "
                "regenerated, so the repository is its backup. Commit when nothing is running, with no board check, Claude run "
                "or dashboard save under way, so the copy is whole. Then:\n"
                f'  git -C "{folder}" add -A\n'
                f'  git -C "{folder}" commit -m "Back up my job search"\n'
                "To keep a copy off this computer too, push it to a private repository you make yourself. Never make it public.")
    return told


def _pointing(folder: Path) -> tuple[str, str]:
    """Whether Pyrite is pointed at the folder already, and what to say about it: "in use" when PYRITE_HOME or
    .pyrite-home names it, "elsewhere" when either names another, and "free" when .pyrite-home can be written. Paths are
    compared as Pyrite resolves them, so the same folder written another way still counts as named."""
    pointer = store.HOME_POINTER
    current = store.home_from_env()
    if current:
        if store._resolve(current, Path.cwd()) == folder:
            return "in use", "PYRITE_HOME already names it, so Pyrite uses it from now on."
        return "elsewhere", (f"PYRITE_HOME is set to {current}, which wins over .pyrite-home. Set it to {folder} to use "
                             "this workspace.")
    named = store.pointer_target()
    if named == folder:
        return "in use", f"{pointer} already names it, so Pyrite uses it from now on."
    if named is not None:
        return "elsewhere", f"{pointer} already names {named}, so it was left alone. Put {folder} in it to use this one."
    if pointer.exists() and pointer.read_bytes().strip():
        # Only comments, perhaps someone's own notes, which aren't written over.
        return "elsewhere", f"{pointer} names no workspace but isn't empty, so it was left alone. Put {folder} in it to use this one."
    return "free", ""


def _point_at(folder: Path, told: list[str]) -> list[str]:
    """Point Pyrite at the folder in .pyrite-home where nothing else names a workspace, saying what was done."""
    pointer = store.HOME_POINTER
    state, how = _pointing(folder)
    if state != "free":
        return [*told, how]
    try:
        pointer.write_text(f"{folder}\n", encoding="utf-8")
        return [*told, f"Pointed Pyrite at it in {pointer}."]
    except OSError as err:
        return [*told, f"Couldn't write {pointer} ({err.strerror or err}). To use this workspace, put its path in that "
                       "file yourself, or set PYRITE_HOME to it."]


def _updates(config: Path, check: bool) -> None:
    """Your answer to whether Pyrite asks GitHub for a newer version, written down, so nothing asks again (#566)."""
    text = config.read_text(encoding="utf-8")
    config.write_text(tomledit.set_value(text, "dashboard", "check_updates", check), encoding="utf-8")


def updates_said(config: Path) -> str:
    """What a new workspace's check for a newer Pyrite does, said once when it's made (#566)."""
    from . import doctor, update

    try:
        cfg = tomllib.loads(config.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        cfg = {}
    said = doctor.update_check_said(cfg, update.source_name())
    return f"{said['what']}. {said['fix']}"


def create(folder_text: str, name: str, blank: bool = False, git: bool = False, use: bool = False,
           check_updates: bool | None = None) -> list[str]:
    """Make a workspace from the example's profile, or blank profile files with `blank`, and point this copy of Pyrite
    at it. With `git`, make it a git repository too, which also works on the workspace already in use. Returns what to
    tell the person, a line at a time. Raises Refused, having made nothing, for a placeholder or a folder that won't do.

    `check_updates` is your answer to whether the dashboard asks GitHub once an hour for a newer Pyrite, written into
    the new workspace's settings when given. Either way, what it does is said once."""
    from .doctor import PLACEHOLDER_NAMES

    # Placeholders copied from the docs as they are. Angle brackets can't be in a Windows folder name either.
    if any(mark in folder_text for mark in "<>"):
        raise Refused(f"{folder_text} is a placeholder. Put the folder you want in its place, such as `{INIT_EXAMPLE}` with your own name in the quotes.",
                      page=f"{folder_text} is a placeholder. Put the folder you want in its place. Nothing was made.")
    name = name.strip()
    if name.strip("<>[]").lower() in PLACEHOLDER_NAMES or any(mark in name for mark in "<>[]"):
        raise Refused(f'"{name}" is a placeholder. Use your own name, in quotes, such as --name "Sam Doe". Nothing was made.',
                      page=f"{name} is a placeholder. Use your own name. Nothing was made.")
    folder = Path(folder_text).expanduser().resolve()
    code_root = store.CODE_ROOT
    if folder == code_root or code_root in folder.parents:
        beside = Path("..") / folder.name if folder != code_root else Path("..") / "my-job-search"
        raise Refused(f"{folder} is inside this repository. Make your workspace outside it, so nothing personal can be "
                      f"committed here.\nTo put it beside this repository instead: pyrite init {beside} "
                      f"--name {json.dumps(name or 'Your Name', ensure_ascii=False)}" + ("" if name else ", with your own name in the quotes"),
                      page=f"{folder} is inside Pyrite's code folder, whose files can be public. Make your workspace outside it, "
                           f"such as {(code_root / beside).resolve()}. Nothing was made.")
    if git and not shutil.which("git"):
        raise Refused("--git needs git, which isn't installed or isn't on PATH. Install it, or leave out --git. Nothing was made.",
                      page="A private git repository needs git, which isn't installed or isn't on PATH. Install it, or untick that. "
                           "Nothing was made.")
    if folder.exists() and not folder.is_dir():
        raise Refused(f"{folder} is a file, not a folder. Name a folder for your workspace, such as `{INIT_EXAMPLE}` with your own name in the quotes. "
                      "Nothing was made.", page=f"{folder} is a file, not a folder. Name a folder for your workspace. Nothing was made.")
    if use and not (folder / "profile").exists():
        raise Refused(f"{folder} isn't a workspace, since it has no profile/ folder, so nothing was changed. To make one there, "
                      f'leave out --use: `pyrite init "{folder}" --name "Your Name"` with your own name in the quotes.',
                      page=f"{folder} isn't a workspace, since it has no profile folder, so nothing was changed.")
    if (folder / "profile").exists():
        if folder == store.ROOT:
            # Asking again for what's already true isn't an error, so a setup script can run this twice.
            if git:
                return [f"{folder} is already the workspace in use, so its files were left as they are.",
                        *set_up_git(folder)]
            return [f"{folder} is already the workspace in use, so nothing was changed. `pyrite doctor` lists what's left."]
        said = f"{folder} already has a profile/ folder, so nothing was changed."
        if not (folder / "profile" / "search.toml").is_file():
            said += " It has no profile/search.toml, which Pyrite needs: copy example/profile/search.toml there."
        state, how = _pointing(folder)
        if use and (folder / "profile" / "search.toml").is_file() and state == "free":
            return _point_at(folder, []) + (set_up_git(folder) if git else []) + ["`pyrite doctor` lists what's left."]
        if state != "free":
            raise Refused(f"{said} {how}")
        if (folder / "profile" / "search.toml").is_file():
            raise Refused(f'{said} To use it, `pyrite init "{folder}" --use` puts its path in {store.HOME_POINTER}.',
                          page=f"{folder} already holds a workspace, so nothing was made. Use it as it is, or name another folder.",
                          workspace=folder)
        raise Refused(f"{said} Then `pyrite init \"{folder}\" --use` puts its path in {store.HOME_POINTER}.", page=said)
    if not name:
        # Without it the workspace would carry the fictional candidate's name, which every draft is checked for.
        raise Refused(f"Give your name as it goes on your documents, such as `{INIT_EXAMPLE}` with yours in the quotes. "
                      "Nothing was made.")
    profile = folder / "profile"
    made = not folder.exists()
    try:
        if blank:
            _make_blank(profile, name)
        else:
            _copy_example(profile, name)
        _not_claiming(profile / "search.toml")
        if check_updates is not None:
            _updates(profile / "search.toml", check_updates)
        (folder / "applications").mkdir(exist_ok=True)
        _start_setup(folder)
    except OSError as err:
        # Half a profile would stop the next try with "already has a profile/ folder", so what this made goes again.
        shutil.rmtree(profile, ignore_errors=True)
        with contextlib.suppress(OSError):  # Under a file there's no such folder to look in, which isn't "missing".
            (folder / SETTING_UP).unlink()
        if made:
            shutil.rmtree(folder, ignore_errors=True)
        raise Refused(f"Couldn't make a workspace at {folder}: {err.strerror or err}. Name a folder you can write to, such "
                      f"as `{INIT_EXAMPLE}` with your own name in the quotes. Nothing was made.",
                      page=f"Couldn't make a workspace at {folder}: {err.strerror or err}. Name a folder you can write to. "
                           "Nothing was made.") from None
    if made and os.name != "nt":
        # Whatever the umask: the database, its backups and the kept sign-ins go in here. Windows has no such modes.
        # Only a folder this made: one you named that was there already is yours to set, and `pyrite doctor` notes
        # it if others can open it. So is one that won't change.
        with contextlib.suppress(OSError):
            folder.chmod(0o700)
    told = [f"Made a workspace at {folder}, with blank profile files to fill in." if blank
            else f"Made a workspace at {folder}, from the fictional example's profile."]

    told = _point_at(folder, told)
    if git:
        told += set_up_git(folder)
    told.append(updates_said(profile / "search.toml"))
    told.append("\nNext: " + ("fill in the files in its profile/, starting with facts.md, whose comments say what goes where."
                              if blank else "make the files in its profile/ yours, starting with facts.md and resume.md.")
                + " `pyrite doctor` lists what's left. `pyrite open` walks through the same setup a section at a time, "
                  "on the dashboard's Profile tab.\nKeep the workspace private."
                + ("" if git else f' A private git repository of its own is a good home for it: `pyrite init "{folder}" --git` '
                                  "makes it one, once it's the workspace in use."))
    return told
