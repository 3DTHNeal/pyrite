"""The gaps that keep coming up: requirements the drafts keep calling gaps, ranked, as questions for the candidate.

A candidate may have done something they never thought to put in their fact bank, and then every draft that meets
that requirement says there's no experience of it. Each application's notes.md has a numbered "Gaps to prepare for"
list, written by the tailoring run. This reads those lists, groups the gaps that name the same requirement, and ranks
the groups by how many applications raised them, so the candidate can answer the ones that keep costing them.

No AI decides anything here. The grouping is by words, and every group shows what it holds, so a bad merge is plain
to see. Only the candidate's answers change the fact bank.

A gap waits in triage until it's answered, and an answer says how big it still is (SIZES), or that it's no real gap
(NOT_A_GAP). One that's closed is a fact line, added the way the Achievements section adds one, or a line already
there. One that's complete is a line in Unsupported, which only tightens what drafts may say. In between, there may be
a fact for what's been done, and a note under Unsupported, which the drafter reads and the fact check reads past
(reviewnotes), says how big the gap is and what's missing. The unsent drafts that raised a gap are flagged when it's
answered, since they were written without the answer.
"""
import json
import re
import textwrap
import threading
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from . import deadline, factsdoc, forms, places, reviewnotes, settings, store
from .util import FileStamp

NOTES = "notes.md"
# The numbered list under this heading is what's read. The fit table's Gap rows repeat it, so they aren't.
GAPS_HEADING = re.compile(r"##[ \t]+gaps\b.*", re.I)
ANY_HEADING = re.compile(r"#{1,2}[ \t]+\S")
ITEM = re.compile(r"[ \t]{0,3}(\d{1,2})[.)][ \t]+(?P<text>\S.*)")
BOLD_LEAD = re.compile(r"\*\*(?P<name>.+?)\*\*[ \t]*(?P<rest>.*)")
TITLE_LINE = re.compile(r"#[ \t]+(?P<title>.+?)\s*$")
# A gap that rests only on the record saying nothing, which the candidate may be able to correct.
SILENT = re.compile(
    r"record\s+(?:is\s+)?(?:only\s+)?silent|nothing\s+(?:on|in\s+the)\s+record|not\s+on\s+record|correct\s+me|"
    r"tell\s+me\s+and\s+I['’]ll\s+add|add\s+it\s+to\s+`?(?:profile/)?facts\.md|\bif\s+you\s+(?:have|did|know|ever)\b",
    re.I)
# The other ways a line of what to settle before applying says so: "The record doesn't state your citizenship".
UNSAID = re.compile(r"\b(?:record|facts?|fact\s+bank|facts\.md)\s+(?:does\s*n['’]?o?t|do\s*n['’]?o?t|never)\s+(?:say|state|give|mention)|"
                    r"\b(?:is|are)\s*n['’]?o?t\s+(?:on|in)\s+(?:(?:the|your)\s+)?(?:record|facts?|fact\s+bank)\b", re.I)
# A gap the candidate has already settled, which the fact bank says.
KNOWN = re.compile(r"\bconfirmed\b|\byou(?:['’]ve|\s+have)\s+(?:said|confirmed)\b|\byou\s+(?:said|confirmed)\b", re.I)
WORD = re.compile(r"[a-z0-9][a-z0-9+#]*(?:\.[a-z0-9]+)*")
# Words that say how much or what kind, not which requirement. "Hands-on C++" and "C++ depth" are the same question.
FILLER = frozenset((
    "a", "an", "the", "and", "or", "of", "in", "on", "for", "to", "with", "at", "by", "from", "as", "is", "are", "be",
    "not", "no", "any", "vs", "via", "per", "its", "your", "you", "their", "our", "some", "more", "than", "about",
    "like", "other", "record", "experience", "experienced", "years", "year", "depth", "deep", "hands", "direct",
    "formal", "proven", "strong", "level", "skill", "knowledge", "background", "work", "working", "ability",
    "expertise", "familiarity", "exposure", "title", "held",
    # Categories rather than requirements: "Domain" in one posting's notes and another's aren't the same question.
    "domain", "scale", "scope", "seniority",
))
# A gap named for the offer's pay and nothing more, as "Level and pay" or "Salary expectations", is no requirement a record
# could meet, so it isn't one to ask about. "Compensation planning" and "Pay equity analysis" are work, and stay.
PAY = frozenset(("pay", "salary", "salaries", "compensation", "comp", "wage", "wages"))
OFFER_WORDS = PAY | frozenset((
    "base", "total", "level", "levels", "band", "bands", "range", "ranges", "expectation", "expectations", "floor", "cut",
    "rate", "title", "seniority", "grade", "fit", "gap", "step", "down", "lower", "below", "above", "a", "an", "the", "and", "or",
    "of", "for", "in", "vs", "versus", "with", "your", "this", "role"))
# A one-letter word names nothing, but these two are languages.
LETTERS = frozenset("cr")
# "Aren't" and "the team's" would leave a stray letter behind.
CONTRACTION = re.compile(r"\b\w+n['’]t\b|['’]s\b")
# Groups raised by at least this many applications are asked first. Fewer are listed only on request.
ASK_FROM = 2
# The dashboard's to-do list names the questions once one has come up this often.
ORDER_FROM = 3
TRIAGE = "triage"  # Where a gap is until it's answered.
# How big a gap still is, smallest first. The page, the terminal and each note in facts.md name the sizes from here, and
# tailor.md says what each means to a draft. "yes" and "no" are the ids they've had since they were the only answers.
SIZES: tuple[dict[str, str], ...] = (
    {"id": "yes", "label": "Closed", "help": "You've done it. It needs the fact that shows it."},
    {"id": "talk_past", "label": "Can talk past", "help": "What you've done is close enough to carry it in an interview."},
    {"id": "partial", "label": "Partial gap", "help": "You've done part of it, and part is missing."},
    {"id": "no", "label": "Complete gap", "help": "You haven't done it. Drafts say so plainly and never claim it."},
)
NOT_A_GAP = {"id": "dismissed", "label": "N/A",
             "help": "Not a real gap. Drafts still can't claim it, and it's no longer counted or asked about."}
