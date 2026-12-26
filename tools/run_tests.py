"""Runs the test suite in parallel, one process to a module, and holds the run to every test discover would run.

    python tools/run_tests.py                        the whole suite, as CI runs it
    python tools/run_tests.py test_todo test_flags   only these modules
    python tools/run_tests.py -j 2                   at most two processes at once
    python tools/run_tests.py --coverage             measured too: `python -m coverage report` then reads the total

These look for a test that passes only here, or only when nothing else is running. They go together, on modules you name:

    --need-browser        a test skipped for want of Playwright or its Chromium fails the run
    --repeat 10 -j 12     each process ten times, more at once than this computer has cores, so it's a busy one too
    --slow-answers 0.6    the dashboard takes that many seconds to answer each request a page makes
    --as-windows          what's committed, with Windows' line endings, and a temporary folder with two names

`python -m unittest discover -s tools/tests` runs the same tests in one process, which takes over twice as long. The
standard library only, as the suite is.

First a process of its own asks discover for every test's id. Then each module runs in a process of its own, and the
few long ones in several, each taking its share of the tests. A worker writes down every test it ran, and the run fails
unless that's exactly discover's list. It also fails for a failed test, a worker that crashed, was stopped or ended with
an error after its tests, and a module with no tests. A failed worker's whole output is printed. Last, each failed test
runs once more by itself, and the run says which failed again. That never makes a failed run pass: one that passes the
second time may be a real fault that only shows on a busy computer.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock as mock
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tools" / "tests"
# Modules far longer than the rest, and how many processes share each. A run can't be shorter than its longest process.
SPLIT = {"test_assay_gaps": 8, "test_title_corpus": 4, "test_autofill": 4, "test_confirm_line": 3, "test_job_panel": 3,
         "test_announce": 2, "test_update_trial": 3}
# support.py stops a test that hangs. This is for a process that hangs outside one, and is under CI's limit for the job.
WORKER_LIMIT_SECONDS = 20 * 60
# For every second try together, so a run with many failures still ends inside that limit.
AGAIN_LIMIT_SECONDS = 3 * 60
# What a test that needs a browser says when it skips without one. test_run_tests holds every such test to these words.
NO_BROWSER = re.compile(r"Playwright(?:'s Chromium)? isn't installed")
SLOW_ANSWERS = "PYRITE_TEST_SLOW_ANSWERS"  # Read by tools/tests/support.py.


def flat(suite: unittest.TestSuite) -> Iterator[Any]:
    """Each test in a suite, in the order the suite would run them."""
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flat(item)
        else:
            yield item


def found(folder: str, pattern: str) -> list[Any]:
    return list(flat(unittest.TestLoader().discover(folder, pattern=pattern)))


def write_list(folder: str, out: Path) -> None:
    """Every test's id: as discover finds them all, and by module. A module that doesn't import is one failing test."""
    out.write_text(json.dumps({
        "all": [test.id() for test in found(folder, "test*.py")],
        "modules": {path.stem: [test.id() for test in found(folder, path.name)] for path in Path(folder).glob("test*.py")},
    }), encoding="utf-8")


class Recorder(unittest.TextTestResult):
    """Writes down each test the run came to, those it skipped among them."""

    def __init__(self, *args: Any, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self.waiting: list[Any] = []
        self.ran: list[str] = []
        self.reasons: list[str] = []

    def came_to(self, test: Any) -> bool:
        """Whether this is the first word of a test."""
        for at, other in enumerate(self.waiting):
            if other is test:
                self.ran.append(self.waiting.pop(at).id())
                return True
        return False

    def startTest(self, test: Any) -> None:
        self.came_to(test)
        super().startTest(test)

    def addSkip(self, test: Any, reason: str) -> None:
        # A class or module that skips in its set-up says so once, and its tests never start.
        whole = re.fullmatch(r"setUp(Class|Module) \((.+)\)", test.id())
        if whole:
            for other in list(self.waiting):
                kind = type(other)
                if whole[2] == (f"{kind.__module__}.{kind.__qualname__}" if whole[1] == "Class" else kind.__module__):
                    self.came_to(other)
                    self.reasons.append(reason)
        else:
            self.came_to(test)
            self.reasons.append(reason)
        super().addSkip(test, reason)


def work(folder: str, module: str, part: int, parts: int, out: Path, only: list[str] | None = None) -> int:
    """Runs one module's tests, or one part's share of them, or `only` those, as `python -m unittest` would."""
    tests = [test for test in found(folder, f"{module}.py")[part - 1::parts] if only is None or test.id() in only]
    kept: list[Recorder] = []

    def recorder(*args: Any, **kwargs: Any) -> Recorder:
        kept.append(Recorder(*args, **kwargs))
        kept[0].waiting = list(tests)
        return kept[0]

    # The warnings unittest's own command line shows. support.py counts what's left open from them.
    runner = unittest.TextTestRunner(resultclass=recorder, warnings=None if sys.warnoptions else "default")
    passed = runner.run(unittest.TestSuite(tests)).wasSuccessful()
    result = kept[0]
    failed = [test.id() for test, _ in result.failures + result.errors] + [test.id() for test in result.unexpectedSuccesses]
    out.write_text(json.dumps({"ran": result.ran, "skipped": result.reasons, "failed": failed}), encoding="utf-8")
    return 0 if passed else 1


class Worker:
    """A process running one module, or one part of it. `turn` tells it from the others that run the same, in a repeat."""

    def __init__(self, module: str, part: int, parts: int, ids: list[str], scratch: Path, coverage: bool, turn: int = 1):
        self.label = module if parts == 1 else f"{module} {part}/{parts}"
        self.module, self.ids, self.turn = module, ids, turn
        self.log, self.out = scratch / f"{module}.{part}.{turn}.log", scratch / f"{module}.{part}.{turn}.json"
        # Kept apart from any data already in the folder, and combined at the end.
        measured = ["-m", "coverage", "run", "--parallel-mode", f"--data-file={scratch / 'coverage'}"] if coverage else []
        self.command = [sys.executable, *measured, str(Path(__file__).resolve()), "--worker", str(TESTS), module, str(part), str(parts),
                        str(self.out)]
        self.ran: list[str] = []
        self.skipped: list[str] = []
        self.failed: list[str] = []
        self.process: subprocess.Popen[bytes] | None = None

    def start(self) -> None:
        self.started = time.monotonic()
        # Into a file, not a pipe: a browser a crashed test left behind can't then keep this waiting.
        with self.log.open("wb") as log:
            self.process = subprocess.Popen(self.command, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)

    def stop(self) -> None:
        if self.process and self.process.poll() is None:
            self.process.kill()
            self.process.wait()

    def problem(self) -> str | None:
        """What went wrong, once it has ended, or "" for nothing. None while it runs."""
        assert self.process
        code = self.process.poll()
        self.seconds = time.monotonic() - self.started
        if code is None:
            if self.seconds < WORKER_LIMIT_SECONDS:
                return None
            self.stop()
            return f"stopped after {WORKER_LIMIT_SECONDS} seconds"
        if not self.out.exists():
            return f"ended before its tests did, with exit code {code}"
        said = json.loads(self.out.read_text(encoding="utf-8"))
        self.ran, self.skipped, self.failed = said["ran"], said["skipped"], said["failed"]
        if self.failed:
            return f"{len(self.failed)} failed"
        if code:
            return f"its tests passed, then it ended with exit code {code}"
        if not self.ids:
            return "has no tests"
        return unlike(self.ids, self.ran, "It was given", "It ran")


def behind(failed: str, ids: list[str]) -> tuple[str, list[str]]:
    """What to call a failure, and the tests to run for it. A subtest's is its whole test, and a set-up's all it's for."""
    whole = re.fullmatch(r"(?:setUp|tearDown)(?:Class|Module) \((.+)\)", failed)
    if whole:
        return failed, [test for test in ids if test.startswith(f"{whole[1]}.")]
    tests = [test for test in ids if failed == test or failed.startswith(f"{test} ")]
    return (tests[0] if tests else failed), tests


