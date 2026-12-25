"""Whether a page gives a person a title: whoto.py's check that a name and a title belong together.

Both being somewhere on a page says nothing, since a team page has many of each, and a wrong name is worse than none. So
the two have to stand side by side, joined by nothing but words that join them, as "Dana Okafor is Acme's Director of
Controls" does, or as neighbours in a list. A list may put the name first or the title first, and read the wrong way round
it gives everyone the next one's title, so its two ends say which it is, and one that doesn't say gives nobody anything.

It works on chunks: a text cut at its commas, brackets, colons, table cells, dashes and lines. In each, the person's name
and the title asked about are one mark each, NAME and TITLE. When in doubt it finds nothing, which costs a person who fits
and never names one who doesn't.
"""
import re
import unicodedata
from dataclasses import dataclass, field

# What parts a word from the one before it, by how much: nothing, a comma or the like, an "and", a new line, a sentence's end.
JOINED, COMMA, AND, LINE, HARD = range(5)
NAME, TITLE = "<name>", "<title>"

_ABBREVIATED = frozenset({"sr", "jr", "dr", "mr", "ms", "mrs", "mx", "prof", "st", "inc", "co", "corp", "ltd", "vp"})
_WORD = re.compile(r"[^\W_]+")
_ENDS = re.compile(r"[.!?](?=[\s*_)\"”|])")
_PARTS = re.compile(r"[,;:|()\[\]•·–—]|\s-+\s")
_YEAR = re.compile(r"(?:19|20)\d\d")

# Words found in job titles, and seldom in anyone's name.
_LEVELS = frozenset({"director", "manager", "mgr", "vp", "svp", "evp", "avp", "president", "head", "chief", "ceo", "cto", "coo", "cfo", "cio", "cmo",
                     "cpo", "cro", "ciso", "chro", "leader", "lead", "founder", "cofounder", "supervisor", "superintendent", "partner", "principal", "engineer",
                     "engineering", "scientist", "architect", "developer", "designer", "analyst", "specialist", "coordinator", "recruiter", "officer",
                     "counsel", "controller", "treasurer", "secretary", "chair", "chairman", "chairwoman", "chairperson", "owner", "assistant",
                     "associate", "administrator", "consultant", "advisor", "adviser", "representative", "technician", "professor", "fellow",
                     "intern", "editor", "producer", "strategist", "buyer", "planner", "executive"})
# Words of a heading, which two capitals and no title would otherwise make look like a name.
_NOT_A_NAME = frozenset({"team", "teams", "leadership", "management", "our", "the", "meet", "about", "us", "board", "staff", "people", "contact", "contacts",
                         "company", "speakers", "speaker", "group", "department", "office", "key", "news", "press", "careers", "of", "and", "for", "in",
                         "at", "linkedin", "sales", "marketing", "operations", "finance", "resources", "human", "product", "north", "south", "america",
                         "united", "states", "new"})
_ARTICLES = frozenset({"the", "a", "an", "our", "its", "their", "s", "new", "newest", "current"})
_CREDENTIALS = frozenset({"phd", "ph", "d", "md", "m", "pe", "p", "e", "mba", "pmp", "cpa", "msc", "bsc", "esq", "jr", "sr", "ii", "iii", "she", "her",
                          "hers", "he", "him", "his", "they", "them", "theirs"})
_LABELS = frozenset({"name", "title", "role", "position", "job", "employer", "company", "inc", "corp", "ltd", "llc", "co"})
_COURTESY = frozenset({"mr", "ms", "mrs", "mx", "dr", "prof", "professor"})
# What may join a name to the title after it: "is", "was named the", "has been appointed as its new", "joins Acme as".
_JOINS = _ARTICLES | _CREDENTIALS | frozenset({
    "is", "was", "as", "has", "been", "who", "serves", "serving", "currently", "now", "works", "working", "at", "named", "appointed", "became", "become",
    "becomes", "promoted", "hired", "joins", "joined", "to", "holds", "of", "title", "role", "position", "listed", "identified", "described", "given",
    "shown", "both", "also", "and", "co", "vice"}) | _LEVELS
