"""The note to a hiring manager, the follow-up and the thank-you after an interview (#229, #644, #685).

One kind is due at a time, by where the application stands (`due`). Pyrite writes every word of it (`frame`): the greeting,
what the note is about with the role and the day, the ask and your name. It's filled in from the record each time the note
is shown, so it's there as soon as it's due, costs nothing, and a day or a name you correct corrects the note.

A first note can also hold up to two lines of your fact bank. Claude is given the posting and a numbered list of them, and
answers with numbers, so nothing it writes is ever in a note: Pyrite copies the lines it picked, word for word after "I".
A line is on the list (`offered`) only when it stands alone and reads as yours, and the assay passes it. Which were picked
is kept in `outreach-note.json` in the job's folder, and each is held to the list again whenever the note is shown.

What you talked about is yours to add, with your notes from that interview beside the note. Pyrite drafts and you send:
nothing here contacts anyone, or logs a note as sent.
"""
import json
import re
import tempfile
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from . import checks, claude_code, factsdoc, interviews, worksearch
from .claude_code import ClaudeFailed, NoDocument, find_claude
from .inbox import LEGAL_SUFFIX
from .store import ACTIVE, IS_EXAMPLE, REACHED_OUT, ROOT, get_job, load_config, local_day, log_event, possible_replies

DATA, BLOCK, FACTS = "outreach-note.json", "note-lines.txt", "facts.txt"
STARTED, DONE, FAILED = "note_started", "note_done", "note_failed"
STATE_NAMES = {STARTED: "running", DONE: "done", FAILED: "failed"}
USAGE = "note"
MOST_PICKED = 2
MAX_LINE_WORDS = 45
# The statuses a note is offered in. An offer is answered, not nudged.
OPEN = ("applied", "responded", "interviewing")
NOT_DUE = ("No note is due: one is there for an application you've sent and are waiting to hear on, or after an interview, and "
           "not while the next interview, or the day of your next step, is still to come.")
# How long after a round a thank-you is still worth sending.
THANKS_DAYS = 7
INSTRUCTIONS = Path(__file__).parent / "outreach_note.md"
ATTEMPTS = 1
TIME_LIMIT_MINUTES = 10
STALE_MINUTES = TIME_LIMIT_MINUTES + 5


def _now() -> datetime:
    """The clock, in local time as a round's is, in one place a test can set."""
    return datetime.now()


# ---- Which note, if any ----

@dataclass(frozen=True)
class Due:
    """The note an application is due: "reach_out", the first one, "follow_up" or "thank_you", with the round to thank for."""
    kind: str
    round: dict[str, Any] | None


def _sent(conn, job_id: int) -> list[Any]:
    """The notes logged as sent, oldest first."""
    return conn.execute("SELECT id, ts, detail FROM events WHERE job_id = ? AND kind = ? ORDER BY id", (job_id, REACHED_OUT)).fetchall()


def _sent_day(row) -> date:
    """The day a note was sent, which may be before the day it was logged."""
    logged = local_day(row["ts"])
    named = worksearch._outreach(row["detail"], logged)
    return named[0] if named else logged


def _day(row: dict[str, Any]) -> date:
    """The day of a round."""
    return date.fromisoformat(row["at"][:10])


def _thanked(at: str, sent: list[Any]) -> bool:
    """Whether a note was logged since the round at `at`: for a later day, or for its day once its time had come."""
    begins = datetime.fromisoformat(at)
    for row in sent:
        logged = datetime.fromisoformat(row["ts"]).astimezone().replace(tzinfo=None)
        day = _sent_day(row)
        if day > begins.date() or (day == begins.date() and logged >= begins):
            return True
    return False


