"""Signs a posting isn't a real opening: a talent pool, a listing kept up all year, or a scam's tells.

The boards Pyrite reads belong to the employers, so most of what they list is real. What isn't
says so in its own words: "a general application", "we don't have an open position at the
moment", "an evergreen role we keep open on an ongoing basis". Each pattern here was checked
against thousands of real postings, so ordinary phrases that share a word ("evergreen content",
"building a talent pipeline", "applications are reviewed on a rolling basis") don't count.

Scam postings rarely reach a company's own board, but a posting added by hand can come from
anywhere. A tell is the posting asking you to pay, to give your bank details or ID before there's a
job (asks.py), to talk over a chat app, or to deposit a check they send you. One that says it would
never do these things is warning you about scams, not running one. Telling the two apart by their
words fails too often to act on, so a tell only marks a posting, with the sentence, and never leaves
one out.
"""
import re
from collections.abc import Callable, Iterable
from functools import lru_cache

from . import asks, tells
from .util import sentence_at

# A title that names no job at all.
NO_OPENING_TITLE = re.compile(
    r"\b(general application|open application|speculative application|general interest|expression of interest"
    r"|talent (?:pool|community|network)|future (?:opportunities|openings|roles|positions|consideration))\b"
    r"|\bdon['’]?t see (?:a|the|your) (?:right )?(?:role|job|position|fit)\b",
    re.I,
)
# A posting that says there's no opening behind it. "No current openings that match your skills" is about you, and a
# general application you can send as well is another way in, not this one.
NO_OPENING_TEXT = re.compile(
    r"\b(?:we )?(?:don['’]?t|do not|doesn['’]?t|does not) (?:currently )?have (?:an? |any )?(?:open|current|active|immediate) "
    r"(?:position|role|opening|vacanc\w*|requisition)s?\b"
    r"|\bno (?:current|immediate|active) (?:openings?|vacanc\w*)\b(?!\s+(?:that|which)\s+(?:\w+\s+)?(?:match|fit|suit|align|meet)\w*\b)"
    r"|\b(?:this|the) (?:posting|position|role|requisition|listing) (?:is )?(?:not (?:for|tied to|attached to|linked to|associated with) "
    r"an? (?:specific|current|open|active|particular) (?:opening|role|position|vacancy|job)"
    r"|(?:is )?for (?:future|potential|upcoming) (?:openings|opportunities|roles|positions|needs|consideration))\b"
    r"|\b(?:use|apply (?:to|through|via|with)) this (?:posting|position|role|requisition|listing) to submit a general application\b"
    # A talent pool says so of itself, or in a sentence of its own. "This is our talent community, where…" is where to go
    # if this job isn't yours, and "a talent network used by 4,000 employers" is what the employer makes.
    r"|\bthis (?:posting|position|role|requisition|listing|job|opening) is (?:for )?(?:an? |our |the )?(?:(?:general|ongoing|evergreen) )?"
    r"(?:talent (?:pool|community|network)|general application)(?=\s*(?:[.,;:!?)–—\n-]|$)|\s+(?:for|to|so|not|only|rather|posting|requisition|listing)\b)"
    # Unless the same sentence asks you to apply for the one job that's open.
    r"(?![^.!?\n]{0,40}\bapply\b[^.!?\n]{0,30}\bfor (?:our|the|this) open (?:[\w-]+ ){0,3}(?:role|position|job|opening)\b)"
    r"|\bthis is (?:an? |our )(?:(?:general|ongoing|evergreen) )?talent (?:pool|community|network) (?:posting|requisition|listing)\b"
    r"|(?:(?<=[.!?:;]\s)|^[ \t]*)this is (?:an? |our )(?:(?:general|ongoing|evergreen) )?(?:(?:talent pool|general application)"
    r"(?:\s+for (?:future|upcoming|potential) \w+)?|talent (?:pool|community|network),? not (?:a|an open|a specific) (?:job|role|position|opening))"
    r"(?=[ \t]*(?:[.!\n]|$))",
    re.I | re.M,
)
# The sentence only supposes it: "If you see no current openings", "Even if we don't have an open role for you".
SUPPOSED = re.compile(r"\b(?:if|when|whenever|where|whether|unless|in case)\b|(?:^|[,;])\s*should\b", re.I)
# A listing kept up whether or not anyone is being hired for it right now.
EVERGREEN_TEXT = re.compile(
    r"\b(?:an?|this) [\"“'‘]?evergreen[\"”'’]? (?:role|position|posting|requisition|req|opening|job|listing)\b"
    r"|\b(?:keep|kept|remains?|stays?) (?:\w+ ){0,2}open (?:on an ongoing basis|year[- ]round|continuously|indefinitely|at all times)\b"
    r"|\b(?:accept|review|collect)\w* (?:applications|resumes|candidates) (?:for this (?:role|position) )?"
    r"(?:on an ongoing basis|year[- ]round|continuously)\b"
    r"|\bthis is a pipeline (?:role|requisition|req|posting)\b",
    re.I,
)
# The employer paying a fee, right before "pay" or before the fee: "we pay the registration fee for your license",
# "Contoso covers every training fee". Asking is still a tell when it's you, or nobody named, who pays, and so it is when
# it's people by a capitalised name for them, as "New Agents" are: a plural, unless it's one companies are called.
_PEOPLE = (r"(?i:you|they|staff|personnel|all|everyone|each|both|(?:applicant|candidate|trainee|recruit|hire|starter|employee|student"
           r"|intern|contractor|worker|agent|associate|member|participant|representative|driver)s?)")
