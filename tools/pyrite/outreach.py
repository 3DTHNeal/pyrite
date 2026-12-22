"""Drafts of the note to a hiring manager, the follow-up and the thank-you after an interview, held to the assay (#229).

One kind is offered at a time, by where the application stands (`due`). Claude drafts it with no tools, from the
letter's sources and what the user recorded on the job: the day it was sent, its people, its interview rounds with their
notes, and the notes logged as sent. It's checked as an answer to an application's question is, and only a draft that
passes is kept, in `outreach-note.json` in the job's folder, and shown.

A note is addressed to a person and speaks of what they said, which the fact bank can't vouch for. So those come only
from the record: `record_findings` blocks a greeting to, or words from, anyone the user didn't record, and something
"you mentioned" that the notes don't hold. What the record does hold is set aside before the assay reads the note,
since it's no claim of the user's: `for_the_assay` says exactly what, and "Do not use" and "Unsupported" are read on the
note as it was written.

Pyrite drafts and the user sends: nothing here contacts anyone, or logs a note as sent.
"""
import json
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from . import aiusage, answers, checks, claude_code, interviews, worksearch
from .claude_code import ClaudeFailed, NoDocument, find_claude
from .pipeline import write_posting
from .prep import no_resume
from .store import IS_EXAMPLE, REACHED_OUT, ROOT, get_job, load_config, local_day, log_event, now, possible_replies

DATA, BLOCK, RECORD = "outreach-note.json", "outreach-note.md", "outreach-record.md"
STARTED, DONE, FAILED = "note_started", "note_done", "note_failed"
STATE_NAMES = {STARTED: "running", DONE: "done", FAILED: "failed"}
USAGE = "note"
KINDS = {"reach_out": "a first note to the hiring manager", "follow_up": "a follow-up", "thank_you": "a thank-you"}
# The statuses a note is offered in. An offer is answered, not nudged.
OPEN = ("applied", "responded", "interviewing")
# How long after a round a thank-you is still worth sending.
THANKS_DAYS = 7
MAX_WORDS = 160
INSTRUCTIONS = Path(__file__).parent / "outreach_note.md"
ATTEMPTS = 3
TIME_LIMIT_MINUTES = 20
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


def _thanked(at: str, sent: list[Any]) -> bool:
    """Whether a note was logged since the round at `at`: for a later day, or for its day once its time had come."""
    begins = datetime.fromisoformat(at)
    for row in sent:
        logged = datetime.fromisoformat(row["ts"]).astimezone().replace(tzinfo=None)
        named = worksearch._outreach(row["detail"], logged.date())
        day = named[0] if named else logged.date()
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
    recent = [row for row in over if row["kind"] != "take_home" and date.fromisoformat(row["at"][:10]) >= today.date() - timedelta(days=THANKS_DAYS)]
    if recent and not _thanked(recent[-1]["at"], sent):
        return Due("thank_you", recent[-1], f"thank_you:{recent[-1]['id']}:{last}")
    if len(over) < len(rounds):
        return None  # The next conversation is set, so there's nothing to chase.
    waited = (today.date() - local_day(job["applied_at"])).days
    if job["status"] != "applied" or sent or rounds or waited >= cfg["run"]["follow_up_days"]:
        return Due("follow_up", None, f"follow_up::{last}")
    return Due("reach_out", None, f"reach_out::{last}")


def held_back(conn, job, which: Due) -> str:
    """Why the note that's due can't be drafted yet, or ""."""
    missing = no_resume(job)
    if missing:
        return "This job has no application folder with a resume, so there's nothing to write from."
    if which.kind != "thank_you" and job["id"] in possible_replies(conn):
        return "There's mail that may be their reply. Log what it says, or dismiss it, first."
    return ""


# ---- What the user recorded ----

HONORIFICS = r"(?:mr|ms|mrs|miss|mx|dr|prof|professor)\b\.?"
# Words of a role or a group, never of a name: "the Platform Team", "VP Engineering".
ROLE_WORDS = frozenset({
    "and", "at", "ceo", "cfo", "chief", "coo", "cto", "department", "director", "engineer", "engineer's",
    "engineering", "engineers", "for", "founder", "from", "group", "head", "hiring", "hr", "interviewer",
    "interviewers", "lead", "leads", "manager", "officer", "panel", "people", "president", "principal", "recruiter",
    "recruiting", "referral", "senior", "staff", "talent", "team", "the", "vp", "with"})
