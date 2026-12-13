"""When a posting stops taking applications, and what to settle before applying.

Job boards have no closing-date field, so this reads the posting's own words ("accepted at
least until November 8, 2026", "expected to close on November 16th, 2026") and the
**Deadline:** line of the job's notes.md. The notes win, since they were written by reading
the whole posting, or by you after checking. Notes also say what could rule an
application out (residency, a missing core skill, a stale date): a **Check before
applying:** line, a "Before you apply" section, or any line that says to do something
before applying. Posting text is data, so all of this is shown as text and never acted on.

A deadline is firm unless it's worded as a floor. "Accepted at least until November 8" says the
posting stays up that long, not that it comes down then, so once that date passes the job may
close any day but hasn't closed. Only a firm deadline that has passed makes a job a pass.
"""
import re
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import nearby, score

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_ISO = re.compile(r"\b(20\d\d)-(\d{2})-(\d{2})\b")
_MONTH_FIRST = re.compile(rf"\b{_MONTH}\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(20\d\d)\b", re.I)
_DAY_FIRST = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH},?\s+(20\d\d)\b", re.I)
# 11/30/2026 as US boards write it, 30/11/2026 or 30-11-2026 as most of the world does, and 30.11.2026, which is always
# day first. Where either number could be the month, `day_first` decides, and one that can't be is read the other way.
_NUMBERED = re.compile(r"\b(\d{1,2})([/.-])(\d{1,2})\2(20\d\d)\b")
# What says a posting writes 02/04/2027 for 2 April: pay in euros or pounds, when its place doesn't say.
_DAY_FIRST_MONEY = re.compile(r"[€£]|\b(?:EUR|GBP)\b")
# Places abroad that write dates month first as the US does, or as often that way as the other.
_MONTH_FIRST_ABROAD = re.compile(r"\b(?:canada|canadian|toronto|vancouver|montreal|ontario|philippines)\b", re.I)
# A place's country, written as its two-letter code (ISO 3166), as in "Lyon, FR" or "Remote - NL", with UK and EU as
# boards write them. NA is left out, since a board means North America by it.
_ISO_CODES = """
    AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ CA CC
    CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD
    GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH
    KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW
    MX MY MZ NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD
    SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ
    VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW UK EU"""
_COUNTRY_CODES = frozenset(_ISO_CODES.split())
# Codes of places that write dates the US way: the US and its territories, Canada and its provinces, where both ways
# are common, and the Philippines.
_MONTH_FIRST_CODES = frozenset({"US", "CA", "PH", "PR", "GU", "VI", "AS", "MP", "UM", "FM", "MH", "PW",
                                "ON", "BC", "QC", "AB", "MB", "SK", "NS", "NB"})
# Those of them that name somewhere writing the day first too: SK is Slovakia's code as well as Saskatchewan's, MH, MP
# and AS are Indian states' (Maharashtra, Madhya Pradesh, Assam) as well as US territories', and PR is Paraná's in
# Brazil as well as Puerto Rico's. Each with the money that says it's the place abroad.
_SHARED_MONTH_FIRST = {
    "SK": re.compile(r"€|\bEUR\b"),
    "MH": re.compile(r"₹|\bINR\b|\bRs\.?\s?\d|\blakhs?\b|\bLPA\b", re.I),
    "MP": re.compile(r"₹|\bINR\b|\bRs\.?\s?\d|\blakhs?\b|\bLPA\b", re.I),
    "AS": re.compile(r"₹|\bINR\b|\bRs\.?\s?\d|\blakhs?\b|\bLPA\b", re.I),
    "PR": re.compile(r"\bR\$|\bBRL\b"),
}
# Cities abroad after a code that is a US state's or territory's too, by that code, as `nearby.normalize` writes them.
# Each names the place abroad without the Census list or any pay to say so: "Hamburg, DE" is in Germany. None is a
# town of the same name in that state. A city not here needs the list, or pay in the country's money.
_TOWNS_ABROAD = {
    "DE": "berlin munich munchen hamburg frankfurt koln cologne stuttgart dusseldorf dortmund essen leipzig dresden bremen "
          "hannover nuremberg nurnberg bonn karlsruhe mannheim heidelberg aachen freiburg darmstadt wiesbaden mainz "
          "potsdam augsburg regensburg erlangen ingolstadt wolfsburg kiel munster bielefeld jena ulm braunschweig",
    "IN": "bengaluru bangalore hyderabad pune chennai mumbai delhi new_delhi gurgaon gurugram noida kolkata ahmedabad "
          "jaipur kochi cochin coimbatore thiruvananthapuram trivandrum mysore mysuru chandigarh indore nagpur lucknow "
          "vadodara visakhapatnam bhubaneswar mangalore mangaluru surat bhopal",
    "IL": "tel_aviv jerusalem haifa herzliya raanana petah_tikva netanya rehovot beersheba beer_sheva yokneam "
          "hod_hasharon kfar_saba rosh_haayin",
    "CO": "bogota medellin cali barranquilla cartagena bucaramanga pereira",
    "AR": "buenos_aires cordoba rosario mendoza mar_del_plata tucuman",
    "ID": "jakarta surabaya bandung medan yogyakarta denpasar bali semarang tangerang batam",
    "SK": "bratislava kosice zilina nitra presov trnava banska_bystrica trencin",
    "MH": "mumbai pune nagpur nashik thane navi_mumbai aurangabad",
    "MP": "indore bhopal gwalior jabalpur",
    "AS": "guwahati",
    "PR": "curitiba londrina maringa ponta_grossa cascavel foz_do_iguacu",
}
_TOWNS_ABROAD_BY_CODE = {code: frozenset(name.replace("_", " ") for name in names.split())
                         for code, names in _TOWNS_ABROAD.items()}
