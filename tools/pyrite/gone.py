"""Whether a posting says it's no longer open to you: filled, closed, withdrawn or on hold, or only for those who work there.

There's no end to the ways to say it, so a sentence is read by its parts rather than by a list of wordings. The day, the
reference number and a heading such as "UPDATE 1/12:" are set aside first. Then something has to be said to be over, and it
has to be the opening: by a word for one, by the job's own title, or by those who hire having found someone. One that only may
be, that is over for some, or that is somebody's duty ("so that all positions are filled") isn't. Looser wordings count where a
notice stands: in the posting's first lines or its last, in capitals, or on a line of its own.

closehint.py shows what's found, with its sentence. Nothing here leaves a job out.
"""
import re
from collections.abc import Iterator
from typing import NamedTuple

OVER, STAFF = "closed", "staff"


class Said(NamedTuple):
    how: str  # OVER or STAFF.
    sentence: str


_OPENING = (r"(?:positions?|roles?|jobs?|openings?|vacanc(?:y|ies)|postings?|posts?|requisitions?|reqs?|listings?|recruitments?|recruiting|competitions?"
            r"|search(?:es)?"
            r"|seats?|spots?|slots?|places|shifts|announcements?|ads?|adverts?|advertisements?|hiring|applications?|applicant pool|bidding|intake"
            r"|opportunit(?:y|ies)"
            r"|(?:posting|application|hiring|filing|bidding) (?:period|window|process)|(?<=\ball )(?:\d+|two|three|four|five|six|seven|eight|nine"
            r"|ten)(?: of (?:them|these))?)")
# How an opening is over, whatever comes next.
_DONE = (r"(?:filled|closed(?![- ](?:loop|end|cell|won|captioned|source|circuit))|cancell?ed|withdrawn|suspended|frozen|paused|(?:put |placed )?on (?:hold"
         r"|pause)|expired|concluded|ended(?! up)"
         r"|finished|complete[d]?|gone|rented|pulled|removed|taken (?:down|off)|deactivated|discontinued|unfunded|defunded|posted (?:in error|by mistake|twice)"
         r"|shut(?! down)|dead(?= as\b|\W*$|[.,;!])|scrapped|axed|void|given out|given away|spoken for|claimed|snapped up|archived|inactive|obsolete|stalled"
         r"|not (?:moving|going) (?:forward|ahead)|not proceeding|off the (?:table|market)"
         r"|over(?=\W*$|[.,;!)]| for (?:now|this|20))|taken(?=\W*$|[.,;!)])|unavailable(?=\W*$|[.,;!)]| at)"
         r"|no longer (?:exists?|(?:\w+ )?(?:open|available|active|vacant|needed|accepted|taken|posted|live|funded))|not (?:currently |being "
         r"|now )?(?:available|accepted|taken|open)(?=\W*$|[.,;!)]| at (?:this|the present)| right now| any ?more)"
         r"|(?:not (?:be|being)|no longer being) (?:filled|funded|recruited|accepted|taken))")
_SOFTLY = r"(?:(?:now|since|already|all|both|temporarily|currently|officially|indefinitely|unfortunately|also|recently|just|sadly|successfully|presently) )"
_IS = rf"(?:(?:has|have|is|are|was|were|['’]s|['’]ve) {_SOFTLY}{{0,2}}(?:been |being )?{_SOFTLY}?)"
# What follows shows it's how one is filled, or when, and so no news of this one.
_GOES_ON = (r"(?!\s+(?:with|through|via|from|as|when|once|if|only|fast|quickly|within|every|each|until|daily|weekly|automatically|on a|on the|on (?:\w+day"
            r"|week|holiday)s"
            r"|in (?:the|order|person|\w+ (?:days|weeks))|by (?!the (?:client|employer|company|department|city|county|state|district|agency|owner|manager)\b"
            r"|(?:an?|another|our|one of our) (?:\w+ ){0,2}(?:candidate|applicant|employee|hire|person)\b)"
            r"|to (?!(?:an?|another|someone|all|new|further|additional|applicants|applications|the public|outside|external)\b)"
            r"|for (?!now\b|the (?:time|season|year|summer|spring|winter|fall|20)|this\b|good\b|20))\b)")
_THIS = r"\b(?:this|the|these|both|all(?: of)?(?: the| our)?|our|any|every)\b"
_OF_IT = r"(?: (?:for|with|at|of|in|on) (?:[\w'’&-]+ ){0,5}?[\w'’&-]+)?"
# "This position has been filled", "The search for a baker has concluded", "All internship slots for this summer are taken".
_IT_IS_OVER = re.compile(rf"(?:{_THIS} (?:[\w'’-]+ ){{0,3}}?|^|\band )(?!applications? are (?:taken|complete|over|pulled|removed"
                         rf"|gone)\b){_OPENING}{_OF_IT}\s?{_IS}{_DONE}{_GOES_ON}", re.I)
# "Applications for House Manager closed Friday at 5": over with no "has been", where the day or the end comes next.
_IT_CLOSED = re.compile(rf"(?:{_THIS} (?:[\w'’-]+ ){{0,3}}?|^){_OPENING}{_OF_IT} (?:closed|ended|expired|concluded|finished|lapsed|wrapped up)"
                        r"(?=\W*$|[.,;!]| (?:last|yesterday|today|early|earlier|at (?:\d|noon|midnight|the end)|this (?:morning|week|month)|(?:on )?(?:mon"
                        r"|tues|wednes|thurs|fri|satur|sun)day|and (?:interviews|we|no)\b))", re.I)
