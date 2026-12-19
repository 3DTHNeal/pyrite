"""Interview me: lines Claude drafted from your answers about one role, kept by you one at a time."""
from typing import Any

from .. import factsuggest, profile
from ..steps import Draft, _fact_notes, drafter, view_part


@drafter("interview")
def _keep_interview(texts: dict[str, Any], cfg: dict[str, Any], edits: dict[str, Any]) -> Draft:
    """The suggested lines you kept, as you left them, each under the section you chose."""
    facts, added, skipped = factsuggest.add(texts["facts"], edits.get("accept", []))
    notes = [f"“{line}” is in your facts already, so it isn't added again." for line in skipped]
    return Draft({**texts, "facts": facts}, len(added), notes + _fact_notes(texts, cfg, added), {})


@view_part("interview")
def _interview_view(texts: dict[str, str], cfg: dict[str, Any]) -> dict[str, Any]:
    """The questions, and the roles in the Timeline to ask them about."""
    about = factsuggest.roles(texts["facts"], profile.known_titles(cfg))
    return {"interview": {"questions": list(factsuggest.QUESTIONS), "about": about}}