# Towns in the US after a code that is a country's too, by that code, as `nearby.normalize` writes them: the bigger
# cities and the towns best known for their employers. Each names the state without the Census list, and whatever the
# pay says, so "Chicago, IL" paying in shekels is still Chicago, Illinois. None is a town of the same name in that country.
_TOWNS_US = {
    "DE": "wilmington dover newark middletown smyrna milford seaford georgetown new_castle bear glasgow hockessin "
          "pike_creek claymont lewes rehoboth_beach millsboro laurel harrington camden elsmere delaware_city christiana",
    "IN": "indianapolis fort_wayne evansville south_bend carmel fishers bloomington hammond gary lafayette west_lafayette "
          "muncie terre_haute kokomo noblesville anderson greenwood elkhart mishawaka jeffersonville westfield "
          "zionsville new_albany valparaiso goshen michigan_city merrillville crown_point brownsburg avon warsaw",
    "IL": "chicago aurora naperville joliet rockford springfield elgin peoria champaign urbana waukegan cicero evanston "
          "schaumburg bolingbrook palatine skokie des_plaines orland_park tinley_park oak_lawn berwyn mount_prospect "
          "normal wheaton hoffman_estates oak_park downers_grove elmhurst glenview dekalb lombard belleville moline "
          "arlington_heights buffalo_grove northbrook deerfield lake_forest oak_brook rosemont itasca lisle carbondale "
          "edwardsville rock_island bloomington decatur quincy crystal_lake",
    "CO": "denver colorado_springs aurora fort_collins lakewood thornton arvada westminster pueblo centennial boulder "
          "greeley longmont loveland broomfield castle_rock commerce_city parker littleton northglenn brighton englewood "
          "wheat_ridge golden louisville lafayette superior erie highlands_ranch lone_tree greenwood_village "
          "grand_junction steamboat_springs vail aspen breckenridge windsor",
    "AR": "little_rock north_little_rock fort_smith fayetteville springdale rogers bentonville jonesboro conway pine_bluff "
          "hot_springs texarkana bella_vista russellville searcy benton sherwood paragould cabot van_buren maumelle "
          "siloam_springs",
    "ID": "boise meridian nampa idaho_falls pocatello caldwell coeur_dalene twin_falls post_falls lewiston rexburg eagle "
          "kuna ammon chubbuck hayden mountain_home blackfoot moscow sandpoint ketchum sun_valley",
}
_TOWNS_US_BY_CODE = {code: frozenset(name.replace("_", " ") for name in names.split()) for code, names in _TOWNS_US.items()}
# A place written code first, as Workday and other boards do: "NL-Utrecht", or with its region, "DE-HH-Hamburg".
_CODE_FIRST = re.compile(r"^\s*([A-Z]{2})-(?:([A-Z0-9]{1,3})-)?(\S.*?)\s*$")
# A place's country written as its name, in English or its own language. Georgia is left to the state, and a country's
# name that is also a US town's is read as the country only when no state follows it, as in "Lebanon, PA".
_COUNTRY_NAME = re.compile(
    r"\b(?:latin america|south america|central america|latam|(?P<month>united states|america|canada|philippines"
    r"|puerto rico|guam)|albania|algeria|andorra|angola"
    r"|argentina|armenia|australia|austria|österreich|azerbaijan|bahrain|bangladesh|belarus|belgium|belgique|belgië"
    r"|bolivia|bosnia|botswana|brazil|brasil|bulgaria|cambodia|cameroon|chile|china|colombia|costa rica|croatia|cyprus"
    r"|czechia|czech republic|denmark|danmark|dominican republic|ecuador|egypt|el salvador|england|estonia|ethiopia"
    r"|finland|suomi|france|germany|deutschland|ghana|great britain|greece|guatemala|honduras|hong kong|hungary|iceland"
    r"|india|indonesia|ireland|israel|italy|italia|jamaica|japan|jordan|kazakhstan|kenya|kosovo|kuwait|latvia|lebanon"
    r"|lithuania|luxembourg|macedonia|malaysia|malta|mauritius|(?<!new\s)mexico|méxico|moldova|monaco|mongolia"
    r"|montenegro|morocco|mozambique|namibia|nepal|netherlands|nederland|new zealand|nicaragua|nigeria|northern ireland"
    r"|norway|norge|oman|pakistan|panama|paraguay|peru|poland|polska|portugal|qatar|romania|rwanda|saudi arabia"
    r"|scotland|senegal|serbia|singapore|slovakia|slovenia|south africa|south korea|korea|spain|españa|espana|sri lanka"
    r"|sweden|sverige|switzerland|schweiz|suisse|svizzera|taiwan|tanzania|thailand|tunisia|turkey|türkiye|uganda|ukraine"
    r"|united arab emirates|uae|united kingdom|uruguay|uzbekistan|venezuela|vietnam|viet nam|wales|zambia|zimbabwe"
    r"|europe|emea|eu)\b", re.I)
