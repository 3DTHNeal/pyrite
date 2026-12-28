"""Unsupported claims. A claim the sources say isn't true is blocked wherever a draft makes it, and a sentence may name
one only to deny it: "I have not led that". A negative that praises the record ("never missed an X audit"), or one that
says the opposite of what it seems to ("no stranger to X"), denies nothing.

Each unsupported claim is found by a pattern. The patterns, and the words that open a denial (`disclaimers`), are
written by a person beside the fact bank, so the rules and the facts are reviewed together. `mentions` finds a pattern in
a text, a percentage in either being the same however it's written: 35%, 35 percent, 35-percent, 35 per cent or 35 pct.
"""
import re
from dataclasses import dataclass
from typing import Any

from .text import matchable

# A negative only disclaims what follows it in the same clause. "Not only" is no negative at all, and neither is one
# that praises the record: "never failed an X audit", "not a single X finding", "without a single X nonconformance".
# Nor is one that says the opposite of what it seems to: "no stranger to X", "not new to X", "no shortage of X",
# "without question", or two that cancel, as in "not a day went by without X".
NOT_A_NEGATIVE = re.compile(
    r"(?:\b(?:not|no|never|without)|n['’]t)\s+(?:only|just|merely|less|fewer|a\s+single|fail\w*|miss\w*|lost|los[ei]\w*"
    r"|stranger|new|shortage|lack|far|question|doubt|exception|equal|peer|rival|unfamiliar)\b"
    r"|\b(?:not|no|never|hardly|rarely)\b[^;,:()]{0,60}?\bwithout\b",
    re.I,
)
# Punctuation and joining words start a new clause, so "With no added headcount, cut defects by 83%" denies nothing.
# So does a new subject: in "With no budget I led X" the negative is about the budget, not X.
CLAUSE_BREAK = re.compile(
    r"[;,:()]|\s[-–]\s|—|\b(?:but|however|although|though|whereas|while|and|after|before|when|which|who|where|since|because|then"
    r"|I|we)\b",
    re.I,
)
# A denial sits right before the claim it denies: "I have not yet worked under X", "no X experience".
# A negative further back is about something else: "Never missed a milestone leading X" is a claim of X.
DENIAL_REACH = 3
FIRST_PERSON_DENIAL = re.compile(
    r"\bI\s+(?:have|had|do|did|am|was|would|could|can|will)\s+(?:not|never)\b|\bI\s+have\s+yet\s+to\b|\bI\s+never\b"
    r"|\bI\s+(?:haven|hadn|don|didn|wasn|couldn|wouldn|won|can)['’]t\b|\bI['’]ve\s+(?:not|never)\b"
)
# A first-person denial after the claim counts only when it points back at it: "...and I have not done it", "...I haven't."
# "Led X, and I never missed a deadline" denies the deadline, not X.
REFERS_BACK = re.compile(r"(?:\s+[\w'’]+){0,4}?\s+(?:it|that|this|them|one|so|either|any|yet)\b|\W*$", re.I)
# Some negatives that point back are praise, not denial: "I led X, and I could not be prouder of it", "...never missed one",
# "...never regretted it", and anything in the would-have form: "I couldn't have done it alone".
PRAISE = re.compile(
    r"\b(?:be|prouder|happier|better|more|enough|wait|forg[eo]t\w*|regret\w*|chang\w*|stop\w*|miss\w*|say|imagine|believe|"
    r"recommend|overstate|thank|trade|resist|want|ask|lov\w*|enjoy\w*|tire[ds]?|tiring|have\s+(?:been|done|\w+ed|\w+en))\b",
    re.I,
)
# How far either side of a claim the denial check reads. A denial sits within a few words of what it denies, and reading
# the whole sentence for every claim in it takes time that grows with the square of its length.
DENIAL_WINDOW = 300
# A claim the sentence puts in someone else's mouth isn't yours: "Your posting lists X as a plus, and I have not worked
# under Y".
ATTRIBUTED = re.compile(
    r"\b(?:posting|role|job|position|description|you|your)\b[^.;]{0,60}?"
    r"\b(?:lists?|asks?|requires?|mentions?|wants?|calls?|prefers?|names?|includes?|needs?)\b(?:\W+\w+){0,3}?\W*$",
    re.I,
)
SENTENCE = re.compile(r"(?<=[.!?])\s+|\n")


# A percent sign or its word after a number, in digits or in words, and what joins them. "35 percentage points" and the
# escape in an address, 35%20, are neither. The word may stand on the next line.
PERCENT = re.compile(r"(?<=[\w+)])(?P<gap>[^\S\n]*(?:[-\u2010\u2011\n][^\S\n]*)?)(?:%(?![\w%])|(?:percent|per[^\S\n]?cent|per-cent|pct)\b)", re.I)
# Every way it's written, each of which a pattern may have been.
PERCENT_WRITTEN = ("%", " %", " percent", "-percent", "percent", " per cent", "-per-cent", " per-cent", "-per cent", " pct", "-pct", "pct")


