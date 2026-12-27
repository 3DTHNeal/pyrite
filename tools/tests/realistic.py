"""A whole job search, invented, with the mess a real one has: a few hundred postings read off made-up boards over three
months, and what somebody did about them.

**Nothing real goes in it, and nothing that could be traced back.** People, employers, sentences, pay, days and links are
made up, here and in realistic_words.py. A shape may be learned from a real search; its words, figures and proportions may
not. How many were applied to, answered or turned down are round numbers picked here, and none of them is anyone's.
Public city names appear because the place reader needs real ones, in a spread that says nothing about anyone's home.

The tests elsewhere use a job or two with a line of text each. Faults that need a pile show only here: a check that reads
a long posting in the square of its length, a count that disagrees with its list, a place with forty towns in it.

It's made the way a real one is. Stand-in boards answer the feeds' own requests, `discover.run` reads them eleven times
on days up to three months back, and the drafts, replies, rounds and offers go through the functions the dashboard calls.
The same `day` gives the same search. `workspace()` makes it once a process and hands out copies.

    from realistic import workspace, at
    with at(workspace(folder)) as cfg: ...        # Every path in pyrite points at the copy.

To look at one, make it in an empty folder outside the repository and serve that:

    python tools/tests/realistic.py ../pretend-search
    PYRITE_HOME=../pretend-search python tools/pyrite.py serve
"""
import contextlib
import html
import io
import itertools
import json
import random
import re
import shutil
import sys
import tempfile
import urllib.error
import urllib.parse
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from email.message import EmailMessage
from functools import cache
from pathlib import Path
from typing import Any
from unittest import mock

import support  # Also sets up the throwaway workspace every path points into.

from pyrite import answers, companies, discover, gaps, handedit, inbox, mail, pipeline, postings, server, sources, store, worksearch
from realistic_words import (
    ABOUT,
    ABROAD,
    BLOCKED_LINES,
    CITIES,
    DUTIES,
    EMPLOYERS,
    EQUAL,
    GAPS,
    KEEN_ON,
    LEVELS,
    MAIL,
    MAIL_HTML,
    MANAGERS,
    NEAR_HOME,
    OTHER_WORK,
    PAY,
    PERKS,
    PHYSICAL,
    PLUSES,
    PRODUCTS,
    REASONS,
    ROLES,
    STORY,
    STRICT,
    TITLES,
    WANTS,
)

SEED = 1
# The days a board check ran, counted back from the search's own day. The last starts seconds before midnight.
SWEEPS = (88, 67, 52, 38, 27, 18, 12, 7, 4, 2, 1)
PER_EMPLOYER = 12
# What becomes of the postings somebody took up, in the order they were taken up. Round numbers, picked here.
SENT = ["rejected"] * 5 + ["ghosted"] * 3 + ["applied"] * 9 + ["responded"] * 3 + ["interviewing"] * 3 + ["offer"] + ["withdrawn"]
UNSENT = ["ready"] * 8 + ["needs_fix"] * 5 + ["shortlisted"] * 5

# --- The candidate ---------------------------------------------------------------------------------------------------

CONTACT = "Madison, WI · (555) 010-0177 · jordan.ellis@example.com · linkedin.com/in/jordan-ellis-example"
FACTS = f"""# Fact bank

Jordan Ellis is made up, and so is every employer, number and claim here.

## Contact
{CONTACT}

## Timeline
- **Ace Motion Corporation, Apr 2019 – Oct 2026**
  - Principal Drives Engineer, Madison, WI, Sep 2022 – Oct 2026
  - Firmware Team Lead, Madison, WI, Apr 2019 – Sep 2022
- **Harborlight Instruments,** Embedded Software Engineer, Duluth, MN, Jul 2011 – Apr 2019
- **Education:** M.S., Systems Engineering, Lakeland Polytechnic, completed May 2025
- **Education:** B.S., Computer Engineering, University of Wisconsin–Madison, 2011

## Drives and firmware
- Conveyor drive firmware in C++ on FreeRTOS, 900 drives in use
- Cut drive start-up from 31 s to 7 s
- Programmed a PLC for 3 lines
- Bootloader that updates a drive over CAN in 48 s, on the bench
- Hardware-in-the-loop rig with 164 automated tests
- Simulation of belt, load and motor in Python, compared against 85 logged runs
- Built the palletizer’s vision module as a prototype only, never released to a customer

## Teams and tools
- Led a team of 6 firmware engineers (as team lead, not as principal)
- Used Azure DevOps; someone else administered it
- Coding agents, using Claude Code: 140 tasks done
- Studied for the PMP, but has not sat the exam
- Tern ground-station software: read the logs, did not write any of it

## Do not use
- Internal names: Falconer, Bluebird
- Customer names

## Unsupported, so don't claim without new evidence
- People management or hiring
- Safety certification, including ISO 26262
- Percentages for faults or uptime
"""
RESUME = f"""# Jordan Ellis
= Principal Drives Engineer | Drives, Test Rigs and Simulation
@ {CONTACT}

## Summary
Drives engineer with experience in conveyor drives, hardware-in-the-loop testing and simulation.

## Skills
- **Firmware:** C++, FreeRTOS, CAN, PLC
- **Simulation and tooling:** Python, Claude Code, belt and motor simulation

## Experience
### Ace Motion Corporation | Apr 2019 – Oct 2026
#### Principal Drives Engineer | Madison, WI | Sep 2022 – Oct 2026
- Built a hardware-in-the-loop rig with 164 automated tests.
- Built a simulation of belt, load and motor in Python, compared against 85 logged runs.
- Put coding agents to work on 140 tasks, using Claude Code.
#### Firmware Team Lead | Madison, WI | Apr 2019 – Sep 2022
- Led a team of 6 firmware engineers.
- Wrote conveyor drive firmware in C++ on FreeRTOS, with 900 drives in use.
- Cut drive start-up from 31 s to 7 s.
### Harborlight Instruments | Jul 2011 – Apr 2019
#### Embedded Software Engineer | Duluth, MN | Jul 2011 – Apr 2019
- Programmed a PLC for 3 lines.

## Education
- M.S., Systems Engineering, Lakeland Polytechnic, expected May 2025
- B.S., Computer Engineering, University of Wisconsin–Madison, 2011
"""
LETTER = f"""# Jordan Ellis
@ {CONTACT}

Dear Hiring Manager,

I am applying for the {{title}} role at {{company}}. At Ace Motion Corporation I wrote conveyor drive firmware in C++ and built the rig that tests it, with 164 automated tests.

{{more}}

I would welcome a conversation about the role.

Sincerely,

Jordan Ellis
"""
RUN_NOTES = "# Run notes\r\n\r\n- **Who:** Jordan Ellis, who is made up.\r\n- **Lead with:** the drives and the rig.\n- **Wording:** the update time is “on the bench”.\r\n"
WATCH_TABLES = ("greenhouse", "lever", "ashby", "workday")


