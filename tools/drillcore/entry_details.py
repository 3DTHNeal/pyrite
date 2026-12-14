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
PLACEHOLDER = re.compile(r"just a moment|enable javascript|checking your browser|captcha|access denied|are you a robot|"
                         r"cookies to continue|verify you are human", re.I)
PLACEHOLDER_CHARS = 2000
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


def _title(title: str, text: str) -> Finding | None:
    joined, apart = words(text), words(text, joined=False)
    hays = [" " + " ".join(joined) + " ", " " + " ".join(apart) + " "]
    wanted = words(title)
    if not wanted:
        return None
    found = [at for hay in hays for at in (_find(wanted, hay), _find(words(title, joined=False), hay)) if at >= 0]
    if found:
        if min(found) <= FRONT:
            return None
        return Finding(WARN, "title", title, f"the title is in the source only far from its start (word {min(found)}), "
                       "where a work it cites or links to would be: check that the address is this work's")
    describing = list(dict.fromkeys(word for word in wanted if word not in STOPWORDS)) or list(dict.fromkeys(wanted))
    size = len(wanted) + SLACK
    together = max(_together(describing, joined, size), _together(describing, apart, size))
    if len(describing) > 2 and together / len(describing) >= MOST_WORDS:
        return Finding(WARN, "title", title, f"the title isn't in the source as written, though {together} of its "
                       f"{len(describing)} describing words stand together there: check it against the source's own title")
    return Finding(FAIL, "title", title, "the title isn't in the source at this address: the entry may name another work, "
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
    if len(text) < PLACEHOLDER_CHARS and PLACEHOLDER.search(text):
        return [Finding(WARN, "source", "", "the stored text reads as a placeholder (a bot check or a page asking for "
                        "JavaScript), not the work: gather the page's text by hand, or fetch it again")]
    hay = " " + " ".join(words(text)) + " "
    found: list[Finding] = []
    wrong = _title(title, text)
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
