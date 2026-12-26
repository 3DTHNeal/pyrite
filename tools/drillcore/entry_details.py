"""A reference entry held to the source at its address: does the entry describe what's there?

A reference list written with an assistant's help can name a work that doesn't exist, or put a real address under
the wrong title, authors or year. When the address's text is stored, each part the entry gives is looked for in it:

- the title (`title_of`): the text in quotation marks; else the words between the year and the text in single
  asterisks, as an article's title stands before its journal ("Kim, S. 2019. Gratitude at work. *Journal of ...*");
  else the text in asterisks, as a book's or report's title is written. It's looked for as a run of words in the
  source, read in one case, with accents, punctuation and dashes evened out, and a word broken at a line's end by a
  hyphen read both joined and apart ("ware-house", "self-report"). Found as written near the source's start (its
  first 500 words, or the page's own title), it passes; found only further in, it's a warning, since a work's title
  is at its head and one further in may be a work it cites or links to. Not found as written, it's a warning when
  three quarters of its words, leaving out "the", "of" and the like, stand together in a run of the source not much
  longer than the title (a subtitle dropped, words reordered); otherwise it fails, since the entry may name another
  work, or one that doesn't exist. A title of one or two such words must be found as written.
- each author's surname, as a whole word. A person is written "Surname, Given" first, and the other authors' surnames
  are the last word of each name after it: "Roe, Jane, Al Poe, and Bo Coe" holds Roe, Poe and Coe; "Roe, Jane, &
  Poe, Al", every name written surname first, holds Roe and Poe. "et al.", "Jr." and the like are no surnames. An author with no
  comma, "Northbridge Robotics", is an organisation, held whole as a run of words. Given names and initials aren't
  held, since a source may abbreviate them. A surname missing is a warning.
- the year, its four digits as a word. "n.d." holds none. A year missing is a warning: a page may not print its date.

Stored text that reads as a placeholder, a bot check or a page asking for JavaScript, is no copy of the work: it's a
warning of its own, and nothing else is judged against it. Nothing is fetched: this reads the stored copies. The
source is data, read and compared, never followed.
"""
import re
from dataclasses import dataclass

from assay import text as assay_text

PASS, WARN, FAIL = "pass", "warn", "fail"
# Of a title's describing words, the share that must stand together in the source for a title not found as written to
# be a warning rather than a failure, and how many words longer than the title that run may be.
MOST_WORDS = 0.75
SLACK = 3
# A title found within this many words of the source's start is at its head.
FRONT = 500
WORD = re.compile(r"[^\W_]+")
# A word broken across a line by a hyphen, "Ware-\nhouse".
BROKEN = re.compile(r"(?<=[^\W\d_])-[ \t]*\r?\n[ \t]*(?=[^\W\d_])")
YEAR = re.compile(r"^((?:1[5-9]|20)\d{2})[a-z]?$")
# What follows a surname's comma in a company's name: "Acme, Inc." names no person.
SUFFIXES = frozenset({"inc", "ltd", "llc", "plc", "co", "corp", "lp", "llp", "sa", "ag", "nv", "se", "gmbh", "limited"})
# What stands among authors' names without being a surname.
NOT_NAMES = frozenset({"et al", "al", "others", "jr", "sr", "ii", "iii", "iv", "ed", "eds"})
CONNECTORS = re.compile(r"^(?:and|&)\s+", re.I)
STOPWORDS = frozenset({"a", "an", "the", "of", "in", "on", "for", "to", "and", "or", "with", "at", "by", "from", "as", "is",
                       "are", "its", "their", "how", "why", "what", "that", "this", "vs", "versus", "into", "over", "under",
                       "about"})
# What a placeholder page says, a bot check or a request for JavaScript or cookies, read in a short page's text for a
# warning that the stored text may not be the work. A page of work may well say "captcha" or "access denied", so this
# only warns: `challenge` alone says a page is a bot check sent in its place.
PLACEHOLDER = re.compile(r"just a moment|enable javascript|javascript is (?:disabled|required)|checking your browser|captcha|"
                         r"access denied|are you a robot|cookies to continue|verify(?:ing)? (?:that )?you are (?:a )?human|"
                         r"client challenge|attention required|ddos protection by|pardon our interruption", re.I)
