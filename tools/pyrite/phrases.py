"""Families of wording a posting uses to say one thing, by the name a flag under [scoring] in search.toml calls each by.

Employers word these dozens of ways, too many for a pattern anyone would want to write or paste, so each family is kept
here with its tests (tools/tests/test_flags.py) and search.toml says only its name: ['Clearance or citizenship',
'@clearance', 8]. A name stands for its pattern anywhere in a flag's own, so '@clearance|polygraph' adds a word of yours.

Each is a regular expression read in any case over the title and the posting, through search(). What a posting says isn't
needed isn't a hit, so most of each is the ways of saying no. An offer is held to more: search() also reads the sentence
around it, and one that takes it back, limits it or asks isn't an offer (#613). Add a wording to the family's table in the tests, both ways, before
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
            r"(?: (?:be|able to|unable to|have the ability to|in a position to|willing to|prepared to|ready to|open to|been|going to|looking to|planning to|"
            r"currently|presently|typically|generally|normally|ever|always|successfully|at this time)){0,3}")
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
    # "Neither we nor our clients are able to sponsor visas."
    r"\bneither (?:[\w.&'’-]+ ){1,4}nor (?:[\w.&'’-]+ ){1,4}?(?:(?:is|are|will|can|do|does) (?:(?:currently|be|able to|willing to) ){0,3})?"
    rf"(?:sponsors?\b{_NOT_A_VISA}|(?:offers?|provides?) {_FOR_WORK}sponsorships?\b{_NOT_A_VISA})",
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
_WE_WILL = (r"(?:\b(?:we|will|can|do|does|company|employer|also|happily|gladly)"
            r"|(?<!not )(?<!not currently )(?<!n.t )\b(?:able|willing|happy|open|glad|pleased|proud|ready|prepared) to)"
            r" (?:(?:also|currently|gladly|happily|proudly|routinely) )?")

# A posting that says it sponsors work visas. Only wordings that promise it, and search() passes over one whose sentence
# takes it back.
SPONSORS = "|".join([
    rf"{_WE_WILL}sponsor(?:ing)? {_ON_TO}{_VISA}",
    rf"(?<!never )(?<!longer )\bsponsors {_ON_TO}{_VISA}",
    r"\bwe (?:(?:do|can|will|gladly|happily) )?sponsor\s?(?:[.!;\n]|$)",
    rf"(?:{_WE_WILL}(?:offer|provide|support)|(?<!never )(?<!longer )\b(?:offers|provides|offering|providing)) {_ON_TO}"
    r"(?:visa|h-?1-?b|immigration|work permit|green[- ]card) (?:transfer )?sponsorship\b(?! (?:is |are |will )?(?:un|not?\b))",
    r"(?<!\bno )(?<!\bno visa )(?<!\bno h1b )(?<!\bno h-1b )(?<!\bno work visa )(?<!\bno immigration )(?<!\bno employment )"
    rf"(?<!\bno employer )(?<!\bor )(?<!\bor visa ){_OTHER_SPONSORSHIP}"
    r"\bsponsorships? (?:for (?:[\w-]+ ){1,5}?)?(?:(?:is|are|can be|will be) )?(?:also |currently )?"
    r"(?:available|offered|provided)\b(?! ?[:?-] ?(?:no\b|not)| of )",
    r"(?<!not )(?<!not be )(?<!n.t )\beligible for (?:visa|h-?1-?b|work visa|immigration|employer) sponsorship",
    r"\bsponsorship(?: available| offered| provided)?\s?[:?-] ?(?:yes|available)\b",
])

FAMILIES = {"clearance": CLEARANCE, "no-sponsorship": NO_SPONSORSHIP, "sponsors": SPONSORS}

# Where a sentence ends: a full stop with something other than a small letter after it. Not the one after a lone letter,
# as in "U.S. Person", "e.g." and an initial.
SENTENCE_STOP = r"(?<!\b[A-Za-z])[.!?]+[\"”’)\]]*(?=\s+[^\sa-z])"
# Words a line can break after with its sentence going on.
_GOES_ON = ("a", "an", "and", "any", "are", "be", "cannot", "for", "is", "nor", "not", "of", "or", "our", "the", "to", "unable", "we", "will")
# And where one thing a posting says ends and the next starts: there, at a bullet or a table's cell, and at a line's end,
# unless the next line goes on with the sentence.
_NEXT = re.compile(SENTENCE_STOP + r"|\s[•·▪●|]\s|\n[ \t\r]*\n|(?<!\s)(?<!,)"
                   + "".join(rf"(?<! {word})" for word in _GOES_ON)
                   + r"[ \t\r]*\n(?=\s*[^\sa-z])")
# How far around an offer its sentence is read.
_ROOM = 600
# Words that take nothing back, though they hold one that could.
_HARMLESS = re.compile(r"\bat no (?:\w+ )?(?:cost|charge|expense)|\bnot (?:only|just)\b|\bno matter\b|\b(?:do not|don.t|no need to) (?:worry|hesitate)\b"
                       r"|\bif (?:you|they|the candidate|a candidate|one is|it.s|it is) (?:need|require|don.t have|do not have)\w*\b"
                       r"|\bif (?:needed|required|necessary)\b|\bwhether or not\b", re.I)
# What makes an offer in the same sentence no plain offer: a refusal, however far from the verb, a condition or a doubt,
# an exception, a time that's past or to come, or a visa that's yours to sponsor.
_DOUBT = re.compile("|".join([
    r"\b(?:not|no|never|none|nor|neither|nobody|nothing|cannot|unable|without|hardly|barely|scarcely|rarely|seldom|few of|zero|far from|n/a)\b",
    r"\b(?:but|however|though|although)\b",
    r"n['’`]t\b|\b(?:ca|wo|do|does|did|is|are|was|were|would|could|should)nt\b",
    r"\b(?:unlikely|improbable|impossible|unfortunately|sadly|regret\w*|sorry|unavailable|ineligible|unwilling|reluctant|doubt\w*)\b",
    r"\b(?:refus\w+|declin\w+|ceas\w+|stopp\w+|paus\w+|suspend\w+|halt\w+|froze\w*|on hold|lack\w*|difficult|too \w+ to)\b",
    r"\b(?:may|might|could|if|unless|whether|perhaps|maybe|possibl[ey]|potentially|consider\w*|depend\w*|discretion\w*|case[- ]by[- ]case)\b",
    r"\b(?:subject to|contingent|assuming|as long as|provided (?:that|you|the)|pending|only|until|once)\b",
    r"\b(?:except\w*|exclud\w+|exempt\w*|other than|apart from|aside from)\b",
    r"\b(?:some|certain|select(?:ed)?|specific|particular|limited|other|most|rare|exceptional) (?:\w+ )?"
    r"(?:roles?|positions?|jobs?|openings?|teams?|offices?|locations?|countries|levels?|candidates?|hires?|cases?|circumstances|situations)\b",
    r"\b(?:used to|formerly|previously|historically|in the past|(?:was|were|been) (?:\w+ )?(?:able|willing|happy|open|glad|ready|prepared))\b",
    r"\b(?:hop(?:e|es|ing)|plan(?:s|ning)?|aim(?:s|ing)?|intend(?:s|ing)?|working) (?:to|towards?|that)\b|\b(?:next year|eventually|some ?day)\b",
    r"\b(?:your|their|his|her|my) own\b|\b(?:yourself|themselves)\b",
]), re.I)
# The next thing said, when it takes back the offer before it: a bare "No", "Not for this role", "This one isn't eligible".
_TAKEN_BACK = re.compile(
    r"\W*(?:(?:no|not|none|n/a)(?:\s*(?:[.,;:!)\n]|$)|\s+(?=for\b|in\b|at\b|on\b|to\b|every|all\b|this|yet|currently|offered|available))"
    r"|(?:however|but|unfortunately|sadly|except|that said)\b"
    r"|(?:this|the) (?:role|position|job|opening|posting|team|one)\b[^.\n]{0,60}(?:\bnot\b|n['’]t\b|\binelig|\bexclu|\bexempt|\bexcept))", re.I)


def _taken_back(text: str, start: int, end: int) -> int | None:
    """Where to read on from when the offer at start:end isn't a plain one, for what its sentence or the next one says, or
    None when it is."""
    # A bounded stretch each side, so a posting on one long line is read once and not once per offer.
    begins = max((stop.end() for stop in _NEXT.finditer(text, max(0, start - _ROOM), start + 1) if stop.end() <= start),
                 default=max(0, start - _ROOM))
    stop = _NEXT.search(text, end, end + _ROOM)
    ends = stop.start() if stop else min(len(text), end + _ROOM)
    question = text.find("?", end, stop.end() if stop else ends)
    after = text[question + 1 if question >= 0 else stop.end() if stop else ends:][:_ROOM]
    said = _HARMLESS.sub(" ", text[begins:ends])
    if _DOUBT.search(said) or _TAKEN_BACK.match(after) or question >= 0 and not re.match(r"\W*yes\b", after, re.I):
        return ends
    return None


# What each family has somewhere in every wording of it, in small letters, so a posting with none of these is passed over
# unread, and one with some is read only around them (#617). A new wording without one of these needs its own here.
_HOLDS = {"clearance": ("clearance", "ts/sci", "top secret", "citizen", "s person", "s. person", "a person", "a. person", "green card",
                        "green-card", "itar", "traffic in arms", "export"),
          "no-sponsorship": ("sponsor", "visa support"), "sponsors": ("sponsor",)}
# How far around one of those words a wording can reach, and how near that stretch's end a match may have been cut short.
_REACH, _EDGE = 500, 150

_NAMED = re.compile(rf"(?<![\w\\])@({'|'.join(FAMILIES)})(?![\w-])")
_NAME_ALONE = re.compile(r"@[\w-]+")


@lru_cache(maxsize=256)
def expand(pattern: str) -> str:
    """A flag's pattern with each family it names written out. Any other @ is left as it is."""
    return _NAMED.sub(lambda name: f"(?:{FAMILIES[name[1]]})", pattern)


