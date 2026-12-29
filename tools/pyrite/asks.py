"""What a posting asks of you before there's a job: money, your bank details, or proof of who you are.

A sentence counts by what it does, not by a set wording: something asked for, and you as the one to hand it over. A posting's
own duties are written as orders too, "Prepare wire transfers and confirm bank details", so a sentence that never speaks to
the reader is no ask (`_TO_YOU`), whatever verb opens it. At most, one about a fee to get in is something to check by
(`Ask.sure`). What an ordinary employer does say to you is let off by what it's about: the job's own work with somebody else's
money, what the employer pays for, a fee the state charges, and the papers every new hire fills in, such as an I-9 or direct
deposit. Nothing here leaves a posting out. It only marks one, with the sentence (`quality.scam_signs`).
"""
import re
from collections.abc import Callable, Iterator
from functools import lru_cache
from typing import NamedTuple

MONEY, PAPERS = "Asks you for money", "Asks for your bank details or ID before a job"
PASSED_ON = "Has you pass on packages or money from home"

_SENTENCE = re.compile(r"(?:[^.!?\n]|[.!?](?=[^\s\"”’')])){1,600}[.!?]*")
_AMOUNT = r"(?:(?:US)?[$€£]\s?\d[\d,.]*|\b\d[\d,.]*\s?(?:dollars|usd|euros|pounds sterling|btc|usdt|eth)\b)"
# The ways to send money that nobody can get back.
_WAYS = (r"(?:gift ?cards?|(?:apple|google play|steam|visa|amazon|prepaid|vanilla) cards?|zelle|venmo|chime|cash ?app|pay ?pal|apple pay|western union"
         r"|money ?gram|money orders?|wire transfers?|(?<=by )wire|bank transfer|cashier['’]?s? che(?:ck|que)s?|bitcoins?|btc|usdt|tether|ethereum"
         r"|crypto(?:currency)?)")
_FEE = r"(?:fees?|(?<!direct )deposits?|payments?|charges?)"
_KIND = (r"(?:registration|joining|sign[- ]?up|application|training|processing|enrol(?:l)?ment|admin(?:istrat\w+)?|on-?boarding|(?:starter"
         r"|welcome|work)[- ]?(?:kit"
         r"|pack)|kit|background"
         r"(?:[- ]?(?:check|screening))?|screening|certification|certificate|equipment|laptop|badge|id card|work permit|placement|activation"
         r"|membership|materials?"
         r"|software|security|reservation|booking|holding|refundable|non-?refundable|one[- ]time|up-?front|commitment|good[- ]faith|clearance|start-?up)")
_OF_A_JOB = rf"\b{_KIND}(?:[ -][\w-]+){{0,2}}[ -]{_FEE}"
_THING = (r"(?:(?:starter|welcome|work)[- ]?(?:kit|pack)|training(?: materials)?|background[- ]?(?:check|screening)|equipment|on-?boarding|laptop"
          r"|computer|software"
          r"|drug (?:test|screen)(?:ing)?|(?:work )?phone|tablet|badge|id card|certification|supplies|materials|headset|kit)")
# Who does the paying: you, by any name a posting has for you, or nobody named, as in "Please send" and "Send".
_YOU = (r"(?:you(?:['’](?:ll|d))?|applicants?|candidates?|trainees?|new (?:hires?|starters?|agents?|members?|employees?|team members?)"
        r"|selected (?:persons?|people)"
        r"|(?:successful|interested) (?:applicants?|candidates?|persons?|people|parties))")
_FEW = r"(?:\s+(?!(?:and|or|resume|résumé|cv|your resume)\b)[\w'’$-]+){0,4}?\s+"
_SEND = r"(?:pay|send|wire|transfer|remit|deposit|forward|mail|hand over|invest|put(?: down| in)?|top up|load|submit|make|give)"
_HOLDS = (r"(?:(?:to|will|which|that|and) (?:help )?|\b)(?:hold|secure|reserve|confirm|guarantee|lock in|activate|release|unlock|access|claim"
          r"|save|book)s?\s+(?:you\s+)?"
          r"(?:a|an|the|your|this|our)\b"
          r"|to cover (?:your|the|our)\b|to (?:be (?:considered|scheduled|placed|activated|added|enrolled)|qualify|proceed|process|get (?:started"
          r"|your)|begin|start"
          r"|move forward|finali[sz]e|receive (?:your|the))\b"
          r"|(?:before|prior to) (?:we|you|your|the|any|an|a|starting|training|onboarding)\b"
          r"|\bwe(?:['’]ll| will| can)? (?:ship|send|release|book|mail|schedule|order|add)\b")
_TO_US = (r"\bto (?:us|me|(?:our|the|your) (?:\w+ ){0,3}(?:vendor|supplier|agent|recruiter|trainer|coordinator|manager|hr|team|office|account"
          r"|department|address))\b"
          r"|\b(?:send|pay|wire|give|mail) (?:us|me)\b")

# The words that speak to the reader, or have something handed to whoever's hiring.
_HIRERS = r"(?:us|me|our (?:\w+ ){0,2}?(?:recruit\w+|hr|hiring \w+|onboarding \w+|trainers?|coordinators?|agent|portal|site|website|link|shop|store))"
_TO_YOU = re.compile(rf"\b(?:{_YOU}|your|please|kindly|(?:to|with|from|through|via|at|on) {_HIRERS}|(?:send|pay|wire|give|mail|e-?mail|text|tell"
                     rf"|message) (?:us|me))\b"
                     r"|^\W*(?:reply|respond|answer|write back) with\b", re.I)
_PLAINLY_US = re.compile(rf"\b(?:to|with|from|through|via|at|on) {_HIRERS}\b|\b(?:send|pay|wire|give|mail|e-?mail|text|tell|message) (?:us|me)\b", re.I)
# What the state charges anyone in the trade, which is no price of the job.
PUBLIC = re.compile(r"\b(?:state|city|county|district|town|federal|government|dmv|(?<!our )test(?:ing)? (?:center|site|agency))(?:['’]s)?\b(?![- ](?:id"
                    r"|issued|manager))", re.I)