# "Because of a hiring freeze, ...", "A hiring freeze is in effect".
_FREEZE = re.compile(r"\b(?:due to|because of|owing to|under|given) (?:(?:a|an|the|our|this|current|\w+wide) ){0,3}(?:\w+ )?(?:hiring|budget"
                     r"|spending) freeze\b|\b(?:hiring|recruitment) freeze (?:is|remains) (?:now |still )?in (?:effect|place)\b", re.I)
_NO_FREEZE = re.compile(r"\b(?:exempt|lifted|not (?:affected|subject)|despite|unaffected|is over|ended)\b", re.I)
_WE = (r"\b(?:we|management|the (?:company|city|county|district|department|board|committee|agency|owner|team|employer|school|college|university|office"
      r"|program))(?:['’](?:ve|re)| have| has| are| is| had)?")
# Regret and goodbyes are for those who came too late: "Thank you for your interest, but ...", "Please hold your applications for
# next time", "Come by for a croissant anyway". Said near the top of a posting, and of nothing else it can't offer.
_GOODBYE = re.compile(r"\bthank(?:s| you)\b[^.!?]{0,40}\b(?:interest|applying|looking|applications?)\b[^.!?]{0,20}?\b(?:but|however|although)\b|\b(?:hold"
                      r"|save|keep) (?:on to )?(?:your|any|all) (?:\w+ )?(?:applications?|r[eé]sum[eé]s?|cvs?|questions)\b"
                      r"|\b(?:next time|better luck|(?:check|try|look) (?:back|again)|stay (?:tuned|in touch)|keep an eye (?:out|on (?:this|our|the) (?:page"
                      r"|site|website|careers))|watch this (?:space|page)|future (?:openings|opportunities|vacancies|postings))\b"
                      r"|\bwe(?:['’]re| are) (?:very |so |truly )?sorry\b|\bsorry (?:to|for|if|you|about|that)\b|\b(?:missed (?:it|this one|out)|too late"
                      r"|went (?:so |very )?fast|got snapped up|snapped up)\b"
                      r"|\b(?:we['’]re|we are|i['’]m) (?:now )?(?:all set|good|full|covered|sorted|staffed|fully staffed|at full strength)\b(?=\W*$|[.,;!]"
                      r"| (?:for|on|with|now|until|this|thanks))"
                      r"|\b(?:(?:have|got|with) (?:now )?(?:a |our )?full (?:crew|team|house|roster|staff)(?= now\b|\W*$|[.,;!]| for)|(?:our"
                      r"|the) (?:[\w-]+ ){0,3}(?:crew|team|roster|staff|cast|class|cohort|squad) is (?:now |all )?(?:complete|full|set|in place|hired))\b",
                      re.I)
_NO_GOODBYE = re.compile(r"\b(?:sponsor\w*|visas?|relocat\w*|remote|agenc(?:y|ies)|recruiters|calls|customers?|clients?|guests?|patients?|if|when"
                         r"|not? (?:yet )?(?:all set|full\w*)|almost|nearly|can['’]t|cannot|don['’]t|part[- ]time|dogs|pets|smok\w+|talent (?:pool|network"
                         r"|community)|need|want|looking for|seeking|help us|resume on file|this (?:one |ad |job )?is (?:for|just))\b", re.I)
# "We hired two folks", "Dr. Ortiz begins in the post on February 1", "The College invited applications in the fall": in the past.
_IN_THE_PAST = re.compile(rf"{_WE} {_SOFTLY}{{0,2}}(?:hired|chosen|chose|picked|appointed|selected|promoted) (?:(?!\d|our\b)\w+ ){{0,2}}(?:folks|people"
                          rf"|cooks|persons?|candidates?|applicants?|finalists?|(?:from|out of) (?:the|our|this))\b"
                          r"|\b(?:invited|sought|solicited|accepted|received|took) (?:applications|applicants|candidates|r[eé]sum[eé]s) (?:for|from|until"
                          r"|through|in|between)\b"
                          r"|\b(?:begins?|starts?|started|began|takes up|takes over|took over|steps into|stepped into|has taken|accepted) (?:in |as "
                          r"|up )?(?:the|this) (?:new )?(?:post|role|position|job)\b"
                          r"|\b(?:joins?|joining|joined) (?:us|our \w+|the \w+) (?:in|as|to fill) (?:this|the) (?:role|post|position|job)\b"
                          r"|\b(?:posting|vacancy|position|job|opening|recruitment|competition) (?:was|ran) (?:open|live|advertised|posted"
                          r"|available) (?:from|until|through|between|for)\b", re.I)
