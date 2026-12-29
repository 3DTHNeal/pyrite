"""What a posting seems to say about when it closes, where deadline.py reads no closing date in it.

There's no end to the ways to give one: "were due by", "final filing date", "email your resume by". So where no date is
read, a day in a sentence about applying, or about the opening being closed or filled, is shown with that sentence, and
said to be one to check. So is a sentence that says the opening is filled, withdrawn or taking no more. It's only shown.
Nothing here leaves a job out, passes on it, or orders one before another.
"""
import re
from collections.abc import Iterator
from datetime import date, timedelta
from functools import lru_cache
from typing import Any

from . import deadline, nearby
from .util import PER_POSTING, FileStamp

PASSED, AHEAD, NO_DAY, CLOSED = "passed", "ahead", "no_day", "closed"
_SAID = 240  # How much of its sentence is shown.

_APPLYING = (r"(?:appl(?:y|ies|ying|ied)|applicants?|applications?|candidates?|candidac(?:y|ies)|CVs?|r[eé]sum[eé]s?|cover letters?|submissions?"
             r"|(?:e-?mail|write|send|reach|contact|message|call|reply|respond|get back) (?:to )?(?:us|me|them|your|it|[A-Z]\w+)|get (?:yours"
             r"|it) in|(?:get|be|keep) in touch"
             r"|(?:materials|paperwork|packets?|forms?|documents?) (?:to us |in |in hand )?(?:by|until|till|before|no later)"
             r"|interested (?:persons|people|parties)|hear from you|be considered|file (?:by|before|no later)|postmarked|(?:letters?"
             r"|expressions?) of interest)")
_OPENING = (r"(?:positions?|roles?|jobs?|openings?|vacanc(?:y|ies)|postings?|posts?|requisitions?|reqs?|listings?|hiring|recruitment|recruiting|search|seats?"
            r"|spots?|intake|ads?|advert\w*|opportunit(?:y|ies)|competition|announcement|bids?|portal|link|inbox)")
_ENDS = (r"(?:clos(?:e|es|ed|ing|ure)|cut-?off|deadlines?|due|filing|submi(?:t|ts|tted)|filled|(?:turned|handed|turn|hand) in|last (?:day|date)"
         r"|final (?:day|date)"
         r"|no later than|accepted (?:to|by|until|till|through)|cancell?ed|withdrawn|expir(?:e|es|ed|y|ation)|hired|no longer|not (?:accept"
         r"|tak)ing|ends?|ended|stopp?(?:s|ed|ing)?|window"
         r"|end date|taken down|pulled|removed|(?:open|good) (?:until|till|through|thru)|(?:posting|advertising|open) (?:period|dates)|period of posting"
         r"|(?:candidates?|finalists?|applicants?) (?:has been |have been |was |were )?(?:selected|chosen)|on hold|paused"
         r"|stop|shuts?|locks?|quits?|wrap(?:s|ped|ping)? up|(?:comes?|came|taken|going) down|(?:be|stays?|keep\w*)\b[^.;\n]{0,20}? up (?:until"
         r"|till|through|thru)"
         r"|at the latest)")
_ABOUT_APPLYING, _ABOUT_OPENING, _ENDING = (re.compile(rf"\b{words}\b", re.I) for words in (_APPLYING, _OPENING, _ENDS))
# Words that are a label for the last day by themselves, in a sentence that names no job: "The new deadline is January 5 at noon".
_LAST_DAY = re.compile(r"^\W*open (?:until|till|through|thru|to)\b|\b(?:deadline|cut-?off|closing|filing|due|last (?:day|date)|final (?:day|date)"
                       r"|no later than|(?:turned|handed) in"
                       r"|expir(?:es|y|ation))\b", re.I)
# What only somebody applying hands over, or where they do it. A day gone by beside one of these is worth a look, whatever's said of it.
_HANDED_IN = re.compile(r"\b(?:appl(?:y|ies|ying)|applications?|submissions?|your (?:\w+ )?(?:materials|packets?|paperwork|forms?|letters?)|CVs?"
                        r"|r[eé]sum[eé]s?|cover letters?|interested|interest"
                        r"|(?:job|this|the|our) (?:ads?|posting|listing|advert\w*|announcement|portal|link|inbox))\b", re.I)
