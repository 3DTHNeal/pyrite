"""Read one posting from its web address, for a posting you add yourself.

Most careers pages carry the posting twice: once for people, and once as schema.org JobPosting data for search engines.
The data is read first, since it names the company, title and place outright. A page without it gives its heading and
its visible text, less the menus around it. A link to a job on a board the page only embeds (`ashby_jid`, `gh_jid`) is
read from that board, since the page holds only what the company says of itself (#879). Nothing here signs in anywhere,
and a page that builds itself in the browser or sits behind a sign-in is reported as unreadable rather than guessed at.

The address comes from whoever is using the dashboard, so only public web addresses are fetched: a link to this
computer or the network it's on is refused, on the first request and on every redirect.

A page can hold other jobs than the link's: similar ones in its data, or every opening, where a closed posting's link leads
on to the company's list. Neither is taken for the posting. The form would save another job's text under this link.
"""
import html
import http.client
import json
import re
import urllib.error
from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs, parse_qsl, unquote, urljoin, urlparse

from . import net, score
from .postings import workday_posting
from .sources import Posting, _Text, fetch_ashby, find_comp, greenhouse_detail, html_to_text, is_workday_closed, remote_in, strip_invisible, workday_detail

TIMEOUT = 20  # Seconds per connection and per read. Someone is waiting on the dialog.
MAX_BYTES = 3_000_000  # A posting page is tens of kilobytes. Past this it's something else.
MAX_DESCRIPTION = 60_000  # Characters kept. Longer text is the page's furniture, not the posting.
MIN_PAGE_TEXT = 400  # Visible text shorter than this is a shell the browser fills in, not a posting.
MAX_FIELD = 200  # The dashboard's limit on a company, title or location.
PASTE = "Paste the description in yourself."
PAGE_TYPES = ("text/html", "application/xhtml+xml")
PRIVATE = "That link points at this computer or a private network, so Pyrite won't read it."
# Parts of a page that are never the posting.
FURNITURE = {"nav", "header", "footer", "aside", "form", "button", "select", "svg", "dialog", "iframe"}
JSON_LD = re.compile(r"<script\b[^>]*\btype\s*=\s*[\"']?application/ld\+json[\"']?[^>]*>(.*?)</script>", re.S | re.I)
# A Workday posting's address: the tenant, its data center, the site, and the posting's path under it.
WORKDAY = re.compile(r"https://([\w-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([\w-]+)(/job/[^?#]+)")
# How a careers page's link names a job on the board it embeds, and the shape its number has there. Nothing else from the
# link goes into a board's address.
EMBEDDED = {"gh_jid": re.compile(r"\d{1,20}"), "ashby_jid": re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")}
# How the page names the board: the embed's own script or frame, or a link to the board. The name is all that's taken from
# it, since each board is read at its feed's own address (sources.py), never at a host the page gives.
BOARD_NAMED = {
    "gh_jid": re.compile(r"\b(?:job-)?boards\.greenhouse\.io/(?:embed/[\w/]{1,60}\?(?:[^\"'\s<>]{0,300}?&)?for=|(?!embed\b))([\w-]{1,100})"
                         r"|\bboards-api\.greenhouse\.io/v1/boards/([\w-]{1,100})", re.I),
    "ashby_jid": re.compile(r"\b(?:jobs\.ashbyhq\.com|api\.ashbyhq\.com/posting-api/job-board)/([\w.%-]{1,200})", re.I),
}
BOARD_NAME = re.compile(r"[^\W_][\w .-]{0,99}")
MOST_BOARDS = 3  # A page names its own board, and perhaps a parent company's.
NOT_HERE = ("That page shows its jobs from a board on another site and doesn't hold the posting itself, and Pyrite couldn't read it from "
            f"that board. It may be closed. {PASTE}")
SEVERAL = f"That page describes several jobs, and Pyrite can't tell which one the link is for. {PASTE}"
LISTED = f"That link leads to the company's list of jobs, so the posting may be closed. {PASTE}"
# The last part of the address of a page that lists jobs, rather than describing one.
LISTS = {"career", "careers", "job", "jobs", "opening", "openings", "position", "positions", "vacancy", "vacancies", "opportunities", "roles",
         "search", "join", "join-us", "work-with-us", "current-openings", "open-positions", "open-roles", "all-jobs", "job-search", "jobsearch"}
# The names an address gives its job's own number or words by, as in "?job=42".
SAYS_WHICH = {"job", "jobid", "job_id", "id", "jid", "jk", "position", "posting", "opening", "vacancy", "req", "reqid", "requisition", "role", "slug"}
# Words in the heading of a page that lists jobs or tells of the company, and not in a job's title.
NOT_A_TITLE = {"career", "careers", "jobs", "openings", "positions", "vacancies", "opportunities", "roles", "join", "us", "we", "our", "welcome", "team"}
# The headings of the sections a posting has, one of each kind.
SECTIONS = (r"^\W*(?:(?:key |your )?responsibilities|what you['’]ll (?:do|be doing)|the role"
            r"|about (?:the|this) (?:role|job|position)|(?:key )?duties|job description)\b.{0,30}$",
            r"^\W*(?:(?:minimum |basic |preferred |your )?(?:requirements|qualifications|skills)"
            r"|what (?:you['’]ll|you) (?:need|bring)|what we['’]re looking for|who you are|about you)\b.{0,30}$",
            r"\b(?:apply (?:now|for this (?:job|role|position)|by|before)|submit (?:your )?(?:application|r[eé]sum[eé]))\b")
# Words a page's title has around a job's own title, besides the employer's, the place's and the site's.
AROUND = {"a", "an", "and", "apply", "at", "career", "careers", "for", "hiring", "hybrid", "in", "is", "job", "jobs", "now", "of", "on", "onsite",
          "opening", "position", "remote", "role", "site", "the", "to", "us", "usa"}
PER = {"YEAR": "per year", "HOUR": "per hour", "MONTH": "per month", "WEEK": "per week", "DAY": "per day"}


# What `answer` finds at a posting's link. No answer it can be sure of is "".
GONE, UP, MOVED = "gone", "up", "moved"


class Unreadable(ValueError):
    """Why a link gave no posting, in words the dashboard can show."""


class Page(str):
    """A page's HTML, with the address it was read at, which a redirect can make another than the one asked for."""
    url = ""

    def __new__(cls, markup: str, url: str) -> "Page":
        made = super().__new__(cls, markup)
        made.url = url
        return made


def _check_public(url: str) -> None:
    """Refuse an address that isn't a web page on the public internet, in words the dashboard can show."""
    try:
        net.check_public(url)
    except net.NotWeb:
        raise Unreadable("That isn't a web address. A link starts with https://.") from None
    except net.NotPublic:
        raise Unreadable(PRIVATE) from None
    except OSError:
        raise Unreadable(f"Couldn't find the site {urlparse(url).hostname}. Check the link, or your connection.") from None


def fetch_page(url: str) -> Page:
    """The HTML at a public web address, and the address it ended at. net.fetch holds the connection, and every redirect, to public addresses."""
    _check_public(url)
    try:
        page = net.fetch(url, max_bytes=MAX_BYTES, timeout=TIMEOUT, public_only=True, types=PAGE_TYPES,
                         headers={"Accept": "text/html,application/xhtml+xml"})
    except urllib.error.HTTPError as err:
        err.close()
        if err.code in (401, 403):
            raise Unreadable(f"The site refused to show that page ({err.code}). It may need a sign-in. {PASTE}") from None
        if err.code in (404, 410):
            raise Unreadable(f"The site has no page at that link ({err.code}). The posting may be closed.") from None
        raise Unreadable(f"The site answered with an error ({err.code}). Try again, or paste the description in.") from None
    except net.NotPublic:
        raise Unreadable(PRIVATE) from None
    except net.NotWeb:  # A redirect to ftp: or the like.
        raise Unreadable("That link leads somewhere that isn't a web address. Paste the description in yourself.") from None
    except net.WrongType as err:
        raise Unreadable(f"That link is a file ({err.content_type}), not a web page. {PASTE}") from None
    except net.TooLarge:
        raise Unreadable(f"That page is too large to be one posting. {PASTE}") from None
    except (OSError, http.client.HTTPException, EOFError):
        raise Unreadable(f"Couldn't reach {urlparse(url).hostname}. Check your connection, or paste the description in.") from None
    try:
        return Page(page.body.decode(page.charset or "utf-8", "replace"), page.url)
    except LookupError:  # A character set Python hasn't heard of.
        return Page(page.body.decode("utf-8", "replace"), page.url)


def _line(value: object) -> str:
    """One field as a single trimmed line, or nothing if it isn't text. Some sites escape a name once more than the page
    needs, so it arrives as "Smith &amp; Sons"."""
    if not isinstance(value, str):
        return ""
    value = re.sub(r"&(?:#\d{1,7}|#[xX][0-9a-fA-F]{1,6}|[A-Za-z]\w{1,30});", lambda found: html.unescape(found[0]), value)
    return re.sub(r"\s+", " ", strip_invisible(value)).strip()[:MAX_FIELD]


def _name(value: object) -> str:
    """A schema.org thing's name, whether it came as text or as an object."""
    return _line(value.get("name")) if isinstance(value, dict) else _line(value)


def _job_postings(markup: str) -> list[dict[str, Any]]:
    """Every JobPosting in a page's structured data, wherever it's nested."""
    found: list[dict[str, Any]] = []

    def walk(node: object) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            kinds = node.get("@type")
            if "JobPosting" in (kinds if isinstance(kinds, list) else [kinds]):
                found.append(node)
            walk(node.get("@graph"))

    for block in JSON_LD.findall(markup):
        try:
            # Not strict, because Workday leaves raw line breaks inside its strings.
            walk(json.loads(block, strict=False))
        except ValueError:
            continue
    return found


def _place(place: object) -> str:
    """One jobLocation as "City, State", or the country when that's all it gives."""
    address = place.get("address") if isinstance(place, dict) else place
    if not isinstance(address, dict):
        return _line(address)
    town = ", ".join(filter(None, (_line(address.get("addressLocality")), _line(address.get("addressRegion")))))
    return town or _name(address.get("addressCountry"))


def _where(location: str) -> str:
    """A board's place as one line, with the country beside a remote one kept apart from it (`score.with_country`)."""
    place, country = score.split_country(location)
    return score.with_country(_line(place), country) if country else _line(place)


def _location(job: dict[str, Any]) -> str:
    places = job.get("jobLocation")
    named = [_place(place) for place in (places if isinstance(places, list) else [places])]
    unique = list(dict.fromkeys(filter(None, named)))
    if _line(job.get("jobLocationType")).upper() == "TELECOMMUTE" and not any("remote" in place.lower() for place in unique):
        unique.append("Remote")
    if unique == ["Remote"]:
        # Who may apply, where the page's data says it's one country, not a state or several.
        asked = job.get("applicantLocationRequirements")
        asked = asked if isinstance(asked, list) else [asked]
        countries = [each for each in asked if not isinstance(each, dict) or each.get("@type") in (None, "Country")]
        if len(asked) == len(countries) == 1:
            unique = [remote_in("Remote", "remote", countries[0])]
    return " | ".join(unique)[:MAX_FIELD]


def _pay(job: dict[str, Any]) -> str:
    """baseSalary as a range in dollars, such as "$120,000 - $150,000 per year", or nothing if it isn't one."""
    salary = job.get("baseSalary")
    value = salary.get("value") if isinstance(salary, dict) else None
    if not isinstance(salary, dict) or not isinstance(value, dict) or _line(salary.get("currency")).upper() != "USD":
        return ""
    try:
        low, high = float(value["minValue"]), float(value["maxValue"])
    except (KeyError, TypeError, ValueError):
        return ""
    if not 0 < low <= high:
        return ""
    per = PER.get(_line(value.get("unitText")).upper(), "")
    amount = "{:,.0f}" if low >= 1000 else "{:,.2f}"
    return f"${amount.format(low)} - ${amount.format(high)} {per}".strip()


def _from_data(job: dict[str, Any]) -> dict[str, Any]:
    raw = job.get("description")
    raw = raw if isinstance(raw, str) else ""
    # Some sites escape the description's HTML a second time, so it arrives as "&lt;p&gt;" with no tags at all.
    description = html_to_text(raw, escaped="<" not in raw and "&lt;" in raw)
    pay = _pay(job)
    if pay and not find_comp(description):
        description = f"{description}\n\nPay: {pay}".strip()
    return {"company": _name(job.get("hiringOrganization")), "title": _line(job.get("title")),
            "location": _location(job), "description": description}


class _PageText(_Text):
    """A page's visible text without its menus, forms and footer."""

    @staticmethod
    def _is_hidden(tag, attrs):
        return tag in FURNITURE or _Text._is_hidden(tag, attrs)


class _Head(_Text):
    """The first heading, and what the page says its title is."""

    def __init__(self):
        super().__init__()
        self.h1: list[str] | None = None
        self.title: list[str] | None = None
        self.og_title = ""
        self._into: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "meta":
            attr = dict(attrs)
            if (attr.get("property") or attr.get("name")) == "og:title" and not self.og_title:
                self.og_title = attr.get("content") or ""
        elif tag == "h1" and self.h1 is None and not self._is_hidden(tag, attrs):
            self.h1 = self._into = []
        elif tag == "title" and self.title is None:
            self.title = self._into = []

    def handle_endtag(self, tag):
        if tag in ("h1", "title"):
            self._into = None

    def handle_data(self, data):
        if self._into is not None:
            self._into.append(data)


def _head(markup: str) -> _Head:
    head = _Head()
    head.feed(markup)
    head.close()
    return head


def _is_at(job: dict[str, Any], address: str) -> bool:
    """Whether a posting's data gives this address as its own. Whatever else the address carries, such as `utm_source`, is
    only where it was shared."""
    own = job.get("url")
    if not address or not isinstance(own, str) or not own.strip():
        return False
    try:
        own = urljoin(address, own.strip())
        return _place_of(own) == _place_of(address) and set(parse_qsl(urlparse(own).query)) <= set(parse_qsl(urlparse(address).query))
    except ValueError:
        return False


def _words(*said: str) -> list[str]:
    return re.findall(r"[^\W_]+(?:[+#]+)?", " ".join(said).casefold())


def _is_titled(job: dict[str, Any], heading: str, site: str) -> bool:
    """Whether a page's heading is this job's title, with at most the employer, the place and the site named around it. A
    heading that says more is another job's: "Firmware Engineer" isn't "Senior Firmware Engineer"."""
    title, said = " ".join(_words(_line(job.get("title")))), " ".join(_words(heading))
    before, found, after = f" {said} ".partition(f" {title} ")
    around = {*AROUND, *_words(_name(job.get("hiringOrganization")), _location(job), site)}
    return bool(title and found) and {*before.split(), *after.split()} <= around


def _own_posting(postings: list[dict[str, Any]], markup: str, addresses: list[str]) -> dict[str, Any]:
    """The one of a page's postings that the page is about: the one that gives the page's address, or whose title is the
    page's. A job listed once for each of its towns is one job, with every town."""
    if len(postings) == 1:
        return postings[0]

    def is_one(jobs: list[dict[str, Any]], *fields: str) -> bool:
        return len({json.dumps([job.get(field) for field in fields], sort_keys=True) for job in jobs}) == 1

    here = [job for job in postings if any(_is_at(job, address) for address in addresses)]
    own = here or postings
    if not is_one(own, "title", *(() if here else ("description",))):
        head, site = _head(markup), " ".join(urlparse(address).hostname or "" for address in addresses)
        for heading in ("".join(head.h1 or []), head.og_title, "".join(head.title or [])):
            if titled := [job for job in own if _is_titled(job, heading, site)]:
                own = titled
                break
        else:
            raise Unreadable(SEVERAL)
        if not is_one(own, "title", *(() if here else ("description",))):
            raise Unreadable(SEVERAL)
    places = [place for job in own for place in (job["jobLocation"] if isinstance(job.get("jobLocation"), list) else [job.get("jobLocation")])]
    return {**own[0], "jobLocation": places}


def _last(address: str) -> str:
    """The last part of an address that says anything, as "careers" for "/careers/index.html"."""
    parts = [re.sub(r"\.\w{2,5}$", "", part) for part in urlparse(address).path.lower().split("/") if part]
    return next((part for part in reversed(parts) if part not in ("index", "default", "home")), "")


def _shows_posting(markup: str) -> bool:
    """Whether a page with no posting data reads as one job's posting: a heading that isn't a list's, over the sections a
    posting has, as "What you'll do" and "Requirements"."""
    head = _head(markup)
    heading = set(_words("".join(head.h1 or [])))
    page = _PageText()
    page.feed(markup)
    page.close()
    text = strip_invisible("".join(page.parts))
    return bool(heading) and not heading & NOT_A_TITLE and sum(re.search(section, text, re.I | re.M) is not None for section in SECTIONS) >= 2


def _is_list(asked: str, landed: str) -> bool:
    """Whether a link led on to a page whose address reads as a list of jobs: a site's front page, its careers page, or the
    part of the posting's own address that names the company. A link that only counts who clicked leads on to the posting, and
    a link to a careers page that only moved, as "/careers" to "/en/careers", was never to a posting that could have closed."""
    if not landed or _place_of(asked) == _place_of(landed) or _last(asked) in LISTS:
        return False
    to = urlparse(landed)
    carried = [(name.lower(), value) for name, value in parse_qsl(to.query) if not name.startswith("utm_")]
    if any(re.search(r"\d{3}", value) for value in (*(value for _name, value in carried), to.fragment)) or any(
            name in SAYS_WHICH and re.search(r"\d|-", value) or name == "p" and re.search(r"[a-z]-[a-z]", value.lower()) for name, value in carried):
        return False  # It says which job, as "?job=42" or "?p=firmware-engineer" does. "?p=2" is a list's second page.
    path = [part for part in re.sub(r"\.\w{2,5}$", "", to.path.rstrip("/")).lower().split("/") if part]
    if not path or path[-1] in LISTS:
        return True
    was = [part for part in urlparse(asked).path.lower().split("/") if part]
    left_off = was[len(path):]
    # "/contoso" for "/contoso/jobs/4412", and not "/contoso/jobs/4412" for "/contoso/jobs/4412/apply".
    return was[:len(path)] == path and not re.search(r"\d", path[-1]) and any(part in LISTS or re.search(r"\d", part) for part in left_off)


def _from_page(markup: str) -> dict[str, Any]:
    """The heading and visible text of a page with no posting data. The company and place aren't marked on such a
    page, so they're left for whoever is adding it."""
    head = _head(markup)
    title = _line("".join(head.h1 or [])) or _line(head.og_title) or _line("".join(head.title or []))
    page = _PageText()
    page.feed(markup)
    page.close()
    text = re.sub(r"[ \t\xa0]+", " ", strip_invisible("".join(page.parts)))
    text = re.sub(r"\n{3,}", "\n\n", re.sub(r" ?\n ?", "\n", text)).strip()
    # The posting starts at its heading. What comes before is the site.
    start = text.find(title) if title else -1
    if start > 0:
        text = text[start:]
    return {"company": "", "title": title, "location": "", "description": text if len(text) >= MIN_PAGE_TEXT else ""}


def parse(markup: str, asked: str = "") -> dict[str, Any]:
    """The company, title, location and description a page gives, each empty if it doesn't say. `asked` is the link that
    led to it."""
    postings, landed = _job_postings(markup), markup.url if isinstance(markup, Page) else ""
    if _is_list(asked, landed):
        own = [job for job in postings if _is_at(job, asked) or _is_at(job, landed) or len(postings) == 1 and not job.get("url")]
        if len(own) != 1 and (postings or not _shows_posting(markup)):
            raise Unreadable(LISTED)
        postings = own
    found = _from_data(_own_posting(postings, markup, [address for address in (landed, asked) if address])) if postings else {}
    if not found.get("description"):
        page = _from_page(markup)
        found = {key: found.get(key) or page[key] for key in page}
    if not found["description"]:
        raise Unreadable(f"That page shows no posting Pyrite can read. It may need a sign-in, or build itself in the browser. {PASTE}")
    found["description"] = found["description"][:MAX_DESCRIPTION]
    return found


def _from_workday(url: str, detail: Callable[..., Posting]) -> dict[str, Any] | None:
    """A Workday posting from the endpoint its own page calls, which keeps the paragraphs and lists that the page's
    structured data flattens into one line. None if the link isn't Workday's or the endpoint doesn't answer."""
    found = WORKDAY.match(url)
    if not found:
        return None
    try:
        posting = detail({"tenant": found[1], "wd": found[2], "site": found[3]}, "", workday_posting(found[4]))
    except (OSError, http.client.HTTPException, KeyError, TypeError, ValueError):
        return None
    if not posting.description:
        return None
    return {"company": "", "title": _line(posting.title), "location": _where(posting.location),
            "description": posting.description[:MAX_DESCRIPTION]}


def _embedded(url: str) -> tuple[str, str] | None:
    """The board a link says its job is embedded from, by the name of the number it gives, and that number, "" when it
    isn't one."""
    try:
        asked = parse_qs(urlparse(url).query)
    except ValueError:
        return None
    for name, shape in EMBEDDED.items():
        if name in asked:
            number = asked[name][0].strip().lower()
            return name, number if shape.fullmatch(number) else ""
    return None


def _boards_named(kind: str, markup: str) -> list[str]:
    """The boards of that kind a page names, in its order."""
    page = html.unescape(markup.replace("\\/", "/"))
    names = (unquote(next(filter(None, found.groups()))).strip() for found in BOARD_NAMED[kind].finditer(page))
    return [name for name in dict.fromkeys(names) if BOARD_NAME.fullmatch(name)][:MOST_BOARDS]


def _on_board(kind: str, board: str, number: str) -> Posting | None:
    """One job on a board, read as a board check reads it, or None when it isn't there or the board doesn't answer."""
    try:
        if kind == "gh_jid":
            return greenhouse_detail(board, "", number)
        return next((job for job in fetch_ashby(board, "") if job.source_id.lower() == number), None)
    except urllib.error.HTTPError as err:
        err.close()
    except (OSError, http.client.HTTPException, AttributeError, KeyError, TypeError, ValueError):
        pass
    return None


def _from_embedded(kind: str, number: str, markup: str) -> dict[str, Any]:
    """The posting a careers page only embeds, from the board the page names. The page's own words are never taken for
    it: a page that has the posting's own data gives that, and any other is unreadable."""
    for board in _boards_named(kind, markup) if number else ():
        posting = _on_board(kind, board, number)
        if posting and posting.title and posting.description:
            places, text = _where(posting.location), posting.description
            if posting.workplace == "remote" and "remote" not in places.lower():
                places = " | ".join(filter(None, (places, "Remote")))
            if posting.comp and not find_comp(text):
                text = f"{text}\n\nPay: {posting.comp}"
            return {"company": "", "title": _line(posting.title), "location": places, "description": text[:MAX_DESCRIPTION]}
    held = _job_postings(markup)
    found = _from_data(held[0]) if len(held) == 1 else {}
    if not found.get("title") or not found.get("description"):
        raise Unreadable(NOT_HERE)
    return {**found, "description": found["description"][:MAX_DESCRIPTION]}


def read(url: str, fetch: Callable[[str], str] = fetch_page, workday: Callable[..., Posting] = workday_detail) -> dict[str, Any]:
    """The posting at a link, as the fields the Add a posting form asks for."""
    url = url.strip()
    if found := _from_workday(url, workday):
        return found
    markup = fetch(url)
    if embedded := _embedded(url):
        return _from_embedded(*embedded, markup)
    if isinstance(markup, Page) and (embedded := _embedded(markup.url)):
        return _from_embedded(*embedded, f"{url}\n{markup}")  # A board sends its links on to the page that embeds it.
    return parse(markup, url)


def answer(url: str) -> str:
    """Whether a posting's page is still at its link: GONE only when the site says so, with a 404 or a 410, UP when the
    page is there, and MOVED when the link leads to another page, as a closed posting's often leads to the whole board.
    A block, a sign-in, a busy site or a dropped connection says nothing about the posting, so it's "".

    Workday's page answers 200 whether or not the posting is there, so its endpoint is asked instead."""
    found = WORKDAY.match(url)
    if found:
        closed = is_workday_closed({"tenant": found[1], "wd": found[2], "site": found[3]}, workday_posting(found[4].rstrip("/")))
        return "" if closed is None else GONE if closed else UP
    try:
        page = net.fetch(url, max_bytes=MAX_BYTES, timeout=TIMEOUT, public_only=True, headers={"Accept": "text/html,application/xhtml+xml"})
        return UP if _place_of(page.url) == _place_of(url) else MOVED
    except urllib.error.HTTPError as err:
        with err:
            return GONE if err.code in (404, 410) else ""
    except (OSError, http.client.HTTPException, EOFError, ValueError):  # ValueError covers NotWeb, NotPublic and a bad address.
        return ""


def _place_of(url: str) -> tuple[str, str]:
    parts = urlparse(url)
    return (parts.hostname or "").removeprefix("www."), parts.path.rstrip("/")
