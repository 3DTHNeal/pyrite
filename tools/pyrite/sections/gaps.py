"""Gaps to answer: the answers to the gaps that keep coming up."""
import sqlite3
from contextlib import closing
from typing import Any

from .. import gaps, store
from ..steps import Draft, _fact_notes, _list, _one_line, drafter, view_part


def _gaps_view() -> dict[str, Any]:
    """The gaps that keep coming up, with which job each application is, so the section can say which are sent."""
    try:
        with closing(store.connect()) as conn:
            return gaps.view(conn)
    except sqlite3.Error:  # Unusable, a read-only database, is one too.
        return gaps.view()


@drafter("gaps")
def _gap_answers(texts: dict[str, Any], cfg: dict[str, Any], edits: dict[str, Any]) -> Draft:
    """Answers to the gaps that keep coming up, as lines in facts.md: a yes as a fact under the section you chose, and
    a no as a line under Unsupported. Leaving a question for later, or saying it doesn't apply, changes no file."""
    found = gaps.view()
    facts = texts["facts"]
    added: list[str] = []
    count = 0
    seen: set[str] = set()
    for raw in _list(edits.get("answers"), "Answers"):
        if not isinstance(raw, dict):
            raise ValueError("An answer should name its gap and say what you'd answer.")
        match = gaps.find(found, str(raw.get("id") or ""))
        answer = raw.get("answer")
        if answer not in ("yes", "no"):
            raise ValueError(f"Answer “{match['label']}” with yes or no.")
        if match["id"] in seen:
            raise ValueError(f"“{match['label']}” has two answers. Keep one.")
        seen.add(match["id"])
        text = gaps._one_line(raw.get("text"), "The answer")
        if answer == "no" and not text:
            text = match["label"]
        if answer == "yes" and not text:
            continue  # Still being written: nothing to add yet.
        facts = gaps.apply(facts, answer, text, _one_line(raw.get("section"), "The section"))
        if answer == "yes":
            added.append(text)
        count += 1
    notes = _fact_notes(texts, cfg, added)
    if count:
        notes.append("The drafts you haven't sent that list these gaps will be flagged on the to-do list, since they "
                     "were written without your answer.")
    return Draft({**texts, "facts": facts}, count, notes, {})


@view_part("gaps")
def _gap_answers_view(texts: dict[str, str], cfg: dict[str, Any]) -> dict[str, Any]:
    return {"gaps": _gaps_view()}
