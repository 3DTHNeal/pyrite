"""Numbers stay as measured. Every number, percentage, multiple and spelled-out number in a draft must be one the
sources state, with the same value and scale. Nothing is worked out: 42 s to 9 s doesn't approve "79%".

`number_errors` gives the verdict as sentences and `number_findings` gives it as data, each finding with its place in
the text. Both take a `Policy`. The default, `EXACT`, is the rule above. `MEASURED` is for evidence nobody wrote as a
list of facts, such as a filing whose tables state their unit once in a heading: it accepts a figure the evidence
gives more exactly or at another scale, and still nothing is worked out. It also sets aside what such evidence writes in
digits without measuring anything, such as dates, years and act numbers, reads an accounting negative, (103,567), as
its number, and reads scale as widely as such evidence writes it: EUR 2.4m, $40-50M, 27 thousands. `not_measured` says
what a policy sets aside, and where. The default also reads a figure by what it says where its digits alone don't say
it: x8, 7-figure, 2/3, $3.000.000 and 4O, as `Policy.forms` describes. A policy may also read thousands grouped by
spaces, 58 000, as one number, and a figure in cents, 62 cents, as the same amount in whole units, $0.62, and as nothing
else: not $62, and not $620,000 at another scale."""
import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass, replace
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal, InvalidOperation

from .findings import Finding

# A number keeps its scale: $3M isn't the 3 the fact bank measured, and 212K tests aren't 212. Each reads as its value,
# so 1.5M and 1,500,000 are the same number. A scale word counts in any case and after a space: 3 Million, 3 bn.
# A lowercase m, or a letter after a space, is a scale only after a currency sign, as in $3m, $3 MM or $3 mil: on its own
# 30m is as often minutes, 5 mil a film thickness and 300 K a temperature.
# A number may start at its decimal point, as in .83 seconds. A currency code against the digits is a currency sign, as in
# USD900K or usd900k, which no other reading gives. One before a single digit is as often a name (EUR6), and CAD, INR, NIS
# and the rest are as often a word or a part's name, so those need a scale, a comma or thousands grouped to be money.
_SCALED = r"\s?(?:(?i:thousand|million|billion|trillion|bn|mm|mil|mn|k|m|b))\b"
_CODES, _OTHER_CODES = "USD|EUR|GBP|RMB|CNY|JPY|CHF|HKD|KRW|AUD|ILS", "CAD|INR|NIS|SGD|SEK|NZD|NOK|DKK|PLN|CZK|MXN|BRL|ZAR|TWD|THB|AED"
_CODE = (rf"(?<!\w)(?:(?i:{_CODES})(?=\d[\d,.]*\d|\d{_SCALED})"
         rf"|(?i:{_OTHER_CODES})(?=\d{{1,3}}(?:,\d{{3}})+|\d+(?:\.\d+)?{_SCALED}))")
_NUMBER = (r"(?:(?P<money>[$€£]{code})\s?|(?<![\w.]))(?P<digits>\d[\d,]*(?:\.\d+)?|\.\d+)"
           r"(?:\s?(?P<word>(?i:thousand|million|billion|trillion|bn))\b|(?P<letter>K|k|M|MM|B)\b"
           r"|(?(money)\s?(?P<cash>(?i:mm|mil|mn|k|m|b))\b|(?!)))?")
NUMBER = re.compile(_NUMBER.replace("{code}", f"|{_CODE}"))
_NO_CODE = re.compile(_NUMBER.replace("{code}", ""))  # As it was read before, which `Policy.forms` turned off still is.
# A scale letter after a space with no currency sign, as in 212 K, could be a unit or a scale: 300 K is a temperature,
# and 212 K a salary. It's read as the bare number, as before, but a bare number in the evidence doesn't support it: the
# evidence must write it the same way, or hold it at that scale. "212 tests" doesn't approve a "212 K" that means $212,000.
SPACED_LETTER = re.compile(r" (K|k|M|MM|B)\b")
# A figure in cents, "62 cents", "62¢" or "a 62-cent dividend": the same amount as $0.62, for a policy that reads cents.
# Only a figure written with no currency sign or scale of its own is read so. "62 per cent" is a percentage.
CENTS = re.compile(r"[ -]?(?:(?i:cents?)\b|¢)")
SCALE = {"thousand": 3, "k": 3, "million": 6, "m": 6, "mm": 6, "mil": 6, "mn": 6, "billion": 9, "b": 9, "bn": 9, "trillion": 12,
         "thousands": 3, "millions": 6, "billions": 9, "trillions": 12}
# Scale read more widely, for a policy that asks for it. A currency code counts as a currency sign, against the digits
# or a space before them, so RMB208.31 is read at all and EUR 2.4m is 2.4 million. The yen sign is a currency sign. A
# scale word may be plural, as in a filing's "27 thousands ordinary shares".
CURRENCY = r"(?:[$€£¥]|(?<![A-Za-z])(?:RMB|CNY|USD|EUR|GBP|JPY|CHF|HKD|ILS|NIS|CAD|AUD|KRW|INR))"
_DIGITS = r"\d[\d,]*(?:\.\d+)?|\.\d+"
_WIDE_SCALE = (r"\s?(?P<word>(?i:thousands?|millions?|billions?|trillions?|bn))\b|(?P<letter>K|k|M|MM|B)\b"
               r"|(?(money)\s?(?P<cash>(?i:mm|mil|mn|k|m|b))\b|(?!))")
NUMBER_WIDE = re.compile(rf"(?:(?P<money>{CURRENCY})\s?|(?<![\w.]))(?P<digits>{_DIGITS})(?:{_WIDE_SCALE})?")
# A percentage joined to its word by a hyphen, as before a noun: a 35-percent gain, a 5-percentage-point rise.
_HYPHENED_PERCENT = r"[-\u2010\u2011](?i:percent(?:age)?(?:[\s-]points?)?\b|per[\s-]cent\b|pct\b)"
# A range whose scale or percent sign is written once, after its second figure: $40-50M is 40 million to 50 million,
# 1.2-1.8% is two percentages, and RMB 31-38m is two amounts in millions. The dash stands against both figures or has
# a space on each side, so the minus of "500 -3%" isn't one.
_PERCENT_SIGN = r"(?:\s*(?:%|(?i:percent(?:age)?(?:\s+points?)?\b|per\s?cent\b|pct\b|pp\b|p\.p\.))|" + _HYPHENED_PERCENT + ")"
RANGE = re.compile(
    rf"(?:(?P<money>{CURRENCY})\s?|(?<![\w.]))(?P<a>{_DIGITS})(?:[-–]| [-–] )(?P<second>{CURRENCY}\s?)?(?P<b>{_DIGITS})"
    rf"(?:(?P<percent>{_PERCENT_SIGN})|{_WIDE_SCALE})"
)
# A percentage spelled out is still a percentage, and so is a change in percentage points.
PERCENT = re.compile(
    r"(\d[\d,]*(?:\.\d+)?)(?:\s*(?:%|percent(?:age)?(?:\s+points?)?\b|per\s?cent\b|pct\b|pp\b|p\.p\.)"
    rf"|{_HYPHENED_PERCENT})", re.I
)
# A multiple in words with a number in it is that number, so "tenfold" is the 10x a source writes in digits, "two-fold"
# is 2x and "twenty-fivefold" is 25x, on either side of a check.
_ONES = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_TEENS = {"eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
          "eighteen": 18, "nineteen": 19}
FOLD_WORDS = {**{word: n for word, n in _ONES.items() if n > 1}, "ten": 10, **_TEENS, **_TENS, "hundred": 100, "thousand": 1000}
_LARGER = rf"(?:{'|'.join(_TENS)})(?:[- ]?(?:{'|'.join(_ONES)}))?|{'|'.join(_TEENS)}"
_FOLD = rf"(?:(?:{_LARGER})[- ]?fold(?!-)|(?:{'|'.join(word for word in FOLD_WORDS if word not in (*_TENS, *_TEENS))})[- ]?fold)"
FOLD = re.compile(_FOLD, re.I)
# Multiples, fractions and orders of magnitude claimed in words are measurements too, in any form of the word: doubled,
# doubling, twice as fast, cut in half, by a third, half the users. Words that only look like one are left alone: a third
# launch, the second half of the year, both halves of a job, double-precision, half-duplex.
MULTIPLE = re.compile(
    r"\b(?:(?:doubl|tripl|quadrupl)(?:ed|es|ing)|halv(?:ed|ing)|(?:double|triple|quadruple)\s+(?:the|its|their|our)"
    r"|twice\s+(?:as|the)|thrice|(?:in|by)\s+half(?!-)|half\s+as"
    r"|(?<!first\s)(?<!second\s)(?<!last\s)(?<!latter\s)(?<!former\s)(?<!other\s)(?<!back\s)(?<!front\s)half\s+(?:the|of)"
    r"|(?:a|one)\s+(?:third|quarter|fifth|tenth)\s+(?:of|less|more|fewer|faster|slower|lower|higher)"
    r"|by\s+(?:a|one)\s+(?:third|quarter|fifth|tenth)|(?:two|three|four)[- ](?:thirds|fifths)|three-quarters"
    rf"|{_FOLD}"
    r"|(?:double|triple)[- ]digits?|(?:five|six|seven|eight|nine|ten)[- ]figures?|orders? of magnitude)\b",
    re.I,
)
# "Six figures" is a sum six digits long, as in "a six-figure salary" or "earns six figures". "The seven figures
# accepted after review" counts figures. Plural, after a word that picks out the things counted or before a verb saying what
# was done to them, it's a count, and no multiple.
FIGURES_PHRASE = re.compile(r"(?:five|six|seven|eight|nine|ten) figures", re.I)
COUNTED_BEFORE = re.compile(r"\b(?:the|these|those|its|their|our|his|her|all|other|which|whose)\s+$", re.I)
COUNTED_AFTER = re.compile(r"\s+(?:[a-z]+ed|are|were|was|is|have|had|that|which|listed|shown|given|held|left|remain)\b")
# A multiple in digits, however it's written: 8x, 2.5×, 3-fold, 3 times faster. It's a measurement of its own, whatever
# counts the fact bank holds, and each form reads as the same multiple.
NUMERIC_MULTIPLE = re.compile(
    r"(?<![\w.,])((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)(?:\s?[x×](?!\w)|[- ]?fold\b"
    r"|\s+times\s+(?:as|the|faster|slower|more|less|fewer|higher|lower|better|greater|larger|smaller|quicker)\b)",
    re.I,
)
# Numbers written as words slip past a check on digits. One to ten are too common in prose to police.
NUMBER_WORD = re.compile(
    r"\b(?:eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|"
    r"sixty|seventy|eighty|ninety|hundreds?|thousands?|millions?|billions?|dozens?)\b",
    re.I,
)


