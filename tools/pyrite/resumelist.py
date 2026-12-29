"""What an import read of a resume, short enough to hold against the page: each job, each degree, and each line that has a date,
a school or a degree and is in none of them.

resumeimport.py reads a job only where the lines are laid out in a way it knows. This asks nothing of the layout: a line with a date
that isn't in a job or under Education is named, whatever is wrong with it, so a job that was missed is never missed in silence.
"""
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from . import education

if TYPE_CHECKING:
    from .resumeimport import Line


@dataclass
class Listed:
    jobs: list[str] = field(default_factory=list)
    schools: list[str] = field(default_factory=list)
    left: list[str] = field(default_factory=list)  # named one by one, each with where it is now
    other: list[str] = field(default_factory=list)  # the same of a section that's no job's: volunteer work, certificates, projects


_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]{0,7}\.?"
_SEASON = r"(?:spring|summer|autumn|fall|winter)s?"
# A year, and not a sum, a count or a part's number: "$2000", "2,000", "#2015", "the 1990s".
_YEAR = r"(?<![\d$€£#.])(?<!\d,)(?:19|20)\d{2}(?![\d%s]|[.,]\d)"
_SHORT = r"(?<!\w)['’‘]\d{2}(?!\d)"
_NAMED = rf"\b(?:{_MONTH}|{_SEASON})[\s,.-]*(?:of\s+)?(?:\d{{1,2}},\s*)?"
# "03.2018" and "14.03.2018", where a dot before the year is no part of a sum.
_BY_DOTS = r"(?<![\w.])(?:\d{1,2}\.\s?){1,2}(?:19|20)\d{2}(?![\d%]|[.,]\d)"
_WHEN = (rf"(?:{_BY_DOTS}|(?:{_NAMED}|(?<!\d)\d{{1,2}}[/.-](?:\d{{1,2}}[/.-])?)?(?:{_YEAR}(?:-(?:0[1-9]|1[0-2])(?!\d))?|{_SHORT})"
         rf"|(?<![\d/])(?:0?[1-9]|1[0-2])/(?:[0-3]?\d/)?\d{{2}}(?![\d/])|\b{_MONTH}\s+\d{{2}}(?!\d))")
_OPEN = r"(?:present|heute|présent|presente|actualidad|current(?:ly)?|now|today|ongoing|date|still\b)"
_TO = r"\s*(?:[-–—−~]+|/|\b(?:to|thru|through|till?|until)\b)\s*"
SPAN = re.compile(rf"{_WHEN}{_TO}(?:{_WHEN}|{_OPEN}\b|\d{{2}}(?![\d/]))|\b{_MONTH}{_TO}{_WHEN}|{_WHEN}\s*[-–—]\W*$", re.I)
# One date by itself. A year with a word in small letters right after it is a count or a thing's name: "Replaced 2015 valves".
ONE = re.compile(rf"{_BY_DOTS}|\b(?:since|from|starting|in|until|till)\s+{_WHEN}|{_NAMED}(?:{_YEAR}|{_SHORT})|"
                 rf"(?<!\d)\d{{1,2}}/(?:\d{{1,2}}/)?{_YEAR}|{_SHORT}|^\W*{_YEAR}|{_YEAR}(?!\s+(?-i:[a-z]))", re.I)
# How long with no date, as a job may have it: "Contoso (6 years)", "Fabrikam, 18 months, night porter".
_HOW_LONG = r"(?:\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|twelve|a|an)\+?(?:\s*1/2|\.5|\s+and\s+a\s+half)?\s*(?:years?|yrs?\.?|months?|mos?\.?)"
_LASTED = re.compile(rf"\(\s*{_HOW_LONG}[^()]{{0,12}}\)|[,;|–—-]\s*{_HOW_LONG}\s*(?=$|[,;|])", re.I)
_YEARS = re.compile(rf"{_YEAR}|['’‘/](\d{{2}})(?![\d/])|(?<=\d{{4}}[-–—])(\d{{2}})(?!\d)")
_WORD = re.compile(r"[^\W_]+")
_CERTIFIED = re.compile(r"certif|licen[sc]|regist|award|of the (?:year|month|quarter)", re.I)
# Sections whose lines have a year of their own. One date there is what's expected, and dates from and to may be a job's.
_YEARLY = frozenset(("volunteer", "volunteering", "awards", "honors", "publications", "patents", "patent", "presentations", "speaking"))
_LEARNING = frozenset(("training", "courses", "coursework"))
LONGEST = 160
# What a section is of when it's no job's and no degree's, and the words that go with those in its heading.
_NO_JOBS = frozenset([
    "volunteer", "volunteering", "community", "projects", "memberships", "membership", "affiliations", "associations", "activities", "interests"])
