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
close any day but hasn't closed. Only a firm deadline that has passed makes a job a pass. A closing
date written with no year isn't a floor, but its year is a guess, so once it has gone by the job is
kept, and said to have had its closing date. One in words that are as often about something else, as
"accepted through" is, gives a day to show too, and the job is kept once it has gone by.
"""
import re
import unicodedata
import urllib.parse
from bisect import bisect_left
from collections.abc import Callable, Iterator
from datetime import date, timedelta
from functools import lru_cache
from itertools import pairwise
from pathlib import Path
from typing import Any, NamedTuple

from . import hosts, nearby, pay, score
from .util import PER_POSTING, FileStamp, sentence_at

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_ISO = re.compile(r"\b(20\d\d)-(\d{2})-(\d{2})\b")
_MONTH_FIRST = re.compile(rf"\b{_MONTH}\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(20\d\d)\b", re.I)
_DAY_FIRST = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH},?\s+(20\d\d)\b", re.I)
# 11/30/2026 as US boards write it, 30/11/2026 or 30-11-2026 as most of the world does, and 30.11.2026, which is always
# day first. Where either number could be the month, `day_first` decides, and one that can't be is read the other way.
_NUMBERED = re.compile(r"\b(\d{1,2})([/.-])(\d{1,2})\2(20\d\d)\b")
# 11/30/26, with two digits for its year: only between slashes, since "1.8.27" is as often a version.
_SHORT_YEAR = re.compile(r"\b(\d{1,2})(/)(\d{1,2})/(2[4-9]|3\d)\b(?!/)")
# 12-Jan-2027 and 12-Jan-27, as many systems write a day: day first, whatever the country.
_DASHED = re.compile(r"\b(\d{1,2})-((?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)|(?:january|february|march|april|june|july|august|september"
                     r"|october|november|december))-(20\d\d|2[4-9]|3\d)\b(?!-)", re.I)
# What says a posting writes 02/04/2027 for 2 April: pay in euros or pounds, when its place doesn't say.
_DAY_FIRST_MONEY = re.compile(r"[€£]|\b(?:EUR|GBP)\b")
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
    "MH": re.compile(r"₹|\bINR\b|(?-i:\bRs\.?\s?\d)|\blakhs?\b|\bLPA\b", re.I),
    "MP": re.compile(r"₹|\bINR\b|(?-i:\bRs\.?\s?\d)|\blakhs?\b|\bLPA\b", re.I),
    "AS": re.compile(r"₹|\bINR\b|(?-i:\bRs\.?\s?\d)|\blakhs?\b|\bLPA\b", re.I),
    "PR": re.compile(r"\bR\$|\bBRL\b"),
}
# Cities abroad by their country's or their state's code, as `nearby.normalize` writes them, for the score as well as for
# dates. Each names the place abroad without the Census list or any pay to say so: "Hamburg" is in Germany, with no code
# and after DE, which is Delaware's too. None is a town of the same name in the state that shares its code, and one as
# well known in the US as abroad isn't here, as Milan, Geneva and Cambridge aren't. `_TOWNS_BOTH` are between the two.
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
    "CA": "toronto montreal calgary edmonton winnipeg mississauga quebec_city",
    "PH": "manila makati taguig quezon_city",
    "GB": "london edinburgh milton_keynes", "IE": "dublin galway",
    "FR": "paris lyon marseille toulouse bordeaux strasbourg nantes grenoble lille montpellier sophia_antipolis",
    "NL": "amsterdam rotterdam eindhoven utrecht delft groningen the_hague den_haag nijmegen veldhoven",
    "BE": "brussels antwerp ghent leuven", "CH": "zurich basel lausanne", "AT": "graz linz salzburg innsbruck",
    "ES": "madrid barcelona bilbao zaragoza malaga", "IT": "milano torino turin bologna genova", "PT": "lisbon porto braga",
    "SE": "stockholm gothenburg malmo uppsala linkoping", "NO": "oslo trondheim stavanger",
    "DK": "copenhagen aarhus odense aalborg", "FI": "helsinki espoo tampere oulu",
    "PL": "warsaw krakow wroclaw gdansk poznan katowice", "CZ": "prague brno ostrava", "HU": "budapest debrecen",
    "RO": "bucharest cluj_napoca timisoara iasi", "TR": "istanbul ankara izmir", "AE": "dubai abu_dhabi",
    "CN": "shanghai beijing shenzhen guangzhou suzhou hangzhou chengdu nanjing wuhan",
    "TW": "taipei hsinchu taichung tainan kaohsiung", "JP": "tokyo osaka kyoto yokohama nagoya fukuoka",
    "KR": "seoul busan incheon suwon", "MY": "penang kuala_lumpur", "TH": "bangkok", "VN": "hanoi ho_chi_minh_city da_nang",
    "AU": "sydney melbourne adelaide canberra", "NZ": "auckland christchurch", "ZA": "johannesburg cape_town pretoria",
    "BR": "sao_paulo rio_de_janeiro belo_horizonte", "MX": "guadalajara monterrey mexico_city tijuana",
}
# Those of them with a town of the name in the US that has employers of its own, as Dublin has in Ohio and California: with
# nothing else to say which, a job there may be abroad, where one in Hamburg is.
_TOWNS_BOTH = frozenset(("dublin", "london", "paris", "berlin", "amsterdam", "rotterdam", "warsaw", "lisbon", "melbourne", "potsdam",
                          "munster", "antwerp"))
_TOWNS_ABROAD_BY_CODE = {code: frozenset(name.replace("_", " ") for name in names.split())
                         for code, names in _TOWNS_ABROAD.items()}
# Any of them by name. "Cali" alone is as often California, and "New Berlin" isn't Berlin.
_CITY_ABROAD = re.compile(
    r"(?<![\w-])(?<!\bnew\s)(?:" + "|".join(sorted((name.replace(" ", r"[\s-]+") for name in frozenset().union(*_TOWNS_ABROAD_BY_CODE.values()) - {"cali"}),
                                                 key=len, reverse=True)) + r")(?!\w)", re.I)
_US_NEXT = re.compile(r"[\s,(\-–]+(?:united states|usa?\b|u\.s\.)", re.I)
# The US, a US state or both right before such a city, at the start of its place, as in "US, IN, Bremen" and "IN - Bremen". New
# York and Washington by name may be the cities, as in "New York, London", unless the US is before them.
_APART = r"[\s,(\-–:]+"
_US_BEFORE = re.compile(
    rf"\s*(?:(?i:hybrid|on-?\s?site|office){_APART})?(?:(?i:united states(?: of america)?|usa?|u\.s\.(?:a\.)?)(?:{_APART}(?P<of_us>{score._STATE}))?"
    rf"|(?!(?i:new york|washington)\b)(?P<state>{score._STATE})){_APART}")
# How far before a city these are looked for, which is room for "Hybrid - United States of America - District of Columbia (".
_BEFORE_READ = 80
# Places abroad that write dates month first as the US does, or as often that way as the other.
_MONTH_FIRST_ABROAD = re.compile(
    r"\b(?:canada|canadian|vancouver|ontario|philippines|"
    + "|".join(name.replace(" ", r"[\s-]+") for code in ("CA", "PH") for name in sorted(_TOWNS_ABROAD_BY_CODE[code])) + r")\b", re.I)
# Towns in the US after a code that is a country's too, by that code, as `nearby.normalize` writes them: the bigger
# cities and the towns best known for their employers. Each names the state without the Census list, and whatever the
# pay says, so "Chicago, IL" paying in shekels is still Chicago, Illinois. None is a town of the same name in that country.
# The states whose codes are a region's abroad too (score.REGIONS), as OR is Odisha's and WA Western Australia's, have
# theirs as well, with the towns that share a name with one there, so "Salem, OR" isn't your "Salem, India" and
# "Newcastle, WA" isn't your "Newcastle, Australia" (score._town_abroad).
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
    "WA": "seattle spokane tacoma vancouver bellevue kent everett renton spokane_valley federal_way yakima kirkland auburn "
          "bellingham kennewick pasco marysville redmond sammamish lakewood richland shoreline olympia lacey burien "
          "bothell edmonds puyallup issaquah newcastle mercer_island woodinville walla_walla wenatchee pullman "
          "port_angeles lynnwood tukwila mukilteo",
    "OR": "portland salem eugene gresham hillsboro beaverton bend medford springfield corvallis albany tigard lake_oswego "
          "keizer grants_pass oregon_city mcminnville redmond tualatin west_linn woodburn forest_grove newberg "
          "wilsonville roseburg klamath_falls ashland milwaukie hood_river astoria",
    "TN": "nashville memphis knoxville chattanooga clarksville murfreesboro franklin jackson johnson_city bartlett "
          "hendersonville kingsport collierville cleveland smyrna germantown brentwood columbia spring_hill la_vergne "
          "gallatin cookeville oak_ridge maryville bristol mount_juliet lebanon",
    "LA": "new_orleans baton_rouge shreveport lafayette lake_charles kenner bossier_city monroe alexandria houma metairie "
          "slidell hammond delhi ruston natchitoches thibodaux covington mandeville",
    "GA": "atlanta augusta columbus macon savannah athens sandy_springs roswell johns_creek albany warner_robins alpharetta "
          "marietta valdosta smyrna dunwoody rome peachtree_corners brookhaven gainesville peachtree_city kennesaw "
          "duluth lawrenceville decatur norcross",
    "CT": "hartford new_haven stamford bridgeport waterbury norwalk danbury new_britain west_hartford greenwich bristol "
          "meriden milford manchester stratford east_hartford middletown shelton norwich torrington new_london groton",
    "MN": "minneapolis st_paul rochester duluth bloomington brooklyn_park plymouth maple_grove woodbury st_cloud eagan "
          "eden_prairie coon_rapids burnsville blaine lakeville minnetonka apple_valley edina mankato moorhead",
    "UT": "salt_lake_city west_valley_city provo west_jordan orem sandy ogden st_george layton south_jordan lehi "
          "millcreek taylorsville logan murray draper bountiful riverton herriman spanish_fork american_fork "
          "pleasant_grove cedar_city park_city",
    "MA": "boston worcester springfield cambridge lowell brockton quincy lynn new_bedford fall_river newton somerville "
          "lawrence framingham haverhill waltham malden brookline plymouth medford taunton chicopee weymouth revere "
          "peabody methuen barnstable pittsfield attleboro arlington salem woburn burlington lexington natick needham "
          "beverly andover wellesley",
    "MS": "jackson gulfport southaven biloxi hattiesburg olive_branch tupelo meridian greenville madison clinton pearl "
          "horn_lake oxford starkville columbus vicksburg",
    "MT": "billings missoula great_falls bozeman butte helena kalispell havre anaconda miles_city belgrade whitefish",
    "PA": "philadelphia pittsburgh allentown erie reading scranton bethlehem lancaster harrisburg altoona york "
          "state_college wilkes_barre king_of_prussia malvern conshohocken norristown chester easton lebanon hazleton "
          "johnstown williamsport west_chester media canonsburg",
    "SC": "columbia charleston north_charleston mount_pleasant rock_hill greenville summerville goose_creek sumter "
          "hilton_head_island florence spartanburg myrtle_beach aiken anderson greer mauldin conway easley simpsonville "
          "lexington clemson fort_mill",
    "AL": "birmingham montgomery huntsville mobile tuscaloosa hoover dothan auburn decatur madison florence "
          "vestavia_hills phenix_city prattville gadsden alabaster opelika enterprise homewood athens",
    "NE": "omaha lincoln bellevue grand_island kearney fremont hastings norfolk north_platte columbus papillion la_vista "
          "scottsbluff south_sioux_city beatrice geneva york",
    "NH": "manchester nashua concord derry dover rochester salem merrimack hudson londonderry keene portsmouth laconia "
          "hampton lebanon exeter durham hanover claremont",
    "FL": "jacksonville miami tampa orlando st_petersburg hialeah port_st_lucie tallahassee cape_coral fort_lauderdale "
          "pembroke_pines hollywood gainesville miramar coral_springs palm_bay west_palm_beach clearwater lakeland "
          "pompano_beach davie miami_gardens boca_raton sunrise plantation deltona palm_coast fort_myers melbourne "
          "daytona_beach sarasota naples boynton_beach delray_beach jupiter kissimmee sanford ocala pensacola titusville "
          "cocoa_beach",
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
_CURRENCY = {"DE": "EUR", "IN": "INR", "IL": "ILS", "CO": "COP", "AR": "ARS", "ID": "IDR"}
_SAYS = {*_CURRENCY.values(), "USD"}
_STATE_NAMES = frozenset(name.lower() for name in score.US_STATES.values())
# A figure as pay is written: "120,000", "60.000", "18,00,000" as India writes lakhs, "120'000", or plain digits.
_FIGURE = r"\d{1,3}(?:[,.'’ \xa0]\d{2,3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d+)?"
# One beside a currency's code, which is a word or a name too: grouped in thousands, with a k or lakhs after it, or
# five digits or more. "NIS2" is an EU law, "COP 28" a climate summit and "ILS 2" an aircraft's landing system.
_CODE_FIGURE = (r"\d{1,3}(?:[,.'’ \xa0]\d{2,3})+(?:[.,]\d{1,2})?"
                r"|\d+(?:[.,]\d+)?\s?(?:[kK]|lakhs?|LPA|L|crores?|cr)(?![A-Za-z])|\d{5,}")


def _scale(name: str) -> str:
    """A sum's millions or more after its figure, as in "raised $40M", which make it a funding round or revenue."""
    return rf"(?P<{name}>\s?(?:[mMB]|bn|mn|million|billion|trillion)(?![A-Za-z]))?"


