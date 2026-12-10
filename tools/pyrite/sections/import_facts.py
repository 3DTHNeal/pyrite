"""Import facts: lines Claude drafted from a resume or letter you have, kept by you one at a time."""
from typing import Any

from .. import factsuggest
from ..steps import Draft, _fact_notes, drafter


@drafter("import_facts")
def _keep_import_facts(texts: dict[str, Any], cfg: dict[str, Any], edits: dict[str, Any]) -> Draft:
    """The suggested lines you kept, as you left them, each under the section you chose."""
    facts, added, skipped = factsuggest.add(texts["facts"], edits.get("accept", []))
    notes = [f"“{line}” is in your facts already, so it isn't added again." for line in skipped]
    return Draft({**texts, "facts": facts}, len(added), notes + _fact_notes(texts, cfg, added), {})
