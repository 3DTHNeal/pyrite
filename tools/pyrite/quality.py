"""Signs a posting isn't a real opening: a talent pool, a listing kept up all year, or a scam's tells.

The boards Pyrite reads belong to the employers, so most of what they list is real. What isn't
says so in its own words: "a general application", "we don't have an open position at the
moment", "an evergreen role we keep open on an ongoing basis". Each pattern here was checked
against thousands of real postings, so ordinary phrases that share a word ("evergreen content",
"building a talent pipeline", "applications are reviewed on a rolling basis") don't count.

Scam postings rarely reach a company's own board, but a posting added by hand can come from
anywhere. Only the tells of a scam on the posting itself count: asking you to pay, to talk over
a chat app, or to deposit a check they send you. A posting that says it would never do these
things is warning you about scams, not running one.
"""
import re
from collections.abc import Callable
from functools import lru_cache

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
           r"|bad actors)|(?:fraudulent|fraud|fake|phony|bogus|unauthori[sz]ed|scam) (?:[\w-]+ ){0,2}(?:recruiters?|individuals?|people|persons?|part(?:y|ies)"
           r"|compan(?:y|ies)|organi[sz]ations?|agents?|agenc(?:y|ies)|employers?|accounts?|e-?mails?|messages?|postings?|offers?|ads?|websites?|sites?|profiles?|representatives?)"
           r"|(?:anyone|anybody|someone|somebody|individuals?|people|persons?|parties|those|recruiters?)(?: [\w-]+){0,3}"
           r" (?:(?:claim|pretend|purport)(?:s|ing)? (?:to|that|they|he|she)|(?:pos|masquerad)(?:es|ing|e) as|impersonat(?:es|ing|e))"
           r"(?:(?: be| represent| work for| be from| be with| be part of)?(?: one of)? (?:our|us)\b)?)")