_CODES = "|".join((*pay.CODES, "NIS"))
# Pay as a figure with its currency written with it, the way pay.parse reads a range: a sign before it, with a country's
# letters before that as in A$ or COL$; a sign after it, as Europe writes "60.000 €"; a currency's code either side of
# it; Rs. or Rp before it; or lakhs or LPA after it. A sign or code with no figure says nothing.
_PAY = re.compile(
    rf"(?<![A-Za-z])(?P<pre>[A-Z]{{1,3}})?(?P<sign>[$€£₹₪])\s?(?P<f1>{_FIGURE}){_scale('s1')}"
    rf"|(?<![\w.,])(?P<f2>{_FIGURE}){_scale('s2')}\s?(?P<after>[€£₹₪])"
    rf"|(?<![A-Za-z])(?P<code>{_CODES})\s?\$?\s?(?P<f3>{_CODE_FIGURE}){_scale('s3')}(?!\d)"
    rf"|(?<![\w.,])(?P<f4>{_CODE_FIGURE}){_scale('s4')}\s?(?P<trail>{_CODES})(?![A-Za-z])"
    rf"|(?<![A-Za-z])(?P<rupees>Rs|Rp)\.?\s?\d"
    rf"|(?<![\w.,])\d+(?:\.\d+)?\s?(?:-\s?\d+(?:\.\d+)?\s?)?(?P<lakhs>lakhs?|LPA)(?![A-Za-z])")
_DIGITS = re.compile(r"\d[\d,.'’\u202f\xa0]*")
# The currency of a sign by the letters written before it: US$ is the US's dollars, A$ Australia's and COL$ Colombia's.
_SIGNS = {"€": "EUR", "£": "GBP", "₹": "INR", "₪": "ILS", "$": "USD"}
_DOLLARS_OF = {"US": "USD", "USD": "USD", "C": "CAD", "CA": "CAD", "CAD": "CAD", "A": "AUD", "AU": "AUD", "AUD": "AUD",
               "NZ": "NZD", "S": "SGD", "SG": "SGD", "HK": "HKD", "MX": "MXN", "R": "BRL", "COL": "COP", "COP": "COP",
               "AR": "ARS", "ARS": "ARS"}
# The currencies about a dollar or more are worth, in which a sum in millions is no one's pay.
_DOLLAR_SIZED = {"USD", "CAD", "AUD", "NZD", "SGD", "EUR", "GBP", "CHF"}
# The codes a US state shares with a country, as `written_out` looks for them before reading a place.
_SHARED_CODE = re.compile(r"(?<![A-Za-z])(?:DE|IN|IL|CO|AR|ID)(?![A-Za-z])")
# Where one place a posting lists ends and the next begins: "Austin, TX | Berlin, DE" or "Berlin or Munich, DE".
_PLACE_LIST = re.compile(r"[|;]|\s+or\s+")
_PLACE_LIST_PIECES = re.compile(rf"({_PLACE_LIST.pattern})")
# The domain endings of the countries whose codes a US state shares, which say an employer's careers site or a job board
# is that country's own: Germany's .de, India's .in, Israel's .il, Argentina's .ar and Indonesia's .id, and Colombia's
# .com.co and the like, since a bare .co is any company's. The US's own are .gov, .mil, .edu and .us.
_LINK_ENDINGS = (("DE", re.compile(r"\.de$")), ("IN", re.compile(r"\.in$")), ("IL", re.compile(r"\.il$")),
                 ("AR", re.compile(r"\.ar$")), ("ID", re.compile(r"\.id$")), ("GB", re.compile(r"\.uk$")),
                 ("CO", re.compile(r"\.(?:com|org|net|gov|edu|mil|nom)\.co$")), ("US", re.compile(r"\.(?:gov|mil|edu|us)$")))
# Indeed's sites for one country each, as de.indeed.com, list only that country's jobs.
_INDEED = re.compile(r"^(de|in|il|co|ar|id)\.indeed\.com$")
# Hosts on a country's domain that say nothing of where the job or its employer is: a search engine, LinkedIn or
# Glassdoor answers on the domain of whoever is looking. Nor do the hosts employers share for hiring (hosts.py), as
# Personio serves every employer's careers site on jobs.personio.de.
_LINK_ANYWHERE = re.compile(r"(?:^|\.)(?:google|bing|yahoo|linkedin|glassdoor|facebook|xing)\.[a-z.]+$")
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
# A date in any of these ways, with its year or without, and the words that may stand between a cue and it, as "at 5pm on
# Friday," and "by" do. The cues below that say little by themselves count only right before one.
_ANY_DATE = (r"(?:20\d\d-\d\d-\d\d|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?\b"
             r"|\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b"
             r"|\d{1,2}-(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*-(?:20)?\d\d\b"
             r"|\d{1,2}[/.-]\d{1,2}[/.-](?:20)?\d\d\b)")
_DATE_NEXT = (r"(?=[\s:]+(?:(?:at least|at|on|the|end of|close of|business|by|before|until|no later than|midnight|noon|day"
              r"|\d{1,2}(?::\d\d)?\s?[ap]\.?m\b\.?|\d{1,2}:\d\d|(?-i:[A-Z]{2,4})|(?:mon|tues|wednes|thurs|fri|satur|sun)day),?\s+){0,8}" + _ANY_DATE + ")")
# What a posting says just before its closing date. The date has to follow within a few words. "No later than", "by"
# and "must be received by" count only about applying, as "relocate no later than March 1", "submit our 510(k) by June
# 30" and "invoices must be received by" aren't closing dates. A bare "Deadline:", "Closes:" or "Expiry
# date:" counts as a label of its own, at the start of a line or a sentence, so "project deadline: April 2" doesn't,
# and so do "Priority deadline:" and "Final deadline:".
# "The deadline is" (`loose`) says nothing of what's due, so `_closing_dates` asks more of it.
# Only these can leave a job out or pass on it, so a wording is added here only where its date can be no other. Any other
# goes in _SHOWN_CUE.
_CUE = re.compile(
    r"accepted (?:at least )?until|(?:expected|anticipated|scheduled|planned) to close|clos(?:es?|ing) on"
    # "You will close the books by November 15" is the job's work.
    r"|will close(?!\s+(?:out|deals|sales|(?:the|our|your|all|an?)\s+(?:books?|deals?|sales?|accounts?|loans?|tickets?|registers?|year|month|quarter))\b)"
    r"|closing date|application deadline|deadline (?:to apply|for (?:applications?|applying|submissions?))|(?P<loose>\bthe deadline (?:is|will be)\b)"
    r"|apply (?:by|before)|applications? (?:will )?closes?\b|last (?:date|day) (?:to apply|(?:of|for) (?:applications?|applying))"
    r"|(?:vacancy|vacancies|posting|advert|role|position|job) (?:will )?closes?\b"
    r"|(?:applications?|vacancy|position|role|posting|job)\b[^.\n]{0,20}?\bopen until|accepting applications until"
    r"|(?:^|(?<=[.!?|•]\s)|(?<=[(\[]))[^\S\n]*(?:[-*•]\s*)?(?:(?:priority|final)\s+)?(?:deadline|closes|expiry date|expiration date)\s*:"
    rf"|\b(?:apply|{_APPLYING})\b[^.\n]{{0,40}}?no later than"
    rf"|\bsubmit\b[^.\n]{{0,40}}?\b(?:{_APPLYING})\b[^.\n]{{0,100}}?\b(?:by|before)\b"
    rf"|(?:\bto (?:apply|be considered),?\s+(?:please\s+)?|{_SUBMITTER}\s+)submit\b[^.\n]{{0,100}}?\b(?:by|before|no later than)\b"
    r"|\bsubmit (?:your|all|the) (?:application )?materials\b[^.\n]{0,40}?\b(?:by|before|no later than)\b"
    rf"|(?P<received>\b(?:{_APPLYING})\b[^.\n]{{0,30}}?\b(?:received|submitted) (?:by|before)\b)|submissions? (?:will )?close"
    r"|posting (?:will )?(?:end|expire)s?",
    re.I | re.M,
)
# More ways to say it, which are as often about something else applied for, a shop or an event, or a day nobody holds to. No list
# of words tells those apart for sure, so these give a day to show and never leave out or pass on a job by themselves.
# "Applications due" and "accepted through" (`told`) count only where nothing before them says whose, as "grant applications
# are due" does, and only right before a date, since applications are accepted through a website too. The least of them
# (`dated`), as "Open until" by itself, count only with a year.
_WHOSE = (r"(?:^|(?<=[.!?|•:,;(]\s)|\b(?:all|your|completed?|full|online|job|the|our|this|and|that|accepting|new)\s)[^\S\n]*(?:[-*•]\s*)?")
_FOR_THIS = r"(?:\s+(?:for|to)\s+(?:this|the)\s+(?:position|role|job|post|vacancy|opening|posting|opportunity))"
_SHOWN_CUE = re.compile(
    r"(?P<loose>(?<!project )\bdeadline(?=\s+(?:(?:has|have|is|was|been|now)\s+){0,3}(?:extended|moved|pushed|postponed)\b)"
    r"|\b(?:extend(?:ed|ing)?|moved|moving|pushed|pushing|postpon(?:ed|ing))\s+(?:back\s+)?(?:the|our|this)\s+(?:deadline|application\s+(?:window|period))"
    r"(?=\s+(?:back\s+)?(?:to|until|till|through|thru|by)\b))"
    r"|(?:^|(?<=[.!?|•]\s)|(?<=[(\[]))[^\S\n]*(?:[-*•]\s*)?(?:new|revised|extended)\s+(?:deadline|closing|closes|expiry date|expiration date)\s*:"
    # A play's last night is its closing too (_LAST_NIGHT).
    r"|(?P<bare>(?:^|(?<=[.!?|•]\s)|(?<=[(\[]))[^\S\n]*(?:[-*•]\s*)?(?:(?:priority|final)\s+)?closing\s*:)"
    rf"|(?P<told>(?:{_WHOSE}(?:{_APPLYING}|submissions?)\b[^.\n]{{0,60}}?\b(?:accepted|open)|\baccepting applications) (?:through|thru){_DATE_NEXT}"
    rf"|{_WHOSE}(?:{_APPLYING})(?:\s+(?:materials?|packages?|packets?))?{_FOR_THIS}?"
    rf"\s+(?:(?:is|are|must be|will be)\s+)?due(?:\s+date)?{_DATE_NEXT}"
    rf"|(?P<dated>{_WHOSE}application (?:window|period|process) closes?(?!\s+on\b){_DATE_NEXT}"
    rf"|(?:^|(?<=[.!?|•]\s)|(?<=[(\[]))[^\S\n]*(?:[-*•]\s*)?(?:closes(?!\s+on\b)|open until){_DATE_NEXT}))",
    re.I | re.M,
)
_LAST_NIGHT = re.compile(r"\bopen(?:ing|s)(?: night)?\s*:|\b(?:performances?|rehears\w+|matin[eé]es?|curtain|previews?|exhibit\w*|festival|gala"
                         r"|tech week)\b", re.I)
_NIGHT_NEAR = 200  # How far either side of the label those are looked for.
# What else is applied for: a `told` cue in a sentence that names one isn't read at all.
_SOMETHING_ELSE = re.compile(
    r"\b(?:grants?|scholarships?|bursar(?:y|ies)|stipends?|tuition|fellowships?|internships?|apprenticeships?|residenc(?:y|ies)|programs?|programmes?"
    r"|cohorts?|courses?|camps?|clubs?|schools?|accelerators?|incubators?|founders?|awards?|prizes?|contests?|competitions?|hackathons?|fairs?|festivals?"
    r"|conferences?|speakers?|exhibit\w*|vendors?|volunteers?|beta|loans?|mortgages?|permits?|enrol(?:l)?ments?|housing|relocation|referrals?"
    r"|talent (?:pool|community|network)|pop-?up|class(?:es)?|students?|start-?ups?|suppliers?|lending|credit|insurance|licen[cs]es?|visas?|patents?"
    r"|benefits|bonus(?:es)?|assistance|funding|funds?|members(?:hip)?s?|events?|mobile|web|software|farmers?|customers?|clients?)\b", re.I)
# What says a loose cue is about applying, in its sentence or the one before it. Not "applications" alone, as a posting
# builds web applications or reviews grant applications.
_APPLY_WORD = re.compile(
    r"\b(?:apply|applying|applicants?|candidates?|CVs?|r[eé]sum[eé]s?|cover letters?|candidac(?:y|ies)|your application"
    r"|applications? (?:are|is|will|must|should|close|received|submitted|accepted))\b", re.I)
_SENTENCES = re.compile(r"(?<=[.!?])\s+|\n")
# What applicants send that isn't the application, as "Candidates must submit references by January 15" asks of those already in.
_SENDS_ELSE = re.compile(
    r"\bsubmit\b[^.\n]*?\b(?:referees?|references?|transcripts?|questions?|proof|evidence|timesheets?|reports?|invoices?|availability|assessments?"
    r"|assignments?|exercises?|tests?|background|expenses?|forms?)\b", re.I)
_SENDS_THIS = re.compile(rf"\b(?:{_APPLYING}|materials|documents|portfolios?)\b", re.I)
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

# A date other words count from, as "30 days after December 1, 2026" does: the day it comes to is the closing date, not that
# one. A date of its own after a comma, as in "5 days after the holidays, on January 5", still is.
_COUNTED = re.compile(
    r"\b(?:\d{1,3}|an?|one|two|three|four|five|six|seven|eight|ten|fourteen|fifteen|twenty|thirty|forty-five|sixty|ninety)\s*"
    r"(?:\(\d{1,3}\)\s*)?(?:(?:business|calendar|working|full)\s+)?(?:days?|weeks?|months?)\s+(?:after|from|following|of|since|past)\b"
    rf"(?:(?!,\s*(?:on|by|at|which)\b)[^.\n]){{0,60}}?{_ANY_DATE}(?:,?\s+20\d\d\b)?", re.I)
# An aside that dates the posting itself, as "(updated 12/01/2026)", and not "(updated to January 31, 2027)", a new date.
_DATED_ASIDE = re.compile(
    r"\(\s*(?:last\s+)?(?:updated|edited|published|advertised|listed|created|posted|as of)(?!\s+(?:to|until)\b)[^()\n]{0,40}\)", re.I)
# A label's own answer that there's no closing date, whatever date is written after it: "Closing date: ongoing, updated…".
_NO_DATE = re.compile(r"\w?\s*:\s*(?:none|n/?a|ongoing|tb[acd]|not (?:set|specified|applicable)|no (?:closing|end|set|fixed) date)\b", re.I)

# A closing date that was moved, which a posting says beside the old one. What says a date is the new one, right before it:
# "(extended to January 31, 2027)", "is now January 31".
_NEW_DATE = re.compile(
    r"(?:\b(?:extend(?:ed|ing)?|extension|moved|pushed|postponed|changed|revised|updated|rescheduled|delayed)\b[^.;\n]{0,60}?"
    r"(?:\b(?:to|until|till|through|thru)\b|:)[^.;\n\d]{0,30}|\bnow\s+(?:(?:is|on|to|until|closes|closing|open)\s+){0,3}(?:\w+day,?\s+)?)$", re.I)
