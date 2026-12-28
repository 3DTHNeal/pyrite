"""Whether your own words plainly say you did a thing, for a fact the gaps chat proposes from them (gapchat.py).

People say what they wish for, plan, doubt or never did in more ways than any list of patterns holds. So a sentence isn't
taken as a claim for want of a word that turns it round. It has to say so: "I" or "we" and a verb of what was done, or that
verb opening a sentence of its own, with nothing beside it that could turn it round. Anything else is marked for you to
read, which costs one more press, and Accept all never takes a new fact, marked or not. factsuggest reads the clear wishes, plans and denials,
which are never proposed at all.
"""
import re
from collections.abc import Iterator
from functools import lru_cache

from .factsuggest import AND_ME, FIGURE, FRAMED, IT, OF_ITS_OWN, SAID_OF_YOU, SAME_IN_PAST, SENTENCE_END, WORD, _best, _root, is_past

UNSURE = "Check this one: your words may not plainly say you did it."

ADVERBS = (r"(?:(?:\w+ly|also|then|just|first|once|even|still|already|always|often|usually|sometimes|both|mostly|later|now|either|since|all|did|again"
           r"|sort\s+out)\s+){0,3}")
# "I led", "I've led", "we then led", "I used to lead".
YOURS = re.compile(rf"\b(?:I|we)(?:['’]?ve|\s+have|\s+had|['’]d)?\s+{ADVERBS}$", re.I)
HAVE = re.compile(rf"\b(?:I|we)(?:['’]?ve|\s+have|\s+had)\s+{ADVERBS}$", re.I)
# "I scheduled the slots, fixed what broke and led": each verb of a list after the first is yours too.
YOURS_IN_A_LIST = re.compile(r"\b(?:I|we)(?:['’]?ve|\s+have|\s+had|['’]d)?\s+(?:\w+ly\s+|also\s+|then\s+)?(?P<verb>[\w-]+)\b[^.;:!?]*"
                             rf"(?:,|&|\+|/|\b(?:and|then|so|but))\s*(?:(?:and|then|so)\s+)?{ADVERBS}$", re.I)
# "Led", "Yes, led", "- Led", "1. Led".
OPENS = re.compile(r"^(?:\W|\d+[.)]|\b(?:yes|yeah|yep|yup|sure|ok|okay|well|so|and|also|then|some|a\s+bit|a\s+little|kind\s+of|sort\s+of)\b)*$", re.I)
# A word that could turn a claim round, wherever it is in the claim's own clause.
TURNS = re.compile(
    r"\b(?:no|not|never|nope|nah|none|nothing|nobody|neither|nor|without|cannot|barely|hardly|scarcely|wish\w*|hop(?:e|ed|es|ing|efully)|plan(?:s"
    r"|ning)?|want(?:s|ed|ing)?"
    r"|would|could|should|might|may|must|maybe|perhaps|possibly|probably|if|unless|almost|nearly|half|basically|dream\w*|pretend\w*|imagin\w*"
    r"|suppos\w*|going\s+to|gonna|will"
    r"|tomorrow|tonight|next|someday|soon|eventually|assum\w*|think|thinks|thought|believes?d?|claim\w*|says?|said|saying|told|guess|tried|tries"
    r"|trying|attempt\w*|cancel\w*"
    r"|declin\w*|refus\w*|wrong|exaggerat\w*|kidding|joking|joke|lie|lied|lying|fake\w*|paper|hypothetical\w*|theory|yet|except|besides|aside|apart"
    r"|other\s+than|instead|rather"
    r"|before|until|till|once|learning|studying|course|watch\w*|read|heard|shadow\w*|like|love|need(?:s|ed)?|supposed|looking|interested|goal|gap"
    r"|zero|lack\w*|unable|failed|game|videogame"
    r"|as\s+though|only|whether|0|closest|scared|afraid|applied|ask\s+me|after\s+(?:I|we)|perfect\s+world|my\s+head"
    r"|(?:put|write|say|add)\s+(?:down\s+)?that|if\s+all)\b|\[\s*\]|n['’]?t\b(?<!\bt)|\b(?:dont|didnt|cant|wont|isnt|wasnt|havent|havnt|hasnt|hadnt"
    r"|couldnt|wouldnt|shouldnt|doesnt|arent|werent|aint)\b"
    r"|['’]ll\b|\?|❌|✗|✘|👎", re.I)
# Where the claim's clause ends after its verb.
CLAUSE_END = re.compile(
    r"[;:]|,(?!\d)|\s[-–]\s|—|\.\.\.|…|\(|\b(?:but|though|although|however|so|because|which|who|that|when|where|while|since)\b|\band\s+(?:I|we|it"
    r"|they|he|she|then)\b", re.I)
