"""A one-time code that shows a person at this computer agreed to loosen the fact check.

The dashboard has no login, so a request can't show who sent it. Tightening a check is always safe and needs nothing.
A change that lets drafts say more (approving a term, unblocking a confidential name or an unsupported claim, trusting
another source, confirming a draft's line as honest) needs a six-digit code that Pyrite sends to this computer's notifications, naming the change, or on
Linux, where a notification's text can be listed by any account, a notification that gives the command that shows it. The
server decides what counts as loosening by comparing the files before and after, so the page can't talk its way out of
it, and a code works once, for that exact change, for two minutes.

It isn't a password: anyone who can see this screen can read the code. What it stops is a change made from somewhere
else, or by something driving the browser, without the person at this computer seeing it named.
"""
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import threading
import time
import tomllib
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
from typing import Any

from . import confirmed, factsdoc, notify, store, workspace

LIFETIME_SECONDS = 120
TRIES = 5
# Codes asked for in a window. Each one is a notification, so this also stops them being used to flood the screen.
REQUESTS_PER_WINDOW = 10
WINDOW_SECONDS = 600
# Settings that can only be changed in the file, whatever code comes with the change.
FILE_ONLY = (("dashboard", "allowed_hosts"),)

_lock = threading.Lock()
_salt = secrets.token_bytes(16)
_pending: dict[str, Any] | None = None
_asked: list[float] = []


class CodeNeeded(Exception):  # Not an error: the page answers it with a code.
    """The change loosens a check. A code has been sent, and `payload` tells the page what to ask for."""

    def __init__(self, payload: dict[str, Any]):
        super().__init__("This change needs a code from this computer.")
        self.payload = payload


class CodeError(ValueError):
    """The code given doesn't confirm this change, so nothing was changed."""


# ---------- what loosens a check ----------

def _terms(text: str) -> set[str]:
    """The words approved-terms.txt approves. The assay reads it word by word, and a line can hold several terms."""
    return {word for line in text.splitlines() if not line.lstrip().startswith("#")
            for word in re.split(r"[\s,;]+", line) if word}


def _toml(text: str) -> dict[str, Any]:
    """search.toml's settings as Pyrite reads them, so a \\b reads the same in either kind of quotes (#407)."""
    text = text.removeprefix("\ufeff")
    try:
        return store.as_written(tomllib.loads(text)) if text.strip() else {}
    except tomllib.TOMLDecodeError:
        return {}  # A file that won't read is refused when it's written. Here it just has nothing to compare.


def _get(config: dict[str, Any], path: tuple[str, ...]):
    for part in path:
        config = config.get(part, {}) if isinstance(config, dict) else {}
    return config if config != {} else None


def _quoted(items) -> str:
    return ", ".join(f"“{item}”" for item in sorted(items))