PARTICLES = frozenset(checks.NAME_PARTICLES)
WORD = re.compile(r"[^\W\d_](?:[\w'’-]*\w)?")


def _names(text: str) -> list[str]:
    """The people named in a line of free text, such as who a round was with: "Dana Okafor, the platform team and Sam"
    names two."""
    found = []
    for part in re.split(r"[,;/&()+\n]|\s[–—-]\s|\band\b", text):
        words = WORD.findall(re.sub(rf"^\s*{HONORIFICS}\s*", "", part, flags=re.I))
        if (1 <= len(words) <= 5 and words[0][0].isupper()
                and all(word[0].isupper() or word.lower() in PARTICLES for word in words)
                and not any(word.lower() in ROLE_WORDS for word in words)):
            found.append(" ".join(words))
    return found


@dataclass(frozen=True)
class Recorded:
    """What the user recorded on the job, for the prompt and for holding the note to."""
    text: str
    names: tuple[str, ...]
    days: tuple[date, ...]
    said: str = ""  # What an interview's notes, or a note logged as sent, say.
    talked: bool = False  # Whether there's been any exchange to speak of.
    company: str = ""
    title: str = ""
    posting: str = ""
    held: frozenset[str] = field(default_factory=frozenset)  # The stems of `said`.


def _day_words(day: date) -> str:
    return f"{day:%A, %B} {day.day}"


def recorded(conn, job, which: Due) -> Recorded:
    """A thank-you is held to its own round; the other two to every round and every note logged as sent."""
    applied = local_day(job["applied_at"])
    lines, names, days, said = [f"- Applied on {_day_words(applied)}."], [], [applied], []
    for person in interviews.people(conn, job["id"]):
        role = interviews.ROLES.get(person["role"], "Other").lower()
        lines.append(f"- Person: {person['name']}" + ("" if role == "other" else f", {role}"))
        names.append(" ".join(WORD.findall(person["name"])))
    rounds = [which.round] if which.round else [row for row in interviews.rounds(conn, job["id"]) if interviews._over(row["at"], _now())]
    for row in rounds:
        day = date.fromisoformat(row["at"][:10])
        lines.append(f"- Interview on {_day_words(day)}: {interviews.label(row, clock=False)}."
                     + (f" The candidate's notes: {' '.join(row['notes'].split())}" if row["notes"] else " No notes."))
        names += _names(row["with_whom"] or "")
        days.append(day)
        said.append(row["notes"] or "")
    for row in _sent(conn, job["id"]):
        logged = local_day(row["ts"])
        found = worksearch._outreach(row["detail"], logged)
        day, words = found if found else (logged, row["detail"])
        lines.append(f"- Already sent on {_day_words(day)}: {' '.join(words.split()) or 'a note'}")
        days.append(day)
        to, _, note = words.partition(". ")
        names += _names(re.sub(r"^to\s+", "", to.rstrip(".")))
        said.append(note)
    notes = "\n".join(said)
    return Recorded("\n".join(lines), tuple(dict.fromkeys(name for name in names if name)), tuple(dict.fromkeys(days)), notes,
                    bool(rounds) or job["status"] != "applied", job["company"], job["title"], job["description"] or "", frozenset(_stems(notes)))


# ---- Holding a note to it ----

# Whom a note may greet with nobody named.
ANYONE = frozenset({
    "acquisition", "afternoon", "again", "all", "and", "both", "committee", "concern", "evening", "everybody",
    "everyone", "folks", "good", "hiring", "interview", "it", "madam", "manager", "managers", "may", "morning", "or",
    "panel", "recruiter", "recruiting", "sir", "talent", "team", "the", "there", "to", "whom"})