# The parts of a place, as "Berlin", "DE" and "Hybrid" in "Berlin, DE (Hybrid)".
_PLACE_PARTS = re.compile(r"\s*(?:[,/()\[\]]|\s[-–—]\s|^[-–—]\s|\s[-–—]$)\s*")
# What says a code that is a US state's too names the country, as DE does Germany: pay in that country's money.
_COUNTRY_MONEY = {
    "DE": re.compile(r"€|\bEUR\b"),
    "IN": re.compile(r"₹|\bINR\b|\bRs\.?\s?\d|\blakhs?\b|\bLPA\b", re.I),
    "IL": re.compile(r"₪|\b(?:ILS|NIS)\b"),
    "CO": re.compile(r"\bCOP\b"),
    "AR": re.compile(r"\bARS\b"),
    "ID": re.compile(r"\bIDR\b|\bRp\.?\s?\d"),
}
# Pay in US dollars: a dollar sign with no other country's letters before it, US$, or USD.
_US_DOLLARS = re.compile(r"(?:(?<![A-Za-z$])|(?<=\bUS))\$\s?\d|\bUSD\b")
# "December 1" and "1 December" with no year after them, as a posting near its closing date often writes them.
_NO_YEAR = re.compile(rf"\b{_MONTH}\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?!,?\s*20\d\d)"
                      rf"|\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH}(?!,?\s*20\d\d)", re.I)
# A date without a year is read as the one nearest today, within this many days of it.
_HALF_YEAR = 183

# What an application is sent as, which ties "submit ... by" or "received no later than" to applying.
_APPLYING = r"applications?|CVs?|r[eé]sum[eé]s?|cover letters?|candidac(?:y|ies)"
# Who submits an application, as "Applicants must submit…" or "Interested candidates should submit…" says it. Not "The
# successful candidate will submit monthly reports", which is the job, or "Candidates may submit questions by…".
_SUBMITTER = (r"\b(?:applicants?|candidates?)\s+(?:should|must|need to"
              r"|(?:are|is) (?:asked|required|requested|encouraged|invited|expected) to)")
# What a posting says just before its closing date. The date has to follow within a few words. "No later than", "by"
# and "must be received by" count only about applying, as "relocate no later than March 1", "submit our 510(k) by June
# 30" and "invoices must be received by" aren't closing dates. A bare "Deadline:", "Closing:", "Closes:" or "Expiry
# date:" counts as a label of its own, at the start of a line or a sentence, so "project deadline: April 2" doesn't.
# "The deadline is" (`loose`) says nothing of what's due, so `_in_posting` asks more of it.
_CUE = re.compile(
    r"accepted (?:at least )?until|(?:expected|anticipated|scheduled|planned) to close|will close|clos(?:es?|ing) on"
    r"|closing date|application deadline|deadline (?:to apply|for (?:applications?|applying|submissions?))|(?P<loose>\bthe deadline (?:is|will be)\b)"
    r"|apply (?:by|before)|applications? (?:will )?closes?\b|last (?:date|day) (?:to apply|(?:of|for) (?:applications?|applying))"
    r"|(?:vacancy|vacancies|posting|advert|role|position|job) (?:will )?closes?\b"
    r"|(?:applications?|vacancy|position|role|posting|job)\b[^.\n]{0,20}?\bopen until|accepting applications until"
    r"|(?:^|(?<=[.!?|•]\s)|(?<=[(\[]))[^\S\n]*(?:[-*•]\s*)?(?:deadline|closing|closes|expiry date|expiration date)\s*:"
    rf"|\b(?:apply|{_APPLYING})\b[^.\n]{{0,40}}?no later than"
    rf"|\bsubmit\b[^.\n]{{0,40}}?\b(?:{_APPLYING})\b[^.\n]{{0,100}}?\b(?:by|before)\b"
    rf"|(?:\bto (?:apply|be considered),?\s+(?:please\s+)?|{_SUBMITTER}\s+)submit\b[^.\n]{{0,100}}?\b(?:by|before|no later than)\b"
    r"|\bsubmit (?:your|all|the) (?:application )?materials\b[^.\n]{0,40}?\b(?:by|before|no later than)\b"
    rf"|(?P<received>\b(?:{_APPLYING})\b[^.\n]{{0,30}}?\b(?:received|submitted) (?:by|before)\b)|submissions? (?:will )?close"
    r"|posting (?:will )?(?:end|expire)s?",
    re.I | re.M,
)
# What says a loose cue is about applying, in its sentence or the one before it. Not "applications" alone, as a posting
# builds web applications or reviews grant applications.
_APPLY_WORD = re.compile(
    r"\b(?:apply|applying|applicants?|candidates?|CVs?|r[eé]sum[eé]s?|cover letters?|candidac(?:y|ies)|your application"
    r"|applications? (?:are|is|will|must|should|close|received|submitted|accepted))\b", re.I)