def loosening(key: str, old: str, new: str) -> list[str]:
    """What a change to one profile file would let drafts do that they couldn't before, each as a phrase that
    finishes "This code will ...". Empty when the change only tightens or leaves the checks alone."""
    found: list[str] = []
    if key == "terms":
        for term in sorted(_terms(new) - _terms(old)):
            found.append(f"approve “{term}” for every draft")
    elif key == "facts":
        before_doc, still = factsdoc.Doc(old), factsdoc.Doc(new).off_limits()
        for section in before_doc.sections():
            gone = {line for line in before_doc.listed(section) if (section.never, line) not in still} if section.kind == "excluded" else set()
            if gone:
                found.append(f"take {_quoted(gone)} off “{section.rule}” in facts.md")
        # A line you confirm as honest passes as written (#417), so adding one is yours to do, never a run's.
        found += [confirmed_line(line) for line in added_lines(old, new)]
    elif key == "config":
        before, after = _toml(old), _toml(new)
        guard_before, guard_after = before.get("guard", {}), after.get("guard", {})
        for name, what in (("forbidden", "never mention"), ("unsupported", "haven't done")):
            gone = set(guard_before.get(name, [])) - set(guard_after.get(name, []))
            if gone:
                found.append(f"unblock the {what} pattern{'s' if len(gone) > 1 else ''} {_quoted(gone)}")
        added = set(guard_after.get("disclaimers", [])) - set(guard_before.get("disclaimers", []))
        if added:
            found.append(f"let {_quoted(added)} excuse a claim as a denial")
        added = set(guard_after.get("approved_sources", [])) - set(guard_before.get("approved_sources", []))
        if added:
            found.append(f"trust {_quoted(added)} as a source of what's true")
        if guard_before.get("heading_source") != guard_after.get("heading_source"):
            found.append(f"match every draft's headings to “{guard_after.get('heading_source', '')}”")
        added = set(guard_after.get("ordinary_words", [])) - set(guard_before.get("ordinary_words", []))
        if added:
            found.append(f"stop questioning the word{'s' if len(added) > 1 else ''} {_quoted(added)}")
        titles = [guard.get("headline_titles", []) for guard in (guard_before, guard_after)]
        before_titles, after_titles = ([t] if isinstance(t, str) else t for t in titles)
        added = set(after_titles) - set(before_titles)
        if added:
            found.append(f"let a resume's headline call you {_quoted(added)}")
        for name, what in (("max_resume_pages", "resume"), ("max_letter_pages", "letter")):
            if (guard_after.get(name) or 0) > (guard_before.get(name) or 0):
                found.append(f"allow a {what} of {guard_after[name]} pages")
        if not _get(before, ("workday", "autofill")) and _get(after, ("workday", "autofill")):
            found.append("turn on Workday autofill")
    return found


def added_lines(old: str, new: str) -> list[str]:
    """The lines a fact bank's new text confirms that its old text didn't, as written there. A line confirmed in a new
    place counts (#433), and so does one whose place was taken off, which then holds anywhere; a new place for a line
    the old text already confirmed anywhere loosens nothing."""
    held, counted, found = set(confirmed.keys(old)), confirmed.keys(new), []
    anywhere = {line_key for line_key in held if confirmed.PLACED not in line_key}
    for line, where in confirmed.entries(new):
        line_key = confirmed.key(line)
        compared = confirmed.placed(where, line_key) if where else line_key
        if compared in counted and compared not in held and line_key not in anywhere:
            found.append(line)
            held.add(compared)
    return found


def confirmed_line(line: str) -> str:
    """What confirming a line lets drafts do, as a phrase that finishes "This code will ..."."""
    return f"let drafts use the line “{line}” exactly as written, past the title, role and win checks, as a confirmed line"


def summary(changes: dict[str, str], current: dict[str, str]) -> list[str]:
    """Everything a save of several profile files at once would let drafts do that they couldn't before: each file's
    own loosening, then the "Do not use" names the save as a whole stops blocking. Each phrase once."""
    from . import profile  # Here, since profile reaches much of Pyrite and this is reached early.

    found = [phrase for key, text in changes.items() for phrase in loosening(key, current.get(key, ""), text)]
    rel = {key: profile.FILES[key] for key in changes if key in profile.FILES}
    found += unblocked({rel[key]: current.get(key, "") for key in rel}, {rel[key]: changes[key] for key in rel}, found)
    return list(dict.fromkeys(found))


