"""Drafts of the note to a hiring manager, the follow-up and the thank-you after an interview (#229, #644).

One kind is offered at a time, by where the application stands (`due`). Every sentence of a note comes one of two ways,
and there is no third:

- Pyrite's own frame (`frame`): the greeting, what the note is about with the role, the employer and the day, the ask and
  your name. It's filled in from the record each time the note is shown, so a day or a name you correct corrects the note.
- One or two sentences about your work, which Claude picks from your fact bank. Each must be one fact as you wrote it:
  "I", then the fact's own words, all of them and in order, with only JOINING words added (`fact_for`). The assay reads
  each too. One that doesn't pass is left out, never sent back, and a note without any is still a whole note.

Claude is given the facts and the posting, and nothing else you recorded: not your interview notes, the people, what
you've sent, or your other applications. So it has none of them to repeat. What you talked about is yours to add, with
your notes from that interview beside the note.

`outreach-note.json` in the job's folder holds only the sentences and the facts they rest on. Pyrite drafts and you send:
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
from .pipeline import write_posting
from .prep import no_resume
from .store import ACTIVE, IS_EXAMPLE, REACHED_OUT, ROOT, get_job, load_config, local_day, log_event, now, possible_replies

DATA, BLOCK, FACTS = "outreach-note.json", "note-lines.txt", "facts.txt"
STARTED, DONE, FAILED = "note_started", "note_done", "note_failed"
STATE_NAMES = {STARTED: "running", DONE: "done", FAILED: "failed"}
USAGE = "note"
KINDS = {"reach_out": "a note to the hiring manager", "follow_up": "a follow-up", "thank_you": "a thank-you"}
# The most sentences about your work each kind takes, and how many Claude is asked for, so one left out has another behind it.
LINES = {"reach_out": 2, "follow_up": 1, "thank_you": 1}
ASKED = 4
MAX_LINE_WORDS = 45
# The statuses a note is offered in. An offer is answered, not nudged.
OPEN = ("applied", "responded", "interviewing")
NOT_DUE = ("A note is drafted for an application you've sent and are waiting to hear on, or after an interview, and not while "
           "the next interview, or the day of your next step, is still to come.")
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
    """The note an application is due. `key` is what a draft is for, so one for another round, or from before a note
    was logged as sent, is never shown as this one."""
    kind: str
    round: dict[str, Any] | None
    key: str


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
    last = f"{sent[-1]['id'] if sent else 0}"
    over = [row for row in rounds if interviews._over(row["at"], today)]
    recent = [row for row in over if row["kind"] != "take_home" and _day(row) >= today.date() - timedelta(days=THANKS_DAYS)]
    if recent and not _thanked(recent[-1]["at"], sent):
        return Due("thank_you", recent[-1], f"thank_you:{recent[-1]['id']}:{last}")
    if len(over) < len(rounds):
        return None  # The next conversation is set, so there's nothing to chase.
    applied, wait = local_day(job["applied_at"]), timedelta(days=cfg["run"]["follow_up_days"])
    step = date.fromisoformat(job["next_action_date"][:10]) if job["next_action_date"] else None
    wrote = [_sent_day(row) for row in sent]
    # Next step's day decides when to follow up, and with none, or one from before the last note, the same wait from the
    # last contact does (#660).
    come = step is not None and max([applied, *wrote]) < step <= today.date()
    if job["status"] == "applied" and not sent and not rounds and today.date() < applied + wait and not (come and job["next_action"] == "Follow up"):
        return Due("reach_out", None, f"reach_out::{last}")
    contact = [applied, *wrote, *(_day(row) for row in over), *([local_day(job["status_changed_at"])] if job["status"] != "applied" else [])]
    if step is not None and step > today.date() or not come and today.date() < max(contact) + wait:
        return None
    return Due("follow_up", None, f"follow_up::{last}")


def held_back(conn, job, which: Due) -> str:
    """Why the note that's due can't be drafted yet, or ""."""
    missing = no_resume(job)
    if missing:
        return f"Pyrite has no resume on file for this job, so it can't draft {KINDS[which.kind]}."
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


def _to(conn, job, which: Due) -> list[str]:
    """Whom the note greets: who the interview was with, or who the last note went to, or the one person recorded in the
    role it's for. Nobody when the record doesn't plainly say."""
    if which.round:
        names = _names(which.round["with_whom"] or "", job["company"])
        roles: tuple[str, ...] = {"hiring_manager": ("hiring_manager",), "recruiter": ("recruiter", "outside_recruiter")}.get(which.round["kind"], ())
    else:
        sent = _sent(conn, job["id"])
        to = SENT_TO.match(sent[-1]["detail"] or "") if sent else None
        names = _names(TO_ENDS.split(to.group(1))[0]) if to else []
        roles = ("hiring_manager",) if which.kind == "reach_out" else ("hiring_manager", "recruiter", "outside_recruiter")
    if names:
        return names
    people = interviews.people(conn, job["id"])
    for role in roles:
        found = [name for person in people if person["role"] == role for name in _names(person["name"], job["company"])[:1]]
        if found:
            return found if len(found) == 1 else []
    return []


# ---- Pyrite's own sentences ----

def _plain(text: str) -> str:
    """A name or a title on one line, with nothing hidden in it."""
    return " ".join("".join(" " if unicodedata.category(char) in ("Cc", "Zl", "Zp") else char for char in text
                            if unicodedata.category(char) not in ("Cf", "Co", "Cs", "Cn")).split())


def _role(job) -> str:
    """ "the Staff Firmware Engineer role at Acme". A posting's title may end in where it is, "(Remote)", or run on."""
    title, company = re.sub(r"(?:\s*[(\[][^()\[\]]*[)\]])+$", "", _plain(job["title"])).strip(" -–—,:|"), _plain(job["company"])
    if not title or len(title) > 100 or checks.link(title, checks.own_links("")):
        return f"the role at {company}"
    return f"the {title}{'' if re.search(r'(?:role|position|job)$', title, re.I) else ' role'} at {company}"