_YOU = re.compile(r"\b(?:you|your|you['’]ll|last year|need|more|another|again|re-?advertis\w*|who|this year)\b", re.I)
_NOT_YET = re.compile(r"\b(?:before|until|till|once|when|if|unless|as soon as)\b", re.I)
# Somebody has it: "Another candidate has been chosen", "An offer has been accepted", "Someone's been hired", "The role has gone to ...".
_TAKEN = re.compile(rf"\b(?:candidates?|applicants?|person|someone|somebody|finalists?|hires?|selections?|offers?|appointments?"
                    rf"|we)(?: for (?:[\w-]+ ){{0,3}}?[\w-]+)?\s?(?:has|have|['’]s|['’]ve) {_SOFTLY}{{0,2}}(?:been )?{_SOFTLY}?"
                    r"(?:hired|appointed|chosen|selected|picked|accepted (?:the|our|an) offer|accepted|made|signed|named)\b(?=\W*$|[.,;!]| (?:for|to|and|on"
                    r"|from|as) )", re.I)
# "WITHDRAWN", "Position filled", "Morning baker: filled", "This one's gone": the whole of what's said.
_BARE = (r"(?:(?:this|the|all|both|our) )?(?:(?:{names})(?: |(?=['’]s ))){{0,3}}?(?:(?:it|this|one)?\s?(?:is |has "
         r"|['’]s ))?{softly}{{0,2}}(?:been )?(?P<done>{done})"
         r"(?: (?:for now|now|already|until further notice|at this time|due to .{{1,60}}|because of .{{1,60}}))?")
_THOSE_WHO_APPLY = (r"(?:(?:any |new |more |further |additional |other |online |the |all |late |your )*(?:applications?|applicants|candidates|r[eé]sum[eé]s"
                    r"|cvs|submissions"
                    r"|bids|people|interviews?)\b(?!\s+(?:by|from|via|in person|on paper|over the phone|without|that|who|which|with|unless|sent"
                    r"|received (?:by|after|via)|through|on)\b))")
_FOR_THIS = (r"(?: (?:for|to|on|in) (?:this|the|our|these|either|any)\b| (?:this|the|our|these) (?:\w+ )?{opening}\b| at (?:this|the present) time| right now"
            r"| any ?more| until further notice|(?=\W*$|[.,;!]| and ))".replace("{opening}", _OPENING))
# Whoever hires, saying it's done: "We're not taking any more applicants", "We have suspended hiring", "No more applications, please".
_WE_ARE_DONE = re.compile(
    rf"(?:{_WE} |^|\b(?:and|is|are|been) ){_SOFTLY}{{0,2}}(?:no longer|not|done|finished|stopped|through|quit) {_SOFTLY}?(?:"
    rf"(?:accept|tak|review|consider|interview|collect|look|read|seek|receiv)ing (?:at |for )?{_THOSE_WHO_APPLY}|(?:hiring|recruiting|interviewing"
    rf"|looking){_FOR_THIS})"
    rf"|^(?:no|not any) (?:more|further|new) {_THOSE_WHO_APPLY}"
    rf"|{_WE} {_SOFTLY}{{0,2}}(?:received |got |had |reached )?(?:enough|all the|our (?:limit|maximum)(?: of| number of)?|the (?:limit|maximum)(?: of"
    rf"| number of)?) {_THOSE_WHO_APPLY}"
    rf"|{_WE} {_SOFTLY}{{0,2}}(?:got (?:our|a) full (?:crew|team|roster|staff)|(?:decided|chosen|voted|elected) not to (?:proceed|fill|move forward|go ahead"
    rf"|hire|recruit))"
    rf"|(?:{_WE}|\band have|\band) {_SOFTLY}{{0,2}}(?:filled|closed|cancell?ed|suspend(?:ed|ing)|paus(?:ed|ing)|withdrawn|stopped|frozen|freezing|halt(?:ed"
    rf"|ing)|ended|completed|concluded|pulled|finished|appointed)"
    rf"(?: (?:to|for))?(?: (?:this|the|these|both|all|our))?(?: \w+)? {_OPENING}\b(?!\s+(?:by|with|through|via|in|on|from)\b)"
    rf"|{_WE} {_SOFTLY}{{0,2}}(?:filled|cancell?ed|withdrawn) (?:this|it)(?: one)?(?=\W*$|[.,;!])", re.I)
_FOUND_ONE = re.compile(rf"(?:{_WE}|^) {{0,1}}{_SOFTLY}{{0,2}}(?:hired|found|chosen|chose|selected|picked|got|appointed) (?:(?P<one>someone|one(?=\W*$"
                        rf"|[.,;!])|somebody|the (?:right )?(?:person|candidate))|(?:a|an|our|the) (?P<name>[^.!?\n]{{1,40}}))",
                        re.I)
_WELCOMED = re.compile(r"\b(?:welcom\w+|congratulat\w+|introduc\w+|joined us|joins us|start(?:s|ed) as)\b.{0,40}?\b(?:as )?(?P<one>)(?:our|the) (?:new"
                       r"|next) (?P<name>[^.!?\n]{1,40})", re.I)
_STOP_THERE = re.compile(r"\b(?:please )?(?:ignore|disregard) (?:this|the) (?:\w+ )?(?:post(?:ing)?|ad|listing|req|job)\b|\bplease (?:ignore"
                         r"|disregard)(?=\W*$| until| for now)|\b(?:please )?do not (?:apply|(?:submit|send)(?: in)? (?:an?|any|your|further"
                         r"|new) (?:applications?|r[eé]sum[eé]s?))\W*$", re.I)
