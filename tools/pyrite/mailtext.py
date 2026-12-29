"""The text of an email: made safe to show, and read for what kind of answer it is.

Whoever sent a message wrote every word of it, so its text is handled as hostile. It's made plain text before anything
keeps it: HTML is reduced to the words a reader would see, with hidden text dropped, and invisible and control
characters go. What the dashboard shows goes further. Each link becomes the name of the site it points to, which can't
be clicked; the quoted history under a reply and the unsubscribe footer are cut; and it's held to a short excerpt.
The page draws it as text only, and it's never handed to Claude.

Kind is read by plain rules, not by a model: a rejection, a receipt that an application arrived, or a response from
someone. It's a guess to read beside the text, and it never changes a job by itself.
"""
import re
from collections.abc import Callable, Iterable
from urllib.parse import urlparse

from .sources import html_to_text, strip_invisible

# How much of a message's text is read for the rules, and how much of that is kept to show.
MAX_BODY = 4000
MAX_EXCERPT = 1500
# Shown text is cleared this long after it was read. The mailbox keeps the original.
KEEP_DAYS = 30

REJECTION, RECEIPT, RESPONSE = "rejection", "receipt", "response"
KINDS = (REJECTION, RECEIPT, RESPONSE)

LOOKS_LIKE_HTML = re.compile(r"<\s*(?:html|head|body|div|p|br|table|td|span|a|font|center|style)\b[^>]*>", re.I)
# Control characters other than a tab or a line break. A carriage return is made a line break first.
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
# Where a reply's quoted history begins: "On Tue, Sam wrote:", an Outlook header block, or a forwarded message.
QUOTED_HISTORY = re.compile(
    r"^(?:On\b[^\n]{0,200}(?:\n[^\n]{0,200})?\bwrote:[ \t]*$"
    r"|-{2,}[ \t]*(?:Original Message|Forwarded message)[ \t]*-{2,}|Begin forwarded message:"
    r"|From:[^\n]*\n(?:Sent|Date):)",
    re.I | re.M,
)
# The line over a forwarded message, which Gmail's preview runs on into who wrote it and what they said. That may be your own
# letter, so a preview is read up to there.
FORWARD_MARK = re.compile(r"-{2,20}[ \t]*Forwarded message[ \t]*-{2,20}|Begin forwarded message:", re.I)
# Where the history begins in a preview, which has it all on one line: a forward's mark, a reply's "On Nov 2, 2026, Sam wrote:",
# or the headers Outlook puts over either.
PREVIEW_HISTORY = re.compile(
    rf"{FORWARD_MARK.pattern}|-{{2,20}}[ \t]*Original Message[ \t]*-{{2,20}}|\bOn (?=[^\n]{{0,60}}?\d)[^\n]{{6,200}}?\bwrote:"
    r"|\bFrom:[^\n]{1,200}?\b(?:Sent|Date):[^\n]{1,200}?\b(?:To|Subject):", re.I)
# A forwarded message's own headers, after the line that says it's one where there is such a line. Outlook writes the same
# block over a reply's history, so without that line only the mail's subject tells the two apart.
FORWARDED = re.compile(
    r"(?P<says>-{2,}[ \t]*Forwarded message[ \t]*-{2,}|Begin forwarded message:)?\s{0,20}"
    r"(?P<headers>(?:[ \t*]{0,4}(?:From|Sent|Date|Subject|To|Cc|Reply-To):[^\n]{0,500}(?:\n[ \t]+[^\n]{0,500}){0,5}(?:\n|\Z)){2,8})", re.I)
# HTML that breaks each line twice, in its markup and its source, leaves an empty line between every two of those headers.
HEADER_GAP = re.compile(r"^([ \t*]{0,4}(?:From|Sent|Date|Subject|To|Cc|Reply-To):[^\n]*)\n\n(?=[ \t*]{0,4}(?:Sent|Date|Subject|To|Cc|Reply-To):)",
                        re.I | re.M)
FORWARDED_FROM = re.compile(r"^[ \t*]{0,4}From:(.*)$", re.I | re.M)
FORWARD_SUBJECT = re.compile(r"\s*(?:fwd?|fw)\s*:", re.I)
ADDRESS = re.compile(r"[\w.+'-]{1,64}@[\w.-]{1,253}")
# How deep a forward of a forward is read.
MAX_FORWARDS = 3
QUOTED_LINE = re.compile(r"^[ \t]*>.*$\n?", re.M)
# A web address written out, with the angle brackets plain-text mail puts round one. The address itself never reaches
# the page: only the site's name does.
LINK = re.compile(r"<?\b(?:https?://|www\.)[^\s<>\"'\])]*>?", re.I)
MAIL_LINK = re.compile(r"\bmailto:", re.I)
FOOTER_LINE = re.compile(
    r"^.*\b(?:unsubscribe|opt[- ]out|email preferences|manage (?:your )?(?:notifications?|subscriptions?|email|preferences)"
    r"|view (?:this (?:email|message) )?(?:in|on) (?:your |a )?(?:web )?browser)\b.*$\n?",
    re.I | re.M,
)

# A sentence that says what may happen later, as receipts do: "if you're selected for an interview, we'll be in
# touch". Rejection and response words in it don't count. "Let me know if Tuesday works" isn't one: it asks you something.
CONDITIONAL = re.compile(r"\b(?:(?<!let me know )(?<!let us know )if|unless|until|whether|should (?:you|your|we|there)"
                         r"|once (?:we|our|the)|in the event)\b", re.I)
# Where a clause ends before an "if": "we won't be moving forward, but if another role comes up" turns you down all the
# same, while "we can't move forward if you don't reply" doesn't.
CLAUSE_END = re.compile(r"[;,\u2013\u2014]|\b(?:and|but|so)\b", re.I)
# What receipts say of every applicant, which is nothing about yours: "we regret that we can't reply to each candidate",
# "only candidates selected for an interview will be contacted".
ABOUT_EVERYONE = re.compile(
    r"\b(?:reply|respond|write|get back|feedback|updates?)\b[^.\n]{0,15}\b(?:(?:each|every|all) (?:\w+ )?(?:candidate|applicant|application|person)s?"
    r"|everyone|individually)\b"
    r"|\b(?:candidates?|applicants?|those)\b[^.\n]{0,60}\bwill (?:only |then )?be (?:contacted|notified|informed|invited)\b",
    re.I,
)
# A promise to write later, which receipts make of everyone. "We'd like to talk about next steps" isn't one.
LATER_NEXT_STEPS = re.compile(
    r"(?:\bwill|'ll)\b[^.\n]{0,60}\b(?:in touch|contact|reach out|get back|follow up|update)\b[^.\n]{0,40}\bnext steps?\b", re.I)
SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")
# A line that plain-text mail broke at its margin, in the middle of a sentence.
WRAPPED = re.compile(r"(?<![.!?:\n])\n(?=[a-z])")

_NOT = r"(?:\w+n't|not|cannot|unable|never)"
_GO = (r"(?:mov(?:e|ed|ing)|proceed(?:ed|ing)?|go(?:ing|ne)?|went|advanc(?:e|ed|ing)|progress(?:ed|ing)?|continu(?:e|ed|ing)"
       r"|pursu(?:e|ed|ing))")