# Papers of a trade, which whoever works in it buys for themselves.
_OF_A_TRADE = re.compile(r"\b(?:real estate|insurance|guard|nursing|driver['’]?s?|cdl|teaching|cosmetology|notary|food handler\w*|cpr|medical"
                         r"|dot)\b[^.;\n]{0,20}?"
                         r"\b(?:licen[sc]e|cards?|permit|physical|certificat\w+|course)\b", re.I)

_MONEY = tuple(re.compile(pattern, re.I) for pattern in (
    # A fee of the kinds no job has, with a figure or what it's for: "A refundable deposit of $75 holds your place".
    rf"{_OF_A_JOB}\b",
    rf"\bdeposit of (?:just |only |about )?{_AMOUNT}|{_AMOUNT} (?:\w+ )?{_FEE} for (?:your|the|an?) (?:\w+ )?{_THING}\b",
    # Money you're to send: "Send the $80 for your badge", "Wire the deposit to our agent".
    rf"\b{_SEND}{_FEW}(?:{_AMOUNT}|money|funds|(?:amount|sum)\b|{_FEE}\b|{_WAYS}\b)",
    rf"\b(?:payments?|fees?|deposits?|bonds?|costs?|balance)\b[^.;\n]{{0,60}}?\b(?:by|via|through|using|with|over|on|in)\s+(?:\w+\s+){{0,2}}?{_WAYS}\b",
    rf"\bpay\s+(?:for\s+)?(?:{_FEW.replace('{0,4}', '{0,5}')})?(?:by|via|through|using|with|in)\s+(?:\w+\s+){{0,2}}?{_WAYS}\b",
    # Gift cards to buy and send on, and your own equipment to buy from someone they name.
    r"\b(?:buy|purchase|get|pick up)\b[^.\n]{0,40}\b(?:gift|apple|google play|steam|visa|amazon) ?(?:gift )?cards?\b[^.\n]{0,60}\b(?:send|text"
    r"|e-?mail|share|read|photos?|pictures?|scratch|codes?|numbers?|receipts?)\b",
    rf"\b(?:buy|purchase|order|pay for|get)\s+your\s+(?:\w+\s+){{0,3}}?{_THING}\b[^.\n]{{0,80}}?\b(?:from|through|with|at|via)\s+(?:our|the"
    rf"|an?)\s+(?:\w+\s+){{0,2}}"
    r"(?:vendor|supplier|store|partner|dealer|website|shop|portal|agent)\b",
    rf"(?:\b{_YOU}\s+(?:\w+\s+){{0,3}}|\b(?:to|and|then|please|kindly|must)\s+|^\W*)pay for\s+(?:your|the"
    rf"|their)\s+(?:\w+\s+){{0,2}}?{_THING}\b(?!\s+(?:is|at|starts))",
    r"\byour\b[^.\n]{0,40}\b(?:buy|purchase|get|pick up)\b[^.\n]{0,30}\bgift ?cards?\b[^.\n]{0,60}\b(?:pay|paid|money) (?:you )?back\b",
    r"\bche(?:ck|que)\b[^.\n]{0,60}?\b(?:deposit|cash|put it in)\b[^.\n]{0,60}?\b(?:send|forward|wire|return|transfer)\s+(?:us\s+|back\s+)?(?:the\s+)?(?:rest"
    r"|remainder|balance|difference|remaining|what['’]s left)\b(?! sheet)",
    rf"\b{_YOU}\b[^.;\n]{{0,40}}?\bpay (?:for )?(?:the )?(?:shipping|delivery|courier)\b[^.;\n]{{0,30}}?\byour\b",
    rf"(?:^\W*|\b(?:please|then|kindly)\s+|\b{_YOU}\s+(?:\w+\s+)?)(?:buy|purchase|order)\b[^.;\n]{{0,40}}?\bfrom (?:us"
    rf"|our (?:\w+ ){{0,2}}(?:vendor|supplier|store|partner"
    rf"|dealer|website|shop|portal|agent))\b[^.;\n]{{0,20}}?{_AMOUNT}",
    rf"^\W*(?:please |then |kindly )?(?:pay (?:us|me|(?:your|our) \w+)\s+|(?:register|sign up|enrol?l?|apply|join) (?:with|for) (?:a |an |just "
    rf"|only )*(?={_AMOUNT} (?:\w+ )?{_FEE}\b)){_AMOUNT}",
    # You as who pays, whatever it's for.
    rf"\b(?:{_YOU}|everyone|everybody|(?:all|every|each|first[- ]time|new) (?:new )?(?:workers?|staff|starters?|hires?|agents?"
    rf"|members?))\s+(?:(?:will|must|should"
    rf"|first|also|need to|have to|has to)\s+){{0,2}}(?:(?:pay|front|put (?:in|up"
    rf"|down))s?\b|leave (?=(?:us |a |an |the )*{_AMOUNT}))"
    rf"[^.;\n]{{0,40}}?(?:{_AMOUNT}|\b(?:small|one[- ]time|nominal) (?:sum|amount|{_FEE}))",
    # Your own money put in to work: "Top up your account to unlock tasks", "Buy crypto and send it to our wallet".
    r"\b(?:top up|recharge|fund) your (?:\w+ )?(?:account|wallet|balance)\b",
    r"\b(?:buy|purchase)\b[^.;\n]{0,20}?\b(?:crypto(?:currency)?|bitcoins?|usdt)\b[^.;\n]{0,30}?\b(?:send|transfer)\b",
    # A check to put in your own bank and send on.
    r"\b(?:deposit|cash)\s+(?:it|the|this|our|a)\b[^.\n]{0,80}?\b(?:send|forward|wire|return|transfer)\s+(?:us\s+|back\s+)?(?:the\s+)?(?:rest"
    r"|remainder|balance|difference|remaining)\b(?! sheet)",
))
_A_FEE, _A_DEPOSIT, _SENT, _BY_WAY, _PAID_BY = _MONEY[:5]
_PAID_BACK_FOR_CARDS, _YOU_PAY_IT = _MONEY[-9], _MONEY[-7:-3]
# What anyone at work pays for, which is no price of the job.
_AT_WORK = re.compile(r"\b(?:meals?|lunch\w*|food|coffee|insurance|health|dental|medical|vision|plans?|premiums?|gym|uniforms?|shirts?|boots?|shoes?|tools?"
                      r"|nothing|discount\w*|half price|tax(?:es)?|only|attention|bus|gas|tolls?|toward|per|month|401)\b", re.I)
