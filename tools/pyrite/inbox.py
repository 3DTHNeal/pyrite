"""Spot possible replies to your applications in Gmail, over read-only IMAP.

This only ever notes that a reply might have come. It records the sender, subject
and date on the job's timeline and never changes a status, so a false match can't
touch the response rate. You confirm on the dashboard.

Mailboxes are opened with EXAMINE and read with BODY.PEEK, so nothing is marked
read. Headers come first, and only a message that matches one of your applications
has its text read, so the dashboard can show its start and say whether it looks
like a rejection, a receipt or a response. Everything a sender wrote is made plain
text by `mailtext` before it's kept, shown as text only, and cleared after a while.
"""
import dataclasses
import email
import email.policy
import getpass
import hashlib
import imaplib
import io
import json
import os
import re
import sqlite3
import ssl
import subprocess
import unicodedata
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from email.headerregistry import Address
from email.utils import parsedate_to_datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import urlparse

from . import deadline, hosts, interviews, mailtext, net, offers
from .hosts import within as _within
from .outcomes import company_key
from .sources import strip_invisible
from .store import (
    ACTIVE,
    CAME_BEFORE,
    MAY_BE_ABOUT,
    READ_AS_RECEIPT,
    REPLY_DETECTED,
    SENT,
    SETTLES_NOTHING,
    STATUSES,
    day_applied,
    day_of,
    get_meta,
    local_day,
    log_event,
    mail_read_back,
    mail_was_read_back,
    now,
    set_meta,
    taken_back,
)
from .util import employer_key

# The dashboard runs under pythonw, with no console of its own, so a console program it starts would open a window
# of its own unless told not to.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

CREDENTIALS_PATH = Path.home() / ".config" / "pyrite" / "imap.env"
SOURCE_KEY = "inbox:imap"
DEFAULT_HOST = "imap.gmail.com"
# All Mail, so a reply you read and archived before the morning scan still counts.
DEFAULT_FOLDER = "[Gmail]/All Mail"
FALLBACK_FOLDER = "INBOX"
# The folders the last good check read, for Settings › Mail to show.
FOLDER_META = "inbox_folders"
# What the last good check read: the mail among it that it left out as receipts and the like, which would be read again at
# every check, and where it stopped (`Place`).
READ_META = "inbox_read"
TIMEOUT_SECONDS = 60  # For each read.
WITHIN_SECONDS = 600  # For one look at the mailbox in all, however steadily its server sends (#820).
DEFAULT_LOOKBACK_DAYS = 14
BATCH_SIZE = 200
# Messages whose headers are read in each folder a check reads. With more, half of these go to the newest and half to
# the oldest, so what's between is got through check by check.
MAX_MESSAGES = 5000
# The most in one day that a check reads whole. A day with more would run past WITHIN_SECONDS, so it's never finished.
MAX_IN_A_DAY = 40000
HEADER_FETCH = "(INTERNALDATE BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE LIST-UNSUBSCRIBE)])"
# The start of a matched message, with PEEK so it isn't marked read. The plain text usually comes first, and this is
# plenty for it; a message cut off here still parses, and only its start is kept.
BODY_FETCH = "(BODY.PEEK[]<0.65536>)"
# Matched messages whose text is read in each folder a check reads, as a UID means something only in its own folder:
# up to twice this with the inbox and archive read in place of all mail, and more with more folders named in
# IMAP_FOLDER. The newest are read first, and later checks read the ones left over.
MAX_BODIES = 40
NO_ONES = "-"  # Before the mark of mail read and tied to no application, which one recorded since may be about.
RELAY_READ = 300  # How much of a job board's mail is read for what it relays.
TITLES_REST = re.compile(r"(?<!\s)\s*[(\[,/|:]|\s[-\u2013\u2014]\s")
RUN_ON = 8  # The letters a name of several words needs to be read with them run together: Homecare for Home Care, and not goat for Go At.
FIRST_WORD = 4  # The letters the first word of an employer's name needs, to say anything at the start of an address.
UID_IN_RESPONSE = re.compile(rb"\bUID (\d+)")
ARRIVED_IN_RESPONSE = re.compile(rb'\bINTERNALDATE "([^"]+)"')

# Applicant tracking systems send for many employers, so the sender's domain says
# nothing here. The company has to be named in the display name or subject.
ATS_DOMAINS = hosts.SHARED
# Job boards name employers in every alert, so their mail is never a reply.
JOB_BOARDS = (
    "builtin.com", "dice.com", "glassdoor.com", "hired.com", "indeed.com", "indeedemail.com", "linkedin.com",
    "monster.com", "otta.com", "welcometothejungle.com", "wellfound.com", "ziprecruiter.com",
)
TWO_PART_SUFFIXES = {
    "co.uk", "org.uk", "ac.uk", "com.au", "co.nz", "co.jp", "co.kr", "co.in", "co.il", "com.br", "com.cn", "com.mx", "com.sg",
}
PLACEHOLDER_COMPANIES = {"company not recorded"}
# The first word of a company's name says little on its own when it's one of these, so a domain using it isn't a look-alike.
GENERIC_WORDS = {
    "american", "bank", "capital", "data", "digital", "east", "first", "general", "global", "group", "health", "international",
    "media", "national", "network", "north", "pacific", "south", "united", "west", "world",
}
# Endings anyone can register for a few cents, which scams favour. A company's own name at one of these isn't its own.
CHEAP_ENDINGS = {
    "biz", "buzz", "cfd", "click", "cyou", "fun", "icu", "info", "live", "monster", "online", "rest", "sbs", "shop", "site",
    "space", "store", "top", "website", "work", "xyz",
}
LEGAL_SUFFIX = re.compile(r"[,.\s]+(inc|incorporated|llc|ltd|limited|corp|corporation|co|company|gmbh|plc)\.?$", re.I)
# Mailing lists carry List-Unsubscribe. From an employer that's usually marketing
# unless the subject is about hiring: think of a holiday sale versus an interview.
HIRING_SUBJECT = re.compile(
    r"\b(appl(y|ied|ying|ications?)|interview\w*|candidate\w*|position|role|recruit\w*|hiring|careers?|jobs?|next steps?)\b",
    re.I,
)
# For mail from the first part of an employer's name, which may be someone else's address (#912): a subject about an
# application you've made, and one that's enough only outside a mailing list.
YOUR_APPLICATION = re.compile(
    r"\byour (?:(?:recent|job|online|employment|submitted|candidate) ){0,2}(?:application|candidacy|interview)\b|\byou(?:'ve| have)? applied\b", re.I)
AN_APPLICATION = re.compile(
    r"\bapplication (?:to|for|with|at|status|update)\b|\binterview (?:with|at|for|invitation|request|confirmation)\b"
    r"|\bnext steps?\b"
    r"|\bcandidacy\b|\b(?:phone|video|recruiter|introductory) (?:call|screen|interview|conversation)\b|\b(?:thanks|thank you) for (?:applying"
    r"|interviewing|your (?:interest|time))\b", re.I)
# A subject about something else: news, or another kind of application or agreement.
SOMETHING_ELSE = re.compile(
    r"\b(?:is|are|we're|now) hiring\b|\bjob alerts?\b"
    r"|\bnew (?:jobs?|roles?|positions?|openings?)\b"
    r"|\bnewsletter\b|\bwebinar\b|\b(?:credit card|loan|mortgage|insurance|membership|bank account"
    r"|warranty|lease|rental|permit|parking|grant|refund|discount)\b", re.I)
# A subject that wants an application made, or is about something else.
NOT_YOUR_APPLICATION = re.compile(
    r"\b(?:start|finish|complete|submit|continue|resume|begin)\b.{0,40}\bapplication\b|\bapply (?:now|today|by)\b"
    rf"|{SOMETHING_ELSE.pattern}", re.I)
# What a scheduling, testing or signing service writes for an employer (hosts.SERVICES): an interview, a test or an offer.
SENT_FOR_AN_EMPLOYER = re.compile(
    r"\b(?:interview\w*|(?:re)?schedul\w+|availability|call|chat|meeting|conversation|screen|tests?|assessments?|challenge|exercise"
    r"|offer|employment|sign|signature|document|agreement|contract)\b", re.I)
# A list of openings that names the title of one you applied to, such as "Firmware Engineer II and 5 more jobs for you".
A_JOB_LIST = re.compile(r"\b(?:jobs?|roles?|positions?|openings?) for you\b", re.I)
# The subject of mail an employer sends anyone on its list, which can't be about an application: more openings, a job alert,
# or a profile to fill in. From someone writing back it says "Re:", and one about yours says so (YOUR_APPLICATION).
A_MAILING = re.compile(
    r"\b(?:\d{1,4}|more|new|latest|recommended|matching)(?: (?:more|new|open|matching|recommended)){0,3}"
    r" (?:jobs|roles|positions|openings|opportunities) (?:for|that match|matching|picked for|chosen for) you\b"
    r"|^\W*(?:jobs|roles|positions|openings|opportunities) for you\b|\b(?:your (?:\w+ )?)?job alerts?\b"
    r"|\b(?:complete|completing|finish|finishing|update|updating) your (?:(?:candidate|career|careers|talent|job|online|applicant) )?profile\b"
    r"(?! (?:for|with|before|by|so|to)\b)", re.I)
# What a job board writes when an employer has answered you there, and not when you've sent something or it lists more jobs.
A_RELAY = re.compile(
    r"\b(?:messages?|messaged|repl(?:y|ies|ied)|respond(?:ed|s)?|response|answered|invit\w+|interviews?|contacted|reached out|wants? to|would like to"
    r"|sent you|follow(?:ing|ed)? up|questions?|schedule|offer|updates? (?:on|to|about) your)\b|^\s*re\s*:", re.I)
NOT_AN_ANSWER = re.compile(r"\b(?:viewed|was sent|you applied|submitted|received your application|similar|recommended|alerts?|digest|weekly|more jobs"
                           r"|(?:is|are) looking for|people also|reviews?|salar(?:y|ies)|follow(?:ing)? (?:compan|employ)\w+)\b", re.I)
# What nobody hiring for a job calls their mail that names it: advice, talk and what you paid.
TALK = re.compile(r"\b(?:how (?:to|long|much|many|do|does|i)|become|becoming|best|top \d+|r/\w+|courses?|fans|payment (?:to|from)|paid|transaction|tickets?"
                  r"|recipes?|posted (?:an? |in )|trending)\b", re.I)
TALKED_ON = ("facebookmail.com", "facebook.com", "instagram.com", "nextdoor.com", "reddit.com", "redditmail.com", "quora.com", "medium.com",
             "substack.com", "youtube.com", "pinterest.com", "meetup.com", "coursera.org", "udemy.com", "x.com", "twitter.com")
WRITTEN_BACK = re.compile(r"\s*(?:re|fwd?|fw)\s*:", re.I)
# What such mail says to everyone, and an answer needn't: where the openings are, or what a profile is for.
SAID_TO_ALL = re.compile(
    r"\b(?:careers? (?:page|site|website|portal|home)|job (?:alerts?|recommendations?)|saved search|talent (?:community|network|pool)"
    r"|(?:\d{1,4}|all|more|new|newest|latest|open|fresh|matching|these|our|see|view|search|browse|explore|find) "
    r"(?:open |new )?(?:jobs?|roles?|positions?|openings?|opportunit(?:y|ies))"
    r"|(?:view|see) (?:details|all|more)|(?:add|about) your (?:skills|interests|experience|certifications)"
    r"|interview(?:ing)? tips|unsubscribe|privacy (?:policy|notice))\b", re.I)
# Its other ways to say "you" and "we", which it means of anyone on the list, and its stock lines.
_PROFILE = (r"your (?:(?:new|saved|job|career|online|talent|candidate) ){0,2}"
            r"(?:profile|skills|interests|experience|certifications|alerts?|search(?:es)?|inbox|preferences)")
STOCK_LINES = re.compile(
    rf"\b(?:{_PROFILE}|(?:so (?:that )?)?(?:we|recruiters) can (?:match|find) you|recruiters find you|match(?:es)? you"
    r"|(?:jobs|roles|positions|openings|opportunities)(?: \w+)? for you|near you|we're (?:growing|hiring)|we (?:picked|found|chose)"
    r"|we'll send (?:you )?new jobs|you're now signed up|you (?:signed up|subscribed) (?:for|to)|(?:is|this is) worth a look|take a look at|get started"
    r"|based on|welcome to (?-i:(?:[A-Z][\w'&.-]* ){1,4})careers|tell us about|hear about|new jobs first|at any time|stand out to|made for you"
    r"|meet our (?:people|teams?)|read their stories|no longer want these emails|with a friend|all rights reserved"
    r"|(?:full|part)-time|posted (?:\d{1,3}\+? \w+ ago|today|yesterday)|interview(?:ing)? tips|(?:in|on) your (?:web )?browser)\b", re.I)
# The rest of its words. A line with any other in it, but for names and numbers, isn't one it surely has.
STOCK_WORDS = re.compile(
    r"a|across|add|alert|alerts|all|an|and|are|at|browse|browser|by|career|careers|check|click|community|complete|completing"
    r"|details|discover|edit|email|emails|engineering|explore|few|find|finish|for|fresh|from|get|here|here's|hiring|hybrid|in"
    r"|inside|interests|is|it|job|jobs|join|keep|latest|link|list|location|locations|look|manage|match|matches|matching|month"
    r"|more|near|network|new|newest|notice|now|of|on|onsite|open|opening|openings|opportunities|opportunity|or|our|page"
    r"|people|personalized|policy|portal|position|positions|preferences|privacy|profile|recommendations|recommended|remote"
    r"|role|roles|sales|search|see|settings|share|similar|site|sites|skills|stories|subscribe|talent|that|the|these|this|to"
    r"|today|unsubscribe|update|use|view|visit|website|week|week's|weekly|what's|with", re.I)