# What says a date is the old one, right before it: "originally December 20", "was December 20".
_OLD_DATE = re.compile(r"\b(?:original(?:ly)?|previous(?:ly)?|formerly|initial(?:ly)?|was|old|instead of)\s*:?\s*(?:(?:set for|on|for)\s+)?$", re.I)
# "extended from December 20 to January 31", where the second is the new one even if it's the sooner.
_FROM_DATE = re.compile(r"\b(?:extend(?:ed|ing)?|extension|moved|pushed|postponed|changed|revised|updated|rescheduled|delayed|brought forward)\b"
                        r"[^.;\n]{0,40}?\bfrom\s+(?:(?:the|\w+day),?\s+)*$", re.I)
_TO_DATE = re.compile(r"[\s,(]*(?:to|until|till|through|thru)\s+(?:(?:the|\w+day),?\s+)*", re.I)
# Words between the two that say it's something else that was extended, or that it only may be.
_NOT_MOVED = re.compile(r"\b(?:contracts?|terms?|assignments?|appointments?|fellowships?|projects?|offers?|visas?|employment|funding|funded|leases?"
                        r"|roles?|positions?|interviews?|shifts?|hours|programs?|programmes?|benefits|(?-i:may)|might|can|could|would|if|unless"
                        r"|possibl[ey])\b", re.I)
# The sentence after a closing date that says it was moved, by its first words: "Update: extended to January 31, 2027",
# "The deadline has been extended…". Not "The contract may be extended…".
_THEN_MOVED = re.compile(
    r"[\s.!?;)*•-]*(?:(?:updated?|edit|note|new|now|please note)\b(?:\s*\([^)\n]{0,40}\))?[\s:,–—-]*)*(?:that\s+)?"
    r"(?:(?:this|it|(?:the\s+|this\s+)?(?:(?:application|closing)\s+)?(?:deadline|date|posting|window|period)|applications?)\s+)?"
    r"(?:(?:has|have|is|was|been|now)\s+){0,3}(?:extended|moved|pushed|postponed|rescheduled)\b"
    # "We've extended it to", "Good news: we are extending the deadline to". Not "We have moved to a new office".
    r"|[\s.!?;)*•-]*(?:[^.!?\n]{0,60}?[:,–—-]\s*)?we(?:\s+(?:have|are|will)|['’](?:ve|re|ll))\s+(?:(?:now|just|also|again|decided|chosen"
    r"|been able|to)\s+){0,4}"
    r"(?:extend(?:ed|ing)?|moved?|moving|push(?:ed|ing)?|postpon(?:e|ed|ing))\s+(?:back\s+)?"
    r"(?:it|this|(?:(?:the|our|this)\s+)?(?:(?:application|closing|submission)\s+)?(?:deadline|date|window|period|applications?))\b"
    r"(?=[^.\n]{0,60}?\b(?:to|until|till|through|thru|by)\b)"
    r"|[\s.!?;)*•-]*(?:(?:the|our)\s+)?(?:new|revised|extended)\s+(?:(?:application|closing|submission)\s+)?(?:deadline|date)\b"
    r"|[\s.!?;)*•-]*(?:the\s+)?(?:deadline|date)\s+extension\b", re.I)
_FOR_THE_JOB = re.compile(_FOR_THIS, re.I)
# Another day beside a closing date that has gone by: "December 20, 2026 for internal candidates and January 31, 2027 for all
# others". What joins the two, and what says the later one is some other day, as an interview's is.
_JOINED = re.compile(r"\b(?:and|or|but|then|though|with)\b|[,;/|]", re.I)
_JOIN_WORDS = re.compile(r"(?:\W|\b(?:and|or|then|by|on|at|until|through|to|for|the|internal|external|regular|final|late)\b)*", re.I)
_OTHER_DAY = re.compile(
    r"\b(?:interview\w*|start\w*|begin\w*|commenc\w*|join\w*|onboard\w*|orientation|training|induction|decisions?|notif\w*|announc\w*|hear|offers?"
    r"|deals?|offices?|stores?|plants?|acquisitions?|mergers?|contracts?|terms?|ends?|ending|funded|funding|leases?|projects?|launch\w*|posted|updated"
    r"|references?|referees?|transcripts?|assessments?|tests?|shortlist\w*|holidays?|enrol\w*)\b", re.I)
_BY_THEN = re.compile(r"\b(?:by|until|till|through|thru)\s*$", re.I)
# What says of a later day that applications are taken until it, whatever else is named with it: "Because of the holidays, we'll
# take applications until January 8, 2027".
_TAKEN = re.compile(
    rf"\b(?:tak(?:e|ing)|accept(?:ed|ing)?|consider(?:ed|ing)?|receiv(?:e|ed|ing)|open|welcome)\b[^.;\n]{{0,40}}?\b(?:{_APPLYING}|applicants?)\b"
    rf"[^.;\n]{{0,40}}?\b(?:by|until|till|through|thru)\b|\b(?:apply|{_APPLYING})\b[^.;\n]{{0,60}}?\b(?:by|until|till|through|thru)\b", re.I)
# The same right before a day, for the day a posting says it still takes applications until, beside its closing date
# (_later_day). It's shown as a second day, so it has to be about this job's applications, and plain.
_STILL_TAKEN = re.compile(
    rf"(?:\b(?:tak(?:es?|ing)|accept(?:s|ing)?|consider(?:s|ing)?|receiv(?:es?|ing)|welcom(?:es?|ing))\b[^.;\n]{{0,40}}?\b(?:{_APPLYING}"
    rf"|applicants?|submissions?|them)\b"
    rf"|\bapply(?:ing)?\b|\b(?:{_APPLYING}|submissions?)\b[^.;\n]{{0,30}}?\b(?:taken|accepted|considered|received|welcomed?|open)\b"
    r"|\b(?:posting|vacancy|role|position|job|listing|advert|application (?:window|period))\b[^.;\n]{0,40}?\bopen\b)"
    r"[^.;\n]{0,60}?\b(?:until|till|through|thru|up to)\b"
    r"(?:[\s,(]+(?:at least|the|end of|close of|business|midnight|noon|on|\d{1,2}(?::\d\d)?\s?[ap]\.?m\b\.?|(?-i:[A-Z]{2,4})"
    r"|(?:mon|tues|wednes|thurs|fri|satur|sun)day)(?!\w))*"
    r"[\s,(]*$", re.I)
# What makes such a day one for only some, or not a promise: "Internal candidates may apply until January 8".
_FOR_SOME = re.compile(
    r"\b(?:internal(?:ly)?|external(?:ly)?|late|priority|early|employees?|staff|referr\w*|rounds?|next|(?-i:may)|might|could|would|if|unless"
    r"|possibl[ey]|not|never|cannot|no longer)\b"
    r"|n['’]t\b", re.I)
# Whose a date is, where that's only some of those who may apply: people who work there already.
_INSIDERS = (r"(?:internal\s+(?:applicants?|candidates?|employees?|staff|transfers?|bidders?|applications?|submissions?|postings?|bids?)"
             r"|(?:current|existing)\s+(?:(?!and\b|or\b)[\w'’&.-]+\s+){0,3}?(?:employees?|staff|team members|associates)"
             r"|(?:bargaining[\s-]+unit|union)\s+(?:members?|employees?|applicants?|candidates?|staff))\b")
_WHO = r"(?:(?:our|the|all|any|an?|qualified|eligible|interested)\s+){0,3}"
# The clause around a date that gives it to them: "Internal applicants: please apply by", "If you are a current employee, apply by",
# "The application deadline for bargaining unit members is", "Internal application deadline:". Then the words after it that do.
_FOR_INSIDERS = re.compile(
    rf"^\W*(?:(?:(?:please\s+)?note(?:\s+that)?|reminder)\b\W*)?(?:(?:if\s+you(?:\s+are|['’]re)|for|as)\s+)?{_WHO}{_INSIDERS}"
    rf"|\b(?:for|from|by|of)\s+{_WHO}{_INSIDERS}"
    r"|^\W*(?:(?:our|all|current)\s+)*(?:staff|employees|team members|associates)\s+(?:may|can|must|should|need to|get to|have until|who|wishing"
    r"|interested|apply)\b"
    r"|\binternal\s+(?:(?:application|closing|submission|job)\s+)?(?:deadline|date|posting|vacancy)\b", re.I)
_THEN_INSIDERS = re.compile(rf"^[\s,–—-]*(?:for|from|if\s+you(?:\s+are|['’]re))\s+{_WHO}{_INSIDERS}", re.I)
# A bracket after it does only where whose it is is all it says: "(internal applicants only)", "(current employees of Contoso)".
# One that goes on to tell them what to do leaves the date everyone's: "(current employees apply through the intranet)".
_TELLS_THEM = (r"(?:appl(?:y|ies)|please|must|should|shall|will|would|can|could|may|need|have|has|are|is|do|see|use|visit|go|ask|tell|notify|inform|contact"
               r"|call|e-?mail|write|speak|talk|submit|send|complete|fill|log|sign|follow|check|click|get|receive)\b")
# Or a day of their own, which leaves the one outside the bracket everyone's: "(internal deadline: December 10)".
_DAY_OF_THEIRS = (rf"(?:\b{_MONTH}\s+\d|\d(?:st|nd|rd|th)\b|\d\s+(?:of\s+)?{_MONTH}|\d\s*/\s*\d|\b(?:mon|tues|wednes|thurs|fri|satur|sun)day\b"
                  r"|\b(?:days?|weeks?)\s+(?:earlier|before|prior|sooner)\b)")
_BRACKET_INSIDERS = re.compile(
    rf"^[\s,]*\([\s,;–—-]*(?:(?:for|from|if\s+you(?:\s+are|['’]re))\s+)?{_WHO}(?:{_INSIDERS}(?:\s*,\s*{_WHO}{_INSIDERS})*|internal(?:ly)?\b)"
    rf"(?:\s+(?:of|at|in|from|within)(?:\s+(?!only\b|{_TELLS_THEM})[\w'’&.-]+){{1,6}})?"
    rf"(?:(?:['’]?\s+(?:(?:application|closing)\s+)?(?:deadline|date)|\s+only)\s*(?:(?![^)]*{_DAY_OF_THEIRS})[).;:,–—-]|$)|\s*(?:\)|$))", re.I)
# What says in the same sentence that it's everyone's after all: "Internal and external applicants must apply by".
_FOR_ALL = re.compile(
    r"\b(?:external(?:ly)?|outside|public|everyone|everybody|anyone|others?|both|including|regardless|whether|as well as)\b"
    r"|\ball\s+(?:interested\s+|qualified\s+)?(?:applicants|candidates|applications|persons|parties|submissions)\b"
    rf"|(?:\b(?:and|or)|[&/])\s*{_WHO}{_INSIDERS}|{_INSIDERS}\s*(?:(?:and|or)\b|[&/])", re.I)
# A date for an internship the posting isn't, or for a referral bonus.
_INTERNSHIP = re.compile(r"\b(?:interns?|internships?)\b", re.I)
_BESIDE_INTERNSHIP = re.compile(r"\b(?:full|part)[\s-]+time\b|\bpermanent\b|\b(?:interns?|internships?)\s*(?:(?:and|or)\b|[&/])"
                                r"|(?:\b(?:and|or)|[&/])\s*(?:[\w-]+\s+)?(?:interns?|internships?)\b", re.I)
_IS_INTERNSHIP = re.compile(r"\b(?:interns?|internships?|co-?ops?|apprentic\w+|trainees?|students?"
                            r"|summer\s+(?:20\d\d\b|analysts?|associates?|fellows?|scholars?))\b"
                            r"|(?<!job )(?<!product )\bplacements?(?=\s*(?:$|[-–—,(/|]|20\d\d\b|(?:year|scheme|program(?:me)?)\b))", re.I)
_SAYS_INTERNSHIP = re.compile(r"\b(?:this|the)\s+(?:[\w-]+\s+){0,3}(?:intern|internship)\b"
                              r"|\b(?:as|for|seeking|hiring)\s+an?\s+(?:[\w-]+\s+){0,3}intern\b", re.I)
# One by its length: "Paid 6-month internship", which a sentence of its own says the posting is, unless it says it's a full-time
# role. "Our 10-week internship" and, in a sentence on the date, "internship applications" may be this one or another.
_LONG = r"\b(?:\d{1,2}|three|four|six|eight|ten|twelve)[\s-]+(?:weeks?|months?)[\s-]+(?:[\w-]+\s+){0,2}internship\b"
_LONG_INTERNSHIP = re.compile(_LONG, re.I)
_IS_LONG_INTERNSHIP = re.compile(rf"(?:^|[.!?:]\s+|\n\W*)(?:this\s+is\s+)?(?:(?:an?|paid|unpaid)\s+){{0,2}}{_LONG}(?!\s+program)", re.I)
_IS_A_ROLE = re.compile(r"\b(?:this|the|an?)\s+(?:is\s+an?\s+)?(?:full[\s-]+time|permanent|regular)[\w\s,-]{0,20}\b(?:role|position|opening|vacancy)\b", re.I)
_OTHER_INTERNSHIP = re.compile(r"\b(?:our|other|separate)\b[^.;\n]{0,40}\binternship\b|\binternships\b|\binternship\s+program", re.I)
_REFERRAL = r"\breferral\s+(?:bonus(?:es)?|rewards?|awards?|fees?|incentives?|payments?|program(?:me)?s?|schemes?)\b"
_FOR_REFERRAL = re.compile(_REFERRAL, re.I)
_THEN_REFERRAL = re.compile(rf"^[\s,]*(?:for|to\s+(?:qualify|be\s+eligible|earn|receive|get))\b[^.;,\n]{{0,40}}?{_REFERRAL}", re.I)
# Where a new clause starts, so what came before it says nothing of the date: "We offer a referral bonus, and applications close".
_NEW_CLAUSE = re.compile(r";|\s[-–—]\s|,?\s\b(?:and|but|so|then)\s|(?<=[a-z]),\s+(?=(?:(?:the|our|this|all)\s+)?$)", re.I)
_INTRO = re.compile(r"^\W*(?:if|for|as|to)\b", re.I)
_LATER_READ = 240  # How far back from a day its sentence is read for these.
_IS_THE_START = re.compile(r"\W*(?:is|as)\s+(?:the|a|your)\s+(?:start|first day)\b", re.I)
# What makes a later day two sentences on another closing date: "We've extended this! New date: January 31, 2027".
_NEW_DAY = re.compile(r"\b(?:new|deadline|clos(?:es?|ing)|appl(?:y|ying|ications?)|extend\w*|extension)\b", re.I)
# A label that says its date is the new one, or the old one: "Revised application deadline:", "Original closing date:".
_NEW_LABEL = re.compile(r"\b(?:revised|new|extended|updated|amended|now)\s+$", re.I)
_OLD_LABEL = re.compile(r"\b(?:original|previous|old|initial|former)\s+$", re.I)