_MADE = frozenset({"promoted", "appointed", "elevated", "promotes", "appoints"})
_PREDICATES = frozenset({"is", "was", "as", "named", "appointed", "became", "become", "becomes", "to", "for", "hiring", "seeking", "not", "be", "been"})
# Before a name, what says somebody else took the title over, or stands beside its holder.
_AFTER_THEM = re.compile(r"\b(?:succee\w+|replac\w+|follow(?:s|ed|ing)|(?:over|taking|takes|took) (?:from|for))$")
_BESIDE_THEM = re.compile(r"\b(?:by|join(?:s|ed|ing)?|with|under|to)$")
_DOUBT = frozenset({"not", "whether", "unclear", "never", "cannot", "doesn", "isn", "wasn", "didn", "don", "aren", "couldn", "unsure", "unable", "without"})
_DOUBT_CLOSE_BY = frozenset({"no", "if", "none", "nobody"})
_DOUBT_AFTER = frozenset({"not", "never", "unclear", "unconfirmed", "isn"})
_LEFT = frozenset({"former", "formerly", "previous", "previously", "ex", "retired", "retires", "departed", "departs", "left", "leaves", "leaving", "until",
                   "succeeded", "replaced", "stepped", "steps", "stepping", "outgoing", "past", "served", "late", "memory"})
_LONGEST_TITLE = 9


@dataclass(frozen=True)
class Given:
    """A place where a page gives a person a title. `left` when it may say they've left it, `elsewhere` when it puts them at
    another employer."""
    left: bool
    elsewhere: bool


@dataclass(frozen=True)
class _Token:
    word: str
    capital: bool
    before: int
    quoted: bool = False  # A quotation mark stands before it.
    asked: bool = False  # The sentence before it ended in a question mark.
    plus: bool = False  # An ampersand stands before it.


@dataclass
class _Chunk:
    before: int
    at: int
    words: list[_Token] = field(default_factory=list)

    @property
    def plain(self) -> list[str]:
        return [token.word for token in self.words]


def _tokens(text: str) -> list[_Token]:
    plain = "".join(char for char in unicodedata.normalize("NFKD", text) if not unicodedata.combining(char))
    found: list[_Token] = []
    end = 0
    for match in _WORD.finditer(plain):
        gap, end = plain[end:match.start()], match.end()
        last = found[-1].word if found else ""
        stops = _ENDS.search(gap) and not (gap.startswith(".") and (last in _ABBREVIATED or len(last) == 1))
        before = HARD if stops or not found else LINE if "\n" in gap else COMMA if _PARTS.search(gap) else JOINED
        found.append(_Token(match[0].casefold(), match[0][0].isupper(), before, bool(re.search(r"[\"“”]", gap)), "?" in gap, "&" in gap))
    return found


def words(text: str) -> list[str]:
    """A text's words, in one case, with no accents or punctuation, so a name is found however a page sets it."""
    return [token.word for token in _tokens(text)]


def _marked(tokens: list[_Token], wanted: list[str], mark: str, ours: frozenset[str]) -> list[_Token]:
    """The tokens with each place these words stand as one mark. Not where they're only part of a longer title."""
    found: list[_Token] = []
    at, size = 0, len(wanted)
    while at < len(tokens):
        run = tokens[at:at + size]
        if [token.word for token in run] != wanted or any(token.before >= LINE for token in run[1:]) or mark == TITLE and _longer(tokens, at, at + size, ours):
            found.append(tokens[at])
            at += 1
        else:
            found.append(_Token(mark, True, run[0].before, run[0].quoted, run[0].asked, run[0].plus))
            at += size
    return found


def _longer(tokens: list[_Token], start: int, end: int, ours: frozenset[str]) -> bool:
    """Whether a title goes on past these words: "Senior Director of Controls", "Director of Controls Engineering"."""
    if start and tokens[start].before == JOINED:
        led = tokens[start - 1]
        if led.capital and led.word not in ours | _ARTICLES | _LABELS | _PREDICATES | {NAME, "and", "by", "with", "meet"} and not led.word.isdigit():
            return True
    if end < len(tokens) and tokens[end].before == JOINED:
        after = tokens[end]
        return (after.plus or after.capital and after.word not in ours | _ARTICLES | {NAME} and not after.word.isdigit()
                or after.word in ("assistant", "chief", "office", "candidate", "candidates"))
    return False


def _chunks(tokens: list[_Token], ours: frozenset[str]) -> list[_Chunk]:
    """The text in chunks. An "and" beside the name, or before the title, parts them too: "Sam Lee is the Director of
    Controls and Dana Okafor is CFO"."""
    found: list[_Chunk] = []
    for i, token in enumerate(tokens):
        if token.word == "and" and token.before == JOINED and found:
            ahead = i + 1
            while ahead < len(tokens) and tokens[ahead].before == JOINED and tokens[ahead].word in _ARTICLES | ours:
                ahead += 1
            follows = tokens[ahead].word if ahead < len(tokens) and tokens[ahead].before == JOINED else ""
            if tokens[i - 1].word == NAME or follows == NAME or follows == TITLE and tokens[i - 1].word not in _LEVELS:
                found.append(_Chunk(AND, i))
                continue
        if not found or token.before != JOINED:
            found.append(_Chunk(token.before, i))
        found[-1].words.append(token)
    return found


