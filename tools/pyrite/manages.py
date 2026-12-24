"""Whether a job manages people, manages a product or program, or is an individual contributor's own work.

A track is a subject, and the first one whose title words match takes the posting, so "AI systems" holds an inference
engineer, that team's manager and its program manager alike. This is the other half of the question, read when the page
is drawn and never stored, so it changes no score, no track and nothing a posting is kept or dropped by.

The title decides wherever it can, by the word that names the role rather than any word in it: "Print Head Engineer" is
an engineer and "Engineer, Workload Manager" is too. A lead, or a manager of something that's neither a team nor a
product, may or may not have people, so for those alone the posting is asked whether it speaks of reports."""
import re

PEOPLE, WORK, OWN = "people", "work", "own"

# Where a title's parts divide: "Engineering Manager, Inference", "Director - Robotics", "Engineer (Tech Lead)".
_PARTS = re.compile(r"\s*[,:;|()\[\]]\s*|\s+[-–—]+\s*|[-–—]+\s+")
# What a role is over, or for, isn't the role: "Head of Print Engineering", "Assistant to the Director".
_OVER = re.compile(r"\s(?:of|for|to|at|in|with)\s.*", re.I)
_LEVEL = r"(?:senior|sr\.?|staff|principal|associate|assistant|deputy|global|regional|interim|acting|executive|founding)"
_VP = r"(?:[sea]?vp|vice[\s-]+president)"
# The words that name a role. The last one in a part is the role: a "Head Engineer" is an engineer.
_ROLE = re.compile(
    r"\b(?:(?P<own>engineer|developer|architect|scientist|researcher|programmer|designer|analyst|specialist|technician"
    r"|consultant|assistant|administrator|strategist|technologist|fellow"
    r"|sde|sdet|swe|sre|mts|member)"
    rf"|(?P<vp>{_VP})"
    r"|(?P<people>(?<!account )(?<!program )director|supervisor|chief(?:\s+[\w&]+){1,3}\s+officer|c[teoip]o)"
    r"|(?P<manager>managers?|mgr\.?)"
    r"|(?P<work>tpm|(?:account|program)\s+director|(?:product|program|project)\s+owner))(?!\w|['’]s)", re.I)
_HEAD = re.compile(rf"(?:{_LEVEL}\s+)*head|.*\b(?:engineering|software|firmware|hardware|technology|department|product|group)\s+head", re.I)
_LEAD = re.compile(r"\blead(?:er)?\b", re.I)
_MANAGES_WORK = re.compile(r"\b(?:product|program(?:me)?|project|portfolio|account)$", re.I)
_MANAGES_TEAM = re.compile(r"(?:^|\b(?:engineering|engineers?|software|firmware|hardware|(?<!business )development|team|group|department"
                           r"|section|people|general|lead|machine learning|ml|ai|(?:data|applied|research) science|research|r&d|robotics?"
                           r"|controls?|autonomy|simulation|embedded(?: systems?)?|design|test|qa|verification|validation|sre|site reliability|devops"
                           r"|electrical|mechanical))$", re.I)
_LAST_LEVEL = re.compile(rf"(?:^|\s+|(?<=[/&])){_LEVEL}$", re.I)
_WORK_NAMED = re.compile(r"\b(?:product|program|project)\s+management\b", re.I)

# A posting that says the job has people. Each is read with what comes just before it, in case that says it has none.
_REPORTS = re.compile(
    r"\bdirect reports?\b|\b(?:be|as) (?:the|a) people manager\b|\bpeople manager for\b|\b(?:conduct|deliver|write|lead)\w* performance reviews\b"
    r"|\bpeople leadership (?:role|responsibilit)|\byears?\b[^.\n]{0,30}\bpeople management\b"
    r"|\b(?:lead|manag|supervis)(?:e|ing)? (?:an?|the|your|our) (?:[\w-]+,? ){0,4}team of\b|\bmanag(?:e|ing) (?:an?|the|your|our) (?:[\w-]+,? ){0,3}team\b"
    r"|\b(?:manag|supervis)(?:e|ing) (?:[\w-]+ ){0,3}(?:teams|engineers|people|managers)\b"
    r"|\b(?:lead|build|manage|hire|coach|mentor|develop|grow)(?:, \w+){0,4},? (?:and|&) (?:lead|manage|coach|mentor|develop|grow|scale)"
    r" (?:an?|the|your|our) (?:[\w-]+,? ){0,5}(?:team|engineers|organization)\b"
    r"|\bhir(?:e|ing)(?:, [\w-]+){0,4},? (?:and|&) (?:develop|grow|manag|mentor|coach|retain)(?:e|ing)?\b", re.I)