_COMPANIES = (r"(?:Systems|Robotics|Industries|Labs|Laboratories|Technologies|Solutions|Services|Holdings|Enterprises|Electronics|Logistics"
              r"|Dynamics|Motors|Instruments|Networks|Semiconductors|Airlines|Works|Foods|Materials|Communications)")
EMPLOYER_PAYS = re.compile(
    r"(?:\b(?i:we|our\s+\w+|the\s+(?:company|employer|client|firm|organi[sz]ation|business|team))(?:['’]ll)?"
    r"(?:\s+(?:will|would|can|do|also|gladly|happily|always|even|then|fully))*"
    rf"|\b(?!{_PEOPLE}\b)(?:{_COMPANIES}|[A-Z][\w&-]*(?<![^s]s))(?:['’]ll|\s+will)(?:\s+(?:also|gladly|happily|always|even|then|fully))*)\s+$"
    r"|\b(?i:(?:covers|reimburses|pays)|(?:we|our\s+\w+|company|employer)(?:['’]ll|\s+will)?(?:\s+(?:also|gladly|fully))?\s+(?:cover|reimburse|pay))"
    r"\s+(?:[\w'’-]+\s+){0,4}$")
SCAM_TEXT = (
    ("Asks you to pay a fee", re.compile(
        r"\b(?:you (?:will |must |are required to |need to |have to )?pay|pay (?:a|an|the)) (?:\S+ ){0,3}(?:application|training"
        r"|processing|registration|background[- ]check|starter[- ]kit) fees?\b"
        r"|\b(?:application|training|processing|registration|starter[- ]kit) fees? (?:of \S+ )?(?:is |are )?(?:required|payable|due)\b",
        re.I)),
    # "Reach customers over WhatsApp" is marketing work. Only you being reached, or interviewed, that way counts.
    ("Wants you to talk over a chat app", re.compile(
        r"\b(?:contact|message|text|reach|add)\w* (?:us|me|our (?:\w+ ){0,2}(?:recruiter|team|manager|hr)) (?:\S+ ){0,3}"
        r"(?:on|via|through|over|using) (?:whats ?app|telegram|signal|wechat)\b"
        r"|\binterview\w* (?:will be |is |are )?(?:held |conducted |done )?(?:on|via|through|over|using) (?:whats ?app|telegram|signal|wechat)\b",
        re.I)),
    # Only a check sent to you counts. Depositing checks is ordinary work in accounts payable, and a check you get for a
    # referral or a home office is a benefit, unless you're to deposit it or spend it.
    ("Sends you a check to deposit", re.compile(
        r"\b(?:we(?:['’]ll| will)? (?:send|mail|issue|overnight) you a (?:check|cheque)"
        # One on every payday is your pay, unless what comes after says what to do with it.
        r"(?! (?:each|every|once a)\b(?![^\n]{0,160}\b(?:(?<!direct )deposit|cash|buy|purchase|wire|forward|keep)\b))"
        r"|you(?:['’]ll| will) (?:receive|get) a (?:check|cheque) (?=(?:to|for|that you)\b)"
        r"(?=[^.!?\n]{0,120}\b(?:(?<!direct )deposit|cash|purchase|buy|wire|forward|transfer)"
        # Or the sentence after it says what to do with it: "Deposit it and send the rest".
        r"|[^.!?\n]{0,120}[.!?]\s{1,3}(?!(?:we|our)\b)[^.!?\n]{0,80}\b(?:(?:deposit|cash|wire|forward|transfer) (?:it|the (?:check|cheque|funds|money))"
        r"|(?:send|wire|forward|transfer|return) (?:\w+ )?the (?:rest|remainder|balance|difference))\b))",
        re.I)),
)
# Postings warn about scams in the same words: "we will never charge an application fee". Those aren't tells.
DENIAL = re.compile(r"\b(?:never|not|no|without|nor)\b|n['’]t\b", re.I)