PLACEHOLDER_CHARS = 2000
# The words a bot check, a challenge a site sends a client it doesn't trust in the page's place, opens with: the
# well-known titles and first lines of those pages, never a word ("captcha", "access denied", "enable JavaScript") a
# page of work may say in passing.
CHALLENGE = (r"(?:just a moment|checking (?:your browser|if the site connection is secure)|client challenge|"
             r"attention required|verify(?:ing)? (?:that )?you are (?:a )?human|are you a robot|pardon our interruption|"
             r"ddos protection by)")
# A title that is a challenge's and nothing else, but for the site's name after a bar: "Just a moment...",
# "Attention Required! | Cloudflare", not "Just a moment of history".
CHALLENGE_TITLE = re.compile(rf"\s*{CHALLENGE}[\s.!?…:]*(?:[|\-–—]\s*[^|]*)?", re.I)
# "Request Access" is a bot check's title only alone or after a site's name and a double colon, as "Federal Register ::
# Request Access", and only on a very short page (`CHALLENGE_CHARS`): a page of work may be called "Request Access |
# Example Journal" or open with the words.
REQUEST_ACCESS = re.compile(r"\s*(?:[^|:]+\s::\s*)?request access\s*", re.I)
CHALLENGE_TEXT = re.compile(rf"\s*{CHALLENGE}\b", re.I)
# How short a page that opens with a challenge's words must be to be one.
CHALLENGE_CHARS = 500


def placeholder(text: str, title: str = "") -> bool:
    """Whether a page's text, with its title, may be a placeholder a site sent in the page's place (`PLACEHOLDER`): a
    short page that speaks of checking for bots, or needs JavaScript or cookies. It's a reason to warn, not to drop."""
    return len(text) < PLACEHOLDER_CHARS and bool(PLACEHOLDER.search(f"{title}\n{text}"))


def challenge(text: str, title: str = "") -> bool:
    """Whether a page is a bot check a site sent in its place: a short page whose title is a challenge's, or a very short
    one that opens with a challenge's words (`CHALLENGE`). A page that only mentions a captcha is a page."""
    if len(text) >= PLACEHOLDER_CHARS:
        return False
    very_short = len(text) < CHALLENGE_CHARS
    return (bool(CHALLENGE_TITLE.fullmatch(title)) or (very_short and bool(REQUEST_ACCESS.fullmatch(title)))
            or (very_short and bool(CHALLENGE_TEXT.match(text))))


QUOTED = re.compile(r"[\"“](?P<quoted>[^\"“”]+)[\"”]")
STARRED = re.compile(r"(?<!\*)\*(?!\*)(?P<starred>[^*]+?)\*(?!\*)")


@dataclass(frozen=True)
class Finding:
    """One part of an entry the source doesn't bear out."""
    verdict: str    # WARN or FAIL
    part: str       # title, author, year or source
    item: str       # the part, as the entry writes it
    detail: str


def _plain(text: str) -> str:
    return " ".join(text.split()).strip(" .,;:")


def title_of(entry: str, year: str) -> str:
    """An entry's title: in quotation marks; else what stands between its year and the text in asterisks (an
    article's title before its journal); else the text in asterisks. "" when it gives none of these."""
    quoted = QUOTED.search(entry)
    starred = STARRED.search(entry)
    if quoted and (not starred or quoted.start() < starred.start()):
        return _plain(quoted.group("quoted"))
    if not starred:
        return ""
    before = entry[:starred.start()]
    at = before.rfind(year) if year else -1
    if at >= 0:
        middle = _plain(before[at + len(year):].lstrip(").").strip())
        if WORD.search(middle):
            return middle
    return _plain(starred.group("starred"))


def words(text: str, joined: bool = True) -> list[str]:
    """A text's words as they're compared: in one case, accents and look-alike letters folded, everything but letters
    and digits a gap, and a line-break hyphen joining its halves (or, with `joined` false, parting them)."""
    return WORD.findall(assay_text.matchable(BROKEN.sub("" if joined else " ", text)).casefold())


def _find(needle: list[str], hay: str) -> int:
    """Where a run of words starts in a text whose words are joined by single spaces and padded with one, counted in
    words; -1 when it isn't there."""
    if not needle:
        return -1
    at = hay.find(f" {' '.join(needle)} ")
    return -1 if at < 0 else hay.count(" ", 0, at)