_HAS_WAY, _HAS_AMOUNT = re.compile(rf"\b{_WAYS}\b", re.I), re.compile(_AMOUNT, re.I)
_HOLDS_IT, _GOES_TO_US = re.compile(_HOLDS, re.I), re.compile(_TO_US, re.I)
_WANTED = re.compile(rf"\b(?:due|payable|required|refund\w*|non-?refundable|collected|your?|you['’]ll|{_YOU})\b|{_AMOUNT}|{_HOLDS}", re.I)
_YOURS_TO_PAY = re.compile(rf"\b(?:{_YOU}|your|please|kindly)\b|^\W*{_SEND}\b", re.I)
# "Pay $20 to start" and "Send your resume and get $500" are what the job pays.
_WAGES = re.compile(rf"^\W*(?:\w+\s+){{0,3}}?(?<!you )(?<!applicants )(?<!candidates )pay\b\W*(?:is|of|from|starts?|range|rate"
                    rf"|{_AMOUNT}(?![\d.,]*\d)(?!\s+(?:to|and)\s+(?:hold|secure"
                    rf"|reserve|activate|unlock"
                    rf"|access|claim|save|release)\b))|{_AMOUNT}\+?\s?(?:/|an?\s|per\s|hourly|hour|hr"
                    rf"|k\b|\+|to\s+{_AMOUNT}|[-–—])", re.I)

# What makes it the employer's to pay, or nobody's.
_PAID_FOR = re.compile(
    r"\b(?:I|[Ww]e|[Oo]ur \w+|[Tt]he (?:company|employer|firm|client)|(?!(?:You|Applicants?|Candidates?|Trainees?|New|Selected|Everyone|Everybody"
    r"|Each|Every|All|Please|Kindly|To|And"
    r"|Then|Just|Once|First|Must)\b)[A-Z][\w&-]+)"
    r"(?:['’]ll| will| can| also| gladly| fully)*\s+(?:cover|pay|provide|buy|supply)s?\b(?! (?:you |it )?back\b)"
    r"|\b(?:employer|company)[- ](?:paid|provided|covered|funded)\b|\b(?:covered|paid|provided|bought|supplied) (?:by|for by) (?:us"
    r"|the (?:company|employer))\b"
    r"|\bat no (?:cost|charge)\b|\bis on us\b|\bfree of charge\b|\b(?:deducted|withheld|taken) from\b|\bstipend\b|\ballowance\b"
    rf"|{_AMOUNT} (?:to|towards?) (?:(?!cover)\w+ )?(?:buy|purchase|spend|set up|your|a|an)\b")
_PAID_BACK = re.compile(r"\breimburs\w*|\b(?:is|are|will be|get|gets) (?:fully )?(?:covered(?! by an?\b)|waived|free|optional)\b|\bback after \d|\b(?:back"
                        r"|returned|refunded) when you (?:leave|go|finish|turn|hand|return)\b", re.I)
_YOU_FIRST = re.compile(rf"\b(?:{_YOU}\s+(?:\w+\s+){{0,2}}?(?:pay|buy|purchase|order|send)|up-?front|buy your|purchase your|pay for your|order your)\b", re.I)
_YOU_PAY = re.compile(rf"\b{_YOU}\s+(?:(?:will|must|should|need to|have to|has to)\s+)?(?:pay|cover|send)\b", re.I)
# The job's own work with money that's somebody else's.
_OTHERS = re.compile(
    r"\b(?:customers?|clients?|vendors|suppliers|users?|shoppers?|guests?|patients?|buyers?|merchants?|donors?|tenants?|residents?|members"
    r"|subscribers?|students?|parents?"
    r"|famil(?:y|ies)|borrowers?|homeowners?|patrons?|policyholders?|accounts payable|payables|receivables?|invoices|ledgers?|reconcil\w*"
    r"|bookkeeping|petty cash|registers?(?! (?:with|for|by|here|now|online))|tellers?"
    r"|point of sale|purchase orders?|escrow|branch|daily|dues|union|exam(?:ination)?s?|civil service|state board|licensing board|fingerprint\w*"
    r"|tuition|parking|housing|rent|dorm|apartment|lost|replacement|lockers?|vans?|trucks?|trailers?)\b"
    r"|\b(?:process|collect|handl|manag|prepar|review|issu|sell|accept|verif|count|balanc|record|track|maintain|monitor|approv|audit|investigat"
    r"|explain|calculat|assess|quot"
    r"|coordinat|overse|administer|reconcil|responsib|assist|order and)(?:e|es|ing|s|y|ies|le|les)?\s+(?:for\s+)?(?!(?:your|of|fees?|payment"
    r"|deposit|charge)\b)", re.I)

_GIVE = (r"(?:send|e-?mail|text|submit|provide|share|give|upload|enter|(?:reply|respond|answer|write back|get back to us) with|include|attach"
         r"|message|fax|forward|supply|confirm|snap|fill in"
         r"|hand over|read (?:it|them)|tell us|let us have|need|requires?|want|ask for|(?:have|keep)(?=[^.\n]{0,60}\bready\b))")
_BANK = (r"(?:(?:online |mobile |internet )?bank(?:ing)?(?: account| app)?(?: and routing)? (?:log-?ins?|passwords?|pins?|credentials|user ?names?"
         r"|details|information|info|accounts?|statements?|numbers?|name|cards?)"
         r"|(?<=your )card (?:details|numbers?|info\w*)|(?<=your )bank balance|routing(?: and account)? numbers?|account (?:and"
         r"|&) routing (?:numbers?|details|information)|(?:debit|credit"
         r"|atm) cards?(?: (?:numbers?|details|photos?))?)")
_LOG_IN = re.compile(r"\bbank(?:ing)?(?: account| app)? (?:log-?ins?|passwords?|credentials|user ?names?|cards?)\b|\b(?:debit|credit"
                     r"|atm) cards?\b|\bpasswords?\b|\byour log-?ins?\b", re.I)
_SOCIAL = (r"(?:social security(?: (?:number|card|details)|(?! (?:benefits|administration|office|income|act|tax\w*|disability|and medicare)))|ssn"
           r"|(?<=your )social(?=\s*(?:$|[,.;&]|and\b|to\b|by\b|so\b|number))|social insurance number|mother['’]?s maiden name)")
