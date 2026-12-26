"""Why a Claude run failed, in one line, and the next step that fits (#600).

Claude Code says why it stopped in its own words, which change between versions, so each cause is a family of wordings.
What it said is kept in the run's detail; this only decides which short line and which step lead. A message no family
knows is "other", which says as much rather than guess.
"""
import re
from datetime import datetime
from typing import Any

from .util import clock, day

KIND = "claude_failed"  # A failed run's `problem` in its `tasks` row, as claude_code.PROFILE_CHANGED is another.

# In order: the first family that matches is the cause. A bare number or word, such as "line 529" or a posting's
# "usage limit", isn't enough, since an error can quote what Claude was reading.
_FAMILIES = (
    ("signin", r"not logged in|isn't signed in|auth login|run /login|authentication_error|API Error:? 401\b|"
               r"invalid api key|oauth (?:token|session) (?:has )?(?:expired|revoked)|\blogin (?:has )?(?:expired|reached its time limit)|"
               r"sign in again to continue|sign-in was not accepted"),
    ("credit", r"credit balance is too low"),
    ("limit", r"\b(?:usage|session|weekly|\d+-hour|opus|sonnet) limit (?:was )?reached|"
              r"\byou['’]ve (?:hit|reached) your (?:[\w-]+ ){0,2}limit\b|\bout of (?:extra )?usage\b"),
    ("model", r"doesn't know the model"),
    ("missing", r"Claude Code wasn't found|Couldn't run Claude Code"),
    ("slow", r"Claude hadn't finished after"),
    ("offline", r"API Error:? (?:Connection error|Request timed out)|unable to connect to API|"
                r"\b(?:ECONNREFUSED|ECONNRESET|ENOTFOUND|ETIMEDOUT|EAI_AGAIN)\b"),
    ("busy", r"overloaded_error|rate_limit_error|API Error:? (?:Repeated )?(?:429|5\d\d)\b|API Error:? Overloaded"),
)
FAMILIES = tuple((cause, re.compile(pattern, re.I)) for cause, pattern in _FAMILIES)
OVERLOADED = re.compile(r"overloaded|\b529\b", re.I)
RATE = re.compile(r"\b429\b|rate_limit_error", re.I)
# When Claude Code says a plan's limit lifts: "resets 3pm (America/Chicago)", "will reset at 3pm", or seconds after a bar.
RESETS = re.compile(r"\bresets?\s+(?:at\s+)?((?:[A-Z][a-z]{2,8}\.?\s+)?(?:\d{1,2},?\s+)?(?:at\s+)?\d{1,2}(?::\d\d)?\s*[ap]m\b(?:\s*\([\w/+-]+\))?)")
RESETS_STAMP = re.compile(r"limit reached\|(\d{10})\b", re.I)
# The causes nothing else asked of Claude gets past until they're put right, so a run stops at the first (#781). The rest,
# such as a busy or unreachable Claude, can clear in minutes. A call that stopped for one of these never reached the model.
STOPS = ("signin", "limit", "credit", "model", "missing")
ONE_MODELS = re.compile(r"\b(?:opus|sonnet) limit\b|\byour (?:opus|sonnet) limit\b", re.I)
SIGNED_OUT = "Claude Code isn't signed in"
SIGN_IN_AT = "Sign in to Claude, under Act now on To do"  # Where the dashboard has its button (signin.py).
NO_USE = "Claude answered, but not with what was asked for. Run it again."
AGAIN = "Run it again later, or leave it: the next run picks up what's waiting."


def moment(at: datetime) -> str:
    return f"{day(at)}, {clock(at)}"


def cause(message: str) -> str:
    """Which family what Claude Code said belongs to, or "other"."""
    return next((name for name, pattern in FAMILIES if pattern.search(message or "")), "other")


def stops(message: str, other_model: bool = False) -> bool:
    """Whether what Claude Code said stops everything asked after it. `other_model` says what's asked next may use another
    model than this did, so what only this one can't do stops nothing."""
    found = cause(message)
    return found in STOPS and not (other_model and (found == "model" or ONE_MODELS.search(message)))