def due(conn, job, cfg: dict[str, Any]) -> Due | None:
    if not job["applied_at"] or job["status"] not in OPEN:
        return None
    today = _now()
    rounds, sent = interviews.rounds(conn, job["id"]), _sent(conn, job["id"])
    over = [row for row in rounds if interviews._over(row["at"], today)]
    recent = [row for row in over if row["kind"] != "take_home" and _day(row) >= today.date() - timedelta(days=THANKS_DAYS)]
    if recent and not _thanked(recent[-1]["at"], sent):
        return Due("thank_you", recent[-1])
    if len(over) < len(rounds):
        return None  # The next conversation is set, so there's nothing to chase.
    applied, wait = local_day(job["applied_at"]), timedelta(days=cfg["run"]["follow_up_days"])
    step = date.fromisoformat(job["next_action_date"][:10]) if job["next_action_date"] else None
    wrote = [_sent_day(row) for row in sent]
    # Next step's day decides when to follow up, and with none, or one from before the last note, the same wait from the
    # last contact does (#660).
    come = step is not None and max([applied, *wrote]) < step <= today.date()
    if job["status"] == "applied" and not sent and not rounds and today.date() < applied + wait and not (come and job["next_action"] == "Follow up"):
        return Due("reach_out", None)
    contact = [applied, *wrote, *(_day(row) for row in over), *([local_day(job["status_changed_at"])] if job["status"] != "applied" else [])]
    if step is not None and step > today.date() or not come and today.date() < max(contact) + wait:
        return None
    return Due("follow_up", None)


def held_back(conn, job, which: Due) -> str:
    """Why the note that's due waits, or ""."""
    if which.kind != "thank_you" and job["id"] in possible_replies(conn):
        return "There's mail that may be their reply. Log what it says, or dismiss it, first."
    return ""


# ---- The people a note greets ----

HONORIFIC = re.compile(r"^(mr|ms|mrs|miss|mx|dr|prof|professor)\b\.?\s*", re.I)
# Words of a role or a group, never of a name: "the Platform Team", "VP Engineering".
ROLE_WORDS = frozenset({
    "and", "at", "ceo", "cfo", "chief", "coo", "cto", "department", "director", "engineer", "engineering", "engineers",
    "for", "founder", "from", "group", "head", "hiring", "hr", "interviewer", "interviewers", "lead", "leads", "manager",
    "officer", "panel", "people", "president", "principal", "recruiter", "recruiting", "referral", "senior", "staff",
    "talent", "team", "the", "vp", "with"})
PARTICLES = frozenset(checks.NAME_PARTICLES)
WORD = re.compile(r"[^\W\d_](?:[\w'’-]*\w)?")
# Between people, "Dana Okafor and Sam Lee". After a comma, a dash or a bracket comes a title or a place as often.
BETWEEN = re.compile(r"[;/&+\n]|\band\b")
AFTER_NAME = re.compile(r"[,(]|\s[–—-]\s")
MOST_GREETED = 3
SENT_TO = re.compile(r"On \w+ \d{1,2}, to (.*)", re.S)
# Where who a logged note went to ends and what it said begins: "to Dr. Okafor. Thanked them."
TO_ENDS = re.compile(r"(?<!\bdr)(?<!\bmr)(?<!\bms)(?<!\bmx)(?<!\bmrs)(?<!\bprof)\.(?:\s|$)", re.I)


def _called(part: str) -> str:
    """What to call the person one part of a line names, "Dana" or "Dr. Okafor", or "" when it doesn't plainly name one."""
    titled = HONORIFIC.match(part.strip())
    name = HONORIFIC.sub("", part.strip())
    words = WORD.findall(name)
    if (not 1 <= len(words) <= 5 or WORD.sub("", name).strip(" .") or words[0][0].islower() or any(word.lower() in ROLE_WORDS for word in words)
            or any(word[0].islower() and word.lower() not in PARTICLES for word in words) or not titled and len(words[0]) == 1):
        return ""
    return f"{titled.group(1).capitalize()}{'' if titled.group(1).lower() in ('miss', 'professor') else '.'} {words[-1]}" if titled else words[0]