def _on(day: date, weekday: bool = False) -> str:
    """ "December 15", with its weekday when asked, and its year once that isn't plain."""
    text = f"{day:%A, %B} {day.day}" if weekday else f"{day:%B} {day.day}"
    return f"{text}, {day.year}" if abs((_now().date() - day).days) > 180 else text


# What leads into the sentences about your work.
LEAD = {"reach_out": "A little about my work:", "follow_up": "One thing I'd point to from my own work:",
        "thank_you": "One thing I'd point to from my own work:"}


def frame(conn, job, which: Due, cfg: dict[str, Any], lines: list[str]) -> str:
    """The whole note, filled in from the record as it is now, with `lines` about your work in the middle."""
    to = _to(conn, job, which)
    if len(to) > MOST_GREETED:
        hello = "Hi all,"
    else:
        hello = f"Hi {', '.join(to[:-1])}{' and ' if len(to) > 1 else ''}{to[-1]}," if to else "Hello,"
    role, applied = _role(job), _on(local_day(job["applied_at"]))
    if which.round:
        opening = f"Thank you for taking the time to speak with me on {_on(_day(which.round), True)}, about {role}"
        ask = "If there's anything else you'd like to know, I'm happy to answer."
    elif which.kind == "reach_out":
        opening = f"I applied for {role} on {applied}, and I wanted to introduce myself"
        ask = "Would you be open to a short conversation about the role?"
    else:
        talked = [row for row in interviews.rounds(conn, job["id"]) if row["kind"] != "take_home" and interviews._over(row["at"], _now())]
        opening = (f"I'm following up on our conversation on {_on(_day(talked[-1]), True)}, about {role}" if talked
                   else f"I'm following up on my application for {role}, which I sent on {applied}")
        opening += ". I'm still interested, and I'd be glad to hear where things stand"
        ask = "Is there anything else you need from me?"
    middle = [f"{LEAD[which.kind]} {' '.join(lines)}"] if lines else []
    # "Acme Inc." brings a full stop of its own.
    return "\n\n".join([hello, f"{opening.removesuffix('.')}.", *middle, ask, f"Best,\n{_plain(str(cfg['candidate']['name']))}"])


# ---- The sentences about your work ----

@dataclass(frozen=True)
class Fact:
    """One line of the fact bank, read for holding a sentence to: its words, where each statement in it starts, where each
    bracket runs, and its parts as written, each with where its words run."""
    text: str
    id: str
    words: tuple[str, ...]
    starts: frozenset[int]
    brackets: dict[int, int]
    parts: tuple[tuple[int, int, str], ...]