GREETING = re.compile(r"^\s*(?:hi|hello|hey|dear|greetings|to|good\s+(?:morning|afternoon|evening))\b[ \t,]*(.*)$", re.I)
# A sentence ends at a stop, a question or a line's end. A list or a quote doesn't end one.
SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
VERB = (r"(?:said|mentioned|told|described|explained|shared|noted|asked|raised|outlined|suggested|recommended|stressed|emphasi[sz]ed"
        r"|covered|discussed|explored|highlighted|brought\s+up|pointed\s+out|touched\s+on|went\s+over|talked\s+about|spoke\s+(?:about|of)"
        r"|chatted\s+about|walked|showed|talked\s+me|offered|promised|agreed|confirmed|assured|invited|encouraged"
        r"|(?:was|were)\s+(?:worried|concerned|impressed|interested|looking|hoping|keen|pleased))")
ALSO = r"(?:\s+(?:also|just|both|all|had|have|kindly|briefly|had\s+also))?"
OBJECT = r"(?:\s+(?:me|us)\b)?(?:\s+(?:through|about|that|on)\b)?"
OTHERS = (r"(?:you|they|he|she|we|(?:the|your|our)\s+(?:hiring\s+manager|interviewers?|recruiter|team|panel|group|manager))")
TALK = r"(?:conversation|discussion|call|chat|talk|interview|meeting)"
# Words that report what someone said, each ending where what they said begins.
REPORTS = re.compile(
    rf"\b(?P<firm>{OTHERS}{ALSO}\s+{VERB}{OBJECT}"
    rf"|(?:our|the|your|this|that|today['’]s)\s+(?:\w+\s+)?{TALK}\s+(?:about|around|regarding|on)(?=\s+(?!(?:mon|tues|wednes|thurs|fri|satur|sun)day))"
    rf"|our\s+(?:\w+\s+)?{TALK}"
    rf"|as\s+(?:discussed|mentioned)"
    rf"|(?:telling|walking|showing)\s+me(?:\s+(?:about|through|how|around))?"
    rf"|(?:sharing|explaining|describing|outlining))\b"
    rf"|\b(?P<soft>(?:hearing|learning|talking|speaking|chatting)\b(?:\s+(?:with|to|from)\s+[\w'’.]+(?:\s+[\w'’.]+)?)?(?:\s+(?:a\s+)?(?:more|bit|little))*"
    rf"\s+(?:about|that)|discussing"
    rf"|(?:great|good|nice|glad|pleased|interested|interesting|excited|helpful|useful)\s+to\s+(?:hear|learn|talk|speak)"
    rf"(?:\s+(?:with|to|from)\s+[\w'’.]+(?:\s+[\w'’.]+)?)?(?:\s+more)?\s+(?:about|that))\b", re.I)
PER, COMMA = re.compile(r"\b(?:per|as)\s+$", re.I), re.compile(r",\s*")
# What's still to come reports nothing: "I look forward to learning more about the team".
AHEAD = re.compile(r"\b(?:forward\s+to|would|could|can|will|hope|hoping|welcome|like\s+to|love\s+to|happy\s+to|if)\b|['’]d\b|['’]ll\b", re.I)
# What someone said ends at a comma or a stop, where the sentence turns to the candidate, or at how it struck them.
TOPIC_END = re.compile(r"[,;:.!?()—–]|\b(?:made|makes|stayed|stuck|reminded|confirmed|convinced)\b|\b(?:I|I['’]\w+|my|myself|me)\b")
ME = re.compile(r"\b(?:I|I['’]\w+|my|mine|myself|me)\b")
# A sentence that opens by saying how the candidate took it is still about what the other said.
LEAD = re.compile(r"^\W*(?:thank\s+you\s+(?:again\s+|so\s+much\s+|very\s+much\s+)?(?:for|to)|thanks\s+(?:again\s+)?(?:for|to)"
                  r"|I\s+(?:really\s+|also\s+|especially\s+)?(?:enjoyed|appreciated|appreciate|liked|loved|valued)|it\s+was|I\s+was)\b", re.I)