# What takes a claim back once it's made: "led a team, no", "... but the project got cancelled".
TAKES_BACK = re.compile(
    r"(?:^|\W)(?:no|nope|nah|never|none|n/a|not\s+yet|not\s+really|not\s+me|not\s+quite|i\s+wish|as\s+if|just\s+kidding|kidding|joking|lol|jk|someday"
    r"|one\s+day|maybe|not|x|zero|0|to\s+do|to\s+come)\W*$|[❌✗✘👎]"
    r"|\b(?:but|except|though|although)\b.*\b(?:no|not|never|n['’]t|\w+n['’]?t|cancel\w*|fell|ended\s+up|instead|failed|solo|nothing|only|quit|left)\b"
    r"|[,;].*\b(?:someone\s+else|still\s+to|if\s+all|ended\s+up|cancel\w*|not|maybe)\b|\b(?:fell\s+through|laid\s+off|ran\s+out|turned\s+(?:it"
    r"|them)\s+down|after\s+(?:I|we)\s+(?:left|quit)|debatable)\b"
    r"|\b(?:exaggerat\w*|wrong|untrue|lie|lied|made\s+(?:it|that)\s+up|in\s+(?:my|a)\s+dreams?|never\s+(?:happened|finished|did)"
    r"|didn['’]?t\s+(?:happen|finish|work))\b", re.I)
# The next sentence, when it's about this one: "No I didn't.", "Just kidding.", "I wish."
TAKEN_BACK = re.compile(
    r"^\W*(?:(?:sorry|wait|oh|well|actually|ok|hmm)\W+)*(?:no\b(?!\s+(?:one|other|need)\b|\s+(?:\w+\s+){1,3}(?:lost|missed|down))|nope|nah"
    r"|not\s+(?:really|yet|quite|true|me)\b|never\b(?!\s+(?:lost|missed|had))|i\s+wish"
    r"|(?:just\s+|only\s+)?(?:kidding|joking)|jk\b|scratch\s+that|that\s+(?:was|is)(?:n['’]?t)?\s+(?:wrong|not|a\s+lie|true)|that['’]s\s+(?:not|wrong"
    r"|a\s+lie)|(?:in|on)\s+(?:my|a)\s+dreams?"
    r"|none\s+of\s+(?:these|those|them|that)|neither|not\W*$|in\s+another\s+life|i\s+(?:lied|made\s+that\s+up|didn['’]?t|haven['’]?t|never\s+(?:did"
    r"|have)))", re.I)
# How a sentence opens that may put right what came before it: "Well, I worked there.", "That was my mum.", "Ignore that."
PUTS_RIGHT = re.compile(r"^\W*(?:well|oops|whoops|actually|hang\s+on|really|(?:un)?officially|in\s+(?:reality|truth|practice|fact)|ignore|forget"
                        r"|strike|scratch|delete|remove"
                        r"|leave\s+(?:it|that)\s+out|don['’]?t\s+(?:put|add|use)|that\s+was|that['’]s)\b", re.I)
# The next message, when it takes back all of the one before. A plain "no" there may only answer what the agent asked.
RETRACTED = re.compile(
    r"^\W*(?:no\W+)?(?:wait|sorry|scratch\s+that|correction|oops|jk\b|(?:just\s+)?kidding|(?:ignore|forget|strike|delete|remove|leave)\b.*\b(?:that"
    r"|it|one|last|out)|(?:that|it)\s+was\s+(?!in\b|at\b|for\b|a\b|an\b|\d)|i\s+(?:lied|made\s+(?:that|it)\s+up)|actually\W+(?:no|i\s+(?:didn|never"
    r"|haven)))\b", re.I)
# What makes all that follows it untrue, across a comma: "I'd love to say yes, I led one", "I wish I had led one; managed one".
UNTRUE = re.compile(r"\b(?:wish\w*|(?:love|like)\s+to\s+say|missing)\b[^.!?]*$|['’]d\s+(?:start|begin)\b", re.I)
I_DIDNT = re.compile(r"^\W*(?:no\W+|actually\W+|wait\W+)*(?:I\s+(?:didn['’]?t|haven['’]?t|never\s+(?:did|have))\b(?=\W*(?:$|,|[a-z]+\s+did\b))"
                     r"|I\s+lied|I\s+made\s+(?:that|it)\s+up)", re.I)
YES = re.compile(r"^\W*(?:yes|yeah|yep|yup|I\s+(?:did|have))\b(?!\s*n['’o]t|['’])", re.I)
TO_DO_LIST = re.compile(r"\bto[\s-]?dos?\b|\b(?:goals?|plans?|ambitions?|targets?)\W*$", re.I)
ITEM = re.compile(r"\s*(?:[-*•–+]|\d+[.)])\s*")