_TAKE = rf"(?:{_GO}|tak(?:e|en|ing)|consider(?:ed|ing)?)"
_PICK = r"(?:select(?:ed|ing)?|cho(?:ose|sen|osing)|hir(?:e|ed|ing)|appoint(?:ed|ing)?)"
_SOMEONE = r"(?:candidates?|applicants?|individuals?)"
_OTHER = rf"(?:someone else|(?:other|another|a different|(?:a )?(?:more|better) (?:\w+ )?(?:qualified|suited|suitable)) {_SOMEONE})"
_ROLE = r"(?:position|role|requisition|opening|vacancy|job)"
# The ways a rejection is said, by what it says happened. tools/tests/mail_wordings.py has the mails these are held to:
# add a wording there, with one on the other side that it mustn't catch, before changing one here.
REJECTION_TEXT = re.compile(
    r"\b(?:"
    # You aren't going forward: "won't be moving forward", "unable to proceed with your application".
    rf"{_NOT}(?: (?:to|be|been|able|going|in a position|currently))* {_TAKE}\b[^.\n]{{0,40}}?"
    r"\b(?:(?<!look )(?<!looking )forward|ahead(?! of)|further(?! (?:details?|information|questions?))|next (?:stage|round|step))"
    rf"|{_NOT}(?: (?:to|be|been|able|going))* {_TAKE}(?: with)? your (?:application|candidacy)"
    r"|will not be (?:moving|proceeding|advancing|offering|extending|filling|able to offer)"
    r"|(?:not able|unable|cannot|can't)(?: to)? offer you (?:an? |the |this )?(?:interview|position|role|job|place)"
    r"|(?:decided|chosen|elected|opted) (?:not to|to not|against)"
    # You weren't picked: "was not selected", "haven't been shortlisted".
    rf"|{_NOT} (?:been )?(?:selected|chosen|shortlisted|successful|made it (?:through|to))|(?:was|were|is|been) unsuccessful"
    r"|no longer (?:being )?(?:considered|under consideration|in consideration|moving forward)"
    # Someone else was: "with another candidate", "candidates whose experience more closely matches".
    rf"|(?:{_GO}|{_PICK})(?: (?:forward|ahead|on))?(?: (?:with|to))? {_OTHER}"
    rf"|(?:{_GO}|{_PICK})(?: (?:forward|ahead|on))?(?: (?:with|to))? (?:candidates|applicants) (?:whose|who|that)\b[^.\n]{{0,60}}?"
    r"\b(?:more|better|closer|stronger)"
    rf"|other (?:candidates|applicants) (?:whose|who)|{_OTHER} (?:has|have|was|were) (?:been )?(?:offered|{_PICK})"
    rf"|(?:offered|filled|given) (?:the|this|that|our) {_ROLE} (?:to|with) {_OTHER}"
    rf"|(?:made|extended|given) (?:an|the|our) (?:job )?offer(?: of employment)? to {_OTHER}"
    # The job is gone: "has been filled", "we have closed this requisition".
    rf"|{_ROLE} (?:has|have) (?:now |since |already )?been (?:filled|closed|cancell?ed)|(?:filled|closed|cancell?ed) (?:the|this|that|our) {_ROLE}"
    rf"|{_ROLE}\b[^.\n]{{0,60}}? (?:is|are) no longer (?:available|open)|no longer (?:hiring|recruiting) for"
    # It isn't a match: "a different direction", "isn't the right fit".
    rf"|(?:{_GO}|headed|heading) (?:in )?a different direction|{_NOT} (?:be )?(?:a|the) (?:right |good |strong |best |close )?(?:fit|match) for"
    r"|(?:qualifications|experience|background|skills|profile)\b[^.\n]{0,20}? (?:do|does|did)(?: not|n't) (?:\w+ )?(?:match|meet|align|fit)"
    r")\b",
    re.I,
)
# Bad news of some kind. Alone it's most likely a rejection; beside a response's words it may be a call that has to
# move, so then neither is claimed.
BAD_NEWS = re.compile(r"\b(?:unfortunately|regret (?:to|that)|sorry to (?:say|tell|inform|let))\b", re.I)
# Setting up a talk: how it's put, up to three words on its length or its sort, and what it's called. Not something else
# set up in the same words, such as a call center or a meeting of theirs (tools/tests/mail_wordings.py has both sides).
_SOME = r"(?:(?:a|an|some|another|our|your) )?(?:(?!(?:to|for|with|and|or|of|in|on|at|by|the|that|which|who)\b)[\w'-]{1,30} ){0,3}"
_CALL = (r"(?:time|call|chat|meeting|conversation|discussion|slot)\b(?! (?:cent(?:er|re)\b|for (?:papers|applications|entries|candidates)\b"
         r"|to (?:review|discuss|go over) (?:the |all |your |new )?(?:applications?|candidates?|resumes?)\b"
         r"|with (?:the |our )?(?:selected|shortlisted|successful|qualified)\b))")
_SET_UP = (rf"(?:set(?:ting)? up|arrang(?:e|ing)|organi[sz](?:e|ing)|book(?:ing)?|(?:hop|jump|get) on"
           rf"|(?:can|could|shall) we (?:have|do)|(?:like|love|want) to (?:have|do)) {_SOME}{_CALL}"
           r"|(?:set up|find|grab|book|spare) (?:(?:a few|a couple of|about|around|\d{1,3}|ten|fifteen|twenty|thirty|forty-five) ){1,2}"
           r"min(?:ute)?s?\b(?! to (?:complete|finish|fill|take|do|read)\b)")
# A talk that has to move or that they can't make, which is bad news and no rejection: "I have to move our call", "our call
# has to be moved", "Tuesday no longer works".
_THEIR_TALK = rf"(?:our|your|the|this|today's|tomorrow's) (?:(?!(?:to|for|with|and|or|of|on|at|by|the|that)\b)[\w'-]{{1,30}} ){{0,3}}{_CALL}"
_DAY_OR_TIME = r"(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day|tomorrow|today|(?:the|that|this|our) (?:[\w:]{1,10} )?(?:time|slot|day))"
MOVES_A_TALK = re.compile(
    rf"\b(?:reschedul\w+|(?:mov(?:e|ing)|push(?:ing)?|shift(?:ing)?|postpon(?:e|ing)|delay(?:ing)?|cancel(?:l?ing)?|chang(?:e|ing)"
    rf"|bump(?:ing)?) {_THEIR_TALK}"
    rf"|{_NOT}(?: be able to| able to)? (?:make|attend|join|do) (?:it to )?{_THEIR_TALK}"
    rf"|{_THEIR_TALK}\b[^.\n]{{0,40}}\b(?:be|been|is|was) (?:moved|pushed|shifted|postponed|delayed|cancell?ed|changed)"
    rf"|{_DAY_OR_TIME} (?:(?:no longer|doesn't|does not|won't|will not) works?))\b",
    re.I,
)
# They can't go on until you've done something, which is an asking and no rejection: "without your signed form", and not
# "without a degree".
NOT_WITHOUT_IT = (rf"\b{_NOT}(?: (?:to|be|been|able|going|currently))* (?:{_GO}|review|process|consider)\b[^.?!,;\n]{{0,60}}?"
                  r" (?:without (?:your|it|them|this|these|receiving|having|a (?:signed|completed|copy))"
                  r"|until (?:your|you(?! hear)|we (?:get|have|receive|have received) your))\b")
WAITS_FOR_YOU = re.compile(NOT_WITHOUT_IT, re.I)
# Bad news of a step on the way and not of the job: that, a link that ran out, or a file that wouldn't open.
OF_A_STEP = re.compile(
    rf"{NOT_WITHOUT_IT}|\b(?:link|code)\b[^.?!\n]{{0,40}} (?:has |have |had )?(?:expired|stopped working)\b"
    r"|\b(?:could not|couldn't|cannot|can't|unable to|not able to) (?:open|read|load|download) (?:your|the) (?:\w+ )?"
    r"(?:file|resume|letter|attachment|document|link|application|transcript|license)\b", re.I)
