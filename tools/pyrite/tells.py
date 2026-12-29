"""What a whole posting has in common with a scam, where no one sentence of it says enough.

A scam's words change every month. How it goes doesn't: money or goods come to you first and you pass most of them on, or you
pay for a seat, a kit or a check of yourself, or you hand over what opens your accounts. Around that stand the same odd
things: hired with no interview, only by text, far too much pay for a few easy hours, a boss who can't be met, a price that's
gone tonight. Each kind is found once in a posting and has a weight. An odd thing by itself never marks a posting, since many an
honest ad has one: two do. Only what no job asks, such as passing on money that comes to you or reading out a code you're sent, is
enough alone. What they come to is a mark that says "often" and stops no run (quality.sure).

A sentence that says no to it, that warns of frauds or that's about the job's own customers counts for nothing.
"""
import re
from functools import lru_cache
from itertools import islice
from typing import NamedTuple

from . import asks

ENOUGH = 3  # What the weights must come to.
LIKE_ONE = "Goes the way scams often do, since it"


class Tell(NamedTuple):
    said: str  # What it has, as the mark says it.
    weight: int
    start: int
    end: int


# A price small enough to be asked of you, and not a wage.
_AMOUNT = (r"(?<![\d-])\$\s?\d{1,3}(?:\.\d\d)?(?!\d|[.,]\d|\s?(?:[km]\b|/|an? |per (?!person|adult|head|applicant|worker)|hourly|[-–] ?\$?\d|to \$|plus\b"
          r"|and up))")
_YOU = r"\b(?:you|your|you['’](?:ll|re|ve|d)|applicants?|candidates?|trainees?|agents?|members?|workers?|new (?:hires|starters))\b"
_SHARE = (r"(?:\b(?:keep|deduct|take (?:out|off)?|retain|subtract|minus|less|plus|hold(?:ing)? back) (?:\w+ ){0,3}?(?:\d+(?:\.\d+)? ?%|\$\s?\d|percent|cut\b"
          r"|share\b|commission|salary|pay\b|wages?|fee\b)|\btake (?:out )?yours\b"
          r"|\b(?:your|a|an) (?:\w+ )?(?:\d+(?:\.\d+)? ?%)|\d+(?:\.\d+)? ?% (?:of (?:each|every|the|all)|is yours|as your|commission)|(?:\$\s?\d+"
          r"|\d+ ?%) (?:of|from|on|per|for) (?:each|every)\b[^.\n]{0,30}?\b(?:yours|you keep|for you))")
_THE_REST = r"\b(?:the|what['’]?s|whatever(?: is|['’]s)?) (?:rest|remainder|remaining|balance|difference|left(?: over)?)\b"
_PASSED_ON = r"\b(?:goes|pass|send|forward|transfer|wire|move|pay|give|bring|get|hand|remit|convert|withdraw|test)\w*\b"
_COMES = (r"(?:\b(?:collect|take|accept|receive)\b[^.\n]{0,80}?\b(?:rent|deposits?|payments?|money|month|fees?|donations?|funds)\b[^.\n]{0,30}?\b(?:by"
          r"|through|via|with|on|in) (?:your )?(?:zelle|cash ?app|venmo|paypal|bank transfer|wire|apple pay|crypto\w*|bitcoin)\b|\b(?:payments?|transfers?"
          r"|funds|deposits|donations|gifts?|money|wires?|che(?:ck|que)s?)\b[^.\n]{0,70}?\b(?:to you\b|in your name|(?:in)?to (?:your|an?) (?:\w+ )?account"
          r"|account you hold|\bsend you (?:dollars|money|cash|it)\b|your (?:own |personal )?(?:bank )?account)"
          r"|\b(?:receive|accept|take|collect|get)\b[^.\n]{0,30}?\b(?:client|customer|donor|buyer|incoming|company)?s?['’]? ?(?:payments|transfers|funds"
          r"|donations)\b"
          r"|\b(?:customers?|buyers?|clients?|donors?|people|tenants|they)\b[^.\n]{0,30}?\b(?:send|pay|transfer|wire)s? you\b"
          r"|\b(?:in)?to your (?:\w+ ){0,2}account\b|\b(?:money|payments?|funds|cash)\b[^.\n]{0,20}?\b(?:arrives?|comes?|lands?) (?:with|to|in) you\b"
          r"|\bopen (?:an? )?(?:\w+ ){0,3}account in (?:your|the)\b|\b(?:funds|money|cash)\b[^.\n]{0,20}?\bin your bank\b"
          r"|\b(?:into|through) (?:an account you hold|your (?:own |personal )?(?:bank |checking )?account))")
