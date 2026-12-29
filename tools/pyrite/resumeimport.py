"""Draft a master resume in Pyrite's Markdown form from a .docx, a PDF or plain text, for the person to correct.

Nothing here is AI. The structure of a resume (name, contact line, section headings, employers, roles with dates, and
bullets) is mostly mechanical, so this reads it from the text python-docx or pdftotext extracts and writes the `#`,
`=`, `@`, `##`, `###`, `####` and `-` lines the assay reads. Where a line could be read two ways, it picks one and says
which in its notes, so the person knows what to check. It never drops a line it couldn't place: those are kept as
they are, and named.
"""
import codecs
import itertools
import json
import re
import shutil
import subprocess
import zipfile
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import doctor, education, resumelist, store
from .score import US_STATES
from .steps import EMAIL, LINK, PHONE

# The dashboard runs under pythonw, with no console of its own, so a console program it starts would open a window
# of its own unless told not to.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

SEPARATOR = " · "
DATE_SEP = " – "
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
# A month by its name, cut short or misspelt as it often is ("Febuary", "Septemeber"), and never a word that only starts
# like one: the end of "Director of Marketing", "Janitor" and "Mayfield Decorators" were March, January and December. A
# PDF can run a title or a state into it, as "Shift SupervisorJune 2018" and "Duluth, MNJune 2018", so a capital after a
# small letter or a state's code starts one too.
_MONTH = (r"(?:(?<![^\W\d_])|(?-i:(?<=[a-z])(?=[A-Z])|(?<=,\s[A-Z]{2})(?=[A-Z][a-z])))"
          r"(?:jan(?:[aeruy]{2,7})?|feb(?:[aeruy]{2,7})?|mar(?:c?h)?|apr(?:i?l)?|may|june?|july?|aug(?:u?e?st)?|"
          r"sept?(?:[aebrt]{0,4}m[abemrt]{1,6})?|oct(?:[abeoru]{3,6})?|nov(?:[ae]{0,2}m[abemr]{1,6})?|"
          r"dec(?:[ae]{0,2}m[abemr]{1,6})?)\.?")


def _full_date(sep: str) -> str:
    """A day, a month and a year in figures, in whichever order, with `sep` naming the group for what's between them."""
    return rf"(?<!\d)(?<!\d[/.-])\d{{1,2}}(?P<{sep}>[/.-])\d{{1,2}}(?P={sep})\d{{4}}"


def _end(sep: str) -> str:
    """One end of a date range. A number starts at its own first figure, so 09/01/2012 is never read as 01/2012."""
    return (rf"(?:{_MONTH}\s+\d{{4}}|{_full_date(sep)}|(?<!\d)(?<!\d/)\d{{1,2}}/\d{{4}}|(?<![\d-])(?:19|20)\d{{2}}-(?:0[1-9]|1[0-2])(?!-?\d)|"
            r"(?<!\d)(?<!\d/)\d{4})(?!\d)")


FULL_DATE = re.compile(_full_date("sep") + r"(?!\d)")
DATES = re.compile(rf"(?P<start>{_end('from_sep')})\s*(?:[–—-]|\bto\b|\buntil\b)\s*"
                   rf"(?P<end>{_end('to_sep')}|present|current|now|today)\b",
                   re.I)
# The same with a word before each end, as a form has it: "From: June 2022 To: Present", "Start Date: 06/2022  End Date: 05/2023".
_FROM = r"\b(?:from|start(?:\s+date)?|started|date\s+started)\s*:\s*"
_UNTIL = r"\b(?:to|until|end(?:\s+date)?|ended|date\s+ended)\s*:?\s*"
LABELLED_DATES = re.compile(rf"{_FROM}(?P<start>{_end('from_sep')})[\s,;|–—-]*{_UNTIL}(?P<end>{_end('to_sep')}|present|current|now|today)\b", re.I)
LABELLED_START = re.compile(rf"\s*{_FROM}{_end('sep')}\s*", re.I)
FORM_LABEL = re.compile(r"\s*(?:employer|company|organi[sz]ation|position|job\s+title|title|role)\s*:\s+(?=\S)", re.I)
DATES_LABEL = re.compile(r"\b(?:dates?(?:\s+(?:of\s+employment|employed|worked))?|employed|from)\s*:\s*(?=\S)", re.I)
# A bullet's mark as extractors give it: the usual glyphs, Symbol-font private-use ones, and "o" from Word's lists.
BULLET_MARK = re.compile(r"^(?:[•●▪■◦○◆◇➢➤►▸✓✔‣⁃∙·*\-–]|o(?=\s))\s*")
LONE_MARK = re.compile(r"^(?:[•●▪■◦○◆◇➢➤►▸✓✔‣⁃∙·*\-–]|o)$")
# What splits a line into fields: a bar, a bullet or dot between spaces, a tab, a wide gap, or a spaced dash.
FIELD_SEP = re.compile(r"\s*(?:\||\t+| {3,})\s*|\s+[•·●◦]\s+|\s+[–—-]\s+")
PLACE = re.compile(r"^(?:[A-Z][A-Za-z.' -]+,\s*(?:[A-Z]{2}|[A-Z][a-z]+(?: [A-Z][a-z]+)?)(?:\s+\d{5})?(?:\s+area)?|Remote|Hybrid)$")
TRAILING_PLACE = re.compile(r",\s*(?P<place>[A-Z][A-Za-z.' -]+,\s*[A-Z]{2}(?:\s+area)?)$")
# Two places a job was at, or one by the other: "Akron, OH, then Duluth, MN", "Mill Bay, WI, near Duluth, MN".
_TOWN = r"[A-Z][A-Za-z.' -]+,\s*[A-Z]{2}"
TWO_PLACES = re.compile(rf"(?:^|,\s*)(?P<place>{_TOWN},?\s+(?:and|later|near|now|then)\s+{_TOWN})$")
TITLE_WORD = re.compile(
    r"\b(?:engineer|engineering|manager|director|developer|analyst|lead|leader|specialist|consultant|designer|"
    r"scientist|architect|intern|officer|coordinator|administrator|president|vp|head|technician|associate|assistant|"
    r"owner|founder|co-founder|programmer|researcher|fellow|principal|staff|senior|sr|junior|jr|chief|cto|ceo|cfo|"
    r"coo|supervisor|representative|advisor|adviser|instructor|teacher|professor|editor|writer|accountant|"
    r"nurse|attorney|counsel|partner|strategist|planner|producer|operator|mechanic|electrician|chemist)\b",
    re.I)
# Titles that are as often part of an employer's name, as in "Cook County" or "Baker Hughes", so only the last word counts.
# An employer's name can end in one too, as "Thomas Cook" and "Coach" do: see _sure_title.
LAST_TITLE_WORD = re.compile(
    r"\b(?:agent|aide|apprentice|assembler|baker|barista|bartender|bookkeeper|buyer|caregiver|carer|carpenter|cashier|chef|cleaner|"
    r"clerk|coach|cook|counselor|courier|custodian|dishwasher|dispatcher|driver|farmer|foreman|gardener|guard|handler|helper|"
    r"host|hostess|housekeeper|inspector|installer|janitor|laborer|landscaper|librarian|loader|machinist|mate|merchandiser|"
    r"packer|painter|paramedic|pharmacist|physician|picker|plumber|receptionist|roofer|salesperson|secretary|server|stocker|"
    r"therapist|trainer|tutor|waiter|waitress|welder|worker)(?:\s+(?:i{1,3}|iv|\d))?$", re.I)
# A service, never somebody's title, though it ends in one of those words.
GUARD = re.compile(r"\b(?:national|coast) guard$", re.I)
# The words that go before one of those in a title anybody would know for one, such as "Line Cook" or "Forklift Driver".
TITLE_LEADS = frozenset("""
    academic accounts activities admissions and appliance athletic auto automotive banquet bank barn basketball bath bay beverage billing
    boatswain's bosun's breakfast building bus cab camp car career carpet case catering cdl cellar certified child childcare claims
    class clinic clinical cnc collections commercial concrete construction control counter court credit custodial customer dairy data
    day deli delivery desk dietary dining dinner dishwashing dock document dog dough elementary entry equipment escort escrow
    evening event events factory farm field first fitness floor food football foreign forklift framing freight front fry fulfillment
    furniture garden gate general golf grade greenhouse grill grocery guidance gunner's gym hall head health helpdesk high home
    hospital hotel house housekeeping hvac ice industrial insurance inventory jr junior kitchen lab landscape laundry law lead leasing library
    licensed life line linen live-in loan lunch machine machinist's mail mailroom maintenance massage master mate material materials math
    meat medical mental metal mig morning motor night nurse nurse's nursing nutrition occupational office operations order overnight package
    pantry parcel parking parts pastry patient payable payroll pet personal pharmacy physical picker pipe pizza plant police porter
    postal prep print private production produce program purchasing quality ramp reading real estate receivable receiving records
    recovery recreation registration rehab reservations residential respiratory restaurant retail return route safety sales salad
    school school-based second security senior service sheet shelf shift ship shipping shuttle ski sr soccer social solar sous special
    speech sports staff stage stock store street student substance abuse substitute support sushi swim system tax taxi teacher teacher's
    technical tennis third ticket tig tile tool tow town track tractor trailer transit transport transportation travel tree truck
    ultrasound utility van vehicle veterinary volunteer volleyball ward warehouse waste wedding weekend window wood yard yoga youth
    """.split())  # noqa: SIM905  A list of 200 quoted words is harder to read.
# A department, a unit or a shift by the names most have, so that what follows a title there is its team: "Staff Nurse,
# Med-Surg", "Science Teacher, Grade 6". Any other name after a title could be an employer's, and is read as one.
_TEAM = (r"(?:(?:grades?|years?|floor|unit|ward|wing|team|shift|crew|level|room|area|zone)\s+(?:[k\d]{1,2}(?:\s*[-–]\s*\d{1,2})?|[a-d])|k\s*[-–]\s*\d{1,2}|"
         r"(?:\d{1,2}(?:st|nd|rd|th)?|first|second|third|fourth|fifth|sixth|seventh|eighth)\s+(?:grade|shift|floor|north|south|east|west)|"
         r"(?:am|pm|day|days|night|nights|evening|evenings|morning|weekend|weekends|swing|overnight|graveyard)(?:\s+(?:shift|crew))?|"
         r"med(?:ical)?[\s/-]*surg(?:ical)?|icu|er|ed|nicu|picu|micu|sicu|ccu|cvicu|pacu|telemetry|oncology|pediatrics|maternity|"
         r"labor (?:and|&) delivery|postpartum|emergency(?: room| department)?|(?:intensive|critical|acute|ambulatory) care|step[\s-]?down|orthopedics|"
         r"cardiology|radiology|neurology|psychiatry|surgery|operating room|dialysis|inpatient|outpatient|intake|triage|pharmacy|"
         r"kindergarten|pre-?k|(?:elementary|middle|high) school|special education|mathematics|math|science|english|history|"
         r"accounting|accounts (?:payable|receivable)|advertising|analytics|audit|billing|checkout|claims|communications|compliance|corporate development|"
         r"customer (?:care|experience|service|success|support)|data(?: engineering| infrastructure| platform| science)?|design|devops|distribution|"
         r"embedded(?: software| systems)?|engineering|facilities|finance|firmware|fraud|front (?:desk|end|office)|frontend|fulfillment|growth|hardware|"
         r"housekeeping|hr|human resources|identity|information technology|infrastructure|integration|inventory|it(?: support)?|legal|logistics|maintenance|"
         r"marketing|mobile|operations|payments|payroll|platform|procurement|product|production|purchasing|qa|quality (?:assurance|control)|"
         r"r&d|receiving|reliability|research(?: and development)?|retail|risk|robotics|sales|search|security|shipping|software|supply chain|support|tax|"
         r"tech(?:nical)? support|test(?: engineering| systems)?|testing|tools|training|treasury|underwriting|warehouse|web)")
TEAM = re.compile(rf"(?:the\s+)?{_TEAM}(?:\s*(?:,|/|&|\band\b|\s[–-]\s|\s)\s*{_TEAM})*"
                  r"(?:\s+(?:team|department|dept\.?|division|unit|ward|floor|wing|shift|crew|org|organization))?", re.I)
SECTIONS = {
    "Summary": ("summary", "professional summary", "profile", "professional profile", "about", "about me",
                "objective", "career objective", "career summary", "executive summary", "overview", "summary of qualifications"),
    "Skills": ("skills", "core skills", "technical skills", "key skills", "core competencies", "competencies",
               "areas of expertise", "expertise", "skills and tools", "technologies", "tools and technologies",
               "skills and expertise", "technical proficiencies"),
    "Experience": ("experience", "work experience", "professional experience", "employment", "employment history",
                   "work history", "career history", "relevant experience", "professional history", "career experience"),
    "Education": ("education", "education and training", "academic background", "academic history", "education and certifications"),
    "Certifications": ("certifications", "certificates", "certification", "licenses and certifications",
                       "certifications and licenses", "licenses", "professional certifications"),
}
OTHER_SECTIONS = ("projects", "selected projects", "key projects", "publications", "patents", "patent", "awards",
                  "honors", "awards and honors", "honors and awards", "achievements", "key achievements", "volunteer",
                  "volunteering", "volunteer experience", "languages", "interests", "affiliations",
                  "volunteer work", "volunteer history", "community service", "community involvement",
                  "professional affiliations", "memberships", "professional memberships", "leadership", "training",
                  "courses", "coursework", "presentations", "speaking", "additional information", "references")
# These are headings, and an employer's line over a volunteer's jobs as well, in a resume that lists them with the others.
MAYBE_EMPLOYERS = ("volunteer work", "volunteer history", "community service", "community involvement")
KNOWN = {name: canon for canon, names in SECTIONS.items() for name in names}
# "Clinical Experience" or "Teaching Experience" is a heading over jobs. These words before it make it a heading over what
# isn't a job, which stays a section of its own, or a skill or a team's name, as in "Customer Experience".
NOT_JOBS = frozenset(["community", "leadership", "project", "projects", "volunteer", "volunteering"])
NOT_HEADINGS = frozenset(["brand", "buyer", "client", "consumer", "customer", "developer", "digital", "employee", "guest", "life",
                          "member", "patient", "product", "student", "travel", "user", "visitor"])


class Refused(Exception):
    """The file can't be read, with a message that says why and what to do."""


@dataclass
class Line:
    text: str
    bullet: bool = False
    heading: bool = False  # styled as a heading in a .docx
    side: str = ""  # which of the page's two columns it's in, in a .docx laid out in a table: "left" or "right"
    label: bool = False  # a section's word inside a job, such as "Key Achievements:", with another job after it
    gap: bool = False  # after a blank line
    rows: tuple[str, ...] = ()  # the file's own lines it was joined from, where it was more than one


@dataclass
class Role:
    title: str
    place: str = ""
    dates: str = ""
    body: list[str] = field(default_factory=list)


@dataclass
class Employer:
    name: str
    dates: str = ""
    place: str = ""  # given once for the employer, and used by each role that names none
    headed: bool = False  # named on a line of its own above its roles, so what follows a title below is the title's
    own: bool = False  # your own work, by a word such as "Freelance" on the title
    roles: list[Role] = field(default_factory=list)


@dataclass
class Draft:
    text: str
    notes: list[str]
    problems: list[str]
    listed: resumelist.Listed = field(default_factory=resumelist.Listed)  # the jobs and degrees read, and the lines that may be more


# Reading ----------------------------------------------------------------------------------------------------------

def read_lines(path: Path) -> list[Line]:
    """The file's lines, with what its own formatting says about each one."""
    return read(path)[0]


def read(path: Path) -> tuple[list[Line], list[str]]:
    """The file's lines, and notes on anything in it that couldn't be placed or read."""
    suffix = path.suffix.lower()
    notes: list[str] = []
    if not path.is_file():
        raise Refused(f"There's no file at {path}.")
    if suffix == ".docx":
        return _docx_lines(path)
    if suffix == ".pdf":
        return _pdf_lines(path, notes), notes
    if suffix in (".txt", ".md", ".text"):
        text = _plain_text(path, notes)
        return _wrapped(text, notes), notes
    if suffix == ".doc":
        raise Refused("That's an old Word .doc. Open it in Word or LibreOffice, save it as .docx, and import that.")
    raise Refused(f"Pyrite reads a .docx, a .pdf or a .txt resume, not {suffix or 'a file with no extension'}.")


def _as_windows_1252(error: UnicodeError) -> tuple[str, int]:
    """The bytes that aren't UTF-8, as an older Windows program wrote them."""
    assert isinstance(error, UnicodeDecodeError)
    return error.object[error.start:error.end].decode("cp1252", "replace"), error.end


codecs.register_error("pyrite.windows-1252", _as_windows_1252)