RESPONSE_TEXT = re.compile(
    r"\b(?:interview\w*|schedul\w+|availability|are you (?:free|available)|available (?:for|to) (?:a|an|chat|talk|speak|meet|connect)"
    r"|(?:phone|video|recruiter|initial|intro\w*|screening) (?:screen|call|chat|conversation|meeting)"
    rf"|(?:speak|talk|chat|meet|connect) with you|{_SET_UP}|calendly"
    r"|time to (?:chat|talk|connect|speak|meet)|(?:like|love|want) to (?:talk|speak|chat|meet|connect|invite you)"
    r"|do you have (?:a few|a|some|\d+) (?:minutes?|moment|time)"
    r"|offer (?:letter|of employment)|(?:pleased|happy|excited|delighted) to (?:offer|extend|invite)"
    r"|next (?:round|stage|steps?)|to offer you|(?:take-?home|technical|coding|skills?) (?:assessment|exercise|challenge|test)"
    r"|(?:move|moving|advance|advancing) (?:you|your (?:application|candidacy)) (?:forward|to)|a few questions for you)\b",
    re.I,
)
# Someone asking you to talk, or offering you the job, now. "Thank you for the interview" and "we'd be happy to give
# feedback" aren't that, since rejections say them.
_TALK = r"(?:schedule|set up|arrange|book|talk|speak|chat|meet|connect|call|interview you)"
ASKS_YOU = re.compile(
    rf"\b(?:(?:like|love|want|pleased|happy|excited|delighted) to (?:{_TALK}|offer you (?:the|this|a|an)"
    r"|invite you to (?:(?:a|an|the|your) )?(?:\w+ )?(?:interview|call|chat|meeting|conversation))"
    rf"|(?:can|could|may|shall|should) (?:we|you|I)\b[^.?\n]{{0,30}} {_TALK}|are you (?:\w+ )?(?:free|available|around|open)"
    r"|(?:what|which|when)\b[^.?\n]{0,30} (?:works?|suits?)\b"
    r"|(?:you'll|you will) (?:\w+ )?interview|(?:your|the) interview (?:is|will be)|schedule your interview"
    r"|congratulations|offer letter)\b",
    re.I,
)
CONGRATULATED = re.compile(r"\bcongratulations\b", re.I)
# Mail about the account you made to apply, which no company writes by hand and which can come at any time.
ACCOUNT_SUBJECT = re.compile(
    r"\b(?:reset (?:your )?password|password reset|verify your (?:email|account)|verification code|one[- ]time (?:pass)?code"
    r"|(?:sign[- ]in|security|access) code)\b",
    re.I,
)
# Automatic mail that every application sets off, which isn't anyone answering.
RECEIPT_SUBJECT = re.compile(
    r"\b(?:successfully (?:applied|submitted)|thanks? (?:you )?for applying|thanks? (?:you )?for (?:submitting )?your application"
    r"|application (?:was )?(?:received|submitted|complete|confirmation)|received your application|got your application)\b"
    rf"|{ACCOUNT_SUBJECT.pattern}",
    re.I,
)
# A pointer to a page on how an employer interviews everyone, which is nothing about an interview of yours: "to see how
# Contoso conducts interviews, take a look at this handbook page". A day, a number or "your" beside it may make it yours.
HOW_THEY_INTERVIEW = re.compile(r"\bhow (?:(?!your\b)[\w'&.-]{1,30} ){1,4}?(?:conducts?|runs?|holds?|approach(?:es)?|do|does) interviews\b", re.I)
SEE_A_PAGE = re.compile(
    r"\b(?:take a look at|see|read|visit|check out|refer to) (?:this|the|our) (?:[\w-]{1,20} ){0,2}"
    r"(?:page|handbook|guide|article|website)\b", re.I)
MAY_BE_YOURS = re.compile(r"\d|\byours?\b|\b(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day|today|tomorrow|tonight|week)\b", re.I)
_MATCHES = (r"if (?:your|you(?:'re| are)|there(?:'s| is)|it's|we (?:feel|think|believe|decide|find))\b[^.\n]{0,60}"
            r"\b(?:match(?:es)?|fit|selected|shortlisted)")
_PROMISE = r"(?:\bwill|'ll)\b[^.\n]{0,30}\b(?:in touch|contact|reach out|get back|let you know|hear)"
WE_PROMISE = re.compile(rf"\bwe\b[^.\n]{{0,10}}{_PROMISE}|\bwe'll\b[^.\n]{{0,30}}\b(?:in touch|contact|reach out|get back|let you know)\b", re.I)
# What only a receipt says. "Thank you for applying" isn't here, since most rejections open with it.
RECEIPT_TEXT = re.compile(
    r"\b(?:(?:received|got) your (?:application|resume|submission)|application (?:(?:has been|was|is) )?(?:successfully )?"
    r"(?:received|submitted|complete)|application is in|(?:will|we'll|to) (?:carefully |now )?review your"
    r" (?:application|resume|qualifications|background|experience|submission)|reviewing your application"
    r"|(?:is|are) (?:currently )?(?:being )?reviewed"
    r"|(?:is|are) under review|(?:track|check|view) (?:the status of )?your application|candidate (?:home|portal|profile|account)"
    r"|due to the (?:high |large )?volume"
    # "If your experience matches, we'll reach out": a promise about this application, not one about some other role.
    rf"|{_MATCHES}\b[^.\n]{{0,40}}{_PROMISE}|{_PROMISE}\b[^.\n]{{0,40}}\b{_MATCHES})\b",
    re.I,
)

# "We will respond only to those whose qualifications best match our openings", which is a receipt's under a receipt's subject.
ONLY_THE_BEST = re.compile(
    r"\b(?:will|'ll) (?:only )?(?:respond|reply|write|get back) (?:only )?to (?:only )?(?:those|candidates|applicants) whose"
    r" (?:qualifications|experience|skills|background)\b[^.\n]{0,20}\bmatch(?:es)?\b", re.I)

# Beside those words, what may be meant for you: a request, a phone number, a time limit, or "yours does" and "you don't".
MEANT_FOR_YOU = re.compile(
    r"\d{3}|\bwithin \w+ (?:hour|day|week)s?\b|\byours\b|\byou (?:do not|don['’]t|are not|aren['’]t|did not|didn['’]t|have not|haven['’]t)\b"
    r"|\b(?:send|ring|call|phone|text|email|write to|reply to) (?:me|us|back)\b"
    r"|\bplease (?:\w+ly )?(?:send|complete|fill|provide|submit|reply|respond|answer|confirm|pick|choose|book|schedule|upload|return|take)\b", re.I)

# What a receipt has when it isn't only one: something asked of you, or news that's yours alone (tools/tests/mail_wordings.py has
# both sides). When it isn't plain that it's said to everyone, the mail shows, since a receipt is never seen.
_LEADS_TO = r"(?:(?:\w+ly|also|just|now|then|first) |(?:don't|do not) forget to |(?:be|make) sure (?:to|you) |remember to )?"
_ITS_OBJECT = r"(?:the|this|that|your|a|an|it|us|me|with|to|by|yes|no|back|here|these|those|both|all)\b"
_DO = (r"(?:(?:complete|fill|finish|send|resend|upload|attach|provide|submit|resubmit|answer|confirm|pick|choose|select|book|schedule|return|take|sign"
       r"|add|update|give|bring)\b(?=:| [\w(\"'])"
       # Not a survey's or a mailing's own: "take a moment", "take note", "sign in", "add careers@contoso.com to your contacts", "send us any questions".
       r"(?! (?:a|one|your) (?:moment|minute|few|look)| (?:in|up|note)\b| (?:to )?(?:the |our )?(?:careers?|jobs?) ?(?:@|page|site)| [\w.+-]{1,64}@"
       r"| (?:your )?(?:subscription|e-?mail address)\b| (?:me |us )?(?:any |your |some |all )?(?:questions|inquiries|comments|feedback)\b)"
       # "Please share your portfolio", and not "Please share this job with a friend" or "Please share your thoughts".
       r"|share\b(?= )(?! (?:this|the|our) (?:job|role|opening|post|posting|link|page|news|e-?mail|message)\b| with\b"
       r"| (?:me |us )?(?:any |your |some |all )?(?:\w+ )?(?:questions|comments|feedback|thoughts|opinions?|experience|story)\b))")
# What finishes a step, as against "Click here to update your profile", which is left to you.
_FINISH = (r"(?:(?:complete|finish|submit|upload|sign|provide|return|fill (?:in|out)) (?=\w)"
           r"(?!(?:in|up|a profile)\b|(?:any |your |some )?(?:questions|comments|feedback)\b)"
           r"|(?:take|start|begin) (?:the|this|your|our|an?) (?:[\w-]{1,20} ){0,3}?(?:assessment|test|quiz|exercise|application)\b"
           r"|answer (?:the|these|this|a few|some|our) )")
