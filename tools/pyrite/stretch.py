"""What a stretch is missing, and what you could honestly say about it (#579).

Most good targets of someone changing careers are stretches, and "worth one try" doesn't say whether to spend the try or
what to say. So the judging run Pyrite already makes says, for a stretch, what the posting asks for that the fact bank
doesn't hold, the lines under "Unsupported" that touches, up to three fact-bank lines closest to the gap and whether it's
worth the try. No extra Claude call.

None of it is shown on trust, and it's held to the fact bank as it is when the page asks, not when Claude judged: a
quoted line must be a whole line of facts.md as written, outside "Do not use", "Unsupported", the contact details and
"Confirmed lines", which are no source, and a fact line under a heading, not the file's opening prose or a role and its
dates. An Unsupported line must be one. Claude's own sentences, the gap and whether it's worth it, are shown as
checked, so they're held to what a draft is (checks.check_advice), not a private brief: no term or number the record
doesn't hold, a term only the posting holds only where the sentence denies it, nothing a line under "Unsupported" names
unless it's denied, no name under "Do not use", no link. One that fails isn't shown, and the page says which was held
back.

It also lists the keywords under [scoring] that the fact bank doesn't hold, as "not found as written in your fact bank:
manage a team", in Why it ranks here. A singular counts for its plural, and a plural for its singular.
Score is what you asked for, so its arithmetic doesn't change: this only shows which of its points your record doesn't
back.
"""
import json
import re
from typing import Any

from assay.factbank import claimable, uncommented, unsupported_claims, without_contact

from . import checks
from . import confirmed as confirmations
from . import score as scoring
from .store import ROOT, UnreadableFile, shorten, source_text

FIELDS = ("gap", "unsupported", "lead_with", "worth")
# A sentence or two each. Longer is a runaway reply, cut to fit.
TEXT_LIMIT = 400
# The lines it quotes from the fact bank, and the Unsupported lines it names.
MOST_LINES = 3
UNSAFE_TEXT = re.compile(r"[\s\x00-\x1f\x7f-\x9f]+")
BULLET = re.compile(r"^\s*[-*+•]\s+")
BOLD = re.compile(r"\*\*(.+?)\*\*")
NOT_HELD = "not found as written in your fact bank"


def _text(value: Any) -> str:
    return shorten(UNSAFE_TEXT.sub(" ", value).strip(), TEXT_LIMIT) if isinstance(value, str) else ""


def _lines(value: Any) -> list[str]:
    lines = [_text(item) for item in value] if isinstance(value, list) else []
    return list(dict.fromkeys(line for line in lines if line))[:MOST_LINES * 2]


def from_reply(data: dict[str, Any]) -> dict[str, Any] | None:
    """The advice in a judging run's verdict, as kept with the job: text as text, lists as lists of text, each cut to
    size. None when it holds nothing. It's checked when it's shown, against the fact bank as it is then."""
    advice = {"gap": _text(data.get("gap")), "unsupported": _lines(data.get("unsupported")),
              "lead_with": _lines(data.get("lead_with")), "worth": _text(data.get("worth"))}
    return advice if any(advice.values()) else None


def _key(line: str) -> str:
    """A fact line as it's matched: no bullet, bold or trailing full stop, spacing made single. Otherwise as written."""
    return " ".join(BOLD.sub(r"\1", BULLET.sub("", line)).split()).rstrip(".").strip()


def _shown(line: str) -> str:
    return " ".join(BOLD.sub(r"\1", BULLET.sub("", line)).split())