@lru_cache(maxsize=256)
def _compiled(pattern: str) -> re.Pattern[str]:
    return re.compile(expand(pattern), re.I)


def _first(pattern: str, text: str, start: int) -> re.Match[str] | None:
    """The first match from `start` on. A family named alone is read only around the words it can't do without."""
    regex = _compiled(pattern)
    small = text.lower() if pattern[:1] == "@" and pattern[1:] in FAMILIES and len(text) > _REACH else ""
    if len(small) != len(text):  # A short text, a pattern of your own, or a letter whose small form is longer, as İ's is.
        return regex.search(text, start)
    found = []
    for word in _HOLDS[pattern[1:]]:
        at = small.find(word, start)
        while at >= 0:
            found.append(at)
            at = small.find(word, at + 1)
    begin = end = start
    for at in sorted(found):
        if at + _REACH // 2 < end:
            continue  # Read already, with room after it.
        begin, end = max(start, at - _REACH), at + _REACH
        match = regex.search(text, begin, end)
        if match and match.end() > end - _EDGE:
            match = regex.search(text, begin)
        if match:
            return match
    return None


@lru_cache(maxsize=256)
def _without_offers(pattern: str) -> str:
    """A flag's pattern with @sponsors taken out, so what else it looks for is found whatever becomes of an offer."""
    return _NAMED.sub(lambda name: "(?!)" if name[1] == "sponsors" else name[0], pattern)


def search(pattern: str, text: str) -> re.Match[str] | None:
    """The first place a flag's pattern matches, in any case. Every reader of a flag looks through this, so a family is
    judged once: an offer of sponsorship counts only where its sentence doesn't take it back."""
    other = _without_offers(pattern)
    if other == pattern:
        return _first(pattern, text, 0)
    found, offer = _first(other, text, 0) if other != "(?!)" else None, _first(pattern, text, 0)
    while offer:
        on = _taken_back(text, offer.start(), offer.end())
        if on is None:
            break
        offer = _first(pattern, text, max(on, offer.end()))
    return min(filter(None, (found, offer)), key=lambda match: match.start(), default=None)


def names(pattern: str) -> set[str]:
    """The families a flag's pattern names."""
    return set(_NAMED.findall(pattern))


def unknown(pattern: str) -> bool:
    """Whether a pattern is a name and nothing else, and no family has it: a misspelling, which would match nothing."""
    return bool(_NAME_ALONE.fullmatch(pattern)) and pattern[1:] not in FAMILIES