PLAIN = frozenset({
    "a", "about", "above", "across", "after", "again", "all", "also", "am", "an", "and", "any", "application", "are",
    "around", "as", "at", "back", "be", "because", "been", "before", "being", "both", "but", "by", "can", "come",
    "company", "could", "day", "days", "detail", "details", "did", "do", "does", "doing", "down", "each", "else",
    "even", "ever", "every", "few", "first", "for", "from", "get", "gets", "give", "given", "go", "goes", "going",
    "good", "great", "had", "has", "have", "having", "he", "help", "helpful", "her", "here", "him", "his", "how", "i",
    "if", "in", "interest", "interested", "interesting", "into", "is", "it", "its", "job", "just", "know", "last",
    "lead", "let", "like", "little", "look", "lot", "made", "make", "makes", "many", "me", "mentioned", "more",
    "most", "much", "my", "need", "needs", "new", "next", "no", "not", "now", "of", "off", "on", "one", "only",
    "open", "opportunity", "or", "other", "our", "out", "over", "own", "part", "people", "place", "plan", "plans",
    "point", "position", "question", "questions", "quite", "rather", "really", "right", "role", "same", "say", "see",
    "she", "should", "so", "some", "something", "still", "such", "take", "team", "than", "thank", "thanks", "that",
    "the", "their", "them", "then", "there", "these", "they", "thing", "things", "think", "this", "those", "through",
    "time", "to", "today", "together", "too", "under", "until", "up", "us", "use", "used", "very", "want", "wants",
    "was", "way", "we", "week", "well", "were", "what", "when", "where", "whether", "which", "while", "who", "why",
    "will", "with", "work", "working", "works", "would", "year", "years", "yes", "yet", "you", "your"})
# Capitalized words that open a sentence and are nobody's name.
NOBODY = frozenset({
    "both", "each", "everybody", "everyone", "he", "here", "i", "interviewer", "it", "let", "manager", "nobody",
    "one", "panel", "posting", "recruiter", "she", "someone", "team", "that", "there", "they", "this", "today",
    "tomorrow", "we", "what", "which", "who", "yesterday", "you"})
PERSON_SAID = re.compile(rf"(?<![\w'’-])([A-Z][\w'’-]*[a-z])(?:\s+and\s+([A-Z][\w'’-]*[a-z]))?{ALSO}\s+{VERB}\b")
# A sentence's first word that names a thing, "Testing" or "Firmware", rather than a person.
A_THING = re.compile(r"(?:ing|ion|ment|ware|ness|ance|ence)$")
PERSON_OWNS = re.compile(r"(?:^|(?<=[.!?]\s)|(?<=\n))([A-Z][\w-]*[a-z])['’]s\b")
PLAIN_TEXT = re.compile(r"^\s*(?:#{1,6} |[-*•] |> )|\*\*|^\s*subject\s*:", re.I | re.M)
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
SUFFIXES = ("ations", "ation", "ings", "ing", "ies", "ed", "es", "er", "ly", "s", "e")


def _stem(word: str) -> str:
    word = re.sub(r"['’]s?$", "", word.lower())
    for suffix in SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            word = word[:-len(suffix)]
            break
    return word[:-1] if len(word) > 3 and word[-1] == word[-2] else word.rstrip("y") if len(word) > 3 else word


def _stems(text: str) -> set[str]:
    return {_stem(word) for word in WORD.findall(text)}


def _name_words(names: tuple[str, ...]) -> set[str]:
    return {word.lower() for name in names for word in name.split()}


def _greeted(text: str) -> tuple[str, int]:
    """Whom the note's first line greets, and how far into the text the greeting runs. ("", 0) when it greets nobody.
    "Hi Dana, thank you for your time" greets Dana, "Hi Dana, Sam and Priya," all three."""
    start = len(text) - len(text.lstrip())
    line = text[start:].partition("\n")[0]
    found = GREETING.match(line)
    if found:
        rest, at = found.group(1), start + found.start(1)
    elif re.fullmatch(r"\s*[A-Z][^.!?]{0,60}[,:—–]\s*", line) and len(line.split()) <= 6:
        rest, at = line, start  # A name alone, "Dana,".
    else:
        return "", 0
    if re.search(r"[,:;!—–-]\s*$", rest) and len(rest.split()) <= 12:
        return rest, at + len(rest)
    end = re.search(r"[,:;!.—–]\s", rest)
    # "Dr. Okafor": an honorific's stop doesn't end it.
    if end and re.search(rf"^{HONORIFICS}$", rest[:end.start() + 1].strip(), re.I):
        end = re.compile(r"[,:;!—–]\s").search(rest)
    cut = end.start() if end else len(rest)
    return rest[:cut], at + cut