NOT_A_NAME = re.compile(r"i|i'\w+|you|you'\w+|yours?|we|we'\w+|us|me|my|no|not|none|gone|yes|was|back", re.I)
# What may be meant for you alone, for the words that names, capitals and a subject let by. Wide on purpose: a mailing on show
# is one press to dismiss, and an answer left out is never seen.
MEANT_FOR_ONE = re.compile(
    r"\b(?:applications?|candidacy|applied|resume|references?|submission|file|account|offers?|start date|recruiter|next|process\w*|select\w*"
    r"|chosen|reject\w*|declined|accepted|approved|shortlist\w*|finalists?|consider\w*|withdr[ae]w\w*|filled|closed|reopened|hold"
    r"|instead|unfortunately|regret|sorry|decided|decision|status|congratulations|onboarding|paperwork|contract|background|proceed\w*|action|urgent"
    r"|interview\w*|screen|calls?|talk|speak|chat|meet|meeting|conversation|schedul\w+|manager|panel|asked"
    r"|need(?:s|ed)?|requir(?:e|ed|es)|must|missing|incomplete|unable|assessment|tests?(?! (?-i:[A-Z]))|deadline|due|expires?|final|last"
    r"|(?:mon|tues|wednes|thurs|fri|satur|sun)day|tomorrow|tonight|reply|respond|thanks?)\b", re.I)
# A time, a day of a month or a phone number, which no mailing here needs and an interview's details are made of (#951). A pay
# range, a requisition's number and "24/7" are none of them.
_GAP = "[ \\t\u00a0\u202f./\u2010-\u2015-]"
_ALONE = r"(?<![\w$-])(?<!\d[.,])"  # Not the end of a pay figure or a requisition's number.
_MONTH = (r"(?-i:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?"
          r"|JAN(?:UARY)?|FEB(?:RUARY)?|MAR(?:CH)?|APR(?:IL)?|MAY|JUNE?|JULY?|AUG(?:UST)?|SEPT?(?:EMBER)?|OCT(?:OBER)?|NOV(?:EMBER)?|DEC(?:EMBER)?)")
_WEEKDAY = "(?-i:Mon|Tues?|Wed|Thu(?:rs?)?|Fri|Sat|Sun)"
WHEN_OR_NUMBER = re.compile(
    rf"\b(?:[01]?\d|2[0-3]):[0-5]\d(?!\d)|\b\d{{1,2}}(?:[:.][0-5]\d)?\s?[ap]\.?m\b"
    rf"|\b{_MONTH}\b\.?\s?(?:[0-2]?\d|3[01])(?!\d)|\b(?:[0-2]?\d|3[01])(?:st|nd|rd|th)?\s(?:of\s)?{_MONTH}\b"
    r"|\b(?:19|20)\d\d[./-]\d{1,2}[./-]\d{1,2}\b|\b\d{1,2}(?P<mark>[./-])\d{1,2}(?P=mark)(?:20)?\d\d\b"
    r"|(?<![\w/.,$-])(?!24/7)(?:[0-2]?\d|3[01])/(?:[0-2]?\d|3[01])(?![\w/%])"
    # A number to ring: one with its area code, one without, and those of other countries.
    rf"|{_ALONE}(?:\+?1{_GAP}?)?(?:\(\d{{3}}\){_GAP}?|\d{{3}}{_GAP}{{1,3}})\d{{3}}{_GAP}{{0,3}}\d{{4}}(?!\w)"
    rf"|{_ALONE}\+?1?[2-9]\d{{2}}[2-9]\d{{6}}(?!\w)|{_ALONE}\d{{3}}[.\u2010\u2011-]\d{{4}}(?![\w-])"
    rf"|\+\d(?:[()]|{_GAP}|\d){{6,20}}\d|{_ALONE}0[1-9](?:{_GAP}?\d){{7,10}}(?!\w)"
    # A time in fewer signs: "Noon", "Tue 10-11", "Time: 10", "10.30" on a line of its own, and what a video call is joined by.
    rf"|\b(?:noon|midday)\b|\b{_WEEKDAY}\b[.,]?\s(?:[01]?\d|2[0-3])(?!\d|(?:st|nd|rd)\sshift)|(?<!full[ -])(?<!part[ -])\btime:\s?\d"
    r"|(?m:^[ \t]*(?:[01]?\d|2[0-3])\.[0-5]\d[ \t]*$)|\b(?:zoom|webex|teams)\s(?:id|link|code|passcode)\b", re.I)
# What a job is numbered by, which can have as many digits as a phone number written without gaps.
JOB_NUMBER = re.compile(r"\b(?:job|req|requisition|reference|ref|posting|position)\b\.?(?: (?:id|number"
                        r"|no\.?))?[ \t]?[:#]?[ \t]?#?[a-z]{0,4}-?\d{5,}\b", re.I)


def _day(mark: str) -> str:
    """The pattern of a day, whose numbers' two marks are one, kept in a group of this name."""
    return (rf"(?:{_MONTH}\b\.?\s?\d{{1,2}}(?:st|nd|rd|th)?|\d{{1,2}}(?:st|nd|rd|th)?\s(?:of\s)?{_MONTH}\b\.?|(?:19|20)\d\d[./-]\d{{1,2}}[./-]\d{{1,2}}"
            rf"|\d{{1,2}}(?P<{mark}>[./-])\d{{1,2}}(?P={mark})(?:20)?\d\d|\d{{1,2}}/\d{{1,2}})(?![\w/])(?:,?\s(?:19|20)\d\d\b)?")


_CLOCK = r"(?:[01]?\d|2[0-3])(?::[0-5]\d(?!\d)(?:[ \t]?[ap]\.?m\b\.?)?|[ \t]?[ap]\.?m\b\.?)"
# The days and numbers a list of jobs has of its own: the day one was posted, with its time, the week the list is for, the day
# at its top, over how many jobs there are, the number in its footer, and the days of a shift. What's left may still say when.
A_LISTS_OWN = re.compile(
    rf"\b(?:(?:re-?)?posted(?:\s(?:on|date))?|posting date)\s?[:|-]?\s?{_day('a')}(?:,?[ \t](?:at[ \t])?{_CLOCK})?"
    rf"|\bweek of\s{_day('b')}(?:\s?(?:[\u2013-]|to|through)\s?(?:{_day('c')}|\d{{1,2}}(?![\d:.]|\s?[ap]\.?m\b)))?"
    rf"|\A\s*{_day('d')}\s+(?=\d{{1,4}} (?:more|new|open|matching) (?:jobs?|roles?|positions?|openings?|opportunit(?:y|ies))\b)"
    rf"|(?<=(?-i:[A-Z]{{2}}) \d{{5}})[ \t]?[|,\u00b7\u2022-]?[ \t]?\(?\d{{3}}\)?{_GAP}?\d{{3}}{_GAP}?\d{{4}}"
    r"(?=\s{1,4}(?:unsubscribe|manage|privacy|view in)\b)"
    rf"|\b{_WEEKDAY}\b\.?\s?[\u2013&-]\s?{_WEEKDAY}\b\.?", re.I)
# The first part of an address that no one person writes from. Mail from any other, such as dana@, may be someone's own.
# An hr with more letters after it is a department's only where they say so, since a Hrithik and a Hrvoje write too.
_HR = r"(?<![a-z])hr(?:(?![a-z])|(?=dept|depart|team|desk|office|admin|support|services?|info|help|mail|ops|operations|connect|systems?|global))"
_HIRING = r"career|job|talent|recruit|hiring|candidate|staffing|employment|applica|human[._-]?res|personnel|workday|onboard|resumes?(?![a-z])|" + _HR
SENDS_TO_ALL = re.compile(
    rf"{_HIRING}|reply|respon[ds]|alert|notif|news|update|market|automat|system|portal(?!es)|support|service|submission|confirmation|do[._-]?not"
    rf"|webmaster|enquir|inquir"
    r"|(?<![a-z])(?:info|team|mail(?:er|box)?|people|apply|hello|admin(?:istration)?|office|contact(?:us)?|reception|ats|auto|welcome|web|bot)(?![a-z])")
# Of those, the ones that write about jobs, such as hr@. An employer's shop sends no order from one.
HIRES = re.compile(rf"{_HIRING}|(?<![a-z])(?:people|apply)(?![a-z])")
# What an employer's shop writes from, beside the addresses above that aren't one person's, such as no-reply@.
# Order, store and shop count inside a word too, as in onlineorders@ and webstore@, though not in a Bishop, a Storey or a Border.
SELLS = re.compile(
    r"(?<!b)orders?(?![a-z])|(?<!b)order(?=confirm|status|update|track|desk|service|info|s)|(?<!bi)shop(?!e)|store(?![yr])|pharmacy"
    r"|(?<![a-z])(?:auto|orders?|shop|store|sales|ship|shipping|shipments?|delivery|deliveries|tracking|returns?|refunds?|billing|invoices?|receipts?"
    r"|payments?|accounts?|confirm(?:ations?)?|support|service|customer(?:service|care|support)?|help)(?![a-z])")
# An address nobody reads.
NOBODYS = re.compile(r"no[._-]?(?:reply|response)|do[._-]?not[._-]?(?:reply|respond)|dont[._-]?reply|(?<![a-z])auto(?:mated|mail|reply|responder"
                     r"|confirm)?(?![a-z])|mailer|daemon")
_OFFICE_HOURS = re.compile(r"\b(?:\d{1,2}(?::\d\d)?\s?(?:[ap]\.?m\.?)?\s?(?:-|\u2013|to)\s?\d{1,2}(?::\d\d)?\s?[ap]\.?m\b\.?)", re.I)
_A_CLOCK_TIME = re.compile(r"\b(?:(?:[01]?\d|2[0-3]):[0-5]\d(?!\d)|(?:1[0-2]|[1-9])\s?[ap]\.?m\b|noon\b)", re.I)
GREETING = re.compile(r"\s*(?:hi|hello|hey|dear)(?: (?:there|all|everyone|(?-i:[A-Z])[\w'.-]*)){0,3}\s*[,!:\n]\s*", re.I)
# Gmail's preview is cut at about 200 characters. One shorter than this is all there is.
WHOLE_PREVIEW = 100
# Automatic mail that every application sets off: the receipt, and the candidate account's password and codes.
# None of it is the company answering. "Thank you for your interest" isn't here, since rejections often say that.
RECEIPT_SUBJECT = mailtext.RECEIPT_SUBJECT
# A receipt comes by itself, moments after an application goes in. This much room allows for an application logged here
# a day before or after it was sent. Later mail in a receipt's words may be a rejection in words the rules don't know.
RECEIPT_WINDOW = timedelta(days=2)
# How long mail about an offer you took is shown on it, in days: from the start date, or from the day you took it without one.
AFTER_THE_START, AFTER_TAKING_IT = 30, 90
FREE_MAIL = (
    "aol.com", "fastmail.com", "fastmail.fm", "gmail.com", "googlemail.com", "gmx.com", "gmx.de", "gmx.net", "hotmail.com",
    "hushmail.com", "icloud.com", "inbox.com", "live.com", "mac.com", "mail.com", "mail.ru", "me.com", "msn.com", "outlook.com",
    "pm.me", "proton.me", "protonmail.com", "rocketmail.com", "tuta.io", "tutanota.com", "web.de", "yahoo.com", "yandex.com",
    "ymail.com", "zoho.com", "zohomail.com",
)
# Providers with a domain in many countries, such as yahoo.co.uk, hotmail.fr and gmx.at, known by their own name.
FREE_MAIL_PROVIDERS = ("aol", "gmail", "gmx", "googlemail", "hotmail", "live", "outlook", "protonmail", "yahoo", "yandex", "ymail")
# An employer that also sells to the public sends its shop's mail from the same domain. An order is never a reply.
SHOP_SUBJECT = re.compile(
    r"\b(your ([\w.&'-]+ )?(order|package|delivery|shipment|purchase|receipt|invoice|subscription|return)|order (confirmation|confirmed|"
    r"#?\d+)|ordered \d+ items?|(has |have )?(shipped|been delivered|out for delivery|arriving)|delivery update|"
    r"refund|payment (received|confirmation)|return (request|label|started|approved|received|confirmation|update)|"
    r"drop(ped)?[- ]?off)\b",
    re.I,
)
# What an employer's own mail about the job names in the same words: "Your offer package", "Refund of your travel costs". Beside
# an order they say nothing, since a shop sells mugs and laptops too.
ABOUT_THE_JOB = re.compile(
    r"\b(?:(?:offer|benefits?|relocation|compensation|salary|pay|equity|severance|sign(?:ing|-on)|onboarding|orientation|new[- ](?:hire|starter|employee)"
    r"|welcome) (?:package|packet|pack|letter|documents?|paperwork)"
    r"|(?:job|employment|written|formal|revised) (?:offer|contract)"
    r"|travel (?:costs?|expenses?|claim|receipts?|reimbursement)|expenses|mileage|reimburse\w*"
    r"|loaner|(?:company|work|loaned)[- ](?:laptop|computer|phone|equipment|badge|property)|(?:drug|background) (?:test|check|screen\w*))\b", re.I)
AN_ORDER = re.compile(r"\border(?:s|ed)?\b", re.I)
UNSAFE_WHITESPACE = re.compile(r"[\s\x00-\x1f\x7f-\x9f]+")
DOMAIN_SHAPE = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)+")
# What the part of an address before the @ may hold, so an o'brien isn't dropped.
LOCAL_PART = re.compile(r"[a-z0-9!#$%&'*+/=?^_`{|}~.-]+")