# A role or an employer with its dates, as a timeline lists them: where you were, not something you did.
DATED = re.compile(r"\b(?:19|20)\d\d\s*[–—-]\s*(?:(?:19|20)\d\d|present|now|today)\b|"
                   r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+(?:19|20)\d\d\s*[–—-]", re.I)


def material(facts: str) -> dict[str, str]:
    """The fact bank's own lines a stretch may quote, by their key: each fact line it holds as true, without its id. A
    fact line is a bullet under a heading: not the file's opening prose, and not a role or an employer with its dates,
    which say where you were rather than what you did (r4 adversarial 7)."""
    held = claimable(without_contact(confirmations.without(facts)))
    found, headed = {}, False
    for row in held.splitlines():
        if row.lstrip().startswith("#"):
            headed = True
            continue
        if headed and BULLET.match(row) and not DATED.search(row) and _key(row):
            found[_key(row)] = _shown(row)
    return found


def _facts() -> str | None:
    """facts.md as it is, or None while it's there and can't be read: held to an empty one, nothing would be yours (#767)."""
    try:
        return source_text(ROOT / checks.FACTS_FILE)
    except UnreadableFile:
        return None


def reason_held(job: Any, reason: str, cfg: dict[str, Any]) -> str:
    """Why the reason Claude gave with a verdict isn't shown, or "" when it is (checks.check_reason). Asked once, as the
    verdict is saved, so no page waits on it (#873)."""
    facts = _facts()
    try:
        sources = checks._read_sources(cfg)
    except UnreadableFile as err:
        return str(err)
    if facts is None:
        return "facts.md can't be read."
    return " ".join(checks.check_reason(reason, cfg, sources, job["company"] or "", facts))


def advice(job: dict[str, Any], raw: str | None, cfg: dict[str, Any]) -> dict[str, Any] | None:
    """What's shown of a stretch's advice, held to the fact bank as it is now; None when there's none to show.

    `raw` is the job's kept advice, as from_reply() made it. `held_back` says that Claude wrote something that didn't pass
    the fact checks, so it isn't shown, and `held` names which of "gap" and "worth" it was. When nothing else is left to
    show, that alone is shown, so the page still says so (r4 adversarial 6)."""
    if job.get("fit") != "stretch" or not raw:
        return None
    try:
        kept = json.loads(raw)
    except ValueError:
        return None
    kept = from_reply(kept) if isinstance(kept, dict) else None
    if not kept:
        return None
    facts = _facts()
    try:
        sources = checks._read_sources(cfg)
    except UnreadableFile:
        return None  # Nothing can be held to them until they're readable, so nothing is shown.
    if facts is None:
        return None
    lines = material(facts)
    quotes = list(dict.fromkeys(lines[_key(line)] for line in kept["lead_with"] if _key(line) in lines))[:MOST_LINES]
    listed = {_key(line): line for line in unsupported_claims(facts)}
    unsupported = list(dict.fromkeys(listed[_key(line)] for line in kept["unsupported"] if _key(line) in listed))[:MOST_LINES]
    said = {}
    for name in ("gap", "worth"):
        text = kept[name]
        errors = checks.check_advice(text, cfg, sources, job.get("company") or "", job.get("title") or "",
                                     job.get("description") or "", facts) if text else []
        said[name] = "" if errors else text
    held = [name for name in ("gap", "worth") if kept[name] and not said[name]]
    shown = {**said, "unsupported": unsupported, "lead_with": quotes}
    if not any(shown.values()) and not held:
        return None
    return {**shown, "held_back": bool(held), "held": held}


# Words that end in s and aren't a plural, so taking it off makes another word: "news", "process", "bus", "analysis".
_NOT_A_PLURAL = re.compile(r"(?:ss|us|is|os)$|^news$")


def _forms(word: str) -> set[str]:
    """A word with its singular and its plural, so far as its spelling says. A form that isn't a word matches nothing."""
    forms = {word, f"{word}s"}
    if re.search(r"(?:[sxz]|ch|sh)$", word):
        forms.add(f"{word}es")
    if re.search(r"[^aeiou\W\d_]y$", word):
        forms.add(f"{word[:-1]}ies")
    if len(word) > 3 and word.endswith("s") and not _NOT_A_PLURAL.search(word):
        forms.add(word[:-1])
        if re.search(r"(?:[sxz]|ch|sh)es$", word):
            forms.add(word[:-2])
        if word.endswith("ies"):
            forms.add(f"{word[:-3]}y")
    return forms


def _held_in_another_form(said: str, held: str) -> bool:
    """Whether the fact bank has the posting's words with any of them singular for plural or the other way: "control"
    for "controls". Whole words, in the same order, since anything looser would vouch for what it doesn't say (#601)."""
    words = re.findall(r"[^\s-]+", said)
    if not words:
        return False
    each = ["(?:" + "|".join(re.escape(form) for form in sorted(_forms(word))) + ")" for word in words]
    return bool(re.search(r"(?<!\w)" + r"[\s-]+".join(each) + r"(?!\w)", held, re.I))


def unheld_keywords(job: dict[str, Any], cfg: dict[str, Any]) -> set[str]:
    """The posting's words, as the Score's reason shows them, for each keyword you listed that it matches and the fact
    bank doesn't hold anywhere it holds things as true, in the singular or the plural. A keyword whose pattern
    won't compile matches nothing."""
    body = f"{job.get('title') or ''}\n{job.get('description') or ''}"
    facts = _facts()
    if facts is None:
        return set()
    held = claimable(without_contact(confirmations.without(uncommented(facts))))
    words = set()
    for pattern, _ in cfg.get("scoring", {}).get("keywords", []):
        try:
            found = re.search(pattern, body, re.I)
            if found and not re.search(pattern, held, re.I):
                said = scoring._matched_words(found)
                if not _held_in_another_form(said, held):
                    words.add(said)
        except re.error:
            continue
    return words


def marked_reasons(reasons: list[str], unheld: set[str]) -> list[str]:
    """The Score's reasons as they are, then the listed keywords the fact bank doesn't hold, once for them all (#638)."""
    lead = f"{scoring.KEYWORDS_SAID} "
    listed = [word for reason in reasons if isinstance(reason, str) and reason.startswith(lead)
              for word in reason.partition(": ")[2].split(", ")]
    missing = [word for word in dict.fromkeys(listed) if word in unheld]
    return [*reasons, f"{NOT_HELD}: {', '.join(missing)}"] if missing else reasons

