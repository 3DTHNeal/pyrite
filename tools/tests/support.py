"""What every test module shares: a throwaway copy of the example workspace, set up before Pyrite loads, and the
base classes and helpers the tests build on.

Import this before anything from pyrite. It points PYRITE_HOME at the copy, so no test can read or change anyone's real
job search, whatever workspace this machine normally uses.
"""
import atexit
import faulthandler
import gc
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
import unittest.mock as mock
import warnings
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, time, timedelta
from functools import _lru_cache_wrapper
from http.server import ThreadingHTTPServer
from pathlib import Path
from time import monotonic, process_time, sleep
from typing import Any

# A file, socket or database left open fails the run. Python reports one only as a warning, often from the garbage
# collector after the test that leaked it has passed, so they're gathered here and judged once every test has run.
_leaks: list[str] = []
_show_warning = warnings.showwarning


def _note_leak(message, category, filename, lineno, file=None, line=None):
    if issubclass(category, ResourceWarning):
        _leaks.append(str(message))
    _show_warning(message, category, filename, lineno, file, line)


# Every address outside this machine that a test tried to reach, with the test that did. The code under test takes a
# failed download in its stride, so a test that reaches out passes, slowly, or only where the network is (#900). A test
# of a download stands in for it, so a try is refused here and fails the run.
_outside: list[str] = []
_running = ""
_look_up, _connect = socket.getaddrinfo, socket.socket.connect
HERE = ("localhost", "::1", "", None)


def _refuse_outside(host) -> None:
    host = host.decode() if isinstance(host, bytes) else host
    if host not in HERE and not host.startswith("127."):
        _outside.append(f"{host}, in {_running or 'no test'}")
        raise ConnectionRefusedError(f"The tests reach nothing outside this machine, and {host} is.")


def _look_up_here(host, *args, **kwargs):
    if not re.fullmatch(r"[\d.]+|[\da-f:.]*:[\da-f:.]*", str(host), re.I):  # An address in numbers is looked up nowhere.
        _refuse_outside(host)
    return _look_up(host, *args, **kwargs)


def _connect_here(self, address):
    if isinstance(address, tuple):  # A Unix socket's address is a path.
        _refuse_outside(address[0])
    return _connect(self, address)


if not getattr(socket.getaddrinfo, "stays_here", False):  # As for the time limit below, once in a process.
    _look_up_here.stays_here = True  # type: ignore[attr-defined]
    socket.getaddrinfo = _look_up_here  # type: ignore[assignment]
    socket.socket.connect = _connect_here  # type: ignore[method-assign]
    # A proxy on this machine would carry a request outside for it.
    for _name in [name for name in os.environ if name.lower() in ("http_proxy", "https_proxy", "all_proxy")]:
        del os.environ[_name]


def _fail_on_leaks():
    # A database connection sits in a reference cycle, so it's reported only when the collector runs. By now the test
    # runner has put back Python's default filters, which hide ResourceWarning, so they're turned on again for this.
    with warnings.catch_warnings():
        warnings.simplefilter("always", ResourceWarning)
        gc.collect()
    if _leaks:
        sys.stdout.flush()
        print(f"\nFAILED: resources left open: {len(_leaks)}. The warnings above say which; "
              "run with -X tracemalloc=20 to see where each was opened.", file=sys.stderr, flush=True)
    if _outside:
        sys.stdout.flush()
        print("\nFAILED: tests tried to reach outside this machine:\n  " + "\n  ".join(dict.fromkeys(_outside)), file=sys.stderr, flush=True)
    if _leaks or _outside:
        os._exit(1)


warnings.showwarning = _note_leak
atexit.register(_fail_on_leaks)  # Registered before the workspace's cleanup below, so it runs after it.

# A test that waits forever for a thread, a server or a worker would otherwise run until CI cancels the whole job, with
# nothing in the log to say where. So each test gets a time limit, far over what any test takes and far under the job's
# limit. Past it, faulthandler prints "Timeout" and every thread's stack, the hung test's frame among them, and ends
# the run as failed. It's re-armed as each test starts and ends, so a class's setUpClass or tearDownClass is held to it
# too. Its watchdog is a thread of faulthandler's own, so it fires even while every Python thread is stuck.
# PYRITE_TEST_LIMIT sets the seconds, and 0 turns it off, as for a session paused in a debugger.
TEST_LIMIT_SECONDS = float(os.environ.get("PYRITE_TEST_LIMIT") or 300)


