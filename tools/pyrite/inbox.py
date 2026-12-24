"""Spot possible replies to your applications in Gmail, over read-only IMAP.

This only ever notes that a reply might have come. It records the sender, subject
and date on the job's timeline and never changes a status, so a false match can't
touch the response rate. You confirm on the dashboard.

Mailboxes are opened with EXAMINE and read with BODY.PEEK, so nothing is marked
read. Headers come first, and only a message that matches one of your applications
has its text read, so the dashboard can show its start and say whether it looks
like a rejection, a receipt or a response. Everything a sender wrote is made plain
text by `mailtext` before it's kept, shown as text only, and cleared after a while.
"""
import email
import email.policy
import getpass
import hashlib
import imaplib
import json
import os
import re
import sqlite3
import ssl
import subprocess
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.headerregistry import Address
from email.utils import parsedate_to_datetime
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from . import hosts, interviews, mailtext
from .hosts import within as _within
from .sources import strip_invisible
from .store import ACTIVE, REPLY_DETECTED, get_meta, log_event, now, set_meta

# The dashboard runs under pythonw, with no console of its own, so a console program it starts would open a window
# of its own unless told not to.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

CREDENTIALS_PATH = Path.home() / ".config" / "pyrite" / "imap.env"
SOURCE_KEY = "inbox:imap"
DEFAULT_HOST = "imap.gmail.com"
# All Mail, so a reply you read and archived before the morning scan still counts.
DEFAULT_FOLDER = "[Gmail]/All Mail"
FALLBACK_FOLDER = "INBOX"
# The folders the last good check read, for Settings › Mail to show.
FOLDER_META = "inbox_folders"
# What the last good check read: the receipts among it, which aren't on any timeline and so would be read again at
# every check, and how many matches it left for the next one.
READ_META = "inbox_read"
TIMEOUT_SECONDS = 60
DEFAULT_LOOKBACK_DAYS = 14
BATCH_SIZE = 200
MAX_MESSAGES = 5000
HEADER_FETCH = "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE LIST-UNSUBSCRIBE)])"
# The start of a matched message, with PEEK so it isn't marked read. The plain text usually comes first, and this is
# plenty for it; a message cut off here still parses, and only its start is kept.
BODY_FETCH = "(BODY.PEEK[]<0.65536>)"
# Matched messages whose text is read in each folder a check reads, as a UID means something only in its own folder:
# up to twice this with the inbox and archive read in place of all mail, and more with more folders named in
# IMAP_FOLDER. The newest are read first, and the next check reads the ones left over.
MAX_BODIES = 40
UID_IN_RESPONSE = re.compile(rb"\bUID (\d+)")

# Applicant tracking systems send for many employers, so the sender's domain says
# nothing here. The company has to be named in the display name or subject.
ATS_DOMAINS = hosts.SHARED
# Job boards name employers in every alert, so their mail is never a reply.
JOB_BOARDS = (
    "builtin.com", "dice.com", "glassdoor.com", "hired.com", "indeed.com", "indeedemail.com", "linkedin.com",
    "monster.com", "otta.com", "welcometothejungle.com", "wellfound.com", "ziprecruiter.com",
)
TWO_PART_SUFFIXES = {
    "co.uk", "org.uk", "ac.uk", "com.au", "co.nz", "co.jp", "co.kr", "co.in", "co.il", "com.br", "com.cn", "com.mx", "com.sg",
}
PLACEHOLDER_COMPANIES = {"company not recorded"}
LEGAL_SUFFIX = re.compile(r"[,.\s]+(inc|incorporated|llc|ltd|limited|corp|corporation|co|company|gmbh|plc)\.?$", re.I)
# Mailing lists carry List-Unsubscribe. From an employer that's usually marketing
# unless the subject is about hiring: think of a holiday sale versus an interview.
HIRING_SUBJECT = re.compile(
    r"\b(appl(y|ied|ying|ications?)|interview\w*|candidate\w*|position|role|recruit\w*|hiring|careers?|jobs?|next steps?)\b",
    re.I,
)
# Automatic mail that every application sets off: the receipt, and the candidate account's password and codes.
# None of it is the company answering. "Thank you for your interest" isn't here, since rejections often say that.
RECEIPT_SUBJECT = mailtext.RECEIPT_SUBJECT
# A receipt comes by itself, moments after an application goes in. This much room allows for an application logged here
# a day before or after it was sent. Later mail in a receipt's words may be a rejection in words the rules don't know.
RECEIPT_WINDOW = timedelta(days=2)
# An employer that also sells to the public sends its shop's mail from the same domain. An order is never a reply.
SHOP_SUBJECT = re.compile(
    r"\b(your ([\w.&'-]+ )?(order|package|delivery|shipment|purchase|receipt|invoice|subscription|return)|order (confirmation|confirmed|"
    r"#?\d+)|ordered \d+ items?|(has |have )?(shipped|been delivered|out for delivery|arriving)|delivery update|"
    r"refund|payment (received|confirmation)|return (request|label|started|approved|received|confirmation|update)|"
    r"drop(ped)?[- ]?off)\b",
    re.I,
)
UNSAFE_WHITESPACE = re.compile(r"[\s\x00-\x1f\x7f-\x9f]+")
DOMAIN_SHAPE = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)+")
# What the part of an address before the @ may hold, so an o'brien isn't dropped.
LOCAL_PART = re.compile(r"[a-z0-9!#$%&'*+/=?^_`{|}~.-]+")