def _names(text: str, company: str = "") -> list[str]:
    """What to call each person a line of free text names, such as who a round was with: "Dana Okafor, Platform" is Dana,
    and "Dana Okafor, Sam Lee and Priya Nair" all three."""
    parts = BETWEEN.split(text)
    ours = _plain(company).casefold()
    found = []
    for part in parts:
        listed = [piece.strip() for piece in AFTER_NAME.split(part)]
        first = len(listed[0].split()) > 1
        # With others named after it, a comma may be between people too: then each is written as the first is.
        found += [piece for i, piece in enumerate(listed) if not i or len(parts) > 1 and (len(piece.split()) > 1) == first]
    return list(dict.fromkeys(name for piece in found if piece.casefold() != ours and (name := _called(piece))))


def _talked(conn, job) -> dict[str, Any] | None:
    """The last round you spoke with someone in, or None."""
    return next((row for row in reversed(interviews.rounds(conn, job["id"])) if row["kind"] != "take_home" and interviews._over(row["at"], _now())), None)


def _to(conn, job, which: Due) -> tuple[list[str], bool]:
    """Whom the note greets: who the interview it's about was with, or who the last note went to once one has gone since, or
    the one person recorded in the role it's for. Nobody when the record doesn't plainly say. And whether that's a guess:
    someone on the job only as who may be its hiring manager, before you've talked with anyone who would know."""
    sent, talked = _sent(conn, job["id"]), _talked(conn, job)
    about, people = which.round or talked, interviews.people(conn, job["id"])
    likely = [person for person in people if person["role"] == "likely_manager"]
    if about and not (which.kind == "follow_up" and _thanked(about["at"], sent)):
        names = _names(about["with_whom"] or "", job["company"])
        roles: tuple[str, ...] = {"hiring_manager": ("hiring_manager",), "recruiter": ("recruiter", "outside_recruiter")}.get(about["kind"], ())
    else:
        to = SENT_TO.match(sent[-1]["detail"] or "") if sent else None
        wrote = TO_ENDS.split(to.group(1))[0] if to else ""
        names = _names(wrote)
        # A guess is nobody you talked with, and someone you know goes before one in a follow-up.
        roles = ("hiring_manager", *(() if which.kind == "reach_out" else ("recruiter", "outside_recruiter")), *(() if talked else ("likely_manager",)))
        if names:
            def called(rows: list[dict[str, Any]]) -> set[str]:
                return {name for person in rows for name in _names(person["name"], job["company"])[:1]}
            known = called([person for person in people if person["role"] != "likely_manager"])
            whole = any(_plain(person["name"]).casefold() in _plain(wrote).casefold() for person in likely)
            guessed = len(names) == 1 and names[0] in called(likely) and (whole or names[0] not in known)
            if not (guessed and any(person["role"] == "hiring_manager" for person in people)):  # You've learned who it is since.
                return names, not talked and guessed
            names = []
    if names:
        return names, False
    for role in roles:
        if role == "likely_manager":
            # The last one picked, and nobody by name when it can't be told what to call them.
            return (_names(likely[-1]["name"], job["company"])[:1], True) if likely else ([], False)
        found = [name for person in people if person["role"] == role for name in _names(person["name"], job["company"])[:1]]
        if found:
            return found if len(found) == 1 else [], False
    return [], False


# ---- Pyrite's own sentences ----

def _plain(text: str) -> str:
    """A name or a title on one line, with nothing hidden in it."""
    return " ".join("".join(" " if unicodedata.category(char) in ("Cc", "Zl", "Zp") else char for char in text
                            if unicodedata.category(char) not in ("Cf", "Co", "Cs", "Cn")).split())