def by_itself(module: str, ids: list[str], scratch: Path, seconds: float) -> str:
    """How these tests end in a process of their own with nothing else running, in a few words."""
    asked, out = scratch / "again-ids.json", scratch / "again.json"
    asked.write_text(json.dumps(ids), encoding="utf-8")
    out.unlink(missing_ok=True)
    command = [sys.executable, str(Path(__file__).resolve()), "--worker", str(TESTS), module, "1", "1", str(out), "--again", str(asked)]
    try:
        code = subprocess.run(command, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=seconds).returncode
    except subprocess.TimeoutExpired:
        return "stopped when the time for this ran out"
    if code or not out.exists():
        return "failed again"
    said = json.loads(out.read_text(encoding="utf-8"))
    if Counter(said["ran"]) != Counter(ids):
        return "failed again"
    return "was skipped" if said["skipped"] else "passed"


def try_again(bad: list[Worker], scratch: Path) -> None:
    """Says of each failed test whether it fails by itself too. Only says it: the run has failed already."""
    tries: dict[tuple[str, str], list[str]] = {}
    for worker in bad:
        for failed in worker.failed:
            name, ids = behind(failed, worker.ids)
            tries.setdefault((worker.module, name), []).extend(test for test in ids if test not in tries.get((worker.module, name), []))
    if not tries:
        return
    say("\nEach failed test again, by itself. One that passes now may still be a real fault that only shows on a busy computer.")
    until = time.monotonic() + AGAIN_LIMIT_SECONDS
    for (module, name), ids in tries.items():
        left = until - time.monotonic()
        say(f"  by itself: {by_itself(module, ids, scratch, left) if ids and left > 0 else 'not tried'}, {name}")


