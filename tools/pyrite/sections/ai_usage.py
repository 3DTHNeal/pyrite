"""AI usage review: Claude's judgment of how you use AI, checked against the evidence Pyrite counted. Read only.

It has a view and no drafter on purpose: the review is the AI's, so no form on the Profile tab writes its text. What
the section does goes through aiusage, never profile.write: gathering the evidence again, starting the run, and hiding
or showing a line, which is kept apart from the sealed text.
"""
from typing import Any

from .. import aiusage
from ..steps import view_part


@view_part("ai_usage")
def _ai_usage_view(texts: dict[str, str], cfg: dict[str, Any]) -> dict[str, Any]:
    try:
        found = aiusage.state(cfg)
    except (OSError, ValueError):
        found = {"status": "none", "why": "", "lines": [], "evidence": {"problem": "profile/ai-usage can't be read."}}
    return {"ai_usage": {**found, "settings": aiusage.settings(cfg)}}