_WONT_BE = re.compile(rf"{_THIS} (?:[\w-]+ ){{0,3}}?{_OPENING} (?:will not|won['’]t|is not going to|isn['’]t going to) be (?:filled|proceeding"
                      rf"|moving forward|recruited|funded)\b"
                      rf"|\b(?:will not|won['’]t|are not|aren['’]t|not) (?:now )?(?:be )?(?:going|moving|proceed\w*|go|move|press\w*|carry\w*"
                      rf"|continu\w*) ?(?:ahead|forward|on)? (?:with|on) (?:this|the|either|any) (?:\w+ )?(?:hires?|{_OPENING})\b"
                      rf"|\b(?:leave|leaving|keep|keeping|hold|holding) (?:this|the) (?:[\w-]+ ){{0,2}}?{_OPENING} (?:vacant|unfilled|empty)\b", re.I)
# Thanks to those who applied, in the past, are said when it's over. "We thank all who apply" is said to everyone.
_THANKED = re.compile(r"\bthank(?:s|ing)?\b.{0,40}?\b(?:all|everyone|everybody|those|each of you|the many|\w+ of you) (?:\w+ )?(?:who"
                      r"|that) (?:\w+ )?(?:applied|auditioned|interviewed|wrote|called|came|responded|inquired|replied)\b", re.I)
_SHORTLISTED = re.compile(r"\b(?:finalists?|(?:the |a )?short-?list(?:ed (?:candidates|applicants))?|interviewees) (?:has|have|is|are) (?:now |already "
                          r"|all )?(?:been )?(?:invited|chosen|notified|contacted|selected|complete|drawn up|set|full)\b", re.I)
# What makes that something else: a thing that may come or is to be seen to, only some of the openings or the ways in, or hiring that goes on.
_MAY_BE = re.compile(
    r"\b(?:until|till|once|when(?:ever)?|if|unless|after(?! (?:a|an|much|careful|long)\b)|before|may|might|could|can|would|should|must|so(?: that)?"
    r"|such that|ensur\w*|make sure|making sure|check\w*"
    r"|see that|confirm\w*|verif\w*|track\w*|report\w*|monitor\w*|one of|some|several|many|most|how|whether|or|never|previous\w*|as soon as"
    r"|(?<!due )(?<!owing )(?<!voted )(?<!decided )(?<!agreed )(?<!delighted )(?<!pleased )(?<!happy )(?<!glad )(?<!appointed )to)\b(?!\s+date\b)"
    r"|\bas (?=(?:positions|openings|spots|seats))|\?", re.I)
_NOT_ALL = re.compile(r"\b(?:but|though|although|however|while|except)\b.{0,80}?\b(?:still|hiring|open|accept\w*|taking|others?|remain\w*)\b"
                      r"|\b(?:last|previous|prior|past) (?:year|season|summer|fall|spring|winter|month)\b|\bre-?open(?:s|ed|ing)?\b(?! (?:in|later|next))"
                      r"|\b(?:agenc(?:y|ies)|third[- ]part\w+|recruiters|vendors|walk-?ins?|by (?:e-?mail|mail|fax|phone))\b"
                      r"|\b(?:others?|remaining|rest)\b.{0,40}?\b(?:are|is|remains?|stays?)\b.{0,20}?\b(?:open|available|unfilled|hiring)\b|\b(?:other"
                      r"|remaining) (?:positions|roles|openings|jobs) (?:are|remain)\b", re.I)

# Set aside before a sentence is read: marks, the day, the time, a number of its own, and the heading it stands under.
_MARKS = re.compile(r"[*#_~|>=•]+|[✅❌🚫⚠️📢🎉❗‼]+")
_MONTH = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_DAY = re.compile(rf"(?:\b(?:on|as of|effective|since|at|this) )?(?:\b(?:mon|tues|wednes|thurs|fri|satur|sun)day,? )?(?:\b(?:on|the) )?"
                  rf"\b(?:{_MONTH}\.? \d{{1,2}}(?:st|nd|rd|th)?(?:,? \d{{4}})?|\d{{1,2}}(?:st|nd|rd|th)?[ -]{_MONTH}\.?(?:[ ,-]+\d{{4}})?"
                  rf"|\d{{1,4}}[/.-]\d{{1,2}}(?:[/.-]\d{{2,4}})?)\b,?"
                  rf"|(?:\bat )?\b(?:\d{{1,2}}(?::\d\d)? ?[ap]\.?m\b\.?|noon|midnight)", re.I)
_NUMBER = re.compile(r"(?<!\blocal)(?<!\blocal )(?<!\blodge)(?<!\blodge )\b(?:job|req(?:uisition)?|posting|vacancy|position|announcement"
                     r"|ref(?:erence)?)?\s?(?:no\.?|number|id|#)?\s?#?(?:[A-Z]{1,4}-?)?\d[\d-]{2,}\b(?! (?:people|folks|new|employees|staff|workers|hires"
                     r"|others))[,:]?", re.I)
_HEADING = re.compile(r"^\W*(?:(?:latest |important |job |hiring |hiring freeze |current )?(?:updated?|edit(?:ed)?|notes?|notice|news|status|important"
                      r"|attention|announcement|alert|ps|p\.s\.)\s*(?:[:–—-]+|\W*$)"
                      r"|(?:please note|update|sorry(?: folks| everyone| all)?|unfortunately|thanks(?:,)? (?:everyone|everybody|all)|we regret (?:to (?:say"
                      r"|announce|inform you) )?that"
                      r"|we(?:['’]re| are) sorry,?(?: but)?)\b[\s,:!–—-]*)", re.I)