_ASIDE = _NO_JOBS | _YEARLY | _LEARNING | frozenset([
    "license", "licenses", "licence", "licences", "licensure", "certification", "certifications", "certificates", "credentials", "award", "recognition",
    "achievements", "accomplishments", "talks", "conferences", "development", "involvement"])
_NAMES_TOO = frozenset(["community", "development", "activities", "associations", "involvement"])
_BESIDE = frozenset([
    "professional", "selected", "key", "other", "additional", "my", "and", "work", "service", "experience", "history", "personal", "relevant", "industry",
    "continuing", "education", "special", "open", "source"])
_AND_OF_IT = re.compile(r"\b(?:gpa|dean['’]?s?|honou?rs|cum\s+laude|coursework|minor|activities)\b", re.I)


@dataclass
class _Job:
    employer: str = ""
    title: str = ""
    dates: str = ""
    over: str = ""  # the employer's own dates
    words: frozenset[str] = frozenset()

    def said(self) -> str:
        """With each part named, since an employer read as a title is otherwise only two names the wrong way round."""
        return " · ".join((f"Title: {self.title or 'none read'}", f"Employer: {self.employer or 'none read'}", self.dates or self.over or "no dates read"))

    def years(self) -> tuple[int, int] | None:
        found = _years(self.dates or self.over)
        return (min(found), 9999 if "Present" in (self.dates or self.over) else max(found)) if found else None


def _words(text: str) -> frozenset[str]:
    return frozenset(_WORD.findall(text.casefold())) - {"at", "the", "of", "and"}


def _years(text: str) -> list[int]:
    found = []
    for m in _YEARS.finditer(text):
        short = m[1] or m[2]
        found.append(int(m[0]) if not short else int(short) + (2000 if int(short) < 50 else 1900))
    return found


def _jobs(text: str) -> tuple[list[_Job], dict[str, _Job]]:
    """Each job under ## Experience as the import wrote it, and which one each line of what was done there is in."""
    jobs: list[_Job] = []
    within: dict[str, _Job] = {}
    employer = _Job()
    inside = False
    for row in text.splitlines():
        if row.startswith("## "):
            inside = row == "## Experience"
        elif not inside or not row:
            continue
        elif row.startswith("### "):
            name, _, dates = row[4:].partition(" | ")
            employer = _Job(name, over=dates, words=_words(row))
            jobs.append(employer)
        elif row.startswith("#### "):
            title, _place, dates, *_ = [*(part.strip() for part in row[5:].split("|")), "", ""]
            job = _Job(employer.employer, title, dates, employer.over, employer.words | _words(row))
            if jobs and jobs[-1] is employer:
                jobs.pop()  # Its first title takes its place.
            jobs.append(job)
        elif jobs:
            within.setdefault(row.removeprefix("- "), jobs[-1])
    return [job for job in jobs if job.employer or job.title], within


class _Reader:
    def __init__(self, text: str):
        self.jobs, self.within = _jobs(text)

    def in_a_job(self, row: str) -> bool:
        """Whether a line that's no bullet is one a job's own lines were read from."""
        from .resumeimport import _a_name, _dates  # Here, since resumeimport imports this module.

        row = _LASTED.sub(" ", row)  # How long it was is no part of its name: "Contoso (6 years)".
        dates, rest = _dates(row)
        words, left = _words(row), _words(rest)
        bare = not _a_name(re.sub(r"^\W+|\W+$", "", rest)) and not titled(rest)
        for job in self.jobs:
            its = words <= job.words or left <= job.words or left & _words(f"{job.employer} {job.title}") or bare
            if words <= job.words or (dates in (job.dates, job.over) and dates and its):
                return True
        return False

    def missed(self, row: str, title: str, line: "Line") -> bool:
        """Whether a line has a date, a length of time, a school or a degree that may be a job's or a degree's that wasn't read as one."""
        from .resumeimport import KNOWN, OTHER_SECTIONS, _a_name, _dates, _describes

        span, one = SPAN.search(row), ONE.search(row)
        said = education.read(row)
        degree = bool(said and any(level != "certificate" or "diploma" in row.lower() for level, _kind in said.degrees))
        school = bool(said) and bool(education._SCHOOL.search(row))
        if (not (span or one or line.bullet or title == "Summary") and _LASTED.search(row) and not _describes(row)
                and not (title == "Experience" and self.in_a_job(row))):
            return bool(_a_name(re.sub(r"^\W+|\W+$", "", re.split(r"[,;|(]|\s[-–—]\s", row)[0])))
        if not (span or one or said) or line.label and not (span or one) or not (span or one or degree or len(row.split()) > 1):
            return False
        told = _describes(row) or line.bullet and not titled(row) and bool(re.match(r"\W*[A-Z][a-z]+ed\b", row))
        named = _a_name(re.sub(r"^\W+|\W+$", "", ONE.sub("", SPAN.sub("", row))))
        if title == "Experience":
            job = self.within.get(line.text)
            over = job.years() if job else None
            inside = bool(over) and all(over[0] <= year <= over[1] for year in _years(row)) if over else False
            if not line.bullet:
                if self.in_a_job(row):
                    return False
                if one or span:
                    return bool(span) and not (told and inside) or not told and (named or titled(row) or not inside)
                return not told and (degree or named)
            if span:
                return not (told and line.bullet and not _describes(row)) and not (inside and (told or not (titled(row) or named)))
            if one:
                return not told and not _CERTIFIED.search(row) and (degree or school or titled(row) or not inside)
            return degree and school
        if title == "Skills":
            return bool(span) or degree and not told and bool(school or one)  # And not "Office 2016" or "SQL Server 2019".
        if title == "Summary":
            return bool(span) or not told and (degree and bool(school or one) or bool(one) and titled(row))
        key = title.lower().replace("&", "and")
        if title == "Certifications" or key in OTHER_SECTIONS or set(key.split()) & _YEARLY:
            return (bool(span) or degree and not told or school and not told and bool(set(key.split()) & _LEARNING)
                    or bool(one) and not told and titled(row) and "," in ONE.sub("", row).strip(" ,") and not _CERTIFIED.search(row)
                    and not set(key.split()) & _YEARLY)
        assert key not in KNOWN or KNOWN[key] == "Education"
        return bool(span or one and school) or not told and bool(one or degree or school or _dates(row)[0])

    def learnt(self, row: str, line: "Line") -> bool | None:
        """Whether a line under Education is a degree, a school or its dates, or None where it's a job's line."""
        said = education.read(row)
        dated = SPAN.search(row) or ONE.search(row) and not education._SCHOOL.search(row)
        if dated and titled(row) and not (said and said.degrees):
            return None
        return bool(said or SPAN.search(row) or ONE.search(row) and not line.bullet)