_SENTENCES = re.compile(r"(?<=[.!?])\s+|\n")
# A time of day after a closing date, which says nothing of what it's for: "at 5pm", "11:59 PM Pacific Time", "(midnight)".
_TIME_AFTER = re.compile(
    r"^[\s,(]*(?:(?:at|by|@|before)?\s*(?:\d{1,2}(?:[:.]\d{2})?\s*(?:[ap]\.?m\b\.?|h\b|hrs\b)?|midnight|noon|end of (?:the )?day)"
    r"(?:\s+(?:[A-Za-z]+\s+){0,2}time\b|\s*\(?(?-i:[A-Z]{2,5})\b\)?)?)?(?:,?\s*at the latest)?[\s)]*", re.I)
# Long enough for "will close at 11:59 PM Pacific Standard Time on Monday, November 16, 2026".
_CUE_REACH = 90
# Where the words after a cue stop being about it: the end of the sentence, "until the position is filled", or a date
# that's another one, such as when it was posted or when the job starts. A full stop after a lone letter, as in
# "p.m." or an initial, or before a number, as in "Nov. 16", doesn't end a sentence.
_CUE_STOP = re.compile(
    r"(?<![ap]\.m)(?<!\b[A-Za-z])[.!?;](?=\s+[A-Z])|\n|(?i:\bfilled\b|\bposted\b|\bstart(?:s|ing)?\b|\bbegins?\b)"
)

# Words in a closing date's sentence that make it a date for priority rather than the last day: "Applications received
# by January 15 will receive priority consideration", "For full consideration, apply by…", "considered in the first
# round". The posting stays open after it.
_SOFT = re.compile(
    r"\bpriority\b|\b(?:full|first|early|initial|guaranteed)\s+(?:consideration|review)\b|\bfirst round\b"
    r"|\b(?:reviewed|considered) first\b|\bguaranteed\b[^.\n]{0,20}\bconsideration\b", re.I)
# What a "received by" cue needs to be the last day: "must be received by", not "received by … will be reviewed".
_MUST = re.compile(r"\b(?:must|needs? to|ha(?:ve|s) to|(?:are|is) to)\b", re.I)
# A posting that stays open until it's filled, said in the sentence after its date: "Applications close January 15.
# After that, applications will be accepted until the position is filled."
_FILLED = re.compile(r"\buntil (?:the )?(?:position|role|job|opening|vacancy|post) (?:is|has been) filled\b"
                     r"|\b(?:until|once|when) (?:it is |it's )?filled\b", re.I)
# What a loose "The deadline is…" names after its date that is applying: "for applications", "for receipt of
# applications", "for this position".
_FOR_APPLYING = re.compile(
    r"^[\s,]*for\s+(?:the\s+)?(?:receipt\s+of\s+|submission\s+of\s+|all\s+|your\s+|submitting\s+)?"
    r"(?:applications?|applying|submissions?|this\s+(?:position|role|job|post|vacancy|opening)"
    r"|the\s+(?:position|role|job|post|vacancy|opening))\b", re.I)
# Words that make a date a floor rather than a closing date.
_FLOOR = re.compile(
    r"at least|until (?:the )?(?:position|role|job|opening) (?:is|has been) filled|(?:once|when|until) (?:it is |it's )?filled|rolling",
    re.I)
# How long after a floor date a posting still counts as closing any day. After that it's simply old.
FLOOR_GRACE_DAYS = 14
DECIDE_DAYS = 5  # A deadline this close puts the tailor-or-pass decision on the to-do list.

_DEADLINE_LINE = re.compile(r"\*\*deadline\b", re.I)
_CHECK_LINE = re.compile(r"\*\*check before applying:?\*\*:?\s*(.*)", re.I)
_BEFORE = re.compile(r"before (?:applying|you apply)|needs a decision", re.I)
_BEFORE_HEADING = re.compile(r"^#{2,4}\s.*before you apply", re.I)
_ITEM = re.compile(r"^\s*(?:[-*]|\d+[.)])\s+(.*)")
_BOLD_LEAD = re.compile(r"^\*\*(.+?)\*\*")
_MAX_BLOCKERS = 6
_MAX_CHARS = 220
# A label a list shows in place of the whole reason: at most this many words.
_SHORT_WORDS = 6
# Where a reason's first clause ends: a sentence's end, a comma, a colon or semicolon, a dash or an aside. A full stop
# after a single letter, as in "U.S." or "e.g.", ends nothing.
_CLAUSE_END = re.compile(r"(?<=\w\w[.!?])\s|[,;:]\s|\s[-–—]\s|\s\(")
# How a reason often opens, which says nothing a label needs: "The posting requires 8+ years" is "8+ years".
_OPENING = re.compile(
    r"^(?:the (?:posting|role|job|position)|it|this (?:role|job|posting))\s+(?:requires|asks for|wants|needs|is|says)\s+", re.I)


def your_places(cfg: dict[str, Any]) -> tuple[str, ...]:
    """The places you list under [location], which say the country of a posting's town written alone."""
    return tuple(score._plain((cfg.get("location") or {}).get("places")))