_THANKS = re.compile(r"[\s,.!:;–—-]*\b(?:many )?(?:thanks|thank you|thx|sorry|cheers)\b.*$", re.I | re.S)
_ASIDE = re.compile(r"^\W*(?:update|edit|notice|status|sorry|important|unfortunately|thanks|due to|because of)\b", re.I)
_WORD = re.compile(r"[^\W\d_]{2,}")
_LONGEST = 600

# Only for those who work there. Who they are, by a word that makes them the employer's own.
_OWN = (r"(?:current|existing|present|active|permanent|regular|classified|internal|registered|enrolled|laid[- ]off|bargaining[- ]unit|agency|department\w*"
        r"|state|city|county"
        r"|district|company|union|unit|tenured|full-time|part-time|merit|hourly|in-house|in-service|inter-?agency|intra-?agency|status)")
_WORKERS = (r"(?:employees?|staff|members?|bidders?|associates?|applicants?|candidates?|workers?|personnel|students?|faculty|officers?|firefighters?"
           r"|teachers?|team members?|partners?{title})")
_UNION = (r"(?:bargaining[- ]unit|union members?|members? of (?:the )?(?:[\w-]+ ){0,3}?(?:unit|union|local|guild|brotherhood)"
          r"|(?:members? of )?(?:the )?(?:ibew|afscme|seiu|uaw|ufcw|teamsters?|atu|csea|ilwu|cwa|iatse|usw|aft|nea|local(?= (?:no\.? ?|#)?\d))"
          r"\b(?: (?:local|chapter|lodge|no\.?))*(?: \d+)?(?: members?)?)")
_INSIDERS = (rf"(?:(?:{_OWN} )+(?:(?!only\b)[\w.'’&-]+ ){{0,5}}?{_WORKERS}|(?:employees|staff|associates)(?: (?:of|in|at|from|with|currently|working|who"
             rf"|on)\b)?|(?:those|persons|people|anyone) (?:already |currently |presently )+(?:employed|working|on staff)"
             rf"|(?:those|persons|people|anyone) who (?:\w+ )?work (?:here|for us)|(?:[\w-]+ )?on the (?:[\w-]+ ){{0,2}}(?:lay-?off|re-?call|eligib\w+"
             rf"|seniority|transfer|re-?hire) list|(?:\w+ )?list(?: [\d-]+)? holders|{_UNION}|internal(?:ly)?|members of (?:the )?(?-i:[A-Z])[\w.'’&-]+"
             rf"|(?-i:[A-Z])[\w.'’&-]+ (?:(?-i:[A-Z])[\w.'’&-]+ ){{0,3}}(?:(?:team|crew|staff) members|employees|staff|associates|members))")
# What keeps it to them.
_KEPT = (r"\b(?:only|solely|exclusively|limited|restricted|reserved|confined)(?: (?:open|consider|accept|take))?(?: (?:to|for|from|by))?(?: (?:the|our"
         r"|those who are|persons who are|people who are|its))? "
         r"(?:{who})|\b(?:{who})(?: [\w'’&-]+){{0,4}}? (?:only|exclusively)\b"
         # "Open to members of Local 88", "This posting is for employees on the recall list", "Applicants must be current employees".
         r"|\b(?:(?:open|limited|available|offered|posted)(?: (?!and\b|or\b|then\b|now\b)[\w-]+){{0,4}}? (?:to|for)|(?:posting|position|vacancy|opening|job"
         r"|bid|announcement|opportunity|recruitment) (?:is |are )?(?:for|to))(?: (?:the|our|all))? (?:{own})"
         r"|\bmust (?:already |currently )*(?:be (?:an? |the )?(?:{own})|(?:already |currently )+(?:work|be employed)\b|(?:work|be employed) (?:here|by us"
         r"|for us)\b)")
# Those a job is kept to when it says no "only": the plainest of them.
_PLAINLY_OWN = (rf"(?:(?:current|existing|permanent|classified|internal|laid[- ]off|bargaining[- ]unit) (?:(?!only\b)[\w.'’&-]+ ){{0,4}}?(?:employees?|staff"
                rf"|associates?|personnel|firefighters?|faculty)|{_UNION}|(?:employees|staff) (?:of|on|in|with)\b|existing staff)")
_TO_APPLY = re.compile(r"\b(?:appl(?:y|ies|ications?|icants?|ying)|bids?|bidders?|bidding|positions?|postings?|posted|vacanc(?:y|ies)|openings?|open to"
                       r"|jobs?|roles?|recruitments?|exam(?:ination)?|competition|consider(?:ed)?"
                       r"|candidates?|transfer (?:requests?|opportunit(?:y|ies))|opportunit(?:y|ies)|dispatch|announcement|eligible|holders)\b", re.I)