# An employer's notice about recruitment fraud says what the frauds ask, not what the posting does: "If anyone claiming
# to be from Contoso asks you to pay a processing fee, please report it". The frauds have to be who the sentence is about,
# and what they ask, say or hold has to lead straight to the tell. "Beware of scams. You must pay a processing fee" and
# "Scammers are about, so we ask you to pay a processing fee" are a scam's own words.
_FRAUDS = (r"(?:(?:some|many|any|these|other|online|certain|unknown|criminals?) )*(?:(?:scammers?|fraudsters?|impost[eo]rs?|impersonators?|criminals"
           r"|bad actors)|(?:fraudulent|fraud|fake|phony|bogus|unauthori[sz]ed|scam) (?:[\w-]+ ){0,2}(?:recruiters?|individuals?|people|persons?"
           r"|part(?:y|ies)"
           r"|compan(?:y|ies)|organi[sz]ations?|agents?|agenc(?:y|ies)|employers?|accounts?|e-?mails?|messages?|postings?|offers?|ads?|websites?"
           r"|sites?|profiles?|representatives?)"
           r"|(?:anyone|anybody|someone|somebody|individuals?|people|persons?|parties|those|recruiters?)(?: [\w-]+){0,3}"
           r" (?:(?:claim|pretend|purport)(?:s|ing)? (?:to|that|they|he|she)|(?:pos|masquerad)(?:es|ing|e) as|impersonat(?:es|ing|e))"
           r"(?:(?: be| represent| work for| be from| be with| be part of)?(?: one of)? (?:our|us)\b)?)")