# Words in a closing date's sentence that make it a date for priority rather than the last day: "Applications received
# by January 15 will receive priority consideration", "For full consideration, apply by…", "Priority will be given to
# candidates who apply by…", "CVs should be submitted by… and will receive priority", "considered in the first round",
# "Priority application deadline:", "to ensure priority", "to be considered with priority".
# The posting stays open after it. Not priority for a kind of candidate, as in "(priority given to internal candidates)"
# or "internal candidates will be given priority", or "first round interviews begin February 1", which say nothing of
# the date.
_SOFT = re.compile(
    r"\bpriority\s+(?:(?:application|applicant|filing|submission)\s+)?(?:consideration|review|screening|deadline|date)\b"
    r"|\b(?:for|to (?:be given|receive|get|have)) priority\b|\bto (?:ensure|guarantee|secure|be considered with|be reviewed with) priority\b"
    r"|\(\s*priority\s*\)"
    r"|(?<!candidates )(?<!applicants )(?<!employees )(?<!veterans )(?<!staff )\b(?:will|shall) (?:receive|be given|get) priority\b"
    r"|\bpriority\b[^.\n]{0,30}?\b(?:to|for) (?:all )?(?:applications?|applicants?|candidates?|CVs?|r[eé]sum[eé]s?|those)\b"
    r"[^.\n]{0,20}?\b(?:received|submitted|who\s+(?:apply|submit)|applying|that\s+(?:apply|are received))\b"
    r"|\b(?:full|first|best|early|initial|guaranteed)\s+(?:consideration|review)\b|\b(?:in|for) (?:the )?first round\b"
    r"|\b(?:reviewed|considered) first\b|\bguaranteed\b[^.\n]{0,20}\bconsideration\b", re.I)
# What a "received by" cue needs to be the last day: "must be received by" or "should be received by", as UK postings
# write their closing date, not "received by … will be reviewed".
_MUST = re.compile(r"\b(?:must|should|needs? to|ha(?:ve|s) to|(?:are|is) to)\b", re.I)
# A posting that stays open until it's filled, said in the sentence after its date: "Applications close January 15.
# After that, applications will be accepted until the position is filled." That sentence has to be about applications
# or the posting staying open (`_STAYS_OPEN`), so "Interviews will be held until the role is filled" isn't.
_FILLED = re.compile(r"\buntil (?:the )?(?:position|role|job|opening|vacancy|post) (?:is|has been) filled\b"
                     r"|\b(?:until|once|when) (?:it is |it's )?filled\b", re.I)
_STAYS_OPEN = re.compile(r"\b(?:accept(?:s|ed|ing)?|applications?|apply|applying|CVs?|r[eé]sum[eé]s?|welcome[sd]?"
                         r"|open|review(?:s|ed|ing)?|consider(?:s|ed|ing)?)\b", re.I)
# The same said before the date, as in "Open until filled. Please apply by December 20, 2026.": only that it stays open, and not
# "for 30 days or until filled", "until filled or the closing date" or "Open until filled: No".
_OPEN_UNTIL_FILLED = re.compile(r"(?<!\bor )\buntil (?:(?:the )?(?:position|role|job|opening|vacancy|post) (?:is|has been) |it is |it's )?filled\b"
                                r"(?!\s*[:?]\s*(?:no|n|false)\b)", re.I)
# That it goes on past its date, in the sentence after it: "After that we're still hiring", "Later applications are welcome".
_ITS_HIRING = r"(?:hir(?:e|ing)|recruit(?:ing)?|(?:(?:accept|tak|read|consider|review|look)\w*|open)\b(?! (?:to|for) (?!appl|all)))"
_GOES_ON = re.compile(
    rf"\b(?:still|keep|continue(?:s|d)?(?: to)?|go on|carry on)\b[^.;\n]{{0,25}}?\b{_ITS_HIRING}"
    rf"|\b(?:after|past|beyond)\s+(?:that|this|then|it|the\s+(?:date|deadline))\b[^.;\n]{{0,60}}?\b(?:{_ITS_HIRING}|welcomed?|(?:accept|consider|review)ed)"
    r"|\b(?:open|up)\s+(?:\w+\s+){0,2}?(?:after|past|beyond)\s+(?:that|this|then|it|the\s+(?:date|deadline))\b"
    rf"|\b(?:late|later)\s+(?:{_APPLYING}|applicants?|submissions?)\b[^.;\n]{{0,40}}?\b(?:welcomed?|considered|accepted|taken|read|reviewed)\b", re.I)
_STOPS_THEN = re.compile(r"\b(?:not?|never|cannot|none|other|another|elsewhere|separate|different|clos(?:e|es|ed|ing)|until)\b|n['’]t\b", re.I)
# A date to have a bonus by, which leaves the job open after it: "Apply by January 15 to get a $2,000 sign-on bonus".
_BONUS_BEFORE = re.compile(r"\bbonus(?:es)?\b(?:(?!\b(?:and|but|plus|while)\b)(?:[^.;,\n]|,(?=\d))){0,60}$", re.I)
_BONUS_AFTER = re.compile(r"^[^.;\n]{0,30}?\b(?:for|to|and)\s+(?:(?:you(?:['’]ll| will| can)?|also|be)\s+){0,3}"
                          r"(?:get|receive|earn|qualify|eligible|claim|collect|have|an?|our|the|your)\b(?:[^.;,\n]|,(?=\d)){0,40}\bbonus\b", re.I)
_NOT_PAST = re.compile(r"\b(?:whichever|not|never|filled,? or)\b|n['’]t\b", re.I)
# A posting that may close before its date once it's filled, which leaves the date the last day: "This vacancy may close
# early once filled", "We reserve the right to close the vacancy early once it is filled".
_CLOSES_EARLY = re.compile(
    r"\bclos(?:e|es|ed|ing)\s+(?:(?:this|the|our)\s+(?:vacancy|posting|advert|role|position|job)\s+)?"
    r"(?:(?:early|earlier|sooner)\s+)?(?:once|when|if|as soon as)\s+[^.\n]{0,30}?\bfilled\b", re.I)
# Where the sentence a cue is in ends, as `_CUE_STOP` finds it, but going on past "filled", "posted" or "start".
_SENTENCE_END = re.compile(r"(?<![ap]\.m)(?<!\b[A-Za-z])[.!?;](?=\s+[A-Z])|\n")
# What a loose "The deadline is…" names after its date that is applying: "for applications", "for receipt of
# applications", "for this position".
_FOR_APPLYING = re.compile(
    r"^[\s,]*for\s+(?:the\s+)?(?:receipt\s+of\s+|submission\s+of\s+|all\s+|your\s+|submitting\s+)?"
    r"(?:applications?|applying|submissions?|this\s+(?:position|role|job|post|vacancy|opening)"
    r"|the\s+(?:position|role|job|post|vacancy|opening))\b", re.I)
# Words that make a date a floor rather than a closing date.
_FLOOR = re.compile(
    r"at least|until (?:the )?(?:position|role|job|opening|vacancy|post) (?:is|has been) filled|(?:once|when|until) (?:it is |it's )?filled"
    r"|rolling|at the (?:very )?(?:earliest|soonest)|no (?:earlier|sooner) than|not (?:close |closing )?before|on or after|or later\b|approximately"
    r"|tentative(?:ly)?|and beyond", re.I)
# Those of them that say so from the next sentence too, as "Applications close January 15. We review on a rolling basis."
_AT_LEAST = re.compile(r"at least|rolling", re.I)
# A cue that says nothing of what closes: "will close", "closes on", "scheduled to close". After a floor it beats the
# floor only in a sentence about applying or the posting, so "The office closes on December 24 for the holidays" or
# "Benefits enrollment will close on March 3" doesn't (#460). Without one, it's a closing date unless what closes is
# plainly something else (`_NOT_THE_POSTING`), as those are, since a posting calls itself many things: "This opportunity
# closes on", "The listing closes on", "This competition closes on", "The window closes on" (#474, func-closes-on).
_BARE_CLOSE = re.compile(r"(?:(?:expected|anticipated|scheduled|planned) to close|will close|clos(?:es?|ing) on)", re.I)
# What closes, right before such a cue, when it's plainly not the posting or applying: a place, a holiday, benefits
# enrollment, a deal or a financial year, with the words that may stand between it and the cue, as in "Our offices,
# which will close on".
_CLOSES_ELSE = (
    r"(?:offices?|buildings?|sites?|campus(?:es)?|facilit(?:y|ies)|premises|stores?|shops?|branch(?:es)?|warehouses?"
    r"|plants?|factor(?:y|ies)|depots?|labs?|laborator(?:y|ies)|clinics?|schools?|librar(?:y|ies)|cafeterias?|canteens?"
    r"|gyms?|car\s+parks?|parking(?:\s+lots?)?|holidays?|enrol(?:l)?ments?|benefits|deals?|acquisitions?|mergers?|takeovers?"
    r"|transactions?|sales?|books|(?:fiscal|financial|tax|school|academic)\s+year|quarter)"
    r"(?:\s+(?:period|season|window|break|shutdown|hours))?")
# A few words that say which one, as in "Our acquisition by Globex", "Our plant in Shelbyville" and "The deal, announced in
# May,". They count only after what opens the clause, since "The posting for our plant in Shelbyville" is the posting.
_WHICH_WORD = (r"(?!(?:and|or|but|this|these|that|which|it|we|you|is|are|was|were|has|have|will|posting|position|role|job|opening"
               r"|vacancy|listing|applications?|opportunity|requisition)\b)[\w'’&.-]+")
_WHICH_ONE = (rf"(?:\s+(?:by|of|with|in|at|on|near|from|between|to)(?:\s+{_WHICH_WORD}){{1,5}}"
              rf"|\s*,?\s+(?:announced|signed|agreed|planned|located|based)(?:\s+{_WHICH_WORD}){{1,5}},?){{1,3}}")
_NOT_THE_POSTING = re.compile(
    rf"(?:\b{_CLOSES_ELSE}|(?:^|[,;]|\b(?:and|but|that|when|while|as|once|after|if))\s*(?:the|our|its|their|this|an?)\s+"
    rf"(?:(?!(?:at|in|for|of|to|on|with|by|from)\b)[\w'’&-]+\s+){{0,3}}?{_CLOSES_ELSE}{_WHICH_ONE})"
    r"(?:\s*,?\s+(?:which|that))?"
    r"(?:\s+(?:is|are|was|will|would|usually|normally|typically|generally|currently|also|then|itself|themselves))*\s*$",
    re.I)
# A place that closes, as the subject of its own clause: "Note: our offices will close on December 24, 2026 and applications
# will be reviewed in January" says nothing of when the posting does, for all that it names applications. "Applications for
# our Madison office will close on" and "The posting for our plant" are the posting.
_PLACE_CLOSES = re.compile(
    r"(?:(?:^|[:,;]|[-–—]\s|\b(?:and|but|while|so|as|that|because|since|when)\b)\s*(?:our|the|all|its|their|these|both)\s+"
    r"(?:(?!(?:at|in|for|of|to|on|with|by|from|applications?|posting|vacancy|roles?|positions?|jobs?|openings?)\b)[\w'’&-]+\s+){0,3}?"
    r"|^\W*(?:(?:note|reminder)\W+)?)"
    r"(?:offices?|buildings?|campus(?:es)?|facilit(?:y|ies)|stores?|shops?|branch(?:es)?|warehouses?|plants?|factor(?:y|ies)|labs?"
    r"|laborator(?:y|ies)|clinics?|schools?|librar(?:y|ies))(?:\s+(?:is|are|was|will|would|usually|normally|also|then))*\s*$", re.I)
# After the date, what says the place closes to applications, and so is the posting after all.
_TO_APPLYING = re.compile(rf"{_FOR_APPLYING.pattern}|^[\s,]*to\s+(?:(?:all|new|further)\s+)?(?:applications?|applicants)\b", re.I)
# Where a board's label starts, as after "Location: Austin |", "Full time ·" or "(", so "Closes on" after one stands alone.
_LABEL_BREAK = re.compile(r"[|•·:(\[]|\s[-–—]\s")
_ABOUT_POSTING = re.compile(
    r"\b(?:applications?|applicants?|apply|applying|candidates?|CVs?|r[eé]sum[eé]s?|candidac(?:y|ies)|submissions?|posting"
    r"|vacanc(?:y|ies)|roles?|positions?|jobs?|adverts?|openings?|postings|requisitions?|search|recruitment|hiring|portal)\b", re.I)
# One of several rounds, right before such a cue, which is applying: "Round 2 closes on January 31".
_ROUND = re.compile(r"\b(?:round|intake|cohort|wave|batch|phase|window|cycle)\s*(?:\d{1,2}|[a-z]|one|two|three|four)?\s*$", re.I)
# How long after a floor date a posting still counts as closing any day. After that it's simply old.
FLOOR_GRACE_DAYS = 14
DECIDE_DAYS = 5  # A deadline this close puts the tailor-or-pass decision on the to-do list.

_DEADLINE_LINE = re.compile(r"\*\*deadline\b", re.I)
_CHECK_LINE = re.compile(r"\*\*check before applying:?\*\*:?\s*(.*)", re.I)
# What a drafting run writes when the posting holds no job (drafting_rules.md, nojob), and the heading older notes gave the
# same thing, only where it's exactly that. A line that says there's nothing to say isn't it.
_NO_JOB = re.compile(r"^\s*(?:[-*+]\s+)?(?:\*\*check before applying:?\*\*:?\s*)?"
                     r"\*\*(?:no job in this posting(?:[:.]\s*(?:\*\*)?|\*\*:?)|(?-i:No actual posting\.)\*\*)\s*(.*?)[\s*]*$", re.I)