def how_often(bad: list[tuple[Worker, str]], turns: int) -> None:
    """Says of each failed test in how many of its runs it failed, the most often first."""
    failed: dict[str, set[int]] = {}
    for worker, problem in bad:
        for name in [behind(test, worker.ids)[0] for test in worker.failed] or [f"{worker.label}, {problem}"]:
            failed.setdefault(name, set()).add(worker.turn)
    for name, times in sorted(failed.items(), key=lambda each: (-len(each[1]), each[0])):
        say(f"  failed {len(times)} of {turns} runs: {name}")


def unlike(wanted: list[str], got: list[str], these: str, those: str) -> str:
    """How two lists of tests differ, or "" when they hold the same ones the same number of times."""
    left, right = Counter(wanted), Counter(got)
    if left == right:
        return ""
    lines = [f"{these} {count(len(wanted))}. {those} {count(len(got))}."]
    for only, name in ((left - right, these), (right - left, those)):
        ids = sorted(only.elements())
        lines += [f"  Only in the {'first' if name == these else 'second'}: {test}" for test in ids[:20]]
        if len(ids) > 20:
            lines.append(f"  and {len(ids) - 20} more")
    return "\n".join(lines)


def count(number: int) -> str:
    return f"{number:,} test{'' if number == 1 else 's'}"


def say(text: str) -> None:
    """Prints whatever the console can show, now rather than when a buffer fills."""
    encoding = sys.stdout.encoding or "utf-8"
    print(text.encode(encoding, "replace").decode(encoding), flush=True)


def show(log: Path) -> None:
    """A worker's output, byte for byte: it was written in this computer's own encoding, whichever that is."""
    sys.stdout.flush()
    sys.stdout.buffer.write(log.read_bytes().rstrip() + b"\n\n")
    sys.stdout.flush()