_GO_THERE = (r"(?:(?:click|tap|press|use|follow|open|visit|go to|log ?in to|sign in to)(?: on)? (?:here|below|this|the|these|our|your)\b"
             r"|(?:click|log ?in|sign in)\b)")
_A_DAY = r"(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day|today|tomorrow|tonight)\b(?! (?:to|through|and) |\s?[-\u2013])"
_WRITE = r"(?:reply|respond|call|ring|text|phone|e-?mail|contact|write to)\b(?! directly to this| to this (?:automated|message to))"


def _asked(verbs: str) -> re.Pattern[str]:
    """One of these asked of you: "please upload it", "please click below to sign it", "To finish, send us a copy", "Reply YES"."""
    return re.compile(rf"\b(?:please|kindly) {_LEADS_TO}{verbs}|\b(?:please|kindly)(?! (?:do not|don't)\b)[^.?!\n]{{1,60}}?(?<!no need) (?:to|and) {verbs}"
                      rf"|(?:^|[:;,] )(?:then |and |just |simply )?{verbs} {_ITS_OBJECT}", re.I)


ASKS_FOR_IT = re.compile(
    rf"{_asked(_DO).pattern}|(?<!no )(?<!further )\baction (?:is )?(?:required|needed)\b|\binvite you to (?:complete|take|finish|submit)\b"
    r"|(?<!nothing )(?<!more )(?<!else )(?<!all )(?<!that )(?<!what )(?<!if )(?<!when )(?<!should )"
    r"\byou(?:'ll| will)? (?:still |also |first )?(?:need|have) to\b|\byou must\b(?! be (?:at least |over )?\d| be (?:legally )?(?:authorized|eligible)\b)"
    # Sent somewhere to finish a step, given so long for it, or told it isn't done.
    rf"|(?:^|[:;,] )(?:then |and |just |simply )?{_GO_THERE}[^.?!\n]{{0,60}}? (?:to|and) {_FINISH}"
    rf"|(?:^|[:;,] )to {_FINISH}[^.?!\n]{{1,60}}?, (?:please |just |simply )?{_GO_THERE}"
    rf"|\byou(?:'ll| will)? (?:only |still )?have (?:until [\w ,]{{1,30}}?|(?:another |only )?[\w-]{{1,12}} (?:\w+ )?(?:hour|day|week)s?)"
    rf" to (?:{_FINISH}|reply\b|respond\b|accept\b)"
    r"|\byou (?:(?:still )?have not|(?:still )?haven't) (?:yet )?(?:completed|finished|taken|uploaded|signed|submitted|provided|answered|returned)"
    r" (?=\w)(?!(?:an?|this|any) (?:application|request)\b)"
    rf"|(?:\byou(?:'re| are)|(?<!selected )(?<!successful )(?<!shortlisted )(?<!final )\b(?:applicants|candidates)(?: are)?)"
    rf" (?:(?:also |now )?(?:required|asked) to|must) {_DO}"
    r"|(?<!if )(?<!when )\byour (?:application|candidacy) (?:is|was|has been) (?:\w+ ){0,2}on hold\b"
    rf"|{NOT_WITHOUT_IT}"
    r"|(?<!if )\bwe(?:'re| are)? (?:\w+ )?(?:need|require|missing|waiting (?:for|on))\b (?!to\b(?! (?:see|have|know|ask|speak|hear|confirm|verify|check))"
    r"|(?:some|any(?:thing)?|more|time|a (?:few|little|bit))\b)"
    r"|\bwe (?:have not|haven't|did not|didn't) (?:yet )?(?:receive|received|get|got|have|had) (?:your|the|a|any)\b"
    r"|\b(?:tried|trying|attempted) (?:to (?:call|ring|phone|reach|contact)|calling|ringing|phoning|reaching|contacting) you\b", re.I)
ASKS_TO_HEAR = re.compile(
    rf"{_asked(_WRITE).pattern}|\b(?:please|kindly) (?:let|tell) (?:me|us)\b"
    r"|(?:^|[:;,-] |\b(?:and|so|but|then|just) )let (?:me|us) know (?:if|whether|when|which|where|what|how|your|by)\b"
    r"(?! you (?:need (?:any|more|further)|have (?:any|more|further|trouble|problems|issues)|think\b|thought\b)"
    r"| (?:there|any|something|thoughts|feedback|opinion)| (?:we|it|your experience) )", re.I)
# A question to you, as a sentence of its own or after a few words that lead to it.
QUESTION_TO_YOU = re.compile(
    r"(?:^|[:;,-] |\b(?:and|so|but|also) )(?:(?:can|could|would|will|do|did|are|were|have) you\b[^?\n]{1,200}"
    r"|(?:is|are|was|were|has|have|does|do|did) your\b[^?\n]{1,120}"
    r"|(?:what|when|where|which|how (?:many|much|soon|long|far))\b[^?\n]{0,80}\byou(?:r|'re)?\b[^?\n]{0,80})\?", re.I)
# Said of yours as it stands, and not of what may be: a file that wouldn't open, a part that's missing, a place on the short list.
NEWS_OF_YOURS = re.compile(
    r"\byour?\b[^.?!\n]{0,60}\b(?:incomplete|unfinished|missing|not (?:yet )?(?:complete|finished)|blank"
    r"|(?:did not|didn't) (?:attach|upload|open|come through|go through|arrive)"
    r"|(?:could not|couldn't|cannot|can't) be (?:opened|read|processed|loaded|viewed))\b"
    r"|\b(?:could not|couldn't|cannot|can't|unable to|not able to) (?:open|read|load|view|find|access) (?:your|the)\b"
    r"|\byou(?:'re| are|'ve been| have been| were) (?:\w+ )?(?:shortlisted|selected|chosen)\b"
    # A call that's coming on a day, or one you missed. "We'll call you within two weeks" is said to everyone.
    rf"|(?:\bwill|'ll|\bis going to) (?:call|ring|phone|text) you (?:back )?(?:(?:on|this|at [\d:]{{1,5}}(?: ?[ap]m)?(?: on)?) )?{_A_DAY}"
    r"|\bleft you (?:a |an )?(?:voice ?mail|(?:voice |phone )?message)\b", re.I)
# What receipts say to everyone in the same words. First what's left to you, then what hangs on something that hasn't happened,
# then where to write with a question, and what they ask and answer themselves.
LEFT_TO_YOU = re.compile(r"(?:\b(?:a|an|the|our|this|these|your) )?(?:[\w-]{1,30} )?(?<!not )\b(?:optional|voluntary)\b(?: [\w-]+){0,4}", re.I)
_YOUR_CHOICE = r"(?:withdraw|update|change|edit|check|view|track|see|unsubscribe|opt|learn|know|hear|receive|apply|add|submit|upload|attach)"
IF_IT_COMES_TO_THAT = re.compile(
    rf"\bif (?:you (?:no longer|have already|(?:did not|didn't) (?:apply|submit|request|make|expect)|(?:wish|want|need|would like) to {_YOUR_CHOICE}"
    r"|(?:ever )?(?:get|receive) (?:such|(?:an? |any )?suspicious)\b)"
    rf"|you'd like to {_YOUR_CHOICE}|(?:you(?:'re| are|'ve been| have been) )?(?:selected|shortlisted|chosen|successful|invited|hired)|someone|anyone"
    r"|(?:any(?:thing)?|your|any of your)\b[^.?!\n]{0,40}\bchanges?)\b"
    r"|\b(?:once|when) (?:you(?:'re| are) )?(?:hired|selected|shortlisted)\b|\bapply [^.?!\n]{0,40}\b(?:separately|(?:to|for) each)\b"
    r"|\b(?:separate|another|new) applications?\b|\bother (?:roles?|positions?|jobs?|openings?|opportunities)\b|\bjob alerts?\b"
    r"|\btalent (?:community|network|pool)\b|\bto (?:check|track|view|follow) (?:the status|your application|its (?:status|progress)|it\b)", re.I)