# What a source writes in digits that isn't a measurement. A policy names which of these it sets aside, and each is
# read as blank space of the same length, in this order, on both sides of a check. A date: 2025-03-31, 31 March 2025,
# March 31, 2025. A day with no year, or a run of days: June 12, 12 June, Mar 3-4, 2025. The month is spelled as one,
# since "Margin 12" is no date, and a day isn't an amount: "May 5 million" and "March 3.5%" are read as before. A
# period counted in months before its year: the 9M of "9M 2025" is nine months, not nine million.
# An identifier: an act numbered by its year, such as 2023/1230, a CAS number, such as 7732-18-5, a paper numbered
# within its year, such as COM(2024) 123, or a form named by a number and a letter, such as 20-F. A unit label in
# brackets: "(in thousands of dollars)" says what the figures are in, and its "thousands" counts nothing. A reference
# to a place in a document: Note 4, Lists 2-4, item 6. The word is one that labels a place and is seldom a verb, in
# lowercase only where it never is, and again what follows isn't an amount: "Notes 85,000" and "Section 3 million" are
# read as before. A word whose number is as often written without it, as a form's or a rule's is, isn't one of them:
# set aside with the word and read without it, the same number would count on one side of a check and not the other.
# A year from 1900 to 2100 standing alone, though not one written as money, a percentage, a multiple or with a scale:
# $2050, 2000% and 1950 million are amounts.
MONTH = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?"
YEAR = r"(?:19|20)\d{2}"
_MONTH_NAME = (r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?"
               r"|Nov(?:ember)?|Dec(?:ember)?)\.?")
_NO_AMOUNT = r"(?![\dA-Za-z]|[,.]\d|\s?(?:%|[x×]|(?i:thousand|million|billion|trillion|bn|percent|per\s?cent|pct|times|fold)))"
_LABEL = (r"(?:(?:Item|Note|Section|List|Page|Table|Figure|Exhibit|Annex|Article|Chapter|Part|Appendix|Footnote|Paragraph|Clause)s?"
          r"|item|section|page|table|exhibit|annex|article|chapter|appendix|footnote|paragraph|clause)")
_PLACE = rf"\d{{1,3}}[A-Za-z]?{_NO_AMOUNT}"
NOT_MEASURED: dict[str, re.Pattern[str]] = {
    "date": re.compile(rf"\b{YEAR}-\d{{2}}(?:-\d{{2}})?\b|\b\d{{1,2}} {MONTH} {YEAR}\b|\b{MONTH} \d{{1,2}}, {YEAR}\b"),
    "day": re.compile(rf"\b{_MONTH_NAME} \d{{1,2}}(?:st|nd|rd|th)?(?:\s?[-–]\s?\d{{1,2}}(?:st|nd|rd|th)?)?(?:, {YEAR}\b|{_NO_AMOUNT})"
                      rf"|(?<![\w.,$€£])\d{{1,2}} {_MONTH_NAME}(?![A-Za-z])"),
    "period": re.compile(rf"\b\d{{1,2}}M(?= {YEAR}\b)"),
    "identifier": re.compile(rf"\b{YEAR}/\d{{1,4}}\b|\b\d{{2,7}}-\d{{2}}-\d\b|\b[A-Z]{{1,4}}\({YEAR}\) ?\d{{1,5}}\b"
                             r"|(?<![\w.,$€£-])\d{1,2}-[A-Z]\b"),
    "unit label": re.compile(r"\((?:in )?(?:thousands?|millions?|billions?)(?: of)?(?: [A-Za-z]+)?\)", re.I),
    "reference": re.compile(rf"\b{_LABEL} {_PLACE}(?:(?:\s?[-–]\s?|,? and |, ){_PLACE})*"),
    # A hash, such as a commit's 314e623 or a seal's 3e71b00bc1a6: seven or more hexadecimal characters, letters and
    # digits both, standing alone. Its digits are no figure. A number in scientific notation, 5511e10, is no hash, though
    # one with a power of 100 or more, as a short commit hash 314e623 reads, is.
    "hash": re.compile(r"(?<![\w.])(?!\d+e\d{1,2}(?!\w))(?=[0-9a-f]*[a-f])(?=[0-9a-f]*\d)[0-9a-f]{7,64}(?![\w])"),
    "year": re.compile(r"(?<![\d,.$€£])(?:19\d{2}|20\d{2}|2100)"
                       r"(?![\d%×]|[,.]\d|\s?(?:[KkMBx]|MM|(?i:thousand|million|billion|trillion|bn|times|fold))\b|-fold)"),
}
# An accounting negative: $(103,567) thousand is that number, in thousands. A policy that reads negatives drops the
# brackets, so a currency sign or scale written outside them still belongs to the number. Brackets straight after a
# letter or against other digits, as in note(3) or (3)(4), are left alone: dropped, they would join what they keep apart.
NEGATIVE = re.compile(r"(?<![\w.)])\((\d[\d,]*(?:\.\d+)?)\)(?![\d(]|\.\d)")
# Thousands grouped by spaces, as the SI and many countries write them: 58 000 and 1 250 000 are one number each, where
# commas would stand in English. The first group has one to three digits and every other exactly three, so a year
# never starts one: "2025 100" stays two numbers. A no-break or thin space is a space once text is read as a reader
# sees it. A policy that reads them so writes each space as a comma, keeping every place in the text.
SPACED_THOUSANDS = re.compile(r"(?<![\d,.])\d{1,3}(?: \d{3})+(?!\d|,\d)")

# Figures written so that a check on digits read them by the digits alone, or not at all, so a made-up one passed:
# "x8", "7-figure", "2/3", "$3.000.000". Each is read by what it says (`Policy.forms`), and only where it plainly says
# it: "PCIe x8", "phase 2/3" and "a report with 7 figures" are read as they were. A line of the evidence is read more
# widely than a claim, since it may give the figure in another form (`_other_forms`).
#
# A letter O for a zero, 4O or 1O,OOO. A small one only between digits, since 4o names a model, and 0o755 is a number in octal.
_LETTER_O = re.compile(r"(?:(?<![\w.,-])|(?<=(?<!\w)[xX]))(?<!GPT )(?=[\d,]{1,15}[Oo])(?:[1-9][\dO]{0,2}(?:,[\dO]{3}){1,4}|[1-9](?:\d|O"
                       r"|o(?=\d)){1,15})(?=(?:[KkMBx×]|MM)?(?!\w))")
# Thousands grouped by dots or underscores. A dot before three digits is a decimal as often, so only two groups or more
# are surely thousands, and one is read both ways (`Quantity.also`). Four with no currency sign or code are an address.
_PRICED = rf"(?:(?<=[$€£])|(?<=[$€£][ -])|(?<=\b(?i:{_CODES}|{_OTHER_CODES}))|(?<=\b(?:{_CODES}|{_OTHER_CODES}) ))"
_DOTTED = re.compile(rf"(?:{_PRICED}[1-9]\d{{0,2}}(?:\.\d{{3}}){{2,4}}(?=(?:[KkMB]|MM)?(?!\w))(?!-\d|[.,]\d)"
                     r"|(?<![\w.,$€£-])(?<![$€£] )[1-9]\d{0,2}(?:\.\d{3}){2}(?![\w-]|[.,]\d))")
_UNDERSCORED = re.compile(r"(?<![\w.,])[1-9]\d{0,2}(?:_\d{3})+(?!\w|\.\d)")
_ONE_GROUP = re.compile(r"[1-9]\d{0,2}\.\d{3}")
_ONE_DOT = re.compile(r"\D*" + _ONE_GROUP.pattern)  # The same with its currency, "EUR9.000".
NEAR = 40  # How far before and after such a figure its words are read, for what it says.
REACH = 120  # How far back in its sentence a word of change is looked for.
_BREAK = re.compile(r"[.!?;:](?=\s)|\n\s*(?:[-*•|#]|\n)|\|")  # What ends a sentence, a list's item or a table's cell.
# Words of a change, before or after a figure. They say that "x8" is a multiple and "by 2/3" a share.
_CHANGING = (r"cut|cuts|cutting|reduc(?:e[ds]?|ing|tions?)|rais(?:e[ds]?|ing)|improv(?:e[ds]?|ing|ements?)|scal(?:e[ds]?|ing)|(?:increas"
             r"|decreas)(?:e[ds]?|ing)|accelerat(?:e[ds]?|ing|ion)|multipl(?:y|ied|ies|ying)|gr[eo]w(?:n|s|ing)?|growth|(?:boost|speed|lift|jump"
             r"|climb|gain|lower|expand)(?:s|ed|ing)?|sped|rose|risen|ris(?:es?|ing)|shr[aiu]nk|shrinking|drop(?:s|ped|ping)?|fell|fallen")
_CHANGE = re.compile(rf"\b(?:{_CHANGING})\b", re.I)
_CHANGE_BY = re.compile(rf"\b(?:{_CHANGING}|up|down|sav(?:e[ds]?|ing)|trim(?:s|med)?|slash(?:ed|es)?|shorten(?:ed|s)?|exceed(?:ed|s)?|beat|outsold"
                        r"|outperform(?:ed|s)?|slow(?:ed|s)?|tighten(?:ed|s)?|widen(?:ed|s)?)\b", re.I)
_CHANGED = (r"reductions?|cuts?|drops?|falls?|decreases?|increases?|rises?|gains?|improvements?|savings?|speed-?ups?|growth|returns?")
_COMPARED = (r"less|more|fewer|faster|slower|lower|higher|shorter|smaller|larger|cheaper|quicker|better|greater|longer")
_AS_MUCH = r"as\s+(?:many|much|fast|often|quick\w*|large|big|long|high|low|likely)"
# What a business or a machine has more or less of, so the figure beside it says how much: "Revenue x8", "the build time 2/3".
_RATE = (r"(?:revenue|sales|profits?|income|output|throughput|speed-?up|speed|performance|productivity|efficiency|traffic|growth|capacity|yield|usage"
         r"|adoption|sign-?ups|users)")
_AMOUNT = (rf"(?:{_RATE}|(?:\w+ )?times?|costs?|spend|spending|scrap|waste|downtime|uptime|latency|backlog|churn|rework|defects|errors|failures|bugs|tickets"
           r"|power|energy|effort|overhead|memory|headcount|turnover|delays|outages|incidents|expenses|inventory|emissions|noise|prices?|runtime)")