@dataclass(frozen=True)
class Mention:
    """Where a text says what a pattern looks for: text[start:end], in the text's own words. It answers `start`, `end`,
    `span` and `group` as the match of a regular expression does, but has no groups besides the whole."""
    text: str
    at: tuple[int, int]

    def start(self) -> int:
        return self.at[0]

    def end(self) -> int:
        return self.at[1]

    def span(self) -> tuple[int, int]:
        return self.at

    def group(self, number: int = 0) -> str:
        if number:
            raise IndexError("a mention has no groups")
        return self.text[self.at[0]:self.at[1]]


# An exception a pattern makes: a lookahead or lookbehind that mustn't match, or a bracket of characters that mustn't stand
# there. One that names a percentage says which figure the pattern lets by.
_NAMES_PERCENT = re.compile(r"%|per[^)|]{0,8}cent|pct", re.I)


def _without_exceptions(pattern: re.Pattern[str]) -> re.Pattern[str] | None:
    r"""A pattern with every exception it makes for a percentage let through, or None if it makes none. `uptime by
    (?!12%)\d+%` gives one that finds "uptime by 12%" too, so where only this one finds something, the pattern refused it."""
    said = pattern.pattern
    if not any(begins in said for begins in ("(?!", "(?<!", "[^")):
        return None
    pieces: list[str] = []
    opened: list[int | None] = []  # For each bracket still open, the piece an exception began at, or None for any other.
    at, changed = 0, False
    while at < len(said):
        if said[at] == "\\":
            pieces.append(said[at:at + 2])
            at += 2
        elif said[at] == "[":
            # A "]" straight after the bracket, or after its "^", is one of its characters.
            close = at + (2 if said[at + 1:at + 2] == "^" else 1)
            close += said[close:close + 1] == "]"
            while close < len(said) and said[close] != "]":
                close += 2 if said[close] == "\\" else 1
            chars = said[at:close + 1]
            refuses = chars.startswith("[^") and "%" in chars
            changed |= refuses
            pieces.append(f"(?:{chars}|%)" if refuses else chars)
            at = close + 1
        elif said[at] == "(":
            begins = said.startswith(("(?!", "(?<!"), at)
            opened.append(len(pieces) if begins else None)
            size = said.index("!", at) + 1 - at if begins else 1
            pieces.append(said[at:at + size])
            at += size
        elif said[at] == ")" and opened:
            began = opened.pop()
            pieces.append(")")
            if began is not None and _NAMES_PERCENT.search("".join(pieces[began:])):
                # Looked for the other way round, or not at all, so it always holds and its groups keep their numbers.
                pieces[began] = "(?:" + pieces[began].replace("!", "=")
                pieces.append("|)")
                changed = True
            at += 1
        else:
            pieces.append(said[at])
            at += 1
    if not changed:
        return None
    try:
        return re.compile("".join(pieces), pattern.flags)
    except re.error:  # Such as a group that only its exception opened. The pattern is read as making none.
        return None


def mentions(pattern: str | re.Pattern[str], text: str) -> list[Mention]:
    """Each place a text says what a pattern looks for, in the order they stand. A pattern given as text is read in any
    case, and a compiled one with its own flags.

    What `re.finditer` finds in the text as written is always among them. A text with a percentage is also read with it
    written every other way (`PERCENT_WRITTEN`), so a pattern with `35%` finds "35 percent" and "35-percent", and one
    with `35 percent` finds "35%". What's found so counts only if it takes in a percentage, so a pattern for 12 that
    mustn't be 12% finds nothing in "12 percent", and only if it isn't within what was found already. Nor does it count
    where the pattern makes an exception that refuses the same place written another way: `uptime by (?!12%)\\d+` lets
    12% by however it's written. A mention is always a stretch of the text given and never of a copy, so the text can be
    cut or marked by it."""
    looked_for = re.compile(pattern, re.I) if isinstance(pattern, str) else pattern
    found = [match.span() for match in looked_for.finditer(text)]
    percents = list(PERCENT.finditer(text))
    if percents:
        respelled = [_found_written(looked_for, text, percents, written) for written in PERCENT_WRITTEN]
        refused: set[int] = set()  # Where the pattern would start but for its exception.
        if any(respelled) and (lenient := _without_exceptions(looked_for)) is not None:
            for written, spans in zip(PERCENT_WRITTEN, respelled, strict=True):
                stands = [False] * len(text)
                for start, end in spans:
                    stands[start:end] = [True] * (end - start)
                for start, end in _found_written(lenient, text, percents, written):
                    if not any(stands[start:end]):
                        refused.add(start)
        known = set(found)
        taken = {at for start, end in found for at in range(start, end)}
        for start, end in (span for spans in respelled for span in spans):
            if (start, end) not in known and start not in refused and not all(at in taken for at in range(start, end)):
                known.add((start, end))
                found.append((start, end))
                taken.update(range(start, end))
    return [Mention(text, span) for span in sorted(found)]