def _arm_watchdog() -> None:
    if TEST_LIMIT_SECONDS > 0:
        faulthandler.dump_traceback_later(TEST_LIMIT_SECONDS, exit=True)  # Calling it again replaces the last one.


_run_test = unittest.TestCase.run


def _run_with_limit(self, result=None):
    global _running
    _arm_watchdog()
    _running = self.id()
    try:
        return _run_test(self, result)
    finally:
        _arm_watchdog()


# Every test module imports this, but under its own name when run alone, so it's guarded against wrapping twice.
if not getattr(unittest.TestCase.run, "time_limited", False):
    _run_with_limit.time_limited = True  # type: ignore[attr-defined]
    unittest.TestCase.run = _run_with_limit  # type: ignore[method-assign]
    atexit.register(faulthandler.cancel_dump_traceback_later)

CODE_ROOT = Path(__file__).resolve().parents[2]
_workspace = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
atexit.register(_workspace.cleanup)
WORKSPACE = Path(_workspace.name) / "workspace"
shutil.copytree(CODE_ROOT / "example", WORKSPACE, ignore=shutil.ignore_patterns("data"))
# Every test in a process shares this copy, so a run that ends in one doesn't tidy the folders the next one reads.
with (WORKSPACE / "profile" / "search.toml").open("a", encoding="utf-8", newline="\n") as _settings:
    _settings.write("\n[tidy]\nby_itself = false\n")
# A run that a test makes fail would tell of it on this computer's real screen. Whatever a test starts inherits this.
os.environ["PYRITE_NO_NOTIFICATIONS"] = "1"
for _name in [name for name in os.environ if name == "ANTHROPIC_BASE_URL" or name.startswith("CLAUDE_CODE_USE_")]:
    del os.environ[_name]  # Whoever runs the tests may have Claude Code pointed elsewhere, which its buttons say (sends.py).
os.environ["PYRITE_HOME"] = str(WORKSPACE)  # Before anything loads: this decides where every path below points.

# A few lines of the Census Bureau's list of places and of ZIP code areas, as nearby.py keeps them, so distances from
# the example's home are measured with nothing downloaded. The points are the Census Bureau's, rounded.
PLACES = """\
# A few places from the Census Bureau's Gazetteer, for the tests
WI\tMadison city\t43.0878\t-89.4301
WI\tMiddleton city\t43.1058\t-89.5048
WI\tSun Prairie city\t43.1825\t-89.2362
WI\tVerona city\t42.9919\t-89.5332
WI\tWaunakee village\t43.1916\t-89.4556
WI\tFitchburg city\t42.9860\t-89.4246
WI\tMcFarland village\t43.0137\t-89.2896
WI\tStoughton city\t42.9217\t-89.2179
WI\tJanesville city\t42.6855\t-89.0185
WI\tMilwaukee city\t43.0642\t-87.9673
IL\tRockford city\t42.2597\t-89.0641
IL\tLoves Park city\t42.3385\t-88.9976
IL\tChicago city\t41.8376\t-87.6818
IL\tSpringfield city\t39.7911\t-89.6446
DE\tWilmington city\t39.7415\t-75.5413
IN\tIndianapolis city (balance)\t39.7771\t-86.1458
AL\tMadison city\t34.7108\t-86.7449
NY\tNew York city\t40.6635\t-73.9387
DC\tWashington city\t38.9047\t-77.0163
ID\tBoise City city\t43.6006\t-116.2312
MO\tSt. Louis city\t38.6357\t-90.2446
NC\tWinston-Salem city\t36.1027\t-80.2610
TN\tNashville-Davidson metropolitan government (balance)\t36.1718\t-86.7850
"""
ZIPS = """\
# A few ZIP code areas from the Census Bureau's Gazetteer, for the tests
53703\t43.0767\t-89.3827
53562\t43.1094\t-89.5243
62701\t39.8002\t-89.6497
"""
(WORKSPACE / "data" / "places").mkdir(parents=True)
(WORKSPACE / "data" / "places" / "places.tsv").write_text(PLACES, encoding="utf-8")
(WORKSPACE / "data" / "places" / "zips.tsv").write_text(ZIPS, encoding="utf-8")