def _role(job, at: bool = True) -> str:
    """ "the Staff Firmware Engineer role at Acme". A posting's title may end in where it is, "(Remote)", or run on. Without
    `at`, the role alone, for someone who has told you about it."""
    title, company = re.sub(r"(?:\s*[(\[][^()\[\]]*[)\]])+$", "", _plain(job["title"])).strip(" -–—,:|"), _plain(job["company"])
    where = f" at {company}" if at else ""
    if not title or len(title) > 100 or checks.link(title, checks.own_links("")):
        return f"the role{where}"
    return f"the {title}{'' if re.search(r'(?:role|position|job)$', title, re.I) else ' role'}{where}"


def _on(day: date, weekday: bool = False) -> str:
    """ "December 15", with its weekday when asked, and its year once that isn't plain."""
    text = f"{day:%A, %B} {day.day}" if weekday else f"{day:%B} {day.day}"
    return f"{text}, {day.year}" if abs((_now().date() - day).days) > 180 else text


def frame(conn, job, which: Due, cfg: dict[str, Any], lines: list[str]) -> str:
    """The whole note, filled in from the record as it is now, with `lines` of your fact bank in the middle of a first one."""
    to, guess = _to(conn, job, which)
    if len(to) > MOST_GREETED:
        hello = "Hi all,"
    else:
        hello = f"Hi {', '.join(to[:-1])}{' and ' if len(to) > 1 else ''}{to[-1]}," if to else "Hello,"
    still = ""
    role, applied = _role(job), _on(local_day(job["applied_at"]))
    if which.round:
        opening = f"Thank you for taking the time to speak with me on {_on(_day(which.round), True)}, about {_role(job, at=False)}"
        ask = "If there's anything else you'd like to know, I'm happy to answer."
    elif which.kind == "reach_out":
        opening = f"I applied for {role} on {applied}{', and I wanted to introduce myself' if lines else ''}"
        ask = "Would you be open to a short conversation about the role?"
    else:
        talked = _talked(conn, job)
        opening = (f"I'm following up on our conversation on {_on(_day(talked), True)}, about {role}" if talked
                   else f"I'm following up on my application for {role}, which I sent on {applied}")
        still = " I'm still interested, and I'd be glad to hear where things stand."
        ask = "Is there anything else you need from me?"
    if guess:
        ask += " If this isn't your team, could you point me to who it is?"
    # "Acme Inc." brings a full stop of its own.
    middle = [" ".join(lines)] if lines else []
    return "\n\n".join([hello, f"{opening.removesuffix('.')}.{still}", *middle, ask, f"Best,\n{_plain(str(cfg['candidate']['name']))}"])


# ---- The lines of your fact bank a first note can take ----

@dataclass(frozen=True)
class Fact:
    """One line of the fact bank, as written, with the section it's under."""
    text: str
    id: str
    section: str


# What a line opens with to read after "I": a verb in the past, with what it was done to next ("Built the rig"), or one that
# needs nothing ("Worked on the rig"). Left off are the ones that open a line saying what was done to you, or what a
# thing is like: "Promoted twice", "Awarded best demo", "Embedded C firmware", "Made redundant", "Held responsible" (#697).
DID = "|".join(re.findall(r"\w+", """
accelerated achieved adapted added administered analysed analyzed applied architected assembled audited authored automated
balanced benchmarked boosted brought bought built calibrated centralized chaired championed changed closed coached
coded commissioned completed conducted configured consolidated constructed converted coordinated created cut debugged
decreased defined delivered deployed derived designed developed devised diagnosed directed documented doubled drafted drew
drove earned edited eliminated enabled engineered enhanced established evaluated examined executed expanded extended
facilitated fielded finished fixed forecast founded gained gathered gave generated grew guided halved handled headed
helped hired identified implemented improved increased initiated inspected installed instituted integrated introduced
invented investigated isolated kept launched led lowered maintained managed mapped measured mentored merged migrated
modeled modelled modernized modified monitored moved negotiated opened operated optimised optimized orchestrated organised
organized overhauled oversaw owned patented performed piloted pioneered planned ported prepared presented prevented
processed procured produced profiled programmed proposed prototyped proved provided published purchased put raised ran rebuilt
recovered recruited redesigned reduced refactored released removed reorganized repaired replaced researched resolved
restored restructured retired reviewed revised rewrote rolled saved scaled scheduled secured set shaped shipped shortened
simplified simulated sold solved specified split sped staffed standardised standardized started steered stood streamlined
strengthened supervised supplied supported synthesized taught tested took traced tracked trained transformed translated
tripled troubleshot tuned turned unified updated upgraded used validated verified visualized won wrote"""))
DID_ALONE = "|".join(re.findall(r"\w+", """
collaborated competed consulted contributed graduated interned lectured participated partnered presented reported served
specialised specialized spoke studied volunteered worked"""))
READS_AFTER_I = re.compile(
    rf"(?:(?:{DID})(?:\s+and\s+(?:{DID}))?"
    # "Built by Sam", "Hired in 2019", "Cut from 42 s", "Set of 3 tools", and one that leans on the line before: "Measured it".
    r"\s+(?!(?:of|by|to|as|for|from|in|on|at|with|under|during|since|and|or|it|its|this|that|these|those|both|one|author)\s)"
    rf"|(?:{DID_ALONE})\s+)(?!\w+\s+(?:it|this|these|those)\b)(?=\S)")