class NotConfigured(Exception):
    """No usable credentials yet. Normal until you set it up, so not a failure."""


class UnsafeCredentials(Exception):
    """The file exists but shouldn't be used as it stands."""


@dataclass
class Credentials:
    user: str
    password: str = field(repr=False)
    host: str = DEFAULT_HOST
    port: int = 993
    folder: str = ""


@dataclass
class Message:
    name: str
    local: str
    domain: str
    subject: str
    date: datetime
    bulk: bool = False
    # What the sender wrote, made plain by `mailtext.body_text`: Gmail's preview where it gave one, and the start of
    # the text where it was read. Both stay empty for mail that only had its headers read.
    snippet: str = ""
    body: str = ""
    # Where an IMAP mailbox keeps it, so its text can be read once it turns out to match.
    uid: str = ""
    # When it reached that mailbox, by the server's clock, which its Date line may be far from.
    arrived: datetime | None = None

    @property
    def address(self) -> str:
        return f"{self.local}@{self.domain}"

    @property
    def text(self) -> str:
        return f"{mailtext.PREVIEW_HISTORY.split(self.snippet, maxsplit=1)[0]}\n{self.body}".strip()

    @property
    def whole(self) -> str:
        """Its text with what a preview quotes. That may be yours, so it's never what they say, but something in it may
        be why not to leave the mail out, or to warn of it."""
        return f"{mailtext.FORWARD_MARK.split(self.snippet, maxsplit=1)[0]}\n{self.body}".strip()

    def mark(self) -> str:
        """What a receipt is remembered by, in any folder: enough to know it again, and nothing it says."""
        return hashlib.sha256(f"{self.address}\n{self.subject}\n{self.date.isoformat()}".encode("utf-8", "replace")).hexdigest()[:20]

    def kind(self, interviewed: bool = False) -> str:
        """Whether it looks like a rejection, a receipt or a response, or "" if there's too little to tell."""
        return mailtext.reply_kind(self.subject, self.text, interviewed)

    def excerpt(self) -> str:
        """The start of its text as the dashboard shows it."""
        return mailtext.excerpt(self.body or self.snippet)

    def detail(self, exact: bool = True) -> str:
        """Its line on a timeline, to the second it was sent. To the minute, two with one subject, such as a yes for one
        job and a no for another, would be one line: shown as one email, with one text, and dismissed as one."""
        sender = f"{self.name} <{self.address}>" if self.name else self.address
        when = self.date.astimezone(UTC).strftime(f"%Y-%m-%d %H:%M{':%S' if exact else ''} UTC")
        return f"From {sender} | Subject: {self.subject or '(none)'} | Date: {when}"


# Why a message that may be an answer was left out, in the order a check's report says it (mail.summary).
RECEIPTS, BEFORE, ORDERS, MAILINGS, LOOKALIKES, SCAMS = "receipts", "before", "orders", "mailings", "lookalikes", "scams"


@dataclass
class LeftOut:
    """The mail a check left out: each message's mark, by why. One `known` from an earlier check was counted then, and isn't
    again. `met` is what the next check is to know: all of it, but for mail from before your last update, since Back a stage
    may take that update away."""
    known: set[str] = field(default_factory=set)
    marks: dict[str, set[str]] = field(default_factory=dict)
    met: set[str] = field(default_factory=set)
    about: dict[str, tuple[str, ...]] = field(default_factory=dict)  # Mail that may be about these employers, new to this check.

    def add(self, why: str, message: Message, new: bool = True) -> None:
        mark = message.mark()
        if why != BEFORE:
            self.met.add(mark)
        if new and mark not in self.known:
            self.marks.setdefault(why, set()).add(mark)

    def counts(self) -> dict[str, int]:
        return {why: len(marks) for why, marks in self.marks.items()}


@dataclass
class Place:
    """Where a good check stopped, for the next one to go on from."""
    left: int = 0  # Matches whose text wasn't read.
    unseen: int = 0  # Messages whose headers weren't.
    # All that arrived before this day has been read. None before the first check.
    start: date | None = None
    # The account and folders it holds for, as a mark that names neither.
    mailbox: str = ""
    checked: bool = False  # Whether there has been a good check at all.


def _privacy_fix(path: Path, info: os.stat_result) -> str:
    """The command that makes this file private, or nothing if it already is."""
    if os.name != "nt":
        return f"chmod 600 {path}" if info.st_mode & 0o077 else ""
    # Windows has no meaningful mode bits, so read the access list. Anyone unrecognized counts as other users.
    fix = f'icacls "{path}" /inheritance:r /grant:r "{getpass.getuser()}:F"'
    try:
        listing = subprocess.run(["icacls", str(path)], capture_output=True, text=True, errors="replace", check=True,
                                 timeout=30, creationflags=NO_WINDOW).stdout
    except (OSError, subprocess.SubprocessError):
        return fix
    allowed = {"nt authority\\system", "builtin\\administrators", "owner rights", getpass.getuser().lower()}
    principals = re.findall(r"^\s*(.+?):\(", listing.replace(str(path), "", 1), re.M)
    if not principals:
        return fix
    private = all(p.lower() in allowed or p.lower().rsplit("\\", 1)[-1] == getpass.getuser().lower() for p in principals)
    return "" if private else fix


def load_credentials(path: Path) -> Credentials:
    try:
        info = path.stat()
    except FileNotFoundError:
        raise NotConfigured(f"No credentials at {path}.") from None
    except OSError as err:
        raise UnsafeCredentials(f"Can't read {path}: {err.strerror}.") from None
    fix = _privacy_fix(path, info)
    if fix:
        raise UnsafeCredentials(f"{path} can be read by other users. Fix it with: {fix}")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        raise UnsafeCredentials(f"Can't read {path}.") from None

    values = {}
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip("\"'")
    user, password = values.get("IMAP_USER", ""), values.get("IMAP_PASSWORD", "")
    if not user or not password:
        raise NotConfigured(f"{path} needs both IMAP_USER and IMAP_PASSWORD filled in.")
    # IMAP sends the login as plain ASCII, so anything else can't be sent at all. The value itself is never repeated.
    for key, value in (("IMAP_USER", user), ("IMAP_PASSWORD", password)):
        if not value.isascii():
            raise UnsafeCredentials(f"{key} in {path} has a character IMAP can't send, such as an accented letter or a curly "
                                    "quote. An app password is plain letters: copy it again.")
    host = values.get("IMAP_HOST") or DEFAULT_HOST
    if host == DEFAULT_HOST:
        password = password.replace(" ", "")  # Google displays app passwords in groups of four.
    try:
        port = int(values.get("IMAP_PORT") or 993)
    except ValueError:
        raise UnsafeCredentials(f"IMAP_PORT in {path} isn't a number.") from None
    return Credentials(user, password, host, port, values.get("IMAP_FOLDER", ""))


class Mailbox(imaplib.IMAP4_SSL):
    """A mail server's connection that raises net.TooSlow once `ends` is past, so one that sends a byte now and then can't
    hold a board check. IMAP4's `read` and `readline` are the two ways it reads, which its documentation says to override."""
    LINE = 1_000_000  # As imaplib's own.

    def __init__(self, *args, ends: float, **kwargs) -> None:
        self._ends = ends
        super().__init__(*args, **kwargs)

    def open(self, host: str = "", port: int | None = 993, timeout: float | None = None) -> None:
        super().open(host, port or 993, timeout)
        self._paced = io.BufferedReader(net.Paced(self.sock.makefile("rb", buffering=0), self.sock, self._ends))

    def read(self, size: int) -> bytes:
        return self._paced.read(size)

    def readline(self) -> bytes:
        line = self._paced.readline(self.LINE + 1)
        if len(line) > self.LINE:
            raise self.error(f"got more than {self.LINE} bytes")
        return line

    def shutdown(self) -> None:
        self._paced.close()
        super().shutdown()


def open_client(creds: Credentials):
    # imaplib doesn't verify certificates unless given a context, and this carries a password.
    return Mailbox(creds.host, creds.port, ssl_context=ssl.create_default_context(), timeout=TIMEOUT_SECONDS,
                   ends=net.ends_in(WITHIN_SECONDS))


def _clean(text, limit: int) -> str:
    text = UNSAFE_WHITESPACE.sub(" ", strip_invisible(str(text or ""))).strip()
    return text[:limit]


def parse_headers(raw: bytes) -> Message | None:
    """Turn raw header bytes into a Message, or None if the sender or date can't be trusted to parse."""
    try:
        parsed = email.message_from_bytes(raw, policy=email.policy.default)
        addresses: Sequence[Address] = parsed["from"].addresses if parsed["from"] else ()
        if len(addresses) != 1:
            return None
        local, domain = addresses[0].username.lower(), addresses[0].domain.lower()
        name = addresses[0].display_name
        subject = parsed["subject"]
        date = parsedate_to_datetime(str(parsed["date"]))
        date = date if date.tzinfo else date.replace(tzinfo=UTC)
        date.astimezone(UTC)  # Refuses a year 9999 or 1 that UTC can't show, which would stop the check later.
        bulk = parsed["list-unsubscribe"] is not None
    except (ValueError, TypeError, AttributeError, IndexError, LookupError, OverflowError):
        return None
    if not DOMAIN_SHAPE.fullmatch(domain) or not LOCAL_PART.fullmatch(local):
        return None
    return Message(_clean(name, 80), local, domain, _clean(subject, 200), date, bulk)


@lru_cache(maxsize=8192)
def registrable(host: str) -> str:
    labels = host.lower().rstrip(".").split(".")
    keep = 3 if ".".join(labels[-2:]) in TWO_PART_SUFFIXES else 2
    return ".".join(labels[-keep:])


def _provider(domain: str) -> str:
    """A mail domain's own name, without its country: yahoo for yahoo.com, yahoo.co.uk and yahoo.com.ar alike."""
    labels = domain.lower().split(".")
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in ("co", "com", "ne", "net", "or", "org"):
        labels = labels[:-1]
    return labels[-2] if len(labels) >= 2 else ""


def free_mail(domain: str) -> bool:
    """Whether anyone can make an address at this domain for free."""
    return registrable(domain) in FREE_MAIL or _provider(domain) in FREE_MAIL_PROVIDERS


def _without_brackets(company: str) -> str:
    return re.sub(r"\(.*?\)", " ", company or "").strip()


@lru_cache(maxsize=4096)
def _core_name(company: str) -> str:
    name = LEGAL_SUFFIX.sub("", _without_brackets(company)).strip()
    return "" if name.lower() in PLACEHOLDER_COMPANIES else name


# Latin letters that are more than a letter and an accent, as a web address has them, and the ones it may spell in two letters.
_PLAIN = {"ß": "ss", "æ": "ae", "œ": "oe", "ø": "o", "ł": "l", "đ": "d", "ð": "d", "þ": "th", "ı": "i"}
_IN_TWO = {"ä": "ae", "ö": "oe", "ü": "ue", "ø": "oe", "å": "aa"}


def _without_accent(char: str) -> str:
    """A Latin letter without its accent, and any other character as it is: a letter of another alphabet that looks like one
    never becomes it."""
    base = unicodedata.normalize("NFD", char)[0]
    return _PLAIN.get(char) or (base if "a" <= base <= "z" else char)


@lru_cache(maxsize=4096)
def unaccented(name: str) -> tuple[str, ...]:
    """An employer's name on record, in lower case, the ways its web address may spell its accents: muller and mueller for
    Müller. Only ever asked of the name, never of an address, where a letter that isn't the name's is a lookalike's."""
    letters = unicodedata.normalize("NFC", name.lower())
    return tuple(dict.fromkeys(("".join(map(_without_accent, letters)), "".join(_IN_TWO.get(char) or _without_accent(char) for char in letters))))


