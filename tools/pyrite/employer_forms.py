"""The wordings an answer may name the employer in (#744).

An answer is typed into the employer's own form, so "I have run Contoso for years" to Contoso is as likely a false claim
as any, and the name of the company applied to is no evidence for it. It clears only inside the wordings below, which
say you want the job. This list is closed, and it doesn't grow: an honest line outside it blocks and is reworded, and the
prompt and the error both give these wordings from here."""
import re

from assay.terms import WORD, known_term

# The space between two words: on one line or across one line break, never across a blank line.
_GAP = r"(?:[ \t]*\n[ \t]*|[ \t]+)"
# Each wording as it's shown, "{}" standing for the employer, and the pattern that must come right before the name. The
# job's whole title may stand before "role", since it's set aside before this is read.
FORMS: tuple[tuple[str, str], ...] = (
    ("want, would like or hope to join, work at or work for {}",
     r"(?:\b(?:want|would like|hope)|['’]d like) to (?:join|work at|work for) "),
    ("the, this or your role at {}", r"\b(?:[Tt]he|[Tt]his|[Yy]our) role at "),
    ("apply to {}", r"\b[Aa]pply to "),
    ('"Why {}" to open a sentence', r"(?:^|(?<=[.!?]\s))\s*Why "),
)
NAME_WORDS = 6  # As much of a long name as is read.
THE = re.compile(r"\A\s*the\s+(?=\S)", re.I)


def wordings(company: str) -> str:
    """The whole list with this employer in it, as the prompt and the error show it."""
    said = [shown.format(company) for shown, _ in FORMS]
    return "; ".join(said[:-1]) + f"; or {said[-1]}"


def _name(company: str) -> str:
    """A pattern for the employer's name, whole or cut short after any of its words: "Contoso", "Contoso Data" and
    "Contoso Data, Inc" for "Contoso Data, Inc.". A "The" that opens it is left off."""
    words = [word.strip(",;.") for word in THE.sub("", company).split()[:NAME_WORDS]]
    pattern = ""
    for word in reversed([word for word in words if word]):
        pattern = rf"{re.escape(word)}(?:,?{_GAP}{pattern})?(?!\w)" if pattern else rf"{re.escape(word)}(?!\w)"
    return pattern


def _blanked(text: str, spans: list[tuple[int, int]]) -> str:
    """The text with these spans blanked out, its line breaks kept, so every row stays the row it was."""
    for start, end in sorted(spans, reverse=True):
        text = text[:start] + " " + "\n" * text.count("\n", start, end) + text[end:]
    return text


def clear(text: str, company: str) -> str:
    """The text with the employer's name blanked out inside each wording on the list, and only there: the same name later
    in the sentence stays, to be judged."""
    name = _name(company)
    if not name:
        return text
    the = rf"(?:[Tt]he{_GAP})?" if THE.match(company) else ""
    found = (re.finditer(rf"(?m:{before.replace(' ', _GAP)}){the}(?P<name>(?i:{name}))", text) for _, before in FORMS)
    return _blanked(text, [match.span("name") for matches in found for match in matches])


def named(text: str, company: str, core: str, sources: str, known: set[str]) -> tuple[dict[str, list[int]], str]:
    """Where the text still names the employer: each name as written with the rows it's on, and the text without them. `core` is the name
    without its legal suffix, and `known` the words the sources use. A name the sources give is yours to use, and a word
    in lowercase is no name, unless the employer writes its own that way."""
    name, whole = _name(company), THE.sub("", core).split()
    if not name or not whole or re.search(rf"(?<!\w){_GAP.join(map(re.escape, whole))}(?!\w)", sources, re.I):
        return {}, text
    found: dict[str, list[int]] = {}
    spans = []
    for match in re.finditer(rf"(?<!\w)(?i:{name})", text):
        said = " ".join(match.group(0).split())
        if said.islower() and not company.islower():
            continue
        words = WORD.findall(said)
        # A longer name can be made of words the sources use, and still be no one they name.
        if words and all(known_term(word.lower().strip("+"), known) for word in words) and not (
                len(whole) > 1 and len(said.split()) >= len(whole)):
            continue
        spans.append(match.span())
        row = text.count("\n", 0, match.start())
        if row not in found.setdefault(said, []):
            found[said].append(row)
    return found, _blanked(text, spans)
