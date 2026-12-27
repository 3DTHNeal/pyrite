"""One small log of what broke in the dashboard, or in a run it or the schedule started with no window to say it in (#789).

It's beside the dashboard's key, outside every workspace, so it holds nothing private: for each error its type, and where in
the code it was, by file, line and function. What the error says is kept only when it's word for word a text in Pyrite's own
code at that place, since any other can quote a posting, a mail, your profile or a path with your name in it. No request, job,
command line or key is written, and none of a program's output comes here.

This loads with nothing but Python and the key's own module, so it can also say why the rest of Pyrite wouldn't.
"""
import os
import sys
import traceback
from datetime import UTC, datetime
from pathlib import Path

from . import dashkey

NAME = "errors.log"
CODE_ROOT = Path(__file__).resolve().parents[2]
# Past this the older half goes. It's cut in place rather than renamed, which Windows refuses while another process has it
# open.
LIMIT = 200_000
PLACES, CHAIN = 25, 5  # How much of one error is kept: its innermost calls, and the errors it came from.


def path() -> Path:
    return dashkey.PATH.with_name(NAME)


def _place(code, module: str, line: int) -> str:
    try:
        file = Path(code.co_filename).relative_to(CODE_ROOT).as_posix()
    except ValueError:
        file = module  # Python's own or a package's, by its name: its path can hold yours.
    return f"{file}:{line} in {code.co_qualname}"


def _lines(err: BaseException) -> list[str]:
    calls = [(frame.f_code, str(frame.f_globals.get("__name__", "?")), line) for frame, line in traceback.walk_tb(err.__traceback__)
             if not frame.f_code.co_filename.startswith("<")]
    said = ""
    if calls:
        code, text = calls[-1][0], str(err)
        if text and text in code.co_consts and Path(code.co_filename).is_relative_to(CODE_ROOT / "tools" / "pyrite"):
            said = f": {text}"
    return [f"  {type(err).__name__}{said}", *(f"    {_place(*call)}" for call in calls[-PLACES:])]


def _body(err: BaseException) -> str:
    """The error and what it came from, the first of them first."""
    chain: list[BaseException] = []
    link: BaseException | None = err
    while link is not None and link not in chain and len(chain) < CHAIN:
        chain.append(link)
        link = link.__cause__ or (None if link.__suppress_context__ else link.__context__)
    return "\n".join(line for each in reversed(chain) for line in _lines(each)) + "\n\n"


def _private(name: str, flags: int) -> int:
    return os.open(name, flags, 0o600)


def note(err: BaseException, where: str) -> Path | None:
    """Keep an error, said to be in `where`, in Pyrite's own words. Returns the log, or None when it couldn't be written.
    Never raises. The same error again, with nothing since, isn't written twice, so one the page meets at every look
    doesn't push out the rest."""
    try:
        file = path()
        body = f"{where}\n{_body(err)}".encode("utf-8", "replace")
        file.parent.mkdir(parents=True, exist_ok=True)
        with open(file, "ab+", opener=_private) as log:
            size = log.seek(0, os.SEEK_END)
            log.seek(max(0, size - len(body)))
            if log.read() == body:
                return file
            if size + len(body) > LIMIT:
                log.seek(max(0, size - LIMIT // 2))
                _cut, _, kept = log.read().partition(b"\n\n")
                log.truncate(0)
                log.write(kept)
            log.write(f"{datetime.now(UTC).isoformat(timespec='seconds')} ".encode() + body)
        return file
    except Exception:
        return None


def ended(err: BaseException, argv: list[str]) -> None:
    """Keep what ended a dashboard, a run it started, or any command with no window, as pythonw starts the scheduled runs on
    Windows, given the arguments it was started with. Nothing for any other command, whose terminal says it, nor for one that
    was stopped, or that ended by itself and has said how it went."""
    worker, serve = "--worker" in argv, argv[:1] == ["serve"]
    if not (worker or serve or sys.stderr is None):
        return
    if isinstance(err, KeyboardInterrupt) or isinstance(err, SystemExit) and not isinstance(err.code, str):
        return
    note(err, "The dashboard ended" if serve else f"A run {'the dashboard started' if worker else 'with no window'}, `{argv[0]}`, ended"
         if argv[:1] else "Pyrite ended, started with no command")