_KEPT_FROM = re.compile(r"\bnot (?:be )?limited to\b|\b(?:health|dental|benefits?|discounts?|tuition|bonus(?:es)?|insurance|pto|leave|401|parking|gym"
                        r"|equipment|drivers? are|areas?|customers?|patients?|door|badge|access|pay|earn|rooms?|pool)\b"
                        r"|\b(?:and|or|as well as|then) (?:to )?(?:the )?(?:general )?(?:public|outside|external|others?|everyone|anyone|all)\b"
                        r"|\bpreference\b|\bpriority\b|\b(?:serious|local|qualified) (?:applicants|candidates)\b"
                        r"|\bif (?:you|a|an|any)\b|(?<!who )(?<!whose positions )(?<!whose jobs )(?<!whose roles )(?<!whose job )\b(?:was|were)\b|\b(?:the"
                        r"|state|a) bar\b|\bonly work\b", re.I)
_INTERNAL = re.compile(r"^\W*(?:(?:this is an?|for) )?(?:internal|in-house|in-plant|promotional|transfer|bargaining unit|union|staff|employees?|plant|shop"
                       r"|department)(?: (?:job|only|transfer|members?))? (?:postings?|bids?|applicants?|candidates?|opportunit(?:y|ies)|vacanc(?:y|ies)"
                       r"|transfers?|recruitment|only|exam(?:ination)?|announcement|notice|competition)\b(?: only)?(?P<rest>\s*[^\w\s].*|)$", re.I | re.S)
# "Internal applicants: please apply by January 5" speaks to them, and keeps nothing to them.
_TO_THEM = re.compile(r"^\W*(?:[\w-]+ ){1,2}(?:applicants?|candidates?|employees?|members?)(?!\W* only\b)\s*(?:[:(,–—-]|$)", re.I)
_WHO_MAY = re.compile(r"^\W*(?:eligibility(?: to apply)?|who (?:may|can) apply|open to|area of consideration|eligible (?:applicants|candidates|bidders)"
                      r"|applicant pool|posting type|(?:recruitment |posting )?scope|bidding|recruitment type|job type|type of posting"
                      r"|audience)\s*[:–—-]\s*(?P<who>.+)$",
                      re.I | re.S)
_ANYBODY = re.compile(r"\b(?:public|anyone|everyone|all (?:qualified|interested|sources|applicants|candidates|persons|u\.?s\.?)|external|outside"
                      r"|open (?:competitive|to all))\b", re.I)
_THOSE = r"(?:applicants?|candidates?|applications?|bids?|bidders?|people|persons|anyone)"
_OUTSIDERS = (rf"(?:(?:outside|external|community|non-?\w+|public|off-campus) (?:{_THOSE}|members?)|{_THOSE} (?:received "
              rf"|sent )?from (?:the )?(?:(?:general )?public|non-?\w+|outside(?! (?:of )?(?:the|our|a|this) (?!(?:bargaining |company |agency|department"
              rf"|district|unit|union|organi[sz]ation|college|university))))"
              r"|the (?:general )?public|non-(?:staff|employees|members)|other (?:agencies|departments|employers|districts))")
_KEPT_OUT = re.compile(rf"\b{_OUTSIDERS}\b[^.;\n]{{0,60}}?(?:\b(?:not(?! required)|cannot|only if|(?:be |are )?returned|ineligible|only after|no longer)\b"
                       rf"|n['’]t\b)|(?:n['’]t|\bnot|\bcannot)\b[^.;\n]{{0,20}}?"
                       rf"\b(?:accept\w*|consider\w*|tak(?:e|ing)|open|eligible|apply|recruit\w*)\b[^.;\n]{{0,40}}?\b{_OUTSIDERS}\b"
                       rf"|^no\b[^.;\n]{{0,50}}?\b(?:applications?|applicants?|candidates?|bids?)\b[^.;\n]{{0,20}}?\bfrom (?:the )?outside\b", re.I)
_NO_EXAM = re.compile(r"\b(?:promotional|departmental promotion\w*|internal)\s+(?:\w+ )?(?:process|exam(?:ination)?|opportunity|posting|competition"
                      r"|recruitment|vacancy|bid)\b|\bnot an? open competitive\b", re.I)

def _read(said: str) -> str:
    """A sentence with the marks, the day and the numbers in it set aside."""
    for pattern in (_MARKS, _DAY, _NUMBER):
        said = pattern.sub(" ", said)
    return re.sub(r"\s+", " ", re.sub(r"\(\s*\)", " ", said)).strip(" ,-–—:")


def _bare(said: str) -> str:
    """What's left of it without the headings before it and the thanks after it."""
    for _ in range(3):
        shorter = _HEADING.sub("", said, count=1)
        if shorter == said:
            break
        said = shorter.strip() or said
    return _THANKS.sub("", said).strip(" .!,;:()[]–—-") or said


def _names(title: str) -> set[str]:
    """The words of a job's title, which a notice may use for the opening."""
    return {word.lower() for word in _WORD.findall(title) if len(word) > 3} - {"with", "from", "this", "open", "full", "part", "time", "shift", "work",
    "home", "remote", "hiring", "needed"}