def _found_written(pattern: re.Pattern[str], text: str, percents: list[re.Match[str]], written: str) -> list[tuple[int, int]]:
    """Where a pattern is found in the text with each percentage written one way, as places in the text itself: each
    match that takes in the sign or word of a percentage, from its first character to its last."""
    pieces: list[str] = []
    # For each percentage, where it stands in the copy, where its word or sign does, and where it stands in the text.
    swaps: list[tuple[int, int, int, re.Match[str]]] = []
    last = length = 0
    for percent in percents:
        pieces += [text[last:percent.start()], written]
        start = length + percent.start() - last
        length = start + len(written)
        swaps.append((start, start + len(written) - len(written.lstrip(" -")), length, percent))
        last = percent.end()
    pieces.append(text[last:])

    found = []
    at = 0  # The first percentage that doesn't end before the match, which only moves on: matches come in order.
    for match in pattern.finditer("".join(pieces)):
        while at < len(swaps) and swaps[at][2] <= match.start():
            at += 1
        upto = at
        while upto < len(swaps) and swaps[upto][1] < match.end():
            upto += 1
        if upto == at or match.end() == match.start():
            continue
        begins, word, _, first = swaps[at]
        _, _, ends, final = swaps[upto - 1]
        if match.start() >= begins:
            start = first.end("gap") if match.start() >= word else first.start()
        else:
            start = first.start() - (begins - match.start())
        end = final.end() + max(0, match.end() - ends)
        found.append((start, min(end, percents[upto].start()) if upto < len(percents) else end))
    return found


def either_side(sentence: str, match: re.Match[str] | Mention) -> tuple[str, str]:
    """The words before and after a claim that could deny it."""
    return sentence[max(0, match.start() - DENIAL_WINDOW):match.start()], sentence[match.end():match.end() + DENIAL_WINDOW]


def disclaimed(before: str, after: str, disclaimers: list[str]) -> bool:
    """Whether a sentence denies the claim it names.

    A negative counts when it leads up to the claim ("I have not led X"), or when the writer denies it in the
    first person afterwards ("the posting lists X, and I have not done it"). A stray negative later
    on denies nothing: "Led X with no delays" is still a claim.
    """
    clause = CLAUSE_BREAK.split(NOT_A_NEGATIVE.sub(" ", before))[-1]
    for pattern in disclaimers:
        for negative in re.finditer(pattern, clause, re.I):
            if len(clause[negative.end():].split()) <= DENIAL_REACH:
                return True
    denials = list(FIRST_PERSON_DENIAL.finditer(after))
    for denial in denials:
        back = REFERS_BACK.match(after, denial.end())
        if back and not PRAISE.search(back.group(0)):
            return True
    # A claim the sentence puts in another's mouth needs only a denial of your own after it, of anything, so long
    # as it is one: "the posting asks for X, and I have never missed an audit leading it" is praise, and claims X.
    plain = [denial for denial in denials if not PRAISE.search(" ".join(after[denial.end():].split()[:4]))]
    return bool(plain) and ATTRIBUTED.search(before) is not None


def unsupported(text: str, patterns: list[str], disclaimers: list[str], label: str) -> tuple[list[str], list[str]]:
    """Errors for unsupported claims, and the exact words of the claims that were properly disclaimed."""
    errors, denied = [], []
    for sentence in SENTENCE.split(text):
        claimed = False
        # Every mention counts, not just the first: "I have not worked under X, but led X audits" claims X.
        for match in (m for pattern in patterns for m in mentions(pattern, sentence)):
            if disclaimed(*either_side(sentence, match), disclaimers):
                denied.append(match.group(0))
            else:
                claimed = True
        if claimed:
            errors.append(f"{label} makes an unsupported claim: {sentence.strip()[:140]!r}")
    return errors, denied


def explain(sentence: str, forbidden: list[str], patterns: list[str], disclaimers: list[str]) -> dict[str, Any]:
    """How the confidential and unsupported checks read one piece of text: the text as the checks see it, and each
    match in it as never (confidential), claim (unsupported and claimed) or denied (unsupported, but the sentence denies
    it). It uses the same patterns, found by `mentions`, and the same reading of a denial as a draft's check, so a
    sentence that passes here passes there."""
    text = matchable(sentence)
    hits: list[dict[str, Any]] = []
    for pattern in forbidden:
        hits += [{"start": m.start(), "end": m.end(), "kind": "never", "pattern": pattern}
                 for m in mentions(pattern, text) if m.end() > m.start()]
    at = 0
    for part in SENTENCE.split(text):
        at = text.index(part, at)
        for pattern in patterns:
            for m in mentions(pattern, part):
                if m.end() == m.start():
                    continue
                denied = disclaimed(*either_side(part, m), disclaimers)
                hits.append({"start": at + m.start(), "end": at + m.end(), "kind": "denied" if denied else "claim",
                             "pattern": pattern})
        at += len(part)
    hits.sort(key=lambda hit: (hit["start"], -hit["end"]))
    # A mention within another of the same pattern is the same claim, found in another spelling, unless one of them is denied.
    ends: dict[tuple[str, str], int] = {}
    marked = []
    for hit in hits:
        same = (hit["kind"], hit["pattern"])
        if hit["end"] > ends.get(same, -1):
            marked.append(hit)
            ends[same] = hit["end"]
    hits = marked
    return {"text": text, "hits": hits, "blocked": any(hit["kind"] != "denied" for hit in hits)}