_FRAUDS_ACT = re.compile(
    r"^\W*(?:[a-z][\w ]{0,30}: )?(?:please )?(?:(?:note|be aware|be advised|remember|(?:we|you) (?:are|have been|may be) (?:made )?aware) that )?"
    r"(?:there (?:are|have been) (?:(?:\w+ )?(?:reports|cases|instances) of )?|(?:beware|be (?:wary|cautious|careful)) of "
    r"|watch (?:out )?for )?(?:if |when )?"
    rf"(?:an? )?{_FRAUDS}\b(?:, (?:posing|pretending|claiming|impersonating|purporting|using|often|including)(?: [\w'’&-]+){{1,10}},)?"
    # Nothing between that could begin what somebody else does. "And" leads only to what the frauds do next.
    r"(?: (?!(?:we|our|us|i|my|and|so|but|because|since|as|while|therefore|hence|thus|which|why|if|unless|until|yet|though|although|before|after|then)\b)"
    r"[\w'’&-]+){0,16}(?: and(?: then| also| may| might| will| often)*)? "
    r"(?P<how>(?:ask|request|require|instruct|tell|urge|invite|want|direct|encourage|pressure|expect)(?:s|ing)? (?P<whom>you|applicants|candidates|people"
    r"|victims|job[ -]?seekers)(?: to| that)?(?: (?!(?:you|we|our|us|i|and|so|but|because|then)\b)[\w'’-]+){0,2}"
    r"|(?:say|claim|tell|state|insist|promise|demand|request|require|ask)(?:s|ing)?(?: (?:you|applicants|candidates|people))?(?: that)?(?: an?| the| your)?"
    r"|(?:conduct|hold|offer|do|run|arrange|schedule|request|set up)(?:s|ing)?(?: (?:fake|bogus|online|text|virtual|chat|job|their|all))*) $", re.I)
_COMPANY_ENDING = re.compile(r",? (?:Inc|Ltd|Corp|Co|LLC)\b\.?(?= [a-z]+)")
_SENTENCE_REACH = 300  # A notice's sentence that runs on for longer after the tell isn't read as one.
_THINGS = (r"(?:(?:an?|any|or|nor|your|bank|banking|personal|financial|sensitive|account|credit|debit|gift|cards?|social|security|numbers?|identity"
           r"|passport|details|information|data|money|payments?|deposits?|application|training|processing|registration|background|checks?|fees?"
           r"|equipment|text|sms|messages?|email|chat|apps?|online|whats ?app|telegram|signal|we ?chat)(?:\s+|$))+")
# What each part of a notice's sentence may say after the tell: more that the frauds ask for, or what to do about them. All
# else may be the posting's own asking: "..., the real one is @fabrikam_hr", "...; always pay it by Zelle", "... to another account".
_PARTS = re.compile(r"[,;:()/–—]|\s-+\s|\b(?:and|or|so|then|but|while|because|since|when|where"
                    r"|whereas|though|although|unless|until|before|after|which|who)\b", re.I)
_MORE_OF_THEIRS = re.compile(
    rf"(?:(?:by|via|with|in|using|over|through|for) )?(?:the )?{_THINGS}|(?:to )?(?:ask|request|require|demand|collect)(?:s|ing)? (?:you )?(?:for )?{_THINGS}"
    rf"|to (?:deposit|cash)(?: it)?|to (?:share|provide|give) {_THINGS}|for (?:an?|your) (?:home )?office|up ?front|in advance"
    r"|(?:in (?:exchange|return) for|as (?:a condition|part) of|to (?:get|secure|receive|be considered for)) (?:an?|the|your|their) "
    r"(?:(?:fake|hiring|application|interview|job) )?(?:job|offer|interview|process|employment)"
    r"|(?:it|this|that|they)(?: is| are|['’]s|['’]re) (?:not (?:from |with )?us|(?:an? )?(?:scam|frauds?|fraudulent|scammers))"
    r"|(?:please )?(?:do not|don['’]?t|never) (?:reply|respond|engage|pay(?: it| them| anything)?)", re.I)
_REPORT_IT = re.compile(r"(?:(?:please|immediately|you should|kindly) )*(?:(?:report|forward|ignore|delete|block) (?:it|them|this|that|these)"
                        r"|(?:tell|contact|notify|inform|alert|email|call) (?:us|the (?:police|authorities)|our)|let us know)\b", re.I)
_THE_REAL = r"\b(?:the|our) (?:real|official|genuine|legitimate|actual|correct|right|true|proper) "
# What a part of the sentence that says to report them can't name: "report it to our Telegram", "call us and we'll take it by card".
_ITS_OWN = re.compile(r"\b(?:whats ?app|telegram|we ?chat|signal|fees?|payments?|zelle|venmo|paypal|cash|card|phone)\b", re.I)


