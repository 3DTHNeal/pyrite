"""Numbers stay as measured. Every number, percentage, multiple and spelled-out number in a draft must be one the
sources state, with the same value and scale. Nothing is worked out: 42 s to 9 s doesn't approve "79%".

`number_errors` gives the verdict as sentences and `number_findings` gives it as data, each finding with its place in
the text. Both take a `Policy`. The default, `EXACT`, is the rule above. `MEASURED` is for evidence nobody wrote as a
list of facts, such as a filing whose tables state their unit once in a heading: it accepts a figure the evidence
gives more exactly or at another scale, and still nothing is worked out. It also sets aside what such evidence writes in
digits without measuring anything, such as dates, years and act numbers, reads an accounting negative, (103,567), as
its number, and reads scale as widely as such evidence writes it: EUR 2.4m, $40-50M, 27 thousands. `not_measured` says
what a policy sets aside, and where. The default also reads a number written in a way that can't be anything else as
that number: USD900K, $3.000.000 and 4O, as `Policy.forms` describes. A policy may also read thousands grouped by
spaces, 58 000, as one number, and a figure in cents, 62 cents, as the same amount in whole units, $0.62, and as nothing
else: not $62, and not $620,000 at another scale."""
import re
from dataclasses import dataclass, fields, replace
from decimal import Decimal, InvalidOperation
from typing import Any

from .findings import Finding

# A number keeps its scale: $3M isn't the 3 the fact bank measured, and 212K tests aren't 212. Each reads as its value,
# so 1.5M and 1,500,000 are the same number. A scale word counts in any case and after a space: 3 Million, 3 bn.
# A lowercase m, or a letter after a space, is a scale only after a currency sign, as in $3m, $3 MM or $3 mil: on its own
# 30m is as often minutes, 5 mil a film thickness and 300 K a temperature.
# A number may start at its decimal point, as in .83 seconds.
_NUMBER = (
    r"(?:(?P<money>[$€£]{code})\s?|(?<![\w.]))(?P<digits>\d[\d,]*(?:\.\d+)?|\.\d+)"
    r"(?:\s?(?P<word>(?i:thousand|million|billion|trillion|bn))\b|(?P<letter>K|k|M|MM|B)\b"
    r"|(?(money)\s?(?P<cash>(?i:mm|mil|mn|k|m|b))\b|(?!)))?"
)
NUMBER = re.compile(_NUMBER.replace("{code}", ""))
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
# Multiples, fractions and orders of magnitude claimed in words are measurements too, in any form of the word: doubled,
# doubling, twice as fast, cut in half, by a third, half the users. Words that only look like one are left alone: a third
# launch, the second half of the year, both halves of a job, double-precision, half-duplex.
MULTIPLE = re.compile(
    r"\b(?:(?:doubl|tripl|quadrupl)(?:ed|es|ing)|halv(?:ed|ing)|(?:double|triple|quadruple)\s+(?:the|its|their|our)"
    r"|twice\s+(?:as|the)|thrice|(?:in|by)\s+half(?!-)|half\s+as"
    r"|(?<!first\s)(?<!second\s)(?<!last\s)(?<!latter\s)(?<!former\s)(?<!other\s)(?<!back\s)(?<!front\s)half\s+(?:the|of)"
    r"|(?:a|one)\s+(?:third|quarter|fifth|tenth)\s+(?:of|less|more|fewer|faster|slower|lower|higher)"
    r"|by\s+(?:a|one)\s+(?:third|quarter|fifth|tenth)|(?:two|three|four)[- ](?:thirds|fifths)|three-quarters"
    r"|(?:two|three|four|five|six|seven|eight|nine|ten|hundred|thousand)[- ]?fold"
    r"|(?:double|triple)[- ]digits?|(?:five|six|seven|eight|nine|ten)[- ]figures?|orders? of magnitude)\b",
    re.I,
)
# A multiple in words with a number in it is that number, so "tenfold" is the 10x a source writes in digits and
# "two-fold" is 2x, on either side of a check.
FOLD_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
              "hundred": 100, "thousand": 1000}
FOLD = re.compile(rf"({'|'.join(FOLD_WORDS)})[- ]?fold", re.I)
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

