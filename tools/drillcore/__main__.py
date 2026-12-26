"""Entry point for `python -m drillcore` (run from tools/) and the `drillcore` command that `pip install -e .` adds."""
import errno
import importlib.util
import io
import os
import sys
from pathlib import Path

CODE_ROOT = Path(__file__).resolve().parents[2]
ASSAY = CODE_ROOT / "tools" / "assay"


def assay_problem() -> str:
    """Why the fact checker, the assay package in tools/assay, wouldn't load from this clone, or "".

    The assay used to be installed from Pyrite, and that install put a package named assay in site-packages, at
    whatever version it was pinned to. An editable install made in strict mode before tools/assay was here links only
    drillcore, so Python finds that old copy instead of this one. PyPI also has an unrelated package called assay."""
    try:
        spec = importlib.util.find_spec("assay")
    except (ImportError, ValueError):
        spec = None
    origin = Path(spec.origin).resolve() if spec and spec.origin else None
    if origin and origin.parent == ASSAY.resolve():
        return ""
    script = f"`python tools/drillcore.py` from {CODE_ROOT}, which looks in the clone first and needs no install"
    reinstall = f"`python -m pip uninstall pyrite-jobs` if it's there, then `python -m pip install -e .` from {CODE_ROOT}"
    if origin:
        return (f"Python found a different package named assay, at {origin.parent}, in place of Drillcore's own in {ASSAY}. "
                f"It's most likely the copy that came with Pyrite. Run {reinstall}, or run {script}.")
    return (f"Drillcore can't find its fact checker, the assay package in {ASSAY}. An editable install made in strict mode "
            f"links only the packages there were when it was made. Run {reinstall}, or run {script}.")


def run() -> None:
    # The example workspace is read from the clone, so a copy in site-packages can't work.
    if not (CODE_ROOT / "example").is_dir():
        sys.exit("Drillcore runs from a clone of its repository. Install it with `pip install -e .` from the clone, "
                 "not `pip install .`.")
    if problem := assay_problem():
        sys.exit(problem)
    from drillcore.cli import main

    # A quotation or a name can be in any script, and Windows gives a pipe or a file its ANSI code page, cp1252, which
    # can't write most of them and which what reads the pipe (Git Bash, Windows Terminal, an editor) takes for UTF-8,
    # so "Büro" came out garbled. Output that isn't a console is written as UTF-8, as the reports' files are, unless
    # PYTHONIOENCODING names another encoding. A console is written to as text whatever its code page. What still can't
    # be written is shown as its escape, so a report never stops halfway through its findings.
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            if not os.environ.get("PYTHONIOENCODING") and not stream.isatty():
                stream.reconfigure(encoding="utf-8", errors="backslashreplace")
            else:
                stream.reconfigure(errors="backslashreplace")
    # A reader can stop before the output ends, as `check --strict | head` does once it has its lines. What's left goes
    # nowhere, and the run ends with status 1, since not all it said was read, and with no traceback. Output held back
    # is written here, so a reader that went early is met here too, not as Python exits. An error of the command's own
    # is raised as it is, whether or not what was held back could be written.
    try:
        code: str | int | None = main()
    except SystemExit as stop:
        # argparse's --help, --version and usage errors end the run this way, after writing like any command.
        code = stop.code
    except OSError as failed:
        if not reader_gone(failed):
            written()
            raise
        stop_writing()
        sys.exit(1)
    except BaseException:
        written()
        raise
    try:
        flush()
    except OSError as failed:
        if not reader_gone(failed):
            raise
        stop_writing()
        sys.exit(1)
    sys.exit(code)


def flush() -> None:
    """Write what stdout holds back. A run started with stdout closed, as `>&-` starts one, has none: Python sets it to
    None, and print writes nothing to it."""
    if sys.stdout is not None:
        sys.stdout.flush()


def stop_writing() -> None:
    """Send what stdout still holds to nowhere, so Python's own flush as it exits finds no reader gone."""
    if sys.stdout is not None:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())


def written() -> None:
    """Write what stdout holds back before an error is raised, or drop it when the reader has gone: the error is what's
    said either way."""
    try:
        flush()
    except OSError:
        stop_writing()


def reader_gone(problem: OSError) -> bool:
    """Whether an error is stdout's reader having closed the pipe. Windows says so with EINVAL, which other mistakes say
    too, so there it's taken for the reader only when stdout still can't be written."""
    if isinstance(problem, BrokenPipeError):
        return True
    if sys.platform != "win32" or problem.errno != errno.EINVAL:
        return False
    try:
        flush()
    except OSError:
        return True
    return False


if __name__ == "__main__":
    run()