def _together(wanted: list[str], hay_words: list[str], size: int) -> int:
    """The most of the wanted words that stand in any run of `size` words of the source."""
    wanted_set = set(wanted)
    counts: dict[str, int] = {}
    best = 0
    for index, word in enumerate(hay_words):
        if word in wanted_set:
            counts[word] = counts.get(word, 0) + 1
        if index >= size:
            gone = hay_words[index - size]
            if gone in wanted_set:
                counts[gone] -= 1
                if not counts[gone]:
                    del counts[gone]
        best = max(best, len(counts))
    return best


def surnames(author: str) -> list[str]:
    """The surnames an entry's author part names: "Surname, Given, Given Surname, and Given Surname", or "Roe, J., &
    Poe, A." An author with no comma is an organisation, and names none."""
    plain = re.sub(r"\([^)]*\)", " ", author).strip(" .")
    if "," not in plain:
        return []
    parts = [CONNECTORS.sub("", part.strip()) for part in re.split(r",|\s+(?:and|&)\s+", plain)]
    parts = [part for part in parts if part and part.casefold().strip(" .") not in NOT_NAMES]
    if len(parts) == 1:
        return parts if len(parts[0].split()) == 1 else []   # "Roe, et al."
    if not parts or parts[1].strip(" .").casefold().replace(".", "") in SUFFIXES:
        return []
    # Every name surname first, "Roe, Jane, & Poe, Al" or "Roe, J., & Poe, A.": surnames and given names in pairs.
    if len(parts) % 2 == 0 and all(len(part.split()) == 1 for part in parts[0::2]):
        return parts[0::2]
    found = [parts[0]]
    for part in parts[2:]:
        name = part.split()
        if name and not re.fullmatch(r"[^\W\d_]\.?", name[-1]):
            found.append(name[-1])
    return found


# How many words a source's cover runs to, where a filing gives its form, its year and what it is.
COVER = 80
# How far a filing's cover runs to the registrant's name, after the form, the period and the file number.
COVER_NAME = 160
# A title that describes a filing by its form, "Annual Report on Form 10-K for the Fiscal Year Ended ...", rather than
# giving a title the filing itself has: its cover gives the same words in another order.
FILING_FORM = re.compile(r"\bForm\s+(?:10-K|10-Q|20-F|40-F|8-K|6-K|S-1|F-1|DEF\s*14A)\b", re.I)
# A translation an entry gives in brackets after a title in another script: "成立5年... [Revenue Tops ...]".
TRANSLATION = re.compile(r"\s*\[[^\[\]]*\]\s*$")
WORD_CHARACTER = re.compile(r"[^\W_]")
# Han, kana and hangul, written without spaces between words, so a title in them is held to the text without any.
CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")
# How far into a source, in characters with no spaces, a title in those scripts is at its head.
FRONT_CHARACTERS = 3000


# The fewest characters in those scripts a title needs before it's held to the text without spaces: fewer ("报告",
# a report) stand in almost any Chinese page.
FEWEST_CJK = 4


def _in_cjk(title: str) -> bool:
    """Whether a title is written mostly in a script without spaces between words, and long enough to be found so."""
    letters = WORD_CHARACTER.findall(title)
    written = len(CJK.findall(title))
    return written >= FEWEST_CJK and written * 2 >= len(letters)


def _unspaced_at(title: str, text: str) -> tuple[int, bool] | None:
    """Where a title stands in a text when both are read without spaces, in characters, and whether it stands only
    inside a longer phrase in that script; None when it stands nowhere on its own or in such a phrase. A match whose
    edge runs into a Latin word or a number ("Thai报告" for "AI 报告") isn't the title."""
    needle = _unspaced(title)
    if not needle:
        return None
    # Where a word starts in the text without spaces is a boundary, unless only spaces part it from the word before
    # and both sides are in those scripts: a PDF's text spaces "半 年 度 报 告" a character apart.
    read = assay_text.matchable(BROKEN.sub("", text)).casefold()
    hay = ""
    starts: set[int] = set()
    last = 0
    for match in WORD.finditer(read):
        gap = read[last:match.start()]
        if not (hay and gap and gap.strip(" \t\u3000") == "" and CJK.match(hay[-1]) and CJK.match(match.group())):
            starts.add(len(hay))
        hay += match.group()
        last = match.end()
    starts.add(len(hay))
    best: tuple[int, bool] | None = None
    at = hay.find(needle)
    while at >= 0:
        end = at + len(needle)
        inside = False
        bounded = True
        for edge, outer, inner in ((at, at - 1, at), (end, end, end - 1)):
            if edge in starts:
                continue
            if CJK.match(hay[outer]) and CJK.match(hay[inner]):
                inside = True
            elif not (CJK.match(hay[outer]) or CJK.match(hay[inner])):
                bounded = False
        if bounded:
            if not inside:
                return at, False
            best = best or (at, True)
        at = hay.find(needle, at + 1)
    return best