def _search_toml() -> str:
    """The example's search.toml made over for this search: another candidate, home's towns by name, five preferred cities
    around one place, one given only as a pattern, and the invented boards."""
    text = (store.CODE_ROOT / "example" / "profile" / "search.toml").read_text(encoding="utf-8")

    def put(pattern: str, words: str) -> None:
        nonlocal text
        text, count = re.subn(pattern, lambda _: words, text, count=1, flags=re.S | re.M)
        assert count, f"the example's search.toml has no {pattern}"
    put(r'^name = "Alex Rivera"', 'name = "Jordan Ellis"')
    put(r"^local = \[.*?^\]", "places = ['Madison, WI', 'Rockford, IL']")
    put(r"^local_exact = .*?$", "local_exact = [', WI\\b', '\\bUS-WI\\b']")
    put(r"^cities = \[.*?^\]", "cities = [\n" + "".join(f'  {{ name = "{city}" }},\n' for city in NEAR_HOME[:5])
        + '  { name = "Duluth, MN" },\n  { name = "Tulsa, OK", points = 4 },\n  { name = "Burlington, VT" },\n  { name = "Chattanooga, TN" },\n'
        + "  { match = 'omaha,? ne\\b' },\n]")
    put(r'^companies = \["Cyberdyne Research", "Hooli Autonomy"\]', 'companies = ["Tessellate Robotics", "Hooli Autonomy", "Kestrel Controls"]\nanywhere = true')
    put(r"^forbidden = .*?$", "forbidden = ['Falconer', 'Bluebird']")
    put(r"^unsupported = \[.*?^\]", "unsupported = ['ISO 26262', 'safety[- ]certifi\\w+', '\\bfaults? by \\d+']")
    put(r"^ordinary_words = .*?$", "ordinary_words = ['wisconsin', 'madison']")
    put(r'^"Hooli Autonomy" = \[.*?$', '"Ladle" = ["ladle-people.example"]')
    put(r"^min_score = 40", "min_score = 25")
    for kind in WATCH_TABLES:
        lines = ""
        for company, board, key, _, _ in EMPLOYERS:
            if board == kind == "workday":
                lines += f'{key} = {{ name = {json.dumps(company)}, wd = "wd1", site = "Careers" }}\n'
            elif board == kind:
                lines += f"{json.dumps(key)} = {json.dumps(company, ensure_ascii=False)}\n"
        put(rf"^\[watch\.{kind}\]$", f"[watch.{kind}]\n{lines}")
    return text


# --- The boards ------------------------------------------------------------------------------------------------------

@dataclass
class Post:
    """One posting on a stand-in board. `opens` and `closes` are the checks it's first seen at and first missing from."""
    company: str
    kind: str
    board: str
    id: str
    title: str
    places: list[str]
    markup: str
    opens: int
    closes: int = 99
    workplace: str = ""
    pay: str = ""
    posted: int = 0  # Days before the search's own day.
    redated: int = 99  # The check from which the board shows it as posted later.


@dataclass
class Boards:
    """The stand-in boards, answering the requests sources.py makes as each kind of board does."""
    day: date
    posts: list[Post]
    now: int = 0
    asked: list[str] = field(default_factory=list)

    def up(self, kind: str, board: str) -> list[Post]:
        return [post for post in self.posts if (post.kind, post.board) == (kind, board) and post.opens <= self.now < post.closes]

    def _posted(self, post: Post) -> str:
        days = 1 if self.now >= post.redated else post.posted
        return f"{(self.day - timedelta(days=days)).isoformat()}T{post.posted % 24:02}:30:00-05:00"

    def request(self, url: str, payload: dict[str, Any] | None = None, retries: int = 3) -> Any:
        self.asked.append(url)
        parts = urllib.parse.urlsplit(url)
        path = [urllib.parse.unquote(part) for part in parts.path.split("/")[1:]]
        host = parts.hostname or ""
        if "greenhouse" in host:
            posts = self.up("greenhouse", path[2])
            if path[2] == "plumb-example" and self.now >= len(SWEEPS) - 2:
                raise self._refused(url, 503, "Service Unavailable")
            if len(path) == 4:
                return {"jobs": [{**self._greenhouse(post), "content": None} for post in posts]}
            return self._greenhouse(next(post for post in posts if post.id == path[4]))
        if "lever" in host:
            return [self._lever(post) for post in self.up("lever", path[2])]
        if "ashby" in host:
            return {"jobs": [self._ashby(post) for post in self.up("ashby", path[2])]}
        return self._workday(url, "/" + "/".join(path[4:]), self.up("workday", path[2]), payload)

    @staticmethod
    def _refused(url: str, code: int, reason: str) -> urllib.error.HTTPError:
        """The error a board answers with, closed, since nothing reads its page and Python 3.14 counts one left open."""
        err = urllib.error.HTTPError(url, code, reason, {}, io.BytesIO())  # type: ignore[arg-type]
        err.close()
        return err

    def _greenhouse(self, post: Post) -> dict[str, Any]:
        domain = next(row[3] for row in EMPLOYERS if row[0] == post.company)
        return {"id": int(post.id), "title": post.title, "location": {"name": "; ".join(post.places)}, "first_published": self._posted(post),
                "absolute_url": f"https://careers.{domain}/jobs?gh_jid={post.id}", "content": html.escape(post.markup)}

    def _lever(self, post: Post) -> dict[str, Any]:
        head, _, rest = post.markup.partition("<h3>")
        sections = [{"text": part.partition("</h3>")[0], "content": part.partition("</h3>")[2]} for part in rest.split("<h3>") if part]
        created = datetime.fromisoformat(self._posted(post)).timestamp() * 1000
        return {"id": post.id, "text": post.title, "categories": {"allLocations": post.places}, "workplaceType": post.workplace or "unspecified",
                "hostedUrl": f"https://jobs.lever.co/{post.board}/{post.id}", "description": head, "lists": sections, "createdAt": created}

    def _ashby(self, post: Post) -> dict[str, Any]:
        path = urllib.parse.quote(post.board)
        return {"id": post.id, "title": post.title, "location": post.places[0], "secondaryLocations": [{"location": place} for place in post.places[1:]],
                "workplaceType": post.workplace.title() or None, "isRemote": post.workplace == "remote", "descriptionHtml": post.markup,
                "address": {"postalAddress": {"addressCountry": "United States"}} if len(post.places) > 1 else None,
                "compensation": {"compensationTierSummary": post.pay}, "publishedAt": self._posted(post),
                "jobUrl": f"https://jobs.ashbyhq.com/{path}/{post.id}"}

    def _workday(self, url: str, path: str, posts: list[Post], payload: dict[str, Any] | None) -> dict[str, Any]:
        if payload is None:
            post = next((post for post in posts if post.id == path), None)
            if post is None:
                raise self._refused(url, 404, "Not Found")
            return {"jobPostingInfo": {"title": post.title, "location": post.places[0], "additionalLocations": post.places[1:],
                                       "jobDescription": post.markup, "remoteType": post.workplace.title(), "startDate": self._posted(post)[:10]}}
        # The search finds some and leaves some out, as Workday's does, so the rest are asked about one by one.
        words = payload["searchText"].split()[:1]
        found = [post for post in posts if words and (words[0] in post.markup.lower() or self.now % 3 == 0)]
        ago = [(self.day - timedelta(days=SWEEPS[self.now]) - date.fromisoformat(self._posted(post)[:10])).days for post in found]
        return {"jobPostings": [{"title": post.title, "externalPath": post.id, "remoteType": post.workplace.title(),
                                 "locationsText": post.places[0] if len(post.places) == 1 else f"{len(post.places)} Locations",
                                 "postedOn": "Posted Today" if days <= 0 else "Posted 30+ Days Ago" if days > 30 else f"Posted {days} Days Ago"}
                                for post, days in zip(found, ago, strict=True)][payload["offset"]:payload["offset"] + 20], "facets": []}