_NONE = re.compile(r"\b(?:no|not(?! only\b)|without|zero|0|never|cannot|nor)\b|n['’]t\b", re.I)
# "Direct reports: None", and experience of a team that's only wished for.
_NONE_AFTER = re.compile(r"\s*[:–-]\s*(?:none|no|zero|0|n/a)\b|[^.;\n]{0,30}\b(?:is|are|would be) (?:an? (?:\w+ )?plus|not (?:required|needed)|nice)\b", re.I)
_SAID_OWN = re.compile(r"\bthis is an? (?:[\w-]+ ){0,2}(?:individual contributor|IC)(?: \(IC\))? (?:role|position)\b", re.I)
_SENTENCE = re.compile(r"[.!?;\n]")


def _has_reports(description: str) -> bool:
    if _SAID_OWN.search(description):
        return False
    for found in _REPORTS.finditer(description):
        before = _SENTENCE.split(description[max(0, found.start() - 60):found.start()])[-1]
        if not _NONE.search(before) and not _NONE_AFTER.match(description, found.end()):
            return True
    return False


def _by_role(part: str, later: list[str], description: str) -> str:
    """What the last role word in one part of a title says, or "" when the part has none."""
    roles = list(_ROLE.finditer(part))
    if not roles:
        return PEOPLE if _HEAD.fullmatch(part) else ""
    role = roles[-1]
    if role["own"]:
        # "Senior Director Process Engineer" is a director whose title lost its "of" or its comma.
        return PEOPLE if any(found["people"] for found in roles) else OWN
    if role["vp"]:
        # At a bank it's a grade, not a job: "Vice President, Software Engineer".
        after = next((found for rest in later for found in _ROLE.finditer(rest)), None)
        return OWN if after and after["own"] else PEOPLE
    if role["people"]:
        return PEOPLE
    if role["work"]:
        return WORK
    over = part[:role.start()].strip()
    while _LAST_LEVEL.search(over):
        over = _LAST_LEVEL.sub("", over)
    # "Director/Senior Manager", and "Software Engineer/Manager", who is over the engineers.
    if any(found["people"] for found in roles) or (over.endswith(("/", "&")) and len(roles) > 1 and roles[-2]["own"]):
        return PEOPLE
    over = over.rstrip(" /&")
    if _MANAGES_WORK.search(over):
        return WORK
    return PEOPLE if _MANAGES_TEAM.search(over) or _has_reports(description) else WORK


def read(title: str | None, description: str | None = "") -> str:
    """PEOPLE, WORK or OWN, for a posting's title and, where the title leaves it open, its text."""
    # A board's title is untrusted, and one of thousands of spaces or dashes would hold up every load of the page.
    title, description = " ".join((title or "")[:300].split()), description or ""
    parts = [_OVER.sub("", part).strip() for part in _PARTS.split(title) if part.strip()]
    for at, part in enumerate(parts):
        said = _by_role(part, parts[at + 1:], description)
        if said:
            return said
    # A lead says the least, so any other role in the title goes before it: "Lead, Technical Program Manager".
    for part in parts:
        lead = _LEAD.search(part)
        if lead:
            if _has_reports(description):
                return PEOPLE
            return WORK if _MANAGES_WORK.search(part[:lead.start()].strip()) else OWN
    return WORK if _WORK_NAMED.search(title) else OWN