def _compact(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _with_and(name: str) -> tuple[str, ...]:
    """A name in lower case, the ways a web address may have its "&": harborandvale or harborvale for Harbor & Vale, and for
    Harbor and Vale."""
    return tuple(dict.fromkeys((name, re.sub(r"\s*&\s*", " and ", name), re.sub(r"(?<=\w)\s+and\s+(?=\w)", " ", name))))


def _ways(name: str) -> list[str]:
    """A name on record, each way its accents and its "&" may be spelt."""
    return [way for plain in unaccented(name) for way in _with_and(plain)]


def compacts(name: str) -> set[str]:
    """A name in one word, each way its accents and its "&" may be spelt."""
    return {_compact(way) for way in _ways(name)}


def spelt(name: str) -> set[str]:
    """A name as a web address may spell it, in one word: marlowreed for Marlow-Reed, or marlow-reed with its own hyphen.
    Only one between two letters is the name's own: Halcyon - Careers has a dash, so halcyon-careers is a lookalike's."""
    ways = (re.sub("[\u2010\u2011]", "-", way) for way in _ways(name))
    return (compacts(name) | {re.sub(r"(?<![a-z0-9])-|-(?![a-z0-9])|[^a-z0-9-]", "", way) for way in ways}) - {""}


@lru_cache(maxsize=4096)
def whole_names(company: str) -> frozenset[str]:
    """An employer's name with its Inc or Corp, as its web address may have it: acmecorp for Acme Corp. Only letter for letter,
    so one on record as plain Acme has none, and acmecorp there is somebody else's."""
    whole = _without_brackets(company)
    return frozenset() if _core_name(company) in ("", whole) else frozenset(spelt(whole))


@lru_cache(maxsize=4096)
def _as_written(name: str, between: str = r"\s+") -> str:
    """The pattern of a name on record in a sentence, whose writer may leave its accents out or have them as marks of their own,
    and write its "&" as "and"."""
    def either(char: str) -> str:
        ways = dict.fromkeys((char, unicodedata.normalize("NFD", char), _without_accent(char.lower()), _IN_TWO.get(char.lower(), char)))
        return re.escape(char) if len(ways) == 1 or char.isascii() else f"(?:{'|'.join(map(re.escape, sorted(ways, key=len, reverse=True)))})"
    words = name.split()
    return between.join("(?:&|and)" if word.lower() in ("&", "and") and 0 < place < len(words) - 1 else
                       "".join(map(either, unicodedata.normalize("NFC", word))) for place, word in enumerate(words))


@lru_cache(maxsize=4096)
def _name_in_text(core: str, run_on: bool = False) -> re.Pattern[str]:
    between = r"\s*" if run_on and len(_compact(core)) >= RUN_ON else r"\s+"
    return re.compile(rf"(?<![^\W_]){_as_written(core, between)}(?![^\W_])", re.I)


def _names_company(text: str, core: str, run_on: bool = False) -> bool:
    """A whole-word match, so "Initech" doesn't match "Applied Initechnics". With `run_on`, a long name's words may run
    together, as Homecare does for Home Care."""
    return _name_in_text(core, run_on).search(text) is not None


def employer_domains(job, cfg: dict[str, Any], contacts: dict[str, set[str]] | None = None) -> set[str]:
    """Domains known to belong to this employer: from search.toml, under any spelling of its name, and the
    posting's own link. With them go the whole addresses of the people on your applications there (interviews.py), which
    match only themselves."""
    employer = employer_key(job["company"])
    domains = {registrable(domain) for name, listed in cfg.get("inbox", {}).get("domains", {}).items() if employer_key(name) == employer
               for domain in listed}
    domains |= (contacts or {}).get(employer, set())
    host = urlparse(job["url"] or "").hostname or ""
    if host and DOMAIN_SHAPE.fullmatch(host.lower()) and not _within(host.lower(), ATS_DOMAINS + JOB_BOARDS):
        domains.add(registrable(host))
    return domains


def all_domains(jobs: Iterable[sqlite3.Row], cfg: dict[str, Any], contacts: dict[str, set[str]] | None = None) -> dict[int, set[str]]:
    """`employer_domains` for every job, by its id. A check works them out once, not again for every message."""
    return {job["id"]: employer_domains(job, cfg, contacts) for job in jobs}


def own_part(company: str, domain: str) -> bool:
    """Whether a hiring system's address names the employer: its own part of one, as contoso.pinpointhq.com is Contoso's,
    or the system itself where that's who you applied to. Never one that says nobody's name (hosts.SAY_NO_NAME)."""
    return not _within(domain.lower(), hosts.SAY_NO_NAME) and not own_names(company).isdisjoint(domain.lower().split("."))


@lru_cache(maxsize=4096)
def own_names(company: str) -> frozenset[str]:
    """What an employer's own address may be called: its name as `spelt`, with or without its Inc or Corp."""
    return whole_names(company) | spelt(_core_name(company))


def is_match(job, message: Message, domains: set[str]) -> bool:
    if message.bulk and not HIRING_SUBJECT.search(message.subject):
        return False
    # Someone you put on the job, such as an outside recruiter or a hiring manager writing from a personal address.
    if message.address.lower() in domains and not _within(message.domain, JOB_BOARDS + ATS_DOMAINS):
        return True
    core = _core_name(job["company"])
    if not core or _within(message.domain, JOB_BOARDS):
        return False
    names = own_names(job["company"])
    if _within(message.domain, hosts.UNPROVEN):
        return registrable(message.domain) in domains  # Listed in search.toml. Otherwise it's only ever maybe theirs (may_be_for).
    if _within(message.domain, (hosts.ORACLE_MAIL,)):
        return _names_company(message.name, core) or _names_company(message.subject, core)
    if _within(message.domain, ATS_DOMAINS):
        board = job["source_key"].partition(":")[2].partition("/")[0].lower()  # A Workday one's tenant, whichever its site.
        return (_names_company(message.name, core) or _names_company(message.subject, core)
                or message.local in {*names, board} or own_part(job["company"], message.domain)
                or registrable(message.domain) in domains)  # One you listed in search.toml, since its postings never are.
    # Only the registered domain counts, so acme.evil.example isn't Acme.
    site = registrable(message.domain)
    label, _, suffix = site.partition(".")
    if suffix in CHEAP_ENDINGS:
        # The scam check calls the name with its hyphen a lookalike there, and one whose accents are off earns no trust there.
        names = frozenset({_compact(core)} if unaccented(core) == (core.lower(),) else ())
    return site in domains or not names.isdisjoint((label, label + suffix))


@lru_cache(maxsize=4096)
def own_hyphens(core: str) -> frozenset[str]:
    """The first words of an employer's name where they have a hyphen of their own: marlow-reed for Marlow-Reed Robotics."""
    words = core.split()
    whole = words[1:] if core[:4].lower() == "the " else words
    return frozenset(name for count in range(1, len(whole) + (whole != words)) for name in spelt(" ".join(whole[:count])) if "-" in name)


@lru_cache(maxsize=4096)
def _shorter_names(core: str) -> frozenset[str]:
    """What an employer's shorter web address may be called: the first words of its name, as tessellate is for Tessellate
    Robotics, or the name without its "The". Never one word that says little by itself."""
    names = own_hyphens(core)
    for way in _ways(core):
        words = re.findall(r"[a-z0-9]+", way)
        whole = words[1:] if words[:1] == ["the"] else words
        names |= {"".join(whole[:count]) for count in range(1, len(whole) + (whole != words)) if whole[count - 1] != "and"}
    return frozenset(name for name in names if len(name) >= 3 and name not in GENERIC_WORDS)


@lru_cache(maxsize=4096)
def _names_of(company: str, title: str) -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(rf"(?<!\w){words}(?!\w)", re.I) for words in (_as_written(_core_name(company)), r"\s+".join(map(re.escape, title.split())))
                 if words)


def _without_names(text: str, job) -> str:
    """A text without the employer's name and the job's title, whose own words may be ones looked for in it."""
    for name in _names_of(job["company"], job["title"] or ""):
        text = name.sub(" ", text)
    return text


def _rest_of(subject: str, job) -> str:
    """A subject `_without_names`, on one line."""
    return " ".join(_without_names(subject, job).split())


def may_be_from(job, message: Message) -> bool:
    """Whether mail `is_match` turns away may still be this employer's: sent from its shorter web address, naming it in
    full, with a subject about an application you made there. Another company may have that address, so it's only ever
    shown with no label (#912)."""
    core = _core_name(job["company"])
    label, _, suffix = registrable(message.domain).partition(".")
    if (label not in _shorter_names(core) or suffix in CHEAP_ENDINGS or free_mail(message.domain)
            or _within(message.domain, JOB_BOARDS + ATS_DOMAINS)):
        return False
    if not _names_company(message.name, core) and not _names_company(message.subject, core):
        return False
    titled = bool(_named_in(message.subject, [job]))
    rest = _rest_of(message.subject, job)
    if NOT_YOUR_APPLICATION.search(rest):
        return False
    if YOUR_APPLICATION.search(rest):
        return True
    return not message.bulk and (AN_APPLICATION.search(rest) is not None or titled and not A_JOB_LIST.search(rest))


def may_be_through(job, message: Message) -> bool:
    """Whether mail from a hiring system Pyrite doesn't read, which names no employer, may be about this job: its posting
    is on that system, and the subject names its title or an application of yours. Another employer there may have sent
    it, so it too is only shown with no label (#849)."""
    host = (urlparse(job["url"] or "").hostname or "").lower()
    system = registrable(message.domain)
    return (_within(system, hosts.OTHER_SYSTEMS + hosts.PAYROLL_AND_SMALLER) and _within(host, (system,))
            and not NOT_YOUR_APPLICATION.search(message.subject)
            and (_names_title(message.subject, job["title"] or "") or YOUR_APPLICATION.search(message.subject) is not None))


def may_be_for(job, message: Message) -> bool:
    """Whether a scheduling, testing or signing service may have sent this mail for the job's employer: it names
    the employer in full, and its subject is about an interview, a test or an offer. On a mailing list it has to be about
    your own application, since these services write about their customers. Anyone may have an account on one, so it too
    is only shown with no label. So is mail from an address that may be a hiring system's (hosts.UNPROVEN), whatever its
    subject, where it names the employer."""
    core = _core_name(job["company"])
    if core and _within(message.domain, hosts.UNPROVEN):
        return ((_names_company(message.name, core) or _names_company(message.subject, core))
                and not (message.bulk and not HIRING_SUBJECT.search(message.subject)))
    if not core or not _within(message.domain, hosts.SERVICES):
        return False
    rest = _rest_of(message.subject, job)
    if message.bulk and not YOUR_APPLICATION.search(rest):
        return False
    return ((_names_company(message.name, core) or _names_company(message.subject, core))
            and SENT_FOR_AN_EMPLOYER.search(rest) is not None and not SOMETHING_ELSE.search(rest))


def _news(message: Message, rest: str) -> bool:
    """Whether a subject, without a job's own names, is a list of jobs, an ask to apply or a mailing's."""
    return any(kind.search(rest) for kind in (NOT_YOUR_APPLICATION, A_JOB_LIST, A_MAILING)) or a_shops_subject(message.subject)


@lru_cache(maxsize=4096)
def _name_as_one(core: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![^\W_])(?:{re.escape(core)}|{re.escape(core.upper())})(?![^\W_])")


def _names_it(text: str, core: str) -> bool:
    """`_names_company`, for a text that isn't sure to be about an employer: a name of one word has to be written as one, so
    "target your search" doesn't name Target."""
    if " " in core or not core[:1].isupper():
        return _names_company(text, core, run_on=True)
    return _name_as_one(core).search(text) is not None


def _a_system(domain: str) -> bool:
    return _within(domain, ATS_DOMAINS + hosts.OTHER_SYSTEMS + hosts.PAYROLL_AND_SMALLER + hosts.SERVICES)


def names_both(job, message: Message) -> bool:
    """Whether mail whose address says nothing is all but sure to be about this job by what it names: the title and the employer,
    in a job board's relay of an answer or in the subject of anyone's; the employer in the text of a hiring system's mail that
    is about an application; or the title or an application, from the first words of the employer's name at an address of its
    own. Anyone may write so, and it's only ever shown with no label."""
    core, title = _core_name(job["company"]), job["title"] or ""
    if not core or free_mail(message.domain) or registrable(message.domain).partition(".")[2] in CHEAP_ENDINGS:
        return False
    headers = f"{message.name}\n{message.subject}"
    rest = _rest_of(message.subject, job)
    if _news(message, rest):
        return False
    named, titled = _names_it(headers, core), _names_title(message.subject, title)
    in_text, title_in_text = _names_it(message.whole, core), _names_title(message.whole, title)
    if _within(message.domain, JOB_BOARDS):
        return ((named or in_text) and (titled or title_in_text) and not NOT_AN_ANSWER.search(rest)
                and (A_RELAY.search(rest) is not None or A_RELAY.search(message.whole[:RELAY_READ]) is not None))
    asks = titled or YOUR_APPLICATION.search(rest) is not None or AN_APPLICATION.search(rest) is not None
    if _a_system(message.domain):
        return (named or in_text) and (asks or title_in_text)
    if message.bulk and not YOUR_APPLICATION.search(rest):
        return False
    if registrable(message.domain).partition(".")[0] in _shorter_names(core):
        if named or in_text:
            return bool(asks or title_in_text or (_one_persons(message) and HIRING_SUBJECT.search(rest)))
        # Tessellate Tiles isn't Tessellate Robotics.
        return titled and not any(_names_company(message.name, word) for word in _shorter_names(core))
    return named and titled and not NOT_AN_ANSWER.search(rest)


# Words many employers' names begin with, and so do shops, churches, schools and headlines. One of these alone, like a town's
# name, says an address or a subject is an employer's only beside a word for hiring.
_ORDINARY = """
    able academy access action active adult advance advanced advantage adventure affordable agile alliance allied ally alpha alpine amber anchor angel animal
    apex apple applied aqua arbor arrow art aspire asset associated atlas auto baker balance barn basic bay beacon bear bell bend best better big
    bird black block bloom blue board body bold bond book boost bowl box brand bridge bright broad brown build builders building burger business cafe
    camp canvas cardinal care carter cascade castle catalyst center central century champion change charter chase chef child children choice church
    circle citizens city civic classic clean clear cloud club coast coastal coffee collective college colonial color comfort commerce community compass
    complete concord connect consumer cook copper core corner cornerstone country county courtyard craft creative credit crescent crest cross crown crystal
    current custom dairy dawn delta dental design diamond direct discover diversified dollar dove dream eagle early earth easy echo edge education
    electric element elite emerald empire energy engage enterprise entertainment epic equity essential evergreen every excel exchange express fair
    faith falcon family farm farmers fast federal field fine fire fitness five flex focus food foods force foreign forest forward foundation four
    fox franklin free freedom fresh friendly friends frontier full fun fusion future garden gate gateway genesis gold golden good grace grand great
    green grove growth guardian guide habitat hand happy harbor harvest haven hawk healing healthy heart heartland heritage high highland hill
    holiday home homes honor hope horizon hospital hotel house human ideal image impact independence independent indigo innovation innovative insight
    inspire integrated integrity iron island jackson job jobs journey joy junction just justice keystone kids kind king kitchen lake lakes land landmark
    laser laundry lead leader legacy legal liberty life light lighthouse lincoln link lion little live living local logic lone loop love lutheran
    magic main maple marine mark market master match matrix meadow medical mega memorial mercy meridian meta metal metro middle midwest mission mobile
    modern moon motion motor mountain mutual native natural nature neighborhood network new next nice noble northern northwest northwestern notion nova oak
    oasis ocean office old olive omega one open optimal optimum options orange organic original orion our outdoor pack panda paper paradise paragon park
    parks partners path peak pearl people perfect performance personal phoenix physical pine pink pinnacle pioneer planet plant platinum plus point
    positive power prairie precision preferred premier premium presbyterian prestige pride prime priority professional progressive progress project
    promise provident public pure quality quest quick rainbow ranch rapid ready real red regal regional reliable renew resource restore retail ridge
    right rising river riverside road robin rock rose royal ruby safe safety saint salem sand sapphire school science seaside season second secure
    security select senior serve service seven shell shepherd shield shine shore sierra signature silver simple simply single sky slack smart social solar
    solid sonic source southern southwest spark special spectrum spirit spring square staff standard star state steel sterling stone storage strategic
    stream street strong student studio summer summit sun sunny sunrise sunset sunshine superior support supreme sure swift synergy target team
    tech technology texas thrift thrive tiger time timber titan together top total touch tower town trader tradition trail transit travel tree tri
    trinity triple true trust twin ultimate union unique unity universal university upper urban valley value vanguard vantage velocity venture veterans victory
    view village vision vista vital water waterfront wave way wellness western whole wild willow wind windsor wing winter wise women wood woodland
    working workshop worldwide yellow young your youth zion zoom"""
