"""What the web-research runs share: how one starts in the background, and the file that says how the latest went.

An employer's culture, an industry's outlook and the local taxes where you live are each researched by Claude on the
web, in a process of its own so the page doesn't wait and a dashboard restart doesn't cut it short. Each keeps the
latest run's state in a small JSON file, with the last report that came through, which a failed redo leaves in place.
"""
import json
from pathlib import Path
from typing import Any

from . import claude_code, drafthold, store, util
from .store import now

DIED = "The research stopped without finishing."
# Minutes past a run's own time limit before a run still marked running is taken to have died.
GRACE_MINUTES = 5


class Record:
    """One research subject's file. `identity` is what names the subject in it, such as {"company": "Acme"}."""

    def __init__(self, path: Path, identity: dict[str, Any], time_limit: int) -> None:
        self.path, self.identity, self.time_limit = path, identity, time_limit

    def load(self) -> dict[str, Any]:
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        except ValueError:
            return {}
        return loaded if isinstance(loaded, dict) else {}

    def save(self, record: dict[str, Any]) -> None:
        util.write_atomic(self.path, json.dumps(record, indent=1, ensure_ascii=False))

    def status(self) -> dict[str, Any]:
        """The latest run's state, its detail, when it started and finished, and the last report that came through."""
        record = self.load()
        state, detail = record.get("state"), record.get("detail", "")
        if state == "running":
            # Its process says, whatever the clock has been set to meanwhile. Its time decides only until one is noted.
            there = drafthold.there(record.get("process"))
            if there is False or (there is None and record.get("started_at")
                                  and util.time_is_up(record["started_at"], self.time_limit + GRACE_MINUTES)):
                state, detail = "failed", DIED
        return {**{key: record.get(key, "") for key in self.identity}, "state": state, "detail": detail,
                "started_at": record.get("started_at"), "finished_at": record.get("finished_at"), "report": record.get("report")}

    def begin(self) -> None:
        self.save({**self.identity, "state": "running", "started_at": now(), "detail": "Searching the web",
                   "report": self.load().get("report")})

    def mine(self) -> None:
        """Note that this process has the run."""
        self.save({**self.load(), "process": drafthold.this_process()})

    def finish(self, ok: bool, detail: str, report: dict[str, Any] | None = None) -> None:
        record = self.load()
        self.save({**self.identity, "state": "done" if ok else "failed", "started_at": record.get("started_at") or now(),
                   "finished_at": now(), "detail": detail, "report": report if ok else record.get("report")})


def launch(record: Record, argv: list[str], *, cant: str, what: str = "research") -> None:
    """Check Claude Code is here and signed in, mark the run started, and start `pyrite <argv> --worker` on its own.
    `cant` finishes "Claude Code wasn't found on this PC, so ..."; `what` names the run in "Couldn't start the ..."."""
    claude_code.require_ready(cant)
    record.begin()
    try:
        claude_code.spawn_worker(*argv, cwd=store.ROOT)
    except OSError as err:
        record.finish(False, f"Couldn't start: {err}")
        raise ValueError(f"Couldn't start the {what}: {err}") from err
