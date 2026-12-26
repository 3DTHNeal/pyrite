"""What new code does when an older copy of Pyrite tries it, before that copy updates to it (#795).

update.py in the older copy unpacks this code in a folder of its own, copies the workspace's database into another, and runs
`pyrite trial <jobs>` here on that copy, with how many jobs the original holds. Getting this far has loaded the command line.
This then loads the dashboard, brings the copy's database up to date, checks that it's whole with every job still in it, and
starts a dashboard on a free port to see its page answer. It ends with a line saying why at the first of those that fails,
which the older copy shows, and stays where it is.

The older copy runs its own update.py, so what it counts on must stay as it is, or it can never update again: this code is
started as `tools/pyrite.py trial <number>`, on the workspace PYRITE_HOME names, with any packages it needs on PYTHONPATH and
listed in tools/requirements.txt, and it ends with a failing exit code, and the reason on its last line, when it doesn't
work. Nothing else about the copy, such as what its folder is called, is promised. What's checked here can change freely.
"""
import sqlite3
import sys
import threading
from collections.abc import Callable
from contextlib import closing
from http.server import ThreadingHTTPServer

from . import backup, launch, store

ANSWER_SECONDS = 60


def run(jobs: int, make_server: Callable[[int], ThreadingHTTPServer]) -> None:
    """Exit with why this code doesn't work on this copy of a workspace, which held `jobs` jobs, or return if it does. `make_server`
    is the dashboard's own."""
    _database(jobs)
    _dashboard(make_server)


def _database(jobs: int) -> None:
    try:
        with closing(store.connect()) as conn:
            problem = backup._problem(conn)
            held = conn.execute("SELECT count(*) FROM jobs").fetchone()[0]
    except store.Newer:
        sys.exit("Your database was last used by a Pyrite newer than this one, so this one can't read it.")
    except Exception as err:  # A step of the database's can fail in any way, and each means the same here.
        why = err.__cause__ if isinstance(err, store.Unusable) and isinstance(err.__cause__, sqlite3.Error | OSError) else err
        sys.exit(f"It couldn't bring a copy of your database up to date ({why}).")
    if problem:
        sys.exit(f"It left a copy of your database damaged ({problem}).")
    if held < jobs:
        sys.exit(f"It kept only {held} of your {jobs} jobs in a copy of your database.")


def _dashboard(make_server: Callable[[int], ThreadingHTTPServer]) -> None:
    httpd = make_server(0)
    threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    try:
        port = httpd.server_address[1]
        if not launch.answering(port, timeout=ANSWER_SECONDS) or not launch.says(port).get("server"):
            sys.exit("Its dashboard started, but didn't answer.")
    finally:
        httpd.shutdown()
        httpd.server_close()