_A_CLAUSE = re.compile(r";|\b(?:so|but|and (?:we|you|I|he|she|they|it|needs?|is|are|has|have|wants?))\b")
_THIS_JOB = re.compile(r"\bthis (?:job|position|role|opening|seat|vacancy|one)\b", re.I)
_STOPS = re.compile(r"\b(?:clos(?:e|es|ing)|stop(?:s|ping)?|shuts?|locks?|ends?|(?:comes?|going) down|deadline|cut-?off)\b", re.I)
_WORD = re.compile(r"[^\W\d_]{2,}")
_SHORT = 12  # How many words such a sentence has besides its date, at most.
_SMALL = (r"(?:\s+(?:on|at|the|of|in|about|around|approximately|a|an|our|this|week|date|is|was|are|were|be|will|to|by|for|work|early|late|mid"
         r"|before|\w+day),?)")
# What says a day beside applying is something else's, right before it: "Reviews begin", "Posted", "Applications open".
_ELSES_DAY = re.compile(
    rf"\b(?:start(?:s|ed|ing)?|begin(?:s|ning)?|began|from|est\.?|created|revised|issued|opened|opens?|launch\w*"
    rf"|founded|established|effective|born|dated|employed|hired|interview\w*|review\w*|orientation|training|class(?:es)?|fairs?|event|webinar"
    rf"|sessions?|open house"
    rf"|signed|approved|acquired|raised|announced|joined|held|scheduled|place|notified|hear(?: from us| back)?(?! from you)|decisions?|not before"
    rf"|no earlier than|on or after"
    rf"|tours?|visit(?: us)?|meet(?: us)?|available|onsite|shifts?|season|graduat\w+){_SMALL}{{0,4}}[\s:,(–—-]*$"
    r"|\b(?:notif\w+|hear(?! from you)|let|decid\w+)(?:\s+[\w'’]+){0,4}\s+(?:by|on|before)\s+(?:the\s+)?$", re.I)
_DATED = re.compile(rf"\b(?:posted|published|written|listed|updated?|advertised|as of|since){_SMALL}{{0,3}}[\s:,(–—-]*$", re.I)
_CLOSED = re.compile(r"\b(?:no longer|not (?:accept|tak)ing|closed|(?<!when )(?<!once )(?<!until )filled|cancell?ed|withdrawn|removed|taken down"
                     r"|done|finished"
                     r"|ended|stopp?ed"
                     r"|paused|on hold)\b", re.I)
_SO_FAR = re.compile(r"\b(?:received|in hand|on file|we have|taken|got)\s+as of\s+$", re.I)
_JOINS = re.compile(r"[\s,]*(?:or|and|&|,|to|through|[-–—])\s*(?:on\s+)?(?:the\s+)?", re.I)
_ELSES_AFTER = re.compile(r"^[\s,)]*(?:(?:job|career|hiring) (?:fair|event)|open house|start(?: date)?|interviews?|orientation|class|event|webinar)\b", re.I)
_AFTER = re.compile(rf"\b(?:after){_SMALL}{{0,3}}[\s:,(]*$", re.I)
_OVER = re.compile(r"\b(?:not?|never|cannot|no longer|closed|filled|hired|cancell?ed|withdrawn|ended|stopp?ed|paused|late|too)\b|n['’]t\b", re.I)
# Sentences whose dates are never about when a job closes: what the company did, what the job's work is, days off and dates of birth.
_ELSE = re.compile(
    r"\bclosed (?:on |from )?[A-Z][a-z]+\.? \d{1,2} ?(?:to|through|and|[-–])|\b(?:series [a-f]\b|seed round|funding|funded|revenue|acqui\w+"
    r"|merger|ipo|sec filing|10-[kq]|patents?|lawsuits?|holidays?|(?:buildings?|shops?"
    r"|offices?|plants?|schools?|sites?)\b[^.;\n]{0,20}?\bclosed|closed for (?!appl)|t(?:ook|akes?) effect"
    r"|store|tax(?:es)?|enrol(?:l)?ment|benefits?|vaccin\w*|graduat\w+|degree|born|birth|bonus(?:es)?|grants?|scholarships?|permits?|licen[cs]es?|laws?"
    r"|regulations?|policy|contract (?:ends?|expires?|runs)|fiscal|quarter|invoices?|reports?|elections?|projects?|customers?|clients?|products?|members"
    r"|deals?|transactions?|transition|deadlines? for (?:our|the) (?!appl|post|pos|job|role|vac|open)|deadline[- ]driven|copyright|closing costs?"
    r"|shift bids?|(?:each|every) year|annual(?:ly)?|(?:may|can) (?:re-?apply|apply again)"
    r"|licensure|need not|(?:have|has) re-?opened|thanksgiving|(?:we|offices?) (?:will be|are) closed|(?:first|initial) review|^\W*our 20\d\d"
    r"|union (?:vote|election)|(?:be|are|turn(?:ed)?) (?:at least |over )?(?:1[4-8]|21)\b"
    r"|migrat\w+|releas\w+|shipped|version|tickets?|performances?|(?<!hiring )season|exhibit\w*|festival)\b", re.I)
