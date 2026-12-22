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
    r"(?! (?:\w+ )?not (?:\w+ )?(?:requir|need|necess)| \w+n.t (?:requir|need|necess)"
    r"|(?: required)?\s?[:?-] ?(?:no\b|none|not (?:requir|need|necess)))",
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

# The words between a verb and "sponsorship" when it's a work visa's: "any employment visa sponsorship".
_FOR_WORK = (r"(?:(?:an?|any|the|new|current|future|or|and|employer|employment|employee|work|visas?|h-?1-?b|immigration|company|"
             r"permit|authorization|related)[ /-]){0,6}")
# After "sponsor", what makes it a sponsorship of something else.
_NOT_A_VISA = (r"(?! (?:(?:of|for|our|any|the|local|external|industry|community|clinical|political|sports?|charity|third-party|outside) ){0,3}"
               r"(?:events?|conferences?|meetups?|hackathons?|teams?|trade shows?|booths?|charit|content|posts?|clubs?|deals?|campaigns?|"
               r"packages?|podcasts?|athletes?|stud(?:y|ies)|trials?)\b)")
_REFUSED = (r"(?:\b(?:not|cannot|unable to|no longer|never)|n.t)"
            r"(?: (?:be|able to|unable to|have the ability to|in a position to|currently|presently|typically|generally|normally|ever|always|successfully|"
            r"at this time)){0,3}")
_OTHER_SPONSORSHIP = r"(?<!ship and )(?<!event )(?<!events )(?<!conference )(?<!executive )(?<!team )"

# A posting that says it won't sponsor a work visa, or takes only people who don't need one.
NO_SPONSORSHIP = "|".join([
    rf"{_REFUSED} (?:sponsor(?:ing)?\b{_NOT_A_VISA}"
    rf"|(?:offer|provid|support|extend|consider)(?:e|ing)? (?:{_FOR_WORK}sponsorships?\b{_NOT_A_VISA}|visa support))",
    rf"{_OTHER_SPONSORSHIP}\bsponsorships?(?: (?:for|to) (?:[\w-]+ ){{1,6}}?| )"
    r"(?:(?:is|are|will|can|may) (?:currently )?not|cannot|isn.t|aren.t|won.t|can.t|not) "
    r"(?:(?:be|currently|being|presently|something we|can) ){0,2}(?:available|offer|provid|possible|support|an option|considered)",
    r"\bsponsorships? (?:is |are )?unavailable",
    r"\bsponsorship(?: available| offered| provided)?\s?[:?-] ?(?:no\b|not (?:available|offered|provided)|none)",
    rf"\bneither {_FOR_WORK}sponsorship",
    # "No sponsorship is required" says it isn't needed, not that there's none.
    rf"\bno (?:relocation (?:assistance )?(?:or|and) )?{_FOR_WORK}sponsorships?\b"
    rf"(?! (?:\w+ ){{0,2}}(?:requir|need|necess)| of (?!visa|h-?1b|work)){_NOT_A_VISA}",
    # Said of who may apply. "This role does not require sponsorship" isn't.
    rf"\bwithout (?:(?:the|a|any|need|needing|for|requiring|current|now|in|or|future) ){{0,8}}{_FOR_WORK}sponsor(?:ship)?\b"
    r"(?! from (?:leader|exec|manag))",
    r"(?:must|who|candidates|applicants) (?:(?:do|does|will|must|should|can) )?not (?:[\w,]+ ){0,6}?"
    rf"requir(?:e|ing) {_FOR_WORK}sponsorship",
    r"\bnot (?:be )?(?:considering|considered?|accept(?:ing)?) (?:candidates|applicants|applications)[^.\n]{0,30} "
    rf"(?:requir|need)(?:e|ing)? {_FOR_WORK}sponsorship",
    rf"(?:requir|need)(?:e|ing)? {_FOR_WORK}sponsorship[^.\n]{{0,60}}? (?:not be (?:considered|eligible)|not apply|ineligible)",
    rf"(?:\bnot|n.t) (?:be )?eligible for {_FOR_WORK}sponsorship",
])

_VISA = r"(?:visas?|h-?1-?b|green[- ]cards?|work permits?|work authori[sz]ation|immigration|o-?1|tn)\b"
# The words between, none of which may take it back: "we offer great pay but are unable to provide visa sponsorship".
_ON_TO = (r"(?:(?!(?:not?|never|unable|cannot|without|nor|neither|events?)\b|\w+n.t\b)[^\s.]+ ){0,8}?")
_WE_WILL = (r"(?:\b(?:we|will|can|do|does|may|company|employer|also|happily|gladly)"
            r"|(?<!not )(?<!not currently )(?<!n.t )\b(?:able|willing|happy|open|glad|pleased|proud|ready|prepared) to)"
            r" (?:(?:also|currently|gladly|happily|proudly|routinely) )?")

# A posting that says it sponsors work visas. Only wordings that promise it, so nothing around a refusal counts.
SPONSORS = "|".join([
    rf"{_WE_WILL}sponsor(?:ing)? {_ON_TO}{_VISA}",
    rf"(?<!never )(?<!longer )\bsponsors {_ON_TO}{_VISA}",
    r"\bwe (?:(?:do|can|will|gladly|happily) )?sponsor\s?(?:[.!;\n]|$)",
    rf"(?:{_WE_WILL}(?:offer|provide|support)|(?<!never )(?<!longer )\b(?:offers|provides|offering|providing)) {_ON_TO}"
    r"(?:visa|h-?1-?b|immigration|work permit|green[- ]card) (?:transfer )?sponsorship\b(?! (?:is |are |will )?(?:un|not?\b))",
    r"(?<!\bno )(?<!\bno visa )(?<!\bno h1b )(?<!\bno h-1b )(?<!\bno work visa )(?<!\bno immigration )(?<!\bno employment )"
    rf"(?<!\bno employer )(?<!\bor )(?<!\bor visa ){_OTHER_SPONSORSHIP}"
    r"\bsponsorships? (?:for (?:[\w-]+ ){1,5}?)?(?:(?:is|are|may be|can be|will be) )?(?:also |currently )?"
    r"(?:available|offered|provided|possible)\b(?! ?[:?-] ?(?:no\b|not)| of )",
    r"(?<!not )(?<!not be )(?<!n.t )\beligible for (?:visa|h-?1-?b|work visa|immigration|employer) sponsorship",
    r"\bsponsorship(?: available| offered| provided)?\s?[:?-] ?(?:yes|available)\b",
])

FAMILIES = {"clearance": CLEARANCE, "no-sponsorship": NO_SPONSORSHIP, "sponsors": SPONSORS}

_NAMED = re.compile(rf"(?<![\w\\])@({'|'.join(FAMILIES)})(?![\w-])")
_NAME_ALONE = re.compile(r"@[\w-]+")


@lru_cache(maxsize=256)
def expand(pattern: str) -> str:
    """A flag's pattern with each family it names written out. Any other @ is left as it is."""
    return _NAMED.sub(lambda name: f"(?:{FAMILIES[name[1]]})", pattern)


def unknown(pattern: str) -> bool:
    """Whether a pattern is a name and nothing else, and no family has it: a misspelling, which would match nothing."""
    return bool(_NAME_ALONE.fullmatch(pattern)) and pattern[1:] not in FAMILIES