_ID = (r"(?:passports?(?: (?:number|page|photo))?|driver['’]?s?['’]? licen[sc]es?|(?<=your )licen[sc]e|(?:(?:state|photo|government|gov['’]?t"
       r"|national)[- ])(?:issued )?(?:photo )?(?:id|identification)(?: cards?)?|id cards?|(?-i:IDs?)(?! badges?\b))")
_PICTURE = r"(?:photos?|photographs?|pictures?|pics?|images?|scans?|scanned cop(?:y|ies)|cop(?:y|ies)|selfies?|front and back|both sides)"
# A name and a password to anything of yours, sent to somebody.
_YOUR_LOGIN = r"your (?:[\w.'’-]+ ){0,3}?(?:log-?ins?|passwords?|pass ?codes?)(?! (?:problems?|issues?|page|screen|trouble|questions?)\b)"
_ASKED_FOR = re.compile(rf"\b{_GIVE}\b(?P<between>[^.;\n]{{0,110}}?)\b(?P<what>{_BANK}|{_SOCIAL})\b"
                        rf"|\b(?:send|text|give|share|tell|e-?mail) (?:us|me|him|her|them|over)?\b[^.;\n]{{0,40}}?\b{_YOUR_LOGIN}\b", re.I)
_WANTED_TOO = re.compile(rf"\b(?P<what>{_BANK}|{_SOCIAL})\b[^.;\n]{{0,60}}?\b(?:is|are|will be|must be) (?:also )?(?:required|needed|requested"
                         rf"|sent|submitted|provided)\b", re.I)
_A_PICTURE = re.compile(rf"\b(?P<selfie>selfies?) (?:with|holding|of you with|next to|beside) (?:your |the |an? )?(?:\w+ )?(?:licen[sc]e|id|passport|card)\b"
                        rf"|\b{_GIVE}\b(?P<between>[^.;\n]{{0,80}}?)\b(?P<how>{_PICTURE})\b[^.;\n]{{0,40}}?\b(?P<what>{_ID})\b"
                        rf"|\b{_GIVE}\b(?P<between2>[^.;\n]{{0,80}}?)\b(?P<what2>{_ID})\b[^.;\n]{{0,30}}?\b(?P<how2>{_PICTURE})\b", re.I)
# A picture of it by phone, both sides of it, or you beside it. A plain copy of a license is what driving jobs ask for.
_BY_PHONE = re.compile(r"\b(?:text|whats ?app|telegram|signal|message)\b|\b(?:front and back|both sides|front (?:&|/) back|selfies?|holding)\b"
                       r"|\b(?:photos?|pictures?|pics?) of (?:the )?(?:your|both|a|an)\b", re.I)
# When a new hire gives these: for payroll, a background check or the right to work.
_AT_HIRE = re.compile(
    r"\b(?:hired?|hires|new employees?|first (?:day|week|month|shift|paycheck)|day one|orientation|on-?boarding|i-?9|e-?verify|eligib\w*"
    r"|authori[sz]\w*|direct deposit|payroll"
    r"|start date|contingent|conditional|after (?:an |the |your )?offer|(?:after|once|when) you (?:accept|start|join|sign|are hired)|workday|adp"
    r"|paychex|gusto"
    r"|upon|once an offer|offer (?:letter|of employment|is (?:made|accepted))|(?:background|credit|reference) (?:check|screening|investigation)s?"
    r"|employment verification"
    r"|valid|proof|able to|if (?:selected|hired|offered)|join(?:ing)? (?:us|the team))\b", re.I)
_BEFORE_HIRE = re.compile(
    r"\bbefore\b[^.;\n]{0,30}?\b(?:interview|offer|call|we (?:can )?(?:schedule|book|speak|talk|consider|review))\b|\bprior to (?:the |your "
    r"|an? )?(?:interview|offer)\b"
    r"|\bwith (?:your|the|this|an?) (?:application|resume|résumé|cv|reply|e-?mail|message)\b|\bin (?:your|the) (?:application|first (?:message"
    r"|e-?mail|text)|reply|e-?mail)\b"
    r"|\bto (?:apply|be considered|schedule|book|hold|secure|reserve|confirm your)\b|\b(?:reply|respond|answer|write back) with\b|\b(?:photos?"
    r"|pictures?|pics?|selfies?) of\b|\bfront and back\b"
    r"|\bby text\b|\b(?:whats ?app|telegram)\b|\bto (?:get|receive) (?:an |your )?(?:interview|offer)\b", re.I)
# Somebody else's papers, or what the employer says of how it keeps them.
_NOT_YOURS = re.compile(
    r"\b(?:customers?|clients?|patients?|members|users|residents|borrowers?|tenants|callers?|students|donors|vendors?|guests?|payees?"
    r"|contractors?|privacy|personal (?:information"
    r"|data) (?:we|that we)|ccpa|gdpr|categories"
    r"|we (?:may )?(?:collect|process|protect|store|keep)|confidential\w*|identity theft|encrypt\w*)\b", re.I)
_YOURS = re.compile(rf"\byour\b|\b{_YOU}\b|\bplease\b|\bkindly\b", re.I)

# A no that takes in all that's asked after it, "We'll never ask you to pay, send money or buy gift cards", and one that says only
# what it stands before, "No phone calls, just pay the fee".
_NEVER_ASKS = re.compile(
    r"(?:\b(?:never|not|cannot|nor|neither)\b|n['’]t\b)(?:\W+[\w'’]+){0,8}?\W+(?:ask|request|require|charge|solicit|demand|collect|expect|want"
    r"|need)\w*\b", re.I)