def as_windows(argv: list[str]) -> int:
    """Runs the suite as Windows would have it, as far as this computer can: from a clone of what's committed, checked
    out with its line endings, and with a temporary folder whose name isn't its real path, as a short name such as
    RUNNER~1 isn't. The clock, the file locks and the paths' own spelling are still this computer's."""
    if os.name == "nt":
        say("--as-windows stands in for Windows, and this is Windows. Run the tests without it.")
        return 2
    if not shutil.which("git"):
        say("--as-windows needs git.")
        return 2
    status = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    if status.returncode:
        say(f"--as-windows runs what's committed, and this folder isn't a git repository it can read. Git says: {status.stderr.strip()}")
        return 2
    changed = status.stdout.rstrip()
    if changed:
        say(f"Only what's committed is run. These changes aren't:\n{changed}\n")
    with tempfile.TemporaryDirectory(prefix="pyrite-windows-", ignore_cleanup_errors=True) as tmp:
        clone, real, link = Path(tmp, "clone"), Path(tmp, "real"), Path(tmp, "link")
        subprocess.run(["git", "clone", "--quiet", "-c", "core.autocrlf=true", str(ROOT), str(clone)], check=True)
        real.mkdir()
        link.symlink_to(real, target_is_directory=True)
        env = {**os.environ, "TMPDIR": str(link), "TEMP": str(link), "TMP": str(link)}
        code = subprocess.run([sys.executable, str(clone / "tools" / "run_tests.py"), *argv], cwd=clone, env=env).returncode
    if changed:
        files = len(changed.splitlines())
        say(f"Not in this run: {files} changed file{'' if files == 1 else 's'} listed at the top, not committed yet.")
    return code


def held_back(text: str) -> float:
    seconds = float(text)
    if not (math.isfinite(seconds) and seconds > 0):
        raise argparse.ArgumentTypeError("seconds, such as 0.6")
    return seconds


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(description="Run the test suite in parallel.", allow_abbrev=False)
    parser.add_argument("modules", nargs="*", metavar="module", help="run only these, such as test_todo")
    # Browsers take memory as well as a core each, so a computer with many cores still runs eight.
    parser.add_argument("-j", "--jobs", type=int, default=min(os.cpu_count() or 1, 8), help="processes at once (default: %(default)s)")
    parser.add_argument("--coverage", action="store_true", help="measure coverage into .coverage")
    parser.add_argument("--need-browser", action="store_true", help="fail if a test is skipped because Playwright or its Chromium isn't installed")
    parser.add_argument("--repeat", type=int, default=1, metavar="N", help="run everything N times, and say how many of them each failing test failed")
    parser.add_argument("--slow-answers", type=held_back, metavar="SECONDS", help="have the dashboard take this long to answer each request a page makes")
    parser.add_argument("--as-windows", action="store_true", help="run what's committed with Windows' line endings and a temporary folder with two names")
    args = parser.parse_args(argv)
    if args.as_windows:
        if args.coverage:
            parser.error("--coverage measures this folder, and --as-windows runs in another")
        return as_windows([each for each in argv if each != "--as-windows"])
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="pyrite-tests-", ignore_cleanup_errors=True) as tmp:
        # Every process started from here has it, second tries too.
        with mock.patch.dict(os.environ, {SLOW_ANSWERS: str(args.slow_answers)} if args.slow_answers else {}):
            return run(args.modules, max(1, args.jobs), args.coverage, Path(tmp), started, max(1, args.repeat), args.need_browser)