# The only words a sentence may add to a fact: these before it, and these anywhere.
OPENING = frozenset({"have", "also", "was", "worked", "on"})
JOINING = frozenset({"a", "an", "the", "and", "also", "was", "were", "which", "from", "i"})
# A sentence that speaks of anyone else isn't about your work, whatever fact it's from.
OTHERS = frozenset({
    "you", "your", "yours", "yourself", "yourselves", "we", "us", "our", "ours", "ourselves", "they", "them", "their", "theirs",
    "he", "him", "his", "she", "her", "hers"})
# A word or a number, whole: "C++", "1,400", "$5", "35%", "don't", ".5". Any other mark, but for plain punctuation, is a
# word of its own, so "~40" is never 40, nor "-5" 5.
TOKEN = re.compile(r"(?<!\S)[-−](?=[\d.$])|(?<![\w.])\.(?=\d)|[$€£]?\w+(?:[.,:/'’]\w+)*(?:\+\+|[+#%])?|[^\s\w.,;:()\[\]–—-]")
BRACKETED = re.compile(r"\([^()]*\)|\[[^\[\]]*\]")
# Where one statement of a fact ends and the next begins, and the label some lines open with, "Boot time: ".
NEXT_STATEMENT = re.compile(r";\s*|[.!?]\s+(?=[A-Z])")
LABEL = re.compile(r"^(?:[\w/&+'’-]+\s+){0,4}[\w/&+'’-]+\s*:\s+")
QUOTE_OR_MARKUP = re.compile(r'["“”„«»‘*`\n]')


def _as_read(text: str) -> str:
    """Text with what's only another way to write the same word read as one."""
    text = unicodedata.normalize("NFC", text).replace("’", "'")
    return " ".join(re.sub(r"→|->|=>", " to ", text).replace("&", " and ").split())


def _words(text: str) -> list[str]:
    return [match.group(0).casefold() for match in TOKEN.finditer(_as_read(text))]


def _fact(text: str, fact_id: str) -> Fact:
    read = _as_read(text)
    found = list(TOKEN.finditer(read))

    def at(place: int) -> int:
        """The first word at or after a place in the text."""
        return next((i for i, match in enumerate(found) if match.start() >= place), len(found))
    aside = [match.span() for match in BRACKETED.finditer(read)]
    label = LABEL.match(read)
    cuts = {0, *([label.end()] if label else []),
            *(m.end() for m in NEXT_STATEMENT.finditer(read) if not any(start < m.start() < end for start, end in aside))}
    edges = sorted({*cuts, *(edge for span in aside for edge in span), len(read)})
    parts = tuple((at(start), at(end), read[start:end].strip(" ;.")) for start, end in zip(edges, edges[1:], strict=False) if at(start) < at(end))
    return Fact(text, fact_id, tuple(match.group(0).casefold() for match in found), frozenset(at(cut) for cut in cuts) - {len(found)},
                {at(start): at(end) for start, end in aside if at(start) < at(end)}, parts)


def facts(text: str) -> list[Fact]:
    """The fact bank's lines a sentence may rest on: its themed sections', never one under Do not use or Unsupported, nor
    your contact details. A line that runs on is read whole, and one under "Pilot only:" with that before it."""
    doc = factsdoc.Doc(checks.COMMENT.sub("", text))
    found = []
    for section in doc.sections():
        if section.kind != "facts":
            continue
        above: dict[int, str] = {}
        items = doc.items(section)
        for i, item in enumerate(items):
            stop = min(item.end, items[i + 1].line if i + 1 < len(items) else item.end)
            line, fact_id = factsdoc.split_id(" ".join([item.text, *(doc.bare(row).strip() for row in range(item.line + 1, stop))]).strip())
            line = " ".join(re.sub(r"\*\*|`", "", line).split())
            above[item.level] = line
            under = above.get(item.level - 1, "") if item.level else ""
            line = f"{under} {line}" if under.endswith(":") else line
            if line and not line.endswith(":"):
                found.append(_fact(line, fact_id))
    return found


def _passed_over(fact: Fact, at: int) -> list[int]:
    """The places a reading that has come to `at` may go on from: there, or past a bracket, or past the fact's own "I"."""
    found = [at]
    while at in fact.brackets or at in fact.starts and fact.words[at] == "i":
        at = fact.brackets.get(at, at + 1)
        found.append(at)
    return found