_CHECK_TO_YOU = (r"(?:\b(?:get|receive)\b[^.\n]{0,30}?\b(?:pay|payment|wages?|salary)\b[^.\n]{0,20}?\b(?:up ?front|in advance|by check)\b|\b(?:mail|send"
                 r"|post)\w*\b[^.\n]{0,60}?\b(?:pay|payment|money|wages|salary)\b[^.\n]{0,30}?\b(?:in advance|up ?front|ahead of time|together with"
                 r"|before you (?:start|begin))\b|\b(?:once|when|after) (?:you(?:['’]ve)? |it )?(?:cash|deposit|clear)\w*\b|\b(?:mail|send|overnight|issue"
                 r"|give|post|hand|courier)\w*\b[^.\n]{0,20}?\byou\b[^.\n]{0,40}?\b(?:che(?:ck|que)|funds|payment|money order)"
                 r"|\b(?:you(?:['’]ll| will)? (?:\w+ )?(?:receive|get|be (?:given|sent|issued|mailed)))\b[^.\n]{0,30}?\bche(?:ck|que)\b|\bche(?:ck"
                 r"|que)\b[^.\n]{0,50}?\b(?:will be|is|comes?|arrives?|sent|mailed)\b[^.\n]{0,30}?\b(?:to you|by (?:\w+ )?mail|by courier|to cover)"
                 r"|\b(?:che(?:ck|que)|bank draft|money order) (?:that |which )?(?:i|we|he|she|you)(?:['’]ll| will| am|['’]m| are|['’]re)\b"
                 r"|\b(?:start-?up )?funds? (?:clears?|is released|are released|lands?)\b|\bpayment\b[^.\n]{0,40}?\bby (?:certified |express "
                 r"|priority )?mail\b|\bfunds?\b[^.\n]{0,30}?\bprovide\b|\b(?:appear|name|printed) on (?:the|your) che(?:ck|que)\b|\b(?:payment|money|pay"
                 r"|funds)\b[^.\n]{0,80}?\bto your (?:home |mailing )?address\b)")
_SPEND_IT = (r"\b(?:cover|buy|shop for|items|purchas\w+|order|vendor|supplier|supplies|equipment|laptop|software|installer|mover|technician|decal|includes?"
             r"|deposit it|cash it|put it in|bank it|seller|gift cards?|errands)\b")


class _Kind(NamedTuple):
    said: str
    weight: int
    is_it: re.Pattern[str]
    unless: re.Pattern[str] | None = None  # What lets it off in its own sentence.
    near: tuple[re.Pattern[str], ...] = ()  # What has to stand close to it too, on this line or the ones round it.
    beside: tuple[re.Pattern[str], ...] = ()  # What its own sentence has to have too, right by it.


_PERK = re.compile(rf"{asks._PAID_FOR.pattern}|(?i:{asks._PAID_BACK.pattern})|(?i:\b(?:stipend|allowance|bonus|benefits?|401|discount|perks?|tuition|voucher"
                   rf"|per diem|paid (?:by|for)|refund\w* (?:with|after|on)|back in your|off your)\b)")


def _re(pattern: str) -> re.Pattern[str]:
    """A pattern for a text in small letters, which is twice as fast to read as one that takes both."""
    return re.compile(pattern)


def _small(text: str) -> str:
    """A text in small letters, each where it was. A few letters of other alphabets get longer in small, so those stay."""
    small = text.lower()
    return small if len(small) == len(text) else "".join(letter.lower() if len(letter.lower()) == 1 else letter for letter in text)


_PAID_TO_BEGIN = (r"\b(?:kit|we issue|certificate|permits?|government|settled|badg\w+|evaluation|release|training course|test course|preparation|enroll"
                  r"|assessment|skills test|pack|seat|exam|study guide|registration|materials|starter|certification|licen[sc]e|software|verification|visa"
                  r"|insurance|courier|delivery|processing"
                  r"|formalit\w+|joining|onboarding|legali[sz]ation|bond|portfolio|trial|deposit|refundable|security|enrol\w*|membership|order|unlock"
                  r"|payments?|costs?|fees?|price|pay|join|sign up|by card|listing|badge|class|course|charge)\b")
# That it's a cost and not a wage, since "$18 in training" is what the job pays.
_A_COST = (r"(?:\b(?:costs?|fees?|deposit|payments?|payable|prices?d?|charge[sd]?|refund\w*|buy|purchase|order|covers?|two payments|try again|enroll?"
           r"|arrange|one[- ]time|just|only|pay (?:the|a|an|for|us|\$)|by (?:card|money order|zelle|check)|join|sign up|reserve|secure|hold|for (?:the|your"
           r"|a|an))\b"
           r"|(?<!pay )(?<!rate )(?<!wage )(?<!salary )\b(?:is|are|of|for|at) (?:just |only |about )?\$|\$\s?\d[\d.]* (?:kit|pack|seat|exam|trial|bond"
           r"|security|registration|membership|starter|courier|delivery|insurance)\b)")
_PAYING = (r"\b(?:week|month|payment|fee|half) (?:up ?front|in advance)\b|\bonce your payment\b|\bafter (?:your )?payment\b|\b(?:(?:recharge"
           r"|top up) (?:your |the )?(?:account|balance|wallet|before|with|it)|prepaid tasks?"
           r"|fund (?:it|your|the account)|minimum balance|own card)\b|\bpayment plans?\b|\b(?:debit|credit) card\b[^.\n]{0,20}\bready\b")
