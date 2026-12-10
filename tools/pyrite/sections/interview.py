"""Interview me: lines Claude drafted from your answers about one role, kept by you one at a time."""
from typing import Any

from .. import factsuggest
from ..steps import Draft, _fact_notes, drafter, view_part


@drafter("interview")
def _keep_interview(texts: dict[str, Any], cfg: dict[str, Any], edits: dict[str, Any]) -> Draft:
    """The suggested lines you kept, as you left them, each under the section you chose."""
    facts, added = factsuggest.add(texts["facts"], edits.get("accept", []))
    return Draft({**texts, "facts": facts}, len(added), _fact_notes(texts, cfg, added), {})


@view_part("interview")
def _interview_view(texts: dict[str, str], cfg: dict[str, Any]) -> dict[str, Any]:
    """The questions, and the roles in the Timeline to ask them about."""
    return {"interview": {"questions": list(factsuggest.QUESTIONS), "about": factsuggest.roles(texts["facts"])}}