# Someone else in the line: it isn't only about your work.
OTHERS = frozenset({
    "you", "your", "yours", "yourself", "yourselves", "we", "us", "our", "ours", "ourselves", "they", "them", "their", "theirs",
    "he", "him", "his", "she", "her", "hers"})
# A note to yourself to check a line: "; check with finance", ", still to verify", "to be checked", "needs checking". What
# you built "to check drift" or "to verify the planner" is no such note.
_CHECK_IT = (r"(?:[,;:.]\s+|[–—]\s*|\s-\s+)(?:(?:please|must|still|to)\s+){0,2}(?:double-)?(?:check|verify)(?![\w-])"
             r"|\b(?:check|verify)\s+with\b|\bverify\s*$|\bto\s+(?:double-)?(?:check|verify)\s*(?:$|[,;:.])"
             r"|\bto\s+be\s+(?:double-)?(?:checked|verified)\b|\bneeds?\s+(?:checking|verifying)\b")
# A line that takes something back, or says whose it was: "not mine", "done by the platform team", "Sam's part". Or that
# it's not to be told, "under NDA", or not finished, "draft number" (#697).
QUALIFIED = re.compile(
    r"(?<![\w-])(?:not|never|only|except|unless|mine|me|cannot|tb[cd]|todo|unconfirmed|unverified)\b|n['’]t\b"
    r"|\b(?:done|built|made|written|led|run|owned|designed|shipped) by\b|['’]s?(?=\s+(?:part|work|side|share)\b|\s*(?:[,.;:]|$))"
    rf"|\bconfidential\w*|\bnda\b|\bnon-?disclosure\b|\bdraft\s+(?:number|figure)s?\b|{_CHECK_IT}", re.I)
# The same in words a line may hold for another reason, so they say nothing of the lines around it: "internal name" and "my
# estimate", though not "an internal workflow" or "a model to estimate slip".
UNFINISHED = re.compile(r"\binternal(?=\s*(?:$|[,;:.–—]|-only\b)|\s+(?:only|use|name|code\s?name|number|figure|estimate)s?\b)"
                        r"|(?<!\bto )\bestimates?\b", re.I)
LABEL = re.compile(r"(?:\S+\s+){0,4}\S*:(?:\s|$)")
# Quotation marks, and brackets, which most often hold an aside to yourself. A line with a second sentence in it reads
# "I built the rig. Tested it.", and one that ends in "?" or a comma isn't finished.
ODD_MARKS = re.compile(r"""["“”„«»‘*`<>()\[\]{}?]|~~|[.!]\s|[^\w%+#.]$""")
ARTICLES = frozenset({"the", "a", "an"})