def _rests_on(said: list[str], fact: Fact) -> frozenset[int] | None:
    """Which of the fact's words the sentence says, when it says one or more whole statements of it in order, leaving out
    nothing but what's in brackets and adding only JOINING words. None when it doesn't."""
    if not set(said) <= {*fact.words} | JOINING | OPENING:
        return None
    readings: dict[int, frozenset[int]] = {start: frozenset() for start in fact.starts}
    for word in said:
        following: dict[int, frozenset[int]] = {}
        for at, spoken in readings.items():
            ways = [(at, spoken)] if word in JOINING or not spoken and word in OPENING else []
            ways += [(place + 1, spoken | {place}) for place in _passed_over(fact, at) if place < len(fact.words) and fact.words[place] == word]
            for place, heard in ways:
                if len(heard) >= len(following.get(place, ())):
                    following[place] = heard
        readings = following
    whole = [spoken for at, spoken in readings.items() if fact.starts.union({len(fact.words)}).intersection(_passed_over(fact, at))]
    best = max(whole, key=len, default=frozenset())
    return best if len({fact.words[at] for at in best} - JOINING) >= 2 else None


def fact_for(sentence: str, bank: list[Fact]) -> Fact | None:
    """The fact a sentence states, and nothing more, or None. It opens with "I", quotes nobody and speaks of nobody else."""
    said = _words(sentence)
    if not re.match(r"I\s", sentence) or QUOTE_OR_MARKUP.search(sentence) or len(said) > MAX_LINE_WORDS or OTHERS & set(said):
        return None
    return next((fact for fact in bank if _rests_on(said[1:], fact)), None)


def _unsaid(sentence: str, fact: Fact) -> str:
    """What the fact also says that the sentence doesn't, or ""."""
    spoken = _rests_on(_words(sentence)[1:], fact) or frozenset()
    return "; ".join(text for start, end, text in fact.parts if not spoken & set(range(start, end)))


def _other_employers(conn, job) -> list[re.Pattern[str]]:
    """The names of the employers you have another application open with. A note never says one, even from your facts."""
    def short(name: str) -> str:
        return LEGAL_SUFFIX.sub("", _plain(name)).strip(" ,.")
    marks = ", ".join("?" * len(ACTIVE))
    rows = conn.execute(f"SELECT DISTINCT company FROM jobs WHERE id != ? AND applied_at IS NOT NULL AND status IN ({marks})", (job["id"], *ACTIVE))
    names = {short(row["company"]) for row in rows} - {""}
    return [re.compile(rf"(?<!\w){re.escape(name)}(?!\w)", re.I) for name in names if name.casefold() != short(job["company"]).casefold()]


def passing(conn, job, cfg: dict[str, Any], sentences: list[str], most: int, checked: dict[str, list[str]] | None = None) -> list[dict[str, Any]]:
    """The first `most` sentences that each state one fact and pass the assay, no two from the same fact, each with its
    fact and what's worth a look in it. `checked` holds the ones the assay has passed on these same sources, with what it
    said was worth a look, so opening a job doesn't read them all again."""
    posting = job["description"] or (checks.saved_posting(ROOT / job["app_folder"]) if job["app_folder"] else "")
    bank, others = facts(checks.fact_bank(cfg)), _other_employers(conn, job)
    kept: list[dict[str, Any]] = []
    sources = None  # Read once there's a sentence to check.
    for sentence in sentences:
        fact = fact_for(sentence, bank)
        if len(kept) == most or not fact or any(line["fact"] == fact.text for line in kept) or any(name.search(sentence) for name in others):
            continue
        if checked and sentence in checked:
            kept.append({"text": sentence, "fact": fact.text, "warnings": checked[sentence]})
            continue
        sources = sources or checks._sealed_sources(cfg)
        cited = f"{sentence} [#{fact.id}]" if fact.id else sentence
        errors, warnings = checks.check_text(cited, "answer", cfg, sources[0], job["company"], job["title"], posting=posting, record=sources[1])
        if not errors:
            unsaid = _unsaid(sentence, fact)
            kept.append({"text": sentence, "fact": fact.text, "warnings": [
                *([f"That fact also says: {unsaid}"] if unsaid else []), *(re.sub(r"^Answer\b", "Note", warning) for warning in warnings)]})
    return kept


