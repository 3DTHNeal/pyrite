"""The wordings an answer may name the employer in (#744).

An answer is typed into the employer's own form, so "I have run Contoso for years" to Contoso is as likely a false claim
as any, and the name of the company applied to is no evidence for it. It clears only inside the wordings below, which
say you want the job. This list is closed, and it doesn't grow: an honest line outside it blocks and is reworded, and the
prompt and the error both give these wordings from here."""
import re

from assay.terms import WORD, known_term

# The space between two words: on one line or across one line break, never across a blank line.
_GAP = r"(?:[ \t]*\n[ \t]*|[ \t]+)"
# What may stand right after the name. Inside a wording on the list the name can still open a claim, as in "the role at
# Contoso I held" or "work at Contoso again", so each wording ends in one of these: the end of the sentence or a possessive,
# a word that goes on to why, or for the role, a verb in the present, which says what the job is and not what it was. In
# these patterns, as in FORMS, a space stands for _GAP.
_END = r"(?:\s*\Z|[^\S\n]*\n[^\S\n]*(?:\n|[^\w\s])|[^\S\n]+[^\w\s]|['’]s\b|(?![-,'’])[^\w\s]|['’](?!\w))"
_WHY = r" (?:and|but|or|because|since|after|so|to|as (?:an?|the|my))\b(?! \d)"
_WISH = rf"(?={_END}|,|{_WHY}| (?:in|for|where)\b(?! \d))"
_NOW = r" (?:would|will|can|could|may|might|(?!was\b|has\b)[a-z]+s)\b"
# Said of yourself later in the sentence, "Why Contoso" is a claim: "Why Contoso fails is something I solved".
_NOT_YOURS = r"(?=\s*(?::|[–—-]\s))|(?!(?:[^.!?\n]|\n(?![^\S\n]*\n)){0,300}\b(?:I|me|my|mine|we|us|our|ours)\b)"
# What says you've used or worked at something, right before it, and what may stand right after it.
_USED = (r"\b(?:[Ii]|[Ww]e)(?:['’]ve| have)?(?: (?!not\b|never\b|would\b|will\b|could\b|can\b|may\b|might\b|to\b)[a-z]+)? "
         r"(?:use[ds]?|r[au]n|operated?|deployed|administered|maintained|managed|supported|tuned|programmed|built(?: on)?|work(?:ed|s)? (?:with|on|at|in|for))")
_THEN = (r"(?=\s*(?:[.,;:!?)]|\Z)| (?:for|in|at|on|since|until|from|every|daily|today|now|and|but|before|after|when|while|as|because|there|myself)\b)")
# Asked as "Why Contoso?", the next sentence is about Contoso, so "I ran it for years" says you ran Contoso.
_THEN_CLAIMED = (rf"(?!['\"”’)*]{{0,3}}\?['\"”’)*]{{0,3}} (?:(?:Because|Since|Well|Simple|Simply|Easy)\b[,:.]? )?"
                 rf"(?:{_USED} (?:it|them)\b{_THEN}|I(?:['’]ve| have)? worked there\b))")
_OPENS = r"(?:^|(?<=[.!?]\s))[^\S\n]*(?:[-*•][^\S\n]+)?"
# Each wording as it's shown, "{}" standing for the employer, the pattern that must come right before the name, and the one
# that must come right after. The job's whole title may stand before "role", since it's set aside before this is read.
FORMS: tuple[tuple[str, str, str], ...] = (
    ("I want, would like or hope to join, work at or work for {}",
     r"(?:\b(?:I(?: [a-z]+)?|and) (?:want|would like|hope)|\bI['’]d like) to (?:join|work at|work for) ",
     _WISH),
    ("the, this or your role at {}, in the present tense",
     rf"(?:(?:{_OPENS}(?:The|This)|\b(?:interested in|about|for|to|want|(?!was\b|has\b)[a-z]+s) (?:the|this))|\b[Yy]our) role at ",
     rf"(?={_END}|, I\b|,?{_WHY}|{_NOW})"),
    ("to apply to {}", r"\bto apply to ", _WISH),
    ('"Why {}" to open a sentence, with nothing about yourself in it', rf"{_OPENS}Why ", rf"{_THEN_CLAIMED}(?:{_NOT_YOURS})"),
)
NAME_WORDS = 20  # As much of a long name as is read.
# Words that open many a sentence whatever they name, for an employer such as First Solar or When I Work.
ORDINARY = frozenset({
    "a", "after", "all", "an", "and", "another", "any", "applied", "as", "at", "before", "best", "both", "but",
    "by", "during", "each", "every", "few", "first", "for", "from", "general", "here", "how", "if", "in", "indeed",
    "it", "its", "last", "many", "most", "my", "new", "next", "no", "now", "of", "on", "once", "one", "open", "our",
    "over", "since", "so", "some", "still", "that", "then", "there", "these", "they", "this", "those", "three",
    "to", "two", "under", "until", "we", "what", "when", "where", "which", "while", "who", "why", "with", "you",
    "your",
})
_HEAD = re.compile(r"(?:\A|\n|[.!?:]\W{0,3}\s)[\W_]{0,8}\Z")
THE = re.compile(r"\A\s*the\s+(?=\S)", re.I)