def _plural_words(words: list[str]) -> str:
    return "“" + "”, “".join(dict.fromkeys(words)) + "”"


def _reports(text: str) -> list[tuple[int, int, str, bool, bool]]:
    """Each place the note reports what someone said: where what they said starts and ends, its sentence's words, whether
    the words could only be of an exchange that happened, and whether the rest of the sentence keeps to the other side."""
    found = []
    at = 0
    for sentence in SENTENCE.split(text):
        begin = text.index(sentence, at)
        at = begin + len(sentence)
        for match in REPORTS.finditer(sentence):
            if match.lastgroup == "soft" and AHEAD.search(sentence[max(0, match.start() - 60):match.start()]):
                continue
            # "Per our call, the salary is open": what was said comes after the comma.
            per = PER.search(sentence[max(0, match.start() - 5):match.start()]) or match.group(0).lower().startswith("as ")
            comma = COMMA.match(sentence, match.end()) if per else None
            begins = comma.end() if comma else match.end()
            end = TOPIC_END.search(sentence, begins)
            stop = end.start() if end else len(sentence)
            lead = LEAD.match(sentence)
            before = sentence[lead.end() if lead and lead.end() <= match.start() else 0:match.start()]
            theirs = not ME.search(before) and not ME.search(sentence, stop)
            found.append((begin + begins, begin + stop, match.group(0), match.lastgroup == "firm", theirs))
    return found


def record_findings(text: str, known: Recorded) -> tuple[list[str], list[str]]:
    """What a note says of other people, and of what was said, that the user didn't record. The rest is the assay's."""
    errors, warnings = [], []
    names = _name_words(known.names)
    own = names | {word.lower() for word in WORD.findall(f"{known.company} {known.title}")}

    greeted, body_at = _greeted(text)
    honored = re.sub(rf"(?<!\w){HONORIFICS}", " ", greeted, flags=re.I)
    strangers = [word for word in WORD.findall(honored) if word.lower() not in ANYONE | PARTICLES | own]
    body = text[body_at:]
    for match in PERSON_SAID.finditer(body):
        strangers += [word for word in match.groups() if word and word.lower() not in NOBODY | own and not A_THING.search(word)]
    for match in PERSON_OWNS.finditer(body):
        if match.group(1).lower() not in NOBODY | own | {day.lower() for day in DAYS}:
            strangers.append(match.group(1))
    if strangers:
        errors.append(f"Note names {_plural_words(strangers)}, who isn't among the people recorded on this job. Name only someone "
                      "the record names, or greet “Hiring Manager”.")

    recorded_days = {f"{day:%A}" for day in known.days}
    wrong = [day for day in DAYS if re.search(rf"\b{day}s?\b", text) and day not in recorded_days
             and not re.search(rf"\b{day}s?\b", known.said, re.I)]
    if wrong:
        errors.append(f"Note names {_plural_words(wrong)}, which isn't a day on record for this job. Leave the day out, or use the record's.")

    if re.search(r"\byesterday\b|\blast\s+night\b", text, re.I):
        errors.append("Note says “yesterday”, which is wrong if it's sent a day later. Name the day.")

    allowed = _stems(f"{known.company} {known.title} {' '.join(known.names)} {' '.join(DAYS)}") | {_stem(word) for word in PLAIN}
    allowed |= {_stem(f"{day:%B}") for day in known.days}
    for start, stop, phrase, firm, _theirs in _reports(text):
        topic = [word for word in WORD.findall(text[start:stop]) if word.lower() not in PLAIN and _stem(word) not in allowed]
        if not known.talked:
            if firm:
                errors.append(f"Note says “{phrase}”, but nothing is recorded as said between you yet. Leave it out.")
                continue
            topic = [word for word in topic if _stem(word) not in _stems(known.posting)]
        missing = [word for word in topic if _stem(word) not in known.held]
        if missing and len(missing) * 2 >= len(topic):
            errors.append(f"Note says “{' '.join(f'{phrase} {text[start:stop]}'.split())[:120]}”, which isn't in your notes from it "
                          f"({_plural_words(missing[:6])}). Say only what the notes hold, in their words, or leave it out.")
        elif missing:
            warnings.append(f"Says it covered {_plural_words(missing[:6])}, which isn't in your notes from it. Take it out if it's wrong.")
    return list(dict.fromkeys(errors)), list(dict.fromkeys(warnings))