class NotConfigured(Exception):
    """No usable credentials yet. Normal until you set it up, so not a failure."""


class UnsafeCredentials(Exception):
    """The file exists but shouldn't be used as it stands."""


@dataclass
class Credentials:
    user: str
    password: str = field(repr=False)
    host: str = DEFAULT_HOST
    port: int = 993
    folder: str = ""


@dataclass
class Message:
    name: str
    local: str
    domain: str
    subject: str
    date: datetime
    bulk: bool = False
    # What the sender wrote, made plain by `mailtext.body_text`: Gmail's preview where it gave one, and the start of
    # the text where it was read. Both stay empty for mail that only had its headers read.
    snippet: str = ""
    body: str = ""
    # Where an IMAP mailbox keeps it, so its text can be read once it turns out to match.
    uid: str = ""

    @property
    def address(self) -> str:
        return f"{self.local}@{self.domain}"

    @property
    def text(self) -> str:
        return f"{self.snippet}\n{self.body}".strip()

    def mark(self) -> str:
        """What a receipt is remembered by, in any folder: enough to know it again, and nothing it says."""
        return hashlib.sha256(f"{self.address}\n{self.subject}\n{self.date.isoformat()}".encode("utf-8", "replace")).hexdigest()[:20]

    def kind(self) -> str:
        """Whether it looks like a rejection, a receipt or a response, or "" if there's too little to tell."""
        return mailtext.reply_kind(self.subject, self.text)

    def excerpt(self) -> str:
        """The start of its text as the dashboard shows it."""
        return mailtext.excerpt(self.body or self.snippet)

    def detail(self) -> str:
        sender = f"{self.name} <{self.address}>" if self.name else self.address
        when = self.date.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
        return f"From {sender} | Subject: {self.subject or '(none)'} | Date: {when}"


def _privacy_fix(path: Path, info: os.stat_result) -> str:
    """The command that makes this file private, or nothing if it already is."""
    if os.name != "nt":
        return f"chmod 600 {path}" if info.st_mode & 0o077 else ""
    # Windows has no meaningful mode bits, so read the access list. Anyone unrecognized counts as other users.
    fix = f'icacls "{path}" /inheritance:r /grant:r "{getpass.getuser()}:F"'
    try:
        listing = subprocess.run(["icacls", str(path)], capture_output=True, text=True, errors="replace", check=True,
                                 timeout=30, creationflags=NO_WINDOW).stdout
    except (OSError, subprocess.SubprocessError):
        return fix
    allowed = {"nt authority\\system", "builtin\\administrators", "owner rights", getpass.getuser().lower()}
    principals = re.findall(r"^\s*(.+?):\(", listing.replace(str(path), "", 1), re.M)
    if not principals:
        return fix
    private = all(p.lower() in allowed or p.lower().rsplit("\\", 1)[-1] == getpass.getuser().lower() for p in principals)
    return "" if private else fix