# A job that ends on a day, rather than the time to apply for it.
_A_TERM = re.compile(r"\b(?:seasonal|temporary|temp|assignment|contract|internship|co-?op|term|funded)\b[^.;\n]{0,40}?\b(?:end(?:s|ing)?|through|thru|until"
                     r"|till|runs|lasts)\b", re.I)
# A time of day between "by" and its day: "by midnight on Sunday, January 24".
_HOUR = (r"(?:\d{1,2}(?:[:.]\d\d)?\s?[ap]\.?m\.?|\d{1,2}:\d\d(?: h(?:ou)?rs)?|(?:\d{1,2} |1[0-2]:00 )?(?:midnight|noon)|\d{1,2} o['’]clock"
         r"|(?:the )?(?:close|end) of "
         r"(?:the )?(?:business|day)|cob|eod)")
# What stands right before a day still to come that's the last to apply.
_BY = re.compile(
    rf"\b(?:by|before|until|till?|through|thru|to|than|deadlines?|due|clos(?:es?|ing|ed)|cut-?off|last (?:day|date)|final (?:\w+ )?(?:day|date)|end(?:s|ing)?"
    rf"|expir(?:es|y|ation)){_SMALL}{{0,4}}(?:\s+{_HOUR})?(?:\s*[A-Z]{{2,4}})?{_SMALL}{{0,2}}[\s:,(–—-]*$", re.I)
_IS_LAST = re.compile(r"^[\s,)]*(?:(?:is|will be|was)\s+)?(?:the\s+|our\s+)?(?:deadline|cut-?off|last (?:day|date)|final (?:day|date)|closing)\b", re.I)
_NAMED_LAST = re.compile(r"\b(?:deadline|cut-?off|(?:last|final|closing) (?:day|date))\b[^.;\n]{0,50}?(?:\bis|\bwill be|:)\s*(?:\w+day,?\s+)?$", re.I)
# When it closes in words that name no day: "Applications close this Friday", "Apply by the end of the month".
_WHEN = (r"(?:(?:this|next|on|the (?:first|second|third|fourth|last))?\s*(?:mon|tues|wednes|thurs|fri|satur|sun)day\b|tomorrow\b|tonight\b"
         r"|(?:the )?(?:end|middle|close) of (?:the |this |next )?(?:week|month|year|business (?:today|tomorrow)|(?:jan|feb|mar|apr|may|jun|jul"
         r"|aug|sep|oct|nov|dec)[a-z]*)\b"
         r"|(?:early|mid|late)[- ](?:next )?(?:month|(?:jan|feb|mar|apr|may|june?|july?|aug|sep|oct|nov|dec)[a-z]*)\b|(?:in )?(?:\d{1,2}|one|two"
         r"|three|four|ten) (?:days|weeks?)\b"
         r"|(?:christmas|thanksgiving|new year|easter|labor day|memorial day)\b)")
_IN_WORDS = re.compile(
    rf"(?:\bapply (?:by|before)|\bapplications? (?:(?:will |must be |are |is )?(?:clos(?:es?|ing)|due|accepted until|received by|in by))(?: on| by)?"
    rf"|\b(?:closing date|application deadline|deadline (?:to apply|for applications?))(?:\s+is|\s*:)?)\s+(?:the )?{_WHEN}", re.I)