sys.path.insert(0, str(CODE_ROOT / "tools"))

from pyrite import (  # noqa: E402
    answers,
    checks,
    claude_code,
    cli,
    daily,
    dashkey,
    doctor,
    drafts,
    link,
    market,
    nearby,
    outreach,
    pagestate,
    pipeline,
    prep,
    prices,
    profile,
    refresh,
    schedule,
    server,
    sources,
    steps,
    store,
    tasks,
)

# No test reaches the Census Bureau: a list that isn't here can't be downloaded, as when it's out of reach. The tests of
# the download call the original kept here, with urlopen stood in for.
NEARBY_DOWNLOAD = nearby._download


def _no_download(url):
    raise nearby.Unavailable("The tests download nothing.")


nearby._download = _no_download


# Nor the BEA or the BLS, whose numbers a comparison of places and the Industries tab read.
PRICES_DOWNLOAD = prices._download


def _no_prices(url):
    raise prices.Unavailable("The tests download nothing.")


def _no_numbers(url):
    raise market.Unavailable("The tests download nothing.")


PRICES_DOWNLOAD, MARKET_DOWNLOAD = prices._download, market._download
prices._download, market._download = _no_prices, _no_numbers

# Nor does one ask a posting's link whether it's still up, as a board check does. Here none gives an answer, which closes
# nothing. test_dead_links calls the original kept here.
LINK_ANSWER = link.answer
link.answer = lambda url: ""

# The dashboard's key lives in a throwaway folder, never the real ~/.config/pyrite. The suite's own servers answer
# without it, since a request helper in every test module would otherwise carry it; test_login_key tests the key on a
# server that asks for it.
_keys = tempfile.TemporaryDirectory(prefix="pyrite-key-", ignore_cleanup_errors=True)
atexit.register(_keys.cleanup)
dashkey.PATH = Path(_keys.name) / "dashboard-key"
server.Handler.require_key = False

# A test's server ends once every request it was sent has been answered. By default one still going when its test ends is
# left to finish by itself, and what it writes lands in the next test's database. One that never ends is stopped by the
# limit above, which prints where it is.
ThreadingHTTPServer.daemon_threads = False

# A test can pass only because the server answers at once: it reads what the page drew first, or looks for what a press did
# before the server has heard of it. PYRITE_TEST_SLOW_ANSWERS has every request a page makes under /api/ wait that many
# seconds first, as `tools/run_tests.py --slow-answers` sets it. The page and its scripts come at once: until they have,
# there's nothing to press or read. Nor does what a test asks for itself wait, which no browser sent: it has the answer
# before its next line either way.
SLOW_ANSWERS_SECONDS = float(os.environ.get("PYRITE_TEST_SLOW_ANSWERS") or 0)


class Held:
    """What a page asks of one address, held until the test lets it go: `Held(page, "**/api/state")`."""

    def __init__(self, page, address: str):
        self.page, self.waiting, self.open = page, [], False
        page.route(address, self._take)

    def _take(self, route):
        if self.open:
            route.continue_()
        else:
            self.waiting.append(route)

    def out(self, count: int = 1):
        """Once the page has asked this many times and waits."""
        while len(self.waiting) < count:
            self.page.evaluate("fetch('/api/alive').then((res) => res.json())")
        return self

    def go(self):
        """Answers what's waiting, and whatever comes after it at once."""
        self.open = True
        for route in self.waiting:
            route.continue_()


def _answer_late(answer):
    def late(self):
        # A test of the server's own may hand it a request with no path.
        if getattr(self, "path", "").startswith("/api/") and "Mozilla/" in self.headers.get("User-Agent", ""):
            sleep(SLOW_ANSWERS_SECONDS)
        answer(self)
    late.late = True  # type: ignore[attr-defined]
    return late


if SLOW_ANSWERS_SECONDS > 0 and not hasattr(server.Handler.do_GET, "late"):  # Once in a process, as above.
    server.Handler.do_GET = _answer_late(server.Handler.do_GET)  # type: ignore[method-assign]
    server.Handler.do_POST = _answer_late(server.Handler.do_POST)  # type: ignore[method-assign]