# Letters each kind can't do without, one of each group: looked for first, since most postings have none.
_NEEDS = {
    "has you pass on money that comes to you": (("account", "in your name", "to you", "payments", "transfers", "funds", "donations", "zelle", "transfer",
    "cash", "with you", "venmo", "paypal", "wire"), ("yours", "you keep", "rest", "remain", "balance", "difference", "left", "keep", "deduct", "%",
    "percent", "take out", "take off", "retain", "subtract", "minus")),
    "sends you a check to pass on": (("check", "cheque", "bank draft", "funds", "payment", "money order", "up front", "upfront", "in advance"), ("vendor",
    "supplier", "seller", "installer", "technician", "fitter", "mover", "specialist", "artist", "agent", "dealer", "company", "rest", "remain", "balance",
    "difference", "left")),
    "sends you a check to spend": (("check", "cheque", "bank draft", "funds", "payment", "money order", "up front", "upfront", "in advance"),),
    "has packages come to your home to send on": (("package", "parcel", "box", "carton", "shipment", "goods", "mail arrives", "mail comes", "contents",
    "deliver", "something comes"), ("waybill", "postage", "label", "sticker", "plain ", "drop-off", "new box", "dropoff", "drop off", "repack", "re-pack",
    "reship", "re-ship", "forward ", "post office")),
    "asks for a code or a way into your accounts": (("code", "otp", "pin", "anydesk", "any desk", "team viewer", "teamviewer", "remote access", "screen",
    "using your own", "digit number", "sign in", "log in", "login", "log-in", "password", "credentials", "user id"),),
    "wants your ID or bank details to start": (("social security", "ssn", "routing", "account number", "bank", "passport"),),
    "wants a copy of your ID to start": (("utility bill", "driver", "copy of", "scan of", "photo", "picture"),),
    "has you get your own credit report": (("credit report", "credit score", "credit check"),),
    "takes no meeting or interview": (("interview", "meet", "talk", "speak", "show", "call", "chat", "text", "mail", "messag"),),
    "says you're hired before anyone met you": (("hired", "approved", "selected", "chosen", "picked", "shortlisted", "accepted", "qualified",
    "congratulations", "welcome aboard", "your employment", "offer you", "hire you", "employ you", "your interview", "you scored", "your answers",
    "impress", "reviewed", "caught", "came across", "saw you", "found you", "guaranteed", "instant "),),
    "is only by text or chat": (("text", "message", "chat", "mail only", "whatsapp", "whats app", "telegram", "signal", "wechat", "hangouts", "@", "on line"),),
    "hurries you": (("seat", "spot", "slot", "place", "position", "opening", "space", "today", "tonight", "act now", "act fast", "price goes", "normally",
    "regular", "was $", "call now", "operators", "first ", "gone"),),
    "wants proof that you've paid": (("confirmation", "proof", "receipt", "screenshot"),),
    "sends you to one seller of theirs": (("site", "link", "website", "supplier", "vendor", "partner", "seller", "portal", "page"),),
    "pays you for the people you bring in": (("the more ", "joins", "join", "sign up", "signs up", "bring in", "recruit", "under you", "own boss", "friends"),),
    "has you pay to begin": (("$", "payment", "recharge", "top up", "prepaid task", "fund ", "minimum balance", "own card", "card", "up front", "upfront",
    "in advance"),),
    "uses money that can't be got back": (("usdt", "bitcoin", "btc", "crypto", "wallet", "western union", "moneygram", "money gram", "gift", "zelle",
    "cards", "apple card", "steam card", "play card", "peel", "scratch", "cash app", "cashapp", "venmo", "paypal", "chime", "friends and family",
    "apple pay", "money order", "prepaid card", "cashier", "money transfer"),),
    "has a price paid in ways that can't be got back": (("$",), ("zelle", "cash app", "cashapp", "venmo", "paypal", "chime", "western union", "moneygram",
    "money gram", "bitcoin", "crypto", "usdt", "gift card")),
    "has an employer nobody can meet": (("bless", "god is good", "hello dear", "missionar", "kindly", "overseas", "abroad", "offshore", "out of ",
    "at sea", "impaired", "deaf", "travel", "bad reception", "conference", "mission work", "relocating to", "moving to"),),
    "sells you the way to the job": (("$",), ("book", "guide", "package", "packet", "directory", "kit", "materials", "list", "member", "course", "prep")),
    "has you pay first and be paid back in wages": (("$",), ("refund", "back", "reimburse", "returned", "repaid", "added"), ("first", "second", "1st",
    "2nd", "next")),
    "wants it kept quiet": (("tell", "discuss", "call", "contact", "inform", "mention", "private", "secret", "confidential", "between us"),),
    "has you buy things and promises the money back": (("buy", "order", "purchase", "pay for", "place"), ("return", "refund", "back", "plus")),
    "pays you to click, rate or post": ((" like", "rate", "review", "optimi", "boost", "follow", "click", "tasks", "account", "commission"),),
    "promises what nobody can": (("guarantee", "100%", "not affiliated", "not connected", "not associated", "unlimited income", "% return", "% profit",
    "% ", "money back", "money-back", "?", "without ", "your money", "refund", " of "),),
}
_NO_SKILL = _re(r"\bno (?:prior |previous |work )?(?:experience|degree|skills?|resume)\b|\bnot? (?:experience|degree) (?:needed|required|necessary)\b"
                r"|\bany (?:major|age|state)\b|\banyone can\b")