def day_first(text: str, place: str = "", places: tuple[str, ...] = ()) -> bool:
    """Whether a posting writes 02/04/2027 for 2 April rather than 4 February. Its place decides first: in the US, or in
    Canada, where both are written, it's the month first, and elsewhere abroad the day. A code the US shares with a
    country needs more to say which it is (`_country_way`). A town written alone, as boards such as Personio give an
    office, takes the country of the place of yours it matches (`places`, as `your_places` gives them): "Hamburg" is
    in Germany for someone whose place is "Hamburg, Germany". Without a place that says, as for a remote role, pay in
    euros or pounds means the day first. Otherwise it's the US way."""
    # The Census list's time is part of the answer, as a list downloaded since can place a town it couldn't.
    return _day_first(text or "", place or "", nearby._stamp("place"), tuple(places))


@lru_cache(maxsize=5000)
def _day_first(text: str, place: str, _places: tuple[str, float], yours: tuple[str, ...] = ()) -> bool:
    if place:
        # Each place a posting lists on its own, so a country code that is also a state's, as in "Berlin, DE", names
        # the country it follows, and a US place anywhere in the list still makes it the US way.
        parts = [part for part in re.split(r"[|;]|\s+or\s+", place) if part.strip()]
        ways = [_country_way(part, text) for part in parts]
        ways = [_your_way(part, yours) if way is None else way for part, way in zip(parts, ways, strict=True)]
        if False in ways:
            return False
        unknown = [part for part, way in zip(parts, ways, strict=True) if way is None]
        if any(score.US_MARKER.search(part) or (not score._foreign(part) and nearby.towns_and_states(part)) for part in unknown):
            return False
        if True in ways:
            return True
        if score._foreign(place):
            return not _MONTH_FIRST_ABROAD.search(place)
    return _DAY_FIRST_MONEY.search(text) is not None


def _your_way(part: str, yours: tuple[str, ...]) -> bool | None:
    """How the country of the first place of yours that a posting's place matches writes its dates, as `_country_way`
    reads your place, or None when none of yours that names a country matches it."""
    for place in yours:
        way = _country_way(place, "")
        if way is not None and re.search(score.plain_pattern(place, place=True), part, re.I):
            return way
    return None


def _country_way(place: str, text: str) -> bool | None:
    """How the country one place names writes its dates: True for day first, False for month first, None when it names
    no country. The last part that names one decides, so "Lebanon, PA" is in Pennsylvania and "Hamburg, DE, Germany" in
    Germany. A part may be a US state, a country's code or a country's name. A place written code first, as
    "NL-Utrecht" or "DE-HH-Hamburg", is read as "Utrecht, NL" or "Hamburg, HH, DE".

    A code means one place unless it's shared. One that is only a US state's, as TX, is the state, and one that is only
    a country's, as NL, the country. Where a code is shared, the reading the code would give needs something else to
    back it, by `_state_or_country` for a US state's (DE, IN, IL, CO, AR, ID) and `_shared_way` for a US territory's or
    Canadian province's (SK, MH, MP, AS, PR)."""
    if score.US_MARKER.search(place):
        return False
    coded = _CODE_FIRST.match(place)
    if coded:
        place = ", ".join(part for part in (coded[3], coded[2], coded[1]) if part)
    for part in reversed([part for part in _PLACE_PARTS.split(place) if part]):
        part = part.strip(" .-–—")
        if re.fullmatch(r"[A-Z]{2}", part):
            if part in _SHARED_MONTH_FIRST:
                return _shared_way(part, place, text)
            if part in _MONTH_FIRST_CODES:
                return False
            if part in score.COUNTRY_CODES:
                return _state_or_country(part, place, text)
            if part in score.US_STATES:
                return False
            if part in _COUNTRY_CODES:
                return True
            continue
        if any(part.lower() == name.lower() for name in score.US_STATES.values()):
            return False
        named = _COUNTRY_NAME.search(part)
        if named:
            return not named["month"]
    return None


def _state_or_country(code: str, place: str, text: str) -> bool:
    """`state_or_country`, with the state where nothing says which."""
    return bool(state_or_country(code, place, text))


def state_or_country(code: str, place: str, text: str = "") -> bool | None:
    """Whether a code that is both a US state's and a country's, such as DE, names the country, which writes the day
    first. In this order:

    1. A town Pyrite knows abroad (`_TOWNS_ABROAD`, and the cities `score` knows), as Hamburg, names the country.
    2. A town Pyrite knows in that state (`_TOWNS_US`), as Chicago, or one the Census list has there, names the state,
       and so does one that starts or ends with such a town, as "Chicago Loop" or "West Loop Chicago", since the list
       has incorporated places but not their neighbourhoods.
    3. A region's code between the town and the country, as HH in "Hamburg, HH, DE" or "DE-HH-Hamburg", names the
       country, and so does pay in the country's money. Pay in dollars names the state.
    4. Once the list is here, a town that has nothing of it in that state is abroad.
    5. Otherwise nothing says, and it's None: a code with no town, as "Remote - DE", or a town Pyrite doesn't know
       before the list is downloaded, which is only once home and miles are set. `_state_or_country` reads it as the
       state, as it always was.

    `score.place_code` reads the places you list the same way, with no posting's text."""
    if _known_abroad(code, place):
        return True
    towns = [(town, state) for town, state in nearby.towns_and_states(place)
             if state == code and not score.REMOTE.search(town)]
    if any(_known_us(town, state) or _on_census_list(town, state) for town, state in towns):
        return False
    money = _COUNTRY_MONEY.get(code)
    if _region_between(place, code) or (money and money.search(text)):
        return True
    if _US_DOLLARS.search(text):
        return False
    return True if towns and nearby.have("place") else None