WITH_A_QUESTION = re.compile(
    r"\b(?:questions?|concerns|help|assistance|support|accommodations?|inquiries|stop|reach us|opt[- ]out|details change|(?:more|further) information"
    r"|experience (?:applying|(?:of|with) (?:applying|our|this|the (?:application|process|site)))|how (?:we did|you (?:heard|found)))\b", re.I)
THEIR_OWN_QUESTION = re.compile(
    r"\b(?:did you know|have (?:any |more |other |further )?questions|you (?:expect|hear)|happens?|like to (?:receive|hear|know|learn|see)"
    r"|(?:need|want) (?:any |more |some )?help|friends?|follow(?:ing)? us|up[- ]to[- ]date|changed)\b", re.I)
A_SURVEY = re.compile(r"\b(?:survey|poll|tax credit|self-identif\w+)\b", re.I)
MUST_BE_DONE = re.compile(
    r"\b(?:to (?:continue|proceed|go on|move forward|be considered)|required|must|mandatory|by (?:the end|tomorrow|\w+day)|before|within)\b", re.I)
# "Questions? Call us at 608 555 0142" is one thing said, in two sentences, and so is "Are you a veteran? Learn about our program".
ASKED_AND_ANSWERED = re.compile(
    r"\b(questions?|help|assistance|support|trouble)\?\s{1,4}(?=\w)"
    r"|\b((?:are you an?|is your) [\w '-]{1,40})\?\s{1,4}(?=(?:learn|read|find out|discover|explore|see|visit)\b)", re.I)

# What a mail can say around its thanks and still say nothing: a greeting, a sign-off, that it's automatic. A word such as
# "but" after the thanks leads somewhere, so then it isn't only that.
_ON = r"(?:(?!\b(?:but|however|unfortunately|and|we|you|please)\b)[^.!?,;:\n])"
_AUTOMATIC = r"this is an auto(?:mated|matic)\b[^.!?,;\n]{0,60}"
_NO_REPLIES = r"(?:so )?(?:please )?(?:do not|don't) (?:reply|respond)[^.!?,;\n]{0,60}"
ONLY_THANKS = re.compile(
    rf"(?:(?:dear|hi|hello|hey)\b{_ON}{{0,60}}|(?:thank you|thanks)(?: (?:so|very) much)?"
    rf"(?: for (?:applying|your (?:application|interest)|submitting your application)\b{_ON}{{0,120}})?"
    rf"|(?:(?:best|kind|warm|many) )?(?:regards|wishes|thanks)|best|sincerely|cheers|(?:the )?{_ON}{{1,60}} team"
    rf"|if you(?:'re| are) not selected\b[^.!?\n]{{0,80}}|{_AUTOMATIC}(?:, {_NO_REPLIES})?|{_NO_REPLIES})[.!,]*",
    re.I,
)

# All a receipt from one person's address may be made of (only_a_receipt), once these are said the one way. Nothing here can say a
# day, a place, a price, a yes or a no, and it's kept short: with any other word in it, the mail shows, and a receipt that shows
# is one press to dismiss.
SAID_ONE_WAY = (
    (re.compile(r"\bthank you\b"), "thanks"), (re.compile(r"\bfor\s+(?:the|our|this|a|an)\s+(?:position|role|job)\b"), "for"),
    (re.compile(r"\bbeing reviewed\b"), "under review"), (re.compile(r"\bsuccessfully (?=received|submitted)"), ""),
)
RECEIPTS_OWN_WORDS = re.compile(
    r"a|an|and|application|applying|are|as|at|be|been|by|carefully|currently|for|from|got|has|have|in|interest|is|it|its|ll|much|of|on|our|re"
    r"|received|resume|review|reviewing|s|shortly|so|soon|submission|submitted|submitting|team|thanks|that|the|this|to|touch|under|us|ve|very"
    r"|was|we|will|with|your")
SIGNS_OFF = re.compile(
    r"(?:(?:(?:best|kind|warm|many) )?(?:regards|wishes|thanks)|best|sincerely|cheers|(?:the )?(?:(?:hiring|recruiting|talent|careers"
    r"|hr) )?team)[.,!]*", re.I)


