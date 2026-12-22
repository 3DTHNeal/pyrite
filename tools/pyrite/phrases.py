"""Families of wording a posting uses to say one thing, by the name a flag under [scoring] in search.toml calls each by.

Employers word these dozens of ways, too many for a pattern anyone would want to write or paste, so each family is kept
here with its tests (tools/tests/test_flags.py) and search.toml says only its name: ['Clearance or citizenship',
'@clearance', 8]. A name stands for its pattern anywhere in a flag's own, so '@clearance|polygraph' adds a word of yours.

Each is a regular expression read in any case over the title and the posting. What a posting says isn't needed isn't a
hit, so most of each is the ways of saying no. Add a wording to the family's table in the tests, both ways, before
changing one, and raise score.VERSION, since postings already stored would be flagged otherwise.
"""
import re
from functools import lru_cache

US = r"(?:u\.?s\.?a?|united states)"

# A security clearance, U.S. citizenship, or being a U.S. person: a citizen, a green card holder or someone given refuge,
# which is what the export-control rules (ITAR and EAR) ask for.
CLEARANCE = "|".join([
    # A clearance, unless the words before or after it say none is needed.
    r"(?<!\bno )(?<!\bno active )(?<!\bwithout )(?<!\bwithout a )(?<!\brequire )(?<!\brequire a )(?<!\brequire an )"
    r"(?<!\brequire an active )(?<!\bneed a )(?<!\bcitizenship or a )"
    r"(?:\b(?:active|security|(?<!top )secret|dod|government|public trust) clearances?\b|\bts/sci\b|top secret)"
    r"(?! (?:\w+ )?not (?:\w+ )?(?:requir|need|necess)| \w+n.t (?:requir|need|necess))",
    # Citizenship.
    rf"must be (?:an? )?(?:{US} citizen|citizens? of the {US})",
    rf"\b{US} citizens? only|\bmust (?:have|hold) {US} citizenship",
    rf"(?<!\bno )\b{US} citizenship (?:status )?(?:is |will be )?(?:requir(?!ement)|need|mandatory|necessary)",
    rf"(?<!not )(?<!n.t )requir(?:es?|ing) {US} citizenship",
    # U.S. persons. "Across the U.S. Persons with disabilities..." is two sentences.
    r"(?<!not need to be a )(?<!n.t need to be a )(?<!not have to be a )(?<!n.t have to be a )(?<!non-)"
    rf"\b{US} persons?\b(?! with (?:a )?disabilit)",
    r"\bcitizens?(?:,|,? (?:and/)?or|,? and) (?:an? |valid )?green[- ]card holder",
    r"\bcitizens?,? (?:and/)?or (?:an? )?(?:lawful |legal )?permanent resident",
    r"must (?:have|hold|possess|be) [^.\n]{0,40}\bgreen[- ]card|green[- ]card holders? only",
    # The rules by name, and work or things they cover.
    r"(?<!not )(?<!subject to )(?<!subject to the )\b(?:itar\b|international traffic in arms|export administration regulation)",
    r"(?<!not )(?<!n.t )subject to (?:the )?(?:itar\b|international traffic in arms|export administration regulation)",
    r"(?<!not )(?<!n.t )\bexport[- ]controlled",
    r"(?<!not subject to )(?<!n.t subject to )(?<!not subject to u\.s\. )"
    r"\bexport[- ]controls? (?:law|regulation|rule|requirement|restriction|compliance|licen[cs])",
    rf"(?<!not )(?<!n.t )(?<!not subject to )(?<!n.t subject to )(?:\b{US}|\bsubject to) export controls?\b",
])

FAMILIES = {"clearance": CLEARANCE}

_NAMED = re.compile(rf"(?<![\w\\])@({'|'.join(FAMILIES)})(?![\w-])")
_NAME_ALONE = re.compile(r"@[\w-]+")


@lru_cache(maxsize=256)
def expand(pattern: str) -> str:
    """A flag's pattern with each family it names written out. Any other @ is left as it is."""
    return _NAMED.sub(lambda name: f"(?:{FAMILIES[name[1]]})", pattern)


def unknown(pattern: str) -> bool:
    """Whether a pattern is a name and nothing else, and no family has it: a misspelling, which would match nothing."""
    return bool(_NAME_ALONE.fullmatch(pattern)) and pattern[1:] not in FAMILIES