_FRAUDS_ACT = re.compile(
    r"^\W*(?:[a-z][\w ]{0,30}: )?(?:please )?(?:(?:note|be aware|be advised|remember|(?:we|you) (?:are|have been|may be) (?:made )?aware) that )?"
    r"(?:there (?:are|have been) (?:(?:\w+ )?(?:reports|cases|instances) of )?|(?:beware|be (?:wary|cautious|careful)) of |watch (?:out )?for )?(?:if |when )?"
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
# What points to a fee, a payment or a chat app of the posting's own anywhere else in it. Then a notice excuses nothing.
_ITS_OWN = re.compile(
    r"\b(?:whats ?app|telegram|we ?chat|fees?|payments?|payable|ours|yours|iban|t\.me|wa\.me|zelle|venmo"
    r"|cash ?app|paypal|western union|moneygram|gift ?cards?|bitcoin|refund\w*)\b"
    r"|\b(?:on|via|through|over|using|our|by|use) signal\b(?! (?:process|integrit|condition|chain|path))"
    r"|\bsignal ?(?:[:@+]|(?:is|at)\b)|(?<![\w.])@\w+\b(?!\.\w)"
    rf"|{_THE_REAL}(?:ones?|price|cost|amount|charge|account|number|handle|chat|group|app|check|cheque|recruiters?)\b"
    r"|\bpay (?:it|them|this|that|us|me|only|just|our|your|the|an?|by|via|with|through|using|directly|to (?:the|our|your|an?|this)|in (?:cash|full|advance)"
    r"|on|before|half|[$€£]?\d+)\b"
    r"|\b(?:you|applicants?|candidates?|trainees?|hires?)(?: \w+)? pay\b|\b(?:must|should|to|has to|needs to|can) be (?:paid|sent|wired|transferred)\b"
    r"|\b(?:in|by) (?:cash|card|crypto\w*)\b|\b(?:bank|wire|money) (?:transfers?|orders?)\b|\b(?:number|account|handle) (?:below|above|in your)\b"
    r"|\b(?:send|wire|transfer|remit|bring|settle|deposit|cash) (?:us|it|ours|the (?:money|funds|rest|check|cheque|balance|difference|sum|amount))\b"
    r"|\b(?:text|message|chat with|dm|ping) (?:us|me|our)\b|\b(?:so do we|(?:as|like) we do|we do,? too|same (?:app|way|channel))\b"
    # A sum too small to be the pay, unless it's an hour's, a bonus or an allowance.
    r"|(?:[$€£] ?\d{1,3}(?![,.]?\d|k\b)(?:\.\d\d)?|\b\d{1,3} (?:dollars|usd|euros|bucks)\b)(?! ?(?:[mbk]\b|[-–—]|to\b))"
    r"(?![^.!?\n]{0,40}(?:/|\b(?:hour|hourly|hr|bonus|stipend|allowance|reimburse\w*|month|week|year|million|billion)\b))", re.I)
# Right beside a notice, less does: a posting's own asking there may only point back, as "Yours is due at orientation" does.
_BESIDE_A_NOTICE = re.compile(
    r"(?<!equal )(?<!competitive )(?<!base )\bpay(?:ing|ers?)?\b(?! (?:range|rate|scale|band|grade|transparency|equity)\b|(?<=^pay)\s*$|(?<=^ pay)\s*$)"
    r"|\bpaid\b(?! (?:time|holidays?|leave|vacation|sick|parental|volunteer)\b)|(?<!background )\bche(?:ck|que)s?\b"
    r"|\binterview\w*\b(?! process\b|[^.!?\n]*\b(?:in person|video|zoom|teams)\b)|\+?\d[\d ()-]{8,}\d"
    r"|\b(?:bill(?:ed|s)?|invoic\w+|collects?|charge[sd]?|costs?|prices?|dollars|cash|deposits?|accounts?|numbers?|handles?|channels?|badges?|receipts?|verif\w+"
    r"|kits?|buy|purchase|cards?|money|funds?|tuition|dues|bonds?|contributions?|up ?front|investment|subscri\w+|surplus|remainder|settl\w+|bank"
    r"|messenger|bot|texts?|chats?|sms|the apps?|(?:our|the) group|profiles?|repl(?:y|ies)"
    r"|(?:our|own|one|business|phone) line|(?:our|the|your) contact|(?:reach|write to|find) (?:you|us)"
    r"|do(?:es)? (?:so|this|that)|(?:for|at|is|do|does|take|send|make|about) it|it (?:is|costs|goes|must|should|has)"
    r"|half|(?:your|their) own"
    r"|(?:the|only|real|genuine|verified|other) ones?|(?:real|genuine)(?! (?:job|opening|role|offer|position|e-?mail|message)))\b"
    r"|\bit['’]s\b|\bthere\b(?=\W*$| for\b)|^\W*look (?:for|up)\b", re.I)
# A clause that rules one out altogether, as "Fabrikam will never ask for payment" does and "Never pay the fee by card" doesn't.
_RULED_OUT = re.compile(
    r"^\W*(?:(?:please )?(?:note|remember|be aware) that )?(?:(?:we|you|they|nobody|no one|(?:our|the) [\w ]{1,30}?|(?-i:[A-Z])[\w&-]*(?: [\w&-]+){0,3}?) "
    r"(?:(?:(?:will|would|do|does|are|is|should|must) )?(?:never|not)"
    r"|(?:wo|would|do|does|are|is|should)n['’]t)|there (?:is|are) (?:no|never)|never|do not|don['’]t|no)\b"
    r"(?!.*\b(?:it|this|that|only|except|than|until|unless|before|without|if|when|instead|twice|late|again|else|other"
    r"|another|ours|(?:the|your|our) (?:\w+ )?(?:fees?|payments?))\b)", re.I)
_LIST_GOES_ON = re.compile(rf"{_THINGS}(?:at any (?:stage|time|point)\b.*|from (?:you|candidates|applicants)|during (?:the|our) (?:\w+ )?process)?", re.I)
# "Never pay anyone but our trainer" rules out everybody else.
_BUT_ONE = re.compile(r"\b(?:any\w*|no|nobody|none|nowhere|never|not)\b[^.!?\n]{0,40}"
                      r"\b(?:but (?:our|the|your|to|by|via|through|on)|except|other than|besides|apart from|unless|until)\b", re.I)
_PAY_OR_TALK = re.compile(r"\b(?:pay|paid|money|contact|message|trust|use|text|reply)\b", re.I)

# A notice with nothing beside it to say what to do about the frauds, or that the employer never asks, is let off only where
# the sentences after it don't speak to you: "We do the same, but honestly", "Dana will ping you there", "Send a voice note".
_CLEARS_UP = re.compile(r"\b(?:pay\w*|fees?|money|charge\w*|cost|ask|request|share|reply|respond|interview\w*|chat|contact"
                        r"|whats ?app|telegram|signal|we ?chat|checks?|recruit\w*)\b", re.I)
_A_SCAM = re.compile(r"^\W*(?:(?:it|this|that|they|these|those)(?: \w+)? (?:is|are) "
                     r"(?:not (?:from |with )?(?:us|(?-i:[A-Z])\w+)|(?:an? )?(?:scams?|frauds?|fraudulent|scammers))\b)", re.I)
_SPEAKS_TO_YOU = re.compile(
    r"\b(?:we|us|our|you|your|yours|his|hers|theirs|mine|me|my)\b|\b(?:we|you)['’]"
    r"|^\W*(?:just |simply |then |please )?(?:message|send|order|write|ask|call|meet|join|start|get|bring|put|hand"
    r"|give|expect|use|add|go|take|see|have|open|follow|search|download)\b", re.I)


@lru_cache(maxsize=20000)
def _asks_itself(text: str) -> bool:
    """Whether a posting points to a fee, a payment or a chat app of its own, beside what its notices say frauds ask for."""
    sentences = [said for said in re.split(r"[.!?](?!\w)|\n", _COMPANY_ENDING.sub("", text)) if said.strip()]
    notices = {at for at, said in enumerate(sentences) if any(
        (tell := pattern.search(said)) and _a_notice(said[:tell.end()], tell.start(), said[tell.end():]) for _label, pattern in SCAM_TEXT)}
    if any(_points(said, not notices.isdisjoint((at - 2, at - 1, at + 1))) for at, said in enumerate(sentences) if at not in notices):
        return True
    return any(_SPEAKS_TO_YOU.search(sentences[after]) for at in notices if not any(map(_clears_up, sentences[max(0, at - 1):at + 3]))
               for after in range(at + 1, min(at + 3, len(sentences))) if after not in notices)


def _clears_up(sentence: str) -> bool:
    """Whether a sentence tells you to report the frauds, or that the posting's employer never asks for the like."""
    parts = _PARTS.split(sentence)
    return bool(_A_SCAM.search(sentence)) or any(
        _REPORT_IT.match(part.strip()) or (_RULED_OUT.search(part) and _CLEARS_UP.search(part)) for part in parts)


def _points(sentence: str, beside: bool) -> bool:
    """Whether a sentence points to one, where one `beside` a notice does so in fewer words."""
    if _BUT_ONE.search(sentence) and _PAY_OR_TALK.search(sentence):
        return True
    ruled_out = False
    for part in re.split(r"[;:–—()]|,(?!\d)|\b(?:but|and|so)\b", sentence):
        # "We never ask for payment, gift cards or fees" goes on with more of the same.
        ruled_out = bool(_RULED_OUT.search(part) or (ruled_out and _LIST_GOES_ON.fullmatch(part.strip())))
        if not ruled_out and (any(not EMPLOYER_PAYS.search(part[:found.start()]) for found in _ITS_OWN.finditer(part))
                              or (beside and _BESIDE_A_NOTICE.search(part) and not _REPORT_IT.match(part.strip()))):
            return True
    return False


def _a_notice(said: str, tell: int, after: str) -> bool:
    """Whether a sentence, `said` up to the end of a tell that starts at `tell` and then `after`, gives the tell to frauds and
    says nothing more of its own."""
    return bool(_FRAUDS_ACT.search(said[:tell])) and not re.search(_THE_REAL, said, re.I) and all(
        not part or _MORE_OF_THEIRS.fullmatch(part) or (_REPORT_IT.match(part) and not _ITS_OWN.search(part))
        for part in map(str.strip, _PARTS.split(after)))


def _of_frauds(text: str, match: re.Match[str]) -> bool:
    """Whether a tell is what the sentence says frauds do, in a posting that asks nothing of the kind itself. A notice excuses
    only what its own sentence gives to the frauds, so in doubt it's a scam."""
    before = re.split(r"[.!?\n]", _COMPANY_ENDING.sub("", text[max(0, match.start() - 300):match.start()]))[-1]
    after = re.split(r"[.!?](?!\w)|\n", text[match.end():match.end() + _SENTENCE_REACH])
    whole = len(after) > 1 or match.end() + _SENTENCE_REACH >= len(text)
    return whole and _a_notice(before + match.group(0), len(before), after[0]) and not _asks_itself(text)


def _said(pattern: re.Pattern[str], text: str, unless: tuple[re.Pattern[str], ...] = (DENIAL, EMPLOYER_PAYS),
          reach: int = 60, excused: Callable[[str, re.Match[str]], bool] = lambda text, match: False) -> re.Match[str] | None:
    """Where the text says it, rather than saying it never would, or something else `unless` finds in the sentence
    up to there, or that `excused` lets off."""
    for match in pattern.finditer(text):
        sentence = re.split(r"[.!?\n]", text[max(0, match.start() - reach):match.start()])[-1]
        if not any(other.search(sentence) for other in unless) and not excused(text, match):
            return match
    return None


def _tell(pattern: re.Pattern[str], text: str) -> re.Match[str] | None:
    """Where the text has a scam's tell, rather than denying it or warning of it."""
    return _said(pattern, text, excused=_of_frauds)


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


@lru_cache(maxsize=20000)
def scam_signs(description: str) -> tuple[str, ...]:
    """The scam tells in a posting's text. Empty means none."""
    return tuple(label for label, pattern in SCAM_TEXT if _tell(pattern, description or ""))


def rejection(title: str, description: str) -> str:
    """Why the sweep should drop a posting that passed the filters: "not_open", "scam", or nothing."""
    if not_an_opening(title, description):
        return "not_open"
    return "scam" if scam_signs(description) else ""


@lru_cache(maxsize=2000)
def sentence(reason: str, description: str) -> str:
    """The sentence of a posting that `rejection` gives `reason` for, or "" where its title alone is why."""
    found = _no_opening(description) if reason == "not_open" else next(filter(None, (_tell(pattern, description) for _, pattern in SCAM_TEXT)), None)
    return sentence_at(description, *found.span()) if found else ""