ORDINARY_WORDS = GENERIC_WORDS | frozenset(_ORDINARY.split())
# What follows an employer's word in an address of its own, or of its hiring's: contosojobs.com, contosohr.com, contosoinc.com.
OWN_ENDING = re.compile(r"(?:jobs?|careers?|hiring|recruit(?:ing|ment|ers?)?|talent|staffing|employment|hr|people|team|hq|inc|llc|corp|co|usa|group)")
# What mail about an application says beside a name, where HIRING_SUBJECT's own words are left out.
ABOUT_WORK = re.compile(
    rf"{HIRING_SUBJECT.pattern}|\b(?:openings?|resumes?|r\u00e9sum\u00e9s?|cv|onboard\w*|orientation|paperwork|staffing|new hire|employment"
    r"|background check|drug (?:test|screen)\w*|offer (?:letter|from)|start (?:date|on|monday|tuesday|wednesday|thursday|friday|today|tomorrow"
    r"|work)|come in for|invited (?:you|to join)|added you"
    r"|(?:text|message) from|replied to)\b", re.I)


# A town is one by its first word too, as San Diego's is San.
_PLACE_WORDS = frozenset(part for name in ("united states", *deadline._STATE_NAMES, *(town for towns in deadline._TOWNS_US_BY_CODE.values() for town in towns))
                         for part in (name, name.replace(" ", ""), name.split()[0]))


def ordinary(word: str) -> bool:
    """Whether a word that begins an employer's name is anybody's: a common one, or a town's or a state's."""
    return word.lower() in ORDINARY_WORDS or word.lower() in _PLACE_WORDS


class _Named(NamedTuple):
    """What an employer's name may be told by where it isn't written whole."""
    core: str
    first: str  # Its first word that says something, in one word, or "".
    short: str  # The same as the name has it.
    two: str  # Its first two words, where there are more.
    common: bool  # Whether that first word is anybody's.
    joined: tuple[str, ...]  # Its first two words or more, in one, as an address has them.
    initials: str  # Of the words after the first, as harborcu.org has Credit Union's.


@lru_cache(maxsize=4096)
def _named_by(company: str) -> _Named:
    core = _core_name(company)
    first = next((name for name in sorted(_shorter_names(core) | {_compact(core)}, key=len) if len(name) >= FIRST_WORD), "")
    words = core.split()
    short = next((word for word in re.findall(r"[^\W_]+", core) if _compact(word) == first and word[:1].isupper()), "")
    two = " ".join(words[:2])
    joined = tuple(name for name in sorted(_shorter_names(core) | {_compact(core)}) if len(words) > 1 and len(name) >= RUN_ON
                   and name != first and name not in _PLACE_WORDS)
    return _Named(core, first, short, two if len(words) > 2 and two.istitle() else "", ordinary(first), joined,
                  "".join(word[0] for word in words[1:] if word[0].isalnum()).lower())


def _is_the_word(label: str, by: _Named) -> bool:
    """Whether part of an address is an employer's first word, to its end or a mark, or with an ending of its own or its other
    words' initials after it: contoso, contoso-care and contosojobs, and never the good of goodbooks."""
    rest = label[len(by.first):]
    return bool(by.first) and label.startswith(by.first) and (rest in ("", by.initials) or not rest[0].isalnum() or OWN_ENDING.fullmatch(rest) is not None)


def may_concern(job, message: Message) -> bool:
    """Whether mail tied to no job has something of this one: an address that is the employer's first telling word, a subject
    about work that names the title or the employer, or a hiring system's mail that names the employer in its text. It's only
    listed, by its sender and subject. Not a job board's own mail, a list's news, or an order. Household names and ordinary
    words are in anybody's mail, so neither says enough without a word for hiring."""
    by, title = _named_by(job["company"]), job["title"] or ""
    core = by.core
    if not core or (message.bulk and not HIRING_SUBJECT.search(message.subject)):
        return False
    rest = _rest_of(message.subject, job)
    if _news(message, rest):
        return False
    in_name, in_subject, titled = _names_it(message.name, core), _names_it(message.subject, core), _names_title(message.subject, title)
    named = in_name or in_subject
    if _within(message.domain, JOB_BOARDS):
        answered = A_RELAY.search(rest) is not None or YOUR_APPLICATION.search(rest) is not None
        return (named and titled or (named or titled) and answered) and not NOT_AN_ANSWER.search(rest)
    if TALK.search(rest) or (_within(message.domain, TALKED_ON) and not A_RELAY.search(rest)):
        return False
    system, alone = _a_system(message.domain), _one_persons(message)
    hiring = system or ABOUT_WORK.search(rest) is not None or HIRES.search(message.name.lower()) is not None
    # An address, or a person who writes under the employer's whole name.
    label, whole_subject = registrable(message.domain).partition(".")[0], WRITTEN_BACK.sub("", message.subject).strip()
    if label.startswith(by.joined) or (_is_the_word(label, by) or _is_the_word(message.local, by)) and (hiring or not by.common):
        return True
    if in_name and alone and " " in core:
        return True
    brief = TITLES_REST.split(title, maxsplit=1)[0].strip()
    if alone and (whole_subject.lower() in {title.strip().lower(), brief.lower()} - {""} or whole_subject and not by.common
                  and _core_name(whole_subject) in (core, by.short)):
        return True  # The title and nothing else, or the employer.
    if hiring and (named or titled or " " in brief and _names_title(message.subject, brief)):
        return True
    if system and _names_it(message.whole, core):
        return True
    # The first words of its name, "Contoso Metal" of Contoso Metal Works, and "Welder job" for a Shift Welder, from a person.
    said = f"{message.name}\n{message.subject}\n{message.whole}" if system else f"{message.name}\n{message.subject}"
    if by.short and not by.common and hiring and _names_it(said, by.short):
        return True
    if by.two and hiring and _names_it(said, by.two):
        return True
    head = brief.split()[-1] if len(brief) > FIRST_WORD else ""
    its_job = rf"\b{re.escape(head)}\s+(?:jobs?|positions?|roles?|openings?|spot|interview|work)\b"
    return bool(head) and alone and re.search(its_job, message.subject, re.I) is not None


def worth_reading(jobs: Iterable[sqlite3.Row], message: Message) -> bool:
    """Whether mail whose headers tie it to no job is read all the same, since its text may: a hiring system's, or what
    `may_concern` counts by its headers alone, or a job board's relay. Never a list of jobs."""
    if any(may_concern(job, message) for job in jobs):
        return True
    if _news(message, message.subject):
        return False
    if _within(message.domain, JOB_BOARDS):
        return A_RELAY.search(message.subject) is not None and not NOT_AN_ANSWER.search(message.subject)
    return _a_system(message.domain) and (not message.bulk or HIRING_SUBJECT.search(message.subject) is not None)


def senders_jobs(jobs: Iterable[sqlite3.Row], message: Message, domains: dict[int, set[str]]) -> tuple[list[sqlite3.Row], bool]:
    """The applications a message's sender could be writing about, and whether that's sure. An address that's one
    employer's own is never another's shorter one, and of two names, one inside the other, the longer is meant."""
    jobs = list(jobs)
    sure = [job for job in jobs if is_match(job, message, domains[job["id"]])]
    if sure:
        return sure, True
    maybe = [job for job in jobs if may_be_from(job, message) or may_be_through(job, message) or may_be_for(job, message)]
    # What only the names in it tie to a job is that job's where the subject says which.
    if not maybe and (maybe := [job for job in jobs if names_both(job, message)]):
        maybe = _named_in(message.subject, maybe) or maybe
    cores = {_core_name(job["company"]) for job in maybe}
    inside = {core for core in cores for other in cores if core.lower() != other.lower() and _names_company(other, core)}
    return [job for job in maybe if _core_name(job["company"]) not in inside], False


def _as_utc(iso: str) -> datetime:
    value = datetime.fromisoformat(iso)
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _day_sent(job) -> datetime:
    """When the day you applied began. Only the day is known, whatever hour it was recorded at."""
    return datetime.combine(day_applied(job), time.min).astimezone(UTC)


def _cutoff(job) -> datetime:
    """Mail older than your last update on a job has already been accounted for. Where that's the application itself, mail counts
    from the start of its day."""
    if job["only_applied"]:
        return _day_sent(job)
    return max(_as_utc(stamp) for stamp in (job["applied_at"], job["updated_by_you"]) if stamp)


def offer_mail_ends(job) -> date | None:
    """The last day mail from the employer whose offer you took counts: a month after you start, or three after you took it
    when no start date is written down. Until then it may take the offer back or move the start. None for any other job."""
    if job["status"] != offers.ACCEPTED:
        return None
    if start := offers.starts(job):
        return start + min(timedelta(days=AFTER_THE_START), date.max - start)
    took = day_of(job, "closed_out_at") if job["closed_out_at"] else local_day(job["status_changed_at"] or job["applied_at"])
    return took + timedelta(days=AFTER_TAKING_IT)


def tracked_jobs(conn, today: date | None = None) -> list[sqlite3.Row]:
    """The applications mail is read for: the ones still going, the offer you took, until `offer_mail_ends`, and the ghosted
    ones, whoever marked them, since a posting often comes down when the interviews begin (#747), and To do says to mark
    one that's gone quiet. `today` is the check's own, so one that runs over midnight keeps to one day.

    Each comes with `updated_by_you`, when you last moved it: a status the board check set isn't an update of yours, nor is
    Reopen (#897), nor Back a stage, nor the move that takes back (`store.taken_back`), so mail from before any of them still
    counts. And with `only_applied`, whether that was recording the application."""
    active, statuses = (", ".join("?" * len(kinds)) for kinds in (ACTIVE, STATUSES))
    settles_nothing = f"({SETTLES_NOTHING} OR id IN ({', '.join(map(str, sorted(taken_back(conn))))}))"
    rows = conn.execute(
        f"""SELECT *, COALESCE((SELECT kind = 'applied' AND id = (SELECT MIN(id) FROM events WHERE job_id = jobs.id AND kind = 'applied')
                                FROM events WHERE job_id = jobs.id AND kind IN ({statuses}) AND NOT {settles_nothing} ORDER BY id DESC LIMIT 1),
                               status_changed_at <= applied_at) AS only_applied,
                      CASE WHEN COALESCE((SELECT {settles_nothing} FROM events WHERE job_id = jobs.id AND kind IN ({statuses})
                                          ORDER BY id DESC LIMIT 1), 0)
                      THEN (SELECT ts FROM events WHERE job_id = jobs.id AND kind IN ({statuses}) AND NOT {settles_nothing}
                            ORDER BY id DESC LIMIT 1)
                      ELSE status_changed_at END AS updated_by_you
            FROM jobs WHERE {SENT} AND (status IN ({active}) OR status IN ('ghosted', ?))""",
        (*STATUSES, *STATUSES, *STATUSES, *ACTIVE, offers.ACCEPTED)).fetchall()
    today = today or date.today()
    return [row for row in rows if (ends := offer_mail_ends(row)) is None or today <= ends]


def _select(client, folder: str) -> bool:
    quoted = folder.replace('"', "")
    typ, _ = client.select(f'"{quoted}"', readonly=True)
    return typ == "OK"


def _special_folders(client) -> dict[str, str]:
    """The folders the server flags for a use (RFC 6154), such as \\All or \\Archive, by flag. Gmail flags its All Mail
    \\All in any language; Fastmail, Outlook.com and others flag an Archive. Listing folders reads nothing and changes
    nothing."""
    try:
        typ, rows = client.list()
    except (imaplib.IMAP4.error, OSError):
        return {}
    if typ != "OK":
        return {}
    found: dict[str, str] = {}
    for row in rows or []:
        line = row.decode("utf-8", "replace") if isinstance(row, bytes) else str(row)
        match = re.match(r'\((?P<flags>[^)]*)\)\s+(?:"[^"]*"|NIL)\s+(?P<name>.+)$', line)
        if match:
            for flag in match.group("flags").split():
                found.setdefault(flag, match.group("name").strip().strip('"'))
    return found


def named_folders(folder: str) -> list[str]:
    """The folders IMAP_FOLDER names, which may be several, separated by commas."""
    return [name.strip() for name in folder.split(",") if name.strip()]