def sentences(text: str) -> list[str]:
    """What Claude handed back, a sentence at a time, each ending in a full stop."""
    rows = (re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", row).strip() for row in checks.printed(text).splitlines())
    found = [part.strip() for row in rows for part in re.split(r"(?<=[.!?])\s+(?=I\b)", row) if part.strip()]
    return [part if part[-1] in ".!?" else f"{part}." for part in found][:ASKED * 3]


# ---- The run ----

def states(conn) -> dict[int, dict[str, Any]]:
    return claude_code.latest(conn, STATE_NAMES, STALE_MINUTES, "The run stopped without finishing, so no new note was kept.")


def refusal(conn, job) -> str | None:
    if IS_EXAMPLE:
        return "The demo doesn't run Claude. In your own workspace, this drafts the note."
    which = due(conn, job, load_config())
    if which is None:
        return NOT_DUE
    if states(conn).get(job["id"], {}).get("state") == "running":
        return "A note for this job is already being drafted."
    return held_back(conn, job, which) or None


def begin(conn, job_id: int) -> None:
    claude_code.claim(conn, job_id, refusal, STARTED)


def start(conn, job_id: int) -> None:
    claude_code.start_run(conn, job_id, "note", refusal=refusal, begin=begin, failed=FAILED, find=find_claude, cwd=ROOT,
                          cannot="the note can't be drafted", name="drafting the note")


def prompt(job, bank: list[Fact], which: Due) -> str:
    """The instructions, the facts and the posting. Nothing you recorded on the job goes in."""
    text = INSTRUCTIONS.read_text(encoding="utf-8")
    text += "\n## The files\n\n" + claude_code.file_block(FACTS, "\n".join(f"- {fact.text}" for fact in bank))
    posting = job["description"] or checks.saved_posting(ROOT / job["app_folder"])
    text += "\n" + claude_code.file_block("posting.md", posting, untrusted="posting") + claude_code.job_line(job)
    return text + (f"\n## Hand it back\n\nThe sentences go in {KINDS[which.kind]}. You have no tools. Your closing message carries up to {ASKED} "
                   f"sentences, the best first, one to a line, exactly like this:\n\n<document name=\"{BLOCK}\">\nI ...\nI ...\n</document>\n")


NONE_PASSED = "Claude gave no line about your work that matches your fact bank, so the note has none."


def _write(conn, cfg: dict[str, Any], job_id: int, claude: str | None) -> str:
    """Keep a note: Pyrite's own, with what Claude adds that passes. Returns what to say of it. A Claude that can't be
    asked still leaves a note, and raises why."""
    job = get_job(conn, job_id)
    which = due(conn, job, cfg)
    if which is None:
        raise ClaudeFailed(NOT_DUE)
    path = ROOT / job["app_folder"] / DATA
    earlier = load(path.parent)
    mine = earlier.get("about") == which.key
    prints: dict[str, Any] = {}
    used = [*earlier.get("used", []), *([] if mine else [line["fact"] for line in earlier.get("lines", [])])]

    def keep(lines: list[dict[str, Any]], why: str = "") -> bool:
        """Write it down. False when the last try's lines still stand and this one has none: it takes nothing away."""
        if not lines and mine and passing(conn, job, cfg, [line["text"] for line in earlier["lines"]], 1):
            return False
        data = {"about": which.key, "lines": lines, "why": why, "used": used, "checked_sources": prints, "at": now()}
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        return True

    # A fact an earlier note on this job gave isn't given again.
    bank = [fact for fact in facts(checks.fact_bank(cfg)) if fact.text not in used]
    if not bank:
        keep([])
        return "Drafted the note. Your fact bank has no line left to add about your work."
    try:
        if not claude:
            raise ClaudeFailed("Claude Code wasn't found on this PC.")
        # An empty folder of its own, so Claude Code picks up nothing from where it starts, such as commits that name employers.
        with tempfile.TemporaryDirectory(prefix="pyrite-note-", ignore_cleanup_errors=True) as nowhere:
            answer = claude_code.ask(conn, job_id, USAGE, claude_code.command(claude, [], cfg), prompt(job, bank, which), Path(nowhere),
                                     TIME_LIMIT_MINUTES * 60, TIME_LIMIT_MINUTES)
    except Exception as err:  # Whatever went wrong with asking, there's a note.
        left = "The note is there, with no line about your work" if keep([]) else "The note is as it was"
        raise ClaudeFailed(f"{left}: {err}") from err
    # A note logged as sent, a reply or a rejection while it was written makes this the wrong note.
    job = get_job(conn, job_id)
    before, which_now = which, due(conn, job, cfg)
    if which_now is None or which_now.key != before.key:
        raise ClaudeFailed("This job moved on while the note was being drafted, so it wasn't kept.")
    try:
        found, _ = claude_code.documents(answer, BLOCK)
    except NoDocument:
        claude_code.mark_failed(conn, answer)
        found = {BLOCK: ""}
    # Read before the check, so a source saved while it runs is seen to have changed.
    prints = checks._sealed_sources(cfg)[2]
    lines = passing(conn, job, cfg, [line for line in sentences(found[BLOCK]) if (fact := fact_for(line, bank)) and fact.text not in used],
                    LINES[which.kind])
    if not keep(lines, "" if lines else NONE_PASSED):
        return f"The note is as it was. {NONE_PASSED}"
    return "Drafted the note." if lines else f"Drafted the note. {NONE_PASSED}"


def run(conn, cfg: dict[str, Any], job_id: int, claude: str | None = None) -> bool:
    """Draft the note. Returns whether nothing went wrong: even when something did, there's most often a note."""
    claude_code.note_process(conn, job_id, STARTED)
    try:
        job = get_job(conn, job_id)
        write_posting(ROOT / job["app_folder"], job, overwrite=False)
        said = _write(conn, cfg, job_id, claude or find_claude())
    except Exception as err:  # Anything uncaught would leave the panel saying "drafting" until the run counts as dead.
        conn.rollback()
        log_event(conn, job_id, FAILED, f"{err}"[:1500])
        conn.commit()
        return False
    log_event(conn, job_id, DONE, said)
    conn.commit()
    return True


# ---- What the panel shows ----

def load(folder: Path) -> dict[str, Any]:
    try:
        data = json.loads((folder / DATA).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    good = (isinstance(data, dict) and isinstance(data.get("about"), str) and isinstance(data.get("lines"), list)
            and all(isinstance(line, dict) and isinstance(line.get("text"), str) and isinstance(line.get("fact"), str) for line in data["lines"]))
    return data if good else {}


def panel(conn, job, cfg: dict[str, Any]) -> dict[str, Any] | None:
    """The note this job is due, None when it's due none: its kind, why it can't be drafted yet, its run, and the note.
    A note for another round, or from before one was logged as sent, isn't this one. The frame is read from the record
    now, and each sentence about your work is held to your fact bank now, so one that no longer stands is out."""
    which = due(conn, job, cfg)
    if which is None:
        return None
    ran = states(conn).get(job["id"])
    sent = _sent(conn, job["id"])
    if ran and ran["state"] != "running" and sent and sent[-1]["ts"] > ran["at"]:
        ran = None  # What it said was of the note before the one logged since.
    found: dict[str, Any] = {"kind": which.kind, "blocked": held_back(conn, job, which), "run": ran, "text": "", "warnings": [],
                             "talked": bool(which.round), "round_notes": (which.round or {}).get("notes") or ""}
    data = load(ROOT / job["app_folder"]) if job["app_folder"] else {}
    if data.get("about") != which.key:
        return found
    prints = data.get("checked_sources")
    checked = ({line["text"]: line["warnings"] for line in data["lines"] if isinstance(line.get("warnings"), list)}
               if data["lines"] and prints and not checks.sources_changed(cfg, prints) else None)
    lines = passing(conn, job, cfg, [line["text"] for line in data["lines"]], LINES[which.kind], checked)
    warnings = [warning for line in lines for warning in line["warnings"]]
    if len(lines) < len(data["lines"]):
        warnings.append("A line about your work no longer matches your record, so it's out. Draft it again for another.")
    elif isinstance(data.get("why"), str) and data["why"]:
        warnings.append(data["why"])
    return {**found, "text": frame(conn, job, which, cfg, [line["text"] for line in lines]), "warnings": warnings}