def titled(row: str) -> bool:
    from .resumeimport import _titled

    bare = re.sub(r"\b(?:engineering|staff)\b", "", ONE.sub("", SPAN.sub("", row)), flags=re.I)
    return any(_titled(part.strip()) for part in re.split(r"[,;|()·•]|\s[-–—]\s|\s{3,}|\t|\s(?:at|with|for)\s", bare))


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= LONGEST else text[:LONGEST].rsplit(" ", 1)[0] + "…"


def _of_your_own(row: str) -> str:
    """A line at the top without your contact details."""
    from .resumeimport import EMAIL, LINK, PHONE, PLACE, _contact_pieces, _real_place, _street

    # And not "Host, Fabrikam Grill", which is written as a town and its state are.
    for piece in _contact_pieces(row) or [row]:
        reaches = any(kind.fullmatch(piece) for kind in (EMAIL, PHONE, LINK)) and not (SPAN.search(piece) or re.fullmatch(_BY_DOTS, piece))
        if reaches or _street(piece) or (PLACE.match(piece) and _real_place(piece)):
            row = row.replace(piece, "", 1)
    return row.strip(" |,;·•\t")


def _schools(reader: _Reader, lines: Sequence["Line"]) -> tuple[list[str], list[int]]:
    """Each entry under Education, its degree with the school and the dates beside it, and which lines are a job's instead."""
    entries: list[list[str]] = []
    has: set[str] = set()
    theirs: list[int] = []
    for n, line in enumerate(lines):
        learnt = reader.learnt(line.text, line)
        if learnt is None:
            theirs.append(n)
        if not learnt:
            continue
        said = education.read(line.text)
        kinds = {kind for kind, there in (("degree", said and said.degrees), ("school", education._SCHOOL.search(line.text)),
                                          ("date", SPAN.search(line.text) or ONE.search(line.text))) if there}
        more = entries and not kinds & {"degree", "school"} and _AND_OF_IT.search(line.text)
        if not entries or not more and (line.gap or has & kinds):
            entries.append([])
            has = set()
        entries[-1].append(_short(line.text))
        has |= kinds
    return [", ".join(rows) for rows in entries], theirs


def said(found: Listed) -> list[str]:
    """What was read, as the command prints it."""
    rows = [f"Read {_many(len(found.jobs), 'job')}{':' if found.jobs else ', so add yours under Work history.'}", *(f"  {job}" for job in found.jobs)]
    rows += [f"Read {_many(len(found.schools), 'degree or school', 'degrees or schools')}{':' if found.schools else '.'}"]
    rows += [f"  {school}" for school in found.schools]
    if found.other:
        rows += ["In sections of volunteer work, certificates, projects and the like, which aren't read as jobs:", *(f"  {row}" for row in found.other)]
    if found.left:
        rows += ["In none of those, though it has a date, a length of time, a school or a degree. Check whether it's a job or a degree that was missed:",
                 *(f"  {row}" for row in found.left)]
    return rows