def _choose_folders(client, creds: Credentials) -> tuple[list[str], str | None]:
    """The folders to read, and the one already open, if any. The ones IMAP_FOLDER names; else Gmail's All Mail, so a
    reply read and archived before the morning check still counts; else the folder flagged as all mail under another
    name; else the inbox and, where the server flags one, the archive, since there's no one folder that holds both."""
    if creds.folder:
        return named_folders(creds.folder), None
    if _select(client, DEFAULT_FOLDER):
        return [DEFAULT_FOLDER], DEFAULT_FOLDER
    special = _special_folders(client)
    if special.get("\\All") and _select(client, special["\\All"]):
        return [special["\\All"]], special["\\All"]
    archive = special.get("\\Archive")
    return [FALLBACK_FOLDER] + ([archive] if archive and archive != FALLBACK_FOLDER else []), None


def _search(client, since: date, before: date | None = None) -> list[bytes]:
    """The UIDs of what arrived from one day until another, which isn't included, oldest first. The days are the
    server's, whatever its time zone and whatever a message's own Date line says."""
    criteria = ["SINCE", since.strftime("%d-%b-%Y")] + (["BEFORE", before.strftime("%d-%b-%Y")] if before else [])
    typ, data = client.uid("SEARCH", *criteria)
    if typ != "OK":
        raise imaplib.IMAP4.error("The mailbox search failed.")
    return sorted(data[0].split() if data and data[0] else [], key=int)