# The opening said to be gone, with no day: "All positions have been filled", "No longer accepting applications", "WITHDRAWN".
_THE_OPENING = r"(?:positions?|roles?|jobs?|openings?|vacanc(?:y|ies)|postings?|requisitions?|reqs?|listings?|recruitment|competition|search|seats?|spots?)"
_NOW_CLOSED = re.compile(
    rf"\b(?:this|the|these|all|our|both) (?:[\w-]+ ){{0,3}}?{_THE_OPENING} (?:(?:is|are|was|were|has|have) )?(?:now |since |already |all )?(?:been )?"
    r"(?:filled|withdrawn|closed|cancell?ed|no longer (?:open|available|active|vacant))\b(?!\s+(?:by|with|through|via|to|on|from|in|for)\b)"
    rf"|^\W*(?:(?:status|update|note)\W+)?(?:(?:this )?{_THE_OPENING} (?:is |has been )?(?:now )?)?(?:filled|withdrawn|cancell?ed|closed)\W*$"
    rf"|\bno longer (?:accept|tak|review|consider)ing (?:any |new |more |further |online )*(?:applications?|applicants|candidates|r[eé]sum[eé]s"
    rf"|submissions)\b"
    rf"|\b(?:applications?|r[eé]sum[eé]s) (?:is|are) no longer (?:being )?(?:accepted|taken)\b|\bno longer (?:hiring|recruiting) for (?:this|the)\b", re.I)
# What makes that something else: a thing that may come, only some of the ways to apply, or a job that's open all the same.
_NOT_CLOSED = re.compile(
    r"\b(?:until|once|when(?:ever)?|if|unless|after|before|as soon as|may|might|could|can|will|would|should|or|not(?! accept)|never|agenc(?:y"
    r"|ies)|third[- ]part\w+"
    r"|recruiters|vendors|paper|e-?mail(?:ed)?|fax\w*|mail(?:ed)?|walk-?ins?|by phone|in person|incomplete|late|but|except|remaining|other|still|now hiring"
    r"|previous\w*|last year|re-?open\w*|internal\w*|how (?:many|fast)|time|days|quickly|customers?|clients?)\b|n['’]t\b|\?|\d", re.I)
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec", "mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _sentences(text: str) -> Iterator[tuple[int, str]]:
    """Each sentence or line with where it starts. A line that is little but a date is read with the line above it, its label, and
    an answer with its question."""
    since, above = 0, 0
    for end in (*(found.end() for found in deadline._SENTENCE_END.finditer(text)), len(text)):
        said = text[since:end]
        if said.strip():
            bare = all(word.lower()[:3] in _MONTHS for word in _WORD.findall(said)) and any(letter.isdigit() for letter in said) and since - above < 80
            asks = text[above:since].rstrip().endswith("?") and since - above < 80  # "Applying? Do it by January 5."
            yield (above, text[above:end]) if bare or asks else (since, said)
            above = since
        since = end


# "Apply before 01/20": a month and a day alone in numbers, only right after a word for a last day, since 9/80 is a week's shifts.
_BY_NUMBERS = re.compile(r"\b(?:by|before|until|till?|through|thru|no later than|due"
                         r"|closes?)\s+(?:on\s+)?(?:\w+day,?\s+)?(\d{1,2})/(\d{1,2})\b(?![/\d%]|\.\d)", re.I)


def _in_numbers(said: str, by_day: bool, today: date) -> Iterator[tuple[int, int, date]]:
    """Each such day, in the year that puts it nearest today, with where it starts and ends."""
    for found in _BY_NUMBERS.finditer(said):
        month, day = (int(found[2]), int(found[1])) if by_day else (int(found[1]), int(found[2]))
        near = []
        for year in (today.year - 1, today.year, today.year + 1):
            try:
                near.append(date(year, month, day))
            except ValueError:
                continue
        if near:
            yield found.start(1), found.end(2), min(near, key=lambda when: abs((when - today).days))


def _about(said: str, dated: str) -> bool:
    """Whether a sentence is about applying, or about the opening being closed or filled."""
    if _ELSE.search(said):
        return False
    if _ABOUT_APPLYING.search(said) or (_HANDED_IN.search(said) or _THIS_JOB.search(said)) and _BY.search(said[:said.find(dated)]):
        return not (_THIS_JOB.search(said) and _A_TERM.search(said) and not _ABOUT_APPLYING.search(said))
    if not _ENDING.search(said) and not _HANDED_IN.search(said) or _A_TERM.search(said):
        return False
    count = len(_WORD.findall(said.replace(dated, " ")))
    if _ABOUT_OPENING.search(said) or count <= 3 or (count <= 6 and _CLOSED.search(said)):
        return True
    return count <= _SHORT and _LAST_DAY.search(said) is not None


def _somebody_elses(before: str, after: str, said: str) -> bool:
    """Whether the words beside a day give it to something other than the last day to apply."""
    if _ELSES_DAY.search(before) or _ELSES_AFTER.match(after):
        return True
    return bool(_DATED.search(before)) and not _CLOSED.search(said) and not _SO_FAR.search(before) or bool(_AFTER.search(before)) and not _OVER.search(said)