# A verb after "to" or in "-ing" is only as good as what leads to it. "I was hired to lead one" may never have come to it.
CAME_TO = re.compile(r"\b(?:I|we)\s+(?:\w+\s+)?(?:used|got|had|managed|able|helped|came|learned|learnt|continued|stepped\s+in)\s+to\s+(?:\w+ly\s+)?$"
                     r"|\b(?:I|we)\b.*\b(?:by|spent|(?:was|were)\s+(?:mostly\s+)?(?:responsible\s+for|in\s+charge\s+of)|ended\s+up|took\s+over|kept"
                     r"|enjoyed)\s+(?:[\w'’]+\s+){0,4}$"
                     r"|\b(?:I|we)(?:\s+was|\s+were|['’]ve\s+been|\s+have\s+been)\s+(?:\w+ly\s+)?$", re.I)
NOW = re.compile(
    r"^\W*(?:(?:yes|yeah|yep|sure|well|so|and|currently|now|today|these\s+days|right\s+now)\W+)*(?:I|we)(?:['’]?ve|\s+have|\s+had)?\s+(?:\w+ly\s+"
    r"|also\s+|still\s+)?$", re.I)


NOT_YOURS_TO_SAY = "?"  # Beside a sentence, that it may not be about you.


def sentences(message: str) -> Iterator[tuple[str, str]]:
    """Each sentence of a message with what's said beside it that may turn it round: the line ending in a colon that heads
    its list, and the sentence after it where that one only takes it back."""
    parts = [part for part in SENTENCE_END.split(message) if part and part.strip()]
    ends = parts[-1] if parts and re.match(r"\W*(?:none\s+of|neither|no\s+to|not?\s+(?:any|either|to))\b", parts[-1], re.I) else ""
    heading = ""
    for n, part in enumerate(parts):
        after = parts[n + 1] if n + 1 < len(parts) else ""
        # "Not me. Led the team, that was my manager": one with no "I" of its own may go with the one before it.
        before = parts[n - 1] if n and not SAID_OF_YOU.search(part) and TURNS.search(parts[n - 1]) else ""
        # Taken back at once, or a few sentences on: "I managed a budget. It was 5k. No I didn't, Ken did."
        back = next((later for later in parts[n + 1:n + 4] if I_DIDNT.match(later)), after if TAKEN_BACK.match(after) or PUTS_RIGHT.match(after) else "")
        beside = [heading, before, ends if part is not ends else "", back]
        # "Did I lead a team? Yes, 3 interns."
        if part.rstrip().endswith("?") and YES.match(after):
            part = f"{part.rstrip().rstrip('?')}, {after}"
        yield part, "\n".join(row for row in beside if row)
        if part.rstrip().endswith((":", ":-")) or (TURNS.search(part) and after and ITEM.match(after) and not ITEM.match(part)):
            heading = part
        elif ITEM.match(after) and not ITEM.match(part) and not SAID_OF_YOU.search(part):
            heading = f"{part}\n{NOT_YOURS_TO_SAY}"  # "What the job asks for", with your list or theirs under it.
        elif not ITEM.match(part) and not (heading and after):
            heading = ""


def _turned_beside(beside: str) -> bool:
    """Whether what's said beside a sentence turns it round: "To do:", "Things I've never done:", "Just kidding."."""
    return any(pattern.search(row) for row in beside.split("\n") for pattern in (TURNS, TO_DO_LIST, TAKEN_BACK, RETRACTED, PUTS_RIGHT, I_DIDNT))


def did(verb: str, sentence: str, beside: str = "") -> bool:
    """Whether a sentence plainly says you did something by the line's verb, whatever it was done to: "I ran one at home"."""
    if _turned_beside(beside):
        return False
    return any(_claims(sentence, m, frozenset()) for m in WORD.finditer(sentence) if _root(m.group(0)) == verb)


# "You wrote that I led it", "the day I led it".
SAID_WITHIN = re.compile(r"\b(?:that|where|how|day|time|bit|part)\s+(?:I|we)(?:['’]?ve|\s+have|\s+had)?\s+(?:\w+ly\s+)?$", re.I)
# "Led a team is on my list": what opens the sentence is what it's about, not what it says.
SAID_OF_IT = re.compile(r"[^.;:!?,]*?(?:\b(?:is|was)\s+(?:on|what|just|only|the|my|part)\b|,?\s?\b(?:that|this|which)(?:['’]s|\s+(?:is|was))\b)", re.I)


# How far before a verb its sentence is read for what leads to it, since a message may have no full stop in it. Where that
# doesn't reach the start of what's said of the verb, it isn't said plainly.
NEAR = 800
HOPED = re.compile(r"\b(?:wish\w*|(?:love|like)\s+to\s+say|missing)\b|['’]d\s+(?:start|begin)\b", re.I)
EVEN_SO = re.compile(r"\b(?:but|because|although|though)\b", re.I)