@contextlib.contextmanager
def read_by(boards: Boards) -> Iterator[None]:
    """Have a board check read these boards, in the order search.toml lists them, whichever answers first."""
    with (mock.patch.object(sources, "_request", boards.request), mock.patch.object(discover, "_as_read", lambda items, read, until, stop: map(read, items)),
          mock.patch.object(sources, "html_to_text", cache(sources.html_to_text))):
        yield


# --- The postings ----------------------------------------------------------------------------------------------------

def places(rng: random.Random, near: bool) -> tuple[list[str], str]:
    """Where a posting is, as boards write it, and its workplace, which most leave unsaid."""
    pick = lambda: rng.choice(CITIES)
    city, code, state = pick()
    if near:
        home = rng.choice(NEAR_HOME)
        return ([home, f"{home[:-4]}, Wisconsin, United States", f"US-WI-{home[:-4]}", f"{home} (Hybrid)", f"WI, {home[:-4]}", home.upper()]
                [rng.randrange(6):][:1], rng.choice(["", "", "hybrid", "onsite"]))
    many = [f"{name}, {short}" for name, short, _ in rng.sample(CITIES, rng.randint(3, 8))]
    forms: list[tuple[list[str], str]] = [
        ([f"{city}, {code}"], ""), ([f"{city}, {state}"], ""), ([f"{city}, {state}, United States"], ""), ([city], ""),
        ([f"{code}, {city}"], ""), ([f"US, {code}, {city}"], ""), ([f"Plant 4 - {city}, {code}"], ""), ([f"{city} - {code}"], "onsite"),
        ([f"USA - {city}, {code} (Main Works)", f"USA - {many[0]}"], ""), (many, ""), (["; ".join(many)], ""),
        ([f"US, {code}, {city}", *(f"US, {place[-2:]}, Remote" for place in many)], ""), ([f"{city} , {code}"], ""),
        ([f"{city}, {code} / {many[1]}"], ""), (["Remote - US"], "remote"), (["Remote"], "remote"), (["United States"], ""),
        ([f"Remote (US, {code} preferred)"], ""), ([f"Remote- United States ({code}, {many[0][-2:]}, or nearby)"], ""),
        (["US-Remote", f"{city}, {code}"], ""), (["Remote - US, except Alaska\u00a0"], ""), ([rng.choice(ABROAD)], ""),
        ([f"{city}, {code}", rng.choice(ABROAD)], ""), (["Remote - Germany"], "remote"),
        # A board that puts every town it will take in the one field, several hundred characters of it.
        (["Any of: " + ", ".join(f"{name} ({short})" for name, short, _ in CITIES * 2)], "hybrid"), ([""], ""),
    ]
    return rng.choice(forms + forms[14:20] * 3)