def _shared_way(code: str, place: str, text: str) -> bool | None:
    """How a place ending in a code that is a US territory's or Canadian province's, and somewhere's abroad too, writes
    its dates. A town Pyrite knows abroad, as Bratislava in "Bratislava, SK", or pay in that place's money, as euros
    there, makes it day first. A town the Census list has there, as San Juan, PR, or pay in dollars, makes it month
    first. Otherwise the code says nothing either way, so the posting's pay decides as it does for a remote role, and
    with none, it's month first."""
    if _known_abroad(code, place) or _SHARED_MONTH_FIRST[code].search(text):
        return True
    words = [part.strip(" .-–—") for part in _PLACE_PARTS.split(place) if part.strip(" .-–—")]
    town = words[-2] if len(words) > 1 and words[-1] == code else ""
    if (town and _on_census_list(town, code)) or _US_DOLLARS.search(text) or re.search(r"\bC\$|\bCAD\b", text):
        return False
    return None


def _known_abroad(code: str, place: str) -> bool:
    """Whether a place names a city abroad that Pyrite knows, after a code that is a US state's or territory's too."""
    if score._foreign(place):
        return True
    known = _TOWNS_ABROAD_BY_CODE.get(code, frozenset())
    for part in _PLACE_PARTS.split(place):
        name = nearby.normalize(part)
        # "Frankfurt am Main" is Frankfurt.
        if name in known or any(name.startswith(f"{town} ") for town in known):
            return True
    return False


def _known_us(town: str, state: str) -> bool:
    """Whether a town is one Pyrite knows in a US state whose code a country shares (`_TOWNS_US`), or starts or ends with
    one, word for word, as "Downtown Denver" does."""
    known = _TOWNS_US_BY_CODE.get(state, frozenset())
    words = nearby.normalize(town).split()
    return any(" ".join(run) in known for size in range(len(words), 0, -1) for run in (words[:size], words[-size:]))


def _region_between(place: str, code: str) -> bool:
    """Whether a region's code that isn't a US state's sits just before the country's, as HH in "Hamburg, HH, DE"."""
    words = [part.strip(" .-–—") for part in _PLACE_PARTS.split(place) if part.strip(" .-–—")]
    if len(words) < 3 or words[-1] != code:
        return False
    region = words[-2]
    return bool(re.fullmatch(r"[A-Z0-9]{1,3}", region)) and (region not in score.US_STATES or region in score.regions(code))


def _on_census_list(town: str, state: str) -> bool:
    """Whether the Census list has a town in that state, or one the name starts or ends with, word for word."""
    if nearby.points(town, state):
        return True
    words = nearby.normalize(town).split()
    return any(nearby.points(" ".join(run), state)
               for size in range(len(words) - 1, 0, -1) for run in (words[:size], words[-size:]))


def first_date(text: str, days_first: bool = False) -> date | None:
    """The earliest full date written in the text: 2026-11-08, November 8th, 2026, 8 Nov 2026 or 11/08/2026, which
    `days_first` reads as 11 August."""
    found = []
    for match in _ISO.finditer(text):
        found.append((match.start(), int(match[1]), int(match[2]), int(match[3])))
    for match in _MONTH_FIRST.finditer(text):
        found.append((match.start(), int(match[3]), _MONTHS.index(match[1][:3].lower()) + 1, int(match[2])))
    for match in _DAY_FIRST.finditer(text):
        found.append((match.start(), int(match[3]), _MONTHS.index(match[2][:3].lower()) + 1, int(match[1])))
    for match in _NUMBERED.finditer(text):
        first, second = int(match[1]), int(match[3])
        by_day = days_first or match[2] == "."
        if (second if by_day else first) > 12:
            by_day = not by_day
        month, day = (second, first) if by_day else (first, second)
        found.append((match.start(), int(match[4]), month, day))
    for _, year, month, day in sorted(found):
        try:
            return date(year, month, day)
        except ValueError:
            continue
    return None


def _date_end(text: str) -> int:
    """Where the first date written in the text ends, with or without its year, or 0 when it has none."""
    found = [match for pattern in (_ISO, _MONTH_FIRST, _DAY_FIRST, _NUMBERED, _NO_YEAR) if (match := pattern.search(text))]
    return min(found, key=lambda match: match.start()).end() if found else 0


def _without_year(text: str, today: date) -> date | None:
    """The first month and day written with no year, in the year that puts it nearest today."""
    for match in _NO_YEAR.finditer(text):
        month_name, day = (match[1], match[2]) if match[1] else (match[4], match[3])
        month = _MONTHS.index(month_name[:3].lower()) + 1
        options = []
        for year in (today.year - 1, today.year, today.year + 1):
            try:
                options.append(date(year, month, int(day)))
            except ValueError:
                continue
        nearest = min(options, key=lambda when: abs((when - today).days), default=None)
        if nearest and abs((nearest - today).days) <= _HALF_YEAR:
            return nearest
    return None