def load_credentials(path: Path) -> Credentials:
    try:
        info = path.stat()
    except FileNotFoundError:
        raise NotConfigured(f"No credentials at {path}.") from None
    except OSError as err:
        raise UnsafeCredentials(f"Can't read {path}: {err.strerror}.") from None
    fix = _privacy_fix(path, info)
    if fix:
        raise UnsafeCredentials(f"{path} can be read by other users. Fix it with: {fix}")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        raise UnsafeCredentials(f"Can't read {path}.") from None

    values = {}
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip("\"'")
    user, password = values.get("IMAP_USER", ""), values.get("IMAP_PASSWORD", "")
    if not user or not password:
        raise NotConfigured(f"{path} needs both IMAP_USER and IMAP_PASSWORD filled in.")
    # IMAP sends the login as plain ASCII, so anything else can't be sent at all. The value itself is never repeated.
    for key, value in (("IMAP_USER", user), ("IMAP_PASSWORD", password)):
        if not value.isascii():
            raise UnsafeCredentials(f"{key} in {path} has a character IMAP can't send, such as an accented letter or a curly "
                                    "quote. An app password is plain letters: copy it again.")
    host = values.get("IMAP_HOST") or DEFAULT_HOST
    if host == DEFAULT_HOST:
        password = password.replace(" ", "")  # Google displays app passwords in groups of four.
    try:
        port = int(values.get("IMAP_PORT") or 993)
    except ValueError:
        raise UnsafeCredentials(f"IMAP_PORT in {path} isn't a number.") from None
    return Credentials(user, password, host, port, values.get("IMAP_FOLDER", ""))


def open_client(creds: Credentials):
    # imaplib doesn't verify certificates unless given a context, and this carries a password.
    return imaplib.IMAP4_SSL(creds.host, creds.port, ssl_context=ssl.create_default_context(), timeout=TIMEOUT_SECONDS)


def _clean(text, limit: int) -> str:
    text = UNSAFE_WHITESPACE.sub(" ", strip_invisible(str(text or ""))).strip()
    return text[:limit]


def parse_headers(raw: bytes) -> Message | None:
    """Turn raw header bytes into a Message, or None if the sender or date can't be trusted to parse."""
    try:
        parsed = email.message_from_bytes(raw, policy=email.policy.default)
        addresses: Sequence[Address] = parsed["from"].addresses if parsed["from"] else ()
        if len(addresses) != 1:
            return None
        local, domain = addresses[0].username.lower(), addresses[0].domain.lower()
        name = addresses[0].display_name
        subject = parsed["subject"]
        date = parsedate_to_datetime(str(parsed["date"]))
        bulk = parsed["list-unsubscribe"] is not None
    except (ValueError, TypeError, AttributeError, IndexError, LookupError):
        return None
    if not DOMAIN_SHAPE.fullmatch(domain) or not LOCAL_PART.fullmatch(local):
        return None
    if date.tzinfo is None:
        date = date.replace(tzinfo=UTC)
    return Message(_clean(name, 80), local, domain, _clean(subject, 200), date, bulk)


def registrable(host: str) -> str:
    labels = host.lower().rstrip(".").split(".")
    keep = 3 if ".".join(labels[-2:]) in TWO_PART_SUFFIXES else 2
    return ".".join(labels[-keep:])


@lru_cache(maxsize=4096)
def _core_name(company: str) -> str:
    name = re.sub(r"\(.*?\)", " ", company or "").strip()
    name = LEGAL_SUFFIX.sub("", name).strip()
    return "" if name.lower() in PLACEHOLDER_COMPANIES else name