def _many(count: int, one: str, more: str = "") -> str:
    return f"{count or 'no'} {one if count == 1 else more or one + 's'}"


def _around(rows: list[tuple[str, "Line"]], n: int) -> list[str]:
    """A line with those beside it that say whose dates they are: the employer's and the title's, over it or under it."""
    from .resumeimport import _describes

    def plain(at: int) -> bool:
        row, line = rows[at]
        return bool(row) and not (line.bullet or line.rows or SPAN.search(row) or ONE.search(row) or _describes(row)) and len(row) <= 80

    if rows[n][1].bullet and not rows[n][1].rows:
        return [rows[n][0]]
    said = [rows[n][0]]
    at = n
    while at and not rows[at - 1][0] and not rows[at][1].gap:
        at -= 1
    while at and len(said) < 3 and not (rows[at][1].gap and len(said) > 1) and plain(at - 1):
        at -= 1
        said.insert(0, rows[at][0])
        while at and not rows[at - 1][0] and not rows[at][1].gap:
            at -= 1  # A town at the top, taken for part of your address.
    # What's under it is the next job's where that has a date right under it.
    alone = len(said) == 1 and not _WORD.search(SPAN.sub("", said[0]))
    theirs = n + 2 < len(rows) and (SPAN.search(rows[n + 2][0]) or ONE.search(rows[n + 2][0]))
    if n + 1 < len(rows) and not rows[n + 1][1].gap and plain(n + 1) and (alone or not theirs):
        said.append(rows[n + 1][0])
    return said


def set_aside(title: str) -> bool:
    """Whether a heading is over what's no job and no degree: "Licenses & Credentials", "Volunteer work"."""
    words = set(re.findall(r"[a-z]+", title.lower()))
    # A word that a team or an employer goes by as well says it only with another.
    return bool(words & _ASIDE) and (len(words) > 1 or not words & _NAMES_TOO) and words <= _ASIDE | _BESIDE and not re.search(r"\d", title)


def _parted(sections: Iterable[tuple[str, Sequence["Line"]]]) -> Iterable[tuple[str, str, list["Line"]]]:
    """Each section's title and lines, with what's under such a heading that Pyrite took for a line of the section over it by itself, and the title
    of the section it's in."""
    for title, lines in sections:
        under, part, capitals = title, list["Line"](), False
        for line in lines:
            a_heading = not (line.bullet or line.label or line.rows) and len(line.text.split()) <= 5
            opens = a_heading and set_aside(line.text)
            if opens or under != title and a_heading and capitals and line.text.isupper() and not re.search(r"\d", line.text):
                yield title, under, part
                under, part, capitals = line.text.strip(" :").capitalize() if opens else title, [], line.text.isupper()
                if opens:
                    continue
            part.append(line)
        yield title, under, part


def listed(text: str, sections: Iterable[tuple[str, Sequence["Line"]]]) -> Listed:
    """What was read, from the Markdown the import wrote and the resume's own lines under each heading, "" for those over the first."""
    reader = _Reader(text)
    found = Listed([job.said() for job in reader.jobs])
    for within, under, lines in _parted(sections):
        # A part of the jobs' section is held to the jobs, and of any other by its own heading.
        title = within if within == "Experience" else "Certifications" if under != within else under
        aside = title == "Certifications" or set_aside(under)
        theirs: list[int] | None = None
        if title == "Education":
            schools, theirs = _schools(reader, lines)
            found.schools += schools
        rows = [(_of_your_own(row) if not title else row, line) for line in lines for row in (line.rows or (line.text,))]
        whose = [n for n, line in enumerate(lines) for _row in (line.rows or (line.text,))]
        for n, (row, line) in enumerate(rows):
            if not (whose[n] in theirs if theirs is not None else reader.missed(row, title, line)):
                continue
            job = reader.within.get(line.text) if title == "Experience" else None
            where = ("at the top" if not title else f"in what you did as {job.title}" if job and job.title else "" if title == under == "Experience"
                     else f"under {under}")
            # A job or a degree run on under "Certifications" is still named as one.
            degree = (said := education.read(row)) and any(level != "certificate" for level, _kind in said.degrees)
            told = whose[n] + 1 < len(lines) and lines[whose[n] + 1].bullet
            nobody_pays = set(re.findall(r"[a-z]+", under.lower())) & _NO_JOBS
            a_job = degree or titled(row) and (told or SPAN.search(row)) and not _CERTIFIED.search(row) and not nobody_pays
            into = found.other if aside and not a_job else found.left
            into.append(_short(" / ".join(_around(rows, n))) + (f" ({where})" if where else ""))
    found.left, found.other = list(dict.fromkeys(found.left)), list(dict.fromkeys(found.other))
    return found