_NO = re.compile(r"\b(?:never|not|cannot|no|without|nor|neither|free of|zero)\b|n['’]t\b", re.I)
_NEW_CLAUSE = re.compile(r"[;:–—]|\s-+\s|\b(?:but|just|only|instead|so|then|however|although|though)\b|\band (?:you|we|then|please|kindly)\b", re.I)
_TURNS = re.compile(r"[;–—]|\s-+\s|\b(?:but|just|only|instead|so|then|however)\b|\band (?:you|we|then|please|kindly)\b", re.I)
_LISTED = re.compile(
    rf"(?:\W|\b(?:an?|any|or|nor|and|the|for|to|by|on|in|of|at|via|over|with|you|your|us|all|kind|such|stage|time|point|personal|financial"
    rf"|sensitive|information|details|data|numbers?|accounts?|payments?|pay|paid|money|cash|fees?"
    rf"|deposits?|charges?|costs?|training|application|registration|processing|background|checks?|equipment|purchases?|buy|bank|banking|skype"
    rf"|slack|teams|signal|sms|texts?|chat|apps?|messag\w+|social|media|whats ?app|telegram|we ?chat"
    rf"|google|hangouts|facebook|messenger|discord|viber|phone|e-?mail|interviews?|applicants?|candidates?|conduct|hold|use|contact|recruit|hire"
    rf"|send|{_WAYS}|{_KIND})\b)*", re.I)
_LETS_OFF_AFTER = re.compile(r"^\s*,\s*waived\b|^\s*:?\s*(?:is |are |will be |was )?(?:never|not|waived|none|n/a|free)\b", re.I)


def denied(before: str, after: str = "") -> bool:
    """Whether the words before a tell, in its own sentence, say no to it. A no said of something else first doesn't: "No
    phone calls, WhatsApp only", "It isn't expensive: a $30 fee"."""
    if _LETS_OFF_AFTER.match(after):
        return True
    asks = list(_NEVER_ASKS.finditer(before))
    if asks and not _TURNS.search(before[asks[-1].end():]):
        return True
    nos = list(_NO.finditer(before))
    if not nos:
        return False
    since = before[nos[-1].end():]
    if _NEW_CLAUSE.search(since):
        return False
    head, comma, rest = since.partition(",")
    if not comma:
        return len(since.split()) <= 8
    return _LISTED.fullmatch(since) is not None


# An employer warning you of people who use its name. Who it's about, or what to do about them.
_FRAUDS = re.compile(
    r"\b(?:scam\w*|fraud\w*|phish\w*|imperson\w*|impost[eo]rs?|bogus|fake|phony|spoof\w*|legitimate|suspicious|beware|be (?:wary|cautious|aware)"
    r"|red flags?|warning signs?|unsolicited|identity theft"
    r"|(?:claim|purport|pretend)(?:s|ing)? to\b|posing as|not (?:from|affiliated with|associated with) (?:us|[A-Z]\w+)|report (?:any|all|this|it"
    r"|such)|(?:be|been) reported|watch (?:out|for)|protect yourself|isn['’]t us|not us)\b|^\W*they\b", re.I)
_OF_THEM = re.compile(
    r"\bif (?:you|anyone|someone|a recruiter|any)\b|\b(?:anyone|someone|anybody|those|people|individuals|recruiters?|messages?|e-?mails?|offers?"
    r"|postings?|requests?|requested|asked|asking|asks|they|these|such|"
    r"scammers?|fraudsters?|impersonators?|criminals|legitimate)\b|^\W*[a-z]*ing\b", re.I)
_ITS_OWN_ASKING = re.compile(r"\b(?:so|therefore|because|since|hence)\b[^.]{0,40}\b(?:we|you|please)\b|\bwe (?:do |will |also )?(?:ask|require"
                             r"|need|request)\b|\byou (?:must|need to|have to|will need)\b"
                             r"|\b(?:please|kindly) (?:send|pay|wire|provide|submit|text)\b", re.I)


def a_warning(text: str, start: int, end: int) -> bool:
    """Whether a sentence is an employer's warning of frauds who use its name, by itself or as part of a notice it stands in."""
    said = text[start:end]
    if _ITS_OWN_ASKING.search(_AS_THEY_SAY.sub(" ", said)):
        return False
    if _FRAUDS.search(said):
        return True
    return _OF_THEM.search(said) is not None and _FRAUDS.search(text[max(0, start - 400):start] + text[end:end + 160]) is not None


_AS_THEY_SAY = re.compile(r"\b(?:say|claim|tell|insist|stat)\w*\b(?: \w+){0,3}? you (?:must|need to|have to|will need)\b", re.I)


class Ask(NamedTuple):
    what: str  # MONEY, PAPERS or PASSED_ON.
    start: int
    end: int
    sure: bool = True  # Whether it's made to you. One that never says so is only something to check by.


def _sentences(text: str) -> Iterator[tuple[int, str]]:
    for found in _SENTENCE.finditer(text):
        yield found.start(), found.group(0)


# Failing a set way to say it, money beside what comes before a first day, with nobody said to pay it but you.
_A_SUM = re.compile(rf"{_AMOUNT}|\b{_WAYS}\b|\b(?:small|one[- ]time|refundable|non-?refundable|nominal|up-?front) (?:\w+ )?(?:{_FEE}|sum|amount)\b", re.I)
_TO_GET_IN = re.compile(
    rf"\b(?:{_THING}|paperwork|enrol(?:l)?ment|registration|register|uniform|course|class|seat|spot|place|slot|interview|screening"
    rf"|credit (?:report|score|check)|your (?:application|account|file|start|first day))\b", re.I)
_YOU_GET = re.compile(
    rf"\b(?:we|us|our (?:company|team|firm)|[Cc]ompany|employer)\b[^.;\n]{{0,40}}?\b(?:give|offer|provide|pay|cover|reimburse|fund|supply"
    rf"|contribute|match|invest|spend)s?\b|\b(?:{_YOU}|employees|staff|team members|hires|everyone|who \w+)\s+"
    r"(?:\w+\s+){0,2}?(?:receive|get(?! it back)|earn|make|are paid|is paid|enjoy|choose)s?\b|\b(?:receive|get|earn|enjoy) (?:an? |your |up to |[$€£])"
    r"|\b(?:stipend|allowance|bonus(?:es)?|reimburs\w*|budget|salary|wages?|hour(?:ly)?|annual\w*|yearly?|per|month(?:ly)?|week(?:ly)?|benefits?"
    r"|premiums?|401|paid (?:class\w*|training|course|orientation)|tips|up to|value[ds]?|worth|revenue|funding|raised|trillion|million"
    r"|billion|compensation|commission|sales|discounts?|perks?|for every|parking|tuition|relocation|moving|housing|rent|dorm|repay|leave|costs us"
    r"|incentives?|rewards?|range|rate|credits|credited|toward|products?|clients?|competitors?|rivals|company['’]s|our (?:software|platform"
    r"|products?|apps?|systems?))\b|\d\s?[km]\b|[$€£]\s?0\b", re.I)