# What may follow a figure that stands for an amount by itself. A noun there says it counts or measures that: "x8 GPUs", "1/2
# micron", "layer 2/3 switches".
_THEN = re.compile(r"\s*(?:$|[.,;:!?()\]|\"”’]|-[x×]\d|[-–—]\s)|\s+(?:[-–—]\s|(?:in|on|for|with|without|within|over|across|while|and|or|but|at|after"
                   r"|before|since|from|to|through|throughout|during|by|via|using|thanks|when|where|than|versus|vs|compared|against|is|are|was|were"
                   r"|inside|between|under|because|despite|plus|if|which|that|this|last|each|every|so|then|until|overall|year[ -]o[vn]e?r?[ -]year"
                   r"|YoY|\w+[a-z]ly|\w+[ -]wide)\b)", re.I)
# "x8", but not the lanes of a card, "PCIe x8", the name of a processor or a part, "H100 x8", or a count: "x2 monitors",
# "Dean's List x4". A count and a multiple are written the same, so only one that the words beside it say is a multiple is read.
_BY = re.compile(r"(?:(?<![\w.,/\\×-])|(?<=[x×]\d-))(?<!\d )(?P<sign>[xX×])(?P<by>\d{1,3}(?:,\d{3})+|\d{1,4}(?:\.\d+)?)(?![\w/×]|-(?!x\d)|[.,]\d)")
_PROCESSOR = ("86", "64", "32")
_NO_MULTIPLE = re.compile(r"(?:\b(?:PCIe?|PCI[ -]Express|SATA|NVMe|DIMMs?|lanes?|slots?)|(?<!\S)(?![PpXx]\d)[A-Za-z(][\w.-]*\d[\w.-]*)\s*$", re.I)
_COMPARES = re.compile(rf"(?:-[x×]\d+(?:\.\d+)?)?\s+(?:{_COMPARED}|{_AS_MUCH})\b", re.I)
_MULTIPLIES = re.compile(rf"\s+(?:reduction|cut|drop|fall|decrease|increase|rise|gain|improvement|savings|speed-?up|growth|return"
                         rf"|the\s+(?:\w+\s+)?(?:{_AMOUNT}|load|volume|work|size|price|value|weight|rate|staff|data|requests|orders|customers"
                         rf"|leads))\b|\s+{_RATE}(?={_THEN.pattern})", re.I)
_AFTER_RATE = re.compile(rf"(?<![\w-]){_RATE}\s+(?P<moved>(?:(?:is|are|was|were|went)\s+)?(?:up|down|by)\s+)?$", re.I)
_HOW_OFTEN = re.compile(r"\s+(?:hour|dai|night|week|month|quarter|year|annual)ly\b|\s+daily\b", re.I)
_AFTER_CHANGE = re.compile(rf"\b(?:{_CHANGING}|by|up|down)\s+$", re.I)
_SPEEDUP_OF = re.compile(rf"\b(?:{_CHANGED})\s+(?:of|to)\s+$", re.I)
_TO = re.compile(r"\bto\s+$", re.I)
_AMOUNT_OR_IT = re.compile(rf"(?<![\w-])(?:{_AMOUNT}|it|them|that|this)\s+$|[x×]\d+-$", re.I)
_ANY_AMOUNT = re.compile(rf"(?<![\w-]){_AMOUNT}\b", re.I)
# A word before "x8" that says what follows is counted or named, whatever changed: "on x16 DRAM", "with x2 pumps", "lots x2 and x3".
_NAMES_IT = re.compile(r"\b(?:on|with|for|at|from|via|using|in|of|and|or|per|as|an?|the|to)\s+$|\b(?:on|with|for|at|from|via"
                       r"|using)\s+(?:[\w-]+\s+){1,2}$|[(]\s*$", re.I)
# "8-times", and "paid for itself 8 times over". "Tested 8 times over 3 weeks" counts, and so does "a 3-times champion".
_TIMES = re.compile(r"(?<![\w.,-])(?P<times>\d{1,4}(?:\.\d+)?)(?:[-\u2010\u2011]times\b|(?P<over>\s+times\s+over)(?=\s*(?:$|[.,;:)!?\n]|\s(?:in|by"
                    r"|since|while|with)\b)))", re.I)
_REPAID = re.compile(rf"\b(?:paid|pays?|paying|repaid|return\w*|recoup\w*|cover\w*|earn\w*|made|{_CHANGING})\b", re.I)
_TIMES_MORE = re.compile(rf"\s+(?:{_COMPARED}|{_CHANGED}|the|{_AS_MUCH})\b", re.I)
# A sum by its length, "a 7-figure deal". "Drew 7 figures" counts figures, so the plural needs a word for money before it, or
# after it, as in "managed 7 figures in ad spend".
_LONG = re.compile(r"(?:(?<![\w.,-])|(?<=\b(?:mid|low)-)|(?<=\bhigh-))(?P<long>[4-9]|1[0-2])(?:[-\u2010\u2011]figures?\b|\s+figure\b"
                   r"|\s+figures\b(?P<many>))", re.I)
_MONEY_BEFORE = re.compile(r"\b(?:(?P<sure>sav(?:ed|es?|ing)|earn\w*|worth|spen[dt]\w*|low|mid|high)|sav\w+|into|reach\w*|rais\w+|made|making|paid"
                           r"|clos\w+|sold|won|hit|to)\s+(?:(?<=ed )(?:us|them|it|(?:the|our)\s+(?:company|firm|business|team|client|city|state|plant"
                           r"|lab))\s+)?(?:(?:over|about|around|nearly|almost|roughly|just|under|more\s+than|up\s+to|at\s+least|well|into|the|low|mid"
                           r"|high)\s+)*$", re.I)
_LISTED = re.compile(r"\s*(?:and|or|in|for|with|of|,)", re.I)
_IN_A_YEAR = re.compile(r"\s+in\s+(?:(?:its|the|our|my|their|a|one)\s+)?(?:(?:first|second|third|last|under|less\s+than)\s+)*(?:an?\s+"
                        r"|one\s+)?(?:year|months?|quarter|(?:19|20)\d\d|FY|Q[1-4])",
                        re.I)
_IN_MONEY = re.compile(r"\s+in\s+(?:[\w-]+\s+){0,2}?(?:spend|spending|revenue|sales|savings|costs?|budgets?|funding|fees|contracts|ARR|profits?"
                       r"|income|billings|donations|grants|expenses|waste)\b(?!\s+(?!(?:a|per|each|every|for|by|with|from|in|over|across|while|and|at"
                       r"|on|to|since|during|through)\b)\w)", re.I)
_DRAWN = re.compile(r"\b(?:dr[ae]w\w*|plot\w*|chart\w*|design\w*|illustrat\w*|publish\w*|present\w*|annotat\w*|prepar\w*|updat\w*|includ\w*|show\w*"
                    r"|fix\w*)\b", re.I)
# A share, "2/3" or "⅔", where the words say it's one: "cut it by 2/3", "2/3 of the fleet", "a 2/3 cut". Not a length, "about ½
# inch", a day, "delivered by 3/4", a rating, "rated over 4/5", or what's numbered, "layer 2/3 of the network".
_ONE_CHARACTER = "¼½¾⅐⅑⅒⅓⅔⅕⅖⅗⅘⅙⅚⅛⅜⅝⅞"
_SLASHED = re.compile(rf"(?<![\w./⁄$€£-])(?<!\d )(?:(?P<top>\d)\s?(?P<bar>[/⁄])\s?(?P<bottom>\d{{1,2}})(?:(?:rd|th)s?\b)?|(?P<one>[{_ONE_CHARACTER}]))"
                      r"(?![\w/⁄-]|\.\d|[\"”″'])")
_OR_ANOTHER = r"(?:\s*(?:to|or|and|[-–])\s*(?:\d+(?:\.\d+)?(?:\s?[/⁄]\s?\d+)?|[" + _ONE_CHARACTER + r"]))?"
_MEASURED = re.compile(_OR_ANOTHER + r"\s+(?:(?:of\s+)?(?:an?|one)\s+)?(?:(?:hours?|days?|minutes?|seconds?|weeks?|months?|years?(?![ -]o)"
                       r"|inch(?:es)?|miles?|feet|foot|ft|yards?|yds?|[munµ]?m|cm|k?ms?|mils?|thou|(?:kilo|centi|milli|micro|nano)?met(?:er|re)s?"
                       r"|microns?|degrees?|pixels?|px|LSBs?|bits?|bytes?|cups?|points?|steps?|turns?|laps?|octaves?|stops?|notch(?:es)?|marathons?"
                       r"|scale|dozen|percent|percentage|million|billion|part(?:y|ies)|rounds?|graders?|grade|time|tons?|tonnes?|pounds?|lbs?|kgs?|g"
                       r"|mg|ounces?|oz|gallons?|quarts?|pints?|lit(?:er|re)s?|m?L|teaspoons?|tablespoons?|acres?|hectares?|pages?|credits?|bolts?"
                       r"|pipes?|plywood|hp|horsepower|watts?|k?W|volts?|m?V|amps?|m?A|[kMG]?Hz|dB|psi|bar|rpm|sigma|waves?|wavelengths?|FTEs?)\b|°"
                       r"|in\.|in(?=\s*(?:$|[.,;)])|\s+(?:on|of|per|from|at|with|over|and|or|wide|deep|thick|long|high|tall|in)\b))", re.I)
_YEAR_OF = r"\s+of\b(?!\s{4}|\s+(?:19|20)\d\d\b)"  # Not a stretch of a year, "2/3 of 2024", nor one set aside.
_OF_IT = re.compile(r"\s+(?:of\b(?!\s{4}|\s+(?:(?:steady|strong|straight|consecutive|solid|record|revenue|sales|profit)\s+)*(?:growth|profits?"
                    r"|results|losses|(?:19|20)\d\d|fiscal|last|this|next)\b)|"
                    rf"(?:{_COMPARED}|{_CHANGED}|the|as)\b)", re.I)
_NEARLY = r"(?:about|around|roughly|nearly|almost|approximately|just|over|under|only|some)"
_BY_IT = re.compile(rf"\b(?:(?:by|than|least|most|{_NEARLY})\s+)(?:{_NEARLY}\s+)*$", re.I)
_BY_SO_MUCH = re.compile(rf"\bby\s+(?:(?:up\s+to|as\s+much\s+as|an\s+average\s+of|(?:more|less|better)\s+than|close\s+to|at\s+least|at\s+most"
                         rf"|{_NEARLY}|well|fully|a)\s+)*[~≈]?\s?$", re.I)
_WHILE = re.compile(rf"\b(?:for|in|within|over|last|past|next|first|final|after|every|each)\s+(?:the\s+)?(?:(?:last|past|next|first"
                    rf"|final)\s+)?(?:{_NEARLY}\s+)*$", re.I)