LABELS = {size["id"]: size["label"] for size in (*SIZES, NOT_A_GAP)}
ANSWERS = tuple(LABELS)
# The answers a note in facts.md always goes with, since no line there says them.
NOTED = ("talk_past", "partial", "dismissed")
ANSWERED, SEEN, REOPENED = "gap_answered", "gap_seen", "gap_reopened"
UNSUPPORTED_TITLE = "Unsupported, so don't claim without new evidence"
MAX_TEXT = 300
MAX_NAME = 120  # Of a gap's name as the list shows it. A line under Unsupported has all of it.
MOVED = ("Your gaps changed while this page was open, as when a run writes new notes, and one you answered is listed under another "
         "name now, so nothing was saved. Copy anything you wrote, then reload the page.")


@dataclass
class Gap:
    folder: str  # The application folder, relative to the workspace.
    number: int
    name: str
    text: str
    kind: str  # silent (the record says nothing), known (already settled) or open (neither said).
    tokens: frozenset[str]


@dataclass
class Group:
    id: str
    label: str  # The name as it's shown and its answer is kept under: shortened, and told apart from another of its name.
    gaps: list[Gap] = field(default_factory=list)
    name: str = ""  # The plain name, whole, as a line under Unsupported has it.

    @property
    def folders(self) -> list[str]:
        return list(dict.fromkeys(gap.folder for gap in self.gaps))


# ---------- reading the notes ----------

def tokens(text: str) -> frozenset[str]:
    """The words that name a requirement, in a form that lets two wordings of it match."""
    found = set()
    for word in WORD.findall(CONTRACTION.sub(" ", text.lower())):
        word = word.strip(".")
        if not word or word in FILLER or (len(word) == 1 and word not in LETTERS):
            continue
        if len(word) > 4 and word.endswith("ies"):
            word = word[:-3] + "y"
        elif len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
            word = word[:-1]
        found.add(word)
    return frozenset(found)


def same(a: frozenset[str], b: frozenset[str]) -> bool:
    """Whether two gaps name the same requirement: half their words shared, or one's few words all in the other's."""
    if not a or not b:
        return False
    small, large = sorted((a, b), key=len)
    return len(a & b) / len(a | b) >= 0.5 or (small <= large and len(large) <= 3)


def _clean_name(name: str) -> str:
    name = re.sub(r"[*_`]+", "", name).strip()
    return name.rstrip(".:;,").strip()


def _name_tokens(name: str, rest: str) -> frozenset[str]:
    """The words a gap is matched by, from its name as far as answers have always been kept under it. A name that's only a
    category, such as "Domain", names no requirement, so the words after it say which."""
    return tokens(name[:MAX_NAME]) or tokens(rest)


def _shortened(text: str, most: int) -> str:
    """Text cut at a word, with "…". One word longer than that is cut inside, or nothing of it would be left."""
    short = textwrap.shorten(text, most, placeholder="…")
    return short if short != "…" else f"{text[:most - 1]}…"


# Where the first sentence of a gap's reason ends. "e.g. CAN" and "about 3.5 years" don't end one.
FIRST_SENTENCE = re.compile(r"(?<=[.!?])(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\bvs\.)(?<!\betc\.)\s+(?=[^a-z\s])")
MAX_WHY = 240
# Words a note puts in italics or bold. "4*2" and snake_case have none.
EMPHASIS = re.compile(r"(?<![\w*])(\*{1,2}|_{1,2})(?=\S)([^*_\n]+?)(?<=\S)\1(?![\w*])")


def why(gaps: list[Gap]) -> str:
    """The first sentence of the reason the newest notes give for a gap, past its name, which the list shows: with no
    marks for italics or bold, and with the next one too where it's a word or two, as "Partial." is. "" where none gives one."""
    for gap in reversed(gaps):
        rest = gap.text.removeprefix(gap.name).lstrip(" .:;,")
        if re.search(r"\w", rest):
            first, *more = FIRST_SENTENCE.split(EMPHASIS.sub(r"\2", rest), maxsplit=2)
            return _shortened(f"{first} {more[0]}".strip() if more and len(first.split()) < 3 else first.strip(), MAX_WHY)
    return ""


def _kind(text: str) -> str:
    if SILENT.search(text):
        return "silent"
    return "known" if KNOWN.search(text) else "open"


def about_pay(name: str) -> bool:
    """Whether a gap's name is about what the job pays rather than something it asks for."""
    words = set(re.findall(r"[^\W_]+", name.lower()))
    return bool(words & PAY) and words <= OFFER_WORDS