@lru_cache(maxsize=PER_POSTING)
def _read(text: str, today: date, place: str, _places: FileStamp, yours: tuple[str, ...], link: str, title: str) -> tuple[str, date | None, str]:
    """How the posting's last such day stands (PASSED, AHEAD, NO_DAY or CLOSED, or "" for none), that day, and its sentence."""
    by_day = deadline.day_first(text, place, yours, link)

    def theirs(said: str, start: int, end: int) -> bool:
        """Whether its sentence gives a day only to people who work there already, or to a referral bonus."""
        after = said[end:]
        if later := sorted([*deadline._dates(after, by_day), *deadline._guessed(after, today)]):
            after = deadline._NEW_CLAUSE.split(after[:later[0][0]])[0].partition(";")[0]
        return bool(deadline._given_to_others(said[:start], said[start:end], after, lambda: deadline._an_internship(title, text)))

    gone: tuple[date, str] | None = None
    ahead: tuple[date, str] | None = None
    words = closed = ""
    for _start, said in _sentences(text):
        if len(said) > 600:
            continue
        if not closed and _NOW_CLOSED.search(said) and not _NOT_CLOSED.search(said):
            closed = said
        if not words and _IN_WORDS.search(said) and not _ELSE.search(said):
            words = said
        if not any(letter.isdigit() for letter in said):
            continue
        last, elses = 0, False
        for start, end, day in sorted([*deadline._dates(said, by_day), *deadline._guessed(said, today), *_in_numbers(said, by_day, today)]):
            before, after = said[max(0, start - 80):start], said[end:end + 60]
            clause = _A_CLAUSE.split(said[:start])[-1] + _A_CLAUSE.split(said[end:])[0]
            elses = (elses and last > 0 and _JOINS.fullmatch(said, last, start) is not None) or _somebody_elses(before, after, said)
            last = end
            if elses and re.search(r"\bfrom\s+$", before, re.I):
                elses = False  # "From December 1 to January 5" ends on the second.
                continue
            if elses or not _about(said, said[start:end]) or theirs(said, start, end):
                continue
            if day >= today and deadline.comes_before(said[:end], said[end:]):
                day -= timedelta(days=1)
            last_day = _BY.search(before) or _AFTER.search(before) or _NAMED_LAST.search(before) or _IS_LAST.match(after)
            if day < today and (last_day or _ENDING.search(said) or _HANDED_IN.search(clause)):
                gone = max(gone or (day, said), (day, said), key=lambda each: each[0])
            elif day >= today and (last_day or _STOPS.search(before)):
                ahead = min(ahead or (day, said), (day, said), key=lambda each: each[0])
    if closed and not gone:
        return CLOSED, None, closed
    if ahead:
        return AHEAD, *ahead
    if gone:
        return PASSED, *gone
    return (NO_DAY, None, words) if words else ("", None, "")


def for_job(job: dict[str, Any], found: dict[str, Any], today: date, places: tuple[str, ...] = ()) -> dict[str, str] | None:
    """What to show of a job whose closing date nothing gives (`found`, from deadline.for_stored): `how` it stands, the sentence it's
    `said` in, that in `short` for a mark, and as a whole line, `text`. None where there's nothing to say, or there's a date
    and no word that the opening is gone."""
    text = job.get("description") or ""
    if job.get("board_closes_on") == "":  # Its board has taken the date in the kept text back since.
        text = job.get("board_text") or ""
    how, day, said = _read(text, today, job.get("location") or "", nearby._stamp("place"), places, job.get("url") or "", job.get("title") or "")
    if not how or (found.get("deadline") and (how != CLOSED or (found.get("days_to_deadline") or 0) < 0)):
        return None
    label = "" if day is None else f"{deadline.label(day.isoformat())}, {day.year}" if abs((day - today).days) > 300 else deadline.label(day.isoformat())
    said = " ".join(said.split())
    if len(said) > _SAID:
        said = said[:_SAID].rsplit(" ", 1)[0] + "…"
    short, what = {PASSED: (f"Has a date that's passed ({label})", "check it's still open."), AHEAD: (f"May close {label}", "check the posting."),
                   CLOSED: ("May be closed", "check it's still open."), NO_DAY: ("Closing day not read", "the posting says when, in words that"
                       " name no day.")}[how]
    return {"how": how, "said": said, "short": short, "text": f"{short}: {what} “{said}”"}