def _a_notice(said: str, tell: int, after: str) -> bool:
    """Whether a sentence, `said` up to the end of a tell that starts at `tell` and then `after`, gives the tell to frauds and
    says nothing more of its own."""
    return bool(_FRAUDS_ACT.search(said[:tell])) and not re.search(_THE_REAL, said, re.I) and all(
        not part or _MORE_OF_THEIRS.fullmatch(part) or (_REPORT_IT.match(part) and not _ITS_OWN.search(part))
        for part in map(str.strip, _PARTS.split(after)))


def _of_frauds(text: str, match: re.Match[str]) -> bool:
    """Whether a tell is what the sentence says frauds do. A notice excuses only what its own sentence gives to the frauds, so
    in doubt it's a scam."""
    before = re.split(r"[.!?\n]", _COMPANY_ENDING.sub("", text[max(0, match.start() - 300):match.start()]))[-1]
    after = re.split(r"[.!?](?!\w)|\n", text[match.end():match.end() + _SENTENCE_REACH])
    whole = len(after) > 1 or match.end() + _SENTENCE_REACH >= len(text)
    return whole and _a_notice(before + match.group(0), len(before), after[0])


# On any posting: how to reach whoever's hiring over a chat app, with a number or a name to write to, or somebody to write to.
_CHAT_NAMES = r"(?:whats ?app|telegram|signal app|signal messenger|signal chat|wechat)"
_HANDLE = r"(?:(?<!\w)\+?\d[\d ().-]{5,20}\d|(?<![\w.])@\w{3,}|\b(?:wa|t)\.me/)"
_CHAT_AT = re.compile(rf"\b{_CHAT_NAMES}\b[^.;\n]{{0,60}}?{_HANDLE}|{_HANDLE}[^.;\n]{{0,30}}?\b{_CHAT_NAMES}\b", re.I)
_HIRER = (r"(?:us|me|him|her|them|hr|(?:mr|mrs|ms|dr)\.? \w+|(?-i:[A-Z])\w+(?: (?-i:[A-Z])\w+)?|(?:(?:the|our|your|a) )?(?:[\w-]+ ){0,3}?(?:hr"
          r"|recruit\w+|manager|coordinator|desk|clerk|officer"
          r"|agent|supervisor|hiring team|department|administrator|assistant|representative))")
_WRITE_TO = re.compile(
    rf"\b(?:contact|message|text|write(?: to)?|reach(?: out to)?|add|chat with|dm|ping|call|email)\s+{_HIRER}\s+(?:[\w'’]+\s+){{0,5}}?(?:on|via"
    rf"|through|over|using|by|in)\s+(?:the )?"
    rf"(?P<app>{_CHAT_NAMES}|google chat|google hangouts|hangouts|skype)\b|\bsend (?:an?|your|us an?) {_CHAT_NAMES}\b"
    rf"|\b(?:get in touch|reach out|apply|write|we (?:only )?(?:hire|recruit|interview)|hiring|applications? (?:is|are))\b[^.;\n]{{0,30}}?\b(?:on"
    rf"|via|through|over|using|by|in) (?:the |our )?{_CHAT_NAMES}\b"
    r"|\binterview\w*\b[^.;\n]{0,40}?\b(?:on|via|through|over|using|by) google (?:chat|hangouts)\b", re.I)
_INTERVIEWS_THERE = re.compile(rf"\binterviews?\b(?= (?:is|are|will|takes?|by|on|over|via|held|conducted|done|through|using|chat)\b"
    rf"|[:,-])[^.;\n]{{0,60}}?\b(?:on|via|through|over|using|by) (?:the )?{_CHAT_NAMES}\b", re.I)
_INTERVIEW_CHAT = re.compile(r"\binterview\w*\b[^.;\n]{0,60}?\b(?:on|via|through|over|using|by) (?:google )?(?:chat|hangouts)\b", re.I)