def _over(said: str, title: str, notice: bool, read: str = "") -> bool:
    """Whether a sentence, read bare, says the opening is over. `notice` is whether it stands where one would."""
    if _NOT_ALL.search(said):
        return False
    if _THANKED.search(said):
        return True
    if notice and _FREEZE.search(said) and not _NO_FREEZE.search(said):
        return True
    if notice and any(
            (hit := pattern.search(read)) and not unless.search(said) and not _NOT_YET.search(read[:hit.start()]) for pattern, unless in ((_GOODBYE,
            _NO_GOODBYE), (_IN_THE_PAST, _YOU))):
        return True
    for pattern in (_IT_IS_OVER, _IT_CLOSED, _TAKEN, _WE_ARE_DONE, _WONT_BE, _STOP_THERE, _SHORTLISTED):
        for found in pattern.finditer(said):
            if not _MAY_BE.search(said[max(0, found.start() - 90):found.start()] + " " + _NO_TO.sub("", found.group(0))):
                return True
    names = _names(title)
    if found_one := _FOUND_ONE.search(said) or _WELCOMED.search(said):
        found_one_named = found_one["name"]
        named = found_one_named and names & {word.lower() for word in _WORD.findall(found_one_named)}
        if (named or found_one["one"]) and notice and not _MAY_BE.search(said[:found_one.start()]):
            return True
    if len(said) > 90:
        return False
    whole = _BARE.format(names="|".join([_OPENING, *map(re.escape, sorted(names))]), softly=_SOFTLY, done=_DONE + "|hired|awarded")
    bare = re.fullmatch(whole, said, re.I)
    return bare is not None and (notice or _PLAINLY_DONE.fullmatch(bare["done"]) is not None)


# In a pattern's own words these are part of saying no: "decided not to proceed", "gone to another candidate".
_NO_TO = re.compile(r"\b(?:not to|gone to|closed to|appointed to|do not|hold (?:your|any|all)|taken|took)\b", re.I)
_PLAINLY_DONE = re.compile(r"filled|withdrawn|cancell?ed|expired|on hold|no longer .*", re.I)


def _staff(said: str, title: str, notice: bool) -> bool:
    """Whether a sentence keeps the opening to those who work there, or to a union's members."""
    last = [word for word in _WORD.findall(title) if len(word) > 3][-1:]
    who = _INSIDERS.replace("{title}", "".join(rf"|{re.escape(word)}s?" for word in last))
    if named := _WHO_MAY.match(said):
        return re.search(who, named["who"], re.I) is not None and not _ANYBODY.search(named["who"])
    if notice and len(said) <= 120 and (own := _INTERNAL.match(said)) and not _ANYBODY.search(own["rest"]) and not _TO_THEM.match(said):
        return True
    if _KEPT_FROM.search(said):
        return False
    if notice and re.fullmatch(rf"(?:only |for )?(?:the |our )?(?:{who})(?: only)", said, re.I):
        return True
    if _TO_APPLY.search(said) and re.search(_KEPT.format(who=who, own=_PLAINLY_OWN), said, re.I):
        return True
    return bool(_KEPT_OUT.search(said) and _TO_APPLY.search(said) or _NO_EXAM.search(said) and notice)


def _sentences(text: str) -> Iterator[tuple[str, bool]]:
    """Each sentence, with whether it stands where a notice would: the first lines, the last, in capitals, on a line of its own, or
    after a heading such as "Update"."""
    lines = [line for line in text.split("\n") if line.strip()]
    reach = 0
    for number, line in enumerate(lines):
        edge = number < 4 or number == len(lines) - 1
        # An address or a figure's full stop ends no sentence.
        for said in re.split(r"(?<=[.!?;])(?<!\bNo\.)(?<!\bSt\.)(?<!\bMr\.)(?<!\bMs\.)[)\]*\"”]*\s+(?=[\W\d]*[A-ZÀ-Þ])", line):
            if not said.strip() or len(said) > _LONGEST:
                continue
            letters = [letter for letter in said if letter.isalpha()]
            shouts = len(letters) > 8 and sum(letter.isupper() for letter in letters) > 0.8 * len(letters)
            alone = said.strip() == line.strip() and len(line) < 80
            yield said.strip(), edge and reach < 500 or number == len(lines) - 1 or shouts or alone or _ASIDE.search(line) is not None
            reach += len(said)


# In a title or a line, a status set in brackets: "Req 2026-8841 (CANCELLED)", "Line Cook [filled]".
_IN_BRACKETS = re.compile(rf"[(\[]\s*(?:now |position |job )?(?:{_DONE})\s*[)\]]|^\W*(?:closed|filled|cancell?ed|withdrawn|on hold|expired)\b\s*[-–—:]\s*\w"
                          rf"|[-–—:]\s*(?:closed|filled|cancell?ed|withdrawn|on hold|expired)\W*$", re.I)