def _pay(rng: random.Random) -> str:
    low = rng.randrange(96, 190) * 1000 + rng.choice([130, 310, 470, 590, 710, 830])  # Never a round figure, which a real posting might have.
    high = low + rng.randrange(21, 68) * 1000 + 200
    fields = {f"{name}{suffix}": value - step for suffix, step in (("", 0), ("2", 9_350), ("3", 17_400)) for name, value in (("low", low), ("high", high))}
    return rng.choice(PAY).format(**fields, lowk=low // 1000, highk=high // 1000, hour=low // 2000, hour2=high // 2000)


def markup(rng: random.Random, company: str, long: bool = False, short: bool = False, asks: str = "") -> tuple[str, str]:
    """A posting's HTML and its pay line. Its headings come as a board's do: tags, bold text, capitals, or a bold one with
    nothing between it and the text after it, so the two run together."""
    row = next(row for row in EMPLOYERS if row[0] == company)

    def say(line: str) -> str:
        product = rng.choice(PRODUCTS)
        text = line.format(company=company, domain=row[3], makes=row[4], product=product, years=rng.randint(3, 12), number=rng.randint(20, 90), people=rng.randint(12, 48))
        # Curly or straight, by whoever typed it, and a hard space or hyphen where an editor put one.
        text = text.replace("’", rng.choice(["’", "&rsquo;", "'"])).replace(" – ", rng.choice([" – ", " &ndash; ", " - "]))
        return text.replace("hardware-in-the-loop", rng.choice(["hardware-in-the-loop", "hardware\u2011in\u2011the\u2011loop"]))
    style = rng.randrange(4)

    def heading(words: str) -> str:
        return [f"<h3>{words}</h3>", f"<p><strong>{words}</strong></p>", f"<p>{words.upper()}</p>", f"<h3>{words}</h3><strong>{words}:</strong>"][style]

    def bullets(lines: list[str], count: int) -> str:
        picked = [say(line) for line in rng.sample(lines, min(count, len(lines)))]
        if style == 2:
            return "<p>" + "<br>".join(f"•&nbsp;{line}" for line in picked) + "</p>"
        return "<ul>" + "".join(f"<li><p>{line}</p></li>\n" for line in picked) + "</ul>"
    pay = _pay(rng) if rng.random() < 0.7 else ""
    if short:
        return f"<p>{say(ABOUT[0])}</p><p>{say(DUTIES[0])}. {say(DUTIES[1])}.</p><p>{asks}</p>", pay
    strict = [asks or say(line) for line in STRICT if rng.random() < 0.15]
    body = [*(f"<p>{say(line)}</p>" for line in rng.sample(ABOUT, 3)), heading("What you’ll do"), bullets(DUTIES, rng.randint(6, 12)),
            heading("What we look for"), bullets(WANTS, rng.randint(5, 9)), heading("Nice to have"), bullets(PLUSES, rng.randint(2, 6)),
            heading("The practical part"), *(f"<div>{say(line)}</div>" for line in PHYSICAL if rng.random() < 0.8), *(f"<p>{line}</p>" for line in strict),
            heading("What you get"), bullets(PERKS, rng.randint(3, 7)), "".join(f"<p>{line}</p>" for line in pay.split("\n")),
            *(f"<p><em>{say(line)}</em></p>" for line in EQUAL[:rng.randint(1, 3)])]
    body[3:3] = [f"<p>{say(STORY)}</p>" for _ in range(17 if long else rng.choice([0, 0, 1, 2, 3, 5]))]
    if asks and not strict:
        body.append(f"<p>{asks}</p>")
    return "\n".join(body), pay


def _title(rng: random.Random) -> str:
    if rng.random() < 0.12:
        return f"{rng.choice(MANAGERS)}, {rng.choice(PRODUCTS)}"
    product, other = rng.sample(PRODUCTS, 2)
    return rng.choice(TITLES).format(level=rng.choice(LEVELS), role=rng.choice(ROLES), product=product, other=other, number=rng.randint(100, 999))


class _Ids:
    def __init__(self, rng: random.Random):
        self.rng, self.count = rng, itertools.count(1)

    def new(self, kind: str, title: str, place: str) -> str:
        number = 7_000_000 + next(self.count) * 37
        if kind in ("ashby", "lever"):
            return "{:08x}-{:04x}-4{:03x}-8{:03x}-{:012x}".format(*(self.rng.getrandbits(bits) for bits in (32, 16, 12, 12, 48)))
        if kind == "workday":
            words = lambda text: re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-") or "Anywhere"
            return f"/job/{words(place)[:40]}/{words(title)}_R-{number % 1_000_000}"
        return str(number)


def specials() -> list[dict[str, Any]]:
    """Postings each written for a fault that showed only on a full-size search, by its issue."""
    fleet = "Senior/Staff Robotics Software Engineer, "
    return [
        # Titles alike but for their last words, cut to the same thing in a narrow column (#878).
        *({"company": KEEN_ON, "title": fleet + end, "places": ["Remote - US"], "opens": 7} for end in ("Motion Planning", "Perception", "Fleet Tools")),
        # Two openings with one title and one town (#884), told apart only by their text.
        *({"company": "Kestrel Controls", "title": "Senior Controls Engineer, Grain Dryers", "places": ["Middleton, WI"], "opens": at} for at in (6, 8)),
        # The job's own town, and a product and an encoder only the posting names (#871, #872).
        {"company": "Tern Avionics", "title": "Principal Firmware Engineer, Tern", "places": ["Duluth, MN"], "opens": 8,
         "asks": "You’d own the Tern flight controller, and the Renesas encoders inside it."},
        # Towns abroad with no country beside them, at an employer kept anywhere (#881).
        *({"company": "Tessellate Robotics", "title": f"Staff Robotics Software Engineer, {product}", "places": [town], "opens": 5}
          for product, town in (("Mosaic Arm", "Hamburg"), ("Grout Rover", "Haifa"), ("Kiln Rail", "Paris"))),
        # A town in five preferred cities' areas (#864), one matched only by a pattern (#900), and a dealbreaker's (#889).
        {"company": "Acme Robotics", "title": "Staff Embedded Software Engineer, Tote Shuttle", "places": ["Madison, WI"], "opens": 9},
        {"company": "Acme Robotics", "title": "Principal Controls Engineer, Crate Lift", "places": ["Omaha, NE"], "opens": 9},
        {"company": "Vandelay Motion", "title": "Lead Motion Control Engineer, Shelbyville Works", "places": ["Shelbyville, IL", "Shelbyville"], "opens": 4},
        # A posting months old beside one days old (#865), one never described, and one that says when it closes.
        {"company": "Brightwater Motion", "title": "Principal Controls Engineer, Belt Merge", "places": ["Verona, WI"], "opens": 0, "posted": 96},
        {"company": "Plumb", "title": "Senior Firmware Engineer, Laser Level", "places": ["Remote"], "opens": 4, "empty": True},
        {"company": "Offcut", "title": "Senior Embedded Software Engineer, Saw Fence", "places": ["Sun Prairie, WI"], "opens": 10, "closing": 3},
    ]


def _posts(rng: random.Random, day: date) -> list[Post]:
    ids, posts = _Ids(rng), []

    def add(company: str, title: str, where: tuple[list[str], str], opens: int, text: tuple[str, str], **kw: Any) -> Post:
        _, kind, board, _, _ = next(row for row in EMPLOYERS if row[0] == company)
        kw.setdefault("posted", SWEEPS[opens] + rng.choice([0, 0, 1, 2, 5, 40]))
        post = Post(company, kind, board, ids.new(kind, title, where[0][0]), title, *where[:1], text[0], opens, workplace=where[1], pay=text[1], **kw)
        posts.append(post)
        return post
    last = len(SWEEPS)
    for company, *_ in EMPLOYERS:
        for number in range(PER_EMPLOYER):
            opens = rng.choice([0, 0, 0, *range(last)])
            text = markup(rng, company, long=number == 0, short=number == 1)
            closes = opens + rng.randint(2, 7) if rng.random() < 0.3 else 99
            post = add(company, _title(rng), places(rng, near=rng.random() < 0.25), opens, text, closes=closes)
            roll = rng.random()
            if roll < 0.4 and closes < last - 1:  # Taken down, and back under a new number: a repost.
                add(company, post.title, (post.places, post.workplace), closes + 1, text)
            elif roll < 0.08:  # Listed once for each of its towns, with the same words.
                add(company, post.title, ([f"{rng.choice(CITIES)[0]}, {rng.choice(CITIES)[1]}"], ""), opens, text, closes=closes)
            elif roll < 0.16:
                post.redated = opens + 2
        for title in rng.sample(OTHER_WORK, 7):
            add(company, title.format(product=rng.choice(PRODUCTS)), places(rng, near=False), rng.randrange(last), ("<p>Not this one.</p>", ""))
    for special in specials():
        asks = special.get("asks", "")
        if "closing" in special:
            asks = f"Apply by {day + timedelta(days=special['closing']):%B %d, %Y}."
        text = ("", "") if special.get("empty") else markup(rng, special["company"], asks=asks)
        kw = {"posted": special["posted"]} if "posted" in special else {}
        add(special["company"], special["title"], (special["places"], ""), special["opens"], text, **kw)
    # The same words at two employers whose names hold one another.
    twin = markup(rng, "Northwind")
    for company in ("Northwind", "Northwind Fabrication"):
        add(company, "Staff Controls Engineer, Wind Tunnel", (["Rockford, IL"], ""), 6, twin)
    return posts


# --- The clock, and the paths ----------------------------------------------------------------------------------------

class Time:
    """What time it is in the search. Each look at it takes a twentieth of a second, so a check begun just before
    midnight ends after it."""

    def __init__(self, start: datetime):
        self.at = start

    def look(self, tz=None) -> datetime:
        self.at += timedelta(milliseconds=50)
        return self.at.astimezone(tz)


@contextlib.contextmanager
def clock(start: datetime) -> Iterator[Time]:
    """Pyrite's own stamps (store.now) and the month a draft's folder is named for, as if it were then."""
    this = Time(start)

    class Then(datetime):
        @classmethod
        def now(cls, tz=None):
            return this.look(tz)

    class Day(date):
        @classmethod
        def today(cls):
            return this.at.astimezone().date()
    with mock.patch.object(store, "datetime", Then), mock.patch.object(pipeline, "date", Day), mock.patch.object(discover, "date", Day):
        yield this


def clock_change(day: date) -> datetime:
    """Half past one, the first time round, on the morning US clocks last went back before `day`: the hour that comes twice."""
    first = next(date(year, 11, 1) for year in (day.year, day.year - 1) if date(year, 11, 8) < day)
    return datetime.combine(first + timedelta(days=(6 - first.weekday()) % 7), time(6, 30), UTC)


@contextlib.contextmanager
def at(folder: Path) -> Iterator[dict[str, Any]]:
    """Point every path pyrite holds in the workspace at `folder`, and yield its search.toml."""
    was = store.ROOT
    with contextlib.ExitStack() as stack:
        for name, module in list(sys.modules.items()):
            if name.partition(".")[0] != "pyrite":
                continue
            for key, value in list(vars(module).items()):
                if isinstance(value, Path) and (value == was or was in value.parents):
                    stack.enter_context(mock.patch.object(module, key, folder / value.relative_to(was)))
        yield store.load_config()


# --- What somebody did about them ------------------------------------------------------------------------------------

@cache
def _documents(text: str, is_letter: bool, author: str, paper: str) -> tuple[bytes, bytes]:
    import build_resume
    with tempfile.TemporaryDirectory() as made:
        source, docx, txt = (Path(made) / name for name in ("source.md", "made.docx", "made.txt"))
        source.write_text(text, encoding="utf-8")
        build_resume.build_docx(source, docx, letter=is_letter, author=author, paper=paper)
        build_resume.build_txt(source, txt, letter=is_letter)
        return docx.read_bytes(), txt.read_bytes()


def _build(source: Path, name: str, author: str, paper: str = "letter", letter: tuple[Path, str] | None = None) -> str:
    """The documents, but for the PDF, which needs Word or LibreOffice and a minute."""
    for path, stem, is_letter in ((source, name, False), *(((*letter, True),) if letter else ())):
        for suffix, made in zip((".docx", ".txt"), _documents(path.read_text(encoding="utf-8"), is_letter, author, paper), strict=True):
            path.with_name(f"{stem}{suffix}").write_bytes(made)
    return ""


class Search:
    """Somebody's three months, day by day."""

    def __init__(self, conn, cfg: dict[str, Any], rng: random.Random, this: Time, day: date):
        self.conn, self.cfg, self.rng, self.this, self.day = conn, cfg, rng, this, day
        self.sent, self.unsent = list(SENT), list(UNSENT)
        self.owed: list[tuple[int, int, str]] = []  # Check, job, what it comes to.
        self.mailed: list[bytes] = []
        # What an application still waiting has had: a rejection with shop mail on top of it (#861) among them.
        self.answers = [["rejection", "shop"], ["invite"], [], ["digest"], ["shop"], [], ["forwarded"], ["receipt"], []]
        # And what an interviewing one has booked: nothing yet (#867), one near midnight, and a day with no time.
        self.rounds = [[], [(1, "T23:30", "phone_screen"), (90, "T00:15", "technical")], [(2, "", "recruiter")]]

    def act(self, job: int, action: str, **body: Any) -> None:
        self.this.at += timedelta(minutes=self.rng.randint(1, 9))
        server.apply_action(self.conn, job, {"action": action, **body}, self.cfg)
        self.conn.commit()

    def morning(self, sweep: int) -> None:
        """What follows one board check: answers to what went out, postings judged, drafts written and sent."""
        last = len(SWEEPS) - 1
        for due, job, comes_to in [owed for owed in self.owed if owed[0] <= sweep]:
            self.owed.remove((due, job, comes_to))
            self.answer(job, comes_to)
        # Best first, but never one another application here already covers, as somebody would pick them.
        jobs = self.conn.execute("SELECT * FROM jobs WHERE status = 'new' AND posting_closed_at IS NULL ORDER BY score DESC, id").fetchall()
        fresh = [job for job in jobs if not job["fit"]]
        for job in fresh[-2:]:
            pipeline.apply_triage(self.conn, job["id"], "skip", REASONS["skip"])
        for job in fresh[-4:-2]:
            self.act(job["id"], "status", status="passed", note=self.rng.choice(["Too far.", "", "Reads like three jobs in one."]))
        for job in fresh[3:7]:
            self.act(job["id"], "seen")
        take = 4
        for job in fresh[:take]:
            if sweep >= 1 and self.sent and sweep < last:
                self.draft(job, sent=self.sent.pop(0), sweep=sweep)
            elif self.unsent and sweep >= 2:
                self.draft(job, sent="", sweep=sweep)
        # One a week that waits, so some drafts are for postings weeks old.
        if sweep % 2 and self.unsent and len(fresh) > 9:
            self.draft(fresh[8], sent="", sweep=sweep)

    def draft(self, job, sent: str, sweep: int) -> None:
        number, rng = job["id"], self.rng
        wanted = sent or self.unsent.pop(0)
        if rng.random() < 0.5:  # Picked by hand, so never judged: it has no fit (#865).
            self.act(number, "tailor_next")
        else:
            fit = rng.choice(["strong", "good", "good", "stretch"])
            advice = {"gap": REASONS["stretch"], "unsupported": [], "lead_with": ["Cut drive start-up from 31 s to 7 s"], "worth": "Worth one try."}
            pipeline.apply_triage(self.conn, number, fit, REASONS[fit], advice if fit == "stretch" else None)
        if wanted == "shortlisted":
            return
        folder = store.ROOT / pipeline.ensure_folder(self.conn, number)
        self.write(folder, job)
        tries = rng.choice([0, 0, 0, 1, 1, 2]) if wanted != "needs_fix" else rng.choice([1, 1, 2, 3])
        good = (folder / "resume.md").read_text(encoding="utf-8")
        for line in range(tries):
            blocked = good.replace("- Led a team", BLOCKED_LINES[line % len(BLOCKED_LINES)] + "\n- Led a team")
            (folder / "resume.md").write_text(blocked, encoding="utf-8")
            self.this.at += timedelta(minutes=7)
            pipeline.finish_job(self.conn, self.cfg, number)
        if wanted == "needs_fix":
            return
        (folder / "resume.md").write_text(good, encoding="utf-8")
        report = pipeline.finish_job(self.conn, self.cfg, number)
        assert report["ok"], (job["company"], job["title"], report["errors"])
        self.conn.execute("INSERT INTO claude_runs (job_id, ts, kind, ok, seconds, turns, input_tokens, output_tokens, cost_usd) "
                          "VALUES (?, ?, 'tailor', 1, 240, 9, 210000, 4100, 0.5)", (number, store.now()))
        if rng.random() < 0.6:
            store.log_event(self.conn, number, "polished", "Cleared 1 warning on cover-letter.md, 1 line changed. The rest is as it passed.")
        if rng.random() < 0.3:  # Rewritten by hand, saved as Windows Notepad does.
            path = folder / "resume.md"
            (folder / "resume.previous.md").write_bytes(path.read_bytes())
            path.write_bytes(good.replace("with experience in conveyor drives", "working on conveyor drives").replace("\n", "\r\n").encode())
            store.log_event(self.conn, number, handedit.EDITED, "You edited resume.md on the dashboard.")
            handedit.remember(self.conn, store.get_job(self.conn, number), ["resume.md"])
            assert pipeline.finish_job(self.conn, self.cfg, number, count_try=False)["ok"]
        self.conn.commit()
        if sent:
            self.this.at += timedelta(hours=rng.choice([1, 9, 15]))  # Some of them past midnight.
            self.act(number, "status", status="applied")
            if rng.random() < 0.7:  # The machine's thank you, minutes later.
                self.receive([letter(job, "receipt", self.this.at + timedelta(minutes=3))])
            self.owed.append((min(sweep + rng.randint(1, 3), len(SWEEPS) - 1) if sent != "applied" else sweep + rng.randint(1, 2), number, sent))

    def write(self, folder: Path, job) -> None:
        rng = self.rng
        newline = rng.choice(["\n", "\n", "\r\n"])
        more = rng.choice(["I have not used Renesas encoders, so that is where I would start.", "I have not worked under a safety standard, and would say so on the first day."])
        (folder / "resume.md").write_text(RESUME, encoding="utf-8")
        letter = LETTER.format(title=" ".join(job["title"].split()), company=job["company"], more=more)
        (folder / "cover-letter.md").write_text(letter, encoding="utf-8")
        listed = "\n".join(f"{number}. **{name}.** {text}" for number, (name, text) in enumerate(rng.sample(GAPS, rng.randint(1, 4)), start=1))
        extra = rng.choice(["", "## Before you apply\n\n- Ask for a referral.\n", "## Before you apply\n\n- The posting names no real opening. Check the board.\n"])
        notes = f"# {job['company']}: {job['title']}\n\n- **Link:** {job['url']}\n\n## Gaps to prepare for\n\n{listed}\n\n{extra}"
        (folder / "notes.md").write_bytes(notes.replace("\n", newline).encode())

    def answer(self, number: int, comes_to: str) -> None:
        """What came back: mail through the reader a mailbox check uses, then what somebody pressed about it."""
        kinds = {"rejected": ["rejection"], "responded": ["invite"], "interviewing": ["forwarded"], "offer": ["invite"],
                 "applied": self.answers.pop(0) if comes_to == "applied" else [], "ghosted": ["receipt"], "withdrawn": []}[comes_to]
        job = store.get_job(self.conn, number)
        hours = iter((2, 8, 11))
        if kinds:
            self.receive([letter(job, kind, self.this.at + timedelta(hours=next(hours)), as_html=self.rng.random() < 0.3) for kind in kinds])
        self.this.at += timedelta(hours=12)
        if comes_to == "applied":
            if self.rng.random() < 0.4:
                self.act(number, "reached_out", to="Wen Okonkwo-Hale", note="Sent a short note about the rig.")
            return
        if comes_to in ("rejected", "ghosted", "withdrawn", "responded"):
            heard = {"rejected": "rejected", "responded": "reply"}.get(comes_to)
            if heard:
                self.act(number, "heard_back", kind=heard, note=self.rng.choice(["", "Asked me to try again in the spring."]))
            else:
                self.act(number, "status", status=comes_to)
            return
        self.act(number, "heard_back", kind="interview")
        when = self.this.at.date()
        rounds = self.rounds.pop(0) if comes_to == "interviewing" else [(1, "T10:15", "onsite")]
        for days, hour, kind in rounds:
            self.act(number, "add_round", fields={"at": f"{(when + timedelta(days=days)).isoformat()}{hour}", "kind": kind, "with_whom": "the bench team",
                                                  "notes": "Brought the drawing.\r\nAsked about night shifts.\rThey laughed.\u2028Good."})
        self.act(number, "add_person", fields={"name": "Tomasz Achterberg", "role": "recruiter", "email": "tomasz@staffing.example"})
        if comes_to == "offer":
            self.act(number, "heard_back", kind="offer")
            self.act(number, "offer_terms", terms={"base": 143_270, "per": "year", "currency": "USD", "bonus": "9%", "equity": "None",
                                                   "answer_by": (self.day + timedelta(days=5)).isoformat()})

    def receive(self, raws: list[bytes]) -> list[dict[str, Any]]:
        """Mail as a check records it, from each message's own bytes."""
        self.mailed += raws
        found = record_mail(self.conn, self.cfg, raws)
        self.conn.commit()
        return found


def letter(job, kind: str, when: datetime, as_html: bool = False) -> bytes:
    """One message about a job, as a mailbox holds it."""
    domain = next((row[3] for row in EMPLOYERS if row[0] == job["company"]), "careers.example")
    if job["company"] == "Ladle":
        domain = "ladle-people.example"
    fields = {"company": job["company"], "title": " ".join(job["title"].split()), "domain": domain}
    name, local, subject, body = (words.format(**fields) for words in MAIL[kind])
    message = EmailMessage()
    message["From"] = f'"{name}" <{local}@{domain}>'
    message["To"] = "Jordan Ellis <jordan.ellis@example.com>"
    message["Subject"] = subject
    message["Date"] = when
    if kind == "digest":
        message["List-Unsubscribe"] = f"<mailto:stop@{domain}>"
    if as_html:
        message.set_content(MAIL_HTML.format(body=html.escape(body).replace("\n", "<br>\n")), subtype="html")
    else:
        message.set_content(body, cte="quoted-printable")
    return message.as_bytes()


def record_mail(conn, cfg: dict[str, Any], raws: list[bytes]) -> list[dict[str, Any]]:
    """Read raw messages as inbox.run does once a mailbox has handed them over."""
    messages = []
    for raw in raws:
        message = inbox.parse_headers(raw)
        assert message, raw[:200]
        message.body = inbox.text_of(raw, message.subject, inbox.colleague(message.address))
        messages.append(message)
    return inbox.record_matches(conn, inbox.tracked_jobs(conn), messages, cfg)


def _by_hand(search: Search) -> None:
    """Postings somebody added, and the rest of what a search gathers."""
    conn, cfg, day = search.conn, search.cfg, search.day

    def add(**body: Any) -> dict[str, Any]:
        return postings.add_posting(conn, cfg, body)
    ago = lambda days: (day - timedelta(days=days)).isoformat()
    apply_link = "https://brightwater-example.wd1.myworkdayjobs.com/Careers/job/Madison-WI/Controls-Lead_R-770001"
    # One job twice: at the posting, then from its Apply page under the employer's longer name (#866).
    add(company="Brightwater Motion", title="Controls Lead, Transfer Table", url=apply_link, location="Madison, WI", description="Lead the controls for a transfer table.", applied_on=ago(33))
    add(company="Brightwater Motion, Inc.", title="Controls Lead, Transfer Table", url=apply_link + "/apply", anyway=True, applied_on=ago(33))
    # A slogan taken for a title, from a page around the posting (#879), and a job with nothing but a name.
    add(company="Kestrel Controls", title="Dry grain, warm hands", url="https://kestrelcontrols.example/careers?gh_jid=5550001", description="We dry grain. Come and see.")
    add(company="Harbor & Finch", title="Firmware person", description="Heard about it at the bakery.\r\n\r\nAsk for Wen.\r")
    # From before the search began: a year old, and either side of the hour that comes twice.
    add(company="Soylent Labs", title="Principal Embedded Engineer, Fermenters", location="Erie, PA", applied_on=ago(371), outcome="rejected")
    twice = [row["id"] for row in conn.execute("SELECT id FROM jobs WHERE applied_at IS NOT NULL AND status = 'ghosted' AND first_seen < ? ORDER BY id LIMIT 2", (clock_change(day).isoformat(),))]
    for job, hours in zip(twice, (0, 1), strict=False):
        stamp = (clock_change(day) + timedelta(hours=hours)).isoformat(timespec="seconds")
        conn.execute("UPDATE jobs SET applied_at = ?, applied_day = ? WHERE id = ?", (stamp, store.local_day(stamp).isoformat(), job))
        conn.execute("UPDATE events SET ts = ? WHERE job_id = ? AND kind = 'applied'", (stamp, job))
    companies.set_you(conn, KEEN_ON, True)
    said_no = conn.execute("SELECT id, company FROM jobs WHERE status = 'rejected' AND source_key != 'manual' ORDER BY id LIMIT 1").fetchone()
    companies.encourage(conn, said_no["id"], "They said to try again.")
    for days, kind, employer in ((3, "job_fair", "County machine fair"), (16, "workshop", "Library resume hour"), (16, "networking", "Firmware breakfast")):
        worksearch.add(conn, {"day": ago(days), "kind": kind, "employer": employer, "method": "In person", "note": "Shook hands.\r\nTook a pen."}, day)
    new = [row["id"] for row in conn.execute("SELECT id FROM jobs WHERE status = 'new' ORDER BY id LIMIT 3")]
    for job, notes in zip(new, ("One line\r\nand another\rand a third\u2028and a fourth", "\ufeffPasted from a sheet:\tA\tB\v", "ends in spaces   \n\n\n"), strict=True):
        search.act(job, "note", notes=notes)
        search.act(job, "next_action", text="Look at it again", date=(day + timedelta(days=2)).isoformat())
    ready = conn.execute("SELECT * FROM jobs WHERE status = 'ready' ORDER BY id LIMIT 1").fetchone()
    # Form answers an older version drafted, one of them a statement only the candidate can make (#863, #896).
    answers._write(store.ROOT / ready["app_folder"], {"questions": [
        {"question": "Describe a test rig you built.", "answer": "I built a hardware-in-the-loop rig with 164 automated tests.", "ok": True},
        {"question": "Have you ever been convicted of a crime?", "answer": "No.", "ok": True},
        {"question": "Are you bound by a non-compete agreement?", "answer": "No, I am not.", "ok": True}]}, ready)
    # A gap answered while drafts that list it wait to go (#875).
    found = gaps.view(conn)
    match = next(group for group in found["groups"] if "MATLAB" in group["label"])
    wanted = [{"id": match["id"], "answer": "no", "text": "MATLAB/Simulink control design"}]
    facts = store.ROOT / "profile" / "facts.md"
    before = facts.read_bytes()
    after = gaps.apply(before.decode(), found, match, gaps.reply(wanted[0], match))
    facts.write_text(after, encoding="utf-8", newline="\n")
    gaps.record(conn, found, wanted, after)
    # The save has the ready drafts checked again, and one was edited in another program since, so it waits (#813).
    pipeline.recheck_after_facts(conn, cfg, before)
    last = conn.execute("SELECT app_folder FROM jobs WHERE status = 'ready' ORDER BY id DESC LIMIT 1").fetchone()[0]
    with (store.ROOT / last / "cover-letter.md").open("a", encoding="utf-8", newline="") as file:
        file.write("\r\nP.S. The rig still runs.\r\n")
    # A scam in the employer's name, from the sort of address one uses.
    scam = mail._item({"id": "m-1", "from_name": "Acme Robotics HR", "from_address": "acmerobotics.hr@free-mail.example", "subject": "You have been selected",
                       "date": search.this.at.isoformat(), "body": "Congratulations, you are hired without an interview. Text us the 6-digit code we sent."})
    assert scam
    mail.record_alerts(conn, [scam], inbox.tracked_jobs(conn), mail.known_companies(conn, cfg))
    conn.execute("INSERT INTO briefings (ts, body) VALUES (?, ?)", (store.now(), "Two drafts are ready. Plumb’s board didn’t answer."))
    conn.commit()


# --- Making one ------------------------------------------------------------------------------------------------------

EXTRA_PLACES = """\
MN\tDuluth city\t46.7756\t-92.1392
OK\tTulsa city\t36.1279\t-95.9023
VT\tBurlington city\t44.4759\t-73.2121
TN\tChattanooga city\t35.0660\t-85.2484
NE\tOmaha city\t41.2628\t-96.0498
IL\tShelbyville city\t39.4085\t-88.8026
"""


def build(folder: Path, day: date) -> None:
    """Make the search in an empty folder, as it stands on the morning of `day`."""
    rng = random.Random(SEED)
    (folder / "profile").mkdir(parents=True)
    (folder / "data" / "places").mkdir(parents=True)
    (folder / "applications").mkdir()
    # As a Windows editor leaves them: line endings of one kind in one file, and of both in another.
    for name, text in (("facts.md", FACTS), ("resume.md", RESUME), ("cover-letter.md", LETTER.format(title="Principal Drives Engineer", company="your company", more="I like a quiet bench.")),
                       ("run-notes.md", RUN_NOTES), ("approved-terms.txt", "# Terms that are true and not in the facts\r\nbelt merge\r\n"), ("search.toml", _search_toml())):
        (folder / "profile" / name).write_bytes(text.encode())
    (folder / "data" / "places" / "places.tsv").write_text(support.PLACES + EXTRA_PLACES, encoding="utf-8")
    (folder / "data" / "places" / "zips.tsv").write_text(support.ZIPS, encoding="utf-8")
    boards = Boards(day, _posts(rng, day))
    midnight = datetime.combine(day, time(0)).astimezone(UTC)
    with (at(folder) as cfg, clock(midnight - timedelta(days=SWEEPS[0])) as this, read_by(boards), mock.patch.object(pipeline, "_build", _build)):
        conn = store.connect()
        try:
            search = Search(conn, cfg, rng, this, day)
            for boards.now, ago in enumerate(SWEEPS):
                # In the small hours, but for the last, which begins two seconds short of midnight.
                last = ago == SWEEPS[-1]
                this.at = max(this.at, midnight - (timedelta(seconds=2) if last else timedelta(days=ago, hours=-5, minutes=-rng.randint(0, 50))))
                discover.run(conn, cfg=cfg)
                if last:
                    this.at = min(this.at, midnight + timedelta(minutes=5))
                search.morning(boards.now)
            _by_hand(search)
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            conn.close()


_made: dict[date, tempfile.TemporaryDirectory[str]] = {}


def workspace(folder: Path, day: date | None = None) -> Path:
    """A copy of the search in `folder`, which mustn't exist or must be empty. Made once a process for each day."""
    day = day or datetime.now().astimezone().date()
    if day not in _made:
        kept = tempfile.TemporaryDirectory(prefix="pyrite-realistic-", ignore_cleanup_errors=True)
        build(Path(kept.name) / "search", day)
        _made[day] = kept
    shutil.copytree(Path(_made[day].name) / "search", folder, dirs_exist_ok=True)
    return folder


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("Say where: python tools/tests/realistic.py <an empty folder outside the repository>")
    folder = Path(sys.argv[1]).resolve()
    if folder.is_relative_to(store.CODE_ROOT):
        sys.exit("That's inside the repository. Give a folder outside it.")
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        sys.exit("That folder isn't empty, and nothing there was touched. Give a new one.")
    workspace(folder)
    conn = store.connect(folder / "data" / "pyrite.db")
    jobs = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    conn.close()
    print(f"Made an invented search of {jobs} jobs in {folder}. Serve it with PYRITE_HOME set to that folder.")


if __name__ == "__main__":
    main()