_NOTHING_SAID = re.compile(r"(?:none|no|n/?a|not applicable)[.!]?", re.I)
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


def day_first(text: str, place: str = "", places: tuple[str, ...] = (), link: str = "") -> bool:
    """Whether a posting writes 02/04/2027 for 2 April rather than 4 February. Its place decides first: in the US, or in
    Canada, where both are written, it's the month first, and elsewhere abroad the day. A code the US shares with a
    country needs more to say which it is (`_country_way`), which the posting's pay and `link`, where it's posted, can
    give. A town written alone, as boards such as Personio give an office, takes the country of the place of yours it
    matches (`places`, as `your_places` gives them): "Hamburg" is in Germany for someone whose place is "Hamburg,
    Germany". Without a place that says, as for a remote role, pay in euros or pounds means the day first. Otherwise
    it's the US way."""
    # The Census list's time is part of the answer, as a list downloaded since can place a town it couldn't.
    return _day_first(text or "", score.split_country(place)[0], nearby._stamp("place"), tuple(places), link or "")


@lru_cache(maxsize=PER_POSTING)
def _day_first(text: str, place: str, _places: FileStamp, yours: tuple[str, ...] = (), link: str = "") -> bool:
    if place:
        # Each place a posting lists on its own, so a country code that is also a state's, as in "Berlin, DE", names
        # the country it follows, and a US place anywhere in the list still makes it the US way.
        listed = _listed(place, _places)
        parts = [part for part, _dollars, _sibling in listed]
        ways = [_country_way(part, text, link, yours, dollars, sibling=sibling, stamp=_places)
                for part, dollars, sibling in listed]
        ways = [_your_way(part, yours) if way is None else True if way is False and _your_region(part, yours) else way
                for part, way in zip(parts, ways, strict=True)]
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


def _listed(place: str, stamp: FileStamp | None = None) -> list[tuple[str, bool, bool | None]]:
    """Each place a posting lists, with whether pay in dollars can say where it is, and what the others written with
    the same code that a US state shares with a country say it means. Dollars can't say where one is when another is
    plainly in the US or Canada, whose dollars they'd be, as in "Austin, TX | Kassel, DE". The others say the code is
    the country when each of them that's known is known abroad, as Munich is in "Munich, DE | Kassel, DE", and the
    state when each is known there, as Wilmington is in "Wilmington, DE | Felton, DE". A town written with no code
    before "or" shares the code after it, as Munich does in "Munich or Kassel, DE"."""
    pieces = _PLACE_LIST_PIECES.split(place)
    parts, joined = [], []
    for at in range(0, len(pieces), 2):
        if pieces[at].strip():
            parts.append(pieces[at])
            joined.append(at + 2 < len(pieces) and pieces[at + 2].strip() != "" and pieces[at + 1].strip().lower() == "or")
    if len(parts) < 2:
        return [(part, True, None) for part in parts]
    us = [_country_way(part, "", settle=False, stamp=stamp) is False for part in parts]
    codes = [_deciding(part) for part in parts]
    for at in range(len(parts) - 2, -1, -1):
        if not codes[at][1] and joined[at] and codes[at + 1][1]:
            codes[at] = (f"{codes[at][0].strip()}, {codes[at + 1][1]}", codes[at + 1][1])
    known = [_known_where(code, where, stamp) if code in score.COUNTRY_CODES and code not in _MONTH_FIRST_CODES else None
             for where, code in codes]
    listed: list[tuple[str, bool, bool | None]] = []
    for at, part in enumerate(parts):
        said = {known[other] for other in range(len(parts))
                if other != at and codes[other][1] == codes[at][1] and known[other] is not None}
        listed.append((part, not any(us[:at] + us[at + 1:]), said.pop() if len(said) == 1 else None))
    return listed


def _your_way(part: str, yours: tuple[str, ...]) -> bool | None:
    """How the country of the first place of yours that a posting's place matches writes its dates, as `_country_way`
    reads your place, or None when none of yours that names a country matches it."""
    for place in yours:
        way = _country_way(place, "")
        if way is not None and re.search(score.plain_pattern(place, place=True), part, re.I):
            return way
    return None


# The US states' codes that are a region's abroad too (score.REGIONS), as WA is Western Australia's and TN Tamil Nadu's.
_REGION_STATES = frozenset(code for codes in score._REGIONS_OF.values() for code in codes if code in score.US_STATES)


def _your_region(part: str, yours: tuple[str, ...]) -> bool:
    """Whether a place ending in a US state's code that is a region's abroad too, as "Perth, WA", matches a place of yours
    in that country, as "Perth, Australia", the way the score matches it (`score._town_abroad`): then it's there, and
    writes its dates as that country does. A town Pyrite or the Census list knows in the state, as Salem in "Salem,
    OR", never matches one abroad."""
    if not yours or score.US_MARKER.search(part) or _deciding(part)[1] not in _REGION_STATES:
        return False
    return _your_way(part, yours) is True


def _deciding(place: str) -> tuple[str, str]:
    """The place as it's read, with one written code first, as "NL-Utrecht" or "DE-HH-Hamburg", turned to "Utrecht, NL"
    or "Hamburg, HH, DE", and its last part that names a country: a code, a US state's name or a country's name. "" for
    that part when none does."""
    coded = _CODE_FIRST.match(place)
    if coded:
        place = ", ".join(part for part in (coded[3], coded[2], coded[1]) if part)
    for part in reversed([part for part in _PLACE_PARTS.split(place) if part]):
        part = part.strip(" .-–—")
        if re.fullmatch(r"[A-Z]{2}", part):
            if part in _COUNTRY_CODES or part in score.US_STATES or part in _MONTH_FIRST_CODES:
                return place, part
            continue
        if part.lower() in _STATE_NAMES or _COUNTRY_NAME.search(part):
            return place, part
    return place, ""


def _country_way(place: str, text: str, link: str = "", yours: tuple[str, ...] = (), dollars: bool = True,
                 settle: bool = True, sibling: bool | None = None, stamp: FileStamp | None = None) -> bool | None:
    """How the country one place names writes its dates: True for day first, False for month first, None when it names
    no country. The last part that names one decides, so "Lebanon, PA" is in Pennsylvania and "Hamburg, DE, Germany" in
    Germany. A part may be a US state, a country's code or a country's name. A place written code first, as
    "NL-Utrecht" or "DE-HH-Hamburg", is read as "Utrecht, NL" or "Hamburg, HH, DE".

    A code means one place unless it's shared. One that is only a US state's, as TX, is the state, and one that is only
    a country's, as NL, the country. Where a code is shared, the reading the code would give needs something else to
    back it, by `state_or_country` for a US state's (DE, IN, IL, CO, AR, ID) and `_shared_way` for a US territory's or
    Canadian province's (SK, MH, MP, AS, PR). Where nothing backs a US state's, it's the state, or None with `settle`
    false."""
    if score.US_MARKER.search(place):
        return False
    place, part = _deciding(place)
    if not part:
        return None
    if re.fullmatch(r"[A-Z]{2}", part):
        if part in _SHARED_MONTH_FIRST:
            return _shared_way(part, place, text)
        if part in _MONTH_FIRST_CODES:
            return False
        if part in score.COUNTRY_CODES:
            found = state_or_country(part, place, text, link, yours, dollars, sibling, stamp=stamp)
            return bool(found) if settle else found
        return part not in score.US_STATES
    if any(part.lower() == name.lower() for name in score.US_STATES.values()):
        return False
    named = _COUNTRY_NAME.search(part)
    return not named["month"] if named else None


def state_or_country(code: str, place: str, text: str = "", link: str = "", yours: tuple[str, ...] = (),
                     dollars: bool = True, sibling: bool | None = None, pays: tuple[str, ...] | None = None,
                     stamp: FileStamp | None = None) -> bool | None:
    """Whether a code that is both a US state's and a country's, such as DE, names the country, which writes the day
    first. In this order:

    1. A town Pyrite knows abroad (`_TOWNS_ABROAD`, and the cities `score` knows), as Hamburg, names the country.
    2. A town Pyrite knows in that state (`_TOWNS_US`), as Chicago, or one the Census list has there, names the state,
       and so does one that starts or ends with such a town, as "Chicago Loop" or "West Loop Chicago", since the list
       has incorporated places but not their neighbourhoods.
    3. A region's code between the town and the country, as HH in "Hamburg, HH, DE" or "DE-HH-Hamburg", names the
       country.
    4. A place of yours (`yours`) that matches it and names the country or the state in words, as "Kassel, Germany"
       or "Kassel, Delaware", says which, and then what the other places the posting lists with the same code say it
       means (`sibling`, from `_listed`), as Munich does in "Munich, DE | Kassel, DE".
    5. Pay in the country's money names the country, and pay in US dollars the state, unless `dollars` is false, as
       when another place the posting lists is in the US and the dollars could be its. Pay is a figure with its
       currency written beside it (`_pay_currencies`, or `pays` as it gives them), and the first of the two decides.
    6. The posting's `link`, where its host is the country's own (`link_country`), as an employer's careers site on
       .de, names the country, and a US government or university site the state.
    7. Once the list is here, a town that has nothing of it in that state is abroad.
    8. Otherwise nothing says, and it's None: a code with no town, as "Remote - DE", or a town Pyrite doesn't know
       before the list is downloaded, which is only once home and miles are set. `_country_way` reads it as the
       state, as it always was.

    `score.place_code` reads the places you list the same way, with no posting's text, link or places of yours."""
    stamp = stamp or nearby._stamp("place")
    known = _known_where(code, place, stamp)
    if known is not None:
        return known
    for mine in yours:
        said, pattern = _yours_say(code, mine, stamp)
        if said is not None and pattern.search(place):
            return said
    if sibling is not None:
        return sibling
    paid = [currency for currency in (_pay_currencies(text) if pays is None else pays)
            if currency == _CURRENCY.get(code) or (dollars and currency == "USD")]
    if paid:
        return paid[0] != "USD"
    country = link_country(link)
    if country in (code, "US"):
        return country == code
    towns = [town for town, state in nearby.towns_and_states(place) if state == code and not score.REMOTE.search(town)]
    return True if towns and nearby.have("place") else None


def _known_where(code: str, place: str, stamp: FileStamp | None = None) -> bool | None:
    """Whether what Pyrite knows of a place's town says a code a US state shares with a country is the country (True)
    or the state (False), by `state_or_country`'s first three steps, or None when it says neither. `stamp` is the
    Census list's (`nearby._stamp`), when the caller has it."""
    return _known_at(code, place, stamp or nearby._stamp("place"))


@lru_cache(maxsize=5000)
def _known_at(code: str, place: str, _places: FileStamp) -> bool | None:
    if _known_abroad(code, place):
        return True
    towns = [(town, state) for town, state in nearby.towns_and_states(place)
             if state == code and not score.REMOTE.search(town)]
    if any(_known_us(town, state) or _on_census_list(town, state) for town, state in towns):
        return False
    return True if _region_between(place, code) else None


@lru_cache(maxsize=256)
def _yours_say(code: str, place: str, _places: FileStamp) -> tuple[bool | None, re.Pattern[str]]:
    """Whether a place of yours names the country that shares a code with a US state (True), as "Kassel, Germany" or
    "Hamburg, DE", or that state (False), as "Kassel, Delaware" or "Wilmington, DE", in words or by a town Pyrite or the
    Census list knows, or None when it names neither, as "Kassel, DE" before the list is downloaded. With the pattern
    a posting's place is matched against."""
    return _yours_said(code, place), re.compile(score.plain_pattern(place, place=True), re.I)


def _yours_said(code: str, place: str) -> bool | None:
    words = score._place_words(place)
    if len(words) < 2:
        return None
    if words[-1] == code:
        reading = score.place_code(place)[0]
        return True if reading == "country" else False if reading == "state" else None
    country = score._country_at_end(words)
    if country and country[1] == score._BY_CODE.get(code):
        return True
    state = score._state_at_end(words)
    return False if state and state[1] == code else None


def _own_host(link: str) -> str:
    """The host a posting's link is on, or "" for one that says nothing of where its employer is (`_LINK_ANYWHERE`)."""
    try:
        host = (urllib.parse.urlsplit(link.strip()).hostname or "") if link else ""
    except ValueError:  # Not a web address, as "http://[::1" isn't.
        return ""
    return "" if _LINK_ANYWHERE.search(host) or hosts.within(host, hosts.SHARED) else host


def link_country(link: str) -> str | None:
    """The country a posting's link says it's in, as a code, where its host is that country's own and the country
    shares its code with a US state or is the United Kingdom, whose towns so many in the US are named after, or "US" for
    a host only the US has: an employer's careers site or a job board on Germany's .de, say, or one of Indeed's sites
    for one country. None for any other host, as the boards Pyrite reads are on .com or .io for every employer, Lever's on
    .co, and Personio's on .de for employers anywhere."""
    host = _own_host(link)
    if not host:
        return None
    indeed = _INDEED.match(host)
    if indeed:
        return indeed[1].upper()
    return next((code for code, ending in _LINK_ENDINGS if ending.search(host)), None)


def known_abroad(town: str) -> frozenset[str]:
    """The codes of the countries a town, as `nearby.towns_alone` gives it, is a city Pyrite knows in (`_TOWNS_ABROAD`)."""
    return frozenset(code for code, towns in _TOWNS_ABROAD_BY_CODE.items() if town in towns)


def says_abroad(codes: frozenset[str], text: str, link: str) -> bool:
    """Whether a posting in a town known in these countries, with no state, says it's abroad: any pay in other money than
    US dollars, a link on a host of another country's or of theirs, or one of them by name."""
    if set(_pay_currencies(text)) - {"USD"} or link_country(link) not in (None, "US"):
        return True
    host = _own_host(link)
    # A bare .co is any company's.
    if any(host.endswith(f".{code.lower()}") for code in codes - {"CO"}):
        return True
    return _names_one(codes, text)


def _names_one(codes: frozenset[str], text: str, before: str = "") -> bool:
    """Whether a text has one of these countries by name, right after a pattern `before` where that's given."""
    names = {name for code in codes if (country := score._BY_CODE.get(code))
             for name in (country, *score.COUNTRIES[country]) if name == "UK" or not name.isupper()}
    return bool(names) and re.search(rf"{before}\b(?:{'|'.join(map(re.escape, sorted(names)))})\b", text) is not None