_NUMBERED = re.compile(r"\b(?:phase|tier|level|type|class|stage|version|page|part|step|gen|generation|group|category|grade|season|section|question"
                       r"|module|lesson|chapter|unit|sprint|week|day|round|milestone|layer|wave|track|line|lane|zone|gate|port|volume|year|shift"
                       r"|building|bay|cell|batch|lot|figure|table|item|site|channel|stream|Python|ROS|SIL|ASIL)s?\s+$", re.I)
# The word before a share of something: a verb, "automated 2/3 of the tests", or one that joins, "on 2/3 of the fleet". A noun
# there is as often what's numbered.
_VERB_BEFORE = re.compile(r"(?:^|[^\w\s]|\b(?!(?:building|wing|ring|bearing|string|housing|drawing|spring|ceiling|filing|reading|meeting|offering"
                          r"|listing|bed|shed|feed|seed|landing|need|speed)\s)[a-z]+(?:ed|ing)|\b(?:to|in|for|at|on|by|with|of|from|across|than|over"
                          r"|under|about|around|roughly|nearly|almost|only|just|some|least|most|approximately|and|or|but|that|while|now|then|an?|the"
                          r"|this|its|cuts?|wrote|written|writes?|runs?|ran|made|makes?|builds?|built|leads?|led|wins?|won|holds?|held|takes?|took"
                          r"|taken|keeps?|kept|saw|sees|sold|sells|drives?|drove|gr[eo]ws?|got|gets|gave|gives|covers?|owns?|uses?|handles?|spends?"
                          r"|spent|sent|did|does|lost|found|puts?|met|left|rebuilt|rewrote|redid|oversaw|bought|brought|caught|read|set|shut|split"
                          r"|chose|hit|fed|paid|beat|is|are|was|were|has|had|have|needs?|saves?|produces?|represents?|reach(?:es)?|contains?"
                          r"|includes?|requires?|replaces?|removes?|completes?|costs?|taught|it|them))\s*$", re.I)
_NAMED_BEFORE = re.compile(r"(?<=\s)(?:[A-Z][\w.+#-]*|\w*[A-Z]{2,}\w*)\s+$")  # A name: "Physics 1/2", "ROS 1/2".
_DAY_BEFORE = re.compile(r"\b(?:on|from|since|until|till|by|before|after|start\w*|begin\w*|due|effective)\s+$", re.I)
# A day: "available by 1/5", "cut scrap and shipped by 2/3". One amount is enough for a change, so after another it's a day
# too: "cut scrap 10% by 2/3", "grew the team to 12 by 2/3".
_DATED = (r"(?:deliver|ship|finish|complet|start|submit|launch|clos|install|releas|deploy|approv|sign|relocat|mov|join|begin)(?:e|ed|es|s|ped|ping"
          r"|ing)?|began|done|due|ready|live|available|online|out|over|running")
_BY_A_DAY = re.compile(rf"(?<!time to )\b(?:{_DATED})\s+$|(?:\band|\bthen|,|;)\s+(?:\w+\s+)?(?:{_DATED})\b[^,;]*$|[$€£]|(?<!\w)\d", re.I)
_RATED = re.compile(r"\b(?:rat(?:ed|ings?)|scor\w+|averag\w+|stars?|satisfaction|reviews?|NPS|CSAT|grades?)\b", re.I)
_AFTER_AMOUNT = re.compile(rf"(?<![\w-]){_AMOUNT}\s+(?:to\s+)?(?:{_NEARLY}\s+)*[~≈]?\s?$", re.I)
# What moved by itself, with nothing between: "scrap is down 2/3", "sales rose 3/4 in a year", "scrap dropped to 1/3".
_MOVED = re.compile(rf"(?<![\w-]){_AMOUNT}\s+(?:\w+\s+)?(?:(?:is|are|was|were|went)\s+(?:up|down)|fell|rose|grew|dropped|jumped|climbed"
                    rf"|shrank)\s+(?:to\s+)?(?:{_NEARLY}\s+)*[~≈]?\s?$", re.I)
# A plan, whose day comes last: "finish the scrap cut by 3/4", "improve onboarding by 3/4".
_PLANNED = re.compile(r"\s*(?:[-*•]\s+)?(?:to\s+)?(?:finish|complete|ship|deliver|launch|start|submit|begin|improve|reduce|raise|increase|decrease"
                      r"|boost|grow|scale|lower|lift|expand|speed|save)\s", re.I)
_AFTER_LESS = re.compile(r"\b(?:cuts?|cutting|took|taken|takes|sliced|shaved|trimmed|knocked|slashed)\s+$", re.I)
_WON = re.compile(r"\b(?:won|passed|met|hit|lost|wins?)\s+$", re.I)
_THINGS = re.compile(r"\s+(?:of\s+)?(?!rounds)[a-z]{3,}s\b")
# How the evidence may give the same: a fraction in words, "2 of 3", and a multiple in a word or as how often. It's read more
# widely than a claim is, since it's only looked in for the figure a claim gives.
_PARTS = {"half": 2, "third": 3, "quarter": 4, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10}
_SMALL = {**_ONES, "ten": 10}
_WORDED = re.compile(rf"\b(?P<of>a|{'|'.join(_ONES)}|\d)[- ](?P<part>{'|'.join(_PARTS)}|halve)(?P<more>s?)\b(?![-'’])", re.I)
_COUNTED_OF = re.compile(rf"(?<![\w.,/])(?P<top>\d|(?!one )(?:{'|'.join(_SMALL)})\b|one(?= out )) (?P<out>out )?of (?:every |the |its |our "
                         rf"|their )?(?P<bottom>\d{{1,2}}|(?:{'|'.join(_SMALL)})\b)(?![\w/-]|[.,]\d)", re.I)
_IN_EVERY = re.compile(rf"(?:(?<![^\n.;:])\s*|\b{_NEARLY}\s+)(?P<top>\d|(?:{'|'.join(_SMALL)})\b) in (?:every )?(?P<bottom>\d{{1,2}}"
                       rf"|(?:{'|'.join(_SMALL)})\b)(?![\w/-]|[.,]\d)", re.I)
_ANY_SLASHED = re.compile(r"(?<![\w.,/⁄])(\d)\s?[/⁄]\s?(\d{1,2})(?:(?:rd|th)s?\b)?(?![\w/⁄]|\.\d)")
# Half of a thing or by half, and not half an hour, half past nine or the first half of the year.
_HALF = re.compile(r"\b(?:halv(?:ed|es|ing)\b|(?:(?:in|by)\s+(?:a\s+)?"
                   r"|(?<!first\s)(?<!second\s)(?<!last\s)(?<!latter\s)(?<!former\s)(?<!other\s)(?<!back\s)(?<!front\s))half\b(?P<of>\s+(?:of|the|its"
                   r"|our|their|as)\b)?)", re.I)
_BY_HALF = re.compile(r"(?:in|by)\s", re.I)
# What makes a part a stretch of time or a time of day: "a quarter past nine", "three quarters running", "half the day".
_STRETCH = re.compile(r"\s+(?:(?:past|to)\s+(?:\d|noon|midnight|" + "|".join((*_SMALL, "eleven", "twelve")) + r")\b|running\b|in\s+a\s+row\b"
                      r"|straight\b|on\s+end\b|ago\b|later\b|earl(?:y|ier)\b|late\b|(?:of\s+)?(?:the\s+|a\s+)?(?:day|night|week|month|year|decade"
                      r"|season|shift|game|morning|afternoon|century|(?:19|20)\d\d)\b)", re.I)
_BY_CHANGE = re.compile(rf"\b(?:{_CHANGING}|up|down)\b[^.;:!?\n]*$", re.I)
_IN_A_WORD = re.compile(r"\b(?:(?P<two>doubl(?:ed|es|e|ing)|twice|halv(?:ed|es|ing))|(?P<three>tripl(?:ed|es|e|ing)|thrice)|(?P<four>quadrupl(?:ed|es"
                        r"|e|ing)))\b", re.I)
_N_TIMES = re.compile(rf"(?<![\w.,])(?P<n>\d{{1,4}}(?:\.\d+)?|(?:{_LARGER}|{'|'.join(_SMALL)}|hundred)\b)[- ]times\b", re.I)
# "x8" wherever it stands for no lane, slot or thing counted: "speedup: x8".
_COUNTED_THINGS = re.compile(rf"\s*(?:lanes?|slots?|links?|cards?|risers?|interfaces?|connectors?|modules?|architectures?|processors?)\b"
                             rf"|\s+(?!(?:{_CHANGED}|{_AMOUNT}|across|versus|plus|less|this|its|was|is|has)\b)(?:[a-z]{{2,}}s|[A-Z]{{2,}}s?)\b")
_SUM_SAID = re.compile(rf"(?<![\w.,])(?P<n>\d{{1,2}}|(?:{'|'.join(_SMALL)})\b)[- \u2010\u2011](?:figures?\b|digits?\b(?!\s+(?:\w+\s+)?(?:codes?"
                       rf"|numbers?|ids?|pins?|parts?|serials?|"
                       r"accounts?|zips?|phones?|displays?|precision|accuracy|years?|keys?|passwords?|SKUs?|counters?)\b))", re.I)
# A sum with its currency after it, or its amount in words: "a 2.4 million dollar deal", "2M USD".
_SUM_AFTER = re.compile(rf"(?<![\w.,])(?P<digits>\d[\d,]*(?:\.\d+)?|(?:{'|'.join(FOLD_WORDS)})\b|one\b)(?:[ -]?(?P<scale>thousand|million|billion|bn"
                        rf"|k|m|b)\b)?[ -]?(?:US[ -]|U\.S\. )?(?:dollars?|euros?|francs?|yen|pounds?(?!\s+(?:of|per)\b)|{_CODES}"
                        rf"|{_OTHER_CODES})\b", re.I)
_CODE_BEFORE = re.compile(rf"(?<![A-Za-z])(?:(?:{_CODES}|{_OTHER_CODES})\s?|(?i:{_CODES}|{_OTHER_CODES})|¥\s?)(?=\d)")
_ANY_DOTTED = re.compile(r"(?<!\d)[1-9]\d{0,2}(?:\.\d{3}){2,}(?!\d)")
_MAY_HAVE_ONE = re.compile(rf"\d[Oo._]\d|\d[Oo]|[$€£xX×]-?\d|\d\s?[/⁄]|[{_ONE_CHARACTER}]|fold\b|figures?\b|times\b|[A-Za-z]{{3}} ?\d", re.I)
# "Weekly 1:1s" are meetings of two, and measure nothing.
ONE_TO_ONES = re.compile(r"(?<![\w.,:/$€£-])1:1['’]?s\b")