# "$55,000, truck, phone" is what the job gives. Money asked for has a word that says so, and it's never thousands.
_TO_PAY = re.compile(rf"\b(?:pay(?:s|ing|able|ment)?|paid|costs?|{_FEE}|due|needs?|send|put|cover(?:s|ed)?|front|give|takes?|have|bring|leave|buy"
                     rf"|spend|ask(?:s|ed)?"
                     rf"|require[sd]?|before|clears?)\b|{_HOLDS}", re.I)
_LARGE = re.compile(r"\d{4,}|\d,\d{3}|\d{2,}\s?k\b", re.I)


def _broadly(said: str) -> re.Match[str] | None:
    found = _A_SUM.search(said)
    if (not found or not _TO_PAY.search(said) or _LARGE.search(found.group(0)) or not _TO_GET_IN.search(said)
            or _YOU_GET.search(said) or _OTHERS.search(said) or _PAID_FOR.search(said)
            or _PAID_BACK.search(said) or _WAGES.search(said) or denied(said[:found.start()], said[found.end():]) or denied(said[:found.end()])):
        return None
    return found


_TO_HOLD = re.compile(r"\b(?:hold|secure|reserve|confirm|guarantee|activate|release|unlock|before|prior)\w*\b", re.I)
# What makes money sent some way be yours, beside a word for you: "You'll pay contractors by Zelle" has none of it.
_FOR_YOUR_START = re.compile(rf"{_AMOUNT}|\b(?:please|kindly|applicants?|candidates?|trainees?)\b|\byour (?:\w+ ){{0,2}}(?:{_FEE}|{_THING})\b", re.I)
_FRONTED = re.compile(rf"\b(?:front|advance|put up|cover|pay)\s+(?:the\s+)?costs?\s+of\s+your\s+(?:own\s+)?{_THING}\b", re.I)


def _sent_by_you(said: str, found: re.Match[str], near: str, way: bool) -> bool:
    """Whether money sent, paid or handed over in a sentence is yours, and for the job."""
    words, before = found.group(0), said[:found.start()]
    if re.search(rf"\b{_SEND}\s+(?:\w+\s+){{0,2}}?you\b", words, re.I):
        return False  # "We send you $50 before your first day."
    to_them = bool(_GOES_TO_US.search(near) or _HOLDS_IT.search(near))
    if re.search(r"(?:cards?|checks?)$", words, re.I) and not (to_them or re.search(r"\byou\b", before, re.I)):
        return False  # "Send a thank-you gift card to each volunteer."
    if _WAGES.search(said) or not _YOURS_TO_PAY.search(before + words):
        return False
    noun = re.search(rf"\b(?:{_FEE}|money|funds)$", words, re.I)
    if not way and (not to_them or not noun and words.lower().startswith(("make", "give", "submit"))):
        return False
    return bool(way or noun or not words.lower().startswith("pay") or _TO_HOLD.search(near))


# Without a word for you, a fee that only somebody starting a job would pay, with its sum, may still be one asked of you.
_TO_START_AT_ALL = re.compile(r"\b(?:registration|joining|sign[- ]?up|application|training|processing|enrol\w+|on-?boarding|(?:starter|welcome) (?:kit|pack)"
                              r"|background|screening|activation|placement|(?:every|each|all) new|first[- ]time|first (?:shift|day)|sign up|kit)\b", re.I)


def _money(said: str) -> tuple[re.Match[str], bool] | None:
    """Where a sentence asks for money, and whether it's plain that it asks you."""
    found = _gift_cards(said) or _price_to_start(said) or _money_in(said)
    if found is None or (PUBLIC.search(said) and not _PLAINLY_US.search(said)):
        return None
    if _TO_YOU.search(said):
        return found, True
    fee = _HAS_AMOUNT.search(said) and (_TO_START_AT_ALL.search(said) or _HOLDS_IT.search(said) or _TO_GET_IN.search(said))
    return (found, False) if fee and not _OTHERS.search(said) else None


_CARDS_TO_BUY = re.compile(r"\b(?:buy|purchase|get|pick up|order)\b[^.\n]{0,40}?\bgift ?cards?\b", re.I)
_ON_YOU = re.compile(r"\b(?:your own (?:money|cards?|cash|funds)|(?:with|use) your (?:own )?(?:credit |debit |bank )?(?:cards?|money)"
                     r"|pay you back|reimburs\w*"
                     r"|(?:send|text|e-?mail|give|read|share|message) (?:us|me|(?:\w+ ){0,3}(?:codes?|numbers?|photos?|pictures?)))\b", re.I)
_BUYS = re.compile(rf"\b{_YOU}\b(?! (?:can|may|could)\b)[^.;\n]{{0,40}}?\b(?:buy|purchase|order|pay for|get)\b", re.I)
_BEFORE_YOU_START = re.compile(r"\b(?:before (?:you|your|the|any) (?:\w+ )?(?:begin|start|exam|interview|training|shift|day|call)"
    r"|before your first|to (?:begin|start|get started)"
                               r"|then (?:you )?(?:start|begin))\b", re.I)


def _gift_cards(said: str) -> re.Match[str] | None:
    """Gift cards you're to buy with your own money, or whose numbers you're to pass on, whatever they're said to be for."""
    found = _CARDS_TO_BUY.search(said)
    if not found or not _ON_YOU.search(said) or not re.search(rf"\b(?:{_YOU}|your|please|kindly)\b", said, re.I):
        return None
    return None if denied(said[:found.start()]) else found