_KINDS = tuple(_Kind(*each) for each in (
    ("has you pass on money that comes to you", 4, _re(_COMES), None, (_re(_SHARE + "|" + _THE_REST), _re(_PASSED_ON))),
    ("sends you a check to pass on", 4, _re(_CHECK_TO_YOU), None, (_re(_THE_REST + r"|\b(?:our|the|a|his|her) (?:\w+ ){0,3}?(?:company['’]s (?:money|share"
        r"|part|fee)|vendor|supplier|seller|installer|technician|fitter|movers?|moving company|specialist|artist|agent|dealer)\b"),)),
    ("sends you a check to spend", 2, _re(_CHECK_TO_YOU), None, (_re(_SPEND_IT),)),
    ("has packages come to your home to send on", 4, _re(r"\b(?:packages?|parcels?|box(?:es)?|cartons?|shipments?|goods|mail (?:arrives|comes)|contents"
                                                         r"|deliver(?:y|ies)|something comes)\b"), None, (
        _re(r"\b(?:be )?(?:at )?home (?:between|during|all day|most days|in the day)\b|\b(?:to|at|in|from) your (?:\w+ )?(?:home|house|door\w*|address"
            r"|apartment)\b|\bhome address\b|\byour address\b|\bat[- ]home\b|\bfrom home\b|\bhome[- ]based\b|\btheir (?:residence|home|house)\b"
            r"|\byour (?:residence|place)\b|\((?:home|remote)\)"),
        _re(r"\b(?:labels?|waybills?|(?:new|fresh|another|different) box|postage|stickers?|plain (?:box|packaging|wrapp\w+)|re-?pack\w*|re-?ship\w*"
            r"|re-?label\w*|forward (?:them|it|packages|parcels)|post office|drop-?off (?:point|location|site))\b"))),
    ("asks for a code or a way into your accounts", 3, _re(r"\b(?:send|share|give|tell|read|forward|text|enter|confirm)\b[^.\n]{0,50}?\b(?:code|codes"
                                                           r"|one-time (?:pass\w+|pin)|otp)\b[^.\n]{0,40}?\b(?:to (?:me|us)|you (?:get|receive)"
                                                           r"|(?:when|once|after|as soon as) it arrives|your phone)\b"
        r"|\b(?:any ?desk|team ?viewer|remote access to your|screen ?share your)\b|\b(?:verification|security|confirmation|(?:four|five|six|4|5"
        r"|6)[- ]digit) (?:code|number|pin)\b(?=[^\n]{0,120}\b(?:reply|send|text|read|give|share|tell|forward)\b)|\b(?:log"
        r"|sign) in\b[^.\n]{0,40}?\b(?:through|with|using|at|on) (?:my|this) (?:\w+ )?link\b|\busing your own (?:\w+ )?account\b|\b(?:log-?in|password"
        r"|credentials)\b[^.\n]{0,30}?\b(?:for|to|of) your\b[^.\n]{0,20}?\b(?:bank|account|e-?mail)|\buser (?:id|name) and password\b"),
        re.compile(r"\b(?:promo|discount|zip|area|referral|keypad|dress|building|fire|source|billing|medical|review)\b", re.I)),
    ("wants your ID or bank details to start", 2, _re(r"\b(?:social security (?:number|card)|ssn|routing(?: and account)? numbers?|account number"
                                                      r"|bank (?:you use|name)|name of (?:your|the) bank|your (?:name, )?bank\b|passport)\b"),
        re.compile(r"\b(?:hir(?:e|ed|ing)|i-?9|offer|orientation|e-?verify|screening|background|valid|must (?:have|hold)|possess|need a|bring|first day"
                   r"|clean|commercial|cdl|check\w*|verif\w*|collect\w*|customers?|clients?|callers?|workday|adp"
                   r"|appl(?:y|ies) for|open accounts|authori[sz]\w*|right to work)\b", re.I),
        (_re(r"\b(?:send|upload|reply|text|e-?mail|provide|fill (?:in|out)|share|submit|have (?:these|your|the)|include|front and back|the following"
             r"|form)\b"),)),
    ("wants a copy of your ID to start", 2, _re(r"\b(?:utility bill|driver['’]?s? licen[sc]e|(?:copy|scan|photos?|pictures?) of (?:an?|your) (?:\w+ )?(?:id"
                                                r"|licen[sc]e))\b"),
        re.compile(r"\b(?:hir(?:e|ed|ing)|i-?9|offer|orientation|valid|must (?:have|hold)|possess|need a|bring|first day|clean|commercial|cdl|check\w*"
                   r"|verif\w*|collect\w*|customers?|clients?|transcripts|nurs\w+|resume|references)\b", re.I),
        (_re(r"\b(?:send|upload|reply|text|e-?mail|fill (?:in|out)|share|submit|have (?:these|your|the)|front and back|both sides|the following)\b"),)),
    ("has you get your own credit report", 3, _re(r"\bcredit (?:report|score|check)\b[^\n]{0,160}?\b(?:link|site|website|trial|forward|send|screenshot|page"
                                                  r"|free)\b"),
        re.compile(r"\b(?:we (?:will )?(?:run|order|pull)|authori[sz]e|consent|customers?|clients?|applicants['’])\b", re.I)),
    ("wants proof that you've paid", 3, _re(r"\b(?:send|text|e-?mail|upload|share|forward|show)\b[^.\n]{0,40}?\b(?:payment confirmation"
                                            r"|confirmation of (?:the |your )?payment|proof of (?:the |your )?payment|(?:payment|transfer) receipt"
                                            r"|screenshot of (?:the|your) (?:payment|transfer))\b|\bsend a screenshot\b"),
        re.compile(r"\b(?:customers?|clients?|vendors?|tenants?|carriers?)\b", re.I)),
    ("sends you to one seller of theirs", 2, _re(r"\b(?:get|buy|order|purchase|obtain|pull|take)\b[^.\n]{0,50}?\b(?:only |just )?(?:from|through|at|on|using"
                                                 r"|via) (?:the|this|our|that) (?:\w+ )?(?:site|link|website|supplier|vendor|partner|seller|portal"
                                                 r"|page)(?: below| only| here)?\b"),
        re.compile(r"\b(?:orientation|appl(?:y|ication)|customers?|clients?|inventory|parts|materials|stock|discount|shifts?|schedule|scrubs|uniforms?"
                   r"|benefits?)\b", re.I)),
    ("pays you for the people you bring in", 2, _re(r"\bthe more (?:people|friends|members)\b|\b(?:each|every|everyone|whoever|people|friends"
                                                    r"|person)\b[^.\n]{0,25}?\b(?:who |that |you |they )?(?:joins?|signs? up|bring in|recruits?"
                                                    r"|enrol\w*)\b[^.\n]{0,40}?\b(?:pays? you|earn\w*|commission|under you)\b"
                                                    r"|\bearn\b[^.\n]{0,60}?\b(?:everyone|people|friends) (?:they|you) (?:sign up|bring|recruit)"
                                                    r"|\bbe your own boss\b|\bteam leader\b[^.\n]{0,20}\bfriends\b"),
        re.compile(r"\b(?:referral|refer a|students?|patients?)\b", re.I)),
    ("takes no meeting or interview", 2, _re(r"\b(?:interview\w*|questions)\b[^.\n]{0,70}?\b(?:type|typed|in writing|by message|write back)\b"
                                             r"|\binterviews?\b[^.\n]{0,50}?\bchat\b|\bno (?:\w+ )?interviews?\b|\bwithout (?:an? )?(?:\w+ )?interview\b"
                                             r"|\binterview\w*\b[^.\n]{0,40}?\b(?:not (?:needed|required|necessary)|(?:by|over|via|on"
                                             r"|through) (?:\w+ )?(?:text|chat|e-?mail|messag\w+))\b"
        r"|\b(?:can(?:no|['’])t|unable to|not able to|not be able to|won['’]t be able to)\b[^.\n]{0,20}?\b(?:meet|talk|speak|interview|show|call)\b"
        r"|\b(?:process|hiring|onboarding|training)\b[^.\n]{0,25}?\b(?:only |entirely |all )?(?:by|over|via|through|in) (?:\w+ )?(?:chat|text|e-?mail)\b"
        r"|\b(?:process|hiring|onboarding|training|interview)\b (?:is|will be|are) (?:\w+ )?chat[- ]based\b"),
        re.compile(r"\b(?:phone|video|person|on-?site|come (?:in|to|by)|walk in|stop (?:in|by)|plant|gate|customers?|clients?)\b(?! interview)", re.I)),
    ("says you're hired before anyone met you", 2, _re(r"\byou(?:['’]re| are| have been|['’]ve been| were)\b(?: now| already| hereby| and you are)? (?:hired"
                                                       r"|approved|pre-?approved|selected|chosen|picked|shortlisted|accepted|qualified)\b(?! (?:for"
                                                       r"|to) an interview)|\bcongratulations\b|\byou scored\b|\bwent over your answers\b|\bwelcome aboard\b"
                                                       r"|\b(?:agreed|decided|pleased|happy|glad) to (?:your employment|(?:offer|employ|hire) you)\b"
                                                       r"|\byour interview (?:score|answers?|result)\b"
        r"|\byour (?:resume|résumé|cv|profile|application)\b[^.\n]{0,40}?\b(?:impress\w*|has been (?:reviewed|approved|selected)|caught)\b|\b(?:came across"
        r"|saw|found) (?:you (?:on|through|via)\b|your (?:resume|résumé|cv|profile|instagram|photos?|page|account)\b)|\b(?:guaranteed|instant) (?:job|hire"
        r"|placement|position|start)\b|\bjob guaranteed\b"),
        re.compile(r"\b(?:once|if|when|after|until|unless|before)\b", re.I)),
    ("is only by text or chat", 2, _re(r"\b(?:text|chat|message|e-?mail|whats ?app)s?(?: or \w+)? only\b|\bonly (?:by|via|through|over|on) (?:text|chat"
                                       r"|e-?mail|whats ?app|telegram|signal)\b|\b(?:message|text|add|contact|write|reach|join|reply)\b[^.\n]{0,60}?\b(?:on"
                                       r"|via|over|by|through|using|our|the|is)\b[^.\n]{0,12}?\b(?:whats ?app|telegram|signal|wechat|hangouts)\b"
        r"|\b(?:telegram|whats ?app|signal)\b[^.\n]{0,20}?(?:@|:|\bgroup\b)|\b(?:mentor|coach|receptionist|recruiter|agent"
        r"|dispatcher)\b[^.\n]{0,30}?\b(?:text|message|chat with)(?:s|es)? you\b|\bmessage me\b|\b(?:search|add|find|message|contact|text|reach"
        r"|dm)\b[^.\n]{0,40}?(?<![\w.])@\w{3,}|\bon line: ?\w"),
        re.compile(r"\b(?:never|customers?|clients?|leads|parents|support happens)\b", re.I)),
    ("hurries you", 2, _re(r"\bonly \d+ (?:more )?(?:seats?|spots?|slots?|places?|positions?|openings?|spaces?)\b|\b\d+ (?:seats?|spots?|slots?|places?"
                           r"|spaces?) (?:left|remain\w*|only)\b|\b(?:seats?|spots?|slots?|places?|spaces?)\b[^.\n]{0,25}?\b(?:left|limited|nearly gone"
                           r"|remain|filling fast|close (?:at|by|tonight))\b"
        r"|\b(?:today only|only (?:for )?today|by tonight|before (?:it|they)['’]?(?:re|s)? gone|act (?:now|fast)|price goes up|\(?(?:normally|regular(?:ly)?"
        r"|was) \$|\$\d+ regular|call now|operators (?:are )?(?:standing|waiting)|first \d+ (?:people|applicants))\b|\$\d+ today\b"),
        re.compile(r"\b(?:parking|class size|theat(?:er|re)|housing)\b", re.I)),
    ("pays far more than such work does", 2, _re(r"(?!)"), None),  # Worked out by _far_too_much.
    ("has you pay to begin", 2, _re(rf"{_AMOUNT}|{_PAYING}"), _PERK, (), (_re(rf"{_PAID_TO_BEGIN}|{_PAYING}"), _re(rf"{_A_COST}|{_PAYING}"))),
    ("uses money that can't be got back", 2, _re(r"\b(?:usdt|bitcoin|btc|crypto (?:wallet|atm)|(?:your|company|our) wallet|western union|money ?gram"
                                                 r"|gift ?cards?|(?:store|apple|steam|play) cards?|\$\d+ (?:\w+ )?cards|(?:peel|scratch)(?:ing)? (?:them"
                                                 r"|the back|off the)|zelle|cash ?app|venmo|paypal|chime|friends and family|apple pay|apple cards?"
                                                 r"|money orders?|prepaid cards?|cashier['’]?s che(?:ck|que)|money transfer)\b"),
        re.compile(r"\b(?:sell\w*|customers?|clients? pay|patients?|tips?|guests?|creators?|volunteers?|holidays?|engineers?|you(?:['’]re| are)? paid"
                   r"|we pay you|paid (?:same day|daily|weekly|by)|after each|collect|payable|final payments|spot|told|bonus|perk|raffle|benefits?|fraud"
                   r"|ACH)\b", re.I)),
    ("has a price paid in ways that can't be got back", 3, _re(rf"{_AMOUNT}[^\n]{{0,60}}?\b(?:by|through|via|with|using|on|in) (?:your )?(?:zelle|cash ?app"
        rf"|venmo|paypal|chime|western union|money ?gram|bitcoin|crypto|usdt|gift cards?)\b"),
        re.compile(r"\b(?:customers?|clients?|guests?|tips?|we pay|you(?:['’]re| are)? paid|bonus|raffle|allowance|stipend)\b", re.I), (),
        (_re(_PAID_TO_BEGIN),)),
    ("has an employer nobody can meet", 2, _re(r"\bgod (?:bless|is good)\b|\bhello dear\b|\bmissionar(?:y|ies)\b|\b(?:stay|be) blessed\b|\bkindly\b|\b(?:i"
                                               r"|i['’]m|we|we['’]re|my \w+|dr|mr|mrs)\b[^.\n]{0,60}?\b(?:overseas|abroad|offshore|out of (?:the )?(?:state"
                                               r"|country|town)|at sea|hearing[- ]impaired|deaf|travell?ing for|bad reception|(?:in|at|attending) (?:a|an"
                                               r"|the) (?:\w+ )?conference|mission work|(?:relocating|moving) to your)\b"),
        re.compile(r"\b(?:customers?|suppliers?|clients?|shifts?|crew|ship\w*|vendors?|teach|schools?|our (?:office|team)|per diem)\b", re.I)),
    ("sells you the way to the job", 2, _re(r"\b(?:placement|hiring|employment|job|jobs|registration|application|exam) (?:materials|book|guide|package"
                                            r"|packet|directory|kit)\b|\b(?:test|exam) (?:course|prep\w*)\b|\blists? of (?:\w+ )?(?:employers|companies"
                                            r"|openings|jobs|facilities)\b|\bmembers['’]? area\b|\bmemberships?\b[^.\n]{0,30}\b(?:left|price|low|fee)\b"),
        re.compile(r"\b(?:customers?|clients?|benefits?|students|free|maintain|keep)\b", re.I), (_re(_AMOUNT),)),
    ("has you pay first and be paid back in wages", 2, _re(r"\$\s?\d[^.\n]{0,110}?\b(?:refund\w*|(?:gives?|given|paid|pays?|comes?) (?:it )?back"
                                                           r"|reimburse\w*|returned|repaid|added)\b[^.\n]{0,30}?\b(?:with|in|to|on|out of|from) (?:your "
                                                           r"|the )?(?:first|second|1st|2nd|next)\b[^.\n]{0,15}?\b(?:salary|pay\w*|wages?|check)\b"),
        re.compile(r"\b(?:boots?|shoes|uniforms?|scrubs|tools)\b", re.I)),
    ("wants it kept quiet", 2, _re(r"\b(?:do not|don['’]t|never|please avoid)\b[^.\n]{0,20}?\b(?:tell|discuss|contact|inform|mention"
                                   r"|call)\b[^.\n]{0,50}?\b(?:main office|front office|human resources|bank|carrier|hospital|police|anyone|family"
                                   r"|post office|orders)\b|\bkeep (?:\w+ ){0,3}(?:private|secret|confidential|between us)\b"),
        re.compile(r"\b(?:patients?|hipaa|customers?|clients?|student)\b", re.I)),
    ("pays you to click, rate or post", 2, _re(r"\bpaid to (?:like|rate|review|follow|watch|click|test)\b|\b(?:like|rate|review|optimi[sz]e|boost|follow"
                                               r"|click)\b[^.\n]{0,40}?\b(?:apps?|videos?|products?|hotels?|pages|ads|listings)\b[^.\n]{0,80}?\b(?:phone"
                                               r"|daily|day|commission|paid|pay|earn)\b|\b\d+ (?:tasks|clicks)\b|\b(?:training|work) account\b"
                                               r"|\bcommission\b[^.\n]{0,40}?\bwithdraw\w*\b"),
        re.compile(r"\b(?:engineer|users|campaigns?|you['’]ll own|manage)\b", re.I)),
    ("asks for no experience", 1, _NO_SKILL),
    ("wants no experience for work at home", 1, _re(r"(?!)")),  # Found by its two halves.
    ("has you buy things and promises the money back", 2, _re(r"\b(?:buy|order|purchase|pay for)\b[^.\n]{0,90}?\b(?:your own|own (?:card|money|plan|account"
        r"|credit))\b|\byou (?:buy|order|purchase|place)\b|^\W*(?:buy|order|purchase|place)\b"),
        re.compile(r"\b(?:customers?|clients?|supplies|tools|boots|shoes|uniforms?|shirts?|trousers|pants|scrubs|parts|materials|stock|inventory|mileage"
                   r"|travel)\b", re.I),
        (_re(r"\b(?:returns?|refunds?|pays?|sends?|gives?)\b[^.\n]{0,30}?\b(?:price|cost|money|you|it)\b[^.\n]{0,30}?\b(?:plus|back|and \d+ ?%|with)\b"),)),
    ("promises what nobody can", 2, _re(r"\bguarantee[ds]?\b[^.\n]{0,40}?\b(?:job|placement|pass\w*|score|income|return|you get)\b|\breturn your money\b"
                                        r"|\bkeep \d+ ?% of (?:what|the profit|profits|your)\b|\b(?:100%|guaranteed) (?:pass|placement|profit|return|income"
                                        r"|job)\b|\b(?:bad credit|criminal record|no background check|can['’]t pass[^.\n?]{0,30})\?|\bwithout (?:classes"
                                        r"|the classes|an? exam|the exam|the test|a test)\b|\b100% accepted\b|\bpermit is approved\b|\bnot (?:affiliated"
                                        r"|connected|associated) with (?:\w+ ){0,3}(?:government|postal|united states|federal)\b|\bunlimited income\b"
        r"|\b\d+% (?:return|profit)\b|\b\d+% (?:\w+ )?pass\b|\bmoney[- ]back\b|\b\d+ (?:out )?of (?:every )?\d+ (?:of our )?(?:members|applicants|students"
        r"|agents|graduates)\b|\brefund(?:ed)? (?:you )?if you(?:['’]re| are)?n['’]?o?t hired\b"), re.compile(r"\b(?:hours|clients?|customers?)\b", re.I)),
))
_FEE, _PAID_LATER, _NO_SKILL_ASKED = "has you pay to begin", "has you pay first and be paid back in wages", "asks for no experience"
_FAR, _HOME = "pays far more than such work does", "wants no experience for work at home"
_AT_HOME = _re(r"\b(?:from (?:your )?(?:home|phone|anywhere)|at[- ]home|home[- ]based|remote(?:ly)?|online job|kitchen table|your own hours"
               r"|any time you like)\b")