def _compact(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _names_company(text: str, core: str) -> bool:
    """A whole-word match, so "Initech" doesn't match "Applied Initechnics"."""
    words = r"\s+".join(re.escape(word) for word in core.split())
    return re.search(rf"(?<![^\W_]){words}(?![^\W_])", text, re.I) is not None


def employer_domains(job, cfg: dict[str, Any], contacts: dict[str, set[str]] | None = None) -> set[str]:
    """Domains known to belong to this employer: from search.toml, and the posting's own link. With them go the whole
    addresses of the people on your applications there (interviews.py), which match only themselves."""
    listed = cfg.get("inbox", {}).get("domains", {}).get(job["company"], [])
    domains = {registrable(domain) for domain in listed}
    domains |= (contacts or {}).get(job["company"].strip().lower(), set())
    host = urlparse(job["url"] or "").hostname or ""
    if host and DOMAIN_SHAPE.fullmatch(host.lower()) and not _within(host.lower(), ATS_DOMAINS + JOB_BOARDS):
        domains.add(registrable(host))
    return domains


def all_domains(jobs: Iterable[sqlite3.Row], cfg: dict[str, Any], contacts: dict[str, set[str]] | None = None) -> dict[int, set[str]]:
    """`employer_domains` for every job, by its id. A check works them out once, not again for every message."""
    return {job["id"]: employer_domains(job, cfg, contacts) for job in jobs}


def is_match(job, message: Message, domains: set[str]) -> bool:
    if message.bulk and not HIRING_SUBJECT.search(message.subject):
        return False
    # Someone you put on the job, such as an outside recruiter or a hiring manager writing from a personal address.
    if message.address.lower() in domains and not _within(message.domain, JOB_BOARDS + ATS_DOMAINS):
        return True
    core = _core_name(job["company"])
    if not core or _within(message.domain, JOB_BOARDS):
        return False
    compact = _compact(core)
    if _within(message.domain, ATS_DOMAINS):
        board = job["source_key"].partition(":")[2].lower()
        return (_names_company(message.name, core) or _names_company(message.subject, core)
                or message.local in {compact, board})
    # Only the registered domain counts, so acme.evil.example isn't Acme.
    site = registrable(message.domain)
    label, _, suffix = site.partition(".")
    return site in domains or compact in (label, label + suffix)


def _as_utc(iso: str) -> datetime:
    value = datetime.fromisoformat(iso)
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _cutoff(job) -> datetime:
    """Mail older than your last update on a job has already been accounted for."""
    return max(_as_utc(stamp) for stamp in (job["applied_at"], job["status_changed_at"]) if stamp)


def tracked_jobs(conn) -> list[sqlite3.Row]:
    marks = ", ".join("?" * len(ACTIVE))
    return conn.execute(
        f"SELECT * FROM jobs WHERE applied_at IS NOT NULL AND status IN ({marks})", ACTIVE,
    ).fetchall()


def _select(client, folder: str) -> bool:
    quoted = folder.replace('"', "")
    typ, _ = client.select(f'"{quoted}"', readonly=True)
    return typ == "OK"


def _special_folders(client) -> dict[str, str]:
    """The folders the server flags for a use (RFC 6154), such as \\All or \\Archive, by flag. Gmail flags its All Mail
    \\All in any language; Fastmail, Outlook.com and others flag an Archive. Listing folders reads nothing and changes
    nothing."""
    try:
        typ, rows = client.list()
    except (imaplib.IMAP4.error, OSError):
        return {}
    if typ != "OK":
        return {}
    found: dict[str, str] = {}
    for row in rows or []:
        line = row.decode("utf-8", "replace") if isinstance(row, bytes) else str(row)
        match = re.match(r'\((?P<flags>[^)]*)\)\s+(?:"[^"]*"|NIL)\s+(?P<name>.+)$', line)
        if match:
            for flag in match.group("flags").split():
                found.setdefault(flag, match.group("name").strip().strip('"'))
    return found


def named_folders(folder: str) -> list[str]:
    """The folders IMAP_FOLDER names, which may be several, separated by commas."""
    return [name.strip() for name in folder.split(",") if name.strip()]


def _choose_folders(client, creds: Credentials) -> tuple[list[str], str | None]:
    """The folders to read, and the one already open, if any. The ones IMAP_FOLDER names; else Gmail's All Mail, so a
    reply read and archived before the morning check still counts; else the folder flagged as all mail under another
    name; else the inbox and, where the server flags one, the archive, since there's no one folder that holds both."""
    if creds.folder:
        return named_folders(creds.folder), None
    if _select(client, DEFAULT_FOLDER):
        return [DEFAULT_FOLDER], DEFAULT_FOLDER
    special = _special_folders(client)
    if special.get("\\All") and _select(client, special["\\All"]):
        return [special["\\All"]], special["\\All"]
    archive = special.get("\\Archive")
    return [FALLBACK_FOLDER] + ([archive] if archive and archive != FALLBACK_FOLDER else []), None


def read_messages(client, since: datetime, own_address: str) -> list[Message]:
    typ, data = client.uid("SEARCH", "SINCE", since.strftime("%d-%b-%Y"))
    if typ != "OK":
        raise imaplib.IMAP4.error("The mailbox search failed.")
    uids = (data[0].split() if data and data[0] else [])[-MAX_MESSAGES:]
    messages = []
    for start in range(0, len(uids), BATCH_SIZE):
        chunk = b",".join(uids[start:start + BATCH_SIZE]).decode()
        typ, data = client.uid("FETCH", chunk, HEADER_FETCH)
        if typ != "OK":
            raise imaplib.IMAP4.error("Reading message headers failed.")
        for part in data:
            if isinstance(part, tuple):
                message = parse_headers(part[1])
                if message and message.address != own_address:
                    uid = UID_IN_RESPONSE.search(part[0] if isinstance(part[0], bytes) else b"")
                    message.uid = uid.group(1).decode() if uid else ""
                    messages.append(message)
    return messages


def text_of(raw: bytes) -> str:
    """The plain text of a raw message, or its HTML made plain where it has no plain part. "" when neither can be read,
    as with one cut off in the middle of its encoding."""
    try:
        parsed = email.message_from_bytes(raw, policy=email.policy.default)
        part = parsed.get_body(preferencelist=("plain", "html"))
        if part is None:
            return ""
        content = part.get_content()
        html = part.get_content_subtype() == "html"
    except (ValueError, TypeError, AttributeError, IndexError, LookupError, UnicodeError, AssertionError):
        return ""
    return mailtext.body_text(content, html=html) if isinstance(content, str) else ""


def read_bodies(client, messages: list[Message]) -> list[Message]:
    """Read the start of each message's text, one at a time so each answer is known to be its own. The newest to arrive
    come first, up to MAX_BODIES. Returns the rest, which nothing should be made of until they're read."""
    newest = sorted((message for message in messages if message.uid), key=lambda message: int(message.uid), reverse=True)
    for message in newest[:MAX_BODIES]:
        typ, data = client.uid("FETCH", message.uid, BODY_FETCH)
        if typ != "OK":
            raise imaplib.IMAP4.error("Reading a message's text failed.")
        raw = next((part[1] for part in data or () if isinstance(part, tuple) and isinstance(part[1], bytes)), b"")
        message.body = text_of(raw)
    return newest[MAX_BODIES:]


def may_answer(message: Message, jobs: list[sqlite3.Row], domains: dict[int, set[str]]) -> bool:
    """Whether a message matches an application closely enough to be worth reading: never an order from the employer's
    shop, and never one from before you last updated the job."""
    if SHOP_SUBJECT.search(message.subject) and not HIRING_SUBJECT.search(message.subject):
        return False
    return any(is_match(job, message, domains[job["id"]]) and message.date >= _cutoff(job) for job in jobs)


def _read_mailbox(creds: Credentials, jobs: list[sqlite3.Row], cfg: dict[str, Any], client_factory,
                  wanted: Callable[[Message], bool]) -> tuple[list[Message], int, int, str]:
    """The messages `wanted` picks, with their text, then how many headers were read, how many wanted messages were left
    for the next check, and the folders."""
    client = client_factory(creds)
    try:
        typ, _ = client.login(creds.user, creds.password)
        if typ != "OK":
            raise imaplib.IMAP4.error("Login refused.")
        folders, selected = _choose_folders(client, creds)
        shown = ", ".join(folders)
        messages: list[Message] = []
        headers = left = 0
        since = None
        if jobs:
            days = cfg.get("inbox", {}).get("lookback_days", DEFAULT_LOOKBACK_DAYS)
            oldest_allowed = datetime.now(UTC) - timedelta(days=days)
            # SINCE ignores time zones, so start a day early and let _cutoff decide.
            since = max(oldest_allowed, min(_cutoff(job) for job in jobs)) - timedelta(days=1)
        for folder in folders:
            if folder != selected and not _select(client, folder):
                raise imaplib.IMAP4.error(f"Couldn't open the folder {folder}.")
            if since is None:
                continue  # Still logged in and opened each folder, so setup can be tested before the first application.
            # A UID means something only in its own folder, so each folder's matches are read while it's open.
            found = read_messages(client, since, creds.user.lower())
            headers += len(found)
            matches = [message for message in found if wanted(message)]
            unread = {message.uid for message in read_bodies(client, matches)}
            left += len(unread)
            messages += [message for message in matches if message.uid not in unread]
        return messages, headers, left, shown
    finally:
        try:
            client.logout()
        except (imaplib.IMAP4.error, OSError, EOFError):
            pass


def is_receipt(message: Message, applied: Iterable[datetime]) -> bool:
    """Automatic mail an application sets off, which isn't the company answering. When the message's own text is at
    hand, a receipt-like subject over a rejection or an interview invitation still counts, and a plain subject over
    "we've received your application" doesn't. `applied` is when you applied to each job it could be about: mail that
    reads as a receipt is taken for one only near one of those, but for a password reset or a sign-in code, which come
    at any time. Mail from the employer's shop, such as an order or a delivery, is left out with them."""
    if SHOP_SUBJECT.search(message.subject) and not HIRING_SUBJECT.search(message.subject):
        return True
    if message.kind() != mailtext.RECEIPT:
        return False
    return (mailtext.ACCOUNT_SUBJECT.search(message.subject) is not None
            or any(abs(message.date - when) <= RECEIPT_WINDOW for when in applied))


def _words(text: str) -> str:
    return " " + " ".join(re.findall(r"[a-z0-9]+", (text or "").lower())) + " "


def _names_title(subject: str, title: str) -> bool:
    words = _words(title)
    return words.strip() != "" and words in _words(subject)


def _names_another_job(conn, matched: list[sqlite3.Row], subject: str) -> bool:
    """Whether the subject names a job at the same companies other than these, such as one you've heard back on."""
    ids = {job["id"] for job in matched}
    companies = sorted({job["company"] for job in matched})
    rows = conn.execute(f"SELECT id, title FROM jobs WHERE company IN ({', '.join('?' * len(companies))})", companies)
    return any(row["id"] not in ids and _names_title(subject, row["title"]) for row in rows)


def _belongs_to(conn, about: list[sqlite3.Row], message: Message) -> list[sqlite3.Row]:
    """Of the applications a message's sender could be writing about, the ones whose timelines it goes on."""
    matched = [job for job in about if message.date >= _cutoff(job)]
    named = [job for job in matched if _names_title(message.subject, job["title"])]
    if matched and not named and _names_another_job(conn, matched, message.subject):
        return []
    return named or matched


def _on_timelines(conn, jobs: list[sqlite3.Row]) -> dict[int, set[str]]:
    """The mail already on each job's timeline."""
    return {job["id"]: {row["detail"] for row in conn.execute(
        "SELECT detail FROM events WHERE job_id = ? AND kind = ?", (job["id"], REPLY_DETECTED),
    )} for job in jobs}


def record_matches(conn, jobs: list[sqlite3.Row], messages: Sequence[Message], cfg: dict[str, Any],
                   contacts: dict[str, set[str]] | None = None, domains: dict[int, set[str]] | None = None,
                   receipts: set[str] | None = None) -> list[dict[str, Any]]:
    """Add each new match to its job's timeline. This never touches a job's status.

    Receipts are left out, but one that comes long after you applied is shown with no label. When a message matches
    several applications at one company and its subject names some of their titles, only those get it. A subject that
    names another job at that company, such as one already closed, goes to none of them. Otherwise there's no telling which it's about, so they all do.

    Beside each match goes what kind of reply it looks like and the start of its text, kept under the timeline line
    it belongs to, never in it, so the timeline stays the sender's headers alone.

    `domains` is `all_domains()`, where the caller has it already. `receipts`, when given, gains the mark of each
    receipt left out. Everything is matched before anything is written, so the database is never held while it is."""
    domains = all_domains(jobs, cfg, contacts) if domains is None else domains
    seen = _on_timelines(conn, jobs)
    matches = []
    for message in messages:
        about = [job for job in jobs if is_match(job, message, domains[job["id"]])]
        targets = _belongs_to(conn, about, message)
        # Every application there counts, since a receipt a minute older than the one it's for isn't mail about another.
        if targets and is_receipt(message, (_as_utc(job["applied_at"]) for job in about)):
            if receipts is not None:
                receipts.add(message.mark())
        elif targets:
            matches.append((message, targets))
    forget_old_text(conn)
    found = []
    for message, targets in matches:
        detail = message.detail()
        kind = "" if message.kind() == mailtext.RECEIPT else message.kind()  # A late one, so there's no telling.
        for job in targets:
            if detail in seen[job["id"]]:
                continue
            seen[job["id"]].add(detail)
            log_event(conn, job["id"], REPLY_DETECTED, detail)
            conn.execute("INSERT OR REPLACE INTO reply_mail (detail, ts, kind, excerpt) VALUES (?, ?, ?, ?)",
                         (detail, now(), kind, message.excerpt()))
            found.append({"job_id": job["id"], "company": job["company"], "sender": message.address, "kind": kind})
    return found


def forget_old_text(conn) -> None:
    """Clear the text kept from mail read more than `mailtext.KEEP_DAYS` ago. What kind of reply it looked like stays."""
    cutoff = (datetime.now(UTC) - timedelta(days=mailtext.KEEP_DAYS)).isoformat(timespec="seconds")
    conn.execute("UPDATE reply_mail SET excerpt = '' WHERE ts < ? AND excerpt != ''", (cutoff,))
    conn.execute("UPDATE mail_alerts SET excerpt = '' WHERE ts < ? AND excerpt != ''", (cutoff,))


def _record_status(conn, error: str = "", count: int = 0, source_key: str = SOURCE_KEY, company: str = "Email replies") -> None:
    """Reported beside the job boards: a dead login must not look like a quiet inbox."""
    ts = now()
    conn.execute(
        """INSERT INTO source_status (source_key, company, last_run, last_ok, last_error, last_count)
           VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT (source_key) DO UPDATE SET last_run = excluded.last_run, last_error = excluded.last_error,
               last_count = excluded.last_count, last_ok = COALESCE(excluded.last_ok, last_ok)""",
        (source_key, company, ts, None if error else ts, error[:300], count),
    )


def _last_read(conn) -> tuple[set[str], int]:
    """The marks of the receipts the last good check knew, and how many matches it left unread."""
    try:
        last = json.loads(get_meta(conn, READ_META) or "{}")
    except ValueError:
        last = {}
    last = last if isinstance(last, dict) else {}
    receipts, left = last.get("receipts"), last.get("left")
    return set(map(str, receipts)) if isinstance(receipts, list) else set(), left if isinstance(left, int) else 0


def unread_note(conn) -> str:
    """What the Sources tab says when the last check found more matches than it reads at once, or ""."""
    left = _last_read(conn)[1]
    if not left:
        return ""
    return (f"{left} older message{'' if left == 1 else 's'} that may be {'a reply' if left == 1 else 'replies'} "
            f"{'wasn' if left == 1 else 'weren'}'t read this time. The next check reads {'it' if left == 1 else 'them'}.")


def _describe(err: Exception, creds: Credentials) -> str:
    text = f"{type(err).__name__}: {err}"
    for secret in {creds.password, creds.user}:
        text = text.replace(secret, "***")
    return text[:300]


def run(conn, cfg: dict[str, Any], path: Path | None = None, client_factory=open_client) -> dict[str, Any]:
    """One scan. Returns {"state": "not_configured" | "error" | "ok", ...} and never raises for mail trouble."""
    try:
        creds = load_credentials(path or CREDENTIALS_PATH)
    except NotConfigured as err:
        conn.execute("DELETE FROM source_status WHERE source_key = ?", (SOURCE_KEY,))
        conn.commit()
        return {"state": "not_configured", "message": str(err)}
    except UnsafeCredentials as err:
        _record_status(conn, error=str(err))
        conn.commit()
        return {"state": "error", "message": str(err)}

    jobs = tracked_jobs(conn)
    contacts = interviews.addresses(conn)
    domains = all_domains(jobs, cfg, contacts)
    seen = _on_timelines(conn, jobs)
    known, receipts = _last_read(conn)[0], set[str]()

    def wanted(message: Message) -> bool:
        """Whether there's anything to read a message for: it may be a reply, and no check has judged it yet."""
        if not may_answer(message, jobs, domains):
            return False
        if message.mark() in known:
            receipts.add(message.mark())  # Kept for as long as the mailbox search still finds it.
            return False
        about = [job for job in jobs if is_match(job, message, domains[job["id"]])]
        return any(message.detail() not in seen[job["id"]] for job in _belongs_to(conn, about, message))

    try:
        # Nothing is written until the network is done, so a slow mailbox never holds the database.
        messages, headers, left, folder = _read_mailbox(creds, jobs, cfg, client_factory, wanted)
    except (imaplib.IMAP4.error, OSError, EOFError, UnicodeError) as err:
        message = _describe(err, creds)
        _record_status(conn, error=message)
        conn.commit()
        return {"state": "error", "message": message}

    found = record_matches(conn, jobs, messages, cfg, contacts, domains, receipts)
    _record_status(conn, count=headers)
    set_meta(conn, READ_META, json.dumps({"receipts": sorted(receipts), "left": left}))
    set_meta(conn, FOLDER_META, json.dumps({"host": creds.host, "folders": folder}))
    conn.commit()
    return {"state": "ok", "folder": folder, "jobs": len(jobs), "messages": headers, "found": found, "left": left}