def _kind(chunk: _Chunk, ours: frozenset[str]) -> str:
    """What a chunk is in a list: a name, a title, nothing that counts (""), or something else ("?")."""
    plain = chunk.plain
    if all(word in ours | _CREDENTIALS | _LABELS or word.isdigit() for word in plain):
        return ""
    if NAME in plain:
        return "?" if TITLE in plain or _LEVELS.intersection(plain[:plain.index(NAME)]) else NAME
    if TITLE in plain or len(plain) <= _LONGEST_TITLE and _LEVELS.intersection(plain):
        return TITLE
    bare = chunk.words[1:] if plain[0] in _COURTESY | {"and"} else chunk.words
    looks = 2 <= len(bare) <= 4 and all(token.capital and token.word.isalpha() for token in bare) and not (_NOT_A_NAME | ours).intersection(plain)
    return NAME if looks else "?"


@dataclass(frozen=True)
class _End:
    """Where a list, names and titles by turns, ends in one direction: what with, how many further on, and what stopped it."""
    kind: str
    count: int
    stopped_by: str


def _ends(chunks: list[_Chunk], kinds: list[str], step: int) -> dict[int, _End]:
    """The end of the list each chunk stands in, backward for a `step` of -1 and forward for 1."""
    found: dict[int, _End] = {}
    last, crossed = None, HARD
    for at in range(len(chunks)) if step < 0 else range(len(chunks) - 1, -1, -1):
        if step < 0:
            crossed = max(crossed, chunks[at].before)
        if kinds[at]:
            if last is None or crossed in (HARD, AND):
                found[at] = _End(kinds[at], 0, "")
            elif kinds[at] == "?" or kinds[last] in ("?", kinds[at]):
                found[at] = _End(kinds[at], 0, kinds[last])
            else:
                found[at] = _End(found[last].kind, found[last].count + 1, found[last].stopped_by)
            last, crossed = at, JOINED
        if step > 0:
            crossed = max(crossed, chunks[at].before)
    return found


def _alone(chunks: list[_Chunk], kinds: list[str], at: int) -> bool:
    """Whether a chunk starts its line, but for a label such as "Name:"."""
    while at > 0 and chunks[at].before < LINE and not kinds[at - 1]:
        at -= 1
    return at == 0 or chunks[at].before >= LINE


def _joins(between: list[str], ours: frozenset[str], before: list[str]) -> bool:
    """Whether the words between a name and a title after it say only that the one holds the other."""
    if any(word not in _JOINS | ours and not word.isdigit() for word in between):
        return False
    held = set(between)
    if held & {"joins", "joined"} and "as" not in held:  # "joined the Director of Controls on stage".
        return False
    if "to" in held and not (_MADE | {"named"}) & {*between, *before[-4:]}:
        return False
    if "of" in held and not held & {"title", "role", "position"}:
        return False
    return "and" not in held or bool(_LEVELS & held)


def _pairs(chunks: list[_Chunk], ours: frozenset[str]) -> list[tuple[int, int, list[str]]]:
    """Each place the name and the title stand together: the first chunk, the last, and the words between them."""
    kinds = [_kind(chunk, ours) for chunk in chunks]
    backward, forward = _ends(chunks, kinds, -1), _ends(chunks, kinds, 1)
    counts = [i for i, kind in enumerate(kinds) if kind]
    found: list[tuple[int, int, list[str]]] = []
    for i, chunk in enumerate(chunks):
        plain = chunk.plain
        if NAME in plain and TITLE in plain:
            name, title = plain.index(NAME), plain.index(TITLE)
            between = plain[min(name, title) + 1:max(name, title)]
            if name < title:
                before = plain[:name]
                spoken = " ".join(before)
                if (_joins(between, ours, before) and not _AFTER_THEM.search(spoken) and (between or not _LEVELS.intersection(before))
                        and not (between[:1] in (["as"], ["to"]) and _BESIDE_THEM.search(spoken))):
                    found.append((i, i, between))
            elif all(word in _COURTESY | {"is"} for word in between):
                found.append((i, i, between))
    for first, last in zip(counts, counts[1:], strict=False):
        crossed = max(chunk.before for chunk in chunks[first + 1:last + 1])
        if {kinds[first], kinds[last]} != {NAME, TITLE} or crossed in (HARD, AND):
            continue
        one, two = chunks[first].plain, chunks[last].plain
        name_first = kinds[first] == NAME
        if (NAME if name_first else TITLE) not in one or (TITLE if name_first else NAME) not in two:
            continue
        start, end, length = backward[first].kind, forward[last].kind, backward[first].count + forward[last].count + 2
        crowded = backward[first].stopped_by == NAME  # Another name stands right before the list.
        by_line = crossed == LINE
        if by_line and not _alone(chunks, kinds, first):
            continue
        if name_first:
            at, to = one.index(NAME), two.index(TITLE)
            between = [*one[at + 1:], *two[:to]]
            fits = (start == NAME and not (end == NAME and (by_line or length > 4 or crowded)) and _joins(between, ours, one[:at])
                    and not _AFTER_THEM.search(" ".join(one[:at])))
        else:
            at, to = one.index(TITLE), two.index(NAME)
            between = two[:to]
            led = [word for word in one[:at] if word not in _ARTICLES | ours]
            tail = [word for word in one[at + 1:] if word not in ours | {"at", "for"}]
            fits = (start == TITLE and end == NAME and not tail and all(word in _COURTESY for word in between)
                    and not (led and led[-1] in _PREDICATES) and not any(word.startswith("recruit") for word in two[to:]))
        if fits:
            found.append((first, last, between))
    return found