_TITLE_FOR_STAFF = re.compile(r"\binternal (?:applicants?|candidates?|only|posting|bid)\b|\b(?:staff|employees|members|bidders) only\b", re.I)
# What some such sentence can't do without, looked for first in small letters, since few sentences have any: letters it has, which
# are quick to look for, then the words.
_LETTERS = ("filled", "closed", "cancel", "withdrawn", "suspend", "frozen", "paused", "expired", "conclu", "ended", "finish", "complete", "taken", "gone",
    "rented", "pulled",
            "removed", "activated", "continued", "over", "on hold", "no longer", "not ", "n't ", "n’t ", "hired", "found", "chose", "selected", "picked",
            "got ", "an offer", "stopped",
            "done", "decided", "available", "paus", "suspending", "freezing", "halt", "in error", "by mistake", "twice", "enough", "no more", "no new",
            "no further", "appointed", "chosen", "must ", "accepted", "funded", "thank", "leave", "leaving", "vacant", "finalist", "shortlist",
            "short-list", "interviewees", "welcom", "congratul", "our new ", "in-plant", "layoff", "lay-off", "recall", "re-call", "posting is for",
            "work here", "only", "limited", "restricted", "reserved", "solely", "exclusively", "confined", "internal", "promotional", "eligib", "who may",
            "who can", "open ",
            "area of", "posted for", "posted to", "type", "audience", "applicant pool", "archived", "inactive", "obsolete", "stalled", "proceeding",
            "off the ", "lapsed", "wrapped up", "freeze", "awarded", "shut", "dead", "scrapped", "axed", "void", "given ", "spoken for", "claimed", " one",
            "joins ", "joining ", "joined ", "ignore", "disregard", "scope", "holders", "bid", "interest", "hold ", "save ", "next time", "luck", "back",
            "again", "tuned", "an eye", "in touch", "watch this", "future ", "sorry", "missed", "too late", "fast", "snapped", "all set", "full",
            "covered", "sorted", "folks", "people", "invited", "sought", "solicited", "received", "took ", "takes ", "the post", "the role", "this role",
            "steps ", "stepped ", "was open", "was live", "ran ", "was advertised", "going ", "moving ", "proceed", "in place", " set", "in-house",
            "transfer", "bargaining", "union", "public", "outside", "non-", "external")
_ANY = re.compile(r"filled|closed|cancel|withdrawn|suspend|frozen|freezing|halt|paus(?:ed|ing)|expired|concluded|ended\b|finished|complete\b|completed|taken"
                  r"|\bgone|rented|pulled|removed|activated|discontinued|\bover\b|on hold|no longer"
                  r"|(?:\bnot|n['’]t) (?:be |being |currently |now |to |going to be )*(?:accept|tak|review|consider|interview|hir|recruit|looking|collect"
                  r"|read|available|open|filled|funded|proceed|move|moving|submit|send|apply|eligible|go ahead)"
                  r"|hired|thank.{1,60}(?:who|that)|vacant|unfilled|finalist|short-?list|interviewees|(?:our|the) (?:new|next) |in-plant|lay-?off|re-?call"
                  r"|on pause|in error|by mistake|twice|\benough\b|\bno (?:more|new|further)\b|appointed|unfunded|defunded|accepted|\bmust (?:already "
                  r"|currently )*(?:be|work)\b|(?:is|are) for\b|who (?:\w+ )?work"
                  r"|\bfound|chose|selected|picked|\bgot\b|an offer|stopped|\bdone\b|decided|completed"
                  r"|\bonly\b|limited|restricted|reserved|solely|exclusively|confined|internal|promotional|eligib|who may|who can|open (?:[\w-]+ ){0,4}to"
                  r"|area of|open competitive|(?:posting|recruitment|job) type|type of posting|audience|applicant pool|archived|inactive|obsolete|stalled"
                  r"|not proceeding|off the (?:table|market)|lapsed|wrapped up|freeze|awarded|\bshut\b|\bdead\b|scrapped|axed|\bvoid\b|given (?:out|away)"
                  r"|spoken for|claimed|\bjoin(?:s|ing|ed) (?:us|our|the)|ignore|disregard|scope|holders|plant bid|shop bid|(?:interest|applying|looking"
                  r"|applications?)\b.{0,20}?\b(?:but|however|although)|\b(?:hold|save|keep) (?:on to |your|any|all|an eye)|next time|better luck|(?:check"
                  r"|try|look) (?:back|again)|stay (?:tuned|in touch)|watch this|future (?:open|oppo|vac|post)|sorry|\bmissed\b|too late|\bfast\b|snapped up"
                  r"|all set|\bfull|\bcovered|\bsorted|folks|people|invited|sought|solicited|received|\btook\b|(?:the|this) (?:new )?(?:post|role|position"
                  r"|job)\b|(?:was|ran) (?:open|live|adv|posted|avail)|(?:won['’]t|not) .{0,20}(?:going|moving|proceed|go|move|continu)|is (?:now "
                  r"|all )?(?:in place|set|full)|not available|posted (?:for|to)|in-house|transfer|bargaining|union|general public|the public|outside|non-"
                  r"|external")


def said_gone(text: str, title: str = "") -> Said | None:
    """The first sentence of a posting, or its title, that says it's over, or else that it's only for those who work there."""
    if _IN_BRACKETS.search(title):
        return Said(OVER, title)
    small = text.lower()
    letters = [each for each in _LETTERS if each in small]
    staff = Said(STAFF, title) if _TITLE_FOR_STAFF.search(title) else None
    for sentence, notice in _sentences(text) if letters else ():
        small = sentence.lower()
        if not any(each in small for each in letters) or not _ANY.search(small):
            continue
        read = _read(sentence)
        bare = _bare(read)
        if _over(bare, title, notice, read) or notice and len(sentence) < 80 and _IN_BRACKETS.search(read):
            return Said(OVER, sentence)
        if staff is None and _staff(bare, title, notice):
            staff = Said(STAFF, sentence)
    return staff