# In a text you paste in, the mail check's own words for chat apps and money count too (mail.CHAT_APPS and mail.MONEY). Alone
# they only may be a scam's, so they earn a mark that stops no run (MAYBE). The job's own work lets them off, as in "Process wire
# transfers" and "Support customers on WhatsApp", and so does the sentence saying no to them (asks.denied).
_WORK = re.compile(
    r"\b(?:customers?|clients?|vendors?|suppliers?|users?|shoppers?|guests?|patients?|buyers?|merchants?|donors?|tenants?|parents?|students?"
    r"|members|subscribers?"
    r"|followers|audiences?|communit(?:y|ies)|campaigns?|channels?|marketing|accounts (?:payable|receivable)|payables?|receivables?|invoices?"
    r"|ledgers?|reconcil\w*|bookkeeping|payroll|procurement|purchas(?:ing|e orders?)|inventory|transactions?|drivers?|crews?|leads|newsletters?"
    r"|partners|bots?|routes?|shifts?|schedules?|point of sale|registers?|tellers?"
    r"|APIs?|SDKs?|integrations?|bots?|software|tools?|platforms?|products?|exchanges?|wallets?|blockchain|fintech|industry|engineers?"
    r"|experience|knowledge|familiar\w*|proficien\w*|skills?|understanding|competitors?|company|team)\b"
    r"|\b(?:process|handl|manag|prepar|review|issu|sell|accept|verif|count|balanc|record|enter|track|maintain|monitor|approv|audit|investigat|collect"
    r"|assist|coordinat|overse|administer|support|build|design|develop|responsib)\w*\b", re.I)
_BORNE = re.compile(r"\breimburs\w*|\bcovered\b|\bemployer[- ]paid\b|\bcompany[- ]paid\b|\bget your\b[^.\n]*\bback\b", re.I)
# What an ordinary posting says of its perks, its supplies, its pay days and its trade. Asking you for it is asks.asked's to find.
_ORDINARY = re.compile(r"gift|buy|purchase|order|pay (?:for|to)|checks? |deposit|e-?check|crypto|bitcoin|usdt|google|skype", re.I)
_PAID_IN_IT = re.compile(r"\b(?:paid|pay(?:ment|out)?s?|salary|wages?|earnings|withdraw\w*)\b[^.;\n]{0,30}?\b(?:in|by"
                         r"|via)\s+(?:\w+\s+)?(?:bitcoin|crypto\w*|usdt)\b", re.I)

# An interview by text is a tell only where it's the whole of it: "Interviews by phone, text or video" is any employer's.
_OTHER_MEANS = re.compile(r"\b(?:phone|video|person|zoom|teams|onsite|on-site)\b", re.I)
# What puts one of the words between you and them, whatever trade the rest of the sentence is about.
_APPROACH = re.compile(rf"\b(?:reach out|get in touch|contact|message|write|apply|inquire|enquire|join)\b[^.;\n]{{0,25}}?\b{_CHAT_NAMES}\b", re.I)
# What someone is paid by, and what the state charges: "Tips are paid out by Venmo", "Pay contractors by Zelle".
_PAID_THAT_WAY = re.compile(r"\bpaid\b|\bpayouts?\b|\b(?:pay|pays) (?!for\b|your?\b|us\b|me\b|an?\b|the\b|by\b|with\b|[$€£\d])\w", re.I)
_FOR_YOUR_KIT = re.compile(r"\b(?:equipment|starter kit|kit|training|badge|laptop)\b", re.I)


def _clear(text: str, match: re.Match[str]) -> tuple[str, str, bool]:
    """The words before a tell in its sentence, those after, and whether they say no to it or that the employer pays."""
    before = re.split(r"[.!?\n]", text[max(0, match.start() - 200):match.start()])[-1]
    after = re.split(r"[.!?](?!\w)|\n", text[match.end():match.end() + 200])[0]
    return before, after, asks.denied(before, after) or bool(EMPLOYER_PAYS.search(before))