_IN_WORDS = {word: number for number, word in enumerate(("two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"), 2)}
_HOURS = rf"(?P<hours>\d{{1,2}}|{'|'.join(_IN_WORDS)})(?:\s?(?:-|–|to)\s?(?P<more>\d{{1,2}}|{'|'.join(_IN_WORDS)}))?\+? ?(?:hours?|hrs?)\b"
_A_WEEK = _re(r"\$\s?(?P<sum>\d[\d,]*)(?:\.\d+)?(?:\s?(?:-|–|to)\s?\$?\d[\d,]*)? ?(?:a |an |per |each |every |/ ?)?(?P<per>week(?:ly)?|day|daily"
              r"|month(?:ly)?)\b"
              r"|\b(?:earn|make|for|pays?) (?:up to |from |about )?\$\s?(?P<sum2>\d[\d,]*)(?=[^.\n]{0,40}(?:[.\n]|$))")
_HOURS_A_DAY = _re(rf"\b{_HOURS}(?:\s(?:a|per|each|every)|/) ?(?P<per>day|week)\b|\b(?:about|for|only"
                   rf"|just) {_HOURS.replace('hours>', 'hours2>').replace('more>', 'more2>')}(?=\W|$)|\b(?P<minutes>\d{{2}})(?:\s?(?:to|-"
                   rf"|–)\s?\d+)? (?:minutes|mins?) (?:(?:a|per|each) day|daily)\b")