def _lines(text: str) -> str:
    """Line breaks kept, at most one blank line in a row, and runs of spaces made one."""
    text = re.sub(r"[ \t\xa0]+", " ", text)
    text = "\n".join(line.strip() for line in text.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _forwarded(text: str, subject: str, colleague: Callable[[str], bool]) -> str | None:
    """What a forwarded message says, given the text from where its headers begin, or None when it isn't a forward or
    `colleague` doesn't know who wrote it."""
    found = FORWARDED.match(text)
    if not found or not (found["says"] or FORWARD_SUBJECT.match(subject)):
        return None
    line = FORWARDED_FROM.search(found["headers"])
    said = line[1] if line else ""
    # The address proper is the one in angle brackets: the name before it can be anything, another address included.
    bracketed = re.findall(r"<([^<>]*)>", said)
    writers = set(ADDRESS.findall(bracketed[-1] if bracketed else said))
    return text[found.end():] if len(writers) == 1 and colleague(writers.pop().lower()) else None


def body_text(raw: str, html: bool | None = None, limit: int = MAX_BODY, subject: str = "",
              colleague: Callable[[str], bool] | None = None) -> str:
    """A message's text as plain text, from its start to where any quoted history begins. `html` says whether it's
    HTML, and None has it judged from the text, since a copy made through Gmail doesn't say.

    A message it forwards is kept too, without its headers, when `colleague` says its writer's address is one of the
    sender's own side: that's the news. Your own letter sent on is history, as it is under a reply."""
    text = str(raw or "")
    if html or (html is None and LOOKS_LIKE_HTML.search(text)):
        text = HEADER_GAP.sub(r"\1\n", html_to_text(text))
    text = strip_invisible(text.replace("\r\n", "\n").replace("\r", "\n"))
    text = CONTROL.sub("", text)
    kept: list[str] = []
    while cut := QUOTED_HISTORY.search(text):
        kept.append(text[:cut.start()])
        inner = _forwarded(text[cut.start():], subject, colleague) if colleague and len(kept) <= MAX_FORWARDS else None
        text = inner or ""
        if inner is None:
            break
    text = "\n\n".join(part for part in map(str.strip, [*kept, text]) if part)
    text = QUOTED_LINE.sub("", text)
    return _lines(text)[:limit]


# What a plain part says when the message itself is only in the HTML beside it: "This message is best viewed in HTML", "Your
# email client doesn't support HTML", "Can't see this email? View it in your browser". Every word of it is one of these,
# and one says what it's about, so a part that says anything else is the message.
_SEE_THE_HTML = frozenset((
    "a", "an", "and", "are", "as", "at", "be", "below", "best", "browser", "can", "cannot", "can't", "capable", "click", "client", "compatible",
    "contains", "content", "correctly", "could", "couldn't", "device", "difficulty", "display", "displayed", "displaying", "displays", "do",
    "does", "doesn't", "don't", "e", "email", "enable", "enabled", "follow", "following", "follows", "for", "format", "formatted", "go", "have",
    "having", "here", "html", "if", "in", "into", "is", "isn't", "it", "its", "link", "mail", "message", "messages", "modern", "need", "needs",
    "newsletter", "not", "of", "on", "online", "only", "open", "opened", "or", "our", "page", "part", "please", "problems", "program", "properly",
    "read", "reader", "reading", "reads", "require", "required", "requires", "see", "seeing", "sent", "show", "shown", "software", "sorry", "support",
    "supported", "supporting", "supports", "switch", "text", "that", "the", "this", "to", "trouble", "try", "turn", "unable", "use", "uses",
    "using", "version", "view", "viewed", "viewer", "viewing", "visible", "want", "web", "which", "window", "with", "you", "you're", "your",
))
_ABOUT_THE_HTML = frozenset(["browser", "html", "online", "trouble", "viewing", "web"])
_WORD = re.compile(r"[^\W_]+(?:'[^\W_]+)?")


def only_points_to_the_html(plain: str) -> bool:
    """Whether a message's plain part says nothing: it's blank, or only says to look at the HTML."""
    if not CONTROL.sub("", strip_invisible(plain)).strip():
        return True
    # As it's read, so one that holds only what it answers is still an answer with nothing of its own.
    words = set(_WORD.findall(LINK.sub(" ", body_text(plain, html=False)).lower().replace("\u2019", "'")))
    return words <= _SEE_THE_HTML and not words.isdisjoint(_ABOUT_THE_HTML)


def _site(link: str) -> str:
    text = link.strip("<>")
    host = urlparse(text if "://" in text else f"//{text}").hostname or ""
    return host.removeprefix("www.") if re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", host) else ""


def excerpt(raw: str, limit: int = MAX_EXCERPT) -> str:
    """The start of a message's text as the dashboard shows it: plain text, each link replaced by the name of its site,
    and no quoted history or unsubscribe footer."""
    text = body_text(raw)
    text = LINK.sub(lambda found: f"[link to {site}]" if (site := _site(found.group(0))) else "[link]", text)
    text = MAIL_LINK.sub("", text)
    text = _lines(FOOTER_LINE.sub("", text))
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(None, 1)[0].rstrip(",;:") + " …"


def _without_their_page(sentence: str) -> str:
    """A sentence without its words on how the employer interviews everyone, where it points to a page about that."""
    if SEE_A_PAGE.search(sentence) and not MAY_BE_YOURS.search(LINK.sub("", sentence)):
        return HOW_THEY_INTERVIEW.sub("", sentence)
    return sentence


def _said(text: str) -> tuple[str, str]:
    """What the message says of your application now, twice over: as read for a rejection, and as read for a response.
    A sentence about every applicant is in neither. One that hangs on an "if" isn't in the second, and only the clauses
    before the one with the "if" are in the first."""
    bad, good = [], []
    for part in SENTENCE_END.split(text):
        if not part or ABOUT_EVERYONE.search(part):
            continue
        hangs = CONDITIONAL.search(part)
        if not hangs:
            bad.append(part)
            good.append(LATER_NEXT_STEPS.sub("", _without_their_page(part)))
            continue
        ends = [end.start() for end in CLAUSE_END.finditer(part, 0, hangs.start())]
        if ends:
            bad.append(part[:ends[-1]])
    return "\n".join(bad), "\n".join(good)


def _says_nothing(sentence: str) -> bool:
    """Whether a sentence could stand in any receipt: thanks and good manners, or a promise that hangs on an "if"."""
    return ONLY_THANKS.fullmatch(sentence) is not None or bool(CONDITIONAL.search(sentence) and WE_PROMISE.search(sentence))


def only_a_receipt(subject: str, text: str, signed: Iterable[str] = ()) -> bool:
    """Whether mail says what a receipt does and nothing else, sentence by sentence, for mail one person may have written:
    theirs shows unless all of it is plainly a receipt's. `subject` and `text` come without the names of the employer and the
    job, whose words could be anything, and `signed` is what the sender may sign with. With no text, there's no telling."""
    names = {word.lower() for name in signed for word in re.findall(r"[^\W_]+", name)}

    def plain(part: str) -> bool:
        said = part.lower()
        for way, one in SAID_ONE_WAY:
            said = way.sub(one, said)
        words = re.findall(r"[^\W_]+", said)
        return SIGNS_OFF.fullmatch(part.strip()) is not None or all(map(RECEIPTS_OWN_WORDS.fullmatch, words)) or names.issuperset(words)

    subject, text = (re.sub("[\u2018\u2019\u02bc]", "'", part) for part in (subject, text))
    return bool(text.strip()) and "?" not in f"{subject}{text}" and plain(subject) and all(map(plain, SENTENCE_END.split(WRAPPED.sub(" ", text))))


# What a machine's receipt says in whatever words (a_machines_receipt): that an application came in, or thanks for one.
_SENT = r"(?:application|resume|r\u00e9sum\u00e9|cv|submission|materials|profile|information|details)"
CAME_IN = re.compile(
    rf"\byour (?:[\w-]+ ){{0,3}}?{_SENT}\b[^.?!\n]{{0,60}}\b(?:received|submitted|complete|in|landed|arrived|on its way|under review|looked at"
    rf"|delivered|entered|reached"
    rf"|made it|transmitted|processed"
    r"|with (?:us|our|the)|on file|sent|passed (?:on )?to|shared with|forwarded|added|logged|recorded|safely)\b"
    r"|\breceipt for (?:your )?application\b|\bapplication (?:status: |#?\d[\w-]* (?:was |has been )?)?(?:received|submitted|complete"
    r"|confirmation|acknowledge?ment)\b"
    r"|\b(?:have|has|got|received|receipt of|copy of|added|logged|recorded|confirm\w*|acknowledg\w+(?: of)?|review(?:ing)?)"
    rf" (?:that )?(?:we (?:have|got|received) )?your (?:[\w-]+ ){{0,3}}?{_SENT}\b"
    r"|\byou(?:'ve| have)? (?:just |successfully |recently )?(?:applied (?:to|for|on|at)|completed your application)\b"
    r"|\b(?:thank you|thanks)\b[^.?!\n]{0,60}\b(?:appl(?:y|ying|ied)|considering|submitting|sending|filling (?:out|in)|completing|hat in(?:to)? the ring"
    rf"|your (?:[\w-]+ ){{0,2}}?{_SENT}|interest in (?:the|this|our|a|joining|working))\b", re.I)
# A sentence of it that hangs on what may come, or that says how they go about it, says nothing of yours.
_MAY_COME = re.compile(
    r"\bif (?:there(?:'s| is)|it(?:'s| is)|we (?:feel|think|believe|decide|find|see|need|have)|your|not\b|you (?:have|haven't) (?:not )?(?:yet )?hear\w*"
    r"|you(?:'re| are| meet| match| qualify| have been| (?:do not|don't) hear| wish\b| want\b| would like\b|'d like\b)|(?:any(?:thing|one)?|an|a|one) )"
    r"|\bwhether (?:or not|you)\b|(?:^|[,;] )should (?:you|your|we|there)\b"
    r"|\b(?:once|when|after|until) (?:we|our|the|a|all|there(?:'s| is)|your status)\b"
    r"|\b(?:you|we|they|candidates|applicants|some|finalists|recruiters?|managers?) (?:may|might|could)\b(?! not\b)"
    r"|\b(?:only|those|candidates|applicants|finalists|anyone|people|everyone|hires)\b[^.?!\n]{0,60}"
    r"\b(?:required|must|selected|hired|invited|contacted|chosen|shortlisted|interviewed|hear)\b"
    r"|\b(?:our|the) (?:[\w-]+ ){0,2}?(?:process|steps)\b[^.?!\n]{0,40}\b(?:usually|typically|normally|often|generally|has|includes?|takes?|involves?)\b"
    r"|\b(?:interviews?|assessments?|tests?) (?:usually |typically |normally )?(?:begin|start|take place|are held|will (?:begin|start))\b"
    r"|\bhow (?:[\w-]+ ){0,3}?(?:conducts?|runs?|holds?) interviews\b[^.?!\n]{0,60}\b(?:page|article|handbook|website)\b|\bnever (?:ask|request"
    r"|charge|interview|send|make|conduct|offer)\b", re.I)
_FOR_HELP = re.compile(
    r"\bif you (?:have|need|require|run into|experience|did not|didn't)\b|\bany (?:questions|concerns|issues|problems)\b|\baccommodations?\b"
    r"|\b(?:for|need) (?:help|support|questions|assistance)\b|^(?:questions?|help|assistance|support|trouble):", re.I)
# What isn't said to everyone who applied: a step to take, a yes or a no, or somebody who wants something.
_SAYS_MORE = re.compile(
    r"\b(?:interviews?|assessments?|quiz(?:zes)?|questionnaires?|exam|(?:skills?|drug|typing|coding|road|aptitude|online|video) (?:test"
    r"|screen(?:ing)?|exercise)"
    r"|phone screen|orientation|background check|hiring event|(?:job|career) fair|open house|consent|transcripts?|start date"
    r"|references(?! (?:number|no|id))|(?:job|an|the|our) offer|offer you"
    r"|unfortunately|regret|sorry|no longer|on hold|paused?|cancell?ed|withdrawn|declined|unable|unsuccessful"
    r"|not (?:be )?(?:selected|moving|meet|proceed\w*|chosen|pass|hiring|continu\w+|a (?:fit|match)|able)"
    r"|(?:did|do|does|is|are|was|were|will|could|can)(?: not|n't) (?:meet|match|qualify|move|proceed|advance|be moving|selected|a (?:fit|match)"
    r"|open|read|find|verify)"
    r"|(?:another|other|different|stronger|internal) (?:candidates?|applicants?|direction)|someone else|(?:been|is|was|are|already) (?:filled"
    r"|closed|taken down)"
    r"|however|impress(?:ed|ive)|selected|shortlisted|chosen|approved|moved|advanced|moving you|hired|went with|decided|(?:good|great|strong"
    r"|perfect) (?:fit|match|candidate)"
    r"|(?:like|love|want|wants|hope|hoping|ready|need|needs|eager) (?:you )?to (?:meet|talk|speak|see|know|hear|chat|connect|ask|interview"
    r"|discuss|learn more about you|offer)"
    r"(?! (?:with |to |from )?(?:everyone|everybody|all|each|every)\b)"
    r"|(?:would|'d) (?:really |also )?(?:like|love) (?!to\b)|we(?:'d| would) rather"
    r"|(?:call|ring|phone|text|meet) (?:me|you\b(?! (?:if|when|should)))|(?:is|are) waiting|expires?|deadline|due (?:by|on)"
    r"|missing|incomplete|unfinished|almost (?:done|there|finished)|finish (?:it|your|the)|(?:one|a few|some) more (?:thing|step|question|detail)s?"
    r"|still (?:need|missing|waiting)|part of your|tell (?:us|me)|(?-i:(?:[Tt]ext|[Rr]eply|[Aa]nswer) (?!STOP|HELP|UNSUB|CANCEL|END)[A-Z]{2,})"
    r"|reply(?=:| with\b| to (?:me|us)\b)|(?:pick|choose|book|schedule|select) (?:a|an|your|one|the)\b|join (?:us|me) (?:on|at|for)\b"
    r"|invit(?:ed|ation|e(?! you to (?:visit|explore|browse|follow|learn|read|check)))|stop by|come (?:in|by|see)|walk[- ]?ins?|bring"
    r"|(?<!to )join us|have you on|your references|enclosed|attached for you"
    r"|flagged|wants to|can (?:you )?start|your (?:\w+ )?(?:score|seat|visit)|a couple of questions|(?:a few|some|two|three"
    r"|several) (?:\w+ )?questions|once you(?:'ve| have)? (?:sen[dt]|complete|finish|provide|upload|sign|submit|take)|record (?:a|an|your)"
    r"|(?:won't|will not) be (?:reviewed|considered|processed)|turned down|sent back|made the cut|(?:job|role|position|spot) is yours|new message"
    r"|reopened|look at you"
    r"|closed the|we(?:'ve| have)? (?:filled|chose|picked|hired"
    r"|took)|candidate (?:who|with|whose)|(?:a|the|your) call with|(?:first|next),? (?:take|part|do)|hold off|knowledge check|not eligible"
    r"|ineligible|only able|only (?:hire"
    r"|consider|take)|told no|(?:has|have) (?:a|one) question|let's talk|eligible for|(?:is|are|was|were) (?:offered|given) to|accepted (?:this"
    r"|the)|needs? (?:a|your) |did not (?:save|go through|come)|like to move ahead|(?:shift|job|role|position) (?:\w+ ){0,4}(?:is|was) (?:taken"
    r"|filled|gone))\b", re.I)
_PLEASE = re.compile(
    r"\b(?:please|kindly)\b(?! (?:do not|don't|note|be (?:aware|patient|advised|assured|sure to check)|allow|keep|save|retain|know|remember"
    r"|check (?:your|back)|add"
    r"|visit|see|find|watch|refer|wait|bear with|review our|read our|take note|(?:share|forward) (?:this|the) (?:job|link|posting|page)|disregard"
    r"|ignore|print"
    r"|feel free|log in to your|sign in to your|verify that e-?mails|understand|consider the|expect|give us|continue|follow))", re.I)
# A day to come. "Monday through Friday" are office hours.
_WEEKDAY = r"(?:mon|tues|wednes|thurs|fri|satur|sun)day"
_MONTHS = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_OFFICE_DAYS = re.compile(rf"\b{_WEEKDAY}s?\s?(?:to|through|thru|and|-|\u2013|\u2014)\s?{_WEEKDAY}s?\b", re.I)
_DATED = re.compile(rf"\b{_WEEKDAY},? (?=(?:{_MONTHS}) \d|\d)", re.I)  # Whose date says whether it's to come.
_COMING_DAY = re.compile(rf"\b{_WEEKDAY}\b|\btomorrow\b|\btonight\b", re.I)
_ASKED_OF_THEMSELVES = re.compile(
    r"\b(?:what(?:'s| is| happens|) (?:next|now|to expect)|happens? (?:next|now)|(?:want|like) to (?:know|learn|see|hear|improve)|questions"
    r"|curious|need help|need to (?:change|update|withdraw|make)|how did we do|(?:are you an?|is your|has your)\b"
    r"|(?:not|wasn't) you|did(?:n't| not) (?:apply|you apply)|changed your mind|trouble (?:viewing|seeing)|can't see)\b[^?\n]{0,60}\?", re.I)
# What a receipt's sentences are about, whatever their words. One about none of it may be for you alone, and the mail shows.
_EVERYONES = re.compile(
    r"\b(?:thanks?|appreciate|excited|glad|pleased to (?:inform|let|confirm|tell) you that|welcome|greetings|hello|hi|hey|dear|good (?:day|luck"
    r"|morning|afternoon)"
    r"|best|cheers|regards|sincerely|congratulations|congrats|great news|(?:sit|hang) tight|patien\w+|your interest|interested in"
    r"|(?:will|'ll|to|be|been|is|are|can|we|we're|currently|carefully|now|team|recruiters?|human|each|every|and) (?:[\w-]+ ){0,3}?(?:review\w*|read\w*"
    r"|looking|look(?:s|ed)? (?:at|over|it over)|consider\w*|evaluat\w+|assess(?:ed|ing)?|screen(?:ed|ing)?|process(?:ed|ing)?|forwarded to|sent to"
    r"|get back|in touch|reach out"
    r"|contact\w*|notif\w+|e-?mail you|let you know|follow up|respond|reply|update you|hear)"
    r"|hear (?:from us|back)|allow (?:us )?(?:\w+ ){0,4}(?:days?|weeks?)|days|weeks|queue|rolling basis|as soon as|shortly|every(?:one| person"
    r"| applicant| application)|either way|stored|look forward|on it|respond|good luck|kept|keep|on file|(?:remain"
    r"|stay)s? (?:on|active|open)"
    r"|active for|volume|number of app\w+|status|portal|account|log ?in|sign in|password|track|withdraw|update your|view your|you can (?:view|see"
    r"|check|log|sign|update|track|withdraw|find)|time you|confirmation|confirms?|receipt"
    r"|acknowledg\w+|copy of (?:your|what you)|for your records|application (?:id|number|no)|no further action|nothing (?:else|more)|(?:need"
    r"|have) to do (?:any\w*|nothing)"
    r"|(?:do not|don't|not|no) (?:need to )?(?:reply|respond)|auto(?:mated|matic\w*)|unmonitored|monitored|inbox|spam|equal|regardless"
    r"|without regard|accommodations?"
    r"|disabilit\w+|privacy|scams?|fraud\w*|follow us|learn (?:more|about)|read (?:about|our)|visit|website|careers page|see (?:all|other|more)"
    r"|(?:other|more|all|similar) (?:jobs|openings|roles|opportunities)|might also like|about us|office hours|benefits|unsubscribe|copyright|rights reserved"
    r"|(?:our|the) (?:[\w-]+ ){0,3}?process|next step|no further|field of applicants|you(?:'ll| will) (?:like|love)|no need|won't need"
    r"|to go through|confirmed|submitted your"
    r"|checked|workplace|employer|blog|gone through|go to your|no need to"
    r"|year[- ]round)\b|\u00a9|@"
    r"|^(?:- ?)?(?:your |the |our )?(?:[\w-]+ ){0,4}(?:team|crew|department|resources)[.!]*$"
    r"|\b(?:job|requisition|req|position|date|location|department|name|candidate|title|id|number|submitted|received|applied|company|type)(?: \w+)?\s?:", re.I)
# Where one sentence says two things: "We got your application and would like to see you".
_TWO_THINGS = re.compile(r"[,;]?(?<!\s)\s+(?:and|but|so|yet)\s+(?=(?:we|you|would|are|our|the|your|it|they|i|need|want|please|can|have|had|is|was)\b)"
                         r"|(?<!\s)\s+[-\u2013\u2014]\s+", re.I)
# What asks nothing for all its words: a survey's, what every applicant is told, and how to stop.
_NOTHING_ASKED = re.compile(
    r"\b(?:let us know (?:what you think|how (?:we|it))|tell us (?:about|how) (?:your experience|we)|your (?:feedback|opinion)|how did we do"
    r"|voluntary|optional|survey|poll"
    r"|here(?:'s| is) what you (?:need|have) to know|we need (?:some )?time|must be (?:at least )?\d\d|to be hired|not required"
    r"|(?:will|'ll) call you (?:within|in the next)|(?:do not|don't) (?:take|accept) (?:phone )?calls|call you (?:on weekdays"
    r"|monday to friday))\b|(?-i:\b(?:STOP|HELP|UNSUBSCRIBE)\b)", re.I)
# What an odd sentence has where it may be about you or the job, and one about the employer has not.
_ABOUT_YOU = re.compile(r"\byou(?:r|rs)?\b|\$|\b(?:this|the) (?:job|role|position|opening|link)\b|\b(?:pay|shifts?|tests?|visit)\b", re.I)


def a_machines_receipt(subject: str, text: str, to_come: Callable[[str], bool], reads_as_one: bool = False) -> bool:
    """Whether mail that no person sent is a receipt in whatever words: it says an application came in, and nothing that may be
    for you alone: nothing asked, no day or time `to_come`, no yes and no no. A sentence on what may come isn't that, as "if
    you're selected, we'll call you" isn't. One about you or the job in none of a receipt's words (`_EVERYONES`) may be, so then
    the mail shows. Mail that `reads_as_one` by `reply_kind` has said it came in, and may name a day that hangs on an "if"."""
    said = LINK.sub("this link", _straight(f"{subject}\n{text}"))
    if not reads_as_one and (not CAME_IN.search(said) or _wants_you(said, _said(said)[1])):
        return False
    return not any(_may_be_yours(part, to_come, reads_as_one) for part in map(_without_their_page, _parts(ASKED_AND_ANSWERED.sub(r"\1\2: ", said))))


def _straight(text: str) -> str:
    return WRAPPED.sub(" ", re.sub("[\u2018\u2019\u02bc]", "'", text))


def _parts(text: str) -> list[str]:
    """Each thing a text says, where a sentence that says two is cut in two."""
    return [" ".join(part.split()) for sentence in SENTENCE_END.split(text) for part in _TWO_THINGS.split(sentence) if part.strip()]


def _may_be_yours(part: str, to_come: Callable[[str], bool], known: bool) -> bool:
    if _NOTHING_ASKED.search(part):
        return False
    hangs = _MAY_COME.search(part) and not _PLEASE.search(part)
    if (_COMING_DAY.search(_DATED.sub(" ", _OFFICE_DAYS.sub(" ", part))) or to_come(part)) and not (known and hangs):
        return True
    if hangs or any(everyones.search(part) for everyones in (ABOUT_EVERYONE, IF_IT_COMES_TO_THAT, _FOR_HELP)):
        return False
    theirs = "?" in part and (_ASKED_OF_THEMSELVES.search(part) or THEIR_OWN_QUESTION.search(part))
    if _SAYS_MORE.search(part) or ASKS_YOU.search(CONGRATULATED.sub("", part)) or _PLEASE.search(part) or "?" in part and not theirs:
        return True
    odd = len(part.split()) > 3 and not (theirs or "please" in part.lower() or _EVERYONES.search(part) or CAME_IN.search(part))
    return odd and _ABOUT_YOU.search(part) is not None


def _wants_you(text: str, good: str) -> bool:
    """Whether mail in a receipt's words also asks something of you, or has news of your application alone, such as a file that
    wouldn't open. `good` is `_said`'s second reading, without what may never happen."""
    if NEWS_OF_YOURS.search(good):
        return True
    for part in SENTENCE_END.split(ASKED_AND_ANSWERED.sub(r"\1\2: ", LINK.sub("this link", text))):
        part = LEFT_TO_YOU.sub("", part)
        if IF_IT_COMES_TO_THAT.search(part) or A_SURVEY.search(part) and not MUST_BE_DONE.search(part):
            continue
        if (ASKS_FOR_IT.search(part) or ASKS_TO_HEAR.search(part) and not WITH_A_QUESTION.search(part)
                or QUESTION_TO_YOU.search(part) and not THEIR_OWN_QUESTION.search(part)):
            return True
    return False


def _asks_or_offers(said: str) -> bool:
    """Whether mail after an interview wants something of you or offers the job. An offer of feedback isn't one, and nor
    are congratulations on how far you got (#846)."""
    return any(ASKS_YOU.search(CONGRATULATED.sub("", part)) for part in said.split("\n") if "feedback" not in part.lower())


def reply_kind(subject: str, text: str, interviewed: bool = False) -> str:
    """What a reply to an application most likely is: a rejection, a receipt, or a response from someone. "" when the
    words don't settle it, as with a vague subject and no text, or a language these rules don't read.

    A rejection's words win over a receipt's and over most of a response's, since a rejection often thanks you for
    applying or interviewing. Beside someone asking you to talk now, they may be about something else, as in "we haven't
    filled this role yet and we'd love to interview you", so neither is claimed. A response's words win
    over a receipt's, so mail that's both is shown rather than left out. Either one in a sentence that only says what
    may happen later doesn't count. A receipt is a claim that needs its own words, in the text where there is any:
    thanking you for applying isn't one, since anything can follow it, and nor is a subject over someone asking you to
    talk (#845), or over anything else that asks something of you or has news that's yours alone (`_wants_you`).

    Once you've `interviewed` there, a no comes in too many soft words to list, such as "the team has decided to pass", so
    mail is only called a response when it asks for something or makes an offer (#846)."""
    subject, text = (re.sub("[\u2018\u2019\u02bc]", "'", part) for part in (subject, text))
    text = WRAPPED.sub(" ", text)
    bad, good = _said(f"{subject}\n{text}")
    if REJECTION_TEXT.search(WAITS_FOR_YOU.sub("", bad)):
        return "" if ASKS_YOU.search(good) else REJECTION
    response = RESPONSE_TEXT.search(good)
    if BAD_NEWS.search(good):
        of_steps = all(OF_A_STEP.search(part) for part in good.split("\n") if BAD_NEWS.search(part))
        return "" if response or of_steps or MOVES_A_TALK.search(good) else REJECTION
    if response:
        return RESPONSE if not interviewed or _asks_or_offers(good) else ""
    if ACCOUNT_SUBJECT.search(subject):
        return RECEIPT
    receipt = RECEIPT_TEXT.search(text) or RECEIPT_SUBJECT.search(subject) and (
        ONLY_THE_BEST.search(text) and not MEANT_FOR_YOU.search(LINK.sub("", text)) or all(
        map(_says_nothing, filter(None, map(str.strip, SENTENCE_END.split(text))))))
    return RECEIPT if receipt and not ASKS_YOU.search(good) and not _wants_you(f"{subject}\n{text}", good) else ""