def _day_pattern(day: date) -> re.Pattern[str]:
    """The ways a note writes a recorded day: "Tuesday, December 15th", "Dec. 15, 2026"."""
    return re.compile(rf"\b(?:{day:%A},?\s+)?(?:{day:%B}|{day:%b}\.?)\s+{day.day}(?:st|nd|rd|th)?\b(?:,?\s+{day.year}\b)?(?!\s*%|[\d,.]*\d)", re.I)


def for_the_assay(text: str, known: Recorded) -> tuple[str, list[str]]:
    """The note as the assay reads it, with what the record vouches for set aside, and the terms that were. That's the
    greeting; a recorded name, whole, or alone where the posting doesn't use the word too, since "Swift" may be both; a
    recorded day; and a term from the interview's notes, only as what the other side said, in a sentence that says
    nothing of the candidate. Never a number."""
    terms: list[str] = []
    # Last to first, so an earlier place stays where it was found.
    for start, stop, _phrase, _firm, theirs in sorted(_reports(text), reverse=True):
        if not theirs:
            continue
        said = {word.lower() for word in WORD.findall(known.said)}

        def aside(word: re.Match[str], said: set[str] = said) -> str:
            if word.group(0).lower() not in said or word.group(0).islower() or word.group(0).lower() in checks.ORDINARY_CAPS:
                return word.group(0)
            terms.append(word.group(0))
            return "that"
        text = text[:start] + WORD.sub(aside, text[start:stop]) + text[stop:]
    _, body_at = _greeted(text)
    text = text[body_at:].lstrip(" \t,:;!—–-")
    for name in sorted(known.names, key=len, reverse=True):
        words = name.split()
        whole = r"\s+".join(re.escape(word) for word in words)
        text = re.sub(rf"(?<!\w)(?:{HONORIFICS}\s*)?{whole}(?:['’]s)?(?!\w)", "they", text, flags=re.I) if len(words) > 1 else text
        text = re.sub(rf"(?<!\w)(?i:{HONORIFICS})\s*{re.escape(words[-1])}(?:['’]s)?(?!\w)", "they", text)
        if words[0].lower() not in {word.lower() for word in WORD.findall(known.posting)}:
            text = re.sub(rf"(?<!\w){re.escape(words[0])}(?:['’]s)?(?!\w)", "they", text)
    for day in known.days:
        text = _day_pattern(day).sub("then", text)
    return text, list(dict.fromkeys(reversed(terms)))