_HOURLY = _re(r"\$\s?(?P<sum>\d{2,3})(?:\.\d\d)?(?:\s?(?:-|–|to)\s?\$?\d+(?:\.\d\d)?)? ?(?:an |per |/ ?|/)(?:hour|hr|h)\b")
_FOR_IT = _re(r"\W*(?:for|at|pays?|paid)?\W*")
_FEW, _TOO_MUCH = 12, 45  # Hours a week that are few, and what an hour of work with no skill named isn't paid.


def _far_too_much(text: str) -> re.Match[str] | None:
    """Where a posting gives pay that comes to far more an hour than work with no skill asked for has."""
    unskilled = _NO_SKILL.search(text)
    for hourly in _HOURLY.finditer(text):
        if unskilled and int(hourly["sum"]) >= 35:
            return hourly
    hours = _HOURS_A_DAY.search(text)
    for paid in _A_WEEK.finditer(text):
        amount, per = int((paid["sum"] or paid["sum2"]).replace(",", "")), (paid["per"] or "")[:3]
        if not per and hours and hours["per"] and _FOR_IT.fullmatch(text, hours.end(), paid.start()):
            per = hours["per"][:3]  # "Seven hours a week for $450".
        if not per and not (hours and hours["minutes"]):
            continue  # "Earn $400" says no time it's for, unless each day's work is said to be minutes.
        if hours is None:
            continue
        if hours["minutes"]:
            count, span = 1, "day"
        else:
            said = hours["more"] or hours["hours"] or hours["more2"] or hours["hours2"]
            count, span = _IN_WORDS.get(said) or int(said), (hours["per"] or "week").lower()
        week = count * 5 if span == "day" else count
        weekly = amount * 5 if per in ("day", "dai", "") else amount / 4.3 if per == "mon" else amount
        if week and week <= 2 * _FEW and weekly / week >= _TOO_MUCH:
            return paid
    return None