def _price_to_start(said: str) -> re.Match[str] | None:
    """Something with a price that you have to buy of them, or before you can begin. Not boots, or a trade's own license."""
    found = _BUYS.search(said)
    if not found or not _HAS_AMOUNT.search(said) or denied(said[:found.end()]) or _PAID_FOR.search(said) or _WAGES.search(said):
        return None
    rest = said[found.end():]
    ours = re.search(rf"\b(?:from|through|at|on|via) (?:us\b|our (?:\w+ ){{0,2}}(?:portal|site|website|link|shop|store|vendor|supplier|partner))"
                     rf"|^ our {_AMOUNT}", rest, re.I)
    first = _BEFORE_YOU_START.search(said) and not _AT_WORK.search(said) and not _OF_A_TRADE.search(said) and not _YOU_GET.search(rest)
    return found if ours and not re.search(r"\b(?:discount|credit|voucher|% off)", said, re.I) or first else None


def _money_in(said: str) -> re.Match[str] | None:
    others = bool(_OTHERS.search(said))
    for pattern in _MONEY:
        for found in pattern.finditer(said):
            before, after, near = said[:found.start()], said[found.end():], said[max(0, found.start() - 90):found.end() + 90]
            way = bool(_HAS_WAY.search(near))
            theirs = (_PAID_FOR.search(said) and pattern is not _PAID_BACK_FOR_CARDS) or (_PAID_BACK.search(said) and not _YOU_FIRST.search(said))
            if theirs or denied(before, after):
                continue
            yours = pattern is _A_FEE and _HAS_AMOUNT.search(near) and re.search(r"\byour?\b", near, re.I) and not _OTHERS.search(before)
            start = _FOR_YOUR_START.search(near) or _HOLDS_IT.search(near) or _PLAINLY_US.search(near) or _TO_GET_IN.search(near)
            if pattern in (_SENT, _BY_WAY, _PAID_BY) and not start:
                continue
            if others and not (way and start and (_GOES_TO_US.search(near) or _YOU_PAY.search(said))) and not yours:
                continue
            if pattern is _A_FEE and not _WANTED.search(said[:found.start()] + " " + after):
                continue
            if pattern in _YOU_PAY_IT and (_AT_WORK.search(near) or _WAGES.search(said)
                                              or (_OF_A_TRADE.search(said) and not _PLAINLY_US.search(said))):
                continue
            if pattern is _SENT and not _sent_by_you(said, found, near, way):
                continue
            return found
    fronted = _FRONTED.search(said)
    if (fronted and re.search(rf"\b{_YOU}\b", said[:fronted.start()], re.I) and not denied(said[:fronted.start()])
            and not _PAID_FOR.search(said) and not _PAID_BACK.search(said)):
        return fronted
    return _broadly(said)


# Failing a set way to ask, what no posting has a reason to name: your bank's own keys and numbers, or your Social Security number.
_NAMED = re.compile(
    rf"\byour\b[^.;\n]{{0,40}}?\b(?:bank(?:ing)? (?:app|cards?|log-?in|passwords?|credentials|user ?names?|details|account (?:numbers?|details"
    rf"|information))|routing numbers?|(?:debit|credit|atm|{_SOCIAL}) cards?|{_SOCIAL})\b"
    r"|\b(?:photos?|pictures?|copy|copies|scans?) of (?:your|the|a|both) (?:\w+ )?(?:debit|credit|bank|atm) cards?\b|\b(?:card number|cvv"
    r"|expiry)\b[^.;\n]{0,40}\b(?:ssn|social security|cvv|expiry)\b", re.I)

_GIVEN_CARD = re.compile(r"\blockers?\b|\bat home\b|\b(?:receive|get|earn|issued?|given|order|come with)\b[^.;\n]{0,30}\bcards?\b", re.I)


# Whose it is: "your bank details", or something the hirers want sent. "You'll confirm bank details" is the job's own work.
_OF_YOURS_TO_US = re.compile(rf"\b(?:please|kindly)\b|{_PLAINLY_US.pattern}|\bwe (?:\w+ )?(?:need|require|ask|want)\b", re.I)
_OF_YOURS = re.compile(rf"\b(?:your|please|kindly|applicants?|candidates?|(?:interested|selected|successful) (?:persons|people|parties))\b"
                       rf"|{_OF_YOURS_TO_US.pattern}|^\W*(?:reply|respond|answer|write back) with\b", re.I)
_BEFORE_THEY_TALK = re.compile(r"\b(?:before|prior to)\b[^.;\n]{0,30}?\b(?:interview|offer|call|we (?:can )?(?:schedule|book|speak|talk))\b", re.I)
# A bank account to have, and a login to keep to yourself.
_KEPT = re.compile(r"\bwith (?:no one|nobody|anyone|anybody)\b|\b(?:need|have|open|want) an? (?:\w+ )?(?:bank|checking) account\b", re.I)
# Papers to show in person, at a test or a first day, are seen and handed back.
_BROUGHT = re.compile(r"^\W*(?:please |you must |applicants (?:must |should )?|candidates (?:must |should )?)?bring\b", re.I)
_IN_PERSON = re.compile(r"\bbring\b[^.;\n]{0,30}?\bin person\b", re.I)
_FROM_AFAR = re.compile(rf"\b(?:send|text|e-?mail|upload|reply|photos?|pictures?|pics?|selfies?|scans?|{_WAYS}|log-?in|password|pin)\b", re.I)
_LAST_FOUR = re.compile(rf"\blast (?:four|4)\b[^.;\n]{{0,20}}?\b{_SOCIAL}", re.I)


def _papers(said: str, around: str) -> re.Match[str] | None:
    """Where a sentence asks for your bank details or proof of who you are, other than as every new hire gives them."""
    if (_BROUGHT.search(said) and not _FROM_AFAR.search(said)) or _IN_PERSON.search(said):
        return None
    if _NOT_YOURS.search(said) or _LAST_FOUR.search(said) or _KEPT.search(said) or (PUBLIC.search(said) and not _OF_YOURS_TO_US.search(said)):
        return None
    for pattern in (_ASKED_FOR, _WANTED_TOO, _A_PICTURE):
        for found in pattern.finditer(said):
            if denied(said[:found.start()], said[found.end():]) or denied(said[:found.start()] + found.group(0)[:20]):
                continue
            early = bool(_BEFORE_HIRE.search(said))
            if not (_OF_YOURS.search(said) or early and _TO_YOU.search(said)):
                continue
            copied = re.search(r"\bcop(?:y|ies)\b|licen[sc]e", found.group(0), re.I)  # Put in with many an application.
            if pattern is _A_PICTURE and not _BY_PHONE.search(said) and not (_BEFORE_THEY_TALK.search(said) if copied else early):
                continue
            if not early and not _LOG_IN.search(found.group(0)) and _AT_HIRE.search(said + " " + around):
                continue
            return found
    named = _NAMED.search(said)
    if (named and not _AT_HIRE.search(said + " " + around) and not _GIVEN_CARD.search(said) and not _OTHERS.search(said)
            and not denied(said[:named.start()] + named.group(0)[:5])):
        return named
    return None