def parse(text: str, folder: str = "") -> list[Gap]:
    """The numbered gaps under a notes file's "Gaps to prepare for" heading. A gap is its number, the requirement in
    bold at its start (or its first sentence, without one), and every line up to the next number or heading. One about
    the offer's pay is no requirement, so it's left out, and the others keep their numbers."""
    found: list[tuple[int, list[str]]] = []
    inside = False
    for line in text.splitlines():
        if GAPS_HEADING.fullmatch(line.strip()):
            inside = True
            continue
        if not inside:
            continue
        if ANY_HEADING.match(line):
            break
        item = ITEM.fullmatch(line.rstrip())
        if item:
            found.append((int(item[1]), [item["text"]]))
        elif found and line.strip():
            found[-1][1].append(line.strip())
    gaps = []
    for number, lines in found:
        body = " ".join(lines)
        lead = BOLD_LEAD.match(body)
        if lead:
            name, rest = _clean_name(lead["name"]), lead["rest"]
        else:
            first = re.split(r"(?<=[.:])\s", body, maxsplit=1)
            name, rest = _clean_name(first[0]), first[1] if len(first) > 1 else ""
        if not name or about_pay(name):
            continue
        whole = re.sub(r"\s+", " ", f"{name}. {rest}".replace("**", "")).strip()
        gaps.append(Gap(folder, number, name, whole, _kind(whole), _name_tokens(name, rest)))
    return gaps


# A minimum the posting states, as a run is asked to mark one it finds unmet, and as notes from before that say it.
_MARKED_MINIMUM = re.compile(r"[*_]stated minimum[.:]?[*_]", re.I)
_MINIMUM = re.compile(r"\bminimums?\b(?!\s+(?:widths?|spacings?|wages?|viable|orders?|loads?|temperatures?|voltages?|latency|downtime|"
                      r"supervision|guidance)\b)", re.I)
# What says it isn't a minimum, that you meet it, or that it only might be one: "a plus, not a minimum", "you meet the minimum",
# "only one of the six is required".
_NO_MINIMUM = re.compile(
    r"(?:\b(?:not|never|nor|no|without)\b|n['’]t\b)(?!\s+meet)(?:\s+[\w'’]+){0,3}?\s+minimums?\b|"
    r"(?<!not )(?<!n't )(?<!n’t )\b(?:meets?|met|clears?|cleared|satisf(?:y|ies|ied))\b[^.;]{0,40}\bminimums?\b(?!\s+(?:is\s+)?not\b)|"
    r"\bminimums?\b[^.;]{0,30}\b(?:(?:is|are)\s+(?:met|cleared|covered)|accepts?)\b|\b(?:only|any)\s+one\s+of\b|\bone\s+or\s+more\b|"
    r"\b(?:if|be\s+(?:able|ready)|should\s+be\s+able)\b[^.;]*\bminimums?\b|\bbelow\s+(?:principal|your)\b|\b(?:hands-on|junior)\s+role\b", re.I)


def unmet_minimum(text: str) -> str:
    """The sentence of a job's notes that names a minimum the posting states and your record doesn't meet, or "" (#944). Read
    from the gaps and from what the notes say to settle before applying, both of which list only what you may lack: never from
    the line that quotes the posting's minimums. One the record is only silent on isn't known to be unmet."""
    for gap in parse(text):
        rest = gap.text.removeprefix(gap.name).lstrip(" .:;,")
        if gap.kind != "silent" and (_MARKED_MINIMUM.search(rest) or _says_unmet(rest)):
            return _shortened(gap.name, MAX_NAME)
    for said in deadline.from_notes(text)[1]:
        if _says_unmet(said):
            return said
    return ""


def _says_unmet(said: str) -> bool:
    return any(_MINIMUM.search(sentence) and not _NO_MINIMUM.search(sentence) for sentence in FIRST_SENTENCE.split(said))


_unmet: dict[Path, tuple[FileStamp, str]] = {}


def unmet_in(folder: Path) -> str:
    """unmet_minimum for a folder's notes.md, read again only when the file changes."""
    path = folder / NOTES
    try:
        now = path.stat()
        stamp: FileStamp = (str(path), now.st_mtime, now.st_size)
        if (kept := _unmet.get(path)) is None or kept[0] != stamp:
            kept = _unmet[path] = (stamp, unmet_minimum(path.read_text(encoding="utf-8", errors="replace")))
    except OSError:
        return ""
    return kept[1]


def _title(text: str) -> str:
    """The notes file's own heading, which names the company and the role."""
    for line in text.splitlines():
        match = TITLE_LINE.fullmatch(line)
        if match:
            return re.sub(r"[*_`]+", "", match["title"])[:160]
    return ""


def _read_notes(root: Path) -> list[tuple[str, str]]:
    """Each application's folder and what its notes say."""
    found = []
    # By the folder's name, wherever it is, so a gap keeps its group and its id when a folder is tidied into another place.
    for folder in sorted(places.folders(root), key=lambda each: (each.name, each)):
        try:
            text = (folder / NOTES).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        found.append((folder.relative_to(root).as_posix(), text))
    return found


def _parse_all(notes: list[tuple[str, str]]) -> tuple[list[Gap], dict[str, dict[str, Any]]]:
    gaps: list[Gap] = []
    folders: dict[str, dict[str, Any]] = {}
    for rel, text in notes:
        found = parse(text, rel)
        folders[rel] = {"title": _title(text) or rel.rpartition("/")[2], "gaps": len(found)}
        gaps += found
    return gaps, folders


def read_all(root: Path | None = None) -> tuple[list[Gap], dict[str, dict[str, Any]]]:
    """Every gap in every application's notes, and each folder's heading and how many gaps it has."""
    return _parse_all(_read_notes(root or store.ROOT))


