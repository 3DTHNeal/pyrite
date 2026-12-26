"""What changed since the last run: on a long report, re-reading every finding after each edit wastes time.

Each run of `check`, `figures` and `assay` keeps its findings in the database. The next run compares its own with
them and says which are new, which are fixed (the last run had them and this one doesn't) and which are unchanged, and
lists the new ones first. A finding is known by what it is, never by its line number, since lines move whenever a note
is edited: by its check, its note or draft, its status and what was judged. The same finding twice in one note counts
twice. A finding a waiver now accepts isn't fixed, so it's left out of the fixed ones; the command lists it as waived.

A command's `--all` lists every finding as it did before this existed. Without it the unchanged ones are counted and
not listed, unless this is the command's first run, when every finding is new.

Only the last few runs of each command are kept: the comparison needs one.
"""
import sqlite3
from collections import Counter
from collections.abc import Callable, Collection
from dataclasses import dataclass, field

from .sourcedb import now

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    command TEXT NOT NULL,          -- check, figures, or assay with the draft it judged
    ran_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS run_findings (
    run INTEGER NOT NULL REFERENCES runs(id),
    fingerprint TEXT NOT NULL,      -- what the finding is, without where it is
    shown TEXT NOT NULL             -- the finding as a report lists it
);
CREATE INDEX IF NOT EXISTS ix_run_findings ON run_findings(run);
"""
KEEP = 10


@dataclass(frozen=True)
class Finding:
    """One finding as a run keeps it: what it is (`fingerprint`, which leaves out the line number) and how a report
    lists it."""
    fingerprint: str
    shown: str
    # What it is, as a count of unchanged ones names it: "1 failure and 2 warnings, unchanged since the last run".
    kind: str = "finding"


@dataclass
class Changes:
    """How one run's findings compare with the last run of the same command. `new` and `unchanged` are positions in
    the findings given; `fixed` are the last run's findings this one doesn't have, as that run listed them."""
    since: str | None
    new: list[int] = field(default_factory=list)
    unchanged: list[int] = field(default_factory=list)
    fixed: list[str] = field(default_factory=list)

    @property
    def first(self) -> bool:
        return self.since is None

    def summary(self) -> str:
        """One line: how many are new, unchanged and fixed since when."""
        if self.first:
            return "first run recorded; the next one will say what changed"
        return f"{len(self.new)} new, {len(self.unchanged)} unchanged, {len(self.fixed)} fixed since the last run ({self.since})"


def fingerprint(*parts: object) -> str:
    """A finding's identity from its parts, such as its check, note, status and item. Blanks don't count."""
    return "\x1f".join(" ".join(str(part).split()) for part in parts)


def compare(con: sqlite3.Connection, command: str, findings: list[Finding], waived: Collection[str] = ()) -> Changes:
    """Compare this run's findings with the last run of the same command, then record this run in its place.
    `waived` are the fingerprints of findings a waiver accepts this run: one the last run had isn't fixed, only
    accepted, so it isn't counted as fixed."""
    con.executescript(SCHEMA)
    last = con.execute("SELECT id, ran_at FROM runs WHERE command=? ORDER BY id DESC LIMIT 1", (command,)).fetchone()
    changes = Changes(last[1] if last else None)
    before: Counter[str] = Counter()
    shown: dict[str, list[str]] = {}
    if last:
        for print_, said in con.execute("SELECT fingerprint, shown FROM run_findings WHERE run=? ORDER BY rowid", (last[0],)):
            before[print_] += 1
            shown.setdefault(print_, []).append(said)
    remaining = before.copy()
    for at, finding in enumerate(findings):
        if remaining[finding.fingerprint] > 0:
            remaining[finding.fingerprint] -= 1
            changes.unchanged.append(at)
        else:
            changes.new.append(at)
    for print_ in waived:
        if remaining[print_] > 0:
            remaining[print_] -= 1
    changes.fixed = [said for print_, count in remaining.items() if count for said in fixed(shown[print_], findings, print_, count)]
    run = con.execute("INSERT INTO runs(command, ran_at) VALUES (?,?)", (command, now())).lastrowid
    con.executemany("INSERT INTO run_findings VALUES (?,?,?)", [(run, f.fingerprint, f.shown) for f in findings])
    old = [row[0] for row in con.execute("SELECT id FROM runs WHERE command=? ORDER BY id DESC LIMIT -1 OFFSET ?", (command, KEEP))]
    con.executemany("DELETE FROM run_findings WHERE run=?", [(id_,) for id_ in old])
    con.executemany("DELETE FROM runs WHERE id=?", [(id_,) for id_ in old])
    con.commit()
    return changes


def fixed(listed: list[str], findings: list[Finding], print_: str, count: int) -> list[str]:
    """Which `count` of the last run's findings of one identity, as it `listed` them, this run fixed. A finding is
    known without its line, so two figures of a note with the same number and status are one identity twice; the
    fixed ones are those this run doesn't list as the last did, then the rest, each named once."""
    still = Counter(finding.shown for finding in findings if finding.fingerprint == print_)
    gone = []
    for said in listed:
        if still[said] > 0:
            still[said] -= 1
        else:
            gone.append(said)
    gone += [said for said in listed if said not in gone]
    return gone[:count]


def _counted(count: int, kind: str) -> str:
    """A count with its kind, the first word made plural: "1 failure", "2 figures not confirmed"."""
    first, _, rest = kind.partition(" ")
    return f"{count} {first}{'' if count == 1 else 's'}" + (f" {rest}" if rest else "")


def hidden(unchanged: list[Finding], kinds_said: bool = True) -> str:
    """The line that stands for the unchanged findings a rerun doesn't list, naming how many of each kind, so a run
    that fails on failures it doesn't show says so. A command whose last line counts its findings of the one kind it
    has says only how many aren't listed (`kinds_said`), so the count isn't given twice."""
    one = len(unchanged) == 1
    unlisted = f"{'isn' if one else 'aren'}'t listed; --all lists {'it' if one else 'them'}."
    if not kinds_said:
        return f"{len(unchanged)} unchanged since the last run {unlisted}"
    kinds = Counter(finding.kind for finding in unchanged)
    parts = [_counted(count, kind) for kind, count in kinds.items()]
    said = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    return f"{said}, unchanged since the last run, {unlisted}"


def report(changes: Changes, findings: list[Finding], show_all: bool, say: Callable[[str], None] = print,
           kinds_said: bool = True) -> None:
    """Print a run's findings: the new ones first, then the unchanged ones when `show_all` or on a first run (else only
    their count, by kind unless not `kinds_said`), then the fixed ones."""
    if changes.first:
        for finding in findings:
            say(finding.shown)
        return
    if changes.new:
        say(f"New since the last run ({len(changes.new)}):")
        for at in changes.new:
            say(findings[at].shown)
    if changes.unchanged:
        if show_all:
            say(f"Unchanged since the last run ({len(changes.unchanged)}):")
            for at in changes.unchanged:
                say(findings[at].shown)
        else:
            say(hidden([findings[at] for at in changes.unchanged], kinds_said))
    if changes.fixed:
        say(f"Fixed since the last run ({len(changes.fixed)}):")
        for shown in changes.fixed:
            say(shown)
