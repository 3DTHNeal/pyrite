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

The reason of any verdict, the line on every card, is held to less (#873), since it speaks of the job as much as of you:
"a backend role in Go and Kubernetes" claims neither, and check_advice held back 48 of 80 honest reasons written to try
it. So it's read as private notes are (checks.check_brief): no name under "Do not use", nothing under "Unsupported" unless
it's denied, no number neither the fact bank nor the posting holds, no link. That held back 3 of the 80. A tool only the
posting names isn't caught, so the page doesn't call a reason checked. One that fails is kept as it was written, and
REASON_HELD is shown in its place wherever it would be shown or repeated.

It also lists the keywords under [scoring] that the fact bank doesn't hold, as "not found as written in your fact bank:
manage a team", in Why it ranks here. A singular counts for its plural, and a plural for its singular.
Score is what you asked for, so its arithmetic doesn't change: this only shows which of its points your record doesn't
back.
"""
import json
import re
from typing import Any

from assay import seal
from assay.factbank import claimable, uncommented, unsupported_claims, without_contact

from . import checks
from . import confirmed as confirmations
from . import score as scoring
from .store import ROOT, UnreadableFile, shorten, source_text
from .util import PER_POSTING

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


REASON_HELD = "Claude's reason was held back: it says something your facts don't."
# How a verdict's own line on the timeline opens, before its reason.
_VERDICT_LINE = re.compile(r"Triage(?: \w+)?: ")
# Figures a reason may take from Pyrite's own markings, "22 miles from home" and "up for 120 days", and "half of the job",
# which measures the job. None says anything of your record, and neither source holds them.
_NOT_YOURS = re.compile(r"\b\d[\d,.]*\s+(?:miles?|days?)\b|\bhalf\s+of\s+(?:it|this|(?:the|this)\s+(?:job|role|work|posting))\b", re.I)
# Whether each reason passed, by the reason and the job it's of: under the rules alone, which few edits of yours change,
# and with your sources and the posting read too, for the few that need one to vouch for a number. Each beside what it was
# judged by, and dropped when that changes.
_by_rules: tuple[str, dict[tuple[str, ...], bool]] = ("", {})
_by_sources: tuple[str, dict[tuple[str, ...], bool]] = ("", {})


def verdict_line(fit: str, reason: str) -> str:
    """A verdict as the timeline keeps it. A skip is on the job's move to passed, which says that much itself."""
    return f"Triage: {reason}" if fit == "skip" else f"Triage {fit}: {reason}"


def _kept(kept: tuple[str, dict[tuple[str, ...], bool]], judged_by: Any) -> tuple[str, dict[tuple[str, ...], bool]]:
    """What's remembered, when it was judged by the same as now, or else nothing yet."""
    now = seal.value_digest(judged_by)
    return kept if kept[0] == now and len(kept[1]) <= PER_POSTING else (now, {})


def _words(line: str) -> set[str]:
    """A line's numbers, and its words but the shortest, by which it may be the one that vouches for another's."""
    return set(re.findall(r"\d+|[^\W\d_]{4,}", line.lower()))


class Reasons:
    """The one reader of what a verdict said: its reason, or REASON_HELD where that fails against the fact bank as it is
    now (#873). Make one for each page or command, since it reads your sources once. What passed is remembered, as the
    page asks for every job's each time."""

    def __init__(self, cfg: dict[str, Any]) -> None:
        global _by_rules, _by_sources
        self.cfg = cfg
        try:
            self.sources = checks._read_sources(cfg)
            self.lines = [(line, _words(line)) for line in checks.without_contact(self.sources).splitlines()]
            self.names, self.unsupported = checks.blocked_patterns(cfg), checks.unsupported_text(cfg)
        except UnreadableFile:
            self.readable = False  # Nothing vouches for a reason while a source can't be read.
            return
        self.readable = True
        rules = [cfg["guard"], self.names, self.unsupported]
        _by_rules, _by_sources = _kept(_by_rules, rules), _kept(_by_sources, [rules, self.sources])
        self.by_rules, self.by_sources = _by_rules[1], _by_sources[1]

    def _passes(self, reason: str, company: str, title: str, sources: str = "", posting: str = "") -> bool:
        text = checks.matchable(reason)
        if any(re.search(pattern, text, re.I) for pattern, _ in self.names) or checks.link(text, checks.own_links(sources)):
            return False
        # A clause that only says what the posting asks for, as "but the posting requires safety certification", claims
        # nothing. The space first keeps a reason that opens with a mark from reading as a heading, which isn't read.
        yours = f" {_NOT_YOURS.sub(' ', checks._posting_clauses(text))}"
        return not (checks.check_brief(yours, self.cfg, sources, company, title, posting)[0]
                    or checks.unsupported_warnings([yours], self.unsupported, "Reason", lambda said: said,
                                                   checks.disclaimer_patterns(self.cfg["guard"]), []))

    def _shown(self, job: Any, reason: str) -> str:
        if not self.readable:
            return REASON_HELD
        company, title, posting = (job[key] or "" for key in ("company", "title", "description"))
        key = (reason, company, title, seal.value_digest(posting))
        try:
            if key not in self.by_rules:
                self.by_rules[key] = self._passes(reason, company, title)
            # The sources and the posting only ever clear a number or a link, and reading them takes most of a check's time.
            # So a reason is read without them, then with the lines that share a word with it, then with all of them.
            if not self.by_rules[key] and key not in self.by_sources:
                words = _words(reason)
                near = ("\n".join(line for line, has in self.lines if has & words),
                        "\n".join(line for line in posting.splitlines() if _words(line) & words))
                self.by_sources[key] = (self._passes(reason, company, title, *near)
                                        or self._passes(reason, company, title, self.sources, posting))
        except (UnreadableFile, re.error):
            return REASON_HELD
        return reason if self.by_rules[key] or self.by_sources[key] else REASON_HELD

    def of(self, job: Any) -> str:
        """The reason of a job's verdict, as it's shown. `job` is its row, whose posting the check reads."""
        return self._shown(job, job["fit_reason"]) if (job["fit_reason"] or "").strip() else ""

    def line(self, job: Any, detail: str | None) -> str:
        """A line of a job's timeline as it's shown: a verdict's with its reason held to the same, any other as it is."""
        opens = _VERDICT_LINE.match(detail or "")
        return f"{opens[0]}{self._shown(job, opens.string[opens.end():])}" if opens else detail or ""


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