def _unspaced(text: str) -> str:
    return "".join(words(text))


# What a company's name ends in on a cover or in an entry, set aside when the two are compared.
COVER_SUFFIXES = SUFFIXES | {"incorporated", "corporation", "company"}
# The words a filing's title describes it by, whatever the company: what's left of a title names the company.
FILING_WORDS = frozenset({"annual", "quarterly", "current", "report", "reports", "form", "10", "k", "q", "20", "f", "40", "8",
                          "6", "s", "1", "def", "14a", "fiscal", "year", "years", "period", "quarter",
                          "ended", "ending", "transition", "pursuant", "section", "13", "15", "d", "securities", "exchange",
                          "act", "of", "1934", "registration", "statement", "proxy", "filed", "filing", "sec"})
MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november",
          "december")
# How many words after "ended" a cover's period runs to: "ended December 31, 2025".
PERIOD_WORDS = 4


def _period(after: list[str]) -> tuple[str, str, str] | None:
    """The year, month and day the words after "ended" give, in either order, "" for a part they leave out; None
    when they give no year."""
    year = month = day = ""
    for word in after[:PERIOD_WORDS]:
        if word in MONTHS and not month:
            month = word
        elif re.fullmatch(r"(?:19|20)\d\d", word) and not year:
            year = word
            break
        elif re.fullmatch(r"\d{1,2}", word) and not day:
            day = word.lstrip("0")
        elif word not in MONTHS:
            break
    return (year, month, day) if year else None


def _cover_ends(cover: list[str], wanted: tuple[str, str, str]) -> bool:
    """Whether a cover gives the period an entry's title ends on, as the cover's own "ended ..." phrase: the year, and
    the month and day where the title gives them."""
    for at, word in enumerate(cover):
        if word == "ended":
            found = _period(cover[at + 1:])
            if found and all(not part or part == got for part, got in zip(wanted, found, strict=True)):
                return True
    return False


def _company(name: list[str]) -> list[str]:
    while len(name) > 1 and name[-1] in COVER_SUFFIXES:
        name = name[:-1]
    return name


def _cover_names(author: str, title_words: list[str], head: str) -> bool:
    """Whether a filing's cover names the company or person the entry gives as its author, or else the company its
    title names (an entry citing the SEC as author names the filer in its title)."""
    named = surnames(author)
    if named and any(_find(words(surname), head) >= 0 for surname in named):
        return True
    organisation = _company(words(re.sub(r"\([^)]*\)", " ", author)))
    if organisation and _find(organisation, head) >= 0:
        return True
    rest = [word for word in title_words if word not in FILING_WORDS and word not in STOPWORDS and word not in MONTHS
            and not word.isdigit()]
    return bool(rest) and all(f" {word} " in head for word in rest)