def group(gaps: list[Gap]) -> list[Group]:
    """Gaps that name the same requirement, together, most often raised first. Each gap joins the first group with a
    gap it matches, so the result is the same each time for the same notes."""
    groups: list[Group] = []
    # The groups holding a gap with each word. Two gaps that share no word are never the same, so only these are checked.
    having: dict[str, set[int]] = {}
    for gap in gaps:
        # A gap with no words to match by stands alone: two gaps called "Domain" can be about anything.
        near = sorted(set().union(*(having.get(word, ()) for word in gap.tokens)))
        at = next((i for i in near if any(same(gap.tokens, other.tokens) for other in groups[i].gaps)), None)
        if at is None:
            at = len(groups)
            groups.append(Group("", ""))
        groups[at].gaps.append(gap)
        for word in gap.tokens:
            having.setdefault(word, set()).add(at)
    used: set[str] = set()
    for found in groups:
        names = Counter(gap.name[:MAX_NAME].lower() for gap in found.gaps)
        top = min(names.items(), key=lambda pair: (-pair[1], len(pair[0]), pair[0]))[0]
        found.name = next(gap.name for gap in found.gaps if gap.name[:MAX_NAME].lower() == top)
        found.label = found.name if len(found.name) <= MAX_NAME else _shortened(found.name, MAX_NAME)
        slug = ""
        for word in re.findall(r"[a-z0-9+#]+", found.name[:MAX_NAME].lower()):
            if slug and len(slug) + len(word) >= 40:
                break
            slug = f"{slug}-{word}" if slug else word
        slug = slug or "gap"
        found.id, number = slug, 2
        while found.id in used:
            found.id, number = f"{slug}-{number}", number + 1
        used.add(found.id)
    # Two called "Domain" are told apart by what follows it, here and in the notes kept for them in facts.md.
    names = Counter(found.label.lower() for found in groups)
    for found in groups:
        if names[found.label.lower()] > 1:
            rest = found.gaps[0].text.removeprefix(found.gaps[0].name).strip(" .:;,")
            found.label = f"{found.label} ({textwrap.shorten(rest, 60, placeholder='…') if rest else found.id})"
    if len({found.label.lower() for found in groups}) < len(groups):
        for found in groups:
            if sum(other.label.lower() == found.label.lower() for other in groups) > 1:
                found.label = f"{found.label} {found.id}"
    groups.sort(key=lambda g: (-len(g.folders), g.label.lower()))
    return groups


# ---------- answers ----------

def _answers_path() -> Path:
    return store.ROOT / "data" / "gap-answers.json"