def given(text: str, name: str, title: str, employer: str) -> list[Given]:
    """Each place where the text gives this person this title. `employer` is its name's words, as `words()` gives them."""
    ours = frozenset(employer.split())
    wanted_name, wanted_title = words(name), words(title)
    if not wanted_name or not wanted_title:
        return []
    tokens = _marked(_marked(_tokens(text), wanted_name, NAME, ours), wanted_title, TITLE, ours)
    chunks = _chunks(tokens, ours)
    found = []
    for first, last, between in _pairs(chunks, ours):
        marks = [chunks[i].at + j for i in {first, last} for j in range(len(chunks[i].words)) if chunks[i].words[j].word in (NAME, TITLE)]
        begins, ends = min(marks), max(marks) + 1
        start, stop = begins, ends
        while start > 0 and tokens[start].before != HARD and begins - start < 25:
            start -= 1
        while stop < len(tokens) and tokens[stop].before != HARD and stop - ends < 25:
            stop += 1
        if stop < len(tokens) and tokens[stop].asked or stop == len(tokens) and text.rstrip(" *_\n").endswith("?"):
            continue
        near = begins
        while near > start and begins - near < 8 and not tokens[near].quoted and tokens[near - 1].word != "but" and tokens[near].before != LINE:
            near -= 1
        # What's said right after them, in the same breath or the next: "(not confirmed)".
        over = [i for i in range(ends, stop) if tokens[i].before != JOINED][:2]
        said = [token.word for token in tokens[ends:over[1] if len(over) > 1 else stop]][:4]
        before, after = [token.word for token in tokens[near:begins]], [token.word for token in tokens[ends:stop]]
        if _DOUBT.intersection(before) or _DOUBT_CLOSE_BY.intersection(before[-3:]) or _DOUBT_AFTER.intersection(said):
            continue
        around = [*(token.word for token in tokens[start:begins]), *after]
        found.append(Given(_has_left(around, between, after, ours), _elsewhere(tokens, chunks, last, ends, ours)))
    return found


def _has_left(around: list[str], between: list[str], after: list[str], ours: frozenset[str]) -> bool:
    moved = any(word in ("joins", "joined") and to not in ours | {"in", "the", "our", "as", "us", "from"} for word, to in zip(around, around[1:], strict=False))
    was = "was" in between and not (_MADE | {"named", "hired"}).intersection(between)
    years = [i for i, word in enumerate(after[:8]) if _YEAR.fullmatch(word)]  # "(2015-2019)", "from 2015 to 2019".
    ranged = any(b - a == 1 or b - a == 2 and after[a + 1] in ("to", "until") for a, b in zip(years, years[1:], strict=False))
    return bool(_LEFT.intersection(around)) or moved or was or ranged


def _elsewhere(tokens: list[_Token], chunks: list[_Chunk], last: int, ends: int, ours: frozenset[str]) -> bool:
    """Whether what follows the two is another employer: "at Zenith", or "Zenith Foods" on its own after a comma."""
    after = tokens[ends:ends + 3]
    if after and after[0].before == JOINED and after[0].word in ("at", "for", "with"):
        named = next((token for token in after[1:] if token.word not in _ARTICLES), None)
        return named is not None and named.word not in ours
    if after and after[0].before == JOINED or last + 1 >= len(chunks) or chunks[last + 1].before not in (COMMA, AND):
        return False
    chunk = chunks[last + 1]
    if not all(token.capital for token in chunk.words) or set(chunk.plain) <= ours | _CREDENTIALS | _LABELS | {"linkedin"} or _LEVELS.intersection(chunk.plain):
        return False
    return not (last + 2 < len(chunks) and chunks[last + 2].before == COMMA and set(chunks[last + 2].plain) <= ours)