def _says_what_you_did(line: str) -> bool:
    return bool(READS_AFTER_I.match(line[:1].lower() + line[1:]))


def _stands_alone(line: str) -> bool:
    """Whether one line reads after "I" as something you did, with nothing in it that takes it back."""
    words = re.findall(r"\w+", line)
    return (_says_what_you_did(line) and len(line.split()) <= MAX_LINE_WORDS and line == _plain(line)
            and not OTHERS.intersection(word.lower() for word in words if word != "US")
            and not (QUALIFIED.search(line) or UNFINISHED.search(line) or LABEL.match(line) or ODD_MARKS.search(line)))


def facts(text: str) -> list[Fact]:
    """The fact bank's lines that stand alone: each a bullet at the top of a themed section, with nothing under it. What
    speaks for the lines around it (#668) puts them all out: a line of text, a sub-heading above, or a bullet that says
    whose the next one was."""
    doc = factsdoc.Doc(checks.COMMENT.sub("", text))
    found = []
    for section in doc.sections():
        if section.kind != "facts" or QUALIFIED.search(section.title):
            continue
        rows = range(section.start + 1, section.end)
        end = next((row for row in rows if doc.bare(row).lstrip().startswith("#")), section.end)
        items = [item for item in doc.items(section) if item.line < end]
        # A line that isn't indented is one of its own here, though Markdown would run it on from the bullet above.
        bullets = {row for item in items for row in range(item.line, item.end) if row == item.line or doc.bare(row)[:1] in " \t"}
        if any(doc.bare(row).strip() for row in rows if row < end and row not in bullets):
            continue
        lines = []
        for item, below in zip(items, [*items[1:], None], strict=False):
            if item.level or below and below.level:
                continue
            line, fact_id = factsdoc.split_id(" ".join(item.text.split()))
            lines.append(Fact(re.sub(r"\*\*|`", "", line).removeprefix("I "), fact_id, section.title))
        # A line that opens as something you did speaks for itself alone, whatever it takes back.
        if not any((QUALIFIED.search(fact.text) or fact.text.endswith(":")) and not _says_what_you_did(fact.text) for fact in lines):
            found += [fact for fact in lines if _stands_alone(fact.text)]
    return found


def sentence(fact: str) -> str:
    """The line as a note says it: "I", then the line as you wrote it, with only its first letter made small."""
    return f"I {fact[:1].lower()}{fact[1:]}{'' if fact.endswith('.') else '.'}"


def _other_employers(conn, job) -> re.Pattern[str] | None:
    """The first word of the name of each employer you have another application open with, which is how people say it."""
    def first(name: str) -> str:
        return next((word.casefold() for word in re.findall(r"\w[\w.&'’-]*", _plain(name)) if word.lower() not in ARTICLES), "").rstrip(".'’-")
    marks = ", ".join("?" * len(ACTIVE))
    rows = conn.execute(f"SELECT DISTINCT company FROM jobs WHERE id != ? AND applied_at IS NOT NULL AND status IN ({marks})", (job["id"], *ACTIVE))
    here = LEGAL_SUFFIX.sub("", _plain(job["company"])).strip(" ,.").casefold()
    names = {first(row["company"]) for row in rows if LEGAL_SUFFIX.sub("", _plain(row["company"])).strip(" ,.").casefold() != here} - {""}
    return re.compile(rf"(?<!\w)(?:{'|'.join(map(re.escape, sorted(names)))})(?!\w)", re.I) if names else None


def offered(conn, job, cfg: dict[str, Any]) -> list[Fact]:
    """The lines a first note to this employer can take: each stands alone, and neither it nor its section's heading has
    the name of another employer you have an application with (#669)."""
    others = _other_employers(conn, job)
    return [fact for fact in facts(checks.fact_bank(cfg)) if not (others and others.search(f"{fact.section}\n{fact.text}"))]