def answers() -> list[dict[str, Any]]:
    """Every answer given, oldest first. A file that won't read counts as none, so the questions come back."""
    try:
        found = json.loads(_answers_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rows = found.get("answers") if isinstance(found, dict) else None
    return [row for row in rows or [] if isinstance(row, dict) and row.get("answer") in ANSWERS]


def _save_answers(rows: list[dict[str, Any]]) -> None:
    path = _answers_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    settings._write(path, json.dumps({"answers": rows}, indent=2, ensure_ascii=False) + "\n")


def _wordings(match: dict[str, Any]) -> list[frozenset[str]]:
    """What a gap of view()'s is matched by, as parse() reads it: a name, or what follows one such as "Domain" that names nothing."""
    return [_name_tokens(m["name"], m["text"]) for m in match["members"]]


def _keys(row: dict[str, Any]) -> list[frozenset[str]]:
    return [frozenset(key) for key in row.get("keys", []) if isinstance(key, list) and key]


def _named(row: dict[str, Any], gap_id: str, wordings: list[frozenset[str]]) -> bool:
    """Whether an answer was given to the gap with this id. Two called "Domain" are numbered in the order they're listed, so
    an id can pass to another gap, and one that shares none of the answer's words isn't the gap it was given to."""
    return row.get("id") == gap_id and (not _keys(row) or any(same(key, words) for key in _keys(row) for words in wordings))


def _about(row: dict[str, Any], gap_id: str, wordings: list[frozenset[str]]) -> bool:
    """Whether an answer is about the group with this id and these wordings."""
    return _named(row, gap_id, wordings) or any(same(key, words) for key in _keys(row) for words in wordings)


def _renamed(row: dict[str, Any], wordings: list[frozenset[str]]) -> bool:
    """Whether an answer was given to a gap in just one of these wordings, so it's the same gap under a name it had."""
    return any(key in wordings for key in _keys(row))


def _among(row: dict[str, Any], rows: list[dict[str, Any]]) -> bool:
    return any(row is other for other in rows)


def answer_for(found: Group, rows: list[dict[str, Any]], others: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The answer given to this group, under its name now or one it had, or else the latest that's about it, matched by
    words, so a new wording of an answered gap counts too. Where that one was given to another gap that's still listed,
    which `others` are, it's only ever that one's, and there's none: an older answer to a third gap may say otherwise."""
    wordings = [gap.tokens for gap in found.gaps]
    own = next((row for row in reversed(rows) if _named(row, found.id, wordings)), None) or next(
        (row for row in reversed(rows) if not _among(row, others) and _renamed(row, wordings)), None)
    if own:
        return own
    latest = next((row for row in reversed(rows) if _about(row, found.id, wordings)), None)
    return latest if latest and not _among(latest, others) else None


def _others(found: dict[str, Any], rows: list[dict[str, Any]], gap_id: str) -> list[dict[str, Any]]:
    """The answers given to the gaps view() lists, but for this one."""
    by_id = {g["id"]: _wordings(g) for g in found["groups"] if g["id"] != gap_id}
    return [row for row in rows if row.get("id") in by_id and _named(row, row["id"], by_id[row["id"]])]


def _replaced(found: dict[str, Any], rows: list[dict[str, Any]], match: dict[str, Any]) -> list[dict[str, Any]]:
    """The answers a new one to this gap takes the place of. One it had under another name goes too, or it would come back
    when a run's notes bring that name back."""
    others, wordings = _others(found, rows, match["id"]), _wordings(match)
    return [row for row in rows if _named(row, match["id"], wordings) or (not _among(row, others) and _renamed(row, wordings))]


def _unsupported(facts: str) -> list[str]:
    doc = factsdoc.Doc(facts)
    return [item.text for section in doc.excluded(never=False) for item in doc.items(section)]


def _kept_fact(lines: list[str], have: list[str]) -> str:
    """The fact an answer was given with, as facts.md has it. One kept before a wrapped fact was read whole holds only
    its first line (#786)."""
    return next((line for line in lines if line in have), "") or \
        next((fact for line in lines for fact in have if line and fact.startswith(f"{line} ")), "")


def _fact_lines(facts: str) -> list[str]:
    doc = factsdoc.Doc(facts)
    return [factsdoc.split_id(item.text)[0] for section in doc.sections() if section.kind == "facts" for item in doc.items(section)]


def tokenized(lines: list[str]) -> list[tuple[str, frozenset[str]]]:
    """Each line with its words, read once for every group `covered` checks against them."""
    return [(line, tokens(line)) for line in lines]


def covered(found: Group, lines: list[tuple[str, frozenset[str]]]) -> str | None:
    """The first line that names every word of one of the group's gaps, or None. `lines` comes from `tokenized`."""
    for line, words in lines:
        if any(gap.tokens and gap.tokens <= words for gap in found.gaps):
            return line
    return None


def _when(iso: str) -> datetime | None:
    try:
        return datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return None


# What view() last worked out, and the notes, facts and answers it was worked out from. It's kept by what they say, not by
# when they were written, so one that has changed in any way is never answered from here.
_kept: tuple[tuple[list[tuple[str, str]], str, str], str] | None = None
_keeping = threading.Lock()  # The dashboard asks from several threads, and the second waits for the first's answer.


def _worked_out(notes: list[tuple[str, str]], facts: str) -> dict[str, Any]:
    """The part of view() that takes time, which is the same until the notes, facts.md or an answer change. Each caller
    gets a copy of its own, since view() goes on to fill it in."""
    global _kept
    with _keeping:
        rows = answers()
        made_from = (notes, facts, json.dumps(rows))
        if _kept is None or _kept[0] != made_from:
            _kept = (made_from, json.dumps(_work_out(notes, facts, rows)))
        return json.loads(_kept[1])


def _work_out(notes: list[tuple[str, str]], facts: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    gaps, folders = _parse_all(notes)
    # Tokenized once here: every group is checked against every line, which was most of the dashboard's load time.
    have = _fact_lines(facts)
    unsupported, fact_lines = tokenized(_unsupported(facts)), tokenized(have)
    out = []
    groups = group(gaps)
    by_id = {found.id: [gap.tokens for gap in found.gaps] for found in groups}
    given = [row for row in rows if row.get("id") in by_id and _named(row, row["id"], by_id[row["id"]])]
    # The answers with each word, as group() has the gaps: one that shares no word with a gap, nor its id, isn't about it.
    having: dict[str, set[int]] = {}
    for at, row in enumerate(rows):
        for word in frozenset().union(*_keys(row)):
            having.setdefault(word, set()).add(at)
    ids: dict[Any, set[int]] = {}
    for at, row in enumerate(rows):
        if isinstance(row.get("id"), str):
            ids.setdefault(row["id"], set()).add(at)
    for found in groups:
        near = ids.get(found.id, set()).union(*(having.get(word, ()) for gap in found.gaps for word in gap.tokens))
        answer = answer_for(found, [rows[at] for at in sorted(near)], given)
        listed = covered(found, unsupported)
        kinds = Counter(gap.kind for gap in found.gaps)
        state = ("answered" if answer else "unsupported" if listed else
                 "known" if kinds["known"] == len(found.gaps) else "open")
        out.append({
            "id": found.id, "label": found.label, "name": found.name, "count": len(found.folders), "state": state,
            "why": why(found.gaps),
            "size": answer["answer"] if answer else {"unsupported": "no", "open": TRIAGE}.get(state, state),
            "kinds": dict(kinds), "answer": answer, "unsupported": listed,
            "hint": covered(found, fact_lines) if state == "open" else None,
            # The fact its answer rests on, while facts.md still has it, so a change of size can keep it.
            "fact": _kept_fact(answer.get("lines") or [], have) if answer and answer["answer"] != "no" else "",
            "members": [{"folder": gap.folder, "title": folders[gap.folder]["title"], "number": gap.number, "name": gap.name,
                         "text": gap.text[:MAX_TEXT * 2], "kind": gap.kind} for gap in found.gaps],
        })
    return {"groups": out, "applications": len(folders), "gaps": len(gaps)}


def view(conn=None, root: Path | None = None) -> dict[str, Any]:
    """Every group with what it holds and where it stands, for `pyrite gaps` and the Profile tab.

    A group is a question unless it's answered, already in Unsupported, or every gap in it says it's settled. One
    raised again by notes written after its answer says so, since that draft may have been written without it.

    Raises store.UnreadableFile while facts.md can't be read: with none of its lines, every gap would be a question again."""
    root = root or store.ROOT
    notes = _read_notes(root)
    jobs: dict[str, dict[str, Any]] = {}
    if conn is not None:
        for row in conn.execute("SELECT id, company, title, status, applied_at, app_folder FROM jobs WHERE app_folder IS NOT NULL"):
            jobs[str(row["app_folder"]).replace("\\", "/").rstrip("/")] = dict(row)
    found = _worked_out(notes, store.source_text(root / "profile" / "facts.md"))
    # What's asked afresh each time: where each job stands, and when its notes were written. That only matters against an
    # answer, and asking it of every gap is slow on Windows.
    written: dict[str, datetime | None] = {}
    for each in found["groups"]:
        since = _when(each["answer"]["at"]) if each["answer"] else None
        for member in each["members"]:
            folder = member["folder"]
            if since and folder not in written:
                path = root / folder / NOTES
                written[folder] = datetime.fromtimestamp(path.stat().st_mtime).astimezone() if path.exists() else None
            job, at = jobs.get(folder), written.get(folder)
            member.update(job_id=job["id"] if job else None, status=job["status"] if job else None,
                          sent=bool(job and job["applied_at"]), after_answer=bool(since and at and at > since))
        each["raised_again"] = any(m["after_answer"] for m in each["members"]) and each["state"] == "answered"
    return {**found, "ask_from": ASK_FROM, "sizes": [*SIZES, NOT_A_GAP]}


def questions(found: dict[str, Any], least: int = ASK_FROM) -> list[dict[str, Any]]:
    """The groups still to ask about, raised by at least `least` applications, most often raised first."""
    return [g for g in found["groups"] if g["state"] == "open" and g["count"] >= least]


def standing(found: dict[str, Any]) -> list[str]:
    """How many gaps have been given each size, smallest first, as "2 partial gaps", leaving out a size none has."""
    given = Counter(g["size"] for g in found["groups"] if g["state"] == "answered")
    return [f"{given[key]} {label if label.isupper() else label.lower()}{'s' if label.endswith('gap') and given[key] > 1 else ''}"
            for key, label in LABELS.items() if given[key]]


def find(found: dict[str, Any], gap_id: str) -> dict[str, Any]:
    match = next((g for g in found["groups"] if g["id"] == gap_id), None)
    if match is None:
        raise ValueError(f"No gap called {gap_id!r}. `pyrite gaps --all` lists every one with its name.")
    return match


# ---------- answering ----------

def _one_line(value, what: str) -> str:
    """An answer as one line for a bullet of its own: the check every Profile editor makes, and a cap on its length."""
    text = forms.one_line(value, what, bullet=True)
    if len(text) > MAX_TEXT:
        raise ValueError(f"{what} is over {MAX_TEXT} characters. Keep it to one fact.")
    return text


@dataclass(frozen=True)
class Reply:
    """One gap's answer as a form, the chat or the terminal gives it, checked."""
    answer: str
    text: str = ""  # The fact to add, or for a complete gap what goes under Unsupported.
    section: str = ""  # The section of facts.md the fact goes in.
    note: str = ""  # What's missing, or why, for the drafter.
    fact: str = ""  # A line already in facts.md that closes the gap, or shows the part you've done.

    @property
    def said(self) -> str:
        """The note kept in facts.md for this answer, or "" when its line says it all."""
        more = f"Covered by: {self.fact}" if self.fact and self.answer == "yes" else self.note
        return ". ".join(part for part in (LABELS[self.answer], more) if part) if more or self.answer in NOTED else ""

    @property
    def waiting(self) -> bool:
        """Whether it closes a gap with nothing yet to show for it."""
        return self.answer == "yes" and not self.text and not self.fact


def reply(raw: dict[str, Any], match: dict[str, Any]) -> Reply:
    """An answer to one gap, or ValueError saying what's wrong with it."""
    answer = raw.get("answer")
    if not isinstance(answer, str) or answer not in ANSWERS:
        raise ValueError(f"Answer “{match['label']}” with yes or no, or with how much of it is left.")
    whole = answer == "no" and raw.get("text") in (None, "", match["name"])  # Its own name, however long.
    text = match["name"] if whole else _one_line(raw.get("text"), f"The answer to “{match['label']}”")
    text = forms.outside_comments(text, "The answer")
    section = forms.outside_comments(_one_line(raw.get("section"), "The section").lstrip("#").strip(), "The section")
    note = _one_line(raw.get("note"), f"The note on “{match['label']}”")
    fact = forms.one_line(raw.get("fact"), "The fact") if answer not in ("no", "dismissed") and not text else ""
    if answer == "no":
        text = text or match["name"]
    elif answer == "dismissed":
        text = ""
    elif text and not section:
        raise ValueError(f"Choose the section of facts.md that “{text}” goes in.")
    return Reply(answer, text, section, note, fact)


def _put_away(facts: str, match: dict[str, Any], given: Reply | None) -> str:
    """facts.md without what the answer before this one wrote that the new one replaces: its note, and the line a
    complete gap put under Unsupported. A fact it added stays, since it's still true."""
    before = match.get("answer") or {}
    for label in dict.fromkeys((str(before.get("label") or ""), match["label"])):
        facts = reviewnotes.without_gap_note(facts, label) if label else facts
    if given is None or before.get("answer") != "no" or (given.answer == "no" and given.text in before.get("lines", [])):
        return facts
    doc = factsdoc.Doc(facts)
    # Another complete gap may have been given the same words, and still needs them.
    shared = {line for row in answers() if row.get("id") != before.get("id") and row.get("answer") == "no" for line in row.get("lines", [])}
    gone = [item for section in doc.excluded(never=False) for item in doc.items(section)
            if item.text in before.get("lines", []) and item.text not in shared]
    for item in reversed(gone):
        doc.remove_item(item)
    return doc.render()


def _unsupported_section(doc: factsdoc.Doc) -> factsdoc.Section | None:
    return next(iter(doc.excluded(never=False)), None)


def apply(facts: str, found: dict[str, Any], match: dict[str, Any], given: Reply) -> str:
    """facts.md with one gap's answer in place of any it had: its fact under the section chosen, made if it isn't there,
    or for a complete gap its line under Unsupported, and the note that says how big the gap is."""
    if given.waiting:
        raise ValueError("Say what you did, as a fact a draft could use: what, where, and a number if there is one.")
    facts = _put_away(facts, match, given)
    for row in _replaced(found, answers(), match):
        facts = _put_away(facts, {"label": str(row.get("label") or ""), "answer": row}, given)
    have = _fact_lines(facts)
    if given.fact and given.fact not in have:
        raise ValueError(f"“{given.fact}” isn't in facts.md any more, so it can't answer “{match['label']}”.")
    doc = factsdoc.Doc(facts)
    if given.answer == "no":
        home = _unsupported_section(doc)
        if home is None:
            doc.add_section(UNSUPPORTED_TITLE, [given.text])
        elif given.text not in _unsupported(facts):
            doc.add_item(home, given.text)
    elif given.text and given.text not in have:
        _add_fact(doc, facts, given.text, given.section)
    facts = doc.render()
    return reviewnotes.with_gap_note(facts, match["label"], given.said) if given.said else facts


def _add_fact(doc: factsdoc.Doc, facts: str, text: str, title: str) -> None:
    if factsdoc.Section(title, 0, 0).kind != "facts":
        raise ValueError(f"“{title}” would read as a section that approves nothing or holds your details. "
                         "Choose a section of facts.")
    # Once the bank cites facts by id, a new fact gets one, as Achievements gives one, so a draft can cite it.
    taken = factsdoc.ids_in(facts)
    if taken and not factsdoc.split_id(text)[1]:
        text = f"{text} {{#{factsdoc.new_id(text, taken)}}}"
    home = next((s for s in doc.sections() if s.kind == "facts" and s.title.lower() == title.lower()), None)
    if home is None:
        doc.add_section(title, [text])
    else:
        doc.add_item(home, text)


def _holds(facts: str, match: dict[str, Any], given: Reply) -> bool:
    """Whether facts.md has everything this answer writes, so the record follows what was written."""
    line = factsdoc.split_id(given.fact or given.text)[0]
    lines = _unsupported(facts) if given.answer == "no" else _fact_lines(facts)
    return (not line or line in lines) and reviewnotes.gap_note(facts, match["label"]) == reviewnotes.kept(given.said)


def _phrase(row: dict[str, Any]) -> str:
    line, why = (row.get("lines") or [""])[0], f": {row['reason']}" if row.get("reason") else ""
    if row["answer"] == "yes":
        return f"your facts cover it, with “{line}”" if row.get("covered") else f"you've done it, and added “{line}” to your facts"
    if row["answer"] == "no":
        return "you haven't done it, so it's under Unsupported now"
    if row["answer"] == "dismissed":
        # A line under Unsupported reviewed on Off limits (unenforced.py) is no answer of this section's, so it has no id.
        return f"you marked it N/A{why}" if row.get("id") else f"you reviewed it{why}"
    shown = f", with “{line}” {'from' if row.get('covered') else 'added to'} your facts" if line else ""
    return f"it's “{LABELS[row['answer']]}” now{shown}{why}"


def refuse_unkept(found: dict[str, Any], wanted: object, after: str) -> None:
    """ValueError when a save wouldn't keep one of its answers: its gap is listed under another name since the page was
    drawn, as when a run wrote new notes, or facts.md as it would be saved doesn't hold it. Saving the rest would leave
    that one's words in facts.md with nothing recorded, and say it was saved."""
    for raw in wanted if isinstance(wanted, list) else []:
        match = next((g for g in found["groups"] if g["id"] == raw.get("id")), None) if isinstance(raw, dict) else None
        if match is None:
            raise ValueError(MOVED)
        given = reply(raw, match)
        if not given.waiting and not _holds(after, match, given):
            raise ValueError(f"The answer to “{match['label']}” isn't in what this would save, so nothing was saved. Copy anything "
                             "you wrote, then reload the page.")


def record(conn, found: dict[str, Any], wanted: object, after: str) -> list[dict[str, Any]]:
    """Keep the answers a save made, and flag the unsent drafts that raised each gap. Only an answer facts.md now holds
    is kept, so what's recorded is what's in the files, whatever the page said."""
    rows = answers()
    kept = []
    for raw in wanted if isinstance(wanted, list) else []:
        match = next((g for g in found["groups"] if g["id"] == raw.get("id")), None) if isinstance(raw, dict) else None
        if match is None:
            continue
        try:
            given = reply(raw, match)
        except ValueError:
            continue
        if given.waiting or not _holds(after, match, given):
            continue
        row = {"id": match["id"], "label": match["label"], "answer": given.answer, "at": store.now(),
               "lines": [line for line in (given.fact or given.text,) if line],
               "keys": [list(key) for key in dict.fromkeys(tuple(sorted(words)) for words in _wordings(match)) if key]}
        row.update({"reason": given.note} if given.note else {}, **({"covered": True} if given.fact else {}))
        gone = _replaced(found, rows, match)
        rows = [r for r in rows if not _among(r, gone)] + [row]
        kept.append((match, row))
    if not kept:
        return []
    _save_answers(rows)
    # One cleared away as no real gap, with no reason, tells a draft nothing it could use.
    return [{**row, "flagged": flag(conn, match, row) if row["answer"] != "dismissed" or row.get("reason") else []}
            for match, row in kept]


def _write_facts(change, reason: str) -> None:
    """Rewrite facts.md with `change` applied, kept in History under Gaps to answer, when it changes anything."""
    from . import profile  # Here, since profile reads this module for the Profile tab.

    before = profile.read("facts")
    after = change(before)
    if after != before:
        # Based on the text read here, so a save made in between is refused rather than overwritten.
        profile.write({"facts": after}, {"facts": profile.version(before)}, reason, "gaps")


def forget(gap_id: str, conn=None) -> bool:
    """Put a gap back in triage. The note its answer kept comes out of facts.md; a line the answer added stays until you
    change it. An answer kept under another wording of the gap is the one that goes, since it's the one that holds. With `conn`, a draft
    flagged for it no longer is."""
    if store.IS_EXAMPLE:
        raise ValueError("This is the demo, so its questions can't be answered.")
    rows = answers()
    found = view()
    match = next((g for g in found["groups"] if g["id"] == gap_id), None)
    wordings, others = _wordings(match) if match else [], _others(found, rows, gap_id)
    gone = [row for row in rows if not _among(row, others) and _about(row, gap_id, wordings)]
    if not gone:
        return False
    for row in gone:
        label = str(row.get("label") or "")
        if label:
            _write_facts(lambda facts, label=label: _put_away(facts, {"label": label}, None), f"Gaps to answer: put {label} back in triage")
    _save_answers([row for row in rows if row not in gone])
    if conn is not None:
        for label in {str(row.get("label") or "") for row in gone}:
            about = _flagged_for(label)
            for row in conn.execute("SELECT DISTINCT job_id FROM events WHERE kind = ? AND substr(detail, 1, ?) = ?",
                                    (ANSWERED, len(about), about)).fetchall():
                store.log_event(conn, row["job_id"], REOPENED, f"{about} before, and put it back in triage.")
        conn.commit()
    return True


# ---------- drafts to rework ----------

ABOUT = re.compile(r"You answered “(.*?)”(?:,| before)")
NOT_SENT = ("new", "shortlisted", "needs_fix", "ready")


def _flagged_for(label: str) -> str:
    """How a note on a draft opens, which says which gap it's about."""
    return f"You answered “{label}”"


def flag(conn, match: dict[str, Any], row: dict[str, Any]) -> list[int]:
    """Note on each unsent draft that raised this gap, or asks you to check it before you apply, that it was answered. A
    sent application is a record, so it's left alone."""
    flagged = []
    for member in match["members"]:
        job_id = member.get("job_id")
        if not job_id or member.get("sent") or member.get("status") not in NOT_SENT or job_id in flagged:
            continue
        store.log_event(conn, job_id, ANSWERED,
                        f"{_flagged_for(match['label'])}, which this draft's notes list as a gap: {_phrase(row)}. "
                        "It was written without that, so it may be worth reworking.")
        flagged.append(job_id)
    members = {member["folder"] for member in match["members"]}
    wordings = [words for words in _wordings(match) if words]
    for job in conn.execute("SELECT id, app_folder FROM jobs WHERE app_folder IS NOT NULL AND applied_at IS NULL "
                            f"AND status IN ({', '.join('?' * len(NOT_SENT))}) ORDER BY id", NOT_SENT).fetchall():
        folder = str(job["app_folder"]).replace("\\", "/").rstrip("/")
        if folder in members or job["id"] in flagged or not _asks_you(store.ROOT / folder, wordings):
            continue
        store.log_event(conn, job["id"], ANSWERED,
                        f"{_flagged_for(match['label'])}, which this draft's notes ask you to check before you apply: {_phrase(row)}. "
                        "They were written without that, so it may be worth reworking.")
        flagged.append(job["id"])
    conn.commit()
    return flagged


def _asks_you(folder: Path, wordings: list[frozenset[str]]) -> bool:
    """Whether a draft's notes give, among what to settle before applying, that the record doesn't say what one of these
    wordings of a gap names: by its bold label, or by every word of it where there are two or more. One word, as "design"
    is of "Analog circuit design", is in too many lines to say which. What the record says plainly it lacks isn't asked."""
    def read(words: frozenset[str]) -> frozenset[str]:
        return frozenset(word.removesuffix("ship") if len(word) > 8 else word for word in words)  # Citizenship is a citizen's.

    for line in deadline.read_notes(folder)[1]:
        if not (SILENT.search(line) or UNSAID.search(line)):
            continue
        label, said = read(tokens(re.split(r"[.:]\s", line, maxsplit=1)[0])), read(tokens(line))
        if any(same(label, words) or (len(words) > 1 and words <= said) for words in map(read, wordings)):
            return True
    return False


def rework(conn, jobs: list[dict[str, Any]], root: Path | None = None) -> dict[int, str]:
    """Unsent drafts with an answer since they were written, by job id, with the latest said of each gap. A draft stops being
    flagged once its resume is rewritten after the answer, its gaps are back in triage, or you say you've seen it."""
    root = root or store.ROOT
    by_id = {job["id"]: job for job in jobs}
    pending: dict[int, dict[str, tuple[str, str]]] = {}
    for row in conn.execute(f"SELECT job_id, kind, ts, detail FROM events WHERE kind IN ('{ANSWERED}', '{SEEN}', '{REOPENED}') ORDER BY id"):
        if row["kind"] == SEEN:
            pending.pop(row["job_id"], None)
            continue
        said = ABOUT.match(row["detail"] or "")
        about = said[1] if said else row["detail"]
        entries = pending.setdefault(row["job_id"], {})
        entries.pop(about, None)
        if row["kind"] == ANSWERED:
            entries[about] = (row["ts"], row["detail"])
    found = {}
    for job_id, entries in pending.items():
        job = by_id.get(job_id)
        if not job or job["status"] not in NOT_SENT or job.get("applied_at") or not job.get("app_folder"):
            continue
        resume = root / job["app_folder"] / "resume.md"
        written = datetime.fromtimestamp(resume.stat().st_mtime).astimezone() if resume.exists() else None
        later = [detail for ts, detail in entries.values() if not (written and (when := _when(ts)) and written > when)]
        if later:
            found[job_id] = " ".join(later)
    return found