_WORK_IN = r"(?i:\b(?:right|eligible|entitled|authori[sz]ed)\s+to\s+(?:live\s+and\s+)?work\s+in\s+(?:the\s+)?(?:republic\s+of\s+)?)"
_WORK_IN_US = re.compile(_WORK_IN + r"(?:United\s+States|USA?\b|U\.\s?S\.)")


def asks_to_work_abroad(town: str, text: str) -> bool:
    """Whether a posting in a town known abroad (known_abroad) asks for the right to work in its country, and not in the US as
    well: "right to work in Ireland" for "Dublin". An office there, or a team, says nothing of where the job is (#944)."""
    return _names_one(known_abroad(town), text, _WORK_IN) and not _WORK_IN_US.search(text)


def _pay_hits(text: str) -> Iterator[re.Match[str]]:
    """`_PAY` in the text, read only around its figures, as a long posting has few and every pay has one. Each stretch
    read runs from just before a figure, with room for the letters and sign before it, as "ARS $ ", to well past the
    last figure near it, past any word or sign after it, as " million", so no match is cut short."""
    start = stop = -1
    for run in _DIGITS.finditer(text):
        if start >= 0 and run.start() - 8 > stop:
            yield from _PAY.finditer(text, start, stop)
            start = -1
        if start < 0:
            start = max(0, run.start() - 8)
        stop = run.end() + 24
    if start >= 0:
        yield from _PAY.finditer(text, start, stop)


@lru_cache(maxsize=64)
def _pay_currencies(text: str) -> tuple[str, ...]:
    """The currencies of the pay a posting's text gives (`_PAY`), in the order it first names each: "USD", "EUR", "INR"
    and so on, or the letters and sign of dollars Pyrite doesn't know, such as "ABC$". A sum in millions or more in a
    currency worth about a dollar or more is left out, as a funding round or revenue. Cached for the few calls that
    judging one posting makes."""
    found: dict[str, None] = {}
    for hit in _pay_hits(text):
        sign, pre = hit["sign"] or hit["after"], hit["pre"]
        if sign == "$" and pre:
            currency = _DOLLARS_OF.get(pre, f"{pre}$")
        elif sign:
            currency = _SIGNS[sign]
        elif hit["code"] or hit["trail"]:
            currency = (hit["code"] or hit["trail"]).replace("NIS", "ILS")
        else:
            currency = "IDR" if hit["rupees"] == "Rp" else "INR"
        figure = hit["f1"] or hit["f2"] or hit["f3"] or hit["f4"] or ""
        whole = re.sub(r"\D", "", re.sub(r"[.,]\d{1,2}$", "", figure)) or "0"
        if currency in _DOLLAR_SIZED and (hit["s1"] or hit["s2"] or hit["s3"] or hit["s4"] or int(whole) >= pay.MOST_PAY):
            continue
        found.setdefault(currency, None)
    return tuple(found)


def readings(place: str, text: str = "", link: str = "", places: tuple[str, ...] = (),
             stamp: FileStamp | None = None) -> tuple[str, str]:
    """`written_out`'s place, without and with `states`, worked out together. `stamp` is the Census list's
    (`nearby._stamp`), when the caller has it."""
    if not place or not _SHARED_CODE.search(place):
        return place or "", place or ""
    stamp = stamp or nearby._stamp("place")
    # Most such places are towns Pyrite knows, as "Chicago, IL", whose pay needn't be read. Only the currencies that can
    # say which are kept, so postings that pay alike share what's cached.
    pays = tuple(currency for currency in _pay_currencies(text or "") if currency in _SAYS) if _unsettled(place, stamp) else ()
    return _written_out(place, pays, link or "", tuple(places), stamp)


def written_out(place: str, text: str = "", link: str = "", places: tuple[str, ...] = (), states: bool = False) -> str:
    """A posting's place with each code that a US state shares with a country, where it's read as the country by
    `state_or_country` with the posting's pay and link and the places you list, written as the country's name:
    "Kassel, DE" paying in euros is "Kassel, Germany". With `states`, a code read as the state, as it is where nothing
    says, is written as the state's name too: "Kassel, Delaware". The filters judge this, so a posting's place is in
    the same country for its score as for its deadline."""
    return readings(place, text, link, places)[states]


def as_country(place: str) -> str:
    """A posting's place with each code a US state shares with a country that nothing but pay or a link could settle
    written as the country, as `written_out` writes it for a posting that pays in that country's money: "Kassel, DE" is
    "Kassel, Germany", where "Wilmington, DE" stays as it is. For a board's listing, which has no pay to read until its
    description is fetched."""
    if not place or not _SHARED_CODE.search(place):
        return place or ""
    stamp = nearby._stamp("place")
    if not _unsettled(place, stamp):
        return place
    return _written_out(place, tuple(_CURRENCY.values()), "", (), stamp)[0]


@lru_cache(maxsize=5000)
def _unsettled(place: str, _places: FileStamp) -> bool:
    """Whether a place lists one with a code a US state shares with a country that what Pyrite knows of its town
    doesn't settle (`_known_where`)."""
    for part in _PLACE_LIST.split(place):
        where, code = _deciding(part)
        if (code in score.COUNTRY_CODES and code not in _MONTH_FIRST_CODES and not score.US_MARKER.search(part)
                and _known_where(code, where, _places) is None):
            return True
    return False


@lru_cache(maxsize=PER_POSTING)
def _written_out(place: str, pays: tuple[str, ...], link: str, yours: tuple[str, ...],
                 _places: FileStamp) -> tuple[str, str]:
    """`written_out`'s place, without and with `states`."""
    listed = iter(_listed(place, _places))
    pieces = _PLACE_LIST_PIECES.split(place)
    states = pieces[:]
    for at in range(0, len(pieces), 2):
        if pieces[at].strip():
            part, dollars, sibling = next(listed)
            pieces[at], states[at] = _written(part, pays, link, yours, dollars, sibling, _places)
    return "".join(pieces), "".join(states)


def _written(part: str, pays: tuple[str, ...], link: str, yours: tuple[str, ...], dollars: bool,
             sibling: bool | None, stamp: FileStamp) -> tuple[str, str]:
    """One place a posting lists, with its code written as the country where it's read as the country, and with it
    written as the state as well where it's read as the state."""
    if score.US_MARKER.search(part):
        return part, part
    place, code = _deciding(part)
    if code not in score.COUNTRY_CODES or code in _MONTH_FIRST_CODES:
        return part, part
    abroad = state_or_country(code, place, "", link, yours, dollars, sibling, pays, stamp)
    name = score._BY_CODE[code] if abroad else score.US_STATES[code]
    if _CODE_FIRST.match(part):
        written = f"{place[:-len(code)]}{name}"
    else:
        at = [found.start() for found in re.finditer(rf"(?<![A-Za-z]){code}(?![A-Za-z])", part)][-1]
        written = f"{part[:at]}{name}{part[at + len(code):]}"
    return (written if abroad else part), written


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
    if (town and _on_census_list(town, code)) or "USD" in _pay_currencies(text) or re.search(r"\bC\$|\bCAD\b", text):
        return False
    return None


@lru_cache(maxsize=5000)
def _known_abroad(code: str, place: str) -> bool:
    """Whether a place names a city abroad that Pyrite knows, after a code that is a US state's or territory's too."""
    return score._foreign(place) or _abroad_town(code, place)


@lru_cache(maxsize=5000)
def town_abroad(place: str) -> bool:
    """Whether a place ends in a code that is a US state's or territory's and a country's too, after a city Pyrite knows
    in that country (`_TOWNS_ABROAD`), as "Hamburg, DE" or "Remote - Bratislava, SK" do. `score._foreign` asks this, so
    the score puts such a place abroad as its deadline does."""
    code = _deciding(place)[1]
    return code in _TOWNS_ABROAD_BY_CODE and _abroad_town(code, place)


@lru_cache(maxsize=20000)
def city_abroad(place: str) -> bool:
    """Whether a place names a city Pyrite knows abroad (`_TOWNS_ABROAD`), with or without its country, as "Hamburg" and
    "Lyon Office" do. With "United States" or a US state after it, as in "Hamburg, Erie County, NY", or right before it, as
    in "IN - Bremen", it's the American town of that name, unless the state's code is the city's own country's, as in
    "Munich, BY, DE" and "DE - Hamburg", or a region's there, as in "TN - Chennai"."""
    plain = "".join(letter for letter in unicodedata.normalize("NFKD", place) if not unicodedata.combining(letter))
    for found in _CITY_ABROAD.finditer(plain):
        rest = score._PLACE_SPLIT.split(re.split(r"[|;]", plain[found.end():], maxsplit=1)[0], maxsplit=1)[0]
        if _US_NEXT.match(rest):
            continue
        town = nearby.normalize(found[0])
        ahead = _US_BEFORE.fullmatch(score._PLACE_SPLIT.split(re.split(r"[|;]", plain[max(0, found.start() - _BEFORE_READ):found.start()])[-1])[-1])
        if ahead and (ahead["of_us"] or not ahead["state"] or not _codes_abroad(ahead["state"], town)):
            continue
        state = score.STATE_AFTER.search(rest)
        if not state or town in _TOWNS_ABROAD_BY_CODE.get(state[1], ()):
            return True
    return False


def _codes_abroad(code: str, town: str) -> bool:
    """Whether a US state's code is also the country's that a city abroad is in, or one of that country's regions'."""
    return any(code == country or code in score.REGIONS.get(score._BY_CODE.get(country, ""), "").split()
               for country, towns in _TOWNS_ABROAD_BY_CODE.items() if town in towns)


def _abroad_town(code: str, place: str) -> bool:
    """Whether a part of a place is a city Pyrite knows abroad after that code (`_TOWNS_ABROAD`)."""
    known = _TOWNS_ABROAD_BY_CODE.get(code, frozenset())
    for part in _PLACE_PARTS.split(place):
        words = nearby.normalize(part).split()
        # "Frankfurt am Main" is Frankfurt.
        if any(" ".join(words[:size]) in known for size in range(len(words), 0, -1)):
            return True
    return False


def in_us(town: str, state: str) -> bool:
    """Whether a town is one Pyrite (`_TOWNS_US`) or the Census list knows in a US state."""
    return _known_us(town, state) or _on_census_list(town, state)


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


def _dates(text: str, days_first: bool = False, short: bool = True) -> list[tuple[int, int, date]]:
    """Each full date written in the text, in its order, with where it starts and ends: those with two digits for their
    year, as 11/30/26, among them where `short`."""
    found = []
    for match in _ISO.finditer(text):
        found.append((match.start(), match.end(), int(match[1]), int(match[2]), int(match[3])))
    for match in _MONTH_FIRST.finditer(text):
        found.append((match.start(), match.end(), int(match[3]), _MONTHS.index(match[1][:3].lower()) + 1, int(match[2])))
    for match in _DAY_FIRST.finditer(text):
        found.append((match.start(), match.end(), int(match[3]), _MONTHS.index(match[2][:3].lower()) + 1, int(match[1])))
    for match in _DASHED.finditer(text):
        if short or len(match[3]) == 4:
            found.append((match.start(), match.end(), int(match[3]) % 100 + 2000, _MONTHS.index(match[2][:3].lower()) + 1, int(match[1])))
    for match in (*_NUMBERED.finditer(text), *(_SHORT_YEAR.finditer(text) if short else ())):
        first, second = int(match[1]), int(match[3])
        by_day = days_first or match[2] == "."
        if (second if by_day else first) > 12:
            by_day = not by_day
        month, day = (second, first) if by_day else (first, second)
        found.append((match.start(), match.end(), int(match[4]) % 100 + 2000, month, day))
    dates = []
    for start, end, year, month, day in sorted(found):
        try:
            dates.append((start, end, date(year, month, day)))
        except ValueError:
            continue
    return dates


def first_date(text: str, days_first: bool = False, short: bool = False) -> date | None:
    """The earliest full date written in the text: 2026-11-08, November 8th, 2026, 8 Nov 2026 or 11/08/2026, which
    `days_first` reads as 11 August, and 11/08/26 too where `short`."""
    return next((when for _start, _end, when in _dates(text, days_first, short)), None)


def _date_end(text: str, short: bool = True) -> int:
    """Where the first date written in the text ends, with or without its year, or 0 when it has none."""
    patterns = (_ISO, _MONTH_FIRST, _DAY_FIRST, _DASHED, _NUMBERED, _NO_YEAR, *((_SHORT_YEAR,) if short else ()))
    found = [match for pattern in patterns if (match := pattern.search(text))]
    return min(found, key=lambda match: match.start()).end() if found else 0


def _guessed(text: str, today: date) -> Iterator[tuple[int, int, date]]:
    """Each month and day written with no year, in the year that puts it nearest today, with where it starts and ends."""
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
            yield match.start(), match.end(), nearest


def _without_year(text: str, today: date) -> date | None:
    """The first month and day written with no year, in the year that puts it nearest today."""
    return next((when for _start, _end, when in _guessed(text, today)), None)


def _moved_date(text: str, days_first: bool, today: date | None) -> tuple[int, date, bool] | None:
    """Of two closing dates in the words after a cue, the new one, where they say it was moved: "extended from December 20,
    2026 to January 31, 2027", "December 20, 2026 (extended to January 31, 2027)", "originally December 20, now January
    31". With where it ends, and whether its year is a guess. None where nothing says so, or the new one comes first."""
    dates = sorted([(*found, False) for found in _dates(text, days_first)]
                   + ([(*found, True) for found in _guessed(text, today)] if today else []))
    for (start, end, old, _), (later, stop, new, guessed) in pairwise(dates):
        between = text[end:later]
        if _FROM_DATE.search(text[:start]) and _TO_DATE.fullmatch(between):
            return stop, new, guessed
        if new > old and not _NOT_MOVED.search(between) and (_NEW_DATE.search(between) or _OLD_DATE.search(text[:start])):
            return stop, new, guessed
    return None