def _plain_text(path: Path, notes: list[str]) -> str:
    """A text file's words, in whichever encoding its byte-order mark names, and UTF-8 otherwise. What isn't UTF-8 is read as
    Windows-1252, with a note.

    Notepad saves "Unicode" as UTF-16 with a mark, and can save UTF-8 with one too. Read as plain UTF-8, the first
    would be NUL bytes between the letters, and the second would put the mark in front of the name.
    """
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16", "replace")
    else:
        text = raw.decode("utf-8-sig", "pyrite.windows-1252")
    if "\0" in text:
        raise Refused(f"{path.name} isn't plain text: it holds NUL characters, as UTF-16 without its byte-order mark or a "
                      "binary file does. Open it in a text editor, save it as UTF-8, and import that.")
    if not raw.startswith((b"\xff\xfe", b"\xfe\xff")) and text != raw.decode("utf-8-sig", "ignore"):
        notes.append("This file isn't in UTF-8, so it was read as Windows-1252. Check its dashes, quotes and accented letters.")
    return text


# Word's own markup, by name: what holds text, and the places python-docx's paragraph text doesn't reach.
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
_PAGE_NUMBER = re.compile(r"^(?:page\s*)?\d+(?:\s*(?:of|/)\s*\d+)?$", re.I)


def _run_text(element) -> str:
    """The text of a paragraph's runs, wherever they're nested: in content controls, links, fields or tracked insertions.

    Text boxes are left out, since they're read as blocks of their own, and so is a drawing's fallback copy, which
    repeats a text box for older readers.
    """
    parts = []
    for child in element:
        tag = child.tag
        if tag in (f"{_W}txbxContent", _FALLBACK, f"{_W}del", f"{_W}pPr", f"{_W}rPr"):
            continue
        if tag == f"{_W}t":
            parts.append(child.text or "")
        elif tag == f"{_W}tab":
            parts.append("\t")
        elif tag in (f"{_W}br", f"{_W}cr"):
            parts.append("\n")
        elif tag == f"{_W}noBreakHyphen":
            parts.append("-")
        else:
            parts.append(_run_text(child))
    return "".join(parts)


def _text_boxes(element):
    """The text boxes anchored in a paragraph, each once."""
    for child in element:
        if child.tag == _FALLBACK:
            continue
        if child.tag == f"{_W}txbxContent":
            yield child
        else:
            yield from _text_boxes(child)


def _all_text(element) -> list[str]:
    """Every piece of text in a part, to check that nothing was missed."""
    found = []
    for child in element:
        if child.tag in (_FALLBACK, f"{_W}del"):
            continue
        if child.tag == f"{_W}t" and (child.text or "").strip():
            found.append(child.text.strip())
        else:
            found += _all_text(child)
    return found


# The most a .docx may unpack to, all its parts together. A resume with a photo is a few MB unpacked. A .docx is a zip,
# which can pack a thousand to one, so a small file could otherwise unpack to gigabytes in the dashboard.
MAX_UNPACKED = 50_000_000
# The most its text, the XML parts, may unpack to. A long resume's is well under 1 MB. Parsed, XML takes about twenty
# times its size, so this limit is far below the one for pictures.
MAX_XML = 5_000_000
# The most paragraphs it may hold, counting every part. A resume has a few hundred, and each one costs python-docx time.
MAX_PARAGRAPHS = 5_000


def _refuse_oversized(path: Path) -> None:
    """Refuse a .docx whose parts would unpack to more than MAX_UNPACKED, or whose text would unpack to more than
    MAX_XML, reading only the zip's directory. Each part is read back no larger than the directory says, so its sizes
    there are the most python-docx can get. #273."""
    try:
        with zipfile.ZipFile(path) as archive:
            parts = archive.infolist()
    except Exception as err:  # zipfile raises several kinds for a file that isn't a zip it can read
        raise Refused(f"{path.name} didn't open as a Word document ({err}).") from err
    unpacked = sum(info.file_size for info in parts)
    text = sum(info.file_size for info in parts if info.filename.lower().endswith((".xml", ".rels")))
    if unpacked > MAX_UNPACKED:
        raise Refused(f"{path.name} unpacks to more than {MAX_UNPACKED // 1_000_000} MB, far more than any resume or "
                      "letter needs, so it wasn't read. Save it again from Word, or as .txt, and import that.")
    if text > MAX_XML:
        raise Refused(f"{path.name}'s text unpacks to more than {MAX_XML // 1_000_000} MB, far more than any resume or "
                      "letter needs, so it wasn't read. Save it again from Word, or as .txt, and import that.")


def _refuse_long(path: Path, document) -> None:
    """Refuse a .docx with more than MAX_PARAGRAPHS paragraphs in all its parts, before any is read. #273."""
    from docx.oxml.ns import qn

    tag = qn("w:p")
    count = 0
    for part in document.part.package.iter_parts():
        element = getattr(part, "_element", None)
        if element is None:
            continue
        count += sum(1 for _ in element.iter(tag))
        if count > MAX_PARAGRAPHS:
            raise Refused(f"{path.name} holds more than {MAX_PARAGRAPHS:,} paragraphs, far more than any resume or "
                          "letter, so it wasn't read. Save it again from Word, or as .txt, and import that.")


def _docx_lines(path: Path) -> tuple[list[Line], list[str]]:
    _refuse_oversized(path)
    try:
        import docx
        from docx.text.paragraph import Paragraph
    except ImportError as err:
        raise Refused("Reading a .docx needs python-docx: pip install -r tools/requirements.txt") from err
    try:
        document = docx.Document(str(path))
    except Exception as err:  # python-docx raises several kinds for a file that isn't really a .docx
        raise Refused(f"{path.name} didn't open as a Word document ({err}).") from err
    _refuse_long(path, document)
    notes: list[str] = []
    boxed: list[Line] = []  # Text boxes' lines, gathered apart from the page's own flow.

    def lines_of(p) -> list[Line]:
        par = Paragraph(p, document)
        style = (par.style.name if par.style is not None else "") or ""
        ppr = p.pPr
        bullet = "List" in style or (ppr is not None and ppr.numPr is not None)
        heading = style.startswith("Heading")  # Not "Title", which is usually the name.
        return [Line(row, bullet and i == 0, heading) for i, row in enumerate(_run_text(p).split("\n"))]

    def table_lines(tbl) -> list[Line]:
        found: list[Line] = []
        # A merged cell is one w:tc, however many columns it spans. Its lines include any table nested in it.
        rows = [[[line for line in blocks(tc) if line.text.strip()] for tc in tr.iterchildren(f"{_W}tc")] for tr in tbl.iterchildren(f"{_W}tr")]
        for _, group in itertools.groupby(rows, len):  # Rows as wide as each other, under one across the page, such as your name.
            alike = list(group)
            beside = _beside_each_other(alike)
            if beside:
                found += beside
                continue
            for cells in alike:
                if all(len(lines) <= 1 for lines in cells):
                    # A row laid out as fields, such as a title in one cell and its dates in the next, is one line.
                    texts = [lines[0].text.strip() for lines in cells if lines]
                    if texts:
                        first = next(lines[0] for lines in cells if lines)
                        found.append(Line(" | ".join(texts), first.bullet, first.heading))
                else:
                    found += [line for lines in cells for line in lines]
        return found

    def blocks(element) -> list[Line]:
        """The lines of a body, a table cell, a header or a text box, in order, with whatever they nest."""
        found: list[Line] = []
        for child in element.iterchildren():
            tag = child.tag
            if tag == f"{_W}p":
                found += lines_of(child)
                for box in _text_boxes(child):
                    boxed.extend(line for line in blocks(box) if line.text.strip())
            elif tag == f"{_W}tbl":
                found += table_lines(child)
            elif tag == f"{_W}sdt":  # A content control, which Word's resume templates wrap whole sections in.
                for content in child.iterchildren(f"{_W}sdtContent"):
                    found += blocks(content)
            elif tag in (f"{_W}customXml", f"{_W}ins", f"{_W}smartTag"):
                found += blocks(child)
        return found

    def margin(kind: str) -> list[Line]:
        """The first section's header or footer lines, each once, though a first page can have its own."""
        section = document.sections[0]
        parts = [getattr(section, kind)]
        if section.different_first_page_header_footer:
            parts.append(getattr(section, f"first_page_{kind}"))
        found: list[Line] = []
        seen: set[str] = set()
        for part in parts:
            if part.is_linked_to_previous:
                continue
            for line in blocks(part._element):
                if line.text.strip() and line.text.strip() not in seen:
                    seen.add(line.text.strip())
                    found.append(line)
        return found

    margins = bool(document.sections)
    body = blocks(document.element.body)
    header = margin("header") if margins else []
    # Page numbers aren't the resume's. A contact line in the footer or a text box is as much the contact line as one
    # in the header, which reaches no parser either, so they all go at the top, where the contact line is looked for.
    # A text box's other lines, often a sidebar of skills, go after the page's own text, and the footer's after that.
    footer = [line for line in (margin("footer") if margins else []) if not _PAGE_NUMBER.match(line.text.strip())]
    aside = boxed + footer
    # Only a line with a way to reach the person counts here: "Python, Go" reads like "City, ST" on its own.
    reaches = (lambda line: any(EMAIL.fullmatch(p) or PHONE.fullmatch(p) or LINK.fullmatch(p) for p in _contact_pieces(line.text) or []))
    contact = [line for line in aside if reaches(line)]
    rest = [line for line in aside if not reaches(line)]
    found = header + contact + _one_after_another(body, notes) + rest
    if boxed:
        notes.append(f"Read {len(boxed)} line(s) from text boxes, which sit beside the page's text rather than in it, and put "
                     "them at the end. Check they landed in the right section.")
    footnotes = [line for line in footer if line in rest]
    if footnotes:
        notes.append("Kept the page footer's other lines at the end: " + "; ".join(repr(line.text.strip()[:50]) for line in footnotes))
    # Whatever is still unread is somewhere this doesn't look. It's named, since the draft would otherwise be short of
    # it with nothing said.
    read_text = "\n".join(line.text for line in header + body + aside)
    parts = [document.element.body]
    if margins:
        section = document.sections[0]
        parts += [part._element for part in (section.header, section.footer, section.first_page_header, section.first_page_footer)
                  if not part.is_linked_to_previous]
    missed = list(dict.fromkeys(piece for part in parts for piece in _all_text(part)
                                if piece not in read_text and not _PAGE_NUMBER.match(piece)))
    if missed:
        notes.append(f"Some of {path.name}'s text is somewhere this doesn't read, so it isn't in the draft. Copy it in by hand: "
                     + "; ".join(repr(piece[:50]) for piece in missed[:5]))
    return [_marked(replace(line, gap=line.gap or n > 0 and not found[n - 1].text.strip())) for n, line in enumerate(found) if line.text.strip()], notes


def _as_rows(lines: list[Line]) -> list[str]:
    """A .docx's lines as a PDF's text has them, with a mark on each bullet."""
    return [f"{'• ' if line.bullet else ''}{line.text}" for line in map(_marked, lines)]


def _jobs_side(left: list[Line], right: list[Line]) -> str:
    """Which of a page's two columns has your jobs, "left" or "right", or "" when both do, or neither."""
    sides = [_as_rows(left), _as_rows(right)]
    for has_them in (lambda rows: any(_section(row) == "Experience" or _own_experience(row) for row in rows), _has_jobs):
        found = [side for side, rows in zip(("left", "right"), sides, strict=True) if has_them(rows)]
        if len(found) == 1:
            return found[0]
    return ""


def _beside_each_other(rows: list[list[list[Line]]]) -> list[Line]:
    """The lines of a table's rows, each a list of its cells' lines, when they're a page laid out in two columns, one with your
    jobs and the other with headings or contact details of its own. None when a row is read across, as a heading or a job's
    dates beside what's under it are."""
    used = [n for n in range(len(rows[0])) if any(row[n] for row in rows)]  # An empty column is the space between two.
    if len(used) != 2:
        return []
    pairs = [(row[used[0]], row[used[1]]) for row in rows]
    for pair in pairs:
        for one, other in (pair, pair[::-1]):
            alone = len(one) == 1 and other and not _known(other[0].text)
            if alone and (_known(one[0].text) or _own_experience(one[0].text) or DATE_FIRST.match(one[0].text.strip())):
                return []
    left, right = ([line for pair in pairs for line in pair[side]] for side in (0, 1))
    if not all(_is_column(_as_rows(column)) for column in (left, right)) or not _jobs_side(left, right):
        return []
    return [replace(line, side=side) for side, column in (("left", left), ("right", right)) for line in column]


def _one_after_another(lines: list[Line], notes: list[str]) -> list[Line]:
    """A .docx's lines, with those of a page in two columns put as a PDF's are: your name and contact details, your jobs'
    column, then the other. As they stand where that can't be told, or where nothing is in columns."""
    if not any(line.side for line in lines):
        return lines
    said = lines
    lines = [_marked(line) for line in lines if line.text.strip()]
    at = [n for n, line in enumerate(lines) if line.side]
    left, right = ([line for line in lines if line.side == side] for side in ("left", "right"))
    jobs = _jobs_side(left, right)
    if not jobs or any(not line.side for line in lines[at[0]:at[-1]]):
        return said
    main, aside = (left, right) if jobs == "left" else (right, left)
    try:
        found = _in_one(lines[:at[0]], main, aside, lines[at[-1] + 1:])
    except Refused:
        return said
    notes.append("Read this file as two columns, one after the other. Check that each line is under its own heading.")
    return found


def _pdf_lines(path: Path, notes: list[str]) -> list[Line]:
    """The PDF's lines as they're laid out on the page, or a column at a time when the page has two.

    pdftotext's layout mode keeps each line whole, so a role's title and its right-aligned dates stay together and
    every bullet keeps its own line. A page in two columns comes out with both side by side on each line, and is taken
    apart where the space between them runs down it. One that can't be is refused, since its lines would be a guess.
    Other text side by side, such as a list of skills in two, reads better in pdftotext's own order.
    """
    if not shutil.which("pdftotext"):
        raise Refused(f"Reading a PDF needs poppler's pdftotext. {doctor.PDFTOTEXT_HELP} "
                      "Or save the resume as .docx or .txt and import that.")
    whole = _pdftotext(path, "-layout").replace("\xa0", " ")
    text = _without_page_numbers(whole)
    found = _columns(text, notes)
    if found is not None:
        return found
    beside = _two_columns(whole)
    if _signs_of_columns(text) >= (1 if beside else 2):
        raise Refused(IN_COLUMNS)
    text = _without_page_numbers(_pdftotext(path)) if beside else "\n".join(_with_drawn_bullets(text.replace("\f", "\n\f\n").splitlines(), notes))
    if not text.strip():
        raise Refused(f"{path.name} has no text to read. It may be a scanned image, which needs OCR first.")
    return _wrapped(text, notes)


# A page's number where it can't be a date: "Page 2", "2 of 3".
PAGE_OF = re.compile(r"page\s*\d{1,2}(?:\s*(?:of|/)\s*\d{1,2})?|\d{1,2}\s*of\s*\d{1,2}", re.I)


def _without_page_numbers(text: str) -> str:
    """The text without the line at the head or foot of a page that numbers it, alone or beside what another line of
    the first page says too, such as your name. "5/09" could be a date, so a bare figure counts only on the page it numbers,
    as "2" or "2/3" does on the second of three."""
    sheets = [sheet.splitlines() for sheet in text.split("\f")]
    first = [{piece.casefold() for piece in PIECE.findall(row)} for row in sheets[0]]
    last = len(text.rstrip().split("\f"))
    for page, rows in enumerate(sheets):
        own = (str(page + 1), f"{page + 1}/{last}")
        said = [n for n, row in enumerate(rows) if row.strip()]
        for n in {*said[:1], *said[-1:]}:
            pieces = [piece for part in PIECE.findall(rows[n]) for piece in re.split(r"\s+[|•·–—-]\s+", part)]
            others = [piece.casefold() for piece in pieces if not PAGE_OF.fullmatch(piece) and piece.strip(" –—-") not in own]
            if len(others) < len(pieces) and all(any(piece in row for at, row in enumerate(first) if page or at != n) for piece in others):
                rows[n] = ""
    return "\f".join("\n".join(rows) for rows in sheets)