def _in_digits(text: str) -> str:
    """The text with a letter O that stands for a zero, and a dot or an underscore that groups thousands, written as a
    zero or a comma. Each takes the place of one character, so every place in the text still holds."""
    text = _LETTER_O.sub(lambda m: m.group(0).replace("O", "0").replace("o", "0"), text)
    text = _DOTTED.sub(lambda m: m.group(0).replace(".", ","), text)
    return _UNDERSCORED.sub(lambda m: m.group(0).replace("_", ","), text)


def _sentence(text: str, at: int, reach: int) -> str:
    """The words of a figure's own sentence that stand before it, no more than so many characters of them."""
    before = text[max(0, at - reach):at]
    return before[max((m.end() for m in _BREAK.finditer(before)), default=0):].lstrip(" \t\r\n-–*•#>\"'“‘(")


def _is_share(text: str, m: re.Match[str]) -> bool:
    """Whether the words around a fraction say it's a share of something, or how much something changed."""
    start, end = m.span()
    after, before = text[end:end + NEAR], _sentence(text, start, REACH)
    near = before[-NEAR:]
    if _MEASURED.match(after) or _NUMBERED.search(near):
        return False
    a_day = m.group("bar") == "/"  # "⅔" and "2⁄3" are never one.
    if _COMPARES.match(after):
        return not _NAMED_BEFORE.search(near)
    if _VERB_BEFORE.search(near) and not (_BY_SO_MUCH.search(near) and re.match(r"\s+of\s+an?\b", after, re.I)):  # "By 1/2 of a tooth".
        if re.match(_YEAR_OF, after) or re.match(rf"\s+(?:{_CHANGED})\b", after, re.I):
            return True
        if re.match(r"\s+the\b", after, re.I):
            return not (a_day and _DAY_BEFORE.search(near))
    if _AFTER_LESS.search(near) and re.match(r"\s+off\b", after, re.I) or _WON.search(near) and _THINGS.match(after):
        return True
    if not _THEN.match(after):
        return False
    if by := _BY_SO_MUCH.search(near):
        if not a_day:
            return True
        said = before[:len(before) - len(near) + by.start()]
        changed = max((m.end() for m in _CHANGE_BY.finditer(said)), default=0)
        since = said[changed:]
        return bool(changed) and not (_BY_A_DAY.search(since) or re.match(r"\s+over\b", since, re.I) or _PLANNED.match(said))  # "Cut over by 2/3".
    if _RATED.search(before):
        return False
    amount = _AFTER_AMOUNT.search(near)
    return bool(_MOVED.search(near) or amount and _CHANGE_BY.search(before[:len(before) - len(near) + amount.start()]))


def _is_multiple(text: str, m: re.Match[str]) -> bool:
    """Whether the words around an "x8" say it's how many times more."""
    before, after = _sentence(text, m.start(), REACH), text[m.end():m.end() + NEAR]
    near = before[-NEAR:]
    if Decimal(m.group("by").replace(",", "")) <= 1 or _NO_MULTIPLE.search(near):
        return False
    if _HOW_OFTEN.match(after):  # "Lifted x3 weekly".
        return False
    plain = m.group("sign") != "X" and m.group("by") not in _PROCESSOR  # And no name: "X5", "x64".
    if _COMPARES.match(after):
        return m.group("sign") != "X"
    if plain and _MULTIPLIES.match(after):
        return True
    if not _THEN.match(after):
        return False
    changed = _CHANGE.search(before)
    if rate := _AFTER_RATE.search(near):
        return plain or bool(changed or rate.group("moved"))
    if not plain:
        return False
    if _AFTER_CHANGE.search(near) or _SPEEDUP_OF.search(near) or changed and _TO.search(near) and _ANY_AMOUNT.search(before):
        return True
    # After any other word a small one is as often how often: "raised funds x2". So it's to be an amount's, or "it".
    return bool(changed) and not _NAMES_IT.search(near) and (int(float(m.group("by").replace(",", ""))) > 4 or bool(_AMOUNT_OR_IT.search(near)))


def _is_sum(text: str, m: re.Match[str]) -> bool:
    """Whether "7 figures" is a sum of money, and not seven drawings. "A 7-figure deal" always is."""
    if m.group("many") is None:
        return True
    before = _sentence(text, m.start(), NEAR)
    if _DRAWN.search(before):
        return False
    if _IN_MONEY.match(text, m.end(), m.end() + 2 * NEAR):
        return True
    if (money := _MONEY_BEFORE.search(before)) is None:
        return False
    return not _LISTED.match(text, m.end()) or bool(money.group("sure") and _IN_A_YEAR.match(text, m.end()))


# One figure read by what it says: where it stands, its value as `Quantity.value` has it, its digits if it's a multiple,
# and what else holds it, as `Quantity.also`.
_Form = tuple[int, int, str, str, tuple[str, ...]]


def _times_forms(text: str) -> Iterator[_Form]:
    """Each "8-times" and "8 times over" of a text that says how much something changed. Its 8 is a number too, as the 8
    of 8x is."""
    for m in _TIMES.finditer(text):
        before = _sentence(text, m.start(), NEAR)
        if (_REPAID if m.group("over") else _CHANGE).search(before) or _TIMES_MORE.match(text, m.end(), m.end() + NEAR):
            yield m.start(), m.end(), f"{value(m.group('times'))}x", m.group("times"), (f"x{value(m.group('times'))}",)


def _part_forms(text: str) -> Iterator[_Form]:
    """Each "x8", "2/3" and "7-figure" of a text, whose own digits say nothing by themselves."""
    for m in _BY.finditer(text):
        if _is_multiple(text, m):
            yield m.start(), m.end(), f"{value(m.group('by'))}x", m.group("by"), (f"x{value(m.group('by'))}",)
    for m in _SLASHED.finditer(text):
        top, _, bottom = (unicodedata.normalize("NFKD", m.group("one")) if m.group("one") else f"{m.group('top')}⁄{m.group('bottom')}").partition("⁄")
        if 0 < int(top) < int(bottom) <= 10 and _is_share(text, m):
            yield m.start(), m.end(), f"{top}/{bottom}", "", (f"{top}/{bottom}", *_as_percents(int(top), int(bottom)))
    for m in _LONG.finditer(text):
        if _is_sum(text, m):
            yield m.start(), m.end(), f"{m.group('long')}-figure", "", (f"{m.group('long')}-figure",)


def _as_percents(top: int, bottom: int) -> tuple[str, ...]:
    """The percentages a share is written as, rounded or cut short: 2/3 is 67%, 66%, 66.7% and so on, and 3/4 only 75%."""
    share = Decimal(100 * top) / Decimal(bottom)
    return tuple(dict.fromkeys(f"{value(format(share.quantize(Decimal(1).scaleb(-places), rounding=how), 'f'))}%"
                               for places in range(3) for how in (ROUND_HALF_UP, ROUND_FLOOR)))


def _small(word: str) -> int:
    """A number of one to a hundred in digits or in words: 8, "eight" or "twenty-five"."""
    word = word.lower()
    if word.isdigit():
        return int(word)
    return _SMALL.get(word) or _folds(f"{word}fold")


def _shares_given(text: str) -> Iterator[str]:
    """Each share evidence gives, however it's put: "2/3", "two thirds", "2 of 3", "nine in ten", "half the users"."""
    for m in _ANY_SLASHED.finditer(text):
        yield f"{m.group(1)}/{m.group(2)}"
    for m in _SLASHED.finditer(text):
        if m.group("one"):
            yield unicodedata.normalize("NFKD", m.group("one")).replace("⁄", "/")
    for pattern in (_COUNTED_OF, _IN_EVERY):
        for m in pattern.finditer(text):
            if pattern is _COUNTED_OF or not _MEASURED.match(text, m.end(), m.end() + NEAR):  # "Nine in ten days".
                yield f"{_small(m.group('top'))}/{_small(m.group('bottom'))}"
    for m in _WORDED.finditer(text):
        of, part = m.group("of").lower(), m.group("part").lower()
        top, bottom = int(of) if of.isdigit() else _ONES.get(of, 1), _PARTS.get(part, 2)
        before, after = _sentence(text, m.start(), NEAR), text[m.end():m.end() + NEAR]
        if not 0 < top < bottom or _MEASURED.match(after) or _STRETCH.match(after) or (top == 1) == bool(m.group("more")):
            continue
        said = bool(_OF_IT.match(after) or _BY_IT.search(before) and not (part == "quarter" and _WHILE.search(before)))
        # A bare one may be an ordinal, "a third vendor", or a stretch of the year, so it's to end what changed: "fell a third".
        ends = bool(_BY_CHANGE.search(before) and _THEN.match(after)) and not (part == "quarter" and _WHILE.search(before))
        if said or ends or top > 1 and part != "quarter" or "-" in m.group(0):
            yield f"{top}/{bottom}"
    for m in _HALF.finditer(text):
        ends_at = m.start("of") if m.group("of") else m.end()
        if ((m.group("of") or m.group(0).lower().startswith("halv") or _BY_HALF.match(m.group(0)))
                and not _MEASURED.match(text, ends_at, ends_at + NEAR) and not _STRETCH.match(text, ends_at, ends_at + NEAR)):
            yield "1/2"


def _sums_given(text: str) -> Iterator[str]:
    """The length of each sum of money evidence gives: "7-figure" from $2.4M, "2M USD", "a two million dollar deal" or "seven figures"."""
    for m in _SUM_SAID.finditer(text):
        yield f"{_small(m.group('n'))}-figure"
    amounts = [value(m.group("digits"), m.group("word") or m.group("letter") or m.group("cash") or "") for m in NUMBER.finditer(text) if m.group("money")]
    for m in _SUM_AFTER.finditer(text):
        digits = m.group("digits")
        amounts.append(value(digits if digits[0].isdigit() else str({**FOLD_WORDS, "one": 1}[digits.lower()]), m.group("scale") or ""))
    for amount in amounts:
        yield f"{len(amount.partition('.')[0].lstrip('0'))}-figure"


def _other_forms(known: str) -> frozenset[str]:
    """What evidence gives that only a figure `Policy.forms` reads is held by (`Quantity.also`): its numbers however
    they're written, "3000000" from $3.000.000, and its percentages, "40%"; a share, "2/3", from "two thirds" or "2 of
    3"; a multiple, "x2", from "doubled" or "2 times"; and the length of a sum, "7-figure", from $2.4M. They're kept
    apart from what evidence held before, so a line with no such figure gets the verdict it always got."""
    text = _read_widely(known)
    found = {*_shares_given(text), *_sums_given(text), *(f"{n}%" for n in _percents(text)), *_numbers(text)}
    for m in _IN_A_WORD.finditer(text):
        found.add("x2" if m.group("two") else "x3" if m.group("three") else "x4")
    for m in _N_TIMES.finditer(text):
        found.add(f"x{value(m.group('n')) if m.group('n')[0].isdigit() else _small(m.group('n'))}")
    found |= {f"x{of[:-1]}" for of in _multiples(text) if of[0].isdigit()}
    found |= {f"x{value(m.group('by'))}" for m in _BY.finditer(text)
              if not _NO_MULTIPLE.search(text[max(0, m.start() - NEAR):m.start()]) and not _COUNTED_THINGS.match(text, m.end(), m.end() + NEAR)}
    # And each as a claim is read, so a line is always held by itself: only lines that may have one are read again. What a
    # source writes with one dot before three digits is its decimal, which `_numbers` has: it holds no other.
    again = "\n".join(line for line in known.split("\n") if _MAY_HAVE_ONE.search(line))
    found |= {other for q in quantities(again) for other in q.also if not _ONE_DOT.fullmatch(q.text)}
    return frozenset(found)