def _moved_after(rest: str, days_first: bool, today: date | None) -> tuple[int, date, bool] | None:
    """The new closing date in the sentence `rest` starts with, where that says the one before it was moved."""
    if not _THEN_MOVED.match(rest):
        return None
    ends = _SENTENCE_END.search(rest, re.match(r"[\s.!?;)*•-]*", rest).end())  # type: ignore[union-attr]
    said = rest[:ends.start()] if ends else rest
    if _NOT_MOVED.search(_FOR_THE_JOB.sub(" ", said)):
        return None
    dates = [(*found, False) for found in _dates(said, days_first)] + ([(*found, True) for found in _guessed(said, today)] if today else [])
    found = _moved_date(said, days_first, today)
    if found or not dates:
        return found
    _start, end, when, guessed = max(dates, key=lambda each: each[2])
    return end, when, guessed


def _day_beside(own: str, following: str, then: str, end: int, when: date, today: date, days_first: bool) -> tuple[int, date] | None:
    """A later day in the words after a closing date that has gone by: where it's another closing date for some, that one and
    where it ends, and where it only may be and is still to come, `when` again, which isn't sure to be the last day then.
    None for none, or for a day that's plainly something else's, as an interview's or the start's is. `own` is the rest of
    the cue's sentence, whose date ends at `end`, with `following` and `then` the two sentences after it."""
    found, other = None, False
    for start, stop, day in _dates(own, days_first):
        if start < end:
            continue
        said = _JOINED.split(own[end:start])[-1]
        plain = _JOIN_WORDS.fullmatch(said) is not None
        # "…to start January 4, 2027, or by January 20, 2027" is another day to apply by, where "interviews on January 4 and
        # January 6" are both interviews.
        other = ((plain and other and not _BY_THEN.search(said)) or bool(_OTHER_DAY.search(said) or _IS_THE_START.match(own, stop))) and not _TAKEN.search(said)
        end = stop
        if not other and day > (found[1] if found else when) and (plain or day >= today):
            found = (stop, day) if plain else (found or (stop, when))
    if found is None and any(day >= today and (_TAKEN.search(near) or not _OTHER_DAY.search(near)) and (near is following or _NEW_DAY.search(near))
                             for near in (following, then) for _start, _stop, day in _dates(near, days_first)):
        found = end, when
    return found


def _later_day(description: str, when: date, today: date | None, days_first: bool) -> tuple[date, bool] | None:
    """The first day after a posting's closing date that it says it still takes applications until, wherever it says so, as a
    board leaves the first day up and adds "Because of the holidays, we'll take applications until January 8, 2027": the first
    still to come, or the last once they've all gone by. With whether its year is a guess. None for none, and for one that's
    only for some, or only may be."""
    named = [(*each, False) for each in _dates(description, days_first)] + ([(*each, True) for each in _guessed(description, today)] if today else [])
    found = None
    for start, end, day, guessed in sorted((each for each in named if each[2] > when), key=lambda each: (each[2], not each[3])):
        since = max(0, start - _LATER_READ)
        said = _SENTENCE_END.split(description[since:start])[-1]
        ends = _SENTENCE_END.search(description, end, end + _LATER_READ)
        whole = said + description[start:ends.start() if ends else end + _LATER_READ]
        if _STILL_TAKEN.search(said) and not _FOR_SOME.search(whole) and not _SOMETHING_ELSE.search(said):
            found = day, guessed
            if today is None or day >= today:
                break
    return found


def _blanked(found: re.Match[str]) -> str:
    return " " * len(found.group(0))


def in_posting(description: str, today: date | None = None, place: str = "",
               places: tuple[str, ...] = (), link: str = "", title: str = "") -> tuple[str | None, bool]:
    """The closing date a posting states, as an ISO date or None, and whether it's firm rather than a floor. Given
    `today`, a date written without a year is read as the one nearest today. That year is a guess, so once the date
    has gone by it isn't firm either: it never passes on a job by itself (`_Reading.gone`). Nor does one only _SHOWN_CUE
    reads. Where a posting says its date was moved, it's the new one, and where it gives two without saying so, the first
    until that has gone by. `place`, where the job is, and `places`, the places you list, say whether 02/04/2027 is 2 April
    or 4 February, as `day_first` reads them with the posting's `link`. Its `title` says whether it's an internship, whose
    deadline is then its own (_for_someone_else)."""
    found = _in_posting(description, today, place, nearby._stamp("place"), tuple(places), link or "", title or "")
    return (found.when.isoformat(), found.firm) if found else (None, True)


def to_keep(description: str, today: date | None = None, place: str = "",
            places: tuple[str, ...] = (), link: str = "", title: str = "") -> tuple[str | None, bool]:
    """in_posting, for a date that will be kept apart from the words it was read in, and so counts as firm once it has gone
    by (`for_stored`): only one that can drop a job."""
    found = _in_posting(description, today, place, nearby._stamp("place"), tuple(places), link or "", title or "")
    if found and found.unsure:
        held, found = found.held, _stated(description, today, place, tuple(places), link or "", title or "")
        if held and found:
            found = found._replace(firm=found.firm and (today is None or found.when >= today))
    return (found.when.isoformat(), found.firm) if found else (None, True)


def held(description: str, today: date, place: str = "", places: tuple[str, ...] = (), link: str = "", title: str = "") -> tuple[str, str]:
    """The closing date gone by of a posting that says it takes applications until a later day, and that day, or "" for each."""
    found = _in_posting(description, today, place, nearby._stamp("place"), tuple(places), link or "", title or "")
    return (found.when.isoformat(), found.later.isoformat()) if found and found.held and found.later else ("", "")


def sentence(description: str, today: date | None = None, place: str = "", places: tuple[str, ...] = (), link: str = "",
             title: str = "") -> str:
    """The sentence that gives the closing date `in_posting` finds, or "" where it finds none."""
    found = _in_posting(description, today, place, nearby._stamp("place"), tuple(places), link or "", title or "")
    return sentence_at(description, *found.at) if found else ""


class _Reading(NamedTuple):
    """One closing date as a posting gives it."""
    when: date
    firm: bool
    gone: bool  # A closing date that has gone by, with a guess for its year or `unsure`, so it isn't firm.
    at: tuple[int, int]  # Where the words that give it are.
    moved: bool = False  # The posting says it's the new date, in place of an older one.
    old: bool = False  # The posting says it's the old one.
    unsure: bool = False  # Not in words that can drop a job (_stated).
    floor: bool = False  # Worded as a floor, such as "at least until".
    later: date | None = None  # The day after it that the posting says it still takes applications until (_later_day).
    held: bool = False  # It has gone by, and that later day hasn't, or may not have, so it doesn't pass on the job.
    put_off: bool = False  # It isn't worded as a floor, it has gone by, and the later day is still to come.


# The dashboard reads every job's deadline on each refresh, from text that rarely changes. The Census list's time is
# part of the key, as `day_first` reads it.
@lru_cache(maxsize=PER_POSTING)
def _in_posting(description: str, today: date | None, place: str, _places: FileStamp,
                yours: tuple[str, ...] = (), link: str = "", title: str = "") -> _Reading | None:
    """What `in_posting` says, with where the words that give the date are, and whether it's a closing date gone by."""
    best: _Reading | None = None
    each = list(_closing_dates(description or "", today, place, yours, link, title))
    for found in each:
        # A floor gives way to a later firm date, as "Applications close March 1" after a priority date of January 15 is the
        # real closing date. Any date gives way to a later one once it has gone by, since a job is never passed on while its
        # posting names a day still to come, or where the posting says which of them is the new one.
        if best is None or (found.when > best.when and (found.moved or best.old or (found.firm and not best.firm)
                                                        or (today is not None and best.when < today))):
            best = found
    if best is None:
        return None
    past = today is not None and best.when < today
    if named := _later_day(description, best.when, today, day_first(description, place, yours, link)):
        later, guessed = named
        best = best._replace(later=later)
        # A job is never passed on while a day it's put off to is still to come, or may be, where its year is a guess. A later
        # day that's a closing date of its own is read as one, above. Once both have gone by the first counts as it would
        # alone, though a floor holds nothing open any more.
        if past and today and later not in [found.when for found in each]:
            over = later < today
            if not over or guessed or best.floor or not (best.firm or best.unsure or best.gone):
                return best._replace(firm=False, gone=over, held=True, put_off=not (over or best.floor))
    if not (best.firm or best.unsure):
        return best
    stated = _stated(description, today, place, yours, link, title)
    if stated and stated.firm and (stated.when <= best.when or (past and today and stated.when < today)):
        return best._replace(unsure=False)
    return best._replace(unsure=True, firm=best.firm and not past, gone=past)


def _stated(description: str, today: date | None, place: str, yours: tuple[str, ...], link: str, title: str = "") -> _Reading | None:
    """The closing date in the words that can drop a job, the _CUE ones read as they stand: the first firm one, unless a floor
    before it is as late. All that `_closing_dates` reads besides, a wording, a move or a day that isn't the job's, can only
    keep one, since a date gone by drops a job only where this one is firm and has gone by too."""
    floor: _Reading | None = None
    for found in _closing_dates(description or "", today, place, yours, link, title, stated=True):
        if found.firm and (floor is None or found.when > floor.when):
            return found
        floor = floor or found
    return floor


def _cues(description: str, stated: bool) -> list[re.Match[str]]:
    """Each cue in a posting, in its order, and with `stated` only those that can drop a job. Where two overlap, that one."""
    sure = list(_CUE.finditer(description))
    if stated:
        return sure
    starts = [cue.start() for cue in sure]
    also = [cue for cue in _SHOWN_CUE.finditer(description)
            if not (before := bisect_left(starts, cue.end())) or sure[before - 1].end() <= cue.start()]
    return sorted([*sure, *also], key=lambda cue: cue.start())


def _closing_dates(description: str, today: date | None, place: str, yours: tuple[str, ...], link: str, title: str = "",
                   stated: bool = False) -> Iterator[_Reading]:
    """Each closing date or floor a posting's words give, in its order, or with `stated` what _stated reads."""
    by_day: bool | None = None
    before, ended = False, 0  # Whether one has been found, and where its date ends.
    for cue in _cues(description, stated):
        named = cue.groupdict()
        after = description[cue.end():cue.end() + _CUE_REACH]
        read = after if stated else _DATED_ASIDE.sub(_blanked, _COUNTED.sub(_blanked, "" if _NO_DATE.match(cue.group(0)[-1:] + after) else after))
        stop = _CUE_STOP.search(read)
        near = read[:stop.start()] if stop else read
        if by_day is None:
            by_day = day_first(description, place, yours, link)
        when, guessed = first_date(near, by_day, short=not stated), False
        if not when and today and not named.get("dated"):
            when, guessed = _without_year(near, today), True
        if not when:
            continue
        own, following = _own_and_next(description[cue.end():cue.end() + 400])
        end, new, moved, doubted = _date_end(near, short=not stated), None, False, False
        if not stated:
            # A date the posting says was moved is the new one, said in the cue's own sentence or the one after it.
            new = _moved_date(_CUE_STOP.split(own, maxsplit=1)[0], by_day, today)
            if new:
                end, when, guessed, moved = *new, True
            else:
                then = _moved_after(description[cue.end() + len(own):cue.end() + 400], by_day, today)
                if then and then[1] > when:
                    (_, when, guessed), moved = then, True
            if not moved and not guessed and today and when < today:
                then_said = _own_and_next(description[cue.end() + len(own):cue.end() + 400].lstrip(" \n.!?;"))[1]
                if beside := _day_beside(own, following, then_said, end, when, today, by_day):
                    doubted, (end, when) = beside[1] == when, beside  # Another day beside it may be the closing date.
        # "The deadline is 15 October for phase one" may be any deadline at all. Tied to applying in its own sentence,
        # it's the closing date. Otherwise it counts only with nothing but a time after its date, and then it's firm
        # only after a sentence about applying. Without one it isn't sure enough to pass on the job by itself, so it's
        # read as a floor: shown, but never a reason to drop.
        unsure = False
        sentences = _SENTENCES.split(description[max(0, cue.start() - 200):cue.start()])
        if named.get("loose"):
            rest = own[end:] if new else near[end:]
            time = _TIME_AFTER.match(rest)
            rest = rest[time.end():] if time else rest
            if not _APPLY_WORD.search(f"{sentences[-1]} {near}") and not _FOR_APPLYING.match(rest):
                if re.search(r"\w", rest):
                    continue  # "The deadline is 15 October for phase one" names what it's for, and it isn't applying.
                unsure = len(sentences) < 2 or not _APPLY_WORD.search(sentences[-2])
        elif named.get("bare"):
            if _LAST_NIGHT.search(description, max(0, cue.start() - _NIGHT_NEAR), cue.end() + _NIGHT_NEAR):
                continue
        elif named.get("told") is not None:
            if _SOMETHING_ELSE.search(re.split(r"[|•·]", sentences[-1])[-1] + cue.group(0)):
                continue
        elif not stated and _SENDS_ELSE.search(cue.group(0)) and not _SENDS_THIS.search(cue.group(0)):
            continue
        theirs = _for_someone_else(sentences[-1], cue.group(0) + own[:end], own[end:], following, by_day,
                                   lambda: _an_internship(title, description))
        if theirs:
            continue
        # A date for priority or a first round, or one that applications needn't be in by, is a floor: the posting stays
        # open after it, and passing on it then would drop an open job. So is one the next sentence says the job stays
        # open past until it's filled. One it may close before once it's filled is still the last day.
        soft = bool(_SOFT.search(f"{sentences[-1]} {cue.group(0)} {near}")) or bool(named.get("received") and not _MUST.search(cue.group(0)))
        # "Or until the position is filled" sits past the stop, so the floor test reads the whole sentence.
        worded = (soft or bool(_FLOOR.search(_CLOSES_EARLY.sub(" ", cue.group(0) + own)))
                  or bool(_AT_LEAST.search(after)) or _stays_open(following) or _open_until_filled(sentences)
                  or bool(_BONUS_BEFORE.search(sentences[-1]) or _BONUS_AFTER.match(own[_date_end(own, short=not stated):])))
        floor = unsure or doubted or worded or theirs is None
        # "The office closes on December 24" says nothing of the posting, so the floor stands, and with no floor it's no
        # closing date either (#474). Anything else that closes, as "This opportunity closes on 3 February", or nothing
        # at all, as the label "Closing on 3 February", is the posting (func-closes-on).
        # Where another cue follows in its sentence, only the words up to this one's date are about it: "The deal closes on
        # November 30, and applications close January 15" closes on January 15.
        follows = any(cues.search(description, cue.end(), cue.end() + len(own)) for cues in ((_CUE,) if stated else (_CUE, _SHOWN_CUE)))
        about = own[:_date_end(own, short=not stated)] if follows else own
        if _BARE_CLOSE.fullmatch(cue.group(0)):
            if not stated and _PLACE_CLOSES.search(sentences[-1]) and not _TO_APPLYING.match(near[_date_end(near):]):
                continue
            # What the sentence said before its last date was about that date: "Applications close November 30, and the deal
            # closes on January 15".
            since = description[max(ended, cue.start() - len(sentences[-1])):cue.start()]
            if not stated and before and _NOT_THE_POSTING.search(since) and not _ABOUT_POSTING.search(f"{since} {about}"):
                continue
            if (not _ABOUT_POSTING.search(f"{sentences[-1]} {cue.group(0)} {about}")
                    and (stated or not (before and _ROUND.search(sentences[-1])))
                    and (before or _NOT_THE_POSTING.search(_LABEL_BREAK.split(sentences[-1])[-1]))):
                continue
        before, ended = True, cue.end() + _date_end(near)
        if not moved and not doubted and comes_before(cue.group(0) + near[:_date_end(near, short=not stated)], own[end:]):
            when -= timedelta(days=1)
        gone = not floor and guessed and today is not None and when < today
        yield _Reading(when, not floor and not gone, gone, (cue.start(), cue.end() + end),
                       moved or bool(_NEW_LABEL.search(sentences[-1])), bool(_OLD_LABEL.search(sentences[-1])), cue.re is _SHOWN_CUE, worded)