# A word one of the patterns above can't do without, looked for first, since few sentences of a posting have any.
_OF_MONEY = re.compile(rf"[$€£]|dollars|usd|\beth\b|euros|sterling|{_FEE}|{_WAYS}|money|funds|cost|balance|cash|pay|buy|purchase|order|get your"
                       r"|card|wire|\bsum\b|amount", re.I)
_OF_PAPERS = re.compile(r"bank|log-?in|pass ?word|pass ?code|selfie|routing|card|social|\bssn|maiden|passport|licen[sc]e|\bids?\b|identification|cvv", re.I)


# Goods or money that come to you at home, or into your own account, for you to send on.
_COMES_TO_YOU = re.compile(
    r"\b(?:packages?|parcels?|box(?:es)?|deliver(?:y|ies)|shipments?)\b[^.\n]{0,60}?\b(?:to|at|in) your (?:own )?(?:home|house|address|apartment"
    r"|flat|door\w*|residence)\b"
    r"(?! (?:store|branch|terminal|base|office|care|health|depot)\b)"
    r"|\bhome\b(?!s? (?:store|branch|terminal|base|office|care|health|depot)\b)[^.\n]{0,40}?\b(?:receiv|accept|get)(?:e|s"
    r"|ing)?\b[^.\n]{0,20}?\b(?:packages|parcels)\b"
    r"|\b(?:tak|receiv|accept|collect|process|get)(?:e|es|ing|t|s)?\b[^.\n]{0,40}?\b(?:payments?|transfers?|funds|money|deposits)\b[^.\n]{0,40}?"
    r"\b(?:to|into|in|through|with) your (?:own )?(?:personal )?(?:bank )?account\b", re.I)
_SENT_ON = re.compile(
    r"\b(?:re-?ship\w*|re-?pack\w*|re-?label\w*|forward(?: them| it| the| to)|(?:new|our|a|the) labels?|(?:send|ship|mail|pass|wire|move"
    r"|transfer) (?:them|it|the "
    r"(?:money|rest|funds|packages|parcels|boxes)|out|on)\b|drop (?:them|it)|keep(?:ing)? (?:\d|a (?:cut|share|part)))", re.I)


def _passed_on(said: str, following: str) -> re.Match[str] | None:
    """Where a posting has you receive goods or money and send them on, said in one sentence or in two."""
    found = _COMES_TO_YOU.search(said)
    return found if found and _SENT_ON.search(f"{said} {following}") and not denied(said[:found.start()]) else None


# A line that asks for what the lines under it name: "To apply, please send the following:".
_LEAD = re.compile(rf"\b(?:{_GIVE}|{_SEND}|following)\b", re.I)
_ITEM = re.compile(r"[ \t]*(?:[-*•–·▪◦]|\d{1,2}[.)])?[ \t]*(?=\S)")
_ITEMS, _ITEM_LONG = 12, 120


def _listed(text: str) -> Iterator[tuple[int, str, int]]:
    """Each item of a list, after the line that leads to it, as one sentence, with where the item starts and how much of the
    sentence is the lead."""
    lead, left, at = "", 0, 0
    for line in text.split("\n"):
        start, at = at, at + len(line) + 1
        if not line.strip():
            continue
        if line.rstrip().endswith(":") and len(line) <= 200:
            # The line speaks to you, so each item is read as asked of you.
            to_you = _LEAD.search(line) and any(words.search(line) for words in (_TO_YOU, _BEFORE_HIRE, _HOLDS_IT))
            lead, left = (f"Please {line.strip()[:-1]} ", _ITEMS) if to_you else ("", 0)
        elif left and len(line) <= _ITEM_LONG:
            left -= 1
            begins = _ITEM.match(line)
            assert begins  # It isn't blank.
            yield start + begins.end(), lead + line[begins.end():].rstrip(), len(lead)
        else:
            left = 0


_OF_GOODS = re.compile(r"\b(?:your|home)\b", re.I)


@lru_cache(maxsize=20000)
def asked(text: str) -> tuple[Ask, ...]:
    """The first of each kind of asking in a posting's text, with where it is, and one that's sure before one that isn't. An
    employer's warning of frauds who ask is none."""
    found: dict[str, Ask] = {}

    def look(start: int, said: str, before: str, lead: int, warned: Callable[[], bool]) -> None:
        money = _money(said) if not (MONEY in found and found[MONEY].sure) and _OF_MONEY.search(said) else None
        papers = _papers(said, before if len(before) < 60 else "") if PAPERS not in found and _OF_PAPERS.search(said) else None
        for what, at, sure in ((MONEY, *(money or (None, False))), (PAPERS, papers, True)):
            if at and (sure or what not in found) and at.end() > lead and not warned():
                found[what] = Ask(what, start + max(at.start() - lead, 0), start + at.end() - lead, sure)

    def warned_of(start: int, said: str) -> Callable[[], bool]:
        return lambda: a_warning(text, start, start + len(said))

    def of_frauds(said: str) -> Callable[[], bool]:
        return lambda: _FRAUDS.search(said) is not None

    sentences = list(_sentences(text))
    for number, (start, said) in enumerate(sentences):
        following = sentences[number + 1][1] if number + 1 < len(sentences) else ""
        look(start, said, sentences[number - 1][1] if number else "", 0, warned_of(start, said))
        if PASSED_ON not in found and _OF_GOODS.search(said) and (goods := _passed_on(said, following)) and not a_warning(text, start, start + len(said)):
            found[PASSED_ON] = Ask(PASSED_ON, start + goods.start(), start + goods.end())
    if ":\n" in text or ": \n" in text:
        for start, said, lead in _listed(text):
            look(start, said, "", lead, of_frauds(said))
    return tuple(found[what] for what in (MONEY, PAPERS, PASSED_ON) if what in found)
