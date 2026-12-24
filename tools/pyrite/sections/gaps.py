"""Gaps to answer: the answers to the gaps that keep coming up."""
import sqlite3
from contextlib import closing
from typing import Any

from .. import gaps, store
from ..steps import Draft, _fact_notes, _list, drafter, view_part


def _gaps_view() -> dict[str, Any]:
    """The gaps that keep coming up, with which job each application is, so the section can say which are sent."""
    try:
        with closing(store.connect()) as conn:
            return gaps.view(conn)
    except sqlite3.Error:  # Unusable, a read-only database, is one too.
        return gaps.view()


@drafter("gaps")
def _gap_answers(texts: dict[str, Any], cfg: dict[str, Any], edits: dict[str, Any]) -> Draft:
    """Answers to the gaps in facts.md: a fact under the section you chose, a line under Unsupported, or a note that says
    how big the gap still is. Leaving one in triage changes nothing."""
    found = gaps.view()
    facts = texts["facts"]
    added: list[str] = []
    notes: list[str] = []
    count = 0
    flags = False
    seen: set[str] = set()
    for raw in _list(edits.get("answers"), "Answers"):
        if not isinstance(raw, dict):
            raise ValueError("An answer should name its gap and say what you'd answer.")
        try:
            match = gaps.find(found, str(raw.get("id") or ""))
        except ValueError:
            raise ValueError(gaps.MOVED) from None
        if match["id"] in seen:
            raise ValueError(f"“{match['label']}” has two answers. Keep one.")
        seen.add(match["id"])
        given = gaps.reply(raw, match)
        if given.waiting:
            notes.append(f"“{match['label']}” needs the fact that closes it, so it stays as it is until you write one.")
            continue
        facts = gaps.apply(facts, found, match, given)
        if given.answer != "no" and given.text:
            added.append(given.text)
        if match["state"] == "unsupported" and given.answer not in ("no", "dismissed"):
            notes.append(f"“{match['unsupported']}” is still under Unsupported in facts.md. If that's no longer true of you, take it "
                         "off on Off limits.")
        count += 1
        flags = flags or given.answer != "dismissed" or bool(given.note)
    notes = _fact_notes(texts, cfg, added) + notes
    if flags:  # As gaps.record() flags them.
        notes.append("The drafts you haven't sent that list these gaps will be flagged on the to-do list, since they "
                     "were written without your answer.")
    return Draft({**texts, "facts": facts}, count, notes, {})


@view_part("gaps")
def _gap_answers_view(texts: dict[str, str], cfg: dict[str, Any]) -> dict[str, Any]:
    return {"gaps": _gaps_view()}