def unblocked(before: dict[str, str], after: dict[str, str], said: list[str] | None = None) -> list[str]:
    """The names listed under "Do not use" that drafts may use once the profile files in `after` replace those in
    `before`, both by their path in the workspace, each as a phrase for the code. Every other file is read as it is.

    A name is listed under "Do not use" in an approved source, and blocked by a pattern under [guard] forbidden or, with
    none, by name only while no source states it. So a change to any of these can let a draft use it: a line that states
    it, in one file or across two; taking it off the list, however the file is rearranged to do it; or a config that
    drops the source that lists it, makes it part of your own name, or swaps its pattern for one that no longer catches
    it. Each name that was blocked and isn't any more is named, unless `said` already names it. #272."""
    from . import checks  # Here, since checks reaches much of Pyrite and this is reached early.

    config = "profile/search.toml"
    states = []
    for files in (before, after):
        texts = {_place(rel): text for rel, text in files.items()}
        cfg = _toml(_without_mark(texts.get(_place(config), _read(config))))
        # A pattern that won't compile blocks nothing here, and `doctor` names it.
        cfg["guard"] = store.guard_read(cfg["guard"] if isinstance(cfg.get("guard"), dict) else {})
        states.append((cfg, lambda rel, texts=texts: texts.get(_place(rel), _read(rel))))
    (cfg_before, read_before), (cfg_after, read_after) = states
    own = str(cfg_before.get("candidate", {}).get("name", ""))
    listed: dict[str, str] = {}
    for rel in dict.fromkeys(cfg_before.get("guard", {}).get("approved_sources", [])):
        for term in checks.unguarded_terms(read_before(rel), [], own):
            listed.setdefault(term, rel)
    if not listed:
        return []
    patterns_before = [pattern for pattern, _where in checks.blocked_patterns(cfg_before, read_before)]
    patterns_after = [pattern for pattern, _where in checks.blocked_patterns(cfg_after, read_after)]
    told = " ".join(said or []).lower()
    found = []
    for term, rel in sorted(listed.items(), key=lambda item: item[0].lower()):
        if (_blocks(patterns_before, term) and not _blocks(patterns_after, term)
                and not re.search(rf"(?<!\w){re.escape(term.lower())}(?!\w)", told)):
            found.append(f"let drafts use “{term}”, which {Path(rel).name} lists under “Do not use”")
    return found


def _blocks(patterns: list[str], term: str) -> bool:
    from . import checks  # As unblocked() imports it.

    for pattern in patterns:
        try:
            if checks.mentions(pattern, term):  # As a draft is read, so a rule written "35 percent" blocks 35% too.
                return True
        except re.error:
            continue  # `doctor` names a pattern that won't compile. It blocks nothing.
    return False


def _place(rel: str) -> Path:
    """A workspace file by where it is, so ./profile/resume.md and profile/resume.md are one file."""
    return (store.ROOT / rel).resolve()


def _without_mark(text: str) -> str:
    """Text without the byte-order mark Notepad and Windows PowerShell put at the start of a file."""
    return text[1:] if text.startswith("\ufeff") else text


def _read(rel: str) -> str:
    return _without_mark(store.source_text(store.ROOT / rel))


def refuse_unreadable(saving: dict[str, str]) -> None:
    """Refuse a save while an approved source, or search.toml, which names them, can't be read: what the save would
    loosen can't be told without them (#838). `saving` holds a text for each profile file being saved, by its key. Those
    needn't be read here, so a save can still mend one."""
    from . import profile  # Here, since profile reaches much of Pyrite and this is reached early.

    config = profile.FILES["config"]
    saved = {_place(profile.FILES[key]) for key in saving if key in profile.FILES}
    text = saving["config"] if "config" in saving else _read(config)
    try:
        guard = _get(tomllib.loads(_without_mark(text)), ("guard",)) or {}
    except tomllib.TOMLDecodeError as err:
        if "config" in saving:
            guard = {}  # Not a save that this file being broken can hide anything from: it's the one being mended.
        else:
            raise store.UnreadableFile(f"{config} can't be read ({err}). Fix it and try again.") from None
    named = guard.get("approved_sources", [])
    for rel in dict.fromkeys([*(named if isinstance(named, list) else []), guard.get("heading_source")]):
        if isinstance(rel, str) and rel and _place(rel) not in saved:
            _read(rel)


def file_only(key: str, old: str, new: str) -> str | None:
    """Why the change can't be made from the dashboard at all, if it can't."""
    if key != "config":
        return None
    for path in FILE_ONLY:
        if (_get(_toml(old), path) or None) != (_get(_toml(new), path) or None):  # An empty list is none, as no line is.
            return (f"{'.'.join(path)} in search.toml can only be changed in the file: the dashboard has no login, "
                    "so it never decides which names it answers to.")
    return None


# ---------- codes ----------

def _hash(code: str) -> str:
    return hashlib.sha256(_salt + code.encode()).hexdigest()