def _a_warning_at(text: str, match: re.Match[str], before: str, after: str) -> bool:
    return asks.a_warning(text, match.start() - len(before), match.end() + len(after))


def _by_chat(text: str) -> re.Match[str] | None:
    """Where a posting has you write to whoever's hiring over a chat app."""
    for pattern in (_WRITE_TO, _INTERVIEWS_THERE, _CHAT_AT):
        for match in pattern.finditer(text):
            before, after, clear = _clear(text, match)
            if pattern is not _WRITE_TO and _HANDLE_FOR_WORK.search(before + match.group(0) + after):
                continue
            if re.search(r"\b(?:them|him|her)\b", match.group(0), re.I) and _HANDLE_FOR_WORK.search(before):
                continue  # "You'll text customers and chat with them on WhatsApp."
            if pattern is _INTERVIEWS_THERE and _of_frauds(text, match):
                continue
            within = re.sub(rf"{_CHAT_NAMES}\Z", "", match.group(0), flags=re.I)  # "Our hiring team will never message you on".
            if not (clear or asks.denied(before + within) or _a_warning_at(text, match, before, after)):
                return match
    return None


_HANDLE_FOR_WORK = re.compile(r"\b(?:customers|clients|users|followers|follow us|guests|patients|leads|parents|newsletters?|partners|drivers|crews?)\b", re.I)


def _in_pasted(pattern: re.Pattern[str], text: str) -> re.Match[str] | None:
    """Where a text you pasted in has one of the mail check's words, not as the job's own work, nor to say it never would."""
    for match in pattern.finditer(text):
        before, after, clear = _clear(text, match)
        said = before + match.group(0) + after
        word = match.group(0).lower()
        if clear or _BORNE.search(said) or _a_warning_at(text, match, before, after) or (word.startswith("interview") and _OTHER_MEANS.search(said)):
            continue
        if (_APPROACH.search(said) and not _HANDLE_FOR_WORK.search(said)) or _PAID_IN_IT.search(said) or _INTERVIEW_CHAT.search(said):
            return match
        if (_PAID_THAT_WAY.search(said) and re.match(r"zelle|venmo|cash ?app|wire", word)) or (word.endswith("fee") and asks.PUBLIC.search(said)):
            continue
        kit = _FOR_YOUR_KIT.search(said) and re.match(r"zelle|venmo|cash ?app|checks? ", word)
        if kit or not (_ORDINARY.match(word) or _WORK.search(said)):
            return match
    return None


def _said(pattern: re.Pattern[str], text: str, unless: tuple[re.Pattern[str], ...] = (DENIAL, EMPLOYER_PAYS),
          reach: int = 60, excused: Callable[[str, re.Match[str]], bool] = lambda text, match: False) -> re.Match[str] | None:
    """Where the text says it, rather than saying it never would, or something else `unless` finds in the sentence
    up to there, or that `excused` lets off."""
    for match in pattern.finditer(text):
        sentence = re.split(r"[.!?\n]", text[max(0, match.start() - reach):match.start()])[-1]
        if not any(other.search(sentence) for other in unless) and not excused(text, match):
            return match
    return None


def _tell(pattern: re.Pattern[str], text: str, watched: bool) -> re.Match[str] | None:
    """Where the text has a scam's tell, rather than denying it, or warning of it on a `watched` board."""
    return _said(pattern, text, excused=_of_frauds) if watched else _said(pattern, text)


@lru_cache(maxsize=20000)
def not_an_opening(title: str, description: str) -> str:
    """Why the posting is no opening, in plain words, or nothing. Cached: the dashboard asks on every refresh."""
    if NO_OPENING_TITLE.search(title or ""):
        return "the title names no particular job"
    if _no_opening(description or ""):
        return "the posting says there's no opening behind it"
    return ""