# Numbers `Policy.forms` reads, each written in a way that can't be anything else. A currency code against its digits,
# USD900K or usd900k. A code that's also a word or a part's name, or a size as in EUR42, needs a scale or grouped digits.
_CODES, _OTHER_CODES = "USD|GBP|RMB|CNY|JPY|HKD|KRW|AUD", "EUR|CHF|ILS|CAD|INR|NIS|SGD|SEK|NZD|NOK|DKK|PLN|CZK|MXN|BRL|ZAR|TWD|THB|AED"
_SCALED = r"\d[\d,.]*(?:(?i:k|mm?|mil|mn|bn?)\b|\s?(?i:thousand|million|billion|trillion)\b)"
_CODE = (rf"(?<!\w)(?:(?i:{_CODES})(?=\d[\d,.]*\d|{_SCALED})"
         rf"|(?i:{_OTHER_CODES})(?=\d{{1,3}}(?:[,.]\d{{3}})+(?!\d)|{_SCALED}))")
CODED = re.compile(_NUMBER.replace("{code}", f"|{_CODE}"))
# A letter O for a zero, 4O or 1O,OOO. A small one only between digits, since 4o names a model, as "the 4O model" does.
# "1o1" is a meeting of two, 18O an isotope and 3O2 a molecule.
LETTER_O = re.compile(r"(?<![\w.,-])(?<!GPT )(?!4O[ -](?:models?|mini)\b|1[Oo]1\b|1[678]O\b|[13]O2\b)(?=[\d,]{1,15}[Oo])"
                      r"(?:[1-9][\dO]{0,2}(?:,[\dO]{3}){1,4}|[1-9](?:\d|O|o(?=\d)){1,15})(?=(?:[KkMBx×]|MM)?(?!\w))")
# Thousands grouped by dots or underscores, after a currency sign or code or before a noun: $3.000.000, 7_000 hours. Two
# groups with no such thing beside them may be a version, and four an address.
GROUPED = re.compile(rf"(?:(?P<money>[$€£]|(?<!\w)(?i:{_CODES}|{_OTHER_CODES})) ?|(?<![\w.,$€£-])(?<![$€£] ))"
                     r"[1-9]\d{0,2}(?:(?:\.\d{3}){2,3}|(?:_\d{3})+)(?!\w|[.,]\d)")
# One dot before three digits, $7.000 or 7.000 hours, is a decimal as often, so a claim's is read both ways (`Quantity.also`).
ONE_GROUP = re.compile(r"[1-9]\d{0,2}\.\d{3}")
_NOUN = re.compile(r"\s(?!(?:and|but|for|from|with|within|into|onto|the|this|that|was|were|are|has|had|have|which|while|when|then|than|per|via|over"
                   r"|under|after|before|since|until|during)\b)[a-z]{3,}")
_MORE = re.compile(r"\.\d|\s(?:inch(?:es)?|seconds?|volts?|amps?|watts?|ohms?|degrees?|milli\w*)\b")  # More digits, or what a decimal is of.
_MAY_BE_ONE = re.compile(rf"\d,?[Oo]|\d_\d{{3}}|\d\.\d{{3}}\.\d{{3}}|(?i:{_CODES}|{_OTHER_CODES}) ?\d|\dm ")
# How evidence may give such an amount besides: its code a space away, EUR 2.4m, or after it, 2.4m EUR or 2.4m euros.
_CODE_APART = re.compile(rf"(?<!\w)((?i:{_CODES}|{_OTHER_CODES})) (?=\d[\d,.]* ?(?:m|mn|mil|b)\b)")
_CODE_AFTER = re.compile(rf"(?<=\d)m(?= (?i:{_CODES}|{_OTHER_CODES}|dollars|euros|pounds)\b)")
# "Weekly 1:1s" are meetings of two, and measure nothing.
ONE_TO_ONES = re.compile(r"(?<![\w.,:/$€£-])1:1['’]?s\b")


def in_digits(text: str, anywhere: bool = False) -> str:
    """The text with a letter O that stands for a zero, and a dot or an underscore that groups thousands, written as a
    zero or a comma. Each takes the place of one character, so every place in the text still holds. With `anywhere`, as
    evidence is read, grouped digits need no currency sign or noun beside them, and an amount's code may stand apart."""
    def grouped(m: re.Match[str]) -> str:
        sure = m.group("money") or m.group(0).count(".") < 3 and (anywhere or _NOUN.match(text, m.end()))
        return re.sub(r"[._]", ",", m.group(0)) if sure else m.group(0)

    text = LETTER_O.sub(lambda m: m.group(0).replace("O", "0").replace("o", "0"), text)
    text = GROUPED.sub(grouped, text)
    return _CODE_AFTER.sub("M", _CODE_APART.sub(r" \1", text)) if anywhere else text