def _fingerprint(changes: dict[str, str], based_on: dict[str, Any]) -> str:
    """The exact change a code is for: each file's new text and the version it was based on."""
    shape = {key: [str(based_on.get(key, "")), hashlib.sha256(text.encode()).hexdigest()] for key, text in changes.items()}
    return hashlib.sha256(json.dumps(shape, sort_keys=True).encode()).hexdigest()


def _code_file() -> Path:
    return store.ROOT / "data" / "confirm-code.json"


def _purpose(summary: list[str]) -> str:
    """What the code confirms, as a phrase that finishes "to ..." or "This code will ..."."""
    more = len(summary) - 1
    return summary[0] + (f", and make {more} more change{'s' if more > 1 else ''} to what drafts may say" if more else "")


def sentence(summary: list[str]) -> str:
    return f"This code will {_purpose(summary)}."


def message(code: str, summary: list[str], private: bool = True) -> tuple[str, str]:
    """The notification's title and text. The title carries the code, since it's the line every system shows in full,
    and the text says where it goes. On Windows the notification is labelled Windows PowerShell, the app that shows it,
    so both name Pyrite, and it cuts off a text over four rows, so what matters most comes first. Where the text isn't
    `private`, since it goes through a command line any account on this computer can list, it says only that a code is
    waiting: neither the code nor what it's for."""
    if not private:
        return ("Pyrite is waiting for a code",
                f"Run `{store.command_line('code')}` in a terminal on this computer to see it and what it's for, then "
                f"type it into the Pyrite dashboard. It works once and expires in {LIFETIME_SECONDS // 60} minutes. "
                "Didn't ask for it? Close this, and nothing changes.")
    title = f"Pyrite code: {code[:3]} {code[3:]}"
    body = (f"Didn't ask? Close this, and nothing changes. To {_purpose(summary)}, type it into the Pyrite dashboard within "
            f"{LIFETIME_SECONDS // 60} minutes.")
    return title, body


def _clear() -> None:
    """Forget the waiting code, and take its notification, which no longer says anything true, off the screen."""
    global _pending
    was, _pending = _pending, None  # First, so nothing below can leave a spent code working.
    _code_file().unlink(missing_ok=True)
    if was:
        notify.remove_code(was["id"])


def _issue(summary: list[str], fingerprint: str) -> dict[str, Any]:
    """A new code for this change. It replaces any code still waiting."""
    global _pending
    now = time.time()
    _asked[:] = [t for t in _asked if now - t < WINDOW_SECONDS]
    if len(_asked) >= REQUESTS_PER_WINDOW:
        raise CodeError("Too many codes have been asked for in the last few minutes. Wait a while, then try again.")
    _asked.append(now)
    code = f"{secrets.randbelow(10 ** 6):06d}"
    _pending = {"id": secrets.token_urlsafe(12), "hash": _hash(code), "fingerprint": fingerprint, "summary": summary,
                "expires": now + LIFETIME_SECONDS, "tries": TRIES}
    path = _code_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    store.write_private(path, json.dumps({"code": code, "summary": summary, "expires": _pending["expires"]}))
    shows_code = notify.private()
    sent = notify.send_code(*message(code, summary, shows_code), _pending["id"])
    notify.remove_code(_pending["id"], after=LIFETIME_SECONDS)
    return {"needs_code": True, "request_id": _pending["id"], "changes": summary, "sent": sent,
            "shows_code": shows_code, "code_command": store.command_line("code"), "expires_in": LIFETIME_SECONDS}