def _no_opening(description: str) -> re.Match[str] | None:
    return _said(NO_OPENING_TEXT, description, (SUPPOSED,), 200)


@lru_cache(maxsize=20000)
def evergreen(description: str) -> str:
    """Why the posting looks kept up all year, or nothing."""
    return "the posting says it stays up for ongoing hiring, not one opening" if EVERGREEN_TEXT.search(description or "") else ""


FEE, CHAT, CHECK = (label for label, _ in SCAM_TEXT)
# What a word alone earns, in a text you pasted in, and what a whole posting's odd things together do (tells.py): a mark to
# check by, which holds no run back.
MAYBE = ("May want you to talk over a chat app", "May have money sent the way scams do")


def sure(signs: Iterable[str]) -> bool:
    """Whether any of a posting's scam_signs is more than a word that may be a scam's (MAYBE)."""
    return any(sign not in MAYBE and not sign.startswith(tells.LIKE_ONE) for sign in signs)


def _tells(text: str, watched: bool) -> list[tuple[str, tuple[int, int]]]:
    """Each scam's tell in a text, once, with where it is."""
    found = {label: match.span() for label, pattern in SCAM_TEXT if (match := _tell(pattern, text, watched))}
    for ask in asks.asked(text):
        if ask.what != asks.MONEY or not found.keys() & {FEE, CHECK}:
            found[ask.what if ask.sure else MAYBE[1]] = ask.start, ask.end
    if CHAT not in found and (match := _by_chat(text)):
        found[CHAT] = match.span()
    from . import mail  # Here, since the mail check is built on much that reads postings.

    words = {label: match.span() for label, pattern, known in ((MAYBE[0], mail.CHAT_APPS, {CHAT}), (MAYBE[1], mail.MONEY, {FEE, CHECK, asks.MONEY}))
             if not found.keys() & {*known, label} and (match := _in_pasted(pattern, text))}
    # On a board you watch, one such word says too little. A chat and money together are how a scam goes.
    if not watched or len(words) == 2 or (words and found.keys() & {CHAT, FEE, CHECK, asks.MONEY, asks.PAPERS}):
        found |= words
    if not found and (whole := tells.adds_up(text)):  # No one sentence says enough, and all of it together does.
        return [(tells.label(whole), (whole[0].start, whole[0].end))]
    order = (FEE, CHAT, CHECK, asks.MONEY, asks.PAPERS, asks.PASSED_ON, *MAYBE)
    return sorted(found.items(), key=lambda tell: order.index(tell[0]))


@lru_cache(maxsize=20000)
def scam_signs(description: str, watched: bool = False) -> tuple[str, ...]:
    """The scam tells in a posting's text. Empty means none. In text that came from a board you watch (`watched`), its
    employer's notice about recruitment fraud isn't one. In any other, such as what you paste in, a scam can carry the same
    notice and ask in words no list has, so there it still counts. discover.scam_signs says which a job's is."""
    return tuple(label for label, _ in _tells(description or "", watched))


@lru_cache(maxsize=2000)
def scam_sentence(description: str, watched: bool = False) -> str:
    """The sentence of a posting with the first of its scam_signs, to show beside the mark."""
    found = _tells(description or "", watched)
    return sentence_at(description, *found[0][1]) if found else ""


def rejection(title: str, description: str) -> str:
    """Why the sweep should drop a posting that passed the filters: "not_open", or nothing. A scam's tells only mark one: most
    on a company's own board are its warning about people who use its name."""
    return "not_open" if not_an_opening(title, description) else ""


@lru_cache(maxsize=2000)
def sentence(reason: str, description: str) -> str:
    """The sentence of a posting that `rejection` gives or gave `reason` for, or "" where its title alone is why."""
    if reason == "scam":  # One left out before tells only marked a posting, until a board check lets it in.
        return scam_sentence(description, True) or scam_sentence(description)
    found = _no_opening(description)
    return sentence_at(description, *found.span()) if found else ""
