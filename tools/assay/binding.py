"""Binding each figure in a text to the fact it comes from.

A number in the evidence approves that number anywhere a text uses it, so "Managed a team of 212 engineers" passes on
a fact that 212 is the test count. A text that cites the fact behind each figure can be held closer: each figure in a
passage has to be one that a fact the passage cites holds, at the same value and scale, as `numbers` reads them. How a
text cites a fact, and what counts as one passage, are the caller's to say: this takes a passage and the text of each
fact it cites, already looked up.

A fact bank names a fact with an id at the end of its line, `{#id}`, as `factbank.FACT_ID` reads it. A fact under "Do
not use" or "Unsupported" can't be cited, since it approves nothing.
"""
from collections.abc import Sequence

from .factbank import EXCLUDED_SECTION, FACT_ID, split_sections, uncommented, without_ids
from .findings import Finding
from .numbers import EXACT, Policy, evidence, number_findings


def _claimable_lines(text: str) -> list[str]:
    return split_sections(uncommented(text), EXCLUDED_SECTION)[0].splitlines()


def fact_ids(text: str) -> dict[str, str]:
    """Each fact's id and its line without the id, in the order they stand. An id given twice keeps its first line,
    and `duplicate_ids` names it."""
    found: dict[str, str] = {}
    for line in _claimable_lines(text):
        match = FACT_ID.search(line)
        if match and match.group(1) not in found:
            found[match.group(1)] = line[:match.start()].rstrip()
    return found


def duplicate_ids(text: str) -> list[str]:
    """Ids given to more than one fact, which a citation can't tell apart."""
    seen: set[str] = set()
    twice: list[str] = []
    for line in _claimable_lines(text):
        match = FACT_ID.search(line)
        if match:
            name = match.group(1)
            if name in seen and name not in twice:
                twice.append(name)
            seen.add(name)
    return twice


def unbound(passage: str, cited: Sequence[str], policy: Policy = EXACT) -> list[Finding]:
    """Each figure in `passage` that none of the `cited` facts holds, in the order they stand, as findings of the
    "binding" check whose kind is the number's own ("number", "percent", "spelled" or "multiple"). With nothing cited,
    every figure is unbound. A policy's `set_aside` leaves out what it names, such as years, on both sides."""
    held = evidence(without_ids("\n".join(cited)), amounts_too=policy != EXACT, policy=policy)
    return [Finding("binding", found.kind, found.value, found.text, found.start, found.end)
            for found in number_findings(passage, held, policy)]