_IN_NUMBERS = re.compile(r"(?<![\d/])\d{1,2}/\d{1,2}(?!\d)")
_BEFORE_A_DAY = re.compile(r"(?<!or )(?<!not )\bbefore\s*:?\s+(?:the\s+)?(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day,?\s+)?(?:the\s+)?$", re.I)


def comes_before(dated: str, after: str) -> bool:
    """Whether the date that ends `dated` is said to be the day after the last one: "Apply before January 20" ends on the 19th. Not
    "on or before January 20", nor where a time follows, since "before January 20 at noon" leaves that morning."""
    dated = dated[-120:]
    patterns = (_IN_NUMBERS, _ISO, _MONTH_FIRST, _DAY_FIRST, _DASHED, _NUMBERED, _SHORT_YEAR, _NO_YEAR)
    starts = [match.start() for pattern in patterns for match in pattern.finditer(dated)
              if match.end() == len(dated)]
    if not starts or not _BEFORE_A_DAY.search(dated[:min(starts)]):
        return False
    return not re.search(r"\w", time[0] if (time := _TIME_AFTER.match(after)) else "")


def _own_and_next(rest: str) -> tuple[str, str]:
    """The rest of a cue's sentence, from the text just after the cue, and the sentence after that."""
    first = _SENTENCE_END.search(rest)
    if not first:
        return rest, ""
    after = rest[first.end():].lstrip()  # A full stop at the end of its line is one end, not two with nothing between them.
    second = _SENTENCE_END.search(after)
    return rest[:first.start()], after[:second.start()] if second else after


def _stays_open(sentence: str) -> bool:
    """Whether a sentence says applications are taken, or the posting stays open, until it's filled: "Applications will be
    accepted until the position is filled", "Open until filled", or that hiring goes on past the date before it. Not
    "Interviews will be held until the role is filled" or "This vacancy may close early once filled"."""
    sentence = _CLOSES_EARLY.sub(" ", sentence)
    if _GOES_ON.search(sentence) and not _STOPS_THEN.search(sentence):
        return True
    return bool(_FILLED.search(sentence)) and bool(_STAYS_OPEN.search(_FILLED.sub(" ", sentence)))


def _open_until_filled(before: list[str]) -> bool:
    """Whether the words before a cue in its own sentence, or the sentence before that, say the posting stays open until it's
    filled, so the date is no last day: "Open until filled. Application deadline: December 20, 2026"."""
    said = [before[-1], next((sentence for sentence in reversed(before[:-1]) if re.search(r"\w", sentence)), "")]
    return any(_stays_open(sentence) and _OPEN_UNTIL_FILLED.search(sentence) and not _NOT_PAST.search(sentence) for sentence in said)


@lru_cache(maxsize=PER_POSTING)
def _an_internship(title: str, description: str) -> bool | None:
    """Whether a posting is for an internship, by its title or what it says of itself, or None where it may be."""
    if _IS_INTERNSHIP.search(title) or _SAYS_INTERNSHIP.search(description):
        return True
    if not _LONG_INTERNSHIP.search(description):
        return False
    return True if _IS_LONG_INTERNSHIP.search(description) and not _IS_A_ROLE.search(description) else None


def _for_someone_else(before: str, dated: str, after: str, following: str, days_first: bool, internship: Callable[[], bool | None]) -> bool | None:
    """Whether a date is one its own sentence gives to people who work there already, to an internship when the posting isn't
    one, or to a referral bonus, and so is no closing date of the job's: "Internal applicants: please apply by December 20,
    2026". None where it may be the job's: an internship's, in a posting that may be for that one. `before` is the sentence
    up to the cue, `dated` the cue to the end of its date and `after` the rest, with the sentence `following`. Not where that
    sentence is for everyone, or a later day beside it is, as in "December 20 for internal candidates and January 31 for all
    others", where the two are read together (_day_beside)."""
    theirs = _given_to_others(before, dated, after, internship)
    if theirs is False:
        return False
    near = after if _dates(after, days_first) else following if not _CUE.search(following) else ""
    beside = any(not _OTHER_DAY.search(near[:start]) for start, _end, _when in _dates(near, days_first))
    return False if beside else theirs


def _given_to_others(before: str, dated: str, after: str, internship: Callable[[], bool | None]) -> bool | None:
    """_for_someone_else by the date's own sentence, whatever other day is beside it."""
    whole = before + dated + after
    for match in reversed(list(_NEW_CLAUSE.finditer(before))):
        said, joined = before[:match.start()], match.group(0).strip()
        if (joined == "," and _INTRO.match(said)) or (joined in ("-", "–", "—") and _FOR_INSIDERS.fullmatch(said)):
            continue  # "For internal applicants, applications close" and "Internal applicants - apply by" are one clause.
        before = before[match.end():]
        break
    clause, rest = before + dated, after[found.end():] if (found := _TIME_AFTER.match(after)) else after
    inside = "(" + rest if found and found[0].count("(") > found[0].count(")") else rest  # "(5:00 PM for internal applicants)".
    theirs = _FOR_INSIDERS.search(clause) or any(said.match(there) for said in (_THEN_INSIDERS, _BRACKET_INSIDERS) for there in (after, inside))
    if ((theirs and not _FOR_ALL.search(whole))
            or _FOR_REFERRAL.search(clause) or _THEN_REFERRAL.match(rest)):
        return True
    if not _INTERNSHIP.search(clause) or _BESIDE_INTERNSHIP.search(whole) or (own := internship()):
        return False
    return None if own is None or not _OTHER_INTERNSHIP.search(clause) else True


def _only_for_others(description: str, day: date, days_first: bool, title: str, today: date) -> bool:
    """Whether a posting gives a day, wherever it names it, only to somebody else (_given_to_others)."""
    found = False
    for start, end, when in (*_dates(description, days_first), *_guessed(description, today)):
        if when != day:
            continue
        before = _SENTENCE_END.split(description[max(0, start - _LATER_READ):start])[-1]
        after = _own_and_next(description[end:end + _LATER_READ])[0]
        if later := _dates(after, days_first):  # "December 20 for internal candidates and January 31 for all others".
            after = _NEW_CLAUSE.split(after[:later[0][0]])[0]
        if not _given_to_others(before, description[start:end], after, lambda: _an_internship(title, description)):
            return False
        found = True
    return found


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


def no_job(text: str) -> str | None:
    """What a job's notes say the posting holds in place of a job, "" when they say only that it holds none, or None when
    they don't say so."""
    for line in text.splitlines():
        if (found := _NO_JOB.match(line)) and not _NOTHING_SAID.fullmatch(found[1]):
            return found[1]
    return None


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
            firm = not _FLOOR.search(_CLOSES_EARLY.sub(" ", line))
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


_cache: dict[tuple[Path, bool], tuple[FileStamp, tuple[str | None, bool, list[tuple[str, str]]]]] = {}


def _notes(folder: Path, days_first: bool = False) -> tuple[str | None, bool, list[tuple[str, str]]]:
    path = folder / "notes.md"
    try:
        now = path.stat()
    except OSError:
        return None, True, []
    stamp: FileStamp = (str(path), now.st_mtime, now.st_size)  # The size too: two writes can have one time (#902).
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
            places: tuple[str, ...] = (), link: str = "", title: str = "") -> dict[str, Any]:
    """A job's deadline and the things to settle before applying. Returns deadline (ISO or None), deadline_firm,
    days_to_deadline, deadline_gone, deadline_unsure, deadline_later (ISO or None: the day after the deadline that the
    posting says it still takes applications until, which keeps the job until it has gone by too), deadline_later_days (to
    that one), deadline_put_off (a closing date has gone by and that day hasn't), blockers as whole sentences, and
    blocker_labels, the short label of each, keyed by its sentence, which a list shows in its place.

    A deadline in the notes wins: it was read from the whole posting, or set by you, where the posting's own words
    are matched by pattern. The posting's is the fallback for a job with no notes yet. Notes that restate the
    posting's floor date without its "at least" don't make it firm, since the posting's own words say it isn't. Nor do
    notes with a day the posting gives only to somebody else, such as internal applicants: the job's own day counts then,
    where it gives one.
    A closing date you set on the job's panel, `closes_on`, wins over both, and is firm. `place` is where the job is,
    which says how the posting, and the notes read from it, write a date in numbers, with the places you list
    (`places`) for a town written alone, and the posting's `link` for a code a US state shares with a country. `title` is
    the job's, for a posting that gives an internship's deadline.
    """
    when, firm, blockers = _notes(folder, day_first(description, place or "", places, link)) if folder else (None, True, [])
    posted, posted_firm = in_posting(description, today, place or "", places, link, title)
    read = _in_posting(description, today, place or "", nearby._stamp("place"), tuple(places), link or "", title or "")
    if closes_on:
        when, firm = closes_on, True
    elif not when:
        when, firm = posted, posted_firm
    elif when == posted:
        firm = firm and posted_firm
    elif _only_for_others(description, date.fromisoformat(when), day_first(description, place or "", places, link), title or "", today):
        when, firm = (posted, posted_firm) if posted else (when, False)
    days = (date.fromisoformat(when) - today).days if when else None
    # A closing date gone by that has no year, or is only in words that may be about something else (`deadline_unsure`): not a
    # floor, though no surer a reason to pass on the job.
    gone = bool(read and read.gone and when == posted and not closes_on)
    later = read.later if read and when == posted and not closes_on else None
    return {"deadline": when, "deadline_firm": firm, "days_to_deadline": days, "deadline_gone": gone,
            "deadline_unsure": bool(gone and read and read.unsure),
            "deadline_later": later.isoformat() if later else None, "deadline_later_days": (later - today).days if later else None,
            "deadline_put_off": bool(later and read and read.put_off),
            "blockers": [whole for _label, whole in blockers], "blocker_labels": {whole: label for label, whole in blockers}}


def for_stored(job: dict[str, Any], folder: Path | None, today: date, places: tuple[str, ...] = ()) -> dict[str, Any]:
    """for_job for a job as the database has it. Where a board check found that its board has moved the date since, the
    job's `board_closes_on` has the new one, or "" for a posting that gives none any more (#764). It wins over the notes and
    the stored text, both read from the posting as it was, and the date you set wins over it."""
    yours, board = job.get("closes_on"), job.get("board_closes_on")
    # Keep it overruled the posting's own words, and the date is among them, so only one you set passes on the job (#775).
    kept = bool(job.get("kept_anyway")) and not yours
    place, link, title = job.get("location") or "", job.get("url") or "", job.get("title") or ""
    found = for_job(job.get("description") or "", folder, today, yours or board, place, places, link, title)
    if board and not yours:
        # The board's date with a later day beside it in the board's own words passes on the job only when it does there.
        read = for_job(job.get("board_text") or job.get("description") or "", None, today, None, place, places, link, title)
        if read["deadline"] == board and read["deadline_later"]:
            found.update({key: value for key, value in read.items() if key.startswith("deadline")})
    if board == "" and not yours:
        found.update(deadline=None, deadline_firm=True, days_to_deadline=None, deadline_gone=False, deadline_unsure=False,
                     deadline_later=None, deadline_later_days=None, deadline_put_off=False)
    return {**found, "deadline_kept": kept}


def expired(info: dict[str, Any]) -> bool:
    """Whether a job's firm deadline has passed, which makes it a pass. A floor that has passed doesn't, nor does the
    date of a posting you kept in spite of what it says."""
    days = info.get("days_to_deadline")
    return days is not None and days < 0 and bool(info.get("deadline_firm", True)) and not info.get("deadline_kept")


def past(info: dict[str, Any]) -> bool:
    """Whether a posting's closing date has gone by, sure or not, so it's never put forward: what `expired` says, and one you
    kept anyway or whose year is a guess. A floor gone by isn't, nor a day in words that may be about something else."""
    days = info.get("days_to_deadline")
    return (days is not None and days < 0 and not info.get("deadline_unsure")
            and bool(info.get("deadline_firm", True) or (info.get("deadline_gone") and not info.get("deadline_put_off"))))


def decide_soon(info: dict[str, Any], window: int = DECIDE_DAYS) -> bool:
    """Whether the tailor-or-pass decision is due: the deadline is within the window, or a floor date has just passed.
    Not once a closing date has gone by, though one with no year or in unsure words is no reason to pass on the job either."""
    days = info.get("days_to_deadline")
    if days is None:
        return False
    if days < 0:
        return not info.get("deadline_firm", True) and not info.get("deadline_gone") and days >= -FLOOR_GRACE_DAYS
    return days <= window


def both_gone(info: dict[str, Any]) -> bool:
    """Whether a posting's closing date and the later day it says it takes applications until have both gone by."""
    return bool(info.get("deadline_later")) and (info.get("deadline_later_days") or 0) < 0


def label(iso: str) -> str:
    when = date.fromisoformat(iso)
    return f"{when:%b} {when.day}"