def _passing(job, cfg: dict[str, Any], bank: list[Fact]) -> list[Fact]:
    """The lines the assay has nothing to say of, as they'd be in the note."""
    if not bank:
        return []
    texts, record, _ = checks._sealed_sources(cfg)
    kept = []
    for fact in bank:
        cited = f"{sentence(fact.text)} [#{fact.id}]" if fact.id else sentence(fact.text)
        if not any(checks.check_text(cited, "answer", cfg, texts, job["company"], job["title"], posting=_posting(job), record=record)):
            kept.append(fact)
    return kept


def _posting(job) -> str:
    return job["description"] or (checks.saved_posting(ROOT / job["app_folder"]) if job["app_folder"] else "")


# ---- The run ----

def states(conn) -> dict[int, dict[str, Any]]:
    return claude_code.latest(conn, STATE_NAMES, STALE_MINUTES, "The run stopped without finishing, so no new facts were picked.")


def refusal(conn, job) -> str | None:
    if IS_EXAMPLE:
        return "The demo doesn't run Claude. In your own workspace, this picks facts for the note."
    cfg = load_config()
    which = due(conn, job, cfg)
    if which is None or which.kind != "reach_out":
        return "Claude only picks facts for the first note, before there's a reply, an interview or a note logged as sent."
    if states(conn).get(job["id"], {}).get("state") == "running":
        return "Claude is already picking facts for this note."
    if waits := held_back(conn, job, which):
        return waits
    if not job["app_folder"]:
        return "This job has no application folder, so there's nowhere to keep what Claude picks."
    return None if offered(conn, job, cfg) else NONE_OFFERED


def begin(conn, job_id: int) -> None:
    claude_code.claim(conn, job_id, refusal, STARTED)


def start(conn, job_id: int) -> None:
    claude_code.start_run(conn, job_id, "note", refusal=refusal, begin=begin, failed=FAILED, find=find_claude, cwd=ROOT,
                          cannot="it can't pick facts for the note", name="picking facts for the note")


def prompt(job, bank: list[Fact]) -> str:
    """The instructions, the numbered list and the posting. Nothing you recorded on the job goes in."""
    text = INSTRUCTIONS.read_text(encoding="utf-8")
    text += "\n## The files\n\n" + claude_code.file_block(FACTS, "\n".join(f"{i}. {fact.text}" for i, fact in enumerate(bank, 1)))
    text += "\n" + claude_code.file_block("posting.md", _posting(job), untrusted="posting") + claude_code.job_line(job)
    return text + (f"\n## Hand it back\n\nYou have no tools. Your closing message carries up to {MOST_PICKED} numbers from the list, the best "
                   f"first, one to a line and nothing else, like this:\n\n<document name=\"{BLOCK}\">\n7\n3\n</document>\n")


def picked(answer: str, bank: list[Fact]) -> list[Fact]:
    """The lines an answer names, by the numbers on lines that hold nothing else, up to two and none twice."""
    numbers = [int(number) for row in answer.splitlines() if re.fullmatch(r"[\s,.#*•-]*[0-9]{1,4}(?:[\s,#]+[0-9]{1,4})*[\s,.]*", row)
               and not re.search(r"-[0-9]", row) for number in re.findall(r"[0-9]+", row)]
    return [bank[number - 1] for number in dict.fromkeys(numbers) if 1 <= number <= len(bank)][:MOST_PICKED]


NONE_OFFERED = "No line of your fact bank stands alone as something you did, so there's none to add to the note."
NONE_PICKED = "Claude picked none of your facts, so the note is as it was."