def in_posting(description: str, today: date | None = None, place: str = "",
               places: tuple[str, ...] = ()) -> tuple[str | None, bool]:
    """The closing date a posting states, as an ISO date or None, and whether it's firm rather than a floor. Given
    `today`, a date written without a year is read as the one nearest today. That year is a guess, so once the date
    has gone by it counts as a floor: it never passes on a job by itself. `place`, where the job is, and `places`, the
    places you list, say whether 02/04/2027 is 2 April or 4 February, as `day_first` reads them."""
    return _in_posting(description, today, place, nearby._stamp("place"), tuple(places))


# The dashboard reads every job's deadline on each refresh, from text that rarely changes. The Census list's time is
# part of the key, as `day_first` reads it.
@lru_cache(maxsize=5000)
def _in_posting(description: str, today: date | None, place: str, _places: tuple[str, float],
                yours: tuple[str, ...] = ()) -> tuple[str | None, bool]:
    by_day: bool | None = None
    for cue in _CUE.finditer(description or ""):
        after = description[cue.end():cue.end() + _CUE_REACH]
        stop = _CUE_STOP.search(after)
        near = after[:stop.start()] if stop else after
        if by_day is None:
            by_day = day_first(description, place, yours)
        when, guessed = first_date(near, by_day), False
        if not when and today:
            when, guessed = _without_year(near, today), True
        if not when:
            continue
        # "The deadline is 15 October for phase one" may be any deadline at all. Tied to applying in its own sentence,
        # it's the closing date. Otherwise it counts only with nothing but a time after its date, and then it's firm
        # only after a sentence about applying. Without one it isn't sure enough to pass on the job by itself, so it's
        # read as a floor: shown, but never a reason to drop.
        unsure = False
        sentences = _SENTENCES.split(description[max(0, cue.start() - 200):cue.start()])
        if cue["loose"]:
            rest = near[_date_end(near):]
            time = _TIME_AFTER.match(rest)
            rest = rest[time.end():] if time else rest
            if not _APPLY_WORD.search(f"{sentences[-1]} {near}") and not _FOR_APPLYING.match(rest):
                if re.search(r"\w", rest):
                    continue  # "The deadline is 15 October for phase one" names what it's for, and it isn't applying.
                unsure = len(sentences) < 2 or not _APPLY_WORD.search(sentences[-2])
        # A date for priority or a first round, or one that applications needn't be in by, is a floor: the posting stays
        # open after it, and passing on it then would drop an open job. So is one the next sentence says the job stays
        # open past until it's filled.
        soft = bool(_SOFT.search(f"{sentences[-1]} {cue.group(0)} {near}")) or bool(cue["received"] and not _MUST.search(cue.group(0)))
        following = _SENTENCES.split(description[cue.end():cue.end() + 400], maxsplit=2)
        # "Or until the position is filled" sits past the stop, so the floor test reads the whole reach.
        floor = (unsure or soft or bool(_FLOOR.search(cue.group(0) + after)) or bool(_FILLED.search(" ".join(following[:2])))
                 or (guessed and today is not None and when < today))
        return when.isoformat(), not floor
    return None, True


def from_posting(description: str) -> str | None:
    """The closing date a posting states, as an ISO date, or None."""
    return in_posting(description)[0]


def _plain(text: str) -> str:
    text = re.sub(r"\*\*|__|`", "", text).strip()
    return text if len(text) <= _MAX_CHARS else text[:_MAX_CHARS - 1].rstrip() + "…"


def short(text: str) -> str:
    """A thing to settle before applying, cut to a label a list can show: notes written before tailoring gave each
    one a bold label of its own. Its first clause, without an opening such as "The posting requires", and at most
    _SHORT_WORDS words."""
    clause = _CLAUSE_END.split(text.strip(), maxsplit=1)[0].strip().rstrip(".:;,")
    clause = _OPENING.sub("", clause, count=1) or clause
    words = clause.split()
    if len(words) > _SHORT_WORDS:
        clause = " ".join(words[:_SHORT_WORDS]).rstrip(",;:") + "…"
    return clause[:1].upper() + clause[1:]


def _labelled(body: str) -> tuple[str, str]:
    """A note's (short label, whole text). The label is its bold lead when it has one, and otherwise its first clause.
    The whole text keeps the label as written, so it still reads as a sentence on its own."""
    body = body.strip()
    bold = _BOLD_LEAD.match(body)
    text = _plain(body)
    if bold and bold[1].strip().rstrip(".:"):
        lead = bold[1].strip().rstrip(".:")
        # A bold lead of a whole sentence or more is the reason itself, and too long for a label.
        return (lead if len(lead.split()) <= _SHORT_WORDS else short(lead)), text
    return short(text), text


def from_notes(text: str) -> tuple[str | None, list[str]]:
    """The deadline and the things to settle before applying, from a job's notes.md."""
    deadline, _, blockers = _read(text)
    return deadline, [whole for _label, whole in blockers]