def _to_look_at(client, since: date, today: date) -> tuple[list[bytes], date | None, int]:
    """The UIDs of the messages to read the headers of. When there are more than MAX_MESSAGES, that's the newest and
    the oldest, at least a day of them, up to MAX_IN_A_DAY, then the day the oldest reach, and how many are between."""
    uids = _search(client, since)
    if len(uids) <= MAX_MESSAGES:
        return uids, None, 0
    half, days = MAX_MESSAGES // 2, (today - since).days
    while True:
        days = max(days // 2, 1)
        reach = since + timedelta(days=days)
        oldest = _search(client, since, reach)
        if len(oldest) <= half:
            break
        if days == 1:
            if len(oldest) > MAX_IN_A_DAY:
                oldest, reach = oldest[:half], since
            break  # A day this full is read whole, or no check would ever get past it.
    chosen = set(oldest) | set(uids[-max(MAX_MESSAGES - len(oldest), half):])
    return sorted(chosen, key=int), reach, len(uids) - len(chosen)


def _arrived(answer: Any) -> datetime | None:
    """When a message reached the mailbox, as the server's answer about it says, or None where it doesn't."""
    found = ARRIVED_IN_RESPONSE.search(answer) if isinstance(answer, bytes) else None
    try:
        return datetime.strptime(found.group(1).decode().strip(), "%d-%b-%Y %H:%M:%S %z").astimezone(UTC) if found else None
    except (ValueError, OverflowError):
        return None


def read_messages(client, uids: list[bytes], own_address: str) -> list[Message]:
    messages = []
    for start in range(0, len(uids), BATCH_SIZE):
        chunk = b",".join(uids[start:start + BATCH_SIZE]).decode()
        typ, data = client.uid("FETCH", chunk, HEADER_FETCH)
        if typ != "OK":
            raise imaplib.IMAP4.error("Reading message headers failed.")
        for part in data:
            if isinstance(part, tuple):
                message = parse_headers(part[1])
                if message and message.address != own_address:
                    uid = UID_IN_RESPONSE.search(part[0] if isinstance(part[0], bytes) else b"")
                    message.uid = uid.group(1).decode() if uid else ""
                    message.arrived = _arrived(part[0])
                    messages.append(message)
    return messages


def colleague(sender: str, own: str = "") -> Callable[[str], bool]:
    """Whether whoever wrote a message `sender` forwards is on the sender's side: the sender, or someone at the same
    company's domain. `own` is the mailbox's address, which never is. Anyone may have an address at a free mail domain or
    a hiring system's, so there only the sender's own counts."""
    domain = sender.rpartition("@")[2]
    shared = free_mail(domain) or _within(domain, ATS_DOMAINS)

    def ours(writer: str) -> bool:
        return writer != own and (writer == sender or not shared and registrable(writer.rpartition("@")[2]) == registrable(domain))
    return ours


def text_of(raw: bytes, subject: str = "", ours: Callable[[str], bool] | None = None) -> str:
    """The plain text of a raw message, with one it forwards from a colleague (`mailtext.body_text`), or its HTML made
    plain where it has no plain part, or one that says nothing (`mailtext.only_points_to_the_html`). "" when neither can
    be read, as with one cut off in the middle of its encoding."""
    def part_of(*kinds: str) -> tuple[str, bool]:
        """The first of `kinds` it has, and whether that's its HTML."""
        try:
            part = email.message_from_bytes(raw, policy=email.policy.default).get_body(preferencelist=kinds)
            content = part.get_content() if part else ""
            return content if isinstance(content, str) else "", bool(part and part.get_content_subtype() == "html")
        except (ValueError, TypeError, AttributeError, IndexError, LookupError, UnicodeError, AssertionError):
            return "", False

    content, html = part_of("plain", "html")
    text = mailtext.body_text(content, html=html, subject=subject, colleague=ours) if content else ""
    if html or not mailtext.only_points_to_the_html(content):
        return text
    return mailtext.body_text(part_of("html")[0], html=True, subject=subject, colleague=ours) or text


def read_bodies(client, messages: list[Message], own: str = "") -> list[Message]:
    """Read the start of each message's text, one at a time so each answer is known to be its own. The newest to arrive
    come first, up to MAX_BODIES. Returns the rest, which nothing should be made of until they're read."""
    newest = sorted((message for message in messages if message.uid), key=lambda message: int(message.uid), reverse=True)
    for message in newest[:MAX_BODIES]:
        typ, data = client.uid("FETCH", message.uid, BODY_FETCH)
        if typ != "OK":
            raise imaplib.IMAP4.error("Reading a message's text failed.")
        raw = next((part[1] for part in data or () if isinstance(part, tuple) and isinstance(part[1], bytes)), b"")
        message.body = text_of(raw, message.subject, colleague(message.address, own))
    return newest[MAX_BODIES:]


def a_shops_subject(subject: str) -> bool:
    """Whether a subject is an order, a delivery or a return, and not about hiring or the job."""
    return (SHOP_SUBJECT.search(subject) is not None and not HIRING_SUBJECT.search(subject)
            and (AN_ORDER.search(subject) is not None or not ABOUT_THE_JOB.search(subject)))


def _one_persons(message: Message) -> bool:
    """Whether a message's address may be one person's, such as dana@: not a hiring system's, and none SENDS_TO_ALL knows. What's
    left out of their mail is left out only when it's plain."""
    return not _within(message.domain, ATS_DOMAINS) and SENDS_TO_ALL.search(message.local) is None


def from_the_shop(message: Message, about: Iterable[Mapping[str, Any] | sqlite3.Row] = ()) -> bool:
    """Whether a message is an order, a delivery or a return of the employer's shop. No shop writes from a person's address, a
    hiring one such as hr@ or a hiring system, and the names of the jobs it may be `about` say nothing: a delivery driver's
    road test is no delivery."""
    about = list(about)
    if _within(message.domain, ATS_DOMAINS + hosts.SERVICES) or HIRES.search(message.local):
        return False
    if _one_persons(message) and not SELLS.search(message.local) and not any(message.local in own_names(job["company"]) for job in about):
        return False
    return all(map(a_shops_subject, [message.subject, *(_rest_of(message.subject, job) for job in about)]))


def may_answer(message: Message, jobs: list[sqlite3.Row], domains: dict[int, set[str]]) -> bool:
    """Whether a message matches an application closely enough to be worth reading: never an order from the employer's
    shop, and never one from before you applied. One from before your last update on the job is read too, since Activity says it
    came where no check had read it (`record_matches`)."""
    about = senders_jobs(jobs, message, domains)[0]
    return _since_you_applied(message, about) and not from_the_shop(message, about)


def _since_you_applied(message: Message, about: Iterable[sqlite3.Row]) -> bool:
    return any(message.date >= _day_sent(job) for job in about)


def _start(jobs: list[sqlite3.Row], cfg: dict[str, Any], today: date, last: Place, mailbox: str) -> date:
    """The day to search from: `lookback_days` ago, or where the last check stopped if that's earlier, and never before
    you applied to the first of them. A place kept for another mailbox, or by a clock that was ahead, says
    nothing of what was read in this one, and nor does a check that kept none, so then it's the earliest last update of
    any of them."""
    # The server's day may be the one before ours, so each starts a day early and _cutoff decides.
    earliest, sent = (min(map(since, jobs)).astimezone(UTC).date() - timedelta(days=1) for since in (_cutoff, _day_sent))
    usual = today - timedelta(days=cfg.get("inbox", {}).get("lookback_days", DEFAULT_LOOKBACK_DAYS) + 1)
    if last.start is None and not last.checked:
        return max(usual, sent)
    if last.start is None or last.mailbox != mailbox or last.start > today:
        return earliest
    return max(min(usual, last.start), sent)


def _read_mailbox(creds: Credentials, jobs: list[sqlite3.Row], cfg: dict[str, Any], client_factory,
                  wanted: Callable[[Message], bool], at: datetime, last: Place) -> tuple[list[Message], int, str, Place]:
    """The messages `wanted` picks, with their text, then how many headers were read, the folders, and where this check
    stopped. `last` is where the one before it did."""
    client = client_factory(creds)
    try:
        typ, _ = client.login(creds.user, creds.password)
        if typ != "OK":
            raise imaplib.IMAP4.error("Login refused.")
        folders, selected = _choose_folders(client, creds)
        shown = ", ".join(folders)
        messages: list[Message] = []
        headers = left = unseen = 0
        today = at.astimezone(UTC).date()
        mailbox = hashlib.sha256(json.dumps([creds.host, creds.user.lower(), folders]).encode()).hexdigest()[:20]
        since = _start(jobs, cfg, today, last, mailbox) if jobs else None
        reached: list[date] = []
        newest = datetime.combine(since or today, time.min, UTC)
        for folder in folders:
            if folder != selected and not _select(client, folder):
                raise imaplib.IMAP4.error(f"Couldn't open the folder {folder}.")
            if since is None:
                continue  # Still logged in and opened each folder, so setup can be tested before the first application.
            # A UID means something only in its own folder, so each folder's matches are read while it's open.
            uids, reach, between = _to_look_at(client, since, today)
            found = read_messages(client, uids, creds.user.lower())
            headers += len(found)
            unseen += between
            reached += [reach] if reach else []
            newest = max([newest, *(message.arrived or message.date for message in found)])
            matches = [message for message in found if wanted(message)]
            unread = {message.uid for message in read_bodies(client, matches, creds.user.lower())}
            left += len(unread)
            messages += [message for message in matches if message.uid not in unread]
        if since is None:
            return messages, headers, shown, Place(start=last.start, mailbox=last.mailbox)
        if left:
            start = since  # Told by the search's own day: a waiting message's Date line is only what its sender wrote.
        elif reached:
            start = min(reached)
        else:
            # Everything there was is read, up to the newest message or today, since either this clock or a sender's
            # may be ahead. A day early again, for the server's time zone.
            start = max(since, min(newest, at).astimezone(UTC).date() - timedelta(days=1))
        return messages, headers, shown, Place(left, unseen, start, mailbox)
    finally:
        try:
            client.logout()
        except (imaplib.IMAP4.error, OSError, EOFError):
            pass


# What tells a receipt apart, as a mark that changes when any of it does. One left out by older rules is then judged again.
RECEIPT_RULES = hashlib.sha256("\n".join([Path(mailtext.__file__).read_text(encoding="utf-8"), SHOP_SUBJECT.pattern, HIRING_SUBJECT.pattern,
                                          ABOUT_THE_JOB.pattern, AN_ORDER.pattern,
                                          A_MAILING.pattern, WRITTEN_BACK.pattern, SAID_TO_ALL.pattern, STOCK_LINES.pattern, STOCK_WORDS.pattern,
                                          NOT_A_NAME.pattern, GREETING.pattern, MEANT_FOR_ONE.pattern, WHEN_OR_NUMBER.pattern, JOB_NUMBER.pattern,
                                          A_LISTS_OWN.pattern, SENDS_TO_ALL.pattern,
                                          NOBODYS.pattern, _OFFICE_HOURS.pattern, _A_CLOCK_TIME.pattern, HIRES.pattern, SELLS.pattern,
                                          A_RELAY.pattern, NOT_AN_ANSWER.pattern,
                                          NOT_YOUR_APPLICATION.pattern, YOUR_APPLICATION.pattern, AN_APPLICATION.pattern,
                                          str(WHOLE_PREVIEW), str(RECEIPT_WINDOW)]).encode()).hexdigest()[:12]


def is_receipt(message: Message, applied: Iterable[datetime], about: Sequence[sqlite3.Row] = ()) -> bool:
    """Automatic mail an application sets off, which isn't the company answering. When the message's own text is at
    hand, a receipt-like subject over a rejection or an interview invitation still counts, and a plain subject over
    "we've received your application" doesn't. `applied` is when you applied to each job it could be about: mail that
    reads as a receipt is taken for one only near one of those, but for a password reset or a sign-in code, which come
    at any time. Mail from the employer's shop, such as an order or a delivery, is left out with them.

    From an address that may be one person's, only mail that's a receipt from its first word to its last is one: anyone may
    answer with "we got your application" and then say when to come. `about` are the jobs whose names may be in it."""
    if from_the_shop(message, about):
        return True
    reads_as_one = message.kind() == mailtext.reply_kind(message.subject, message.whole) == mailtext.RECEIPT
    if reads_as_one and mailtext.ACCOUNT_SUBJECT.search(message.subject):
        return True
    if not any(abs(message.date - when) <= RECEIPT_WINDOW for when in applied):
        return False
    if _a_machines(message):
        return _a_machines_receipt(message, about, reads_as_one)
    return reads_as_one and (not _one_persons(message) or _only_a_receipt(message, about))


def _a_machines(message: Message) -> bool:
    """Whether no person reads or writes from a message's address: no-reply@, or a hiring system's."""
    return NOBODYS.search(message.local) is not None or _within(message.domain, ATS_DOMAINS + hosts.OTHER_SYSTEMS + hosts.PAYROLL_AND_SMALLER)


def _a_machines_receipt(message: Message, about: Sequence[sqlite3.Row], reads_as_one: bool) -> bool:
    """Whether mail from a machine's address is a receipt: one in whatever words, where all of its text is at hand."""
    subject, text = message.subject, message.body or message.snippet
    for job in about:
        subject, text = _without_names(subject, job), _without_names(text, job)
    sent = message.date.date()

    def to_come(part: str) -> bool:
        days = [when for _start, _end, when in (*deadline._dates(part), *deadline._guessed(part, sent))]
        return any(day > sent for day in days) or not days and _A_CLOCK_TIME.search(_OFFICE_HOURS.sub(" ", part)) is not None
    if not reads_as_one and (not message.body and len(message.snippet) >= WHOLE_PREVIEW or message.kind() == mailtext.REJECTION):
        return False
    return mailtext.a_machines_receipt(subject, text, to_come, reads_as_one)


def _only_a_receipt(message: Message, about: Sequence[sqlite3.Row]) -> bool:
    """Whether all of a message is a receipt's (`mailtext.only_a_receipt`), its whole text at hand."""
    if not message.body and len(message.snippet) >= WHOLE_PREVIEW:
        return False
    subject, text = message.subject, message.body or message.snippet
    if greeting := GREETING.match(text):
        text = text[greeting.end():]
    for job in about:
        subject, text = _without_names(subject, job), _without_names(text, job)
    return mailtext.only_a_receipt(subject, text, (message.name, message.local))


def is_mailing(message: Message, about: Sequence[sqlite3.Row]) -> bool:
    """Whether this is plainly mail an employer sends everyone on its list. When it isn't plain, it's no mailing and shows: an
    employer asks you to complete your profile when your application waits on it, too. So its subject has to be a mailing's
    (A_MAILING) without the titles of the jobs it may be `about`, its address one that writes to many, and its whole text at
    hand and all of it a mailing's (`_said_to_all`), with no job of yours by its title, and no time, day or phone number."""
    if not has_a_mailings_subject(message.subject, about) or not _writes_to_many(message, about):
        return False
    if not message.body and len(message.snippet) >= WHOLE_PREVIEW:
        return False
    if any(map(_says_when_or_number, [*(_rest_of(message.subject, job) for job in about), message.whole])):
        return False
    return _said_to_all(message.whole) and not _named_in(message.whole, list(about))


def has_a_mailings_subject(subject: str, about: Iterable[Mapping[str, Any] | sqlite3.Row]) -> bool:
    """Whether a subject is all a mailing's, without the names and titles of the jobs its mail may be `about`. That alone
    doesn't leave mail out (`is_mailing`), but To do puts it after other mail with no label (`pagestate._reply_orders`)."""
    subjects = [_rest_of(subject, job) for job in about]
    return (not WRITTEN_BACK.match(subject) and all(map(A_MAILING.search, subjects))
            and not any(MEANT_FOR_ONE.search(rest) or _unlike_a_mailing(A_MAILING.sub(" ", rest)) for rest in subjects))


SOON = 7  # The days ahead that a day in a subject counts as soon.
_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_A_WEEKDAY = re.compile(r"(?<!black )(?<!cyber )(?<!happy )(?<!every )"
                        r"\b(mon|tue(?:s)?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:day)?\b(?!['\u2019]?s\b)", re.I)
_A_NEAR_DAY = re.compile(r"\b(?:(today|tonight|this (?:morning|afternoon|evening))|(tomorrow))\b", re.I)
_MONTH_AND_DAY = re.compile(r"(?<![\w/.,$-])(1[0-2]|0?[1-9])/(3[01]|[12]\d|0?[1-9])(?![\w/%])")


def soon(subject: str, sent: date, today: date) -> bool:
    """Whether a subject gives a day or a time from `today` to a week on, as mail `sent` that day has it: "Friday" is the first
    one after it was sent, and a time alone is that day's or the next one's."""
    def ahead(when: date) -> bool:
        return 0 <= (when - today).days <= SOON
    days = [when for _start, _end, when in (*deadline._dates(subject), *deadline._guessed(subject, sent))]
    for month, day in _MONTH_AND_DAY.findall(subject):
        with suppress(ValueError):  # 2/30
            days.append(date(sent.year + (int(month) < sent.month - 6), int(month), int(day)))
    if days:
        return any(map(ahead, days))
    if near := _A_NEAR_DAY.search(subject):
        return ahead(sent + timedelta(days=1 if near[2] else 0))
    if found := _A_WEEKDAY.search(subject):
        return ahead(sent + timedelta(days=(_WEEKDAYS.index(found[1][:3].lower()) - sent.weekday()) % 7))
    return _A_CLOCK_TIME.search(subject) is not None and 0 <= (today - sent).days <= 1


def subject_of(detail: str) -> str:
    """The subject in a possible reply's timeline line (`Message.detail`)."""
    return detail.partition(" | Subject: ")[2].rpartition(" | Date: ")[0]


def _says_when_or_number(text: str) -> bool:
    """Whether a text gives a time, a day of a month or a phone number, but for those any list of jobs has: an interview's
    details may be nothing else."""
    return WHEN_OR_NUMBER.search(A_LISTS_OWN.sub(" ", JOB_NUMBER.sub(" ", text))) is not None


def _said_to_all(text: str) -> bool:
    """Whether a text is a mailing's from start to end: each line made of its words alone (`_unlike_a_mailing`), and the last
    of them about openings or a profile, since a name there may be someone's own."""
    text = GREETING.sub("", mailtext.WRAPPED.sub(" ", text), count=1)
    said = [part for part in map(str.strip, mailtext.SENTENCE_END.split(text)) if part]
    return bool(said) and SAID_TO_ALL.search(said[-1]) is not None and not any(map(_unlike_a_mailing, said))


def _unlike_a_mailing(line: str) -> bool:
    """Whether a line has a word no mailing is sure to have, or one that may be meant for you. A capital makes a name, as of a
    job or a town. The first word of a line has one anyway, so it's taken for a name only in a line of names: "Buyer in Fargo"."""
    line = re.sub("[\u2018\u2019\u02bc]", "'", line)
    rest = STOCK_LINES.sub(" ", line)
    words = re.findall(r"[^\W\d_][\w'-]*", rest)
    known = [STOCK_WORDS.fullmatch(word) is not None for word in words]
    if words and not known[0] and any(word[0].islower() and word not in ("and", "at", "in", "of") for word in words):
        return True
    return MEANT_FOR_ONE.search(rest) is not None or any(
        not stock and (word[0].islower() or NOT_A_NAME.fullmatch(word) is not None) for word, stock in zip(words, known, strict=True))


def _writes_to_many(message: Message, about: Iterable[sqlite3.Row]) -> bool:
    """Whether a message's address is a list's, a hiring system's or a department's, such as careers@, not one person's."""
    return (message.bulk or _within(message.domain, ATS_DOMAINS) or SENDS_TO_ALL.search(message.local.lower()) is not None
            or any(message.local.lower() in spelt(_core_name(job["company"])) for job in about))


def _words(text: str) -> str:
    return " " + " ".join(re.findall(r"[a-z0-9]+", (text or "").lower())) + " "


@lru_cache(maxsize=4096)
def _title_words(title: str) -> str:
    return _words(title)


def _names_title(subject: str, title: str) -> bool:
    words = _title_words(title)
    return words.strip() != "" and words in _words(subject)


def _other_jobs(conn, matched: list[sqlite3.Row]) -> list[sqlite3.Row]:
    """The applications at the same companies other than these, such as one you've heard back on. Prospects never sent are
    left out, so mail naming one isn't hidden when it's about an application you did send."""
    ids, companies = {job["id"] for job in matched}, {company_key(job["company"]) for job in matched}
    rows = conn.execute(f"SELECT id, company, title FROM jobs WHERE {SENT}").fetchall()
    return [row for row in rows if row["id"] not in ids and company_key(row["company"]) in companies]


def _named_in(text: str, jobs: list[sqlite3.Row]) -> list[sqlite3.Row]:
    """The jobs whose whole title a text names. "Senior Data Analyst" doesn't name a Data Analyst too."""
    words, found = _words(text), set()
    for title in sorted({_words(job["title"]) for job in jobs}, key=len, reverse=True):
        if title.strip() and title in words:
            found.add(title)
            words = words.replace(title, " | ")
    return [job for job in jobs if _words(job["title"]) in found]


def _belongs_to(conn, about: list[sqlite3.Row], message: Message, since: Callable[[Any], datetime] = _cutoff) -> list[sqlite3.Row]:
    """Of the applications a message's sender could be writing about, the ones whose timelines it goes on. The subject
    decides, then the text (#845). Closed ones are looked for in both, since one's title may hold a live one's. A
    rejection whose text names only one that's closed goes on none, where other mail still goes on them all, since it
    may be asking for something. Mail from before `since` on a job is on none."""
    matched = [job for job in about if message.date >= since(job)]
    if not matched:
        return []
    others = _other_jobs(conn, matched)
    ids = {job["id"] for job in matched}
    if named := _named_in(message.subject, matched + others):
        return [job for job in named if job["id"] in ids]
    # A check may meet it again before it has read its text, or once the job it was about is answered.
    lines = message.detail(), message.detail(exact=False)
    have = conn.execute("SELECT jobs.* FROM events JOIN jobs ON jobs.id = job_id WHERE kind = ? AND detail IN (?, ?)",
                        (REPLY_DETECTED, *lines)).fetchall()
    kept = conn.execute("SELECT excerpt FROM reply_mail WHERE detail IN (?, ?) ORDER BY detail = ? DESC", (*lines, lines[0])).fetchone() if have else None
    text = message.text or (kept["excerpt"] or "" if kept else "")
    in_text = {job["id"] for job in _named_in(text, matched + have + others)} & {*ids, *(job["id"] for job in have)}
    if in_text:
        return [job for job in matched if job["id"] in in_text]
    if message.kind() == mailtext.REJECTION:
        # One whose title is part of a live one's may be that one, cut short.
        closed = [job for job in others if not any(_names_title(live["title"], job["title"]) for live in matched)]
        if _named_in(text, closed):
            return []
    return _live_first(_sent_by_then(matched, have, message), have)


def _came_before(conn, about: list[sqlite3.Row], message: Message) -> list[sqlite3.Row]:
    """The jobs a message would have been on, had it been read before your last update there. None once it's on any timeline as a
    reply: a check had read it, so you had seen it, and that update settled it (#770)."""
    early = [job for job in _belongs_to(conn, about, message, _day_sent) if message.date < _cutoff(job)]
    if early and conn.execute("SELECT 1 FROM events WHERE kind = ? AND detail IN (?, ?) LIMIT 1",
                              (REPLY_DETECTED, message.detail(), message.detail(exact=False))).fetchone():
        return []
    return early


def _receipts_jobs(about: list[sqlite3.Row], message: Message) -> list[sqlite3.Row]:
    """The jobs a receipt is for: those it names, or else the ones applied to nearest when it came."""
    since = [job for job in about if message.date >= _day_sent(job)]
    named = _named_in(message.subject, since) or _named_in(message.text, since)
    apart = {job["id"]: abs(message.date - _as_utc(job["applied_at"])) for job in since}
    return named or [job for job in since if apart[job["id"]] == min(apart.values())]


def _sent_by_then(matched: list[sqlite3.Row], have: list[sqlite3.Row], message: Message) -> list[sqlite3.Row]:
    """Mail that names no title and came before an application was recorded, on the same day, is about one there that was
    already sent, where there is one: it may be on that one's timeline from a check made since."""
    early = {job["id"] for job in matched if message.date < _as_utc(job["applied_at"])}
    others = {job["id"] for job in [*matched, *have]} - early
    return [job for job in matched if job["id"] not in early] if others else matched


def _live_first(matched: list[sqlite3.Row], have: list[sqlite3.Row]) -> list[sqlite3.Row]:
    """Mail that names no title is about the application still going at that employer, not a ghosted
    one, maybe from months ago (#747). A ghosted one gets it when no other there has it (`have`): once the live one is
    answered, a check that reads the mail again finds only the ghosted one left. An offer you took isn't still going, so
    it takes no mail from either (#951)."""
    ids = {job["id"] for job in matched if job["status"] == "ghosted"}
    others = [job for job in [*(job for job in matched if job["id"] not in ids), *have] if job["status"] != offers.ACCEPTED]
    has_it, taken = {job["id"] for job in others}, {company_key(job["company"]) for job in others}
    return [job for job in matched if job["id"] not in ids or job["id"] in has_it or company_key(job["company"]) not in taken]


def _lines(message: Message) -> set[str]:
    """The lines a message may be on a timeline under: its own, or one to the minute, as they were all kept once."""
    return {message.detail(), message.detail(exact=False)}


def _on_timelines(conn, jobs: list[sqlite3.Row], kinds: Sequence[str] = (REPLY_DETECTED,)) -> dict[int, set[str]]:
    """The mail already on each job's timeline, as a possible reply, or as one of these `kinds` of event."""
    return {job["id"]: {row["detail"] for row in conn.execute(
        f"SELECT detail FROM events WHERE job_id = ? AND kind IN ({', '.join('?' * len(kinds))})", (job["id"], *kinds),
    )} for job in jobs}


def _concerned(jobs: Sequence[sqlite3.Row], message: Message) -> list[sqlite3.Row]:
    """The applications a message no address ties to a job may be about (`may_concern`), since your last update on each: those the
    subject names, where it names any."""
    found = [job for job in jobs if message.date >= _cutoff(job) and may_concern(job, message)]
    return _named_in(message.subject, found) or found


def _note_left_out(conn, kind: str, jobs: list[sqlite3.Row], message: Message) -> bool:
    """Say on each job's timeline that a message was left out, and why: its sender, subject and date, and nothing it says. Once
    for each message, whichever the reason. Whether any of them hadn't said it yet."""
    lines, new = tuple(sorted(_lines(message))), False
    for job in jobs:
        if not conn.execute(f"SELECT 1 FROM events WHERE job_id = ? AND kind IN (?, ?, ?, ?) AND detail IN ({', '.join('?' * len(lines))})",
                            (job["id"], REPLY_DETECTED, READ_AS_RECEIPT, CAME_BEFORE, MAY_BE_ABOUT, *lines)).fetchone():
            log_event(conn, job["id"], kind, message.detail())
            new = True
    return new


def record_matches(conn, jobs: list[sqlite3.Row], messages: Sequence[Message], cfg: dict[str, Any],
                   contacts: dict[str, set[str]] | None = None, domains: dict[int, set[str]] | None = None,
                   left: LeftOut | None = None, scam: Callable[[Message], bool] = lambda message: False) -> list[dict[str, Any]]:
    """Add each new match to its job's timeline. This never touches a job's status.

    Receipts and an employer's mailings are left out, but a receipt that comes long after you applied is shown with
    no label. When a message matches several applications at one company and its subject names some of their titles,
    only those get it. A subject that names another job at that company, such as one already closed, goes to none of
    them. Otherwise there's no telling which it's about, so they all do, but for one marked ghosted beside one still going (_live_first).

    Beside each match goes what kind of reply it looks like and the start of its text, kept under the timeline line
    it belongs to, never in it, so the timeline stays the sender's headers alone.

    Mail that only may be from the employer (`may_be_from`) goes on with no label, and not at all when `scam` says it
    looks like one.

    What's left out isn't left out in silence. A receipt, and mail from before your last update that no check had read, each
    get a line of their own on the job's timeline (`_note_left_out`), which is no reply: nothing counts it and To do never
    shows it. `left`, when given, gains the mark of each message left out, by why. What you bought is nobody's business
    there, so an order is only counted, and so is a mailing.

    `domains` is `all_domains()`, where the caller has it already. Everything is matched before anything is written, so the
    database is never held while it is."""
    domains = all_domains(jobs, cfg, contacts) if domains is None else domains
    left = LeftOut() if left is None else left
    seen = _on_timelines(conn, jobs)
    matches, noted = [], []
    for message in messages:
        about, sure = senders_jobs(jobs, message, domains)
        if not about and (concerned := _concerned(jobs, message)):
            if scam(message):
                left.add(SCAMS, message)
            elif is_receipt(message, (_as_utc(job["applied_at"]) for job in concerned), concerned):
                left.add(RECEIPTS, message)
            else:
                noted.append((MAY_BE_ABOUT, message, concerned))
            continue
        if not about:
            left.met.add(NO_ONES + message.mark())
        targets = _belongs_to(conn, about, message)
        before = [] if targets else _came_before(conn, about, message)
        if not targets and not before:
            continue
        # Every application there counts unless the subject names one, since a receipt a minute older than the one it's
        # for isn't mail about another.
        # Someone you put on the job writes to you, whatever they call it: a recruiter's "3 more roles for you" is an answer.
        known = any(message.address.lower() in domains[job["id"]] for job in about)
        if from_the_shop(message, about):
            left.add(ORDERS, message)
        elif not sure and scam(message):
            left.add(SCAMS, message)
        elif not known and is_mailing(message, about):
            left.add(MAILINGS, message)
        elif is_receipt(message, (_as_utc(job["applied_at"]) for job in _named_in(message.subject, about) or about), about):
            noted.append((READ_AS_RECEIPT, message, _receipts_jobs(about, message)))
        elif targets:
            matches.append((message, targets, sure))
        else:
            noted.append((CAME_BEFORE, message, before))
    talked = interviews.interviewed(conn, booked=True) if matches else set()
    forget_old_text(conn)
    found = []
    for message, targets, sure in matches:
        detail = message.detail()
        # After an interview at any of them, since its one label shows on each (#846).
        kind = message.kind(any(job["id"] in talked for job in targets))
        if kind == mailtext.RECEIPT or not sure:
            kind = ""  # A late one, or maybe not theirs, so there's no telling.
        elif kind == mailtext.REJECTION and any(job["status"] in ("offer", offers.ACCEPTED) for job in targets):
            kind = ""  # With an offer on the table or taken, "unfortunately we can't move on base" is an answer to what you asked.
        for job in targets:
            if had := _lines(message) & seen[job["id"]]:
                if message.text:
                    # First recorded without its text, by a check that couldn't read it, so this is what it says.
                    conn.execute("UPDATE reply_mail SET kind = ?, excerpt = ? WHERE detail = ? AND kind = '' AND ts >= ?",
                                 (kind, message.excerpt(), detail if detail in had else had.pop(), _old_text()))
                continue
            seen[job["id"]].add(detail)
            # One left out before, by other rules or by an update since taken back, isn't said to be left out any more.
            conn.execute("DELETE FROM events WHERE job_id = ? AND kind IN (?, ?, ?) AND detail IN (?, ?)",
                         (job["id"], READ_AS_RECEIPT, CAME_BEFORE, MAY_BE_ABOUT, detail, message.detail(exact=False)))
            log_event(conn, job["id"], REPLY_DETECTED, detail)
            conn.execute("INSERT OR REPLACE INTO reply_mail (detail, ts, kind, excerpt) VALUES (?, ?, ?, ?)",
                         (detail, now(), kind, message.excerpt()))
            found.append({"job_id": job["id"], "company": job["company"], "sender": message.address, "kind": kind,
                          "mail": message.mark(), "message_id": getattr(message, "message_id", "")})
    for kind, message, targets in noted:
        if kind == MAY_BE_ABOUT:
            left.met.add(NO_ONES + message.mark())
            if _note_left_out(conn, kind, targets, message):
                left.about[message.mark()] = tuple(dict.fromkeys(job["company"] for job in targets))
            continue
        left.add(RECEIPTS if kind == READ_AS_RECEIPT else BEFORE, message, _note_left_out(conn, kind, targets, message))
    return found


def emails(found: Sequence[dict[str, Any]]) -> int:
    """How many emails a check's matches are, since one that may be about several jobs is a match on each."""
    return len({hit.get("mail") or f"match {number}" for number, hit in enumerate(found)})


def _old_text() -> str:
    """The time before which kept text is cleared."""
    return (datetime.now(UTC) - timedelta(days=mailtext.KEEP_DAYS)).isoformat(timespec="seconds")


def forget_old_text(conn) -> None:
    """Clear the text kept from mail read more than `mailtext.KEEP_DAYS` ago. What kind of reply it looked like stays."""
    cutoff = _old_text()
    conn.execute("UPDATE reply_mail SET excerpt = '' WHERE ts < ? AND excerpt != ''", (cutoff,))
    conn.execute("UPDATE mail_alerts SET excerpt = '' WHERE ts < ? AND excerpt != ''", (cutoff,))


def _record_status(conn, error: str = "", count: int = 0, source_key: str = SOURCE_KEY, company: str = "Email replies") -> None:
    """Reported beside the job boards: a dead login must not look like a quiet inbox."""
    ts = now()
    conn.execute(
        """INSERT INTO source_status (source_key, company, last_run, last_ok, last_error, last_count)
           VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT (source_key) DO UPDATE SET last_run = excluded.last_run, last_error = excluded.last_error,
               last_count = excluded.last_count, last_ok = COALESCE(excluded.last_ok, last_ok)""",
        (source_key, company, ts, None if error else ts, error[:300], count),
    )


def _last_read(conn) -> tuple[set[str], Place]:
    """The marks of the mail the last good check left out by the rules it would use now, and where it stopped."""
    try:
        last = json.loads(get_meta(conn, READ_META) or "{}")
    except ValueError:
        last = {}
    last = last if isinstance(last, dict) else {}
    receipts = last.get("receipts") if last.get("rules") == RECEIPT_RULES else None
    left, unseen = (count if isinstance(count, int) else 0 for count in (last.get("left"), last.get("unseen")))
    try:
        start = date.fromisoformat(str(last.get("start")))
    except ValueError:
        start = None
    status = conn.execute("SELECT last_ok FROM source_status WHERE source_key = ?", (SOURCE_KEY,)).fetchone()
    return (set(map(str, receipts)) if isinstance(receipts, list) else set(),
            Place(left, unseen, start, str(last.get("mailbox")), bool(status and status["last_ok"])))


def unread_note(conn) -> str:
    """What the Sources tab says when the last check found more than it reads at once, or ""."""
    place = _last_read(conn)[1]
    left, unseen, said = place.left, place.unseen, []
    if left:
        said.append(f"{left} older message{'' if left == 1 else 's'} that may be {'a reply' if left == 1 else 'replies'} "
                    f"{'wasn' if left == 1 else 'weren'}'t read this time. {'A later check reads it' if left == 1 else 'Later checks read them'}.")
    if unseen:
        said.append(f"{unseen} message{' wasn' if unseen == 1 else 's weren'}'t looked at, since there were more than one check "
                    "takes in. Later checks go on through them.")
    return " ".join(said)


def _describe(err: Exception, creds: Credentials) -> str:
    text = f"{type(err).__name__}: {err}"
    for secret in {creds.password, creds.user}:
        text = text.replace(secret, "***")
    return text[:300]


def run(conn, cfg: dict[str, Any], path: Path | None = None, client_factory=open_client, at: datetime | None = None,
        scam: Callable[[Message], bool] = lambda message: False, lookalike: Callable[[Message, list[sqlite3.Row]], bool] = lambda message, jobs: False,
        ) -> dict[str, Any]:
    """One scan, as of `at` or else now, with `scam` as `record_matches` takes it. `lookalike` says whether mail that's no
    employer's here is from an address that only looks like one's, which is counted, since no warning says so. Returns
    {"state": "not_configured" | "error" | "ok", ...} and never raises for mail trouble."""
    try:
        creds = load_credentials(path or CREDENTIALS_PATH)
    except NotConfigured as err:
        conn.execute("DELETE FROM source_status WHERE source_key = ?", (SOURCE_KEY,))
        conn.commit()
        return {"state": "not_configured", "message": str(err)}
    except UnsafeCredentials as err:
        _record_status(conn, error=str(err))
        conn.commit()
        return {"state": "error", "message": str(err)}

    at = at or datetime.now(UTC)
    jobs = tracked_jobs(conn, at.astimezone().date())
    contacts = interviews.addresses(conn)
    domains = all_domains(jobs, cfg, contacts)
    seen, noted = _on_timelines(conn, jobs), _on_timelines(conn, jobs, (READ_AS_RECEIPT, CAME_BEFORE))
    listed = _on_timelines(conn, jobs, (MAY_BE_ABOUT,))
    (known, last), back = _last_read(conn), mail_read_back(conn)
    left = LeftOut(known)
    if back and last.start:  # An application recorded late may have been answered before the last check began (#770).
        last = dataclasses.replace(last, start=min(last.start, back - timedelta(days=1)))

    def wanted(message: Message) -> bool:
        """Whether there's anything to read a message for: it may be a reply, and no check has judged it yet."""
        about, _ = senders_jobs(jobs, message, domains)  # As `may_answer` has it, which asks only once for each message here.
        if not _since_you_applied(message, about):
            if about:
                return False
            if lookalike(message, jobs):
                left.add(LOOKALIKES, message)
                return False
            if NO_ONES + message.mark() in known and not back:
                left.met.add(NO_ONES + message.mark())
                return False
            since = [job for job in jobs if message.date >= _cutoff(job)]
            return bool(since) and worth_reading(since, message) and not any(_lines(message) & listed[job["id"]] for job in since)
        if from_the_shop(message, about):
            left.add(ORDERS, message)
            return False
        if message.mark() in known:
            left.met.add(message.mark())  # Kept for as long as the mailbox search still finds it.
            return False
        if targets := _belongs_to(conn, about, message):
            return any(not _lines(message) & seen[job["id"]] for job in targets)
        return any(not _lines(message) & noted[job["id"]] for job in _came_before(conn, about, message))

    try:
        # Nothing is written until the network is done, so a slow mailbox never holds the database.
        messages, headers, folder, place = _read_mailbox(creds, jobs, cfg, client_factory, wanted, at, last)
    except (imaplib.IMAP4.error, OSError, EOFError, UnicodeError) as err:
        message = _describe(err, creds)
        _record_status(conn, error=message)
        conn.commit()
        return {"state": "error", "message": message}

    found = record_matches(conn, jobs, messages, cfg, contacts, domains, left, scam)
    _record_status(conn, count=headers)
    if place.unseen:
        left.met |= known  # One among those not looked at would be read again.
    set_meta(conn, READ_META, json.dumps({"receipts": sorted(left.met), "rules": RECEIPT_RULES, "left": place.left, "unseen": place.unseen,
                                          "start": place.start and place.start.isoformat(), "mailbox": place.mailbox}))
    mail_was_read_back(conn, back)
    set_meta(conn, FOLDER_META, json.dumps({"host": creds.host, "folders": folder}))
    conn.commit()
    return {"state": "ok", "folder": folder, "jobs": len(jobs), "messages": headers, "found": found, "left": place.left, "not_shown": left.counts(),
            "about": list(left.about.values())}