def wordings(company: str) -> str:
    """The whole list with this employer in it, and what may follow the name, as the prompt and the error show it."""
    said = [shown.format(company) for shown, *_ in FORMS]
    return "; ".join(said[:-1]) + f'; or {said[-1]}. After the name, end the sentence or go on with "and", "because" or "so"'


def _spelled(word: str) -> str:
    """A pattern for one word of a name, with either apostrophe wherever it has one."""
    return re.sub("['’]", "['’]", re.escape(word))


def _name(company: str) -> str:
    """A pattern for the employer's name, whole or cut short after any of its words: "Contoso", "Contoso Data" and
    "Contoso Data, Inc" for "Contoso Data, Inc.". A "The" that opens it is left off."""
    words = [word.strip(",;.") for word in THE.sub("", company).split()[:NAME_WORDS]]
    pattern = ""
    for word in reversed([word for word in words if word]):
        pattern = rf"{_spelled(word)}(?:,?{_GAP}{pattern})?(?!\w)" if pattern else rf"{_spelled(word)}(?!\w)"
    return pattern


def _blanked(text: str, spans: list[tuple[int, int]]) -> str:
    """The text with these spans blanked out, its line breaks kept, so every row stays the row it was."""
    kept, at = [], 0
    for start, end in sorted(set(spans)):
        kept += [text[at:start], " " + "\n" * text.count("\n", start, end)]
        at = end
    return "".join([*kept, text[at:]])


def clear(text: str, company: str) -> str:
    """The text with the employer's name blanked out inside each wording on the list, and only there: the same name later
    in the sentence stays, to be judged."""
    name = _name(company)
    if not name:
        return text
    the = rf"(?:[Tt]he{_GAP})?" if THE.match(company) else ""
    found = (re.finditer(rf"(?m:{before.replace(' ', _GAP)}){the}(?P<name>(?i:{name})){after.replace(' ', _GAP)}", text)
             for _, before, after in FORMS)
    return _blanked(text, [match.span("name") for matches in found for match in matches])


_USED_LOWER = re.compile(rf"{_USED} \Z".replace(" ", _GAP))
_AFTER_LOWER = re.compile(_THEN.replace(" ", _GAP))


LONG_NAME = 7  # A shorter name of one word in lowercase is as likely the everyday word: go, rust, scale, launch.


def _used_in_lowercase(text: str, match: re.Match[str], whole: list[str]) -> bool:
    """Whether the employer's name in lowercase, "contoso" for Contoso, is still its name: all of it, and right after what
    says you've used or worked at a thing. Elsewhere such a word is an ordinary one, as "target" is to Target."""
    said = [word.strip(",") for word in match.group(0).split()]
    return (said == [word.lower().strip(",;.") for word in whole] and not set(said) <= ORDINARY
            and bool(_USED_LOWER.search(text[max(0, match.start() - 60):match.start()]) and _AFTER_LOWER.match(text, match.end())))


def _opens_with(text: str, match: re.Match[str], whole: list[str]) -> bool:
    """Whether what reads as the employer's name is only the ordinary word its sentence opens with, as "First" does for
    First Solar. A whole name of one word, such as Indeed, is that only before a comma."""
    words = match.group(0).split()
    if words[0].lower() not in ORDINARY or not _HEAD.search(text[max(0, match.start() - 16):match.start()]):
        return False
    if len(whole) == 1:
        return text[match.end():match.end() + 1] == ","
    return all(word.islower() or word.lower().strip(",") in ORDINARY | {"i"} for word in words[1:])


def named(text: str, company: str, core: str, sources: str, known: set[str],
          unsure_out: list[str] | None = None) -> tuple[dict[str, list[int]], str]:
    """Where the text still names the employer: each name as written with the rows it's on, and the text without them. `core` is the name
    without its legal suffix, and `known` the words the sources use. A name the sources give is yours to use, and a word
    in lowercase is no name, unless the employer writes its own that way or you say you've used it. Nor is an ordinary word that opens a sentence,
    which is left in lowercase, so no later check takes it for the posting's name either. A short name in lowercase that you say
    you've used is as likely the word, "I worked at scale" to Scale, so it stays in the text, and unsure_out, when given, gains it."""
    name, whole = _name(company), THE.sub("", core).split()
    if not name or not whole or re.search(rf"(?<!\w){_GAP.join(map(_spelled, whole))}(?!\w)", sources, re.I):
        return {}, text
    found: dict[str, list[int]] = {}
    spans = []
    row = at = 0
    text = re.sub(rf"(?<!\w)(?i:{name})", lambda match: match.group(0).lower() if _opens_with(text, match, whole) else match.group(0), text)
    for match in re.finditer(rf"(?<!\w)(?i:{name})", text):
        row, at = row + text.count("\n", at, match.start()), match.start()  # Counted on, not again from the top.
        said = " ".join(match.group(0).split())
        if said.islower() and not company.islower() and not _used_in_lowercase(text, match, whole):
            continue
        words = WORD.findall(said)
        # A longer name can be made of words the sources use, and still be no one they name.
        if words and all(known_term(word.lower().strip("+"), known) for word in words) and not (
                len(whole) > 1 and len(said.split()) >= len(whole)):
            continue
        if said.islower() and not company.islower() and len(whole) == 1 and len(said) < LONG_NAME:
            if unsure_out is not None and said not in unsure_out:
                unsure_out.append(said)
            continue
        spans.append(match.span())
        if row not in found.setdefault(said, []):
            found[said].append(row)
    return found, _blanked(text, spans)