def _read(text: str, days_first: bool = False) -> tuple[str | None, bool, list[tuple[str, str]]]:
    """from_notes, with whether the deadline is firm, and each thing to settle as (short label, whole text). `days_first`
    reads a deadline written in numbers as the posting writes its dates."""
    deadline, firm = None, True
    blockers: list[tuple[str, str]] = []
    in_section = False
    for line in (text or "").splitlines():
        if line.startswith("#"):
            in_section = bool(_BEFORE_HEADING.match(line))
            continue
        if line.lstrip().startswith("|"):
            continue  # The requirements table is evidence, not a to-do.
        if deadline is None and _DEADLINE_LINE.search(line):
            when = first_date(line, days_first)
            deadline = when.isoformat() if when else None
            firm = not _FLOOR.search(line)
        check = _CHECK_LINE.search(line)
        item = _ITEM.match(line)
        if check and check[1].strip():
            blockers.append(_labelled(check[1]))
        elif in_section and item:
            blockers.append(_labelled(item[1]))
        elif _BEFORE.search(line) and not in_section:
            body = item[1] if item else line
            label = _BOLD_LEAD.match(body.strip())
            rest = body.strip()[label.end():].lstrip(" :") if label else body
            sentence = next((s for s in re.split(r"(?<=[.!?])\s", rest) if _BEFORE.search(s)), rest)
            if re.match(r"see\b", sentence.strip(), re.I):
                continue  # A pointer to a "Before you apply" section, whose items are read on their own.
            if label:
                blockers.append((label[1].strip().rstrip(".:"), _plain(f"{label[1].rstrip(':').rstrip('.')}: {sentence}")))
            else:
                blockers.append((short(_plain(sentence)), _plain(sentence)))
    unique: dict[str, tuple[str, str]] = {}
    for named, whole in blockers:
        if whole and whole not in unique:
            unique[whole] = (named, whole)
    return deadline, firm, list(unique.values())[:_MAX_BLOCKERS]


_cache: dict[tuple[Path, bool], tuple[int, tuple[str | None, bool, list[tuple[str, str]]]]] = {}


def _notes(folder: Path, days_first: bool = False) -> tuple[str | None, bool, list[tuple[str, str]]]:
    path = folder / "notes.md"
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return None, True, []
    cached = _cache.get((path, days_first))
    if cached and cached[0] == stamp:
        return cached[1]
    try:
        result = _read(path.read_text(encoding="utf-8"), days_first)
    except (OSError, UnicodeDecodeError):
        result = (None, True, [])
    _cache[(path, days_first)] = (stamp, result)
    return result


def read_notes(folder: Path) -> tuple[str | None, list[str]]:
    """from_notes for a folder's notes.md, read again only when the file changes."""
    deadline, _, blockers = _notes(folder)
    return deadline, [whole for _label, whole in blockers]


def for_job(description: str, folder: Path | None, today: date, closes_on: str | None = None, place: str = "",
            places: tuple[str, ...] = ()) -> dict[str, Any]:
    """A job's deadline and the things to settle before applying. Returns deadline (ISO or None), deadline_firm,
    days_to_deadline, blockers as whole sentences, and blocker_labels, the short label of each, keyed by its sentence,
    which a list shows in its place.

    A deadline in the notes wins: it was read from the whole posting, or set by you, where the posting's own words
    are matched by pattern. The posting's is the fallback for a job with no notes yet. Notes that restate the
    posting's floor date without its "at least" don't make it firm, since the posting's own words say it isn't.
    A closing date you set on the job's panel, `closes_on`, wins over both, and is firm. `place` is where the job is,
    which says how the posting, and the notes read from it, write a date in numbers, with the places you list
    (`places`) for a town written alone.
    """
    when, firm, blockers = _notes(folder, day_first(description, place or "", places)) if folder else (None, True, [])
    posted, posted_firm = in_posting(description, today, place or "", places)
    if closes_on:
        when, firm = closes_on, True
    elif not when:
        when, firm = posted, posted_firm
    elif when == posted and not posted_firm:
        firm = False
    days = (date.fromisoformat(when) - today).days if when else None
    return {"deadline": when, "deadline_firm": firm, "days_to_deadline": days,
            "blockers": [whole for _label, whole in blockers], "blocker_labels": {whole: label for label, whole in blockers}}


def expired(info: dict[str, Any]) -> bool:
    """Whether a job's firm deadline has passed, which makes it a pass. A floor that has passed doesn't."""
    days = info.get("days_to_deadline")
    return days is not None and days < 0 and bool(info.get("deadline_firm", True))


def decide_soon(info: dict[str, Any], window: int = DECIDE_DAYS) -> bool:
    """Whether the tailor-or-pass decision is due: the deadline is within the window, or a floor date has just passed."""
    days = info.get("days_to_deadline")
    if days is None:
        return False
    if days < 0:
        return not info.get("deadline_firm", True) and days >= -FLOOR_GRACE_DAYS
    return days <= window


def label(iso: str) -> str:
    when = date.fromisoformat(iso)
    return f"{when:%b} {when.day}"