def _sentence(text: str, start: int, end: int) -> tuple[int, int]:
    """Where the sentence, or the line, round a place in a text starts and ends. What it runs on over ends where that does."""
    before = max(max(text.rfind(mark, max(0, start - 400), start) for mark in ("\n", ". ", "! ", "? ")), start - 401)
    after = [at for mark in ("\n", ". ", "! ", "? ") if (at := text.find(mark, end, end + 400)) >= 0]
    return max(before + 1, 0), min(after) if after else min(len(text), end + 400)


# These say no to something else than the price or the check after them.
_NOT_A_NO = re.compile(r"\b(?:without (?:an? |the )?|no )(?:class(?:es)?|exams?|tests?|experience|interviews?)\b", re.I)
_AROUND = 600  # How far off the rest of a kind may stand.
_BESIDE = 50  # And how far off a price its reason may.
_MOST = 50  # How many places a kind is looked for in, which few postings come near.


def _might(small: str, kind: _Kind) -> bool:
    return all(any(letters in small for letters in group) for group in _NEEDS.get(kind.said, ()))


def _found(text: str, small: str, kind: _Kind) -> re.Match[str] | None:
    for match in islice(kind.is_it.finditer(small), _MOST):
        start, end = _sentence(text, match.start(), match.end())
        if kind.unless and kind.unless.search(text, start, end) or asks.a_warning(text, start, end):
            continue
        if asks.denied(_NOT_A_NO.sub("", text[start:match.start()])):
            continue
        by_it = small[max(start, match.start() - _BESIDE):min(end, match.end() + _BESIDE)]
        if not all(beside.search(by_it) for beside in kind.beside):
            continue
        around = small[max(0, match.start() - _AROUND // 2):match.end() + _AROUND]
        if all(near.search(around) for near in kind.near):
            return match
    return None


_MAIL = re.compile(r"@[\w-]+(?:\.[\w-]+)+")


@lru_cache(maxsize=20000)
def tells(text: str) -> tuple[Tell, ...]:
    """Each kind of thing a posting has in common with a scam, once, the heaviest first."""
    text = _MAIL.sub(lambda mail: "@" + "x" * (len(mail[0]) - 1), text)  # "jobs@contoso-hiring.example" says nothing of hiring.
    small = _small(text)
    worth = [kind for kind in _KINDS if _might(small, kind)]
    if sum(kind.weight for kind in worth) < ENOUGH:
        return ()
    found = []
    for kind in worth:
        if kind.said == _FAR:
            match = _far_too_much(small)
        elif kind.said == _HOME:
            match = _AT_HOME.search(small) if _NO_SKILL.search(small) else None
        else:
            match = _found(text, small, kind)
        if match:
            found.append(Tell(kind.said, kind.weight, match.start(), match.end()))
    has = {tell.said for tell in found}
    # The same money counts once, and "no experience" says something only beside a price.
    found = [tell for tell in found if not (tell.said == _FEE and _PAID_LATER in has or tell.said == _NO_SKILL_ASKED and _FEE not in has)]
    return tuple(sorted(found, key=lambda tell: -tell.weight))


def adds_up(text: str) -> tuple[Tell, ...]:
    """A posting's tells where they come to enough, or else none."""
    found = tells(text)
    return found if sum(tell.weight for tell in found) >= ENOUGH else ()


def label(found: tuple[Tell, ...]) -> str:
    """The mark such a posting has, with up to three of its tells."""
    first = [tell.said for tell in found[:3]]
    return f"{LIKE_ONE} {' and '.join([', '.join(first[:-1]), first[-1]]) if len(first) > 1 else first[0]}"