def _pdftotext(path: Path, *options: str) -> str:
    try:
        done = subprocess.run(["pdftotext", "-enc", "UTF-8", *options, str(path), "-"], capture_output=True, timeout=60, check=False,
                              creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired as err:
        raise Refused(f"pdftotext took over a minute on {path.name}, so it was stopped.") from err
    if done.returncode:
        raise Refused(f"pdftotext couldn't read {path.name}: {done.stderr.decode('utf-8', 'replace').strip()}")
    return done.stdout.decode("utf-8", "replace")


def _two_columns(text: str) -> bool:
    """Whether a layout-mode page has text side by side: many lines with a wide gap and something other than dates or
    a place after it. A role line with its dates at the right margin is still one column."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    split = 0
    for line in lines:
        gap = re.search(r"\S {4,}(\S.*)$", line)
        if gap and not DATES.search(gap[1]) and not PLACE.match(gap[1].strip()):
            split += 1
    return split >= 5 and split >= len(lines) // 4


# A resume in two columns ------------------------------------------------------------------------------------------

# The heading over your contact details in a column of their own, and the words that name each one there.
CONTACT = frozenset(["contact", "contact me", "contact info", "contact information", "contact details", "get in touch",
                     "personal details", "personal information", "personal info"])
CONTACT_LABEL = re.compile(r"(?:(?:tel|ph|mob)\.|e-?mail(?: address)?|(?:tele|cell |mobile )?phone|mobile|cell|tel|ph|address|location|linkedin|github|"
                           r"website|web|portfolio|[tmpeac])(?:\s*:\s*|\s*$|\s+(?=[\d(+]|\S+@|www\.|https?:))", re.I)
# A piece of text on a line laid out as on the page, up to the next wide gap.
PIECE = re.compile(r"\S+(?: \S+)*")
WRAPPED_DATES = re.compile(rf"(?P<dates>{_end('from_sep')}\s*[–—-](?:\s*{_MONTH})?)[ ]*\n\s*(?=(?:{_MONTH}\s+)?\d{{4}}\b|present\b)", re.I)
# Dates at the end of a line that go on somewhere else: "Jun 2018 – Dec".
OPEN_DATES = re.compile(rf"{_end('from_sep')}\s*[–—-](?:\s*{_MONTH})?\s*$", re.I)
# A date, or a piece of a job's dates, out to the left of what was done there.
DATE_FIRST = re.compile(rf"{_end('sep')}|{_MONTH}$|present\b", re.I)
# How far in from the left a second column can start, in characters.
NARROWEST = 12
# How much further in a column's bullets, and what they run on to, can start than its headings do.
INDENT = 8
IN_COLUMNS = ("This PDF has text side by side in columns, and Pyrite can't tell which lines belong together. "
              "Import the .docx it was made from, or its text saved as .txt.")


def _known(text: str) -> bool:
    """Whether a line heads a section by its words alone. One of the less common words, such as "Training", has to be in
    capitals, since it's as often a skill in a list of them."""
    key = " ".join(text.strip().rstrip(":").lower().replace("&", "and").split())
    return key in KNOWN or key in CONTACT or (key in OTHER_SECTIONS and text.isupper())


def _own_experience(text: str) -> bool:
    """Whether a line could head your jobs in words of its own, such as "Clinical Experience"."""
    words = text.strip().rstrip(":").lower().split()
    return 1 < len(words) < 6 and words[-1] == "experience" and not (NOT_JOBS | NOT_HEADINGS) & set(words) and text.strip()[:1].isupper()


def _besides_lists(rows: list[str]) -> list[str]:
    """The rows without those under a heading of their own that isn't your jobs', with no job's dates among them: a list
    of skills or wins set in two is still one column."""
    parts: list[list[str]] = [[]]
    for row in rows:
        if _section(row) or any(map(_known, PIECE.findall(row))):
            parts.append([])
        parts[-1].append(row)
    first, *headed = parts
    return first + [row for part in headed if any(_section(piece) == "Experience" for piece in PIECE.findall(part[0]))
                    or any(map(DATES.search, part)) for row in part]


def _signs_of_columns(text: str) -> int:
    """How many signs of columns the text has: a heading to the right of other text, or far to the right of another
    heading, two jobs' dates on one line, an address with a sentence after it, or, counted twice, a heading over your
    contact details with something else beside it, or three lines with a bullet beside what isn't one."""
    found = 0
    for page in text.expandtabs().split("\f"):
        heads = [(piece.start(), n) for row in page.splitlines() for n, piece in enumerate(PIECE.finditer(row)) if _known(piece[0])]
        left = any(start <= 3 for start, _ in heads)
        found += sum(1 for start, n in heads if n or (left and start > NARROWEST))
        beside = 0
        for row in filter(_side_by_side, _besides_lists(page.splitlines())):
            first, *_, last = re.split(r" {3,}", row.strip())
            if BULLET_MARK.match(last) and not _known(first) and not any(kind.match(first) for kind in (BULLET_MARK, DATE_FIRST, PLACE)):
                # A phone number is surely no list, and what starts in small letters can be a bullet's second line.
                beside += 2 if _contact_pieces(first) and not _contact_pieces(last) else not first[0].islower()
        found += 2 if beside > 2 else 0
        for n, row in enumerate(filter(str.strip, page.splitlines())):
            first, last = row.split()[0], row.split()[-1]
            said = PIECE.findall(row)
            if len(said) > 1 and said[0].rstrip(":").lower() in CONTACT and not _contact_pieces(said[1]):
                found += 1 if n else 2  # Your name is to the right of it, where nothing's above. Under your name, it can be a table's.
            found += last.isupper() and _known(last) and re.search(r"[a-z\d] \S+$", row.rstrip()) is not None
            found += sum(1 for piece in PIECE.finditer(row) if DATES.search(piece[0])) > 1
            found += any(kind.fullmatch(first) for kind in (EMAIL, LINK)) and len(re.findall(r" [a-z]+", row)) > 3
    return found


@dataclass
class Page:
    """A page's rows: those above its two columns, each column's, and those below them."""
    top: list[str]
    left: list[str]
    right: list[str]
    below: list[str]


def _cut(row: str, at: int) -> tuple[str, str, bool] | None:
    """What a row has on each side of `at`, and whether they nearly touch there, or None where its text runs across it."""
    if len(row) <= at:
        return row, "", False
    if row[at - 1] == " ":
        return row[:at].rstrip(), row[at:], row[at] != " " != row[at - 2]
    if len(row) < at + 4 and row[:at // 2].strip():
        return row, "", True  # A word a little too long for its column, such as an email address.
    return None


def _with_indented(rows: list[str], at: int, edge: list[int]) -> list[int]:
    """The rows of `edge`, which have text right where the second column starts, with those that it's set in on. A job
    that runs over to the top of the column leaves its bullets there, a little to the right of its next heading."""
    def set_in(row: str) -> bool:
        cut = _cut(row, at)
        if not cut or cut[2] or not cut[1].strip():
            return False
        said = cut[1].strip()
        near = len(cut[1]) - len(cut[1].lstrip()) <= INDENT
        return near and (bool(cut[0].strip() or BULLET_MARK.match(said) or DATES.search(said) or said[0].islower()) or said.endswith("."))

    found = set(edge)
    for way, start, stop in ((-1, edge[-1], -1), (1, edge[0], len(rows))):
        for n in range(start, stop, way):
            if set_in(rows[n]):
                found.add(n)
            elif not edge[0] <= n <= edge[-1] and len(rows[n]) > at and _cut(rows[n], at) is None:
                break  # Text across the page.
    return sorted(found)


def _parted(rows: list[str], at: int) -> Page | None:
    """The page's rows with a second column that starts at `at`, or None if text runs across the space before it."""
    rows = [row.rstrip() for row in rows]
    edge = [n for n, row in enumerate(rows) if row[at:at + 2].strip() and not row[at - 2:at].strip()]
    headed = any(_known(rows[n][at:]) or DATES.search(rows[n][at:]) for n in edge)
    if len(edge) < (1 if headed else 2):
        return None
    edge = _with_indented(rows, at, edge)
    if len(edge) < (2 if headed else 4):
        return None
    start, last = edge[0], edge[-1]
    cuts = [_cut(row, at) for row in rows[start:last + 1]]
    whole = [cut for cut in cuts if cut]
    # The words of a line across the page can part right there by chance, so few of them may.
    if len(whole) < len(cuts) or sum(1 for cut in whole if cut[2]) > len(edge) // 4:
        return None
    if any(cut[2] and cut[0].endswith(("|", "·", "•", ",")) and DATES.match(cut[1]) for cut in whole):
        return None  # A job on a line of its own across the page, whose dates start there by chance.
    first = start
    while first and len(rows[first - 1]) < at:
        first -= 1
    if first:  # Under text across the page, the columns start at a heading.
        first = next((n for n in range(start, first - 1, -1) if _known(rows[n][:at])), start)
    # As does what's under them, from the first line with text on both sides or across.
    end = next((n for n in range(last + 1, len(rows)) if len(rows[n]) >= at and rows[n][:at].strip()), len(rows))
    if end < len(rows):
        end = next((n for n in range(end, last, -1) if _known(rows[n]) and rows[n][:NARROWEST].strip()), 0)
        if not end:
            return None
    whole = [*((row, "", False) for row in rows[first:start]), *whole, *((row[:at].rstrip(), row[at:], False) for row in rows[last + 1:end])]
    return Page(rows[:first], [cut[0] for cut in whole], [cut[1] for cut in whole], rows[end:])


def _is_column(rows: list[str]) -> bool:
    """Whether these rows read as a column of a resume by themselves: with a heading over something, or your contact details."""
    said = [row.strip() for row in rows if row.strip()]
    return any(map(_known, said[:-1])) or sum(1 for row in said if EMAIL.fullmatch(row) or PHONE.fullmatch(row) or LINK.fullmatch(row)) > 1


def _has_jobs(rows: list[str]) -> bool:
    """Whether these rows have a job's dates and bullets. Dates alone and far in are set out to the right of a line that's in
    the other column, so the page is in one."""
    dated = any(DATES.search(row) and (len(row) - len(row.lstrip()) <= INDENT or not DATES.fullmatch(row.strip())) for row in rows)
    return dated and sum(1 for row in rows if BULLET_MARK.match(row.strip())) > 1


def _splits(rows: list[str]) -> list[tuple[int, Page]]:
    """Each way the page's rows part in two, with where the second column would start, the likeliest first."""
    starts = Counter(piece.start() for row in rows for piece in PIECE.finditer(row) if piece.start() >= NARROWEST)
    heads = {piece.start() for row in rows for piece in PIECE.finditer(row) if _known(piece[0])}
    # Where the most text starts can be a column's bullets, with a single job at its edge, a little to the left.
    common = [at for at, _ in starts.most_common(3)]
    lone = {at for at in starts if any(0 < most - at <= INDENT for most in common)}
    return [(at, page) for at, count in starts.most_common(100) if count > 1 or at in heads or at in lone for page in [_parted(rows, at)] if page]


def _beside_headings(page: Page) -> list[str] | None:
    """The rows of a page in one column that has its headings out to the left, each on a row of its own, or None for any
    other page."""
    heads = [n for n, row in enumerate(page.left) if _known(row)]
    if len(heads) < 2 or len(heads) < sum(1 for row in page.left[heads[0]:] if row.strip()) or any(map(_known, page.right)):
        return None
    beside = [part for n, (left, right) in enumerate(zip(page.left, page.right, strict=True))
              for part in ([left, right] if n in heads else [f"{left}    {right}".strip()])]
    return [*page.top, *beside, *page.below]


def _beside_dates(page: Page) -> bool:
    """Whether the page is one column that has each job's dates out to the left."""
    left = [row for row in page.left if row.strip() and not _known(row)]
    dated = sum(1 for row in left if DATES.search(row))
    return dated > 1 and dated * 2 >= len(left) and not any(map(_known, page.right))


def _jobs_beside(page: Page, headed: bool) -> bool:
    """Whether one of the page's columns has jobs and the other has no date or town, which could be set out to the right
    of a job. The other has a heading or your contact details in it too, for `headed`."""
    def loose(rows: list[str]) -> bool:
        said = [row.strip() for row in rows if row.strip()]
        return len(said) > 1 and not any(DATES.search(row) or (PLACE.match(row) and _real_place(row)) for row in said)

    return any(_has_jobs(jobs) and loose(other) and (not headed or (_is_column(other) and not _beside_headings(page)))
               for jobs, other in ((page.left, page.right), (page.right, page.left)))


def _side_by_side(row: str) -> bool:
    """Whether a row has text beside other text, apart from what's often set out to the right on a page in one column:
    dates, a town, a year, a page's number or a way to reach you."""
    said = [piece for piece in re.split(r" {3,}", row.strip()) if not LONE_MARK.match(piece)]
    while len(said) > 1 and (DATES.search(said[-1]) or (PLACE.match(said[-1]) and _real_place(said[-1]))
                             or _PAGE_NUMBER.match(said[-1]) or _contact_pieces(said[-1])):
        said.pop()
    return len(said) > 1


def _a_name(text: str) -> bool:
    """Whether a line reads as an employer's name, a title or a place, and not as what was done there: each word has a
    capital, or it's a title such as "Office manager"."""
    words = re.findall(r"[^\W\d_][\w'’.-]*", text)
    return (0 < len(words) < 9 and not _ends_a_sentence(text) and text[:1].isalnum()
            and (all(word[:1].isupper() or word in SMALL_WORDS for word in words) or (len(words) < 4 and _sure_title(text))))


def _named_under(rows: list[str], page: list[int], dated: set[int], among: set[int], outer: set[int]) -> set[int]:
    """The lines set in under a job's dates that name its employer or its title, where the lines with its dates and
    right above them, which aren't set in (`outer`), don't."""
    found: set[int] = set()
    for at, n in enumerate(page):
        if n not in dated:
            continue
        above = list(itertools.takewhile(lambda m: m not in dated and m in outer, reversed(page[:at])))
        said = [part for m in (n, *above) for part in _split_title(_fields(_dates(rows[m])[1]))]
        lacks = {"title", "org"} - {_kind(part) for part in said}
        for m in page[at + 1:]:
            kinds = {_kind(part) for part in _split_title(_fields(rows[m].strip()))}
            if m not in among or not (kinds == {"place"} or (lacks and _a_name(rows[m].strip()))):
                break
            found.add(m)
            lacks -= kinds if kinds & lacks else set() if kinds == {"place"} else lacks
    return found


def _with_drawn_bullets(rows: list[str], notes: list[str]) -> list[str]:
    """The rows of your jobs with a mark put on each bullet that has none, as when the PDF draws its bullets as shapes,
    which aren't text. They're known by being set in, all by much the same on a page, from the lines with your jobs' dates.
    A page where that doesn't hold stays as it is, and so do they all where any bullet has a mark. A "\f" starts a page."""
    jobs: list[list[int]] = [[]]
    within = False
    for n, row in enumerate(rows):
        if "\f" in row:
            jobs.append([])
        if _known(row) or _own_experience(row):
            within = _own_experience(row) or _section(row) == "Experience"
        elif within and row.strip():
            jobs[-1].append(n)
    if any(BULLET_MARK.match(rows[n].strip()) for page in jobs for n in page):
        return rows
    far = [len(row) - len(row.lstrip()) for row in (row.replace("\f", "") for row in rows)]
    said = [row.strip() for row in rows]
    out = list(rows)
    for page in jobs:
        dated = {n for n in page if DATES.search(rows[n])}
        level = min((far[n] for n in dated), default=0)
        inner = [n for n in page if dated and far[n] > level + 1]
        among = set(inner) - _named_under(said, page, dated, set(inner), {n for n in page if far[n] <= level})
        inner = [n for n in inner if n in among]
        under: list[list[int]] = [[]]  # How far each line is set in, a job at a time.
        for n in page:
            if n in dated:
                under.append([])
            elif n in among:
                under[-1].append(far[n])
        uneven = any(set_in and max(set_in) - min(set_in) > 1 for set_in in under)
        if (not inner or uneven or max(far[n] for n in inner) - min(far[n] for n in inner) > 3 or any(n in dated or _placed(said[n]) for n in inner)
                or any(DATES.match(said[n]) and "   " in said[n] for n in dated)):
            continue
        widest = max(len(rows[n].rstrip()) for n in page if n not in dated)
        for n in inner:
            above = said[n - 1] if n - 1 in among else ""
            # A capital starts a bullet far more often than it starts a full line's second half. A figure can do either.
            full = not said[n][0].isupper() and len(rows[n - 1].rstrip()) + 1 + len(said[n].split()[0]) > FULL_LINE * widest
            if not above or above.endswith(SENTENCE_END) or not (said[n][0].islower() or GOES_ON.search(above) or full):
                out[n] = rows[n].replace(said[n], f"• {said[n]}", 1)
    if out != rows:
        notes.append("Your jobs' bullets have no mark in this PDF's text, so each line set in under a job was read as one. Check where each starts.")
    return out


def _closed_up(page: Page) -> Page:
    """The page without the rows one column has only because the other has text there, which aren't gaps between lines."""
    both = list(zip(page.left, page.right, strict=True))
    return Page(page.top, [left for left, right in both if left.strip() or not right.strip()],
                [right for left, right in both if right.strip() or not left.strip()], page.below)


def _after_other_things(before: list[str], rows: list[str]) -> bool:
    """Whether `rows` start with a job, and no heading, where what's `before` them ends in a section that has none."""
    heads = [KNOWN.get(" ".join(row.strip().rstrip(":").lower().replace("&", "and").split())) for row in before if _known(row)]
    return bool(heads) and heads[-1] not in (None, "Experience") and _has_jobs(list(itertools.takewhile(lambda row: not _known(row), rows)))


def _far_in(row: str) -> bool:
    """Whether a row starts far enough in to be in a second column, with what isn't set out to the right or centred."""
    said = row.strip()
    return row[:NARROWEST].isspace() and not (DATES.search(said) or PLACE.match(said) or _PAGE_NUMBER.match(said) or _section(said))


def _whose(rows: list[str], aside: list[str]) -> bool:
    """Whether a page in one column, after one in two, goes on with your jobs. One that starts with no heading could go on
    with either column, but for a line too long for the narrow one, `aside`."""
    said = [row.strip() for row in itertools.takewhile(lambda row: not _known(row) and not _section(row), rows) if row.strip()]
    return not said or not aside or max(map(len, said)) > 1.2 * max(len(row.strip()) for row in aside)


def _columns(text: str, notes: list[str]) -> list[Line] | None:
    """The lines of a resume laid out in two columns, each column's together, or None for any other. Refused when they
    can't be told apart.

    Your name and contact details go first, then the column with your jobs, then the other. With jobs in both, or in
    neither, the left one is read before the right."""
    sheets = [sheet.splitlines() for sheet in text.expandtabs().split("\f")]
    pages: list[Page | list[str]] = []
    at, one = 0, False
    for rows in sheets:
        splits = _splits(rows)
        found = next(((start, page) for start, page in splits if (_is_column(page.left) and _is_column(page.right))
                      or (_has_jobs(page.left) and _has_jobs(page.right)) or _jobs_beside(page, headed=not at or abs(start - at) > INDENT)), None)
        if found:
            at = found[0]
            pages.append(_closed_up(found[1]))
            continue
        if at and (any(map(_side_by_side, rows)) or any(map(_far_in, rows))):
            raise Refused(IN_COLUMNS)  # The columns of the page before go on here, and don't part.
        headed = next((beside for _, page in splits for beside in [_beside_headings(page)] if beside), None)
        one = one or headed is not None or any(_beside_dates(page) for _, page in splits)
        pages.append(headed or rows)
    if not at:
        return _wrapped("\n".join(row for page in pages if isinstance(page, list) for row in page), notes) if one else None

    parted = [page for page in pages if isinstance(page, Page)]
    sides = [[row for page in parted for row in page.left], [row for page in parted for row in page.right]]
    left = right = False
    has_them: tuple[Callable[[list[str]], bool], ...] = (
        lambda rows: any(_section(row) == "Experience" for row in rows), lambda rows: any(map(_own_experience, rows)), _has_jobs)
    for your_jobs in has_them:  # The surest sign of which has them is read first.
        if not left and not right:
            left, right = map(your_jobs, sides)
    if left != right:
        # Jobs in the other column before any heading of its own carry on from this one, or can't be placed.
        loose = itertools.takewhile(lambda row: not _known(row) and not _section(row), sides[1] if left else sides[0])
        if any(DATES.search(row) or BULLET_MARK.match(row.strip()) for row in loose):
            if right:
                raise Refused(IN_COLUMNS)
            right = True
    if left != right and any(_has_jobs(theirs) and not _has_jobs(yours) for page in parted
                             for yours, theirs in [(page.left, page.right) if left else (page.right, page.left)]):
        raise Refused(IN_COLUMNS)  # The columns change places from one page to the next.
    top: list[str] = []
    main: list[str] = []
    aside: list[str] = []
    below: list[str] = []
    for page in pages:
        flow = below or main
        if isinstance(page, list):
            if main and not below and left != right and not _whose(page, aside):
                raise Refused(IN_COLUMNS)
            (flow if main else top).extend([*page, "\f"])
            continue
        (flow if main else top).extend(page.top)
        flow = below or main
        yours = [page.left, page.right] if left == right else [page.left if left else page.right]
        if any(_after_other_things([*flow, *itertools.chain(*yours[:n])], rows) for n, rows in enumerate(yours)):
            raise Refused(IN_COLUMNS)
        for rows in yours:
            flow += [*rows, "\f"]
        if left != right:
            aside += [*(page.right if left else page.left), ""]
        below += page.below
    if any(_signs_of_columns("\n".join(rows)) for rows in (top, main, aside, below)):
        return None  # There are more than two, or they touch.
    notes.append("Read this PDF as two columns, one after the other. Check that each line is under its own heading.")

    if top and any(_section(row) == "Experience" for row in top):
        whole = _with_drawn_bullets([*top, "\f", *main], notes)
        top, main = whole[:len(top)], whole[len(top) + 1:]
    else:
        main = _with_drawn_bullets(main, notes)
    # A narrow column can part a job's dates.
    return _in_one(*(_wrapped(WRAPPED_DATES.sub(r"\g<dates> ", "\n".join(rows)), notes) for rows in (top, main, aside, below)))


def _in_one(top: list[Line], main: list[Line], aside: list[Line], below: list[Line]) -> list[Line]:
    """The lines of a page in two columns as one: those above the columns, the column with your jobs, the other, and those
    below, with your name and contact details from any of them first. Refused when it can't be told where some belong."""
    sections: list[list[Line]] = []

    def flowed(lines: list[Line], named: bool = False) -> tuple[list[Line], list[Line]]:
        """The lines: those before their first heading, and the rest without your contact details. A name or a
        headline in capitals isn't a heading, so one of its own words is only after those, or where `named` has them."""
        before: list[Line] = []
        rest: list[Line] = []
        now = before
        for line in lines:
            details = bool(_contact_pieces(line.text))
            if _known(line.text) or _own_experience(line.text) or (not details and _section(line.text) and (now is not before or named)):
                now = rest
                if " ".join(line.text.rstrip(":").lower().split()) in CONTACT:
                    now = []
                    sections.append(now)
                    continue
            named = named or details
            now.append(line)
        return before, rest

    over, above = flowed(top)
    first, body = flowed(main)
    beside, rest = flowed(aside, bool(over or first))
    if above and any(not _contact_pieces(line.text) for line in beside):
        raise Refused(IN_COLUMNS)  # It could be the end of what's above the columns.
    under = [line for part in flowed(below) for line in part]
    if above:
        above, first = above + first, []
    contact, header = _contact_details([*over, *first, *beside])
    others: list[Line] = []
    for section in sections:
        found_there, unread = _contact_details(section)
        contact += found_there
        others += unread
    header = [Line(_in_title_case(line.text)) if n and _section(line.text) else line for n, line in enumerate(header)]
    return [*header[:1], *contact, *header[1:], *above, *body, *rest, *under, *([Line("Contact", heading=True), *others] if others else [])]


def _in_title_case(text: str) -> str:
    """A headline in capitals as it would be in a sentence, so it isn't read as a heading: "VP of Sales"."""
    return " ".join(word.lower() if word.lower() in SMALL_WORDS else word if len(word) < 4 else word.capitalize() for word in text.split())


def _contact_details(lines: list[Line]) -> tuple[list[Line], list[Line]]:
    """Your contact details from under a heading of their own, without the words or signs that name each, and the lines
    there that aren't any."""
    said: list[str] = []
    for line in lines:
        text = re.sub(r"^[^\w(+]+", "", line.text)
        text = CONTACT_LABEL.sub("", text, count=1) if CONTACT_LABEL.match(text) else text
        whole = said[-1] + text if said else ""
        if (re.fullmatch(r"[a-z0-9./@_-]+", text) and re.search(r"[@/]", whole) and any(kind.fullmatch(whole) for kind in (EMAIL, LINK))
                and (said[-1][-1] in "-/._@" or text[0] in "-/._@" or not _contact_pieces(said[-1]))
                and (said[-1][-1] == "@" or not _contact_pieces(text))):
            said[-1] = whole  # An address too long for the column.
        elif text:
            said.append(text)
    return [Line(text) for text in said if _contact_pieces(text)], [Line(text) for text in said if not _contact_pieces(text)]


# Reading a line -----------------------------------------------------------------------------------------------------

def _marked(line: Line) -> Line:
    """The line with any bullet mark taken off, and noted."""
    text = line.text.replace(" ", " ").strip()
    mark = BULLET_MARK.match(text)
    if mark and text[mark.end():] and not DATES.match(text):
        return replace(line, text=text[mark.end():].strip(), bullet=True)
    return replace(line, text=text)


# Bullets run together on one line, as a PDF read in its plain order can give them: "Skills • Python: ... • Leadership: ...".
INLINE_BULLET = re.compile(r"\s+[•●▪■]\s+")
SENTENCE_END = (".", "!", "?", ":", ";")


def _inline_bullets(text: str) -> list[Line]:
    """A line holding several bullets, split into them. A contact line set out with bullets between short items, such as
    "City, ST • name@example.com", stays one line: only bullets that read as sentences, or that follow a section's
    name, are split off."""
    parts = INLINE_BULLET.split(text)
    if len(parts) < 2 or not (_section(parts[0]) or any(len(part.split()) >= 4 for part in parts[1:])):
        return [_marked(Line(text))]
    return [_marked(Line(parts[0]))] + [Line(part.strip(), True) for part in parts[1:] if part.strip()]


def _join(first: str, rest: str) -> str:
    """Two pieces of a wrapped line as one. A word broken at its hyphen, "AI-" then "assisted", is joined without a space."""
    if first.endswith("-") and rest[:1].islower():
        return re.sub(r"\s*-$", "-", first) + rest
    return f"{first} {rest}"


# How full a line has to be, next to the longest one in the file, for its text to have run onto the next. A PDF's lines
# are laid out by the width of their letters, so equally full ones differ by some characters.
FULL_LINE = 0.8
# A line that ends in one of these, a comma, a slash or a hyphen goes on, whatever the next one looks like.
GOES_ON = re.compile(r"(?:[,/&-]|\b(?:a|about|across|an|and|as|at|by|during|for|from|in|including|into|of|on|or|over|that|the|"
                     r"through|to|under|using|via|which|while|with|within))$", re.I)
SMALL_WORDS = frozenset(["a", "an", "and", "at", "by", "de", "del", "for", "in", "la", "of", "on", "the", "to"])


def _placed(text: str) -> bool:
    """Whether a line is a name and then a place, as an employer's is: "Kestrel Diner, Toledo, OH"."""
    parts = _fields(text)
    return len(parts) > 1 and _kind(parts[-1]) == "place" and _real_place(parts[-1])


def _ends_a_sentence(text: str) -> bool:
    return text.endswith((".", "!", "?")) and not COMPANY_ENDINGS.match(text.split()[-1])


def _sentence(text: str) -> bool:
    """Whether a line is a sentence, and so not an employer or a title: three words or more, not all with a capital."""
    words = text.split()
    return len(words) > 2 and _ends_a_sentence(text) and any(word[0].islower() and word not in SMALL_WORDS for word in words)


def _describes(text: str) -> bool:
    """Whether a line says what was done in a job, with a full stop after it or without: most of its words are in small letters,
    as no employer's or title's are."""
    words = [word for word in text.split() if word not in SMALL_WORDS]
    return _sentence(text) or sum(1 for word in words if word[0].islower()) > max(3, len(words) // 2)


def _says_what(text: str) -> bool:
    """Whether a line ends as what was done does, and not as "Corvid Freight, Inc." does."""
    return text.endswith(".") and (_ends_a_sentence(text) or any(word[0].islower() and word not in SMALL_WORDS for word in text.split()))


def _over_a_job(text: str, after: list[str]) -> bool:
    """Whether a line reads as an employer's or a title's own line: a short name, with the dates on one of the two lines
    under it, `after`."""
    words = re.findall(r"[^\W\d_][\w'’.-]*", text)
    if (len(text) > 80 or text.endswith(SENTENCE_END) or not words or not text[:1].isalnum() or text[:1].islower()
            or not (_placed(text) or all(word[:1].isupper() or word in SMALL_WORDS for word in words))):
        return False
    for under in after:
        dated = DATES.search(under) or OPEN_DATES.search(under)
        if under[:1].islower() or _section(under) or (BULLET_MARK.match(under) and not DATES.match(under)):
            return False
        if dated:
            return True
        if len(under) > 80 or under.endswith(SENTENCE_END):
            return False
    return False


def _wrapped(text: str, notes: list[str] | None = None) -> list[Line]:
    """Lines from plain text, where a long bullet or paragraph is wrapped across several lines and has to be joined.
    `notes` gains each line it joined that could as well have been an employer's or a title's."""
    out: list[Line] = []
    after_mark = False
    rows = text.replace("\f", "\n").splitlines()
    filled = [at for at, row in enumerate(rows) if row.strip()]
    order = {at: n for n, at in enumerate(filled)}
    widest = max((len(rows[at].rstrip()) for at in filled if not DATES.search(rows[at])), default=0)
    for at, raw in enumerate(rows):
        stripped = raw.replace(" ", " ").strip()
        if not stripped:
            if out and out[-1].text:
                out.append(Line(""))  # a paragraph break, so the next line isn't joined on
            continue
        if LONE_MARK.match(stripped):
            after_mark = True  # Some PDFs put the bullet mark on a line of its own.
            continue
        first, *more = _inline_bullets(stripped)
        line = Line(first.text, first.bullet or after_mark, first.heading)
        after_mark = False
        # A PDF laid out with space after each paragraph can put a blank line inside a wrapped bullet, before its tail:
        # a bullet that hasn't ended its sentence, then a line that starts in lower case or with a number, or that ends the
        # sentence, is still that bullet.
        if (len(out) >= 2 and not out[-1].text and out[-2].bullet and not line.bullet
                and (line.text[:1].islower() or line.text[:1].isdigit() or _ends_a_sentence(line.text))
                and not out[-2].text.endswith(SENTENCE_END)):
            out.pop()
        prev = out[-1] if out else None
        joins = bool(prev and prev.text and _continues(prev, line))
        if joins and prev and not GOES_ON.search(prev.text):
            after = [rows[n].replace("\xa0", " ").strip() for n in filled[order[at] + 1:order[at] + 3]]
            over = _over_a_job(line.text, after)
            loose = _placed(line.text) or (after and _placed(after[0])) or (_titled(line.text) and LOOSE_DATE.search(line.text))
            if prev.bullet and _a_name(line.text) and loose:
                joins = False  # A job that gives no dates this reads.
            elif over or (prev.bullet and line.text[:1].isupper() and _a_name(line.text)):
                # An employer or a title, unless the line above it was full, so that its text may have run on.
                above = rows[filled[order[at] - 1]].rstrip()
                full = len(above) + 1 + len(line.text.split()[0]) > FULL_LINE * widest
                joins = full and not _placed(line.text)
                if joins and over and notes is not None:
                    notes.append(f"Read {line.text!r} as the end of the line above it. If it's an employer or a title, "
                                 "the job under it is in the wrong place.")
        if prev and joins:
            out[-1] = replace(prev, text=_join(prev.text, line.text), rows=(*(prev.rows or (prev.text,)), line.text))
        else:
            out.append(replace(line, gap=bool(prev and not prev.text)))
        out += more
    return [line for line in out if line.text]


def _continues(prev: Line, line: Line) -> bool:
    """Whether `line` is the rest of `prev`, wrapped."""
    if line.bullet or _section(line.text) or any(dates.search(text) for dates in (DATES, OPEN_DATES) for text in (line.text, prev.text)):
        return False
    if _section(prev.text) or (not prev.bullet and len(prev.text) < 60):
        return False  # A short line on its own is a heading, a name or a field, not a wrapped sentence.
    if "|" in prev.text or _contact_pieces(line.text) or _contact_pieces(prev.text):
        return False  # Fields or contact details, which are laid out one line each.
    return line.text[:1].islower() or not prev.text.rstrip().endswith((".", "!", "?", ":", ";"))


def _date_note(lines: list[Line]) -> list[str]:
    """A note on dates such as 09/01/2012, which are read with the month first and could be the first of September or the
    ninth of January, unless one such as 08/31/2016 shows which."""
    dates = [match for line in lines for ends in [DATES.search(line.text)] if ends for match in FULL_DATE.finditer(ends[0])]
    read: list[tuple[str, int, int]] = []
    for match in dates:
        first, second, _year = match[0].split(match["sep"])
        if match["sep"] != ".":
            read.append((match[0], int(first), int(second)))
    if any(first <= 12 < second for _, first, second in read):
        return []
    unsure = next((text for text, first, second in read if first <= 12 and second <= 12 and first != second), "")
    return [f"Read {unsure} as {_when(unsure)}, with the month first. If your resume puts the day first, correct it and any "
            "like it."] if unsure else []


# Reading the structure ---------------------------------------------------------------------------------------------

def _section(text: str, styled: bool = False, in_experience: bool = False) -> str | None:
    """The section heading this line is, in Pyrite's words where it's a common one, or None."""
    words = re.sub(r"\s+", " ", text.strip().rstrip(":").replace("&", "and")).strip()
    key = words.lower()
    if key in KNOWN:
        return KNOWN[key]
    if key in OTHER_SECTIONS:
        return words if not words.isupper() else words.capitalize()
    if not words or len(words.split()) > 5 or re.search(r"\d", words) or DATES.search(words):
        return None
    if styled or (words.isupper() and len(words) > 3 and not in_experience) or text.isupper() and resumelist.set_aside(words):
        return words.capitalize() if text.isupper() else words
    return None


def _own_heading(lines: list[Line], at: int, within: str) -> str | None:
    """The section the line at `at`, in the section `within`, starts, where it's a heading of its own words that ends in
    "Experience" and has dates under it: "Experience" for one over jobs, such as "Clinical Experience" or "Teaching
    Experience", and its own words for "Leadership Experience" and the like."""
    line = lines[at]
    text = line.text.strip().rstrip(":")
    words = text.lower().split()
    if (line.bullet or not 2 <= len(words) <= 5 or words[-1] != "experience" or " ".join(words) in (*KNOWN, *OTHER_SECTIONS)
            or NOT_HEADINGS & set(words) or not all(w[:1].isupper() or w in SMALL_WORDS or w == "&" for w in text.split())):
        return None
    above = lines[at - 1] if at else None
    if within == "Experience" and above and not above.bullet and not line.heading and len(above.text) < 60:
        return None  # Under an employer's or a title's line, it's a team's name.
    under = itertools.takewhile(lambda below: not _section(below.text, in_experience=True), lines[at + 1:])
    if not any(DATES.search(below.text) for below in under):
        return None
    if NOT_JOBS & set(words):
        return text.capitalize() if text.isupper() else text
    return "Experience"


# What a heading over jobs says in words of its own, "Jobs held" or "Where I've worked", and one over schools, all of whose words are these.
_OF_WORK = frozenset(("work", "worked", "working", "job", "jobs", "employment", "employers", "career", "careers", "positions", "occupation"))
_OF_SCHOOL = frozenset(("education", "educational", "school", "schools", "schooling", "academic", "academics", "degrees", "studies"))
_WITH_SCHOOL = _OF_SCHOOL | {"and", "attended", "background", "certificates", "certifications", "credentials", "formal", "history", "licenses", "my",
                             "qualifications", "training"}


def _own_words(lines: list[Line]) -> dict[int, str]:
    """Each line that heads your jobs or your schools in words of its own, and which, where the resume has no heading for them in words
    Pyrite knows. Only what's under it makes that sure: a whole job, its title, its employer and its dates, or a degree or a school."""
    known = {_section(line.text, line.heading) or _own_heading(lines, at, "") for at, line in enumerate(lines) if not line.bullet}
    found: dict[int, str] = {}
    for at, line in enumerate(lines):
        words = re.findall(r"[a-z]+", re.sub(r"['’][a-z]+", "", line.text.lower()))
        if line.bullet or not words or len(words) > 5 or re.search(r"[\d,|]", line.text) or line.text.endswith("."):
            continue
        under = [below.text for below in itertools.takewhile(lambda below: not below.bullet and not _describes(below.text), lines[at + 1:at + 4])]
        if "Experience" not in known and _OF_WORK.intersection(words) and not NOT_JOBS.intersection(words):
            dated = next((n for n, text in enumerate(under) if DATES.search(text)), None)
            # The dates' own line, those over it, and one under it: "Cashier", its dates, then "Contoso Foods, Dayton, OH".
            job = [part for text in under[:dated + 2] for part in _split_title(_fields(_dates(text)[1])) if not _a_team(part)] if dated is not None else []
            kinds = list(map(_kind, job))
            if "org" in kinds and ("title" in kinds or (kinds.count("org") > 1 and "place" in kinds)):
                found[at] = "Experience"
        elif "Education" not in known and _OF_SCHOOL.intersection(words) and _WITH_SCHOOL.issuperset(words) and any(map(education.read, under[:2])):
            found[at] = "Education"
    return found


# The words of a section that a job can have a part of its own under, as "Key Achievements:" over its last bullets.
IN_A_JOB = frozenset(["projects", "selected projects", "key projects", "patents", "patent", "awards", "honors", "awards and honors", "honors and awards",
                      "achievements", "key achievements", "leadership", "training", *(name for name, canon in KNOWN.items() if canon == "Skills")])


def _parts_of_jobs(lines: list[Line]) -> set[int]:
    """Where a section's word, if it's in the Experience section, is over a part of the job it's in: another job comes after
    what's under it. One with a job right under it, or with none before the next section, is a section."""
    parts: set[int] = set()
    for at in reversed(range(len(lines))):  # From the end, since one with another such word after it goes by that one.
        if (" ".join(lines[at].text.strip().rstrip(":").lower().replace("&", "and").split()) not in IN_A_JOB
                and not (lines[at].text.isupper() and resumelist.set_aside(lines[at].text))):
            continue
        big = lines[at].heading or lines[at].text.isupper()
        end = next((n for n in range(at + 1, len(lines)) if _section(lines[n].text, lines[n].heading, in_experience=not big)
                    or _own_heading(lines, n, "Experience")), len(lines))
        if _job_after(lines, at + 1, end) is not None or (end in parts and end > at + 1):
            parts.add(at)
    return parts


def _job_after(lines: list[Line], start: int, end: int) -> int | None:
    """Where a job's dates are among these lines, with something before the job that isn't one, or None."""
    for n in range(start, end):
        if lines[n].bullet or not DATES.search(lines[n].text):
            continue
        first = n
        while first > start and not lines[first - 1].bullet and not _describes(lines[first - 1].text) and n - first < 3:
            first -= 1
        if first == start:
            return None  # What's right under it is an entry of its own.
        around = [*lines[first:n + 1], *itertools.takewhile(lambda line: not line.bullet, lines[n + 1:min(n + 2, end)])]
        if any(_kind(part) == "title" for line in around for part in _split_title(_fields(_dates(line.text)[1]))):
            return n
    return None


def _over_a_volunteers_job(lines: list[Line], at: int) -> bool:
    """Whether a line such as "Community Service", in the Experience section, is an employer's: it isn't set as a heading,
    and a title with dates is right under it."""
    line = lines[at]
    if line.heading or line.bullet or " ".join(line.text.strip().rstrip(":").lower().split()) not in MAYBE_EMPLOYERS:
        return False
    under = list(itertools.takewhile(lambda below: not below.bullet, lines[at + 1:at + 3]))
    dated = next((n for n, below in enumerate(under) if DATES.search(below.text)), None)
    return dated is not None and any(_kind(p) == "title" for below in under[:dated + 1]
                                     for p in _split_title(_fields(_dates(below.text)[1])))


def _day_first(first: int, sep: str, second: int) -> bool:
    """Whether a full date in figures is day, month, year: 31/08/2016 has to be, and 31.08.2016's form always is."""
    return second <= 12 and (first > 12 or sep == ".")


def _when(text: str) -> str:
    text = text.strip().rstrip(".")
    low = text.lower()
    if low in ("present", "current", "now", "today"):
        return "Present"
    full = re.fullmatch(r"(\d{1,2})([/.-])(\d{1,2})\2(\d{4})", text)
    if full:
        first, second = int(full[1]), int(full[3])
        month = second if _day_first(first, full[2], second) else first
        return f"{MONTHS[month - 1]} {full[4]}" if 1 <= month <= 12 else full[4]
    numeric = re.fullmatch(r"(\d{1,2})/(\d{4})", text)
    if numeric and 1 <= int(numeric[1]) <= 12:
        return f"{MONTHS[int(numeric[1]) - 1]} {numeric[2]}"
    year_first = re.fullmatch(r"(\d{4})-(\d{2})", text)
    if year_first:
        return f"{MONTHS[int(year_first[2]) - 1]} {year_first[1]}"
    named = re.fullmatch(rf"({_MONTH})\s+(\d{{4}})", text, re.I)
    if named:
        return f"{named[1][:3].capitalize()} {named[2]}"
    return text


# How long a job was, right after its dates, which say it already: "· 2 yrs 9 mos", "(2 years)".
_LENGTH = r"\d{1,2}(?:\.\d)?\+?\s*(?:years?|yrs?|months?|mos?)\b\.?"
HOW_LONG = re.compile(rf"\s*(?:[·•|,–—-]\s*{_LENGTH}(?:(?:\s*,|\s+and)?\s*{_LENGTH})?(?=\s*(?:$|[·•|,)]))|\(\s*{_LENGTH}(?:(?:\s*,|"
                      rf"\s+and)?\s*{_LENGTH})?\s*\))", re.I)


def _dates(text: str) -> tuple[str, str]:
    """The line's date range written as "Jan 2020 – Present", and the line without it."""
    found = DATES.search(text)
    if not found:
        return "", text
    long = HOW_LONG.match(text, found.end())
    rest = (text[:found.start()] + " | " + text[long.end() if long else found.end():])
    rest = re.sub(r"\(\s*\|\s*\)|\[\s*\|\s*\]", " | ", rest)
    return f"{_when(found['start'])}{DATE_SEP}{_when(found['end'])}", rest


def _within(dates: str, others: str) -> bool:
    """Whether one job's dates, as _dates writes them, fall within another's. By their years alone where one has no month."""
    def ends(said: str) -> list[tuple[int, int]]:
        years = [(re.search(r"\d{4}", end), end[:3]) for end in said.split(DATE_SEP)]
        return [(int(year[0]) if year else 9999, MONTHS.index(month) + 1 if month in MONTHS else 0) for year, month in years]

    def in_order(first: tuple[int, int], second: tuple[int, int]) -> bool:
        return first <= second if first[1] and second[1] else first[0] <= second[0]

    (start, end), (first, last) = ends(dates), ends(others)
    return in_order(first, start) and in_order(end, last)


def _trim(part: str) -> str:
    """A field without the separators around it, and without a bracket left over from one, but with a bracket that
    closes one inside it: "Software Engineer (Test Systems)" keeps its ")" (round 3's QA)."""
    part = part.strip(" ,;")
    for opening, closing in ("()", "[]"):
        while part.startswith(opening) and part.count(opening) > part.count(closing):
            part = part[1:].strip(" ,;")
        while part.endswith(closing) and part.count(closing) > part.count(opening):
            part = part[:-1].strip(" ,;")
        if part.startswith(opening) and part.endswith(closing) and part.count(opening) == 1 == part.count(closing):
            part = part[1:-1].strip(" ,;")  # A field set off whole in brackets, "(Remote)".
    return part


def _fields(text: str) -> list[str]:
    parts = []
    for part in FIELD_SEP.split(text):
        part = _trim(part)
        if not part:
            continue
        trailing = TWO_PLACES.search(part) or TRAILING_PLACE.search(part)
        if trailing and not PLACE.match(part):
            parts += [piece for piece in (part[:trailing.start()].strip(" ,"), trailing["place"]) if piece]
        else:
            parts.append(part)
    return parts


# An entry under Education, Certifications and the like: its fields come apart at a bar, a dot, a tab or a wide gap, and a
# spaced dash stays, since it's as often part of the name, as in "Solutions Architect – Associate" (#306).
ENTRY_SEP = re.compile(r"\s*(?:\||\t+| {3,})\s*|\s+[•·●◦]\s+")


def _entry_fields(text: str) -> list[str]:
    # A dash left at either end stood between the entry and its dates, which are out of it by now.
    return [part for part in (_trim(re.sub(r"^\s*[–—-]\s|\s[–—-]\s*$", "", piece)) for piece in ENTRY_SEP.split(text)) if re.search(r"\w", part)]


def _dates_apart(text: str) -> bool:
    """Whether an entry's dates are a part of their own, which can go at its end: they end it, or bars or gaps set them apart. "12 credits in
    2025–2026, including Laser Therapy" says something with them, and is kept as it's written."""
    found = DATES.search(text)
    if not found or _describes(text):
        return False
    before, after = text[:found.start()].rstrip(), text[found.end():].lstrip(")]")
    if after.strip(" .,;") and not ENTRY_SEP.match(after):
        return False
    in_brackets = before.count("(") + before.count("[") > before.count(")") + before.count("]")
    return not _IN_A_SENTENCE.search(before) and (not in_brackets or before.endswith(("(", "[")))


# A word the dates after it go with: "from 2019 to 2021", "in 2025–2026".
_IN_A_SENTENCE = re.compile(r"\b(?:between|by|during|for|from|in|of|since|through|throughout|until)$", re.I)


# The words of an employer's own name that has an "at" in it, "The Inn at Mill Bay" and "University of Ohio at Lima", and not of
# a department before one, "Produce at Contoso".
VENUE = re.compile(r"\b(?:the|apartments?|arena|bar|cafe|café|center|centre|church|clinic|club|college|commons|estates?|farms?|galleria|gardens?|"
                   r"grill|homes?|hospital|hotel|house|inn|landing|lodge|lofts|mall|manor|market|marketplace|museum|park|place|plaza|residences?|"
                   r"resort|restaurant|school|shoppes|shops|spa|stores?|suites?|tavern|theat(?:er|re)|towers?|university|villages?|villas?)\b", re.I)
# The words an employer's name ends in, and one it has an "of" after, that no title does: "Family Dental", "Quill Partners", "City of Erie". They
# only help a guess between two names that are neither a title this knows.
_ORG_LAST = re.compile(
    r"(?:academy|agency|associates|association|auto|bakery|bank|brothers|bros|builders|bureau|care|chiropractic|company|construction|contracting|"
    r"contractors|corporation|council|county|credit union|dental|dentistry|dermatology|diner|district|electric|enterprises|farms|financial|fitness|"
    r"foods|foundation|foundry|freight|group|grocers|grocery|gym|haulage|health|healthcare|heating|holdings|imaging|incorporated|industries|"
    r"institute|insurance|kitchen|laboratories|laboratory|labs?|landscaping|library|limited|logistics|manufacturing|media|medical|medicine|mills?|"
    r"ministries|motors|nursery|optical|orthodontics|partners|pediatrics|pharmacy|plumbing|properties|realty|rehab|rehabilitation|roofing|salon|"
    r"schools|services|society|solutions|sons|staffing|steel|studios?|supply|systems|technologies|transport|transportation|trucking|warehouse|works)", re.I)
_ORG_OF = re.compile(r"\b(?:bank|board|church|city|college|county|department|friends|institute|school|state|town|university|village) of\b", re.I)
COMPANY_ENDINGS = re.compile(r"^(?:inc|llc|ltd|plc|corp|co|gmbh|lp|llp|pc|sa|ag|bv)\.?$", re.I)
STATE_NAMES = frozenset(name.lower() for name in US_STATES.values())
# "Milwaukee WI": a town and a state's code with no comma between. Only a US state's code counts, so a title that ends
# in two capitals, such as "Engineer II", isn't read as a place.
TOWN_AND_STATE = re.compile(r"^(?P<town>[A-Z][A-Za-z.' -]*[A-Za-z.])\s+(?P<state>[A-Z]{2})$")


def _an_employers(name: str) -> bool:
    """Whether a name that's no title this knows has an employer's words in it."""
    last = name.split()[-1:] or [""]
    return bool(COMPANY_ENDINGS.match(last[0]) or _ORG_LAST.fullmatch(last[0]) or VENUE.fullmatch(last[0])
                or VENUE.fullmatch(last[0].removesuffix("s")) or _ORG_OF.search(name)
                or name.lower().startswith("the ") or name.lower().endswith(" credit union"))


# The titles that are people's names as well, and so a business's.
_A_NAME_TOO = re.compile(r"\b(?:baker|carpenter|coach|cook|driver|farmer|gardener|packer|painter)$", re.I)


def _unsure_of(employer: str, title: str) -> bool:
    """Whether a title could as well be a business's name, as "Thomas Cook" is, and nothing in the employer's says it's one."""
    return bool(_A_NAME_TOO.search(title)) and not _sure_title(title) and not _an_employers(employer)


def _name_at_a_place(fields: list[str]) -> str:
    """The one name on a line that has a place after it, as an employer's line does, or ""."""
    names = [part for part in fields if _kind(part) != "place"]
    return names[0] if len(names) == 1 and len(fields) > 1 and fields[0] == names[0] and _real_place(fields[-1]) else ""


def _region(text: str) -> bool:
    """A state, province or country after a town's comma: a code in two capitals, or a US state's name."""
    return bool(re.fullmatch(r"[A-Z]{2}", text)) or text.lower() in STATE_NAMES


def _real_place(part: str) -> bool:
    """A field PLACE takes for a place that is one: Remote, or a town and its region. "Lakeshore Instruments, Analyst"
    has a place's shape, a capitalized name, a comma and a capitalized word, but no region at its end."""
    if part in ("Remote", "Hybrid"):
        return True
    return _region(re.sub(r"\s+(?:\d{5}|area)$", "", part).rsplit(",", 1)[-1].strip())


def _comma_fields(text: str) -> list[str]:
    """A role written on one line with only commas between its parts, as "Employer, Title, Milwaukee, WI": each part
    on its own, with a town and its region put back together, and an "Inc." kept with the name before it."""
    out: list[str] = []
    for part in (_trim(p) for p in text.split(",")):
        if not part:
            continue
        if out and (_region(part) or COMPANY_ENDINGS.match(part) or (_kind(out[-1]) == "place" and re.match(r"(?:and|later|near|now|then)\s+[A-Z]", part))):
            out[-1] = f"{out[-1]}, {part}"
            continue
        town = TOWN_AND_STATE.match(part)
        out.append(f"{town['town']}, {town['state']}" if town and town["state"] in US_STATES else part)
    return out


def _role_fields(rest: str, alone: bool) -> list[str]:
    """A dated line's fields, its dates taken out, with any "Title, Employer" split apart. A line with nothing but
    commas between its parts is read part by part as well, when the usual reading finds no title and employer, or takes
    something for a place that isn't one, or a town for an employer. "Lakeshore Instruments, Analyst, Milwaukee, WI" was
    read as two places and lost, and "…, Embedded Software Engineer, Milwaukee WI" took the town for the employer.
    `alone` says no lines came before it that could name its employer, which the usual reading then uses."""
    parts = _split_title(_fields(rest))
    chunks = [chunk for chunk in FIELD_SEP.split(rest) if chunk.strip(" ,;()[]|")]
    if not alone or len(chunks) != 1 or "," not in chunks[0]:
        return parts
    read_as = [(part, _kind(part)) for part in parts]
    kinds = {kind for _, kind in read_as}
    misread = ({"title", "org"} - kinds
               or any(kind == "place" and not _real_place(part) for part, kind in read_as)
               or any(kind == "org" and (TOWN_AND_STATE.match(part) or _region(part)) for part, kind in read_as))
    listed = _comma_fields(chunks[0])
    if not all(_sure_title(part) for part in listed if _kind(part) == "title"):
        listed = _with_employer(listed, first=True)  # "Thomas Cook, Sales Associate, Milwaukee, WI"
    read = [_kind(part) for part in listed]
    return listed if misread and "title" in read and "org" in read else parts


def _split_title(parts: list[str]) -> list[str]:
    """"Staff Engineer, Acme" and "Staff Engineer at Acme" as a title and an employer, and "Charge Nurse, Telemetry at Acme"
    as a title with its team and an employer."""
    out: list[str] = []
    for part in parts:
        placed = re.fullmatch(r"(?P<title>[^,]+(?:,[^,]+)*,\s+(?P<team>[^,]+?))\s+(?:at|@)\s+(?P<org>[^,]+)", part)
        if (placed and _titled(placed["title"].split(",")[0]) and (TEAM.fullmatch(placed["team"]) or not VENUE.search(placed["team"]))
                and not re.search(r"\s(?:at|@)\s", placed["title"])):
            out += [Titled(placed["title"]), Employed(placed["org"].strip())]
            continue
        split = re.fullmatch(rf"(?P<title>.+?)(?:,\s+|\s+at\s+|\s+@\s+)(?P<org>[^,]+(?:,\s+{COMPANY_ENDINGS.pattern[1:-1]})?)", part, re.I)
        if not split or PLACE.match(split["org"]) or COMPANY_ENDINGS.match(split["org"].strip()):
            out.append(part)
            continue
        first, second = split["title"].strip(), split["org"].strip()
        at = part[split.end("title"):split.start("org")].strip() in ("at", "@")
        head, _, middle = first.rpartition(", ")
        if not at and head and _titled(head) and not _titled(middle) and _an_employers(middle) and not _an_employers(second) and not _titled(second):
            out += [head, Employed(middle), second]  # "HR Assistant, Bellhaven Clinics, Springfield"
            continue
        if _titled(first) and (not _titled(second) or (at and not TITLE_WORD.search(second))):
            out += [first, Employed(second)]
        elif _titled(first) and not _sure_title(first) and _sure_title(second) and not TITLE_WORD.search(second):
            out += [Employed(first), second]  # "Thomas Cook, Travel Agent"
        elif _titled(first) and not _sure_title(second):
            out += [first, Employed(second)]  # "Sales Associate, Thomas Cook"
        else:
            out.append(part)
    return out


def _a_team(part: str) -> bool:
    """Whether a field is a department, a unit or a shift, with a note after it or not: "Telemetry (32 beds)"."""
    return bool(TEAM.fullmatch(re.sub(r"\s*\([^()]*\)$", "", part)))


def _whole_line(text: str, others: tuple[str, ...]) -> str:
    """A title's own line as the title, all of it but the `others` on it that are kept elsewhere, such as its place: "Staff Nurse
    - Intensive Care" under its employer's line is one title. A dash stays as it's written, and a bar or a gap is a comma,
    since a bar ends the title in a #### line."""
    said = ""
    at = 0
    for part in _fields(text):
        start = text.find(part, at)
        between = text[at:start] if start >= 0 else ""
        at = max(at, start + len(part))
        if part.casefold() in others:
            continue
        said += ("" if not said else between if re.fullmatch(r"\s+[–—-]\s+", between) else ", ") + part
    return said


class Titled(str):
    """A field that's a title by where it stands, though it could be read as something else: "Charge Nurse, Telemetry" has a
    place's shape."""


class Employed(str):
    """A field that's an employer's name by where it stands, though its last word could be a title's."""


def _titled(part: str) -> bool:
    """Whether a field reads as a job title."""
    return not GUARD.search(part) and bool(TITLE_WORD.search(part) or LAST_TITLE_WORD.search(part))


def _sure_title(part: str) -> bool:
    """Whether a field is a title that couldn't as well be an employer's name. "Line Cook" is one. "Thomas Cook", "Anderson
    Baker" and "Coach" are titles only where nothing else on their lines is."""
    if not _titled(part):
        return False
    if TITLE_WORD.search(part):
        return True
    last = LAST_TITLE_WORD.search(part)
    leads = re.split(r"[\s/]+", part[:last.start()].lower().replace("’", "'").strip()) if last else []
    return all(word in TITLE_LEADS for word in leads if word) and part.strip().lower() != "coach"


def _kind(part: str) -> str:
    if isinstance(part, Employed):
        return "org"
    if isinstance(part, Titled):
        return "title"
    if TWO_PLACES.match(part):
        return "place"
    if PLACE.match(part) and (_real_place(part) or not (_titled(part.rsplit(",", 1)[-1]) or _sure_title(part.split(",")[0]))):
        return "place"  # And not "Crew Lead, Forklift Driver" or "Staff Nurse, Intensive Care", which have a place's shape.
    return "title" if _titled(part) else "org"


def reads_as_a_job(rows: list[str]) -> bool:
    """Whether a heading, the first of `rows`, has a title and dates, as a job's does, on its own line or on the ones right
    under it, before any bullet or sentence."""
    under = itertools.takewhile(lambda row: not BULLET_MARK.match(row) and not _sentence(row), (row.strip() for row in rows[1:3]))
    said = [_dates(row) for row in (rows[0].strip(), *under)]
    return any(dates for dates, _ in said) and any(_kind(part) == "title" for _, rest in said for part in _split_title(_fields(rest)))


def _with_employer(parts: list[str], first: bool) -> list[str]:
    """The fields, with one that could be either a title or an employer's name taken for the name when they hold a title
    besides it and no employer: the first such, or the last where one of them is plainly a title."""
    kinds = [_kind(p) for p in parts]
    if "org" in kinds or kinds.count("title") < 2:
        return parts
    unsure = [at for at, p in enumerate(parts) if kinds[at] == "title" and not TITLE_WORD.search(p)]
    unsure = [at for at in unsure if not _sure_title(parts[at])] or unsure
    if not unsure:
        return parts
    at = unsure[0 if first or len(unsure) == kinds.count("title") else -1]
    return [*parts[:at], Employed(parts[at]), *parts[at + 1:]]


# A street address, which no resume needs: the number and the street, or a PO box, with a flat's number after it or not.
STREET = re.compile(
    r"(?:\d+[A-Za-z]?(?:-\d+)?\s+(?:[\w.'’-]+\s+){1,4}?(?:street|st|avenue|ave|road|rd|boulevard|blvd|drive|dr|lane|ln|court|ct|"
    r"circle|cir|way|place|pl|terrace|ter|trail|trl|parkway|pkwy|highway|hwy|square|sq|loop|row)\b\.?(?:\s+(?:n|s|e|w|ne|nw|se|sw)\b\.?)?"
    r"|p\.?\s?o\.?\s+box\s+\d+)"
    r"(?:,?\s+(?:apt|apartment|unit|suite|ste|floor|fl|lot|#)\.?\s*[\w-]+)?", re.I)


def _street(text: str) -> tuple[str, str] | None:
    """A street address as its street and the place after it, "" where that's on another line, or None if it isn't one."""
    found = STREET.match(text) or re.match(r"\d+\s+[^,]+(?=,.*\d{5}$)", text)  # "120 Broadway, New York, NY 10005"
    if not found or any(word[0].islower() for word in re.findall(r"(?<![\w'’])[^\W\d_]\w*", found[0])):
        return None
    rest = text[found.end():].strip(" ,")
    return (found[0], rest) if (not rest and found.re is STREET) or (PLACE.match(rest) and _real_place(rest)) else None


def _reaches(text: str) -> bool:
    """Whether a piece of a line is a way to reach you, or where you are."""
    return bool(EMAIL.fullmatch(text) or PHONE.fullmatch(text) or LINK.fullmatch(text) or PLACE.match(text) or _street(text))


def _without_labels(pieces: list[str]) -> list[str]:
    """The pieces of a contact line without the word before each that says what it is, "Phone:" or "E:", which can also be a
    piece of its own. One before anything else stays, since it may be no label."""
    out: list[str] = []
    for n, piece in enumerate(pieces):
        label = CONTACT_LABEL.match(piece)
        rest = piece[label.end():] if label else ""
        after = rest or (pieces[n + 1] if n + 1 < len(pieces) else "")
        out.append(rest if label and _reaches(after) else piece)
    return [piece for piece in out if piece]


def _contact_pieces(text: str) -> list[str] | None:
    """The contact details in a header line, or None if it isn't a contact line."""
    pieces = [p.strip(" ,;") for p in re.split(r"\s*(?:\||\t+| {3,})\s*|\s+[•·●◦–—-]\s+|\s*[•·●]\s*", text)]
    pieces = _without_labels([p for p in pieces if p])
    for piece in list(pieces):
        # "City, ST 55555 name@example.com" with no separator at all
        inner = _without_labels([p for p in re.split(r"(?<![\d)])\s+(?=\S+@|\+?\(?\d{3}\)?[\s.-]\d)", piece) if p])
        if len(inner) > 1:
            at = pieces.index(piece)
            pieces[at:at + 1] = inner
    return pieces if any(map(_reaches, pieces)) else None


def _skill(text: str) -> str:
    label = re.match(r"^([^:]{2,40}):\s+(.+)$", text)
    if label and len(label[1].split()) <= 5 and not label[1].startswith("**"):
        return f"- **{label[1].strip()}:** {label[2].strip()}"
    return f"- {text}"


# What makes a job your own, on its title or in brackets after it: "Self-Employed Electrician", "Electrician (freelance)". Of these only
# "independent" is in other titles and names, such as "Independent Living Aide" and "Independent Bank".
OWN_WORK = re.compile(r"\bself[ -]?employed\b|\bfreelance\b|\bindependent\b(?!\s+(?:duty|living|study))", re.I)
# A year, a season or a month cut short at a line's end, which DATES doesn't read as a job's: "Summer 2012", "06/13 - 02/18".
LOOSE_DATE = re.compile(r"(?:\b(?:19|20)\d{2}|\d{1,2}/\d{2}|\b\d{4}\s*[–—-]\s*\d{2}|"
                        r"(?:[–—-]|\bto)\s*(?:present|current|now|today|ongoing|date))\W*$", re.I)


# What a line says of the job over it, by a label of its own: "Supervisor: Dana Lee".
OF_THE_JOB = re.compile(r"\s*(?:(?:immediate|direct)\s+)?(?:supervisors?|managers?|report(?:s|ed|ing)\s+to|references?|contact|reason\s+for\s+leaving|"
                        r"salary|pay|duties|responsibilities|"
                        r"hours?(?:\s+(?:per|a)\s+week)?)\s*:\s*\S", re.I)


class _Experience:
    """Employers and roles read from an Experience section, line by line."""

    def __init__(self, notes: list[str]):
        self.employers: list[Employer] = []
        self.pending: list[str] = []  # lines that aren't bullets and have no dates, since the last role or bullet
        self.notes = notes
        self.dates_first = False  # Whether the jobs open with dates on a line of their own.
        self.found: set[str] = set()  # Where the jobs so far name their employers: on the "line" with the dates, "under" it or "over" it.
        self.beside: list[str] = []  # Lines that name another employer over the job being read, kept with it.
        self.title_first: bool | None = None  # Whether the last job sure of both names its title before its employer.
        self.doubts: list[tuple[str, str]] = []  # A name read as part of a job, and the note for it unless it turns out an employer's.

    @property
    def role(self) -> Role | None:
        return self.employers[-1].roles[-1] if self.employers and self.employers[-1].roles else None

    def _employer(self, name: str, dates: str = "") -> Employer:
        if self.employers and self.employers[-1].name.lower() == name.lower():
            if dates and not self.employers[-1].dates:
                self.employers[-1].dates = dates
            return self.employers[-1]
        self.employers.append(Employer(name, dates))
        return self.employers[-1]

    def _add_role(self, title: str, place: str, dates: str, source: str) -> None:
        if not self.employers:
            self.employers.append(Employer(""))
            self.notes.append(f"No employer was found for '{title}', so its ### line has none. Fill it in. ({source})")
        self.employers[-1].roles.append(Role(title, place, dates))

    def _guess(self, first: str, second: str, placed: str = "") -> tuple[str, str]:
        """Which of two names, neither a title this knows, is the employer, then the title: by an employer's words in one, by the place
        after it, `placed`, by how the jobs before were written, and otherwise the first."""
        words = _an_employers(first), _an_employers(second)
        if words[0] != words[1]:
            self.title_first = words[1]
            return (first, second) if words[0] else (second, first)
        if placed in (first, second):
            return (first, second) if placed == first else (second, first)
        return (second, first) if self.title_first else (first, second)

    def _guessed(self, employer: str, title: str, source: str) -> None:
        self.notes.append(f"Guessed {str(employer)!r} is the employer and {str(title)!r} the title. Swap them if not. ({source})")

    def _below_is_ours(self) -> bool:
        """Whether the next line belongs with the dates on this one: it has none, and what's under it is what was done there, its town, or
        the next job, set apart from it."""
        below, under = (self.lines[at] if at < len(self.lines) else None for at in (self.at + 1, self.at + 2))
        if not below or below.bullet or DATES.search(below.text):
            return False
        return (not under or under.bullet or _describes(under.text) or (under.gap and not below.gap)
                or not DATES.search(under.text) and all(_kind(part) == "place" for part in _fields(under.text)))

    def _name_below(self) -> list[str]:
        """The next line's fields where it's a name that belongs with the dates on this one, and no title anybody would know."""
        if not self._below_is_ours():
            return []
        text = self.lines[self.at + 1].text
        if self.lines[self.at + 1].label or len(" ".join(text.split())) > 70 or _describes(text) or _says_what(text) or OF_THE_JOB.match(text):
            return []
        fields = _fields(text)
        names = [part for part in fields if _kind(part) != "place"]
        return fields if names and not any(map(_sure_title, names)) and not _a_team(names[0]) else []

    def _title_under(self, pending: list[str]) -> bool:
        """Take the first of `pending` as the title of the employer above it, which has its dates on its own line and no title
        yet, and the rest as what was done there."""
        above = self.employers[-1] if self.employers else None
        kinds = {_kind(part) for part in _fields(pending[0]) if not _a_team(part)} if pending else set()
        if not above or not above.dates or above.roles or "title" not in kinds or "org" in kinds:
            return False
        self._undated(pending[:1])
        above.roles[-1].body += pending[1:]
        return True

    def _keep(self, lines: list[str], named: str = "") -> None:
        """Put lines in the job above that don't read as a job. What comes before its bullets is its own paragraph, but a line after
        them, or one that has a job's name or date, may be another job, so the first of those is named, or the one `named`."""
        role = self.role
        assert role
        after = any(text.startswith("- ") for text in role.body)

        def a_job(text: str, first: bool) -> bool:
            named = _a_name(text) and (_titled(text) or _placed(text))
            return named and bool(LOOSE_DATE.search(text) or not first)

        at = lines.index(named) if named else 0 if after else next((n for n, text in enumerate(lines) if a_job(text, first=not (n or role.body))), None)
        if at is not None and lines:
            more = len(lines) - at - 1
            self.notes.append(f"Kept {lines[at]!r}{'' if not more else ' and the line under it' if more == 1 else f' and the {more} lines under it'} "
                              f"{f'under {role.title!r}' if role.title else 'as written'}{', after its bullets' if after and role.title else ''}. "
                              "If it's another job, add it under Work history.")
        role.body += lines

    def _flush_pending(self) -> None:
        """Lines that came between a role's bullets and the next role: the role's own paragraphs."""
        if self._title_under(self.pending):
            self.pending = []
        if self.pending and self.role:
            self._keep(self.pending)
        elif self.pending:
            for text in self.pending:
                self.notes.append(f"Kept as written, since it didn't read as an employer or a role: {text!r}")
            self._employer("").roles.append(Role("", body=list(self.pending)))
        self.pending = []

    def read(self, bodies: list[list[Line]]) -> list[str]:
        """The Markdown under ## Experience, from the lines under each heading that jobs came under."""
        for lines in bodies:
            self.lines, self.at = lines, 0
            while self.at < len(lines):
                self.line(lines[self.at])
                self.at += 1
            self._flush_pending()
            if self.employers:
                self.employers[-1].headed = False  # The next heading's first job isn't at this one's last employer.
        names = {employer.name for employer in self.employers}
        self.notes += [note for other, note in self.doubts if names.isdisjoint(_fields(other))]
        out = self.finish()
        self._name_left_out([line.text for lines in bodies for line in lines if not line.bullet], out)
        return out

    def _name_left_out(self, texts: list[str], out: list[str]) -> None:
        """A note on each part of a job's line that's neither in the jobs nor in a note, so nothing goes with nothing said."""
        def words(text: str) -> str:
            return " ".join(["", *re.findall(r"[^\W_]+", text.casefold()), ""])
        kept = set(out)
        texts = [text for text in texts if text not in kept]
        rows = [*out, *self.notes] if texts else []
        said = words("\n".join(rows))
        fields = {words(part) for row in rows for part in re.split(r"[|,]", row)}  # Most parts are one of these, found at once.
        for text in texts:
            lost = [part for field in _fields(_dates(text)[1]) for part in re.split(r",\s|\s(?:at|@)\s", field)
                    if words(part).strip() and words(part) not in fields and words(part) not in said]
            if lost:
                self.notes.append(f"Left {' and '.join(map(repr, dict.fromkeys(lost)))} out of the jobs. Add it where it belongs. ({text})")

    def _employer_next(self, take: bool = True) -> list[str] | None:
        """The next line's fields if it names an employer: "Title, dates" then "Employer | City" is a common order. The line
        is read as that, unless not to `take` it."""
        if self.at + 1 >= len(self.lines):
            return None
        nxt = self.lines[self.at + 1]
        if nxt.bullet or DATES.search(nxt.text) or len(" ".join(nxt.text.split())) > 70 or _says_what(nxt.text):
            return None
        parts = _fields(nxt.text)
        if not any(_kind(p) == "org" for p in parts):
            unsure = next((at for at, p in enumerate(parts) if _kind(p) == "title" and not _sure_title(p)), None)
            if unsure is None:
                return None
            parts[unsure] = Employed(parts[unsure])  # "Sales Associate, dates" over "Thomas Cook | Toledo, OH"
        self.at += take
        return parts

    def _placed_next(self) -> bool:
        """Whether the next line is a name and its place, as an employer's is, and not a heading over part of a job."""
        return self.at + 1 < len(self.lines) and _placed(self.lines[self.at + 1].text)

    def _employer_under(self) -> bool:
        """Whether the next line is an employer and its place, with what was done there right under it: the job of the
        title above, whose dates came between them."""
        below, under = (self.lines[at] if at < len(self.lines) else None for at in (self.at + 1, self.at + 2))
        return bool(below and not below.bullet and _placed(below.text) and under and (under.bullet or _describes(under.text)))

    def _told(self) -> int:
        """How many of the lines waiting say what was done in the job above, up to the last that does."""
        return max((n for n, text in enumerate(self.pending, 1) if _describes(text)), default=0)

    def _over_the_next_job(self) -> bool:
        """Whether the next line is the next job's own, over its title and dates, as the ones before it were."""
        below = self.lines[self.at + 1:self.at + 4]
        return ("under" not in self.found and len(below) > 1 and not below[0].bullet and not below[1].bullet
                and _over_a_job(below[0].text, [line.text for line in below[1:]]))

    def _ends_the_job_above(self, rest: str) -> None:
        """Keep a line after a job's bullets in that job, as "Technologies: Python" or "Employee of the Month", where it's set apart from
        the next job or that one's employer is on a line of its own under it. An employer's line has a blank line before it, if either
        side has one, and none after it."""
        told = self._told()
        waiting = self.pending[told:]
        at = self.at - len(waiting)
        if (not self.role or not any(text.startswith("- ") for text in self.role.body) or not waiting
                or [line.text for line in self.lines[at:self.at]] != waiting):
            return
        first, under = ([_kind(part) for part in _fields(text)] for text in (waiting[0], " | ".join([*waiting[1:], rest])))
        if "title" in first or not {"title", "org"}.intersection(under):
            return  # It's what the next job has for a name.
        spaced = self.at + 1 < len(self.lines) and self.lines[self.at + 1].gap  # Every line is set apart, so none is by that.
        before, after = (self.lines[n].gap and not spaced for n in (at, at + 1))
        placed = len(waiting) > 1 and first == ["org"] and _placed(waiting[1])
        if (after and not before) or (placed and not (before and not after)):
            kept = self.pending[:told + 1]
            self.pending = self.pending[told + 1:]
            self._keep(kept, named=waiting[0])

    def _under_a_heading(self, rest: str) -> list[str]:
        """Name the first line over a job where another line of the job names an employer too: "Field Placement" over "Fabrikam Clinic"
        and "Fabrikam Health" over its "Quillmesh Clinic" are written the same way. The first stays the employer. With no title in
        the job, or in the one above, the line is that title, in words this doesn't know for one. This job's title, if so."""
        told = self._told()
        first, *others = self.pending[told:] or [""]
        fields = _fields(first)
        if len(fields) != 1 or _kind(first) != "org" or COMPANY_ENDINGS.match(first.split()[-1]) or len(first.split()) > 5 or re.search(r"\d", first):
            return []

        def names(parts: list[str]) -> list[str]:
            return [part for part in parts if _kind(part) == "org" and not _a_team(part)]

        line = _role_fields(rest, alone=True)
        titled = any(_kind(part) == "title" for part in [*line, *(part for text in others for part in _fields(text))])
        here, over = names(line), [text for text in others if names(_fields(text))]
        below = self._employer_next(take=False) if titled and not here and not over and not self._over_the_next_job() else None
        if over:
            other, sure = over[-1], _placed(over[-1])
        elif here and (titled or self._roles_next()):
            other = here[0]
            sure = ("line" in self.found or not titled or any(_kind(part) == "place" for part in line)
                    or bool(re.search(rf"\s(?:at|@)\s+{re.escape(other)}", rest)))
        elif below and names(below):
            other = self.lines[self.at + 1].text
            sure = "under" in self.found or _placed(other)
        else:
            return []
        if here and not over and "over and line" in self.found:
            return []  # What follows a title here is its team.
        above = self.employers[-1] if self.employers else None
        if sure and above and above.name and above.dates and not above.roles and not told:
            self.notes.append(f"Guessed {first!r} is your title at {above.name!r}. If it isn't, change it.")
            self._undated([first], said=True)
            self.pending = others
            return []
        if sure and not titled and not self._roles_next():
            self.notes.append(f"Guessed {first!r} is the title at {other!r}. If it isn't, change it.")
            self.pending = [*self.pending[:told], *others]
            return [Titled(first)]
        if titled or not over:  # With no title, the second name is taken for it, and that says so.
            self.doubts.append((other, f"Read {first!r} as the employer, and {other!r} as part of the job under it. If {first!r} is a heading, the "
                                       "job is under the wrong one."))
        if over and titled:  # Kept with the job, since only the first can be its employer.
            self.beside = [text for text in over if not any(_kind(part) == "title" for part in _fields(text))]
            self.pending = [text for text in self.pending if text not in self.beside]
        return []

    def _roles_next(self) -> bool:
        """Whether the next line is a title with no employer on it, as one under an employer's own line is."""
        nxt = self.lines[self.at + 1] if self.at + 1 < len(self.lines) else None
        if not nxt or nxt.bullet or len(" ".join(nxt.text.split())) > 70 or _says_what(nxt.text):
            return False
        kinds = [_kind(p) for p in _split_title(_fields(_dates(nxt.text)[1]))]
        return "title" in kinds and "org" not in kinds

    def line(self, line: Line) -> None:
        if line.label and self.role:
            self._flush_pending()
            self.role.body.append(line.text)
            return
        if line.bullet:
            if self.pending:
                self._undated(self.pending)
                self.pending = []
            if self.role:
                self.role.body.append(f"- {line.text}")
            else:
                if self.employers and self.employers[-1].name:
                    self.notes.append(f"Read {self.employers[-1].name!r} as an employer, with no title under it. Check whether "
                                      "it's an employer or a title.")
                else:
                    self.notes.append(f"A bullet came before any role, so it was kept as written: {line.text[:60]!r}")
                self._employer("").roles.append(Role("", body=[f"- {line.text}"]))
            return
        dates, rest = _dates(line.text)
        if not dates:
            if OPEN_DATES.search(line.text):
                self.notes.append(f"{line.text!r} has dates that stop short, so if it's a job, it wasn't read as one.")
            if self.role and not (self.role.place or self.role.body or self.pending) and PLACE.match(line.text) and _real_place(line.text):
                self.role.place = line.text  # The town, on a line of its own under the job.
                return
            if self.role and self.role.title and not self.pending and OF_THE_JOB.match(line.text):
                self.role.body.append(line.text)  # Whatever title is in it, it's no next job's.
                return
            self.pending.append(line.text)  # The next line settles what it is: an employer, a title or a paragraph.
            return
        above, alone = self.role, not _fields(rest)
        self.dates_first = self.dates_first or alone and not self.pending and not self.employers
        self._ends_the_job_above(rest)
        title = self._under_a_heading(rest)
        if title or not self._whole_title(dates, rest):
            self._dated(dates, title + _role_fields(rest, alone=len(self.pending) == self._told()), line.text)
        if self.beside and self.role:
            self.role.body += self.beside
        self.beside = []
        if alone and self.dates_first and self.role is not above and self.role and self.role.title:
            self.notes.append(f"Read {line.text!r} as the dates of {self.role.title!r}, the job over it. If your dates are over each job, they're "
                              "the next one's.")

    def _whole_title(self, dates: str, rest: str) -> bool:
        """Take a dated line such as "Staff Nurse, Med-Surg" as one title, where its employer is named on a line of its own:
        what follows the title there is its team, not an employer. Only a department's own name is sure enough for that,
        since "Sales Associate, Big Oak Grocers" is written the same way. False, with nothing taken, for any other line."""
        parts = _split_title(_fields(rest))
        employer = self.employers[-1] if self.employers else None
        places = [p for p in parts if _kind(p) == "place"]
        title, *team = [p for p in parts if p not in places] or [""]
        if self.pending or not team or _kind(title) != "title" or any(_kind(p) != "org" for p in team):
            return False
        if any(COMPANY_ENDINGS.match(p.split()[-1]) for p in team) or re.search(rf"\s(?:at|@)\s+{re.escape(team[0])}", rest):
            return False  # "Engineer at Acme" and "Engineer, Acme Inc." name an employer.
        whole = ", ".join([title, *team])
        first, *others = whole.split(", ")
        a_team = _kind(first) == "title" and all(TEAM.fullmatch(p) or _sure_title(p) for p in others)
        if employer and employer.headed:
            if not a_team or any(p != employer.place for p in places):
                return False
            self.notes.append(f"Read {whole!r} as one title at {employer.name!r}. If {team[-1]!r} is another employer, this "
                              "job is under the wrong one.")
            self._add_role(whole, places[0] if places else "", dates, rest)
            return True
        # "Software Engineer, Payments" over "Contoso | Tacoma, WA": the employer is on the line below, unless that one is
        # over the next job's title and dates.
        below, under = (self.lines[at] if at < len(self.lines) else None for at in (self.at + 1, self.at + 2))
        ours = below and _placed(below.text) and (a_team or not under or under.bullet)
        named = self._employer_next() if ours and not places else None
        if not named:
            return False
        name = next(p for p in named if _kind(p) == "org")
        self.notes.append(f"Read {whole!r} as one title at {name!r}. If {team[-1]!r} is the employer, this job is under the wrong one.")
        self._employer(name)
        self._add_role(whole, named[-1], dates, rest)
        return True

    def _own_work(self, parts: list[str], before: list[str]) -> str:
        """The employer a title makes by a word such as "Freelance", where nothing else on its lines names one."""
        for part in [*parts, *before]:
            word = OWN_WORK.search(part)
            if not word or word[0].casefold() == part.casefold() or _kind(part) == "place" or (_kind(part) == "org" and word[0].casefold() == "independent"):
                continue
            if any(_kind(p) == "org" for p in [*parts, *before] if p is not part):
                return ""
            for fields in (parts, before):
                fields[:] = [Titled(part) if p is part else p for p in fields]
            return word[0][:1].upper() + word[0][1:]
        return ""

    def _dated(self, dates: str, parts: list[str], source: str) -> None:
        told = self._told()
        pending, self.pending = self.pending, []
        named = {_kind(part) for part in [*parts, *(p for text in pending[told:] for p in _fields(text))]} & {"title", "org"}
        if told and (self.role or named):  # Or the first job's dates came after what was done there, and its name is above that.
            # What was done in the job above: a paragraph, or bullets whose marks aren't in the file's text.
            self.pending, pending = pending[:told], pending[told:]
            if self.role and self.role.title:
                self.notes.append(f"Kept as written under {self.role.title!r}, since it reads as a sentence: {next(filter(_describes, self.pending))!r}")
            self._flush_pending()
        if "title" not in map(_kind, parts) and "org" in map(_kind, parts) and self._title_under(pending):
            pending = []
        before = _split_title([p for text in pending for p in _fields(text)])
        under: list[str] = []
        if any(_kind(p) == "title" for p in parts) and not any(_kind(p) == "org" for p in before):
            at = next((at for at, p in enumerate(before) if _kind(p) == "title" and not _sure_title(p)), None)
            if at is not None:
                before[at] = Employed(before[at])  # "Thomas Cook | Toledo, OH" over "Travel Agent, dates"
        if not any(_kind(p) == "org" for p in parts + before):
            both = _with_employer(before + parts, first=bool(before))
            before, parts = both[:len(before)], both[len(before):]
        at = next((at for at, p in enumerate(before) if _kind(p) == "place" and not _real_place(p) and "," in p), None)
        if at is not None and not any(_kind(p) == "org" for p in parts + before) and any(_kind(p) == "title" for p in parts + before[at + 1:]):
            name, _, town = before[at].rpartition(", ")  # "HANLEY HARDWARE, Pell Grove" over "Stock Clerk", with no state to say it's a town.
            before[at:at + 1] = [Employed(name), town]
            self.notes.append(f"Guessed {name!r} is the employer, and {town!r} where it is. If not, change it.")
        own = self._own_work(parts, before)
        if not own and not pending and [_kind(p) for p in parts if _kind(p) != "place"] == ["title"] and self._roles_next():
            at = next(at for at, p in enumerate(parts) if _kind(p) == "title")
            if not _sure_title(parts[at]):
                parts[at] = Employed(parts[at])  # "Coach, dates" over "Store Manager"
                self.notes.append(f"Guessed {parts[at]!r} is an employer, and the title is on the line below. ({source})")
        if ((not pending or self._employer_under()) and not any(_kind(p) == "org" for p in parts + before)
                and any(_kind(p) == "title" for p in parts + before)):
            # An employer with dates of its own is over the titles whose dates fall within them, so a line under one of those is
            # a part of that job. A title that isn't known for one reads as such an employer, and the jobs around it aren't its.
            over = self.employers[-1] if self.employers else None
            if over and over.headed and over.dates and _within(dates, over.dates) and not self._placed_next():
                if self._employer_next(take=False):
                    title = next(p for p in parts + before if _kind(p) == "title")
                    self.notes.append(f"Read {self.lines[self.at + 1].text!r} as part of {title!r} at {over.name!r}. If it's another "
                                      "employer, this job is under the wrong one.")
            else:
                under = (self._employer_next() or []) if not own or self._placed_next() or "under" in self.found else []
                parts += under
        if own and not any(_kind(p) == "org" for p in parts + before):
            above = self.employers[-1] if self.employers else None
            if above and above.headed:
                self.notes.append(f"Read {source!r} as work of your own, not at {above.name!r}. If it was there, move it under that employer.")
            elif below := self._employer_next(take=False):
                self.notes.append(f"Read {source!r} as work of your own. If {below[0]!r} is the employer, this job is under the wrong one.")
            parts = [*parts, Employed(own)]
        place = next((p for p in parts + before if _kind(p) == "place"), "")
        here = [p for p in parts if p != place]
        earlier = [p for p in before if p != place]
        titles = [p for p in here + earlier if _kind(p) == "title"]
        orgs = [p for p in earlier + here if _kind(p) == "org"]
        if titles and orgs:
            above = self.employers[-1] if self.employers else None
            employer = self._employer(orgs[0])
            employer.own = bool(own) and orgs[0] == own
            self.found.add(("over and line" if any(p in here for p in orgs[1:]) else "over") if orgs[0] in earlier else "under" if orgs[0] in under else "line")
            said = re.search(rf"\s(?:at|@)\s+{re.escape(orgs[0])}", source)  # "Barista at Northside Coffee"
            tail = titles[0].rpartition(", ")[2] if ", " in titles[0] and not isinstance(titles[0], Titled) else ""
            if _titled(orgs[0]) and not said or not (said or own) and (_unsure_of(orgs[0], titles[0])
                                                                       or tail and _kind(tail) == "org" and not _a_team(tail) and orgs[0] in source):
                self._guessed(orgs[0], titles[0], source)
            elif above and above is not employer and not own and above.headed and orgs[0] in here and place in ("", above.place) and not said:
                self.notes.append(f"Read {orgs[0]!r} as the employer of {titles[0]!r}. If it's a team at {above.name!r}, this job is "
                                  "under the wrong one.")
            first = titles[0].rsplit(", ", 1)[-1]
            if said and isinstance(titles[0], Titled) and not _a_team(first):  # "Department Lead, Produce at Contoso"
                self.notes.append(f"Read {str(titles[0])!r} as the title at {orgs[0]!r}. If the employer's name starts with {first!r}, change both. "
                                  f"({source})")
            if _sure_title(titles[0]) and not _titled(orgs[0]) and not own:
                read = [*before, *parts]
                self.title_first = read.index(titles[0]) < read.index(orgs[0])
            employer.headed = employer.headed or orgs[0] in earlier
            if place and place not in parts:
                employer.place = place  # It came on the employer's own line.
            title = titles[0]
            if orgs[0] in earlier and title in here:
                # "Postdoctoral Researcher, Robot Perception Lab, dates" under the employer's own line: what follows the
                # title on its line, up to the dates, is the title's lab or team, kept with it as #567 keeps it whole.
                after = here[here.index(title) + 1:]
                team = list(itertools.takewhile(lambda p: _kind(p) == "org" and p not in orgs[:1], after))
                if team and len(team) == len(after):
                    title = ", ".join([title, *team])
            self._add_role(title, place, dates, source)
            extra = [p for p in here + earlier if p not in (titles[0], orgs[0], place) and p not in title.split(", ")]
            if extra:
                self.notes.append(f"Read {titles[0]!r} at {orgs[0]!r}; also on those lines and left out: "
                                  f"{', '.join(map(repr, extra))}. ({source})")
        elif titles:
            if self.employers and self.employers[-1].own:
                self.notes.append(f"Read {titles[0]!r} as at {self.employers[-1].name!r}, the job over it. If it's at another employer, this job is "
                                  "under the wrong one.")
            self._add_role(titles[0], place, dates, source)
            if len(titles) > 1:
                self.notes.append(f"Took {titles[0]!r} as the title and left out {', '.join(map(repr, titles[1:]))}. ({source})")
        elif len(orgs) >= 2:
            # Two names, neither an obvious title: "Employer" on one line and "Title, dates" on the next is the common
            # order, so the earlier one is taken as the employer where nothing says which is. A place on the line with the dates can be
            # the title's as well, and with a title on the line below, the second is a part of the first.
            placed = next(filter(None, (_name_at_a_place(_fields(text)) for text in pending)), "")
            name, title = (orgs[0], orgs[1]) if self._roles_next() and self._below_is_ours() else self._guess(orgs[0], orgs[1], placed)
            employer = self._employer(name)
            employer.headed = name in earlier
            if place and place not in parts:
                employer.place = place
            self._add_role(title, place, dates, source)
            self._guessed(name, title, source)
        elif orgs and (below := self._name_below()) and self._titled_here(orgs[0], place, dates, below, source):
            pass
        elif orgs:
            # An employer with its overall dates. Its roles come on the lines after.
            employer = self._employer(orgs[0], dates)
            employer.place, employer.headed = place, True
        else:
            self.notes.append(f"Found dates but no title or employer, so the line was kept as written: {source!r}")
            if self.role:
                self.role.body.append(source)
            else:  # Before any role, it stands on its own, as a bullet there does, rather than being lost.
                self._employer("").roles.append(Role("", body=[source]))

    def _titled_here(self, name: str, place: str, dates: str, below: list[str], source: str) -> bool:
        """Take a dated line's one name as the title and the line under it as its employer, where that's the better guess: "Phlebotomist, dates"
        over "Quill Partners, Erie, PA". False, with nothing taken, where the name here is the employer."""
        other = next(part for part in below if _kind(part) != "place")
        if _titled(other):  # Only its words could be an employer's, "Thomas Cook", so only the jobs before can say it is.
            if not self.title_first or _an_employers(name):
                return False
            employer = other
        else:
            employer, _title = self._guess(name, other, _name_at_a_place(below))
        if employer != other:
            return False
        self.at += 1
        self._employer(other)
        self.found.add("under")
        self._add_role(name, next((part for part in below if _kind(part) == "place"), place), dates, source)
        self._guessed(other, name, source)
        if extra := [part for part in below if part != other and _kind(part) != "place"]:
            self.notes.append(f"Read {name!r} at {other!r}; also on those lines and left out: {', '.join(map(repr, extra))}. ({source})")
        return True

    def _undated(self, pending: list[str], said: bool = False) -> None:
        """Lines with no dates right before a bullet: a role whose dates are its employer's, or a role's paragraph."""
        parts = [p for text in pending for p in _fields(text)]
        place = next((p for p in parts if _kind(p) == "place"), "")
        titles = [p for p in parts if _kind(p) == "title"]
        titles = [p for p in titles if _sure_title(p)] or titles
        employer = self.employers[-1] if self.employers else None
        named = titles or [p for p in parts if p != place]
        if employer and not employer.roles and named:
            at = next(at for at, text in enumerate(pending) if named[0] in _fields(text))
            kept = [text for n, text in enumerate(pending) if n != at and _fields(text) != [place]]  # What was done there.
            employer.roles.append(Role(_whole_line(pending[at], (place.casefold(), employer.name.casefold())) or named[0], place, body=kept))
            if not said and employer.name and (not _titled(named[0]) or _unsure_of(employer.name, named[0])):
                self._guessed(employer.name, named[0], pending[at])
            return
        if self.role:
            self._keep(pending)
        else:
            for text in pending:
                self.notes.append(f"Kept as written, since it didn't read as an employer or a role: {text!r}")
            self._employer("").roles.append(Role("", body=list(pending)))

    def finish(self) -> list[str]:
        out: list[str] = []
        for employer in self.employers:
            if not employer.name and all(not r.title for r in employer.roles):
                for role in employer.roles:
                    out += role.body
                continue
            out.append(f"### {employer.name}" + (f" | {employer.dates}" if employer.dates else ""))
            place = employer.place
            if place and not any(role.title for role in employer.roles):
                # A place goes on each role's #### line, so with no role under the employer it would be lost.
                self.notes.append(f"No role was found under {employer.name!r}, so its place, {place!r}, is on no #### line. "
                                  "Add a #### line for each role there.")
            for role in employer.roles:
                if role.title:
                    place = role.place or place
                    if not role.dates and not employer.dates:
                        self.notes.append(f"No dates were found for {role.title!r} at {employer.name!r}. Add them to its #### line.")
                    out.append(_role_line(role.title, place, role.dates))
                out += role.body
        return out


def _role_line(title: str, place: str, dates: str) -> str:
    """A `#### Title | Place | dates` line. The bar after the title stays even with no place, since the documents
    builder reads the place from the second field and the dates from the third."""
    head = f"#### {title} |" + (f" {place}" if place else "")
    return f"{head} | {dates}" if dates else head


def _with_plain_dates(lines: list[Line]) -> list[Line]:
    """The lines with a form's dates written as any others are: "From: June 2022 To: Present" on one line or on two."""
    out: list[Line] = []
    a_form = False
    for line in lines:
        both = replace(line, text=f"{out[-1].text} {line.text}", gap=out[-1].gap) if out and LABELLED_START.fullmatch(out[-1].text) else line
        found = LABELLED_DATES.search(both.text)
        if found:
            if both is not line:
                out.pop()
            a_form = True
            line = replace(both, text=f"{both.text[:found.start()]}{found['start']} – {found['end']}{both.text[found.end():]}", rows=())
        elif (dated := DATES.search(line.text)) and (label := DATES_LABEL.search(line.text, 0, dated.end())) and label.end() == dated.start():
            line = replace(line, text=line.text[:label.start()] + line.text[label.end():])
        out.append(line)
    # Such a form names the rest the same way, "Employer: Contoso", and a job is read by what it's called.
    return [line if line.bullet else replace(line, text=FORM_LABEL.sub("", line.text, count=1)) for line in out] if a_form else out


def convert(lines: list[Line], name: str = "") -> Draft:
    """Pyrite's Markdown form of a resume, read from its lines. `name` is [candidate] name, used to find the name line."""
    lines = _with_plain_dates(lines)
    notes: list[str] = []
    header: list[Line] = []
    sections: list[tuple[str, list[Line]]] = []
    parts, headings = _parts_of_jobs(lines), _own_words(lines)
    for at, line in enumerate(lines):
        within = sections[-1][0] if sections else ""
        own = headings.get(at) or _own_heading(lines, at, within) if sections or header else None
        title = own or _section(line.text, line.heading, within == "Experience")
        if title and within == "Experience" and _over_a_volunteers_job(lines, at):
            title = None
            notes.append(f"Read {line.text!r} as an employer, since there's a title with dates under it. If it's a heading, take that "
                         "job out of Work history.")
        if title and within == "Experience" and own is None and any(DATES.search(above.text) for above in sections[-1][1]) and at in parts:
            title = None
            line = replace(line, label=True)
            if line.heading or line.text.isupper():
                notes.append(f"Read {line.text!r} as a part of the job over it, since another job comes after it. If it's a section, the jobs under it "
                             "are its own.")
        if own == "Experience":
            notes.append(f"Read {line.text!r} as your Experience section, since there are {'jobs' if at in headings else 'dates'} under it.")
        elif own == "Education":
            notes.append(f"Read {line.text!r} as your Education section, since there's a school or a degree under it.")
        if not (sections or header) and " ".join(line.text.rstrip(":").lower().split()) in CONTACT:
            continue  # "CONTACT" over your details, which go on the contact line. Under your name, it's a section's heading.
        if title and (sections or header or _known(line.text)):
            sections.append((title, []))
        elif sections:
            sections[-1][1].append(line)
        else:
            header.append(line)

    out: list[str] = []
    named = next((i for i, line in enumerate(header) if name and line.text.lower().startswith(name.lower())),
                 next((i for i, line in enumerate(header) if not _contact_pieces(line.text)), -1))
    contact: list[str] = []
    headline = ""
    extra: list[str] = []
    for i, line in enumerate(header):
        if i == named:
            first, *rest = [p for p in re.split(r"\s*(?:\||\t+| {3,})\s*", line.text) if p] or [""]
            first = first.strip()
            whole = " ".join([first, *rest])
            if rest and (whole.casefold() == " ".join(name.split()).casefold() or all(re.fullmatch(r"[^\W\d_][\w'’.-]*", p) and not TITLE_WORD.search(p)
                                                                                      for p in (first, *rest))):
                first, rest = whole, []  # Large letters can leave a wide gap between the words of a name.
            if name and " ".join(first.split()).casefold() == " ".join(name.split()).casefold():
                first = name  # The name as search.toml spells it, which the assay looks for.
            elif first.isupper():
                first = first.title()
                notes.append(f"The name was in capitals, so it reads {first!r} now. Check its spelling.")
            out.append(f"# {first}")
            for piece in rest:
                pieces = _contact_pieces(piece)
                if pieces:
                    contact += pieces
                elif not headline:
                    headline = piece
                else:
                    extra.append(piece)
            continue
        pieces = _contact_pieces(line.text)
        if contact and contact[-1].endswith("-") and LINK.fullmatch(contact[-1]) and re.fullmatch(r"[a-z0-9/_-]+", line.text):
            contact[-1] += line.text  # An address that ran over to the next line.
        elif pieces:
            contact += pieces
        elif not headline and i > named and _could_be_headline(line):
            headline = line.text
        else:
            extra.append(line.text)
    if named < 0:
        out += [f"# {name}"] if name else []
    if header and named < 0:
        notes.append("No name was found at the top, only contact details. " + (f"Yours in Pyrite, {name!r}, is there now." if name else "Add '# Your Name' as "
                     "the first line."))
    if not header:
        notes.append("Nothing came before the first section heading, so there's no "
                     + ("contact line. Add an '@ ' line under your name." if name else
                        "name or contact line. Add '# Your Name' and an '@ ' line at the top."))
    notes += _date_note(lines)
    if headline:
        out.append(f"= {headline}")
    streets = [street[0] for street in map(_street, contact) if street]
    if streets:
        contact = [p for p in ((_street(p) or ("", p))[1] for p in contact) if p]
        notes.append(f"Left your street address, {streets[0]!r}, off the contact line: a town and state are enough on a resume.")
    if contact:
        places = [p for p in contact if PLACE.match(p)]
        out.append("@ " + SEPARATOR.join(places[:1] + [p for p in contact if p not in places[:1]]))
    else:
        notes.append("No email, phone or link was found near the name, so there's no '@ ' contact line. Add one.")
    if extra:
        out += extra
        notes.append(f"Kept {len(extra)} line(s) from the top as written, under the contact line: "
                     + "; ".join(repr(t[:50]) for t in extra))

    # Jobs under two headings, such as Clinical Experience and Other Experience, are one Experience section.
    jobs = [body for title, body in sections if title == "Experience"]
    for title, body in sections:
        if title == "Experience" and body is not jobs[0]:
            continue
        out += ["", f"## {title}"]
        if title == "Experience":
            out += _Experience(notes).read(jobs)
        elif title == "Skills":
            out += [_skill(line.text) for line in body]
        elif title == "Summary":
            out += [f"- {line.text}" if line.bullet else line.text for line in body]
        else:
            for line in body:
                entry = line.text
                if not line.bullet:
                    dates, remainder = _dates(entry) if _dates_apart(entry) else ("", entry)
                    entry = ", ".join([*_entry_fields(remainder), *([dates] if dates else [])])
                out.append(f"- {entry}")
    for row in out:
        broken = SPACED_OUT.search(row) if row.startswith(("# ", "### ", "#### ")) else None
        if broken:
            notes.append(f"{broken[0]!r} may be one word that the file's text has a space in. If so, take the space out of {row!r}.")
    text = "\n".join(out).strip() + "\n"
    # Your name's line and your headline can have a degree's letters after them, and either can be a job's line only with a date.
    top = [replace(line, text=re.sub(r"^\s*[^|\t]*?(?:\||\t| {3,}|$)", "", line.text) if n == named else line.text, label=n == named or line.text == headline)
           for n, line in enumerate(header)]
    return Draft(text, notes, doctor.master_problems(text, "resume", name), resumelist.listed(text, [("", top), *sections]))


def _could_be_headline(line: Line) -> bool:
    """Whether a line under your name can be your headline: not a bullet, a job's dates, or a section's heading with its
    words after it on the same line, as in "SKILLS Scheduling, inventory"."""
    first, _, rest = line.text.partition(" ")
    return not (line.bullet or DATES.search(line.text) or (first.isupper() and _known(first) and rest and not rest.isupper()))


# A word some PDFs' text has a space in, by the letter left standing alone: "T ernbase", "Shif t".
SPACED_OUT = re.compile(r"(?<!\S)(?:[B-HJ-Z] [a-z]{2,}|[^\W\d_]+ [b-df-hj-np-xz](?= |$))")


# Words a resume may open with that are nobody's name.
NOT_A_NAME = {"curriculum", "vitae", "resume", "résumé", "cv"}


def with_name(text: str, name: str) -> str:
    """The resume with its name line, the first "# " one, changed to `name`."""
    return re.sub(r"(?m)^# .*$", lambda _: f"# {name}", text, count=1)


def likely_same(found: str, name: str) -> bool:
    """Whether two names look like one person's, as "Jordan A. Ellis" and "Jordan Ellis" do, rather than a title or a
    heading read as a name. It only decides which of the two is picked to start with."""
    one, two = ({word.casefold() for word in re.findall(r"[^\W\d_]{2,}", part)} for part in (found, name))
    return bool(one & two) and not one & NOT_A_NAME


def draft(path: Path, name: str = "") -> Draft:
    lines, notes = read(path)
    found = convert(lines, name)
    return replace(found, notes=notes + found.notes)


# The offer to draft fact lines from a resume just imported (#550). Saving the import on Profile keeps the file's name
# and the text read from it here, so the offer outlasts a tab change, a reload or a restart, until you answer it:
# Draft, Write by hand or Not now. It's in data/, not profile/, since it's no source: a run that saw profile/ change
# would stop. The text is your own resume as Pyrite read it, which the import showed you, and stays in the workspace.
OFFER = "data/resume-offer.json"
# Profile's own limit on a file's size, so the text fits the Import facts box it goes into.
OFFER_MAX = 200_000
OFFER_NAME = 120
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def keep_offer(file: str, text: str) -> None:
    """Keep the offer for a resume just saved: its file's name, cut to size, and the text read from it."""
    path = store.ROOT / OFFER
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"file": CONTROL.sub("", file).strip()[-OFFER_NAME:], "text": CONTROL.sub("", text)[:OFFER_MAX], "at": store.now()}
    path.write_text(json.dumps(data, ensure_ascii=False) + "\n", encoding="utf-8")


def offer() -> dict[str, str] | None:
    """The offer that stands, as {"file", "text"}, or None: none made, answered, unreadable, or in the demo."""
    if store.IS_EXAMPLE:
        return None
    try:
        data = json.loads((store.ROOT / OFFER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("file"), str) or not isinstance(data.get("text"), str):
        return None
    if not data["file"].strip() or not data["text"].strip():
        return None
    return {"file": data["file"], "text": data["text"]}


def drop_offer() -> None:
    """The offer is answered, whichever way: it doesn't come back."""
    (store.ROOT / OFFER).unlink(missing_ok=True)