def check(text: str, known: Recorded, job, cfg: dict[str, Any], sources: str, record: str | None, posting: str,
          called: bool = False) -> tuple[list[str], list[str]]:
    """What blocks a note, and what's worth a look in one that passes."""
    shown = checks.printed(text).strip()
    if not shown:
        return ["Note is empty."], []
    long = [error.replace("Answer", "Note", 1) for error in answers.limit_errors(shown, {"words": MAX_WORDS})]
    if len(shown) > MAX_WORDS * 20:
        return long or ["Note is far too long. Shorten it."], []  # Not a note, so there's nothing in it to judge.
    errors, warnings = record_findings(shown, known)
    if PLAIN_TEXT.search(shown):
        errors.append("Note has a heading, a bullet, bold or a subject line. Write plain text to paste into an email.")
    errors += long
    signed = checks.signature_error(shown, str(cfg["candidate"]["name"]), "Note")
    if signed:
        errors.append(signed)
    read, terms = for_the_assay(text, known)
    # The note as written for "Do not use" and "Unsupported", which nothing on record sets aside, then the rest of it
    # with the record's own words out.
    whole = checks.matchable(shown)
    for pattern, where in checks.blocked_patterns(cfg):
        match = re.search(pattern, whole, re.I)
        if match:
            errors.append(checks.confidential("Note", match, where))
    guard = cfg["guard"]
    errors += checks._unsupported(whole, guard["unsupported"], checks.disclaimer_patterns(guard), "Note")[0]
    more, worth = checks.check_text(read, "answer", cfg, sources, job["company"], job["title"], posting=posting, record=record)
    errors += [re.sub(r"^Answer\b", "Note", error) for error in more]
    warnings += [re.sub(r"^Answer\b", "Note", warning) for warning in worth]
    if terms:
        warnings.append(f"Names {', '.join(terms)} from your interview notes, which your fact bank doesn't hold. Make sure it doesn't read as yours.")
    if not called:
        warnings += checks.review_use_warnings({"Note": text}, cfg)
    return list(dict.fromkeys(errors)), list(dict.fromkeys(warnings))


# ---- The run ----

def states(conn) -> dict[int, dict[str, Any]]:
    return claude_code.latest(conn, STATE_NAMES, STALE_MINUTES, "The run stopped without finishing, so no new note was kept.")


def refusal(conn, job) -> str | None:
    if IS_EXAMPLE:
        return "The demo doesn't run Claude. In your own workspace, this drafts the note and checks it."
    which = due(conn, job, load_config())
    if which is None:
        return ("A note is drafted for an application you've sent and are waiting to hear on, or after an interview, and "
                "not while the next interview is still to come.")
    if states(conn).get(job["id"], {}).get("state") == "running":
        return "A note for this job is already being drafted."
    return held_back(conn, job, which) or None


def begin(conn, job_id: int) -> None:
    claude_code.claim(conn, job_id, refusal, STARTED)


def start(conn, job_id: int) -> None:
    claude_code.start_run(conn, job_id, "note", refusal=refusal, begin=begin, failed=FAILED, find=find_claude, cwd=ROOT,
                          cannot="the note can't be drafted", name="drafting the note")


def prompt(job, folder: str, which: Due, known: Recorded, feedback: str = "", last: str = "", cfg: dict[str, Any] | None = None) -> str:
    text = INSTRUCTIONS.read_text(encoding="utf-8")
    text += claude_code.files_section(ROOT, folder, ("resume.md", "cover-letter.md", "notes.md"))
    text += "\n" + claude_code.file_block(RECORD, known.text, untrusted="notes")
    text += claude_code.job_line(job)
    posting = job["description"] or checks.saved_posting(ROOT / folder)
    text += aiusage.prompt_section(cfg, aiusage.asked_for(f"{job['title']}\n{posting}"), root=ROOT)
    text += f"\n## The note to write\n\nToday is {_day_words(_now().date())}. Write {KINDS[which.kind]}"
    text += f" for the interview on {_day_words(date.fromisoformat(which.round['at'][:10]))}.\n" if which.round else ".\n"
    if feedback and last:
        text += f"\nThe fact checker blocked your last note. Fix it:\n{claude_code.quoted(feedback)}\n\n"
        text += claude_code.file_block(BLOCK, last, untrusted="draft")
    elif feedback:
        text += f"\nYour last answer couldn't be used:\n{feedback}\n"
    return text + claude_code.hand_back(BLOCK).replace("The whole file, as Markdown, with no code fence around it.", "The note, as plain text.")