def _title(title: str, text: str, author: str = "") -> Finding | None:
    original = title
    bare = TRANSLATION.sub("", title)
    if _in_cjk(bare):
        # A PDF's text spaces a Chinese title as it's laid out ("2025 年年度报告"), and its words have no spaces between
        # them, so it's held to the text with none; its translation in brackets isn't the source's.
        title = bare
        found_at = _unspaced_at(title, text)
        if found_at is not None:
            at, inside = found_at
            if inside:
                return Finding(WARN, "title", original, "the title is in the source only as part of a longer phrase (as "
                               "\"年度报告\" stands in \"半年度报告\"): check that the address is this work's")
            return None if at <= FRONT_CHARACTERS else Finding(
                WARN, "title", original, "the title is in the source only far from its start, where a work it cites or "
                "links to would be: check that the address is this work's")
    joined, apart = words(text), words(text, joined=False)
    hays = [" " + " ".join(joined) + " ", " " + " ".join(apart) + " "]
    wanted = words(title)
    if not wanted:
        return None
    found = [at for hay in hays for at in (_find(wanted, hay), _find(words(title, joined=False), hay)) if at >= 0]
    if found:
        if min(found) <= FRONT:
            return None
        return Finding(WARN, "title", original, f"the title is in the source only far from its start (word {min(found)}), "
                       "where a work it cites or links to would be: check that the address is this work's")
    describing = list(dict.fromkeys(word for word in wanted if word not in STOPWORDS)) or list(dict.fromkeys(wanted))
    size = len(wanted) + SLACK
    together = max(_together(describing, joined, size), _together(describing, apart, size))
    head = set(joined[:COVER]) | set(apart[:COVER])
    cover = [" " + " ".join(hay_words[:COVER_NAME]) + " " for hay_words in (joined, apart)]
    period = _period(wanted[wanted.index("ended") + 1:]) if "ended" in wanted else None
    if (FILING_FORM.search(original) and len(describing) > 2 and all(word in head for word in describing)
            and any(_cover_names(author, wanted, hay) for hay in cover)
            and (period is None or any(_cover_ends(hay_words[:COVER_NAME], period) for hay_words in (joined, apart)))):
        # A title that describes the work, as "Annual Report on Form 10-K for the Fiscal Year Ended ...", in words its
        # cover gives in another order: on the cover of the company the entry names, for the period it ends.
        return Finding(WARN, "title", original, f"the title isn't in the source as written, but all {len(describing)} of its "
                       "describing words are on its cover, at its start: check it against the source's own title")
    if len(describing) > 2 and together / len(describing) >= MOST_WORDS:
        return Finding(WARN, "title", original, f"the title isn't in the source as written, though {together} of its "
                       f"{len(describing)} describing words stand together there: check it against the source's own title")
    return Finding(FAIL, "title", original, "the title isn't in the source at this address: the entry may name another work, "
                   "or one that doesn't exist")


def title_absent(title: str, text: str) -> bool:
    """Whether a title is so far from a source that it can't be a description of it: not there as written, and fewer
    than half its describing words anywhere in it. The lenient test, for a note's own description of a page."""
    wanted = words(title)
    if not wanted:
        return False
    hays = [" " + " ".join(words(text, joined)) + " " for joined in (True, False)]
    if any(_find(wanted, hay) >= 0 for hay in hays):
        return False
    describing = list(dict.fromkeys(word for word in wanted if word not in STOPWORDS)) or list(dict.fromkeys(wanted))
    present = sum(any(f" {word} " in hay for hay in hays) for word in describing)
    return present / len(describing) < 0.5


def judge(author: str, year: str, title: str, text: str) -> list[Finding]:
    """What of an entry's author, year and title the source's text doesn't bear out. A part the entry doesn't give,
    or gives as "", isn't judged."""
    if placeholder(text):
        return [Finding(WARN, "source", "", "the stored text reads as a placeholder (a bot check or a page asking for "
                        "JavaScript), not the work: gather the page's text by hand, or fetch it again")]
    hay = " " + " ".join(words(text)) + " "
    found: list[Finding] = []
    wrong = _title(title, text, author)
    if wrong is not None:
        found.append(wrong)
    named = surnames(author)
    if named:
        for surname in named:
            if _find(words(surname), hay) < 0:
                found.append(Finding(WARN, "author", surname, f"{surname}, an author the entry names, isn't in the source"))
    elif author.strip(" ."):
        # A company's suffix is written many ways ("Ltd.", "Limited", none), so the name is held without it.
        organisation = words(re.sub(r"\([^)]*\)", " ", author))
        while len(organisation) > 1 and organisation[-1] in SUFFIXES:
            organisation.pop()
        if organisation and _find(organisation, hay) < 0:
            found.append(Finding(WARN, "author", author.strip(" ."), "the author the entry names isn't in the source"))
    dated = YEAR.match(year.strip().rstrip("."))
    if dated and f" {dated.group(1)} " not in hay:
        found.append(Finding(WARN, "year", dated.group(1), f"the entry's year, {dated.group(1)}, isn't in the source"))
    return found