def _pick(conn, cfg: dict[str, Any], job_id: int, claude: str | None) -> str:
    """Have Claude pick, and keep what it picked. Returns what to say of it."""
    job = get_job(conn, job_id)
    # Read before the check, so a source saved while it runs is seen to have changed.
    prints = checks._sealed_sources(cfg)[2]
    bank = _passing(job, cfg, offered(conn, job, cfg))
    if not bank:
        return NONE_OFFERED
    if not claude:
        raise ClaudeFailed("Claude Code wasn't found on this PC.")
    # An empty folder of its own, so Claude Code picks up nothing from where it starts, such as commits that name employers.
    with tempfile.TemporaryDirectory(prefix="pyrite-note-", ignore_cleanup_errors=True) as nowhere:
        answer = claude_code.ask(conn, job_id, USAGE, claude_code.command(claude, [], cfg), prompt(job, bank), Path(nowhere),
                                 TIME_LIMIT_MINUTES * 60, TIME_LIMIT_MINUTES)
    try:
        found = picked(claude_code.documents(answer, BLOCK)[0][BLOCK], bank)
    except NoDocument:
        claude_code.mark_failed(conn, answer)
        found = []
    if not found:
        return NONE_PICKED
    data = {"facts": [fact.text for fact in found], "checked_sources": prints}
    (ROOT / job["app_folder"] / DATA).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return f"Claude picked {len(found)} line{'' if len(found) == 1 else 's'}."


def run(conn, cfg: dict[str, Any], job_id: int, claude: str | None = None) -> bool:
    """Have Claude pick facts for the first note. Returns whether nothing went wrong. The note is there either way."""
    claude_code.note_process(conn, job_id, STARTED)
    try:
        said = _pick(conn, cfg, job_id, claude or find_claude())
    except Exception as err:  # Anything uncaught would leave the panel saying "picking" until the run counts as dead.
        conn.rollback()
        log_event(conn, job_id, FAILED, f"{err}"[:1500])
        conn.commit()
        return False
    log_event(conn, job_id, DONE, said)
    conn.commit()
    return True


# ---- What the panel shows ----

GONE = "A line picked before isn't in your facts as it was, or can't go in this note now, so it's out."


def load(folder: Path) -> dict[str, Any]:
    """What was picked for this job's first note, by the lines as they were then."""
    try:
        data = json.loads((folder / DATA).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    good = isinstance(data, dict) and isinstance(data.get("facts"), list) and all(isinstance(fact, str) for fact in data["facts"])
    return data if good else {}


def panel(conn, job, cfg: dict[str, Any]) -> dict[str, Any] | None:
    """The note this job is due, None when it's due none: its kind, why it waits, the note, whether Claude can pick facts
    for it, that run, and what to say under it. The note is read from the record now, and each line picked is held to your
    fact bank now, so one that no longer stands is out."""
    which = due(conn, job, cfg)
    if which is None:
        return None
    waits = held_back(conn, job, which)
    found: dict[str, Any] = {"kind": which.kind, "blocked": waits, "text": "" if waits else frame(conn, job, which, cfg, []), "said": "",
                             "can_pick": False, "picked": False, "run": None,
                             "talked": bool(which.round), "round_notes": (which.round or {}).get("notes") or ""}
    if waits or which.kind != "reach_out" or not job["app_folder"]:
        return found
    ran, data = states(conn).get(job["id"]), load(ROOT / job["app_folder"])
    bank, wanted = offered(conn, job, cfg), data.get("facts", [])
    by_text = {fact.text: fact for fact in reversed(bank)}
    lines = [by_text[text] for text in dict.fromkeys(wanted) if text in by_text][:MOST_PICKED]
    if lines and checks.sources_changed(cfg, data.get("checked_sources")):
        lines = _passing(job, cfg, lines)
    under = ", then ".join(dict.fromkeys(fact.section for fact in lines))
    said = [f"From your facts, under {under}."] if lines else [ran["detail"]] if not wanted and ran and ran["detail"] in (NONE_PICKED, NONE_OFFERED) else []
    return {**found, "run": ran, "can_pick": bool(bank), "picked": bool(lines), "said": " ".join([*said, *([GONE] if len(lines) < len(wanted) else [])]),
            "text": frame(conn, job, which, cfg, [sentence(fact.text) for fact in lines])}