def _write(conn, cfg: dict[str, Any], job_id: int, claude: str) -> str:
    """Ask until a note passes, then keep it. Returns Claude's one sentence."""
    deadline = time.monotonic() + TIME_LIMIT_MINUTES * 60
    job = get_job(conn, job_id)
    which = due(conn, job, cfg)
    folder = job["app_folder"]
    feedback = last = ""
    for _ in range(ATTEMPTS):
        if which is None:
            break
        known = recorded(conn, job, which)
        posting = job["description"] or checks.saved_posting(ROOT / folder)
        called = checks.review_called_for(job["title"], posting)
        sources, record, prints = checks._sealed_sources(cfg, ai=called)
        answer = claude_code.ask(conn, job_id, USAGE, claude_code.command(claude, [], cfg), prompt(job, folder, which, known, feedback, last, cfg),
                                 ROOT, deadline - time.monotonic(), TIME_LIMIT_MINUTES)
        # A note logged as sent, a reply or a rejection while it was written makes this the wrong note.
        job = get_job(conn, job_id)
        before, which = which, due(conn, job, cfg)
        if which is None or which.key != before.key:
            raise ClaudeFailed("This job moved on while the note was being drafted, so it wasn't kept.")
        try:
            found, summary = claude_code.documents(answer, BLOCK)
        except NoDocument:
            claude_code.mark_failed(conn, answer)
            feedback, last = f"- Your answer had no {BLOCK} block. Hand the note back as the end of these instructions says.", ""
            continue
        last = found[BLOCK]
        errors, warnings = check(last, recorded(conn, job, which), job, cfg, sources, record, posting, called)
        if not errors:
            data = {"about": which.key, "text": checks.printed(last).strip(), "warnings": warnings, "checked_sources": prints, "at": now()}
            (ROOT / folder / DATA).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
            return summary
        feedback = "\n".join(f"- {error}" for error in errors)
    if feedback and not last:
        raise ClaudeFailed(f"Claude handed no note back, {ATTEMPTS} times.")
    raise ClaudeFailed(f"No note passed the assay in {ATTEMPTS} tries. The last was blocked for:\n{feedback}")


def run(conn, cfg: dict[str, Any], job_id: int, claude: str | None = None) -> bool:
    """Draft the note. A failure leaves an earlier one that passed. Returns whether it worked."""
    try:
        job = get_job(conn, job_id)
        write_posting(ROOT / job["app_folder"], job, overwrite=False)
        claude = claude or find_claude()
        if not claude:
            raise ClaudeFailed("Claude Code wasn't found on this PC.")
        summary = _write(conn, cfg, job_id, claude)
    except Exception as err:  # Anything uncaught would leave the panel saying "drafting" until the run counts as dead.
        conn.rollback()
        log_event(conn, job_id, FAILED, f"{err}"[:1500])
        conn.commit()
        return False
    log_event(conn, job_id, DONE, summary[:500] or "Drafted the note.")
    conn.commit()
    return True


# ---- What the panel shows ----

def load(folder: Path) -> dict[str, Any]:
    try:
        data = json.loads((folder / DATA).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    good = isinstance(data, dict) and all(isinstance(data.get(key), str) for key in ("about", "text", "at"))
    return data if good else {}


def panel(conn, job, cfg: dict[str, Any]) -> dict[str, Any] | None:
    """The note this job is due, None when it's due none: its kind, why it can't be drafted yet, its run, and the draft
    that passed. A draft for another round, or from before a note was logged as sent, isn't this one, and one whose
    sources or people have changed since says so rather than showing."""
    which = due(conn, job, cfg)
    if which is None:
        return None
    ran = states(conn).get(job["id"])
    sent = _sent(conn, job["id"])
    if ran and ran["state"] != "running" and sent and sent[-1]["ts"] > ran["at"]:
        ran = None  # What it said was of the note before the one logged since.
    found: dict[str, Any] = {"kind": which.kind, "blocked": held_back(conn, job, which), "run": ran, "text": "", "warnings": [], "stale": "", "at": ""}
    data = load(ROOT / job["app_folder"]) if job["app_folder"] else {}
    if data.get("about") != which.key:
        return found
    changed = checks.sources_changed(cfg, data.get("checked_sources"))
    errors, _ = record_findings(data["text"], recorded(conn, job, which))
    if changed:
        return {**found, "stale": f"{', '.join(changed)} changed since the last note was checked. Draft it again."}
    if errors:
        return {**found, "stale": f"What you recorded on this job changed since the last note was checked. {errors[0]}"}
    return {**found, "text": data["text"], "warnings": data.get("warnings") or [], "at": data["at"]}