@lru_cache(maxsize=256)
def _turns_at(sentence: str) -> tuple[int, int, int]:
    """Where a sentence first has a word that makes what follows it untrue, where it first has one that says it's so all the
    same, and the last place from which the rest takes back what came before it. Each verb in it is read against these."""
    hoped, even_so = HOPED.search(sentence), EVEN_SO.search(sentence)
    last = start = -1
    while back := TAKES_BACK.search(sentence, start + 1):
        last = start = back.start()
    return hoped.start() if hoped else len(sentence), even_so.start() if even_so else len(sentence), last


def _claims(sentence: str, at: re.Match[str], may_say: frozenset[str]) -> bool:
    """Whether the verb found at `at` is one the sentence says you did, with no word by it to turn it round but those in `may_say`."""
    past = is_past(at.group(0)) or at.group(0).lower() in SAME_IN_PAST
    hoped, even_so, taken_back = _turns_at(sentence)
    if taken_back >= at.end():
        return False
    word = re.compile(r"\s").search(sentence, at.start() - NEAR, at.start()) if at.start() > NEAR else None
    # Cut off, it opens with a word that stands for the rest, so nothing in it is taken for how the sentence opens.
    near = f"x {sentence[word.end():at.start()]}" if word else sentence[:at.start()]
    before, after = AND_ME.sub("we", FRAMED.sub(". ", near)), sentence[at.end():]
    parts = OF_ITS_OWN.split(before)
    lead = parts[-1]
    if even_so >= at.start() and (UNTRUE.search(before) or (word and hoped < word.start())):
        return False
    if word and len(parts) == 1:
        return False
    listed = YOURS_IN_A_LIST.search(before)
    own = re.split(r"[.!?;]\s+", before)[-1]
    yours = YOURS.search(before) and (past or HAVE.search(before) or NOW.search(own))
    # "Led a team", or "I hired two and led them". Not "Led: a team", which may be a heading.
    follows = past and ((listed and is_past(listed["verb"])) or (OPENS.match(own) and not re.match(r"[^,;]*:", after)))
    # "I was leading" is what you did, and "I was led" isn't.
    if not (yours or follows or (not is_past(at.group(0)) and CAME_TO.search(before))):
        return False
    if (yours and SAID_WITHIN.search(before)) or (OPENS.match(own) and SAID_OF_IT.match(after)):
        return False
    turned = {m.group(0).lower() for part in (lead, CLAUSE_END.split(after, maxsplit=1)[0]) for m in TURNS.finditer(part)}
    return not turned - may_say


# Where a sentence turns to what someone or something else did: "and my wife managed it", "We had 40", "but the server never came".
THEIRS = re.compile(
    r"\bbut\b|(?:^|,|;|\s[-–]\s|—|\b(?:and|so|while|when|because|since|though|although|where|which|who|that)\b)\s*(?:(?:my|our|the|his|her|their|a"
    r"|an)\s+(?:\w+\s+){1,2}?|he\s+|she\s+|they\s+|it\s+|there\s+|we\s+(?=had|have)"
    r"|(?-i:[A-Z][a-z]+)\s+)(?:\w+ed|is|was|are|were|had|has|have|did|does|led|ran|runs|got|held|set|owns?|built|made)\b", re.I)


def said_plainly(text: str, sentence: str, beside: str = "") -> bool:
    """Whether a sentence plainly says you did what the line says: its verb, of you, with nothing by it to turn it round."""
    found = _best(text, sentence)
    if found is None or _turned_beside(beside):
        return False
    whole, verb, best = found
    # What the line itself says, it may say: "Never missed a release" from "I never missed a release".
    if _root(best.group(0)) != verb or not _claims(whole, best, frozenset(m.group(0).lower() for m in TURNS.finditer(text))):
        return False
    # Each verb of a line that has two: "Ran the kitchen and managed the budget", where someone else managed it.
    for word in WORD.finditer(text):
        root = _root(word.group(0))
        said = [m for m in WORD.finditer(whole) if _root(m.group(0)) == root] if is_past(word.group(0)) and root != verb else []
        if said and not any(_claims(whole, m, frozenset(m.group(0).lower() for m in TURNS.finditer(text))) for m in said if is_past(m.group(0))):
            return False
    # What the line says has to be in the verb's own part of the sentence, unless that points back: "We had 40 robots and I tested 3".
    if IT.match(whole, best.end()):
        return True
    end = next((m.start() for m in THEIRS.finditer(whole, best.end())), len(whole))
    theirs = max((m.start() for m in THEIRS.finditer(whole, 0, best.start())), default=None)
    again = OF_ITS_OWN.search(whole, theirs, best.start()) if theirs is not None else None
    return not (_said(text) & _said(whole)) - _said(whole[again.start() if again else 0:end])


def _said(text: str) -> set[str]:
    return {_root(word) for word in WORD.findall(text)} | {figure.rstrip(".,") for figure in FIGURE.findall(text)}