def _read_widely(known: str) -> str:
    """Evidence with thousands grouped by dots or underscores, a letter O for a zero and a currency code before its
    digits written plainly, so a claim that writes one so is held by it. A space comes before dotted thousands wherever they
    stand, so ones written against a letter, as v1.200.300 is, are read too."""
    text = _ANY_DOTTED.sub(lambda m: f" {m.group(0).replace('.', ',')}", _in_digits(known))
    return _CODE_BEFORE.sub(" $", text)


def value(digits: str, scale: str = "") -> str:
    """A number as one canonical string: 1,500,000 and 1.5M are both 1500000, and 4.0 is 4."""
    digits = digits.replace(",", "")
    try:
        number = Decimal(digits).scaleb(SCALE.get(scale.lower(), 0) if scale else 0)
    except InvalidOperation:
        return digits
    text = format(number, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _digits(text: str) -> str:
    """The text as its digits are read: written plainly, and those of "x8", "2/3" and "7-figure" left out."""
    text = _in_digits(text)
    return _without(text, list(_part_forms(text)))


def _without(text: str, forms: list[_Form]) -> str:
    """The text with each of these blanked to the same length."""
    pieces, last = [], 0
    for start, end, *_ in sorted(forms):
        pieces += [text[last:start], " " * (end - start)]
        last = end
    return "".join([*pieces, text[last:]])


def numbers(text: str) -> set[str]:
    """The numbers a text states, percentages aside: a number the sources have only as a percentage counts nothing."""
    return _numbers(_digits(text), NUMBER)


def _numbers(text: str, pattern: re.Pattern[str] = _NO_CODE) -> set[str]:
    return {value(m.group("digits"), m.group("word") or m.group("letter") or m.group("cash") or "")
            for m in pattern.finditer(PERCENT.sub(" ", text))}


def percents(text: str) -> set[str]:
    return _percents(_in_digits(text))


def _percents(text: str) -> set[str]:
    return {value(m.group(1)) for m in PERCENT.finditer(text)}


def spelled(text: str) -> set[str]:
    """Numbers written as words, apart from a scale word that follows digits, which is part of that number."""
    return _spelled(_in_digits(text), NUMBER)


def _spelled(text: str, pattern: re.Pattern[str] = _NO_CODE) -> set[str]:
    return {match.group(0).lower() for match in NUMBER_WORD.finditer(pattern.sub(" ", text))}


def word_multiples(text: str) -> list[re.Match[str]]:
    """Each multiple, fraction or order of magnitude claimed in words, as `MULTIPLE` finds them, less a count of
    figures that only reads like the idiom for a sum, as in "the seven figures accepted"."""
    return [m for m in MULTIPLE.finditer(text)
            if not (FIGURES_PHRASE.fullmatch(m.group(0)) and (COUNTED_BEFORE.search(text, 0, m.start())
                                                               or COUNTED_AFTER.match(text, m.end())))]


def _folds(phrase: str) -> int:
    """The number in a multiple that `FOLD` finds: 10 in "tenfold", and 25 in "twenty-fivefold"."""
    words = re.sub(r"[- ]?fold$", "", phrase.lower())
    tens = next((ten for ten in _TENS if words.startswith(ten)), "")
    ones = words[len(tens):].strip("- ")
    return _TENS[tens] + _ONES.get(ones, 0) if tens else FOLD_WORDS[words]


def multiple_value(phrase: str) -> str:
    """How a multiple claimed in words is compared: "tenfold" as 10x, the form a multiple in digits takes, and any other
    phrase as written, in lowercase."""
    if FOLD.fullmatch(phrase):
        return f"{_folds(phrase)}x"
    # "Half the URLs" and "half of the URLs" claim the same share.
    return "half of" if re.fullmatch(r"half\s+(?:the|of)", phrase, re.I) else " ".join(phrase.lower().split())


def multiples(text: str) -> set[str]:
    """The multiples a text claims, in words or in digits, as the checks compare them, with each share, such as "2/3",
    and each sum said by its length, "7-figure"."""
    text = _in_digits(text)
    return _multiples(text) | {form[2] for found in (_times_forms, _part_forms) for form in found(text)}


def _multiples(text: str) -> set[str]:
    return ({multiple_value(m.group(0)) for m in word_multiples(text)}
            | {f"{value(m.group(1))}x" for m in NUMERIC_MULTIPLE.finditer(text)})


@dataclass(frozen=True)
class Policy:
    """How closely the evidence has to state a figure for it to support a claim.

    The default asks for the same value at the same scale, which is right where a person wrote the evidence for this
    purpose: $3M isn't the 3 a fact bank measured. Evidence that was written for something else states its unit once,
    in a table's heading, and rounds as it pleases. For that, `rounded` accepts a figure the evidence gives more
    exactly, and `shifts` lists the powers of ten its figures may be off by because their unit is said elsewhere.
    `bare_percent` accepts a percentage the evidence gives as a plain number, as a column headed "%" does.

    A figure is matched at another scale only when it's written to at least `figures` digits. A lone 2 would otherwise
    be supported by any 1,757 the evidence holds, read as thousands and rounded.

    `set_aside` names the kinds in `NOT_MEASURED` that aren't read as numbers at all, in the text judged and in its
    evidence alike. `negatives` reads an accounting negative, (103,567), as the number in its brackets. `wide` reads
    scale the ways `NUMBER_WIDE` and `RANGE` describe, again on both sides: a currency code counts as a currency sign,
    a scale word may be plural, and the first figure of a range takes the scale or percent sign written after the
    second. `spaced_thousands` reads thousands grouped by spaces as one number, as `SPACED_THOUSANDS` describes, again
    on both sides: 58 000 is 58,000. It's for text a person typed, such as notes quoting a source, and not for text
    taken from a PDF, whose columns of figures are often a space apart. `cents` reads a figure in cents, as `CENTS`
    describes, as that amount in whole units, again on both sides: 62 cents is $0.62, and a source's 30 cents holds a
    claim's $0.30. It's matched at its own scale only, whatever `shifts` allows, and never as a figure written in whole
    units: 62 cents is no $62, and no $620,000. A bare 62 may be in cents by a unit stated once elsewhere, as a table
    headed "cents" states it, so it holds 62 cents and 62 cents holds it, at that scale too (`readings`).

    `forms` reads a figure by what it says where its digits alone don't: a multiple written "x8", "8-times" or "8 times
    over"; a share, "2/3" or "⅔", and a sum by its length, "7-figure", both of the kind "multiple"; thousands grouped by
    dots, "$3.000.000", or underscores; and a letter O for a zero, "4O". A multiple, a share or a sum is read only where the
    words beside it say a change, a share or an amount: "x8 GPUs", "3/4 of an inch", "layer 2/3 of the network", "available by
    2/3" and "drew 7 figures" are read by their digits, as they were. The evidence holds one if it gives that figure in
    any form: "two thirds", 67% and "2 of 3" all give 2/3. Nothing is worked out, so "8 of 12" doesn't. One dot before
    three digits, "7.000 hours", is read both ways, and held by either. A figure written in none of these ways is held by
    what held it before: evidence that says "x8" is none for "8x". It's off in `MEASURED`: on a page or in a table,
    "1/2" and "x 8" are as often a date, a page number or a layout."""
    rounded: bool = False
    shifts: tuple[int, ...] = (0,)
    bare_percent: bool = False
    figures: int = 3
    set_aside: tuple[str, ...] = ()
    negatives: bool = False
    wide: bool = False
    spaced_thousands: bool = False
    cents: bool = False
    forms: bool = True


# The same value at the same scale, with every figure read as written. What every caller gets unless it asks otherwise.
EXACT = Policy()
# For evidence a person didn't write as a list of facts, such as a filing whose tables are in thousands. Dates, years
# and the rest of `NOT_MEASURED` are set aside, accounting negatives are read, and scale is read widely.
MEASURED = Policy(rounded=True, shifts=(0, 3, 6, 9, -3, -6, -9), bare_percent=True, set_aside=tuple(NOT_MEASURED), negatives=True,
                  wide=True, cents=True, forms=False)


def not_measured(text: str, policy: Policy = MEASURED) -> list[tuple[str, int, int]]:
    """What a policy doesn't read as written, as (kind, start, end) in the order it stands, text[start:end] being it.
    The kind is one of `NOT_MEASURED`, read as blank space, or "negative" for an accounting negative, read as the number
    in its brackets. Under `EXACT` there is nothing."""
    found = []
    for kind, pattern in NOT_MEASURED.items():
        if kind in policy.set_aside:
            def blank(m: re.Match[str], kind: str = kind) -> str:
                found.append((kind, m.start(), m.end()))
                return " " * (m.end() - m.start())
            # Blanked to the same length in one pass, so no later kind reads what this one took.
            text = pattern.sub(blank, text)
    if policy.negatives:
        found += [("negative", m.start(), m.end()) for m in NEGATIVE.finditer(text)]
    return sorted(found, key=lambda span: (span[1], span[2]))


def _as_measured(text: str, policy: Policy) -> tuple[str, list[int], set[int]]:
    """The text as a policy reads it, for each character of that the place it had in the text, with one more place at
    the end, and the places of the brackets it dropped. What's set aside is blanked to the same length, and a
    negative's brackets are dropped."""
    spans = not_measured(text, policy)
    if not spans:
        return text, list(range(len(text) + 1)), set()
    pieces: list[str] = []
    places: list[int] = []
    brackets: set[int] = set()
    last = 0
    for kind, start, end in spans:
        pieces.append(text[last:start])
        places += range(last, start)
        if kind == "negative":
            pieces.append(text[start + 1:end - 1])
            places += range(start + 1, end - 1)
            brackets |= {start, end - 1}
        else:
            pieces.append(" " * (end - start))
            places += range(start, end)
        last = end
    pieces.append(text[last:])
    places += [*range(last, len(text)), len(text)]
    return "".join(pieces), places, brackets


@dataclass(frozen=True)
class Quantity:
    """One number as a text states it, and where."""
    # "percent", "number", "spelled" (a number written as a word) or "multiple" (8x, or one claimed in words).
    kind: str
    # The form the checks compare. For a number or a percentage, what `value` gives: 1.5M and 1,500,000 are both
    # "1500000". For a spelled-out number, the word. For a multiple, "8x" or the phrase, in lowercase.
    value: str
    # The words as the text has them, and where: text[start:end].
    text: str
    start: int
    end: int
    # The number itself, for the kinds that have one, and the power of ten its last written digit stands for:
    # 551.1 is to the tenth (-1), and $440.1M is to the hundred thousand (5).
    amount: Decimal | None = None
    exponent: int = 0
    # How many digits it's written to, leading zeros aside: 551.1 has 4, 0.55 has 2 and a lone 2 has 1.
    figures: int = 0
    # For a number read bare with a scale letter after a space, as in 212 K, that letter in capitals: `SPACED_LETTER`
    # says why it isn't read as a scale and still isn't supported by the bare number. Its text then runs to the letter.
    spaced: str = ""
    # For a number in cents, read so under a policy that reads them (`CENTS`): its text then runs to the word or sign.
    cents: bool = False
    # For a number, whether it's written with a currency sign or code of its own, as $62 is, and with a scale of its
    # own, as 62M and 62 million are.
    money: bool = False
    scaled: bool = False
    # What else holds it, besides its value, under a policy that reads `forms`: for "7.000", its other reading, "7000";
    # for "$3.000.000", "3000000" however the evidence writes it; for "x2", the "x2" that evidence saying "doubled"
    # gives; and for "2/3", itself and the percentages it's written as, "67%". See `Evidence.forms`.
    also: tuple[str, ...] = ()

    def form(self) -> str:
        """How a finding names it: its value, and for a number like 212 K, the letter after it, or for 62 cents, "cents"."""
        if self.cents:
            return f"{self.value} cents"
        return f"{self.value} {self.spaced}" if self.spaced else self.value

    def plain(self) -> bool:
        """Whether a number is written bare: no currency sign, scale, letter after a space or cents of its own, so that
        its unit, if it has one, is stated elsewhere."""
        return self.kind == "number" and not (self.money or self.scaled or self.spaced or self.cents)

    def whole(self) -> tuple[str, Decimal, int] | None:
        """A number in cents in whole units, as (value, amount, exponent): 62 cents is ("0.62", 0.62, -2). None for
        any other quantity."""
        if not self.cents or self.amount is None:
            return None
        amount = self.amount.scaleb(-2)
        return value(format(amount, "f")), amount, self.exponent - 2


def _blanked(pattern: re.Pattern[str], text: str) -> tuple[str, list[int]]:
    """The text with each match replaced by one space, as `pattern.sub(" ", text)` gives it, and for each character
    of the result the place it had in the text. One more place is given at the end, for a match that runs to it."""
    pieces: list[str] = []
    places: list[int] = []
    last = 0
    for match in pattern.finditer(text):
        pieces += [text[last:match.start()], " "]
        places += [*range(last, match.start()), match.start()]
        last = match.end()
    pieces.append(text[last:])
    places += [*range(last, len(text)), len(text)]
    return "".join(pieces), places


def _amount(digits: str, scale: str = "") -> tuple[Decimal | None, int, int]:
    """A number's value, the power of ten of its last written digit, and how many digits it's written to. For digits
    that aren't a number, (None, 0, 0)."""
    digits = digits.replace(",", "")
    power = SCALE.get(scale.lower(), 0) if scale else 0
    try:
        amount = Decimal(digits).scaleb(power)
    except InvalidOperation:
        return None, 0, 0
    return amount, power - (len(digits.split(".")[1]) if "." in digits else 0), len(digits.replace(".", "").lstrip("0"))


def quantities(text: str, policy: Policy = EXACT) -> list[Quantity]:
    """Every number a text states, of each kind the checks know, in the order they stand. `numbers`, `percents` and
    `spelled` are views of this: the same patterns, read the same way, with each one's place kept. Under a policy that
    sets figures aside, the text is read as `not_measured` says, and each quantity keeps its place in the text given.
    Under one that reads scale widely, a range is read first, each of its figures at the scale written once. Under one
    that reads thousands grouped by spaces, 58 000 is one number, and its text is as written. Under one that reads
    `forms`, as the exact policy does, "2/3" and "7-figure" are one figure each, and their digits none."""
    read, outer, brackets = _as_measured(text, policy)
    if policy.spaced_thousands:
        read = SPACED_THOUSANDS.sub(lambda m: m.group(0).replace(" ", ","), read)
    parts: list[_Form] = []
    written = whole = read  # As written, and with the digits of "2/3" and its like still there.
    if policy.forms:
        whole = read = _in_digits(read)
        parts = list(_part_forms(read))
        read = _without(read, parts)
    number = NUMBER_WIDE if policy.wide else NUMBER if policy.forms else _NO_CODE

    def within(first: int, last: int) -> tuple[int, int]:
        """Where a stretch of what was read, from its first character to its last, stands in the text. A negative's
        brackets, dropped to read it, are part of it again."""
        start, end = outer[first], outer[last] + 1
        return start - (start - 1 in brackets), end + (end in brackets)

    def respelled(m: re.Match[str], first: int, last: int) -> bool:
        """Whether a number is written in one of the ways only `forms` reads."""
        return policy.forms and (written[first:last + 1] != whole[first:last + 1] or len(m.groupdict().get("money") or "") > 1)

    def place(m: re.Match[str], inner: list[int] | None = None) -> tuple[int, int]:
        """Where a match in what was read stands in the text, through the places of a blanked copy if it was one."""
        return within(m.start(), m.end() - 1) if inner is None else within(inner[m.start()], inner[m.end() - 1])

    found = []
    for first, last, said, digits, held in (*parts, *(_times_forms(whole) if policy.forms else ())):
        start, end = within(first, last - 1)
        found.append(Quantity("multiple", said, text[start:end], start, end, *_amount(digits), also=held))
    if policy.wide:
        for m in RANGE.finditer(read):
            scale = m.group("word") or m.group("letter") or m.group("cash") or ""
            # The second figure starts at its own currency sign, if it has one.
            second = m.start("second" if m.group("second") else "b")
            for digits, first, last in ((m.group("a"), m.start(), m.end("a") - 1), (m.group("b"), second, m.end() - 1)):
                start, end = within(first, last)
                if m.group("percent"):
                    found.append(Quantity("percent", value(digits), text[start:end], start, end, *_amount(digits)))
                else:
                    found.append(Quantity("number", value(digits, scale), text[start:end], start, end, *_amount(digits, scale),
                                          money=bool(m.group("money") or m.group("second")), scaled=True))
        # Blanked to the same length, so nothing below reads a range's figures again and every place still holds.
        read = RANGE.sub(lambda m: " " * len(m.group(0)), read)
    for m in PERCENT.finditer(read):
        start, end = place(m)
        found.append(Quantity("percent", value(m.group(1)), text[start:end], start, end, *_amount(m.group(1)),
                              also=(f"{value(m.group(1))}%",) if respelled(m, m.start(), m.end() - 1) else ()))
    without_percents, places = _blanked(PERCENT, read)
    for m in number.finditer(without_percents):
        scale = m.group("word") or m.group("letter") or m.group("cash") or ""
        plain = not (scale or m.group("money"))
        cents = CENTS.match(without_percents, m.end()) if plain and policy.cents else None
        after = SPACED_LETTER.match(without_percents, m.end()) if plain and not cents else None
        last = (after or cents or m).end() - 1
        start, end = within(places[m.start()], places[last])
        also: tuple[str, ...] = (value(m.group("digits"), scale),) if respelled(m, places[m.start()], places[last]) else ()
        if policy.forms and not scale and _ONE_GROUP.fullmatch(m.group("digits")):
            also = (*also, m.group("digits").replace(".", ""))
        found.append(Quantity("number", value(m.group("digits"), scale), text[start:end], start, end,
                              *_amount(m.group("digits"), scale), spaced=after.group(1).upper() if after else "",
                              cents=bool(cents), money=bool(m.group("money")), scaled=bool(scale),
                              also=also))
    # The "twenty" of "twenty-fold" is no number of its own.
    without_folds = FOLD.sub(lambda m: " " * len(m.group(0)) if _folds(m.group(0)) > 10 else m.group(0), read) if policy.forms else read
    without_numbers, places = _blanked(number, without_folds)
    for m in NUMBER_WORD.finditer(without_numbers):
        start, end = place(m, places)
        found.append(Quantity("spelled", m.group(0).lower(), text[start:end], start, end))
    for m in word_multiples(read):
        start, end = place(m)
        folds = _folds(m.group(0)) if FOLD.fullmatch(m.group(0)) else 0
        found.append(Quantity("multiple", multiple_value(m.group(0)), text[start:end], start, end,
                              *(_amount(str(folds)) if folds else (None, 0, 0)), also=(f"x{folds}",) if policy.forms and folds > 10 else ()))
    for m in NUMERIC_MULTIPLE.finditer(read):
        start, end = place(m)
        found.append(Quantity("multiple", f"{value(m.group(1))}x", text[start:end], start, end, *_amount(m.group(1)),
                              also=(f"x{value(m.group(1))}",) if respelled(m, m.start(), m.end() - 1) else ()))
    return sorted(found, key=lambda q: (q.start, q.end, q.kind))


@dataclass(frozen=True)
class Evidence:
    """What a text states, read once so that many claims can be judged against it."""
    numbers: frozenset[str]
    percents: frozenset[str]
    spelled: frozenset[str]
    multiples: frozenset[str]
    # The same numbers and percentages as amounts, in order of size, for a policy that allows more than an exact match.
    number_amounts: tuple[Decimal, ...] = ()
    percent_amounts: tuple[Decimal, ...] = ()
    # Numbers written with a scale letter after a space, as `Quantity.form` names them: "212 K".
    spaced: frozenset[str] = frozenset()
    # Under a policy that reads cents, the figures in cents, in whole units: 62 cents is "0.62". They're held apart
    # from `numbers`, whose figures may be shifted in scale and written in whole units, as $62 is. And the numbers
    # written bare (`Quantity.plain`), which a figure in cents may be in a unit stated elsewhere.
    cents: frozenset[str] = frozenset()
    cents_amounts: tuple[Decimal, ...] = ()
    bare: frozenset[str] = frozenset()
    bare_amounts: tuple[Decimal, ...] = ()
    # Under a policy that reads `forms`, what the text gives in any form, which `Quantity.also` is looked for in.
    forms: frozenset[str] = frozenset()


def spaced_forms(text: str) -> frozenset[str]:
    """The numbers a text writes with a scale letter after a space, as `Quantity.form` names them: "300 K"."""
    read = PERCENT.sub(" ", text)
    return frozenset(f"{value(m.group('digits'))} {after.group(1).upper()}" for m in _NO_CODE.finditer(read)
                     if not (m.group("word") or m.group("letter") or m.group("cash") or m.group("money"))
                     and (after := SPACED_LETTER.match(read, m.end())))


def evidence(known: str, amounts_too: bool = True, policy: Policy = EXACT) -> Evidence:
    """The numbers a known text holds, read the way a draft's are. The exact policy compares them as written and
    never looks at the amounts, so the check leaves those out when that's the policy it was given. What a policy sets
    aside is set aside here too, so a date in the evidence supports no number, and scale is read as widely as the
    policy reads it. Judge a text by the policy its evidence was read with. Under one that reads `forms`, what
    the text gives in any form is held besides, for a figure written in one (`Evidence.forms`)."""
    if policy.forms:
        return replace(evidence(known, amounts_too, replace(policy, forms=False)), forms=_other_forms(known))
    if policy.set_aside or policy.negatives or policy.wide or policy.spaced_thousands or policy.cents:
        return evidence_in(quantities(known, policy))
    read = quantities(known, policy) if amounts_too else []

    def amounts(kind: str) -> tuple[Decimal, ...]:
        return tuple(sorted({q.amount for q in read if q.kind == kind and q.amount is not None}))

    return Evidence(
        frozenset(_numbers(known)), frozenset(_percents(known)), frozenset(_spelled(known)),
        frozenset(_multiples(known)),
        amounts("number"), amounts("percent"), spaced_forms(known))


def evidence_in(found: list[Quantity]) -> Evidence:
    """What `evidence` holds of a text whose quantities, read under a policy other than the exact one, are these. A
    figure in cents is held in whole units, apart from the other numbers."""
    def held(kind: str, cents: bool = False) -> list[Quantity]:
        return [q for q in found if q.kind == kind and q.cents == cents]

    def amounts(read: list[Quantity]) -> tuple[Decimal, ...]:
        return tuple(sorted({q.amount for q in read if q.amount is not None}))

    wholes = [whole for q in held("number", cents=True) if (whole := q.whole()) is not None]
    bare = [q for q in found if q.plain()]
    return Evidence(frozenset(q.value for q in held("number")), frozenset(q.value for q in held("percent")),
                    frozenset(q.value for q in held("spelled")), frozenset(q.value for q in held("multiple")),
                    amounts(held("number")), amounts(held("percent")), frozenset(q.form() for q in found if q.spaced),
                    frozenset(w[0] for w in wholes), tuple(sorted({w[1] for w in wholes})),
                    frozenset(q.value for q in bare), amounts(bare))


# Where evidence holds each kind of figure a claim may be read as (`readings`), as written and as amounts.
WRITTEN = {"number": "numbers", "percent": "percents", "cents": "cents", "bare": "bare"}


# One way a figure may be held: the kind of figure looked for, the amount, the power of ten of its last written digit,
# and the shifts of scale tried.
Reading = tuple[str, Decimal, int, tuple[int, ...]]


def readings(claim: Quantity, policy: Policy) -> list[Reading]:
    """Each way evidence read with a policy may hold a number or percentage, as (kind, amount, exponent, shifts): the
    amount, and the power of ten of its last written digit, to look for among the evidence's figures of that kind
    (`WRITTEN`) at each shift of scale given. A percentage is looked for as a percentage, and with `bare_percent` as a
    number. A number is looked for among the numbers, at the shifts its length allows, and, written with no scale of
    its own, in whole units among the figures in cents: $0.30 is 30 cents. A bare one is looked for in cents too, as a
    unit stated elsewhere may make it: a bare 62 is 62 cents. A figure in cents is looked for in whole units among the
    numbers and the figures in cents, and as written among the bare numbers, at its own scale only."""
    amount, exponent = claim.amount, claim.exponent
    if amount is None:
        return []
    if claim.kind == "percent":
        as_percent: list[Reading] = [("percent", amount, exponent, (0,))]
        return as_percent + ([("number", amount, exponent, (0,))] if policy.bare_percent else [])
    if claim.kind != "number":
        return []
    if claim.cents:
        whole, places = amount.scaleb(-2), exponent - 2
        return [("number", whole, places, (0,)), ("cents", whole, places, (0,)), ("bare", amount, exponent, (0,))]
    power = SCALE[claim.spaced.lower()] if claim.spaced else 0
    shifts = policy.shifts if claim.figures >= policy.figures else tuple(shift for shift in policy.shifts if shift == 0)
    found: list[Reading] = [("number", amount.scaleb(power), exponent + power, shifts)]
    if not (claim.scaled or claim.spaced):
        found.append(("cents", amount, exponent, (0,)))
        if not claim.money:
            found.append(("cents", amount.scaleb(-2), exponent - 2, (0,)))
    return found


def _holds(held: tuple[Decimal, ...], amount: Decimal, exponent: int, rounded: bool, shifts: tuple[int, ...]) -> bool:
    """Whether a sorted run of amounts holds one that is the claim's, at any of the scales allowed: the same value,
    or with `rounded`, one that rounds to it at the precision the claim is written to."""
    slack = Decimal(5).scaleb(exponent - 1) if rounded else Decimal(0)
    for shift in shifts:
        low, high = (amount - slack).scaleb(-shift), (amount + slack).scaleb(-shift)
        first, last = 0, len(held)
        while first < last:  # The first amount that isn't below `low`.
            middle = (first + last) // 2
            if held[middle] < low:
                first = middle + 1
            else:
                last = middle
        if first < len(held) and held[first] <= high:
            return True
    return False


def _supported(claim: Quantity, known: Evidence, policy: Policy) -> bool:
    if any(other in known.forms for other in claim.also):
        return True
    if claim.kind == "percent":
        if claim.value in known.percents:
            return True
        if policy == EXACT or claim.amount is None:
            return False
        # A percentage has no unit to be stated elsewhere, so no shift of scale is tried.
        return any(_holds(getattr(known, f"{kind}_amounts"), amount, exponent, policy.rounded, shifts)
                   for kind, amount, exponent, shifts in readings(claim, policy))
    if claim.kind == "number":
        # A number like 212 K is supported by the same writing, or by the evidence holding it at that scale. A number
        # in cents is held only as `readings` reads it: 62 cents is $0.62, never $62.
        if not claim.cents and ((value(claim.value, claim.spaced) if claim.spaced else claim.value) in known.numbers
                                or claim.form() in known.spaced):
            return True
        ways = readings(claim, policy)
        if any(0 in shifts and value(format(amount, "f")) in getattr(known, WRITTEN[kind]) for kind, amount, _, shifts in ways):
            return True
        if policy == EXACT:
            return False
        return any(_holds(getattr(known, f"{kind}_amounts"), amount, exponent, policy.rounded, shifts)
                   for kind, amount, exponent, shifts in ways)
    # A spelled-out number and a multiple are matched as written, whatever the policy.
    return claim.value in (known.spelled if claim.kind == "spelled" else known.multiples)


def holds(known: Evidence, claim: Quantity, policy: Policy = EXACT) -> bool:
    """Whether evidence, read with this policy, supports one quantity `quantities` read with it. A caller that wants
    to know which of several texts states a figure, and not only whether one does, asks each."""
    return _supported(claim, known, policy)


def rounds(known: Evidence, claim: Quantity) -> Decimal | None:
    """The figure the evidence gives more exactly that a number or percentage rounds, at the same scale and to the
    precision the claim is written to, as 7.4% rounds 7.36% and $38M rounds $37.6 million: the nearest such figure, or
    None. Nothing is shifted in scale. Evidence read with `amounts_too` off, under the exact policy, holds no amounts,
    so it never has one. A caller decides whether a rounded figure is support; this only finds the figure. A figure in
    cents, or one the evidence gives in cents, is read as `readings` reads it, so the figure found may be in whole
    units: 30 cents rounds the 0.304 of 30.4 cents, and $30 rounds none of it."""
    if claim.spaced:
        return None
    for kind, amount, exponent, _ in readings(claim, EXACT):  # The exact policy: no shift, and a percentage as one.
        held = getattr(known, f"{kind}_amounts")
        slack = Decimal(5).scaleb(exponent - 1)
        first, last = 0, len(held)
        while first < last:  # The first amount that isn't below the lowest that rounds to the claim.
            middle = (first + last) // 2
            if held[middle] < amount - slack:
                first = middle + 1
            else:
                last = middle
        near = []
        while first < len(held) and held[first] <= amount + slack:
            near.append(held[first])
            first += 1
        if near:
            return min(near, key=lambda given: abs(given - amount))
    return None


def number_findings(body: str, known: str | Evidence, policy: Policy = EXACT) -> list[Finding]:
    """Each number, percentage, spelled-out number and multiple in body that the known text doesn't hold, in the order
    they stand. `known` is the evidence as text, or as `evidence` read it when many bodies are judged against it. The
    ones of "weekly 1:1s" (`ONE_TO_ONES`) are no figures of the body's."""
    held = known if isinstance(known, Evidence) else evidence(known, amounts_too=policy != EXACT, policy=policy)
    meetings = {at for m in ONE_TO_ONES.finditer(body) for at in range(*m.span())}
    return [Finding("numbers", q.kind, q.form(), q.text, q.start, q.end)
            for q in quantities(body, policy) if not _supported(q, held, policy)
            and q.start not in meetings]


def number_errors(label: str, body: str, known: str | Evidence, where: str, policy: Policy = EXACT) -> list[str]:
    """Numbers, percentages, spelled-out numbers and multiples in body that the known text doesn't hold. `where` ends
    each message, saying what they're missing from, such as "not in the fact bank"."""
    found = number_findings(body, known, policy)

    def values(kind: str) -> list[str]:
        return sorted({finding.value for finding in found if finding.kind == kind})

    errors = []
    invented_pct = values("percent")
    if invented_pct:
        errors.append(f"{label} has percentages {where}: {', '.join(p + '%' for p in invented_pct)}")
    invented = values("number")
    if invented:
        errors.append(f"{label} has numbers {where}: {', '.join(invented)}")
    # Both sides are read the same way. The "million" of "$1.5 million" is part of that number in the sources as it
    # is in a draft, so it doesn't approve "five million" of anything.
    words = values("spelled")
    if words:
        errors.append(f"{label} spells out numbers {where}: {', '.join(words)}. Write numbers as digits, as measured.")
    multiples = values("multiple")
    if multiples:
        errors.append(f"{label} claims a multiple {where}: {', '.join(multiples)}. Give the measured number instead.")
    return errors