def run(chosen: list[str], jobs: int, coverage: bool, scratch: Path, started: float, turns: int = 1, need_browser: bool = False) -> int:
    listed = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--list", str(TESTS), str(scratch / "list.json")], cwd=ROOT,
                            stdin=subprocess.DEVNULL)
    if listed.returncode:
        say(f"FAILED: the tests couldn't be listed (exit code {listed.returncode}).")
        return 1
    tests = json.loads((scratch / "list.json").read_text(encoding="utf-8"))
    modules: dict[str, list[str]] = tests["modules"]
    chosen = [name.removesuffix(".py") for name in chosen]
    unknown = [name for name in chosen if name not in modules]
    if unknown or not modules:
        say(f"No such test module in {TESTS}: {', '.join(unknown)}" if unknown else f"No test modules in {TESTS}")
        return 2
    apart = unlike(tests["all"], [test for ids in modules.values() for test in ids], "discover finds", "The modules here hold")
    if apart:
        say(f"FAILED: this wouldn't run what discover does.\n{apart}")
        return 1

    # The longest first, so none is left running alone at the end: the split ones, then by the size of the file.
    names = sorted(set(chosen) or modules, key=lambda name: (name not in SPLIT, -(TESTS / f"{name}.py").stat().st_size, name))
    waiting = []
    for turn in range(1, turns + 1):
        for name in names:
            parts = max(1, min(SPLIT.get(name, 1), len(modules[name])))
            waiting += [Worker(name, part, parts, modules[name][part - 1::parts], scratch, coverage, turn) for part in range(1, parts + 1)]
    wide = max(len(worker.label) for worker in waiting)
    running: list[Worker] = []
    done: list[Worker] = []
    bad: list[tuple[Worker, str]] = []
    shown: set[str] = set()
    try:
        while waiting or running:
            while waiting and len(running) < jobs:
                running.append(waiting.pop(0))
                running[-1].start()
            time.sleep(0.05)
            for worker in list(running):
                problem = worker.problem()
                if problem is None:
                    continue
                running.remove(worker)
                done.append(worker)
                say(f"{'FAILED' if problem else 'ok':6} {worker.label:{wide}} {count(len(worker.ran)):>10} {worker.seconds:4.0f} s")
                if problem:
                    bad.append((worker, problem))
                    say(problem)
                    failures = set(worker.failed) or {f"{worker.label}, {problem}"}
                    if failures <= shown:
                        say("The same tests failed in another run, whose output is above.\n")
                    else:
                        show(worker.log)
                    shown |= failures
    finally:
        for worker in running:
            worker.stop()

    skipped = Counter(reason for worker in done for reason in worker.skipped)
    ran = [test for worker in done for test in worker.ran]
    wanted = [test for name in names for test in modules[name]] * turns
    # Each worker was held to its share, so this only fails if the shares themselves were cut wrong.
    apart = "" if bad else unlike(wanted, ran, "discover finds", "This ran")
    every = "" if bad or apart else f", {'every one discover finds' if not chosen else 'every one in the modules named'}"
    every += f" {turns} times over" if every and turns > 1 else ""
    late = f", with each answer to a page {os.environ[SLOW_ANSWERS]} s late" if os.environ.get(SLOW_ANSWERS) else ""
    say(f"\nRan {count(len(ran))}{every}, in {time.monotonic() - started:.0f} s with {jobs} at a time{late}.")
    for reason, times in skipped.most_common():
        say(f"  {times} skipped: {reason}")
    if turns > 1:
        how_often(bad, turns)
    else:
        for worker, problem in bad:
            say(f"FAILED {worker.label}: {problem}")
            for test in worker.failed:
                say(f"  {test}")
        try_again([worker for worker, _problem in bad], scratch)
    unseen = sum(times for reason, times in skipped.items() if NO_BROWSER.fullmatch(reason))
    if unseen:
        say(f"{'FAILED: ' if need_browser else ''}{unseen:,} browser test{' was' if unseen == 1 else 's were'} skipped, since Playwright or its "
            "Chromium isn't installed here. This run says nothing about the page.")
    if bad or apart:
        say(apart or f"FAILED: {len(bad)} of {len(done)} processes. The output of each is above.")
    combined = 0
    if coverage:
        # Named one by one: given the folder, combine looks only for files named as the result will be.
        data = [str(path) for path in sorted(scratch.glob("coverage.*"))]
        combined = subprocess.run([sys.executable, "-m", "coverage", "combine", "--quiet", *data], cwd=ROOT).returncode
    return 1 if bad or apart or (unseen and need_browser) else combined


if __name__ == "__main__":
    if sys.argv[1:2] == ["--list"]:
        write_list(sys.argv[2], Path(sys.argv[3]))
    elif sys.argv[1:2] == ["--worker"]:
        again = json.loads(Path(sys.argv[8]).read_text(encoding="utf-8")) if sys.argv[7:8] == ["--again"] else None
        sys.exit(work(sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5]), Path(sys.argv[6]), again))
    else:
        sys.exit(main())