def require(changes: dict[str, str], current: dict[str, str], based_on: dict[str, Any], request_id=None, code=None,
            unread: Sequence[str] = ()) -> None:
    """Let a write go ahead, or stop it. A change that loosens no check passes, and so does any change to a new
    workspace that's still being set up, until it holds a sent application (`asks`). One that does raises CodeNeeded with a fresh code sent, or, when a code is
    given, passes only if it's the right code for exactly this change. Raises store.UnreadableFile, before any code is
    sent, while an approved source can't be read, a new workspace's too. `unread` are files an earlier copy goes back over
    that can't be read themselves: with nothing to hold the copy to, that's what the code is for."""
    if not unread:
        refuse_unreadable(changes)
    for key, text in changes.items():
        was = current.get(key, "")
        if key in unread:  # As far as it reads, by the lines that do.
            was = "\n".join(line for line in was.splitlines() if "\ufffd" not in line)
        refusal = file_only(key, was, text)
        if refusal:
            raise ValueError(refusal)
    if unread:
        from . import profile  # Here, since profile reaches much of Pyrite and this is reached early.

        names = " and ".join(profile.FILES[key].rpartition("/")[2] for key in unread)
        found = [f"put an earlier copy back over {names}, which can't be read, so nobody can say what the copy lets drafts say that it didn't"]
        # Any other file put back with it does read, so what that loosens is named as ever, beside the copy.
        rest = {key: text for key, text in changes.items() if key not in unread}
        beside = {**current, **{key: changes[key] for key in unread if key in changes}}
        try:
            found += summary(changes, beside) if rest else []
        except store.UnreadableFile:  # One that isn't put back, so what a name is blocked by can't all be told.
            found += [phrase for key, text in rest.items() for phrase in loosening(key, current.get(key, ""), text)]
    else:
        found = summary(changes, current)
    _require(found, _fingerprint(changes, based_on), request_id, code)


def require_for(found: list[str], what: str, request_id=None, code=None) -> None:
    """As require, for something that loosens a check without a file being written here: `found` says what, as
    summary() would, and `what` names exactly what the code is for, so it works for that and nothing else, such as
    saying a change that stopped a run was yours (#434)."""
    _require(found, hashlib.sha256(what.encode()).hexdigest(), request_id, code)


def asks() -> bool:
    """Whether a change that loosens a check needs a code here. A new workspace that's still being set up has nothing of
    yours to loosen, so it needs none, until it holds an application you sent: from then on a change bears on what an
    employer has read, whatever section is still unset (#788). A database that can't say doesn't count as holding none."""
    if not workspace.setting_up():
        return True
    path = store.DB_PATH
    if not path.is_file():
        return False
    try:
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=5)) as conn:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'jobs'").fetchone():
                return False  # Made, and nothing put in it yet.
            return conn.execute(f"SELECT 1 FROM jobs WHERE {store.EVER_SENT} LIMIT 1").fetchone() is not None
    except sqlite3.Error:
        return True


def _require(found: list[str], fingerprint: str, request_id, code) -> None:
    if not found or not asks():
        return
    with _lock:
        if not request_id and not code:
            raise CodeNeeded(_issue(found, fingerprint))
        pending = _pending
        if not pending or pending["id"] != request_id:
            raise CodeError("That code isn't waiting any more. Ask for a new one.")
        if time.time() > pending["expires"]:
            _clear()
            raise CodeError("That code has expired, so nothing was changed. Ask for a new one.")
        if pending["fingerprint"] != fingerprint:
            _clear()
            raise CodeError("That code was for a different change, so nothing was changed and it no longer works. "
                            "Ask for a new one.")
        digits = re.sub(r"\D", "", str(code or ""))
        if not hmac.compare_digest(_hash(digits), pending["hash"]):
            pending["tries"] -= 1
            if pending["tries"] <= 0:
                _clear()
                raise CodeError("Too many wrong codes, so nothing was changed. Ask for a new one.")
            left = pending["tries"]
            raise CodeError(f"That code doesn't match. {left} {'try' if left == 1 else 'tries'} left.")
        _clear()


def resend(request_id) -> dict[str, Any]:
    """A new code for the change a waiting code was for. The old code stops working."""
    with _lock:
        pending = _pending
        if not pending or pending["id"] != request_id:
            raise CodeError("That code isn't waiting any more. Make the change again to get a new one.")
        return _issue(pending["summary"], pending["fingerprint"])


def cancel(request_id) -> None:
    with _lock:
        if _pending and _pending["id"] == request_id:
            _clear()


def waiting() -> dict[str, Any] | None:
    """The code waiting to be typed, for `pyrite code`, or None."""
    path = _code_file()
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(found, dict) or float(found.get("expires", 0)) < time.time():
        return None
    return found
