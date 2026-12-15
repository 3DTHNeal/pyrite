"""Links. A web address, domain or email in a draft is blocked unless the sources write it: a reference text could try
to have one passed along, and an employer called Booking.com or a skill called Socket.IO is fine once the sources
name it."""
import re

# A web address or a path on a site, which is never a skill. File types a skill list names, such as Node.js/React,
# aren't sites.
FILE_TYPES = "js|jsx|ts|tsx|py|md|rb|go|rs|cs|cpp|hpp|java|kt|css|html|json|ya?ml|toml|sh|txt|csv|pdf|docx|xlsx|exe|dll"
URLISH = re.compile(rf"https?://|www\.|\b[\w-]{{2,}}\.(?!(?:{FILE_TYPES}|net)\b)[a-z]{{2,}}/[\w-]", re.I)
# Anything shaped like a domain, whatever its ending: there are too many endings to list, and .pro or .studio links as
# well as .com. One your own sources write, such as an employer called Booking.com or a skill called Socket.IO, is yours.
DOMAIN = re.compile(rf"(?<![\w@.-])((?:[A-Za-z0-9][\w-]*\.)+(?!(?:{FILE_TYPES})\b)[A-Za-z]{{2,24}})(?![\w-]|\.[A-Za-z0-9])")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Inside a Markdown code span, a dotted name that reads as code is code: `Flask.run`, `AppContext.pop`, `View.as_view`,
# `parse(...)`, `src/app.py:attrs.wrap`. It reads as code when a part of it has a capital or an underscore, a bracket
# follows it or a path's slash or colon comes straight before it, and none
# has a hyphen, which a name in code can't. One that ends as the commonest sites, and the sites most often used to
# mislead, do (`Evil.xyz`, `other.com`) is still a domain, and so is a dotted name in lowercase alone (`bit.ly`,
# `os.path`): a name in code and a domain can't be told apart there, so it's judged. A full address is judged wherever
# it stands.
CODE_SPAN = re.compile(r"`[^`\n]+`")
WEB_ENDINGS = frozenset({
    "com", "net", "org", "edu", "gov", "mil", "int", "io", "ai", "app", "dev", "co", "uk", "us", "eu", "de", "ru", "cn",
    "xyz", "ly", "info", "top", "zip", "mov", "me", "biz", "tk", "ml", "ga", "cf", "gq", "online", "site", "click",
    "link", "shop", "live", "store", "cc", "to", "gg", "tv", "ws", "su", "pw", "icu", "buzz", "club", "cloud", "tech",
    "page", "sh", "so", "example", "test", "invalid", "localhost"})


def _reads_as_code(name: str, before: str, after: str) -> bool:
    labels = name.split(".")
    if any("-" in label for label in labels) or labels[-1].lower() in WEB_ENDINGS:
        return False
    return (after.startswith("(") or before.endswith((":", "/"))
            or any("_" in label or any(c.isupper() for c in label) for label in labels))


def _code_names_blanked(line: str) -> str:
    """The line with each dotted name inside a code span that reads as code, not as a site, blanked to its length."""

    def blank(span: re.Match[str]) -> str:
        text = span.group(0)
        return DOMAIN.sub(lambda name: " " * len(name.group(0))
                          if _reads_as_code(name.group(1), text[:name.start()], text[name.end():]) else name.group(0), text)

    return CODE_SPAN.sub(blank, line)


def own_links(sources: str) -> set[str]:
    """The domains and addresses the sources write, in lowercase: an employer such as Booking.com, a skill such as
    Socket.IO, your own email."""
    return {m.group(0).lower() for m in EMAIL.finditer(sources)} | {m.group(1).lower() for m in DOMAIN.finditer(sources)}


def link(line: str, own: set[str]) -> str | None:
    """The first web address, domain or email in a line that the sources don't write, or None."""
    found = URLISH.search(line)
    if found:
        return found.group(0)
    for email in EMAIL.finditer(line):
        if email.group(0).lower() not in own:
            return email.group(0)
    for domain in DOMAIN.finditer(_code_names_blanked(EMAIL.sub(" ", line))):
        if domain.group(1).lower() not in own:
            return domain.group(1)
    return None