def _resets(message: str) -> str:
    stamp = RESETS_STAMP.search(message)
    if stamp:
        return moment(datetime.fromtimestamp(int(stamp.group(1))))
    said = RESETS.search(message)
    return " ".join(said.group(1).split()) if said else ""


def _said(name: str, message: str) -> tuple[str, str]:
    """The cause in a few words, and the step that fits it."""
    if name == "signin":
        return SIGNED_OUT, f"{SIGN_IN_AT}, then run it again."
    if name == "limit":
        when = _resets(message)
        return "your Claude plan's limit was reached", (
            f"Claude says it resets {when}. Run it again after that, or leave it: the next run picks up what's waiting."
            if when else "Run it again once the limit lifts, or leave it: the next run picks up what's waiting.")
    if name == "busy":
        return ("Claude was overloaded" if OVERLOADED.search(message) else "Claude was asked too often" if RATE.search(message)
                else "Claude had a fault on its side"), AGAIN
    return {
        "credit": ("your Claude credit ran out", "Add credit to your Claude account, then run it again."),
        "model": ("Claude Code can't use the model you set", "Change it under Settings › Claude, then run it again."),
        "missing": ("Claude Code wasn't found or couldn't start", "`pyrite doctor` says how to install it. Then run it again."),
        "slow": ("Claude took too long to answer", AGAIN),
        "offline": ("Claude couldn't be reached", "Check your internet connection, then run it again."),
    }.get(name, ("Claude stopped with an error", "Run it again later. If it fails the same way, the details have what Claude said."))


# The half of a step that's about the next daily run, which picks up nothing a run on one job left.
NEXT_RUN = ", or leave it: the next run picks up what's waiting"


def one_call(message: str) -> str:
    """A failed call's cause and the step that fits it, for one that was no daily run's or batch's (#618)."""
    why, following = _said(cause(message), message)
    return f"{why}. {'Run it again later.' if cause(message) == 'other' else following.replace(NEXT_RUN, '')}"


def begins(name: str) -> str:
    """How one_call() begins for a cause, to tell a call that failed for it among the ones kept."""
    return f"{_said(name, '')[0]}. "


def unasked() -> tuple[str, ...]:
    """How one_call() begins for each cause that keeps a call from the model."""
    return tuple(map(begins, STOPS))


def outcome(message: str, at: datetime, worked: bool = False, name: str = "The run") -> dict[str, Any]:
    """A failed run in the words each place says it in: `line` opens the field report, and To do and the status line,
    which say when for themselves, use `why`, `kept` and `next`. `at` is when it failed, on this computer's clock.
    `worked` says some of it was done first, which stays done."""
    found = cause(message)
    why, following = _said(found, message)
    kept = "What it did before that is kept." if worked else "Nothing was lost."
    return {"kind": KIND, "cause": found, "why": why, "kept": kept, "next": following,
            "line": f"{name} failed at {clock(at)}: {why}. {kept}"}


def lost(count: int, of: int, what: str, done: str, errors: list[str]) -> dict[str, str]:
    """What Claude's failures cost a run that did the rest of its work (#622): `line` opens its report and `next` is the
    step. The cause is the one that stopped most of them, or the latest of those tied, which is what the step meets."""
    causes = [cause(message) for message in errors]
    message = max(reversed(errors), key=lambda said: causes.count(cause(said)))
    why, following = _said(cause(message), message)
    many = f"{count} {what}{'' if count == 1 else 's'}" if count == of else f"{count} of {of} {what}s"
    return {"line": f"{many} couldn't be {done}: {why}.", "next": following, "cause": cause(message)}


def short(problem: dict[str, Any]) -> str:
    """The cause and the next step, to follow "The last run failed: ". A narrow window shows two lines of it, so what
    was kept is left to the field report over it."""
    return f"{problem.get('why')}. {problem.get('next')}"