# This suite's workspace is an unedited copy of the example, which a real workspace mustn't be: the dashboard would put
# "Finish setup" items at the top of every to-do list, and the Claude runs would refuse to start. Here the copy stands in
# for a finished workspace, so those two are switched off for the suite. The tests of them call the originals kept here.
# Plain assignments rather than started patches, since a test that calls mock.patch.stopall() would undo those.
WORKSPACE_TODOS, FACTS_STILL_EXAMPLE = doctor.workspace_todos, tasks._facts_still_example
doctor.workspace_todos = lambda root, cfg: []
tasks._facts_still_example = lambda: False
# Whether this computer has Word or LibreOffice isn't the suite's business either, so a missing one needs no one here.
PROGRAM_TODOS = doctor.program_todos
doctor.program_todos = lambda: []
# Nor is what this computer's Task Scheduler holds, which the Profile tab's Schedule and mail card asks about each time
# it's drawn. Here both runs are set up, as in a finished workspace, and no test reaches Task Scheduler.
OWN_TASKS = schedule.own_tasks
# `pyrite doctor` would ask it too, more slowly, and say what this computer has.
SCHEDULE_CHECKS = doctor.schedule_checks
doctor.schedule_checks = lambda: []
schedule.own_tasks = lambda: {"pan": {"time": "05:15", "disabled": False}, "run": {"time": "07:00", "disabled": False}}
# Nor whether a model's name exists, which only a request to Claude can say, and a save of a model asks. Here no name
# is refused, and no test reaches Claude Code. The tests of the check call the original kept here.
MODEL_PROBLEM = claude_code.model_problem
claude_code.model_problem = lambda name, conn=None: None

CFG = store.load_config()
# For tests of what a title alone decides: near home a posting's words can keep it whatever its title (test_wide_net.py).
BY_TITLE = {**CFG, "location": {**CFG["location"], "nearby_any_title": False}}
MODEL = store.ROOT / "applications" / "2026-11-acme-robotics-principal-robotics-software-engineer"
BAD_DRAFT = store.ROOT / "applications" / "2026-11-globex-automation-staff-firmware-engineer"
RESUME = (MODEL / "resume.md").read_text(encoding="utf-8")
LETTER = (MODEL / "cover-letter.md").read_text(encoding="utf-8")
SOURCES = checks._read_sources(CFG)
LETTER_ROLE = ("Acme Robotics", "Principal Robotics Software Engineer")


def resume_errors(text):
    errors, _ = checks.check_text(text, "resume", CFG, SOURCES, "Acme", "Principal Engineer")
    return errors


class Base(unittest.TestCase):
    def setUp(self):
        # Windows won't delete a database the command line left open, so a leftover temp file is fine here.
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.conn = store.connect(Path(self.tmp.name) / "t.db")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def add(self, **kw):
        ts = store.now()
        fields = {"source_key": "greenhouse:acme", "source_id": "1", "company": "Acme", "title": "Staff Firmware Engineer",
                  # As a board sends one: a posting with no text at all is one no run can judge (#808).
                  "description": "What the job is.",
                  "first_seen": ts, "last_seen": ts, "status": "new", "status_changed_at": ts, **kw}
        cols = ", ".join(fields)
        marks = ", ".join("?" * len(fields))
        return self.conn.execute(f"INSERT INTO jobs ({cols}) VALUES ({marks})", tuple(fields.values())).lastrowid



def local_noon(day: date | str) -> str:
    """Noon on that day here, stored as Pyrite stores a time, in UTC. Noon in UTC is the next day 14 hours east of it,
    so a fixture stamped that way only stays on its day where the tests run in UTC. test_support runs some far from it."""
    day = date.fromisoformat(day) if isinstance(day, str) else day
    return datetime.combine(day, time(12)).astimezone(UTC).isoformat(timespec="seconds")


def day_shown(day: date | str) -> str:
    """A day as the page shows it, in the browser's own English: with its year only when that isn't this one, so a test of a
    fixed day still passes once the year has turned."""
    day = date.fromisoformat(day) if isinstance(day, str) else day
    return f"{day:%b} {day.day}" + (f", {day.year}" if day.year != date.today().year else "")