def value(digits: str, scale: str = "") -> str:
    """A number as one canonical string: 1,500,000 and 1.5M are both 1500000, and 4.0 is 4."""
    digits = digits.replace(",", "")
    try:
        number = Decimal(digits).scaleb(SCALE.get(scale.lower(), 0) if scale else 0)
    except InvalidOperation:
        return digits
    text = format(number, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def numbers(text: str) -> set[str]:
    """The numbers a text states, percentages aside: a number the sources have only as a percentage counts nothing."""
    return {value(m.group("digits"), m.group("word") or m.group("letter") or m.group("cash") or "")
            for m in NUMBER.finditer(PERCENT.sub(" ", text))}


def percents(text: str) -> set[str]:
    return {value(m.group(1)) for m in PERCENT.finditer(text)}


def spelled(text: str) -> set[str]:
    """Numbers written as words, apart from a scale word that follows digits, which is part of that number."""
    return {match.group(0).lower() for match in NUMBER_WORD.finditer(NUMBER.sub(" ", text))}


def word_multiples(text: str) -> list[re.Match[str]]:
    """Each multiple, fraction or order of magnitude claimed in words, as `MULTIPLE` finds them, less a count of
    figures that only reads like the idiom for a sum, as in "the seven figures accepted"."""
    return [m for m in MULTIPLE.finditer(text)
            if not (FIGURES_PHRASE.fullmatch(m.group(0)) and (COUNTED_BEFORE.search(text, 0, m.start())
                                                               or COUNTED_AFTER.match(text, m.end())))]


def multiple_value(phrase: str) -> str:
    """How a multiple claimed in words is compared: "tenfold" as 10x, the form a multiple in digits takes, and any other
    phrase as written, in lowercase."""
    fold = FOLD.fullmatch(phrase)
    if fold:
        return f"{FOLD_WORDS[fold.group(1).lower()]}x"
    # "Half the URLs" and "half of the URLs" claim the same share.
    return "half of" if re.fullmatch(r"half\s+(?:the|of)", phrase, re.I) else " ".join(phrase.lower().split())


def multiples(text: str) -> set[str]:
    """The multiples a text claims, in words or in digits, as the checks compare them."""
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

    `forms` reads a number written in a way that can't be anything else as that number: an amount with its currency code
    against it, USD900K; thousands grouped by dots or underscores, $3.000.000 or 7_000 hours; and a letter O for a zero,
    4O. One dot before three digits, 7.000 hours, is read both ways, and held by either. Evidence that writes one of
    these holds it as well as what it held. It's off in `MEASURED`, whose pages and tables give such shapes by accident."""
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
    # For a number with one dot before three digits, 7.000 hours, its other reading, "7000", under a policy that reads `forms`.
    also: str = ""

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
    `forms`, as the exact policy does, USD900K, 7_000 hours and 4O are numbers too, which the views read as digits alone."""
    read, outer, brackets = _as_measured(in_digits(text) if policy.forms else text, policy)
    if policy.spaced_thousands:
        read = SPACED_THOUSANDS.sub(lambda m: m.group(0).replace(" ", ","), read)
    number = NUMBER_WIDE if policy.wide else CODED if policy.forms else NUMBER

    def within(first: int, last: int) -> tuple[int, int]:
        """Where a stretch of what was read, from its first character to its last, stands in the text. A negative's
        brackets, dropped to read it, are part of it again."""
        start, end = outer[first], outer[last] + 1
        return start - (start - 1 in brackets), end + (end in brackets)

    def place(m: re.Match[str], inner: list[int] | None = None) -> tuple[int, int]:
        """Where a match in what was read stands in the text, through the places of a blanked copy if it was one."""
        return within(m.start(), m.end() - 1) if inner is None else within(inner[m.start()], inner[m.end() - 1])

    found = []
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
        found.append(Quantity("percent", value(m.group(1)), text[start:end], start, end, *_amount(m.group(1))))
    without_percents, places = _blanked(PERCENT, read)
    for m in number.finditer(without_percents):
        scale = m.group("word") or m.group("letter") or m.group("cash") or ""
        plain = not (scale or m.group("money"))
        cents = CENTS.match(without_percents, m.end()) if plain and policy.cents else None
        after = SPACED_LETTER.match(without_percents, m.end()) if plain and not cents else None
        last = (after or cents or m).end() - 1
        start, end = within(places[m.start()], places[last])
        two_ways = (policy.forms and not scale and ONE_GROUP.fullmatch(m.group("digits")) and not _MORE.match(without_percents, m.end())
                    and (m.group("money") or _NOUN.match(without_percents, m.end())))
        found.append(Quantity("number", value(m.group("digits"), scale), text[start:end], start, end,
                              *_amount(m.group("digits"), scale), spaced=after.group(1).upper() if after else "",
                              cents=bool(cents), money=bool(m.group("money")), scaled=bool(scale),
                              also=m.group("digits").replace(".", "") if two_ways else ""))
    without_numbers, places = _blanked(number, read)
    for m in NUMBER_WORD.finditer(without_numbers):
        start, end = place(m, places)
        found.append(Quantity("spelled", m.group(0).lower(), text[start:end], start, end))
    for m in word_multiples(read):
        start, end = place(m)
        fold = FOLD.fullmatch(m.group(0))
        found.append(Quantity("multiple", multiple_value(m.group(0)), text[start:end], start, end,
                              *(_amount(str(FOLD_WORDS[fold.group(1).lower()])) if fold else (None, 0, 0))))
    for m in NUMERIC_MULTIPLE.finditer(read):
        start, end = place(m)
        found.append(Quantity("multiple", f"{value(m.group(1))}x", text[start:end], start, end, *_amount(m.group(1))))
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


def spaced_forms(text: str) -> frozenset[str]:
    """The numbers a text writes with a scale letter after a space, as `Quantity.form` names them: "300 K"."""
    read = PERCENT.sub(" ", text)
    return frozenset(f"{value(m.group('digits'))} {after.group(1).upper()}" for m in NUMBER.finditer(read)
                     if not (m.group("word") or m.group("letter") or m.group("cash") or m.group("money"))
                     and (after := SPACED_LETTER.match(read, m.end())))


def evidence(known: str, amounts_too: bool = True, policy: Policy = EXACT) -> Evidence:
    """The numbers a known text holds, read the way a draft's are. The exact policy compares them as written and
    never looks at the amounts, so the check leaves those out when that's the policy it was given. What a policy sets
    aside is set aside here too, so a date in the evidence supports no number, and scale is read as widely as the
    policy reads it. Judge a text by the policy its evidence was read with. Under one that reads `forms`, what the text
    writes in one of them is held besides what the text holds without."""
    if policy.forms:
        plain = evidence(known, amounts_too, replace(policy, forms=False))
        if not _MAY_BE_ONE.search(known):
            return plain
        also = evidence_in([q if amounts_too else replace(q, amount=None) for q in quantities(in_digits(known, anywhere=True), policy)])
        both: dict[str, Any] = {}
        for name in (field.name for field in fields(Evidence)):
            ours, theirs = getattr(plain, name), getattr(also, name)
            both[name] = ours | theirs if isinstance(ours, frozenset) else tuple(sorted({*ours, *theirs}))
        return Evidence(**both)
    if policy.set_aside or policy.negatives or policy.wide or policy.spaced_thousands or policy.cents:
        return evidence_in(quantities(known, policy))
    read = quantities(known, policy) if amounts_too else []

    def amounts(kind: str) -> tuple[Decimal, ...]:
        return tuple(sorted({q.amount for q in read if q.kind == kind and q.amount is not None}))

    return Evidence(
        frozenset(numbers(known)), frozenset(percents(known)), frozenset(spelled(known)),
        frozenset(multiples(known)),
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
        if claim.also and claim.also in known.numbers:
            return True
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
    ones of "weekly 1:1s" are no figures of the body's."""
    held = known if isinstance(known, Evidence) else evidence(known, amounts_too=policy != EXACT, policy=policy)
    meetings = {at for m in ONE_TO_ONES.finditer(body) for at in range(*m.span())}
    return [Finding("numbers", q.kind, q.form(), q.text, q.start, q.end)
            for q in quantities(body, policy) if not _supported(q, held, policy) and q.start not in meetings]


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
