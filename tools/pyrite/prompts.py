"""The instructions each Claude run is given: a .md file beside this one, with its blanks filled in.

A blank is a name in braces. The rules every draft is held to are said once, in drafting_rules.md, and go in wherever a
prompt has one's name, such as {claims}, so no prompt can lack or change part of one (#829). The rest are filled by the
caller, such as {folder}. A blank left over stops the run before Claude is called. `daily_run.md` isn't filled: a
session reads it as it stands, so it holds the rules' own words and a test holds it to them.
"""
import re
from pathlib import Path

from .claude_code import ClaudeFailed

HERE = Path(__file__).parent
RULES = "drafting_rules.md"
BLANK = re.compile(r"\{([a-z_]+)\}")
PART = re.compile(r"^=== ([a-z_]+)\n(.*?)(?=^=== |\Z)", re.S | re.M)


def _read(name: str) -> str:
    return (HERE / name).read_text(encoding="utf-8")


def rules() -> dict[str, str]:
    """Each rule of drafting_rules.md by its name, with any rule it takes in."""
    found = {name: text.strip() for name, text in PART.findall(_read(RULES))}
    return {name: BLANK.sub(lambda blank: found.get(blank[1], blank[0]), text) for name, text in found.items()}


def template(name: str) -> str:
    """A prompt with the shared rules in it, and the caller's blanks still to fill."""
    shared = rules()
    return BLANK.sub(lambda blank: shared.get(blank[1], blank[0]), _read(name))


def fill(name: str, text: str | None = None, **blanks: str) -> str:
    """A prompt with every blank filled, `text` in place of the file's own when the caller has changed it. What goes in
    a blank is never searched for another, except {letter_section}, which is Pyrite's own."""
    text = template(name) if text is None else text
    if "letter_section" in blanks:
        text = text.replace("{letter_section}", blanks["letter_section"])
    left = sorted(set(BLANK.findall(text)) - set(blanks))
    if left:
        raise ClaudeFailed(f"Pyrite's own instructions for this run ({name}) have a blank it doesn't fill: {{{left[0]}}}. Claude wasn't "
                           "started. An update may have been going on, so try again, or run `pyrite update`.")
    return BLANK.sub(lambda blank: blanks[blank[1]], text)


def letter_section(wanted: bool = True) -> str:
    """tailor.md's section on the letter, or nothing when letters are turned off."""
    if not wanted:
        return ""
    return f"## `{{folder}}/cover-letter.md`\n\nFollow the model letter: same header, today's date, {rules().get('letter', '{letter}')}\n\n"