def called_soon(called: mock.Mock, seconds: float = 10, times: int = 1) -> mock.Mock:
    """The mock once it has been called `times` times, or after `seconds` whether it has or not. For what the dashboard
    does once it has answered, such as restarting: it happens on the server's thread, so the answer can arrive before
    the call."""
    deadline = monotonic() + seconds
    while called.call_count < times and monotonic() < deadline:
        sleep(0.01)
    return called


def page_scripts() -> dict[str, str]:
    """Every script of the dashboard's page by its path under static/, as "views/industries.js". A test that looks for a
    function reads them all, with page_code(), so it holds whichever file the function is in."""
    return {path.relative_to(server.STATIC).as_posix(): path.read_text(encoding="utf-8") for path in sorted(server.STATIC.rglob("*.js"))}


def page_code() -> str:
    """The page's scripts as one text."""
    return "\n".join(page_scripts().values())


# How much CPU time each timing covers. Windows counts it with a clock that moves 64 times a second, so 16 ticks of it
# there: with four, one tick either way was a quarter of the time, and a sound read could look like eight times.
TIMED_SECONDS = 0.25 if os.name == "nt" else 0.06


def assert_linear(test: unittest.TestCase, read: Callable[[int], object], size: int) -> None:
    """Fail unless read(4 * size) takes under twice the CPU time a linear read would, four times read(size): read
    quadratically, it takes sixteen. For any test that something long is read quickly, in place of a limit in seconds,
    which a quadratic read meets on a quick computer and a linear one misses on a busy one (#892).

    A read is timed over as many runs as fill TIMED_SECONDS. A large one is held to the better of the small ones timed right
    before and after it, since a computer others share can run at half the speed a moment later. One that takes too long
    is timed again, and passes once it's under the best small one of all, or twice under those beside it. What Pyrite
    remembers of the text read is forgotten before each run."""
    read(size // 8)  # Warmed up, so no read timed is also compiling patterns.
    kept = [each for name, module in sorted(sys.modules.items()) if name.split(".")[0] in ("pyrite", "assay", "drillcore")
            for each in vars(module).values() if isinstance(each, _lru_cache_wrapper)]
    before = [each.cache_info().misses for each in kept]
    read(size // 4)
    of_the_text = [each for each, misses in zip(kept, before, strict=True) if each.cache_info().misses > misses]

    def seconds(n: int) -> float:
        runs = 1
        while True:
            start = process_time()
            for _ in range(runs):
                for each in of_the_text:
                    each.cache_clear()
                read(n)
            took = process_time() - start
            if took >= TIMED_SECONDS:
                return took / runs
            runs *= 2 if took > TIMED_SECONDS / 4 else 4

    earlier = best = seconds(size)
    under = 0
    for retried in range(6):
        large = seconds(4 * size)
        after = seconds(size)
        best, beside = min(best, earlier, after), min(earlier, after)
        under += large < 8 * beside
        if large < 8 * best or under == 2:
            return
        if large > 12 * beside and retried > (0 if large > 2 else 1):  # The second, past a pause.
            break
        earlier = after
    test.fail(f"Reading {4 * size:,} took {large:.3g} s, {large / beside:.1f} times the {beside:.3g} s that {size:,} took: "
              "read in linear time, that's about 4, and quadratically 16.")


def lf(result: dict[str, Any], key: str) -> str:
    """A drafted file with Unix line endings. A checkout may have either, and a draft keeps whichever the file has."""
    return result["changes"][key].replace("\r\n", "\n")


class ProfileSection(unittest.TestCase):
    """A Profile section's editor, drafting against a copy of the example's profile as the page would. Each section's
    tests are in test_section_<id>.py, built on this."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copytree(store.EXAMPLE_ROOT / "profile", self.root / "profile")
        for patcher in (mock.patch.object(store, "ROOT", self.root), mock.patch.object(store, "IS_EXAMPLE", False)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.load()

    def load(self):
        self.view = {**profile.view(), **steps.view()}

    def draft(self, step, edits):
        return steps.draft(step, edits, self.view["versions"])

    def save(self, result):
        profile.write(result["changes"], self.view["versions"], "test")
        self.load()

    def employers(self):
        """Work history's form as the page first fills it in."""
        return [{"line": e["line"], "name": e["name"], "roles": [dict(r) for r in e["roles"]]}
                for e in self.view["timeline"]["employers"]]

    def roles_form(self) -> dict[str, Any]:
        """Roles you want's form as the page first fills it in: everything as it is."""
        roles = self.view["roles"]
        return {"tracks": [{key: track[key] for key in ("index", "name", "titles", "patterns", "needs_level", "local_only")}
                           for track in roles["tracks"]],
                **{key: list(roles[key]) for key in ("level_top", "level_mid", "exclude_titles")},
                "keywords": [list(row) for row in roles["keywords"]], "flags": [list(row) for row in roles["flags"]]}

class Clock:
    """Moves store.now() forward on demand. Timestamps are to the second, and a sweep tells its own sightings from the
    last one's by comparing them, so a test that runs two sweeps needs a later second without waiting a real one."""

    def __init__(self, test: unittest.TestCase):
        self.offset = timedelta(0)
        clock = self

        class Shifted(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.now(tz) + clock.offset

        patcher = mock.patch.object(store, "datetime", Shifted)
        patcher.start()
        test.addCleanup(patcher.stop)

    def advance(self, seconds: float = 1) -> None:
        self.offset += timedelta(seconds=seconds)


def stub_feed(monkeypatch_target, postings=None, error=None):
    def fetch(board, company):
        if error:
            raise error
        return postings
    sources.FEEDS["greenhouse"] = fetch


CONFIDENTIAL = CFG["guard"]["forbidden"][0]


class ClaudeRun(Base):
    """A job with an application folder, and a stand-in for Claude Code. Holds no tests of its own."""
    writes = "resume.md"

    def setUp(self):
        super().setUp()
        self.root = Path(self.tmp.name)
        self.rel = "applications/acme"
        self.folder = self.root / self.rel
        self.folder.mkdir(parents=True)
        self.draft = (store.ROOT / CFG["guard"]["heading_source"]).read_text(encoding="utf-8")
        (self.folder / "resume.md").write_text(self.draft, encoding="utf-8")
        (self.folder / "notes.md").write_text("old notes", encoding="utf-8")
        # The fictional profile and its model documents, which the prompts carry.
        shutil.copytree(WORKSPACE / "profile", self.root / "profile")
        shutil.copytree(MODEL, self.root / "applications" / MODEL.name)
        self.job = self.add(status="ready", app_folder=self.rel, description="A posting.")
        self.conn.commit()
        for target, name in ((refresh, "ROOT"), (prep, "ROOT"), (cli, "ROOT"), (server, "ROOT"), (pagestate, "ROOT"), (store, "ROOT"),
                             (daily, "ROOT"), (drafts, "ROOT"), (answers, "ROOT"), (outreach, "ROOT")):
            patcher = mock.patch.object(target, name, self.root)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(pipeline, "_build", return_value="")  # The real one prints the files it made, which a test run needn't.
        self.build = patcher.start()
        self.addCleanup(patcher.stop)

    def claude(self, *drafts, summary="Led with the QA work."):
        """A stand-in for Claude Code that hands back each draft in turn, as `writes`, in its closing message, and
        records the prompts it was given. None hands back the summary alone, and a CompletedProcess is returned as is.
        A summary that is a JSON result gets the draft in its `result`."""
        drafts = iter(drafts)
        self.prompts = []

        def fake(cmd, input=None, **kw):
            self.prompts.append(input)
            draft = next(drafts)
            if isinstance(draft, subprocess.CompletedProcess):
                return draft
            block = f'<document name="{self.writes}">\n{draft}</document>\n\n' if draft is not None else ""
            if summary.startswith("{"):
                result = json.loads(summary)
                result["result"] = block + result["result"]
                return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(result), stderr="")
            return subprocess.CompletedProcess(cmd, 0, stdout=block + summary, stderr="")
        patcher = mock.patch.object(claude_code, "run_process", side_effect=fake)
        patcher.start()
        self.addCleanup(patcher.stop)


def i_applied(page, press="#drawer button.primary:text-is('I applied')", answer="Record it"):
    """Presses I applied, and `answer` on the question it asks, or leaves that open for None. What it asks (#770)."""
    page.click(press)
    page.wait_for_selector("dialog.applied-question[open]")
    asked = page.inner_text("dialog.applied-question")
    if answer:
        page.click(f"dialog.applied-question button:text-is('{answer}')")
    return asked


# Counts a page's requests still on their way, from before its own scripts run. One is over once what read its answer has
# drawn it: a timer set as the answer is handed over runs after everything that was waiting for it. An answer that nothing
# has begun to read by then never will be, so it's over too.
COUNT_ASKS = """(() => {
  window.asking = 0;
  const ask = window.fetch, unread = new WeakSet(), over = () => setTimeout(() => { window.asking -= 1; });
  window.fetch = (...what) => {
    window.asking += 1;
    return ask(...what).then((res) => {
      unread.add(res);
      setTimeout(() => { if (unread.delete(res)) window.asking -= 1; });
      return res;
    }, (err) => { over(); throw err; });
  };
  for (const how of ["json", "text", "blob", "arrayBuffer"]) {
    const read = Response.prototype[how];
    Response.prototype[how] = function () { return unread.delete(this) ? read.call(this).finally(over) : read.call(this); };
  }
})()"""


def settled(page) -> None:
    """Waits until the page has every answer it asked for and has drawn them, however long the server takes: in place of
    page.wait_for_timeout(), which is right only where the server is quicker. For a page opened with COUNT_ASKS. What the
    page asks for after a pause of its own, such as once typing stops, isn't asked for yet: wait for what that shows."""
    if not page.evaluate("() => 'asking' in window"):
        raise AssertionError("Nothing counts this page's requests. Before page.goto(), call page.add_init_script(support.COUNT_ASKS).")
    page.wait_for_function("() => window.asking === 0")


@contextmanager
def answered(httpd: ThreadingHTTPServer) -> Iterator[None]:
    """Ends the server with this block, once it has answered everything. Last but the browser in a `with` that stands in
    for something, such as the database: a request still going is then answered with the stand-in, not the real one. Ending
    the server a second time, as a `finally` around it all may, does nothing."""
    try:
        yield
    finally:
        httpd.shutdown()
        httpd.server_close()


class OnThePage:
    """For a ClaudeRun test that opens the dashboard on its workspace in Chromium, as a person would, so the page's own
    code is what's tested. Skips without Playwright. Nothing it presses starts a run: what it asked for is in `started`."""

    def on_page(self, look, where="", cfg=None, accept=True):
        """What `look(page, dialogs)` returns, on the page at `where`, such as "#pipeline". `dialogs` gathers each
        question asked. `cfg` stands in for search.toml."""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Playwright isn't installed")
        import threading
        from http.server import ThreadingHTTPServer

        from pyrite import tasks
        self.started = []
        self.conn.commit()
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        try:
            with (mock.patch.object(store, "DB_PATH", self.root / "t.db"), mock.patch.object(server, "load_config", return_value=cfg or CFG),
                  mock.patch.object(server, "update_state", return_value={"available": False, "off": True}),
                  mock.patch.object(tasks, "not_ready", return_value=None),
                  mock.patch.object(tasks, "start", side_effect=lambda conn, kind, args=None: self.started.append(kind)),
                  mock.patch.object(refresh, "start", side_effect=lambda conn, job, which, ask=None: self.started.append(which)),
                  answered(httpd), sync_playwright() as pw):
                if not Path(pw.chromium.executable_path).exists():
                    self.skipTest("Playwright's Chromium isn't installed")
                browser = pw.chromium.launch(headless=True)
                try:
                    page = browser.new_page(viewport={"width": 1400, "height": 1000})
                    dialogs, broke = [], []
                    page.on("dialog", lambda dialog: (dialogs.append(dialog.message), dialog.accept() if accept else dialog.dismiss()))
                    page.on("pageerror", lambda err: broke.append(str(err)))
                    page.add_init_script(COUNT_ASKS)
                    page.goto(f"http://127.0.0.1:{httpd.server_address[1]}/{where}")
                    page.wait_for_function("() => typeof state !== 'undefined' && state && state.jobs")
                    seen = look(page, dialogs)
                    self.assertEqual(broke, [], "The page's own code failed, which it wouldn't have said (#708).")
                    return seen
                finally:
                    browser.close()
        finally:
            httpd.shutdown()
            httpd.server_close()


BRIEF = "# Interview prep: Acme, Staff Firmware Engineer\n\n## The role in two sentences\n\nThey need someone to own firmware quality.\n"
