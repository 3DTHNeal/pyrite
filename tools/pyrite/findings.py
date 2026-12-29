"""The assay's findings, as Claude is told them (#874). A finding is written for you, and may say how to put your own
record right: approve a term, add a fact, use Edit. A run may change none of those files, so its prompt leaves that out."""
import re
from collections.abc import Iterable
from typing import Any

from . import checks, titles

APPROVE_TERMS = ", or add them to profile/approved-terms.txt if they're true"
HEADLINE = ", or add it to headline_titles under [guard] in profile/search.toml"
ADD_FACT = ", add it to your fact bank; if not, "  # After "If the line is true" or "If 40 people is true", which goes too.
LICENCE = ": add it there under a heading for licences, such as ## Certifications, and "

# A title you may have held, which can stay, or which a line in your fact bank would let through.
HELD_TITLE = re.compile(r" If you held it, (?:it can stay too(?:, and a line in your fact bank that says so, as in Served as .{1,200}?, lets it "
                        r"pass)?|your fact bank has to say so, as in Served as .{1,200}?)\.(?= If it reads|$)")


def for_claude(finding: str) -> str:
    """One finding, or one warning, less what it asks of you."""
    for yours in (APPROVE_TERMS, HEADLINE, checks.ELSEWHERE):
        finding = finding.replace(yours, "")
    finding = finding.replace(titles.ADD_THE_JOB, " Write")
    finding = HELD_TITLE.sub("", finding)
    said, fact, rest = finding.rpartition(ADD_FACT)
    before, condition, _ = said.rpartition(" If ")
    if fact and condition:
        finding = f"{before} {rest[:1].upper()}{rest[1:]}"
    said, licence, _ = finding.partition(LICENCE)
    return f"{said}. Give the licence without its dates, or leave it out." if licence else finding


def listed(errors: Iterable[str], report: dict[str, Any]) -> str:
    """What blocked a draft, a line each, with the title warnings of the same check: those don't block, but a rewrite is
    a chance to say whose the title is (adv-warnings)."""
    said = "\n".join(f"- {error}" for error in errors)
    unsure = checks.title_warnings(report)
    if unsure:
        said += ("\nThese don't block the draft, but each may read as a title the candidate didn't hold. Use a "
                 "title the record holds, or say plainly whose it is:\n" + "\n".join(f"- {warning}" for warning in unsure))
    return said


def feedback(report: dict[str, Any], errors: Iterable[str] | None = None) -> str:
    """What the next try is told of a draft that was blocked: `errors`, or all of the report's."""
    return listed(map(for_claude, report["errors"] if errors is None else errors),
                  {**report, "warnings": [for_claude(warning) for warning in report.get("warnings") or []]})


def requests(asks: Iterable[str]) -> str:
    """The warnings a pass to clear them is given, a line each."""
    return "\n".join(f"- {for_claude(ask)}" for ask in asks)
